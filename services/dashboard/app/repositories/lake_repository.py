"""Lecture d'une table Delta du Data Lake (MinIO), avec la librairie deltalake : pas de Spark ni de Java ici.

Le calcul est fait par le lake (job lake-stream) ; ce service ne fait que lire le résultat le plus récent.
"""
from deltalake import DeltaTable

from app import config
from app.exceptions import LakeUnavailable


def _storage_options() -> dict:
    if not config.LAKE_FILL_RATE_URI.startswith("s3://"):
        return {}                                   # chemin local : tests seulement
    return {
        "AWS_ENDPOINT_URL": config.MINIO_ENDPOINT,
        "AWS_ACCESS_KEY_ID": config.MINIO_LAKE_READER_USER,
        "AWS_SECRET_ACCESS_KEY": config.MINIO_LAKE_READER_PASSWORD,
        "AWS_REGION": "us-east-1",                  # MinIO l'ignore, mais le client S3 en exige une
        "AWS_ALLOW_HTTP": "true",                   # réseau Docker interne, sans TLS
        "timeout": config.LAKE_TIMEOUT,
        "connect_timeout": config.LAKE_TIMEOUT,
    }


def read_fill_rates() -> list[dict]:
    """Dernière version de consumption.warehouse_fill_rate_live, une ligne par entrepôt."""
    try:
        table = DeltaTable(config.LAKE_FILL_RATE_URI, storage_options=_storage_options())
        return table.to_pyarrow_table().to_pylist()
    except Exception as exc:  # table absente, MinIO arrêté, droits refusés : même réponse pour l'appelant
        raise LakeUnavailable(f"{type(exc).__name__}: {exc}") from exc
