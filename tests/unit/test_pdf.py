from __future__ import annotations

import pymupdf
import pytest

from app.services.pdf import PdfError, build_prompt_text, inspect_pdf, render_page_png
from tests.conftest import make_pdf
from tests.helpers import active_content_pdf, encrypted_pdf


def test_inspect_text_pdf():
    inspection = inspect_pdf(make_pdf(), max_pages=5, min_text_chars=50)
    assert inspection.page_count == 1
    assert inspection.char_count > 50
    assert not inspection.needs_ocr
    assert "ACME" in inspection.pages[0]


def test_pdf_without_text_layer_needs_ocr():
    inspection = inspect_pdf(make_pdf(no_text=True), max_pages=5, min_text_chars=10)
    assert inspection.needs_ocr
    assert inspection.char_count == 0


def test_empty_and_corrupt_files_are_rejected():
    with pytest.raises(PdfError) as not_pdf:
        inspect_pdf(b"hello", max_pages=5, min_text_chars=10)
    assert not_pdf.value.code == "invalid_type"

    with pytest.raises(PdfError) as corrupt:
        inspect_pdf(b"%PDF-1.7\nthis is not a real pdf", max_pages=5, min_text_chars=10)
    assert corrupt.value.code == "corrupt_pdf"


def test_encrypted_pdf_is_rejected(tmp_path):
    with pytest.raises(PdfError) as exc:
        inspect_pdf(encrypted_pdf(tmp_path), max_pages=5, min_text_chars=10)
    assert exc.value.code == "encrypted_pdf"


def test_page_limit_is_enforced():
    document = pymupdf.open()
    for _ in range(3):
        document.new_page().insert_text((72, 72), "Factura")
    payload = document.tobytes()
    document.close()

    with pytest.raises(PdfError) as exc:
        inspect_pdf(payload, max_pages=2, min_text_chars=10)
    assert exc.value.code == "too_many_pages"


def test_active_content_is_rejected():
    with pytest.raises(PdfError) as exc:
        inspect_pdf(active_content_pdf(), max_pages=5, min_text_chars=10)
    assert exc.value.code == "active_content"


def test_build_prompt_text_marks_pages():
    text, truncated = build_prompt_text(["uno", "dos"], max_chars=10_000)
    assert "--- PAGE 1 ---" in text and "--- PAGE 2 ---" in text
    assert not truncated


def test_build_prompt_text_truncates_on_page_boundaries():
    text, truncated = build_prompt_text(["a" * 100, "b" * 100], max_chars=150)
    assert truncated
    assert "a" * 100 in text
    assert "b" not in text


def test_render_page_png_produces_png():
    png = render_page_png(make_pdf(), 1, highlights=[[10, 10, 100, 20]])
    assert png.startswith(b"\x89PNG")


def test_render_page_png_invalid_page():
    with pytest.raises(PdfError):
        render_page_png(make_pdf(), 99)
