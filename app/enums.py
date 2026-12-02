from __future__ import annotations

from enum import StrEnum


class DocumentStatus(StrEnum):
    """Lifecycle of a document.

    ``approved`` and ``rejected`` are terminal until an explicit retry, which is
    only allowed for ``rejected`` and ``failed``.
    """

    UPLOADED = "uploaded"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class FlagCode(StrEnum):
    # Data quality
    MISSING_REQUIRED = "missing_required"
    INVALID_FORMAT = "invalid_format"
    INVALID_DATE = "invalid_date"
    DATE_INCOHERENCE = "date_incoherence"
    FUTURE_DATE = "future_date"
    INVALID_TAX_ID = "invalid_tax_id"
    UNKNOWN_CURRENCY = "unknown_currency"
    NEGATIVE_AMOUNT = "negative_amount"
    DUPLICATE_INVOICE = "duplicate_invoice"
    # Arithmetic
    TOTAL_MISMATCH = "total_mismatch"
    NET_MISMATCH = "net_mismatch"
    LINE_ITEM_MISMATCH = "line_item_mismatch"
    TOTALS_UNVERIFIABLE = "totals_unverifiable"
    # Model behaviour
    LOW_CONFIDENCE = "low_confidence"
    NO_EVIDENCE = "no_evidence"
    UNSUPPORTED_FIELD = "unsupported_field"
    SCHEMA_INVALID = "schema_invalid"
    MODEL_FLAG = "model_flag"
    SUSPICIOUS_CONTENT = "suspicious_content"
    # Pipeline
    NO_TEXT_LAYER = "no_text_layer"
    TRUNCATED_INPUT = "truncated_input"
    PROVIDER_ERROR = "provider_error"


# Flags that prevent approval unless a reviewer explicitly forces it with a reason.
BLOCKING_FLAGS: frozenset[FlagCode] = frozenset(
    {
        FlagCode.MISSING_REQUIRED,
        FlagCode.TOTAL_MISMATCH,
    }
)


class AuditEventType(StrEnum):
    UPLOADED = "uploaded"
    DUPLICATE_UPLOAD = "duplicate_upload"
    PROCESSING_STARTED = "processing_started"
    EXTRACTION_COMPLETED = "extraction_completed"
    EXTRACTION_FAILED = "extraction_failed"
    RETRY_REQUESTED = "retry_requested"
    REVIEW_SAVED = "review_saved"
    APPROVED = "approved"
    REJECTED = "rejected"
    FORCED_APPROVAL = "forced_approval"
    EXPORTED = "exported"
