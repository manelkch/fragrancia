import re

from pymongo import ReturnDocument
from pymongo.collection import Collection

# On ne renvoie jamais _id (ObjectId interne à MongoDB) : l'identifiant public est product_id.
_NO_ID = {"_id": 0}


def find_by_id(col: Collection, product_id: int) -> dict | None:
    return col.find_one({"product_id": product_id}, _NO_ID)


def find_many(
    col: Collection, category: str | None, status: str | None, search: str | None, limit: int, offset: int
) -> list[dict]:
    query: dict = {}
    if category is not None:
        query["category"] = category
    if status is not None:
        query["status"] = status
    if search:
        # re.escape : le texte cherché est pris tel quel, pas comme une expression régulière (injection).
        query["name"] = {"$regex": re.escape(search), "$options": "i"}
    cursor = col.find(query, _NO_ID).sort("product_id", 1).skip(offset).limit(limit)
    return list(cursor)


def categories(col: Collection) -> list[str]:
    return sorted(col.distinct("category"))


def insert(col: Collection, doc: dict) -> None:
    col.insert_one(dict(doc))  # copie : insert_one ajoute _id au dictionnaire reçu


def update(col: Collection, product_id: int, changes: dict) -> dict | None:
    return col.find_one_and_update(
        {"product_id": product_id}, {"$set": changes}, projection=_NO_ID, return_document=ReturnDocument.AFTER
    )


def delete(col: Collection, product_id: int) -> bool:
    """True si un produit a été supprimé."""
    return col.delete_one({"product_id": product_id}).deleted_count == 1
