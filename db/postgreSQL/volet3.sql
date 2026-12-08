-- Tables ajoutées pour le volet 3 (microservices et API).
-- Justifications : ADR-003 et ADR-004.
-- Exécuté après 01-init.sql : les tables référencées doivent déjà exister.

SET client_min_messages = warning;   -- masque les NOTICE inoffensifs (DROP ... IF EXISTS)

-- Service Stock : mémorise ce qui a été réservé pour chaque commande.
-- Sert à l'idempotence (une réservation renvoyée deux fois n'est faite qu'une fois)
-- et à la Saga (on sait exactement quelles quantités rendre si le paiement échoue).
CREATE TABLE IF NOT EXISTS inventory.reservations (
    id          SERIAL PRIMARY KEY,
    order_id    INTEGER NOT NULL,
    product_id  INTEGER NOT NULL REFERENCES inventory.stock(product_id),
    quantity    INTEGER NOT NULL CHECK (quantity > 0),
    status      TEXT NOT NULL CHECK (status IN ('RESERVED', 'RELEASED')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (order_id, product_id)
);

-- Service Commandes : mémorise la clé envoyée par le client avec chaque commande.
-- Si la même clé revient (double-clic, coupure réseau), on renvoie la commande déjà créée.
-- orders.orders est partitionnée (ADR-007) : la clé étrangère porte sur (id, created_at) ;
-- order_created_at est rempli par le même trigger que pour orders.order_items (défini dans init.sql).
CREATE TABLE IF NOT EXISTS orders.idempotency_keys (
    key               TEXT PRIMARY KEY,
    order_id          INTEGER NOT NULL,
    order_created_at  TIMESTAMPTZ NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (order_id, order_created_at) REFERENCES orders.orders(id, created_at)
);

DROP TRIGGER IF EXISTS trg_idempotency_keys_order_created_at ON orders.idempotency_keys;
CREATE TRIGGER trg_idempotency_keys_order_created_at
    BEFORE INSERT OR UPDATE OF order_id ON orders.idempotency_keys
    FOR EACH ROW EXECUTE FUNCTION orders.set_order_created_at();

CREATE INDEX IF NOT EXISTS idx_idempotency_keys_order_fk ON orders.idempotency_keys (order_id, order_created_at);
