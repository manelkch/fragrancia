def exists(conn, customer_id: int) -> bool:
    row = conn.execute("SELECT 1 FROM orders.customers WHERE id = %s", (customer_id,)).fetchone()
    return row is not None


def find_id_by_email(conn, email: str) -> int | None:
    row = conn.execute("SELECT id FROM orders.customers WHERE email = %s", (email.strip().lower(),)).fetchone()
    return None if row is None else row["id"]
