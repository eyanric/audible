"""The draft state file stays whole: one writer at a time, and only ever the right draft's.

Three failures from the 2026-12-25 reviews (docs/reviews/draft-sync-2026-12-25.md F1, F5 and
docs/reviews/season-2027-2026-12-25.md F2):

* two saves at once shared one temporary file, so a hand pick answered HTTP 500 after it was
  applied, a healthy poll was counted as a feed failure, and a kill could leave a file that a
  restart throws away;
* a file from a rehearsal draft pinned draft night to the finished draft;
* a file from the 2026 season put the 2027 cockpit back on the 2026 draft, picks and seat.

Offline: the Sleeper adapter is a fake, the ESPN adapter is a mock transport over a fixture.
Every league and draft id below is made up except the ones the repo's own configs hold.
Tests marked ``holds today`` pass on the code before the fix; they guard a rule the fix could
otherwise break.
"""

from __future__ import annotations

import copy
import errno
import json
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from audible.adapters.espn import EspnAdapter
from audible.config import LeagueConfig
from audible.draft.identity import (
    SOURCE_DRAFT_ORDER,
    SOURCE_UNRESOLVED,
    Identity,
)
from audible.draft.live import Pick
from audible.draft.service import CockpitService
from audible.draft.sync import DraftUpdate, EspnIdBridge, EspnSync, SleeperSync

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LOGGER = "audible.cockpit"
FAKE_LEAGUE_ID = "2027000000000000001"


# --- helpers ---------------------------------------------------------------------------------


def _pk(n: int, player: str | None = None, source: str = "sync") -> Pick:
    return Pick(pick_no=n, round=(n - 1) // 10 + 1, draft_slot=(n - 1) % 10 + 1,
                player_id=player or f"p{n:03d}", source=source)


class ScriptedSync:
    """A feed that answers from a script and records exactly what it was asked.

    The last item repeats. An ``Exception`` item is raised, which is a failed poll.
    """

    name = "scripted"

    def __init__(self, *script: DraftUpdate | Exception) -> None:
        self.script = list(script)
        self.calls: list[tuple[str | None, bool, bool]] = []

    def poll(self, draft_id: str | None, *, want_meta: bool, slot_locked: bool) -> DraftUpdate:
        self.calls.append((draft_id, want_meta, slot_locked))
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        pass


def _update(draft_id: str | None, picks: list[Pick] | None = None, *, status: str = "pre_draft",
            rounds: int | None = None, slot: int | None = None) -> DraftUpdate:
    identity = None
    if slot is not None:
        identity = Identity(user_id="u", roster_id=1, slot=slot, source=SOURCE_DRAFT_ORDER)
    return DraftUpdate(draft_id=draft_id, picks=list(picks or []), status=status,
                       rounds=rounds, identity=identity)


def _persist(tmp_path: Path, cfg: LeagueConfig, *, draft_id: str | None, picks: int = 0,
             hand: tuple[str, ...] = (), slot: int | None = None, rounds: int = 12,
             clocks: tuple[float, float] | None = None) -> CockpitService:
    """Write a state file the way a running cockpit does: through ``save()``."""
    svc = CockpitService(cfg, state_dir=tmp_path)
    svc.session.draft_id = draft_id
    svc.session.rounds = rounds
    svc.session.picks = [_pk(n) for n in range(1, picks + 1)]
    svc.session.first_seen_by_player = {p.player_id: 1000.0 + p.pick_no for p in svc.session.picks}
    if slot is not None:
        svc.session.slot, svc.session.slot_source = slot, SOURCE_DRAFT_ORDER
    if picks:
        svc.session.draft_status = "drafting"
    for player in hand:
        assert svc.mark_taken(player)
    if clocks is not None:
        svc.health.last_pick_change, svc.health.drafting_since = clocks
    svc.save()
    return svc


def _blob(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _asides(svc: CockpitService) -> list[Path]:
    """Files beside the live state file that are not it and not the temporary write."""
    live = svc._state_path
    return sorted(p for p in live.parent.glob(f"draft-state-{svc.config.key}*")
                  if p != live and p.suffix != ".tmp")


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]


def _slow_dump(monkeypatch: pytest.MonkeyPatch, between_halves: Any) -> None:
    """``json.dump`` that writes half the document, calls ``between_halves``, then the rest."""
    def dump(obj: Any, fh: Any, *args: Any, **kwargs: Any) -> None:
        text = json.dumps(obj)
        cut = len(text) // 2
        fh.write(text[:cut])
        fh.flush()
        between_halves()
        fh.write(text[cut:])

    monkeypatch.setattr(json, "dump", dump)


@pytest.fixture
def cfg27(sleeper_config: LeagueConfig) -> LeagueConfig:
    """League A one season later, with a league id of its own."""
    return sleeper_config.model_copy(update={"season": 2027, "league_id": FAKE_LEAGUE_ID})


@pytest.fixture(autouse=True)
def _log_level(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=LOGGER)


# --- F1: saves ---------------------------------------------------------------------------------


def test_a_poll_and_a_hand_pick_at_once_both_succeed(
    tmp_path: Path, sleeper_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The poll's save is slow; a hand pick lands inside it.

    Before: both saves wrote ``draft-state-<key>.tmp``; the hand pick's save renamed it away
    and the poll's ``replace`` raised FileNotFoundError -- a healthy poll counted as a feed
    failure -- and the poll's older text was still being written into the renamed file.
    """
    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc._sync = ScriptedSync(_update("d1", [_pk(n) for n in range(1, 4)], status="drafting"))
    svc.save()  # an older file is already on disk

    in_dump, second_started = threading.Event(), threading.Event()
    calls = []

    def between_halves() -> None:
        calls.append(1)
        if len(calls) == 1:  # only the poll's save (the first) is slow
            in_dump.set()
            second_started.wait(1.0)
            time.sleep(0.1)  # the other save runs inside this window, if nothing stops it

    _slow_dump(monkeypatch, between_halves)
    result: dict[str, bool] = {}
    poller = threading.Thread(target=lambda: result.update(poll=svc.poll_once()))
    poller.start()
    assert in_dump.wait(1.0)
    second_started.set()
    assert svc.mark_taken("hand-1") is True
    poller.join(2.0)

    assert result["poll"] is True, f"a good poll was counted as failed: {svc.health.last_error}"
    assert svc.health.last_error is None
    assert svc.health.fail_streak == 0
    on_disk = _blob(svc._state_path)  # valid JSON
    assert [m["player_id"] for m in on_disk["manual_picks"]] == ["hand-1"], (
        "the file on disk is not the newest snapshot"
    )
    assert len(on_disk["picks"]) == 3


def test_a_slow_older_snapshot_never_lands_after_a_newer_one(
    tmp_path: Path, sleeper_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The snapshot is taken inside the same lock as the write, or the file can end up OLDER
    than the session: a save that took its snapshot early, then waited its turn."""
    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc.session.rounds = 20
    svc.save()

    slow_taken, newer_saved = threading.Event(), threading.Event()
    real = type(svc.session).to_json
    calls: list[int] = []

    def to_json(self: Any) -> dict[str, Any]:
        blob = real(self)
        calls.append(1)
        if len(calls) == 1:  # the first save's snapshot is taken, then that save stalls
            slow_taken.set()
            newer_saved.wait(0.15)
        return blob

    monkeypatch.setattr(type(svc.session), "to_json", to_json)
    first = threading.Thread(target=svc.save)
    first.start()
    assert slow_taken.wait(1.0)
    assert svc.mark_taken("hand-1") is True  # its own save is the newer snapshot
    newer_saved.set()
    first.join(2.0)

    assert [m["player_id"] for m in _blob(svc._state_path)["manual_picks"]] == ["hand-1"], (
        "an older snapshot was written over a newer one"
    )


def test_the_snapshot_is_taken_after_the_save_lock_is_won(
    tmp_path: Path, sleeper_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guards the order inside the new lock: a save that took its snapshot and THEN queued
    for the lock would write an older snapshot after a newer one. On the old code it errors
    only because there is no `_save_lock` yet; the test above is the one that fails there for
    the review's reason."""
    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc.session.rounds = 20
    svc.save()

    waiting, newer_saved = threading.Event(), threading.Event()
    entries: list[int] = []
    real_lock = svc._save_lock

    class StallsFirstEntry:
        def __enter__(self) -> Any:
            entries.append(1)
            if len(entries) == 1:  # the first save queues for the lock, slowly
                waiting.set()
                newer_saved.wait(0.15)
            return real_lock.__enter__()

        def __exit__(self, *exc: Any) -> Any:
            return real_lock.__exit__(*exc)

    monkeypatch.setattr(svc, "_save_lock", StallsFirstEntry(), raising=False)
    first = threading.Thread(target=svc.save)
    first.start()
    assert waiting.wait(1.0)
    assert svc.mark_taken("hand-1") is True
    newer_saved.set()
    first.join(2.0)

    assert [m["player_id"] for m in _blob(svc._state_path)["manual_picks"]] == ["hand-1"]


def test_polls_marks_and_undos_at_once_never_raise_and_never_tear_the_file(
    tmp_path: Path, sleeper_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc.session.rounds = 20
    svc._sync = ScriptedSync(_update("d1", [_pk(n) for n in range(1, 21)], status="drafting"))
    svc.save()
    _slow_dump(monkeypatch, lambda: time.sleep(0.0005))
    old_interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)  # switch threads as often as a busy pod would

    raised: list[str] = []
    poll_results: list[bool] = []
    torn: list[str] = []
    done = threading.Event()

    def poller() -> None:
        for _ in range(40):
            poll_results.append(svc.poll_once())

    def marker(tag: str) -> None:
        for i in range(30):
            try:
                svc.mark_taken(f"{tag}{i % 7}")
                svc.undo_taken()
            except Exception as exc:  # noqa: BLE001 -- the point of the test
                raised.append(f"{type(exc).__name__}: {exc}")

    def reader() -> None:
        while not done.is_set():
            try:
                text = svc._state_path.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                torn.append(str(exc))

    try:
        readers = [threading.Thread(target=reader)]
        workers = [threading.Thread(target=poller),
                   threading.Thread(target=marker, args=("a",)),
                   threading.Thread(target=marker, args=("b",))]
        for t in readers + workers:
            t.start()
        for t in workers:
            t.join(20.0)
        done.set()
        readers[0].join(5.0)
    finally:
        sys.setswitchinterval(old_interval)

    assert not raised, f"{len(raised)} calls raised, first: {raised[0]}"
    assert all(poll_results), f"{poll_results.count(False)} good polls came back failed"
    assert svc.health.fail_streak == 0 and svc.health.last_error is None
    assert not torn, f"a reader saw invalid JSON {len(torn)} times"
    final = _blob(svc._state_path)
    assert [m["player_id"] for m in final["manual_picks"]] == [
        p.player_id for p in svc.session.manual_picks
    ], "the file is not the newest snapshot"
    assert not (tmp_path / f"draft-state-{sleeper_config.key}.tmp").exists()


def test_a_save_that_fails_is_logged_and_never_raised(
    tmp_path: Path, sleeper_config: LeagueConfig, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc.session.rounds = 20
    svc._sync = ScriptedSync(_update("d1", [_pk(1)], status="drafting"))
    svc.save()
    before = svc._state_path.read_bytes()

    def full_disk(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(json, "dump", full_disk)

    assert svc.mark_taken("hand-1") is True, "an applied hand pick must answer as applied"
    assert [p.player_id for p in svc.session.manual_picks] == ["hand-1"]
    assert svc.undo_taken() == "hand-1", "an applied undo must answer as applied"
    assert svc.mark_taken("hand-2") is True

    assert svc.poll_once() is True, "a poll that worked is not a feed failure"
    assert svc.health.last_error is None and svc.health.fail_streak == 0
    assert svc.session.picks, "the poll's picks were applied"

    errors = [r for r in caplog.records if r.name == LOGGER and r.levelno >= logging.ERROR]
    assert len(errors) >= 3, "every failed save is logged as an error"
    assert svc._state_path.read_bytes() == before, "the old file is left alone"
    assert not (tmp_path / f"draft-state-{sleeper_config.key}.tmp").exists()

    monkeypatch.undo()  # the disk has room again; the next poll saves anyway
    assert svc.poll_once() is True
    on_disk = _blob(svc._state_path)
    assert [m["player_id"] for m in on_disk["manual_picks"]] == ["hand-2"]
    assert len(on_disk["picks"]) == 1


def test_a_poll_waiting_on_the_feed_does_not_block_a_hand_pick(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: the save lock is never held while the feed is awaited."""
    release = threading.Event()
    entered = threading.Event()

    class SlowFeed(ScriptedSync):
        def poll(self, draft_id: str | None, *, want_meta: bool, slot_locked: bool) -> DraftUpdate:
            entered.set()
            release.wait(2.0)
            return super().poll(draft_id, want_meta=want_meta, slot_locked=slot_locked)

    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc.session.rounds = 20
    svc._sync = SlowFeed(_update("d1", [_pk(1)], status="drafting"))
    poller = threading.Thread(target=svc.poll_once)
    poller.start()
    assert entered.wait(1.0)
    answered: list[bool] = []
    marker = threading.Thread(target=lambda: answered.append(svc.mark_taken("hand-1")))
    marker.start()
    marker.join(1.0)
    release.set()
    poller.join(2.0)
    assert answered == [True], "the hand pick waited for the feed"


# --- F2: whose file ----------------------------------------------------------------------------


def test_the_file_names_its_season_and_its_league(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    svc = _persist(tmp_path, sleeper_config, draft_id="d1")
    blob = _blob(svc._state_path)
    assert blob["season"] == sleeper_config.season
    assert blob["league_id"] == sleeper_config.league_id


def test_a_file_from_another_season_is_refused_and_set_aside(
    tmp_path: Path, sleeper_config: LeagueConfig, cfg27: LeagueConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    old = _persist(tmp_path, sleeper_config, draft_id="D2026", picks=40, hand=("h1",), slot=3)
    original = old._state_path.read_bytes()
    caplog.clear()

    svc = CockpitService(cfg27, state_dir=tmp_path)
    assert svc.restore() is False
    assert svc.session.picks == [] and svc.session.manual_picks == []
    assert svc.session.draft_id is None and svc.session.slot is None

    warned = _warnings(caplog)
    assert len(warned) == 1, "one warning per refused file"
    assert "2026" in warned[0].getMessage() and "2027" in warned[0].getMessage()

    assert not svc._state_path.exists(), "the refused file moved out of the way"
    (aside,) = _asides(svc)
    assert "2026" in aside.name and "D2026" in aside.name
    assert aside.read_bytes() == original

    svc.save()  # the next save must not overwrite the only record of that draft
    assert aside.read_bytes() == original
    assert _blob(svc._state_path)["season"] == 2027


def test_a_file_from_another_league_id_is_refused(
    tmp_path: Path, sleeper_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    _persist(tmp_path, sleeper_config, draft_id="D1", picks=5)
    other = sleeper_config.model_copy(update={"league_id": FAKE_LEAGUE_ID})  # same season
    caplog.clear()

    svc = CockpitService(other, state_dir=tmp_path)
    assert svc.restore() is False
    (warning,) = _warnings(caplog)
    assert sleeper_config.league_id in warning.getMessage()
    assert FAKE_LEAGUE_ID in warning.getMessage()
    assert len(_asides(svc)) == 1


def test_a_file_without_season_counts_as_2026_and_its_league_id_is_not_compared(
    tmp_path: Path, sleeper_config: LeagueConfig, cfg27: LeagueConfig,
) -> None:
    old = _persist(tmp_path, sleeper_config, draft_id="D2026", picks=10)
    blob = _blob(old._state_path)
    del blob["season"], blob["league_id"]  # written before the fields existed
    old._state_path.write_text(json.dumps(blob), encoding="utf-8")

    # `holds today`: 2026 config, a league id the file never named -> restored.
    same_season = sleeper_config.model_copy(update={"league_id": FAKE_LEAGUE_ID})
    assert CockpitService(same_season, state_dir=tmp_path).restore() is True

    # 2027 config: the file is 2026's.
    svc = CockpitService(cfg27, state_dir=tmp_path)
    assert svc.restore() is False
    (aside,) = _asides(svc)
    assert "2026" in aside.name


def test_a_restored_legacy_file_is_saved_back_with_its_season_and_league(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    old = _persist(tmp_path, sleeper_config, draft_id="D2026", picks=10)
    blob = _blob(old._state_path)
    del blob["season"], blob["league_id"]
    old._state_path.write_text(json.dumps(blob), encoding="utf-8")

    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    assert svc.restore() is True
    svc.save()
    saved = _blob(svc._state_path)
    assert saved["season"] == sleeper_config.season
    assert saved["league_id"] == sleeper_config.league_id


def test_a_set_aside_never_replaces_an_earlier_one(
    tmp_path: Path, sleeper_config: LeagueConfig, cfg27: LeagueConfig
) -> None:
    first = _persist(tmp_path, sleeper_config, draft_id="D2026", picks=10)
    first_bytes = first._state_path.read_bytes()
    assert CockpitService(cfg27, state_dir=tmp_path).restore() is False

    second = _persist(tmp_path, sleeper_config, draft_id="D2026", picks=20)  # same season + id
    second_bytes = second._state_path.read_bytes()
    assert second_bytes != first_bytes
    svc = CockpitService(cfg27, state_dir=tmp_path)
    assert svc.restore() is False

    contents = sorted(p.read_bytes() for p in _asides(svc))
    assert contents == sorted([first_bytes, second_bytes]), "both records are kept"


def test_a_draft_id_cannot_walk_the_aside_out_of_the_state_folder(
    tmp_path: Path, sleeper_config: LeagueConfig, cfg27: LeagueConfig
) -> None:
    folder = tmp_path / "state"
    _persist(folder, sleeper_config, draft_id="../../evil/x", picks=3)
    svc = CockpitService(cfg27, state_dir=folder)
    assert svc.restore() is False
    assert [p.name for p in _asides(svc)] and all(p.parent == folder for p in _asides(svc))
    assert not (tmp_path / "evil").exists()


# --- F5: which draft: a draft id given at the start -------------------------------------------


def test_a_given_draft_id_wins_and_a_file_for_another_draft_is_set_aside(
    tmp_path: Path, sleeper_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    old = _persist(tmp_path, sleeper_config, draft_id="rehearsal", picks=40, hand=("h1",),
                   slot=3, rounds=12, clocks=(1000.0, 900.0))
    original = old._state_path.read_bytes()
    caplog.clear()

    svc = CockpitService(sleeper_config, state_dir=tmp_path, draft_id="tonight")
    assert svc.restore() is False
    assert svc.session.draft_id == "tonight"
    assert svc.session.picks == [] and svc.session.manual_picks == []
    assert svc.session.slot is None and svc.session.slot_source == SOURCE_UNRESOLVED
    assert svc.session.rounds == sleeper_config.draft_rounds
    assert svc.health.last_pick_change is None and svc.health.drafting_since is None
    assert len(_warnings(caplog)) == 1
    (aside,) = _asides(svc)
    assert "2026" in aside.name and "rehearsal" in aside.name
    assert aside.read_bytes() == original


def test_the_same_given_draft_id_keeps_everything(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today."""
    _persist(tmp_path, sleeper_config, draft_id="night", picks=40, hand=("h1",), slot=3,
             clocks=(1000.0, 900.0))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, draft_id="night")
    assert svc.restore() is True
    assert len(svc.session.picks) == 40
    assert [p.player_id for p in svc.session.manual_picks] == ["h1"]
    assert (svc.session.slot, svc.session.slot_source) == (3, SOURCE_DRAFT_ORDER)
    assert (svc.health.last_pick_change, svc.health.drafting_since) == (1000.0, 900.0)
    assert _asides(svc) == []


# --- F5: which draft: nothing given ------------------------------------------------------------


def test_restored_picks_show_at_once_but_the_first_poll_asks_the_league(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    _persist(tmp_path, sleeper_config, draft_id="rehearsal", picks=40, slot=3)
    feed = ScriptedSync(_update("rehearsal", [_pk(n) for n in range(1, 41)], status="drafting"))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, sync=feed)

    assert svc.restore() is True
    assert len(svc.session.picks) == 40, "a restart with the network down still shows them"
    assert svc.session.draft_id == "rehearsal"

    assert svc.poll_once() is True
    assert feed.calls[0][0] is None, "the restored id must not be trusted on the first poll"
    assert feed.calls[0][2] is False, "slot_locked must be off so a new draft gets its seat"
    assert svc.poll_once() is True
    assert feed.calls[1][0] == "rehearsal", "once confirmed, the id is used as before"
    assert feed.calls[1][2] is True, "and the seat settled earlier stays locked"


def test_the_same_draft_after_discovery_changes_nothing(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: guards the rule that a confirmed id keeps picks, hand picks, seat, clocks."""
    _persist(tmp_path, sleeper_config, draft_id="night", picks=40, hand=("h1",), slot=3,
             clocks=(1000.0, 900.0))
    feed = ScriptedSync(_update("night", [_pk(n) for n in range(1, 41)], status="drafting"))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, sync=feed)
    assert svc.restore() is True
    assert svc.poll_once() is True

    assert [p.player_id for p in svc.session.manual_picks] == ["h1"]
    assert (svc.session.slot, svc.session.slot_source) == (3, SOURCE_DRAFT_ORDER)
    assert (svc.health.last_pick_change, svc.health.drafting_since) == (1000.0, 900.0)
    assert svc.session.first_seen_by_player["p001"] == 1001.0
    assert _asides(svc) == []


def test_another_draft_replaces_the_restored_session(
    tmp_path: Path, sleeper_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    old = _persist(tmp_path, sleeper_config, draft_id="rehearsal", picks=40, hand=("h1",),
                   slot=3, rounds=12, clocks=(1000.0, 900.0))
    original = old._state_path.read_bytes()
    feed = ScriptedSync(_update("tonight", [], status="pre_draft"))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, sync=feed)
    assert svc.restore() is True
    caplog.clear()

    assert svc.poll_once() is True
    s = svc.session
    assert s.draft_id == "tonight"
    assert s.picks == [] and s.manual_picks == [] and s.manual_superseded == []
    assert s.first_seen_by_player == {}
    assert (s.slot, s.slot_source) == (None, SOURCE_UNRESOLVED), "no seat carried over"
    assert s.rounds == sleeper_config.draft_rounds, "the configured rounds, not the old draft's"
    assert svc.health.last_pick_change is None and svc.health.drafting_since is None
    assert len(_warnings(caplog)) == 1

    (aside,) = _asides(svc)
    assert "2026" in aside.name and "rehearsal" in aside.name
    assert aside.read_bytes() == original
    assert _blob(svc._state_path)["draft_id"] == "tonight"
    assert svc.poll_once() is True
    assert feed.calls[1][0] == "tonight"


def test_the_new_draft_is_applied_to_an_empty_session(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """Silence clocks and seat are cleared BEFORE the update is applied, so the new draft's own
    first pick and own seat are what the cockpit then holds."""
    _persist(tmp_path, sleeper_config, draft_id="rehearsal", picks=40, slot=3,
             clocks=(1000.0, 900.0))
    new_picks = [_pk(1, "n001"), _pk(2, "n002")]
    feed = ScriptedSync(_update("tonight", new_picks, status="drafting", rounds=20, slot=5))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, sync=feed)
    assert svc.restore() is True
    assert svc.poll_once() is True

    assert [p.player_id for p in svc.session.picks] == ["n001", "n002"]
    assert svc.session.slot == 5, "the old frozen seat must not block the new draft's"
    assert svc.health.drafting_since is not None and svc.health.drafting_since > 1e9
    assert svc.health.last_pick_change is not None and svc.health.last_pick_change > 1e9


def test_a_failed_discovery_keeps_the_restored_picks_and_asks_again(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    _persist(tmp_path, sleeper_config, draft_id="rehearsal", picks=40, hand=("h1",), slot=3)
    feed = ScriptedSync(RuntimeError("league has no drafts"), _update("tonight"))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, sync=feed)
    assert svc.restore() is True

    assert svc.poll_once() is False
    assert svc.health.fail_streak == 1
    assert len(svc.session.picks) == 40 and svc.session.draft_id == "rehearsal"
    assert [p.player_id for p in svc.session.manual_picks] == ["h1"]
    assert _asides(svc) == [], "nothing is set aside until the league has answered"

    assert svc.poll_once() is True
    assert [c[0] for c in feed.calls] == [None, None], "the next poll asks the league again"
    assert svc.session.draft_id == "tonight" and svc.session.picks == []


@pytest.mark.parametrize("given", [None, "night"])
def test_a_restored_id_of_none_is_unknown_not_another_draft(
    tmp_path: Path, sleeper_config: LeagueConfig, given: str | None
) -> None:
    """holds today: nothing had synced and every pick is by hand; the id that arrives is
    adopted and everything is kept."""
    _persist(tmp_path, sleeper_config, draft_id=None, hand=("h1", "h2"), clocks=(1000.0, 900.0))
    feed = ScriptedSync(_update("night", [], status="drafting"))
    svc = CockpitService(sleeper_config, state_dir=tmp_path, sync=feed, draft_id=given)
    assert svc.restore() is True

    assert svc.poll_once() is True
    assert svc.session.draft_id == "night"
    assert [p.player_id for p in svc.session.manual_picks] == ["h1", "h2"]
    assert svc.health.drafting_since == 900.0
    assert _asides(svc) == []


# --- F5: ESPN ----------------------------------------------------------------------------------


def _espn_service(tmp_path: Path, cfg: LeagueConfig, *, draft_id: str | None = None,
                  ) -> CockpitService:
    payload = json.loads((FIXTURES / "espn_draft_detail.json").read_text(encoding="utf-8"))
    payload = copy.deepcopy(payload)
    payload["draftDetail"]["inProgress"] = True

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload, headers={"etag": 'W/"abc"'})

    adapter = EspnAdapter(swid=payload["_my_swid"], espn_s2="s2",
                          transport=httpx.MockTransport(handler))
    sync = EspnSync(cfg, adapter=adapter, bridge=EspnIdBridge({}))
    return CockpitService(cfg, state_dir=tmp_path, sync=sync, draft_id=draft_id)


@pytest.mark.parametrize("given", [None, "anything"])
def test_an_espn_restart_in_the_middle_of_a_draft_keeps_the_hand_picks(
    tmp_path: Path, espn_config: LeagueConfig, given: str | None
) -> None:
    """holds today: ESPN reports its league id as the draft id, so the restored id matches and
    a draft mirrored by hand survives the restart. With --draft-id the ESPN id is not compared
    at all if the file had none."""
    first = _espn_service(tmp_path, espn_config)
    assert first.poll_once() is True  # learns the draft id (the league id) and the seat
    for player in ("h1", "h2", "h3"):
        assert first.mark_taken(player)
    assert first.session.draft_id == espn_config.league_id

    revived = _espn_service(tmp_path, espn_config, draft_id=None)
    assert revived.restore() is True
    assert [p.player_id for p in revived.session.manual_picks] == ["h1", "h2", "h3"], (
        "shown at once, before any poll"
    )
    assert revived.poll_once() is True
    assert [p.player_id for p in revived.session.manual_picks] == ["h1", "h2", "h3"]
    assert revived.session.draft_id == espn_config.league_id
    assert _asides(revived) == []

    # The same through a file that had no id yet, with and without --draft-id.
    for stale in tmp_path.glob("draft-state-*"):
        stale.unlink()
    hand_only = CockpitService(espn_config, state_dir=tmp_path)
    for player in ("h1", "h2"):
        assert hand_only.mark_taken(player)
    again = _espn_service(tmp_path, espn_config, draft_id=given)
    assert again.restore() is True
    assert again.poll_once() is True
    assert [p.player_id for p in again.session.manual_picks] == ["h1", "h2"]
    assert again.session.draft_id == espn_config.league_id
    assert _asides(again) == []


# --- F5 end to end: a rehearsal file meets draft night -----------------------------------------


class _LeagueAdapter:
    """The shape of tests/test_replay.py's fake Sleeper adapter, with two drafts to choose from."""

    def __init__(self) -> None:
        d = json.loads((FIXTURES / "sleeper_draft_2025.json").read_text(encoding="utf-8"))
        self.fixture = d
        self.discovered = 0
        self.picks_asked: list[str] = []

    def get_league_drafts(self, league_id: str) -> list[dict[str, Any]]:
        self.discovered += 1
        return [{"draft_id": "tonight"}]

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        if draft_id == "rehearsal":
            return {**self.fixture["draft"], "draft_id": "rehearsal", "status": "complete"}
        return {"settings": {"rounds": 20}, "status": "pre_draft", "type": "snake",
                "draft_order": None, "slot_to_roster_id": {}}

    def get_users(self, league_id: str) -> list[dict[str, Any]]:
        return self.fixture["users"]

    def get_rosters(self, league_id: str) -> list[dict[str, Any]]:
        return self.fixture["rosters"]

    def get_draft_picks(self, draft_id: str) -> list[dict[str, Any]]:
        self.picks_asked.append(draft_id)
        if draft_id != "rehearsal":
            return []
        return [{"player_id": f"p{n:03d}", "pick_no": n, "round": (n - 1) // 10 + 1,
                 "draft_slot": (n - 1) % 10 + 1} for n in range(1, 181)]

    def close(self) -> None:
        pass


def test_a_rehearsal_file_does_not_pin_draft_night_to_the_rehearsal(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    me = json.loads((FIXTURES / "sleeper_draft_2025.json").read_text(encoding="utf-8"))["me"]
    rehearsal_adapter = _LeagueAdapter()
    rehearsal = CockpitService(
        sleeper_config, state_dir=tmp_path, draft_id="rehearsal",
        sync=SleeperSync(sleeper_config, adapter=rehearsal_adapter, user_name=me["display_name"]),
    )
    assert rehearsal.poll_once() is True
    assert rehearsal.session.draft_status == "complete" and len(rehearsal.session.picks) == 180
    assert rehearsal.session.slot == 3

    adapter = _LeagueAdapter()
    night = CockpitService(
        sleeper_config, state_dir=tmp_path,
        sync=SleeperSync(sleeper_config, adapter=adapter, user_name=me["display_name"]),
    )
    assert night.restore() is True
    assert len(night.session.picks) == 180, "shown at once"

    for _ in range(13):
        assert night.poll_once() is True
    assert adapter.discovered >= 1
    assert night.session.draft_id == "tonight"
    assert night.session.draft_status == "pre_draft"
    assert night.session.picks == []
    assert set(adapter.picks_asked) == {"tonight"}, "the rehearsal draft is never polled"
    assert len(_asides(night)) == 1
