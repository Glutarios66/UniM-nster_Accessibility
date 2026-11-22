"""Durable job/run tracking (SQLAlchemy 2.0; SQLite by default, PostgreSQL via URL)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, event, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int] = mapped_column(Integer)
    pdf_version: Mapped[str] = mapped_column(String(10))
    storage_path: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(default=now)
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # remediate|batch|compare|evaluate|rerun|experiment
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created: Mapped[datetime] = mapped_column(default=now)
    label: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    pipeline: Mapped[str] = mapped_column(String(100))
    pipeline_hash: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    options: Mapped[dict[str, Any]] = mapped_column(default=dict)
    route: Mapped[Optional[dict[str, Any]]] = mapped_column(nullable=True)
    metrics: Mapped[Optional[dict[str, Any]]] = mapped_column(nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    run_dir: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rerun_of: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    from_stage: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    repeat_index: Mapped[int] = mapped_column(Integer, default=0)
    worker: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created: Mapped[datetime] = mapped_column(default=now)
    started: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    finished: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    duration_s: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class StageRun(Base):
    __tablename__ = "stage_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(20))
    adapter: Mapped[str] = mapped_column(String(60))
    adapter_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    duration_s: Mapped[float] = mapped_column(Float)
    summary: Mapped[str] = mapped_column(Text, default="")
    cache_hit: Mapped[bool] = mapped_column(default=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fallback_from: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    counts: Mapped[dict[str, Any]] = mapped_column(default=dict)
    usage: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Artifact(Base):
    __tablename__ = "artifacts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    media_type: Mapped[str] = mapped_column(String(60))


class ApiKey(Base):
    """API key of the public REST API. Only the SHA-256 of the secret is stored."""
    __tablename__ = "api_keys"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefix: Mapped[str] = mapped_column(String(20))  # first characters, for recognising a key in lists/logs
    admin: Mapped[bool] = mapped_column(default=False)
    allow_ai: Mapped[bool] = mapped_column(default=True)  # GenAI by default since 2026-11-19 (D49)
    pipelines: Mapped[list[Any]] = mapped_column(default=list)  # allowed pipelines; empty = DEFAULT_PIPELINES
    runs_per_day: Mapped[int] = mapped_column(Integer, default=50)
    max_pages: Mapped[int] = mapped_column(Integer, default=100)
    requests_per_minute: Mapped[int] = mapped_column(Integer, default=60)
    created: Mapped[datetime] = mapped_column(default=now)
    expires: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    revoked: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    last_used: Mapped[Optional[datetime]] = mapped_column(nullable=True)


class KeyGrant(Base):
    """Which key may see which document / job (documents are deduplicated by content, so ownership is a grant)."""
    __tablename__ = "key_grants"
    __table_args__ = (UniqueConstraint("key_id", "kind", "object_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key_id: Mapped[str] = mapped_column(ForeignKey("api_keys.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # document | job
    object_id: Mapped[str] = mapped_column(String(40), index=True)
    created: Mapped[datetime] = mapped_column(default=now)
    # D70: the file name under which *this* key uploaded the document. Documents are shared by content; the stored
    # Document.filename is the first uploader's and must not be shown to, or used in the runs of, another key.
    label: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class Database:
    def __init__(self, url: str):
        connect_args = {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect_args, json_serializer=lambda o: json.dumps(o, default=str))
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _pragma(dbapi_conn, _):  # pragma: no cover - trivial
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
        Base.metadata.create_all(self.engine)
        self._add_missing_columns()
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def _add_missing_columns(self) -> None:
        """create_all() creates tables but never adds columns to existing ones: add the nullable columns introduced
        later (D70 key_grants.label) to databases created before."""
        from sqlalchemy import inspect, text
        insp = inspect(self.engine)
        if "key_grants" in insp.get_table_names() and \
                "label" not in {c["name"] for c in insp.get_columns("key_grants")}:
            with self.engine.begin() as conn:
                conn.execute(text("ALTER TABLE key_grants ADD COLUMN label VARCHAR(255)"))

    def session(self) -> Session:
        return self.Session()

    def claim_next_run(self, worker: str) -> Optional[str]:
        """Atomically move the oldest queued run to 'running'."""
        with self.session() as s:
            for _ in range(5):
                rid = s.scalar(select(Run.id).where(Run.status == "queued").order_by(Run.created).limit(1))
                if rid is None:
                    return None
                res = s.execute(update(Run).where(Run.id == rid, Run.status == "queued")
                                .values(status="running", worker=worker, started=now()))
                s.commit()
                if res.rowcount == 1:
                    return rid
        return None
