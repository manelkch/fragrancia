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

## Qui accède à quoi dans MinIO

| Compte | Lecture | Écriture | Usage |
|---|---|---|---|
| Administrateur (`MINIO_ROOT_USER`) | toutes les zones | toutes les zones | jobs du lake (batch, streaming, entretien) |
| `MINIO_LAKE_READER_USER` (politique `lake-reader`) | `curated`, `consumption` | aucune | API du tableau de bord, analystes |

Le bucket `raw` contient encore l'email et le nom des clients (ils ne sont retirés qu'à l'entrée de `staging`) : aucun
consommateur n'y a accès. Le service `minio-access` crée la politique et le compte à chaque `docker compose up`, puis
vérifie les trois règles (lecture de `consumption` autorisée, lecture de `raw` refusée, écriture refusée).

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
3. **Indicateurs live** (recalculés toutes les 5 s) : `consumption/warehouse_fill_rate_live` = snapshot du batch + mouvements reçus depuis ; `consumption/alerts_current` = entrepôts au-dessus de 90 % ; `curated/deliveries_latest` = dernier statut de chaque commande.

Garantie : exactly-once effectif (au moins une fois + dédoublonnage), voir [ADR-007](../adr/ADR-007-streaming-kafka-lake.md).

**Démarrage :** raw → staging ne démarre qu'une fois que Kafka → raw a validé son premier lot (fichier de lot dans
`raw/kafka/_spark_metadata`). Lancée plus tôt, la lecture en continu ratait des paquets entiers (constaté puis corrigé,
test de non-régression `test_aucun_paquet_perdu_au_demarrage_des_deux_flux`).

## Surveillance du flux : latence événement → écran

Cible indicative de l'énoncé pour la logistique : **p95 < 5 s** entre l'événement et l'écran.

**Ce qui réduit la latence :**
- un lot toutes les 2 s (`STREAM_TRIGGER`), événements horodatés à la milliseconde ;
- **indicateurs calculés en incrémental** : la photo du stock et les totaux par entrepôt restent en mémoire ; à chaque
  mise à jour, seuls les nouveaux mouvements sont lus. Aucun calcul tant que rien n'arrive : le service le sait par la
  progression du flux, sans lire MinIO. La photo n'est relue que si le batch en a pris une nouvelle (vérifié chaque minute) ;
- **rapports qualité regroupés** (une écriture par minute au lieu de deux par lot) : chaque écriture Delta sur MinIO
  coûte une à deux secondes ;
- Spark réglé pour de petits lots (2 partitions, 2 Go).

**Mesure :** à chaque mise à jour, chaque mouvement de stock devenu visible est mesuré
(`latence = écriture de la table live − event_time`) et stocké dans `consumption/monitoring/stream_latency_events`.
`stream_check` affiche la médiane, le p95 et le maximum sur 10 minutes. Les logs de `lake-stream` affichent, chaque
minute, la durée de chaque étape, le **lag Kafka** (messages publiés pas encore lus) et la latence.

**Limite :** une écriture Delta sur MinIO garde un coût incompressible de l'ordre de la seconde, et le flux passe par
deux étapes (Kafka → raw → staging). Le lake est le chemin **durable** (historique, qualité, retour arrière) ; le
chemin **chaud**, sous la seconde, est le traitement en mémoire du volet 4 (Spark Structured Streaming sur Kafka,
fenêtres et watermark). La valeur mesurée et l'écart à la cible sont reportés dans l'ADR-007.

## Entretien des tables Delta

`python -m fragrancia_lake.jobs.maintenance` :
- **`OPTIMIZE`** regroupe les petits fichiers ;
- **`VACUUM`** supprime les fichiers des versions de plus de 7 jours.

Le streaming crée un fichier par lot, et la table live une version toutes les 5 s : sans entretien, les lectures
ralentissent. Le retour arrière reste possible sur 7 jours (`MAINTENANCE_RETENTION_HOURS`).

## Pas encore fait

- Métriques du flux dans Prometheus et Grafana (lag Kafka, débit) : à brancher avec les volets 3 et 4 ;
- le vrai producteur d'événements (aujourd'hui, un simulateur au format de `contracts/events.md`) ;
- l'entretien Delta lancé à la main : il serait à planifier (une fois par jour).
