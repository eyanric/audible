"""Pin the lineup, waiver-advice and history rules nothing guarded
(docs/reviews/autopilot-test-strength-2026-12-26.md).

Each test below passes on the code as it is and goes red on one deliberate break the review
made and the suite did not notice: a starter whose pro team the schedule does not know, the
earliest kickoff that decides when a projection-only move goes, the role factor an add earns,
a depth rank shared with the add, readings recorded out of order. The comment above a test
names the review's ids (F-NN, Gn-nn).

Offline, on the fakes of autopilot_fakes and the gather helpers of test_autopilot_waiver_inputs.
"""

from __future__ import annotations

import copy

from autopilot_fakes import (
    SWID_B,
    WEEK,
    base_roster,
    kickoffs_for,
    load,
    make_league,
    minutes,
    replace,
    solve,
)
from test_autopilot_news_factor import ADD as NF_ADD
from test_autopilot_news_factor import STAR as NF_STAR
from test_autopilot_news_factor import _ids
from test_autopilot_waiver_inputs import (
    ADD,
    CONFIG,
    DAY,
    LEAGUE,
    NEWS_AT,
    NOW,
    FakeReads,
    fx,
    gather,
    star_news,
)
from test_autopilot_waiver_inputs import WEEK as W17

from audible.adapters.espn import Transaction, TransactionItem, parse_free_agents
from audible.autopilot.news_factor import DepthRow, depth_ahead
from audible.autopilot.projection_history import ProjectionHistory, Reading
from audible.autopilot.waiver_inputs import active_of
from audible.config import load_all_leagues

LEAGUE_A, LEAGUE_B = "espn_davis_drive", "espn_green_hope"


def espn_id(key):
    """The ESPN league id of a configured league: read from leagues/*.toml, never written here."""
    return load_all_leagues()[key].league_id


def moved(result):
    return {m.player_id: (m.from_slot, m.to_slot) for m in result.moves}


# F-03, G4-17
def test_a_starter_whose_pro_team_is_not_in_the_schedule_is_benched():
    """G4-17: a rostered player whose pro team the schedule does not know (proTeamId 0, a released
    player) has no game: the guard reads it as a bye and benches him."""
    roster = base_roster()
    table = kickoffs_for(roster)
    roster = replace(roster, 301, pro_team_id=0)  # not in the table
    result = solve(roster, table)
    assert moved(result).get(301) == (4, 20), (moved(result), result.locked)


# F-06, G5-26
def test_a_player_ranked_level_with_the_add_is_not_ahead_of_him():
    """G5-26: the add and SECOND share depth rank 2 on one team; only STAR (rank 1) is ahead."""
    rows = [
        DepthRow("00-0033002", "AAA", "RB", 1),  # STAR
        DepthRow("00-0033003", "AAA", "RB", 2),  # SECOND, level with the add
        DepthRow("00-0033001", "AAA", "RB", 2),  # the add
    ]
    assert depth_ahead(rows, _ids(), NF_ADD, 2) == (NF_STAR,)


# F-10, G4-35
def test_earliest_moved_kickoff_decides_when_projection_moves_go(make_net, run):
    """G4-35: two projection-only swaps; the first player's game is 60 minutes away (inside the
    90-minute window), the second's 300 minutes away. The Thursday-style early swap must be
    written."""
    league = make_league()
    league.edit(203, proj=14.0)  # bench RB beats starter RB Two (12.0) by 2.0
    league.edit(304, proj=14.0)  # bench WR beats starter WR Two (11.0) by 3.0
    net = make_net(league)
    net.all_kickoffs(minutes(300))
    for team in (4, 5):  # RB Two (4) and RB Three (5)
        net.kickoff(team, minutes(60))
    assert run(net, LEAGUE_A, apply=True) == 0
    assert len(net.posts) == 1, net.relay


# F-12, G3-41
def test_an_add_that_clears_the_bar_only_with_the_role_factor_still_gets_it():
    """G3-41: raw gain 2.50 over the drop (under the 3.00 bar); with the 1.15 role factor 3.62."""
    payload = fx("free_agents.json")
    item = next(p for p in payload["players"] if p["id"] == ADD)
    for s in item["player"]["stats"]:
        if s["scoringPeriodId"] == W17 and s["statSourceId"] == 1 and s["statSplitTypeId"] == 1:
            s["appliedTotal"] = 7.5
    pool = parse_free_agents(payload, season=CONFIG.season, week=W17, weeks=(W17,))
    old = ProjectionHistory()
    old.record(LEAGUE, ADD, Reading(NEWS_AT - 1000, W17, 750, None))
    inputs, _, _ = gather(FakeReads(free_agents=pool), news=star_news(), history=old)
    assert ADD in inputs.factors
    assert ADD in [k.add_id for k in inputs.build().links], inputs.build().left_out


# F-15, G4-09
def test_a_gain_of_exactly_half_a_point_is_made():
    """G4-09: MIN_GAIN is 0.5 and the rule says a change SMALLER than it is dropped."""
    roster = replace(replace(base_roster(), 202, proj=9.0), 203, proj=9.5)
    result = solve(roster)
    assert moved(result) == {202: (2, 20), 203: (20, 2)}, (result.moves, result.dropped)


# F-24, G4-31
def test_after_a_lineup_stop_the_next_league_is_not_even_read(make_net, run):
    """G4-31: the first league's write is refused (STOP); nothing more is touched this run, in
    any league."""
    league_a = make_league(espn_id(LEAGUE_A))
    league_a.edit(201, status="OUT")
    league_a.write_mode = "status409"
    league_b = make_league(espn_id(LEAGUE_B), swid=SWID_B, mine_first=False)
    league_b.edit(201, status="OUT")
    net = make_net(league_a, league_b)
    assert run(net, LEAGUE_A, LEAGUE_B, apply=True) == 3
    assert league_b.reads == 0, [t for t in net.relay if "lineup move" in t]


# F-27, G5-39, G5-34, G5-35
def test_readings_stay_in_time_order_when_an_older_one_is_recorded_late():
    """G5-34/35/39: the docstring promises a late-recorded older reading 'lands in time order'."""
    h = ProjectionHistory()
    h.record("L", 7, Reading(2000, 17, 1100, "OUT"))
    h.record("L", 7, Reading(1000, 17, 900, None))  # recorded late (clock stepped back, a replay)
    assert h.latest("L", 7) == Reading(2000, 17, 1100, "OUT")
    assert h.last_before("L", 7, 1500) == Reading(1000, 17, 900, None)
    assert h.status_since("L", 7) == 2000


def _tx(status: str, execution_type: str = "EXECUTE") -> Transaction:
    return Transaction(
        id="t1", team_id=3, type="WAIVER", status=status, execution_type=execution_type,
        related_id=None, proposed_ms=NOW - DAY, process_ms=NOW - 2 * DAY,
        items=(TransactionItem(9101, "ADD", -1, 3), TransactionItem(203, "DROP", 3, -1)),
    )


# F-28, G3-38
def test_only_an_executed_add_makes_a_team_active():
    """G3-38: a claim that ended CANCELED (or failed) is not 'a team making moves'."""
    assert active_of([_tx("EXECUTED")], 3, NOW) is True
    assert active_of([_tx("CANCELED")], 3, NOW) is False
    assert active_of([_tx("FAILED_PLAYERALREADYDROPPED")], 3, NOW) is False


# F-34, G6-20
def test_an_item_with_an_unlisted_status_and_no_team_is_not_a_free_agent():
    """G6-20: ESPN lists a player as ONTEAM (status) with onTeamId 0; he is not available."""
    payload = copy.deepcopy(load("free_agents.json"))
    item = payload["players"][0]
    item["status"] = "ONTEAM"
    item["onTeamId"] = 0
    pool = parse_free_agents(payload, season=2026, week=WEEK)
    assert item["id"] not in {a.player_id for a in pool.agents}, [a.status for a in pool.agents]

