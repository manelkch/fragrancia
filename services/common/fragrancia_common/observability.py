"""Observabilité partagée : métriques Prometheus (/metrics), traces OpenTelemetry, logs lisibles.

Utilisation dans main.py :
    app = FastAPI(...)
    setup_observability(app, "orders")
"""
import logging
import os
import time

from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

REQUESTS = Counter(
    "http_requests_total", "Requêtes HTTP reçues", ["service", "method", "route", "status"]
)
LATENCY = Histogram(
    "http_request_duration_seconds", "Durée de traitement des requêtes HTTP", ["service", "method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
_SKIPPED_ROUTES = {"/metrics", "/health"}


class _TraceIdFilter(logging.Filter):
    """Ajoute l'identifiant de trace à chaque ligne de log : on retrouve la trace dans Jaeger à partir d'un log."""

    def filter(self, record: logging.LogRecord) -> bool:
        context = trace.get_current_span().get_span_context()
        record.trace_id = format(context.trace_id, "032x") if context.is_valid else "-"
        return True


def _setup_logging(service: str) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(_TraceIdFilter())
    handler.setFormatter(logging.Formatter(
        f"%(asctime)s %(levelname)-7s [{service}] %(name)s trace=%(trace_id)s : %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)


def _setup_tracing(app: FastAPI, service: str) -> None:
    """Traces envoyées à Jaeger seulement si OTEL_EXPORTER_OTLP_ENDPOINT est défini (Docker), pas en test."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")))
    trace.set_tracer_provider(provider)
    # Requêtes reçues (FastAPI) et envoyées (httpx) : l'en-tête traceparent relie les services entre eux.
    FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health")
    HTTPXClientInstrumentor().instrument()


def setup_observability(app: FastAPI, service: str) -> None:
    _setup_logging(service)
    _setup_tracing(app, service)

    @app.middleware("http")
    async def record_metrics(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            # Modèle de route (/v1/orders/{order_id}) et pas l'URL réelle : nombre de séries limité.
            route = request.scope.get("route")
            path = getattr(route, "path", "non-route")
            if path not in _SKIPPED_ROUTES:
                REQUESTS.labels(service, request.method, path, str(status)).inc()
                LATENCY.labels(service, request.method, path).observe(time.perf_counter() - start)

    # Lu par Prometheus dans le réseau Docker ; non exposé par la gateway.
    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
