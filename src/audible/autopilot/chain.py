# pyright: strict
"""Waiver claim chains: pure ranking, no I/O, no clock, no randomness. ``now_ms`` is an argument.

Pitch v3 "Audible files waiver claims, Eric approves each one in Discord" (approved
2026-12-17). Audible builds ONE chain per ESPN league per week: ranked waiver adds that all
share ONE drop, so at most one can land (ESPN accepts every claim as PENDING, and a claim whose
drop was already used fails FAILED_PLAYERALREADYDROPPED). Eric approves the chain from a card
whose dropdown can re-point the drop (``build_chain(..., drop_id=...)``: the same code path,
nothing separate).

What comes from the pitch (rules): the drop and add rules are ``waivers.py``'s, imported and not
copied; a link needs a gain of at least ``waivers.MIN_WAIVER_GAIN`` over the shared drop; only
WAIVERS adds go in a chain (a FREEAGENT add stays suggest-only); the add and the drop are the
same ``defaultPositionId``; an add with a bye or a zero projection in any counted week is
excluded, while a drop is never kept for a later bye (it counts 0 there).

What is Audible's guess (the constants below, every one of them): the later-week weight, the
likelihood model behind the chain depth, the depth limits and the cutoff lead. None is measured.
They are logged with each plan so 2027 can fit them against what actually happened.

Points are integer hundredths, as ``waivers.py`` does, so 2.99 versus 3.00 is not a float
comparison. "This week" is ``weeks[0]``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from ..adapters.espn import (
    BENCH_LINEUP_SLOT,
    IR_LINEUP_SLOT,
    POSITION_ID_TO_BUCKET,
    FreeAgent,
    RosterEntry,
)
from .lineup import LineupResult
from .waivers import (
    MIN_WAIVER_GAIN,
    STATUS_WAIVERS,
    add_candidates,
    drop_candidates,
    hundredths,
)

# --- Audible's guesses (logged so 2027 can fit them) -----------------------------------------
# Weight of every counted week after the first, against 1.0 for this week.
WEIGHT_LATER = 0.5
# Discord's select menu shows at most 25 options.
SELECT_MAX = 25
# Per-team chance, before this team's own claim, that a given add is taken by a team ahead of us.
P_BASE = 0.04  # any team, any player
P_TREND = 0.30  # extra for a player everybody is adding (percentChange at or over TREND_FULL)
TREND_FULL = 10.0  # percentChange (points of ownership) at which the trend term is full
P_HOLE = 0.10  # extra when the team has no startable player at his position
IDLE_FACTOR = 0.3  # multiplier for a team that has not been making moves
P_MAX = 0.95  # no single team is ever more certain than this
# Chain depth: keep adding backups until the chain lands with this chance, but never more than
# CHAIN_MAX links and (when there are two good adds) never fewer than MIN_LINKS.
LAND_TARGET = 0.90
CHAIN_MAX = 4
MIN_LINKS = 2
# A claim should be cancellable until a couple of hours before ESPN processes it.
CUTOFF_BEFORE_MS = 2 * 60 * 60 * 1000


class FactorLike(Protocol):
    """Job 2b's role factor, by shape: a multiplier on the add's score and the reason for it."""

    @property
    def multiplier(self) -> float: ...

    @property
    def reason(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Factor:
    multiplier: float
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class TeamAhead:
    """A team whose waiver rank is ahead of Eric's. Job 4 fills ``holes`` and ``active``."""

    team_id: int
    holes: frozenset[int]  # position ids where this team lacks a startable player
    active: bool  # has been making moves lately


@dataclass(frozen=True, slots=True)
class StarterComparison:
    """The add against the weakest starter he could replace, this week, in hundredths."""

    starter_id: int
    starter_name: str
    starter_hundredths: int
    add_hundredths: int  # the add's own ESPN projection this week (no factor)
    difference: int  # add minus starter


@dataclass(frozen=True, slots=True)
class ChainDrop:
    player_id: int
    name: str
    score: int  # hundredths, weighted over the counted weeks


@dataclass(frozen=True, slots=True)
class ChainLink:
    add_id: int
    name: str
    position_id: int
    score: int  # hundredths, weighted over the counted weeks, times the factor
    gain: int  # score minus the drop's score
    gone_chance: float
    waiver_process_ms: int | None
    cutoff_ms: int | None  # waiver_process_ms minus CUTOFF_BEFORE_MS
    starter: StarterComparison | None
    factor: float
    factor_reason: str | None


@dataclass(frozen=True, slots=True)
class LeftOut:
    player_id: int
    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class ChainPlan:
    drop: ChainDrop | None
    links: tuple[ChainLink, ...]
    # chance at least one link is still there when Eric's turn comes:
    # 1 - product(gone_chance of each link); 0.0 for no links
    land_chance: float
    cutoff_ms: int | None  # earliest link cutoff; None when a link has no date (post no card)
    droppables: tuple[RosterEntry, ...]
    left_out: tuple[LeftOut, ...]
    add_candidates: int  # WAIVERS adds considered
    drop_candidates: int  # every player who passed the drop rules (before the dropdown cap)


# --- scores ----------------------------------------------------------------------------------


def _first_missing(projections: Mapping[int, float], weeks: Sequence[int]) -> int | None:
    for w in weeks:
        value = projections.get(w)
        if value is None or value <= 0:
            return w
    return None


def _weighted(
    projections: Mapping[int, float], weeks: Sequence[int], factor: float, *, later_zero: bool
) -> int | None:
    total = 0.0
    for i, w in enumerate(weeks):
        value = projections.get(w)
        if value is None or value <= 0:
            if i == 0 or not later_zero:
                return None
            value = 0.0
        total += (1.0 if i == 0 else WEIGHT_LATER) * value * factor
    # Python's round, once, at the end.
    return round(total * 100) if weeks else None


def score(
    projections: Mapping[int, float], weeks: Sequence[int], factor: float = 1.0
) -> int | None:
    """An ADD's value in hundredths: this week at weight 1.0, each later counted week at
    ``WEIGHT_LATER``, all times *factor*. None when any counted week has no projection or one
    <= 0 (a bye or no game): the add is excluded."""
    return _weighted(projections, weeks, factor, later_zero=False)


def drop_score(projections: Mapping[int, float], weeks: Sequence[int]) -> int | None:
    """A DROP's value, as :func:`score` except that a missing or <= 0 later week counts 0 (a drop
    is never kept for a bye). None only when ``weeks[0]`` has no projection."""
    return _weighted(projections, weeks, 1.0, later_zero=True)


def _add_projections(add: FreeAgent, this_week: int) -> dict[int, float]:
    return dict(add.projections) if add.projections else {this_week: add.projection}


def _roster_projections(entry: RosterEntry, this_week: int) -> dict[int, float]:
    if entry.projections:
        return dict(entry.projections)
    return {this_week: entry.projection} if entry.projection is not None else {}


def _this_week_key(entry: RosterEntry) -> tuple[int, int]:
    return (hundredths(entry.projection or 0.0), entry.player_id)


# --- drops -----------------------------------------------------------------------------------


def _all_droppables(
    roster: Sequence[RosterEntry],
    result: LineupResult,
    kickoffs: Mapping[int, int | None],
    excluded: frozenset[int],
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> tuple[list[RosterEntry], list[RosterEntry]]:
    """(every player passing the drop rules, the lowest of each position), unordered."""
    seen = set(excluded)
    everyone: list[RosterEntry] = []
    lowest: list[RosterEntry] = []
    first = True
    while True:
        found = drop_candidates(roster, result, kickoffs, frozenset(seen), unknown_kickoffs)
        if not found:
            break
        for e in found.values():
            seen.add(e.player_id)
            everyone.append(e)
            if first:
                lowest.append(e)
        first = False
    return everyone, lowest


def droppable_players(
    roster: Sequence[RosterEntry],
    result: LineupResult,
    kickoffs: Mapping[int, int | None],
    excluded: frozenset[int] = frozenset(),
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> tuple[RosterEntry, ...]:
    """EVERY player passing ``waivers.drop_candidates``' rules, not just the lowest per position.

    Ordered by (position id, this-week hundredths, player id). At most ``SELECT_MAX``: when
    cutting, the lowest-projected of each position stay first, then the rest by lowest
    this-week projection.
    """
    everyone, lowest = _all_droppables(roster, result, kickoffs, excluded, unknown_kickoffs)
    keep = sorted(lowest, key=_this_week_key)[:SELECT_MAX]
    if len(keep) < SELECT_MAX:
        kept = {e.player_id for e in keep}
        rest = sorted((e for e in everyone if e.player_id not in kept), key=_this_week_key)
        keep += rest[: SELECT_MAX - len(keep)]
    return tuple(sorted(keep, key=lambda e: (e.position_id, *_this_week_key(e))))


# --- the starter an add would replace ---------------------------------------------------------


def starter_comparison(
    add: FreeAgent, roster: Sequence[RosterEntry], result: LineupResult
) -> StarterComparison | None:
    """The solver's target starter with the LOWEST this-week projection whose target slot the
    add is eligible for (ties on the lower id); None when there is none."""
    best: RosterEntry | None = None
    for e in roster:
        target = result.targets.get(e.player_id, e.slot)
        if target in (BENCH_LINEUP_SLOT, IR_LINEUP_SLOT) or target not in add.eligible_slots:
            continue
        if best is None or _this_week_key(e) < _this_week_key(best):
            best = e
    if best is None:
        return None
    add_h = hundredths(add.projection)
    start_h = hundredths(best.projection or 0.0)
    return StarterComparison(best.player_id, best.name, start_h, add_h, add_h - start_h)


# --- how likely an add is to be gone before our claim ----------------------------------------


def gone_chance(add: FreeAgent, teams_ahead: Sequence[TeamAhead]) -> float:
    """Chance that some team ahead of Eric in the waiver order claims *add* first.

    Per team: ``P_BASE`` + ``P_TREND`` x clamp(percentChange / ``TREND_FULL``, 0, 1) + ``P_HOLE``
    if the team has a hole at his position; times ``IDLE_FACTOR`` for an inactive team; clamped
    to [0, ``P_MAX``]. A None percentChange counts 0. The result is 1 - product(1 - p), 4 places.
    A guess model, not a measured one.
    """
    trend = min(max((add.percent_change or 0.0) / TREND_FULL, 0.0), 1.0)
    stay = 1.0
    for team in teams_ahead:
        p = P_BASE + P_TREND * trend
        if add.position_id in team.holes:
            p += P_HOLE
        if not team.active:
            p *= IDLE_FACTOR
        stay *= 1.0 - min(max(p, 0.0), P_MAX)
    return round(1.0 - stay, 4)


# --- the chain ---------------------------------------------------------------------------------


def _position_name(position_id: int) -> str:
    return POSITION_ID_TO_BUCKET.get(position_id, str(position_id))


def _factor_of(factors: Mapping[int, float | FactorLike] | None, add_id: int) -> Factor:
    value = factors.get(add_id) if factors is not None else None
    if value is None:
        return Factor(1.0)
    if isinstance(value, float | int):
        return Factor(float(value))
    return Factor(float(value.multiplier), value.reason)


@dataclass(frozen=True, slots=True)
class _Scored:
    add: FreeAgent
    factor: Factor
    score: int


def _land(gone: Sequence[float]) -> float:
    """The chance that at least one link is still there: every link must be gone for the chain
    to fail, so 1 - product(gone chance), 4 places. 0.0 for no links."""
    all_gone = 1.0
    for g in gone:
        all_gone *= g
    return round(1.0 - all_gone, 4)


def build_chain(
    *,
    roster: Sequence[RosterEntry],
    result: LineupResult,
    free_agents: Sequence[FreeAgent],
    kickoffs: Mapping[int, int | None],
    now_ms: int,
    weeks: Sequence[int],
    teams_ahead: Sequence[TeamAhead],
    factors: Mapping[int, float | FactorLike] | None = None,
    drop_id: int | None = None,
    excluded: frozenset[int] = frozenset(),
    depth_rule: bool = True,
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> ChainPlan:
    """The one chain for this league this week: ranked WAIVERS adds sharing one drop.

    *weeks* are the scoring periods Eric's team still has a matchup, in order (``weeks[0]`` is
    this week). Without *drop_id* the drop is the per-position lowest whose chain has the best
    first gain. With *drop_id* (Eric's dropdown pick, which must be in
    :func:`droppable_players`) exactly that player is the drop, and every add that no longer
    fits is reported in ``left_out`` with a reason. *excluded* are ids already used by filed
    claims. *depth_rule* False skips the ``LAND_TARGET`` cut (``CHAIN_MAX`` stays): for a chain
    Eric already approved, where no team is "ahead" and every add must keep its place.
    *unknown_kickoffs* are the pro teams whose game this week has no time yet: neither an add nor
    a drop.
    """
    if not weeks:
        raise ValueError("weeks must name at least this week")
    this_week = weeks[0]
    droppables = droppable_players(roster, result, kickoffs, excluded, unknown_kickoffs)
    everyone, _ = _all_droppables(roster, result, kickoffs, excluded, unknown_kickoffs)
    waiver_adds = sorted(
        (
            fa
            for fa in add_candidates(free_agents, kickoffs, now_ms, excluded, unknown_kickoffs)
            if fa.status == STATUS_WAIVERS
        ),
        key=lambda fa: fa.player_id,
    )

    left_out: list[LeftOut] = []
    scored: list[_Scored] = []
    for fa in waiver_adds:
        factor = _factor_of(factors, fa.player_id)
        projections = _add_projections(fa, this_week)
        s = score(projections, weeks, factor.multiplier)
        if s is None:
            week = _first_missing(projections, weeks)
            left_out.append(LeftOut(fa.player_id, fa.name, f"no projection in week {week}"))
        else:
            scored.append(_Scored(fa, factor, s))

    def drop_value(e: RosterEntry) -> int | None:
        return drop_score(_roster_projections(e, this_week), weeks)

    def chain_for(drop: RosterEntry, dscore: int) -> list[tuple[int, _Scored]]:
        rows = [
            (c.score - dscore, c)
            for c in scored
            if c.add.position_id == drop.position_id and c.score - dscore >= MIN_WAIVER_GAIN
        ]
        rows.sort(key=lambda r: (-r[0], r[1].add.player_id))
        return rows

    chosen: RosterEntry | None = None
    chosen_score = 0
    chain: list[tuple[int, _Scored]] = []
    if drop_id is not None:
        chosen = next((e for e in droppables if e.player_id == drop_id), None)
        if chosen is None:
            raise ValueError(f"player {drop_id} is not droppable")
        d = drop_value(chosen)
        if d is None:
            raise ValueError(f"player {drop_id} has no projection this week")
        chosen_score = d
        chain = chain_for(chosen, d)
        in_chain = {c.add.player_id for _, c in chain}
        for c in scored:
            if c.add.player_id in in_chain:
                continue
            if c.add.position_id != chosen.position_id:
                reason = f"not a {_position_name(chosen.position_id)}"
            else:
                reason = f"under {MIN_WAIVER_GAIN / 100:.1f} pts with {chosen.name}"
            left_out.append(LeftOut(c.add.player_id, c.add.name, reason))
    else:
        # Per position the lowest by the weighted score the gain is computed from (a player
        # without one is skipped); ties go to this week's points, then the player id.
        lowest: dict[int, tuple[tuple[int, int, int], RosterEntry, int]] = {}
        for e in droppables:
            d = drop_value(e)
            if d is None:
                continue
            key = (d, *_this_week_key(e))
            cur = lowest.get(e.position_id)
            if cur is None or key < cur[0]:
                lowest[e.position_id] = (key, e, d)
        best_key: tuple[int, int] | None = None
        for _, e, d in lowest.values():
            rows = chain_for(e, d)
            if not rows:
                continue
            key = (-rows[0][0], e.player_id)
            if best_key is None or key < best_key:
                best_key, chosen, chosen_score, chain = key, e, d, rows

    if chosen is None or not chain:
        return ChainPlan(
            drop=None,
            links=(),
            land_chance=0.0,
            cutoff_ms=None,
            droppables=droppables,
            left_out=tuple(sorted(left_out, key=lambda x: x.player_id)),
            add_candidates=len(waiver_adds),
            drop_candidates=len(everyone),
        )

    links: list[ChainLink] = []
    gones: list[float] = []
    for i, (gain, c) in enumerate(chain):
        land = _land(gones)
        if depth_rule and len(links) >= MIN_LINKS and land >= LAND_TARGET:
            reason = f"not needed: chain lands {land:.2f}"
        elif len(links) >= CHAIN_MAX:
            reason = "chain full"
        else:
            g = gone_chance(c.add, teams_ahead)
            gones.append(g)
            ms = c.add.waiver_process_ms
            links.append(
                ChainLink(
                    add_id=c.add.player_id,
                    name=c.add.name,
                    position_id=c.add.position_id,
                    score=c.score,
                    gain=gain,
                    gone_chance=g,
                    waiver_process_ms=ms,
                    cutoff_ms=ms - CUTOFF_BEFORE_MS if ms is not None else None,
                    starter=starter_comparison(c.add, roster, result),
                    factor=c.factor.multiplier,
                    factor_reason=c.factor.reason,
                )
            )
            continue
        # cut by depth: this add and every later one clear the bar too
        for _, rest in chain[i:]:
            left_out.append(LeftOut(rest.add.player_id, rest.add.name, reason))
        break

    cutoffs = [lk.cutoff_ms for lk in links]
    cutoff = None if any(x is None for x in cutoffs) else min(x for x in cutoffs if x is not None)
    return ChainPlan(
        drop=ChainDrop(chosen.player_id, chosen.name, chosen_score),
        links=tuple(links),
        land_chance=_land(gones),
        cutoff_ms=cutoff,
        droppables=droppables,
        left_out=tuple(sorted(left_out, key=lambda x: x.player_id)),
        add_candidates=len(waiver_adds),
        drop_candidates=len(everyone),
    )
