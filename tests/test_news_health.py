"""F16: polling asked for and not startable is not `{"enabled": false}` in /healthz."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.service import CockpitService
from audible.news.poll import ENV_POLL_ENABLED
from audible.server import create_app
from audible.server.app import _build_news_poller


def _entry(i: int) -> DraftEntry:
    return DraftEntry(
        player_id=f"p{i:03d}", name=f"Player {i:03d}", position="RB",
        eligible_positions=frozenset({"RB"}), team="XX", model="consensus",
        points=400.0 - i, modeled_xfp=0.0, carried=0.0, consensus=400.0 - i,
        vorp=400.0 - i, vorp_rank=i, consensus_rank=i, opp_rank=i,
        deviation=False, scarcity=400.0 - i, scarcity_rank=i,
        adp=float(i), adp_rank=i, value=0, flags=(),
    )


@pytest.fixture
def service(tmp_path: Path, sleeper_config: LeagueConfig) -> CockpitService:
    svc = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    svc.board = DraftBoard("sleeper_boyfun", [_entry(i) for i in range(1, 21)])
    svc.session.draft_id = "d1"
    svc.health.last_success = time.time()
    return svc


def _healthz(service):
    with TestClient(create_app(service, warm=False)) as client:
        resp = client.get("/healthz")
    return resp


def test_a_missing_catalog_is_enabled_but_not_started_with_the_reason(monkeypatch, service):
    monkeypatch.setenv(ENV_POLL_ENABLED, "1")
    monkeypatch.setattr("audible.news.entities.load_index",
                        lambda roster=None: (_ for _ in ()).throw(RuntimeError("no catalog")))
    assert _build_news_poller(service) is None, "still a poller or None"
    resp = _healthz(service)
    assert resp.status_code == 200
    body = resp.json()
    assert body["news"]["enabled"] is True
    assert body["news"]["started"] is False
    assert "no catalog" in body["news"]["error"]
    assert body["ok"] is True and body["problems"] == []


def test_an_unwritable_news_directory_says_why_without_the_path(monkeypatch, service, tmp_path):
    blocker = tmp_path / "a-file-in-the-way"
    blocker.write_text("x")
    secret_dir = blocker / "inside"
    monkeypatch.setenv(ENV_POLL_ENABLED, "1")
    monkeypatch.setenv("AUDIBLE_NEWS_DIR", str(secret_dir))
    monkeypatch.setattr("audible.news.entities.load_index",
                        lambda roster=None: object())
    resp = _healthz(service)
    assert resp.status_code == 200
    news = resp.json()["news"]
    assert news["enabled"] is True and news["started"] is False
    assert "OSError" in news["error"] or "NotADirectoryError" in news["error"]
    assert "Not a directory" in news["error"]
    assert "a-file-in-the-way" not in resp.text and str(tmp_path) not in resp.text


def test_a_path_inside_another_kind_of_error_is_scrubbed(monkeypatch, service):
    monkeypatch.setenv(ENV_POLL_ENABLED, "1")
    monkeypatch.setattr(
        "audible.news.entities.load_index",
        lambda roster=None: (_ for _ in ()).throw(ValueError("bad file /home/someone/x.json")))
    resp = _healthz(service)
    assert "/home/someone" not in resp.text
    assert resp.json()["news"]["started"] is False


def test_off_stays_exactly_as_it_was(monkeypatch, service):
    monkeypatch.delenv(ENV_POLL_ENABLED, raising=False)
    assert _healthz(service).json()["news"] == {"enabled": False}
