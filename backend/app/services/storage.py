"""Storage abstraction (local filesystem now; S3/GCS implement the same Protocol later)."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class StorageBackend(Protocol):
    def save(self, organization_id: uuid.UUID, document_id: uuid.UUID, filename_ext: str, data: bytes) -> str: ...
    def read(self, storage_path: str) -> bytes: ...
    def delete(self, storage_path: str) -> None: ...


class LocalStorage:
    def __init__(self, root: str | None = None) -> None:
        self.root = Path(root or get_settings().storage_path).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root not in p.parents:  # blocks path traversal via a tampered storage_path
            raise ValueError("invalid storage path")
        return p

    def save(self, organization_id: uuid.UUID, document_id: uuid.UUID, filename_ext: str, data: bytes) -> str:
        rel = f"{organization_id}/{document_id}{filename_ext}"  # server-generated; never user input
        path = self._safe(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        return rel

    def read(self, storage_path: str) -> bytes:
        return self._safe(storage_path).read_bytes()

    def delete(self, storage_path: str) -> None:
        self._safe(storage_path).unlink(missing_ok=True)


_storage: StorageBackend | None = None


def get_storage() -> StorageBackend:
    global _storage
    if _storage is None:
        _storage = LocalStorage()
    return _storage


def set_storage(storage: StorageBackend | None) -> None:
    global _storage
    _storage = storage
