"""Tests du temps réel : Spark en local, flux de fichiers JSON à la place de Kafka (même code de transformation),
écriture dans un vrai PostgreSQL.

Variable PG_ADMIN_DSN : connexion superutilisateur à un serveur de test, par exemple
postgresql://postgres:postgres@localhost:5432/postgres. Sans elle, les tests qui écrivent en base sont ignorés.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

os.environ.setdefault("TZ", "UTC")

REPO = Path(__file__).resolve().parents[2]
SQL = REPO / "db" / "postgreSQL"
TEST_DB = "realtime_test"


@pytest.fixture(scope="session")
def spark():
    from fragrancia_realtime.job import get_spark

    os.environ.setdefault("SPARK_MASTER", "local[2]")
    os.environ.setdefault("SPARK_SHUFFLE_PARTITIONS", "2")
    session = get_spark("fragrancia-realtime-tests")
    yield session
    session.stop()


@pytest.fixture(scope="session")
def pg_dsn():
    admin = os.getenv("PG_ADMIN_DSN")
    if not admin:
        pytest.skip("PG_ADMIN_DSN non défini : pas de serveur PostgreSQL de test")
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    dsn = make_conninfo(admin, dbname=TEST_DB)
    with psycopg.connect(dsn, autocommit=True) as conn:
        for script in ("init.sql", "volet3.sql", "volet4.sql"):
            conn.execute((SQL / script).read_text())
    yield dsn
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")


@pytest.fixture()
def db(pg_dsn):
    """Connexion à la base de test, tables realtime et outbox vidées avant chaque test."""
    with psycopg.connect(pg_dsn, autocommit=True) as conn:
        conn.execute("TRUNCATE realtime.order_metrics, realtime.stock_velocity, realtime.cart_sessions, "
                     "realtime.alerts, realtime.rejected_events, realtime.batch_log, orders.outbox, inventory.outbox")
        yield conn


@pytest.fixture()
def settings(pg_dsn, monkeypatch):
    info = conninfo_to_dict(pg_dsn)
    for key, env in (("host", "POSTGRES_HOST"), ("port", "POSTGRES_PORT"), ("dbname", "POSTGRES_DB"),
                     ("user", "POSTGRES_USER"), ("password", "POSTGRES_PASSWORD")):
        if info.get(key) is not None:
            monkeypatch.setenv(env, str(info[key]))
    monkeypatch.setenv("CART_SESSION_GAP", "2 minutes")
    from fragrancia_realtime.config import Settings
    return Settings()
