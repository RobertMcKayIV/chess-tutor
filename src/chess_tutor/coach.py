"""Coach features: a roster of students, assignable drill sets, and shareable student links."""
from __future__ import annotations

import secrets

from . import drills as drill_mod
from .db import Store, loads, now
from .patterns import profile
from .themes import theme_label


def add_student(store: Store, username: str) -> None:
    store.execute("INSERT OR IGNORE INTO students (username, added_ts) VALUES (?,?)", (username.strip(), now()))


def remove_student(store: Store, username: str) -> None:
    store.execute("DELETE FROM students WHERE username=?", (username,))
    for table in ("games", "moves", "drills", "attempts", "assignments", "reports"):
        store.execute(f"DELETE FROM {table} WHERE username=?", (username,))


def roster(store: Store) -> list[dict]:
    out = []
    for s in store.query("SELECT * FROM students ORDER BY username COLLATE NOCASE"):
        p = profile(store, s["username"])
        top = p["weaknesses"][0] if p["weaknesses"] else None
        open_assignments = store.one(
            "SELECT COUNT(*) c FROM assignments WHERE username=?", (s["username"],))["c"]
        out.append({
            "username": s["username"], "last_sync_ts": s["last_sync_ts"],
            "games_analyzed": p["games_analyzed"], "accuracy": p["accuracy"],
            "mistakes_per_game": p.get("mistakes_per_game"),
            "trend": p["trend"]["direction"] if p["trend"] else None,
            "top_weakness": top["label"] if top else None,
            "drills": drill_mod.counts(store, s["username"]), "assignments": open_assignments,
        })
    return out


def create_assignment(store: Store, username: str, title: str, note: str = "", theme: str | None = None,
                      count: int = 5, drill_ids: list[int] | None = None, due_ts: int | None = None,
                      token_prefix: str = "") -> str:
    if drill_ids:
        valid = {r["id"] for r in store.query(
            f"SELECT id FROM drills WHERE username=? AND id IN ({','.join('?' * len(drill_ids))})",
            [username, *drill_ids])}
        ids = [i for i in drill_ids if i in valid]
    else:
        if not theme:  # default: aim at the student's biggest recurring weakness
            weak = profile(store, username)["weaknesses"]
            theme = weak[0]["theme"] if weak else None
        ids = drill_mod.drills_for_theme(store, username, theme, count)
        if not title:
            title = f"Drills: {theme_label(theme)}" if theme else "Mixed drills"
    if not ids:
        raise ValueError("No drills match. Sync the student's games first, or pick a different theme.")
    token = token_prefix + secrets.token_urlsafe(12)
    store.execute("INSERT INTO assignments (token, username, title, note, created_ts, due_ts) VALUES (?,?,?,?,?,?)",
                  (token, username, title or "Drills", note, now(), due_ts))
    for pos, did in enumerate(ids):
        store.execute("INSERT INTO assignment_drills (token, drill_id, position) VALUES (?,?,?)", (token, did, pos))
    return token


def list_assignments(store: Store, username: str) -> list[dict]:
    rows = store.query("SELECT * FROM assignments WHERE username=? ORDER BY created_ts DESC", (username,))
    for r in rows:
        r.update(_progress(store, r["token"]))
    return rows


def _progress(store: Store, token: str) -> dict:
    ids = [r["drill_id"] for r in store.query(
        "SELECT drill_id FROM assignment_drills WHERE token=? ORDER BY position", (token,))]
    attempts = store.query("SELECT drill_id, correct, ts FROM attempts WHERE assignment_token=? ORDER BY ts, id", (token,))
    solved, first_try = set(), 0
    seen: set[int] = set()
    for a in attempts:
        if a["drill_id"] not in seen:
            seen.add(a["drill_id"])
            first_try += a["correct"]
        if a["correct"]:
            solved.add(a["drill_id"])
    total = len(ids)
    return {"total": total, "solved": len(solved), "attempted": len(seen), "first_try_correct": first_try,
            "complete": len(solved) == total and total > 0}


def student_view(store: Store, token: str) -> dict | None:
    a = store.one("SELECT * FROM assignments WHERE token=?", (token,))
    if not a:
        return None
    ids = [r["drill_id"] for r in store.query(
        "SELECT drill_id FROM assignment_drills WHERE token=? ORDER BY position", (token,))]
    solved = {r["drill_id"] for r in store.query(
        "SELECT DISTINCT drill_id FROM attempts WHERE assignment_token=? AND correct=1", (token,))}
    items = []
    for did in ids:
        view = drill_mod.public_view(store, did)
        if view:
            view["solved"] = did in solved
            items.append(view)
    return {"title": a["title"], "note": a["note"], "username": a["username"], "due_ts": a["due_ts"],
            "drills": items, "progress": _progress(store, token)}


def drill_in_assignment(store: Store, token: str, drill_id: int) -> bool:
    return bool(store.one("SELECT 1 x FROM assignment_drills WHERE token=? AND drill_id=?", (token, drill_id)))


def results(store: Store, token: str) -> dict | None:
    a = store.one("SELECT * FROM assignments WHERE token=?", (token,))
    if not a:
        return None
    rows = []
    for ad in store.query("SELECT drill_id FROM assignment_drills WHERE token=? ORDER BY position", (token,)):
        did = ad["drill_id"]
        atts = store.query("SELECT correct, ts FROM attempts WHERE assignment_token=? AND drill_id=? ORDER BY ts, id",
                           (token, did))
        info = store.one("SELECT m.played_san, m.best_san, m.move_number, d.themes FROM drills d "
                         "JOIN moves m ON m.id=d.move_id WHERE d.id=?", (did,)) or {}
        rows.append({
            "drill_id": did, "move_number": info.get("move_number"), "played_in_game": info.get("played_san"),
            "best": info.get("best_san"), "themes": [theme_label(t) for t in loads(info.get("themes"), [])],
            "attempts": len(atts), "first_try_correct": bool(atts and atts[0]["correct"]),
            "solved": any(x["correct"] for x in atts),
        })
    return {"title": a["title"], "username": a["username"], "note": a["note"], "created_ts": a["created_ts"],
            "due_ts": a["due_ts"], "progress": _progress(store, token), "drills": rows}
