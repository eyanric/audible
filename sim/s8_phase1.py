"""S8 phase 1 -- the dual harness, the real units gate, and every standing result re-read.

    uv run python -m sim.s8_phase1 > sim/runs/s8-phase1.txt

THIS FILE HAS BEEN REWRITTEN ONCE, BECAUSE THE ADVERSARIAL REVIEW OVERTURNED ITS HEADLINE. The
first version announced that the two metrics "disagree in 2 of 3 leagues" from an unqualified
argmin over four season means. The gap that decided danger_zone was 0.105 MAE at t = -0.04, and a
season-clustered bootstrap put the published winner at 31.1% against 47.1% for the arm it beat.
Nothing in an argmin says how big a difference has to be, so this version tests it.

WHAT THIS ESTABLISHES

  1. THE UNITS INVARIANT, GATED. Not the tautological perfect-board check -- a board sorted by the
     key the metric itself uses reads exactly 0.000000 against any outcome at all, including
     uniform random noise. What must cost something is a right answer in the WRONG UNIT. The
     tautology is printed too, labelled as a tautology, because a demonstration that a check is
     empty is worth more than deleting it.

  2. THE SHUFFLE FLOOR CONTAINS NO FOOTBALL. Reproduced from synthetic ids.

  3. AN INHERITED DEFECT IN THE OUTCOME MEASURE. `rank.realised_per_game` pays the per-raw-yard
     passing weight on 25-yard-truncated yardage. Quarterbacks are understated by 6.85 points a
     season; every other position by 0.03 or less. `sim/arms.py` does not truncate, so the
     projection side and the outcome side have been on two different rulebooks at QB in every
     number this project has published. Both measures are reported here.

  4. EVERY STANDING RESULT UNDER BOTH METRICS, with a test attached to every comparison.

  5. WHETHER THE HANDOFF'S INDUSTRY CLAIMS SURVIVE CONTACT WITH THIS REPO.

THE CLAIMS, CHECKED -- AND ONE OF THESE VERDICTS IS ALSO A CORRECTION OF THIS FILE

  "the 50-80 MAE band ... what every industry study uses ... comparable to published work"
      REFUTED AS FRAMED. `sim/runs/s1-sources.md:18` defines 50-80 as T3, this repo's own
      CONTAMINATION test: "MAE vs actuals -- 50-80 is the honest band. LOWER MEANS CONTAMINATED."
      A vintage-authenticity check on a source, not a quality benchmark.

      AND THE FIRST VERSION OF THIS FILE THEN GOT THE SECOND HALF WRONG. It said the band's
      rulebook was never stated. s1 states it, in the same file, a hundred lines above the line
      quoted: `sim/runs/s1-sources.md:127-153`, under the heading "the scoring basis -- a handoff
      premise refuted", establishes the basis as FULL PPR and even measures the same effect this
      session re-measured -- "scored as standard, WR error runs 97-122; scored as PPR it drops to
      59-78, and QB is unchanged either way because quarterbacks do not catch passes." The band
      reproducing under `espn_danger_zone` is the band reproducing under its OWN STATED basis,
      because that league is full PPR. Nothing was missing. What this session adds is the
      measurement of how far the band moves when the basis changes, and the pool sensitivity
      beside it, because the rulebook is not the only factor and the review showed pool size
      moves the count just as far.

  "the best public projections explain 14-26% of within-position variance, RB most predictable,
   QB least; the top six sources sit within one MAE point"
      NOT RECORDED IN THIS REPO. No hit in sim/runs, docs, CLAUDE.md or the git log. No result
      here is placed against it. The last clause is consistent with this session's own
      measurement, which is reported as this session's and not as the claim's.

  "prorating by games actually played collapses MAE from 53-63 to 34-43 -- attrition is the
   largest single component of projection error"
      CONFIRMED and reproduced. The first version of this file printed green_hope's numbers under
      a danger_zone label; all three leagues are printed now, and the handoff's figure matches
      danger_zone.
"""

from __future__ import annotations

import random
import statistics
import sys

from . import arms, rank
from . import s7_weekly as s7
from . import s8_dual as d

# Every arm, including the one that cannot be scored on points. It is in the list so the refusal
# is demonstrated rather than arranged around.
ALL_ARMS: tuple[str, ...] = ("ffa", "espn", "sleeper", "ecr")
POINTS_ARMS: tuple[str, ...] = ("ffa", "espn", "sleeper")

# `sim/runs/s1-sources.md`'s band pool: top 40 per position by the projection's own ordering.
BAND_TOP_N = 40
BAND_LO, BAND_HI = 50.0, 80.0
# s1's OBSERVED per-position ranges for that pool. Narrower than the 50-80 band and not the same
# criterion; the first version of this file tested these while claiming to test the band.
S1_RANGES = {"QB": (60.3, 74.6), "RB": (54.5, 72.1), "WR": (55.4, 80.3), "TE": (37.8, 48.5)}
POOL_SWEEP: tuple[int, ...] = (10, 20, 30, 40, 60, 80, 120)

BOOTSTRAPS = 20000
SEED = 20260912


def common_seasons(arm_names: tuple[str, ...]) -> list[int]:
    return sorted(set.intersection(*[set(rank.SEASONS_BY_ARM[a]) for a in arm_names]))


def section(title: str) -> None:
    print()
    print(f"-- {title} " + "-" * max(0, 72 - len(title)))


def paired_t(a: list[float], b: list[float]) -> tuple[float, float]:
    """Paired t on the per-season differences, and the mean difference. n is 4 to 6 seasons.

    Reported with its degrees of freedom rather than a p-value: at df 3 the two-sided 5% critical
    value is 3.182, which is printed beside every t so the reader is not asked to remember it.
    """
    deltas = [x - y for x, y in zip(a, b, strict=True)]
    mean = statistics.mean(deltas)
    if len(deltas) < 2:
        return (float("nan"), mean)
    sd = statistics.stdev(deltas)
    if sd == 0:
        return (float("inf") if mean else 0.0, mean)
    return (mean / (sd / len(deltas) ** 0.5), mean)


def best_probability(per_arm: dict[str, list[float]], seed: int) -> dict[str, float]:
    """Season-clustered bootstrap: how often is each arm the best, resampling whole seasons?

    THE TEST THE FIRST VERSION OF THIS FILE DID NOT RUN. An argmin over four season means names a
    winner whatever the spread is; this says how much of that is the draw. Seasons are the cluster
    because weekly rows inside one are not independent -- same injuries, same breakouts.
    """
    names = list(per_arm)
    n = len(per_arm[names[0]])
    rng = random.Random(seed)
    wins = dict.fromkeys(names, 0)
    for _ in range(BOOTSTRAPS):
        picks = [rng.randrange(n) for _ in range(n)]
        means = {name: statistics.mean(per_arm[name][i] for i in picks) for name in names}
        wins[min(names, key=lambda name: means[name])] += 1
    return {name: wins[name] / BOOTSTRAPS for name in names}


def units_invariant() -> int:
    section("G1: the units invariant, and the tautology it replaces")
    print("A board sorted by the key the metric itself uses reads 0.000000 against ANY outcome,")
    print("so the perfect-board check gates nothing. It is printed anyway, labelled, because")
    print("showing a check is empty is worth more than deleting it. What must cost something is a")
    print("right answer in the WRONG UNIT: ordered by raw per-game points, scored against VORP.")
    failures = 0
    for league in d.LEAGUES:
        gaps = []
        for season in rank.SEASONS_BY_ARM["ffa"]:
            loaded = arms.load("ffa", season, league)
            wrong = d.wrong_unit_cost(season, league, loaded.points)
            taut = d.tautology_cost(season, league, loaded.points)
            gaps.append(wrong)
            if not wrong > 1e-9:
                print(f"  *** G1 FAILED {league} {season}: the wrong unit cost {wrong}")
                failures += 1
            if abs(taut) > 1e-9:
                print(f"  *** the tautology returned {taut}, which should be impossible")
                failures += 1
        print(f"  {league:18s} wrong-unit cost {min(gaps):7.4f} - {max(gaps):7.4f}   "
              f"tautology 0.000000 in all {len(gaps)} seasons")
    print("  The gap is far larger in the 1-QB leagues than in the SUPERFLEX, which is the same")
    print("  mechanism behind boyfun's ordering anomaly: SUPERFLEX starts twenty quarterbacks, so")
    print("  VORP and raw points disagree far less there.")
    print(f"  G1 failures: {failures}")
    return failures


def tautology_is_a_tautology() -> None:
    section("the perfect-board check returns zero against uniform random noise")
    print("Not a metaphor. The 'outcome' below is random numbers; the 'perfect board' is those")
    print("numbers sorted. This is why the check cannot gate a unit, a projection, or anything.")
    rng = random.Random(SEED)
    for league in d.LEAGUES:
        cfg = rank.league(league)
        ids = [f"x{i:04d}" for i in range(400)]
        noise = {pid: rng.random() for pid in ids}
        grouping = {pid: d.POSITIONS[i % 4] for i, pid in enumerate(ids)}
        board = sorted(noise, key=lambda pid: (-noise[pid], pid))
        score = rank.score_board(
            board, noise, teams=int(cfg.num_teams),
            pool_size=min(rank.pool_size_for(league), len(board)),
            position=grouping, indexing="symmetric",
            position_pool=rank.position_pool_sizes(league),
        )
        print(f"  {league:18s} rwre {score.rwre:.9f}  spearman {score.spearman:.6f}")


def shuffle_floor() -> None:
    section("the shuffle floor contains no football")
    for league in d.LEAGUES:
        cfg = rank.league(league)
        pool = rank.pool_size_for(league)
        mean, sd = s7.permutation_floor(pool, int(cfg.num_teams), draws=40, seed=SEED)
        print(f"  {league:18s} pool {pool:4d} teams {int(cfg.num_teams):3d}  "
              f"floor {mean:7.3f} sd {sd:.3f}   (synthetic ids, no players)")
    print("  Do not read these as difficulty. Identical if the problem were ten times harder.")


def bucketing_defect() -> None:
    section("INHERITED DEFECT: the outcome measure truncates passing yards, the leagues do not")
    print("rank.realised_per_game pays the per-RAW-yard weight on bucket25-truncated yardage.")
    print("leagues/espn_danger_zone.toml:95 already warns about this pair: statId 3 is RAW")
    print("passing yards at 0.04/yd, statId 8 is 25-yard buckets at 1.0 each. All three leagues")
    print("score statId 3. sim/arms.py does NOT truncate, so the two sides differ at QB.")
    print("NOT fixed in rank.py: ~40 committed gates pin values on the bucketed measure and every")
    print("published number in S2-S7 sits on it. That is a project re-baseline, not an S8 edit.")
    for league in d.LEAGUES:
        for season in (2022, 2024):
            raw = d.realised_season(season, league, pass_yards="raw")
            bucketed = d.realised_season(season, league, pass_yards="bucketed")
            row = []
            for pos in d.POSITIONS:
                ids = [
                    pid for pid in raw.totals
                    if raw.position.get(pid) == pos and raw.games[pid] >= 10
                ]
                if not ids:
                    continue
                delta = statistics.mean(raw.totals[pid] - bucketed.totals[pid] for pid in ids)
                row.append(f"{pos} {delta:+6.3f}")
            print(f"  {league:18s} {season}  understated pts/season: " + "  ".join(row))
    print("  And what it moves. ESPN, top-40 pool, both measures:")
    for league in d.LEAGUES:
        for label, mode in (("bucketed", "bucketed"), ("raw", "raw")):
            biases = []
            maes = []
            for season in rank.SEASONS_BY_ARM["espn"]:
                real = d.realised_season(season, league, pass_yards=mode)
                loaded = arms.load("espn", season, league)
                errors = d.points_error(
                    loaded.points, real, unit="season_total", predicted_unit="season_total",
                    pool="own", top_n=BAND_TOP_N, position=loaded.position,
                )
                biases.append(errors["QB"].bias)
                maes.append(errors["QB"].mae)
            print(f"    {league:18s} {label:9s} QB bias {statistics.mean(biases):+7.3f}  "
                  f"QB mae {statistics.mean(maes):7.3f}")


def band() -> None:
    section("the 50-80 band: which criterion, which rulebook, which pool")
    print("THREE THINGS WERE CONFLATED and the first version of this file conflated two of them.")
    print("  criterion A: the 50-80 band itself, per position, on the MEAN over seasons")
    print("  criterion B: s1's OBSERVED per-position ranges for its top-40 pool, which are")
    print("               narrower than the band and are a different test:")
    print("               " + "  ".join(f"{p} {lo}-{hi}" for p, (lo, hi) in S1_RANGES.items()))
    print("  s1's basis is FULL PPR and s1 SAYS SO at sim/runs/s1-sources.md:127-153.")
    print("  espn_danger_zone is full PPR; green_hope is standard; boyfun is half-PPR.")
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
        means = {p: statistics.mean(v) for p, v in collected.items() if v}
        in_band = sum(1 for p, m in means.items() if BAND_LO <= m <= BAND_HI)
        in_ranges = sum(1 for p, m in means.items() if S1_RANGES[p][0] <= m <= S1_RANGES[p][1])
        full_inside = sum(
            1 for p, v in collected.items()
            if v and S1_RANGES[p][0] <= min(v) and max(v) <= S1_RANGES[p][1]
        )
        print(f"  {league:18s} means " + "  ".join(f"{p} {m:5.1f}" for p, m in means.items())
              + f"   A(50-80) {in_band}/4   B(s1 ranges) {in_ranges}/4")
        print(f"  {'':18s} positions whose FULL RANGE sits inside s1's: {full_inside}/4 "
              "-- the first version quoted ranges as evidence for a mean test")
    print("  AND POOL SIZE MOVES IT AS FAR AS THE RULEBOOK DOES. Rulebook held, top_n swept,")
    print("  count of positions inside s1's ranges:")
    for league in d.LEAGUES:
        counts = []
        for top_n in POOL_SWEEP:
            means = {}
            for pos in d.POSITIONS:
                values = []
                for season in rank.SEASONS_BY_ARM["espn"]:
                    real = d.realised_season(season, league)
                    loaded = arms.load("espn", season, league)
                    errors = d.points_error(
                        loaded.points, real, unit="season_total",
                        predicted_unit="season_total", pool="own", top_n=top_n,
                        position=loaded.position,
                    )
                    if pos in errors:
                        values.append(errors[pos].mae)
                if values:
                    means[pos] = statistics.mean(values)
            counts.append(sum(
                1 for p, m in means.items() if S1_RANGES[p][0] <= m <= S1_RANGES[p][1]
            ))
        print(f"    {league:18s} " + "  ".join(
            f"top{n} {c}/4" for n, c in zip(POOL_SWEEP, counts, strict=True)
        ))
    print("  So the band needs BOTH its rulebook and its pool to be quoted. The rulebook claim")
    print("  survives directionally -- green_hope never exceeds 1 of 4 at any pool size -- but")
    print("  'reproduces exactly once the rulebook is supplied' over-attributes to one factor.")


def prorating() -> None:
    section("audible#83 reproduced: attrition is the largest component of projection error")
    print("Each season total scaled DOWN by games_played / full_slate. It uses the outcome, so it")
    print("is a CEILING and never a score. The handoff quotes 53-63 -> 34-43; that matches")
    print("DANGER_ZONE below, and the first version of this file printed green_hope's numbers")
    print("under a danger_zone label.")
    for league in d.LEAGUES:
        raws: list[float] = []
        pros: list[float] = []
        rbias: list[float] = []
        pbias: list[float] = []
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
            raws.append(raw.mae)
            pros.append(pro.mae)
            rbias.append(raw.bias)
            pbias.append(pro.bias)
        print(f"  {league:18s} MAE {min(raws):5.2f}-{max(raws):5.2f} -> "
              f"{min(pros):5.2f}-{max(pros):5.2f}   "
              f"bias {min(rbias):+6.2f}..{max(rbias):+6.2f} -> "
              f"{min(pbias):+6.2f}..{max(pbias):+6.2f}")


def availability() -> None:
    section("position-level expected games: three pool rules, and why the choice matters")
    print("G9: strictly prior seasons only. No player-level injury term -- audible#71 measured")
    print("RB 2.58 games missed against WR 3.29 at ADP <= 100, the opposite of the folklore.")
    print("Selecting the config-sized pool by per-game RATE admits one-game players and came in")
    print("12-19% low; by GAMES is circular; by SEASON TOTAL is the default.")
    for league in d.LEAGUES:
        for rule in ("season_total", "per_game", "games"):
            got = d.expected_games(2025, league, rank_by=rule)
            print(f"  {league:18s} 2025 {rule:12s} "
                  + " ".join(f"{p} {got.get(p, float('nan')):5.2f}" for p in d.POSITIONS))
        everyone = d.expected_games(2025, league, startable_only=False)
        print(f"  {league:18s} 2025 {'everyone':12s} "
              + " ".join(f"{p} {everyone.get(p, float('nan')):5.2f}" for p in d.POSITIONS)
              + "   <- unusable, and what the first version used")


def ranks_only_refusal() -> None:
    section("ecr cannot be scored on points, and the refusal is demonstrated")
    print("The first version of this file asserted ecr 'returns an order and no points'. It does")
    print("not: sim/arms.py:240 sets points to negative ordinals, and points_error scored them")
    print("without complaint. Measured MAE for ecr 2024 danger_zone before the guard: 346.70.")
    season = 2024
    for league in d.LEAGUES:
        loaded = arms.load("ecr", season, league)
        try:
            d.check_points_scoreable("ecr", loaded)
            print(f"  {league:18s} *** NOT REFUSED, which is a defect")
        except ValueError:
            real = d.realised_season(season, league)
            would_be = d.points_error(
                loaded.points, real, unit="season_total", predicted_unit="season_total",
                pool="own", top_n=BAND_TOP_N, position=loaded.position,
            )["ALL"].mae
            rwre = d.rank_error(loaded.points, real, league).rwre
            print(f"  {league:18s} refused for points (would have read MAE {would_be:7.2f})   "
                  f"rank error {rwre:6.2f}, which IS meaningful")


def source_comparison() -> None:
    section("the source comparison, both metrics, one pool, WITH A TEST")
    seasons = common_seasons(POINTS_ARMS)
    print(f"seasons every points-scoreable arm covers: {seasons}  (n = {len(seasons)})")
    print("pool = 'common': the players EVERY arm projects. Measured identical across arms in")
    print("all 12 league-seasons. One position map (nflverse) on both sides of both metrics.")
    print("AN ARGMIN OVER FOUR SEASON MEANS IS NOT A RESULT, so each verdict carries a paired t")
    print("on the per-season differences (df 3, |t| > 3.182 for two-sided 5%) and a")
    print(f"season-clustered bootstrap over {BOOTSTRAPS} draws.")
    for league in d.LEAGUES:
        print(f"  == {league}")
        mae: dict[str, list[float]] = {a: [] for a in POINTS_ARMS}
        rwre: dict[str, list[float]] = {a: [] for a in POINTS_ARMS}
        for season in seasons:
            real = d.realised_season(season, league)
            loaded = {a: arms.load(a, season, league) for a in POINTS_ARMS}
            members = d.common_members({a: v.points for a, v in loaded.items()}, real)
            for arm in POINTS_ARMS:
                d.check_points_scoreable(arm, loaded[arm])
                score = d.dual(
                    arm, loaded[arm].points, real, league, unit="season_total",
                    predicted_unit="season_total", pool="common", members=members,
                )
                mae[arm].append(score.points["ALL"].mae)
                rwre[arm].append(score.rwre)
        for arm in POINTS_ARMS:
            print(f"     {arm:9s} MAE {statistics.mean(mae[arm]):6.2f}   "
                  f"RWRE {statistics.mean(rwre[arm]):6.2f}")
        verdicts = {}
        for label, table in (("points", mae), ("rank", rwre)):
            ordered = sorted(POINTS_ARMS, key=lambda a: statistics.mean(table[a]))
            best, second = ordered[0], ordered[1]
            t, gap = paired_t(table[best], table[second])
            probability = best_probability(table, SEED)
            distinguishable = abs(t) > 3.182
            verdicts[label] = (best, distinguishable)
            print(f"     {label:6s} best {best:9s} over {second:9s} by {abs(gap):5.3f}  "
                  f"t {t:+6.2f}  {'DISTINGUISHABLE' if distinguishable else 'not distinguishable'}")
            print(f"     {'':6s} P(best) " + "  ".join(
                f"{a} {probability[a]:.3f}" for a in POINTS_ARMS
            ))
        same = verdicts["points"][0] == verdicts["rank"][0]
        both_real = verdicts["points"][1] and verdicts["rank"][1]
        if not both_real:
            print(f"     VERDICT: the two metrics name {'the same' if same else 'different'} "
                  "arms, but at least one ordering is NOT distinguishable at n = "
                  f"{len(seasons)}, so this league supports no agree/disagree claim.")
        else:
            print(f"     VERDICT: {'AGREE' if same else 'DISAGREE'}, both orderings "
                  "distinguishable.")


def incumbent_bars() -> None:
    section("the incumbent bars, under both metrics, checked against s6_bar itself")
    print("The bar is the ESPN arm, VORP-ordered, scored against realised VORP, symmetric,")
    print("averaged over the six seasons that arm covers. Reproduced against s6_bar's OWN call")
    print("rather than against a hard-coded 2dp constant -- the first version printed a rounding")
    print("statement and called it a reproduction check, and also claimed the two calls could not")
    print("agree exactly. They agree to every digit.")
    for league in d.LEAGUES:
        s6: list[float] = []
        mine: list[float] = []
        maes: list[float] = []
        for season in rank.SEASONS_BY_ARM["espn"]:
            loaded = arms.load("espn", season, league)
            real_inherited = d.realised_season(season, league, pass_yards="bucketed")
            # s6_bar's exact call: no position map, bucketed outcome, vorp both sides.
            outcome = rank.realised_vorp(rank.realised_per_game(season, league))
            order = [
                pid for pid in rank.vorp_order(loaded.points, loaded.position, league)
                if pid in outcome
            ]
            s6.append(rank.score_board(
                order, outcome, teams=int(rank.league(league).num_teams),
                pool_size=rank.pool_size_for(league), indexing="symmetric",
            ).rwre)
            score = d.dual(
                "espn", loaded.points, real_inherited, league, unit="season_total",
                predicted_unit="season_total", pool="own", position=loaded.position,
            )
            mine.append(score.rwre)
            maes.append(score.points["ALL"].mae)
        print(f"  {league:18s} s6_bar {statistics.mean(s6):.10f}   "
              f"s8 {statistics.mean(mine):.10f}   "
              f"difference {abs(statistics.mean(s6) - statistics.mean(mine)):.2e}")
        print(f"  {'':18s} the same board's points error, never before reported: "
              f"MAE {statistics.mean(maes):6.2f}")


def main() -> int:
    print("S8 PHASE 1 -- the dual harness")
    print(f"leagues {d.LEAGUES}   units {d.UNITS}   pools {d.POOLS}")
    print(f"arms {ALL_ARMS}; points-scoreable {POINTS_ARMS}")
    print(f"ffa seasons {rank.SEASONS_BY_ARM['ffa']}")
    print(f"espn seasons {rank.SEASONS_BY_ARM['espn']}  (2023 refused: 129 non-zero of 1,128)")
    print(f"outcome side: pass_yards='raw' by default. seed {SEED}")
    failures = units_invariant()
    tautology_is_a_tautology()
    shuffle_floor()
    bucketing_defect()
    availability()
    band()
    prorating()
    ranks_only_refusal()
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
