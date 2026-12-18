"""News headlines must carry the asked player's own playerId (general Story items have none)."""

from __future__ import annotations

import httpx
from autopilot_fakes import load

from audible.adapters.espn import NEWS_LIMIT, EspnNewsClient, parse_headline

PID = 4430737
FULL = "Williams (toe) practiced fully Thursday, Greg Beacham of the Associated Press reports."


def _feed(*items: dict[str, object]) -> dict[str, object]:
    return {"feed": list(items)}


def test_skips_story_without_player_id() -> None:
    assert parse_headline(load("news_mixed.json"), PID) == FULL


def test_no_matching_id_means_no_headline() -> None:
    assert parse_headline(load("news_mixed.json"), 1234567) is None


def test_string_digit_id_matches() -> None:
    assert parse_headline(_feed({"playerId": "4430737", "headline": "x"}), PID) == "x"


def test_bool_and_float_ids_do_not_match() -> None:
    assert parse_headline(_feed({"playerId": True, "headline": "x"}), 1) is None
    assert parse_headline(_feed({"playerId": 4430737.5, "headline": "x"}), PID) is None
    assert parse_headline(_feed({"playerId": 4430737.0, "headline": "x"}), PID) is None


def test_empty_headline_is_skipped() -> None:
    payload = _feed(
        {"playerId": PID, "headline": "   "},
        {"playerId": PID, "headline": " next "},
    )
    assert parse_headline(payload, PID) == "next"


def test_client_asks_for_more_items_and_picks_own() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load("news_mixed.json"))

    client = EspnNewsClient(transport=httpx.MockTransport(handler))
    assert client.latest_headline(PID) == FULL
    assert seen[0].url.params["limit"] == str(NEWS_LIMIT) == "10"
