"""On the clock, "will he last" is measured to my pick AFTER this one, on both surfaces."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.live import Pick, my_slot_on_clock
from audible.draft.service import CockpitService
from audible.server.mcp import build_mcp
from audible.server.state import build_state

pytestmark = pytest.mark.anyio

SEAT = 4


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _entry(i: int) -> DraftEntry:
    pos = ("RB", "WR", "QB", "WR", "RB", "TE", "WR", "QB", "LB", "K")[(i - 1) % 10]
    return DraftEntry(
        player_id=f"p{i:03d}", name=f"Player {i:03d}", position=pos,
        eligible_positions=frozenset({pos}), team="XX", model="consensus",
        points=400.0 - i, modeled_xfp=0.0, carried=0.0, consensus=400.0 - i,
        vorp=400.0 - i, vorp_rank=i, consensus_rank=i, opp_rank=i,
        deviation=False, scarcity=400.0 - i, scarcity_rank=i,
        adp=float(i) * 1.5, adp_rank=i, value=0, flags=(),
    )


def _on_the_clock(tmp_path: Path, config: LeagueConfig, current_pick: int) -> CockpitService:
    svc = CockpitService(config, state_dir=tmp_path, slot_override=SEAT)
    svc.board = DraftBoard("sleeper_boyfun", [_entry(i) for i in range(1, 221)])
    svc.session.draft_id = "d1"
    svc.session.draft_status = "drafting"
    svc.session.slot = SEAT
    svc.session.slot_source = "override"
    teams, rounds = config.num_teams, config.draft_rounds
    assert rounds is not None
    svc.session.picks = [
        Pick(pick_no=n, round=(n - 1) // teams + 1,
             draft_slot=my_slot_on_clock(n, teams, rounds) or 0, player_id=f"p{n:03d}")
        for n in range(1, current_pick)
    ]
    svc.health.last_success = time.time()
    return svc


async def _call(service: Any, tool: str, **kwargs: Any) -> dict[str, Any]:
    async with Client(build_mcp(service)) as client:
        result = await client.call_tool(tool, kwargs)
    data = getattr(result, "data", None)
    if isinstance(data, dict):
        return data
    return json.loads(result.content[0].text)  # type: ignore[union-attr]


async def _every_row(service: Any) -> list[dict[str, Any]]:
    recommend = await _call(service, "recommend", limit=5)
    best = await _call(service, "best_available", limit=5)
    names = [p["name"] for p in best["players"][:2]]
    lookup = await _call(service, "player_lookup", name=names[0])
    compare = await _call(service, "compare", names=names)
    calls = [recommend["the_call"], build_state(service)["the_call"]]
    return (
        [row for call in calls for row in (call["pick"], call["runner_up"]) if row]
        + recommend["recommendations"] + best["players"] + lookup["matches"]
        + compare["players"]
    )


async def test_every_surface_measures_to_my_following_pick(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _on_the_clock(tmp_path, sleeper_config, 4)
    for row in await _every_row(svc):
        assert row["survives_by"] == round(row["adp"] - 17, 1), row["name"]
        assert "next pick 17 " in row["survival_arithmetic"]


async def test_the_final_pick_says_so_and_is_not_called_unresolved(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    teams, rounds = sleeper_config.num_teams, sleeper_config.draft_rounds
    assert rounds is not None
    # Snake order: odd rounds run 1..T, even rounds run T..1.
    my_picks = [
        (r - 1) * teams + SEAT if r % 2 else r * teams - SEAT + 1
        for r in range(1, rounds + 1)
    ]
    svc = _on_the_clock(tmp_path, sleeper_config, my_picks[-1])
    calls = [
        (await _call(svc, "recommend", limit=5))["the_call"],
        build_state(svc)["the_call"],
    ]
    for call in calls:
        assert call["seat_resolved"] is True
        assert "LAST PICK" in call["why_now"]
        assert "UNRESOLVED" not in call["why_now"]
        assert call["skipped_as_likely_to_last"] == []
    for row in await _every_row(svc):
        assert "LAST PICK" in row["survival_arithmetic"], row["name"]
        assert row["survives_by"] is None
