"""Rule-based line-item table extraction.

1. Detect header rows from English column vocabulary (e.g. Description/Qty/Price/Amount).
2. Derive column x-ranges from header word positions.
3. Assign row words to columns; numeric rows start items, text-only rows directly
   below continue the previous description; summary labels or large gaps end a table.
4. If no header exists anywhere, fall back to ``<text> <qty> <price> <amount>`` rows
   that are arithmetically consistent (qty × price = amount).
"""
import re
from dataclasses import dataclass, replace
from decimal import Decimal

from app.extraction.base import CellCandidate, LineItemCandidate
from app.extraction.fields import AMOUNT_FIELDS
from app.extraction.layout import (LayoutWord, TextLine, build_line, evidence_from_words,
                                   primary_source)
from app.extraction.normalization.amounts import parse_amount, parse_percentage, parse_quantity
from app.extraction.normalization.currency import normalize_currency
from app.extraction.rules.labeled import match_labels
from app.extraction.rules.labels import COLUMN_PATTERNS, IGNORE
from app.schemas.invoice import FormatHints

NUMERIC_COLUMNS = ("quantity", "unit_price", "amount", "tax_rate")
#: Page furniture that ends the table on the current page ("Continued Page: 2", "Page 1 of 3").
_PAGE_BREAK_RE = re.compile(r"^(?:continued|page|seite|fortsetzung|suite|carried|brought|[üu]bertrag)",
                            re.IGNORECASE)
_SUMMARY_FIELDS = set(AMOUNT_FIELDS)
_NUMBER_RE = re.compile(r"[-+(]?[$€£]?\d[\d,.']*%?\)?")


@dataclass
class Column:
    kind: str
    x0: float
    x1: float


def _header_matches(text: str) -> list[tuple[str, int, int]]:
    raw = []
    for order, (kind, pattern) in enumerate(COLUMN_PATTERNS):
        for m in pattern.finditer(text):
            raw.append((m.end() - m.start(), -order, kind, m.start(), m.end()))
    raw.sort(reverse=True)
    chosen: list[tuple[str, int, int]] = []
    for _, _, kind, start, end in raw:
        if all(end <= s or start >= e for _, s, e in chosen):
            chosen.append((kind, start, end))
    return chosen


def _header_coverage(text: str) -> float:
    """Share of non-space characters covered by column-header vocabulary."""
    chars = len(text.replace(" ", ""))
    return sum(e - s for _, s, e in _header_matches(text)) / chars if chars else 0.0


#: A word of a stacked header fragment ("NUMBER", "CTN.", "Disc%"): letters, no digits.
_HEADER_WORD_RE = re.compile(r"[^\W\d_][^\W\d_.%#/&()'-]*[.%#:]?|[#%]")


def _overlap(a: LayoutWord, b: LayoutWord) -> bool:
    return min(a.x1, b.x1) > max(a.x0, b.x0)


def _merge_split_header(line: TextLine, page_lines: list[TextLine]) -> tuple[TextLine, set[int]]:
    """Join a header row printed or photographed across adjacent lines.

    * Offset header words ("Qty  Description" / "Amount" / "Unit Price" a few pixels
      lower) become part of the same row.
    * Stacked header words ("Net" over "Amount"; "NUMBER" / "OF CTNS" / "SHIPPED")
      become one column title ("Net Amount", "NUMBER OF CTNS SHIPPED").

    Only adjacent lines made of column-title words (no digits) are merged."""
    if _header_coverage(line.text) < 0.5:
        return line, set()
    parts = [line]
    top, bottom = line.y0, line.y1
    reach = 0.6 * line.height
    candidates = sorted(page_lines, key=lambda ln: abs(ln.y0 - line.y0))
    changed = True
    while changed:
        changed = False
        for other in candidates:
            if other in parts or other.y1 < top - reach or other.y0 > bottom + reach:
                continue
            if not other.words or len(other.words) > 12:
                continue
            words = [w for p in parts for w in p.words]
            stacked = (all(_HEADER_WORD_RE.fullmatch(o.text) for o in other.words)
                       and all(any(_overlap(o, w) for w in words) for o in other.words)
                       and _header_coverage(other.text) > 0)
            beside = (other.y0 >= line.y0 and _header_coverage(other.text) >= 0.9
                      and not any(_overlap(o, w) for w in words for o in other.words))
            if stacked or beside:
                parts.append(other)
                top, bottom = min(top, other.y0), max(bottom, other.y1)
                changed = True
    if len(parts) == 1:
        return line, set()
    return build_line(line.id, _stack_columns(parts), line.page_height), {
        p.id for p in parts if p.id != line.id}


def _stack_columns(parts: list[TextLine]) -> list[LayoutWord]:
    """Union header words from different lines that overlap horizontally into one word,
    read top to bottom ("NUMBER" + "OF" + "CTNS" + "SHIPPED")."""
    entries = [(row, w) for row, p in enumerate(sorted(parts, key=lambda p: p.y0)) for w in p.words]
    group = list(range(len(entries)))

    def find(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for i, (ri, wi) in enumerate(entries):
        for j in range(i + 1, len(entries)):
            rj, wj = entries[j]
            if ri != rj and _overlap(wi, wj):
                group[find(i)] = find(j)
    clusters: dict[int, list[tuple[int, LayoutWord]]] = {}
    for i, entry in enumerate(entries):
        clusters.setdefault(find(i), []).append(entry)
    words = []
    for members in clusters.values():
        members.sort(key=lambda e: (e[0], e[1].x0))
        ws = [w for _, w in members]
        if len(ws) == 1:
            words.append(ws[0])
            continue
        main = max(ws, key=lambda w: w.x1 - w.x0)
        words.append(replace(main, text=" ".join(w.text for w in ws),
                             x0=min(w.x0 for w in ws), x1=max(w.x1 for w in ws),
                             y0=min(w.y0 for w in ws), y1=max(w.y1 for w in ws)))
    return sorted(words, key=lambda w: w.x0)


def _header_columns(line: TextLine) -> list[Column] | None:
    chosen = _header_matches(line.text)
    covered = sum(e - s for _, s, e in chosen)
    if not chosen or covered < 0.6 * len(line.text.replace(" ", "")):
        return None
    columns = []
    for kind, start, end in sorted(chosen, key=lambda c: c[1]):
        words = line.words_in_span(start, end)
        if words:
            columns.append(Column(kind, min(w.x0 for w in words), max(w.x1 for w in words)))
    # Repeated numeric kinds: keep the right-most amount/price ("Net ... Total") but the
    # left-most quantity ("Qty Ordered ... Qty Shipped" → first is usually what is billed).
    for kind in NUMERIC_COLUMNS:
        same = [c for c in columns if c.kind == kind]
        for col in (same[1:] if kind == "quantity" else same[:-1]):
            col.kind = "skip"
    kinds = {c.kind for c in columns}
    numeric = kinds & {"quantity", "unit_price", "amount"}
    if ("description" in kinds and numeric) or len(numeric) >= 2:
        return columns
    return None


def _assign(words: list[LayoutWord], columns: list[Column], height: float) -> dict[str, list[LayoutWord]]:
    cells: dict[str, list[LayoutWord]] = {}
    desc = next((c for c in columns if c.kind == "description"), None)
    # Right boundary of the description: the first numeric column after it (a "Qty"
    # column printed left of the description does not bound it).
    first_numeric = min((c.x0 for c in columns if c.kind in NUMERIC_COLUMNS
                         and (desc is None or c.x0 >= desc.x1)), default=None)
    if first_numeric is None:
        first_numeric = min((c.x0 for c in columns if c.kind in NUMERIC_COLUMNS), default=None)
    # Description headers are often centred over a wide column, so description text can
    # start far left of the header word. Everything between the columns left of the
    # description (e.g. "SR", "Item #") and the first numeric column is description.
    desc_left = max((c.x1 for c in columns if desc and c is not desc and c.x1 <= desc.x0),
                    default=None)
    under_header: set[int] = set()
    for word in words:
        overlaps = [(min(word.x1, c.x1) - max(word.x0, c.x0), c) for c in columns]
        best_overlap, best = max(overlaps, key=lambda o: o[0])
        nearest_gap, nearest = min(((max(c.x0 - word.x1, word.x0 - c.x1, 0), c) for c in columns),
                                   key=lambda o: o[0])
        if best_overlap > 0:
            target = best.kind
        elif desc and nearest is not desc and nearest.x0 >= desc.x1 \
                and nearest_gap <= height and _NUMBER_RE.fullmatch(word.text):
            # A right-aligned number just past its header ("1" under "NUMBER OF CTNS")
            # belongs to that column, not to the description.
            target = nearest.kind
        elif desc and first_numeric is not None and word.x1 <= first_numeric - 0.3 * height \
                and (word.x0 >= desc.x0 - 2 * height
                     or (desc_left is not None and word.x0 > desc_left)):
            target = "description"
        else:
            target = min(columns, key=lambda c: max(c.x0 - word.x1, word.x0 - c.x1, 0)).kind
        cells.setdefault(target, []).append(word)
        if best_overlap > 0:
            under_header.add(id(word))
    # A numeric cell with a value under its header ignores words that only reached it by
    # proximity, e.g. an unlabeled row-number column left of "Qty" (1, 2, 3 …).
    for kind in NUMERIC_COLUMNS:
        words_in = cells.get(kind, [])
        if any(id(w) in under_header for w in words_in):
            stray = [w for w in words_in if id(w) not in under_header]
            if stray:
                cells[kind] = [w for w in words_in if id(w) in under_header]
                cells.setdefault("skip", []).extend(stray)
    if not desc:
        # No description header: unassigned words left of the first numeric column describe the item.
        leftover = [w for w in words if first_numeric is not None and w.x1 <= first_numeric - 0.3 * height]
        if leftover:
            cells["description"] = leftover
            for kind in list(cells):
                if kind != "description":
                    cells[kind] = [w for w in cells[kind] if w not in leftover]
    return cells


def _text(words: list[LayoutWord]) -> str:
    return " ".join(w.text for w in words)


def _parse_cells(cells: dict[str, list[LayoutWord]], hints: FormatHints):
    parsed = {}
    for kind in NUMERIC_COLUMNS:
        words = cells.get(kind)
        if not words:
            continue
        text = _text(words)
        if kind == "quantity":
            value = parse_quantity(text, hints.decimal_separator)
            value = value[0] if value else None
        elif kind == "tax_rate":
            value = parse_percentage(text)
        else:
            amount = parse_amount(text, hints.decimal_separator)
            value = amount.value if amount else None
        if value is None:
            # Non-numeric text in a numeric column belongs to the description.
            cells.setdefault("description", []).extend(words)
            cells["description"].sort(key=lambda w: w.x0)
            cells.pop(kind)
        else:
            parsed[kind] = value
    return parsed


def _is_summary_line(line: TextLine, cells: dict[str, list[LayoutWord]]) -> bool:
    """A totals line ends the table unless its label is part of an item description
    (e.g. an item called "Shipping & handling" with a quantity)."""
    description = {id(w) for w in cells.get("description", [])}
    matches = match_labels(line.text)
    if any(m.spec.field == IGNORE and _PAGE_BREAK_RE.match(m.text) for m in matches):
        return True
    for m in matches:
        is_total = m.spec.field in _SUMMARY_FIELDS or (
            m.spec.field == IGNORE and m.text.lower().startswith("total"))
        if not is_total:
            continue
        label_words = line.words_in_span(m.start, m.end)
        if not label_words or not all(id(w) in description for w in label_words):
            return True
        if "quantity" not in cells:
            return True
    return False


def _item_confidence(parsed: dict, has_description: bool) -> float:
    qty, price, amount = parsed.get("quantity"), parsed.get("unit_price"), parsed.get("amount")
    conf = 0.85
    if qty is not None and price is not None and amount is not None:
        tolerance = max(Decimal("0.01"), abs(qty) * Decimal("0.005"))
        conf = 0.92 if abs(qty * price - amount) <= tolerance else 0.7
    if not has_description:
        conf *= 0.8
    return round(conf, 4)


def _build_item(rows: list[tuple[TextLine, dict]], hints: FormatHints) -> LineItemCandidate:
    first_line, first_cells = rows[0]
    parsed = _parse_cells(first_cells, hints)
    desc_words = list(first_cells.get("description", []))
    for _, cells in rows[1:]:
        desc_words.extend(cells.get("description", []))
    cells: dict[str, CellCandidate] = {}
    if desc_words:
        ev = [evidence_from_words([w for w in desc_words if w.page == p and w.source == s])
              for p, s in {(w.page, w.source) for w in desc_words}]
        cells["description"] = CellCandidate(raw_value=_text(desc_words), evidence=[e for e in ev if e])
    for kind in NUMERIC_COLUMNS:
        if kind in parsed:
            words = first_cells[kind]
            cells[kind] = CellCandidate(raw_value=_text(words), evidence=[evidence_from_words(words)])
    row_ev = [evidence_from_words(line.words) for line, _ in rows]
    return LineItemCandidate(cells=cells, confidence=_item_confidence(parsed, bool(desc_words)),
                             evidence=[e for e in row_ev if e])


def _rows_from_header(header: TextLine, columns: list[Column], page_lines: list[TextLine],
                      headers: set[int], hints: FormatHints):
    items: list[LineItemCandidate] = []
    used = {header.id}
    current: list[tuple[TextLine, dict]] = []
    prev_y1, row_h = header.y1, header.height
    for line in page_lines:
        if line.y0 <= header.y0 + 0.5 * header.height:
            continue
        if line.id in headers:
            break
        gap = line.y0 - prev_y1
        if gap > (4 if current or items else 8) * row_h:
            break
        cells = _assign(line.words, columns, line.height)
        probe = {k: list(v) for k, v in cells.items()}
        parsed = _parse_cells(probe, hints)
        has_numbers = "amount" in parsed or "unit_price" in parsed
        if _is_summary_line(line, probe):
            break
        if has_numbers:
            if current:
                items.append(_build_item(current, hints))
            current = [(line, cells)]
        elif current and gap <= 1.5 * row_h and probe.get("description"):
            current.append((line, {"description": probe["description"]}))
        elif not probe.get("description"):
            # Stray numbers/marks without description or amount (e.g. carry-over marks): skip.
            prev_y1 = line.y1
            continue
        elif current:
            break
        used.add(line.id)
        prev_y1 = line.y1
        row_h = line.height
    if current:
        items.append(_build_item(current, hints))
    return items, used


def _numeric_token(text: str, hints: FormatHints):
    amount = parse_amount(text, hints.decimal_separator)
    if amount and amount.raw.replace(" ", "") == text.replace(" ", ""):
        return amount.value
    return None


def _fallback_rows(lines: list[TextLine], hints: FormatHints):
    """Header-less rows: <description> <qty> [unit] <unit price> <amount>."""
    items, used = [], set()
    for line in lines:
        if any(m.spec.field != IGNORE for m in match_labels(line.text)):
            continue
        tokens = list(line.words)
        numbers: list[tuple[Decimal, LayoutWord]] = []
        index = len(tokens) - 1
        while index >= 0 and len(numbers) < 3:
            word = tokens[index]
            value = _numeric_token(word.text, hints)
            if value is not None:
                numbers.insert(0, (value, word))
            elif not (normalize_currency(word.text)[0] or word.text.lower() in
                      {"x", "×", "pcs", "pc", "unit", "units", "h", "hrs", "stk", "st."}):
                break
            index -= 1
        if len(numbers) < 3:
            continue
        desc_words = tokens[:index + 1]
        if not desc_words or not any(c.isalpha() for c in _text(desc_words)):
            continue
        (qty, qw), (price, pw), (amount, aw) = numbers
        if qty <= 0 or qty > 100000 or abs(qty * price - amount) > max(Decimal("0.01"), qty * Decimal("0.005")):
            continue
        items.append(LineItemCandidate(
            cells={"description": CellCandidate(raw_value=_text(desc_words),
                                                evidence=[evidence_from_words(desc_words)]),
                   "quantity": CellCandidate(raw_value=qw.text, evidence=[evidence_from_words([qw])]),
                   "unit_price": CellCandidate(raw_value=pw.text, evidence=[evidence_from_words([pw])]),
                   "amount": CellCandidate(raw_value=aw.text, evidence=[evidence_from_words([aw])])},
            confidence=0.6, evidence=[evidence_from_words(line.words)]))
        used.add(line.id)
    return items, used


def extract_line_items(lines: list[TextLine], hints: FormatHints):
    """Return (items, table_line_ids, metadata)."""
    pages = sorted({ln.page for ln in lines})
    primary_lines: list[TextLine] = []
    for page in pages:
        source = primary_source(lines, page)
        primary_lines.extend(ln for ln in lines if ln.page == page and ln.source == source)
    header_cols: dict[int, list[Column]] = {}
    header_lines: dict[int, TextLine] = {}
    header_parts: dict[int, set[int]] = {}
    for page in pages:
        page_lines = [ln for ln in primary_lines if ln.page == page]
        merged_away: set[int] = set()
        for ln in sorted(page_lines, key=lambda ln: ln.y0):
            if ln.id in merged_away:
                continue
            header, parts = _merge_split_header(ln, page_lines)
            if cols := _header_columns(header):
                header_cols[ln.id], header_lines[ln.id], header_parts[ln.id] = cols, header, parts
                merged_away |= parts
    items: list[LineItemCandidate] = []
    used: set[int] = set()
    for page in pages:
        page_lines = sorted((ln for ln in primary_lines if ln.page == page), key=lambda ln: ln.y0)
        for line in page_lines:
            if line.id in header_cols:
                parts = header_parts[line.id]
                body = [ln for ln in page_lines if ln.id not in parts]
                found, rows_used = _rows_from_header(header_lines[line.id], header_cols[line.id],
                                                     body, set(header_cols) - {line.id}, hints)
                items.extend(found)
                used |= rows_used | parts
    method = "table_header"
    if not header_cols:
        items, used = _fallback_rows(primary_lines, hints)
        method = "row_pattern_fallback"
    return items, used, {"table_headers": len(header_cols), "line_item_method": method}
