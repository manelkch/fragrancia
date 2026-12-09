BODY = {"customer_id": 1, "items": [{"product_id": 1, "quantity": 2}, {"product_id": 2, "quantity": 1}]}


def post_order(client, key="k1", body=BODY):
    return client.post("/v1/orders", json=body, headers={"Idempotency-Key": key})


def test_create_order_paid(client, fakes):
    response = post_order(client)

    assert response.status_code == 201
    assert response.json()["status"] == "PAID"
    assert response.json()["total_cents"] == 2 * 3000 + 5000
    assert fakes.release_calls == []


def test_create_order_is_idempotent(client, fakes):
    first = post_order(client)
    second = post_order(client)

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert len(fakes.reserve_calls) == 1
    assert len(fakes.pay_calls) == 1


def test_out_of_stock_cancels_without_paying(client, fakes):
    fakes.stock_ok = False

    response = post_order(client)

    assert response.json()["status"] == "CANCELLED"
    assert fakes.pay_calls == []


def test_missing_idempotency_key_is_rejected(client, fakes):
    response = client.post("/v1/orders", json=BODY)

    assert response.status_code == 422


def test_unknown_customer_is_rejected(client, fakes):
    response = post_order(client, body={**BODY, "customer_id": 999})

    assert response.status_code == 422
    assert fakes.reserve_calls == []


def test_stock_down_gives_503_and_order_stays_pending(client, fakes):
    fakes.stock_down = True

    response = post_order(client)

    assert response.status_code == 503
    assert client.get("/v1/orders/1").json()["status"] == "PENDING"


def test_payment_refused_releases_stock(client, fakes):
    fakes.payment_status = "REFUSED"

    response = post_order(client)

    assert response.json()["status"] == "PAYMENT_FAILED"
    assert fakes.release_calls == [response.json()["id"]]


def test_list_orders_filtered_by_product(client, fakes):
    post_order(client, key="avec-1", body={"customer_id": 1, "items": [{"product_id": 1, "quantity": 1}]})
    post_order(client, key="sans-1", body={"customer_id": 1, "items": [{"product_id": 2, "quantity": 1}]})

    response = client.get("/v1/orders", params={"product_id": 1})

    ids = [order["id"] for order in response.json()]
    assert response.status_code == 200
    assert ids == [1]