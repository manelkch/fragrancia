"""GET /v1/dashboard/summary : chiffres du jour, heures, stock bas et alertes, lus dans les tables realtime."""
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import bearer

anonymous = TestClient(app)


def add_window(db, minutes_ago, created, paid, failed=0, revenue=0):
    db.execute(
        "INSERT INTO realtime.order_metrics (window_start, window_end, orders_created, orders_paid, payment_failed, "
        "orders_cancelled, revenue_cents, last_event_time) VALUES (date_trunc('minute', now()) - make_interval("
        "mins => %s), date_trunc('minute', now()) - make_interval(mins => %s - 1), %s, %s, %s, 0, %s, "
        "date_trunc('minute', now()) - make_interval(mins => %s) + interval '30 seconds')",
        (minutes_ago, minutes_ago, created, paid, failed, revenue, minutes_ago))


def test_empty_day(client):
    body = client.get("/v1/dashboard/summary").json()
    assert body["kpis"]["orders"] == 0
    assert body["kpis"]["average_basket_cents"] is None
    assert body["freshness_seconds"] is None
    assert body["timezone"] == "Europe/Paris"
    assert len(body["orders_per_hour"]) >= 1 and all(h["orders"] == 0 for h in body["orders_per_hour"])


def test_kpis_and_hours_come_from_windows(client, db):
    add_window(db, 0, created=4, paid=3, failed=1, revenue=9000)
    db.execute("INSERT INTO realtime.cart_sessions VALUES ('s1', now() - interval '40 min', now() - interval '10 min',"
               " 7, 2, 12000, false, true, now())")
    body = client.get("/v1/dashboard/summary").json()
    k = body["kpis"]
    assert (k["orders"], k["orders_paid"], k["payment_failed"], k["revenue_cents"]) == (4, 3, 1, 9000)
    assert k["average_basket_cents"] == 3000
    assert k["abandoned_carts"] == 1
    assert sum(h["orders"] for h in body["orders_per_hour"]) == 4
    assert body["freshness_seconds"] is not None


def test_low_stock_uses_sales_rate(client, db):
    db.execute("INSERT INTO inventory.stock VALUES (1, 1, 3), (2, 1, 40), (3, 1, 500), (4, 1, 0)")
    # produit 2 : 10 ventes dans la dernière minute -> rupture dans 4 min ; produit 3 : confortable
    db.execute("INSERT INTO realtime.stock_velocity (product_id, window_start, window_end, warehouse_id, units_out, "
               "quantity_after, last_event_time) VALUES (2, now() - interval '50 s', now() + interval '10 s', 1, 10, "
               "40, now()), (3, now() - interval '50 s', now() + interval '10 s', 1, 10, 500, now())")
    body = client.get("/v1/dashboard/summary").json()
    low = [(p["product_id"], p["minutes_to_stockout"]) for p in body["low_stock"]]
    assert low == [(2, 4.0), (1, None)]          # le plus urgent d'abord ; le produit à 0 n'est plus « bientôt »
    assert body["kpis"]["stockout_rate_pct"] == 25.0


def test_alerts_newest_first(client, db):
    db.execute("INSERT INTO realtime.alerts (alert_id, alert_type, severity, entity, message, value, event_time, "
               "detected_at) VALUES ('a1', 'STOCK_LOW', 'warning', 'product:1', 'm1', 3, now(), now() - interval '1 min'),"
               " ('a2', 'PAYMENT_FAILURES', 'critical', 'payments', 'm2', 4, now(), now())")
    alerts = client.get("/v1/dashboard/summary?alerts_limit=5").json()["alerts"]
    assert [a["id"] for a in alerts] == ["a2", "a1"]
    assert alerts[0]["severity"] == "critical"


def test_rights_matrix():
    url = "/v1/dashboard/summary"
    assert anonymous.get(url).status_code == 401
    assert anonymous.get(url, headers=bearer("service_account")).status_code == 403
    for role in ("admin", "catalog_manager", "analyst", "logistics"):
        assert anonymous.get(url, headers=bearer(role)).status_code == 200


def test_health_without_token():
    assert anonymous.get("/health").json() == {"status": "ok"}
