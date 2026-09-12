"""S8 phase 1 -- the dual harness, the real units gate, and every standing result re-read.

    uv run python -m sim.s8_phase1 > sim/runs/s8-phase1.txt

WHAT THIS ESTABLISHES

  1. THE UNITS INVARIANT, GATED. Not the tautological perfect-board check -- a board sorted by
     the key the metric itself uses reads exactly 0.000000 against any outcome at all, which
     `audible#92` demonstrated against uniform random numbers. What must cost something is a
     right answer in the WRONG UNIT, and both halves are printed so the pair is readable.

  2. THE SHUFFLE FLOOR CONTAINS NO FOOTBALL. Reproduced from synthetic ids, because this was
     mistaken for a difficulty measure once already.

  3. EVERY STANDING RESULT UNDER BOTH METRICS. The source comparison and the incumbent bars have
     only ever been published as rank error. The S8 handoff asks whether points error disagrees.

  4. WHETHER THE HANDOFF'S THREE INDUSTRY CLAIMS SURVIVE CONTACT WITH THIS REPO. They are
     unverified premises like everything else, and this session's first job is to check them.

THE CLAIMS, CHECKED

  "the 50-80 MAE band ... what every industry study uses ... comparable to published work"
      REFUTED AS FRAMED. `sim/runs/s1-sources.md:18` defines 50-80 as T3, this repo's own
      CONTAMINATION test: "MAE vs actuals -- 50-80 is the honest band. LOWER MEANS
      CONTAMINATED." It is a vintage-authenticity check on a projection SOURCE, not a quality
      benchmark, and by its own logic a low MAE is evidence against a projection rather than for
      it. s1 also already records tight end running below it legitimately.

  "the best public projections explain 14-26% of within-position variance, RB most predictable,
   QB least; the top six sources sit within one MAE point"
      NOT RECORDED IN THIS REPO. Searched sim/runs, docs, CLAUDE.md and the git log: no hit for
      the ceiling, the ordering, or the one-MAE-point spread. They may be true; nothing here can
      support them, so no result in this session is placed against them.

  "audible#83 measured that prorating ESPN's projections by games actually played collapses MAE
   from 53-63 to 34-43 -- attrition is the largest single component of projection error"
      CONFIRMED, and reproduced below. It is the strongest single measurement in this repo about
      what projection error is made of.
"""

from __future__ import annotations

import statistics
import sys

from . import arms, rank
from . import s7_weekly as s7
from . import s8_dual as d

ARMS: tuple[str, ...] = ("ffa", "espn", "sleeper", "ecr")

# The seasons every points-scoreable arm covers, so a cross-arm comparison is not a comparison of
# which seasons each arm happened to have. Computed, not asserted.
POINTS_ARMS: tuple[str, ...] = ("ffa", "espn", "sleeper")

# `sim/runs/s1-sources.md`'s band pool: top 40 per position by the projection's own ordering.
BAND_TOP_N = 40
BAND = {"QB": (60.3, 74.6), "RB": (54.5, 72.1), "WR": (55.4, 80.3), "TE": (37.8, 48.5)}


def common_seasons(arm_names: tuple[str, ...]) -> list[int]:
    sets = [set(rank.SEASONS_BY_ARM[a]) for a in arm_names]
    return sorted(set.intersection(*sets))


def section(title: str) -> None:
    print()
    print(f"-- {title} " + "-" * max(0, 72 - len(title)))


def units_invariant() -> int:
    section("G1: the units invariant, and the tautology it replaces")
    print("A perfect board in the RIGHT unit reads 0.000000 against any outcome and gates")
    print("nothing. A perfect board in the WRONG unit -- ordered by raw per-game points, scored")
    print("against the VORP outcome -- must cost something. Both are printed.")
    failures = 0
    for league in d.LEAGUES:
        for season in rank.SEASONS_BY_ARM["ffa"]:
            loaded = arms.load("ffa", season, league)
            wrong = d.wrong_unit_cost(season, league, loaded.points)
            right = d.right_unit_cost(season, league, loaded.points)
            flag = ""
            if not wrong > 1e-9:
                flag = "   *** G1 FAILED: the wrong unit cost nothing"
                failures += 1
            if abs(right) > 1e-9:
                flag += "   *** G1 FAILED: the right unit cost something"
                failures += 1
            print(f"  {league:18s} {season}  wrong {wrong:8.4f}   right {right:.6f}{flag}")
    print(f"  G1 failures: {failures}")
    return failures


def shuffle_floor() -> None:
    section("the shuffle floor contains no football")
    print("A function of pool_size and teams only. Synthetic ids, no players, no projections.")
    for league in d.LEAGUES:
        cfg = rank.league(league)
        pool = rank.pool_size_for(league)
        mean, sd = s7.permutation_floor(pool, int(cfg.num_teams), draws=40, seed=20260912)
        print(f"  {league:18s} pool {pool:4d} teams {int(cfg.num_teams):3d}  "
              f"floor {mean:7.3f} sd {sd:.3f}")
    print("  Do not read these as difficulty. They would be identical if the problem were")
    print("  ten times harder or ten times easier.")


def band_is_rulebook_specific() -> None:
    section("the 50-80 band moves with the RULEBOOK, which s1 never stated")
    print("MAE is in points, and points are league-specific. The same ESPN projection against")
    print("the same outcome, over the same top-40-per-position pool, scored under three")
    print("different rulebooks. If the band were a property of the projection it would not move.")
    print("  s1's quoted top-40-by-projection band: "
          + "  ".join(f"{p} {lo}-{hi}" for p, (lo, hi) in BAND.items()))
    for league in d.LEAGUES:
        collected: dict[str, list[float]] = {p: [] for p in d.POSITIONS}
        for season in rank.SEASONS_BY_ARM["espn"]:
            real = d.realised_season(season, league)
            loaded = arms.load("espn", season, league)
            errors = d.points_error(
                loaded.points, real, unit="season_total", predicted_unit="season_total",
                pool="own", top_n=BAND_TOP_N, position=loaded.position,
            )
            for pos in d.POSITIONS:
                if pos in errors:
                    collected[pos].append(errors[pos].mae)
        spread = "  ".join(
            f"{pos} {min(v):5.1f}-{max(v):5.1f}" for pos, v in collected.items() if v
        )
        inside = sum(
            1 for pos, v in collected.items()
            if v and BAND[pos][0] <= statistics.mean(v) <= BAND[pos][1]
        )
        print(f"  {league:18s} {spread}   positions inside the band: {inside}/4")
    print("  A band quoted without its rulebook is not reproducible, and this is the")
    print("  measurement that says so.")


def prorating() -> None:
    section("audible#83 reproduced: attrition is the largest component of projection error")
    print("Each season total scaled DOWN by games_played / full_slate, which is the operation")
    print("s1-sources.md:740 ran. It uses the outcome, so it is a CEILING and never a score.")
    print("  s1 quoted, its own pool: 2019 53.8->33.8  2021 61.6->34.0  2022 58.0->33.7")
    print("                           2025 63.4->34.5, bias +25.4 -> -6.8")
    for league in d.LEAGUES:
        print(f"  {league}")
        for season in rank.SEASONS_BY_ARM["espn"]:
            real = d.realised_season(season, league)
            loaded = arms.load("espn", season, league)
            raw = d.points_error(
                loaded.points, real, unit="season_total", predicted_unit="season_total",
                pool="own", top_n=BAND_TOP_N, position=loaded.position,
            )["ALL"]
            pro = d.points_error(
                d.prorate_by_games(loaded.points, real), real, unit="season_total",
                predicted_unit="season_total", pool="own", top_n=BAND_TOP_N,
                position=loaded.position,
            )["ALL"]
            print(f"    {season}  n {raw.n:4d}  MAE {raw.mae:6.2f} -> {pro.mae:6.2f}   "
                  f"bias {raw.bias:+7.2f} -> {pro.bias:+7.2f}")


def availability() -> None:
    section("position-level expected games, and why the pool matters")
    print("G9: strictly prior seasons only. No player-level injury term -- audible#71 measured")
    print("RB 2.58 games missed against WR 3.29 at ADP <= 100, the opposite of the folklore.")
    for league in d.LEAGUES:
        for season in (2022, 2025):
            startable = d.expected_games(season, league)
            everyone = d.expected_games(season, league, startable_only=False)
            print(f"  {league:18s} {season}  startable "
                  + " ".join(f"{p} {startable.get(p, float('nan')):5.2f}" for p in d.POSITIONS)
                  + "   |  everyone "
                  + " ".join(f"{p} {everyone.get(p, float('nan')):5.2f}" for p in d.POSITIONS))
    print("  The 'everyone' column is what the first version of this function used and it is")
    print("  unusable: dividing a starter's 300-point projection by QB 7.94 claims 38 a game.")


def source_comparison() -> None:
    section("the source comparison, under BOTH metrics, on ONE pool")
    seasons = common_seasons(POINTS_ARMS)
    print(f"seasons every points-scoreable arm covers: {seasons}")
    print("ecr is RANKS ONLY -- arms.load returns an order and no points -- so it cannot be")
    print("scored on points at all. That is a property of the source, reported not worked around.")
    print("pool = 'common': the players EVERY arm projects, so no arm is scored on its own")
    print("choice of coverage. season_total unit, position map from each arm itself.")
    for league in d.LEAGUES:
        print(f"  == {league}")
        per_arm_mae: dict[str, list[float]] = {a: [] for a in POINTS_ARMS}
        per_arm_rwre: dict[str, list[float]] = {a: [] for a in POINTS_ARMS}
        per_arm_pos: dict[str, dict[str, list[float]]] = {
            a: {p: [] for p in d.POSITIONS} for a in POINTS_ARMS
        }
        for season in seasons:
            real = d.realised_season(season, league)
            loaded = {a: arms.load(a, season, league) for a in POINTS_ARMS}
            members = d.common_members({a: v.points for a, v in loaded.items()}, real)
            for arm in POINTS_ARMS:
                score = d.dual(
                    arm, loaded[arm].points, real, league, unit="season_total",
                    predicted_unit="season_total", pool="common", members=members,
                    position=loaded[arm].position,
                )
                if "ALL" in score.points:
                    per_arm_mae[arm].append(score.points["ALL"].mae)
                per_arm_rwre[arm].append(score.rwre)
                for pos in d.POSITIONS:
                    if pos in score.points:
                        per_arm_pos[arm][pos].append(score.points[pos].mae)
            print(f"     {season}  n_common {len(members):4d}  " + "  ".join(
                f"{a} mae {per_arm_mae[a][-1]:6.2f} rwre {per_arm_rwre[a][-1]:6.2f}"
                for a in POINTS_ARMS if per_arm_mae[a]
            ))
        print("     mean over those seasons:")
        best_mae = min(POINTS_ARMS, key=lambda a: statistics.mean(per_arm_mae[a]))
        best_rwre = min(POINTS_ARMS, key=lambda a: statistics.mean(per_arm_rwre[a]))
        for arm in POINTS_ARMS:
            positions = "  ".join(
                f"{p} {statistics.mean(v):5.1f}" for p, v in per_arm_pos[arm].items() if v
            )
            print(f"       {arm:9s} MAE {statistics.mean(per_arm_mae[arm]):6.2f}   "
                  f"RWRE {statistics.mean(per_arm_rwre[arm]):6.2f}   {positions}")
        agree = "AGREE" if best_mae == best_rwre else "DISAGREE"
        print(f"       best on points: {best_mae}   best on rank: {best_rwre}   -> {agree}")


def incumbent_bars() -> None:
    section("the incumbent bars, under BOTH metrics")
    print("The bar is the ESPN arm, VORP-ordered, scored against realised VORP, symmetric")
    print("indexing, averaged over the six seasons that arm covers. sim/runs/s6_bar.py is the")
    print("committed script; 22.43 / 28.10 / 32.63 is what it prints. Reproduced here, with the")
    print("points error the same board has never been reported with.")
    quoted = {"espn_green_hope": 22.43, "espn_danger_zone": 28.10, "sleeper_boyfun": 32.63}
    for league in d.LEAGUES:
        rwres: list[float] = []
        maes: list[float] = []
        per_pos: dict[str, list[float]] = {p: [] for p in d.POSITIONS}
        pos_rwre: dict[str, list[float]] = {p: [] for p in d.POSITIONS}
        for season in rank.SEASONS_BY_ARM["espn"]:
            real = d.realised_season(season, league)
            loaded = arms.load("espn", season, league)
            score = d.dual(
                "espn", loaded.points, real, league, unit="season_total",
                predicted_unit="season_total", pool="own", position=loaded.position,
            )
            rwres.append(score.rwre)
            if "ALL" in score.points:
                maes.append(score.points["ALL"].mae)
            for pos in d.POSITIONS:
                if pos in score.points:
                    per_pos[pos].append(score.points[pos].mae)
                if pos in score.per_position_rwre:
                    pos_rwre[pos].append(score.per_position_rwre[pos])
        mean_rwre = statistics.mean(rwres)
        delta = mean_rwre - quoted[league]
        print(f"  {league:18s} RWRE {mean_rwre:6.2f} (quoted {quoted[league]:.2f}, "
              f"delta {delta:+.2f})   MAE {statistics.mean(maes):6.2f}")
        print("       per position  " + "  ".join(
            f"{p} mae {statistics.mean(v):5.1f} rwre {statistics.mean(pos_rwre[p]):5.2f}"
            for p, v in per_pos.items() if v and pos_rwre[p]
        ))
    print("  NOTE the RWRE here will not equal s6_bar exactly: that script passes no position")
    print("  map and therefore no position_pool, so it scores the pooled board only. This one")
    print("  reports per position as G10 requires, which changes nothing about the pooled")
    print("  number but means the two calls are not identical. The delta is printed.")


def main() -> int:
    print("S8 PHASE 1 -- the dual harness")
    print(f"leagues {d.LEAGUES}")
    print(f"units {d.UNITS}   pools {d.POOLS}")
    print(f"ffa seasons {rank.SEASONS_BY_ARM['ffa']}")
    print(f"espn seasons {rank.SEASONS_BY_ARM['espn']}  (2023 refused: 129 non-zero of 1,128)")
    failures = units_invariant()
    shuffle_floor()
    availability()
    band_is_rulebook_specific()
    prorating()
    source_comparison()
    incumbent_bars()
    print()
    if failures:
        print(f"G1 FAILED {failures} times. Nothing measured after this means anything.")
        return 1
    print("G1 held everywhere.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
