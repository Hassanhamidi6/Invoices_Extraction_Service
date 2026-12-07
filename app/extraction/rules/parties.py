"""Vendor / customer block extraction.

* Labeled blocks ("Bill To:", "From:", "Supplier:", "Customer:" ...) are
  followed down while lines stay left-aligned with the label and vertically close.
* Without a vendor label, the most prominent (largest font) text in the top region
  of page 1 is used as a *low-confidence* vendor name, corroborated by legal-form
  suffixes (GmbH, Ltd, Inc ...) and matching e-mail domains.
* Tax IDs, phones and e-mails are attached to the block that contains them;
  unattached ones default to the vendor with reduced confidence.
"""
import re
from dataclasses import dataclass, field

from app.extraction.base import FieldCandidate
from app.extraction.layout import LayoutWord, TextLine, evidence_from_words, primary_source
from app.extraction.normalization.amounts import find_amounts
from app.extraction.normalization.dates import find_dates
from app.extraction.normalization.text import EMAIL_RE, PHONE_RE
from app.extraction.rules.labeled import ContactMention, match_labels, starts_with_label
from app.extraction.rules.labels import (CUSTOMER_BLOCK_RE, EMAIL, LEGAL_SUFFIX_RE,
                                         OTHER_BLOCK_RE, PHONE, TAX_ID, TITLE_RE,
                                         VENDOR_BLOCK_RE)

MAX_BLOCK_LINES = 7
LABELED_BLOCK_CONFIDENCE = 0.85
_CUSTOMER_HINT = re.compile(r"customer|client|buyer|your", re.IGNORECASE)
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_KIND_TO_FIELD = {TAX_ID: "tax_id", PHONE: "phone", EMAIL: "email"}
_ADDRESS_FIELD_RE = re.compile(r"(?:address|addr\.?|street|city|state|country|location|region|zip|"
                               r"postal\s*code)\s*:(?=\s|$)", re.IGNORECASE)
_SIGNATURE_FOR_RE = re.compile(r"for\s*:?\s+(.+)$", re.IGNORECASE)
_SIGNATORY_RE = re.compile(r"authori[sz]ed\s+signator(?:y|ies)|authori[sz]ed\s+signature", re.IGNORECASE)
SIGNATURE_BOOST = 0.15
SIGNATURE_ONLY_CONFIDENCE = 0.6


@dataclass
class Block:
    party: str  # vendor | customer | other
    page: int
    source: str
    label: str | None
    rows: list[list[LayoutWord]] = field(default_factory=list)
    lines: list[TextLine] = field(default_factory=list)
    confidence: float = LABELED_BLOCK_CONFIDENCE

    def contains(self, line: TextLine) -> bool:
        if not self.rows or line.page != self.page or line.source != self.source:
            return False
        words = [w for row in self.rows for w in row]
        h = line.height
        y0, y1 = min(w.y0 for w in words), max(w.y1 for w in words)
        x0, x1 = min(w.x0 for w in words), max(w.x1 for w in words)
        yc = (line.y0 + line.y1) / 2
        return y0 - 0.5 * h <= yc <= y1 + 0.5 * h and any(x0 - h <= w.x0 <= x1 + h for w in line.words)


def _row_text(row: list[LayoutWord]) -> str:
    return " ".join(w.text for w in row).strip(" :")


def _is_contact_text(text: str) -> bool:
    return bool(EMAIL_RE.search(text) or _URL_RE.search(text)
                or any(m.spec.field in (TAX_ID, PHONE, EMAIL) for m in match_labels(text)))


def block_label(text: str):
    """Return (party, regex match) if ``text`` starts with a block label."""
    stripped = text.lstrip()
    for party, regex in (("customer", CUSTOMER_BLOCK_RE), ("vendor", VENDOR_BLOCK_RE),
                         ("other", OTHER_BLOCK_RE)):
        m = regex.match(stripped)
        if not m:
            continue
        core = len(m.group(0).rstrip(" :"))
        # A longer field label at the same position wins ("Customer No:" is not a block).
        if any(lm.start == 0 and lm.end > core for lm in match_labels(stripped)):
            return None
        return party, m
    return None


def _collect_block(party: str, line: TextLine, seg_index: int, label_end: int,
                   ordered: list[TextLine], excluded: set[int], label: str | None,
                   last_seg_index: int | None = None) -> Block:
    seg = line.segments[seg_index]
    last = line.segments[seg_index if last_seg_index is None else last_seg_index]
    block = Block(party, line.page, line.source, label)
    first_words = [w for w, (s, e) in zip(line.words, line.spans) if s >= label_end and e <= last.end]
    if first_words:
        block.rows.append(first_words)
    block.lines.append(line)
    anchor_x, anchor_x1, h = seg.x0, last.x1, line.height
    # An unlabeled letterhead is often right-aligned or centred rather than left-aligned.
    flexible = label is None
    anchor_c = (anchor_x + anchor_x1) / 2
    prev_y1 = line.y1
    for other in ordered:
        if other.y0 <= line.y0 + 0.5 * h:
            continue
        if other.id in excluded or other.y0 - prev_y1 > 1.8 * max(h, other.height):
            break
        aligned = [s for s in other.segments
                   if abs(s.x0 - anchor_x) <= 1.5 * h
                   # value indented beneath its label ("Sold To :" / "   JERSEY PLAZA LLC")
                   or (not flexible and anchor_x <= s.x0 <= anchor_x1)
                   or (flexible and (abs(s.x1 - anchor_x1) <= 1.5 * h
                                     or abs((s.x0 + s.x1) / 2 - anchor_c) <= 1.5 * h))]
        if not aligned:
            continue
        seg_text = other.text[aligned[0].start:aligned[0].end]
        if block_label(seg_text) or (starts_with_label(seg_text) and not _is_contact_text(seg_text)):
            break
        block.rows.append(aligned[0].words)
        block.lines.append(other)
        prev_y1 = other.y1
        if len(block.rows) >= MAX_BLOCK_LINES:
            break
    return block


def _vendor_from_header(lines: list[TextLine], blocks: list[Block], excluded: set[int]) -> Block | None:
    if not lines:
        return None
    first_page = min(ln.page for ln in lines)
    source = primary_source(lines, first_page)
    page_lines = sorted((ln for ln in lines if ln.page == first_page and ln.source == source),
                        key=lambda ln: ln.y0)
    heights = sorted(w.height for ln in page_lines for w in ln.words)
    if not heights:
        return None
    median_h = heights[len(heights) // 2]
    best = None

    def name_like(line: TextLine, seg) -> bool:
        text = line.text[seg.start:seg.end]
        return not (sum(c.isalpha() for c in text) < 2 or "\ufffd" in text
                    or TITLE_RE.fullmatch(text.strip())
                    or starts_with_label(text) or block_label(text) or _is_contact_text(text)
                    or find_dates(text) or find_amounts(text) or PHONE_RE.search(text))

    def size_of(seg) -> float:
        return sorted(w.height for w in seg.words)[len(seg.words) // 2]

    for line in page_lines:
        if line.id in excluded or line.y0 > 0.35 * line.page_height:
            continue
        if any(b.contains(line) for b in blocks):
            continue
        for seg in line.segments:
            if not name_like(line, seg):
                continue
            key = (round(size_of(seg), 1), -line.y0)
            if best is None or key > best[0]:
                best = (key, line, seg)
    if best is None:
        return None
    (size, _), line, seg = best
    first = last = line.segments.index(seg)
    # Logo-sized words are often widely spaced ("Mega      Sales"): join neighbouring
    # segments of the same size into one name.
    while last + 1 < len(line.segments):
        nxt = line.segments[last + 1]
        if (name_like(line, nxt) and 0.75 <= size_of(nxt) / size <= 1.33
                and nxt.x0 - line.segments[last].x1 <= 1.5 * size):
            last += 1
        else:
            break
    block = _collect_block("vendor", line, first, seg.start, page_lines,
                           excluded, label=None, last_seg_index=last)
    block.confidence = 0.65 if size >= 1.2 * median_h else 0.45
    if LEGAL_SUFFIX_RE.search(line.text[seg.start:line.segments[last].end]):
        block.confidence += 0.2  # large letterhead + legal form ("... CORP.") is strong evidence
    return block


def find_blocks(lines: list[TextLine], excluded: set[int]) -> list[Block]:
    """Locate the first vendor/customer block (labeled or inferred) plus 'other' blocks."""
    ordered: dict[tuple[int, str], list[TextLine]] = {}
    for line in lines:
        ordered.setdefault((line.page, line.source), []).append(line)
    for group in ordered.values():
        group.sort(key=lambda ln: ln.y0)

    found: dict[str, Block] = {}
    others: list[Block] = []
    for line in sorted(lines, key=lambda ln: (ln.page, ln.source != "native_pdf", ln.y0)):
        if line.id in excluded:
            continue
        for index, seg in enumerate(line.segments):
            seg_text = line.text[seg.start:seg.end]
            match = block_label(seg_text)
            if not match:
                continue
            party, m = match
            offset = len(seg_text) - len(seg_text.lstrip())
            label_end = seg.start + offset + m.end()
            value_index = index
            if not seg_text[offset + m.end():].strip() and index + 1 < len(line.segments):
                # Label alone in its segment with the value beside it, in its own column
                # ("BILL TO      JERSEY PLAZA LLC" / "12 ARLINGTON AVE" below the value).
                nxt = line.segments[index + 1]
                nxt_text = line.text[nxt.start:nxt.end]
                if not block_label(nxt_text) and not starts_with_label(nxt_text) \
                        and sum(c.isalpha() for c in nxt_text) >= 2:
                    value_index, label_end = index + 1, nxt.start
            block = _collect_block(party, line, value_index, label_end,
                                   ordered[(line.page, line.source)], excluded,
                                   label=m.group(0).strip(" :"))
            if party == "other":
                others.append(block)
            elif party not in found and block.rows:
                found[party] = block
    if "vendor" not in found:
        inferred = _vendor_from_header(lines, list(found.values()) + others, excluded)
        if inferred and inferred.rows:
            found["vendor"] = inferred
    return list(found.values()) + others


def _block_candidates(block: Block) -> list[FieldCandidate]:
    rows = [r for r in block.rows if _row_text(r)]
    name_row = next((r for r in rows if not _is_contact_text(_row_text(r))), None)
    if name_row is None:
        return []
    out = [FieldCandidate(field=f"{block.party}.name", raw_value=_row_text(name_row),
                          confidence=round(block.confidence, 4),
                          evidence=[evidence_from_words(name_row, label=block.label)])]
    address_rows = []
    for row in rows[rows.index(name_row) + 1:]:
        text = _row_text(row)
        if _is_contact_text(text) or PHONE_RE.fullmatch(text):
            continue
        # "Address : ..." / "Country : ..." rows: keep only the value part.
        m = _ADDRESS_FIELD_RE.match(" ".join(w.text for w in row))
        if m:
            consumed = len(m.group(0).split())
            row = row[consumed:] if consumed < len(row) else []
            if not _row_text(row):
                continue
        address_rows.append(row)
    if address_rows:
        out.append(FieldCandidate(
            field=f"{block.party}.address", raw_value=", ".join(_row_text(r) for r in address_rows),
            confidence=round(block.confidence * 0.9, 4),
            evidence=[evidence_from_words(r, label=block.label) for r in address_rows]))
    return out


def _signature_vendor(lines: list[TextLine]) -> tuple[str, TextLine, list[LayoutWord]] | None:
    """'For ACME Trading LLC' just above 'Authorised Signatory' names the issuer."""
    ordered = sorted(lines, key=lambda ln: (ln.page, ln.y0))
    for index, line in enumerate(ordered):
        for seg in line.segments:
            m = _SIGNATURE_FOR_RE.match(line.text[seg.start:seg.end])
            if not m:
                continue
            nearby = ordered[index:index + 4]
            if not any(_SIGNATORY_RE.search(ln.text) for ln in nearby):
                continue
            words = [w for w, (s, e) in zip(line.words, line.spans)
                     if s >= seg.start + m.start(1) and e <= seg.end]
            name = " ".join(w.text for w in words).strip(" :,.")
            if sum(c.isalpha() for c in name) >= 2:
                return name, line, words
    return None


def _same_name(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    a, b = norm(a), norm(b)
    return bool(a) and bool(b) and (a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)))


def party_candidates(lines: list[TextLine], blocks: list[Block],
                     contacts: list[ContactMention]) -> list[FieldCandidate]:
    parties = {b.party: b for b in blocks if b.party in ("vendor", "customer")}
    others = [b for b in blocks if b.party == "other"]
    emails = [(m.group(0), m.start(), line) for line in lines for m in EMAIL_RE.finditer(line.text)]
    vendor = parties.get("vendor")
    if vendor and vendor.label is None and vendor.rows:
        name = re.sub(r"[^a-z0-9]", "", _row_text(vendor.rows[0]).lower())
        for email, _, _ in emails:
            domain = email.split("@")[-1].split(".")[0].lower()
            if len(domain) >= 3 and domain in name:
                vendor.confidence = min(0.85, vendor.confidence + 0.2)
                break

    signature = _signature_vendor(lines)
    if vendor and vendor.rows and signature:
        if _same_name(_row_text(vendor.rows[0]), signature[0]):
            vendor.confidence = min(0.9, vendor.confidence + SIGNATURE_BOOST)
        elif vendor.label is None and vendor.confidence < SIGNATURE_ONLY_CONFIDENCE:
            # A weak letterhead guess that disagrees with the signature line is dropped.
            parties.pop("vendor")
            vendor = None

    candidates: list[FieldCandidate] = []
    for block in parties.values():
        candidates.extend(_block_candidates(block))
    if signature and not vendor:
        name, _, words = signature
        candidates.append(FieldCandidate(
            field="vendor.name", raw_value=name, confidence=SIGNATURE_ONLY_CONFIDENCE,
            evidence=[evidence_from_words(words, label="for … Authorised Signatory")],
            notes=["issuer taken from signature line"]))

    def owner(line: TextLine, label: str = "") -> tuple[str, float]:
        for party, block in parties.items():
            if block.contains(line):
                return party, 1.0
        if any(b.contains(line) for b in others):
            return "", 0.0
        if label and _CUSTOMER_HINT.search(label):
            return "customer", 0.9
        return "vendor", 0.7

    best: dict[str, FieldCandidate] = {}

    def offer(candidate: FieldCandidate) -> None:
        current = best.get(candidate.field)
        if current is None or candidate.confidence > current.confidence:
            best[candidate.field] = candidate

    for mention in contacts:
        party, factor = owner(mention.line, mention.label)
        if party:
            path = f"{party}.{_KIND_TO_FIELD[mention.kind]}"
            offer(mention.candidate.model_copy(update={
                "field": path, "confidence": round(mention.candidate.confidence * factor, 4)}))
    for email, start, line in emails:
        party, factor = owner(line)
        evidence = line.evidence(start, start + len(email)) if party else None
        if evidence:
            offer(FieldCandidate(field=f"{party}.email", raw_value=email,
                                 confidence=round(0.8 * factor, 4), evidence=[evidence]))
    for block in parties.values():
        for row in block.rows:
            text = " ".join(w.text for w in row)
            m = PHONE_RE.search(text)
            if (m and not find_dates(m.group(0)) and len(re.sub(r"\D", "", m.group(0))) >= 7
                    and not any(lm.spec.field != PHONE for lm in match_labels(text))):
                offer(FieldCandidate(field=f"{block.party}.phone", raw_value=m.group(0),
                                     confidence=0.7,
                                     evidence=[evidence_from_words(row, label=block.label)]))
    return candidates + list(best.values())
