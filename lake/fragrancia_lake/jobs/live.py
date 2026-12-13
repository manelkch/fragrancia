"""Indicateurs « live » : taux de remplissage des entrepôts = dernier état connu (batch) + mouvements reçus par Kafka.

Le batch donne une photo du stock à un instant T (snapshot). Les événements de stock reçus après T (réceptions,
expéditions, ajustements) la font évoluer. Alerte au-dessus de 90 % (énoncé, onglet Logistique).

Calcul incrémental (latence) : la photo et les totaux par entrepôt restent en mémoire (LiveState). À chaque mise à
jour, seuls les mouvements arrivés en staging depuis la précédente sont lus et ajoutés. Rien n'est recalculé tant
qu'aucun mouvement n'arrive. La photo est relue seulement quand le batch en a pris une nouvelle.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.utils import AnalysisException

from fragrancia_lake import catalog
from fragrancia_lake.config import zone_path
from fragrancia_lake.datasets import OWNERS
from fragrancia_lake.jobs.consumption import SATURATION_THRESHOLD_PCT
from fragrancia_lake.lakeio import read_table, table_exists, write_table

LATENCY_TABLE = "monitoring/stream_latency_events"
SNAPSHOT_CHECK_SECONDS = 60      # le batch a-t-il repris une photo du stock ?
DELIVERIES_EVERY_SECONDS = 30    # dernier statut des livraisons : pas besoin d'aller plus vite

LIVE_DDL = ("warehouse_id int, warehouse_name string, capacity_units int, units_snapshot long, units_delta long, "
            "events_applied long, last_event_time timestamp, units_in_stock long, fill_rate_pct double, "
            "alert boolean, status string, snapshot_at timestamp, computed_at timestamp")


# ---- Taux de remplissage --------------------------------------------------------------------------------

@dataclass
class Moves:
    units: int = 0
    events: int = 0
    last_event_time: datetime | None = None

    def add(self, units: int, events: int, last_event_time: datetime | None) -> None:
        self.units += units
        self.events += events
        if last_event_time and (self.last_event_time is None or last_event_time > self.last_event_time):
            self.last_event_time = last_event_time


def fill_rate_rows(base: dict[int, tuple[str, int, int]], moves: dict[int, Moves], snapshot_ts: datetime,
                   computed_at: datetime) -> list[tuple]:
    """base : entrepôt -> (nom, capacité, unités de la photo) ; moves : mouvements reçus depuis la photo."""
    rows = []
    for wid in sorted(base):
        name, capacity, units_snapshot = base[wid]
        m = moves.get(wid, Moves())
        in_stock = max(units_snapshot + m.units, 0)
        rate = round(100.0 * in_stock / capacity, 1)
        alert = rate > SATURATION_THRESHOLD_PCT
        rows.append((wid, name, capacity, units_snapshot, m.units, m.events, m.last_event_time, in_stock, rate, alert,
                     "saturation proche" if alert else "normal", snapshot_ts, computed_at))
    return rows


# ---- Latence « événement -> écran » (logistique : cible indicative p95 < 5 s, énoncé) -----------------------

def build_newly_visible_latency(stock_events: DataFrame, prev_computed_at: datetime | None, computed_at: datetime,
                                visible_at: datetime) -> DataFrame:
    """Mouvements de stock devenus visibles à cette mise à jour (arrivés en staging depuis la précédente),
    avec leur latence : visible_at (table live écrite) - event_time (création de l'événement)."""
    since = prev_computed_at or (computed_at - timedelta(minutes=5))   # premier calcul : pas d'historique ancien
    fresh = stock_events.filter(F.col("_staged_at").isNotNull()
                                & (F.col("_staged_at") > F.lit(since)) & (F.col("_staged_at") <= F.lit(computed_at)))
    return fresh.select(
        "event_id", "warehouse_id", "event_time", "_staged_at",
        F.lit(visible_at).cast("timestamp").alias("visible_at"),
        F.round(F.col("_staged_at").cast("double") - F.col("event_time").cast("double"), 3).alias("latency_to_staging_s"),
        F.round(F.lit(visible_at).cast("timestamp").cast("double") - F.col("event_time").cast("double"), 3).alias("latency_s"),
    )


def latency_summary(latencies: DataFrame, now: datetime, minutes: int = 10) -> dict | None:
    """Médiane, p95 et maximum de la latence sur les `minutes` dernières minutes."""
    recent = latencies.filter(F.col("visible_at") >= F.lit(now - timedelta(minutes=minutes)))
    row = recent.agg(
        F.count("*").alias("events"),
        F.percentile_approx("latency_s", 0.5).alias("p50_s"),
        F.percentile_approx("latency_s", 0.95).alias("p95_s"),
        F.max("latency_s").alias("max_s"),
        F.percentile_approx("latency_to_staging_s", 0.95).alias("p95_to_staging_s"),
    ).first()
    return None if not row or row["events"] == 0 else row.asDict()


def current_latency(spark: SparkSession, minutes: int = 10) -> dict | None:
    if not table_exists(spark, "consumption", LATENCY_TABLE):
        return None
    return latency_summary(read_table(spark, "consumption", LATENCY_TABLE), datetime.now(timezone.utc), minutes)


# ---- Livraisons -----------------------------------------------------------------------------------------

def build_deliveries_latest(delivery_events: DataFrame) -> DataFrame:
    w = Window.partitionBy("order_id").orderBy(F.col("event_time").desc(), F.col("event_id").desc())
    return (delivery_events.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")
            .select("order_id", "warehouse_id", F.col("status").alias("delivery_status"),
                    F.col("event_time").alias("status_time")))


# ---- Mise à jour incrémentale ---------------------------------------------------------------------------

@dataclass
class LiveState:
    snapshot_ts: datetime | None = None
    base: dict[int, tuple[str, int, int]] = field(default_factory=dict)
    moves: dict[int, Moves] = field(default_factory=dict)
    last_staged: datetime | None = None        # plus récent _staged_at déjà pris en compte
    prev_computed_at: datetime | None = None
    last_snapshot_check: float = float("-inf")
    last_deliveries: float = float("-inf")
    last_duration_s: float | None = None       # durée de la dernière mise à jour (affichée dans les logs)
    waiting_logged: bool = False


def _reload_snapshot(spark: SparkSession, state: LiveState) -> bool:
    """Relit la photo du stock si le batch en a pris une nouvelle. Renvoie True si elle a changé."""
    snapshot_ts = read_table(spark, "staging", "stock").agg(F.max("_ingested_at")).first()[0]
    if snapshot_ts == state.snapshot_ts:
        return False
    levels = (read_table(spark, "curated", "stock_levels")
              .groupBy("warehouse_id", "warehouse_name", "capacity_units").agg(F.sum("quantity").alias("units"))
              .collect())
    state.snapshot_ts = snapshot_ts
    state.base = {r["warehouse_id"]: (r["warehouse_name"], r["capacity_units"], int(r["units"])) for r in levels}
    state.moves = {}
    state.last_staged = None      # tous les mouvements postérieurs à la nouvelle photo seront relus
    if state.prev_computed_at is None and table_exists(spark, "consumption", "warehouse_fill_rate_live"):
        # Redémarrage du service : les mouvements arrivés avant ce moment étaient déjà visibles (pas de latence).
        state.prev_computed_at = (read_table(spark, "consumption", "warehouse_fill_rate_live")
                                  .agg(F.max("computed_at")).first()[0])
    return True


def update(spark: SparkSession, state: LiveState, new_data: bool = True, register_catalog: bool = False,
           run_id: str = "live") -> bool:
    """Met à jour les tables live si nécessaire. Renvoie True si elles ont été réécrites."""
    if not (table_exists(spark, "curated", "stock_levels") and table_exists(spark, "staging", "stock")):
        if not state.waiting_logged:
            print("  live : pas encore de snapshot de stock (lancer d'abord le batch)", flush=True)
            state.waiting_logged = True
        return False
    started = time.monotonic()
    snapshot_changed = False
    if started - state.last_snapshot_check >= SNAPSHOT_CHECK_SECONDS:
        state.last_snapshot_check = started
        snapshot_changed = _reload_snapshot(spark, state)
    if not (new_data or snapshot_changed):
        return False                                   # rien de neuf : pas de lecture, pas d'écriture

    computed_at = datetime.now(timezone.utc)           # tout ce qui est en staging avant cet instant est pris en compte
    events = read_table(spark, "staging", "stock_events") if table_exists(spark, "staging", "stock_events") else None
    new = None
    if events is not None:
        has_staged = "_staged_at" in events.columns
        q = events.filter(F.col("event_time") > F.lit(state.snapshot_ts))
        if has_staged:
            q = q.filter(F.col("_staged_at") <= F.lit(computed_at))
            if state.last_staged is not None:          # seulement les nouveaux mouvements
                q = q.filter(F.col("_staged_at") > F.lit(state.last_staged))
        new = q.cache()
        aggs = [F.sum("quantity_delta").alias("units"), F.count("*").alias("n"), F.max("event_time").alias("last")]
        if has_staged:
            aggs.append(F.max("_staged_at").alias("staged"))
        per_wh = new.groupBy("warehouse_id").agg(*aggs).collect()
        for r in per_wh:
            state.moves.setdefault(r["warehouse_id"], Moves()).add(int(r["units"]), int(r["n"]), r["last"])
            if has_staged and r["staged"] and (state.last_staged is None or r["staged"] > state.last_staged):
                state.last_staged = r["staged"]
        if not per_wh and not snapshot_changed and state.prev_computed_at is not None:
            new.unpersist()                            # le lot ne contenait que des livraisons
            _maybe_deliveries(spark, state, started)
            return False

    live = spark.createDataFrame(fill_rate_rows(state.base, state.moves, state.snapshot_ts, computed_at), LIVE_DDL)
    write_table(live, "consumption", "warehouse_fill_rate_live")
    visible_at = datetime.now(timezone.utc)           # la table lue par l'écran est à jour
    # Alertes en cours ; l'historique des alertes se lit dans les versions Delta (time travel).
    write_table(live.filter("alert"), "consumption", "alerts_current")

    if new is not None:
        if "_staged_at" in new.columns:
            newly = build_newly_visible_latency(new, state.prev_computed_at, computed_at, visible_at)
            if newly.limit(1).count():
                write_table(newly, "consumption", LATENCY_TABLE, mode="append")
        new.unpersist()
    state.prev_computed_at = computed_at
    _maybe_deliveries(spark, state, started)
    if register_catalog:
        _register_all(spark, run_id)
    state.last_duration_s = round(time.monotonic() - started, 2)
    return True


def _maybe_deliveries(spark: SparkSession, state: LiveState, now: float) -> None:
    if now - state.last_deliveries >= DELIVERIES_EVERY_SECONDS and table_exists(spark, "staging", "delivery_events"):
        state.last_deliveries = now
        write_table(build_deliveries_latest(read_table(spark, "staging", "delivery_events")), "curated", "deliveries_latest")


def run(spark: SparkSession, run_id: str, register_catalog: bool = True) -> bool:
    """Calcul complet en une fois (mode --once, tests) : même code que la mise à jour incrémentale."""
    return update(spark, LiveState(), new_data=True, register_catalog=register_catalog, run_id=run_id)


# ---- Catalogue de données -------------------------------------------------------------------------------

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
        ("consumption", LATENCY_TABLE, ["staging.stock_events", "consumption.warehouse_fill_rate_live"],
         "Latence événement -> écran de chaque mouvement de stock (surveillance du flux)"),
    ]:
        if table_exists(spark, zone, table):
            catalog.register(spark, dataset=f"{zone}.{table}", zone=zone, table=table, df=read_table(spark, zone, table),
                             source_system="kafka" if zone == "staging" else "lake", upstream=upstream,
                             owner=OWNERS["inventory"], description=desc, run_id=run_id)
