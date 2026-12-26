"""Player-id joins (review player-ids-2026-12-25: F2, F3, F4, F5, F6, F7; board-numbers F3).

A number must never come from another man's id, and must never depend on the order of rows:

* F3  an id that the id map pairs with more than one other id joins nothing (crosswalk and usage);
* F6  ids are compared without the blanks around them, and a blank is not an id;
* F2  a player with plays for two teams has ONE route participation for the season;
* F4  a rookie's draft pick is joined by gsis id, by name only when name+position is unique;
* F7  a player listed twice in the season roster file is on his latest row's team, or on none;
* F5  a source that did not load is named in ``missing_sources``, the others still load;
* board F3  players with the same ADP are ranked by player id, not by the order of the feed.

Offline: ``nflreadpy`` is a fake returning small made-up frames in its column shapes, the disk
cache lives in ``tmp_path``. Ids and names are made up.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from audible.adapters import nflverse
from audible.adapters.cache import FrameCache
from audible.config.loader import load_league
from audible.crosswalk import Crosswalk
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.rookies import DraftCapital, load_draft_capital
from audible.draft.usage import load_usage
from audible.models import RawPlayerLine

pl = pytest.importorskip("polars")

REPO = Path(__file__).resolve().parents[1]
W1, W15 = "2026-09-03T07:00:00Z", "2026-12-17T07:00:00Z"


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """``fake(**loaders)``: the real adapter functions over a fake nflreadpy, cache in tmp_path."""
    monkeypatch.setattr(nflverse, "FrameCache", lambda *a, **k: FrameCache(tmp_path))
    monkeypatch.setattr(nflverse, "_ORIGINS", {})
    monkeypatch.setattr(nflverse, "_EMPTY_ANSWERS", {}, raising=False)

    def install(**loaders: Any) -> None:
        # a new set of loaders is a new download: nothing from an earlier call stays on disk
        for path in tmp_path.glob("*"):
            if path.is_file():
                path.unlink()
        nflverse._EMPTY_ANSWERS.clear()
        monkeypatch.setattr(nflverse, "_require_nflreadpy", lambda: SimpleNamespace(**loaders))

    return install


def _line(pid: str, pos: str = "WR", *, name: str | None = None, team: str | None = "AAA",
          gsis: str | None = None, years_exp: int | None = 3,
          stats: dict[str, float] | None = None) -> RawPlayerLine:
    return RawPlayerLine(
        pid, name or pid, pos, frozenset({pos}), team,
        stats=stats if stats is not None else {"rec": 30.0, "rec_yd": 300.0},
        ids={"gsis_id": gsis} if gsis else {}, years_exp=years_exp,
    )


def _ids(rows: list[dict[str, Any]]) -> Any:
    cols = ("sleeper_id", "gsis_id", "pfr_id")
    return pl.DataFrame({c: [r.get(c) for r in rows] for c in cols},
                        schema={c: pl.String for c in cols})


def _part(plays: list[tuple[str, list[str], str]]) -> Any:
    """load_participation's shape: possession_team, offense_players ('a;b;c'), route."""
    return pl.DataFrame({
        "possession_team": [t for t, _, _ in plays],
        "offense_players": [";".join(p) for _, p, _ in plays],
        "route": [r for _, _, r in plays],
    })


def _depth(rows: list[tuple[str, str, str, str, int]]) -> Any:
    """(dt, team, gsis, pos, rank) -> load_depth_charts' shape."""
    return pl.DataFrame({
        "dt": [r[0] for r in rows], "team": [r[1] for r in rows], "gsis_id": [r[2] for r in rows],
        "pos_abb": [r[3] for r in rows], "pos_name": [r[3] for r in rows],
        "pos_slot": [1] * len(rows), "pos_rank": [r[4] for r in rows],
    })


# ===== F3: an id with two partners joins nothing =================================================

AMBIGUOUS_MAP = [
    # 9001 carries two gsis ids (a stale second row); 9002 and 9003 share one gsis id.
    {"sleeper_id": "9001", "gsis_id": "00-S", "pfr_id": "StarSt00"},
    {"sleeper_id": "9001", "gsis_id": "00-B", "pfr_id": "BackBa00"},
    {"sleeper_id": "9002", "gsis_id": "00-X", "pfr_id": "XavXa00"},
    {"sleeper_id": "9003", "gsis_id": "00-X", "pfr_id": None},
    {"sleeper_id": "9004", "gsis_id": "00-OK", "pfr_id": "OkOk00"},
]


@pytest.mark.parametrize("reverse", [False, True])
def test_f3_crosswalk_an_id_with_two_partners_resolves_to_nothing(reverse: bool) -> None:
    rows = list(reversed(AMBIGUOUS_MAP)) if reverse else AMBIGUOUS_MAP
    xw = Crosswalk(rows)
    got = {pid: xw.resolve(_line(pid)).gsis_id for pid in ("9001", "9002", "9003", "9004")}
    assert got == {"9001": None, "9002": None, "9003": None, "9004": "00-OK"}


def test_f3_the_crosswalk_report_counts_what_it_dropped() -> None:
    report = Crosswalk(AMBIGUOUS_MAP).resolve_all([_line("9001"), _line("9004")])
    # ambiguous ids: sleeper 9001 (two gsis) and gsis 00-X (two sleeper ids)
    assert report.dropped == 2
    assert Crosswalk([{"sleeper_id": "1", "gsis_id": "00-1"}]).resolve_all([]).dropped == 0


def test_f3_two_identical_rows_are_one_row_and_still_join() -> None:
    row = {"sleeper_id": "9001", "gsis_id": "00-S", "pfr_id": "StarSt00"}
    xw = Crosswalk([row, dict(row)])
    assert xw.resolve(_line("9001")).gsis_id == "00-S"
    assert xw.resolve_all([_line("9001")]).dropped == 0


def test_f3_a_blank_is_not_an_id_so_it_is_not_a_second_partner() -> None:
    xw = Crosswalk([
        {"sleeper_id": "9001", "gsis_id": "00-S"}, {"sleeper_id": "9001", "gsis_id": ""},
        {"sleeper_id": "9001", "gsis_id": "  "}, {"sleeper_id": "9001", "gsis_id": None},
        {"sleeper_id": " ", "gsis_id": "00-S"},
    ])
    assert xw.resolve(_line("9001")).gsis_id == "00-S"
    assert xw.resolve_all([_line("9001")]).dropped == 0


def test_f3_a_catalog_gsis_still_wins_over_an_ambiguous_map() -> None:
    xw = Crosswalk(AMBIGUOUS_MAP)
    got = xw.resolve(_line("9001", gsis="00-CAT"))
    assert (got.gsis_id, got.source) == ("00-CAT", "catalog")


STATS = pl.DataFrame({
    "player_id": ["00-S", "00-S", "00-B", "00-B", "00-X", "00-OK"], "week": [1, 2, 1, 2, 1, 1],
    "target_share": [0.30, 0.30, 0.02, 0.02, 0.20, 0.10],
    "air_yards_share": [0.40, 0.40, 0.01, 0.01, 0.25, 0.15],
}) if pl else None


@pytest.mark.parametrize("reverse", [False, True])
def test_f3_usage_an_id_with_two_partners_gets_no_number(fake: Any, reverse: bool) -> None:
    rows = list(reversed(AMBIGUOUS_MAP)) if reverse else AMBIGUOUS_MAP
    fake(load_ff_playerids=lambda: _ids(rows), load_player_stats=lambda s, summary_level: STATS)
    t = load_usage(2025, 2026, byes={})
    for pid in ("9001", "9002", "9003"):
        assert t.get(pid).target_share is None and t.get(pid).air_yards_share is None, pid
    assert t.get("9004").target_share == pytest.approx(0.10)


def test_f3_usage_judges_the_gsis_pair_and_the_pfr_pair_each_by_itself(fake: Any) -> None:
    """9001 has two gsis ids (no target share) but ONE pfr id, so his snap share still joins."""
    snaps = pl.DataFrame({"pfr_player_id": ["StarSt00"], "offense_pct": [0.8]})
    rows = [AMBIGUOUS_MAP[0], {**AMBIGUOUS_MAP[1], "pfr_id": "StarSt00"}]
    fake(load_ff_playerids=lambda: _ids(rows),
         load_player_stats=lambda s, summary_level: STATS, load_snap_counts=lambda s: snaps)
    c = load_usage(2025, 2026, byes={}).get("9001")
    assert c.target_share is None and c.snap_share == pytest.approx(0.8)


def test_f3_usage_identical_rows_join_and_the_drop_is_logged_once(
    fake: Any, caplog: pytest.LogCaptureFixture
) -> None:
    rows = [AMBIGUOUS_MAP[4], dict(AMBIGUOUS_MAP[4])] + AMBIGUOUS_MAP[:4]
    fake(load_ff_playerids=lambda: _ids(rows), load_player_stats=lambda s, summary_level: STATS)
    with caplog.at_level(logging.INFO, logger="audible.draft.usage"):
        t = load_usage(2025, 2026, byes={})
    assert t.get("9004").target_share == pytest.approx(0.10)
    dropped = [r for r in caplog.records if "ambiguous" in r.getMessage()]
    assert len(dropped) == 1 and "2 ambiguous ids" in dropped[0].getMessage()


# ===== F6: blanks around an id ==================================================================


def test_f6_crosswalk_trims_the_catalog_id_and_a_blank_catalog_id_falls_back() -> None:
    xw = Crosswalk([{"sleeper_id": "9302", "gsis_id": " 00-0000002 "}])
    padded = xw.resolve(_line("9301", gsis=" 00-0000001"))
    assert (padded.gsis_id, padded.source) == ("00-0000001", "catalog")
    blank = xw.resolve(_line("9302", gsis="   "))
    assert (blank.gsis_id, blank.source) == ("00-0000002", "ff_playerids")
    nothing = xw.resolve(_line("9399", gsis="   "))
    assert nothing.gsis_id is None and not nothing.matched and nothing.source == "unmatched"


def test_f6_a_padded_catalog_id_reaches_the_opportunity_overlay() -> None:
    cfg = load_league(REPO / "leagues" / "sleeper_boyfun.toml")
    from audible.draft.opportunity import OpportunityXfp

    comp = {"rec": 110.0, "rec_yd": 1400.0, "rec_td": 9.0}
    opp = {"00-0000001": OpportunityXfp("00-0000001", 17, dict(comp))}
    line = _line("9301", stats={"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0})
    board = build_board_from_lines(cfg, [line], gsis_by_id={"9301": " 00-0000001 "}, opp=opp)
    assert board.entries[0].modeled_xfp > 0 and "opp+125" in board.entries[0].flags


def test_f6_the_opportunity_table_is_keyed_without_blanks(fake: Any) -> None:
    from audible.draft.coverage import MODELED_COMPONENTS

    # every modeled component is present (a frame without one gives no view at all), the
    # others are 0.0
    frame = pl.DataFrame({
        "player_id": [" 00-0000001", "00-0000001 "], "season": [2025, 2025],
        **{c: ([100.0, 50.0] if c == "rec_yards_gained_exp" else [0.0, 0.0])
           for c in MODELED_COMPONENTS},
    })
    fake(load_ff_opportunity=lambda seasons, stat_type: frame)
    out = season_opportunity([2025])
    assert list(out) == ["00-0000001"] and out["00-0000001"].gsis_id == "00-0000001"
    assert out["00-0000001"].games == 2 and out["00-0000001"].components["rec_yd"] == 150.0


def test_f6_usage_joins_ids_written_with_a_blank_in_any_nflverse_table(fake: Any) -> None:
    ids = _ids([{"sleeper_id": "9401", "gsis_id": "00-P", "pfr_id": "PadPa00"}])
    dc = _depth([(W15, "AAA", " 00-P", "WR", 1)])
    pt = _part([("AAA", ["00-P ", "00-Q"], "GO")] * 3 + [("AAA", ["00-Q"], "GO")])
    stats = pl.DataFrame({"player_id": [" 00-P"], "week": [1], "target_share": [0.25],
                          "air_yards_share": [0.3]})
    fake(load_ff_playerids=lambda: ids, load_depth_charts=lambda s: dc,
         load_participation=lambda s: pt, load_player_stats=lambda s, summary_level: stats,
         load_snap_counts=lambda s: pl.DataFrame({"pfr_player_id": ["PadPa00"],
                                                  "offense_pct": [0.8]}))
    c = load_usage(2025, 2026, byes={}).get("9401")
    assert (c.target_share, c.route_participation, c.snap_share, c.depth_slot) == (
        0.25, 0.75, 0.8, "WR1")


def test_f6_signals_are_keyed_without_blanks(fake: Any) -> None:
    from audible.draft import signals

    ros = pl.DataFrame({"gsis_id": [" 00-A ", "00-B"], "team": ["AAA", "BBB"]})
    ps = pl.DataFrame({"player_id": ["00-A "], "team": ["AAA"], "week": [1],
                       "targets": [5], "carries": [0]})
    fake(load_rosters=lambda s: ros, load_player_stats=lambda s, summary_level: ps)
    assert signals.current_team_by_gsis(2026) == {"00-A": "AAA", "00-B": "BBB"}
    assert set(signals.trajectory_factors(2025)) == {"00-A"}
    # 00-A is still on AAA, so nothing was vacated
    assert signals.team_vacated_shares(2025, 2026) == {}


# ===== F2: one route participation for the season ================================================


def _traded_plays(reverse: bool) -> list[tuple[str, list[str], str]]:
    plays = [("AAA", ["00-T", "00-A1"], "GO")] * 200 + [("AAA", ["00-A1"], "GO")] * 200
    plays += [("BBB", ["00-T", "00-B1"], "GO")] * 380 + [("BBB", ["00-B1"], "GO")] * 20
    plays += [("BBB", ["00-T"], "")] * 50  # no route charted: not a route play
    return list(reversed(plays)) if reverse else plays


@pytest.mark.parametrize("reverse", [False, True])
def test_f2_a_traded_player_has_one_route_participation_for_the_season(
    fake: Any, reverse: bool
) -> None:
    fake(load_participation=lambda seasons: _part(_traded_plays(reverse)))
    frame = nflverse.route_participation_frame(2025)
    assert frame.filter(pl.col("gsis_id") == "00-T").height == 1
    assert frame["gsis_id"].n_unique() == frame.height
    row = frame.filter(pl.col("gsis_id") == "00-T").row(0, named=True)
    assert row["route_participation"] == pytest.approx((200 + 380) / (400 + 400))


@pytest.mark.parametrize("reverse", [False, True])
def test_f2_usage_shows_that_one_value_on_every_build(fake: Any, reverse: bool) -> None:
    ids = _ids([{"sleeper_id": "9001", "gsis_id": "00-T", "pfr_id": "TradeTr00"}])
    fake(load_ff_playerids=lambda: ids,
         load_participation=lambda seasons: _part(_traded_plays(reverse)))
    assert load_usage(2025, 2026, byes={}).get("9001").route_participation == pytest.approx(0.725)


# ===== F4: a rookie's draft pick ===============================================================

PICKS = [
    {"round": 1, "pick": 9, "position": "LB", "team": "AAA", "gsis_id": None,
     "pfr_player_name": "Made Up Smith"},
    {"round": 2, "pick": 40, "position": "WR", "team": "BBB", "gsis_id": None,
     "pfr_player_name": "Twin Name"},
    {"round": 6, "pick": 190, "position": "TE", "team": "CCC", "gsis_id": None,
     "pfr_player_name": "Twin Name"},
    {"round": 3, "pick": 70, "position": "SAF", "team": "DDD", "gsis_id": None,
     "pfr_player_name": "Safe Man"},
    {"round": 4, "pick": 110, "position": "DE", "team": "EEE", "gsis_id": None,
     "pfr_player_name": "Same Group"},
    {"round": 5, "pick": 150, "position": "DT", "team": "EEE", "gsis_id": None,
     "pfr_player_name": "Same Group"},
    {"round": 7, "pick": 230, "position": "WR", "team": "FFF", "gsis_id": "00-DRAFTED",
     "pfr_player_name": "Id Matched"},
]


def _rookie_board(fake: Any, lines: list[RawPlayerLine], gsis_by_id: dict[str, str | None]
                  | None = None) -> dict[str, tuple[str, ...]]:
    fake(load_draft_picks=lambda seasons: pl.DataFrame(PICKS))
    by_gsis, by_name = load_draft_capital(2026)
    cfg = load_league(REPO / "leagues" / "sleeper_boyfun.toml")
    board = build_board_from_lines(cfg, lines, gsis_by_id=gsis_by_id, dc_by_gsis=by_gsis,
                                   dc_by_name=by_name)
    return {e.player_id: tuple(f for f in e.flags if f.startswith("R")) for e in board.entries}


def test_f4_a_name_alone_does_not_give_a_rookie_another_mans_pick(fake: Any) -> None:
    flags = _rookie_board(fake, [
        _line("9201", "RB", name="Made Up Smith", years_exp=0),         # undrafted RB, LB's name
        _line("9202", "WR", name="Twin Name", years_exp=0),             # the round-2 WR
        _line("9203", "TE", name="Twin Name", years_exp=0),             # the round-6 TE
        _line("9204", "LB", name="Made Up Smith Jr.", years_exp=0),     # the real LB
    ])
    assert flags == {"9201": (), "9202": ("R2.040",), "9203": ("R6.190",), "9204": ("R1.009",)}


def test_f4_the_group_is_the_sleeper_bucket_plus_saf_to_db(fake: Any) -> None:
    flags = _rookie_board(fake, [_line("9301", "DB", name="Safe Man", years_exp=0)])
    assert flags["9301"] == ("R3.070",)


def test_f4_two_draftees_of_one_name_and_group_give_no_flag(fake: Any) -> None:
    # DE and DT are both the DL group: "Same Group" occurs twice in the class
    flags = _rookie_board(fake, [_line("9302", "DL", name="Same Group", years_exp=0)])
    assert flags["9302"] == ()


def test_f4_two_board_rookies_of_one_name_and_group_give_no_flag(fake: Any) -> None:
    flags = _rookie_board(fake, [
        _line("9401", "LB", name="Made Up Smith", years_exp=0),
        _line("9402", "LB", name="Made Up Smith Jr.", years_exp=0),
    ])
    assert flags == {"9401": (), "9402": ()}


def test_f4_a_veteran_of_the_same_name_does_not_make_the_rookie_ambiguous(fake: Any) -> None:
    flags = _rookie_board(fake, [
        _line("9501", "LB", name="Made Up Smith", years_exp=0),
        _line("9502", "LB", name="Made Up Smith", years_exp=6),
    ])
    assert flags["9501"] == ("R1.009",) and flags["9502"] == ()


def test_f4_the_gsis_id_joins_before_any_name(fake: Any) -> None:
    flags = _rookie_board(
        fake, [_line("9601", "WR", name="Another Name", years_exp=0)], {"9601": " 00-DRAFTED "}
    )
    assert flags["9601"] == ("R7.230",)


def test_f4_load_draft_capital_keys_the_name_lookup_by_name_and_group(fake: Any) -> None:
    fake(load_draft_picks=lambda seasons: pl.DataFrame(PICKS))
    _, by_name = load_draft_capital(2026)
    assert by_name[("twin name", "WR")] == DraftCapital(2, 40, "WR", "BBB")
    assert by_name[("twin name", "TE")] == DraftCapital(6, 190, "TE", "CCC")
    assert ("same group", "DL") not in by_name  # two draftees: no key at all


# ===== F7: a player listed twice in the season roster file ========================================

PS = pl.DataFrame({
    "player_id": ["00-T", "00-T", "00-A", "00-B", "00-RET", "00-B2"],
    "team": ["AAA", "BBB", "AAA", "BBB", "AAA", "BBB"],
    "week": [3, 12, 3, 12, 5, 6],
    "targets": [40, 30, 60, 70, 20, 0],
    "carries": [0, 0, 0, 0, 0, 0],
}) if pl else None


def _roster(rows: list[tuple[str, str, int | None]], with_week: bool) -> Any:
    cols = {"gsis_id": [r[0] for r in rows], "team": [r[1] for r in rows]}
    if with_week:
        cols["week"] = [r[2] for r in rows]
    return pl.DataFrame(cols, schema={**{"gsis_id": pl.String, "team": pl.String},
                                      **({"week": pl.Int64} if with_week else {})})


def _signals(fake: Any, rows: list[tuple[str, str, int | None]], with_week: bool,
             reverse: bool) -> tuple[dict[str, str], dict[str, float]]:
    from audible.draft import signals

    ros = _roster(list(reversed(rows)) if reverse else rows, with_week)
    fake(load_player_stats=lambda s, summary_level: PS, load_rosters=lambda s: ros)
    vac = signals.team_vacated_shares(2025, 2026)
    return signals.current_team_by_gsis(2026), {k: round(v.target, 3) for k, v in vac.items()}


OTHERS: list[tuple[str, str, int | None]] = [
    ("00-A", "AAA", 1), ("00-B", "BBB", 1), ("00-B2", "BBB", 1)]


@pytest.mark.parametrize("reverse", [False, True])
def test_f7_the_latest_week_decides_the_team_in_both_functions(fake: Any, reverse: bool) -> None:
    rows = [("00-T", "AAA", 3), ("00-T", "BBB", 12)] + OTHERS
    cur, vac = _signals(fake, rows, True, reverse)
    assert cur["00-T"] == "BBB"
    # he is on BBB now: AAA lost his 40 and RET's 20 of 120 targets, BBB lost nobody
    assert vac == {"AAA": 0.5}


@pytest.mark.parametrize("reverse", [False, True])
def test_f7_two_teams_in_his_latest_week_means_no_team_and_no_vacated_share(
    fake: Any, reverse: bool
) -> None:
    rows = [("00-T", "AAA", 12), ("00-T", "BBB", 12)] + OTHERS
    cur, vac = _signals(fake, rows, True, reverse)
    assert "00-T" not in cur
    assert vac == {"AAA": 0.167}  # only RET's 20 of 120: 00-T is left out, not counted as gone


@pytest.mark.parametrize("reverse", [False, True])
def test_f7_two_teams_and_no_week_column_means_no_team(fake: Any, reverse: bool) -> None:
    rows = [("00-T", "AAA", None), ("00-T", "BBB", None)] + OTHERS
    cur, vac = _signals(fake, rows, False, reverse)
    assert "00-T" not in cur and vac == {"AAA": 0.167}


@pytest.mark.parametrize("reverse", [False, True])
def test_f7_a_repeated_row_of_one_team_is_still_that_team(fake: Any, reverse: bool) -> None:
    rows = [("00-T", "BBB", 12), ("00-T", "BBB", 12)] + OTHERS
    cur, vac = _signals(fake, rows, True, reverse)
    assert cur["00-T"] == "BBB" and vac == {"AAA": 0.5}


# ===== F5: a source that did not load is named ===================================================

GOOD_IDS = _ids([{"sleeper_id": "9001", "gsis_id": "00-TOP", "pfr_id": "TopTo00"}])
GOOD_STATS = pl.DataFrame({"player_id": ["00-TOP"], "week": [1], "target_share": [0.31],
                           "air_yards_share": [0.4]})
GOOD_SNAPS = pl.DataFrame({"pfr_player_id": ["TopTo00"], "offense_pct": [0.9]})
GOOD_PART = _part([("AAA", ["00-TOP"], "GO")])
GOOD_DEPTH = _depth([(W15, "AAA", "00-TOP", "RB", 1)])


def _all(**over: Any) -> dict[str, Any]:
    loaders: dict[str, Any] = {
        "load_ff_playerids": lambda: GOOD_IDS,
        "load_player_stats": lambda s, summary_level: GOOD_STATS,
        "load_snap_counts": lambda s: GOOD_SNAPS,
        "load_participation": lambda s: GOOD_PART,
        "load_depth_charts": lambda s: GOOD_DEPTH,
    }
    loaders.update(over)
    return loaders


def test_f5_everything_loads_and_nothing_is_named(fake: Any) -> None:
    fake(**_all())
    t = load_usage(2025, 2026, byes={})
    assert t.missing_sources == ()
    c = t.get("9001")
    assert (c.target_share, c.snap_share, c.route_participation, c.depth_slot) == (
        0.31, 0.9, 1.0, "RB1")


def test_f5_a_renamed_player_column_is_named_and_the_other_sources_still_load(fake: Any) -> None:
    fake(**_all(load_player_stats=lambda s, summary_level: GOOD_STATS.rename(
        {"player_id": "gsis_id"})))
    t = load_usage(2025, 2026, byes={})
    assert t.missing_sources == ("player_stats",)
    c = t.get("9001")
    assert c.target_share is None and c.snap_share == pytest.approx(0.9)
    assert c.route_participation == 1.0 and c.depth_slot == "RB1"


def test_f5_an_empty_id_map_names_ff_playerids(fake: Any) -> None:
    fake(**_all(load_ff_playerids=lambda: GOOD_IDS.clear()))
    assert "ff_playerids" in load_usage(2025, 2026, byes={}).missing_sources


def test_f5_an_id_map_without_its_columns_names_ff_playerids(fake: Any) -> None:
    fake(**_all(load_ff_playerids=lambda: GOOD_IDS.rename({"gsis_id": "gsis"})))
    t = load_usage(2025, 2026, byes={})
    assert "ff_playerids" in t.missing_sources
    # the pfr pair is still there, so the snap share still joins
    assert t.get("9001").snap_share == pytest.approx(0.9)


@pytest.mark.parametrize("name, loader, col_gone", [
    ("snap_counts", "load_snap_counts", "offense_pct"),
    ("snap_counts", "load_snap_counts", "pfr_player_id"),
    ("participation", "load_participation", "offense_players"),
    ("depth_charts", "load_depth_charts", "pos_rank"),
])
def test_f5_a_missing_column_names_its_source(
    fake: Any, name: str, loader: str, col_gone: str
) -> None:
    good = {"load_snap_counts": GOOD_SNAPS, "load_participation": GOOD_PART,
            "load_depth_charts": GOOD_DEPTH}[loader]
    broken = good.drop(col_gone)
    fake(**_all(**{loader: lambda s: broken}))
    t = load_usage(2025, 2026, byes={})
    assert t.missing_sources == (name,)
    assert t.get("9001").target_share == pytest.approx(0.31)


@pytest.mark.parametrize("name, loader", [
    ("player_stats", "load_player_stats"), ("snap_counts", "load_snap_counts"),
    ("participation", "load_participation"), ("depth_charts", "load_depth_charts"),
])
def test_f5_an_empty_table_names_its_source(fake: Any, name: str, loader: str) -> None:
    good = {"load_player_stats": GOOD_STATS, "load_snap_counts": GOOD_SNAPS,
            "load_participation": GOOD_PART, "load_depth_charts": GOOD_DEPTH}[loader]
    if loader == "load_player_stats":
        fake(**_all(load_player_stats=lambda s, summary_level: good.clear()))
    else:
        emptied = good.clear()
        fake(**_all(**{loader: lambda s: emptied}))
    assert name in load_usage(2025, 2026, byes={}).missing_sources


def test_f5_one_missing_share_column_names_the_source_and_the_other_still_loads(
    fake: Any,
) -> None:
    fake(**_all(load_player_stats=lambda s, summary_level: GOOD_STATS.drop("air_yards_share")))
    t = load_usage(2025, 2026, byes={})
    assert t.missing_sources == ("player_stats",)
    c = t.get("9001")
    assert c.target_share == pytest.approx(0.31) and c.air_yards_share is None


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_f5_the_page_and_the_mcp_note_name_the_source(
    fake: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sleeper_config: Any
) -> None:
    """The real `load_usage` answer, put on a real service: `build_state` and a tool say it."""
    from audible.adapters import cache as cache_mod
    from audible.server.state import build_state
    from test_mcp import _call
    from test_mcp_names import _service

    monkeypatch.setattr(cache_mod, "DEFAULT_CACHE_DIR", tmp_path / "cache")
    fake(**_all(load_player_stats=lambda s, summary_level: GOOD_STATS.rename(
        {"player_id": "gsis_id"})))
    service = _service(tmp_path / "state", sleeper_config)
    service.usage = load_usage(2025, 2026, byes={})
    assert build_state(service)["usage_degraded"] == ["player_stats"]
    body = await _call(service, "best_available")
    assert body["sync"]["usage_degraded"] == ["player_stats"]
    assert "player_stats" in body["sync"]["warning"]


# ===== board F3: equal ADP is ranked by player id ================================================


@pytest.mark.parametrize("reverse", [False, True])
def test_board_f3_equal_adp_is_ranked_by_player_id_not_by_feed_order(reverse: bool) -> None:
    cfg = load_league(REPO / "leagues" / "sleeper_boyfun.toml")
    market = cfg.adp_market
    lines = [
        _line("w_a", "WR", stats={"rec_yd": 900.0, market: 30.0}),
        _line("w_b", "WR", stats={"rec_yd": 1100.0, market: 30.0}),
        _line("w_c", "WR", stats={"rec_yd": 1300.0, market: 12.0}),
        _line("w_d", "WR", stats={"rec_yd": 500.0, market: 45.0}),
    ]
    board = build_board_from_lines(cfg, list(reversed(lines)) if reverse else lines)
    got = {e.player_id: (e.adp_rank, e.value) for e in board.entries}
    assert [got[p][0] for p in ("w_c", "w_a", "w_b", "w_d")] == [1, 2, 3, 4]
    assert got["w_a"][1] is not None
    # the same four players with the rows in the other order: identical numbers
    again = build_board_from_lines(cfg, list(reversed(lines)) if not reverse else lines)
    assert {e.player_id: (e.adp_rank, e.value) for e in again.entries} == got


def test_f5_a_usage_load_that_fails_whole_is_named_not_buried_in_board_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sleeper_config: Any
) -> None:
    """`warm_board` keeps the board and says `usage` did not load (it used to set `board_error`)."""
    from audible.draft import service as service_mod
    from audible.server import state as state_mod

    board = build_board_from_lines(sleeper_config, [_line("w_a", "WR")])
    monkeypatch.setattr(service_mod, "build_board", lambda config: board)
    monkeypatch.setattr(state_mod, "bye_weeks", lambda season: {})

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the id map is gone")

    monkeypatch.setattr(service_mod, "load_usage", boom)
    svc = service_mod.CockpitService(sleeper_config, state_dir=tmp_path / "state")
    svc.warm_board()
    assert svc.board is board and svc.board_error is None
    assert svc.usage.missing_sources == ("usage",)


# ===== the finer points the mutation run asked for ================================================


def test_f3_usage_the_pfr_pair_is_judged_on_its_own_too(fake: Any) -> None:
    """9001 has two pfr ids (no snap share) and two gsis ids; 9004 has one of each."""
    snaps = pl.DataFrame({"pfr_player_id": ["StarSt00", "OkOk00"], "offense_pct": [0.8, 0.6]})
    fake(load_ff_playerids=lambda: _ids(AMBIGUOUS_MAP), load_snap_counts=lambda s: snaps)
    t = load_usage(2025, 2026, byes={})
    assert t.get("9001").snap_share is None
    assert t.get("9004").snap_share == pytest.approx(0.6)


def test_f6_a_blank_gsis_is_not_a_match() -> None:
    from audible.crosswalk import ResolvedPlayer

    assert not ResolvedPlayer("9", "n", "WR", "   ", "catalog").matched
    assert not ResolvedPlayer("9", "n", "WR", "", "catalog").matched
    assert ResolvedPlayer("9", "n", "WR", " 00-1", "catalog").matched


def test_f6_two_spellings_of_one_id_in_one_table_are_one_player(fake: Any) -> None:
    ids = _ids([{"sleeper_id": "9401", "gsis_id": "00-P", "pfr_id": "PadPa00"}])
    stats = pl.DataFrame({"player_id": [" 00-P", "00-P"], "week": [1, 2],
                          "target_share": [0.2, 0.4], "air_yards_share": [0.1, 0.3]})
    snaps = pl.DataFrame({"pfr_player_id": ["PadPa00 ", "PadPa00"], "offense_pct": [0.5, 0.9]})
    fake(load_ff_playerids=lambda: ids, load_player_stats=lambda s, summary_level: stats,
         load_snap_counts=lambda s: snaps)
    c = load_usage(2025, 2026, byes={}).get("9401")
    assert c.target_share == pytest.approx(0.3) and c.snap_share == pytest.approx(0.7)


def test_f6_a_padded_participation_id_is_looked_up_trimmed(
    monkeypatch: pytest.MonkeyPatch, fake: Any
) -> None:
    ids = _ids([{"sleeper_id": "9401", "gsis_id": "00-P", "pfr_id": None}])
    fake(load_ff_playerids=lambda: ids)
    padded = pl.DataFrame({"gsis_id": [" 00-P"], "route_plays": [3], "team_route_plays": [4],
                           "route_participation": [0.75]})
    monkeypatch.setattr(nflverse, "route_participation_frame", lambda season: padded)
    assert load_usage(2025, 2026, byes={}).get("9401").route_participation == 0.75


def test_f6_the_route_adapter_counts_two_spellings_of_one_id_as_one_player(fake: Any) -> None:
    fake(load_participation=lambda seasons: pl.DataFrame({
        "possession_team": ["AAA", "AAA"], "offense_players": ["00-P ;00-Q", "00-P;00-Q"],
        "route": ["GO", "GO"]}))
    frame = nflverse.route_participation_frame(2025)
    assert frame.filter(pl.col("gsis_id") == "00-P").row(0, named=True)["route_plays"] == 2


def test_f5_a_column_of_the_wrong_kind_costs_its_source_only(fake: Any) -> None:
    """The aggregation is inside the guard too: a list where the id should be."""
    words = GOOD_STATS.with_columns(pl.Series("player_id", [["00-TOP"]]))  # a list: no text
    fake(**_all(load_player_stats=lambda s, summary_level: words))
    t = load_usage(2025, 2026, byes={})
    assert "player_stats" in t.missing_sources
    assert t.get("9001").snap_share == pytest.approx(0.9)
