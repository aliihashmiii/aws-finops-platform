"""Small key/value storage for the personal university.

Two backends:

* ``BlobStore`` keeps each value in a private Vercel Blob store. It is used
  when ``BLOB_READ_WRITE_TOKEN`` is set (Vercel sets it once a Blob store is
  connected to the project). Every write goes to a new pathname, and a read
  lists the prefix and takes the newest one. Unique pathnames mean a CDN can
  never hand back an old copy after a password change.
* ``FileStore`` keeps JSON files on local disk. It is used for local runs and
  tests. Set ``UNIVERSITY_DATA_DIR`` to choose the folder.

Nothing in here is ever served to the browser directly.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Protocol

_KEY = re.compile(r"^[a-z0-9_-]{1,40}$")


def _check(key: str) -> str:
    if not _KEY.match(key):
        raise ValueError(f"bad storage key: {key!r}")
    return key


class Store(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, value: dict[str, Any]) -> None: ...


class FileStore:
    def __init__(self, folder: str | os.PathLike[str]) -> None:
        self.folder = Path(folder)
        self._lock = threading.Lock()

    def _path(self, key: str) -> Path:
        return self.folder / f"{_check(key)}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        try:
            return json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return None

    def put(self, key: str, value: dict[str, Any]) -> None:
        path = self._path(key)
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(value), "utf-8")
            os.replace(tmp, path)


class BlobStore:
    """Private Vercel Blob storage, newest version wins."""

    keep = 3

    def __init__(self) -> None:
        from vercel.blob import sync  # imported lazily: only needed on Vercel

        self._sync = sync
        # A separate prefix keeps a test deployment's data apart from the real one.
        self.prefix = os.environ.get("UNIVERSITY_BLOB_PREFIX", "personal-university").strip("/") or "personal-university"

    def _versions(self, key: str) -> list[Any]:
        prefix = f"{self.prefix}/{_check(key)}/"
        items = list(self._sync.query_blobs(prefix=prefix))
        return sorted(items, key=lambda item: item.pathname)

    def get(self, key: str) -> dict[str, Any] | None:
        versions = self._versions(key)
        if not versions:
            return None
        result = self._sync.get_blob(versions[-1].url, access="private")
        return json.loads(result.body.decode("utf-8"))

    def put(self, key: str, value: dict[str, Any]) -> None:
        stamp = f"{time.time_ns():020d}"
        pathname = f"{self.prefix}/{_check(key)}/{stamp}.json"
        self._sync.put_blob(
            pathname,
            json.dumps(value).encode("utf-8"),
            access="private",
            content_type="application/json",
            add_random_suffix=False,
            allow_overwrite=False,
        )
        try:
            old = self._versions(key)[: -self.keep]
            if old:
                self._sync.delete_blob([item.url for item in old])
        except Exception:  # pruning is best effort; the newest copy is safe
            pass


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        if os.environ.get("BLOB_READ_WRITE_TOKEN"):
            _store = BlobStore()
        else:
            default = Path(__file__).resolve().parents[2] / ".university-data"
            _store = FileStore(os.environ.get("UNIVERSITY_DATA_DIR", default))
    return _store


def set_store(store: Store | None) -> None:
    """Swap the store (used by tests)."""
    global _store
    _store = store
