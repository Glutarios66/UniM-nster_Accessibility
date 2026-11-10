"""Process-isolated run execution with a DB-backed queue.

Each run executes in a fresh spawned subprocess (crash isolation, hard
timeout via terminate).  Worker threads claim queued runs atomically from the
database, so several worker processes (or the API's embedded worker) can share
one queue.

Runs with a user-supplied AI key (``options.byok``, see ``infrastructure/secrets.py``) get the key from the
in-process vault when they are claimed; it reaches only the run's child process, as a start argument. A worker
without the key (another process, or after a restart) fails the run with a message instead of running it.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os
import socket
import threading
import time
from typing import Callable, Optional

from pdfa11y.infrastructure.db import Database

log = logging.getLogger("pdfa11y.worker")


def _child(run_id: str, env: Optional[dict] = None) -> None:
    if env:
        from pdfa11y.infrastructure.secrets import register
        os.environ.update(env)  # this process only: remediation roles use the user's provider and key
        for k, v in env.items():
            if k.endswith("_API_KEY"):
                register(v)
    logging.basicConfig(level=os.environ.get("PDFA11Y_LOG_LEVEL", "WARNING"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    logging.getLogger("pikepdf").setLevel(logging.WARNING)
    from pdfa11y.application.services import Service
    svc = Service()
    try:
        svc.execute_run(run_id)
    except Exception as exc:  # recorded, not swallowed
        log.exception("run %s crashed", run_id)
        svc.mark_failed(run_id, f"{type(exc).__name__}: {exc}")
        raise


def run_isolated(run_id: str, timeout_s: int, mark_failed: Callable[[str, str], None],
                 env: Optional[dict] = None) -> str:
    ctx = mp.get_context("spawn")
    p = ctx.Process(target=_child, args=(run_id, env), name=f"pdfa11y-{run_id}")
    p.start()
    p.join(timeout_s)
    if p.is_alive():
        p.terminate()
        p.join(10)
        if p.is_alive():
            p.kill()
        mark_failed(run_id, f"timeout after {timeout_s}s (process terminated)")
        return "timeout"
    if p.exitcode != 0:
        mark_failed(run_id, f"worker process exited with code {p.exitcode}")
        return "crashed"
    return "done"


class WorkerPool:
    def __init__(self, db: Database, concurrency: int, timeout_s: int, mark_failed: Callable[[str, str], None],
                 poll_s: float = 1.0):
        self.db = db
        self.concurrency = max(1, concurrency)
        self.timeout_s = timeout_s
        self.mark_failed = mark_failed
        self.poll_s = poll_s
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.name = f"{socket.gethostname()}:{os.getpid()}"
        self.processed = 0
        self._lock = threading.Lock()

    def _loop(self, idx: int, drain: bool) -> None:
        wname = f"{self.name}/{idx}"
        while not self._stop.is_set():
            rid = self.db.claim_next_run(wname)
            if rid is None:
                if drain:
                    return
                self._stop.wait(self.poll_s)
                continue
            env = None
            byok = self._byok(rid)
            if byok:
                from pdfa11y.infrastructure.secrets import VAULT
                env = VAULT.take(byok.get("ref", ""))
                if env is None:
                    self.mark_failed(rid, "the AI key supplied for this run is no longer available (it is kept only in "
                                          "the memory of the API process that accepted the job); submit the job again")
                    with self._lock:
                        self.processed += 1
                    continue
            log.info("worker %s executing %s", wname, rid)
            run_isolated(rid, self.timeout_s, self.mark_failed, env)
            with self._lock:
                self.processed += 1

    def _byok(self, run_id: str) -> Optional[dict]:
        from pdfa11y.infrastructure.db import Run
        with self.db.session() as s:
            run = s.get(Run, run_id)
            return (run.options or {}).get("byok") if run is not None else None

    def start(self, drain: bool = False) -> None:
        for i in range(self.concurrency):
            t = threading.Thread(target=self._loop, args=(i, drain), daemon=True, name=f"pdfa11y-worker-{i}")
            t.start()
            self._threads.append(t)

    def join(self, timeout: Optional[float] = None) -> None:
        for t in self._threads:
            t.join(timeout)

    def stop(self) -> None:
        self._stop.set()


def recover_stale(db: Database, older_than_s: int) -> int:
    """Mark runs stuck in 'running' (e.g. after a hard crash) as failed."""
    from datetime import timedelta
    from sqlalchemy import update
    from pdfa11y.infrastructure.db import Run, now
    with db.session() as s:
        res = s.execute(update(Run).where(Run.status == "running", Run.started < now() - timedelta(seconds=older_than_s))
                        .values(status="failed", error="stale: worker lost", finished=now()))
        s.commit()
        return res.rowcount or 0


def drain(svc, concurrency: int = 2, timeout_s: Optional[int] = None) -> int:
    pool = WorkerPool(svc.db, concurrency, timeout_s or svc.settings.run_timeout_s, svc.mark_failed)
    pool.start(drain=True)
    pool.join()
    return pool.processed


_ = time
