-- Tables ajoutées pour le volet 3 (microservices et API).
-- Justifications : ADR-003 et ADR-004.
-- Exécuté après 01-init.sql : les tables référencées doivent déjà exister.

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
CREATE TABLE IF NOT EXISTS orders.idempotency_keys (
    key         TEXT PRIMARY KEY,
    order_id    INTEGER NOT NULL REFERENCES orders.orders(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);