from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fragrancia_common.security import require_roles

from app.exceptions import PaymentNotFound, PaymentNotRefundable
from app.schemas.payment import Payment, PaymentRequest
from app.services import payment_service as svc

# Paiement absent de la matrice : déduit des consignes (catalog_manager « ne peut pas lire les paiements »).
router = APIRouter(
    prefix="/v1/payments", tags=["payments"],
    dependencies=[Depends(require_roles("admin", "service_account"))],
)


@router.post("", response_model=Payment, status_code=status.HTTP_201_CREATED)
def create_payment(body: PaymentRequest, response: Response):
    payment, created = svc.create_payment(body.order_id, body.amount_cents)
    if not created:
        response.status_code = status.HTTP_200_OK
    return payment


@router.get("/{order_id}", response_model=Payment)
def get_payment(order_id: int = Path(ge=1)):
    try:
        return svc.get_payment(order_id)
    except PaymentNotFound:
        raise HTTPException(status_code=404, detail="Aucun paiement pour cette commande")


@router.post("/{order_id}/refund", response_model=Payment)
def refund_payment(order_id: int = Path(ge=1)):
    try:
        return svc.refund_payment(order_id)
    except PaymentNotFound:
        raise HTTPException(status_code=404, detail="Aucun paiement pour cette commande")
    except PaymentNotRefundable:
        raise HTTPException(status_code=409, detail="Le paiement existe mais n'est pas AUTHORIZED")
    