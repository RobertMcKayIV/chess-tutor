import pytest

from conftest import USER, mock_chesscom
from chess_tutor.chesscom import ChessComClient, PlayerNotFound, parse_game


def test_recent_games_newest_first_and_limit(client):
    games = client.recent_games(USER, limit=5)
    assert len(games) == 5
    assert [g.end_time for g in games] == sorted((g.end_time for g in games), reverse=True)


def test_since_filters_old_games(client):
    all_games = client.recent_games(USER, limit=100)
    cutoff = all_games[3].end_time
    newer = client.recent_games(USER, limit=100, since=cutoff)
    assert len(newer) == 3
    assert all(g.end_time > cutoff for g in newer)


def test_unknown_player_raises():
    c = ChessComClient(http=mock_chesscom(missing=True), pause=0)
    with pytest.raises(PlayerNotFound):
        c.recent_games("nobody", limit=5)


def test_variants_and_missing_pgn_are_skipped():
    assert parse_game({"rules": "chess960", "pgn": "x"}) is None
    assert parse_game({"rules": "chess"}) is None


def test_outcome_mapping(client):
    g = client.recent_games(USER, limit=1)[0]
    color = g.color_of(USER)
    assert color in ("white", "black")
    assert g.outcome_for(color) in ("win", "draw", "loss")
    assert g.color_of("someone_else") is None


def test_retries_on_rate_limit():
    import httpx
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"archives": []})

    c = ChessComClient(http=httpx.Client(transport=httpx.MockTransport(handler)), pause=0)
    assert c.archive_urls(USER) == []
    assert calls["n"] == 2
