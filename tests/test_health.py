from fastapi.testclient import TestClient

from tomato_live.main import app


def test_liveness_and_request_id():
    with TestClient(app) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"]
