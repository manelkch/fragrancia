def test_list_warehouses_fill_rate(client):
    response = client.get("/v1/warehouses")

    assert response.status_code == 200
    warehouses = response.json()
    assert warehouses[0]["stock_units"] == 15
    assert warehouses[0]["fill_rate_pct"] == 15.0
    assert warehouses[1]["stock_units"] == 0
    assert warehouses[1]["fill_rate_pct"] == 0.0


def test_reserve_ok(client):
    response = client.post("/v1/reservations", json={
        "order_id": 1, "items": [{"product_id": 1, "quantity": 3}, {"product_id": 2, "quantity": 2}],
    })

    assert response.status_code == 201
    assert response.json()["status"] == "RESERVED"
    assert client.get("/v1/inventory/1").json()["quantity"] == 7


def test_reserve_insufficient_stock_reserves_nothing(client):
    response = client.post("/v1/reservations", json={
        "order_id": 1, "items": [{"product_id": 1, "quantity": 3}, {"product_id": 2, "quantity": 99}],
    })

    assert response.status_code == 409
    assert client.get("/v1/inventory/1").json()["quantity"] == 10


def test_reserve_is_idempotent(client):
    body = {"order_id": 1, "items": [{"product_id": 1, "quantity": 3}]}

    first = client.post("/v1/reservations", json=body)
    second = client.post("/v1/reservations", json=body)

    assert first.status_code == 201
    assert second.status_code == 200
    assert client.get("/v1/inventory/1").json()["quantity"] == 7


def test_release_gives_stock_back(client):
    client.post("/v1/reservations", json={
         "order_id": 1, "items": [{"product_id": 1, "quantity": 3}, {"product_id": 2, "quantity": 2}],
    })

    response = client.post("/v1/reservations/1/release")

    assert response.status_code == 200
    assert response.json()["status"] == "RELEASED"
    assert client.get("/v1/inventory/1").json()["quantity"] == 10


def test_release_twice_is_ok(client):
    client.post("/v1/reservations", json={
         "order_id": 1, "items": [{"product_id": 1, "quantity": 3}, {"product_id": 2, "quantity": 2}],
    })

    client.post("/v1/reservations/1/release")

    response = client.post("/v1/reservations/1/release")

    assert response.status_code == 200
    assert client.get("/v1/inventory/1").json()["quantity"] == 10


def test_release_unknown_not_found(client):
    response = client.post("/v1/reservations/4/release")

    assert response.status_code == 404


def test_stock_alerts(client):
    client.put("/v1/inventory/3", json={"warehouse_id": 1, "quantity": 0})

    response = client.get("/v1/inventory/alerts", params={"threshold": 5})

    body = response.json()
    assert response.status_code == 200
    assert body["total_products"] == 3
    assert body["out_of_stock_count"] == 1
    assert body["out_of_stock_rate_pct"] == 33.3
    assert [item["product_id"] for item in body["low_stock"]] == [3, 2]  # du plus bas au plus haut
