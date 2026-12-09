"""Volet 4 : chaque étape d'une commande laisse un événement dans orders.outbox (même transaction)."""
from app.db import get_connection

from tests.test_orders import post_order


def outbox() -> list[dict]:
    with get_connection() as conn:
        return conn.execute(
            "SELECT topic, event_key, event_type, payload FROM orders.outbox ORDER BY id"
        ).fetchall()


def test_paid_order_publishes_created_then_paid(client, fakes):
    order = post_order(client).json()

    events = outbox()
    assert [e["event_type"] for e in events] == ["ORDER_CREATED", "ORDER_PAID"]
    for e in events:
        assert e["topic"] == "fragrancia.order-events"
        assert e["event_key"] == str(order["id"])
        assert e["payload"]["order_id"] == order["id"]
        assert e["payload"]["total_cents"] == 2 * 3000 + 5000
        assert e["payload"]["item_count"] == 3
        assert e["payload"]["event_time"].endswith("Z")
    assert len({e["payload"]["event_id"] for e in events}) == 2


def test_payment_failure_is_published(client, fakes):
    fakes.payment_status = "REFUSED"
    post_order(client)

    assert [e["event_type"] for e in outbox()] == ["ORDER_CREATED", "ORDER_PAYMENT_FAILED"]


def test_out_of_stock_is_published_as_cancelled(client, fakes):
    fakes.stock_ok = False
    post_order(client)

    assert [e["event_type"] for e in outbox()] == ["ORDER_CREATED", "ORDER_CANCELLED"]


def test_replayed_request_publishes_nothing_more(client, fakes):
    post_order(client)
    post_order(client)  # même Idempotency-Key

    assert len(outbox()) == 2


def test_rejected_order_publishes_nothing(client, fakes):
    post_order(client, body={"customer_id": 999, "items": [{"product_id": 1, "quantity": 1}]})

    assert outbox() == []
