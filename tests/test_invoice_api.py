import pytest
from fastapi.testclient import TestClient

from app.api.v1.invoices import get_invoice_service
from app.config import get_settings
from app.main import app
from app.repositories import (FileSystemInvoiceResultRepository, InMemoryInvoiceResultRepository,
                              InvalidDocumentId)
from app.services.invoice_service import InvoiceExtractionService, build_pipeline
from tests import invoice_factory as factory


@pytest.fixture
def client(settings):
    service = InvoiceExtractionService(settings, build_pipeline(settings),
                                       FileSystemInvoiceResultRepository(settings.results_dir))
    app.dependency_overrides[get_invoice_service] = lambda: service
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def us_pdf_bytes(tmp_path):
    return factory.render_pdf(factory.us_invoice(), tmp_path / "us.pdf").read_bytes()


def _upload(client, content, name="invoice.pdf", **params):
    return client.post("/api/v1/invoices/extract", params=params,
                       files={"file": (name, content, "application/pdf")})


def test_extract_persist_and_retrieve(client, us_pdf_bytes, settings):
    response = _upload(client, us_pdf_bytes)
    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "1.0.0" and body["status"] == "completed"
    assert body["filename"] == "invoice.pdf" and body["document_id"].startswith("doc_")
    assert body["invoice"]["total_amount"]["value"] == "1321.00"
    assert body["document"] is None
    assert (settings.results_dir / f"{body['document_id']}.json").is_file()

    stored = client.get(f"/api/v1/invoices/{body['document_id']}")
    assert stored.status_code == 200
    assert stored.json()["invoice"] == body["invoice"]


def test_include_document_returns_phase2_representation(client, us_pdf_bytes):
    body = _upload(client, us_pdf_bytes, include_document=True).json()
    assert body["document"]["pages"][0]["page_type"] == "digital"


def test_rejects_non_pdf_and_invalid_pdf(client):
    assert _upload(client, b"hello", name="invoice.txt").status_code == 415
    assert _upload(client, b"not really a pdf", name="fake.pdf").status_code == 422
    assert _upload(client, b"", name="empty.pdf").status_code == 400


def test_get_unknown_and_malformed_ids(client):
    assert client.get("/api/v1/invoices/doc_" + "f" * 32).status_code == 404
    assert client.get("/api/v1/invoices/doc_..%2F..%2Fsecrets").status_code in (400, 404)
    assert client.get("/api/v1/invoices/not-an-id").status_code == 400


def test_schema_endpoint(client):
    body = client.get("/api/v1/invoices/schema").json()
    assert body["schema_version"] == "1.0.0"
    assert "InvoiceData" in body["json_schema"]["$defs"]


def test_phase_1_2_endpoints_unchanged(client, us_pdf_bytes):
    response = client.post("/api/v1/documents/process",
                           files={"file": ("us.pdf", us_pdf_bytes, "application/pdf")})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"document_id", "filename", "page_count", "source_type", "pages",
                         "processing_warnings"}
    assert "Northwind Digital LLC" in body["pages"][0]["text"]
    # The legacy endpoint uses global settings; remove the upload it stored.
    (get_settings().upload_dir / f"{body['document_id']}.pdf").unlink(missing_ok=True)
    assert client.get("/api/v1/documents/doc_x").status_code == 501
    assert client.get("/health").status_code == 200


def test_repositories(tmp_path, pipeline, make_invoice_pdf):
    result = pipeline.run(factory.document_from_pdf(make_invoice_pdf(factory.us_invoice())),
                          include_document=True)
    for repo in (FileSystemInvoiceResultRepository(tmp_path / "results"),
                 InMemoryInvoiceResultRepository()):
        repo.save(result)
        loaded = repo.get(result.document_id)
        assert loaded.invoice == result.invoice and loaded.document is None
        assert repo.get("doc_" + "9" * 32) is None
        with pytest.raises(InvalidDocumentId):
            repo.get("../../etc/passwd")
