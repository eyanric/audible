"""Per-player usage context -- DISPLAYED, never ranked.

DDAFFL pays 0.5 a reception to WR/TE, so targets are the currency of the edge while the
consensus projection prices yards and touchdowns. These are the volume-and-role numbers
behind that gap, surfaced next to a player so the disagreement is visible at the pick.

WHAT THIS IS NOT. Nothing here enters the sort. This module is imported by the state
builder and the MCP surface, never by `board.py`, `value/` or `scoring/` -- the board is
built, ranked and frozen before any of this is looked up, and the lookup is keyed by the
board's own player id. A missing usage row moves a player on the board by exactly nothing,
which is the property `qa_board_invariants` asserts rather than assumes.

SEASONS. Usage is PRIOR-season observed volume; the depth-chart slot and the bye
week are CURRENT-season, because those are the only ones you can act on.

DEGRADATION. Every source is read through the nflverse disk cache, and each is wrapped so a
failure costs one field rather than the board. `missing_sources` records what could not be
read, so the cockpit can say a number is absent instead of implying it is zero. A source is
named there when its fetch fails, when its table has no rows, and when a column it needs is
missing (the other sources, and the other column of a pair, still load).

IDS. Every id is compared without the blanks around it, on the side that keys it and on the
side that looks it up. An id that the id map pairs with more than one other id (a sleeper id
with two gsis ids, a gsis id with two sleeper ids) joins nothing, and the count is logged once.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..crosswalk import clean_id, unambiguous_pairs

log = logging.getLogger("audible.draft.usage")


@dataclass(frozen=True, slots=True)
class UsageContext:
    """One player's displayed usage. Every field is optional -- absence is not zero."""

    target_share: float | None = None          # mean weekly share of team targets, prior season
    air_yards_share: float | None = None       # mean weekly share of team air yards, prior season
    route_participation: float | None = None   # PROXY: pass-snap share (see the adapter)
    snap_share: float | None = None            # mean offensive snap %, prior season
    depth_slot: str | None = None              # e.g. "WR2", from the current depth chart


@dataclass(frozen=True, slots=True)
class UsageTable:
    by_player_id: dict[str, UsageContext] = field(default_factory=dict)
    # Bye joins on TEAM, not on a player id. That is deliberate: a team defence has no gsis
    # id and never appears in the crosswalk, so a player-keyed bye would silently leave every
    # D/ST blank -- and a D/ST bye is exactly the one you cannot stream around.
    bye_by_team: dict[str, int] = field(default_factory=dict)
    missing_sources: tuple[str, ...] = ()

    def get(self, player_id: str) -> UsageContext | None:
        return self.by_player_id.get(str(player_id))

    def bye(self, team: str | None) -> int | None:
        return self.bye_by_team.get(str(team)) if team else None


def _note(missing: list[str], name: str) -> None:
    if name not in missing:
        missing.append(name)


def _safe(name: str, fn, missing: list[str]):
    """Run one source; on failure record it and return None rather than killing the board."""
    try:
        return fn()
    except Exception:  # noqa: BLE001 -- a missing usage table must never block a draft
        _note(missing, name)
        return None


def _usable(
    frame, name: str, key: str, cols: list[str], missing: list[str], *, need_all: bool = False
):
    """``(frame, columns it has)``, or ``(None, [])`` when it cannot be used at all.

    A table with no rows, without its key column, or without any wanted column is named. With
    only some of the wanted columns it is named too, and what it has still loads -- unless
    ``need_all``: the columns are two halves of one value and neither is any use alone.
    """
    if frame is None:
        return None, []
    have = [c for c in cols if c in frame.columns]
    if frame.height == 0 or key not in frame.columns or not have:
        _note(missing, name)
        return None, []
    if len(have) < len(cols):
        _note(missing, name)
        if need_all:
            return None, []
    return frame, have


def load_usage(
    prior_season: int,
    cur_season: int,
    byes: dict[str, int] | None = None,
) -> UsageTable:
    """Assemble every displayed usage field, keyed by SLEEPER player id (the board's key).

    BYES ARE INJECTED, NOT DERIVED HERE. This module used to compute them from the schedule
    itself, which was a second independent derivation of a fact `server.state.bye_consistency`
    already owns -- and that one is the stricter of the two: it self-checks (B1-B4) and
    refuses to serve anything when the check fails, on the principle that a wrong bye is
    worse than no bye. Two derivations of one fact is two sets of numbers waiting to
    disagree, so this one takes the answer rather than recomputing it. Its team-alias
    handling (`LA` upstream vs `LAR` on the board) lives there too.
    """
    import polars as pl

    from ..adapters.nflverse import (
        depth_chart_slots_frame,
        id_map_frame,
        player_stats_frame,
        route_participation_frame,
        snap_counts_frame,
    )

    missing: list[str] = []

    # Bye joins on team, so it survives a crosswalk failure that kills everything else. An
    # empty dict is the caller saying the derivation failed its own consistency check.
    byes = dict(byes or {})

    def keyed(frame, key: str):
        """The frame with its id column text, trimmed, and without null or blank ids."""
        return frame.with_columns(pl.col(key).cast(pl.String).str.strip_chars().alias(key)).filter(
            pl.col(key).is_not_null() & (pl.col(key) != "")
        )

    # The board keys on Sleeper ids while every nflverse table keys on gsis or pfr, so the
    # crosswalk is the spine -- and the one source with no fallback.
    ids = _safe("ff_playerids", id_map_frame, missing)
    if ids is None or ids.height == 0 or "sleeper_id" not in ids.columns:
        if ids is not None:
            _note(missing, "ff_playerids")
        return UsageTable({}, byes, tuple(missing))
    if "gsis_id" not in ids.columns or "pfr_id" not in ids.columns:
        _note(missing, "ff_playerids")  # the pair that is left still joins

    rows = [
        (clean_id(r["sleeper_id"]), r.get("gsis_id"), r.get("pfr_id"))
        for r in ids.iter_rows(named=True)
    ]
    acc: dict[str, dict[str, object]] = {sid: {} for sid, _, _ in rows if sid is not None}
    # Each pair of ids is judged by itself: a player with two gsis ids can still have one pfr id.
    gsis_pairs, amb_sid_gsis, amb_gsis = unambiguous_pairs((sid, g) for sid, g, _ in rows)
    pfr_pairs, amb_sid_pfr, amb_pfr = unambiguous_pairs((sid, p) for sid, _, p in rows)
    dropped = len(amb_sid_gsis | amb_sid_pfr) + len(amb_gsis) + len(amb_pfr)
    if dropped:
        log.warning("id map: %d ambiguous ids (paired with more than one other id) join "
                    "nothing (sleeper %d, gsis %d, pfr %d)",
                    dropped, len(amb_sid_gsis | amb_sid_pfr), len(amb_gsis), len(amb_pfr))
    by_gsis: dict[str, list[str]] = {}
    by_pfr: dict[str, list[str]] = {}
    for sid, g in gsis_pairs:
        by_gsis.setdefault(g, []).append(sid)
    for sid, p in pfr_pairs:
        by_pfr.setdefault(p, []).append(sid)

    def spread(frame, key_map: dict[str, list[str]], key_col: str, cols: list[str]) -> None:
        for r in frame.iter_rows(named=True):
            for sid in key_map.get(clean_id(r[key_col]) or "", ()):
                for c in cols:
                    val = r.get(c)
                    if val is not None:
                        acc[sid][c] = float(val)

    # -- target share + air-yards share: already in the cached weekly stats ------------------
    # Mean of the weekly shares over the weeks he recorded a line, not total/total: a player
    # who missed six games should read as the share he commanded when he played.
    ps, have = _usable(
        _safe("player_stats", lambda: player_stats_frame([prior_season]), missing),
        "player_stats", "player_id", ["target_share", "air_yards_share"], missing,
    )
    if ps is not None:
        agg = _safe("player_stats", lambda: keyed(ps, "player_id").group_by("player_id").agg(
            *[pl.col(c).mean().alias(c) for c in have]), missing)
        if agg is not None:
            spread(agg, by_gsis, "player_id", have)

    # -- snap share --------------------------------------------------------------------------
    sc, have = _usable(
        _safe("snap_counts", lambda: snap_counts_frame([prior_season]), missing),
        "snap_counts", "pfr_player_id", ["offense_pct"], missing,
    )
    if sc is not None:
        agg = _safe("snap_counts", lambda: keyed(sc, "pfr_player_id").group_by("pfr_player_id")
                    .agg(pl.col("offense_pct").mean().alias("snap_share")), missing)
        if agg is not None:
            spread(agg, by_pfr, "pfr_player_id", ["snap_share"])

    # -- route participation (proxy) -----------------------------------------------------------
    # One row a player already: the adapter sums a traded player's teams and trims the ids.
    rp, _ = _usable(
        _safe("participation", lambda: route_participation_frame(prior_season), missing),
        "participation", "gsis_id", ["route_participation"], missing,
    )
    if rp is not None:
        spread(rp, by_gsis, "gsis_id", ["route_participation"])

    # -- depth-chart slot ------------------------------------------------------------------------
    dc, _ = _usable(
        _safe("depth_charts", lambda: depth_chart_slots_frame(cur_season), missing),
        "depth_charts", "gsis_id", ["pos_abb", "pos_rank"], missing, need_all=True,
    )
    if dc is not None:
        # One slot per trimmed id: if two raw ids trim to one, the better rank (then the
        # position's name) decides, so the answer does not depend on the row order.
        slots: dict[str, tuple[int, str]] = {}
        for r in dc.iter_rows(named=True):
            gsis, abb, rank = clean_id(r["gsis_id"]), r.get("pos_abb"), r.get("pos_rank")
            if gsis is not None and abb and rank is not None:
                slots[gsis] = min(slots.get(gsis, (int(rank), str(abb))), (int(rank), str(abb)))
        for gsis, (rank, abb) in slots.items():
            for sid in by_gsis.get(gsis, ()):
                acc[sid]["depth_slot"] = f"{abb}{rank}"

    table = {
        sid: UsageContext(
            target_share=row.get("target_share"),                 # type: ignore[arg-type]
            air_yards_share=row.get("air_yards_share"),           # type: ignore[arg-type]
            route_participation=row.get("route_participation"),   # type: ignore[arg-type]
            snap_share=row.get("snap_share"),                     # type: ignore[arg-type]
            depth_slot=row.get("depth_slot"),                     # type: ignore[arg-type]
        )
        for sid, row in acc.items()
    }
    return UsageTable(table, byes, tuple(missing))
