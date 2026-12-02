"""Content-addressed local storage for uploaded PDFs.

Files never live under a public directory and their names are derived from the
SHA-256 of their content, so a malicious filename cannot influence the path.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from app.services.security import sha256_hex

_KEY_RE = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{64}\.pdf$")


class StorageError(Exception):
    pass


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, data: bytes) -> tuple[str, str]:
        """Persist bytes and return ``(sha256, storage_key)``. Idempotent."""
        digest = sha256_hex(data)
        key = f"{digest[:2]}/{digest}.pdf"
        target = self._resolve(key)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".pdf.tmp")
            tmp.write_bytes(data)
            shutil.move(str(tmp), str(target))
        return digest, key

    def path_for(self, key: str) -> Path:
        return self._resolve(key)

    def read(self, key: str) -> bytes:
        return self._resolve(key).read_bytes()

    def delete(self, key: str) -> None:
        try:
            self._resolve(key).unlink()
        except FileNotFoundError:
            return

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()

    def _resolve(self, key: str) -> Path:
        if not _KEY_RE.match(key):
            raise StorageError("invalid storage key")
        candidate = (self.root / key).resolve()
        if not candidate.is_relative_to(self.root):
            raise StorageError("storage key escapes the storage root")
        return candidate
