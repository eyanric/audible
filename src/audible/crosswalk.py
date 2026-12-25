"""Tier-0 identity spine: resolve rostered Sleeper players to nflverse ``gsis_id``.

Nothing in the opportunity layer works until a rostered player joins to nflverse rows,
so this is a first-class, tested component with explicit unmatched handling.

Resolution order (first hit wins):
  1. ``gsis_id`` carried on the Sleeper catalog entry -- authoritative, no join needed.
  2. the ``load_ff_playerids`` crosswalk, keyed by ``sleeper_id`` -- covers catalog gaps.
  3. unmatched -- rookies before their first nflverse row, team D/ST (no gsis), or
     mid-season id churn. Surfaced, never silently dropped or coerced to a default.

AN ID THAT THE MAP PAIRS WITH MORE THAN ONE OTHER ID JOINS NOTHING. A sleeper id on two rows
with two gsis ids (a stale or duplicated row), or one gsis id on two sleeper ids, has no right
answer, and "the row that came last" is an answer that changes with the order of the download.
Two identical rows are one row. A blank is not an id. The drops are counted
(`CrosswalkReport.dropped`) so a bad map shows up as a number, not as a quiet wrong join.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from .models.player import RawPlayerLine


def clean_id(value: Any) -> str | None:
    """An id as text without the blanks around it; None for a null or a blank.

    Every join on an nflverse or Sleeper id goes through this on BOTH sides (where the id is
    keyed and where it is looked up): ``" 00-0033873"`` and ``"00-0033873"`` are one player.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def unambiguous_pairs(
    pairs: Iterable[tuple[Any, Any]],
) -> tuple[list[tuple[str, str]], set[str], set[str]]:
    """The distinct (a, b) id pairs in which neither id has another partner.

    Returns ``(kept, ambiguous_a, ambiguous_b)``: the pairs that join, and the ids on either
    side that had more than one partner (every pair they were in is gone). A pair with a
    blank or null on either side is not a pair. The same pair twice is one pair. ``kept`` is
    sorted, so nothing downstream depends on the order the rows came in.
    """
    distinct: set[tuple[str, str]] = set()
    for a, b in pairs:
        a_id, b_id = clean_id(a), clean_id(b)
        if a_id is not None and b_id is not None:
            distinct.add((a_id, b_id))
    partners_a: dict[str, set[str]] = {}
    partners_b: dict[str, set[str]] = {}
    for a_id, b_id in distinct:
        partners_a.setdefault(a_id, set()).add(b_id)
        partners_b.setdefault(b_id, set()).add(a_id)
    ambiguous_a = {k for k, v in partners_a.items() if len(v) > 1}
    ambiguous_b = {k for k, v in partners_b.items() if len(v) > 1}
    kept = sorted(
        (a_id, b_id) for a_id, b_id in distinct
        if a_id not in ambiguous_a and b_id not in ambiguous_b
    )
    return kept, ambiguous_a, ambiguous_b


@dataclass(frozen=True, slots=True)
class ResolvedPlayer:
    sleeper_id: str
    name: str
    primary_position: str
    gsis_id: str | None
    source: str  # "catalog" | "ff_playerids" | "unmatched"

    @property
    def matched(self) -> bool:
        # An id that is empty after trimming is no id: it joins nothing, so it is not a match.
        return clean_id(self.gsis_id) is not None


@dataclass(frozen=True, slots=True)
class CrosswalkReport:
    resolved: list[ResolvedPlayer]
    matched: list[ResolvedPlayer]
    unmatched: list[ResolvedPlayer]
    # Ids the id map pairs with more than one other id: they joined nothing (see the module
    # docstring). A field of the report, so `audible crosswalk` and tests can read it.
    dropped: int = 0

    @property
    def match_rate(self) -> float:
        return len(self.matched) / len(self.resolved) if self.resolved else 0.0

    def source_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for player in self.resolved:
            counts[player.source] = counts.get(player.source, 0) + 1
        return counts


class Crosswalk:
    """Sleeper player_id -> nflverse gsis_id, with catalog-first, ff_playerids fallback."""

    def __init__(self, id_map_rows: list[dict[str, Any]]) -> None:
        kept, ambiguous_sleeper, ambiguous_gsis = unambiguous_pairs(
            (row.get("sleeper_id"), row.get("gsis_id")) for row in id_map_rows
        )
        self._by_sleeper: dict[str, str] = dict(kept)
        self.dropped: int = len(ambiguous_sleeper) + len(ambiguous_gsis)

    @classmethod
    def from_nflverse(cls) -> Crosswalk:
        from .adapters.nflverse import load_id_map

        return cls(load_id_map())

    def resolve(self, line: RawPlayerLine) -> ResolvedPlayer:
        catalog_gsis = clean_id(line.ids.get("gsis_id"))
        if catalog_gsis:
            return ResolvedPlayer(
                line.player_id, line.name, line.primary_position, catalog_gsis, "catalog"
            )
        fallback_gsis = self._by_sleeper.get(clean_id(line.player_id) or "")
        if fallback_gsis:
            return ResolvedPlayer(
                line.player_id, line.name, line.primary_position, fallback_gsis, "ff_playerids"
            )
        return ResolvedPlayer(
            line.player_id, line.name, line.primary_position, None, "unmatched"
        )

    def resolve_all(self, lines: list[RawPlayerLine]) -> CrosswalkReport:
        resolved = [self.resolve(line) for line in lines]
        matched = [r for r in resolved if r.matched]
        unmatched = [r for r in resolved if not r.matched]
        return CrosswalkReport(
            resolved=resolved, matched=matched, unmatched=unmatched, dropped=self.dropped
        )
