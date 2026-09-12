"""S8 gates -- the projection. The half of a session that produces the result needs gates too.

`audible#92`'s review found 36 gates on the scoring modules and none on the logic that decided
every disposition. The phase-1 review found the same omission repeated in this session. So the
solver, the penalty, the walk-forward declaration, the forbidden-input check and the two failure
injections all have gates, and the arithmetic ones run on systems whose answer is known in closed
form rather than on football.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from . import rank
from . import s8_dual as d
from . import s8_model as m

_CORPUS = Path(__file__).resolve().parent / "data" / "ffa_corpus"
SEASON = 2024
LEAGUE = "espn_green_hope"


def _outcome_on_disk(season: int) -> bool:
    return (rank.CACHE / "nflverse" / f"player_stats_{season}.parquet").exists()


_needs_outcomes = pytest.mark.skipif(
    not _outcome_on_disk(SEASON), reason=f"player_stats_{SEASON} not pinned"
)
_needs_corpus = pytest.mark.skipif(
    not any(_CORPUS.glob("ffa_raw_*.csv")), reason="gitignored corpus not on this machine"
)


# --- the linear algebra, against closed-form answers ----------------------------------------


def test_the_solver_solves_a_system_with_a_known_answer() -> None:
    matrix = [[2.0, 1.0, -1.0], [-3.0, -1.0, 2.0], [-2.0, 1.0, 2.0]]
    vector = [8.0, -11.0, -3.0]
    got = m._solve([row[:] for row in matrix], vector)
    assert got == pytest.approx([2.0, 3.0, -1.0], rel=1e-10)


def test_the_solver_needs_pivoting_and_has_it() -> None:
    """A zero in the first pivot position. Without partial pivoting this divides by zero."""
    matrix = [[0.0, 1.0], [1.0, 0.0]]
    assert m._solve([row[:] for row in matrix], [2.0, 3.0]) == pytest.approx([3.0, 2.0])


def test_the_solver_refuses_a_singular_system_rather_than_returning_nonsense() -> None:
    with pytest.raises(ValueError, match="singular"):
        m._solve([[1.0, 2.0], [2.0, 4.0]], [1.0, 2.0])


def test_the_inverse_times_the_matrix_is_the_identity() -> None:
    matrix = [[4.0, 2.0, 1.0], [2.0, 5.0, 3.0], [1.0, 3.0, 6.0]]
    inverse = m._invert([row[:] for row in matrix])
    for i in range(3):
        for j in range(3):
            product = sum(inverse[i][k] * matrix[k][j] for k in range(3))
            assert product == pytest.approx(1.0 if i == j else 0.0, abs=1e-9)


# --- ridge behaves like ridge ----------------------------------------------------------------


def _linear_rows(n: int = 200) -> tuple[list[dict[str, float]], list[float]]:
    """y = 3*a - 2*b + 10, exactly. Deterministic, so the recovery is a closed-form check."""
    rows = []
    targets = []
    for i in range(n):
        a = (i % 17) / 17.0
        b = (i % 11) / 11.0
        rows.append({"prior_ppg": a, "prior_ppg_2": b})
        targets.append(3.0 * a - 2.0 * b + 10.0)
    return rows, targets


def test_a_tiny_penalty_recovers_the_generating_relationship() -> None:
    rows, targets = _linear_rows()
    names = ("prior_ppg", "prior_ppg_2")
    model = m.fit_ridge(rows, targets, "WR", 1e-9, names)
    for row, want in zip(rows[:20], targets[:20], strict=True):
        assert model.predict_one(row) == pytest.approx(want, abs=1e-6)


def test_a_huge_penalty_collapses_to_the_intercept() -> None:
    """The top of the grid must be 'use no features'. If it is not, the selection has no null."""
    rows, targets = _linear_rows()
    names = ("prior_ppg", "prior_ppg_2")
    model = m.fit_ridge(rows, targets, "WR", 1e12, names)
    mean = sum(targets) / len(targets)
    assert model.intercept == pytest.approx(mean)
    for row in rows[:20]:
        assert model.predict_one(row) == pytest.approx(mean, abs=1e-3)
    assert all(abs(beta) < 1e-3 for beta in model.coefficients)


def test_the_shipped_grid_top_end_really_does_collapse_to_the_intercept() -> None:
    """Not a property of 1e12 -- a property of PENALTIES[-1], which is what the code uses."""
    rows, targets = _linear_rows()
    model = m.fit_ridge(rows, targets, "WR", max(m.PENALTIES), ("prior_ppg", "prior_ppg_2"))
    mean = sum(targets) / len(targets)
    assert model.predict_one(rows[0]) == pytest.approx(mean, abs=1e-2)
    assert model.effective_params < 0.05, model.effective_params


def test_effective_parameters_fall_monotonically_with_the_penalty() -> None:
    rows, targets = _linear_rows()
    names = ("prior_ppg", "prior_ppg_2")
    counts = [
        m.fit_ridge(rows, targets, "WR", penalty, names).effective_params
        for penalty in (1e-9, 1.0, 10.0, 100.0, 1e6)
    ]
    assert counts[0] == pytest.approx(len(names), abs=1e-6), counts[0]
    for earlier, later in zip(counts, counts[1:], strict=False):
        assert later < earlier + 1e-12, counts
    assert counts[-1] < 0.01, counts


def test_a_missing_feature_contributes_nothing_rather_than_a_guess() -> None:
    """A missing value standardises to the fit-set mean, which is exactly zero after centring."""
    rows, targets = _linear_rows()
    names = ("prior_ppg", "prior_ppg_2")
    model = m.fit_ridge(rows, targets, "WR", 1.0, names)
    assert model.predict_one({}) == pytest.approx(model.intercept, abs=1e-9)
    assert model.predict_one({"prior_ppg": model.means[0], "prior_ppg_2": model.means[1]}) == (
        pytest.approx(model.intercept, abs=1e-9)
    )


def test_fitting_refuses_when_there_are_fewer_rows_than_features() -> None:
    rows, targets = _linear_rows(n=2)
    with pytest.raises(ValueError, match="refusing to fit"):
        m.fit_ridge(rows, targets, "WR", 1.0, ("prior_ppg", "prior_ppg_2"))


# --- the declarations, and that they can fail -----------------------------------------------


def test_the_walk_forward_declaration_passes_as_shipped() -> None:
    m.assert_walk_forward()
    assert all(f.offset <= -1 for f in m.FEATURES)


def test_the_walk_forward_check_fires_on_a_same_season_feature(monkeypatch) -> None:
    """G9. A check that cannot fail is not a check."""
    leaky = (*m.FEATURES, m.Feature("this_season", 0, "a leak"))
    monkeypatch.setattr(m, "FEATURES", leaky)
    with pytest.raises(ValueError, match="leak"):
        m.assert_walk_forward()


def test_the_forbidden_input_check_passes_as_shipped() -> None:
    m.assert_no_projection_inputs()


def test_the_forbidden_input_check_fires_when_a_projection_module_is_imported(monkeypatch) -> None:
    """The hard stop: phase 2 may not read a consensus projection. Demonstrated, not asserted."""
    from . import arms

    monkeypatch.setattr(m, "_smuggled", arms, raising=False)
    with pytest.raises(ValueError, match="projection source"):
        m.assert_no_projection_inputs()


def test_no_feature_name_is_duplicated() -> None:
    assert len(m.FEATURE_NAMES) == len(set(m.FEATURE_NAMES))


def test_prior_games_is_not_a_feature() -> None:
    """The handoff forbids a player-level injury term. This is what that costs, made explicit."""
    assert "prior_games" not in m.FEATURE_NAMES
    assert not any("injur" in f.name.lower() for f in m.FEATURES)


# --- the season derivation -------------------------------------------------------------------


def test_every_predictable_season_has_the_fit_seasons_it_claims() -> None:
    fittable = m.fittable_seasons()
    for season in m.predictable_seasons():
        assert season in rank.SEASONS_BY_ARM["ffa"]
        assert sum(1 for f in fittable if f < season) >= 2, season


def test_the_earliest_season_is_not_predictable_and_that_is_not_a_bug() -> None:
    earliest = min(rank.SEASONS_BY_ARM["ffa"])
    assert earliest not in m.predictable_seasons()
    assert earliest not in m.fittable_seasons()
    assert earliest + 1 in m.fittable_seasons()


def test_requiring_more_fit_seasons_shrinks_the_predictable_set() -> None:
    """Otherwise the min_fit_seasons argument is decoration."""
    assert len(m.predictable_seasons(min_fit_seasons=4)) < len(m.predictable_seasons())


# --- the features, against the data -----------------------------------------------------------


@_needs_outcomes
def test_the_prior_game_floor_is_load_bearing() -> None:
    """A player with fewer than MIN_PRIOR_GAMES prior games must be absent from the table."""
    table = m.build_features(SEASON, LEAGUE)
    prior = d.realised_season(SEASON - 1, LEAGUE)
    thin = [
        pid for pid, games in prior.games.items()
        if games < m.MIN_PRIOR_GAMES and prior.position.get(pid) in m.POSITIONS
    ]
    assert thin, "no thin player in this season, so this gate would be vacuous"
    for pid in thin:
        assert pid not in table.rows, pid


@_needs_outcomes
def test_every_player_in_the_table_has_the_one_mandatory_feature() -> None:
    table = m.build_features(SEASON, LEAGUE)
    assert table.rows
    for pid, row in table.rows.items():
        assert "prior_ppg" in row, pid
        assert table.position[pid] in m.POSITIONS


@_needs_outcomes
def test_the_age_feature_carries_no_epoch_sentinel() -> None:
    """G12. ff_playerids has honest nulls; the FFA export has 1970-01-01. This reads the former."""
    table = m.build_features(SEASON, LEAGUE)
    ages = [-row["age"] for row in table.rows.values() if "age" in row]
    assert ages
    assert min(ages) > 18.0, min(ages)
    assert max(ages) < 45.0, max(ages)


@_needs_outcomes
def test_a_projection_is_never_negative() -> None:
    projected = m.project(SEASON, LEAGUE)
    assert projected
    assert min(projected.values()) >= 0.0


@_needs_outcomes
def test_the_lagged_baseline_is_exactly_last_seasons_rate() -> None:
    """If it were anything else it would not be the baseline it is named for."""
    lagged = m.baseline(SEASON, LEAGUE)
    prior = d.realised_season(SEASON - 1, LEAGUE)
    assert lagged
    for pid, value in lagged.items():
        assert value == prior.per_game[pid]
        assert prior.games[pid] >= m.MIN_PRIOR_GAMES


@_needs_outcomes
def test_the_mean_baseline_gives_one_value_per_position() -> None:
    mean_baseline = m.position_mean_baseline(SEASON, LEAGUE)
    table = m.build_features(SEASON, LEAGUE)
    by_position: dict[str, set[float]] = {}
    for pid, value in mean_baseline.items():
        by_position.setdefault(table.position[pid], set()).add(round(value, 9))
    assert by_position
    for position, values in by_position.items():
        assert len(values) == 1, (position, values)


# --- the injections, as behaviour -------------------------------------------------------------


@_needs_outcomes
def test_injection_4_the_leak_check_fires() -> None:
    """The only evidence the harness would NOTICE a leak, not that this list happens to
    have none."""
    honest, leaked = m.leak_check(SEASON, LEAGUE, "WR")
    assert honest > 0.5, honest
    assert leaked < honest * 0.1, (honest, leaked)


@_needs_outcomes
def test_injection_2_a_noise_feature_earns_almost_nothing_at_high_penalty() -> None:
    """The fast, deterministic half of injection 2: the penalty must be able to kill a hash."""
    import hashlib

    honest = m.fit(SEASON, LEAGUE)
    names = (*m.FEATURE_NAMES, "NOISE")
    rows: list[dict[str, float]] = []
    values: list[float] = []
    for season in honest.fit_seasons:
        table = m.build_features(season, LEAGUE)
        outcome = m.target(season, LEAGUE)
        for pid, row in table.rows.items():
            if table.position.get(pid) == "WR" and pid in outcome:
                digest = hashlib.sha256(pid.encode()).hexdigest()[:8]
                rows.append({**row, "NOISE": int(digest, 16) / 0xFFFFFFFF})
                values.append(outcome[pid])
    weak = m.fit_ridge(rows, values, "WR", 0.1, names)
    strong = m.fit_ridge(rows, values, "WR", max(m.PENALTIES), names)
    assert abs(strong.coefficients[-1]) < abs(weak.coefficients[-1])
    assert abs(strong.coefficients[-1]) < 1e-3


@_needs_outcomes
def test_the_noise_check_returns_a_distribution_and_not_a_single_draw() -> None:
    """THE DEFECT THE FIRST VERSION SHIPPED. One draw read RB and WR as overfitting; over forty,
    noise helps 35-45% of the time, which is the null. A single-draw adjudication is what
    audible#88 measured flipping 5 of 18 dispositions."""
    honest, errors, betas = m.noise_feature_check(SEASON, LEAGUE, "WR", draws=6)
    assert len(errors) == 6
    assert len(betas) == 6
    assert len(set(round(e, 9) for e in errors)) > 1, "every draw gave the same error"
    assert honest > 0.0
