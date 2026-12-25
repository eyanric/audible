# pyright: strict
"""Waiver ranking: pure, no I/O, no clock. ``now_ms`` is an argument.

Pitch ``docs/pitches/espn-autopilot.md`` section 4. The rules, in order:

1. DROP candidates are bench players only. Never a current ESPN starter, never a player the
   lineup solver would start, never IR, never locked, and never anyone who might be back:
   OUT / DOUBTFUL / SUSPENSION, on bye, or without a projection are NOT droppable (the horizon
   past this week is unmeasured, so "he is bad this week" is not evidence he is bad).
2. ADD candidates are free agents and waiver players the lineup guard would start, whose game
   has not started.
3. A (add, drop) pair of the same ``defaultPositionId`` qualifies at a gain of at least
   ``MIN_WAIVER_GAIN`` hundredths. Best gain first, each player once, and at most
   ``MAX_CLAIMS_PER_WEEK`` claims per league per week counting those already filed.
4. A pair whose add is on WAIVERS is a CLAIM (cancellable until processed); a pair whose add
   is a FREEAGENT is only a SUGGESTION, because an immediate add is not cancellable.

Points are compared as integer hundredths, as ``lineup.py`` does, so 2.9 versus 3.0 is not a
float comparison.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..adapters.espn import BENCH_LINEUP_SLOT, IR_LINEUP_SLOT, FreeAgent, RosterEntry
from .lineup import LineupResult, guard_label

# Audible's own choice from the pitch ("gain at least 3 projected points a week"), not a
# measured edge. In hundredths of a point.
MIN_WAIVER_GAIN = 300
MAX_CLAIMS_PER_WEEK = 2

STATUS_WAIVERS = "WAIVERS"
STATUS_FREE_AGENT = "FREEAGENT"


@dataclass(frozen=True, slots=True)
class WaiverPair:
    add_id: int
    add_name: str
    drop_id: int
    drop_name: str
    status: str  # the add's status: WAIVERS (a claim) or FREEAGENT (a suggestion)
    gain: int  # add minus drop projection, in hundredths of a point
    reason: str  # "+<gain> pts this week"


@dataclass(frozen=True, slots=True)
class WaiverPlan:
    claims: tuple[WaiverPair, ...]  # to be filed (cancellable); at most the cap left
    suggestions: tuple[WaiverPair, ...]  # never written
    claims_left: int  # cap minus claims already filed, before this plan
    add_candidates: int
    drop_candidates: int


def hundredths(points: float) -> int:
    return round(points * 100)


def _is_starter_slot(slot: int) -> bool:
    # Anything that is not bench or IR counts as a starting slot, including a slot id we do not
    # model: a player parked somewhere we cannot reason about is not ours to drop.
    return slot not in (BENCH_LINEUP_SLOT, IR_LINEUP_SLOT)


def drop_candidates(
    roster: Sequence[RosterEntry],
    result: LineupResult,
    kickoffs: Mapping[int, int | None],
    excluded: frozenset[int] = frozenset(),
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> dict[int, RosterEntry]:
    """Per ``defaultPositionId``, the one player Eric could drop: the lowest-projected of the
    players that pass every rule of step 1. Ties break on the lower player id. A player on a
    pro team in *unknown_kickoffs* (a game with no time yet) is not droppable."""
    best: dict[int, RosterEntry] = {}
    for e in roster:
        if e.player_id in excluded or e.pro_team_id in unknown_kickoffs:
            continue
        if _is_starter_slot(e.slot) or _is_starter_slot(result.targets.get(e.player_id, e.slot)):
            continue
        if e.slot == IR_LINEUP_SLOT or e.injury_status == "INJURY_RESERVE":
            continue
        if e.locked or e.player_id in result.locked:
            continue
        # startable now, WITH a projection > 0: guard_label is None only then
        if guard_label(e.injury_status, e.projection, kickoffs.get(e.pro_team_id)) is not None:
            continue
        current = best.get(e.position_id)
        key = (hundredths(e.projection or 0.0), e.player_id)
        if current is None or key < (hundredths(current.projection or 0.0), current.player_id):
            best[e.position_id] = e
    return best


def add_candidates(
    free_agents: Sequence[FreeAgent],
    kickoffs: Mapping[int, int | None],
    now_ms: int,
    excluded: frozenset[int] = frozenset(),
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> list[FreeAgent]:
    """Unrostered players the lineup guard would start, whose game has not started. A player on
    a pro team in *unknown_kickoffs* (a game with no time yet) is not an add."""
    out: list[FreeAgent] = []
    for fa in free_agents:
        if fa.player_id in excluded or fa.status not in (STATUS_WAIVERS, STATUS_FREE_AGENT):
            continue
        if fa.pro_team_id in unknown_kickoffs:
            continue
        kickoff = kickoffs.get(fa.pro_team_id)
        if guard_label(fa.injury_status, fa.projection, kickoff) is not None:
            continue
        if kickoff is None or kickoff <= now_ms:
            continue
        out.append(fa)
    return out


def rank_waivers(
    roster: Sequence[RosterEntry],
    result: LineupResult,
    free_agents: Sequence[FreeAgent],
    kickoffs: Mapping[int, int | None],
    now_ms: int,
    filed: Sequence[tuple[int, int]] = (),
) -> WaiverPlan:
    """The claims to file and the free-agent adds to suggest.

    *filed* is each ``(add id, drop id)`` already filed or pending this week in this league: it
    counts against the cap, and neither player is used again (the dropped player is still on the
    roster until waivers run, and a second claim on him would collide with the first).
    """
    claims_left = max(0, MAX_CLAIMS_PER_WEEK - len(filed))
    used = frozenset(pid for pair in filed for pid in pair)
    drops = drop_candidates(roster, result, kickoffs, used)
    adds = add_candidates(free_agents, kickoffs, now_ms, used)

    pairs: list[WaiverPair] = []
    for fa in adds:
        drop = drops.get(fa.position_id)
        if drop is None:
            continue
        gain = hundredths(fa.projection) - hundredths(drop.projection or 0.0)
        if gain < MIN_WAIVER_GAIN:
            continue
        pairs.append(
            WaiverPair(
                add_id=fa.player_id,
                add_name=fa.name,
                drop_id=drop.player_id,
                drop_name=drop.name,
                status=fa.status,
                gain=gain,
                reason=f"+{gain / 100:.1f} pts this week",
            )
        )
    # Best gain first; ties on ids so the order never depends on ESPN's list order.
    pairs.sort(key=lambda p: (-p.gain, p.add_id, p.drop_id))

    claims: list[WaiverPair] = []
    suggestions: list[WaiverPair] = []
    taken: set[int] = set()
    for pair in pairs:
        if pair.add_id in taken or pair.drop_id in taken:
            continue
        if pair.status == STATUS_WAIVERS:
            if len(claims) >= claims_left:
                continue
            claims.append(pair)
        else:
            # Suggestions are capped too, so a notice stays short; they never use up the
            # claim cap, because nothing is written for them.
            if len(suggestions) >= MAX_CLAIMS_PER_WEEK:
                continue
            suggestions.append(pair)
        taken.update((pair.add_id, pair.drop_id))
    return WaiverPlan(
        claims=tuple(claims),
        suggestions=tuple(suggestions),
        claims_left=claims_left,
        add_candidates=len(adds),
        drop_candidates=len(drops),
    )
