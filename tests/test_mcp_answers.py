"""What the draft tools SAY must follow from the data they return (review 2026-12-25, 7-9/11/13/14).

Every test goes through the real FastMCP client and/or `build_state`, over a made-up
10-team, 20-round board with seat 4 (my picks: 4, 17, 24, ..., 197). Nothing here reads a
network, a key or a real league. Tests marked `holds today` pin behaviour that must not move.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard
from audible.draft.live import Pick, my_slot_on_clock, snake_pick_numbers
from audible.draft.service import CockpitService
from audible.draft.urgency import is_last_pick
from audible.server import state as state_mod
from audible.server.mcp import build_mcp
from audible.server.state import build_state
from test_the_call_horizon import _entry

pytestmark = pytest.mark.anyio

SEAT = 4
TEAMS = 10
ROUNDS = 20
MY_PICKS = snake_pick_numbers(SEAT, TEAMS, ROUNDS)
MY_LAST = MY_PICKS[-1]  # 197
TOTAL = TEAMS * ROUNDS


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _one_bye_week(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every made-up player is on team XX, so one bye week for all: my roster then collides
    # with every candidate at a position I already hold.
    monkeypatch.setattr(state_mod, "bye_weeks", lambda season: {"XX": 7})


def _service(
    tmp_path: Path, config: LeagueConfig, made: int, *, seat: int | None = SEAT,
    status: str = "drafting",
) -> CockpitService:
    """`made` picks have been made, in board order, in snake order."""
    svc = CockpitService(config, state_dir=tmp_path, slot_override=seat)
    svc.board = DraftBoard("sleeper_boyfun", [_entry(i) for i in range(1, 221)])
    svc.session.draft_id = "d1"
    svc.session.draft_status = status
    svc.session.slot = seat
    svc.session.slot_source = "override" if seat else "unresolved"
    svc.session.picks = [
        Pick(pick_no=n, round=(n - 1) // TEAMS + 1,
             draft_slot=my_slot_on_clock(n, TEAMS, ROUNDS) or 0, player_id=f"p{n:03d}")
        for n in range(1, made + 1)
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


# The three moments after which I have no pick to make a call for, and the one before them.
NO_PICK_LEFT = [
    pytest.param(MY_LAST, False, id="the-pick-after-my-last"),
    pytest.param(TOTAL, True, id="the-end"),
]


# -- 7: after my last pick -----------------------------------------------------------------


def test_is_last_pick_only_while_exactly_the_last_pick_is_still_to_be_made() -> None:
    assert is_last_pick({"survival_horizon": None, "my_picks_remaining": 1}) is True
    assert is_last_pick({"survival_horizon": None, "my_picks_remaining": 0}) is False
    assert is_last_pick({"survival_horizon": None, "my_picks_remaining": None}) is False
    assert is_last_pick({"survival_horizon": 197, "my_picks_remaining": 1}) is False


@pytest.mark.parametrize(("made", "complete"), NO_PICK_LEFT)
async def test_the_call_names_no_pick_and_says_why(
    tmp_path: Path, sleeper_config: LeagueConfig, made: int, complete: bool
) -> None:
    svc = _service(tmp_path, sleeper_config, made)
    calls = {
        "tool": (await _call(svc, "recommend", limit=5))["the_call"],
        "page": build_state(svc)["the_call"],
    }
    for where, call in calls.items():
        assert call["pick"] is None, where
        assert call["runner_up"] is None, where
        assert "no pick left" in call["why_none"], where
        text = json.dumps(call)
        assert "THIS IS MY LAST PICK" not in text, where
        assert "UNRESOLVED" not in text, where
        assert "not resolved" not in text.lower(), where


@pytest.mark.parametrize(("made", "complete"), NO_PICK_LEFT)
async def test_recommend_is_empty_with_the_reason(
    tmp_path: Path, sleeper_config: LeagueConfig, made: int, complete: bool
) -> None:
    svc = _service(tmp_path, sleeper_config, made)
    body = await _call(svc, "recommend", limit=5)
    assert body["recommendations"] == []
    assert body["my_picks_remaining"] == 0
    assert "no pick left" in body["message"]
    assert body["draft_complete"] is complete
    assert "THIS IS MY LAST PICK" not in json.dumps(body)
    assert "committed to an unfilled" not in json.dumps(body)


async def test_the_call_without_a_seat_at_the_end_still_says_no_pick_left(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """The clock is complete and the seat never resolved: still no pick left, not the text
    about an unresolved seat."""
    svc = _service(tmp_path, sleeper_config, TOTAL, seat=None, status="complete")
    assert "no pick left" in build_state(svc)["the_call"]["why_none"]
    body = await _call(svc, "recommend", limit=5)
    assert body["recommendations"] == []
    assert body["draft_complete"] is True


async def test_my_last_pick_is_still_called_the_last_pick(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: with exactly my last pick still to make, The Call names one and says so."""
    svc = _service(tmp_path, sleeper_config, MY_LAST - 1)
    for call in ((await _call(svc, "recommend", limit=5))["the_call"],
                 build_state(svc)["the_call"]):
        assert call["pick"] is not None
        assert "THIS IS MY LAST PICK" in call["why_now"]
    body = await _call(svc, "recommend", limit=5)
    assert body["recommendations"]
    assert body["my_picks_remaining"] == 1


async def test_the_pick_before_my_last_is_not_the_last_pick(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: two picks left means there is a later pick to measure to."""
    svc = _service(tmp_path, sleeper_config, MY_PICKS[-2] - 1)
    call = build_state(svc)["the_call"]
    assert call["pick"] is not None
    assert "LAST PICK" not in call["why_now"]


async def test_an_unresolved_seat_keeps_its_own_text(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: before the seat resolves The Call still says so and recommend still ranks."""
    svc = _service(tmp_path, sleeper_config, 0, seat=None, status="pre_draft")
    for call in ((await _call(svc, "recommend", limit=5))["the_call"],
                 build_state(svc)["the_call"]):
        assert call["pick"] is not None
        assert "SEAT UNRESOLVED" in call["why_now"]
        assert "no pick left" not in json.dumps(call)
    body = await _call(svc, "recommend", limit=5)
    assert body["recommendations"]
    assert body["my_picks_remaining"] is None


# -- 8: survival with nothing to survive to ------------------------------------------------

NO_HORIZON = [
    pytest.param(0, None, "pre_draft", id="seat-unresolved"),
    pytest.param(MY_LAST - 1, SEAT, "drafting", id="my-last-pick"),
    pytest.param(MY_LAST, SEAT, "drafting", id="after-my-last-pick"),
    pytest.param(TOTAL, SEAT, "complete", id="draft-over"),
]


@pytest.mark.parametrize(("made", "seat", "status"), NO_HORIZON)
async def test_survival_pct_is_null_without_a_later_pick(
    tmp_path: Path, sleeper_config: LeagueConfig, made: int, seat: int | None, status: str
) -> None:
    svc = _service(tmp_path, sleeper_config, made, seat=seat, status=status)
    best = await _call(svc, "best_available", limit=5)
    rec = await _call(svc, "recommend", limit=5)
    lookup = await _call(svc, "player_lookup", name=best["players"][0]["name"])
    rows = best["players"] + rec["recommendations"] + lookup["matches"]
    assert rows
    for row in rows:
        assert row["survival_pct"] is None, row["name"]
        assert row["priced_by_market"] is True, row["name"]  # keeps its meaning
        assert row["survives_by"] is None, row["name"]


async def test_survival_pct_is_a_number_with_a_later_pick(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: a priced player with a later pick of mine to measure to keeps his figure."""
    svc = _service(tmp_path, sleeper_config, 3)
    rows = (await _call(svc, "best_available", limit=5))["players"]
    assert all(isinstance(r["survival_pct"], int) for r in rows)


# -- 9, 11: the order and what it says about itself ----------------------------------------


def _state_rows(svc: CockpitService) -> dict[str, dict[str, Any]]:
    return {p["id"]: p for p in build_state(svc)["best_available"]}


async def test_every_row_carries_the_numbers_it_was_ordered_by(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 59)
    state = _state_rows(svc)
    best = await _call(svc, "best_available", limit=25)
    rec = await _call(svc, "recommend", limit=25)
    top = best["players"][0]["name"]
    lookup = await _call(svc, "player_lookup", name=top)
    compare = await _call(svc, "compare", names=[top, best["players"][1]["name"]])
    rows = best["players"] + rec["recommendations"] + lookup["matches"] + compare["players"]
    for row in rows:
        want = state[row["id"]]
        for key in ("effective_score", "marginal_start_factor", "bye_conflict_penalty"):
            assert key in row, key
            assert row[key] == want[key], (row["name"], key)


async def test_a_row_the_page_never_scored_carries_null(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 59)
    state = _state_rows(svc)
    deep = [e for e in svc.board.entries if e.position == "WR" and e.player_id not in state][-1]
    row = (await _call(svc, "player_lookup", name=deep.name))["matches"][0]
    for key in ("effective_score", "marginal_start_factor", "bye_conflict_penalty"):
        assert row[key] is None, key


async def test_reason_names_the_bye_collision_and_the_depth_discount_with_numbers(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 59)
    state = _state_rows(svc)
    rows = (await _call(svc, "recommend", limit=25))["recommendations"]
    bye_rows = [r for r in rows if state[r["id"]]["bye_conflict_penalty"] > 0]
    depth_rows = [r for r in rows if state[r["id"]]["marginal_start_factor"] < 1]
    assert bye_rows and depth_rows, "the board must exercise both"
    for row in bye_rows:
        penalty = state[row["id"]]["bye_conflict_penalty"]
        assert "bye" in row["reason"], row["name"]
        assert f"{penalty:.2f}" in row["reason"], row["name"]
    for row in depth_rows:
        factor = state[row["id"]]["marginal_start_factor"]
        assert "depth" in row["reason"], row["name"]
        assert f"{factor:.2f}" in row["reason"], row["name"]
    for row in rows:
        s = state[row["id"]]
        if s["bye_conflict_penalty"] == 0:
            assert "bye" not in row["reason"], row["name"]
        if s["marginal_start_factor"] >= 1:
            assert "depth" not in row["reason"], row["name"]


@pytest.mark.parametrize(("made", "forced"), [(59, False), (MY_LAST - 1, True)])
async def test_basis_says_what_the_ordering_does(
    tmp_path: Path, sleeper_config: LeagueConfig, made: int, forced: bool
) -> None:
    body = await _call(_service(tmp_path, sleeper_config, made), "recommend", limit=5)
    basis = body["basis"].lower()
    assert ("committed to an unfilled" in basis) is forced
    assert "tiebreaker" not in basis
    assert "need as the" not in basis
    assert "grab-now" in basis or "grab now" in basis
    assert "depth" in basis and "bye" in basis
    assert "vorp rank" in basis
    assert "kicker or defence" in basis


# -- 13: two rules for a run, each saying its own ------------------------------------------


def _picks_by_position(svc: CockpitService, positions: list[str]) -> None:
    """The made-up picks are, in order, one board player per listed position."""
    used: set[str] = set()
    picks = []
    for i, pos in enumerate(positions, start=1):
        e = next(e for e in svc.board.entries if e.position == pos and e.player_id not in used)
        used.add(e.player_id)
        picks.append(Pick(pick_no=i, round=(i - 1) // TEAMS + 1,
                          draft_slot=my_slot_on_clock(i, TEAMS, ROUNDS) or 0,
                          player_id=e.player_id))
    svc.session.picks = picks
    svc._invalidate()


async def test_each_run_rule_says_its_own_window_and_rule(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 0)
    # Newest last: 3 WR in the last 8 and 4 WR in the last 10; 3 RB.
    _picks_by_position(svc, ["WR", "TE", "QB", "WR", "RB", "RB", "WR", "WR", "RB", "TE"])
    picks = await _call(svc, "recent_picks")
    rec = await _call(svc, "recommend", limit=1)
    # The two rules are kept (holds today): 3-of-10 against half-of-8-and-at-least-3.
    assert [r["position"] for r in picks["runs"]] == ["WR", "RB"]
    assert rec["run"]["run_position"] is None
    # ...and each names its own window and rule.
    assert "10" in picks["runs_rule"] and "3" in picks["runs_rule"]
    for row in picks["runs"]:
        assert "10" in row["rule"]
    assert "8" in rec["run"]["rule"] and "half" in rec["run"]["rule"]
    assert rec["run"]["rule"] != picks["runs_rule"]


async def test_no_run_text_names_more_picks_than_have_been_made(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 0)
    _picks_by_position(svc, ["WR", "WR", "WR"])
    picks = await _call(svc, "recent_picks")
    rec = await _call(svc, "recommend", limit=1)
    page = build_state(svc)
    texts = [r["text"] for r in picks["runs"]] + [r["text"] for r in page["runs"]]
    texts.append(rec["run"]["advice"])
    assert len(texts) == 3 and all(texts)
    for text in texts:
        assert re.findall(r"last (\d+)", text) == ["3"], text
    # The page's rows keep their meaning: position, count, window of the rule.
    assert page["runs"][0]["position"] == "WR"
    assert page["runs"][0]["count"] == 3
    assert page["runs"][0]["window"] == state_mod.RUN_WINDOW


# -- 14: the start of the draft ------------------------------------------------------------


async def test_draft_started_once_any_pick_exists_by_hand(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 0, seat=None, status="pre_draft")
    assert (await _call(svc, "draft_status"))["draft_started"] is False  # holds today
    for n in range(1, 4):
        await _call(svc, "mark_taken", player_id=f"p{n:03d}")
    body = await _call(svc, "draft_status")
    assert body["current_pick"] == 4
    assert body["draft_started"] is True
    # The page's own flag keeps its meaning (holds today).
    assert build_state(svc)["draft"]["started"] is False


async def test_draft_started_once_a_synced_pick_exists_before_the_status_moves(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _service(tmp_path, sleeper_config, 5, status="pre_draft")
    assert (await _call(svc, "draft_status"))["draft_started"] is True
    assert build_state(svc)["draft"]["started"] is False


async def test_draft_started_follows_the_status_with_no_picks(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today."""
    svc = _service(tmp_path, sleeper_config, 0, status="drafting")
    assert (await _call(svc, "draft_status"))["draft_started"] is True
