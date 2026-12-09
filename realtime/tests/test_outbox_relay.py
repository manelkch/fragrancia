"""Relais de l'outbox : ce qui est confirmé par Kafka est marqué publié, le reste attend (rien n'est perdu)."""
import json
import uuid

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from fragrancia_realtime import outbox_relay


class FakeProducer:
    """Comme confluent_kafka.Producer : produce() puis flush() appelle les callbacks de livraison."""

    def __init__(self, fail=False):
        self.fail, self.sent, self._pending = fail, [], []

    def produce(self, topic, key, value, on_delivery):
        self._pending.append((topic, key, value, on_delivery))

    def poll(self, _timeout):
        return 0

    def flush(self, _timeout):
        for topic, key, value, cb in self._pending:
            if self.fail:
                cb("Broker: not available", None)
            else:
                self.sent.append((topic, key.decode(), json.loads(value)))
                cb(None, None)
        self._pending = []
        return 0


def add(db, schema, n, topic="fragrancia.order-events"):
    for i in range(n):
        eid = str(uuid.uuid4())
        db.execute(f"INSERT INTO {schema}.outbox (event_id, topic, event_key, event_type, payload) "
                   "VALUES (%s, %s, %s, 'ORDER_CREATED', %s)", (eid, topic, str(i), Jsonb({"event_id": eid, "n": i})))


@pytest.fixture()
def conn(pg_dsn, db):
    with psycopg.connect(pg_dsn, row_factory=dict_row, autocommit=True) as c:
        yield c


def test_publishes_in_order_and_marks(conn, db):
    add(db, "orders", 3)
    producer = FakeProducer()

    assert outbox_relay.relay_once(conn, producer, "orders") == 3
    assert [m[2]["n"] for m in producer.sent] == [0, 1, 2]
    assert [m[1] for m in producer.sent] == ["0", "1", "2"]       # clé Kafka = event_key
    assert outbox_relay.pending(conn, "orders") == 0
    assert outbox_relay.relay_once(conn, producer, "orders") == 0  # rien à renvoyer


def test_kafka_down_keeps_events_waiting(conn, db):
    add(db, "inventory", 2, topic="fragrancia.stock-events")

    with pytest.raises(outbox_relay.DeliveryError):
        outbox_relay.relay_once(conn, FakeProducer(fail=True), "inventory")
    assert outbox_relay.pending(conn, "inventory") == 2           # rien de marqué, rien de perdu

    producer = FakeProducer()
    assert outbox_relay.relay_once(conn, producer, "inventory") == 2  # Kafka revenu : tout part
    assert len({m[2]["event_id"] for m in producer.sent}) == 2
