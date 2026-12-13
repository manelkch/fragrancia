import os
from pathlib import Path

from dotenv import load_dotenv

# config.py -> app -> assistant -> services -> fragrancia : le .env est à la racine
ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env")

CATALOG_URL = os.getenv("CATALOG_URL", "http://localhost:8002")
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "10"))

# Fournisseur du LLM : Google Gemini (offre gratuite). La clé n'est jamais écrite dans le code ni dans Git.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
CHAT_MODEL = os.getenv("ASSISTANT_CHAT_MODEL", "gemini-flash-lite-latest")
# Embeddings LOCAUX (fastembed) : modèle multilingue léger, gratuit, sans quota.
EMBEDDING_MODEL = os.getenv("ASSISTANT_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
EMBEDDING_BATCH = int(os.getenv("ASSISTANT_EMBEDDING_BATCH", "64"))
LLM_TIMEOUT_MS = int(os.getenv("ASSISTANT_LLM_TIMEOUT_MS", "30000"))

# Où l'index (vecteurs + fiches) est enregistré pour survivre à un redémarrage.
INDEX_DIR = Path(os.getenv("ASSISTANT_INDEX_DIR", str(ROOT_DIR / ".assistant-index")))
EMBEDDING_CACHE_DIR = Path(os.getenv("ASSISTANT_MODEL_CACHE", str(INDEX_DIR / "models")))
