"""Lectures du tableau de bord : schéma realtime (écrit par Spark) et stock restant (inventory.stock).
Toutes les requêtes sont en lecture seule (rôle dashboard_reader)."""
from datetime import datetime


def day_bounds(conn, tz: str) -> tuple[datetime, datetime]:
    """Début du jour (minuit dans le fuseau tz) et maintenant, en timestamptz."""
    row = conn.execute(
        "SELECT date_trunc('day', now() AT TIME ZONE %(tz)s) AT TIME ZONE %(tz)s AS day_start, now() AS now",
        {"tz": tz}).fetchone()
    return row["day_start"], row["now"]


def order_totals(conn, day_start: datetime) -> dict:
    return conn.execute(
        "SELECT coalesce(sum(orders_created), 0) AS orders, coalesce(sum(orders_paid), 0) AS orders_paid, "
        "coalesce(sum(revenue_cents), 0) AS revenue_cents, coalesce(sum(payment_failed), 0) AS payment_failed, "
        "coalesce(sum(orders_cancelled), 0) AS orders_cancelled, max(last_event_time) AS last_event_time "
        "FROM realtime.order_metrics WHERE window_start >= %s", (day_start,)).fetchone()


def orders_per_hour(conn, day_start: datetime, tz: str) -> list[dict]:
    return conn.execute(
        "SELECT date_trunc('hour', window_start AT TIME ZONE %(tz)s) AT TIME ZONE %(tz)s AS hour, "
        "sum(orders_created) AS orders, sum(revenue_cents) AS revenue_cents "
        "FROM realtime.order_metrics WHERE window_start >= %(start)s GROUP BY 1 ORDER BY 1",
        {"tz": tz, "start": day_start}).fetchall()


def abandoned_carts(conn, day_start: datetime) -> int:
    return conn.execute(
        "SELECT count(*) AS n FROM realtime.cart_sessions WHERE abandoned AND session_end >= %s",
        (day_start,)).fetchone()["n"]


def stockout_rate_pct(conn) -> float:
    row = conn.execute(
        "SELECT count(*) FILTER (WHERE quantity = 0) AS out, count(*) AS total FROM inventory.stock").fetchone()
    return round(100.0 * row["out"] / row["total"], 2) if row["total"] else 0.0


def low_stock(conn, low_units: int, horizon_minutes: float, limit: int) -> list[dict]:
    """Produits encore en stock mais bientôt en rupture : sous le seuil, ou épuisés avant l'horizon au rythme de
    la dernière minute (fenêtres glissantes calculées par Spark)."""
    return conn.execute(
        """
        WITH rate AS (
            SELECT product_id, max(units_out)::float AS per_min
            FROM realtime.stock_velocity
            WHERE window_end > now() - interval '70 seconds'
            GROUP BY product_id
        )
        SELECT s.product_id, s.warehouse_id, s.quantity,
               coalesce(r.per_min, 0) AS units_per_minute,
               CASE WHEN r.per_min > 0 THEN round((s.quantity / r.per_min)::numeric, 1)::float END
                   AS minutes_to_stockout
        FROM inventory.stock s
        LEFT JOIN rate r USING (product_id)
        WHERE s.quantity > 0
          AND (s.quantity <= %(low)s OR (r.per_min > 0 AND s.quantity / r.per_min <= %(horizon)s))
        ORDER BY minutes_to_stockout ASC NULLS LAST, s.quantity ASC, s.product_id
        LIMIT %(limit)s
        """,
        {"low": low_units, "horizon": horizon_minutes, "limit": limit}).fetchall()


def alerts(conn, day_start: datetime, limit: int) -> list[dict]:
    return conn.execute(
        "SELECT alert_id AS id, alert_type AS type, severity, entity, message, value::float AS value, "
        "event_time, detected_at FROM realtime.alerts WHERE detected_at >= %s "
        "ORDER BY detected_at DESC, alert_id LIMIT %s", (day_start, limit)).fetchall()
