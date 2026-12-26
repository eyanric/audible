"""Consensus snapshot store (Metrics Addendum 01, B2).

You can never backtest rankings you didn't save. This captures dated, source-tagged
parquet of the consensus projections/rankings so that a season from now there's a real
historical baseline for the honesty gate. Append-only: a past date's file is never
overwritten (re-running today is idempotent unless ``force``). A capture is written to a
temporary file and moved into place, so a failed write leaves nothing under the day's name;
a file there that does not read whole, or holds no rows, is set aside as ``.broken``.

A source that could only be answered from a stored copy (the network failed) or came back
empty is not archived for that date: a file of last year's rankings under this week's name is
worse than no file, because nothing would ever say so. See :class:`SourceNotCaptured`.

Run weekly on the homelab (cron):  ``audible snapshot``
Requires the nflverse extra (parquet + FantasyPros rankings): ``uv sync --extra nflverse``.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

# repo_root/snapshots -- snapshot.py is at src/audible/snapshot.py
SNAPSHOTS_DIR: Path = Path(__file__).resolve().parents[2] / "snapshots"


def today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


class SourceNotCaptured(Exception):  # noqa: N818 -- a verdict about the source, not a fault
    """Raised by a source's ``rows()``: today's answer is not available, write no file.

    The message is shown to the operator as the reason.
    """


@runtime_checkable
class SnapshotSource(Protocol):
    name: str

    def rows(self) -> list[dict[str, Any]]:
        ...


@dataclass(frozen=True)
class SnapshotResult:
    source: str
    path: Path
    rows: int
    skipped: bool
    # Why no file was written for this date (a stored copy or an empty answer). None = written
    # or skipped.
    refused: str | None = None


def _write_parquet(rows: list[dict[str, Any]], path: Path) -> Path:
    """Write *rows* to a new temporary file beside *path* and return its path.

    Never to *path* itself: a write that dies half way (a full volume) would leave a broken
    file under the day's name, and the next run would take it for the capture. The name is
    unique to this run and does not end in ``.parquet``, so nothing that globs the archive
    can read a half-written file as a capture.
    """
    import polars as pl

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(name)
    try:
        pl.DataFrame(rows).write_parquet(tmp)
        with tmp.open("rb") as fh:
            os.fsync(fh.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _is_broken(path: Path) -> bool:
    """True if the file under a capture's name is not a capture: it does not read whole, or
    holds no rows.

    Only a polars error or 0 rows is a verdict. Anything else (no polars, an ``OSError``
    on the way) says nothing about the file, so it propagates and the caller refuses the
    source and leaves the file alone.
    """
    import polars as pl

    try:
        return pl.read_parquet(path).height == 0
    except pl.exceptions.PolarsError:
        return True


def _set_aside(path: Path) -> Path:
    """Rename a broken file to ``<name>.broken`` (``.broken.2``, ... if taken); never delete."""
    target = path.with_name(path.name + ".broken")
    n = 2
    while target.exists():
        target = path.with_name(f"{path.name}.broken.{n}")
        n += 1
    path.rename(target)
    return target


def capture(
    source: SnapshotSource,
    *,
    date: str | None = None,
    out_dir: Path = SNAPSHOTS_DIR,
    force: bool = False,
) -> SnapshotResult:
    """Capture *source* to ``out_dir/{source}/{date}.parquet`` (append-only).

    Any ``Exception`` from the source or the write is a refused result carrying the error's
    type and message, so :func:`run` always asks every source: the weekly rankings exist only
    that week, and one source failing must not cost the other. ``KeyboardInterrupt`` and
    ``SystemExit`` still end the run.
    """
    stamp = date or today_utc()
    path = out_dir / source.name / f"{stamp}.parquet"

    def refused(reason: str) -> SnapshotResult:
        return SnapshotResult(source.name, path, 0, skipped=False, refused=reason)

    try:
        broken = False
        if path.exists():
            broken = _is_broken(path)
            if not broken and not force:
                return SnapshotResult(source.name, path, 0, skipped=True)
        rows = source.rows()
        if not rows:
            return refused("empty answer (0 rows)")
        for row in rows:
            row["captured_date"] = stamp
            row["source"] = source.name
        tmp = _write_parquet(rows, path)
        try:
            if broken:
                # Only now, with the new capture complete: if the write had failed the
                # broken file would be the only evidence of what happened.
                _set_aside(path)
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return SnapshotResult(source.name, path, len(rows), skipped=False)
    except SourceNotCaptured as exc:
        return refused(str(exc))
    except Exception as exc:  # noqa: BLE001 -- one source failing must not stop the others
        return refused(f"{type(exc).__name__}: {exc}")


def run(
    sources: list[SnapshotSource],
    *,
    date: str | None = None,
    out_dir: Path = SNAPSHOTS_DIR,
    force: bool = False,
) -> list[SnapshotResult]:
    return [capture(s, date=date, out_dir=out_dir, force=force) for s in sources]


class SleeperProjectionsSource:
    """Sleeper (Rotowire) season projections across positions -- league-agnostic raw lines."""

    name = "sleeper_projections"

    def __init__(self, season: int, positions: list[str], adapter: Any = None) -> None:
        self.season = season
        self.positions = positions
        self._adapter = adapter

    def rows(self) -> list[dict[str, Any]]:
        from .adapters import sleeper
        from .adapters.sleeper import SleeperAdapter

        adapter = self._adapter or SleeperAdapter()
        try:
            out: list[dict[str, Any]] = []
            empty: list[str] = []
            stored: list[str] = []
            for position in self.positions:
                key = sleeper.projection_key(self.season, position)
                sleeper.forget_projection_origin(key)
                answer = adapter.get_projections(self.season, position)
                # Only a refresh asks the network; outside one, disk is the expected answer.
                if sleeper.PROJECTIONS_REFRESH and sleeper.projection_origins().get(key) == "disk":
                    stored.append(position)
                if not answer:
                    empty.append(position)
                for r in answer:
                    stats = r.get("stats") or {}
                    out.append(
                        {
                            "season": self.season,
                            "scope": "season",
                            "player_id": str(r.get("player_id")),
                            "position": position,
                            "company": r.get("company"),
                            "pts_std": stats.get("pts_std"),
                            "pts_half_ppr": stats.get("pts_half_ppr"),
                            "pts_ppr": stats.get("pts_ppr"),
                            "stats_json": json.dumps(stats, sort_keys=True),
                        }
                    )
            problems = []
            if empty:
                problems.append(f"empty answer for {', '.join(empty)}")
            if stored:
                problems.append(
                    f"only a stored copy answered for {', '.join(stored)} "
                    "(the fetch failed or came back empty)"
                )
            if problems:
                raise SourceNotCaptured("; ".join(problems))
            return out
        finally:
            if self._adapter is None:
                adapter.close()


class FantasyProsRankingsSource:
    """FantasyPros consensus rankings via nflverse (current-only -> must be snapshotted)."""

    name = "fantasypros_rankings"

    def __init__(self, rank_type: str = "draft") -> None:
        self.rank_type = rank_type

    def rows(self) -> list[dict[str, Any]]:
        from .adapters import nflverse

        key = nflverse.rankings_key(self.rank_type)
        rows = nflverse.load_rankings(self.rank_type)
        if not rows:
            raise SourceNotCaptured("empty answer (0 rows)")
        # Only a refresh asks the network; outside one, disk is the expected answer.
        if nflverse.refresh_requested() and nflverse.origins().get(key) == "disk":
            raise SourceNotCaptured(
                "only a stored copy answered (the fetch failed or came back empty)"
            )
        return rows
