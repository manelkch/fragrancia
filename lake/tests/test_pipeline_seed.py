"""Pipeline complet raw -> staging -> curated -> consumption sur les VRAIES données du seed du projet
(chargées via SQLite à la place de PostgreSQL). Vérifie les chiffres du rapport du générateur."""
import json
from pathlib import Path

import pytest
from bson import json_util
from pyspark.sql import functions as F

from fragrancia_lake.jobs import consumption, curated, raw_ingest, staging
from fragrancia_lake.lakeio import read_table, write_raw
from tests import seed_sqlite

REPO = Path(__file__).resolve().parents[2]
TABLES = [("orders", "customers"), ("orders", "orders"), ("orders", "order_items"), ("payments", "payments"),
          ("inventory", "warehouses"), ("inventory", "stock")]


@pytest.fixture(scope="module")
def built(spark, tmp_path_factory):
    import os
    root = tmp_path_factory.mktemp("lake")
    os.environ["LAKE_ROOT"] = str(root)
    con = seed_sqlite.load(str(REPO))
    for schema, table in TABLES:
        cur = con.execute(f"select * from {schema}.{table}")
        cols = [d[0] for d in cur.description]
        import pandas as pd
        pdf = pd.DataFrame(cur.fetchall(), columns=cols)
        for c in ("created_at",):
            if c in pdf:
                pdf[c] = pd.to_datetime(pdf[c], utc=True).dt.tz_localize(None)
        write_raw(spark.createDataFrame(pdf), "postgres", f"{schema}/{table}", "2026-12-07")
    docs = json_util.loads(open(REPO / "data/seed/catalog.json").read())
    rows = raw_ingest.mongo_docs_to_rows(docs)
    write_raw(spark.createDataFrame(rows, "product_id int, payload string"), "mongo", "catalog", "2026-12-07")
    # table vide (le seed n'a pas de réservations) : le staging doit la gérer sans erreur
    write_raw(spark.createDataFrame([], "id int, order_id int, product_id int, quantity int, status string, created_at timestamp"),
              "postgres", "inventory/reservations", "2026-12-07")
    staging.run(spark, "t1")
    curated.run(spark, "t1")
    consumption.run(spark, "t1")
    return spark


def test_staging_compte_et_pseudonymise(built):
    s = built
    assert read_table(s, "staging", "orders").count() == 3162
    assert read_table(s, "staging", "catalog").count() == 2000
    cust = read_table(s, "staging", "customers")
    assert cust.count() == 3124
    assert set(cust.columns) == {"id", "customer_key", "_ingested_at"}     # ni email ni nom
    assert cust.filter(~F.col("customer_key").startswith("cus_")).count() == 0
    assert read_table(s, "staging", "_rejects/orders").count() == 0        # seed propre : rien à rejeter


def test_catalogue_mongo_aplati(built):
    cat = read_table(built, "staging", "catalog")
    row = cat.filter("product_id = 1").first()
    assert row["brand"] == "Joop!" and row["price_cents"] == 2790 and row["size_ml"] == 50
    assert row["notes_top"][0] == "Orange blossom"


def test_taux_de_remplissage_et_alerte_90(built):
    fill = {r["warehouse_name"]: (r["fill_rate_pct"], r["status"])
            for r in read_table(built, "consumption", "warehouse_fill_rate").collect()}
    assert fill["Entrepôt Paris Nord"] == (91.0, "saturation proche")      # rapport du générateur : 91 %
    assert fill["Entrepôt Lyon Sud"] == (61.0, "normal")
    assert fill["Entrepôt Lille"] == (78.0, "normal")
    assert fill["Entrepôt Marseille"] == (45.0, "normal")


def test_chiffres_de_ventes_coherents(built):
    orders = read_table(built, "curated", "fact_orders")
    assert orders.count() == 3162
    daily = read_table(built, "consumption", "sales_daily")
    assert daily.agg(F.sum("orders_count")).first()[0] == 3162
    revenue = orders.filter(F.col("status").isin("PAID", "PREPARING", "SHIPPED", "DELIVERED")).agg(F.sum("total_cents")).first()[0]
    assert daily.agg(F.sum("revenue_cents")).first()[0] == revenue
    items = read_table(built, "curated", "fact_order_items")
    assert items.filter(~F.col("product_known")).count() == 0              # tous les product_id existent dans le catalogue


def test_stock_risk_et_top_produits(built):
    risk = read_table(built, "consumption", "stock_risk")
    assert risk.count() == 2000
    assert {r["risk_level"] for r in risk.select("risk_level").distinct().collect()} <= {"RUPTURE", "CRITIQUE", "BAS", "OK"}
    assert risk.filter("risk_level = 'RUPTURE'").count() > 0               # ~2 % de ruptures dans le seed
    top = read_table(built, "consumption", "top_products_30d")
    assert 0 < top.count() <= 50


def test_catalogue_et_rapport_qualite_generes(built):
    from fragrancia_lake.jobs import render_docs
    catalog_md = render_docs.render_catalog(built)
    assert "`consumption.warehouse_fill_rate`" in catalog_md and "Équipe Stock & Logistique" in catalog_md
    assert "`staging.customers`" in catalog_md
    quality_md = render_docs.render_quality(built)
    assert "`staging.orders`" in quality_md and "`curated.fact_order_items`" in quality_md
    assert "100.0 %" in quality_md
