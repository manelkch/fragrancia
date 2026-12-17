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
| Où écrire les résultats | **PostgreSQL, schéma `realtime`** (UPSERT par fenêtre), lu par l'API Dashboard et Grafana | Delta sur SILO : déjà utilisé par le lake, mais quelques dizaines de secondes de latence mesurées (ADR-007). Un topic Kafka de résultats : l'API devrait maintenir sa propre vue |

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
4. **Navigation réelle, et simulée pour la charge.** Les événements de panier, nécessaires à l'alerte « panier
   abandonné », viennent de la boutique : chaque clic appelle `POST /v1/navigation/events` (service Commandes), qui
   prend le prix dans le Catalogue (jamais celui du navigateur) et passe par la même outbox que les commandes. La
   route est publique comme le catalogue, avec sa propre limite d'appels à la gateway. Le simulateur produit le
   même format pour générer du volume en démonstration.

## Mesures (poste de démo : PC portable, toute la plateforme dans Docker, 9 décembre 2026)

| Indicateur | Mesuré | Cible (énoncé) | Comment |
|---|---|---|---|
| Écart de comptage Kafka / PostgreSQL après `docker kill` du job pendant le trafic | **0** sur 2 872 événements (2 doublons écartés) | 0 | `realtime-check` |
| Outbox → Kafka (relais) | p95 **0,25 s** | — | `outbox_publish_delay_seconds` |
| Événement → ligne écrite dans PostgreSQL | médiane **2,3 s** (stock), **2,5 s** (commandes) | logistique p95 < 5 s | `updated_at - last_event_time` |
| Idem, p95 | **39 s** (stock), **45 s** (commandes) | p95 < 5 s : **non tenu** | queue due aux blocages ci-dessous |
| Événement → alerte (écran du front, après correctifs) | rupture de stock : **1,3 à 1,7 s** ; échecs de paiement : **1,5 s** | paiement p99 < 2 s | `detected_at - event_time`, colonne « Délai » de l'onglet Vue d'ensemble |
| Idem, avant correctifs | rupture : moyenne 6,8 s ; paiement : 3,7 à 13,6 s | | lot des commandes toutes les 5 s, blocages du poste |
| Lag Kafka en régime normal | **0** | < 1 000 | `realtime_kafka_lag_messages` |
| Messages tardifs (après le watermark) | **0** | — | `realtime_late_events_total` |

**Lecture.**
- **En régime normal, la cible logistique est tenue** (2 à 3 s). Les lignes en retard arrivent par paquets : les
  8 plus en retard ont toutes été écrites en 3 secondes (16:25:40-43, heure de Paris). C'est le moment où un
  scénario du simulateur démarrait (l'alerte de paiement est détectée à la même seconde).
  Ce démarrage chargeait 300 produits avec leur stock, soit 300 appels au service Stock. Sur un poste qui fait
  tourner ~25 conteneurs, les micro-lots sont alors passés de ~1,7 s à 10 s, et le retard s'est accumulé.
  Correctifs appliqués :
  - le simulateur ne demande plus le stock qu'au scénario `rush` ;
  - les flux paniers et rejets ne passent plus que toutes les 30 s ;
  - le streaming du lake (un deuxième Spark) est arrêté pendant la démo temps réel.
- **Paiement : 1,5 s mesuré, sous les 2 s visées**, une fois le lot des commandes passé de 5 s à 1 s et les blocages
  du poste supprimés. Décomposition :
  - attente du lot : jusqu'à 1 s ;
  - traitement : moins d'1 s au repos ;
  - relais : 0,25 s.

  Ce n'est pas encore un p99 au sens strict : quelques alertes seulement ont été mesurées. Sous charge, le
  micro-lot reste la limite. En production, on dédierait des cœurs au job, ou on passerait ce seul flux en
  déclencheur `continuous` ou sur Flink (plan B).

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
