import os

# Secret de test, posé AVANT d'importer l'application (load_dotenv n'écrase pas une variable déjà définie).
os.environ["JWT_SECRET"] = "secret-de-test-uniquement-au-moins-32-octets"

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from testcontainers.community.postgres import PostgresContainer

from fragrancia_common.security import create_token

from app import config
from app.db import get_connection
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
            "TRUNCATE inventory.outbox, inventory.reservations, inventory.stock, inventory.warehouses "
            "RESTART IDENTITY CASCADE"
        )
        conn.execute(
            "INSERT INTO inventory.warehouses (name, capacity_units) "
            "VALUES ('Test A', 100), ('Vide', 50)"
        )
        conn.execute(
            "INSERT INTO inventory.stock (product_id, warehouse_id, quantity) "
            "VALUES (1, 1, 10), (2, 1, 5)"
        )


@pytest.fixture
def client():
    """Client connecté en admin : les tests métier ne s'occupent pas des droits."""
    return TestClient(app, headers=bearer("admin"))


def bearer(*roles: str) -> dict:
    return {"Authorization": f"Bearer {create_token(99, list(roles))}"}