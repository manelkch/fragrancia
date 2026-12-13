"""Vérification exactly-once (démo de panne) : ce qui est dans Kafka == ce qui est compté dans PostgreSQL.

  1. relit tout le topic fragrancia.order-events et compte les event_id DISTINCTS par type ;
  2. additionne les compteurs de realtime.order_metrics ;
  3. affiche l'écart (attendu : 0) et le nombre de messages en double dans Kafka (renvois du relais), qui eux
     n'ont pas été comptés deux fois.

À lancer quand le trafic est arrêté et que le job a rattrapé son retard (lag = 0 dans Grafana) :
  docker compose run --rm realtime-check
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from collections import Counter

import psycopg

from fragrancia_realtime.events import TOPIC_ORDERS

COLUMNS = {"ORDER_CREATED": "orders_created", "ORDER_PAID": "orders_paid",
           "ORDER_PAYMENT_FAILED": "payment_failed", "ORDER_CANCELLED": "orders_cancelled"}


def read_topic(bootstrap: str, topic: str) -> tuple[int, dict[str, set[str]]]:
    """Renvoie (nombre de messages, {event_type: event_ids distincts}) pour tout le topic."""
    from confluent_kafka import Consumer, TopicPartition

    c = Consumer({"bootstrap.servers": bootstrap, "group.id": f"check-{uuid.uuid4()}",
                  "enable.auto.commit": False, "auto.offset.reset": "earliest"})
    parts = c.list_topics(topic, timeout=10).topics[topic].partitions
    ends = {p: c.get_watermark_offsets(TopicPartition(topic, p), timeout=10)[1] for p in parts}
    c.assign([TopicPartition(topic, p, 0) for p in parts])
    done, total, ids = {p for p, end in ends.items() if end == 0}, 0, {}
    while len(done) < len(parts):
        msg = c.poll(2)
        if msg is None:
            continue
        if msg.error():
            continue
        if msg.offset() + 1 >= ends[msg.partition()]:
            done.add(msg.partition())
        total += 1
        try:
            ev = json.loads(msg.value())
            ids.setdefault(ev["event_type"], set()).add(ev["event_id"])
        except (ValueError, KeyError, TypeError):
            pass  # message non conforme : refusé par le job, pas compté
    c.close()
    return total, ids


def counted(dsn: dict) -> Counter:
    with psycopg.connect(**dsn) as conn:
        row = conn.execute(
            "SELECT coalesce(sum(orders_created),0), coalesce(sum(orders_paid),0), coalesce(sum(payment_failed),0), "
            "coalesce(sum(orders_cancelled),0) FROM realtime.order_metrics").fetchone()
    return Counter(dict(zip(COLUMNS, row)))


def main() -> None:
    bootstrap = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
    dsn = dict(host=os.getenv("POSTGRES_HOST", "postgres"), port=int(os.getenv("POSTGRES_PORT", "5432")),
               dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
               password=os.environ["POSTGRES_PASSWORD"])
    total, ids = read_topic(bootstrap, TOPIC_ORDERS)
    in_kafka = Counter({t: len(ids.get(t, ())) for t in COLUMNS})
    in_db = counted(dsn)
    distinct = sum(in_kafka.values())
    print(f"Topic {TOPIC_ORDERS} : {total} messages, {distinct} événements distincts "
          f"({total - distinct} doublon(s) ou message(s) non conforme(s), ignorés par le job)")
    print(f"{'type':<22}{'Kafka (distincts)':>18}{'PostgreSQL':>12}{'écart':>8}")
    gap = 0
    for t in COLUMNS:
        diff = in_db[t] - in_kafka[t]
        gap += abs(diff)
        print(f"{t:<22}{in_kafka[t]:>18}{in_db[t]:>12}{diff:>8}")
    if gap:
        print("ÉCART : le job n'a peut-être pas fini de rattraper son retard (lag > 0), ou des événements sont "
              "arrivés après le watermark (realtime_late_events_total dans Grafana).")
        sys.exit(1)
    print("Écart = 0 : chaque événement est compté exactement une fois.")


if __name__ == "__main__":
    main()
