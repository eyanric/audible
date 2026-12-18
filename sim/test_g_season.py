"""GATES for sim/season.py: the season engine. Tiny hand-built leagues, hand-written expectations.

Every league here has 3-slot lineups (QB, RB, FLEX = RB/WR) and a one-player bench, so a roster
is four players. Where a gate needs standings, the teams are built so the standings order does
NOT depend on the seeded schedule: team strengths are totally ordered and each team's points
are the same every week, so a stronger team beats every weaker one wherever the schedule puts
it, and ties in wins are broken by points for, which follow the same order.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import fields, replace
from types import MappingProxyType

import pytest

from .season import (
    LeagueRules,
    LeagueView,
    Player,
    SeasonResult,
    Transaction,
    WaiverOrder,
    simulate_season,
)

SLOTS = ("QB", "RB", "FLEX")
ELIGIBILITY = {"QB": ("QB",), "RB": ("RB",), "FLEX": ("RB", "WR")}
TEAMS4 = ("A", "B", "C", "D")

Spec = float | None | Mapping[int, float | None]


def _at(spec: Spec, week: int) -> float | None:
    if isinstance(spec, Mapping):
        return spec.get(week)
    return spec


class FixedData:
    """Weekly points and projections from tables; projection falls back to the points table."""

    def __init__(self, pts: Mapping[str, Spec], proj: Mapping[str, Spec] | None = None) -> None:
        self._pts = pts
        self._proj = proj or {}

    def points(self, player_id: str, week: int) -> float | None:
        return _at(self._pts[player_id], week)

    def projection(self, player_id: str, week: int) -> float | None:
        spec = self._proj[player_id] if player_id in self._proj else self._pts[player_id]
        return _at(spec, week)


class Scripted:
    """Fixed wish lists by week; remembers every view it was handed."""

    def __init__(
        self,
        claims: Mapping[int, list[tuple[str, str]]] | None = None,
        moves: Mapping[int, list[tuple[str, str]]] | None = None,
    ) -> None:
        self._claims = claims or {}
        self._moves = moves or {}
        self.views: list[LeagueView] = []

    def claims(self, state: LeagueView, week: int) -> list[tuple[str, str]]:
        self.views.append(state)
        return list(self._claims.get(week, []))

    def free_agent_moves(self, state: LeagueView, week: int) -> list[tuple[str, str]]:
        self.views.append(state)
        return list(self._moves.get(week, []))


def make_rules(
    teams: tuple[str, ...] = TEAMS4,
    regular_weeks: int = 3,
    playoff_teams: int = 2,
    playoff_weeks: tuple[int, ...] = (4,),
    waiver_order: WaiverOrder = "inverse_standings",
    bench_size: int = 1,
) -> LeagueRules:
    return LeagueRules(
        teams=teams,
        starting_slots=SLOTS,
        slot_eligibility=ELIGIBILITY,
        bench_size=bench_size,
        regular_weeks=regular_weeks,
        playoff_teams=playoff_teams,
        playoff_weeks=playoff_weeks,
        waiver_order=waiver_order,
    )


class World:
    """Rosters, pool and points for a league whose team T has T_qb, T_rb, T_wr, T_bn."""

    def __init__(
        self,
        strengths: Mapping[str, float],
        free_agents: Mapping[str, tuple[str, float]] | None = None,
    ) -> None:
        self.rosters: dict[str, list[Player]] = {}
        self.pts: dict[str, Spec] = {}
        for team, s in strengths.items():
            self.rosters[team] = [
                Player(f"{team}_qb", "QB"),
                Player(f"{team}_rb", "RB"),
                Player(f"{team}_wr", "WR"),
                Player(f"{team}_bn", "WR"),
            ]
            self.pts.update({f"{team}_qb": s, f"{team}_rb": s, f"{team}_wr": s, f"{team}_bn": 0.0})
        self.free: list[Player] = []
        for pid, (pos, pts) in (free_agents or {}).items():
            self.free.append(Player(pid, pos))
            self.pts[pid] = pts

    @property
    def pool(self) -> list[Player]:
        return [p for r in self.rosters.values() for p in r] + self.free

    def run(
        self,
        rules: LeagueRules,
        policies: Mapping[str, Scripted] | None = None,
        seed: int = 0,
        draft_order: Sequence[str] | None = None,
        proj: Mapping[str, Spec] | None = None,
    ) -> SeasonResult:
        return simulate_season(
            rules,
            self.rosters,
            list(draft_order or rules.teams),
            self.pool,
            FixedData(self.pts, proj),
            policies or {},
            seed,
        )


def _matching(pairs: Sequence[tuple[str, str]]) -> frozenset[frozenset[str]]:
    return frozenset(frozenset(p) for p in pairs)


# ---------------------------------------------------------------------------------------------
# random seasons with deliberately illegal policies (gates 1, 7, 8)
# ---------------------------------------------------------------------------------------------

POSITIONS = ("QB", "RB", "WR", "TE")
RANDOM_REGULAR = 6


class Chaos:
    """Proposes a mix of legal and DELIBERATELY illegal moves."""

    def __init__(self, seed: int, team: str) -> None:
        self.team = team
        self.rng = random.Random(f"chaos:{seed}:{team}")

    def _proposals(self, view: LeagueView) -> list[tuple[str, str]]:
        rng = self.rng
        mine = [p.id for p in view.rosters[self.team]]
        others = [p.id for t, r in view.rosters.items() if t != self.team for p in r]
        fas = [p.id for p in view.free_agents]
        out: list[tuple[str, str]] = [
            (fas[0], rng.choice(mine)),  # every team wants the same free agent
            (rng.choice(others), rng.choice(mine)),  # add a rostered player
            (rng.choice(fas), rng.choice(others)),  # drop another team's player
        ]
        x = rng.choice(fas)
        out.append((x, x))  # add == drop
        a, b = rng.sample(mine, 2)
        out.extend([(rng.choice(fas), a), (a, b)])  # re-add the player just dropped
        out.append((rng.choice(fas), rng.choice(mine)))  # an ordinary move
        return out

    def claims(self, state: LeagueView, week: int) -> list[tuple[str, str]]:
        return self._proposals(state)

    def free_agent_moves(self, state: LeagueView, week: int) -> list[tuple[str, str]]:
        return self._proposals(state)


class RandomSeason:
    def __init__(self, seed: int) -> None:
        rng = random.Random(f"world:{seed}")
        players = [Player(f"p{i:02d}", POSITIONS[i % 4]) for i in range(32)]
        rng.shuffle(players)
        self.seed = seed
        self.rules = make_rules(
            regular_weeks=RANDOM_REGULAR,
            playoff_weeks=(RANDOM_REGULAR + 1,),
            waiver_order="rolling" if seed % 2 else "inverse_standings",
        )
        self.rosters = {t: players[4 * i : 4 * i + 4] for i, t in enumerate(TEAMS4)}
        self.pool = players
        weeks = range(1, RANDOM_REGULAR + 2)
        self.pts: dict[str, Spec] = {}
        self.proj: dict[str, Spec] = {}
        for p in players:
            self.pts[p.id] = {
                w: None if rng.random() < 0.1 else round(rng.uniform(0, 25), 1) for w in weeks
            }
            self.proj[p.id] = {
                w: None if rng.random() < 0.1 else round(rng.uniform(-2, 25), 1) for w in weeks
            }
        self.data = FixedData(self.pts, self.proj)

    def run(self) -> SeasonResult:
        policies = {t: Chaos(self.seed, t) for t in TEAMS4}
        return simulate_season(
            self.rules, self.rosters, list(TEAMS4), self.pool, self.data, policies, self.seed
        )


SEEDS = range(20)


# ---------------------------------------------------------------------------------------------
# (1) determinism
# ---------------------------------------------------------------------------------------------


def test_gate_1_same_inputs_and_seed_give_identical_result() -> None:
    for seed in (0, 1, 7):
        assert RandomSeason(seed).run() == RandomSeason(seed).run()


def test_gate_1_seed_changes_the_season() -> None:
    world = World({"A": 4, "B": 3, "C": 2, "D": 1})
    week_ones = {_matching(world.run(make_rules(), seed=s).matchups[1]) for s in SEEDS}
    assert len(week_ones) > 1


# ---------------------------------------------------------------------------------------------
# (2) every team plays every week; the round robin repeats correctly
# ---------------------------------------------------------------------------------------------


def test_gate_2_four_teams_five_weeks() -> None:
    world = World({"A": 4, "B": 3, "C": 2, "D": 1})
    rules = make_rules(regular_weeks=5, playoff_weeks=(6,))
    for seed in SEEDS:
        m = world.run(rules, seed=seed).matchups
        for week in range(1, 6):
            assert sorted(t for pair in m[week] for t in pair) == list(TEAMS4)
        first_three = [_matching(m[w]) for w in (1, 2, 3)]
        assert len(set(first_three)) == 3  # all three perfect matchings, each once
        assert _matching(m[4]) == first_three[0]
        assert _matching(m[5]) == first_three[1]


def test_gate_2_six_teams_seven_weeks() -> None:
    teams = ("A", "B", "C", "D", "E", "F")
    world = World({t: float(i) for i, t in enumerate(teams)})
    rules = make_rules(teams=teams, regular_weeks=7, playoff_teams=4, playoff_weeks=(8, 9))
    for seed in (0, 1, 2):
        m = world.run(rules, seed=seed).matchups
        for week in range(1, 8):
            assert sorted(t for pair in m[week] for t in pair) == list(teams)
        for team in teams:
            opponents = [
                next(o for a, b in m[w] for o in (a, b) if team in (a, b) and o != team)
                for w in range(1, 6)
            ]
            assert sorted(opponents) == sorted(set(teams) - {team})
        assert _matching(m[6]) == _matching(m[1])
        assert _matching(m[7]) == _matching(m[2])


# ---------------------------------------------------------------------------------------------
# (3) lineups pick by projection, never by points; FLEX eligibility is respected
# ---------------------------------------------------------------------------------------------


def _lineup_world() -> World:
    world = World({"A": 0.0, "B": 0.0, "C": 0.0, "D": 0.0})
    world.rosters["A"] = [
        Player("A_qb", "QB"),
        Player("A_rb1", "RB"),
        Player("A_rb2", "RB"),
        Player("A_wr", "WR"),
    ]
    world.rosters["B"] = [
        Player("B_qb1", "QB"),
        Player("B_qb2", "QB"),
        Player("B_te", "TE"),
        Player("B_wr", "WR"),
    ]
    world.rosters["C"] = [
        Player("C_qb1", "QB"),
        Player("C_qb2", "QB"),
        Player("C_rb", "RB"),
        Player("C_wr", "WR"),
    ]
    world.rosters["D"] = [
        Player("D_qb", "QB"),
        Player("D_rb", "RB"),
        Player("D_wr", "WR"),
        Player("D_te", "TE"),
    ]
    world.pts = {
        # A: rb1 is projected highest and scores 0; wr scores 40 but is projected lowest
        "A_qb": 18.0, "A_rb1": 0.0, "A_rb2": 5.0, "A_wr": 40.0,
        # B: a QB and a TE project high but have no slot they may fill
        "B_qb1": 22.0, "B_qb2": 99.0, "B_te": 50.0, "B_wr": 7.0,
        # C: the QB who scores 50 has no projection, so cannot start
        "C_qb1": 50.0, "C_qb2": 3.0, "C_rb": 4.0, "C_wr": 6.0,
        # D: no TE slot; the WR projects negative, so FLEX stays empty; rb is on bye in week 1
        "D_qb": 10.0, "D_rb": {1: None, 2: 8.0, 3: 8.0, 4: 8.0}, "D_wr": 10.0, "D_te": 9.0,
    }  # fmt: skip
    return world


LINEUP_PROJ: dict[str, Spec] = {
    "A_qb": 20.0, "A_rb1": 20.0, "A_rb2": 15.0, "A_wr": 8.0,
    "B_qb1": 30.0, "B_qb2": 25.0, "B_te": 40.0, "B_wr": 10.0,
    "C_qb1": None, "C_qb2": 5.0, "C_rb": 4.0, "C_wr": 6.0,
    "D_qb": 12.0, "D_rb": 9.0, "D_wr": -3.0, "D_te": 6.0,
}  # fmt: skip


def test_gate_3_lineup_follows_projection_not_points() -> None:
    result = _lineup_world().run(make_rules(), proj=LINEUP_PROJ)
    # A: rb1 (proj 20, scored 0) starts at RB and rb2 at FLEX; the 40-point WR sits.
    assert result.lineups[1]["A"] == ("A_qb", "A_rb1", "A_rb2")
    assert result.scores[1]["A"] == 18.0 + 0.0 + 5.0


def test_gate_3_flex_eligibility_and_unstartable_players() -> None:
    result = _lineup_world().run(make_rules(), proj=LINEUP_PROJ)
    # B: the 25-projected QB2 and the 40-projected TE have no legal slot; a WR cannot fill RB.
    assert result.lineups[1]["B"] == ("B_qb1", None, "B_wr")
    assert result.scores[1]["B"] == 22.0 + 0.0 + 7.0
    # C: a player with no projection never starts, whatever he scored.
    assert result.lineups[1]["C"] == ("C_qb2", "C_rb", "C_wr")
    assert result.scores[1]["C"] == 3.0 + 4.0 + 6.0


# ---------------------------------------------------------------------------------------------
# (4) an empty slot scores 0; a bye scores 0
# ---------------------------------------------------------------------------------------------


def test_gate_4_empty_slot_and_bye_score_zero() -> None:
    result = _lineup_world().run(make_rules(), proj=LINEUP_PROJ)
    # D week 1: rb on bye (projection 9 but points None -> 0); wr projects -3 so FLEX is
    # left empty rather than started; the TE has no slot.
    assert result.lineups[1]["D"] == ("D_qb", "D_rb", None)
    assert result.scores[1]["D"] == 10.0
    assert result.lineups[2]["D"] == ("D_qb", "D_rb", None)
    assert result.scores[2]["D"] == 10.0 + 8.0


# ---------------------------------------------------------------------------------------------
# (5) inverse_standings: two teams claim the same player; the worse team gets him
# ---------------------------------------------------------------------------------------------

# After week 1 the standings (best first) depend on which perfect matching week 1 played;
# worked by hand with strengths A=4 > B=3 > C=2 > D=1 and per-team scores 12/9/6/3:
#   {AB, CD}: A and C win; A(12) > C(6) > B(9 loses) ... wins first: A, C, then B(9) > D(3)
#             -> A, C, B, D, so worst first D, B, C, A
#   {AC, BD}: A, B win -> A(12) > B(9), then C(6) > D(3) -> A, B, C, D, worst first D, C, B, A
#   {AD, BC}: A, B win -> same standings, worst first D, C, B, A
# B and C both claim fa_x after week 1, so the worse of the two gets him.
_M1 = _matching([("A", "B"), ("C", "D")])
_WEEK1_FA_X_WINNER = {
    _M1: "B",
    _matching([("A", "C"), ("B", "D")]): "C",
    _matching([("A", "D"), ("B", "C")]): "C",
}


def test_gate_5_inverse_standings_worst_team_wins_the_claim() -> None:
    for seed in SEEDS:
        world = World(
            {"A": 4, "B": 3, "C": 2, "D": 1},
            {"fa_x": ("WR", 1.0), "fa_star": ("WR", 20.0)},
        )
        policies = {
            "A": Scripted(claims={2: [("fa_star", "A_bn")]}),
            "B": Scripted(claims={1: [("fa_x", "B_bn")]}),
            "C": Scripted(claims={1: [("fa_x", "C_bn")]}),
            "D": Scripted(claims={2: [("fa_star", "D_bn")]}),
        }
        result = world.run(make_rules(), policies, seed=seed, proj={"fa_x": 0.5})

        winner = _WEEK1_FA_X_WINNER[_matching(result.matchups[1])]
        loser = "C" if winner == "B" else "B"
        assert result.transactions[0] == Transaction(1, "waiver", winner, "fa_x", f"{winner}_bn")
        assert all(t.team != loser for t in result.transactions if t.week == 1)

        # After week 2, by hand: whichever two matchings were played, the standings are
        # A, B, C, D (the stronger team wins; a tie in wins goes to points for, which follow
        # strength), so worst first is D, C, B, A.
        assert result.waiver_orders[2] == ("D", "C", "B", "A")
        week2 = [t for t in result.transactions if t.week == 2]
        assert week2 == [Transaction(2, "waiver", "D", "fa_star", "D_bn")]
        # D's week-3 lineup picks him up at FLEX: qb 1 + rb 1 + 20.
        assert result.lineups[3]["D"] == ("D_qb", "D_rb", "fa_star")
        assert result.scores[3]["D"] == 22.0
        assert result.scores[3]["A"] == 12.0


# ---------------------------------------------------------------------------------------------
# (6) rolling order: the winner moves to the end, at most one claim per pass
# ---------------------------------------------------------------------------------------------


def test_gate_6_rolling_order_moves_winner_to_end() -> None:
    world = World(
        {"A": 4, "B": 3, "C": 2, "D": 1},
        {"fa1": ("WR", 0.0), "fa2": ("WR", 0.0), "fa3": ("WR", 0.0)},
    )
    policies = {
        "A": Scripted(claims={2: [("fa3", "A_bn")]}),
        "B": Scripted(claims={1: [("fa2", "B_bn")]}),
        "D": Scripted(claims={1: [("fa1", "D_bn")], 2: [("fa3", "fa1")]}),
    }
    rules = make_rules(regular_weeks=4, playoff_weeks=(5,), waiver_order="rolling")
    result = world.run(rules, policies, draft_order=["A", "B", "C", "D"])
    # reverse draft order to start; D claims and goes to the end, then B does
    assert result.waiver_orders[1] == ("D", "C", "B", "A")
    assert [(t.week, t.team, t.add) for t in result.transactions] == [
        (1, "D", "fa1"),
        (1, "B", "fa2"),
        (2, "A", "fa3"),  # A is ahead of D in week 2 and wins fa3; D's wish is then illegal
    ]
    assert result.waiver_orders[2] == ("C", "A", "D", "B")
    assert result.waiver_orders[3] == ("C", "D", "B", "A")


def test_gate_6_one_successful_claim_per_pass() -> None:
    world = World(
        {"A": 4, "B": 3, "C": 2, "D": 1},
        {f"fa{i}": ("WR", 0.0) for i in (1, 2, 3, 4)},
    )
    policies = {
        "D": Scripted(claims={1: [("fa1", "D_bn"), ("fa2", "D_wr")]}),
        "C": Scripted(claims={1: [("fa2", "C_bn")]}),
        "A": Scripted(claims={1: [("fa3", "A_bn"), ("fa4", "A_wr")]}),
    }
    rules = make_rules(waiver_order="rolling")
    result = world.run(rules, policies, draft_order=["A", "B", "C", "D"])
    # order D, C, B, A. Pass 1: D fa1, C fa2, A fa3. Pass 2: D has nothing left to take
    # (fa2 is gone, so he must NOT have taken it in pass 1), A takes fa4. Pass 3: nothing.
    assert [(t.team, t.add) for t in result.transactions if t.week == 1] == [
        ("D", "fa1"),
        ("C", "fa2"),
        ("A", "fa3"),
        ("A", "fa4"),
    ]


# ---------------------------------------------------------------------------------------------
# (7) no player on two rosters, constant sizes, illegal moves refused
# ---------------------------------------------------------------------------------------------


def test_gate_7_rosters_stay_legal_under_illegal_proposals() -> None:
    total_moves = 0
    for seed in SEEDS:
        season = RandomSeason(seed)
        result = season.run()
        pool_ids = {p.id for p in season.pool}
        for week, rosters in result.rosters.items():
            ids = [pid for r in rosters.values() for pid in r]
            assert len(ids) == len(set(ids)), f"seed {seed} week {week}: duplicate player"
            assert set(ids) <= pool_ids
            assert all(len(r) == 4 for r in rosters.values())

        # replay the log from the opening rosters: every logged move must have been legal
        owner = {p.id: t for t, r in season.rosters.items() for p in r}
        dropped: dict[int, set[str]] = {}
        for tx in result.transactions:
            assert 1 <= tx.week < RANDOM_REGULAR  # no waivers after the last regular week
            assert tx.add in pool_ids and owner.get(tx.add) is None
            assert owner.get(tx.drop) == tx.team
            assert tx.add != tx.drop
            assert tx.add not in dropped.setdefault(tx.week, set())
            dropped[tx.week].add(tx.drop)
            del owner[tx.drop]
            owner[tx.add] = tx.team
            total_moves += 1
        final = {pid: t for t, r in result.rosters[RANDOM_REGULAR + 1].items() for pid in r}
        assert final == owner
    assert total_moves > 100  # the proposals are not all being refused


# ---------------------------------------------------------------------------------------------
# (8) season points for equals the sum of weekly starters
# ---------------------------------------------------------------------------------------------


def test_gate_8_points_for_is_the_sum_of_weekly_starters() -> None:
    for seed in SEEDS:
        season = RandomSeason(seed)
        result = season.run()
        for team in TEAMS4:
            weekly = [
                sum((season.data.points(pid, w) or 0.0) for pid in result.lineups[w][team] if pid)
                for w in range(1, RANDOM_REGULAR + 1)
            ]
            assert [result.scores[w][team] for w in range(1, RANDOM_REGULAR + 1)] == pytest.approx(
                weekly
            )
            row = next(r for r in result.standings if r.team == team)
            assert row.points_for == pytest.approx(sum(weekly))
            assert row.wins + row.losses + row.ties == RANDOM_REGULAR
        assert sum(r.points_for for r in result.standings) == pytest.approx(
            sum(r.points_against for r in result.standings)
        )
        assert sum(r.wins for r in result.standings) == sum(r.losses for r in result.standings)


def test_gate_8_tied_matchups_are_half_wins_and_ties_break_by_a_fixed_key() -> None:
    world = World({"A": 5, "B": 5, "C": 5, "D": 5})
    orders = set()
    for seed in SEEDS:
        result = world.run(make_rules(), seed=seed)
        assert all(r.ties == 3 and r.wins == 0 and r.losses == 0 for r in result.standings)
        again = world.run(make_rules(), seed=seed)
        assert [r.team for r in result.standings] == [r.team for r in again.standings]
        orders.add(tuple(r.team for r in result.standings))
    assert len(orders) > 1  # the key comes from the seed


# ---------------------------------------------------------------------------------------------
# (9) a player dropped in week w is not addable until week w+1's waivers
# ---------------------------------------------------------------------------------------------


def test_gate_9_dropped_player_is_locked_out_for_the_rest_of_the_week() -> None:
    for seed in SEEDS:
        world = World(
            {"A": 4, "B": 3, "C": 2, "D": 1},
            {f"fa{i}": ("WR", 0.0) for i in (1, 2, 3, 4)},
        )
        policies = {
            # A drops A_bn on waivers; B wants it in waivers either before or after A's claim
            "A": Scripted(claims={1: [("fa1", "A_bn")]}),
            "B": Scripted(claims={1: [("A_bn", "B_bn")], 2: [("A_bn", "B_bn")]}),
            # C wants A_bn and D_bn in the free-agent phase; D drops D_bn there, then tries
            # to take it straight back
            "C": Scripted(moves={1: [("A_bn", "C_bn"), ("D_bn", "C_bn")]}),
            "D": Scripted(moves={1: [("fa2", "D_bn"), ("D_bn", "D_wr")]}),
        }
        result = world.run(make_rules(regular_weeks=3), policies, seed=seed)
        week1 = [(t.phase, t.team, t.add, t.drop) for t in result.transactions if t.week == 1]
        assert sorted(week1) == [
            ("free_agent", "D", "fa2", "D_bn"),
            ("waiver", "A", "fa1", "A_bn"),
        ]
        # both dropped players are free agents, on nobody's roster, for week 2's lineups
        week2_ids = {pid for r in result.rosters[2].values() for pid in r}
        assert "A_bn" not in week2_ids and "D_bn" not in week2_ids
        # next week's waivers may take him
        assert [(t.week, t.team, t.add) for t in result.transactions if t.week == 2] == [
            (2, "B", "A_bn")
        ]
        assert "A_bn" in result.rosters[3]["B"] and "B_bn" not in result.rosters[3]["B"]


# ---------------------------------------------------------------------------------------------
# (10) playoffs
# ---------------------------------------------------------------------------------------------


def _playoff_world(n: int, weeks: Mapping[int, Mapping[str, float]]) -> World:
    """Teams T1..Tn, T1 strongest; all of a team's points come from its QB."""
    world = World({f"T{i}": 0.0 for i in range(1, n + 1)})
    for i in range(1, n + 1):
        qb: dict[int, float | None] = {w: 100.0 - 10 * i for w in range(1, 10)}
        for week, by_team in weeks.items():
            if f"T{i}" in by_team:
                qb[week] = by_team[f"T{i}"]
        world.pts[f"T{i}_qb"] = qb
    return world


def test_gate_10_six_team_bracket_over_three_weeks() -> None:
    teams = tuple(f"T{i}" for i in range(1, 7))
    world = _playoff_world(
        6,
        {
            6: {"T3": 45.0, "T6": 50.0, "T4": 60.0, "T5": 30.0},
            7: {"T1": 70.0, "T4": 80.0, "T2": 65.0, "T6": 64.0},
            8: {"T2": 54.0, "T4": 55.0},
        },
    )
    rules = make_rules(teams=teams, regular_weeks=5, playoff_teams=6, playoff_weeks=(6, 7, 8))
    for seed in (0, 1, 2):
        result = world.run(rules, seed=seed)
        # a five-week round robin: T_i beats every weaker team, so seeds are T1..T6
        assert [r.team for r in result.standings] == list(teams)
        r1, r2, r3 = result.playoffs
        assert (r1.week, r2.week, r3.week) == (6, 7, 8)
        assert r1.byes == ("T1", "T2")
        assert sorted((g.high_seed, g.low_seed) for g in r1.games) == [(3, 6), (4, 5)]
        assert sorted(result.scores[6]) == ["T3", "T4", "T5", "T6"]  # byes do not play
        assert sorted(g.winner for g in r1.games) == ["T4", "T6"]
        assert r2.byes == ()
        assert sorted((g.high_seed, g.low_seed) for g in r2.games) == [(1, 4), (2, 6)]
        assert sorted(g.winner for g in r2.games) == ["T2", "T4"]
        (final,) = r3.games
        assert (final.high_seed, final.low_seed) == (2, 4)
        assert (final.high_score, final.low_score) == (54.0, 55.0)
        assert final.winner == "T4"
        assert result.champion == "T4"


def test_gate_10_four_team_bracket_over_two_weeks_and_tie_goes_to_higher_seed() -> None:
    teams = tuple(f"T{i}" for i in range(1, 5))
    world = _playoff_world(
        4,
        {
            4: {"T1": 50.0, "T4": 50.0, "T2": 60.0, "T3": 70.0},  # T1 v T4 tied
            5: {"T1": 70.0, "T3": 80.0},
        },
    )
    rules = make_rules(teams=teams, regular_weeks=3, playoff_teams=4, playoff_weeks=(4, 5))
    result = world.run(rules)
    r1, r2 = result.playoffs
    assert r1.byes == ()
    assert sorted((g.high_seed, g.low_seed, g.winner) for g in r1.games) == [
        (1, 4, "T1"),  # tie: the higher seed advances
        (2, 3, "T3"),
    ]
    (final,) = r2.games
    assert (final.high_seed, final.low_seed, final.winner) == (1, 3, "T3")
    assert result.champion == "T3"


def test_gate_10_tied_final_goes_to_the_higher_seed() -> None:
    world = _playoff_world(4, {4: {"T1": 40.0, "T2": 40.0}})
    result = world.run(
        make_rules(
            teams=("T1", "T2", "T3", "T4"), regular_weeks=3, playoff_teams=2, playoff_weeks=(4,)
        )
    )
    assert result.champion == "T1"


# ---------------------------------------------------------------------------------------------
# validation and policy isolation
# ---------------------------------------------------------------------------------------------


def test_validation_raises_value_error() -> None:
    world = World({"A": 4, "B": 3, "C": 2, "D": 1})
    good = make_rules()

    def run(
        rules: LeagueRules = good,
        rosters: Mapping[str, list[Player]] | None = None,
        pool: list[Player] | None = None,
    ) -> None:
        simulate_season(
            rules, rosters or world.rosters, list(rules.teams), pool or world.pool,
            FixedData(world.pts), {}, 0,
        )  # fmt: skip

    run()
    with pytest.raises(ValueError, match="even"):
        odd = World({"A": 4, "B": 3, "C": 2})
        simulate_season(
            make_rules(teams=("A", "B", "C")), odd.rosters, ["A", "B", "C"], odd.pool,
            FixedData(odd.pts), {}, 0,
        )  # fmt: skip
    with pytest.raises(ValueError, match="expected 4"):
        short = {**world.rosters, "A": world.rosters["A"][:3]}
        run(rosters=short)
    with pytest.raises(ValueError, match="not in the pool"):
        run(pool=[p for p in world.pool if p.id != "A_bn"])
    with pytest.raises(ValueError, match="playoff weeks"):
        run(replace(good, playoff_weeks=(4, 5)))
    with pytest.raises(ValueError, match="playoff weeks"):
        run(replace(good, playoff_teams=4, playoff_weeks=(4,)))


def test_policy_view_is_a_frozen_snapshot_that_hides_the_future_and_the_scores() -> None:
    world = World({"A": 4, "B": 3, "C": 2, "D": 1}, {"fa1": ("WR", 0.0)})
    spy = Scripted()
    world.run(make_rules(regular_weeks=3), {"A": spy})
    assert len(spy.views) == 4  # claims + free-agent moves, after weeks 1 and 2
    view = spy.views[0]
    assert {f.name for f in fields(LeagueView)} == {
        "week", "rules", "rosters", "standings", "waiver_order", "free_agents", "projection",
    }  # fmt: skip
    assert isinstance(view.rosters, MappingProxyType)
    with pytest.raises(TypeError):
        view.rosters["A"] = ()  # type: ignore[index]
    with pytest.raises(AttributeError):
        view.week = 9  # type: ignore[misc]
    assert view.week == 1
    with pytest.raises(ValueError):
        view.projection("A_qb", 1)  # week 1 is already scored
    assert view.projection("A_qb", 2) == 4.0
    # inverse_standings: the waiver order is the standings, worst first
    assert view.waiver_order == tuple(reversed([r.team for r in view.standings]))
    assert [p.id for p in view.free_agents] == ["fa1"]
