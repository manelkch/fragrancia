# Lake Fragrancia (volet 2)

Pipeline batch **raw → staging → curated → consumption** sur MinIO, en Delta Lake, transformé par Spark.
Architecture, règles de passage et indicateurs : [`docs/lake/architecture.md`](../docs/lake/architecture.md) ·
choix : [`ADR-006`](../docs/adr/ADR-006-lakehouse-minio-delta-spark.md).

## Lancer

```bash
# .env : renseigner LAKE_DB_PASSWORD et PII_SALT (voir .env.example)
docker compose up -d --build            # crée aussi les 4 buckets (minio-init) et le compte lake_reader
bash data/generator/load.sh             # une fois : charge les données de départ
docker compose --profile lake run --rm --build lake-batch
```

Base PostgreSQL déjà créée avant ce volet ? Créer le compte de lecture sans tout effacer :
`docker exec fragrancia-postgres bash /docker-entrypoint-initdb.d/03-lake-role.sh`
(le fichier n'est monté qu'après un `docker compose up -d` avec le compose à jour).

Pour lire le lake depuis une autre application (API, outil de BI), utiliser le compte en lecture seule
`MINIO_LAKE_READER_USER` : il voit `curated` et `consumption`, jamais `raw` (données personnelles).

Le pipeline écrit `docs/lake/data_catalog.md` et `docs/lake/quality_report.md`. Console MinIO : http://localhost:9001.

## Streaming Kafka → lake

Prérequis : le batch a tourné au moins une fois (il fournit le snapshot du stock).

```bash
docker compose --profile lake up -d --build lake-stream     # service continu (redémarre tout seul)
docker compose --profile lake run --rm lake-simulator --scenario normal --count 200
docker compose --profile lake run --rm lake-simulator --scenario saturate --warehouse 2   # Lyon > 90 %
docker compose logs -f lake-stream                          # lots traités (premier démarrage : 1 à 2 min)
```

Les tables `consumption/warehouse_fill_rate_live` et `consumption/alerts_current` se mettent à jour toutes les 5 s.
La latence événement → écran (p50, p95, max sur 10 min) s'affiche dans `stream_check` et environ chaque minute dans
les logs de `lake-stream`. Cible indicative de l'énoncé pour la logistique : p95 < 5 s.
Le simulateur remplace le producteur réel : format dans [`contracts/events.md`](../contracts/events.md).

**Démo de panne (exigée par l'énoncé) :**

```bash
docker compose --profile lake run --rm lake-simulator --scenario normal --count 2000 --rate 100 &
docker kill fragrancia-lake-stream                          # arrêt brutal en plein flux
docker compose --profile lake up -d lake-stream             # redémarre depuis le checkpoint
docker compose --profile lake run --rm lake-stream python -m fragrancia_lake.jobs.stream_check
```

`stream_check` compare raw et staging : **doublons = 0**, et les « manquants » doivent revenir à 0 une fois le service rattrapé.
Scénario `dirty` : doublons, messages illisibles et valeurs interdites (rejets visibles dans `quality_report.md`).

### Repartir de zéro (points de reprise)

Chaque étape du flux garde son point de reprise dans `raw/_checkpoints/` (MinIO) :

| Point de reprise | À supprimer quand… |
|---|---|
| `kafka_to_raw` | les logs disent `offset was changed … some data may have been missed` : Kafka a perdu ses messages (conteneur recréé, messages expirés) et le flux s'arrête volontairement |
| `raw_to_staging` | `stream_check` montre des « manquants » qui ne baissent pas |

Sans risque pour les données : l'étape relit tout ce qui est disponible, et le dédoublonnage par `event_id` ignore
les événements déjà présents en staging. Remplacer `NOM` par `kafka_to_raw` ou `raw_to_staging` :

```powershell
docker compose stop lake-stream
docker compose --profile lake run --rm lake-stream python -c "from fragrancia_lake.spark import get_spark; from fragrancia_lake.config import zone_path; s=get_spark('reset'); p=s.sparkContext._jvm.org.apache.hadoop.fs.Path(zone_path('raw','_checkpoints','NOM')); print('supprimé :', p.getFileSystem(s.sparkContext._jsc.hadoopConfiguration()).delete(p, True))"
docker compose --profile lake up -d lake-stream
```

## Entretien des tables Delta

```bash
docker compose --profile lake run --rm lake-batch python -m fragrancia_lake.jobs.maintenance
```

Compacte les petits fichiers (`OPTIMIZE`) et supprime ceux des versions de plus de 7 jours (`VACUUM`) : le retour
arrière reste possible sur 7 jours. On peut le lancer pendant que le streaming tourne.

## Démo du retour arrière (time travel Delta)

```bash
docker compose --profile lake run --rm lake-batch python -m fragrancia_lake.jobs.time_travel_demo
```

## Tests (sans Docker)

```bash
cd lake && pip install -r requirements-dev.txt && python -m pytest -q tests
```
Les tests rejouent tout le pipeline batch sur le seed du projet (via SQLite) et le streaming raw → staging (checkpoint,
doublons, rejets) en Parquet local. Ils ne couvrent ni Delta, ni MinIO, ni le vrai Kafka : ces parties se vérifient
en lançant le pipeline dans Docker.

## Contenu

| Fichier | Rôle |
|---|---|
| `jobs/raw_ingest.py` | PostgreSQL (JDBC, compte lecture seule), MongoDB, CSV → raw |
| `jobs/staging.py` | types, doublons, pseudonymisation, règles qualité, rejets |
| `jobs/curated.py` / `jobs/consumption.py` | modèle métier / agrégats |
| `jobs/render_docs.py` | catalogue et rapport qualité en Markdown |
| `jobs/time_travel_demo.py` | `VERSION AS OF` et `RESTORE` |
| `jobs/stream_ingest.py`, `jobs/stream_run.py` | Kafka → raw → staging (checkpoint, validation, dédoublonnage) |
| `jobs/live.py` | taux de remplissage live, alertes, dernier statut de livraison |
| `jobs/simulate.py`, `simulator.py`, `jobs/stream_check.py` | producteur simulé et contrôle du flux |
| `events.py` | topics, schémas et règles des événements |
| `jobs/maintenance.py` | entretien Delta : `OPTIMIZE` et `VACUUM` |
| `quality.py`, `catalog.py`, `pii.py`, `lakeio.py` | briques communes |
