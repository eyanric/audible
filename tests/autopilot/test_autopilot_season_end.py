"""Season-end faults found by the 2026-12-25 review (docs/reviews/autopilot-2026-12-25.md).

F1  STOP is read again before each write of a pass, not once per pass.
F2  Nothing is written for a scoring period after the last one (17).
F3  A claim is logged only after its OWN process time, not the card's earliest one.

docs/reviews/autopilot-rehearsal-2026-12-25.md:
F1  `waivers` stops for a scoring period after 17 too, before it reads or files anything.
F3  The outcome of a claim that was filed is logged even if its card ended `failed`.

Offline. League ids here are made up (the real ones are swapped out of the configs for the run);
ESPN, the relay and the news API are the repository's fakes.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import autopilot_fakes as fakes
import pytest
import test_autopilot_waiver_service as T
from autopilot_fakes import KICKOFF_MS, SWID_B, FakeLeague, Net, make_league

import audible.autopilot.run as run_mod
from audible.autopilot.waiver_card import EXPIRED, FAILED, FILED

Run = Callable[..., int]
MakeNet = Callable[..., Net]

DAVIS = "espn_davis_drive"
GREEN = "espn_green_hope"
FIRST_ID, SECOND_ID = "1111", "2222"  # made up; the real league ids never appear here


@pytest.fixture(autouse=True)
def made_up_league_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    real = run_mod.load_all_leagues
    ids = {DAVIS: FIRST_ID, GREEN: SECOND_ID}
    monkeypatch.setattr(
        run_mod,
        "load_all_leagues",
        lambda: {
            k: (c.model_copy(update={"league_id": ids[k]}) if k in ids else c)
            for k, c in real().items()
        },
    )


def _season_league(
    league_id: str, *, week: int, matchup_period: int | None = None, swid: str | None = None
) -> FakeLeague:
    """A fixture league whose ESPN answers say NFL week *week*, with Eric in the final."""
    league = make_league(league_id, swid=swid) if swid else make_league(league_id)
    period = matchup_period if matchup_period is not None else week
    league.week["status"].update(latestScoringPeriod=week, currentMatchupPeriod=period)
    league.week["scoringPeriodId"] = week
    for item in league.week["schedule"]:
        if item["matchupPeriodId"] == 16:
            item["matchupPeriodId"] = period
            item["playoffTierType"] = "WINNERS_BRACKET"
    for team in league.roster["teams"]:
        for entry in team["roster"]["entries"]:
            for stat in entry["playerPoolEntry"]["player"]["stats"]:
                if (stat["seasonId"], stat["statSplitTypeId"], stat["scoringPeriodId"]) == (
                    2026, 1, 16,
                ):
                    stat["scoringPeriodId"] = week
    return league


def _net_for(net: Net, week: int) -> Net:
    """Every NFL team that played in week 16 kicks off an hour after NOW in *week* instead."""
    for team in net.schedule["settings"]["proTeams"]:
        games = team["proGamesByScoringPeriod"]
        if games.pop("16", None):
            games[str(week)] = [{"date": KICKOFF_MS, "scoringPeriodId": week}]
        games.pop("15", None)
    return net


def _in_week(monkeypatch: pytest.MonkeyPatch, week: int) -> None:
    # the fake ESPN checks every roster/free-agent read against this module constant
    monkeypatch.setattr(fakes, "WEEK", week)


# --- F1a: the lineup pass re-reads STOP before each write -------------------------------------


def test_f1a_stop_written_mid_pass_stops_the_next_leagues_lineup(
    make_net: MakeNet, run: Run, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = make_league(FIRST_ID).edit(201, status="OUT")
    second = make_league(SECOND_ID, swid=SWID_B).edit(201, status="OUT")
    net = make_net(first, second)
    # as the first league's write arrives, another process writes STOP
    net.on_post = lambda: (state_dir / "STOP").write_text(
        "2026-12-27T16:00:00Z other-pass manual stop\n", encoding="utf-8"
    )

    assert run(net, DAVIS, GREEN, apply=True) == 0

    assert [u.split("/leagues/")[1] for u, _ in net.posts] == [f"{FIRST_ID}/transactions/"]
    assert second.slots()[201] == 2  # the second league's starter was not benched
    out = capsys.readouterr().out
    assert out.count("lineup moves made") == 1
    # the first line names the first player out and in (F5), then the STOP suffix
    assert (
        "lineup moves not made, week 16: Fixture RB One out, Fixture RB Three in"
        " (writes stopped: 2026-12-27T16:00:00Z other-pass"
    ) in out
    assert (state_dir / "STOP").read_text(encoding="utf-8").count("\n") == 1  # no second STOP


# --- F1b: the claim loop re-reads STOP before each claim --------------------------------------


def _stop_after_first_claim(rig: T.Rig) -> None:
    rig.e.on_post = lambda: (rig.state_dir / "STOP").write_text(
        "2026-12-29T17:00:00Z lineup-pass write stopped\n", encoding="utf-8"
    )


def test_f1b_stop_between_claims_files_no_later_claim(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.open_card()
    rig.approve()
    _stop_after_first_claim(rig)

    rig.drain()

    assert rig.e.posts == [(T.WEEK, T.ADD1, T.DROP)]  # the second claim is not POSTed
    assert [r.add for r in rig.book().records] == [T.ADD1]  # nor added to the book
    done = rig.rec()
    assert done.state == FILED
    assert done.status_text == (
        "Filed 1 of 2 claims (pending); the rest not filed: writes are stopped: Adam Add;"
        " drop Ben Benchrb"
    )
    assert not (rig.state_dir / "STOP-CLAIMS").exists()  # the stop is not turned into another
    assert rig.all_unexpected() == []


def test_f1c_stop_before_the_first_claim_files_none(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.open_card()
    rig.approve()
    reads = rig.e.get_free_agents

    def stop_during_the_rebuild(config: Any, week: int, weeks: Any = ()) -> Any:
        (rig.state_dir / "STOP").write_text("2026-12-29T17:00:00Z manual\n", encoding="utf-8")
        return reads(config, week, weeks)

    rig.e.get_free_agents = stop_during_the_rebuild  # type: ignore[method-assign]

    rig.drain()

    assert rig.e.posts == []
    assert rig.book().records == []
    done = rig.rec()
    assert (done.state, done.status_text) == (FAILED, "Not filed: writes are stopped")
    assert not (rig.state_dir / "STOP-CLAIMS").exists()


# --- F2: nothing is written after the last scoring period -------------------------------------


def test_f2a_lineup_writes_nothing_in_week_18(
    make_net: MakeNet,
    run: Run,
    state_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _in_week(monkeypatch, 18)
    league = _season_league(FIRST_ID, week=18, matchup_period=17).edit(201, status="OUT")
    net = _net_for(make_net(league), 18)

    assert run(net, DAVIS, apply=True) == 0

    assert net.posts == []
    assert f"roster:{FIRST_ID}" in net.gets  # still read, as for any read-only period
    log = next((state_dir / "log").glob("*.jsonl")).read_text(encoding="utf-8")
    assert {json.loads(line)["week"] for line in log.splitlines()} == {18}
    out = capsys.readouterr().out
    assert "season is over" in out and "matchup tier" not in out


def test_f2a_week_17_still_writes_the_lineup(
    make_net: MakeNet, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    _in_week(monkeypatch, 17)
    league = _season_league(FIRST_ID, week=17).edit(201, status="OUT")
    net = _net_for(make_net(league), 17)

    assert run(net, DAVIS, apply=True) == 0

    assert [b["scoringPeriodId"] for _, b in net.posts] == [17]


def _into_week_18(rig: T.Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """ESPN answers NFL week 18 with Eric's final still the current matchup period."""
    monkeypatch.setattr(T, "WEEK", 18)
    e = rig.e
    e.week_payload["status"]["latestScoringPeriod"] = 18

    def reweek(payload: Any) -> Any:
        text = json.dumps(payload).replace('"scoringPeriodId": 17', '"scoringPeriodId": 18')
        return json.loads(text)

    e.fa_payload = reweek(e.fa_payload)
    e.roster_payload = reweek(e.roster_payload)
    e.pool = reweek(e.pool)


def test_f2b_service_posts_no_week_18_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    _into_week_18(rig, monkeypatch)

    rig.pass_()

    assert rig.relay.posts == []
    assert rig.e.posts == []
    out = capsys.readouterr().out
    assert "season is over" in out and "under way" not in out
    assert rig.all_unexpected() == []


def test_f2c_filing_after_the_season_rolls_to_18_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.open_card()
    rig.approve()
    rig.e.week_payload["status"]["latestScoringPeriod"] = 18  # ESPN rolled before the filing ran

    rig.drain()

    assert rig.e.posts == []
    done = rig.rec()
    assert (done.state, done.status_text) == (FAILED, "Not filed: the season is over")


def test_f2d_week_17_card_left_open_is_expired_on_the_first_week_18_pass(
    tmp_path: Path,
) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    card = rig.open_card()
    assert card.snapshot is not None and card.snapshot.cutoff_ms is not None
    rig.clock.ms = card.snapshot.cutoff_ms + T.HOUR  # nobody answered
    rig.e.week_payload["status"]["latestScoringPeriod"] = 18
    rig.e.week_payload["status"]["currentMatchupPeriod"] = 18

    rig.pass_()

    done = rig.rec()
    assert done.state == EXPIRED and done.status_text.startswith("Not filed: no answer by ")
    assert any(e.get("close") for e in rig.relay.edits)  # the buttons are gone from the card
    assert rig.e.posts == []


# --- F3: each claim is logged after its own process time --------------------------------------


def test_f3_a_later_dated_claim_is_not_logged_before_it_has_run(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.e.set_fa_process(T.ADD2, T.PROCESS + T.DAY)  # the second add clears a day later
    rig.open_card()
    rig.approve()
    rig.drain()
    links = rig.rec().snapshot.links  # type: ignore[union-attr]
    assert [k.cutoff_ms for k in links] == [T.CUTOFF, T.CUTOFF + T.DAY]

    rig.e.add_process_row("claim-1", "EXECUTED", process_ms=T.PROCESS)
    rig.clock.ms = T.PROCESS + 6 * T.HOUR + 1  # past claim-1's grace, 17 h before claim-2 runs
    rig.pass_()

    assert [r["claim_id"] for r in rig.log_lines("waiver-outcome")] == ["claim-1"]
    assert rig.rec().logged_ids == ("claim-1",)

    rig.e.add_process_row("claim-2", "FAILED_PLAYERALREADYDROPPED", process_ms=T.PROCESS + T.DAY)
    rig.clock.ms = T.PROCESS + T.DAY + 6 * T.HOUR
    rig.pass_()

    rows = {r["claim_id"]: r for r in rig.log_lines("waiver-outcome")}
    assert sorted(rows) == ["claim-1", "claim-2"]
    assert rows["claim-2"]["status"] == "FAILED_PLAYERALREADYDROPPED"
    assert rows["claim-2"]["source"] == "process-row"
    assert rig.all_unexpected() == []


def test_f3_a_claim_with_no_outcome_row_is_logged_after_its_own_grace(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.e.set_fa_process(T.ADD2, T.PROCESS + T.DAY)
    rig.open_card()
    rig.approve()
    rig.drain()

    rig.clock.ms = T.PROCESS + T.DAY + 6 * T.HOUR + 1  # nothing ever listed for either claim
    rig.pass_()

    rows = {r["claim_id"]: r["status"] for r in rig.log_lines("waiver-outcome")}
    assert rows == {"claim-1": "no-outcome-row", "claim-2": "no-outcome-row"}



# === docs/reviews/autopilot-rehearsal-2026-12-25.md F1: the older `waivers` command ============


def _week_18_free_agents(league: FakeLeague) -> None:
    league.free_agents = json.loads(json.dumps(league.free_agents).replace(
        '"scoringPeriodId": 16', '"scoringPeriodId": 18'
    ))


def test_rehearsal_f1_waivers_files_nothing_for_a_scoring_period_after_17(
    make_net: MakeNet,
    waivers: Callable[..., int],
    state_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import audible.autopilot.waiver_run as waiver_run_mod

    real = run_mod.load_all_leagues
    monkeypatch.setattr(waiver_run_mod, "load_all_leagues", lambda: real())  # made-up ids
    _in_week(monkeypatch, 18)
    league = _season_league(FIRST_ID, week=18, matchup_period=17)
    _week_18_free_agents(league)
    net = _net_for(make_net(league), 18)  # every week-18 kickoff is still ahead

    assert waivers(net, DAVIS, apply_claims=True) == 0

    assert net.posts == []
    assert not [g for g in net.gets if g.startswith(("roster", "free_agents"))]  # nothing read
    assert net.relay == []
    assert not (state_dir / "claims.json").exists()
    assert f"{DAVIS}: the season is over (scoring period 18); nothing ranked or filed" in (
        capsys.readouterr().out
    )


# === F3: a failed card's filed claim is still logged ==========================================


def test_rehearsal_f3_a_claim_filed_on_a_failed_card_gets_its_outcome_row(tmp_path: Path) -> None:
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.open_card()
    rig.approve()

    def second_refused() -> None:
        if len(rig.e.posts) == 2:
            rig.e.created.pop()  # ESPN created nothing for claim 2 ...
            rig.e.claim_mode = "http_500"  # ... and answered 500

    rig.e.on_post = second_refused
    rig.drain()
    card = rig.rec()
    assert card.state == FAILED and card.filed_ids == ("claim-1",)

    rig.e.add_process_row("claim-1", "EXECUTED", process_ms=T.PROCESS)
    rig.clock.ms = T.PROCESS + 7 * T.HOUR
    for _ in range(3):  # each id is logged once, however many passes look
        rig.pass_()
        rig.clock.ms += T.HOUR

    rows = rig.log_lines("waiver-outcome")
    assert [(r["claim_id"], r["status"], r["ours"]) for r in rows] == [
        ("claim-1", "EXECUTED", True)
    ]
    assert rig.rec().logged_ids == ("claim-1",) and rig.rec().state == FAILED
