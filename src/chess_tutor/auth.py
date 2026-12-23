"""Sign-in: magic links, Google, GitHub. All three end in the same place, a verified email and a session cookie."""
from __future__ import annotations

import logging
import secrets
import smtplib
import urllib.parse
from email.message import EmailMessage
from typing import Callable

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from .accounts import LOCAL_EMAIL, AccountStore, normalize_email
from .config import Settings
from .legal import TERMS_VERSION

log = logging.getLogger("chess_tutor.mail")
COOKIE = "tl_session"
STATE_COOKIE = "tl_oauth_state"
MAGIC_LIMIT_PER_HOUR = 5

Mailer = Callable[[str, str, str], None]  # (to, subject, body)


class AuthError(Exception):
    pass


# ---------- email ----------
def make_mailer(settings: Settings) -> Mailer:
    if settings.smtp_host and settings.mail_from:
        def send_smtp(to: str, subject: str, body: str) -> None:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = settings.mail_from, to, subject
            if settings.mail_reply_to:
                msg["Reply-To"] = settings.mail_reply_to
            msg.set_content(body)
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
                smtp.starttls()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password or "")
                smtp.send_message(msg)
        return send_smtp

    def send_to_log(to: str, subject: str, body: str) -> None:
        # No email service configured: the operator reads sign-in links from the server log.
        log.warning("MAGIC LINK for %s (no SMTP configured):\n%s", to, body)
    return send_to_log


# ---------- OAuth ----------
PROVIDERS = {
    "google": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "scope": "openid email profile",
    },
    "github": {
        "auth_url": "https://github.com/login/oauth/authorize",
        "token_url": "https://github.com/login/oauth/access_token",
        "scope": "read:user user:email",
    },
}


def provider_credentials(settings: Settings, provider: str) -> tuple[str, str] | None:
    cid, secret = ((settings.google_client_id, settings.google_client_secret) if provider == "google"
                   else (settings.github_client_id, settings.github_client_secret))
    return (cid, secret) if cid and secret else None


def enabled_providers(settings: Settings) -> list[str]:
    return [p for p in PROVIDERS if provider_credentials(settings, p)]


def redirect_uri(settings: Settings, provider: str) -> str:
    return f"{settings.base_url}/auth/{provider}/callback"


def authorize_url(settings: Settings, provider: str, state: str) -> str:
    cid, _ = provider_credentials(settings, provider)
    cfg = PROVIDERS[provider]
    q = {"client_id": cid, "redirect_uri": redirect_uri(settings, provider), "response_type": "code",
         "scope": cfg["scope"], "state": state}
    if provider == "google":
        q["prompt"] = "select_account"
    return cfg["auth_url"] + "?" + urllib.parse.urlencode(q)


def fetch_identity(settings: Settings, provider: str, code: str, http: httpx.Client) -> tuple[str, str]:
    """Exchange the code for a token, then return (verified email, display name). Raises AuthError."""
    cid, secret = provider_credentials(settings, provider)
    try:
        tok = http.post(PROVIDERS[provider]["token_url"], headers={"Accept": "application/json"}, data={
            "client_id": cid, "client_secret": secret, "code": code,
            "redirect_uri": redirect_uri(settings, provider), "grant_type": "authorization_code"})
        access = tok.json().get("access_token") if tok.status_code == 200 else None
        if not access:
            raise AuthError("token exchange failed")
        auth = {"Authorization": f"Bearer {access}", "Accept": "application/json", "User-Agent": "chess-tutor"}
        if provider == "google":
            info = http.get("https://openidconnect.googleapis.com/v1/userinfo", headers=auth).json()
            if not info.get("email") or info.get("email_verified") is not True:
                raise AuthError("Google email not verified")
            return info["email"], info.get("name", "")
        user = http.get("https://api.github.com/user", headers=auth).json()
        emails = http.get("https://api.github.com/user/emails", headers=auth).json()
        if not isinstance(emails, list):
            raise AuthError("could not read GitHub emails")
        verified = [e for e in emails if e.get("verified")]
        primary = next((e for e in verified if e.get("primary")), verified[0] if verified else None)
        if not primary:
            raise AuthError("GitHub has no verified email")
        return primary["email"], user.get("name") or user.get("login") or ""
    except httpx.HTTPError as exc:
        raise AuthError(str(exc)) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise AuthError("unexpected response from provider") from exc


# ---------- routes ----------
class MagicIn(BaseModel):
    email: str


class VerifyIn(BaseModel):
    token: str


def set_session_cookie(resp: Response, settings: Settings, raw: str) -> None:
    resp.set_cookie(COOKIE, raw, max_age=settings.session_days * 86400, httponly=True, samesite="lax",
                    secure=settings.base_url.startswith("https://"), path="/")


def make_current_coach(settings: Settings, accounts: AccountStore):
    def current_coach(request: Request) -> dict:
        if settings.require_login is False:  # local use on this machine: one implicit coach
            return accounts.local_coach()
        coach = accounts.coach_for_session(request.cookies.get(COOKIE))
        if not coach:
            raise HTTPException(401, "Sign in required")
        return coach
    return current_coach


def build_router(settings: Settings, accounts: AccountStore, mailer: Mailer, http: httpx.Client,
                 current_coach) -> APIRouter:
    r = APIRouter()
    secure = settings.base_url.startswith("https://")

    def login_response(email: str, name: str) -> Response | None:
        coach = accounts.find_or_create_coach(email, name, settings.allowed_emails)
        if not coach:
            return None
        resp = RedirectResponse("/", status_code=303)
        set_session_cookie(resp, settings, accounts.create_session(coach["id"], settings.session_days))
        return resp

    @r.get("/api/auth/config")
    def config():
        return {"login_required": settings.require_login is not False, "magic": True,
                "providers": enabled_providers(settings), "closed_beta": bool(settings.allowed_emails)}

    @r.get("/api/me")
    def me(coach: dict = Depends(current_coach)):
        local = coach["email"] == LOCAL_EMAIL
        return {"email": coach["email"], "name": coach["name"], "local": local,
                "needs_terms": settings.require_login is not False and coach.get("terms_version") != TERMS_VERSION}

    @r.post("/api/auth/magic")
    def magic(body: MagicIn):
        email = normalize_email(body.email)
        if not email or email == LOCAL_EMAIL:
            raise HTTPException(400, "Enter a valid email address")
        # The reply is identical whether or not the address may sign up, so it reveals nothing.
        reply = {"ok": True, "message": "If that address can sign in, a link is on its way. It works for 15 minutes."}
        exists = accounts.db.one("SELECT 1 x FROM coaches WHERE email=?", (email,))
        if not exists and settings.allowed_emails and email not in settings.allowed_emails:
            return reply
        if accounts.recent_requests(email) >= MAGIC_LIMIT_PER_HOUR:
            raise HTTPException(429, "Too many sign-in emails requested. Try again in an hour.")
        raw = accounts.create_login_token(email)
        link = f"{settings.base_url}/#/login?token={raw}"
        try:
            mailer(email, "Your Chess Tutor sign-in link",
                   f"Open this link to sign in to Chess Tutor. It works once and expires in 15 minutes.\n\n{link}\n\n"
                   "If you did not ask for this, you can ignore this email.")
        except Exception:  # a mail outage must not change the reply, or reveal which addresses exist
            log.exception("Could not send sign-in email to %s", email)
        return reply

    @r.post("/api/auth/magic/verify")
    def magic_verify(body: VerifyIn, response: Response):
        email = accounts.consume_login_token(body.token)
        coach = accounts.find_or_create_coach(email, "", settings.allowed_emails) if email else None
        if not coach:
            raise HTTPException(400, "This sign-in link is invalid or has expired. Request a new one.")
        set_session_cookie(response, settings, accounts.create_session(coach["id"], settings.session_days))
        return {"ok": True}

    @r.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        accounts.end_session(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @r.get("/auth/{provider}/start")
    def oauth_start(provider: str):
        if provider not in PROVIDERS or not provider_credentials(settings, provider):
            raise HTTPException(404, "Unknown sign-in provider")
        state = secrets.token_urlsafe(24)
        resp = RedirectResponse(authorize_url(settings, provider, state), status_code=303)
        resp.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax", secure=secure, path="/")
        return resp

    @r.get("/auth/{provider}/callback")
    def oauth_callback(provider: str, request: Request, code: str = "", state: str = ""):
        if provider not in PROVIDERS or not provider_credentials(settings, provider):
            raise HTTPException(404, "Unknown sign-in provider")
        expected = request.cookies.get(STATE_COOKIE)
        if not code or not state or not expected or not secrets.compare_digest(state, expected):
            return RedirectResponse("/#/login?error=failed", status_code=303)
        try:
            email, name = fetch_identity(settings, provider, code, http)
        except AuthError:
            return RedirectResponse("/#/login?error=failed", status_code=303)
        resp = login_response(email, name)
        if resp is None:
            return RedirectResponse("/#/login?error=not_allowed", status_code=303)
        resp.delete_cookie(STATE_COOKIE, path="/")
        return resp

    return r
