"""Tests du socle de données (volet 1) sur un vrai PostgreSQL.

Variable PG_ADMIN_DSN : connexion superutilisateur à un serveur de test (jamais la base de production),
par exemple  postgresql://postgres:postgres@localhost:5432/postgres
Chaque session crée une base neuve « volet1_test », y applique les scripts du projet et le seed, puis la supprime.
"""
import os
import shutil
import subprocess
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

REPO = Path(__file__).resolve().parents[2]
SQL = REPO / "db" / "postgreSQL"
TEST_DB = "volet1_test"
ROLE_PASSWORDS = {"ORDERS_DB_PASSWORD": "orders-test-pw", "PAYMENTS_DB_PASSWORD": "payments-test-pw",
                  "INVENTORY_DB_PASSWORD": "inventory-test-pw", "AUTH_DB_PASSWORD": "auth-test-pw",
                  "LAKE_DB_PASSWORD": "lake-test-pw", "OUTBOX_RELAY_DB_PASSWORD": "relay-test-pw",
                  "REALTIME_DB_PASSWORD": "realtime-test-pw", "DASHBOARD_DB_PASSWORD": "dashboard-test-pw"}


def _admin_dsn() -> str:
    dsn = os.getenv("PG_ADMIN_DSN")
    if not dsn:
        pytest.skip("PG_ADMIN_DSN non défini : pas de serveur PostgreSQL de test")
    return dsn


def _run_psql(dsn: str, *args: str, env: dict | None = None) -> None:
    subprocess.run(["psql", dsn, "-q", "-v", "ON_ERROR_STOP=1", *args], check=True, env={**os.environ, **(env or {})},
                   capture_output=True, text=True)


@pytest.fixture(scope="session")
def db_dsn():
    admin = _admin_dsn()
    if shutil.which("psql") is None:
        pytest.skip("psql introuvable")
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    dsn = make_conninfo(admin, dbname=TEST_DB)
    _run_psql(dsn, "-f", str(SQL / "init.sql"), "-f", str(SQL / "volet3.sql"))
    _run_psql(dsn, "-f", str(REPO / "data" / "seed" / "postgres_seed.sql"))
    _run_psql(dsn, "-v", "demo_password=demo-test-pw", "-f", str(REPO / "data" / "seed" / "auth_seed.sql"))
    # Scripts de rôles, exactement comme au démarrage du conteneur (variables libpq pour la connexion).
    info = conninfo_to_dict(dsn)
    env = {**ROLE_PASSWORDS, "POSTGRES_USER": info.get("user", "postgres"), "POSTGRES_DB": TEST_DB,
           "PGHOST": info.get("host", "localhost"), "PGPORT": str(info.get("port", 5432)),
           "PGPASSWORD": info.get("password", "")}
    for script in ("volet2-lake-role.sh", "volet1-service-roles.sh"):
        subprocess.run(["bash", str(SQL / script)], check=True, env={**os.environ, **env}, capture_output=True, text=True)
    # Volet 4 : outbox, schéma realtime et leurs rôles (05-volet4.sql puis 06-volet4-roles.sh dans le conteneur).
    _run_psql(dsn, "-f", str(SQL / "volet4.sql"))
    subprocess.run(["bash", str(SQL / "volet4-roles.sh")], check=True, env={**os.environ, **env},
                   capture_output=True, text=True)
    yield dsn
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture()
def conn(db_dsn):
    """Connexion superutilisateur ; chaque test est annulé à la fin (la base reste identique)."""
    with psycopg.connect(db_dsn) as c:
        yield c
        c.rollback()


@pytest.fixture()
def connect_as(db_dsn):
    """Connexion avec le rôle d'un service, par TCP avec mot de passe (comme les conteneurs)."""
    opened = []

    def _connect(role: str, password: str):
        info = conninfo_to_dict(db_dsn)
        c = psycopg.connect(make_conninfo(db_dsn, user=role, password=password,
                                          host="127.0.0.1" if info.get("host", "").startswith("/") else info.get("host")))
        opened.append(c)
        return c

    yield _connect
    for c in opened:
        c.close()
