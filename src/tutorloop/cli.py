"""Command line: run the web app, or run one turn of the loop from cron."""
from __future__ import annotations

import argparse
import sys

from .chesscom import ChessComClient, ChessComError
from .config import Settings
from .db import Store
from .feedback import make_llm
from .sync import sync_student


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tutorloop", description="Chess tutor that learns from your whole game history.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve = sub.add_parser("serve", help="start the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    sync = sub.add_parser("sync", help="fetch, analyse and update drills for one or more students")
    sync.add_argument("usernames", nargs="*", help="chess.com usernames (default: everyone on the roster)")
    sync.add_argument("--limit", type=int, default=100, help="games to pull on a first sync")
    sync.add_argument("--depth", type=int, help="engine depth (default 14)")

    args = parser.parse_args(argv)
    settings = Settings()

    if args.cmd == "serve":
        import uvicorn
        from .server import create_app
        if args.host not in ("127.0.0.1", "localhost", "::1") and not settings.coach_token:
            print("Refusing to listen on a public address without TUTORLOOP_COACH_TOKEN set.\n"
                  "Anyone who reaches this server could read every student's data. Set a token, "
                  "or use --host 127.0.0.1.", file=sys.stderr)
            return 2
        uvicorn.run(create_app(settings), host=args.host, port=args.port)
        return 0

    if args.depth:
        settings.depth = args.depth
    store = Store(settings.db_path)
    names = args.usernames or [r["username"] for r in store.query("SELECT username FROM students")]
    if not names:
        print("No students yet. Pass a chess.com username: tutorloop sync <username>", file=sys.stderr)
        return 1
    client, llm = ChessComClient(contact=settings.contact), make_llm(settings)
    status = 0
    for name in names:
        print(f"== {name}")
        try:
            res = sync_student(store, name, settings, client, llm, limit=args.limit, progress=lambda m: print("  " + m))
        except (ChessComError, RuntimeError) as exc:
            print(f"  failed: {exc}", file=sys.stderr)
            status = 1
            continue
        print(f"  {res['new_games']} new games, {res['analysed']} analysed")
        if res["report"]:
            print("\n" + res["report"] + "\n")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
