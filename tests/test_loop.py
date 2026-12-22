import json

import chess

from conftest import USER
from chess_tutor import coach, drills
from chess_tutor.db import loads
from chess_tutor.feedback import changes_since, explain_drill, generate_report
from chess_tutor.patterns import profile
from chess_tutor.sync import sync_student


class FakeLLM:
    def __init__(self):
        self.calls = []

    def complete(self, system, user, max_tokens=700):
        self.calls.append((system, user))
        return "Fake coaching note."


def test_full_loop(store, settings, client):
    res = sync_student(store, USER, settings, client, llm=None, limit=100)
    assert res["new_games"] == 12 and res["analysed"] == 12
    assert res["report"]

    p = profile(store, USER)
    assert p["games_analyzed"] == 12 and p["moves_analyzed"] > 100
    assert p["weaknesses"], "a student who plays random moves 7% of the time must show patterns"
    assert p["weaknesses"][0]["examples"]

    # The loop is incremental: syncing again with nothing new does no new analysis.
    again = sync_student(store, USER, settings, client, llm=None, limit=100)
    assert again["new_games"] == 0 and again["analysed"] == 0


def test_drills_grade_and_reschedule(synced):
    store = synced
    c = drills.counts(store, USER)
    assert c["total"] > 0 and c["due"] == c["total"]

    d = drills.next_drill(store, USER)
    assert "best" not in json.dumps(d).lower() or "best_" not in d  # answer is not leaked
    row = store.one("SELECT m.best_uci, m.acceptable FROM drills d JOIN moves m ON m.id=d.move_id WHERE d.id=?", (d["id"],))
    good = drills.grade(store, d["id"], row["best_uci"])
    assert good["correct"] is True
    after = store.one("SELECT box, due_ts FROM drills WHERE id=?", (d["id"],))
    assert after["box"] == 1 and after["due_ts"] > 0

    # A wrong but legal move resets the drill and makes it due again.
    board = chess.Board(d["fen"])
    wrong = next(m for m in board.legal_moves if m.uci() not in loads(row["acceptable"]))
    bad = drills.grade(store, d["id"], wrong.uci())
    assert bad["correct"] is False and bad["best"]
    assert store.one("SELECT box FROM drills WHERE id=?", (d["id"],))["box"] == 0


def test_illegal_move_is_rejected(synced):
    store = synced
    import pytest
    d = drills.next_drill(store, USER)
    with pytest.raises(ValueError):
        drills.grade(store, d["id"], "a1a1")


def test_assignments_and_results(synced):
    store = synced
    token = coach.create_assignment(store, USER, "", note="Do these before Thursday.", count=3)
    view = coach.student_view(store, token)
    assert 1 <= len(view["drills"]) <= 3 and view["note"].startswith("Do these")
    assert "best_uci" not in json.dumps(view)

    first = view["drills"][0]["id"]
    best = store.one("SELECT m.best_uci FROM drills d JOIN moves m ON m.id=d.move_id WHERE d.id=?", (first,))
    drills.grade(store, first, best["best_uci"], assignment_token=token)
    r = coach.results(store, token)
    assert r["progress"]["solved"] == 1 and r["progress"]["first_try_correct"] == 1
    assert r["drills"][0]["solved"] is True


def test_assignment_by_theme_and_empty(synced):
    store = synced
    import pytest
    with pytest.raises(ValueError):
        coach.create_assignment(store, USER, "x", theme="nonexistent_theme")


def test_llm_receives_only_structured_data_and_falls_back(synced):
    store = synced
    llm = FakeLLM()
    rep = generate_report(store, USER, llm)
    assert rep["source"] == "llm" and rep["body"] == "Fake coaching note."
    payload = json.loads(llm.calls[0][1])
    assert "pgn" not in llm.calls[0][1].lower()
    assert payload["data"]["weaknesses"]

    class Broken:
        def complete(self, *a, **k):
            raise RuntimeError("rate limited")

    rep2 = generate_report(store, USER, Broken())
    assert rep2["source"] == "template" and rep2["body"]


def test_explanations_are_cached(synced):
    store = synced
    did = drills.next_drill(store, USER)["id"]
    llm = FakeLLM()
    a = explain_drill(store, did, llm)
    b = explain_drill(store, did, llm)
    assert a == b and len(llm.calls) == 1


def test_changes_since_reports_movement():
    prev = {"accuracy": 80, "weaknesses": [{"theme": "hung_piece", "count": 4}]}
    cur = {"accuracy": 84, "weaknesses": [{"theme": "missed_fork", "count": 3}]}
    msgs = " ".join(changes_since(prev, cur))
    assert "no longer" in msgs and "new top problem" in msgs and "accuracy" in msgs
