import time
from datetime import timedelta
from zoneinfo import ZoneInfo

from app import config
from app.db import get_connection
from app.repositories import dashboard_repository as repo

_cache: dict[tuple, tuple[float, dict]] = {}


def _hours(day_start, now, rows: list[dict], tz: str) -> list[dict]:
    """Une entrée par heure depuis minuit, y compris les heures sans commande (graphique continu)."""
    by_hour = {r["hour"]: r for r in rows}
    out, hour = [], day_start
    while hour <= now:
        r = by_hour.get(hour, {})
        out.append({"hour": hour.astimezone(ZoneInfo(tz)), "orders": int(r.get("orders") or 0),
                    "revenue_cents": int(r.get("revenue_cents") or 0)})
        hour += timedelta(hours=1)
    return out


def build_summary(alerts_limit: int, low_stock_limit: int) -> dict:
    tz = config.TIMEZONE
    with get_connection() as conn:
        day_start, now = repo.day_bounds(conn, tz)
        totals = repo.order_totals(conn, day_start)
        hours = repo.orders_per_hour(conn, day_start, tz)
        kpis = {
            "orders": totals["orders"], "orders_paid": totals["orders_paid"],
            "revenue_cents": totals["revenue_cents"],
            "average_basket_cents": (round(totals["revenue_cents"] / totals["orders_paid"])
                                     if totals["orders_paid"] else None),
            "payment_failed": totals["payment_failed"], "orders_cancelled": totals["orders_cancelled"],
            "abandoned_carts": repo.abandoned_carts(conn, day_start),
            "stockout_rate_pct": repo.stockout_rate_pct(conn),
        }
        low = repo.low_stock(conn, config.LOW_STOCK_UNITS, config.STOCKOUT_HORIZON_MINUTES, low_stock_limit)
        alerts = repo.alerts(conn, day_start, alerts_limit)
    last = totals["last_event_time"]
    return {
        "generated_at": now, "day": day_start.astimezone(ZoneInfo(tz)).date(), "timezone": tz,
        "freshness_seconds": round((now - last).total_seconds(), 1) if last else None,
        "kpis": kpis, "orders_per_hour": _hours(day_start, now, hours, tz), "low_stock": low, "alerts": alerts,
    }


def get_summary(alerts_limit: int, low_stock_limit: int) -> dict:
    """Résultat gardé CACHE_SECONDS secondes : un écran rafraîchi par plusieurs personnes ne multiplie pas
    les requêtes en base (temps de réponse p95 < 500 ms visé pour le rôle analyst)."""
    key = (alerts_limit, low_stock_limit)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < config.CACHE_SECONDS:
        return hit[1]
    summary = build_summary(alerts_limit, low_stock_limit)
    _cache[key] = (time.monotonic(), summary)
    return summary


def health() -> str:
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")
        return "ok"
    except Exception:
        return "degraded"
