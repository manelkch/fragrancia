from app.exceptions import LakeUnavailable
from app.repositories import lake_repository as repo


def get_warehouse_fill_rates() -> dict:
    """Taux de remplissage tels que calculés par le lake : alerte et statut ne sont PAS recalculés ici
    (la règle des 90 % reste à un seul endroit, dans le lake)."""
    rows = sorted(repo.read_fill_rates(), key=lambda r: r["warehouse_id"])
    if not rows:
        raise LakeUnavailable("table vide")
    return {
        "source": "lake",
        "table": "consumption.warehouse_fill_rate_live",
        "computed_at": max(r["computed_at"] for r in rows),
        "warehouses": [
            {
                "warehouse_id": r["warehouse_id"],
                "name": r["warehouse_name"],
                "capacity_units": r["capacity_units"],
                "units_in_stock": r["units_in_stock"],
                "fill_rate_pct": r["fill_rate_pct"],
                "alert": r["alert"],
                "status": r["status"],
                "events_applied": r.get("events_applied"),
                "last_event_time": r.get("last_event_time"),
            }
            for r in rows
        ],
    }
