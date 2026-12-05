"""Geometric line/segment reconstruction shared by rule-based and future extractors.

Words are grouped into visual lines by vertical centre proximity (works for both
native PDF words and OCR words), then split into *segments* at large horizontal
gaps (table cells / side-by-side blocks). Native and OCR words are never mixed in
one line because their coordinate spaces differ. On hybrid pages, OCR words that
duplicate native text are suppressed by mapping pixels to PDF points with the
render DPI.
"""
import unicodedata
from dataclasses import dataclass, field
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

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1e-3)

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2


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
    for word in sorted(words, key=lambda w: (w.yc, w.x0)):
        placed = False
        for idx in range(len(lines) - 1, max(len(lines) - 4, -1), -1):
            if abs(word.yc - centers[idx]) <= LINE_CENTER_FACTOR * max(word.height, heights[idx]):
                lines[idx].append(word)
                n = len(lines[idx])
                centers[idx] += (word.yc - centers[idx]) / n
                heights[idx] = median(w.height for w in lines[idx])
                placed = True
                break
        if not placed:
            lines.append([word])
            centers.append(word.yc)
            heights.append(word.height)
    return [sorted(line, key=lambda w: w.x0) for line in lines]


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
                coordinate_space=w.coordinate_space, page=page.page_number))
        native = by_source.get("native_pdf", [])
        for source in sorted(by_source, key=lambda s: s != "native_pdf"):
            words = _dedupe_overprinted(by_source[source])
            space = words[0].coordinate_space
            if source != "native_pdf" and native and render_dpi:
                words = _suppress_duplicate_ocr(native, words, render_dpi)
                if not words:
                    continue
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
