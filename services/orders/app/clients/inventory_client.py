from app import config
from app.clients.resilience import STOCK
from app.clients.service_token import auth_header
from app.exceptions import ServiceUnavailable


def reserve(order_id: int, items: list[dict]) -> bool:
    """True si tout est réservé, False si le stock est insuffisant (rien n'est réservé)."""
    response = STOCK.request(
        "POST",
        f"{config.INVENTORY_URL}/v1/reservations",
        json={"order_id": order_id, "items": items},
        headers=auth_header(),
    )
    if response.status_code in (200, 201):
        return True
    if response.status_code == 409:
        return False
    raise ServiceUnavailable("Stock")


def release(order_id: int) -> None:
    """Compensation : rend le stock. 404 = rien n'était réservé, ce n'est pas une erreur."""
    response = STOCK.request(
        "POST",
        f"{config.INVENTORY_URL}/v1/reservations/{order_id}/release",
        headers=auth_header(),
    )
    if response.status_code not in (200, 404):
        raise ServiceUnavailable("Stock")
