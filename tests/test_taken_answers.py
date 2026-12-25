"""POST /api/taken and POST /api/taken/undo say what the server did (review F9 of
docs/reviews/draft-page-2026-12-25.md, F1 of draft-rehearsal-2026-12-25.md, F7 of
draft-sync-2026-12-25.md).

Both routes answered 200 with the whole state whether or not a pick was recorded or undone,
so the page could not tell "recorded" from "the sync already had him". Each answer now also
carries `action`: {"kind": "mark" | "undo", "player_id": the id asked for, "done": bool},
taken from what `mark_taken` / `undo_taken` returned. GET /api/state has no such key.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard
from audible.draft.live import Pick
from audible.draft.service import CockpitService
from audible.server import create_app
from test_server import _entry


@pytest.fixture
def service(tmp_path: Path, sleeper_config: LeagueConfig) -> CockpitService:
    svc = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    svc.board = DraftBoard("sleeper_boyfun", [_entry(i) for i in range(1, 201)])
    svc.session.draft_id = "d1"
    svc.session.draft_status = "drafting"
    svc.session.slot = 4
    svc.session.slot_source = "override"
    svc.health.last_success = time.time()
    return svc


@pytest.fixture
def client(service: CockpitService) -> TestClient:
    return TestClient(create_app(service, warm=False))


def _post(client: TestClient, path: str, pid: str | None) -> dict:
    r = client.post(path, json={"player_id": pid})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_new_mark_is_done(client: TestClient) -> None:
    body = _post(client, "/api/taken", "p001")
    assert body["action"] == {"kind": "mark", "player_id": "p001", "done": True}
    assert body["undo"]["player_id"] == "p001"


def test_a_mark_for_a_player_the_feed_already_had_is_not_done(
    client: TestClient, service: CockpitService
) -> None:
    service.session.picks = [Pick(pick_no=1, round=1, draft_slot=1, player_id="p001")]
    body = _post(client, "/api/taken", "p001")
    assert body["action"] == {"kind": "mark", "player_id": "p001", "done": False}
    assert body["undo"]["available"] is False  # nothing was recorded


def test_a_mark_on_a_full_draft_is_not_done_and_the_answer_says_complete(
    client: TestClient, service: CockpitService
) -> None:
    capacity = service.config.num_teams * 2
    service.session.rounds = 2
    service.session.picks = [
        Pick(pick_no=n, round=1, draft_slot=1, player_id=f"p{n:03d}")
        for n in range(1, capacity + 1)
    ]
    body = _post(client, "/api/taken", "p150")
    assert body["action"] == {"kind": "mark", "player_id": "p150", "done": False}
    assert body["clock"]["complete"] is True


def test_a_mark_with_no_id_is_not_done(client: TestClient) -> None:
    body = _post(client, "/api/taken", None)
    assert body["action"] == {"kind": "mark", "player_id": None, "done": False}


def test_an_undo_of_a_hand_pick_is_done_and_a_second_one_is_not(client: TestClient) -> None:
    _post(client, "/api/taken", "p001")
    first = _post(client, "/api/taken/undo", "p001")
    assert first["action"] == {"kind": "undo", "player_id": "p001", "done": True}
    again = _post(client, "/api/taken/undo", "p001")
    assert again["action"] == {"kind": "undo", "player_id": "p001", "done": False}


def test_an_undo_of_a_pick_the_feed_took_over_is_not_done(
    client: TestClient, service: CockpitService
) -> None:
    _post(client, "/api/taken", "p001")
    # the feed delivers the same pick: the hand pick is dropped, the pick is synced
    service.session.picks = [Pick(pick_no=1, round=1, draft_slot=1, player_id="p001")]
    service.session.manual_picks = []
    body = _post(client, "/api/taken/undo", "p001")
    assert body["action"] == {"kind": "undo", "player_id": "p001", "done": False}
    assert "p001" not in {p["id"] for p in body["best_available"]}


def test_an_undo_of_another_player_leaves_the_hand_pick_and_is_not_done(
    client: TestClient,
) -> None:
    _post(client, "/api/taken", "p001")
    body = _post(client, "/api/taken/undo", "p002")
    assert body["action"] == {"kind": "undo", "player_id": "p002", "done": False}
    assert body["undo"]["player_id"] == "p001"


def test_the_state_route_has_no_action_and_a_refused_id_is_still_422(
    client: TestClient,
) -> None:
    assert "action" not in client.get("/api/state").json()
    r = client.post("/api/taken", json={"player_id": "nobody"})
    assert r.status_code == 422
