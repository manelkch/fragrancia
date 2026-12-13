-- =================================================================================================
-- Volet 4 : temps réel
--
--  1. Outbox (orders.outbox, inventory.outbox) : chaque service écrit ses événements dans SA base, dans la MÊME
--     transaction que la donnée métier. Un relais (realtime/outbox_relay) les publie ensuite dans Kafka.
--     Commande enregistrée <=> événement enregistré : aucun événement perdu si Kafka est en panne (ADR-009).
--  2. Schéma realtime : résultats du job Spark Structured Streaming (agrégats par fenêtre, alertes), lus par
--     le service Dashboard (GET /v1/dashboard/summary) et par Grafana.
--
-- Rejouable (IF NOT EXISTS). Exécuté au premier démarrage après 04-service-roles.sh. Pour une base existante :
--   docker exec -i fragrancia-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < db/postgreSQL/volet4.sql
-- =================================================================================================

-- ---------------------------------------------------------------- Outbox (une table par service émetteur)
-- published_at NULL = pas encore envoyé à Kafka. event_id est repris tel quel dans le message Kafka :
-- si le relais renvoie un message après une panne, le consommateur le reconnaît et l'ignore.
CREATE TABLE IF NOT EXISTS orders.outbox (
    id            BIGSERIAL PRIMARY KEY,
    event_id      UUID        NOT NULL UNIQUE,
    topic         TEXT        NOT NULL,
    event_key     TEXT        NOT NULL,
    event_type    TEXT        NOT NULL,
    payload       JSONB       NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at  TIMESTAMPTZ
);
-- Le relais ne lit que les événements en attente : index partiel, minuscule même avec des millions de lignes.
CREATE INDEX IF NOT EXISTS idx_orders_outbox_pending ON orders.outbox (id) WHERE published_at IS NULL;

CREATE TABLE IF NOT EXISTS inventory.outbox (
    id            BIGSERIAL PRIMARY KEY,
    event_id      UUID        NOT NULL UNIQUE,
    topic         TEXT        NOT NULL,
    event_key     TEXT        NOT NULL,
    event_type    TEXT        NOT NULL,
    payload       JSONB       NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_inventory_outbox_pending ON inventory.outbox (id) WHERE published_at IS NULL;

-- ---------------------------------------------------------------- Schéma realtime (écrit par Spark)
CREATE SCHEMA IF NOT EXISTS realtime;

-- Commandes par fenêtre d'une minute (fenêtre fixe). Chiffres du jour et graphique heure par heure = sommes.
CREATE TABLE IF NOT EXISTS realtime.order_metrics (
    window_start     TIMESTAMPTZ PRIMARY KEY,
    window_end       TIMESTAMPTZ NOT NULL,
    orders_created   INTEGER     NOT NULL DEFAULT 0 CHECK (orders_created >= 0),
    orders_paid      INTEGER     NOT NULL DEFAULT 0 CHECK (orders_paid >= 0),
    payment_failed   INTEGER     NOT NULL DEFAULT 0 CHECK (payment_failed >= 0),
    orders_cancelled INTEGER     NOT NULL DEFAULT 0 CHECK (orders_cancelled >= 0),
    revenue_cents    BIGINT      NOT NULL DEFAULT 0 CHECK (revenue_cents >= 0),
    last_event_time  TIMESTAMPTZ NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Vitesse de vente par produit sur une fenêtre glissante d'une minute (pas de 10 s) et stock restant connu.
CREATE TABLE IF NOT EXISTS realtime.stock_velocity (
    product_id       INTEGER     NOT NULL CHECK (product_id > 0),
    window_start     TIMESTAMPTZ NOT NULL,
    window_end       TIMESTAMPTZ NOT NULL,
    warehouse_id     INTEGER     NOT NULL,
    units_out        INTEGER     NOT NULL DEFAULT 0 CHECK (units_out >= 0),
    quantity_after   INTEGER     CHECK (quantity_after >= 0),
    last_event_time  TIMESTAMPTZ NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, window_start)
);
CREATE INDEX IF NOT EXISTS idx_stock_velocity_window ON realtime.stock_velocity (window_end);

-- Paniers : une ligne par session terminée (fenêtre de session, 30 min sans activité par défaut).
CREATE TABLE IF NOT EXISTS realtime.cart_sessions (
    session_id       TEXT        NOT NULL,
    session_start    TIMESTAMPTZ NOT NULL,
    session_end      TIMESTAMPTZ NOT NULL,
    customer_id      INTEGER,
    items_added      INTEGER     NOT NULL CHECK (items_added >= 0),
    cart_value_cents BIGINT      NOT NULL CHECK (cart_value_cents >= 0),
    checked_out      BOOLEAN     NOT NULL,
    abandoned        BOOLEAN     NOT NULL,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, session_start)
);
CREATE INDEX IF NOT EXISTS idx_cart_sessions_end ON realtime.cart_sessions (session_end);

-- Alertes. alert_id est calculé à partir du type, de l'objet et de la période : rejouer un lot réécrit la
-- même alerte au lieu d'en créer une deuxième (exactly-once côté écran).
CREATE TABLE IF NOT EXISTS realtime.alerts (
    alert_id         TEXT        PRIMARY KEY,
    alert_type       TEXT        NOT NULL CHECK (alert_type IN
                         ('STOCK_LOW', 'PAYMENT_FAILURES', 'ORDER_SPIKE', 'ABANDONED_CART')),
    severity         TEXT        NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    entity           TEXT        NOT NULL,
    message          TEXT        NOT NULL,
    value            NUMERIC,
    event_time       TIMESTAMPTZ NOT NULL,
    detected_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_alerts_detected ON realtime.alerts (detected_at DESC);

-- Messages Kafka refusés (JSON illisible, champ obligatoire absent, type inconnu) : ils ne bloquent pas le flux.
CREATE TABLE IF NOT EXISTS realtime.rejected_events (
    id               BIGSERIAL   PRIMARY KEY,
    topic            TEXT        NOT NULL,
    reason           TEXT        NOT NULL,
    raw_value        TEXT,
    kafka_partition  INTEGER,
    kafka_offset     BIGINT,
    rejected_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (topic, kafka_partition, kafka_offset)
);

-- Journal des micro-lots écrits : preuve de reprise après panne (un batch_id rejoué réécrit la même ligne).
CREATE TABLE IF NOT EXISTS realtime.batch_log (
    query_name       TEXT        NOT NULL,
    batch_id         BIGINT      NOT NULL,
    rows_written     INTEGER     NOT NULL,
    max_event_time   TIMESTAMPTZ,
    written_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    attempts         INTEGER     NOT NULL DEFAULT 1,
    PRIMARY KEY (query_name, batch_id)
);
