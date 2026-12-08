"""Contrôle du flux (démo de panne) : combien de messages dans le raw, combien d'événements en staging, y a-t-il des doublons ?
Usage : python -m fragrancia_lake.jobs.stream_check
Avant/après un arrêt brutal du service streaming : « doublons » doit rester à 0 et « manquants » doit tomber à 0.
"""
from __future__ import annotations

import os

from pyspark.sql import functions as F

from fragrancia_lake.config import zone_path
from fragrancia_lake.events import EVENT_SPECS
from fragrancia_lake.jobs.live import current_latency
from fragrancia_lake.lakeio import read_table, table_exists
from fragrancia_lake.spark import get_spark


def main() -> None:
    spark = get_spark("fragrancia-stream-check")
    raw = spark.read.parquet(zone_path("raw", "kafka"))
    print(f"{'topic':32} {'raw':>8} {'staging':>8} {'rejetés':>8} {'doublons':>9} {'manquants':>10}")
    for spec in EVENT_SPECS.values():
        n_raw = raw.filter(F.col("topic") == spec.topic).count()
        staged = read_table(spark, "staging", spec.name) if table_exists(spark, "staging", spec.name) else None
        rejected = read_table(spark, "staging", f"_rejects/{spec.name}").count() if table_exists(spark, "staging", f"_rejects/{spec.name}") else 0
        n_stg = staged.count() if staged is not None else 0
        dup = (n_stg - staged.select("event_id").distinct().count()) if staged is not None else 0
        # Les doublons Kafka envoyés exprès (scénario dirty) comptent dans raw mais pas en staging : voir quality_runs.
        print(f"{spec.topic:32} {n_raw:>8} {n_stg:>8} {rejected:>8} {dup:>9} {max(n_raw - n_stg - rejected, 0):>10}")
    print("\n« manquants » inclut les doublons ignorés : voir le rapport qualité (règle duplicate:event_id) pour le détail.")
    lat = current_latency(spark, minutes=int(os.getenv("LATENCY_MINUTES", "10")))
    if lat:
        print(f"\nLatence événement -> écran (mouvements de stock, 10 dernières minutes, {lat['events']} mouvements) :")
        print(f"  jusqu'au staging : p95 {lat['p95_to_staging_s']:.2f} s")
        print(f"  jusqu'à l'écran  : p50 {lat['p50_s']:.2f} s   p95 {lat['p95_s']:.2f} s   max {lat['max_s']:.2f} s"
              f"   (cible indicative de l'énoncé : p95 < 5 s)")
    else:
        print("\nLatence : aucun mouvement de stock reçu ces 10 dernières minutes (publier des événements puis relancer).")
    spark.stop()


if __name__ == "__main__":
    main()
