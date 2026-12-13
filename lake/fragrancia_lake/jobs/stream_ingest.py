"""Streaming : Kafka -> raw (copie brute des messages) puis raw -> staging (parsé, validé, dédoublonné).

Garanties :
- Kafka -> raw : Spark note dans un checkpoint les offsets lus et écrit les fichiers avec un journal
  (_spark_metadata) : après une panne on repart au bon offset, et un lot rejoué n'écrit pas deux fois.
- raw -> staging : même principe (checkpoint). En plus, chaque événement a un event_id : un événement déjà
  présent en staging est ignoré. Livraison « au moins une fois » + dédoublonnage = chaque événement compté une
  seule fois (exactly-once effectif), même si Kafka ou Spark le livrent deux fois.
- Un message illisible ou invalide n'arrête pas le flux : il est écrit dans staging/_rejects/<nom>.
"""
from __future__ import annotations

import json
import os
import time

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.streaming import StreamingQuery

from fragrancia_lake import quality
from fragrancia_lake.config import zone_path
from fragrancia_lake.events import EVENT_SPECS, EventSpec, TOPIC_DELIVERY, TOPIC_STOCK
from fragrancia_lake.lakeio import read_table, table_exists, write_table

RAW_KAFKA_DDL = ("key string, value string, topic string, partition int, offset long, "
                 "kafka_timestamp timestamp, _ingested_at timestamp, _ingestion_date string")


def trigger_args() -> dict:
    """STREAM_TRIGGER=availableNow : traite ce qui est disponible puis s'arrête (tests, rattrapage)."""
    mode = os.getenv("STREAM_TRIGGER", "2 seconds")   # logistique : cible indicative p95 < 5 s (énoncé)
    return {"availableNow": True} if mode == "availableNow" else {"processingTime": mode}


# ---- 1. Kafka -> raw -------------------------------------------------------------------------

def kafka_to_raw_df(kafka_df: DataFrame) -> DataFrame:
    return kafka_df.select(
        F.col("key").cast("string").alias("key"), F.col("value").cast("string").alias("value"),
        "topic", "partition", "offset", F.col("timestamp").alias("kafka_timestamp"),
        F.current_timestamp().alias("_ingested_at"),
        F.date_format(F.current_timestamp(), "yyyy-MM-dd").alias("_ingestion_date"),
    )


def start_kafka_to_raw(spark: SparkSession) -> StreamingQuery:
    source = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", os.getenv("KAFKA_BOOTSTRAP", "kafka:9092"))
        .option("subscribe", f"{TOPIC_STOCK},{TOPIC_DELIVERY}")
        .option("startingOffsets", "earliest")
        .option("maxOffsetsPerTrigger", os.getenv("STREAM_MAX_OFFSETS", "5000"))
        .load()
    )
    return (
        kafka_to_raw_df(source).writeStream.format("parquet").outputMode("append")
        .partitionBy("topic", "_ingestion_date")
        .option("path", zone_path("raw", "kafka"))
        .option("checkpointLocation", zone_path("raw", "_checkpoints", "kafka_to_raw"))
        .trigger(**trigger_args()).start()
    )


# ---- 2. raw -> staging -----------------------------------------------------------------------

def parse_events(raw: DataFrame, spec: EventSpec) -> DataFrame:
    parsed = raw.select(
        F.from_json("value", spec.ddl).alias("e"), F.col("value").alias("raw_value"),
        F.col("partition").alias("_kafka_partition"), F.col("offset").alias("_kafka_offset"), "_ingested_at",
    ).select("e.*", "raw_value", "_kafka_partition", "_kafka_offset", "_ingested_at")
    return parsed.withColumn("event_time", F.to_timestamp("event_time"))   # date illisible -> nul -> rejetée


def process_events(spark: SparkSession, raw_batch: DataFrame, spec: EventSpec, save_report: bool = True) -> dict | None:
    """Traite un lot de messages d'un topic. Rejouable sans doublon. Renvoie le rapport qualité du lot.
    save_report=False : le rapport n'est pas écrit ici (le service streaming les regroupe, voir ReportBuffer)."""
    parsed = parse_events(raw_batch.filter(F.col("topic") == spec.topic), spec).cache()
    total = parsed.count()
    if total == 0:
        parsed.unpersist()
        return None

    with_id = parsed.filter(F.col("event_id").isNotNull())
    fresh = with_id.dropDuplicates(["event_id"])                       # doublons à l'intérieur du lot
    if table_exists(spark, "staging", spec.name):                      # déjà reçus lors d'un lot précédent
        fresh = fresh.join(read_table(spark, "staging", spec.name).select("event_id"), "event_id", "left_anti")
    fresh = fresh.cache()                                              # la table staging n'est lue qu'une fois
    duplicates = with_id.count() - fresh.count()
    candidates = fresh.unionByName(parsed.filter(F.col("event_id").isNull()))   # sans event_id : rejetés ci-dessous

    good, rejects, report = quality.check(candidates, spec.rules, f"staging.{spec.name}", "stream")
    # _staged_at : moment où l'événement devient utilisable en staging -> latence = _staged_at - event_time
    write_table(good.select(*spec.columns, "_kafka_partition", "_kafka_offset", "_ingested_at",
                            F.current_timestamp().alias("_staged_at")),
                "staging", spec.name, mode="append")
    if report["rejected_rows"]:
        write_table(rejects, "staging", f"_rejects/{spec.name}", mode="append")

    rules = json.loads(report["rules"])
    rules["duplicate:event_id (ignoré)"] = duplicates
    report.update(total_rows=total, rules=json.dumps(rules, ensure_ascii=False),
                  pass_rate=round(100.0 * (total - report["rejected_rows"] - duplicates) / total, 2),
                  action="invalides rejetées, doublons ignorés")
    if save_report:
        quality.save_report(spark, report)
    fresh.unpersist()
    parsed.unpersist()
    return {**report, "duplicates": duplicates}


class ReportBuffer:
    """Regroupe les rapports qualité du streaming : une écriture Delta par minute au lieu de deux par lot.
    Chaque écriture Delta sur MinIO coûte une à deux secondes : c'est autant de latence en moins.
    En cas d'arrêt brutal, seuls les rapports de la dernière minute sont perdus (les données, elles, sont écrites)."""

    def __init__(self, every_seconds: float):
        self.every, self.pending, self.last_flush = every_seconds, [], time.monotonic()

    def add(self, spark: SparkSession, report: dict) -> None:
        self.pending.append({k: v for k, v in report.items() if k != "duplicates"})
        if time.monotonic() - self.last_flush >= self.every:
            self.flush(spark)

    def flush(self, spark: SparkSession) -> None:
        if self.pending:
            quality.save_reports(spark, self.pending)
            self.pending = []
        self.last_flush = time.monotonic()


def raw_sink_ready(spark: SparkSession) -> bool:
    """Vrai dès que Kafka -> raw a VALIDÉ au moins un lot : un fichier de lot (0, 1, ... ou N.compact) existe
    dans son journal raw/kafka/_spark_metadata. Le dossier seul ne suffit pas : Spark le crée dès le lancement
    du flux, avant tout lot.

    raw -> staging ne doit démarrer qu'à ce moment-là. Lancée plus tôt, la lecture en continu se fige sur un état
    où raw/kafka ne contient encore aucun lot validé, et ses lots suivants lisent 0 ligne ou en ratent
    (constaté : un paquet entier jamais passé en staging). Ensuite, elle ne lit que les fichiers validés, dans
    l'ordre : rien de perdu ni de lu à moitié."""
    jvm = spark.sparkContext._jvm
    log_dir = jvm.org.apache.hadoop.fs.Path(zone_path("raw", "kafka", "_spark_metadata"))
    fs = log_dir.getFileSystem(spark.sparkContext._jsc.hadoopConfiguration())
    if not fs.exists(log_dir):
        return False
    for status in fs.listStatus(log_dir):
        name = status.getPath().getName()
        if name.isdigit() or name.endswith(".compact"):
            return True
    return False


def start_raw_to_staging(spark: SparkSession) -> StreamingQuery:
    """À appeler seulement quand raw_sink_ready() est vrai."""
    raw = (spark.readStream.schema(RAW_KAFKA_DDL).format("parquet")
           .option("maxFilesPerTrigger", os.getenv("STREAM_MAX_FILES", "50")).load(zone_path("raw", "kafka")))

    reports = ReportBuffer(float(os.getenv("QUALITY_REPORT_EVERY_SECONDS", "60")))

    def handle(batch: DataFrame, batch_id: int) -> None:
        for spec in EVENT_SPECS.values():
            report = process_events(batch.sparkSession, batch, spec, save_report=False)
            if report:
                reports.add(batch.sparkSession, report)
                print(f"  [lot {batch_id}] {spec.name} : {report['total_rows']} reçus, "
                      f"{report['rejected_rows']} rejetés, {report['duplicates']} doublons ignorés")

    return (raw.writeStream.foreachBatch(handle)
            .option("checkpointLocation", zone_path("raw", "_checkpoints", "raw_to_staging"))
            .trigger(**trigger_args()).start())
