import time

import httpx
import pytest

from app import config
from app.clients import inventory_client, resilience
from app.clients.resilience import Dependency
from app.exceptions import ServiceUnavailable


class FakeNetwork:
    """Remplace httpx.request : on choisit la suite des réponses ("down" = service injoignable)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, method, url, **kwargs):
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else self.last
        self.last = answer
        if answer == "down":
            raise httpx.ConnectError("connexion refusée")
        return httpx.Response(answer, json={})


@pytest.fixture(autouse=True)
def fast_and_clean(monkeypatch):
    monkeypatch.setattr(config, "RETRY_WAIT_SECONDS", 0)
    for dep in resilience.ALL:
        dep.breaker.close()
    yield
    for dep in resilience.ALL:
        dep.breaker.close()


def use(monkeypatch, network):
    monkeypatch.setattr(resilience.httpx, "request", network)
    return network


def test_retry_hides_a_short_failure(monkeypatch):
    network = use(monkeypatch, FakeNetwork("down", 503, 201))

    response = Dependency("Test").request("POST", "http://x")

    assert response.status_code == 201
    assert network.calls == 3


def test_business_answers_are_not_retried(monkeypatch):
    network = use(monkeypatch, FakeNetwork(409))

    response = Dependency("Test").request("POST", "http://x")

    assert response.status_code == 409
    assert network.calls == 1


def test_circuit_opens_after_3_failures_then_fails_fast(monkeypatch):
    network = use(monkeypatch, FakeNetwork("down"))
    dep = Dependency("Test", fail_max=3, reset_seconds=60)

    for _ in range(3):
        with pytest.raises(ServiceUnavailable):
            dep.request("POST", "http://x")
    calls_before = network.calls

    with pytest.raises(ServiceUnavailable):
        dep.request("POST", "http://x")

    assert dep.state == "open"
    assert network.calls == calls_before  # circuit ouvert : le service malade n'est même plus appelé


def test_circuit_closes_again_when_service_is_back(monkeypatch):
    use(monkeypatch, FakeNetwork("down", "down", "down", 200))
    dep = Dependency("Test", fail_max=1, reset_seconds=0.05)
    with pytest.raises(ServiceUnavailable):
        dep.request("GET", "http://x")
    assert dep.state == "open"

    time.sleep(0.1)  # après le délai, un essai est permis (half-open)
    assert dep.request("GET", "http://x").status_code == 200
    assert dep.state == "closed"


def test_bulkhead_refuses_when_full(monkeypatch):
    network = use(monkeypatch, FakeNetwork(200))
    monkeypatch.setattr(config, "BULKHEAD_WAIT_SECONDS", 0.01)
    dep = Dependency("Test", max_concurrent=1)
    dep._bulkhead.acquire()  # une requête lente occupe la seule place

    with pytest.raises(ServiceUnavailable):
        dep.request("GET", "http://x")

    assert network.calls == 0


def test_stock_down_opens_circuit_and_health_is_degraded(monkeypatch, client):
    use(monkeypatch, FakeNetwork("down"))
    monkeypatch.setattr("app.clients.inventory_client.auth_header", lambda: {})
    assert client.get("/health").json()["status"] == "ok"

    for _ in range(config.BREAKER_FAIL_MAX):
        with pytest.raises(ServiceUnavailable):
            inventory_client.reserve(1, [{"product_id": 1, "quantity": 1}])

    health = client.get("/health").json()
    assert health["status"] == "degraded"
    assert health["dependencies"]["Stock"] == "open"
    assert health["dependencies"]["Paiement"] == "closed"
