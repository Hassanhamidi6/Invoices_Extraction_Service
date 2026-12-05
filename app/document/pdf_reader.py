from pathlib import Path
import pymupdf

def extract_pdf_pages(file_path: Path):
    pages = []
    with pymupdf.open(file_path) as doc:
        for index, page in enumerate(doc):
            words = []
            for item in page.get_text("words", sort=True):
                x0, y0, x1, y1, text = item[:5]
                words.append({
                    "text": text,
                    "bbox": {"x0": float(x0), "y0": float(y0),
                             "x1": float(x1), "y1": float(y1)},
                    "confidence": None,
                    "extraction_method": "native_pdf",
                    "coordinate_space": "pdf_points",
                    "block_number": int(item[5]) if len(item) > 5 else None,
                    "paragraph_number": None,
                    "line_number": int(item[6]) if len(item) > 6 else None,
                    "word_number": int(item[7]) if len(item) > 7 else None
                })
            pages.append({
                "page_number": index + 1,
                "native_text": page.get_text("text", sort=True),
                "native_words": words,
                "width": float(page.rect.width),
                "height": float(page.rect.height)
            })
    return pages
