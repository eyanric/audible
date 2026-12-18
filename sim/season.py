# pyright: strict
"""Season engine: weekly head-to-head, lineups from projections, waivers, free agency, playoffs.

Pure and deterministic -- the same inputs and seed give an identical ``SeasonResult``. No I/O,
no clock, no data files: weekly numbers come in through a ``WeekData`` the caller supplies, and
team behaviour through a ``TeamPolicy``. Nothing here wires into a runner. There are no trades.

Weeks are numbered from 1. Regular season is weeks ``1..regular_weeks``; ``playoff_weeks`` are
later weeks, one per round.

THE RULES (each is pinned by a gate in ``sim/test_g_season.py``)

(a) Schedule. A seeded round robin over ``regular_weeks``: every team plays exactly one team
    each week, and a pairing repeats only after every other team has been played.

(b) Lineups. Each week, BEFORE scoring, a team's lineup is the best legal assignment by
    ``WeekData.projection`` over ``starting_slots`` and ``slot_eligibility``. A player whose
    projection is None cannot start. Rows are slot instances; columns are the startable
    players plus one zero-cost "leave empty" column per row (``_min_cost_assignment`` needs
    rows <= columns); cost is ``-round(projection * 100)``, an ineligible cell costs 10**9.
    A projection <= 0 is allowed to start but is never preferred to an empty slot, because an
    empty slot costs 0. An empty slot scores 0. The lineup NEVER reads ``points``.

(c) Score. The sum of the starters' ``points``; None (bye, inactive) scores 0.

(d) Standings. Order by wins (a tied matchup is half a win), then points for, then one random
    key per team drawn once per season from the seed -- never a fresh draw per comparison.

(e) Waivers and free agency run after week w is scored and before week w+1's lineups; there is
    no run before week 1 and none after the last regular week. Each team's ``claims`` list is
    read ONCE, at the start of the run, from one snapshot. Waiver order:
      * ``inverse_standings``: worst first, fixed for the whole run, recomputed every week.
      * ``rolling``: starts as the reverse of ``draft_order``; a successful claimant moves to
        the end immediately and the order carries over to the next week.
    Processing is in passes over the order as it stood when the pass began. In a pass each team
    tries its claims from the top, skipping illegal wishes, and makes AT MOST ONE successful
    claim; passes repeat until a full pass makes no claim. A move ``(add, drop)`` is legal when
    ``add`` is in the pool and unrostered, ``add != drop``, ``drop`` is on that team, and
    ``add`` was not dropped this week.
    Then the free-agent phase: teams in a seeded random order, each once, each applies every
    legal move of its ``free_agent_moves`` in order (read when that team's turn comes, so it
    sees earlier teams' moves), skipping illegal ones. A player dropped this week -- by waivers
    or by free agency -- cannot be added until the next week's waivers.

(f) Roster size is constant: an add always comes with a drop.

(g) Playoffs. The top ``playoff_teams`` by standings, a fixed bracket, no reseeding, one week
    per round. With 6 teams over 3 weeks, week 1 is 3v6 and 4v5 with seeds 1-2 on a bye, week 2
    is 1 v winner(4v5) and 2 v winner(3v6), week 3 the final. With 4 teams: 1v4, 2v3, final.
    The higher seed wins a tied playoff game. Lineups are set by projection from the rosters
    as they stood after the last regular week.

(h) The round robin is the circle method over one seeded permutation of the teams. Weeks past
    n-1 repeat the same round sequence from its start.

POLICY ISOLATION. A policy receives a frozen ``LeagueView``: rosters, standings, waiver order,
free agents and a projection accessor that answers only for weeks AFTER the last scored week.
It never sees the live state, never ``points``, and never per-team weekly scores. ``view.week``
is that last scored week, the same value as the ``week`` argument.

RANDOMNESS. Every random draw comes from its own ``random.Random`` seeded with a string made
of the season seed and a purpose, so the streams are independent of each other and of how many
draws another stream made.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Protocol

from audible.autopilot.lineup import _min_cost_assignment  # pyright: ignore[reportPrivateUsage]

_INELIGIBLE = 10**9  # cost; never chosen because an empty column costs 0

WaiverOrder = Literal["inverse_standings", "rolling"]


@dataclass(frozen=True)
class LeagueRules:
    teams: tuple[str, ...]
    starting_slots: tuple[str, ...]
    slot_eligibility: Mapping[str, tuple[str, ...]]
    bench_size: int
    regular_weeks: int
    playoff_teams: int
    playoff_weeks: tuple[int, ...]  # one week per round; two-week rounds are not supported
    waiver_order: WaiverOrder


@dataclass(frozen=True)
class Player:
    id: str
    position: str


class WeekData(Protocol):
    def points(self, player_id: str, week: int) -> float | None:
        """Fantasy points scored. None = did not play (bye or inactive); scores 0."""
        ...

    def projection(self, player_id: str, week: int) -> float | None:
        """The projection known BEFORE ``week``. None = cannot start."""
        ...


@dataclass(frozen=True)
class StandingRow:
    team: str
    wins: int
    losses: int
    ties: int
    points_for: float
    points_against: float


@dataclass(frozen=True)
class LeagueView:
    """Everything a policy may know after ``week`` was scored. Immutable."""

    week: int
    rules: LeagueRules
    rosters: Mapping[str, tuple[Player, ...]]
    standings: tuple[StandingRow, ...]  # best first
    waiver_order: tuple[str, ...]  # first claims first
    free_agents: tuple[Player, ...]  # sorted by id
    projection: Callable[[str, int], float | None]  # raises for weeks <= ``week``


class TeamPolicy(Protocol):
    def claims(self, state: LeagueView, week: int) -> list[tuple[str, str]]:
        """Ordered wish list of ``(add_id, drop_id)`` for the waiver run after ``week``."""
        ...

    def free_agent_moves(self, state: LeagueView, week: int) -> list[tuple[str, str]]:
        """``(add_id, drop_id)`` moves for the free-agent phase after ``week``."""
        ...


@dataclass(frozen=True)
class Transaction:
    week: int  # the week just scored
    phase: Literal["waiver", "free_agent"]
    team: str
    add: str
    drop: str


@dataclass(frozen=True)
class PlayoffGame:
    week: int
    round: int  # 1-based
    high_seed: int
    low_seed: int
    high_team: str
    low_team: str
    high_score: float
    low_score: float
    winner: str


@dataclass(frozen=True)
class PlayoffRound:
    week: int
    games: tuple[PlayoffGame, ...]
    byes: tuple[str, ...]


@dataclass(frozen=True)
class SeasonResult:
    matchups: dict[int, tuple[tuple[str, str], ...]]  # regular season, by week
    scores: dict[int, dict[str, float]]  # every week; playoff weeks hold only those who played
    lineups: dict[int, dict[str, tuple[str | None, ...]]]  # slot-aligned ids, None = empty
    rosters: dict[int, dict[str, tuple[str, ...]]]  # rosters the week's lineups were set from
    waiver_orders: dict[int, tuple[str, ...]]  # keyed by the week just scored
    standings: tuple[StandingRow, ...]  # regular season, best first
    playoffs: tuple[PlayoffRound, ...]
    champion: str
    transactions: tuple[Transaction, ...]


@dataclass
class _Record:
    wins: int = 0
    losses: int = 0
    ties: int = 0
    points_for: float = 0.0
    points_against: float = 0.0


def _validate(
    rules: LeagueRules,
    rosters: Mapping[str, Sequence[Player]],
    draft_order: Sequence[str],
    pool: Sequence[Player],
    policies: Mapping[str, TeamPolicy],
) -> None:
    n = len(rules.teams)
    if len(set(rules.teams)) != n:
        raise ValueError("duplicate team names")
    if n < 2 or n % 2:
        raise ValueError(f"team count must be even and at least 2, got {n}")
    if rules.waiver_order not in ("inverse_standings", "rolling"):
        raise ValueError(f"unknown waiver_order {rules.waiver_order!r}")
    if rules.regular_weeks < 1 or rules.bench_size < 0:
        raise ValueError("regular_weeks must be >= 1 and bench_size >= 0")
    if not 2 <= rules.playoff_teams <= n:
        raise ValueError(f"playoff_teams must be in 2..{n}, got {rules.playoff_teams}")
    rounds = (rules.playoff_teams - 1).bit_length()  # ceil(log2(playoff_teams))
    if len(rules.playoff_weeks) != rounds:
        raise ValueError(
            f"{rules.playoff_teams} playoff teams need {rounds} playoff weeks "
            f"(one per round), got {len(rules.playoff_weeks)}"
        )
    weeks = (rules.regular_weeks, *rules.playoff_weeks)
    if any(a >= b for a, b in zip(weeks, weeks[1:], strict=False)):
        raise ValueError("playoff_weeks must be increasing and after regular_weeks")
    for slot in rules.starting_slots:
        if slot not in rules.slot_eligibility:
            raise ValueError(f"slot {slot!r} has no slot_eligibility entry")
    if sorted(draft_order) != sorted(rules.teams):
        raise ValueError("draft_order must list every team exactly once")
    if set(rosters) != set(rules.teams):
        raise ValueError("rosters must have exactly one entry per team")
    if not set(policies) <= set(rules.teams):
        raise ValueError("policies names a team that is not in the league")
    size = len(rules.starting_slots) + rules.bench_size
    pool_by_id = {p.id: p for p in pool}
    if len(pool_by_id) != len(pool):
        raise ValueError("pool has duplicate player ids")
    seen: set[str] = set()
    for team, roster in rosters.items():
        if len(roster) != size:
            raise ValueError(f"{team} has {len(roster)} players, expected {size}")
        for p in roster:
            if p.id in seen:
                raise ValueError(f"{p.id} is on two rosters")
            seen.add(p.id)
            if pool_by_id.get(p.id) != p:
                raise ValueError(f"rostered player {p.id} is not in the pool")


def _schedule(teams: Sequence[str], seed: int) -> list[tuple[tuple[str, str], ...]]:
    """Circle method over one seeded permutation: n-1 rounds, each a perfect matching."""
    perm = list(teams)
    random.Random(f"{seed}:schedule").shuffle(perm)
    m = len(perm) - 1
    rest = perm[1:]
    rounds: list[tuple[tuple[str, str], ...]] = []
    for r in range(m):
        arr = rest[m - r :] + rest[: m - r]
        pairs = [(perm[0], arr[0])]
        pairs.extend((arr[i], arr[m - i]) for i in range(1, (m - 1) // 2 + 1))
        rounds.append(tuple(pairs))
    return rounds


def _bracket_order(size: int) -> list[int]:
    """Seeds in bracket order for a power-of-two bracket: 1v8, 4v5, 2v7, 3v6 for size 8."""
    order = [1]
    while len(order) < size:
        total = 2 * len(order) + 1
        order = [x for s in order for x in (s, total - s)]
    return order


class _Season:
    def __init__(
        self,
        rules: LeagueRules,
        rosters: Mapping[str, Sequence[Player]],
        draft_order: Sequence[str],
        pool: Sequence[Player],
        data: WeekData,
        policies: Mapping[str, TeamPolicy],
        seed: int,
    ) -> None:
        self.rules = rules
        self.data = data
        self.policies = policies
        self.seed = seed
        self.rosters: dict[str, list[Player]] = {t: list(rosters[t]) for t in rules.teams}
        self.pool_by_id = {p.id: p for p in pool}
        self.owner: dict[str, str | None] = {p.id: None for p in pool}
        for team, roster in self.rosters.items():
            for p in roster:
                self.owner[p.id] = team
        # One key per team for the whole season; a fresh draw per comparison would make the
        # standings order depend on how the sort happened to compare.
        key_rng = random.Random(f"{seed}:tiebreak")
        self.tiebreak = {t: key_rng.random() for t in rules.teams}
        self.records = {t: _Record() for t in rules.teams}
        self.rolling = list(reversed(draft_order))
        self.last_scored = 0
        self.dropped: set[str] = set()
        self.transactions: list[Transaction] = []

    # -- standings -------------------------------------------------------------------------

    def standing_order(self) -> list[str]:
        def key(team: str) -> tuple[float, float, float, str]:
            r = self.records[team]
            return (-(r.wins + 0.5 * r.ties), -r.points_for, -self.tiebreak[team], team)

        return sorted(self.rules.teams, key=key)

    def standing_rows(self) -> tuple[StandingRow, ...]:
        rows: list[StandingRow] = []
        for team in self.standing_order():
            r = self.records[team]
            rows.append(StandingRow(team, r.wins, r.losses, r.ties, r.points_for, r.points_against))
        return tuple(rows)

    # -- lineups ---------------------------------------------------------------------------

    def lineup(self, team: str, week: int) -> tuple[Player | None, ...]:
        slots = self.rules.starting_slots
        startable: list[tuple[Player, float]] = []
        for p in sorted(self.rosters[team], key=lambda p: p.id):
            proj = self.data.projection(p.id, week)
            if proj is not None:
                startable.append((p, proj))
        cost: list[list[int]] = []
        for slot in slots:
            eligible = self.rules.slot_eligibility[slot]
            row = [
                -round(proj * 100) if p.position in eligible else _INELIGIBLE
                for p, proj in startable
            ]
            row.extend([0] * len(slots))  # one "leave empty" column per row
            cost.append(row)
        chosen = _min_cost_assignment(cost)
        return tuple(startable[c][0] if c < len(startable) else None for c in chosen)

    def score(self, lineup: tuple[Player | None, ...], week: int) -> float:
        total = 0.0
        for p in lineup:
            if p is not None:
                total += self.data.points(p.id, week) or 0.0
        return total

    # -- waivers and free agency -----------------------------------------------------------

    def free_agents(self) -> tuple[Player, ...]:
        return tuple(self.pool_by_id[i] for i in sorted(self.owner) if self.owner[i] is None)

    def waiver_order(self) -> list[str]:
        if self.rules.waiver_order == "rolling":
            return list(self.rolling)
        return list(reversed(self.standing_order()))  # worst first

    def view(self, week: int, order: Sequence[str]) -> LeagueView:
        def projection(player_id: str, wk: int) -> float | None:
            if wk <= week:
                raise ValueError(f"projection for week {wk} asked after week {week} was scored")
            return self.data.projection(player_id, wk)

        return LeagueView(
            week=week,
            rules=self.rules,
            rosters=MappingProxyType({t: tuple(r) for t, r in self.rosters.items()}),
            standings=self.standing_rows(),
            waiver_order=tuple(order),
            free_agents=self.free_agents(),
            projection=projection,
        )

    def legal(self, team: str, add: str, drop: str) -> bool:
        if add not in self.pool_by_id:
            return False
        if self.owner[add] is not None:
            return False
        if add == drop:
            return False
        if not any(p.id == drop for p in self.rosters[team]):
            return False
        return add not in self.dropped

    def apply(
        self, week: int, phase: Literal["waiver", "free_agent"], team: str, add: str, drop: str
    ) -> None:
        roster = self.rosters[team]
        idx = next(i for i, p in enumerate(roster) if p.id == drop)
        roster[idx] = self.pool_by_id[add]
        self.owner[drop] = None
        self.owner[add] = team
        self.dropped.add(drop)
        self.transactions.append(Transaction(week, phase, team, add, drop))

    def waiver_run(self, week: int) -> tuple[str, ...]:
        """Waivers then free agency after ``week``; returns the waiver order the run used."""
        self.dropped = set()
        order = self.waiver_order()
        start_order = tuple(order)
        snapshot = self.view(week, order)
        wishes = {
            t: list(self.policies[t].claims(snapshot, week)) if t in self.policies else []
            for t in self.rules.teams
        }
        while True:
            claimed = False
            for team in list(order):  # the order as the pass began
                for add, drop in wishes[team]:
                    if not self.legal(team, add, drop):
                        continue
                    self.apply(week, "waiver", team, add, drop)
                    if self.rules.waiver_order == "rolling":
                        order.remove(team)
                        order.append(team)
                        self.rolling = list(order)
                    claimed = True
                    break  # at most one successful claim per pass
            if not claimed:
                break

        fa_order = list(self.rules.teams)
        random.Random(f"{self.seed}:free_agents:{week}").shuffle(fa_order)
        for team in fa_order:
            if team not in self.policies:
                continue
            moves = self.policies[team].free_agent_moves(self.view(week, order), week)
            for add, drop in list(moves):
                if self.legal(team, add, drop):
                    self.apply(week, "free_agent", team, add, drop)
        return start_order

    # -- the season ------------------------------------------------------------------------

    def run(self) -> SeasonResult:
        rules = self.rules
        rounds = _schedule(rules.teams, self.seed)
        matchups: dict[int, tuple[tuple[str, str], ...]] = {}
        scores: dict[int, dict[str, float]] = {}
        lineups: dict[int, dict[str, tuple[str | None, ...]]] = {}
        rosters: dict[int, dict[str, tuple[str, ...]]] = {}
        waiver_orders: dict[int, tuple[str, ...]] = {}

        def play(week: int, teams: Sequence[str]) -> None:
            lineups[week] = {}
            scores[week] = {}
            rosters[week] = {t: tuple(p.id for p in r) for t, r in self.rosters.items()}
            for team in teams:
                lu = self.lineup(team, week)
                lineups[week][team] = tuple(p.id if p else None for p in lu)
                scores[week][team] = self.score(lu, week)

        for week in range(1, rules.regular_weeks + 1):
            pairs = rounds[(week - 1) % len(rounds)]
            matchups[week] = pairs
            play(week, rules.teams)
            for a, b in pairs:
                sa, sb = scores[week][a], scores[week][b]
                ra, rb = self.records[a], self.records[b]
                ra.points_for += sa
                ra.points_against += sb
                rb.points_for += sb
                rb.points_against += sa
                if sa > sb:
                    ra.wins += 1
                    rb.losses += 1
                elif sb > sa:
                    rb.wins += 1
                    ra.losses += 1
                else:
                    ra.ties += 1
                    rb.ties += 1
            self.last_scored = week
            if week < rules.regular_weeks:
                waiver_orders[week] = self.waiver_run(week)

        standings = self.standing_rows()
        seeded = [row.team for row in standings[: rules.playoff_teams]]
        playoff_rounds, champion = self.playoffs(seeded, play, scores)
        return SeasonResult(
            matchups=matchups,
            scores=scores,
            lineups=lineups,
            rosters=rosters,
            waiver_orders=waiver_orders,
            standings=standings,
            playoffs=playoff_rounds,
            champion=champion,
            transactions=tuple(self.transactions),
        )

    def playoffs(
        self,
        seeded: Sequence[str],
        play: Callable[[int, Sequence[str]], None],
        scores: Mapping[int, Mapping[str, float]],
    ) -> tuple[tuple[PlayoffRound, ...], str]:
        k = len(seeded)
        size = 1 << (k - 1).bit_length()
        # A seed beyond k is a bye slot; the top size/2 seeds are always present (k > size/2).
        slots: list[int | None] = [s if s <= k else None for s in _bracket_order(size)]
        out: list[PlayoffRound] = []
        winner_seed = 1
        for rnd, week in enumerate(self.rules.playoff_weeks, start=1):
            pairs = [(slots[i], slots[i + 1]) for i in range(0, len(slots), 2)]
            playing = [
                seeded[s - 1] for a, b in pairs if a is not None and b is not None for s in (a, b)
            ]
            play(week, playing)
            games: list[PlayoffGame] = []
            byes: list[str] = []
            advancing: list[int | None] = []
            for a, b in pairs:
                if a is None or b is None:
                    survivor = a if b is None else b
                    assert survivor is not None
                    byes.append(seeded[survivor - 1])
                    advancing.append(survivor)
                    continue
                hi, lo = min(a, b), max(a, b)
                hi_team, lo_team = seeded[hi - 1], seeded[lo - 1]
                hi_score, lo_score = scores[week][hi_team], scores[week][lo_team]
                # The higher seed wins a tie.
                win = lo if lo_score > hi_score else hi
                winner_seed = win
                advancing.append(win)
                games.append(
                    PlayoffGame(
                        week=week,
                        round=rnd,
                        high_seed=hi,
                        low_seed=lo,
                        high_team=hi_team,
                        low_team=lo_team,
                        high_score=hi_score,
                        low_score=lo_score,
                        winner=seeded[win - 1],
                    )
                )
            out.append(PlayoffRound(week, tuple(games), tuple(byes)))
            slots = advancing
        return tuple(out), seeded[winner_seed - 1]


def simulate_season(
    rules: LeagueRules,
    rosters: Mapping[str, Sequence[Player]],
    draft_order: Sequence[str],
    pool: Sequence[Player],
    data: WeekData,
    policies: Mapping[str, TeamPolicy],
    seed: int,
) -> SeasonResult:
    """Run one season. Raises ValueError on an invalid league; see the module docstring."""
    _validate(rules, rosters, draft_order, pool, policies)
    return _Season(rules, rosters, draft_order, pool, data, policies, seed).run()
