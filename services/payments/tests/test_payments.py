from app.services import payment_service as svc


def test_decide_status_limite_500_euros():
    assert svc.decide_status(50_000) == "AUTHORIZED"
    assert svc.decide_status(50_001) == "REFUSED"


def test_create_payment_authorized(client):
    response = client.post("/v1/payments", json={"order_id": 1, "amount_cents": 3190})

    assert response.status_code == 201
    assert response.json()["status"] == "AUTHORIZED"


def test_create_payment_refused_above_500_euros(client):
    response = client.post("/v1/payments", json={"order_id": 2, "amount_cents": 50_001})

    assert response.status_code == 201
    assert response.json()["status"] == "REFUSED"


def test_create_payment_is_idempotent(client):
    first = client.post("/v1/payments", json={"order_id": 1, "amount_cents": 3190})
    second = client.post("/v1/payments", json={"order_id": 1, "amount_cents": 9999})

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["amount_cents"] == 3190


def test_get_payment_not_found(client):
    response = client.get("/v1/payments/999")

    assert response.status_code == 404


def test_refund_payment_ok(client):
    client.post("/v1/payments", json={"order_id": 1, "amount_cents": 10000})

    response = client.post("/v1/payments/1/refund")

    assert response.status_code == 200
    assert response.json()["status"] == "REFUNDED"


def test_refund_payment_twice_conflict(client):
    client.post("/v1/payments", json={"order_id": 1, "amount_cents": 10000})
    client.post("/v1/payments/1/refund")

    response = client.post("/v1/payments/1/refund")

    assert response.status_code == 409


def test_refund_refused_payment_conflict(client):
    client.post("/v1/payments", json={"order_id": 1, "amount_cents": 50_001})

    response = client.post("/v1/payments/1/refund")

    assert response.status_code == 409


def test_refund_unknown_payment_not_found(client):
    response = client.post("/v1/payments/999/refund")

    assert response.status_code == 404