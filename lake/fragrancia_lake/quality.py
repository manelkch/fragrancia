"""Contrôles qualité automatiques : pas de valeur vide, pas de doublon, valeurs normales.
Les lignes en erreur sont mises de côté (staging/_rejects) avec la liste des règles violées."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType

from fragrancia_lake.lakeio import write_table


@dataclass(frozen=True)
class Rule:
    kind: str                      # not_null | unique | range | in_set
    column: str
    low: float | None = None
    high: float | None = None
    values: tuple = ()

    @property
    def name(self) -> str:
        return f"{self.kind}:{self.column}"


def not_null(column: str) -> Rule:
    return Rule("not_null", column)


def unique(column: str) -> Rule:
    return Rule("unique", column)


def between(column: str, low: float, high: float) -> Rule:
    return Rule("range", column, low=low, high=high)


def one_of(column: str, values: tuple) -> Rule:
    return Rule("in_set", column, values=tuple(values))


def _violation(df: DataFrame, rule: Rule):
    c = F.col(rule.column)
    if rule.kind == "not_null":
        empty = c.isNull()
        if isinstance(df.schema[rule.column].dataType, StringType):
            empty = empty | (F.trim(c) == "")
        return empty
    if rule.kind == "range":
        return c.isNotNull() & ~c.between(rule.low, rule.high)
    if rule.kind == "in_set":
        return c.isNotNull() & ~c.isin(*rule.values)
    if rule.kind == "unique":
        # On garde la première occurrence, les suivantes sont des doublons.
        rank = F.row_number().over(Window.partitionBy(c).orderBy(F.monotonically_increasing_id()))
        return c.isNotNull() & (rank > 1)
    raise ValueError(f"Règle inconnue : {rule.kind}")


def check(df: DataFrame, rules: list[Rule], dataset: str, run_id: str) -> tuple[DataFrame, DataFrame, dict]:
    """Renvoie (lignes valides, lignes rejetées, rapport). Une ligne rejetée garde toutes ses colonnes."""
    flags = [F.when(_violation(df, r), F.lit(r.name)) for r in rules]
    flagged = df.withColumn("_dq_errors", F.filter(F.array(*flags), lambda x: x.isNotNull())).cache()

    bad = flagged.filter(F.size("_dq_errors") > 0)
    good = flagged.filter(F.size("_dq_errors") == 0).drop("_dq_errors")
    rejects = (
        bad.withColumn("_dq_errors", F.concat_ws(",", "_dq_errors"))
        .withColumn("_dq_dataset", F.lit(dataset))
        .withColumn("_dq_run_id", F.lit(run_id))
        .withColumn("_dq_rejected_at", F.current_timestamp())
    )
    total = flagged.count()
    rejected = bad.count()
    per_rule = {
        row["rule"]: row["n"]
        for row in bad.select(F.explode("_dq_errors").alias("rule")).groupBy("rule").agg(F.count("*").alias("n")).collect()
    }
    report = {
        "run_id": run_id,
        "dataset": dataset,
        "zone": "staging",
        "total_rows": total,
        "rejected_rows": rejected,
        "pass_rate": round(100.0 * (total - rejected) / total, 2) if total else 100.0,
        "rules": json.dumps({r.name: per_rule.get(r.name, 0) for r in rules}, ensure_ascii=False),
        "action": "rejected",
        "checked_at": datetime.now(timezone.utc),
    }
    return good, rejects, report


REPORT_DDL = (
    "run_id string, dataset string, zone string, total_rows long, rejected_rows long, "
    "pass_rate double, rules string, action string, checked_at timestamp"
)


def save_report(spark: SparkSession, report: dict) -> None:
    save_reports(spark, [report])


def save_reports(spark: SparkSession, reports: list[dict]) -> None:
    df = spark.createDataFrame(reports, schema=REPORT_DDL)
    write_table(df, "consumption", "governance/quality_runs", mode="append")
