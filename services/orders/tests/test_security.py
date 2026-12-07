from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import bearer
from tests.test_orders import BODY

anonymous = TestClient(app)


def test_orders_need_a_token():
    assert anonymous.get("/v1/orders").status_code == 401


def test_analyst_reads_but_cannot_create(fakes):
    # Exemple des consignes : analyst qui fait un POST /v1/orders -> 403.
    assert anonymous.get("/v1/orders", headers=bearer("analyst")).status_code == 200
    response = anonymous.post("/v1/orders", json=BODY, headers={**bearer("analyst"), "Idempotency-Key": "k"})
    assert response.status_code == 403
    assert fakes.reserve_calls == []


def test_catalog_manager_cannot_read_orders():
    assert anonymous.get("/v1/orders", headers=bearer("catalog_manager")).status_code == 403


def test_service_account_can_create(fakes):
    response = anonymous.post("/v1/orders", json=BODY, headers={**bearer("service_account"), "Idempotency-Key": "k"})
    assert response.status_code == 201


def test_service_token_is_requested_once_then_reused(monkeypatch):
    from app.clients import service_token

    calls = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"access_token": "jeton-svc", "token_type": "bearer", "expires_in": 900}

    def fake_request(method, url, **kwargs):
        calls.append(url)
        return FakeResponse()

    from app.clients import resilience

    monkeypatch.setattr(resilience.httpx, "request", fake_request)
    monkeypatch.setattr(service_token, "_cache", {"token": None, "expires_at": 0.0})

    first = service_token.auth_header()
    second = service_token.auth_header()

    assert first == second == {"Authorization": "Bearer jeton-svc"}
    assert len(calls) == 1 and calls[0].endswith("/v1/auth/login")
