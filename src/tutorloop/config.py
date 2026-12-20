"""Runtime settings, read from environment variables."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field


def find_stockfish() -> str | None:
    explicit = os.environ.get("STOCKFISH_PATH")
    if explicit:
        return explicit
    found = shutil.which("stockfish")
    if found:
        return found
    for guess in ("/usr/games/stockfish", "/usr/local/bin/stockfish", "/opt/homebrew/bin/stockfish"):
        if os.path.exists(guess):
            return guess
    return None


@dataclass
class Settings:
    db_path: str = field(default_factory=lambda: os.environ.get("TUTORLOOP_DB", "tutorloop.db"))
    stockfish_path: str | None = field(default_factory=find_stockfish)
    depth: int = field(default_factory=lambda: int(os.environ.get("TUTORLOOP_DEPTH", "14")))
    workers: int = field(default_factory=lambda: int(os.environ.get("TUTORLOOP_WORKERS", str(min(4, os.cpu_count() or 1)))))
    # chess.com asks API clients to identify themselves with contact details.
    contact: str | None = field(default_factory=lambda: os.environ.get("TUTORLOOP_CONTACT"))
    # If set, coach and owner endpoints require this token. Student assignment links never do.
    coach_token: str | None = field(default_factory=lambda: os.environ.get("TUTORLOOP_COACH_TOKEN"))
    model: str = field(default_factory=lambda: os.environ.get("TUTORLOOP_MODEL", "claude-sonnet-5-5"))
    anthropic_key: str | None = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY"))
