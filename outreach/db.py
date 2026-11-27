"""Local SQLite database. The schema mirrors schema/supabase.sql so a Postgres adapter can replace this file."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .config import DEFAULT_RULES, DEFAULT_SERVICE_CATALOG

SCHEMA_PATH = Path(__file__).parent / "schema" / "sqlite.sql"


def now() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def days_ago(days: float) -> str:
    return iso(now() - timedelta(days=days))  # type: ignore[return-value]


class Database:
    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self._depth = 0

    # -- schema ----------------------------------------------------------
    def init_schema(self) -> None:
        self.conn.executescript(SCHEMA_PATH.read_text())
        for key, value in {**DEFAULT_RULES}.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (f"rule.{key}", json.dumps(value))
            )
        self.conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('service_catalog', ?)",
            (json.dumps(DEFAULT_SERVICE_CATALOG),),
        )

    # -- transactions ----------------------------------------------------
    @contextmanager
    def tx(self) -> Iterator[None]:
        """Nested-safe transaction. Every backend action runs inside one."""
        if self._depth == 0:
            self.conn.execute("BEGIN IMMEDIATE")
        self._depth += 1
        try:
            yield
        except BaseException:
            self._depth -= 1
            if self._depth == 0:
                self.conn.execute("ROLLBACK")
            raise
        else:
            self._depth -= 1
            if self._depth == 0:
                self.conn.execute("COMMIT")

    # -- queries ---------------------------------------------------------
    def execute(self, sql: str, params: tuple | dict = ()) -> int:
        cur = self.conn.execute(sql, params)
        return cur.lastrowid if cur.lastrowid else cur.rowcount

    def all(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: tuple | dict = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    # -- settings --------------------------------------------------------
    def rule(self, key: str) -> int:
        value = self.scalar("SELECT value FROM settings WHERE key = ?", (f"rule.{key}",))
        return int(json.loads(value)) if value is not None else DEFAULT_RULES[key]

    def set_rule(self, key: str, value: int) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (f"rule.{key}", json.dumps(int(value))),
        )

    def catalog(self) -> list[dict[str, Any]]:
        value = self.scalar("SELECT value FROM settings WHERE key = 'service_catalog'")
        return json.loads(value) if value else list(DEFAULT_SERVICE_CATALOG)

    def set_catalog(self, catalog: list[dict[str, Any]]) -> None:
        self.execute(
            "INSERT INTO settings (key, value) VALUES ('service_catalog', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(catalog),),
        )


def open_db(path: str) -> Database:
    db = Database(path)
    db.init_schema()
    return db
