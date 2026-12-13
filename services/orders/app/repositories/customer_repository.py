def exists(conn, customer_id: int) -> bool:
    row = conn.execute("SELECT 1 FROM orders.customers WHERE id = %s", (customer_id,)).fetchone()
    return row is not None