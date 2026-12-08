-- Fragrancia — socle transactionnel (volet 1).
-- Un schéma par service : orders (Commandes), payments (Paiement), inventory (Stock), auth (Authentification).
-- Aucune clé étrangère entre schémas : product_id et order_id entre services sont vérifiés par le code (ADR-002).
-- Contraintes : NOT NULL et CHECK sur les quantités, montants et statuts (montants en centimes).
-- Partitionnement : orders.orders par mois sur created_at (ADR-007).
-- Exécuté en premier (01-init.sql), puis volet3.sql, puis les scripts de rôles.

SET client_min_messages = warning;   -- masque les NOTICE inoffensifs (DROP ... IF EXISTS)

-- =================================================================================================
-- Schéma orders (service Commandes)
-- =================================================================================================
CREATE SCHEMA IF NOT EXISTS orders;

CREATE TABLE IF NOT EXISTS orders.customers (
    id     SERIAL PRIMARY KEY,
    name   TEXT NOT NULL CHECK (length(trim(name)) > 0),
    email  TEXT NOT NULL UNIQUE CHECK (email LIKE '_%@_%')
);

-- Commandes : partitionnées par mois de création (élagage des partitions sur les requêtes par période,
-- archivage d'un mois entier en détachant sa partition). La clé primaire doit contenir la clé de
-- partitionnement : (id, created_at). id reste unique en pratique (séquence).
CREATE TABLE IF NOT EXISTS orders.orders (
    id           SERIAL,
    customer_id  INTEGER NOT NULL REFERENCES orders.customers(id),
    status       TEXT NOT NULL CHECK (status IN ('PENDING', 'PAID', 'PREPARING', 'SHIPPED', 'DELIVERED',
                                                 'PAYMENT_FAILED', 'CANCELLED')),
    total_cents  INTEGER NOT NULL CHECK (total_cents >= 0),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);

-- Crée la partition mensuelle qui contient la date donnée (sans erreur si elle existe déjà).
-- Les mois sont découpés en UTC, quel que soit le fuseau du serveur : sans cela, les limites suivraient
-- le fuseau du serveur au moment de la création, et une requête « octobre (UTC) » lirait deux partitions.
-- À appeler chaque mois pour le mois suivant (tâche planifiée) ; la partition par défaut évite toute
-- perte en attendant.
CREATE OR REPLACE FUNCTION orders.create_month_partition(month_start DATE) RETURNS TEXT
LANGUAGE plpgsql AS $$
DECLARE
    first_day DATE := date_trunc('month', month_start)::date;
    part_name TEXT := format('orders_%s', to_char(first_day, 'YYYY_MM'));
    lower_utc TIMESTAMPTZ := first_day::timestamp AT TIME ZONE 'UTC';
    upper_utc TIMESTAMPTZ := (first_day + INTERVAL '1 month')::timestamp AT TIME ZONE 'UTC';
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS orders.%I PARTITION OF orders.orders FOR VALUES FROM (%L) TO (%L)',
        part_name, lower_utc, upper_utc);
    RETURN part_name;
END $$;

-- Partitions de décembre 2024 (début des données) à décembre 2027.
DO $$
DECLARE m DATE;
BEGIN
    FOR m IN SELECT generate_series(DATE '2024-12-01', DATE '2027-12-01', INTERVAL '1 month')::date LOOP
        PERFORM orders.create_month_partition(m);
    END LOOP;
END $$;

-- Filet de sécurité : une commande hors des mois prévus n'est jamais refusée.
CREATE TABLE IF NOT EXISTS orders.orders_default PARTITION OF orders.orders DEFAULT;

-- Lignes de commande. order_created_at recopie la date de la commande (rempli par le trigger ci-dessous) :
-- il permet une vraie clé étrangère vers la table partitionnée, sans changer le code du service.
CREATE TABLE IF NOT EXISTS orders.order_items (
    id                SERIAL PRIMARY KEY,
    order_id          INTEGER NOT NULL,
    order_created_at  TIMESTAMPTZ NOT NULL,
    product_id        INTEGER NOT NULL CHECK (product_id > 0),
    quantity          INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents  INTEGER NOT NULL CHECK (unit_price_cents > 0),
    UNIQUE (order_id, product_id),
    FOREIGN KEY (order_id, order_created_at) REFERENCES orders.orders(id, created_at)
);

-- Remplit order_created_at à partir de order_id. Si la commande n'existe pas, la valeur reste vide et
-- l'insertion est refusée (NOT NULL) : l'intégrité est garantie comme avec une clé étrangère simple.
CREATE OR REPLACE FUNCTION orders.set_order_created_at() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.order_created_at IS NULL THEN
        SELECT o.created_at INTO NEW.order_created_at FROM orders.orders o WHERE o.id = NEW.order_id;
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_order_items_order_created_at ON orders.order_items;
CREATE TRIGGER trg_order_items_order_created_at
    BEFORE INSERT OR UPDATE OF order_id ON orders.order_items
    FOR EACH ROW EXECUTE FUNCTION orders.set_order_created_at();

-- =================================================================================================
-- Schéma payments (service Paiement)
-- =================================================================================================
CREATE SCHEMA IF NOT EXISTS payments;

CREATE TABLE IF NOT EXISTS payments.payments (
    id            SERIAL PRIMARY KEY,
    order_id      INTEGER NOT NULL,          -- lien vers le service Commandes, vérifié par le code
    amount_cents  INTEGER NOT NULL CHECK (amount_cents >= 0),
    status        TEXT NOT NULL CHECK (status IN ('AUTHORIZED', 'REFUSED', 'REFUNDED')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =================================================================================================
-- Schéma inventory (service Stock)
-- =================================================================================================
CREATE SCHEMA IF NOT EXISTS inventory;

CREATE TABLE IF NOT EXISTS inventory.warehouses (
    id              SERIAL PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    capacity_units  INTEGER NOT NULL CHECK (capacity_units > 0)
);

-- quantity >= 0 : la base elle-même refuse de vendre un parfum qui n'est plus en stock.
CREATE TABLE IF NOT EXISTS inventory.stock (
    product_id    INTEGER PRIMARY KEY CHECK (product_id > 0),
    warehouse_id  INTEGER NOT NULL REFERENCES inventory.warehouses(id),
    quantity      INTEGER NOT NULL CHECK (quantity >= 0)
);

-- =================================================================================================
-- Schéma auth (service Authentification)
-- =================================================================================================
CREATE SCHEMA IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.users (
    id             SERIAL PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE CHECK (email LIKE '_%@_%'),
    password_hash  TEXT NOT NULL,
    is_active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS auth.roles (
    id           SERIAL PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    description  TEXT
);

CREATE TABLE IF NOT EXISTS auth.user_roles (
    user_id  INTEGER NOT NULL REFERENCES auth.users(id),
    role_id  INTEGER NOT NULL REFERENCES auth.roles(id),
    PRIMARY KEY (user_id, role_id)
);

-- =================================================================================================
-- Index (en plus des clés primaires et contraintes UNIQUE, qui sont déjà indexées).
-- Chacun répond à une requête réelle d'un service ou du lake. Démonstration EXPLAIN : docs/volet1/explain.md
-- =================================================================================================
-- « Commandes d'un client », et contrôle de la clé étrangère lors d'une suppression de client.
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders.orders (customer_id, created_at DESC);
-- « Commandes récentes » (GET /v1/orders) : tri par date décroissante.
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders.orders (created_at DESC, id DESC);
-- « Commandes récentes d'un statut » (GET /v1/orders?status=…).
CREATE INDEX IF NOT EXISTS idx_orders_status_created ON orders.orders (status, created_at DESC);
-- Retrouver une commande par son id seul (find_by_id) : la clé primaire (id, created_at) commence par id,
-- son index sert directement dans chaque partition. Pas d'index supplémentaire.
-- Ventes par produit (analyse, lake).
CREATE INDEX IF NOT EXISTS idx_order_items_product ON orders.order_items (product_id);
-- Clé étrangère composite vers les commandes.
CREATE INDEX IF NOT EXISTS idx_order_items_order_fk ON orders.order_items (order_id, order_created_at);
-- Paiement(s) d'une commande (Saga, remboursement).
CREATE INDEX IF NOT EXISTS idx_payments_order ON payments.payments (order_id);
CREATE INDEX IF NOT EXISTS idx_payments_created ON payments.payments (created_at);
-- Stock d'un entrepôt (taux de remplissage).
CREATE INDEX IF NOT EXISTS idx_stock_warehouse ON inventory.stock (warehouse_id);
-- Utilisateurs ayant un rôle donné.
CREATE INDEX IF NOT EXISTS idx_user_roles_role ON auth.user_roles (role_id);
