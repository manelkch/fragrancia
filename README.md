# fragrancia

## Volet 3 : microservices et API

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