def test_metrics_endpoint_exposes_requests_circuits_and_orders(client, fakes):
    client.post("/v1/orders", json={"customer_id": 1, "items": [{"product_id": 1, "quantity": 1}]},
                headers={"Idempotency-Key": "m1"})
    client.get("/v1/orders/1")

    text = client.get("/metrics").text

    assert 'http_requests_total{method="POST",route="/v1/orders",service="orders",status="201"}' in text
    # Modèle de route, pas l'URL réelle (/v1/orders/1) : le nombre de séries reste limité.
    assert 'route="/v1/orders/{order_id}"' in text
    assert 'route="/v1/orders/1"' not in text
    assert 'circuit_breaker_open{dependency="Stock"} 0.0' in text
    assert 'orders_finished_total{status="PAID"}' in text
