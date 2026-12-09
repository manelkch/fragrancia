from datetime import date, datetime, timezone

from app.clients import inventory_client
from app.db import get_connection
from app.repositories import dashboard_repository as repo


def summary(day: date | None) -> dict:
    day = day or datetime.now(timezone.utc).date()
    with get_connection() as conn:
        totals = repo.day_totals(conn, day)
        by_hour = repo.orders_by_hour(conn, day)
    paid = totals["paid_count"]
    return {
        "day": day,
        "orders_count": totals["orders_count"],
        "revenue_cents": totals["revenue_cents"],
        "average_basket_cents": totals["revenue_cents"] // paid if paid else 0,
        "payment_failed_count": totals["payment_failed_count"],
        # Toujours 24 valeurs : les heures sans commande valent 0 (le graphique n'a pas de trou).
        "orders_by_hour": [{"hour": h, "count": by_hour.get(h, 0)} for h in range(24)],
        # Dégradation douce : None si Stock ne répond pas, le reste de la vue d'ensemble s'affiche quand même.
        "stock": inventory_client.stock_alerts(),
    }
