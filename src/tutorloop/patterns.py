"""Find recurring mistakes across a player's whole history."""
from __future__ import annotations

from collections import Counter, defaultdict

from .db import Store, loads
from .themes import THEMES, theme_label

MIN_GAMES_FOR_PATTERN = 3  # a weakness must show up in at least this many different games


def profile(store: Store, username: str, recent: int = 20) -> dict:
    """Aggregate stats, ranked weaknesses, and trend for one player."""
    games = store.query(
        "SELECT * FROM games WHERE username=? AND analyzed=1 ORDER BY end_time DESC", (username,))
    moves = store.query(
        "SELECT m.*, g.end_time, g.opening, g.eco FROM moves m JOIN games g ON g.id=m.game_id "
        "WHERE m.username=? ORDER BY g.end_time DESC, m.ply", (username,))
    n_games = len(games)
    out: dict = {
        "username": username, "games_analyzed": n_games, "moves_analyzed": len(moves),
        "record": dict(Counter(g["result"] for g in games)),
        "weaknesses": [], "by_phase": {}, "openings": [], "trend": None, "accuracy": None,
    }
    if not moves:
        return out

    flagged = [m for m in moves if m["severity"] in ("mistake", "blunder")]
    out["accuracy"] = round(100 - sum(m["wp_loss"] for m in moves) / len(moves), 1)
    out["blunders_per_game"] = round(sum(m["severity"] == "blunder" for m in moves) / max(n_games, 1), 2)
    out["mistakes_per_game"] = round(len(flagged) / max(n_games, 1), 2)

    # Ranked weaknesses: weight each theme occurrence by how much win probability it cost.
    by_theme: dict[str, dict] = defaultdict(lambda: {"count": 0, "games": set(), "cost": 0.0, "examples": []})
    for m in flagged:
        for t in loads(m["themes"], []):
            entry = by_theme[t]
            entry["count"] += 1
            entry["games"].add(m["game_id"])
            entry["cost"] += m["wp_loss"]
            entry["examples"].append(m)
    weaknesses = []
    for key, e in by_theme.items():
        if len(e["games"]) < MIN_GAMES_FOR_PATTERN and n_games >= 2 * MIN_GAMES_FOR_PATTERN:
            continue
        examples = sorted(e["examples"], key=lambda m: -m["wp_loss"])[:3]
        weaknesses.append({
            "theme": key, "label": theme_label(key), "meaning": THEMES.get(key, ("", "", ""))[1],
            "habit": THEMES.get(key, ("", "", ""))[2],
            "count": e["count"], "games": len(e["games"]), "cost": round(e["cost"], 1),
            "per_game": round(e["count"] / max(n_games, 1), 2),
            "examples": [_example(m) for m in examples],
        })
    # Rank by total win-probability cost: frequent AND expensive errors rise to the top.
    # The catch-all "positional" theme goes last: it is real, but it is the least actionable lesson.
    weaknesses.sort(key=lambda w: (w["theme"] == "positional", -w["cost"], -w["count"]))
    out["weaknesses"] = weaknesses

    phases: dict[str, dict] = {}
    for ph in ("opening", "middlegame", "endgame"):
        ms = [m for m in moves if m["phase"] == ph]
        if ms:
            phases[ph] = {"moves": len(ms),
                          "mistakes": sum(m["severity"] in ("mistake", "blunder") for m in ms),
                          "avg_wp_loss": round(sum(m["wp_loss"] for m in ms) / len(ms), 2)}
    out["by_phase"] = phases

    # Openings: where mistakes cluster, grouped by opening name and colour.
    ops: dict[tuple, dict] = defaultdict(lambda: {"games": set(), "mistakes": 0, "loss": 0.0})
    for g in games:
        ops[(g["opening"] or "Unknown", g["color"])]["games"].add(g["id"])
    for m in flagged:
        if m["phase"] == "opening":
            o = ops[(m["opening"] or "Unknown", m["color"])]
            o["mistakes"] += 1
            o["loss"] += m["wp_loss"]
    out["openings"] = sorted(
        [{"opening": k[0], "color": k[1], "games": len(v["games"]), "opening_mistakes": v["mistakes"]}
         for k, v in ops.items() if v["mistakes"]],
        key=lambda o: -o["opening_mistakes"])[:5]

    out["trend"] = _trend(store, username, games, recent)
    return out


def _example(m: dict) -> dict:
    return {
        "move_id": m["id"], "game_id": m["game_id"], "move_number": m["move_number"], "fen": m["fen"],
        "played": m["played_san"], "best": m["best_san"], "wp_loss": m["wp_loss"],
        "severity": m["severity"], "phase": m["phase"],
    }


def _trend(store: Store, username: str, games: list[dict], recent: int) -> dict | None:
    """Mistakes per game in the latest `recent` games versus the games before them."""
    if len(games) < 2 * 5:
        return None
    ordered = games  # newest first
    newer, older = ordered[:recent], ordered[recent:]
    if len(older) < 5:
        half = len(ordered) // 2
        newer, older = ordered[:half], ordered[half:]

    def rate(gs: list[dict]) -> float:
        ids = [g["id"] for g in gs]
        marks = ",".join("?" * len(ids))
        row = store.one(
            f"SELECT COUNT(*) c FROM moves WHERE game_id IN ({marks}) AND severity IN ('mistake','blunder')", ids)
        return row["c"] / len(gs)

    new_rate, old_rate = rate(newer), rate(older)
    change = new_rate - old_rate
    direction = "improving" if change <= -0.25 else "worsening" if change >= 0.25 else "steady"
    return {"recent_games": len(newer), "earlier_games": len(older),
            "recent_mistakes_per_game": round(new_rate, 2), "earlier_mistakes_per_game": round(old_rate, 2),
            "direction": direction}
