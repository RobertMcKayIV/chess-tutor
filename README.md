# Tutor Loop

An open-source chess tutor that learns from a player's whole game history, not one game at a time.

Tutor Loop pulls a player's recent chess.com games, runs them through Stockfish, and finds the mistakes that keep coming back. It turns those mistakes into drills built from the player's own positions, and writes feedback the way a human tutor would. Every time you sync, it picks up only the new games and updates the picture. Drills the student has mastered fade out, and new weak spots move up.

Tools like ChessGPT and Knightly Chess review single games. Tutor Loop works across the whole history, and it is built so a coach can use it with a roster of students.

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
export TUTORLOOP_CONTACT="you@example.com"   # chess.com asks API clients to identify themselves
export ANTHROPIC_API_KEY=...                  # optional
tutorloop serve                               # http://127.0.0.1:8000
```

Add a chess.com username in the browser and press Sync. To run the loop from cron instead:

```bash
tutorloop sync                # everyone on the roster
tutorloop sync some_username  # one player, added to the roster if new
```

## Using it with students

1. Add each student's chess.com username and sync.
2. Open a student to see their weaknesses, trend and feedback.
3. Press "Assign drills on this" next to a weakness, or "Assign drills" for their biggest one. Write a note if you like.
4. Send the link. Students open it, play the positions on the board, and get an explanation after each answer.
5. Open Results to see who finished what, and which drills took several tries.

If you host this on a network other than your own machine, set `TUTORLOOP_COACH_TOKEN`. Coach and roster routes then require the token, while assignment links stay open to anyone who has the link.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `TUTORLOOP_DB` | `tutorloop.db` | SQLite file |
| `STOCKFISH_PATH` | auto-detected | Engine binary |
| `TUTORLOOP_DEPTH` | `14` | Engine depth per position |
| `TUTORLOOP_WORKERS` | up to 4 | Parallel engine processes |
| `TUTORLOOP_CONTACT` | none | Contact detail added to the User-Agent sent to chess.com |
| `TUTORLOOP_COACH_TOKEN` | none | Protects coach routes |
| `ANTHROPIC_API_KEY` | none | Enables LLM-written feedback |
| `TUTORLOOP_MODEL` | `claude-sonnet-5-5` | Model for feedback |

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
- Engine depth 14 is fast but not perfect. Raise `TUTORLOOP_DEPTH` for stronger analysis.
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
