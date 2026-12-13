"""Le schéma protège les données : contraintes, clés étrangères, partitions, index et rôles par service."""
import json

import psycopg
import pytest
from psycopg import errors

from conftest import ROLE_PASSWORDS


def test_le_seed_complet_se_charge(conn):
    counts = conn.execute(
        "SELECT (SELECT count(*) FROM orders.orders), (SELECT count(*) FROM orders.order_items), "
        "(SELECT count(*) FROM payments.payments), (SELECT count(*) FROM inventory.stock), "
        "(SELECT count(*) FROM auth.users)").fetchone()
    # 6 comptes : 4 comptes de démo + svc-orders + svc-catalog (compte technique du Catalogue, ajouté le 13/12)
    assert counts == (3162, 3242, 3162, 2000, 6)


@pytest.mark.parametrize("sql, erreur", [
    ("INSERT INTO orders.order_items (order_id, product_id, quantity, unit_price_cents) VALUES (1, 5, 0, 100)",
     errors.CheckViolation),                                                     # quantité nulle
    ("INSERT INTO orders.order_items (order_id, product_id, quantity, unit_price_cents) VALUES (1, 5, 2, -1)",
     errors.CheckViolation),                                                     # prix négatif
    ("INSERT INTO orders.orders (customer_id, status, total_cents) VALUES (1, 'PERDUE', 100)",
     errors.CheckViolation),                                                     # statut inconnu
    ("INSERT INTO orders.orders (customer_id, status, total_cents) VALUES (1, 'PAID', -5)",
     errors.CheckViolation),                                                     # montant négatif
    ("INSERT INTO orders.orders (customer_id, status, total_cents) VALUES (999999, 'PAID', 100)",
     errors.ForeignKeyViolation),                                                # client inexistant
    ("INSERT INTO orders.orders (customer_id, status) VALUES (1, 'PAID')",
     errors.NotNullViolation),                                                   # montant absent
    ("UPDATE inventory.stock SET quantity = -1 WHERE product_id = 1",
     errors.CheckViolation),                                                     # stock négatif
    ("INSERT INTO payments.payments (order_id, amount_cents, status) VALUES (1, 100, 'OK')",
     errors.CheckViolation),                                                     # statut de paiement inconnu
    ("INSERT INTO inventory.warehouses (name, capacity_units) VALUES ('Vide', 0)",
     errors.CheckViolation),                                                     # capacité nulle
    ("INSERT INTO orders.customers (name, email) VALUES ('Sans arobase', 'pas-un-email')",
     errors.CheckViolation),                                                     # email invalide
])
def test_les_contraintes_refusent_les_valeurs_anormales(conn, sql, erreur):
    with pytest.raises(erreur):
        conn.execute(sql)


def test_une_ligne_de_commande_sans_commande_est_refusee(conn):
    with pytest.raises(errors.NotNullViolation):
        conn.execute("INSERT INTO orders.order_items (order_id, product_id, quantity, unit_price_cents) "
                     "VALUES (999999, 5, 1, 100)")


def test_le_trigger_rattache_la_ligne_a_sa_commande(conn):
    order = conn.execute("INSERT INTO orders.orders (customer_id, status, total_cents, created_at) "
                         "VALUES (1, 'PENDING', 7980, '2026-03-15 10:00+00') RETURNING id, created_at").fetchone()
    conn.execute("INSERT INTO orders.order_items (order_id, product_id, quantity, unit_price_cents) "
                 "VALUES (%s, 12, 2, 3990)", (order[0],))
    conn.execute("INSERT INTO orders.idempotency_keys (key, order_id) VALUES ('k-test', %s)", (order[0],))
    item = conn.execute("SELECT order_created_at FROM orders.order_items WHERE order_id = %s", (order[0],)).fetchone()
    key = conn.execute("SELECT order_created_at FROM orders.idempotency_keys WHERE key = 'k-test'").fetchone()
    assert item[0] == order[1] and key[0] == order[1]


def test_une_commande_va_dans_la_partition_de_son_mois_en_utc(conn):
    where = lambda ts: conn.execute(  # noqa: E731
        "INSERT INTO orders.orders (customer_id, status, total_cents, created_at) VALUES (1, 'PENDING', 1, %s) "
        "RETURNING tableoid::regclass::text", (ts,)).fetchone()[0]
    assert where("2026-10-31 23:30+00") == "orders.orders_2026_10"
    assert where("2026-11-01 00:30+01") == "orders.orders_2026_10"     # 31/10 23:30 UTC
    assert where("2026-11-01 00:30+00") == "orders.orders_2026_11"
    assert where("2031-01-01 00:00+00") == "orders.orders_default"     # hors des mois prévus : jamais refusée


def test_une_requete_sur_un_mois_ne_lit_qu_une_partition(conn):
    plan = conn.execute(
        "EXPLAIN (FORMAT JSON) SELECT count(*) FROM orders.orders "
        "WHERE created_at >= '2026-10-01 00:00+00' AND created_at < '2026-11-01 00:00+00'").fetchone()[0]
    text = json.dumps(plan)
    assert "orders_2026_10" in text
    assert "orders_2026_09" not in text and "orders_2026_11" not in text


def test_les_index_attendus_existent(conn):
    names = {r[0] for r in conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname IN ('orders','payments','inventory','auth')")}
    for idx in ("idx_orders_customer", "idx_orders_created", "idx_orders_status_created", "idx_order_items_product",
                "idx_payments_order", "idx_stock_warehouse"):
        assert idx in names


def test_l_index_client_est_utilise(conn):
    conn.execute("SET enable_seqscan = off")    # sur 3 000 lignes, PostgreSQL lirait parfois toute la table
    plan = json.dumps(conn.execute("EXPLAIN (FORMAT JSON) SELECT * FROM orders.orders WHERE customer_id = 42 "
                                   "ORDER BY created_at DESC LIMIT 20").fetchone()[0])
    assert "customer_id_created_at_idx" in plan


@pytest.mark.parametrize("role, autre_schema", [
    ("orders_svc", "payments.payments"), ("payments_svc", "orders.orders"),
    ("inventory_svc", "auth.users"), ("auth_svc", "inventory.stock"),
])
def test_un_service_ne_lit_jamais_les_tables_d_un_autre(connect_as, role, autre_schema):
    password = ROLE_PASSWORDS[role.replace("_svc", "").upper() + "_DB_PASSWORD"]
    with pytest.raises(errors.InsufficientPrivilege):
        connect_as(role, password).execute(f"SELECT count(*) FROM {autre_schema}")


@pytest.mark.parametrize("role, propre_table", [
    ("orders_svc", "orders.orders"), ("payments_svc", "payments.payments"),
    ("inventory_svc", "inventory.stock"), ("auth_svc", "auth.users"),
])
def test_un_service_lit_ses_propres_tables_mais_n_efface_rien(connect_as, role, propre_table):
    password = ROLE_PASSWORDS[role.replace("_svc", "").upper() + "_DB_PASSWORD"]
    c = connect_as(role, password)
    assert c.execute(f"SELECT count(*) FROM {propre_table}").fetchone()[0] > 0
    with pytest.raises(errors.InsufficientPrivilege):
        c.execute(f"DELETE FROM {propre_table} WHERE false")


# ------------------------------------------------------------------ volet 4 : rôles du temps réel

def test_un_service_ecrit_dans_son_outbox(connect_as):
    c = connect_as("orders_svc", ROLE_PASSWORDS["ORDERS_DB_PASSWORD"])
    c.execute("INSERT INTO orders.outbox (event_id, topic, event_key, event_type, payload) "
              "VALUES (gen_random_uuid(), 't', 'k', 'ORDER_CREATED', '{}')")
    c.rollback()
    with pytest.raises(errors.InsufficientPrivilege):
        connect_as("orders_svc", ROLE_PASSWORDS["ORDERS_DB_PASSWORD"]).execute("SELECT count(*) FROM inventory.outbox")


def test_le_relais_ne_voit_que_les_outbox(connect_as):
    c = connect_as("outbox_relay", ROLE_PASSWORDS["OUTBOX_RELAY_DB_PASSWORD"])
    c.execute("SELECT count(*) FROM orders.outbox").fetchone()
    c.execute("UPDATE inventory.outbox SET published_at = now() WHERE false")
    with pytest.raises(errors.InsufficientPrivilege):
        c.execute("UPDATE orders.outbox SET payload = '{}' WHERE false")     # seule published_at est modifiable
    c.rollback()
    with pytest.raises(errors.InsufficientPrivilege):
        c.execute("SELECT count(*) FROM orders.orders")


def test_le_job_spark_n_ecrit_que_dans_realtime(connect_as):
    c = connect_as("realtime_svc", ROLE_PASSWORDS["REALTIME_DB_PASSWORD"])
    c.execute("INSERT INTO realtime.batch_log (query_name, batch_id, rows_written) VALUES ('t', 1, 0)")
    c.rollback()
    with pytest.raises(errors.InsufficientPrivilege):
        c.execute("SELECT count(*) FROM orders.orders")


def test_le_tableau_de_bord_lit_sans_jamais_ecrire(connect_as):
    c = connect_as("dashboard_reader", ROLE_PASSWORDS["DASHBOARD_DB_PASSWORD"])
    assert c.execute("SELECT count(*) FROM inventory.stock").fetchone()[0] > 0
    c.execute("SELECT count(*) FROM realtime.alerts")
    with pytest.raises(errors.InsufficientPrivilege):
        c.execute("DELETE FROM realtime.alerts WHERE false")
    c.rollback()
    with pytest.raises(errors.InsufficientPrivilege):
        c.execute("SELECT count(*) FROM inventory.reservations")
