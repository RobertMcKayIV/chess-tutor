"""Label each mistake with the kind of error it was, so recurring patterns can be counted.

The labels are heuristics built on top of engine output. They are deliberately simple and
easy to read, so contributors can add or tune themes without touching the analysis loop.
"""
from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}

# key -> (label, what it means, the habit that fixes it)
THEMES: dict[str, tuple[str, str, str]] = {
    "hung_piece": (
        "Leaving a piece en prise",
        "The move you played left a piece that your opponent could simply capture.",
        "Before you release the piece, ask: what does this square attack, and who defends it?",
    ),
    "ignored_threat": (
        "Ignoring the opponent's threat",
        "Your opponent's last move attacked something, and your reply did not deal with it.",
        "Start every move by asking what your opponent's last move is attacking or threatening.",
    ),
    "removed_defender": (
        "Removing a defender",
        "The piece you moved was protecting something, and moving it left that piece hanging.",
        "Before you move a piece, check whether it is guarding anything.",
    ),
    "allowed_mate": (
        "Allowing checkmate",
        "The move you played let your opponent force mate.",
        "Before each move, look at every check your opponent could give after it.",
    ),
    "back_rank": (
        "Back-rank weakness",
        "Your king had no escape square and a rook or queen delivered mate on the back rank.",
        "Make luft (a pawn move that gives the king air) once the position starts to open up.",
    ),
    "missed_mate": (
        "Missing a forced mate",
        "There was a forced checkmate and the move you played let it slip away.",
        "When the opponent's king is short of squares, list every check before you play anything quiet.",
    ),
    "missed_fork": (
        "Missing a fork",
        "One of your pieces could have attacked two targets at once.",
        "Scan for squares where a knight or queen would hit two pieces together.",
    ),
    "free_material": (
        "Missing free material",
        "Your opponent had a piece that could be captured for nothing, or for a bad trade.",
        "Every move, check whether any enemy piece is undefended or defended only by something more valuable.",
    ),
    "missed_tactic": (
        "Missing a winning tactic",
        "A forcing sequence of captures or checks won material and you played something else.",
        "Look at checks, captures and threats for both sides before choosing a quiet move.",
    ),
    "blown_advantage": (
        "Letting a winning position slip",
        "You were clearly better and the move you played gave a big part of that edge back.",
        "When ahead, slow down: trade pieces, remove counterplay, and check your opponent's best reply.",
    ),
    "time_pressure": (
        "Mistakes under time pressure",
        "The mistake came when your clock was low.",
        "Spend less time on early moves you know, and bank time for the critical middlegame moments.",
    ),
    "endgame_technique": (
        "Endgame technique",
        "In the endgame the move you chose gave away value that accurate play would have kept.",
        "Work through the basic endgames: king activity, opposition, and rook activity come first.",
    ),
    "opening_error": (
        "Opening mistakes",
        "You left known opening theory or a sound setup early and it cost you.",
        "Pick a small repertoire and learn the first ten moves of each line and the plans behind them.",
    ),
    "positional": (
        "Positional misjudgment",
        "There was no single tactic, but the move you played worsened your position noticeably.",
        "Compare candidate moves by asking which one improves your worst-placed piece.",
    ),
}


def theme_label(key: str) -> str:
    return THEMES.get(key, (key.replace("_", " ").title(), "", ""))[0]


def theme_habit(key: str) -> str:
    return THEMES.get(key, ("", "", ""))[2]


def material(board: chess.Board, color: chess.Color) -> int:
    return sum(VALUES[p.piece_type] * len(board.pieces(p.piece_type, color))
               for p in (chess.Piece(t, color) for t in VALUES))


def non_pawn_material(board: chess.Board) -> int:
    total = 0
    for color in (chess.WHITE, chess.BLACK):
        for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            total += VALUES[pt] * len(board.pieces(pt, color))
    return total


def game_phase(board: chess.Board) -> str:
    if board.fullmove_number <= 10 and non_pawn_material(board) >= 48:
        return "opening"
    if non_pawn_material(board) <= 20:
        return "endgame"
    return "middlegame"


def _play(board: chess.Board, pv: list[chess.Move], plies: int) -> chess.Board:
    b = board.copy()
    for mv in pv[:plies]:
        if mv not in b.legal_moves:
            break
        b.push(mv)
    return b


def _is_hanging(board: chess.Board, square: chess.Square, by: chess.Color) -> bool:
    """True if the piece on `square` can be won by `by` (undefended, or attacked by something cheaper)."""
    piece = board.piece_at(square)
    if piece is None:
        return False
    attackers = board.attackers(by, square)
    if not attackers:
        return False
    if not board.attackers(piece.color, square):
        return True
    cheapest = min(VALUES[board.piece_type_at(a)] for a in attackers)
    return cheapest < VALUES[piece.piece_type]


def _fork_targets(board: chess.Board, square: chess.Square) -> int:
    """How many valuable enemy targets the piece on `square` attacks at once."""
    piece = board.piece_at(square)
    if piece is None:
        return 0
    count = 0
    for target in board.attacks(square):
        victim = board.piece_at(target)
        if victim is None or victim.color == piece.color:
            continue
        if victim.piece_type == chess.KING:
            count += 1
        elif VALUES[victim.piece_type] > VALUES[piece.piece_type] or not board.attackers(victim.color, target):
            if VALUES[victim.piece_type] >= 3:
                count += 1
    return count


def _mating_move_on_back_rank(board_after_played: chess.Board, reply_pv: list[chess.Move]) -> bool:
    """A back-rank mate: a rook or queen checks along the king's home rank and the king's own
    pieces box it in on the next rank."""
    b = board_after_played.copy()
    for mv in reply_pv[:6]:
        if mv not in b.legal_moves:
            return False
        piece = b.piece_type_at(mv.from_square)
        b.push(mv)
        if not b.is_checkmate():
            continue
        king = b.king(b.turn)
        rank = chess.square_rank(king)
        if rank not in (0, 7) or piece not in (chess.ROOK, chess.QUEEN):
            return False
        if chess.square_rank(mv.to_square) != rank:
            return False
        step = 1 if rank == 0 else -1
        for df in (-1, 0, 1):
            f = chess.square_file(king) + df
            if 0 <= f <= 7:
                sq = chess.square(f, rank + step)
                occupant = b.piece_at(sq)
                if occupant is None or occupant.color != b.turn:
                    return False
        return True
    return False


def detect_themes(*, before: chess.Board, played: chess.Move, best: chess.Move, best_pv: list[chess.Move],
                  reply_pv: list[chess.Move], cp_before: int, cp_after: int, wp_before: float,
                  wp_after: float, phase: str, clock_s: float | None, base_s: float | None) -> list[str]:
    """Return theme keys for one flagged move, most specific first. Never empty."""
    me = before.turn
    themes: list[str] = []
    after = before.copy()
    after.push(played)

    # Mate themes
    if cp_before >= 9000 and cp_after < 9000:
        themes.append("missed_mate")
    if cp_after <= -9000 and cp_before > -9000:
        themes.append("back_rank" if _mating_move_on_back_rank(after, reply_pv) else "allowed_mate")

    # Material lost to the opponent's best reply
    if reply_pv and after.is_capture(reply_pv[0]) and not after.is_en_passant(reply_pv[0]):
        target = reply_pv[0].to_square
        victim = after.piece_at(target)
        if victim and victim.color == me and VALUES[victim.piece_type] >= 3 and _is_hanging(after, target, not me):
            if target == played.to_square:
                themes.append("hung_piece")
            elif before.is_attacked_by(not me, target) and _is_hanging(before, target, not me):
                themes.append("ignored_threat")
            else:
                themes.append("removed_defender")

    # What we missed
    if played != best:
        gain_best = material(_play(before, best_pv, 4), me) - material(_play(before, best_pv, 4), not me) \
            - (material(before, me) - material(before, not me))
        best_after = before.copy()
        best_after.push(best)
        if _fork_targets(best_after, best.to_square) >= 2 and gain_best >= 2:
            themes.append("missed_fork")
        elif before.is_capture(best) and before.piece_at(best.to_square) is not None \
                and VALUES[before.piece_at(best.to_square).piece_type] >= 3 \
                and _is_hanging(before, best.to_square, me):
            themes.append("free_material")
        elif "missed_mate" not in themes and (
                gain_best >= 2
                or (wp_before - wp_after >= 15 and (before.gives_check(best) or before.is_capture(best)
                                                    or best.promotion))):
            themes.append("missed_tactic")

    if wp_before >= 75 and wp_after <= 55:
        themes.append("blown_advantage")
    if clock_s is not None and base_s and clock_s <= max(30.0, 0.1 * base_s):
        themes.append("time_pressure")
    if phase == "endgame" and wp_before - wp_after >= 10:
        themes.append("endgame_technique")
    if phase == "opening":
        themes.append("opening_error")
    contextual = {"time_pressure", "blown_advantage", "opening_error", "endgame_technique"}
    if all(t in contextual for t in themes):
        themes.append("positional")
    return themes
