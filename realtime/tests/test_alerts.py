"""Règles d'alerte (Python pur, sans Spark ni base)."""
from datetime import datetime, timedelta, timezone

from fragrancia_realtime import alerts
from fragrancia_realtime.config import Settings

T0 = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
S = Settings()


def stock_row(pid=1, qty=50, out=0, end=T0, last=None):
    return {"product_id": pid, "warehouse_id": 2, "window_start": end - timedelta(minutes=1), "window_end": end,
            "units_out": out, "quantity_after": qty, "last_event_time": last or end - timedelta(seconds=1)}


def test_low_stock_raises_alert():
    [a] = alerts.stock_alerts([stock_row(qty=3, out=1)], S)
    assert (a.alert_type, a.severity, a.entity, a.value) == ("STOCK_LOW", "warning", "product:1", 3.0)
    assert "rupture estimée dans 3 min" in a.message


def test_fast_sales_raise_alert_before_threshold():
    # 40 unités, 8 vendues par minute : rupture dans 5 min < horizon de 10 min
    [a] = alerts.stock_alerts([stock_row(qty=40, out=8)], S)
    assert a.value == 40.0


def test_comfortable_stock_raises_nothing():
    assert alerts.stock_alerts([stock_row(qty=40, out=1)], S) == []


def test_stockout_is_critical():
    [a] = alerts.stock_alerts([stock_row(qty=0, out=2)], S)
    assert a.severity == "critical" and "en rupture" in a.message


def test_window_covering_the_last_minute_wins_and_id_is_stable():
    last = T0 - timedelta(seconds=5)
    rows = [stock_row(qty=2, out=4, end=T0, last=last),                           # minute écoulée : 4 sorties
            stock_row(qty=2, out=1, end=T0 + timedelta(seconds=50), last=last)]   # surtout l'avenir : 1 sortie
    [a] = alerts.stock_alerts(rows, S)
    [b] = alerts.stock_alerts(rows, S)
    assert "rupture estimée dans 0 min" in a.message or "dans 1 min" in a.message
    assert a.alert_id == b.alert_id  # rejouer le lot donne la même alerte


def order_row(created=10, paid=5, failed=0, start=T0):
    return {"window_start": start, "window_end": start + timedelta(minutes=1), "orders_created": created,
            "orders_paid": paid, "payment_failed": failed, "orders_cancelled": 0, "revenue_cents": 0,
            "last_event_time": start + timedelta(seconds=30)}


def test_payment_failures_alert():
    [a] = alerts.order_alerts([order_row(paid=2, failed=4)], {}, S)
    assert a.alert_type == "PAYMENT_FAILURES" and a.severity == "critical" and a.value == 4.0


def test_few_failures_do_not_alert():
    assert alerts.order_alerts([order_row(paid=20, failed=2)], {}, S) == []
    assert alerts.order_alerts([order_row(paid=200, failed=5)], {}, S) == []  # 2,4 % < 5 %


def test_order_spike_compares_to_baseline():
    assert alerts.order_alerts([order_row(created=30, paid=30)], {T0: 12.0}, S) == []  # 2,5 fois la normale
    [a] = alerts.order_alerts([order_row(created=40, paid=40)], {T0: 12.0}, S)
    assert a.alert_type == "ORDER_SPIKE" and "3.3 fois" in a.message
    assert alerts.order_alerts([order_row(created=400, paid=400)], {}, S) == []  # pas d'historique : pas de pic


def test_abandoned_cart_above_threshold_only():
    base = {"session_id": "s1", "session_start": T0, "session_end": T0 + timedelta(minutes=5),
            "customer_id": 7, "items_added": 2, "checked_out": False, "abandoned": True}
    [a] = alerts.cart_alerts([{**base, "cart_value_cents": 35000}], S)
    assert a.alert_type == "ABANDONED_CART" and a.entity == "customer:7" and "350,00 €" in a.message
    assert alerts.cart_alerts([{**base, "cart_value_cents": 5000}], S) == []
    assert alerts.cart_alerts([{**base, "cart_value_cents": 15000}], S) == []          # sous 300 €
    assert alerts.cart_alerts([{**base, "cart_value_cents": 35000, "abandoned": False}], S) == []
