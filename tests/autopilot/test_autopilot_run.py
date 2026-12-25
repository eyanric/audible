"""The run: reads, the write with read-back, STOP, read-only leagues, notices and the log.

Every test is offline. ``Net`` answers ESPN, the news API and the relay from fixtures and
records anything it does not expect; the ``make_net`` fixture fails the test on such a request.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from autopilot_fakes import (
    S2_A,
    SWID_A,
    SWID_B,
    WEEK,
    Net,
    make_league,
    minutes,
    week_later,
)

Run = Callable[..., int]
MakeNet = Callable[..., Net]

DAVIS = "espn_davis_drive"
GREEN = "espn_green_hope"
DAVIS_NAME = "Davis Drive Alumni FF League"


def _stop(state: Path) -> str | None:
    path = state / "STOP"
    return path.read_text(encoding="utf-8") if path.exists() else None


def _log_rows(state: Path) -> list[dict[str, object]]:
    path = state / "log" / "2026-12-27.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_guard_move_is_written_and_read_back(
    make_net: MakeNet, run: Run, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    net.news[201] = "Fixture RB One ruled out with an ankle injury"

    assert run(net, DAVIS, apply=True) == 0

    assert len(net.posts) == 1
    url, body = net.posts[0]
    assert url == (
        "https://lm-api-writes.fantasy.espn.com/apis/v3/games/ffl/seasons/2026/segments/0/"
        "leagues/6012/transactions/"
    )
    assert body == {
        "isLeagueManager": False, "teamId": 2, "type": "ROSTER", "memberId": SWID_A,
        "scoringPeriodId": WEEK, "executionType": "EXECUTE",
        "items": [  # the starter to the bench first, as the spike did
            {"playerId": 201, "type": "LINEUP", "fromLineupSlotId": 2, "toLineupSlotId": 20},
            {"playerId": 203, "type": "LINEUP", "fromLineupSlotId": 20, "toLineupSlotId": 2},
        ],
    }
    assert league.slots()[201] == 20 and league.slots()[203] == 2
    assert _stop(state_dir) is None
    out = capsys.readouterr().out
    first = (
        f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: "
        "Fixture RB One out, Fixture RB Three in"
    )
    assert out.startswith(first + "\n\n")
    assert (
        "Fixture RB One: RB -> BENCH (guard: Fixture RB One OUT) | Fixture RB One ruled out" in out
    )
    assert net.relay and net.relay[0].startswith(first)


def test_write_body_uses_this_leagues_team_id(make_net: MakeNet, run: Run) -> None:
    # same teamId 2 in two leagues, but different league ids, cookies and list positions
    davis = make_league("6012", swid=SWID_A, team_id=2, mine_first=True).edit(201, status="OUT")
    green = make_league("73131979", swid=SWID_B, team_id=2, mine_first=False)
    green.edit(201, status="OUT")
    net = make_net(davis, green)

    assert run(net, DAVIS, GREEN, apply=True) == 0

    assert [(u.split("/leagues/")[1], b["teamId"], b["memberId"]) for u, b in net.posts] == [
        ("6012/transactions/", 2, SWID_A),
        ("73131979/transactions/", 2, SWID_B),
    ]
    # the id is derived from THAT league's teams, never a list index or a shared value
    other = make_league("73131979", swid=SWID_B, team_id=7, mine_first=False)
    other.edit(201, status="OUT")
    net = make_net(other)
    assert run(net, GREEN, apply=True) == 0
    assert [b["teamId"] for _, b in net.posts] == [7]


def test_readback_mismatch_sets_stop_and_blocks_later_writes(
    make_net: MakeNet, run: Run, state_dir: Path
) -> None:
    league = make_league(write_mode="ignore").edit(201, status="OUT")  # 200 but nothing changes
    net = make_net(league)

    assert run(net, DAVIS, apply=True) == 3

    stop = _stop(state_dir)
    assert stop is not None
    first, *undo = stop.splitlines()
    assert first.startswith("2026-12-27T16:00:00Z espn_davis_drive ")
    assert "read-back never matched" in first
    assert any("Fixture RB One" in line and "RB" in line for line in undo)
    assert any("Fixture RB Three" in line and "BENCH" in line for line in undo)
    assert len(net.posts) == 1
    assert net.gets.count("roster:6012") == 1 + 4  # the read, then four read-backs
    stopped = f"Audible {DAVIS_NAME}: writes stopped: 2026-12-27T16:00:00Z"
    assert net.relay and stopped in net.relay[0]

    # a later run, even with --apply, reads but posts nothing
    assert run(net, DAVIS, apply=True) == 0
    assert len(net.posts) == 1


def test_write_timeout_sets_stop(make_net: MakeNet, run: Run, state_dir: Path) -> None:
    net = make_net(make_league(write_mode="raise").edit(201, status="OUT"))
    assert run(net, DAVIS, apply=True) == 3  # after the POST left we no longer know the state
    stop = _stop(state_dir)
    assert stop is not None and "ReadTimeout" in stop.splitlines()[0] and "undo:" in stop
    assert run(net, DAVIS, apply=True) == 0
    assert len(net.posts) == 1


def test_non_json_write_answer_sets_stop(make_net: MakeNet, run: Run, state_dir: Path) -> None:
    net = make_net(make_league(write_mode="html").edit(201, status="OUT"))
    assert run(net, DAVIS, apply=True) == 3
    assert "not JSON" in (_stop(state_dir) or "")
    assert net.gets.count("roster:6012") == 1  # no read-back of an answer we could not read


def test_write_409_sets_stop(make_net: MakeNet, run: Run, state_dir: Path) -> None:
    net = make_net(make_league(write_mode="status409").edit(201, status="OUT"))
    assert run(net, DAVIS, apply=True) == 3
    assert "HTTP 409" in (_stop(state_dir) or "")


def test_stop_in_one_league_writes_nothing_in_the_other(
    make_net: MakeNet, run: Run, state_dir: Path
) -> None:
    davis = make_league("6012", write_mode="status409").edit(201, status="OUT")
    green = make_league("73131979", swid=SWID_B).edit(201, status="OUT")
    net = make_net(davis, green)
    assert run(net, DAVIS, GREEN, apply=True) == 3
    assert [u.split("/leagues/")[1] for u, _ in net.posts] == ["6012/transactions/"]
    assert green.slots()[201] == 2


@pytest.mark.parametrize("scope", ["league", "all"])
def test_auth_401_writes_nothing_and_no_stop(
    make_net: MakeNet, run: Run, state_dir: Path, scope: str
) -> None:
    league = make_league(reject=scope).edit(201, status="OUT")
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    assert _stop(state_dir) is None
    assert net.relay == [f"Audible {DAVIS_NAME}: ESPN 401 for {DAVIS}: renew cookies"]
    # the same words are not sent twice in a week
    assert run(net, DAVIS, apply=True) == 0
    assert len(net.relay) == 1


def test_roster_read_401_is_also_noticed(make_net: MakeNet, run: Run, state_dir: Path) -> None:
    net = make_net(make_league(roster_status=401).edit(201, status="OUT"))
    assert run(net, DAVIS, apply=True) == 0  # the league read answered; the roster read did not
    assert net.posts == [] and _stop(state_dir) is None
    assert net.relay == [f"Audible {DAVIS_NAME}: ESPN 401 for {DAVIS}: renew cookies"]


@pytest.mark.parametrize("tier", ["LOSERS_CONSOLATION_LADDER", "WINNERS_CONSOLATION_LADDER", None])
def test_consolation_and_no_matchup_are_read_only(
    make_net: MakeNet, run: Run, state_dir: Path, tier: str | None
) -> None:
    league = make_league().edit(201, status="OUT").set_tier(tier)  # None = bye or eliminated
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    assert net.relay == []  # no move notice from a read-only league
    assert len(_log_rows(state_dir)) == 15  # but it still logs


@pytest.mark.parametrize("tier", ["NONE", "WINNERS_BRACKET"])
def test_regular_season_and_winners_bracket_are_written(
    make_net: MakeNet, run: Run, tier: str
) -> None:
    net = make_net(make_league().edit(201, status="OUT").set_tier(tier))
    assert run(net, DAVIS, apply=True) == 0
    assert len(net.posts) == 1


def test_danger_zone_is_read_only(make_net: MakeNet, run: Run, state_dir: Path) -> None:
    league = make_league("485267278").edit(201, status="OUT")  # an open matchup, tier NONE
    net = make_net(league)
    assert run(net, "espn_danger_zone", apply=True) == 0
    assert net.posts == [] and net.relay == []
    assert len(_log_rows(state_dir)) == 15


def test_dry_run_never_posts(
    make_net: MakeNet, run: Run, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    assert run(net, DAVIS) == 0  # no --apply
    assert net.posts == []
    assert league.slots()[201] == 2
    out = capsys.readouterr().out
    assert f"Audible {DAVIS_NAME}: 2 lineup moves would be made, week 16 (dry run)" in out
    assert "Fixture RB One: RB -> BENCH" in out and "Fixture RB Three: BENCH -> RB" in out
    assert len(net.relay) == 1
    # the next 15-minute run would say the same thing: it is not said twice
    assert run(net, DAVIS, now=week_later(15)) == 0
    assert len(net.relay) == 1
    assert [r["mode"] for r in _log_rows(state_dir)] == ["dry-run"] * 30


def test_no_kickoff_within_3h_reads_no_league(make_net: MakeNet, run: Run) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    net.all_kickoffs(minutes(5 * 60))  # nothing kicks off in the next three hours
    assert run(net, DAVIS, apply=True) == 0
    assert net.gets == ["schedule"]  # the schedule only: no league, no roster
    assert net.posts == [] and net.relay == []
    # the schedule is cached for six hours ...
    assert run(net, DAVIS, apply=True, now=week_later(100)) == 0
    assert net.gets == ["schedule"]
    # ... and read again after that
    assert run(net, DAVIS, apply=True, now=week_later(7 * 60)) == 0
    assert net.gets == ["schedule", "schedule"]


@pytest.mark.parametrize(("away_min", "reads"), [(180, True), (181, False)])
def test_three_hour_window_edge(make_net: MakeNet, run: Run, away_min: int, reads: bool) -> None:
    net = make_net(make_league())
    net.all_kickoffs(minutes(away_min))
    assert run(net, DAVIS) == 0
    assert ("week:6012" in net.gets) is reads


def test_projection_moves_wait_for_90_minutes(make_net: MakeNet, run: Run) -> None:
    # +3 points by starting RB Three over RB Two: a projection-only move
    league = make_league().edit(202, proj=9.0).edit(203, proj=12.0)
    net = make_net(league)
    net.kickoff(4, minutes(150)).kickoff(5, minutes(150))  # both moved players: 2.5 hours away
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == [] and net.relay == []
    # eighty minutes before their kickoff it goes
    assert run(net, DAVIS, apply=True, now=week_later(70)) == 0
    assert len(net.posts) == 1
    assert league.slots()[203] == 2 and league.slots()[202] == 20
    assert "projection: +3.0 pts" in net.relay[0]


def test_guard_moves_do_not_wait(make_net: MakeNet, run: Run) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    net.kickoff(3, minutes(150)).kickoff(5, minutes(150))  # far from kickoff: still goes
    assert run(net, DAVIS, apply=True) == 0
    assert len(net.posts) == 1


def test_a_locked_healthy_player_is_not_moved_into(make_net: MakeNet, run: Run) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    net.kickoff(5, minutes(-30))  # RB Three's game has started
    assert run(net, DAVIS, apply=True) == 0
    assert [(i["playerId"], i["toLineupSlotId"]) for i in net.posts[0][1]["items"]] == [
        (201, 20), (204, 2),
    ]


def test_log_lines_and_no_secret_in_output(
    make_net: MakeNet, run: Run, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    league = make_league().edit(201, status="OUT").edit(301, status="QUESTIONABLE")
    net = make_net(league)
    net.news[201] = f"Fixture RB One is out. (leaked cookie {SWID_A} {S2_A})"
    net.news[301] = "Fixture WR One is questionable"

    assert run(net, DAVIS, apply=True) == 0

    rows = _log_rows(state_dir)
    assert len(rows) == 15
    by_id = {r["player_id"]: r for r in rows}
    assert by_id[201] == {
        "time": "2026-12-27T16:00:00Z", "league": DAVIS, "week": 16, "player_id": 201,
        "name": "Fixture RB One", "slot": 2, "target_slot": 20, "injury_status": "OUT",
        "projection": 14.0, "kickoff": "2026-12-27T17:00:00Z", "locked": False,
        "headline": "Fixture RB One is out. (leaked cookie [redacted] [redacted])",
        "mode": "apply",
    }
    assert by_id[203]["target_slot"] == 2 and by_id[203]["slot"] == 20
    assert by_id[501]["injury_status"] is None  # the D/ST has no status at all
    assert by_id[301]["headline"] == "Fixture WR One is questionable"
    assert by_id[202]["headline"] is None  # news is read only for players a notice names

    seen = capsys.readouterr()
    files = [p.read_text() for p in state_dir.rglob("*") if p.is_file()]
    everything = "\n".join([seen.out, seen.err, *net.relay, *files])
    for secret in (SWID_A, SWID_A.strip("{}"), S2_A, SWID_B):
        assert secret not in everything
    assert "QUESTIONABLE: Fixture WR One (WR) kicks off Sun 17:00 UTC" in seen.out
    assert net.news_calls == [201, 203, 301]


def test_stop_file_blocks_writes_but_logs_and_says_so(
    make_net: MakeNet, run: Run, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_dir.mkdir()
    (state_dir / "STOP").write_text("2026-12-20T01:00:00Z espn_green_hope boom\nundo: x\n")
    net = make_net(make_league().edit(201, status="OUT"))
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    assert "writes stopped: 2026-12-20T01:00:00Z espn_green_hope boom" in capsys.readouterr().out
    assert {r["mode"] for r in _log_rows(state_dir)} == {"stopped"}


def test_questionable_starter_is_noticed_once_per_week(
    make_net: MakeNet, run: Run, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league().edit(301, status="QUESTIONABLE"))
    assert run(net, DAVIS) == 0
    assert len(net.relay) == 1
    assert f"Audible {DAVIS_NAME}: 1 QUESTIONABLE starter, week 16" in net.relay[0]
    assert run(net, DAVIS, now=week_later(15)) == 0
    assert len(net.relay) == 1


def test_an_error_in_one_league_does_not_stop_the_other(
    make_net: MakeNet, run: Run, state_dir: Path
) -> None:
    davis = make_league("6012", roster_status=500).edit(201, status="OUT")
    green = make_league("73131979", swid=SWID_B).edit(201, status="OUT")
    net = make_net(davis, green)
    assert run(net, DAVIS, GREEN, apply=True) == 1
    assert [u.split("/leagues/")[1] for u, _ in net.posts] == ["73131979/transactions/"]
    assert f"Audible {DAVIS_NAME}: error HTTPStatusError" in net.relay[0]
    assert _stop(state_dir) is None


def test_no_team_for_this_cookie(make_net: MakeNet, run: Run) -> None:
    league = make_league().edit(201, status="OUT")
    for team in league.week["teams"]:
        team["owners"], team["primaryOwner"] = ["{SOMEONE-ELSE}"], "{SOMEONE-ELSE}"
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    assert net.posts == []
    assert net.relay == [f"Audible {DAVIS_NAME}: no team for this cookie in {DAVIS}"]


def test_a_relay_failure_is_never_fatal(
    make_net: MakeNet, run: Run, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    monkeypatch.setenv("AUDIBLE_NOTIFY_URL", "https://down.invalid/x")  # the relay is unreachable
    assert run(net, DAVIS, apply=True) == 0
    assert len(net.posts) == 1
    assert "notify failed" in capsys.readouterr().err
