"""Waiver ranking: pure, from records. Who may be dropped, who may be added, and the bar."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest
from autopilot_fakes import (
    KICKOFF_MS,
    NOW_MS,
    WEEK,
    base_roster,
    kickoffs_for,
    load,
    minutes,
    replace,
    solve,
)

from audible.adapters.espn import (
    FreeAgent,
    RosterEntry,
    free_agent_filter,
    parse_free_agents,
)
from audible.autopilot.waivers import (
    MAX_CLAIMS_PER_WEEK,
    MIN_WAIVER_GAIN,
    WaiverPlan,
    drop_candidates,
    rank_waivers,
)

QB, RB, WR, TE = 1, 2, 3, 4
POSITION = {1: QB, 2: RB, 3: WR, 4: TE, 5: 16, 6: 5, 7: WR}
FA_TEAM = 50  # a pro team no rostered player is on
BYE_TEAM = 51


def roster_with_positions() -> list[RosterEntry]:
    """The solver fixture roster, with the position each id's hundreds digit stands for.

    Bench: QB 102 (15), RB 203 (9) and 204 (5), WR 304 (6), TE 402 (4). IR: 701.
    """
    return [dataclasses.replace(e, position_id=POSITION[e.player_id // 100]) for e in base_roster()]


def table(roster: list[RosterEntry], **by_team: int | None) -> dict[int, int | None]:
    return {**kickoffs_for(roster, **by_team), FA_TEAM: KICKOFF_MS, BYE_TEAM: None}


def fa(
    pid: int, position: int, proj: float, *, status: str = "WAIVERS", team: int = FA_TEAM,
    injury: str | None = None,
) -> FreeAgent:
    return FreeAgent(
        player_id=pid, name=f"FA{pid}", status=status, eligible_slots=(20,), pro_team_id=team,
        injury_status=injury, position_id=position, projection=proj,
    )


def rank(
    roster: list[RosterEntry], agents: list[FreeAgent], *, kickoffs: dict[int, int | None] | None
    = None, filed: list[tuple[int, int]] | None = None,
) -> WaiverPlan:
    kick = kickoffs if kickoffs is not None else table(roster)
    return rank_waivers(roster, solve(roster, kick), agents, kick, NOW_MS, filed or [])


def drops(roster: list[RosterEntry], kick: dict[int, int | None] | None = None) -> dict[int, int]:
    table_ = kick if kick is not None else table(roster)
    found = drop_candidates(roster, solve(roster, table_), table_)
    return {pos: e.player_id for pos, e in found.items()}


def test_never_drops_a_starter() -> None:
    roster = roster_with_positions()
    # the lowest bench player per position, and never a starter, a flex or the IR player
    assert drops(roster) == {QB: 102, RB: 204, WR: 304, TE: 402}
    # a position whose only non-starters are unavailable has no drop at all, whatever the add
    no_bench_wr = [e for e in roster if e.player_id != 304]
    assert WR not in drops(no_bench_wr)
    plan = rank(no_bench_wr, [fa(9001, WR, 50.0)])
    assert plan.claims == () and plan.suggestions == ()
    # a bench player the solver WOULD start is not droppable either: 203 starts if 202 fades
    faded = replace(roster, 202, proj=2.0)
    assert solve(faded).targets[203] == 2 and 203 not in drops(faded).values()


def test_never_drops_ir_or_locked() -> None:
    roster = roster_with_positions()
    # IR slot, and a bench player whose status is INJURY_RESERVE
    assert 701 not in drops(roster).values()
    ir_on_bench = replace(roster, 304, injury_status="INJURY_RESERVE")
    assert WR not in drops(ir_on_bench)
    # locked by ESPN (lineupLocked) ...
    assert WR not in drops(replace(roster, 304, locked=True))
    # ... and locked by his own kickoff, one minute away
    soon = table(roster, t304=minutes(1))
    assert WR not in drops(roster, soon)
    for e in (replace(roster, 304, locked=True), ir_on_bench):
        assert rank(e, [fa(9001, WR, 50.0)]).claims == ()


@pytest.mark.parametrize(
    ("add_proj", "qualifies"), [(8.9, False), (9.0, True), (9.1, True)]
)
def test_gain_threshold(add_proj: float, qualifies: bool) -> None:
    assert MIN_WAIVER_GAIN == 300  # 3.0 points, in hundredths
    roster = roster_with_positions()  # the WR drop is 304 at 6.0
    plan = rank(roster, [fa(9001, WR, add_proj)])
    assert bool(plan.claims) is qualifies
    if qualifies:
        (pair,) = plan.claims
        assert (pair.add_id, pair.drop_id) == (9001, 304)
        assert pair.gain == round(add_proj * 100) - 600
        assert pair.reason == f"+{pair.gain / 100:.1f} pts this week"
    # the same bar for a suggestion
    assert bool(rank(roster, [fa(9001, WR, add_proj, status="FREEAGENT")]).suggestions) is qualifies


@pytest.mark.parametrize(
    "change",
    [
        {"injury_status": "OUT"},
        {"injury_status": "DOUBTFUL"},
        {"injury_status": "SUSPENSION"},
        {"proj": None},
        {"proj": 0.0},
        {"bye": True},
    ],
    ids=["out", "doubtful", "suspension", "no-projection", "projected-0", "bye"],
)
def test_never_drops_unstartable_or_unprojected(change: dict[str, Any]) -> None:
    roster = roster_with_positions()
    change = dict(change)
    bye = bool(change.pop("bye", False))
    # 304 is the only WR who could be dropped. A star out for the week still is not droppable:
    # he may be back next week and the horizon past this week is not measured.
    star = replace(roster, 304, **{"proj": 30.0, **change})
    kick = table(star, t304=None) if bye else table(star)
    assert WR not in drops(star, kick)
    assert rank(star, [fa(9001, WR, 60.0)], kickoffs=kick).claims == ()
    # the same player healthy and projected is the drop
    assert drops(roster)[WR] == 304


def test_never_drops_a_current_espn_starter() -> None:
    roster = roster_with_positions()
    # 202 sits in a starting RB slot now but projects 3.0; the solver would bench him for 204
    weak_starter = replace(roster, 202, proj=3.0)
    result = solve(weak_starter)
    assert weak_starter[3].slot == 2 and result.targets[202] == 20  # a current starter, benched
    assert result.targets[203] == 2  # a bench RB the solver would start in his place
    found = drops(weak_starter)
    # he is the lowest RB by far, yet the drop is the lowest RB on neither list: 204 (5.0),
    # not 202 (current starter) and not 203 (the solver's starter)
    assert found[RB] == 204
    plan = rank(weak_starter, [fa(9002, RB, 20.0)])
    (pair,) = plan.claims
    assert (pair.add_id, pair.drop_id) == (9002, 204)


def test_unstartable_or_bye_free_agent_is_not_added() -> None:
    roster = roster_with_positions()
    kick = table(roster, **{f"t{FA_TEAM + 2}": minutes(-30)})  # a game that has kicked off
    started = dataclasses.replace(fa(9009, WR, 50.0), pro_team_id=FA_TEAM + 2)
    bad = [
        fa(9001, WR, 50.0, injury="OUT"),
        fa(9002, WR, 50.0, injury="DOUBTFUL"),
        fa(9003, WR, 50.0, injury="INJURY_RESERVE"),
        fa(9004, WR, 50.0, injury="SUSPENSION"),
        fa(9005, WR, 50.0, team=BYE_TEAM),  # bye
        fa(9006, WR, 0.0),  # projected 0
        fa(9007, WR, 50.0, team=999),  # a team with no game in the table reads as a bye
        started,
    ]
    plan = rank(roster, bad, kickoffs=kick)
    assert plan.claims == () and plan.suggestions == () and plan.add_candidates == 0
    # a QUESTIONABLE player with a game ahead is a perfectly good add
    plan = rank(roster, [*bad, fa(9008, WR, 20.0, injury="QUESTIONABLE")], kickoffs=kick)
    assert [p.add_id for p in plan.claims] == [9008]


def test_claims_and_suggestions_split_on_the_adds_status() -> None:
    roster = roster_with_positions()
    plan = rank(roster, [fa(9001, WR, 14.0), fa(9002, RB, 9.0, status="FREEAGENT")])
    assert [(p.add_id, p.drop_id, p.gain) for p in plan.claims] == [(9001, 304, 800)]
    assert [(p.add_id, p.drop_id, p.gain) for p in plan.suggestions] == [(9002, 204, 400)]
    assert plan.suggestions[0].reason == "+4.0 pts this week"


def test_each_player_once_best_gain_first_and_the_cap() -> None:
    assert MAX_CLAIMS_PER_WEEK == 2
    roster = roster_with_positions()
    agents = [fa(9001, WR, 14.0), fa(9011, WR, 16.0), fa(9004, QB, 20.0), fa(9005, RB, 12.0)]
    plan = rank(roster, agents)
    # one drop per position, so the best WR wins the WR drop; then QB +5.0; RB +7.0 is better
    assert [(p.add_id, p.drop_id, p.gain) for p in plan.claims] == [
        (9011, 304, 1000), (9005, 204, 700),
    ]
    # one already filed (another add and drop): one more at most, never the same player twice
    plan = rank(roster, agents, filed=[(9999, 998)])
    assert [p.add_id for p in plan.claims] == [9011]
    # filing used 304: the next best does not drop him again
    plan = rank(roster, agents, filed=[(9011, 304)])
    assert [p.add_id for p in plan.claims] == [9005]  # not 9001: 304 is spoken for
    assert rank(roster, agents, filed=[(1, 2), (3, 4)]).claims == ()


def test_parser_keeps_only_unrostered_players_with_a_week_projection() -> None:
    pool = parse_free_agents(load("free_agents.json"), season=2026, week=WEEK)
    assert [a.player_id for a in pool.agents] == [9001, 9002, 9003, 9005, 9010]
    assert pool.read == 6  # 9008 (ONTEAM) and 9009 (onTeamId 7) were never free
    assert pool.no_projection == 1  # 9007
    assert pool.unreadable == 0
    waiver = pool.agents[0]
    assert (waiver.name, waiver.status, waiver.position_id, waiver.projection) == (
        "FA Waiver WR", "WAIVERS", WR, 14.0,
    )
    assert waiver.eligible_slots == (4, 23, 20, 21) and waiver.injury_status is None
    assert next(a for a in pool.agents if a.player_id == 9005).injury_status == "OUT"
    # another week's projection is not this week's
    assert parse_free_agents(load("free_agents.json"), season=2026, week=15).agents != pool.agents
    # a payload that is not what we expect yields nothing rather than guessing
    for junk in ({}, {"players": "x"}, {"players": [1, None, {"status": "FREEAGENT"}]}):
        got = parse_free_agents(junk, season=2026, week=WEEK)
        assert got.agents == ()


def test_free_agent_filter_keeps_the_sort_that_keeps_the_answer_non_empty() -> None:
    parsed = json.loads(free_agent_filter())
    assert parsed["players"]["filterStatus"] == {"value": ["FREEAGENT", "WAIVERS"]}
    assert parsed["players"]["sortDraftRanks"] == {
        "sortPriority": 100, "sortAsc": True, "value": "STANDARD",
    }
    assert (parsed["players"]["limit"], parsed["players"]["offset"]) == (2000, 0)
