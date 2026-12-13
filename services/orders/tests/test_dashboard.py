from tests.conftest import bearer
from tests.test_orders import post_order


def test_summary_of_today(client, fakes):
    post_order(client, key="a", body={"customer_id": 1, "items": [{"product_id": 1, "quantity": 2}]})  # 6000, PAID
    post_order(client, key="b", body={"customer_id": 1, "items": [{"product_id": 2, "quantity": 1}]})  # 5000, PAID
    fakes.payment_status = "REFUSED"
    post_order(client, key="c", body={"customer_id": 1, "items": [{"product_id": 2, "quantity": 1}]})  # échec

    body = client.get("/v1/dashboard/summary").json()

    assert body["orders_count"] == 3
    assert body["revenue_cents"] == 11000            # les commandes non payées ne comptent pas
    assert body["average_basket_cents"] == 5500
    assert body["payment_failed_count"] == 1
    assert len(body["orders_by_hour"]) == 24
    assert sum(h["count"] for h in body["orders_by_hour"]) == 3
    assert body["stock"]["out_of_stock_count"] == 47


def test_other_day_without_orders_is_all_zero(client, fakes):
    body = client.get("/v1/dashboard/summary", params={"day": "2020-01-01"}).json()

    assert body["day"] == "2020-01-01"
    assert body["orders_count"] == 0 and body["revenue_cents"] == 0 and body["average_basket_cents"] == 0


def test_stock_down_gives_null_stock_but_summary(client, fakes):
    fakes.stock_down = True

    response = client.get("/v1/dashboard/summary")

    assert response.status_code == 200
    assert response.json()["stock"] is None


def test_summary_rights(fakes):
    from fastapi.testclient import TestClient

    from app.main import app

    anonymous = TestClient(app)
    assert anonymous.get("/v1/dashboard/summary").status_code == 401
    assert anonymous.get("/v1/dashboard/summary", headers=bearer("catalog_manager")).status_code == 200
    assert anonymous.get("/v1/dashboard/summary", headers=bearer("service_account")).status_code == 403
