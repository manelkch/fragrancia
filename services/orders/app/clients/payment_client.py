import httpx

from app import config
from app.clients.service_token import auth_header
from app.exceptions import ServiceUnavailable


def pay(order_id: int, amount_cents: int) -> str:
    """Statut du paiement : AUTHORIZED ou REFUSED."""
    try:
        response = httpx.post(
            f"{config.PAYMENTS_URL}/v1/payments",
            json={"order_id": order_id, "amount_cents": amount_cents},
            headers=auth_header(),
            timeout=config.HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as e:
        raise ServiceUnavailable("Paiement") from e
    if response.status_code in (200, 201):
        return response.json()["status"]
    raise ServiceUnavailable("Paiement")