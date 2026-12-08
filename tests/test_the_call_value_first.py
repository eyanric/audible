"""The Call ranks as `recommend` does, and never names a player worth nothing while it can."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastmcp import Client

from audible.config import LeagueConfig
from audible.draft.live import Pick, my_slot_on_clock
from audible.draft.service import CockpitService
from audible.draft.urgency import RosterNeed, the_call
from audible.server import state as state_module
from audible.server.mcp import build_mcp

REPO = Path(__file__).resolve().parents[1]


def _row(
    name: str, pos: str, rank: int, adp: float | None, score: float, **extra: Any
) -> dict[str, Any]:
    return {"id": name, "name": name, "position": pos, "vorp_rank": rank, "adp": adp,
            "vorp": score, "effective_score": score, "grab_now": False, "fills_need": False,
            **extra}


def _pick(rows: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
    kwargs = {"next_pick": 57, "needs": {}, "available_entries": [], **kwargs}
    return the_call(rows, **kwargs)


def test_an_empty_slot_does_not_jump_the_value_order() -> None:
    rows = [_row("More value", "WR", 1, 50.0, 40.0), _row("Fills a hole", "RB", 2, 50.0, 9.0)]
    out = _pick(rows, needs={"RB": RosterNeed("RB", 2, 0)})
    assert out["pick"]["name"] == "More value"


def test_a_player_about_to_go_leads_as_in_recommend() -> None:
    rows = [_row("Higher score", "WR", 1, 60.0, 40.0),
            _row("Going now", "RB", 2, 50.0, 30.0, grab_now=True)]
    out = _pick(rows)
    assert out["pick"]["name"] == "Going now"
    assert "gone before my next turn" in out["why_not_the_runner_up"]


def test_the_pool_narrows_to_need_only_once_picks_run_out() -> None:
    from audible.draft.urgency import candidate_pool

    rows = [_row("Bench", "WR", 1, 50.0, 40.0),
            _row("Starter", "K", 2, 50.0, 9.0, fills_need=True)]
    assert candidate_pool(rows, 1) == rows
    assert candidate_pool(rows, 0) == [rows[1]]


def _kickers() -> list[SimpleNamespace]:
    """Six kickers with a 20-point drop under the first, so he sits at a tier cliff."""
    return [SimpleNamespace(player_id=f"K{i}", position="K", vorp=v)
            for i, v in enumerate((20.0, 0.0, 0.0, 0.0, 0.0, 0.0))]


def test_a_tier_cliff_does_not_get_a_worthless_player_named() -> None:
    kicker = _row("K0", "K", 1, 498.3, 0.0, grab_now=True)
    rows = [kicker, _row("Real", "TE", 2, 60.0, 1.5)]
    out = _pick(rows, available_entries=_kickers(), needs={"K": RosterNeed("K", 1, 0)})
    assert out["pick"]["name"] == "Real"


def test_an_unpriced_player_is_not_named_over_a_priced_one() -> None:
    rows = [_row("No ADP", "WR", 1, None, 40.0), _row("Priced", "RB", 2, 50.0, 3.0)]
    assert _pick(rows)["pick"]["name"] == "Priced"


def test_worthless_rows_do_not_use_up_the_cap() -> None:
    rows = [_row(f"Zero {i}", "WR", i, 50.0, 0.0, grab_now=True) for i in range(1, 15)]
    rows.append(_row("Worth it", "RB", 20, 50.0, 2.0))
    assert _pick(rows)["pick"]["name"] == "Worth it"


def test_when_nobody_has_value_it_says_so() -> None:
    rows = [_row("First", "WR", 1, 50.0, 0.0), _row("Second", "RB", 2, 50.0, 0.0)]
    out = _pick(rows)
    assert out["pick"]["name"] == "First"
    assert "nobody pickable has both value" in out["why_now"]


def test_seat_three_pick_115_is_not_the_unowned_kicker(
    tmp_path: Path, espn_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pinned board: The Call named K Joey Slye, worth 0.0, ADP 498."""
    spec = importlib.util.spec_from_file_location(
        "qa_board_fixture", REPO / "scripts" / "qa_board_fixture.py")
    assert spec and spec.loader
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    # No ESPN call and no cookie read: this is the pinned board only.
    monkeypatch.setattr(state_module, "_gap_cache", {})

    svc = CockpitService(espn_config, state_dir=tmp_path, slot_override=3)
    svc.board = fixture.load_board("espn_davis_drive")
    svc.session.draft_id, svc.session.draft_status = "d1", "drafting"
    svc.session.slot, svc.session.slot_source = 3, "override"

    def recommend() -> dict[str, Any]:
        async def go() -> dict[str, Any]:
            async with Client(build_mcp(svc)) as client:
                result = await client.call_tool("recommend", {"limit": 5})
            return json.loads(result.content[0].text)  # type: ignore[union-attr]

        return asyncio.run(go())

    entries = sorted(svc.board.entries, key=lambda e: e.vorp_rank)
    room = sorted((e for e in entries if e.adp is not None), key=lambda e: e.adp or 0.0)
    taken: set[str] = set()
    picks: list[Pick] = []
    for n in range(1, 115):
        slot = my_slot_on_clock(n, 8, 16) or 0
        pid = (recommend()["recommendations"][0]["id"] if slot == 3
               else next(e.player_id for e in room if e.player_id not in taken))
        taken.add(pid)
        picks.append(Pick(pick_no=n, round=(n - 1) // 8 + 1, draft_slot=slot, player_id=pid))
        svc.session.picks = list(picks)
        svc._invalidate()

    pick = recommend()["the_call"]["pick"]
    assert pick["effective_score"] > 0, f"{pick['name']} {pick['survival_arithmetic']}"
