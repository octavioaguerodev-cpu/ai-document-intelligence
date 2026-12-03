from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class UploadResponse(BaseModel):
    id: str
    status: str
    duplicate: bool
    detail_url: str


class FlagOut(BaseModel):
    code: str
    severity: str
    field: str | None = None
    message: str
    meta: dict[str, Any] = Field(default_factory=dict)
    blocking: bool = False


class ValidationOut(BaseModel):
    flags: list[FlagOut] = Field(default_factory=list)
    totals: dict[str, str | None] = Field(default_factory=dict)
    checked_at: str | None = None


class ExtractionOut(BaseModel):
    id: str
    attempt_no: int
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    schema_valid: bool
    data: dict[str, Any]
    validation: dict[str, Any]
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    attempts: int
    created_at: str


class ReviewOut(BaseModel):
    reviewer: str
    status: str
    corrected_data: dict[str, Any] | None
    corrected_fields: list[str]
    notes: str | None
    reviewed_at: str | None


class DocumentSummary(BaseModel):
    id: str
    original_filename: str
    status: str
    uploaded_at: str | None
    page_count: int
    needs_ocr: bool
    supplier_name: str | None = None
    invoice_number: str | None = None
    total_amount: str | None = None
    currency: str | None = None
    errors: int = 0
    warnings: int = 0
    error_code: str | None = None
    error_message: str | None = None


class DocumentDetail(DocumentSummary):
    extraction: ExtractionOut | None = None
    review: ReviewOut | None = None
    effective_data: dict[str, Any] | None = None
    validation: ValidationOut | None = None
    actions: dict[str, bool] = Field(default_factory=dict)
    pdf_url: str | None = None
    page_links: dict[str, str] = Field(default_factory=dict)
    approvable: bool = False
    audit: list[dict[str, Any]] = Field(default_factory=list)


class DocumentList(BaseModel):
    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int


class CorrectionRequest(BaseModel):
    data: dict[str, Any]
    notes: str | None = None


class ApprovalRequest(BaseModel):
    force: bool = False
    force_reason: str | None = None
    notes: str | None = None
    # Optional corrections applied atomically before approving. Without this,
    # a client would need PUT /review followed by POST /approve (non-atomic).
    data: dict[str, Any] | None = None


class RejectionRequest(BaseModel):
    reason: str
