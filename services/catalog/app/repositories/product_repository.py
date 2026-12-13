import re

from pymongo import ReturnDocument
from pymongo.collection import Collection

# On ne renvoie jamais _id (ObjectId interne à MongoDB) : l'identifiant public est product_id.
_NO_ID = {"_id": 0}
# En dessous de 3 lettres, un mot est trop ambigu ("di" dans "Cedro di Taormina", "d'", "la") et la saisie est
# souvent en cours : on cherche alors un morceau du nom, sans l'index texte.
MIN_WORD_SEARCH = 3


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
    if not search:
        return list(col.find(query, _NO_ID).sort("product_id", 1).skip(offset).limit(limit))
    if len(search.strip()) < MIN_WORD_SEARCH:
        return _find_by_part_of_name(col, query, search, limit, offset)

    # 1) Mots entiers dans le nom et la description, avec l'index texte idx_catalog_text (init.js).
    #    $search est du texte, pas une expression régulière : pas d'injection possible.
    #    Tri par pertinence (score), puis product_id pour un ordre stable entre deux pages.
    score = {"score": {"$meta": "textScore"}}
    text_query = {**query, "$text": {"$search": search}}
    found = list(
        col.find(text_query, {**_NO_ID, **score})
        .sort([("score", {"$meta": "textScore"}), ("product_id", 1)])
        .skip(offset)
        .limit(limit)
    )
    if found or col.count_documents(text_query, limit=1):
        for doc in found:
            doc.pop("score", None)  # le score sert au tri, il ne fait pas partie d'un produit
        return found

    # 2) Aucun mot entier : morceau du nom ("Dio" -> "Dior"), comme avant.
    return _find_by_part_of_name(col, query, search, limit, offset)


def _find_by_part_of_name(col: Collection, query: dict, search: str, limit: int, offset: int) -> list[dict]:
    # re.escape : le texte cherché est pris tel quel, pas comme une expression régulière (injection).
    query = {**query, "name": {"$regex": re.escape(search), "$options": "i"}}
    return list(col.find(query, _NO_ID).sort("product_id", 1).skip(offset).limit(limit))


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
