"""Client for chess.com's free, read-only Published-Data API (no key needed).

Docs: https://www.chess.com/news/view/published-data-api
Games live in monthly archives. We walk them newest first until we have enough games.
The API asks for serial requests and a User-Agent that identifies the client.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

import httpx

from . import __version__

BASE = "https://api.chess.com/pub"
DRAW_CODES = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}


class ChessComError(Exception):
    pass


class PlayerNotFound(ChessComError):
    pass


@dataclass
class RawGame:
    id: str
    url: str
    pgn: str
    end_time: int
    time_class: str
    time_control: str
    rated: bool
    white: str
    black: str
    white_rating: int | None
    black_rating: int | None
    white_result: str
    black_result: str

    def color_of(self, username: str) -> str | None:
        u = username.lower()
        if self.white.lower() == u:
            return "white"
        if self.black.lower() == u:
            return "black"
        return None

    def outcome_for(self, color: str) -> str:
        code = self.white_result if color == "white" else self.black_result
        if code == "win":
            return "win"
        if code in DRAW_CODES:
            return "draw"
        return "loss"


def parse_game(item: dict) -> RawGame | None:
    """Turn one entry of a monthly archive into a RawGame; None for variants or missing PGN."""
    if item.get("rules", "chess") != "chess" or not item.get("pgn"):
        return None
    white, black = item.get("white", {}), item.get("black", {})
    url = item.get("url", "")
    return RawGame(
        id=item.get("uuid") or url,
        url=url,
        pgn=item["pgn"],
        end_time=int(item.get("end_time", 0)),
        time_class=item.get("time_class", ""),
        time_control=str(item.get("time_control", "")),
        rated=bool(item.get("rated", False)),
        white=white.get("username", ""),
        black=black.get("username", ""),
        white_rating=white.get("rating"),
        black_rating=black.get("rating"),
        white_result=white.get("result", ""),
        black_result=black.get("result", ""),
    )


def _archive_month(url: str) -> tuple[int, int] | None:
    m = re.search(r"/games/(\d{4})/(\d{2})$", url)
    return (int(m.group(1)), int(m.group(2))) if m else None


class ChessComClient:
    def __init__(self, contact: str | None = None, http: httpx.Client | None = None,
                 pause: float = 0.25, max_retries: int = 4):
        ua = f"chess-tutor/{__version__} (open-source chess tutor)"
        if contact:
            ua += f" contact: {contact}"
        self._http = http or httpx.Client(headers={"User-Agent": ua, "Accept": "application/json"}, timeout=30)
        self._pause = pause
        self._retries = max_retries

    def _get(self, url: str) -> dict:
        delay = 1.0
        for attempt in range(self._retries + 1):
            try:
                resp = self._http.get(url)
            except httpx.TransportError as exc:
                if attempt == self._retries:
                    raise ChessComError(f"network error talking to chess.com: {exc}") from exc
                time.sleep(delay)
                delay *= 2
                continue
            if resp.status_code == 200:
                if self._pause:
                    time.sleep(self._pause)
                return resp.json()
            if resp.status_code == 404:
                raise PlayerNotFound(url)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self._retries:
                retry_after = resp.headers.get("Retry-After")
                time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else delay)
                delay *= 2
                continue
            raise ChessComError(f"chess.com returned HTTP {resp.status_code} for {url}")
        raise ChessComError(f"gave up on {url}")

    def archive_urls(self, username: str) -> list[str]:
        try:
            data = self._get(f"{BASE}/player/{username.lower()}/games/archives")
        except PlayerNotFound:
            raise PlayerNotFound(f"No chess.com player named '{username}'") from None
        return sorted(data.get("archives", []))

    def games_in_archive(self, url: str) -> list[RawGame]:
        games = [g for g in (parse_game(i) for i in self._get(url).get("games", [])) if g]
        return sorted(games, key=lambda g: g.end_time, reverse=True)

    def recent_games(self, username: str, limit: int = 100, since: int = 0) -> list[RawGame]:
        """Newest-first games for `username`. `since` (unix time) skips anything not newer."""
        out: list[RawGame] = []
        since_month = None
        if since:
            t = time.gmtime(since)
            since_month = (t.tm_year, t.tm_mon)
        for url in reversed(self.archive_urls(username)):
            month = _archive_month(url)
            if since_month and month and month < since_month:
                break
            for g in self.games_in_archive(url):
                if g.end_time <= since:
                    continue
                if g.color_of(username) is None:
                    continue
                out.append(g)
                if len(out) >= limit:
                    return out
        return out
