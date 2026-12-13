from app import config
from app.clients.resilience import CATALOG
from app.clients.service_token import auth_header
from app.exceptions import ProductUnavailable, ServiceUnavailable

QUERY = """
query Product($productId: Int!) {
  product(productId: $productId) { productId priceCents status }
}
"""


def get_price_cents(product_id: int) -> int:
    """Prix actuel d'un produit actif. ProductUnavailable s'il est inconnu ou inactif."""
    response = CATALOG.request(
        "POST",
        f"{config.CATALOG_URL}/v1/graphql",
        json={"query": QUERY, "variables": {"productId": product_id}},
        headers=auth_header(),
    )
    if response.status_code != 200:
        raise ServiceUnavailable("Catalogue")
    product = (response.json().get("data") or {}).get("product")
    if product is None or product["status"] != "active":
        raise ProductUnavailable(product_id)
    return product["priceCents"]
