from pathlib import Path
import pymupdf

def render_pdf_page(file_path: Path, page_number: int, output_path: Path, *, dpi=200):
    if not 72 <= dpi <= 400:
        raise ValueError("DPI must be between 72 and 400.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(file_path) as doc:
        if page_number < 1 or page_number > doc.page_count:
            raise ValueError("Page number is outside the document.")
        page = doc[page_number - 1]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72),
                              colorspace=pymupdf.csRGB, alpha=False)
        pix.save(output_path)
        return {"page_number": page_number, "image_path": str(output_path),
                "width": pix.width, "height": pix.height, "dpi": dpi}
