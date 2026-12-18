"""Écriture des résultats dans PostgreSQL (schéma realtime), une transaction par micro-lot.

Pourquoi c'est « exactly-once » côté base (ADR-009) :
  * Spark relit Kafka depuis le dernier lot validé dans son checkpoint ; un lot interrompu est rejoué avec le
    MÊME batch_id et produit les MÊMES lignes (l'état des fenêtres est lui aussi dans le checkpoint) ;
  * chaque ligne est écrite par UPSERT sur sa clé (fenêtre, produit, session, alerte) avec la valeur complète
    de l'agrégat : réécrire un lot donne le même résultat que l'écrire une fois ;
  * tout le lot (agrégats + alertes + journal) est validé dans une seule transaction : jamais à moitié ;
  * chaque flux a SA connexion : Spark exécute les flux en parallèle, et sur une connexion partagée la transaction
    d'un flux s'imbriquerait dans celle d'un autre (erreur, ou lot perdu si l'autre flux annule la sienne).
"""
from __future__ import annotations

import time
from collections.abc import Iterable
from datetime import datetime, timedelta

import psycopg

from fragrancia_realtime.alerts import Alert
from fragrancia_realtime.config import Settings


class Sink:
    def __init__(self, settings: Settings, connect=None):
        self.settings = settings
        self._connect = connect or (lambda: psycopg.connect(**settings.pg_dsn(), autocommit=False))
        self._conns: dict[str, psycopg.Connection] = {}   # une connexion par flux (stock, orders, carts, rejects)

    def conn(self, query: str):
        conn = self._conns.get(query)
        if conn is None or conn.closed:
            last = None
            for _ in range(30):  # PostgreSQL peut démarrer après le job
                try:
                    conn = self._conns[query] = self._connect()
                    break
                except psycopg.OperationalError as exc:
                    last = exc
                    time.sleep(2)
            else:
                raise RuntimeError(f"PostgreSQL injoignable : {last}")
        return conn

    def write(self, query: str, batch_id: int, writer, max_event_time: datetime | None, rows: int) -> None:
        """Exécute writer(cur) puis journalise le lot, dans une seule transaction. Reconnecte une fois si besoin."""
        for attempt in (1, 2):
            conn = self.conn(query)
            try:
                with conn.transaction(), conn.cursor() as cur:
                    writer(cur)
                    cur.execute(
                        "INSERT INTO realtime.batch_log (query_name, batch_id, rows_written, max_event_time) "
                        "VALUES (%s, %s, %s, %s) ON CONFLICT (query_name, batch_id) DO UPDATE SET "
                        "rows_written = EXCLUDED.rows_written, max_event_time = EXCLUDED.max_event_time, "
                        "written_at = now(), attempts = realtime.batch_log.attempts + 1",
                        (query, batch_id, rows, max_event_time))
                return
            except psycopg.OperationalError:
                self._conns.pop(query, None)
                if attempt == 2:
                    raise


# ------------------------------------------------------------------ requêtes par table (appelées dans write)

def upsert_order_metrics(cur, rows: list[dict]) -> None:
    cur.executemany(
        "INSERT INTO realtime.order_metrics (window_start, window_end, orders_created, orders_paid, payment_failed, "
        "orders_cancelled, revenue_cents, last_event_time) VALUES (%(window_start)s, %(window_end)s, "
        "%(orders_created)s, %(orders_paid)s, %(payment_failed)s, %(orders_cancelled)s, %(revenue_cents)s, "
        "%(last_event_time)s) ON CONFLICT (window_start) DO UPDATE SET orders_created = EXCLUDED.orders_created, "
        "orders_paid = EXCLUDED.orders_paid, payment_failed = EXCLUDED.payment_failed, "
        "orders_cancelled = EXCLUDED.orders_cancelled, revenue_cents = EXCLUDED.revenue_cents, "
        "last_event_time = EXCLUDED.last_event_time, updated_at = now()", rows)


def order_baseline(cur, starts: Iterable[datetime], windows: int, min_windows: int = 5) -> dict[datetime, float]:
    """Moyenne des commandes par minute sur les `windows` fenêtres qui précèdent chaque fenêtre du lot.
    Absente (pas de clé) tant qu'il y a moins de `min_windows` minutes d'historique : pas de pic sans référence."""
    out = {}
    for start in starts:
        cur.execute(
            "SELECT coalesce(avg(orders_created), 0), count(*) FROM realtime.order_metrics "
            "WHERE window_start < %s AND window_start >= %s",
            (start, start - timedelta(minutes=windows)))
        avg, n = cur.fetchone()
        if n >= min_windows:
            out[start] = float(avg)
    return out


def upsert_stock_velocity(cur, rows: list[dict]) -> None:
    cur.executemany(
        "INSERT INTO realtime.stock_velocity (product_id, window_start, window_end, warehouse_id, units_out, "
        "quantity_after, last_event_time) VALUES (%(product_id)s, %(window_start)s, %(window_end)s, "
        "%(warehouse_id)s, %(units_out)s, %(quantity_after)s, %(last_event_time)s) "
        "ON CONFLICT (product_id, window_start) DO UPDATE SET window_end = EXCLUDED.window_end, "
        "warehouse_id = EXCLUDED.warehouse_id, units_out = EXCLUDED.units_out, "
        "quantity_after = EXCLUDED.quantity_after, last_event_time = EXCLUDED.last_event_time, "
        "updated_at = now()", rows)


def purge_stock_velocity(cur, keep: timedelta = timedelta(hours=2)) -> None:
    """Les fenêtres glissantes ne servent que quelques minutes : on garde 2 h (en temps des événements)."""
    cur.execute("DELETE FROM realtime.stock_velocity "
                "WHERE window_end < (SELECT max(window_end) FROM realtime.stock_velocity) - %s", (keep,))


def upsert_cart_sessions(cur, rows: list[dict]) -> None:
    cur.executemany(
        "INSERT INTO realtime.cart_sessions (session_id, session_start, session_end, customer_id, items_added, "
        "cart_value_cents, checked_out, abandoned) VALUES (%(session_id)s, %(session_start)s, %(session_end)s, "
        "%(customer_id)s, %(items_added)s, %(cart_value_cents)s, %(checked_out)s, %(abandoned)s) "
        "ON CONFLICT (session_id, session_start) DO UPDATE SET session_end = EXCLUDED.session_end, "
        "customer_id = EXCLUDED.customer_id, items_added = EXCLUDED.items_added, "
        "cart_value_cents = EXCLUDED.cart_value_cents, checked_out = EXCLUDED.checked_out, "
        "abandoned = EXCLUDED.abandoned, updated_at = now()", rows)


def upsert_alerts(cur, alerts: list[Alert]) -> None:
    """event_time (événement déclencheur) et detected_at (première détection) ne changent plus après la première
    écriture : detected_at - event_time mesure le délai événement -> alerte. Seuls la gravité, le message et la
    valeur suivent la situation."""
    cur.executemany(
        "INSERT INTO realtime.alerts (alert_id, alert_type, severity, entity, message, value, event_time) "
        "VALUES (%(alert_id)s, %(alert_type)s, %(severity)s, %(entity)s, %(message)s, %(value)s, %(event_time)s) "
        "ON CONFLICT (alert_id) DO UPDATE SET severity = EXCLUDED.severity, message = EXCLUDED.message, "
        "value = EXCLUDED.value, updated_at = now()", [a.__dict__ for a in alerts])


def insert_rejects(cur, rows: list[dict]) -> None:
    cur.executemany(
        "INSERT INTO realtime.rejected_events (topic, reason, raw_value, kafka_partition, kafka_offset) "
        "VALUES (%(kafka_topic)s, %(reason)s, left(%(raw_value)s, 2000), %(kafka_partition)s, %(kafka_offset)s) "
        "ON CONFLICT (topic, kafka_partition, kafka_offset) DO NOTHING", rows)
