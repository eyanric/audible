"""ProjectionHistory: what Audible read per player, per league (offline, pure)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from audible.autopilot import projection_history as ph
from audible.autopilot.projection_history import (
    KEEP_MS,
    KEEP_PER_PLAYER,
    ProjectionHistory,
    Reading,
)

L = "espn_davis_drive"
P = 3047876
DAY = 24 * 60 * 60 * 1000


def r(
    t: int, hundredths: int | None = 1000, status: str | None = "ACTIVE", week: int = 17
) -> Reading:
    return Reading(t, week, hundredths, status)


def test_record_keeps_twenty_newest() -> None:
    h = ProjectionHistory()
    for t in range(1, 31):
        h.record(L, P, r(t))
    assert KEEP_PER_PLAYER == 20
    assert h.latest(L, P) == r(30)
    # the ten oldest are gone: nothing before t=11 remains
    assert h.last_before(L, P, 11) is None
    assert h.last_before(L, P, 12) == r(11)
    # another player and another league are separate
    h.record("other", P, r(5))
    assert h.latest("other", P) == r(5)
    assert h.latest(L, P + 1) is None


def test_last_before_and_latest() -> None:
    h = ProjectionHistory()
    assert h.latest(L, P) is None and h.last_before(L, P, 99) is None
    h.record(L, P, r(100, 500))
    h.record(L, P, r(200, 600, week=18))
    h.record(L, P, r(300, 700))
    assert h.latest(L, P) == r(300, 700)
    assert h.last_before(L, P, 300) == r(200, 600, week=18)  # strictly before
    assert h.last_before(L, P, 100) is None
    assert h.last_before(L, P, 250, week=17) == r(100, 500)  # week filter skips t=200
    assert h.last_before(L, P, 250, week=16) is None


def test_status_since_newest_run() -> None:
    h = ProjectionHistory()
    for t, s in [(1, "ACTIVE"), (2, "OUT"), (3, "ACTIVE"), (4, "OUT"), (5, "OUT"), (6, "OUT")]:
        h.record(L, P, r(t, status=s))
    assert h.status_since(L, P) == 4  # the run 4..6; the earlier OUT at 2 is broken
    h.record(L, P, r(7, status="ACTIVE"))
    assert h.status_since(L, P) == 7


def test_prune_21_days() -> None:
    h = ProjectionHistory()
    now = 100 * DAY
    assert KEEP_MS == 21 * DAY
    h.record(L, P, r(now - 21 * DAY - 1))
    h.record(L, P, r(now - 21 * DAY))
    h.record(L, P + 1, r(now - 30 * DAY))
    h.record("gone", P, r(now - 30 * DAY))
    h.prune(now)
    assert h.last_before(L, P, now) == r(now - 21 * DAY)
    assert h.latest(L, P + 1) is None
    assert h.latest("gone", P) is None
    assert json.loads(h.dumps())["leagues"].keys() == {L}


def test_round_trip_and_bad_row_skipped() -> None:
    h = ProjectionHistory()
    h.record(L, P, r(1, 1234, "OUT"))
    h.record(L, P, r(2, None, None, week=18))
    text = h.dumps()
    assert json.loads(text) == {
        "version": 1,
        "leagues": {L: {str(P): [[1, 17, 1234, "OUT"], [2, 18, None, None]]}},
    }
    back = ProjectionHistory.loads(text)
    assert back.dumps() == text
    doc = json.loads(text)
    bad_rows = [[3, 17, 5], "junk", [4, "x", 1, None], [5, 17, 1.5, None], [6, 17, 1, 7]]
    doc["leagues"][L][str(P)] += bad_rows
    doc["leagues"][L]["notanid"] = [[1, 1, 1, None]]
    again = ProjectionHistory.loads(json.dumps(doc))
    assert again.dumps() == text
    for bad in ("not json", "[]", '{"version": 1}', '{"version": 1, "leagues": []}'):
        with pytest.raises(ValueError):
            ProjectionHistory.loads(bad)


def test_unknown_version_raises(tmp_path: Path) -> None:
    for text in (
        '{"version": 2, "leagues": {}}',
        '{"leagues": {}}',
        '{"version": true, "leagues": {}}',
    ):
        with pytest.raises(ValueError):
            ProjectionHistory.loads(text)
    path = tmp_path / "h.json"
    path.write_text('{"version": 2, "leagues": {}}')
    with pytest.raises(ValueError):
        ProjectionHistory.load(path)
    assert ProjectionHistory.load(tmp_path / "missing.json").dumps() == ProjectionHistory().dumps()
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError):  # UnicodeDecodeError: unreadable raises, caller decides
        ProjectionHistory.load(path)


def test_save_is_atomic_temp_with_pid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "sub" / "history.json"
    h = ProjectionHistory()
    h.record(L, P, r(1))
    seen: list[tuple[str, str]] = []
    real = os.replace

    def spy(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        assert Path(src).exists()
        assert path.exists() == bool(seen)  # the final file appears only at the replace
        seen.append((Path(src).name, Path(dst).name))
        real(src, dst)

    monkeypatch.setattr(ph.os, "replace", spy)
    h.save(path)
    assert len(seen) == 1 and str(os.getpid()) in seen[0][0] and seen[0][1] == "history.json"
    assert path.parent.joinpath(seen[0][0]).exists() is False  # temp was replaced away
    assert ProjectionHistory.load(path).dumps() == h.dumps()
    # a second save replaces the first file
    h.record(L, P, r(2))
    h.save(path)
    assert ProjectionHistory.load(path).latest(L, P) == r(2)
    assert sorted(p.name for p in path.parent.iterdir()) == ["history.json"]

    def boom(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        raise OSError("disk")

    monkeypatch.setattr(ph.os, "replace", boom)
    with pytest.raises(OSError):
        h.save(path)
    assert sorted(p.name for p in path.parent.iterdir()) == ["history.json"]  # temp cleaned
