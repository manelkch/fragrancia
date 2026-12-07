"""Zone STAGING : données typées, dédoublonnées, contrôlées, personnelles protégées.

Passage raw -> staging : à chaque exécution, on lit la dernière extraction du raw. Les lignes qui violent une
règle qualité ne passent pas : elles sont mises de côté dans staging/_rejects. L'email du client est remplacé
par un code (customer_key) ici, et le nom est supprimé : rien de personnel ne sort de cette zone.
"""
from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from fragrancia_lake import catalog, quality
from fragrancia_lake.config import pii_salt
from fragrancia_lake.datasets import OWNERS
from fragrancia_lake.lakeio import read_raw_latest, write_table
from fragrancia_lake.pii import pseudonymize
from fragrancia_lake.quality import between, not_null, one_of, unique

ORDER_STATUSES = ("PENDING", "PAID", "PREPARING", "SHIPPED", "DELIVERED", "PAYMENT_FAILED", "CANCELLED")
PAYMENT_STATUSES = ("AUTHORIZED", "REFUSED", "REFUNDED")
MAX_CENTS = 100_000_000  # 1 M€ : au-delà, c'est une erreur de saisie

CATALOG_DDL = (
    "product_id int, name string, category string, price_cents int, status string, tags array<string>, "
    "description string, indexed_at string, attributes struct<brand:string, concentration:string, size_ml:int, "
    "accords:array<string>, notes:struct<top:array<string>,heart:array<string>,base:array<string>>, "
    "perfumers:array<string>, rating_value:double, rating_count:int, price_source:string, release_year:int, "
    "source_url:string>"
)


# ---- transformations pures (testées sans PostgreSQL ni MinIO) -------------------------------

def prep_customers(df: DataFrame, salt: str) -> DataFrame:
    return df.select("id", pseudonymize(F.col("email"), salt).alias("customer_key"), "_ingested_at")


def prep_orders(df: DataFrame) -> DataFrame:
    return df.select("id", "customer_id", F.upper(F.trim("status")).alias("status"),
                     "total_cents", "created_at", "_ingested_at")


def prep_order_items(df: DataFrame) -> DataFrame:
    return df.select("id", "order_id", "product_id", "quantity", "unit_price_cents", "_ingested_at")


def prep_payments(df: DataFrame) -> DataFrame:
    return df.select("id", "order_id", "amount_cents", F.upper(F.trim("status")).alias("status"),
                     "created_at", "_ingested_at")


def prep_warehouses(df: DataFrame) -> DataFrame:
    return df.select("id", F.trim("name").alias("name"), "capacity_units", "_ingested_at")


def prep_stock(df: DataFrame) -> DataFrame:
    return df.select("product_id", "warehouse_id", "quantity", "_ingested_at")


def prep_reservations(df: DataFrame) -> DataFrame:
    return df.select("id", "order_id", "product_id", "quantity", F.upper(F.trim("status")).alias("status"),
                     "created_at", "_ingested_at")


def prep_catalog(df: DataFrame) -> DataFrame:
    parsed = df.select(F.from_json("payload", CATALOG_DDL).alias("d"), "_ingested_at").select("d.*", "_ingested_at")
    a = F.col("attributes")
    return parsed.select(
        "product_id", F.trim("name").alias("name"), "category", "price_cents", "status", "tags", "description",
        a["brand"].alias("brand"), a["concentration"].alias("concentration"), a["size_ml"].alias("size_ml"),
        a["accords"].alias("accords"), a["notes"]["top"].alias("notes_top"),
        a["notes"]["heart"].alias("notes_heart"), a["notes"]["base"].alias("notes_base"),
        a["perfumers"].alias("perfumers"), a["rating_value"].alias("rating_value"),
        a["rating_count"].alias("rating_count"), a["release_year"].alias("release_year"),
        a["price_source"].alias("price_source"), F.to_timestamp("indexed_at").alias("indexed_at"), "_ingested_at",
    )


# nom du jeu -> (table raw, fonction de préparation, règles qualité)
SPECS = {
    "customers": (("postgres", "orders/customers"), prep_customers,
                  [not_null("id"), unique("id"), not_null("customer_key")]),
    "orders": (("postgres", "orders/orders"), prep_orders,
               [not_null("id"), unique("id"), not_null("customer_id"), one_of("status", ORDER_STATUSES),
                between("total_cents", 0, MAX_CENTS), not_null("created_at")]),
    "order_items": (("postgres", "orders/order_items"), prep_order_items,
                    [not_null("id"), unique("id"), not_null("order_id"), not_null("product_id"),
                     between("quantity", 1, 1000), between("unit_price_cents", 1, MAX_CENTS)]),
    "payments": (("postgres", "payments/payments"), prep_payments,
                 [not_null("id"), unique("id"), not_null("order_id"), one_of("status", PAYMENT_STATUSES),
                  between("amount_cents", 0, MAX_CENTS)]),
    "warehouses": (("postgres", "inventory/warehouses"), prep_warehouses,
                   [not_null("id"), unique("id"), between("capacity_units", 1, 100_000_000)]),
    "stock": (("postgres", "inventory/stock"), prep_stock,
              [not_null("product_id"), unique("product_id"), not_null("warehouse_id"),
               between("quantity", 0, 10_000_000)]),
    "reservations": (("postgres", "inventory/reservations"), prep_reservations,
                     [not_null("id"), unique("id"), between("quantity", 1, 1000),
                      one_of("status", ("RESERVED", "RELEASED"))]),
    "catalog": (("mongo", "catalog"), prep_catalog,
                [not_null("product_id"), unique("product_id"), not_null("name"),
                 between("price_cents", 1, MAX_CENTS), one_of("status", ("active", "inactive"))]),
}


def run(spark: SparkSession, run_id: str) -> None:
    salt = pii_salt()
    for name, ((system, raw_name), prep, rules) in SPECS.items():
        raw = read_raw_latest(spark, system, raw_name)
        if raw is None:
            print(f"  staging/{name} : source vide, ignorée")
            continue
        prepared = prep(raw, salt) if name == "customers" else prep(raw)
        good, rejects, report = quality.check(prepared, rules, f"staging.{name}", run_id)
        write_table(good, "staging", name)
        write_table(rejects, "staging", f"_rejects/{name}", mode="append")
        quality.save_report(spark, report)
        domain = raw_name.split("/")[0]
        catalog.register(
            spark, dataset=f"staging.{name}", zone="staging", table=name, df=good, source_system=system,
            upstream=[f"raw.{system}.{raw_name}"], owner=OWNERS.get(domain, OWNERS["data"]), run_id=run_id,
            description=f"{name} typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)",
        )
        print(f"  staging/{name} : {report['total_rows'] - report['rejected_rows']} valides, "
              f"{report['rejected_rows']} rejetées")
