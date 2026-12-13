#!/bin/bash
# Volet 4 : rôles PostgreSQL du temps réel, chacun limité à ce dont il a besoin.
#
#   rôle              droits
#   outbox_relay      lire orders.outbox et inventory.outbox, marquer un événement comme publié (published_at)
#   realtime_svc      écrire dans le schéma realtime (job Spark) ; aucun accès aux schémas des services
#   dashboard_reader  lecture seule : schéma realtime + stock restant (inventory.stock, inventory.warehouses)
#                     -> service Dashboard et Grafana. Comme lake_reader (volet 2), c'est un compte d'analyse
#                        en lecture : il ne peut rien modifier (ADR-009).
#
# Les services orders_svc et inventory_svc écrivent dans leur outbox grâce aux droits par défaut posés par
# 04-service-roles.sh. Exécuté au premier démarrage (après 05-volet4.sql). Pour une base existante :
#   docker exec fragrancia-postgres bash /docker-entrypoint-initdb.d/06-volet4-roles.sh
set -euo pipefail
: "${OUTBOX_RELAY_DB_PASSWORD:?OUTBOX_RELAY_DB_PASSWORD manquant dans .env}"
: "${REALTIME_DB_PASSWORD:?REALTIME_DB_PASSWORD manquant dans .env}"
: "${DASHBOARD_DB_PASSWORD:?DASHBOARD_DB_PASSWORD manquant dans .env}"

psql -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v dbname="$POSTGRES_DB" -v relay_pw="$OUTBOX_RELAY_DB_PASSWORD" \
     -v realtime_pw="$REALTIME_DB_PASSWORD" -v dashboard_pw="$DASHBOARD_DB_PASSWORD" <<'SQL'
SET client_min_messages = warning;

SELECT format('CREATE ROLE %I LOGIN', r) FROM unnest(ARRAY['outbox_relay','realtime_svc','dashboard_reader']) AS r
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r)
\gexec

ALTER ROLE outbox_relay     PASSWORD :'relay_pw';
ALTER ROLE realtime_svc     PASSWORD :'realtime_pw';
ALTER ROLE dashboard_reader PASSWORD :'dashboard_pw';
GRANT CONNECT ON DATABASE :"dbname" TO outbox_relay, realtime_svc, dashboard_reader;

-- Les services écrivent leurs événements (au cas où 04 a tourné après la création des tables).
GRANT INSERT, SELECT ON orders.outbox TO orders_svc;
GRANT USAGE, SELECT ON SEQUENCE orders.outbox_id_seq TO orders_svc;
GRANT INSERT, SELECT ON inventory.outbox TO inventory_svc;
GRANT USAGE, SELECT ON SEQUENCE inventory.outbox_id_seq TO inventory_svc;

-- Relais : les deux tables outbox, et seulement la colonne published_at en écriture.
GRANT USAGE ON SCHEMA orders, inventory TO outbox_relay;
GRANT SELECT, UPDATE (published_at) ON orders.outbox, inventory.outbox TO outbox_relay;

-- Job Spark : son schéma, rien d'autre (pas de DELETE hors purge des vieilles fenêtres).
GRANT USAGE ON SCHEMA realtime TO realtime_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA realtime TO realtime_svc;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA realtime TO realtime_svc;

-- Lecture pour l'écran et Grafana.
GRANT USAGE ON SCHEMA realtime, inventory TO dashboard_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA realtime TO dashboard_reader;
GRANT SELECT ON inventory.stock, inventory.warehouses TO dashboard_reader;
SQL
echo "Rôles du volet 4 créés : outbox_relay, realtime_svc, dashboard_reader"
