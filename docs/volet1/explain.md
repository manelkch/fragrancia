# Index et partitionnement : mesures avant / après (EXPLAIN ANALYZE)

Script : [`db/postgreSQL/demo/explain_demo.sql`](../../db/postgreSQL/demo/explain_demo.sql). Sortie complète :
[`explain_output.txt`](explain_output.txt). Mesures faites sur PostgreSQL 16, avec le seed du projet et 300 000
commandes fictives ajoutées pour un volume réaliste (303 162 commandes au total). Tout se passe dans une
transaction annulée : la base n'est pas modifiée. Les temps varient selon la machine, les ordres de grandeur restent.

**Lancer la démo** (PowerShell, dossier du projet) :

```powershell
docker cp db/postgreSQL/demo/explain_demo.sql fragrancia-postgres:/tmp/explain_demo.sql
docker exec fragrancia-postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -f /tmp/explain_demo.sql'
```

## Résultats

| # | Requête | Temps | Blocs lus | Lignes lues pour rien |
|---|---|---|---|---|
| 1 | 20 dernières commandes du client 42, **sans** index `customer_id` | 31,2 ms | 98 092 | 98 638 |
| 2 | La même, **avec** l'index `idx_orders_customer (customer_id, created_at DESC)` | **0,5 ms** | **113** | **0** |
| 3 | Chiffre d'affaires d'octobre 2026 (filtre sur la date) | **2,1 ms** | **100** (1 partition) | — |
| 4 | La même somme sur toute la table (sans filtre de date) | 76,0 ms | 2 241 (38 partitions) | — |

**Index :** la requête est environ 60 fois plus rapide, et lit environ 870 fois moins de blocs.

**Partitionnement :** le filtre sur un mois ne lit qu'une partition sur 38.

## 1 et 2 — Commandes d'un client : l'effet de l'index

`GET /v1/orders` côté client, et l'écran « mes commandes » :
`SELECT … FROM orders.orders WHERE customer_id = 42 ORDER BY created_at DESC LIMIT 20`.

**Sans l'index**, PostgreSQL parcourt les commandes de la plus récente à la plus ancienne, avec l'index sur la date,
et écarte toutes celles qui ne sont pas du client 42 : 98 638 lignes lues pour rien.

```
 Limit (actual time=17.777..31.114 rows=20 loops=1)
   Buffers: shared hit=98092
   ->  Merge Append
         ->  Index Scan using orders_2025_01_created_at_id_idx on orders_2025_01
               Filter: (customer_id = 42)
               Rows Removed by Filter: 3118
         … (une ligne par partition)
 Execution Time: 31.217 ms
```

**Avec l'index** `(customer_id, created_at DESC)`, chaque partition va directement aux commandes du client, déjà
triées par date. Plus aucune ligne n'est écartée (`Index Cond` au lieu de `Filter`).

```
 Limit (actual time=0.360..0.388 rows=20 loops=1)
   Buffers: shared hit=64 read=49
   ->  Merge Append
         ->  Index Scan using orders_2025_01_customer_id_created_at_idx on orders_2025_01
               Index Cond: (customer_id = 42)
         … (une ligne par partition)
 Execution Time: 0.484 ms
```

## 3 et 4 — Une période : l'effet du partitionnement

```
 Aggregate (actual time=2.047..2.048 rows=1 loops=1)
   Buffers: shared hit=100
   ->  Seq Scan on orders_2026_10 orders (actual time=0.006..1.333 rows=13482 loops=1)
         Filter: ((created_at >= '2026-10-01 00:00:00+00') AND (created_at < '2026-11-01 00:00:00+00'))
 Execution Time: 2.066 ms
```

PostgreSQL élimine les 37 autres partitions **avant** de lire (élagage des partitions) : seule `orders_2026_10` est
lue. Sans filtre de date (requête 4), il lit les 38 partitions : 2 241 blocs et 76 ms.

## Tous les index et leur raison d'être

| Index | Requête servie |
|---|---|
| `orders.orders (customer_id, created_at DESC)` | Commandes d'un client, et contrôle de la clé étrangère vers `customers` |
| `orders.orders (created_at DESC, id DESC)` | Commandes récentes (`GET /v1/orders`) |
| `orders.orders (status, created_at DESC)` | Commandes récentes d'un statut (`GET /v1/orders?status=…`) |
| `orders.order_items (product_id)` | Ventes par produit (analyse, lake) |
| `orders.order_items (order_id, order_created_at)` | Clé étrangère vers les commandes |
| `orders.idempotency_keys (order_id, order_created_at)` | Clé étrangère vers les commandes |
| `payments.payments (order_id)` | Paiement d'une commande (Saga, remboursement) |
| `payments.payments (created_at)` | Paiements d'une période (santé des paiements) |
| `inventory.stock (warehouse_id)` | Stock d'un entrepôt (taux de remplissage) |
| `auth.user_roles (role_id)` | Utilisateurs ayant un rôle |
| MongoDB `catalog { category, status, product_id }` | Liste du catalogue filtrée par catégorie et statut, triée par `product_id` (règle ESR) |
| MongoDB `catalog { status, product_id }` | Liste filtrée par statut seul |
| MongoDB `catalog { name: "text", description: "text" }` | Recherche par mots dans le nom et la description (`products(search:)`), voir ci-dessous |

Chaque clé primaire et chaque contrainte `UNIQUE` (email, nom d'entrepôt, `(order_id, product_id)`…) crée aussi son
propre index. Pour les commandes, la clé primaire `(id, created_at)` sert à `GET /v1/orders/{id}`.

## 5 — Catalogue MongoDB : l'effet de l'index texte

Recherche du mot « rose » dans les 2 000 fiches, mesurée avec `explain("executionStats")` :

| Requête | Plan | Fiches renvoyées | Fiches lues |
|---|---|---|---|
| Avant : `{ name: { $regex: "rose", $options: "i" } }` (nom seulement) | `COLLSCAN` | 36 | 2 000 |
| Après : `{ $text: { $search: "rose" } }` (nom **et** description) | `TEXT_MATCH` | 90 | **90** |

**Avant**, la regex n'a pas de début fixe : aucun index ne peut servir, MongoDB lit toute la collection, et ne
cherche que dans le nom. **Après**, l'index texte `idx_catalog_text` découpe nom et description en mots : MongoDB ne
lit que les fiches qui contiennent le mot, et en trouve plus (descriptions comprises).

Choix : poids 3 pour le nom (les produits dont le nom contient le mot passent en premier) ; `default_language:
"none"`, car les fiches mélangent français (phrases) et anglais (notes : bergamot, woody) : pas de racinisation, on
cherche le mot exact (« roses » ne trouve pas « rose », compromis assumé). Si aucun mot entier ne correspond (saisie
en cours, « Dio »), ou si la recherche fait moins de 3 lettres (« di » est un vrai mot : « Cedro di Taormina »), le
Catalogue cherche un morceau du nom avec la regex : ce sont les seuls cas qui lisent encore toute la collection.

**Refaire la mesure** (bash, dossier du projet) :

```bash
docker exec fragrancia-mongo sh -c 'mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --quiet market --eval "const e = db.catalog.find({\$text: {\$search: \"rose\"}}).explain(\"executionStats\"); print(e.queryPlanner.winningPlan.stage, e.executionStats.nReturned, e.executionStats.totalDocsExamined)"'
```

Sur une base créée avant cet index, le créer une fois (même instruction que `db/mongoDB/init.js`) :
`db.catalog.createIndex({name: "text", description: "text"}, {name: "idx_catalog_text", weights: {name: 3, description: 1}, default_language: "none"})`.
