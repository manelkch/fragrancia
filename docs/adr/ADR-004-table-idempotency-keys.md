# ADR-004 — Table `orders.idempotency_keys` contre les commandes en double

**Statut :** acceptée (validée par l'équipe le 29/11/2026)

## Contexte

**Besoin :** le front envoie `POST /v1/orders` pour passer une commande.

**Contraintes :**
- **Idempotence (consignes) :** si la même demande arrive deux fois (double-clic, réseau qui renvoie la requête),
  il ne doit y avoir qu'une commande, une réservation et un paiement.
- **Pas de numéro avant la création :** côté front, la commande n'a pas encore d'`order_id`, on ne peut donc pas
  s'en servir pour reconnaître un doublon (contrairement à Stock et Paiement).
- **Schéma existant :** `orders.orders` ne permet pas de reconnaître deux demandes identiques.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| Rien ajouter | Aucune table en plus | Un double-clic crée deux commandes, deux réservations, deux paiements |
| Repérer un doublon par son contenu (même client, mêmes produits, même minute) | Rien à changer côté front | Faux doublons : un client peut vraiment commander deux fois la même chose |
| **En-tête `Idempotency-Key` + table `orders.idempotency_keys`** | Standard du web (Stripe, PayPal) ; le front décide ce qui est « la même demande » | Une table en plus ; le front doit générer une clé |

## Décision

Nous ajoutons la table **`orders.idempotency_keys`** (`key` clé primaire, `order_id`, `created_at`), dans
`db/postgreSQL/volet3.sql`, et l'en-tête **`Idempotency-Key`** obligatoire sur `POST /v1/orders`.

**Pourquoi :** la clé est enregistrée **dans la même transaction** que la commande et ses lignes. Si la même clé
revient, la commande existante est renvoyée (200) sans rappeler Stock ni Paiement. Un verrou
(`pg_advisory_xact_lock(hashtext(key))`) fait passer l'un après l'autre deux appels simultanés.

## Conséquences

- **Ce que ça apporte :** un double-clic ne crée qu'une commande. Ensuite, `order_id` sert de clé d'idempotence
  vers Stock (ADR-003) et Paiement : la protection va de bout en bout.
- **Ce que ça coûte :** une table de plus, qui grossit d'une ligne par commande.
- **Risque :** la même clé envoyée avec un contenu différent renvoie la première commande sans le signaler.
- **Plan B :** stocker une empreinte du contenu avec la clé et répondre 422 si elle diffère ; supprimer les clés
  de plus de 24 h.