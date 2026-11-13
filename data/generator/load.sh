#!/usr/bin/env bash
# Charge les données générées par seed.py dans les conteneurs Docker du projet.
# Usage : bash data/generator/load.sh      (depuis la racine du dépôt, après docker compose up -d)
set -euo pipefail
set -a; source .env; set +a
SEED=data/seed

echo "→ PostgreSQL : commandes, paiements, stock"
docker exec -i fragrancia-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q \
  < "$SEED/postgres_seed.sql"

echo "→ PostgreSQL : rôles et comptes de démo (mot de passe = DEMO_PASSWORD du .env)"
docker exec -i fragrancia-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q \
  -v demo_password="$DEMO_PASSWORD" < "$SEED/auth_seed.sql"

echo "→ MongoDB : catalogue (base market, collection catalog)"
# --mode upsert : remplace les produits existants sans supprimer la collection (le validateur est conservé)
docker exec -i fragrancia-mongo mongoimport \
  --username "$MONGO_INITDB_ROOT_USERNAME" --password "$MONGO_INITDB_ROOT_PASSWORD" \
  --authenticationDatabase admin --db market --collection catalog \
  --jsonArray --mode upsert --upsertFields product_id < "$SEED/catalog.json"

echo "✓ Données chargées"
