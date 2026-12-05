"""PaddleOCR engine: deep-learning OCR that copes with photos, skew and curved pages.

Runs fully offline once the models are downloaded (first use fetches them into
``~/.paddlex/official_models``). Models are loaded lazily and cached per
configuration; inference is serialized with a lock because predictors are not
thread-safe.

Output words use the same dict format as the Tesseract engine, in the pixel space
of the rendered page image (``rendered_pixels``). With document unwarping enabled the
page is flattened first, so coordinates refer to the flattened image (same size as
the rendered page, geometry approximately preserved).
"""
import importlib.util
import os
import threading
from dataclasses import dataclass

# Skip the slow online "model hoster" connectivity check on every start.
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

EXTRACTION_METHOD = "paddleocr"


@dataclass(frozen=True)
class PaddleConfig:
    det_model: str = "PP-OCRv5_mobile_det"
    rec_model: str = "en_PP-OCRv5_mobile_rec"
    doc_unwarping: bool = False
    max_side: int = 1280
    cpu_threads: int = 0  # 0 = all cores (capped at 8)


_engines: dict[PaddleConfig, object] = {}
_lock = threading.Lock()


def is_paddle_available() -> bool:
    return (importlib.util.find_spec("paddleocr") is not None
            and importlib.util.find_spec("paddle") is not None)


def _engine(config: PaddleConfig):
    engine = _engines.get(config)
    if engine is None:
        from paddleocr import PaddleOCR  # heavy import: only when OCR is actually needed
        threads = config.cpu_threads or min(8, os.cpu_count() or 4)
        engine = PaddleOCR(
            text_detection_model_name=config.det_model,
            text_recognition_model_name=config.rec_model,
            use_doc_orientation_classify=False,
            use_doc_unwarping=config.doc_unwarping,
            use_textline_orientation=False,
            text_det_limit_type="max", text_det_limit_side_len=config.max_side,
            enable_mkldnn=True, cpu_threads=threads)
        _engines[config] = engine
    return engine


def extract_paddle_words(image_path, config: PaddleConfig = PaddleConfig()) -> list[dict]:
    with _lock:
        result = _engine(config).predict(str(image_path), return_word_box=True)[0]
    return paddle_result_to_words(result)


def _merge(pieces: list[tuple[str, list[float]]]) -> list[tuple[str, list[float]]]:
    """Join PaddleOCR word pieces into words: pieces are split at whitespace only
    ("09", "/", "03" → "09/03"; "No", "." → "No.")."""
    words: list[tuple[str, list[float]]] = []
    current_text, current_box = "", None
    for text, box in pieces:
        for i, part in enumerate(text.split(" ")):
            if i > 0 and current_text:  # whitespace inside/before the piece ends a word
                words.append((current_text, current_box))
                current_text, current_box = "", None
            if not part:
                continue
            current_text += part
            current_box = list(box) if current_box is None else [
                min(current_box[0], box[0]), min(current_box[1], box[1]),
                max(current_box[2], box[2]), max(current_box[3], box[3])]
    if current_text:
        words.append((current_text, current_box))
    return words


def paddle_result_to_words(result) -> list[dict]:
    """Convert one PaddleOCR page result (``return_word_box=True``) to word dicts."""
    texts = result["rec_texts"]
    scores = result["rec_scores"]
    line_boxes = result["rec_boxes"]
    piece_texts = result.get("text_word") or [None] * len(texts)
    piece_boxes = result.get("text_word_boxes") or [None] * len(texts)
    polys = result.get("rec_polys")
    out: list[dict] = []
    for line_no, (text, score, line_box, ptexts, pboxes) in enumerate(
            zip(texts, scores, line_boxes, piece_texts, piece_boxes), start=1):
        if not str(text).strip():
            continue
        if ptexts and pboxes is not None and len(ptexts) == len(pboxes):
            pieces = [(str(t), [float(v) for v in b]) for t, b in zip(ptexts, pboxes)]
        else:  # no word boxes: one word per whitespace token spread over the line box
            pieces = [(str(text), [float(v) for v in line_box])]
        merged = _merge(pieces)
        if len(merged) == 1 and " " in str(text).strip():
            merged = _split_evenly(str(text), [float(v) for v in line_box])
        poly = polys[line_no - 1] if polys is not None and line_no - 1 < len(polys) else None
        for word_no, (word, box) in enumerate(merged, start=1):
            y0, y1 = _word_band(poly, box, line_box)
            out.append({
                "text": word,
                "bbox": {"x0": box[0], "y0": y0, "x1": box[2], "y1": y1},
                "confidence": max(0.0, min(float(score), 1.0)),
                "extraction_method": EXTRACTION_METHOD,
                "coordinate_space": "rendered_pixels",
                "block_number": 1, "paragraph_number": 1,
                "line_number": line_no, "word_number": word_no,
            })
    return out


def _word_band(poly, box: list[float], line_box) -> tuple[float, float]:
    """Vertical extent of a word: where the text line's (possibly tilted) polygon is at
    the word's horizontal centre.

    PaddleOCR word boxes are reliable horizontally, but their height can collapse to a
    few pixels, and the axis-aligned line box of a slanted line is far too tall. The
    detection polygon (top edge p0→p1, bottom edge p3→p2) follows the slant."""
    try:
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = [(float(p[0]), float(p[1])) for p in poly]
    except (TypeError, ValueError, IndexError):
        return float(line_box[1]), float(line_box[3])
    xm = (box[0] + box[2]) / 2

    def at(x0: float, y0: float, x1: float, y1: float) -> float:
        if abs(x1 - x0) < 1e-6:
            return (y0 + y1) / 2
        t = min(1.0, max(0.0, (xm - x0) / (x1 - x0)))
        return y0 + t * (y1 - y0)

    top, bottom = at(ax, ay, bx, by), at(dx, dy, cx, cy)
    if bottom - top < 2:  # degenerate polygon
        return float(line_box[1]), float(line_box[3])
    return top, bottom


def _split_evenly(text: str, box: list[float]) -> list[tuple[str, list[float]]]:
    """Approximate word boxes from a line box, proportional to character positions."""
    x0, y0, x1, y1 = box
    per_char = (x1 - x0) / max(len(text), 1)
    words, pos = [], 0
    for token in text.split(" "):
        if token:
            words.append((token, [x0 + pos * per_char, y0, x0 + (pos + len(token)) * per_char, y1]))
        pos += len(token) + 1
    return words
