"""Création des topics du temps réel (le job et le relais l'appellent au démarrage : l'ordre de lancement
des conteneurs n'a pas d'importance, et Spark refuse de s'abonner à un topic qui n'existe pas)."""
from __future__ import annotations

import time

from fragrancia_realtime.events import TOPICS


def ensure_topics(bootstrap: str, partitions: int = 3, attempts: int = 30, delay: float = 2.0, admin=None) -> None:
    """Crée les topics manquants. Un topic existant n'est pas modifié (pour ajouter des partitions :
    kafka-topics.sh --alter, voir realtime/README.md)."""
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
                futures = admin.create_topics(
                    [NewTopic(t, num_partitions=partitions, replication_factor=1) for t in missing])
                for fut in futures.values():
                    try:
                        fut.result()
                    except Exception as exc:  # créé entre-temps par un autre programme : normal
                        if "TOPIC_ALREADY_EXISTS" not in str(exc):
                            raise
            return
        except Exception as exc:  # Kafka pas encore prêt
            last_error = exc
            time.sleep(delay)
    raise RuntimeError(f"Impossible de créer les topics Kafka {TOPICS} : {last_error}")
