from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_reports_backend_status() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"service": "fitos-backend", "status": "ok"}


def test_openapi_describes_the_health_endpoint() -> None:
    response = client.get("/api/openapi.json")

    assert response.status_code == 200
    assert "get" in response.json()["paths"]["/api/health"]
