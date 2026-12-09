"""Contrat des événements lus par le temps réel (voir contracts/events.md) : topics, schémas, types autorisés."""
from __future__ import annotations

TOPIC_ORDERS = "fragrancia.order-events"     # clé = order_id      (publié par Commandes, via l'outbox)
TOPIC_STOCK = "fragrancia.stock-events"      # clé = warehouse_id  (publié par Stock via l'outbox, et le lake)
TOPIC_CARTS = "fragrancia.cart-events"       # clé = session_id    (navigation du site : simulée, voir ADR-009)
TOPICS = (TOPIC_ORDERS, TOPIC_STOCK, TOPIC_CARTS)

ORDER_TYPES = ("ORDER_CREATED", "ORDER_PAID", "ORDER_PAYMENT_FAILED", "ORDER_CANCELLED")
STOCK_TYPES = ("RECEIVED", "SHIPPED", "ADJUSTED", "RESERVED", "RELEASED")
CART_TYPES = ("PRODUCT_VIEWED", "CART_ITEM_ADDED", "CHECKOUT_COMPLETED")

# Schémas JSON attendus. Un champ du mauvais type devient nul : le contrôle de validité le refuse ensuite.
ORDER_DDL = ("event_id string, event_type string, order_id long, customer_id long, total_cents long, "
             "item_count int, event_time string")
STOCK_DDL = ("event_id string, event_type string, product_id int, warehouse_id int, quantity_delta int, "
             "quantity_after int, order_id long, event_time string")
CART_DDL = ("event_id string, event_type string, session_id string, customer_id long, product_id int, "
            "quantity int, unit_price_cents long, event_time string")

DDL = {TOPIC_ORDERS: ORDER_DDL, TOPIC_STOCK: STOCK_DDL, TOPIC_CARTS: CART_DDL}
TYPES = {TOPIC_ORDERS: ORDER_TYPES, TOPIC_STOCK: STOCK_TYPES, TOPIC_CARTS: CART_TYPES}
REQUIRED = {
    TOPIC_ORDERS: ("event_id", "event_type", "event_time", "order_id", "total_cents"),
    TOPIC_STOCK: ("event_id", "event_type", "event_time", "product_id", "warehouse_id", "quantity_delta"),
    TOPIC_CARTS: ("event_id", "event_type", "event_time", "session_id"),
}
