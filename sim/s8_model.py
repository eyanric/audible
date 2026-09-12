"""S8 phase 2 -- audible's own projection, built from outcomes and advanced metrics alone.

    uv run python -m sim.s8_phase2 > sim/runs/s8-phase2.txt

WHY THIS EXISTS. Every prior experiment in this project was conditional on somebody else's
projection: does this signal add to it, does this transform reshape it, does this blend beat it.
Seventeen signals, four transform shapes, four thousand board searches, and the nulls all had one
explanation -- the projection already prices the signal. A consensus forecaster knows a receiver's
target share, so adding target share double-counts it. That explanation only holds while the
projection is there. This removes it.

NO CONSENSUS PROJECTION IS AN INPUT. Not FFA, not ESPN, not Sleeper, not ECR, not ADP, and not
`sim/projection.py`, which is B4's plain projection and is a projection. Every feature below is
either a realised outcome from a prior season or a charted/administrative fact -- a snap count, a
route participation, a depth-chart slot, a draft round, a contract. `assert_no_projection_inputs`
is the gate and it names the modules that are forbidden.

WHAT IT PREDICTS. Realised per-game production under one league's rulebook. Per game, not per
season, because attrition is the largest single component of a season-total projection's error
(`sim/runs/s1-sources.md:740`: prorating ESPN by games played moves MAE 48-52 to 33-40 and bias
+11..+32 to about zero) and because a rate is the quantity a start-sit decision actually uses. The
season total is recoverable by multiplying by position-level expected games, and phase 3 reports
both units.

STRICTLY WALK-FORWARD, AND GATED. Every feature declares a season offset and every offset is at
most -1. `assert_walk_forward` checks the declarations, and `leak_check` goes further: it refits
with the target season's own outcome injected as a feature and confirms the error collapses, which
is the only way to show the harness would NOTICE a leak rather than merely that this feature list
has none.

PER POSITION. Quarterbacks, running backs, receivers and tight ends age differently, regress
differently and have different usage structures. One model with position dummies has been tried in
this project and lost.

RIDGE, AND THE PARAMETER COUNT IS REPORTED. Seven seasons will fit anything: `audible#85` searched
four thousand boards over seven effective knobs and its winner was 2.5 RWRE worse out of sample,
with a sha256 knob buying 42% of the apparent gain. So the penalty is selected leave-one-season-out
over a grid whose top end shrinks every coefficient to nothing -- the grid contains "use no
features at all", which is the ridge analogue of the lambda-0.0 requirement S7 settled on -- and
the EFFECTIVE degrees of freedom, trace((X'X + kI)^-1 X'X), is printed beside every fit.

NO NUMPY. It is not a dependency of this repo and adding a runtime dependency needs asking. The
solver is Gaussian elimination with partial pivoting over a k-by-k normal-equation system with
k around thirteen, which is small enough that the pure-Python cost is irrelevant and the
arithmetic is inspectable.

NO PLAYER-LEVEL INJURY TERM, and the cost of that is stated rather than hidden. The handoff forbids
one, and `audible#71` measured running backs missing 2.58 games against receivers' 3.29 at ADP <=
100 in 2025 -- the opposite of the folklore such a term would encode. So `prior_games` is NOT a
feature, which means the model cannot tell a player who took 90% of snaps in three games from one
who took 90% in seventeen. Availability enters only at position level, through
`s8_dual.expected_games`, and only when a rate is converted to a total.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import math
import statistics
from dataclasses import dataclass, field
from functools import lru_cache

from . import rank, residual, signals
from . import s8_dual as d

POSITIONS: tuple[str, ...] = d.POSITIONS

# Modules that hold or produce a projection. None of them may be imported by a feature.
FORBIDDEN_INPUTS: frozenset[str] = frozenset({
    "sim.arms", "sim.ffa", "sim.projection", "sim.boards", "sim.adp_join", "sim.markets",
    "sim.ffc", "sim.mfl",
})

# The penalty grid. The top end is large enough to shrink every standardised coefficient to
# effectively zero, which is "use no features" and is the ridge analogue of the lambda-0.0 that
# `audible#92` established a selection grid must contain. Reported as chosen, per position.
PENALTIES: tuple[float, ...] = (0.1, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 1000.0, 1e6)

# A player needs this many games in the prior season before his rate is used as a feature or as a
# fitting target. NOT an availability forecast -- it is a signal-to-noise floor on the INPUT. A
# one-game 40-point performance is a rate of 40 a game and it is not information about next year.
MIN_PRIOR_GAMES = 4
# Same floor on the TARGET side: fitting toward a one-game rate teaches the model noise.
MIN_TARGET_GAMES = 4


@dataclass(frozen=True, slots=True)
class Feature:
    """One predictor, with the season it is read from declared in code. G9."""

    name: str
    offset: int  # seasons before the target. MUST be <= -1.
    why: str
    league_aware: bool = False  # does it depend on the league's rulebook?


FEATURES: tuple[Feature, ...] = (
    Feature("prior_ppg", -1,
            "last season's realised per-game production under THIS league's rulebook. The single "
            "strongest predictor of next season and the thing a consensus projection anchors on.",
            league_aware=True),
    Feature("prior_ppg_2", -2,
            "the season before that. Two observations separate a level from a spike, and a "
            "consensus projection that anchors on one year cannot.",
            league_aware=True),
    Feature("ff_opp_exp", -1,
            "expected fantasy points per TEAM game from ff_opportunity: volume and situation with "
            "the conversion stripped out. THE LUCK/SKILL SPLIT, and the reason to expect this to "
            "beat prior points -- touchdowns regress and opportunity persists."),
    Feature("ff_opp_diff", -1,
            "points OVER expectation per appearance. The luck half. A negative coefficient would "
            "say the model has learned to discount it, which is the hypothesis."),
    Feature("snap_share", -1,
            "mean weekly offensive snap share. Playing time leads the box score."),
    Feature("target_share", -1, "mean weekly share of team targets."),
    Feature("ay_share", -1,
            "mean weekly share of team air yards. Separates a boom receiver from a possession "
            "receiver at equal target share."),
    Feature("route_share", -1,
            "share of the team's charted PASS plays the player was on the field for. Not routes "
            "run -- no pinned file has that. See signals.route_share and the 2023 schema break."),
    Feature("depth_slot", -1, "the team's own declared depth position. A role statement."),
    Feature("draft_capital", -1,
            "draft round, negated so it increases with capital. Where the market with the most "
            "information placed him before anyone priced his fantasy role."),
    Feature("contract", -1, "average annual value as a share of the cap. What the team paid."),
    Feature("age", -1, "age at the season opener, negated. The aging curve."),
    Feature("experience", -1, "seasons since the draft. Vintage, done as arithmetic."),
)

FEATURE_NAMES: tuple[str, ...] = tuple(f.name for f in FEATURES)


def assert_walk_forward() -> None:
    """G9, on the declarations. Every feature must read a season strictly before the target."""
    bad = [f.name for f in FEATURES if f.offset > -1]
    if bad:
        raise ValueError(
            f"these features read the target season or later, which is a leak: {bad}"
        )


def assert_no_projection_inputs() -> None:
    """The hard stop: no consensus projection may reach the model. Checked on this module.

    Import-level rather than by inspection of values, because a projection that arrives as a
    number is indistinguishable from any other number by the time it is a feature.
    """
    import sys

    module = sys.modules[__name__]
    imported = {
        value.__name__ for value in vars(module).values()
        if getattr(value, "__name__", "").startswith("sim.")
    }
    leaked = imported & FORBIDDEN_INPUTS
    if leaked:
        raise ValueError(f"a projection source reached the model: {sorted(leaked)}")


# --- the features ---------------------------------------------------------------------------


@lru_cache(maxsize=64)
def _birth_and_draft() -> tuple[dict[str, dt.date], dict[str, int]]:
    """Age and draft year from `ff_playerids`, which is free, pinned and NOT the FFA export.

    G12 IS SATISFIED BY AVOIDANCE HERE, AND THAT IS WORTH SAYING PRECISELY. The Unix-epoch
    birthdate sentinel `audible#92` found -- 7,723 of 177,885 rows at 1970-01-01, peaking at 14.4%
    in 2021 -- is a defect in the FFA WEEKLY EXPORT. `ff_playerids` carries zero epoch values;
    measured, it has 1,215 NULL birthdates of 12,492 instead, which is an honest absence. So this
    model reads the source without the sentinel and reports the null rate, rather than inheriting
    a defect and then correcting it.
    """
    import polars as pl

    frame = pl.read_parquet(
        rank.CACHE / "nflverse" / "ff_playerids.parquet",
        columns=["gsis_id", "birthdate", "draft_year"],
    )
    births: dict[str, dt.date] = {}
    drafts: dict[str, int] = {}
    for row in frame.iter_rows(named=True):
        gsis = row["gsis_id"]
        if not gsis:
            continue
        raw = row["birthdate"]
        if raw is not None:
            text = str(raw)[:10]
            if not text.startswith("1970-01-01"):
                with contextlib.suppress(ValueError):
                    births[gsis] = dt.date.fromisoformat(text)
        year = row["draft_year"]
        if year is not None:
            with contextlib.suppress(TypeError, ValueError):
                drafts[gsis] = int(year)
    return births, drafts


@dataclass(slots=True)
class FeatureTable:
    """One target season's features, plus the coverage that produced them."""

    season: int
    league_key: str
    rows: dict[str, dict[str, float]] = field(default_factory=dict)
    position: dict[str, str] = field(default_factory=dict)
    present: dict[str, int] = field(default_factory=dict)  # feature -> players with a value
    null_birthdate: int = 0


@lru_cache(maxsize=128)
def build_features(season: int, league_key: str) -> FeatureTable:
    """Every feature for every player who could be projected for *season*. Season-1 and earlier.

    CACHED, so the returned table is SHARED. Callers must treat it as read-only; every caller in
    this module copies a row before adding to it.

    A player enters if he has a prior-season realised rate over `MIN_PRIOR_GAMES` games. That is
    the universe a from-scratch projection can speak about at all: without a prior season there is
    nothing here to read, which is the rookie problem and is reported rather than papered over.
    """
    assert_walk_forward()
    table = FeatureTable(season=season, league_key=league_key)
    prior = d.realised_season(season - 1, league_key)
    prior_2 = None
    if season - 2 in rank.SEASONS_BY_ARM["ffa"]:
        prior_2 = d.realised_season(season - 2, league_key)

    facts = residual.prior_facts(season)
    try:
        routes = signals.route_share(season)
    except rank.PreflightError:
        routes = {}
    try:
        depth = signals.depth_slot(season)
    except rank.PreflightError:
        depth = {}
    try:
        contracts = signals.contract_value(season)
    except rank.PreflightError:
        contracts = {}
    try:
        opp_exp = signals.ff_opportunity_prior("total_fantasy_points_exp", season, False)
        opp_diff = signals.ff_opportunity_prior("total_fantasy_points_diff", season, True)
    except rank.PreflightError:
        opp_exp, opp_diff = {}, {}
    rounds = residual.draft_round()
    births, drafts = _birth_and_draft()
    opener = dt.date(season, 9, 8)

    for pid, rate in prior.per_game.items():
        if prior.games.get(pid, 0) < MIN_PRIOR_GAMES:
            continue
        pos = prior.position.get(pid)
        if pos not in POSITIONS:
            continue
        row: dict[str, float] = {"prior_ppg": rate}
        if prior_2 is not None and prior_2.games.get(pid, 0) >= MIN_PRIOR_GAMES:
            row["prior_ppg_2"] = prior_2.per_game[pid]
        held = facts.get(pid, {})
        for source, name in (
            ("prior_snap_share", "snap_share"),
            ("prior_tgt_share", "target_share"),
            ("prior_ay_share", "ay_share"),
        ):
            if source in held:
                row[name] = float(held[source])
        if pid in opp_exp:
            row["ff_opp_exp"] = opp_exp[pid]
        if pid in opp_diff:
            row["ff_opp_diff"] = opp_diff[pid]
        if pid in routes:
            row["route_share"] = routes[pid]
        if pid in depth:
            row["depth_slot"] = depth[pid]
        if pid in contracts:
            row["contract"] = contracts[pid]
        if pid in rounds:
            row["draft_capital"] = -float(rounds[pid])
        born = births.get(pid)
        if born is not None:
            row["age"] = -((opener - born).days / 365.25)
        else:
            table.null_birthdate += 1
        drafted = drafts.get(pid)
        if drafted is not None and 1930 < drafted <= season:
            row["experience"] = float(season - drafted)
        table.rows[pid] = row
        table.position[pid] = pos
    for name in FEATURE_NAMES:
        table.present[name] = sum(1 for row in table.rows.values() if name in row)
    return table


def target(season: int, league_key: str) -> dict[str, float]:
    """Realised per-game production for *season*, the thing being predicted."""
    realised = d.realised_season(season, league_key)
    return {
        pid: value for pid, value in realised.per_game.items()
        if realised.games.get(pid, 0) >= MIN_TARGET_GAMES
    }


# --- ridge, in pure Python -------------------------------------------------------------------


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting. k is about thirteen; this is not a hot loop."""
    n = len(vector)
    augmented = [[*row, vector[i]] for i, row in enumerate(matrix)]
    for column in range(n):
        pivot = max(range(column, n), key=lambda r: abs(augmented[r][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            raise ValueError(f"singular normal-equation system at column {column}")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        for row in range(column + 1, n):
            factor = augmented[row][column] / divisor
            if factor:
                for k in range(column, n + 1):
                    augmented[row][k] -= factor * augmented[column][k]
    out = [0.0] * n
    for row in range(n - 1, -1, -1):
        total = augmented[row][n] - sum(
            augmented[row][c] * out[c] for c in range(row + 1, n)
        )
        out[row] = total / augmented[row][row]
    return out


def _invert(matrix: list[list[float]]) -> list[list[float]]:
    n = len(matrix)
    columns = []
    for j in range(n):
        unit = [1.0 if i == j else 0.0 for i in range(n)]
        columns.append(_solve([row[:] for row in matrix], unit))
    return [[columns[j][i] for j in range(n)] for i in range(n)]


@dataclass(frozen=True, slots=True)
class Ridge:
    """A fitted per-position model, with everything needed to score a new season."""

    position: str
    names: tuple[str, ...]
    means: tuple[float, ...]
    sds: tuple[float, ...]
    coefficients: tuple[float, ...]
    intercept: float
    penalty: float
    n: int
    effective_params: float

    def predict_one(self, row: dict[str, float]) -> float:
        total = self.intercept
        for name, mean, sd, beta in zip(
            self.names, self.means, self.sds, self.coefficients, strict=True
        ):
            if not sd:
                continue
            # A MISSING FEATURE IS THE FIT-SET MEAN, which standardises to exactly 0.0 and so
            # contributes nothing. Not an imputed guess: "no information" is the honest encoding,
            # and the per-feature coverage is reported so the reader knows how often it happens.
            value = row.get(name, mean)
            total += beta * (value - mean) / sd
        return total


def fit_ridge(
    rows: list[dict[str, float]], targets: list[float], position: str, penalty: float,
    names: tuple[str, ...] = FEATURE_NAMES,
) -> Ridge:
    """Standardise, centre, solve (X'X + kI)b = X'y, and report the effective parameter count."""
    n = len(targets)
    if n <= len(names):
        raise ValueError(f"{position}: {n} rows for {len(names)} features; refusing to fit")
    means: list[float] = []
    sds: list[float] = []
    for name in names:
        values = [row[name] for row in rows if name in row]
        mean = statistics.mean(values) if values else 0.0
        sd = statistics.stdev(values) if len(values) > 1 else 0.0
        means.append(mean)
        sds.append(sd)

    design = [
        [
            ((row.get(name, means[j]) - means[j]) / sds[j]) if sds[j] else 0.0
            for j, name in enumerate(names)
        ]
        for row in rows
    ]
    y_mean = statistics.mean(targets)
    centred = [value - y_mean for value in targets]

    k = len(names)
    gram = [[sum(design[i][a] * design[i][b] for i in range(n)) for b in range(k)]
            for a in range(k)]
    rhs = [sum(design[i][a] * centred[i] for i in range(n)) for a in range(k)]
    penalised = [
        [gram[a][b] + (penalty if a == b else 0.0) for b in range(k)] for a in range(k)
    ]
    beta = _solve([row[:] for row in penalised], rhs)
    # trace((X'X + kI)^-1 X'X). The effective number of parameters the penalty leaves standing.
    inverse = _invert([row[:] for row in penalised])
    effective = sum(
        sum(inverse[a][b] * gram[b][a] for b in range(k)) for a in range(k)
    )
    return Ridge(
        position=position, names=names, means=tuple(means), sds=tuple(sds),
        coefficients=tuple(beta), intercept=y_mean, penalty=penalty, n=n,
        effective_params=effective,
    )


@dataclass(frozen=True, slots=True)
class Fit:
    """Every position's model for one target season, and how the penalty was chosen."""

    season: int
    league_key: str
    models: dict[str, Ridge]
    fit_seasons: tuple[int, ...]
    chosen: dict[str, float]
    skipped: dict[str, str] = field(default_factory=dict)


def _training(
    seasons: tuple[int, ...], league_key: str, position: str,
) -> tuple[list[dict[str, float]], list[float], list[int]]:
    rows: list[dict[str, float]] = []
    values: list[float] = []
    which: list[int] = []
    for season in seasons:
        table = build_features(season, league_key)
        outcome = target(season, league_key)
        for pid, row in table.rows.items():
            if table.position.get(pid) == position and pid in outcome:
                rows.append(row)
                values.append(outcome[pid])
                which.append(season)
    return rows, values, which


def fit(season: int, league_key: str, *, names: tuple[str, ...] = FEATURE_NAMES) -> Fit:
    """Fit every position on seasons STRICTLY BEFORE *season*, penalty chosen leave-one-out.

    G7. The penalty is selected by leaving one FIT season out at a time -- never the target, which
    the model never sees -- and the grid's top end shrinks every coefficient to nothing, so "use no
    features" is a reachable choice exactly as `audible#92` established a selection grid must allow.
    """
    assert_walk_forward()
    assert_no_projection_inputs()
    usable = tuple(s for s in fittable_seasons() if s < season)
    models: dict[str, Ridge] = {}
    chosen: dict[str, float] = {}
    skipped: dict[str, str] = {}
    for position in POSITIONS:
        rows, values, which = _training(usable, league_key, position)
        if len(rows) <= len(names) + 1:
            skipped[position] = f"{len(rows)} training rows for {len(names)} features"
            continue
        folds = sorted(set(which))
        if len(folds) < 2:
            # Nothing to hold out. Use the strongest penalty, which is the most conservative
            # choice available rather than an arbitrary one.
            best = max(PENALTIES)
        else:
            scored: list[tuple[float, float]] = []
            for penalty in PENALTIES:
                errors: list[float] = []
                for held in folds:
                    inside = [i for i, s in enumerate(which) if s != held]
                    outside = [i for i, s in enumerate(which) if s == held]
                    if len(inside) <= len(names) + 1 or not outside:
                        continue
                    try:
                        model = fit_ridge(
                            [rows[i] for i in inside], [values[i] for i in inside],
                            position, penalty, names,
                        )
                    except ValueError:
                        continue
                    errors.extend(
                        abs(model.predict_one(rows[i]) - values[i]) for i in outside
                    )
                if errors:
                    scored.append((statistics.mean(errors), penalty))
            if not scored:
                skipped[position] = "no fold could be fitted"
                continue
            best = min(scored)[1]
        chosen[position] = best
        models[position] = fit_ridge(rows, values, position, best, names)
    return Fit(
        season=season, league_key=league_key, models=models, fit_seasons=usable,
        chosen=chosen, skipped=skipped,
    )


def project(season: int, league_key: str, *, fitted: Fit | None = None) -> dict[str, float]:
    """Predicted per-game production for every player the model can speak about."""
    model = fitted if fitted is not None else fit(season, league_key)
    table = build_features(season, league_key)
    out: dict[str, float] = {}
    for pid, row in table.rows.items():
        position = table.position.get(pid)
        ridge = model.models.get(position) if position else None
        if ridge is None:
            continue
        # A projection below zero is not a claim anybody would make about a rate.
        out[pid] = max(0.0, ridge.predict_one(row))
    return out


def fittable_seasons() -> tuple[int, ...]:
    """Seasons that can supply training rows: they need their own outcome AND a season-1.

    `prior_ppg_2` is allowed to be missing -- a missing feature standardises to zero -- so the
    two-seasons-back requirement constrains individual players, not whether a season is usable.
    """
    window = rank.SEASONS_BY_ARM["ffa"]
    return tuple(s for s in window if (s - 1) in window)


def predictable_seasons(*, min_fit_seasons: int = 2) -> tuple[int, ...]:
    """Seasons this model can be fitted for AND scored on. Derived, not asserted.

    A target needs its own outcome, features from season-1, and enough prior fittable seasons that
    the penalty can be chosen by leaving one out. `min_fit_seasons` is 2 because one fold cannot
    be held out of one season.
    """
    fittable = fittable_seasons()
    return tuple(
        s for s in rank.SEASONS_BY_ARM["ffa"]
        if sum(1 for f in fittable if f < s) >= min_fit_seasons
    )


# --- the leak check, which is the point of G9 -------------------------------------------------


def leak_check(season: int, league_key: str, position: str = "WR") -> tuple[float, float]:
    """Refit with the TARGET SEASON'S OWN OUTCOME as a feature. The error must collapse.

    FAILURE INJECTION 4. Asserting that the declared offsets are all <= -1 says this feature list
    has no leak; it does not say the harness would notice one. This injects the answer and
    measures what happens: if the honest error and the leaked error are similar, the harness cannot
    see a leak and no walk-forward claim it makes is worth anything.

    Returns (honest mean absolute error, leaked mean absolute error) for one position.
    """
    outcome = target(season, league_key)
    honest = fit(season, league_key)
    table = build_features(season, league_key)
    ids = [
        pid for pid in table.rows
        if table.position.get(pid) == position and pid in outcome
    ]
    if position not in honest.models or len(ids) < 10:
        return (float("nan"), float("nan"))
    honest_error = statistics.mean(
        abs(honest.models[position].predict_one(table.rows[pid]) - outcome[pid]) for pid in ids
    )

    # The leak: every row gains the season's own realised rate, in the fit seasons too.
    names = (*FEATURE_NAMES, "LEAK_target_season_outcome")
    rows: list[dict[str, float]] = []
    values: list[float] = []
    for fit_season in honest.fit_seasons:
        fit_table = build_features(fit_season, league_key)
        fit_outcome = target(fit_season, league_key)
        for pid, row in fit_table.rows.items():
            if fit_table.position.get(pid) == position and pid in fit_outcome:
                rows.append({**row, "LEAK_target_season_outcome": fit_outcome[pid]})
                values.append(fit_outcome[pid])
    leaked_model = fit_ridge(rows, values, position, min(PENALTIES), names)
    key = "LEAK_target_season_outcome"
    leaked_error = statistics.mean(
        abs(leaked_model.predict_one({**table.rows[pid], key: outcome[pid]}) - outcome[pid])
        for pid in ids
    )
    return (honest_error, leaked_error)


NOISE_DRAWS = 40


def noise_feature_check(
    season: int, league_key: str, position: str = "WR", *, draws: int = NOISE_DRAWS,
    base_seed: int = 20260912,
) -> tuple[float, list[float], list[float]]:
    """FAILURE INJECTION 2, over a DISTRIBUTION of noise draws rather than one.

    THE FIRST VERSION USED ONE DRAW AND WAS ABOUT TO PUBLISH A WRONG DISPOSITION. On seed
    20260912 the hash feature IMPROVED out-of-sample MAE at running back (2.068 -> 2.062) and at
    receiver (1.587 -> 1.573), which read as overfitting. It is not a reading at all: under the
    null that noise is noise, about half of all draws improve the error slightly by chance, and
    `audible#88` measured 5 of 18 dispositions in this project flipping on a single draw -- every
    one a false resolution. So `draws` hashes are run and the SHARE that helps is reported. Near
    half is the null. Systematically above it, with material magnitude, is overfitting.

    Returns (honest error, per-draw errors, per-draw noise coefficients).
    """
    import hashlib

    outcome = target(season, league_key)
    honest = fit(season, league_key)
    table = build_features(season, league_key)
    ids = [pid for pid in table.rows
           if table.position.get(pid) == position and pid in outcome]
    if position not in honest.models or len(ids) < 10:
        return (float("nan"), [], [])
    honest_error = statistics.mean(
        abs(honest.models[position].predict_one(table.rows[pid]) - outcome[pid]) for pid in ids
    )
    names = (*FEATURE_NAMES, "NOISE")
    errors: list[float] = []
    betas: list[float] = []
    for draw in range(draws):
        def noise(pid: str, salt: int = draw) -> float:
            digest = hashlib.sha256(f"{pid}:{base_seed}:{salt}".encode()).hexdigest()[:8]
            return (int(digest, 16) / 0xFFFFFFFF) * 2.0 - 1.0

        rows: list[dict[str, float]] = []
        values: list[float] = []
        for fit_season in honest.fit_seasons:
            fit_table = build_features(fit_season, league_key)
            fit_outcome = target(fit_season, league_key)
            for pid, row in fit_table.rows.items():
                if fit_table.position.get(pid) == position and pid in fit_outcome:
                    rows.append({**row, "NOISE": noise(pid)})
                    values.append(fit_outcome[pid])
        model = fit_ridge(rows, values, position, honest.chosen[position], names)
        errors.append(statistics.mean(
            abs(model.predict_one({**table.rows[pid], "NOISE": noise(pid)}) - outcome[pid])
            for pid in ids
        ))
        betas.append(model.coefficients[-1])
    return (honest_error, errors, betas)


def baseline(season: int, league_key: str) -> dict[str, float]:
    """LAST SEASON'S RATE, UNCHANGED. The bar any model has to clear before anything else.

    A model that cannot beat "he will do what he did" has learned nothing, and this project has
    published gains against no such baseline before. It is not a projection source -- it is the
    target variable, lagged.
    """
    prior = d.realised_season(season - 1, league_key)
    return {
        pid: value for pid, value in prior.per_game.items()
        if prior.games.get(pid, 0) >= MIN_PRIOR_GAMES
        and prior.position.get(pid) in POSITIONS
    }


def position_mean_baseline(season: int, league_key: str) -> dict[str, float]:
    """The position's own fit-set mean for everybody. The floor beneath the lagged baseline."""
    model = fit(season, league_key)
    table = build_features(season, league_key)
    return {
        pid: model.models[pos].intercept
        for pid, pos in table.position.items()
        if pos in model.models
    }


def describe(model: Ridge) -> str:
    """One line per fitted position: penalty, effective parameters, and the live coefficients."""
    live = sorted(
        (
            (name, beta)
            for name, beta in zip(model.names, model.coefficients, strict=True)
            if abs(beta) > 0.005
        ),
        key=lambda pair: -abs(pair[1]),
    )
    terms = "  ".join(f"{name} {beta:+.3f}" for name, beta in live[:8])
    return (
        f"{model.position}  n {model.n:4d}  penalty {model.penalty:>7g}  "
        f"eff_params {model.effective_params:5.2f}/{len(model.names)}  "
        f"intercept {model.intercept:6.3f}\n      {terms}"
    )


def r_squared(predicted: dict[str, float], outcome: dict[str, float]) -> float:
    """Within-position R^2 is computed by the caller; this is the pooled one, for reference."""
    shared = [pid for pid in predicted if pid in outcome]
    if len(shared) < 3:
        return float("nan")
    mean = statistics.mean(outcome[pid] for pid in shared)
    total = sum((outcome[pid] - mean) ** 2 for pid in shared)
    residual_ss = sum((outcome[pid] - predicted[pid]) ** 2 for pid in shared)
    return 1.0 - residual_ss / total if total > 0 else float("nan")


def is_finite(value: float) -> bool:
    return not (math.isnan(value) or math.isinf(value))
