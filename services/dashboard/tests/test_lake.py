"""GET /v1/dashboard/warehouses : taux de remplissage lus dans une VRAIE table Delta (écrite ici en local).

En production la table est sur MinIO (s3://consumption/...) ; seul l'emplacement change.
"""
from datetime import datetime, timedelta, timezone

import pyarrow as pa
import pytest
from deltalake import write_deltalake
from fastapi.testclient import TestClient

from app import config
from app.main import app
from tests.conftest import bearer

NOW = datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc)


def lake_rows(paris_units: int) -> pa.Table:
    """Mêmes colonnes que consumption.warehouse_fill_rate_live (lake/fragrancia_lake/jobs/live.py)."""
    rate = round(paris_units * 100.0 / 1000, 2)
    return pa.table({
        "warehouse_id": pa.array([2, 1], pa.int32()),
        "warehouse_name": ["Lyon Sud", "Paris Nord"],
        "capacity_units": pa.array([500, 1000], pa.int32()),
        "units_snapshot": pa.array([200, 900], pa.int64()),
        "units_delta": pa.array([0, paris_units - 900], pa.int64()),
        "events_applied": pa.array([0, 3], pa.int64()),
        "last_event_time": [None, NOW - timedelta(seconds=5)],
        "units_in_stock": pa.array([200, paris_units], pa.int64()),
        "fill_rate_pct": [40.0, rate],
        "alert": [False, rate > 90],
        "status": ["normal", "saturation proche" if rate > 90 else "normal"],
        "snapshot_at": [NOW - timedelta(hours=1)] * 2,
        "computed_at": [NOW] * 2,
    })


@pytest.fixture
def lake(tmp_path, monkeypatch):
    path = str(tmp_path / "warehouse_fill_rate_live")
    monkeypatch.setattr(config, "LAKE_FILL_RATE_URI", path)
    return path


def test_fill_rates_come_from_the_lake(client, lake):
    write_deltalake(lake, lake_rows(paris_units=950), mode="overwrite")
    body = client.get("/v1/dashboard/warehouses").json()
    assert body["source"] == "lake"
    assert [w["warehouse_id"] for w in body["warehouses"]] == [1, 2]       # trié par entrepôt
    paris = body["warehouses"][0]
    assert paris["name"] == "Paris Nord"
    assert paris["fill_rate_pct"] == 95.0
    assert paris["alert"] is True and paris["status"] == "saturation proche"  # calculé par le lake, pas ici
    assert paris["events_applied"] == 3


def test_latest_version_is_read(client, lake):
    # Le lake réécrit la table à chaque calcul (une version Delta de plus) : l'API lit toujours la dernière.
    write_deltalake(lake, lake_rows(paris_units=950), mode="overwrite")
    write_deltalake(lake, lake_rows(paris_units=600), mode="overwrite")
    paris = client.get("/v1/dashboard/warehouses").json()["warehouses"][0]
    assert paris["fill_rate_pct"] == 60.0 and paris["status"] == "normal"


def test_lake_not_computed_yet_gives_503(client, lake):
    response = client.get("/v1/dashboard/warehouses")
    assert response.status_code == 503
    assert "Data Lake indisponible" in response.json()["detail"]


def test_rights_same_as_stock_warehouses(lake):
    write_deltalake(lake, lake_rows(paris_units=950), mode="overwrite")
    assert TestClient(app).get("/v1/dashboard/warehouses").status_code == 401
    for role, expected in [("logistics", 200), ("admin", 200), ("catalog_manager", 403), ("customer", 403)]:
        response = TestClient(app, headers=bearer(role)).get("/v1/dashboard/warehouses")
        assert response.status_code == expected, role
