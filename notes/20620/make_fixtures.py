"""Regenerates tests/fixtures/autopilot/waiver_service/*.json (job 4a). Run from the repo root:
    python3 notes/20620/make_fixtures.py
Everything is invented for the tests: week 17, 4 teams, Eric is team 1 (SWID below)."""
import json
from pathlib import Path

OUT = Path("tests/fixtures/autopilot/waiver_service")
SWID = "{FIXTURE-SWID-AAAAAAAA-0000-0000-0000-000000000001}"
NOW_MS = 1798563600000  # Tue 2026-12-29 17:00Z
PROCESS_MS = 1798617600000  # Wed 2026-12-30 08:00Z (3 AM EST): cutoff is 06:00Z
DAY = 86_400_000
WEEK = 17


def stats(week_proj):
    out = [{"seasonId": 2026, "statSourceId": 0, "statSplitTypeId": 0, "scoringPeriodId": 0,
            "appliedTotal": 100.0}]
    if week_proj is not None:
        out.append({"seasonId": 2026, "statSourceId": 1, "statSplitTypeId": 1,
                    "scoringPeriodId": WEEK, "appliedTotal": week_proj})
    return out


def player(pid, name, pos, team, proj, status=None, slots=(20,)):
    p = {"id": pid, "fullName": name, "defaultPositionId": pos, "proTeamId": team,
         "eligibleSlots": list(slots), "stats": stats(proj)}
    if status:
        p["injuryStatus"] = status
    return p


def entry(pid, name, pos, team, proj, slot, status=None, slots=None):
    elig = {1: [0, 20, 21], 2: [2, 23, 20, 21], 3: [4, 23, 20, 21], 4: [6, 23, 20, 21],
            5: [17, 20, 21], 16: [16, 20, 21]}[pos]
    return {"playerId": pid, "lineupSlotId": slot,
            "playerPoolEntry": {"id": pid, "lineupLocked": False,
                                "player": player(pid, name, pos, team, proj, status, elig)}}


def team(tid, entries):
    return {"id": tid, "roster": {"entries": entries}}


# Eric (team 1): pro team id = player id so every player kicks off on his own.
eric = [
    entry(101, "Quinn Back", 1, 101, 20.0, 0), entry(102, "Backup QB", 1, 102, 15.0, 20),
    entry(201, "Rudy Runner", 2, 201, 14.0, 2), entry(202, "Rick Rusher", 2, 202, 12.0, 2),
    entry(203, "Ben Benchrb", 2, 203, 5.0, 20), entry(204, "Dee Depth", 2, 204, 9.0, 20),
    entry(301, "Wes Wideout", 3, 301, 15.0, 4), entry(302, "Will Receiver", 3, 302, 11.0, 4),
    entry(303, "Flex Flyer", 3, 303, 10.0, 23), entry(304, "Benchy Wr", 3, 304, 6.0, 20),
    entry(401, "Tom Tight", 4, 401, 9.0, 6), entry(402, "Backup Te", 4, 402, 4.0, 20),
    entry(501, "Dee Fense", 16, 501, 7.0, 16), entry(601, "Kit Kicker", 5, 601, 8.0, 17),
]
# Team 2 has no kicker and an injured only QB; team 3 is healthy; team 4 has one RB.
two = [
    entry(1101, "Two Qb", 1, 1101, 18.0, 0, status="OUT"),
    entry(1201, "Two Rb A", 2, 1201, 11.0, 2), entry(1202, "Two Rb B", 2, 1202, 9.0, 2),
    entry(1301, "Two Wr A", 3, 1301, 12.0, 4), entry(1302, "Two Wr B", 3, 1302, 8.0, 4),
    entry(1401, "Two Te", 4, 1401, 7.0, 6), entry(1501, "Two Dst", 16, 1501, 6.0, 16),
]
three = [
    entry(2101, "Three Qb", 1, 2101, 17.0, 0),
    entry(2201, "Three Rb A", 2, 2201, 11.0, 2), entry(2202, "Three Rb B", 2, 2202, 9.0, 2),
    entry(2301, "Three Wr A", 3, 2301, 12.0, 4), entry(2302, "Three Wr B", 3, 2302, 8.0, 4),
    entry(2401, "Three Te", 4, 2401, 7.0, 6), entry(2501, "Three Dst", 16, 2501, 6.0, 16),
    entry(2601, "Three K", 5, 2601, 7.0, 17),
]
four = [
    entry(3101, "Four Qb", 1, 3101, 17.0, 0),
    entry(3201, "Four Rb A", 2, 3201, 11.0, 2),
    entry(3301, "Four Wr A", 3, 3301, 12.0, 4), entry(3302, "Four Wr B", 3, 3302, 8.0, 4),
    entry(3401, "Four Te", 4, 3401, 0.0, 6),
    entry(3501, "Four Dst", 16, 3501, 6.0, 16), entry(3601, "Four K", 5, 3601, 7.0, 17),
]
roster = {"id": 6012, "seasonId": 2026, "scoringPeriodId": WEEK, "teams": [
    team(1, eric), team(2, two), team(3, three), team(4, four),
    {"roster": {"entries": []}},  # a team without an id is skipped
]}


def fa(pid, name, pos, nfl_team, proj, status="WAIVERS", change=0.0, process=PROCESS_MS,
       injury=None, proj_next=None):
    elig = {2: [2, 23, 20, 21], 3: [4, 23, 20, 21]}[pos]
    p = player(pid, name, pos, nfl_team, proj, injury, elig)
    p["ownership"] = {"percentOwned": 12.0, "percentChange": change}
    item = {"id": pid, "status": status, "onTeamId": 0, "player": p}
    if process is not None:
        item["waiverProcessDate"] = process
    return item


free_agents = {"players": [
    fa(9101, "Adam Add", 2, 30, 11.0, change=4.0),
    fa(9102, "Bob Back", 2, 31, 9.5, change=0.5),
    fa(9103, "Cy Cold", 3, 32, 4.0),
    fa(9104, "Free Fred", 2, 33, 12.0, status="FREEAGENT", process=None),
    fa(9105, "Hurt Hal", 2, 34, 13.0, injury="OUT"),
]}

# the on-team pool: the star ahead of Adam Add is OUT
def pool_item(pid, name, pos, nfl_team, on_team, proj, injury=None):
    return {"id": pid, "onTeamId": on_team, "status": "ONTEAM" if on_team else "WAIVERS",
            "player": player(pid, name, pos, nfl_team, proj, injury)}


pool = {"players": [
    pool_item(8001, "Star Rusher", 2, 30, 2, 17.0, "OUT"),
    pool_item(8002, "Second Rusher", 2, 30, 3, 12.0, "ACTIVE"),
    pool_item(9101, "Adam Add", 2, 30, 0, 11.0),
    pool_item(9102, "Bob Back", 2, 31, 0, 9.5),
]}

transactions = {"transactions": [
    {"id": "tx-1", "teamId": 2, "type": "WAIVER", "status": "EXECUTED", "executionType": "EXECUTE",
     "proposedDate": NOW_MS - 4 * DAY, "processDate": NOW_MS - 3 * DAY, "scoringPeriodId": 16,
     "items": [{"playerId": 7001, "type": "ADD", "fromTeamId": -1, "toTeamId": 2},
               {"playerId": 7002, "type": "DROP", "fromTeamId": 2, "toTeamId": -1}]},
    {"id": "tx-2", "teamId": 3, "type": "WAIVER", "status": "CANCELED", "executionType": "EXECUTE",
     "proposedDate": NOW_MS - 2 * DAY, "scoringPeriodId": 16,
     "items": [{"playerId": 7003, "type": "ADD", "fromTeamId": -1, "toTeamId": 3}]},
    {"id": "tx-3", "teamId": 3, "type": "WAIVER", "status": "CANCELED", "executionType": "CANCEL",
     "relatedTransactionId": "tx-2", "proposedDate": NOW_MS - 2 * DAY + 1000, "scoringPeriodId": 16,
     "items": []},
    {"id": "tx-4", "teamId": 4, "type": "WAIVER_ERROR", "status": "FAILED_PLAYERALREADYDROPPED",
     "executionType": "EXECUTE", "proposedDate": NOW_MS - 2 * DAY,
     "processDate": NOW_MS - 2 * DAY + 5000, "scoringPeriodId": 16,
     "items": [{"playerId": 7004, "type": "ADD", "fromTeamId": -1, "toTeamId": 4}]},
    {"id": "tx-5", "teamId": 4, "type": "FREEAGENT", "status": "EXECUTED",
     "executionType": "EXECUTE", "proposedDate": NOW_MS - 20 * DAY,
     "processDate": NOW_MS - 20 * DAY, "scoringPeriodId": 14,
     "items": [{"playerId": 7005, "type": "ADD", "fromTeamId": -1, "toTeamId": 4}]},
    {"teamId": 2, "type": "WAIVER", "status": "EXECUTED"},  # no id: skipped
    {"id": 42, "type": "WAIVER", "status": "EXECUTED", "executionType": "EXECUTE",
     "items": [{"playerId": "x", "type": "ADD"}, {"playerId": 7006, "type": "ADD"}]},
]}


def sched(mp, tier, home, away, extra=None):
    return {"matchupPeriodId": mp, "playoffTierType": tier, "home": {"teamId": home},
            "away": {"teamId": away}}


league_week = {
    "id": 6012, "seasonId": 2026,
    "status": {"latestScoringPeriod": 17, "currentMatchupPeriod": 17},
    "settings": {
        "size": 4, "name": "Fixture League",
        "rosterSettings": {"lineupLocktimeType": "INDIVIDUAL_GAME", "lineupSlotCounts": {
            "0": 1, "2": 2, "4": 2, "6": 1, "16": 1, "17": 1, "20": 7, "21": 1, "23": 1}},
        "scheduleSettings": {"matchupPeriods": {"15": [15], "16": [16], "17": [17]}},
    },
    "teams": [
        {"id": 1, "owners": [SWID], "primaryOwner": SWID, "waiverRank": 3,
         "transactionCounter": {"acquisitions": 2}},
        {"id": 2, "owners": ["{OTHER-2}"], "waiverRank": 1,
         "transactionCounter": {"acquisitions": 5}},
        {"id": 3, "owners": ["{OTHER-3}"], "waiverRank": 2,
         "transactionCounter": {"acquisitions": 1}},
        {"id": 4, "owners": ["{OTHER-4}"], "waiverRank": 4,
         "transactionCounter": {"acquisitions": 0}},
    ],
    "schedule": [
        sched(15, "NONE", 1, 2), sched(16, "NONE", 1, 3),
        sched(17, "WINNERS_BRACKET", 1, 4), sched(17, "WINNERS_BRACKET", 2, 3),
    ],
}

# nflverse depth chart and id spine: Star Rusher (8001) is RB1 on team NYJ, Second Rusher RB2,
# Adam Add RB3; Bob Back is RB1 on another team.
depth = [
    {"gsis_id": "00-8001", "team": "NYJ", "pos_abb": "RB", "pos_rank": 1},
    {"gsis_id": "00-8002", "team": "NYJ", "pos_abb": "RB", "pos_rank": 2},
    {"gsis_id": "00-9101", "team": "NYJ", "pos_abb": "RB", "pos_rank": 3},
    {"gsis_id": "00-9102", "team": "BUF", "pos_abb": "RB", "pos_rank": 1},
]
id_map = [{"espn_id": e, "gsis_id": f"00-{e}", "pfr_id": None} for e in (8001, 8002, 9101, 9102)]

for name, doc in {
    "mroster.json": roster, "free_agents.json": free_agents, "pool.json": pool,
    "mtransactions2.json": transactions, "league_week.json": league_week,
    "depth.json": depth, "id_map.json": id_map,
}.items():
    (OUT / name).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
print("ok", NOW_MS, PROCESS_MS)
