-- Fragrancia — rôles et comptes de démonstration.
-- Chargement : psql -v demo_password="$DEMO_PASSWORD" -f auth_seed.sql
-- Le mot de passe est haché en bcrypt par PostgreSQL (extension pgcrypto), il n'est jamais stocké en clair.
BEGIN;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
TRUNCATE auth.user_roles, auth.users, auth.roles RESTART IDENTITY CASCADE;
INSERT INTO auth.roles (id, name, description) VALUES
(1, 'admin', 'Responsable de la plateforme : tout lire, tout écrire, gérer les utilisateurs'),
(2, 'catalog_manager', 'Équipe catalogue : créer et modifier les produits et les prix'),
(3, 'analyst', 'Équipe BI et marketing : lecture seule'),
(4, 'logistics', 'Équipe logistique : lire les commandes, mettre à jour stocks et entrepôts'),
(5, 'service_account', 'Compte technique utilisé entre services'),
(6, 'customer', 'Client du site : lire le catalogue, commander, lire ses propres commandes');
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (1, 'admin@fragrancia.test', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (1, 1);
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (2, 'catalog@fragrancia.test', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (2, 2);
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (3, 'analyst@fragrancia.test', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (3, 3);
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (4, 'logistics@fragrancia.test', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (4, 4);
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (5, 'svc-orders@fragrancia.test', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (5, 5);
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (6, 'svc-catalog@fragrancia.test', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (6, 5);
-- Comptes clients : même email que orders.customers 1 et 2 (rattachement au client par l'email).
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (7, 'lucie.marie@example.com', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (7, 6);
INSERT INTO auth.users (id, email, password_hash, is_active, created_at) VALUES (8, 'andre.traore@example.com', crypt(:'demo_password', gen_salt('bf', 10)), TRUE, now());
INSERT INTO auth.user_roles (user_id, role_id) VALUES (8, 6);
DO $$ BEGIN PERFORM setval(pg_get_serial_sequence('auth.users', 'id'), (SELECT MAX(id) FROM auth.users)); END $$;
DO $$ BEGIN PERFORM setval(pg_get_serial_sequence('auth.roles', 'id'), (SELECT MAX(id) FROM auth.roles)); END $$;
COMMIT;
