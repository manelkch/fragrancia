# Lake Fragrancia (volet 2)

Pipeline batch **raw → staging → curated → consumption** sur MinIO, en Delta Lake, transformé par Spark.
Architecture, règles de passage et indicateurs : [`docs/lake/architecture.md`](../docs/lake/architecture.md) ·
choix : [`ADR-005`](../docs/adr/ADR-005-lakehouse-minio-delta-spark.md).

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

Le pipeline écrit `docs/lake/data_catalog.md` et `docs/lake/quality_report.md`. Console MinIO : http://localhost:9001.

## Démo du retour arrière (time travel Delta)

```bash
docker compose --profile lake run --rm lake-batch python -m fragrancia_lake.jobs.time_travel_demo
```

## Tests (sans Docker)

```bash
cd lake && pip install -r requirements-dev.txt && python -m pytest -q tests
```
Les tests rejouent tout le pipeline sur le seed du projet (via SQLite) en Parquet local. Ils ne couvrent pas Delta
ni MinIO : ces deux parties se vérifient en lançant le pipeline dans Docker.

## Contenu

| Fichier | Rôle |
|---|---|
| `jobs/raw_ingest.py` | PostgreSQL (JDBC, compte lecture seule), MongoDB, CSV → raw |
| `jobs/staging.py` | types, doublons, pseudonymisation, règles qualité, rejets |
| `jobs/curated.py` / `jobs/consumption.py` | modèle métier / agrégats |
| `jobs/render_docs.py` | catalogue et rapport qualité en Markdown |
| `jobs/time_travel_demo.py` | `VERSION AS OF` et `RESTORE` |
| `quality.py`, `catalog.py`, `pii.py`, `lakeio.py` | briques communes |
