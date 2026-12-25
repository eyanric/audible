"""The synced slate and the hand picks: what a bad answer from the platform may not undo.

Source: docs/reviews/draft-sync-2026-12-25.md, F2 (a short or empty slate), F4 (a hand pick the
sync contradicts) and F6 (hand picks pushed past the last pick). The seat (F3) is in
test_seat_precedence.py.

Every upstream here is the tests' own fake; ids are synthetic (`p001`..). The clock the silence
detector reads is a controllable one, so "last_pick_change does not move" can be asserted.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from audible.adapters.espn import EspnAdapter
from audible.config import LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.live import Pick, my_slot_on_clock
from audible.draft.service import CockpitService, DraftSession
from audible.draft.sync import DraftUpdate, EspnIdBridge, EspnSync
from audible.server.state import build_state

TEAMS, ROUNDS = 10, 20
LOGGER = "audible.cockpit"
START = 1_800_000_000.0


class Clock:
    def __init__(self) -> None:
        self.now = START

    def advance(self, seconds: float = 5.0) -> None:
        self.now += seconds

    def __call__(self) -> float:
        return self.now


class FakeSync:
    """Hands the service whatever update the test set; the seam is `DraftSync.poll`."""

    name = "fake"

    def __init__(self) -> None:
        self.next = DraftUpdate()

    def poll(self, draft_id: str | None, *, want_meta: bool, slot_locked: bool) -> DraftUpdate:
        return self.next

    def close(self) -> None:
        pass


def pk(n: int, player: str | None = None) -> Pick:
    return Pick(pick_no=n, round=(n - 1) // TEAMS + 1,
                draft_slot=my_slot_on_clock(n, TEAMS, ROUNDS) or 0,
                player_id=player or f"p{n:03d}")


def slate(last: int) -> list[Pick]:
    return [pk(n) for n in range(1, last + 1)]


def board(n: int = 400) -> DraftBoard:
    entries = [
        DraftEntry(
            player_id=f"p{i:03d}", name=f"Player {i:03d}", position="WR",
            eligible_positions=frozenset({"WR"}), team="XX", model="consensus",
            points=800.0 - i, modeled_xfp=0.0, carried=0.0, consensus=800.0 - i,
            vorp=800.0 - i, vorp_rank=i, consensus_rank=i, opp_rank=i, deviation=False,
            scarcity=800.0 - i, scarcity_rank=i, adp=float(i), adp_rank=i, value=0, flags=(),
        )
        for i in range(1, n + 1)
    ]
    return DraftBoard("sleeper_boyfun", entries)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(time, "time", c)
    return c


Rig = tuple[CockpitService, FakeSync, Clock]


@pytest.fixture
def rig(tmp_path: Path, sleeper_config: LeagueConfig, clock: Clock) -> Rig:
    fake = FakeSync()
    svc = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4, sync=fake)
    svc.board = board()
    svc.session.slot, svc.session.slot_source = 4, "override"
    return svc, fake, clock


def feed(rig_: Rig, picks: list[Pick], status: str | None = "drafting",
         draft_id: str | None = "d1", **kw: Any) -> None:
    svc, fake, clock = rig_
    clock.advance()
    fake.next = DraftUpdate(draft_id=draft_id, picks=picks, rounds=ROUNDS, status=status, **kw)
    assert svc.poll_once() is True


def clock_state(svc: CockpitService) -> tuple[int, int | None, int | None]:
    c = build_state(svc)["clock"]
    return c["current_pick"], c["slot_on_clock"], c["picks_until_me"]


def on_board(svc: CockpitService) -> set[str]:
    view = svc.view()
    assert view is not None
    return {c.entry.player_id for c in view.ranked}


def file_picks(svc: CockpitService) -> list[str]:
    blob = json.loads(svc._state_path.read_text(encoding="utf-8"))
    return [p["player_id"] for p in blob["picks"]]


def hold_logs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [m for r in caplog.records
            if r.name == LOGGER and r.levelno == logging.WARNING
            and "short pick list" in (m := r.getMessage()).lower()]


# --- F2: a short or empty slate is held -----------------------------------------------------


def test_a_slate_shorter_by_five_is_held(rig: Rig) -> None:
    """Review F2, 40 -> 35: the clock went back to pick 36 and picks_until_me from 3 to 1."""
    svc, _, _ = rig
    feed(rig, slate(40))
    before = clock_state(svc)
    moved = svc.health.last_pick_change

    feed(rig, slate(35))

    assert len(svc.session.picks) == 40
    assert clock_state(svc) == before == (41, 1, 3)
    assert "p040" not in on_board(svc)
    assert svc.health.last_pick_change == moved
    assert len(file_picks(svc)) == 40


def test_an_empty_slate_in_the_middle_of_a_draft_is_held(rig: Rig) -> None:
    """Review F2, 40 -> 0: the clock went to pick 1, p001 came back and the file held 0 picks."""
    svc, _, _ = rig
    feed(rig, slate(40))

    feed(rig, [])

    assert len(svc.session.picks) == 40
    assert clock_state(svc)[0] == 41
    assert "p001" not in on_board(svc)
    assert len(file_picks(svc)) == 40
    assert svc.session.draft_status == "drafting"


def test_a_short_slate_leaves_the_hand_picks_where_they_are(rig: Rig) -> None:
    """Review F2 through ESPN: two hand picks became picks 1 and 2 for seats 1 and 2."""
    svc, _, _ = rig
    feed(rig, slate(24))
    assert svc.mark_taken("p301") and svc.mark_taken("p302")
    numbers = [(p.player_id, p.pick_no, p.draft_slot) for p in svc.session.manual_picks]
    assert [n[1] for n in numbers] == [25, 26]

    feed(rig, [])

    assert [(p.player_id, p.pick_no, p.draft_slot) for p in svc.session.manual_picks] == numbers
    assert clock_state(svc)[0] == 27


def test_an_espn_body_without_draft_detail_does_not_rewind_the_draft(
    tmp_path: Path, espn_config: LeagueConfig, clock: Clock
) -> None:
    """`{}` reads as pre_draft with no picks and no teams: the real EspnSync, the real parse."""
    body: dict[str, Any] = {}

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body, headers={"etag": f'W/"{clock.now}"'})

    # A filled slate: 24 real picks, seats from a pick order of teams 1..8.
    order = list(range(1, 9))

    def full() -> dict[str, Any]:
        rows = []
        for n in range(1, 25):
            rnd = (n - 1) // 8 + 1
            idx = (n - 1) % 8
            team = order[idx] if rnd % 2 == 1 else order[7 - idx]
            rows.append({"overallPickNumber": n, "roundId": rnd, "teamId": team,
                         "playerId": 9000 + n})
        return {
            "draftDetail": {"drafted": False, "inProgress": True, "picks": rows},
            "settings": {
                "draftSettings": {"type": "SNAKE", "pickOrder": order},
                "rosterSettings": {"lineupSlotCounts": {"0": 1, "2": 2, "4": 2, "6": 1,
                                                        "16": 1, "17": 1, "20": 8, "21": 1}},
            },
            "teams": [{"id": 8, "primaryOwner": "{ME}", "owners": ["{ME}"]}],
        }

    body.update(full())
    bridge = EspnIdBridge({str(9000 + n): f"p{n:03d}" for n in range(1, 129)})
    sync = EspnSync(espn_config,
                    adapter=EspnAdapter(swid="{ME}", espn_s2="s2",
                                        transport=httpx.MockTransport(handler)),
                    bridge=bridge)
    svc = CockpitService(espn_config, state_dir=tmp_path, sync=sync)
    svc.board = board()
    assert svc.poll_once()
    assert (len(svc.session.picks), svc.session.draft_status) == (24, "drafting")
    assert svc.session.slot == 8
    moved = svc.health.last_pick_change

    body.clear()  # ESPN answers `{}`
    clock.advance()
    assert svc.poll_once()

    assert len(svc.session.picks) == 24
    assert svc.session.draft_status == "drafting", "pre_draft was taken over during a hold"
    assert svc.session.slot == 8
    assert clock_state(svc)[0] == 25
    assert svc.health.last_pick_change == moved
    assert len(file_picks(svc)) == 24


def test_an_empty_slate_with_status_complete_is_never_accepted(rig: Rig) -> None:
    """`complete` is applied (it is the platform saying the draft is over); the picks stay."""
    svc, _, _ = rig
    feed(rig, slate(40))

    for _ in range(200):
        feed(rig, [], status="complete")

    assert svc.session.draft_status == "complete"
    assert len(svc.session.picks) == 40
    assert len(file_picks(svc)) == 40


def test_one_pick_undone_to_none_is_never_accepted(rig: Rig) -> None:
    """Only one pick on the board and the commissioner undoes it: still not an empty list."""
    svc, _, _ = rig
    feed(rig, slate(1))
    for _ in range(100):
        feed(rig, [])
    assert [p.player_id for p in svc.session.picks] == ["p001"]


def test_a_slate_shorter_by_one_is_taken_at_once(rig: Rig) -> None:
    """`holds today`. A commissioner's undo of the last pick (Checked, holds): the undone
    player returns. The fix must not refuse every shrink."""
    svc, _, _ = rig
    feed(rig, slate(40))
    feed(rig, [*slate(39)])
    assert len(svc.session.picks) == 39
    assert "p040" in on_board(svc)


def test_a_new_draft_id_takes_its_short_list_at_once(rig: Rig) -> None:
    """`holds today`. A new draft is not a short list of the old one."""
    svc, _, _ = rig
    feed(rig, slate(40))
    feed(rig, slate(3), draft_id="d2")
    assert svc.session.draft_id == "d2"
    assert len(svc.session.picks) == 3
    feed(rig, [], draft_id="d3", status="pre_draft")
    assert svc.session.picks == []


def test_a_held_slate_does_not_take_over_pre_draft_but_takes_the_rest(rig: Rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))

    feed(rig, slate(35), status="pre_draft")
    assert svc.session.draft_status == "drafting"
    assert len(svc.session.picks) == 40

    feed(rig, slate(40))  # a whole list ends the run: three in a row would be taken
    feed(rig, slate(35), status="paused")
    assert svc.session.draft_status == "paused"
    assert svc.health.paused is True
    assert len(svc.session.picks) == 40

    feed(rig, slate(40))
    feed(rig, slate(35), status="complete")
    assert svc.session.draft_status == "complete"
    assert len(svc.session.picks) == 40


def test_a_rounds_change_is_applied_during_a_hold(rig: Rig) -> None:
    svc, fake, clock = rig
    feed(rig, slate(40))
    clock.advance()
    fake.next = DraftUpdate(draft_id="d1", picks=[], rounds=19, status="drafting")
    assert svc.poll_once()
    assert svc.session.rounds == 19
    assert len(svc.session.picks) == 40


def test_a_rollback_of_five_picks_followed_by_a_pick_every_poll_is_accepted_on_the_third(
    rig: Rig
) -> None:
    """The commissioner rolled back five picks and the room goes on picking."""
    svc, _, _ = rig
    feed(rig, slate(40))

    feed(rig, slate(35))  # 1st short poll
    assert len(svc.session.picks) == 40
    feed(rig, slate(36))  # 2nd, extending the one before
    assert len(svc.session.picks) == 40
    feed(rig, slate(37))  # 3rd in a row

    assert len(svc.session.picks) == 37
    assert clock_state(svc)[0] == 38
    assert "p038" in on_board(svc) and "p037" not in on_board(svc)


def test_the_same_rollback_is_accepted_on_the_third_equal_poll(rig: Rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    feed(rig, slate(35))
    feed(rig, slate(35))
    assert len(svc.session.picks) == 40
    feed(rig, slate(35))
    assert len(svc.session.picks) == 35


def test_short_lists_that_disagree_do_not_add_up(rig: Rig) -> None:
    """Three short polls in a row are not enough when each differs from the one before."""
    svc, _, _ = rig
    feed(rig, slate(40))
    feed(rig, slate(35))
    feed(rig, slate(30))           # shorter again: not equal to, nor extending, the one before
    feed(rig, slate(35))           # extends 30 -> second of a new run
    assert len(svc.session.picks) == 40
    feed(rig, slate(35))
    assert len(svc.session.picks) == 35


def test_a_full_poll_between_ends_the_run(rig: Rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    feed(rig, slate(35))
    feed(rig, slate(35))
    feed(rig, slate(40))
    feed(rig, slate(35))
    feed(rig, slate(35))
    assert len(svc.session.picks) == 40


def test_a_reset_is_accepted_after_sixty_empty_pre_draft_polls(rig: Rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    for _ in range(59):
        feed(rig, [], status="pre_draft")
    assert len(svc.session.picks) == 40
    assert svc.session.draft_status == "drafting"

    feed(rig, [], status="pre_draft")  # the 60th in a row

    assert svc.session.picks == []
    assert svc.session.draft_status == "pre_draft"


def test_the_sixty_empty_polls_must_be_in_a_row_with_status_pre_draft(rig: Rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    for _ in range(59):
        feed(rig, [], status="pre_draft")
    feed(rig, [], status="drafting")       # breaks the run
    for _ in range(59):
        feed(rig, [], status="pre_draft")
    assert len(svc.session.picks) == 40
    feed(rig, slate(40))                   # the feed is back; the run is over
    for _ in range(59):
        feed(rig, [], status="pre_draft")
    assert len(svc.session.picks) == 40


def test_a_poll_that_carries_no_status_does_not_break_a_pre_draft_run(rig: Rig) -> None:
    """Sleeper reads the status only on a meta poll (about every 12th); the polls between
    carry None. A reset must still be accepted, after the same 60 polls."""
    svc, _, _ = rig
    feed(rig, slate(40))
    for i in range(59):
        feed(rig, [], status="pre_draft" if i % 12 == 0 else None)
    assert len(svc.session.picks) == 40
    feed(rig, [], status=None)
    assert svc.session.picks == []


def test_a_hold_warns_when_it_starts_and_when_it_ends_not_per_poll(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        for _ in range(2):
            feed(rig, slate(35))
        assert len(hold_logs(caplog)) == 1, "one warning when the hold starts"
        feed(rig, slate(40))                      # the feed is back
        assert len(hold_logs(caplog)) == 2, "one more when it ends"
        feed(rig, slate(40))
        assert len(hold_logs(caplog)) == 2
        for _ in range(3):                        # a second hold, ended by acceptance
            feed(rig, slate(30))
        assert len(hold_logs(caplog)) == 4
    assert len(svc.session.picks) == 30


# --- F4: a hand pick the sync contradicts ---------------------------------------------------


def manual_ids(svc: CockpitService) -> list[str]:
    return [p.player_id for p in svc.session.manual_picks]


def effective(svc: CockpitService) -> list[tuple[int, int, str, str]]:
    return [(p.pick_no, p.draft_slot, p.player_id, p.source[0])
            for p in svc.session.effective_picks() if p.pick_no > 40]


def test_a_mistyped_hand_pick_is_taken_out_at_the_second_contradiction(rig: Rig) -> None:
    """Review F4 case C: p142 typed for pick 42 (truth p042). The sync then delivers 41-43,
    41-45 and one more. The clock ran one pick ahead and p142 stayed off the board."""
    svc, _, _ = rig
    feed(rig, slate(40))
    for pid in ("p041", "p142", "p043", "p044", "p045"):
        assert svc.mark_taken(pid)
    assert clock_state(svc) == (46, 6, 11)

    feed(rig, slate(43))   # the first contradiction: kept, moved behind the synced picks
    assert manual_ids(svc) == ["p142", "p044", "p045"]
    assert [p.pick_no for p in svc.session.manual_picks] == [44, 45, 46]
    assert "p142" not in on_board(svc)

    feed(rig, slate(45))   # the sync fills the number it was moved to, with p044
    assert clock_state(svc) == (46, 6, 11), "the true clock"
    assert "p142" in on_board(svc), "nobody drafted him"
    assert manual_ids(svc) == []
    assert "p142" in [p.player_id for p in svc.manual_provenance()]
    assert svc.session.manual_contradictions == {}

    feed(rig, slate(46))   # one more
    assert clock_state(svc) == (47, 7, 10)
    assert "p142" in on_board(svc)


def test_a_mirror_that_missed_one_pick_keeps_every_right_hand_pick(rig: Rig) -> None:
    """`holds today`. Eric missed pick 41 (p041) and typed p042, p043, p044 as 41-43. The sync
    then comes one pick at a time. No right hand pick may leave before the sync has it: the
    guard against a fix that takes a hand pick out at the FIRST contradiction."""
    svc, _, _ = rig
    feed(rig, slate(40))
    for pid in ("p042", "p043", "p044"):
        assert svc.mark_taken(pid)

    feed(rig, slate(41))   # p041 at 41: contradicts p042's number, once
    assert manual_ids(svc) == ["p042", "p043", "p044"]
    assert [p.pick_no for p in svc.session.manual_picks] == [42, 43, 44]
    assert clock_state(svc)[0] == 45

    feed(rig, slate(42))   # the sync has p042
    assert manual_ids(svc) == ["p043", "p044"]
    assert [p.pick_no for p in svc.session.manual_picks] == [43, 44]
    assert clock_state(svc)[0] == 45

    feed(rig, slate(43))
    assert manual_ids(svc) == ["p044"]
    assert clock_state(svc)[0] == 45

    feed(rig, slate(44))
    assert manual_ids(svc) == []
    assert clock_state(svc)[0] == 45
    assert [p.player_id for p in svc.manual_provenance()] == ["p042", "p043", "p044"]


def test_the_contradiction_count_is_dropped_when_the_pick_is_undone(rig: Rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    assert svc.mark_taken("p142") and svc.mark_taken("p043")
    feed(rig, slate(41))  # p142 sits at 41, and the sync fills 41 with p041: once
    assert svc.session.manual_contradictions == {"p142": 1}

    assert svc.undo_taken("p142") == "p142"
    assert svc.session.manual_contradictions == {}


def test_the_contradiction_count_survives_a_restart_and_a_file_without_it_reads_as_zero(
    rig: Rig, tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    assert svc.mark_taken("p142")
    feed(rig, slate(41))
    assert svc.session.manual_contradictions == {"p142": 1}

    revived = CockpitService(sleeper_config, state_dir=tmp_path)
    assert revived.restore() is True
    assert revived.session.manual_contradictions == {"p142": 1}

    blob = json.loads(svc._state_path.read_text(encoding="utf-8"))
    assert blob["manual_contradictions"] == {"p142": 1}
    del blob["manual_contradictions"]
    old = DraftSession.from_json(blob)
    assert old.manual_contradictions == {}


# --- F6: the end of the draft ---------------------------------------------------------------


def test_hand_picks_pushed_past_the_last_pick_are_recorded_not_dropped(rig: Rig) -> None:
    """Review F6: 197 synced, p398 and p399 typed as 198 and 199, then the sync has 1-200
    with other players at 198 and 199. The picks were gone without a trace."""
    svc, _, _ = rig
    feed(rig, slate(197))
    assert svc.mark_taken("p398") and svc.mark_taken("p399")
    assert [p.pick_no for p in svc.session.manual_picks] == [198, 199]

    feed(rig, slate(200))

    assert svc.session.manual_picks == []
    assert [p.player_id for p in svc.manual_provenance()] == ["p398", "p399"]
    assert {"p398", "p399"} <= on_board(svc)
    blob = json.loads(svc._state_path.read_text(encoding="utf-8"))
    assert [p["player_id"] for p in blob["manual_superseded"]] == ["p398", "p399"]


def test_mark_taken_on_a_full_draft_records_nothing(rig: Rig) -> None:
    """`holds today`. Not a pick that was pushed off the end: one that never had a number."""
    svc, _, _ = rig
    feed(rig, slate(200))
    assert svc.mark_taken("p399") is False
    assert svc.session.manual_picks == []
    assert svc.manual_provenance() == []
