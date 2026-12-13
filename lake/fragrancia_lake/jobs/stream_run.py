"""Service streaming : lance Kafka -> raw et raw -> staging, et recalcule les indicateurs live toutes les N secondes.

Usage : python -m fragrancia_lake.jobs.stream_run [--once]
  --once : traite les messages disponibles puis s'arrête (utile pour tester et pour la démo de reprise).
Après un arrêt brutal, relancer le même programme : il repart des checkpoints (rien de perdu, rien en double).
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback

from fragrancia_lake.events import TOPIC_DELIVERY, TOPIC_STOCK
from fragrancia_lake.jobs import live, stream_ingest
from fragrancia_lake.kafka_admin import ensure_topics
from fragrancia_lake.spark import get_spark


def kafka_lag(q_raw) -> int | None:
    """Retard de lecture Kafka (messages publiés pas encore lus), d'après la progression du flux Kafka -> raw."""
    try:
        src = q_raw.lastProgress["sources"][0]
        latest, done = src.get("latestOffset") or {}, src.get("endOffset") or {}
        if isinstance(latest, str):
            import json
            latest, done = json.loads(latest), json.loads(done or "{}")
        return sum(int(off) - int(done.get(topic, {}).get(part, 0))
                   for topic, parts in latest.items() for part, off in parts.items())
    except (TypeError, KeyError, IndexError, ValueError):
        return None


def _duration(q) -> str:
    try:
        return f"{q.lastProgress['durationMs']['triggerExecution'] / 1000:.1f} s"
    except (TypeError, KeyError):
        return "-"


def new_staging_batches(q_stg, last_seen: int) -> tuple[bool, int]:
    """Le flux raw -> staging a-t-il traité des messages depuis le dernier passage ? (sans rien lire dans MinIO)"""
    # Seuls les lots AVEC des lignes font avancer le repère : un compte rendu « à vide » (émis par Spark quand rien
    # n'arrive) porte déjà le numéro du PROCHAIN lot ; s'en servir ferait ignorer ce lot quand il arrive.
    progress = [p for p in (q_stg.recentProgress if q_stg is not None else [])
                if p["batchId"] > last_seen and p["numInputRows"] > 0]
    if not progress:
        return False, last_seen
    return True, max(p["batchId"] for p in progress)


def run(once: bool) -> None:
    if once:
        os.environ["STREAM_TRIGGER"] = "availableNow"
    poll = float(os.getenv("LIVE_POLL_SECONDS", "1"))           # attente entre deux vérifications (sans lecture)
    heartbeat = float(os.getenv("HEARTBEAT_SECONDS", "60"))
    catalog_every = float(os.getenv("CATALOG_EVERY_SECONDS", "600"))

    ensure_topics(os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"))   # Spark refuse un topic inexistant
    spark = get_spark("fragrancia-lake-stream")
    q_raw = stream_ingest.start_kafka_to_raw(spark)
    if once:
        q_raw.awaitTermination()
        if stream_ingest.raw_sink_ready(spark):
            q_stg = stream_ingest.start_raw_to_staging(spark)
            q_stg.awaitTermination()
        live.run(spark, "live-once")
        spark.stop()
        return
    print(f"Streaming démarré : {TOPIC_STOCK}, {TOPIC_DELIVERY} -> raw", flush=True)

    q_stg = None      # démarre quand Kafka -> raw a validé son premier lot (voir raw_sink_ready)
    state = live.LiveState()
    last_batch, updates = -1, 0
    first = True
    last_heartbeat = last_catalog = time.monotonic()
    while True:
        if q_stg is None and stream_ingest.raw_sink_ready(spark):
            q_stg = stream_ingest.start_raw_to_staging(spark)
            print("raw -> staging démarré", flush=True)
        for q in (q_raw, q_stg):
            if q is not None and not q.isActive:
                raise RuntimeError(f"Requête streaming arrêtée : {q.exception()}")

        new_data, last_batch = new_staging_batches(q_stg, last_batch)
        now = time.monotonic()
        do_catalog = now - last_catalog >= catalog_every
        if live.update(spark, state, new_data=new_data or first, register_catalog=do_catalog):
            updates += 1
        first = False
        if do_catalog:
            last_catalog = now

        if now - last_heartbeat >= heartbeat:
            last_heartbeat = now
            lat = live.current_latency(spark)
            lat_txt = (f" | latence événement -> écran (10 min, {lat['events']} mouvements) : p50 {lat['p50_s']:.1f} s, "
                       f"p95 {lat['p95_s']:.1f} s, max {lat['max_s']:.1f} s") if lat else ""
            lag = kafka_lag(q_raw)
            print(f"  live : {updates} mises à jour en {heartbeat:.0f} s, dernière en "
                  f"{state.last_duration_s if state.last_duration_s is not None else '-'} s"
                  f" | lot Kafka -> raw {_duration(q_raw)}, raw -> staging {_duration(q_stg)}"
                  f" | lag Kafka {lag if lag is not None else '-'} messages{lat_txt}", flush=True)
            updates = 0
        time.sleep(poll)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    try:
        run(args.once)
    except Exception as exc:
        traceback.print_exc()
        if "failOnDataLoss" in str(exc) or "offset was changed" in str(exc):
            print("\n>>> Kafka ne contient plus les messages où le lake s'était arrêté (Kafka recréé sans volume, ou "
                  "messages expirés). Le flux s'arrête volontairement plutôt que de perdre des données sans le dire.\n"
                  ">>> Pour repartir : supprimer le point de reprise kafka_to_raw (lake/README.md, « Repartir de zéro »). "
                  "Le dédoublonnage par event_id protège staging des messages relus.", flush=True)
        sys.stdout.flush()
        sys.stderr.flush()
        # Sortie immédiate : un simple raise peut rester bloqué sur l'arrêt de Spark, et Docker ne relancerait
        # jamais le conteneur (restart: unless-stopped ne relance qu'un processus terminé).
        os._exit(1)


if __name__ == "__main__":
    main()
