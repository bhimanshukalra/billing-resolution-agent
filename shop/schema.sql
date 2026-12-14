-- Money is stored as whole cents. Times are ISO 8601 text in UTC.

CREATE TABLE customers (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    total_cents INTEGER NOT NULL CHECK (total_cents > 0),
    created_at  TEXT NOT NULL
) STRICT;

-- An order may have more than one charge: that is what a duplicate looks like.
CREATE TABLE charges (
    id           INTEGER PRIMARY KEY,
    order_id     INTEGER NOT NULL REFERENCES orders (id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at   TEXT NOT NULL
) STRICT;

-- No order_id: the agent has to work out which order the complaint is about.
CREATE TABLE tickets (
    id          INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL
) STRICT;

-- The unique key stops a retry refunding twice, and each approval pays once.
-- Nothing here stops refunds exceeding the charge, or checks that the approval
-- matches; refund_charge must do both.
CREATE TABLE refunds (
    id              INTEGER PRIMARY KEY,
    approval_id     INTEGER NOT NULL UNIQUE REFERENCES approvals (id),
    charge_id       INTEGER NOT NULL REFERENCES charges (id),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0),
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at      TEXT NOT NULL
) STRICT;

-- One request for a person's yes or no, for one refund. A run can ask once.
CREATE TABLE approvals (
    id           INTEGER PRIMARY KEY,
    run_id       TEXT NOT NULL UNIQUE,
    ticket_id    INTEGER NOT NULL REFERENCES tickets (id),
    customer_id  INTEGER NOT NULL REFERENCES customers (id),
    charge_id    INTEGER NOT NULL REFERENCES charges (id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    order_state  TEXT NOT NULL,  -- the order and its charges when this was asked
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL CHECK (expires_at > created_at),
    decided_at   TEXT  -- when a person approved or rejected it
) STRICT;
