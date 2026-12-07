"""Résilience des appels de Commandes vers les autres services : timeout, retry, circuit breaker, bulkhead.

Ordre pour un appel :  bulkhead (place libre ?) -> circuit breaker (circuit fermé ?) -> retry -> timeout.
Toute panne finit en ServiceUnavailable(nom du service), que la route traduit en 503.
Les réponses métier (4xx : 409 stock insuffisant, 404...) ne sont PAS des pannes : ni retry, ni échec compté.
"""
import logging
import threading

import httpx
import pybreaker
from prometheus_client import Gauge
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from app import config
from app.exceptions import ServiceUnavailable

logger = logging.getLogger("fragrancia.resilience")


class TransientError(Exception):
    """Panne passagère possible (réseau, timeout, erreur 5xx) : on a le droit de réessayer."""


class _LogStateChanges(pybreaker.CircuitBreakerListener):
    def state_change(self, breaker, old_state, new_state):
        logger.warning("circuit %s : %s -> %s", breaker.name, old_state.name, new_state.name)


class Dependency:
    """Un service appelé par Commandes, avec son propre circuit et sa propre cloison."""

    def __init__(self, name: str, max_concurrent: int | None = None, fail_max: int | None = None,
                 reset_seconds: float | None = None):
        self.name = name
        self.breaker = pybreaker.CircuitBreaker(
            fail_max=fail_max or config.BREAKER_FAIL_MAX,
            reset_timeout=reset_seconds if reset_seconds is not None else config.BREAKER_RESET_SECONDS,
            name=name,
            listeners=[_LogStateChanges()],
        )
        self._bulkhead = threading.BoundedSemaphore(max_concurrent or config.BULKHEAD_MAX_CONCURRENT)

    @property
    def state(self) -> str:
        return self.breaker.current_state  # "closed", "open" ou "half-open"

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        # Bulkhead : si toutes les places sont prises (service lent), on refuse vite au lieu d'empiler.
        if not self._bulkhead.acquire(timeout=config.BULKHEAD_WAIT_SECONDS):
            logger.warning("bulkhead %s plein : appel refusé", self.name)
            raise ServiceUnavailable(self.name)
        try:
            return self.breaker.call(self._send_with_retry, method, url, **kwargs)
        except (pybreaker.CircuitBreakerError, TransientError) as e:
            raise ServiceUnavailable(self.name) from e
        finally:
            self._bulkhead.release()

    def _send_with_retry(self, method: str, url: str, **kwargs) -> httpx.Response:
        # Retry sans risque : nos appels sont idempotents (même order_id = même réservation, même paiement).
        retrying = Retrying(
            retry=retry_if_exception_type(TransientError),
            stop=stop_after_attempt(config.RETRY_ATTEMPTS),
            wait=wait_exponential(multiplier=config.RETRY_WAIT_SECONDS),
            reraise=True,
        )
        return retrying(self._send, method, url, **kwargs)

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            response = httpx.request(method, url, timeout=config.HTTP_TIMEOUT_SECONDS, **kwargs)
        except httpx.HTTPError as e:
            raise TransientError(f"{self.name} : {type(e).__name__}") from e
        if response.status_code >= 500:
            raise TransientError(f"{self.name} : HTTP {response.status_code}")
        return response


STOCK = Dependency("Stock")
PAYMENT = Dependency("Paiement")
CATALOG = Dependency("Catalogue")
AUTH = Dependency("Auth")
ALL = (STOCK, PAYMENT, CATALOG, AUTH)

# Métrique lue par Prometheus : 1 si le circuit est ouvert (service dégradé), sinon 0. Base de l'alerte.
CIRCUIT_OPEN = Gauge("circuit_breaker_open", "1 si le circuit vers ce service est ouvert", ["dependency"])
for _dep in ALL:
    CIRCUIT_OPEN.labels(_dep.name).set_function(lambda dep=_dep: 1.0 if dep.state == "open" else 0.0)


def health() -> dict:
    dependencies = {dep.name: dep.state for dep in ALL}
    status = "ok" if all(state == "closed" for state in dependencies.values()) else "degraded"
    return {"status": status, "dependencies": dependencies}
