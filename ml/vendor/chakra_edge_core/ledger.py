"""Append-only, hash-chained event ledger on SQLite.

Each row stores sha256(prev_hash || canonical_json(record)). Editing or deleting
any row breaks every hash after it, which `verify()` reports. This makes
tampering *evident*, not impossible: someone with file access can rewrite the
whole chain. Anchor the head hash somewhere else (a printed report, a git commit)
when that matters.

SQLite triggers reject UPDATE and DELETE so ordinary code paths cannot rewrite
history by accident.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional, Union

GENESIS = "0" * 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq        INTEGER PRIMARY KEY,
    ts         REAL    NOT NULL,
    type       TEXT    NOT NULL,
    subject    TEXT,
    payload    TEXT    NOT NULL,
    prev_hash  TEXT    NOT NULL,
    hash       TEXT    NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS events_type ON events(type);
CREATE INDEX IF NOT EXISTS events_subject ON events(subject);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
"""


def canonical_json(obj: Any) -> str:
    """Deterministic JSON: sorted keys, no whitespace, UTF-8 kept, no NaN."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def chain_hash(prev_hash: str, record: dict) -> str:
    return hashlib.sha256((prev_hash + canonical_json(record)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Event:
    seq: int
    ts: float
    type: str
    subject: Optional[str]
    payload: dict
    prev_hash: str
    hash: str

    def record(self) -> dict:
        return {"seq": self.seq, "ts": self.ts, "type": self.type,
                "subject": self.subject, "payload": self.payload}

    def to_dict(self) -> dict:
        return {**self.record(), "prev_hash": self.prev_hash, "hash": self.hash}


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    count: int
    head: str
    first_bad_seq: Optional[int] = None
    problem: Optional[str] = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "count": self.count, "head": self.head,
                "first_bad_seq": self.first_bad_seq, "problem": self.problem}


class Ledger:
    """Thread-safe ledger. Use ':memory:' for tests."""

    def __init__(self, path: Union[str, Path] = ":memory:", *, allowed_types: Optional[set] = None,
                 clock=time.time):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)
        self.allowed_types = frozenset(allowed_types) if allowed_types else None
        self._clock = clock

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def head(self) -> str:
        row = self._db.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        return row["hash"] if row else GENESIS

    def append(self, type: str, payload: Optional[dict] = None, subject: Optional[str] = None) -> Event:
        if not type or not isinstance(type, str):
            raise ValueError("event type is required")
        if self.allowed_types is not None and type not in self.allowed_types:
            raise ValueError(f"event type {type!r} is not allowed in this ledger")
        payload = dict(payload or {})
        canonical_json(payload)  # fail early on NaN / non-serialisable values
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                last = self._db.execute("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
                seq = (last["seq"] + 1) if last else 1
                prev = last["hash"] if last else GENESIS
                ts = round(float(self._clock()), 6)
                record = {"seq": seq, "ts": ts, "type": type, "subject": subject, "payload": payload}
                h = chain_hash(prev, record)
                self._db.execute(
                    "INSERT INTO events(seq, ts, type, subject, payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                    (seq, ts, type, subject, canonical_json(payload), prev, h))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return Event(seq, ts, type, subject, payload, prev, h)

    def _row(self, row: sqlite3.Row) -> Event:
        return Event(row["seq"], row["ts"], row["type"], row["subject"], json.loads(row["payload"]),
                     row["prev_hash"], row["hash"])

    def events(self, type: Optional[str] = None, subject: Optional[str] = None,
               since_seq: int = 0) -> Iterator[Event]:
        sql, args = "SELECT * FROM events WHERE seq > ?", [since_seq]
        if type is not None:
            sql += " AND type = ?"; args.append(type)
        if subject is not None:
            sql += " AND subject = ?"; args.append(subject)
        sql += " ORDER BY seq"
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        for row in rows:
            yield self._row(row)

    def count(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def verify(self) -> VerifyResult:
        prev, n, expected_seq = GENESIS, 0, 1
        with self._lock:
            rows = self._db.execute("SELECT * FROM events ORDER BY seq").fetchall()
        for row in rows:
            ev = self._row(row)
            if ev.seq != expected_seq:
                return VerifyResult(False, n, prev, ev.seq, "sequence gap")
            if ev.prev_hash != prev:
                return VerifyResult(False, n, prev, ev.seq, "prev_hash does not match previous row")
            if chain_hash(prev, ev.record()) != ev.hash:
                return VerifyResult(False, n, prev, ev.seq, "row content does not match its hash")
            prev, n, expected_seq = ev.hash, n + 1, expected_seq + 1
        return VerifyResult(True, n, prev)
