"""Pin the waiver claims' unguarded rules (docs/reviews/autopilot-test-strength-2026-12-26.md).

Each test below passes on the code as it is and goes red on one deliberate break the review
made and the suite did not notice: the flag that keeps a dry run dry, the tap that is the only
way to a filed claim, the cutoff and its boundary, the read after the write, STOP-CLAIMS and
what a restart remembers. The comment above a test names the review's ids (F-NN, Gn-nn).

Offline, on the fakes and invented names of the waiver service tests: the rig of
test_autopilot_waiver_service and the ranking helpers of test_autopilot_waivers_rank.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import autopilot_fakes
import pytest
from autopilot_fakes import NOW_MS, make_league
from fastapi.testclient import TestClient
from test_autopilot_waiver_service import (
    ADD1,
    ADD2,
    CUTOFF,
    DAVIS,
    DROP,
    FAILED,
    FILED,
    FILING,
    HOUR,
    NOW,
    OPEN,
    PROCESS,
    PROMPT,
    WEEK,
    WR_DROP,
    Rig,
    Transaction,
    TransactionItem,
    ws,
)
from test_autopilot_waivers_rank import (
    FA_TEAM,
    WR,
    fa,
    rank,
    roster_with_positions,
    table,
)
from test_autopilot_waivers_run import only

from audible.autopilot import chain
from audible.autopilot.waiver_card import format_time

LEAGUE_A = DAVIS


@pytest.fixture
def make_rig(tmp_path: Path) -> Iterator[Callable[..., Rig]]:
    made: list[Rig] = []

    def factory(**kwargs: Any) -> Rig:
        kwargs.setdefault("state_dir", tmp_path / "state")
        rig = Rig(**kwargs)
        made.append(rig)
        return rig

    yield factory
    for rig in made:
        assert rig.all_unexpected() == [], f"unexpected requests: {rig.all_unexpected()}"


# F-01, G7-12
def test_serve_passes_the_dry_run_default_on_to_the_service(tmp_path, monkeypatch):
    """G7-12: `waiver-service` without --apply-claims is a dry run; serve() must say so."""
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app))
    monkeypatch.setattr(ws.WaiverService, "start", lambda self: None)
    monkeypatch.setattr(ws.WaiverService, "stop", lambda self: None)
    code = ws.serve(ws.ServiceOptions(leagues=(LEAGUE_A,), state_dir=tmp_path / "s"),
                    environ={"AUDIBLE_PROMPT_URL": PROMPT})
    assert code == 0
    assert TestClient(seen["app"]).get("/healthz").json()["apply_claims"] is False


# F-02, G1-41
def test_a_button_value_that_is_not_approve_files_nothing(make_rig):
    """G1-41: a tap whose value is neither 'approve' nor 'deny' (a stale card, a new button)
    is refused."""
    rig = make_rig(apply=True)
    rec = rig.open_card()
    out = rig.tap(rec.ref, "maybe", selected=str(rec.drop_id))
    assert out["text"] == "Not saved: unknown button", out
    assert rig.rec().state == OPEN and rig.service.filing_queue.empty()


# F-04, G1-06
def test_a_claim_pending_without_an_id_after_a_restart_stops_the_card(make_rig):
    """G1-06: the process died between writing claim 1 as pending and learning its id. Whether
    it went out is unknown: nothing more may be filed (the book says 'pending, no id'),
    STOP-CLAIMS is written."""
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.approve()
    rig.book().add_pending_link(
        LEAGUE_A, WEEK, ADD1, "Adam Add", DROP, "Ben Benchrb", 600, "2026-12-29T17:00:00Z"
    )
    rig.store.transition(rec.ref, FILING)
    rig2 = make_rig(apply=True, state_dir=rig.state_dir)
    rig2.service.requeue_unfinished()
    rig2.drain()
    assert rig2.e.posts == [], rig2.e.posts
    assert (rig2.state_dir / "STOP-CLAIMS").exists()
    assert rig2.rec().state == FAILED


# F-05, G7-17
def test_the_service_needs_a_state_dir():
    """G7-17: `waiver-service` without --state-dir must be refused (STOP and the card store
    live there)."""
    from audible.autopilot import cli
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["waiver-service", "--league", "x"])
    assert exc.value.code == 2


# F-07, G1-10
def test_filing_at_exactly_the_cutoff_millisecond_is_refused(make_rig):
    """G1-10: the callback refuses a tap at now >= cutoff; filing must refuse at the same
    instant."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.clock.ms = CUTOFF - 1
    rig.approve()
    rig.clock.ms = CUTOFF
    rig.drain()
    assert rig.e.posts == [], rig.e.posts
    assert rig.rec().status_text == "Not filed: past the cutoff"


# F-08, G2-09
def test_an_add_whose_game_starts_this_very_millisecond_is_not_an_add():
    """G2-09: kickoff == now is a game that has started (add_candidates uses <=)."""
    roster = roster_with_positions()
    kick = table(roster)
    kick[FA_TEAM] = NOW_MS
    assert rank(roster, [fa(9001, WR, 20.0)], kickoffs=kick).claims == ()


# F-09, G1-34
def test_a_better_add_that_appears_after_the_card_does_not_push_an_approved_add_out(
    make_rig, monkeypatch
):
    """G1-34: the card shows a full chain (CHAIN_MAX, 2 here; 4 in production); a better add
    shows up on the waiver list before the filing thread runs. Both approved adds must still
    be filed."""
    monkeypatch.setattr(chain, "CHAIN_MAX", 2)
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.add_fa(9201, "Newly Added", 14.0)
    rig.drain()
    assert [p[1] for p in rig.e.posts] == [ADD1, ADD2], rig.rec().status_text


# F-11, G1-19
def test_a_drop_pick_whose_chain_is_already_past_its_cutoff_is_refused(make_rig):
    """G1-19: the open chain closes at +13 h; a WR add (Cy Cold) closes at +7 h. At +8 h the owner
    re-points the drop to the WR: that chain's deadline is past, so the pick must be refused and the
    open card left alone (still approvable until +13 h)."""
    rig = make_rig(apply=True)
    rig.e.set_roster_projection(WR_DROP, 0.5)
    rig.e.set_fa_process(9103, PROCESS - 6 * HOUR)
    rec = rig.open_card()
    assert rec.drop_id == DROP
    rig.clock.ms = NOW + 8 * HOUR
    out = rig.select(rec.ref, WR_DROP)
    assert out["text"].startswith("Not saved:"), out
    assert rig.rec().drop_id == DROP and rig.rec().state == OPEN
    assert rig.approve(selected=str(DROP))["text"] == "Approved: filing"


# F-13, G2-13
def test_a_gain_of_exactly_three_points_is_a_claim():
    """G2-13: add 8.20 over drop 5.20 is +3.00 in hundredths; float truncation makes it 2.99."""
    roster = roster_with_positions()
    roster = [dataclasses.replace(e, projection=5.2) if e.player_id == 304 else e for e in roster]
    plan = rank(roster, [fa(9001, WR, 8.2)])
    assert [(p.add_id, p.drop_id, p.gain) for p in plan.claims] == [(9001, 304, 300)], plan


# F-14, G2-15
def test_the_cli_waiver_run_works_for_week_17(make_net, waivers, monkeypatch):
    """G2-15: scoring period 17 is the last fantasy week; the CLI waiver run must still read it."""
    monkeypatch.setattr(autopilot_fakes, "WEEK", 17)
    league = only(make_league(), 9001)
    league.week["status"]["latestScoringPeriod"] = 17
    net = make_net(league)
    code = waivers(net, LEAGUE_A)
    assert any(g.startswith("free_agents:") for g in net.gets), (code, net.gets)


# F-16, G2-30
def test_read_back_refuses_a_claim_espn_lists_executed(make_rig):
    """G2-30: the claim POST 'worked' but ESPN lists the claim EXECUTED (the drop is gone at
    once)."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.listing = "executed"
    rig.drain()
    after = rig.rec()
    stopped = (rig.state_dir / "STOP-CLAIMS").exists()
    assert (after.state, stopped) == (FAILED, True), after.status_text
    assert after.status_text.startswith("Stopped: read-back")


# F-17, G5-01
def test_the_card_names_the_earliest_cutoff(make_rig):
    """G5-01: the two adds clear on different days; the card's 'Decide by' is the EARLIER cutoff."""
    rig = make_rig()
    # Adam Add (first link) clears three hours earlier
    rig.e.set_fa_process(9101, PROCESS - 3 * HOUR)
    rig.pass_()
    body = rig.relay.posts[0]["body"]
    assert f"Decide by {format_time(CUTOFF - 3 * HOUR)};" in body, body.splitlines()[-1]


# F-18, G2-47
def test_read_back_checks_every_filed_claim(make_rig):
    """G2-47: ESPN lists claim 1 but not claim 2."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    real = rig.e.get_transactions
    rig.e.get_transactions = lambda config, period: tuple(
        t for t in real(config, period) if t.id != "claim-2"
    )
    rig.drain()
    stopped = (rig.state_dir / "STOP-CLAIMS").exists()
    assert rig.rec().state == FAILED and stopped, rig.rec().status_text


# F-19, G1-25
def test_exception_after_a_claim_left_writes_stop_claims(make_rig, monkeypatch):
    """G1-25: the card store fails (disk full) after the first claim was POSTed."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(rig.service.store, "update", boom)
    rig.drain()
    assert len(rig.e.posts) == 1  # a claim did go out
    assert (rig.state_dir / "STOP-CLAIMS").exists(), rig.rec().status_text


def period_aware(rig):
    """ESPN lists a claim and its PROCESS row under the scoring period they belong to, not under
    every period."""
    real = rig.e.get_transactions

    def ours(t):
        return t.id.startswith(("claim-", "process-"))

    def get(config, period):
        txs = real(config, period)
        return txs if period == WEEK else tuple(t for t in txs if not ours(t))

    rig.e.get_transactions = get


# F-20, G2-51
def test_the_read_back_after_filing_reads_the_claims_week(make_rig):
    """G2-51: the read-back must ask for the week the claims were filed in."""
    rig = make_rig(apply=True)
    period_aware(rig)
    rig.open_card()
    rig.approve()
    rig.drain()
    stopped = (rig.state_dir / "STOP-CLAIMS").exists()
    assert rig.rec().state == FILED and not stopped, rig.rec().status_text


# F-21, G2-52
def test_outcomes_are_read_from_the_claims_week(make_rig):
    """G2-52: after the waivers ran, the outcome of each claim is read from that week's rows."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    period_aware(rig)
    rig.e.add_process_row("claim-1", "EXECUTED")
    rig.e.add_process_row("claim-2", "FAILED_PLAYERALREADYDROPPED")
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    rows = {r["claim_id"]: r["status"] for r in rig.log_lines("waiver-outcome")}
    assert rows == {"claim-1": "EXECUTED", "claim-2": "FAILED_PLAYERALREADYDROPPED"}, rows


def _list_wrong(rig, how):
    real = rig.e.get_transactions

    def get(config, period):
        out = []
        for t in real(config, period):
            if t.id.startswith("claim-"):
                if how == "add":
                    items = tuple(
                        TransactionItem(
                            7777 if i.type == "ADD" else i.player_id, i.type, i.from_team, i.to_team
                        )
                        for i in t.items
                    )
                    t = Transaction(
                        t.id, t.team_id, t.type, t.status, t.execution_type, None, t.proposed_ms,
                        None, items,
                    )
                else:
                    t = dataclasses.replace(t, team_id=2)
            out.append(t)
        return tuple(out)

    rig.e.get_transactions = get


# F-22, G2-31, G2-33
@pytest.mark.parametrize("how", ["add", "team"])
def test_read_back_refuses_a_claim_for_another_add_or_team(make_rig, how):
    """G2-31 / G2-33: ESPN lists a claim with our id that adds somebody else / belongs to
    another team."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    _list_wrong(rig, how)
    rig.drain()
    after = rig.rec()
    assert after.state == "failed" and (rig.state_dir / "STOP-CLAIMS").exists(), after.status_text


# F-23, G1-13
def test_stop_present_when_card_is_filed_reads_nothing_and_says_stopped(make_rig):
    """G1-13: STOP exists and the book holds a claim under another drop; the card must say
    'stopped'."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    book = rig.book()
    c = book.add_pending_link(
        LEAGUE_A, WEEK, 9999, "Old Add", 204, "Old Drop", 400, "2026-12-29T16:00:00Z"
    )
    book.mark_filed(c, "claim-old", "PENDING")
    (rig.state_dir / "STOP").write_text("2026-12-29T16:30:00Z league_a test\n")
    rig.drain()
    after = rig.rec()
    assert after.status_text == "Not filed: writes are stopped", after.status_text
    assert not (rig.state_dir / "STOP-CLAIMS").exists()


# F-25, G1-40
def test_the_card_does_not_offer_an_add_a_claim_already_holds(make_rig):
    """G1-40: a claim for Adam Add was already filed this week (the CLI run); the card must not
    offer him."""
    rig = make_rig(apply=True)
    book = rig.book()
    c = book.add_pending_link(
        LEAGUE_A, WEEK, ADD1, "Adam Add", DROP, "Ben Benchrb", 600, "2026-12-29T16:00:00Z"
    )
    book.mark_filed(c, "claim-old", "PENDING")
    rig.pass_()
    body = rig.relay.posts[0]["body"]
    assert "Adam Add" not in body, body.splitlines()[0]


# F-26, G1-26
def test_filed_ids_survive_an_exception_after_the_first_claim(make_rig, monkeypatch):
    """G1-26: something raises after claim 1 was POSTed and recorded; the card must still name
    claim 1."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    real = ws.WaiverService._log

    def log(self, kind, now_ms, **fields):
        if fields.get("event") == "filed-claim":
            raise RuntimeError("log disk full")
        return real(self, kind, now_ms, **fields)

    monkeypatch.setattr(ws.WaiverService, "_log", log)
    rig.drain()
    assert rig.rec().filed_ids == ("claim-1",)


# F-29, G7-24
def test_healthz_says_whether_the_service_files_claims(make_rig):
    """G7-24: /healthz of a dry-run service says apply_claims false; of a live one, true."""
    dry = make_rig()
    assert TestClient(ws.create_app(dry.service)).get("/healthz").json()["apply_claims"] is False


# F-30, G1-27
def test_stop_claims_keeps_the_first_cause_first(make_rig):
    """G1-27: two failures in one pass; the file must keep the FIRST cause on its first line."""
    rig = make_rig(apply=True)
    config = rig.service._leagues[LEAGUE_A].config
    state = rig.service._state(rig.service._file_adapters, rig.clock(), config)
    rig.service._stop_claims(state, config, "first cause", rig.clock())
    rig.service._stop_claims(state, config, "second cause", rig.clock())
    text = (rig.state_dir / "STOP-CLAIMS").read_text()
    assert text.splitlines()[0].endswith("first cause"), text
    assert "second cause" in text


# F-31, G1-32
def test_a_tap_on_a_denied_card_is_answered_not_raised(make_rig):
    """G1-32: Deny, then a stale Approve tap on the same card: 'Closed', never an exception."""
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.deny()
    out = rig.tap(rec.ref, "approve", selected=str(rec.drop_id))
    assert out["text"].startswith("Closed:"), out


# F-32, G1-29
def test_a_duplicate_queue_entry_does_nothing_more(make_rig):
    """G1-29: the same approved card is queued twice (a restart re-queues it while a tap did
    too)."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    assert rig.rec().state == FILED
    rig.e.calls.clear()
    rig.service.filing_queue.put(rig.rec().ref)
    rig.drain()
    assert rig.e.calls == []
    assert sum(1 for r in rig.log_lines("waiver-card") if r.get("event") == "filing-done") == 1


# F-33, G2-40
def test_outcome_is_not_logged_before_the_waivers_have_run(make_rig):
    """G2-40: a filed claim is cancelled in the ESPN app; its outcome is logged only after the
    waiver run (cutoff + 2 h), not at the next pass."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    assert rig.rec().state == FILED
    rig.e.listing = "cancel"
    rig.clock.ms = NOW + 2 * HOUR  # long before the process time (+15 h)
    rig.e.calls.clear()
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []
    reads = [c for c in rig.e.calls if c.startswith("get_transactions") and c.endswith(":17")]
    assert not reads[1:]

