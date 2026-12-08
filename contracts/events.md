# Contrat des événements Kafka (stock et livraisons)

Ces événements alimentent le data lake (volet 2, onglet Logistique) et le streaming (volet 4). Tout service qui les
publie doit respecter ce format. **Contrat provisoire** : proposé par l'équipe lake, à valider avec le volet 4.

Format : JSON, un événement par message. Clé du message = `warehouse_id` (tous les événements d'un entrepôt restent
dans la même partition, donc dans l'ordre). Heures en UTC, format ISO 8601 (`2026-12-08T10:00:00Z`).
Chaque événement a un `event_id` unique : c'est lui qui permet de ne compter un événement qu'une fois, même renvoyé.

## Topic `fragrancia.stock-events` (3 partitions)

| Champ | Type | Règle |
|---|---|---|
| `event_id` | texte | obligatoire, unique |
| `event_type` | texte | `RECEIVED`, `SHIPPED` ou `ADJUSTED` |
| `product_id` | entier | obligatoire (lien vers le catalogue, non vérifié par Kafka) |
| `warehouse_id` | entier | obligatoire |
| `quantity_delta` | entier | variation du stock (négative pour une sortie), entre -100 000 et 100 000 |
| `event_time` | texte ISO 8601 | obligatoire, UTC |

```json
{"event_id": "evt-9f3a1c0b2d4e5f60", "event_type": "RECEIVED", "product_id": 412, "warehouse_id": 2,
 "quantity_delta": 25, "event_time": "2026-12-08T10:00:00Z"}
```

## Topic `fragrancia.delivery-events` (3 partitions)

| Champ | Type | Règle |
|---|---|---|
| `event_id` | texte | obligatoire, unique |
| `order_id` | entier | obligatoire |
| `warehouse_id` | entier | obligatoire |
| `status` | texte | `SHIPPED`, `IN_TRANSIT`, `DELAYED`, `DELIVERED` ou `RETURNED` |
| `event_time` | texte ISO 8601 | obligatoire, UTC |

## Ce que fait le lake d'un message non conforme

Il ne bloque pas le flux : le message va dans `staging/_rejects/<stock_events|delivery_events>` avec son texte brut
et la règle violée. Un `event_id` déjà reçu est ignoré (compté dans le rapport qualité, règle `duplicate:event_id`).

## Pour le producteur

Activer l'idempotence (`enable.idempotence=true`, `acks=all`) évite les doublons à l'envoi ; le lake dédoublonne malgré
tout à la réception. Pour tester sans producteur : `docker compose --profile lake run --rm lake-simulator`.
