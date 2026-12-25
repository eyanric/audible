"""``depth_chart_slots_frame``: one row per player, and it must be his POSITION row.

nflverse lists a player once per job, and kick and punt returners are ranked in their own KR
and PR lists. A receiver who is WR3 and PR1 used to keep the PR row (lower rank wins the tie
inside a snapshot) and vanish from the WR chart: the waiver role factor then never saw him
ahead of an add, and the draft board showed ``PR1`` instead of ``WR3``. The rule pinned here:
the newest snapshot first, inside it a fantasy-position row before any other row, then the
lower ``pos_rank``.

Offline: ``nflreadpy`` is a fake that returns a small made-up frame with the real columns, and
the on-disk cache lives in ``tmp_path``. The frame is cached on disk, so every test loads once.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from audible.adapters.cache import FrameCache

pl = pytest.importorskip("polars")

NEWEST = "2026-12-25T07:01:16Z"
OLDER = "2026-12-18T07:01:16Z"
SEASON = 2026

COLUMNS = [
    "dt", "team", "player_name", "espn_id", "gsis_id", "pos_grp_id", "pos_grp",
    "pos_id", "pos_name", "pos_abb", "pos_slot", "pos_rank",
]
OUT_COLUMNS = ["gsis_id", "team", "pos_abb", "pos_name", "pos_slot", "pos_rank"]

_NAMES = {
    "WR": "Wide Receiver", "RB": "Running Back", "QB": "Quarterback", "TE": "Tight End",
    "PR": "Punt Returner", "KR": "Kick Returner", "LCB": "Left Cornerback",
    "LB": "Linebacker", "PK": "Place Kicker", "P": "Punter", "H": "Holder",
}


def _row(
    gsis: str | None, pos: str, rank: int, *, dt: str = NEWEST, team: str = "AAA",
    name: str | None = None, espn: str | None = None,
) -> dict[str, Any]:
    return {
        "dt": dt,
        "team": team,
        "player_name": name or f"Player {gsis}",
        "espn_id": espn,
        "gsis_id": gsis,
        "pos_grp_id": "1",
        "pos_grp": "Offense",
        "pos_id": "1",
        "pos_name": _NAMES.get(pos, pos),
        "pos_abb": pos,
        "pos_slot": 1,
        "pos_rank": rank,
    }


def _frame(rows: list[dict[str, Any]]) -> Any:
    return pl.DataFrame(
        {c: [r[c] for r in rows] for c in COLUMNS},
        schema={
            "dt": pl.String, "team": pl.String, "player_name": pl.String,
            "espn_id": pl.String, "gsis_id": pl.String, "pos_grp_id": pl.String,
            "pos_grp": pl.String, "pos_id": pl.String, "pos_name": pl.String,
            "pos_abb": pl.String, "pos_slot": pl.Int64, "pos_rank": pl.Int64,
        },
    )


@pytest.fixture
def load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """``load(rows)`` -> the real ``depth_chart_slots_frame`` over a fake nflreadpy.

    Callable once per test: the result is cached on disk in ``tmp_path``.
    """
    from audible.adapters import nflverse

    monkeypatch.setattr(nflverse, "FrameCache", lambda *a, **k: FrameCache(tmp_path))
    monkeypatch.setattr(nflverse, "_ORIGINS", {})

    def run(rows: list[dict[str, Any]]) -> Any:
        fake = SimpleNamespace(load_depth_charts=lambda seasons: _frame(rows))
        monkeypatch.setattr(nflverse, "_require_nflreadpy", lambda: fake)
        return nflverse.depth_chart_slots_frame(SEASON)

    return run


def _by_gsis(frame: Any) -> dict[str, list[tuple[str, int]]]:
    out: dict[str, list[tuple[str, int]]] = {}
    for r in frame.iter_rows(named=True):
        out.setdefault(r["gsis_id"], []).append((r["pos_abb"], r["pos_rank"]))
    return out


# --- the bug: a returner keeps his position row ------------------------------------------


def test_a_receiver_who_is_also_the_punt_returner_keeps_his_wr_row(load: Any) -> None:
    got = _by_gsis(load([_row("00-1", "PR", 1), _row("00-1", "WR", 3)]))
    assert got == {"00-1": [("WR", 3)]}


@pytest.mark.parametrize("order", ["rb_first", "kr_first"])
def test_a_tie_between_rb_and_kr_keeps_rb_whichever_row_comes_first(
    load: Any, order: str
) -> None:
    rb, kr = _row("00-1", "RB", 2), _row("00-1", "KR", 2)
    rows = [rb, kr] if order == "rb_first" else [kr, rb]
    assert _by_gsis(load(rows)) == {"00-1": [("RB", 2)]}


def test_a_cornerback_row_does_not_beat_a_wr_row(load: Any) -> None:
    got = _by_gsis(load([_row("00-1", "LCB", 1), _row("00-1", "WR", 5)]))
    assert got == {"00-1": [("WR", 5)]}


# --- what stays as it was -----------------------------------------------------------------


def test_two_offense_positions_in_one_snapshot_keep_the_lower_rank(load: Any) -> None:
    got = _by_gsis(load([_row("00-1", "TE", 3), _row("00-1", "WR", 2)]))
    assert got == {"00-1": [("WR", 2)]}


def test_the_newest_snapshot_still_comes_first_even_with_only_a_return_row(load: Any) -> None:
    rows = [
        _row("00-1", "WR", 1, dt=OLDER),
        _row("00-1", "KR", 1, dt=NEWEST),
    ]
    assert _by_gsis(load(rows)) == {"00-1": [("KR", 1)]}


def test_an_older_better_rank_does_not_beat_a_newer_one(load: Any) -> None:
    rows = [_row("00-1", "WR", 1, dt=OLDER), _row("00-1", "WR", 3, dt=NEWEST)]
    assert _by_gsis(load(rows)) == {"00-1": [("WR", 3)]}


def test_defenders_kickers_and_punters_still_have_exactly_one_row(load: Any) -> None:
    rows = [
        _row("00-D", "LB", 2, team="BBB"),
        _row("00-K", "PK", 1, team="BBB"),
        # a punter who also holds: rank 1 in both lists, a tie; only the row count is pinned
        _row("00-P", "P", 1, team="BBB"),
        _row("00-P", "H", 1, team="BBB"),
    ]
    frame = load(rows)
    got = _by_gsis(frame)
    assert frame.height == 3
    assert got["00-D"] == [("LB", 2)]
    assert got["00-K"] == [("PK", 1)]
    assert len(got["00-P"]) == 1


def test_one_row_per_gsis_id_null_ids_dropped_and_the_same_columns(load: Any) -> None:
    rows = [
        _row("00-1", "WR", 1),
        _row("00-1", "PR", 1),
        _row("00-1", "WR", 2, dt=OLDER),
        _row("00-2", "RB", 1),
        _row(None, "WR", 9),
    ]
    frame = load(rows)
    assert frame.columns == OUT_COLUMNS
    assert sorted(frame["gsis_id"].to_list()) == ["00-1", "00-2"]
    assert frame.height == 2


# --- through the caller -------------------------------------------------------------------


def test_a_returner_is_ahead_of_a_lower_receiver_in_the_waiver_role_factor(load: Any) -> None:
    from audible.autopilot.news_factor import depth_ahead, load_depth_rows

    rows = [
        _row("00-1", "WR", 1, name="Made Up One"),
        _row("00-2", "PR", 1, name="Made Up Returner"),
        _row("00-2", "WR", 2, name="Made Up Returner"),
        _row("00-3", "WR", 4, name="Made Up Add"),
        _row("00-9", "WR", 1, team="ZZZ", name="Made Up Other Team"),
    ]
    load(rows)  # fills the cache; load_depth_rows reads it from disk
    depth = load_depth_rows(SEASON, fresh=False)

    returner = next(r for r in depth if r.gsis_id == "00-2")
    assert (returner.pos_abb, returner.pos_rank) == ("WR", 2)

    id_map = [
        {"espn_id": 101, "gsis_id": "00-1"},
        {"espn_id": 102, "gsis_id": "00-2"},
        {"espn_id": 103, "gsis_id": "00-3"},
        {"espn_id": 109, "gsis_id": "00-9"},
    ]
    assert depth_ahead(depth, id_map, 103, 3) == (101, 102)
