"""Contrat des événements Kafka du lake (voir contracts/events.md) : topics, schémas, règles de validité."""
from __future__ import annotations

from dataclasses import dataclass

from fragrancia_lake.quality import Rule, between, not_null, one_of

TOPIC_STOCK = "fragrancia.stock-events"
TOPIC_DELIVERY = "fragrancia.delivery-events"

# RESERVED / RELEASED : publiés par le service Stock (outbox, volet 4) quand une commande réserve ou rend du stock.
STOCK_EVENT_TYPES = ("RECEIVED", "SHIPPED", "ADJUSTED", "RESERVED", "RELEASED")
DELIVERY_STATUSES = ("SHIPPED", "IN_TRANSIT", "DELAYED", "DELIVERED", "RETURNED")


@dataclass(frozen=True)
class EventSpec:
    name: str                 # nom de la table staging
    topic: str
    ddl: str                  # schéma JSON attendu (ce qui ne colle pas devient nul, donc rejeté)
    columns: list[str]        # colonnes gardées en staging
    rules: list[Rule]


EVENT_SPECS = {
    "stock_events": EventSpec(
        name="stock_events", topic=TOPIC_STOCK,
        ddl="event_id string, event_type string, product_id int, warehouse_id int, quantity_delta int, event_time string",
        columns=["event_id", "event_type", "product_id", "warehouse_id", "quantity_delta", "event_time"],
        rules=[not_null("event_id"), not_null("product_id"), not_null("warehouse_id"), not_null("event_time"),
               one_of("event_type", STOCK_EVENT_TYPES), between("quantity_delta", -100_000, 100_000)],
    ),
    "delivery_events": EventSpec(
        name="delivery_events", topic=TOPIC_DELIVERY,
        ddl="event_id string, order_id int, warehouse_id int, status string, event_time string",
        columns=["event_id", "order_id", "warehouse_id", "status", "event_time"],
        rules=[not_null("event_id"), not_null("order_id"), not_null("warehouse_id"), not_null("event_time"),
               one_of("status", DELIVERY_STATUSES)],
    ),
}
