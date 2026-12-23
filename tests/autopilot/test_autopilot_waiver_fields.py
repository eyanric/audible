"""The ESPN fields the claim chain reads: waiver date, ownership trend, projections by week,
news publish time and the waiver order. Pure parsers, offline fixtures."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from autopilot_fakes import WEEK, load

from audible.adapters.espn import (
    EspnNewsClient,
    Headline,
    WaiverTeam,
    parse_free_agents,
    parse_headline,
    parse_headline_item,
    parse_roster_entries,
    parse_waiver_teams,
)

CHAIN = Path(__file__).resolve().parents[1] / "fixtures" / "autopilot" / "chain"
NEWS_ID = 4430737


def chain_fixture(name: str) -> Any:
    return json.loads((CHAIN / name).read_text(encoding="utf-8"))


def _by_id(pool_agents: Any) -> dict[int, Any]:
    return {a.player_id: a for a in pool_agents}


def test_free_agent_waiver_fields() -> None:
    pool = parse_free_agents(chain_fixture("kona_player_info.json"), season=2026, week=16)
    agents = _by_id(pool.agents)
    one = agents[9101]
    assert one.waiver_process_ms == 1798632000000
    assert one.percent_owned == 12.5 and one.percent_change == 3.2
    two = agents[9102]  # a bool date is not a date; an int ownership is read as a float
    assert two.waiver_process_ms is None
    assert two.percent_owned == 1.0 and two.percent_change == -0.4
    three = agents[9103]  # a string date, a string ownership and a null change
    assert three.waiver_process_ms is None
    assert three.percent_owned is None and three.percent_change is None


def test_free_agent_ownership_bool_and_missing_block() -> None:
    payload = chain_fixture("kona_player_info.json")
    payload["players"][0]["player"]["ownership"] = {"percentOwned": True, "percentChange": False}
    del payload["players"][1]["player"]["ownership"]
    agents = _by_id(parse_free_agents(payload, season=2026, week=16).agents)
    assert agents[9101].percent_owned is None and agents[9101].percent_change is None
    assert agents[9102].percent_owned is None and agents[9102].percent_change is None


def test_free_agent_projections_by_week() -> None:
    pool = parse_free_agents(
        chain_fixture("kona_player_info.json"), season=2026, week=16, weeks=[17, 16]
    )
    one = _by_id(pool.agents)[9101]
    # the split-0 item (99.0) and the 2025 item (50.0) for period 17 are ignored; sorted by period
    assert one.projections == ((16, 14.0), (17, 12.0))
    assert dict(one.projections) == {16: 14.0, 17: 12.0}
    hash(one)  # frozen, so hashable
    three = _by_id(pool.agents)[9103]  # no week-17 item: that period is simply absent
    assert three.projections == ((16, 6.0),)


def test_parse_free_agents_unchanged_without_weeks() -> None:
    pool = parse_free_agents(load("free_agents.json"), season=2026, week=WEEK)
    assert pool.agents and all(a.projections == () for a in pool.agents)
    assert all(a.waiver_process_ms is None for a in pool.agents)
    # the pre-existing fields are what the old parser gave, field for field
    first = pool.agents[0]
    assert (first.player_id, first.status, first.projection) == (9001, "WAIVERS", 14.0)
    again = parse_free_agents(copy.deepcopy(load("free_agents.json")), season=2026, week=WEEK)
    assert again == pool


def test_roster_projections_by_week() -> None:
    payload = load("roster.json")
    entry = next(e for e in payload["teams"][0]["roster"]["entries"])
    stats = entry["playerPoolEntry"]["player"]["stats"]
    stats.append(
        {"seasonId": 2026, "statSourceId": 1, "statSplitTypeId": 1, "scoringPeriodId": 17,
         "appliedTotal": 7.5}
    )
    stats.append(  # another season's period 17 must not count
        {"seasonId": 2025, "statSourceId": 1, "statSplitTypeId": 1, "scoringPeriodId": 18,
         "appliedTotal": 3.0}
    )
    team_id = payload["teams"][0]["id"]
    with_weeks = parse_roster_entries(payload, team_id, season=2026, week=WEEK, weeks=[16, 17, 18])
    plain = parse_roster_entries(payload, team_id, season=2026, week=WEEK)
    assert all(e.projections == () for e in plain)
    first = with_weeks[0]
    pairs = dict(first.projections)
    assert pairs[17] == 7.5 and 18 not in pairs
    assert pairs.get(16) == first.projection
    assert [p for p, _ in first.projections] == sorted(pairs)
    # nothing but `projections` differs
    assert [(e.player_id, e.projection) for e in with_weeks] == [
        (e.player_id, e.projection) for e in plain
    ]


def test_headline_item_published() -> None:
    feed = chain_fixture("news_feed.json")
    item = parse_headline_item(feed, NEWS_ID)
    # the Story item has no playerId and never matches; text is stripped; Z parsed as UTC
    assert item == Headline("Williams (toe) practiced fully Thursday.", 1797549596000)
    stamp = "2026-12-16T21:35:20+00:00"
    plus = {"feed": [{"playerId": NEWS_ID, "headline": "h", "published": stamp}]}
    got = parse_headline_item(plus, NEWS_ID)
    assert got is not None and got.published_ms == 1797456920000
    for bad in ("garbage", "", 12345, None, "2026-12-16T21:35:20"):
        payload = {"feed": [{"playerId": NEWS_ID, "headline": "kept", "published": bad}]}
        assert parse_headline_item(payload, NEWS_ID) == Headline("kept", None)
    assert parse_headline_item({"feed": [{"playerId": NEWS_ID, "headline": "x"}]}, NEWS_ID) == (
        Headline("x", None)
    )
    story_only = {"feed": [feed["feed"][0]]}
    assert parse_headline_item(story_only, NEWS_ID) is None
    assert parse_headline_item(feed, 1) is None
    assert parse_headline_item("nope", NEWS_ID) is None


def test_headline_item_skips_blank_headline() -> None:
    feed = {"feed": [
        {"playerId": NEWS_ID, "headline": "   ", "published": "2026-12-17T00:00:00Z"},
        {"playerId": NEWS_ID, "headline": "real", "published": "2026-12-16T00:00:00Z"},
    ]}
    assert parse_headline_item(feed, NEWS_ID) == Headline("real", 1797379200000)


def test_parse_headline_still_text() -> None:
    feed = chain_fixture("news_feed.json")
    assert parse_headline(feed, NEWS_ID) == "Williams (toe) practiced fully Thursday."
    assert parse_headline(feed, 1) is None
    assert parse_headline(None, NEWS_ID) is None


def test_news_client_latest_news_and_headline() -> None:
    feed = chain_fixture("news_feed.json")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params.get("playerId") == "boom":
            return httpx.Response(500)
        return httpx.Response(200, json=feed)

    client = EspnNewsClient(transport=httpx.MockTransport(handler))
    news = client.latest_news(NEWS_ID)
    assert news is not None and news.published_ms == 1797549596000
    assert client.latest_headline(NEWS_ID) == news.text
    assert seen[0].url.params["limit"] == "10" and seen[0].url.params["playerId"] == str(NEWS_ID)
    assert "cookie" not in seen[0].headers
    failing = EspnNewsClient(transport=httpx.MockTransport(lambda _r: httpx.Response(500)))
    assert failing.latest_news(NEWS_ID) is None and failing.latest_headline(NEWS_ID) is None


def test_parse_waiver_teams() -> None:
    teams = parse_waiver_teams(chain_fixture("mteam.json"))
    assert teams == (
        WaiverTeam(1, 1, 0),
        WaiverTeam(2, None, None),  # bool rank and bool count are not numbers
        WaiverTeam(3, 2, 4),
        WaiverTeam(4, None, None),  # a float rank is not an int rank
    )  # the team without an id is skipped; sorted by team id
    assert parse_waiver_teams({}) == ()
    assert parse_waiver_teams({"teams": "x"}) == ()


@pytest.mark.parametrize("value", [True, False, "1", 1.5, None])
def test_waiver_date_must_be_a_real_int(value: Any) -> None:
    payload = chain_fixture("kona_player_info.json")
    payload["players"][0]["waiverProcessDate"] = value
    agents = _by_id(parse_free_agents(payload, season=2026, week=16).agents)
    assert agents[9101].waiver_process_ms is None
