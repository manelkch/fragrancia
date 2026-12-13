"""Qui est le client connecté ? Commandes demande l'email du compte à Auth (GET /v1/auth/me) avec le jeton du client.

Le jeton ne contient volontairement pas d'email (pas de donnée personnelle dans un JWT) ; l'email relie le compte
(schéma auth, service Auth) au client (schéma orders, ce service), sans clé étrangère entre les deux services.
"""
from app import config
from app.clients.resilience import AUTH
from app.exceptions import ServiceUnavailable


def account_email(authorization: str) -> str:
    response = AUTH.request("GET", f"{config.AUTH_URL}/v1/auth/me", headers={"Authorization": authorization})
    if response.status_code != 200:
        raise ServiceUnavailable("Auth")
    return response.json()["email"]
