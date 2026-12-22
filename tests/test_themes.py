import chess

from chess_tutor.themes import detect_themes, game_phase, material


def themes_for(fen, played, best, best_pv=None, reply_pv=None, cp_before=0, cp_after=-300, phase="middlegame"):
    b = chess.Board(fen)
    mv = lambda s: chess.Move.from_uci(s)
    return detect_themes(
        before=b, played=mv(played), best=mv(best), best_pv=[mv(m) for m in (best_pv or [best])],
        reply_pv=[mv(m) for m in (reply_pv or [])], cp_before=cp_before, cp_after=cp_after,
        wp_before=50, wp_after=20, phase=phase, clock_s=None, base_s=None)


def test_hung_piece():
    # White knight lands on g5 where the queen takes it for free.
    fen = "rnbqkbnr/ppp2ppp/8/3pp3/8/5N2/PPPPPPPP/RNBQKB1R w KQkq - 0 3"
    t = themes_for(fen, "f3g5", "d2d4", reply_pv=["d8g5"], cp_after=-300)
    assert t[0] == "hung_piece"


def test_back_rank_mate_allowed():
    before = chess.Board("4r1k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
    t = detect_themes(before=before, played=chess.Move.from_uci("d1d2"), best=chess.Move.from_uci("g2g3"),
                      best_pv=[chess.Move.from_uci("g2g3")], reply_pv=[chess.Move.from_uci("e8e1")],
                      cp_before=0, cp_after=-10000, wp_before=50, wp_after=0, phase="endgame",
                      clock_s=None, base_s=None)
    assert t[0] == "back_rank"


def test_other_mates_are_not_back_rank():
    # Scholar's mate: the king is on its home rank but is not boxed in along it.
    before = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 0 1")
    t = detect_themes(before=before, played=chess.Move.from_uci("g8f6") if False else chess.Move.from_uci("a7a6"),
                      best=chess.Move.from_uci("g7g6"), best_pv=[chess.Move.from_uci("g7g6")],
                      reply_pv=[chess.Move.from_uci("h5f7")], cp_before=0, cp_after=-10000,
                      wp_before=50, wp_after=0, phase="opening", clock_s=None, base_s=None)
    assert t[0] == "allowed_mate"


def test_missed_mate():
    fen = "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"
    t = themes_for(fen, "g2g3", "d1d8", best_pv=["d1d8"], cp_before=10000, cp_after=100, phase="endgame")
    assert t[0] == "missed_mate"


def test_free_material_and_fork():
    # White queen can just take an undefended rook.
    fen = "4k3/8/8/3r4/8/8/3Q4/4K3 w - - 0 1"
    t = themes_for(fen, "e1f1", "d2d5", cp_before=500, cp_after=0)
    assert "free_material" in t


def test_missed_fork():
    # Nc7+ forks the king on e8 and the rook on a8.
    fen = "r3k3/8/4N3/8/8/8/8/4K3 w - - 0 1"
    t = themes_for(fen, "e1d1", "e6c7", best_pv=["e6c7", "e8d7", "c7a8"], cp_before=500, cp_after=0)
    assert t[0] == "missed_fork"


def test_time_pressure_flag():
    fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    b = chess.Board(fen)
    t = detect_themes(before=b, played=chess.Move.from_uci("a2a3"), best=chess.Move.from_uci("e2e4"),
                      best_pv=[chess.Move.from_uci("e2e4")], reply_pv=[], cp_before=40, cp_after=-200,
                      wp_before=55, wp_after=30, phase="middlegame", clock_s=12.0, base_s=600.0)
    assert "time_pressure" in t


def test_never_empty_and_phases():
    t = themes_for("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "a2a3", "e2e4", cp_after=-250)
    assert t
    assert game_phase(chess.Board()) == "opening"
    assert game_phase(chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 40")) == "endgame"
    assert material(chess.Board(), chess.WHITE) == 39
