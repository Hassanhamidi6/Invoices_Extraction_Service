"""Phase 3 invoice extraction endpoints (additive; Phase 1/2 endpoints are unchanged)."""
import logging

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.api.v1.uploads import accept_pdf_upload
from app.config import get_settings
from app.document.pdf_validator import PDFValidationError
from app.repositories.invoice_result_repository import InvalidDocumentId
from app.schemas.invoice import INVOICE_SCHEMA_VERSION, InvoiceExtractionResult
from app.services.invoice_service import InvoiceExtractionService, build_invoice_service
from app.services.processing_service import ProcessingError

router = APIRouter(prefix="/invoices", tags=["invoices"])
logger = logging.getLogger(__name__)


def get_invoice_service() -> InvoiceExtractionService:
    return build_invoice_service(get_settings())


@router.post("/extract", response_model=InvoiceExtractionResult,
             response_model_exclude_none=False)
async def extract_invoice(
        file: UploadFile = File(...),
        include_document: bool = Query(False, description="Embed the raw Phase 1/2 representation."),
        service: InvoiceExtractionService = Depends(get_invoice_service)):
    settings = service.settings
    document_id, filename, saved_path = await accept_pdf_upload(
        file, settings.upload_dir, settings.max_file_size_bytes)
    try:
        # OCR takes seconds per page: run it off the event loop so the server keeps
        # answering other requests (UI, /health, other uploads) meanwhile.
        return await run_in_threadpool(
            service.extract_from_pdf, saved_path, document_id=document_id, filename=filename,
            include_document=include_document)
    except PDFValidationError as exc:
        saved_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProcessingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Invoice extraction failed for %s", document_id)
        raise HTTPException(status_code=500, detail="Invoice extraction failed.") from exc


@router.get("/schema")
def invoice_schema():
    """JSON Schema of the versioned extraction result contract."""
    return {"schema_version": INVOICE_SCHEMA_VERSION,
            "json_schema": InvoiceExtractionResult.model_json_schema(mode="serialization")}


@router.get("/{document_id}", response_model=InvoiceExtractionResult)
def get_invoice_result(document_id: str,
                       service: InvoiceExtractionService = Depends(get_invoice_service)):
    try:
        result = service.get_result(document_id)
    except InvalidDocumentId as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="No extraction result for this document.")
    return result
