# Contributing

Issues and pull requests are welcome.

- Your first pull request will ask you to sign the CLA by replying to a bot comment. Read `CLA.md` first. One signature covers all future contributions.
- Run `pytest` before you open a pull request. CI installs Stockfish and runs the same tests.
- New mistake themes belong in `src/chess_tutor/themes.py`. Add the label, meaning and habit to `THEMES`, detect it in `detect_themes`, and add a test with a concrete position.
- Keep the chess.com client polite: serial requests, a clear User-Agent, backoff on 429.
- Keep the browser code free of build tools. Insert data with `textContent`, never `innerHTML`.
- Do not send raw PGN text or user-written comments to an LLM. Send structured data.
