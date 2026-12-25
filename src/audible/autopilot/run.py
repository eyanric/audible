# pyright: strict
"""One lineup run: read, solve, (maybe) write, read back, log, notify.

Every write is read back, and any surprise sets a STOP file that blocks all later writes
until Eric removes it. The safe end of every failure here is "write nothing more".

Network access is injectable (``transport``, ``news_transport``, ``notify_transport``) and so
is ``sleep``, so the whole run is testable offline.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx

from ..adapters.espn import (
    BENCH_LINEUP_SLOT,
    IR_LINEUP_SLOT,
    KNOWN_PLAYOFF_TIERS,
    LINEUP_SLOT_TO_NAME,
    WRITABLE_PLAYOFF_TIERS,
    EspnAdapter,
    EspnAuthError,
    EspnNewsClient,
    LineupItem,
    ProSchedule,
    RosterEntry,
)
from ..config import LeagueConfig, load_all_leagues
from ..draft.sync import espn_my_team_id
from .lineup import (
    UNSTARTABLE_STATUSES,
    LineupMove,
    LineupResult,
    QuestionableStarter,
    solve_lineup,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_STOP = 3

KICKOFF_WINDOW_MS = 3 * 3600 * 1000  # most 15-minute runs end here
PROJECTION_WAIT_MS = 90 * 60 * 1000  # projection-only changes wait until this close to kickoff
SCHEDULE_TTL_MS = 6 * 3600 * 1000
READBACK_ATTEMPTS = 4
READBACK_INTERVAL_S = 3.0
# A notice the relay refused is kept this long, and at most this many, to be sent again.
UNSENT_KEEP_MS = 48 * 3600 * 1000
UNSENT_MAX = 20
# The last NFL week fantasy scores (this season's final); a later scoring period is never
# written to, whatever ESPN's week fields say. Defined here so the waiver modules, which already
# import this one, share it without a cycle.
LAST_SCORING_PERIOD = 17

# Eliminated; it was only ever the write test (pitch section 3, B4). Never written to again.
READ_ONLY_LEAGUES = frozenset({"espn_danger_zone"})

MODE_DRY_RUN = "dry-run"
MODE_APPLY = "apply"
MODE_STOPPED = "stopped"


@dataclass(frozen=True, slots=True)
class LineupOptions:
    leagues: tuple[str, ...]
    apply: bool = False
    state_dir: Path = Path("autopilot-state")
    now: datetime | None = None


class Console:
    """stdout/stderr that can never carry a cookie: every line is scrubbed first."""

    def __init__(self, secrets: list[str]) -> None:
        self._secrets = sorted({s for s in secrets if len(s) >= 4}, key=len, reverse=True)

    def scrub(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[redacted]")
        return text

    def say(self, text: str) -> None:
        print(self.scrub(text), file=sys.stdout)

    def warn(self, text: str) -> None:
        print(self.scrub(text), file=sys.stderr)


def secrets_for(configs: list[LeagueConfig]) -> list[str]:
    out: list[str] = []
    for config in configs:
        for name in (config.espn_swid_env, config.espn_s2_env):
            value = os.environ.get(name)
            if value:
                out.append(value)
                out.append(value.strip("{}"))
    return out


def iso_utc(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clock(ms: int | None) -> str:
    if ms is None:
        return "no kickoff"
    return datetime.fromtimestamp(ms / 1000, UTC).strftime("%a %H:%M UTC")


def slot_name(slot: int) -> str:
    if slot == BENCH_LINEUP_SLOT:
        return "BENCH"
    if slot == IR_LINEUP_SLOT:
        return "IR"
    return LINEUP_SLOT_TO_NAME.get(slot, f"slot {slot}")


# --- state on disk -----------------------------------------------------------------------


def read_stop(state_dir: Path, name: str = "STOP") -> str | None:
    """First line of the *name* file (STOP, or STOP-CLAIMS), or None if it is absent."""
    path = state_dir / name
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[0] if lines and lines[0].strip() else "STOP file present"


def write_stop(
    state_dir: Path, now: datetime, league: str, cause: str, undo: list[LineupMove],
    *, refused: bool = False,
) -> str:
    """Write STOP: first line UTC time, league and cause; then what is known about the moves.

    After an answer that refused the change (``refused``) nobody was moved: the lines say what
    was not made and there is nothing to undo. After anything else (no answer, an answer that
    could not be read, a read-back that never matched) the change may have been made, so the
    lines say to check the ESPN app and how to undo each move if it was.
    """
    first = f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} {league} {cause}"
    if refused:
        rest = [
            f"not made: {m.name} (player {m.player_id}) stays in {slot_name(m.from_slot)}"
            f" (slot {m.from_slot}); the run asked for {slot_name(m.to_slot)}"
            for m in undo
        ]
    else:
        rest = ["the change may have been made: check the ESPN app"] + [
            f"undo: put {m.name} (player {m.player_id}) back in {slot_name(m.from_slot)}"
            f" (slot {m.from_slot}) if it was made; the run asked to move him to"
            f" {slot_name(m.to_slot)}"
            for m in undo
        ]
    (state_dir / "STOP").write_text("\n".join([first, *rest]) + "\n", encoding="utf-8")
    return first


UNSENT_TIME = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True, slots=True)
class Unsent:
    """A notice the relay has not taken yet: all it needs to be sent again as it was first sent
    (the relay keys on the title, so the title and priority are kept as first computed)."""

    key: str
    title: str
    text: str
    priority: str
    first_tried: str  # UTC, as ``UNSENT_TIME`` writes it

    def tried_ms(self) -> int | None:
        try:
            tried = datetime.strptime(self.first_tried, UNSENT_TIME).replace(tzinfo=UTC)
        except ValueError:
            return None
        return int(tried.timestamp() * 1000)


@dataclass
class Notified:
    """What has already been said this week, so a 15-minute dry run cannot repeat itself.

    ``unsent`` holds the notices (also in ``texts``, so they count as said) the relay refused;
    the next pass sends them again. The key is written only when something is kept.
    """

    path: Path
    texts: set[str] = field(default_factory=set[str])
    questionable: set[str] = field(default_factory=set[str])
    unsent: list[Unsent] = field(default_factory=list[Unsent])

    @classmethod
    def load(cls, path: Path) -> Notified:
        notified = cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return notified
        if isinstance(raw, dict):
            data = cast("dict[str, object]", raw)
            texts, qs = data.get("texts"), data.get("questionable")
            if isinstance(texts, list):
                notified.texts = {str(t) for t in cast("list[object]", texts)}
            if isinstance(qs, list):
                notified.questionable = {str(q) for q in cast("list[object]", qs)}
            kept = data.get("unsent")
            if isinstance(kept, list):
                for item in cast("list[object]", kept):
                    entry = _unsent_from_json(item)
                    if entry is not None and entry.tried_ms() is not None:
                        notified.unsent.append(entry)
        return notified

    def save(self) -> None:
        # A lineup run and a waiver run may share the state dir: one temp name each (the pid),
        # so neither can replace the other's half-written file.
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        data: dict[str, object] = {
            "texts": sorted(self.texts), "questionable": sorted(self.questionable)
        }
        if self.unsent:
            data["unsent"] = [
                {
                    "key": u.key, "title": u.title, "text": u.text, "priority": u.priority,
                    "first_tried": u.first_tried,
                }
                for u in self.unsent
            ]
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.path)


def _unsent_from_json(item: object) -> Unsent | None:
    if not isinstance(item, dict):
        return None
    row = cast("dict[str, object]", item)
    values = [row.get(k) for k in ("key", "title", "text", "priority", "first_tried")]
    if not all(isinstance(v, str) for v in values):
        return None
    key, title, text, priority, tried = cast("list[str]", values)
    return Unsent(key, title, text, priority, tried)


def _post_notice(
    console: Console, transport: httpx.BaseTransport | None, entry: Unsent, body: str
) -> str:
    """POST one notice. ``sent``; ``refused`` (a 4xx: this notice will not go, skip it); or
    ``failed`` (anything else: the relay is not taking notices now)."""
    url = os.environ.get("AUDIBLE_NOTIFY_URL")
    if not url:
        return "failed"
    try:
        with httpx.Client(transport=transport, timeout=10.0) as client:
            client.post(
                url,
                content=body.encode("utf-8"),
                headers={
                    "Content-Type": "text/plain; charset=utf-8",
                    # The relay keys a notice by its title; a title-less post would make
                    # every Audible notice the same condition and drop all but the first.
                    "X-Title": entry.title,
                    "X-Priority": entry.priority,
                },
            ).raise_for_status()
    except httpx.HTTPStatusError as exc:
        console.warn(f"notify failed: {type(exc).__name__}")
        return "refused" if 400 <= exc.response.status_code < 500 else "failed"
    except Exception as exc:  # the relay is a courtesy; never fatal, never print its URL
        console.warn(f"notify failed: {type(exc).__name__}")
        return "failed"
    return "sent"


def _trim_unsent(notified: Notified, console: Console, now_ms: int) -> None:
    """Drop what is too old (48 hours) or beyond the newest 20, each with a line on the console.
    A dropped notice stays in ``texts``: it was said once and is not built again."""
    kept: list[Unsent] = []
    for entry in sorted(notified.unsent, key=lambda u: u.tried_ms() or 0):
        if now_ms - (entry.tried_ms() or 0) > UNSENT_KEEP_MS:
            console.say(f"dropped an unsent notice (older than 48 hours): {entry.title}")
        else:
            kept.append(entry)
    while len(kept) > UNSENT_MAX:
        console.say(f"dropped an unsent notice (more than {UNSENT_MAX} kept): {kept.pop(0).title}")
    if kept != notified.unsent:
        notified.unsent = kept
        notified.save()


def send_unsent(
    notified: Notified, console: Console, transport: httpx.BaseTransport | None, now_ms: int
) -> None:
    """Send what the relay refused earlier, oldest first, one try each, with ``(sent late, ...)``
    on the end of the first line. A 4xx skips that notice; any other failure leaves it and the
    rest for the next pass. Never raises: a notice is a courtesy."""
    if not os.environ.get("AUDIBLE_NOTIFY_URL") or not notified.unsent:
        return
    try:
        _trim_unsent(notified, console, now_ms)
        for entry in list(notified.unsent):
            head, sep, rest = entry.text.partition("\n")
            body = f"{head} (sent late, first tried {entry.first_tried}){sep}{rest}"
            outcome = _post_notice(console, transport, entry, body)
            if outcome == "sent":
                notified.unsent.remove(entry)
                notified.save()
            elif outcome == "failed":
                return
    except Exception as exc:
        console.warn(f"unsent notices not sent: {type(exc).__name__}")


# --- schedule cache ----------------------------------------------------------------------


def _schedule_to_json(schedule: ProSchedule, fetched_ms: int) -> dict[str, object]:
    return {
        "season": schedule.season,
        "fetched_at_ms": fetched_ms,
        "kickoffs": {
            str(team): {str(week): ms for week, ms in games.items()}
            for team, games in schedule.kickoffs.items()
        },
        # a game with no usable date, apart from `kickoffs` so that file keeps its shape and
        # code that does not know this key still loads it
        "unknown_games": sorted([team, week] for team, week in schedule.unknown_games),
    }


def _schedule_from_json(raw: object, season: int, now_ms: int) -> ProSchedule | None:
    """The cached schedule if it is for *season* and at most six hours old, else None."""
    if not isinstance(raw, dict):
        return None
    data = cast("dict[str, object]", raw)
    fetched, kickoffs = data.get("fetched_at_ms"), data.get("kickoffs")
    if (
        data.get("season") != season
        or not isinstance(fetched, int)
        or not 0 <= now_ms - fetched <= SCHEDULE_TTL_MS
        or not isinstance(kickoffs, dict)
    ):
        return None
    try:
        parsed = {
            int(team): {int(week): int(ms) for week, ms in games.items()}
            for team, games in cast("dict[str, dict[str, int]]", kickoffs).items()
        }
        # absent in a file an older run wrote: no unknown game
        unknown = frozenset(
            (int(team), int(week))
            for team, week in cast("list[list[int]]", data.get("unknown_games", []))
        )
    except (TypeError, ValueError, AttributeError):
        return None
    return ProSchedule(season=season, kickoffs=parsed, unknown_games=unknown)


# --- the run -----------------------------------------------------------------------------


@dataclass
class RunState:
    options: LineupOptions
    now: datetime
    now_ms: int
    configs: list[LeagueConfig]
    console: Console
    notified: Notified
    stop_line: str | None
    transport: httpx.BaseTransport | None
    notify_transport: httpx.BaseTransport | None
    news: EspnNewsClient
    sleep: Callable[[float], None]
    schedules: dict[int, ProSchedule] = field(default_factory=dict[int, ProSchedule])
    adapters: dict[str, EspnAdapter] = field(default_factory=dict[str, EspnAdapter])
    stopped_this_run: bool = False
    errors: int = 0
    # seasons whose schedule was already re-read in this pass (one extra read at most, good or not)
    rereads: set[int] = field(default_factory=set[int])

    @property
    def mode(self) -> str:
        if self.stop_line is not None or self.stopped_this_run:
            return MODE_STOPPED
        return MODE_APPLY if self.options.apply else MODE_DRY_RUN

    def adapter(self, config: LeagueConfig) -> EspnAdapter:
        if config.key not in self.adapters:
            self.adapters[config.key] = EspnAdapter.for_league(config, transport=self.transport)
        return self.adapters[config.key]

    def notify(self, config: LeagueConfig, summary: str, lines: list[str], bucket: str) -> None:
        """Print a notice, and POST it to AUDIBLE_NOTIFY_URL if set. Once per text per week."""
        # The relay drops priority <= 1 as info, so routine notices are 3, never lower.
        urgent = summary.startswith(("writes stopped:", "claim writes stopped:", "error "))
        if self.stop_line is not None and "writes stopped" not in summary:
            summary = f"{summary} (writes stopped: {self.stop_line})"
        text = "\n".join([f"Audible {config.name}: {summary}", "", *lines]).rstrip("\n")
        text = self.console.scrub(text)
        title = _ascii_title(text.split("\n", 1)[0])
        key = f"{config.key}|{bucket}|{hashlib.sha256(text.encode()).hexdigest()[:16]}"
        if key in self.notified.texts:
            return
        self.notified.texts.add(key)
        entry = Unsent(
            key, title, text, "5" if urgent else "3", self.now.astimezone(UTC).strftime(UNSENT_TIME)
        )
        url_set = bool(os.environ.get("AUDIBLE_NOTIFY_URL"))
        if url_set:
            # kept BEFORE the POST: a relay that refuses it (or a crash) must not lose it
            self.notified.unsent.append(entry)
        self.notified.save()
        self.console.say(text)
        if not url_set:
            return
        _trim_unsent(self.notified, self.console, self.now_ms)
        sent = _post_notice(self.console, self.notify_transport, entry, text) == "sent"
        if sent and entry in self.notified.unsent:
            self.notified.unsent.remove(entry)
            self.notified.save()

    def week_bucket(self, week: int | None) -> str:
        if week is not None:
            return f"w{week}"
        iso = self.now.isocalendar()
        return f"iso{iso.year}-{iso.week:02d}"


def load_schedule(run: RunState, season: int) -> ProSchedule | None:
    """Cached pro schedule, or fetched with the first league cookie that works.

    Returns None when every league's cookies were refused (each already noticed).
    """
    path = run.options.state_dir / f"schedule-{season}.json"
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
        cached = _schedule_from_json(raw, season, run.now_ms)
    except (OSError, ValueError):
        cached = None
    if cached is not None:
        return cached
    refused: list[LeagueConfig] = []
    for config in (c for c in run.configs if c.season == season):
        try:
            schedule = run.adapter(config).get_pro_schedule(config)
        except EspnAuthError:
            refused.append(config)
            continue
        path.write_text(json.dumps(_schedule_to_json(schedule, run.now_ms)), encoding="utf-8")
        return schedule
    for config in refused:
        notice_401(run, config, None)
    return None


def _ascii_title(line: str) -> str:
    """The notice's first line as an HTTP-header-safe title (ASCII, one line, <= 200 chars)."""
    folded = unicodedata.normalize("NFKD", line).encode("ascii", "ignore").decode("ascii")
    return " ".join(folded.split())[:200]


def notice_401(run: RunState, config: LeagueConfig, week: int | None) -> None:
    run.notify(
        config, f"ESPN 401 for {config.key}: renew cookies", [], run.week_bucket(week)
    )


def run_lineup(
    options: LineupOptions,
    *,
    transport: httpx.BaseTransport | None = None,
    news_transport: httpx.BaseTransport | None = None,
    notify_transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run the lineup picker once. Exit 0 normal, 1 unexpected error, 2 usage, 3 STOP set."""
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
    news = EspnNewsClient(transport=news_transport)
    run = RunState(
        options=options,
        now=now,
        now_ms=int(now.timestamp() * 1000),
        configs=configs,
        console=Console(secrets_for(configs)),
        notified=Notified.load(options.state_dir / "notified.json"),
        stop_line=read_stop(options.state_dir),
        transport=transport,
        notify_transport=notify_transport,
        news=news,
        sleep=sleep,
    )
    try:
        # before any read or early return: what the relay refused last time goes out first
        send_unsent(run.notified, run.console, notify_transport, run.now_ms)
        return _run_all(run)
    finally:
        for adapter in run.adapters.values():
            adapter.close()
        news.close()


def _run_all(run: RunState) -> int:
    for season in sorted({c.season for c in run.configs}):
        try:
            schedule = load_schedule(run, season)
        except Exception as exc:
            run.console.warn(traceback.format_exc())
            first = next(c for c in run.configs if c.season == season)
            run.notify(first, f"error {type(exc).__name__}", [], run.week_bucket(None))
            return EXIT_ERROR
        if schedule is not None:
            run.schedules[season] = schedule

    if not run.schedules:
        return EXIT_OK  # every cookie was refused; each league has been told

    upcoming = [
        ms
        for schedule in run.schedules.values()
        for ms in schedule.all_kickoffs()
        if run.now_ms < ms <= run.now_ms + KICKOFF_WINDOW_MS
    ]
    if not upcoming:
        # Most runs end here, having read no league.
        run.console.say("no NFL kickoff in the next 3 hours; nothing to do")
        return EXIT_OK

    for config in run.configs:
        if config.season not in run.schedules:
            continue
        try:
            _run_league(run, config)
        except EspnAuthError:
            notice_401(run, config, None)
        except Exception as exc:
            run.errors += 1
            run.console.warn(traceback.format_exc())
            run.notify(config, f"error {type(exc).__name__}", [], run.week_bucket(None))
        if run.stopped_this_run:
            break  # nothing more is touched this run, in any league
    if run.stopped_this_run:
        return EXIT_STOP
    return EXIT_ERROR if run.errors else EXIT_OK


def _earliest_moved_kickoff(
    result: LineupResult, kickoffs: dict[int, int | None], roster: list[RosterEntry]
) -> int | None:
    pro_team = {e.player_id: e.pro_team_id for e in roster}
    times = [
        k
        for m in result.moves
        if (k := kickoffs.get(pro_team[m.player_id])) is not None
    ]
    return min(times) if times else None


def _run_league(run: RunState, config: LeagueConfig) -> None:
    adapter = run.adapter(config)
    week = adapter.get_league_week(config)
    nfl_week = week.scoring_period
    bucket = run.week_bucket(nfl_week)
    team_id = espn_my_team_id(list(week.teams), adapter.swid)
    if team_id is None:
        run.notify(config, f"no team for this cookie in {config.key}", [], bucket)
        return
    tier = week.matchup_tier(team_id)
    season_over = nfl_week > LAST_SCORING_PERIOD
    writable = (
        config.key not in READ_ONLY_LEAGUES
        and tier in WRITABLE_PLAYOFF_TIERS
        and not season_over
    )

    try:
        roster = adapter.get_roster(config, team_id, nfl_week)
    except EspnAuthError:
        notice_401(run, config, nfl_week)
        return
    schedule = run.schedules[config.season]
    kickoffs = schedule.week_kickoffs(nfl_week)
    unknown = schedule.unknown_teams(nfl_week)
    result = solve_lineup(
        roster, week.starting_slot_counts, nfl_week, run.now_ms, kickoffs, unknown
    )
    if writable and _lock_disputed(roster, kickoffs, week.starting_slot_counts, run.now_ms):
        # An unstartable starter whose game the cached schedule says is over, though ESPN has not
        # locked him: the schedule may be stale (a game moved). Read it again, once, and decide
        # again; if his kickoff is still past, he is left alone and `stuck` says so.
        fresh = _reread_schedule(run, config)
        if fresh is not None:
            schedule = fresh
            kickoffs = schedule.week_kickoffs(nfl_week)
            unknown = schedule.unknown_teams(nfl_week)
            result = solve_lineup(
                roster, week.starting_slot_counts, nfl_week, run.now_ms, kickoffs, unknown
            )
    pro_kick = {e.player_id: kickoffs.get(e.pro_team_id) for e in roster}

    # News is garnish and costs a request each: only for the players a notice would name.
    named = {m.player_id for m in result.moves} if result.has_guard else set[int]()
    named |= {q.player_id for q in result.questionable}
    headlines: dict[int, str] = {}
    for player_id in sorted(named):
        if player_id < 0:
            continue  # a team defense (negative id) has no player news
        headline = run.news.latest_headline(player_id)
        if headline:
            headlines[player_id] = headline

    _append_log(run, config, nfl_week, roster, result, pro_kick, headlines)

    earliest = _earliest_moved_kickoff(result, kickoffs, roster)
    due = bool(result.moves) and (
        result.has_guard or (earliest is not None and earliest <= run.now_ms + PROJECTION_WAIT_MS)
    )
    move_lines = [_move_line(m, headlines) for m in result.moves]

    if not writable:
        why = (
            f"the season is over (scoring period {nfl_week})"
            if season_over
            else f"read-only this period (matchup tier {tier!r})"
        )
        run.console.say(f"{config.key}: {why}; {len(result.moves)} move(s) not considered")
        if (
            config.key not in READ_ONLY_LEAGUES
            and not season_over
            and tier is not None
            and tier not in KNOWN_PLAYOFF_TIERS
        ):
            _tier_notice(run, config, nfl_week, tier, bucket)
        return

    _odd_notice(run, config, nfl_week, roster, result, bucket)

    plural = "s" if len(result.moves) != 1 else ""
    who = _who_moved(result.moves)
    # STOP was read once at the start of the pass; a pass can last minutes (read-backs sleep),
    # and another process may write STOP in that time. Read it again right before each write.
    if run.stop_line is None:
        run.stop_line = read_stop(run.options.state_dir)
    if due and run.stop_line is None and run.options.apply:
        failure = _apply(run, config, adapter, team_id, nfl_week, roster, result)
        if failure is None:
            q_made, _ = _question_lines(run, config, nfl_week, result, headlines)
            run.notify(
                config, f"{len(result.moves)} lineup move{plural} made, week {nfl_week}: {who}",
                move_lines + q_made, bucket,
            )
            return
        first = write_stop(
            run.options.state_dir, run.now, config.key, failure.cause, list(result.moves),
            refused=failure.refused,
        )
        run.stopped_this_run = True
        run.notify(
            config, f"writes stopped: {first}",
            _stop_lines(result, refused=failure.refused) + move_lines, bucket,
        )
        return

    lines = list(move_lines) if due else []
    summary: str | None = None
    if due and run.stop_line is not None:
        summary = f"{len(result.moves)} lineup move{plural} not made, week {nfl_week}: {who}"
    elif due:
        summary = (
            f"{len(result.moves)} lineup move{plural} would be made, week {nfl_week} (dry run):"
            f" {who}"
        )
    q_lines, q_names = _question_lines(run, config, nfl_week, result, headlines)
    if summary is None and q_lines:
        s_ = "s" if len(q_lines) != 1 else ""
        more = f" (+{len(q_names) - 1} more)" if len(q_names) > 1 else ""
        summary = f"{len(q_lines)} QUESTIONABLE starter{s_}, week {nfl_week}: {q_names[0]}{more}"
    if summary is not None:
        run.notify(config, summary, lines + q_lines, bucket)


def _lock_disputed(
    roster: list[RosterEntry],
    kickoffs: dict[int, int | None],
    starting: dict[int, int],
    now_ms: int,
) -> bool:
    """Is an Out, IR, Doubtful or suspended starter's game over by the schedule while ESPN says
    he is not locked? (A kickoff within two minutes is not a dispute: ESPN has not locked yet.)"""
    for e in roster:
        kickoff = kickoffs.get(e.pro_team_id)
        if (
            e.injury_status in UNSTARTABLE_STATUSES
            and e.slot in starting
            and not e.locked
            and kickoff is not None
            and kickoff <= now_ms
        ):
            return True
    return False


def _reread_schedule(run: RunState, config: LeagueConfig) -> ProSchedule | None:
    """The pro schedule read again, past the cache, at most once per season and pass.

    A good read replaces the cache file and ``run.schedules`` (so the leagues after this one use
    it). Any failure, a 401 included, says nothing, leaves the cache file as it was and keeps the
    old schedule: the answer to a failed re-read is the answer the cache already gave.
    """
    season = config.season
    if season in run.rereads:
        return None
    run.rereads.add(season)
    path = run.options.state_dir / f"schedule-{season}.json"
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        fresh = run.adapter(config).get_pro_schedule(config)
        tmp.write_text(json.dumps(_schedule_to_json(fresh, run.now_ms)), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        return None
    run.schedules[season] = fresh
    return fresh


def _tier_notice(run: RunState, config: LeagueConfig, week: int, tier: str, bucket: str) -> None:
    """The lineup stays read-only for a matchup tier the code does not know (or a matchup with
    none); said once per league and week, the tier first so a new one is a new notice."""
    run.notify(
        config,
        f"lineup read-only: unknown matchup tier {tier!r}, week {week}",
        [
            "No lineup move is made this week; a starter who is Out stays in.",
            "Check the matchup in the ESPN app.",
        ],
        bucket,
    )


def _odd_notice(
    run: RunState,
    config: LeagueConfig,
    week: int,
    roster: list[RosterEntry],
    result: LineupResult,
    bucket: str,
) -> None:
    """One notice of its own for what the solver could not settle, never mixed into the moves,
    STOP or QUESTIONABLE notices: an injury status it does not know, an unstartable starter
    ESPN has not locked who stays in, and a player whose game this week has no time yet.
    An unstartable player the pass itself moves into a starting slot is "planned for" that slot,
    not "left in" it: nobody healthy could be moved there instead.

    Each line is said once (marked in ``Notified.questionable`` under an ``odd:`` key). The first
    line of the notice names the first new player and what is wrong with him, plus ``(+N more)``
    and the week: Haven's relay drops a second open notice with the same first line.
    """
    by_id = {e.player_id: e for e in roster}
    moved = {m.player_id for m in result.moves}
    found: list[tuple[str, str, str]] = []  # (key, what is wrong, line)
    for pid, (name, status) in zip(result.unknown_status_ids, result.unknown_statuses, strict=True):
        found.append((
            f"odd:status:{pid}:{status}",
            f"{name} unknown status {status!r}",
            f"{name}: injury status {status!r} is not one I know; he is started as healthy",
        ))
    for pid, text in zip(result.stuck_ids, result.stuck, strict=True):
        entry = by_id[pid]
        if entry.locked:
            continue  # ESPN has locked him: he has played or is playing
        slot = slot_name(result.targets.get(pid, entry.slot))
        if pid in moved:
            # the pass moves him into (or between) starting slots, so "left in" and "no move was
            # made" would be false: say what is planned and why nobody healthy replaces him
            plan = f"planned for {slot}; no healthy player is available to move there"
            found.append((f"odd:planned:{pid}:{text}", f"{text}, {plan}", f"{text}: {plan}"))
            continue
        found.append((
            f"odd:stuck:{pid}:{text}",
            f"{text}, left in {slot}",
            f"{text}: still in {slot}; no move was made for him and ESPN has not locked him",
        ))
    for pid in result.unknown_kickoff_ids:
        entry = by_id[pid]
        found.append((
            f"odd:kickoff:{pid}",
            f"{entry.name} game time unknown",
            f"{entry.name} ({slot_name(entry.slot)}): his team's game this week has no time yet;"
            " he is left where he is",
        ))
    fresh = [
        (key, what, line)
        for key, what, line in found
        if f"{config.key}|w{week}|{key}" not in run.notified.questionable
    ]
    if not fresh:
        return
    run.notified.questionable.update(f"{config.key}|w{week}|{key}" for key, _, _ in fresh)
    run.notified.save()
    more = f" (+{len(fresh) - 1} more)" if len(fresh) > 1 else ""
    run.notify(config, f"{fresh[0][1]}{more}, week {week}", [line for _, _, line in fresh], bucket)


def _question_lines(
    run: RunState,
    config: LeagueConfig,
    week: int,
    result: LineupResult,
    headlines: dict[int, str],
) -> tuple[list[str], list[str]]:
    """(lines, names) for QUESTIONABLE starters not yet mentioned this week; marks them mentioned.

    Marking happens here, when the lines are built for a notice that is about to be sent, so a
    player is named once per week however many 15-minute runs see him.
    """
    lines: list[str] = []
    names: list[str] = []
    for q in result.questionable:
        key = f"{config.key}|w{week}|{q.player_id}"
        if key in run.notified.questionable:
            continue
        run.notified.questionable.add(key)
        lines.append(_question_line(q, headlines))
        names.append(q.name)
    if lines:
        run.notified.save()
    return lines, names


def _question_line(q: QuestionableStarter, headlines: dict[int, str]) -> str:
    text = f"QUESTIONABLE: {q.name} ({slot_name(q.slot)}) kicks off {_clock(q.kickoff_ms)}"
    headline = headlines.get(q.player_id)
    return f"{text} | {headline}" if headline else text


def _move_line(move: LineupMove, headlines: dict[int, str]) -> str:
    text = f"{move.name}: {slot_name(move.from_slot)} -> {slot_name(move.to_slot)} ({move.reason})"
    headline = headlines.get(move.player_id) if move.reason.startswith("guard:") else None
    return f"{text} | {headline}" if headline else text


def _who_moved(moves: tuple[LineupMove, ...]) -> str:
    """The end of the first line of a lineup-moves notice: ``<first player out> out, <first
    player in> in`` (what exists of the two, else the first moved player), then ``(+N more)``
    for the other moves. The relay keys a notice by its first line, so two different changes
    must not share one."""
    if not moves:
        return ""
    out = next((m for m in moves if m.to_slot == BENCH_LINEUP_SLOT), None)
    into = next(
        (m for m in moves if m.from_slot == BENCH_LINEUP_SLOT and m.to_slot != BENCH_LINEUP_SLOT),
        None,
    )
    named = [m for m in (out, into) if m is not None]
    if not named:  # only moves between starting slots
        text, shown = moves[0].name, 1
    else:
        text = ", ".join(f"{m.name} {'out' if m is out else 'in'}" for m in named)
        shown = len(named)
    rest = len(moves) - shown
    return f"{text} (+{rest} more)" if rest > 0 else text


def _stop_lines(result: LineupResult, *, refused: bool) -> list[str]:
    """What the writes-stopped notice says of the moves: after a refusal nobody was moved; after
    anything else the change may have been made, and each move can be undone if it was."""
    if refused:
        return ["not made:"]
    return ["the change may have been made: check the ESPN app"] + [
        f"undo: {m.name} back to {slot_name(m.from_slot)}" for m in result.moves
    ]


@dataclass(frozen=True, slots=True)
class _WriteFailure:
    cause: str
    # ESPN answered with a 4xx other than 408: it refused the change and nobody was moved
    refused: bool = False


def _apply(
    run: RunState,
    config: LeagueConfig,
    adapter: EspnAdapter,
    team_id: int,
    week: int,
    roster: list[RosterEntry],
    result: LineupResult,
) -> _WriteFailure | None:
    """One transaction, then read back. Returns None on success, else the cause for STOP.

    ANY exception between sending the POST and a matching read-back is a STOP: after the POST
    we no longer know what ESPN holds, and the only safe answer to that is to stop writing.
    """
    items = [LineupItem(m.player_id, m.from_slot, m.to_slot) for m in result.moves]
    expected = dict(result.targets)
    try:
        response = adapter.post_lineup(config, team_id, week, items)
        if not 200 <= response.status_code < 300:
            code = response.status_code
            return _WriteFailure(
                f"write answered HTTP {code}", refused=400 <= code < 500 and code != 408
            )
        try:
            response.json()
        except ValueError:
            return _WriteFailure("write answer was not JSON")
        for _ in range(READBACK_ATTEMPTS):
            run.sleep(READBACK_INTERVAL_S)
            now_roster = adapter.get_roster(config, team_id, week)
            if {e.player_id: e.slot for e in now_roster} == expected:
                return None
        return _WriteFailure(f"read-back never matched after {READBACK_ATTEMPTS} reads")
    except Exception as exc:
        return _WriteFailure(f"{type(exc).__name__} between the write and its read-back")


def _append_log(
    run: RunState,
    config: LeagueConfig,
    week: int,
    roster: list[RosterEntry],
    result: LineupResult,
    kickoff_by_player: dict[int, int | None],
    headlines: dict[int, str],
) -> None:
    """One JSON line per rostered player. The 2027 news gate reads these."""
    directory = run.options.state_dir / "log"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = iso_utc(run.now_ms)
    rows = [
        json.dumps(
            {
                "time": stamp,
                "league": config.key,
                "week": week,
                "player_id": e.player_id,
                "name": e.name,
                "slot": e.slot,
                "target_slot": result.targets.get(e.player_id, e.slot),
                "injury_status": e.injury_status,
                "projection": e.projection,
                "kickoff": iso_utc(kickoff_by_player.get(e.player_id)),
                "locked": e.player_id in result.locked,
                "headline": headlines.get(e.player_id),
                "mode": run.mode,
            },
            sort_keys=True,
        )
        for e in roster
    ]
    with (directory / f"{run.now.strftime('%Y-%m-%d')}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(run.console.scrub("\n".join(rows)) + "\n")
