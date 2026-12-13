"""Types GraphQL (Strawberry). Ils doivent correspondre à contracts/catalog.graphql (vérifié par un test).

Strawberry convertit les noms Python en camelCase : product_id -> productId, price_cents -> priceCents.
"""
from enum import Enum
from typing import Optional

import strawberry
from strawberry.scalars import JSON

from app.clients import inventory_client


@strawberry.enum
class ProductStatus(Enum):
    active = "active"
    inactive = "inactive"


@strawberry.type
class Notes:
    top: list[str]
    heart: list[str]
    base: list[str]


@strawberry.type
class Product:
    product_id: int
    name: str
    category: str
    price_cents: int
    status: ProductStatus
    tags: list[str]
    description: Optional[str]
    brand: Optional[str]
    size_ml: Optional[int]
    accords: list[str]
    notes: Optional[Notes]
    attributes: JSON

    @strawberry.field(
        description="Quantité en stock, lue auprès du service Stock. null si Stock ne répond pas ou n'a pas ce produit."
    )
    def stock(self, info: strawberry.Info) -> Optional[int]:
        # Appelé seulement si le client demande le champ stock (GraphQL : on ne calcule que ce qui est demandé).
        return inventory_client.get_quantity(self.product_id, info.context["authorization"])


@strawberry.input
class ProductInput:
    product_id: int
    name: str
    category: str
    price_cents: int
    attributes: JSON
    warehouse_id: int
    status: ProductStatus = ProductStatus.active
    tags: list[str] = strawberry.field(default_factory=list)
    description: Optional[str] = None
    stock_quantity: int = 0


@strawberry.input
class ProductUpdate:
    name: Optional[str] = None
    category: Optional[str] = None
    price_cents: Optional[int] = None
    status: Optional[ProductStatus] = None
    tags: Optional[list[str]] = None
    description: Optional[str] = None


def to_product(doc: dict) -> Product:
    """Document MongoDB -> type GraphQL. Les champs pratiques (brand, notes...) viennent de attributes."""
    attrs = doc.get("attributes") or {}
    notes = attrs.get("notes")
    return Product(
        product_id=doc["product_id"],
        name=doc["name"],
        category=doc["category"],
        price_cents=doc["price_cents"],
        status=ProductStatus(doc["status"]),
        tags=doc.get("tags") or [],
        description=doc.get("description"),
        brand=attrs.get("brand"),
        size_ml=attrs.get("size_ml"),
        accords=attrs.get("accords") or [],
        notes=Notes(
            top=notes.get("top") or [], heart=notes.get("heart") or [], base=notes.get("base") or []
        ) if isinstance(notes, dict) else None,
        attributes=attrs,
    )
