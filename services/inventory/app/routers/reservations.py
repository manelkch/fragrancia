from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fragrancia_common.security import require_roles

from app.exceptions import InsufficientStock, ReservationNotFound
from app.schemas.inventory import Reservation, ReservationRequest
from app.services import reservation_service as svc

# Consignes : « seulement les appels dont le service a besoin (ex. Commandes réserve du stock) ».
router = APIRouter(
    prefix="/v1/reservations", tags=["reservations"],
    dependencies=[Depends(require_roles("admin", "service_account"))],
)


@router.post("", response_model=Reservation, status_code=status.HTTP_201_CREATED)
def create_reservation(body: ReservationRequest, response: Response):
    items = [item.model_dump() for item in body.items]
    try:
        reservation, created = svc.reserve(body.order_id, items)
    except InsufficientStock as e:
        raise HTTPException(
            status_code=409,
            detail=f"Stock insuffisant pour le produit {e.args[0]}, rien n'est réservé",
        )
    if not created:
        response.status_code = status.HTTP_200_OK
    return reservation


@router.post("/{order_id}/release", response_model=Reservation)
def release_reservation(order_id: int = Path(ge=1)):
    try:
        return svc.release(order_id)
    except ReservationNotFound:
        raise HTTPException(status_code=404, detail="Aucune réservation pour cette commande")