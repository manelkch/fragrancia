# ADR-006 — Lakehouse : MinIO + Delta Lake + Spark, en 4 zones

**Statut :** proposée

## Contexte

**Besoin :** donner aux équipes BI, marketing et logistique une vue analytique unifiée des commandes, paiements,
stocks et catalogue, sans interroger les bases des services (volet 3) et sans les ralentir.

**Contraintes :**
- **Quantité de données :** quelques milliers de commandes dans le seed, des millions d'événements par jour visés
  (énoncé). Des sources de formes différentes : tables SQL, documents JSON, fichiers CSV.
- **Vitesse :** l'analytique peut attendre quelques minutes en batch ; la logistique veut ses indicateurs en quelques secondes (streaming, étape suivante).
- **Exactitude :** une table lue pendant qu'elle est réécrite ne doit jamais apparaître à moitié écrite ; on doit pouvoir revenir en arrière après une erreur.
- **Données personnelles :** l'email des clients ne doit pas dépasser la zone staging.
- **Coût :** open source, tout dans Docker sur un poste.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| **Delta Lake sur MinIO, traité par Spark** | Écritures atomiques, historique des versions, `RESTORE`, fonctionne par simple chemin (pas de catalogue à installer) | Très lié à Spark ; les petits fichiers s'accumulent sans compaction |
| Apache Iceberg | Standard ouvert, lu par beaucoup de moteurs | Demande un catalogue (REST, Hadoop…) en plus : plus de pièces à faire tourner |
| Parquet seul sur MinIO | Le plus simple | Aucune garantie : un job interrompu laisse des fichiers à moitié écrits, pas de retour arrière |
| Tout dans PostgreSQL (entrepôt SQL) | Une seule techno | L'analytique concurrence les commandes ; mal adapté aux documents JSON et aux gros volumes |

## Décision

Nous choisissons **MinIO + Delta Lake + Spark**, avec 4 zones (un bucket chacune) :
**raw** (copie brute, Parquet, une partition par jour d'ingestion, bucket versionné), **staging** (typé, dédoublonné,
contrôlé, email remplacé par un code), **curated** (modèle métier croisé entre domaines), **consumption** (agrégats prêts à lire).

**Pourquoi :** entre des données toujours exactes et un service toujours disponible (CAP), l'analytique choisit la
**disponibilité avec un léger retard** (BASE) : le lake est alimenté par copie, il peut avoir quelques minutes de
retard sur les bases, mais ses lectures ne sont jamais bloquées. À l'intérieur du lake, Delta garde l'exactitude :
chaque écriture est atomique (tout ou rien) et crée une nouvelle version. Delta est préféré à Iceberg parce qu'il
fonctionne sans catalogue séparé avec Spark et MinIO, et que le retour arrière est une commande (`RESTORE`).

## Conséquences

- **Ce que ça apporte :** retour à une version précédente (démo : `time_travel_demo.py`) ; qualité contrôlée avant
  chaque passage de zone ; lignes en erreur conservées dans `staging/_rejects` ; catalogue et lignage générés à chaque exécution.
- **Ce que ça coûte :** une image Spark (~1 Go), un pipeline à lancer et à surveiller, un retard de fraîcheur.
- **Risques :**
  - le **raw contient encore l'email et le nom** des clients. Seuls les jobs du lake (compte administrateur MinIO) y accèdent. Les consommateurs reçoivent le compte `MINIO_LAKE_READER_USER`, limité en lecture à `curated` et `consumption` : la politique MinIO `lake-reader` est vérifiée au démarrage par le service `minio-access`. Plan B : un compte dédié aux jobs, distinct de l'administrateur ;
  - le sel de pseudonymisation (`PII_SALT`) est un secret : s'il fuit, les emails peuvent être retrouvés par essai ;
  - les petits fichiers Delta s'accumulent (compaction `OPTIMIZE` à prévoir si les volumes grossissent).
- **Plan B :** Iceberg avec un catalogue REST si un autre moteur que Spark doit lire les tables ; pour de petits volumes, DuckDB lit très bien du Parquet.

## Mise à jour (décembre 2026) : SILO à la place de MinIO

Le stockage objet tourne désormais sur **SILO** (image `pgsty/silo`), qui reprend MinIO : même API S3, même console (http://localhost:9001) et même client `mc`. La décision ci-dessus reste valable telle quelle : Delta Lake et Spark parlent S3, ils ne voient pas la différence, et aucune ligne de code n'a changé. Les noms techniques hérités (service `minio`, variables `MINIO_*`, politique `lake-reader`) sont conservés pour ne pas casser les fichiers `.env` existants.
