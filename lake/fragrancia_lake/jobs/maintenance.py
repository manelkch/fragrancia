"""Entretien des tables Delta : compaction (OPTIMIZE) puis nettoyage des anciens fichiers (VACUUM).

Pourquoi : le streaming ajoute un petit fichier par lot (toutes les 2 s) et la table live est réécrite toutes les
5 s. Sans entretien, les tables accumulent des milliers de petits fichiers : lectures de plus en plus lentes et
stockage qui gonfle (énoncé, rôle analyste : « éviter les milliers de petits fichiers »).

- OPTIMIZE regroupe les petits fichiers de la version actuelle en quelques gros fichiers (nouvelle version Delta,
  les données ne changent pas).
- VACUUM supprime les fichiers qui ne servent plus à aucune version de moins de RETENTION heures.
  Conséquence : le retour arrière (time travel) reste possible sur cette durée (7 jours par défaut), pas au-delà.

Usage : docker compose --profile lake run --rm lake-batch python -m fragrancia_lake.jobs.maintenance
Sans risque pendant que le streaming tourne : Delta gère les écritures concurrentes ; une table en cours de
réécriture est simplement passée et traitée au prochain entretien.
"""
from __future__ import annotations

import os

from pyspark.sql import SparkSession

from fragrancia_lake.config import lake_format, zone_path
from fragrancia_lake.spark import get_spark

DELTA_ZONES = ("staging", "curated", "consumption")   # raw est en Parquet brut, append-only : pas concerné


def _fs(spark: SparkSession, path: str):
    jvm = spark.sparkContext._jvm
    hpath = jvm.org.apache.hadoop.fs.Path(path)
    return hpath, hpath.getFileSystem(spark.sparkContext._jsc.hadoopConfiguration())


def find_delta_tables(spark: SparkSession, zones=DELTA_ZONES, max_depth: int = 4) -> list[tuple[str, str]]:
    """Toutes les tables Delta des zones : un dossier qui contient _delta_log est une table (on n'y descend pas)."""
    found: list[tuple[str, str]] = []

    def walk(zone: str, rel: str, depth: int) -> None:
        path = zone_path(zone, rel) if rel else zone_path(zone, "")
        hpath, fs = _fs(spark, path)
        if not fs.exists(hpath):
            return
        children = [s for s in fs.listStatus(hpath) if s.isDirectory()]
        names = {c.getPath().getName() for c in children}
        if "_delta_log" in names:
            found.append((zone, rel))
            return
        if depth >= max_depth:
            return
        for c in children:
            name = c.getPath().getName()
            if not name.startswith((".", "_delta")):
                walk(zone, f"{rel}/{name}" if rel else name, depth + 1)

    for zone in zones:
        walk(zone, "", 0)
    return sorted(found)


def maintain(spark: SparkSession, retention_hours: int) -> list[dict]:
    from delta.tables import DeltaTable

    report = []
    for zone, name in find_delta_tables(spark):
        path = zone_path(zone, name)
        row = {"table": f"{zone}/{name}"}
        try:
            table = DeltaTable.forPath(spark, path)
            before = table.detail().select("numFiles", "sizeInBytes").first()
            row["files_before"] = before["numFiles"]
            if before["numFiles"] > 1:
                table.optimize().executeCompaction()
            table.vacuum(retention_hours)
            row["files_after"] = DeltaTable.forPath(spark, path).detail().select("numFiles").first()["numFiles"]
            row["status"] = "OK"
        except Exception as exc:   # écriture concurrente (table live), table vide… : on passe, prochain entretien
            row["status"] = f"passée ({type(exc).__name__})"
        report.append(row)
    return report


def main() -> None:
    if lake_format() != "delta":
        print("Entretien inutile : le lake n'est pas en Delta (mode test Parquet).")
        return
    retention = int(os.getenv("MAINTENANCE_RETENTION_HOURS", "168"))
    spark = get_spark("fragrancia-lake-maintenance")
    report = maintain(spark, retention)
    print(f"\nEntretien Delta (VACUUM : fichiers de plus de {retention} h supprimés, retour arrière possible sur cette durée)")
    print(f"  {'table':52} {'fichiers avant':>14} {'après':>8}  état")
    for r in report:
        print(f"  {r['table']:52} {r.get('files_before', '-'):>14} {r.get('files_after', '-'):>8}  {r['status']}")
    spark.stop()


if __name__ == "__main__":
    main()
