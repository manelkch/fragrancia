"""Relais de l'outbox : publie dans Kafka les événements que les services ont enregistrés dans leur base.

Boucle, pour chaque table (orders.outbox, inventory.outbox) :
  1. lire les événements non publiés, dans l'ordre (FOR UPDATE SKIP LOCKED : deux relais ne prennent pas les mêmes) ;
  2. les envoyer à Kafka (producteur idempotent, acks=all) et attendre la confirmation de chacun ;
  3. marquer published_at, puis valider.

Panne entre 2 et 3 : les messages seront renvoyés au prochain tour (au moins une fois). Ils gardent leur event_id,
donc le job Spark les reconnaît et ne les compte qu'une fois : exactly-once de bout en bout (ADR-009).
Kafka en panne : rien n'est marqué, les événements attendent dans la base. Rien n'est perdu.

Usage : python -m fragrancia_realtime.outbox_relay
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone

import psycopg
from prometheus_client import Counter, Gauge, Histogram, start_http_server

from fragrancia_realtime.kafka_admin import ensure_topics

SCHEMAS = ("orders", "inventory")

PENDING = Gauge("outbox_pending_events", "Événements enregistrés mais pas encore publiés", ["schema"])
PUBLISHED = Counter("outbox_published_total", "Événements publiés dans Kafka", ["schema", "topic"])
ERRORS = Counter("outbox_publish_errors_total", "Échecs de publication (Kafka ou base indisponible)", ["schema"])
DELAY = Histogram("outbox_publish_delay_seconds", "Enregistrement dans la base -> confirmé par Kafka", ["schema"],
                  buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 300))


class DeliveryError(RuntimeError):
    pass


def make_producer(bootstrap: str):
    from confluent_kafka import Producer
    return Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True, "acks": "all",
                     "linger.ms": 5, "message.timeout.ms": 10000})


def publish(producer, rows: list[dict]) -> None:
    """Envoie les messages et attend la confirmation de TOUS (sinon DeliveryError : rien ne sera marqué)."""
    errors = []

    def on_delivery(err, _msg):
        if err is not None:
            errors.append(err)

    for r in rows:
        producer.produce(r["topic"], key=r["event_key"].encode(), value=json.dumps(r["payload"]).encode(),
                         on_delivery=on_delivery)
        producer.poll(0)
    remaining = producer.flush(15)
    if errors or remaining:
        raise DeliveryError(f"{len(errors)} message(s) refusé(s), {remaining} sans réponse : {errors[:1]}")


def relay_once(conn, producer, schema: str, batch_size: int = 500) -> int:
    """Publie un lot d'une table outbox. Renvoie le nombre d'événements publiés."""
    with conn.transaction():
        rows = conn.execute(
            f"SELECT id, topic, event_key, payload, created_at FROM {schema}.outbox "
            "WHERE published_at IS NULL ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED", (batch_size,)).fetchall()
        if not rows:
            return 0
        publish(producer, rows)
        conn.execute(f"UPDATE {schema}.outbox SET published_at = now() WHERE id = ANY(%s)",
                     ([r["id"] for r in rows],))
    now = datetime.now(timezone.utc)
    for r in rows:
        PUBLISHED.labels(schema, r["topic"]).inc()
        DELAY.labels(schema).observe(max(0.0, (now - r["created_at"]).total_seconds()))
    return len(rows)


def pending(conn, schema: str) -> int:
    return conn.execute(f"SELECT count(*) AS n FROM {schema}.outbox WHERE published_at IS NULL").fetchone()["n"]


def main() -> None:
    from psycopg.rows import dict_row

    bootstrap = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
    poll = float(os.getenv("OUTBOX_POLL_SECONDS", "0.2"))
    start_http_server(int(os.getenv("METRICS_PORT", "9109")))
    ensure_topics(bootstrap, int(os.getenv("KAFKA_PARTITIONS", "3")))
    producer = make_producer(bootstrap)
    dsn = dict(host=os.getenv("POSTGRES_HOST", "postgres"), port=int(os.getenv("POSTGRES_PORT", "5432")),
               dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
               password=os.environ["POSTGRES_PASSWORD"])
    print(f"[outbox-relay] publie {', '.join(s + '.outbox' for s in SCHEMAS)} vers {bootstrap}", flush=True)
    conn, last_gauge = None, 0.0
    while True:
        try:
            if conn is None or conn.closed:
                conn = psycopg.connect(**dsn, row_factory=dict_row, autocommit=True)
            sent = sum(relay_once(conn, producer, schema) for schema in SCHEMAS)
            if time.monotonic() - last_gauge > 2:
                for schema in SCHEMAS:
                    PENDING.labels(schema).set(pending(conn, schema))
                last_gauge = time.monotonic()
            if not sent:
                time.sleep(poll)
        except (psycopg.OperationalError, DeliveryError) as exc:
            for schema in SCHEMAS:
                ERRORS.labels(schema).inc()
            print(f"[outbox-relay] nouvel essai dans 2 s : {exc}", file=sys.stderr, flush=True)
            conn = None if isinstance(exc, psycopg.OperationalError) else conn
            time.sleep(2)


if __name__ == "__main__":
    main()
