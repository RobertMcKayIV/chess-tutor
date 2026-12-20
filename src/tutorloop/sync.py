"""The loop: fetch new games, analyse them, update drills and feedback. Safe to run again and again."""
from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import chess.pgn

from .chesscom import ChessComClient, RawGame
from .config import Settings
from .db import Store, dumps, now
from .drills import create_drills
from .engine import Analyzer
from .feedback import LLM, generate_report

Progress = Callable[[str], None]


def _headers(pgn: str) -> dict:
    game = chess.pgn.read_game(io.StringIO(pgn))
    return dict(game.headers) if game else {}


def store_games(store: Store, username: str, games: list[RawGame]) -> int:
    new = 0
    for g in games:
        if store.one("SELECT 1 x FROM games WHERE id=?", (g.id,)):
            continue
        color = g.color_of(username)
        h = _headers(g.pgn)
        mine, theirs = (g.white_rating, g.black_rating) if color == "white" else (g.black_rating, g.white_rating)
        opponent = g.black if color == "white" else g.white
        eco_url = h.get("ECOUrl", "")
        opening = eco_url.rsplit("/", 1)[-1].replace("-", " ") if eco_url else None
        # Trim the long move tails in ECOUrl slugs, e.g. "...-4.Nf3-Nc6" -> keep the name part
        if opening:
            opening = opening.split(" 1.")[0].split(" 2.")[0].split(" 3.")[0].split(" 4.")[0].strip()
        store.execute(
            "INSERT INTO games (id, username, url, end_time, time_class, time_control, color, result, opponent, "
            "rating, opp_rating, eco, opening, pgn) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (g.id, username, g.url, g.end_time, g.time_class, g.time_control, color, g.outcome_for(color),
             opponent, mine, theirs, h.get("ECO"), opening, g.pgn))
        new += 1
    return new


def analyse_pending(store: Store, username: str, settings: Settings, progress: Progress | None = None) -> int:
    pending = store.query("SELECT id, pgn, color, time_control FROM games WHERE username=? AND analyzed=0 "
                          "ORDER BY end_time DESC", (username,))
    if not pending:
        return 0
    if not settings.stockfish_path:
        raise RuntimeError("Stockfish not found. Install it or set STOCKFISH_PATH.")
    done = 0

    def work(batch: list[dict]) -> list[tuple[dict, list]]:
        results = []
        with Analyzer(settings.stockfish_path, depth=settings.depth) as an:
            for g in batch:
                try:
                    results.append((g, an.analyse_game(g["pgn"], g["color"], g["time_control"])))
                except Exception:
                    results.append((g, None))  # one bad PGN should not sink the whole sync
        return results

    workers = max(1, min(settings.workers, len(pending)))
    batches = [pending[i::workers] for i in range(workers)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for results in pool.map(work, batches):
            for g, records in results:
                if records is None:
                    store.execute("UPDATE games SET analyzed=-1 WHERE id=?", (g["id"],))
                    continue
                save_moves(store, username, g["id"], records)
                create_drills(store, username, g["id"])
                store.execute("UPDATE games SET analyzed=1 WHERE id=?", (g["id"],))
                done += 1
                if progress:
                    progress(f"analysed {done}/{len(pending)} games")
    return done


def save_moves(store: Store, username: str, game_id: str, records: list) -> None:
    for r in records:
        store.execute(
            "INSERT INTO moves (game_id, username, ply, move_number, fen, color, played_uci, played_san, best_uci, "
            "best_san, acceptable, best_line, refutation, cp_before, cp_after, cp_loss, wp_before, wp_after, "
            "wp_loss, severity, phase, themes, clock_s) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (game_id, username, r.ply, r.move_number, r.fen, r.color, r.played_uci, r.played_san, r.best_uci,
             r.best_san, dumps(r.acceptable), dumps(r.best_line), dumps(r.refutation), r.cp_before, r.cp_after,
             r.cp_loss, r.wp_before, r.wp_after, r.wp_loss, r.severity, r.phase, dumps(r.themes), r.clock_s))


def sync_student(store: Store, username: str, settings: Settings, client: ChessComClient, llm: LLM | None = None,
                 limit: int = 100, progress: Progress | None = None) -> dict:
    """One turn of the loop for one student."""
    username = username.strip()
    store.execute("INSERT OR IGNORE INTO students (username, added_ts) VALUES (?,?)", (username, now()))
    row = store.one("SELECT newest_game_ts FROM students WHERE username=?", (username,))
    since = row["newest_game_ts"] if row else 0
    if progress:
        progress("fetching games from chess.com")
    games = client.recent_games(username, limit=limit, since=since)
    new_games = store_games(store, username, games)
    if games:
        store.execute("UPDATE students SET newest_game_ts=? WHERE username=?",
                      (max(g.end_time for g in games), username))
    if progress:
        progress(f"{new_games} new games; analysing")
    analysed = analyse_pending(store, username, settings, progress)
    report = None
    if analysed or not store.one("SELECT 1 x FROM reports WHERE username=?", (username,)):
        report = generate_report(store, username, llm)
    store.execute("UPDATE students SET last_sync_ts=? WHERE username=?", (now(), username))
    return {"new_games": new_games, "analysed": analysed,
            "report": report["body"] if report else None, "changes": report["changes"] if report else []}
