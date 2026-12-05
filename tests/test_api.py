from fastapi.testclient import TestClient
from app.main import app

def test_health():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert "tesseract_available" in response.json()

def test_rejects_wrong_extension():
    response = TestClient(app).post(
        "/api/v1/documents/process",
        files={"file": ("invoice.txt", b"not pdf", "text/plain")})
    assert response.status_code == 415
