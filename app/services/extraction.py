"""The extraction pipeline: PDF -> prompt -> provider -> schema -> normalized ->
evidence -> deterministic validation -> persisted attempt.

Design rules:
* A provider failure that is infrastructure-related ends in ``failed`` with a
  safe error code (retryable).
* A provider failure that is *model* related (invalid JSON, truncated output)
  ends in ``needs_review`` with the fields left empty, so a human can type them.
* Every execution ends with a human decision. There is no auto-approval.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.config import Settings
from app.db import utcnow
from app.domain import SCHEMA_VERSION, Flag, Invoice, ModelExtraction, ValidationReport
from app.enums import DocumentStatus, FlagCode, Severity
from app.models import Document, Extraction
from app.repository import add_extraction, deactivate_extractions, find_duplicate, next_attempt_no
from app.services import audit
from app.services.evidence import EvidenceLocator
from app.services.llm import (
    ExtractionRequest,
    LLMError,
    LLMInvalidOutput,
    LLMProvider,
    LLMResponse,
    LLMTimeout,
    LLMUnavailable,
)
from app.services.llm.parsing import parse_extraction
from app.services.llm.prompts import PROMPT_VERSION
from app.services.normalization import normalize_invoice
from app.services.pdf import PdfError, inspect_pdf
from app.services.pdf import build_prompt_text as build_text
from app.services.status import InvalidTransition, transition
from app.services.storage import LocalStorage
from app.services.validation import ValidationContext, scan_for_injection, validate_invoice


@dataclass(slots=True)
class PipelineOutcome:
    status: DocumentStatus
    extraction: Extraction | None = None
    invoice: Invoice | None = None
    report: ValidationReport = field(default_factory=ValidationReport)


class PipelineError(Exception):
    pass


_SEVERITY_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


def _sort_flags(flags: list[Flag]) -> list[Flag]:
    return sorted(flags, key=lambda flag: _SEVERITY_ORDER.get(flag.severity, 3))


class ExtractionPipeline:
    def __init__(
        self,
        *,
        session: Session,
        settings: Settings,
        storage: LocalStorage,
        provider: LLMProvider,
    ) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage
        self.provider = provider

    # ------------------------------------------------------------------
    def process(
        self, document: Document, *, actor: str = "system", trace_id: str | None = None
    ) -> PipelineOutcome:
        started = time.perf_counter()
        try:
            transition(document, DocumentStatus.PROCESSING)
        except InvalidTransition as exc:
            raise PipelineError(str(exc)) from exc
        audit.record(
            self.session,
            event_type="processing_started",
            document_id=document.id,
            actor=actor,
            details={"provider": getattr(self.provider, "name", "unknown")},
            trace_id=trace_id,
        )
        self.session.flush()

        try:
            data = self.storage.read(document.storage_key)
        except OSError:
            return self._fail(document, "storage_unavailable", "Stored file could not be read.", trace_id)

        try:
            inspection = inspect_pdf(
                data,
                max_pages=self.settings.max_pages,
                min_text_chars=self.settings.min_text_chars,
            )
        except PdfError as exc:
            return self._fail(document, exc.code, exc.message, trace_id)

        document.page_count = inspection.page_count
        document.text_char_count = inspection.char_count
        document.needs_ocr = inspection.needs_ocr

        if inspection.needs_ocr:
            return self._needs_ocr(document, data, trace_id)

        prompt_text, truncated = build_text(inspection.pages, self.settings.max_text_chars)
        request = ExtractionRequest(
            document_id=document.id,
            pages=inspection.pages,
            text=prompt_text,
            truncated=truncated,
        )

        response, parsed, failure, attempts = self._call_provider(request)
        latency_ms = int((time.perf_counter() - started) * 1000)

        if parsed is None:
            if isinstance(failure, LLMInvalidOutput) or (
                failure is None and response is not None
            ):
                return self._schema_failure(
                    document, response, failure, attempts, latency_ms, trace_id
                )
            code = getattr(failure, "code", "llm_error")
            message = str(failure) if failure else "The provider returned no usable output."
            return self._fail(document, str(code), message, trace_id, latency_ms=latency_ms)

        invoice, normalization_flags = normalize_invoice(parsed)
        try:
            with EvidenceLocator(data) as locator:
                locator.locate(invoice)
        except Exception:
            invoice.field_evidence = {}

        context = ValidationContext(
            today=date.today(),
            total_tolerance=self.settings.total_tolerance,
            line_tolerance=self.settings.line_tolerance,
            low_confidence_threshold=self.settings.low_confidence_threshold,
            duplicate=find_duplicate(
                self.session,
                document_id=document.id,
                supplier_name=invoice.supplier_name,
                supplier_tax_id=invoice.supplier_tax_id,
                invoice_number=invoice.invoice_number,
            ),
            block_on_invalid_tax_id=self.settings.block_on_invalid_tax_id,
        )
        report = validate_invoice(invoice, context)

        extra_flags: list[Flag] = []
        if truncated:
            extra_flags.append(
                Flag(
                    code=FlagCode.TRUNCATED_INPUT,
                    severity=Severity.WARNING,
                    field=None,
                    message="Document text was truncated before reaching the model.",
                )
            )
        injection_hits = scan_for_injection(prompt_text)
        if injection_hits:
            extra_flags.append(
                Flag(
                    code=FlagCode.SUSPICIOUS_CONTENT,
                    severity=Severity.WARNING,
                    field=None,
                    message=(
                        "The document contains instruction-like text. It was treated as data, "
                        "but review the extraction carefully."
                    ),
                    meta={"snippets": injection_hits},
                )
            )

        report.flags = _sort_flags([*normalization_flags, *report.flags, *extra_flags])
        report.checked_at = utcnow()

        extraction = self._persist(
            document,
            invoice=invoice,
            report=report,
            response=response,
            parsed=parsed,
            attempt_count=attempts,
            latency_ms=latency_ms,
            schema_valid=True,
        )
        transition(document, DocumentStatus.NEEDS_REVIEW)
        audit.record(
            self.session,
            event_type="extraction_completed",
            document_id=document.id,
            actor=actor,
            details={
                "extraction_id": extraction.id,
                "attempt": extraction.attempt_no,
                "schema_valid": True,
                "errors": len(report.errors),
                "warnings": len(report.warnings),
                "latency_ms": latency_ms,
            },
            trace_id=trace_id,
        )
        self.session.flush()
        return PipelineOutcome(
            status=DocumentStatus.NEEDS_REVIEW,
            extraction=extraction,
            invoice=invoice,
            report=report,
        )

    # ------------------------------------------------------------------
    def _call_provider(
        self, request: ExtractionRequest
    ) -> tuple[LLMResponse | None, ModelExtraction | None, LLMError | None, int]:
        response: LLMResponse | None = None
        failure: LLMError | None = None
        attempts = 0
        max_attempts = max(self.settings.llm_max_retries, 0) + 1

        for attempt in range(max_attempts):
            attempts = attempt + 1
            try:
                response = self.provider.extract(request)
                return response, parse_extraction(response.text), None, attempts
            except LLMError as exc:
                failure = exc
                retriable = isinstance(exc, (LLMTimeout, LLMUnavailable, LLMInvalidOutput))
                if not retriable or attempt + 1 >= max_attempts:
                    break
                backoff = self.settings.llm_retry_backoff_seconds * (2**attempt)
                if backoff > 0:
                    time.sleep(backoff)
        return response, None, failure, attempts

    def _persist(
        self,
        document: Document,
        *,
        invoice: Invoice,
        report: ValidationReport,
        response: LLMResponse | None,
        parsed: ModelExtraction | None,
        attempt_count: int,
        latency_ms: int,
        schema_valid: bool,
        provider_name: str | None = None,
        model_name: str | None = None,
        raw_override: str | None = None,
    ) -> Extraction:
        deactivate_extractions(self.session, document.id)
        prompt_tokens = response.prompt_tokens if response else 0
        completion_tokens = response.completion_tokens if response else 0
        cost = (
            Decimal(prompt_tokens) / Decimal(1000) * self.settings.llm_cost_input_per_1k
            + Decimal(completion_tokens) / Decimal(1000) * self.settings.llm_cost_output_per_1k
        )

        extraction = Extraction(
            id=next_id(),
            document_id=document.id,
            attempt_no=next_attempt_no(self.session, document.id),
            is_active=True,
            provider=provider_name or (response.provider if response else "pipeline"),
            model=model_name or (response.model if response else "none"),
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
            schema_valid=schema_valid,
            raw_response=(
                (raw_override if raw_override is not None else (response.text if response else None))
                if self.settings.store_raw_response
                else None
            ),
            parsed_data=parsed.model_dump(mode="json") if hasattr(parsed, "model_dump") else None,
            normalized_data=invoice.to_record(),
            validation_result=report.to_record(),
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_micros=int(cost * 1_000_000),
            attempts=attempt_count,
        )
        return add_extraction(self.session, extraction)

    def _flag_report(self, extra: Flag) -> ValidationReport:
        """Validation report for a document with no extractable data.

        The flag that explains why (schema, OCR) comes first, followed by the
        required-field errors so the UI shows exactly what a human must fill.
        """
        report = validate_invoice(
            Invoice(),
            ValidationContext(
                today=date.today(),
                total_tolerance=self.settings.total_tolerance,
                line_tolerance=self.settings.line_tolerance,
                low_confidence_threshold=self.settings.low_confidence_threshold,
            ),
        )
        report.flags = _sort_flags([extra, *report.flags])
        report.checked_at = utcnow()
        return report

    def _fail(
        self,
        document: Document,
        code: str,
        message: str,
        trace_id: str | None,
        *,
        latency_ms: int | None = None,
    ) -> PipelineOutcome:
        document.error_code = code[:64]
        document.error_message = message[:500]
        transition(document, DocumentStatus.FAILED)
        document.processed_at = utcnow()
        audit.record(
            self.session,
            event_type="extraction_failed",
            document_id=document.id,
            actor="system",
            details={"code": code, "latency_ms": latency_ms},
            trace_id=trace_id,
        )
        self.session.flush()
        return PipelineOutcome(status=DocumentStatus.FAILED)

    def _schema_failure(
        self,
        document: Document,
        response: LLMResponse | None,
        failure: LLMError | None,
        attempts: int,
        latency_ms: int,
        trace_id: str | None,
    ) -> PipelineOutcome:
        message = str(failure) if failure else "The provider output was not valid JSON."
        report = self._flag_report(
            Flag(
                code=FlagCode.SCHEMA_INVALID,
                severity=Severity.ERROR,
                field=None,
                message=f"The model output could not be parsed: {message}",
            )
        )
        invoice = Invoice()
        extraction = self._persist(
            document,
            invoice=invoice,
            report=report,
            response=response,
            parsed=None,
            attempt_count=attempts,
            latency_ms=latency_ms,
            schema_valid=False,
        )
        transition(document, DocumentStatus.NEEDS_REVIEW)
        audit.record(
            self.session,
            event_type="extraction_completed",
            document_id=document.id,
            actor="system",
            details={
                "extraction_id": extraction.id,
                "schema_valid": False,
                "reason": message[:200],
            },
            trace_id=trace_id,
        )
        self.session.flush()
        return PipelineOutcome(
            status=DocumentStatus.NEEDS_REVIEW, extraction=extraction, invoice=invoice, report=report
        )

    def _needs_ocr(self, document: Document, data: bytes, trace_id: str | None) -> PipelineOutcome:
        report = self._flag_report(
            Flag(
                code=FlagCode.NO_TEXT_LAYER,
                severity=Severity.WARNING,
                field=None,
                message=(
                    "This PDF has no text layer (probably a scan). OCR is out of scope for "
                    "the MVP: fill the fields manually or reject the document."
                ),
            )
        )
        invoice = Invoice()
        with EvidenceLocator(data) as locator:  # no-op, keeps the flow uniform
            locator.locate(invoice)
        extraction = self._persist(
            document,
            invoice=invoice,
            report=report,
            response=None,
            parsed=None,
            attempt_count=0,
            latency_ms=0,
            schema_valid=False,
            provider_name="pipeline",
            model_name="no-text-layer",
        )
        transition(document, DocumentStatus.NEEDS_REVIEW)
        audit.record(
            self.session,
            event_type="extraction_completed",
            document_id=document.id,
            actor="system",
            details={"extraction_id": extraction.id, "needs_ocr": True},
            trace_id=trace_id,
        )
        self.session.flush()
        return PipelineOutcome(
            status=DocumentStatus.NEEDS_REVIEW, extraction=extraction, invoice=invoice, report=report
        )


def next_id() -> str:
    import uuid

    return uuid.uuid4().hex
