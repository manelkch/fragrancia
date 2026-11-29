# ADR-003 — Table `inventory.reservations` pour une réservation de stock idempotente

**Statut :** acceptée (validée par l'équipe le 29/11/2026)

## Contexte

**Besoin :** quand une commande est passée, le service Commandes demande au service Stock de réserver les produits.
Si le paiement échoue, Commandes demande de rendre le stock (Saga).

**Contraintes :**
- **Idempotence (consignes) :** la même demande envoyée deux fois ne doit réserver qu'une fois. C'est le cas quand
  Commandes renvoie sa demande après un timeout, alors que la première avait réussi.
- **Tout ou rien :** si un seul produit manque, rien n'est réservé.
- **Compensation sûre :** rendre le stock deux fois ne doit pas le rendre deux fois.
- **Schéma existant :** `inventory.stock` ne garde que la quantité restante, pas qui a réservé quoi.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| Rien ajouter, simple `PUT /v1/inventory/{id}` | Aucune table en plus | Un renvoi réserve deux fois ; impossible de savoir quoi rendre |
| **Table `inventory.reservations`** | Se souvient de chaque réservation par `order_id` ; on sait exactement quoi rendre | Une table en plus |
| Mémoire du service | Simple | Perdue au redémarrage ; fausse avec plusieurs copies du service |

## Décision

Nous ajoutons la table **`inventory.reservations`** (`order_id`, `product_id`, `quantity`, `status` RESERVED ou
RELEASED, `UNIQUE (order_id, product_id)`), dans `db/postgreSQL/volet3.sql`.

**Pourquoi :** c'est la seule option qui garde la trace de la réservation **en base**, dans la même transaction
que la baisse du stock. Si une demande arrive deux fois, la réservation existante est renvoyée (200) sans
être rejouée. La libération lit cette table pour rendre exactement ce qui avait été pris, une seule fois.

## Conséquences

- **Ce que ça apporte :** réservation idempotente par `order_id`, compensation idempotente, et une trace lisible de
  qui a réservé quoi.
- **Ce que ça coûte :** une table de plus, maintenue par le volet 3 (`volet3.sql`, exécuté après `init.sql`).
- **Risque :** deux demandes simultanées pour la même commande. Il est traité par un verrou
  (`pg_advisory_xact_lock(order_id)`) ; la contrainte `UNIQUE` est le dernier filet de sécurité.
- **Plan B :** si un jour les produits sont dans plusieurs entrepôts, ajouter `warehouse_id` à la réservation.