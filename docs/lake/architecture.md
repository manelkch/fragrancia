# Architecture du data lake (volet 2)

```mermaid
flowchart LR
  subgraph Sources
    PG[(PostgreSQL<br/>orders · payments · inventory)]
    MG[(MongoDB<br/>catalog)]
    CSV[Fichiers CSV<br/>Olist · eBay · Parfumo]
    KF[[Kafka<br/>stock · livraisons]]
  end
  subgraph "MinIO — Lakehouse"
    RAW["raw<br/>Parquet brut, par jour d'ingestion"]
    STG["staging<br/>Delta · typé · contrôlé · PII protégées"]
    CUR["curated<br/>Delta · modèle métier"]
    CON["consumption<br/>Delta · agrégats + live"]
    REJ["staging/_rejects<br/>lignes en erreur"]
    GOV["consumption/governance<br/>catalogue · rapports qualité"]
  end
  PG -->|JDBC, lake_reader| RAW
  MG -->|pymongo| RAW
  CSV --> RAW
  KF -->|Spark Structured Streaming| RAW
  RAW -->|Spark : types, dédoublonnage, pseudonymisation, qualité| STG
  STG --> REJ
  STG -->|jointures entre domaines| CUR
  CUR -->|agrégats| CON
  CON --> API[API / tableau de bord]
  STG & CUR & CON -.-> GOV
```

## Les 4 zones et les règles de passage

| Zone | Contenu | Format | Écrit par | Passe à la zone suivante quand… |
|---|---|---|---|---|
| **raw** | Copie brute des sources + métadonnées (`_ingested_at`, `_source_system`, `_ingestion_date`). Aucune transformation. Contient encore les données personnelles. | Parquet, partitionné par jour ; bucket versionné | `raw_ingest` | …l'extraction est terminée. Le staging lit la dernière extraction. |
| **staging** | Données typées, dédoublonnées, **email remplacé par un code, nom supprimé**. | Delta | `staging` | …chaque ligne a passé les règles qualité (pas de valeur vide, pas de doublon, valeurs dans les bornes). Les lignes en erreur vont dans `staging/_rejects`. |
| **curated** | Modèle métier : `dim_product`, `fact_orders`, `fact_order_items`, `stock_levels` (jointures entre domaines). | Delta | `curated` | …la table est construite uniquement à partir de staging (donc sans donnée personnelle). |
| **consumption** | Agrégats : ventes par jour, top produits, risque de rupture, taux de remplissage des entrepôts, santé des paiements. | Delta | `consumption` | Zone finale : lue par l'API, la BI et le tableau de bord. |

Les tables de gouvernance sont dans `consumption/governance/` : `catalog` (d'où vient chaque jeu, responsable, date
de mise à jour, version Delta, lignage `upstream`) et `quality_runs` (un rapport par jeu et par exécution).
`render_docs.py` en tire `data_catalog.md` et `quality_report.md` dans ce dossier.

## Indicateurs métier calculés

- **Taux de remplissage d'un entrepôt** = unités en stock ÷ capacité ; alerte et statut « saturation proche » au-dessus de 90 %.
- **Risque de rupture** = stock ÷ ventes moyennes des 30 derniers jours : `RUPTURE` (0), `CRITIQUE` (< 7 jours), `BAS` (< 14 jours), `OK`.
- **Chiffre d'affaires** : commandes `PAID`, `PREPARING`, `SHIPPED`, `DELIVERED` (pas les annulées ni les paiements en échec).
- Les périodes « 30 derniers jours » se calculent depuis le **dernier jour présent dans les données**, pas depuis la date du jour.

## Protection des données personnelles

Seul le job d'ingestion lit le bucket raw. À l'entrée du staging : `email` → `customer_key` = `cus_` + 16 premiers
caractères de SHA-256(`PII_SALT` + email normalisé) ; `name` est supprimé. Le schéma `auth` n'est jamais ingéré.

## Streaming (Kafka → lake)

Deux topics (`fragrancia.stock-events`, `fragrancia.delivery-events`, contrat : [`contracts/events.md`](../../contracts/events.md)).

1. **Kafka → raw** : messages bruts (clé, valeur JSON, partition, offset) en Parquet dans `raw/kafka`, avec checkpoint.
2. **raw → staging** : JSON parsé, validé (mêmes règles qualité que le batch), dédoublonné par `event_id` → `staging/stock_events`, `staging/delivery_events`. Messages invalides → `staging/_rejects/…` avec le texte brut.
3. **Indicateurs live** (recalculés toutes les 30 s) : `consumption/warehouse_fill_rate_live` = snapshot du batch + mouvements reçus depuis ; `consumption/alerts_current` = entrepôts au-dessus de 90 % ; `curated/deliveries_latest` = dernier statut de chaque commande.

Garantie : exactly-once effectif (au moins une fois + dédoublonnage), voir [ADR-006](../adr/ADR-006-streaming-kafka-lake.md).

## Pas encore fait

Compaction Delta (`OPTIMIZE`) ; politique d'accès MinIO sur le raw ; métriques du flux dans Prometheus/Grafana (lag, débit) : à brancher avec le volet 3/4 ; le vrai producteur d'événements (aujourd'hui un simulateur).
