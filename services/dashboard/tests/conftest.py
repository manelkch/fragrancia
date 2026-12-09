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
        config.CACHE_SECONDS = 0  # chaque test lit la base
        with get_connection() as conn:
            for script in ("init.sql", "volet3.sql", "volet4.sql"):
                conn.execute((SQL_DIR / script).read_text())
        yield


@pytest.fixture(autouse=True)
def empty_tables(test_db):
    assert config.POSTGRES_DB == "test", "Sécurité : les tests ne tournent que sur la base jetable"
    with get_connection() as conn:
        conn.execute("TRUNCATE realtime.order_metrics, realtime.stock_velocity, realtime.cart_sessions, "
                     "realtime.alerts, inventory.stock, inventory.warehouses RESTART IDENTITY CASCADE")
        conn.execute("INSERT INTO inventory.warehouses (name, capacity_units) VALUES ('Lyon', 1000)")


@pytest.fixture
def db():
    with get_connection() as conn:
        conn.autocommit = True  # chaque insertion est visible tout de suite par l'API
        yield conn


@pytest.fixture
def client():
    return TestClient(app, headers=bearer("analyst"))


def bearer(*roles: str) -> dict:
    return {"Authorization": f"Bearer {create_token(99, list(roles))}"}
