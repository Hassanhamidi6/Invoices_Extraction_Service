"""Versioned, engine-agnostic invoice extraction schema (public API contract).

Conventions
-----------
* Every business field is an ``ExtractedField``: normalized ``value``, original
  ``raw_value``, calibrated-later ``confidence``, ``status`` and ``evidence``.
* Unknown values stay ``null`` (status ``missing``/``invalid``); nothing is invented.
  The only computed values are explicitly marked ``status="derived"``.
* Money/quantities are ``Decimal`` and serialize to JSON *strings* to avoid float
  rounding. Dates serialize as ISO-8601 (``YYYY-MM-DD``). Currency is ISO 4217.
* ``discount_total`` is a positive magnitude that is subtracted from the subtotal.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

from app.schemas.document import BoundingBox, DocumentRepresentation

INVOICE_SCHEMA_VERSION = "1.1.0"  # 1.1.0: added invoice.bank_details

T = TypeVar("T")

ExtractionMethod = Literal["rule", "layout_model", "vlm", "derived", "manual"]
FieldStatus = Literal["extracted", "derived", "conflict", "invalid", "missing"]
Severity = Literal["info", "warning", "error"]
ResultStatus = Literal["completed", "needs_review"]


class SourceEvidence(BaseModel):
    """Where a value came from. Coordinates keep their native coordinate space."""
    page_number: int = Field(ge=1)
    bbox: BoundingBox | None = None
    coordinate_space: Literal["pdf_points", "rendered_pixels", "normalized"] | None = None
    text: str = Field(description="Exact source text covered by this evidence.")
    text_source: str = Field(description="Text producer, e.g. native_pdf, tesseract, vlm.")
    ocr_confidence: float | None = Field(default=None, ge=0, le=1)
    label: str | None = Field(default=None, description="Anchor label, e.g. 'Invoice No:'.")


class FieldAlternative(BaseModel, Generic[T]):
    """A competing candidate value that was not selected."""
    value: T | None = None
    raw_value: str | None = None
    confidence: float = Field(ge=0, le=1)
    extractor: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)


class ExtractedField(BaseModel, Generic[T]):
    value: T | None = None
    raw_value: str | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    status: FieldStatus = "missing"
    method: ExtractionMethod | None = None
    extractor: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)
    alternatives: list[FieldAlternative[T]] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


TextField = ExtractedField[str]
DateField = ExtractedField[date]
DecimalField = ExtractedField[Decimal]


class Party(BaseModel):
    name: TextField = Field(default_factory=TextField)
    address: TextField = Field(default_factory=TextField)
    tax_id: TextField = Field(default_factory=TextField)
    email: TextField = Field(default_factory=TextField)
    phone: TextField = Field(default_factory=TextField)


class BankDetails(BaseModel):
    """Payee bank account printed on the invoice (for paying it)."""
    bank_name: TextField = Field(default_factory=TextField)
    account_name: TextField = Field(default_factory=TextField,
                                    description="Account holder / beneficiary name.")
    account_number: TextField = Field(default_factory=TextField)
    iban: TextField = Field(default_factory=TextField,
                            description="Compact uppercase IBAN; checksum verified.")
    swift_code: TextField = Field(default_factory=TextField, description="SWIFT/BIC code.")
    branch: TextField = Field(default_factory=TextField)


class LineItem(BaseModel):
    line_number: int = Field(ge=1)
    description: TextField = Field(default_factory=TextField)
    quantity: DecimalField = Field(default_factory=DecimalField)
    unit_price: DecimalField = Field(default_factory=DecimalField)
    tax_rate: DecimalField = Field(default_factory=DecimalField,
                                   description="Percent, e.g. 19 for 19%.")
    amount: DecimalField = Field(default_factory=DecimalField)
    confidence: float = Field(default=0.0, ge=0, le=1)
    extractor: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class InvoiceData(BaseModel):
    invoice_number: TextField = Field(default_factory=TextField)
    purchase_order_number: TextField = Field(default_factory=TextField)
    invoice_date: DateField = Field(default_factory=DateField)
    due_date: DateField = Field(default_factory=DateField)
    payment_terms: TextField = Field(default_factory=TextField)
    currency: TextField = Field(default_factory=TextField, description="ISO 4217 code.")
    vendor: Party = Field(default_factory=Party)
    customer: Party = Field(default_factory=Party)
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: DecimalField = Field(default_factory=DecimalField)
    discount_total: DecimalField = Field(default_factory=DecimalField)
    tax_total: DecimalField = Field(default_factory=DecimalField)
    tax_rate: DecimalField = Field(default_factory=DecimalField,
                                   description="Invoice-level percent, if single rate.")
    shipping_total: DecimalField = Field(default_factory=DecimalField)
    total_amount: DecimalField = Field(default_factory=DecimalField)
    amount_paid: DecimalField = Field(default_factory=DecimalField)
    amount_due: DecimalField = Field(default_factory=DecimalField)
    bank_details: BankDetails = Field(default_factory=BankDetails)


class ValidationIssue(BaseModel):
    code: str
    severity: Severity
    message: str
    fields: list[str] = Field(default_factory=list)
    expected: str | None = None
    actual: str | None = None


class ValidationCheckResult(BaseModel):
    code: str
    passed: bool
    fields: list[str] = Field(default_factory=list)


class ValidationReport(BaseModel):
    passed: bool = True
    issues: list[ValidationIssue] = Field(default_factory=list)
    checks: list[ValidationCheckResult] = Field(default_factory=list)


class ConflictCandidate(BaseModel):
    value: str | None
    raw_value: str | None = None
    score: float = Field(ge=0, le=1)
    extractor: str | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list)


class FieldConflict(BaseModel):
    field: str
    resolved: bool
    chosen_value: str | None
    candidates: list[ConflictCandidate]
    message: str


class ReviewReason(BaseModel):
    code: str
    message: str
    field: str | None = None


class ReviewDecision(BaseModel):
    required: bool = False
    reasons: list[ReviewReason] = Field(default_factory=list)


class FormatHints(BaseModel):
    """Document-level locale evidence used to resolve ambiguous dates/numbers."""
    decimal_separator: Literal[".", ","] | None = None
    date_order: Literal["DMY", "MDY"] | None = None
    date_order_confidence: float = Field(default=0.0, ge=0, le=1)
    evidence: dict[str, Any] = Field(default_factory=dict)


class ExtractorRun(BaseModel):
    extractor: str
    version: str
    tier: int
    status: Literal["succeeded", "failed", "skipped"]
    duration_ms: float = 0.0
    field_candidates: int = 0
    line_item_candidates: int = 0
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class EscalationInfo(BaseModel):
    recommended: bool = False
    reasons: list[str] = Field(default_factory=list)
    tiers_executed: list[int] = Field(default_factory=list)
    tiers_available: list[int] = Field(default_factory=list)


class ExtractionProvenance(BaseModel):
    schema_version: str = INVOICE_SCHEMA_VERSION
    pipeline_version: str
    processed_at: datetime
    duration_ms: float
    source_type: str
    page_count: int
    extractors: list[ExtractorRun] = Field(default_factory=list)
    format_hints: FormatHints = Field(default_factory=FormatHints)
    escalation: EscalationInfo = Field(default_factory=EscalationInfo)


class InvoiceExtractionResult(BaseModel):
    schema_version: str = INVOICE_SCHEMA_VERSION
    document_id: str
    filename: str
    status: ResultStatus
    overall_confidence: float = Field(ge=0, le=1)
    invoice: InvoiceData
    validation: ValidationReport
    conflicts: list[FieldConflict] = Field(default_factory=list)
    review: ReviewDecision
    provenance: ExtractionProvenance
    warnings: list[str] = Field(default_factory=list)
    document: DocumentRepresentation | None = Field(
        default=None, description="Raw Phase 1/2 representation (opt-in).")
