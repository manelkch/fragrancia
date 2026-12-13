import logging
from pathlib import Path

from fastapi.testclient import TestClient
from graphql import build_schema, find_breaking_changes, find_dangerous_changes

from app import db
from app.main import app
from app.routers.graphql import schema

CONTRACT = Path(__file__).resolve().parents[3] / "contracts" / "catalog.graphql"

NEW_PRODUCT = {
    "productId": 50, "name": "Nouveau Test", "category": "Extrait de Parfum", "priceCents": 12000,
    "attributes": {"brand": "Test", "size_ml": 30}, "warehouseId": 1, "stockQuantity": 25,
}
CREATE = """mutation($input: ProductInput!) { createProduct(input: $input) { productId name status priceCents } }"""


def test_code_matches_contract():
    contract = build_schema(CONTRACT.read_text())
    code = build_schema(str(schema))
    for old, new in ((contract, code), (code, contract)):
        assert find_breaking_changes(old, new) == []
        assert find_dangerous_changes(old, new) == []


def test_anonymous_visitor_can_read_the_catalog():
    # Exigence du 13/12 : un client consulte le catalogue sans se connecter.
    response = TestClient(app).post("/v1/graphql", json={"query": "{ product(productId: 1) { name priceCents } }"})
    assert response.status_code == 200
    assert response.json()["data"]["product"] == {"name": "Joop! Homme", "priceCents": 2790}


def test_a_wrong_token_is_still_refused_with_401():
    response = TestClient(app).post("/v1/graphql", json={"query": "{ categories }"},
                                    headers={"Authorization": "Bearer faux.jeton.signature"})
    assert response.status_code == 401


def test_anonymous_visitor_cannot_modify_the_catalog():
    mutation = "mutation { archiveProduct(productId: 1) { status } }"
    response = TestClient(app).post("/v1/graphql", json={"query": mutation})
    assert response.json()["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED"


def test_customer_reads_but_cannot_modify(gql):
    assert gql("{ product(productId: 1) { name } }", roles=("customer",))["data"]["product"]["name"] == "Joop! Homme"
    result = gql("mutation { archiveProduct(productId: 1) { status } }", roles=("customer",))
    assert result["errors"][0]["extensions"]["code"] == "FORBIDDEN"


def test_orders_service_query_is_supported(gql):
    # La requête exacte envoyée par services/orders/app/clients/catalog_client.py (promesse de l'étape 3).
    query = "query Product($productId: Int!) { product(productId: $productId) { productId priceCents status } }"
    result = gql(query, {"productId": 1}, roles=("service_account",))
    assert result["data"]["product"] == {"productId": 1, "priceCents": 2790, "status": "active"}


def test_product_sheet_with_attributes_and_stock(gql, fake_stock):
    query = "{ product(productId: 1) { name brand sizeMl accords notes { top base } stock } }"
    product = gql(query)["data"]["product"]
    assert product == {
        "name": "Joop! Homme", "brand": "Joop!", "sizeMl": 50, "accords": ["Sweet"],
        "notes": {"top": ["Bergamot"], "base": ["Vanilla"]}, "stock": 10,
    }
    assert fake_stock[0].startswith("Bearer ")  # le jeton de l'utilisateur est transmis à Stock


def test_stock_down_gives_null_but_rest_of_sheet(gql, fake_stock):
    result = gql("{ product(productId: 2) { name stock } }")
    assert result["data"]["product"] == {"name": "Rose Absolue", "stock": None}
    assert "errors" not in result


def test_stock_is_not_called_if_not_asked(gql, fake_stock):
    gql("{ products { productId } }")
    assert fake_stock == []


def test_unknown_product_is_null(gql):
    assert gql("{ product(productId: 999) { name } }")["data"]["product"] is None


def test_products_filters_and_limit(gql):
    assert len(gql("{ products { productId } }")["data"]["products"]) == 3
    edp = gql('{ products(category: "Eau de Parfum", status: active) { productId } }')["data"]["products"]
    assert edp == [{"productId": 2}]
    found = gql('{ products(search: "joop!") { productId } }')["data"]["products"]
    assert found == [{"productId": 1}]
    assert gql('{ products(search: ".*") { productId } }')["data"]["products"] == []  # pas une regex
    too_many = gql("{ products(limit: 500) { productId } }")
    assert too_many["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"


def test_search_whole_words_in_name_and_description(gql):
    # Un 4e produit qui ne parle de rose que dans sa description.
    db.get_collection().insert_one({
        "product_id": 4, "name": "Jardin du Soir", "category": "Eau de Parfum", "price_cents": 6500,
        "status": "active", "description": "Notes de cœur : rose, jasmin.", "attributes": {},
    })
    found = gql('{ products(search: "ROSE") { productId } }')["data"]["products"]
    # Index texte : trouvé aussi dans la description ; le mot dans le nom (poids 3) passe en premier.
    assert found == [{"productId": 2}, {"productId": 4}]


def test_search_falls_back_to_part_of_name(gql):
    # Aucun mot entier "Abso" : recherche d'un morceau du nom (saisie en cours dans le front).
    assert gql('{ products(search: "Abso") { productId } }')["data"]["products"] == [{"productId": 2}]
    # Le mot "rose" existe : une page au-delà des résultats est vide, sans basculer sur le nom.
    assert gql('{ products(search: "rose", offset: 10) { productId } }')["data"]["products"] == []


def test_short_search_uses_part_of_name(gql):
    # "di" est un vrai mot (italien) : avec l'index texte, seul "Acqua di Test" sortirait, jamais "Dior Test".
    db.get_collection().insert_many([
        {"product_id": 4, "name": "Acqua di Test", "category": "Eau de Parfum", "price_cents": 5000,
         "status": "active", "attributes": {}},
        {"product_id": 5, "name": "Dior Test", "category": "Eau de Parfum", "price_cents": 9000,
         "status": "active", "attributes": {}},
    ])
    found = gql('{ products(search: "di") { productId } }')["data"]["products"]
    assert found == [{"productId": 4}, {"productId": 5}]


def test_categories(gql):
    assert gql("{ categories }")["data"]["categories"] == ["Eau de Parfum", "Eau de Toilette"]


def test_catalog_manager_creates_product(gql, fakes):
    result = gql(CREATE, {"input": NEW_PRODUCT}, roles=("catalog_manager",))
    assert result["data"]["createProduct"] == {
        "productId": 50, "name": "Nouveau Test", "status": "active", "priceCents": 12000,
    }
    assert fakes.stock_created == [(50, 1, 25)]  # le stock est créé chez Stock en même temps
    again = gql(CREATE, {"input": NEW_PRODUCT}, roles=("catalog_manager",))
    assert again["errors"][0]["extensions"]["code"] == "PRODUCT_EXISTS"


def test_analyst_cannot_create_product_and_refusal_is_logged(gql, caplog):
    caplog.set_level(logging.WARNING, logger="fragrancia.security")
    result = gql(CREATE, {"input": NEW_PRODUCT}, roles=("analyst",))
    assert result["errors"][0]["extensions"]["code"] == "FORBIDDEN"
    assert result["data"] is None
    assert "403 POST /v1/graphql" in caplog.text
    assert gql("{ product(productId: 50) { name } }")["data"]["product"] is None


def test_invalid_products_are_rejected(gql):
    bad_category = gql(CREATE, {"input": {**NEW_PRODUCT, "category": "Lessive"}}, roles=("admin",))
    negative = gql(CREATE, {"input": {**NEW_PRODUCT, "priceCents": -1}}, roles=("admin",))
    assert bad_category["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"
    assert negative["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"


def test_update_price_only(gql):
    mutation = "mutation { updateProduct(productId: 1, input: { priceCents: 2990 }) { name priceCents } }"
    result = gql(mutation, roles=("catalog_manager",))
    assert result["data"]["updateProduct"] == {"name": "Joop! Homme", "priceCents": 2990}
    unknown = gql("mutation { updateProduct(productId: 999, input: { name: \"x\" }) { name } }", roles=("admin",))
    assert unknown["errors"][0]["extensions"]["code"] == "NOT_FOUND"


DELETE = "mutation($id: Int!) { deleteProduct(productId: $id) }"


def test_ordered_product_cannot_be_deleted(gql):
    result = gql(DELETE, {"id": 1}, roles=("catalog_manager",))

    assert result["errors"][0]["extensions"]["code"] == "PRODUCT_ORDERED"
    assert gql("{ product(productId: 1) { name } }")["data"]["product"] is not None


def test_never_ordered_product_is_deleted(gql):
    result = gql(DELETE, {"id": 2}, roles=("catalog_manager",))

    assert result["data"]["deleteProduct"] is True
    assert gql("{ product(productId: 2) { name } }")["data"]["product"] is None


def test_stock_failure_removes_the_new_product(gql, fakes):
    fakes.stock_answer = "bad_warehouse"

    result = gql(CREATE, {"input": NEW_PRODUCT}, roles=("catalog_manager",))

    assert result["errors"][0]["extensions"]["code"] == "BAD_USER_INPUT"
    assert gql("{ product(productId: 50) { name } }")["data"]["product"] is None