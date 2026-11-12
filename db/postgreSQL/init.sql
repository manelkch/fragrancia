CREATE SCHEMA IF NOT EXISTS orders;

CREATE TABLE IF NOT EXISTS orders.customers (
    id SERIAL PRIMARY KEY,
    name TEXT,
    email TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS orders.orders (
    id SERIAL PRIMARY KEY,
    customer_id INTEGER REFERENCES orders.customers(id),
    status TEXT,
    total_cents INTEGER,
    created_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS orders.order_items (
    id SERIAL PRIMARY KEY,
    order_id INTEGER REFERENCES orders.orders(id),
    product_id INTEGER,
    quantity INTEGER,
    unit_price_cents INTEGER
);


CREATE SCHEMA IF NOT EXISTS payments;

CREATE TABLE IF NOT EXISTS  payments.payments (
    id SERIAL PRIMARY KEY,
    order_id INTEGER,
    amount_cents INTEGER,
    status TEXT,
    created_at TIMESTAMPTZ
);


CREATE SCHEMA IF NOT EXISTS inventory;

CREATE TABLE IF NOT EXISTS inventory.warehouses ( 
    id SERIAL PRIMARY KEY, 
    name TEXT, 
    capacity_units INTEGER
);

CREATE TABLE IF NOT EXISTS  inventory.stock (  
    product_id INTEGER PRIMARY KEY, 
    warehouse_id INTEGER REFERENCES inventory.warehouses(id), 
    quantity INTEGER 
);


CREATE SCHEMA  IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.users (
    id SERIAL PRIMARY KEY,
    email TEXT UNIQUE,
    password_hash TEXT, 
    is_active BOOLEAN,
    create_at TIMESTAMPTZ
); 

CREATE TABLE IF NOT EXISTS auth.roles (
    id SERIAL PRIMARY KEY, 
    name TEXT UNIQUE, 
    description TEXT
); 

CREATE TABLE IF NOT EXISTS auth.user_roles (
    user_id INTEGER REFERENCES auth.users(id), 
    role_id INTEGER REFERENCES auth.roles(id),
    PRIMARY KEY (user_id,role_id)
);