"""The cockpit service: one board, one draft state, one poll loop.

Both surfaces -- the CLI (`audible live`) and the HTTP server (`audible serve`) -- read from
this. It owns everything stateful about a live draft so nothing else has to:

* the warmed board (built once, held in memory, never rebuilt on a request path),
* the picks last seen from Sleeper plus any manual mark-taken overrides,
* how long ago the last successful poll was, which is the number that decides whether anything
  on screen can be trusted,
* my draft slot, resolved from ``draft_order`` the moment the draft opens.

The decision logic itself is NOT here -- it stays in :mod:`audible.draft.live`, unchanged and
still covered by the 180-pick replay. This layer only feeds it and caches the answer.
"""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from collections.abc import Sequence
from contextlib import nullcontext, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..adapters.cache import DEFAULT_CACHE_DIR
from ..config.schema import LeagueConfig
from .board import DraftBoard, build_board
from .identity import (
    SOURCE_CONFIG_PIN,
    SOURCE_DRAFT_ORDER,
    SOURCE_OVERRIDE,
    SOURCE_PICK_ORDER,
    SOURCE_UNRESOLVED,
    Identity,
)
from .live import LiveView, Pick, compute_view, my_slot_on_clock
from .sync import DraftSync, DraftUpdate, build_sync
from .usage import UsageTable, load_usage

log = logging.getLogger("audible.cockpit")

# A state file written before it named its season is 2026's: that is the only season a cockpit
# wrote one for.
LEGACY_STATE_SEASON = 2026

POLL_INTERVAL_S = 5.0
STALE_AFTER_S = 10.0
FAILING_AFTER_S = 30.0

# How long the FEED may go without delivering a pick while the draft is running before the
# cockpit says so. Every number above measures the age of the last successful POLL, which is
# a different question and the reason 2026-09-05 was invisible: ESPN answers a conditional
# request with 304, the adapter replays the body it already had, nothing raises, and
# `last_success` advances. A whole draft can run that way with `sync_status: "live"` and
# `picks: 0`.
#
# 180s is two full pick clocks for the SLOWEST league here. One clock cannot trip it -- a
# manager using every second of their turn is normal, and an indicator that cries during
# normal play is one nobody reads by round three. Two consecutive clocks with nothing
# arriving is not something a healthy draft does.
#
# 90s is espn_green_hope's clock, the longest of the three and the one drafting 2026-09-08.
# League A runs a 60s timer (`pick_timer: 60` in tests/fixtures/sleeper_draft_2025.json), so
# the same 180s is THREE clocks there. Deliberately one threshold rather than one per league:
# the slowest league sets it, which makes the number conservative everywhere and impossible
# to trip during normal play on the faster ones. If a league ever runs a clock longer than
# 90s, this has to move with it.
PICK_CLOCK_S = 90.0
PICK_SILENCE_S = 2 * PICK_CLOCK_S

# Retry with jitter on a failed poll. A draft is 180 picks over a couple of hours; a transient
# 5xx must cost a beat, never the session.
RETRY_BASE_S = 1.0
RETRY_MAX_S = 8.0

# A pick list shorter than the session's synced one is HELD (see `CockpitService._hold`), and
# these are the two ways out. A non-empty one is taken on the third poll in a row that brings
# the same list or one that extends it -- a commissioner can roll a draft back several picks
# and the room goes on picking. An empty one is taken only after this many polls in a row that
# are empty AND say `pre_draft` (about five minutes at the 5s poll): a real reset. Anything
# else that is empty is a body that carries no news, and a body with no news says nothing
# about the draft.
HOLD_ACCEPT_POLLS = 3
HOLD_RESET_POLLS = 60

# The seats that are not given up once the draft runs: the platform's own answer, and an
# operator's. A seat carried from the config pin is not one of them -- it is a stand-in for the
# first seat the platform derives.
_FROZEN_SEAT_SOURCES = frozenset({SOURCE_DRAFT_ORDER, SOURCE_PICK_ORDER, SOURCE_OVERRIDE})


@dataclass
class SyncHealth:
    last_success: float | None = None
    last_error: str | None = None
    poll_count: int = 0
    fail_streak: int = 0
    # The SECOND clock. `last_success` answers "did the last request work"; these answer "is
    # the feed actually delivering". A 304 satisfies the first and says nothing about the
    # second, which is the whole defect.
    #
    # `last_pick_change` moves only when the SYNCED pick slate actually changes. A pick typed
    # in by hand deliberately does not touch it: hand-entry keeps the BOARD current, it is not
    # evidence the feed recovered, and letting it reset the clock would silence the warning
    # exactly when someone is working around a dead feed.
    last_pick_change: float | None = None
    # When the draft was first seen in progress. Without it a draft that opens and never
    # delivers a single pick has no anchor to measure silence from, and that is the precise
    # shape of the 2026-09-05 failure.
    drafting_since: float | None = None
    # Set while the platform reports an explicit pause. The silence is still measured and
    # still shown; it is simply not called a failure, because it is quiet on purpose.
    paused: bool = False

    def age_s(self, now: float | None = None) -> float | None:
        if self.last_success is None:
            return None
        return max(0.0, (now if now is not None else time.time()) - self.last_success)

    def pick_silence_s(self, now: float | None = None) -> float | None:
        """Seconds since the feed last delivered a pick, or None when the draft is not live.

        None is the pre-draft answer and it is load-bearing. Before the draft opens a feed
        that has delivered nothing is CORRECT, and an age-only check cannot tell that apart
        from a draft in progress delivering nothing. Returning None means the caller cannot
        accidentally render a permanent false alarm on a quiet Tuesday afternoon.
        """
        if self.drafting_since is None:
            return None
        anchors = [t for t in (self.last_pick_change, self.drafting_since) if t is not None]
        return max(0.0, (now if now is not None else time.time()) - max(anchors))

    def picks_stale(self, now: float | None = None) -> bool:
        if self.paused:
            return False
        silence = self.pick_silence_s(now)
        return silence is not None and silence >= PICK_SILENCE_S

    def status(self, now: float | None = None) -> str:
        age = self.age_s(now)
        if age is None:
            return "failing" if self.last_error else "starting"
        if self.fail_streak and age >= FAILING_AFTER_S:
            return "failing"
        if age >= FAILING_AFTER_S:
            return "failing"
        return "stale" if age >= STALE_AFTER_S else "live"


# The one status value that means "the clock is running". The vocabulary is Sleeper's for
# both platforms -- `sync.espn_draft_status` translates ESPN's two booleans into it.
DRAFTING_STATUS = "drafting"

# Statuses that genuinely end a draft's run, and the ONLY ones that clear the silence anchor.
# Anything else -- a pause, an unrecognised string, a momentary flap -- leaves it armed, so a
# blip cannot wipe out how long the feed has actually been quiet.
_NOT_RUNNING = frozenset({"pre_draft", "complete", ""})

# Sleeper publishes an explicit pause. A paused draft is quiet ON PURPOSE, so the silence is
# still measured and still shown, but it is not called a failure. ESPN has no pause in its
# vocabulary at all -- `espn_draft_status` maps only drafted/inProgress -- so a paused ESPN
# draft will read as silence. That is a known false alarm and it is the right way round: a
# spurious warning during a pause costs a glance, a missed one costs the draft.
PAUSED_STATUS = "paused"

# The one status that ends the draft rather than interrupting it. A completed draft is quiet
# on purpose, so it is the one case where the wall-clock anchor must stand down.
COMPLETE_STATUS = "complete"

# How long after its scheduled start a draft may still be considered "due" by the wall clock.
# The window is what stops a past start time arming the detector forever once the season moves
# on -- see CockpitService._draft_is_due.
DRAFT_DUE_WINDOW_S = 6 * 3600.0


def _pick_fingerprint(picks: Sequence[Pick]) -> tuple[int, int, str]:
    """Cheap identity for a pick slate: how many, how far, and who was last.

    Compared rather than hashed in full because this runs under the service lock on every
    tick. The last pick's number AND player are both included: a re-numbered slate of the
    same length, or a corrected player at the same number, are both real changes.
    """
    if not picks:
        return (0, 0, "")
    last = picks[-1]
    return (len(picks), last.pick_no, last.player_id)


def _by_number(p: Pick) -> int:
    return p.pick_no


def _pick_json(p: Pick) -> dict[str, Any]:
    return {"pick_no": p.pick_no, "round": p.round, "draft_slot": p.draft_slot,
            "player_id": p.player_id, "source": p.source, "first_seen": p.first_seen}


def _pick_from_json(d: dict[str, Any], default_source: str) -> Pick:
    seen = d.get("first_seen")
    return Pick(
        pick_no=int(d["pick_no"]), round=int(d["round"]), draft_slot=int(d["draft_slot"]),
        player_id=str(d["player_id"]), source=str(d.get("source") or default_source),
        first_seen=float(seen) if seen is not None else None,
    )


@dataclass
class _SlateHold:
    """Where a held pick list stands. Lives in the service and never in the state file: a
    restart starts the count over, which only means a bad list is held a few polls longer."""

    active: bool = False
    # A non-empty short list: what the last one held, and how many in a row agree.
    last: list[tuple[int, str]] = field(default_factory=list)
    polls: int = 0
    # Empty lists in a row that said `pre_draft` (or, from Sleeper, said nothing).
    empty_polls: int = 0


@dataclass
class DraftSession:
    """Everything mutable about one draft. Serialisable so a crash costs nothing."""

    league_key: str
    draft_id: str | None = None
    rounds: int = 18
    draft_status: str = "pre_draft"
    draft_type: str = "snake"
    picks: list[Pick] = field(default_factory=list)
    # Picks entered by hand, in the order they were entered. They are REAL picks -- numbered,
    # attributed to whichever slot is on the clock, and moving the clock -- not ghosts.
    manual_picks: list[Pick] = field(default_factory=list)
    # Hand-entered picks that a later sync superseded. `_reconcile_manual` is right to drop
    # them from `manual_picks` -- keeping a duplicate the feed now covers double-counts the
    # player -- but dropping the RECORD too is what made green_hope's post-mortem impossible.
    # A draft mirrored entirely by hand and then reconciled wrote `manual_picks: []` and 128
    # `source: "sync"` picks, which is byte-for-byte what a draft that synced perfectly
    # writes. The board is unaffected by this list; it exists so the evening stays auditable.
    manual_superseded: list[Pick] = field(default_factory=list)
    # player_id -> how many times the sync has filled a hand pick's own number with another
    # player. One is a mirror that missed a pick (his player comes one number later); two is a
    # hand pick the sync does not have. See `CockpitService._reconcile_manual`. Only players
    # with a count above zero appear, and an entry goes when the pick is undone or superseded.
    manual_contradictions: dict[str, int] = field(default_factory=dict)
    # player_id -> when the cockpit first saw him taken. Survives a slate that momentarily
    # empties, which `picks` does not. `None` marks a pick restored from a state file written
    # before this field existed: unknown stays unknown rather than being restamped as new.
    first_seen_by_player: dict[str, float | None] = field(default_factory=dict)
    slot: int | None = None
    slot_source: str = SOURCE_UNRESOLVED
    user_id: str | None = None
    roster_id: int | None = None
    # Whose file this is. The league key does not change between years, so without these a
    # 2026 file is indistinguishable from a 2027 one. None only on a file written before the
    # fields existed (see LEGACY_STATE_SEASON).
    season: int | None = None
    league_id: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "league_key": self.league_key, "draft_id": self.draft_id, "rounds": self.rounds,
            "draft_status": self.draft_status, "draft_type": self.draft_type,
            "picks": [_pick_json(p) for p in self.picks],
            "manual_picks": [_pick_json(p) for p in self.manual_picks],
            "manual_superseded": [_pick_json(p) for p in self.manual_superseded],
            "manual_contradictions": dict(self.manual_contradictions),
            "first_seen_by_player": self.first_seen_by_player,
            "slot": self.slot, "slot_source": self.slot_source,
            "user_id": self.user_id, "roster_id": self.roster_id,
            "season": self.season, "league_id": self.league_id,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> DraftSession:
        session = cls(league_key=data["league_key"])
        session.draft_id = data.get("draft_id")
        session.rounds = int(data.get("rounds", 18))
        session.draft_status = data.get("draft_status", "pre_draft")
        session.draft_type = data.get("draft_type", "snake")
        session.picks = [_pick_from_json(p, "sync") for p in data.get("picks", [])]
        session.manual_picks = [
            _pick_from_json(p, "manual") for p in data.get("manual_picks", [])
        ]
        session.manual_superseded = [
            _pick_from_json(p, "manual") for p in data.get("manual_superseded", [])
        ]
        session.manual_contradictions = {
            str(k): int(v) for k, v in (data.get("manual_contradictions") or {}).items()
            if int(v) > 0
        }
        # Seed from the ledger when the file has one; otherwise fall back to the picks
        # themselves, so an OLD state file restores as "unknown" (None) rather than being
        # restamped with the restart time on the next poll.
        session.first_seen_by_player = {
            str(k): (float(v) if v is not None else None)
            for k, v in (data.get("first_seen_by_player") or {}).items()
        } or {p.player_id: p.first_seen for p in session.picks}
        session.slot = data.get("slot")
        session.slot_source = data.get("slot_source", SOURCE_UNRESOLVED)
        session.user_id = data.get("user_id")
        session.roster_id = data.get("roster_id")
        season, league_id = data.get("season"), data.get("league_id")
        session.season = int(season) if season is not None else None
        session.league_id = str(league_id) if league_id is not None else None
        return session

    def effective_picks(self) -> list[Pick]:
        """Synced and manual picks as one stream, in pick order.

        Deliberately indistinguishable downstream. An earlier version numbered manual marks
        ``pick_no = 0, draft_slot = 0`` so they could not move the clock -- which fixed the
        clock but attributed every mark to slot 0, i.e. to me whenever my slot was unresolved.
        One line produced "unlimited players join my roster", "undo leaves them there" and
        "no other team ever appears". Manual picks are now numbered and attributed like any
        other, and the clock advances because the pick really happened.
        """
        return sorted(self.picks + self.manual_picks, key=lambda p: p.pick_no)

    def taken_ids(self) -> set[str]:
        return {p.player_id for p in self.picks} | {p.player_id for p in self.manual_picks}


class CockpitService:
    """Owns the board, the session, and the single poll loop."""

    def __init__(
        self,
        config: LeagueConfig,
        *,
        draft_id: str | None = None,
        slot_override: int | None = None,
        slot_fallback: int | None = None,
        user_name: str | None = None,
        state_dir: Path | None = None,
        poll_interval_s: float = POLL_INTERVAL_S,
        top: int = 60,
        sync: DraftSync | None = None,
    ) -> None:
        self.config = config
        # `slot_override` is an operator's --slot and outranks the platform. `slot_fallback`
        # is the league's draft_slot, carried ONLY when the derivation says nothing. They were
        # one parameter until 2026-09-07, which is how a config pin came to beat a live seat.
        self._slot_override = slot_override
        self._slot_fallback = slot_fallback
        self._user_name = user_name
        self._poll_interval_s = poll_interval_s
        self._top = top
        self._state_dir = state_dir if state_dir is not None else DEFAULT_CACHE_DIR
        self._state_dir.mkdir(parents=True, exist_ok=True)

        self.board: DraftBoard | None = None
        self.board_error: str | None = None
        # Displayed usage context. Deliberately NOT on the board: it is looked up by player id
        # at the state boundary, after the board is built and ranked, so a usage row can never
        # move a player. Empty until warmed, and an empty table is a blank column, not an error.
        self.usage: UsageTable = UsageTable()
        self.health = SyncHealth()
        self.session = self._fresh_session(draft_id)
        # The draft id restored from a file when none was given at the start, until the first
        # successful poll has asked the league which draft is its own. See `restore`.
        self._unverified_draft_id: str | None = None

        # A short pick list is held, not applied: see `_hold`.
        self._slate_hold = _SlateHold()
        self._lock = threading.RLock()
        # One writer of the state file at a time: snapshot, write and replace. Always taken
        # BEFORE `_lock` when both are needed, and never held while waiting for the feed.
        self._save_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # The platform seam. Injected in tests; built from the config's platform at start().
        self._sync: DraftSync | None = sync
        self._view_cache: tuple[int, LiveView] | None = None
        self._state_version = 0

    # --- persistence -------------------------------------------------------
    @property
    def _state_path(self) -> Path:
        return self._state_dir / f"draft-state-{self.config.key}.json"

    def _fresh_session(self, draft_id: str | None) -> DraftSession:
        """An empty session for this config: its rounds, its season, its league."""
        session = DraftSession(
            league_key=self.config.key, draft_id=draft_id,
            season=self.config.season, league_id=self.config.league_id,
        )
        if self.config.draft_rounds is not None:
            session.rounds = self.config.draft_rounds
        return session

    def save(self) -> bool:
        """Write the session to disk. Never raises: True if the file is now the newest snapshot.

        A save that fails (a full disk) is logged as an error and nothing more. By the time a
        caller saves, the hand pick, the undo or the poll has already been applied to the
        session, so reporting the disk's trouble as the operation's would turn a done thing
        into a "failed" one on the page. The next poll saves again anyway.

        Snapshot, write and replace are ONE unit under `_save_lock`: two callers used to share
        one temporary file, and the loser of the race raised after its work was done, or left
        the older text in the file the winner had already renamed into place. Taking the
        snapshot inside the lock is what makes the file on disk the newest one. The lock is
        never held while waiting for the feed, so a slow feed cannot stall a hand pick.
        """
        tmp = self._state_path.with_suffix(".tmp")
        try:
            with self._save_lock:
                with self._lock:
                    blob = self.session.to_json()
                    # The silence clocks ride along with the session. Without this a cockpit
                    # restarted mid-draft forgets how long the feed has been quiet and starts
                    # a fresh 180s blind window -- measured: a crash-restart every two minutes
                    # against a completely dead feed never published more than 115s of silence
                    # and never once warned. They are wall-clock, so carrying them forward is
                    # what makes a 20-minute outage still read as 20 minutes on the other side
                    # of a restart.
                    blob["health"] = {
                        "last_pick_change": self.health.last_pick_change,
                        "drafting_since": self.health.drafting_since,
                    }
                try:
                    with tmp.open("w", encoding="utf-8") as fh:
                        json.dump(blob, fh)
                    tmp.replace(self._state_path)  # atomic: a crash mid-write cannot tear it
                except BaseException:
                    with suppress(OSError):
                        tmp.unlink(missing_ok=True)
                    raise
            return True
        except Exception as exc:  # noqa: BLE001 -- see the docstring: a save never raises
            log.error("could not save draft state to %s: %s: %s",
                      self._state_path, type(exc).__name__, exc)
            return False

    def _set_aside(self, season: int, draft_id: str | None) -> Path | None:
        """Move the state file beside itself, named for its season and draft; never over a file.

        The next save would otherwise overwrite the only record of that draft. The caller holds
        `_save_lock` (or is the only thread there is, at startup).
        """
        path = self._state_path
        # The draft id comes from a file and from a platform; it must not be able to name a
        # path outside the state folder.
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(draft_id) if draft_id else "none")[:64]
        base = f"draft-state-{self.config.key}.aside-{season}-{safe}"
        target = path.with_name(f"{base}.json")
        n = 1
        while target.exists():
            n += 1
            target = path.with_name(f"{base}-{n}.json")
        try:
            path.rename(target)
        except OSError as exc:
            log.error("could not set aside draft state %s as %s: %s", path, target, exc)
            return None
        return target

    def restore(self) -> bool:
        path = self._state_path
        if not path.exists():
            return False
        try:
            with path.open(encoding="utf-8") as fh:
                blob = json.load(fh)
            restored = DraftSession.from_json(blob)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            log.warning("ignoring unreadable draft state %s: %s", path, exc)
            return False
        if restored.league_key != self.config.key:
            return False

        # WHOSE FILE IS IT. The key does not change between years, so a 2026 file met a 2027
        # start and put the cockpit back on last year's draft, picks and seat. A file that
        # does not name its season predates the field and is 2026's; its league id was never
        # written, so there is nothing to compare.
        file_season = restored.season if restored.season is not None else LEGACY_STATE_SEASON
        differs = []
        if file_season != self.config.season:
            differs.append(f"season {file_season} in the file, {self.config.season} in the config")
        if restored.league_id is not None and restored.league_id != self.config.league_id:
            differs.append(f"league id {restored.league_id} in the file, "
                           f"{self.config.league_id} in the config")
        given = self.session.draft_id
        if not differs and given is not None and restored.draft_id not in (None, given):
            # WHICH DRAFT, when the operator said: a --draft-id wins, and a file that names
            # another draft is that draft's. A file with no id yet (nothing had synced, every
            # pick by hand) is unknown rather than another draft, and is kept.
            differs.append(f"draft {restored.draft_id} in the file, {given} given at the start")
        if differs:
            with self._save_lock:
                aside = self._set_aside(file_season, restored.draft_id)
            log.warning("refusing draft state %s (%s); set aside as %s, starting empty",
                        path, "; ".join(differs),
                        aside.name if aside else "nothing (rename failed)")
            return False

        self.session = restored
        self._slate_hold = _SlateHold()
        self.session.season, self.session.league_id = self.config.season, self.config.league_id
        if given is not None:
            self.session.draft_id = given
        elif restored.draft_id is not None:
            # SHOWN AT ONCE, NOT TRUSTED. A restart in the middle of a draft with the network
            # down must still show its picks, but a restored id that names an old draft (a
            # rehearsal, a finished draft) would otherwise be polled forever: Sleeper only
            # re-discovers when the id is missing or raises, and an old draft does not raise.
            # The first poll that succeeds asks the league (`_settle_restored_draft`).
            self._unverified_draft_id = restored.draft_id
        health = blob.get("health") or {}
        for field_name in ("last_pick_change", "drafting_since"):
            value = health.get(field_name)
            if value is not None:
                setattr(self.health, field_name, float(value))
        log.info("restored %d picks from %s", len(self.session.picks), path)
        return True

    def _settle_restored_draft(self, update: DraftUpdate) -> None:
        """The league has answered: is the restored session its draft? Caller holds both locks.

        Same id, or an id the file never had: nothing changes -- picks, hand picks, seat and
        silence clocks stay. Another id: the restored session is set aside and the new draft
        starts empty, BEFORE the update is applied, so nothing of the old one (a seat frozen
        at last draft's slot, a silence clock that has been running since last week) can
        outlive it. ESPN reports its league id as the draft id, so it always matches.
        """
        restored, self._unverified_draft_id = self._unverified_draft_id, None
        if restored is None or update.draft_id is None or update.draft_id == restored:
            return
        old = self.session
        aside = self._set_aside(
            old.season if old.season is not None else LEGACY_STATE_SEASON, restored
        )
        log.warning(
            "the restored draft %s is not the league's draft %s; set aside as %s, starting empty",
            restored, update.draft_id, aside.name if aside else "nothing (rename failed)",
        )
        self.session = self._fresh_session(None)
        self._slate_hold = _SlateHold()
        self.health.last_pick_change = None
        self.health.drafting_since = None
        self.health.paused = False

    # --- board -------------------------------------------------------------
    def warm_board(self) -> None:
        """Build the board once, up front. Never called from a request path."""
        try:
            self.board = build_board(self.config)
            self.board_error = None
            log.info("board ready: %d players", len(self.board.entries))
            # After the board, and never blocking it: usage is display context, so a source
            # that will not load costs a column rather than the draft.
            # The canonical bye derivation lives on the serving side and self-checks;
            # usage takes its answer rather than deriving a second one. Imported here
            # rather than at module scope so `draft` keeps no import-time edge to `server`.
            from ..server.state import bye_weeks

            season = self.config.season
            # Usage is the year before's observed volume; the depth chart and the byes are
            # the season's own. `load_usage` names what it could not read; if it fails as a
            # whole, that is named too ("usage"), because an exception here would land in
            # `board_error`, which the page reads only when there is no board at all.
            try:
                self.usage = load_usage(season - 1, season, byes=bye_weeks(season))
            except Exception:  # noqa: BLE001 -- display context must never cost the board
                log.exception("usage context failed to load")
                self.usage = UsageTable(missing_sources=("usage",))
            if self.usage.missing_sources:
                log.warning("usage context degraded, missing: %s",
                            ", ".join(self.usage.missing_sources))
            else:
                log.info("usage context ready: %d players", len(self.usage.by_player_id))
        except Exception as exc:  # noqa: BLE001 -- surfaced to the UI, never swallowed
            self.board_error = f"{type(exc).__name__}: {exc}"
            log.exception("board build failed")

    # --- polling -----------------------------------------------------------
    def _hold(self, update: DraftUpdate) -> bool:
        """Is this update's pick list a bad answer to be held, not applied? Caller holds the lock.

        A list is SHORT when the session holds synced picks, the draft id is the same, and the
        update is empty or its highest pick number is lower than the session's by more than one.
        That holds whatever status the update brings: an ESPN body without `draftDetail` reads
        as `pre_draft` with no picks, and `live.py` derives the clock from the highest pick
        number, so taking it would put the clock back at pick 1 and every drafted player back
        on the board -- and the next save would overwrite the last good picks.

        Shorter by one is a commissioner's undo of the last pick and is taken at once; so is a
        new draft id. A short list is held, and it is let go of in two cases only:

        * not empty: the third poll in a row that brings the same short list or one that
          extends it. A commissioner can roll a draft back several picks, and the room goes on
          picking;
        * empty: the 60th poll in a row that is empty with status `pre_draft`. A real reset.
          With any other status an empty list is never accepted, including one pick undone to
          none. A poll that carries no status (Sleeper reads it on a metadata poll only) keeps
          a run that is under way and cannot start one.

        One warning when a hold starts and one when it ends, not one per poll.
        """
        session, hold = self.session, self._slate_hold
        same_draft = update.draft_id is None or update.draft_id == session.draft_id
        synced_top = max((p.pick_no for p in session.picks), default=0)
        update_top = max((p.pick_no for p in update.picks), default=0)
        short = bool(session.picks) and same_draft and (
            not update.picks or update_top < synced_top - 1
        )
        if not short:
            self._end_hold("the feed delivered a whole list again")
            return False

        if not update.picks:
            under_way = hold.empty_polls > 0
            says_reset = update.status == "pre_draft" or (update.status is None and under_way)
            hold.empty_polls = hold.empty_polls + 1 if says_reset else 0
            hold.polls, hold.last = 0, []
            if hold.empty_polls >= HOLD_RESET_POLLS:
                self._end_hold(f"{HOLD_RESET_POLLS} empty polls in a row said pre_draft: "
                               "taking it as a reset")
                return False
        else:
            key = [(p.pick_no, p.player_id) for p in sorted(update.picks, key=_by_number)]
            agrees = hold.polls > 0 and key[:len(hold.last)] == hold.last
            hold.polls = hold.polls + 1 if agrees else 1
            hold.last, hold.empty_polls = key, 0
            if hold.polls >= HOLD_ACCEPT_POLLS:
                self._end_hold(f"{HOLD_ACCEPT_POLLS} polls in a row brought the same short "
                               "list or one extending it: taking it as a rollback")
                return False

        if not hold.active:
            hold.active = True
            log.warning(
                "HOLDING A SHORT PICK LIST: the session has %d synced picks up to pick %d and "
                "the feed now says %d (up to pick %d, status %s). Keeping the picks, the clock "
                "and the hand picks as they are.",
                len(session.picks), synced_top, len(update.picks), update_top,
                update.status or "not given",
            )
        return True

    def _end_hold(self, why: str) -> None:
        hold = self._slate_hold
        if hold.active:
            log.warning("short pick list no longer held: %s.", why)
        self._slate_hold = _SlateHold()

    def _apply(self, update: DraftUpdate) -> None:
        """Fold one poll's truth into the session. Caller holds the lock.

        Every field but ``picks`` is optional: a poll that only asked for picks must not blank
        out the draft status, the round count or my slot just because it did not fetch them.
        """
        session = self.session
        # BEFORE anything is written: the verdict compares the update with the session as it
        # stood, and the draft id below is about to be overwritten.
        held = self._hold(update)
        if update.draft_id is not None:
            session.draft_id = update.draft_id
        if update.rounds is not None:
            session.rounds = update.rounds
        # While a list is held `pre_draft` is not taken over either: it rides the same body as
        # the picks being refused, and a session put back to `pre_draft` stops the silence
        # detector and unfreezes the seat. `paused` and `complete` are the platform's own words
        # and are applied as always.
        if update.status is not None and not (held and update.status == "pre_draft"):
            session.draft_status = update.status
        if update.draft_type is not None:
            session.draft_type = update.draft_type
        if update.identity is not None:
            self._apply_identity(update.identity)
        # The staleness clock, stamped BEFORE the assignment because it needs both sides.
        # `update.picks` is rebuilt from the payload every tick, so it is never the same list
        # object as `session.picks` -- but on a 304 the adapter replays the identical body, so
        # the two compare EQUAL. That equality is exactly the signal: a poll that succeeded
        # and moved nothing.
        now = time.time()
        # A DELIVERY, not merely a difference. A slate that SHRANK is not evidence the feed is
        # working -- an all-placeholder ESPN response parses to zero picks, and Sleeper's own
        # 304 path hands back `self._picks_last.get(draft_id, [])`, which is empty for a draft
        # id it has never seen. Both would otherwise read as "a pick just arrived" and clear
        # the warning at the exact moment the feed broke. A held list is not one either.
        if not held:
            before, after = _pick_fingerprint(session.picks), _pick_fingerprint(update.picks)
            if after != before and after[0] >= before[0]:
                self.health.last_pick_change = now

        # TWO WAYS IN, and the second one is the point. Arming on the status alone made the
        # detector depend on the very response it exists to police: ESPN's `inProgress` and
        # ESPN's picks ride one object, so a body that stops carrying news withholds the
        # picks AND withholds the arming signal, and `pick_silence_s()` answers None forever.
        # green_hope's 2026-09-08 draft ran its full 35 minutes inside that hole.
        #
        # `due` is wall-clock against the league's configured start time and no upstream can
        # suppress it. A league that configures nothing keeps the old behaviour exactly.
        due = self._draft_is_due(now, session.draft_status)
        if (session.draft_status == DRAFTING_STATUS or due) and self.health.drafting_since is None:
            self.health.drafting_since = now
        self.health.paused = session.draft_status == PAUSED_STATUS
        if session.draft_status in _NOT_RUNNING and not due:
            # Cleared only when the draft is definitively not running. Re-arming on the way
            # back in would otherwise DISCARD accumulated silence: one spurious non-drafting
            # poll a minute kept the anchor pinned to `now` forever, and an hour of a
            # completely frozen slate never published more than 50 seconds of silence.
            #
            # `not due` is what stops a feed stuck at `pre_draft` from clearing the anchor on
            # every poll after its own start time -- which is the same hole from the other
            # side, and the reason arming alone would not have been enough.
            self.health.drafting_since = None

        if held:
            return  # the picks, their ledger and the hand picks stay exactly as they were

        # STAMP FIRST-SEEN from a LEDGER, not from the current slate. `update.picks` is
        # rebuilt from the payload every tick and always arrives unstamped, so the original
        # instant has to come from somewhere that outlives the slate.
        #
        # Keyed on player, and only on player. Keying on (pick_no, player_id) meant a
        # RENUMBERED pick -- same player, new number -- restamped to now, and the file then
        # claimed a pick that had been visible for minutes had just arrived. A player is
        # drafted once, so his id is the stable key. A CORRECTION (same number, different
        # player) is a genuinely new pick and still gets a fresh stamp, which is right.
        #
        # A ledger rather than a re-read of `session.picks` because an all-placeholder body
        # parses to zero picks and blanks the slate -- the behaviour documented thirty lines
        # above -- and rebuilding the map from an empty slate restamped the whole draft on the
        # next real body, manufacturing the exact bulk-reconciliation signature this field
        # exists to detect. Measured: 128 distinct instants collapsed to 28. It only grows.
        for p in update.picks:
            if p.player_id not in session.first_seen_by_player:
                session.first_seen_by_player[p.player_id] = now
        session.picks = [
            replace(p, first_seen=session.first_seen_by_player[p.player_id])
            for p in update.picks
        ]
        # Sync is authoritative: drop any hand-entered pick it now covers, and renumber the
        # rest to follow it. Without this, regaining sync after mirroring by hand
        # double-counts every player entered twice.
        self._reconcile_manual()

    def _apply_identity(self, identity: Identity) -> None:
        """Take the seat from one update, or keep the one the session has. Caller holds the lock.

        THE SEAT IS FROZEN ONCE THE DRAFT IS RUNNING, and this guard is the price of letting
        the live derivation win. ESPN re-reads `draftSettings.pickOrder` every poll, so a body
        that comes back reordered or short -- not empty, which falls to the pin, but WRONG --
        would move the seat mid-draft. Everything hangs off it: picks_until_me, my_next_pick,
        survival_horizon, slack_picks, and `my_entries`, which re-attributes the whole drafted
        roster and flips `recommend`'s need term. It would then silently revert on the next
        good body.

        What is frozen is the PLATFORM's seat and an operator's. A seat carried from the config
        pin is a stand-in for the platform's, and it freezing was the defect (review F3): the
        first poll that carries `draft_order` also carries `status: drafting`, found the pin
        "frozen", and the room's seat was ignored for the night and again after a restart. So:

        * a pin gives way to the first seat the platform derives;
        * an update that only has the pin, or nothing, never replaces a platform seat;
        * an explicit `--slot` given at THIS start (its identity says `override`, and it is the
          same number every poll) replaces whatever was restored, the draft running or not.
        """
        session = self.session
        drafting = session.draft_status == DRAFTING_STATUS
        keep = (
            drafting and session.slot is not None and (
                identity.slot is None
                or (session.slot_source in _FROZEN_SEAT_SOURCES
                    and identity.source != SOURCE_OVERRIDE)
            )
        )
        if keep and identity.source in (SOURCE_DRAFT_ORDER, SOURCE_PICK_ORDER) \
                and identity.slot != session.slot:
            log.error(
                "SEAT CHANGED MID-DRAFT: the platform now says %s but this draft is in "
                "progress and the seat is frozen at %s (%s). Ignoring the change. If the "
                "room really did move, restart the cockpit.",
                identity.slot, session.slot, session.slot_source,
            )
        session.user_id = identity.user_id
        session.roster_id = identity.roster_id
        if not keep:
            session.slot = identity.slot
            session.slot_source = identity.source
        if identity.seat_conflict:
            # Says WHICH ONE WON and names the seat that is really served after this update --
            # the frozen one when the update was ignored, not the one the update carried --
            # because an operator reading this log has to know whether the tool corrected
            # itself or is still serving the stale number.
            if session.slot_source == SOURCE_OVERRIDE:
                winner = "the pin is winning -- an explicit --slot outranks the platform"
            elif session.slot_source == SOURCE_CONFIG_PIN:
                winner = ("the config pin is carried because the platform's seat is not one "
                          "this league has")
            else:
                winner = "the platform is winning; the config pin is stale and should be corrected"
            log.error(
                "SEAT DRIFT: pinned slot %s but the platform says %s. Serving %s (%s) -- "
                "%s. Verify the draft room before trusting any timing number.",
                identity.pinned_slot, identity.derived_slot,
                session.slot, session.slot_source, winner,
            )

    def poll_once(self) -> bool:
        """One upstream refresh. Returns True on success. Never raises."""
        sync = self._sync
        if sync is None:
            return False
        try:
            with self._lock:
                # A draft id restored from a file is not asked for: the league is, so a file
                # from another draft cannot pin this one. The seat is re-read for the same
                # reason -- a new draft has not given it yet.
                verifying = self._unverified_draft_id is not None
                draft_id = None if verifying else self.session.draft_id
                want_meta = (
                    draft_id is None
                    or self.health.poll_count % 12 == 0  # ~once a minute
                    or self.session.slot is None
                )
                # Sleeper's draft_order is immutable once the draft opens, so that answer
                # sticks and the two requests behind it stop being made. ESPN ignores this --
                # its whole draft rides one response, so re-resolving costs nothing.
                # Not while an explicit --slot is in force: a seat restored from an earlier
                # start must still be replaced by it on the first update, and a locked poll
                # carries no identity at all.
                slot_locked = (
                    not verifying and self.session.slot_source == SOURCE_DRAFT_ORDER
                    and self._slot_override is None
                )

            update = sync.poll(draft_id, want_meta=want_meta, slot_locked=slot_locked)

            # Setting a session aside renames the state file, which only the save lock may do;
            # it is taken first, as `save` does, and only while a restored id awaits its answer.
            guard = self._save_lock if self._unverified_draft_id is not None else nullcontext()
            with guard, self._lock:
                if self._unverified_draft_id is not None:
                    self._settle_restored_draft(update)
                self._apply(update)
                self.health.last_success = time.time()
                self.health.last_error = None
                self.health.fail_streak = 0
                self.health.poll_count += 1
                self._invalidate()
            self.save()
            return True
        except Exception as exc:  # noqa: BLE001 -- a failed poll must never kill the cockpit
            with self._lock:
                self.health.last_error = f"{type(exc).__name__}: {exc}"
                self.health.fail_streak += 1
                self.health.poll_count += 1
            log.warning("poll failed (streak %d): %s", self.health.fail_streak,
                        self.health.last_error)
            return False

    def _run(self) -> None:
        while not self._stop.is_set():
            ok = self.poll_once()
            if ok:
                delay = self._poll_interval_s
            else:
                # jittered backoff, capped -- never abandon the draft
                delay = min(RETRY_MAX_S, RETRY_BASE_S * (2 ** min(self.health.fail_streak, 3)))
                delay *= 0.5 + random.random()
            self._stop.wait(delay)

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("poll loop already started")  # one loop, exactly one
        if self._sync is None:
            self._sync = build_sync(
                self.config, slot_override=self._slot_override,
                slot_fallback=self._slot_fallback, user_name=self._user_name,
            )
        self._thread = threading.Thread(target=self._run, name="audible-poll", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        if self._sync is not None:
            self._sync.close()
            self._sync = None

    # --- manual picks ------------------------------------------------------
    def _renumber_manual(self) -> list[Pick]:
        """Number manual picks contiguously after the last synced pick.

        Called after any change to either stream so the combined sequence never has a hole or
        a duplicate. Slot comes from the same snake math validated 180/180 against the real
        2025 draft, so a hand-entered pick lands on whichever team is genuinely on the clock.

        Returns the hand picks that no longer fit because the synced picks have pushed them
        past the last pick of the draft. They are not in `manual_picks` any more; what to do
        with them is the caller's -- `_reconcile_manual` records them, `mark_taken` does not
        (a pick that never fitted was never made).
        """
        teams, rounds = self.config.num_teams, self.session.rounds
        base = max((p.pick_no for p in self.session.picks), default=0)
        renumbered: list[Pick] = []
        dropped: list[Pick] = []
        for offset, pick in enumerate(self.session.manual_picks, start=1):
            number = base + offset
            slot = my_slot_on_clock(number, teams, rounds)
            if slot is None:
                # Past the end of the draft; there is no such pick to number. Everything after
                # it is past the end too.
                dropped = self.session.manual_picks[offset - 1:]
                break
            renumbered.append(Pick(
                pick_no=number, round=(number - 1) // teams + 1, draft_slot=slot,
                player_id=pick.player_id, source="manual",
            ))
        self.session.manual_picks = renumbered
        return dropped

    def manual_provenance(self) -> list[Pick]:
        """Hand-entered picks a later sync superseded, oldest first.

        Empty on a draft nobody typed into. Non-empty is the durable evidence that somebody
        was mirroring a feed that had stopped -- the thing green_hope's state file could not
        say, and the reason its post-mortem needed the pod log.
        """
        return list(self.session.manual_superseded)

    def _draft_is_due(self, now: float, status: str) -> bool:
        """Should a draft be under way by the wall clock, whatever the feed says?

        False once the platform reports the draft COMPLETE -- a finished draft is quiet on
        purpose and must not hold the anchor open forever. Every other status, including the
        `pre_draft` a dead ESPN body serves indefinitely, counts as due once the hour passes.
        """
        starts_at = self.config.draft_starts_at
        if starts_at is None or status == COMPLETE_STATUS:
            return False
        # BOUNDED, and the bound is not decoration. `status == COMPLETE_STATUS` alone was not
        # enough: a finished draft that flaps back to `pre_draft` even once re-arms the
        # anchor, and `espn_draft_status({})` returns `pre_draft` for any body missing
        # `draftDetail` -- so the same quiet feed this exists to catch would latch a permanent
        # alarm afterwards, persisted across every restart, with no way back. A configured
        # start time is also a PAST instant for the rest of the season.
        #
        # Six hours is far longer than any draft these leagues run (green_hope's 128 picks
        # took 35 minutes) and far shorter than the weeks the stale date then sits there.
        start = starts_at.timestamp()
        return start <= now < start + DRAFT_DUE_WINDOW_S

    def _reconcile_manual(self) -> None:
        """Sync is authoritative; supersede any manual pick it now covers.

        Cases, all real when mirroring a draft by hand and then regaining sync:

        * the same player arrives from sync: drop the manual duplicate;
        * sync disagrees about who took him: sync wins -- it is the platform's own record;
        * sync fills the hand pick's OWN NUMBER with another player and does not have him
          (review F4: p142 typed for pick 42, the truth was p042). Somebody who missed one pick
          while mirroring has every later hand pick one number early, and his player comes one
          number later, so the first contradiction keeps the pick and moves it behind the
          synced picks. A second one -- the sync fills the number it was moved to, in a later
          update, again with another player -- means the sync does not have him: he is taken
          out and goes to `manual_superseded`, and the clock and the board are the platform's.
          A mirror that missed TWO picks may lose a right hand pick for a poll or two until the
          sync brings him; that is accepted;
        * anything sync has not yet reached is kept and renumbered to follow it, so
          hand-entered picks made while the feed was down are not lost.
        """
        session = self.session
        by_number = {p.pick_no: p.player_id for p in session.picks}
        synced = set(by_number.values())
        counts = session.manual_contradictions
        kept, superseded = [], []
        for p in session.manual_picks:
            if p.player_id in synced:
                superseded.append(p)
                counts.pop(p.player_id, None)
                continue
            if p.pick_no in by_number:  # his own number, filled by somebody else
                counts[p.player_id] = counts.get(p.player_id, 0) + 1
                if counts[p.player_id] >= 2:
                    superseded.append(p)
                    counts.pop(p.player_id, None)
                    continue
            kept.append(p)
        session.manual_picks = kept
        # Past the last pick of the draft is not the same as never entered: record it.
        dropped = self._renumber_manual()
        for p in dropped:
            counts.pop(p.player_id, None)
        # Superseded, not deleted. The duplicate has to go; the fact that somebody typed it
        # in while the feed was dead is the only surviving evidence of the outage.
        already = {p.player_id for p in session.manual_superseded}
        session.manual_superseded.extend(
            p for p in [*superseded, *dropped] if p.player_id not in already
        )

    def mark_taken(self, player_id: str) -> bool:
        """Record a pick made by whoever is on the clock. Never touches any platform.

        This is a PICK, not a note that someone is unavailable: it is numbered, attributed,
        and it advances the clock, because that is what happened in the room.
        """
        with self._lock:
            if player_id in self.session.taken_ids():
                return False
            self.session.manual_picks.append(
                Pick(pick_no=0, round=0, draft_slot=0, player_id=player_id, source="manual")
            )
            self._renumber_manual()
            if not any(p.player_id == player_id for p in self.session.manual_picks):
                return False  # the draft is full; there is no pick left to record
            self._invalidate()
        self.save()
        return True

    def undo_taken(self, player_id: str | None = None) -> str | None:
        """Reverse a manual pick and roll the clock back. With no id, the most recent one."""
        with self._lock:
            manual = self.session.manual_picks
            if not manual:
                return None
            if player_id is None:
                player_id = manual[-1].player_id
            if not any(p.player_id == player_id for p in manual):
                return None
            self.session.manual_picks = [p for p in manual if p.player_id != player_id]
            self.session.manual_contradictions.pop(player_id, None)
            self._renumber_manual()
            self._invalidate()
        self.save()
        return player_id

    # --- the view ----------------------------------------------------------
    def _invalidate(self) -> None:
        """Bump the state version. Callers must already hold the lock."""
        self._state_version += 1
        self._view_cache = None

    def view(self) -> LiveView | None:
        """The computed decision surface, memoised until state actually changes.

        Keyed on a monotonic version rather than on collection sizes: mark A, undo, mark B
        leaves (len(picks), len(manual)) identical with different contents, so a size-based
        key is a collision waiting for the next refactor to stop invalidating explicitly.
        """
        if self.board is None:
            return None
        with self._lock:
            version = self._state_version
            cached = self._view_cache
            if cached is not None and cached[0] == version:
                return cached[1]
            picks = self.session.effective_picks()
            slot = self.session.slot  # may be None -- unresolved is a state, not slot 0
            rounds = self.session.rounds
        view = compute_view(self.board, picks, slot, self.config, rounds, top=self._top)
        with self._lock:
            self._view_cache = (version, view)
        return view
