"""SQLite storage. One small file holds every player, game, move, drill and assignment."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
  username TEXT PRIMARY KEY,
  added_ts INTEGER NOT NULL,
  last_sync_ts INTEGER NOT NULL DEFAULT 0,
  newest_game_ts INTEGER NOT NULL DEFAULT 0,
  coach_note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS games (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  url TEXT,
  end_time INTEGER NOT NULL,
  time_class TEXT,
  time_control TEXT,
  color TEXT NOT NULL,
  result TEXT NOT NULL,
  opponent TEXT,
  rating INTEGER,
  opp_rating INTEGER,
  eco TEXT,
  opening TEXT,
  pgn TEXT NOT NULL,
  analyzed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS games_user ON games(username, end_time);
CREATE TABLE IF NOT EXISTS moves (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  username TEXT NOT NULL,
  ply INTEGER NOT NULL,
  move_number INTEGER NOT NULL,
  fen TEXT NOT NULL,
  color TEXT NOT NULL,
  played_uci TEXT NOT NULL,
  played_san TEXT NOT NULL,
  best_uci TEXT NOT NULL,
  best_san TEXT NOT NULL,
  acceptable TEXT NOT NULL,
  best_line TEXT NOT NULL,
  refutation TEXT NOT NULL,
  cp_before INTEGER NOT NULL,
  cp_after INTEGER NOT NULL,
  cp_loss INTEGER NOT NULL,
  wp_before REAL NOT NULL,
  wp_after REAL NOT NULL,
  wp_loss REAL NOT NULL,
  severity TEXT NOT NULL,
  phase TEXT NOT NULL,
  themes TEXT NOT NULL,
  clock_s REAL
);
CREATE INDEX IF NOT EXISTS moves_user ON moves(username, severity);
CREATE INDEX IF NOT EXISTS moves_game ON moves(game_id);
CREATE TABLE IF NOT EXISTS drills (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL,
  move_id INTEGER NOT NULL UNIQUE REFERENCES moves(id) ON DELETE CASCADE,
  fen TEXT NOT NULL,
  themes TEXT NOT NULL,
  box INTEGER NOT NULL DEFAULT 0,
  reps INTEGER NOT NULL DEFAULT 0,
  lapses INTEGER NOT NULL DEFAULT 0,
  due_ts INTEGER NOT NULL DEFAULT 0,
  created_ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS drills_user ON drills(username, due_ts);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  drill_id INTEGER NOT NULL REFERENCES drills(id) ON DELETE CASCADE,
  username TEXT NOT NULL,
  assignment_token TEXT,
  ts INTEGER NOT NULL,
  move_uci TEXT NOT NULL,
  correct INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_drill ON attempts(drill_id);
CREATE INDEX IF NOT EXISTS attempts_assign ON attempts(assignment_token);
CREATE TABLE IF NOT EXISTS assignments (
  token TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  title TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_ts INTEGER NOT NULL,
  due_ts INTEGER
);
CREATE TABLE IF NOT EXISTS assignment_drills (
  token TEXT NOT NULL REFERENCES assignments(token) ON DELETE CASCADE,
  drill_id INTEGER NOT NULL REFERENCES drills(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  PRIMARY KEY (token, drill_id)
);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL,
  ts INTEGER NOT NULL,
  source TEXT NOT NULL,
  body TEXT NOT NULL,
  digest TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_user ON reports(username, ts);
CREATE TABLE IF NOT EXISTS explanations (
  drill_id INTEGER PRIMARY KEY REFERENCES drills(id) ON DELETE CASCADE,
  ts INTEGER NOT NULL,
  source TEXT NOT NULL,
  body TEXT NOT NULL
);
"""


class Store:
    """Thin thread-safe wrapper around one SQLite connection."""

    def __init__(self, path: str = ":memory:", schema: str = SCHEMA):
        self.path = path
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(schema)
            self._conn.commit()

    def query(self, sql: str, args: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(args)).fetchall()]

    def one(self, sql: str, args: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def execute(self, sql: str, args: Iterable[Any] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, tuple(args))
            self._conn.commit()
            return cur.lastrowid or 0

    def run(self, sql: str, args: Iterable[Any] = ()) -> int:
        """Execute and return the number of rows changed."""
        with self._lock:
            cur = self._conn.execute(sql, tuple(args))
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def now() -> int:
    return int(time.time())


def dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def loads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    return json.loads(value)
