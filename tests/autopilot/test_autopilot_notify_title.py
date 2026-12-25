"""Notices carry X-Title (their first line) and X-Priority so the relay keys each one apart."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx
from autopilot_fakes import NOW, RELAY_URL, SWID_B, Net, make_league

from audible.autopilot.run import LineupOptions, _ascii_title, run_lineup

MakeNet = Callable[..., Net]
DAVIS = "espn_davis_drive"
GREEN = "espn_green_hope"
DAVIS_NAME = "Davis Drive Alumni FF League"


def _run(net: Net, state: Path, *leagues: str, now: datetime = NOW) -> list[httpx.Headers]:
    """Run with apply and return the headers of every relay POST."""
    seen: list[httpx.Headers] = []

    def relay(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == RELAY_URL
        seen.append(request.headers)
        return httpx.Response(200)

    run_lineup(
        LineupOptions(leagues=leagues, apply=True, state_dir=state, now=now),
        transport=net.espn,
        news_transport=net.news_transport,
        notify_transport=httpx.MockTransport(relay),
        sleep=lambda _s: None,
    )
    return seen


def test_move_notice_title_is_first_line(make_net: MakeNet, state_dir: Path) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    (headers,) = _run(net, state_dir, DAVIS)
    assert headers["x-title"] == (
        f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: "
        "Fixture RB One out, Fixture RB Three in"
    )
    assert headers["x-priority"] == "3"


def test_two_leagues_get_different_titles(make_net: MakeNet, state_dir: Path) -> None:
    davis = make_league("6012").edit(201, status="OUT")
    green = make_league("73131979", swid=SWID_B).edit(201, status="OUT")
    net = make_net(davis, green)
    titles = [h["x-title"] for h in _run(net, state_dir, DAVIS, GREEN)]
    assert len(titles) == 2 and len(set(titles)) == 2


def test_accented_name_does_not_raise_and_header_is_ascii(
    make_net: MakeNet, state_dir: Path
) -> None:
    league = make_league().edit(201, status="OUT")
    league.entry(201)["playerPoolEntry"]["player"]["fullName"] = "Zoë Doe"
    net = make_net(league)
    (headers,) = _run(net, state_dir, DAVIS)
    assert headers["x-title"].isascii()
    assert _ascii_title("Audible Zoë Doe:\nmoved " + "x" * 300).startswith(
        "Audible Zoe Doe: moved "
    )
    assert len(_ascii_title("x" * 300)) == 200


def test_stop_notice_is_priority_5(make_net: MakeNet, state_dir: Path) -> None:
    net = make_net(make_league(write_mode="ignore").edit(201, status="OUT"))
    (headers,) = _run(net, state_dir, DAVIS)
    assert headers["x-priority"] == "5"
    assert "writes stopped" in headers["x-title"]
