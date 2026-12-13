"""Fake shop data. The model reads these records, so nothing here names the answer."""

import sqlite3

CUSTOMERS = [
    (1, "Asha Rao", "asha@example.com"),
    (2, "Daniel Okafor", "daniel@example.com"),
]

# (id, customer_id, total_cents, created_at)
ORDERS = [
    (101, 1, 4999, "2026-11-02T10:15:00Z"),
    (201, 2, 2500, "2026-11-04T18:02:00Z"),
    (202, 2, 2500, "2026-11-04T18:06:00Z"),
]

# (id, order_id, amount_cents, created_at)
CHARGES = [
    # One order charged twice: a real duplicate.
    (1001, 101, 4999, "2026-11-02T10:15:04Z"),
    (1002, 101, 4999, "2026-11-02T10:15:09Z"),
    # Two orders of the same price, minutes apart: looks like one, but is not.
    (2001, 201, 2500, "2026-11-04T18:02:03Z"),
    (2002, 202, 2500, "2026-11-04T18:06:02Z"),
]

# (id, customer_id, body, created_at)
TICKETS = [
    (
        1,
        1,
        "I've been charged twice for my order. Please refund one.",
        "2026-11-03T08:30:00Z",
    ),
    (
        2,
        2,
        "You took 25.00 from my card twice on the same evening. Refund one.",
        "2026-11-05T07:45:00Z",
    ),
]


def seed(conn: sqlite3.Connection) -> None:
    with conn:  # commits everything, or nothing if an insert fails
        conn.executemany("INSERT INTO customers VALUES (?, ?, ?)", CUSTOMERS)
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", ORDERS)
        conn.executemany("INSERT INTO charges VALUES (?, ?, ?, ?)", CHARGES)
        conn.executemany("INSERT INTO tickets VALUES (?, ?, ?, ?)", TICKETS)
