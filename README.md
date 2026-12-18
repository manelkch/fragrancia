# fragrancia

[![Tests volet 3](https://github.com/manelkch/fragrancia/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/manelkch/fragrancia/actions/workflows/tests.yml)
[![Tests volets 1, 2 et 4](https://github.com/manelkch/fragrancia/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/manelkch/fragrancia/actions/workflows/ci.yml)

## Contexte

Fragrancia est une marketplace de parfums (flacons neufs, testeurs, coffrets, décants) vendus par des vendeurs tiers. La plateforme data est découpée en quatre volets, présentés ci-dessous dans l'ordre : 1) stockage des données (SQL et NoSQL), 2) data lake, 3) microservices et API, 4) traitement temps réel. Le démarrage de l'ensemble se trouve dans la section du volet 3.

## Volet 1 : stockage des données

Contraintes, index, commandes partitionnées par mois, un rôle PostgreSQL par service, sauvegardes testées.
Tout est décrit, avec les commandes de démo, dans [`docs/volet1/README.md`](docs/volet1/README.md).
Nécessite `ORDERS_DB_PASSWORD`, `PAYMENTS_DB_PASSWORD`, `INVENTORY_DB_PASSWORD` et `AUTH_DB_PASSWORD` dans `.env`.

## Volet 2 : data lake (SILO + Delta + Spark)

> **SILO** (image `pgsty/silo`) a remplacé l'image MinIO : même API S3, même console et même client `mc`, donc aucun changement de code. Les noms techniques hérités de MinIO sont gardés (service `minio`, variables `MINIO_*`, dossier `lake/minio/`) pour ne pas casser les `.env` existants.

Zones `raw → staging → curated → consumption` sur SILO. Mode d'emploi : [`lake/README.md`](lake/README.md) ·
architecture : [`docs/lake/architecture.md`](docs/lake/architecture.md) · choix : [ADR-006](docs/adr/ADR-006-lakehouse-minio-delta-spark.md).
Nécessite `LAKE_DB_PASSWORD` et `PII_SALT` dans `.env`. Lancer le pipeline :
`docker compose --profile lake run --rm lake-batch`. Streaming Kafka → lake : `docker compose --profile lake up -d lake-stream`
(contrat des événements : [`contracts/events.md`](contracts/events.md), [ADR-007](docs/adr/ADR-007-streaming-kafka-lake.md)).

## Volet 3 : microservices et API

### Tout démarrer (Docker)

```bash
cp .env.example .env
docker compose up -d --build
bash data/generator/load.sh
```

1. Copier le modèle `.env.example` en `.env`, puis remplir les valeurs.
2. Démarrer tout : bases, Kafka, SILO, les 6 services, la gateway et le temps réel (volet 4).
3. La première fois seulement : charger les données générées (script du volet 1).

- **Gateway (point d'entrée unique) : http://localhost:8080** — l'application (front) et les API `/v1` — tableau de bord Traefik : http://localhost:8081
- Se connecter : `POST http://localhost:8080/v1/auth/login` avec `{"email": "admin@fragrancia.test", "password": "<DEMO_PASSWORD>"}`,
  puis envoyer `Authorization: Bearer <access_token>` à chaque appel.
- La gateway vérifie le jeton (auprès du service Auth), limite les appels (20/s par IP ; login : 5/min) et
  oriente vers le bon service. Les services ne sont pas publiés : on ne les joint que par la gateway.

| Chemin (via la gateway) | Service |
|---|---|
| `/v1/auth/*`, `/v1/admin/*` | Auth |
| `/v1/warehouses`, `/v1/inventory/*` | Stock |
| `/v1/payments/*` | Paiement |
| `/v1/graphql` | Catalogue (GraphQL) |
| `/v1/orders`, `/v1/dashboard/summary` | Commandes (et chiffres d'un jour, lus en base) |
| `/v1/dashboard/live` | Dashboard : chiffres et alertes calculés en continu depuis Kafka (volet 4) |
| `/v1/dashboard/warehouses` | Dashboard : taux de remplissage des entrepôts lus dans le Data Lake (onglet Logistique ; repli du front sur `/v1/warehouses` si le lake ne répond pas). Lancer `lake-batch` puis `lake-stream` |

### Front (application des équipes)

**Avec Docker** (rien à faire de plus) : `docker compose up` construit aussi le front ; il est servi par la gateway sur
**http://localhost:8080** (pages du front sur `/`, API sur `/v1`).

**Pour développer le front** (rechargement automatique) :

```bash
cd frontend
npm install
npm run dev
```

Puis http://localhost:5173 (détails dans `frontend/README.md`). Les 6 onglets lisent les vraies API via la gateway ;
les alertes en direct (Vue d'ensemble) et le pipeline Kafka (Observabilité) viennent du volet 4.

### Observabilité

| Outil | Adresse | Ce qu'on y voit |
|---|---|---|
| Grafana | http://localhost:3000 | tableau « Fragrancia - Microservices » : services joignables, circuits, requêtes/s, p95, 4xx/5xx, commandes par statut, 429 de la gateway (lecture sans compte) |
| Prometheus | http://localhost:9090/alerts | alertes `ServiceDegrade` (circuit ouvert), `ServiceArrete` (service injoignable 15 s), `TropDErreurs500` |
| Jaeger | http://localhost:16686 | traces OpenTelemetry : le parcours d'une requête à travers les services |
| Traefik | http://localhost:8081 | routes, middlewares et services de la gateway |

Chaque service expose `/metrics` (réseau interne). Les logs ont la forme
`date niveau [service] logger trace=<id> : message` : l'identifiant de trace permet de retrouver la requête dans Jaeger.

### Développer un service en local (sans Docker)

| Service | Port | Contrat | Base | Lancer | Tester |
|---|---|---|---|---|---|
| Paiement | 8004 | `contracts/payments.yaml` | PostgreSQL, schéma `payments` | `cd services/payments && uvicorn app.main:app --reload --port 8004` | `cd services/payments && python -m pytest -v` |
| Stock | 8003 | `contracts/inventory.yaml` | PostgreSQL, schéma `inventory` | `cd services/inventory && uvicorn app.main:app --reload --port 8003` | `cd services/inventory && python -m pytest -v` |
| Commandes | 8001 | `contracts/orders.yaml` | PostgreSQL, schéma `orders` | `cd services/orders && uvicorn app.main:app --reload --port 8001` | `cd services/orders && python -m pytest -v` |
| Auth | 8005 | `contracts/auth.yaml` | PostgreSQL, schéma `auth` | `cd services/auth && uvicorn app.main:app --reload --port 8005` | `cd services/auth && python -m pytest -v` |
| Catalogue (GraphQL) | 8002 | `contracts/catalog.graphql` | MongoDB, base `market`, collection `catalog` | `cd services/catalog && uvicorn app.main:app --reload --port 8002` | `cd services/catalog && python -m pytest -v` |
| Assistant — studio campagnes (bonus RAG) | 8006 | `contracts/assistant.yaml` | aucune (index en mémoire + volume ; embeddings locaux, réponse Google Gemini gratuit) | `cd services/assistant && uvicorn app.main:app --reload --port 8006` | `cd services/assistant && python -m pytest -v` |

Prérequis : `.venv` activé, `pip install -r services/<service>/requirements-dev.txt`, Docker ouvert (bases et tests).
Le `pip install` se lance **depuis le dossier du service** (`cd services/<service>`) : il installe aussi
`services/common` (jetons JWT et `require_roles`), partagé par tous les services.
Le `.env` doit contenir `JWT_SECRET` (au moins 32 caractères aléatoires).

**Sécurité :** toutes les routes demandent un jeton (`Authorization: Bearer ...`), obtenu par
`POST /v1/auth/login` ; jeton de 15 min (sub, roles, exp). **Exceptions publiques :** le login et la **lecture du
catalogue** (`/v1/graphql`, pour les clients non connectés ; un jeton fourni est quand même vérifié, et les
modifications exigent admin ou catalog_manager).
**Clients (rôle `customer`) :** boutique accessible depuis la page de connexion (« Parcourir la boutique sans
compte ») ; pour commander, connexion avec un compte client (démo : `lucie.marie@example.com`,
`andre.traore@example.com`, mot de passe `DEMO_PASSWORD`). Un client commande pour lui-même (son `customer_id` est
déduit de son jeton) et ne lit que ses commandes (celle d'un autre : 403, refus écrit dans les logs). 401 sans jeton ou jeton invalide, 403 si le rôle ne
suffit pas (matrice des droits des consignes) ; chaque refus est écrit dans les logs. Commandes appelle Stock,
Paiement et Catalogue avec le compte technique `svc-orders@fragrancia.test` (rôle `service_account`).
Documentation interactive d'un service lancé : `http://localhost:<port>/docs`.

## Volet 4 : traitement temps réel (Kafka + Spark Structured Streaming)

Les services écrivent leurs événements dans une **outbox**, dans la même transaction que la commande. Un relais les
publie dans Kafka, puis un job **Spark Structured Streaming** calcule en continu les chiffres du jour et les
alertes :
- les traitements : fenêtres, watermark de 30 s, dédoublonnage par `event_id`, état gardé dans le checkpoint ;
- les quatre alertes : rupture proche, échecs de paiement, pic de commandes, panier abandonné.

Les résultats vont dans PostgreSQL (schéma `realtime`), lus par `GET /v1/dashboard/live` (alertes en direct de l'onglet Vue d'ensemble)
et par le tableau Grafana **Fragrancia - Temps réel** (débit, lag, latence, erreurs).

Pour aller plus loin :
- démarrage, démo et panne volontaire : [`realtime/README.md`](realtime/README.md) ;
- choix et garanties (exactly-once) : [ADR-009](docs/adr/ADR-009-temps-reel-outbox-spark.md) ;
- format des messages : [`contracts/events.md`](contracts/events.md).

Nécessite `OUTBOX_RELAY_DB_PASSWORD`, `REALTIME_DB_PASSWORD` et `DASHBOARD_DB_PASSWORD` dans `.env`. Pour lancer
le trafic de démo : `docker compose run --rm realtime-simulator traffic`.

## Intégration continue

Deux workflows GitHub Actions, lancés à chaque push sur `main` ou `volet3` et sur chaque pull request
(résultats : onglet **Actions** du dépôt) :

- **Tests volet 3** ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)) :
  - tests des 6 services, dont dashboard (Python 3.12, bases jetables testcontainers) ;
  - front : vérification ESLint et compilation (`npm run build`) ;
  - validation des contrats OpenAPI et de `docker-compose.yml`.
- **Tests volets 1, 2 et 4** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) :
  - schéma PostgreSQL : contraintes, partitions, index, rôles par service et du temps réel, sur un vrai
    PostgreSQL 16 ;
  - data lake : batch, streaming, qualité, latence, Spark en local ;
  - temps réel : fenêtres, watermark, exactly-once, reprise après panne, alertes, outbox.
