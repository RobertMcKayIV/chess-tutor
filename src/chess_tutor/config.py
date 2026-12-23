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


def _csv_set(name: str) -> set[str]:
    return {e.strip().lower() for e in os.environ.get(name, "").split(",") if e.strip()}


def _opt_bool(name: str) -> bool | None:
    v = os.environ.get(name)
    return None if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # Everything lives under one folder: accounts.db plus one database file per coach.
    data_dir: str = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_DATA", "chess-tutor-data"))
    stockfish_path: str | None = field(default_factory=find_stockfish)
    depth: int = field(default_factory=lambda: int(os.environ.get("CHESS_TUTOR_DEPTH", "14")))
    workers: int = field(default_factory=lambda: int(os.environ.get("CHESS_TUTOR_WORKERS", str(min(4, os.cpu_count() or 1)))))
    # chess.com asks API clients to identify themselves with contact details.
    contact: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_CONTACT"))
    model: str = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_MODEL", "claude-sonnet-5-5"))
    anthropic_key: str | None = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY"))

    # --- accounts ---
    # None means "decide from the listen address": local use needs no login, any public address does.
    require_login: bool | None = field(default_factory=lambda: _opt_bool("CHESS_TUTOR_REQUIRE_LOGIN"))
    # Public address of this site, used in sign-in links and OAuth redirects, e.g. https://chess-tutor.fly.dev
    base_url: str = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_BASE_URL", "http://127.0.0.1:8000").rstrip("/"))
    # Comma-separated emails allowed to create accounts. Empty means anyone may sign up.
    allowed_emails: set = field(default_factory=lambda: _csv_set("CHESS_TUTOR_ALLOWED_EMAILS"))
    session_days: int = 30
    google_client_id: str | None = field(default_factory=lambda: os.environ.get("GOOGLE_CLIENT_ID"))
    google_client_secret: str | None = field(default_factory=lambda: os.environ.get("GOOGLE_CLIENT_SECRET"))
    github_client_id: str | None = field(default_factory=lambda: os.environ.get("GITHUB_CLIENT_ID"))
    github_client_secret: str | None = field(default_factory=lambda: os.environ.get("GITHUB_CLIENT_SECRET"))
    # Outgoing email for magic links. Without SMTP settings, links are written to the server log instead.
    smtp_host: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(os.environ.get("CHESS_TUTOR_SMTP_PORT", "587")))
    smtp_user: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_SMTP_USER"))
    smtp_password: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_SMTP_PASSWORD"))
    mail_from: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_MAIL_FROM"))
    mail_reply_to: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_MAIL_REPLY_TO"))

    # --- AI feedback limits and keys ---
    # Notes and explanations a coach may generate each month with the operator's key. Coaches who add their own key are not limited.
    llm_monthly_calls: int = field(default_factory=lambda: int(os.environ.get("CHESS_TUTOR_LLM_MONTHLY_CALLS", "100")))
    # Encrypts coaches' own API keys. If unset, one is generated into the data folder on first start.
    secret_key: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_SECRET_KEY"))

    # --- legal pages ---
    operator_name: str = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_OPERATOR_NAME", "the operator of this site"))
    privacy_email: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_PRIVACY_EMAIL"))
    governing_law: str | None = field(default_factory=lambda: os.environ.get("CHESS_TUTOR_GOVERNING_LAW"))
