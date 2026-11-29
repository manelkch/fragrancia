import psycopg


def lock_order(conn: psycopg.Connection, order_id: int) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (order_id,))


def find_by_order_id(conn: psycopg.Connection, order_id: int) -> list[dict]:
    return conn.execute(
        """
        SELECT product_id, quantity, status
        FROM inventory.reservations
        WHERE order_id = %s
        ORDER BY product_id
        """,
        (order_id,),
    ).fetchall()


def insert(conn: psycopg.Connection, order_id: int, product_id: int, quantity: int) -> None:
    conn.execute(
        """
        INSERT INTO inventory.reservations (order_id, product_id, quantity, status)
        VALUES (%s, %s, %s, 'RESERVED')
        """,
        (order_id, product_id, quantity),
    )


def mark_released(conn: psycopg.Connection, order_id: int) -> None:
    conn.execute(
        "UPDATE inventory.reservations SET status = 'RELEASED' WHERE order_id = %s",
        (order_id,),
    )