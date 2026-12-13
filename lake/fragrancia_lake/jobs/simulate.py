"""Publie des événements de stock et de livraison dans Kafka (simulateur de producteur).

Usage : python -m fragrancia_lake.jobs.simulate --scenario normal --count 200 --rate 50
        python -m fragrancia_lake.jobs.simulate --scenario saturate --warehouse 2   (Lyon passe au-dessus de 90 %)
        python -m fragrancia_lake.jobs.simulate --scenario dirty
"""
from __future__ import annotations

import argparse
import os
import random
import time

from fragrancia_lake.kafka_admin import ensure_topics
from fragrancia_lake.simulator import generate


def main() -> None:
    from confluent_kafka import Producer

    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=("normal", "saturate", "dirty"), default="normal")
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--rate", type=float, default=0, help="messages par seconde (0 = au plus vite)")
    ap.add_argument("--warehouse", type=int, default=2)
    ap.add_argument("--units", type=int, default=13000)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    bootstrap = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
    ensure_topics(bootstrap)
    # Idempotence + acks=all : un envoi renvoyé après une coupure réseau n'est pas écrit deux fois dans Kafka.
    producer = Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True, "acks": "all"})
    events = generate(args.scenario, args.count, random.Random(args.seed), warehouse_id=args.warehouse, units=args.units)
    for topic, key, value in events:
        producer.produce(topic, key=key, value=value)
        producer.poll(0)
        if args.rate:
            time.sleep(1.0 / args.rate)
    producer.flush()
    print(f"{len(events)} messages publiés (scénario {args.scenario})")


if __name__ == "__main__":
    main()
