"""The board is built for the league config's season (review season-2027-2026-12-25, F1).

Nine function defaults held the year (2025 and 2026), so a config at `season = 2027` still got a
2026 board: 2026 projections and ADP, the 2026 draft class and rosters, 2025 usage. These tests
pin the repair:

* every loader is asked for the season the config says: projections, rosters, depth chart,
  schedule and draft class for the season; usage, snap, route, opportunity and trajectory data
  for the year before it. Through `build_board`, `warm_board` and `refresh-data`, at 2026 (the
  pairs the code always used) and at 2027;
* `build_board`'s own `prior_season` / `cur_season` still win (the backtest harness passes them);
* the five loaders have no year default, so a call without a season is a type error, and no
  function under `src/audible/draft` may default a parameter to a year;
* early in a year a season's inputs may not exist yet. A league that starts QB, RB, WR or TE and
  gets no projection line for one of them gets an error that names the season and the position;
  any other position is a warning.

Tests marked ``holds today`` pass on the unchanged code: they pin behaviour the fixes must keep.

Offline: `nflreadpy` and Sleeper's `_get` are fakes, and every cache lives in `tmp_path`.
"""

from __future__ import annotations

import ast
import inspect
import logging
import re
from pathlib import Path
from typing import Any

import pytest

from audible.adapters import nflverse, sleeper
from audible.adapters.sleeper import SleeperAdapter
from audible.config import LeagueConfig

pl = pytest.importorskip("polars")
nflreadpy = pytest.importorskip("nflreadpy")

REPO = Path(__file__).resolve().parents[1]
POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF", "DL", "LB", "DB")
TEAMS = [
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB",
    "HOU", "IND", "JAX", "KC", "LA", "LAC", "LV", "MIA", "MIN", "NE", "NO", "NYG",
    "NYJ", "PHI", "PIT", "SEA", "SF", "TB", "TEN", "WAS",
]


# --- isolation and the fake world ---------------------------------------------------------------


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from audible.server import state as state_mod

    monkeypatch.setattr("audible.adapters.cache.DEFAULT_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(nflverse, "_ORIGINS", {})
    monkeypatch.setattr(nflverse, "_EMPTY_ANSWERS", {}, raising=False)
    monkeypatch.setattr(sleeper, "_ORIGINS", {}, raising=False)
    monkeypatch.setattr(sleeper, "_EMPTY_ANSWERS", {}, raising=False)
    monkeypatch.setattr(sleeper, "PROJECTIONS_REFRESH", False)
    monkeypatch.setattr(state_mod, "_bye_cache", None)


def _schedule_frame() -> Any:
    """An arithmetically honest 32-team season: two teams per bye week over weeks 5-14."""
    weeks = list(range(5, 15))
    byes = {team: weeks[i // 2 % len(weeks)] for i, team in enumerate(TEAMS)}
    rows: list[dict[str, Any]] = []
    for week in range(1, 19):
        playing = [t for t in TEAMS if byes.get(t) != week]
        for i in range(0, len(playing) - 1, 2):
            rows.append({"season": 2026, "game_type": "REG", "week": week,
                         "home_team": playing[i], "away_team": playing[i + 1]})
    return pl.DataFrame(rows)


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
        schema={
            "dt": pl.String, "team": pl.String, "player_name": pl.String, "espn_id": pl.String,
            "gsis_id": pl.String, "pos_grp_id": pl.String, "pos_grp": pl.String,
            "pos_id": pl.String, "pos_name": pl.String, "pos_abb": pl.String,
            "pos_slot": pl.Int64, "pos_rank": pl.Int64,
        },
    )


class World:
    """Fake upstreams. ``asked`` maps a loader to every season it was asked for."""

    def __init__(self) -> None:
        self.asked: dict[str, set[int]] = {}
        self.empty_positions: set[str] = set()
        self.players = {
            pos: [str(10_000 + 100 * i + j) for j in range(12)]
            for i, pos in enumerate(POSITIONS)
        }

    def _ask(self, loader: str, seasons: Any) -> None:
        wanted = [seasons] if isinstance(seasons, int) else list(seasons)
        self.asked.setdefault(loader, set()).update(wanted)

    def install(self, monkeypatch: pytest.MonkeyPatch) -> World:
        gsis = [f"00-{i:07d}" for i in range(40)]
        ids = pl.DataFrame({
            "sleeper_id": [str(1000 + i) for i in range(40)], "gsis_id": gsis,
            "pfr_id": [f"Pfr{i:04d}" for i in range(40)],
            "espn_id": [str(2000 + i) for i in range(40)],
        })

        def rec(loader: str, frame: Any) -> Any:
            def fake(seasons: Any, **_: Any) -> Any:
                self._ask(loader, seasons)
                return frame
            return fake

        fake = {
            "load_ff_playerids": lambda: ids,
            "load_ff_opportunity": rec("ff_opportunity", pl.DataFrame({"player_id": gsis[:6]})),
            "load_player_stats": rec("player_stats", pl.DataFrame({
                "player_id": gsis[:6], "team": ["AAA"] * 6, "week": [1] * 6,
                "targets": [5] * 6, "carries": [3] * 6,
                "target_share": [0.2] * 6, "air_yards_share": [0.2] * 6})),
            "load_rosters": rec("rosters", pl.DataFrame(
                {"gsis_id": gsis[:6], "team": ["AAA"] * 6})),
            "load_draft_picks": rec("draft_picks", pl.DataFrame({
                "round": [1], "pick": [1], "position": ["WR"], "team": ["AAA"],
                "gsis_id": [gsis[0]], "pfr_player_name": ["Rory Rookie"]})),
            "load_schedules": rec("schedules", _schedule_frame()),
            "load_snap_counts": rec("snap_counts", pl.DataFrame(
                {"pfr_player_id": ["Pfr0001"], "offense_pct": [0.8]})),
            "load_participation": rec("participation", pl.DataFrame({
                "possession_team": ["AAA"], "offense_players": [";".join(gsis[:3])],
                "route": ["GO"]})),
            "load_depth_charts": rec("depth_charts", _depth_raw()),
        }
        for name, fn in fake.items():
            monkeypatch.setattr(nflreadpy, name, fn)
        monkeypatch.setattr(SleeperAdapter, "_get", self._sleeper_get)
        return self

    def _sleeper_get(self, url: str, params: Any = None) -> Any:
        if url.endswith("/players/nfl"):
            return {
                pid: {"player_id": pid, "full_name": f"{pos} Player {pid}", "position": pos,
                      "fantasy_positions": [pos], "team": TEAMS[int(pid) % 32],
                      "gsis_id": f"00-{int(pid) % 40:07d}", "years_exp": 3}
                for pos, ids in self.players.items() for pid in ids
            }
        match = re.search(r"/projections/nfl/(\d+)", url)
        assert match, url
        position = dict(params)["position[]"]
        self._ask("projections", int(match.group(1)))
        if position in self.empty_positions:
            return []
        return [
            {"player_id": pid,
             "stats": {"rec": 100.0 - j, "rec_yd": 900.0 - 10 * j, "rush_yd": 500.0 - j,
                       "pass_yd": 4000.0 - j, "fgm": 30.0 - j, "idp_tkl_solo": 60.0 - j}}
            for j, pid in enumerate(self.players[position])
        ]


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    return World().install(monkeypatch)


def _cfg(key: str, season: int) -> LeagueConfig:
    from audible.config import load_all_leagues

    return load_all_leagues()[key].model_copy(update={"season": season})


def expected_board(season: int) -> dict[str, set[int]]:
    """What the board itself asks for: the season's projections, rosters and draft class;
    the year before's opportunity and weekly stats."""
    return {
        "projections": {season}, "rosters": {season}, "draft_picks": {season},
        "ff_opportunity": {season - 1}, "player_stats": {season - 1},
    }


def expected_usage(season: int) -> dict[str, set[int]]:
    """What `warm_board` loads after the board: the season's schedule and depth chart; the
    year before's snap and route data."""
    return {
        "schedules": {season}, "depth_charts": {season},
        "snap_counts": {season - 1}, "participation": {season - 1},
    }


# --- 1. which season each loader is asked for ---------------------------------------------------


@pytest.mark.parametrize("season", [2026, 2027])
def test_build_board_asks_for_the_seasons_of_the_config(world: World, season: int) -> None:
    """F1. At 2026 this is the pair the code always used (holds today); at 2027 it was 2026."""
    from audible.draft.board import build_board

    build_board(_cfg("espn_davis_drive", season))
    assert world.asked == expected_board(season)


@pytest.mark.parametrize("season", [2026, 2027])
def test_warm_board_asks_for_the_seasons_of_the_config(
    world: World, season: int, tmp_path: Path
) -> None:
    from audible.draft.service import CockpitService

    svc = CockpitService(_cfg("espn_davis_drive", season), state_dir=tmp_path / "s",
                         sync=object())  # type: ignore[arg-type]
    svc.warm_board()
    assert svc.board_error is None
    assert svc.usage is not None and svc.usage.missing_sources == ()
    assert world.asked == expected_board(season) | expected_usage(season)


@pytest.mark.parametrize("season", [2026, 2027])
def test_refresh_data_asks_for_the_seasons_of_the_config(
    world: World, season: int, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import argparse

    from audible import cli

    cfg = _cfg("espn_davis_drive", season)
    monkeypatch.setattr(cli, "load_all_leagues", lambda: {cfg.key: cfg})
    assert cli.cmd_refresh_data(argparse.Namespace(league=cfg.key)) == 0
    capsys.readouterr()
    assert world.asked == expected_board(season) | expected_usage(season)


def test_explicit_seasons_still_win_over_the_config(world: World) -> None:
    """holds today: the backtest harness passes its own pair (2024 -> 2025) to a 2026 config."""
    from audible.draft.board import build_board

    build_board(_cfg("espn_davis_drive", 2026), 2024, 2025)
    assert world.asked == expected_board(2025)


def test_a_given_current_season_brings_the_year_before_with_it(world: World) -> None:
    """Only `cur_season` given: the prior one is the year before it, not the config's."""
    from audible.draft.board import build_board

    build_board(_cfg("espn_davis_drive", 2026), cur_season=2025)
    assert world.asked == expected_board(2025)


# --- 2. no year defaults ------------------------------------------------------------------------


def _call_without_a_season() -> list[tuple[str, Any]]:
    from audible.draft.rookies import load_draft_capital
    from audible.draft.signals import (
        current_team_by_gsis,
        team_vacated_shares,
        trajectory_factors,
    )
    from audible.draft.usage import load_usage

    return [
        ("load_usage", lambda: load_usage(byes={})),
        ("load_draft_capital", lambda: load_draft_capital()),
        ("current_team_by_gsis", lambda: current_team_by_gsis()),
        ("team_vacated_shares", lambda: team_vacated_shares()),
        ("trajectory_factors", lambda: trajectory_factors()),
    ]


@pytest.mark.parametrize("name", [n for n, _ in _call_without_a_season()])
def test_a_loader_called_without_a_season_is_a_type_error(world: World, name: str) -> None:
    call = dict(_call_without_a_season())[name]
    with pytest.raises(TypeError):
        call()
    assert world.asked == {}, "nothing may be fetched for a call that names no season"


def _year_defaults(source: str) -> list[tuple[int, int]]:
    """``(line, year)`` of every function default that holds an int from 2020 to 2039,
    inside a tuple or a call too."""
    found: list[tuple[int, int]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            defaults = [*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]
            for default in defaults:
                for part in ast.walk(default):
                    if (isinstance(part, ast.Constant) and type(part.value) is int
                            and 2020 <= part.value <= 2039):
                        found.append((part.lineno, part.value))
    return found


def test_the_year_default_finder_sees_a_year() -> None:
    """holds today: the walker below is not vacuous."""
    assert _year_defaults("def f(a, season: int = 2026): ...") == [(1, 2026)]
    assert _year_defaults("def f(*, seasons=(2024, 2025)): ...") == [(1, 2024), (1, 2025)]
    assert _year_defaults("g = lambda s=2031: s") == [(1, 2031)]
    assert _year_defaults("def f(a=2019, b=2040, c='2026', d=None): ...") == []


def test_no_function_under_draft_defaults_a_parameter_to_a_year() -> None:
    offenders = [
        f"{path.relative_to(REPO)}:{line} = {year}"
        for path in sorted((REPO / "src" / "audible" / "draft").rglob("*.py"))
        for line, year in _year_defaults(path.read_text())
    ]
    assert not offenders, f"a year held in a default: {offenders}"


@pytest.mark.parametrize("script", ["qa_board_fixture.py", "qa-cockpit.py", "gap-confidence.py"])
def test_the_scripts_take_the_season_from_the_league_config(script: str) -> None:
    """No year literal in an executable expression, and no season-less call of the loaders
    (the cockpit script spells its calls inside a string it runs, so the text is read)."""
    text = (REPO / "scripts" / script).read_text()
    years = [n.value for n in ast.walk(ast.parse(text))
             if isinstance(n, ast.Constant) and type(n.value) is int and 2020 <= n.value <= 2039]
    assert not years, f"{script} holds the year(s) {years}"
    bare = re.findall(
        r"\b(?:load_usage|load_draft_capital|current_team_by_gsis|team_vacated_shares"
        r"|trajectory_factors)\(\s*(?:byes=[^)]*)?\)", text)
    assert not bare, f"{script} calls a loader without a season: {bare}"


# --- 3. early in the year a season's inputs may not exist ---------------------------------------


@pytest.mark.parametrize("season", [2026, 2027])
@pytest.mark.parametrize("position", ["QB", "RB", "WR", "TE"])
def test_a_started_offensive_position_without_a_projection_line_stops_the_board(
    world: World, season: int, position: str
) -> None:
    from audible.draft.board import build_board

    world.empty_positions = {position}
    with pytest.raises(Exception) as caught:  # noqa: PT011 -- the type is the code's own
        build_board(_cfg("espn_davis_drive", season))
    message = str(caught.value)
    assert str(season) in message and position in message, message


def test_every_missing_core_position_is_named(world: World) -> None:
    from audible.draft.board import build_board

    world.empty_positions = {"RB", "TE"}
    with pytest.raises(Exception) as caught:  # noqa: PT011
        build_board(_cfg("espn_davis_drive", 2027))
    message = str(caught.value)
    assert "RB" in message and "TE" in message and "2027" in message, message


def test_the_error_names_the_season_the_board_was_asked_for(world: World) -> None:
    """The backtest's pair, not the config's, is the season whose inputs are missing."""
    from audible.draft.board import build_board

    world.empty_positions = {"WR"}
    with pytest.raises(Exception) as caught:  # noqa: PT011
        build_board(_cfg("espn_davis_drive", 2026), 2023, 2024)
    assert "2024" in str(caught.value) and "2026" not in str(caught.value)


def _board_warnings(caplog: pytest.LogCaptureFixture, position: str) -> list[str]:
    """The board's own warnings naming `position` and 2027 (the Sleeper adapter has its own
    'came back empty' warning, which is not the board's word)."""
    return [r.getMessage() for r in caplog.records
            if r.name == "audible.draft.board" and r.levelno == logging.WARNING
            and position in r.getMessage().split() and "2027" in r.getMessage()]


@pytest.mark.parametrize("position", ["K", "DEF"])
def test_another_position_without_a_line_is_a_warning(
    world: World, caplog: pytest.LogCaptureFixture, position: str
) -> None:
    from audible.draft.board import build_board

    world.empty_positions = {position}
    with caplog.at_level(logging.WARNING):
        board = build_board(_cfg("espn_davis_drive", 2027))
    assert board.entries, "the board is still built"
    assert _board_warnings(caplog, position), [r.getMessage() for r in caplog.records]


def test_an_idp_position_without_a_line_is_a_warning(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    from audible.draft.board import build_board

    world.empty_positions = {"DL"}
    with caplog.at_level(logging.WARNING):
        board = build_board(_cfg("sleeper_boyfun", 2027))
    assert board.entries
    assert _board_warnings(caplog, "DL"), [r.getMessage() for r in caplog.records]


def test_a_position_the_league_does_not_start_is_not_an_error(world: World) -> None:
    """holds today: TE only sits on the bench here, so no line for it stops nothing."""
    from audible.draft.board import build_board

    cfg = LeagueConfig.model_validate({
        "key": "no_te", "name": "no_te", "platform": "sleeper", "league_id": "0",
        "season": 2027, "num_teams": 2, "starting_slots": ["QB", "RB", "WR"],
        "slot_eligibility": {"QB": ["QB"], "RB": ["RB"], "WR": ["WR"],
                             "BN": ["QB", "RB", "WR", "TE"]},
        "scoring": {"rec": 0.5},
    })
    world.empty_positions = {"TE"}
    assert build_board(cfg).entries


def test_a_complete_set_of_lines_builds_without_a_warning(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """holds today: nothing is missing, so nothing is said."""
    from audible.draft.board import build_board

    with caplog.at_level(logging.WARNING):
        build_board(_cfg("espn_davis_drive", 2027))
    assert not [r for r in caplog.records if r.name == "audible.draft.board"]


def test_warm_board_keeps_the_missing_position_as_board_error(
    world: World, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from audible.draft.service import CockpitService

    world.empty_positions = {"WR"}
    svc = CockpitService(_cfg("espn_davis_drive", 2027), state_dir=tmp_path / "s",
                         sync=object())  # type: ignore[arg-type]
    with caplog.at_level(logging.ERROR):
        svc.warm_board()
    assert svc.board is None
    assert svc.board_error is not None
    assert "WR" in svc.board_error and "2027" in svc.board_error, svc.board_error
    assert any(r.levelno == logging.ERROR for r in caplog.records), "and it is logged"


def test_warm_board_does_not_stop_for_a_missing_kicker(
    world: World, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from audible.draft.service import CockpitService

    world.empty_positions = {"K"}
    svc = CockpitService(_cfg("espn_davis_drive", 2027), state_dir=tmp_path / "s",
                         sync=object())  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING):
        svc.warm_board()
    assert svc.board_error is None and svc.board is not None
    assert _board_warnings(caplog, "K"), [r.getMessage() for r in caplog.records]


def test_the_loaders_signatures_keep_their_other_parameters() -> None:
    """holds today: `byes`, `recent_games` and `bound` stay as they were."""
    from audible.draft.signals import trajectory_factors
    from audible.draft.usage import load_usage

    assert inspect.signature(load_usage).parameters["byes"].default is None
    sig = inspect.signature(trajectory_factors).parameters
    assert sig["recent_games"].default == 6 and sig["bound"].default == 0.20
