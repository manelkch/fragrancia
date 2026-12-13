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
AUTH_URL = os.getenv("AUTH_URL", "http://localhost:8005")

# Compte technique de Commandes (rôle service_account). Mot de passe : SERVICE_ACCOUNT_PASSWORD,
# sinon DEMO_PASSWORD (même mot de passe pour tous les comptes de démo).
SERVICE_ACCOUNT_EMAIL = os.getenv("SERVICE_ACCOUNT_EMAIL", "svc-orders@fragrancia.test")
SERVICE_ACCOUNT_PASSWORD = os.getenv("SERVICE_ACCOUNT_PASSWORD") or os.getenv("DEMO_PASSWORD", "")

# Résilience (étape 6)
RETRY_ATTEMPTS = int(os.getenv("RETRY_ATTEMPTS", "3"))
RETRY_WAIT_SECONDS = float(os.getenv("RETRY_WAIT_SECONDS", "0.2"))
BREAKER_FAIL_MAX = int(os.getenv("BREAKER_FAIL_MAX", "3"))
BREAKER_RESET_SECONDS = float(os.getenv("BREAKER_RESET_SECONDS", "30"))
BULKHEAD_MAX_CONCURRENT = int(os.getenv("BULKHEAD_MAX_CONCURRENT", "10"))
BULKHEAD_WAIT_SECONDS = float(os.getenv("BULKHEAD_WAIT_SECONDS", "0.5"))
