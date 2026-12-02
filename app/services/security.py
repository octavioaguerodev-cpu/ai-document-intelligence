"""Small security primitives: filename sanitizing, PDF sniffing, signed URLs."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from urllib.parse import quote

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._\- ]+")
_MULTI_SPACES = re.compile(r"\s+")
_PDF_MAGIC = b"%PDF-"


def sanitize_filename(name: str | None, *, fallback: str = "document.pdf") -> str:
    """Never trust a user-provided filename.

    Strips directories, control characters and exotic punctuation; keeps a
    reasonable extension. The stored file is content-addressed anyway, so this
    name is display-only.
    """
    if not name:
        return fallback
    base = os.path.basename(name.replace("\\", "/"))
    base = base.replace("\x00", "").strip()
    base = _UNSAFE_CHARS.sub("_", base)
    base = _MULTI_SPACES.sub(" ", base).strip(" ._")
    if not base or base in {".", ".."}:
        return fallback
    if len(base) > 120:
        stem, ext = os.path.splitext(base)
        base = f"{stem[:110]}{ext[:9]}"
    if not base.lower().endswith(".pdf"):
        base = f"{base}.pdf"
    return base


def looks_like_pdf(data: bytes) -> bool:
    """Magic-byte check. Declared Content-Type is never trusted."""
    head = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n")
    return head.startswith(_PDF_MAGIC)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sign_resource(secret: str, document_id: str, resource: str, expires_at: int) -> str:
    payload = f"{document_id}:{resource}:{expires_at}".encode()
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()[:32]


def build_signed_path(
    secret: str,
    document_id: str,
    resource: str,
    *,
    ttl_seconds: int,
    now: float | None = None,
) -> str:
    expires_at = int((now or time.time()) + ttl_seconds)
    signature = sign_resource(secret, document_id, resource, expires_at)
    return f"/api/documents/{quote(document_id)}/{resource}?exp={expires_at}&sig={signature}"


def verify_signed_path(
    secret: str,
    document_id: str,
    resource: str,
    expires_at: int | None,
    signature: str | None,
    *,
    now: float | None = None,
) -> bool:
    if expires_at is None or not signature:
        return False
    if expires_at < int(now or time.time()):
        return False
    expected = sign_resource(secret, document_id, resource, expires_at)
    return hmac.compare_digest(expected, signature)
