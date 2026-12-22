import json
import pathlib

import httpx
import pytest

from chess_tutor.accounts import AccountStore, StoreRegistry
from chess_tutor.chesscom import ChessComClient
from chess_tutor.config import Settings
from chess_tutor.db import Store

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
USER = "fixture_student"


def mock_chesscom(archive_months=("2026/11",), games=None, missing=False):
    """An httpx client that behaves like api.chess.com for one player."""
    data = games if games is not None else json.loads((FIXTURES / "archive_2026_11.json").read_text())

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if missing:
            return httpx.Response(404, json={"message": "not found"})
        if path.endswith("/games/archives"):
            base = "https://api.chess.com/pub/player/" + USER + "/games/"
            return httpx.Response(200, json={"archives": [base + m for m in archive_months]})
        for m in archive_months:
            if path.endswith(f"/games/{m}"):
                return httpx.Response(200, json=data)
        return httpx.Response(404, json={})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def client():
    return ChessComClient(http=mock_chesscom(), pause=0)


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


_template = {}


@pytest.fixture
def synced(settings):
    """A store that already holds the fixture student's analysed games (analysed once per run)."""
    from chess_tutor.sync import sync_student
    if "db" not in _template:
        base = Store(":memory:")
        sync_student(base, USER, settings, ChessComClient(http=mock_chesscom(), pause=0), llm=None, limit=100)
        _template["db"] = base
    copy = Store(":memory:")
    _template["db"]._conn.backup(copy._conn)
    yield copy
    copy.close()


@pytest.fixture
def settings():
    import shutil
    path = shutil.which("stockfish") or "/usr/games/stockfish"
    return Settings(data_dir="unused", stockfish_path=path, depth=8, workers=2, anthropic_key=None,
                    require_login=False, allowed_emails=set(), google_client_id=None, google_client_secret=None,
                    github_client_id=None, github_client_secret=None, smtp_host=None, contact=None)


def build_app(settings, client=None, store=None, llm=None, **kw):
    """An app with in-memory accounts and stores. If `store` is given it becomes the local coach's data."""
    from chess_tutor.server import create_app
    accounts, registry = AccountStore(), StoreRegistry(None)
    if store is not None:
        registry.set(accounts.local_coach()["id"], store)
    client = client or ChessComClient(http=mock_chesscom(), pause=0)
    from cryptography.fernet import Fernet
    from chess_tutor.keybox import KeyBox
    kw.setdefault("keybox", KeyBox(Fernet.generate_key()))
    return create_app(settings, accounts, registry, client, llm, **kw), accounts, registry
