"""Accounts, reports, decisions, costs and the audit log, in SQLite."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY, customer_id TEXT NOT NULL, prepared_by TEXT NOT NULL, created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting', report TEXT NOT NULL, evidence TEXT NOT NULL, letter TEXT,
    model TEXT NOT NULL, fallback INTEGER NOT NULL, first_problems TEXT NOT NULL,
    reviewed_by TEXT, reviewed_at TEXT, final_action TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS usage (at TEXT NOT NULL, model TEXT NOT NULL, purpose TEXT NOT NULL,
    input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL, cost_usd REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, person TEXT NOT NULL, event TEXT NOT NULL, customer_id TEXT NOT NULL,
    detail TEXT NOT NULL, previous_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, key TEXT NOT NULL UNIQUE, role TEXT NOT NULL, password TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1, must_change INTEGER NOT NULL DEFAULT 0, session INTEGER NOT NULL DEFAULT 1,
    failures INTEGER NOT NULL DEFAULT 0, locked_until TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END;
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def rows(self, sql: str, *values) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, values).fetchall()]

    def transaction(self):
        return _Transaction(self.db)

    def audit(self, person: str, event: str, customer_id: str, **detail) -> None:
        """Add a line. Call it inside a transaction, so two writers cannot use the same previous hash."""
        last = self.rows("SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
        line = [now(), person, event, customer_id, json.dumps(detail, ensure_ascii=False, sort_keys=True),
                last[0]["hash"] if last else ""]
        self.db.execute("INSERT INTO audit (at, person, event, customer_id, detail, previous_hash, hash) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)", [*line, _hash(line)])

    def audit_is_intact(self) -> bool:
        previous = ""
        for r in self.rows("SELECT * FROM audit ORDER BY id"):
            line = [r["at"], r["person"], r["event"], r["customer_id"], r["detail"], r["previous_hash"]]
            if r["previous_hash"] != previous or r["hash"] != _hash(line):
                return False
            previous = r["hash"]
        return True

    def spent_today(self) -> float:
        found = self.rows("SELECT COALESCE(SUM(cost_usd), 0) AS total FROM usage WHERE substr(at, 1, 10) = ?", now()[:10])
        return found[0]["total"]


class _Transaction:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def __enter__(self) -> None:
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_) -> None:
        self.db.execute("ROLLBACK" if kind else "COMMIT")


def _hash(line: list[str]) -> str:
    return hashlib.sha256(json.dumps(line, ensure_ascii=False).encode()).hexdigest()
