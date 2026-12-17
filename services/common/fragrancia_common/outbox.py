"""Outbox transactionnel (volet 4) : un service enregistre un événement dans SA base, dans la même transaction
que la donnée métier. Le relais (realtime/outbox_relay) le publie ensuite dans Kafka.

    with conn.transaction():
        order_repo.update_status(conn, order_id, "PAID")
        add_event(conn, "orders", ORDER_TOPIC, str(order_id), "ORDER_PAID", {...})

Si la transaction échoue, l'événement disparaît avec elle ; si elle réussit, l'événement sera publié même si
Kafka est en panne à ce moment-là. Format des messages : contracts/events.md.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

ORDER_TOPIC = "fragrancia.order-events"
STOCK_TOPIC = "fragrancia.stock-events"
CART_TOPIC = "fragrancia.cart-events"     # navigation de la boutique (clé = session_id)
_SCHEMAS = {"orders", "inventory"}


def utc_now_iso() -> str:
    """Heure UTC ISO 8601 à la milliseconde : 2026-12-08T10:00:00.123Z (format du contrat)."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_event(event_type: str, fields: dict) -> dict:
    return {"event_id": str(uuid.uuid4()), "event_type": event_type, **fields, "event_time": utc_now_iso()}


def add_event(conn, schema: str, topic: str, key: str, event_type: str, fields: dict) -> dict:
    """Écrit l'événement dans <schema>.outbox avec la connexion (donc la transaction) de l'appelant."""
    if schema not in _SCHEMAS:  # nom de schéma jamais issu d'une saisie, mais on ne compose pas de SQL au hasard
        raise ValueError(f"schéma outbox inconnu : {schema}")
    from psycopg.types.json import Jsonb

    event = build_event(event_type, fields)
    conn.execute(
        f"INSERT INTO {schema}.outbox (event_id, topic, event_key, event_type, payload) VALUES (%s, %s, %s, %s, %s)",
        (event["event_id"], topic, key, event_type, Jsonb(event)),
    )
    return event
