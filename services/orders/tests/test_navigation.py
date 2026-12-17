"""Volet 4 : la navigation de la boutique arrive dans orders.outbox (topic cart-events), au format du contrat."""
from fastapi.testclient import TestClient

from app.clients import catalog_client
from app.db import get_connection
from app.exceptions import ServiceUnavailable
from app.main import app

SESSION = "web-test-0001"
anonymous = TestClient(app)  # la boutique se consulte sans compte


def outbox() -> list[dict]:
    with get_connection() as conn:
        return conn.execute("SELECT topic, event_key, event_type, payload FROM orders.outbox ORDER BY id").fetchall()


def send(body: dict):
    return anonymous.post("/v1/navigation/events", json={"session_id": SESSION, **body})


def test_product_viewed_is_published_with_catalog_price(fakes):
    response = send({"event_type": "PRODUCT_VIEWED", "product_id": 1})

    assert response.status_code == 202
    [event] = outbox()
    assert event["topic"] == "fragrancia.cart-events"
    assert event["event_key"] == SESSION
    assert event["event_type"] == "PRODUCT_VIEWED"
    payload = event["payload"]
    assert payload["event_id"] == response.json()["event_id"]
    assert payload["session_id"] == SESSION
    assert payload["product_id"] == 1
    assert payload["quantity"] == 1
    assert payload["unit_price_cents"] == 3000  # prix du Catalogue
    assert payload["customer_id"] is None
    assert payload["event_time"].endswith("Z")


def test_price_sent_by_the_browser_is_ignored(fakes):
    send({"event_type": "CART_ITEM_ADDED", "product_id": 2, "quantity": 2, "unit_price_cents": 99_999_00})

    [event] = outbox()
    assert event["payload"]["quantity"] == 2
    assert event["payload"]["unit_price_cents"] == 5000


def test_checkout_completed_needs_no_product(fakes):
    assert send({"event_type": "CHECKOUT_COMPLETED"}).status_code == 202

    [event] = outbox()
    assert event["event_type"] == "CHECKOUT_COMPLETED"
    assert event["payload"]["product_id"] is None


def test_invalid_events_are_refused_and_not_published(fakes):
    assert send({"event_type": "CART_ITEM_ADDED"}).status_code == 422                    # produit manquant
    assert send({"event_type": "CART_ITEM_ADDED", "product_id": 404}).status_code == 422  # produit inconnu
    assert send({"event_type": "ORDER_PAID", "product_id": 1}).status_code == 422          # type hors contrat
    assert send({"event_type": "PRODUCT_VIEWED", "product_id": 1, "quantity": 0}).status_code == 422
    bad_session = anonymous.post("/v1/navigation/events",
                                 json={"event_type": "PRODUCT_VIEWED", "product_id": 1, "session_id": "x'; DROP"})
    assert bad_session.status_code == 422
    assert outbox() == []


def test_catalog_down_returns_503(fakes, monkeypatch):
    def down(_product_id):
        raise ServiceUnavailable("Catalogue")

    monkeypatch.setattr(catalog_client, "get_price_cents", down)

    assert send({"event_type": "PRODUCT_VIEWED", "product_id": 1}).status_code == 503
    assert outbox() == []
