import httpx

from app import config
from app.clients.service_token import auth_header
from app.exceptions import InvalidProduct, ServiceUnavailable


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


def create_stock(product_id: int, warehouse_id: int, quantity: int) -> None:
    """Crée (ou remplace) la ligne de stock du produit chez Stock, avec le compte technique du Catalogue.

    422 = entrepôt inconnu (erreur de saisie) ; toute autre erreur = Stock indisponible.
    """
    try:
        response = httpx.put(
            f"{config.INVENTORY_URL}/v1/inventory/{product_id}",
            json={"warehouse_id": warehouse_id, "quantity": quantity},
            headers=auth_header(),
            timeout=config.HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as e:
        raise ServiceUnavailable("Stock") from e
    if response.status_code == 422:
        raise InvalidProduct(f"Entrepôt {warehouse_id} inconnu ou quantité invalide")
    if response.status_code not in (200, 201):
        raise ServiceUnavailable("Stock")
