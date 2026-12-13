COLUMNS = "id, customer_id, status, total_cents, created_at"


def insert(conn, customer_id: int, total_cents: int) -> dict:
    return conn.execute(
        f"INSERT INTO orders.orders (customer_id, status, total_cents, created_at) "
        f"VALUES (%s, 'PENDING', %s, now()) RETURNING {COLUMNS}",
        (customer_id, total_cents),
    ).fetchone()


def insert_item(conn, order_id: int, product_id: int, quantity: int, unit_price_cents: int) -> None:
    conn.execute(
        "INSERT INTO orders.order_items (order_id, product_id, quantity, unit_price_cents) "
        "VALUES (%s, %s, %s, %s)",
        (order_id, product_id, quantity, unit_price_cents),
    )


def find_by_id(conn, order_id: int) -> dict | None:
    return conn.execute(
        f"SELECT {COLUMNS} FROM orders.orders WHERE id = %s", (order_id,)
    ).fetchone()


def find_items(conn, order_id: int) -> list[dict]:
    return conn.execute(
        "SELECT product_id, quantity, unit_price_cents FROM orders.order_items "
        "WHERE order_id = %s ORDER BY product_id",
        (order_id,),
    ).fetchall()


def update_status(conn, order_id: int, status: str) -> None:
    conn.execute("UPDATE orders.orders SET status = %s WHERE id = %s", (status, order_id))


def list_recent(conn, limit: int, status: str | None, product_id: int | None,
                customer_id: int | None = None) -> list[dict]:
    return conn.execute(
        "SELECT o.id, o.customer_id, c.name AS customer_name, o.status, o.total_cents, o.created_at "
        "FROM orders.orders o JOIN orders.customers c ON c.id = o.customer_id "
        "WHERE (%s::text IS NULL OR o.status = %s) "
        "AND (%s::int IS NULL OR EXISTS ("
        "SELECT 1 FROM orders.order_items oi WHERE oi.order_id = o.id AND oi.product_id = %s)) "
        "AND (%s::int IS NULL OR o.customer_id = %s) "
        "ORDER BY o.created_at DESC, o.id DESC LIMIT %s",
        (status, status, product_id, product_id, customer_id, customer_id, limit),
    ).fetchall()