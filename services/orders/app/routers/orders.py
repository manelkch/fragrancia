from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Response
from fragrancia_common.security import require_roles

from app.exceptions import CustomerNotFound, OrderNotFound, ProductUnavailable, ServiceUnavailable
from app.schemas.order import Order, OrderRequest, OrderStatus, OrderSummary
from app.services import order_service as svc

router = APIRouter(prefix="/v1/orders", tags=["orders"])

# Matrice des droits des consignes.
CAN_READ = Depends(require_roles("admin", "analyst", "logistics", "service_account"))
CAN_CREATE = Depends(require_roles("admin", "service_account"))


@router.get("", response_model=list[OrderSummary], dependencies=[CAN_READ])
def list_orders(
    limit: int = Query(20, ge=1, le=100),
    order_status: OrderStatus | None = Query(None, alias="status"),
    product_id: int | None = Query(None, ge=1),
):
    return svc.list_orders(limit, order_status.value if order_status else None, product_id)


@router.post("", response_model=Order, status_code=201, dependencies=[CAN_CREATE])
def create_order(
    body: OrderRequest,
    response: Response,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=100),
):
    items = [item.model_dump() for item in body.items]
    try:
        order, created = svc.create_order(idempotency_key, body.customer_id, items)
    except CustomerNotFound:
        raise HTTPException(status_code=422, detail="Client inconnu")
    except ProductUnavailable as e:
        raise HTTPException(status_code=422, detail=f"Produit {e.args[0]} inconnu ou inactif dans le catalogue")
    except ServiceUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Le service {e.args[0]} ne répond pas, réessayez plus tard")
    if not created:
        response.status_code = 200
    return order


@router.get("/{order_id}", response_model=Order, dependencies=[CAN_READ])
def get_order(order_id: int = Path(ge=1)):
    try:
        return svc.get_order(order_id)
    except OrderNotFound:
        raise HTTPException(status_code=404, detail="Commande introuvable")