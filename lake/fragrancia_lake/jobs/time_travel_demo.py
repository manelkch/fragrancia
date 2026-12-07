"""Démo soutenance : retour à une version plus ancienne d'une table Delta.

Scénario : une mauvaise mise à jour casse le taux de remplissage des entrepôts ; on lit l'ancienne version
(VERSION AS OF), puis on restaure la table (RESTORE). Nécessite LAKE_FORMAT=delta.
Usage : python -m fragrancia_lake.jobs.time_travel_demo
"""
from __future__ import annotations

from delta.tables import DeltaTable

from fragrancia_lake.config import zone_path
from fragrancia_lake.spark import get_spark

TABLE = "warehouse_fill_rate"


def show(title: str, df) -> None:
    print(f"\n=== {title}")
    df.select("warehouse_name", "units_in_stock", "capacity_units", "fill_rate_pct", "status").show(truncate=False)


def main() -> None:
    spark = get_spark("fragrancia-time-travel")
    path = zone_path("consumption", TABLE)
    table = DeltaTable.forPath(spark, path)

    print("=== Historique des versions")
    table.history().select("version", "timestamp", "operation").show(truncate=False)
    good_version = table.history(1).collect()[0]["version"]
    show(f"Version {good_version} (saine)", spark.read.format("delta").load(path))

    # Mauvaise mise à jour : on met toutes les capacités à 1000 (les taux explosent).
    table.update(set={"capacity_units": "1000", "fill_rate_pct": "round(100.0 * units_in_stock / 1000, 1)",
                      "alert": "true", "status": "'saturation proche'"})
    show("Après la mauvaise mise à jour (nouvelle version)", spark.read.format("delta").load(path))

    show(f"Lecture de l'ancienne version {good_version} (time travel)",
         spark.read.format("delta").option("versionAsOf", good_version).load(path))

    table.restoreToVersion(good_version)
    show(f"Après RESTORE vers la version {good_version}", spark.read.format("delta").load(path))
    table.history().select("version", "operation").show(truncate=False)
    spark.stop()


if __name__ == "__main__":
    main()
