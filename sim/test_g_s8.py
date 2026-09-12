"""S8 gates -- the dual harness. Written beside the module, not after it.

`audible#92`'s review found that nothing tested the half of that session which produced the
result: 36 gates on the scoring modules and zero on the adjudication. So the gates for a
behaviour go in the same commit as the behaviour, and every one of them runs on input where the
right answer is known by construction or is a property that cannot be satisfied by the code
agreeing with itself.

THE ONES THAT MATTER MOST are the units gates. Mixing a season-total prediction with a per-game
outcome produces a plausible number -- it read MAE 76.513 with bias +76.441 on its first run --
and no arithmetic complains. That is the defect class this whole module exists to close.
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
def test_the_two_units_differ_by_roughly_a_season_of_games() -> None:
    """Otherwise the gate above is satisfied by games == 1 everywhere."""
    realised = d.realised_season(SEASON, LEAGUE)
    ratio = sum(realised.totals.values()) / sum(realised.per_game.values())
    assert 5.0 < ratio < 18.0, ratio


# --- the pools ------------------------------------------------------------------------------


@_needs_outcomes
def test_the_own_pool_is_a_subset_of_all_and_is_smaller() -> None:
    realised = d.realised_season(SEASON, LEAGUE)
    predicted = {pid: value for pid, value in realised.totals.items()}
    every = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="all",
    )
    own = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="own",
        league_key=LEAGUE,
    )
    assert own["ALL"].n < every["ALL"].n
    for pos in d.POSITIONS:
        if pos in own and pos in every:
            assert own[pos].n <= every[pos].n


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
    assert forty["QB"].n != config["QB"].n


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
def test_a_player_with_no_realised_game_is_excluded_not_scored_zero() -> None:
    realised = d.realised_season(SEASON, LEAGUE)
    ghost = "00-0000000"
    assert ghost not in realised.per_game
    predicted = {ghost: 250.0, **{pid: realised.totals[pid] for pid in list(realised.totals)[:80]}}
    errors = d.points_error(
        predicted, realised, unit="season_total", predicted_unit="season_total", pool="all",
    )
    assert errors["ALL"].n <= 80
    assert errors["ALL"].mae == pytest.approx(0.0, abs=1e-9)


# --- the metric is the repo's one, not a second copy -----------------------------------------


def test_the_mae_is_the_one_in_audible_backtest_metrics() -> None:
    from audible.backtest.metrics import mae

    assert mae([1.0, 2.0, 3.0], [1.0, 4.0, 3.0]) == pytest.approx(2.0 / 3.0)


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
    assert abs(d.right_unit_cost(SEASON, league, loaded.points)) < 1e-9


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


def test_g15_the_named_gaps_are_not_substituted() -> None:
    with pytest.raises(s7.ScopeMissing):
        s7.corpus_path(2020, 17, "weighted")
    for aggregation in s7.AGGREGATIONS:
        scopes = s7.available_scopes(aggregation)
        assert (2020, 17) not in scopes
        assert (2020, 16) in scopes, "neighbour missing would make the gate vacuous"


def test_g15_week_18_is_absent_from_the_corpus_and_present_in_the_outcomes() -> None:
    """The asymmetry the S8 handoff names. Asserted so it cannot be forgotten again."""
    assert 18 not in s7.REGULAR_WEEKS
    assert max(s7.REGULAR_WEEKS) == 17


@_needs_outcomes
def test_g15_the_realised_side_really_does_carry_week_18() -> None:
    """Otherwise the gate above is a statement about a constant and not about the data."""
    import polars as pl

    frame = pl.read_parquet(rank.CACHE / "nflverse" / f"player_stats_{SEASON}.parquet")
    weeks = frame.filter(pl.col("season_type") == "REG")["week"].unique().to_list()
    assert 18 in weeks, sorted(weeks)
