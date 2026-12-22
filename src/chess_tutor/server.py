"""FastAPI app: JSON API plus a no-build static UI."""
from __future__ import annotations

import json
import threading
import uuid
from importlib import resources

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import coach, drills
from .accounts import AccountStore, StoreRegistry
from .auth import COOKIE, Mailer, build_router, make_current_coach, make_mailer
from .chesscom import ChessComClient, ChessComError, PlayerNotFound
from .config import Settings
from .db import Store
from .keybox import KeyBox
from .legal import TERMS_VERSION, render_privacy, render_terms
from .feedback import LLM, AnthropicLLM, LimitedLLM, explain_drill, generate_report, latest_report, make_llm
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


class DeleteAccountIn(BaseModel):
    confirm_email: str


class TermsIn(BaseModel):
    agree_terms: bool = False
    have_permission: bool = False


class KeyIn(BaseModel):
    provider: str = "anthropic"
    api_key: str


EXPORT_TABLES = ["students", "games", "moves", "drills", "attempts", "assignments", "assignment_drills",
                 "reports", "explanations"]


def create_app(settings: Settings | None = None, accounts: AccountStore | None = None,
               registry: StoreRegistry | None = None, client: ChessComClient | None = None,
               llm: LLM | None = None, mailer: Mailer | None = None,
               oauth_http: httpx.Client | None = None, keybox: KeyBox | None = None) -> FastAPI:
    settings = settings or Settings()
    accounts = accounts or AccountStore(f"{settings.data_dir}/accounts.db")
    registry = registry or StoreRegistry(settings.data_dir)
    client = client or ChessComClient(contact=settings.contact)
    llm = llm if llm is not None else make_llm(settings)
    mailer = mailer or make_mailer(settings)
    keybox = keybox or KeyBox.load(settings)
    app = FastAPI(title="Chess Tutor")
    jobs: dict[str, dict] = {}
    busy: set[tuple[int, str]] = set()

    current_coach = make_current_coach(settings, accounts)
    app.include_router(build_router(settings, accounts, mailer, oauth_http or httpx.Client(timeout=15), current_coach))

    def accepted_coach(c: dict = Depends(current_coach)) -> dict:
        """A signed-in coach who has accepted the current terms. Export and deletion skip this check on purpose."""
        if settings.require_login is not False and c.get("terms_version") != TERMS_VERSION:
            raise HTTPException(403, "terms_required")
        return c

    def coach_store(c: dict = Depends(accepted_coach)) -> Store:
        return registry.get(c["id"])

    def llm_for(c: dict) -> LLM | None:
        """The coach's own key if they added one (no cap), else the shared key with a monthly cap."""
        row = accounts.get_key(c["id"])
        if row:
            plain = keybox.decrypt(row["key_enc"])
            if plain:
                try:
                    return AnthropicLLM(plain, settings.model)
                except ImportError:
                    return None
        return LimitedLLM(llm, accounts, c["id"], settings.llm_monthly_calls) if llm else None

    @app.get("/api/health")
    def health():
        return {"ok": True, "engine": bool(settings.stockfish_path), "llm": llm is not None}

    # ---- roster ----
    @app.get("/api/students")
    def students(store: Store = Depends(coach_store)):
        return coach.roster(store)

    @app.post("/api/students")
    def add_student(body: StudentIn, store: Store = Depends(coach_store)):
        name = body.username.strip()
        if not name or not name.replace("_", "").replace("-", "").isalnum():
            raise HTTPException(400, "Enter a chess.com username")
        coach.add_student(store, name)
        return {"username": name}

    @app.delete("/api/students/{username}")
    def remove_student(username: str, store: Store = Depends(coach_store)):
        coach.remove_student(store, username)
        return {"ok": True}

    @app.put("/api/students/{username}/note")
    def set_note(username: str, body: NoteIn, store: Store = Depends(coach_store)):
        store.execute("UPDATE students SET coach_note=? WHERE username=?", (body.note, username))
        return {"ok": True}

    # ---- sync loop (runs in the background; poll the job) ----
    @app.post("/api/students/{username}/sync")
    def start_sync(username: str, body: SyncIn | None = None, c: dict = Depends(accepted_coach)):
        store = registry.get(c["id"])
        key = (c["id"], username)
        if key in busy:
            raise HTTPException(409, "A sync is already running for this student")
        job_id = uuid.uuid4().hex[:10]
        jobs[job_id] = {"coach_id": c["id"], "status": "running", "messages": [], "result": None, "error": None}
        busy.add(key)

        def run():
            try:
                jobs[job_id]["result"] = sync_student(
                    store, username, settings, client, llm_for(c), limit=(body.limit if body else 100),
                    progress=lambda m: jobs[job_id]["messages"].append(m))
                jobs[job_id]["status"] = "done"
            except PlayerNotFound as exc:
                jobs[job_id].update(status="error", error=str(exc))
            except ChessComError as exc:
                jobs[job_id].update(status="error", error=f"Could not reach chess.com: {exc}")
            except Exception as exc:  # surface anything else to the UI instead of dying silently
                jobs[job_id].update(status="error", error=str(exc))
            finally:
                busy.discard(key)

        threading.Thread(target=run, daemon=True).start()
        return {"job": job_id}

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str, c: dict = Depends(accepted_coach)):
        j = jobs.get(job_id)
        if not j or j["coach_id"] != c["id"]:
            raise HTTPException(404, "Unknown job")
        return {k: v for k, v in j.items() if k != "coach_id"}

    # ---- profile, feedback, practice ----
    @app.get("/api/students/{username}/profile")
    def student_profile(username: str, store: Store = Depends(coach_store)):
        row = store.one("SELECT * FROM students WHERE username=?", (username,))
        if not row:
            raise HTTPException(404, "Unknown student")
        rep = latest_report(store, username)
        return {"student": row, "profile": profile(store, username), "drills": drills.counts(store, username),
                "report": {"body": rep["body"], "source": rep["source"], "ts": rep["ts"]} if rep else None,
                "assignments": coach.list_assignments(store, username)}

    @app.post("/api/students/{username}/report")
    def refresh_report(username: str, c: dict = Depends(accepted_coach)):
        return generate_report(registry.get(c["id"]), username, llm_for(c))

    @app.get("/api/practice/{username}/next")
    def practice_next(username: str, theme: str | None = None, store: Store = Depends(coach_store)):
        d = drills.next_drill(store, username, theme)
        return {"drill": d, "counts": drills.counts(store, username)}

    @app.post("/api/practice/{username}/drills/{drill_id}")
    def practice_attempt(username: str, drill_id: int, body: AttemptIn, c: dict = Depends(accepted_coach)):
        store = registry.get(c["id"])
        owner = store.one("SELECT username FROM drills WHERE id=?", (drill_id,))
        if not owner or owner["username"] != username:
            raise HTTPException(404, "Unknown drill")
        return _attempt(store, drill_id, body.move, None, c)

    # ---- assignments (coach side) ----
    @app.post("/api/students/{username}/assignments")
    def new_assignment(username: str, body: AssignmentIn, c: dict = Depends(accepted_coach)):
        store = registry.get(c["id"])
        try:
            # The coach id travels inside the token so a student's link finds the right database.
            token = coach.create_assignment(store, username, body.title, body.note, body.theme, body.count,
                                            body.drill_ids, body.due_ts, token_prefix=f"{c['id']}.")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return {"token": token, "path": f"/#/a/{token}"}

    @app.get("/api/assignments/{token}/results")
    def assignment_results(token: str, c: dict = Depends(accepted_coach)):
        if not token.startswith(f"{c['id']}."):
            raise HTTPException(404, "Unknown assignment")
        r = coach.results(registry.get(c["id"]), token)
        if not r:
            raise HTTPException(404, "Unknown assignment")
        return r

    # ---- assignments (student side: the unguessable link is the credential) ----
    def owner_of(token: str) -> tuple[dict, Store]:
        cid, _, _ = token.partition(".")
        owner = accounts.get_coach(int(cid)) if cid.isdigit() else None
        if not owner:
            raise HTTPException(404, "Unknown assignment")
        return owner, registry.get(owner["id"])

    @app.get("/api/a/{token}")
    def assignment(token: str):
        v = coach.student_view(owner_of(token)[1], token)
        if not v:
            raise HTTPException(404, "Unknown assignment")
        return v

    @app.post("/api/a/{token}/drills/{drill_id}")
    def assignment_attempt(token: str, drill_id: int, body: AttemptIn):
        owner, store = owner_of(token)
        if not coach.drill_in_assignment(store, token, drill_id):
            raise HTTPException(404, "Unknown drill")
        return _attempt(store, drill_id, body.move, token, owner)  # the coach's allowance or key pays for explanations

    def _attempt(store: Store, drill_id: int, move: str, token: str | None, owner: dict) -> dict:
        try:
            result = drills.grade(store, drill_id, move, token)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        result["explanation"] = explain_drill(store, drill_id, llm_for(owner))["body"]
        if token:
            result["progress"] = coach._progress(store, token)
        return result

    # ---- terms, AI allowance and keys ----
    @app.post("/api/me/accept-terms")
    def accept_terms(body: TermsIn, c: dict = Depends(current_coach)):
        if not (body.agree_terms and body.have_permission):
            raise HTTPException(400, "Please tick both boxes to continue")
        accounts.accept_terms(c["id"], TERMS_VERSION)
        return {"ok": True}

    def ai_status(c: dict) -> dict:
        row = accounts.get_key(c["id"])
        return {"available": bool(llm) or bool(row), "own_key": bool(row), "provider": row["provider"] if row else None,
                "last4": row["last4"] if row else None, "used": accounts.llm_calls(c["id"]),
                "limit": settings.llm_monthly_calls, "operator_key": bool(llm)}

    @app.get("/api/me/ai")
    def get_ai(c: dict = Depends(accepted_coach)):
        return ai_status(c)

    @app.put("/api/me/ai")
    def set_ai(body: KeyIn, c: dict = Depends(accepted_coach)):
        key = body.api_key.strip()
        if body.provider != "anthropic":
            raise HTTPException(400, "Only Anthropic keys are supported right now")
        if not key.startswith("sk-ant-") or len(key) < 20 or len(key) > 400 or any(ch.isspace() for ch in key):
            raise HTTPException(400, "That does not look like an Anthropic API key (it starts with sk-ant-)")
        accounts.set_key(c["id"], body.provider, keybox.encrypt(key), key[-4:])
        return ai_status(c)

    @app.delete("/api/me/ai")
    def remove_ai_key(c: dict = Depends(accepted_coach)):
        accounts.delete_key(c["id"])
        return ai_status(c)

    @app.get("/privacy")
    def privacy():
        return HTMLResponse(render_privacy(settings))

    @app.get("/terms")
    def terms():
        return HTMLResponse(render_terms(settings))

    # ---- your data: export and delete ----
    @app.get("/api/me/export")
    def export_data(c: dict = Depends(current_coach)):
        store = registry.get(c["id"])
        data = {"account": {"email": c["email"], "name": c["name"], "created_ts": c["created_ts"]},
                **{t: store.query(f"SELECT * FROM {t}") for t in EXPORT_TABLES}}
        return Response(json.dumps(data, indent=1), media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="chess-tutor-export.json"'})

    @app.delete("/api/me")
    def delete_account(body: DeleteAccountIn, request: Request, response: Response, c: dict = Depends(current_coach)):
        if body.confirm_email.strip().lower() != c["email"]:
            raise HTTPException(400, "Type your account email to confirm deletion")
        registry.delete(c["id"])
        accounts.delete_coach(c["id"])
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.middleware("http")
    async def no_stale_ui(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"  # browsers recheck, so a new deploy shows up at once
        return response

    static = resources.files("chess_tutor") / "static"

    @app.get("/")
    def index():
        return FileResponse(str(static / "index.html"))

    app.mount("/static", StaticFiles(directory=str(static)), name="static")
    return app
