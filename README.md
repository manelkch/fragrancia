# fragrancia

[![Tests volet 3](https://github.com/manelkch/fragrancia/actions/workflows/tests.yml/badge.svg?branch=volet3)](https://github.com/manelkch/fragrancia/actions/workflows/tests.yml)

## Volet 3 : microservices et API

### Tout démarrer (Docker)

```bash
cp .env.example .env
docker compose up -d --build
bash data/generator/load.sh
```

1. Copier le modèle `.env.example` en `.env`, puis remplir les valeurs.
2. Démarrer tout : bases, Kafka, MinIO, les 5 services et la gateway.
3. La première fois seulement : charger les données générées (script du volet 1).

- **Gateway (point d'entrée unique) : http://localhost:8080** — l'application (front) et les API `/v1` — tableau de bord Traefik : http://localhost:8081
- Se connecter : `POST http://localhost:8080/v1/auth/login` avec `{"email": "admin@fragrancia.test", "password": "<DEMO_PASSWORD>"}`,
  puis envoyer `Authorization: Bearer <access_token>` à chaque appel.
- La gateway vérifie le jeton (auprès du service Auth), limite les appels (20/s par IP ; login : 5/min) et
  oriente vers le bon service. Les services ne sont pas publiés : on ne les joint que par la gateway.

| Chemin (via la gateway) | Service |
|---|---|
| `/v1/auth/*`, `/v1/admin/*` | Auth |
| `/v1/orders` | Commandes |
| `/v1/warehouses`, `/v1/inventory/*` | Stock |
| `/v1/payments/*` | Paiement |
| `/v1/graphql` | Catalogue (GraphQL) |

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
les parties qui dépendent du temps réel (alertes en direct, pipeline Kafka) attendent le volet 4.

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

Prérequis : `.venv` activé, `pip install -r services/<service>/requirements-dev.txt`, Docker ouvert (bases et tests).
Le `pip install` se lance **depuis le dossier du service** (`cd services/<service>`) : il installe aussi
`services/common` (jetons JWT et `require_roles`), partagé par tous les services.
Le `.env` doit contenir `JWT_SECRET` (au moins 32 caractères aléatoires).

**Sécurité :** toutes les routes demandent un jeton (`Authorization: Bearer ...`), obtenu par
`POST /v1/auth/login` ; jeton de 15 min (sub, roles, exp). 401 sans jeton ou jeton invalide, 403 si le rôle ne
suffit pas (matrice des droits des consignes) ; chaque refus est écrit dans les logs. Commandes appelle Stock,
Paiement et Catalogue avec le compte technique `svc-orders@fragrancia.test` (rôle `service_account`).
Documentation interactive d'un service lancé : `http://localhost:<port>/docs`.

**Intégration continue :** à chaque push, GitHub Actions lance les tests des 5 services (Python 3.12, bases
jetables testcontainers), vérifie et compile le front (ESLint + `npm run build`) et valide les contrats OpenAPI et
`docker-compose.yml` (`.github/workflows/tests.yml`).
