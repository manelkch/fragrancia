from pymongo import MongoClient
from pymongo.collection import Collection

from app import config

# Un seul client MongoDB pour tout le service : il gère lui-même un pool de connexions.
_client: MongoClient | None = None


def get_collection() -> Collection:
    global _client
    if _client is None:
        _client = MongoClient(
            host=config.MONGO_HOST,
            port=config.MONGO_PORT,
            username=config.MONGO_USER,
            password=config.MONGO_PASSWORD,
            authSource="admin",
            serverSelectionTimeoutMS=2000,
        )
    return _client[config.MONGO_DB]["catalog"]


def reset_client() -> None:
    """Utilisé par les tests après avoir changé la configuration."""
    global _client
    if _client is not None:
        _client.close()
    _client = None
