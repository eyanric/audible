"""`bye_week` reaches the MCP tools that serialise the full pool themselves (handoff 1381)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard
from audible.draft.service import CockpitService
from audible.draft.usage import UsageTable
from audible.server import state as state_mod
from test_mcp import _call, _entry


@pytest.fixture
def service(tmp_path: Path, sleeper_config: LeagueConfig) -> CockpitService:
    svc = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    svc.board = DraftBoard("sleeper_boyfun", [_entry(i) for i in range(1, 41)])
    svc.session.draft_id = "d1"
    svc.session.draft_status = "drafting"
    svc.session.slot = 4
    svc.session.slot_source = "override"
    svc.health.last_success = time.time()
    return svc


@pytest.mark.anyio
@pytest.mark.parametrize("source", ["schedule", "usage_table"])
@pytest.mark.parametrize(("tool", "kwargs", "key"), [
    ("best_available", {}, "players"),
    ("player_lookup", {"name": "Player 010"}, "matches"),
    ("compare", {"names": ["Player 010", "Player 011"]}, "players"),
])
async def test_bye_week_is_served(
    service: CockpitService, monkeypatch: pytest.MonkeyPatch,
    source: str, tool: str, kwargs: dict, key: str,
) -> None:
    byes = {"XX": 7}
    monkeypatch.setattr(
        state_mod, "bye_weeks", lambda season: byes if source == "schedule" else {}
    )
    if source == "usage_table":
        service.usage = UsageTable({}, byes, ())

    rows = (await _call(service, tool, **kwargs))[key]

    assert rows
    assert [r["bye_week"] for r in rows] == [7] * len(rows)
