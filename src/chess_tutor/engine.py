"""Move-by-move analysis of a player's games with a local UCI engine (Stockfish)."""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field

import chess
import chess.engine
import chess.pgn

from .themes import detect_themes, game_phase

MATE_CP = 10000
# Win-probability drop (percentage points) that makes a move an inaccuracy / mistake / blunder.
INACCURACY, MISTAKE, BLUNDER = 5.0, 10.0, 20.0
ACCEPTABLE_MARGIN = 3.0  # alternatives within this many win% points of the best move also count as correct


def win_percent(cp: float) -> float:
    """Lichess' logistic mapping from centipawns to expected score, in percent."""
    cp = max(-1000, min(1000, cp))
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def severity_of(wp_loss: float) -> str:
    if wp_loss >= BLUNDER:
        return "blunder"
    if wp_loss >= MISTAKE:
        return "mistake"
    if wp_loss >= INACCURACY:
        return "inaccuracy"
    return "ok"


def base_seconds(time_control: str | None) -> float | None:
    """'600' -> 600, '180+2' -> 180, daily '1/86400' -> None."""
    if not time_control or "/" in time_control:
        return None
    m = re.match(r"(\d+)", time_control)
    return float(m.group(1)) if m else None


@dataclass
class MoveRecord:
    ply: int
    move_number: int
    fen: str
    color: str
    played_uci: str
    played_san: str
    best_uci: str
    best_san: str
    acceptable: list[str]
    best_line: list[str]
    refutation: list[str]
    cp_before: int
    cp_after: int
    cp_loss: int
    wp_before: float
    wp_after: float
    wp_loss: float
    severity: str
    phase: str
    themes: list[str]
    clock_s: float | None = None


class Analyzer:
    """Owns one engine process. Not thread-safe: use one Analyzer per thread."""

    def __init__(self, path: str, depth: int = 14, multipv: int = 3):
        self.depth = depth
        self.multipv = multipv
        self._engine = chess.engine.SimpleEngine.popen_uci(path)
        try:
            self._engine.configure({"Threads": 1, "Hash": 64})
        except chess.engine.EngineError:
            pass

    def close(self) -> None:
        try:
            self._engine.quit()
        except Exception:
            pass

    def __enter__(self) -> "Analyzer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _lines(self, board: chess.Board, multipv: int) -> list[dict]:
        infos = self._engine.analyse(board, chess.engine.Limit(depth=self.depth), multipv=multipv)
        return infos if isinstance(infos, list) else [infos]

    def analyse_game(self, pgn: str, username_color: str, time_control: str | None = None) -> list[MoveRecord]:
        game = chess.pgn.read_game(io.StringIO(pgn))
        if game is None:
            return []
        color = chess.WHITE if username_color == "white" else chess.BLACK
        base = base_seconds(time_control)

        nodes = list(game.mainline())
        boards = [game.board()]
        for node in nodes:
            b = boards[-1].copy()
            b.push(node.move)
            boards.append(b)

        # Evaluate every position once. Positions where the player is to move get several lines.
        evals: list[dict] = []
        for i, b in enumerate(boards):
            if b.is_game_over(claim_draw=False):
                outcome = b.outcome()
                if b.is_checkmate():
                    score = chess.engine.PovScore(chess.engine.Mate(0), b.turn)
                else:
                    score = chess.engine.PovScore(chess.engine.Cp(0), b.turn)
                evals.append({"lines": [{"score": score, "pv": []}], "terminal": True})
                continue
            mpv = self.multipv if b.turn == color else 1
            evals.append({"lines": self._lines(b, mpv), "terminal": False})

        def cp_for_player(info: dict) -> int:
            return info["score"].pov(color).score(mate_score=MATE_CP)

        records: list[MoveRecord] = []
        for i, node in enumerate(nodes):
            before = boards[i]
            if before.turn != color:
                continue
            lines = evals[i]["lines"]
            best_info = lines[0]
            best_move = best_info["pv"][0]
            played = node.move
            cp_before = cp_for_player(best_info)
            after_info = evals[i + 1]["lines"][0]
            cp_after = cp_for_player(after_info)
            if played == best_move:
                cp_after = cp_before
            cp_after = min(cp_after, cp_before)
            cp_loss = max(0, cp_before - cp_after)
            wp_before, wp_after = win_percent(cp_before), win_percent(cp_after)
            wp_loss = max(0.0, wp_before - wp_after)

            acceptable = [best_move.uci()]
            for info in lines[1:]:
                if info.get("pv") and wp_before - win_percent(cp_for_player(info)) <= ACCEPTABLE_MARGIN:
                    acceptable.append(info["pv"][0].uci())

            best_line = _san_line(before, best_info["pv"][:6])
            after_board = boards[i + 1]
            reply_pv = after_info.get("pv", [])
            refutation = _san_line(after_board, reply_pv[:5])

            clock = node.clock()
            phase = game_phase(before)
            severity = severity_of(wp_loss)
            themes: list[str] = []
            if severity != "ok":
                themes = detect_themes(
                    before=before, played=played, best=best_move, best_pv=best_info["pv"],
                    reply_pv=reply_pv, cp_before=cp_before, cp_after=cp_after,
                    wp_before=wp_before, wp_after=wp_after, phase=phase,
                    clock_s=clock, base_s=base,
                )
            records.append(MoveRecord(
                ply=i + 1, move_number=before.fullmove_number, fen=before.fen(),
                color="white" if color == chess.WHITE else "black",
                played_uci=played.uci(), played_san=before.san(played),
                best_uci=best_move.uci(), best_san=before.san(best_move),
                acceptable=acceptable, best_line=best_line, refutation=refutation,
                cp_before=cp_before, cp_after=cp_after, cp_loss=cp_loss,
                wp_before=round(wp_before, 1), wp_after=round(wp_after, 1), wp_loss=round(wp_loss, 1),
                severity=severity, phase=phase, themes=themes, clock_s=clock,
            ))
        return records


def _san_line(board: chess.Board, pv: list[chess.Move]) -> list[str]:
    b = board.copy()
    out = []
    for mv in pv:
        if mv not in b.legal_moves:
            break
        out.append(b.san(mv))
        b.push(mv)
    return out
