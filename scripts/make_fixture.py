"""Generate a small, deterministic set of fake chess.com games for tests and demos.

The "student" plays against a weak engine setting and sometimes picks a random move,
which produces realistic hung pieces and missed tactics. Output is a chess.com-shaped
monthly archive JSON. Usage: python scripts/make_fixture.py OUT.json [--games 12]
"""
import argparse
import datetime as dt
import json
import random

import chess
import chess.engine
import chess.pgn

STOCKFISH = "/usr/games/stockfish"


def play(engine, student_white: bool, rng: random.Random, i: int, blunder_rate: float):
    board = chess.Board()
    game = chess.pgn.Game()
    clocks = {True: 600.0, False: 600.0}
    node = game
    while not board.is_game_over(claim_draw=True) and board.ply() < 160:
        student_turn = board.turn == student_white
        if student_turn and rng.random() < blunder_rate:
            move = rng.choice(list(board.legal_moves))
        else:
            move = engine.play(board, chess.engine.Limit(depth=3 if student_turn else 5)).move
        spend = rng.uniform(1, 9) if board.ply() > 20 else rng.uniform(0.5, 4)
        if student_turn and board.fullmove_number > 28:
            spend = rng.uniform(8, 20)  # the student runs low on time late in the game
        clocks[board.turn] = max(2.0, clocks[board.turn] - spend)
        node = node.add_variation(move)
        node.set_clock(clocks[board.turn])
        board.push(move)
    return game, board


def fmt_clk(s):
    return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:04.1f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--games", type=int, default=12)
    ap.add_argument("--user", default="fixture_student")
    args = ap.parse_args()
    rng = random.Random(7)
    engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH)
    items = []
    base = dt.datetime(2026, 11, 1, 12, 0, tzinfo=dt.timezone.utc)
    for i in range(args.games):
        white = i % 2 == 0
        game, board = play(engine, white, rng, i, blunder_rate=0.07)
        end = base + dt.timedelta(days=i * 2)
        res = board.result(claim_draw=True)
        game.headers.update({
            "Event": "Live Chess", "Site": "Chess.com", "Date": end.strftime("%Y.%m.%d"),
            "White": args.user if white else f"opp{i}", "Black": f"opp{i}" if white else args.user,
            "Result": res, "TimeControl": "600", "ECO": "C20",
            "ECOUrl": "https://www.chess.com/openings/Kings-Pawn-Opening-1...e5",
        })
        exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=True)
        pgn = game.accept(exporter)
        won = (res == "1-0") == white and res != "1/2-1/2"
        draw = res == "1/2-1/2"
        me = "win" if won else "agreed" if draw else "resigned"
        opp = "resigned" if won else "agreed" if draw else "win"
        items.append({
            "url": f"https://www.chess.com/game/live/{9000 + i}", "uuid": f"fixture-{i}", "pgn": pgn,
            "time_control": "600", "end_time": int(end.timestamp()), "rated": True, "time_class": "rapid",
            "rules": "chess",
            "white": {"username": args.user if white else f"opp{i}", "rating": 1100, "result": me if white else opp},
            "black": {"username": f"opp{i}" if white else args.user, "rating": 1150, "result": opp if white else me},
        })
    engine.quit()
    json.dump({"games": items}, open(args.out, "w"), indent=1)
    print(f"wrote {len(items)} games to {args.out}")


if __name__ == "__main__":
    main()
