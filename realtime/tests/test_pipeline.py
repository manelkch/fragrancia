"""Le pipeline complet, Kafka remplacé par des fichiers JSON (une ligne = un message) : parse, contrôle,
watermark, dédoublonnage, fenêtres, alertes, écriture PostgreSQL, puis reprise après un arrêt brutal."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from fragrancia_realtime import job, sink
from fragrancia_realtime.events import TOPIC_CARTS, TOPIC_ORDERS, TOPIC_STOCK


class Feed:
    """Un dossier par topic ; chaque appel à write() dépose un « lot » de messages."""

    def __init__(self, base: Path):
        self.base, self.n = base, 0
        for t in (TOPIC_ORDERS, TOPIC_STOCK, TOPIC_CARTS):
            (base / t).mkdir(parents=True)

    def write(self, topic: str, *messages) -> None:
        self.n += 1
        lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
        (self.base / topic / f"{self.n:04d}.json").write_text("\n".join(lines) + "\n")


def order(eid, etype, oid, total=5000, t="10:00:10"):
    return {"event_id": eid, "event_type": etype, "order_id": oid, "customer_id": 1, "total_cents": total,
            "item_count": 1, "event_time": f"2026-12-08T{t}.000Z"}


def stock(eid, pid, qty_after, delta=-1, etype="RESERVED", t="10:00:10"):
    return {"event_id": eid, "event_type": etype, "product_id": pid, "warehouse_id": 2, "quantity_delta": delta,
            "quantity_after": qty_after, "event_time": f"2026-12-08T{t}.000Z"}


def cart(eid, etype, session, t, product=1, price=18000):
    return {"event_id": eid, "event_type": etype, "session_id": session, "customer_id": 7,
            "product_id": product if etype != "CHECKOUT_COMPLETED" else None, "quantity": 1,
            "unit_price_cents": price, "event_time": f"2026-12-08T{t}.000Z"}


@pytest.fixture()
def run(spark, settings, tmp_path):
    feed = Feed(tmp_path / "in")
    ckpt = str(tmp_path / "checkpoints")
    writers = job.BatchWriters(settings, sink.Sink(settings))

    def _run():
        frames = job.build_frames(lambda topic: spark.readStream.text(str(feed.base / topic)), settings)
        for q in job.start_queries(frames, writers, settings, ckpt, once=True).values():
            q.awaitTermination()
            assert q.exception() is None

    _run.feed, _run.ckpt = feed, Path(ckpt)
    return _run


def one(db, sql):
    return db.execute(sql).fetchone()


def test_orders_window_dedup_and_rejects(run, db):
    run.feed.write(TOPIC_ORDERS,
                   order("e1", "ORDER_CREATED", 1), order("e1", "ORDER_CREATED", 1),   # doublon exact
                   order("e2", "ORDER_PAID", 1, 5000), order("e3", "ORDER_CREATED", 2),
                   order("e4", "ORDER_PAYMENT_FAILED", 2, 60000),
                   "{pas du json", order("e5", "ORDER_TELEPORTED", 3))
    run.feed.write(TOPIC_STOCK, stock("bad1", 0, 5), stock("bad2", 1, -2))  # refusés, le flux ne s'arrête pas
    run()
    assert one(db, "SELECT orders_created, orders_paid, payment_failed, revenue_cents FROM realtime.order_metrics"
               ) == (2, 1, 1, 5000)
    reasons = {r[0] for r in db.execute("SELECT reason FROM realtime.rejected_events")}
    assert reasons == {"JSON illisible", "event_type inconnu", "product_id invalide", "quantity_after négative"}

    # Le relais renvoie les mêmes événements (event_id identiques) dans un lot suivant : rien ne bouge.
    run.feed.write(TOPIC_ORDERS, order("e1", "ORDER_CREATED", 1), order("e2", "ORDER_PAID", 1, 5000))
    run()
    assert one(db, "SELECT orders_created, orders_paid FROM realtime.order_metrics") == (2, 1)


def test_late_events_are_ignored(run, db):
    run.feed.write(TOPIC_ORDERS, order("a", "ORDER_CREATED", 1, t="10:05:00"))
    run()
    # watermark = 10:05:00 - 30 s = 10:04:30 : un événement de 10:00:10 arrive trop tard
    run.feed.write(TOPIC_ORDERS, order("b", "ORDER_CREATED", 2, t="10:00:10"),
                   order("c", "ORDER_CREATED", 3, t="10:05:20"))
    run()
    rows = db.execute("SELECT to_char(window_start AT TIME ZONE 'UTC', 'HH24:MI'), orders_created "
                      "FROM realtime.order_metrics ORDER BY 1").fetchall()
    assert rows == [("10:05", 2)]


def test_stock_near_rupture_alert(run, db):
    run.feed.write(TOPIC_STOCK, stock("s1", 1, 6), stock("s2", 1, 4, t="10:00:20"),
                   stock("s3", 2, 100), {**stock("s4", 3, 0), "quantity_after": None, "event_type": "SHIPPED"})
    run()
    alert = one(db, "SELECT alert_type, entity, value, severity FROM realtime.alerts")
    assert alert == ("STOCK_LOW", "product:1", 4, "warning")
    assert one(db, "SELECT count(DISTINCT product_id) FROM realtime.stock_velocity")[0] == 2  # sans quantity_after : ignoré
    # La fenêtre qui couvre la dernière minute contient les deux réservations ; stock restant = le plus récent.
    assert one(db, "SELECT max(units_out) FROM realtime.stock_velocity WHERE product_id = 1")[0] == 2
    assert one(db, "SELECT DISTINCT quantity_after FROM realtime.stock_velocity WHERE product_id = 1 "
                   "AND window_end > '2026-12-08T10:00:20Z'")[0] == 4


def test_abandoned_cart_detected_when_session_closes(run, db):
    run.feed.write(TOPIC_CARTS,
                   cart("c1", "CART_ITEM_ADDED", "s1", "10:00:00"), cart("c2", "CART_ITEM_ADDED", "s1", "10:00:30"),
                   cart("c3", "CART_ITEM_ADDED", "s2", "10:00:00"), cart("c4", "CHECKOUT_COMPLETED", "s2", "10:00:40"))
    run()
    assert one(db, "SELECT count(*) FROM realtime.cart_sessions")[0] == 0  # sessions encore ouvertes
    run.feed.write(TOPIC_CARTS, cart("c5", "PRODUCT_VIEWED", "s3", "10:10:00"))  # fait avancer le watermark
    run()
    sessions = dict(db.execute("SELECT session_id, abandoned FROM realtime.cart_sessions").fetchall())
    assert sessions == {"s1": True, "s2": False}
    assert one(db, "SELECT alert_type, value FROM realtime.alerts") == ("ABANDONED_CART", 36000)


def test_replayed_batch_after_crash_counts_once(run, db):
    run.feed.write(TOPIC_ORDERS, order("x1", "ORDER_CREATED", 1), order("x2", "ORDER_PAID", 1, 7000))
    run()
    # Arrêt brutal simulé pendant le lot qui contenait les commandes : il a été écrit dans PostgreSQL, mais Spark
    # n'a pas eu le temps de noter qu'il était terminé (commits/) ni de planifier la suite (offsets/ suivants).
    [batch] = db.execute("SELECT batch_id FROM realtime.batch_log WHERE query_name = 'orders'").fetchone()
    for log, first in (("commits", batch), ("offsets", batch + 1)):
        for f in (run.ckpt / "orders" / log).iterdir():
            if int(f.name.strip(".").split(".")[0]) >= first:
                f.unlink()
    run()  # Spark rejoue le même lot (même batch_id) depuis son checkpoint
    assert one(db, "SELECT orders_created, orders_paid, revenue_cents FROM realtime.order_metrics") == (1, 1, 7000)
    assert one(db, "SELECT max(attempts) FROM realtime.batch_log WHERE query_name = 'orders'")[0] == 2
