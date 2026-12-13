from tests.conftest import bearer

ASK = "/v1/assistant/ask"
MARKETING = bearer("analyst")


def build(client):
    return client.post("/v1/assistant/index", headers=bearer("admin"))


def test_ask_before_index_is_409(client):
    response = client.post(ASK, json={"question": "un parfum frais"}, headers=MARKETING)
    assert response.status_code == 409


def test_index_then_search_by_meaning(client):
    status = build(client).json()
    assert status["ready"] is True and status["products"] == 3
    assert status["embedding_model"].endswith("multilingual-MiniLM-L12-v2")

    response = client.post(ASK, json={"question": "un parfum frais aux agrumes", "top_k": 1}, headers=MARKETING)

    assert response.status_code == 200
    assert response.json()["sources"][0]["product_id"] == 1   # « agrumes » trouve Citrus / Bergamot
    assert response.json()["sources"][0]["stock"] == 40
    assert response.json()["format"] == "selection"           # format par défaut


def test_out_of_stock_products_are_never_proposed(client, fakes):
    build(client)

    response = client.post(ASK, json={"question": "un boisé pour l'hiver"}, headers=MARKETING)

    ids = [s["product_id"] for s in response.json()["sources"]]
    assert 3 not in ids                                   # « Bois Léger » est en rupture
    assert all("Stock :" in sheet for sheet in fakes.last_sheets)


def test_min_stock_zero_skips_the_stock_check(client, fakes):
    build(client)

    response = client.post(ASK, json={"question": "un boisé pour l'hiver", "min_stock": 0}, headers=MARKETING)

    assert 3 in [s["product_id"] for s in response.json()["sources"]]
    assert fakes.stock_calls == 0
    assert response.json()["sources"][0]["stock"] is None


def test_exact_filters_are_applied_before_the_search(client, fakes):
    build(client)

    response = client.post(ASK, json={"question": "un parfum boisé pour l'hiver", "max_price_cents": 5000, "min_stock": 0},
                           headers=MARKETING)

    ids = [s["product_id"] for s in response.json()["sources"]]
    assert 2 not in ids          # 89 € : exclu par le prix, même s'il est le plus « boisé »
    assert ids[0] == 3


def test_format_is_passed_to_the_writer(client, fakes):
    build(client)

    response = client.post(ASK, json={"question": "post été agrumes", "format": "social"}, headers=MARKETING)

    assert response.json()["format"] == "social"
    assert fakes.last_format == "social"
    assert client.post(ASK, json={"question": "frais", "format": "affiche"}, headers=MARKETING).status_code == 422


def test_no_product_matches_the_filters(client, fakes):
    build(client)

    response = client.post(ASK, json={"question": "un parfum boisé", "category": "Brume parfumée"}, headers=MARKETING)

    assert response.json()["sources"] == []
    assert fakes.last_sheets == []   # le LLM est prévenu qu'aucune fiche ne correspond


def test_rights_marketing_tool(client):
    assert client.post(ASK, json={"question": "frais"}).status_code == 401
    for role in ("catalog_manager", "logistics", "service_account"):
        assert client.post(ASK, json={"question": "frais"}, headers=bearer(role)).status_code == 403
    assert client.post("/v1/assistant/index", headers=MARKETING).status_code == 403   # analyst : lecture seule


def test_llm_down_gives_503(client, fakes):
    build(client)
    fakes.down = True

    response = client.post(ASK, json={"question": "un parfum frais"}, headers=MARKETING)

    assert response.status_code == 503
    assert "Gemini" in response.json()["detail"]


def test_index_survives_a_restart(client, monkeypatch):
    from app.services import assistant_service

    build(client)
    monkeypatch.setattr(assistant_service, "_index", None)   # comme un redémarrage du service

    status = client.get("/v1/assistant/index", headers=MARKETING).json()

    assert status["ready"] is True and status["products"] == 3


def test_sheet_text_reads_like_a_product_card():
    from app.services.assistant_service import sheet_text
    from tests.conftest import PRODUCTS

    text = sheet_text(PRODUCTS[1], stock=15)

    assert "#2 — Bois d'Hiver (Test)" in text
    assert "Prix : 89.00 €" in text and "Stock : 15 unités." in text
    assert "Notes de fond : Sandalwood, Vanilla." in text
