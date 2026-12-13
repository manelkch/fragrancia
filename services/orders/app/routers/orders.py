import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from fragrancia_common.security import is_customer_only, require_roles

from app.exceptions import (
    CustomerAccountNotLinked, CustomerNotFound, OrderNotFound, ProductUnavailable, ServiceUnavailable,
)
from app.schemas.order import Order, OrderRequest, OrderStatus, OrderSummary
from app.services import order_service as svc

router = APIRouter(prefix="/v1/orders", tags=["orders"])
security_log = logging.getLogger("fragrancia.security")

# Matrice des droits des consignes + rôle customer (exigence du 13/12) : un client lit SES commandes et commande
# pour lui-même. Le rôle ne suffit pas : il faut aussi vérifier à qui appartient chaque commande (faille « BOLA »).
CAN_READ = require_roles("admin", "analyst", "logistics", "service_account", "customer")
CAN_CREATE = require_roles("admin", "service_account", "customer")


def _unavailable(e: ServiceUnavailable) -> HTTPException:
    return HTTPException(status_code=503, detail=f"Le service {e.args[0]} ne répond pas, réessayez plus tard")


def _own_customer_id(request: Request) -> int:
    """Le client qui correspond au compte connecté (déduit du jeton, jamais choisi par le client)."""
    try:
        return svc.customer_id_for(request.headers["authorization"])
    except CustomerAccountNotLinked:
        raise HTTPException(status_code=403, detail="Ce compte client n'est rattaché à aucun client")
    except ServiceUnavailable as e:
        raise _unavailable(e)


@router.get("", response_model=list[OrderSummary])
def list_orders(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    order_status: OrderStatus | None = Query(None, alias="status"),
    product_id: int | None = Query(None, ge=1),
    user: dict = Depends(CAN_READ),
):
    customer_id = _own_customer_id(request) if is_customer_only(user) else None  # un client : ses commandes seulement
    return svc.list_orders(limit, order_status.value if order_status else None, product_id, customer_id)


@router.post("", response_model=Order, status_code=201)
def create_order(
    body: OrderRequest,
    request: Request,
    response: Response,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=100),
    user: dict = Depends(CAN_CREATE),
):
    if is_customer_only(user):
        customer_id = _own_customer_id(request)
        if body.customer_id is not None and body.customer_id != customer_id:
            raise HTTPException(status_code=403, detail="Un client ne peut commander que pour lui-même")
    elif body.customer_id is None:
        raise HTTPException(status_code=422, detail="customer_id est obligatoire pour ce rôle")
    else:
        customer_id = body.customer_id
    items = [item.model_dump() for item in body.items]
    try:
        order, created = svc.create_order(idempotency_key, customer_id, items)
    except CustomerNotFound:
        raise HTTPException(status_code=422, detail="Client inconnu")
    except ProductUnavailable as e:
        raise HTTPException(status_code=422, detail=f"Produit {e.args[0]} inconnu ou inactif dans le catalogue")
    except ServiceUnavailable as e:
        raise _unavailable(e)
    if order["customer_id"] != customer_id:
        # La clé d'idempotence d'un autre client ne doit jamais renvoyer SA commande (autre fuite possible).
        raise HTTPException(status_code=409, detail="Clé d'idempotence déjà utilisée, choisissez-en une autre")
    if not created:
        response.status_code = 200
    return order


@router.get("/{order_id}", response_model=Order)
def get_order(request: Request, order_id: int = Path(ge=1), user: dict = Depends(CAN_READ)):
    try:
        order = svc.get_order(order_id)
    except OrderNotFound:
        raise HTTPException(status_code=404, detail="Commande introuvable")
    if is_customer_only(user) and order["customer_id"] != _own_customer_id(request):
        # Choix de l'équipe : 403 explicite (consignes : « 403 si le droit ne suffit pas », refus écrit dans les logs).
        # Alternative connue (OWASP) : 404, qui ne révélerait pas qu'une commande porte ce numéro.
        security_log.warning("403 GET /v1/orders/%s refusé : sub=%s n'est pas le client de cette commande",
                             order_id, user["sub"])
        raise HTTPException(status_code=403, detail="Cette commande ne vous appartient pas")
    return order