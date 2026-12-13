#!/bin/bash
# Volet 1 : un rôle PostgreSQL par service, limité à SON schéma.
# Un service ne peut ni lire ni écrire les tables d'un autre : la base elle-même le refuse (permission denied),
# même si le code du service était modifié ou compromis.
#
#   rôle           schéma       droits
#   orders_svc     orders       SELECT, INSERT, UPDATE
#   payments_svc   payments     SELECT, INSERT, UPDATE
#   inventory_svc  inventory    SELECT, INSERT, UPDATE
#   auth_svc       auth         SELECT, INSERT, UPDATE
#   (lake_reader : lecture seule de orders, payments, inventory — script 03, volet 2)
#
# Pas de DELETE ni de TRUNCATE : aucun service n'efface de données (les commandes changent de statut).
# Exécuté au premier démarrage (après 01-init.sql, 02-volet3.sql, 03-lake-role.sh). Pour une base existante :
#   docker exec fragrancia-postgres bash /docker-entrypoint-initdb.d/04-service-roles.sh
set -euo pipefail
: "${ORDERS_DB_PASSWORD:?ORDERS_DB_PASSWORD manquant dans .env}"
: "${PAYMENTS_DB_PASSWORD:?PAYMENTS_DB_PASSWORD manquant dans .env}"
: "${INVENTORY_DB_PASSWORD:?INVENTORY_DB_PASSWORD manquant dans .env}"
: "${AUTH_DB_PASSWORD:?AUTH_DB_PASSWORD manquant dans .env}"

psql -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v dbname="$POSTGRES_DB" \
     -v orders_pw="$ORDERS_DB_PASSWORD" -v payments_pw="$PAYMENTS_DB_PASSWORD" \
     -v inventory_pw="$INVENTORY_DB_PASSWORD" -v auth_pw="$AUTH_DB_PASSWORD" <<'SQL'
SET client_min_messages = warning;

-- Personne ne se connecte à la base sans y être autorisé explicitement.
REVOKE CONNECT ON DATABASE :"dbname" FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

SELECT format('CREATE ROLE %I LOGIN', r) FROM unnest(ARRAY['orders_svc','payments_svc','inventory_svc','auth_svc']) AS r
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r)
\gexec

ALTER ROLE orders_svc    PASSWORD :'orders_pw';
ALTER ROLE payments_svc  PASSWORD :'payments_pw';
ALTER ROLE inventory_svc PASSWORD :'inventory_pw';
ALTER ROLE auth_svc      PASSWORD :'auth_pw';

-- Le compte de lecture du lake (volet 2) garde l'accès à la base.
DO $$ BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'lake_reader') THEN
        EXECUTE format('GRANT CONNECT ON DATABASE %I TO lake_reader', current_database());
    END IF;
END $$;

-- Un service = son schéma, rien d'autre.
SELECT format($f$
    GRANT CONNECT ON DATABASE %1$I TO %2$I;
    GRANT USAGE ON SCHEMA %3$I TO %2$I;
    GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA %3$I TO %2$I;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %3$I TO %2$I;
    ALTER DEFAULT PRIVILEGES IN SCHEMA %3$I GRANT SELECT, INSERT, UPDATE ON TABLES TO %2$I;
    ALTER DEFAULT PRIVILEGES IN SCHEMA %3$I GRANT USAGE, SELECT ON SEQUENCES TO %2$I;
    $f$, current_database(), role, schema)
FROM (VALUES ('orders_svc', 'orders'), ('payments_svc', 'payments'),
             ('inventory_svc', 'inventory'), ('auth_svc', 'auth')) AS t(role, schema)
\gexec
SQL
echo "Rôles par service créés : orders_svc, payments_svc, inventory_svc, auth_svc"
