# pyright: strict
"""The inputs of one waiver pass for one league: which week counts, who is ahead of Eric in
the waiver order, what each add is worth with the news, and one frozen bundle the chain builder
and the card callback both read.

Pitch ``docs/pitches/waiver-claims.md`` (job 4a). Everything here is a pure parser or a
function over plain values, except :func:`gather`, which reads through an injected adapter and
two injected callables (news, depth chart), so tests never touch the network.

Order inside :func:`gather` matters: every add's role factor is computed against the projection
history AS LOADED, and only then are this pass's readings recorded. A reading made now must not
count as "before" a piece of news that is already out.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

from ..adapters.espn import (
    LINEUP_SLOT_TO_NAME,
    POSITION_ID_TO_BUCKET,
    WRITABLE_PLAYOFF_TIERS,
    FreeAgent,
    FreeAgentPool,
    Headline,
    LeagueWeek,
    PoolStatus,
    RosterEntry,
    Transaction,
    WaiverTeam,
    parse_matchup_periods,
    parse_pool_statuses,
    parse_waiver_teams,
    week_projection,
)
from ..config.schema import LeagueConfig
from .chain import ChainPlan, Factor, TeamAhead, build_chain, drop_score, droppable_players, score
from .lineup import LineupResult, solve_lineup
from .news_factor import (
    OUT_STATUSES,
    ROLE_FACTOR,
    DepthRow,
    RoleFactor,
    Teammate,
    depth_ahead,
    role_factor,
)
from .projection_history import ProjectionHistory, Reading
from .run import LAST_SCORING_PERIOD
from .waivers import MIN_WAIVER_GAIN, STATUS_WAIVERS, add_candidates, hundredths

DAY_MS = 24 * 60 * 60 * 1000
ACTIVE_DAYS = 14
# A rostered player who does not count as a startable body at his position.
UNAVAILABLE_STATUSES = frozenset({"OUT", "DOUBTFUL", "INJURY_RESERVE", "SUSPENSION"})
# News reads per pass (teammates that are out first, then the best adds): a polite ceiling on a
# cookie-less public endpoint, not a measured limit.
NEWS_CAP = 30

# ESPN defaultPositionId -> the lineup slot id that exact position starts in (QB 0, RB 2, WR 4,
# TE 6, D/ST 16, K 17), read off the adapter's own slot map so there is one table.
_SLOT_OF_NAME = {name: slot for slot, name in LINEUP_SLOT_TO_NAME.items()}
SLOT_OF_POSITION: dict[int, int] = {
    pid: _SLOT_OF_NAME[bucket]
    for pid, bucket in POSITION_ID_TO_BUCKET.items()
    if bucket in _SLOT_OF_NAME
}


# --- which week, which weeks count --------------------------------------------------------


def claim_week(
    league_week: LeagueWeek, kickoffs_of_week: Mapping[int, int | None], now_ms: int
) -> int | None:
    """The scoring period waivers are for, or None when there is none to claim for.

    None for a scoring period after ``LAST_SCORING_PERIOD`` (the season is over: fantasy does
    not score that week), and while ESPN has not rolled the week: ``kickoffs_of_week`` are the
    NFL kickoffs of ``league_week.scoring_period``, and once any has passed that week is under
    way (ESPN keeps reporting it until it rolls), so a claim now would be for a week already
    being played and the service tries again next pass.
    """
    if league_week.scoring_period > LAST_SCORING_PERIOD:
        return None
    if any(k is not None and k <= now_ms for k in kickoffs_of_week.values()):
        return None
    return league_week.scoring_period


def is_writable_tier(tier: str | None) -> bool:
    """Only a matchup that still plays for the title takes a claim; a missing matchup (None) or
    a consolation tier is read-only."""
    return tier in WRITABLE_PLAYOFF_TIERS


def counted_weeks(
    payload_settings: Mapping[str, Any] | None,
    league_week: LeagueWeek,
    team_id: int,
    week: int,
) -> tuple[tuple[int, ...], str | None]:
    """``(weeks, tier)``: the scoring periods a claim is valued over, and Eric's matchup tier in
    the matchup period containing *week* (None when he has no matchup there).

    A tier that is not writable gives ``(week,)`` and the caller posts no card. Otherwise the
    weeks are *week* plus every later scoring period below 18 whose matchup period gives
    Eric's team a schedule item with a writable tier. When ESPN's period map is missing or does
    not name *week*, only *week* counts (this season's answer is ``(17,)`` either way).
    ``payload_settings`` is the league payload's ``settings``: a fallback source for the map
    when ``league_week`` carries none (an older parse).
    """
    mapping = league_week.matchup_periods or parse_matchup_periods(payload_settings or {})
    period = _matchup_period_of(mapping, week)
    if period is None and week == league_week.scoring_period:
        period = league_week.matchup_period  # the week ESPN is on is in the current period
    tier = league_week.matchup_tier_in(team_id, period) if period is not None else None
    if not is_writable_tier(tier):
        return (week,), tier
    later = [
        p
        for matchup_period, scoring in sorted(mapping.items())
        if is_writable_tier(league_week.matchup_tier_in(team_id, matchup_period))
        for p in scoring
        if week < p <= LAST_SCORING_PERIOD
    ]
    return (week, *sorted(set(later))), tier


def _matchup_period_of(mapping: Mapping[int, tuple[int, ...]], scoring_period: int) -> int | None:
    for period, scoring in sorted(mapping.items()):
        if scoring_period in scoring:
            return period
    return None


# --- the teams ahead of Eric ----------------------------------------------------------------


def holes_of(roster: Sequence[RosterEntry], slot_counts: Mapping[int, int]) -> frozenset[int]:
    """Positions where the team has fewer startable players than the league's starting slots
    of that EXACT position (flex slots are ignored).

    Startable: a projection above 0 this week and an injury status not in
    ``UNAVAILABLE_STATUSES``. Position ids: 1 QB, 2 RB, 3 WR, 4 TE, 5 K, 16 D/ST.
    """
    holes: set[int] = set()
    for position_id, slot in SLOT_OF_POSITION.items():
        needed = slot_counts.get(slot, 0)
        if needed <= 0:
            continue
        have = sum(
            1
            for e in roster
            if e.position_id == position_id
            and e.projection is not None
            and e.projection > 0
            and e.injury_status not in UNAVAILABLE_STATUSES
        )
        if have < needed:
            holes.add(position_id)
    return frozenset(holes)


def active_of(transactions: Sequence[Transaction], team_id: int, now_ms: int) -> bool:
    """Has *team_id* had an EXECUTED waiver or free-agent add processed in the last 14 days?"""
    since = now_ms - ACTIVE_DAYS * DAY_MS
    for tx in transactions:
        if tx.team_id != team_id or tx.status != "EXECUTED" or tx.execution_type == "CANCEL":
            continue
        if tx.type not in ("WAIVER", "FREEAGENT"):
            continue
        if tx.process_ms is None or not since <= tx.process_ms <= now_ms:
            continue
        if any(item.type == "ADD" for item in tx.items):
            return True
    return False


def teams_ahead(
    waiver_teams: Sequence[WaiverTeam],
    my_team: int,
    rosters: Mapping[int, Sequence[RosterEntry]],
    transactions: Sequence[Transaction],
    slot_counts: Mapping[int, int],
    *,
    now_ms: int,
) -> tuple[TeamAhead, ...]:
    """The teams that claim before *my_team*, by team id, with their holes and activity.

    A team is ahead when its waiver rank is lower than Eric's. A rank that is None on either
    side proves nothing, so every other team counts as ahead (the pessimistic answer). A team
    with no roster in *rosters* has no known holes.
    """
    mine = next((t.waiver_rank for t in waiver_teams if t.team_id == my_team), None)
    out: list[TeamAhead] = []
    for team in sorted(waiver_teams, key=lambda t: t.team_id):
        if team.team_id == my_team:
            continue
        if mine is not None and team.waiver_rank is not None and team.waiver_rank >= mine:
            continue
        out.append(
            TeamAhead(
                team_id=team.team_id,
                holes=holes_of(rosters[team.team_id], slot_counts)
                if team.team_id in rosters
                else frozenset(),
                active=active_of(transactions, team.team_id, now_ms),
            )
        )
    return tuple(out)


# --- the bundle -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChainInputs:
    """Everything one league pass read, frozen, so the card callback can re-point the drop with
    no network call. The first block is exactly ``build_chain``'s arguments; the rest is for the
    card and the log and never reaches ``build_chain``."""

    roster: tuple[RosterEntry, ...]
    result: LineupResult
    free_agents: tuple[FreeAgent, ...]
    kickoffs: Mapping[int, int | None]
    now_ms: int
    weeks: tuple[int, ...]
    teams_ahead: tuple[TeamAhead, ...]
    factors: Mapping[int, Factor]
    # --- not build_chain's
    league: str
    week: int
    tier: str | None
    team_id: int
    headlines: Mapping[int, Headline]  # by add id
    role_reasons: Mapping[int, str]  # by add id: why the factor is what it is (1.0 included)
    built_ms: int
    # ids already used by claims filed this week (build_chain's own ``excluded``)
    excluded: frozenset[int] = field(default_factory=frozenset[int])
    # pro teams whose game this week has no time yet (build_chain's own): the dropdown re-pick and
    # the filing rebuild must leave them out as the first card did
    unknown_kickoffs: frozenset[int] = field(default_factory=frozenset[int])

    def build(self, drop_id: int | None = None, *, depth_rule: bool = True) -> ChainPlan:
        """The chain for this league, optionally with Eric's dropdown pick as the drop.
        *depth_rule* is ``build_chain``'s: only the filing step turns it off."""
        return build_chain(
            roster=self.roster,
            result=self.result,
            free_agents=self.free_agents,
            kickoffs=self.kickoffs,
            now_ms=self.now_ms,
            weeks=self.weeks,
            teams_ahead=self.teams_ahead,
            factors=self.factors,
            drop_id=drop_id,
            excluded=self.excluded,
            depth_rule=depth_rule,
            unknown_kickoffs=self.unknown_kickoffs,
        )


class WaiverReads(Protocol):
    """The reads :func:`gather` makes; ``EspnAdapter`` satisfies it, and so does a test fake."""

    def get_roster(
        self, config: LeagueConfig, team_id: int, week: int, weeks: Sequence[int] = ()
    ) -> list[RosterEntry]: ...

    def get_all_rosters(self, config: LeagueConfig, week: int) -> dict[int, list[RosterEntry]]: ...

    def get_free_agents(
        self, config: LeagueConfig, week: int, weeks: Sequence[int] = ()
    ) -> FreeAgentPool: ...

    def get_player_pool(self, config: LeagueConfig) -> list[dict[str, Any]]: ...

    def get_transactions(self, config: LeagueConfig, period: int) -> tuple[Transaction, ...]: ...


NewsFetch = Callable[[int], Headline | None]
DepthLoad = Callable[[int], tuple[Sequence[DepthRow], Sequence[Mapping[str, Any]]]]


def _roster_projections(e: RosterEntry, week: int) -> dict[int, float]:
    if e.projections:
        return dict(e.projections)
    return {week: e.projection} if e.projection is not None else {}


def _add_projections(fa: FreeAgent, week: int) -> dict[int, float]:
    return dict(fa.projections) if fa.projections else {week: fa.projection}


def _candidates(
    free_agents: Sequence[FreeAgent],
    roster: Sequence[RosterEntry],
    result: LineupResult,
    kickoffs: Mapping[int, int | None],
    now_ms: int,
    weeks: Sequence[int],
    excluded: frozenset[int],
    unknown_kickoffs: frozenset[int],
) -> list[FreeAgent]:
    """The WAIVERS adds the chain could still use, best raw score first.

    The chain's own filters: a waiver add the lineup guard allows, with a projection in every
    counted week, whose position has a droppable and gains at least ``MIN_WAIVER_GAIN`` over
    the lowest one even with the role factor at its best (the factor only ever raises a score).
    """
    this_week = weeks[0]
    lowest: dict[int, int] = {}
    for e in droppable_players(roster, result, kickoffs, excluded, unknown_kickoffs):
        value = drop_score(_roster_projections(e, this_week), weeks)
        if value is not None and (e.position_id not in lowest or value < lowest[e.position_id]):
            lowest[e.position_id] = value
    out: list[tuple[int, FreeAgent]] = []
    for fa in add_candidates(free_agents, kickoffs, now_ms, excluded, unknown_kickoffs):
        if fa.status != STATUS_WAIVERS or fa.position_id not in lowest:
            continue
        base = score(_add_projections(fa, this_week), weeks)
        if base is None:
            continue
        best = score(_add_projections(fa, this_week), weeks, ROLE_FACTOR)
        if best is None or best - lowest[fa.position_id] < MIN_WAIVER_GAIN:
            continue
        out.append((base, fa))
    out.sort(key=lambda r: (-r[0], r[1].player_id))
    return [fa for _, fa in out]


def _player_id(item: Mapping[str, Any]) -> int:
    """The id ``parse_pool_statuses`` gives the item: ``player.id``, else the item's own."""
    player = cast("Mapping[str, Any]", item["player"])
    value = player.get("id", item.get("id"))
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _reading(hundredths_: int | None, week: int, now_ms: int, status: str | None) -> Reading:
    return Reading(read_ms=now_ms, week=week, hundredths=hundredths_, status=status)


def gather(
    *,
    adapter: WaiverReads,
    config: LeagueConfig,
    league_week: LeagueWeek,
    team_id: int,
    week: int,
    weeks: Sequence[int],
    tier: str | None,
    kickoffs: Mapping[int, int | None],
    now_ms: int,
    news: NewsFetch,
    depth: DepthLoad,
    history: ProjectionHistory,
    excluded: frozenset[int] = frozenset(),
    unknown_kickoffs: frozenset[int] = frozenset(),
) -> ChainInputs:
    """Read everything one league pass needs and bundle it.

    *weeks* come from :func:`counted_weeks` (``weeks[0] == week``). *news* is one headline read
    per player id; *depth* is ``season -> (depth rows, id rows)``. A failure of either never
    escapes: the factor is 1.0 and the reason says why. *history* is read first and then
    written (this pass's readings, then a prune); saving it is the caller's job.
    *unknown_kickoffs* are the pro teams whose game this week has no time yet.
    """
    if not weeks or weeks[0] != week:
        raise ValueError("weeks must start with this week")
    roster = tuple(adapter.get_roster(config, team_id, week, weeks))
    result = solve_lineup(
        roster, league_week.starting_slot_counts, week, now_ms, kickoffs, unknown_kickoffs
    )
    pool = adapter.get_free_agents(config, week, weeks)
    rosters = adapter.get_all_rosters(config, week)
    raw_pool = adapter.get_player_pool(config)
    statuses: dict[int, PoolStatus] = {s.player_id: s for s in parse_pool_statuses(raw_pool)}
    players_by_id: dict[int, Mapping[str, Any]] = {}
    for item in raw_pool:
        player = item.get("player")
        if isinstance(player, dict):
            players_by_id[_player_id(item)] = cast("Mapping[str, Any]", player)
    transactions: list[Transaction] = []
    for period in (week, week - 1, week - 2):
        if period >= 1:
            transactions.extend(adapter.get_transactions(config, period))
    ahead_teams = teams_ahead(
        parse_waiver_teams({"teams": list(league_week.teams)}),
        team_id,
        rosters,
        transactions,
        league_week.starting_slot_counts,
        now_ms=now_ms,
    )

    candidates = _candidates(
        pool.agents, roster, result, kickoffs, now_ms, weeks, excluded, unknown_kickoffs
    )

    # depth chart: one load; a failure is "no depth data" for every add, with the cause
    depth_rows: Sequence[DepthRow] = ()
    id_rows: Sequence[Mapping[str, Any]] = ()
    depth_error: str | None = None
    try:
        depth_rows, id_rows = depth(config.season)
    except Exception as exc:
        depth_error = f"no depth data ({type(exc).__name__})"

    # nflverse's depth rows keep a cut or traded player on his old team, so a player ahead of the
    # add counts only when ESPN's own pool gives him the add's pro team. A player the pool does
    # not know, one on another team, and one with none (a free agent, proTeamId 0) are left out
    # here, before any news is read for him.
    ahead_of: dict[int, tuple[int, ...]] = {}
    if depth_error is None:
        for fa in candidates:
            ahead_of[fa.player_id] = tuple(
                tid
                for tid in depth_ahead(depth_rows, id_rows, fa.player_id, fa.position_id)
                if (mate := statuses.get(tid)) is not None
                and mate.pro_team_id > 0
                and mate.pro_team_id == fa.pro_team_id
            )

    # News budget: an OUT teammate's news time scores, so those go first; the add headlines
    # (card only) take what is left, best add first. Each player is read once.
    budget = NEWS_CAP
    news_by_player: dict[int, Headline | None] = {}
    news_failed: set[int] = set()

    def read_news(player_id: int) -> None:
        nonlocal budget
        if player_id < 0:
            return  # a team defense (negative id) has no player news; no request, no budget
        if player_id in news_by_player or player_id in news_failed or budget <= 0:
            return
        budget -= 1
        try:
            news_by_player[player_id] = news(player_id)
        except Exception:
            news_failed.add(player_id)

    teammate_ids = sorted({t for ahead in ahead_of.values() for t in ahead})
    for tid in teammate_ids:
        status = statuses.get(tid)
        if status is not None and status.injury_status in OUT_STATUSES:
            read_news(tid)
    for fa in candidates:
        read_news(fa.player_id)

    teammates: dict[int, Teammate] = {}
    for tid in teammate_ids:
        status = statuses.get(tid)
        if status is None:
            continue
        headline = news_by_player.get(tid)
        teammates[tid] = Teammate(
            tid, status.name, status.injury_status,
            headline.published_ms if headline is not None else None,
        )

    # the role factors, against the history as loaded: nothing is recorded yet
    factors: dict[int, Factor] = {}
    reasons: dict[int, str] = {}
    for fa in candidates:
        if depth_error is not None:
            reasons[fa.player_id] = depth_error
            continue
        ahead = ahead_of[fa.player_id]
        failed = next((t for t in ahead if t in news_failed), None)
        if failed is not None:
            mate = teammates.get(failed)
            reasons[fa.player_id] = (
                f"news unavailable for {mate.name}" if mate is not None else "news unavailable"
            )
            continue
        rf: RoleFactor = role_factor(
            league=config.key,
            week=week,
            add_id=fa.player_id,
            add_name=fa.name,
            add_hundredths=hundredths(fa.projection),
            ahead=ahead,
            teammates=teammates,
            history=history,
        )
        reasons[fa.player_id] = rf.reason
        if rf.factor > 1.0:
            factors[fa.player_id] = Factor(multiplier=rf.factor, reason=rf.reason)

    # only now record what this pass read, for every counted week, then prune
    for fa in candidates:
        projections = _add_projections(fa, week)
        for w in weeks:
            value = projections.get(w)
            history.record(
                config.key,
                fa.player_id,
                _reading(hundredths(value) if value is not None else None, w, now_ms,
                         fa.injury_status),
            )
    for tid in teammate_ids:
        status = statuses.get(tid)
        if status is None:
            continue
        player = players_by_id.get(tid)
        for w in weeks:
            value = week_projection(player, config.season, w) if player is not None else None
            history.record(
                config.key,
                tid,
                _reading(hundredths(value) if value is not None else None, w, now_ms,
                         status.injury_status),
            )
    history.prune(now_ms)

    headlines = {
        fa.player_id: found
        for fa in candidates
        if (found := news_by_player.get(fa.player_id)) is not None
    }
    return ChainInputs(
        roster=roster,
        result=result,
        free_agents=tuple(pool.agents),
        kickoffs=dict(kickoffs),
        now_ms=now_ms,
        weeks=tuple(weeks),
        teams_ahead=ahead_teams,
        factors=factors,
        league=config.key,
        week=week,
        tier=tier,
        team_id=team_id,
        headlines=headlines,
        role_reasons=reasons,
        built_ms=now_ms,
        excluded=excluded,
        unknown_kickoffs=unknown_kickoffs,
    )
