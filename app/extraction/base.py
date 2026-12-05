"""Engine-agnostic extractor contract shared by all tiers.

Tier 1 (native text + rules), tier 2 (OCR + layout model) and tier 3 (self-hosted
VLM) all implement ``FieldExtractor``. Extractors only *find* candidate values with
evidence; normalization, conflict resolution, validation, confidence scoring and
review decisions are shared and live outside the extractors, so engines can be
swapped without changing the output contract.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from app.schemas.document import DocumentRepresentation
from app.schemas.invoice import (ExtractionMethod, FormatHints,
                                 InvoiceExtractionResult, SourceEvidence)


class ExtractionTier(IntEnum):
    NATIVE_RULES = 1
    OCR_LAYOUT = 2
    VLM = 3


class FieldCandidate(BaseModel):
    """One candidate value for a field path from ``app.extraction.fields.FIELD_SPECS``."""
    field: str
    raw_value: str
    value: Any = Field(default=None, description=(
        "Optional pre-normalized value (e.g. from a VLM). It is still re-validated."))
    confidence: float = Field(ge=0, le=1, description="Extractor's own confidence.")
    evidence: list[SourceEvidence] = Field(default_factory=list)
    method: ExtractionMethod = "rule"
    notes: list[str] = Field(default_factory=list)


class CellCandidate(BaseModel):
    raw_value: str
    value: Any = None
    evidence: list[SourceEvidence] = Field(default_factory=list)


class LineItemCandidate(BaseModel):
    """Cells keyed by ``app.extraction.fields.LINE_ITEM_CELLS``."""
    cells: dict[str, CellCandidate]
    confidence: float = Field(ge=0, le=1)
    evidence: list[SourceEvidence] = Field(default_factory=list)
    method: ExtractionMethod = "rule"


class ExtractorOutput(BaseModel):
    fields: list[FieldCandidate] = Field(default_factory=list)
    line_items: list[LineItemCandidate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass
class ExtractionContext:
    document: DocumentRepresentation
    hints: FormatHints
    render_dpi: int | None = None
    previous_result: InvoiceExtractionResult | None = None
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def page_images(self) -> dict[int, str]:
        """Rendered page images (for OCR/VLM tiers), keyed by page number."""
        return {p.page_number: p.rendered_image for p in self.document.pages
                if p.rendered_image}


class FieldExtractor(ABC):
    name: ClassVar[str]
    version: ClassVar[str]
    tier: ClassVar[ExtractionTier]
    #: Multiplier applied to this extractor's candidate scores during consolidation.
    trust: float = 1.0

    @property
    def identifier(self) -> str:
        return f"{self.name}@{self.version}"

    def supports(self, context: ExtractionContext) -> bool:
        """Return False to skip this extractor for a document (e.g. GPU unavailable)."""
        return True

    @abstractmethod
    def extract(self, context: ExtractionContext) -> ExtractorOutput:
        raise NotImplementedError
