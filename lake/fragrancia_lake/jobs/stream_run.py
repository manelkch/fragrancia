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


def run(once: bool) -> None:
    if once:
        os.environ["STREAM_TRIGGER"] = "availableNow"
    interval = int(os.getenv("LIVE_REFRESH_SECONDS", "30"))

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
    i = 0
    while True:
        if q_stg is None and stream_ingest.raw_sink_ready(spark):
            q_stg = stream_ingest.start_raw_to_staging(spark)
            print("raw -> staging démarré", flush=True)
        for q in (q_raw, q_stg):
            if q is not None and not q.isActive:
                raise RuntimeError(f"Requête streaming arrêtée : {q.exception()}")
        computed = live.run(spark, "live", register_catalog=(i % 20 == 0))
        if i % 10 == 0:   # signe de vie toutes les ~5 minutes
            raw_lot = q_raw.lastProgress["batchId"] if q_raw.lastProgress else "-"
            stg_lot = q_stg.lastProgress["batchId"] if q_stg is not None and q_stg.lastProgress else "-"
            print(f"  live : {'indicateurs recalculés' if computed else 'en attente du batch'} "
                  f"(derniers lots : raw {raw_lot}, staging {stg_lot})", flush=True)
        i += 1
        time.sleep(interval)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    try:
        run(args.once)
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        # Sortie immédiate : un simple raise peut rester bloqué sur l'arrêt de Spark, et Docker ne relancerait
        # jamais le conteneur (restart: unless-stopped ne relance qu'un processus terminé).
        os._exit(1)


if __name__ == "__main__":
    main()
