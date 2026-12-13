import psycopg


def list_all(conn: psycopg.Connection) -> list[dict]:
    return conn.execute("SELECT id, name, description FROM auth.roles ORDER BY id").fetchall()


def ids_by_name(conn: psycopg.Connection, names: list[str]) -> dict[str, int]:
    rows = conn.execute("SELECT id, name FROM auth.roles WHERE name = ANY(%s)", (names,)).fetchall()
    return {row["name"]: row["id"] for row in rows}
