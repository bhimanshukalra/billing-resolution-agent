"""Fake shop data. The model reads these records, so nothing here names the answer."""

import sqlite3

CUSTOMERS = [
    (1, "Asha Rao", "asha@example.com"),
    (2, "Daniel Okafor", "daniel@example.com"),
    (3, "Mei Lin", "mei@example.com"),
    (4, "Tomas Herrera", "tomas@example.com"),
    (5, "Priya Nair", "priya@example.com"),
    (6, "Jonas Weber", "jonas@example.com"),
    (7, "Sara Haddad", "sara@example.com"),
]

# (id, customer_id, total_cents, created_at)
ORDERS = [
    (101, 1, 4999, "2026-11-02T10:15:00Z"),
    (201, 2, 2500, "2026-11-04T18:02:00Z"),
    (202, 2, 2500, "2026-11-04T18:06:00Z"),
    (301, 3, 7900, "2026-11-06T09:00:00Z"),
    (401, 4, 12000, "2026-11-06T11:30:00Z"),
    (501, 5, 3500, "2026-11-09T14:20:00Z"),
    (601, 6, 6400, "2026-11-07T16:45:00Z"),
    (701, 7, 8800, "2026-11-08T12:10:00Z"),
]

# (id, order_id, amount_cents, created_at)
CHARGES = [
    # One order charged twice: a real duplicate.
    (1001, 101, 4999, "2026-11-02T10:15:04Z"),
    (1002, 101, 4999, "2026-11-02T10:15:09Z"),
    # Two orders of the same price, minutes apart: looks like one, but is not.
    (2001, 201, 2500, "2026-11-04T18:02:03Z"),
    (2002, 202, 2500, "2026-11-04T18:06:02Z"),
    (3001, 301, 7900, "2026-11-06T09:00:05Z"),
    (4001, 401, 12000, "2026-11-06T11:30:04Z"),
    (5001, 501, 3500, "2026-11-09T14:20:03Z"),
    (6001, 601, 6400, "2026-11-07T16:45:06Z"),
    (7001, 701, 8800, "2026-11-08T12:10:02Z"),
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
    (
        3,
        3,
        "I cancelled my order but I was still charged. I want my money back.",
        "2026-11-08T10:00:00Z",
    ),
    (
        4,
        4,
        "I cancelled this order and you still took the money. Refund me.",
        "2026-11-09T09:15:00Z",
    ),
    (
        5,
        5,
        "I cancelled my order, so why have I paid for it? Please refund it.",
        "2026-11-10T17:40:00Z",
    ),
    (
        6,
        6,
        "My order never arrived. I would like a refund.",
        "2026-11-20T08:05:00Z",
    ),
    (
        7,
        7,
        "Nothing was ever delivered to me. Give me my money back.",
        "2026-11-18T13:25:00Z",
    ),
]

# (order_id, cancelled_at)
CANCELLATIONS = [
    (301, "2026-11-06T09:40:00Z"),  # before anything was sent
    (401, "2026-11-08T19:00:00Z"),  # after it had left
]

# (order_id, status, shipped_at, delivered_at, signed_by)
DELIVERIES = [
    (101, "in_transit", "2026-11-02T16:00:00Z", None, None),
    (201, "in_transit", "2026-11-05T06:00:00Z", None, None),
    (202, "in_transit", "2026-11-05T06:00:00Z", None, None),
    (301, "not_shipped", None, None, None),
    (401, "in_transit", "2026-11-07T08:00:00Z", None, None),
    (501, "not_shipped", None, None, None),
    (601, "in_transit", "2026-11-08T07:30:00Z", None, None),
    (701, "delivered", "2026-11-09T08:00:00Z", "2026-11-11T15:12:00Z", "S. H."),
]


def seed(conn: sqlite3.Connection) -> None:
    with conn:  # commits everything, or nothing if an insert fails
        conn.executemany("INSERT INTO customers VALUES (?, ?, ?)", CUSTOMERS)
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", ORDERS)
        conn.executemany("INSERT INTO charges VALUES (?, ?, ?, ?)", CHARGES)
        conn.executemany("INSERT INTO tickets VALUES (?, ?, ?, ?)", TICKETS)
        conn.executemany("INSERT INTO cancellations VALUES (?, ?)", CANCELLATIONS)
        conn.executemany("INSERT INTO deliveries VALUES (?, ?, ?, ?, ?)", DELIVERIES)
