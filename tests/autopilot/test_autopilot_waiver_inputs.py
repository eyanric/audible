"""The ESPN reads and the pure inputs of one waiver pass (job 4a). Offline: the adapter sits
behind an httpx.MockTransport that fails on any request it does not expect."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from autopilot_fakes import S2_A, SWID_A

from audible.adapters.espn import (
    EspnAdapter,
    FreeAgent,
    FreeAgentPool,
    Headline,
    LeagueWeek,
    PoolStatus,
    RosterEntry,
    Transaction,
    TransactionItem,
    WaiverTeam,
    build_waiver_body,
    is_cancel_of,
    parse_all_rosters,
    parse_free_agents,
    parse_league_week,
    parse_pool_statuses,
    parse_roster_entries,
    parse_transactions,
)
from audible.autopilot import waiver_inputs as wi
from audible.autopilot.chain import Factor, TeamAhead, build_chain
from audible.autopilot.news_factor import ROLE_FACTOR, DepthRow
from audible.autopilot.projection_history import ProjectionHistory, Reading
from audible.config import load_all_leagues

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "autopilot" / "waiver_service"
CONFIG = load_all_leagues()["espn_davis_drive"]
LEAGUE = CONFIG.key
NOW = 1798563600000  # Tue 2026-12-29 17:00Z (the fixtures are built around it)
DAY = 86_400_000
WEEK = 17
ME = 1
SLOTS = {0: 1, 2: 2, 4: 2, 6: 1, 16: 1, 17: 1, 23: 1}


def fx(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def week_payload() -> dict[str, Any]:
    return fx("league_week.json")


def league_week() -> LeagueWeek:
    return parse_league_week(week_payload())


def kickoffs_for_everyone() -> dict[int, int | None]:
    """Every pro team id the fixtures use kicks off five days out."""
    ids: set[int] = set()
    for name in ("mroster.json", "free_agents.json", "pool.json"):
        for item in _players(fx(name)):
            ids.add(int(item["proTeamId"]))
    return {i: NOW + 5 * DAY for i in ids}


def _players(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in payload.get("teams", []):
        for e in t["roster"]["entries"]:
            out.append(e["playerPoolEntry"]["player"])
    for p in payload.get("players", []):
        out.append(p["player"])
    return out


# --- espn.py: the new reads ---------------------------------------------------------------


def test_parse_all_rosters() -> None:
    rosters = parse_all_rosters(fx("mroster.json"), season=2026, week=WEEK)
    assert sorted(rosters) == [1, 2, 3, 4]  # the team without an id is skipped
    assert len(rosters[1]) == 14 and len(rosters[2]) == 7
    mine = parse_roster_entries(fx("mroster.json"), 1, season=2026, week=WEEK)
    assert rosters[1] == mine  # the same entry parser, so the same records
    qb = rosters[2][0]
    assert (qb.player_id, qb.injury_status, qb.projection, qb.position_id) == (1101, "OUT", 18.0, 1)
    assert parse_all_rosters({"teams": "nope"}, season=2026, week=WEEK) == {}


def test_parse_transactions() -> None:
    txs = parse_transactions(fx("mtransactions2.json"))
    by_id = {t.id: t for t in txs}
    assert "None" not in by_id and len(txs) == 6  # the one without an id is skipped
    done = by_id["tx-1"]
    assert (done.team_id, done.type, done.status, done.execution_type) == (
        2, "WAIVER", "EXECUTED", "EXECUTE",
    )
    assert done.proposed_ms == NOW - 4 * DAY and done.process_ms == NOW - 3 * DAY
    assert done.related_id is None
    assert done.items == (
        TransactionItem(7001, "ADD", -1, 2), TransactionItem(7002, "DROP", 2, -1),
    )
    cancel = by_id["tx-3"]
    assert (cancel.execution_type, cancel.related_id, cancel.status) == (
        "CANCEL", "tx-2", "CANCELED",
    )
    assert cancel.items == () and cancel.process_ms is None
    failed = by_id["tx-4"]
    assert (failed.type, failed.status) == ("WAIVER_ERROR", "FAILED_PLAYERALREADYDROPPED")
    odd = by_id["42"]  # an int id reads as text; a player id that is not an int is skipped
    assert odd.team_id is None and odd.items == (TransactionItem(7006, "ADD", None, None),)
    assert parse_transactions({}) == () and parse_transactions({"transactions": 3}) == ()


def test_is_cancel_of() -> None:
    cancel = Transaction("c1", 3, "WAIVER", "CANCELED", "CANCEL", "12345", None, None, ())
    assert is_cancel_of(cancel, "12345") and is_cancel_of(cancel, 12345)
    assert not is_cancel_of(cancel, "12346")
    not_a_cancel = Transaction("c2", 3, "WAIVER", "EXECUTED", "EXECUTE", "12345", None, None, ())
    assert not is_cancel_of(not_a_cancel, 12345)  # same related id, but it is not a cancel
    assert not is_cancel_of(
        Transaction("c3", 3, "WAIVER", "CANCELED", "CANCEL", None, None, None, ()), "None"
    )


def test_get_transactions_filter_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=fx("mtransactions2.json"))

    adapter = EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))
    txs = adapter.get_transactions(CONFIG, 16)
    assert len(txs) == 6
    (request,) = seen
    assert request.method == "GET" and request.url.host == "lm-api-reads.fantasy.espn.com"
    assert request.url.params.get_list("view") == ["mTransactions2"]
    assert request.url.params.get("scoringPeriodId") == "16"
    assert request.url.params.get("_"), "cache buster missing"
    assert json.loads(request.headers["x-fantasy-filter"]) == {
        "transactions": {"filterType": {"value": ["WAIVER", "WAIVER_ERROR", "FREEAGENT"]}}
    }
    for bad in (httpx.Response(200, json=[1]), httpx.Response(500)):
        broken = EspnAdapter(
            swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(lambda _r, b=bad: b)
        )
        with pytest.raises((RuntimeError, httpx.HTTPStatusError)):
            broken.get_transactions(CONFIG, 16)


def test_get_all_rosters_reads_one_roster_view() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=fx("mroster.json"))

    adapter = EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))
    assert sorted(adapter.get_all_rosters(CONFIG, WEEK)) == [1, 2, 3, 4]
    (request,) = seen
    assert request.url.params.get_list("view") == ["mRoster"]
    assert request.url.params.get("scoringPeriodId") == "17" and request.url.params.get("_")


def test_parse_pool_statuses() -> None:
    statuses = parse_pool_statuses(fx("pool.json")["players"])
    by_id = {s.player_id: s for s in statuses}
    assert by_id[8001] == PoolStatus(8001, 2, 30, 2, "OUT", "Star Rusher")
    assert by_id[9101] == PoolStatus(9101, 0, 30, 2, None, "Adam Add")
    raw: list[dict[str, Any]] = [
        {"onTeamId": 5, "player": {"fullName": "No Id"}},
        {"id": 77, "player": {"fullName": "Item Id", "defaultPositionId": 3}},
        {"onTeamId": 5},
    ]
    only = parse_pool_statuses(raw)
    assert [(s.player_id, s.on_team_id, s.position_id, s.name) for s in only] == [
        (77, 0, 3, "Item Id")
    ]


def test_post_waiver_cancel_body() -> None:
    posts: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "lm-api-writes.fantasy.espn.com"
        assert request.url.path.endswith(f"/leagues/{CONFIG.league_id}/transactions/")
        posts.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "c-1", "status": "EXECUTED"})

    adapter = EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))
    adapter.post_waiver_cancel(CONFIG, ME, WEEK, "claim-9")
    (body,) = posts
    claim = build_waiver_body(team_id=ME, member_id=SWID_A, week=WEEK, add_id=1, drop_id=2)
    assert body == {**claim, "executionType": "CANCEL", "relatedTransactionId": "claim-9",
                    "items": []}
    assert claim["executionType"] == "EXECUTE"  # the claim body itself is unchanged
    with pytest.raises(Exception, match="cookie|SWID|credential|not set|missing"):
        EspnAdapter(
            swid="", espn_s2="", transport=httpx.MockTransport(lambda _r: pytest.fail("no call"))
        ).post_waiver_cancel(CONFIG, ME, WEEK, "claim-9")


def test_league_week_keeps_matchup_period_map() -> None:
    week = league_week()
    assert week.matchup_periods == {15: (15,), 16: (16,), 17: (17,)}
    assert week.matchup_period_of(16) == 16 and week.matchup_period_of(40) is None
    old = parse_league_week(json.loads(
        (FIX.parent / "league_week.json").read_text(encoding="utf-8")
    ))
    assert old.matchup_periods == {}  # an older payload still parses, with no map
    assert old.matchup_tier(2) == "NONE" and (old.scoring_period, old.matchup_period) == (16, 16)
    odd = week_payload()
    odd["settings"]["scheduleSettings"]["matchupPeriods"] = {
        "1": [1, 2], "x": [3], "2": "nope", "3": [], "4": [True, 8]
    }
    assert parse_league_week(odd).matchup_periods == {1: (1, 2), 4: (8,)}
    odd["settings"]["scheduleSettings"] = "nope"
    assert parse_league_week(odd).matchup_periods == {}


def test_matchup_tier_in_later_period() -> None:
    payload = week_payload()
    payload["status"] = {"latestScoringPeriod": 15, "currentMatchupPeriod": 15}
    week = parse_league_week(payload)
    assert week.matchup_tier(ME) == "NONE"  # unchanged: the current matchup period
    assert week.matchup_tier_in(ME, 17) == "WINNERS_BRACKET"
    assert week.matchup_tier_in(ME, 16) == "NONE"
    assert week.matchup_tier_in(ME, 18) is None  # no schedule item that period
    assert week.matchup_tier_in(99, 17) is None  # a team with no matchup


# --- waiver_inputs: which week ------------------------------------------------------------


def test_claim_week_none_after_a_kickoff() -> None:
    week = league_week()
    later = {1: NOW + DAY, 2: NOW + 2 * DAY, 3: None}  # a bye is no kickoff
    assert wi.claim_week(week, later, NOW) == 17
    assert wi.claim_week(week, {1: NOW - 1, 2: NOW + DAY}, NOW) is None
    assert wi.claim_week(week, {1: NOW}, NOW) is None  # kicking off right now has started
    assert wi.claim_week(week, {}, NOW) == 17


def test_counted_weeks_week17_only() -> None:
    week = league_week()
    assert wi.counted_weeks(week_payload()["settings"], week, ME, 17) == ((17,), "WINNERS_BRACKET")
    assert wi.counted_weeks({}, week, 4, 17) == ((17,), "WINNERS_BRACKET")


def test_counted_weeks_later_writable_periods_count() -> None:
    payload = week_payload()
    payload["status"] = {"latestScoringPeriod": 15, "currentMatchupPeriod": 15}
    week = parse_league_week(payload)
    assert wi.counted_weeks({}, week, ME, 15) == ((15, 16, 17), "NONE")
    # period 16 is a consolation game: it is skipped, 17 still counts
    payload["schedule"][1]["playoffTierType"] = "LOSERS_CONSOLATION_LADDER"
    assert wi.counted_weeks({}, parse_league_week(payload), ME, 15) == ((15, 17), "NONE")
    # nothing at or past 18 ever counts, however ESPN maps it
    payload["settings"]["scheduleSettings"]["matchupPeriods"]["17"] = [17, 18]
    payload["schedule"][1]["playoffTierType"] = "NONE"
    assert wi.counted_weeks({}, parse_league_week(payload), ME, 15)[0] == (15, 16, 17)
    # a matchup period of two scoring periods: the second one counts with it
    payload["settings"]["scheduleSettings"]["matchupPeriods"]["15"] = [15, 16]
    assert wi.counted_weeks({}, parse_league_week(payload), ME, 15)[0] == (15, 16, 17)


def test_counted_weeks_consolation_and_no_matchup_read_only() -> None:
    payload = week_payload()
    payload["schedule"][2]["playoffTierType"] = "LOSERS_CONSOLATION_LADDER"
    weeks, tier = wi.counted_weeks({}, parse_league_week(payload), ME, 17)
    assert (weeks, tier) == ((17,), "LOSERS_CONSOLATION_LADDER")
    assert not wi.is_writable_tier(tier)
    payload["schedule"][2]["playoffTierType"] = "SOMETHING_NEW"
    assert not wi.is_writable_tier(wi.counted_weeks({}, parse_league_week(payload), ME, 17)[1])
    assert wi.counted_weeks({}, league_week(), 99, 17) == ((17,), None)  # no matchup
    assert not wi.is_writable_tier(None)
    assert wi.is_writable_tier("NONE") and wi.is_writable_tier("WINNERS_BRACKET")


def test_counted_weeks_unknown_map_this_week_only() -> None:
    payload = week_payload()
    del payload["settings"]["scheduleSettings"]
    payload["status"] = {"latestScoringPeriod": 15, "currentMatchupPeriod": 15}
    week = parse_league_week(payload)
    assert wi.counted_weeks(None, week, ME, 15) == ((15,), "NONE")  # later weeks unknown
    # a week the unknown map cannot place, other than ESPN's own, has no tier at all
    assert wi.counted_weeks(None, week, ME, 16) == ((16,), None)
    # the settings argument is a fallback source for the map
    full = week_payload()
    assert wi.counted_weeks(full["settings"], week, ME, 15) == ((15, 16, 17), "NONE")


# --- waiver_inputs: the teams ahead ---------------------------------------------------------


def _entry(pid: int, pos: int, proj: float | None, status: str | None = None) -> RosterEntry:
    return RosterEntry(pid, f"P{pid}", 20, False, (20,), pid, status, pos, proj)


def test_holes_by_exact_slots() -> None:
    roster = [
        _entry(1, 1, 18.0),                      # QB ok
        _entry(2, 2, 11.0), _entry(3, 2, 9.0, "OUT"),  # one RB healthy: needs 2
        _entry(4, 3, 12.0), _entry(5, 3, 8.0, "QUESTIONABLE"),  # WR: two startable
        _entry(6, 4, 0.0),                       # TE with no projection to speak of
        _entry(7, 5, None),                      # K without a projection
        _entry(8, 16, 6.0, "DOUBTFUL"),          # D/ST doubtful
    ]
    assert wi.holes_of(roster, SLOTS) == frozenset({2, 4, 5, 16})
    healthy = roster + [_entry(9, 2, 5.0), _entry(10, 4, 3.0), _entry(11, 5, 7.0),
                        _entry(12, 16, 4.0)]
    assert wi.holes_of(healthy, SLOTS) == frozenset()
    # a slot the league does not have is never a hole, and flex (23) is ignored
    assert wi.holes_of([], {23: 3, 0: 0}) == frozenset()
    assert wi.holes_of([], {0: 1}) == frozenset({1})
    # IR and suspension count as unavailable
    assert wi.holes_of([_entry(1, 1, 9.0, "INJURY_RESERVE")], {0: 1}) == frozenset({1})
    assert wi.holes_of([_entry(1, 1, 9.0, "SUSPENSION")], {0: 1}) == frozenset({1})


def test_active_last_14_days() -> None:
    txs = parse_transactions(fx("mtransactions2.json"))
    assert wi.active_of(txs, 2, NOW)  # an executed waiver add 3 days ago
    assert not wi.active_of(txs, 3, NOW)  # canceled claim and its cancel
    assert not wi.active_of(txs, 4, NOW)  # a failed claim, and a free-agent add 20 days ago
    assert not wi.active_of(txs, 9, NOW)

    def add(ago_days: float, **kw: Any) -> Transaction:
        base: dict[str, Any] = {
            "id": "t", "team_id": 5, "type": "FREEAGENT", "status": "EXECUTED",
            "execution_type": "EXECUTE", "related_id": None, "proposed_ms": None,
            "process_ms": NOW - int(ago_days * DAY),
            "items": (TransactionItem(1, "ADD", -1, 5),),
        }
        return Transaction(**{**base, **kw})

    assert wi.active_of([add(13.9)], 5, NOW) and not wi.active_of([add(14.1)], 5, NOW)
    assert not wi.active_of([add(1, items=(TransactionItem(1, "DROP", 5, -1),))], 5, NOW)
    assert not wi.active_of([add(1, process_ms=None)], 5, NOW)
    assert not wi.active_of([add(-1)], 5, NOW)  # not processed yet
    assert not wi.active_of([add(1, type="TRADE_ACCEPT")], 5, NOW)


def test_teams_ahead_by_rank_and_none_rank() -> None:
    rosters = parse_all_rosters(fx("mroster.json"), season=2026, week=WEEK)
    txs = parse_transactions(fx("mtransactions2.json"))
    waiver = (
        WaiverTeam(1, 3, 2), WaiverTeam(2, 1, 5), WaiverTeam(3, 2, 1), WaiverTeam(4, 4, 0),
    )
    ahead = wi.teams_ahead(waiver, ME, rosters, txs, SLOTS, now_ms=NOW)
    assert [t.team_id for t in ahead] == [2, 3]  # ranks 1 and 2; rank 4 is behind
    two, three = ahead
    assert two == TeamAhead(2, frozenset({1, 5}), True)  # QB out, no kicker; executed add
    assert three == TeamAhead(3, frozenset(), False)
    # Eric's own rank None: every other team counts as ahead, by team id
    no_mine = (WaiverTeam(1, None, 2), *waiver[1:])
    assert [t.team_id for t in wi.teams_ahead(no_mine, ME, rosters, txs, SLOTS, now_ms=NOW)] == [
        2, 3, 4,
    ]
    # another team's rank None: it counts as ahead too
    other_none = (waiver[0], WaiverTeam(2, None, 5), waiver[2], waiver[3])
    assert [t.team_id for t in wi.teams_ahead(other_none, ME, rosters, txs, SLOTS, now_ms=NOW)] == [
        2, 3,
    ]
    # a tie is not ahead; a team with no roster read has no known holes
    tie = (WaiverTeam(1, 2, 0), WaiverTeam(3, 2, 0), WaiverTeam(9, 1, 0))
    only = wi.teams_ahead(tie, ME, rosters, txs, SLOTS, now_ms=NOW)
    assert [(t.team_id, t.holes) for t in only] == [(9, frozenset())]


# --- gather ---------------------------------------------------------------------------------


@dataclass
class FakeReads:
    """The reads gather makes, from the fixtures, and a record of every call."""

    roster_payload: dict[str, Any] = field(default_factory=lambda: fx("mroster.json"))
    free_agents: FreeAgentPool | None = None
    pool: list[dict[str, Any]] = field(default_factory=lambda: fx("pool.json")["players"])
    periods: list[int] = field(default_factory=list[int])
    calls: list[str] = field(default_factory=list[str])

    def get_roster(
        self, config: Any, team_id: int, week: int, weeks: Sequence[int] = ()
    ) -> list[RosterEntry]:
        self.calls.append("roster")
        return parse_roster_entries(
            self.roster_payload, team_id, season=config.season, week=week, weeks=weeks
        )

    def get_all_rosters(self, config: Any, week: int) -> dict[int, list[RosterEntry]]:
        self.calls.append("all_rosters")
        return parse_all_rosters(self.roster_payload, season=config.season, week=week)

    def get_free_agents(
        self, config: Any, week: int, weeks: Sequence[int] = ()
    ) -> FreeAgentPool:
        self.calls.append("free_agents")
        if self.free_agents is not None:
            return self.free_agents
        return parse_free_agents(fx("free_agents.json"), season=config.season, week=week,
                                 weeks=weeks)

    def get_player_pool(self, config: Any) -> list[dict[str, Any]]:
        self.calls.append("pool")
        return copy.deepcopy(self.pool)

    def get_transactions(self, config: Any, period: int) -> tuple[Transaction, ...]:
        self.calls.append(f"transactions:{period}")
        self.periods.append(period)
        return parse_transactions(fx("mtransactions2.json"))


def depth_rows() -> tuple[list[DepthRow], list[dict[str, Any]]]:
    rows = [
        DepthRow(r["gsis_id"], r["team"], r["pos_abb"], r["pos_rank"]) for r in fx("depth.json")
    ]
    return rows, fx("id_map.json")


class News:
    """A news fetch with a record of who was asked."""

    def __init__(self, items: Mapping[int, Headline | None] | None = None,
                 fail: frozenset[int] = frozenset()) -> None:
        self.items = dict(items or {})
        self.fail = fail
        self.asked: list[int] = []

    def __call__(self, player_id: int) -> Headline | None:
        self.asked.append(player_id)
        if player_id in self.fail:
            raise RuntimeError("news is down")
        return self.items.get(player_id)


def gather(
    reads: FakeReads | None = None,
    *,
    news: Callable[[int], Headline | None] | None = None,
    depth: Callable[[int], Any] | None = None,
    history: ProjectionHistory | None = None,
    kickoffs: dict[int, int | None] | None = None,
    weeks: tuple[int, ...] = (WEEK,),
) -> tuple[wi.ChainInputs, FakeReads, ProjectionHistory]:
    reads = reads or FakeReads()
    history = history if history is not None else ProjectionHistory()
    inputs = wi.gather(
        adapter=reads,
        config=CONFIG,
        league_week=league_week(),
        team_id=ME,
        week=WEEK,
        weeks=weeks,
        tier="WINNERS_BRACKET",
        kickoffs=kickoffs if kickoffs is not None else kickoffs_for_everyone(),
        now_ms=NOW,
        news=news or News(),
        depth=depth or (lambda _season: depth_rows()),
        history=history,
    )
    return inputs, reads, history


STAR, ADD, BACK = 8001, 9101, 9102
NEWS_AT = NOW - DAY  # the star's out-news was published a day ago


def star_news() -> News:
    return News({STAR: Headline("Star Rusher ruled out for Week 17", NEWS_AT),
                 ADD: Headline("Adam Add expected to lead the backfield", NOW - 3_600_000)})


def test_gather_factor_uses_history_before_recording() -> None:
    # An earlier read of the add, before the news, at today's projection: ESPN has not moved it.
    old = ProjectionHistory()
    old.record(LEAGUE, ADD, Reading(NEWS_AT - 1000, WEEK, 1100, None))
    inputs, _, history = gather(news=star_news(), history=old)
    assert inputs.factors[ADD] == Factor(ROLE_FACTOR, inputs.role_reasons[ADD])
    assert "Star Rusher OUT" in inputs.role_reasons[ADD]
    assert BACK not in inputs.factors  # another team: nobody ahead of him
    assert inputs.role_reasons[BACK] == "no depth data"

    # No earlier read, and news stamped a moment AFTER now (a skewed clock): had this pass's
    # own reading been recorded first it would count as "before" the news. It must not.
    skewed = News({STAR: Headline("Star Rusher ruled out", NOW + 1000)})
    inputs, _, history = gather(news=skewed)
    assert ADD not in inputs.factors
    assert inputs.role_reasons[ADD] == "no earlier read of Adam Add"
    # ...and the pass did record it, for the next one: the add and the teammate, with status
    assert history.latest(LEAGUE, ADD) == Reading(NOW, WEEK, 1100, None)
    star = history.latest(LEAGUE, STAR)
    assert star is not None and star.status == "OUT" and star.hundredths == 1700
    # the next pass finds that reading of the star, OUT and from before the (later) item: the
    # item is a follow-up about a status Audible's history cannot date, so it dates nothing
    # (it used to count as the time of the news and give the factor)
    again, _, _ = gather(news=News({STAR: Headline("out", NOW + 2000)}), history=history)
    assert ADD not in again.factors
    assert again.role_reasons[ADD] == "no time for the news"


def _star_history(add: list[tuple[int, int]], star: list[tuple[int, str]]) -> ProjectionHistory:
    history = ProjectionHistory()
    for t, hundredths in add:
        history.record(LEAGUE, ADD, Reading(t, WEEK, hundredths, None))
    for t, status in star:
        history.record(LEAGUE, STAR, Reading(t, WEEK, 1700, status))
    return history


def test_gather_dates_the_star_by_the_history_not_by_a_follow_up_item() -> None:
    # The star went OUT two days ago; ESPN raised the add to 11.00 (today's projection) at the
    # same read. A follow-up item about the star an hour ago must not make that look unpriced.
    primed = _star_history(
        add=[(NOW - 3 * DAY, 900), (NOW - 2 * DAY, 1100)],
        star=[(NOW - 3 * DAY, "ACTIVE"), (NOW - 2 * DAY, "OUT")],
    )
    follow_up = News({STAR: Headline("Star Rusher will miss Week 17", NOW - 3_600_000)})
    inputs, _, _ = gather(news=follow_up, history=primed)
    assert ADD not in inputs.factors
    assert inputs.role_reasons[ADD] == "projection moved since the news"

    # The add has not moved since before he went out, and the only item is ten days old: the
    # history dates the status, so the factor is given.
    unmoved = _star_history(
        add=[(NOW - 3 * DAY, 1100), (NOW - 2 * DAY + 3_600_000, 1100)],
        star=[(NOW - 3 * DAY, "ACTIVE"), (NOW - 2 * DAY, "OUT")],
    )
    old_item = News({STAR: Headline("Star Rusher hurt", NOW - 10 * DAY)})
    inputs, _, _ = gather(news=old_item, history=unmoved)
    assert inputs.factors[ADD] == Factor(ROLE_FACTOR, inputs.role_reasons[ADD])
    assert "Star Rusher OUT" in inputs.role_reasons[ADD]


def test_gather_records_every_counted_week_and_prunes() -> None:
    payload = fx("free_agents.json")
    for item in payload["players"]:
        item["player"]["stats"].append(
            {"seasonId": 2026, "statSourceId": 1, "statSplitTypeId": 1, "scoringPeriodId": 18,
             "appliedTotal": 10.0}
        )
    reads = FakeReads(free_agents=parse_free_agents(payload, season=2026, week=WEEK,
                                                    weeks=(17, 18)))
    stale = ProjectionHistory()
    stale.record(LEAGUE, 555, Reading(NOW - 30 * DAY, WEEK, 100, None))
    _, _, history = gather(reads, history=stale, weeks=(17, 18))
    weeks_read = {r.week for r in (history._readings(LEAGUE, ADD))}  # pyright: ignore
    assert weeks_read == {17, 18}
    assert history.latest(LEAGUE, 555) is None  # older than the 21 days kept


def test_gather_depth_failure_gives_factor_one() -> None:
    def broken(_season: int) -> Any:
        raise OSError("no nflverse")

    inputs, _, _ = gather(news=star_news(), depth=broken)
    assert inputs.factors == {}
    assert inputs.role_reasons[ADD] == "no depth data (OSError)"
    assert ADD in inputs.headlines  # the card still gets its news
    assert inputs.build().links  # and the chain still builds


def test_gather_news_failure_gives_factor_one() -> None:
    old = ProjectionHistory()
    old.record(LEAGUE, ADD, Reading(NEWS_AT - 1000, WEEK, 1100, None))
    inputs, _, _ = gather(news=News(fail=frozenset({STAR, ADD})), history=old)
    assert ADD not in inputs.factors
    assert inputs.role_reasons[ADD] == "news unavailable for Star Rusher"
    assert ADD not in inputs.headlines


def _many_adds(count: int) -> FreeAgentPool:
    agents = tuple(
        FreeAgent(
            player_id=20_000 + i, name=f"Add {i}", status="WAIVERS", eligible_slots=(2, 23, 20),
            pro_team_id=500 + i, injury_status=None, position_id=2,
            projection=10.0 + i / 100, waiver_process_ms=NOW + DAY,
        )
        for i in range(count)
    )
    return FreeAgentPool(agents, count, 0, 0)


def test_gather_news_capped() -> None:
    reads = FakeReads(free_agents=_many_adds(45))
    kickoffs = kickoffs_for_everyone() | {500 + i: NOW + DAY for i in range(45)}
    news = News()
    inputs, _, _ = gather(reads, news=news, kickoffs=kickoffs)
    assert len(news.asked) == wi.NEWS_CAP == 30
    assert len(set(news.asked)) == 30  # nobody twice
    # the best-projected adds got the reads (highest id = highest projection)
    assert set(news.asked) == {20_000 + i for i in range(15, 45)}
    assert inputs.headlines == {}  # none had any news; the cap is on calls, not answers
    # a fetch that raises still costs its slot
    failing = News(fail=frozenset({20_044}))
    gather(FakeReads(free_agents=_many_adds(45)), news=failing, kickoffs=kickoffs)
    assert len(failing.asked) == 30


def test_gather_only_asks_about_adds_the_chain_could_use() -> None:
    news = News()
    inputs, _, _ = gather(news=news)
    # Adam Add and Bob Back clear the bar; the 4-point WR, the free agent and the OUT back do not
    assert sorted(set(news.asked) - {STAR}) == [ADD, BACK]
    assert set(inputs.role_reasons) == {ADD, BACK}


def test_gather_reads_three_periods() -> None:
    _, reads, _ = gather()
    assert reads.periods == [17, 16, 15]
    reads = FakeReads()
    wi.gather(
        adapter=reads, config=CONFIG, league_week=league_week(), team_id=ME, week=2,
        weeks=(2,), tier="NONE", kickoffs=kickoffs_for_everyone(), now_ms=NOW, news=News(),
        depth=lambda _s: depth_rows(), history=ProjectionHistory(),
    )
    assert reads.periods == [2, 1]  # nothing below period 1
    with pytest.raises(ValueError, match="start with this week"):
        wi.gather(
            adapter=FakeReads(), config=CONFIG, league_week=league_week(), team_id=ME, week=17,
            weeks=(), tier=None, kickoffs={}, now_ms=NOW, news=News(),
            depth=lambda _s: depth_rows(), history=ProjectionHistory(),
        )


def test_chain_inputs_build_equals_build_chain() -> None:
    inputs, _, _ = gather(news=star_news())
    direct = build_chain(
        roster=inputs.roster, result=inputs.result, free_agents=inputs.free_agents,
        kickoffs=inputs.kickoffs, now_ms=inputs.now_ms, weeks=inputs.weeks,
        teams_ahead=inputs.teams_ahead, factors=inputs.factors,
    )
    assert inputs.build() == direct
    assert direct.drop is not None and direct.links  # a real chain, not two empty plans
    assert direct.drop.player_id == 203
    other = next(e for e in direct.droppables if e.player_id == 204)  # re-point the drop
    assert inputs.build(204) == build_chain(
        roster=inputs.roster, result=inputs.result, free_agents=inputs.free_agents,
        kickoffs=inputs.kickoffs, now_ms=inputs.now_ms, weeks=inputs.weeks,
        teams_ahead=inputs.teams_ahead, factors=inputs.factors, drop_id=other.player_id,
    )
    # the extra fields never reach build_chain, and the bundle is frozen
    with pytest.raises(AttributeError):
        inputs.week = 3  # type: ignore[misc]
    assert (inputs.league, inputs.week, inputs.tier, inputs.team_id) == (
        LEAGUE, 17, "WINNERS_BRACKET", ME,
    )
    assert inputs.built_ms == NOW
    # excluded ids (claims already filed) are build_chain's own and are passed through
    skipped = wi.ChainInputs(**{**_fields(inputs), "excluded": frozenset({ADD})})
    assert all(link.add_id != ADD for link in skipped.build().links)


def _fields(inputs: wi.ChainInputs) -> dict[str, Any]:
    return {name: getattr(inputs, name) for name in inputs.__slots__}


def test_gather_makes_no_unexpected_request() -> None:
    """The real adapter over a transport that answers exactly the reads gather makes."""
    seen: list[str] = []
    unexpected: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        views = request.url.params.get_list("view")
        if request.method != "GET" or request.url.host != "lm-api-reads.fantasy.espn.com":
            unexpected.append(f"{request.method} {request.url}")
            return httpx.Response(599)
        if views == ["mRoster"]:
            seen.append("roster")
            return httpx.Response(200, json=fx("mroster.json"))
        if views == ["kona_player_info"]:
            body = json.loads(request.headers["x-fantasy-filter"])
            if "filterStatus" in body["players"] and request.url.params.get("scoringPeriodId"):
                seen.append("free_agents")
                return httpx.Response(200, json=fx("free_agents.json"))
            seen.append("pool")
            return httpx.Response(200, json=fx("pool.json"))
        if views == ["mTransactions2"]:
            seen.append(f"transactions:{request.url.params.get('scoringPeriodId')}")
            return httpx.Response(200, json=fx("mtransactions2.json"))
        unexpected.append(f"{request.method} {request.url}")
        return httpx.Response(599)

    adapter = EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))
    inputs = wi.gather(
        adapter=adapter, config=CONFIG, league_week=league_week(), team_id=ME, week=WEEK,
        weeks=(WEEK,), tier="WINNERS_BRACKET", kickoffs=kickoffs_for_everyone(), now_ms=NOW,
        news=star_news(), depth=lambda _s: depth_rows(), history=ProjectionHistory(),
    )
    assert unexpected == []
    assert sorted(seen) == ["free_agents", "pool", "roster", "roster", "transactions:15",
                            "transactions:16", "transactions:17"]
    assert inputs.build().links
