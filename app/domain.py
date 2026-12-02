"""Domain value objects shared by the pipeline, the API and the web UI.

Two shapes deliberately exist:

* ``ModelExtraction`` - the *lenient* shape accepted from an LLM. Amounts and
  dates arrive as strings/numbers because models are inconsistent.
* ``Invoice`` - the *strict* shape after normalization. Dates are ``date``,
  amounts are ``Decimal``, and anything unparseable became ``None`` plus a flag.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.enums import FlagCode, Severity

SCHEMA_VERSION = "1.1"


# --------------------------------------------------------------------------
# Model-facing schema (what an LLM is asked to produce)
# --------------------------------------------------------------------------


class ModelEvidence(BaseModel):
    model_config = ConfigDict(extra="ignore")

    page: int | None = None
    excerpt: str | None = None


class ModelTaxLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tax_type: str | None = None
    rate: str | int | float | None = None
    amount: str | int | float | None = None


class ModelDiscountLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str | None = None
    amount: str | int | float | None = None


class ModelLineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str | None = None
    quantity: str | int | float | None = None
    unit_price: str | int | float | None = None
    amount: str | int | float | None = None


class ModelExtraction(BaseModel):
    """Lenient schema for a raw model response.

    ``extra="allow"`` keeps unknown keys so validation can report them instead
    of silently dropping model output.
    """

    model_config = ConfigDict(extra="allow")

    supplier_name: str | None = None
    supplier_tax_id: str | None = None
    invoice_number: str | None = None
    invoice_type: str | None = None
    issue_date: str | None = None
    due_date: str | None = None
    currency: str | None = None
    net_amount: str | int | float | None = None
    taxes: list[ModelTaxLine] = Field(default_factory=list)
    discounts: list[ModelDiscountLine] = Field(default_factory=list)
    total_amount: str | int | float | None = None
    line_items: list[ModelLineItem] = Field(default_factory=list)
    field_evidence: dict[str, ModelEvidence] = Field(default_factory=dict)
    confidence: dict[str, float] = Field(default_factory=dict)
    review_flags: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Normalized domain
# --------------------------------------------------------------------------


class Evidence(BaseModel):
    page: int | None = None
    excerpt: str | None = None
    bbox: list[float] | None = None

    @property
    def is_usable(self) -> bool:
        return bool(self.excerpt)


class TaxLine(BaseModel):
    tax_type: str | None = None
    rate: Decimal | None = None
    amount: Decimal | None = None


class DiscountLine(BaseModel):
    description: str | None = None
    amount: Decimal | None = None


class LineItem(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class Invoice(BaseModel):
    supplier_name: str | None = None
    supplier_tax_id: str | None = None
    invoice_number: str | None = None
    invoice_type: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    net_amount: Decimal | None = None
    taxes: list[TaxLine] = Field(default_factory=list)
    discounts: list[DiscountLine] = Field(default_factory=list)
    total_amount: Decimal | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    field_evidence: dict[str, Evidence] = Field(default_factory=dict)
    confidence: dict[str, float] = Field(default_factory=dict)
    model_flags: list[str] = Field(default_factory=list)
    # Raw textual values kept only to locate evidence in the PDF. Not persisted.
    raw_values: dict[str, str] = Field(default_factory=dict, exclude=True)

    def to_record(self) -> dict[str, Any]:
        """JSON-safe representation stored in ``extractions.normalized_data``."""
        return self.model_dump(mode="json", exclude={"raw_values"})

    @property
    def tax_total(self) -> Decimal:
        return sum((tax.amount or Decimal("0") for tax in self.taxes), Decimal("0"))

    @property
    def discount_total(self) -> Decimal:
        return sum((disc.amount or Decimal("0") for disc in self.discounts), Decimal("0"))

    @property
    def is_credit_note(self) -> bool:
        if not self.invoice_type:
            return False
        normalized = self.invoice_type.lower()
        return "crédito" in normalized or "credito" in normalized or normalized.startswith("nc")


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


class Flag(BaseModel):
    code: FlagCode
    severity: Severity
    field: str | None = None
    message: str
    meta: dict[str, Any] = Field(default_factory=dict)
    blocking: bool = False


class ValidationReport(BaseModel):
    flags: list[Flag] = Field(default_factory=list)
    totals: dict[str, str | None] = Field(default_factory=dict)
    checked_at: datetime | None = None

    @property
    def errors(self) -> list[Flag]:
        return [flag for flag in self.flags if flag.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Flag]:
        return [flag for flag in self.flags if flag.severity is Severity.WARNING]

    @property
    def infos(self) -> list[Flag]:
        return [flag for flag in self.flags if flag.severity is Severity.INFO]

    @property
    def blocking(self) -> list[Flag]:
        return [flag for flag in self.flags if flag.blocking]

    @property
    def is_approvable(self) -> bool:
        return not self.blocking

    def flag_fields(self) -> set[str]:
        return {flag.field for flag in self.flags if flag.field}

    def to_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class ExtractionRecord(BaseModel):
    """What the API returns for an extraction attempt."""

    id: str
    attempt_no: int
    is_active: bool
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    schema_valid: bool
    data: Invoice
    validation: ValidationReport
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    created_at: datetime
