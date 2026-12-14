"""What the demo may spend. Every run costs real money, so each is counted first."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from shop.db import connect


@dataclass(frozen=True)
class Limits:
    """For one day, in UTC."""

    visitor_runs: int = 5
    address_runs: int = 20  # a visitor can drop their cookie, but less so this
    daily_usd: float = 0.50  # for everyone together


class LimitReached(Exception):
    pass


class Usage:
    """Kept on disk, so that restarting the server does not reset the limits."""

    def __init__(self, path: Path, limits: Limits) -> None:
        self.path = path
        self.limits = limits
        conn = connect(path)
        with conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY,"
                " day TEXT NOT NULL, visitor TEXT NOT NULL, address TEXT NOT NULL,"
                " cost_usd REAL NOT NULL) STRICT"
            )
        conn.close()

    def reserve(self, visitor: str, address: str, worst_usd: float) -> int:
        """Count a run at the most it could cost, before it starts."""
        day = datetime.now(UTC).date().isoformat()
        conn = connect(self.path)
        try:
            with conn:
                # Held while reading, so two runs cannot both take the last place.
                conn.execute("BEGIN IMMEDIATE")
                today = conn.execute(
                    "SELECT COALESCE(SUM(visitor = ?), 0) AS by_visitor,"
                    " COALESCE(SUM(address = ?), 0) AS by_address,"
                    " COALESCE(SUM(cost_usd), 0) AS spent FROM runs WHERE day = ?",
                    (visitor, address, day),
                ).fetchone()
                if today["by_visitor"] >= self.limits.visitor_runs:
                    raise LimitReached("You have used all your runs for today.")
                if today["by_address"] >= self.limits.address_runs:
                    raise LimitReached("This address has used all its runs for today.")
                if today["spent"] + worst_usd > self.limits.daily_usd:
                    raise LimitReached("The demo has reached its budget for today.")
                return conn.execute(
                    "INSERT INTO runs (day, visitor, address, cost_usd)"
                    " VALUES (?, ?, ?, ?)",
                    (day, visitor, address, worst_usd),
                ).lastrowid
        finally:
            conn.close()

    def settle(self, run: int, cost_usd: float) -> None:
        """Replace the worst case with what the run did cost."""
        conn = connect(self.path)
        with conn:
            conn.execute("UPDATE runs SET cost_usd = ? WHERE id = ?", (cost_usd, run))
        conn.close()
