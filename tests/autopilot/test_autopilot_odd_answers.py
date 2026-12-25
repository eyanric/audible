"""Odd ESPN answers the autopilot used to misread in silence, and what it does now.

docs/reviews/espn-reads-2026-12-25.md:
  F1   a listed game with no usable date is a game at an unknown time, not a bye
  F2   a free-agent read with no players is an error, as the draft pool's is
  F3   an unknown or missing matchup tier keeps the lineup read-only AND says so
  F4   an unknown injury status and an unreplaced unstartable starter reach a notice
  F10a a starter ESPN has not locked whose game the cached schedule says is over: re-read once
docs/reviews/waiver-advice-2026-12-25.md:
  F2   a team defense (negative ESPN id) is read like any other player

Offline, on the repository's fixtures; every name and number is invented test data.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_autopilot_season_end as SE
import test_autopilot_waiver_inputs as WI
import test_autopilot_waiver_service as T
from autopilot_fakes import (
    KICKOFF_MS,
    NOW,
    NOW_MS,
    S2_A,
    SWID_A,
    SWID_B,
    WEEK,
    Net,
    base_roster,
    kickoffs_for,
    make_league,
    minutes,
)
from autopilot_fakes import replace as swap

from audible.adapters.espn import (
    EspnAdapter,
    EspnDataError,
    ProSchedule,
    build_waiver_body,
    parse_free_agents,
    parse_league_week,
    parse_pool_statuses,
    parse_pro_schedule,
)
from audible.autopilot import waiver_inputs as wi
from audible.autopilot import waiver_service as ws
from audible.autopilot.lineup import solve_lineup
from audible.autopilot.run import LineupOptions, run_lineup
from audible.autopilot.waivers import add_candidates, drop_candidates

Run = Callable[..., int]
MakeNet = Callable[..., Net]

DAVIS = "espn_davis_drive"
GREEN = "espn_green_hope"
DAVIS_NAME = "Davis Drive Alumni FF League"
HOUR = 3_600_000


def _first(notice: str) -> str:
    return notice.split("\n", 1)[0]


def _undate(net: Net, team: int, how: str, week: int = WEEK) -> Net:
    """The team's game of *week* is listed but its ``date`` is missing, null or a string."""
    t = next(t for t in net.schedule["settings"]["proTeams"] if t["id"] == team)
    games = t["proGamesByScoringPeriod"].setdefault(
        str(week), [{"id": 90000 + week, "scoringPeriodId": week}]
    )
    if how == "missing":
        games[0].pop("date", None)
    elif how == "null":
        games[0]["date"] = None
    else:
        games[0]["date"] = str(KICKOFF_MS)
    return net


def _no_tier(league: Any) -> None:
    for item in league.week["schedule"]:
        if item["matchupPeriodId"] == league.week["status"]["currentMatchupPeriod"] and (
            league.team_id in (item["home"]["teamId"], item["away"]["teamId"])
        ):
            item.pop("playoffTierType", None)


def _moves_and_odd(notices: list[str]) -> tuple[str, str]:
    """The moves notice and the other one, whichever was sent first."""
    assert len(notices) == 2
    moves = [n for n in notices if "lineup move" in _first(n)]
    odd = [n for n in notices if "lineup move" not in _first(n)]
    assert len(moves) == len(odd) == 1
    return moves[0], odd[0]


def _notified(state_dir: Path) -> dict[str, Any]:
    return json.loads((state_dir / "notified.json").read_text(encoding="utf-8"))


# === F1: a game with no usable date is not a bye ================================================


@pytest.mark.parametrize("how", ["missing", "null", "string"])
def test_f1_a_healthy_starter_on_a_game_with_no_date_stays_and_is_reported(
    make_net: MakeNet, run: Run, how: str
) -> None:
    net = _undate(make_net(make_league()), 3, how)  # Fixture RB One's team

    assert run(net, DAVIS, apply=True) == 0

    assert net.posts == []  # he was benched as "bye" for RB Three
    assert len(net.relay) == 1
    first = _first(net.relay[0])
    assert "Fixture RB One" in first and "week 16" in first
    assert first.startswith(f"Audible {DAVIS_NAME}: ")


def test_f1_an_out_starter_on_a_game_with_no_date_is_still_replaced(
    make_net: MakeNet, run: Run
) -> None:
    league = make_league().edit(201, status="OUT")
    net = _undate(make_net(league), 3, "missing")

    assert run(net, DAVIS, apply=True) == 0

    assert [(i["playerId"], i["toLineupSlotId"]) for i in net.posts[0][1]["items"]] == [
        (201, 20), (203, 2),
    ]
    moves, odd = _moves_and_odd(net.relay)  # the moves notice names its players (F5)
    assert _first(moves) == (
        f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: "
        "Fixture RB One out, Fixture RB Three in"
    )
    assert "unknown" not in moves.lower()
    assert "Fixture RB One" in _first(odd) and "week 16" in _first(odd)


def test_f1_an_out_starter_ESPN_has_locked_is_left_where_he_is(
    make_net: MakeNet, run: Run
) -> None:
    league = make_league().edit(201, status="OUT", locked=True)
    net = _undate(make_net(league), 3, "null")
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []


def test_f1_a_bench_player_on_a_game_with_no_date_is_not_promoted(
    make_net: MakeNet, run: Run
) -> None:
    league = make_league().edit(304, proj=30.0)  # Fixture WR Four, bench, far above the FLEX
    net = _undate(make_net(league), 10, "missing")
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    assert len(net.relay) == 1 and "Fixture WR Four" in _first(net.relay[0])


def test_f1_control_the_same_bench_player_with_a_date_is_promoted(
    make_net: MakeNet, run: Run
) -> None:
    net = make_net(make_league().edit(304, proj=30.0))
    assert run(net, DAVIS, apply=True) == 0
    assert [i["playerId"] for i in net.posts[0][1]["items"]] == [303, 304]


@pytest.mark.parametrize("proj", [0.0, 1.0])
def test_f1_a_starter_on_a_game_with_no_date_is_not_moved_for_his_projection(
    make_net: MakeNet, run: Run, proj: float
) -> None:
    # FLEX Fixture WR Three; the bench WR Four (6.0) would beat 1.0, and 0.0 is "projected 0"
    net = _undate(make_net(make_league().edit(303, proj=proj)), 9, "missing")
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    assert len(net.relay) == 1 and "Fixture WR Three" in _first(net.relay[0])


def test_f1_a_later_weeks_game_with_no_date_stops_nothing_and_says_nothing(
    make_net: MakeNet, run: Run
) -> None:
    league = make_league().edit(201, status="OUT")
    net = _undate(make_net(league), 3, "missing", week=17)

    assert run(net, DAVIS, apply=True) == 0

    assert len(net.posts) == 1
    assert [_first(n) for n in net.relay] == [
        f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: "
        "Fixture RB One out, Fixture RB Three in"
    ]


def test_f1_one_line_per_player_in_one_notice_and_never_a_free_agent(
    make_net: MakeNet, run: Run
) -> None:
    net = make_net(make_league())
    _undate(net, 3, "missing")
    _undate(net, 4, "null")  # Fixture RB Two
    _undate(net, 16, "missing")  # a team nobody on the roster plays for
    assert run(net, DAVIS, apply=True) == 0
    (notice,) = net.relay
    assert "(+1 more)" in _first(notice)
    assert "Fixture RB One" in notice and "Fixture RB Two" in notice
    assert notice.count("\n") >= 3


def test_f1_the_schedule_cache_keeps_the_unknown_game_in_its_own_key(
    make_net: MakeNet, run: Run, state_dir: Path
) -> None:
    net = _undate(make_net(make_league()), 3, "missing")
    assert run(net, DAVIS, apply=True) == 0
    cache = json.loads((state_dir / "schedule-2026.json").read_text(encoding="utf-8"))
    # `kickoffs` keeps its shape: team -> {period: epoch ms}, only real kickoffs, so the code
    # that does not know the new key loads this file as before
    assert "16" not in cache["kickoffs"]["3"]
    assert all(
        isinstance(ms, int) for games in cache["kickoffs"].values() for ms in games.values()
    )
    assert cache["unknown_games"] == [[3, 16]]
    assert set(cache) == {"season", "fetched_at_ms", "kickoffs", "unknown_games"}

    # a second run (a new notified.json: Eric was told) reads the cache and still knows
    (state_dir / "notified.json").unlink()
    net.relay.clear()
    assert run(net, DAVIS, apply=True) == 0
    assert net.gets.count("schedule") == 1
    assert net.posts == [] and len(net.relay) == 1


def test_f1_a_cache_file_without_the_new_key_loads_as_before(
    make_net: MakeNet, run: Run, state_dir: Path
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    state_dir.mkdir(parents=True)
    sched = parse_pro_schedule(net.schedule, 2026)
    old = {
        "season": 2026, "fetched_at_ms": NOW_MS - HOUR,
        "kickoffs": {
            str(t): {str(w): ms for w, ms in g.items()} for t, g in sched.kickoffs.items()
        },
    }
    (state_dir / "schedule-2026.json").write_text(json.dumps(old), encoding="utf-8")
    assert run(net, DAVIS, apply=True) == 0
    assert net.gets.count("schedule") == 0 and len(net.posts) == 1


def test_f1_parse_pro_schedule_holds_the_game_apart_from_the_kickoffs() -> None:
    def team(tid: int, games: dict[str, Any]) -> dict[str, Any]:
        return {"id": tid, "proGamesByScoringPeriod": games}

    payload = {"settings": {"proTeams": [
        team(1, {"16": [{"date": 1000}], "17": [{"date": 2000}]}),
        team(2, {"16": [{"scoringPeriodId": 16}], "17": [{"date": 2000}]}),  # no date
        team(3, {"16": [{"date": None}], "17": []}),  # null; and a bye in 17
        team(4, {"16": [{"date": "1000"}], "17": [{"date": 2000}]}),  # a string
        team(5, {"16": [], "17": [{"date": 2000}]}),  # a bye in 16
    ]}}
    schedule = parse_pro_schedule(payload, 2026)  # does not raise
    assert schedule.unknown_games == frozenset({(2, 16), (3, 16), (4, 16)})
    assert schedule.unknown_teams(16) == frozenset({2, 3, 4})
    assert schedule.unknown_teams(17) == frozenset()
    assert schedule.week_kickoffs(16) == {1: 1000, 2: None, 3: None, 4: None, 5: None}
    assert schedule.kickoffs[2] == {17: 2000}  # never a number or None for the unknown game
    assert schedule.all_kickoffs() == [1000, 2000]
    assert ProSchedule(season=2026, kickoffs={}).unknown_games == frozenset()


def test_f1_the_solver_pins_a_player_on_an_unknown_game() -> None:
    roster = swap(base_roster(), 201, injury_status="OUT")
    kick = kickoffs_for(roster)
    kick[201] = None
    # as a bye he is benched for the guard; with the game unknown he is still Out, still replaced
    result = solve_lineup(roster, {0: 1, 2: 2, 4: 2, 6: 1, 16: 1, 17: 1, 23: 1}, WEEK, NOW_MS,
                          kick, unknown_kickoffs=frozenset({201}))
    assert [(m.player_id, m.to_slot) for m in result.moves] == [(201, 20), (203, 2)]
    healthy = swap(base_roster(), 201, proj=0.0)
    again = solve_lineup(healthy, {0: 1, 2: 2, 4: 2, 6: 1, 16: 1, 17: 1, 23: 1}, WEEK, NOW_MS,
                         kick, unknown_kickoffs=frozenset({201}))
    assert again.moves == () and again.unknown_kickoff_ids == (201,)


def test_f1_in_the_waiver_path_a_game_with_no_date_is_neither_an_add_nor_a_drop() -> None:
    import test_autopilot_chain as C

    r = C.roster()
    kick = C.kickoffs_for(r)
    kick[C.FA_TEAM] = C.KICKOFF_MS
    result = C.lineup(r, kick)
    agent = C.fa(9101, "WR", 20.0)
    assert add_candidates([agent], kick, C.NOW_MS) == [agent]  # control: dated, so an add
    # the set decides, whatever time the table still holds for the team
    assert add_candidates([agent], kick, C.NOW_MS, unknown_kickoffs=frozenset({C.FA_TEAM})) == []
    assert drop_candidates(r, result, kick)[C.POS["WR"]].player_id == 305
    assert drop_candidates(r, result, kick, unknown_kickoffs=frozenset({305}))[
        C.POS["WR"]
    ].player_id == 304
    # the chain applies it too
    plan = C.plan([agent], unknown_kickoffs=frozenset({C.FA_TEAM}))
    assert plan.links == ()


class _Spy:
    """``waiver_service.gather`` recording the keyword arguments of every call."""

    def __init__(self, real: Callable[..., Any]) -> None:
        self.real = real
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.real(**kwargs)


def _service_with_unknown_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *teams: int
) -> tuple[T.Rig, _Spy]:
    rig = T.Rig(tmp_path / "state", apply=True)
    real_schedule = rig.e.get_pro_schedule

    def schedule(config: Any) -> ProSchedule:
        return replace(real_schedule(config), unknown_games=frozenset((t, T.WEEK) for t in teams))

    rig.e.get_pro_schedule = schedule  # type: ignore[method-assign]
    spy = _Spy(ws.gather)
    monkeypatch.setattr(ws, "gather", spy)
    return rig, spy


def test_f1_the_service_leaves_an_add_on_an_unknown_game_out_of_the_card_and_the_filing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bob Back (9102) is on pro team 31. The fake schedule also gives that team a time, so only
    # the unknown-game set can leave him out.
    rig, spy = _service_with_unknown_game(tmp_path, monkeypatch, 31)
    rig.pass_()
    assert "Bob Back" not in rig.relay.posts[0]["body"] and "Adam Add" in rig.relay.posts[0]["body"]
    rec = rig.rec()
    # the dropdown re-pick builds from the same inputs
    assert rig.select(rec.ref, T.DROP)["text"]
    assert all("Bob Back" not in json.dumps(e) for e in rig.relay.edits)
    rig.approve()
    rig.drain()

    assert rig.e.posts == [(T.WEEK, T.ADD1, T.DROP)]
    assert [c.get("unknown_kickoffs") for c in spy.calls] == [frozenset({31})] * len(spy.calls)
    assert len(spy.calls) >= 2  # the pass and the filing rebuild
    assert rig.all_unexpected() == []


def test_f1_the_service_solves_and_reads_news_with_the_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Flex Flyer (FLEX, pro team 303) has a game with no time: he stays where he is, so Benchy Wr
    # is not promoted into his slot and stays droppable; Bob Back (pro team 31) is not an add,
    # so no news is read for him and no role factor is looked up for him.
    rig, _ = _service_with_unknown_game(tmp_path, monkeypatch, 31, 303)
    asked: list[int] = []
    rig.service._news = lambda pid: asked.append(pid)  # type: ignore[assignment,return-value]
    rig.pass_()
    inputs = rig.service._leagues[T.DAVIS].inputs
    assert inputs is not None
    assert inputs.unknown_kickoffs == frozenset({31, 303})
    assert inputs.result.moves == () and inputs.result.unknown_kickoff_ids == (303,)
    assert 304 in [e.player_id for e in inputs.build().droppables]
    assert T.ADD2 not in asked and T.ADD1 in asked


def test_f1_the_service_never_offers_a_drop_on_an_unknown_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, _ = _service_with_unknown_game(tmp_path, monkeypatch, T.DROP)  # Ben Benchrb's team
    rig.pass_()
    # Dee Depth (9.0) is the next RB and Adam Add (11.0) is under the 3.0 bar against him
    assert rig.relay.posts == []


# === F2: an empty free-agent read is an error =================================================


def _adapter(body: Any) -> EspnAdapter:
    return EspnAdapter(
        swid=SWID_A, espn_s2=S2_A,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=body)),
    )


@pytest.mark.parametrize(
    "body",
    [
        {"players": []},
        {"messages": ["Unable to process request"], "details": [{"type": "GENERAL"}]},
        {"players": None},
        {"players": "none"},
        {"players": {"a": 1}},
        {},
    ],
)
def test_f2_the_real_adapter_raises_on_a_free_agent_read_with_no_players(body: Any) -> None:
    with pytest.raises(EspnDataError, match="free-agent|free agent|EMPTY|empty"):
        _adapter(body).get_free_agents(WI.CONFIG, WEEK)


def test_f2_a_pool_whose_players_none_qualifies_is_not_an_error() -> None:
    rostered = {"id": 77, "status": "ONTEAM", "onTeamId": 3, "player": {"id": 77}}
    pool = _adapter({"players": [rostered]}).get_free_agents(WI.CONFIG, WEEK)
    assert (pool.agents, pool.read) == ((), 0)


def test_f2_the_service_tells_eric_once_not_every_pass(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state")

    def empty(config: Any, week: int, weeks: Any = ()) -> Any:
        raise EspnDataError("ESPN returned no players for the free-agent read.")

    rig.e.get_free_agents = empty  # type: ignore[method-assign]
    rig.pass_()
    rig.pass_()
    rig.pass_()
    errors = [t for t in rig.notify.texts if "error EspnDataError" in _first(t)]
    assert len(errors) == 1
    assert rig.relay.posts == []  # and no card from nothing
    assert rig.all_unexpected() == []


# === F3: an unknown or missing matchup tier is said once ======================================


def test_f3_matchup_tier_tells_no_matchup_from_no_tier() -> None:
    league = make_league()
    assert parse_league_week(copy.deepcopy(league.week)).matchup_tier(2) == "NONE"
    _no_tier(league)
    assert parse_league_week(copy.deepcopy(league.week)).matchup_tier(2) == ""
    league.set_tier(None)
    assert parse_league_week(copy.deepcopy(league.week)).matchup_tier(2) is None


@pytest.mark.parametrize("tier", ["", "missing", "WINNERS_BRACKET_ROUND_2", "SOMETHING_NEW"])
def test_f3_an_unknown_tier_keeps_the_lineup_read_only_and_says_so_once(
    make_net: MakeNet, run: Run, tier: str
) -> None:
    league = make_league().edit(201, status="OUT")
    if tier == "missing":
        _no_tier(league)
        tier = ""
    else:
        league.set_tier(tier)
    net = make_net(league)

    assert run(net, DAVIS, apply=True) == 0
    assert run(net, DAVIS, apply=True) == 0  # the next 15-minute run

    assert net.posts == [] and league.slots()[201] == 2  # still read-only, he stays in
    (notice,) = net.relay
    assert repr(tier) in _first(notice) and "week 16" in notice
    assert _first(notice).startswith(f"Audible {DAVIS_NAME}: ")


@pytest.mark.parametrize(
    "tier",
    [None, "LOSERS_CONSOLATION_LADDER", "WINNERS_CONSOLATION_LADDER", "LOSERS_BRACKET"],
)
def test_f3_no_matchup_and_a_known_consolation_tier_stay_silent(
    make_net: MakeNet, run: Run, tier: str | None
) -> None:
    net = make_net(make_league().edit(201, status="OUT").set_tier(tier))
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == [] and net.relay == []


def test_f3_a_league_in_the_read_only_list_says_nothing(make_net: MakeNet, run: Run) -> None:
    league = make_league("485267278").edit(201, status="OUT").set_tier("SOMETHING_NEW")
    net = make_net(league)
    assert run(net, "espn_danger_zone", apply=True) == 0
    assert net.posts == [] and net.relay == []


def test_f3_after_the_last_scoring_period_says_nothing(
    make_net: MakeNet, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    SE._in_week(monkeypatch, 18)
    league = SE._season_league("6012", week=18, matchup_period=17).edit(201, status="OUT")
    for item in league.week["schedule"]:
        item["playoffTierType"] = "SOMETHING_NEW"
    net = SE._net_for(make_net(league), 18)
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == [] and net.relay == []


# === F4: the notice for what the solver could not settle ======================================


def test_f4_an_unknown_status_is_started_and_reported_once(
    make_net: MakeNet, run: Run, state_dir: Path
) -> None:
    net = make_net(make_league().edit(201, status="INACTIVE"))

    assert run(net, DAVIS, apply=True) == 0
    assert run(net, DAVIS, apply=True) == 0  # the same run again

    assert net.posts == []  # he is still started
    (notice,) = net.relay
    first = _first(notice)
    assert "Fixture RB One" in first and "INACTIVE" in first and "week 16" in first
    # said once: the line is marked in `questionable` under its own prefix; no new top-level key
    saved = _notified(state_dir)
    assert set(saved) == {"texts", "questionable"}
    assert any("odd" in key and "201" in key for key in saved["questionable"])


def test_f4_two_players_in_two_runs_make_two_notices_with_different_titles(
    make_net: MakeNet, run: Run
) -> None:
    league = make_league().edit(201, status="INACTIVE")
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    league.edit(301, status="Out")  # a case change: another unknown status
    assert run(net, DAVIS, apply=True) == 0

    assert len(net.relay) == 2
    first, second = (_first(n) for n in net.relay)
    assert first != second
    assert "Fixture RB One" in first and "Fixture WR One" in second
    assert "Fixture RB One" not in net.relay[1]  # already said


def test_f4_two_unknown_statuses_in_one_run_share_one_notice(
    make_net: MakeNet, run: Run
) -> None:
    league = make_league().edit(201, status="INACTIVE").edit(301, status="Out")
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    (notice,) = net.relay
    assert "(+1 more)" in _first(notice) and "Fixture WR One" in notice


def test_f4_an_out_starter_ESPN_has_locked_gets_no_line(make_net: MakeNet, run: Run) -> None:
    net = make_net(make_league().edit(201, status="OUT", locked=True))
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == [] and net.relay == []


def test_f4_a_starter_the_solver_cannot_replace_is_reported_once(
    make_net: MakeNet, run: Run
) -> None:
    net = make_net(make_league().edit(501, proj=-1.0))  # the only D/ST: nobody to start
    assert run(net, DAVIS, apply=True) == 0
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    (notice,) = net.relay
    assert "Fixture D/ST" in _first(notice) and "week 16" in _first(notice)


def test_f4_the_moves_and_questionable_notices_keep_their_text(
    make_net: MakeNet, run: Run
) -> None:
    league = (
        make_league().edit(201, status="OUT").edit(301, status="QUESTIONABLE")
        .edit(302, status="INACTIVE")
    )
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    moves, odd = _moves_and_odd(net.relay)
    assert _first(moves) == (
        f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: "
        "Fixture RB One out, Fixture RB Three in"
    )
    assert "QUESTIONABLE: Fixture WR One (WR) kicks off" in moves
    assert "INACTIVE" not in moves and "Fixture WR Two" not in moves
    assert "Fixture WR Two" in _first(odd) and "QUESTIONABLE" not in odd


def test_f4_a_dry_run_reports_too(make_net: MakeNet, run: Run) -> None:
    net = make_net(make_league().edit(201, status="INACTIVE"))
    assert run(net, DAVIS) == 0
    assert net.posts == [] and len(net.relay) == 1


def test_f4_a_read_only_league_sends_none(make_net: MakeNet, run: Run) -> None:
    league = make_league().edit(201, status="INACTIVE").edit(501, proj=-1.0)
    net = make_net(league.set_tier("LOSERS_CONSOLATION_LADDER"))
    assert run(net, DAVIS, apply=True) == 0
    assert net.relay == []
    danger = make_league("485267278").edit(201, status="INACTIVE")
    net = make_net(danger)
    assert run(net, "espn_danger_zone", apply=True) == 0
    assert net.relay == []


# === F10 (a): the cached schedule says a game is over and ESPN says the starter is not locked ==


def _cache(state_dir: Path, net: Net, past: dict[tuple[int, int], int], fetched: int) -> Path:
    sched = parse_pro_schedule(net.schedule, 2026)
    kick = {str(t): {str(w): ms for w, ms in g.items()} for t, g in sched.kickoffs.items()}
    for (team, week), ms in past.items():
        kick[str(team)][str(week)] = ms
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / "schedule-2026.json"
    path.write_text(
        json.dumps({"season": 2026, "fetched_at_ms": fetched, "kickoffs": kick}), encoding="utf-8"
    )
    return path


def _run_with(
    transport: httpx.BaseTransport, net: Net, state_dir: Path, *leagues: str, apply: bool = True
) -> int:
    return run_lineup(
        LineupOptions(leagues=leagues, apply=apply, state_dir=state_dir, now=NOW),
        transport=transport,
        news_transport=net.news_transport,
        notify_transport=net.relay_transport,
        sleep=lambda _s: None,
    )


def _schedule_answers(net: Net, answer: Callable[[], httpx.Response] | None = None) -> tuple[
    httpx.MockTransport, list[int]
]:
    """ESPN as the net answers it, except that the schedule read is *answer* when given."""
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get_list("view") == ["proTeamSchedules_wl"] and answer is not None:
            seen.append(1)
            return answer()
        return net._espn(request)

    return httpx.MockTransport(handler), seen


def _log_rows(state_dir: Path) -> list[dict[str, Any]]:
    path = state_dir / "log" / "2026-12-27.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_f10_a_postponed_game_is_re_read_once_and_the_guard_writes(
    make_net: MakeNet, state_dir: Path
) -> None:
    league = make_league().edit(201, status="OUT")  # lineupLocked false
    net = make_net(league)
    path = _cache(state_dir, net, {(3, 16): minutes(-30)}, NOW_MS - 2 * HOUR)

    code = _run_with(net.espn, net, state_dir, DAVIS)

    assert code == 0
    assert net.gets.count("schedule") == 1  # past the cache, once
    assert [(i["playerId"], i["toLineupSlotId"]) for i in net.posts[0][1]["items"]] == [
        (201, 20), (203, 2),
    ]
    cache = json.loads(path.read_text(encoding="utf-8"))  # a good read replaces the cache file
    assert cache["fetched_at_ms"] == NOW_MS and cache["kickoffs"]["3"]["16"] == KICKOFF_MS
    rows = _log_rows(state_dir)
    assert len(rows) == 15 and len({r["player_id"] for r in rows}) == 15  # one row per player


def test_f10_when_the_kickoff_is_still_past_nothing_is_written_and_it_is_said(
    make_net: MakeNet, state_dir: Path
) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    net.kickoff(3, minutes(-30))  # ESPN itself still says the game began
    _cache(state_dir, net, {}, NOW_MS - 2 * HOUR)

    assert _run_with(net.espn, net, state_dir, DAVIS) == 0

    assert net.gets.count("schedule") == 1 and net.posts == []
    (notice,) = net.relay  # "stuck": an Out starter, ESPN has not locked him, nobody moved
    assert "Fixture RB One" in _first(notice) and "week 16" in _first(notice)
    assert len(_log_rows(state_dir)) == 15


@pytest.mark.parametrize("answer", ["http500", "http401", "garbage", "no-games"])
def test_f10_a_failed_re_read_says_nothing_and_changes_nothing(
    make_net: MakeNet, state_dir: Path, answer: str
) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    path = _cache(state_dir, net, {(3, 16): minutes(-30)}, NOW_MS - 2 * HOUR)
    before = path.read_bytes()
    answers: dict[str, Callable[[], httpx.Response]] = {
        "http500": lambda: httpx.Response(500),
        "http401": lambda: httpx.Response(401, json={"messages": ["no"]}),
        "garbage": lambda: httpx.Response(200, text="<html>nope</html>"),
        "no-games": lambda: httpx.Response(200, json={"settings": {"proTeams": []}}),
    }
    transport, seen = _schedule_answers(net, answers[answer])

    assert _run_with(transport, net, state_dir, DAVIS) == 0

    assert len(seen) == 1 and net.posts == []  # the old schedule is kept: he is "locked"
    assert path.read_bytes() == before
    assert all("renew cookies" not in n and "error" not in _first(n) for n in net.relay)
    assert not (state_dir / "STOP").exists()


def test_f10_at_most_one_re_read_per_season_and_pass(
    make_net: MakeNet, state_dir: Path
) -> None:
    first = make_league().edit(201, status="OUT")
    second = make_league("73131979", swid=SWID_B).edit(201, status="OUT")
    net = make_net(first, second)
    _cache(state_dir, net, {(3, 16): minutes(-30)}, NOW_MS - 2 * HOUR)

    assert _run_with(net.espn, net, state_dir, DAVIS, GREEN) == 0

    # the good read replaced run.schedules, so the second league needs no read of its own
    assert net.gets.count("schedule") == 1
    assert [u.split("/leagues/")[1] for u, _ in net.posts] == [
        "6012/transactions/", "73131979/transactions/",
    ]


def test_f10_a_re_read_that_failed_is_not_tried_again_by_the_next_league(
    make_net: MakeNet, state_dir: Path
) -> None:
    first = make_league().edit(201, status="OUT")
    second = make_league("73131979", swid=SWID_B).edit(201, status="OUT")
    net = make_net(first, second)
    _cache(state_dir, net, {(3, 16): minutes(-30)}, NOW_MS - 2 * HOUR)
    transport, seen = _schedule_answers(net, lambda: httpx.Response(500))

    assert _run_with(transport, net, state_dir, DAVIS, GREEN) == 0

    assert len(seen) == 1 and net.posts == []


def test_f10_no_re_read_when_nothing_disagrees(make_net: MakeNet, state_dir: Path) -> None:
    # (1) an Out starter whose game is still ahead; (2) one ESPN has locked; (3) a healthy
    # starter ESPN has not locked whose cached game is over: none is a reason to read again
    cases = [
        (make_league().edit(201, status="OUT"), {}),
        (make_league().edit(201, status="OUT", locked=True), {(3, 16): minutes(-30)}),
        (make_league(), {(3, 16): minutes(-30)}),
    ]
    for league, past in cases:
        net = make_net(league)
        _cache(state_dir, net, past, NOW_MS - 2 * HOUR)
        (state_dir / "notified.json").unlink(missing_ok=True)
        assert _run_with(net.espn, net, state_dir, DAVIS) == 0
        assert net.gets.count("schedule") == 0


@pytest.mark.parametrize("league_key", [DAVIS, "espn_danger_zone"])
def test_f10_no_re_read_for_a_league_that_is_not_written(
    make_net: MakeNet, state_dir: Path, league_key: str
) -> None:
    if league_key == DAVIS:
        league = make_league().edit(201, status="OUT").set_tier("LOSERS_CONSOLATION_LADDER")
    else:
        league = make_league("485267278").edit(201, status="OUT")
    net = make_net(league)
    _cache(state_dir, net, {(3, 16): minutes(-30)}, NOW_MS - 2 * HOUR)
    assert _run_with(net.espn, net, state_dir, league_key) == 0
    assert net.gets.count("schedule") == 0 and net.posts == []


# === waiver advice F2: a team defense has a negative id =======================================


def _fa_item(pid: Any, *, in_player: bool = True, in_item: bool = True) -> dict[str, Any]:
    player: dict[str, Any] = {
        "fullName": "Test D/ST", "defaultPositionId": 16, "proTeamId": 7, "eligibleSlots": [16, 20],
        "stats": [{
            "seasonId": 2026, "statSourceId": 1, "statSplitTypeId": 1, "scoringPeriodId": 17,
            "appliedTotal": 9.0,
        }],
    }
    item: dict[str, Any] = {"status": "WAIVERS", "onTeamId": 0, "player": player}
    if in_player:
        player["id"] = pid
    if in_item:
        item["id"] = pid
    return item


def test_f7_a_defense_id_is_read_by_both_parsers() -> None:
    pool = parse_free_agents({"players": [_fa_item(-16007)]}, season=2026, week=17)
    assert (pool.read, pool.unreadable) == (1, 0)
    assert [(a.player_id, a.position_id, a.projection) for a in pool.agents] == [(-16007, 16, 9.0)]
    statuses = parse_pool_statuses([_fa_item(-16007)])
    assert [(s.player_id, s.position_id) for s in statuses] == [(-16007, 16)]


@pytest.mark.parametrize("bad", [0, -1, "-16007", "16007", 7.5, True, None])
def test_f7_only_zero_minus_one_and_non_integers_are_unreadable(bad: Any) -> None:
    pool = parse_free_agents({"players": [_fa_item(bad)]}, season=2026, week=17)
    assert (pool.read, pool.unreadable, pool.agents) == (0, 1, ())
    assert parse_pool_statuses([_fa_item(bad)]) == ()


def test_f7_a_missing_id_is_unreadable_not_a_defense() -> None:
    item = _fa_item(None, in_player=False, in_item=False)  # _int would give -1
    assert parse_free_agents({"players": [item]}, season=2026, week=17).unreadable == 1
    assert parse_pool_statuses([item]) == ()
    # the item's own id stands in for a missing player id, as before
    only_item = _fa_item(-16007, in_player=False)
    assert [a.player_id for a in parse_free_agents(
        {"players": [only_item]}, season=2026, week=17).agents] == [-16007]


def _defense_rig(tmp_path: Path, *, apply: bool = False) -> T.Rig:
    """Eric's bench holds a poor defense (-16001, 2.0) and a better one is on waivers (-16007)."""
    rig = T.Rig(tmp_path / "state", apply=apply)
    mine = next(t for t in rig.e.roster_payload["teams"] if t.get("id") == T.ME)
    bench = copy.deepcopy(next(e for e in mine["roster"]["entries"] if e["playerId"] == 501))
    bench["playerId"] = -16001
    bench["lineupSlotId"] = 20
    bench["playerPoolEntry"]["player"].update(id=-16001, fullName="Bench D/ST", proTeamId=1601)
    for s in bench["playerPoolEntry"]["player"]["stats"]:
        if s["scoringPeriodId"] == T.WEEK and s["statSourceId"] == 1:
            s["appliedTotal"] = 2.0
    mine["roster"]["entries"].append(bench)
    add = copy.deepcopy(rig.e._fa(T.ADD1))
    add["id"] = -16007
    add["player"].update(
        id=-16007, fullName="Waiver D/ST", defaultPositionId=16, proTeamId=1607,
        eligibleSlots=[16, 20, 21],
    )
    rig.e.fa_payload["players"].append(add)
    rig.e.set_fa_projection(-16007, 14.0)
    return rig


def test_f7_a_defense_add_goes_through_the_card_the_claim_and_its_read_back(
    tmp_path: Path,
) -> None:
    rig = _defense_rig(tmp_path, apply=True)
    rig.pass_()
    body = rig.relay.posts[0]["body"]
    assert "Add Waiver D/ST (DEF)" in body and "Drop: Bench D/ST" in body
    rec = rig.rec()
    assert (rec.drop_id, [k.add_id for k in rec.snapshot.links]) == (-16001, [-16007])
    options = rig.relay.posts[0]["select"]["options"]
    assert any(o["value"] == "-16001" for o in options)  # the dropdown value passes the relay

    rig.approve()
    rig.drain()

    assert rig.e.posts == [(T.WEEK, -16007, -16001)]
    done = rig.rec()
    assert done.state == T.FILED and list(done.filed_ids) == ["claim-1"]
    assert [(r.add, r.drop) for r in rig.book().records] == [(-16007, -16001)]
    assert rig.all_unexpected() == []


def test_f7_the_claim_body_carries_the_negative_ids() -> None:
    body = build_waiver_body(team_id=1, member_id=SWID_A, week=17, add_id=-16007, drop_id=-16001)
    assert body["items"] == [
        {"playerId": -16007, "type": "ADD", "toTeamId": 1},
        {"playerId": -16001, "type": "DROP", "fromTeamId": 1},
    ]
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "c-1", "status": "PENDING"})

    adapter = EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))
    adapter.post_waiver_claim(WI.CONFIG, 1, 17, -16007, -16001)
    assert sent == [body | {"memberId": SWID_A}]


def test_f7_a_starting_defense_is_never_dropped(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state")  # no bench defense: the starter is the only one
    add = copy.deepcopy(rig.e._fa(T.ADD1))
    add["id"] = -16007
    add["player"].update(id=-16007, fullName="Waiver D/ST", defaultPositionId=16, proTeamId=1607)
    rig.e.fa_payload["players"].append(add)
    rig.e.set_fa_projection(-16007, 30.0)
    rig.pass_()
    assert "Waiver D/ST" not in rig.relay.posts[0]["body"]
    assert "Dee Fense" not in rig.relay.posts[0]["body"].split("Drop:")[1].split("\n")[0]


def test_f7_no_news_is_asked_for_a_defense_and_it_costs_no_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = _defense_rig(tmp_path)
    asked: list[int] = []

    def news(pid: int) -> None:
        asked.append(pid)

    rig.service._news = news
    # Star Rusher (OUT, ahead of Adam Add) is read first; the defense, the best add, would take
    # the second read, and Adam Add would get none
    monkeypatch.setattr(wi, "NEWS_CAP", 2)
    rig.pass_()
    assert asked == [8001, T.ADD1]
    assert "Add Waiver D/ST" in rig.relay.posts[0]["body"]


def test_f7_the_lineup_run_asks_no_news_for_a_defense(make_net: MakeNet, run: Run) -> None:
    league = make_league().edit(501, proj=0.0)  # the starting D/ST is guarded out...
    mine = next(t for t in league.roster["teams"] if t["id"] == 2)
    spare = copy.deepcopy(league.entry(501))
    spare["playerId"] = -502
    spare["lineupSlotId"] = 20
    spare["playerPoolEntry"]["player"].update(id=-502, fullName="Spare D/ST")
    for stat in spare["playerPoolEntry"]["player"]["stats"]:
        if (stat["statSourceId"], stat["statSplitTypeId"], stat["scoringPeriodId"]) == (1, 1, 16):
            stat["appliedTotal"] = 6.0
    mine["roster"]["entries"].append(spare)  # ...for this one, so both are named in the notice
    for e in mine["roster"]["entries"]:
        if e["playerId"] == 501:
            e["playerId"] = -501
            e["playerPoolEntry"]["player"]["id"] = -501
    net = make_net(league)
    net.news = {-501: "never read", -502: "never read", 201: "n/a"}

    assert run(net, DAVIS, apply=True) == 0

    assert [i["playerId"] for i in net.posts[0][1]["items"]] == [-501, -502]  # the swap is made
    assert all(pid > 0 for pid in net.news_calls)

