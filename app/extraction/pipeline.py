"""Tiered invoice extraction orchestrator.

Runs extractors tier by tier (1 → 2 → 3). After each tier, all candidates gathered
so far are consolidated, validated, scored and reviewed; the next tier runs only if
the escalation policy says so (i.e. the result still needs review). Extractor
failures are isolated and recorded in provenance instead of failing the request.
"""
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from app.extraction.base import (ExtractionContext, ExtractionTier, ExtractorOutput,
                                 FieldExtractor)
from app.extraction.confidence import apply_validation_adjustments, overall_confidence
from app.extraction.consolidation import (LineItemSet, ScoredCandidate, consolidate_field,
                                          consolidate_line_items, score_candidate)
from app.extraction.fields import CRITICAL_FIELDS, FIELD_SPECS
from app.extraction.normalization.hints import infer_format_hints
from app.extraction.review import EscalationPolicy, ReviewPolicy
from app.extraction.validation import ValidationContext, run_validators
from app.schemas.document import DocumentRepresentation
from app.schemas.invoice import (DecimalField, EscalationInfo, ExtractionProvenance,
                                 ExtractorRun, FormatHints, InvoiceData,
                                 InvoiceExtractionResult)

PIPELINE_VERSION = "3.0.0"
logger = logging.getLogger(__name__)


@dataclass
class PipelineConfig:
    review_confidence_threshold: float = 0.80
    validation_tolerance: Decimal = Decimal("0.02")
    escalation_enabled: bool = True
    render_dpi: int | None = None
    critical_fields: tuple[str, ...] = CRITICAL_FIELDS


def _set_path(invoice: InvoiceData, path: str, value) -> None:
    *parents, leaf = path.split(".")
    obj = invoice
    for part in parents:
        obj = getattr(obj, part)
    setattr(obj, leaf, value)


class InvoiceExtractionPipeline:
    def __init__(self, extractors: Sequence[FieldExtractor], config: PipelineConfig | None = None,
                 clock: Callable[[], datetime] | None = None):
        self.extractors = sorted(extractors, key=lambda e: int(e.tier))
        self.config = config or PipelineConfig()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.review_policy = ReviewPolicy(self.config.review_confidence_threshold,
                                          self.config.critical_fields)
        self.escalation_policy = EscalationPolicy(self.config.escalation_enabled)

    def run(self, document: DocumentRepresentation, *, filename: str | None = None,
            include_document: bool = False) -> InvoiceExtractionResult:
        started = time.perf_counter()
        hints = infer_format_hints(page.text for page in document.pages)
        context = ExtractionContext(document=document, hints=hints,
                                    render_dpi=self.config.render_dpi)
        tiers = sorted({int(e.tier) for e in self.extractors})
        outputs: list[tuple[FieldExtractor, ExtractorOutput]] = []
        runs: list[ExtractorRun] = []
        executed: list[int] = []
        result: InvoiceExtractionResult | None = None
        for tier in tiers:
            if result is not None and not self.escalation_policy.should_escalate(result.review):
                break
            for extractor in (e for e in self.extractors if int(e.tier) == tier):
                runs.append(self._run_extractor(extractor, context, outputs))
            executed.append(tier)
            result = self._assemble(document, hints, outputs, runs, executed, tiers, started)
            context.previous_result = result
        if result is None:
            result = self._assemble(document, hints, outputs, runs, executed, tiers, started)
        if filename:
            result.filename = filename
        if include_document:
            result.document = document
        return result

    @staticmethod
    def _run_extractor(extractor: FieldExtractor, context: ExtractionContext,
                       outputs: list[tuple[FieldExtractor, ExtractorOutput]]) -> ExtractorRun:
        base = dict(extractor=extractor.name, version=extractor.version, tier=int(extractor.tier))
        if not extractor.supports(context):
            return ExtractorRun(**base, status="skipped")
        started = time.perf_counter()
        try:
            output = extractor.extract(context)
        except Exception as exc:  # isolate engine failures
            logger.exception("Extractor %s failed", extractor.identifier)
            return ExtractorRun(**base, status="failed", error=f"{type(exc).__name__}: {exc}",
                                duration_ms=round((time.perf_counter() - started) * 1000, 2))
        outputs.append((extractor, output))
        return ExtractorRun(**base, status="succeeded",
                            duration_ms=round((time.perf_counter() - started) * 1000, 2),
                            field_candidates=len(output.fields),
                            line_item_candidates=len(output.line_items),
                            warnings=output.warnings)

    def _assemble(self, document: DocumentRepresentation, hints: FormatHints,
                  outputs: list[tuple[FieldExtractor, ExtractorOutput]], runs: list[ExtractorRun],
                  executed: list[int], tiers: list[int], started: float) -> InvoiceExtractionResult:
        warnings: list[str] = list(document.processing_warnings)
        scored: dict[str, list[ScoredCandidate]] = defaultdict(list)
        for extractor, output in outputs:
            warnings.extend(output.warnings)
            for candidate in output.fields:
                spec = FIELD_SPECS.get(candidate.field)
                if spec is None:
                    warnings.append(f"UNKNOWN_FIELD: {extractor.identifier} emitted '{candidate.field}'.")
                    continue
                scored[candidate.field].append(score_candidate(
                    candidate, spec.kind, hints, extractor.identifier, int(extractor.tier),
                    extractor.trust))

        invoice = InvoiceData()
        conflicts = []
        for path, spec in FIELD_SPECS.items():
            fld, conflict = consolidate_field(path, spec.kind, scored.get(path, []))
            _set_path(invoice, path, fld)
            if conflict:
                conflicts.append(conflict)
        self._post_process(invoice)

        invoice.line_items, items_conflict = consolidate_line_items(
            [LineItemSet(e.identifier, int(e.tier), e.trust, o.line_items) for e, o in outputs], hints)
        if items_conflict:
            conflicts.append(items_conflict)

        report, findings = run_validators(ValidationContext(
            invoice=invoice, tolerance=self.config.validation_tolerance,
            today=self.clock().date(), required_fields=self.config.critical_fields))
        apply_validation_adjustments(invoice, findings)
        warnings = list(dict.fromkeys(warnings))
        review = self.review_policy.decide(invoice, report, conflicts, warnings)
        errors = sum(1 for i in report.issues if i.severity == "error")
        escalation = EscalationInfo(
            recommended=review.required and max(executed, default=0) < ExtractionTier.VLM,
            reasons=list(dict.fromkeys(r.code for r in review.reasons)),
            tiers_executed=list(executed), tiers_available=list(tiers))
        provenance = ExtractionProvenance(
            pipeline_version=PIPELINE_VERSION, processed_at=self.clock(),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            source_type=document.source_type, page_count=document.page_count,
            extractors=list(runs), format_hints=hints, escalation=escalation)
        return InvoiceExtractionResult(
            document_id=document.document_id, filename=document.filename,
            status="needs_review" if review.required else "completed",
            overall_confidence=overall_confidence(invoice, errors, self.config.critical_fields),
            invoice=invoice, validation=report, conflicts=conflicts, review=review,
            provenance=provenance, warnings=warnings)

    @staticmethod
    def _post_process(invoice: InvoiceData) -> None:
        discount = invoice.discount_total
        if discount.value is not None and discount.value < 0:
            discount.value = abs(discount.value)
            discount.issues.append("SIGN_NORMALIZED")
        due, paid = invoice.amount_due, invoice.amount_paid
        if (invoice.total_amount.value is None and due.value is not None
                and (paid.value is None or paid.value == 0)):
            # No grand total printed but nothing was paid: total equals amount due.
            invoice.total_amount = DecimalField(
                value=due.value, raw_value=due.raw_value, confidence=round(due.confidence * 0.85, 4),
                status="derived", method="derived", extractor=due.extractor, evidence=due.evidence,
                issues=["DERIVED_FROM_AMOUNT_DUE"])
