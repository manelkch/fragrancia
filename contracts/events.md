# Contrat des événements Kafka

Ces événements alimentent le temps réel (volet 4 : job Spark `realtime`) et le data lake (volet 2, onglet Logistique).
Tout producteur doit respecter ce format.

**Format commun.** JSON, un événement par message. Heures en UTC, ISO 8601 à la milliseconde
(`2026-12-08T10:00:00.123Z`). Chaque événement a un `event_id` unique : c'est lui qui permet de ne le compter qu'une
fois, même s'il est renvoyé (relais de l'outbox après une panne, rejeu Kafka).

**Producteurs.** Les services Commandes et Stock n'écrivent pas directement dans Kafka : ils enregistrent l'événement
dans leur table `outbox`, dans la même transaction que la donnée métier, et le relais `outbox-relay` le publie
(producteur idempotent, `acks=all`, voir ADR-009). Topics créés avec 3 partitions (`KAFKA_PARTITIONS`).

## Topic `fragrancia.order-events` (clé = `order_id`)

Publié par **Commandes** à chaque étape d'une commande (Saga).

| Champ | Type | Règle |
|---|---|---|
| `event_id` | texte (UUID) | obligatoire, unique |
| `event_type` | texte | `ORDER_CREATED`, `ORDER_PAID`, `ORDER_PAYMENT_FAILED` ou `ORDER_CANCELLED` (stock insuffisant) |
| `order_id` | entier | obligatoire |
| `customer_id` | entier | client (lien vers `orders.customers`) |
| `total_cents` | entier | obligatoire, ≥ 0 |
| `item_count` | entier | nombre d'articles |
| `event_time` | texte ISO 8601 | obligatoire, UTC |

```json
{"event_id": "0b1f…", "event_type": "ORDER_PAID", "order_id": 3170, "customer_id": 42, "total_cents": 12900,
 "item_count": 2, "event_time": "2026-12-08T10:00:01.250Z"}
```

## Topic `fragrancia.stock-events` (clé = `warehouse_id`)

Publié par **Stock** (réservations, remises en stock, corrections) et lu par le temps réel et le lake. La clé
`warehouse_id` garde les événements d'un entrepôt dans la même partition, donc dans l'ordre (consigne logistique).

| Champ | Type | Règle |
|---|---|---|
| `event_id` | texte | obligatoire, unique |
| `event_type` | texte | `RESERVED`, `RELEASED`, `ADJUSTED` (service Stock) ; `RECEIVED`, `SHIPPED` (logistique, simulés pour le lake) |
| `product_id` | entier | obligatoire (lien vers le catalogue, vérifié par le code) |
| `warehouse_id` | entier | obligatoire |
| `quantity_delta` | entier | variation du stock (négative pour une sortie), entre -100 000 et 100 000 |
| `quantity_after` | entier | stock restant après le mouvement (envoyé par le service Stock) ; sans lui, l'événement ne sert pas à l'alerte de rupture |
| `order_id` | entier | facultatif : commande à l'origine d'une réservation ou d'une remise en stock |
| `event_time` | texte ISO 8601 | obligatoire, UTC |

```json
{"event_id": "7c2e…", "event_type": "RESERVED", "product_id": 412, "warehouse_id": 2, "quantity_delta": -1,
 "quantity_after": 3, "order_id": 3170, "event_time": "2026-12-08T10:00:01.180Z"}
```

## Topic `fragrancia.delivery-events` (clé = `warehouse_id`, lake uniquement)

| Champ | Type | Règle |
|---|---|---|
| `event_id` | texte | obligatoire, unique |
| `order_id` | entier | obligatoire |
| `warehouse_id` | entier | obligatoire |
| `status` | texte | `SHIPPED`, `IN_TRANSIT`, `DELAYED`, `DELIVERED` ou `RETURNED` |
| `event_time` | texte ISO 8601 | obligatoire, UTC |

## Topic `fragrancia.cart-events` (clé = `session_id`)

Navigation sur le site, pour l'alerte « panier abandonné » (ADR-009). Deux producteurs, même format :
- **la boutique** : chaque clic (fiche produit ouverte, ajout au panier, commande payée) appelle
  `POST /v1/navigation/events` ; le service Commandes prend le prix dans le Catalogue et écrit l'événement dans
  `orders.outbox`, publié ensuite par le relais ;
- **le simulateur** (`realtime-simulator`) : génère beaucoup de visites d'un coup pour les tests de charge et les
  démonstrations d'alertes.

| Champ | Type | Règle |
|---|---|---|
| `event_id` | texte | obligatoire, unique |
| `event_type` | texte | `PRODUCT_VIEWED`, `CART_ITEM_ADDED` ou `CHECKOUT_COMPLETED` |
| `session_id` | texte | obligatoire : une visite |
| `customer_id` | entier | facultatif (visiteur non connecté) |
| `product_id`, `quantity`, `unit_price_cents` | entiers | pour `PRODUCT_VIEWED` et `CART_ITEM_ADDED` |
| `event_time` | texte ISO 8601 | obligatoire, UTC |

## Ce que font les consommateurs d'un message non conforme

Ils ne bloquent jamais le flux :
- **temps réel** : le message va dans `realtime.rejected_events` (texte brut, règle violée, partition et offset) et
  dans la métrique `realtime_rejected_events_total` ;
- **lake** : le message va dans `staging/_rejects/<stock_events|delivery_events>`.

Un `event_id` déjà reçu est ignoré. Un événement arrivé plus de 30 s après le plus récent déjà vu (watermark) est
ignoré par le temps réel et compté (`realtime_late_events_total`).
