"""Turn a player's own mistakes into drills, grade attempts, and schedule reviews."""
from __future__ import annotations

import chess

from .db import Store, dumps, loads, now

DAY = 86400
# Leitner boxes: a correct answer moves a drill up a box and pushes its next review further out.
INTERVALS = [0, 1 * DAY, 3 * DAY, 7 * DAY, 21 * DAY, 60 * DAY]
MAX_DRILLS_PER_GAME = 4


def create_drills(store: Store, username: str, game_id: str) -> int:
    """Create drills for the worst mistakes in a game. Returns how many were created."""
    rows = store.query(
        "SELECT * FROM moves WHERE game_id=? AND severity IN ('mistake','blunder') "
        "AND wp_before > 10 AND wp_after < 85 ORDER BY wp_loss DESC LIMIT ?", (game_id, MAX_DRILLS_PER_GAME))
    created = 0
    for m in rows:
        if store.one("SELECT 1 x FROM drills WHERE move_id=?", (m["id"],)):
            continue
        store.execute(
            "INSERT INTO drills (username, move_id, fen, themes, created_ts, due_ts) VALUES (?,?,?,?,?,?)",
            (username, m["id"], m["fen"], m["themes"], now(), 0))
        created += 1
    return created


def _row(store: Store, drill_id: int) -> dict | None:
    return store.one(
        "SELECT d.*, m.played_san, m.played_uci, m.best_uci, m.best_san, m.acceptable, m.best_line, "
        "m.refutation, m.wp_loss, m.move_number, m.color, m.phase, m.severity "
        "FROM drills d JOIN moves m ON m.id=d.move_id WHERE d.id=?", (drill_id,))


def legal_moves_map(fen: str) -> dict[str, list[str]]:
    board = chess.Board(fen)
    out: dict[str, list[str]] = {}
    for mv in board.legal_moves:
        out.setdefault(chess.square_name(mv.from_square), []).append(mv.uci()[2:4] + mv.uci()[4:])
    return out


def public_view(store: Store, drill_id: int) -> dict | None:
    """What a student may see before answering. Never includes the best move."""
    d = _row(store, drill_id)
    if not d:
        return None
    board = chess.Board(d["fen"])
    return {
        "id": d["id"], "fen": d["fen"], "side": "white" if board.turn else "black",
        "legal": legal_moves_map(d["fen"]), "themes": loads(d["themes"], []),
        "move_number": d["move_number"], "phase": d["phase"],
        "you_played": d["played_san"], "box": d["box"],
        "prompt": f"{'White' if board.turn else 'Black'} to move. In your game you played {d['played_san']}, "
                  f"which was a {d['severity']}. Find a better move.",
    }


def grade(store: Store, drill_id: int, move_uci: str, assignment_token: str | None = None) -> dict:
    d = _row(store, drill_id)
    if not d:
        raise KeyError(drill_id)
    board = chess.Board(d["fen"])
    try:
        move = chess.Move.from_uci(move_uci)
    except ValueError:
        raise ValueError("not a move") from None
    if move not in board.legal_moves:
        raise ValueError("illegal move")
    acceptable = loads(d["acceptable"], [d["best_uci"]])
    correct = move.uci() in acceptable
    store.execute("INSERT INTO attempts (drill_id, username, assignment_token, ts, move_uci, correct) "
                  "VALUES (?,?,?,?,?,?)", (drill_id, d["username"], assignment_token, now(), move.uci(), int(correct)))
    reschedule(store, d, correct)
    return {
        "correct": correct, "your_move": board.san(move), "best": d["best_san"],
        "best_line": loads(d["best_line"], []), "you_played_in_game": d["played_san"],
        "refutation": loads(d["refutation"], []),
        "themes": loads(d["themes"], []),
    }


def reschedule(store: Store, drill: dict, correct: bool) -> None:
    box = min(drill["box"] + 1, len(INTERVALS) - 1) if correct else 0
    lapses = drill["lapses"] + (0 if correct else 1)
    due = now() + INTERVALS[box] if correct else now()
    store.execute("UPDATE drills SET box=?, reps=reps+1, lapses=?, due_ts=? WHERE id=?",
                  (box, lapses, due, drill["id"]))


def next_drill(store: Store, username: str, theme: str | None = None) -> dict | None:
    """The next drill to practise: overdue reviews first, then new ones, biggest mistakes first."""
    rows = store.query(
        "SELECT d.id, d.themes, d.box, d.due_ts, m.wp_loss FROM drills d JOIN moves m ON m.id=d.move_id "
        "WHERE d.username=? AND d.due_ts<=? ORDER BY d.box ASC, d.due_ts ASC, m.wp_loss DESC",
        (username, now()))
    for r in rows:
        if theme and theme not in loads(r["themes"], []):
            continue
        return public_view(store, r["id"])
    return None


def counts(store: Store, username: str) -> dict:
    row = store.one(
        "SELECT COUNT(*) total, SUM(due_ts<=?) due, SUM(box>=3) mastered FROM drills WHERE username=?",
        (now(), username)) or {}
    return {"total": row.get("total") or 0, "due": row.get("due") or 0, "mastered": row.get("mastered") or 0}


def drills_for_theme(store: Store, username: str, theme: str | None, limit: int) -> list[int]:
    rows = store.query(
        "SELECT d.id, d.themes, m.wp_loss FROM drills d JOIN moves m ON m.id=d.move_id "
        "WHERE d.username=? ORDER BY d.box ASC, m.wp_loss DESC", (username,))
    out = [r["id"] for r in rows if not theme or theme in loads(r["themes"], [])]
    return out[:limit]
