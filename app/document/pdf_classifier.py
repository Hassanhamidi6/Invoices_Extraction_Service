from pathlib import Path
import pymupdf

def _image_coverage(page):
    page_area = max(float(page.rect.width * page.rect.height), 1.0)
    area, count = 0.0, 0
    try:
        for info in page.get_image_info(xrefs=True):
            bbox = info.get("bbox")
            if bbox:
                rect = pymupdf.Rect(bbox) & page.rect
                if not rect.is_empty:
                    area += rect.get_area()
                    count += 1
    except Exception:
        count = len(page.get_images(full=True))
    ratio = min(area / page_area, 1.0)
    return ratio, count

def classify_pdf_pages(file_path: Path, *, min_digital_text_chars=30):
    results = []
    with pymupdf.open(file_path) as doc:
        for index, page in enumerate(doc):
            text = page.get_text("text").strip()
            meaningful = sum(char.isalnum() for char in text)
            ratio, image_count = _image_coverage(page)
            has_text = meaningful >= min_digital_text_chars
            has_raster = ratio >= 0.35
            if has_text and has_raster:
                kind = "hybrid"
            elif has_text:
                kind = "digital"
            elif has_raster:
                kind = "scanned"
            else:
                kind = "unknown"
            results.append({
                "page_number": index + 1, "page_type": kind,
                "text_length": len(text),
                "meaningful_character_count": meaningful,
                "image_count": image_count,
                "image_area_ratio": round(ratio, 4),
                "has_meaningful_native_text": has_text,
                "has_substantial_raster": has_raster
            })
    return results
