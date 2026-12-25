"""Regression guard for P1.1: D/ST and K were vastly overvalued on the value board.

The defect was never in the D/ST and K numbers, which is why clamping them would have
been the wrong fix. Replacement level was computed as "best non-starter", which is the
waiver wire only in a league with no bench. League B drafts 16 rounds against 9 starting
slots, so 56 of its 128 picks are bench players who are NOT on the wire. Counting them
put the RB baseline at RB17 and the WR baseline at WR25 -- 30-50 points too generous --
while leaving D/ST and K correct at 9, because nobody rosters a backup D/ST. The board
then ranked the top D/ST 33rd overall and named D/ST and K its eleven biggest targets.

These run against `espn_board_projections.json`: the real top-80-per-position projection
curve captured from the League B board, so the shape being asserted is the shape that
actually shipped, not an invented one.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from audible.config import LeagueConfig
from audible.models import PlayerProjection
from audible.value import assign_starters, compute_vorp, replacement_levels, rostered_counts

FIXTURES = Path(__file__).resolve().parent / "fixtures"

SPECIALIST = ("DEF", "K")


@pytest.fixture(scope="module")
def board_projections() -> list[PlayerProjection]:
    rows = json.loads((FIXTURES / "espn_board_projections.json").read_text())
    return [
        PlayerProjection(
            player_id=r["player_id"], name=r["name"], primary_position=r["position"],
            eligible_positions=frozenset({r["position"]}), team=None, points=r["points"],
        )
        for r in rows
    ]


def _vorp_by_id(players: list[PlayerProjection], config: LeagueConfig) -> dict[str, float]:
    entries, _ = compute_vorp(players, config)
    return {e.projection.player_id: e.vorp for e in entries}


def _nth_at(players: list[PlayerProjection], position: str, n: int) -> PlayerProjection:
    ranked = sorted(
        (p for p in players if p.primary_position == position),
        key=lambda p: (-p.points, p.player_id),
    )
    return ranked[n - 1]


def test_specialist_vorp_never_beats_a_mid_tier_starter(
    espn_config: LeagueConfig, board_projections: list[PlayerProjection]
) -> None:
    """No D/ST or K may be worth more than the 24th RB or the 24th WR.

    This is the bug stated as an invariant. RB24 and WR24 are ordinary starters -- a
    weekly RB2/WR2 in an 8-team league -- and a position that puts exactly one flat,
    streamable body in one lineup slot cannot outrank them. Nothing here is a clamp: the
    engine is free to price D/ST however it likes, it just has to lose this comparison.
    """
    vorp = _vorp_by_id(board_projections, espn_config)
    floor = min(
        vorp[_nth_at(board_projections, "RB", 24).player_id],
        vorp[_nth_at(board_projections, "WR", 24).player_id],
    )
    worst = max(
        (p for p in board_projections if p.primary_position in SPECIALIST),
        key=lambda p: vorp[p.player_id],
    )
    assert vorp[worst.player_id] < floor, (
        f"{worst.name} ({worst.primary_position}) VORP {vorp[worst.player_id]:.1f} "
        f">= mid-tier starter floor {floor:.1f} -- D/ST and K are inflated again"
    )


def test_no_specialist_in_the_first_eight_rounds(
    espn_config: LeagueConfig, board_projections: list[PlayerProjection]
) -> None:
    """A D/ST or K inside the first 8 rounds of picks is indefensible at any scoring."""
    entries, _ = compute_vorp(board_projections, espn_config)
    early = espn_config.num_teams * 8
    offenders = [
        (i, e.projection.name, e.projection.primary_position)
        for i, e in enumerate(entries[:early], 1)
        if e.projection.primary_position in SPECIALIST
    ]
    assert not offenders, f"D/ST or K inside the first {early} picks: {offenders}"


def test_the_bench_is_what_holds_the_invariant_up(
    espn_config: LeagueConfig, board_projections: list[PlayerProjection]
) -> None:
    """Pin the MECHANISM, so nobody can restore the bug by zeroing the config field.

    With the bench priced out, the same engine over the same players puts a D/ST above
    the mid-tier floor again. That is the defect, reproduced on demand.
    """
    broken = espn_config.model_copy(update={"replacement_bench_slots": 0})
    vorp = _vorp_by_id(board_projections, broken)
    floor = min(
        vorp[_nth_at(board_projections, "RB", 24).player_id],
        vorp[_nth_at(board_projections, "WR", 24).player_id],
    )
    best_specialist = max(
        vorp[p.player_id] for p in board_projections if p.primary_position in SPECIALIST
    )
    assert best_specialist > floor


def test_replacement_lands_where_the_market_drafts(
    espn_config: LeagueConfig, board_projections: list[PlayerProjection]
) -> None:
    """Baselines must sit at the waiver line, not the starter line.

    Anchors are the market's own first 128 picks (43 RB / 53 WR / 16 QB / 16 TE, no D/ST
    or K), which is the only ground truth for how many of each position get drafted.
    D/ST and K stay pinned at the starting-slot count in a way nothing else does.
    """
    levels = replacement_levels(board_projections, espn_config)
    teams = espn_config.num_teams

    for position in SPECIALIST:
        assert levels[position].rostered == teams
        assert levels[position].starters_used == teams

    assert levels["RB"].rostered == 35
    assert levels["WR"].rostered == 52
    assert levels["TE"].rostered == 17
    # Every position a team can start two or more of must clear its own starting demand.
    for position in ("RB", "WR", "TE"):
        assert levels[position].rostered > levels[position].starters_used

    drafted = sum(lvl.rostered for lvl in levels.values())
    rounds = len(espn_config.starting_slots) + espn_config.replacement_bench_slots
    assert drafted == teams * rounds


def test_bench_slots_default_to_off(mini_config: LeagueConfig) -> None:
    """A config that says nothing gets the old starters-only baseline, unchanged."""
    assert mini_config.replacement_bench_slots == 0


# --- Odd roster shapes: the bench share must never go negative (board-numbers review F1) ---
#
# `rostered_counts` rounds every position's bench share and lets the LAST one absorb what is
# left. With four or more bench-holding positions of near-equal starter demand the rounded
# shares overshoot the bench, the last share goes negative, and `rostered` drops below the
# starters: the board then makes a starter the replacement player, or (at_pos[-1] / an empty
# position) takes the worst player as the baseline or raises IndexError. No league file
# reaches this today; the next league file might.

_OFFENCE_SLOTS = {
    "QB": ["QB"], "RB": ["RB"], "WR": ["WR"], "TE": ["TE"],
    "FLEX": ["RB", "WR", "TE"], "SUPER_FLEX": ["QB", "RB", "WR", "TE"],
}


def _shape(
    teams: int, slots: tuple[str, ...], bench: int, eligibility: dict[str, list[str]] | None = None
) -> LeagueConfig:
    return LeagueConfig.model_validate(
        {
            "key": "shape", "name": "shape", "platform": "sleeper", "league_id": "0",
            "season": 2026, "num_teams": teams, "starting_slots": list(slots),
            "slot_eligibility": {
                s: (eligibility or _OFFENCE_SLOTS)[s] for s in dict.fromkeys(slots)
            },
            "scoring": {"rec": 1.0}, "replacement_bench_slots": bench,
        }
    )


def _pool(positions: tuple[str, ...], depth: int = 12) -> list[PlayerProjection]:
    return [
        PlayerProjection(
            player_id=f"{pos}{i:02d}", name=f"{pos}{i:02d}", primary_position=pos,
            eligible_positions=frozenset({pos}), team=None, points=float(100 - i * 5 - d),
        )
        for d, pos in enumerate(positions)
        for i in range(depth)
    ]


_FOUR_POSITION_SLOTS = ("QB", "RB", "WR", "TE", "SUPER_FLEX", "FLEX", "FLEX")


def test_a_starter_is_never_the_replacement_when_the_bench_shares_would_overshoot() -> None:
    """The review's reproduction A: 1 team, 2 bench rounds, QB/RB/WR/TE all near-equal.

    Old shares: QB +1, RB +1, WR +1, TE -1 -> TE rostered 0 while a TE starts, so the best
    TE (in a starting slot) was the replacement and priced at VORP 0.0.
    """
    config = _shape(1, _FOUR_POSITION_SLOTS, 2)
    players = _pool(("QB", "RB", "WR", "TE"))
    entries, levels = compute_vorp(players, config)
    for level in levels.values():
        assert level.rostered >= level.starters_used
    best_te = next(e for e in entries if e.projection.primary_position == "TE")
    assert best_te.is_starter and best_te.vorp > 0
    # Largest remainder: bench 2 over starters QB2/RB2/WR2/TE1 -> 4/7,4/7,4/7,2/7 of a unit
    # each; the two spare units go to the largest fractions, the QB/RB/WR tie broken by name.
    assert {k: v.rostered for k, v in levels.items()} == {"QB": 3, "RB": 3, "TE": 1, "WR": 2}


def test_an_empty_position_with_a_negative_share_does_not_crash_the_board() -> None:
    """The review's reproduction C: same shape with no TE on the board at all -> IndexError."""
    config = _shape(1, _FOUR_POSITION_SLOTS, 2)
    players = _pool(("QB", "RB", "WR"))
    entries, levels = compute_vorp(players, config)
    assert len(entries) == len(players)
    assert levels["TE"].rostered >= 0 and levels["TE"].points == 0.0


def _old_rostered_counts(
    players: list[PlayerProjection], config: LeagueConfig, starters: set[str]
) -> tuple[dict[str, int], int]:
    """Today's rule, kept here as the reference: (counts, last share). Not the code under test."""
    counts = {
        pos: sum(1 for p in players if p.primary_position == pos and p.player_id in starters)
        for pos in config.positions
    }
    bench = config.num_teams * config.replacement_bench_slots
    if bench <= 0:
        return counts, 0
    depth = sorted(
        (
            pos for pos in counts
            if sum(pos in config.slot_eligibility[s] for s in config.starting_slots) >= 2
        ),
        key=lambda pos: (-counts[pos], pos),
    )
    demand = sum(counts[pos] for pos in depth)
    if not demand:
        return counts, 0
    placed, share = 0, 0
    for i, pos in enumerate(depth):
        share = bench - placed if i == len(depth) - 1 else round(bench * counts[pos] / demand)
        counts[pos] += share
        placed += share
    return counts, share


def _random_shape(rng: random.Random) -> tuple[LeagueConfig, list[PlayerProjection]]:
    eligibility = {
        "QB": ["QB"], "RB": ["RB"], "WR": ["WR"], "TE": ["TE"], "K": ["K"], "DEF": ["DEF"],
        "FLEX": ["RB", "WR", "TE"], "SUPER_FLEX": ["QB", "RB", "WR", "TE"],
        "IDP_FLEX": ["DL", "LB", "DB"], "DL": ["DL"], "LB": ["LB"], "DB": ["DB"],
    }
    slots: list[str] = []
    for slot, most in (
        ("QB", 2), ("RB", 3), ("WR", 3), ("TE", 2), ("FLEX", 3), ("SUPER_FLEX", 2), ("K", 1),
        ("DEF", 1), ("IDP_FLEX", 3), ("DL", 2), ("LB", 2), ("DB", 1),
    ):
        slots += [slot] * rng.randint(0, most)
    slots = slots or ["QB"]
    config = _shape(rng.randint(1, 4), tuple(slots), rng.randint(0, 4), eligibility)
    players: list[PlayerProjection] = []
    for pos in sorted(config.positions):
        for i in range(rng.randint(0, 14)):
            eligible = {pos}
            if pos in ("DL", "LB") and rng.random() < 0.4:
                eligible |= {"DL", "LB"} & config.positions
            players.append(
                PlayerProjection(
                    player_id=f"{pos}{i:02d}", name=pos, primary_position=pos,
                    eligible_positions=frozenset(eligible), team=None,
                    points=rng.choice([float(rng.randint(-5, 40)), rng.randint(0, 8) * 5.0, 0.0,
                                       rng.random() * 300]),
                )
            )
    return config, players


def test_bench_shares_hold_for_random_league_shapes() -> None:
    negative_before = unchanged = 0
    for seed in range(2500):
        config, players = _random_shape(random.Random(seed))
        starters = assign_starters(players, config)
        counts = rostered_counts(players, config, starters)  # must not raise
        base = {
            pos: sum(1 for p in players if p.primary_position == pos and p.player_id in starters)
            for pos in config.positions
        }
        shares = {pos: counts[pos] - base[pos] for pos in base}
        bench = config.num_teams * config.replacement_bench_slots
        depth = [
            pos for pos in base
            if sum(pos in config.slot_eligibility[s] for s in config.starting_slots) >= 2
        ]
        assert all(share >= 0 for share in shares.values()), seed
        # The bench is spent exactly where it is handed out at all; elsewhere nothing moves.
        if bench > 0 and sum(base[pos] for pos in depth) > 0:
            assert sum(shares.values()) == bench, seed
            assert all(shares[pos] == 0 for pos in base if pos not in depth), seed
        else:
            assert sum(shares.values()) == 0, seed

        old, last_share = _old_rostered_counts(players, config, starters)
        if last_share >= 0:
            assert counts == old, seed
            unchanged += 1
        else:
            negative_before += 1

        if players:
            entries, levels = compute_vorp(players, config)  # must not raise
            assert len(entries) == len(players)
            for pos, level in levels.items():
                assert level.rostered >= level.starters_used, (seed, pos)
                at_pos = sorted(
                    (p for p in players if p.primary_position == pos),
                    key=lambda p: (-p.points, p.player_id),
                )
                # With a hybrid (DL/LB) in the pool a position's starters are not always its
                # top-k by points -- a separate, older quirk -- so name the player only
                # where every player at the position is single-position.
                pure = all(p.eligible_positions == {pos} for p in at_pos)
                if pure and level.rostered < len(at_pos):
                    assert at_pos[level.rostered].player_id not in starters, (seed, pos)
    # The sweep must actually reach the failure it guards, and the unchanged branch too.
    assert negative_before >= 100 and unchanged >= 100
