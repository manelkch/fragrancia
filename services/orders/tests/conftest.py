import os

# Secret de test, posé AVANT d'importer l'application (load_dotenv n'écrase pas une variable déjà définie).
os.environ["JWT_SECRET"] = "secret-de-test-uniquement-au-moins-32-octets"

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from testcontainers.community.postgres import PostgresContainer

from fragrancia_common.security import create_token

from app import config
from app.clients import catalog_client, inventory_client, payment_client
from app.db import get_connection
from app.exceptions import ProductUnavailable, ServiceUnavailable
from app.main import app

SQL_DIR = Path(__file__).resolve().parents[3] / "db" / "postgreSQL"


@pytest.fixture(scope="session", autouse=True)
def test_db():
    with PostgresContainer("postgres:16", username="test", password="test", dbname="test", driver=None) as pg:
        config.POSTGRES_HOST = pg.get_container_host_ip()
        config.POSTGRES_PORT = int(pg.get_exposed_port(5432))
        config.POSTGRES_DB = pg.dbname
        config.POSTGRES_USER = pg.username
        config.POSTGRES_PASSWORD = pg.password
        with get_connection() as conn:
            conn.execute((SQL_DIR / "init.sql").read_text())
            conn.execute((SQL_DIR / "volet3.sql").read_text())
            conn.execute((SQL_DIR / "volet4.sql").read_text())  # outbox des événements Kafka (volet 4)
        yield


@pytest.fixture(autouse=True)
def sample_data(test_db):
    assert config.POSTGRES_DB == "test", "Sécurité : les tests ne tournent que sur la base jetable"
    with get_connection() as conn:
        conn.execute(
            "TRUNCATE orders.outbox, orders.idempotency_keys, orders.order_items, orders.orders, orders.customers "
            "RESTART IDENTITY CASCADE"
        )
        conn.execute("INSERT INTO orders.customers (name, email) VALUES ('Alice Test', 'alice@test.local')")


class FakeServices:
    """Faux Catalogue, Stock et Paiement : on choisit leurs réponses et on note leurs appels."""

    def __init__(self):
        self.prices = {1: 3000, 2: 5000}
        self.stock_ok = True
        self.stock_down = False
        self.payment_status = "AUTHORIZED"
        self.reserve_calls = []
        self.release_calls = []
        self.pay_calls = []

    def get_price_cents(self, product_id):
        if product_id not in self.prices:
            raise ProductUnavailable(product_id)
        return self.prices[product_id]

    def reserve(self, order_id, items):
        if self.stock_down:
            raise ServiceUnavailable("Stock")
        self.reserve_calls.append(order_id)
        return self.stock_ok

    def release(self, order_id):
        self.release_calls.append(order_id)

    def stock_alerts(self):
        if self.stock_down:
            return None
        return {"total_products": 2000, "out_of_stock_count": 47, "out_of_stock_rate_pct": 2.4,
                "low_stock": [{"product_id": 7, "warehouse_id": 1, "quantity": 0}]}

    def pay(self, order_id, amount_cents):
        self.pay_calls.append(amount_cents)
        return self.payment_status


@pytest.fixture
def fakes(monkeypatch):
    fake = FakeServices()
    monkeypatch.setattr(catalog_client, "get_price_cents", fake.get_price_cents)
    monkeypatch.setattr(inventory_client, "reserve", fake.reserve)
    monkeypatch.setattr(inventory_client, "release", fake.release)
    monkeypatch.setattr(payment_client, "pay", fake.pay)
    monkeypatch.setattr(inventory_client, "stock_alerts", fake.stock_alerts)
    return fake


@pytest.fixture
def client():
    """Client connecté en admin : les tests métier ne s'occupent pas des droits."""
    return TestClient(app, headers=bearer("admin"))


def bearer(*roles: str) -> dict:
    return {"Authorization": f"Bearer {create_token(99, list(roles))}"}