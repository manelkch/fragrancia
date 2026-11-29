# fragrancia

## Volet 3 : microservices et API

| Service | Port | Contrat | Base | Lancer | Tester |
|---|---|---|---|---|---|
| Paiement | 8004 | `contracts/payments.yaml` | PostgreSQL, schéma `payments` | `cd services/payments && uvicorn app.main:app --reload --port 8004` | `cd services/payments && python -m pytest -v` |
| Stock | 8003 | `contracts/inventory.yaml` | PostgreSQL, schéma `inventory` | `cd services/inventory && uvicorn app.main:app --reload --port 8003` | `cd services/inventory && python -m pytest -v` |
| Commandes | 8001 | `contracts/orders.yaml` | PostgreSQL, schéma `orders` | `cd services/orders && uvicorn app.main:app --reload --port 8001` | `cd services/orders && python -m pytest -v` |

Prérequis : `.venv` activé, `pip install -r services/<service>/requirements-dev.txt`, Docker ouvert (bases et tests).
Documentation interactive d'un service lancé : `http://localhost:<port>/docs`.