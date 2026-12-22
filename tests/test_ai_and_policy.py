import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from conftest import build_app
from test_auth import Outbox, login_settings, new_client, sign_in  # noqa: F401
from chess_tutor.feedback import LimitedLLM, LimitReached
from chess_tutor.keybox import KeyBox

KEY = "sk-ant-api03-SECRETSECRETSECRETSECRET1234"


class CountingLLM:
    def __init__(self):
        self.calls = 0

    def complete(self, system, prompt, max_tokens=800):
        self.calls += 1
        return "ok"


def test_policy_pages_name_the_operator(login_settings):
    login_settings.operator_name = "Acme Chess LLC"
    login_settings.privacy_email = "privacy@acme.test"
    api = new_client(build_app(login_settings)[0])
    for path in ("/privacy", "/terms"):
        r = api.get(path)
        assert r.status_code == 200 and "Acme Chess LLC" in r.text
    assert "privacy@acme.test" in api.get("/privacy").text


def test_terms_are_required_and_both_boxes_needed(login_settings):
    box = Outbox()
    api = new_client(build_app(login_settings, mailer=box)[0])
    api.post("/api/auth/magic", json={"email": "t@example.com"})
    api.post("/api/auth/magic/verify", json={"token": box.token_for("t@example.com")})
    assert api.get("/api/students").json()["detail"] == "terms_required"
    assert api.post("/api/me/accept-terms", json={"agree_terms": True}).status_code == 400
    assert api.post("/api/me/accept-terms", json={"agree_terms": True, "have_permission": True}).status_code == 200
    assert api.get("/api/students").status_code == 200
    assert api.get("/api/me").json()["needs_terms"] is False


def test_export_and_delete_work_before_accepting_terms(login_settings):
    box = Outbox()
    api = new_client(build_app(login_settings, mailer=box)[0])
    api.post("/api/auth/magic", json={"email": "t@example.com"})
    api.post("/api/auth/magic/verify", json={"token": box.token_for("t@example.com")})
    assert api.get("/api/me/export").status_code == 200
    assert api.request("DELETE", "/api/me", json={"confirm_email": "t@example.com"}).status_code == 200


def test_monthly_cap_stops_shared_key_use(login_settings):
    from chess_tutor.accounts import AccountStore
    acc = AccountStore()
    cid = acc.local_coach()["id"]
    inner = CountingLLM()
    llm = LimitedLLM(inner, acc, cid, 2)
    llm.complete("s", "p"); llm.complete("s", "p")
    with pytest.raises(LimitReached):
        llm.complete("s", "p")
    assert inner.calls == 2 and acc.llm_calls(cid) == 2


def test_own_key_is_encrypted_hidden_and_removable(login_settings):
    box = Outbox()
    app, accounts, _ = build_app(login_settings, mailer=box)
    api = sign_in(new_client(app), box, "k@example.com")
    assert api.put("/api/me/ai", json={"api_key": "not-a-key"}).status_code == 400
    assert api.put("/api/me/ai", json={"provider": "openai", "api_key": KEY}).status_code == 400
    r = api.put("/api/me/ai", json={"api_key": KEY})
    assert r.status_code == 200 and r.json()["own_key"] and r.json()["last4"] == KEY[-4:]
    assert KEY not in r.text and KEY not in api.get("/api/me/ai").text
    coach_id = accounts.find_or_create_coach("k@example.com")["id"]
    stored = accounts.get_key(coach_id)["key_enc"]
    assert KEY.encode() not in (stored if isinstance(stored, bytes) else stored.encode())
    assert KEY not in api.get("/api/me/export").text
    assert api.delete("/api/me/ai").json()["own_key"] is False
    assert accounts.get_key(coach_id) is None


def test_account_deletion_removes_key(login_settings):
    box = Outbox()
    app, accounts, _ = build_app(login_settings, mailer=box)
    api = sign_in(new_client(app), box, "k@example.com")
    api.put("/api/me/ai", json={"api_key": KEY})
    cid = accounts.find_or_create_coach("k@example.com")["id"]
    assert api.request("DELETE", "/api/me", json={"confirm_email": "k@example.com"}).status_code == 200
    assert accounts.get_key(cid) is None


def test_keybox_roundtrip_and_wrong_key():
    a, b = KeyBox(Fernet.generate_key()), KeyBox(Fernet.generate_key())
    assert a.decrypt(a.encrypt("hello")) == "hello"
    assert b.decrypt(a.encrypt("hello")) in (None, "")
