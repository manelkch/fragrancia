"""Zone CURATED : modèle métier propre, croisé entre domaines (jointures autorisées dans le lake).

Passage staging -> curated : seules les données déjà validées et pseudonymisées sont lues ; on ajoute les
jointures (commande + lignes + paiement + client, ligne + produit, stock + entrepôt).
"""
from __future__ import annotations

from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from fragrancia_lake import catalog, quality
from fragrancia_lake.datasets import OWNERS
from fragrancia_lake.lakeio import read_table, write_table

# Statuts qui comptent dans le chiffre d'affaires (une commande annulée ou en échec de paiement n'en fait pas partie).
REVENUE_STATUSES = ("PAID", "PREPARING", "SHIPPED", "DELIVERED")


def build_dim_product(cat: DataFrame) -> DataFrame:
    return cat.select("product_id", "name", "brand", "category", "concentration", "size_ml", "price_cents",
                      "status", "rating_value", "rating_count", "release_year", "indexed_at")


def build_fact_orders(orders: DataFrame, items: DataFrame, payments: DataFrame, customers: DataFrame) -> DataFrame:
    lines = items.groupBy("order_id").agg(F.count("*").alias("lines_count"), F.sum("quantity").alias("units"))
    latest = Window.partitionBy("order_id").orderBy(F.col("created_at").desc(), F.col("id").desc())
    pay = (payments.withColumn("_rn", F.row_number().over(latest)).filter("_rn = 1")
           .select("order_id", F.col("status").alias("payment_status"),
                   F.col("amount_cents").alias("payment_amount_cents")))
    cust = customers.select(F.col("id").alias("customer_id"), "customer_key")
    return (
        orders.join(cust, "customer_id", "left")
        .join(lines, orders["id"] == lines["order_id"], "left").drop(lines["order_id"])
        .join(pay, orders["id"] == pay["order_id"], "left").drop(pay["order_id"])
        .select(
            orders["id"].alias("order_id"), "customer_id", "customer_key", "status", "total_cents",
            F.coalesce("lines_count", F.lit(0)).alias("lines_count"), F.coalesce("units", F.lit(0)).alias("units"),
            "payment_status", "payment_amount_cents", F.col("created_at"), F.to_date("created_at").alias("order_date"),
            F.col("status").isin(*REVENUE_STATUSES).alias("is_revenue"),
        )
    )


def build_fact_order_items(items: DataFrame, fact_orders: DataFrame, dim_product: DataFrame) -> DataFrame:
    o = fact_orders.select("order_id", "order_date", "status", "is_revenue")
    p = dim_product.select("product_id", "name", "brand", "category")
    return (
        items.join(o, "order_id", "left").join(p, "product_id", "left")
        .select(
            "order_id", "product_id", F.col("name").alias("product_name"), "brand", "category", "quantity",
            "unit_price_cents", (F.col("quantity") * F.col("unit_price_cents")).alias("line_total_cents"),
            "order_date", "status", "is_revenue",
            F.col("name").isNotNull().alias("product_known"),  # ADR-002 : le lien product_id n'est vérifié par aucune base
        )
    )


def build_stock_levels(stock: DataFrame, warehouses: DataFrame) -> DataFrame:
    w = warehouses.select(F.col("id").alias("warehouse_id"), F.col("name").alias("warehouse_name"), "capacity_units")
    return stock.join(w, "warehouse_id", "left").select(
        "product_id", "warehouse_id", "warehouse_name", "quantity", "capacity_units")


def orphan_report(fact_items: DataFrame, run_id: str) -> dict:
    total = fact_items.count()
    orphans = fact_items.filter(~F.col("product_known")).count()
    return {
        "run_id": run_id, "dataset": "curated.fact_order_items", "zone": "curated", "total_rows": total,
        "rejected_rows": orphans, "pass_rate": round(100.0 * (total - orphans) / total, 2) if total else 100.0,
        "rules": '{"known_product:product_id": %d}' % orphans, "action": "flagged (product_known = false)",
        "checked_at": datetime.now(timezone.utc),
    }


def run(spark: SparkSession, run_id: str) -> None:
    s = {n: read_table(spark, "staging", n) for n in
         ("customers", "orders", "order_items", "payments", "warehouses", "stock", "catalog")}
    dim_product = build_dim_product(s["catalog"])
    fact_orders = build_fact_orders(s["orders"], s["order_items"], s["payments"], s["customers"])
    fact_items = build_fact_order_items(s["order_items"], fact_orders, dim_product)
    stock_levels = build_stock_levels(s["stock"], s["warehouses"])

    tables = {
        "dim_product": (dim_product, ["staging.catalog"], "catalog", "Produits (une ligne par product_id)"),
        "fact_orders": (fact_orders, ["staging.orders", "staging.order_items", "staging.payments",
                                      "staging.customers"], "orders", "Une ligne par commande, avec paiement et client pseudonymisé"),
        "fact_order_items": (fact_items, ["staging.order_items", "curated.fact_orders", "curated.dim_product"],
                             "orders", "Une ligne par ligne de commande, enrichie du produit"),
        "stock_levels": (stock_levels, ["staging.stock", "staging.warehouses"], "inventory",
                         "Stock par produit avec entrepôt et capacité"),
    }
    for name, (df, upstream, domain, desc) in tables.items():
        write_table(df, "curated", name)
        catalog.register(spark, dataset=f"curated.{name}", zone="curated", table=name,
                         df=read_table(spark, "curated", name), source_system="lake", upstream=upstream,
                         owner=OWNERS[domain], description=desc, run_id=run_id)
        print(f"  curated/{name} écrit")
    quality.save_report(spark, orphan_report(read_table(spark, "curated", "fact_order_items"), run_id))
