# Chess Tutor

An open-source chess tutor that learns from a player's whole game history, not one game at a time.

Chess Tutor pulls a player's recent chess.com games, runs them through Stockfish, and finds the mistakes that keep coming back. It turns those mistakes into drills built from the player's own positions, and writes feedback the way a human tutor would. Every time you sync, it picks up only the new games and updates the picture. Drills the student has mastered fade out, and new weak spots move up.

Tools like ChessGPT and Knightly Chess review single games. Chess Tutor works across the whole history, and it is built so a coach can use it with a roster of students.

![Student profile](docs/student.png)

## What it does

- **Pulls games** from chess.com's free Published-Data API (monthly PGN archives, no key). The first sync takes the last 100 games. Later syncs take only what is new.
- **Analyses every move** with Stockfish: win-chance lost, severity (inaccuracy, mistake, blunder), best move, and the line the opponent could have played.
- **Names the kind of mistake**: leaving a piece en prise, ignoring a threat, removing a defender, missing a fork or a forced mate, allowing back-rank mate, blowing a winning position, time pressure, endgame technique, opening errors.
- **Ranks recurring weaknesses** by how much win chance they cost across games, with examples, a trend, and the habit that fixes each one.
- **Builds drills** from the student's own mistakes. A drill accepts the engine's best move and any move nearly as good. Spaced repetition brings missed drills back sooner.
- **Writes tutor-style feedback.** With an Anthropic API key, an LLM writes the note from structured analysis data. Without one, a template writes it, so the app works offline.
- **Supports coaches.** Keep a roster, see each student's top weakness and trend, assign a drill set by theme, and send the student a link. The student needs no account. The coach sees progress and first-try accuracy per drill.

![Student working an assignment](docs/drill.png)

## Quick start

You need Python 3.11 or newer and a Stockfish binary (`apt install stockfish`, `brew install stockfish`, or set `STOCKFISH_PATH`).

```bash
pip install -e ".[llm]"
export CHESS_TUTOR_CONTACT="you@example.com"   # chess.com asks API clients to identify themselves
export ANTHROPIC_API_KEY=...                  # optional
chess-tutor serve                               # http://127.0.0.1:8000
```

Add a chess.com username in the browser and press Sync. To run the loop from cron instead:

```bash
chess-tutor sync                # everyone on the local roster
chess-tutor sync some_username  # one player, added to the roster if new
```

## Using it with students

1. Add each student's chess.com username and sync.
2. Open a student to see their weaknesses, trend and feedback.
3. Press "Assign drills on this" next to a weakness, or "Assign drills" for their biggest one. Write a note if you like.
4. Send the link. Students open it, play the positions on the board, and get an explanation after each answer.
5. Open Results to see who finished what, and which drills took several tries.

## Accounts and hosting

On your own machine (`chess-tutor serve`) there is no sign-in. On any public address the app requires one, and each coach sees only their own students. Coaches sign in with Google, GitHub, or an emailed link. Students never sign in; they open the assignment link.

Each coach's data lives in its own database file under `CHESS_TUTOR_DATA`, so one coach's queries cannot reach another's data. Deleting an account deletes that file, and the Account page offers a full JSON export.

To run it for others, set these:

- `CHESS_TUTOR_BASE_URL`: the public address, for example `https://your-app.fly.dev`.
- `CHESS_TUTOR_ALLOWED_EMAILS`: optional. A comma-separated invite list. Leave it empty to let anyone sign up.
- Email links: set `CHESS_TUTOR_SMTP_HOST`, `CHESS_TUTOR_SMTP_PORT`, `CHESS_TUTOR_SMTP_USER`, `CHESS_TUTOR_SMTP_PASSWORD` and `CHESS_TUTOR_MAIL_FROM` (optionally `CHESS_TUTOR_MAIL_REPLY_TO`, so replies go to a different inbox) for any email service that offers SMTP. With none of these set, sign-in links are printed in the server log, which works for a single operator testing.
- Google: create an OAuth client at the Google Cloud console and set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. The redirect URI is `<base url>/auth/google/callback`.
- GitHub: create an OAuth app in GitHub's developer settings and set `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`. The callback URL is `<base url>/auth/github/callback`.

Google and GitHub buttons appear only when their settings are present. The same email address always maps to the same account, whichever way the coach signs in.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `CHESS_TUTOR_DATA` | `chess-tutor-data` | Folder for account and per-coach databases |
| `STOCKFISH_PATH` | auto-detected | Engine binary |
| `CHESS_TUTOR_DEPTH` | `14` | Engine depth per position |
| `CHESS_TUTOR_WORKERS` | up to 4 | Parallel engine processes |
| `CHESS_TUTOR_CONTACT` | none | Contact detail added to the User-Agent sent to chess.com |
| `CHESS_TUTOR_BASE_URL` | `http://127.0.0.1:8000` | Public address, used in sign-in links |
| `CHESS_TUTOR_ALLOWED_EMAILS` | empty | Invite list; empty allows anyone |
| `CHESS_TUTOR_LLM_MONTHLY_CALLS` | 100 | AI explanations per coach per month on the shared key. Coaches who add their own Anthropic key have no limit |
| `CHESS_TUTOR_SECRET_KEY` | generated | Encrypts coaches' stored API keys. On Fly, set it as a secret so it does not sit on the same volume as the data |
| `CHESS_TUTOR_OPERATOR_NAME` | placeholder | Who runs the site, shown in the privacy policy and terms |
| `CHESS_TUTOR_PRIVACY_EMAIL` | none | Contact address for privacy requests, shown in the policy |
| `CHESS_TUTOR_GOVERNING_LAW` | none | Optional governing-law line in the terms |
| `CHESS_TUTOR_REQUIRE_LOGIN` | auto | Sign-in is on for public addresses, off for local use |
| `ANTHROPIC_API_KEY` | none | Enables LLM-written feedback |
| `CHESS_TUTOR_MODEL` | `claude-sonnet-5-5` | Model for feedback |

## Privacy and AI allowance

Each coach accepts the terms once and confirms they have permission from students, or from parents or guardians for students under 18. The site serves `/privacy` and `/terms`, coaches can download or delete all their data from the Account page, and the AI only receives move data, never usernames or raw PGN. Coaches can add their own Anthropic key (stored encrypted, never shown again). The policy text is a starting point and not legal advice, so have a lawyer review it before you invite the public.

## How it works

```
chess.com archives -> games -> Stockfish per move -> mistakes + themes
        ^                                                |
        |                                    patterns, drills, feedback
        +---------------- sync again <-------------------+
```

- `chesscom.py` reads the archives newest first and stops at the game limit or the last sync.
- `engine.py` evaluates each position once (three lines where the player is to move), then scores each move by win-chance drop.
- `themes.py` labels each flagged move. Add a theme there and it shows up in patterns, drills and assignments.
- `patterns.py` ranks weaknesses and computes trend. `drills.py` creates and schedules drills. `feedback.py` writes the notes. `coach.py` handles the roster and assignments.

The LLM only receives structured data (moves, counts, theme names), never raw PGN text or comments. Anything it returns is shown as plain text.

## Limits to know about

- Theme labels are heuristics on top of engine output. They are right often, and wrong sometimes. A "positional misjudgment" label means no tactical cause was found.
- Engine depth 14 is fast but not perfect. Raise `CHESS_TUTOR_DEPTH` for stronger analysis.
- Drills come only from the student's own mistakes. A student with few games has few drills.
- Accuracy here is the average win chance kept per move. It is not chess.com's accuracy score.

## Roadmap

- Lichess import through its open API.
- Extra practice positions from the Lichess puzzle database (CC0), matched to each student's weak themes.
- Opening repertoire view with the exact move where a student leaves theory.
- Weekly digest for coaches.

## Development

```bash
pip install -e ".[dev]"
pytest
python scripts/make_fixture.py tests/fixtures/archive_2026_11.json   # regenerate fake games
```

Tests run against a mocked chess.com and a real Stockfish. See `CONTRIBUTING.md`.

## License

GPL-3.0-or-later. See `LICENSE`. This matches python-chess, the library the app is built on, which is also GPL-3.0-or-later. Stockfish is GPL-3.0 too and runs as a separate process; install it yourself.

Contributors sign a short CLA (see `CLA.md`) the first time they open a pull request. It lets the project owner relicense the code later, for example to offer a commercial license. A bot on the pull request walks you through it.
