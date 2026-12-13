import os
from pathlib import Path

# Secret de test, posé AVANT d'importer l'application (load_dotenv n'écrase pas une variable déjà définie).
os.environ["JWT_SECRET"] = "secret-de-test-uniquement-au-moins-32-octets"

import bcrypt  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from testcontainers.community.postgres import PostgresContainer  # noqa: E402

from app import config  # noqa: E402
from app.db import get_connection  # noqa: E402
from app.main import app  # noqa: E402

INIT_SQL = Path(__file__).resolve().parents[3] / "db" / "postgreSQL" / "init.sql"
TEST_PASSWORD = "motdepasse-de-test"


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
def sample_data(test_db):
    assert config.POSTGRES_DB == "test", "Sécurité : les tests ne tournent que sur la base jetable"
    password_hash = bcrypt.hashpw(TEST_PASSWORD.encode(), bcrypt.gensalt(4)).decode()
    with get_connection() as conn:
        conn.execute("TRUNCATE auth.user_roles, auth.users, auth.roles RESTART IDENTITY CASCADE")
        conn.execute(
            "INSERT INTO auth.roles (name, description) VALUES "
            "('admin', 'Administrateur'), ('analyst', 'Analyste'), ('logistics', 'Logistique')"
        )
        conn.execute(
            "INSERT INTO auth.users (email, password_hash, is_active, created_at) VALUES "
            "('admin@test.local', %s, TRUE, now()), "
            "('analyst@test.local', %s, TRUE, now()), "
            "('off@test.local', %s, FALSE, now())",
            (password_hash, password_hash, password_hash),
        )
        conn.execute("INSERT INTO auth.user_roles (user_id, role_id) VALUES (1, 1), (2, 2), (3, 1)")


@pytest.fixture
def client():
    return TestClient(app)


def login(client, email):
    response = client.post("/v1/auth/login", json={"email": email, "password": TEST_PASSWORD})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
