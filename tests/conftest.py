import pymupdf
import pytest
from app.config import Settings

@pytest.fixture
def settings(tmp_path):
    value = Settings(storage_dir=tmp_path / "storage", max_file_size_mb=5,
                     max_pdf_pages=10, pdf_render_dpi=120, ocr_enabled=False)
    value.ensure_directories()
    return value

@pytest.fixture
def digital_pdf(tmp_path):
    path = tmp_path / "digital.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100),
        "ACME SUPPLIES\nInvoice Number: INV-2026-001\n"
        "Invoice Date: 04-12-2026\nGrand Total: 123310.00", fontsize=12)
    doc.save(path)
    doc.close()
    return path

@pytest.fixture
def blank_pdf(tmp_path):
    path = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(path)
    doc.close()
    return path


# --- Phase 3 fixtures -------------------------------------------------------------------
from datetime import datetime, timezone  # noqa: E402

from app.extraction import InvoiceExtractionPipeline, PipelineConfig, build_default_registry  # noqa: E402
from tests import invoice_factory  # noqa: E402

FIXED_NOW = datetime(2024, 7, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def pipeline():
    return InvoiceExtractionPipeline(build_default_registry().create(["rule_based"]),
                                     PipelineConfig(render_dpi=200), clock=lambda: FIXED_NOW)


@pytest.fixture
def make_invoice_pdf(tmp_path):
    def _make(layout, name="invoice.pdf"):
        return invoice_factory.render_pdf(layout, tmp_path / name)
    return _make


@pytest.fixture
def extract(pipeline, make_invoice_pdf):
    """Render a layout to a real PDF, run Phase 1/2 readers and the Phase 3 pipeline."""
    def _extract(layout):
        return pipeline.run(invoice_factory.document_from_pdf(make_invoice_pdf(layout)))
    return _extract
