"""Extensibility: replaceable engines, tier escalation, failure isolation (no real VLM)."""
from datetime import datetime, timezone

import pytest

from app.extraction import (ExtractionContext, ExtractionTier, ExtractorOutput, ExtractorRegistry,
                            FieldCandidate, FieldExtractor, InvoiceExtractionPipeline,
                            PipelineConfig, build_default_registry)
from app.extraction.rules import RuleBasedExtractor
from app.schemas.invoice import SourceEvidence
from tests import invoice_factory as factory
from tests.invoice_factory import Text

NOW = datetime(2024, 7, 1, tzinfo=timezone.utc)


class FakeVlmExtractor(FieldExtractor):
    """Stands in for a future self-hosted VLM: returns pre-normalized values."""
    name = "fake_vlm"
    version = "0.0.1"
    tier = ExtractionTier.VLM

    def __init__(self, values=None, available=True):
        self.values = values or {}
        self.available = available
        self.calls = 0
        self.seen_previous = None

    def supports(self, context: ExtractionContext) -> bool:
        return self.available

    def extract(self, context: ExtractionContext) -> ExtractorOutput:
        self.calls += 1
        self.seen_previous = context.previous_result
        return ExtractorOutput(fields=[
            FieldCandidate(field=k, raw_value=str(v), value=v, confidence=0.9, method="vlm",
                           evidence=[SourceEvidence(page_number=1, text=str(v), text_source="vlm",
                                                    coordinate_space="normalized")])
            for k, v in self.values.items()])


class BrokenExtractor(FieldExtractor):
    name = "broken"
    version = "1"
    tier = ExtractionTier.OCR_LAYOUT

    def extract(self, context):
        raise RuntimeError("model crashed")


def _pipeline(*extractors, **config):
    return InvoiceExtractionPipeline(list(extractors), PipelineConfig(**config), clock=lambda: NOW)


def _doc(tmp_path, layout):
    return factory.document_from_pdf(factory.render_pdf(layout, tmp_path / "x.pdf"))


def _incomplete_layout():
    return factory.InvoiceLayout().add(
        Text(50, 60, "Acme Widgets Ltd", 16), Text(380, 300, "Total"),
        Text(545, 300, "120.00", right=True))


def test_no_escalation_when_tier1_result_is_clean(tmp_path):
    vlm = FakeVlmExtractor({"invoice_number": "SHOULD-NOT-BE-USED"})
    r = _pipeline(RuleBasedExtractor(), vlm).run(_doc(tmp_path, factory.us_invoice()))
    assert r.status == "completed" and vlm.calls == 0
    assert r.provenance.escalation.tiers_executed == [1]
    assert r.provenance.escalation.tiers_available == [1, 3]
    assert r.invoice.invoice_number.value == "INV-2024-0042"


def test_escalates_to_vlm_tier_and_merges_candidates(tmp_path):
    vlm = FakeVlmExtractor({"invoice_number": "AW-1001", "invoice_date": "2024-04-02",
                            "total_amount": "120.00", "vendor.name": "Acme Widgets Ltd"})
    r = _pipeline(RuleBasedExtractor(), vlm).run(_doc(tmp_path, _incomplete_layout()))
    assert vlm.calls == 1 and vlm.seen_previous is not None
    assert vlm.seen_previous.status == "needs_review"
    assert r.provenance.escalation.tiers_executed == [1, 3]
    inv = r.invoice
    assert inv.invoice_number.value == "AW-1001" and inv.invoice_number.method == "vlm"
    assert inv.invoice_number.extractor == "fake_vlm@0.0.1"
    assert str(inv.invoice_date.value) == "2024-04-02"
    # Agreement between rule tier and VLM on the total raises confidence.
    assert len(inv.total_amount.evidence) == 2
    assert r.status == "completed"


def test_escalation_can_be_disabled(tmp_path):
    vlm = FakeVlmExtractor({"invoice_number": "AW-1001"})
    r = _pipeline(RuleBasedExtractor(), vlm, escalation_enabled=False).run(
        _doc(tmp_path, _incomplete_layout()))
    assert vlm.calls == 0 and r.status == "needs_review"
    assert r.provenance.escalation.recommended is True


def test_unavailable_extractor_is_skipped(tmp_path):
    r = _pipeline(RuleBasedExtractor(), FakeVlmExtractor(available=False)).run(
        _doc(tmp_path, _incomplete_layout()))
    run = next(x for x in r.provenance.extractors if x.extractor == "fake_vlm")
    assert run.status == "skipped"


def test_failing_extractor_is_isolated(tmp_path):
    r = _pipeline(RuleBasedExtractor(), BrokenExtractor()).run(_doc(tmp_path, _incomplete_layout()))
    run = next(x for x in r.provenance.extractors if x.extractor == "broken")
    assert run.status == "failed" and "model crashed" in run.error
    assert r.invoice.total_amount.value is not None


def test_unknown_fields_are_ignored_with_warning(tmp_path):
    r = _pipeline(FakeVlmExtractor({"favourite_colour": "blue", "invoice_number": "X-1"})).run(
        _doc(tmp_path, _incomplete_layout()))
    assert any("favourite_colour" in w for w in r.warnings)
    assert r.invoice.invoice_number.value == "X-1"


def test_registry():
    registry = build_default_registry()
    assert registry.available() == ["rule_based"]
    assert isinstance(registry.create(["rule_based"])[0], RuleBasedExtractor)
    with pytest.raises(ValueError):
        registry.create(["missing"])
    custom = ExtractorRegistry()
    custom.register("fake_vlm", FakeVlmExtractor)
    with pytest.raises(ValueError):
        custom.register("fake_vlm", FakeVlmExtractor)
    custom.register("fake_vlm", lambda: FakeVlmExtractor({"x": 1}), replace=True)
    assert custom.create(["fake_vlm"])[0].values == {"x": 1}


def test_context_exposes_page_images_for_future_tiers():
    doc = factory.simulated_ocr_document(factory.receipt_invoice())
    ctx = ExtractionContext(document=doc, hints=None)
    assert ctx.page_images == {1: "page_1.png"}
