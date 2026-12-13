import psycopg

# Un utilisateur avec la liste de ses rôles (liste vide s'il n'en a aucun, grâce au LEFT JOIN + FILTER).
_SELECT_USER = """
    SELECT u.id, u.email, u.is_active,
           COALESCE(array_agg(r.name ORDER BY r.name) FILTER (WHERE r.name IS NOT NULL), '{}') AS roles
    FROM auth.users u
    LEFT JOIN auth.user_roles ur ON ur.user_id = u.id
    LEFT JOIN auth.roles r ON r.id = ur.role_id
"""


def find_by_email_with_hash(conn: psycopg.Connection, email: str) -> dict | None:
    """Seule fonction qui lit password_hash : utilisée uniquement par le login."""
    return conn.execute(
        """
        SELECT u.id, u.password_hash, u.is_active,
               COALESCE(array_agg(r.name ORDER BY r.name) FILTER (WHERE r.name IS NOT NULL), '{}') AS roles
        FROM auth.users u
        LEFT JOIN auth.user_roles ur ON ur.user_id = u.id
        LEFT JOIN auth.roles r ON r.id = ur.role_id
        WHERE u.email = %s
        GROUP BY u.id
        """,
        (email,),
    ).fetchone()


def find_by_id(conn: psycopg.Connection, user_id: int) -> dict | None:
    return conn.execute(_SELECT_USER + " WHERE u.id = %s GROUP BY u.id", (user_id,)).fetchone()


def email_exists(conn: psycopg.Connection, email: str) -> bool:
    return conn.execute("SELECT 1 FROM auth.users WHERE email = %s", (email,)).fetchone() is not None


def list_all(conn: psycopg.Connection) -> list[dict]:
    return conn.execute(_SELECT_USER + " GROUP BY u.id ORDER BY u.id").fetchall()


def insert(conn: psycopg.Connection, email: str, password_hash: str) -> int:
    return conn.execute(
        "INSERT INTO auth.users (email, password_hash, is_active, created_at) "
        "VALUES (%s, %s, TRUE, now()) RETURNING id",
        (email, password_hash),
    ).fetchone()["id"]


def add_role(conn: psycopg.Connection, user_id: int, role_id: int) -> None:
    conn.execute("INSERT INTO auth.user_roles (user_id, role_id) VALUES (%s, %s)", (user_id, role_id))
