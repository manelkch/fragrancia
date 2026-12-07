"""Jeton du compte technique de Commandes (rôle service_account), envoyé à Stock, Paiement et Catalogue.

Consignes : « les services qui s'appellent entre eux utilisent un compte technique avec sa propre clé
d'API, et un rôle limité ». Le mot de passe du compte joue le rôle de clé d'API ; il est lu dans le .env.
Le jeton est gardé en mémoire et redemandé une minute avant son expiration (pas un login par appel).
"""
import time

import httpx

from app import config
from app.exceptions import ServiceUnavailable

_cache = {"token": None, "expires_at": 0.0}


def auth_header() -> dict:
    if _cache["token"] is None or time.time() > _cache["expires_at"] - 60:
        try:
            response = httpx.post(
                f"{config.AUTH_URL}/v1/auth/login",
                json={"email": config.SERVICE_ACCOUNT_EMAIL, "password": config.SERVICE_ACCOUNT_PASSWORD},
                timeout=config.HTTP_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as e:
            raise ServiceUnavailable("Auth") from e
        if response.status_code != 200:
            raise ServiceUnavailable("Auth")
        body = response.json()
        _cache["token"] = body["access_token"]
        _cache["expires_at"] = time.time() + body["expires_in"]
    return {"Authorization": f"Bearer {_cache['token']}"}
