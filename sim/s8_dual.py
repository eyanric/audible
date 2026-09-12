"""S8 phase 1 -- score a projection on BOTH metrics, and get the units right.

Every prior session in this project measured rank error alone. Every published projection study
measures points error. Those are different questions, and two handoffs have compared a rank
conclusion to a points conclusion as though they were the same one: `audible#84` found ESPN
"never worst" on rank while the study it cited put ESPN last on points. This module exists so
that S8 never has to caveat a comparison again.

  POINTS ERROR -- mean absolute error, per position, per season. Comparable to published work.
  RANK ERROR   -- round-weighted rank error, symmetric indexing, `audible#85`/`#88`. What a
                  draft board is actually used for.

`audible.backtest.metrics.mae` is imported rather than reimplemented. This project has shipped
four defects where two code paths decided the same question, so there is one MAE in the repo and
this is not a second one.


THE UNITS TRAP, AND IT IS THE WHOLE REASON THIS FILE IS LONG
------------------------------------------------------------
A consensus projection is a SEASON TOTAL. Realised per-game production is a RATE. Subtracting
one from the other produces a number with no meaning, and it would look plausible -- a 200-point
projection against a 12-point-per-game outcome reads as an MAE of 188 and nothing in the
arithmetic complains.

So every figure here is stamped with its unit and the two are never mixed:

  `season_total`  projected season points against realised season points. The unit the
                  50-80 band is quoted in; it cannot be per-game, because 60 points of error on
                  a 12-point-per-game receiver would be five times his entire output.

                  AND THE 50-80 BAND IS NOT AN INDUSTRY QUALITY BENCHMARK. It is this repo's
                  own T3 CONTAMINATION TEST -- `sim/runs/s1-sources.md:18` reads "MAE vs actuals
                  50-80 is the honest band. LOWER MEANS CONTAMINATED", because a projection
                  quietly overwritten mid-season scores too well. It is measured over TOP-40-
                  PER-POSITION pools, per position, and tight end already runs below it
                  legitimately (37.8-48.5). A low MAE over a different pool is not a win against
                  it and must never be reported as one.
  `per_game`      projected points per game played against realised points per game played.
                  What `audible#83` argued for and what S8 phase 2 predicts directly. Roughly
                  a seventeenth of the season-total figure, so a per-game MAE compared against
                  the 50-80 band would read as a spectacular and entirely fictional win.

CONVERTING A SEASON TOTAL TO A RATE IS WHERE THE LEAK LIVES, AND THE FIRST VERSION OF THIS FILE
CONVERTED IT THE WRONG WAY. `audible#83` PRORATED DOWN -- it multiplied each season-total
projection by `games_played / 17` and compared the result to the realised season total, which is
a `season_total` operation and is `prorate_by_games` here. MAE collapsed from 53-63 to 34-43 and
bias went from +25.4 to -6.8 (`sim/runs/s1-sources.md:740`). DIVIDING the projection by games
played is a different and much worse operation: a player who appeared twice gets his 200-point
projection turned into 100 points a game, and measured that way "hindsight" looks worse than the
forecast. Both directions are reported so the distinction is on the page.

Either way it uses the outcome to condition the prediction, so it is a CEILING on what perfect
availability forecasting would buy, never a score. The forecastable conversion is
`expected_games`, a POSITION-LEVEL mean over strictly prior seasons, which is what the S8 handoff
permits and is leak-free by construction.


THE POOL IS AN ARGUMENT, NOT A DEFAULT
--------------------------------------
MAE over every joined player flatters everybody: most of the pool is deep bench players
projected near zero who realise near zero, and a few hundred true zeros drag every arm's mean
down together. MAE over each arm's OWN top-N is not comparable across arms, because the arms
then get different player sets. So:

  `common`   the players EVERY arm being compared projects, intersected with those who have a
             realised season. One set, every arm scored on it. THE PRIMARY for cross-arm work.
  `own`      each arm's own top-N by position, N from `rank.position_pool_sizes`. Reported
             beside it, and never used to rank two arms against each other.
  `all`      every joined player with at least one realised game. The honest absolute number for
             a single projection, and the one to quote for "how well does this predict".

AN INHERITED DEFECT IN THE OUTCOME MEASURE, FOUND BY THE PHASE-1 REVIEW
----------------------------------------------------------------------
`rank.realised_per_game` truncates passing yards to whole 25-yard units via
`roundtrip.bucket25` and then pays the league's per-RAW-YARD weight on the truncated figure.
All three leagues score `pass_yd = 0.04` per raw yard, and `leagues/espn_danger_zone.toml:95`
already warns about this exact pair: "This league scores statId 3 (RAW passing yards, 0.04/yd);
DDAFFL scores statId 8 (25-yard buckets, 1.0 each)." The outcome measure is paying the raw-yard
price for the bucketed quantity.

MEASURED, danger_zone 2024, players with 10+ games: quarterbacks are understated by 6.848 points
a season on average (0.482 a game, max 10.00). Running backs, receivers and tight ends move by
0.03 or less, because they barely throw. And `sim/arms.py` does NOT bucket -- it scores the
projection with the raw weight -- so the projection side and the outcome side have been using
two different rulebooks at quarterback, which shows up as a projection that looks 6.85 points too
hot at QB in every arm, every season, in every number this project has published.

`pass_yards="raw"` is therefore the DEFAULT here and the correction is applied as one named term
on top of `rank.realised_per_game` rather than by rewriting the scoring loop -- there is still one
scorer. `pass_yards="bucketed"` reproduces the inherited measure exactly, so S8's numbers can be
compared with the standing bars, which are all on the bucketed one. Both are reported.

NOT FIXED IN `rank.py`, deliberately: about forty committed gates pin values computed on the
bucketed measure and every published number in S2 through S7 sits on it. Changing it is a
project-wide re-baseline, not an S8 edit, and doing it quietly inside this session would silently
invalidate the bars this session is measured against.

WHAT IS DELIBERATELY NOT HERE. No adjudication, no floor, no p-value. This module measures; it
does not decide. `sim/s7_phase2.py` owns the reference-set machinery and S8 imports it rather
than growing a second copy.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from . import rank, room

POSITIONS: tuple[str, ...] = rank.SCOREABLE  # QB RB WR TE
LEAGUES: tuple[str, ...] = rank.LEAGUES

# The two units a points error can be quoted in. Never mixed, always stamped.
UNITS: tuple[str, ...] = ("season_total", "per_game")

# Which player set a points error is computed over. See the module docstring.
POOLS: tuple[str, ...] = ("common", "own", "all")

# A player with no realised game has no rate to be wrong about, and scoring him as a zero would
# reward a projection for players who did not play and punish one that correctly projected a
# rookie who was never activated. Excluded from every points figure, counted in `dropped_no_game`.
MIN_GAMES = 1

# How passing yards are paid on the OUTCOME side. See the module docstring.
PASS_YARD_MODES: tuple[str, ...] = ("raw", "bucketed")


@dataclass(frozen=True, slots=True)
class Realised:
    """One season's outcome, in both units, with the games that connect them."""

    season: int
    league_key: str
    per_game: dict[str, float]
    totals: dict[str, float]
    games: dict[str, int]
    position: dict[str, str]

    def on(self, unit: str) -> dict[str, float]:
        if unit == "season_total":
            return self.totals
        if unit == "per_game":
            return self.per_game
        raise ValueError(f"unknown unit {unit!r}; expected one of {UNITS}")


def _pass_yard_correction(season: int, league_key: str) -> dict[str, float]:
    """Per-player season points the bucketed outcome measure fails to pay. See the docstring.

    `weight * (raw_yards - bucket25(raw_yards))`, summed over the player's regular-season rows.
    One term, added on top of `rank.realised_per_game`, so `score_stat_line` remains the only
    scorer in the path and this cannot disagree with it about anything else.
    """
    import polars as pl

    from .roundtrip import bucket25

    config = rank.league(league_key)
    frame = (
        pl.read_parquet(rank.CACHE / "nflverse" / f"player_stats_{season}.parquet")
        .filter(pl.col("season_type") == "REG")
        .select(["player_id", "position", "passing_yards"])
        .fill_null(0)
    )
    weights: dict[str, float] = {}
    out: dict[str, float] = {}
    for row in frame.iter_rows(named=True):
        pos = room.canon_position(str(row.get("position") or ""))
        if pos not in POSITIONS:
            continue
        weight = weights.get(pos)
        if weight is None:
            weight = float(dict(config.scoring_for(pos)).get("pass_yd", 0.0))
            weights[pos] = weight
        if not weight:
            continue
        yards = float(row.get("passing_yards") or 0.0)
        gap = yards - bucket25(yards)
        if gap:
            pid = str(row["player_id"])
            out[pid] = out.get(pid, 0.0) + weight * gap
    return out


def realised_season(
    season: int, league_key: str, *, pass_yards: str = "raw",
) -> Realised:
    """`rank.realised_per_game` in both units, with the bucketing defect corrected by default.

    The totals are per_game * games, not a second summation of the weekly rows: a second
    summation would be a second scoring path for one quantity, which is the shape of four shipped
    defects in this project. VERIFIED by the phase-1 review against an independently written
    scorer over all 589 danger_zone 2024 players -- max absolute difference 5.68e-14.

    *pass_yards* selects the rulebook on the outcome side. `raw` is correct and is the default;
    `bucketed` reproduces the inherited measure every standing number in this project sits on.
    """
    if pass_yards not in PASS_YARD_MODES:
        raise ValueError(f"unknown pass_yards {pass_yards!r}; expected one of {PASS_YARD_MODES}")
    real = rank.realised_per_game(season, league_key)
    per_game = dict(real.per_game)
    if pass_yards == "raw":
        correction = _pass_yard_correction(season, league_key)
        for pid, extra in correction.items():
            games = real.games.get(pid, 0)
            if pid in per_game and games:
                per_game[pid] += extra / games
    totals = {pid: value * real.games[pid] for pid, value in per_game.items()}
    return Realised(
        season=season, league_key=league_key, per_game=per_game, totals=totals,
        games=dict(real.games), position=dict(real.position),
    )


@dataclass(frozen=True, slots=True)
class PointsError:
    """A points error for one position (or the pool as a whole), in one stated unit."""

    unit: str
    pool: str
    position: str  # "ALL" for the pooled figure
    n: int
    mae: float
    rmse: float
    bias: float  # mean(predicted - realised). Positive means the projection runs hot.
    predicted_mean: float
    realised_mean: float
    spearman: float  # within this position, so it is not flattered by cross-position spread


def _metrics(pairs: list[tuple[float, float]]) -> tuple[float, float, float, float, float, float]:
    from audible.backtest.metrics import mae as _mae
    from audible.backtest.metrics import rmse as _rmse
    from audible.backtest.metrics import spearman as _spearman

    predicted = [p for p, _r in pairs]
    realised = [r for _p, r in pairs]
    return (
        _mae(predicted, realised),
        _rmse(predicted, realised),
        statistics.mean(p - r for p, r in pairs),
        statistics.mean(predicted),
        statistics.mean(realised),
        _spearman(predicted, realised),
    )


def check_points_scoreable(label: str, loaded: Any) -> None:
    """An arm whose "points" are ordinals may not be scored on points. THE REVIEW FOUND THIS.

    Phase 1 claimed ecr "returns an order and no points", so it needed no guard. `sim/arms.py:240`
    actually sets `out.points = {pid: float(-i) for i, pid in enumerate(order)}` -- 647 populated
    values of 0.0, -1.0, -2.0 and down. `points_error` scored them happily and returned MAE
    346.70, which is exactly the plausible-looking meaningless number this module exists to
    prevent, on the one arm the text said was safe because of a property it does not have.

    The real marker is `ArmSeason.order`, which only a ranks-only loader sets.
    """
    if getattr(loaded, "order", None) is not None:
        raise ValueError(
            f"{label} is a RANKS-ONLY source: its `points` are negative ordinals, not points, "
            "so a points error over them is meaningless (measured: MAE 346.70 for ecr 2024). "
            "Score it on rank error only."
        )


def check_unit(predicted_unit: str, unit: str) -> None:
    """A prediction in one unit may never be scored against an outcome in another.

    THIS GATE CAUGHT ITSELF ON ITS FIRST RUN. Scoring FFA's season-total projection against the
    2024 per-game outcome for green_hope produced MAE 76.513 with bias +76.441 -- the projection
    "wrong" by very nearly its own magnitude, because a 200-point season total was being
    subtracted from a 12-point rate. Nothing in the arithmetic complains and the number looks
    like a result. So the caller states which unit its numbers are in and a mismatch raises.
    """
    if predicted_unit not in UNITS:
        raise ValueError(f"unknown predicted_unit {predicted_unit!r}; expected one of {UNITS}")
    if unit not in UNITS:
        raise ValueError(f"unknown unit {unit!r}; expected one of {UNITS}")
    if predicted_unit != unit:
        raise ValueError(
            f"unit mismatch: the prediction is in {predicted_unit!r} and the outcome in "
            f"{unit!r}. Convert first and say which conversion: `to_per_game` divides by "
            "POSITION-LEVEL expected games and is forecastable, `per_game_hindsight` divides "
            "by games actually played and is a CEILING that uses the outcome. Nothing here "
            "substitutes a conversion silently."
        )


def points_error(
    predicted: dict[str, float],
    realised: Realised,
    *,
    unit: str,
    predicted_unit: str,
    pool: str,
    position: dict[str, str] | None = None,
    members: set[str] | None = None,
    league_key: str | None = None,
    top_n: int | None = None,
) -> dict[str, PointsError]:
    """Per-position points error, plus an "ALL" pooled row. Position comes from *position*.

    *position* is WHOSE position map to group by, and it matters: FFA and nflverse disagree.
    `00-0033357` is an FFA quarterback and an nflverse tight end, and alone he produced 11 QB
    rank flips in one week of `audible#92`. Default is the REALISED (nflverse) map, because the
    outcome is what defines the position a player is being judged at; pass the projection's own
    map to group the other way and say which in the report.

    *members* restricts the pool. `pool="common"` expects the caller to pass the intersection.
    """
    check_unit(predicted_unit, unit)
    if pool not in POOLS:
        raise ValueError(f"unknown pool {pool!r}; expected one of {POOLS}")
    grouping = position if position is not None else realised.position
    outcome = realised.on(unit)

    # `pid in outcome` ALREADY IMPLIES games >= 1: `rank.realised_per_game` only emits a rate for
    # players with a game. The review measured the extra `games >= MIN_GAMES` clause that used to
    # sit here as unreachable -- zero players in the outcome dict fall below it -- and deleting it
    # changed nothing, which made the gate named for it vacuous. The two real exclusions are
    # stated instead: a player with no outcome, and a player the grouping does not place.
    eligible = [pid for pid in predicted if pid in outcome and pid in grouping]
    if members is not None:
        eligible = [pid for pid in eligible if pid in members]
    if pool == "own":
        # *top_n* overrides the config sizes so an external pool definition can be reproduced
        # exactly. `sim/runs/s1-sources.md`'s band is top-40 per position, which is not any
        # league's config size, and comparing against a band means using the band's own pool.
        if top_n is None and league_key is None:
            raise ValueError('pool="own" needs league_key or top_n to size each position')
        sizes = (
            dict.fromkeys(POSITIONS, top_n) if top_n is not None
            else rank.position_pool_sizes(league_key)  # type: ignore[arg-type]
        )
        kept: list[str] = []
        for pos in POSITIONS:
            at_pos = sorted(
                (pid for pid in eligible if grouping.get(pid) == pos),
                key=lambda pid: (-predicted[pid], pid),
            )
            kept.extend(at_pos[: sizes.get(pos, 0)])
        eligible = kept

    out: dict[str, PointsError] = {}
    for pos in (*POSITIONS, "ALL"):
        block = [
            (predicted[pid], outcome[pid]) for pid in eligible
            if pos == "ALL" or grouping.get(pid) == pos
        ]
        if len(block) < 3:
            continue
        mae_, rmse_, bias_, pmean, rmean, rho = _metrics(block)
        out[pos] = PointsError(
            unit=unit, pool=pool, position=pos, n=len(block), mae=mae_, rmse=rmse_,
            bias=bias_, predicted_mean=pmean, realised_mean=rmean, spearman=rho,
        )
    return out


# --- the rank half, which already exists and is reused rather than rebuilt -------------------


def rank_error(
    predicted: dict[str, float],
    realised: Realised,
    league_key: str,
    *,
    position: dict[str, str] | None = None,
    indexing: str = "symmetric",
) -> Any:
    """Round-weighted rank error for a projection, seasonal, symmetric indexing.

    THE BOARD AND THE OUTCOME ARE BOTH PUT THROUGH VORP, which is the invariant `audible#85`'s
    G1 caught being violated: a VORP-ordered board scored against points-ordered outcomes gave
    the PERFECT board an error of 13.99 instead of 0, because VORP and points agree within a
    position and disagree across positions by exactly the replacement level.
    """
    # ONE MAP ON BOTH SIDES. Phase 1 built the board on the arm's own position map and the
    # outcome on nflverse's; the review measured the resulting inconsistency at +0.099 rwre for
    # ffa danger_zone 2024, about a tenth of that league's arm-to-arm gap. Small, but it is a
    # comparison of two different groupings and there is no reason to run it.
    grouping = position if position is not None else realised.position
    board = rank.vorp_order(predicted, grouping, league_key)
    outcome = rank.realised_vorp(
        rank.Realised(
            season=realised.season, league_key=league_key, per_game=realised.per_game,
            games=realised.games, position=realised.position,
        )
    )
    pool = [pid for pid in board if pid in outcome]
    return rank.score_board(
        pool, outcome, teams=int(rank.league(league_key).num_teams),
        pool_size=min(rank.pool_size_for(league_key), len(pool)),
        position=grouping, indexing=indexing,
        position_pool=rank.position_pool_sizes(league_key),
    )


@dataclass(frozen=True, slots=True)
class DualScore:
    """One (projection, season, league) cell on both metrics. G2's unit of reporting."""

    label: str
    season: int
    league_key: str
    points: dict[str, PointsError]  # keyed by position, plus "ALL"
    rwre: float
    spearman: float
    top24_hit: float
    per_position_rwre: dict[str, float]
    pool_size: int
    n_ranked: int
    unjoined: int  # in the prediction, not in the outcome. NOT "played zero games" -- see `dual`.
    notes: list[str] = field(default_factory=list)


def dual(
    label: str,
    predicted: dict[str, float],
    realised: Realised,
    league_key: str,
    *,
    unit: str,
    predicted_unit: str | None = None,
    pool: str = "all",
    position: dict[str, str] | None = None,
    members: set[str] | None = None,
    top_n: int | None = None,
) -> DualScore:
    """Both metrics for one projection. Neither is computed without the other -- that is G2.

    *predicted_unit* defaults to *unit*, which is the "I have already converted" case. It is a
    separate argument so that the mismatch is expressible and therefore refusable; see
    `check_unit` for the number that made it necessary.
    """
    errors = points_error(
        predicted, realised, unit=unit, predicted_unit=predicted_unit or unit, pool=pool,
        position=position, members=members, league_key=league_key, top_n=top_n,
    )
    score = rank_error(predicted, realised, league_key, position=position)
    # WHAT THIS COUNTS, stated because the previous name lied about it. A player the prediction
    # covers who has no realised season at all: he never played, or the join missed him. It is
    # NOT "played zero games", which is unrepresentable -- `rank.realised_per_game` emits no rate
    # for a player with no game, so such a player is absent rather than present with games == 0.
    unjoined = sum(1 for pid in predicted if pid not in realised.per_game)
    return DualScore(
        label=label, season=realised.season, league_key=league_key, points=errors,
        rwre=score.rwre, spearman=score.spearman, top24_hit=score.top24_hit,
        per_position_rwre=dict(score.per_position), pool_size=score.pool_size,
        n_ranked=score.n, unjoined=unjoined,
    )


# --- availability, at position level only ----------------------------------------------------


def expected_games(
    season: int, league_key: str, *, positions: tuple[str, ...] = POSITIONS,
    startable_only: bool = True, rank_by: str = "season_total",
) -> dict[str, float]:
    """Mean games played per position, over seasons STRICTLY BEFORE *season*. Walk-forward.

    POSITION LEVEL AND NOT PLAYER LEVEL, deliberately. `audible#71` measured running backs
    missing 2.58 games against receivers' 3.29 at ADP <= 100 in 2025 -- the opposite of the
    folklore a player-level durability term would encode. The S8 handoff forbids a player-level
    injury term and this is the permitted form.

    *startable_only* IS THE DIFFERENCE BETWEEN A USABLE DENOMINATOR AND A MEANINGLESS ONE, and
    two versions of this function got it wrong before this one. Averaged over everyone with a row,
    the 2024 estimate reads QB 7.94 games -- the pool is full of third-string quarterbacks who
    appeared twice, and dividing a starter's 300-point projection by 7.94 claims 38 a game.

    Selecting the config-sized top N by per-game RATE was the second attempt and the review
    measured it as biased DOWNWARD: a rate admits small-sample players, so 2021's QB top-18 held
    a one-game quarterback and 2023's held three at five games or fewer, and the estimate came in
    12-19% below a games-based pool (2024 green_hope QB 13.61 by rate against 16.06 by games).
    A projection divided by it would be overstated by the same 12-19%.

    So the pool is the top N by realised SEASON TOTAL, which is the closest thing to "the kind of
    player a projection is about" that does not select on the quantity being estimated. Selecting
    on games directly would be circular. No threshold is invented: N comes from the league config
    and nothing else, and `rank_by` exposes the other two for comparison.

    Returns an empty dict when no prior season is pinned, which is a refusal to substitute
    rather than a default of 17.
    """
    prior = [s for s in rank.SEASONS_BY_ARM["ffa"] if s < season]
    if not prior:
        return {}
    sizes = rank.position_pool_sizes(league_key)
    collected: dict[str, list[int]] = {pos: [] for pos in positions}
    for earlier in prior:
        real = rank.realised_per_game(earlier, league_key)
        for pos in positions:
            members = [
                pid for pid, held in real.position.items()
                if held == pos and real.games.get(pid, 0) >= MIN_GAMES
            ]
            if startable_only:
                if rank_by == "season_total":
                    members.sort(
                        key=lambda pid: (-real.per_game[pid] * real.games[pid], pid)
                    )
                elif rank_by == "per_game":
                    members.sort(key=lambda pid: (-real.per_game[pid], pid))
                elif rank_by == "games":
                    members.sort(key=lambda pid: (-real.games[pid], pid))
                else:
                    raise ValueError(
                        f"unknown rank_by {rank_by!r}; expected season_total, per_game or games"
                    )
                members = members[: sizes.get(pos, len(members))]
            collected[pos].extend(real.games[pid] for pid in members)
    return {
        pos: statistics.mean(values) for pos, values in collected.items() if values
    }


def to_per_game(
    totals: dict[str, float], position: dict[str, str], games_by_position: dict[str, float],
) -> dict[str, float]:
    """A season-total projection divided by POSITION-LEVEL expected games. Leak-free.

    A player whose position has no expected-games estimate is dropped rather than divided by a
    default, because inventing 17 there would silently convert "unknown" into "durable".
    """
    out: dict[str, float] = {}
    for pid, total in totals.items():
        pos = position.get(pid)
        expected = games_by_position.get(pos) if pos else None
        if expected and expected > 0:
            out[pid] = total / expected
    return out


# A full slate. 17 from 2021, 16 before it -- and the corpus has no week 18 at all, which is why
# the realised side can hold production no weekly aggregate built from projections can see.
FULL_SLATE: dict[int, int] = {2019: 16, 2020: 16, 2021: 17, 2022: 17, 2023: 17, 2024: 17,
                              2025: 17}


def prorate_by_games(
    totals: dict[str, float], realised: Realised,
) -> dict[str, float]:
    """`audible#83`'s operation: scale a season total DOWN by the share of games played.

    A CEILING, NEVER A SCORE. It uses the outcome to condition the prediction, so it measures how
    much of a projection's error is unknowable attrition rather than bad forecasting. Reproduced
    here because `sim/runs/s1-sources.md:740` is the strongest single measurement in this repo
    about what projection error is made of: ESPN's MAE fell 53.8 -> 33.8, 61.6 -> 34.0,
    58.0 -> 33.7, 63.4 -> 34.5 and its bias fell from +25 to +41 down to about zero.

    Stays in `season_total`, which is the unit that table is in.
    """
    slate = FULL_SLATE.get(realised.season)
    if slate is None:
        raise ValueError(f"no full-slate game count pinned for {realised.season}")
    return {
        pid: total * min(1.0, realised.games[pid] / slate)
        for pid, total in totals.items()
        if realised.games.get(pid, 0) >= MIN_GAMES
    }


def per_game_by_actual_games(
    totals: dict[str, float], realised: Realised,
) -> dict[str, float]:
    """A season total DIVIDED by games played. The other direction, and it is not `audible#83`.

    Kept and named plainly because the first version of this module called this one "hindsight"
    and reported it as the ceiling. It is not: dividing turns a 200-point projection for a player
    who appeared twice into 100 points a game, so it INFLATES the error where prorating removes
    it. Measured on 2024 green_hope FFA: this reads 4.117 MAE, prorating then dividing by the
    full slate reads 2.439, and prorating then dividing by games played reads 2.230. The 2.49 an
    earlier version of this docstring quoted here was none of those -- it was `to_per_game`,
    division by position-level expected games, which is a forecast and not a hindsight operation
    at all. Reported only to keep the operations distinguishable, which is the whole job of this
    docstring and which it previously failed at.
    """
    return {
        pid: total / realised.games[pid]
        for pid, total in totals.items()
        if realised.games.get(pid, 0) >= MIN_GAMES
    }


# --- the units invariant, seasonal. G1. ------------------------------------------------------


def wrong_unit_cost(season: int, league_key: str, predicted: dict[str, float]) -> float:
    """A PERFECT board in the wrong unit, scored against the right outcome. Must exceed zero.

    THE TAUTOLOGICAL CHECK IS NOT THIS ONE. A board sorted by the key the metric itself uses
    reads exactly 0.000000 against ANY outcome dict -- `audible#92` demonstrated it against
    uniform random numbers -- so "the perfect board scores zero" gates nothing at all. What must
    cost something is a right answer in the wrong unit: order the board by realised PER-GAME
    POINTS and score it against the realised VORP outcome. Those agree within a position and
    disagree across positions by exactly the replacement level, and that gap is the whole of the
    13.99 `audible#85`'s G1 caught.

    *predicted* supplies the universe only: the position map and which players exist. The
    ordering under test is built from the outcome, so a projection cannot make this pass.
    """
    realised = realised_season(season, league_key)
    universe = {pid for pid in predicted if pid in realised.per_game}
    grouping = {pid: pos for pid, pos in realised.position.items() if pid in universe}
    outcome = rank.realised_vorp(
        rank.Realised(
            season=season, league_key=league_key,
            per_game={pid: realised.per_game[pid] for pid in universe},
            games={pid: realised.games[pid] for pid in universe}, position=grouping,
        )
    )
    # THE WRONG UNIT: perfect by raw per-game points, ignoring replacement level entirely.
    wrong = sorted(universe, key=lambda pid: (-realised.per_game[pid], pid))
    pool = [pid for pid in wrong if pid in outcome]
    return rank.score_board(
        pool, outcome, teams=int(rank.league(league_key).num_teams),
        pool_size=min(rank.pool_size_for(league_key), len(pool)),
        position=grouping, indexing="symmetric",
        position_pool=rank.position_pool_sizes(league_key),
    ).rwre


def tautology_cost(season: int, league_key: str, predicted: dict[str, float]) -> float:
    """THE TAUTOLOGY, named as one. Returns 0.000000 against ANY outcome, by construction.

    It was called `right_unit_cost` and printed beside `wrong_unit_cost` as "both halves", which
    the review correctly called misleading: the board here is the sorted outcome and
    `rank._realised_order` sorts by the same key, so `board_rank == real_rank` identically. The
    gate on it cannot fail -- it was one of 29 gates that could not go red.

    It is kept, and kept public, because a demonstration that a check is empty is worth more than
    its deletion: `sim/test_g_s8.py` now asserts the PROPERTY -- that this returns zero even when
    the "outcome" is uniform random noise -- which is falsifiable and is the reason the perfect-
    board check must never be used alone.
    """
    realised = realised_season(season, league_key)
    universe = {pid for pid in predicted if pid in realised.per_game}
    grouping = {pid: pos for pid, pos in realised.position.items() if pid in universe}
    outcome = rank.realised_vorp(
        rank.Realised(
            season=season, league_key=league_key,
            per_game={pid: realised.per_game[pid] for pid in universe},
            games={pid: realised.games[pid] for pid in universe}, position=grouping,
        )
    )
    right = sorted(outcome, key=lambda pid: (-outcome[pid], pid))
    return rank.score_board(
        right, outcome, teams=int(rank.league(league_key).num_teams),
        pool_size=min(rank.pool_size_for(league_key), len(right)),
        position=grouping, indexing="symmetric",
        position_pool=rank.position_pool_sizes(league_key),
    ).rwre


def common_members(
    projections: dict[str, dict[str, float]], realised: Realised,
) -> set[str]:
    """The players EVERY projection has a value for, that also have a realised season.

    The primary pool for comparing arms. An arm-specific pool would make the comparison about
    which players each arm chose to cover.
    """
    if not projections:
        return set()
    sets = [set(values) for values in projections.values()]
    shared = set.intersection(*sets)
    return {
        pid for pid in shared
        if pid in realised.per_game and realised.games.get(pid, 0) >= MIN_GAMES
    }
