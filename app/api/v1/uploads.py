"""Shared, size-limited streaming upload handling for PDF endpoints."""
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile

CHUNK_SIZE = 1024 * 1024


async def save_upload(upload: UploadFile, destination: Path, max_bytes: int):
    total = 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("wb") as output:
            while chunk := await upload.read(CHUNK_SIZE):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(status_code=413,
                                        detail="Upload exceeds configured size limit.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    if total == 0:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")


async def accept_pdf_upload(file: UploadFile, upload_dir: Path, max_bytes: int):
    """Validate the extension, stream to disk and return (document_id, filename, path)."""
    filename = Path(file.filename or "upload.pdf").name
    if Path(filename).suffix.lower() != ".pdf":
        await file.close()
        raise HTTPException(status_code=415, detail="Only PDF files are accepted.")
    document_id = "doc_" + uuid4().hex
    saved_path = upload_dir / f"{document_id}.pdf"
    await save_upload(file, saved_path, max_bytes)
    return document_id, filename, saved_path
