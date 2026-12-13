# ADR-007 — Ingestion streaming Kafka vers le lake : Spark Structured Streaming, dédoublonnage par `event_id`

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
  - une latence liée au micro-batch et aux écritures Delta sur MinIO, mesurée en continu (table `monitoring/stream_latency_events`, p50, p95 et max dans `stream_check`, durée de chaque étape dans les logs) :

    | Mesure (1 000 événements à 50/s, poste de développement) | Avant optimisation | Après |
    |---|---|---|
    | Latence événement → staging, p95 | 38,9 s | 24,0 s |
    | Latence événement → écran, p95 | 50,0 s | **42,9 s** |
    | Durée d'une mise à jour des indicateurs live | ≈ 40 s, en continu même sans message | 7,2 s, seulement quand des mouvements arrivent |
    | Messages en retard 1 min après l'envoi | 700 / 1 000 | 0 (lag Kafka = 0) |

    Le temps restant est dans le lot raw → staging (≈ 18 s) : par topic, décodage, dédoublonnage contre la table staging, contrôles qualité, comptages et écriture Delta, soit une quinzaine de calculs Spark à environ une seconde chacun sur MinIO. Les regrouper ferait gagner quelques secondes, sans atteindre 5 s.
  - **Écart à la cible assumé :** la cible indicative de l'énoncé (p95 < 5 s pour la logistique) relève du **chemin chaud** : le traitement en mémoire du volet 4 (Spark Structured Streaming sur Kafka, fenêtres, watermark), sans écriture disque à chaque événement. Le lake est le **chemin durable** : chaque événement y est contrôlé, dédoublonné, historisé et récupérable, ce qui coûte quelques dizaines de secondes sur ce poste. L'alerte de saturation reste utile à cette échelle de temps (un entrepôt ne se remplit pas en une minute) ;
  - un fichier par lot : l'entretien `OPTIMIZE` et `VACUUM` est nécessaire ;
  - le dédoublonnage lit la table staging à chaque lot : à remplacer par un `MERGE` Delta si le volume grossit.
- **Risques :**
  - rejeu d'un lot après un plantage : les messages invalides déjà rejetés peuvent l'être une seconde fois dans `_rejects` (les événements valides, eux, ne sont jamais comptés deux fois) ;
  - le taux de remplissage « live » = dernier snapshot batch + mouvements postérieurs : il dérive si un mouvement n'est jamais publié, et se recale à chaque batch ;
  - démarrer raw → staging avant que Kafka → raw ait validé un lot fait rater des paquets : le service attend ce premier lot (bug constaté pendant les tests, corrigé, test de non-régression).
- **Plan B :** regrouper les calculs du lot raw → staging en deux ou trois passes (gain estimé : quelques secondes) ; passer à Flink ou à un chemin chaud en mémoire si la latence doit tomber sous la seconde ; `MERGE INTO` Delta pour un dédoublonnage plus économique.
