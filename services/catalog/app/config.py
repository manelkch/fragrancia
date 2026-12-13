import os
from pathlib import Path

from dotenv import load_dotenv

# config.py -> app -> catalog -> services -> fragrancia : le .env est à la racine
ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env")

MONGO_HOST = os.getenv("MONGO_HOST", "localhost")
MONGO_PORT = int(os.getenv("MONGO_PORT", "27017"))
MONGO_DB = os.getenv("MONGO_DB", "market")
MONGO_USER = os.environ["MONGO_INITDB_ROOT_USERNAME"]
MONGO_PASSWORD = os.environ["MONGO_INITDB_ROOT_PASSWORD"]

INVENTORY_URL = os.getenv("INVENTORY_URL", "http://localhost:8003")
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "2"))
AUTH_URL = os.getenv("AUTH_URL", "http://localhost:8005")
ORDERS_URL = os.getenv("ORDERS_URL", "http://localhost:8001")

# Compte technique du Catalogue (rôle service_account) : pour lire les commandes et créer le stock,
# ce que l'utilisateur catalog_manager n'a pas le droit de faire lui-même. Mot de passe : SERVICE_ACCOUNT_PASSWORD,
# sinon DEMO_PASSWORD (même mot de passe pour tous les comptes de démo).
SERVICE_ACCOUNT_EMAIL = os.getenv("SERVICE_ACCOUNT_EMAIL", "svc-catalog@fragrancia.test")
SERVICE_ACCOUNT_PASSWORD = os.getenv("SERVICE_ACCOUNT_PASSWORD") or os.getenv("DEMO_PASSWORD", "")
