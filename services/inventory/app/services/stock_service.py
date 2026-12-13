from app.db import get_connection
from app.exceptions import StockNotFound, WarehouseNotFound
from app.repositories import stock_repository as repo
from app.repositories import warehouse_repository as wh_repo
from app.services.reservation_service import publish_stock_event


def get_stock(product_id: int) -> dict:
    with get_connection() as conn:
        stock = repo.find_by_product_id(conn, product_id)
    if stock is None:
        raise StockNotFound(product_id)
    return stock


def update_stock(product_id: int, warehouse_id: int, quantity: int) -> tuple[dict, bool]:
    with get_connection() as conn:
        with conn.transaction():
            warehouse = wh_repo.exists(conn, warehouse_id)
            if warehouse is False:
                raise WarehouseNotFound(warehouse_id)
            stock = repo.find_by_product_id(conn, product_id)
            if stock is not None:
                updated = repo.update(conn, product_id, warehouse_id, quantity)
                if stock["warehouse_id"] != warehouse_id:
                    # Produit déplacé : il sort de l'ancien entrepôt, il entre dans le nouveau.
                    publish_stock_event(conn, "ADJUSTED", {**stock, "quantity": 0}, -stock["quantity"])
                    publish_stock_event(conn, "ADJUSTED", updated, quantity)
                else:
                    publish_stock_event(conn, "ADJUSTED", updated, quantity - stock["quantity"])
                return (updated, False)
            created = repo.insert(conn, product_id, warehouse_id, quantity)
            publish_stock_event(conn, "ADJUSTED", created, quantity)
            return (created, True)


def get_alerts(threshold: int, limit: int) -> dict:
    with get_connection() as conn:
        counts = repo.count_out_of_stock(conn)
        low_stock = repo.find_low_stock(conn, threshold, limit)
    total = counts["total_products"]
    rate = round(100.0 * counts["out_of_stock_count"] / total, 1) if total else 0.0
    return {**counts, "out_of_stock_rate_pct": rate, "low_stock": low_stock}
