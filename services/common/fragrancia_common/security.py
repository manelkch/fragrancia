"""Sécurité partagée par tous les services : créer et vérifier un JWT, exiger un rôle.

Utilisation dans une route :
    @router.get("", dependencies=[Depends(require_roles("admin", "analyst"))])
"""
import logging
import os
import time

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ALGORITHM = "HS256"
TOKEN_TTL_SECONDS = 15 * 60

logger = logging.getLogger("fragrancia.security")
_bearer = HTTPBearer(auto_error=False)


def _secret() -> str:
    # Lu à chaque appel : le service a chargé son .env (config.py) avant le premier appel.
    return os.environ["JWT_SECRET"]


def create_token(user_id: int, roles: list[str]) -> str:
    now = int(time.time())
    payload = {"sub": str(user_id), "roles": roles, "iat": now, "exp": now + TOKEN_TTL_SECONDS}
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """Vérifie la signature et l'expiration. Lève jwt.InvalidTokenError sinon."""
    return jwt.decode(
        token, _secret(), algorithms=[ALGORITHM], options={"require": ["sub", "roles", "exp"]}
    )


def _refuse(request: Request, code: int, reason: str, detail: str):
    # Consignes : les refus 401 / 403 sont écrits dans les logs. Jamais le jeton lui-même.
    logger.warning("%s %s %s refusé : %s", code, request.method, request.url.path, reason)
    headers = {"WWW-Authenticate": "Bearer"} if code == 401 else None
    raise HTTPException(status_code=code, detail=detail, headers=headers)


def current_user(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> dict:
    """401 si le jeton est absent, mal signé ou expiré. Renvoie le contenu du jeton."""
    if credentials is None:
        _refuse(request, 401, "jeton absent", "Jeton absent")
    try:
        return decode_token(credentials.credentials)
    except jwt.ExpiredSignatureError:
        _refuse(request, 401, "jeton expiré", "Jeton expiré")
    except jwt.InvalidTokenError:
        _refuse(request, 401, "jeton invalide", "Jeton invalide")


def optional_user(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> dict | None:
    """Pour les lectures publiques (catalogue consulté par un client non connecté) :
    pas de jeton -> None (anonyme) ; un jeton est fourni -> il est vérifié comme partout (401 s'il est faux)."""
    if credentials is None:
        return None
    return current_user(request, credentials)


INTERNAL_ROLES = {"admin", "catalog_manager", "analyst", "logistics", "service_account"}


def is_customer_only(user: dict) -> bool:
    """Vrai pour un client du site : rôle customer et aucun rôle interne. Ses droits portent sur SES données."""
    roles = set(user.get("roles") or [])
    return "customer" in roles and not roles & INTERNAL_ROLES


def require_roles(*allowed: str):
    """403 si l'utilisateur n'a aucun des rôles autorisés (après le contrôle 401)."""

    def checker(request: Request, user: dict = Depends(current_user)) -> dict:
        if not set(user["roles"]) & set(allowed):
            _refuse(
                request, 403,
                f"sub={user['sub']} roles={user['roles']} attendus={list(allowed)}",
                "Le rôle ne permet pas cette action",
            )
        return user

    return checker
