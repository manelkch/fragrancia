"""Surveillance du flux (lue par Prometheus sur :9108/metrics, affichée dans Grafana).

Consignes : « nombre de messages par seconde, retard de lecture (lag), erreurs ». On y ajoute la latence de bout
en bout (heure de l'événement -> ligne visible dans PostgreSQL) et les événements trop tardifs (watermark).
"""
from __future__ import annotations

import json

from prometheus_client import Counter, Gauge, Histogram, start_http_server

INPUT_RATE = Gauge("realtime_input_rows_per_second", "Messages Kafka lus par seconde", ["query"])
PROCESSED_RATE = Gauge("realtime_processed_rows_per_second", "Messages traités par seconde", ["query"])
EVENTS = Counter("realtime_events_total", "Messages Kafka lus", ["query"])
LAG = Gauge("realtime_kafka_lag_messages", "Messages publiés dans Kafka mais pas encore traités", ["query"])
BATCH_SECONDS = Gauge("realtime_batch_duration_seconds", "Durée du dernier micro-lot", ["query"])
LAST_BATCH = Gauge("realtime_last_batch_timestamp_seconds", "Heure du dernier micro-lot validé", ["query"])
ACTIVE = Gauge("realtime_query_active", "1 si le flux tourne", ["query"])
LATE = Counter("realtime_late_events_total", "Événements arrivés après le watermark (ignorés)", ["query"])
STATE_ROWS = Gauge("realtime_state_rows", "Lignes gardées en mémoire (état des fenêtres et du dédoublonnage)",
                   ["query"])
REJECTED = Counter("realtime_rejected_events_total", "Messages refusés (contrat non respecté)", ["topic", "reason"])
BATCH_ERRORS = Counter("realtime_batch_errors_total", "Micro-lots en erreur", ["query"])
ALERTS = Counter("realtime_alerts_total", "Alertes levées ou mises à jour", ["type"])
LATENCY = Histogram(
    "realtime_end_to_end_latency_seconds", "Événement -> résultat écrit dans PostgreSQL", ["query"],
    buckets=(0.25, 0.5, 1, 1.5, 2, 3, 5, 7.5, 10, 15, 30, 60, 120, 300))


def start(port: int) -> None:
    start_http_server(port)


def _offsets(value) -> dict:
    if isinstance(value, str):
        return json.loads(value) if value else {}
    return value or {}


def kafka_lag(progress: dict | None) -> int | None:
    """Lag = dernier offset publié - dernier offset traité, sommé sur les partitions (d'après le dernier lot)."""
    try:
        lag = 0
        for src in progress["sources"]:
            latest, done = _offsets(src.get("latestOffset")), _offsets(src.get("endOffset"))
            lag += sum(int(off) - int(done.get(topic, {}).get(part, 0))
                       for topic, parts in latest.items() for part, off in parts.items())
        return lag
    except (TypeError, KeyError, ValueError, AttributeError):
        return None


class ProgressTracker:
    """Lit query.lastProgress à intervalle régulier et met à jour les métriques (un seul fil, pas de callback)."""

    def __init__(self):
        self._seen: dict[str, int] = {}

    def update(self, name: str, query) -> None:
        active = bool(query.isActive)
        ACTIVE.labels(name).set(1 if active else 0)
        for p in (query.recentProgress or []):
            if p["batchId"] <= self._seen.get(name, -1):
                continue
            self._seen[name] = p["batchId"]
            EVENTS.labels(name).inc(p.get("numInputRows") or 0)
            dropped = sum(op.get("numRowsDroppedByWatermark", 0) for op in p.get("stateOperators", []))
            if dropped:
                LATE.labels(name).inc(dropped)
        p = query.lastProgress
        if not p:
            return
        INPUT_RATE.labels(name).set(p.get("inputRowsPerSecond") or 0)
        PROCESSED_RATE.labels(name).set(p.get("processedRowsPerSecond") or 0)
        BATCH_SECONDS.labels(name).set((p.get("durationMs", {}).get("triggerExecution") or 0) / 1000)
        STATE_ROWS.labels(name).set(sum(op.get("numRowsTotal", 0) for op in p.get("stateOperators", [])))
        lag = kafka_lag(p)
        if lag is not None:
            LAG.labels(name).set(lag)
