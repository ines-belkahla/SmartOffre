from fastapi.testclient import TestClient

from offer_api.main import app


def test_health_endpoint() -> None:
    response = TestClient(app).get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers["x-request-id"]
    assert response.json() == {
        "status": "ok",
        "application": "SmartOffre API",
        "environment": "development",
    }
