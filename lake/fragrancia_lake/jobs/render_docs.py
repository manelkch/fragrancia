"""Génère le catalogue de données et le rapport qualité en Markdown à partir des tables de gouvernance."""
from __future__ import annotations

import json
import os
from pathlib import Path

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F

from fragrancia_lake.catalog import CATALOG_TABLE
from fragrancia_lake.lakeio import read_table, table_exists

ZONE_ORDER = {"raw": 0, "staging": 1, "curated": 2, "consumption": 3}


def _latest(df, key: str, order: str):
    w = Window.partitionBy(key).orderBy(F.col(order).desc())
    return df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")


def render_catalog(spark: SparkSession) -> str:
    rows = _latest(read_table(spark, "consumption", CATALOG_TABLE), "dataset", "updated_at").collect()
    rows.sort(key=lambda r: (ZONE_ORDER[r["zone"]], r["dataset"]))
    out = ["# Catalogue de données Fragrancia", "",
           "Généré automatiquement par le pipeline (`render_docs.py`). Ne pas modifier à la main.", "",
           "| Jeu de données | Zone | Format | Source / amont | Responsable | Lignes | Version Delta | Mis à jour (UTC) | Données perso |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        upstream = ", ".join(json.loads(r["upstream"]))
        version = "" if r["delta_version"] is None else r["delta_version"]
        out.append(f"| `{r['dataset']}` | {r['zone']} | {r['format']} | {upstream} | {r['owner']} | {r['row_count']} "
                   f"| {version} | {r['updated_at']:%Y-%m-%d %H:%M} | {'oui' if r['contains_pii'] else 'non'} |")
    out += ["", "## Colonnes par jeu de données", ""]
    for r in rows:
        if r["zone"] == "raw":
            continue
        cols = ", ".join(f"`{c['name']}` ({c['type']})" for c in json.loads(r["columns"]))
        out += [f"**`{r['dataset']}`** — {r['description']}", "", cols, ""]
    return "\n".join(out)


def render_quality(spark: SparkSession) -> str:
    runs = read_table(spark, "consumption", "governance/quality_runs")
    last_run = runs.orderBy(F.col("checked_at").desc()).first()["run_id"]
    rows = runs.filter(F.col("run_id") == last_run).orderBy("zone", "dataset").collect()
    out = ["# Rapport qualité des données", "", f"Dernière exécution : `{last_run}`. Généré automatiquement.", "",
           "Règles : pas de valeur vide, pas de doublon, valeurs dans les bornes prévues. En staging, une ligne "
           "qui viole une règle est écartée dans `staging/_rejects/<jeu>` (avec la liste des règles violées). "
           "En curated, les incohérences entre domaines sont signalées sans supprimer la ligne.", "",
           "| Jeu de données | Lignes contrôlées | Rejetées / signalées | Taux de réussite | Action | Détail par règle (lignes en erreur) |",
           "|---|---|---|---|---|---|"]
    for r in rows:
        failing = {k: v for k, v in json.loads(r["rules"]).items() if v}
        detail = ", ".join(f"`{k}` : {v}" for k, v in failing.items()) or "aucune erreur"
        out.append(f"| `{r['dataset']}` | {r['total_rows']} | {r['rejected_rows']} | {r['pass_rate']} % | {r['action']} | {detail} |")
    return "\n".join(out)


def run(spark: SparkSession) -> None:
    out_dir = Path(os.getenv("DOCS_OUT_DIR", "/out/docs/lake"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "data_catalog.md").write_text(render_catalog(spark), encoding="utf-8")
    if table_exists(spark, "consumption", "governance/quality_runs"):
        (out_dir / "quality_report.md").write_text(render_quality(spark), encoding="utf-8")
    print(f"  docs écrites dans {out_dir}")
