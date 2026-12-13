"""Point d'entrée GraphQL : POST /v1/graphql. Les resolvers jouent le rôle des routes REST (pas de logique métier)."""
import logging
from typing import Optional

import strawberry
from fastapi import Depends, Request
from fragrancia_common.security import optional_user
from graphql import GraphQLError
from strawberry.fastapi import GraphQLRouter

from app.exceptions import (
    InvalidProduct, ProductAlreadyExists, ProductNotFound, ProductOrdered, ServiceUnavailable,
)
from app.schemas.types import Product, ProductInput, ProductStatus, ProductUpdate, to_product
from app.services import product_service as svc

logger = logging.getLogger("fragrancia.security")
EDITORS = {"admin", "catalog_manager"}  # matrice des droits : « GraphQL : mutation produit »


def _error(message: str, code: str) -> GraphQLError:
    return GraphQLError(message, extensions={"code": code})


def _unavailable(e: ServiceUnavailable) -> GraphQLError:
    return _error(f"Le service {e.args[0]} ne répond pas, réessayez plus tard", "SERVICE_UNAVAILABLE")


def _require_editor(info: strawberry.Info) -> None:
    user = info.context["user"]
    if user is None:  # client non connecté : il peut lire le catalogue, jamais le modifier
        logger.warning("401 POST /v1/graphql refusé : mutation sans jeton")
        raise _error("Connexion requise pour modifier le catalogue", "UNAUTHENTICATED")
    if not set(user["roles"]) & EDITORS:
        logger.warning(
            "403 POST /v1/graphql refusé : mutation, sub=%s roles=%s attendus=%s",
            user["sub"], user["roles"], sorted(EDITORS),
        )
        raise _error("Le rôle ne permet pas cette action", "FORBIDDEN")


@strawberry.type
class Query:
    @strawberry.field(description="Liste filtrable et paginée (limit entre 1 et 100).")
    def products(
        self,
        category: Optional[str] = None,
        status: Optional[ProductStatus] = None,
        search: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[Product]:
        try:
            docs = svc.list_products(category, status.value if status else None, search, limit, offset)
        except InvalidProduct as e:
            raise _error(str(e), "BAD_USER_INPUT")
        return [to_product(doc) for doc in docs]

    @strawberry.field(description="Un produit, ou null s'il n'existe pas.")
    def product(self, product_id: int) -> Optional[Product]:
        doc = svc.get_product(product_id)
        return to_product(doc) if doc else None

    @strawberry.field(description="Les catégories existantes.")
    def categories(self) -> list[str]:
        return svc.list_categories()


@strawberry.type
class Mutation:
    @strawberry.mutation(description="Créer un produit (erreur PRODUCT_EXISTS si productId est déjà pris).")
    def create_product(self, info: strawberry.Info, input: ProductInput) -> Product:
        _require_editor(info)
        doc = {
            "product_id": input.product_id,
            "name": input.name,
            "category": input.category,
            "price_cents": input.price_cents,
            "status": input.status.value,
            "tags": input.tags,
            "attributes": input.attributes,
        }
        if input.description is not None:
            doc["description"] = input.description
        try:
            return to_product(svc.create_product(doc, input.warehouse_id, input.stock_quantity))
        except ProductAlreadyExists:
            raise _error(f"Le produit {input.product_id} existe déjà", "PRODUCT_EXISTS")
        except InvalidProduct as e:
            raise _error(str(e), "BAD_USER_INPUT")
        except ServiceUnavailable as e:
            raise _unavailable(e)

    @strawberry.mutation(
        description="Archiver un produit (status inactive) : il n'est plus vendable mais reste dans l'historique."
    )
    def archive_product(self, info: strawberry.Info, product_id: int) -> Product:
        _require_editor(info)
        try:
            return to_product(svc.archive_product(product_id))
        except ProductNotFound:
            raise _error(f"Produit {product_id} introuvable", "NOT_FOUND")

    @strawberry.mutation(
        description="Supprimer un produit jamais commandé (erreur PRODUCT_ORDERED sinon : il faut l'archiver)."
    )
    def delete_product(self, info: strawberry.Info, product_id: int) -> bool:
        _require_editor(info)
        try:
            svc.delete_product(product_id)
        except ProductNotFound:
            raise _error(f"Produit {product_id} introuvable", "NOT_FOUND")
        except ProductOrdered:
            raise _error(
                f"Le produit {product_id} a déjà été commandé : archivez-le au lieu de le supprimer",
                "PRODUCT_ORDERED",
            )
        except ServiceUnavailable as e:
            raise _unavailable(e)
        return True

    @strawberry.mutation(
        description="Modifier un produit ; seuls les champs donnés changent (erreur NOT_FOUND s'il n'existe pas)."
    )
    def update_product(self, info: strawberry.Info, product_id: int, input: ProductUpdate) -> Product:
        _require_editor(info)
        changes = {
            "name": input.name,
            "category": input.category,
            "price_cents": input.price_cents,
            "status": input.status.value if input.status else None,
            "tags": input.tags,
            "description": input.description,
        }
        try:
            return to_product(svc.update_product(product_id, changes))
        except ProductNotFound:
            raise _error(f"Produit {product_id} introuvable", "NOT_FOUND")
        except InvalidProduct as e:
            raise _error(str(e), "BAD_USER_INPUT")


schema = strawberry.Schema(query=Query, mutation=Mutation)


def get_context(request: Request, user: dict | None = Depends(optional_user)) -> dict:
    # Catalogue PUBLIC en lecture (exigence du 13/12 : les clients consultent sans se connecter).
    # optional_user : pas de jeton -> anonyme (None) ; jeton fourni mais faux ou expiré -> 401 HTTP, comme partout.
    # Les mutations exigent un jeton ET un rôle admin / catalog_manager (_require_editor).
    return {"user": user, "authorization": request.headers.get("authorization")}


router = GraphQLRouter(schema, context_getter=get_context, graphql_ide=None)
