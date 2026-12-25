"""Waiver claim chains: pure ranking over hand-built rosters and free agents."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace

import httpx  # noqa: F401
import pytest
from autopilot_fakes import (
    ELIGIBLE,
    KICKOFF_MS,
    NOW_MS,
    S2_A,
    SLOTS,
    SWID_A,
    WEEK,
    Net,
    kickoffs_for,
    make_league,
)

from audible.adapters.espn import BUCKET_TO_POSITION_ID, EspnAdapter, FreeAgent, RosterEntry
from audible.autopilot.chain import (
    CHAIN_MAX,
    CUTOFF_BEFORE_MS,
    SELECT_MAX,
    ChainPlan,
    Factor,
    TeamAhead,
    build_chain,
    drop_score,
    droppable_players,
    gone_chance,
    score,
    starter_comparison,
)
from audible.autopilot.lineup import LineupResult, solve_lineup
from audible.config import load_all_leagues

POS = BUCKET_TO_POSITION_ID  # WR 3, RB 2, TE 4, QB 1, K 5, DEF 16
WEEKS = [WEEK]
FA_TEAM = 900
PROCESS_MS = NOW_MS + 3 * 24 * 3_600_000


def _key(pos: str) -> str:
    return "DST" if pos == "DEF" else pos


def mk(
    pid: int, pos: str, slot: int, proj: float | None = 10.0, *, status: str | None = "ACTIVE",
    locked: bool = False, projections: tuple[tuple[int, float], ...] = (),
) -> RosterEntry:
    return RosterEntry(
        player_id=pid, name=f"P{pid}", slot=slot, locked=locked, eligible_slots=ELIGIBLE[_key(pos)],
        pro_team_id=pid, injury_status=status, position_id=POS[pos], projection=proj,
        projections=projections,
    )


def roster() -> list[RosterEntry]:
    """The nine starters plus bench WR 304 (6.0) and 305 (4.0), RB 203 (9.0) and 204 (5.0), TE 402
    (4.0), and an IR player. None of the bench would be started by the solver."""
    return [
        mk(101, "QB", 0, 20), mk(201, "RB", 2, 14), mk(202, "RB", 2, 12),
        mk(301, "WR", 4, 15), mk(302, "WR", 4, 11), mk(303, "WR", 23, 10),
        mk(401, "TE", 6, 9), mk(501, "DEF", 16, 7, status=None), mk(601, "K", 17, 8),
        mk(304, "WR", 20, 6), mk(305, "WR", 20, 4), mk(203, "RB", 20, 9), mk(204, "RB", 20, 5),
        mk(402, "TE", 20, 4), mk(701, "WR", 21, 20, status="INJURY_RESERVE"),
    ]


def lineup(r: Sequence[RosterEntry], kickoffs: dict[int, int | None]) -> LineupResult:
    return solve_lineup(list(r), SLOTS, WEEK, NOW_MS, kickoffs)


def fa(
    pid: int, pos: str = "WR", proj: float = 10.0, *, status: str = "WAIVERS",
    projections: tuple[tuple[int, float], ...] = (), change: float | None = 0.0,
    process: int | None = PROCESS_MS, eligible: tuple[int, ...] | None = None,
) -> FreeAgent:
    return FreeAgent(
        player_id=pid, name=f"FA{pid}", status=status,
        eligible_slots=eligible if eligible is not None else (*ELIGIBLE[_key(pos)], 21),
        pro_team_id=FA_TEAM, injury_status="ACTIVE", position_id=POS[pos], projection=proj,
        waiver_process_ms=process, percent_owned=10.0, percent_change=change,
        projections=projections,
    )


def plan(
    free_agents: Sequence[FreeAgent], *, r: list[RosterEntry] | None = None,
    teams: Sequence[TeamAhead] = (), weeks: Sequence[int] = WEEKS, **kwargs: object,
) -> ChainPlan:
    r = r if r is not None else roster()
    kick = kickoffs_for(r)
    kick[FA_TEAM] = KICKOFF_MS
    return build_chain(
        roster=r, result=lineup(r, kick), free_agents=free_agents, kickoffs=kick,
        now_ms=NOW_MS, weeks=weeks, teams_ahead=teams, **kwargs,  # type: ignore[arg-type]
    )


def teams(n: int, *, active: bool = True, holes: frozenset[int] = frozenset()) -> list[TeamAhead]:
    return [TeamAhead(100 + i, holes, active) for i in range(n)]


# --- scores --------------------------------------------------------------------------------


def test_score_weights_later_weeks_half() -> None:
    assert score({16: 10.0}, [16]) == 1000
    assert score({16: 10.0, 17: 8.0}, [16, 17]) == 1400
    assert score({16: 10.0, 17: 8.0, 18: 6.0}, [16, 17, 18]) == 1700
    assert drop_score({16: 10.0, 17: 8.0}, [16, 17]) == 1400
    assert score({16: 10.0, 17: 8.0}, [17]) == 800  # weeks[0] is whatever the caller says


def test_score_none_on_bye_or_zero() -> None:
    assert score({16: 10.0}, [16, 17]) is None  # no week-17 projection
    assert score({16: 10.0, 17: 0.0}, [16, 17]) is None
    assert score({16: 10.0, 17: -1.0}, [16, 17]) is None
    assert score({16: 0.0, 17: 5.0}, [16, 17]) is None
    assert score({}, [16]) is None and score({16: 5.0}, []) is None
    assert drop_score({17: 5.0}, [16, 17]) is None  # only a missing weeks[0] gives None
    assert drop_score({16: 0.0}, [16]) is None


def test_drop_bye_in_later_week_counts_zero() -> None:
    assert drop_score({16: 6.0}, [16, 17]) == 600
    assert drop_score({16: 6.0, 17: 0.0}, [16, 17]) == 600
    r = roster()
    r = [replace(e, projections=((16, 6.0), (17, 0.0))) if e.player_id == 304 else e for e in r]
    r = [replace(e, projections=((16, 4.0), (17, 0.0))) if e.player_id == 305 else e for e in r]
    p = plan([fa(9101, proj=10.0, projections=((16, 10.0), (17, 8.0)))], r=r, weeks=[16, 17])
    assert p.drop is not None and p.drop.player_id == 305 and p.drop.score == 400
    assert p.links[0].score == 1400 and p.links[0].gain == 1000
    # an add with a bye in week 17 is excluded, with the week named
    p2 = plan([fa(9102, proj=10.0, projections=((16, 10.0),))], r=r, weeks=[16, 17])
    assert p2.links == () and p2.drop is None
    assert [(x.player_id, x.reason) for x in p2.left_out] == [(9102, "no projection in week 17")]


# --- droppables ----------------------------------------------------------------------------


def test_droppables_follow_drop_rules() -> None:
    r = [
        *roster()[:9],  # the starters
        mk(304, "WR", 20, 6),  # the one legitimate drop
        mk(310, "WR", 20, 30),  # the solver would start him: not droppable
        mk(311, "RB", 20, 5, status="OUT"),
        mk(312, "RB", 20, 5, locked=True),
        mk(313, "TE", 20, None),  # no projection
        mk(314, "TE", 20, 5),  # bye (below)
        mk(315, "RB", 21, 5, status="INJURY_RESERVE"),
    ]
    kick = kickoffs_for(r)
    kick[314] = None
    res = lineup(r, kick)
    assert res.targets[310] != 20  # he really is a solver starter
    ids = [e.player_id for e in droppable_players(r, res, kick)]
    assert ids == [304]  # not 301..303 (starters), 310, 311, 312, 313, 314 or 315


def test_droppables_capped_at_25() -> None:
    starters = [
        mk(101, "QB", 0, 100), mk(201, "RB", 2, 100), mk(202, "RB", 2, 100),
        mk(301, "WR", 4, 100), mk(302, "WR", 4, 100), mk(303, "WR", 23, 100),
        mk(401, "TE", 6, 100), mk(501, "DEF", 16, 100, status=None), mk(601, "K", 17, 100),
    ]
    bench = [mk(1000 + i, "WR", 20, float(i)) for i in range(1, 21)]  # 1..20
    bench += [mk(2000 + i, "RB", 20, 20.0 + i) for i in range(1, 11)]  # 21..30
    bench += [mk(3000, "TE", 20, 90.0)]  # the best bench player, but the lowest TE
    r = starters + bench
    kick = kickoffs_for(r)
    res = lineup(r, kick)
    got = droppable_players(r, res, kick)
    assert len(got) == SELECT_MAX == 25
    ids = [e.player_id for e in got]
    assert 3000 in ids  # the lowest of his position survives the cut
    assert 2001 in ids and 1001 in ids  # the lowest WR and RB too
    dropped = {e.player_id for e in bench} - set(ids)
    assert len(dropped) == 6 and 2010 in dropped  # highest-projected RBs go first
    assert ids == [e.player_id for e in sorted(
        got, key=lambda e: (e.position_id, round((e.projection or 0) * 100), e.player_id)
    )]


# --- the chain -----------------------------------------------------------------------------


def test_chain_shares_one_drop_best_first() -> None:
    # one active team ahead and every add trending: gone 0.34 each, so the chain lands
    # 1 - 0.34 = 0.66 after one link and 1 - 0.34^2 = 1 - 0.1156 = 0.8844 after two: under 0.90,
    # so the third link stays (with nobody ahead the chain would stop at two)
    adds = [
        fa(9103, proj=9.0, change=10.0), fa(9101, proj=14.0, change=10.0),
        fa(9102, proj=12.0, change=10.0),
    ]
    p = plan(adds, teams=teams(1))
    assert p.drop is not None and (p.drop.player_id, p.drop.score) == (305, 400)
    assert [(lk.add_id, lk.gain) for lk in p.links] == [(9101, 1000), (9102, 800), (9103, 500)]
    assert p.add_candidates == 3 and p.drop_candidates == 5
    assert p.left_out == ()


def test_chain_ties_break_on_lower_add_id() -> None:
    p = plan([fa(9105, proj=12.0), fa(9104, proj=12.0)])
    assert [lk.add_id for lk in p.links] == [9104, 9105]


def test_chain_only_same_position() -> None:
    adds = [fa(9101, "WR", 14.0), fa(9201, "RB", 30.0), fa(9202, "RB", 12.0), fa(9401, "TE", 10.0)]
    p = plan(adds)
    # the RB chain has the best first gain (30 vs the lowest RB, 204 at 5.0)
    assert p.drop is not None and p.drop.player_id == 204
    assert [lk.add_id for lk in p.links] == [9201, 9202]
    assert {lk.position_id for lk in p.links} == {POS["RB"]}


def test_chain_gain_bar_2_99_no_3_00_yes() -> None:
    assert plan([fa(9101, proj=6.99)]).links == ()  # 6.99 - 4.00 = 2.99
    p = plan([fa(9101, proj=7.00)])  # 7.00 - 4.00 = 3.00
    assert [lk.add_id for lk in p.links] == [9101] and p.links[0].gain == 300


def test_free_agent_never_in_chain() -> None:
    p = plan([fa(9101, proj=30.0, status="FREEAGENT")])
    assert p.links == () and p.drop is None and p.add_candidates == 0
    p2 = plan([fa(9101, proj=30.0, status="FREEAGENT"), fa(9102, proj=12.0)])
    assert [lk.add_id for lk in p2.links] == [9102]


def test_depth_stops_at_land_target() -> None:
    # 1 active team ahead, every add trending at 5 points: p = 0.04 + 0.30 x 0.5 = 0.19, so each
    # link is gone 0.19. The chain lands 1 - 0.19 = 0.81 after one link and
    # 1 - 0.19^2 = 1 - 0.0361 = 0.9639 after two: past 0.90 with MIN_LINKS met, so it stops.
    adds = [fa(9100 + i, proj=20.0 - i, change=5.0) for i in range(5)]
    p = plan(adds, teams=teams(1))
    assert [lk.add_id for lk in p.links] == [9100, 9101]
    assert p.links[0].gone_chance == 0.19
    assert p.land_chance == 0.9639
    assert {(x.player_id, x.reason) for x in p.left_out} == {
        (9102, "not needed: chain lands 0.96"), (9103, "not needed: chain lands 0.96"),
        (9104, "not needed: chain lands 0.96"),
    }


def test_depth_max_four() -> None:
    # 3 active teams ahead, every add trending at the full rate: p = 0.34 per team, so each link
    # is gone 1 - 0.66^3 = 1 - 0.287496 = 0.7125. After four links the chain lands
    # 1 - 0.7125^4 = 1 - 0.25772 = 0.7423: nowhere near 0.90, so only the cap stops it.
    adds = [fa(9100 + i, proj=20.0 - i, change=10.0) for i in range(6)]
    p = plan(adds, teams=teams(3))
    assert len(p.links) == CHAIN_MAX == 4
    assert p.land_chance == 0.7423
    assert [(x.player_id, x.reason) for x in p.left_out] == [
        (9104, "chain full"), (9105, "chain full"),
    ]


def test_depth_at_least_one_backup() -> None:
    # one active team ahead, no trend: gone 0.04, so the first link alone lands
    # 1 - 0.04 = 0.96, which is past 0.90. Another add clears the bar, so there is one backup
    # (MIN_LINKS), and after two the chain lands 1 - 0.04^2 = 1 - 0.0016 = 0.9984.
    adds = [fa(9101, proj=20.0), fa(9102, proj=15.0)]
    ahead = teams(1)
    assert gone_chance(adds[0], ahead) == 0.04
    p = plan(adds, teams=ahead)
    assert [lk.add_id for lk in p.links] == [9101, 9102]  # still one backup
    assert p.land_chance == 0.9984
    only_one = plan([adds[0]], teams=ahead)
    assert [lk.add_id for lk in only_one.links] == [9101]  # nothing to back up with
    assert only_one.land_chance == 0.96
    third = plan([*adds, fa(9103, proj=12.0)], teams=ahead)
    assert len(third.links) == 2
    assert [(x.player_id, x.reason) for x in third.left_out] == [
        (9103, "not needed: chain lands 1.00"),  # 0.9984 shows as 1.00
    ]


def test_depth_cut_adds_in_left_out() -> None:
    # 1 active team ahead, trending at the full rate: gone 0.34 each. The chain lands
    # 0.66, 1 - 0.1156 = 0.8844 and 1 - 0.34^3 = 1 - 0.039304 = 0.9607: it stops at three links
    # and the three adds after them are listed with the reason.
    adds = [fa(9100 + i, proj=20.0 - i, change=10.0) for i in range(6)]
    p = plan(adds, teams=teams(1))
    assert len(p.links) == 3
    assert p.land_chance == 0.9607
    assert [(x.player_id, x.reason) for x in p.left_out] == [
        (9103, "not needed: chain lands 0.96"), (9104, "not needed: chain lands 0.96"),
        (9105, "not needed: chain lands 0.96"),
    ]
    assert not {x.player_id for x in p.left_out} & {lk.add_id for lk in p.links}


def test_gone_chance_math() -> None:
    add = fa(9101, "WR", change=5.0)  # trend term: 0.30 x 0.5 = 0.15
    ahead = [
        TeamAhead(1, frozenset({POS["WR"]}), True),  # 0.04 + 0.15 + 0.10 = 0.29
        TeamAhead(2, frozenset(), True),  # 0.04 + 0.15 = 0.19
        TeamAhead(3, frozenset({POS["WR"]}), False),  # 0.29 x 0.3 = 0.087
    ]
    expected = round(1 - (1 - 0.29) * (1 - 0.19) * (1 - 0.087), 4)
    assert expected == 0.4749
    assert gone_chance(add, ahead) == 0.4749
    assert gone_chance(add, []) == 0.0
    # a None trend counts 0; a trend past TREND_FULL or below 0 is clamped
    assert gone_chance(fa(9101, change=None), [TeamAhead(1, frozenset(), True)]) == 0.04
    assert gone_chance(fa(9101, change=99.0), [TeamAhead(1, frozenset(), True)]) == 0.34
    assert gone_chance(fa(9101, change=-5.0), [TeamAhead(1, frozenset(), True)]) == 0.04


def test_repoint_drop_reports_left_out() -> None:
    adds = [fa(9101, "WR", 14.0), fa(9102, "WR", 7.5), fa(9201, "RB", 20.0)]
    default = plan(adds)
    assert default.drop is not None and default.drop.player_id == 204  # the RB chain wins
    p = plan(adds, drop_id=304)  # Eric re-points the drop to the 6.0 WR
    assert p.drop is not None and (p.drop.player_id, p.drop.score) == (304, 600)
    assert [(lk.add_id, lk.gain) for lk in p.links] == [(9101, 800)]  # recomputed vs 6.0
    assert [(x.player_id, x.reason) for x in p.left_out] == [
        (9102, "under 3.0 pts with P304"),  # 7.5 - 6.0 = 1.5
        (9201, "not a WR"),
    ]
    assert [e.player_id for e in p.droppables] == [e.player_id for e in default.droppables]


def test_repoint_to_non_droppable_raises() -> None:
    with pytest.raises(ValueError):
        plan([fa(9101, proj=14.0)], drop_id=301)  # a starter
    with pytest.raises(ValueError):
        plan([fa(9101, proj=14.0)], drop_id=424242)


def test_starter_comparison_lowest_eligible_starter() -> None:
    r = roster()
    kick = kickoffs_for(r)
    res = lineup(r, kick)
    add = fa(9101, "WR", 14.0)
    cmp = starter_comparison(add, r, res)
    assert cmp is not None
    # the WRs start in 301 (15.0), 302 (11.0) and the flex 303 (10.0): 303 is the lowest
    assert (cmp.starter_id, cmp.starter_name) == (303, "P303")
    assert (cmp.starter_hundredths, cmp.add_hundredths, cmp.difference) == (1000, 1400, 400)
    # a K slot is only eligible for the kicker
    kicker = starter_comparison(fa(9601, "K", 9.0, eligible=(17, 20)), r, res)
    assert kicker is not None and kicker.starter_id == 601 and kicker.difference == 100
    assert starter_comparison(fa(9999, "WR", 14.0, eligible=(20, 21)), r, res) is None
    assert starter_comparison(fa(9998, "WR", 14.0, eligible=(99,)), r, res) is None
    # a tie goes to the lower player id
    tied = [replace(e, projection=10.0) if e.player_id == 302 else e for e in r]
    tres = lineup(tied, kickoffs_for(tied))
    tie = starter_comparison(add, tied, tres)
    assert tie is not None and tie.starter_id == 302


def test_factor_multiplies_add_score() -> None:
    bare = plan([fa(9101, proj=6.2)])
    assert bare.links == ()  # 6.20 - 4.00 = 2.20, under the bar
    p = plan([fa(9101, proj=6.2)], factors={9101: Factor(1.15, "role growing")})
    assert [lk.add_id for lk in p.links] == [9101]
    link = p.links[0]
    assert link.score == round(6.2 * 1.15 * 100) == 713  # rounded once, at the end
    assert link.gain == 313
    assert (link.factor, link.factor_reason) == (1.15, "role growing")
    # a plain float works too and has no reason; an add without a factor is 1.0
    q = plan([fa(9101, proj=6.2), fa(9102, proj=12.0)], factors={9101: 1.15})
    by_id = {lk.add_id: lk for lk in q.links}
    assert (by_id[9101].factor, by_id[9101].factor_reason) == (1.15, None)
    assert (by_id[9102].factor, by_id[9102].factor_reason) == (1.0, None)
    # the starter comparison shows the add's own projection, not the factored one
    assert link.starter is not None and link.starter.add_hundredths == 620


def test_empty_plan_shape() -> None:
    # an add with a bye in week 17 and one under the bar: no chain, but the facts are filled
    adds = [fa(9101, proj=10.0, projections=((16, 10.0),)), fa(9102, proj=5.0)]
    p = plan(adds, weeks=[16, 17])
    assert p.drop is None and p.links == () and p.land_chance == 0.0 and p.cutoff_ms is None
    assert sorted(e.player_id for e in p.droppables) == [203, 204, 304, 305, 402]
    assert len(p.droppables) == 5
    assert [(x.player_id, x.reason) for x in p.left_out][0] == (9101, "no projection in week 17")
    assert p.drop_candidates == 5
    # nobody to drop at all
    starters_only = roster()[:9]
    q = plan([fa(9101, proj=30.0)], r=starters_only)
    assert q.drop is None and q.links == () and q.droppables == () and q.drop_candidates == 0
    assert q.add_candidates == 1 and q.land_chance == 0.0
    # no free agents at all
    assert plan([]).links == ()


def test_chain_reads_add_projections_by_week() -> None:
    # the chain reads add.projections when present and falls back to this week's projection
    both = fa(9101, proj=10.0, projections=((16, 10.0), (17, 6.0)))
    p = plan([both], weeks=[16, 17])
    assert p.links[0].score == 1300  # 10 + 0.5 x 6
    fallback = plan([fa(9101, proj=10.0)])
    assert fallback.links[0].score == 1000


def test_cutoff_two_hours_before_earliest_waiver_date() -> None:
    # one active team ahead and every add trending: gone 0.34 each, the chain lands 0.8844 after
    # two links (1 - 0.34^2), under 0.90, so all three links stay
    adds = [
        fa(9101, proj=14.0, process=PROCESS_MS + 5_000, change=10.0),
        fa(9102, proj=12.0, process=PROCESS_MS, change=10.0),
        fa(9103, proj=10.0, process=PROCESS_MS + 10_000, change=10.0),
    ]
    p = plan(adds, teams=teams(1))
    assert CUTOFF_BEFORE_MS == 2 * 3_600_000
    assert [lk.cutoff_ms for lk in p.links] == [
        PROCESS_MS + 5_000 - CUTOFF_BEFORE_MS, PROCESS_MS - CUTOFF_BEFORE_MS,
        PROCESS_MS + 10_000 - CUTOFF_BEFORE_MS,
    ]
    assert p.cutoff_ms == PROCESS_MS - CUTOFF_BEFORE_MS


def test_cutoff_none_when_a_date_is_missing() -> None:
    p = plan([fa(9101, proj=14.0), fa(9102, proj=12.0, process=None)])
    assert p.links[1].waiver_process_ms is None and p.links[1].cutoff_ms is None
    assert p.links[0].cutoff_ms == PROCESS_MS - CUTOFF_BEFORE_MS
    assert p.cutoff_ms is None  # the caller posts no card


def test_chain_deterministic() -> None:
    adds = [fa(9100 + i, "WR" if i % 3 else "RB", 20.0 - i, change=float(i)) for i in range(12)]
    ahead = teams(3, holes=frozenset({POS["RB"]}))
    base = plan(adds, teams=ahead)
    for seed in range(5):
        rng = random.Random(seed)
        shuffled_adds, shuffled_roster = adds[:], roster()
        rng.shuffle(shuffled_adds)
        rng.shuffle(shuffled_roster)
        again = plan(shuffled_adds, r=shuffled_roster, teams=ahead)
        assert again.links == base.links
        assert again.drop == base.drop and again.left_out == base.left_out
        assert [e.player_id for e in again.droppables] == [e.player_id for e in base.droppables]


def test_excluded_ids_are_not_reused() -> None:
    p = plan([fa(9101, proj=14.0), fa(9102, proj=12.0)], excluded=frozenset({305, 9101}))
    assert p.drop is not None and p.drop.player_id == 304  # 305 already used by a filed claim
    assert [lk.add_id for lk in p.links] == [9102]


def test_no_weeks_is_an_error() -> None:
    with pytest.raises(ValueError):
        plan([fa(9101)], weeks=[])


def test_get_free_agents_passes_weeks() -> None:
    config = load_all_leagues()["espn_davis_drive"]
    league = make_league()
    for item in league.free_agents:
        item["player"]["stats"].append(
            {"seasonId": 2026, "statSourceId": 1, "statSplitTypeId": 1, "scoringPeriodId": 17,
             "appliedTotal": 5.0}
        )
    net = Net({"6012": league})
    adapter = EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=net.espn)
    assert all(a.projections == () for a in adapter.get_free_agents(config, WEEK).agents)
    pool = adapter.get_free_agents(config, WEEK, weeks=[WEEK, 17])
    assert pool.agents and all(dict(a.projections)[17] == 5.0 for a in pool.agents)
    assert all(dict(a.projections)[WEEK] == a.projection for a in pool.agents)
    entries = adapter.get_roster(config, 2, WEEK, weeks=[WEEK])
    assert entries and all(
        dict(e.projections).get(WEEK) == e.projection for e in entries if e.projection is not None
    )
    assert net.unexpected == []
