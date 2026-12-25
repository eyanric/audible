"""What the MCP tools say must not be more than they know (review 2026-12-25, mcp-answers, 1-9).

One group per finding, through the real in-memory FastMCP client over made-up boards (nothing
here reads a network, a key, a cookie or a real league). The review's own reproductions ran on
the pinned QA boards; these use the repository's test boards and reproduce the same defect.
Tests marked `holds today` pass on the code before the fix and pin what the fix must not move.
"""

from __future__ import annotations

import dataclasses
import os
import time
from pathlib import Path
from typing import Any

import pytest

from audible.adapters import cache as cache_mod
from audible.config import LeagueConfig
from audible.draft.board import DraftBoard
from audible.draft.live import Pick, my_slot_on_clock, unfilled_slots
from audible.draft.service import PICK_SILENCE_S, CockpitService
from audible.draft.usage import UsageTable
from audible.server import state as state_mod
from audible.server.state import build_state
from test_mcp import _call
from test_mcp_answers import SEAT, TEAMS
from test_mcp_answers import _service as _answers_service
from test_mcp_names import DRAFTED
from test_mcp_names import _service as _names_service

pytestmark = pytest.mark.anyio

DAY = 86400.0


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _own_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A cache folder that is empty, so the board's data age never reads the live one."""
    root = tmp_path / "cache"
    monkeypatch.setattr(cache_mod, "DEFAULT_CACHE_DIR", root)
    getattr(state_mod, "_MISSING_LOGGED", set()).clear()
    return root


@pytest.fixture
def service(tmp_path: Path, sleeper_config: LeagueConfig) -> CockpitService:
    """BoyFun, seat 4, 20 picks in (p001..p020), named players on the board."""
    return _names_service(tmp_path / "state", sleeper_config)


@pytest.fixture
def espn_service(tmp_path: Path, espn_config: LeagueConfig) -> CockpitService:
    return _names_service(tmp_path / "state", espn_config)


NINE: list[tuple[str, dict[str, Any]]] = [
    ("draft_status", {}), ("best_available", {}), ("recommend", {}), ("my_roster", {}),
    ("recent_picks", {}), ("player_lookup", {"name": "Player 050"}),
    ("compare", {"names": ["Player 050", "Player 051"]}),
    ("mark_taken", {"player_id": "p090"}), ("undo_taken", {}),
]


def _freeze_clock(monkeypatch: pytest.MonkeyPatch) -> float:
    """One moment for the tool and for `build_state`, so their numbers can be equal."""
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    return now


# -- 1: a feed that answers and delivers nothing -------------------------------------------


def _silent(service: CockpitService, now: float, seconds: float) -> None:
    service.session.draft_status = "drafting"
    service.health.last_success = now  # every poll succeeds ...
    service.health.drafting_since = now - 5_000
    service.health.last_pick_change = now - seconds  # ... and no pick has changed the slate


@pytest.mark.parametrize(("tool", "kwargs"), NINE)
async def test_1_every_tool_carries_the_pick_silence_alarm(
    service: CockpitService, monkeypatch: pytest.MonkeyPatch, tool: str, kwargs: dict[str, Any]
) -> None:
    now = _freeze_clock(monkeypatch)
    _silent(service, now, 895.0)
    page = build_state(service)["sync"]
    assert page["picks_stale"] is True and page["status"] == "live"
    body = await _call(service, tool, **kwargs)
    assert body["sync"]["status"] == "live"
    assert body["sync"]["picks_stale"] is True
    assert body["sync"]["picks_silent_s"] == page["picks_silent_s"] == 895.0
    warning = body["sync"]["warning"]
    assert warning and "no pick has arrived for 895" in warning.lower()
    assert "draft is running" in warning.lower()


async def test_1_the_words_fit_a_draft_that_never_delivered_its_first_pick(
    service: CockpitService, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = _freeze_clock(monkeypatch)
    service.session.picks = []
    service.health.last_pick_change = None
    service.health.drafting_since = now - (PICK_SILENCE_S + 100)
    service.health.last_success = now
    body = await _call(service, "draft_status")
    assert body["sync"]["picks_stale"] is True
    assert "no pick has arrived" in body["sync"]["warning"].lower()


async def test_1_a_failing_poll_keeps_its_own_warning_beside_the_silence(
    service: CockpitService, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = _freeze_clock(monkeypatch)
    _silent(service, now, 400.0)
    service.health.last_success = now - 45
    body = await _call(service, "recommend")
    warning = body["sync"]["warning"]
    assert body["sync"]["status"] == "failing"
    assert "unconfirmed" in warning and "no pick has arrived" in warning.lower()


async def test_1_a_quiet_feed_inside_the_limit_says_nothing(
    service: CockpitService, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = _freeze_clock(monkeypatch)
    _silent(service, now, 10.0)
    body = await _call(service, "draft_status")
    assert body["sync"]["picks_stale"] is False
    assert body["sync"]["picks_silent_s"] == 10.0
    assert body["sync"]["warning"] is None


# -- 5: the board's data age and the degraded usage context --------------------------------


def _old_player_list(root: Path, days: float) -> None:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "sleeper_players_nfl.json"
    path.write_text("{}", encoding="utf-8")
    then = time.time() - days * DAY
    os.utime(path, (then, then))


@pytest.mark.parametrize(("tool", "kwargs"), NINE)
async def test_5_every_tool_carries_the_data_age_and_the_degraded_usage(
    service: CockpitService, _own_cache: Path, monkeypatch: pytest.MonkeyPatch,
    tool: str, kwargs: dict[str, Any],
) -> None:
    _old_player_list(_own_cache, 30)
    service.usage = UsageTable({}, {}, ("snap counts", "depth charts"))
    _freeze_clock(monkeypatch)
    page = build_state(service)
    assert page["data"]["stale"] is True
    body = await _call(service, tool, **kwargs)
    sync = body["sync"]
    for key in ("stale", "oldest_days", "oldest_input"):
        assert sync[key] == page["data"][key], key
    assert sync["usage_degraded"] == page["usage_degraded"] == ["snap counts", "depth charts"]
    warning = sync["warning"].lower()
    assert "30.0 days old" in warning and "sleeper player list" in warning
    assert "snap counts" in warning and "depth charts" in warning


async def test_5_fresh_inputs_and_whole_usage_say_nothing(
    service: CockpitService, _own_cache: Path
) -> None:
    _old_player_list(_own_cache, 1)
    service.usage = UsageTable({}, {}, ())
    body = await _call(service, "best_available")
    assert body["sync"]["stale"] is False
    assert body["sync"]["usage_degraded"] == []
    assert body["sync"]["warning"] is None


async def test_5_with_no_board_usage_degraded_is_null_not_empty(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    cold = CockpitService(sleeper_config, state_dir=tmp_path)
    for tool in ("draft_status", "mark_taken"):
        kwargs = {"player_id": "x"} if tool == "mark_taken" else {}
        body = await _call(cold, tool, **kwargs)
        assert "usage_degraded" in body["sync"]
        assert body["sync"]["usage_degraded"] is None


# -- 2: no board: hand entry still works, and the answer says nothing was checked ----------


async def test_2_with_no_board_mark_taken_still_records_and_says_it_checked_nothing(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    cold = CockpitService(sleeper_config, state_dir=tmp_path)
    body = await _call(cold, "mark_taken", player_id="Jahmyr Gibbs")
    assert body["changed"] is True  # hand entry is the only way in without a board
    assert [p.player_id for p in cold.session.manual_picks] == ["Jahmyr Gibbs"]
    assert body["board_ready"] is False
    assert "not checked against any board" in body["note"]


async def test_2_with_no_board_undo_taken_says_it_checked_nothing(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    cold = CockpitService(sleeper_config, state_dir=tmp_path)
    await _call(cold, "mark_taken", player_id="zzz")
    body = await _call(cold, "undo_taken", player_id="zzz")
    assert body["undone"] == "zzz"
    assert body["board_ready"] is False
    assert "not checked against any board" in body["note"]


async def test_2_with_a_board_the_two_tools_add_no_board_key_holds_today(
    service: CockpitService,
) -> None:
    marked = await _call(service, "mark_taken", player_id="p050")
    undone = await _call(service, "undo_taken", player_id="p050")
    assert "board_ready" not in marked and "board_ready" not in undone
    assert "checked" not in marked["note"] and "checked" not in undone["note"]


# -- 3: an off-board mark under the name of a player who is on the board -------------------


@pytest.mark.parametrize("text", [
    "Kenneth Walker", "kenneth  walker iii", "Kenneth Walker Jr.",  # Walker: id p022
])
async def test_3_off_board_with_a_board_players_name_is_refused_with_his_id(
    service: CockpitService, text: str
) -> None:
    before = (await _call(service, "draft_status"))["current_pick"]
    body = await _call(service, "mark_taken", player_id=text, off_board=True)
    assert body["changed"] is False
    assert "p022" in body["note"]
    assert "team or position" in body["note"]
    assert service.session.manual_picks == []
    assert (await _call(service, "draft_status"))["current_pick"] == before


@pytest.mark.parametrize(("text", "code_id"), [
    ("Denver Broncos", "p036"), ("Broncos", "p036"), ("Denver", "p036"), ("DEN", "p036"),
    ("Denver D/ST", "p036"),
])
async def test_3_off_board_with_a_defence_by_city_nickname_or_code_is_refused(
    service: CockpitService, text: str, code_id: str
) -> None:
    body = await _call(service, "mark_taken", player_id=text, off_board=True)
    assert body["changed"] is False
    assert code_id in body["note"]
    assert service.session.manual_picks == []


async def test_3_off_board_with_a_name_a_drafted_board_player_has_is_refused_too(
    service: CockpitService,
) -> None:
    """Josh Allen (p003) went at pick 3 and Josh Allen (LB, p028) is still there: a name on
    the board is refused, with every id that fits."""
    body = await _call(service, "mark_taken", player_id="Josh Allen", off_board=True)
    assert body["changed"] is False
    assert "p003" in body["note"] and "p028" in body["note"]


@pytest.mark.parametrize("text", ["Rookie Rodriguez", "Kenneth", "Josh Allen LB", "Walker SEA"])
async def test_3_off_board_with_a_name_no_board_player_has_is_recorded(
    service: CockpitService, text: str
) -> None:
    """A partial hit does not refuse, and a name plus team or position is another player."""
    body = await _call(service, "mark_taken", player_id=text, off_board=True)
    assert body["changed"] is True
    assert "off-board" in body["note"]
    assert [p.player_id for p in service.session.manual_picks] == [text]


async def test_3_off_board_with_a_board_id_is_recorded_as_today(
    service: CockpitService,
) -> None:
    body = await _call(service, "mark_taken", player_id="p050", off_board=True)
    assert body["changed"] is True
    assert body["note"] == "marked unavailable locally"


# -- 6: undo of an earlier mark re-seats the later ones ------------------------------------


async def _mark(service: CockpitService, *ids: str) -> None:
    for i in ids:
        assert (await _call(service, "mark_taken", player_id=i))["changed"] is True


async def test_6_undo_of_an_earlier_mark_names_who_moved_and_where(
    service: CockpitService,
) -> None:
    await _mark(service, "p050", "p051", "p052", "p053")  # picks 21..24, seats 1, 2, 3, 4
    seat4 = my_slot_on_clock(DRAFTED + 4, 10, service.session.rounds)
    assert seat4 == 4
    body = await _call(service, "undo_taken", player_id="p050")
    note = body["note"]
    assert body["undone"] == "p050"
    assert note.startswith("Player 050 is available again")
    # each later player, with the pick and seat he has now
    assert "Player 051 is now pick 21 (seat 1)" in note
    assert "Player 052 is now pick 22 (seat 2)" in note
    assert "Player 053 is now pick 23 (seat 3)" in note
    assert "p051" not in note.replace("Player 051", "")  # names, not ids
    # and it is true: nothing of mine is left in what moved
    mine = [p for p in service.session.effective_picks() if p.draft_slot == 4]
    assert [p.player_id for p in mine if p.pick_no > DRAFTED] == []


async def test_6_the_note_marks_the_one_that_landed_on_my_seat(
    service: CockpitService,
) -> None:
    await _mark(service, "p050", "p051", "p052", "p053", "p054")  # 21..25; 24 is mine
    body = await _call(service, "undo_taken", player_id="p051")
    # p052 -> 22 (seat 2), p053 -> 23 (seat 3), p054 -> 24 (seat 4 = mine)
    assert "Player 054 is now pick 24 (seat 4, mine)" in body["note"]
    assert "(seat 3)" in body["note"] and "mine" not in body["note"].split("Player 053")[1][:30]


async def test_6_undo_of_the_last_mark_says_only_the_name(service: CockpitService) -> None:
    await _mark(service, "p050", "p051")
    body = await _call(service, "undo_taken")
    assert body["note"] == "Player 051 is available again"
    explicit = await _call(service, "undo_taken", player_id="p050")
    assert explicit["note"] == "Player 050 is available again"


async def test_6_an_off_board_name_is_named_as_typed(service: CockpitService) -> None:
    await _call(service, "mark_taken", player_id="Rookie Rodriguez", off_board=True)
    body = await _call(service, "undo_taken")
    assert body["note"] == "Rookie Rodriguez is available again"


# -- 4: an unresolved seat is unknown, not an empty roster ---------------------------------


@pytest.fixture
def unseated(service: CockpitService) -> CockpitService:
    service.session.slot = None
    service.session.slot_source = "unresolved"
    return service


async def test_4_my_roster_says_the_seat_is_not_known(unseated: CockpitService) -> None:
    body = await _call(unseated, "my_roster")
    assert body["seat_resolved"] is False
    note = body["seat_note"].lower()
    assert "seat is not known" in note and "nothing can be said about my roster" in note
    assert {"slots", "unfilled", "starters_complete", "sync"} <= set(body)  # the keys stay
    assert body["slots"] and body["unfilled"]  # the lineup's shape is still listed


async def test_4_recommend_and_draft_status_say_the_seat_is_not_known(
    unseated: CockpitService,
) -> None:
    for tool in ("recommend", "draft_status"):
        body = await _call(unseated, tool)
        assert body["seat_resolved"] is False, tool
        assert "seat is not known" in body["seat_note"].lower(), tool
        assert "unfilled_starting_slots" in body, tool


async def test_4_basis_never_claims_more_picks_than_empty_slots_without_a_seat(
    unseated: CockpitService,
) -> None:
    body = await _call(unseated, "recommend", limit=5)
    assert body["slack_picks"] is None
    basis = body["basis"].lower()
    assert "more picks than empty slots" not in basis
    assert "seat is not known" in basis


async def test_4_a_row_makes_no_claim_about_my_roster_but_keeps_fills_a_need(
    unseated: CockpitService,
) -> None:
    rows = (await _call(unseated, "recommend", limit=5))["recommendations"]
    assert rows and any(r["fills_a_need"] for r in rows)
    for row in rows:
        assert "fills an unfilled starting slot" not in row["reason"]
        assert "bench depth" not in row["reason"]
        assert "seat" in row["reason"].lower()


async def test_4_fills_a_need_is_documented_as_the_lineups_shape(
    unseated: CockpitService,
) -> None:
    from fastmcp import Client

    from audible.server.mcp import build_mcp
    async with Client(build_mcp(unseated)) as client:
        tools = {t.name: (t.description or "") for t in await client.list_tools()}
    assert "fills_a_need" in tools["recommend"]
    assert "lineup" in tools["recommend"].lower()


async def test_4_with_a_seat_the_words_are_the_old_ones(
    service: CockpitService,
) -> None:
    body = await _call(service, "recommend", limit=3)
    assert body["seat_resolved"] is True and body["seat_note"] is None
    assert "more picks than empty slots" in body["basis"]
    assert all("fills an unfilled starting slot" in r["reason"]
               or "bench depth" in r["reason"] for r in body["recommendations"])
    roster = await _call(service, "my_roster")
    assert roster["seat_resolved"] is True and roster["seat_note"] is None


# -- 8: all candidates fill nothing while every pick is committed --------------------------


def _my_starters_filled_but_one(svc: CockpitService, made: int) -> None:
    """`made` picks in board order, except that my seat takes the best player who fills a
    slot still open -- so by pick 188 only DEF is open, and this board has no DEF row."""
    rounds = svc.session.rounds
    taken: set[str] = set()
    mine: list[Any] = []
    picks: list[Pick] = []
    for n in range(1, made + 1):
        seat = my_slot_on_clock(n, TEAMS, rounds) or 0
        pool = [e for e in svc.board.entries if e.player_id not in taken]
        choice = pool[0]
        if seat == SEAT:
            need = {p for slot in unfilled_slots(mine, svc.config)
                    for p in svc.config.slot_eligibility[slot]}
            choice = next((e for e in pool if e.eligible_positions & need), pool[0])
            mine.append(choice)
        taken.add(choice.player_id)
        picks.append(Pick(pick_no=n, round=(n - 1) // TEAMS + 1, draft_slot=seat,
                          player_id=choice.player_id))
    svc.session.picks = picks
    svc._invalidate()


async def test_8_basis_says_nobody_fills_the_open_slots_and_names_them(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _answers_service(tmp_path, sleeper_config, 0)
    _my_starters_filled_but_one(svc, 188)
    body = await _call(svc, "recommend", limit=5)
    assert body["unfilled_starting_slots"] == ["DEF"] and body["slack_picks"] == 0
    assert body["recommendations"]
    assert not any(r["fills_a_need"] for r in body["recommendations"])
    basis = body["basis"]
    assert "only players who fill one are considered" not in basis
    assert "no candidate fills" in basis
    for slot in body["unfilled_starting_slots"]:
        assert slot in basis


async def test_8_forced_with_a_candidate_that_fills_keeps_its_words_holds_today(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _answers_service(tmp_path, sleeper_config, 0)
    _my_starters_filled_but_one(svc, 188)  # DEF open, and no DEF on the board yet ...
    entries = list(svc.board.entries)
    entries[200] = dataclasses.replace(  # ... then a defence appears: the DEF slot has a filler
        entries[200], name="DEN", position="DEF", team="DEN",
        eligible_positions=frozenset({"DEF"}),
    )
    svc.board = DraftBoard(svc.board.league_key, entries)
    svc._invalidate()
    body = await _call(svc, "recommend", limit=5)
    assert body["slack_picks"] == 0
    assert any(r["fills_a_need"] for r in body["recommendations"])
    assert "only players who fill one are considered" in body["basis"]


# -- 7: `value` is a rank gap; `vorp` is the points the order uses --------------------------


async def test_7_every_row_that_carries_value_also_carries_vorp_in_points(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _answers_service(tmp_path, sleeper_config, 59)
    page = {p["id"]: p for p in build_state(svc)["best_available"]}
    best = await _call(svc, "best_available", limit=25)
    rec = await _call(svc, "recommend", limit=25)
    top = best["players"][0]["name"]
    lookup = await _call(svc, "player_lookup", name=top)
    compare = await _call(svc, "compare", names=[top, best["players"][1]["name"]])
    rows = best["players"] + rec["recommendations"] + lookup["matches"] + compare["players"]
    assert rows
    for row in rows:
        assert "value" in row and "vorp" in row, row["name"]
        assert row["vorp"] == page[row["id"]]["vorp"], row["name"]
        assert row["value"] == page[row["id"]]["value"], row["name"]  # the gap is unchanged


async def test_7_the_order_can_be_reproduced_from_the_row(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _answers_service(tmp_path, sleeper_config, 59)
    rows = (await _call(svc, "recommend", limit=25))["recommendations"]
    scored = [r for r in rows if r["effective_score"] is not None and not r["grab_now"]
              and r["bye_conflict_penalty"] is not None]
    assert scored
    for r in scored:
        want = max(0.0, r["vorp"]) * r["marginal_start_factor"] - r["bye_conflict_penalty"]
        assert abs(want - r["effective_score"]) < 0.01, r["name"]


async def test_7_the_docstrings_say_what_value_and_vorp_are(service: CockpitService) -> None:
    from fastmcp import Client

    from audible.server.mcp import build_mcp
    async with Client(build_mcp(service)) as client:
        tools = {t.name: (t.description or "").lower() for t in await client.list_tools()}
    for name in ("best_available", "recommend", "player_lookup", "compare"):
        text = tools[name]
        assert "`value`" in text and "places" in text, name
        assert "`vorp`" in text and "points" in text, name


async def test_7_reason_says_vorp_where_it_means_vorp(
    tmp_path: Path, sleeper_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One bye week for every made-up player, so my roster collides with candidates.
    monkeypatch.setattr(state_mod, "bye_weeks", lambda season: {"XX": 7})
    svc = _answers_service(tmp_path, sleeper_config, 59)
    rows = (await _call(svc, "recommend", limit=25))["recommendations"]
    texts = [r["reason"] for r in rows if r["marginal_start_factor"] < 1]
    texts += [r["reason"] for r in rows if (r["bye_conflict_penalty"] or 0) > 0]
    assert texts
    for text in texts:
        assert "of his value" not in text and "off his value" not in text
    assert any("of his VORP" in t for t in texts)
    assert any("points off his VORP" in t for t in texts)


# -- 9: a typed team code is a whole word, never across two words --------------------------


@pytest.fixture
def code_service(service: CockpitService) -> CockpitService:
    """Across-the-boundary names: `Pat Bryant` (patbryant has `tb`), `Thomas Fidone` (`sf`),
    and the defences TB and SF; plus `Jacoby Brissett` and `Parker Washington`."""
    entries = {e.player_id: e for e in service.board.entries}

    def put(pid: str, name: str, pos: str, team: str) -> None:
        entries[pid] = dataclasses.replace(
            entries[pid], name=name, position=pos, team=team,
            eligible_positions=frozenset({pos}),
        )

    put("p007", "Pat Bryant", "WR", "XX")  # drafted at pick 7
    put("p041", "Thomas Fidone", "TE", "XX")
    put("p042", "TB", "DEF", "TB")
    put("p043", "SF", "DEF", "SF")
    put("p044", "Jacoby Brissett", "QB", "XX")
    put("p045", "Parker Washington", "WR", "XX")
    service.board = DraftBoard(service.board.league_key, [entries[k] for k in sorted(entries)])
    service._invalidate()
    return service


async def test_9_a_code_finds_the_defence_and_no_namesake_across_a_word_boundary(
    code_service: CockpitService,
) -> None:
    for code in ("TB", "SF", "tb"):
        body = await _call(code_service, "player_lookup", name=code)
        assert [m["name"] for m in body["matches"]] == [code.upper()], code
        assert body["already_drafted"] == [], code
        assert "note" not in body, code


async def test_9_compare_does_not_list_a_drafted_player_as_the_codes_namesake(
    code_service: CockpitService,
) -> None:
    body = await _call(code_service, "compare", names=["TB", "Player 060"])
    entry = next(c for c in body["chosen_among"] if c["asked"] == "TB") \
        if body["chosen_among"] else None
    assert entry is None or entry["also_drafted"] == []
    assert [p["name"] for p in body["players"]][0] == "TB"


async def test_9_a_text_that_begins_a_name_still_finds_him(code_service: CockpitService) -> None:
    jac = await _call(code_service, "player_lookup", name="Jac")
    assert "Jacoby Brissett" in [m["name"] for m in jac["matches"]]
    den = await _call(code_service, "player_lookup", name="Den")
    assert [m["name"] for m in den["matches"]][:2] == ["DEN", "Denzel Ward"]


async def test_9_a_code_that_is_a_whole_word_of_a_name_still_finds_him(
    code_service: CockpitService,
) -> None:
    entries = list(code_service.board.entries)
    entries[70] = dataclasses.replace(entries[70], name="Mike TB Smith")
    code_service.board = DraftBoard(code_service.board.league_key, entries)
    code_service._invalidate()
    body = await _call(code_service, "player_lookup", name="TB")
    assert [m["name"] for m in body["matches"]] == ["TB", "Mike TB Smith"]


async def test_9_a_city_or_nickname_still_finds_a_player_holds_today(
    code_service: CockpitService,
) -> None:
    body = await _call(code_service, "player_lookup", name="Washington")
    assert "Parker Washington" in [m["name"] for m in body["matches"]]


async def test_9_a_name_across_a_boundary_is_still_a_partial_for_a_non_code_holds_today(
    code_service: CockpitService,
) -> None:
    body = await _call(code_service, "player_lookup", name="Hines")
    assert [m["name"] for m in body["matches"]] == ["Josh Hines-Allen"]

