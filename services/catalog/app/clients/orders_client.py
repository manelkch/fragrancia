import httpx

from app import config
from app.clients.service_token import auth_header
from app.exceptions import ServiceUnavailable
import app.repositories as repo


def was_ordered(product_id: int) -> bool:
    """True si le produit apparaît dans au moins une commande."""
    try:
        response = httpx.get(
            f"{config.ORDERS_URL}/v1/orders",
            params={"product_id": product_id, "limit": 1},
            headers=auth_header(),
            timeout=config.HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as e:
        raise ServiceUnavailable("Commandes") from e
    if response.status_code == 200:
        return len(response.json()) != 0
    raise ServiceUnavailable("Commandes")