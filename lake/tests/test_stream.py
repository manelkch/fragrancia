import json
import random
from datetime import datetime, timezone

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


def test_taux_de_remplissage_live_et_alerte(spark):
    levels = spark.createDataFrame([(1, 1, "Paris", 600, 1000), (2, 2, "Lyon", 500, 1000)],
                                   "product_id int, warehouse_id int, warehouse_name string, quantity int, capacity_units int")
    levels = levels.groupBy("warehouse_id", "warehouse_name", "capacity_units").agg(F.sum("quantity").alias("quantity")) \
        .withColumn("product_id", F.lit(1))
    snapshot = datetime(2026, 12, 8, 9, 0, 0)
    ev = spark.createDataFrame(
        [("a", 1, 200, datetime(2026, 12, 8, 9, 30)),     # après le snapshot : compte
         ("b", 1, 150, datetime(2026, 12, 8, 9, 45)),
         ("c", 2, 900, datetime(2026, 12, 8, 8, 0))],     # avant le snapshot : déjà dans la photo, ignoré
        "event_id string, warehouse_id int, quantity_delta int, event_time timestamp")
    rows = {r["warehouse_id"]: r for r in live.build_fill_rate_live(levels, ev, snapshot).collect()}
    assert rows[1]["units_in_stock"] == 950 and rows[1]["fill_rate_pct"] == 95.0 and rows[1]["alert"] is True
    assert rows[1]["status"] == "saturation proche" and rows[1]["events_applied"] == 2
    assert rows[2]["fill_rate_pct"] == 50.0 and rows[2]["alert"] is False
    no_events = {r["warehouse_id"]: r for r in live.build_fill_rate_live(levels, None, snapshot).collect()}
    assert no_events[1]["fill_rate_pct"] == 60.0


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
