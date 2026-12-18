"""GATES for sim/dst.py: weekly D/ST points from nflverse play-by-play. Hand-built rows only.

The attributions are this repo's vocabulary and UNVERIFIED against ESPN until pitch gate G3;
these gates pin the arithmetic and the tier edges, not ESPN's agreement.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest

from . import dst

_DAVIS = Path(__file__).resolve().parent.parent / "leagues" / "espn_davis_drive.toml"
DAVIS = tomllib.loads(_DAVIS.read_text())["scoring"]

TABLE_A = {k: v for k, v in DAVIS.items() if k.startswith("pts_allow_")}
TABLE_B = {
    "pts_allow_0": 10,
    "pts_allow_1_6": 7,
    "pts_allow_7_13": 4,
    "pts_allow_14_20": 2,
    "pts_allow_28_34": -2,
    "pts_allow_35_45": -6,
    "pts_allow_46p": -9,
}

EXPECT_A = {
    0: 5,
    1: 4,
    6: 4,
    7: 3,
    13: 3,
    14: 1,
    20: 1,
    21: 0,
    27: 0,
    28: -1,
    34: -1,
    35: -4,
    45: -4,
    46: -4,
}
EXPECT_B = {
    0: 10,
    1: 7,
    6: 7,
    7: 4,
    13: 4,
    14: 2,
    20: 2,
    21: 0,
    27: 0,
    28: -2,
    34: -2,
    35: -6,
    45: -6,
    46: -9,
}


def play(
    game: str = "G1",
    *,
    week: int = 1,
    home: str = "A",
    away: str = "B",
    hs: int = 0,
    as_: int = 0,
    season_type: str = "REG",
    **kw: Any,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "game_id": game,
        "season": 2025,
        "week": week,
        "season_type": season_type,
        "home_team": home,
        "away_team": away,
        "home_score": hs,
        "away_score": as_,
        "posteam": None,
        "defteam": None,
        "sack": 0,
        "interception": 0,
        "fumble_lost": 0,
        "fumble_recovery_1_team": None,
        "touchdown": 0,
        "td_team": None,
        "return_touchdown": 0,
        "safety": 0,
        "punt_blocked": 0,
        "field_goal_result": None,
        "extra_point_result": None,
    }
    row.update(kw)
    return row


def line(pa: int) -> dst.DstLine:
    return dst.DstLine(0, 0, 0, 0, 0, 0, pa, pa)


def test_davis_table_is_what_the_tests_assume() -> None:
    assert TABLE_A == {
        "pts_allow_0": 5,
        "pts_allow_1_6": 4,
        "pts_allow_7_13": 3,
        "pts_allow_14_20": 1,
        "pts_allow_28_34": -1,
        "pts_allow_35p": -4,
    }


def test_1_hand_summed_game() -> None:
    # A (home) allows 13: 3 sacks, an interception returned for a TD, one fumble recovery.
    rows = [play(hs=20, as_=13, posteam="B", defteam="A", sack=1) for _ in range(3)]
    rows.append(
        play(
            hs=20,
            as_=13,
            posteam="B",
            defteam="A",
            interception=1,
            touchdown=1,
            td_team="A",
            return_touchdown=1,
        )
    )
    rows.append(
        play(hs=20, as_=13, posteam="B", defteam="A", fumble_lost=1, fumble_recovery_1_team="A")
    )
    a = dst.team_week_lines(rows)[(2025, 1, "A")]
    assert (a.sack, a.int, a.fum_rec, a.def_td, a.points_allowed) == (3, 1, 1, 1, 13)
    # 3 sacks*1 + 1 int*2 + 1 fum_rec*2 + 1 def_td*6 + 7-13 tier 3
    assert dst.dst_points(a, DAVIS) == 3 * 1 + 2 + 2 + 6 + 3 == 16


@pytest.mark.parametrize(("table", "expect"), [(TABLE_A, EXPECT_A), (TABLE_B, EXPECT_B)])
def test_2_tier_boundaries(table: dict[str, float], expect: dict[int, float]) -> None:
    got = {pa: dst.dst_points(line(pa), table) for pa in expect}
    assert got == expect


def test_3_bad_tables_raise() -> None:
    with pytest.raises(ValueError):
        dst.dst_points(line(10), {"sack": 1, "int": 2})
    with pytest.raises(ValueError):
        dst.dst_points(line(10), {**TABLE_A, "pts_allow_46p": -9})
    with pytest.raises(ValueError):
        dst.dst_points(line(10), {**TABLE_A, "pts_allow_35_45": -6})


def test_3b_missing_non_tier_key_scores_zero() -> None:
    sacky = dst.DstLine(2, 0, 0, 0, 0, 0, 10, 10)
    assert dst.dst_points(sacky, TABLE_A) == 3  # no 'sack' key -> 0 for sacks, tier 7-13 only


def test_4_bye_week_has_no_key() -> None:
    lines = dst.team_week_lines([play(week=1), play("G2", week=2, home="C", away="D")])
    assert (2025, 1, "A") in lines and (2025, 2, "A") not in lines
    assert (2025, 2, "C") in lines


def test_5_postseason_ignored() -> None:
    rows = [play(season_type="POST", posteam="B", defteam="A", sack=1, hs=10, as_=3)]
    assert dst.team_week_lines(rows) == {}
    rows.append(play("G2", week=2, hs=3, as_=0, posteam="B", defteam="A", sack=1))
    assert set(dst.team_week_lines(rows)) == {(2025, 2, "A"), (2025, 2, "B")}


def test_6_punt_return_td_changes_points_allowed_by_six() -> None:
    # B returns a punt for a TD against A; B ends with 28, A with 10.
    rows = [
        play(hs=10, as_=28, posteam="A", defteam="B", touchdown=1, td_team="B", return_touchdown=1),
        play(hs=10, as_=28, posteam="B", defteam="A"),
    ]
    lines = dst.team_week_lines(rows)
    a, b = lines[(2025, 1, "A")], lines[(2025, 1, "B")]
    assert a.points_allowed == 28
    assert a.points_allowed - a.points_allowed_excluding_return_tds == 6
    assert b.def_td == 1
    assert b.points_allowed == 10 and b.points_allowed_excluding_return_tds == 10
    # 28 allowed -> 28-34 tier (-1); 22 without the return TD -> the unpaid 21-27 tier (0)
    assert dst.dst_points(a, DAVIS) == -1 and dst.dst_points(a, DAVIS, exclude_return_tds=True) == 0


def test_7_kicking_teams_own_recovery_is_not_fum_rec() -> None:
    rows = [
        # A kicks off, A recovers its own (non-lost) fumble: nothing for anyone.
        play(posteam="A", defteam="B", fumble_lost=0, fumble_recovery_1_team="A"),
        # B fumbles and B recovers (lost flag set, same team as posteam): not a takeaway.
        play(posteam="B", defteam="A", fumble_lost=1, fumble_recovery_1_team="B"),
        # B fumbles and A recovers: a real one.
        play(posteam="B", defteam="A", fumble_lost=1, fumble_recovery_1_team="A"),
    ]
    lines = dst.team_week_lines(rows)
    assert lines[(2025, 1, "A")].fum_rec == 1
    assert lines[(2025, 1, "B")].fum_rec == 0
