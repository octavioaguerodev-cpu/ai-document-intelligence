"""Test helpers that are imported explicitly (not pytest fixtures)."""

from __future__ import annotations

import pymupdf

from tests.conftest import VALID_CUIT, make_pdf, upload

__all__ = ["VALID_CUIT", "active_content_pdf", "encrypted_pdf", "make_pdf", "upload"]


def encrypted_pdf(tmp_path) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Factura secreta")
    target = tmp_path / "encrypted.pdf"
    document.save(
        str(target),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="user",
    )
    document.close()
    return target.read_bytes()


def active_content_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "FACTURA A\nTotal: 100,00")
    catalog = document.pdf_catalog()
    document.xref_set_key(catalog, "OpenAction", "1 0 R")
    payload = document.tobytes()
    document.close()
    return payload
