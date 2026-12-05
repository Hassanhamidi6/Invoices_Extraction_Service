from app.schemas.document import DocumentRepresentation

def build_document_representation(*, document_id, filename, page_classifications,
                                  native_pages, rendered_pages, ocr_pages):
    pages = []
    for classification, native in zip(page_classifications, native_pages):
        number = classification["page_number"]
        ocr = ocr_pages.get(number, {})
        native_text, ocr_text = native["native_text"], ocr.get("text", "")
        combined = (native_text.rstrip() + "\n" + ocr_text.lstrip()
                    if native_text and ocr_text else native_text or ocr_text)
        words = native["native_words"] + ocr.get("words", [])
        methods = []
        if native_text or native["native_words"]:
            methods.append("native_pdf")
        if ocr.get("words"):
            methods.append(ocr.get("engine") or ocr["words"][0].get("extraction_method", "tesseract"))
        rendered = rendered_pages.get(number)
        pages.append({
            "page_number": number,
            "page_type": classification["page_type"],
            "width": native["width"], "height": native["height"],
            "native_text": native_text, "ocr_text": ocr_text,
            "text": combined, "words": words,
            "extraction_methods": methods,
            "rendered_image": rendered["image_path"] if rendered else None,
            "classification_signals": classification
        })
    kinds = {p["page_type"] for p in pages}
    if kinds == {"digital"}:
        source = "digital"
    elif kinds == {"scanned"}:
        source = "scanned"
    elif kinds <= {"digital", "hybrid"}:
        source = "hybrid" if "hybrid" in kinds else "digital"
    elif kinds <= {"scanned", "hybrid"}:
        source = "hybrid" if "hybrid" in kinds else "scanned"
    elif len(kinds) > 1:
        source = "mixed"
    else:
        source = "unknown"
    return DocumentRepresentation(
        document_id=document_id, filename=filename, page_count=len(pages),
        source_type=source, pages=pages)
