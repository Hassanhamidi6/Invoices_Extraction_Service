"""Geometric line/segment reconstruction shared by rule-based and future extractors.

Words are grouped into visual lines by vertical centre proximity (works for both
native PDF words and OCR words), then split into *segments* at large horizontal
gaps (table cells / side-by-side blocks). Native and OCR words are never mixed in
one line because their coordinate spaces differ. On hybrid pages, OCR words that
duplicate native text are suppressed by mapping pixels to PDF points with the
render DPI.
"""
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from statistics import median

from app.schemas.document import BoundingBox, DocumentRepresentation
from app.schemas.invoice import SourceEvidence

SEGMENT_GAP_FACTOR = 1.0
LINE_CENTER_FACTOR = 0.45

# PDF generators frequently emit look-alike glyphs (soft hyphen for "-", NBSP ...).
_GLYPH_MAP = str.maketrans({"­": "-", "‐": "-", "‑": "-", "‒": "-",
                            "−": "-", " ": " ", " ": " ", " ": " ",
                            "ﬁ": "fi", "ﬂ": "fl"})


def normalize_glyphs(text: str) -> str:
    return text.translate(_GLYPH_MAP)


# Archaic Greek letters, Greek numeral signs and Coptic letters: never used in running
# Greek text, but typical when a PDF maps a non-Latin font (often Arabic) onto the Greek
# block without a proper ToUnicode table.
_SUSPECT_CODEPOINTS = frozenset(range(0x0370, 0x0386)) | frozenset(range(0x03CF, 0x0400))


def clean_word(text: str) -> str:
    """Return ``text`` with font-mapping garbage removed ("" if the word is garbage).

    * Generic combining marks (U+0300–U+036F) that NFC could not compose onto a Latin
      letter are dropped ("INVOICE͂" → "INVOICE").
    * A word is garbage when it contains unassigned code points, archaic Greek/Coptic
      letters, stray combining marks on a non-Latin base, or letters from two or more
      non-Latin scripts. Genuine single-script words (Greek, Arabic, Cyrillic ...) are kept.
    """
    text = unicodedata.normalize("NFC", text)
    out: list[str] = []
    scripts: set[str] = set()
    base_latin, suspect = True, False
    for ch in text:
        cp = ord(ch)
        if 0x0300 <= cp <= 0x036F:
            suspect |= not base_latin
            continue
        out.append(ch)
        if cp < 0x80:
            base_latin = True
            continue
        category = unicodedata.category(ch)
        if category == "Cn" or cp in _SUSPECT_CODEPOINTS:
            suspect = True
        if category[0] in "LN":
            script = unicodedata.name(ch, "?").split(" ")[0]
            base_latin = script == "LATIN"
            if not base_latin:
                scripts.add(script)
    if suspect or len(scripts) > 1:
        return ""
    return "".join(out)


@dataclass
class LayoutWord:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float | None
    source: str
    coordinate_space: str
    page: int
    # OCR text-line identity (engine-specific); used only to measure page skew.
    ocr_line: tuple | None = None
    # Vertical centre with page skew removed; row grouping uses it when set.
    group_y: float | None = None

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1e-3)

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def gy(self) -> float:
        return self.yc if self.group_y is None else self.group_y


@dataclass
class Segment:
    words: list[LayoutWord]
    start: int
    end: int

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


@dataclass
class TextLine:
    id: int
    page: int
    source: str
    coordinate_space: str
    page_height: float
    words: list[LayoutWord]
    text: str = ""
    spans: list[tuple[int, int]] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)

    @property
    def height(self) -> float:
        return median(w.height for w in self.words)

    def words_in_span(self, start: int, end: int) -> list[LayoutWord]:
        return [w for w, (s, e) in zip(self.words, self.spans) if s < end and e > start]

    def segment_at(self, pos: int) -> int:
        for index, seg in enumerate(self.segments):
            if seg.start <= pos < seg.end + 1:
                return index
        return len(self.segments) - 1

    def evidence(self, start: int, end: int, label: str | None = None) -> SourceEvidence | None:
        words = self.words_in_span(start, end)
        return evidence_from_words(words, label=label)


def evidence_from_words(words: list[LayoutWord], label: str | None = None) -> SourceEvidence | None:
    if not words:
        return None
    confs = [w.confidence for w in words if w.confidence is not None]
    return SourceEvidence(
        page_number=words[0].page,
        bbox=BoundingBox(x0=min(w.x0 for w in words), y0=min(w.y0 for w in words),
                         x1=max(w.x1 for w in words), y1=max(w.y1 for w in words)),
        coordinate_space=words[0].coordinate_space,
        text=" ".join(w.text for w in words),
        text_source=words[0].source,
        ocr_confidence=round(sum(confs) / len(confs), 4) if confs else None,
        label=label)


def _group_lines(words: list[LayoutWord]) -> list[list[LayoutWord]]:
    lines: list[list[LayoutWord]] = []
    centers: list[float] = []
    heights: list[float] = []
    for word in sorted(words, key=lambda w: (w.gy, w.x0)):
        placed = False
        for idx in range(len(lines) - 1, max(len(lines) - 4, -1), -1):
            if abs(word.gy - centers[idx]) <= LINE_CENTER_FACTOR * max(word.height, heights[idx]):
                lines[idx].append(word)
                n = len(lines[idx])
                centers[idx] += (word.gy - centers[idx]) / n
                heights[idx] = median(w.height for w in lines[idx])
                placed = True
                break
        if not placed:
            lines.append([word])
            centers.append(word.gy)
            heights.append(word.height)
    return [sorted(line, key=lambda w: w.x0) for line in lines]


MIN_SKEW = 0.003   # below ~0.2 degrees grouping is unaffected
MAX_SKEW = 0.15    # beyond ~8.5 degrees the estimate is not trusted


def estimate_skew(words: list[LayoutWord]) -> float:
    """Median slope (dy/dx) of OCR text lines that span several words.

    OCR engines report which words belong to the same printed line, so the tilt of a
    photographed page can be measured from the text itself. Returns 0 when there is
    not enough evidence or the tilt is negligible."""
    by_line: dict[tuple, list[LayoutWord]] = {}
    for word in words:
        if word.ocr_line is not None:
            by_line.setdefault(word.ocr_line, []).append(word)
    slopes: list[float] = []
    for line in by_line.values():
        if len(line) < 2:
            continue
        line = sorted(line, key=lambda w: w.xc)
        first, last = line[0], line[-1]
        span = last.xc - first.xc
        if span < 4 * median(w.height for w in line):
            continue
        slopes.append((last.yc - first.yc) / span)
    if len(slopes) < 3:
        return 0.0
    slope = median(slopes)
    # A curved or perspective-distorted photo has no single tilt: only trust the
    # estimate when most lines agree with it.
    agreeing = sum(abs(s - slope) <= max(0.01, 0.25 * abs(slope)) for s in slopes)
    if agreeing < 0.7 * len(slopes):
        return 0.0
    return slope if MIN_SKEW <= abs(slope) <= MAX_SKEW else 0.0


def deskew_for_grouping(words: list[LayoutWord]) -> float:
    """Set ``group_y`` on OCR words so rows of a tilted or curved page group correctly.
    Coordinates themselves are untouched (evidence still matches the image)."""
    slope = estimate_skew(words)
    if slope and words:
        cx = (min(w.x0 for w in words) + max(w.x1 for w in words)) / 2
        for word in words:
            word.group_y = word.yc - (word.xc - cx) * slope
    # The OCR engine already decided which words form one printed line: keep them
    # together even where the line is slanted or curved.
    by_line: dict[tuple, list[LayoutWord]] = {}
    for word in words:
        if word.ocr_line is not None:
            by_line.setdefault(word.ocr_line, []).append(word)
    for line in by_line.values():
        if len(line) > 1:
            centre = median(w.gy for w in line)
            for word in line:
                word.group_y = centre
    align_rows_to_anchors(words)
    return slope


def align_rows_to_anchors(words: list[LayoutWord]) -> int:
    """Snap words to the rows of a dominant text column (photographed / curved pages).

    On a phone photo the vertical offset between table columns drifts down the page
    (e.g. prices 20 px below their description at the top, level at the bottom), so a
    single tilt cannot fix it and nearest-row grouping pairs prices with the wrong row.
    Long multi-word OCR lines starting at a common left edge (typically descriptions)
    are taken as row anchors. Every other word is assigned to an anchor row: directly
    when the nearest row is unambiguous, otherwise following the offset of already
    placed words in the same column (the warp changes smoothly). Returns the number of
    words moved; pages without measurable drift are left unchanged."""
    by_line: dict[tuple, list[LayoutWord]] = {}
    for word in words:
        if word.ocr_line is not None:
            by_line.setdefault(word.ocr_line, []).append(word)
    if not by_line:
        return 0
    h = median(w.height for w in words)
    candidates = [ws for ws in by_line.values()
                  if len(ws) >= 2 and max(w.x1 for w in ws) - min(w.x0 for w in ws) >= 4 * h]
    if len(candidates) < 5:
        return 0
    lefts = [min(w.x0 for w in ws) for ws in candidates]
    mode = max(lefts, key=lambda x: sum(abs(o - x) <= 1.5 * h for o in lefts))
    anchors = sorted((ws for ws, left in zip(candidates, lefts) if abs(left - mode) <= 3 * h),
                     key=lambda ws: median(w.gy for w in ws))
    if len(anchors) < 5:
        return 0
    rows = [median(w.gy for w in ws) for ws in anchors]
    gaps = [b - a for a, b in zip(rows, rows[1:]) if 0 < b - a < 3 * h]
    if len(gaps) < 4:
        return 0
    pitch = median(gaps)
    anchor_ids = {id(w) for ws in anchors for w in ws}
    others = [w for w in words if id(w) not in anchor_ids]

    def options(word: LayoutWord) -> list[float]:
        """Offsets to the anchor rows directly above and below (within reach)."""
        i = bisect_left(rows, word.gy)
        near = [word.gy - rows[j] for j in (i - 1, i) if 0 <= j < len(rows)]
        return [d for d in near if abs(d) <= 0.75 * pitch]

    offsets: dict[int, float] = {}
    for word in others:  # pass 1: unambiguous words inside the anchored region
        opts = sorted(options(word), key=abs)
        if rows[0] <= word.gy <= rows[-1] and opts and (
                len(opts) == 1 and abs(opts[0]) <= 0.3 * pitch
                or len(opts) == 2 and abs(opts[1]) - abs(opts[0]) > 0.4 * pitch):
            offsets[id(word)] = opts[0]
    placed = [w for w in others if id(w) in offsets]
    drift = [abs(offsets[id(w)]) for w in placed]
    if sum(d > 0.3 * h for d in drift) < max(3, 0.05 * len(drift)):
        return 0  # rows already level: leave the page alone

    pending = [w for w in others if id(w) not in offsets]
    for _ in range(12):  # pass 2: propagate column offsets into ambiguous rows
        progress = False
        for word in list(pending):
            near = sorted((w for w in placed if abs(w.xc - word.xc) <= 2 * h
                           and abs(w.gy - word.gy) <= 6 * pitch),
                          key=lambda w: abs(w.gy - word.gy))[:3]
            if not near:
                continue
            pred = median(offsets[id(w)] for w in near)
            opts = options(word)
            pending.remove(word)
            if not opts:
                continue
            best = min(opts, key=lambda d: abs(d - pred))
            if abs(best - pred) <= 0.3 * pitch:
                offsets[id(word)] = best
                placed.append(word)
                progress = True
        if not progress:
            break
    for ws, row in zip(anchors, rows):
        for word in ws:
            word.group_y = row
    for word in placed:
        word.group_y = word.gy - offsets[id(word)]
    return len(placed)


def _build_line(line_id: int, words: list[LayoutWord], page_height: float) -> TextLine:
    height = median(w.height for w in words)
    line = TextLine(id=line_id, page=words[0].page, source=words[0].source,
                    coordinate_space=words[0].coordinate_space,
                    page_height=page_height, words=words)
    parts: list[str] = []
    pos = 0
    seg_words: list[LayoutWord] = []
    seg_start = 0
    for index, word in enumerate(words):
        if index:
            gap = word.x0 - words[index - 1].x1
            new_segment = gap > SEGMENT_GAP_FACTOR * height
            sep = "   " if new_segment else " "
            if new_segment:
                line.segments.append(Segment(seg_words, seg_start, pos))
                seg_words = []
            parts.append(sep)
            pos += len(sep)
            if new_segment:
                seg_start = pos
        line.spans.append((pos, pos + len(word.text)))
        parts.append(word.text)
        pos += len(word.text)
        seg_words.append(word)
    line.segments.append(Segment(seg_words, seg_start, pos))
    line.text = "".join(parts)
    return line


def _dedupe_overprinted(words: list[LayoutWord]) -> list[LayoutWord]:
    """Drop words drawn twice at (almost) the same position (fake-bold / overprinting)."""
    kept: list[LayoutWord] = []
    seen: dict[str, list[LayoutWord]] = {}
    for word in words:
        tol = max(1.0, 0.15 * word.height)
        same_text = seen.setdefault(word.text, [])
        if any(abs(o.x0 - word.x0) <= tol and abs(o.y0 - word.y0) <= tol for o in same_text):
            continue
        same_text.append(word)
        kept.append(word)
    return kept


def _suppress_duplicate_ocr(native: list[LayoutWord], ocr: list[LayoutWord],
                            render_dpi: int) -> list[LayoutWord]:
    scale = 72.0 / render_dpi
    kept = []
    for word in ocr:
        cx, cy = (word.x0 + word.x1) / 2 * scale, word.yc * scale
        covered = any(n.x0 - 2 <= cx <= n.x1 + 2 and n.y0 - 2 <= cy <= n.y1 + 2
                      for n in native)
        if not covered:
            kept.append(word)
    return kept


def build_lines(document: DocumentRepresentation, render_dpi: int | None = None) -> list[TextLine]:
    """Return lines ordered by page, source (native first) and vertical position."""
    lines: list[TextLine] = []
    for page in document.pages:
        by_source: dict[str, list[LayoutWord]] = {}
        for w in page.words:
            text = clean_word(normalize_glyphs(w.text)).strip()
            if not text:
                continue
            by_source.setdefault(w.extraction_method, []).append(LayoutWord(
                text=text, x0=w.bbox.x0, y0=w.bbox.y0, x1=w.bbox.x1, y1=w.bbox.y1,
                confidence=w.confidence, source=w.extraction_method,
                coordinate_space=w.coordinate_space, page=page.page_number,
                ocr_line=(None if w.extraction_method == "native_pdf" or w.line_number is None
                          else (w.block_number, w.paragraph_number, w.line_number))))
        native = by_source.get("native_pdf", [])
        for source in sorted(by_source, key=lambda s: s != "native_pdf"):
            words = _dedupe_overprinted(by_source[source])
            space = words[0].coordinate_space
            if source != "native_pdf" and native and render_dpi:
                words = _suppress_duplicate_ocr(native, words, render_dpi)
                if not words:
                    continue
            if source != "native_pdf":
                deskew_for_grouping(words)
            page_height = page.height
            if space == "rendered_pixels":
                page_height = (page.height * render_dpi / 72.0 if render_dpi
                               else max(w.y1 for w in words))
            for group in _group_lines(words):
                lines.append(_build_line(len(lines), group, page_height))
    return lines


def primary_source(lines: list[TextLine], page: int) -> str | None:
    """Native text wins when present; otherwise the OCR source with most words."""
    counts: dict[str, int] = {}
    for line in lines:
        if line.page == page:
            counts[line.source] = counts.get(line.source, 0) + len(line.words)
    if not counts:
        return None
    if counts.get("native_pdf", 0) >= 5:
        return "native_pdf"
    return max(counts, key=counts.get)


#: Public alias: rebuild a line (text, spans, segments) from an arbitrary word list.
build_line = _build_line


#: First halves of party labels that forms often print stacked ("BILL" over "TO").
_STACKED_LABEL_HEADS = {"bill", "billed", "ship", "shipped", "sold", "deliver", "invoice", "invoiced",
                        "remit", "pay"}


def join_stacked_labels(lines: list[TextLine]) -> list[TextLine]:
    """Join two-line labels such as "BILL" / "TO" or "SHIP" / "TO" (one word directly
    above the other) into one word "BILL TO" on the upper line."""
    by_id = {ln.id: ln for ln in lines}
    changed: dict[int, list[LayoutWord]] = {}
    for line in lines:
        for word in changed.get(line.id, line.words):
            if word.text.lower().rstrip(":") not in _STACKED_LABEL_HEADS:
                continue
            h = word.height
            for below in lines:
                if below.page != line.page or below.id == line.id \
                        or not 0 <= below.y0 - word.y1 + 0.3 * h <= 1.2 * h:
                    continue
                below_words = changed.get(below.id, below.words)
                to = next((w for w in below_words if w.text.lower().rstrip(":") == "to"
                           and abs(w.x0 - word.x0) <= 1.5 * h), None)
                if to is None:
                    continue
                upper = changed.setdefault(line.id, list(line.words))
                upper[upper.index(word)] = replace(word, text=f"{word.text} {to.text}",
                                                   x1=max(word.x1, to.x1))
                changed[below.id] = [w for w in below_words if w is not to]
                break
    if not changed:
        return lines
    out = []
    for line in lines:
        if line.id not in changed:
            out.append(line)
        elif changed[line.id]:
            out.append(_build_line(line.id, changed[line.id], by_id[line.id].page_height))
    return out
