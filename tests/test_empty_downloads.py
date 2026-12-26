"""Never keep an empty download (review season-2027-2026-12-25, F3, F4, F6, F7).

An answer fetched before the season's data exists (an empty list in March) used to be written
to disk and then served in August. These tests pin the rules that stop it:

* ``_cached`` (nflverse) and ``get_projections`` (Sleeper) never write an answer with 0 rows,
  and a stored copy with 0 rows counts as no copy;
* ``refresh-data`` reaches every source ``serve`` will ask for, and says which came back empty;
* the weekly snapshot refuses to archive a stored copy or an empty answer;
* ``verify-scoring`` notices a Sleeper league whose own season is not the config's.

Tests marked ``holds today`` pass on the unchanged code: they pin behaviour the fixes must
keep (and the broken-input check undoes the fix that could break it).

Offline: ``nflreadpy`` and Sleeper's ``_get`` are fakes, and every cache lives in ``tmp_path``.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from audible.adapters import nflverse, sleeper
from audible.adapters.cache import FrameCache, JsonCache
from audible.adapters.sleeper import SleeperAdapter

pl = pytest.importorskip("polars")
nflreadpy = pytest.importorskip("nflreadpy")

POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF", "DL", "LB", "DB")


# --- isolation ------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every cache in tmp_path; every per-process memory reset (``raising=False``: the
    memories do not exist on the unchanged code, and the tests must still run there)."""
    from audible.server import state as state_mod

    root = tmp_path / "cache"
    monkeypatch.setattr("audible.adapters.cache.DEFAULT_CACHE_DIR", root)
    monkeypatch.setattr(nflverse, "_ORIGINS", {})
    monkeypatch.setattr(nflverse, "_EMPTY_ANSWERS", {}, raising=False)
    monkeypatch.setattr(sleeper, "_ORIGINS", {}, raising=False)
    monkeypatch.setattr(sleeper, "_EMPTY_ANSWERS", {}, raising=False)
    monkeypatch.setattr(sleeper, "PROJECTIONS_REFRESH", False)
    monkeypatch.setattr(state_mod, "_bye_cache", None)
    return root


def _frame(n: int = 3) -> Any:
    return pl.DataFrame({"gsis_id": [f"00-{i:07d}" for i in range(n)], "x": list(range(n))})


class Fetcher:
    """A ``fetch`` callable that counts its calls and answers what it was told to."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls = 0

    def __call__(self) -> Any:
        self.calls += 1
        answer = self.answers[min(self.calls, len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer


# --- nflverse._cached (F3, F4) -----------------------------------------------------------------


def test_an_empty_answer_is_not_written() -> None:
    """F3: `schedules_2027` was written with 0 rows in March and served in August."""
    out = nflverse._cached("schedules_2027", Fetcher(_frame(0)), source="s")
    assert out.height == 0, "no copy exists, so the empty answer is what the caller gets"
    assert not FrameCache().has("schedules_2027")
    assert "schedules_2027" not in FrameCache().manifest()


def test_an_empty_answer_with_no_copy_logs_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        nflverse._cached("schedules_2027", Fetcher(_frame(0)), source="s")
    assert any("schedules_2027" in r.getMessage() and r.levelno >= logging.WARNING
               for r in caplog.records)


def test_a_stored_copy_with_no_rows_counts_as_no_copy() -> None:
    """F3: the August restart served the March frame because 'present means used'."""
    FrameCache().put("schedules_2027", _frame(0), source="s")
    fetch = Fetcher(_frame(272))
    out = nflverse._cached("schedules_2027", fetch, source="s")
    assert fetch.calls == 1, "an empty stored frame must be fetched again"
    assert out.height == 272
    assert FrameCache().get("schedules_2027").height == 272
    assert nflverse.origins()["schedules_2027"] == "network"


def test_a_stored_copy_with_rows_is_still_served_without_a_fetch() -> None:
    """holds today."""
    FrameCache().put("rosters_2026", _frame(4), source="s")
    fetch = Fetcher(_frame(0))
    out = nflverse._cached("rosters_2026", fetch, source="s")
    assert (out.height, fetch.calls) == (4, 0)
    assert nflverse.origins()["rosters_2026"] == "disk"


def test_an_empty_answer_is_not_fetched_twice_in_one_process() -> None:
    """holds today (the empty frame was on disk); after the fix it is the memory that holds it."""
    fetch = Fetcher(_frame(0))
    nflverse._cached("schedules_2027", fetch, source="s")
    nflverse._cached("schedules_2027", fetch, source="s")
    assert fetch.calls == 1


def test_a_refresh_asks_again_after_an_empty_answer() -> None:
    """holds today (a refresh always fetches); after the fix it must also bypass the memory."""
    fetch = Fetcher(_frame(0), _frame(272))
    nflverse._cached("schedules_2027", fetch, source="s")
    with nflverse.refreshing():
        out = nflverse._cached("schedules_2027", fetch, source="s")
    assert fetch.calls == 2 and out.height == 272


def test_a_later_answer_with_rows_replaces_the_empty_one_in_memory() -> None:
    """holds today. After an empty answer and a refresh that finds rows, the rows are served."""
    fetch = Fetcher(_frame(0), _frame(5))
    nflverse._cached("schedules_2027", fetch, source="s")
    with nflverse.refreshing():
        nflverse._cached("schedules_2027", fetch, source="s")
    out = nflverse._cached("schedules_2027", fetch, source="s")
    assert fetch.calls == 2 and out.height == 5


def test_a_failed_fetch_with_only_an_empty_copy_returns_that_copy() -> None:
    """holds today: nothing better exists, so the (empty) copy is the answer."""
    FrameCache().put("schedules_2027", _frame(0), source="s")
    out = nflverse._cached("schedules_2027", Fetcher(ConnectionError("down")), source="s")
    assert out.height == 0


def test_a_failed_fetch_with_nothing_stored_still_raises() -> None:
    """holds today."""
    with pytest.raises(ConnectionError):
        nflverse._cached("never", Fetcher(ConnectionError("down")), source="s")


def test_a_guarded_refresh_that_comes_back_empty_keeps_the_stored_copy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """`refresh-data` in August with the upstream briefly empty must not wipe a good copy."""
    FrameCache().put("schedules_2027", _frame(6), source="s")
    with caplog.at_level(logging.WARNING), nflverse.refreshing(guard_empty=True):
        out = nflverse._cached("schedules_2027", Fetcher(_frame(0)), source="s")
    assert out.height == 6
    assert FrameCache().get("schedules_2027").height == 6
    assert nflverse.origins()["schedules_2027"] == "disk"
    assert any("schedules_2027" in r.getMessage() for r in caplog.records)


def test_a_guarded_refresh_that_comes_back_empty_with_no_copy_writes_nothing() -> None:
    with nflverse.refreshing(guard_empty=True):
        out = nflverse._cached("schedules_2027", Fetcher(_frame(0)), source="s")
    assert out.height == 0
    assert not FrameCache().has("schedules_2027")
    assert nflverse.origins()["schedules_2027"] == "empty"


def test_a_guarded_refresh_with_rows_is_written() -> None:
    FrameCache().put("schedules_2027", _frame(6), source="s")
    with nflverse.refreshing(guard_empty=True):
        nflverse._cached("schedules_2027", Fetcher(_frame(9)), source="s")
    assert FrameCache().get("schedules_2027").height == 9


# --- the autopilot's fresh=True keeps today's behaviour exactly -----------------------------------


def test_a_plain_refresh_keeps_an_empty_answer_and_does_not_fall_back() -> None:
    """holds today. `refreshing()` with no argument is what the autopilot's `fresh=True` uses.

    Its empty answer is returned AND written, and an older copy with rows is not served in its
    place: it must not change when `refresh-data` and `snapshot` start refusing empty answers.
    """
    FrameCache().put("depth_chart_slots_2026", _frame(7), source="s")
    with nflverse.refreshing():
        out = nflverse._cached("depth_chart_slots_2026", Fetcher(_frame(0)), source="s")
    assert out.height == 0, "no fallback to the older copy for fresh=True"
    assert FrameCache().get("depth_chart_slots_2026").height == 0, "and the answer is written"
    assert nflverse.origins()["depth_chart_slots_2026"] == "network"


def test_the_autopilot_loaders_with_fresh_true_still_get_the_empty_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today. The same through the autopilot's own entry points."""
    from audible.autopilot.news_factor import load_depth_rows, load_id_rows

    FrameCache().put("depth_chart_slots_2026", _depth_frame(), source="s")
    FrameCache().put("ff_playerids", _ids_frame(2), source="s")
    monkeypatch.setattr(nflreadpy, "load_depth_charts", lambda seasons: _depth_raw().head(0))
    monkeypatch.setattr(nflreadpy, "load_ff_playerids", lambda: _ids_frame(2).head(0))

    assert load_depth_rows(2026, fresh=True) == []
    assert load_id_rows(fresh=True) == []
    # and with fresh=False the next read is the (now empty) disk copy's replacement fetch
    assert FrameCache().get("ff_playerids").height == 0


def test_the_autopilot_loaders_with_fresh_true_still_read_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today: non-empty data, same answer, same write."""
    from audible.autopilot.news_factor import load_depth_rows

    monkeypatch.setattr(nflreadpy, "load_depth_charts", lambda seasons: _depth_raw())
    rows = load_depth_rows(2026, fresh=True)
    assert rows, "a non-empty chart still gives rows"
    assert FrameCache().get("depth_chart_slots_2026").height == len(rows)


# --- Sleeper get_projections (F4) -----------------------------------------------------------------


def _adapter() -> SleeperAdapter:
    adapter = SleeperAdapter(cache=JsonCache())
    adapter.close()
    return adapter


class SleeperNet:
    """Replaces ``SleeperAdapter._get`` for projections: counts calls, answers per call."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls = 0
        monkeypatch.setattr(SleeperAdapter, "_get", self._get)

    def _get(self, url: str, params: Any = None) -> Any:
        self.calls += 1
        answer = self.answers[min(self.calls, len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer


ROWS = [{"player_id": "4034", "stats": {"rec": 60.0}}]


def test_an_empty_projection_answer_is_not_written(monkeypatch: pytest.MonkeyPatch) -> None:
    """F4: `sleeper_projections_2027_WR.json` held `[]` from March to August."""
    SleeperNet(monkeypatch, [])
    assert _adapter().get_projections(2027, "WR") == []
    assert JsonCache().get_stale("sleeper_projections_2027_WR") is None


def test_a_stored_empty_projection_copy_counts_as_no_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    JsonCache().set("sleeper_projections_2027_WR", [])
    net = SleeperNet(monkeypatch, ROWS)
    assert _adapter().get_projections(2027, "WR") == ROWS
    assert net.calls == 1
    assert JsonCache().get_stale("sleeper_projections_2027_WR") == ROWS


def test_a_stored_projection_copy_with_rows_is_served_without_a_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today."""
    JsonCache().set("sleeper_projections_2026_WR", ROWS)
    net = SleeperNet(monkeypatch, [])
    assert _adapter().get_projections(2026, "WR") == ROWS
    assert net.calls == 0


def test_a_refresh_that_comes_back_empty_keeps_the_stored_projections(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    JsonCache().set("sleeper_projections_2026_WR", ROWS)
    SleeperNet(monkeypatch, [])
    monkeypatch.setattr(sleeper, "PROJECTIONS_REFRESH", True)
    with caplog.at_level(logging.WARNING):
        assert _adapter().get_projections(2026, "WR") == ROWS
    assert JsonCache().get_stale("sleeper_projections_2026_WR") == ROWS
    assert any("sleeper_projections_2026_WR" in r.getMessage() for r in caplog.records)


def test_an_empty_projection_answer_is_not_fetched_twice_in_one_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today (the `[]` was on disk); after the fix the memory holds it."""
    net = SleeperNet(monkeypatch, [])
    adapter = _adapter()
    adapter.get_projections(2027, "WR")
    adapter.get_projections(2027, "WR")
    assert net.calls == 1


def test_a_projection_refresh_asks_again_after_an_empty_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today; after the fix it must also bypass the memory."""
    net = SleeperNet(monkeypatch, [], ROWS)
    adapter = _adapter()
    adapter.get_projections(2027, "WR")
    monkeypatch.setattr(sleeper, "PROJECTIONS_REFRESH", True)
    assert adapter.get_projections(2027, "WR") == ROWS
    assert net.calls == 2


def test_a_failed_projection_fetch_with_only_an_empty_copy_returns_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today."""
    JsonCache().set("sleeper_projections_2027_WR", [])
    SleeperNet(monkeypatch, ConnectionError("down"))
    assert _adapter().get_projections(2027, "WR") == []


def test_a_failed_projection_fetch_with_nothing_stored_still_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """holds today."""
    SleeperNet(monkeypatch, ConnectionError("down"))
    with pytest.raises(ConnectionError):
        _adapter().get_projections(2027, "WR")


# --- the world: a fake nflreadpy and a fake Sleeper, every fetch recorded ---------------------


def _ids_frame(n: int = 4) -> Any:
    return pl.DataFrame(
        {
            "sleeper_id": [str(1000 + i) for i in range(n)],
            "gsis_id": [f"00-{i:07d}" for i in range(n)],
            "pfr_id": [f"Pfr{i:04d}" for i in range(n)],
            "espn_id": [str(2000 + i) for i in range(n)],
        }
    )


_DEPTH_COLUMNS = {
    "dt": pl.String, "team": pl.String, "player_name": pl.String, "espn_id": pl.String,
    "gsis_id": pl.String, "pos_grp_id": pl.String, "pos_grp": pl.String, "pos_id": pl.String,
    "pos_name": pl.String, "pos_abb": pl.String, "pos_slot": pl.Int64, "pos_rank": pl.Int64,
}


def _depth_raw() -> Any:
    n = 3
    return pl.DataFrame(
        {
            "dt": ["2026-12-25T07:00:00Z"] * n, "team": ["AAA"] * n,
            "player_name": [f"P{i}" for i in range(n)], "espn_id": [None] * n,
            "gsis_id": [f"00-{i:07d}" for i in range(n)], "pos_grp_id": ["1"] * n,
            "pos_grp": ["Offense"] * n, "pos_id": ["1"] * n, "pos_name": ["Wide Receiver"] * n,
            "pos_abb": ["WR"] * n, "pos_slot": [1] * n, "pos_rank": [1, 2, 3],
        },
        schema=_DEPTH_COLUMNS,
    )


def _depth_frame() -> Any:
    return _depth_raw().select(
        ["gsis_id", "team", "pos_abb", "pos_name", "pos_slot", "pos_rank"]
    )


_TEAMS = [
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB",
    "HOU", "IND", "JAX", "KC", "LA", "LAC", "LV", "MIA", "MIN", "NE", "NO", "NYG",
    "NYJ", "PHI", "PIT", "SEA", "SF", "TB", "TEN", "WAS",
]


def _schedule_frame() -> Any:
    """An arithmetically honest 32-team season: two teams per bye week over weeks 5-14."""
    weeks = list(range(5, 15))
    byes = {team: weeks[i // 2 % len(weeks)] for i, team in enumerate(_TEAMS)}
    rows: list[dict[str, Any]] = []
    for week in range(1, 19):
        playing = [t for t in _TEAMS if byes.get(t) != week]
        for i in range(0, len(playing) - 1, 2):
            rows.append({"season": 2026, "game_type": "REG", "week": week,
                         "home_team": playing[i], "away_team": playing[i + 1]})
    return pl.DataFrame(rows)


class World:
    """Fake upstreams. ``calls`` is every fetch in order; ``empty``/``fail`` name what to break."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.empty: set[str] = set()
        self.fail: set[str] = set()
        self.empty_positions: set[str] = set()
        self.rank_marker = "ranked-v1"
        self.proj_rec = 100.0
        self.sleeper_calls: list[str] = []
        self.players = {
            pos: [str(10_000 + 100 * i + j) for j in range(12)]
            for i, pos in enumerate(POSITIONS)
        }

    # -- helpers
    def _seen(self, name: str) -> bool:
        self.calls.append(name)
        if name in self.fail:
            raise ConnectionError(f"{name}: network down")
        return name in self.empty

    def _maybe_empty(self, name: str, frame: Any) -> Any:
        return frame.head(0) if self._seen(name) else frame

    # -- nflreadpy
    def install(self, monkeypatch: pytest.MonkeyPatch) -> World:
        gsis = [f"00-{i:07d}" for i in range(40)]
        fake = {
            "load_ff_playerids": lambda: self._maybe_empty("load_ff_playerids", _ids_frame(40)),
            "load_ff_opportunity": lambda seasons, stat_type: self._maybe_empty(
                "load_ff_opportunity", pl.DataFrame({"player_id": gsis[:6]})),
            "load_player_stats": lambda seasons, summary_level: self._maybe_empty(
                "load_player_stats",
                pl.DataFrame({"player_id": gsis[:6], "team": ["AAA"] * 6, "week": [1] * 6,
                              "targets": [5] * 6, "carries": [3] * 6,
                              "target_share": [0.2] * 6, "air_yards_share": [0.2] * 6})),
            "load_rosters": lambda seasons: self._maybe_empty(
                "load_rosters", pl.DataFrame({"gsis_id": gsis[:6], "team": ["AAA"] * 6})),
            "load_draft_picks": lambda seasons: self._maybe_empty(
                "load_draft_picks",
                pl.DataFrame({"round": [1], "pick": [1], "position": ["WR"], "team": ["AAA"],
                              "gsis_id": [gsis[0]], "pfr_player_name": ["Rory Rookie"]})),
            "load_schedules": lambda seasons: self._maybe_empty(
                "load_schedules", _schedule_frame()),
            "load_snap_counts": lambda seasons: self._maybe_empty(
                "load_snap_counts",
                pl.DataFrame({"pfr_player_id": ["Pfr0001"], "offense_pct": [0.8]})),
            "load_participation": lambda seasons: self._maybe_empty(
                "load_participation",
                pl.DataFrame({"possession_team": ["AAA"], "offense_players": [";".join(gsis[:3])],
                              "route": ["GO"]})),
            "load_depth_charts": lambda seasons: self._maybe_empty(
                "load_depth_charts", _depth_raw()),
            "load_ff_rankings": lambda rank_type="draft": self._maybe_empty(
                "load_ff_rankings",
                pl.DataFrame({"player": ["Pat Stayer", "Moe Mover"], "ecr": [1.0, 2.0],
                              "marker": [self.rank_marker] * 2})),
        }
        for name, fn in fake.items():
            monkeypatch.setattr(nflreadpy, name, fn)
        # `_ffverse` falls back to the raw GitHub host when nflreadpy raises: no network here
        monkeypatch.setattr(nflverse, "_dynastyprocess_csv", self._raw_host)
        monkeypatch.setattr(SleeperAdapter, "_get", self._sleeper_get)
        return self

    def _raw_host(self, name: str) -> Any:
        self.calls.append(f"raw_host:{name}")
        raise ConnectionError(f"raw host {name}: network down")

    # -- Sleeper
    def _sleeper_get(self, url: str, params: Any = None) -> Any:
        if url.endswith("/players/nfl"):
            self.sleeper_calls.append("catalog")
            return {
                pid: {"player_id": pid, "full_name": f"{pos} Player {pid}", "position": pos,
                      "fantasy_positions": [pos], "team": _TEAMS[int(pid) % 32],
                      "gsis_id": f"00-{int(pid) % 40:07d}", "years_exp": 3}
                for pos, ids in self.players.items() for pid in ids
            }
        position = dict(params)["position[]"]
        self.sleeper_calls.append(f"projections_{position}")
        if f"projections_{position}" in self.fail:
            raise ConnectionError("sleeper down")
        if position in self.empty_positions:
            return []
        return [
            {"player_id": pid,
             "stats": {"rec": self.proj_rec - j, "rec_yd": 900.0 - 10 * j, "rush_yd": 500.0 - j,
                       "pass_yd": 4000.0 - j, "fgm": 30.0 - j, "idp_tkl_solo": 60.0 - j}}
            for j, pid in enumerate(self.players[position])
        ]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return World().install(monkeypatch)


def _json_keys() -> set[str]:
    root = JsonCache().root
    return {p.stem for p in root.glob("*.json")}


def _frame_keys() -> set[str]:
    return set(FrameCache().manifest())


# --- refresh-data (F3) ----------------------------------------------------------------------------


def _refresh(league: str | None, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    from audible import cli

    capsys.readouterr()
    rc = cli.cmd_refresh_data(argparse.Namespace(league=league))
    return rc, capsys.readouterr().out


# `route_participation_by_player_2025`: a new key for the one-row-a-player shape, so the cached
# file of the old shape (a row a player and team) is never read as the new one.
BYE_AND_USAGE_KEYS = {
    "schedules_2026", "depth_chart_slots_2026", "snap_counts_2025",
    "route_participation_by_player_2025",
}


def test_refresh_data_reaches_the_schedule_chart_snap_and_route_sources(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """F3: four of the nine sources were never inside `refreshing()`."""
    rc, _ = _refresh("espn_davis_drive", capsys)
    assert rc == 0
    assert _frame_keys() >= BYE_AND_USAGE_KEYS


def test_the_keys_refresh_data_writes_cover_the_keys_warm_board_reads(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The docstring's claim ("exactly the sources `serve` will ask for") as a test."""
    from audible.config import load_all_leagues
    from audible.draft.service import CockpitService

    cfg = load_all_leagues()["espn_davis_drive"]
    _refresh(cfg.key, capsys)
    written = _frame_keys() | _json_keys()

    # a second, empty cache: what does warm_board read from it?
    monkeypatch.setattr("audible.adapters.cache.DEFAULT_CACHE_DIR", tmp_path / "cold")
    monkeypatch.setattr(nflverse, "_ORIGINS", {})
    monkeypatch.setattr(nflverse, "_EMPTY_ANSWERS", {}, raising=False)
    monkeypatch.setattr(sleeper, "_EMPTY_ANSWERS", {}, raising=False)
    read: set[str] = set()
    real_cached = nflverse._cached
    monkeypatch.setattr(
        nflverse, "_cached",
        lambda key, fetch, *, source: (read.add(key), real_cached(key, fetch, source=source))[1],
    )
    real_stale, real_get = JsonCache.get_stale, JsonCache.get
    monkeypatch.setattr(JsonCache, "get_stale",
                        lambda self, key: (read.add(key), real_stale(self, key))[1])
    monkeypatch.setattr(JsonCache, "get",
                        lambda self, key, age: (read.add(key), real_get(self, key, age))[1])

    svc = CockpitService(cfg, state_dir=tmp_path / "state", sync=object())  # type: ignore[arg-type]
    svc.warm_board()
    assert svc.board_error is None
    assert svc.usage is not None and svc.usage.missing_sources == ()
    assert read, "warm_board read nothing -- the recorder is broken"
    assert read <= written, (
        f"warm_board reads what refresh-data did not write: {sorted(read - written)}"
    )


def test_refresh_data_asks_for_the_bye_schedule_even_when_the_process_pinned_an_answer(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`bye_weeks` keeps one answer per process; `refresh-data` must not go through it."""
    from audible.server import state as state_mod

    monkeypatch.setattr(state_mod, "_bye_cache", {})
    _refresh("espn_davis_drive", capsys)
    assert "load_schedules" in world.calls


def test_refresh_data_loads_each_usage_and_bye_source_once_for_all_leagues(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """Once per distinct season, not once per league (the pod has a 1536Mi limit)."""
    from audible.config import load_all_leagues

    leagues = load_all_leagues()
    assert len(leagues) > 1 and len({c.season for c in leagues.values()}) == 1
    _refresh(None, capsys)
    for name in ("load_schedules", "load_depth_charts", "load_participation"):
        assert world.calls.count(name) == 1, (name, world.calls.count(name))
    assert world.calls.count("load_snap_counts") == 1


def test_refresh_data_loads_the_usage_and_bye_sources_after_all_boards(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _refresh(None, capsys)
    # the ids and player stats are read again by the usage table, so they are not "board only"
    board_calls = ("load_ff_opportunity", "load_rosters", "load_draft_picks")
    last_board = max(i for i, c in enumerate(world.calls) if c in board_calls)
    late = [i for i, c in enumerate(world.calls)
            if c in ("load_schedules", "load_depth_charts", "load_participation")]
    assert late, "the usage and bye sources were never fetched"
    assert min(late) > last_board


def test_refresh_data_names_an_empty_source_and_exits_zero(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.empty.add("load_schedules")
    rc, out = _refresh("espn_davis_drive", capsys)
    assert rc == 0
    assert "board rebuilt" in out
    line = next((ln for ln in out.splitlines() if "schedules_2026" in ln and "EMPTY" in ln), None)
    assert line is not None, out
    assert not FrameCache().has("schedules_2026"), "nothing written for the empty answer"


def test_refresh_data_names_a_missing_source_and_exits_zero(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.fail.add("load_participation")
    rc, out = _refresh("espn_davis_drive", capsys)
    assert rc == 0
    assert "board rebuilt" in out
    assert any("participation" in ln and "MISSING" in ln for ln in out.splitlines()), out


def test_refresh_data_names_a_projection_position_that_came_back_empty(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.empty_positions.add("K")
    rc, out = _refresh("espn_davis_drive", capsys)
    assert rc == 0
    assert any("sleeper_projections_2026_K" in ln and "EMPTY" in ln for ln in out.splitlines()), out
    assert JsonCache().get_stale("sleeper_projections_2026_K") is None


def test_refresh_data_does_not_wipe_a_good_copy_with_an_empty_answer(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    _refresh("espn_davis_drive", capsys)
    before = FrameCache().manifest()["schedules_2026"].rows
    assert before > 0
    rosters = FrameCache().manifest()["rosters_2026"].rows
    world.empty |= {"load_schedules", "load_depth_charts", "load_rosters"}
    _refresh("espn_davis_drive", capsys)
    assert FrameCache().get("schedules_2026").height == before
    assert FrameCache().get("rosters_2026").height == rosters > 0


def test_a_quiet_refresh_prints_no_problem_list(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """holds today."""
    rc, out = _refresh("espn_davis_drive", capsys)
    assert rc == 0
    assert "EMPTY" not in out and "MISSING" not in out


# --- the weekly snapshot (F7) --------------------------------------------------------------------


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import audible.snapshot as snap

    out = tmp_path / "snapshots"
    monkeypatch.setattr(snap, "SNAPSHOTS_DIR", out)
    for fn in (snap.run, snap.capture):
        monkeypatch.setitem(fn.__kwdefaults__, "out_dir", out)
    return out


def _snapshot(
    capsys: pytest.CaptureFixture[str], date: str, sources: list[str], force: bool = False
) -> tuple[int, str]:
    from audible import cli

    capsys.readouterr()
    rc = cli.cmd_snapshot(
        argparse.Namespace(season=2026, sources=sources, date=date, force=force)
    )
    return rc, capsys.readouterr().out


def _written(archive: Path, source: str, date: str) -> bool:
    return (archive / source / f"{date}.parquet").exists()


def test_the_snapshot_archives_todays_rankings_not_the_disk_copy(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """F7: the 2027-dated files held the 2026 rankings."""
    _snapshot(capsys, "2026-08-20", ["rankings"])
    world.rank_marker = "ranked-v2"
    rc, _ = _snapshot(capsys, "2026-08-27", ["rankings"])
    assert rc == 0
    df = pl.read_parquet(archive / "fantasypros_rankings" / "2026-08-27.parquet")
    assert df["marker"][0] == "ranked-v2"


def test_the_snapshot_archives_todays_sleeper_projections_not_the_disk_copy(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _snapshot(capsys, "2026-08-20", ["sleeper"])
    world.proj_rec = 150.0
    rc, _ = _snapshot(capsys, "2026-08-27", ["sleeper"])
    assert rc == 0
    df = pl.read_parquet(archive / "sleeper_projections" / "2026-08-27.parquet")
    wr = df.filter(pl.col("position") == "WR")
    assert json.loads(wr["stats_json"][0])["rec"] == 150.0


def test_the_snapshot_puts_both_refresh_switches_back(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[bool, bool]] = []
    orig = nflreadpy.load_ff_rankings

    def spy(rank_type: str = "draft") -> Any:
        seen.append((nflverse._REFRESH, sleeper.PROJECTIONS_REFRESH))
        return orig(rank_type)

    monkeypatch.setattr(nflreadpy, "load_ff_rankings", spy)
    _snapshot(capsys, "2026-08-20", ["sleeper", "rankings"])
    assert seen == [(True, True)], "both switches are on while the snapshot reads"
    assert nflverse._REFRESH is False
    assert sleeper.PROJECTIONS_REFRESH is False


def test_the_snapshot_puts_the_switches_back_when_a_source_raises(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A source that raises is reported as NOT WRITTEN (exit 1); the `finally` still runs."""
    world.fail.add("load_ff_rankings")
    rc, out = _snapshot(capsys, "2026-08-20", ["rankings"])
    assert rc == 1
    assert "fantasypros_rankings" in out and "NOT WRITTEN" in out and "ConnectionError" in out
    assert not _written(archive, "fantasypros_rankings", "2026-08-20")
    assert nflverse._REFRESH is False
    assert sleeper.PROJECTIONS_REFRESH is False


def test_a_source_that_raises_does_not_stop_the_other_and_is_reported(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 21046 finding 4: no stored copy and the fetch fails -> the rankings still land."""
    world.fail.add("projections_WR")
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    assert rc == 1
    line = next(ln for ln in out.splitlines() if ln.startswith("  sleeper_projections"))
    assert "NOT WRITTEN" in line and "ConnectionError" in line
    assert not _written(archive, "sleeper_projections", "2026-08-27")
    assert _written(archive, "fantasypros_rankings", "2026-08-27")
    assert sleeper.PROJECTIONS_REFRESH is False and nflverse._REFRESH is False


def test_rankings_answered_from_a_stored_copy_are_not_archived(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The network failed: the stored copy is last year's, so no file for that date."""
    _snapshot(capsys, "2026-08-20", ["rankings"])
    world.fail.add("load_ff_rankings")
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    assert rc == 1
    assert not _written(archive, "fantasypros_rankings", "2026-08-27")
    assert "fantasypros_rankings" in out and "NOT WRITTEN" in out and "stored copy" in out
    assert _written(archive, "sleeper_projections", "2026-08-27"), "the other source is written"


def test_rankings_that_come_back_empty_are_not_archived(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world.empty.add("load_ff_rankings")
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    assert rc == 1
    assert not _written(archive, "fantasypros_rankings", "2026-08-27")
    assert "NOT WRITTEN" in out and "empty" in out
    assert _written(archive, "sleeper_projections", "2026-08-27")


def test_one_empty_sleeper_position_refuses_the_whole_source_and_names_it(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world.empty_positions |= {"K", "DEF"}
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    assert rc == 1
    assert not _written(archive, "sleeper_projections", "2026-08-27")
    line = next(ln for ln in out.splitlines() if ln.startswith("  sleeper_projections"))
    assert "NOT WRITTEN" in line and "K" in line and "DEF" in line
    assert _written(archive, "fantasypros_rankings", "2026-08-27"), "the other source is written"


def test_a_sleeper_position_served_from_a_stored_copy_refuses_the_source(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _snapshot(capsys, "2026-08-20", ["sleeper"])
    world.fail.add("projections_LB")
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper"])
    assert rc == 1
    assert not _written(archive, "sleeper_projections", "2026-08-27")
    line = next(ln for ln in out.splitlines() if ln.startswith("  sleeper_projections"))
    assert "LB" in line and "stored copy" in line


def test_a_good_snapshot_exits_zero_and_writes_both(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """holds today."""
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    assert rc == 0 and "NOT WRITTEN" not in out
    assert _written(archive, "sleeper_projections", "2026-08-27")
    assert _written(archive, "fantasypros_rankings", "2026-08-27")


def test_skipped_exists_fetches_nothing_and_exits_zero(
    world: World, archive: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """holds today."""
    _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    world.calls.clear()
    world.sleeper_calls.clear()
    world.fail |= {"load_ff_rankings"}
    rc, out = _snapshot(capsys, "2026-08-27", ["sleeper", "rankings"])
    assert rc == 0
    assert out.count("skipped (exists)") == 2
    assert world.sleeper_calls == []
    assert world.calls == [], "nothing was fetched"


# --- verify-scoring (F6) -------------------------------------------------------------------------


def _live_league(cfg: Any, **over: Any) -> dict[str, Any]:
    live: dict[str, Any] = {
        "scoring_settings": dict(cfg.scoring),
        "roster_positions": list(cfg.starting_slots)
        + ["BN"] * (cfg.draft_rounds - len(cfg.starting_slots)),
        "settings": {"num_teams": cfg.num_teams},
    }
    live.update(over)
    return live


def test_verify_structure_reports_a_live_league_from_another_season(
    monkeypatch: pytest.MonkeyPatch, sleeper_config: Any
) -> None:
    """F6: FAITHFUL for a config at 2027 that still pointed at the finished 2026 league."""
    live = _live_league(sleeper_config, season="2025")
    monkeypatch.setattr(SleeperAdapter, "get_league", lambda self, league_id: live)
    with SleeperAdapter() as adapter:
        drift = adapter.verify_structure(sleeper_config)
    assert ("season", sleeper_config.season, 2025) in drift


def test_verify_structure_is_quiet_when_the_season_matches(
    monkeypatch: pytest.MonkeyPatch, sleeper_config: Any
) -> None:
    """holds today."""
    live = _live_league(sleeper_config, season=str(sleeper_config.season))
    monkeypatch.setattr(SleeperAdapter, "get_league", lambda self, league_id: live)
    with SleeperAdapter() as adapter:
        assert adapter.verify_structure(sleeper_config) == []


def test_verify_structure_is_quiet_when_the_live_league_has_no_season(
    monkeypatch: pytest.MonkeyPatch, sleeper_config: Any
) -> None:
    """holds today: absent is not different."""
    live = _live_league(sleeper_config)
    monkeypatch.setattr(SleeperAdapter, "get_league", lambda self, league_id: live)
    with SleeperAdapter() as adapter:
        assert adapter.verify_structure(sleeper_config) == []


def test_verify_scoring_exits_one_for_a_league_left_at_another_season(
    monkeypatch: pytest.MonkeyPatch, sleeper_config: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    from audible import cli

    live = _live_league(sleeper_config, season="2025")
    monkeypatch.setattr(SleeperAdapter, "get_league", lambda self, league_id: live)
    monkeypatch.setattr(cli, "_load", lambda key: sleeper_config)
    rc = cli.cmd_verify_scoring(argparse.Namespace(league=sleeper_config.key))
    out = capsys.readouterr().out
    assert rc == 1
    assert "STRUCTURE DRIFT" in out
    assert any(ln.split()[:1] == ["season"] for ln in out.splitlines()), out


def test_the_committed_sleeper_fixture_is_the_configs_season(sleeper_config: Any) -> None:
    """holds today."""
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "sleeper_league.json").read_text(encoding="utf-8")
    )
    assert int(fixture["season"]) == sleeper_config.season
