"""Navigation de la boutique (volet 4) : produit consulté, ajout au panier, commande terminée.

La boutique appelle cette API à chaque clic. L'événement est écrit dans orders.outbox, puis le relais le publie dans
le topic fragrancia.cart-events, au format du contrat (contracts/events.md) : c'est le même format que le simulateur,
donc Spark n'a rien à changer pour en déduire les paniers abandonnés.

Ouverte sans compte, comme la consultation du catalogue : un visiteur navigue avant de se connecter. Deux protections :
le prix vient du Catalogue et jamais du navigateur (personne ne peut gonfler un panier pour déclencher une fausse
alerte), et la gateway limite le nombre d'appels par adresse IP.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException
from fragrancia_common.outbox import CART_TOPIC, add_event
from pydantic import BaseModel, Field

from app.clients import catalog_client
from app.db import get_connection
from app.exceptions import ProductUnavailable, ServiceUnavailable

router = APIRouter(prefix="/v1/navigation", tags=["navigation"])

WITH_PRODUCT = {"PRODUCT_VIEWED", "CART_ITEM_ADDED"}


class NavigationEvent(BaseModel):
    event_type: Literal["PRODUCT_VIEWED", "CART_ITEM_ADDED", "CHECKOUT_COMPLETED"]
    session_id: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$", description="Une visite de la boutique")
    product_id: int | None = Field(None, ge=1)
    quantity: int | None = Field(None, ge=1, le=99)


class Recorded(BaseModel):
    event_id: str


@router.post("/events", response_model=Recorded, status_code=202)
def record_event(event: NavigationEvent):
    fields = {"session_id": event.session_id, "customer_id": None,
              "product_id": None, "quantity": None, "unit_price_cents": None}
    if event.event_type in WITH_PRODUCT:
        if event.product_id is None:
            raise HTTPException(status_code=422, detail="product_id est obligatoire pour cet événement")
        try:
            price_cents = catalog_client.get_price_cents(event.product_id)
        except ProductUnavailable:
            raise HTTPException(status_code=422, detail=f"Produit {event.product_id} inconnu ou inactif dans le catalogue")
        except ServiceUnavailable:
            raise HTTPException(status_code=503, detail="Le service Catalogue ne répond pas, réessayez plus tard")
        fields.update(product_id=event.product_id, quantity=event.quantity or 1, unit_price_cents=price_cents)

    with get_connection() as conn:  # validé en sortie du bloc : l'événement est alors sûr d'être publié
        saved = add_event(conn, "orders", CART_TOPIC, event.session_id, event.event_type, fields)
    return {"event_id": saved["event_id"]}
