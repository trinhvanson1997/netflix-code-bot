"""SQLite cache of codes already retrieved, keyed by Netflix's messageGuid.

The token inside a verification link may be single-use. If two people send /code
for the same email, the link is opened once and the second reply uses the cache.
"""
import sqlite3
import time
from contextlib import closing

_SCHEMA = """
CREATE TABLE IF NOT EXISTS fetched_code (
    guid       TEXT PRIMARY KEY,
    code       TEXT NOT NULL,
    device     TEXT,
    created_at INTEGER NOT NULL
);
"""


class Store:
    """Small key-value store; opens a short-lived connection per operation."""

    def __init__(self, path: str):
        self.path = path
        with closing(self._conn()) as conn:
            conn.executescript(_SCHEMA)
            conn.commit()

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def get(self, guid: str) -> str | None:
        """Return the cached code for an email, or None if not cached."""
        with closing(self._conn()) as conn:
            row = conn.execute(
                "SELECT code FROM fetched_code WHERE guid = ?", (guid,)
            ).fetchone()
        return row[0] if row else None

    def put(self, guid: str, code: str, device: str | None = None) -> None:
        """Cache a code, replacing any previous value for the same email."""
        with closing(self._conn()) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO fetched_code (guid, code, device, created_at) "
                "VALUES (?, ?, ?, ?)",
                (guid, code, device, int(time.time())),
            )
            conn.commit()

    def purge_older_than(self, seconds: int = 7 * 24 * 3600) -> None:
        """Delete entries older than `seconds` (default: 7 days)."""
        cutoff = int(time.time()) - seconds
        with closing(self._conn()) as conn:
            conn.execute("DELETE FROM fetched_code WHERE created_at < ?", (cutoff,))
            conn.commit()
