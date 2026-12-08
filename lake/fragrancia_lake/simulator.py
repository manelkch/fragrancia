"""Simulateur d'événements Kafka (stock et livraisons) : remplace le vrai producteur tant qu'il n'existe pas.
Même format que contracts/events.md : le jour où un service publie ces événements, rien ne change côté lake.

Scénarios :
  normal    : mouvements de stock et livraisons plausibles
  saturate  : des réceptions massives dans un entrepôt pour le faire passer au-dessus de 90 % (démo de l'alerte)
  dirty     : normal + doublons, messages illisibles, valeurs interdites (démo qualité et dédoublonnage)
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone

from fragrancia_lake.events import DELIVERY_STATUSES, TOPIC_DELIVERY, TOPIC_STOCK

N_PRODUCTS, N_ORDERS = 2000, 3162      # bornes du seed (catalogue de 2000 produits, 3162 commandes)
WAREHOUSE_IDS = (1, 2, 3, 4)


def _ts(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _event_id(rng: random.Random) -> str:
    return f"evt-{rng.getrandbits(64):016x}"


def stock_event(rng: random.Random, now: datetime, warehouse_id: int | None = None,
                event_type: str | None = None, quantity_delta: int | None = None) -> dict:
    kind = event_type or rng.choices(("SHIPPED", "RECEIVED", "ADJUSTED"), weights=(60, 30, 10))[0]
    delta = quantity_delta if quantity_delta is not None else {
        "SHIPPED": -rng.randint(1, 3), "RECEIVED": rng.randint(5, 30), "ADJUSTED": rng.randint(-2, 2)}[kind]
    return {"event_id": _event_id(rng), "event_type": kind, "product_id": rng.randint(1, N_PRODUCTS),
            "warehouse_id": warehouse_id or rng.choice(WAREHOUSE_IDS), "quantity_delta": delta, "event_time": _ts(now)}


def delivery_event(rng: random.Random, now: datetime) -> dict:
    return {"event_id": _event_id(rng), "order_id": rng.randint(1, N_ORDERS), "warehouse_id": rng.choice(WAREHOUSE_IDS),
            "status": rng.choices(DELIVERY_STATUSES, weights=(25, 35, 10, 25, 5))[0], "event_time": _ts(now)}


def generate(scenario: str, count: int, rng: random.Random, now: datetime | None = None,
             warehouse_id: int = 2, units: int = 13000) -> list[tuple[str, str, str]]:
    """Renvoie des (topic, clé, valeur JSON). La clé = warehouse_id : tous les événements d'un entrepôt
    restent dans la même partition Kafka, donc dans l'ordre."""
    now = now or datetime.now(timezone.utc)
    out: list[tuple[str, str, str]] = []

    def add(topic: str, ev: dict) -> None:
        out.append((topic, str(ev["warehouse_id"]), json.dumps(ev)))

    if scenario == "saturate":
        step = 500
        for _ in range(max(1, units // step)):
            add(TOPIC_STOCK, stock_event(rng, now, warehouse_id, "RECEIVED", step))
        return out

    for _ in range(count):
        add(TOPIC_STOCK, stock_event(rng, now)) if rng.random() < 0.7 else add(TOPIC_DELIVERY, delivery_event(rng, now))
    if scenario == "dirty":
        for topic, key, value in out[: max(1, count // 10)]:
            out.append((topic, key, value))                                   # doublons exacts (rejeu Kafka)
        bad_type = stock_event(rng, now); bad_type["event_type"] = "TELEPORTED"
        no_id = stock_event(rng, now); no_id.pop("event_id")
        bad_date = stock_event(rng, now); bad_date["event_time"] = "hier soir"
        huge = stock_event(rng, now, quantity_delta=10_000_000)
        out += [(TOPIC_STOCK, "1", json.dumps(e)) for e in (bad_type, no_id, bad_date, huge)]
        out.append((TOPIC_STOCK, "1", "{ce n'est pas du json"))
        out.append((TOPIC_DELIVERY, "1", json.dumps({"event_id": _event_id(rng), "order_id": 1, "warehouse_id": 1,
                                                     "status": "LOST_IN_SPACE", "event_time": _ts(now)})))
    return out
