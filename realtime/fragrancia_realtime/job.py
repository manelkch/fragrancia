"""Job temps réel (volet 4) : Spark Structured Streaming lit Kafka et écrit les indicateurs et alertes dans
PostgreSQL (schéma realtime), lus par l'API Dashboard et par Grafana.

  flux     topic                     fenêtre                         lot     sortie
  stock    fragrancia.stock-events   glissante 1 min, pas 10 s       1 s     stock_velocity + STOCK_LOW
  orders   fragrancia.order-events   fixe 1 min                      1 s     order_metrics + PAYMENT_FAILURES, ORDER_SPIKE
  carts    fragrancia.cart-events    session (30 min sans activité)  30 s    cart_sessions + ABANDONED_CART
  rejects  les trois                 -                               30 s    rejected_events (messages non conformes)

Usage : python -m fragrancia_realtime.job
Après un arrêt brutal (docker kill), relancer : chaque flux repart de son checkpoint (dernier lot validé).
"""
from __future__ import annotations

import os
import signal
import sys
import time
import traceback
from datetime import datetime, timezone
from functools import reduce

from pyspark.sql import DataFrame, SparkSession

from fragrancia_realtime import alerts as rules
from fragrancia_realtime import metrics, sink, transforms
from fragrancia_realtime.config import Settings
from fragrancia_realtime.events import TOPIC_CARTS, TOPIC_ORDERS, TOPIC_STOCK, TOPICS
from fragrancia_realtime.kafka_admin import ensure_topics

# Les heures renvoyées par Spark sont « naïves » dans le fuseau du processus : on travaille en UTC partout.
os.environ["TZ"] = "UTC"
if hasattr(time, "tzset"):
    time.tzset()


def get_spark(app_name: str = "fragrancia-realtime") -> SparkSession:
    spark = (
        SparkSession.builder.appName(app_name)
        .master(os.getenv("SPARK_MASTER", "local[*]"))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", os.getenv("SPARK_SHUFFLE_PARTITIONS", "3"))
        .config("spark.driver.memory", os.getenv("SPARK_DRIVER_MEMORY", "1g"))
        # État des fenêtres dans RocksDB (hors mémoire Java) + checkpoint par journal de changements :
        # état compact et sauvegarde rapide à chaque lot (consigne : « checkpoint rapide »).
        .config("spark.sql.streaming.stateStore.providerClass",
                "org.apache.spark.sql.execution.streaming.state.RocksDBStateStoreProvider")
        .config("spark.sql.streaming.stateStore.rocksdb.changelogCheckpointing.enabled", "true")
        .config("spark.ui.enabled", os.getenv("SPARK_UI", "false"))
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    return spark


# ------------------------------------------------------------------ lecture

def read_kafka(spark: SparkSession, s: Settings, topics: str) -> DataFrame:
    return (spark.readStream.format("kafka")
            .option("kafka.bootstrap.servers", s.kafka_bootstrap)
            .option("subscribe", topics)
            .option("startingOffsets", s.starting_offsets)
            .option("maxOffsetsPerTrigger", s.max_offsets_per_trigger)
            # Des messages supprimés de Kafka avant d'être lus = perte : on s'arrête plutôt que de l'ignorer.
            .option("failOnDataLoss", os.getenv("FAIL_ON_DATA_LOSS", "true"))
            .load())


def build_frames(read, s: Settings) -> dict[str, DataFrame]:
    """read(topic) -> DataFrame brut (value, topic, partition, offset). Séparé pour être testé sans Kafka."""
    orders = transforms.parse(read(TOPIC_ORDERS), TOPIC_ORDERS)
    stock = transforms.parse(read(TOPIC_STOCK), TOPIC_STOCK)
    carts = transforms.parse(read(TOPIC_CARTS), TOPIC_CARTS)
    return {
        "orders": transforms.order_metrics(orders, s.order_window, s.watermark),
        "stock": transforms.stock_velocity(stock, s.stock_window, s.stock_slide, s.watermark),
        "carts": transforms.cart_sessions(carts, s.cart_session_gap, s.watermark),
        "rejects": reduce(DataFrame.unionByName,
                          [transforms.rejected(f) for f in (orders, stock, carts)]),
    }


# ------------------------------------------------------------------ écriture d'un micro-lot

def _utc(value):
    return value.replace(tzinfo=timezone.utc) if isinstance(value, datetime) and value.tzinfo is None else value


def collect(df: DataFrame) -> list[dict]:
    return [{k: _utc(v) for k, v in row.asDict().items()} for row in df.collect()]


def _observe_latency(query: str, rows: list[dict], key: str) -> None:
    now = datetime.now(timezone.utc)
    for r in rows:
        metrics.LATENCY.labels(query).observe(max(0.0, (now - r[key]).total_seconds()))


def _count_alerts(found: list[rules.Alert]) -> None:
    for a in found:
        metrics.ALERTS.labels(a.alert_type).inc()


class BatchWriters:
    """Une méthode par flux, appelée par foreachBatch(df, batch_id)."""

    def __init__(self, s: Settings, out: sink.Sink):
        self.s, self.out = s, out

    def _run(self, query: str, rows: list[dict], batch_id: int, writer, latency_key: str | None) -> None:
        if not rows:
            return
        max_ts = max((r[latency_key] for r in rows), default=None) if latency_key else None
        try:
            self.out.write(query, batch_id, writer, max_ts, len(rows))
        except Exception:
            metrics.BATCH_ERRORS.labels(query).inc()
            raise  # le flux s'arrête, le conteneur redémarre et rejoue ce lot depuis le checkpoint
        if latency_key:
            _observe_latency(query, rows, latency_key)
        metrics.LAST_BATCH.labels(query).set(time.time())

    def orders(self, df: DataFrame, batch_id: int) -> None:
        rows, found = collect(df), []

        def writer(cur):
            found.clear()  # en cas de nouvelle tentative après une reconnexion
            sink.upsert_order_metrics(cur, rows)
            baseline = sink.order_baseline(cur, {r["window_start"] for r in rows}, self.s.spike_baseline_windows)
            found.extend(rules.order_alerts(rows, baseline, self.s))
            sink.upsert_alerts(cur, found)

        self._run("orders", rows, batch_id, writer, "last_event_time")
        _count_alerts(found)

    def stock(self, df: DataFrame, batch_id: int) -> None:
        rows = collect(df)
        found = rules.stock_alerts(rows, self.s)

        def writer(cur):
            sink.upsert_stock_velocity(cur, rows)
            sink.upsert_alerts(cur, found)
            if batch_id % 300 == 0:
                sink.purge_stock_velocity(cur)

        self._run("stock", rows, batch_id, writer, "last_event_time")
        _count_alerts(found)

    def carts(self, df: DataFrame, batch_id: int) -> None:
        rows = collect(df)
        found = rules.cart_alerts(rows, self.s)

        def writer(cur):
            sink.upsert_cart_sessions(cur, rows)
            sink.upsert_alerts(cur, found)

        # Pas de latence ici : une session n'est écrite qu'après `gap` minutes d'inactivité, par définition.
        self._run("carts", rows, batch_id, writer, None)
        _count_alerts(found)

    def rejects(self, df: DataFrame, batch_id: int) -> None:
        rows = collect(df)
        self._run("rejects", rows, batch_id, lambda cur: sink.insert_rejects(cur, rows), None)
        for r in rows:
            metrics.REJECTED.labels(r["kafka_topic"], r["reason"]).inc()


# ------------------------------------------------------------------ démarrage

def start_queries(frames: dict[str, DataFrame], writers: BatchWriters, s: Settings, checkpoint_dir: str,
                  once: bool = False) -> dict:
    plan = {
        "stock": ("update", s.trigger_stock, writers.stock),
        "orders": ("update", s.trigger_orders, writers.orders),
        "carts": ("append", s.trigger_carts, writers.carts),
        "rejects": ("append", s.trigger_rejects, writers.rejects),
    }
    queries = {}
    for name, (mode, trigger, fn) in plan.items():
        w = (frames[name].writeStream.queryName(name).outputMode(mode).foreachBatch(fn)
             .option("checkpointLocation", f"{checkpoint_dir}/{name}"))
        w = w.trigger(availableNow=True) if once else w.trigger(processingTime=trigger)
        queries[name] = w.start()
    return queries


def _fail(name: str, query) -> None:
    exc = query.exception()
    print(f"[realtime] flux {name} arrêté : {exc}", file=sys.stderr, flush=True)
    if exc is not None and "data loss" in str(exc).lower():
        print("[realtime] Kafka a perdu des messages non lus (topic recréé ?). Pour repartir de zéro : supprimer "
              "le volume des checkpoints (voir realtime/README.md).", file=sys.stderr, flush=True)
    # os._exit : la JVM de Spark peut bloquer une sortie normale ; Docker relance le conteneur.
    os._exit(1)


def main() -> None:
    s = Settings()
    metrics.start(s.metrics_port)
    ensure_topics(s.kafka_bootstrap, s.kafka_partitions)
    spark = get_spark()
    writers = BatchWriters(s, sink.Sink(s))
    frames = build_frames(lambda topic: read_kafka(spark, s, topic), s)
    queries = start_queries(frames, writers, s, s.checkpoint_dir)
    print(f"[realtime] flux démarrés : {', '.join(queries)} (topics {', '.join(TOPICS)})", flush=True)

    signal.signal(signal.SIGTERM, lambda *_: (spark.stop(), os._exit(0)))
    tracker = metrics.ProgressTracker()
    while True:
        for name, q in queries.items():
            tracker.update(name, q)
            if not q.isActive:
                _fail(name, q)
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        os._exit(1)
