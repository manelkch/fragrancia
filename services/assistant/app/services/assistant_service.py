"""Le RAG du studio campagnes : indexer les fiches, puis filtrer -> rechercher -> vérifier le stock -> rédiger."""
from datetime import datetime, timezone

import numpy as np

from app import config
from app.clients import catalog_client, llm
from app.exceptions import IndexNotReady
from app.repositories import index_repository as repo

_index: dict | None = None  # {"vectors", "products", "meta"} gardé en mémoire

# Glossaire olfactif français -> accords anglais des fiches (« Citrus », « Woody »...). Le petit modèle local
# rapproche mal ce vocabulaire très spécialisé : on enrichit la question et on donne un bonus aux accords exacts.
GLOSSARY = {
    "agrume": "Citrus", "citron": "Citrus", "bergamote": "Citrus", "frais": "Fresh", "fraîch": "Fresh",
    "boisé": "Woody", "bois": "Woody", "ambr": "Amber", "vanill": "Vanilla", "épic": "Spicy", "poivr": "Spicy",
    "flor": "Floral", "rose": "Rose", "jasmin": "Floral", "fruit": "Fruity", "sucr": "Sweet", "gourmand": "Gourmand",
    "musc": "Musky", "poudr": "Powdery", "cuir": "Leather", "fum": "Smoky", "aquatique": "Aquatic", "marin": "Aquatic",
    "aromatique": "Aromatic", "oriental": "Oriental", "chaud": "Warm Spicy", "vert": "Green", "terreux": "Earthy",
    "oud": "Oud", "tabac": "Tobacco", "iris": "Powdery", "patchouli": "Patchouli", "ozon": "Ozonic",
}
ACCORD_BONUS = 0.08  # par accord de la question présent dans la fiche (le sens reste le critère principal)


def wanted_accords(question: str) -> set[str]:
    low = question.lower()
    return {accord.lower() for word, accord in GLOSSARY.items() if word in low}


CANDIDATES = 12  # fiches gardées après la recherche, avant de vérifier leur stock (pour en garder top_k)


def sheet_text(p: dict, stock: int | None = None) -> str:
    """La fiche telle que le modèle la lit : nom, marque, prix, stock, accords, notes, description."""
    notes = p.get("notes") or {}
    lines = [
        f"#{p['productId']} — {p['name']}" + (f" ({p['brand']})" if p.get("brand") else ""),
        f"Catégorie : {p['category']}. Prix : {p['priceCents'] / 100:.2f} €."
        + (f" Contenance : {p['sizeMl']} ml." if p.get("sizeMl") else "")
        + (f" Stock : {stock} unités." if stock is not None else ""),
    ]
    if p.get("accords"):
        lines.append("Accords : " + ", ".join(p["accords"]) + ".")
    for label, key in (("Notes de tête", "top"), ("Notes de cœur", "heart"), ("Notes de fond", "base")):
        if notes.get(key):
            lines.append(f"{label} : " + ", ".join(notes[key]) + ".")
    if p.get("description"):
        lines.append(p["description"])
    return "\n".join(lines)


def _load() -> dict | None:
    global _index
    if _index is None:
        stored = repo.load(config.INDEX_DIR)
        if stored:
            _index = {"vectors": stored[0], "products": stored[1], "meta": stored[2]}
    return _index


def index_status() -> dict:
    index = _load()
    if index is None:
        return {"ready": False, "products": 0}
    return {"ready": True, "products": len(index["products"]), **index["meta"]}


def build_index(authorization: str) -> dict:
    global _index
    products = catalog_client.fetch_active_products(authorization)
    vectors = llm.embed([sheet_text(p) for p in products])
    meta = {"built_at": datetime.now(timezone.utc).isoformat(), "embedding_model": config.EMBEDDING_MODEL}
    repo.save(config.INDEX_DIR, vectors, products, meta)
    _index = {"vectors": vectors, "products": products, "meta": meta}
    return index_status()


def search(question: str, max_price_cents: int | None, category: str | None, top_k: int) -> list[tuple[dict, float]]:
    index = _load()
    if index is None:
        raise IndexNotReady
    products = index["products"]
    # 1. Filtres exacts AVANT la recherche : un prix maximum se calcule, il ne se « devine » pas.
    keep = [
        i for i, p in enumerate(products)
        if (max_price_cents is None or p["priceCents"] <= max_price_cents)
        and (category is None or p["category"] == category)
    ]
    if not keep:
        return []
    # 2. Recherche par le sens : similarité cosinus (vecteurs normés -> simple produit scalaire).
    wanted = wanted_accords(question)
    enriched = question + (" — accords : " + ", ".join(sorted(wanted)) if wanted else "")
    query = llm.embed([enriched], kind="query")[0]
    scores = index["vectors"][keep] @ query
    # 3. Bonus « hybride » : accords exacts de la fiche qui correspondent à la question.
    if wanted:
        bonus = [ACCORD_BONUS * len(wanted & {a.lower() for a in products[i].get("accords") or []}) for i in keep]
        scores = scores + np.asarray(bonus, dtype=np.float32)
    best = np.argsort(-scores)[:top_k]
    return [(products[keep[i]], float(scores[i])) for i in best]


def ask(question: str, max_price_cents: int | None, category: str | None, min_stock: int, fmt: str, top_k: int,
        authorization: str) -> dict:
    found = search(question, max_price_cents, category, CANDIDATES if min_stock > 0 else top_k)
    stocks: dict[int, int | None] = {}
    if min_stock > 0 and found:
        # 4. Stock : une campagne ne met jamais en avant un produit en rupture. Stock inconnu = produit écarté.
        stocks = catalog_client.fetch_stocks([p["productId"] for p, _ in found], authorization)
        found = [(p, s) for p, s in found if (stocks.get(p["productId"]) or 0) >= min_stock]
    found = found[:top_k]
    answer = llm.answer(question, [sheet_text(p, stocks.get(p["productId"])) for p, _ in found], fmt)
    sources = [
        {"product_id": p["productId"], "name": p["name"], "brand": p.get("brand"), "category": p["category"],
         "price_cents": p["priceCents"], "stock": stocks.get(p["productId"]), "score": round(score, 4)}
        for p, score in found
    ]
    return {"answer": answer, "format": fmt, "sources": sources, "model": config.CHAT_MODEL}
