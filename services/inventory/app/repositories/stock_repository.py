import psycopg


def find_by_product_id(conn: psycopg.Connection, product_id: int) -> dict | None:
    return conn.execute(
        """
        SELECT product_id, warehouse_id, quantity
        FROM inventory.stock
        WHERE product_id = %s
        """,
        (product_id,),
    ).fetchone()


def insert(conn: psycopg.Connection, product_id: int, warehouse_id: int, quantity: int) -> dict:
    return conn.execute(
        """
        INSERT INTO inventory.stock (product_id, warehouse_id, quantity)
        VALUES (%s, %s, %s)
        RETURNING product_id, warehouse_id, quantity
        """,
        (product_id, warehouse_id, quantity),
    ).fetchone()


def update(conn: psycopg.Connection, product_id: int, warehouse_id: int, quantity: int) -> dict | None:
    return conn.execute(
        """
        UPDATE inventory.stock
        SET warehouse_id = %s, quantity = %s
        WHERE product_id = %s
        RETURNING product_id, warehouse_id, quantity
        """,
        (warehouse_id, quantity, product_id),
    ).fetchone()


def decrement_if_available(conn, product_id, quantity) -> dict | None:
    return conn.execute(
        """
        UPDATE inventory.stock
        SET quantity = quantity - %s
        WHERE product_id = %s AND quantity >= %s
        RETURNING product_id, warehouse_id, quantity
        """,
        (quantity, product_id, quantity),
    ).fetchone()


def increment(conn, product_id, quantity) -> dict | None:
    return conn.execute(
        """
        UPDATE inventory.stock
        SET quantity = quantity + %s
        WHERE product_id = %s
        RETURNING product_id, warehouse_id, quantity
        """,
        (quantity, product_id)
    ).fetchone()


def count_out_of_stock(conn: psycopg.Connection) -> dict:
    """Nombre total de produits en stock et nombre de produits à zéro (FILTER : deux comptes en une lecture)."""
    return conn.execute(
        """
        SELECT count(*) AS total_products,
               count(*) FILTER (WHERE quantity = 0) AS out_of_stock_count
        FROM inventory.stock
        """
    ).fetchone()


def find_low_stock(conn: psycopg.Connection, threshold: int, limit: int) -> list[dict]:
    return conn.execute(
        """
        SELECT product_id, warehouse_id, quantity
        FROM inventory.stock
        WHERE quantity <= %s
        ORDER BY quantity, product_id
        LIMIT %s
        """,
        (threshold, limit),
    ).fetchall()
