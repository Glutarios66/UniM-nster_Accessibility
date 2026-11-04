"""Artifact storage port + local filesystem adapter.

Sources are content-addressed and made read-only (immutable); each run writes
into its own versioned directory.  An S3/MinIO adapter can implement the same
small interface (not included; see docs/capabilities.md).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import time
from pathlib import Path
from typing import Protocol

SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str, default: str = "document.pdf") -> str:
    base = os.path.basename(name or "").strip()
    base = SAFE_RE.sub("_", base).strip("._")[:120]
    if not base:
        base = default
    if not base.lower().endswith(".pdf"):
        base += ".pdf"
    return base


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ArtifactStorage(Protocol):
    def put_source(self, src: Path) -> tuple[str, Path]: ...
    def run_dir(self, run_id: str) -> Path: ...
    def cleanup(self, older_than_s: float) -> int: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "sources").mkdir(parents=True, exist_ok=True)
        (self.root / "runs").mkdir(parents=True, exist_ok=True)

    def put_source(self, src: Path) -> tuple[str, Path]:
        sha = sha256_file(src)
        dst = self.root / "sources" / f"{sha}.pdf"
        if not dst.exists():
            tmp = dst.with_suffix(".tmp")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
            dst.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        return sha, dst

    def run_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
            raise ValueError("invalid run id")
        d = self.root / "runs" / run_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def cleanup(self, older_than_s: float) -> int:
        cutoff = time.time() - older_than_s
        n = 0
        for d in (self.root / "runs").iterdir():
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        return n
