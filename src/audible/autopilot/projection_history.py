# pyright: strict
"""What Audible read for a player, per league: ESPN's projection and injury status over time.

Pitch v3 "Audible files waiver claims, Eric approves each one in Discord", section 1: the
waiver role factor needs to know whether ESPN has *already moved* a player's projection since
a piece of news. Audible cannot ask ESPN what the projection was yesterday, so each run
records what it read, and a later run compares. This module is that store: pure apart from
``ProjectionHistory.load`` / ``save``, no clock (callers pass ``now_ms``).

The file is small on purpose: at most ``KEEP_PER_PLAYER`` readings per player, and nothing
older than ``KEEP_MS``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

KEEP_PER_PLAYER = 20
KEEP_MS = 21 * 24 * 60 * 60 * 1000
VERSION = 1


@dataclass(frozen=True)
class Reading:
    """One read of a player. ``hundredths`` is the projected points *100 for ``week`` (None
    when ESPN had no projection); ``status`` is ESPN's injuryStatus (None when not read)."""

    read_ms: int
    week: int
    hundredths: int | None
    status: str | None


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _row_to_reading(row: object) -> Reading | None:
    """A stored row back to a Reading, or None for a malformed row (the caller skips it)."""
    if not isinstance(row, list):
        return None
    cells: list[Any] = row  # pyright: ignore[reportUnknownVariableType]
    if len(cells) != 4:
        return None
    read_ms, week, hundredths, status = cells
    if not _is_int(read_ms) or not _is_int(week):
        return None
    if hundredths is not None and not _is_int(hundredths):
        return None
    if status is not None and not isinstance(status, str):
        return None
    return Reading(read_ms, week, hundredths, status)


class ProjectionHistory:
    def __init__(self) -> None:
        self._data: dict[str, dict[int, list[Reading]]] = {}

    def _readings(self, league: str, player_id: int) -> list[Reading]:
        """Oldest first. Sorted on read (stable), so a late-recorded older reading still
        lands in time order."""
        return sorted(self._data.get(league, {}).get(player_id, []), key=lambda r: r.read_ms)

    def record(self, league: str, player_id: int, reading: Reading) -> None:
        bucket = self._data.setdefault(league, {}).setdefault(player_id, [])
        bucket.append(reading)
        bucket.sort(key=lambda r: r.read_ms)
        del bucket[:-KEEP_PER_PLAYER]

    def last_before(
        self, league: str, player_id: int, t_ms: int, *, week: int | None = None
    ) -> Reading | None:
        """The newest reading strictly before ``t_ms`` (for ``week`` when given)."""
        for reading in reversed(self._readings(league, player_id)):
            if reading.read_ms < t_ms and (week is None or reading.week == week):
                return reading
        return None

    def latest(self, league: str, player_id: int) -> Reading | None:
        readings = self._readings(league, player_id)
        return readings[-1] if readings else None

    def status_since(self, league: str, player_id: int) -> int | None:
        """When the current status arrived, as far as Audible's own reads can tell.

        ``read_ms`` of the oldest reading in the newest unbroken run of the current status,
        and ONLY when an earlier stored reading with a different status exists: a history that
        is all OUT proves nothing about when the player went out (Audible may simply not have
        looked before). The time is the first read that *saw* it, so it is an upper bound on
        when the news arrived; that is the safe side for "has the projection moved since".
        """
        readings = self._readings(league, player_id)
        if not readings:
            return None
        current = readings[-1].status
        start = len(readings) - 1
        while start > 0 and readings[start - 1].status == current:
            start -= 1
        if start == 0:
            return None
        return readings[start].read_ms

    def prune(self, now_ms: int) -> None:
        """Drop readings older than ``KEEP_MS``, and players / leagues left empty."""
        cutoff = now_ms - KEEP_MS
        for league in list(self._data):
            players = self._data[league]
            for player_id in list(players):
                kept = [r for r in players[player_id] if r.read_ms >= cutoff]
                if kept:
                    players[player_id] = kept
                else:
                    del players[player_id]
            if not players:
                del self._data[league]

    def dumps(self) -> str:
        leagues: dict[str, dict[str, list[list[Any]]]] = {
            league: {
                str(pid): [[r.read_ms, r.week, r.hundredths, r.status] for r in readings]
                for pid, readings in sorted(players.items())
            }
            for league, players in sorted(self._data.items())
        }
        return json.dumps({"version": VERSION, "leagues": leagues})

    @classmethod
    def loads(cls, text: str) -> ProjectionHistory:
        """Parse a stored history. ValueError when the file as a whole is unusable (not JSON,
        wrong shape, unknown version); a malformed row or player is skipped."""
        raw: object = json.loads(text)  # JSONDecodeError is a ValueError
        if not isinstance(raw, dict):
            raise ValueError("projection history: top level is not an object")
        doc: dict[str, Any] = raw  # pyright: ignore[reportUnknownVariableType]
        if doc.get("version") != VERSION or not _is_int(doc.get("version")):
            raise ValueError(f"projection history: unknown version {doc.get('version')!r}")
        leagues = doc.get("leagues")
        if not isinstance(leagues, dict):
            raise ValueError("projection history: 'leagues' is not an object")
        history = cls()
        for league, players in leagues.items():  # pyright: ignore[reportUnknownVariableType]
            if not isinstance(league, str) or not isinstance(players, dict):
                continue
            for pid, rows in players.items():  # pyright: ignore[reportUnknownVariableType]
                if not isinstance(pid, str) or not pid.isdigit() or not isinstance(rows, list):
                    continue
                for row in rows:  # pyright: ignore[reportUnknownVariableType]
                    reading = _row_to_reading(row)  # pyright: ignore[reportUnknownArgumentType]
                    if reading is not None:
                        history.record(league, int(pid), reading)
        return history

    @classmethod
    def load(cls, path: Path) -> ProjectionHistory:
        """A missing file is an empty history; an unreadable one raises (the caller decides
        whether to run without history or stop)."""
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return cls()
        return cls.loads(text)

    def save(self, path: Path) -> None:
        """Write a temp file named with the pid in the same folder, then ``os.replace``: a
        crash mid-write never leaves a half file, and two processes never share a temp."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            tmp.write_text(self.dumps(), encoding="utf-8")
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
