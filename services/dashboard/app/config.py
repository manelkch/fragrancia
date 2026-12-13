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
