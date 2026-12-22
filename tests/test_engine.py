import json
import shutil

import pytest

from chess_tutor.engine import Analyzer, base_seconds, severity_of, win_percent

SF = shutil.which("stockfish") or "/usr/games/stockfish"
pytestmark = pytest.mark.skipif(not shutil.which("stockfish") and not __import__("os").path.exists(SF),
                                reason="Stockfish not installed")

SCHOLARS = """[Event "t"]
[White "w"]
[Black "student"]
[Result "1-0"]

1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0
"""


def test_blunder_that_allows_mate_is_found():
    with Analyzer(SF, depth=10) as an:
        recs = an.analyse_game(SCHOLARS, "black")
    nf6 = next(r for r in recs if r.played_san == "Nf6")
    assert nf6.severity == "blunder"
    assert nf6.best_san in ("g6", "Qe7", "Nh6", "Qf6")
    assert nf6.themes[0] == "allowed_mate"
    assert nf6.wp_loss > 40


def test_good_moves_are_not_flagged():
    with Analyzer(SF, depth=10) as an:
        recs = an.analyse_game(SCHOLARS, "white")
    assert recs[0].played_san == "e4" and recs[0].severity == "ok"


def test_helpers():
    assert 49.9 < win_percent(0) < 50.1
    assert win_percent(300) > 70 > win_percent(100)
    assert severity_of(25) == "blunder" and severity_of(12) == "mistake" and severity_of(6) == "inaccuracy"
    assert severity_of(1) == "ok"
    assert base_seconds("180+2") == 180 and base_seconds("1/86400") is None
