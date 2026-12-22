"""Coach accounts, sessions and sign-in tokens, plus one private database per coach.

Isolation is structural: each coach's students, games and drills live in their own SQLite file,
so no query can reach another coach's data. Deleting a coach means deleting that file.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from pathlib import Path

from .db import Store, now

ACCOUNT_SCHEMA = """
CREATE TABLE IF NOT EXISTS coaches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  created_ts INTEGER NOT NULL,
  last_login_ts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS llm_usage (
  coach_id INTEGER NOT NULL REFERENCES coaches(id) ON DELETE CASCADE,
  month TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (coach_id, month)
);
CREATE TABLE IF NOT EXISTS coach_keys (
  coach_id INTEGER PRIMARY KEY REFERENCES coaches(id) ON DELETE CASCADE,
  provider TEXT NOT NULL,
  key_enc TEXT NOT NULL,
  last4 TEXT NOT NULL,
  created_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  coach_id INTEGER NOT NULL REFERENCES coaches(id) ON DELETE CASCADE,
  created_ts INTEGER NOT NULL,
  expires_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_tokens (
  token_hash TEXT PRIMARY KEY,
  email TEXT NOT NULL,
  expires_ts INTEGER NOT NULL,
  used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS login_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL,
  ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS login_requests_email ON login_requests(email, ts);
"""

LOCAL_EMAIL = "local@chess-tutor.local"  # the implicit account for local, no-login use
MAGIC_LINK_MINUTES = 15
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str | None:
    e = (email or "").strip().lower()
    return e if len(e) <= 254 and _EMAIL.match(e) else None


def _hash(raw: str) -> str:
    # Tokens are 256-bit random values, so a fast hash is enough; the database never holds the raw token.
    return hashlib.sha256(raw.encode()).hexdigest()


class AccountStore:
    def __init__(self, path: str = ":memory:"):
        self.db = Store(path, schema=ACCOUNT_SCHEMA)
        cols = {r["name"] for r in self.db.query("PRAGMA table_info(coaches)")}
        for col, ddl in (("terms_version", "TEXT NOT NULL DEFAULT ''"), ("terms_ts", "INTEGER NOT NULL DEFAULT 0")):
            if col not in cols:  # upgrade databases created before terms existed
                self.db.execute(f"ALTER TABLE coaches ADD COLUMN {col} {ddl}")

    # ---- coaches ----
    def get_coach(self, coach_id: int) -> dict | None:
        return self.db.one("SELECT * FROM coaches WHERE id=?", (coach_id,))

    def find_or_create_coach(self, email: str, name: str = "", allowed: set | None = None) -> dict | None:
        """Return the coach for a verified email, creating the account if the email is allowed to sign up."""
        email = normalize_email(email)
        if not email:
            return None
        coach = self.db.one("SELECT * FROM coaches WHERE email=?", (email,))
        if coach:
            self.db.execute("UPDATE coaches SET last_login_ts=?, name=CASE WHEN name='' THEN ? ELSE name END WHERE id=?",
                            (now(), name[:100], coach["id"]))
            return self.get_coach(coach["id"])
        if allowed and email not in allowed:
            return None
        cid = self.db.execute("INSERT INTO coaches (email, name, created_ts, last_login_ts) VALUES (?,?,?,?)",
                              (email, name[:100], now(), now()))
        return self.get_coach(cid)

    def local_coach(self) -> dict:
        return self.find_or_create_coach(LOCAL_EMAIL, "Local user")

    def accept_terms(self, coach_id: int, version: str) -> None:
        self.db.execute("UPDATE coaches SET terms_version=?, terms_ts=? WHERE id=?", (version, now(), coach_id))

    # ---- AI usage and keys ----
    @staticmethod
    def _month() -> str:
        return time.strftime("%Y-%m", time.gmtime())

    def llm_calls(self, coach_id: int) -> int:
        row = self.db.one("SELECT calls FROM llm_usage WHERE coach_id=? AND month=?", (coach_id, self._month()))
        return row["calls"] if row else 0

    def add_llm_call(self, coach_id: int) -> None:
        self.db.execute("INSERT INTO llm_usage (coach_id, month, calls) VALUES (?,?,1) "
                        "ON CONFLICT(coach_id, month) DO UPDATE SET calls=calls+1", (coach_id, self._month()))

    def get_key(self, coach_id: int) -> dict | None:
        return self.db.one("SELECT * FROM coach_keys WHERE coach_id=?", (coach_id,))

    def set_key(self, coach_id: int, provider: str, key_enc: str, last4: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO coach_keys (coach_id, provider, key_enc, last4, created_ts) "
                        "VALUES (?,?,?,?,?)", (coach_id, provider, key_enc, last4, now()))

    def delete_key(self, coach_id: int) -> None:
        self.db.execute("DELETE FROM coach_keys WHERE coach_id=?", (coach_id,))

    def delete_coach(self, coach_id: int) -> None:
        self.db.execute("DELETE FROM coaches WHERE id=?", (coach_id,))

    # ---- sessions ----
    def create_session(self, coach_id: int, days: int = 30) -> str:
        raw = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions (token_hash, coach_id, created_ts, expires_ts) VALUES (?,?,?,?)",
                        (_hash(raw), coach_id, now(), now() + days * 86400))
        return raw

    def coach_for_session(self, raw: str | None) -> dict | None:
        if not raw:
            return None
        return self.db.one(
            "SELECT c.* FROM sessions s JOIN coaches c ON c.id=s.coach_id WHERE s.token_hash=? AND s.expires_ts>?",
            (_hash(raw), now()))

    def end_session(self, raw: str | None) -> None:
        if raw:
            self.db.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(raw),))

    # ---- magic links ----
    def recent_requests(self, email: str, window_s: int = 3600) -> int:
        return self.db.one("SELECT COUNT(*) c FROM login_requests WHERE email=? AND ts>?", (email, now() - window_s))["c"]

    def create_login_token(self, email: str) -> str:
        raw = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO login_requests (email, ts) VALUES (?,?)", (email, now()))
        self.db.execute("INSERT INTO login_tokens (token_hash, email, expires_ts) VALUES (?,?,?)",
                        (_hash(raw), email, now() + MAGIC_LINK_MINUTES * 60))
        self.db.execute("DELETE FROM login_tokens WHERE expires_ts<?", (now() - 86400,))
        self.db.execute("DELETE FROM login_requests WHERE ts<?", (now() - 86400,))
        return raw

    def consume_login_token(self, raw: str) -> str | None:
        """Single use: the UPDATE only succeeds for an unused, unexpired token."""
        h = _hash(raw)
        if not self.db.run("UPDATE login_tokens SET used=1 WHERE token_hash=? AND used=0 AND expires_ts>?", (h, now())):
            return None
        row = self.db.one("SELECT email FROM login_tokens WHERE token_hash=?", (h,))
        return row["email"] if row else None


class StoreRegistry:
    """Hands out each coach's private Store. With no data_dir everything stays in memory (tests)."""

    def __init__(self, data_dir: str | None = None):
        self.dir = Path(data_dir) / "coaches" if data_dir else None
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)
        self._stores: dict[int, Store] = {}
        self._lock = threading.Lock()

    def path(self, coach_id: int) -> str:
        return str(self.dir / f"{int(coach_id)}.db") if self.dir else ":memory:"

    def get(self, coach_id: int) -> Store:
        with self._lock:
            if coach_id not in self._stores:
                self._stores[coach_id] = Store(self.path(coach_id))
            return self._stores[coach_id]

    def set(self, coach_id: int, store: Store) -> None:
        with self._lock:
            self._stores[coach_id] = store

    def delete(self, coach_id: int) -> None:
        """Erase everything a coach has stored: close the database and remove its files."""
        with self._lock:
            store = self._stores.pop(coach_id, None)
            if store:
                store.close()
            if self.dir:
                for suffix in ("", "-wal", "-shm", "-journal"):
                    Path(self.path(coach_id) + suffix).unlink(missing_ok=True)
