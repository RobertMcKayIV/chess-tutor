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
    parser = argparse.ArgumentParser(prog="chess-tutor", description="Chess tutor that learns from your whole game history.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve = sub.add_parser("serve", help="start the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    sync = sub.add_parser("sync", help="fetch, analyse and update drills for one or more students")
    sync.add_argument("usernames", nargs="*", help="chess.com usernames (default: everyone on the roster)")
    sync.add_argument("--limit", type=int, default=100, help="games to pull on a first sync")
    sync.add_argument("--depth", type=int, help="engine depth (default 14)")

    sync.add_argument("--coach", default=None, help="email of the coach account that owns these students")

    args = parser.parse_args(argv)
    settings = Settings()

    if args.cmd == "serve":
        import uvicorn
        from .server import create_app
        local = args.host in ("127.0.0.1", "localhost", "::1")
        if settings.require_login is None:
            settings.require_login = not local  # a public address always needs sign-in
        if not local and settings.require_login is False:
            print("Refusing to serve a public address with sign-in turned off.", file=sys.stderr)
            return 2
        if settings.require_login and not (settings.smtp_host or settings.google_client_id or settings.github_client_id):
            print("Note: no email or OAuth settings found. Sign-in links will be printed in this log.", file=sys.stderr)
        uvicorn.run(create_app(settings), host=args.host, port=args.port)
        return 0

    from .accounts import AccountStore, StoreRegistry
    if args.depth:
        settings.depth = args.depth
    accounts = AccountStore(f"{settings.data_dir}/accounts.db")
    who = accounts.find_or_create_coach(args.coach) if args.coach else accounts.local_coach()
    if not who:
        print("That is not a valid email address.", file=sys.stderr)
        return 1
    store = StoreRegistry(settings.data_dir).get(who["id"])
    names = args.usernames or [r["username"] for r in store.query("SELECT username FROM students")]
    if not names:
        print("No students yet. Pass a chess.com username: chess-tutor sync <username>", file=sys.stderr)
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
