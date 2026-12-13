import os
from pathlib import Path

from dotenv import load_dotenv

# config.py -> app -> dashboard -> services -> fragrancia : le .env est à la racine
ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env")

# Rôle dashboard_reader : lecture seule du schéma realtime et du stock (volet 4, ADR-009).
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.environ["POSTGRES_DB"]
POSTGRES_USER = os.environ["POSTGRES_USER"]
POSTGRES_PASSWORD = os.environ["POSTGRES_PASSWORD"]

TIMEZONE = os.getenv("DASHBOARD_TIMEZONE", "Europe/Paris")       # la « journée » des chiffres du jour
LOW_STOCK_UNITS = int(os.getenv("ALERT_LOW_STOCK_UNITS", "5"))     # mêmes seuils que le job temps réel
STOCKOUT_HORIZON_MINUTES = float(os.getenv("ALERT_STOCKOUT_HORIZON_MINUTES", "10"))
CACHE_SECONDS = float(os.getenv("DASHBOARD_CACHE_SECONDS", "2"))   # levier « cache sur l'API » (énoncé)

# Onglet Logistique : taux de remplissage calculé par le Data Lake (table Delta du job lake-stream, volets 2 et 4).
# Compte MinIO LECTEUR (curated et consumption seulement, jamais raw : lake/minio/minio-access.sh).
LAKE_FILL_RATE_URI = os.getenv("LAKE_FILL_RATE_URI", "s3://consumption/warehouse_fill_rate_live")
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://localhost:9000")
MINIO_LAKE_READER_USER = os.getenv("MINIO_LAKE_READER_USER", "")
MINIO_LAKE_READER_PASSWORD = os.getenv("MINIO_LAKE_READER_PASSWORD", "")
LAKE_TIMEOUT = os.getenv("LAKE_TIMEOUT", "3s")   # MinIO arrêté : réponse 503 rapide, pas d'attente sans fin
