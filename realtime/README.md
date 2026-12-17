# Volet 4 : traitement temps réel

Les chiffres du jour et les alertes de l'onglet « Vue d'ensemble » sont calculés en continu à partir des
événements Kafka. Choix et garanties : [ADR-009](../docs/adr/ADR-009-temps-reel-outbox-spark.md). Format des
messages : [contracts/events.md](../contracts/events.md).

```
POST /v1/orders ─► Commandes ─┬─► orders.outbox ─┐                        ┌─► realtime.order_metrics ─┐
  (gateway)                   └─► Stock ─► inventory.outbox ─► outbox-relay ─► Kafka ─► realtime (Spark) ─┤─► realtime.stock_velocity  ├─► API /v1/dashboard/live
                                                                       │                  ├─► realtime.cart_sessions   │   Grafana « Temps réel »
  boutique : POST /v1/navigation/events ─► Commandes ─► orders.outbox ──┤
  realtime-simulator (navigation de charge) ───────────────────────────┘                  └─► realtime.alerts ─────────┘
```

| Élément | Rôle |
|---|---|
| `orders.outbox`, `inventory.outbox` | Événements écrits par les services dans la même transaction que la commande ou le stock |
| `outbox-relay` | Publie l'outbox dans Kafka (producteur idempotent), marque `published_at`. Métriques sur `:9109` |
| `realtime` | Job Spark Structured Streaming : 4 flux, fenêtres, watermark, dédoublonnage, alertes. Métriques sur `:9108` |
| `dashboard` | API `GET /v1/dashboard/live` (via la gateway, jeton obligatoire), lecture seule |
| Grafana « Fragrancia - Temps réel » | Chiffres du jour, alertes, stock bas, santé du flux (débit, lag, latence, erreurs) |

## Les flux du job

| Flux | Topic | Fenêtre | Micro-lot | Écrit dans | Alertes |
|---|---|---|---|---|---|
| `stock` | `fragrancia.stock-events` | glissante 1 min, pas 10 s | 1 s | `realtime.stock_velocity` | `STOCK_LOW` : ≤ 5 unités, ou rupture prévue dans moins de 10 min |
| `orders` | `fragrancia.order-events` | fixe 1 min | 1 s | `realtime.order_metrics` | `PAYMENT_FAILURES` : ≥ 3 refus et ≥ 5 % des paiements en 1 min (normalement 0 %) ; `ORDER_SPIKE` : ≥ 20 commandes en 1 min et ≥ 3 fois la moyenne des 15 min précédentes |
| `carts` | `fragrancia.cart-events` | session (30 min sans activité, 2 min en démo) | 30 s | `realtime.cart_sessions` | `ABANDONED_CART` : panier ≥ 300 € jamais commandé |
| `rejects` | les trois | — | 30 s | `realtime.rejected_events` | (métrique et alerte Prometheus `MessagesRefuses`) |

Les seuils, les fenêtres et le watermark (30 s) se règlent par variable d'environnement
(`fragrancia_realtime/config.py`).

## Démarrage

Tout démarre avec la plateforme : `docker compose up -d --build`.

**Base déjà créée avant le volet 4** (volume `pg-data` existant), à faire une seule fois, après avoir ajouté
`OUTBOX_RELAY_DB_PASSWORD`, `REALTIME_DB_PASSWORD` et `DASHBOARD_DB_PASSWORD` dans `.env` :

```powershell
docker compose up -d postgres
docker compose cp db/postgreSQL/volet4.sql postgres:/tmp/volet4.sql
docker compose cp db/postgreSQL/volet4-roles.sh postgres:/tmp/volet4-roles.sh
docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -f /tmp/volet4.sql && bash /tmp/volet4-roles.sh'
docker compose up -d --build
```

## Démo (soutenance)

Ouvrir Grafana, tableau **Fragrancia - Temps réel** (http://localhost:3000), puis dans un terminal :

```powershell
# 1. Trafic normal pendant 10 min : commandes réelles via la gateway + navigation simulée (en plus des clics de la boutique)
docker compose run --rm realtime-simulator traffic --duration 600

# 2. Dans un deuxième terminal, déclencher les alertes une par une :
docker compose run --rm realtime-simulator rush     # un produit vendu jusqu'à la rupture -> STOCK_LOW
docker compose run --rm realtime-simulator fraud    # paniers de plus de 500 € refusés -> PAYMENT_FAILURES
docker compose run --rm realtime-simulator spike    # pic de commandes pendant 1 min -> ORDER_SPIKE (après 5 min de trafic : il faut une référence)
docker compose run --rm realtime-simulator carts    # paniers abandonnés (visibles après 2 min) -> ABANDONED_CART
docker compose run --rm realtime-simulator dirty    # messages non conformes et doublons -> rejets, rien compté deux fois
```

L'API renvoie la même chose que l'écran (jeton d'un compte de démo, `DEMO_PASSWORD`) :

```powershell
$t = (Invoke-RestMethod -Method Post http://localhost:8080/v1/auth/login -ContentType application/json `
      -Body (@{email="analyst@fragrancia.test"; password=$env:DEMO_PASSWORD} | ConvertTo-Json)).access_token
Invoke-RestMethod http://localhost:8080/v1/dashboard/live -Headers @{Authorization="Bearer $t"} | ConvertTo-Json -Depth 5
```
Sur Mac ou Linux (les commandes `docker compose` des autres blocs sont les mêmes) :
```bash
export $(grep '^DEMO_PASSWORD=' .env)
t=$(curl -s -X POST localhost:8080/v1/auth/login -H 'Content-Type: application/json' \
      -d "{\"email\":\"analyst@fragrancia.test\",\"password\":\"$DEMO_PASSWORD\"}" | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -s localhost:8080/v1/dashboard/live -H "Authorization: Bearer $t" | python3 -m json.tool
```

### Panne volontaire et reprise (exactly-once)

Pendant que le trafic tourne :

```powershell
docker kill fragrancia-realtime          # arrêt brutal du job : l'alerte FluxTempsReelArrete passe au rouge (< 10 s)
# ... attendre 20 à 30 s : les commandes continuent, le lag monte dans Grafana
docker compose up -d realtime            # le job repart de son checkpoint, le lag redescend à 0
```

Quand le trafic est terminé et que le lag est revenu à 0 :

```powershell
docker compose run --rm realtime-check   # Kafka (événements distincts) == PostgreSQL : écart = 0
```

Même démonstration côté producteur : `docker compose stop kafka` pendant le trafic. Les commandes restent
enregistrées, l'outbox se remplit (panneau « Outbox en attente », alerte `OutboxBloquee`). Après
`docker compose start kafka`, tout part, et `realtime-check` donne toujours un écart de 0.

### Moins de lag avec plus de partitions (optimisation)

```powershell
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --alter --topic fragrancia.stock-events --partitions 6
```

Spark lit alors 6 partitions en parallèle. Comparer le panneau « Lag Kafka par flux » pendant un `spike`, avant et
après.

## Repartir de zéro

Les checkpoints sont dans le volume `realtime-checkpoints`. Si les topics Kafka ont été recréés (volume
`kafka-data` supprimé), le job refuse de démarrer (« data loss ») : c'est voulu. Dans ce cas :

```powershell
docker compose rm -sf realtime
docker volume rm fragrancia_realtime-checkpoints
docker compose up -d realtime
```

## Tests

`python -m pytest` dans `realtime/` (Java 17 et `PG_ADMIN_DSN` vers un PostgreSQL de test). Kafka y est remplacé
par des fichiers JSON : le code des transformations et des écritures est le même. Les tests couvrent :
- les fenêtres et le watermark (événement tardif ignoré) ;
- le dédoublonnage (rejeu du relais) et les rejets ;
- les quatre alertes ;
- la reprise après un arrêt pendant un lot (même `batch_id` rejoué, rien compté deux fois) ;
- le relais de l'outbox quand Kafka est en panne.
