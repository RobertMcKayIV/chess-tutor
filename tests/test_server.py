import time

import chess
import pytest
from fastapi.testclient import TestClient

from conftest import USER, mock_chesscom
from tutorloop.chesscom import ChessComClient
from tutorloop.server import create_app


@pytest.fixture
def api(store, settings, client):
    return TestClient(create_app(settings, store, client, llm=None))


@pytest.fixture
def api_synced(synced, settings, client):
    return TestClient(create_app(settings, synced, client, llm=None))


def wait_for(api, job):
    for _ in range(200):
        j = api.get(f"/api/jobs/{job}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise AssertionError("sync never finished")


def test_coach_workflow(api):
    assert api.get("/api/health").json()["engine"] is True
    assert api.post("/api/students", json={"username": USER}).status_code == 200
    job = api.post(f"/api/students/{USER}/sync", json={"limit": 100}).json()["job"]
    assert wait_for(api, job)["status"] == "done"

    roster = api.get("/api/students").json()
    assert roster[0]["games_analyzed"] == 12 and roster[0]["drills"]["total"] > 0

    prof = api.get(f"/api/students/{USER}/profile").json()
    assert prof["report"]["body"] and prof["profile"]["weaknesses"]

    made = api.post(f"/api/students/{USER}/assignments", json={"count": 2, "note": "Warm-up"}).json()
    token = made["token"]

    # Student side: no coach token needed, only the link.
    view = api.get(f"/api/a/{token}").json()
    assert len(view["drills"]) == 2
    drill = view["drills"][0]
    # The student can only be offered legal moves, and the answer is never in the payload.
    assert "best" not in drill and drill["legal"]
    from_sq, tos = next(iter(drill["legal"].items()))
    res = api.post(f"/api/a/{token}/drills/{drill['id']}", json={"move": from_sq + tos[0]}).json()
    assert "correct" in res and res["best"] and res["explanation"]

    results = api.get(f"/api/assignments/{token}/results").json()
    assert results["progress"]["attempted"] == 1


def test_bad_input(api):
    assert api.post("/api/students", json={"username": "../etc"}).status_code == 400
    assert api.get("/api/a/doesnotexist").status_code == 404
    assert api.post("/api/a/nope/drills/1", json={"move": "e2e4"}).status_code == 404


def test_drill_must_belong_to_assignment(api_synced):
    api = api_synced
    token = api.post(f"/api/students/{USER}/assignments", json={"count": 1}).json()["token"]
    ids = [d["id"] for d in api.get(f"/api/a/{token}").json()["drills"]]
    other = api.get(f"/api/practice/{USER}/next").json()["drill"]["id"]
    if other not in ids:
        assert api.post(f"/api/a/{token}/drills/{other}", json={"move": "e2e4"}).status_code == 404


def test_coach_token_protects_coach_routes_only(store, settings, client):
    settings.coach_token = "s3cret"
    api = TestClient(create_app(settings, store, client, llm=None))
    assert api.get("/api/students").status_code == 401
    assert api.get("/api/students", headers={"X-Coach-Token": "wrong"}).status_code == 401
    assert api.get("/api/students", headers={"X-Coach-Token": "s3cret"}).status_code == 200
    assert api.get("/api/health").status_code == 200
    assert api.get("/api/a/unknown").status_code == 404  # reachable without the token (then 404, not 401)


def test_unknown_player_surfaces_as_job_error(store, settings):
    c = ChessComClient(http=mock_chesscom(missing=True), pause=0)
    api = TestClient(create_app(settings, store, c, llm=None))
    job = api.post("/api/students/ghost/sync", json={}).json()["job"]
    j = wait_for(api, job)
    assert j["status"] == "error" and "ghost" in j["error"]
