"""Lecture / écriture des tables du lake. Raw = Parquet brut ; les autres zones = Delta."""
from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException

from fragrancia_lake.config import lake_format, zone_path


def write_table(df: DataFrame, zone: str, name: str, mode: str = "overwrite") -> str:
    """Écrit une table Delta (une version de plus à chaque écriture : c'est ce qui permet le time travel)."""
    writer = df.write.format(lake_format()).mode(mode)
    if lake_format() == "delta" and mode == "overwrite":
        writer = writer.option("overwriteSchema", "true")
    elif lake_format() == "delta" and mode == "append":
        writer = writer.option("mergeSchema", "true")   # ex. nouvelle colonne _staged_at sur une table existante
    path = zone_path(zone, name)
    writer.save(path)
    return path


def read_table(spark: SparkSession, zone: str, name: str) -> DataFrame:
    return spark.read.format(lake_format()).load(zone_path(zone, name))


def table_exists(spark: SparkSession, zone: str, name: str) -> bool:
    try:
        read_table(spark, zone, name)
        return True
    except AnalysisException:
        return False


def table_version(spark: SparkSession, zone: str, name: str) -> int | None:
    """Numéro de la dernière version Delta (None hors Delta)."""
    if lake_format() != "delta":
        return None
    from delta.tables import DeltaTable

    history = DeltaTable.forPath(spark, zone_path(zone, name)).history(1)
    return int(history.collect()[0]["version"])


# ---- zone raw : append-only par jour d'ingestion, jamais modifiée après coup ----------------

def with_raw_metadata(df: DataFrame, source_system: str, source_object: str, ingestion_date: str) -> DataFrame:
    return (
        df.withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_source_system", F.lit(source_system))
        .withColumn("_source_object", F.lit(source_object))
        .withColumn("_ingestion_date", F.lit(ingestion_date))
    )


def write_raw(df: DataFrame, source_system: str, name: str, ingestion_date: str) -> str:
    """Écrit un jour d'ingestion. Rejouer le même jour remplace seulement ce jour (idempotent) ;
    les jours précédents ne sont jamais touchés (partitionOverwriteMode=dynamic)."""
    path = zone_path("raw", source_system, name)
    (
        with_raw_metadata(df, source_system, name, ingestion_date)
        .write.format("parquet").mode("overwrite").partitionBy("_ingestion_date").save(path)
    )
    return path


def read_raw_latest(spark: SparkSession, source_system: str, name: str) -> DataFrame | None:
    """Dernière extraction complète d'une source (les sources batch sont des instantanés complets).
    Renvoie None si la source n'a jamais produit de ligne : une table vide n'écrit aucun fichier Parquet."""
    try:
        df = spark.read.format("parquet").load(zone_path("raw", source_system, name))
    except AnalysisException:
        return None
    latest = df.agg(F.max("_ingestion_date")).collect()[0][0]
    return df.filter(F.col("_ingestion_date") == latest)
