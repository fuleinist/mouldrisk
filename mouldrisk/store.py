"""SQLite persistence for profile, forecast cache, geocode cache, and evidence."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    data_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forecast_cache (
    cache_key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    fetched_iso TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS geocode_cache (
    query_key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    fetched_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    room_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    note TEXT NOT NULL,
    value REAL NOT NULL DEFAULT 1
);
"""


class Store:
    """Thread-safe SQLite store for mouldrisk state and caches."""

    def __init__(self, db_path: str | Path = ".var/mouldrisk.db") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            timeout=10.0,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def get_profile(self) -> dict[str, Any] | None:
        """Return the saved household profile, or None if not yet stored."""
        with self._lock:
            row = self._conn.execute(
                "SELECT data_json FROM profile WHERE id = 1"
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["data_json"])

    def save_profile(self, profile: dict[str, Any], updated_at: str) -> None:
        """Insert or replace the single household profile."""
        payload = json.dumps(profile, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO profile (id, data_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                (payload, updated_at),
            )
            self._conn.commit()

    def get_forecast_cache(
        self, cache_key: str
    ) -> tuple[dict[str, Any], float, str] | None:
        """Fetch cached forecast (payload, fetched_epoch, fetched_iso)."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT payload_json, fetched_at, fetched_iso
                FROM forecast_cache
                WHERE cache_key = ?
                """,
                (cache_key,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload_json"]), float(row["fetched_at"]), str(
            row["fetched_iso"]
        )

    def save_forecast_cache(
        self,
        cache_key: str,
        payload: dict[str, Any],
        fetched_iso: str,
        fetched_at: float | None = None,
    ) -> None:
        """Store a forecast response in the cache."""
        ts = time.time() if fetched_at is None else fetched_at
        raw = json.dumps(payload, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO forecast_cache (cache_key, payload_json, fetched_at, fetched_iso)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at,
                    fetched_iso = excluded.fetched_iso
                """,
                (cache_key, raw, ts, fetched_iso),
            )
            self._conn.commit()

    def get_geocode_cache(self, query_key: str) -> tuple[list[dict[str, Any]], float] | None:
        """Fetch cached geocode results and timestamp."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT payload_json, fetched_at
                FROM geocode_cache
                WHERE query_key = ?
                """,
                (query_key,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload_json"]), float(row["fetched_at"])

    def save_geocode_cache(
        self,
        query_key: str,
        results: list[dict[str, Any]],
        fetched_at: float | None = None,
    ) -> None:
        """Store geocode results in the cache."""
        ts = time.time() if fetched_at is None else fetched_at
        raw = json.dumps(results, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO geocode_cache (query_key, payload_json, fetched_at)
                VALUES (?, ?, ?)
                ON CONFLICT(query_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at
                """,
                (query_key, raw, ts),
            )
            self._conn.commit()

    def add_evidence(
        self,
        at: str,
        room_id: str,
        kind: str,
        note: str,
        value: float = 1,
    ) -> dict[str, Any]:
        """Insert an evidence log entry and return the created record."""
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO evidence (at, room_id, kind, note, value)
                VALUES (?, ?, ?, ?, ?)
                """,
                (at, room_id, kind, note, value),
            )
            self._conn.commit()
            row_id = int(cur.lastrowid)
        return {
            "id": row_id,
            "at": at,
            "roomId": room_id,
            "kind": kind,
            "note": note,
            "value": value,
        }

    def list_evidence(self, limit: int | None = None) -> list[dict[str, Any]]:
        """List evidence log entries, newest first."""
        sql = "SELECT id, at, room_id, kind, note, value FROM evidence ORDER BY id DESC"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            {
                "id": int(r["id"]),
                "at": str(r["at"]),
                "roomId": str(r["room_id"]),
                "kind": str(r["kind"]),
                "note": str(r["note"]),
                "value": _clean_number(r["value"]),
            }
            for r in rows
        ]


def _clean_number(val: Any) -> int | float:
    num = float(val)
    return int(num) if num.is_integer() else num
