import os
import shutil
from pathlib import Path

import pytesseract
from pytesseract import Output

# Default install locations of the Windows installers (UB Mannheim builds), which do not
# add Tesseract to PATH by default.
_WINDOWS_CANDIDATES = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tesseract-OCR" / "tesseract.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
]


def find_tesseract(command=None):
    """Resolve the Tesseract binary: explicit setting, then PATH, then default install dirs."""
    if command:
        return command
    on_path = shutil.which("tesseract")
    if on_path:
        return on_path
    if os.name == "nt":
        for candidate in _WINDOWS_CANDIDATES:
            if candidate.is_file():
                return str(candidate)
    return None


def configure_tesseract(command=None):
    resolved = find_tesseract(command)
    if resolved:
        pytesseract.pytesseract.tesseract_cmd = resolved

def is_tesseract_available(command=None):
    configure_tesseract(command)
    try:
        pytesseract.get_tesseract_version()
        return True
    except (pytesseract.TesseractNotFoundError, OSError):
        return False

def extract_ocr_words(image_path, *, language="eng", config="--oem 3 --psm 3"):
    data = pytesseract.image_to_data(
        str(image_path), lang=language, config=config, output_type=Output.DICT)
    words = []
    for i, raw in enumerate(data["text"]):
        text = raw.strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            continue
        if conf < 0:
            continue
        left, top = int(data["left"][i]), int(data["top"][i])
        width, height = int(data["width"][i]), int(data["height"][i])
        words.append({
            "text": text,
            "bbox": {"x0": float(left), "y0": float(top),
                     "x1": float(left + width), "y1": float(top + height)},
            "confidence": max(0.0, min(conf / 100.0, 1.0)),
            "extraction_method": "tesseract",
            "coordinate_space": "rendered_pixels",
            "block_number": int(data["block_num"][i]),
            "paragraph_number": int(data["par_num"][i]),
            "line_number": int(data["line_num"][i]),
            "word_number": int(data["word_num"][i])
        })
    return words
