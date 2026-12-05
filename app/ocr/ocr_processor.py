from pathlib import Path
import cv2
from app.ocr.image_preprocessor import preprocess_image
from app.ocr.tesseract_engine import extract_ocr_words

def words_to_text(words):
    grouped = {}
    for word in words:
        key = (word.get("block_number") or 0,
               word.get("paragraph_number") or 0,
               word.get("line_number") or 0)
        grouped.setdefault(key, []).append(word)
    lines = []
    for key in sorted(grouped):
        ordered = sorted(grouped[key], key=lambda w: w.get("word_number") or 0)
        lines.append(" ".join(w["text"] for w in ordered))
    return "\n".join(lines)

def _summary(words, method):
    scores = [w["confidence"] for w in words]
    return {
        "text": words_to_text(words), "words": words,
        "word_count": len(words),
        "average_ocr_confidence": round(sum(scores) / len(scores), 4) if scores else None,
        "ocr_method": method if words else f"{method}_no_text",
        "engine": words[0]["extraction_method"] if words else None,
    }


def process_ocr(image_path: Path, *, language="eng", engine="tesseract", paddle_config=None):
    if engine == "paddleocr":
        # Deep-learning OCR works best on the original image (no binarization).
        from app.ocr.paddle_engine import PaddleConfig, extract_paddle_words
        words = extract_paddle_words(image_path, paddle_config or PaddleConfig())
        return _summary(words, "paddleocr")
    processed = preprocess_image(image_path)
    temp_path = image_path.with_name(image_path.stem + "_preprocessed.png")
    if not cv2.imwrite(str(temp_path), processed):
        raise RuntimeError("Unable to save preprocessed OCR image.")
    try:
        words = extract_ocr_words(temp_path, language=language)
        method = "tesseract_preprocessed"
        if not words:
            words = extract_ocr_words(image_path, language=language)
            method = "tesseract_original_fallback"
    finally:
        temp_path.unlink(missing_ok=True)
    return _summary(words, method) if words else _summary(words, "tesseract")
