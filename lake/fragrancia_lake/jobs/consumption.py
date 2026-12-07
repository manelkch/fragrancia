"""Zone CONSUMPTION : tables d'agrégats prêtes pour les équipes (BI, marketing, logistique) et pour l'API.

Passage curated -> consumption : calcul d'indicateurs métier à partir du curated uniquement.
Date de référence = dernier jour présent dans les données (et non la date du jour), pour que les
indicateurs « 30 derniers jours » restent cohérents avec un jeu de données historique.
"""
from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from fragrancia_lake import catalog
from fragrancia_lake.datasets import OWNERS
from fragrancia_lake.lakeio import read_table, write_table

SATURATION_THRESHOLD_PCT = 90.0   # énoncé : alerte au-dessus de 90 %
CRITICAL_DAYS, LOW_DAYS = 7, 14


def build_sales_daily(fact_orders: DataFrame) -> DataFrame:
    return (
        fact_orders.groupBy("order_date").agg(
            F.count("*").alias("orders_count"),
            F.sum(F.when(F.col("is_revenue"), F.col("total_cents")).otherwise(0)).alias("revenue_cents"),
            F.sum(F.col("is_revenue").cast("int")).alias("revenue_orders"),
            F.sum((F.col("status") == "PAYMENT_FAILED").cast("int")).alias("payment_failed_orders"),
        )
        .withColumn("avg_basket_cents",
                    F.when(F.col("revenue_orders") > 0, F.round(F.col("revenue_cents") / F.col("revenue_orders"))))
        .orderBy("order_date")
    )


def build_sales_by_brand_month(fact_items: DataFrame) -> DataFrame:
    return (
        fact_items.filter("is_revenue")
        .groupBy(F.date_trunc("month", "order_date").cast("date").alias("month"), "brand", "category")
        .agg(F.sum("quantity").alias("units"), F.sum("line_total_cents").alias("revenue_cents"))
    )


def build_top_products_30d(fact_items: DataFrame, limit: int = 50) -> DataFrame:
    ref = fact_items.agg(F.max("order_date")).collect()[0][0]
    recent = fact_items.filter("is_revenue").filter(F.col("order_date") > F.date_sub(F.lit(ref), 30))
    ranked = (
        recent.groupBy("product_id", "product_name", "brand")
        .agg(F.sum("quantity").alias("units"), F.sum("line_total_cents").alias("revenue_cents"))
    )
    return ranked.withColumn("rank", F.row_number().over(Window.orderBy(F.col("revenue_cents").desc()))) \
                 .filter(F.col("rank") <= limit)


def build_stock_risk(stock_levels: DataFrame, fact_items: DataFrame) -> DataFrame:
    ref = fact_items.agg(F.max("order_date")).collect()[0][0]
    sold = (fact_items.filter("is_revenue").filter(F.col("order_date") > F.date_sub(F.lit(ref), 30))
            .groupBy("product_id").agg(F.sum("quantity").alias("units_30d")))
    df = stock_levels.join(sold, "product_id", "left").fillna({"units_30d": 0})
    df = df.withColumn("days_of_cover",
                       F.when(F.col("units_30d") > 0, F.round(F.col("quantity") / (F.col("units_30d") / 30.0), 1)))
    return df.select(
        "product_id", "warehouse_id", "warehouse_name", "quantity", "units_30d", "days_of_cover",
        F.when(F.col("quantity") == 0, "RUPTURE")
        .when(F.col("days_of_cover") < CRITICAL_DAYS, "CRITIQUE")
        .when(F.col("days_of_cover") < LOW_DAYS, "BAS")
        .otherwise("OK").alias("risk_level"),
    )


def build_warehouse_fill_rate(stock_levels: DataFrame) -> DataFrame:
    return (
        stock_levels.groupBy("warehouse_id", "warehouse_name", "capacity_units")
        .agg(F.sum("quantity").alias("units_in_stock"))
        .withColumn("fill_rate_pct", F.round(100.0 * F.col("units_in_stock") / F.col("capacity_units"), 1))
        .withColumn("alert", F.col("fill_rate_pct") > SATURATION_THRESHOLD_PCT)
        .withColumn("status", F.when(F.col("alert"), "saturation proche").otherwise("normal"))
        .orderBy("warehouse_id")
    )


def build_payment_health_daily(payments: DataFrame) -> DataFrame:
    return (
        payments.groupBy(F.to_date("created_at").alias("payment_date")).agg(
            F.count("*").alias("payments_count"),
            F.sum((F.col("status") == "REFUSED").cast("int")).alias("refused_count"),
            F.sum((F.col("status") == "REFUNDED").cast("int")).alias("refunded_count"),
        )
        .withColumn("refusal_rate_pct", F.round(100.0 * F.col("refused_count") / F.col("payments_count"), 2))
        .orderBy("payment_date")
    )


def run(spark: SparkSession, run_id: str) -> None:
    fact_orders = read_table(spark, "curated", "fact_orders")
    fact_items = read_table(spark, "curated", "fact_order_items")
    stock_levels = read_table(spark, "curated", "stock_levels")
    payments = read_table(spark, "staging", "payments")

    tables = {
        "sales_daily": (build_sales_daily(fact_orders), ["curated.fact_orders"], "bi",
                        "Commandes, chiffre d'affaires et panier moyen par jour"),
        "sales_by_brand_month": (build_sales_by_brand_month(fact_items), ["curated.fact_order_items"], "bi",
                                 "Ventes par mois, marque et catégorie"),
        "top_products_30d": (build_top_products_30d(fact_items), ["curated.fact_order_items"], "bi",
                             "Top 50 produits par chiffre d'affaires sur les 30 derniers jours de données"),
        "stock_risk": (build_stock_risk(stock_levels, fact_items), ["curated.stock_levels", "curated.fact_order_items"],
                       "inventory", "Couverture de stock en jours et niveau de risque de rupture"),
        "warehouse_fill_rate": (build_warehouse_fill_rate(stock_levels), ["curated.stock_levels"], "inventory",
                                "Taux de remplissage par entrepôt, alerte au-dessus de 90 %"),
        "payment_health_daily": (build_payment_health_daily(payments), ["staging.payments"], "payments",
                                 "Paiements et taux de refus par jour"),
    }
    for name, (df, upstream, domain, desc) in tables.items():
        write_table(df, "consumption", name)
        catalog.register(spark, dataset=f"consumption.{name}", zone="consumption", table=name,
                         df=read_table(spark, "consumption", name), source_system="lake", upstream=upstream,
                         owner=OWNERS[domain], description=desc, run_id=run_id)
        print(f"  consumption/{name} écrit")
