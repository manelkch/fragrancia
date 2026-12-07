import httpx

from app import config


def get_quantity(product_id: int, authorization: str | None) -> int | None:
    """Quantité en stock, ou None si Stock ne répond pas, refuse, ou n'a pas ce produit.

    Dégradation douce : une panne de Stock ne doit pas empêcher d'afficher le catalogue.
    On transmet le jeton de l'utilisateur : Stock applique ses propres droits.
    """
    headers = {"Authorization": authorization} if authorization else {}
    try:
        response = httpx.get(
            f"{config.INVENTORY_URL}/v1/inventory/{product_id}",
            headers=headers,
            timeout=config.HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    return response.json()["quantity"]
