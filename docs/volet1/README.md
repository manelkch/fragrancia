# Volet 1 — Stockage des données (SQL et NoSQL)

Ce que l'énoncé demande, et où le trouver dans le projet.

| Exigence | Où | Comment le montrer |
|---|---|---|
| Un ADR par base de données | [ADR-001](../adr/ADR-001-postgresql-commandes-stock.md) (PostgreSQL), [ADR-002](../adr/ADR-002-mongodb-catalogue.md) (MongoDB), [ADR-007](../adr/ADR-007-partitionnement-commandes.md) (partitionnement) | — |
| Schéma et scripts de création | [`db/postgreSQL/init.sql`](../../db/postgreSQL/init.sql), [`volet3.sql`](../../db/postgreSQL/volet3.sql), [`db/mongoDB/init.js`](../../db/mongoDB/init.js) | Exécutés automatiquement à la création des conteneurs |
| Index + EXPLAIN avant/après | [`explain.md`](explain.md) | Démo EXPLAIN (ci-dessous) |
| Découper les grosses tables | `orders.orders` partitionnée par mois (UTC), [ADR-007](../adr/ADR-007-partitionnement-commandes.md) | Démo EXPLAIN, requête 3 |
| Clés étrangères et contrôles sur quantités et montants | `NOT NULL`, `CHECK` (quantités > 0, montants ≥ 0, stock ≥ 0, statuts connus, emails), clés étrangères | Tests automatiques (`db/tests`) |
| Commande enregistrée en entier ou pas du tout | Transaction dans le service Commandes (`_create_pending`) | Tests du service Commandes |
| Un schéma et un rôle PostgreSQL par service | `orders_svc`, `payments_svc`, `inventory_svc`, `auth_svc` ([`volet1-service-roles.sh`](../../db/postgreSQL/volet1-service-roles.sh)) | Démo des rôles (ci-dessous) |
| Sauvegarde et restauration testées | [`db/backup`](../../db/backup), services `pg-backup` et `mongo-backup` | Démo de sauvegarde (ci-dessous) |

## Les contrôles posés par la base

| Table | Contrôles |
|---|---|
| `orders.customers` | nom non vide, email unique et valide |
| `orders.orders` | client existant (clé étrangère), statut parmi les 7 connus, montant ≥ 0, date obligatoire |
| `orders.order_items` | commande existante (clé étrangère composite), quantité > 0, prix > 0, un produit une seule fois par commande |
| `payments.payments` | montant ≥ 0, statut `AUTHORIZED`, `REFUSED` ou `REFUNDED` |
| `inventory.warehouses` | nom unique, capacité > 0 |
| `inventory.stock` | entrepôt existant, **quantité ≥ 0** (la base refuse de vendre un produit épuisé) |
| `inventory.reservations` | quantité > 0, statut `RESERVED` ou `RELEASED`, une réservation par produit et par commande |
| `auth.users` | email unique et valide, mot de passe haché obligatoire |

Entre services, il n'y a pas de clé étrangère (un service ne voit pas les tables d'un autre). Les liens `product_id`
et `order_id` sont vérifiés par le code (ADR-002).

## Démos

### 1. Index et partitionnement

```powershell
docker cp db/postgreSQL/demo/explain_demo.sql fragrancia-postgres:/tmp/explain_demo.sql
docker exec fragrancia-postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -f /tmp/explain_demo.sql'
```

Résultats commentés : [`explain.md`](explain.md).

### 2. Un service ne lit jamais les tables d'un autre

```powershell
docker exec fragrancia-postgres sh -c 'psql -U payments_svc -d $POSTGRES_DB -c "SELECT count(*) FROM payments.payments"'
docker exec fragrancia-postgres sh -c 'psql -U payments_svc -d $POSTGRES_DB -c "SELECT count(*) FROM orders.orders"'
docker exec fragrancia-postgres sh -c 'psql -U orders_svc -d $POSTGRES_DB -c "DELETE FROM orders.orders"'
```

Attendu : 3 162 paiements, puis `permission denied for schema orders`, puis `permission denied for table orders`.

### 3. Sauvegarde et restauration

```powershell
docker compose --profile backup run --rm pg-backup backup
docker compose --profile backup run --rm pg-backup verify
docker compose --profile backup run --rm mongo-backup backup
docker compose --profile backup run --rm mongo-backup verify
```

- **`backup`** : fait la sauvegarde dans `./backups/` (exclu de Git), et note au même moment le nombre de lignes de chaque table et des éléments de structure (partitions, contraintes, clés étrangères, index).
- **`verify`** : restaure la dernière sauvegarde dans une base séparée (`restore_check` ou `market_restore_check`), compare tout, affiche `RESTAURATION VÉRIFIÉE`, puis supprime la base de contrôle. La base de production n'est jamais touchée.
- **Rétention** : les 7 dernières sauvegardes sont gardées.
- **Moment de la sauvegarde** : le nombre de lignes est noté juste après la sauvegarde. Pour une vérification exacte, sauvegarder quand personne ne passe de commande (c'est le cas en démo).

### 4. Tests automatiques du schéma

```bash
cd db/tests && pip install -r requirements.txt
PG_ADMIN_DSN="postgresql://postgres:motdepasse@localhost:5432/postgres" pytest -q
```

Le test crée une base jetable `volet1_test`, y applique tous les scripts et le seed, et vérifie 25 points :

- 10 valeurs anormales refusées ;
- le trigger ;
- la bonne partition en UTC ;
- l'élagage des partitions et l'utilisation de l'index ;
- un service qui lit ses tables, mais ni celles des autres, ni n'efface quoi que ce soit.

Il supprime la base à la fin.
