"""Requêtes de la vue d'ensemble : uniquement sur les tables du schéma orders (le stock vient de l'API Stock)."""
from datetime import date

import psycopg

# Une commande « rapporte » de l'argent si elle a été payée (y compris en préparation, expédiée, livrée).
PAID_STATUSES = ("PAID", "PREPARING", "SHIPPED", "DELIVERED")


def day_totals(conn: psycopg.Connection, day: date) -> dict:
    """Totaux d'un jour en une seule lecture (FILTER = plusieurs comptes dans le même parcours)."""
    return conn.execute(
        """
        SELECT count(*) AS orders_count,
               count(*) FILTER (WHERE status = ANY(%s)) AS paid_count,
               COALESCE(sum(total_cents) FILTER (WHERE status = ANY(%s)), 0) AS revenue_cents,
               count(*) FILTER (WHERE status = 'PAYMENT_FAILED') AS payment_failed_count
        FROM orders.orders
        WHERE created_at >= %s::date AND created_at < %s::date + 1
        """,
        (list(PAID_STATUSES), list(PAID_STATUSES), day, day),
    ).fetchone()


def orders_by_hour(conn: psycopg.Connection, day: date) -> dict[int, int]:
    """{heure: nombre de commandes}, seulement pour les heures qui ont des commandes."""
    rows = conn.execute(
        """
        SELECT extract(hour FROM created_at AT TIME ZONE 'UTC')::int AS hour, count(*) AS count
        FROM orders.orders
        WHERE created_at >= %s::date AND created_at < %s::date + 1
        GROUP BY 1
        """,
        (day, day),
    ).fetchall()
    return {row["hour"]: row["count"] for row in rows}
