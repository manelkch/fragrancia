from fragrancia_common.outbox import STOCK_TOPIC, add_event

from app.db import get_connection
from app.exceptions import InsufficientStock, ReservationNotFound
from app.repositories import reservation_repository as res_repo
from app.repositories import stock_repository as stock_repo


def _to_reservation(order_id: int, rows: list[dict]) -> dict:
    return {
        "order_id": order_id,
        "status": rows[0]["status"],
        "items": [{"product_id": r["product_id"], "quantity": r["quantity"]} for r in rows],
    }


def publish_stock_event(conn, event_type: str, stock: dict, delta: int, order_id: int | None = None) -> None:
    """Volet 4 : mouvement de stock publié dans Kafka (outbox). Clé = entrepôt (même partition, donc dans l'ordre)."""
    fields = {"product_id": stock["product_id"], "warehouse_id": stock["warehouse_id"],
              "quantity_delta": delta, "quantity_after": stock["quantity"]}
    if order_id is not None:
        fields["order_id"] = order_id
    add_event(conn, "inventory", STOCK_TOPIC, str(stock["warehouse_id"]), event_type, fields)


def reserve(order_id: int, items: list[dict]) -> tuple[dict, bool]:
    wanted: dict[int, int] = {}
    for item in items:
        wanted[item["product_id"]] = wanted.get(item["product_id"], 0) + item["quantity"]

    with get_connection() as conn:
        with conn.transaction():
            res_repo.lock_order(conn, order_id)
            existing = res_repo.find_by_order_id(conn, order_id)
            if existing:
                return _to_reservation(order_id, existing), False

            for product_id in sorted(wanted):
                quantity = wanted[product_id]
                stock = stock_repo.decrement_if_available(conn, product_id, quantity)
                if stock is None:
                    raise InsufficientStock(product_id)
                res_repo.insert(conn, order_id, product_id, quantity)
                publish_stock_event(conn, "RESERVED", stock, -quantity, order_id)

            return _to_reservation(order_id, res_repo.find_by_order_id(conn, order_id)), True


def release(order_id: int) -> dict:
    with get_connection() as conn:
        with conn.transaction():
            res_repo.lock_order(conn, order_id)
            rows = res_repo.find_by_order_id(conn, order_id)
            if not rows:
                raise ReservationNotFound(order_id)

            if rows[0]["status"] == "RELEASED":
                return _to_reservation(order_id, rows)

            for row in rows:
                stock = stock_repo.increment(conn, row["product_id"], row["quantity"])
                if stock is not None:
                    publish_stock_event(conn, "RELEASED", stock, row["quantity"], order_id)

            res_repo.mark_released(conn, order_id)

            return _to_reservation(order_id, res_repo.find_by_order_id(conn, order_id))