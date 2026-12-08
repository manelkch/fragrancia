# ADR-006 — Ingestion streaming Kafka vers le lake : Spark Structured Streaming, dédoublonnage par `event_id`

**Statut :** proposée

## Contexte

**Besoin :** les mouvements de stock et les livraisons arrivent en continu par Kafka. Le lake doit les ranger
(raw puis staging), calculer le taux de remplissage des entrepôts et lever une alerte au-dessus de 90 %.

**Contraintes :**
- **Quantité de données :** un flux modeste en démo, mais le même code doit tenir des pics (soldes).
- **Vitesse :** la logistique veut son indicateur en quelques secondes (cible indicative : p95 < 5 s, énoncé).
- **Exactitude :** un mouvement de stock compté deux fois ou perdu fausse le taux de remplissage.
- **Coût :** open source, tout dans Docker.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| **Spark Structured Streaming** (au moins une fois + dédoublonnage par `event_id`) | Même moteur que le batch ; checkpoint intégré ; messages invalides isolés sans arrêter le flux | Latence de quelques secondes (micro-batch) ; une étape de dédoublonnage à écrire |
| Spark + sink transactionnel Delta seul (exactly-once natif) | Pas de dédoublonnage explicite | Ne protège pas contre un producteur qui renvoie deux fois le même événement |
| Consommateur Python simple (confluent-kafka) | Très léger, latence faible | Aucun checkpoint, pas de passage à l'échelle, tout à écrire (reprise, états) |
| Kafka Connect vers S3 | Aucune ligne de code | Pas de validation ni de rejets ; peu de contrôle sur les zones |

## Décision

Nous choisissons **Spark Structured Streaming** en deux étapes : Kafka → raw (copie brute, Parquet) puis raw →
staging (Delta, parsé, validé, dédoublonné). Entre données toujours exactes et disponibilité (CAP), le flux choisit
la **disponibilité** : un message illisible est mis de côté, il n'arrête jamais le flux (BASE).

**Niveau de garantie : exactly-once effectif.** Spark garantit « au moins une fois » de bout en bout (offsets dans le
checkpoint, journal des fichiers écrits) ; le dédoublonnage par `event_id` (dans le lot et contre le staging existant)
transforme cela en « une seule fois » dans les tables. Le producteur est lui aussi idempotent.

## Conséquences

- **Ce que ça apporte :** reprise après panne sans perte ni doublon (démo : arrêt brutal du conteneur
  `lake-stream`, puis `stream_check`) ; rejets conservés avec le message brut.
- **Ce que ça coûte :**
  - une latence liée au micro-batch et aux écritures Delta sur MinIO. Elle est mesurée en continu (table `monitoring/stream_latency_events`, p50, p95 et max dans `stream_check`). **Première mesure : p95 = 50 s**, avec un calcul des indicateurs qui relisait tout à chaque tour. Après optimisation (calcul incrémental, aucun calcul à vide, rapports qualité regroupés), p95 = **À COMPLÉTER** s. La cible indicative de l'énoncé (p95 < 5 s pour la logistique) relève du chemin chaud du volet 4 : le lake reste le chemin durable, de l'ordre de quelques secondes à quelques dizaines de secondes ;
  - un fichier par lot : l'entretien `OPTIMIZE` et `VACUUM` est nécessaire ;
  - le dédoublonnage lit la table staging à chaque lot : à remplacer par un `MERGE` Delta si le volume grossit.
- **Risques :**
  - rejeu d'un lot après un plantage : les messages invalides déjà rejetés peuvent l'être une seconde fois dans `_rejects` (les événements valides, eux, ne sont jamais comptés deux fois) ;
  - le taux de remplissage « live » = dernier snapshot batch + mouvements postérieurs : il dérive si un mouvement n'est jamais publié, et se recale à chaque batch ;
  - démarrer raw → staging avant que Kafka → raw ait validé un lot fait rater des paquets : le service attend ce premier lot (bug constaté pendant les tests, corrigé, test de non-régression).
- **Plan B :** passer à Flink si la latence doit tomber sous la seconde ; `MERGE INTO` Delta pour un dédoublonnage plus économique.
