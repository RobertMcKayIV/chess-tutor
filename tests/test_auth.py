import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import USER, build_app, mock_chesscom
from chess_tutor.accounts import AccountStore, normalize_email
from chess_tutor.chesscom import ChessComClient


class Outbox:
    """Stands in for the email service and remembers what was sent."""
    def __init__(self):
        self.sent = []

    def __call__(self, to, subject, body):
        self.sent.append((to, body))

    def token_for(self, to):
        mails = [b for t, b in self.sent if t == to]
        return re.search(r"token=([\w-]+)", mails[-1]).group(1)


@pytest.fixture
def login_settings(settings):
    settings.require_login = True
    settings.base_url = "https://tutor.example"
    return settings


def sign_in(api, outbox, email):
    assert api.post("/api/auth/magic", json={"email": email}).status_code == 200
    r = api.post("/api/auth/magic/verify", json={"token": outbox.token_for(email.lower())})
    assert r.status_code == 200
    accept_terms(api)
    return api


def accept_terms(api):
    assert api.post("/api/me/accept-terms", json={"agree_terms": True, "have_permission": True}).status_code == 200


def new_client(app):
    return TestClient(app, base_url="https://tutor.example")


# ---------- magic links ----------
def test_requires_login_when_enabled(login_settings):
    api = new_client(build_app(login_settings)[0])
    assert api.get("/api/students").status_code == 401
    assert api.get("/api/me").status_code == 401
    cfg = api.get("/api/auth/config").json()
    assert cfg["login_required"] is True and cfg["providers"] == []


def test_magic_link_signs_in_and_is_single_use(login_settings):
    box = Outbox()
    app, accounts, _ = build_app(login_settings, mailer=box)
    api = new_client(app)
    api.post("/api/auth/magic", json={"email": " Coach@Example.com "})
    token = box.token_for("coach@example.com")
    assert api.post("/api/auth/magic/verify", json={"token": token}).status_code == 200
    assert api.get("/api/me").json()["email"] == "coach@example.com"
    assert api.get("/api/me").json()["needs_terms"] is True
    assert api.get("/api/students").status_code == 403  # terms first
    accept_terms(api)
    assert api.get("/api/students").status_code == 200
    # a second use of the same link fails
    other = new_client(app)
    assert other.post("/api/auth/magic/verify", json={"token": token}).status_code == 400
    assert other.get("/api/me").status_code == 401


def test_session_cookie_flags(login_settings):
    box = Outbox()
    api = new_client(build_app(login_settings, mailer=box)[0])
    api.post("/api/auth/magic", json={"email": "a@b.co"})
    r = api.post("/api/auth/magic/verify", json={"token": box.token_for("a@b.co")})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie


def test_expired_and_garbage_tokens_rejected(login_settings):
    box = Outbox()
    app, accounts, _ = build_app(login_settings, mailer=box)
    api = new_client(app)
    api.post("/api/auth/magic", json={"email": "a@b.co"})
    token = box.token_for("a@b.co")
    accounts.db.execute("UPDATE login_tokens SET expires_ts=?", (int(time.time()) - 1,))
    assert api.post("/api/auth/magic/verify", json={"token": token}).status_code == 400
    assert api.post("/api/auth/magic/verify", json={"token": "nonsense"}).status_code == 400


def test_closed_beta_allowlist_reveals_nothing(login_settings):
    login_settings.allowed_emails = {"ok@example.com"}
    box = Outbox()
    api = new_client(build_app(login_settings, mailer=box)[0])
    r_ok = api.post("/api/auth/magic", json={"email": "ok@example.com"})
    r_no = api.post("/api/auth/magic", json={"email": "stranger@example.com"})
    assert r_ok.json() == r_no.json()  # same reply either way
    assert [t for t, _ in box.sent] == ["ok@example.com"]  # but only the allowed address got a link


def test_rate_limit_per_email(login_settings):
    box = Outbox()
    api = new_client(build_app(login_settings, mailer=box)[0])
    codes = [api.post("/api/auth/magic", json={"email": "a@b.co"}).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5] == 429


def test_invalid_email_rejected(login_settings):
    api = new_client(build_app(login_settings)[0])
    assert api.post("/api/auth/magic", json={"email": "not-an-email"}).status_code == 400
    assert normalize_email("A@B.co ") == "a@b.co" and normalize_email("x") is None


def test_logout_ends_session(login_settings):
    box = Outbox()
    api = sign_in(new_client(build_app(login_settings, mailer=box)[0]), box, "a@b.co")
    assert api.get("/api/me").status_code == 200
    api.post("/api/auth/logout")
    assert api.get("/api/me").status_code == 401


# ---------- coaches cannot see each other ----------
def test_coaches_are_isolated_from_each_other(login_settings, client):
    box = Outbox()
    app, _, _ = build_app(login_settings, client, mailer=box)
    alice, bob = new_client(app), new_client(app)
    sign_in(alice, box, "alice@example.com")
    sign_in(bob, box, "bob@example.com")

    alice.post("/api/students", json={"username": USER})
    job = alice.post(f"/api/students/{USER}/sync", json={"limit": 100}).json()["job"]
    for _ in range(300):
        j = alice.get(f"/api/jobs/{job}").json()
        if j["status"] != "running":
            break
        time.sleep(0.1)
    assert j["status"] == "done"
    token = alice.post(f"/api/students/{USER}/assignments", json={"count": 2}).json()["token"]

    assert alice.get("/api/students").json()[0]["games_analyzed"] == 12
    assert bob.get("/api/students").json() == []
    assert bob.get(f"/api/students/{USER}/profile").status_code == 404
    assert bob.get(f"/api/jobs/{job}").status_code == 404  # cannot even see another coach's job
    assert bob.get(f"/api/assignments/{token}/results").status_code == 404
    assert bob.delete(f"/api/students/{USER}").status_code == 200  # touches only Bob's (empty) data
    assert alice.get("/api/students").json()[0]["username"] == USER

    # The student link needs no login and still works for whoever holds it.
    anon = new_client(app)
    assert anon.get(f"/api/a/{token}").status_code == 200
    assert anon.get("/api/students").status_code == 401


def test_cannot_forge_a_token_into_another_coachs_data(login_settings, client):
    box = Outbox()
    app, accounts, _ = build_app(login_settings, client, mailer=box)
    alice, bob = new_client(app), new_client(app)
    sign_in(alice, box, "alice@example.com")
    sign_in(bob, box, "bob@example.com")
    alice.post("/api/students", json={"username": USER})
    # Bob swaps the coach prefix on a made-up token: still nothing found.
    anon = new_client(app)
    for t in ("1.nope", "2.nope", "3.nope", "abc.def", "-1.x", "1"):
        assert anon.get(f"/api/a/{t}").status_code == 404


# ---------- deleting and exporting your data ----------
def test_export_and_account_deletion(login_settings, synced, client):
    box = Outbox()
    app, accounts, registry = build_app(login_settings, client, mailer=box)
    api = new_client(app)
    sign_in(api, box, "gone@example.com")
    cid = accounts.db.one("SELECT id FROM coaches WHERE email='gone@example.com'")["id"]
    synced._conn.backup(registry.get(cid)._conn)

    data = api.get("/api/me/export").json()
    assert data["account"]["email"] == "gone@example.com"
    assert len(data["games"]) == 12 and data["moves"] and data["drills"]

    assert api.request("DELETE", "/api/me", json={"confirm_email": "wrong@example.com"}).status_code == 400
    assert api.request("DELETE", "/api/me", json={"confirm_email": "GONE@example.com"}).status_code == 200
    assert accounts.get_coach(cid) is None
    assert accounts.db.one("SELECT COUNT(*) c FROM sessions")["c"] == 0
    assert api.get("/api/me").status_code == 401
    # Nothing of theirs is left if the same address signs up again.
    api2 = sign_in(new_client(app), box, "gone@example.com")
    assert api2.get("/api/students").json() == []


def test_deleting_a_student_removes_everything_about_them(synced):
    from chess_tutor import coach
    coach.remove_student(synced, USER)
    for table in ("students", "games", "moves", "drills", "attempts", "assignments", "assignment_drills",
                  "reports", "explanations"):
        assert synced.one(f"SELECT COUNT(*) c FROM {table}")["c"] == 0, table


def test_account_deletion_removes_the_database_file(tmp_path):
    from chess_tutor.accounts import StoreRegistry
    reg = StoreRegistry(str(tmp_path))
    store = reg.get(7)
    store.execute("INSERT INTO students (username, added_ts) VALUES ('x', 1)")
    assert (tmp_path / "coaches" / "7.db").exists()
    reg.delete(7)
    assert not list((tmp_path / "coaches").glob("7.db*"))


# ---------- Google and GitHub (mocked) ----------
def oauth_transport(provider, email="coach@example.com", verified=True, token_ok=True):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "oauth2.googleapis.com/token" in url or "github.com/login/oauth/access_token" in url:
            return httpx.Response(200, json={"access_token": "tok"} if token_ok else {"error": "bad_code"})
        if "openidconnect.googleapis.com" in url:
            return httpx.Response(200, json={"email": email, "email_verified": verified, "name": "Coach C"})
        if url.endswith("api.github.com/user"):
            return httpx.Response(200, json={"login": "coachc", "name": "Coach C"})
        if url.endswith("/user/emails"):
            return httpx.Response(200, json=[{"email": "noreply@x.com", "primary": False, "verified": True},
                                             {"email": email, "primary": True, "verified": verified}])
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def oauth_settings(login_settings):
    login_settings.google_client_id, login_settings.google_client_secret = "gid", "gsecret"
    login_settings.github_client_id, login_settings.github_client_secret = "hid", "hsecret"
    return login_settings


def do_oauth(app, provider):
    api = new_client(app)
    start = api.get(f"/auth/{provider}/start", follow_redirects=False)
    assert start.status_code == 303
    loc = start.headers["location"]
    state = re.search(r"state=([\w-]+)", loc).group(1)
    return api, loc, state


@pytest.mark.parametrize("provider", ["google", "github"])
def test_oauth_sign_in(oauth_settings, provider):
    app, accounts, _ = build_app(oauth_settings, oauth_http=oauth_transport(provider))
    api, loc, state = do_oauth(app, provider)
    assert f"client_id={'gid' if provider == 'google' else 'hid'}" in loc
    assert f"redirect_uri=https%3A%2F%2Ftutor.example%2Fauth%2F{provider}%2Fcallback" in loc
    r = api.get(f"/auth/{provider}/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert api.get("/api/me").json()["email"] == "coach@example.com"
    accept_terms(api)
    assert set(api.get("/api/auth/config").json()["providers"]) == {"google", "github"}


def test_oauth_rejects_bad_state(oauth_settings):
    app, *_ = build_app(oauth_settings, oauth_http=oauth_transport("google"))
    api, _, state = do_oauth(app, "google")
    r = api.get("/auth/google/callback?code=abc&state=forged", follow_redirects=False)
    assert "error=failed" in r.headers["location"]
    assert api.get("/api/me").status_code == 401
    r = new_client(app).get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert "error=failed" in r.headers["location"]  # a different browser has no matching state cookie


def test_oauth_rejects_unverified_email(oauth_settings):
    app, *_ = build_app(oauth_settings, oauth_http=oauth_transport("google", verified=False))
    api, _, state = do_oauth(app, "google")
    r = api.get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert "error=failed" in r.headers["location"] and api.get("/api/me").status_code == 401


def test_oauth_respects_allowlist_and_links_by_email(oauth_settings):
    oauth_settings.allowed_emails = {"someone@else.com"}
    app, accounts, _ = build_app(oauth_settings, oauth_http=oauth_transport("github"))
    api, _, state = do_oauth(app, "github")
    r = api.get(f"/auth/github/callback?code=abc&state={state}", follow_redirects=False)
    assert "error=not_allowed" in r.headers["location"]
    # Existing coaches are not locked out, and the same email via another route is the same account.
    accounts.find_or_create_coach("coach@example.com")
    api2, _, state2 = do_oauth(app, "github")
    assert api2.get(f"/auth/github/callback?code=abc&state={state2}", follow_redirects=False).headers["location"] == "/"
    assert accounts.db.one("SELECT COUNT(*) c FROM coaches")["c"] == 1


def test_unconfigured_provider_is_404(login_settings):
    api = new_client(build_app(login_settings)[0])
    assert api.get("/auth/google/start", follow_redirects=False).status_code == 404
    assert api.get("/auth/nope/start", follow_redirects=False).status_code == 404


def test_local_mode_needs_no_login(settings):
    api = TestClient(build_app(settings)[0])
    assert api.get("/api/me").json()["local"] is True
    assert api.get("/api/students").status_code == 200


def test_smtp_mail_carries_from_and_reply_to(login_settings, monkeypatch):
    import smtplib
    from chess_tutor.auth import make_mailer
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=0): sent.append(("connect", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): sent.append("tls")
        def login(self, user, pw): sent.append(("login", user))
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    login_settings.smtp_host, login_settings.smtp_user, login_settings.smtp_password = "smtp.resend.com", "resend", "key"
    login_settings.mail_from = "Chess Tutor <signin@chesstutor.win>"
    login_settings.mail_reply_to = "hello@chesstutor.win"
    make_mailer(login_settings)("coach@example.com", "Hi", "Body")
    msg = sent[-1]
    assert msg["From"] == "Chess Tutor <signin@chesstutor.win>" and msg["Reply-To"] == "hello@chesstutor.win"
    assert msg["To"] == "coach@example.com" and "tls" in sent and ("login", "resend") in sent
