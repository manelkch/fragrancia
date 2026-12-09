from fragrancia_realtime.metrics import kafka_lag


def test_lag_sums_partitions():
    progress = {"sources": [{"latestOffset": {"t": {"0": 100, "1": 50}}, "endOffset": {"t": {"0": 90, "1": 50}}},
                            {"latestOffset": '{"u": {"0": 7}}', "endOffset": '{"u": {"0": 2}}'}]}
    assert kafka_lag(progress) == 15


def test_lag_unknown_without_progress():
    assert kafka_lag(None) is None
