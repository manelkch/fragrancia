from types import SimpleNamespace

from fragrancia_lake.kafka_admin import TOPICS, ensure_topics


class FakeAdmin:
    def __init__(self, existing=(), fail_times=0):
        self.existing, self.fail_times, self.created = set(existing), fail_times, []

    def list_topics(self, timeout):
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("broker pas prêt")
        return SimpleNamespace(topics={t: None for t in self.existing})

    def create_topics(self, new_topics):
        done = SimpleNamespace(result=lambda: None)
        for t in new_topics:
            self.created.append((t.topic, t.num_partitions))
            self.existing.add(t.topic)
        return {t.topic: done for t in new_topics}


def test_cree_les_topics_manquants_seulement():
    admin = FakeAdmin(existing={TOPICS[0]})
    ensure_topics("x", admin=admin, delay=0)
    assert admin.created == [(TOPICS[1], 3)]


def test_attend_que_kafka_soit_pret():
    admin = FakeAdmin(fail_times=2)
    ensure_topics("x", admin=admin, delay=0)
    assert {t for t, _ in admin.created} == set(TOPICS)


def test_rien_a_faire_si_tout_existe():
    admin = FakeAdmin(existing=set(TOPICS))
    ensure_topics("x", admin=admin, delay=0)
    assert admin.created == []
