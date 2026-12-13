from fragrancia_common.outbox import ORDER_TOPIC, add_event
from prometheus_client import Counter

from app.clients import auth_client, catalog_client, inventory_client, payment_client
from app.db import get_connection
from app.exceptions import CustomerAccountNotLinked, CustomerNotFound, OrderNotFound
from app.repositories import customer_repository as customer_repo
from app.repositories import idempotency_repository as idem_repo
from app.repositories import order_repository as order_repo


def _load(conn, order_id: int) -> dict:
    order = order_repo.find_by_id(conn, order_id)
    return {**order, "items": order_repo.find_items(conn, order_id)}


def get_order(order_id: int) -> dict:
    with get_connection() as conn:
        if order_repo.find_by_id(conn, order_id) is None:
            raise OrderNotFound(order_id)
        return _load(conn, order_id)


def list_orders(limit: int, status: str | None, product_id: int | None, customer_id: int | None = None) -> list[dict]:
    with get_connection() as conn:
        return order_repo.list_recent(conn, limit, status, product_id, customer_id)


def customer_id_for(authorization: str) -> int:
    """Le client (orders.customers) qui correspond au compte connecté : email du compte (Auth) -> client."""
    email = auth_client.account_email(authorization)
    with get_connection() as conn:
        customer_id = customer_repo.find_id_by_email(conn, email)
    if customer_id is None:
        raise CustomerAccountNotLinked(email)
    return customer_id


# Métrique métier : commandes terminées, par statut final (PAID, PAYMENT_FAILED, CANCELLED).
ORDERS_FINISHED = Counter("orders_finished_total", "Commandes terminées par statut final", ["status"])

# Volet 4 : événement publié pour chaque étape de la commande (outbox, même transaction que la commande).
STATUS_EVENTS = {"PAID": "ORDER_PAID", "PAYMENT_FAILED": "ORDER_PAYMENT_FAILED", "CANCELLED": "ORDER_CANCELLED"}


def _publish(conn, event_type: str, order: dict, item_count: int) -> None:
    add_event(conn, "orders", ORDER_TOPIC, str(order["id"]), event_type, {
        "order_id": order["id"], "customer_id": order["customer_id"],
        "total_cents": order["total_cents"], "item_count": item_count,
    })


def _set_status(order_id: int, status: str) -> dict:
    ORDERS_FINISHED.labels(status).inc()
    with get_connection() as conn:
        with conn.transaction():
            order_repo.update_status(conn, order_id, status)
            order = _load(conn, order_id)
            _publish(conn, STATUS_EVENTS[status], order, sum(i["quantity"] for i in order["items"]))
            return order


def _find_existing(key: str) -> dict | None:
    with get_connection() as conn:
        order_id = idem_repo.find_order_id(conn, key)
        return None if order_id is None else _load(conn, order_id)


def _create_pending(key: str, customer_id: int, lines: list[tuple[int, int, int]]) -> tuple[dict, bool]:
    """Transaction A : commande PENDING + lignes + clé, tout ou rien."""
    with get_connection() as conn:
        with conn.transaction():
            idem_repo.lock(conn, key)
            existing_id = idem_repo.find_order_id(conn, key)
            if existing_id is not None:
                return _load(conn, existing_id), False
            if not customer_repo.exists(conn, customer_id):
                raise CustomerNotFound(customer_id)
            total = sum(quantity * price for _, quantity, price in lines)
            order = order_repo.insert(conn, customer_id, total)
            for product_id, quantity, price in lines:
                order_repo.insert_item(conn, order["id"], product_id, quantity, price)
            idem_repo.insert(conn, key, order["id"])
            _publish(conn, "ORDER_CREATED", order, sum(quantity for _, quantity, _ in lines))
            return _load(conn, order["id"]), True


def create_order(key: str, customer_id: int, items: list[dict]) -> tuple[dict, bool]:
    existing = _find_existing(key)
    if existing is not None:
        return existing, False

    wanted: dict[int, int] = {}
    for item in items:
        wanted[item["product_id"]] = wanted.get(item["product_id"], 0) + item["quantity"]
    lines = [
        (product_id, quantity, catalog_client.get_price_cents(product_id))
        for product_id, quantity in sorted(wanted.items())
    ]

    order, created = _create_pending(key, customer_id, lines)
    if not created:
        return order, False
    order_id = order["id"]

    reserved = inventory_client.reserve(
        order_id, [{"product_id": p, "quantity": q} for p, q, _ in lines]
    )
    if not reserved:
        return _set_status(order_id, "CANCELLED"), True

    payment_status = payment_client.pay(order_id, order["total_cents"])
    if payment_status == "AUTHORIZED":
        return _set_status(order_id, "PAID"), True

    inventory_client.release(order_id)
    return _set_status(order_id, "PAYMENT_FAILED"), True
    