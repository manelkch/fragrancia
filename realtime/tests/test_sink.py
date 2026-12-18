"""Écriture en base quand plusieurs flux Spark tournent en parallèle (vrai PostgreSQL, sans Spark)."""
import threading

from fragrancia_realtime import sink


def _insert_reject(offset: int):
    row = {"kafka_topic": "t", "reason": "test", "raw_value": "x", "kafka_partition": 0, "kafka_offset": offset}
    return lambda cur: sink.insert_rejects(cur, [row])


def _write_orders_during_stock(out: sink.Sink, stock_fails: bool) -> list[Exception]:
    """Le flux stock ouvre sa transaction ; pendant ce temps, le flux orders écrit et valide son lot."""
    stock_open, orders_done, errors = threading.Event(), threading.Event(), []

    def stock_writer(cur):
        _insert_reject(1)(cur)
        stock_open.set()
        orders_done.wait(10)
        if stock_fails:
            raise ValueError("lot stock en échec")

    def stock():
        try:
            out.write("stock", 1, stock_writer, None, 1)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=stock)
    thread.start()
    try:
        assert stock_open.wait(10)
        out.write("orders", 1, _insert_reject(2), None, 1)
    finally:
        orders_done.set()
        thread.join(10)
    return errors


def _offsets(db) -> list[int]:
    return [o for (o,) in db.execute("SELECT kafka_offset FROM realtime.rejected_events ORDER BY 1")]


def test_two_streams_write_at_the_same_time(settings, db):
    errors = _write_orders_during_stock(sink.Sink(settings), stock_fails=False)
    assert errors == []
    assert _offsets(db) == [1, 2]


def test_failed_batch_does_not_cancel_another_stream(settings, db):
    """Avec une connexion partagée, le lot orders était annoncé comme écrit, puis annulé avec celui du stock."""
    errors = _write_orders_during_stock(sink.Sink(settings), stock_fails=True)
    assert [type(e) for e in errors] == [ValueError]
    assert _offsets(db) == [2]


def test_each_stream_keeps_its_connection(settings, db):
    out = sink.Sink(settings)
    assert out.conn("stock") is out.conn("stock")
    assert out.conn("stock") is not out.conn("orders")
