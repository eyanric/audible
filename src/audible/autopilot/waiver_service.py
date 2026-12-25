# pyright: strict
"""The waiver SERVICE: one Discord card per league per week, Eric's taps, filing after Approve.

Pitch ``docs/pitches/waiver-claims.md`` (job 4b). A long-running process, one uvicorn worker:

* the PASS thread (every ``--every-minutes``, and once at start) gathers each league's inputs,
  posts or edits the week's card through Haven's relay, expires and reminds, and logs outcomes;
* the FILING thread takes approved cards from a queue, one at a time, and files their claims;
* ``POST /answer`` is the relay's callback for a tap. It is a plain ``def`` so FastAPI runs it in
  its threadpool, it never makes a network call, and it answers from the cached inputs and the
  card store alone.

What must never happen, and where it is prevented:

* a claim filed without Approve: only :meth:`WaiverService.answer` moves a card to ``approved``,
  and only :meth:`WaiverService.file_card` (fed from the queue) writes to ESPN;
* a claim with a drop or an add other than what Eric last saw: Approve needs the relay's
  ``selected`` to equal the Snapshot's drop, and filing files only the Snapshot's adds, in its
  order, under the Snapshot's drop;
* two different drops in one week: the claims book is re-read and checked before the first POST;
* a claim after the cutoff: checked in the callback, before filing and before every POST;
* a claim twice after a restart: every claim goes through the book (pending BEFORE its POST) and a
  key already in the book is never POSTed again.

Without ``--apply-claims`` nothing is ever written to ESPN: an approved card ends ``failed`` with
``Dry run: nothing filed``.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..adapters.espn import (
    EspnAdapter,
    EspnAuthError,
    EspnNewsClient,
    LeagueWeek,
    ProSchedule,
    Transaction,
    is_cancel_of,
)
from ..config import LeagueConfig, load_all_leagues
from ..draft.sync import espn_my_team_id
from .chain import CUTOFF_BEFORE_MS, ChainPlan
from .news_factor import load_depth_rows, load_id_rows
from .projection_history import ProjectionHistory
from .run import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_USAGE,
    LAST_SCORING_PERIOD,
    READ_ONLY_LEAGUES,
    READBACK_ATTEMPTS,
    READBACK_INTERVAL_S,
    Console,
    LineupOptions,
    Notified,
    RunState,
    iso_utc,
    load_schedule,
    read_stop,
    secrets_for,
    send_unsent,
)
from .waiver_card import (
    APPROVE,
    APPROVED,
    BODY_MAX,
    DENIED,
    DENY,
    EXPIRED,
    FAILED,
    FILED,
    FILING,
    OPEN,
    POSTING,
    REPLACED,
    CardRecord,
    CardStore,
    CardText,
    IllegalTransition,
    Snapshot,
    format_time,
    make_ref,
    render,
    snapshot_of,
)
from .waiver_inputs import (
    ChainInputs,
    DepthLoad,
    NewsFetch,
    WaiverReads,
    claim_week,
    counted_weeks,
    gather,
    is_writable_tier,
)
from .waiver_run import (
    BOOK_LOCK,
    STOP_CLAIMS_ADVICE,
    STOP_CLAIMS_FILE,
    ClaimBook,
    ClaimRecord,
    ClaimsFileError,
    post_claim_ids,
)
from .waivers import MIN_WAIVER_GAIN, STATUS_WAIVERS

DEFAULT_CALLBACK_URL = "http://audible-waivers.audible.svc.cluster.local/answer"
REMINDER_LEAD_MS = 6 * 60 * 60 * 1000
# The callback must answer within the relay's 10 s; waiting for a league lock longer than this
# would make it miss that, so a busy lock is "tap again".
LOCK_TIMEOUT_S = 2.0
RELAY_TIMEOUT_S = 10.0
# A claim ESPN still lists as PENDING this long after its process date is logged as it stands
# (ESPN lags; a decided status is worth waiting a pass or two for, an undecided one is not).
OUTCOME_GRACE_MS = 6 * 60 * 60 * 1000
DEPTH_TTL_MS = 6 * 60 * 60 * 1000
HISTORY_FILE = "projection-history.json"
STATUS_MAX = 200

# the relay's answers, as the service sees them
POSTED, DUPLICATE, REFUSED, RETRY = "posted", "duplicate", "refused", "retry"
EDITED, GONE = "edited", "gone"

# a card in one of these states is finished: no further card is posted that week
_LIVE = (POSTING, OPEN)


class ServiceAdapter(WaiverReads, Protocol):
    """What the service asks of an ESPN adapter; ``EspnAdapter`` satisfies it, and so does a
    test fake. The claim POST goes through ``post_claim_ids`` (the book's own path)."""

    @property
    def swid(self) -> str | None: ...

    def get_league_week(self, config: LeagueConfig) -> LeagueWeek: ...

    def get_pro_schedule(self, config: LeagueConfig) -> ProSchedule: ...

    def post_waiver_claim(
        self, config: LeagueConfig, team_id: int, week: int, add_id: int, drop_id: int
    ) -> httpx.Response: ...

    def close(self) -> None: ...


AdapterFactory = Callable[[LeagueConfig], ServiceAdapter]


# --- the relay ------------------------------------------------------------------------------


class Relay:
    """Haven's card relay: ``POST <prompt_url>`` and ``POST <prompt_url>/edit``.

    Sync httpx, called from the pass and filing threads only, never from ``/answer``.
    """

    def __init__(
        self,
        prompt_url: str,
        callback_url: str,
        transport: httpx.BaseTransport | None,
        scrub: Callable[[str], str],
    ) -> None:
        self.prompt_url = prompt_url
        self.edit_url = prompt_url.rstrip("/") + "/edit"
        self.callback_url = callback_url
        self._transport = transport
        self._scrub = scrub

    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._scrub(value)
        if isinstance(value, list):
            return [self._clean(v) for v in cast("list[Any]", value)]
        if isinstance(value, dict):
            return {k: self._clean(v) for k, v in cast("dict[str, Any]", value).items()}
        return value

    def _send(self, url: str, payload: dict[str, Any]) -> httpx.Response | None:
        try:
            with httpx.Client(transport=self._transport, timeout=RELAY_TIMEOUT_S) as client:
                return client.post(url, json=self._clean(payload))
        except Exception:  # a timeout, a refused connection: the caller retries next pass
            return None

    def post(self, payload: dict[str, Any]) -> str:
        """POSTED (a new message), DUPLICATE (the relay already has this ref), REFUSED (400),
        or RETRY (502, a timeout, any other 5xx or unreadable answer: post the same ref again)."""
        response = self._send(self.prompt_url, payload)
        if response is None:
            return RETRY
        if response.status_code == 400:
            return REFUSED
        if not 200 <= response.status_code < 300:
            return RETRY
        try:
            body: object = response.json()
        except ValueError:
            return RETRY
        if not isinstance(body, dict):
            return RETRY
        answer = cast("dict[str, Any]", body)
        if answer.get("event") == "message":
            return POSTED
        if answer.get("event") == "none" and answer.get("reason") == "duplicate":
            return DUPLICATE
        return RETRY

    def edit(
        self, ref: str, *, body: str | None = None, text: str | None = None, close: bool = False
    ) -> str:
        """EDITED (200), GONE (404: the relay forgot the card) or RETRY."""
        payload: dict[str, Any] = {"ref": ref, "callback": self.callback_url}
        if body is not None:
            payload["body"] = body[:BODY_MAX]
        if text is not None:
            payload["text"] = text
        if close:
            payload["close"] = True
        response = self._send(self.edit_url, payload)
        if response is None:
            return RETRY
        if 200 <= response.status_code < 300:
            return EDITED
        if response.status_code == 404:
            return GONE
        return RETRY


# --- the callback's wire shape ----------------------------------------------------------------


class Tap(BaseModel):
    """What the relay POSTs to the callback when Eric taps a select or a button."""

    model_config = ConfigDict(extra="allow")

    ref: str
    value: str
    kind: str
    selected: str | int | None = None
    user: Any = None
    at: Any = None


# --- the service ------------------------------------------------------------------------------


@dataclass(eq=False)
class _League:
    config: LeagueConfig
    # guards this league's card records and cached inputs; never held across a network call
    lock: threading.Lock = field(default_factory=threading.Lock)
    inputs: ChainInputs | None = None


class _DepthCache:
    """One depth-chart load serves the pass and the filing thread for a few hours: the data moves
    weekly and each load is a download."""

    def __init__(self, loader: DepthLoad, clock: Callable[[], int]) -> None:
        self._loader = loader
        self._clock = clock
        self._lock = threading.Lock()
        self._at: dict[int, int] = {}
        self._value: dict[int, Any] = {}

    def __call__(self, season: int) -> Any:
        with self._lock:
            now = self._clock()
            if season in self._value and now - self._at[season] < DEPTH_TTL_MS:
                return self._value[season]
            value = self._loader(season)  # raises: gather turns that into "no depth data"
            self._value[season] = value
            self._at[season] = now
            return value


def _default_depth(season: int) -> Any:
    return load_depth_rows(season, fresh=True), load_id_rows(fresh=True)


@dataclass(frozen=True, slots=True)
class ServiceOptions:
    leagues: tuple[str, ...]
    state_dir: Path = Path("autopilot-state")
    port: int = 8080
    apply_claims: bool = False
    every_minutes: int = 60


class WaiverService:
    """Everything the two threads and the callback share. Tests build one with fakes and drive
    :meth:`run_pass`, :meth:`answer` and :meth:`drain_filing` directly."""

    def __init__(
        self,
        configs: Iterable[LeagueConfig],
        state_dir: Path,
        *,
        apply_claims: bool,
        prompt_url: str,
        callback_url: str = DEFAULT_CALLBACK_URL,
        every_minutes: int = 60,
        clock: Callable[[], int] | None = None,
        adapter_factory: AdapterFactory | None = None,
        news: NewsFetch | None = None,
        depth: DepthLoad | None = None,
        espn_transport: httpx.BaseTransport | None = None,
        relay_transport: httpx.BaseTransport | None = None,
        notify_transport: httpx.BaseTransport | None = None,
        news_transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        lock_timeout: float = LOCK_TIMEOUT_S,
    ) -> None:
        cfgs = list(configs)
        self.state_dir = state_dir
        state_dir.mkdir(parents=True, exist_ok=True)
        self.apply_claims = apply_claims
        self.callback_url = callback_url
        self.every_minutes = every_minutes
        self.clock: Callable[[], int] = clock or (lambda: int(time.time() * 1000))
        self.sleep = sleep
        self.lock_timeout = lock_timeout
        self.espn_transport = espn_transport
        self.notify_transport = notify_transport
        self._factory: AdapterFactory = adapter_factory or (
            lambda c: cast("ServiceAdapter", EspnAdapter.for_league(c, transport=espn_transport))
        )
        self.console = Console(secrets_for(cfgs))
        self.relay = Relay(prompt_url, callback_url, relay_transport, self.console.scrub)
        self.store = CardStore.in_dir(state_dir)
        self.book = ClaimBook.load(state_dir / "claims.json")
        self.book.scrub = self.console.scrub
        self.notified = Notified.load(state_dir / "notified.json")
        self.notified_lock = threading.RLock()
        self._news_client = EspnNewsClient(transport=news_transport)
        self._news: NewsFetch = news or self._news_client.latest_news
        self._depth: DepthLoad = _DepthCache(depth or _default_depth, self.clock)
        self._leagues = {c.key: _League(c) for c in cfgs}
        self._pass_adapters: dict[str, ServiceAdapter] = {}
        self._file_adapters: dict[str, ServiceAdapter] = {}
        self._history_path = state_dir / HISTORY_FILE
        self._history = self._load_history()
        self._history_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._schedule_lock = threading.Lock()
        self._stop_lock = threading.Lock()
        self._force_edit: set[str] = set()  # pass thread only
        self.filing_queue: queue.Queue[str | None] = queue.Queue()
        self._halt = threading.Event()
        self._threads: list[threading.Thread] = []

    # -- plumbing ---------------------------------------------------------------------------
    @property
    def league_keys(self) -> tuple[str, ...]:
        return tuple(self._leagues)

    def _load_history(self) -> ProjectionHistory:
        try:
            return ProjectionHistory.load(self._history_path)
        except (OSError, ValueError):
            self.console.warn("projection history unreadable; starting empty")
            return ProjectionHistory()

    def _adapter(self, pool: dict[str, ServiceAdapter], config: LeagueConfig) -> ServiceAdapter:
        if config.key not in pool:
            pool[config.key] = self._factory(config)
        return pool[config.key]

    def _state(
        self, pool: dict[str, ServiceAdapter], now_ms: int, config: LeagueConfig
    ) -> RunState:
        """A RunState for *config*, for ``notify``, ``load_schedule`` and the console. Fresh each
        use, so its STOP line is read from disk at each use. It owns this thread's adapter pool,
        and ``configs`` names only this league so a schedule load never builds another's."""
        now = datetime.fromtimestamp(now_ms / 1000, UTC)
        state = RunState(
            options=LineupOptions(
                leagues=(config.key,), apply=False, state_dir=self.state_dir, now=now
            ),
            now=now,
            now_ms=now_ms,
            configs=[config],
            console=self.console,
            notified=self.notified,
            stop_line=read_stop(self.state_dir) or read_stop(self.state_dir, STOP_CLAIMS_FILE),
            transport=self.espn_transport,
            notify_transport=self.notify_transport,
            news=self._news_client,
            sleep=self.sleep,
        )
        state.adapters = cast("dict[str, EspnAdapter]", pool)
        return state

    def _notify(
        self, state: RunState, config: LeagueConfig, summary: str, lines: list[str], bucket: str
    ) -> None:
        """Every notice goes through one lock: Notified's set is not thread-safe and its temp
        file is named for the process, not the thread."""
        with self.notified_lock:
            state.notify(config, summary, lines, bucket)

    def _schedule(
        self, pool: dict[str, ServiceAdapter], state: RunState, config: LeagueConfig
    ) -> ProSchedule | None:
        self._adapter(pool, config)  # load_schedule finds it in the state's pool
        with self._schedule_lock, self.notified_lock:  # load_schedule may notice a 401
            return load_schedule(state, config.season)

    def _log(self, kind: str, now_ms: int, **fields: Any) -> None:
        row = json.dumps(
            {"kind": kind, "time": iso_utc(now_ms), **fields}, sort_keys=True, default=str
        )
        directory = self.state_dir / "log"
        stamp = datetime.fromtimestamp(now_ms / 1000, UTC).strftime("%Y-%m-%d")
        with self._log_lock:
            directory.mkdir(parents=True, exist_ok=True)
            with (directory / f"{stamp}.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(self.console.scrub(row) + "\n")

    def _fresh_book(self) -> ClaimBook:
        """The claims book as the file has it now: ClaimBook's own lookups read memory."""
        with BOOK_LOCK:
            self.book.records[:] = ClaimBook.load(self.book.path).records
        return self.book

    def _stop_claims(self, state: RunState, config: LeagueConfig, cause: str, now_ms: int) -> None:
        """Write STOP-CLAIMS (first cause first) and tell Eric. Stops claims only."""
        first = f"{iso_utc(now_ms)} {config.key} {cause}"
        path = self.state_dir / STOP_CLAIMS_FILE
        with self._stop_lock:
            existing = path.read_text(encoding="utf-8") if path.exists() else None
            text = (
                f"{first}\n{STOP_CLAIMS_ADVICE}\n" if existing is None else f"{existing}{first}\n"
            )
            tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
        self._log("waiver-card", now_ms, event="stop-claims", league=config.key, cause=cause)
        self._notify(
            state, config, f"claim writes stopped: {first}", [STOP_CLAIMS_ADVICE],
            state.week_bucket(None),
        )

    def _stopped(self) -> str | None:
        return read_stop(self.state_dir) or read_stop(self.state_dir, STOP_CLAIMS_FILE)

    # -- chain numbers for the log ------------------------------------------------------------
    @staticmethod
    def _numbers(plan: ChainPlan) -> dict[str, Any]:
        return {
            "drop": plan.drop.player_id if plan.drop else None,
            "drop_score": plan.drop.score if plan.drop else None,
            "land_chance": plan.land_chance,
            "cutoff_ms": plan.cutoff_ms,
            "links": [
                {
                    "add": k.add_id, "name": k.name, "score": k.score, "gain": k.gain,
                    "factor": k.factor, "gone_chance": k.gone_chance, "cutoff_ms": k.cutoff_ms,
                }
                for k in plan.links
            ],
        }

    # === the pass thread ======================================================================

    def run_pass(self) -> None:
        """One pass over every league. Each league is its own try: one failing never skips the
        next, and the outcome log runs whatever the card work did."""
        now_ms = self.clock()
        # before any read, early return or STOP check: what the relay refused goes out first
        with self.notified_lock:
            send_unsent(self.notified, self.console, self.notify_transport, now_ms)
        for league in self._leagues.values():
            config = league.config
            for step in (self._cards, self._outcomes):
                try:
                    step(league, now_ms)
                except EspnAuthError:
                    state = self._state(self._pass_adapters, now_ms, config)
                    self._notify(
                        state, config, f"ESPN 401 for {config.key}: renew cookies", [],
                        state.week_bucket(None),
                    )
                except Exception as exc:
                    self.console.warn(traceback.format_exc())
                    state = self._state(self._pass_adapters, now_ms, config)
                    self._notify(
                        state, config, f"error {type(exc).__name__}", [], state.week_bucket(None)
                    )

    def _cards(self, league: _League, now_ms: int) -> None:
        config = league.config
        state = self._state(self._pass_adapters, now_ms, config)
        if self._stopped_lineup():
            self.console.say(f"{config.key}: STOP present; no waiver card work")
            return
        adapter = self._adapter(self._pass_adapters, config)
        league_week = adapter.get_league_week(config)
        team_id = espn_my_team_id(list(league_week.teams), adapter.swid)
        if team_id is None:
            self._notify(
                state, config, f"no team for this cookie in {config.key}", [],
                state.week_bucket(None),
            )
            return
        schedule = self._schedule(self._pass_adapters, state, config)
        if schedule is None:
            return
        kickoffs = schedule.week_kickoffs(league_week.scoring_period)
        week = claim_week(league_week, kickoffs, now_ms)
        if week is None:
            if league_week.scoring_period > LAST_SCORING_PERIOD:
                self.console.say(
                    f"{config.key}: the season is over (scoring period "
                    f"{league_week.scoring_period}); no waiver cards"
                )
                # a card for the last week that nobody answered must still be closed: it is the
                # only pass that will ever see its cutoff, and its buttons would stay live
                self._expire_stale(league, state, now_ms)
            else:
                self.console.say(f"{config.key}: week {league_week.scoring_period} is under way")
            return
        bucket = state.week_bucket(week)
        self._expire_stale(league, state, now_ms)
        weeks, tier = counted_weeks(None, league_week, team_id, week)
        if config.key in READ_ONLY_LEAGUES or not is_writable_tier(tier):
            self._notify(
                state, config, f"waiver cards: read-only this period (matchup tier {tier!r})",
                [], bucket,
            )
            return
        rec = self.store.current(config.key, week)
        if rec is not None and rec.state not in (*_LIVE, REPLACED):
            return  # denied, approved, filing, filed, failed or expired: no more cards this week
        if rec is not None and rec.state == OPEN:
            self._remind(state, config, rec, now_ms)

        excluded = frozenset(r.add for r in self._fresh_book().this_week(config.key, week))
        inputs = gather(
            adapter=adapter, config=config, league_week=league_week, team_id=team_id, week=week,
            weeks=weeks, tier=tier, kickoffs=kickoffs, now_ms=now_ms, news=self._news,
            depth=self._depth, history=self._history, excluded=excluded,
            unknown_kickoffs=schedule.unknown_teams(league_week.scoring_period),
        )
        self._save_history()

        with league.lock:
            league.inputs = inputs
            rec = self.store.current(config.key, week)
            if rec is not None and rec.state not in (*_LIVE, REPLACED):
                return
            live = rec is not None and rec.state in _LIVE
            saved_drop = rec.drop_id if rec is not None and live else None
            try:
                plan: ChainPlan | None = inputs.build(drop_id=saved_drop)
            except ValueError:
                plan = None
        if plan is None:
            assert rec is not None
            self._close_bad_drop(league, state, rec, now_ms)
            return
        previous = rec.snapshot if rec is not None and live else None
        text = render(plan, inputs, league_name=config.name, previous=previous)
        if plan.links and plan.cutoff_ms is not None and plan.cutoff_ms <= now_ms:
            # The deadline on this card would be in the past: post, repost, edit and replace
            # nothing. An open card stays as it is and expires on its own cutoff.
            self._past_cutoff(state, config, plan, week, now_ms)
            return
        if text is None:
            reason = "no-links" if not plan.links else "no-waiver-date"
            self._log("waiver-card", now_ms, event="no-card", league=config.key, week=week,
                      reason=reason, **self._numbers(plan))
            return
        if rec is None or rec.state == REPLACED:
            self._new_card(league, state, plan, text, week, now_ms)
        elif rec.state == POSTING:
            self._post(league, state, rec, plan, text, now_ms)
        else:
            self._update_open(league, state, inputs, rec, plan, text, now_ms)

    def _past_cutoff(
        self, state: RunState, config: LeagueConfig, plan: ChainPlan, week: int, now_ms: int
    ) -> None:
        """No card: the plan's earliest cutoff has passed. When EVERY link's own cutoff has
        passed and the store has no record for this league and week, tell Eric once (the text is
        the same on every pass, so ``Notified`` sends it once). While some link is still open,
        only log: a later pass posts the card once the passed add has left the waiver pool."""
        self._log("waiver-card", now_ms, event="no-card", league=config.key, week=week,
                  reason="past-cutoff", **self._numbers(plan))
        all_passed = all(k.cutoff_ms is not None and k.cutoff_ms <= now_ms for k in plan.links)
        if all_passed and not self.store.records(config.key, week):
            self._notify(
                state, config, f"waiver claim window missed, week {week}", [],
                state.week_bucket(week),
            )

    def _stopped_lineup(self) -> bool:
        return read_stop(self.state_dir) is not None

    def _save_history(self) -> None:
        with self._history_lock:
            try:
                self._history.save(self._history_path)
            except OSError:
                self.console.warn("projection history could not be saved")

    # -- cards: new, post, edit, replace, close -----------------------------------------------
    def _new_card(
        self, league: _League, state: RunState, plan: ChainPlan, text: CardText, week: int,
        now_ms: int,
    ) -> None:
        key = league.config.key
        snap = snapshot_of(plan)
        assert snap is not None  # render returned a card, so there is a drop and links
        with league.lock:
            cur = self.store.current(key, week)
            if cur is not None and cur.state != REPLACED:
                return
            seq = self.store.next_seq(key, week)
            rec = self.store.create(key, week, make_ref(key, week, seq, now_ms), seq, snap)
        self._post(league, state, rec, plan, text, now_ms)

    def _post(
        self, league: _League, state: RunState, rec: CardRecord, plan: ChainPlan, text: CardText,
        now_ms: int,
    ) -> None:
        """POST *rec*'s card (its ref is already on disk as ``posting``)."""
        config = league.config
        result = self.relay.post(text.to_prompt(ref=rec.ref, callback=self.callback_url))
        self._log("waiver-card", now_ms, event="post", result=result, league=config.key,
                  week=rec.week, ref=rec.ref, **self._numbers(plan))
        if result == REFUSED:
            with league.lock:
                self._move(rec.ref, FAILED, "Not posted: the relay refused the card")
            self._notify(
                state, config, f"waiver card refused by the relay, week {rec.week}", [],
                state.week_bucket(rec.week),
            )
            return
        if result not in (POSTED, DUPLICATE):
            return  # stays posting: the next pass posts the same ref again
        new_snap = snapshot_of(plan)
        with league.lock:
            cur = self.store.get(rec.ref)
            if cur is None:
                return
            if cur.state == POSTING:
                cur = self.store.transition(rec.ref, OPEN, posted_ms=now_ms)
            # A fresh message shows THIS body; a duplicate keeps the one the first POST showed.
            # A tap that changed the drop since wins (the callback already set its Snapshot).
            if (
                result == POSTED and new_snap is not None and cur.state == OPEN
                and plan.drop is not None and cur.drop_id == plan.drop.player_id
                and cur.snapshot != new_snap
            ):
                self.store.set_shown(rec.ref, new_snap)

    def _move(self, ref: str, state: str, text: str, **fields: Any) -> CardRecord | None:
        """Transition if the card's life allows it; None when it already moved on."""
        try:
            return self.store.transition(ref, state, status_text=text[:STATUS_MAX], **fields)
        except (IllegalTransition, KeyError):
            return None

    def _update_open(
        self, league: _League, state: RunState, inputs: ChainInputs, rec: CardRecord,
        plan: ChainPlan, text: CardText, now_ms: int,
    ) -> None:
        new_snap = snapshot_of(plan)
        if new_snap is None or plan.drop is None:
            return
        if self._should_replace(rec.snapshot, plan, inputs):
            self._replace(league, state, rec, plan, text, now_ms)
            return
        if new_snap == rec.snapshot and rec.ref not in self._force_edit:
            return
        result = self.relay.edit(rec.ref, body=text.body)
        self._log("waiver-card", now_ms, event="edit", result=result, league=league.config.key,
                  week=rec.week, ref=rec.ref, **self._numbers(plan))
        if result == GONE:
            self._repost_after_404(league, state, rec, plan, text, now_ms)
            return
        if result != EDITED:
            return  # the old Snapshot stays: it is what Eric was last shown
        with league.lock:
            cur = self.store.get(rec.ref)
            if cur is not None and cur.state == OPEN and cur.drop_id == plan.drop.player_id:
                self.store.set_shown(rec.ref, new_snap)
                self._force_edit.discard(rec.ref)
            else:
                # a tap re-pointed the drop while the edit was in flight: its body may have been
                # overwritten by ours, so the next pass shows the card again
                self._force_edit.add(rec.ref)

    @staticmethod
    def _should_replace(old: Snapshot | None, plan: ChainPlan, inputs: ChainInputs) -> bool:
        """A new card only when a link left the waiver pool or another add is now first."""
        if old is None or not old.links or not plan.links:
            return False
        pool = {fa.player_id for fa in inputs.free_agents if fa.status == STATUS_WAIVERS}
        if any(k.add_id not in pool for k in old.links):
            return True
        return plan.links[0].add_id != old.links[0].add_id

    def _replace(
        self, league: _League, state: RunState, rec: CardRecord, plan: ChainPlan, text: CardText,
        now_ms: int,
    ) -> None:
        status = "Replaced by a newer card"
        result = self.relay.edit(rec.ref, text=status, close=True)
        self._log("waiver-card", now_ms, event="replace", result=result, league=league.config.key,
                  week=rec.week, ref=rec.ref)
        if result == RETRY:
            return
        self._supersede(league, state, rec, plan, text, now_ms, status)

    def _repost_after_404(
        self, league: _League, state: RunState, rec: CardRecord, plan: ChainPlan, text: CardText,
        now_ms: int,
    ) -> None:
        # the relay's pod was replaced and forgot the card (its prompts live on an emptyDir)
        self._supersede(league, state, rec, plan, text, now_ms, "The relay forgot this card")

    def _supersede(
        self, league: _League, state: RunState, rec: CardRecord, plan: ChainPlan, text: CardText,
        now_ms: int, status: str,
    ) -> None:
        """Old record open -> replaced, then a new record (new ref) with this plan's Snapshot.
        The new card is built from the plan whose drop is the old record's saved drop."""
        key = league.config.key
        snap = snapshot_of(plan)
        assert snap is not None
        with league.lock:
            if self._move(rec.ref, REPLACED, status) is None:
                return  # approved, denied or expired meanwhile: leave it alone
            self._force_edit.discard(rec.ref)
            seq = self.store.next_seq(key, rec.week)
            new = self.store.create(key, rec.week, make_ref(key, rec.week, seq, now_ms), seq, snap)
        self._post(league, state, new, plan, text, now_ms)

    def _close_bad_drop(
        self, league: _League, state: RunState, rec: CardRecord, now_ms: int
    ) -> None:
        config = league.config
        name = rec.snapshot.drop_name if rec.snapshot is not None else str(rec.drop_id)
        text = f"Not filed: {name} can't be dropped now"
        if rec.state == OPEN and self.relay.edit(rec.ref, text=text, close=True) == RETRY:
            return
        with league.lock:
            moved = self._move(rec.ref, FAILED, text)
        if moved is not None:
            self._log("waiver-card", now_ms, event="bad-drop", league=config.key, week=rec.week,
                      ref=rec.ref, drop=rec.drop_id)
            self._notify(state, config, text, [], state.week_bucket(rec.week))

    def _expire_stale(self, league: _League, state: RunState, now_ms: int) -> None:
        for rec in self.store.records(league.config.key):
            if rec.state not in _LIVE:
                continue
            cutoff = rec.snapshot.cutoff_ms if rec.snapshot is not None else None
            if cutoff is None or now_ms < cutoff:
                continue
            text = f"Not filed: no answer by {format_time(cutoff)}"
            # a card still `posting` was never confirmed by the relay: nothing to close there
            if rec.state == OPEN and self.relay.edit(rec.ref, text=text, close=True) == RETRY:
                continue  # the callback and the filing guard already refuse it; close next pass
            with league.lock:
                moved = self._move(rec.ref, EXPIRED, text)
            if moved is not None:
                self._log("waiver-card", now_ms, event="expired", league=league.config.key,
                          week=rec.week, ref=rec.ref)

    def _remind(
        self, state: RunState, config: LeagueConfig, rec: CardRecord, now_ms: int
    ) -> None:
        cutoff = rec.snapshot.cutoff_ms if rec.snapshot is not None else None
        if cutoff is None or not cutoff - REMINDER_LEAD_MS <= now_ms < cutoff:
            return
        self._notify(
            state, config, f"Waiver card waiting: {config.name}, decide by {format_time(cutoff)}",
            [f"card {rec.ref}"], state.week_bucket(rec.week),
        )

    # === the callback =========================================================================

    def answer(self, tap: Tap) -> dict[str, Any]:
        """The relay's callback for one tap. No network call, ever: the card store, the cached
        inputs and the claims-free local state are all it reads."""
        rec = self.store.get(tap.ref)
        league = self._leagues.get(rec.league) if rec is not None else None
        if rec is None or league is None:
            return {"text": "Closed: this card is no longer tracked"}
        if not league.lock.acquire(timeout=self.lock_timeout):
            return {"text": "Not saved: busy, tap again"}
        try:
            out = self._answer_locked(league, tap)
        finally:
            league.lock.release()
        out["text"] = self.console.scrub(str(out["text"]))[:STATUS_MAX]
        if "body" in out:
            out["body"] = self.console.scrub(str(out["body"]))[:BODY_MAX]
        return out

    def _tap_log(self, now_ms: int, tap: Tap, rec: CardRecord, result: str, **extra: Any) -> None:
        self._log("waiver-card", now_ms, event="tap", ref=rec.ref, league=rec.league,
                  week=rec.week, tap_kind=tap.kind, value=tap.value, selected=tap.selected,
                  user=tap.user, result=result, **extra)

    def _answer_locked(self, league: _League, tap: Tap) -> dict[str, Any]:
        now = self.clock()
        rec = self.store.get(tap.ref)
        if rec is None or rec.state not in _LIVE:
            text = f"Closed: {rec.status_text or rec.state}" if rec is not None else "Closed"
            if rec is not None:
                self._tap_log(now, tap, rec, "closed")
            return {"text": text}
        if rec.state == POSTING:
            rec = self.store.transition(rec.ref, OPEN, posted_ms=now)  # the relay did post it
        snap = rec.snapshot
        cutoff = snap.cutoff_ms if snap is not None else None
        if cutoff is not None and now >= cutoff:
            self._move(rec.ref, EXPIRED, "Not filed: past the cutoff", answered_ms=now)
            self._tap_log(now, tap, rec, "past-cutoff")
            return {"text": "Not filed: past the cutoff"}
        if tap.kind == "select":
            return self._answer_select(league, tap, rec, now)
        if tap.value == DENY:
            self.store.transition(
                rec.ref, DENIED, answered_ms=now, status_text="Denied: nothing filed"
            )
            self._tap_log(now, tap, rec, "denied")
            return {"text": "Denied: nothing filed"}
        if tap.value == APPROVE:
            return self._answer_approve(tap, rec, now)
        return {"text": "Not saved: unknown button"}

    def _answer_select(
        self, league: _League, tap: Tap, rec: CardRecord, now: int
    ) -> dict[str, Any]:
        inputs = league.inputs
        if inputs is None or inputs.week != rec.week:
            return {"text": "Not saved: try again in a minute"}
        try:
            drop_id = int(tap.value)
        except ValueError:
            return {"text": "Not saved: not a player"}
        names = {e.player_id: e.name for e in inputs.roster}
        name = names.get(drop_id, tap.value)
        try:
            plan = inputs.build(drop_id=drop_id)
        except ValueError:
            self._tap_log(now, tap, rec, "not-droppable")
            return {"text": f"Not saved: {name} can't be dropped"}
        config = league.config
        card = render(plan, inputs, league_name=config.name, previous=rec.snapshot)
        if card is not None:
            snap = snapshot_of(plan)
            assert snap is not None
            if plan.cutoff_ms is not None and now >= plan.cutoff_ms:
                return {"text": f"Not saved: a claim for {name} is past its cutoff"}
            self.store.set_shown(rec.ref, snap)
            self._tap_log(now, tap, rec, "drop-set", **self._numbers(plan))
            return {"text": f"Drop set to {name}", "keep": True, "body": card.body}
        if plan.links:  # a chain exists but a link has no waiver date: no card can be shown
            return {"text": f"Not saved: no waiver date for the adds with {name}"}
        # An empty chain: the card stays, with a body saying so. The Snapshot has no links and
        # keeps the previous earliest cutoff, so expiry, the cutoff check and a restart still work.
        previous = rec.snapshot.cutoff_ms if rec.snapshot is not None else None
        self.store.set_shown(rec.ref, Snapshot(drop_id, name, (), previous))
        body = f"No claim clears {MIN_WAIVER_GAIN / 100:.1f} pts with {name}. Pick another drop."
        self._tap_log(now, tap, rec, "drop-set-empty", **self._numbers(plan))
        return {"text": f"Drop set to {name}", "keep": True, "body": body}

    def _answer_approve(self, tap: Tap, rec: CardRecord, now: int) -> dict[str, Any]:
        snap = rec.snapshot
        if snap is None:
            return {"text": "Not saved: nothing was shown"}
        if tap.selected is None or str(tap.selected) != str(snap.drop_id):
            self._tap_log(now, tap, rec, "drop-changed")
            return {"text": "Not saved: drop changed, pick it again"}
        if not snap.links:
            self._tap_log(now, tap, rec, "empty-chain")
            return {"text": f"Not saved: no claim with {snap.drop_name}"}
        text = (
            "Approved: filing" if self.apply_claims
            else "Approved (dry run): nothing will be filed"
        )
        self.store.transition(rec.ref, APPROVED, answered_ms=now, status_text=text)
        self._tap_log(now, tap, rec, "approved", drop=snap.drop_id,
                      adds=[k.add_id for k in snap.links])
        self.filing_queue.put(rec.ref)
        return {"text": text}

    # === the filing thread ====================================================================

    def requeue_unfinished(self) -> int:
        """At start: every card left ``approved`` or ``filing`` goes back on the queue."""
        n = 0
        for key in self._leagues:
            for rec in self.store.records(key):
                if rec.state in (APPROVED, FILING):
                    self.filing_queue.put(rec.ref)
                    n += 1
        return n

    def drain_filing(self) -> None:
        """Run every queued card now, in this thread (tests; the real service uses a thread)."""
        while True:
            try:
                ref = self.filing_queue.get_nowait()
            except queue.Empty:
                return
            if ref is not None:
                self.file_card(ref)

    def file_card(self, ref: str) -> None:
        rec = self.store.get(ref)
        league = self._leagues.get(rec.league) if rec is not None else None
        if rec is None or league is None:
            return
        with league.lock:
            rec = self.store.get(ref)
            if rec is None:
                return
            if rec.state == APPROVED:
                rec = self.store.transition(ref, FILING)
            elif rec.state != FILING:
                return  # a duplicate queue entry: this card is already done
        now = self.clock()
        wrote = [False]
        state = self._state(self._file_adapters, now, league.config)
        try:
            final, text, ids = self._file(league, state, rec, wrote)
        except Exception as exc:
            self.console.warn(traceback.format_exc())
            final, text, ids = FAILED, f"Not filed: {type(exc).__name__}", None
            if wrote[0]:
                # a claim may have left: we no longer know what ESPN holds
                self._stop_claims(
                    state, league.config, f"{type(exc).__name__} while filing", self.clock()
                )
        fields: dict[str, Any] = {} if ids is None else {"filed_ids": ids}
        with league.lock:
            self._move(ref, final, text, **fields)
        self._log("waiver-card", self.clock(), event="filing-done", league=league.config.key,
                  week=rec.week, ref=ref, state=final, text=text, claims=ids or [])
        self.relay.edit(ref, text=text[:STATUS_MAX], close=True)
        if final == FILED:
            self._notify(
                state, league.config, text, ["cancel in the ESPN app before waivers run"],
                state.week_bucket(rec.week),
            )
        elif not text.startswith("Dry run"):
            self._notify(state, league.config, text, [], state.week_bucket(rec.week))

    @staticmethod
    def _cutoff_open(cutoff_ms: int | None, now_ms: int) -> bool:
        """May a claim still be filed? A missing cutoff is never open."""
        return cutoff_ms is not None and now_ms < cutoff_ms

    @staticmethod
    def _other_drop(book: ClaimBook, league: str, week: int, drop: int) -> bool:
        return any(d != drop for d in book.drops_this_week(league, week))

    def _file(
        self, league: _League, state: RunState, rec: CardRecord, wrote: list[bool]
    ) -> tuple[str, str, list[str] | None]:
        """(final state, status text, filed claim ids). Files only what the approved Snapshot
        names, in its order, under its drop."""
        config = league.config
        key = config.key
        snap = rec.snapshot
        week = rec.week
        if snap is None or not snap.links:
            return FAILED, "Not filed: no claims on the card", None
        drop = snap.drop_id
        now = self.clock()
        chain = self._numbers_of(snap)
        if not self.apply_claims:
            self._log("waiver-card", now, event="would file", league=key, week=week, ref=rec.ref,
                      drop=drop, drop_name=snap.drop_name, links=chain)
            return FAILED, "Dry run: nothing filed", None
        if not self._cutoff_open(snap.cutoff_ms, now):
            return FAILED, self._past_cutoff_text(key, week), None
        stopped = self._stopped()
        if stopped is not None:
            return FAILED, "Not filed: writes are stopped", None
        if key in READ_ONLY_LEAGUES:
            return FAILED, "Not filed: this league is read-only", None

        adapter = self._adapter(self._file_adapters, config)
        league_week = adapter.get_league_week(config)
        team_id = espn_my_team_id(list(league_week.teams), adapter.swid)
        if team_id is None:
            return FAILED, "Not filed: no team for this cookie", None
        schedule = self._schedule(self._file_adapters, state, config)
        if schedule is None:
            return FAILED, "Not filed: no NFL schedule", None
        kickoffs = schedule.week_kickoffs(league_week.scoring_period)
        if claim_week(league_week, kickoffs, now) != week:
            if league_week.scoring_period > LAST_SCORING_PERIOD:
                return FAILED, "Not filed: the season is over", None
            return FAILED, f"Not filed: week {week} is under way", None
        weeks, tier = counted_weeks(None, league_week, team_id, week)
        if not is_writable_tier(tier):
            return FAILED, "Not filed: read-only this period", None

        try:
            book = self._fresh_book()
        except ClaimsFileError:
            self._stop_claims(state, config, "claims.json is unreadable", now)
            return FAILED, "Not filed: claims.json is unreadable", None
        if self._other_drop(book, key, week, drop):
            self._stop_claims(state, config, "another drop already has a claim this week", now)
            return FAILED, "Not filed: another drop already has a claim this week", None
        if book.pending_without_id(key, week):
            self._stop_claims(state, config, "a claim is pending without an id", now)
            return FAILED, "Not filed: a claim is unconfirmed (check the ESPN app)", None

        # fresh reads and a rebuild with the approved drop; this thread's history copy is never
        # saved (only the pass thread saves it), so the two cannot overwrite each other
        try:
            history = ProjectionHistory.load(self._history_path)
        except (OSError, ValueError):
            history = ProjectionHistory()
        inputs = gather(
            adapter=adapter, config=config, league_week=league_week, team_id=team_id, week=week,
            weeks=weeks, tier=tier, kickoffs=kickoffs, now_ms=now, news=self._news,
            depth=self._depth, history=history,
            unknown_kickoffs=schedule.unknown_teams(league_week.scoring_period),
        )
        wanted = {k.add_id for k in snap.links}
        # Only the card's own adds compete, and no team is "ahead", so every gone chance is 0 and
        # the chance one lands is 1.0 here: the depth rule (stop at LAND_TARGET after MIN_LINKS)
        # would cut every approved add after the second. It is off for filing. What stays is the
        # bar itself and CHAIN_MAX (a card never shows more than that).
        narrowed = replace(
            inputs,
            teams_ahead=(),
            excluded=frozenset(fa.player_id for fa in inputs.free_agents) - wanted,
        )
        try:
            plan = narrowed.build(drop_id=drop, depth_rule=False)
        except ValueError:
            return FAILED, f"Not filed: {snap.drop_name} can't be dropped now", None
        still_ok = {k.add_id for k in plan.links}

        ids: list[str] = []
        names: list[str] = []
        skipped: list[str] = []
        cause: str | None = None
        halted = False  # STOP appeared while the chain was being filed
        for link in snap.links:
            held = next((r for r in book.this_week(key, week) if r.add == link.add_id), None)
            if held is not None:
                # already in the book: never POSTed again; it counts if ESPN gave it an id
                if held.id is not None:
                    ids.append(str(held.id))
                    names.append(link.name)
                continue
            if link.add_id not in still_ok:
                skipped.append(f"{link.name}: no longer on waivers or under the bar")
                continue
            if not self._cutoff_open(link.cutoff_ms, self.clock()):
                skipped.append(f"{link.name}: past its cutoff")
                break  # the rest are not filed either
            # STOP or STOP-CLAIMS may have been written since the check above (a POST and its
            # book write take time, and another process writes them): nothing more is added to
            # the book or sent once either exists.
            if self._stopped() is not None:
                halted = True
                break
            claim = book.add_pending_link(
                key, week, link.add_id, link.name, drop, snap.drop_name, link.gain,
                iso_utc(self.clock()) or "",
            )
            wrote[0] = True
            cause = post_claim_ids(
                book, cast("EspnAdapter", adapter), config, team_id, week, claim
            )
            if cause is not None:
                break
            ids.append(str(claim.id))
            names.append(link.name)
            self.store.update(rec.ref, filed_ids=ids)
            self._log("waiver-card", self.clock(), event="filed-claim", league=key, week=week,
                      ref=rec.ref, add=link.add_id, drop=drop, claim_id=claim.id,
                      gain=link.gain)
        if cause is not None:
            self._stop_claims(state, config, cause, self.clock())
            return FAILED, f"Stopped: {cause} (check the ESPN app)", ids
        if not ids:
            if halted:
                return FAILED, "Not filed: writes are stopped", None
            reason = "; ".join(skipped) or "nothing left to file"
            return FAILED, f"Not filed: {reason}", None
        problem = self._read_back(adapter, config, week, team_id, ids, snap, book)
        if problem is not None:
            self._stop_claims(state, config, problem, self.clock())
            return FAILED, f"Stopped: {problem} (check the ESPN app)", ids
        if halted:
            # the reason comes first: the card's text is cut at STATUS_MAX characters
            text = (
                f"Filed {len(ids)} of {len(snap.links)} claims (pending); the rest not filed: "
                f"writes are stopped: {', '.join(names)}; drop {snap.drop_name}"
            )
            return FILED, text, ids
        text = f"Filed {len(ids)} claims (pending): {', '.join(names)}; drop {snap.drop_name}"
        return FILED, text, ids

    @staticmethod
    def _numbers_of(snap: Snapshot) -> list[dict[str, Any]]:
        return [
            {"add": k.add_id, "name": k.name, "gain": k.gain, "cutoff_ms": k.cutoff_ms}
            for k in snap.links
        ]

    def _past_cutoff_text(self, key: str, week: int) -> str:
        try:
            filed = [r for r in self._fresh_book().this_week(key, week) if r.id is not None]
        except ClaimsFileError:
            filed = []
        if filed:
            return f"Not filed: past the cutoff ({len(filed)} claims already filed: check ESPN)"
        return "Not filed: past the cutoff"

    def _read_back(
        self,
        adapter: ServiceAdapter,
        config: LeagueConfig,
        week: int,
        team_id: int,
        ids: list[str],
        snap: Snapshot,
        book: ClaimBook,
    ) -> str | None:
        """None when every filed claim is listed as ours; else why not.

        By id: a stale PENDING claim of another id proves nothing. Each id must be PENDING, type
        WAIVER, with an ADD of its add and a DROP of the card's drop, and nothing may be a cancel
        of it. Reads are spaced like the lineup's read-back; a transaction ESPN has not listed
        yet is not a failure until the attempts are used up."""
        by_id: dict[str, ClaimRecord] = {
            str(r.id): r for r in book.this_week(config.key, week) if r.id is not None
        }
        last = "no read"
        for _ in range(READBACK_ATTEMPTS):
            self.sleep(READBACK_INTERVAL_S)
            try:
                txs = adapter.get_transactions(config, week)
            except Exception as exc:
                last = f"{type(exc).__name__} reading the claims back"
                continue
            problems = [
                p for i in ids
                if (p := self._claim_problem(txs, i, by_id.get(i), snap.drop_id, team_id))
            ]
            if not problems:
                return None
            last = problems[0]
        return f"read-back never matched after {READBACK_ATTEMPTS} reads: {last}"

    @staticmethod
    def _claim_problem(
        txs: tuple[Transaction, ...], claim_id: str, record: ClaimRecord | None, drop: int,
        team_id: int,
    ) -> str | None:
        tx = next((t for t in txs if t.id == claim_id), None)
        if tx is None or record is None:
            return f"claim {claim_id} is not listed"
        if tx.status != "PENDING":
            return f"claim {claim_id} is {tx.status}"
        if tx.type != "WAIVER":
            return f"claim {claim_id} is type {tx.type}"
        if not any(i.type == "ADD" and i.player_id == record.add for i in tx.items):
            return f"claim {claim_id} does not add {record.add}"
        if not any(i.type == "DROP" and i.player_id == drop for i in tx.items):
            return f"claim {claim_id} does not drop {drop}"
        if any(is_cancel_of(t, claim_id) for t in txs):
            return f"claim {claim_id} was cancelled"
        if tx.team_id is not None and tx.team_id != team_id:
            return f"claim {claim_id} belongs to team {tx.team_id}"
        return None

    # === outcomes =============================================================================

    def _outcomes(self, league: _League, now_ms: int) -> None:
        """Log each filed claim's final status once its waivers have run (read-only).

        ESPN does not update the claim's own row when waivers process it: it writes a NEW row
        (execution_type PROCESS, a new id, same team, same ADD and DROP) carrying the outcome
        status, and the claim row stays PENDING for good. So the outcome is read from that row;
        the claim row decides only when no PROCESS row exists but it shows a decided status."""
        config = league.config
        for rec in self.store.records(config.key):
            # a card that ended `failed` after its first claim was filed still has that claim
            if (
                rec.state not in (FILED, FAILED)
                or rec.snapshot is None
                or rec.snapshot.cutoff_ms is None
            ):
                continue
            todo = [i for i in rec.filed_ids if i not in rec.logged_ids]
            process_ms = rec.snapshot.cutoff_ms + CUTOFF_BEFORE_MS
            if not todo or now_ms < process_ms:
                continue
            adapter = self._adapter(self._pass_adapters, config)
            week_txs = adapter.get_transactions(config, rec.week)
            # Read lazily and once: the live read did not say which scoringPeriodId lists the
            # PROCESS rows, so week + 1 is searched only when the claim week has none.
            later: list[tuple[Transaction, ...] | None] = []

            def next_week(
                adapter: ServiceAdapter = adapter, config: LeagueConfig = config,
                week: int = rec.week, later: list[tuple[Transaction, ...] | None] = later,
            ) -> tuple[Transaction, ...] | None:
                if not later:
                    try:
                        later.append(adapter.get_transactions(config, week + 1))
                    except Exception:
                        return None  # not read: look again next pass, never log from a blind read
                return later[0]

            book = self._fresh_book().this_week(config.key, rec.week)
            by_record = {str(r.id): r for r in book if r.id is not None}
            link_cutoff = {k.add_id: k.cutoff_ms for k in rec.snapshot.links}
            done = list(rec.logged_ids)
            for claim_id in todo:
                # each claim waits out ITS add's waiver run: adds of one chain can clear on
                # different days, and the card's cutoff is only the earliest of them
                held = by_record.get(claim_id)
                own = link_cutoff.get(held.add) if held is not None else None
                own_process_ms = process_ms if own is None else own + CUTOFF_BEFORE_MS
                fields = self._outcome_fields(
                    claim_id, week_txs, next_week, held,
                    waited_out=now_ms >= own_process_ms + OUTCOME_GRACE_MS,
                )
                if fields is None:
                    continue  # not decided yet: look again next pass
                self._log(
                    "waiver-outcome", now_ms, league=config.key, week=rec.week, ref=rec.ref,
                    claim_id=claim_id, **fields,
                )
                done.append(claim_id)
            if done != list(rec.logged_ids):
                self.store.update(rec.ref, logged_ids=done)

    @staticmethod
    def _outcome_fields(
        claim_id: str,
        week_txs: tuple[Transaction, ...],
        next_week: Callable[[], tuple[Transaction, ...] | None],
        record: ClaimRecord | None,
        *,
        waited_out: bool,
    ) -> dict[str, Any] | None:
        """The log fields for one filed claim, or None to wait for another pass."""
        claim = next((t for t in week_txs if t.id == claim_id), None)
        claim_status = claim.status if claim is not None else None
        add = next((i.player_id for i in claim.items if i.type == "ADD"), None) if claim else None
        drop = next((i.player_id for i in claim.items if i.type == "DROP"), None) if claim else None
        if claim is None and record is not None:
            add, drop = record.add, record.drop
        # With the row missing there is no team to check, so any team's PROCESS row may match.
        team = claim.team_id if claim is not None else None

        def fields(
            status: str | None, source: str, outcome: Transaction | None, txs: Iterable[Transaction]
        ) -> dict[str, Any]:
            holder = next(
                (
                    t.team_id for t in txs
                    if t.status == "EXECUTED" and t.execution_type != "CANCEL"
                    and any(i.type == "ADD" and i.player_id == add for i in t.items)
                ),
                None,
            ) if add is not None else None
            return {
                "add": add, "drop": drop, "status": status, "source": source,
                "outcome_id": outcome.id if outcome else None, "claim_status": claim_status,
                "claim_team": team, "holder_team": holder,
                "ours": holder is not None and team is not None and holder == team,
            }

        if claim_status == "CANCELED" or any(is_cancel_of(t, claim_id) for t in week_txs):
            return {**fields("CANCELED", "claim-row", None, week_txs), "cancelled": True}

        def process_row(txs: Iterable[Transaction]) -> Transaction | None:
            if add is None or drop is None:
                return None
            hits = [
                t for t in txs
                if t.execution_type == "PROCESS" and t.id != claim_id
                and (team is None or t.team_id == team)
                and any(i.type == "ADD" and i.player_id == add for i in t.items)
                and any(i.type == "DROP" and i.player_id == drop for i in t.items)
            ]
            return max(
                hits, key=lambda t: -1 if t.process_ms is None else t.process_ms, default=None
            )

        outcome = process_row(week_txs)
        seen: tuple[Transaction, ...] = week_txs
        if outcome is None:
            later = next_week()
            if later is None:
                return None
            outcome = process_row(later)
            seen = week_txs + later
        if outcome is not None:
            return fields(outcome.status, "process-row", outcome, seen)
        if claim_status not in (None, "PENDING"):
            return fields(claim_status, "claim-row", None, seen)
        if not waited_out:
            return None
        return fields("no-outcome-row", "claim-row", None, seen)

    # === threads ==============================================================================

    def start(self) -> None:
        """Start the pass thread and the filing thread, resuming cards a restart interrupted."""
        self.requeue_unfinished()
        self._halt.clear()
        loops = (("waiver-filing", self._filing_loop), ("waiver-pass", self._pass_loop))
        for name, target in loops:
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._halt.set()
        self.filing_queue.put(None)
        for thread in self._threads:
            thread.join(timeout=5)
        for pool in (self._pass_adapters, self._file_adapters):
            for adapter in pool.values():
                adapter.close()
        self._news_client.close()

    def alive(self) -> bool:
        return not self._threads or all(t.is_alive() for t in self._threads)

    def _pass_loop(self) -> None:
        while not self._halt.is_set():
            try:
                self.run_pass()
            except Exception:
                self.console.warn(traceback.format_exc())
            self._halt.wait(self.every_minutes * 60)

    def _filing_loop(self) -> None:
        while True:
            ref = self.filing_queue.get()
            if ref is None or self._halt.is_set():
                return
            try:
                self.file_card(ref)
            except Exception:
                self.console.warn(traceback.format_exc())


# --- the app ----------------------------------------------------------------------------------


def create_app(service: WaiverService) -> FastAPI:
    app = FastAPI(title="audible waiver service")

    # Plain `def`, never `async def`: FastAPI runs it in its threadpool, so a wait on a league
    # lock cannot block the event loop or /healthz.
    @app.post("/answer")
    def answer(tap: Tap) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return service.answer(tap)

    @app.get("/healthz")
    def healthz() -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        ok = service.alive()
        return JSONResponse(
            {"ok": ok, "leagues": list(service.league_keys), "apply_claims": service.apply_claims},
            status_code=200 if ok else 503,
        )

    return app


def serve(
    options: ServiceOptions,
    *,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Run the service until it is stopped. Exit 2 on bad arguments or a missing relay URL."""
    env = environ if environ is not None else os.environ
    available = load_all_leagues()
    configs: list[LeagueConfig] = []
    for key in options.leagues:
        config = available.get(key)
        if config is None:
            print(f"unknown league: {key}", file=sys.stderr)
            return EXIT_USAGE
        if config.platform != "espn":
            print(f"league {key} is {config.platform}; the autopilot is ESPN only", file=sys.stderr)
            return EXIT_USAGE
        configs.append(config)
    prompt_url = env.get("AUDIBLE_PROMPT_URL")
    if not prompt_url:
        print("AUDIBLE_PROMPT_URL is not set: the cards have nowhere to go", file=sys.stderr)
        return EXIT_USAGE
    if options.every_minutes < 1:
        print("--every-minutes must be at least 1", file=sys.stderr)
        return EXIT_USAGE
    import uvicorn

    service = WaiverService(
        configs,
        options.state_dir,
        apply_claims=options.apply_claims,
        prompt_url=prompt_url,
        callback_url=env.get("AUDIBLE_CALLBACK_URL") or DEFAULT_CALLBACK_URL,
        every_minutes=options.every_minutes,
    )
    service.start()
    try:
        uvicorn.run(create_app(service), host="0.0.0.0", port=options.port, workers=1)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
    finally:
        service.stop()
    return EXIT_OK

