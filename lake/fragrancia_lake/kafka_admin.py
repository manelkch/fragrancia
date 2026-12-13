"""Création des topics Kafka du lake. Appelée par le service streaming ET par le simulateur, pour que
l'ordre de démarrage n'ait pas d'importance (Spark refuse de s'abonner à un topic qui n'existe pas)."""
from __future__ import annotations

import time

from fragrancia_lake.events import TOPIC_DELIVERY, TOPIC_STOCK

TOPICS = (TOPIC_STOCK, TOPIC_DELIVERY)
PARTITIONS = 3      # clé = warehouse_id : les événements d'un entrepôt restent dans l'ordre


def ensure_topics(bootstrap: str, attempts: int = 30, delay: float = 2.0, admin=None) -> None:
    """Crée les topics s'ils manquent. Réessaie tant que Kafka n'est pas prêt (démarrage du conteneur)."""
    if admin is None:
        from confluent_kafka.admin import AdminClient
        admin = AdminClient({"bootstrap.servers": bootstrap})
    from confluent_kafka.admin import NewTopic

    last_error = None
    for _ in range(attempts):
        try:
            existing = set(admin.list_topics(timeout=5).topics)
            missing = [t for t in TOPICS if t not in existing]
            if missing:
                futures = admin.create_topics([NewTopic(t, num_partitions=PARTITIONS, replication_factor=1) for t in missing])
                for fut in futures.values():
                    try:
                        fut.result()
                    except Exception as exc:          # créé entre-temps par un autre programme : normal
                        if "TOPIC_ALREADY_EXISTS" not in str(exc):
                            raise
            return
        except Exception as exc:                      # Kafka pas encore prêt
            last_error = exc
            time.sleep(delay)
    raise RuntimeError(f"Impossible de créer les topics Kafka {TOPICS} : {last_error}")
