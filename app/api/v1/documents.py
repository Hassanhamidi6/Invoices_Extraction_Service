from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from app.config import get_settings
from app.document.pdf_validator import PDFValidationError
from app.services.processing_service import ProcessingError, process_document
from app.api.v1.uploads import CHUNK_SIZE, save_upload  # noqa: F401  (re-exported)

router = APIRouter(prefix="/documents", tags=["documents"])

@router.post("/process")
async def process_document_endpoint(file: UploadFile = File(...)):
    settings = get_settings()
    filename = Path(file.filename or "upload.pdf").name
    if Path(filename).suffix.lower() != ".pdf":
        await file.close()
        raise HTTPException(status_code=415, detail="Only PDF files are accepted.")
    document_id = "doc_" + uuid4().hex
    saved_path = settings.upload_dir / f"{document_id}.pdf"
    await save_upload(file, saved_path, settings.max_file_size_bytes)
    try:
        result = await run_in_threadpool(process_document, saved_path, document_id=document_id,
                                         filename=filename, settings=settings)
        return result.model_dump(mode="json")
    except PDFValidationError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProcessingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500,
                            detail="Document processing failed.") from exc

@router.get("/{document_id}")
def get_document(document_id: str):
    raise HTTPException(
        status_code=501,
        detail="Persistent result retrieval will be implemented with the database/job phase.")
