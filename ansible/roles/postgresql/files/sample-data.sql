BEGIN;

CREATE TABLE customers (
    id         integer PRIMARY KEY,
    name       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE orders (
    id          integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers (id),
    amount      numeric(10, 2) NOT NULL CHECK (amount > 0),
    created_at  timestamptz NOT NULL DEFAULT now()
);

INSERT INTO customers (id, name)
SELECT n, 'Müşteri ' || n FROM generate_series(1, 1000) AS n;

INSERT INTO orders (id, customer_id, amount)
SELECT n, 1 + n % 1000, 10 + n % 500 FROM generate_series(1, 50000) AS n;

CREATE INDEX orders_customer_id_idx ON orders (customer_id);

COMMIT;
