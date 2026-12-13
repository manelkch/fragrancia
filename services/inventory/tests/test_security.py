from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import bearer

anonymous = TestClient(app)
RESERVE = {"order_id": 1, "items": [{"product_id": 1, "quantity": 1}]}


def test_inventory_needs_a_token():
    assert anonymous.get("/v1/warehouses").status_code == 401


def test_warehouses_matrix():
    assert anonymous.get("/v1/warehouses", headers=bearer("analyst")).status_code == 200
    assert anonymous.get("/v1/warehouses", headers=bearer("catalog_manager")).status_code == 403
    assert anonymous.get("/v1/warehouses", headers=bearer("service_account")).status_code == 403


def test_put_inventory_matrix():
    body = {"warehouse_id": 1, "quantity": 3}
    assert anonymous.put("/v1/inventory/1", json=body, headers=bearer("analyst")).status_code == 403
    assert anonymous.put("/v1/inventory/1", json=body, headers=bearer("logistics")).status_code == 200


def test_only_service_account_or_admin_reserve():
    assert anonymous.post("/v1/reservations", json=RESERVE, headers=bearer("logistics")).status_code == 403
    assert anonymous.post("/v1/reservations", json=RESERVE, headers=bearer("service_account")).status_code == 201
