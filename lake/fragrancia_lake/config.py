"""Configuration du lake, lue dans l'environnement (jamais de secret écrit dans le code)."""
import os

ZONES = ("raw", "staging", "curated", "consumption")


def lake_root() -> str:
    """'s3a' = MinIO (un bucket par zone). Un chemin local ne sert qu'aux tests."""
    return os.getenv("LAKE_ROOT", "s3a")


def lake_format() -> str:
    """'delta' en vrai. 'parquet' uniquement pour les tests locaux sans les jars Delta."""
    return os.getenv("LAKE_FORMAT", "delta")


def zone_path(zone: str, *parts: str) -> str:
    if zone not in ZONES:
        raise ValueError(f"Zone inconnue : {zone} (attendu : {ZONES})")
    rel = "/".join(parts)
    if lake_root() == "s3a":
        return f"s3a://{zone}/{rel}"
    return f"{lake_root()}/{zone}/{rel}"


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Variable d'environnement manquante : {name} (voir .env.example)")
    return value


def pii_salt() -> str:
    salt = require_env("PII_SALT")
    if len(salt) < 16:
        raise RuntimeError("PII_SALT doit faire au moins 16 caractères")
    return salt
