"""Indicateurs « live » : taux de remplissage des entrepôts = dernier état connu (batch) + mouvements reçus par Kafka.

Le batch donne une photo du stock à un instant T (snapshot). Les événements de stock reçus après T (réceptions,
expéditions, ajustements) la font évoluer. Alerte au-dessus de 90 % (énoncé, onglet Logistique).
"""
from __future__ import annotations

from datetime import datetime

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException

from fragrancia_lake import catalog
from fragrancia_lake.config import zone_path
from fragrancia_lake.datasets import OWNERS
from fragrancia_lake.jobs.consumption import SATURATION_THRESHOLD_PCT
from fragrancia_lake.lakeio import read_table, table_exists, write_table


def build_fill_rate_live(stock_levels: DataFrame, stock_events: DataFrame | None, snapshot_ts: datetime) -> DataFrame:
    base = stock_levels.groupBy("warehouse_id", "warehouse_name", "capacity_units").agg(
        F.sum("quantity").alias("units_snapshot"))
    if stock_events is None:
        live = (base.withColumn("units_delta", F.lit(0).cast("long")).withColumn("events_applied", F.lit(0).cast("long"))
                .withColumn("last_event_time", F.lit(None).cast("timestamp")))
    else:
        moves = (stock_events.filter(F.col("event_time") > F.lit(snapshot_ts))
                 .groupBy("warehouse_id").agg(F.sum("quantity_delta").alias("units_delta"),
                                              F.count("*").alias("events_applied"),
                                              F.max("event_time").alias("last_event_time")))
        live = base.join(moves, "warehouse_id", "left").fillna({"units_delta": 0, "events_applied": 0})
    live = live.withColumn("units_in_stock", F.greatest(F.col("units_snapshot") + F.col("units_delta"), F.lit(0)))
    return (
        live.withColumn("fill_rate_pct", F.round(100.0 * F.col("units_in_stock") / F.col("capacity_units"), 1))
        .withColumn("alert", F.col("fill_rate_pct") > SATURATION_THRESHOLD_PCT)
        .withColumn("status", F.when(F.col("alert"), "saturation proche").otherwise("normal"))
        .withColumn("snapshot_at", F.lit(snapshot_ts).cast("timestamp")).withColumn("computed_at", F.current_timestamp())
        .orderBy("warehouse_id")
    )


def build_deliveries_latest(delivery_events: DataFrame) -> DataFrame:
    w = Window.partitionBy("order_id").orderBy(F.col("event_time").desc(), F.col("event_id").desc())
    return (delivery_events.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")
            .select("order_id", "warehouse_id", F.col("status").alias("delivery_status"),
                    F.col("event_time").alias("status_time")))


def _register_all(spark: SparkSession, run_id: str) -> None:
    try:
        raw_kafka = spark.read.parquet(zone_path("raw", "kafka"))
        catalog.register(spark, dataset="raw.kafka.events", zone="raw", table="kafka", df=raw_kafka, source_system="kafka",
                         upstream=["kafka:fragrancia.stock-events", "kafka:fragrancia.delivery-events"],
                         owner=OWNERS["inventory"], description="Messages Kafka bruts (valeur JSON, partition, offset)",
                         run_id=run_id, fmt="parquet")
    except AnalysisException:
        pass
    for zone, table, upstream, desc in [
        ("staging", "stock_events", ["raw.kafka.events"], "Mouvements de stock validés et dédoublonnés"),
        ("staging", "delivery_events", ["raw.kafka.events"], "Événements de livraison validés et dédoublonnés"),
        ("curated", "deliveries_latest", ["staging.delivery_events"], "Dernier statut de livraison par commande"),
        ("consumption", "warehouse_fill_rate_live", ["curated.stock_levels", "staging.stock_events"],
         "Taux de remplissage en quasi temps réel, alerte au-dessus de 90 %"),
        ("consumption", "alerts_current", ["consumption.warehouse_fill_rate_live"], "Entrepôts actuellement en alerte"),
    ]:
        if table_exists(spark, zone, table):
            catalog.register(spark, dataset=f"{zone}.{table}", zone=zone, table=table, df=read_table(spark, zone, table),
                             source_system="kafka" if zone == "staging" else "lake", upstream=upstream,
                             owner=OWNERS["inventory"], description=desc, run_id=run_id)


def run(spark: SparkSession, run_id: str, register_catalog: bool = True) -> bool:
    """Recalcule les tables live. Renvoie False si le batch n'a pas encore produit de snapshot de stock."""
    if not (table_exists(spark, "curated", "stock_levels") and table_exists(spark, "staging", "stock")):
        print("  live : pas encore de snapshot de stock (lancer d'abord le batch)")
        return False
    snapshot_ts = read_table(spark, "staging", "stock").agg(F.max("_ingested_at")).first()[0]
    events = read_table(spark, "staging", "stock_events") if table_exists(spark, "staging", "stock_events") else None

    live = build_fill_rate_live(read_table(spark, "curated", "stock_levels"), events, snapshot_ts)
    write_table(live, "consumption", "warehouse_fill_rate_live")
    # Alertes en cours ; l'historique des alertes se lit dans les versions Delta (time travel).
    write_table(read_table(spark, "consumption", "warehouse_fill_rate_live").filter("alert"), "consumption", "alerts_current")
    if table_exists(spark, "staging", "delivery_events"):
        write_table(build_deliveries_latest(read_table(spark, "staging", "delivery_events")), "curated", "deliveries_latest")
    if register_catalog:
        _register_all(spark, run_id)
    return True
