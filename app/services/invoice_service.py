"""Invoice extraction use case: PDF → Phase 1/2 representation → Phase 3 pipeline → store."""
from collections.abc import Callable
from pathlib import Path

from app.config import Settings
from app.extraction.pipeline import InvoiceExtractionPipeline, PipelineConfig
from app.extraction.registry import ExtractorRegistry, build_default_registry
from app.repositories.invoice_result_repository import (FileSystemInvoiceResultRepository,
                                                        InvoiceResultRepository)
from app.schemas.invoice import InvoiceExtractionResult
from app.services.processing_service import process_document


def build_pipeline(settings: Settings, registry: ExtractorRegistry | None = None
                   ) -> InvoiceExtractionPipeline:
    registry = registry or build_default_registry()
    config = PipelineConfig(review_confidence_threshold=settings.review_confidence_threshold,
                            validation_tolerance=settings.validation_tolerance,
                            escalation_enabled=settings.escalation_enabled,
                            render_dpi=settings.pdf_render_dpi)
    return InvoiceExtractionPipeline(registry.create(settings.invoice_extractor_names), config)


class InvoiceExtractionService:
    def __init__(self, settings: Settings, pipeline: InvoiceExtractionPipeline,
                 repository: InvoiceResultRepository | None,
                 document_processor: Callable = process_document):
        self.settings = settings
        self.pipeline = pipeline
        self.repository = repository
        self._process_document = document_processor

    def extract_from_pdf(self, file_path: Path, *, document_id: str, filename: str,
                         include_document: bool = False) -> InvoiceExtractionResult:
        """Raises PDFValidationError / ProcessingError from the Phase 1/2 pipeline."""
        document = self._process_document(file_path, document_id=document_id,
                                          filename=filename, settings=self.settings)
        result = self.pipeline.run(document, filename=filename, include_document=include_document)
        if self.repository is not None:
            self.repository.save(result)
        return result

    def get_result(self, document_id: str) -> InvoiceExtractionResult | None:
        """Raises InvalidDocumentId for malformed ids."""
        if self.repository is None:
            return None
        return self.repository.get(document_id)


def build_invoice_service(settings: Settings) -> InvoiceExtractionService:
    repository = (FileSystemInvoiceResultRepository(settings.results_dir)
                  if settings.persist_invoice_results else None)
    return InvoiceExtractionService(settings, build_pipeline(settings), repository)
