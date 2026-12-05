"""Label → value extraction for header and summary fields (same line or stacked below)."""
import re
from dataclasses import dataclass

from app.extraction.base import FieldCandidate
from app.extraction.fields import FieldKind
from app.extraction.layout import TextLine
from app.extraction.normalization.amounts import find_amounts, find_percentages
from app.extraction.normalization.currency import detect_currencies
from app.extraction.normalization.dates import find_dates
from app.extraction.normalization.text import (ACCOUNT_NUMBER_RE, EMAIL_RE, IBAN_RE,
                                               IDENTIFIER_RE, PHONE_RE, SWIFT_RE, TAX_ID_RE,
                                               normalize_tax_id)
from app.extraction.rules.labels import EMAIL, IGNORE, LABEL_SPECS, PHONE, TAX_ID, LabelSpec
from app.schemas.invoice import FormatHints

BELOW_FACTOR = 0.9
MIN_WEIGHT_FOR_BELOW = 0.65
#: Generic labels ("terms", "total", "date") only count at the start of a segment,
#: so they are not picked up from running prose ("... the terms of this agreement").
WEAK_LABEL_WEIGHT = 0.7
_SIGNATURE_PHRASE = re.compile(r"\s*for\s+\S", re.IGNORECASE)
_LEADING_NOISE = re.compile(r"[\s:#.\-–—=]*(?:(?:no|nr|number|n[°º])(?![A-Za-z])\.?\s*[:#]?\s*)?",
                            re.IGNORECASE)


@dataclass
class LabelMatch:
    spec: LabelSpec
    start: int
    end: int
    text: str


@dataclass
class ContactMention:
    """Tax ID / phone / email found via a label; assigned to a party later."""
    kind: str
    candidate: FieldCandidate
    line: TextLine
    label: str


def match_labels(text: str) -> list[LabelMatch]:
    raw = [LabelMatch(spec, m.start(), m.end(), m.group(0))
           for spec in LABEL_SPECS for m in spec.pattern.finditer(text) if m.end() > m.start()]
    raw.sort(key=lambda m: (-(m.end - m.start), -m.spec.weight, m.start))
    chosen: list[LabelMatch] = []
    for match in raw:
        if all(match.end <= c.start or match.start >= c.end for c in chosen):
            chosen.append(match)
    return sorted(chosen, key=lambda m: m.start)


def starts_with_label(text: str) -> bool:
    stripped = text.lstrip()
    offset = len(text) - len(stripped)
    return any(m.start == offset for m in match_labels(text))


@dataclass
class FoundValue:
    raw: str
    start: int
    end: int
    extra: dict


def find_value(kind: FieldKind, region: str, hints: FormatHints, *,
               anchored: bool = False) -> FoundValue | None:
    """Locate a value of ``kind`` in ``region``. ``anchored``: value must start the region."""
    noise = _LEADING_NOISE.match(region)
    offset = noise.end() if noise else 0
    body = region[offset:]
    found: FoundValue | None = None
    if kind == FieldKind.IDENTIFIER:
        m = IDENTIFIER_RE.search(body)
        if m and m.start() <= 1 and any(c.isdigit() for c in m.group(0)) and len(m.group(0)) <= 40 \
                and not find_dates(m.group(0)):
            found = FoundValue(m.group(0), m.start(), m.end(), {})
    elif kind == FieldKind.DATE:
        dates = find_dates(body, hints.date_order)
        if dates:
            found = FoundValue(dates[0].raw, dates[0].start, dates[0].end, {})
    elif kind == FieldKind.AMOUNT:
        amounts = find_amounts(body, hints.decimal_separator)
        if amounts:
            a = amounts[0] if anchored else amounts[-1]
            percents = find_percentages(region)  # offsets relative to region
            found = FoundValue(a.raw, a.start, a.end, {
                "percent": percents[0] if percents else None, "currency": a.currency})
    elif kind == FieldKind.PERCENT:
        percents = find_percentages(body)
        if percents:
            found = FoundValue(body[percents[0][1]:percents[0][2]], percents[0][1], percents[0][2], {})
    elif kind == FieldKind.CURRENCY:
        mentions = detect_currencies(body)
        if mentions:
            found = FoundValue(mentions[0].raw, mentions[0].start, mentions[0].end, {})
    elif kind == FieldKind.TEXT:
        text = body.split("   ")[0].strip()
        if sum(c.isalnum() for c in text) >= 2:
            found = FoundValue(text[:120], body.find(text), body.find(text) + len(text[:120]), {})
    elif kind == FieldKind.TAX_ID:
        m = TAX_ID_RE.search(body)
        if m and normalize_tax_id(m.group(0)):
            found = FoundValue(m.group(0).strip(), m.start(), m.start() + len(m.group(0).strip()), {})
    elif kind == FieldKind.PHONE:
        m = PHONE_RE.search(body)
        if m:
            found = FoundValue(m.group(0), m.start(), m.end(), {})
    elif kind == FieldKind.EMAIL:
        m = EMAIL_RE.search(body)
        if m:
            found = FoundValue(m.group(0), m.start(), m.end(), {})
    elif kind in (FieldKind.IBAN, FieldKind.SWIFT, FieldKind.ACCOUNT_NUMBER):
        regex = {FieldKind.IBAN: IBAN_RE, FieldKind.SWIFT: SWIFT_RE,
                 FieldKind.ACCOUNT_NUMBER: ACCOUNT_NUMBER_RE}[kind]
        m = regex.search(body)
        if m and m.start() <= 1 and (kind != FieldKind.ACCOUNT_NUMBER
                                     or sum(c.isdigit() for c in m.group(0)) >= 5):
            found = FoundValue(m.group(0), m.start(), m.end(), {})
    if found is None:
        return None
    if anchored and body[:found.start].strip(" :#.-–—=$€£"):
        return None
    found.start += offset
    found.end += offset
    return found


def _below_value(line: TextLine, match: LabelMatch, kind: FieldKind, hints: FormatHints,
                 lines_by_key: dict, excluded: set[int]):
    label_words = line.words_in_span(match.start, match.end)
    if not label_words:
        return None
    lx0, lx1 = min(w.x0 for w in label_words), max(w.x1 for w in label_words)
    h = line.height
    for other in lines_by_key[(line.page, line.source)]:
        if other.id in excluded or other.y0 <= line.y0 + 0.5 * h:
            continue
        if other.y0 - line.y1 > 2.5 * h:
            break
        for seg in other.segments:
            if seg.x0 < lx1 + h and seg.x1 > lx0 - h:
                seg_text = other.text[seg.start:seg.end]
                if starts_with_label(seg_text):
                    return None
                # "for ACME LLC" above "Authorised Signatory" is a signature line, not a value.
                if kind == FieldKind.TEXT and _SIGNATURE_PHRASE.match(seg_text):
                    return None
                found = find_value(kind, seg_text, hints, anchored=True)
                if found:
                    return other, seg.start + found.start, seg.start + found.end, found
                return None
    return None


def extract_labeled_fields(lines: list[TextLine], hints: FormatHints, excluded: set[int],
                           amount_excluded: frozenset[int] | set[int] = frozenset()):
    """Return (field candidates, contact mentions).

    ``excluded`` lines (tables) are skipped entirely; ``amount_excluded`` lines (party
    address blocks) are skipped for amount/percent labels only ("Total Plaza 5").
    """
    lines_by_key: dict[tuple[int, str], list[TextLine]] = {}
    for line in lines:
        lines_by_key.setdefault((line.page, line.source), []).append(line)
    for group in lines_by_key.values():
        group.sort(key=lambda ln: ln.y0)

    candidates: list[FieldCandidate] = []
    contacts: list[ContactMention] = []
    for line in lines:
        if line.id in excluded:
            continue
        matches = match_labels(line.text)
        for index, match in enumerate(matches):
            spec = match.spec
            if spec.field == IGNORE or spec.kind is None:
                continue
            if line.id in amount_excluded and spec.kind in (FieldKind.AMOUNT, FieldKind.PERCENT):
                continue
            seg_index = line.segment_at(match.start)
            seg = line.segments[seg_index]
            if spec.weight < WEAK_LABEL_WEIGHT and line.text[seg.start:match.start].strip():
                continue
            end = matches[index + 1].start if index + 1 < len(matches) else len(line.text)
            limit_seg = min(seg_index + 2, len(line.segments) - 1)
            end = min(end, line.segments[limit_seg].end)
            region = line.text[match.end:end]
            # Header-row style ("Terms   Ship Via" with values on the next row): the label
            # fills its own segment and has no colon, so the value is expected below it.
            own_rest = line.text[match.end:min(seg.end, end)]
            header_style = (spec.kind != FieldKind.AMOUNT and not own_rest.strip()
                            and ":" not in line.text[match.end:match.end + 2])
            found, below = None, None
            weak_text = spec.kind == FieldKind.TEXT and spec.weight < MIN_WEIGHT_FOR_BELOW
            if header_style and (spec.weight >= MIN_WEIGHT_FOR_BELOW or weak_text):
                below = _below_value(line, match, spec.kind, hints, lines_by_key, excluded)
                if below is None and weak_text:
                    continue  # a bare weak label in a header row never reads sideways
            if below is None:
                found = find_value(spec.kind, region, hints)
            source_line, factor = line, 1.0
            if below is not None:
                source_line, start, stop, found = below
                factor = BELOW_FACTOR
            elif found:
                start, stop = match.end + found.start, match.end + found.end
            elif not region.strip(" :#.-–—=") and spec.weight >= MIN_WEIGHT_FOR_BELOW:
                below = _below_value(line, match, spec.kind, hints, lines_by_key, excluded)
                if not below:
                    continue
                source_line, start, stop, found = below
                factor = BELOW_FACTOR
            else:
                continue
            evidence = source_line.evidence(start, stop, label=match.text.strip())
            if evidence is None:
                continue
            candidate = FieldCandidate(field=spec.field, raw_value=found.raw,
                                       confidence=round(spec.weight * factor, 4),
                                       evidence=[evidence])
            if spec.field in (TAX_ID, PHONE, EMAIL):
                contacts.append(ContactMention(spec.field, candidate, source_line, match.text))
                continue
            candidates.append(candidate)
            if spec.kind == FieldKind.AMOUNT and factor == 1.0 and not found.extra.get("currency"):
                for mention in detect_currencies(region):
                    cur_ev = line.evidence(match.end + mention.start, match.end + mention.end,
                                           label=match.text.strip())
                    if cur_ev:
                        candidates.append(FieldCandidate(field="currency", raw_value=mention.raw,
                                                         confidence=round(0.85 * mention.confidence, 4),
                                                         evidence=[cur_ev]))
                    break
            percent = found.extra.get("percent")
            if spec.field == "tax_total" and percent and factor == 1.0:
                pct_ev = line.evidence(match.end + percent[1], match.end + percent[2],
                                       label=match.text.strip())
                if pct_ev:
                    candidates.append(FieldCandidate(
                        field="tax_rate", raw_value=pct_ev.text, confidence=0.85,
                        evidence=[pct_ev]))
    return candidates, contacts
