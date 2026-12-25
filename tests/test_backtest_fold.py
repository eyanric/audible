"""Whole folds of `run_fold` on an invented season, with no network.

Everything here is made up: players p0001.., teams T01..T32, seasons 2030 (prior) and 2031
(current), a 4-team league. Only the network edges (the Sleeper adapter's `_get` and the
nflverse frame loaders) are replaced, so the real `build_board`, `season_actuals`,
`idp_season` and `run_fold` all run.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from audible.adapters import nflverse, sleeper
from audible.backtest import harness
from audible.config import LeagueConfig, load_league
from audible.draft import board as board_mod

PRIOR, CUR = 2030, 2031
POS_COUNTS = {"QB": 8, "RB": 18, "WR": 22, "TE": 8, "K": 6, "DEF": 6, "LB": 12}
TEAMS = [f"T{i:02d}" for i in range(1, 33)]
MARKET = 40

LEAGUE_TOML = """
key = "invented_four"
name = "Invented Four"
platform = "sleeper"
league_id = "000000000000000000"
season = 2031
num_teams = 4
starting_slots = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DEF", "LB"]
draft_rounds = 15
replacement_bench_slots = 3
adp_market = "adp_half_ppr"
value_metric = "{metric}"
[slot_eligibility]
QB = ["QB"]
RB = ["RB"]
WR = ["WR"]
TE = ["TE"]
FLEX = ["RB", "WR", "TE"]
K = ["K"]
DEF = ["DEF"]
LB = ["LB"]
[scoring]
pass_yd = 0.04
pass_td = 4
pass_int = -2
rush_yd = 0.1
rush_td = 6
rec = 0.5
rec_yd = 0.1
rec_td = 6
fum_lost = -2
xpm = 1
fgm_30_39 = 3
pts_allow_7_13 = 4
sack = 1
idp_tkl_solo = 1
idp_tkl_ast = 0.5
idp_sack = 3
idp_int = 4
"""


def _line(rng: random.Random, pos: str, quality: float, games: int) -> dict[str, float]:
    if pos == "QB":
        return {"pass_yd": 3800 * quality, "pass_td": 26 * quality, "pass_int": 10 * rng.random(),
                "rush_yd": 200 * rng.random(), "gp": games}
    if pos == "RB":
        return {"rush_yd": 1100 * quality, "rush_td": 8 * quality, "rec": 30 * rng.random(),
                "rec_yd": 250 * rng.random(), "fum_lost": rng.randint(0, 3), "gp": games}
    if pos in ("WR", "TE"):
        scale = 1.0 if pos == "WR" else 0.6
        return {"rec": 90 * quality * scale, "rec_yd": 1200 * quality * scale,
                "rec_td": 8 * quality * scale, "gp": games}
    if pos == "K":
        return {"xpm": 40 * quality, "fgm_30_39": 25 * quality, "gp": games}
    if pos == "DEF":
        return {"pts_allow_7_13": 6 * quality, "sack": 45 * quality, "gp": games}
    return {"idp_tkl_solo": 90 * quality, "idp_tkl_ast": 40 * quality,
            "idp_sack": 4 * rng.random(), "idp_int": rng.randint(0, 3), "gp": games,
            "def_snp": 900 * quality}


def make_world(seed: int = 7) -> dict[str, Any]:
    """Two seasons. ~1 in 5 players carries no ADP (priced as 999.0), so unpriced players sit
    among the priced ones in value order. Every 11th player played too little in the prior
    season to count as a veteran, though he is priced."""
    rng = random.Random(seed)
    catalog: dict[str, dict[str, Any]] = {}
    players: list[tuple[str, str]] = []
    n = 0
    for pos, count in POS_COUNTS.items():
        for _ in range(count):
            n += 1
            pid = f"p{n:04d}"
            catalog[pid] = {
                "full_name": f"Invented Player {n}", "position": pos, "fantasy_positions": [pos],
                "team": rng.choice(TEAMS), "years_exp": rng.randint(1, 9),
                "gsis_id": f"00-99{n:05d}" if pos in ("QB", "RB", "WR", "TE") else None,
            }
            players.append((pid, pos))
    world: dict[str, Any] = {"catalog": catalog, "proj": {}, "stats": {}, "nfl": {},
                             "non_veterans": set()}
    for season in (PRIOR, CUR):
        proj: dict[str, list[dict[str, Any]]] = {p: [] for p in POS_COUNTS}
        stats: dict[str, list[dict[str, Any]]] = {p: [] for p in POS_COUNTS}
        for i, (pid, pos) in enumerate(players):
            q = max(0.05, rng.gauss(0.6, 0.25))
            line = _line(rng, pos, q, 17)
            line["adp_half_ppr"] = (i * 0.7 + rng.random() * 12) if rng.random() < 0.78 else 999.0
            proj[pos].append({"player_id": pid, "stats": line})
            games = 3 if (season == PRIOR and i % 11 == 5) else 17
            if season == PRIOR and games == 3:
                world["non_veterans"].add(pid)
            act_q = max(0.05, q + rng.gauss(0, 0.2))
            actual = _line(rng, pos, act_q * games / 17, games)
            stats[pos].append({"player_id": pid, "stats": actual})
        world["proj"][season] = proj
        world["stats"][season] = stats
        world["nfl"][season] = {
            "player_stats": [], "opportunity": [],
            "rosters": [{"gsis_id": c["gsis_id"], "team": c["team"]}
                        for c in catalog.values() if c["gsis_id"]],
            "draft_picks": [],
        }
    return world


class _MemCache:
    def __init__(self) -> None:
        self.d: dict[str, Any] = {}

    def get(self, key: str, ttl: Any = None) -> Any:
        return self.d.get(key)

    def get_stale(self, key: str) -> Any:
        return self.d.get(key)

    def set(self, key: str, value: Any) -> None:
        self.d[key] = value


def _install(world: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_init(self: Any, cache: Any = None, timeout: float = 30.0) -> None:
        self._cache = _MemCache()
        self._client = None
        self._picks_etag = {}
        self._picks_last = {}

    def fake_get(self: Any, url: str, params: Any = None) -> Any:
        params = dict(params or [])
        if url.endswith("/players/nfl"):
            return world["catalog"]
        season = int(url.rstrip("/").split("/")[-1])
        pos = params.get("position[]")
        if "/projections/" in url:
            return list(world["proj"].get(season, {}).get(pos, []))
        if "/stats/" in url:
            return list(world["stats"].get(season, {}).get(pos, []))
        raise AssertionError(url)

    monkeypatch.setattr(sleeper.SleeperAdapter, "__init__", fake_init)
    monkeypatch.setattr(sleeper.SleeperAdapter, "_get", fake_get)
    monkeypatch.setattr(sleeper.SleeperAdapter, "close", lambda self: None)
    monkeypatch.setattr(sleeper, "_EMPTY_ANSWERS", {})
    monkeypatch.setattr(sleeper, "_ORIGINS", {})

    def frame(kind: str, schema: dict[str, Any]) -> Any:
        def load(seasons: list[int]) -> pl.DataFrame:
            rows: list[dict[str, Any]] = []
            for s in seasons:
                rows.extend(world["nfl"].get(s, {}).get(kind, []))
            return pl.DataFrame(rows, schema=schema) if rows else pl.DataFrame(schema=schema)
        return load

    monkeypatch.setattr(nflverse, "player_stats_frame", frame(
        "player_stats", {"player_id": pl.Utf8, "team": pl.Utf8, "week": pl.Int64,
                         "targets": pl.Int64, "carries": pl.Int64}))
    monkeypatch.setattr(nflverse, "opportunity_frame", frame(
        "opportunity", {"player_id": pl.Utf8, "receptions_exp": pl.Float64,
                        "rec_yards_gained_exp": pl.Float64, "rush_yards_gained_exp": pl.Float64,
                        "pass_yards_gained_exp": pl.Float64}))
    monkeypatch.setattr(nflverse, "rosters_frame", frame(
        "rosters", {"gsis_id": pl.Utf8, "team": pl.Utf8}))
    monkeypatch.setattr(nflverse, "draft_picks_frame", frame(
        "draft_picks", {"round": pl.Int64, "pick": pl.Int64, "position": pl.Utf8, "team": pl.Utf8,
                        "gsis_id": pl.Utf8, "pfr_player_name": pl.Utf8}))
    monkeypatch.setattr(nflverse, "load_id_map", lambda: [])


def _league(tmp_path: Path, metric: str) -> LeagueConfig:
    path = tmp_path / f"{metric}.toml"
    path.write_text(LEAGUE_TOML.format(metric=metric))
    return load_league(path)


@pytest.mark.parametrize("metric", ["vorp", "scarcity"])
def test_the_value_the_fold_judges_is_the_value_the_board_shows(
    metric: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For the measure a league uses, the harness's value of every player in the ADP tier
    equals the board's `value`: the same re-rank over the players the market prices, made
    before the filter to veterans. Unpriced players sit above priced ones in value order, and
    priced non-veterans are dropped from the tier, so a re-rank over any other population
    moves the numbers."""
    world = make_world()
    _install(world, monkeypatch)
    cfg = _league(tmp_path, metric)

    built: list[Any] = []
    real_build = board_mod.build_board
    monkeypatch.setattr(
        board_mod, "build_board", lambda *a, **k: built.append(real_build(*a, **k)) or built[-1]
    )
    calls: list[list[float]] = []
    real_vt = harness.value_test
    monkeypatch.setattr(
        harness, "value_test", lambda v, a: (calls.append(list(v)), real_vt(v, a))[1]
    )

    harness.run_fold(cfg, PRIOR, CUR, market=MARKET)

    board = built[0]
    entries = board.entries
    priced = [e for e in entries if e.adp_rank is not None]
    unpriced = [e for e in entries if e.adp_rank is None]
    # the world must be able to tell the two ways apart
    assert unpriced, "world has no unpriced players"
    assert any(e.player_id in world["non_veterans"] for e in priced)
    rank_of = {e.player_id: (e.scarcity_rank if metric == "scarcity" else e.vorp_rank)
               for e in entries}
    assert any(
        u.adp_rank is None and rank_of[u.player_id] < rank_of[p.player_id]
        for u in unpriced for p in priced
    ), "no unpriced player above a priced one"

    expected = [
        float(e.value) for e in entries
        if e.adp_rank is not None and e.adp_rank <= MARKET
        and e.player_id not in world["non_veterans"]
    ]
    assert len(expected) >= 15
    sc_values, vp_values = calls  # value_test is called for scarcity, then for vorp
    assert (sc_values if metric == "scarcity" else vp_values) == expected


def test_market_value_rank_is_dense_over_the_priced_players_only() -> None:
    # u1 and u2 are unpriced and rank 1 and 3 in value; they take no seat in the re-rank
    value_rank = {"u1": 1, "a": 2, "u2": 3, "b": 4, "c": 5}
    assert board_mod.market_value_rank({"a": 7, "b": 3, "c": 9}, value_rank) == {
        "a": 1, "b": 2, "c": 3,
    }
