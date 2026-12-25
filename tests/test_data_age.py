"""The page's "board data: N days old" label counts every input of the board.

Review of 2026-12-25, F5: the label read the nflverse manifest only, so after any
`refresh-data` it said `0 days old` over a Sleeper catalog and a projection set that were
242 days old. Offline and fixture-free: cache files are written into a moved cache folder
and their ages set with `os.utime`.

Tests marked `holds today` pass on the unchanged code; they pin behaviour that must not move.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import pytest

from audible.adapters import cache as cache_mod
from audible.adapters import sleeper as sleeper_mod
from audible.adapters.cache import CacheEntry, FrameCache
from audible.config import LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.service import CockpitService
from audible.server import state as state_mod
from audible.server.state import build_state

DAY = 86400.0


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A cache folder that is not the live one, moved the way the other tests move it."""
    root = tmp_path / "cache"
    monkeypatch.setattr(cache_mod, "DEFAULT_CACHE_DIR", root)
    getattr(state_mod, "_MISSING_LOGGED", set()).clear()  # the once-only log memory
    return root


@pytest.fixture
def service(tmp_path: Path, sleeper_config: LeagueConfig, cache_root: Path) -> CockpitService:
    svc = CockpitService(sleeper_config, state_dir=tmp_path / "state", slot_override=4)
    pos = "RB"
    svc.board = DraftBoard("sleeper_boyfun", [DraftEntry(
        player_id="p001", name="Player 001", position=pos,
        eligible_positions=frozenset({pos}), team="XX", model="consensus",
        points=300.0, modeled_xfp=0.0, carried=0.0, consensus=300.0,
        vorp=300.0, vorp_rank=1, consensus_rank=1, opp_rank=1,
        deviation=False, scarcity=300.0, scarcity_rank=1,
        adp=1.0, adp_rank=1, value=0, flags=(),
    )])
    svc.session.draft_id = "d1"
    svc.session.draft_status = "drafting"
    svc.health.last_success = time.time()
    return svc


def _json_file(root: Path, key: str, age_days: float, body: str = "{}") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{key}.json"
    path.write_text(body, encoding="utf-8")
    then = time.time() - age_days * DAY
    os.utime(path, (then, then))
    return path


def _nflverse(root: Path, ages_days: list[float]) -> None:
    fc = FrameCache(root)
    now = time.time()
    fc._write_manifest({  # noqa: SLF001 -- a manifest without parquet files is all this needs
        f"k{i}": CacheEntry(f"k{i}", "test", now - d * DAY, "", 1)
        for i, d in enumerate(ages_days)
    })


def _positions(config: LeagueConfig) -> list[str]:
    return sorted(config.positions)


def _fill_sleeper(root: Path, config: LeagueConfig, *, catalog_days: float,
                  projection_days: float) -> None:
    _json_file(root, sleeper_mod.PLAYERS_CACHE_KEY, catalog_days)
    for pos in _positions(config):
        _json_file(root, sleeper_mod.projection_key(config.season, pos), projection_days)


def test_old_catalog_under_fresh_nflverse_is_counted(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    """F5 itself: nflverse just fetched, catalog 242 days old -> the label says 242."""
    _nflverse(cache_root, [0.0, 0.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=242.0, projection_days=1.0)
    data = build_state(service)["data"]
    assert data["oldest_days"] == pytest.approx(242.0, abs=0.1)
    assert data["oldest_age_s"] == pytest.approx(242 * DAY, abs=60)
    assert data["stale"] is True


def test_old_projection_set_under_fresh_everything_is_counted(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    _nflverse(cache_root, [0.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=0.0, projection_days=0.0)
    old = _positions(sleeper_config)[-1]
    _json_file(cache_root, sleeper_mod.projection_key(sleeper_config.season, old), 242.0)
    data = build_state(service)["data"]
    assert data["oldest_days"] == pytest.approx(242.0, abs=0.1)
    assert data["stale"] is True


def test_sources_counts_every_input(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    _nflverse(cache_root, [1.0, 2.0, 3.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=1.0, projection_days=1.0)
    data = build_state(service)["data"]
    # 3 nflverse files + the catalog + one projection file per position of the league
    assert data["sources"] == 3 + 1 + len(_positions(sleeper_config))


def test_oldest_input_is_named_in_words(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    _nflverse(cache_root, [3.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=1.0, projection_days=2.0)
    old = _positions(sleeper_config)[0]
    _json_file(cache_root, sleeper_mod.projection_key(sleeper_config.season, old), 50.0)
    data = build_state(service)["data"]
    name = data["oldest_input"]
    assert isinstance(name, str)
    assert old in name and str(sleeper_config.season) in name and "projections" in name.lower()
    # and the catalog when it is the oldest
    _json_file(cache_root, sleeper_mod.PLAYERS_CACHE_KEY, 99.0)
    assert "player list" in build_state(service)["data"]["oldest_input"].lower()
    # and nflverse when it is
    _nflverse(cache_root, [300.0])
    assert "nflverse" in build_state(service)["data"]["oldest_input"].lower()


def test_missing_file_is_left_out_not_counted_as_zero_and_logged_once(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _nflverse(cache_root, [20.0])
    _json_file(cache_root, sleeper_mod.PLAYERS_CACHE_KEY, 30.0)
    # no projection files at all
    with caplog.at_level(logging.WARNING):
        first = build_state(service)["data"]
        second = build_state(service)["data"]
    assert first["sources"] == 2                     # nflverse manifest file + the catalog
    assert first["oldest_days"] == pytest.approx(30.0, abs=0.1)
    assert second == first
    missing = [r for r in caplog.records
               if sleeper_mod.projection_key(sleeper_config.season, _positions(sleeper_config)[0])
               in r.getMessage()]
    assert len(missing) == 1, [r.getMessage() for r in caplog.records]


def test_a_missing_file_does_not_hide_an_old_one(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    """Only a catalog on disk, 100 days old, nothing else: the label says 100, not None."""
    _json_file(cache_root, sleeper_mod.PLAYERS_CACHE_KEY, 100.0)
    data = build_state(service)["data"]
    assert data["sources"] == 1
    assert data["oldest_days"] == pytest.approx(100.0, abs=0.1)


def test_other_seasons_files_are_not_counted(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: a 2025 file and a weekly file are not this board's inputs."""
    _nflverse(cache_root, [1.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=1.0, projection_days=1.0)
    _json_file(cache_root, sleeper_mod.projection_key(sleeper_config.season - 1, "QB"), 500.0)
    _json_file(cache_root, sleeper_mod.projection_key(sleeper_config.season, "QB", 3), 500.0)
    data = build_state(service)["data"]
    assert data["oldest_days"] == pytest.approx(1.0, abs=0.1)


def test_reads_ages_only_never_fetches_or_parses(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Files that are not valid JSON still have an age; no adapter is built."""
    _nflverse(cache_root, [0.0])
    junk = "not json {" * 1000
    _json_file(cache_root, sleeper_mod.PLAYERS_CACHE_KEY, 40.0, junk)
    for pos in _positions(sleeper_config):
        _json_file(cache_root, sleeper_mod.projection_key(sleeper_config.season, pos), 5.0, junk)

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("the age readout must not use the Sleeper adapter")

    monkeypatch.setattr(sleeper_mod.SleeperAdapter, "__init__", boom)
    monkeypatch.setattr(cache_mod.JsonCache, "get", boom)
    monkeypatch.setattr(cache_mod.JsonCache, "get_stale", boom)
    data = build_state(service)["data"]
    assert data["oldest_days"] == pytest.approx(40.0, abs=0.1)


def test_follows_the_moved_cache_folder(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fill_sleeper(cache_root, sleeper_config, catalog_days=60.0, projection_days=1.0)
    other = tmp_path / "elsewhere"
    _fill_sleeper(other, sleeper_config, catalog_days=3.0, projection_days=1.0)
    assert build_state(service)["data"]["oldest_days"] == pytest.approx(60.0, abs=0.1)
    monkeypatch.setattr(cache_mod, "DEFAULT_CACHE_DIR", other)
    assert build_state(service)["data"]["oldest_days"] == pytest.approx(3.0, abs=0.1)


def test_payload_keeps_its_other_fields_and_the_stale_rule(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    _nflverse(cache_root, [0.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=6.0, projection_days=1.0)
    data = build_state(service)["data"]
    assert {"sources", "oldest_age_s", "oldest_days", "stale"} <= set(data)
    assert data["stale"] is False                    # 6 days is under STALE_AFTER_DAYS
    _json_file(cache_root, sleeper_mod.PLAYERS_CACHE_KEY, 8.0)
    assert build_state(service)["data"]["stale"] is True


def test_nflverse_only_readout_holds_today(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: nothing from Sleeper on disk -> the nflverse figure alone."""
    _nflverse(cache_root, [4.0, 9.0])
    data = build_state(service)["data"]
    assert data["sources"] == 2
    assert data["oldest_days"] == pytest.approx(9.0, abs=0.1)
    assert data["stale"] is True


def test_empty_cache_holds_today(service: CockpitService, cache_root: Path) -> None:
    """holds today: nothing on disk -> no age, not stale, not a fake 0."""
    data = build_state(service)["data"]
    assert data["sources"] == 0 and data["oldest_days"] is None
    assert data["oldest_age_s"] is None and data["stale"] is False


def test_failure_answer_holds_today(
    service: CockpitService, cache_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """holds today: a broken readout answers the same four fields and never raises."""
    import audible.adapters.nflverse as nflverse

    def boom() -> None:
        raise OSError("disk gone")

    monkeypatch.setattr(nflverse, "cache_summary", boom)
    assert build_state(service)["data"] == {
        "sources": 0, "oldest_age_s": None, "oldest_days": None, "stale": False,
    }


def test_healthz_still_counts_the_nflverse_files_only(
    service: CockpitService, cache_root: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: /healthz is the nflverse manifest; the Sleeper files are not in it."""
    from fastapi.testclient import TestClient

    from audible.server import create_app

    _nflverse(cache_root, [2.0])
    _fill_sleeper(cache_root, sleeper_config, catalog_days=200.0, projection_days=1.0)
    body = TestClient(create_app(service, warm=False)).get("/healthz").json()
    assert body["data"]["sources"] == 1
    assert body["data"]["oldest_age_s"] == pytest.approx(2 * DAY, abs=60)
