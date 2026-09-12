"""S8 gates -- the dual harness. Written beside the module, not after it.

`audible#92`'s review found that nothing tested the half of that session which produced the
result: 36 gates on the scoring modules and zero on the adjudication. So the gates for a
behaviour go in the same commit as the behaviour, and every one of them runs on input where the
right answer is known by construction or is a property that cannot be satisfied by the code
agreeing with itself.

THE ONES THAT MATTER MOST are the units gates. Mixing a season-total prediction with a per-game
outcome produces a plausible number -- it read MAE 76.513 with bias +76.441 on its first run --
and no arithmetic complains. That is the defect class this whole module exists to close.

STRENGTHENED AFTER THE PHASE-1 REVIEW, which named six of these gates vacuous and gave the
mutation that survived each. Every one of those six now has the mutation as its subject:

  the own-pool gate never tested that it selects the TOP N; selecting the BOTTOM N passed
  the top_n gate only checked 40 != 18, which is true whichever way the slice goes
  the units-ratio gate allowed 5.0 to 18.0, so `totals = per_game * 17` passed at 17.00
  the MAE gate proved `audible.backtest.metrics.mae` EXISTS, not that this module calls it
  the week-18 gate asserted `18 not in range(1, 18)` and never opened the corpus
  the no-realised-game gate passed with its own filter deleted, and with the membership test
    deleted too, because the exclusion it named was unreachable

And the review's ninth finding -- that nothing gated the half of this session which produced the
result -- is closed at the bottom: `dual`, `rank_error`, the ranks-only refusal and the pass-yard
correction all have gates now.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from . import rank
from . import s7_weekly as s7
from . import s8_dual as d

_CORPUS = Path(__file__).resolve().parent / "data" / "ffa_corpus"
SEASON = 2024
LEAGUE = "espn_green_hope"


def _corpus_present() -> bool:
    return any(_CORPUS.glob("ffa_raw_*.csv"))


def _outcome_on_disk(season: int) -> bool:
    return (rank.CACHE / "nflverse" / f"player_stats_{season}.parquet").exists()


_needs_corpus = pytest.mark.skipif(
    not _corpus_present(), reason="gitignored corpus not on this machine"
)
_needs_outcomes = pytest.mark.skipif(
    not _outcome_on_disk(SEASON), reason=f"player_stats_{SEASON} not pinned"
)


# --- the units gate -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("predicted_unit", "unit"),
    [("season_total", "per_game"), ("per_game", "season_total")],
)
def test_a_unit_mismatch_is_refused_in_both_directions(predicted_unit: str, unit: str) -> None:
    """THE DEFECT THIS MODULE EXISTS FOR. It produced MAE 76.513 before it was refusable."""
    with pytest.raises(ValueError, match="unit mismatch"):
        d.check_unit(predicted_unit, unit)


@pytest.mark.parametrize("unit", d.UNITS)
def test_a_matching_unit_is_allowed(unit: str) -> None:
    d.check_unit(unit, unit)


def test_an_unknown_unit_is_refused_rather_than_defaulted() -> None:
    with pytest.raises(ValueError, match="unknown"):
        d.check_unit("points_per_snap", "season_total")
    with pytest.raises(ValueError, match="unknown"):
        d.check_unit("season_total", "points_per_snap")


@_needs_outcomes
def test_points_error_refuses_a_mismatch_rather_than_computing_one() -> None:
    """The refusal has to be on the path a caller actually takes, not only in the helper."""
    realised = d.realised_season(SEASON, LEAGUE)
    predicted = dict.fromkeys(list(realised.per_game)[:50], 200.0)
    with pytest.raises(ValueError, match="unit mismatch"):
        d.points_error(
            predicted, realised, unit="per_game", predicted_unit="season_total", pool="all",
        )


# --- the two units are the same numbers, connected by games ----------------------------------


@_needs_outcomes
def test_the_two_units_are_consistent_by_construction() -> None:
    """totals = per_game * games, exactly. Not a second summation of the weekly rows.

    A second summation would be a second scoring path for one quantity, which is the shape of
    four shipped defects in this project. This asserts the identity rather than the agreement.
    """
    realised = d.realised_season(SEASON, LEAGUE)
    assert set(realised.totals) == set(realised.per_game)
    for pid, per_game in realised.per_game.items():
        assert realised.totals[pid] == pytest.approx(per_game * realised.games[pid], rel=1e-12)


@_needs_outcomes
def test_the_units_ratio_is_the_actual_game_distribution_not_a_constant() -> None:
    """The review's mutation: `totals = per_game * 17` passed the old 5.0 < r < 18.0 bar at 17.00.

    So the ratio is asserted against the rate-weighted mean of the REAL game counts, which a
    constant multiplier cannot reproduce, and the spread of game counts is asserted to be real.
    """
    realised = d.realised_season(SEASON, LEAGUE)
    ratio = sum(realised.totals.values()) / sum(realised.per_game.values())
    expected = (
        sum(realised.per_game[pid] * realised.games[pid] for pid in realised.per_game)
        / sum(realised.per_game.values())
    )
    assert ratio == pytest.approx(expected, rel=1e-12)
    counts = {realised.games[pid] for pid in realised.per_game}
    assert len(counts) > 5, counts
    assert min(counts) == 1
    assert max(counts) >= 16


# --- the pools ------------------------------------------------------------------------------


@_needs_outcomes
def test_the_own_pool_selects_the_TOP_n_and_not_merely_some_n() -> None:
    """The review's mutation: selecting the BOTTOM N passed the first version of this gate.

    The size assertion cannot tell direction, so the content is asserted instead. With the
    prediction equal to the realised total, the own pool's mean must be the mean of the LARGEST
    values at each position, which is strictly greater than the pool mean.
    """
    realised = d.realised_season(SEASON, LEAGUE)
    predicted = dict(realised.totals)
    every = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="all",
    )
    own = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="own",
        league_key=LEAGUE,
    )
    assert own["ALL"].n < every["ALL"].n
    sizes = rank.position_pool_sizes(LEAGUE)
    for pos in d.POSITIONS:
        if pos not in own or pos not in every:
            continue
        at_pos = sorted(
            (realised.totals[pid] for pid in realised.totals if realised.position[pid] == pos),
            reverse=True,
        )
        expected = sum(at_pos[: sizes[pos]]) / min(sizes[pos], len(at_pos))
        assert own[pos].predicted_mean == pytest.approx(expected, rel=1e-9), pos
        assert own[pos].predicted_mean > every[pos].predicted_mean, pos


@_needs_outcomes
def test_top_n_overrides_the_config_sizes_and_is_not_ignored() -> None:
    """The band's pool is top-40, which is no league's config size. If `top_n` were ignored the
    band comparison would silently be a config-sized comparison."""
    realised = d.realised_season(SEASON, LEAGUE)
    predicted = dict(realised.totals)
    sizes = rank.position_pool_sizes(LEAGUE)
    assert sizes["QB"] != 40, "this gate needs a config size that differs from 40"
    forty = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="own",
        top_n=40,
    )
    config = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="own",
        league_key=LEAGUE,
    )
    # EXACT counts, not merely different ones: "40 != 18" is true whichever way the slice goes.
    for pos in d.POSITIONS:
        available = sum(1 for pid in realised.totals if realised.position[pid] == pos)
        assert forty[pos].n == min(40, available), (pos, forty[pos].n, available)
        assert config[pos].n == min(sizes[pos], available), pos


@_needs_outcomes
def test_the_common_pool_is_identical_for_every_arm_scored_on_it() -> None:
    """The whole point of `common`: no arm is scored on its own choice of coverage."""
    realised = d.realised_season(SEASON, LEAGUE)
    ids = list(realised.per_game)
    first = {pid: 1.0 for pid in ids[:200]}
    second = {pid: 2.0 for pid in ids[100:300]}
    members = d.common_members({"a": first, "b": second}, realised)
    assert members <= set(ids[100:200])
    for predicted in (first, second):
        errors = d.points_error(
            predicted, realised, unit="season_total", predicted_unit="season_total",
            pool="common", members=members,
        )
        assert errors["ALL"].n == len([p for p in members if p in predicted])


@_needs_outcomes
def test_a_player_with_no_realised_season_is_excluded_and_the_exclusion_is_reachable() -> None:
    """THE REVIEW KILLED THE FIRST VERSION OF THIS GATE TWICE OVER.

    It asserted that a ghost id was excluded, and passed with the `games >= MIN_GAMES` filter
    deleted AND with the `pid in outcome` membership test deleted, because the ghost was actually
    being excluded by `pid in grouping` and because no player in `realised.per_game` can have zero
    games -- `rank.realised_per_game` emits no rate for a player who never played, so that filter
    was unreachable code. The unreachable filter is gone from the module.

    What IS reachable: a player the prediction covers, who the GROUPING places, and who has no
    realised season. This constructs exactly that and asserts he moves the count and not the mean.
    """
    realised = d.realised_season(SEASON, LEAGUE)
    kept = list(realised.totals)[:80]
    ghost = "00-9999999"
    assert ghost not in realised.per_game
    grouping = {pid: realised.position[pid] for pid in kept} | {ghost: "RB"}
    predicted = {ghost: 250.0} | {pid: realised.totals[pid] for pid in kept}
    errors = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="all",
        position=grouping,
    )
    assert errors["ALL"].n == 80, errors["ALL"].n
    assert errors["ALL"].mae == pytest.approx(0.0, abs=1e-9)
    # And the ghost is visible rather than silently dropped.
    score = d.dual(
        "t", predicted, realised, LEAGUE, unit="season_total", predicted_unit="season_total",
        pool="all", position=grouping,
    )
    assert score.unjoined == 1, score.unjoined


@_needs_outcomes
def test_no_player_in_the_outcome_can_have_zero_games_so_that_filter_was_dead() -> None:
    """The measurement that retired a filter. Stated as a gate so it cannot creep back."""
    realised = d.realised_season(SEASON, LEAGUE)
    assert realised.per_game
    assert min(realised.games[pid] for pid in realised.per_game) >= 1


# --- the metric is the repo's one, not a second copy -----------------------------------------


def test_the_repo_mae_behaves() -> None:
    from audible.backtest.metrics import mae

    assert mae([1.0, 2.0, 3.0], [1.0, 4.0, 3.0]) == pytest.approx(2.0 / 3.0)


@_needs_outcomes
def test_this_module_actually_CALLS_the_repo_mae(monkeypatch) -> None:
    """The review's point: the gate above proves the function exists, not that s8_dual uses it.

    So the repo's `mae` is replaced with a sentinel and the module's output must follow it. A
    hand-rolled second MAE inside `_metrics` would ignore the patch and this would go red.
    """
    import audible.backtest.metrics as metrics

    monkeypatch.setattr(metrics, "mae", lambda predicted, actual: -12345.0)
    realised = d.realised_season(SEASON, LEAGUE)
    errors = d.points_error(
        dict(realised.totals), realised, unit="season_total", predicted_unit="season_total",
        pool="all",
    )
    assert errors["ALL"].mae == -12345.0


@_needs_outcomes
def test_a_perfect_prediction_scores_zero_and_an_offset_scores_the_offset() -> None:
    realised = d.realised_season(SEASON, LEAGUE)
    perfect = dict(realised.totals)
    offset = {pid: value + 10.0 for pid, value in realised.totals.items()}
    zero = d.points_error(
        perfect, realised, unit="season_total", predicted_unit="season_total", pool="all",
    )["ALL"]
    ten = d.points_error(
        offset, realised, unit="season_total", predicted_unit="season_total", pool="all",
    )["ALL"]
    assert zero.mae == pytest.approx(0.0, abs=1e-9)
    assert zero.bias == pytest.approx(0.0, abs=1e-9)
    assert ten.mae == pytest.approx(10.0, rel=1e-9)
    assert ten.bias == pytest.approx(10.0, rel=1e-9)


# --- G1, on the seasonal side ---------------------------------------------------------------


@_needs_corpus
@_needs_outcomes
@pytest.mark.parametrize("league", d.LEAGUES)
def test_g1_the_wrong_unit_costs_something_and_the_right_unit_costs_nothing(league: str) -> None:
    """The tautological check gates nothing; this is the one that does.

    A board ordered by raw per-game points, scored against the VORP outcome, must cost
    something: VORP and points agree within a position and disagree across positions by exactly
    the replacement level, and that gap was the whole of `audible#85`'s 13.99.
    """
    from . import arms

    loaded = arms.load("ffa", SEASON, league)
    assert d.wrong_unit_cost(SEASON, league, loaded.points) > 1e-9


@pytest.mark.parametrize("league", d.LEAGUES)
def test_the_perfect_board_check_returns_zero_against_RANDOM_NOISE(league: str) -> None:
    """THE GATE THAT COULD NOT FAIL, REPLACED BY ONE THAT CAN.

    `assert abs(right_unit_cost(...)) < 1e-9` was unfalsifiable: the board there IS the sorted
    outcome and `rank._realised_order` sorts by the same key, so the two ranks are equal by
    construction. This asserts the PROPERTY that makes it unfalsifiable -- zero even when the
    "outcome" is uniform random numbers -- which is exactly why the perfect-board check can never
    be used alone as a units gate, and which a metric that read anything beyond the two ranks
    would fail.
    """
    import random

    cfg = rank.league(league)
    rng = random.Random(7)
    ids = [f"x{i:04d}" for i in range(300)]
    noise = {pid: rng.random() for pid in ids}
    grouping = {pid: d.POSITIONS[i % 4] for i, pid in enumerate(ids)}
    board = sorted(noise, key=lambda pid: (-noise[pid], pid))
    score = rank.score_board(
        board, noise, teams=int(cfg.num_teams),
        pool_size=min(rank.pool_size_for(league), len(board)),
        position=grouping, indexing="symmetric",
        position_pool=rank.position_pool_sizes(league),
    )
    assert score.rwre == pytest.approx(0.0, abs=1e-12)
    assert score.spearman == pytest.approx(1.0, abs=1e-12)


@_needs_corpus
@_needs_outcomes
def test_g1_the_wrong_unit_gap_is_not_the_same_in_every_league() -> None:
    """If it were, the gate above could be satisfied by a constant rather than by the units.

    Measured: the gap is 45-49 in the 1-QB 8-team league and 15-24 in the 10-team SUPERFLEX,
    because SUPERFLEX starts twenty quarterbacks and VORP therefore disagrees with raw points far
    less there.
    """
    from . import arms

    gaps = {
        league: d.wrong_unit_cost(SEASON, league, arms.load("ffa", SEASON, league).points)
        for league in d.LEAGUES
    }
    assert gaps["espn_green_hope"] > gaps["sleeper_boyfun"] + 10.0, gaps


# --- availability, and the walk-forward property --------------------------------------------


@_needs_outcomes
def test_expected_games_reads_no_season_at_or_after_the_target() -> None:
    """G9. Two targets whose prior windows differ must give different answers, and the earliest
    season must give nothing at all rather than a default."""
    earliest = min(rank.SEASONS_BY_ARM["ffa"])
    assert d.expected_games(earliest, LEAGUE) == {}
    early = d.expected_games(2021, LEAGUE)
    late = d.expected_games(2025, LEAGUE)
    assert early and late
    assert early != late


@_needs_outcomes
def test_the_startable_pool_gives_a_usable_denominator_and_everyone_does_not() -> None:
    """The first version averaged over everyone with a row and read QB 7.94 games."""
    startable = d.expected_games(SEASON, LEAGUE)
    everyone = d.expected_games(SEASON, LEAGUE, startable_only=False)
    for pos in d.POSITIONS:
        assert startable[pos] > everyone[pos], (pos, startable[pos], everyone[pos])
        assert 11.0 < startable[pos] < 17.0, (pos, startable[pos])


@_needs_outcomes
def test_to_per_game_drops_a_position_with_no_estimate_rather_than_assuming_seventeen() -> None:
    totals = {"a": 170.0, "b": 340.0}
    position = {"a": "RB", "b": "XX"}
    out = d.to_per_game(totals, position, {"RB": 17.0})
    assert out == {"a": 10.0}


# --- the two prorating directions are different operations ----------------------------------


@_needs_outcomes
def test_prorating_never_scales_a_projection_up() -> None:
    """`audible#83`'s operation scales DOWN by games played. Anything above 1.0 is a bug."""
    realised = d.realised_season(SEASON, LEAGUE)
    totals = dict.fromkeys(realised.totals, 100.0)
    prorated = d.prorate_by_games(totals, realised)
    assert prorated
    for pid, value in prorated.items():
        assert 0.0 < value <= 100.0 + 1e-9, (pid, value)


@_needs_outcomes
def test_prorating_and_dividing_are_not_the_same_operation() -> None:
    """The first version of this module conflated them and reported the wrong one as the ceiling.

    Dividing INFLATES the error for a player who missed most of the season; prorating removes it.
    """
    realised = d.realised_season(SEASON, LEAGUE)
    totals = dict.fromkeys(realised.totals, 100.0)
    prorated = d.prorate_by_games(totals, realised)
    divided = d.per_game_by_actual_games(totals, realised)
    assert set(prorated) == set(divided)
    assert any(prorated[pid] != divided[pid] for pid in prorated)
    partial = [pid for pid in prorated if realised.games[pid] <= 4]
    assert partial, "no part-season player in this scope, so this gate would be vacuous"
    for pid in partial:
        assert divided[pid] > prorated[pid]


@_needs_outcomes
def test_prorating_a_full_season_player_changes_nothing() -> None:
    realised = d.realised_season(SEASON, LEAGUE)
    full = [pid for pid in realised.games if realised.games[pid] >= d.FULL_SLATE[SEASON]]
    assert full, "no full-slate player, so this gate would be vacuous"
    prorated = d.prorate_by_games(dict.fromkeys(full, 100.0), realised)
    for pid in full:
        assert prorated[pid] == pytest.approx(100.0)


def test_prorating_refuses_a_season_with_no_pinned_slate() -> None:
    realised = d.Realised(
        season=1999, league_key=LEAGUE, per_game={"a": 1.0}, totals={"a": 16.0},
        games={"a": 16}, position={"a": "RB"},
    )
    with pytest.raises(ValueError, match="full-slate"):
        d.prorate_by_games({"a": 100.0}, realised)


# --- the gaps, and raw-not-proj ------------------------------------------------------------


def test_g14_the_corpus_kind_is_raw() -> None:
    assert s7.KIND == "raw"


@_needs_corpus
def test_g14_every_path_built_is_a_raw_path_and_proj_files_exist_to_be_avoided() -> None:
    """A constant against its literal proves nothing, so the built paths are checked -- and the
    proj files are confirmed present, because avoiding a file that does not exist is free."""
    for aggregation in s7.AGGREGATIONS:
        for season, week in s7.available_scopes(aggregation)[:4]:
            name = s7.corpus_path(season, week, aggregation).name
            assert name.startswith("ffa_raw_"), name
            assert "_proj_" not in name
    assert any(_CORPUS.glob("ffa_proj_*.csv")), "no proj files, so G14 avoids nothing"


def test_g15_the_named_gaps_are_not_substituted() -> None:
    """TWO INDEPENDENT PROTECTIONS, asserted separately because the review showed that emptying
    MISSING_SCOPES leaves the behaviour unchanged -- the on-disk check refuses it too. That is a
    property worth having and worth stating, rather than one gate pretending to test one thing."""
    assert (2020, 17) in s7.MISSING_SCOPES
    if _corpus_present():
        assert not list(_CORPUS.glob("ffa_raw_2020_wk17_*.csv")), "the file is on disk after all"
    with pytest.raises(s7.ScopeMissing):
        s7.corpus_path(2020, 17, "weighted")
    for aggregation in s7.AGGREGATIONS:
        scopes = s7.available_scopes(aggregation)
        assert (2020, 17) not in scopes
        assert (2020, 16) in scopes, "neighbour missing would make the gate vacuous"


@_needs_corpus
def test_g15_week_18_is_absent_from_the_corpus_on_disk() -> None:
    """The review: the first version asserted `18 not in range(1, 18)` and never read the corpus."""
    assert 18 not in s7.REGULAR_WEEKS
    assert not list(_CORPUS.glob("ffa_*_wk18_*.csv"))
    assert list(_CORPUS.glob("ffa_*_wk17_*.csv")), "no wk17 either, so the gate is vacuous"


@_needs_outcomes
def test_g15_the_realised_side_really_does_carry_week_18() -> None:
    """Otherwise the gate above is a statement about a constant and not about the data."""
    import polars as pl

    frame = pl.read_parquet(rank.CACHE / "nflverse" / f"player_stats_{SEASON}.parquet")
    weeks = frame.filter(pl.col("season_type") == "REG")["week"].unique().to_list()
    assert 18 in weeks, sorted(weeks)


# --- the half of this session that produced the result. The review's finding 9. --------------


@_needs_corpus
@_needs_outcomes
def test_dual_reports_both_metrics_or_neither() -> None:
    """G2. A DualScore with a points error and no rank error, or the reverse, is not reportable."""
    from . import arms

    realised = d.realised_season(SEASON, LEAGUE)
    loaded = arms.load("ffa", SEASON, LEAGUE)
    score = d.dual(
        "ffa", loaded.points, realised, LEAGUE, unit="season_total",
        predicted_unit="season_total", pool="own",
    )
    assert "ALL" in score.points
    assert set(d.POSITIONS) <= set(score.points)
    assert score.rwre > 0.0
    assert set(d.POSITIONS) <= set(score.per_position_rwre)
    assert score.pool_size == rank.pool_size_for(LEAGUE)


@_needs_corpus
@_needs_outcomes
def test_rank_error_uses_one_position_map_on_both_sides() -> None:
    """Phase 1 built the board on the arm's map and the outcome on nflverse's: +0.099 rwre of
    inconsistency. Passing a map must change the board AND the grouping together, so a map that
    relabels every player must move the number."""
    from . import arms

    realised = d.realised_season(SEASON, LEAGUE)
    loaded = arms.load("ffa", SEASON, LEAGUE)
    default = d.rank_error(loaded.points, realised, LEAGUE).rwre
    scrambled = {
        pid: d.POSITIONS[(d.POSITIONS.index(pos) + 1) % len(d.POSITIONS)]
        for pid, pos in realised.position.items()
    }
    moved = d.rank_error(loaded.points, realised, LEAGUE, position=scrambled).rwre
    assert default != moved


@_needs_outcomes
def test_a_ranks_only_arm_is_refused_for_points_and_allowed_for_rank() -> None:
    """The review's finding 6. ecr's `points` are negative ordinals and scored MAE 346.70."""
    from . import arms

    ecr = arms.load("ecr", SEASON, LEAGUE)
    assert ecr.order is not None
    assert len(ecr.points) > 100, "ecr has no points at all, so this gate would be vacuous"
    assert min(ecr.points.values()) < 0.0, "the ordinals are not negative, so the premise moved"
    with pytest.raises(ValueError, match="RANKS-ONLY"):
        d.check_points_scoreable("ecr", ecr)
    # rank is fine, and must be: refusing both would lose a real measurement.
    assert d.rank_error(ecr.points, d.realised_season(SEASON, LEAGUE), LEAGUE).rwre > 0.0


@_needs_outcomes
def test_a_points_arm_is_not_refused() -> None:
    from . import arms

    for arm in ("ffa", "espn", "sleeper"):
        loaded = arms.load(arm, 2024, LEAGUE)
        d.check_points_scoreable(arm, loaded)


# --- the inherited passing-yard defect ------------------------------------------------------


@_needs_outcomes
def test_the_bucketed_mode_reproduces_rank_realised_per_game_exactly() -> None:
    """The inherited measure must be reproducible bit for bit, or the comparison is not one."""
    inherited = rank.realised_per_game(SEASON, LEAGUE)
    mine = d.realised_season(SEASON, LEAGUE, pass_yards="bucketed")
    assert set(mine.per_game) == set(inherited.per_game)
    for pid, value in inherited.per_game.items():
        assert mine.per_game[pid] == pytest.approx(value, rel=1e-12)


@_needs_outcomes
def test_the_raw_mode_moves_quarterbacks_and_leaves_everyone_else_alone() -> None:
    """Measured at 6.848 points a season at QB, 0.03 or less elsewhere. The correction must be
    positive -- truncation can only ever have lost points -- and must be QB-shaped."""
    import statistics as stats

    raw = d.realised_season(SEASON, LEAGUE, pass_yards="raw")
    bucketed = d.realised_season(SEASON, LEAGUE, pass_yards="bucketed")
    deltas: dict[str, list[float]] = {pos: [] for pos in d.POSITIONS}
    for pid, value in raw.totals.items():
        pos = raw.position.get(pid)
        if pos in deltas and raw.games[pid] >= 10:
            delta = value - bucketed.totals[pid]
            assert delta >= -1e-9, (pid, delta)
            deltas[pos].append(delta)
    assert stats.mean(deltas["QB"]) > 4.0, stats.mean(deltas["QB"])
    for pos in ("RB", "WR", "TE"):
        assert stats.mean(deltas[pos]) < 0.2, (pos, stats.mean(deltas[pos]))


def test_an_unknown_pass_yard_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown pass_yards"):
        d.realised_season(SEASON, LEAGUE, pass_yards="statId8")


@_needs_outcomes
def test_the_correction_changes_the_qb_bias_and_that_is_the_point() -> None:
    """If the two modes produced the same published figure the correction would be cosmetic."""
    from . import arms

    loaded = arms.load("espn", SEASON, LEAGUE)
    biases = {}
    for mode in d.PASS_YARD_MODES:
        realised = d.realised_season(SEASON, LEAGUE, pass_yards=mode)
        biases[mode] = d.points_error(
            loaded.points, realised, unit="season_total", predicted_unit="season_total",
            pool="own", top_n=40, position=loaded.position,
        )["QB"].bias
    assert biases["bucketed"] - biases["raw"] > 4.0, biases


# --- expected games, the three pool rules ---------------------------------------------------


@_needs_outcomes
def test_the_three_pool_rules_are_ordered_as_measured() -> None:
    """by-rate admits one-game players and comes in lowest; by-games is highest and circular;
    by-season-total sits between them and is the default. If they collapsed to one number the
    choice would not matter and the docstring would be wrong."""
    got = {
        rule: d.expected_games(SEASON, LEAGUE, rank_by=rule)
        for rule in ("per_game", "season_total", "games")
    }
    for pos in d.POSITIONS:
        assert got["per_game"][pos] < got["season_total"][pos] < got["games"][pos], pos


def test_an_unknown_pool_rule_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown rank_by"):
        d.expected_games(2024, LEAGUE, rank_by="adp")
