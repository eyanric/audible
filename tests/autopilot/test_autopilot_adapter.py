"""ESPN reads and the write call: pure parsers from fixtures, and the adapter's requests."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from autopilot_fakes import KICKOFF_MS, S2_A, SWID_A, SWID_B, WEEK, load

from audible.adapters.espn import (
    EspnAdapter,
    EspnAuthError,
    EspnDataError,
    EspnNewsClient,
    LineupItem,
    build_lineup_body,
    parse_headline,
    parse_league_week,
    parse_pro_schedule,
    parse_roster_entries,
    week_projection,
)
from audible.config import load_all_leagues
from audible.draft.sync import espn_my_team_id

CONFIG = load_all_leagues()["espn_davis_drive"]


def test_league_week_from_fixture() -> None:
    week = parse_league_week(load("league_week.json"))
    assert (week.scoring_period, week.matchup_period) == (16, 16)
    assert week.starting_slot_counts == {0: 1, 2: 2, 4: 2, 6: 1, 16: 1, 17: 1, 23: 1}
    assert week.slot_counts[20] == 7 and week.slot_counts[21] == 1  # still there, just not starting
    assert week.lock_type == "INDIVIDUAL_GAME"
    assert week.matchup_tier(2) == "NONE"
    assert week.matchup_tier(3) == "NONE"
    assert week.matchup_tier(99) is None  # no matchup this period: a different answer from "NONE"
    assert espn_my_team_id(list(week.teams), SWID_A) == 2
    assert espn_my_team_id(list(week.teams), SWID_B) is None


def test_matchup_tier_reads_only_this_matchup_period() -> None:
    payload = load("league_week.json")
    payload["schedule"] = [
        {"matchupPeriodId": 15, "playoffTierType": "WINNERS_BRACKET",
         "home": {"teamId": 2}, "away": {"teamId": 5}},
        {"matchupPeriodId": 16, "playoffTierType": "LOSERS_CONSOLATION_LADDER",
         "home": {"teamId": 5}, "away": {"teamId": 2}},
    ]
    assert parse_league_week(payload).matchup_tier(2) == "LOSERS_CONSOLATION_LADDER"
    payload["schedule"] = payload["schedule"][:1]  # only last period's matchup
    assert parse_league_week(payload).matchup_tier(2) is None


def test_league_week_without_a_week_is_an_error() -> None:
    payload = load("league_week.json")
    del payload["status"]["latestScoringPeriod"]
    with pytest.raises(EspnDataError):
        parse_league_week(payload)


def test_roster_entries_from_fixture() -> None:
    entries = parse_roster_entries(load("roster.json"), 2, season=2026, week=WEEK)
    assert len(entries) == 15  # his team only, not the other team's
    by_id = {e.player_id: e for e in entries}
    assert 999 not in by_id
    qb = by_id[101]
    assert (qb.name, qb.slot, qb.locked, qb.pro_team_id, qb.injury_status) == (
        "Fixture QB One", 0, False, 1, "ACTIVE",
    )
    assert qb.eligible_slots == (0, 20, 21)
    # this week's projection, not a season total, another week, another source or another year
    assert qb.projection == 20.0
    assert by_id[501].injury_status is None  # a D/ST has no status field
    assert by_id[701].slot == 21
    with pytest.raises(EspnDataError):
        parse_roster_entries(load("roster.json"), 3, season=2026, week=WEEK)


def test_no_projection_item_means_no_projection() -> None:
    player = load("roster.json")["teams"][1]["roster"]["entries"][0]["playerPoolEntry"]["player"]
    assert week_projection(player, 2026, WEEK) == 20.0
    assert week_projection(player, 2026, 14) is None  # no item for that week
    assert week_projection(player, 2027, WEEK) is None
    player["stats"] = [s for s in player["stats"] if s["statSourceId"] != 1]
    assert week_projection(player, 2026, WEEK) is None


def test_pro_schedule_from_fixture() -> None:
    schedule = parse_pro_schedule(load("pro_schedule.json"), 2026)
    assert schedule.kickoff(1, 16) == KICKOFF_MS  # 2026-12-27T17:00:00Z
    assert schedule.kickoff(2, 16) == KICKOFF_MS
    assert schedule.kickoff(17, 16) is None  # an empty list is a bye
    assert schedule.kickoff(17, 15) is not None
    assert schedule.kickoff(99, 16) is None  # an unknown team is not playing
    assert schedule.week_kickoffs(16)[17] is None
    assert len(schedule.all_kickoffs()) == 2  # one slate in week 15, one in week 16
    with pytest.raises(EspnDataError):
        parse_pro_schedule({"settings": {"proTeams": []}}, 2026)  # not "everyone is on bye"


def test_lineup_body_shape() -> None:
    body = build_lineup_body(
        team_id=2, member_id=SWID_A, week=16,
        items=[LineupItem(201, 2, 20), LineupItem(203, 20, 2)],
    )
    assert body == {
        "isLeagueManager": False, "teamId": 2, "type": "ROSTER", "memberId": SWID_A,
        "scoringPeriodId": 16, "executionType": "EXECUTE",
        "items": [
            {"playerId": 201, "type": "LINEUP", "fromLineupSlotId": 2, "toLineupSlotId": 20},
            {"playerId": 203, "type": "LINEUP", "fromLineupSlotId": 20, "toLineupSlotId": 2},
        ],
    }


def _adapter(handler: Any) -> EspnAdapter:
    return EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))


def test_roster_read_asks_for_this_week_with_a_cache_buster() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load("roster.json"))

    adapter = _adapter(handler)
    entries = adapter.get_roster(CONFIG, 2, WEEK)
    adapter.get_roster(CONFIG, 2, WEEK)
    assert len(entries) == 15
    params = seen[0].url.params
    assert params.get_list("view") == ["mRoster"] and params["scoringPeriodId"] == "16"
    assert seen[0].url.params["_"] != seen[1].url.params["_"]
    assert SWID_A in seen[0].headers["cookie"]


def test_reads_raise_auth_error_on_401_and_403() -> None:
    for status in (401, 403):
        adapter = _adapter(lambda _r, s=status: httpx.Response(s))  # type: ignore[misc]
        with pytest.raises(EspnAuthError):
            adapter.get_league_week(CONFIG)
        with pytest.raises(EspnAuthError):
            adapter.get_roster(CONFIG, 2, WEEK)
        with pytest.raises(EspnAuthError):
            adapter.get_pro_schedule(CONFIG)


def test_the_write_is_returned_not_judged() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(409, json={"details": "TEAM_NOT_FOUND"})

    response = _adapter(handler).post_lineup(CONFIG, 99, WEEK, [LineupItem(201, 2, 20)])
    assert response.status_code == 409  # a refusal is the caller's to act on (it sets STOP)
    request = seen[0]
    assert request.url.host == "lm-api-writes.fantasy.espn.com"
    assert request.headers["x-fantasy-platform"] == "espn-fantasy-web"
    assert request.headers["x-fantasy-source"] == "kona"
    assert json.loads(request.content)["teamId"] == 99


def test_missing_cookies_never_reach_the_write_host() -> None:
    adapter = EspnAdapter(
        swid="", espn_s2="", transport=httpx.MockTransport(lambda _r: pytest.fail("no request"))
    )
    with pytest.raises(EspnAuthError):
        adapter.post_lineup(CONFIG, 2, WEEK, [LineupItem(201, 2, 20)])


def test_news_client_is_cookie_less_and_optional() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params["playerId"] == "500":
            return httpx.Response(500)
        return httpx.Response(200, json=load("news_player.json"))

    client = EspnNewsClient(transport=httpx.MockTransport(handler))
    assert client.latest_headline(201) == "Fixture RB One ruled out with an ankle injury"
    assert client.latest_headline(500) is None  # any error is "no headline"
    request = seen[0]
    assert request.url.host == "site.api.espn.com"
    assert request.url.path == "/apis/fantasy/v2/games/ffl/news/players"
    assert dict(request.url.params) == {"limit": "10", "playerId": "201"}
    assert "cookie" not in request.headers

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    assert EspnNewsClient(transport=httpx.MockTransport(boom)).latest_headline(1) is None


@pytest.mark.parametrize("payload", [None, [], {}, {"feed": []}, {"feed": [{}]}, {"feed": ["x"]}])
def test_headline_parser_tolerates_anything(payload: object) -> None:
    assert parse_headline(payload, 1) is None
