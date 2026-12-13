# Catalogue de données Fragrancia

Généré automatiquement par le pipeline (`render_docs.py`). Ne pas modifier à la main.

| Jeu de données | Zone | Format | Source / amont | Responsable | Lignes | Version Delta | Mis à jour (UTC) | Données perso |
|---|---|---|---|---|---|---|---|---|
| `raw.files.ebay/mens_perfume` | raw | parquet | file:ebay/ebay_mens_perfume.csv | Équipe Data (lake) | 1000 |  | 2026-12-08 13:21 | non |
| `raw.files.ebay/womens_perfume` | raw | parquet | file:ebay/ebay_womens_perfume.csv | Équipe Data (lake) | 1000 |  | 2026-12-08 13:21 | non |
| `raw.files.olist/order_items` | raw | parquet | file:olist/olist_order_items_dataset.csv | Équipe Data (lake) | 112650 |  | 2026-12-08 13:21 | non |
| `raw.files.olist/order_payments` | raw | parquet | file:olist/olist_order_payments_dataset.csv | Équipe Data (lake) | 103886 |  | 2026-12-08 13:21 | non |
| `raw.files.olist/order_reviews` | raw | parquet | file:olist/olist_order_reviews_dataset.csv | Équipe Data (lake) | 100000 |  | 2026-12-08 13:21 | non |
| `raw.files.olist/orders` | raw | parquet | file:olist/olist_orders_dataset.csv | Équipe Data (lake) | 99441 |  | 2026-12-08 13:20 | non |
| `raw.files.olist/products` | raw | parquet | file:olist/olist_products_dataset.csv | Équipe Data (lake) | 32951 |  | 2026-12-08 13:21 | non |
| `raw.files.parfumo/perfumes` | raw | parquet | file:parfumo_data_clean.csv | Équipe Data (lake) | 59325 |  | 2026-12-08 13:21 | non |
| `raw.kafka.events` | raw | parquet | kafka:fragrancia.stock-events, kafka:fragrancia.delivery-events | Équipe Stock & Logistique | 2678 |  | 2026-12-08 13:09 | non |
| `raw.mongo.catalog` | raw | parquet | mongodb:market.catalog | Équipe Catalogue | 2000 |  | 2026-12-08 13:20 | non |
| `raw.postgres.inventory/reservations` | raw | parquet | postgresql:inventory.reservations | Équipe Stock & Logistique | 0 |  | 2026-12-08 13:20 | non |
| `raw.postgres.inventory/stock` | raw | parquet | postgresql:inventory.stock | Équipe Stock & Logistique | 2000 |  | 2026-12-08 13:20 | non |
| `raw.postgres.inventory/warehouses` | raw | parquet | postgresql:inventory.warehouses | Équipe Stock & Logistique | 4 |  | 2026-12-08 13:20 | non |
| `raw.postgres.orders/customers` | raw | parquet | postgresql:orders.customers | Équipe Commandes | 3124 |  | 2026-12-08 13:20 | oui |
| `raw.postgres.orders/order_items` | raw | parquet | postgresql:orders.order_items | Équipe Commandes | 3242 |  | 2026-12-08 13:20 | non |
| `raw.postgres.orders/orders` | raw | parquet | postgresql:orders.orders | Équipe Commandes | 3162 |  | 2026-12-08 13:20 | non |
| `raw.postgres.payments/payments` | raw | parquet | postgresql:payments.payments | Équipe Paiement | 3162 |  | 2026-12-08 13:20 | non |
| `staging.catalog` | staging | delta | raw.mongo.catalog | Équipe Catalogue | 2000 | 2 | 2026-12-08 13:22 | non |
| `staging.customers` | staging | delta | raw.postgres.orders/customers | Équipe Commandes | 3124 | 2 | 2026-12-08 13:21 | non |
| `staging.delivery_events` | staging | delta | raw.kafka.events | Équipe Stock & Logistique | 760 | 4 | 2026-12-08 13:09 | non |
| `staging.order_items` | staging | delta | raw.postgres.orders/order_items | Équipe Commandes | 3242 | 2 | 2026-12-08 13:21 | non |
| `staging.orders` | staging | delta | raw.postgres.orders/orders | Équipe Commandes | 3162 | 2 | 2026-12-08 13:21 | non |
| `staging.payments` | staging | delta | raw.postgres.payments/payments | Équipe Paiement | 3162 | 2 | 2026-12-08 13:21 | non |
| `staging.stock` | staging | delta | raw.postgres.inventory/stock | Équipe Stock & Logistique | 2000 | 2 | 2026-12-08 13:22 | non |
| `staging.stock_events` | staging | delta | raw.kafka.events | Équipe Stock & Logistique | 1892 | 6 | 2026-12-08 13:09 | non |
| `staging.warehouses` | staging | delta | raw.postgres.inventory/warehouses | Équipe Stock & Logistique | 4 | 2 | 2026-12-08 13:21 | non |
| `curated.deliveries_latest` | curated | delta | staging.delivery_events | Équipe Stock & Logistique | 669 | 274 | 2026-12-08 13:09 | non |
| `curated.dim_product` | curated | delta | staging.catalog | Équipe Catalogue | 2000 | 2 | 2026-12-08 13:22 | non |
| `curated.fact_order_items` | curated | delta | staging.order_items, curated.fact_orders, curated.dim_product | Équipe Commandes | 3242 | 2 | 2026-12-08 13:22 | non |
| `curated.fact_orders` | curated | delta | staging.orders, staging.order_items, staging.payments, staging.customers | Équipe Commandes | 3162 | 2 | 2026-12-08 13:22 | non |
| `curated.stock_levels` | curated | delta | staging.stock, staging.warehouses | Équipe Stock & Logistique | 2000 | 2 | 2026-12-08 13:22 | non |
| `consumption.alerts_current` | consumption | delta | consumption.warehouse_fill_rate_live | Équipe Stock & Logistique | 2 | 305 | 2026-12-08 13:09 | non |
| `consumption.payment_health_daily` | consumption | delta | staging.payments | Équipe Paiement | 563 | 2 | 2026-12-08 13:23 | non |
| `consumption.sales_by_brand_month` | consumption | delta | curated.fact_order_items | Équipe BI & Marketing | 1287 | 2 | 2026-12-08 13:22 | non |
| `consumption.sales_daily` | consumption | delta | curated.fact_orders | Équipe BI & Marketing | 578 | 2 | 2026-12-08 13:22 | non |
| `consumption.stock_risk` | consumption | delta | curated.stock_levels, curated.fact_order_items | Équipe Stock & Logistique | 2000 | 2 | 2026-12-08 13:23 | non |
| `consumption.top_products_30d` | consumption | delta | curated.fact_order_items | Équipe BI & Marketing | 50 | 2 | 2026-12-08 13:22 | non |
| `consumption.warehouse_fill_rate` | consumption | delta | curated.stock_levels | Équipe Stock & Logistique | 4 | 4 | 2026-12-08 13:23 | non |
| `consumption.warehouse_fill_rate_live` | consumption | delta | curated.stock_levels, staging.stock_events | Équipe Stock & Logistique | 4 | 305 | 2026-12-08 13:09 | non |

## Colonnes par jeu de données

**`staging.catalog`** — catalog typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`product_id` (int), `name` (string), `category` (string), `price_cents` (int), `status` (string), `tags` (array<string>), `description` (string), `brand` (string), `concentration` (string), `size_ml` (int), `accords` (array<string>), `notes_top` (array<string>), `notes_heart` (array<string>), `notes_base` (array<string>), `perfumers` (array<string>), `rating_value` (double), `rating_count` (int), `release_year` (int), `price_source` (string), `indexed_at` (timestamp), `_ingested_at` (timestamp)

**`staging.customers`** — customers typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`id` (int), `customer_key` (string), `_ingested_at` (timestamp)

**`staging.delivery_events`** — Événements de livraison validés et dédoublonnés

`event_id` (string), `order_id` (int), `warehouse_id` (int), `status` (string), `event_time` (timestamp), `_kafka_partition` (int), `_kafka_offset` (bigint), `_ingested_at` (timestamp)

**`staging.order_items`** — order_items typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`id` (int), `order_id` (int), `product_id` (int), `quantity` (int), `unit_price_cents` (int), `_ingested_at` (timestamp)

**`staging.orders`** — orders typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`id` (int), `customer_id` (int), `status` (string), `total_cents` (int), `created_at` (timestamp), `_ingested_at` (timestamp)

**`staging.payments`** — payments typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`id` (int), `order_id` (int), `amount_cents` (int), `status` (string), `created_at` (timestamp), `_ingested_at` (timestamp)

**`staging.stock`** — stock typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`product_id` (int), `warehouse_id` (int), `quantity` (int), `_ingested_at` (timestamp)

**`staging.stock_events`** — Mouvements de stock validés et dédoublonnés

`event_id` (string), `event_type` (string), `product_id` (int), `warehouse_id` (int), `quantity_delta` (int), `event_time` (timestamp), `_kafka_partition` (int), `_kafka_offset` (bigint), `_ingested_at` (timestamp)

**`staging.warehouses`** — warehouses typé, dédoublonné, contrôlé (pseudonymisé si données personnelles)

`id` (int), `name` (string), `capacity_units` (int), `_ingested_at` (timestamp)

**`curated.deliveries_latest`** — Dernier statut de livraison par commande

`order_id` (int), `warehouse_id` (int), `delivery_status` (string), `status_time` (timestamp)

**`curated.dim_product`** — Produits (une ligne par product_id)

`product_id` (int), `name` (string), `brand` (string), `category` (string), `concentration` (string), `size_ml` (int), `price_cents` (int), `status` (string), `rating_value` (double), `rating_count` (int), `release_year` (int), `indexed_at` (timestamp)

**`curated.fact_order_items`** — Une ligne par ligne de commande, enrichie du produit

`order_id` (int), `product_id` (int), `product_name` (string), `brand` (string), `category` (string), `quantity` (int), `unit_price_cents` (int), `line_total_cents` (int), `order_date` (date), `status` (string), `is_revenue` (boolean), `product_known` (boolean)

**`curated.fact_orders`** — Une ligne par commande, avec paiement et client pseudonymisé

`order_id` (int), `customer_id` (int), `customer_key` (string), `status` (string), `total_cents` (int), `lines_count` (bigint), `units` (bigint), `payment_status` (string), `payment_amount_cents` (int), `created_at` (timestamp), `order_date` (date), `is_revenue` (boolean)

**`curated.stock_levels`** — Stock par produit avec entrepôt et capacité

`product_id` (int), `warehouse_id` (int), `warehouse_name` (string), `quantity` (int), `capacity_units` (int)

**`consumption.alerts_current`** — Entrepôts actuellement en alerte

`warehouse_id` (int), `warehouse_name` (string), `capacity_units` (int), `units_snapshot` (bigint), `units_delta` (bigint), `events_applied` (bigint), `last_event_time` (timestamp), `units_in_stock` (bigint), `fill_rate_pct` (double), `alert` (boolean), `status` (string), `snapshot_at` (timestamp), `computed_at` (timestamp)

**`consumption.payment_health_daily`** — Paiements et taux de refus par jour

`payment_date` (date), `payments_count` (bigint), `refused_count` (bigint), `refunded_count` (bigint), `refusal_rate_pct` (double)

**`consumption.sales_by_brand_month`** — Ventes par mois, marque et catégorie

`month` (date), `brand` (string), `category` (string), `units` (bigint), `revenue_cents` (bigint)

**`consumption.sales_daily`** — Commandes, chiffre d'affaires et panier moyen par jour

`order_date` (date), `orders_count` (bigint), `revenue_cents` (bigint), `revenue_orders` (bigint), `payment_failed_orders` (bigint), `avg_basket_cents` (double)

**`consumption.stock_risk`** — Couverture de stock en jours et niveau de risque de rupture

`product_id` (int), `warehouse_id` (int), `warehouse_name` (string), `quantity` (int), `units_30d` (bigint), `days_of_cover` (double), `risk_level` (string)

**`consumption.top_products_30d`** — Top 50 produits par chiffre d'affaires sur les 30 derniers jours de données

`product_id` (int), `product_name` (string), `brand` (string), `units` (bigint), `revenue_cents` (bigint), `rank` (int)

**`consumption.warehouse_fill_rate`** — Taux de remplissage par entrepôt, alerte au-dessus de 90 %

`warehouse_id` (int), `warehouse_name` (string), `capacity_units` (int), `units_in_stock` (bigint), `fill_rate_pct` (double), `alert` (boolean), `status` (string)

**`consumption.warehouse_fill_rate_live`** — Taux de remplissage en quasi temps réel, alerte au-dessus de 90 %

`warehouse_id` (int), `warehouse_name` (string), `capacity_units` (int), `units_snapshot` (bigint), `units_delta` (bigint), `events_applied` (bigint), `last_event_time` (timestamp), `units_in_stock` (bigint), `fill_rate_pct` (double), `alert` (boolean), `status` (string), `snapshot_at` (timestamp), `computed_at` (timestamp)
