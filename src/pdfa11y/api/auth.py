"""API keys for the public REST API: creation, lookup, grants, quotas, rate limit.

* A key is ``pa11y_<43 url-safe characters>`` (256 bit). Only its SHA-256 is stored; the plain key is shown once.
* Clients send it as ``X-API-Key: <key>`` or ``Authorization: Bearer <key>``.
* Admin keys may do everything. Other keys see only their own documents/jobs/runs, may only use their allowed
  pipelines (default: the deterministic ones, no GenAI), and are limited in runs per day, pages per document and
  requests per minute.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, select

from pdfa11y.infrastructure.db import ApiKey, Database, Job, KeyGrant, Run, now

PREFIX = "pa11y_"
# without the heavy layout models (they need more memory than a small server has); hybrid since 2026-11-19, because
# keys get GenAI by default (D49); a key without GenAI is still refused hybrid by the GenAI check
DEFAULT_PIPELINES = ("auto", "baseline", "hybrid", "preserve", "fix_metadata", "evaluate")


def hash_key(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


class KeyStore:
    def __init__(self, db: Database):
        self.db = db
        self._lock = threading.Lock()
        self._hits: dict[str, deque] = defaultdict(deque)

    # -- administration --------------------------------------------------------------------------------------------
    def create(self, name: str, *, admin: bool = False, allow_ai: bool = True, pipelines: Optional[list[str]] = None,
               runs_per_day: int = 50, max_pages: int = 100, requests_per_minute: int = 60,
               expires: Optional[datetime] = None) -> tuple[ApiKey, str]:
        plain = PREFIX + secrets.token_urlsafe(32)
        k = ApiKey(id="key-" + uuid.uuid4().hex[:12], name=name, key_hash=hash_key(plain), prefix=plain[:12],
                   admin=admin, allow_ai=allow_ai, pipelines=list(pipelines or []), runs_per_day=runs_per_day,
                   max_pages=max_pages, requests_per_minute=requests_per_minute, expires=expires)
        with self.db.session() as s:
            s.add(k)
            s.commit()
        return k, plain

    def list(self) -> list[ApiKey]:
        with self.db.session() as s:
            return list(s.scalars(select(ApiKey).order_by(ApiKey.created)).all())

    def revoke(self, key_id: str) -> bool:
        with self.db.session() as s:
            k = s.get(ApiKey, key_id)
            if k is None:
                return False
            k.revoked = now()
            s.commit()
            return True

    # -- request handling ------------------------------------------------------------------------------------------
    def lookup(self, plain: str) -> Optional[ApiKey]:
        if not plain or not plain.startswith(PREFIX):
            return None
        with self.db.session() as s:
            k = s.scalar(select(ApiKey).where(ApiKey.key_hash == hash_key(plain)))
            if k is None or k.revoked is not None or (k.expires is not None and k.expires < now()):
                return None
            k.last_used = now()
            s.commit()
            return k

    def allow_request(self, key: ApiKey) -> bool:
        """Sliding one-minute window per key (in memory, per API process)."""
        t = time.monotonic()
        with self._lock:
            q = self._hits[key.id]
            while q and q[0] < t - 60:
                q.popleft()
            if len(q) >= key.requests_per_minute:
                return False
            q.append(t)
            return True

    def grant(self, key: ApiKey, kind: str, object_id: str, label: Optional[str] = None) -> None:
        """``label``: the file name of this key's upload (D70); kept from the first upload of the same content."""
        with self.db.session() as s:
            g = s.scalar(select(KeyGrant).where(KeyGrant.key_id == key.id, KeyGrant.kind == kind,
                                                KeyGrant.object_id == object_id))
            if g is None:
                s.add(KeyGrant(key_id=key.id, kind=kind, object_id=object_id, label=label))
                s.commit()
            elif label and not g.label:
                g.label = label
                s.commit()

    def grants(self, key: ApiKey, kind: str) -> dict[str, tuple[Optional[str], Any]]:
        """object id -> (this key's label, time of this key's grant)."""
        with self.db.session() as s:
            return {g.object_id: (g.label, g.created) for g in
                    s.scalars(select(KeyGrant).where(KeyGrant.key_id == key.id, KeyGrant.kind == kind))}

    def has(self, key: ApiKey, kind: str, object_id: str) -> bool:
        if key.admin:
            return True
        with self.db.session() as s:
            return s.scalar(select(KeyGrant.id).where(KeyGrant.key_id == key.id, KeyGrant.kind == kind,
                                                      KeyGrant.object_id == object_id)) is not None

    def owns_run(self, key: ApiKey, run_id: str) -> bool:
        if key.admin:
            return True
        with self.db.session() as s:
            run = s.get(Run, run_id)
            return run is not None and self.has(key, "job", run.job_id)

    def object_ids(self, key: ApiKey, kind: str) -> set[str]:
        with self.db.session() as s:
            return set(s.scalars(select(KeyGrant.object_id).where(KeyGrant.key_id == key.id, KeyGrant.kind == kind)))

    def runs_last_24h(self, key: ApiKey) -> int:
        since = now() - timedelta(days=1)
        with self.db.session() as s:
            jobs = select(KeyGrant.object_id).where(KeyGrant.key_id == key.id, KeyGrant.kind == "job")
            return int(s.scalar(select(func.count(Run.id)).where(Run.job_id.in_(jobs), Run.created >= since)) or 0)

    @staticmethod
    def allowed_pipelines(key: ApiKey) -> Optional[set[str]]:
        """None = everything (admin)."""
        if key.admin:
            return None
        return set(key.pipelines or DEFAULT_PIPELINES)


_ = Job
