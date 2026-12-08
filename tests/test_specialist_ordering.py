"""The bench discount may not lift a K or D/ST up `recommend`'s order (handoff 1391).

The factor is capped at 1.0, so it never raises a specialist's score. It raised their PLACE:
cutting a surplus receiver at 49.0 VORP to 0.2343 of it left an untouched D/ST at 14.0 above
him. The numbers here are that case, from the pinned Davis Drive board.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.live import Pick
from audible.draft.service import CockpitService
from audible.server.mcp import build_mcp

TEAMS = 8
MY_SLOT = 1
MY_TURNS = (1, 16, 17)  # seat 1 of 8; on the clock at 32, which turns straight into 33
ON_THE_CLOCK = 32


def _entry(pid: str, pos: str, vorp: float, rank: int) -> DraftEntry:
    return DraftEntry(
        player_id=pid, name=pid, position=pos, eligible_positions=frozenset({pos}),
        team="XX", model="consensus", points=100.0 + vorp, modeled_xfp=0.0, carried=0.0,
        consensus=100.0 + vorp, vorp=vorp, vorp_rank=rank, consensus_rank=rank,
        opp_rank=rank, deviation=False, scarcity=vorp, scarcity_rank=rank, adp=None,
        adp_rank=None, value=0, flags=(),
    )


def _recommend(config: LeagueConfig, state_dir: Path, specialist: str) -> list[dict[str, Any]]:
    """Three receivers already held, so the next one is surplus; the rest of the room is RBs."""
    held = [_entry(f"held{i}", "WR", 90.0 - i, i + 1) for i in range(3)]
    room = [_entry(f"room{i:02d}", "RB", 80.0 - i, i + 4) for i in range(ON_THE_CLOCK - 4)]
    left = [
        _entry("surplus_wr", "WR", 49.0, 40),
        _entry("starter_te", "TE", 20.0, 50),
        _entry("specialist", specialist, 14.0, 60),
    ]
    svc = CockpitService(config, state_dir=state_dir, slot_override=MY_SLOT)
    svc.board = DraftBoard(config.key, held + room + left)
    svc.session.draft_id = "t"
    svc.session.draft_status = "drafting"
    svc.session.slot = MY_SLOT
    svc.session.slot_source = "override"

    mine, others = iter(held), iter(room)
    picks = []
    for pick_no in range(1, ON_THE_CLOCK):
        rnd, idx = divmod(pick_no - 1, TEAMS)
        slot = idx + 1 if rnd % 2 == 0 else TEAMS - idx
        who = next(mine) if pick_no in MY_TURNS else next(others)
        picks.append(Pick(pick_no=pick_no, round=rnd + 1, draft_slot=slot,
                          player_id=who.player_id))
    svc.session.picks = picks
    svc._invalidate()

    async def go() -> dict[str, Any]:
        async with Client(build_mcp(svc)) as client:
            result = await client.call_tool("recommend", {"limit": 5})
        data = getattr(result, "data", None)
        if isinstance(data, dict):
            return data
        return json.loads(result.content[0].text)  # type: ignore[union-attr]

    return asyncio.run(go())["recommendations"]


@pytest.mark.parametrize("specialist", ["DEF", "K"])
def test_the_bench_discount_cannot_lift_a_specialist(
    tmp_path: Path, espn_config: LeagueConfig, specialist: str
) -> None:
    ids = [r["id"] for r in _recommend(espn_config, tmp_path, specialist)]

    assert ids.index("surplus_wr") < ids.index("specialist"), ids


def test_the_discount_still_orders_the_non_specialists(
    tmp_path: Path, espn_config: LeagueConfig
) -> None:
    """49.0 VORP surplus (11.48 after the discount) still sits below a 20.0 VORP starter."""
    ids = [r["id"] for r in _recommend(espn_config, tmp_path, "DEF")]

    assert ids.index("starter_te") < ids.index("surplus_wr"), ids
