from __future__ import annotations

import time

import pytest

from app.services.security import (
    build_signed_path,
    looks_like_pdf,
    sanitize_filename,
    sha256_hex,
    verify_signed_path,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd.pdf"),
        ("C:\\Windows\\System32\\evil.pdf", "evil.pdf"),
        ("factura marzo.pdf", "factura marzo.pdf"),
        ("invoice.PDF", "invoice.PDF"),
        ("../..", "document.pdf"),
        ("", "document.pdf"),
        (None, "document.pdf"),
        ("a" * 300 + ".pdf", None),
        ("faktura\x00.pdf", "faktura.pdf"),
    ],
)
def test_sanitize_filename(raw, expected):
    result = sanitize_filename(raw)
    assert result is not None
    assert "/" not in result and "\\" not in result
    if expected is not None and expected != "a" * 300 + ".pdf":
        assert result == expected
    assert len(result) <= 120
    assert result.lower().endswith(".pdf")


def test_sanitize_collapses_control_characters():
    assert sanitize_filename("fac\ttura\n2024.pdf") == "fac_tura_2024.pdf"


@pytest.mark.parametrize(
    "payload",
    [b"%PDF-1.7\n...", b"\xef\xbb\xbf%PDF-1.4", b"\n  %PDF-1.6"],
)
def test_looks_like_pdf_accepts_magic_bytes(payload):
    assert looks_like_pdf(payload)


@pytest.mark.parametrize("payload", [b"PK\x03\x04zip", b"<html>", b""])
def test_looks_like_pdf_rejects_other_content(payload):
    assert not looks_like_pdf(payload)


def test_sha256_is_stable():
    assert sha256_hex(b"abc") == sha256_hex(b"abc")
    assert len(sha256_hex(b"abc")) == 64


def test_signed_path_roundtrip():
    secret = "secret"
    path = build_signed_path(secret, "doc1", "file", ttl_seconds=60, now=1_000_000)
    assert path.startswith("/api/documents/doc1/file?")
    exp = int(path.split("exp=")[1].split("&")[0])
    sig = path.split("sig=")[1]
    assert verify_signed_path(secret, "doc1", "file", exp, sig, now=1_000_001)
    assert not verify_signed_path("other", "doc1", "file", exp, sig, now=1_000_001)
    assert not verify_signed_path(secret, "doc2", "file", exp, sig, now=1_000_001)


def test_signed_path_expires():
    secret = "secret"
    now = time.time()
    path = build_signed_path(secret, "doc1", "file", ttl_seconds=10, now=now)
    exp = int(path.split("exp=")[1].split("&")[0])
    sig = path.split("sig=")[1]
    assert not verify_signed_path(secret, "doc1", "file", exp, sig, now=now + 11)


def test_signed_path_rejects_missing_params():
    assert not verify_signed_path("secret", "doc1", "file", None, "sig")
    assert not verify_signed_path("secret", "doc1", "file", 123, None)
