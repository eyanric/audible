from __future__ import annotations

import argparse
import math

import pytest

import audible.backtest as backtest_pkg
import audible.idp as idp_mod
from audible.backtest.harness import FoldResult, MethodMetrics
from audible.backtest.metrics import mae, rmse, spearman, top_n_hit_rate, value_test
from audible.cli import cmd_backtest
from audible.config import LeagueConfig
from audible.models import PlayerProjection
from audible.value import scarcity_values


def test_spearman_monotonic() -> None:
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)
    assert math.isnan(spearman([1.0], [2.0]))  # too few points


def test_mae_rmse() -> None:
    assert mae([1, 2, 3], [1, 2, 5]) == pytest.approx(2 / 3)
    assert rmse([1, 2, 3], [1, 2, 5]) == pytest.approx(math.sqrt(4 / 3))


def test_top_n_hit_rate() -> None:
    ids = ["a", "b", "c", "d"]
    # predicted favours a,b; actual favours c,d -> no overlap in top-2
    assert top_n_hit_rate(ids, [4, 3, 2, 1], [1, 2, 4, 3], 2) == pytest.approx(0.0)
    # perfect agreement
    assert top_n_hit_rate(ids, [4, 3, 2, 1], [4, 3, 2, 1], 2) == pytest.approx(1.0)


def test_value_test_edge() -> None:
    mt, mf, edge, nt, nf = value_test([1, 1, -1, -1], [10, 20, 5, 1])
    assert (nt, nf) == (2, 2)
    assert (mt, mf, edge) == (pytest.approx(15.0), pytest.approx(3.0), pytest.approx(12.0))


def _p(pid: str, pos: str, pts: float) -> PlayerProjection:
    return PlayerProjection(pid, pid, pos, frozenset({pos}), None, pts)


def test_scarcity_discounts_flat_positions(mini_config: LeagueConfig) -> None:
    # mini_config has num_teams=2 -> VONA window=2.
    flat = [_p(f"q{i}", "QB", 100 - i) for i in range(5)]   # 100,99,98,97,96 (streamable)
    steep = [_p("r1", "RB", 100), _p("r2", "RB", 50), _p("r3", "RB", 25),
             _p("r4", "RB", 10), _p("r5", "RB", 5)]
    vals = scarcity_values(flat + steep, mini_config)
    assert vals["q0"] == pytest.approx(2.0)   # 100 - 98 (two QBs later): tiny -> no false target
    assert vals["r1"] == pytest.approx(75.0)  # 100 - 25: real scarcity
    assert vals["q0"] < vals["r1"]


# ---- `audible backtest`: what the printed verdicts say ---------------------------------------


def _mm(method: str, sp: float) -> MethodMetrics:
    return MethodMetrics(method, sp, 40.0, 50.0, 0.5, 30)


def _fold(
    *, prior: int = 2025, cur: int = 2026,
    scarcity: tuple[float, float, float, int, int] = (180.0, 160.0, 20.0, 30, 40),
    vorp: tuple[float, float, float, int, int] = (180.0, 160.0, 20.0, 30, 40),
    idp_model: float = 0.30,
) -> FoldResult:
    return FoldResult(
        league_key="sleeper_boyfun", prior_season=prior, cur_season=cur, population=100,
        per_position={
            "LB": [_mm("baseline", 0.10), _mm("consensus", 0.20), _mm("model", idp_model)]
        },
        overall_offense=[], value_edge_scarcity=scarcity, value_edge_vorp=vorp, mobile_qb={"n": 0},
    )


def _run_backtest(
    fr: FoldResult, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> str:
    # `no_write=True`: the command writes a results file by default.
    monkeypatch.setattr(backtest_pkg, "run_fold", lambda *a, **k: fr)
    args = argparse.Namespace(
        league="sleeper_boyfun", prior=fr.prior_season, cur=fr.cur_season, market=150,
        no_write=True, date=None,
    )
    assert cmd_backtest(args) == 0
    return capsys.readouterr().out


def _idp_line(out: str) -> str:
    return next(line for line in out.splitlines() if line.strip().startswith("LB: model"))


def test_idp_figures_on_a_season_the_weights_were_measured_on_get_no_verdict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The weights were measured on 2021-2025, so a fold whose later season is in that range
    scores the model on seasons that shaped it: the figures print, the verdict does not."""
    for cur in (2021, 2024, 2025):
        out = _run_backtest(_fold(prior=cur - 1, cur=cur, idp_model=0.30), monkeypatch, capsys)
        line = _idp_line(out)
        assert "model +0.300  consensus +0.200  baseline +0.100" in line  # figures as before
        assert line.endswith("-> in-sample, no verdict")
        assert "MODEL" not in line and "stay consensus" not in line
        assert "in-sample" in out and "2021-2025" in out.replace("2021 to 2025", "2021-2025")


def test_the_seasons_the_weights_were_measured_on_are_named_next_to_them() -> None:
    assert range(2021, 2026) == idp_mod.STICKINESS_SEASONS


def test_idp_verdict_for_a_later_season_is_what_it_was(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _run_backtest(_fold(prior=2025, cur=2026, idp_model=0.30), monkeypatch, capsys)
    assert _idp_line(out).endswith("-> MODEL")
    assert "in-sample" not in out
    out = _run_backtest(_fold(prior=2025, cur=2026, idp_model=0.15), monkeypatch, capsys)
    assert _idp_line(out).endswith("-> stay consensus")


def _verdict(out: str) -> str:
    return next(line for line in out.splitlines() if "better value metric" in line).strip()


def test_equal_value_edges_are_a_tie(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _run_backtest(_fold(), monkeypatch, capsys)
    assert _verdict(out) == "-> better value metric this fold: tie"


def test_an_undefined_edge_is_undefined_not_a_win(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    nan = float("nan")
    no_fades = (180.0, nan, nan, 70, 0)
    for fr in (_fold(vorp=no_fades), _fold(scarcity=no_fades)):
        out = _run_backtest(fr, monkeypatch, capsys)
        assert _verdict(out) == (
            "-> better value metric this fold: undefined (no targets or no fades)"
        )


def test_the_better_edge_still_wins(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _run_backtest(_fold(vorp=(180.0, 150.0, 30.0, 30, 40)), monkeypatch, capsys)
    assert _verdict(out) == "-> better value metric this fold: raw VORP"
    out = _run_backtest(_fold(scarcity=(180.0, 150.0, 30.0, 30, 40)), monkeypatch, capsys)
    assert _verdict(out) == "-> better value metric this fold: scarcity/VONA"
