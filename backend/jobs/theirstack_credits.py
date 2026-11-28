"""Durable reservations for TheirStack requests."""

import argparse
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import sqlite3
from time import time
from uuid import uuid4

from backend.db.database import connect_db


RESERVATION_SECONDS = 24 * 60 * 60


class PostgresCreditLedger:
    def reserve(self, credits, budget, *, kind="search"):
        with connect_db(connect_timeout=3) as connection:
            connection.execute("SET LOCAL statement_timeout = '5s'")
            return connection.execute(
                "SELECT novinity_admin.reserve_theirstack(%s, %s, %s)",
                (kind, credits, budget),
            ).fetchone()[0]


class CreditLedger:
    def __init__(self, path, *, clock=time):
        self.path = Path(path).absolute()
        self.clock = clock

    def _connect(self, mode):
        # Never silently create a new ledger when the configured file disappears.
        return sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=5)

    @staticmethod
    def _active_credits(connection, now):
        return connection.execute(
            "SELECT COALESCE(SUM(credits), 0) FROM reservations WHERE expires_at > ?", (now,),
        ).fetchone()[0]

    def active_credits(self):
        with closing(self._connect("ro")) as connection:
            return self._active_credits(connection, self.clock())

    def reserve(self, credits, budget):
        with closing(self._connect("rw")) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            now = self.clock()
            connection.execute(
                "DELETE FROM reservations WHERE expires_at <= ? AND id NOT LIKE 'migration:%'", (now,),
            )
            if self._active_credits(connection, now) + credits > budget:
                return False
            connection.execute(
                "INSERT INTO reservations (id, credits, expires_at) VALUES (?, ?, ?)",
                (uuid4().hex, credits, now + RESERVATION_SECONDS),
            )
        return True

    def initialize(self, migration_id, credits, expires_at):
        """Create a private ledger once, or verify the same import on rerun."""
        if not migration_id or credits < 1:
            raise ValueError("Specify a migration ID and a positive credit amount.")
        record = (f"migration:{migration_id}", credits, expires_at)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            with closing(self._connect("ro")) as connection:
                existing = connection.execute(
                    "SELECT credits, expires_at FROM reservations WHERE id = ?", (record[0],),
                ).fetchone()
            if existing != record[1:]:
                raise ValueError("The existing ledger does not contain this exact migration.")
            return
        os.close(fd)
        with closing(self._connect("rw")) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "CREATE TABLE reservations (id TEXT PRIMARY KEY NOT NULL, "
                "credits INTEGER NOT NULL CHECK (credits > 0), expires_at REAL NOT NULL)",
            )
            connection.execute("INSERT INTO reservations (id, credits, expires_at) VALUES (?, ?, ?)", record)


def main():
    parser = argparse.ArgumentParser(description="Initialize a TheirStack credit ledger with an existing reservation.")
    parser.add_argument("ledger")
    parser.add_argument("--migration-id", required=True)
    parser.add_argument("--credits", required=True, type=int)
    parser.add_argument("--expires-at", required=True, type=datetime.fromisoformat)
    args = parser.parse_args()
    if args.expires_at.utcoffset() is None:
        parser.error("--expires-at must include a timezone offset.")
    ledger = CreditLedger(args.ledger)
    ledger.initialize(args.migration_id, args.credits, args.expires_at.timestamp())
    print(f"Active local reservations: {ledger.active_credits()} credits")


if __name__ == "__main__":
    main()
