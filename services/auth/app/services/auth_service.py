import bcrypt
from fragrancia_common.security import create_token

from app.db import get_connection
from app.exceptions import EmailAlreadyUsed, InvalidCredentials, UnknownRole, UserNotFound
from app.repositories import role_repository as role_repo
from app.repositories import user_repository as user_repo

# Haché « bidon » : si l'email est inconnu, on fait quand même une vérification bcrypt,
# pour que la réponse prenne le même temps et ne révèle pas si le compte existe.
_DUMMY_HASH = bcrypt.hashpw(b"compte-inexistant", bcrypt.gensalt())


def _normalize(email: str) -> str:
    return email.strip().lower()


def login(email: str, password: str) -> str:
    """Renvoie un JWT de 15 minutes, ou lève InvalidCredentials (toujours la même erreur)."""
    with get_connection() as conn:
        user = user_repo.find_by_email_with_hash(conn, _normalize(email))
    if user is None:
        bcrypt.checkpw(password.encode(), _DUMMY_HASH)
        raise InvalidCredentials
    password_ok = bcrypt.checkpw(password.encode(), user["password_hash"].encode())
    if not password_ok or user["is_active"] is not True:
        raise InvalidCredentials
    return create_token(user["id"], user["roles"])


def get_user(user_id: int) -> dict:
    with get_connection() as conn:
        user = user_repo.find_by_id(conn, user_id)
    if user is None:
        raise UserNotFound(user_id)
    return user


def list_users() -> list[dict]:
    with get_connection() as conn:
        return user_repo.list_all(conn)


def list_roles() -> list[dict]:
    with get_connection() as conn:
        return role_repo.list_all(conn)


def create_user(email: str, password: str, roles: list[str]) -> dict:
    email = _normalize(email)
    wanted = sorted(set(roles))
    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    with get_connection() as conn:
        with conn.transaction():
            if user_repo.email_exists(conn, email):
                raise EmailAlreadyUsed(email)
            role_ids = role_repo.ids_by_name(conn, wanted)
            unknown = [name for name in wanted if name not in role_ids]
            if unknown:
                raise UnknownRole(unknown)
            user_id = user_repo.insert(conn, email, password_hash)
            for name in wanted:
                user_repo.add_role(conn, user_id, role_ids[name])
            return user_repo.find_by_id(conn, user_id)
