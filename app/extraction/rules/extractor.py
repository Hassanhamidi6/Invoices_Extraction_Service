"""Tier-1 deterministic extractor: native/OCR text + layout geometry + label rules."""
from collections import defaultdict

from app.extraction.base import (ExtractionContext, ExtractionTier, ExtractorOutput,
                                 FieldCandidate, FieldExtractor)
from app.extraction.layout import build_lines, join_stacked_labels
from app.extraction.normalization.amounts import parse_amount
from app.extraction.normalization.currency import detect_currencies, detect_currency_words
from app.extraction.normalization.hints import US_ADDRESS_RE
from app.extraction.rules.bank import filter_bank_candidates, unlabeled_iban_candidates
from app.extraction.rules.labeled import extract_labeled_fields
from app.extraction.rules.parties import find_blocks, party_candidates
from app.extraction.rules.tables import extract_line_items
from app.extraction.fields import FIELD_SPECS, FieldKind


class RuleBasedExtractor(FieldExtractor):
    name = "rule_based"
    version = "1.0.0"
    tier = ExtractionTier.NATIVE_RULES

    def extract(self, context: ExtractionContext) -> ExtractorOutput:
        lines = join_stacked_labels(build_lines(context.document, render_dpi=context.render_dpi))
        if not lines:
            return ExtractorOutput(warnings=["NO_TEXT: document contains no extractable text."])
        hints = context.hints
        items, table_ids, table_meta = extract_line_items(lines, hints)
        blocks = find_blocks(lines, table_ids)
        block_ids = {ln.id for b in blocks for ln in b.lines}
        fields, contacts = extract_labeled_fields(lines, hints, table_ids, block_ids)
        fields += party_candidates(lines, blocks, contacts)
        fields = filter_bank_candidates(fields, lines)
        fields += unlabeled_iban_candidates(lines, fields)
        fields += self._currency_candidates(fields, items, lines, hints, table_ids)
        warnings = []
        if not items:
            warnings.append("NO_LINE_ITEMS: no line-item table was recognized.")
        return ExtractorOutput(
            fields=fields, line_items=items, warnings=warnings,
            metadata={"lines": len(lines), "sources": sorted({ln.source for ln in lines}),
                      **table_meta})

    @staticmethod
    def _currency_candidates(fields, items, lines, hints, table_ids=frozenset()) -> list[FieldCandidate]:
        """Vote on currency from symbols/codes attached to extracted amounts."""
        has_explicit = any(c.field == "currency" for c in fields)
        votes: dict[str, list] = defaultdict(list)
        sources = [(c.raw_value, c.evidence) for c in fields
                   if FIELD_SPECS.get(c.field) and FIELD_SPECS[c.field].kind == FieldKind.AMOUNT]
        for item in items:
            for key in ("unit_price", "amount"):
                if key in item.cells:
                    sources.append((item.cells[key].raw_value, item.cells[key].evidence))
        for raw, evidence in sources:
            parsed = parse_amount(raw, hints.decimal_separator)
            if parsed and parsed.currency:
                conf = max((m.confidence for m in detect_currencies(raw)
                            if m.code == parsed.currency), default=0.8)
                votes[parsed.currency].append((conf, raw, evidence))
        out = []
        if votes:
            for code, entries in votes.items():
                base = max(e[0] for e in entries)
                conf = min(0.97, base + 0.03 * (len(entries) - 1))
                evidence = [ev for e in entries[:3] for ev in e[2]]
                out.append(FieldCandidate(field="currency", raw_value=code, confidence=round(conf, 4),
                                          evidence=evidence, notes=[f"{len(entries)} amount(s)"]))
            return out
        if has_explicit:
            return []
        # Currency spelled out in words ("... IN SAUDI ARABIA RIYAL ONLY").
        for line in lines:
            for mention in detect_currency_words(line.text):
                ev = line.evidence(mention.start, mention.end)
                if ev:
                    out.append(FieldCandidate(field="currency", raw_value=mention.code,
                                              confidence=round(0.85 * mention.confidence, 4),
                                              evidence=[ev], notes=["currency written in words"]))
        if out:
            return [max(out, key=lambda c: c.confidence)]
        # Weak fallback: standalone ISO code mentions outside the line-item table (item
        # descriptions such as "RUB BATH MAT" or "CAD DRAWINGS" are not currencies).
        for line in lines:
            if line.id in table_ids:
                continue
            for mention in detect_currencies(line.text):
                if mention.raw.isalpha():
                    ev = line.evidence(mention.start, mention.end)
                    if ev:
                        out.append(FieldCandidate(field="currency", raw_value=mention.code,
                                                  confidence=0.5, evidence=[ev]))
        if out:
            return out[:1]
        # Last resort: no currency printed at all, but a US postal address ("NJ 07003").
        for line in lines:
            m = US_ADDRESS_RE.search(line.text)
            ev = line.evidence(m.start(), m.end(), label="US address") if m else None
            if ev:
                return [FieldCandidate(field="currency", raw_value="USD", confidence=0.6,
                                       evidence=[ev], notes=["inferred from a US address"])]
        return []
