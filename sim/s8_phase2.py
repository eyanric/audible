"""S8 phase 2 -- fit the projection, and prove the harness would notice if it cheated.

    uv run python -m sim.s8_phase2 > sim/runs/s8-phase2.txt

WHAT IS REPORTED, and none of it is the headline -- phase 3 is where this gets compared to the
market. This phase establishes that the model is honest and says what it learned.

  the walk-forward declaration, and the LEAK INJECTION that shows the harness can see a leak
  the NOISE INJECTION, because a sha256 knob bought 42% of a four-thousand-board search once
  the effective parameter count per position, against thirteen nominal features
  feature coverage per season, because a feature present for 60% of the pool is a different
      claim from one present for 99%
  the two baselines any model must beat before anything else is interesting:
      LAGGED   last season's rate, unchanged. "He will do what he did."
      MEAN     the position's fit-set mean for everybody.
  both metrics, per position, per league, out of sample only

THE BASELINES ARE THE POINT OF THIS PHASE. A projection that cannot beat "he will do what he did"
has learned nothing, and this project has published gains against no such baseline before.
"""

from __future__ import annotations

import statistics
import sys

from . import rank
from . import s8_dual as d
from . import s8_model as m


def section(title: str) -> None:
    print()
    print(f"-- {title} " + "-" * max(0, 72 - len(title)))


def declarations() -> None:
    section("G9 and the hard stop: what the model is allowed to read")
    m.assert_walk_forward()
    m.assert_no_projection_inputs()
    print(f"{len(m.FEATURES)} features, every offset <= -1, asserted in code:")
    for feature in m.FEATURES:
        mark = " (league-scored)" if feature.league_aware else ""
        print(f"  {feature.name:15s} offset {feature.offset:+d}{mark}")
        print(f"      {feature.why}")
    print(f"forbidden input modules, asserted absent: {sorted(m.FORBIDDEN_INPUTS)}")
    print(f"fittable seasons {m.fittable_seasons()}")
    print(f"predictable seasons {m.predictable_seasons()}  "
          "(a target needs its own outcome, a season-1, and two prior fittable seasons)")
    print(f"penalty grid {m.PENALTIES}  -- the top end shrinks every coefficient to nothing,")
    print("which is 'use no features', the ridge analogue of the lambda-0.0 audible#92 settled.")
    print(f"prior-season game floor {m.MIN_PRIOR_GAMES} on the input, "
          f"{m.MIN_TARGET_GAMES} on the target.")
    print("NOT a feature: prior_games. The handoff forbids a player-level injury term, so the")
    print("model cannot tell 90% of snaps in three games from 90% in seventeen. Stated as a cost.")


def coverage(league: str) -> None:
    section(f"feature coverage, {league}")
    for season in m.predictable_seasons():
        table = m.build_features(season, league)
        thin = [
            f"{name} {count / len(table.rows):.0%}"
            for name, count in table.present.items()
            if count / len(table.rows) < 0.95
        ]
        print(f"  {season}  pool {len(table.rows):4d}  null birthdate {table.null_birthdate:3d}  "
              f"below 95%: {'  '.join(thin) if thin else 'none'}")
    print("  G12: age comes from ff_playerids, which carries ZERO Unix-epoch birthdates -- the")
    print("  sentinel audible#92 found is a defect in the FFA weekly export, not in this source,")
    print("  which has 1,215 honest nulls of 12,492 instead. Avoided rather than corrected.")
    print("  G13: route_share is signals.route_share, which filters on non-empty rather than")
    print("  non-null, the only filter that means the same thing either side of the 2023 break.")


def injections(league: str) -> None:
    section("failure injections 2 and 4: would the harness notice?")
    season = max(m.predictable_seasons())
    print("INJECTION 4, a leak. The target season's own outcome is added as a feature, in the fit")
    print("seasons too. If the error does not collapse, the harness cannot see a leak and no")
    print("walk-forward claim it makes is worth anything.")
    for position in m.POSITIONS:
        honest, leaked = m.leak_check(season, league, position)
        if honest != honest:
            print(f"  {position}: not measurable")
            continue
        ratio = leaked / honest if honest else float("nan")
        verdict = "FIRES" if ratio < 0.5 else "*** DID NOT FIRE"
        print(f"  {position}  honest MAE {honest:6.3f}  leaked {leaked:6.3f}  "
              f"ratio {ratio:5.3f}  {verdict}")
    print()
    print(f"INJECTION 2, pure noise, over {m.NOISE_DRAWS} DRAWS and not one. A sha256 of the")
    print("player id, information-free by construction. The FIRST version of this ran one draw and")
    print("read RB and WR as overfitting because that draw happened to help; under the null about")
    print("half of all draws help slightly, and audible#88 measured 5 of 18 dispositions in this")
    print("project flipping on a single draw. The share that helps is the reading.")
    for position in m.POSITIONS:
        honest, errors, betas = m.noise_feature_check(season, league, position)
        if honest != honest or not errors:
            print(f"  {position}: not measurable")
            continue
        helped = sum(1 for e in errors if e < honest)
        share = helped / len(errors)
        # Near half is the null. A systematic majority WITH material magnitude is overfitting.
        material = statistics.mean(errors) < honest - 0.01
        verdict = "FIRES (noise is noise)" if not (share > 0.75 and material) else "*** OVERFITS"
        mean_error = statistics.mean(errors)
        print(f"  {position}  honest MAE {honest:6.3f}  noise mean {mean_error:6.3f} "
              f"sd {statistics.stdev(errors):.4f}  helped {helped}/{len(errors)} ({share:.0%})  "
              f"|beta| {statistics.mean(abs(b) for b in betas):.4f}  {verdict}")


def fits(league: str) -> None:
    section(f"the fitted models, {league}")
    for season in m.predictable_seasons():
        fitted = m.fit(season, league)
        print(f"  target {season}  fit on {fitted.fit_seasons}")
        for position in m.POSITIONS:
            if position in fitted.models:
                print("    " + m.describe(fitted.models[position]))
            else:
                print(f"    {position}  SKIPPED: {fitted.skipped.get(position, 'unknown')}")


def against_baselines(league: str) -> None:
    section(f"both metrics against both baselines, out of sample, {league}")
    print("per_game unit on the points side, so the prediction and the outcome are the same")
    print("quantity. Pool is every player the model can speak about who played "
          f"{d.MIN_GAMES}+ games.")
    print("LAGGED is last season's rate unchanged; MEAN is the position's fit-set mean.")
    rows: dict[str, dict[str, list[float]]] = {}
    per_position: dict[str, dict[str, list[float]]] = {}
    for season in m.predictable_seasons():
        realised = d.realised_season(season, league)
        fitted = m.fit(season, league)
        candidates = {
            "ours": m.project(season, league, fitted=fitted),
            "lagged": m.baseline(season, league),
            "mean": m.position_mean_baseline(season, league),
        }
        # ONE POOL for all three, so the comparison is not about coverage.
        members = d.common_members(candidates, realised)
        line = []
        for label, predicted in candidates.items():
            score = d.dual(
                label, predicted, realised, league, unit="per_game", predicted_unit="per_game",
                pool="common", members=members,
            )
            rows.setdefault(label, {}).setdefault("mae", []).append(score.points["ALL"].mae)
            rows[label].setdefault("rwre", []).append(score.rwre)
            for position in m.POSITIONS:
                if position in score.points:
                    per_position.setdefault(label, {}).setdefault(position, []).append(
                        score.points[position].mae
                    )
            line.append(f"{label} mae {score.points['ALL'].mae:5.3f} rwre {score.rwre:6.2f}")
        print(f"  {season}  n {len(members):4d}  " + "  ".join(line))
    print("  mean over those seasons:")
    for label in ("ours", "lagged", "mean"):
        positions = "  ".join(
            f"{p} {statistics.mean(v):5.3f}" for p, v in per_position.get(label, {}).items()
        )
        print(f"    {label:7s} MAE {statistics.mean(rows[label]['mae']):5.3f}   "
              f"RWRE {statistics.mean(rows[label]['rwre']):6.2f}   {positions}")
    ours_mae = statistics.mean(rows["ours"]["mae"])
    ours_rwre = statistics.mean(rows["ours"]["rwre"])
    for label in ("lagged", "mean"):
        other_mae = statistics.mean(rows[label]["mae"])
        other_rwre = statistics.mean(rows[label]["rwre"])
        t_mae, gap_mae = paired_t(rows["ours"]["mae"], rows[label]["mae"])
        t_rwre, gap_rwre = paired_t(rows["ours"]["rwre"], rows[label]["rwre"])
        print(f"    ours vs {label:7s} MAE {ours_mae:5.3f} vs {other_mae:5.3f} "
              f"({gap_mae:+.3f}, t {t_mae:+5.2f})   "
              f"RWRE {ours_rwre:6.2f} vs {other_rwre:6.2f} ({gap_rwre:+.2f}, t {t_rwre:+5.2f})")
    print("    n is 4 seasons, df 3, |t| > 3.182 for two-sided 5%. A gain that does not clear it")
    print("    is not a gain, which is the lesson phase 1's review taught this session.")


def consistency() -> None:
    """The count that carries more than any single t at n = 4.

    A paired t over four seasons is weak: the gain over the lagged baseline clears the 3.182 bar in
    one league of three and misses in the other two at 3.10 and 3.00. But the three leagues share
    their seasons, their players and their outcomes and differ only in a rulebook, so the right
    reading is not three independent tests -- it is whether the SIGN is the same everywhere. It is
    not an independent-sample count and is not converted to a p-value here; what it can do is
    falsify, and a model that helped in six of twelve would be dead.
    """
    section("cross-league consistency: the sign, in every league-season, on both metrics")
    wins = {"mae": 0, "rwre": 0}
    total = 0
    worst = {"mae": -1e9, "rwre": -1e9}
    for league in d.LEAGUES:
        for season in m.predictable_seasons():
            realised = d.realised_season(season, league)
            fitted = m.fit(season, league)
            ours = m.project(season, league, fitted=fitted)
            lagged = m.baseline(season, league)
            members = d.common_members({"a": ours, "b": lagged}, realised)
            scores = {
                label: d.dual(
                    label, predicted, realised, league, unit="per_game",
                    predicted_unit="per_game", pool="common", members=members,
                )
                for label, predicted in (("ours", ours), ("lagged", lagged))
            }
            total += 1
            for key, value in (
                ("mae", scores["ours"].points["ALL"].mae - scores["lagged"].points["ALL"].mae),
                ("rwre", scores["ours"].rwre - scores["lagged"].rwre),
            ):
                if value < 0:
                    wins[key] += 1
                worst[key] = max(worst[key], value)
    print(f"  league-seasons measured: {total}")
    print(f"  ours beats lagged on points error: {wins['mae']}/{total}   "
          f"worst single result {worst['mae']:+.4f}")
    print(f"  ours beats lagged on rank error:   {wins['rwre']}/{total}   "
          f"worst single result {worst['rwre']:+.4f}")
    print("  NOT independent -- the same players and seasons drive all three leagues. This count")
    print("  cannot become a p-value. It can falsify, and it does not.")


def paired_t(a: list[float], b: list[float]) -> tuple[float, float]:
    deltas = [x - y for x, y in zip(a, b, strict=True)]
    mean = statistics.mean(deltas)
    if len(deltas) < 2:
        return (float("nan"), mean)
    sd = statistics.stdev(deltas)
    if sd == 0:
        return (float("inf") if mean else 0.0, mean)
    return (mean / (sd / len(deltas) ** 0.5), mean)


def main() -> int:
    print("S8 PHASE 2 -- audible's own projection")
    print(f"target: realised per-game production. leagues {d.LEAGUES}")
    print(f"outcome side pass_yards='raw' (the corrected measure). window "
          f"{rank.SEASONS_BY_ARM['ffa']}")
    declarations()
    for league in d.LEAGUES:
        coverage(league)
        fits(league)
        against_baselines(league)
    consistency()
    injections("espn_green_hope")
    return 0


if __name__ == "__main__":
    sys.exit(main())
