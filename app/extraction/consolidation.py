"""Merge candidates from all extractors into typed fields with conflict detection.

Candidate score = extractor confidence × text (OCR) confidence × normalization
confidence × extractor trust. Candidates with equal normalized values are grouped
(independent agreement raises confidence via a capped noisy-OR). If several distinct
values remain, a ``FieldConflict`` is recorded; it is *unresolved* (field status
``conflict`` → review) when the runner-up is within ``CONFLICT_RATIO`` of the winner.
"""
from dataclasses import dataclass
from decimal import Decimal
from math import prod
from typing import Any

from app.extraction.base import FieldCandidate, LineItemCandidate
from app.extraction.fields import LINE_ITEM_CELLS, FieldKind
from app.extraction.normalization.normalizer import NormalizedValue, normalize
from app.extraction.normalization.text import comparable_text
from app.schemas.invoice import (ConflictCandidate, DateField, DecimalField, ExtractedField,
                                 FieldConflict, FormatHints, LineItem,
                                 SourceEvidence, TextField)

CONFLICT_RATIO = 0.85
MAX_CONFIDENCE = 0.99
AGREEMENT_BONUS_CAP = 0.1


@dataclass
class ScoredCandidate:
    candidate: FieldCandidate
    normalized: NormalizedValue
    extractor: str
    tier: int
    score: float


def field_model(kind: FieldKind) -> type[ExtractedField]:
    if kind == FieldKind.DATE:
        return DateField
    if kind in (FieldKind.AMOUNT, FieldKind.QUANTITY, FieldKind.PERCENT):
        return DecimalField
    return TextField


def text_confidence(evidence: list[SourceEvidence]) -> float:
    confs = [e.ocr_confidence for e in evidence if e.ocr_confidence is not None]
    return sum(confs) / len(confs) if confs else 1.0


def clamp(value: float) -> float:
    return round(max(0.0, min(MAX_CONFIDENCE, value)), 4)


def combine_scores(scores: list[float]) -> float:
    """Capped noisy-OR: agreement helps, but never by more than AGREEMENT_BONUS_CAP."""
    best = max(scores)
    noisy = 1 - prod(1 - s for s in scores)
    return clamp(min(noisy, best + AGREEMENT_BONUS_CAP))


def score_candidate(candidate: FieldCandidate, kind: FieldKind, hints: FormatHints,
                    extractor: str, tier: int, trust: float) -> ScoredCandidate:
    normalized = normalize(kind, candidate.raw_value, hints, candidate.value)
    score = clamp(candidate.confidence * text_confidence(candidate.evidence)
                  * normalized.confidence * trust)
    return ScoredCandidate(candidate, normalized, extractor, tier, score)


def _value_key(value: Any):
    return comparable_text(value) if isinstance(value, str) else value


def _display(value: Any) -> str | None:
    return None if value is None else str(value)


def _dedupe(evidence: list[SourceEvidence]) -> list[SourceEvidence]:
    seen, out = set(), []
    for ev in evidence:
        key = (ev.page_number, ev.text, ev.text_source,
               tuple(ev.bbox.model_dump().values()) if ev.bbox else None)
        if key not in seen:
            seen.add(key)
            out.append(ev)
    return out


def consolidate_field(path: str, kind: FieldKind, scored: list[ScoredCandidate]
                      ) -> tuple[ExtractedField, FieldConflict | None]:
    model = field_model(kind)
    if not scored:
        return model(), None
    valid = [s for s in scored if s.normalized.value is not None]
    if not valid:
        best = max(scored, key=lambda s: s.candidate.confidence)
        issues = sorted({i for s in scored for i in s.normalized.issues})
        return model(raw_value=best.candidate.raw_value, status="invalid", method=best.candidate.method,
                     extractor=best.extractor, evidence=_dedupe(best.candidate.evidence),
                     issues=issues), None

    groups: dict[Any, list[ScoredCandidate]] = {}
    for s in valid:
        groups.setdefault(_value_key(s.normalized.value), []).append(s)
    ranked = sorted(groups.values(),
                    key=lambda g: (combine_scores([s.score for s in g]), max(s.tier for s in g)),
                    reverse=True)
    winner = ranked[0]
    rep = max(winner, key=lambda s: (s.score, s.tier))
    win_score = combine_scores([s.score for s in winner])
    issues = sorted({i for s in winner for i in s.normalized.issues})
    alternatives = []
    conflict = None
    status = "extracted"
    confidence = win_score
    if len(ranked) > 1:
        runner_reps = [max(g, key=lambda s: s.score) for g in ranked[1:]]
        runner_score = combine_scores([s.score for s in ranked[1]])
        ratio = runner_score / win_score if win_score else 1.0
        resolved = ratio < CONFLICT_RATIO
        confidence = clamp(win_score - 0.5 * runner_score * ratio)
        if not resolved:
            status = "conflict"
            issues.append("UNRESOLVED_CONFLICT")
        else:
            issues.append("RESOLVED_CONFLICT")
        alternatives = [dict(value=r.normalized.value, raw_value=r.candidate.raw_value,
                             confidence=combine_scores([s.score for s in g]), extractor=r.extractor,
                             evidence=_dedupe(r.candidate.evidence))
                        for r, g in zip(runner_reps, ranked[1:])]
        conflict = FieldConflict(
            field=path, resolved=resolved, chosen_value=_display(rep.normalized.value),
            candidates=[ConflictCandidate(value=_display(max(g, key=lambda s: s.score).normalized.value),
                                          raw_value=max(g, key=lambda s: s.score).candidate.raw_value,
                                          score=combine_scores([s.score for s in g]),
                                          extractor=max(g, key=lambda s: s.score).extractor,
                                          evidence=_dedupe([e for s in g for e in s.candidate.evidence]))
                        for g in ranked],
            message=(f"{len(ranked)} different values found for '{path}'; "
                     + ("highest-scoring value selected." if resolved
                        else "scores too close to choose reliably.")))
    return model(value=rep.normalized.value, raw_value=rep.candidate.raw_value,
                 confidence=confidence, status=status, method=rep.candidate.method,
                 extractor=rep.extractor,
                 evidence=_dedupe([e for s in winner for e in s.candidate.evidence]),
                 alternatives=alternatives, issues=issues), conflict


@dataclass
class LineItemSet:
    extractor: str
    tier: int
    trust: float
    items: list[LineItemCandidate]


def _build_line_item(index: int, cand: LineItemCandidate, extractor: str, trust: float,
                     hints: FormatHints) -> LineItem:
    item_conf = clamp(cand.confidence * text_confidence(cand.evidence) * trust)
    item = LineItem(line_number=index, confidence=item_conf, extractor=extractor,
                    evidence=_dedupe(cand.evidence))
    for cell_name, kind in LINE_ITEM_CELLS.items():
        cell = cand.cells.get(cell_name)
        if cell is None:
            continue
        norm = normalize(kind, cell.raw_value, hints, cell.value)
        model = field_model(kind)
        if norm.value is None:
            setattr(item, cell_name, model(raw_value=cell.raw_value, status="invalid",
                                           method=cand.method, extractor=extractor,
                                           evidence=cell.evidence, issues=norm.issues))
            item.issues.extend(norm.issues)
            continue
        conf = clamp(cand.confidence * trust * norm.confidence
                     * text_confidence(cell.evidence or cand.evidence))
        setattr(item, cell_name, model(value=norm.value, raw_value=cell.raw_value, confidence=conf,
                                       status="extracted", method=cand.method, extractor=extractor,
                                       evidence=cell.evidence, issues=norm.issues))
    return item


def consolidate_line_items(sets: list[LineItemSet], hints: FormatHints
                           ) -> tuple[list[LineItem], FieldConflict | None]:
    usable = [s for s in sets if s.items]
    if not usable:
        return [], None

    def set_score(s: LineItemSet) -> float:
        return sum(i.confidence * text_confidence(i.evidence) for i in s.items) / len(s.items) * s.trust

    ranked = sorted(usable, key=lambda s: (set_score(s), s.tier), reverse=True)
    best = ranked[0]
    items = [_build_line_item(i + 1, c, best.extractor, best.trust, hints)
             for i, c in enumerate(best.items)]
    conflict = None
    if len(ranked) > 1:
        def summary(s: LineItemSet) -> str:
            total = Decimal(0)
            for c in s.items:
                if "amount" in c.cells:
                    n = normalize(FieldKind.AMOUNT, c.cells["amount"].raw_value, hints, c.cells["amount"].value)
                    total += n.value or 0
            return f"{len(s.items)} items, sum {total}"
        summaries = {summary(s) for s in ranked}
        if len(summaries) > 1:
            conflict = FieldConflict(
                field="line_items", resolved=True, chosen_value=summary(best),
                candidates=[ConflictCandidate(value=summary(s), score=clamp(set_score(s)),
                                              extractor=s.extractor) for s in ranked],
                message="Extractors produced different line-item sets; highest-scoring set selected.")
    return items, conflict
