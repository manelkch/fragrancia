import os
from pathlib import Path

from dotenv import load_dotenv

# config.py -> app -> orders -> services -> fragrancia : le .env est à la racine
ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env")

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.environ["POSTGRES_DB"]
POSTGRES_USER = os.environ["POSTGRES_USER"]
POSTGRES_PASSWORD = os.environ["POSTGRES_PASSWORD"]

INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8003")
PAYMENTS_URL = os.getenv("PAYMENTS_URL", "http://localhost:8004")
CATALOG_URL = os.getenv("CATALOG_URL", "http://localhost:8002")
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "2"))