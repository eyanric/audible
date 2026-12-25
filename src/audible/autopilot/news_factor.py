# pyright: strict
"""The waiver role factor: news weighs in the waiver score, by deterministic rules only.

Pitch v3 "Audible files waiver claims, Eric approves each one in Discord", section 1
(amended 2026-12-23 on Eric's words "Make sure you're not just using the projected points and
are looking at news and stuff"). Audible never calls a model, and a headline classifier cannot
say WHO a headline helps, so headlines never score. Status comes from ESPN's structured
``injuryStatus``, and the one scored news signal is a ROLE factor: when a same-team,
same-position player ranked ahead of the add on the nflverse depth chart is OUT,
INJURY_RESERVE or SUSPENSION, and ESPN has not priced it in yet (the add's projection has not
moved since that news), the add's score is multiplied by ``ROLE_FACTOR``. Snap trend and
classified headlines are computed for the card and the log, never scored.

Pure apart from the two loaders at the bottom. Takes plain values and this module's own
dataclasses: nothing here imports the ESPN adapter or the chain builder.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..adapters import nflverse
from ..news.classify import NOISE, classify
from .projection_history import ProjectionHistory

# Audible's guess, not a fitted number. It is logged with every use so 2027 can fit it.
ROLE_FACTOR = 1.15
OUT_STATUSES = frozenset({"OUT", "INJURY_RESERVE", "SUSPENSION"})
# ESPN defaultPositionId -> nflverse pos_abb. K (5) and D/ST (16) get no factor.
POSITIONS: dict[int, str] = {1: "QB", 2: "RB", 3: "WR", 4: "TE"}


@dataclass(frozen=True)
class DepthRow:
    gsis_id: str
    team: str
    pos_abb: str
    pos_rank: int  # 1 = first on the chart


@dataclass(frozen=True)
class Teammate:
    """A same-team player as ESPN's on-team pool and news show him. ``news_published_ms`` is
    the newest news item's ``published`` as epoch ms, None when there is none."""

    espn_id: int
    name: str
    injury_status: str | None
    news_published_ms: int | None


@dataclass(frozen=True)
class RoleFactor:
    factor: float
    reason: str
    teammate_id: int | None
    evidence_ms: int | None


def _digits(value: object) -> str | None:
    """An id as a digit string: an int, a float like 3047876.0, or a digit string. Anything
    else (None, NaN, 'abc', a bool) is no id."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value >= 0 else None
    if isinstance(value, float):
        if value.is_integer() and value >= 0:
            return str(int(value))
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.isascii() and text.isdigit():
            return text
    return None


def _gsis(value: object) -> str | None:
    """nflverse's gsis id is a string like '00-0033873' (not digits only): compare trimmed."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def depth_ahead(
    rows: Sequence[DepthRow],
    id_map: Sequence[Mapping[str, Any]],
    add_espn_id: int,
    position_id: int,
) -> tuple[int, ...]:
    """ESPN ids of players on the add's nflverse team, at the same position, ranked strictly
    ahead of him on the depth chart, best rank first.

    Empty when the add, his team or the position is not found, when the add is not listed at
    the position ESPN says he plays, or when the position is K / D/ST (not in ``POSITIONS``).
    Empty therefore also covers "he is the first on the chart"; the caller cannot tell the two
    apart and reports both as no depth data.
    """
    pos_abb = POSITIONS.get(position_id)
    if pos_abb is None:
        return ()
    add_key = _digits(add_espn_id)
    gsis_to_espn: dict[str, int] = {}
    add_gsis: str | None = None
    for entry in id_map:
        espn = _digits(entry.get("espn_id"))
        gsis = _gsis(entry.get("gsis_id"))
        if espn is None or gsis is None:
            continue
        gsis_to_espn.setdefault(gsis, int(espn))
        if espn == add_key and add_gsis is None:
            add_gsis = gsis
    if add_gsis is None:
        return ()
    add_rows = [r for r in rows if r.gsis_id == add_gsis and r.pos_abb == pos_abb]
    if not add_rows:
        return ()
    add_row = min(add_rows, key=lambda r: r.pos_rank)
    ahead: dict[int, int] = {}  # espn id -> best rank
    for row in rows:
        if row.team != add_row.team or row.pos_abb != pos_abb or row.pos_rank >= add_row.pos_rank:
            continue
        espn_id = gsis_to_espn.get(row.gsis_id)
        if espn_id is None or espn_id == int(add_key or -1):
            continue
        ahead[espn_id] = min(row.pos_rank, ahead.get(espn_id, row.pos_rank))
    return tuple(sorted(ahead, key=lambda i: (ahead[i], i)))


def _out_since(history: ProjectionHistory, league: str, player_id: int) -> int | None:
    """When Audible's own reads first saw the player out, only when it can tell: his latest
    reading is an out status and an earlier reading is not. OUT, INJURY_RESERVE and SUSPENSION
    are one status here (a move from OUT to INJURY_RESERVE is no new status), so the time is the
    first reading of the unbroken run of them. Only ``ProjectionHistory``'s public reads are
    used: each step goes back to the newest reading strictly before the one in hand."""
    first = history.latest(league, player_id)
    if first is None or first.status not in OUT_STATUSES:
        return None
    while True:
        earlier = history.last_before(league, player_id, first.read_ms)
        if earlier is None:
            return None  # all out: says nothing about when he went out
        if earlier.status not in OUT_STATUSES:
            return first.read_ms
        first = earlier


def _out_read_before(
    history: ProjectionHistory, league: str, player_id: int, t_ms: int
) -> bool:
    """Whether Audible already read him in any out status strictly before ``t_ms``."""
    reading = history.last_before(league, player_id, t_ms)
    while reading is not None:
        if reading.status in OUT_STATUSES:
            return True
        reading = history.last_before(league, player_id, reading.read_ms)
    return False


def _status_time(
    history: ProjectionHistory, league: str, mate: Teammate
) -> int | None:
    """The time his out status arrived: Audible's own history when it can date it, else his
    newest news item, unless the history already shows him out from before that item (then it
    is a follow-up about a status it does not date)."""
    since = _out_since(history, league, mate.espn_id)
    if since is not None:
        return since
    item = mate.news_published_ms
    if item is None or _out_read_before(history, league, mate.espn_id, item):
        return None
    return item


def role_factor(
    *,
    league: str,
    week: int,
    add_id: int,
    add_name: str,
    add_hundredths: int,
    ahead: Sequence[int],
    teammates: Mapping[int, Teammate],
    history: ProjectionHistory,
) -> RoleFactor:
    """``ROLE_FACTOR`` when a player ahead of the add is out and ESPN has not priced it in.

    ``week`` is the scoring period ``add_hundredths`` is for; no clock is read. For each
    teammate in ``ahead`` (in that order, the first that qualifies wins) all of these must hold:

    1. his ``injury_status`` is in ``OUT_STATUSES`` (QUESTIONABLE and DOUBTFUL do not count);
    2. his status has a time: Audible's own history dates it when its latest reading of him is
       an out status and an earlier reading is not (OUT, INJURY_RESERVE and SUSPENSION are one
       status here; the time is the first reading of the unbroken out run). Otherwise the newest
       news item dates it (``news_published_ms``), unless ``history`` already holds a reading of
       any out status from before that item: the item is then a follow-up and dates nothing;
    3. Audible stored a reading of the add FOR THE SAME WEEK strictly before that time (the
       newest such); job 4 must therefore store readings for the week it scores;
    4. that reading's hundredths equal ``add_hundredths`` now: ESPN has not moved it.

    Otherwise 1.0, with the reason naming which test failed (the first out teammate's, when
    several are out): ``no depth data``, ``nobody ahead is out``, ``no time for the news``,
    ``no earlier read of <add>``, ``projection moved since the news``. Never more than one
    factor per add.

    Limitation: ``depth_chart_slots_frame`` gives each player's own latest row (his fantasy-
    position row first, so a returner keeps his WR or RB slot), not one snapshot, so a player
    who was cut or traded can keep an old team or rank in ``ahead``.
    ``waiver_inputs.gather`` drops every player whose ESPN ``proTeamId`` is not the add's, so
    that case no longer reaches here; what is left is a stale RANK on the right team, and the
    factor can still miss, which is why it is small (a guess) and logged.
    """
    if not ahead:
        return RoleFactor(1.0, "no depth data", None, None)
    first_failure: tuple[str, int, int | None] | None = None
    for teammate_id in ahead:
        mate = teammates.get(teammate_id)
        if mate is None or mate.injury_status not in OUT_STATUSES:
            continue
        evidence = _status_time(history, league, mate)
        if evidence is None:
            failure = "no time for the news"
        else:
            earlier = history.last_before(league, add_id, evidence, week=week)
            if earlier is None:
                failure = f"no earlier read of {add_name}"
            elif earlier.hundredths != add_hundredths:
                failure = "projection moved since the news"
            else:
                return RoleFactor(
                    ROLE_FACTOR,
                    f"{mate.name} {mate.injury_status} (depth ahead of {add_name}); "
                    "projection unchanged since",
                    teammate_id,
                    evidence,
                )
        if first_failure is None:
            first_failure = (failure, teammate_id, evidence)
    if first_failure is None:
        return RoleFactor(1.0, "nobody ahead is out", None, None)
    reason, teammate_id, evidence = first_failure
    return RoleFactor(1.0, reason, teammate_id, evidence)


# --- logged signals: shown on the card and written to the log, never scored ----------------


def snap_trend(
    rows: Sequence[Mapping[str, Any]], pfr_id: str, weeks: int = 3
) -> tuple[float, float] | None:
    """(mean offense_pct of his last ``weeks`` games, mean of the ``weeks`` before), or None.

    Rows are ordered by (season, week); every game_type counts. Games without an
    ``offense_pct`` are ignored. None when either window has fewer than 2 games.
    """
    games: list[tuple[int, int, float]] = []
    for row in rows:
        if row.get("pfr_player_id") != pfr_id:
            continue
        pct = row.get("offense_pct")
        season, week = row.get("season", 0), row.get("week", 0)
        if isinstance(pct, bool) or not isinstance(pct, (int, float)) or pct != pct:
            continue
        if not isinstance(season, int) or not isinstance(week, int):
            continue
        games.append((season, week, float(pct)))
    games.sort(key=lambda g: (g[0], g[1]))
    recent = [g[2] for g in games[-weeks:]]
    prior = [g[2] for g in games[-2 * weeks : -weeks]]
    if len(recent) < 2 or len(prior) < 2:
        return None
    return (sum(recent) / len(recent), sum(prior) / len(prior))


def headline_tags(text: str) -> tuple[str, ...]:
    """The classifier's event type for a headline, ``()`` when it is noise. Logged only."""
    event_type = classify(text).event_type
    return () if event_type == NOISE else (event_type,)


# --- loaders: the only I/O ----------------------------------------------------------------


def _int_rank(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def load_depth_rows(season: int, *, fresh: bool) -> list[DepthRow]:
    """Each player's latest nflverse depth-chart slot, as plain DepthRow (pitch v3 section 1).
    Where a player is listed at several positions the fantasy-position row is the one kept
    (a returner is WR3, not PR1), then the lower rank.

    ``fresh`` forces a network read through ``nflverse.refreshing()``; otherwise the on-disk
    cache is used, which has no expiry. A row with a null or non-integer pos_rank is skipped.
    Raises on any failure: the caller turns that into factor 1.0, reason ``no depth data``.
    The latest-row-per-player limitation in ``role_factor`` applies; it is a guess, not truth.
    """
    if fresh:
        with nflverse.refreshing():
            raw = nflverse.depth_chart_slots_frame(season).to_dicts()
    else:
        raw = nflverse.depth_chart_slots_frame(season).to_dicts()
    out: list[DepthRow] = []
    for row in raw:
        gsis, team, pos = row.get("gsis_id"), row.get("team"), row.get("pos_abb")
        rank = _int_rank(row.get("pos_rank"))
        if rank is None or not isinstance(gsis, str) or not isinstance(team, str):
            continue
        if not isinstance(pos, str):
            continue
        out.append(DepthRow(gsis.strip(), team, pos, rank))
    return out


def load_id_rows(*, fresh: bool) -> list[dict[str, Any]]:
    """The nflverse id spine as plain dicts with espn_id, gsis_id and pfr_id (pitch v3
    section 1). Id types vary by source; ``depth_ahead`` normalises them. ``fresh`` and
    failure behave as in ``load_depth_rows``."""
    if fresh:
        with nflverse.refreshing():
            raw = nflverse.load_id_map()
    else:
        raw = nflverse.load_id_map()
    return [
        {"espn_id": r.get("espn_id"), "gsis_id": r.get("gsis_id"), "pfr_id": r.get("pfr_id")}
        for r in raw
    ]
