"""Zone RAW : copie brute des sources, sans transformation (schéma à la lecture).

Sources batch : PostgreSQL (orders, payments, inventory), MongoDB (catalogue), fichiers CSV (Olist, eBay, Parfumo).
Volontairement NON ingéré : le schéma auth (mots de passe hachés, comptes) n'a aucun intérêt analytique.
Attention : le raw contient encore l'email et le nom des clients. L'accès au bucket raw doit rester réservé
au job d'ingestion ; la pseudonymisation est faite à l'entrée de la zone staging.
"""
from __future__ import annotations

import json
import os
from datetime import date

from pyspark.sql import DataFrame, SparkSession

from fragrancia_lake import catalog
from fragrancia_lake.config import require_env
from fragrancia_lake.datasets import OWNERS
from fragrancia_lake.lakeio import write_raw

PG_TABLES = [
    ("orders", "customers"), ("orders", "orders"), ("orders", "order_items"),
    ("payments", "payments"),
    ("inventory", "warehouses"), ("inventory", "stock"), ("inventory", "reservations"),
]

# (jeu de fichiers, nom de la table raw) -> fichier CSV dans RAW_FILES_DIR
CSV_FILES = {
    ("olist", "orders"): "olist/olist_orders_dataset.csv",
    ("olist", "order_items"): "olist/olist_order_items_dataset.csv",
    ("olist", "order_payments"): "olist/olist_order_payments_dataset.csv",
    ("olist", "order_reviews"): "olist/olist_order_reviews_dataset.csv",
    ("olist", "products"): "olist/olist_products_dataset.csv",
    ("ebay", "mens_perfume"): "ebay/ebay_mens_perfume.csv",
    ("ebay", "womens_perfume"): "ebay/ebay_womens_perfume.csv",
    ("parfumo", "perfumes"): "parfumo_data_clean.csv",
}


def _jdbc_url() -> str:
    return f"jdbc:postgresql://{os.getenv('POSTGRES_HOST', 'postgres')}:5432/{require_env('POSTGRES_DB')}"


def read_postgres_table(spark: SparkSession, schema: str, table: str) -> DataFrame:
    # Compte en lecture seule (lake_reader), jamais le superutilisateur.
    return (
        spark.read.format("jdbc")
        .option("url", _jdbc_url())
        .option("dbtable", f"{schema}.{table}")
        .option("user", require_env("LAKE_DB_USER"))
        .option("password", require_env("LAKE_DB_PASSWORD"))
        .option("driver", "org.postgresql.Driver")
        .load()
    )


def mongo_docs_to_rows(docs) -> list[tuple]:
    """Un document Mongo = une ligne (product_id, document JSON complet). Schéma à la lecture."""
    rows = []
    for doc in docs:
        doc = dict(doc)
        doc["_id"] = str(doc.get("_id"))
        rows.append((doc.get("product_id"), json.dumps(doc, ensure_ascii=False, default=str)))
    return rows


def read_mongo_catalog(spark: SparkSession) -> DataFrame:
    from pymongo import MongoClient

    client = MongoClient(
        host=os.getenv("MONGO_HOST", "mongo"), port=27017,
        username=require_env("MONGO_INITDB_ROOT_USERNAME"),
        password=require_env("MONGO_INITDB_ROOT_PASSWORD"), authSource="admin",
    )
    # 2 000 fiches : on les charge d'un coup. Au-delà, lire par lots (batch_size) ou utiliser le connecteur Spark.
    rows = mongo_docs_to_rows(client["market"]["catalog"].find({}))
    return spark.createDataFrame(rows, schema="product_id int, payload string")


def read_csv(spark: SparkSession, path: str) -> DataFrame:
    # Tout en texte : le raw ne devine pas les types (c'est le travail du staging).
    df = (
        spark.read.option("header", True).option("multiLine", True)
        .option("escape", '"').option("quote", '"').csv(path)
    )
    return df.toDF(*[c.replace("\ufeff", "").strip() for c in df.columns])  # BOM des fichiers eBay


def run(spark: SparkSession, run_id: str, sources: tuple[str, ...] = ("postgres", "mongo", "files")) -> None:
    today = date.today().isoformat()

    def land(df: DataFrame, system: str, name: str, upstream: str, owner: str, description: str, pii: bool = False):
        df = df.cache()
        write_raw(df, system, name, today)
        catalog.register(
            spark, dataset=f"raw.{system}.{name}", zone="raw", table=f"{system}/{name}", df=df,
            source_system=system, upstream=[upstream], owner=owner, description=description,
            run_id=run_id, contains_pii=pii, fmt="parquet",
        )
        print(f"  raw/{system}/{name} : {df.count()} lignes")
        df.unpersist()

    if "postgres" in sources:
        for schema, table in PG_TABLES:
            land(read_postgres_table(spark, schema, table), "postgres", f"{schema}/{table}",
                 f"postgresql:{schema}.{table}", OWNERS[schema], f"Copie brute de {schema}.{table}",
                 pii=(schema, table) == ("orders", "customers"))
    if "mongo" in sources:
        land(read_mongo_catalog(spark), "mongo", "catalog", "mongodb:market.catalog", OWNERS["catalog"],
             "Fiches produits brutes (document JSON complet)")
    if "files" in sources:
        root = os.getenv("RAW_FILES_DIR", "/data/raw")
        for (dataset, name), rel in CSV_FILES.items():
            land(read_csv(spark, f"{root}/{rel}"), "files", f"{dataset}/{name}", f"file:{rel}", OWNERS["files"],
                 f"Fichier source {rel} (tout en texte)")
