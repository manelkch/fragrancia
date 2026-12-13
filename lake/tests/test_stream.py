import json
import random
from datetime import datetime, timedelta, timezone

import pytest
from pyspark.sql import functions as F

from fragrancia_lake import simulator
from fragrancia_lake.events import EVENT_SPECS, TOPIC_DELIVERY, TOPIC_STOCK
from fragrancia_lake.jobs import live, stream_ingest
from fragrancia_lake.jobs.stream_ingest import RAW_KAFKA_DDL
from fragrancia_lake.lakeio import read_table, table_exists

NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)
STOCK = EVENT_SPECS["stock_events"]


def raw_rows(messages, offset0=0):
    """Messages simulés tels que Kafka -> raw les écrit."""
    rows = [(k, v, t, 0, offset0 + i, NOW, NOW, "2026-12-08") for i, (t, k, v) in enumerate(messages)]
    return rows


def stock_msg(**kw):
    ev = {"event_id": "e1", "event_type": "RECEIVED", "product_id": 5, "warehouse_id": 2,
          "quantity_delta": 10, "event_time": "2026-12-08T10:00:00Z"}
    ev.update(kw)
    return (TOPIC_STOCK, str(ev["warehouse_id"]), json.dumps({k: v for k, v in ev.items() if v is not None}))


def test_simulateur_normal_produit_des_evenements_valides(spark, lake):
    msgs = simulator.generate("normal", 300, random.Random(1), NOW)
    df = spark.createDataFrame(raw_rows(msgs), RAW_KAFKA_DDL)
    for spec in EVENT_SPECS.values():
        report = stream_ingest.process_events(spark, df, spec)
        assert report["rejected_rows"] == 0 and report["duplicates"] == 0
    total = sum(read_table(spark, "staging", s.name).count() for s in EVENT_SPECS.values())
    assert total == 300


def test_validation_rejette_et_dedoublonne(spark, lake):
    msgs = [stock_msg(),
            stock_msg(),                                        # doublon exact
            stock_msg(event_id="e2", event_type="TELEPORTED"),  # valeur interdite
            stock_msg(event_id=None),                           # sans identifiant
            stock_msg(event_id="e4", event_time="hier soir"),   # date illisible
            stock_msg(event_id="e5", quantity_delta=10_000_000),  # hors bornes
            (TOPIC_STOCK, "1", "{pas du json")]
    df = spark.createDataFrame(raw_rows(msgs), RAW_KAFKA_DDL)
    report = stream_ingest.process_events(spark, df, STOCK)
    assert report["total_rows"] == 7 and report["duplicates"] == 1
    assert read_table(spark, "staging", "stock_events").count() == 1
    rejects = read_table(spark, "staging", "_rejects/stock_events")
    assert rejects.count() == 5
    assert rejects.filter(F.col("raw_value").contains("pas du json")).count() == 1   # le message brut est conservé


def test_rejeu_d_un_lot_ne_compte_pas_deux_fois(spark, lake):
    df = spark.createDataFrame(raw_rows([stock_msg(), stock_msg(event_id="e2")]), RAW_KAFKA_DDL)
    stream_ingest.process_events(spark, df, STOCK)
    report = stream_ingest.process_events(spark, df, STOCK)          # Kafka/Spark rejouent le même lot
    assert report["duplicates"] == 2
    assert read_table(spark, "staging", "stock_events").count() == 2


def test_streaming_raw_vers_staging_reprise_sans_doublon(spark, lake, monkeypatch):
    monkeypatch.setenv("STREAM_TRIGGER", "availableNow")
    raw_path = str(lake / "raw" / "kafka")

    def land(msgs, offset0):
        (spark.createDataFrame(raw_rows(msgs, offset0), RAW_KAFKA_DDL).write.format("parquet").mode("append")
         .partitionBy("topic", "_ingestion_date").save(raw_path))

    def drain():
        q = stream_ingest.start_raw_to_staging(spark)
        q.awaitTermination()

    land([stock_msg(), stock_msg(event_id="e2")], 0)
    drain()
    assert read_table(spark, "staging", "stock_events").count() == 2
    drain()                                                          # redémarrage sans nouveau message : rien ne change
    assert read_table(spark, "staging", "stock_events").count() == 2
    land([stock_msg(event_id="e2"), stock_msg(event_id="e3")], 2)    # e2 est livré une 2e fois par Kafka
    drain()
    ids = sorted(r["event_id"] for r in read_table(spark, "staging", "stock_events").collect())
    assert ids == ["e1", "e2", "e3"]                                 # exactement une fois chacun


def test_kafka_vers_raw_garde_cle_valeur_partition_offset(spark):
    kafka_like = spark.createDataFrame(
        [(b"2", b'{"a":1}', TOPIC_STOCK, 1, 42, NOW, 0)],
        "key binary, value binary, topic string, partition int, offset long, timestamp timestamp, timestampType int")
    row = stream_ingest.kafka_to_raw_df(kafka_like).first()
    assert (row["key"], row["value"], row["topic"], row["partition"], row["offset"]) == ("2", '{"a":1}', TOPIC_STOCK, 1, 42)
    assert set(RAW_KAFKA_DDL.replace(",", "").split()[::2]) == set(row.asDict())


def test_taux_de_remplissage_live_et_alerte():
    snapshot, now = datetime(2026, 12, 8, 9, 0), datetime(2026, 12, 8, 10, 0)
    base = {1: ("Paris", 1000, 600), 2: ("Lyon", 1000, 500)}
    moves = {1: live.Moves(350, 2, datetime(2026, 12, 8, 9, 45))}
    rows = {r[0]: r for r in live.fill_rate_rows(base, moves, snapshot, now)}
    # (id, nom, capacité, photo, mouvements, nb, dernier, en stock, taux, alerte, statut, photo_at, calculé_at)
    assert rows[1][7] == 950 and rows[1][8] == 95.0 and rows[1][9] is True and rows[1][10] == "saturation proche"
    assert rows[1][5] == 2
    assert rows[2][8] == 50.0 and rows[2][9] is False and rows[2][4] == 0
    assert live.fill_rate_rows({1: ("X", 100, 5)}, {1: live.Moves(-50, 1, None)}, snapshot, now)[0][7] == 0   # jamais négatif


def test_dernier_statut_de_livraison(spark):
    ev = spark.createDataFrame(
        [("a", 7, 1, "SHIPPED", datetime(2026, 12, 8, 9)), ("b", 7, 1, "DELIVERED", datetime(2026, 12, 8, 12)),
         ("c", 8, 2, "DELAYED", datetime(2026, 12, 8, 10))],
        "event_id string, order_id int, warehouse_id int, status string, event_time timestamp")
    rows = {r["order_id"]: r["delivery_status"] for r in live.build_deliveries_latest(ev).collect()}
    assert rows == {7: "DELIVERED", 8: "DELAYED"}


def test_scenario_saturate_fait_passer_lyon_au_dessus_de_90(spark):
    """Sur le seed : Lyon = 25 429 unités pour 41 687 de capacité (61 %). Le scénario par défaut ajoute 13 000 unités."""
    msgs = simulator.generate("saturate", 0, random.Random(1), NOW, warehouse_id=2)
    assert all(t == TOPIC_STOCK for t, _, _ in msgs)
    added = sum(json.loads(v)["quantity_delta"] for _, _, v in msgs)
    assert round(100.0 * (25429 + added) / 41687, 1) > 90.0


def _raw_writer(spark, inbox, checkpoint):
    """Remplace Kafka -> raw dans les tests : fichiers JSON -> même transformation, même sink (avec _spark_metadata)."""
    src = spark.readStream.schema(
        "key string, value string, topic string, partition int, offset long, timestamp timestamp").json(str(inbox))
    src = src.withColumn("key", F.col("key").cast("binary")).withColumn("value", F.col("value").cast("binary"))
    from fragrancia_lake.config import zone_path
    return (stream_ingest.kafka_to_raw_df(src).writeStream.format("parquet").outputMode("append")
            .partitionBy("topic", "_ingestion_date").option("path", zone_path("raw", "kafka"))
            .option("checkpointLocation", str(checkpoint)).trigger(processingTime="1 second").start())


def _drop(inbox, name, seed, n=100):
    msgs = simulator.generate("normal", n, random.Random(seed), NOW)
    with open(inbox / f"{name}.json", "w") as f:
        for i, (t, k, v) in enumerate(msgs):
            f.write(json.dumps({"key": k, "value": v, "topic": t, "partition": i % 3, "offset": i,
                                "timestamp": "2026-12-08T10:00:00"}) + "\n")
    return {json.loads(v)["event_id"] for _, _, v in msgs}


def test_aucun_paquet_perdu_au_demarrage_des_deux_flux(spark, lake, monkeypatch, tmp_path):
    """Situation réelle du premier démarrage : un paquet attend déjà dans Kafka, puis un autre arrive."""
    import time
    monkeypatch.setenv("STREAM_TRIGGER", "1 second")
    inbox = tmp_path / "inbox"; inbox.mkdir()
    expected = _drop(inbox, "A", 1)                         # paquet présent avant le démarrage
    assert not stream_ingest.raw_sink_ready(spark)
    q_raw = _raw_writer(spark, inbox, tmp_path / "ck_raw")
    q_stg = None
    try:
        for _ in range(60):                                 # même logique que stream_run : attendre le journal du raw
            if q_stg is None and stream_ingest.raw_sink_ready(spark):
                q_stg = stream_ingest.start_raw_to_staging(spark)
                expected |= _drop(inbox, "B", 2)            # paquet publié après le démarrage
            if q_stg is not None and table_exists(spark, "staging", "stock_events"):
                got = {r["event_id"] for n in ("stock_events", "delivery_events") if table_exists(spark, "staging", n)
                       for r in read_table(spark, "staging", n).select("event_id").collect()}
                if got == expected:
                    break
            time.sleep(1)
        got = {r["event_id"] for n in ("stock_events", "delivery_events") if table_exists(spark, "staging", n)
               for r in read_table(spark, "staging", n).select("event_id").collect()}
        assert got == expected                              # 200 événements, chacun une fois
    finally:
        for q in (q_raw, q_stg):
            if q is not None:
                q.stop()


# ---- Latence événement -> écran (finitions du volet 2) --------------------------------------------------

def test_le_simulateur_horodate_a_la_milliseconde_et_le_staging_le_lit(spark, lake):
    msgs = simulator.generate("normal", 20, random.Random(3), datetime(2026, 12, 8, 10, 0, 0, 123000, tzinfo=timezone.utc))
    assert json.loads(msgs[0][2])["event_time"] == "2026-12-08T10:00:00.123Z"
    df = spark.createDataFrame(raw_rows(msgs), RAW_KAFKA_DDL)
    stream_ingest.process_events(spark, df, STOCK)
    staged = read_table(spark, "staging", "stock_events")
    assert "_staged_at" in staged.columns
    row = staged.select(F.col("event_time").cast("double").alias("t")).first()
    assert abs(row["t"] % 1 - 0.123) < 1e-6                         # les millisecondes sont conservées


def test_latence_des_mouvements_devenus_visibles(spark):
    from datetime import timedelta
    t = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)
    ev = spark.createDataFrame(
        [("a", 1, t, t + timedelta(seconds=1.5)),             # arrivé en staging après le recalcul précédent
         ("b", 1, t, t - timedelta(seconds=30)),              # déjà visible au recalcul précédent : exclu
         ("c", 2, t, t + timedelta(seconds=9))],              # arrivé après le début de ce recalcul : au suivant
        "event_id string, warehouse_id int, event_time timestamp, _staged_at timestamp")
    rows = {r["event_id"]: r for r in live.build_newly_visible_latency(
        ev, prev_computed_at=t - timedelta(seconds=5), computed_at=t + timedelta(seconds=2),
        visible_at=t + timedelta(seconds=3.25)).collect()}
    assert set(rows) == {"a"}
    assert rows["a"]["latency_s"] == 3.25 and rows["a"]["latency_to_staging_s"] == 1.5


def test_resume_de_latence_p50_p95_max(spark):
    from datetime import timedelta
    now = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)
    lat = spark.createDataFrame(
        [(now - timedelta(minutes=1), float(i), 1.0) for i in range(1, 101)]    # 1 s à 100 s
        + [(now - timedelta(minutes=30), 999.0, 1.0)],                          # trop ancien : ignoré
        "visible_at timestamp, latency_s double, latency_to_staging_s double")
    s = live.latency_summary(lat, now, minutes=10)
    assert s["events"] == 100 and s["max_s"] == 100.0
    assert 49 <= s["p50_s"] <= 51 and 94 <= s["p95_s"] <= 96


def test_le_calcul_live_enregistre_la_latence(spark, lake):
    from fragrancia_lake.lakeio import write_table
    levels = spark.createDataFrame([(1, 2, "Lyon", 600, 1000)],
                                   "product_id int, warehouse_id int, warehouse_name string, quantity int, capacity_units int")
    write_table(levels, "curated", "stock_levels")
    write_table(spark.createDataFrame([(1, datetime(2026, 1, 1))], "product_id int, _ingested_at timestamp"),
                "staging", "stock")
    now_txt = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    msgs = [stock_msg(event_id=f"e{i}", event_time=now_txt) for i in range(3)]
    stream_ingest.process_events(spark, spark.createDataFrame(raw_rows(msgs), RAW_KAFKA_DDL), STOCK)
    assert live.run(spark, "t", register_catalog=False)
    s = live.current_latency(spark)
    assert s["events"] == 3 and 0 <= s["p95_s"] < 60
    fill = read_table(spark, "consumption", "warehouse_fill_rate_live").first()
    assert fill["units_in_stock"] == 630                            # 600 + 3 réceptions de 10


def test_l_entretien_trouve_les_tables_delta(spark, lake):
    from fragrancia_lake.jobs import maintenance
    for rel in ("staging/stock_events", "staging/_rejects/stock_events", "consumption/monitoring/stream_latency_events",
                "consumption/governance/catalog", "curated/dim_product"):
        (lake / rel / "_delta_log").mkdir(parents=True)
    (lake / "staging" / "pas_une_table").mkdir(parents=True)
    (lake / "raw" / "kafka" / "_delta_log").mkdir(parents=True)    # raw n'est pas entretenu
    assert maintenance.find_delta_tables(spark) == [
        ("consumption", "governance/catalog"), ("consumption", "monitoring/stream_latency_events"),
        ("curated", "dim_product"), ("staging", "_rejects/stock_events"), ("staging", "stock_events")]


# ---- Mise à jour incrémentale (optimisation de la latence) ---------------------------------------------

def _seed_snapshot(spark, ingested=datetime(2026, 1, 1)):
    from fragrancia_lake.lakeio import write_table
    write_table(spark.createDataFrame([(1, 2, "Lyon", 600, 1000)],
                "product_id int, warehouse_id int, warehouse_name string, quantity int, capacity_units int"),
                "curated", "stock_levels")
    write_table(spark.createDataFrame([(1, ingested)], "product_id int, _ingested_at timestamp"), "staging", "stock")


def _publish(spark, ids, delta=10):
    now_txt = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    msgs = [stock_msg(event_id=i, quantity_delta=delta, event_time=now_txt) for i in ids]
    stream_ingest.process_events(spark, spark.createDataFrame(raw_rows(msgs), RAW_KAFKA_DDL), STOCK)


def _units(spark):
    return read_table(spark, "consumption", "warehouse_fill_rate_live").first()["units_in_stock"]


def test_mise_a_jour_incrementale_sans_double_comptage(spark, lake):
    _seed_snapshot(spark)
    state = live.LiveState()
    _publish(spark, ["a", "b"])
    assert live.update(spark, state, new_data=True) and _units(spark) == 620
    assert not live.update(spark, state, new_data=False)               # rien de neuf : aucune écriture
    assert live.update(spark, state, new_data=True) is False           # signal sans nouveau mouvement : rien réécrit
    assert _units(spark) == 620                                        # a et b ne sont pas recomptés
    _publish(spark, ["c"])
    assert live.update(spark, state, new_data=True) and _units(spark) == 630
    lat = read_table(spark, "consumption", live.LATENCY_TABLE)
    assert sorted(r["event_id"] for r in lat.collect()) == ["a", "b", "c"]   # une mesure par mouvement


def test_une_nouvelle_photo_du_batch_remet_les_mouvements_a_zero(spark, lake):
    _seed_snapshot(spark, ingested=datetime(2026, 1, 1))
    state = live.LiveState()
    _publish(spark, ["a"])
    live.update(spark, state)
    assert _units(spark) == 610
    _seed_snapshot(spark, ingested=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1))
    state.last_snapshot_check = float("-inf")                          # forcer la vérification (toutes les 60 s)
    assert live.update(spark, state, new_data=False)                   # la photo a changé : recalcul
    assert _units(spark) == 600                                        # « a » est antérieur à la nouvelle photo


def test_signal_de_nouveaux_lots_sans_lecture():
    from types import SimpleNamespace
    from fragrancia_lake.jobs.stream_run import kafka_lag, new_staging_batches
    q = SimpleNamespace(recentProgress=[{"batchId": 3, "numInputRows": 0}, {"batchId": 4, "numInputRows": 12}])
    assert new_staging_batches(q, 2) == (True, 4)
    assert new_staging_batches(q, 4) == (False, 4)
    # Compte rendu à vide n°5 (Spark annonce le prochain lot) : le repère reste à 4...
    idle = SimpleNamespace(recentProgress=[{"batchId": 5, "numInputRows": 0}])
    assert new_staging_batches(idle, 4) == (False, 4)
    # ... donc le vrai lot n°5, quand il arrive avec des lignes, est bien vu (bug corrigé : il était ignoré).
    real = SimpleNamespace(recentProgress=[{"batchId": 5, "numInputRows": 0}, {"batchId": 5, "numInputRows": 26}])
    assert new_staging_batches(real, 4) == (True, 5)
    assert new_staging_batches(None, 7) == (False, 7)
    q_raw = SimpleNamespace(lastProgress={"sources": [{
        "endOffset": {"fragrancia.stock-events": {"0": 10, "1": 20}},
        "latestOffset": {"fragrancia.stock-events": {"0": 15, "1": 20}}}]})
    assert kafka_lag(q_raw) == 5
    assert kafka_lag(SimpleNamespace(lastProgress=None)) is None


def test_les_rapports_qualite_sont_regroupes(spark, lake, monkeypatch):
    calls = []
    monkeypatch.setattr(stream_ingest.quality, "save_reports", lambda spark, reports: calls.append(len(reports)))
    buf = stream_ingest.ReportBuffer(every_seconds=3600)
    for _ in range(5):
        buf.add(spark, {"run_id": "stream", "duplicates": 0})
    assert calls == []                                                 # pas encore d'écriture
    buf.flush(spark)
    assert calls == [5]                                                # une seule écriture pour 5 rapports
