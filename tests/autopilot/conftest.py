from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

import pytest
from autopilot_fakes import (
    NOW,
    RELAY_URL,
    S2_A,
    S2_B,
    SWID_A,
    SWID_B,
    FakeLeague,
    Net,
)

from audible.autopilot.run import LineupOptions, run_lineup


@pytest.fixture(autouse=True)
def cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fixture cookies for the leagues the tests use. Account A owns Davis Drive and Danger
    Zone, account B owns Green Hope, as in the real configs. The relay URL is set so notices
    are POSTed to the fake relay; a test that wants no relay deletes it."""
    monkeypatch.setenv("ESPN_SWID", SWID_A)
    monkeypatch.setenv("ESPN_S2", S2_A)
    monkeypatch.setenv("ESPN_SWID_ESPN2", SWID_B)
    monkeypatch.setenv("ESPN_S2_ESPN2", S2_B)
    monkeypatch.setenv("AUDIBLE_NOTIFY_URL", RELAY_URL)


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def run(state_dir: Path) -> Callable[..., int]:
    """``run(net, "espn_davis_drive", apply=True)`` -> exit code. Sleeping is a no-op."""

    def _run(net: Net, *leagues: str, apply: bool = False, now: datetime = NOW) -> int:
        options = LineupOptions(
            leagues=leagues, apply=apply, state_dir=state_dir, now=now
        )
        return run_lineup(
            options,
            transport=net.espn,
            news_transport=net.news_transport,
            notify_transport=net.relay_transport,
            sleep=lambda _s: None,
        )

    return _run



@pytest.fixture
def make_net() -> Iterator[Callable[..., Net]]:
    """Build a :class:`Net` over leagues; at teardown fail if it saw an unexpected request."""
    made: list[Net] = []

    def factory(*leagues: FakeLeague) -> Net:
        net = Net({lg.league_id: lg for lg in leagues})
        made.append(net)
        return net

    yield factory
    for net in made:
        assert net.unexpected == [], f"unexpected requests: {net.unexpected}"
