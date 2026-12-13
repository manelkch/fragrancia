"""Lit les fiches du catalogue par l'API GraphQL du service Catalogue (jamais MongoDB directement).

On transmet le jeton de l'utilisateur qui lance l'indexation : le service Assistant n'a aucun compte technique.
"""
import httpx

from app import config
from app.exceptions import ServiceUnavailable

PRODUCTS = """
query Page($offset: Int!) {
  products(status: active, limit: 100, offset: $offset) {
    productId name category priceCents brand sizeMl accords tags description
    notes { top heart base }
  }
}
"""


def fetch_active_products(authorization: str) -> list[dict]:
    products, offset = [], 0
    while True:
        try:
            response = httpx.post(
                f"{config.CATALOG_URL}/v1/graphql",
                json={"query": PRODUCTS, "variables": {"offset": offset}},
                headers={"Authorization": authorization},
                timeout=config.HTTP_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as e:
            raise ServiceUnavailable("Catalogue") from e
        body = response.json() if response.status_code == 200 else {}
        if response.status_code != 200 or body.get("errors"):
            raise ServiceUnavailable("Catalogue")
        page = body["data"]["products"]
        products.extend(page)
        if len(page) < 100:
            return products
        offset += 100


def fetch_stocks(product_ids: list[int], authorization: str) -> dict[int, int | None]:
    """Stock de plusieurs produits en UNE requête GraphQL (alias p12: product(productId: 12) { stock }).

    Le Catalogue demande lui-même le stock au service Stock, avec le même jeton : l'Assistant ne lit jamais la base
    du stock. None = stock inconnu (Stock en panne ou produit sans ligne de stock).
    """
    if not product_ids:
        return {}
    fields = " ".join(f"p{int(i)}: product(productId: {int(i)}) {{ stock }}" for i in product_ids)
    try:
        response = httpx.post(
            f"{config.CATALOG_URL}/v1/graphql",
            json={"query": f"query {{ {fields} }}"},
            headers={"Authorization": authorization},
            timeout=config.HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as e:
        raise ServiceUnavailable("Catalogue") from e
    if response.status_code != 200 or response.json().get("errors"):
        raise ServiceUnavailable("Catalogue")
    data = response.json()["data"]
    return {i: (data.get(f"p{i}") or {}).get("stock") for i in product_ids}
