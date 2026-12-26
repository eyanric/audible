"""Trajectory + situation-change signals (Addendum 01, 3).

Season aggregates hide the two things that move draft value, so we compute both from
data (flag-don't-fake for non-derivable shifts, which are left to the AI layer later):

  * vacated target/carry share -- prior-season usage of teammates who left the team;
    the strongest fully-computable preseason breakout signal (opportunity flows to whoever
    remains).
  * opportunity trajectory -- last-N-game usage vs the season average; a back-half riser's
    true baseline is the later number.

All adjustments are bounded and surfaced; nothing here silently swings a projection.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from ..crosswalk import clean_id

log = logging.getLogger("audible.draft.signals")


@dataclass(frozen=True, slots=True)
class VacatedShares:
    target: float
    carry: float


@dataclass(frozen=True, slots=True)
class TrajInfo:
    factor: float  # bounded recent/season ratio applied to modeled xFP
    recent_mean: float
    season_mean: float


def _regular_season(ps: Any, where: str) -> Any:
    """The regular-season rows of a weekly player_stats frame.

    Playoff games are a different sample: a rested starter or a blowout game script in
    January is not a fall in role, and a team that played three more games is not a team with
    more plays to share. A frame without a ``season_type`` column cannot be told apart and is
    used whole. A frame WITH the column and no ``REG`` row has nothing to read: one warning
    says so, and the result is empty.
    """
    import polars as pl

    if "season_type" not in ps.columns:
        return ps
    reg = ps.filter(pl.col("season_type").cast(pl.String).str.strip_chars() == "REG")
    if reg.height == 0:
        log.warning(
            "%s: the player_stats frame has a season_type column and no REG row, so there "
            "is no regular-season usage to read", where,
        )
    return reg


def _roster_teams(season: int) -> tuple[dict[str, str], set[str]]:
    """``(gsis_id -> team, gsis ids with no single team)`` from the season's roster file.

    A player listed more than once is on his LATEST row's team: the row with the highest
    ``week`` when the file has that column. Two teams in that latest week -- or two teams and
    no week column to choose by -- is no team: he is in the second set, and is neither given
    one of the two by the order of the rows nor counted as gone. A player whose latest row
    has no team is in neither: he is not on a team.
    """
    from ..adapters.nflverse import rosters_frame

    df = rosters_frame([season])
    has_week = "week" in df.columns
    latest: dict[str, tuple[int, set[str | None]]] = {}
    for row in df.select(["gsis_id", "team"] + (["week"] if has_week else [])).iter_rows(
        named=True
    ):
        gsis = clean_id(row["gsis_id"])
        if gsis is None:
            continue
        week = row["week"] if has_week and row["week"] is not None else -1
        team = clean_id(row["team"])
        seen = latest.get(gsis)
        if seen is None or week > seen[0]:
            latest[gsis] = (int(week), {team})
        elif week == seen[0]:
            seen[1].add(team)
    teams: dict[str, str] = {}
    ambiguous: set[str] = set()
    for gsis, (_, names) in latest.items():
        real = {t for t in names if t is not None}
        if len(real) > 1:
            ambiguous.add(gsis)
        elif real:
            teams[gsis] = next(iter(real))
    return teams, ambiguous


def current_team_by_gsis(season: int) -> dict[str, str]:
    """gsis_id -> current-season team (for situation-change and vacated-share lookup).

    A player with no single team (see `_roster_teams`) is left out.
    """
    return _roster_teams(season)[0]


def team_vacated_shares(prev_season: int, cur_season: int) -> dict[str, VacatedShares]:
    """Per team: prior-season target/carry share of players no longer on the team.

    A player whose current team the roster file cannot say (two teams in his latest week) is
    left out of the sums: neither gone nor staying. Team totals still count his plays.
    Regular-season plays only, in the totals and in the shares (see `_regular_season`).
    """
    import polars as pl

    from ..adapters.nflverse import player_stats_frame

    ps = _regular_season(player_stats_frame([prev_season]), "team_vacated_shares").with_columns(
        pl.col("player_id").cast(pl.String).str.strip_chars().alias("player_id")
    )
    player_team = ps.group_by(["player_id", "team"]).agg(
        pl.col("targets").fill_null(0).sum().alias("targets"),
        pl.col("carries").fill_null(0).sum().alias("carries"),
    )
    team_tot = player_team.group_by("team").agg(
        pl.col("targets").sum().alias("team_targets"),
        pl.col("carries").sum().alias("team_carries"),
    )
    player_team = player_team.join(team_tot, on="team").with_columns(
        tshare=pl.col("targets") / pl.col("team_targets").clip(lower_bound=1),
        cshare=pl.col("carries") / pl.col("team_carries").clip(lower_bound=1),
    )

    teams, ambiguous = _roster_teams(cur_season)
    cur = pl.DataFrame(
        {"player_id": list(teams), "cur_team": list(teams.values())},
        schema={"player_id": pl.String, "cur_team": pl.String},
    )
    joined = (
        player_team.filter(~pl.col("player_id").is_in(sorted(ambiguous)))
        .join(cur, on="player_id", how="left")
        .with_columns((pl.col("cur_team") != pl.col("team")).fill_null(True).alias("departed"))
    )
    vac = (
        joined.filter(pl.col("departed"))
        .group_by("team")
        .agg(pl.col("tshare").sum().alias("vac_t"), pl.col("cshare").sum().alias("vac_c"))
    )

    out: dict[str, VacatedShares] = {}
    for row in vac.iter_rows(named=True):
        out[str(row["team"])] = VacatedShares(
            float(row["vac_t"] or 0.0), float(row["vac_c"] or 0.0)
        )
    return out


def trajectory_factors(
    season: int, recent_games: int = 6, bound: float = 0.20
) -> dict[str, TrajInfo]:
    """gsis_id -> bounded recent/season usage ratio (targets+carries) and the raw means.

    Regular-season games only (see `_regular_season`).
    """
    import polars as pl

    from ..adapters.nflverse import player_stats_frame

    ps = _regular_season(player_stats_frame([season]), "trajectory_factors").with_columns(
        (pl.col("targets").fill_null(0) + pl.col("carries").fill_null(0)).alias("opp"),
        pl.col("player_id").cast(pl.String).str.strip_chars().alias("player_id"),
    )
    grouped = ps.group_by("player_id").agg(
        pl.col("opp").mean().alias("season_mean"),
        pl.col("opp").sort_by("week").tail(recent_games).mean().alias("recent_mean"),
    )

    lo, hi = 1.0 - bound, 1.0 + bound
    out: dict[str, TrajInfo] = {}
    for row in grouped.iter_rows(named=True):
        gsis = clean_id(row.get("player_id"))
        if gsis is None:
            continue
        season_mean = float(row["season_mean"] or 0.0)
        recent_mean = float(row["recent_mean"] or 0.0)
        factor = 1.0 if season_mean <= 0 else min(hi, max(lo, recent_mean / season_mean))
        out[gsis] = TrajInfo(factor, recent_mean, season_mean)
    return out
