# pyright: strict
"""The lineup solver: pure, no I/O, no clock. ``now_ms`` is an argument.

Season review (pitch ``docs/pitches/espn-autopilot.md``): the value is the GUARD -- never start
a player who is Out, on bye or projected 0 -- not the optimizer. So the rules run in order:

1. Lock: a player whose game has started (or starts within two minutes) never moves, and his
   slot is not available. IR players never move and never move in.
2. Unstartable: Out / IR / Suspended / Doubtful, bye week, or no projection / projected <= 0.
3. Fill every available starting slot instance, maximising lexicographically
   (filled slots, slots NOT filled by an unstartable player, total projection in hundredths,
   players left where they are).

**Search method.** The objective is additive over (player, slot-instance) pairs -- a bench
player who stays put is "kept" exactly when he is not assigned -- so the exact optimum is a
maximum-weight assignment. It is solved with the Hungarian algorithm over integer weights that
pack the four tiers into one number (each tier's total is bounded below one unit of the tier
above), which makes it provably exact and fast, and deterministic: players are ordered by id
and the algorithm has no randomness. ``tests/autopilot/test_autopilot_solver.py`` checks it
against an independent brute force over every legal assignment.

The result carries everything a notice needs. It writes nothing.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..adapters.espn import BENCH_LINEUP_SLOT, IR_LINEUP_SLOT, RosterEntry

# Audible's own choice, not a measured edge: a projection-only change smaller than this is
# noise from ESPN's rounding, and a write is never free (visible pattern on Eric's account).
# A change that starts one more healthy player (an empty slot filled) is not projection-only.
MIN_GAIN = 0.5

# ESPN locks a player at his own kickoff; stay clear of it so a write cannot land mid-lock.
LOCK_LEAD_MS = 2 * 60 * 1000

UNSTARTABLE_STATUSES = frozenset({"OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"})
KNOWN_STATUSES = UNSTARTABLE_STATUSES | frozenset(
    {"ACTIVE", "QUESTIONABLE", "DAY_TO_DAY", "NORMAL"}
)

# Tier multipliers. A tier's total can never reach one unit of the tier above it:
# kept <= players (< 10_000), hundredths <= 10**10 (a hundred million points).
_KEPT = 1
_PROJECTION = 10_000
_STARTABLE = _PROJECTION * 10**10
_FILLED = _STARTABLE * 10_000
_INELIGIBLE = 10**40  # cost; never chosen because an empty slot costs 0
_INF = 10**80


@dataclass(frozen=True, slots=True)
class LineupMove:
    player_id: int
    name: str
    from_slot: int
    to_slot: int
    reason: str


@dataclass(frozen=True, slots=True)
class QuestionableStarter:
    player_id: int
    name: str
    slot: int
    kickoff_ms: int | None


@dataclass(frozen=True, slots=True)
class LineupResult:
    week: int
    targets: dict[int, int]  # player id -> target slot, every rostered player (after any drop)
    moves: tuple[LineupMove, ...]  # to-bench first; empty when nothing should change
    has_guard: bool  # some move takes an unstartable player out of a starting slot
    guarded: tuple[str, ...]  # "<name> <label>" of each guarded player
    guarded_ids: tuple[int, ...]  # their player ids, same order
    questionable: tuple[QuestionableStarter, ...]  # unlocked QUESTIONABLE starters
    unknown_statuses: tuple[tuple[str, str], ...]  # (name, status) not in the known set
    stuck: tuple[str, ...]  # unstartable starters left in place (no legal replacement)
    locked: frozenset[int]  # player ids locked by lineupLocked or kickoff
    unstartable: dict[int, str]  # player id -> guard label, for the log
    gain: float  # starters' projected total, new minus current, in points
    dropped: bool  # a projection-only change was dropped for being under MIN_GAIN
    objective: tuple[int, int, int, int]  # (filled, startable, hundredths, kept), optimum
    optimum: dict[int, int]  # player id -> slot of the optimum, before any drop
    # Player ids for the notice, each parallel to the field it belongs to.
    unknown_status_ids: tuple[int, ...] = ()  # of ``unknown_statuses``
    stuck_ids: tuple[int, ...] = ()  # of ``stuck``
    unknown_kickoff_ids: tuple[int, ...] = ()  # on a team whose game this week has no time yet


def is_locked(entry: RosterEntry, kickoff_ms: int | None, now_ms: int) -> bool:
    """Locked by ESPN, or his game starts within two minutes (or already did)."""
    return entry.locked or (kickoff_ms is not None and kickoff_ms <= now_ms + LOCK_LEAD_MS)


def guard_label(
    injury_status: str | None, projection: float | None, kickoff_ms: int | None
) -> str | None:
    """Why the guard refuses to start a player with these facts, or None if he is startable.

    One rule for rostered players and free agents alike, so a waiver add is judged exactly as
    the lineup would judge him. A D/ST has no ``injuryStatus`` at all, so it is judged only by
    bye and projection.
    """
    if injury_status in UNSTARTABLE_STATUSES:
        return injury_status
    if kickoff_ms is None:
        return "bye"
    if projection is None:
        return "no projection"
    if projection <= 0:
        return "projected 0"
    return None


def unstartable_label(entry: RosterEntry, kickoff_ms: int | None) -> str | None:
    """Why the guard refuses to start him, or None if he is startable."""
    return guard_label(entry.injury_status, entry.projection, kickoff_ms)


def _status_label(entry: RosterEntry) -> str | None:
    """The guard's answer from his injury status alone: all that is known of a player whose game
    has no time yet (no bye, no projection test)."""
    return entry.injury_status if entry.injury_status in UNSTARTABLE_STATUSES else None


def effective_hundredths(entry: RosterEntry, label: str | None) -> int:
    """Projection in hundredths of a point; an unstartable player contributes nothing."""
    if label is not None or entry.projection is None:
        return 0
    return round(entry.projection * 100)


def _min_cost_assignment(cost: list[list[int]]) -> list[int]:
    """Hungarian algorithm (rows <= columns): the column chosen for each row, min total cost."""
    n = len(cost)
    m = len(cost[0]) if n else 0
    u = [0] * (n + 1)
    v = [0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [_INF] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = _INF
            j1 = 0
            for j in range(1, m + 1):
                if used[j]:
                    continue
                cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                if cur < minv[j]:
                    minv[j] = cur
                    way[j] = j0
                if minv[j] < delta:
                    delta = minv[j]
                    j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    answer = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            answer[p[j] - 1] = j - 1
    return answer


def solve_lineup(
    roster: Sequence[RosterEntry],
    slot_counts: Mapping[int, int],
    week: int,
    now_ms: int,
    kickoffs: Mapping[int, int | None],
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> LineupResult:
    """The best legal lineup. *kickoffs* maps pro team id -> kickoff ms this week (None = bye).

    A pro team absent from *kickoffs* has no game: it reads as a bye, which benches him
    rather than starting a player we know nothing about.

    *unknown_kickoffs* are the pro teams whose game this week is listed with no time yet: a game,
    not a bye. A player on one stays exactly where he is (not benched as a bye, not promoted, not
    moved for his projection), except that an unstartable STATUS (Out, IR, Doubtful, suspended)
    in a starting slot is still replaced while ESPN has not locked him.
    """
    starting = {
        s: n
        for s, n in slot_counts.items()
        if n > 0 and s not in (BENCH_LINEUP_SLOT, IR_LINEUP_SLOT)
    }
    kick = {e.player_id: kickoffs.get(e.pro_team_id) for e in roster}
    locked = {e.player_id for e in roster if is_locked(e, kick[e.player_id], now_ms)}
    tbd = {e.player_id for e in roster if e.pro_team_id in unknown_kickoffs}
    label = {
        e.player_id: (
            _status_label(e) if e.player_id in tbd else unstartable_label(e, kick[e.player_id])
        )
        for e in roster
    }
    odd_status = [
        e for e in roster if e.injury_status is not None and e.injury_status not in KNOWN_STATUSES
    ]
    unknown = tuple((e.name, str(e.injury_status)) for e in odd_status)

    # Movable: unlocked players in a starting slot or on the bench. IR, locked, and any player
    # parked in a slot we do not model never move (conservative: a slot we cannot reason about
    # is a slot we do not touch).
    movable = sorted(
        (
            e
            for e in roster
            if e.player_id not in locked
            and e.slot != IR_LINEUP_SLOT
            and (e.slot in starting or e.slot == BENCH_LINEUP_SLOT)
            # a player on an unknown game is pinned unless his status says he cannot start
            and (e.player_id not in tbd or (label[e.player_id] is not None and e.slot in starting))
        ),
        key=lambda e: e.player_id,
    )
    movable_ids = {e.player_id for e in movable}
    taken: dict[int, int] = {}
    for e in roster:
        if e.player_id not in movable_ids and e.slot in starting:
            taken[e.slot] = taken.get(e.slot, 0) + 1
    instances = [
        s for s in sorted(starting) for _ in range(max(0, starting[s] - taken.get(s, 0)))
    ]

    # rows = slot instances; columns = movable players, then one "leave empty" column per row
    rows, players = len(instances), len(movable)
    cost: list[list[int]] = []
    for slot in instances:
        row: list[int] = []
        for e in movable:
            if slot not in e.eligible_slots:
                row.append(_INELIGIBLE)
                continue
            lab = label[e.player_id]
            weight = _FILLED
            weight += 0 if lab is not None else _STARTABLE
            weight += _PROJECTION * effective_hundredths(e, lab)
            # "kept": +1 for staying in a slot; a benched player is kept by NOT being assigned,
            # so assigning him costs the 1 he would have scored for staying.
            weight += _KEPT * (int(e.slot == slot) - int(e.slot == BENCH_LINEUP_SLOT))
            row.append(-weight)
        row.extend([0] * rows)
        cost.append(row)
    chosen = _min_cost_assignment(cost) if rows else []

    optimum = {e.player_id: e.slot for e in roster}  # fixed players stay put
    for e in movable:
        optimum[e.player_id] = BENCH_LINEUP_SLOT
    for slot, col in zip(instances, chosen, strict=True):
        if col < players:
            optimum[movable[col].player_id] = slot

    by_id = {e.player_id: e for e in roster}
    filled = startable = hundredths = kept = 0
    for e in movable:
        target = optimum[e.player_id]
        if target != BENCH_LINEUP_SLOT:
            filled += 1
            if label[e.player_id] is None:
                startable += 1
            hundredths += effective_hundredths(e, label[e.player_id])
        if target == e.slot:
            kept += 1
    objective = (filled, startable, hundredths, kept)
    current_hundredths = sum(
        effective_hundredths(e, label[e.player_id]) for e in movable if e.slot in starting
    )
    gain_h = hundredths - current_hundredths

    raw_moves = sorted(
        (e for e in movable if optimum[e.player_id] != e.slot),
        key=lambda e: (optimum[e.player_id] != BENCH_LINEUP_SLOT, e.player_id),
    )
    guard_ids = [
        e.player_id for e in raw_moves if e.slot in starting and label[e.player_id] is not None
    ]
    guarded = tuple(f"{by_id[i].name} {label[i]}" for i in guard_ids)

    # An empty starting slot the optimum fills with a healthy player starts one more startable
    # player; that is not noise from rounding, so the minimum gain does not drop it (unless it
    # also lowers the projected total). It benches nobody, so it is no guard change either.
    startable_now = sum(
        1 for e in movable if e.slot in starting and label[e.player_id] is None
    )
    fills_slot = not guard_ids and startable > startable_now and gain_h >= 0
    small = gain_h < round(MIN_GAIN * 100)

    def reason(e: RosterEntry) -> str:
        if not guard_ids:
            if fills_slot and small:
                return "fills an empty slot"
            return f"projection: +{gain_h / 100:.1f} pts"
        if e.player_id in guard_ids:
            return f"guard: {e.name} {label[e.player_id]}"
        return "guard: " + ", ".join(guarded)

    dropped = bool(raw_moves) and not guard_ids and small and not fills_slot
    final = {e.player_id: e.slot for e in roster} if dropped else optimum
    moves: tuple[LineupMove, ...] = (
        ()
        if dropped
        else tuple(
            LineupMove(e.player_id, e.name, e.slot, optimum[e.player_id], reason(e))
            for e in raw_moves
        )
    )

    questionable = tuple(
        QuestionableStarter(e.player_id, e.name, final[e.player_id], kick[e.player_id])
        for e in roster
        if e.injury_status == "QUESTIONABLE"
        and e.player_id not in locked
        and final[e.player_id] in starting
    )
    stuck_entries = [
        e for e in roster if label[e.player_id] is not None and final[e.player_id] in starting
    ]
    stuck = tuple(f"{e.name} {label[e.player_id]}" for e in stuck_entries)
    return LineupResult(
        week=week,
        targets=final,
        moves=moves,
        has_guard=bool(guard_ids),
        guarded=guarded,
        guarded_ids=tuple(guard_ids),
        questionable=questionable,
        unknown_statuses=unknown,
        stuck=stuck,
        locked=frozenset(locked),
        unstartable={i: lab for i, lab in label.items() if lab is not None},
        gain=gain_h / 100,
        dropped=dropped,
        objective=objective,
        optimum=optimum,
        unknown_status_ids=tuple(e.player_id for e in odd_status),
        stuck_ids=tuple(e.player_id for e in stuck_entries),
        unknown_kickoff_ids=tuple(e.player_id for e in roster if e.player_id in tbd),
    )
