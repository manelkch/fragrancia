import psycopg


def find_by_order_id(conn: psycopg.Connection, order_id: int) -> dict | None:
    return conn.execute(
        """
        SELECT id, order_id, amount_cents, status, created_at
        FROM payments.payments
        WHERE order_id = %s
        """,
        (order_id,),
    ).fetchone()


def insert(conn: psycopg.Connection, order_id: int, amount_cents: int, status: str) -> dict:
    return conn.execute(
        """
        INSERT INTO payments.payments (order_id, amount_cents, status, created_at)
        VALUES (%s, %s, %s, now())
        RETURNING id, order_id, amount_cents, status, created_at
        """,
        (order_id, amount_cents, status),
    ).fetchone()


def update_status(conn: psycopg.Connection, order_id: int, status: str) -> dict | None:
    return conn.execute(
        """
        UPDATE payments.payments 
        SET status = %s 
        WHERE order_id = %s
        RETURNING id, order_id, amount_cents, status, created_at
        """,
        (status, order_id),
    ).fetchone()


def lock_order(conn: psycopg.Connection, order_id: int) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (order_id,))