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

INIT_SQL = Path(__file__).resolve().parents[3] / "db" / "postgreSQL" / "init.sql"


@pytest.fixture(scope="session", autouse=True)
def test_db():
    with PostgresContainer("postgres:16", username="test", password="test", dbname="test", driver=None) as pg:
        config.POSTGRES_HOST = pg.get_container_host_ip()
        config.POSTGRES_PORT = int(pg.get_exposed_port(5432))
        config.POSTGRES_DB = pg.dbname
        config.POSTGRES_USER = pg.username
        config.POSTGRES_PASSWORD = pg.password
        with get_connection() as conn:
            conn.execute(INIT_SQL.read_text())
        yield


@pytest.fixture(autouse=True)
def empty_payments(test_db):
    assert config.POSTGRES_DB == "test", "Sécurité : les tests ne tournent que sur la base jetable"
    with get_connection() as conn:
        conn.execute("TRUNCATE payments.payments RESTART IDENTITY")


@pytest.fixture
def client():
    """Client connecté en admin : les tests métier ne s'occupent pas des droits."""
    return TestClient(app, headers=bearer("admin"))


def bearer(*roles: str) -> dict:
    return {"Authorization": f"Bearer {create_token(99, list(roles))}"}