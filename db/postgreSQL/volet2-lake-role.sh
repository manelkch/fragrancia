#!/bin/bash
# Volet 2 : compte en LECTURE SEULE pour l'ingestion du data lake (le lake ne doit jamais écrire dans les bases
# des services, ni utiliser le superutilisateur). Le schéma auth n'est volontairement pas accessible.
# Exécuté au premier démarrage (après 01-init.sql et 02-volet3.sql). Pour une base déjà créée :
#   docker exec fragrancia-postgres bash /docker-entrypoint-initdb.d/03-lake-role.sh
set -euo pipefail
: "${LAKE_DB_PASSWORD:?LAKE_DB_PASSWORD manquant dans .env}"

psql -v ON_ERROR_STOP=1 -v lake_password="$LAKE_DB_PASSWORD" -v dbname="$POSTGRES_DB" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SELECT 'CREATE ROLE lake_reader LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'lake_reader')
\gexec
ALTER ROLE lake_reader PASSWORD :'lake_password';
GRANT CONNECT ON DATABASE :"dbname" TO lake_reader;
GRANT USAGE ON SCHEMA orders, payments, inventory TO lake_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA orders, payments, inventory TO lake_reader;
SQL
