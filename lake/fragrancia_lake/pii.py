"""Protection des données personnelles : l'email devient un code dès la zone staging."""
from pyspark.sql import Column
from pyspark.sql import functions as F


def pseudonymize(col: Column, salt: str) -> Column:
    """Hachage salé (SHA-256 + sel secret) de l'email normalisé, tronqué à 16 caractères hexadécimaux.
    Même email -> même code (on peut toujours compter les commandes par client), mais le code
    ne permet pas de retrouver l'email sans le sel. Email nul -> code nul (rejeté par la qualité)."""
    normalized = F.lower(F.trim(col))
    return F.concat(F.lit("cus_"), F.substring(F.sha2(F.concat(F.lit(salt), normalized), 256), 1, 16))
