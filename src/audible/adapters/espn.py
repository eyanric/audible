"""ESPN adapter -- League B (private league 6012). Cookie auth, one file.

It rides an unofficial API, so everything it touches lives here: when ESPN moves a field,
this is the only file that changes.

  * **Auth** is two browser cookies, ``espn_s2`` and ``SWID`` (braces kept), read from the
    environment or the repo's ``.env``. Reads only, with ONE exception:
    :meth:`EspnAdapter.post_lineup`, the lineup move the autopilot makes for Eric's own
    team (pitch ``docs/pitches/espn-autopilot.md``). Nothing else here writes to ESPN.
  * **The player pool** comes from the league endpoint under ``view=kona_player_info`` with
    an ``X-Fantasy-Filter`` header. ``sortDraftRanks`` is MANDATORY: without a sort the
    endpoint answers 200 with zero players, which reads downstream as "nobody is available"
    rather than as a failure. The pool saturates at 1,026, so the limit is a guard, not a
    target, and an empty pool is raised rather than returned.
  * **Points never come from ESPN for offense.** Raw stat lines are translated into our
    Sleeper-vocabulary stat keys and scored by the deterministic engine against this
    league's own weights -- including its position-scoped receptions (WR/TE 0.5, RB 0.0).
  * **K and D/ST fall back to ESPN's own projected total.** ESPN reuses statIds across those
    two positions, and our config models neither yards-allowed nor kicker miss distance, so
    there is no faithful translation to make. The fallback is counted, never hidden: see
    :attr:`EspnAdapter.source_counts` and :data:`SPECIALIST_GAP`.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import httpx

from ..config.schema import LeagueConfig
from ..models.player import PlayerProjection, RawPlayerLine
from ..scoring.engine import score_stat_line
from .cache import JsonCache

log = logging.getLogger("audible.espn")

BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons"

# Which of ESPN's per-season draft ranks League B is served. Per-season ranks exist
# 400/400 for 2023-2025 and are ABSENT for 2021-2022 -- sorting by a rank type that
# isn't there returns arbitrary order silently, which is why the pool assertion below
# is not optional.
#
# ESPN serves four types on every player (STANDARD, PPR, ELIMINATION, SUPERFLEX). Do not
# read STANDARD as a zero-PPR ranking: measured over the 2026 pool it is the SAME ordering
# as PPR at the top and diverges only for non-receiving backs (Derrick Henry STANDARD #10
# vs PPR #19). STANDARD is still the right one here -- this league pays RBs nothing per
# reception -- but anything treating it as a 0-PPR market baseline will be wrong.
RANK_TYPE = "STANDARD"

# ESPN defaultPositionId -> our position bucket. League B rosters no IDP, so the six
# offensive/specialist ids are the whole map; anything else is dropped by `config.positions`.
POSITION_ID_TO_BUCKET: dict[int, str] = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "DEF"}
BUCKET_TO_POSITION_ID: dict[str, int] = {v: k for k, v in POSITION_ID_TO_BUCKET.items()}

# Positions whose raw stat line we can translate exactly. K and D/ST are deliberately absent.
TRANSLATED_POSITIONS = frozenset({"QB", "RB", "WR", "TE"})

SPECIALIST_GAP = (
    "K and D/ST are scored from ESPN's own projected total, not from a translated stat "
    "line: our vocabulary models neither D/ST yards-allowed nor kicker miss distance. "
    "Measured board error is 0.000000 (90 players). The D/ST yards-allowed gap is latent: "
    "a mean of -16.3 pts/season (range -37.8 to +5.3) if D/ST were ever translated."
)

UNTRANSLATED_GAP = (
    "Offensive players whose projected line holds nothing our vocabulary covers also fall "
    "back to ESPN's total. Measured on the 2026 pool: 431 are projected for nothing at all "
    "(0.0 either way) and 74 are pure return specialists scored on return yards/TDs, which "
    "this league does not pay. The largest of them projects 65 pts against a WR replacement "
    "level of 182, so none can reach a starting lineup or move a baseline."
)

# BOTH passing-yard stats live in this map, and translation is filtered by what the league
# actually SCORES -- see `scored_stat_ids` and `translate_stat_line`.
#
# ESPN ships both on every line regardless of scoring. Measured 2026-09-02 on Josh Allen:
# the 2025 actual line carries statId 3 = 3668 AND statId 8 = 139; the 2026 projection
# carries 3949.1 and 157. They are the same yards counted two ways.
#
# League 6012 pays the BUCKET (statId 8, one point per completed 25 yards). League 485267278
# pays the RAW stat (statId 3, 0.04/yd) and carries no bucket scoring item at all. A static
# map holding both would double-count every quarterback; a static map holding one would score
# zero passing yards for whichever league uses the other. Hence the filter.
#
# Converting the bucket back to yards reproduces ESPN's number exactly through our own
# `pass_yd` weight (25 x 0.04 = 1.0), so the league stays data and the scoring engine keeps
# one weights table with no ESPN branch in it.
#
# The same bucketing is why a Sleeper-sourced board reads QBs ~2% high: 0.04/yd is
# continuous, ESPN's bucket floors every partial 25 yards away. Measured on Josh Allen's
# 2026 projection: statId 3 = 3944.73 yards, statId 8 = 157 buckets (3925 yards).
PASS_YARD_BUCKET = 25.0
RAW_PASS_YARDS_STAT_ID = 3

# ESPN statId -> (our stat key, multiplier into that key's units).
#
# statId 63 -- an offensive fumble recovered for a touchdown, paid 6.0 -- was deliberately
# left out of this table, and the residual it caused was recorded in docs/STATE.md as
# unexplained: QB -0.233, RB -0.069, WR -0.045, TE -0.022 points across a full season on the
# 2026 projections. It is now IDENTIFIED and PAID.
#
# It is the same event nflverse calls `fumble_recovery_tds`, which `sim/roundtrip.py` pays at
# 6.0 to reproduce ESPN's season totals to the cent. Leaving it unmapped meant our
# recomputation of ESPN's own numbers could never be exact, and "a small documented residual"
# is a weaker check than "exact": it has room in it for the NEXT unmapped stat to hide.
#
# On ACTUALS it is an integer and rare -- one carrier in the whole 2025 corpus for 73131979
# (Woody Marks, worth exactly 6.00) -- which is why the actuals path was already exact for
# most samples. On PROJECTIONS it is a small fraction on nearly every line, which is where
# the per-position residuals above came from.
#
# The key `fum_rec_td` is not new vocabulary: League A already scores it
# (leagues/sleeper_boyfun.toml). Each ESPN league config now carries its own weight, because
# `verify_scoring` compares this table against the league's live scoring items and an absent
# config key reads as 0.0 -- so mapping without weighting would turn a silent residual into
# four noisy drift rows per league.
STAT_ID_TO_KEY: dict[int, tuple[str, float]] = {
    3: ("pass_yd", 1.0),
    4: ("pass_td", 1.0),
    8: ("pass_yd", PASS_YARD_BUCKET),
    19: ("pass_2pt", 1.0),
    20: ("pass_int", 1.0),
    24: ("rush_yd", 1.0),
    25: ("rush_td", 1.0),
    26: ("rush_2pt", 1.0),
    42: ("rec_yd", 1.0),
    43: ("rec_td", 1.0),
    44: ("rec_2pt", 1.0),
    53: ("rec", 1.0),
    63: ("fum_rec_td", 1.0),
    72: ("fum_lost", 1.0),
}

# ESPN proTeamId -> abbreviation (display only; the nflverse join rides gsis_id elsewhere).
PRO_TEAM_BY_ID: dict[int, str] = {
    1: "ATL", 2: "BUF", 3: "CHI", 4: "CIN", 5: "CLE", 6: "DAL", 7: "DEN", 8: "DET",
    9: "GB", 10: "TEN", 11: "IND", 12: "KC", 13: "LV", 14: "LAR", 15: "MIA", 16: "MIN",
    17: "NE", 18: "NO", 19: "NYG", 20: "NYJ", 21: "PHI", 22: "ARI", 23: "PIT", 24: "LAC",
    25: "SF", 26: "SEA", 27: "TB", 28: "WSH", 29: "CAR", 30: "JAX", 33: "BAL", 34: "HOU",
}

# The pool saturates at 1,026; ask for well past it so saturation is observed, not imposed.
POOL_LIMIT = 2000

# ESPN lineup-slot id -> the slot name our config uses. Only the ids League B actually rosters
# are mapped; a non-zero count on any other id is reported as unknown rather than ignored,
# because a slot we quietly skip is a slot whose drift never shows up.
LINEUP_SLOT_TO_NAME: dict[int, str] = {
    0: "QB", 2: "RB", 4: "WR", 6: "TE", 16: "DEF", 17: "K", 23: "FLEX",
}
# Bench and IR never demand a weekly starter -- the same exclusion the Sleeper guard makes.
NON_STARTER_LINEUP_SLOTS = frozenset({20, 21})
IR_LINEUP_SLOT = 21

# Pre-draft, mDraftDetail serves a COMPLETE placeholder slate -- 128 entries for an 8-team,
# 16-round draft -- every one with playerId -1. Counting rows instead of real picks reports a
# finished draft before the first selection is made.
UNDRAFTED_PLAYER_ID = -1

# How often the draft poll skips its conditional request and takes a full body anyway.
# At the cockpit's 5s poll that is roughly every 30 seconds -- a third of a ninety-second
# pick clock. See the reasoning in `get_draft_detail`: it bounds how long a non-advancing
# ETag could hide picks, a question nothing in this repo has ever been able to settle.
DRAFT_FULL_BODY_EVERY = 6

# Stat ids that mean the SAME quantity counted differently, most-preferred first. ESPN ships
# every member of a group on every line regardless of which one the league pays, so without a
# league's scored set exactly one member may be read or the quantity is counted twice.
#
# The bucket leads because it is what league 6012 pays and what this adapter has always read;
# an unfiltered caller therefore keeps the behaviour it had before the raw stat was mapped.
_EQUIVALENT_STAT_IDS: tuple[tuple[int, ...], ...] = (
    (8, 3),  # passing yards: 25-yard buckets, then raw yards
)


def _resolve_equivalents(present: set[int]) -> set[int]:
    """Drop all but the most-preferred member of each equivalence group."""
    out = set(present)
    for group in _EQUIVALENT_STAT_IDS:
        seen = [stat_id for stat_id in group if stat_id in out]
        for redundant in seen[1:]:
            out.discard(redundant)
    return out


def _auth_missing(config: LeagueConfig) -> str:
    return (
        f"ESPN credentials missing for [{config.key}] (league {config.league_id}): set "
        f"{config.espn_swid_env} (keep the curly braces) and {config.espn_s2_env} in .env. "
        "These leagues are private; both cookies are required."
    )


def _auth_rejected(config: LeagueConfig) -> str:
    """A 401/403 from a league whose cookies WERE sent.

    It names the league and the two env keys deliberately. The failure this distinguishes is
    not "no cookie" -- that is caught before the request goes out -- but "a valid session for
    the WRONG ACCOUNT". ESPN answers both with a bare 401, and a generic "re-pull your
    cookies" sends you to re-copy credentials that were never the problem. Two of these
    leagues live on one ESPN account and one lives on another, so pointing a league at the
    other account's keys is a real, easy mistake with an unhelpful error.
    """
    return (
        f"ESPN rejected the cookies for [{config.key}] (league {config.league_id}). They were "
        f"read from {config.espn_swid_env} / {config.espn_s2_env}. Either that session "
        "expired, or those keys hold a DIFFERENT ESPN account's session -- an account that "
        "cannot see this league answers with exactly this 401. Check which account owns the "
        "league BEFORE you re-pull cookies: fantasy.espn.com -> DevTools -> Application -> "
        "Cookies."
    )


class EspnAuthError(RuntimeError):
    """Cookies absent, rejected, or expired -- always actionable, never a traceback."""


class EspnDataError(RuntimeError):
    """ESPN answered, but with something the board cannot be built from."""


# --- credentials -----------------------------------------------------------------------
# .env is read directly rather than pulling in python-dotenv: two cookies do not justify a
# runtime dependency, and this keeps the secret path inside the one quarantined file.
_REPO_ROOT = Path(__file__).resolve().parents[3]
_dotenv_cache: dict[str, str] | None = None


def _dotenv() -> dict[str, str]:
    global _dotenv_cache
    if _dotenv_cache is None:
        values: dict[str, str] = {}
        path = _REPO_ROOT / ".env"
        if path.exists():
            for raw in path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, _, value = line.partition("=")
                values[name.strip()] = value.strip().strip('"').strip("'")
        _dotenv_cache = values
    return _dotenv_cache


def _cookie(name: str) -> str | None:
    return os.environ.get(name) or _dotenv().get(name) or None


# --- stat-line translation -------------------------------------------------------------


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _int(value: object) -> int:
    """An untyped ESPN id as an int. -1 is no position, no team, and no stat."""
    number = _number(value)
    return int(number) if number is not None else -1


def translate_stat_line(
    raw: Mapping[str, Any], position: str, scored_ids: frozenset[int] | None = None
) -> dict[str, float]:
    """ESPN's ``{statId: value}`` line -> our stat vocabulary, for *position*.

    Unmapped statIds are dropped rather than guessed at; a position we cannot translate
    (K, D/ST) yields ``{}``, which is the caller's signal to fall back to ESPN's own total.

    ``scored_ids`` is the set of stat ids the league actually pays for, from
    :meth:`EspnAdapter.scored_stat_ids`. It matters because ESPN ships both passing-yard
    stats on every line: without the filter, a map holding both double-counts every
    quarterback. Omitted, every mapped id is translated -- correct only for a league that
    scores at most one of an equivalent pair.
    """
    numeric: dict[int, float] = {}
    for stat_id, value in raw.items():
        number = _number(value)
        if number is None:
            continue
        try:
            numeric_id = int(stat_id)
        except (TypeError, ValueError):
            continue
        if numeric_id in STAT_ID_TO_KEY:
            numeric[numeric_id] = number

    if scored_ids is None:
        allowed = _resolve_equivalents(set(numeric))
    else:
        # The league's own answer, but still resolved: a league that somehow pays both
        # members would otherwise double-count, and that is not a failure worth allowing.
        allowed = _resolve_equivalents({i for i in numeric if i in scored_ids})

    out: dict[str, float] = {}
    for numeric_id, number in numeric.items():
        if numeric_id not in allowed:
            continue
        key, factor = STAT_ID_TO_KEY[numeric_id]
        out[key] = out.get(key, 0.0) + number * factor

    # If ESPN ever stops shipping the bucketed stat, fall back to raw passing yards rather
    # than serving a QB projected to throw for nothing -- which would look like data, not
    # like a break. Scoped to QB because only there is a missing passing line implausible.
    if position == "QB" and "pass_yd" not in out and (
        scored_ids is None or RAW_PASS_YARDS_STAT_ID in scored_ids
    ):
        raw_yards = _number(raw.get(str(RAW_PASS_YARDS_STAT_ID)))
        if raw_yards is not None:
            out["pass_yd"] = raw_yards
    return out


def _projected_stat_set(player: Mapping[str, Any], season: int) -> dict[str, Any] | None:
    """The season-total PROJECTION (statSourceId 1, statSplitTypeId 0) for *season*."""
    for stat_set in player.get("stats") or []:
        if (
            stat_set.get("seasonId") == season
            and stat_set.get("statSourceId") == 1
            and stat_set.get("statSplitTypeId") == 0
        ):
            return dict(stat_set)
    return None


def _draft_rank(player: Mapping[str, Any]) -> float | None:
    entry = (player.get("draftRanksByRankType") or {}).get(RANK_TYPE) or {}
    rank = _number(entry.get("rank"))
    return rank if rank is not None and rank > 0 else None


def pool_filter(limit: int = POOL_LIMIT) -> str:
    """The X-Fantasy-Filter payload for the player pool.

    ``sortDraftRanks`` is load-bearing: drop it and the endpoint returns 200 with an empty
    player list and no error of any kind.
    """
    return json.dumps(
        {
            "players": {
                "filterStatus": {"value": ["FREEAGENT", "WAIVERS", "ONTEAM"]},
                "limit": limit,
                "offset": 0,
                "sortDraftRanks": {"sortPriority": 100, "sortAsc": True, "value": RANK_TYPE},
            }
        }
    )


# Which path produced a player's points. Only the first is ours; the other two hand the
# number back to ESPN, and both are counted so neither can pass for a computed projection.
SOURCE_STAT_LINE = "stat_line"  # translated into our vocabulary, scored by our engine
SOURCE_SPECIALIST = "vendor_specialist"  # K / D-ST -- see SPECIALIST_GAP
SOURCE_UNTRANSLATED = "vendor_untranslated"  # offense we cannot read -- see UNTRANSLATED_GAP


@dataclass(frozen=True, slots=True)
class _PoolEntry:
    line: RawPlayerLine
    source: str
    espn_points: float


# --- the in-season lineup surface (autopilot) ------------------------------------------
# Everything the lineup picker reads or writes on ESPN lives in this block and in the
# `EspnAdapter` methods below it, so a changed field is still a one-file fix. Parsers here
# are pure (payload in, record out) and tested from fixtures; the methods only fetch.

WRITE_BASE = "https://lm-api-writes.fantasy.espn.com/apis/v3/games/ffl/seasons"
NEWS_URL = "https://site.api.espn.com/apis/fantasy/v2/games/ffl/news/players"

BENCH_LINEUP_SLOT = 20  # football's bench; the baseball client's 16 is football's D/ST

# `lineupSlotCounts` keys that are not starting slots. Bench and IR never demand a starter.
NON_STARTING_SLOTS = NON_STARTER_LINEUP_SLOTS

# Matchups whose loser is not eliminated from the title race, i.e. where Eric is still
# playing for something and a lineup write is wanted. Anything else is read-only.
WRITABLE_PLAYOFF_TIERS = frozenset({"NONE", "WINNERS_BRACKET"})

# Every tier name the code, the tests and the docs know. A name outside this set (or no tier on
# a matchup that exists) is read-only like the consolation tiers, but the lineup run says so.
KNOWN_PLAYOFF_TIERS = WRITABLE_PLAYOFF_TIERS | frozenset(
    {"LOSERS_BRACKET", "LOSERS_CONSOLATION_LADDER", "WINNERS_CONSOLATION_LADDER"}
)


@dataclass(frozen=True, slots=True)
class LeagueWeek:
    """The league-level facts a lineup run needs, from one multi-view league read."""

    scoring_period: int  # the NFL week (status.latestScoringPeriod)
    matchup_period: int  # status.currentMatchupPeriod
    teams: tuple[dict[str, Any], ...]  # raw, for `espn_my_team_id` (owners live here)
    schedule: tuple[dict[str, Any], ...]  # raw matchup items
    slot_counts: dict[int, int]  # every lineupSlotCounts entry, bench and IR included
    lock_type: str | None  # settings.rosterSettings.lineupLocktimeType
    # settings.scheduleSettings.matchupPeriods: matchup period id -> its scoring periods. Empty
    # when ESPN did not send it (an older payload): callers then know only the current period.
    matchup_periods: dict[int, tuple[int, ...]] = field(default_factory=dict[int, tuple[int, ...]])

    @property
    def starting_slot_counts(self) -> dict[int, int]:
        """Only slots that demand a starter: bench (20), IR (21) and zero counts removed."""
        return {s: n for s, n in self.slot_counts.items() if n > 0 and s not in NON_STARTING_SLOTS}

    def matchup_tier(self, team_id: int) -> str | None:
        """``playoffTierType`` of *team_id*'s matchup this matchup period, or None if he has
        none (a bye, or eliminated): a missing matchup is a different answer from ``"NONE"``."""
        return self.matchup_tier_in(team_id, self.matchup_period)

    def matchup_period_of(self, scoring_period: int) -> int | None:
        """The matchup period containing *scoring_period*, from ``matchup_periods``; None when
        the mapping does not name it."""
        for period, scoring in sorted(self.matchup_periods.items()):
            if scoring_period in scoring:
                return period
        return None

    def matchup_tier_in(self, team_id: int, matchup_period: int) -> str | None:
        """As :meth:`matchup_tier`, for the schedule item of *matchup_period*."""
        for item in self.schedule:
            if _int(item.get("matchupPeriodId")) != matchup_period:
                continue
            for side in ("home", "away"):
                team = item.get(side)
                if isinstance(team, dict) and _int(team.get("teamId")) == team_id:
                    tier = item.get("playoffTierType")
                    return str(tier) if tier is not None else ""
        return None


def parse_matchup_periods(settings: Mapping[str, Any]) -> dict[int, tuple[int, ...]]:
    """``scheduleSettings.matchupPeriods`` ({"16": [16], "17": [17]}) with int keys. A key or
    period that is not an integer is skipped; a missing or odd block gives an empty mapping."""
    block = settings.get("scheduleSettings")
    raw = block.get("matchupPeriods") if isinstance(block, dict) else None
    out: dict[int, tuple[int, ...]] = {}
    for key, periods in (raw if isinstance(raw, dict) else {}).items():
        if not isinstance(periods, list):
            continue
        try:
            period = int(key)
        except (TypeError, ValueError):
            continue
        scoring = tuple(sorted({p for p in periods if _strict_int(p) is not None}))
        if scoring:
            out[period] = scoring
    return out


def parse_league_week(payload: Mapping[str, Any]) -> LeagueWeek:
    """Build a :class:`LeagueWeek` from the league payload; raise if the week is unreadable.

    A week we cannot read must stop the run rather than default to week 0, because every
    later lookup (projection, kickoff, bye) is keyed on it.
    """
    status = payload.get("status")
    status = status if isinstance(status, dict) else {}
    scoring = _number(status.get("latestScoringPeriod"))
    matchup = _number(status.get("currentMatchupPeriod"))
    if scoring is None or matchup is None:
        raise EspnDataError("ESPN returned no status.latestScoringPeriod / currentMatchupPeriod.")
    settings = payload.get("settings")
    settings = settings if isinstance(settings, dict) else {}
    roster_settings = settings.get("rosterSettings")
    roster_settings = roster_settings if isinstance(roster_settings, dict) else {}
    lock = roster_settings.get("lineupLocktimeType")
    teams = payload.get("teams")
    schedule = payload.get("schedule")
    return LeagueWeek(
        matchup_periods=parse_matchup_periods(settings),
        scoring_period=int(scoring),
        matchup_period=int(matchup),
        teams=tuple(t for t in (teams if isinstance(teams, list) else []) if isinstance(t, dict)),
        schedule=tuple(
            s for s in (schedule if isinstance(schedule, list) else []) if isinstance(s, dict)
        ),
        slot_counts=EspnAdapter._lineup_slot_counts_from(settings),
        lock_type=str(lock) if lock is not None else None,
    )


@dataclass(frozen=True, slots=True)
class WaiverTeam:
    """One team's place in the waiver order (mTeam view)."""

    team_id: int
    waiver_rank: int | None  # 1 claims first
    acquisitions: int | None  # transactionCounter.acquisitions


def _strict_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_waiver_teams(payload: Mapping[str, Any]) -> tuple[WaiverTeam, ...]:
    """``teams[]`` of an mTeam payload as :class:`WaiverTeam`, sorted by team id. A team
    without an integer id is skipped; a rank or count that is not an int is None."""
    teams = payload.get("teams")
    out: list[WaiverTeam] = []
    for t in teams if isinstance(teams, list) else []:
        if not isinstance(t, dict):
            continue
        team_id = _strict_int(t.get("id"))
        if team_id is None:
            continue
        counter = t.get("transactionCounter")
        counter = counter if isinstance(counter, dict) else {}
        out.append(
            WaiverTeam(
                team_id=team_id,
                waiver_rank=_strict_int(t.get("waiverRank")),
                acquisitions=_strict_int(counter.get("acquisitions")),
            )
        )
    return tuple(sorted(out, key=lambda w: w.team_id))


@dataclass(frozen=True, slots=True)
class RosterEntry:
    """One rostered player as the lineup picker needs him, for one scoring period."""

    player_id: int
    name: str
    slot: int  # lineupSlotId: a starting slot, 20 bench, 21 IR
    locked: bool  # playerPoolEntry.lineupLocked
    eligible_slots: tuple[int, ...]
    pro_team_id: int
    injury_status: str | None  # absent on D/STs: no status, never benched for status
    position_id: int
    projection: float | None  # this week's ESPN projection in league scoring; None = none
    # (scoring period, projection) for each period asked for via ``weeks``, sorted by period.
    # A tuple of pairs keeps the dataclass frozen and hashable; use ``dict(x.projections)``.
    projections: tuple[tuple[int, float], ...] = ()


def week_projection(player: Mapping[str, Any], season: int, week: int) -> float | None:
    """This week's ESPN projection (``appliedTotal``, i.e. league scoring), or None.

    The item is statSourceId 1 (projected), statSplitTypeId 1 (a single scoring period), for
    exactly this season and week. Season totals and other weeks must not stand in for it.
    """
    for item in player.get("stats") or []:
        if not isinstance(item, dict):
            continue
        if (
            _int(item.get("seasonId")) == season
            and _int(item.get("statSourceId")) == 1
            and _int(item.get("statSplitTypeId")) == 1
            and _int(item.get("scoringPeriodId")) == week
        ):
            return _number(item.get("appliedTotal"))
    return None


def week_projections(
    player: Mapping[str, Any], season: int, weeks: Sequence[int]
) -> tuple[tuple[int, float], ...]:
    """:func:`week_projection` for each period in *weeks*, as ``(period, points)`` pairs sorted
    by period. A period with no projection is left out."""
    out: list[tuple[int, float]] = []
    for w in sorted(set(weeks)):
        value = week_projection(player, season, w)
        if value is not None:
            out.append((w, value))
    return tuple(out)


def parse_roster_entries(
    payload: Mapping[str, Any],
    team_id: int,
    *,
    season: int,
    week: int,
    weeks: Sequence[int] = (),
) -> list[RosterEntry]:
    """*team_id*'s ``roster.entries[]`` as records. Only that team: never another's roster."""
    team = next(
        (
            t
            for t in payload.get("teams") or []
            if isinstance(t, dict) and _int(t.get("id")) == team_id
        ),
        None,
    )
    if team is None:
        raise EspnDataError(f"ESPN roster read has no team {team_id}.")
    entries = (team.get("roster") or {}).get("entries") or []
    out: list[RosterEntry] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        pool = entry.get("playerPoolEntry") or {}
        player = pool.get("player") or {}
        pid = _int(player.get("id", entry.get("playerId")))
        status = player.get("injuryStatus")
        out.append(
            RosterEntry(
                player_id=pid,
                name=str(player.get("fullName") or pid),
                slot=_int(entry.get("lineupSlotId")),
                locked=bool(pool.get("lineupLocked")),
                eligible_slots=tuple(
                    int(s) for s in (player.get("eligibleSlots") or []) if _number(s) is not None
                ),
                pro_team_id=_int(player.get("proTeamId")),
                injury_status=str(status) if status else None,
                position_id=_int(player.get("defaultPositionId")),
                projection=week_projection(player, season, week),
                projections=week_projections(player, season, weeks),
            )
        )
    return out


def parse_all_rosters(
    payload: Mapping[str, Any], *, season: int, week: int
) -> dict[int, list[RosterEntry]]:
    """Every team's ``roster.entries[]`` of an mRoster payload, by team id. A team without an
    integer id is skipped. Reads each entry with :func:`parse_roster_entries`, so a player is
    the same record whoever's roster he is on."""
    out: dict[int, list[RosterEntry]] = {}
    teams = payload.get("teams")
    for team in teams if isinstance(teams, list) else []:
        if not isinstance(team, dict):
            continue
        team_id = _strict_int(team.get("id"))
        if team_id is None:
            continue
        out[team_id] = parse_roster_entries(payload, team_id, season=season, week=week)
    return out


class TransactionItem(NamedTuple):
    """One line of a transaction. ESPN uses -1 for "the pool" on ``from_team`` / ``to_team``."""

    player_id: int
    type: str  # ADD, DROP, ...
    from_team: int | None
    to_team: int | None


@dataclass(frozen=True, slots=True)
class Transaction:
    """One ``mTransactions2`` transaction. A cancel is its own transaction with
    ``execution_type == "CANCEL"`` and ``related_id`` = the cancelled claim's id."""

    id: str
    team_id: int | None
    type: str  # WAIVER, WAIVER_ERROR, FREEAGENT, ...
    status: str  # EXECUTED, CANCELED, FAILED_PLAYERALREADYDROPPED, PENDING, ...
    execution_type: str  # EXECUTE, CANCEL, ...
    related_id: str | None
    proposed_ms: int | None
    process_ms: int | None
    items: tuple[TransactionItem, ...]


def _text(value: object) -> str:
    return str(value) if value is not None else ""


def parse_transactions(payload: Mapping[str, Any]) -> tuple[Transaction, ...]:
    """``transactions[]`` as :class:`Transaction`, in the payload's order. An item without an
    id is skipped; a missing text field is ``""`` and a missing time or team is None."""
    raw = payload.get("transactions")
    out: list[Transaction] = []
    for t in raw if isinstance(raw, list) else []:
        if not isinstance(t, dict) or t.get("id") in (None, ""):
            continue
        items: list[TransactionItem] = []
        raw_items = t.get("items")
        for it in raw_items if isinstance(raw_items, list) else []:
            if not isinstance(it, dict):
                continue
            pid = _strict_int(it.get("playerId"))
            if pid is None:
                continue
            items.append(
                TransactionItem(
                    pid,
                    _text(it.get("type")),
                    _strict_int(it.get("fromTeamId")),
                    _strict_int(it.get("toTeamId")),
                )
            )
        related = t.get("relatedTransactionId")
        out.append(
            Transaction(
                id=str(t["id"]),
                team_id=_strict_int(t.get("teamId")),
                type=_text(t.get("type")),
                status=_text(t.get("status")),
                execution_type=_text(t.get("executionType")),
                related_id=str(related) if related not in (None, "") else None,
                proposed_ms=_strict_int(t.get("proposedDate")),
                process_ms=_strict_int(t.get("processDate")),
                items=tuple(items),
            )
        )
    return tuple(out)


def is_cancel_of(tx: Transaction, claim_id: str | int) -> bool:
    """Is *tx* the cancel of claim *claim_id*? Ids are compared as text, so an int and its
    string are the same id."""
    return tx.execution_type == "CANCEL" and tx.related_id == str(claim_id)


@dataclass(frozen=True, slots=True)
class PoolStatus:
    """A pool player's roster status and injury, from the raw ``get_player_pool`` list."""

    player_id: int
    on_team_id: int  # 0 when unrostered
    pro_team_id: int
    position_id: int
    injury_status: str | None
    name: str


def _player_id_of(value: object) -> int | None:
    """An ESPN player id, or None when it cannot be one. A team defense's id is negative, so
    the sign says nothing; 0 and -1 are ESPN's "no player", and ``_int`` would turn a missing id
    into -1, so only a real int counts."""
    pid = _strict_int(value)
    return None if pid is None or pid in (0, UNDRAFTED_PLAYER_ID) else pid


def parse_pool_statuses(players: Sequence[Mapping[str, Any]]) -> tuple[PoolStatus, ...]:
    """Each pool item as :class:`PoolStatus`: ``onTeamId`` is on the item, the rest under
    ``player``. An item without a player block or a readable id is skipped: a team defense has a
    negative id and is read; only 0, -1, a missing id and one that is not an int are not."""
    out: list[PoolStatus] = []
    for item in players:
        player = item.get("player")
        if not isinstance(player, dict):
            continue
        pid = _player_id_of(player.get("id", item.get("id")))
        if pid is None:
            continue
        injury = player.get("injuryStatus")
        out.append(
            PoolStatus(
                player_id=pid,
                # absent reads as unrostered, as parse_free_agents does
                on_team_id=_int(item["onTeamId"]) if item.get("onTeamId") is not None else 0,
                pro_team_id=_int(player.get("proTeamId")),
                position_id=_int(player.get("defaultPositionId")),
                injury_status=str(injury) if injury else None,
                name=str(player.get("fullName") or pid),
            )
        )
    return tuple(out)


TRANSACTION_TYPES = ("WAIVER", "WAIVER_ERROR", "FREEAGENT")


def transactions_filter() -> str:
    """The X-Fantasy-Filter for ``mTransactions2`` (shape proven live by Haven's spike)."""
    return json.dumps({"transactions": {"filterType": {"value": list(TRANSACTION_TYPES)}}})


@dataclass(frozen=True, slots=True)
class ProSchedule:
    """NFL schedule by pro team: kickoff (epoch ms) per scoring period. No game = bye."""

    season: int
    kickoffs: dict[int, dict[int, int]]  # pro team id -> {scoring period -> kickoff ms}
    # (pro team id, scoring period) of a game ESPN lists with no usable date yet. It is a game
    # at an unknown time, not a bye, and never a number or None inside ``kickoffs``: callers
    # compare those with the clock. Held apart so ``kickoffs`` keeps its shape.
    unknown_games: frozenset[tuple[int, int]] = frozenset()

    def kickoff(self, pro_team_id: int, week: int) -> int | None:
        """Kickoff of the team's game in *week*, or None (bye, or an unknown team)."""
        return self.kickoffs.get(pro_team_id, {}).get(week)

    def week_kickoffs(self, week: int) -> dict[int, int | None]:
        """Pro team id -> kickoff ms or None for *week*, for every known team."""
        return {team: games.get(week) for team, games in self.kickoffs.items()}

    def unknown_teams(self, week: int) -> frozenset[int]:
        """The pro teams whose game in *week* is listed without a usable time."""
        return frozenset(team for team, period in self.unknown_games if period == week)

    def all_kickoffs(self) -> list[int]:
        """Every kickoff in every scoring period, sorted."""
        return sorted({ms for games in self.kickoffs.values() for ms in games.values()})


def parse_pro_schedule(payload: Mapping[str, Any], season: int) -> ProSchedule:
    """``settings.proTeams[].proGamesByScoringPeriod`` -> :class:`ProSchedule`.

    An empty or missing period is a bye. A period that lists a game whose ``date`` is missing,
    null or not a number is a game at an unknown time (``unknown_games``), NOT a bye, and it
    never raises: a later week's game with no time yet must not stop this week's run. A payload
    with no dated game at all raises: an empty schedule would read as "everyone is on bye" and
    bench the whole roster.
    """
    teams = (payload.get("settings") or {}).get("proTeams") or []
    kickoffs: dict[int, dict[int, int]] = {}
    unknown: set[tuple[int, int]] = set()
    for team in teams:
        if not isinstance(team, dict):
            continue
        team_id = _int(team.get("id"))
        games: dict[int, int] = {}
        for period, listing in (team.get("proGamesByScoringPeriod") or {}).items():
            if not isinstance(listing, list) or not listing:
                continue
            try:
                period_id = int(period)
            except ValueError:
                continue
            first: object = listing[0]
            date = _number(first.get("date")) if isinstance(first, dict) else None
            if date is None or not math.isfinite(date):
                unknown.add((team_id, period_id))
            else:
                games[period_id] = int(date)
        kickoffs[team_id] = games
    if not any(kickoffs.values()):
        raise EspnDataError("ESPN pro schedule has no games; refusing to treat all as bye.")
    return ProSchedule(season=season, kickoffs=kickoffs, unknown_games=frozenset(unknown))


@dataclass(frozen=True, slots=True)
class LineupItem:
    """One slot change inside a ROSTER transaction."""

    player_id: int
    from_slot: int
    to_slot: int


def build_lineup_body(
    *, team_id: int, member_id: str, week: int, items: list[LineupItem]
) -> dict[str, Any]:
    """The POST body. ``memberId`` is the SWID; ``isLeagueManager`` is always false."""
    return {
        "isLeagueManager": False,
        "teamId": team_id,
        "type": "ROSTER",
        "memberId": member_id,
        "scoringPeriodId": week,
        "executionType": "EXECUTE",
        "items": [
            {
                "playerId": item.player_id,
                "type": "LINEUP",
                "fromLineupSlotId": item.from_slot,
                "toLineupSlotId": item.to_slot,
            }
            for item in items
        ],
    }


# --- waivers: the free-agent read and the claim body ---------------------------------------
# UNPROVEN live (the spike proved only lineup writes and mRoster reads): whether
# kona_player_info carries this week's projection per player, and the WAIVER body below.
# Everything here is defensive: a field that is not what we expect skips the player (counted),
# it never guesses.

FREE_AGENT_STATUSES = frozenset({"FREEAGENT", "WAIVERS"})


def free_agent_filter(limit: int = POOL_LIMIT) -> str:
    """The X-Fantasy-Filter payload for players nobody has rostered (free agents and waivers).

    The same shape as :func:`pool_filter`, which is proven, minus ONTEAM. ``sortDraftRanks``
    stays for the reason that docstring gives: without it the endpoint answers 200 with an
    empty list.
    """
    return json.dumps(
        {
            "players": {
                "filterStatus": {"value": sorted(FREE_AGENT_STATUSES)},
                "limit": limit,
                "offset": 0,
                "sortDraftRanks": {"sortPriority": 100, "sortAsc": True, "value": RANK_TYPE},
            }
        }
    )


@dataclass(frozen=True, slots=True)
class FreeAgent:
    """One unrostered player with this week's projection, as the waiver ranking needs him."""

    player_id: int
    name: str
    status: str  # "FREEAGENT" (immediate add) or "WAIVERS" (must be claimed)
    eligible_slots: tuple[int, ...]
    pro_team_id: int
    injury_status: str | None
    position_id: int
    projection: float  # this week's ESPN projection in league scoring
    waiver_process_ms: int | None = None  # item.waiverProcessDate: when the claim runs
    percent_owned: float | None = None  # player.ownership.percentOwned
    percent_change: float | None = None  # player.ownership.percentChange (the add trend)
    # (scoring period, projection) for each period asked for via ``weeks``, sorted by period.
    projections: tuple[tuple[int, float], ...] = ()


@dataclass(frozen=True, slots=True)
class FreeAgentPool:
    """What one free-agent read yielded, with the counts the dry run is there to measure."""

    agents: tuple[FreeAgent, ...]  # unrostered AND carrying this week's projection
    read: int  # unrostered players seen (status FREEAGENT/WAIVERS, onTeamId 0 or absent)
    no_projection: int  # of those, skipped for having no projection for this week
    unreadable: int  # items with no usable player block or id


def parse_free_agents(
    payload: Mapping[str, Any], *, season: int, week: int, weeks: Sequence[int] = ()
) -> FreeAgentPool:
    """``players[]`` of a ``kona_player_info`` read as :class:`FreeAgent` records.

    Only items whose ``status`` is exactly FREEAGENT or WAIVERS and whose ``onTeamId`` is 0 or
    absent: a rostered player must never become an add candidate, so anything else (a missing
    status, an unknown one, a team id) is left out and not counted as read.
    """
    items = payload.get("players")
    agents: list[FreeAgent] = []
    read = no_projection = unreadable = 0
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        if status not in FREE_AGENT_STATUSES:
            continue
        on_team = item.get("onTeamId")
        if on_team is not None and _int(on_team) != 0:
            continue
        player = item.get("player")
        if not isinstance(player, dict):
            unreadable += 1
            continue
        pid = _player_id_of(player.get("id", item.get("id")))
        if pid is None:
            unreadable += 1
            continue
        read += 1
        projection = week_projection(player, season, week)
        if projection is None:
            no_projection += 1
            continue
        injury = player.get("injuryStatus")
        process = item.get("waiverProcessDate")
        ownership = player.get("ownership")
        ownership = ownership if isinstance(ownership, dict) else {}
        agents.append(
            FreeAgent(
                player_id=pid,
                name=str(player.get("fullName") or pid),
                status=str(status),
                eligible_slots=tuple(
                    int(s) for s in (player.get("eligibleSlots") or []) if _number(s) is not None
                ),
                pro_team_id=_int(player.get("proTeamId")),
                injury_status=str(injury) if injury else None,
                position_id=_int(player.get("defaultPositionId")),
                projection=projection,
                waiver_process_ms=(
                    process if isinstance(process, int) and not isinstance(process, bool) else None
                ),
                percent_owned=_number(ownership.get("percentOwned")),
                percent_change=_number(ownership.get("percentChange")),
                projections=week_projections(player, season, weeks),
            )
        )
    return FreeAgentPool(
        agents=tuple(agents), read=read, no_projection=no_projection, unreadable=unreadable
    )


def build_waiver_body(
    *, team_id: int, member_id: str, week: int, add_id: int, drop_id: int
) -> dict[str, Any]:
    """The WAIVER claim POST body (UNPROVEN live). One add and one drop, bid 0: his leagues
    run traditional waivers with no FAAB. ``memberId`` is the SWID; ``isLeagueManager`` false."""
    return {
        "isLeagueManager": False,
        "teamId": team_id,
        "type": "WAIVER",
        "memberId": member_id,
        "scoringPeriodId": week,
        "executionType": "EXECUTE",
        "bidAmount": 0,
        "items": [
            {"playerId": add_id, "type": "ADD", "toTeamId": team_id},
            {"playerId": drop_id, "type": "DROP", "fromTeamId": team_id},
        ],
    }


def build_waiver_cancel_body(
    *, team_id: int, member_id: str, week: int, claim_id: str | int
) -> dict[str, Any]:
    """The body that cancels claim *claim_id*: the claim body with executionType CANCEL,
    ``relatedTransactionId`` and no items (proven live by the spike)."""
    return {
        "isLeagueManager": False,
        "teamId": team_id,
        "type": "WAIVER",
        "memberId": member_id,
        "scoringPeriodId": week,
        "executionType": "CANCEL",
        "relatedTransactionId": claim_id,
        "bidAmount": 0,
        "items": [],
    }


NEWS_LIMIT = 10


@dataclass(frozen=True, slots=True)
class Headline:
    text: str
    published_ms: int | None  # the item's ``published`` as epoch ms; None when absent/unreadable


def _published_ms(value: object) -> int | None:
    """ISO 8601 UTC (``...Z`` or ``+00:00``) as epoch ms; None for anything else."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if moment.tzinfo is None:  # no zone: we will not guess one
        return None
    return int(moment.timestamp() * 1000)


def parse_headline_item(payload: object, player_id: int) -> Headline | None:
    """The first feed item that carries ``player_id`` as its own ``playerId`` and a non-blank
    headline, with its publish time.

    ESPN's player-news endpoint mixes in general ``Story`` items that have no ``playerId``;
    taking ``feed[0]`` quoted another player's news. Items without a matching id never match,
    whatever their text says, and no match means no headline: a wrong one is worse than none.
    """
    if not isinstance(payload, dict):
        return None
    feed = payload.get("feed")
    if not isinstance(feed, list):
        return None
    for item in feed:
        if not isinstance(item, dict) or not _same_player(item.get("playerId"), player_id):
            continue
        headline = item.get("headline")
        if isinstance(headline, str) and headline.strip():
            return Headline(headline.strip(), _published_ms(item.get("published")))
    return None


def parse_headline(payload: object, player_id: int) -> str | None:
    """The headline text of :func:`parse_headline_item`, or None."""
    found = parse_headline_item(payload, player_id)
    return found.text if found is not None else None


def _same_player(value: object, player_id: int) -> bool:
    """int, or a string of ASCII digits; never a bool or a float."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value == player_id
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value) == player_id
    return False


class EspnNewsClient:
    """ESPN's player-news endpoint. Own cookie-less client: it answers without cookies, and a
    news read must never carry (or leak) the account's credentials. Optional by design: every
    failure is "no headline"."""

    def __init__(
        self, *, timeout: float = 10.0, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout, headers={"User-Agent": "audible/0.1 (+personal)"}, transport=transport
        )

    def latest_news(self, player_id: int) -> Headline | None:
        try:
            resp = self._client.get(NEWS_URL, params={"limit": NEWS_LIMIT, "playerId": player_id})
            resp.raise_for_status()
            return parse_headline_item(resp.json(), player_id)
        except Exception:  # news is garnish; nothing here may fail a run
            return None

    def latest_headline(self, player_id: int) -> str | None:
        found = self.latest_news(player_id)
        return found.text if found is not None else None

    def close(self) -> None:
        self._client.close()


class EspnAdapter:
    name = "espn"

    @classmethod
    def for_league(cls, config: LeagueConfig, **kwargs: Any) -> EspnAdapter:
        """An adapter holding the cookies *config* names, rather than the process default.

        This is the constructor every caller that has a league should use. Passing the KEY
        NAMES rather than the resolved values matters: a missing key must stay missing and
        raise, and `__init__`'s `swid=None` means "fall back to the default key", so
        resolving here and passing the value through would silently serve the wrong account
        exactly when the named key is absent.
        """
        return cls(swid_env=config.espn_swid_env, s2_env=config.espn_s2_env, **kwargs)

    def __init__(
        self,
        swid: str | None = None,
        espn_s2: str | None = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        cache: JsonCache | None = None,
        *,
        swid_env: str = "ESPN_SWID",
        s2_env: str = "ESPN_S2",
    ) -> None:
        self._swid = swid if swid is not None else _cookie(swid_env)
        self._espn_s2 = espn_s2 if espn_s2 is not None else _cookie(s2_env)
        self._cache = cache if cache is not None else JsonCache()
        # Cookies live on the client, not the request: httpx deprecated per-request cookies
        # because persistence across a redirect is ambiguous.
        cookies = (
            {"SWID": self._swid, "espn_s2": self._espn_s2}
            if self._swid and self._espn_s2
            else {}
        )
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": "audible/0.1 (+personal)"},
            cookies=cookies,
            transport=transport,
        )
        # Observability for the two things that silently go wrong: an empty pool, and how
        # many players were scored by us versus handed back from ESPN's own projection.
        self.pool_size: int = 0
        self.source_counts: dict[str, int] = {}
        # The seat the last `derived_draft_slot` call resolved, and whether it ran at all.
        # `verify_structure` cannot report this through its return value -- a null derivation
        # is deliberately NOT drift, so it contributes no row -- which left "the seat agrees"
        # and "the seat was never checked" printing identical text. See `derived_draft_slot`.
        self.derived_slot: int | None = None
        self.derived_slot_checked: bool = False
        # Conditional-request state for the draft poll (see get_draft_detail).
        self._draft_etag: str | None = None
        self._draft_last: dict[str, Any] | None = None
        self._draft_polls: int = 0

    @property
    def swid(self) -> str | None:
        """The authenticated SWID. It already says who I am, so identity is derived from it
        rather than configured -- a ``--slot`` flag would only be a second place to be wrong."""
        return self._swid

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> EspnAdapter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- raw endpoints ------------------------------------------------------------------
    def _league_url(self, config: LeagueConfig) -> str:
        return f"{BASE}/{config.season}/segments/0/leagues/{config.league_id}"

    def _request(
        self,
        config: LeagueConfig,
        views: list[str],
        *,
        headers: dict[str, str] | None = None,
        extra_params: list[tuple[str, str]] | None = None,
    ) -> httpx.Response:
        if not self._swid or not self._espn_s2:
            raise EspnAuthError(_auth_missing(config))
        resp = self._client.get(
            self._league_url(config),
            # a tuple, not a list: httpx's param type is covariant only for tuples
            params=tuple([("view", view) for view in views] + (extra_params or [])),
            headers=headers or {},
        )
        if resp.status_code in (401, 403):
            raise EspnAuthError(_auth_rejected(config))
        return resp

    def _get(
        self, config: LeagueConfig, views: list[str], *, fantasy_filter: str | None = None
    ) -> Any:
        headers = {"X-Fantasy-Filter": fantasy_filter} if fantasy_filter is not None else {}
        resp = self._request(config, views, headers=headers)
        resp.raise_for_status()
        return resp.json()

    def get_settings(self, config: LeagueConfig) -> dict[str, Any]:
        payload = self._get(config, ["mSettings"])
        settings = payload.get("settings")
        if not isinstance(settings, dict):
            raise EspnDataError(
                f"ESPN league {config.league_id} returned no settings block; the league id, "
                "season, or cookie scope is wrong."
            )
        return settings

    def get_scoring_items(self, config: LeagueConfig) -> list[dict[str, Any]]:
        items = (self.get_settings(config).get("scoringSettings") or {}).get("scoringItems")
        if not items:
            raise EspnDataError("ESPN returned no scoringItems; scoring cannot be verified.")
        return list(items)

    def get_player_pool(self, config: LeagueConfig) -> list[dict[str, Any]]:
        payload = self._get(config, ["kona_player_info"], fantasy_filter=pool_filter())
        players = payload.get("players") or []
        if not players:
            raise EspnDataError(
                "ESPN returned an EMPTY player pool with a 200 -- exactly what an "
                "X-Fantasy-Filter without `sortDraftRanks` looks like. The endpoint does "
                "not error, it just serves nothing, so this must fail here rather than "
                "become an empty board."
            )
        self.pool_size = len(players)
        return list(players)

    # --- the live draft -----------------------------------------------------------------
    DRAFT_VIEWS = ["mDraftDetail", "mTeam", "mSettings"]

    def get_draft_detail(self, config: LeagueConfig) -> dict[str, Any]:
        """The whole live-draft picture in ONE conditional GET.

        Draft state, the pick slate, the teams (for identity) and the settings (for pick order
        and roster structure) all ride a single response, so the poll loop makes one request
        per tick rather than four.

        Conditional, and deliberately WITHOUT a cache-buster. Measured on this endpoint:
        ``x-cache: Miss from cloudfront``, ``cache-control: must-revalidate``, no ``age``
        header -- nothing is serving us a stale copy, and a repeat request with
        ``If-None-Match`` comes back 304 with an empty body. This is the OPPOSITE of Sleeper's
        ``/picks``, which is edge-cached at ``s-maxage=30`` and measured 57s stale against a
        60s pick timer, and so must carry a buster. Neither behaviour generalises to the
        other platform; do not copy this decision across.
        """
        # PERIODIC FULL BODY. Every conditional request here is a bet that ESPN's ETag
        # advances when the draft does, and that bet has never been settled: nothing in this
        # repo has ever recorded a live ESPN ETag, and a clean 304 cannot tell "nothing
        # changed" from "this tag never moves".
        #
        # The consequence if the bet is wrong is not "slightly stale". `_draft_etag` and
        # `_draft_last` are only ever written on a 200 below, so a frozen tag freezes this
        # adapter on the FIRST body it ever saw -- and a cockpit started before 19:00 caches
        # the pre-draft placeholder slate. It would then serve `picks: 0`,
        # `draft_status: pre_draft` for the whole draft while every poll succeeded.
        #
        # So the conditional request is kept -- it is measured, it works, and dropping it
        # entirely invites a 429 on a metered afternoon -- but it is skipped periodically.
        # At a 5s poll that is a full body about every 30s, which is a third of a
        # ninety-second pick clock: a stuck ETag can now cost at most one pick of delay
        # rather than an entire draft, whichever way the unsettled question falls.
        self._draft_polls += 1
        force_full = self._draft_polls % DRAFT_FULL_BODY_EVERY == 0
        headers = (
            {"If-None-Match": self._draft_etag}
            if self._draft_etag and not force_full
            else {}
        )
        resp = self._request(config, self.DRAFT_VIEWS, headers=headers)
        if resp.status_code == 304 and self._draft_last is not None:
            return self._draft_last
        resp.raise_for_status()
        payload: dict[str, Any] = resp.json()
        etag = resp.headers.get("etag")
        if etag:
            self._draft_etag = etag
        self._draft_last = payload
        return payload

    # --- completed seasons (the anchoring corpus) ---------------------------------------
    # Cached without a TTL: a finished draft and its served ranks are immutable. Re-fetching
    # them is pure cost, and on a metered afternoon it is how you earn a 429.

    def _season_config(self, config: LeagueConfig, season: int) -> LeagueConfig:
        return config.model_copy(update={"season": season})

    def get_season_draft(self, config: LeagueConfig, season: int) -> list[dict[str, Any]]:
        """Every real pick from a completed season, in pick order.

        Placeholder rows (``playerId: -1``) are filtered here for the same reason the live
        sync filters them: a pre-draft slate is a full grid of every pick that will ever
        exist, and counting rows reads as a finished draft.
        """
        key = f"espn_draft_{config.league_id}_{season}"
        cached = self._cache.get_stale(key)
        if cached is not None:
            return cached

        payload = self._get(self._season_config(config, season), ["mDraftDetail"])
        detail = payload.get("draftDetail") or {}
        picks = [
            {
                "overall": int(row.get("overallPickNumber") or 0),
                "round": int(row.get("roundId") or 0),
                "team_id": _int(row.get("teamId")),
                "player_id": str(row.get("playerId")),
            }
            for row in (detail.get("picks") or [])
            if row.get("playerId") is not None
            and int(row["playerId"]) != UNDRAFTED_PLAYER_ID
        ]
        picks.sort(key=lambda p: p["overall"])
        self._cache.set(key, picks)
        return picks

    def get_season_ranks(self, config: LeagueConfig, season: int) -> dict[str, dict[str, Any]]:
        """``playerId -> {standard, ppr, name, position}`` as ESPN served them THAT season.

        Period-appropriate by construction: these are the ranks the room actually saw, not a
        present-day board projected backwards.

        Returns ``{}`` for a season ESPN serves no ranks for. 2021 and 2022 are exactly that
        -- 400 players, zero ranks -- and sorting by an absent rank type returns arbitrary
        order with no error, so an empty answer here is the guard, not a gap.
        """
        key = f"espn_ranks_{config.league_id}_{season}"
        cached = self._cache.get_stale(key)
        if cached is not None:
            return cached

        payload = self._get(
            self._season_config(config, season),
            ["kona_player_info"],
            fantasy_filter=pool_filter(),
        )
        ranks: dict[str, dict[str, Any]] = {}
        for row in payload.get("players") or []:
            player = row.get("player") or {}
            by_type = player.get("draftRanksByRankType") or {}
            standard = _number((by_type.get("STANDARD") or {}).get("rank"))
            ppr = _number((by_type.get("PPR") or {}).get("rank"))
            if standard is None and ppr is None:
                continue
            ranks[str(player.get("id"))] = {
                "standard": standard,
                "ppr": ppr,
                "name": player.get("fullName"),
                "position": POSITION_ID_TO_BUCKET.get(_int(player.get("defaultPositionId"))),
            }
        self._cache.set(key, ranks)
        return ranks

    def get_season_actuals(self, config: LeagueConfig, season: int) -> dict[str, float]:
        """``playerId -> realized season points``, scored under THAT season's league rules.

        Read from ESPN's own actual stat set (``statSourceId 0``, ``statSplitTypeId 0``), not
        recomputed here. ESPN applies the league's settings for the season being queried, so
        this is the league's own arithmetic on the league's own scoring -- which is what a
        draft-quality measure needs, and it sidesteps our K and D/ST translation gap entirely.
        """
        key = f"espn_actuals_{config.league_id}_{season}"
        cached = self._cache.get_stale(key)
        if cached is not None:
            return cached

        payload = self._get(
            self._season_config(config, season),
            ["kona_player_info"],
            fantasy_filter=pool_filter(),
        )
        actuals: dict[str, float] = {}
        for row in payload.get("players") or []:
            player = row.get("player") or {}
            for stat_set in player.get("stats") or []:
                if (
                    stat_set.get("seasonId") == season
                    and stat_set.get("statSourceId") == 0
                    and stat_set.get("statSplitTypeId") == 0
                ):
                    points = _number(stat_set.get("appliedTotal"))
                    if points is not None:
                        actuals[str(player.get("id"))] = points
                    break
        self._cache.set(key, actuals)
        return actuals

    def get_season_stat_lines(
        self, config: LeagueConfig, season: int
    ) -> dict[str, dict[str, Any]]:
        """``playerId -> {name, position, raw, applied}`` for one completed season.

        The twin of :meth:`get_season_actuals`, which keeps only ESPN's total. This keeps the
        RAW stat line beside it, which is the only way to ask the question that matters when
        onboarding a league: does our derived scoring, applied to the league's own stat line,
        reproduce the league's own arithmetic?

        Same stat set as `get_season_actuals` -- ``statSourceId 0``, ``statSplitTypeId 0``,
        ESPN's realized actuals under that season's league rules.
        """
        key = f"espn_stat_lines_{config.league_id}_{season}"
        cached = self._cache.get_stale(key)
        if cached is not None:
            return cached

        payload = self._get(
            self._season_config(config, season),
            ["kona_player_info"],
            fantasy_filter=pool_filter(),
        )
        out: dict[str, dict[str, Any]] = {}
        for row in payload.get("players") or []:
            player = row.get("player") or {}
            for stat_set in player.get("stats") or []:
                if (
                    stat_set.get("seasonId") == season
                    and stat_set.get("statSourceId") == 0
                    and stat_set.get("statSplitTypeId") == 0
                ):
                    applied = _number(stat_set.get("appliedTotal"))
                    if applied is None:
                        break
                    out[str(player.get("id"))] = {
                        "name": player.get("fullName") or str(player.get("id")),
                        "position": POSITION_ID_TO_BUCKET.get(
                            _int(player.get("defaultPositionId"))
                        ),
                        "raw": dict(stat_set.get("stats") or {}),
                        "applied": applied,
                    }
                    break
        self._cache.set(key, out)
        return out

    def projected_stat_lines(self, config: LeagueConfig) -> dict[str, dict[str, Any]]:
        """``playerId -> {name, position, raw, applied}`` for the CURRENT season's projections.

        The stand-in for :meth:`get_season_stat_lines` when a league has no completed season.
        Same shape, so the caller does not branch; `applied` is ESPN's own projected total
        under this league's own scoring, which is the number the recompute has to land on.
        """
        out: dict[str, dict[str, Any]] = {}
        for row in self.get_player_pool(config):
            player = row.get("player") or row
            stat_set = _projected_stat_set(player, config.season) or {}
            applied = _number(stat_set.get("appliedTotal"))
            if applied is None:
                continue
            out[str(player.get("id"))] = {
                "name": player.get("fullName") or str(player.get("id")),
                "position": POSITION_ID_TO_BUCKET.get(_int(player.get("defaultPositionId"))),
                "raw": dict(stat_set.get("stats") or {}),
                "applied": applied,
            }
        return out

    def get_season_standings(self, config: LeagueConfig, season: int) -> list[dict[str, Any]]:
        """Final outcomes per team: standing, record, points for.

        ``owner`` is the primary-owner GUID, carried because ESPN reuses ``teamId`` across
        seasons and a seat is a person, not a slot. It is a join key only -- never displayed
        and never written down. Display names live in ``members`` and are not read at all.
        """
        key = f"espn_standings_{config.league_id}_{season}"
        cached = self._cache.get_stale(key)
        if cached is not None:
            return cached

        payload = self._get(self._season_config(config, season), ["mTeam"])
        rows: list[dict[str, Any]] = []
        for team in payload.get("teams") or []:
            overall = (team.get("record") or {}).get("overall") or {}
            rows.append({
                "team_id": _int(team.get("id")),
                "abbrev": str(team.get("abbrev") or team.get("id")),
                "owner": str(team.get("primaryOwner") or ""),
                # rankFinal reads 0 on every season of this league; rankCalculatedFinal is
                # the one that carries the actual finishing order.
                "standing": _int(team.get("rankCalculatedFinal")),
                "playoff_seed": _int(team.get("playoffSeed")),
                "wins": _int(overall.get("wins")),
                "losses": _int(overall.get("losses")),
                "points_for": _number(overall.get("pointsFor")) or 0.0,
            })
        self._cache.set(key, rows)
        return rows

    def get_season_teams(self, config: LeagueConfig, season: int) -> dict[int, str]:
        """``teamId -> abbrev`` for a season. Abbrevs only: owner SWIDs stay out of anything
        that gets written down."""
        key = f"espn_teams_{config.league_id}_{season}"
        cached = self._cache.get_stale(key)
        if cached is not None:
            return {int(k): v for k, v in cached.items()}

        payload = self._get(self._season_config(config, season), ["mTeam"])
        teams = {
            str(_int(t.get("id"))): str(t.get("abbrev") or t.get("id"))
            for t in (payload.get("teams") or [])
        }
        self._cache.set(key, teams)
        return {int(k): v for k, v in teams.items()}

    # --- normalisation ------------------------------------------------------------------
    def _pool_entries(self, config: LeagueConfig) -> list[_PoolEntry]:
        entries: list[_PoolEntry] = []
        counts: dict[str, int] = {}
        # Which passing-yard stat (and which of any other equivalent pair) this league pays.
        scored = self.scored_stat_ids(config)
        for row in self.get_player_pool(config):
            player = row.get("player") or row
            bucket = POSITION_ID_TO_BUCKET.get(_int(player.get("defaultPositionId")))
            if bucket is None or bucket not in config.positions:
                continue

            stat_set = _projected_stat_set(player, config.season) or {}
            espn_points = _number(stat_set.get("appliedTotal")) or 0.0
            raw = stat_set.get("stats") or {}
            if bucket not in TRANSLATED_POSITIONS:
                stats, source = {}, SOURCE_SPECIALIST
            else:
                stats = translate_stat_line(raw, bucket, scored)
                source = SOURCE_STAT_LINE if stats else SOURCE_UNTRANSLATED
            counts[source] = counts.get(source, 0) + 1

            # Non-scoring passengers, the same way Sleeper lines carry adp_* / pts_half_ppr:
            # the engine iterates scoring keys, so neither can leak into a score. ESPN's own
            # total is the reconciliation check; its served rank is the market we are pricing.
            stats["espn_projected_points"] = espn_points
            rank = _draft_rank(player)
            if rank is not None:
                stats["espn_draft_rank"] = rank

            player_id = str(player.get("id"))
            entries.append(
                _PoolEntry(
                    line=RawPlayerLine(
                        player_id=player_id,
                        name=player.get("fullName") or player_id,
                        primary_position=bucket,
                        eligible_positions=frozenset({bucket}),
                        team=PRO_TEAM_BY_ID.get(_int(player.get("proTeamId"))),
                        stats=stats,
                        ids={"espn_id": player_id},
                    ),
                    source=source,
                    espn_points=espn_points,
                )
            )
        self.source_counts = counts
        return entries

    def raw_player_lines(self, config: LeagueConfig) -> list[RawPlayerLine]:
        return [entry.line for entry in self._pool_entries(config)]

    def player_projections(self, config: LeagueConfig) -> list[PlayerProjection]:
        """ESPN's universe scored by this league's rules.

        Offense is recomputed from the translated stat line so the league's own weights --
        including the RB/WR-TE reception split -- decide the number. Everything we cannot
        read carries ESPN's projected total unchanged; see :data:`SPECIALIST_GAP` and
        :data:`UNTRANSLATED_GAP`.
        """
        return [
            PlayerProjection(
                player_id=entry.line.player_id,
                name=entry.line.name,
                primary_position=entry.line.primary_position,
                eligible_positions=entry.line.eligible_positions,
                team=entry.line.team,
                points=(
                    score_stat_line(
                        entry.line.stats, config.scoring_for(entry.line.primary_position)
                    )
                    if entry.source == SOURCE_STAT_LINE
                    else entry.espn_points
                ),
                stats=entry.line.stats,
            )
            for entry in self._pool_entries(config)
        ]

    # --- drift guards -------------------------------------------------------------------
    @staticmethod
    def _live_points(item: Mapping[str, Any], position_id: int) -> float | None:
        """A scoring item's effective value for one position.

        Read ``pointsOverrides`` before ``points``: League B pays receptions as base 0.0
        with overrides for QB/WR/TE, while our config says base 0.5 with an RB override of
        0.0. The two encodings agree at every position that can catch a pass, and a
        base-against-base comparison would report drift across the whole table where there
        is none.
        """
        overrides = item.get("pointsOverrides") or {}
        value = overrides.get(str(position_id), overrides.get(position_id, item.get("points")))
        return _number(value)

    def scored_stat_ids(self, config: LeagueConfig) -> frozenset[int]:
        """Stat ids this league actually pays for, in any position.

        A stat can appear in a line without being a scoring item -- ESPN ships both
        passing-yard stats on every player regardless. This is what tells translation which
        of an equivalent pair to read. A base weight of 0.0 still counts as scored when a
        `pointsOverrides` entry pays some position: that is exactly DDAFFL's receptions.
        """
        ids: set[int] = set()
        for item in self.get_scoring_items(config):
            stat_id = _number(item.get("statId"))
            if stat_id is None:
                continue
            points = _number(item.get("points")) or 0.0
            overrides = (item.get("pointsOverrides") or {}).values()
            if points != 0.0 or any((_number(v) or 0.0) != 0.0 for v in overrides):
                ids.add(int(stat_id))
        return frozenset(ids)

    def derived_scoring(self, config: LeagueConfig, position: str) -> dict[str, float]:
        """ESPN's scoring for one position, converted into our stat vocabulary.

        `pointsOverrides` is read before `points`, which is the whole point: a league can
        carry a base weight of 0.0 and pay a position 0.5 through an override, and reading
        only the base would report the opposite of the truth. DDAFFL is exactly that shape.

        Units are converted the same way `verify_scoring` converts them, so the bucketed
        passing stat (1.0 per 25 yards) comes back as our 0.04 per yard rather than as 1.0.
        """
        items: dict[int, dict[str, Any]] = {}
        for item in self.get_scoring_items(config):
            stat_id = _number(item.get("statId"))
            if stat_id is not None:
                items[int(stat_id)] = dict(item)

        position_id = BUCKET_TO_POSITION_ID[position]
        out: dict[str, float] = {}
        for stat_id, (key, factor) in STAT_ID_TO_KEY.items():
            item = items.get(stat_id)
            if item is None:
                continue
            points = self._live_points(item, position_id)
            if points is None:
                continue
            out[key] = points / factor
        return out

    def verify_scoring(self, config: LeagueConfig) -> list[tuple[str, float | None, float | None]]:
        """Compare committed weights against the live league, per position.

        Returns one ``(key, config_value, live_value)`` per mismatch, keyed ``stat[POS]``.
        Live values are converted into our units, so the QB bucketed passing stat (1.0 per
        25 yards) is compared against our 0.04 per yard rather than reported as drift.

        K and D/ST are outside the comparison by the same decision that leaves them on
        ESPN's own projection -- see :data:`SPECIALIST_GAP`.
        """
        items: dict[int, dict[str, Any]] = {}
        for item in self.get_scoring_items(config):
            stat_id = _number(item.get("statId"))
            if stat_id is not None:
                items[int(stat_id)] = dict(item)

        drift: list[tuple[str, float | None, float | None]] = []
        for position in sorted(config.positions & TRANSLATED_POSITIONS):
            position_id = BUCKET_TO_POSITION_ID[position]
            cfg_scoring = config.scoring_for(position)
            scored = self.scored_stat_ids(config)
            for stat_id, (key, factor) in sorted(STAT_ID_TO_KEY.items()):
                # The equivalent-pair twin this league does not pay is not drift; it is the
                # other way of expressing the same yards. Reporting it would put a permanent
                # false entry in a check whose whole value is being empty.
                if stat_id not in scored and any(
                    other != stat_id and other in scored and STAT_ID_TO_KEY[other][0] == key
                    for other in STAT_ID_TO_KEY
                ):
                    continue
                cfg_value = cfg_scoring.get(key)
                item = items.get(stat_id)
                live_value = None if item is None else self._live_points(item, position_id)
                if live_value is not None:
                    live_value /= factor
                # ABSENT AND ZERO ARE THE SAME CLAIM, in both directions: a stat ESPN does
                # not list is a stat it pays nothing for, and a config that omits a key pays
                # nothing for it either. Comparing presence instead of value made every such
                # pair a drift row -- four of them on a league that simply has no PPR -- and
                # a report that is loud where nothing is wrong is how four REAL drifts hid
                # inside seventy-eight rows on League A. A value that is present and
                # different is still drift; only the absent-vs-zero pairing is excused.
                cfg_number = 0.0 if cfg_value is None else float(cfg_value)
                live_number = 0.0 if live_value is None else live_value
                if abs(cfg_number - live_number) > 1e-9:
                    drift.append((f"{key}[{position}]", cfg_value, live_value))
        return drift

    @staticmethod
    def _lineup_slot_counts_from(settings: Mapping[str, Any]) -> dict[int, int]:
        counts = (settings.get("rosterSettings") or {}).get("lineupSlotCounts")
        if not counts:
            raise EspnDataError(
                "ESPN returned no lineupSlotCounts; roster structure cannot be verified."
            )
        out: dict[int, int] = {}
        for slot_id, count in counts.items():
            number = _number(count)
            if number is None:
                continue
            try:
                out[int(slot_id)] = int(number)  # JSON object keys arrive as strings
            except (TypeError, ValueError):
                continue
        return out

    def lineup_slot_counts(self, config: LeagueConfig) -> dict[int, int]:
        """``settings.rosterSettings.lineupSlotCounts``, keyed by int lineup-slot id."""
        return self._lineup_slot_counts_from(self.get_settings(config))

    @staticmethod
    def _num_teams_from(settings: Mapping[str, Any]) -> int:
        size = _number(settings.get("size"))
        if size is None:
            raise EspnDataError(
                "ESPN returned no settings.size; the team count cannot be verified, and every "
                "replacement baseline is derived from it."
            )
        return int(size)

    def num_teams(self, config: LeagueConfig) -> int:
        """``settings.size`` -- how many teams the live league actually has."""
        return self._num_teams_from(self.get_settings(config))

    def verify_structure(self, config: LeagueConfig) -> list[tuple[str, Any, Any]]:
        """Compare the committed league STRUCTURE against the live league.

        Returns one ``(name, config_value, live_value)`` per mismatch; empty means the
        structure is faithful. These are checked, and they are reported the same way:

        * every starting lineup slot,
        * ``num_teams``,
        * ``draft_rounds``,
        * ``draft_slot`` -- the seat, pinned against the seat ESPN derives,
        * ``slot_eligibility`` -- same-name and sourced flex slots; the rest are logged.

        This is the structural twin of :meth:`verify_scoring`, and it is the check that caught
        League A's June-to-August slot drift -- a config claiming slots the league does not
        have silently corrupts every replacement baseline the value engine derives, and
        therefore every number on the board.

        The team count and the round count are here for the same reason and were missing for
        no reason: replacement level is derived from ``num_teams``, and the draft clock runs on
        ``draft_rounds``. League A's 18-to-19-round change had to be found by HAND, out of the
        draft object, because nothing compared them.

        An ESPN lineup-slot id we do not map is reported as ``slot#<id>`` rather than skipped:
        a starting slot this league rosters and we have no name for is exactly the drift worth
        being loud about.

        Raises :class:`EspnDataError` when the two independent round derivations disagree --
        see :meth:`draft_rounds_from_slate`. That is a finding about ESPN's own data, not a
        config drift, so it stops rather than picking a winner.
        """
        settings = self.get_settings(config)
        live_counts: dict[str, int] = {}
        for slot_id, count in self._lineup_slot_counts_from(settings).items():
            if slot_id in NON_STARTER_LINEUP_SLOTS or count <= 0:
                continue
            name = LINEUP_SLOT_TO_NAME.get(slot_id, f"slot#{slot_id}")
            live_counts[name] = live_counts.get(name, 0) + count

        cfg_counts = config.slot_counts()
        drift: list[tuple[str, Any, Any]] = [
            (slot, cfg_counts.get(slot, 0), live_counts.get(slot, 0))
            for slot in sorted(set(cfg_counts) | set(live_counts))
            if cfg_counts.get(slot, 0) != live_counts.get(slot, 0)
        ]

        live_teams = self._num_teams_from(settings)
        if config.num_teams != live_teams:
            drift.append(("num_teams", config.num_teams, live_teams))

        # ONE fetch of the draft bundle, shared by both checks below. Rounds-from-slate and
        # the seat both live in it, and asking twice would put this back to three requests
        # for two questions -- a conditional GET is cheap but it is not free, and the cost of
        # this command is documented.
        bundle = self.get_draft_detail(config)

        live_rounds = self._draft_rounds_verified(config, settings, payload=bundle)
        if config.draft_rounds != live_rounds:
            drift.append(("draft_rounds", config.draft_rounds, live_rounds))

        live_slot = self.derived_draft_slot(config, payload=bundle)
        if (
            config.draft_slot is not None
            and live_slot is not None
            and config.draft_slot != live_slot
        ):
            drift.append(("draft_slot", config.draft_slot, live_slot))

        eligibility, unchecked = config.eligibility_drift()
        drift.extend(eligibility)
        if unchecked:
            log.warning(
                "[%s] slot eligibility not checked: platform meaning not encoded: %s",
                config.key, ", ".join(unchecked),
            )
        return drift

    def derived_draft_slot(
        self, config: LeagueConfig, *, payload: Mapping[str, Any] | None = None
    ) -> int | None:
        """My seat, derived from the authenticated SWID against ``teams[].owners``.

        ``None`` when ESPN cannot say -- the cookie matches no team in this league, or the
        commissioner has not set a pick order yet. That is deliberately NOT a disagreement:
        a pin exists precisely to carry the seat when the platform is silent, so silence
        must never be reported as drift.

        Takes an already-fetched draft bundle when the caller has one -- ``verify_structure``
        does -- so asking for the seat costs no additional round trip.

        Records the answer on ``self.derived_slot`` / ``self.derived_slot_checked`` as it
        goes. That is the ONLY way a caller can tell a seat that agreed from a seat that was
        never derived: both contribute no drift row, so both leave ``verify_structure``
        returning the same empty list. Reporting it out of band keeps the drift contract
        (non-empty means exit 1) intact while letting the output say which one happened.
        """
        from ..draft.sync import espn_my_team_id, espn_slot_by_team

        bundle = self.get_draft_detail(config) if payload is None else payload
        team_id = espn_my_team_id(bundle.get("teams") or [], self.swid)
        slot = (
            None if team_id is None
            else espn_slot_by_team(bundle.get("settings") or {}).get(team_id)
        )
        self.derived_slot = slot
        self.derived_slot_checked = True
        return slot

    @staticmethod
    def _draft_rounds_from(settings: Mapping[str, Any]) -> int:
        counts = EspnAdapter._lineup_slot_counts_from(settings)
        return sum(counts.values()) - counts.get(IR_LINEUP_SLOT, 0)

    def draft_rounds(self, config: LeagueConfig) -> int:
        """How many rounds the draft runs: every roster slot that is drafted, IR excluded.

        Derived from roster structure rather than from the pick slate, so it stays right
        whatever ESPN chooses to serve in ``draftDetail.picks`` once a draft is under way.
        """
        return self._draft_rounds_from(self.get_settings(config))

    def draft_rounds_from_slate(
        self, config: LeagueConfig, *, payload: Mapping[str, Any] | None = None
    ) -> int | None:
        """The SECOND opinion on the round count: ``max(roundId)`` over the pick slate.

        Independent of :meth:`draft_rounds`, which counts roster slots. ESPN builds the whole
        grid before a draft opens -- one row per seat per round, every ``playerId`` -1 -- so
        this is available pre-draft and stays available after.

        ``None`` when the slate is empty. An absent second opinion is not a disagreement, and
        a league whose draft grid ESPN has not built yet must not fail structural verification
        over it.
        """
        bundle = self.get_draft_detail(config) if payload is None else payload
        picks = (bundle.get("draftDetail") or {}).get("picks") or []
        rounds = [_int(row.get("roundId")) for row in picks]
        seen = [r for r in rounds if r > 0]
        return max(seen) if seen else None

    def _draft_rounds_verified(
        self,
        config: LeagueConfig,
        settings: Mapping[str, Any],
        *,
        payload: Mapping[str, Any] | None = None,
    ) -> int:
        """The round count both derivations agree on.

        Two ways of counting the same thing that disagree is a fact about ESPN's data, and
        breaking the tie in either direction would bury it. The slate is the room ESPN will
        actually run; the slot arithmetic is what the cockpit clock uses. If they part company
        the honest answer is neither.
        """
        from_slots = self._draft_rounds_from(settings)
        from_slate = self.draft_rounds_from_slate(config, payload=payload)
        if from_slate is not None and from_slate != from_slots:
            raise EspnDataError(
                f"ESPN league {config.league_id} reports its round count two ways and they "
                f"DISAGREE: max(roundId) over the draft slate = {from_slate}, "
                f"sum(lineupSlotCounts) - IR = {from_slots}. One of them is wrong and there is "
                "no basis here for choosing; the draft clock and the replacement baseline both "
                "ride this number. Resolve it against the live league before drafting."
            )
        return from_slots

    def live_reception_points(self, config: LeagueConfig, position: str = "WR") -> float | None:
        """The live per-reception value for *position* (statId 53), or None if unscored.

        This is the league's one standing question: the commissioner is flipping League B
        from standard to half-PPR, and until that lands every WR/TE number on the board is
        priced for a scoring system the league is not using yet.
        """
        for item in self.get_scoring_items(config):
            stat_id = _number(item.get("statId"))
            if stat_id is not None and int(stat_id) == 53:
                return self._live_points(item, BUCKET_TO_POSITION_ID[position])
        return None

    # --- in-season lineup surface (autopilot) ---------------------------------------------
    def get_league_week(self, config: LeagueConfig) -> LeagueWeek:
        """The NFL week, matchup period, matchups, teams and starting slots in one read.

        One request (mTeam + mSettings + mStatus + mMatchupScore) rather than four: the cron
        run reads every league every quarter hour on game days.
        """
        payload = self._get(config, ["mTeam", "mSettings", "mStatus", "mMatchupScore"])
        return parse_league_week(payload)

    def get_roster_payload(self, config: LeagueConfig, week: int) -> dict[str, Any]:
        """``view=mRoster`` for *week*, with a cache buster.

        ``scoringPeriodId`` is what makes ESPN return that week's lineup slots and stats.
        The ``_`` parameter defeats any intermediary cache: the post-write read-back must see
        the write, and a stale answer would read as a failed write.
        """
        resp = self._request(
            config,
            ["mRoster"],
            extra_params=[("scoringPeriodId", str(week)), ("_", str(time.time_ns()))],
        )
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise EspnDataError("ESPN roster read was not a JSON object.")
        return payload

    def get_roster(
        self, config: LeagueConfig, team_id: int, week: int, weeks: Sequence[int] = ()
    ) -> list[RosterEntry]:
        """*team_id*'s roster for *week*, as records. *weeks* adds each period's projection to
        ``RosterEntry.projections`` (read from the same payload, no extra request)."""
        return parse_roster_entries(
            self.get_roster_payload(config, week),
            team_id,
            season=config.season,
            week=week,
            weeks=weeks,
        )

    def get_all_rosters(self, config: LeagueConfig, week: int) -> dict[int, list[RosterEntry]]:
        """Every team's roster for *week*, by team id (one mRoster read)."""
        return parse_all_rosters(
            self.get_roster_payload(config, week), season=config.season, week=week
        )

    def get_transactions(self, config: LeagueConfig, period: int) -> tuple[Transaction, ...]:
        """WAIVER, WAIVER_ERROR and FREEAGENT transactions of scoring period *period*
        (``view=mTransactions2``). ``_request`` rather than ``_get``: only it can pass
        ``scoringPeriodId``; the ``_`` cache buster is as in :meth:`get_roster_payload`."""
        resp = self._request(
            config,
            ["mTransactions2"],
            headers={"X-Fantasy-Filter": transactions_filter()},
            extra_params=[("scoringPeriodId", str(period)), ("_", str(time.time_ns()))],
        )
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise EspnDataError("ESPN transactions read was not a JSON object.")
        return parse_transactions(payload)

    def get_pro_schedule(self, config: LeagueConfig) -> ProSchedule:
        """Every NFL team's kickoff per scoring period (``view=proTeamSchedules_wl``).

        Kickoff time is what locks a player (ESPN locks per game, ``INDIVIDUAL_GAME``), and a
        missing game is a bye. It is season-wide, so callers cache it.
        """
        if not self._swid or not self._espn_s2:
            raise EspnAuthError(_auth_missing(config))
        resp = self._client.get(
            f"{BASE}/{config.season}", params=[("view", "proTeamSchedules_wl")]
        )
        if resp.status_code in (401, 403):
            raise EspnAuthError(_auth_rejected(config))
        resp.raise_for_status()
        return parse_pro_schedule(resp.json(), config.season)

    def get_free_agents(
        self, config: LeagueConfig, week: int, weeks: Sequence[int] = ()
    ) -> FreeAgentPool:
        """Every unrostered player ESPN lists for *week*, with this week's projection.

        UNPROVEN live: ``kona_player_info`` is proven for the draft pool, not for this week's
        projection per free agent. The pool's own counts say how much of it was usable.
        """
        resp = self._request(
            config,
            ["kona_player_info"],
            headers={"X-Fantasy-Filter": free_agent_filter()},
            extra_params=[("scoringPeriodId", str(week))],
        )
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            raise EspnDataError("ESPN free-agent read was not a JSON object.")
        players = payload.get("players")
        if not isinstance(players, list) or not players:
            # As get_player_pool: the endpoint answers 200 with no players (or an error body)
            # for a bad filter, and that must not read as "nobody is available". A pool that
            # holds players of whom none qualifies is an answer, and is not raised.
            raise EspnDataError(
                "ESPN free-agent read had no players (missing, not a list, or empty) with a "
                "200; refusing to read that as nobody being available."
            )
        return parse_free_agents(payload, season=config.season, week=week, weeks=weeks)

    def _post_transaction(self, config: LeagueConfig, body: dict[str, Any]) -> httpx.Response:
        """POST one transaction body to this league's transactions URL. Raw answer returned."""
        url = (
            f"{WRITE_BASE}/{config.season}/segments/0/leagues/{config.league_id}/transactions/"
        )
        return self._client.post(
            url,
            json=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Fantasy-Platform": "espn-fantasy-web",
                "X-Fantasy-Source": "kona",
            },
        )

    def post_lineup(
        self, config: LeagueConfig, team_id: int, week: int, items: list[LineupItem]
    ) -> httpx.Response:
        """POST one ROSTER transaction of LINEUP items for *team_id*. Returns the raw answer.

        The caller judges the answer, not this method: any non-2xx or non-JSON reply must stop
        the autopilot, and mapping a 401 to an auth error here would hide that it came from a
        WRITE. Transport errors propagate for the same reason.

        Order items moves-to-bench first, as the proven spike did. A two-player swap is proven
        live; longer or other-slot-pair changes are not (a refusal then stops writes, which is
        the safe end). ``team_id`` must come from :func:`audible.draft.sync.espn_my_team_id`
        on this league's own teams, never a list index or a cached value.
        """
        if not self._swid or not self._espn_s2:
            raise EspnAuthError(_auth_missing(config))
        body = build_lineup_body(team_id=team_id, member_id=self._swid, week=week, items=items)
        return self._post_transaction(config, body)

    def post_waiver_claim(
        self, config: LeagueConfig, team_id: int, week: int, add_id: int, drop_id: int
    ) -> httpx.Response:
        """POST one WAIVER claim (add + drop) for *team_id*. Returns the raw answer.

        UNPROVEN live. As with :meth:`post_lineup`, the caller judges the answer and transport
        errors propagate; ``team_id`` comes from ``espn_my_team_id`` on this league's teams.
        """
        if not self._swid or not self._espn_s2:
            raise EspnAuthError(_auth_missing(config))
        body = build_waiver_body(
            team_id=team_id, member_id=self._swid, week=week, add_id=add_id, drop_id=drop_id
        )
        return self._post_transaction(config, body)

    def post_waiver_cancel(
        self, config: LeagueConfig, team_id: int, week: int, claim_id: str | int
    ) -> httpx.Response:
        """POST the cancel of claim *claim_id* for *team_id*. Returns the raw answer; the
        caller judges it, as with :meth:`post_waiver_claim`."""
        if not self._swid or not self._espn_s2:
            raise EspnAuthError(_auth_missing(config))
        body = build_waiver_cancel_body(
            team_id=team_id, member_id=self._swid, week=week, claim_id=claim_id
        )
        return self._post_transaction(config, body)
