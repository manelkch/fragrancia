import os

# Posés AVANT d'importer l'application.
os.environ["JWT_SECRET"] = "secret-de-test-uniquement-au-moins-32-octets"
os.environ["GEMINI_API_KEY"] = ""

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from fragrancia_common.security import create_token  # noqa: E402

from app import config  # noqa: E402
from app.clients import catalog_client, llm  # noqa: E402
from app.main import app  # noqa: E402
from app.services import assistant_service  # noqa: E402

PRODUCTS = [
    {"productId": 1, "name": "Agrumes du Sud", "category": "Eau de Toilette", "priceCents": 4500, "brand": "Test",
     "accords": ["Citrus", "Fresh"], "notes": {"top": ["Bergamot", "Lemon"], "heart": [], "base": []}},
    {"productId": 2, "name": "Bois d'Hiver", "category": "Eau de Parfum", "priceCents": 8900, "brand": "Test",
     "accords": ["Woody", "Amber"], "notes": {"top": [], "heart": [], "base": ["Sandalwood", "Vanilla"]}},
    {"productId": 3, "name": "Bois Léger", "category": "Eau de Toilette", "priceCents": 3900,
     "accords": ["Woody"], "notes": None},
]

# Faux embeddings : une dimension par famille olfactive, reconnue par des mots FR ou EN (comme un vrai modèle
# multilingue rapprocherait « agrumes » et « Citrus »).
FAMILIES = [("citrus", "agrume", "bergamot", "lemon", "frais", "fresh"), ("wood", "boisé", "bois", "sandal", "hiver")]


def fake_embed(texts, kind="document"):
    rows = []
    for text in texts:
        low = text.lower()
        rows.append([sum(word in low for word in family) for family in FAMILIES] + [0.01])
    matrix = np.asarray(rows, dtype=np.float32)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


STOCKS = {1: 40, 2: 15, 3: 0}  # le produit 3 est en rupture


class FakeLLM:
    def __init__(self):
        self.down = False
        self.last_sheets = None
        self.last_format = None
        self.stock_calls = 0

    def fetch_stocks(self, product_ids, authorization):
        self.stock_calls += 1
        return {i: STOCKS.get(i) for i in product_ids}

    def answer(self, question, sheets, fmt="selection"):
        if self.down:
            from app.exceptions import ServiceUnavailable
            raise ServiceUnavailable("Gemini")
        self.last_sheets = sheets
        self.last_format = fmt
        return f"Réponse à « {question} » à partir de {len(sheets)} fiche(s)."


@pytest.fixture(autouse=True)
def fakes(monkeypatch, tmp_path):
    fake = FakeLLM()
    monkeypatch.setattr(config, "INDEX_DIR", tmp_path / "index")
    monkeypatch.setattr(assistant_service, "_index", None)
    monkeypatch.setattr(llm, "embed", fake_embed)
    monkeypatch.setattr(llm, "answer", fake.answer)
    monkeypatch.setattr(catalog_client, "fetch_active_products", lambda authorization: PRODUCTS)
    monkeypatch.setattr(catalog_client, "fetch_stocks", fake.fetch_stocks)
    return fake


def bearer(*roles):
    return {"Authorization": f"Bearer {create_token(99, list(roles))}"}


@pytest.fixture
def client():
    return TestClient(app)
