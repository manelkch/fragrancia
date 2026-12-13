from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import bearer

anonymous = TestClient(app)


def test_payments_need_a_token():
    assert anonymous.get("/v1/payments/1").status_code == 401


def test_only_admin_and_service_account_see_payments():
    assert anonymous.get("/v1/payments/1", headers=bearer("catalog_manager")).status_code == 403
    assert anonymous.get("/v1/payments/1", headers=bearer("analyst")).status_code == 403
    assert anonymous.get("/v1/payments/1", headers=bearer("service_account")).status_code == 404
