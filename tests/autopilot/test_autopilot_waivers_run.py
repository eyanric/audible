"""The waiver run: reads, claims.json, the claim write, STOP-CLAIMS, notices and the log.

Offline: ``Net`` answers ESPN, the news API and the relay from fixtures and records anything it
does not expect; the ``make_net`` fixture fails the test on such a request. The default league
has one waiver claim available (WR 9001 over Fixture WR Four, +8.0) and one free-agent
suggestion (RB 9002 over Fixture RB Four, +4.0).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from autopilot_fakes import (
    S2_A,
    SWID_A,
    SWID_B,
    WEEK,
    FakeLeague,
    Net,
    load,
    make_league,
    minutes,
)

Waivers = Callable[..., int]
Run = Callable[..., int]
MakeNet = Callable[..., Net]

DAVIS = "espn_davis_drive"
DAVIS_NAME = "Davis Drive Alumni FF League"
CLAIM_NOTICE = (
    "claim filed: add FA Waiver WR (+8.0 pts), drop Fixture WR Four; "
    "cancel in the ESPN app before waivers run"
)


def fa_items() -> dict[int, dict[str, Any]]:
    return {i["id"]: i for i in load("free_agents.json")["players"]}


def only(league: FakeLeague, *ids: int) -> FakeLeague:
    """Leave only these free agents in the league's pool."""
    by_id = fa_items()
    league.free_agents = [by_id[i] for i in ids]
    return league


def claim_body(
    add: int = 9001, drop: int = 304, team_id: int = 2, swid: str = SWID_A
) -> dict[str, Any]:
    return {
        "isLeagueManager": False, "teamId": team_id, "type": "WAIVER", "memberId": swid,
        "scoringPeriodId": WEEK, "executionType": "EXECUTE", "bidAmount": 0,
        "items": [
            {"playerId": add, "type": "ADD", "toTeamId": team_id},
            {"playerId": drop, "type": "DROP", "fromTeamId": team_id},
        ],
    }


def book(state: Path) -> list[dict[str, Any]]:
    path = state / "claims.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def seed(state: Path, *records: dict[str, Any]) -> None:
    state.mkdir(parents=True, exist_ok=True)
    (state / "claims.json").write_text(json.dumps(list(records)), encoding="utf-8")


def record(add: int, drop: int, *, state: str = "filed", week: int = WEEK) -> dict[str, Any]:
    return {
        "league": DAVIS, "week": week, "add": add, "drop": drop, "time": "2026-12-27T15:00:00Z",
        "state": state, "add_name": f"A{add}", "drop_name": f"D{drop}", "gain": 500,
        "id": "earlier" if state == "filed" else None,
        "status": "PENDING" if state == "filed" else None,
    }


def _log_rows(state: Path) -> list[dict[str, Any]]:
    path = state / "log" / "2026-12-27.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _stop_claims(state: Path) -> str | None:
    path = state / "STOP-CLAIMS"
    return path.read_text(encoding="utf-8") if path.exists() else None


def test_claim_body_shape(make_net: MakeNet, waivers: Waivers, state_dir: Path) -> None:
    # his teamId is 7 here and the cookie owner is listed last: nothing is a list index
    league = only(make_league(team_id=7, mine_first=False), 9001, 9003)
    net = make_net(league)

    assert waivers(net, DAVIS, apply_claims=True) == 0

    assert net.posts == [(
        "https://lm-api-writes.fantasy.espn.com/apis/v3/games/ffl/seasons/2026/segments/0/"
        "leagues/6012/transactions/",
        claim_body(team_id=7),
    )]
    (saved,) = book(state_dir)
    assert (saved["league"], saved["week"], saved["add"], saved["drop"]) == (DAVIS, WEEK, 9001, 304)
    assert (saved["state"], saved["id"], saved["status"]) == ("filed", "claim-4711", "PENDING")
    assert net.relay == [f"Audible {DAVIS_NAME}: {CLAIM_NOTICE}"]


def test_claim_body_uses_each_leagues_own_team_and_cookie(
    make_net: MakeNet, waivers: Waivers
) -> None:
    davis = only(make_league("6012", swid=SWID_A, team_id=2), 9001)
    green = only(make_league("73131979", swid=SWID_B, team_id=2, mine_first=False), 9001)
    net = make_net(davis, green)
    assert waivers(net, DAVIS, "espn_green_hope", apply_claims=True) == 0
    assert [(u.split("/leagues/")[1], b["teamId"], b["memberId"]) for u, b in net.posts] == [
        ("6012/transactions/", 2, SWID_A), ("73131979/transactions/", 2, SWID_B),
    ]


def test_free_agent_is_suggest_only(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(only(make_league(), 9002, 9003))  # an immediate add, and one under the bar

    assert waivers(net, DAVIS, apply_claims=True) == 0

    assert net.posts == [] and book(state_dir) == []
    expected = (
        f"Audible {DAVIS_NAME}: 1 suggested free-agent add, week 16\n\n"
        "suggested free-agent add: FA Free RB over Fixture RB Four (+4.0 pts this week)"
    )
    assert net.relay == [expected]
    assert expected in capsys.readouterr().out
    # once per league per week, even when the ranking changes under it
    league = net.leagues["6012"]
    league.free_agents = [fa_items()[9002], {**fa_items()[9001], "status": "FREEAGENT"}]
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert len(net.relay) == 1 and net.posts == []


def test_free_agent_and_claim_in_one_run(make_net: MakeNet, waivers: Waivers) -> None:
    net = make_net(make_league())  # the full fixture pool
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert [b["items"][0]["playerId"] for _, b in net.posts] == [9001]  # never 9002
    assert len(net.relay) == 2
    assert any("suggested free-agent add: FA Free RB" in n for n in net.relay)
    assert any(n.endswith(CLAIM_NOTICE) for n in net.relay)


def test_free_agent_without_projection_is_skipped_and_counted(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league())  # 9007 has no week-16 projection; 9008 and 9009 are rostered
    assert waivers(net, DAVIS) == 0
    (row,) = _log_rows(state_dir)
    assert (row["free_agents_read"], row["with_projection"], row["without_projection"]) == (6, 5, 1)
    assert 9007 not in {c["add"] for c in row["claims"] + row["suggestions"]}
    assert (
        "espn_davis_drive week 16: 6 free agents read, 5 with a week-16 projection "
        "(1 without, 0 unreadable), 1 claim(s), 1 suggestion(s) [dry-run]"
    ) in capsys.readouterr().out


def test_cap_two_claims_per_week_counts_filed(
    make_net: MakeNet, waivers: Waivers, state_dir: Path
) -> None:
    league = make_league()
    by_id = fa_items()
    qb = {**by_id[9001], "id": 9004}
    qb["player"] = {**qb["player"], "id": 9004, "fullName": "FA Waiver QB", "defaultPositionId": 1,
                    "eligibleSlots": [0, 20, 21]}
    qb["player"]["stats"] = [{**s, "appliedTotal": 20.0} for s in qb["player"]["stats"]]
    rb = {**by_id[9002], "status": "WAIVERS"}
    league.free_agents = [by_id[9001], qb, rb]  # WR +8.0, QB +5.0 (20 vs 15), RB +4.0
    net = make_net(league)
    seed(state_dir, record(9998, 9997))  # one claim already filed this week

    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert [b["items"][0]["playerId"] for _, b in net.posts] == [9001]  # one more, the best
    assert len(book(state_dir)) == 2

    # a second run, and a third: the week is full, nothing more is filed
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert len(net.posts) == 1 and len(book(state_dir)) == 2

    # the next week starts again from zero (the NFL week is a key of the record)
    assert all(r["week"] == WEEK for r in book(state_dir))


def test_cap_without_anything_filed_allows_two(make_net: MakeNet, waivers: Waivers) -> None:
    league = make_league()
    by_id = fa_items()
    rb = {**by_id[9002], "status": "WAIVERS"}
    league.free_agents = [by_id[9001], rb]
    net = make_net(league)
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert [b["items"][0]["playerId"] for _, b in net.posts] == [9001, 9002]
    assert [b["items"][1]["playerId"] for _, b in net.posts] == [304, 204]


@pytest.mark.parametrize("state", ["pending", "filed"])
def test_pending_record_blocks_refile(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, state: str
) -> None:
    net = make_net(only(make_league(), 9001))
    seed(state_dir, record(9001, 304, state=state))  # this claim was tried before
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert net.posts == []
    assert [r["state"] for r in book(state_dir)] == [state]  # untouched


def test_pending_record_is_on_disk_before_the_post_leaves(
    make_net: MakeNet, waivers: Waivers, state_dir: Path
) -> None:
    net = make_net(only(make_league(), 9001))
    seen: list[list[dict[str, Any]]] = []
    net.on_post = lambda: seen.append(book(state_dir))
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert [[r["state"] for r in snap] for snap in seen] == [["pending"]]
    assert [r["state"] for r in book(state_dir)] == ["filed"]


def test_claim_refused_sets_stop_claims(
    make_net: MakeNet, waivers: Waivers, run: Run, state_dir: Path
) -> None:
    league = make_league(claim_mode="status409")
    by_id = fa_items()
    league.free_agents = [by_id[9001], {**by_id[9002], "status": "WAIVERS"}]  # two claims wanted
    net = make_net(league)

    assert waivers(net, DAVIS, apply_claims=True) == 3

    stop = _stop_claims(state_dir)
    assert stop is not None
    assert stop.splitlines() == [
        "2026-12-27T16:00:00Z espn_davis_drive claim write answered HTTP 409",
        "no claim was confirmed: check pending claims in the ESPN app",
    ]
    assert len(net.posts) == 1  # the second claim was never tried
    assert [r["state"] for r in book(state_dir)] == ["pending"]  # unconfirmed stays pending
    assert net.relay and net.relay[0].startswith(
        f"Audible {DAVIS_NAME}: claim writes stopped: 2026-12-27T16:00:00Z espn_davis_drive"
    )
    assert "check pending claims in the ESPN app" in net.relay[0]

    # a later waivers run, even with the claim flag, files nothing (and reads and logs)
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert len(net.posts) == 1
    assert _log_rows(state_dir)[-1]["mode"] == "stopped"

    # STOP-CLAIMS stops claims only: the lineup run still writes
    league.edit(201, status="OUT")
    assert not (state_dir / "STOP").exists()
    assert run(net, DAVIS, apply=True) == 0
    lineup = [b for _, b in net.posts if b["type"] == "ROSTER"]
    assert len(lineup) == 1 and league.slots()[201] == 20 and league.slots()[203] == 2


@pytest.mark.parametrize(
    ("mode", "cause"),
    [
        ("html", "claim answer was not JSON"),
        ("noid", "claim answer carried no id"),
        ("raise", "ReadTimeout during the claim write"),
    ],
)
def test_claim_non_json_sets_stop_claims(
    make_net: MakeNet, waivers: Waivers, run: Run, state_dir: Path, mode: str, cause: str
) -> None:
    league = only(make_league(claim_mode=mode), 9001)
    net = make_net(league)

    assert waivers(net, DAVIS, apply_claims=True) == 3

    stop = _stop_claims(state_dir)
    assert stop is not None
    assert stop.splitlines()[0] == f"2026-12-27T16:00:00Z espn_davis_drive {cause}"
    assert stop.splitlines()[1] == "no claim was confirmed: check pending claims in the ESPN app"
    assert [r["state"] for r in book(state_dir)] == ["pending"]
    assert waivers(net, DAVIS, apply_claims=True) == 0 and len(net.posts) == 1

    # even with STOP-CLAIMS removed by hand, the pending record still forbids a second POST
    (state_dir / "STOP-CLAIMS").unlink()
    assert waivers(net, DAVIS, apply_claims=True) == 0 and len(net.posts) == 1

    league.edit(201, status="OUT")  # the lineup guard is the proven part and still writes
    assert run(net, DAVIS, apply=True) == 0
    assert any(b["type"] == "ROSTER" for _, b in net.posts)


def test_lineup_stop_blocks_claims_but_waivers_still_read_and_log(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_dir.mkdir()
    (state_dir / "STOP").write_text("2026-12-20T01:00:00Z espn_green_hope boom\nundo: x\n")
    net = make_net(only(make_league(), 9001))
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert net.posts == [] and book(state_dir) == []
    assert _log_rows(state_dir)[0]["mode"] == "stopped"
    assert "1 waiver claim not filed, week 16" in capsys.readouterr().out
    assert "(writes stopped: 2026-12-20T01:00:00Z espn_green_hope boom)" in net.relay[0]


def test_week_under_way_files_nothing(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league())
    net.kickoff(1, minutes(-30))  # one game of this scoring period has kicked off

    assert waivers(net, DAVIS, apply_claims=True) == 0

    assert capsys.readouterr().out == "week 16 already under way; waivers wait for the next week\n"
    assert net.posts == [] and net.relay == []
    assert "free_agents:6012" not in net.gets and "roster:6012" not in net.gets  # not even read
    assert not (state_dir / "claims.json").exists() and _log_rows(state_dir) == []
    # no kickoff gate the other way: a quiet week ahead is ranked, however far off it is
    (state_dir / "schedule-2026.json").unlink()  # the cached schedule is the one with a game on
    net2 = make_net(make_league())
    net2.all_kickoffs(minutes(5 * 24 * 60))
    assert waivers(net2, DAVIS) == 0
    assert "free_agents:6012" in net2.gets


def test_waivers_dry_run_never_posts(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league())
    assert waivers(net, DAVIS) == 0  # no --apply-claims
    assert net.posts == [] and not (state_dir / "claims.json").exists()
    out = capsys.readouterr().out
    assert f"Audible {DAVIS_NAME}: 1 waiver claim would be filed (dry run), week 16" in out
    assert "add FA Waiver WR, drop Fixture WR Four (+8.0 pts this week)" in out
    assert [r["mode"] for r in _log_rows(state_dir)] == ["dry-run"]
    n = len(net.relay)
    assert waivers(net, DAVIS) == 0  # the same words are not sent twice
    assert len(net.relay) == n and net.posts == []


@pytest.mark.parametrize(
    ("league_id", "key", "tier"),
    [
        ("485267278", "espn_danger_zone", "NONE"),  # an open matchup, but never written to
        ("6012", DAVIS, "LOSERS_CONSOLATION_LADDER"),
        ("6012", DAVIS, "WINNERS_CONSOLATION_LADDER"),
        ("6012", DAVIS, None),  # no matchup: a bye or eliminated
    ],
)
def test_waivers_danger_zone_and_consolation_read_only(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, league_id: str, key: str, tier: str | None
) -> None:
    net = make_net(make_league(league_id).set_tier(tier))
    assert waivers(net, key, apply_claims=True) == 0
    assert net.posts == [] and net.relay == [] and book(state_dir) == []
    (row,) = _log_rows(state_dir)  # it still reads and logs
    assert row["mode"] == "read-only" and len(row["claims"]) == 1


@pytest.mark.parametrize("tier", ["NONE", "WINNERS_BRACKET"])
def test_waivers_regular_season_and_winners_bracket_are_written(
    make_net: MakeNet, waivers: Waivers, tier: str
) -> None:
    net = make_net(only(make_league().set_tier(tier), 9001))
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert len(net.posts) == 1


def test_waivers_log_and_no_secret_in_output(
    make_net: MakeNet, waivers: Waivers, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    league = make_league()
    # a name that carries cookie values must never reach stdout, the relay, the log or claims.json
    by_id = fa_items()
    by_id[9001]["player"]["fullName"] = f"FA Leaky {SWID_A} {S2_A}"
    league.free_agents = [by_id[9001], by_id[9002], by_id[9007]]
    net = make_net(league)

    assert waivers(net, DAVIS, apply_claims=True) == 0

    (row,) = _log_rows(state_dir)
    assert row == {
        "kind": "waivers", "time": "2026-12-27T16:00:00Z", "league": DAVIS, "week": 16,
        "free_agents_read": 3, "with_projection": 2, "without_projection": 1, "unreadable": 0,
        "add_candidates": 2, "drop_candidates": 4, "claims_filed_before": 0,
        "claims": [{
            "add": 9001, "add_name": "FA Leaky [redacted] [redacted]", "drop": 304,
            "drop_name": "Fixture WR Four", "gain": 800, "status": "WAIVERS",
        }],
        "claims_written": [{"add": 9001, "drop": 304, "id": "claim-4711"}],
        "suggestions": [{
            "add": 9002, "add_name": "FA Free RB", "drop": 204, "drop_name": "Fixture RB Four",
            "gain": 400, "status": "FREEAGENT",
        }],
        "mode": "apply",
    }
    seen = capsys.readouterr()
    files = [p.read_text() for p in state_dir.rglob("*") if p.is_file()]
    everything = "\n".join([seen.out, seen.err, *net.relay, *files])
    for secret in (SWID_A, SWID_A.strip("{}"), S2_A, SWID_B):
        assert secret not in everything
    assert "[redacted]" in everything and "claim filed: add FA Leaky" in everything


def test_a_waiver_run_and_a_lineup_run_share_the_state_dir(
    make_net: MakeNet, waivers: Waivers, run: Run, state_dir: Path
) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    assert run(net, DAVIS, apply=True) == 0
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert run(net, DAVIS, apply=True) == 0
    assert not list(state_dir.glob("*.tmp")) and not list(state_dir.glob("*.tmp.*"))
    assert sorted(b["type"] for _, b in net.posts) == ["ROSTER", "WAIVER"]


def test_a_corrupt_claim_book_refuses_the_run(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league())
    state_dir.mkdir()
    (state_dir / "claims.json").write_text("{not json", encoding="utf-8")
    from audible.autopilot.waiver_run import ClaimsFileError, WaiverOptions, run_waivers

    with pytest.raises(ClaimsFileError):  # an empty book could file a claim twice
        run_waivers(WaiverOptions((DAVIS,), True, state_dir), transport=net.espn)
    assert net.posts == [] and net.gets == []


def test_auth_401_is_noticed_and_writes_nothing(
    make_net: MakeNet, waivers: Waivers, state_dir: Path
) -> None:
    net = make_net(make_league(reject="league"))
    assert waivers(net, DAVIS, apply_claims=True) == 0
    assert net.posts == [] and _stop_claims(state_dir) is None
    assert net.relay == [f"Audible {DAVIS_NAME}: ESPN 401 for {DAVIS}: renew cookies"]
