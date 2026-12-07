"""Catalogue de données : pour chaque jeu de données, d'où il vient, qui en est responsable, quand
il a été mis à jour. Table append-only (historique des mises à jour) : le dernier état d'un jeu est sa
ligne la plus récente. Le lignage (upstream) permet de remonter jusqu'à la source."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession

from fragrancia_lake.config import lake_format, zone_path
from fragrancia_lake.lakeio import table_version, write_table

CATALOG_TABLE = "governance/catalog"

CATALOG_DDL = (
    "dataset string, zone string, path string, format string, source_system string, upstream string, "
    "owner string, description string, contains_pii boolean, row_count long, columns string, "
    "delta_version long, updated_at timestamp, run_id string"
)


def register(spark: SparkSession, *, dataset: str, zone: str, table: str, df: DataFrame, source_system: str,
             upstream: list[str], owner: str, description: str, run_id: str,
             contains_pii: bool = False, fmt: str | None = None) -> None:
    columns = [{"name": f.name, "type": f.dataType.simpleString()} for f in df.schema.fields]
    entry = {
        "dataset": dataset,
        "zone": zone,
        "path": zone_path(zone, table),
        "format": fmt or lake_format(),
        "source_system": source_system,
        "upstream": json.dumps(upstream),
        "owner": owner,
        "description": description,
        "contains_pii": contains_pii,
        "row_count": df.count(),
        "columns": json.dumps(columns, ensure_ascii=False),
        "delta_version": table_version(spark, zone, table) if (fmt or lake_format()) == "delta" else None,
        "updated_at": datetime.now(timezone.utc),
        "run_id": run_id,
    }
    write_table(spark.createDataFrame([entry], schema=CATALOG_DDL), "consumption", CATALOG_TABLE, mode="append")
