def list_with_fill_rate(conn) -> list[dict]:
    return conn.execute(
        """
        SELECT w.id, w.name, w.capacity_units,
               COALESCE(SUM(s.quantity), 0) AS stock_units,
               ROUND(100.0 * COALESCE(SUM(s.quantity), 0) / NULLIF(w.capacity_units, 0), 1) AS fill_rate_pct
        FROM inventory.warehouses w
        LEFT JOIN inventory.stock s ON s.warehouse_id = w.id
        GROUP BY w.id, w.name, w.capacity_units
        ORDER BY w.id
        """
    ).fetchall()


def exists(conn, warehouse_id: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM inventory.warehouses WHERE id = %s",
        (warehouse_id,),
    ).fetchone()
    return row is not None