"""Weekly team-defence (D/ST) fantasy points from nflverse play-by-play.

WHY THIS EXISTS. nflverse `player_stats` has no team-defence rows, so every D/ST in sim/ scored 0.
This module is pure: plain iterables of dicts in (polars rows via `.to_dicts()` work), numbers out.
It is NOT wired into any arm, runner or config.

STATUS: UNVERIFIED. The attributions below, and the 14-20 points-allowed tier, are THIS REPO'S
vocabulary. They have not been compared with ESPN's own D/ST scores; that is pitch gate G3
(/mnt/project-files/audible-sim-search/pitch.md v3). Do not rely on the numbers before G3.

COLUMN SOURCE. Every column read here comes from nflverse's play-by-play dictionary,
https://raw.githubusercontent.com/nflverse/nflreadr/main/data-raw/dictionary_pbp.csv
(read 2026-12-18, sha256 prefix 137f3c1ae4794e2a; not re-readable from the lane, no network):

  game_id, season, week, season_type ('REG' or 'POST'), posteam, defteam, home_team, away_team,
  sack, interception, fumble_lost, fumble_recovery_1_team, touchdown, td_team,
  return_touchdown ("Returns may occur on any of: interception, fumble, kickoff, punt, or blocked
  kicks"), safety, punt_blocked, field_goal_result ('made, missed, or blocked'),
  extra_point_result (includes 'blocked'), home_score and away_score ("Total points scored by the
  home/away team", i.e. the game's final score).

ATTRIBUTION PER PLAY (regular season only; nulls count as 0 / absent):
  sack      -> defteam, when sack == 1
  int       -> defteam, when interception == 1
  fum_rec   -> fumble_recovery_1_team, when fumble_lost == 1 and it is set and differs from posteam
  def_td    -> td_team, when touchdown == 1 and return_touchdown == 1 (interception, fumble,
               kickoff, punt and blocked-kick returns; never an offensive TD)
  safe      -> defteam, when safety == 1
  blk_kick  -> defteam, when punt_blocked == 1 or field_goal_result == 'blocked'
               or extra_point_result == 'blocked'
  points_allowed = the opponent's final score (that game's home_score / away_score).
  points_allowed_excluding_return_tds = points_allowed minus 6 for every play in that game with
               return_touchdown == 1 and td_team == the opponent (PAT / 2-pt are NOT removed).

A game whose two final scores are both null (unplayed) yields no team-week rather than a bogus
shutout. A team on bye has no row, hence no key.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["DstLine", "dst_points", "team_week_lines"]

_REG = "REG"
_RETURN_TD_POINTS = 6


@dataclass(frozen=True)
class DstLine:
    sack: int
    int: int
    fum_rec: int
    def_td: int
    safe: int
    blk_kick: int
    points_allowed: int
    points_allowed_excluding_return_tds: int


def _num(v: Any) -> float:
    """Null / NaN / missing -> 0, so a polars null and a pandas NaN both read as 'absent'."""
    if v is None:
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(f) else f


def _team(v: Any) -> str | None:
    if v is None or (isinstance(v, float) and math.isnan(v)) or v == "":
        return None
    return str(v)


def team_week_lines(pbp_rows: Iterable[Mapping[str, Any]]) -> dict[tuple[int, int, str], DstLine]:
    """Fold play rows into one `DstLine` per (season, week, team), regular season only."""
    # game_id -> (season, week, home, away); final scores kept apart, they arrive on every play row
    games: dict[str, tuple[int, int, str, str]] = {}
    scores: dict[str, list[float | None]] = {}
    stats: dict[tuple[str, str], dict[str, int]] = {}
    ret_td_against: dict[tuple[str, str], int] = {}  # (game_id, team) -> return TDs scored BY team

    def bump(game: str, team: str | None, stat: str) -> None:
        if team is None:
            return
        d = stats.setdefault(
            (game, team), dict.fromkeys(("sack", "int", "fum_rec", "def_td", "safe", "blk_kick"), 0)
        )
        d[stat] += 1

    for r in pbp_rows:
        if r.get("season_type") != _REG:
            continue
        gid = str(r["game_id"])
        home, away = _team(r.get("home_team")), _team(r.get("away_team"))
        if home is None or away is None:
            continue
        games.setdefault(gid, (int(r["season"]), int(r["week"]), home, away))
        sc = scores.setdefault(gid, [None, None])
        for i, k in enumerate(("home_score", "away_score")):
            v = r.get(k)
            if sc[i] is None and v is not None and not math.isnan(float(v)):
                sc[i] = float(v)

        pos, dfn = _team(r.get("posteam")), _team(r.get("defteam"))
        if _num(r.get("sack")) == 1:
            bump(gid, dfn, "sack")
        if _num(r.get("interception")) == 1:
            bump(gid, dfn, "int")
        rec = _team(r.get("fumble_recovery_1_team"))
        if _num(r.get("fumble_lost")) == 1 and rec is not None and rec != pos:
            bump(gid, rec, "fum_rec")
        if _num(r.get("return_touchdown")) == 1:
            tdt = _team(r.get("td_team"))
            if tdt is not None:
                ret_td_against[(gid, tdt)] = ret_td_against.get((gid, tdt), 0) + 1
                if _num(r.get("touchdown")) == 1:
                    bump(gid, tdt, "def_td")
        if _num(r.get("safety")) == 1:
            bump(gid, dfn, "safe")
        if (
            _num(r.get("punt_blocked")) == 1
            or r.get("field_goal_result") == "blocked"
            or r.get("extra_point_result") == "blocked"
        ):
            bump(gid, dfn, "blk_kick")

    out: dict[tuple[int, int, str], DstLine] = {}
    for gid, (season, week, home, away) in games.items():
        hs, as_ = scores[gid]
        if hs is None and as_ is None:
            continue
        final = {home: int(hs or 0), away: int(as_ or 0)}
        for team, opp in ((home, away), (away, home)):
            s = stats.get((gid, team), {})
            allowed = final[opp]
            out[(season, week, team)] = DstLine(
                sack=s.get("sack", 0),
                int=s.get("int", 0),
                fum_rec=s.get("fum_rec", 0),
                def_td=s.get("def_td", 0),
                safe=s.get("safe", 0),
                blk_kick=s.get("blk_kick", 0),
                points_allowed=allowed,
                points_allowed_excluding_return_tds=allowed
                - _RETURN_TD_POINTS * ret_td_against.get((gid, opp), 0),
            )
    return out


_COUNT_KEYS = ("sack", "int", "fum_rec", "def_td", "safe", "blk_kick")


def _tier_key(pa: int, extended: bool) -> str | None:
    """Scoring-table key for a points-allowed value; None for 21-27 (the tier nobody pays)."""
    if pa <= 0:
        return "pts_allow_0"
    if pa <= 6:
        return "pts_allow_1_6"
    if pa <= 13:
        return "pts_allow_7_13"
    if pa <= 20:
        return "pts_allow_14_20"
    if pa <= 27:
        return None
    if pa <= 34:
        return "pts_allow_28_34"
    if not extended:
        return "pts_allow_35p"
    return "pts_allow_35_45" if pa <= 45 else "pts_allow_46p"


def dst_points(
    line: DstLine, scoring: Mapping[str, float], *, exclude_return_tds: bool = False
) -> float:
    """Apply a league's `[scoring]` D/ST keys to one team-week. Missing non-tier keys score 0."""
    if not any(k.startswith("pts_allow_") for k in scoring):
        raise ValueError(
            "scoring table has no pts_allow_* key; refusing to score D/ST as if it paid 0"
        )
    has_mid, has_top = "pts_allow_35_45" in scoring, "pts_allow_46p" in scoring
    if has_mid != has_top:
        raise ValueError("pts_allow_35_45 and pts_allow_46p must both be present or both absent")
    pa = line.points_allowed_excluding_return_tds if exclude_return_tds else line.points_allowed
    total = sum(float(scoring.get(k, 0)) * getattr(line, k) for k in _COUNT_KEYS)
    tier = _tier_key(pa, has_mid)
    if tier is not None:
        total += float(scoring.get(tier, 0))
    return total
