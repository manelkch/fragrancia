"""Rôle customer (exigence du 13/12) : un client commande pour lui-même et ne lit que ses propres commandes."""
import pytest
from fastapi.testclient import TestClient
from fragrancia_common.security import create_token

from app.clients import auth_client
from app.db import get_connection
from app.main import app
from tests.test_orders import BODY

ITEMS = {"items": BODY["items"]}
EMAILS = {"101": "alice@test.local", "102": "bob@test.local", "103": "inconnu@test.local"}


def customer(user_id: int) -> dict:
    return {"Authorization": f"Bearer {create_token(user_id, ['customer'])}"}


ADMIN = {"Authorization": f"Bearer {create_token(1, ['admin'])}"}


@pytest.fixture(autouse=True)
def accounts(monkeypatch, fakes):
    """Bob (client n° 2) en plus d'Alice (n° 1), et un faux Auth : l'email du compte d'après le jeton."""
    with get_connection() as conn:
        conn.execute("INSERT INTO orders.customers (name, email) VALUES ('Bob Test', 'bob@test.local')")

    def account_email(authorization):
        from fragrancia_common.security import decode_token
        return EMAILS[decode_token(authorization.split()[1])["sub"]]

    monkeypatch.setattr(auth_client, "account_email", account_email)


def post(headers, key, body=ITEMS):
    return TestClient(app).post("/v1/orders", json=body, headers={**headers, "Idempotency-Key": key})


def test_customer_orders_for_himself_without_giving_his_id():
    response = post(customer(101), "a1")

    assert response.status_code == 201
    assert response.json()["customer_id"] == 1          # Alice, déduite de son jeton


def test_customer_cannot_order_for_someone_else():
    assert post(customer(101), "a2", {**ITEMS, "customer_id": 2}).status_code == 403


def test_internal_roles_must_still_give_the_customer():
    assert post(ADMIN, "x1").status_code == 422
    assert post(ADMIN, "x2", {**ITEMS, "customer_id": 2}).status_code == 201


def test_customer_lists_only_his_orders():
    post(customer(101), "a3")
    post(ADMIN, "b3", {**ITEMS, "customer_id": 2})

    alice = TestClient(app).get("/v1/orders", headers=customer(101)).json()
    everyone = TestClient(app).get("/v1/orders", headers=ADMIN).json()

    assert {o["customer_id"] for o in alice} == {1}
    assert {o["customer_id"] for o in everyone} == {1, 2}


def test_customer_cannot_read_another_customer_order_403(caplog):
    bob_order = post(ADMIN, "b4", {**ITEMS, "customer_id": 2}).json()["id"]
    alice_order = post(customer(101), "a4").json()["id"]
    client = TestClient(app)

    assert client.get(f"/v1/orders/{alice_order}", headers=customer(101)).status_code == 200
    caplog.set_level("WARNING", logger="fragrancia.security")
    response = client.get(f"/v1/orders/{bob_order}", headers=customer(101))
    assert response.status_code == 403                    # la commande de Bob : interdite à Alice (BOLA)
    assert "n'est pas le client de cette commande" in caplog.text   # refus écrit dans les logs


def test_idempotency_key_of_another_customer_is_refused():
    post(customer(102), "meme-cle")

    response = post(customer(101), "meme-cle")

    assert response.status_code == 409


def test_customer_account_not_linked_to_a_customer_is_refused():
    assert post(customer(103), "c1").status_code == 403


def test_customer_has_no_access_to_internal_routes():
    client = TestClient(app)
    assert client.get("/v1/dashboard/summary", headers=customer(101)).status_code == 403
