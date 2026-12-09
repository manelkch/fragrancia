# ADR-009 — Temps réel : outbox transactionnelle, Kafka et Spark Structured Streaming vers PostgreSQL

**Statut :** acceptée

## Contexte

**Besoin :** l'onglet « Vue d'ensemble » montre les chiffres du jour (commandes, chiffre d'affaires, panier moyen,
taux de rupture), les commandes heure par heure, les produits bientôt en rupture et quatre alertes en direct :
rupture proche, échecs de paiement, pic de commandes, panier abandonné. Le jury vérifie que ces chiffres viennent
des bases, des API et de Kafka.

**Contraintes (tableau « Streaming et rôles » de l'énoncé) :**
- **Vitesse :** logistique p95 < 5 s (événement → écran) ; paiement p99 < 2 s ; analyste : fraîcheur < 60 s.
- **Exactitude :** écart de comptage = 0 (ni perte ni doublon), même après un arrêt brutal ; reprise < 30 s.
- **Quantité :** quelques événements par seconde en démo, pics de soldes ; état borné en mémoire.
- **Coût :** un seul poste, tout dans Docker.

## Options

| Question | Option retenue | Options écartées |
|---|---|---|
| Publier les événements des services | **Outbox** : l'événement est écrit dans la base du service, dans la même transaction que la commande ; un relais le publie dans Kafka | Publier directement après le `COMMIT` : un plantage ou Kafka en panne entre les deux perd l'événement (commande payée invisible à l'écran). CDC Debezium : même garantie, mais un composant lourd de plus à exploiter |
| Traiter le flux | **Spark Structured Streaming** (micro-lots de 1 à 10 s, fenêtres, watermark, état RocksDB) | Flink : latence plus faible, mais un deuxième moteur à apprendre et à exploiter à côté du Spark du lake. Consommateur Python : pas de fenêtres ni de checkpoint, tout serait à réécrire |
| Où écrire les résultats | **PostgreSQL, schéma `realtime`** (UPSERT par fenêtre), lu par l'API Dashboard et Grafana | Delta sur MinIO : déjà utilisé par le lake, mais quelques dizaines de secondes de latence mesurées (ADR-007). Un topic Kafka de résultats : l'API devrait maintenir sa propre vue |

## Décision

1. **Outbox + relais.** Commandes et Stock écrivent leurs événements dans `orders.outbox` et `inventory.outbox`.
   Le relais publie avec un producteur idempotent (`acks=all`) puis marque `published_at`. Kafka en panne : les
   événements attendent dans la base. Entre cohérence et disponibilité (CAP), la **commande** reste cohérente
   (ACID) ; l'écran est **cohérent à terme** (BASE), avec quelques secondes de retard.
2. **Spark Structured Streaming**, avec un micro-lot par rôle selon son besoin : stock toutes les secondes (fenêtre
   glissante d'1 min, pas de 10 s), commandes toutes les secondes (fenêtre fixe d'1 min), paniers toutes les 30 s
   (fenêtre de session de 30 min, raccourcie à 2 min pour la démo). Watermark de 30 s, et un état compact dans
   RocksDB, oublié après le watermark.
3. **Exactly-once effectif.** Le relais et Kafka garantissent « au moins une fois ». Le job dédoublonne par
   `event_id` (`dropDuplicatesWithinWatermark`). Le checkpoint rejoue le dernier lot avec le même `batch_id` et le
   même état. Le sink écrit par UPSERT, en une transaction par lot. Un lot rejoué réécrit donc les mêmes valeurs,
   et l'identifiant d'alerte, calculé, empêche les doublons.
4. **Navigation simulée.** Les événements de panier, nécessaires à l'alerte « panier abandonné », sont produits par
   le simulateur, car aucun écran ne les émet encore. Les commandes, elles, passent par la vraie API.

## Conséquences

- **Ce que ça apporte :**
  - aucune perte, même quand Kafka est en panne ;
  - une reprise après `docker kill` démontrée : `realtime-check` compare Kafka et PostgreSQL, écart attendu 0 ;
  - un test automatique (CI) rejoue un lot après une panne simulée ;
  - des seuils réglables par variable d'environnement ;
  - le lake reçoit les mêmes événements de stock (`RESERVED`, `RELEASED`), au même format.
- **Ce que ça coûte :**
  - une table et un relais de plus ;
  - un délai du relais (≈ 0,2 s d'attente entre deux lectures) ;
  - la latence du micro-lot, mesurée en continu (histogramme `realtime_end_to_end_latency_seconds` dans Grafana).
    La cible p99 < 2 s du paiement est à la limite d'un micro-lot de 1 s : si elle n'est pas tenue, l'écart est
    assumé et expliqué ;
  - `dashboard_reader` lit `inventory.stock` en lecture seule (« le stock restant est lu dans PostgreSQL »). C'est
    une exception documentée au « un service = son schéma », comme `lake_reader`.
- **Risques :**
  - un événement arrivé après le watermark (30 s) n'est pas compté. Il est mesuré
    (`realtime_late_events_total`) et doit rester à 0 en fonctionnement normal ;
  - topic recréé ou messages expirés avant lecture : le job s'arrête (`failOnDataLoss`) plutôt que de sauter des
    données ;
  - l'outbox grossit : `published_at` permet une purge périodique.
- **Plan B :**
  - passer au déclencheur `continuous` ou à Flink si la latence doit tomber sous la seconde ;
  - Debezium (CDC) à la place du relais si le nombre de services émetteurs augmente ;
  - plus de partitions Kafka (`KAFKA_PARTITIONS`) et de cœurs Spark si le lag grimpe.
