from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from audible.snapshot import SnapshotResult, SourceNotCaptured, capture, run

pl = pytest.importorskip("polars")  # parquet writing needs the nflverse extra


class FakeSource:
    name = "fake_source"

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows
        self.calls = 0

    def rows(self) -> list[dict[str, Any]]:
        self.calls += 1
        return [dict(r) for r in self._rows]


def test_capture_writes_dated_parquet(tmp_path: Path) -> None:
    src = FakeSource([{"player_id": "1", "pts": 10.0}, {"player_id": "2", "pts": 5.0}])
    result = capture(src, date="2026-06-27", out_dir=tmp_path)
    expected_path = tmp_path / "fake_source" / "2026-06-27.parquet"
    assert result == SnapshotResult("fake_source", expected_path, 2, False)
    assert result.path.exists()

    df = pl.read_parquet(result.path)
    assert df.height == 2
    # capture stamps every row with the date + source
    assert set(df["captured_date"].to_list()) == {"2026-06-27"}
    assert set(df["source"].to_list()) == {"fake_source"}


def test_capture_is_append_only_unless_forced(tmp_path: Path) -> None:
    src = FakeSource([{"player_id": "1"}])
    first = capture(src, date="2026-06-27", out_dir=tmp_path)
    assert not first.skipped and src.calls == 1

    # same date again -> skipped, source not re-pulled (past data never overwritten)
    second = capture(src, date="2026-06-27", out_dir=tmp_path)
    assert second.skipped and second.rows == 0 and src.calls == 1

    # force overwrites
    third = capture(src, date="2026-06-27", out_dir=tmp_path, force=True)
    assert not third.skipped and src.calls == 2


def test_run_captures_each_source(tmp_path: Path) -> None:
    results = run(
        [FakeSource([{"a": 1}]), FakeSource([{"b": 2}])],
        date="2026-06-27",
        out_dir=tmp_path,
    )
    assert len(results) == 2
    assert all(r.path.exists() for r in results)


# --- a failing source or write never stops the run or damages a capture (review 21046, 4 and 5)


class RaisingSource:
    def __init__(self, name: str, exc: BaseException) -> None:
        self.name = name
        self._exc = exc
        self.calls = 0

    def rows(self) -> list[dict[str, Any]]:
        self.calls += 1
        raise self._exc


class Named(FakeSource):
    def __init__(self, name: str, rows: list[dict[str, Any]]) -> None:
        super().__init__(rows)
        self.name = name


def _files(root: Path, source: str) -> list[str]:
    folder = root / source
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def _good_file(root: Path, source: str, date: str, n: int = 3) -> Path:
    path = root / source / f"{date}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"player_id": [str(i) for i in range(n)], "rank": list(range(n))}).write_parquet(
        path
    )
    return path


def _failing_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """A full volume: part of the file is on disk, then the write raises."""

    def write(self: Any, file: Any, *a: Any, **k: Any) -> None:
        Path(file).write_bytes(b"PAR1" + b"\x00" * 100)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pl.DataFrame, "write_parquet", write)


def test_a_source_that_raises_is_refused_and_the_next_one_is_still_asked(tmp_path: Path) -> None:
    first = RaisingSource("first_source", ConnectionError("name resolution failed"))
    second = Named("second_source", [{"player_id": "1"}])
    results = run([first, second], date="2026-12-27", out_dir=tmp_path)
    assert [r.source for r in results] == ["first_source", "second_source"]
    assert results[0].refused == "ConnectionError: name resolution failed"
    assert results[0].rows == 0 and not results[0].skipped
    assert second.calls == 1 and results[1].rows == 1 and results[1].refused is None
    assert _files(tmp_path, "first_source") == []


def test_source_not_captured_keeps_its_message_alone_as_the_reason(tmp_path: Path) -> None:
    result = capture(
        RaisingSource("s", SourceNotCaptured("empty answer for WR")),
        date="2026-12-27", out_dir=tmp_path,
    )
    assert result.refused == "empty answer for WR"


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), SystemExit(2)])
def test_an_interrupt_or_exit_still_ends_the_run(tmp_path: Path, exc: BaseException) -> None:
    later = Named("later", [{"a": 1}])
    with pytest.raises(type(exc)):
        run([RaisingSource("s", exc), later], date="2026-12-27", out_dir=tmp_path)
    assert later.calls == 0


def test_a_source_with_no_rows_is_refused_and_writes_no_file(tmp_path: Path) -> None:
    result = capture(FakeSource([]), date="2026-12-27", out_dir=tmp_path)
    assert result.refused == "empty answer (0 rows)"
    assert result.rows == 0 and not result.skipped
    assert _files(tmp_path, "fake_source") == []


def test_rows_that_cannot_be_stamped_are_refused_not_raised(tmp_path: Path) -> None:
    class Odd:
        name = "odd"

        def rows(self) -> list[Any]:
            return [{"a": 1}, None]

    result = capture(Odd(), date="2026-12-27", out_dir=tmp_path)
    assert result.refused is not None and result.refused.startswith("TypeError")
    assert _files(tmp_path, "odd") == []


def test_a_failed_write_leaves_no_file_and_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _failing_write(monkeypatch)
    result = capture(FakeSource([{"player_id": "1"}]), date="2026-12-27", out_dir=tmp_path)
    assert result.refused is not None and "No space left" in result.refused
    assert _files(tmp_path, "fake_source") == []
    monkeypatch.undo()
    # the next run, with space back, captures the day instead of skipping a broken file
    again = capture(FakeSource([{"player_id": "1"}]), date="2026-12-27", out_dir=tmp_path)
    assert not again.skipped and again.rows == 1 and again.refused is None


@pytest.mark.parametrize("force", [False, True])
def test_a_failed_write_leaves_an_earlier_file_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force: bool
) -> None:
    good = _good_file(tmp_path, "fake_source", "2026-12-20")
    before = good.read_bytes()
    _failing_write(monkeypatch)
    result = capture(
        FakeSource([{"player_id": "9"}]), date="2026-12-20", out_dir=tmp_path, force=force
    )
    assert result.skipped is not force
    assert (result.refused is not None) is force
    assert good.read_bytes() == before
    assert _files(tmp_path, "fake_source") == ["2026-12-20.parquet"]


def test_the_temporary_file_is_unique_in_the_same_folder_and_not_a_parquet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    moves: list[tuple[Path, Path]] = []
    real = os.replace

    def spy(src: Any, dst: Any) -> None:
        moves.append((Path(src), Path(dst)))
        real(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    capture(FakeSource([{"a": 1}]), date="2026-12-27", out_dir=tmp_path)
    capture(FakeSource([{"a": 1}]), date="2026-12-28", out_dir=tmp_path)
    assert len(moves) == 2
    for src, dst in moves:
        assert src.parent == dst.parent
        assert not src.name.endswith(".parquet")
    assert moves[0][0] != moves[1][0]


@pytest.mark.parametrize("kind", ["garbage", "empty file", "cut off", "zero rows"])
def test_a_broken_file_under_todays_name_is_set_aside_and_replaced(
    tmp_path: Path, kind: str
) -> None:
    path = tmp_path / "fake_source" / "2026-12-27.parquet"
    path.parent.mkdir(parents=True)
    if kind == "garbage":
        path.write_bytes(b"PAR1\x00garbage")
    elif kind == "empty file":
        path.write_bytes(b"")
    elif kind == "cut off":
        _good_file(tmp_path, "fake_source", "2026-12-27", n=200)
        path.write_bytes(path.read_bytes()[:-60])
    else:
        pl.DataFrame({"player_id": []}, schema={"player_id": pl.String}).write_parquet(path)
    broken_bytes = path.read_bytes()
    src = FakeSource([{"player_id": "1"}, {"player_id": "2"}])
    result = capture(src, date="2026-12-27", out_dir=tmp_path)
    assert not result.skipped and result.rows == 2 and result.refused is None
    assert pl.read_parquet(path).height == 2
    kept = tmp_path / "fake_source" / "2026-12-27.parquet.broken"
    assert kept.read_bytes() == broken_bytes, "the broken file is kept, never deleted"
    assert _files(tmp_path, "fake_source") == ["2026-12-27.parquet", "2026-12-27.parquet.broken"]


def test_a_second_broken_file_gets_a_number(tmp_path: Path) -> None:
    path = tmp_path / "fake_source" / "2026-12-27.parquet"
    path.parent.mkdir(parents=True)
    for n in range(3):
        path.write_bytes(b"junk%d" % n)
        capture(FakeSource([{"a": 1}]), date="2026-12-27", out_dir=tmp_path)
        path.unlink()
    names = _files(tmp_path, "fake_source")
    assert len([n for n in names if ".broken" in n]) == 3 and len(set(names)) == 3


def test_a_whole_read_is_needed_to_count_as_captured(tmp_path: Path) -> None:
    """A file whose footer (schema) is fine but whose body is bad is not a capture."""
    path = _good_file(tmp_path, "fake_source", "2026-12-27", n=500)
    data = path.read_bytes()
    # corrupt the middle of the data pages, keep the footer
    path.write_bytes(data[:4] + b"\xff" * (len(data) // 2) + data[4 + len(data) // 2 :])
    assert pl.read_parquet_schema(path), "the schema alone still reads"
    with pytest.raises(pl.exceptions.PolarsError):
        pl.read_parquet(path)
    src = FakeSource([{"player_id": "1"}])
    result = capture(src, date="2026-12-27", out_dir=tmp_path)
    assert not result.skipped and src.calls == 1 and result.rows == 1
    assert (tmp_path / "fake_source" / "2026-12-27.parquet.broken").exists()


def test_a_broken_file_is_set_aside_also_with_force(tmp_path: Path) -> None:
    path = tmp_path / "fake_source" / "2026-12-27.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"junk")
    capture(FakeSource([{"a": 1}]), date="2026-12-27", out_dir=tmp_path, force=True)
    assert (path.parent / "2026-12-27.parquet.broken").read_bytes() == b"junk"
    assert pl.read_parquet(path).height == 1


def test_a_good_file_forced_over_is_replaced_and_nothing_is_set_aside(tmp_path: Path) -> None:
    _good_file(tmp_path, "fake_source", "2026-12-27", n=3)
    capture(FakeSource([{"player_id": "x"}]), date="2026-12-27", out_dir=tmp_path, force=True)
    assert _files(tmp_path, "fake_source") == ["2026-12-27.parquet"]
    assert pl.read_parquet(tmp_path / "fake_source" / "2026-12-27.parquet").height == 1


def test_a_broken_file_is_not_set_aside_when_the_new_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "fake_source" / "2026-12-27.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"junk")
    _failing_write(monkeypatch)
    result = capture(FakeSource([{"a": 1}]), date="2026-12-27", out_dir=tmp_path)
    assert result.refused is not None
    assert _files(tmp_path, "fake_source") == ["2026-12-27.parquet"]
    assert path.read_bytes() == b"junk"


def test_a_source_that_answers_nothing_does_not_set_a_broken_file_aside(tmp_path: Path) -> None:
    path = tmp_path / "fake_source" / "2026-12-27.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"junk")
    result = capture(FakeSource([]), date="2026-12-27", out_dir=tmp_path)
    assert result.refused == "empty answer (0 rows)"
    assert _files(tmp_path, "fake_source") == ["2026-12-27.parquet"]


def test_an_unreadable_existing_file_is_refused_and_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = _good_file(tmp_path, "fake_source", "2026-12-27")
    before = good.read_bytes()

    def denied(*_a: Any, **_k: Any) -> Any:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(pl, "read_parquet", denied)
    src = FakeSource([{"a": 1}])
    result = capture(src, date="2026-12-27", out_dir=tmp_path)
    assert result.refused is not None and "PermissionError" in result.refused
    assert not result.skipped and src.calls == 0
    assert good.read_bytes() == before
    assert _files(tmp_path, "fake_source") == ["2026-12-27.parquet"]


def test_a_missing_polars_is_refused_and_leaves_the_file_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    path = tmp_path / "fake_source" / "2026-12-27.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"junk")
    monkeypatch.setitem(sys.modules, "polars", None)  # `import polars` now raises ImportError
    result = capture(FakeSource([{"a": 1}]), date="2026-12-27", out_dir=tmp_path)
    assert result.refused is not None and "polars" in result.refused
    assert _files(tmp_path, "fake_source") == ["2026-12-27.parquet"]
    assert path.read_bytes() == b"junk"
