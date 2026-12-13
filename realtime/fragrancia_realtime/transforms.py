"""Transformations Spark du temps réel. Fonctions pures sur des DataFrames : les mêmes servent au flux Kafka
et aux tests (flux de fichiers JSON), seule la source change.

Chaîne commune à chaque flux :
  lecture -> parse JSON -> contrôle de validité -> watermark -> dédoublonnage par event_id -> fenêtre -> agrégat

  * watermark          : retard maximum accepté pour un événement (30 s). Plus vieux : ignoré et compté.
  * dédoublonnage      : un event_id déjà vu (renvoi du relais, rejeu Kafka) n'est compté qu'une fois. L'état
                         nécessaire est gardé par Spark et sauvegardé dans le checkpoint, puis oublié après le
                         watermark (état borné).
  * fenêtre + agrégat  : l'état de chaque fenêtre ouverte est aussi dans le checkpoint : après un arrêt brutal,
                         Spark repart du dernier lot validé, sans perte ni double comptage.
"""
from __future__ import annotations

from functools import reduce

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

from fragrancia_realtime.events import DDL, REQUIRED, TOPIC_CARTS, TOPIC_ORDERS, TOPIC_STOCK, TYPES

EVENT_TS = "event_ts"


def parse(raw: DataFrame, topic: str) -> DataFrame:
    """raw : colonnes value (texte), et si elles existent topic, partition, offset, timestamp (source Kafka).
    Renvoie les champs de l'événement + event_ts (horodatage) + valid / reason (contrôle du contrat)."""
    cols = set(raw.columns)
    parsed = raw.select(
        F.col("value").cast("string").alias("raw_value"),
        (F.col("topic") if "topic" in cols else F.lit(topic)).alias("kafka_topic"),
        (F.col("partition") if "partition" in cols else F.lit(None).cast("int")).alias("kafka_partition"),
        (F.col("offset") if "offset" in cols else F.lit(None).cast("long")).alias("kafka_offset"),
        F.from_json(F.col("value").cast("string"), DDL[topic]).alias("e"),
    ).select("raw_value", "kafka_topic", "kafka_partition", "kafka_offset", "e.*")
    parsed = parsed.withColumn(EVENT_TS, F.to_timestamp("event_time"))
    return parsed.withColumn("reason", _reason(topic)).withColumn("valid", F.col("reason").isNull())


def _reason(topic: str) -> Column:
    """Première règle violée (texte), ou null si l'événement respecte le contrat."""
    checks = [(F.col(c).isNull(), f"champ manquant ou invalide : {c}") for c in REQUIRED[topic]]
    checks.append((F.col(EVENT_TS).isNull(), "event_time illisible"))
    checks.append((~F.col("event_type").isin(*TYPES[topic]), "event_type inconnu"))
    # Mêmes règles que les CHECK du schéma realtime : un message qui les viole est refusé ici, au lieu de faire
    # échouer l'écriture en base (ce qui arrêterait le flux à chaque redémarrage).
    if topic == TOPIC_ORDERS:
        checks.append((F.col("order_id") <= 0, "order_id invalide"))
        checks.append((F.col("total_cents") < 0, "total_cents négatif"))
    if topic == TOPIC_STOCK:
        checks.append((F.col("product_id") <= 0, "product_id invalide"))
        checks.append((F.col("warehouse_id") <= 0, "warehouse_id invalide"))
        checks.append((F.abs("quantity_delta") > 100_000, "quantity_delta hors bornes"))
        checks.append((F.coalesce(F.col("quantity_after"), F.lit(0)) < 0, "quantity_after négative"))
    if topic == TOPIC_CARTS:
        checks.append((F.coalesce(F.col("quantity"), F.lit(0)) < 0, "quantity négative"))
        checks.append((F.coalesce(F.col("unit_price_cents"), F.lit(0)) < 0, "unit_price_cents négatif"))
    # JSON illisible : from_json renvoie une ligne entièrement nulle -> c'est la première cause affichée.
    checks.insert(0, (F.col("event_id").isNull() & F.col("event_type").isNull(), "JSON illisible"))
    return reduce(lambda acc, chk: acc.when(chk[0], F.lit(chk[1])), checks[1:],
                  F.when(checks[0][0], F.lit(checks[0][1]))).otherwise(F.lit(None).cast("string"))


def deduplicated(events: DataFrame, watermark: str) -> DataFrame:
    """Événements valides, watermark posé, chaque event_id gardé une seule fois."""
    return (events.where("valid")
            .withWatermark(EVENT_TS, watermark)
            .dropDuplicatesWithinWatermark(["event_id"]))


def _count(event_type: str) -> Column:
    return F.sum(F.when(F.col("event_type") == event_type, 1).otherwise(0))


def order_metrics(events: DataFrame, window: str, watermark: str) -> DataFrame:
    """Commandes par fenêtre fixe (1 min) : créées, payées, paiements refusés, annulées, chiffre d'affaires."""
    return (deduplicated(events, watermark)
            .groupBy(F.window(EVENT_TS, window).alias("w"))
            .agg(_count("ORDER_CREATED").alias("orders_created"),
                 _count("ORDER_PAID").alias("orders_paid"),
                 _count("ORDER_PAYMENT_FAILED").alias("payment_failed"),
                 _count("ORDER_CANCELLED").alias("orders_cancelled"),
                 F.sum(F.when(F.col("event_type") == "ORDER_PAID", F.col("total_cents")).otherwise(0))
                  .alias("revenue_cents"),
                 F.max(EVENT_TS).alias("last_event_time"))
            .select(F.col("w.start").alias("window_start"), F.col("w.end").alias("window_end"),
                    "orders_created", "orders_paid", "payment_failed", "orders_cancelled",
                    "revenue_cents", "last_event_time"))


def stock_velocity(events: DataFrame, window: str, slide: str, watermark: str) -> DataFrame:
    """Par produit, fenêtre glissante (1 min, pas de 10 s) : unités sorties (réservées - rendues) et dernier
    stock connu. Seuls les événements du service Stock portent quantity_after (le stock restant)."""
    out_units = (F.when(F.col("event_type") == "RESERVED", -F.col("quantity_delta"))
                 .when(F.col("event_type") == "RELEASED", -F.col("quantity_delta"))
                 .otherwise(0))
    return (deduplicated(events.where(F.col("quantity_after").isNotNull()), watermark)
            .groupBy(F.window(EVENT_TS, window, slide).alias("w"), "product_id")
            .agg(F.max_by("warehouse_id", EVENT_TS).alias("warehouse_id"),
                 F.greatest(F.sum(out_units), F.lit(0)).cast("int").alias("units_out"),
                 F.max_by("quantity_after", EVENT_TS).alias("quantity_after"),
                 F.max(EVENT_TS).alias("last_event_time"))
            .select("product_id", F.col("w.start").alias("window_start"), F.col("w.end").alias("window_end"),
                    "warehouse_id", "units_out", "quantity_after", "last_event_time"))


def cart_sessions(events: DataFrame, gap: str, watermark: str) -> DataFrame:
    """Une ligne par session de navigation terminée (fenêtre de session : `gap` sans activité la referme).
    Mode append : la session n'est écrite qu'une fois close, c'est-à-dire quand on sait si le panier est abandonné."""
    added = F.col("event_type") == "CART_ITEM_ADDED"
    qty = F.coalesce(F.col("quantity"), F.lit(1))
    return (deduplicated(events, watermark)
            .groupBy(F.session_window(EVENT_TS, gap).alias("s"), "session_id")
            .agg(F.max("customer_id").alias("customer_id"),
                 F.sum(F.when(added, qty).otherwise(0)).cast("int").alias("items_added"),
                 F.sum(F.when(added, qty * F.coalesce(F.col("unit_price_cents"), F.lit(0))).otherwise(0))
                  .alias("cart_value_cents"),
                 F.max(F.when(F.col("event_type") == "CHECKOUT_COMPLETED", 1).otherwise(0)).alias("checkout"))
            .select("session_id", F.col("s.start").alias("session_start"), F.col("s.end").alias("session_end"),
                    "customer_id", "items_added", "cart_value_cents",
                    (F.col("checkout") == 1).alias("checked_out"),
                    ((F.col("items_added") > 0) & (F.col("checkout") == 0)).alias("abandoned")))


def rejected(events: DataFrame) -> DataFrame:
    return events.where(~F.col("valid")).select(
        "kafka_topic", "reason", "raw_value", "kafka_partition", "kafka_offset")


__all__ = ["parse", "deduplicated", "order_metrics", "stock_velocity", "cart_sessions", "rejected",
           "TOPIC_ORDERS", "TOPIC_STOCK", "TOPIC_CARTS", "EVENT_TS"]
