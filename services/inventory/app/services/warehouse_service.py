from app.db import get_connection
from app.repositories import warehouse_repository as repo


def list_warehouses() -> list[dict]:
    with get_connection() as conn:
        return repo.list_with_fill_rate(conn)