"""Opportunity views (review cheat-sheet-2026-12-26: F8, F9, F10, F12, F13).

* F8   a weekly frame missing one of the modeled components gives NO view, and says which;
* F9   only regular-season rows count in the trajectory and in the team's vacated shares;
* F10  a matched veteran QB/RB/WR/TE has an opportunity view whatever its sign;
* F12  ``modeled_xfp`` is the modeled part, ``carried`` the carried part, the view their sum;
* F13  ``normalize_name`` folds an accented letter to its plain one.

Offline: the nflverse frame accessors are replaced by made-up frames. Names and ids are made up.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from audible.adapters import nflverse
from audible.config.loader import load_league
from audible.draft import signals
from audible.draft.board import DEVIATION_BAND, build_board_from_lines
from audible.draft.coverage import MODELED_COMPONENTS
from audible.draft.opportunity import carried_value, season_opportunity
from audible.draft.rookies import normalize_name
from audible.models import RawPlayerLine

pl = pytest.importorskip("polars")

REPO = Path(__file__).resolve().parents[1]
CFG = load_league(REPO / "leagues" / "sleeper_boyfun.toml")


# ===== helpers ===================================================================================


def _opp_row(gsis: str, week: int, **values: float) -> dict[str, Any]:
    row: dict[str, Any] = {"player_id": gsis, "season": 2025, "week": week}
    row.update({c: 0.0 for c in MODELED_COMPONENTS})
    row.update(values)
    return row


def _wr(pid: str, rank: int, *, years_exp: int | None = 4, pos: str = "WR",
        stats: dict[str, float] | None = None) -> RawPlayerLine:
    base = {"rec": 50.0 + rank, "rec_yd": 600.0 + 10 * rank, "rec_td": 4.0,
            CFG.adp_market: float(rank + 1)}
    return RawPlayerLine(pid, f"Made {pid}", pos, frozenset({pos}), "AAA",
                         stats={**base, **(stats or {})}, years_exp=years_exp)


def _filler_rows(n: int = 30) -> tuple[list[RawPlayerLine], dict[str, str], list[dict[str, Any]]]:
    """n ordinary receivers with a full season, so the ranks are spread."""
    lines, gsis, rows = [], {}, []
    for i in range(n):
        g = f"00-F{i:04d}"
        gsis[f"f{i}"] = g
        lines.append(_wr(f"f{i}", i))
        for w in range(1, 18):
            rows.append(_opp_row(g, w, receptions_exp=2.0 + (i % 5) * 0.5,
                                 rec_yards_gained_exp=30.0 + 2 * i, rec_touchdown_exp=0.3))
    return lines, gsis, rows


def _patch(monkeypatch: pytest.MonkeyPatch, **frames: Any) -> None:
    for name, frame in frames.items():
        monkeypatch.setattr(nflverse, name, lambda seasons, _f=frame: _f)


# ===== F8: a missing component is no view ========================================================


def test_f8_a_frame_without_one_modeled_component_gives_no_view_and_names_it(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [{k: v for k, v in _opp_row("00-A", w, receptions_exp=4.0).items()
             if k != "receptions_exp"} for w in range(1, 18)]
    _patch(monkeypatch, opportunity_frame=pl.DataFrame(rows))
    with caplog.at_level(logging.WARNING):
        out = season_opportunity([2025])
    assert out == {}
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 1 and "receptions_exp" in warned[0]


def test_f8_a_renamed_column_does_not_turn_buys_into_sells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines, gsis, rows = _filler_rows()
    _patch(monkeypatch, opportunity_frame=pl.DataFrame(
        [{k: v for k, v in r.items() if k != "receptions_exp"} for r in rows]))
    board = build_board_from_lines(CFG, lines, gsis_by_id=gsis, opp=season_opportunity([2025]))
    assert not [f for e in board.entries for f in e.flags if f.startswith("opp")]
    assert all(e.modeled_xfp == 0.0 for e in board.entries)


def test_f8_a_complete_frame_reads_every_component(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _patch(monkeypatch, opportunity_frame=pl.DataFrame([_opp_row("00-A", 1, receptions_exp=4.0)]))
    with caplog.at_level(logging.WARNING):
        out = season_opportunity([2025])
    assert set(out["00-A"].components) == set(MODELED_COMPONENTS.values())
    assert out["00-A"].components["rec"] == 4.0 and not caplog.records


# ===== F9: regular season only ===================================================================


def _weekly(rows: list[tuple[str, str, int, str, int]]) -> Any:
    return pl.DataFrame({
        "player_id": [r[0] for r in rows], "team": [r[1] for r in rows],
        "week": [r[2] for r in rows], "season_type": [r[3] for r in rows],
        "targets": [r[4] for r in rows], "carries": [0] * len(rows),
    })


def _season_rows(player: str, team: str, per_game: int, playoff: int | None) -> list[Any]:
    rows = [(player, team, w, "REG", per_game) for w in range(1, 18)]
    if playoff is not None:
        rows += [(player, team, w, "POST", playoff) for w in range(19, 22)]
    return rows


def test_f9_playoff_games_do_not_make_a_faller(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _season_rows("00-WR", "AAA", 8, 4) + _season_rows("00-WR2", "BBB", 8, None)
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    t = signals.trajectory_factors(2025)
    assert (t["00-WR"].factor, t["00-WR"].recent_mean, t["00-WR"].season_mean) == (1.0, 8.0, 8.0)
    assert t["00-WR2"].factor == 1.0


def test_f9_a_frame_without_season_type_is_used_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _season_rows("00-WR", "AAA", 8, 4)
    frame = _weekly(rows).drop("season_type")
    _patch(monkeypatch, player_stats_frame=frame)
    t = signals.trajectory_factors(2025)
    assert t["00-WR"].factor < 0.90  # as before: no way to tell the games apart


def test_f9_a_season_type_column_with_no_reg_row_warns_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [("00-WR", "AAA", w, "POST", 4) for w in range(19, 22)]
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    with caplog.at_level(logging.WARNING):
        assert signals.trajectory_factors(2025) == {}
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 1 and "REG" in warned[0]


def test_f9_playoff_plays_are_not_in_the_team_shares(monkeypatch: pytest.MonkeyPatch) -> None:
    # GONE left AAA, STAY did not. Regular season: 10 of 20 targets are GONE's. A playoff run
    # of 30 more STAY targets must not dilute that share.
    rows = ([("00-GONE", "AAA", w, "REG", 1) for w in range(1, 11)]
            + [("00-STAY", "AAA", w, "REG", 1) for w in range(1, 11)]
            + [("00-STAY", "AAA", w, "POST", 10) for w in range(19, 22)])
    ros = pl.DataFrame({"gsis_id": ["00-GONE", "00-STAY"], "team": ["BBB", "AAA"]})
    _patch(monkeypatch, player_stats_frame=_weekly(rows), rosters_frame=ros)
    assert signals.team_vacated_shares(2025, 2026)["AAA"].target == pytest.approx(0.5)


def test_f9_team_shares_with_no_reg_row_warn_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [("00-WR", "AAA", w, "POST", 4) for w in range(19, 22)]
    ros = pl.DataFrame({"gsis_id": ["00-WR"], "team": ["AAA"]})
    _patch(monkeypatch, player_stats_frame=_weekly(rows), rosters_frame=ros)
    with caplog.at_level(logging.WARNING):
        assert signals.team_vacated_shares(2025, 2026) == {}
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 1 and "REG" in warned[0]


# ===== F10: a view is a view, whatever its sign ==================================================


def _injured_board(extra: list[RawPlayerLine], extra_gsis: dict[str, str],
                   extra_rows: list[dict[str, Any]]) -> Any:
    from audible.draft.opportunity import OpportunityXfp

    lines, gsis, rows = _filler_rows()
    lines += [_wr("zeroA", 40), _wr("zeroB", 41, stats={"fum_lost": 8.0}), _wr("zeroC", 42)]
    gsis |= {"zeroA": "00-zeroA", "zeroB": "00-zeroB", "zeroC": "00-zeroC"}
    for pid, v in (("zeroA", 0.0), ("zeroB", 0.0), ("zeroC", 0.001)):
        comps = {c: v for c in MODELED_COMPONENTS}
        rows += [_opp_row(f"00-{pid}", w, **comps) for w in range(1, 6)]
    lines += extra
    gsis |= extra_gsis
    rows += extra_rows
    agg: dict[str, dict[str, float]] = {}
    games: dict[str, int] = {}
    for r in rows:
        a = agg.setdefault(r["player_id"], {})
        for col, key in MODELED_COMPONENTS.items():
            a[key] = a.get(key, 0.0) + r[col]
        games[r["player_id"]] = games.get(r["player_id"], 0) + 1
    opp = {g: OpportunityXfp(g, games[g], c) for g, c in agg.items()}
    return build_board_from_lines(CFG, lines, gsis_by_id=gsis, opp=opp)


def test_f10_a_zero_or_negative_view_ranks_last_and_disagrees() -> None:
    by = {e.player_id: e for e in _injured_board([], {}, []).entries}
    assert by["zeroA"].modeled_xfp + by["zeroA"].carried == pytest.approx(0.0)
    assert by["zeroB"].modeled_xfp + by["zeroB"].carried == pytest.approx(-8.0)
    ranks = {k: by[k].opp_rank for k in ("zeroA", "zeroB", "zeroC")}
    assert min(ranks.values()) > 30  # all below the 30 ordinary receivers
    assert by["zeroB"].opp_rank == 33  # the lowest view (negative) is last
    assert by["zeroA"].opp_rank == 32 and by["zeroC"].opp_rank == 31
    assert by["zeroA"].deviation and by["zeroB"].deviation and by["zeroC"].deviation
    assert DEVIATION_BAND < 30


def test_f10_rookies_idp_and_kickers_keep_the_consensus_fallback_even_with_a_row() -> None:
    rookie = _wr("rook", 50, years_exp=0)
    idp = RawPlayerLine("lb1", "Made lb1", "LB", frozenset({"LB"}), "AAA",
                        stats={"idp_tkl_solo": 70.0}, years_exp=4)
    kick = RawPlayerLine("k1", "Made k1", "K", frozenset({"K"}), "AAA",
                         stats={"fgm": 25.0}, years_exp=4)
    rows = [_opp_row(g, w, receptions_exp=3.0, rec_yards_gained_exp=60.0)
            for g in ("00-rook", "00-lb1", "00-k1") for w in range(1, 18)]
    board = _injured_board([rookie, idp, kick],
                           {"rook": "00-rook", "lb1": "00-lb1", "k1": "00-k1"}, rows)
    by = {e.player_id: e for e in board.entries}
    for pid in ("rook", "lb1", "k1"):
        assert by[pid].modeled_xfp == 0.0 and by[pid].carried == 0.0, pid
    assert by["rook"].model == "rookie"
    assert not [f for f in by["lb1"].flags + by["k1"].flags if f.startswith("opp")]


# ===== F12: modeled and carried are two numbers ==================================================


def test_f12_the_view_is_modeled_plus_carried_and_the_two_are_kept_apart() -> None:
    from audible.draft.opportunity import OpportunityXfp, modeled_xfp

    stats = {"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0, "fum_lost": 3.0, "rec_40p": 2.0}
    line = _wr("w1", 3, stats=stats)
    comp = {"rec": 100.0, "rec_yd": 1300.0, "rec_td": 9.0}
    o = OpportunityXfp("00-W1", 17, comp)
    board = build_board_from_lines(CFG, [line], gsis_by_id={"w1": "00-W1"}, opp={"00-W1": o})
    e = board.entries[0]
    scoring = CFG.scoring_for("WR")
    assert carried_value(stats, scoring) != 0.0
    assert e.carried == pytest.approx(carried_value(stats, scoring))
    assert e.modeled_xfp == pytest.approx(modeled_xfp(o, scoring))
    consensus = e.consensus
    gap = e.modeled_xfp + e.carried - consensus
    assert f"opp{gap:+.0f}" in e.flags or f"opp{gap:.0f}" in e.flags


# ===== F13: an accent is folded, not deleted =====================================================


def test_f13_normalize_name_folds_accents_and_still_deletes_a_hyphen() -> None:
    assert normalize_name("José Núñez Jr.") == "jose nunez"
    assert normalize_name("José Núñez Jr.") == normalize_name("Jose Nunez")
    assert normalize_name("De-Von O'Brien-Smith III") == "devon obriensmith"
    assert normalize_name("Ja'Marr Chase") == "jamarr chase"
    assert normalize_name(None) == "" and normalize_name("") == ""


def test_f13_the_espn_supplement_matches_the_accent_and_the_hyphen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from audible.draft.espn_ids import build_supplement

    monkeypatch.delenv("AUDIBLE_ESPN_NAME_MATCH", raising=False)
    pool = [{"player": {"id": 9001, "fullName": "De-Von Madeup", "defaultPositionId": 2}},
            {"player": {"id": 9002, "fullName": "José Madeup", "defaultPositionId": 3}}]
    catalog = {"s1": {"position": "RB", "full_name": "DeVon Madeup"},
               "s2": {"position": "WR", "full_name": "Jose Madeup"}}
    assert build_supplement(pool, catalog) == {"9001": "s1", "9002": "s2"}
