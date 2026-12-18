"""Offline fakes for the autopilot tests: ESPN's shapes behind httpx.MockTransport.

Every request the code under test makes goes through one of three transports (ESPN, the
cookie-less news API, the notify relay). A request the fakes do not expect is recorded in
``Net.unexpected`` and answered 599; tests assert it stays empty, so a stray call (or one to
the real network) fails the test instead of passing silently.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from audible.adapters.espn import NEWS_LIMIT, RosterEntry
from audible.autopilot.lineup import LineupResult, solve_lineup

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "autopilot"

# Sunday, week 16. The fixture schedule kicks every team off at 17:00Z, 60 minutes later.
NOW = datetime(2026, 12, 27, 16, 0, tzinfo=UTC)
NOW_MS = int(NOW.timestamp() * 1000)
KICKOFF_MS = NOW_MS + 60 * 60_000
WEEK = 16

SWID_A = "{FIXTURE-SWID-AAAAAAAA-0000-0000-0000-000000000001}"
SWID_B = "{FIXTURE-SWID-CCCCCCCC-0000-0000-0000-000000000003}"
S2_A = "fixture-s2-cookie-AAAA-not-a-real-value"
S2_B = "fixture-s2-cookie-CCCC-not-a-real-value"
RELAY_URL = "https://relay.invalid/audible"

SLOTS = {0: 1, 2: 2, 4: 2, 6: 1, 16: 1, 17: 1, 23: 1}  # the 9-slot shape


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def minutes(n: int) -> int:
    """NOW plus *n* minutes, in epoch ms."""
    return NOW_MS + n * 60_000


# --- solver-level helpers ------------------------------------------------------------------

ELIGIBLE = {
    "QB": (0, 20), "RB": (2, 23, 20), "WR": (4, 23, 20), "TE": (6, 23, 20),
    "DST": (16, 20), "K": (17, 20),
}


def player(
    pid: int, pos: str, slot: int, *, status: str | None = "ACTIVE", proj: float | None = 10.0,
    team: int | None = None, locked: bool = False, name: str | None = None,
) -> RosterEntry:
    return RosterEntry(
        player_id=pid, name=name or f"P{pid}", slot=slot, locked=locked,
        eligible_slots=ELIGIBLE[pos], pro_team_id=team if team is not None else pid,
        injury_status=status, position_id=0, projection=proj,
    )


def base_roster() -> list[RosterEntry]:
    """The fixture roster as records. Pro team = player id, so kickoffs are per player."""
    return [
        player(101, "QB", 0, proj=20), player(102, "QB", 20, proj=15),
        player(201, "RB", 2, proj=14), player(202, "RB", 2, proj=12),
        player(203, "RB", 20, proj=9), player(204, "RB", 20, proj=5),
        player(301, "WR", 4, proj=15), player(302, "WR", 4, proj=11),
        player(303, "WR", 23, proj=10), player(304, "WR", 20, proj=6),
        player(401, "TE", 6, proj=9), player(402, "TE", 20, proj=4),
        player(501, "DST", 16, status=None, proj=7), player(601, "K", 17, proj=8),
        RosterEntry(701, "P701", 21, False, (4, 23, 20, 21), 701, "INJURY_RESERVE", 0, 20.0),
    ]


def replace(roster: list[RosterEntry], pid: int, **changes: Any) -> list[RosterEntry]:
    if "proj" in changes:
        changes["projection"] = changes.pop("proj")
    out: list[RosterEntry] = []
    for e in roster:
        if e.player_id == pid:
            e = dataclasses.replace(e, **changes)
        out.append(e)
    return out


def kickoffs_for(roster: list[RosterEntry], **by_team: int | None) -> dict[int, int | None]:
    """Everyone kicks off at KICKOFF_MS; ``t<id>=ms`` (or None for a bye) overrides a team."""
    table: dict[int, int | None] = {e.pro_team_id: KICKOFF_MS for e in roster}
    for key, value in by_team.items():
        table[int(key[1:])] = value
    return table


def solve(
    roster: list[RosterEntry], kickoffs: dict[int, int | None] | None = None,
    slots: dict[int, int] | None = None,
) -> LineupResult:
    table = kickoffs if kickoffs is not None else kickoffs_for(roster)
    return solve_lineup(roster, slots or SLOTS, WEEK, NOW_MS, table)


# --- run-level fakes -----------------------------------------------------------------------


def _entries(payload: dict[str, Any], team_id: int) -> list[dict[str, Any]]:
    team = next(t for t in payload["teams"] if t["id"] == team_id)
    return team["roster"]["entries"]


def _default_free_agents() -> list[dict[str, Any]]:
    return load("free_agents.json")["players"]


@dataclass
class FakeLeague:
    league_id: str
    swid: str
    team_id: int
    week: dict[str, Any]
    roster: dict[str, Any]
    write_mode: str = "apply"  # apply | ignore | html | status409 | raise
    reject: str | None = None  # None | "league" (401 on league reads) | "all"
    roster_status: int = 200  # status of mRoster reads
    reads: int = 0
    # waivers: the kona_player_info answer, and how a WAIVER claim POST is answered
    free_agents: list[dict[str, Any]] = field(default_factory=_default_free_agents)
    claim_mode: str = "apply"  # apply | html | status409 | noid | raise

    def entry(self, pid: int) -> dict[str, Any]:
        return next(e for e in _entries(self.roster, self.team_id) if e["playerId"] == pid)

    def edit(
        self, pid: int, *, status: Any = ..., proj: Any = ..., slot: Any = ..., locked: Any = ...,
    ) -> FakeLeague:
        """Change one rostered player. An argument left as ``...`` is not touched."""
        e = self.entry(pid)
        if slot is not ...:
            e["lineupSlotId"] = slot
        if locked is not ...:
            e["playerPoolEntry"]["lineupLocked"] = locked
        p = e["playerPoolEntry"]["player"]
        if status is not ...:
            if status is None:
                p.pop("injuryStatus", None)
            else:
                p["injuryStatus"] = status
        if proj is not ...:
            for s in p["stats"]:
                key = (s["seasonId"], s["statSourceId"], s["statSplitTypeId"], s["scoringPeriodId"])
                if key == (2026, 1, 1, WEEK):
                    if proj is None:
                        p["stats"].remove(s)
                    else:
                        s["appliedTotal"] = proj
                    break
        return self

    def slots(self) -> dict[int, int]:
        return {e["playerId"]: e["lineupSlotId"] for e in _entries(self.roster, self.team_id)}

    def set_tier(self, tier: str | None) -> FakeLeague:
        """The playoffTierType of this team's matchup this period; None removes the matchup."""
        keep: list[dict[str, Any]] = []
        for item in self.week["schedule"]:
            mine = self.team_id in (item["home"]["teamId"], item["away"]["teamId"])
            if item["matchupPeriodId"] == self.week["status"]["currentMatchupPeriod"] and mine:
                if tier is None:
                    continue
                item["playoffTierType"] = tier
            keep.append(item)
        self.week["schedule"] = keep
        return self


def make_league(
    league_id: str = "6012", *, swid: str = SWID_A, team_id: int = 2, mine_first: bool = True,
    **kwargs: Any,
) -> FakeLeague:
    """A league whose cookie owner is *team_id*. ``mine_first=False`` puts his team LAST in
    ``teams[]`` so a list index and a team id can never agree by accident."""
    week = load("league_week.json")
    roster = load("roster.json")
    other = next(t for t in week["teams"] if t["id"] != 2)
    mine = next(t for t in week["teams"] if t["id"] == 2)
    mine["owners"] = [swid]
    mine["primaryOwner"] = swid
    mine["id"] = team_id
    for item in week["schedule"]:
        for side in ("home", "away"):
            if item[side]["teamId"] == 2:
                item[side]["teamId"] = team_id
    next(t for t in roster["teams"] if t["id"] == 2)["id"] = team_id
    week["teams"] = [mine, other] if mine_first else [other, mine]
    return FakeLeague(league_id, swid, team_id, week, roster, **kwargs)


@dataclass
class Net:
    leagues: dict[str, FakeLeague]
    schedule: dict[str, Any] = field(default_factory=lambda: load("pro_schedule.json"))
    news: dict[int, str] = field(default_factory=dict)
    gets: list[str] = field(default_factory=list)
    posts: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    relay: list[str] = field(default_factory=list)
    news_calls: list[int] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    on_post: Callable[[], None] | None = None  # called as a POST arrives, before it is answered

    # -- schedule edits ---------------------------------------------------------------------
    def kickoff(self, team: int, when_ms: int | None, week: int = WEEK) -> Net:
        t = next(t for t in self.schedule["settings"]["proTeams"] if t["id"] == team)
        if when_ms is None:
            t["proGamesByScoringPeriod"][str(week)] = []
        else:
            t["proGamesByScoringPeriod"][str(week)] = [{"date": when_ms, "scoringPeriodId": week}]
        return self

    def all_kickoffs(self, when_ms: int) -> Net:
        for t in self.schedule["settings"]["proTeams"]:
            if t["proGamesByScoringPeriod"].get(str(WEEK)):
                self.kickoff(t["id"], when_ms)
        return self

    @property
    def espn_posts(self) -> list[tuple[str, dict[str, Any]]]:
        return self.posts

    # -- transports -------------------------------------------------------------------------
    @property
    def espn(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._espn)

    @property
    def news_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._news)

    @property
    def relay_transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._relay)

    def _bad(self, request: httpx.Request) -> httpx.Response:
        self.unexpected.append(f"{request.method} {request.url}")
        return httpx.Response(599, text="unexpected request")

    def _league_for(self, path: str) -> FakeLeague | None:
        for league_id, league in self.leagues.items():
            if f"/leagues/{league_id}" in path:
                return league
        return None

    def _espn(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        cookie = request.headers.get("cookie", "")
        if url.host == "lm-api-writes.fantasy.espn.com":
            return self._write(request, cookie)
        if url.host != "lm-api-reads.fantasy.espn.com" or request.method != "GET":
            return self._bad(request)
        views = url.params.get_list("view")
        path = url.path
        if path.endswith("/seasons/2026") and views == ["proTeamSchedules_wl"]:
            owner = next(
                (lg for lg in self.leagues.values() if lg.swid in cookie), None
            )
            if owner is None or owner.reject == "all":
                return httpx.Response(401, json={"messages": ["no"]})
            self.gets.append("schedule")
            return httpx.Response(200, json=self.schedule)
        league = self._league_for(path)
        if league is None or league.swid not in cookie or league.reject is not None:
            return httpx.Response(401, json={"messages": ["unauthorized"]})
        league.reads += 1
        if views == ["mRoster"]:
            assert url.params.get("scoringPeriodId") == str(WEEK)
            assert url.params.get("_"), "cache buster missing"
            self.gets.append(f"roster:{league.league_id}")
            if league.roster_status != 200:
                return httpx.Response(league.roster_status, json={})
            return httpx.Response(200, json=copy.deepcopy(league.roster))
        if views == ["kona_player_info"]:
            assert url.params.get("scoringPeriodId") == str(WEEK)
            assert json.loads(request.headers["x-fantasy-filter"]) == {
                "players": {
                    "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
                    "limit": 2000,
                    "offset": 0,
                    "sortDraftRanks": {"sortPriority": 100, "sortAsc": True, "value": "STANDARD"},
                }
            }
            self.gets.append(f"free_agents:{league.league_id}")
            return httpx.Response(200, json={"players": copy.deepcopy(league.free_agents)})
        if views == ["mTeam", "mSettings", "mStatus", "mMatchupScore"]:
            self.gets.append(f"week:{league.league_id}")
            return httpx.Response(200, json=copy.deepcopy(league.week))
        return self._bad(request)

    def _write(self, request: httpx.Request, cookie: str) -> httpx.Response:
        league = self._league_for(request.url.path)
        body = json.loads(request.content)
        if (
            league is None
            or request.method != "POST"
            or not request.url.path.endswith(f"/leagues/{league.league_id}/transactions/")
            or request.headers.get("x-fantasy-platform") != "espn-fantasy-web"
            or request.headers.get("x-fantasy-source") != "kona"
            or request.headers.get("content-type") != "application/json"
        ):
            return self._bad(request)
        self.posts.append((str(request.url), body))
        if self.on_post is not None:
            self.on_post()
        if body.get("type") == "WAIVER":
            return self._claim_answer(league, request)
        if league.write_mode == "raise":
            raise httpx.ReadTimeout("timed out", request=request)
        if league.write_mode == "status409":
            return httpx.Response(409, json={"details": "TEAM_NOT_FOUND"})
        if league.write_mode == "html":
            return httpx.Response(200, text="<html>ok</html>")
        if league.write_mode == "apply":
            entries = _entries(league.roster, body["teamId"])
            for item in body["items"]:
                row = next(e for e in entries if e["playerId"] == item["playerId"])
                assert row["lineupSlotId"] == item["fromLineupSlotId"], "from slot is stale"
                row["lineupSlotId"] = item["toLineupSlotId"]
        return httpx.Response(200, json={"id": "fixture-transaction", "status": "EXECUTED"})

    @staticmethod
    def _claim_answer(league: FakeLeague, request: httpx.Request) -> httpx.Response:
        if league.claim_mode == "raise":
            raise httpx.ReadTimeout("timed out", request=request)
        if league.claim_mode == "status409":
            return httpx.Response(409, json={"details": "PLAYER_NOT_AVAILABLE"})
        if league.claim_mode == "html":
            return httpx.Response(200, text="<html>ok</html>")
        if league.claim_mode == "noid":
            return httpx.Response(200, json={"status": "PENDING"})
        return httpx.Response(200, json={"id": "claim-4711", "status": "PENDING"})

    def _news(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "site.api.espn.com" or "cookie" in request.headers:
            return self._bad(request)
        if request.url.path != "/apis/fantasy/v2/games/ffl/news/players":
            return self._bad(request)
        assert request.url.params.get("limit") == str(NEWS_LIMIT)
        pid = int(request.url.params["playerId"])
        self.news_calls.append(pid)
        if pid in self.news:
            item = {"headline": self.news[pid], "playerId": pid}
            return httpx.Response(200, json={"feed": [item]})
        return httpx.Response(200, json=load("news_empty.json"))

    def _relay(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://down.invalid/x":
            raise httpx.ConnectError("relay down", request=request)
        if str(request.url) != RELAY_URL or request.method != "POST":
            return self._bad(request)
        assert request.headers["content-type"].startswith("text/plain")
        self.relay.append(request.content.decode("utf-8"))
        return httpx.Response(200)


def week_later(minutes_: int) -> datetime:
    return NOW + timedelta(minutes=minutes_)
