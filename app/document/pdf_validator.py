from pathlib import Path
import pymupdf

class PDFValidationError(ValueError):
    pass

def validate_pdf(file_path: Path, *, max_pages: int, max_file_size_bytes: int):
    if not file_path.is_file():
        raise PDFValidationError("Uploaded file was not saved.")
    size = file_path.stat().st_size
    if size <= 0:
        raise PDFValidationError("The uploaded file is empty.")
    if size > max_file_size_bytes:
        raise PDFValidationError("The PDF exceeds the configured file-size limit.")
    with file_path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise PDFValidationError("File signature is not a PDF.")
    try:
        with pymupdf.open(file_path) as doc:
            if doc.is_encrypted:
                raise PDFValidationError("Password-protected PDFs are not supported.")
            if doc.page_count < 1:
                raise PDFValidationError("The PDF contains no pages.")
            if doc.page_count > max_pages:
                raise PDFValidationError(f"PDF exceeds the {max_pages}-page limit.")
            return {"valid": True, "page_count": doc.page_count,
                    "file_size_bytes": size}
    except PDFValidationError:
        raise
    except Exception as exc:
        raise PDFValidationError(f"Unable to parse PDF: {exc}") from exc
