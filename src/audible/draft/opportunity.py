"""League-correct opportunity xFP (Addendum 01, 1).

xFP = Σ(modeled expected components → scoring engine) + Σ(carried elements ← consensus)

The modeled part is what a player's prior-season *usage* should have produced under the
league's exact rules; the carried part (big-play bonuses, fumbles) is inherited from the
consensus projection because ffopportunity can't derive it. Both are surfaced separately.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from ..crosswalk import clean_id
from ..scoring.engine import score_stat_line
from .coverage import CARRIED_KEYS, MODELED_COMPONENTS

log = logging.getLogger("audible.draft.opportunity")


@dataclass(frozen=True, slots=True)
class OpportunityXfp:
    gsis_id: str
    games: int
    components: dict[str, float]  # season-aggregated expected stats, mapped to our keys


def season_opportunity(seasons: list[int]) -> dict[str, OpportunityXfp]:
    """Aggregate ff_opportunity weekly -> season expected components, keyed by gsis_id.

    A frame missing any of `MODELED_COMPONENTS` gives NO view at all ({}) and one warning that
    names the columns. The modeled set is the audited one (see `coverage`); summing the rest
    would score the absent column as zero for everyone, and a renamed upstream column would
    turn every buy flag into a sell flag with nothing said.
    """
    import polars as pl

    from ..adapters.nflverse import opportunity_frame

    df = opportunity_frame(seasons)
    missing = [c for c in MODELED_COMPONENTS if c not in df.columns]
    if missing:
        log.warning(
            "ff_opportunity frame has no %s column(s): no opportunity view is built "
            "(a missing component would be scored as zero for every player)",
            ", ".join(missing),
        )
        return {}
    comp_cols = list(MODELED_COMPONENTS)
    # Keyed on the trimmed id, and BEFORE the sum: a row written " 00-0033873" and one written
    # "00-0033873" are one player's two games, not two players.
    df = df.with_columns(pl.col("player_id").cast(pl.String).str.strip_chars().alias("player_id"))
    agg = df.group_by("player_id").agg(
        *[pl.col(c).sum().alias(c) for c in comp_cols],
        pl.len().alias("games"),
    )

    out: dict[str, OpportunityXfp] = {}
    for row in agg.iter_rows(named=True):
        gsis = clean_id(row.get("player_id"))
        if gsis is None:
            continue
        components = {MODELED_COMPONENTS[c]: float(row[c] or 0.0) for c in comp_cols}
        out[gsis] = OpportunityXfp(gsis, int(row["games"]), components)
    return out


def modeled_xfp(opp: OpportunityXfp, scoring: Mapping[str, float]) -> float:
    """Score the season expected components by the league's rules (modeled tail only)."""
    return score_stat_line(opp.components, scoring)


def carried_value(consensus_stats: Mapping[str, float], scoring: Mapping[str, float]) -> float:
    """The carried tail, inherited additively from the consensus projection."""
    return sum(scoring.get(k, 0.0) * consensus_stats.get(k, 0.0) for k in CARRIED_KEYS)
