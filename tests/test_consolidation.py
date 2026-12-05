from decimal import Decimal

from app.extraction.base import CellCandidate, FieldCandidate, LineItemCandidate
from app.extraction.consolidation import (LineItemSet, combine_scores, consolidate_field,
                                          consolidate_line_items, score_candidate)
from app.extraction.fields import FieldKind
from app.schemas.invoice import FormatHints, SourceEvidence

HINTS = FormatHints()


def ev(text, conf=None, page=1):
    return SourceEvidence(page_number=page, text=text, text_source="native_pdf" if conf is None
                          else "tesseract", ocr_confidence=conf)


def cand(raw, conf=0.9, ocr=None, value=None, field="total_amount"):
    return FieldCandidate(field=field, raw_value=raw, value=value, confidence=conf,
                          evidence=[ev(raw, ocr)])


def scored(c, kind=FieldKind.AMOUNT, extractor="rules@1", tier=1, trust=1.0):
    return score_candidate(c, kind, HINTS, extractor, tier, trust)


def test_single_candidate():
    fld, conflict = consolidate_field("total_amount", FieldKind.AMOUNT, [scored(cand("$10.00"))])
    assert fld.value == Decimal("10.00") and fld.raw_value == "$10.00"
    assert fld.status == "extracted" and fld.confidence == 0.9 and conflict is None


def test_no_candidates_is_missing():
    fld, conflict = consolidate_field("total_amount", FieldKind.AMOUNT, [])
    assert fld.value is None and fld.status == "missing" and conflict is None


def test_unparseable_candidates_mark_field_invalid_not_guessed():
    fld, _ = consolidate_field("invoice_date", FieldKind.DATE,
                               [scored(cand("sometime soon", field="invoice_date"), FieldKind.DATE)])
    assert fld.value is None and fld.status == "invalid"
    assert fld.raw_value == "sometime soon" and "UNPARSEABLE_DATE" in fld.issues


def test_agreement_raises_confidence_but_is_capped():
    a, b = scored(cand("10.00", 0.8)), scored(cand("$10.00", 0.7))
    fld, conflict = consolidate_field("total_amount", FieldKind.AMOUNT, [a, b])
    assert conflict is None and fld.confidence == combine_scores([0.8, 0.7]) == 0.9
    assert len(fld.evidence) == 2


def test_ocr_confidence_lowers_score():
    s = scored(cand("10.00", 0.9, ocr=0.5))
    assert s.score == 0.45


def test_close_conflict_is_unresolved():
    fld, conflict = consolidate_field("total_amount", FieldKind.AMOUNT,
                                      [scored(cand("10.00", 0.9)), scored(cand("12.00", 0.85))])
    assert conflict and conflict.resolved is False
    assert fld.status == "conflict" and "UNRESOLVED_CONFLICT" in fld.issues
    assert fld.value == Decimal("10.00") and fld.alternatives[0].value == Decimal("12.00")
    assert fld.confidence < 0.6


def test_weak_rival_is_resolved_with_penalty():
    fld, conflict = consolidate_field("total_amount", FieldKind.AMOUNT,
                                      [scored(cand("10.00", 0.95)), scored(cand("99.00", 0.3))])
    assert conflict and conflict.resolved
    assert fld.status == "extracted" and fld.value == Decimal("10.00")
    assert 0.8 < fld.confidence < 0.95


def test_text_values_compare_case_insensitively():
    a = scored(cand("ACME GmbH", field="vendor.name"), FieldKind.TEXT)
    b = scored(cand("acme   gmbh", field="vendor.name"), FieldKind.TEXT)
    _, conflict = consolidate_field("vendor.name", FieldKind.TEXT, [a, b])
    assert conflict is None


def test_trust_and_tier_affect_ranking():
    rules = scored(cand("10.00", 0.8), extractor="rules@1", tier=1)
    vlm = scored(cand("", 0.9, value="12.00"), extractor="vlm@1", tier=3, trust=1.0)
    fld, conflict = consolidate_field("total_amount", FieldKind.AMOUNT, [rules, vlm])
    assert fld.value == Decimal("12.00") and fld.extractor == "vlm@1"
    assert conflict is not None


def _item(amount, conf=0.9):
    return LineItemCandidate(cells={"description": CellCandidate(raw_value="Thing"),
                                    "amount": CellCandidate(raw_value=amount)}, confidence=conf)


def test_line_item_sets_best_wins_and_disagreement_recorded():
    rules = LineItemSet("rules@1", 1, 1.0, [_item("10.00", 0.6), _item("5.00", 0.6)])
    vlm = LineItemSet("vlm@1", 3, 1.0, [_item("10.00", 0.9), _item("5.00", 0.9), _item("1.00", 0.9)])
    items, conflict = consolidate_line_items([rules, vlm], HINTS)
    assert len(items) == 3 and items[0].extractor == "vlm@1"
    assert items[2].amount.value == Decimal("1.00")
    assert conflict is not None and conflict.field == "line_items"


def test_invalid_line_item_cell_is_kept_as_invalid():
    cand_ = LineItemCandidate(cells={"description": CellCandidate(raw_value="Thing"),
                                     "amount": CellCandidate(raw_value="n/a")}, confidence=0.9)
    items, _ = consolidate_line_items([LineItemSet("r", 1, 1.0, [cand_])], HINTS)
    assert items[0].amount.value is None and items[0].amount.status == "invalid"
    assert "UNPARSEABLE_AMOUNT" in items[0].issues
