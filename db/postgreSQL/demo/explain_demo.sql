-- Démo du volet 1 : effet d'un index et du partitionnement, mesuré avec EXPLAIN ANALYZE.
-- Tout se passe dans UNE transaction annulée à la fin (ROLLBACK) : la base reste exactement comme avant.
-- À lancer en superutilisateur sur une base de démo (DROP INDEX bloque la table le temps de la transaction).
--
-- Lancement (PowerShell, dossier du projet) :
--   docker cp db/postgreSQL/demo/explain_demo.sql fragrancia-postgres:/tmp/explain_demo.sql
--   docker exec fragrancia-postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -f /tmp/explain_demo.sql'
\set ON_ERROR_STOP on
\pset pager off
SET client_min_messages = warning;
SET max_parallel_workers_per_gather = 0;   -- plans plus lisibles (pas de lecture parallèle)
SELECT setseed(0.42);                      -- mêmes commandes fictives à chaque lancement

BEGIN;

\echo
\echo '=== Préparation : 300 000 commandes fictives (annulées à la fin) pour un volume réaliste ==='
INSERT INTO orders.orders (customer_id, status, total_cents, created_at)
SELECT 1 + floor(random() * (SELECT max(id) FROM orders.customers))::int,
       'DELIVERED',
       1000 + floor(random() * 50000)::int,
       TIMESTAMPTZ '2025-01-01 00:00:00+00' + random() * INTERVAL '700 days'
FROM generate_series(1, 300000);
ANALYZE orders.orders;
SELECT count(*) AS commandes_dans_la_table FROM orders.orders;

-- -------------------------------------------------------------------------------------------------
\echo
\echo '=== 1. « Les 20 dernières commandes du client 42 » SANS index sur customer_id ==='
DROP INDEX orders.idx_orders_customer;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT id, status, total_cents, created_at
FROM orders.orders
WHERE customer_id = 42
ORDER BY created_at DESC
LIMIT 20;

\echo
\echo '=== 2. La même requête AVEC l index idx_orders_customer (customer_id, created_at DESC) ==='
CREATE INDEX idx_orders_customer ON orders.orders (customer_id, created_at DESC);
ANALYZE orders.orders;
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT id, status, total_cents, created_at
FROM orders.orders
WHERE customer_id = 42
ORDER BY created_at DESC
LIMIT 20;

-- -------------------------------------------------------------------------------------------------
\echo
\echo '=== 3. Partitionnement : chiffre d affaires d octobre 2026 — seule la partition orders_2026_10 est lue ==='
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT count(*), sum(total_cents)
FROM orders.orders
WHERE created_at >= TIMESTAMPTZ '2026-10-01 00:00:00+00'
  AND created_at <  TIMESTAMPTZ '2026-11-01 00:00:00+00';

\echo
\echo '=== 4. Comparaison : la même somme SANS filtre de date doit lire toutes les partitions ==='
EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT count(*), sum(total_cents)
FROM orders.orders;

ROLLBACK;
\echo
\echo '=== Transaction annulée : commandes fictives supprimées, index d origine conservé ==='
SELECT count(*) AS commandes_apres_rollback FROM orders.orders;
