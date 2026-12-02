"""PDF inspection and text extraction (text-layer PDFs only).

Security posture: the declared content type is ignored, magic bytes and the
parser decide. Active content (JavaScript, launch actions, embedded files,
rich media annotations) is rejected rather than neutralised, because the MVP
has no reason to accept it.

In production this module should run inside a worker process/container with
CPU and memory limits; PyMuPDF is a C extension and a malicious PDF is still a
denial-of-service risk. The page/size limits here bound the common cases.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import pymupdf

from app.services.security import looks_like_pdf

_BLOCKED_CATALOG_KEYS = (
    "/OpenAction",
    "/AA",
    "/JavaScript",
    "/JS",
    "/Launch",
    "/RichMedia",
    "/SubmitForm",
    "/GoToR",
)

_BLOCKED_ANNOT_SUBTYPES = frozenset(
    {"FileAttachment", "RichMedia", "Movie", "Screen", "SubmitForm", "Sound"}
)


class PdfError(Exception):
    """A PDF that must not be processed. ``code`` is stable and user-facing."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class PdfInspection:
    page_count: int
    char_count: int
    needs_ocr: bool
    pages: list[str]


def inspect_pdf(data: bytes, *, max_pages: int, min_text_chars: int) -> PdfInspection:
    if not looks_like_pdf(data):
        raise PdfError("invalid_type", "The uploaded file is not a PDF.")

    _assert_no_active_bytes(data)

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfError("corrupt_pdf", "The PDF is corrupt or unreadable.") from exc

    try:
        if document.needs_pass or document.is_encrypted:
            raise PdfError("encrypted_pdf", "Encrypted PDFs are not supported.")

        page_count = document.page_count
        if page_count == 0:
            raise PdfError("empty_pdf", "The PDF has no pages.")
        if page_count > max_pages:
            raise PdfError(
                "too_many_pages",
                f"The PDF has {page_count} pages (limit: {max_pages}).",
            )

        _assert_no_active_content(document)

        pages: list[str] = []
        for page in document:
            pages.append(page.get_text("text", sort=True) or "")

        char_count = sum(len(text) for text in pages)
        return PdfInspection(
            page_count=page_count,
            char_count=char_count,
            needs_ocr=char_count < min_text_chars,
            pages=pages,
        )
    finally:
        document.close()


def _assert_no_active_bytes(data: bytes) -> None:
    """Defence in depth on the raw bytes.

    The parser-level check below covers the well-formed cases; this catches
    documents that hide the action in a place the catalog walk does not reach.
    These markers are ASCII dictionary keys, so a hit is almost always real.
    """
    markers = (
        b"/JavaScript",
        b"/OpenAction",
        b"/EmbeddedFile",
        b"/Launch",
        b"/RichMedia",
        b"/SubmitForm",
    )
    for marker in markers:
        if marker in data:
            raise PdfError(
                "active_content",
                "The PDF contains active content (JavaScript, launch actions or "
                "embedded files), which is not allowed.",
            )


def _assert_no_active_content(document: pymupdf.Document) -> None:
    try:
        catalog = document.pdf_catalog()
        keys = set(document.xref_get_keys(catalog))
    except Exception:
        raise PdfError("corrupt_pdf", "The PDF structure could not be validated.") from None

    blocked = [key for key in _BLOCKED_CATALOG_KEYS if key.lstrip("/") in {item.lstrip("/") for item in keys}]
    if blocked:
        raise PdfError(
            "active_content",
            "The PDF contains active content (JavaScript or launch actions), which is not allowed.",
        )

    try:
        if document.embfile_count() > 0:
            raise PdfError("embedded_files", "PDFs with embedded files are not allowed.")
    except PdfError:
        raise
    except Exception:
        pass

    for page in document:
        try:
            annotations = page.annots()
            if not annotations:
                continue
            for annotation in annotations:
                subtype = annotation.type[1] if annotation.type else ""
                if subtype in _BLOCKED_ANNOT_SUBTYPES:
                    raise PdfError(
                        "active_content",
                        "The PDF contains annotations that are not allowed.",
                    )
        except PdfError:
            raise
        except Exception:
            raise PdfError("corrupt_pdf", "The PDF annotations could not be read.") from None


PAGE_MARKER = "\n\n--- PAGE {page} ---\n"


def build_prompt_text(pages: list[str], max_chars: int) -> tuple[str, bool]:
    """Join pages with explicit markers, truncating on page boundaries."""
    chunks: list[str] = []
    used = 0
    truncated = False
    for number, text in enumerate(pages, start=1):
        marker = PAGE_MARKER.format(page=number)
        piece = marker + text
        if used + len(piece) > max_chars:
            remaining = max_chars - used
            if remaining > len(marker) + 200:
                chunks.append(piece[:remaining])
            truncated = True
            break
        chunks.append(piece)
        used += len(piece)
    return "".join(chunks).strip(), truncated


def render_page_png(
    data: bytes,
    page_number: int,
    *,
    highlights: list[list[float]] | None = None,
    dpi: int = 110,
) -> bytes:
    """Render a page to PNG, optionally drawing highlight rectangles."""
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if not 1 <= page_number <= document.page_count:
                raise PdfError("page_not_found", "Page does not exist.")
            page = document.load_page(page_number - 1)
            for bbox in highlights or []:
                if len(bbox) != 4:
                    continue
                rect = pymupdf.Rect(*bbox)
                page.draw_rect(rect, color=(1, 0.85, 0.1), width=1.6)
            pixmap = page.get_pixmap(dpi=dpi)
            return pixmap.tobytes("png")
    except PdfError:
        raise
    except Exception as exc:
        raise PdfError("render_failed", "The page could not be rendered.") from exc


def open_document(data: bytes) -> pymupdf.Document:
    return pymupdf.open(stream=io.BytesIO(data), filetype="pdf")
