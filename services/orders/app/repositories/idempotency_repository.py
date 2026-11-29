import psycopg


def lock(conn: psycopg.Connection, key: str) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (key,))


def find_order_id(conn: psycopg.Connection, key: str) -> list[dict]:
    row = conn.execute(
        """
        SELECT key, order_id, created_at
        FROM orders.idempotency_keys
        WHERE key = %s
        """,
        (key,),
    ).fetchone()

    if row is None:
        return None

    return row["order_id"]


def insert(conn: psycopg.Connection, key: str, order_id: int) -> None:
    conn.execute(
        """
        INSERT INTO orders.idempotency_keys (key, order_id)
        VALUES (%s, %s)
        """,
        (key, order_id),
    )