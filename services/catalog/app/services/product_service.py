from pymongo.errors import DuplicateKeyError, WriteError

from app.db import get_collection
from app.exceptions import InvalidProduct, ProductAlreadyExists, ProductNotFound
from app.repositories import product_repository as repo

CATEGORIES = {
    "Eau de Parfum", "Eau de Toilette", "Extrait de Parfum",
    "Eau de Cologne", "Brume parfumée", "Huile & Solide",
}
MAX_LIMIT = 100


def _check(category: str | None, price_cents: int | None) -> None:
    if category is not None and category not in CATEGORIES:
        raise InvalidProduct(f"Catégorie inconnue : {category}")
    if price_cents is not None and price_cents < 0:
        raise InvalidProduct("Le prix doit être positif ou nul")


def list_products(category, status, search, limit: int, offset: int) -> list[dict]:
    if not 1 <= limit <= MAX_LIMIT or offset < 0:
        raise InvalidProduct(f"limit doit être entre 1 et {MAX_LIMIT}, offset positif")
    return repo.find_many(get_collection(), category, status, search, limit, offset)


def get_product(product_id: int) -> dict | None:
    return repo.find_by_id(get_collection(), product_id)


def list_categories() -> list[str]:
    return repo.categories(get_collection())


def create_product(doc: dict) -> dict:
    _check(doc["category"], doc["price_cents"])
    if doc["product_id"] < 1:
        raise InvalidProduct("product_id doit être >= 1")
    col = get_collection()
    try:
        repo.insert(col, doc)
    except DuplicateKeyError:
        raise ProductAlreadyExists(doc["product_id"])
    except WriteError as e:  # refus du validateur $jsonSchema (dernier filet de sécurité)
        raise InvalidProduct(f"Refusé par la base : {e.details.get('errmsg', 'document invalide')}")
    return repo.find_by_id(col, doc["product_id"])


def update_product(product_id: int, changes: dict) -> dict:
    changes = {key: value for key, value in changes.items() if value is not None}
    _check(changes.get("category"), changes.get("price_cents"))
    col = get_collection()
    if not changes:
        product = repo.find_by_id(col, product_id)
    else:
        try:
            product = repo.update(col, product_id, changes)
        except WriteError as e:
            raise InvalidProduct(f"Refusé par la base : {e.details.get('errmsg', 'document invalide')}")
    if product is None:
        raise ProductNotFound(product_id)
    return product
