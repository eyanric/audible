# pyright: strict
"""One waiver run: read, rank, (maybe) file claims, log, notify.

Same rails as the lineup run (``run.py``): the same adapter, STOP file, notices, log and
dry-run default. What differs is what is PROVEN. The lineup write and the roster read were
proven live by the spike; the free-agent read and the WAIVER claim body were not. So:

* Without ``--apply-claims`` nothing is written, ever. Haven runs it that way first, and the
  counts it prints and logs are the measurement of the unproven read.
* A claim is recorded in ``claims.json`` as ``pending`` BEFORE its POST, and a pending or
  filed record for (league, week, add) is never POSTed again. A crash, a timeout or a reply we
  cannot read therefore can never file the same claim twice.
* Any claim answer we cannot confirm writes ``STOP-CLAIMS`` and exits 3. It stops claims only:
  the lineup guard is the proven part and never waits on a claim failure.
* There is no read-back of pending claims (no proven view for it). The notice tells Eric to
  check the ESPN app.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx

from ..adapters.espn import (
    WRITABLE_PLAYOFF_TIERS,
    EspnAdapter,
    EspnAuthError,
    EspnNewsClient,
    FreeAgentPool,
)
from ..config import LeagueConfig, load_all_leagues
from ..draft.sync import espn_my_team_id
from .lineup import solve_lineup
from .run import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_STOP,
    EXIT_USAGE,
    LAST_SCORING_PERIOD,
    MODE_APPLY,
    MODE_DRY_RUN,
    MODE_STOPPED,
    READ_ONLY_LEAGUES,
    Console,
    LineupOptions,
    Notified,
    RunState,
    iso_utc,
    load_schedule,
    notice_401,
    read_stop,
    secrets_for,
    send_unsent,
)
from .waivers import WaiverPair, WaiverPlan, rank_waivers

MODE_READ_ONLY = "read-only"
STATE_PENDING = "pending"
STATE_FILED = "filed"
STOP_CLAIMS_FILE = "STOP-CLAIMS"
STOP_CLAIMS_ADVICE = "no claim was confirmed: check pending claims in the ESPN app"

# ONE lock for every load-modify-save of any claims book in this process. The waiver service
# runs a pass thread and a filing thread; without it each could save a list that lacks the
# other's record. Re-entrant so a locked method may call another.
BOOK_LOCK = threading.RLock()


@dataclass(frozen=True, slots=True)
class WaiverOptions:
    leagues: tuple[str, ...]
    apply_claims: bool = False
    state_dir: Path = Path("autopilot-state")
    now: datetime | None = None


class ClaimsFileError(RuntimeError):
    """claims.json exists but cannot be read: refusing to run, since an empty book could file
    a claim twice."""


@dataclass
class ClaimRecord:
    league: str
    week: int
    add: int
    drop: int
    time: str
    state: str  # STATE_PENDING until ESPN confirmed it with an id, then STATE_FILED
    add_name: str
    drop_name: str
    gain: int  # hundredths
    id: str | int | None = None  # ESPN's transaction id, once filed
    status: str | None = None  # ESPN's status for it, once filed

    def to_json(self) -> dict[str, object]:
        return {
            "league": self.league, "week": self.week, "add": self.add, "drop": self.drop,
            "time": self.time, "state": self.state, "add_name": self.add_name,
            "drop_name": self.drop_name, "gain": self.gain, "id": self.id, "status": self.status,
        }

    @classmethod
    def from_json(cls, raw: object) -> ClaimRecord:
        if not isinstance(raw, dict):
            raise ClaimsFileError("a claims.json record is not an object")
        data = cast("dict[str, object]", raw)
        try:
            ident = data.get("id")
            status = data.get("status")
            state = str(data["state"])
            if state not in (STATE_PENDING, STATE_FILED):
                raise ValueError(state)
            return cls(
                league=str(data["league"]),
                week=int(cast("int", data["week"])),
                add=int(cast("int", data["add"])),
                drop=int(cast("int", data["drop"])),
                time=str(data["time"]),
                state=state,
                add_name=str(data.get("add_name", "")),
                drop_name=str(data.get("drop_name", "")),
                gain=int(cast("int", data.get("gain", 0))),
                id=ident if isinstance(ident, (str, int)) else None,
                status=str(status) if status is not None else None,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ClaimsFileError(f"a claims.json record is unreadable: {exc!r}") from exc


@dataclass
class ClaimBook:
    """``<state-dir>/claims.json``: every claim this tool tried to file, kept across runs."""

    path: Path
    records: list[ClaimRecord] = field(default_factory=list[ClaimRecord])
    # Names come from ESPN; they get the same secret scrubbing as everything else we write.
    scrub: Callable[[str], str] = lambda text: text

    @classmethod
    def load(cls, path: Path) -> ClaimBook:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return cls(path)
        except OSError as exc:
            raise ClaimsFileError(f"claims.json cannot be read: {exc!r}") from exc
        try:
            raw: object = json.loads(text)
        except ValueError as exc:
            raise ClaimsFileError("claims.json is not JSON") from exc
        if not isinstance(raw, list):
            raise ClaimsFileError("claims.json is not a list")
        return cls(path, [ClaimRecord.from_json(r) for r in cast("list[object]", raw)])

    def save(self) -> None:
        """Atomic and durable: the pending record must be on disk before its POST leaves. The
        temp file is named with the pid AND the thread, so two threads never share one."""
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps([r.to_json() for r in self.records], indent=1, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(self.path)

    def _refresh(self) -> None:
        """Re-read the file into ``records`` (caller holds ``BOOK_LOCK``), so a record another
        thread or book object saved is not lost by this save. No file yet: keep what we have."""
        if self.path.exists():
            self.records[:] = ClaimBook.load(self.path).records

    def _find(self, record: ClaimRecord) -> ClaimRecord | None:
        for r in self.records:
            if (r.league, r.week, r.add, r.drop) == (
                record.league, record.week, record.add, record.drop,
            ):
                return r
        return None

    def this_week(self, league: str, week: int) -> list[ClaimRecord]:
        return [r for r in self.records if r.league == league and r.week == week]

    def has(self, league: str, week: int, add: int, drop: int | None = None) -> bool:
        """Is there a record for this add this week? With *drop*, only for that exact pair
        (a chain files the same add under another drop); without it, any drop."""
        return any(
            r.add == add and (drop is None or r.drop == drop)
            for r in self.this_week(league, week)
        )

    def add_pending(
        self, league: str, week: int, pair: WaiverPair, when: str
    ) -> ClaimRecord:
        return self.add_pending_link(
            league, week, pair.add_id, pair.add_name, pair.drop_id, pair.drop_name,
            pair.gain, when,
        )

    def add_pending_link(
        self,
        league: str,
        week: int,
        add_id: int,
        add_name: str,
        drop_id: int,
        drop_name: str,
        gain: int,
        when: str,
    ) -> ClaimRecord:
        """Record a claim as pending, on disk, BEFORE its POST. ``gain`` is hundredths."""
        record = ClaimRecord(
            league=league, week=week, add=add_id, drop=drop_id, time=when,
            state=STATE_PENDING, add_name=self.scrub(add_name),
            drop_name=self.scrub(drop_name), gain=gain,
        )
        with BOOK_LOCK:
            self._refresh()
            self.records.append(record)
            self.save()
        return record

    def mark_filed(self, record: ClaimRecord, ident: str | int, status: str | None) -> None:
        with BOOK_LOCK:
            self._refresh()
            # the refresh may have replaced the objects: update the stored one as well
            stored = self._find(record)
            for r in (record, stored):
                if r is not None:
                    r.state = STATE_FILED
                    r.id = ident
                    r.status = status
            self.save()

    def drops_this_week(self, league: str, week: int) -> set[int]:
        """Every drop id with a pending or filed record: the dropped player stays on the roster
        until waivers run, so a second claim on him would collide with the first."""
        return {r.drop for r in self.this_week(league, week)}

    def pending_without_id(self, league: str, week: int) -> bool:
        """Is any record this week still pending (a claim whose POST we could not confirm)?"""
        return any(r.state == STATE_PENDING for r in self.this_week(league, week))


@dataclass
class WaiverRun:
    state: RunState
    book: ClaimBook
    apply_claims: bool
    stopped_this_run: bool = False
    errors: int = 0

    @property
    def writes_stopped(self) -> bool:
        return self.state.stop_line is not None


def _write_stop_claims(state_dir: Path, now: datetime, league: str, cause: str) -> str:
    first = f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} {league} {cause}"
    path = state_dir / STOP_CLAIMS_FILE
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(f"{first}\n{STOP_CLAIMS_ADVICE}\n", encoding="utf-8")
    tmp.replace(path)
    return first


def run_waivers(
    options: WaiverOptions,
    *,
    transport: httpx.BaseTransport | None = None,
    notify_transport: httpx.BaseTransport | None = None,
) -> int:
    """Run the waiver pass once. Exit 0 normal, 1 unexpected error, 2 usage, 3 claims stopped."""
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

    now = options.now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    options.state_dir.mkdir(parents=True, exist_ok=True)
    book = ClaimBook.load(options.state_dir / "claims.json")
    # Either file stops claims. The first line of whichever is present rides on every notice.
    stop_line = read_stop(options.state_dir) or read_stop(options.state_dir, STOP_CLAIMS_FILE)
    news = EspnNewsClient()  # RunState wants one; the waiver run never asks it anything
    state = RunState(
        # only .state_dir is read from it; the lineup `apply` flag is not the claim flag
        options=LineupOptions(leagues=options.leagues, apply=False, state_dir=options.state_dir,
                              now=now),
        now=now,
        now_ms=int(now.timestamp() * 1000),
        configs=configs,
        console=Console(secrets_for(configs)),
        notified=Notified.load(options.state_dir / "notified.json"),
        stop_line=stop_line,
        transport=transport,
        notify_transport=notify_transport,
        news=news,
        sleep=lambda _s: None,
    )
    book.scrub = state.console.scrub
    run = WaiverRun(state=state, book=book, apply_claims=options.apply_claims)
    try:
        # before any read or early return: what the relay refused last time goes out first
        send_unsent(state.notified, state.console, notify_transport, state.now_ms)
        return _run_all(run)
    finally:
        for adapter in state.adapters.values():
            adapter.close()
        news.close()


def _run_all(run: WaiverRun) -> int:
    state = run.state
    for season in sorted({c.season for c in state.configs}):
        try:
            schedule = load_schedule(state, season)
        except Exception as exc:
            state.console.warn(traceback.format_exc())
            first = next(c for c in state.configs if c.season == season)
            state.notify(first, f"error {type(exc).__name__}", [], state.week_bucket(None))
            return EXIT_ERROR
        if schedule is not None:
            state.schedules[season] = schedule
    for config in state.configs:
        if config.season not in state.schedules:
            continue
        try:
            _run_league(run, config)
        except EspnAuthError:
            notice_401(state, config, None)
        except Exception as exc:
            run.errors += 1
            state.console.warn(traceback.format_exc())
            state.notify(config, f"error {type(exc).__name__}", [], state.week_bucket(None))
        if run.stopped_this_run:
            break  # no claim is attempted in any other league this run
    if run.stopped_this_run:
        return EXIT_STOP
    return EXIT_ERROR if run.errors else EXIT_OK


def _run_league(run: WaiverRun, config: LeagueConfig) -> None:
    state = run.state
    adapter = state.adapter(config)
    league_week = adapter.get_league_week(config)
    week = league_week.scoring_period
    if week > LAST_SCORING_PERIOD:
        # the same rule as the lineup run and the service: nothing is ranked, noticed or filed
        # for a scoring period after the last one, whatever ESPN's other week fields say
        state.console.say(
            f"{config.key}: the season is over (scoring period {week}); nothing ranked or filed"
        )
        return
    bucket = state.week_bucket(week)
    team_id = espn_my_team_id(list(league_week.teams), adapter.swid)
    if team_id is None:
        state.notify(config, f"no team for this cookie in {config.key}", [], bucket)
        return

    kickoffs = state.schedules[config.season].week_kickoffs(week)
    if any(k is not None and k <= state.now_ms for k in kickoffs.values()):
        # Too late for this week's waivers: nothing is ranked, read or written.
        state.console.say(f"week {week} already under way; waivers wait for the next week")
        return

    tier = league_week.matchup_tier(team_id)
    writable = config.key not in READ_ONLY_LEAGUES and tier in WRITABLE_PLAYOFF_TIERS

    roster = adapter.get_roster(config, team_id, week)
    result = solve_lineup(roster, league_week.starting_slot_counts, week, state.now_ms, kickoffs)
    pool = adapter.get_free_agents(config, week)
    filed = [(r.add, r.drop) for r in run.book.this_week(config.key, week)]
    plan = rank_waivers(roster, result, pool.agents, kickoffs, state.now_ms, filed)

    written: list[ClaimRecord] = []
    try:
        state.console.say(_counts_line(config, week, pool, plan, _mode(run, writable)))
        if not writable:
            state.console.say(
                f"{config.key}: read-only this period (matchup tier {tier!r}); "
                f"{len(plan.claims)} claim(s) and {len(plan.suggestions)} suggestion(s) "
                "not considered"
            )
            return
        _notify_suggestions(run, config, week, plan, bucket)
        if plan.claims:
            _claims(run, config, adapter, team_id, week, plan, bucket, written)
    finally:
        _append_log(run, config, week, pool, plan, written, _mode(run, writable), len(filed))


def _mode(run: WaiverRun, writable: bool) -> str:
    if not writable:
        return MODE_READ_ONLY
    if run.writes_stopped or run.stopped_this_run:
        return MODE_STOPPED
    return MODE_APPLY if run.apply_claims else MODE_DRY_RUN


def _counts_line(
    config: LeagueConfig, week: int, pool: FreeAgentPool, plan: WaiverPlan, mode: str
) -> str:
    return (
        f"{config.key} week {week}: {pool.read} free agents read, "
        f"{len(pool.agents)} with a week-{week} projection ({pool.no_projection} without, "
        f"{pool.unreadable} unreadable), {len(plan.claims)} claim(s), "
        f"{len(plan.suggestions)} suggestion(s) [{mode}]"
    )


def _pair_line(pair: WaiverPair) -> str:
    return f"add {pair.add_name}, drop {pair.drop_name} ({pair.reason})"


def _notify_suggestions(
    run: WaiverRun, config: LeagueConfig, week: int, plan: WaiverPlan, bucket: str
) -> None:
    """One notice per league per week, whatever the ranking does on later runs."""
    state = run.state
    if not plan.suggestions:
        return
    marker = f"{config.key}|w{week}|suggestions-sent"
    if marker in state.notified.texts:
        return
    s_ = "s" if len(plan.suggestions) != 1 else ""
    lines = [
        f"suggested free-agent add: {p.add_name} over {p.drop_name} ({p.reason})"
        for p in plan.suggestions
    ]
    state.notify(
        config, f"{len(plan.suggestions)} suggested free-agent add{s_}, week {week}", lines, bucket
    )
    state.notified.texts.add(marker)
    state.notified.save()


def _claims(
    run: WaiverRun,
    config: LeagueConfig,
    adapter: EspnAdapter,
    team_id: int,
    week: int,
    plan: WaiverPlan,
    bucket: str,
    written: list[ClaimRecord],
) -> None:
    state = run.state
    plural = "s" if len(plan.claims) != 1 else ""
    if run.writes_stopped or not run.apply_claims:
        verb = "not filed" if run.writes_stopped else "would be filed (dry run)"
        state.notify(
            config, f"{len(plan.claims)} waiver claim{plural} {verb}, week {week}",
            [_pair_line(p) for p in plan.claims], bucket,
        )
        return
    for pair in plan.claims:
        if run.book.has(config.key, week, pair.add_id):
            continue  # a pending or filed record for this key: never POST it again
        record = run.book.add_pending(config.key, week, pair, iso_utc(state.now_ms) or "")
        cause = _post_claim(run, config, adapter, team_id, week, pair, record)
        if cause is None:
            written.append(record)
            state.notify(
                config,
                f"claim filed: add {pair.add_name} (+{pair.gain / 100:.1f} pts), "
                f"drop {pair.drop_name}; cancel in the ESPN app before waivers run",
                [], bucket,
            )
            continue
        first = _write_stop_claims(state.options.state_dir, state.now, config.key, cause)
        run.stopped_this_run = True
        state.notify(
            config, f"claim writes stopped: {first}",
            [STOP_CLAIMS_ADVICE, _pair_line(pair)], bucket,
        )
        return


def _post_claim(
    run: WaiverRun,
    config: LeagueConfig,
    adapter: EspnAdapter,
    team_id: int,
    week: int,
    pair: WaiverPair,
    record: ClaimRecord,
) -> str | None:
    """POST one claim. None when ESPN confirmed it with an id, else the cause for STOP-CLAIMS.

    The record is already ``pending`` on disk, and it stays so on every failure: after a POST
    that left we do not know what ESPN holds, and "never POST it again" is the safe answer.
    """
    return post_claim_ids(run.book, adapter, config, team_id, week, record)


def post_claim_ids(
    book: ClaimBook,
    adapter: EspnAdapter,
    config: LeagueConfig,
    team_id: int,
    week: int,
    record: ClaimRecord,
) -> str | None:
    """POST the claim *record* names (its add and drop). None when ESPN confirmed it with an
    id, else the cause. Same rules as :func:`_post_claim`; the book lock is NOT held across
    the POST (only ``mark_filed`` takes it), so a slow ESPN never blocks the other thread."""
    try:
        response = adapter.post_waiver_claim(config, team_id, week, record.add, record.drop)
    except Exception as exc:
        return f"{type(exc).__name__} during the claim write"
    if not 200 <= response.status_code < 300:
        return f"claim write answered HTTP {response.status_code}"
    try:
        body: object = response.json()
    except ValueError:
        return "claim answer was not JSON"
    if not isinstance(body, dict):
        return "claim answer was not a JSON object"
    answer = cast("dict[str, object]", body)
    ident = answer.get("id")
    if not isinstance(ident, (str, int)) or isinstance(ident, bool) or ident == "":
        return "claim answer carried no id"
    status = answer.get("status")
    book.mark_filed(record, ident, str(status) if status is not None else None)
    return None


def _append_log(
    run: WaiverRun,
    config: LeagueConfig,
    week: int,
    pool: FreeAgentPool,
    plan: WaiverPlan,
    written: list[ClaimRecord],
    mode: str,
    filed_before: int,
) -> None:
    """One JSON line per run per league, in the same daily file as the lineup log."""
    state = run.state
    directory = state.options.state_dir / "log"
    directory.mkdir(parents=True, exist_ok=True)

    def pair_json(p: WaiverPair) -> dict[str, object]:
        return {
            "add": p.add_id, "add_name": p.add_name, "drop": p.drop_id,
            "drop_name": p.drop_name, "gain": p.gain, "status": p.status,
        }

    row = json.dumps(
        {
            "kind": "waivers",
            "time": iso_utc(state.now_ms),
            "league": config.key,
            "week": week,
            "free_agents_read": pool.read,
            "with_projection": len(pool.agents),
            "without_projection": pool.no_projection,
            "unreadable": pool.unreadable,
            "add_candidates": plan.add_candidates,
            "drop_candidates": plan.drop_candidates,
            "claims_filed_before": filed_before,
            "claims": [pair_json(p) for p in plan.claims],
            "claims_written": [{"add": r.add, "drop": r.drop, "id": r.id} for r in written],
            "suggestions": [pair_json(p) for p in plan.suggestions],
            "mode": mode,
        },
        sort_keys=True,
    )
    with (directory / f"{state.now.strftime('%Y-%m-%d')}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(state.console.scrub(row) + "\n")
