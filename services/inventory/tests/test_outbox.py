"""Volet 4 : chaque mouvement de stock laisse un événement dans inventory.outbox (même transaction)."""
from app.db import get_connection


def outbox() -> list[dict]:
    with get_connection() as conn:
        return conn.execute("SELECT topic, event_key, payload FROM inventory.outbox ORDER BY id").fetchall()


def reserve(client, order_id=1, items=None):
    items = items or [{"product_id": 1, "quantity": 3}]
    return client.post("/v1/reservations", json={"order_id": order_id, "items": items})


def test_reservation_publishes_quantity_left(client):
    reserve(client)

    [event] = outbox()
    assert event["topic"] == "fragrancia.stock-events"
    assert event["event_key"] == "1"  # clé = entrepôt
    p = event["payload"]
    assert (p["event_type"], p["product_id"], p["warehouse_id"]) == ("RESERVED", 1, 1)
    assert (p["quantity_delta"], p["quantity_after"], p["order_id"]) == (-3, 7, 1)


def test_failed_reservation_publishes_nothing(client):
    reserve(client, items=[{"product_id": 1, "quantity": 3}, {"product_id": 2, "quantity": 99}])

    assert outbox() == []  # la transaction est annulée, l'événement du produit 1 aussi


def test_replayed_reservation_publishes_once(client):
    reserve(client)
    reserve(client)

    assert len(outbox()) == 1


def test_release_publishes_stock_back(client):
    reserve(client)
    client.post("/v1/reservations/1/release")
    client.post("/v1/reservations/1/release")  # deuxième appel : rien de plus

    events = [e["payload"] for e in outbox()]
    assert [(e["event_type"], e["quantity_delta"], e["quantity_after"]) for e in events] == [
        ("RESERVED", -3, 7), ("RELEASED", 3, 10)]


def test_manual_update_publishes_adjustment(client):
    client.put("/v1/inventory/1", json={"warehouse_id": 1, "quantity": 25})
    client.put("/v1/inventory/9", json={"warehouse_id": 2, "quantity": 4})

    events = [e["payload"] for e in outbox()]
    assert [(e["event_type"], e["product_id"], e["quantity_delta"], e["quantity_after"]) for e in events] == [
        ("ADJUSTED", 1, 15, 25), ("ADJUSTED", 9, 4, 4)]
