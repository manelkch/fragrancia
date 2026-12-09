import os
import time
from pathlib import Path

# Posés AVANT d'importer l'application (load_dotenv n'écrase pas une variable déjà définie).
os.environ["JWT_SECRET"] = "secret-de-test-uniquement-au-moins-32-octets"
os.environ["MONGO_INITDB_ROOT_USERNAME"] = "test"
os.environ["MONGO_INITDB_ROOT_PASSWORD"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from fragrancia_common.security import create_token  # noqa: E402
from testcontainers.community.mongodb import MongoDbContainer  # noqa: E402

from app import config, db  # noqa: E402
from app.clients import inventory_client, orders_client  # noqa: E402
from app.exceptions import InvalidProduct, ServiceUnavailable  # noqa: E402
from app.main import app  # noqa: E402

INIT_JS = Path(__file__).resolve().parents[3] / "db" / "mongoDB" / "init.js"

PRODUCTS = [
    {
        "product_id": 1, "name": "Joop! Homme", "category": "Eau de Toilette", "price_cents": 2790,
        "status": "active", "tags": ["oriental"], "description": "Un classique.",
        "attributes": {"brand": "Joop!", "size_ml": 50, "accords": ["Sweet"],
                       "notes": {"top": ["Bergamot"], "heart": ["Jasmine"], "base": ["Vanilla"]}},
    },
    {
        "product_id": 2, "name": "Rose Absolue", "category": "Eau de Parfum", "price_cents": 8900,
        "status": "active", "tags": [], "attributes": {"brand": "Maison Test"},
    },
    {
        "product_id": 3, "name": "Vieux Flacon", "category": "Eau de Parfum", "price_cents": 1500,
        "status": "inactive", "tags": [], "attributes": {},
    },
]


@pytest.fixture(scope="session", autouse=True)
def test_db():
    with MongoDbContainer("mongo:7", username="test", password="test", dbname="market") as mongo:
        # Même validateur $jsonSchema et même index unique que la vraie base (db/mongoDB/init.js).
        # Quelques essais : au démarrage, MongoDB redémarre une fois après avoir créé l'utilisateur root.
        for _ in range(20):
            result = mongo.get_wrapped_container().exec_run(
                ["mongosh", "-u", "test", "-p", "test", "--authenticationDatabase", "admin", "--quiet",
                 "--eval", INIT_JS.read_text()]
            )
            if result.exit_code == 0:
                break
            time.sleep(1)
        assert result.exit_code == 0, result.output
        config.MONGO_HOST = mongo.get_container_host_ip()
        config.MONGO_PORT = int(mongo.get_exposed_port(27017))
        config.MONGO_USER = "test"
        config.MONGO_PASSWORD = "test"
        db.reset_client()
        yield
        db.reset_client()


@pytest.fixture(autouse=True)
def sample_data(test_db):
    assert config.MONGO_USER == "test", "Sécurité : les tests ne tournent que sur la base jetable"
    col = db.get_collection()
    col.delete_many({})
    col.insert_many([dict(p) for p in PRODUCTS])


@pytest.fixture
def fake_stock(monkeypatch):
    """Faux service Stock : quantité = product_id * 10 ; None pour le produit 2 (comme une panne)."""
    calls = []

    def get_quantity(product_id, authorization):
        calls.append(authorization)
        return None if product_id == 2 else product_id * 10

    monkeypatch.setattr(inventory_client, "get_quantity", get_quantity)
    return calls


class FakeServices:
    """Faux Stock (création du stock) et faux Commandes (produit déjà commandé ?) : on règle leurs réponses."""

    def __init__(self):
        self.ordered_products = {1}       # le produit 1 a déjà été commandé
        self.stock_answer = "ok"          # "ok", "bad_warehouse" ou "down"
        self.stock_created = []
        self.orders_down = False

    def create_stock(self, product_id, warehouse_id, quantity):
        if self.stock_answer == "bad_warehouse":
            raise InvalidProduct(f"Entrepôt {warehouse_id} inconnu ou quantité invalide")
        if self.stock_answer == "down":
            raise ServiceUnavailable("Stock")
        self.stock_created.append((product_id, warehouse_id, quantity))

    def was_ordered(self, product_id):
        if self.orders_down:
            raise ServiceUnavailable("Commandes")
        return product_id in self.ordered_products


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    fake = FakeServices()
    monkeypatch.setattr(inventory_client, "create_stock", fake.create_stock)
    monkeypatch.setattr(orders_client, "was_ordered", fake.was_ordered)
    return fake


def bearer(*roles: str) -> dict:
    return {"Authorization": f"Bearer {create_token(99, list(roles))}"}


@pytest.fixture
def gql():
    """gql(query, variables=None, roles=("analyst",)) -> réponse JSON GraphQL."""
    client = TestClient(app)

    def run(query: str, variables: dict | None = None, roles=("analyst",)):
        response = client.post(
            "/v1/graphql", json={"query": query, "variables": variables or {}}, headers=bearer(*roles)
        )
        assert response.status_code == 200, response.text
        return response.json()

    return run
