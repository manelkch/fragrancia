# ADR-007 — Partitionner les commandes par mois, avec des clés étrangères conservées

**Statut :** proposée

## Contexte

**Besoin :** la table `orders.orders` est celle qui grossit le plus vite (une ligne par commande, des pics aux soldes
et à Noël). Les requêtes les plus fréquentes portent sur une période : commandes récentes, chiffre d'affaires du
mois, extraction par le lake.

**Contraintes :**
- **Quantité de données :** 3 162 commandes dans le seed, des millions visées à terme.
- **Vitesse :** la liste des commandes récentes et les totaux d'un mois doivent rester rapides quand la table grossit.
- **Exactitude :** une ligne de commande ne doit jamais exister sans sa commande (clé étrangère).
- **Coût :** PostgreSQL seul, sans extension à installer.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| **Partition par mois (RANGE sur `created_at`), clé `(id, created_at)`** | Une requête sur un mois ne lit qu'une partition ; un vieux mois s'archive en détachant sa partition | PostgreSQL impose la date dans la clé primaire : les tables qui pointent vers une commande doivent connaître sa date |
| Partition par année | Moins de partitions | Une requête « ce mois-ci » lit toute l'année |
| Pas de partition, seulement des index | Le plus simple | Une requête par période parcourt un index de plus en plus gros ; archiver demande un gros `DELETE` |
| Partition, sans clé étrangère vers les commandes | Aucune colonne en plus | On perd la garantie « pas de ligne sans commande » exigée par l'énoncé |

## Décision

Nous choisissons **une partition par mois**, découpée **en UTC**. Le découpage ne dépend donc pas du fuseau du
serveur : sans cette précaution, une requête « octobre » lisait deux partitions. Il y a 37 partitions
(décembre 2024 à décembre 2027), plus une partition par défaut qui accepte toute date hors de ces mois.

Les clés étrangères sont **conservées** : `order_items` et `idempotency_keys` reçoivent une colonne
`order_created_at`, et une clé étrangère sur `(order_id, order_created_at)`. Un trigger remplit cette colonne à partir
de `order_id`. Le code des services et le seed restent inchangés. Si la commande n'existe pas, la colonne reste vide,
et l'insertion est refusée.

**Pourquoi :** c'est le compromis qui garde à la fois la vitesse (élagage des partitions) et l'exactitude (clés
étrangères). Comme dans l'ADR-001, l'exactitude des commandes prime (CAP : données toujours exactes).

## Conséquences

- **Ce que ça apporte :** chiffre d'affaires d'octobre 2026 avec 300 000 commandes : 2 ms et 100 blocs lus, contre
  76 ms et 2 241 blocs pour toute la table (`docs/volet1/explain.md`). Archivage d'un mois :
  `ALTER TABLE orders.orders DETACH PARTITION orders.orders_2024_12`.
- **Ce que ça coûte :**
  - une colonne et un index de plus sur deux tables ;
  - un trigger (une recherche de la commande par id à chaque ligne insérée) ;
  - une recherche par id seul (`GET /v1/orders/{id}`) consulte l'index de chaque partition : c'est rapide, mais le coût grandit avec le nombre de partitions.
- **Risques :**
  - **partitions futures à créer :** il faut créer les mois suivants (`SELECT orders.create_month_partition('2028-01-01')`, à planifier chaque mois). La partition par défaut évite toute perte en attendant, mais il faudra la vider vers les bonnes partitions ;
  - **unicité de `id` :** elle n'est plus garantie par la base seule. C'est la séquence qui l'assure, et aucun code n'insère d'`id` à la main, sauf le seed.
- **Plan B :**
  - l'extension `pg_partman` pour créer et purger les partitions automatiquement ;
  - si le trigger devient un goulot, le service Commandes passe lui-même `created_at` en insérant les lignes.
