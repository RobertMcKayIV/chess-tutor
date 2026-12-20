"""FastAPI app: JSON API plus a no-build static UI."""
from __future__ import annotations

import threading
import uuid
from importlib import resources

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import coach, drills
from .chesscom import ChessComClient, ChessComError, PlayerNotFound
from .config import Settings
from .db import Store
from .feedback import LLM, explain_drill, generate_report, latest_report, make_llm
from .patterns import profile
from .sync import sync_student


class StudentIn(BaseModel):
    username: str


class SyncIn(BaseModel):
    limit: int = 100


class AssignmentIn(BaseModel):
    title: str = ""
    note: str = ""
    theme: str | None = None
    count: int = 5
    drill_ids: list[int] | None = None
    due_ts: int | None = None


class NoteIn(BaseModel):
    note: str


class AttemptIn(BaseModel):
    move: str


def create_app(settings: Settings | None = None, store: Store | None = None,
               client: ChessComClient | None = None, llm: LLM | None = None) -> FastAPI:
    settings = settings or Settings()
    store = store or Store(settings.db_path)
    client = client or ChessComClient(contact=settings.contact)
    llm = llm if llm is not None else make_llm(settings)
    app = FastAPI(title="Tutor Loop")
    jobs: dict[str, dict] = {}
    busy: set[str] = set()

    def require_coach(authorization: str | None = Header(default=None), x_coach_token: str | None = Header(default=None)):
        if not settings.coach_token:
            return
        supplied = x_coach_token or (authorization or "").removeprefix("Bearer ").strip()
        if supplied != settings.coach_token:
            raise HTTPException(401, "Coach token required")

    coach_only = [Depends(require_coach)]

    @app.get("/api/health")
    def health():
        return {"ok": True, "engine": bool(settings.stockfish_path), "llm": llm is not None,
                "auth_required": bool(settings.coach_token)}

    # ---- roster ----
    @app.get("/api/students", dependencies=coach_only)
    def students():
        return coach.roster(store)

    @app.post("/api/students", dependencies=coach_only)
    def add_student(body: StudentIn):
        name = body.username.strip()
        if not name or not name.replace("_", "").replace("-", "").isalnum():
            raise HTTPException(400, "Enter a chess.com username")
        coach.add_student(store, name)
        return {"username": name}

    @app.delete("/api/students/{username}", dependencies=coach_only)
    def remove_student(username: str):
        coach.remove_student(store, username)
        return {"ok": True}

    @app.put("/api/students/{username}/note", dependencies=coach_only)
    def set_note(username: str, body: NoteIn):
        store.execute("UPDATE students SET coach_note=? WHERE username=?", (body.note, username))
        return {"ok": True}

    # ---- sync loop (runs in the background; poll the job) ----
    @app.post("/api/students/{username}/sync", dependencies=coach_only)
    def start_sync(username: str, body: SyncIn | None = None):
        if username in busy:
            raise HTTPException(409, "A sync is already running for this student")
        job_id = uuid.uuid4().hex[:10]
        jobs[job_id] = {"status": "running", "messages": [], "result": None, "error": None}
        busy.add(username)

        def run():
            try:
                jobs[job_id]["result"] = sync_student(
                    store, username, settings, client, llm, limit=(body.limit if body else 100),
                    progress=lambda m: jobs[job_id]["messages"].append(m))
                jobs[job_id]["status"] = "done"
            except PlayerNotFound as exc:
                jobs[job_id].update(status="error", error=str(exc))
            except ChessComError as exc:
                jobs[job_id].update(status="error", error=f"Could not reach chess.com: {exc}")
            except Exception as exc:  # surface anything else to the UI instead of dying silently
                jobs[job_id].update(status="error", error=str(exc))
            finally:
                busy.discard(username)

        threading.Thread(target=run, daemon=True).start()
        return {"job": job_id}

    @app.get("/api/jobs/{job_id}", dependencies=coach_only)
    def job(job_id: str):
        if job_id not in jobs:
            raise HTTPException(404, "Unknown job")
        return jobs[job_id]

    # ---- profile, feedback, practice ----
    @app.get("/api/students/{username}/profile", dependencies=coach_only)
    def student_profile(username: str):
        row = store.one("SELECT * FROM students WHERE username=?", (username,))
        if not row:
            raise HTTPException(404, "Unknown student")
        rep = latest_report(store, username)
        return {"student": row, "profile": profile(store, username), "drills": drills.counts(store, username),
                "report": {"body": rep["body"], "source": rep["source"], "ts": rep["ts"]} if rep else None,
                "assignments": coach.list_assignments(store, username)}

    @app.post("/api/students/{username}/report", dependencies=coach_only)
    def refresh_report(username: str):
        return generate_report(store, username, llm)

    @app.get("/api/practice/{username}/next", dependencies=coach_only)
    def practice_next(username: str, theme: str | None = None):
        d = drills.next_drill(store, username, theme)
        return {"drill": d, "counts": drills.counts(store, username)}

    @app.post("/api/practice/{username}/drills/{drill_id}", dependencies=coach_only)
    def practice_attempt(username: str, drill_id: int, body: AttemptIn):
        owner = store.one("SELECT username FROM drills WHERE id=?", (drill_id,))
        if not owner or owner["username"] != username:
            raise HTTPException(404, "Unknown drill")
        return _attempt(drill_id, body.move, None)

    # ---- assignments (coach side) ----
    @app.post("/api/students/{username}/assignments", dependencies=coach_only)
    def new_assignment(username: str, body: AssignmentIn):
        try:
            token = coach.create_assignment(store, username, body.title, body.note, body.theme, body.count,
                                            body.drill_ids, body.due_ts)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"token": token, "path": f"/#/a/{token}"}

    @app.get("/api/assignments/{token}/results", dependencies=coach_only)
    def assignment_results(token: str):
        r = coach.results(store, token)
        if not r:
            raise HTTPException(404, "Unknown assignment")
        return r

    # ---- assignments (student side: the unguessable link is the credential) ----
    @app.get("/api/a/{token}")
    def assignment(token: str):
        v = coach.student_view(store, token)
        if not v:
            raise HTTPException(404, "Unknown assignment")
        return v

    @app.post("/api/a/{token}/drills/{drill_id}")
    def assignment_attempt(token: str, drill_id: int, body: AttemptIn):
        if not coach.drill_in_assignment(store, token, drill_id):
            raise HTTPException(404, "Unknown drill")
        return _attempt(drill_id, body.move, token)

    def _attempt(drill_id: int, move: str, token: str | None) -> dict:
        try:
            result = drills.grade(store, drill_id, move, token)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        result["explanation"] = explain_drill(store, drill_id, llm)["body"]
        if token:
            result["progress"] = coach._progress(store, token)
        return result

    static = resources.files("tutorloop") / "static"

    @app.get("/")
    def index():
        return FileResponse(str(static / "index.html"))

    app.mount("/static", StaticFiles(directory=str(static)), name="static")
    return app
