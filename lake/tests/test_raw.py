from fragrancia_lake.lakeio import read_raw_latest, write_raw
from fragrancia_lake.jobs.raw_ingest import mongo_docs_to_rows


def test_raw_idempotent_le_meme_jour_et_append_par_jour(spark, lake):
    one = spark.createDataFrame([(1,), (2,)], "id int")
    write_raw(one, "postgres", "t", "2026-12-01")
    write_raw(one, "postgres", "t", "2026-12-01")          # rejeu : pas de doublon
    assert read_raw_latest(spark, "postgres", "t").count() == 2
    write_raw(spark.createDataFrame([(3,)], "id int"), "postgres", "t", "2026-12-02")   # nouveau jour
    latest = read_raw_latest(spark, "postgres", "t")
    assert [r["id"] for r in latest.collect()] == [3]
    all_days = spark.read.parquet(str(lake / "raw" / "postgres" / "t"))
    assert all_days.count() == 3                             # l'historique des jours précédents est conservé
    assert {"_ingested_at", "_source_system", "_source_object"} <= set(all_days.columns)


def test_mongo_docs_to_rows_garde_le_document_complet():
    rows = mongo_docs_to_rows([{"_id": "abc", "product_id": 7, "name": "X", "attributes": {"brand": "Y"}}])
    assert rows[0][0] == 7 and '"brand": "Y"' in rows[0][1]
