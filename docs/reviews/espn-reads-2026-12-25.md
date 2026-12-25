# ESPN reads review: misread answers (2026-12-25)

Commit reviewed: `7d4c52dc729cd3fd16c0fda6c8faae309d772ed7` (branch `lanes/q20815`, "Merge commit 'd261b09…' into merged").

This review only reads and reproduces. Nothing was fixed. It covers how `src/audible/adapters/espn.py` turns ESPN's answers into the rosters, slots, statuses, projections and kickoffs that the lineup autopilot (`autopilot/lineup.py`, `run.py`) and the waiver path (`waivers.py`, `chain.py`, `waiver_inputs.py`, `waiver_service.py`) act on. The method was to take the repository's recorded and fake ESPN answers, change **one thing at a time**, and follow each change through to the lineup or claim the autopilot would write.

Every finding below comes with a reproduction that was **run** here against the real code, plus its real output. The reproductions use the repository's own fakes (`tests/autopilot/autopilot_fakes.py`: `Net`, `make_league`; `tests/autopilot/test_autopilot_waiver_service.py`: `Rig`, `FakeEspn`), and in a few places the real `EspnAdapter` over an `httpx.MockTransport`. All ids are fixture ids. The league's display name is replaced by `<league>` in the outputs. No cookie, token, real league id or claim id appears here. Findings already in `docs/reviews/autopilot-2026-12-25.md` are not repeated.

**Result: 13 findings.** 7 are wrong actions and 6 are missed actions that nobody is told about. Most need ESPN to send a shape that no recorded answer shows. The table's "needs" column says which shape each one needs.

| # | Severity | One line | Needs from ESPN |
|---|---|---|---|
| F1 | wrong action | A listed game with no usable `date` (missing, null or a string) reads as a **bye**: a healthy starter is benched "bye" | a game with no time yet (TBD), or the date as a string |
| F2 | missed action, silent | A free-agent read of 200 with no players (`[]` or an error body) reads as "nobody available": no card and no notice. The draft pool raises on the same answer | the endpoint's documented 200-empty behaviour |
| F3 | missed action, silent | An unknown or missing `playoffTierType` makes the lineup read-only, said on the console only. An Out starter stays in | a tier name not in `{NONE, WINNERS_BRACKET}` on a live matchup, or a null one |
| F4 | missed action, silent | An unknown injury status is started, and `unknown_statuses` / `stuck` are computed but never put in any notice | a status outside the 7 known ones (e.g. a case change) |
| F5 | wrong action | A starter with missing, empty or non-int `eligibleSlots` is benched whenever another guard move happens in the same lineup | `eligibleSlots` absent or typed differently |
| F6 | wrong action | A starter whose `lineupSlotId` is missing or a string reads as slot -1. His slot counts as empty and a second player is POSTed into it | `lineupSlotId` absent or a string |
| F7 | wrong action | Two projection rows for one player and week: the first wins (a healthy starter benched "projected 0", or a bench player promoted on a stale row) | duplicate `statSourceId 1 / statSplitTypeId 1` rows |
| F8 | missed action, silent | A kickoff that is not epoch milliseconds of this season (0, or seconds) reads as "already kicked off": Out starter left in, the waiver week reads "under way". All dates in seconds idles every run. `waiverProcessDate` in seconds posts a card whose deadline is in 1970 | a unit change or a 0 placeholder |
| F9 | wrong action | The lineup takes its matchup from `status.currentMatchupPeriod`, while the waiver path maps the scoring period through `matchupPeriods`. When the two disagree, the lineup writes in a consolation matchup | `currentMatchupPeriod` lagging the scoring period (unverified) |
| F10 | missed action | The schedule cache keeps a moved game for up to 6 h. A postponed game reads as started even though ESPN says `lineupLocked: false`. A game moved earlier is not acted on | a game moved inside the 6 h after a fetch |
| F11 | missed action, silent | `lineupSlotCounts` whose values are all strings parses to `{}`: no starting slots, so the guard is silently off | a type change on `lineupSlotCounts` |
| F12 | wrong action | `appliedTotal` as a string reads as "no projection" (healthy starter benched). `lineupLocked: "false"` reads as locked (Out starter left in) | a type change on those two fields |
| F13 | wrong action | Projections in another unit (×100) shrink `MIN_GAIN` and `MIN_WAIVER_GAIN` a hundredfold: a write is made for a 0.3-point gain | a unit change on `appliedTotal` |

## How this was run

- Install: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim` (the only network use). Baseline: `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -q` exits 0. The configured `addopts = "-q -m 'not slow'"` together with `-q` prints no summary line. With `-o addopts=""` the full suite reads `923 passed, 5 skipped, 1 xfailed`, and `tests/autopilot` reads `336 passed`.
- Reproductions are in `/tmp/r20815/` and were never committed. The harness is in Appendix A. Run one with
  `PYTHONPATH=/tmp/r20815:/work/tests/autopilot PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -o addopts="" -s -q /tmp/r20815/<file>.py`.
  Lines starting `OUT` are the reproduction's own prints. For a lineup run they give the exit code, every ESPN write (`(player, from slot, to slot)`), every relay notice with its lines, the STOP file and any unexpected request (always `[]`; that line is left out below).
- Fixture facts used throughout: week 16 and NOW = Sun 2026-12-27 16:00Z, with every game at 17:00Z (60 min out). Eric's team 2 starts QB One (101), RB One (201, 14.0, pro team 3), RB Two (202, 12.0), WR One (301, 15.0), WR Two (302, 11.0), WR Three (303, FLEX, 10.0), TE One, D/ST, K. The bench holds QB Two (15.0), RB Three (203, 9.0), RB Four, WR Four (304, 6.0) and TE Two. The control "RB One OUT" benches him for RB Three in one write.
- Test workers: 1. No subagents. `/tmp` + `/work` stayed under 250 MB.

---

## F1. A game listed with no usable date reads as a bye, and the guard benches a healthy starter (wrong action)

- **Where:** `src/audible/adapters/espn.py:798-803` (`parse_pro_schedule`: `date = _number(listing[0].get("date"))`; when that is None the period is skipped, so the team has no kickoff that week). That feeds `src/audible/autopilot/lineup.py:106-107` (`guard_label`: `if kickoff_ms is None: return "bye"`).
- **Input:** RB One's pro team has a week-16 game in `proGamesByScoringPeriod["16"]`, but its `date` is missing, `null`, or the string `"1798390800000"`. Nothing else changes.
- **What happens:** the run benches RB One, a healthy 14.0-point starter, for RB Three (9.0) and writes it to ESPN. The notice gives the reason as `guard: Fixture RB One bye`.
- **What should happen:** a team with a game is not on bye. Source: `ProSchedule`'s docstring ("No game = bye") and `parse_pro_schedule`'s docstring ("An empty or missing period is a bye"); here the period is neither empty nor missing. The same docstring refuses to read an unreadable schedule as all-bye ("an empty schedule would read as 'everyone is on bye' and bench the whole roster"), but the per-game version of that misreading gets through.
- **Who notices, when:** Eric, from the "lineup moves made" notice, after the write. He has until kickoff to undo it, and only if he knows the player is not on bye. Every 15-minute run repeats the same answer, so the write sticks.
- **Severity:** wrong action. The waiver path drops the same team's adds and drops as "bye", which is a missed action.
- **Smallest fix:** in `parse_pro_schedule`, raise `EspnDataError` when a period's listing holds a game whose `date` is not a number. Do not drop the period.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_game_without_date_reads_as_bye(tmp_path):
    net = net_of(make_league())
    t = next(t for t in net.schedule["settings"]["proTeams"] if t["id"] == 3)
    del t["proGamesByScoringPeriod"]["16"][0]["date"]
    lineup(net, tmp_path)

def test_game_date_null_reads_as_bye(tmp_path):
    net = net_of(make_league())
    t = next(t for t in net.schedule["settings"]["proTeams"] if t["id"] == 3)
    t["proGamesByScoringPeriod"]["16"][0]["date"] = None
    lineup(net, tmp_path)

def test_game_date_string_reads_as_bye(tmp_path):
    net = net_of(make_league())
    t = next(t for t in net.schedule["settings"]["proTeams"] if t["id"] == 3)
    t["proGamesByScoringPeriod"]["16"][0]["date"] = str(t["proGamesByScoringPeriod"]["16"][0]["date"])
    lineup(net, tmp_path)
```

Output (the null and string variants print the same lines):

```
OUT == baseline: fixture as recorded, nothing wrong
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT == RB One's team (pro team 3) has a week-16 game listed, but no 'date' yet
OUT listing: [{'id': 16003, 'scoringPeriodId': 16, 'validForLocking': True}]
OUT exit 0
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
OUT   | Fixture RB One: RB -> BENCH (guard: Fixture RB One bye)
OUT   | Fixture RB Three: BENCH -> RB (guard: Fixture RB One bye)
OUT STOP None
OUT == same, with 'date': null
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT == same, with the date as a string of digits
OUT posts [[(201, 2, 20), (203, 20, 2)]]
```

## F2. A free-agent read of 200 with no players reads as "nobody available": no card, no notice (missed action, silent)

- **Where:** `src/audible/adapters/espn.py:1979-1997` (`get_free_agents` checks only that the body is a JSON object) and `parse_free_agents` (`items = payload.get("players")`, and anything that is not a list is iterated as `[]`).
- **Input:** `kona_player_info` (free agents) answers 200 with `{"players": []}`, or 200 with an error body `{"messages": [...]}`.
- **What happens:** `FreeAgentPool(agents=(), read=0, …)` comes back without error. The waiver service logs `no-card` and posts nothing: no card and no notice. For comparison, `get_player_pool` raises `EspnDataError` on exactly `{"players": []}`.
- **What should happen:** an empty pool is a failure, not an answer. Source: the module docstring ("without a sort the endpoint answers 200 with zero players, which reads downstream as 'nobody is available' rather than as a failure … an empty pool is raised rather than returned"), `free_agent_filter`'s docstring (the same 200-empty behaviour), and `get_player_pool`'s error text.
- **Who notices, when:** nobody. "No card this week" is also what a week with no good add looks like.
- **Severity:** missed action (the week's waiver claim is never offered).
- **Smallest fix:** in `get_free_agents`, raise `EspnDataError` when `players` is missing or empty, as `get_player_pool` does.

Reproduction (`/tmp/r20815/test_service_reads.py`):

```python
def test_free_agents_empty_list(tmp_path):
    rig = T.Rig(tmp_path)
    rig.e.fa_payload = {"players": []}
    rig.pass_()
    show(rig, "empty FA list")

def test_free_agents_error_body(tmp_path):
    rig = T.Rig(tmp_path)
    rig.e.fa_payload = {"messages": ["Unable to process request"], "details": [{"type": "GENERAL"}]}
    rig.pass_()
    show(rig, "FA error body")

def test_real_adapter_free_agents_200_error_body():
    def h(req):
        return httpx.Response(200, json={"messages": ["Unable to process request"]})
    a = EspnAdapter(swid="{X}", espn_s2="y", transport=httpx.MockTransport(h), cache=None)
    pool = a.get_free_agents(CFG, 16)
    print("OUT   returned:", pool)
    def h2(req):
        return httpx.Response(200, json={"players": []})
    a = EspnAdapter(swid="{X}", espn_s2="y", transport=httpx.MockTransport(h2))
    try:
        a.get_player_pool(CFG)
    except Exception as exc:
        print("OUT   for comparison, get_player_pool on 200 {players: []}:", type(exc).__name__, str(exc)[:80])
```

Output:

```
OUT == control: the service fixture as recorded
OUT control card: ('open', 1798610400000)
OUT   relay cards posted: 1 notices: []
OUT == kona_player_info (free agents) answers 200 {"players": []}
OUT empty FA list card: None
OUT   relay cards posted: 0 notices: []
OUT   log: {'event': 'no-card', 'add_candidates': None, 'drop_candidates': None, 'links': []}
OUT == kona_player_info answers 200 with an error body, no players key
OUT FA error body card: None
OUT   relay cards posted: 0 notices: []
OUT   log: {'event': 'no-card', 'add_candidates': None, 'drop_candidates': None, 'links': []}
OUT == real EspnAdapter.get_free_agents over a transport answering 200 + error body
OUT   returned: FreeAgentPool(agents=(), read=0, no_projection=0, unreadable=0)
OUT   for comparison, get_player_pool on 200 {players: []}: EspnDataError ESPN returned an EMPTY player pool with a 200 -- exactly what an X-Fantasy-Filte
```

(`add_candidates: None` above is the reproduction asking for a key that the `no-card` row does not carry. The row (`WaiverService._numbers`) logs only the drop, the land chance, the cutoff and the links, so it does not show that zero free agents were read.)

## F3. An unknown or missing `playoffTierType` turns the lineup read-only, said only on the console (missed action, silent)

- **Where:** `src/audible/adapters/espn.py:434-435` (`matchup_tier_in` returns `""` for a null or missing tier) and `src/audible/autopilot/run.py:446-487` (anything not in `WRITABLE_PLAYOFF_TIERS` is read-only, and the only output is `run.console.say(...)` at `run.py:486`).
- **Input:** RB One is OUT. Eric's matchup item for this period has no `playoffTierType`, or a name the code does not know (`WINNERS_BRACKET_ROUND_2`).
- **What happens:** no write and no relay notice. The Out starter stays in the lineup. The waiver service, on the same missing tier, does send a notice: `waiver cards: read-only this period (matchup tier '')`.
- **What should happen:** read-only is the right safe end for a tier the code does not recognise. Staying silent about it is not. Source: pitch `docs/pitches/espn-autopilot.md` §8, "Wrong write: a run that leaves an Out/IR/bye/0-projected starter when a healthy legal bench player existed … writes stop until a fix job passes". Here that happens with no trace except stdout. The service's own notice for the same condition shows the intent.
- **Who notices, when:** Eric, after the matchup is scored, if at all.
- **Severity:** missed action (the guard is off for that league until the tier reads as known).
- **Smallest fix:** in `_run_league`, when the tier is `""`, None while a schedule item exists, or a name outside the known tier set, send one notice per week (as the service does) and keep the league read-only.

Reproduction (`/tmp/r20815/test_lineup_reads.py`, `/tmp/r20815/test_service_reads.py`):

```python
def test_tier_missing(tmp_path):
    league = make_league().edit(201, status="OUT")
    for item in league.week["schedule"]:
        if item["matchupPeriodId"] == 16 and 2 in (item["home"]["teamId"], item["away"]["teamId"]):
            del item["playoffTierType"]
    lineup(net_of(league), tmp_path)

def test_tier_unknown(tmp_path):
    league = make_league().edit(201, status="OUT")
    league.set_tier("WINNERS_BRACKET_ROUND_2")
    lineup(net_of(league), tmp_path)

def test_tier_missing_service(tmp_path):
    rig = T.Rig(tmp_path)
    for item in rig.e.week_payload["schedule"]:
        if item["matchupPeriodId"] == T.WEEK and T.ME in (item["home"]["teamId"], item["away"]["teamId"]):
            del item["playoffTierType"]
    rig.pass_()
    show(rig, "tier missing")
```

Output:

```
OUT == playoffTierType missing on my matchup this period; RB One OUT
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT == playoffTierType 'WINNERS_BRACKET_ROUND_2' (an unknown name); RB One OUT
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT == playoffTierType missing on my week-17 matchup (service)
OUT tier missing card: None
OUT   relay cards posted: 0 notices: ["Audible <league>: waiver cards: read-only this period (matchup tier '')"]
```

## F4. An unknown injury status is started, and the result's `unknown_statuses` and `stuck` never reach a notice (missed action, silent)

- **Where:** `src/audible/autopilot/lineup.py:38-42` (`UNSTARTABLE_STATUSES` / `KNOWN_STATUSES`) and the fields `LineupResult.unknown_statuses` and `stuck` (built at `lineup.py:198-201` and `:305-308`). `src/audible/autopilot/run.py` reads neither field. `waivers.add_candidates` passes an unknown status the same way.
- **Input:** RB One's `injuryStatus` is `"INACTIVE"` (a value outside the 7 known ones), or `"Out"` (a case change). Separately, an unstartable starter with no legal replacement (D/ST projected -1.0, or the F8 case) ends up in `stuck`.
- **What happens:** RB One starts. There is no write and no notice. The only trace is `"injury_status": "INACTIVE"` in the JSONL log. Treating an unknown status as startable is intended (`tests/autopilot/test_autopilot_solver.py:122`), but the list built to report it goes nowhere.
- **What should happen:** `lineup.py:22`, "The result carries everything a notice needs." Both fields exist only so a notice can say "I don't know this status" and "this unstartable starter is still in". Pitch §8 makes leaving an Out starter in a kill criterion, so Eric has to be told when the code cannot tell.
- **Who notices, when:** nobody before the game. Eric afterwards, from the box score.
- **Severity:** missed action / wrong report.
- **Smallest fix:** in `_run_league`, add one notice line per `result.unknown_statuses` and per `result.stuck` (deduplicated per week like the QUESTIONABLE lines), and send the notice even when there are no moves.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_unknown_status_starter(tmp_path):
    league = make_league().edit(201, status="INACTIVE")
    lineup(net_of(league), tmp_path)
    log = list((tmp_path / "log").glob("*.jsonl"))[0].read_text()
    print("OUT log row 201:", [l for l in log.splitlines() if '"player_id": 201' in l][0][:200])

def test_status_lowercase_out(tmp_path):
    league = make_league().edit(201, status="Out")
    lineup(net_of(league), tmp_path)

def test_negative_projection(tmp_path):
    league = make_league().edit(501, proj=-1.0)
    lineup(net_of(league), tmp_path)
```

Output:

```
OUT == RB One injuryStatus 'INACTIVE' (a value not in the known set)
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT log row 201: {"headline": null, "injury_status": "INACTIVE", "kickoff": "2026-12-27T17:00:00Z", "league": "espn_davis_drive", "locked": false, "mode": "apply", "name": "Fixture RB One", "player_id": 201, "projecti
OUT == RB One injuryStatus 'Out' (case changed)
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT == D/ST projected -1.0 (no other D/ST on the roster)
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
```

## F5. A starter with no readable `eligibleSlots` is benched whenever another guard move happens (wrong action)

- **Where:** `src/audible/adapters/espn.py:610-612` (`eligible_slots` is `()` when the list is missing or empty, and string entries are dropped) and `src/audible/autopilot/lineup.py:236-250` (a movable player whose own slot is not in `eligible_slots` cannot be kept, so he is set to BENCH). Alone, the move is dropped as under `MIN_GAIN`. With any guard move in the same lineup (`dropped` is false when `guard_ids` is non-empty) it is written.
- **Input:** RB One is OUT (a real guard move). WR One (WR slot, 15.0, healthy) has no `eligibleSlots`, or `[]`, or `["4","23","20","21"]`.
- **What happens:** one transaction benches RB One for RB Three, and also benches WR One (15.0) for WR Four (6.0). The notice labels the WR move `guard: Fixture RB One OUT`.
- **What should happen:** only the unstartable starter moves. Source: pitch §4, "Guard (hard): a starter who is Out … is benched for the best legal healthy bench player", and "Best lineup … the highest ESPN projected total". This lineup is 9.0 points lower than the guard move alone.
- **Who notices, when:** Eric, from the notice after the write. The reason given points him at the wrong player.
- **Severity:** wrong action.
- **Smallest fix:** in `parse_roster_entries` (and `parse_free_agents`), raise `EspnDataError` when a non-IR player's `eligibleSlots` is missing, empty, or has a non-integer entry.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_starter_without_eligible_slots_with_a_guard(tmp_path):
    league = make_league().edit(201, status="OUT")
    del league.entry(301)["playerPoolEntry"]["player"]["eligibleSlots"]
    lineup(net_of(league), tmp_path)

def test_starter_with_empty_eligible_slots_with_a_guard(tmp_path):
    league = make_league().edit(201, status="OUT")
    league.entry(301)["playerPoolEntry"]["player"]["eligibleSlots"] = []
    lineup(net_of(league), tmp_path)

def test_starter_eligible_slots_as_strings_with_a_guard(tmp_path):
    league = make_league().edit(201, status="OUT")
    league.entry(301)["playerPoolEntry"]["player"]["eligibleSlots"] = ["4", "23", "20", "21"]
    lineup(net_of(league), tmp_path)

def test_starter_without_eligible_slots_alone(tmp_path):
    league = make_league()
    del league.entry(301)["playerPoolEntry"]["player"]["eligibleSlots"]
    lineup(net_of(league), tmp_path)
```

Output (the `[]` and string variants print the same lines):

```
OUT == control: RB One is OUT, schedule as recorded
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT == WR One (301, WR slot, 15.0) has no eligibleSlots; RB One (201) is OUT
OUT exit 0
OUT posts [[(201, 2, 20), (301, 4, 20), (203, 20, 2), (304, 20, 4)]]
OUT relay ['Audible <league>: 4 lineup moves made, week 16']
OUT   | Fixture RB One: RB -> BENCH (guard: Fixture RB One OUT)
OUT   | Fixture WR One: WR -> BENCH (guard: Fixture RB One OUT)
OUT   | Fixture RB Three: BENCH -> RB (guard: Fixture RB One OUT)
OUT   | Fixture WR Four: BENCH -> WR (guard: Fixture RB One OUT)
OUT STOP None
OUT == WR One eligibleSlots = []; RB One OUT
OUT posts [[(201, 2, 20), (301, 4, 20), (203, 20, 2), (304, 20, 4)]]
OUT == WR One eligibleSlots as strings ['4','23','20','21']; RB One OUT
OUT posts [[(201, 2, 20), (301, 4, 20), (203, 20, 2), (304, 20, 4)]]
OUT == WR One has no eligibleSlots, nobody OUT
OUT exit 0
OUT posts []
OUT relay []
```

## F6. A starter whose `lineupSlotId` is unreadable leaves his slot looking empty, and a second player is POSTed into it (wrong action)

- **Where:** `src/audible/adapters/espn.py:608` (`slot=_int(entry.get("lineupSlotId"))`, which gives -1 for a missing value or a string) and `src/audible/autopilot/lineup.py:206-222`. A player in slot -1 is neither movable nor counted in `taken`, so his real starting slot is offered as a free instance.
- **Input:** QB One (the starter in QB slot 0) has `lineupSlotId` `"0"` (a string), or none at all.
- **What happens:** the run POSTs `QB Two: BENCH -> QB` with reason "projection: +15.0 pts", while QB One is still in slot 0 at ESPN. The fake accepts it and the read-back matches, because QB One still reads as -1. Real ESPN would either refuse it (409, and STOP then blocks every league's writes) or hold two QBs in a one-QB slot. Neither was observed.
- **What should happen:** a slot the code cannot read is a slot it does not reason about. Source: `lineup.py:206-208` ("any player parked in a slot we do not model never move (conservative: a slot we cannot reason about is a slot we do not touch)"). Offering that slot to someone else breaks the same rule. The notice's "+15.0 pts" is also wrong, since QB One's 20.0 points never left.
- **Who notices, when:** Eric, from a STOP notice or a strange "+15.0" move.
- **Severity:** wrong action.
- **Smallest fix:** in `parse_roster_entries`, raise `EspnDataError` when `lineupSlotId` is not an integer.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_slot_id_as_string(tmp_path):
    league = make_league()
    league.entry(101)["lineupSlotId"] = "0"
    lineup(net_of(league), tmp_path)

def test_slot_id_missing(tmp_path):
    league = make_league()
    del league.entry(101)["lineupSlotId"]
    lineup(net_of(league), tmp_path)
```

Output:

```
OUT == QB One's lineupSlotId '0' (string); everything else as recorded
OUT exit 0
OUT posts [[(102, 20, 0)]]
OUT relay ['Audible <league>: 1 lineup move made, week 16']
OUT   | Fixture QB Two: BENCH -> QB (projection: +15.0 pts)
OUT STOP None
OUT == QB One has no lineupSlotId
OUT exit 0
OUT posts [[(102, 20, 0)]]
OUT relay ['Audible <league>: 1 lineup move made, week 16']
OUT   | Fixture QB Two: BENCH -> QB (projection: +15.0 pts)
OUT STOP None
```

## F7. With two projection rows for one player and week, the first row wins (wrong action, conditional)

- **Where:** `src/audible/adapters/espn.py:550-560` (`week_projection` returns the first item matching season, `statSourceId 1`, `statSplitTypeId 1` and the week). The lineup, the waiver ranking, the chain and the projection history all read it.
- **Input:** (a) RB One carries two week-16 projection rows, `0.0` first and then `14.0`. (b) RB Three (bench) carries `30.0` first and then `9.0`. No recorded answer shows two such rows, so this needs ESPN to send them.
- **What happens:** (a) RB One is benched as `projected 0`. (b) RB Three is promoted to FLEX over WR Three on "+20.0 pts".
- **What should happen:** `week_projection`'s docstring assumes one row ("The item is statSourceId 1 … for exactly this season and week"). When there are two, which one is right is unknown, and the code picks one silently.
- **Who notices, when:** Eric, from the notice after the write.
- **Severity:** wrong action (conditional on duplicate rows).
- **Smallest fix:** in `week_projection`, collect every matching row. When they disagree, return None (the guard's "no projection") or raise `EspnDataError` naming the player.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_two_projection_rows_zero_first(tmp_path):
    league = make_league()
    st = _stats(league, 201)
    row = next(s for s in st if (s["statSourceId"], s["statSplitTypeId"], s["scoringPeriodId"]) == (1, 1, 16))
    st.insert(0, dict(row, appliedTotal=0.0))
    lineup(net_of(league), tmp_path)

def test_two_projection_rows_high_first(tmp_path):
    league = make_league()
    st = _stats(league, 203)
    row = next(s for s in st if (s["statSourceId"], s["statSplitTypeId"], s["scoringPeriodId"]) == (1, 1, 16))
    st.insert(0, dict(row, appliedTotal=30.0))
    lineup(net_of(league), tmp_path)
```

Output:

```
OUT == RB One carries TWO week-16 projection rows: 0.0 first, then 14.0
OUT exit 0
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
OUT   | Fixture RB One: RB -> BENCH (guard: Fixture RB One projected 0)
OUT   | Fixture RB Three: BENCH -> RB (guard: Fixture RB One projected 0)
OUT == RB Three (bench) carries two week-16 rows: 30.0 first, then 9.0
OUT exit 0
OUT posts [[(303, 23, 20), (203, 20, 23)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
OUT   | Fixture WR Three: FLEX -> BENCH (projection: +20.0 pts)
OUT   | Fixture RB Three: BENCH -> FLEX (projection: +20.0 pts)
```

## F8. A kickoff that is not epoch ms for this season reads as "already kicked off" (missed action, silent)

- **Where:** `src/audible/adapters/espn.py:798-801` (any number is accepted as a kickoff, 0 included). `src/audible/autopilot/lineup.py:92` (`kickoff_ms <= now_ms + LOCK_LEAD_MS` reads as locked). `src/audible/autopilot/run.py:396-405` (the 3-hour window). `src/audible/autopilot/waiver_inputs.py:88` (any past kickoff means the week is "under way"). Also `espn.py:934-951`, where `waiverProcessDate` is accepted as any int.
- **Input:** (a) RB One is OUT and his team's week-16 date is `0`. (b) Every date is in seconds. (c) Waiver service: one pro team's week-17 date is `0` and every other game is 5 days out. (d) Every add's `waiverProcessDate` is in seconds.
- **What happens:** (a) RB One is "locked" and stays in, with no write and no notice. (b) The run prints "no NFL kickoff in the next 3 hours" and ends. Every run would do the same, and nothing is sent. (c) No card and no notice for the whole week; the console says the week is under way. (d) A card **is posted**, reading "Decide by Wed 12:36 PM EST" (a 1970 date that renders as a weekday). Approve answers `Not filed: past the cutoff` and the card expires.
- **What should happen:** `ProSchedule` documents the value as "kickoff (epoch ms) per scoring period", and `FreeAgent.waiver_process_ms` documents its value as epoch ms. A value that cannot be a kickoff this season should be refused, as `parse_pro_schedule` already refuses an empty schedule. Pitch §8 makes leaving an Out starter in a kill criterion.
- **Who notices, when:** nobody for (a)–(c). For (d), Eric, when Approve fails.
- **Severity:** missed action.
- **Smallest fix:** in `parse_pro_schedule` and `parse_free_agents`, raise `EspnDataError` for a date outside the season's window (for example, before 1 Aug of the season or after 1 Mar of the next year).

Reproduction (`/tmp/r20815/test_lineup_reads.py`, `test_service_reads.py`, `test_service_cutoff.py`):

```python
def test_date_zero_out_starter_not_benched(tmp_path):
    league = make_league().edit(201, status="OUT")
    net = net_of(league)
    t = next(t for t in net.schedule["settings"]["proTeams"] if t["id"] == 3)
    t["proGamesByScoringPeriod"]["16"][0]["date"] = 0
    lineup(net, tmp_path)
    print("OUT ESPN slots after: 201 ->", league.slots()[201])

def test_dates_in_seconds(tmp_path):
    league = make_league().edit(201, status="OUT")
    net = net_of(league)
    for t in net.schedule["settings"]["proTeams"]:
        for games in t["proGamesByScoringPeriod"].values():
            for g in games:
                g["date"] = g["date"] // 1000
    lineup(net, tmp_path)

def test_one_kickoff_zero_blocks_week(tmp_path):          # service
    rig = T.Rig(tmp_path)
    rig.e.kick_override[30] = 0
    rig.pass_()
    show(rig, "one date 0")

def test_parse_accepts_zero_and_seconds():
    payload = {"settings": {"proTeams": [
        {"id": 1, "proGamesByScoringPeriod": {"17": [{"date": 0}]}},
        {"id": 2, "proGamesByScoringPeriod": {"17": [{"date": 1798995600}]}},
        {"id": 3, "proGamesByScoringPeriod": {"17": [{"date": 1798995600000}]}},
    ]}}
    print("OUT   kickoffs:", parse_pro_schedule(payload, 2026).week_kickoffs(17))

def test_seconds_cutoff_card_then_approve(tmp_path):      # service, apply on
    rig = T.Rig(tmp_path, apply=True)
    for p in rig.e.fa_payload["players"]:
        if "waiverProcessDate" in p:
            p["waiverProcessDate"] //= 1000
    rig.pass_()
    body = rig.relay.posts[0]
    for line in body["body"].splitlines():
        if "utoff" in line or "rocess" in line or "by" in line.lower():
            print("OUT card body |", line)
    print("OUT state after pass:", rig.rec().state)
    print("OUT tap answer:", rig.approve())
    rig.drain()
    print("OUT state after approve:", rig.rec().state, "| posts to ESPN:", rig.e.posts)
```

Output:

```
OUT == RB One is OUT; his team's game date is 0 (every other game at the fixture time)
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT ESPN slots after: 201 -> 2
OUT == every date in epoch SECONDS instead of ms; RB One OUT
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT == one pro team's week-17 game date is 0; every other game 5 days out
OUT one date 0 card: None
OUT   relay cards posted: 0 notices: []
OUT == parse_pro_schedule on dates 0 and in seconds
OUT   kickoffs: {1: 0, 2: 1798995600, 3: 1798995600000}
OUT control body | Decide by Wed 1:00 AM EST; no answer = nothing filed
OUT card body | Decide by Wed 12:36 PM EST; no answer = nothing filed
OUT state after pass: open
OUT tap answer: {'text': 'Not filed: past the cutoff'}
OUT state after approve: expired | posts to ESPN: []
```

(The seconds run's console line was "no NFL kickoff in the next 3 hours; nothing to do"; the harness filters console lines.)

## F9. The lineup and the waiver path answer "which matchup is this week" from two different fields (wrong action, conditional)

- **Where:** `src/audible/autopilot/run.py:446` (`week.matchup_tier(team_id)`, which reads `status.currentMatchupPeriod` per `espn.py:413-416`) against `src/audible/autopilot/waiver_inputs.py:115-119` (`counted_weeks` maps the scoring period through `settings.scheduleSettings.matchupPeriods`). `waiver_run._run_league` uses the first of these.
- **Input:** scoring period 16 with `currentMatchupPeriod` 15 (lagging), and `matchupPeriods` `{15:[15], 16:[16]}`. Eric's period-15 item is `WINNERS_BRACKET` and his period-16 item is `LOSERS_CONSOLATION_LADDER`. RB One is OUT. Whether ESPN ever lags like this is **not verified**.
- **What happens:** the lineup reads `WINNERS_BRACKET` and writes. The waiver path reads the same payload as `LOSERS_CONSOLATION_LADDER` and is read-only.
- **What should happen:** `WRITABLE_PLAYOFF_TIERS` (`espn.py:389-391`): "Anything else is read-only". Pitch §7: "No write in an eliminated league". One payload should give one answer.
- **Who notices, when:** nobody. The write is in a consolation game.
- **Severity:** wrong action (low stakes: a consolation lineup).
- **Smallest fix:** in `_run_league` (and `waiver_run`), take the tier from `matchup_tier_in(team_id, week.matchup_period_of(week.scoring_period) or week.matchup_period)`, the way `counted_weeks` already does.

Reproduction (`/tmp/r20815/test_misc_reads.py`):

```python
def test_lagging_current_matchup_period(tmp_path):
    league = make_league().edit(201, status="OUT")
    w = league.week
    w["status"]["currentMatchupPeriod"] = 15
    w["settings"]["scheduleSettings"] = {"matchupPeriods": {"15": [15], "16": [16]}}
    for item in w["schedule"]:
        if 2 in (item["home"]["teamId"], item["away"]["teamId"]):
            item["playoffTierType"] = "WINNERS_BRACKET" if item["matchupPeriodId"] == 15 else "LOSERS_CONSOLATION_LADDER"
    lw = parse_league_week(copy.deepcopy(w))
    print("OUT   lineup reads tier:", lw.matchup_tier(2), "| waiver path counted_weeks:", counted_weeks(None, lw, 2, 16))
    lineup(Net({league.league_id: league}), tmp_path)
```

Output:

```
OUT   lineup reads tier: WINNERS_BRACKET | waiver path counted_weeks: ((16,), 'LOSERS_CONSOLATION_LADDER')
OUT exit 0
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
```

## F10. The schedule cache keeps a moved game for up to six hours (missed action)

- **Where:** `src/audible/autopilot/run.py:51` (`SCHEDULE_TTL_MS`), `:199-219` (`_schedule_from_json`), `:396-405` (the window check uses the cache before reading any league), and `src/audible/autopilot/lineup.py:92` (a past cached kickoff locks the player even when ESPN reports `lineupLocked: false`).
- **Input:** (a) A cache fetched 2 h ago says pro team 3 kicked off 30 min ago, but the game was postponed and ESPN now says +60 min. RB One is OUT and ESPN's `lineupLocked` is false. (b) A cache fetched 1 h ago says every game is at +4 h, but ESPN now says +60 min. RB One is OUT. The same outcome as (a) follows when ESPN itself keeps a postponed game's original date.
- **What happens:** (a) No write and no notice: RB One reads as locked although ESPN says he is not. (b) The run ends with "no kickoff in 3 h" and never reads the league. The schedule is not re-read in either case.
- **What should happen:** pitch §4, "A run acts when a kickoff is 90 to 45 minutes away" and "rechecked after inactives", which both depend on the real kickoff. ESPN's own lock flag is already read and disagrees with the cache.
- **Who notices, when:** nobody before the game.
- **Severity:** missed action (rare: a game moved within six hours of a fetch).
- **Smallest fix:** when a player's cached kickoff has passed but ESPN reports `lineupLocked: false`, re-read the schedule once (bypassing the cache) and solve again. Shortening the TTL on game days covers (b).

Reproduction (`/tmp/r20815/test_http_cache.py`):

```python
def test_cache_game_postponed_inside_ttl(tmp_path):
    league = make_league().edit(201, status="OUT")
    net = Net({league.league_id: league})
    c = good_cache(NOW_MS - 2 * HOUR, minutes(60))
    c["kickoffs"]["3"]["16"] = minutes(-30)
    write_cache(tmp_path, c)
    lineup(net, tmp_path)
    print("OUT   schedule fetched from ESPN:", net.gets.count("schedule"))

def test_cache_game_moved_earlier_inside_ttl(tmp_path):
    league = make_league().edit(201, status="OUT")
    net = Net({league.league_id: league})
    write_cache(tmp_path, good_cache(NOW_MS - HOUR, minutes(240)))
    lineup(net, tmp_path)
    print("OUT   schedule fetched from ESPN:", net.gets.count("schedule"))
```

Output:

```
OUT == cache fetched 2 h ago says pro team 3 kicks off 30 min AGO; ESPN now says +60 min (game postponed 90 min); RB One (team 3) OUT, lineupLocked false
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT   schedule fetched from ESPN: 0
OUT == cache fetched 1 h ago says every game kicks off in +4 h; ESPN now says +60 min; RB One OUT
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT   schedule fetched from ESPN: 0
```

## F11. `lineupSlotCounts` with string values parses to no starting slots, and the guard is silently off (missed action, silent)

- **Where:** `src/audible/adapters/espn.py:1687-1702` (`_lineup_slot_counts_from`: a non-number count is skipped, and the function raises only when the block is missing or empty).
- **Input:** every `lineupSlotCounts` value is a string (`"1"`, `"2"`, …). RB One is OUT.
- **What happens:** `starting_slot_counts == {}`, so there is nothing to fill. No write, no notice, exit 0.
- **What should happen:** the function's own error says that when lineupSlotCounts can't be read, "roster structure cannot be verified". That should also hold when every entry is unreadable.
- **Who notices, when:** nobody.
- **Severity:** missed action.
- **Smallest fix:** raise the same `EspnDataError` when the parsed map has no slot outside bench/IR with a count above 0.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_slot_counts_as_strings(tmp_path):
    league = make_league().edit(201, status="OUT")
    c = league.week["settings"]["rosterSettings"]["lineupSlotCounts"]
    for k in c:
        c[k] = str(c[k])
    lineup(net_of(league), tmp_path)
```

Output:

```
OUT == lineupSlotCounts values as strings; RB One OUT
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
```

## F12. `appliedTotal` as a string, or `lineupLocked` as a string, is read as a default (wrong action / missed action)

- **Where:** `src/audible/adapters/espn.py:559` (`_number` returns None for a string, which means "no projection") and `:609` (`bool(pool.get("lineupLocked"))`, where `bool("false")` is True).
- **Input:** (a) RB One's week-16 `appliedTotal` is `"14.0"`. (b) RB One is OUT and his `lineupLocked` is `"false"`.
- **What happens:** (a) RB One, healthy and projected 14, is benched as `no projection`. (b) RB One reads as locked and stays in, with no notice.
- **What should happen:** "no projection" is meant for a projection that is absent (pitch §3 B2 measured exactly that). This one is present but typed differently. Pitch §4 and §8 for (b).
- **Who notices, when:** (a) Eric, from the notice after the write. (b) nobody.
- **Severity:** (a) wrong action. (b) missed action.
- **Smallest fix:** in `week_projection` and `parse_roster_entries`, raise `EspnDataError` when `appliedTotal` is present but not a number, or `lineupLocked` is present but not a bool.

Reproduction (`/tmp/r20815/test_lineup_reads.py`):

```python
def test_projection_as_string(tmp_path):
    league = make_league().edit(201, proj="14.0")
    lineup(net_of(league), tmp_path)

def test_locked_as_string_false(tmp_path):
    league = make_league().edit(201, status="OUT")
    league.entry(201)["playerPoolEntry"]["lineupLocked"] = "false"
    lineup(net_of(league), tmp_path)
```

Output:

```
OUT == RB One's week-16 appliedTotal is the string '14.0'
OUT exit 0
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
OUT   | Fixture RB One: RB -> BENCH (guard: Fixture RB One no projection)
OUT   | Fixture RB Three: BENCH -> RB (guard: Fixture RB One no projection)
OUT STOP None
OUT == RB One OUT, his lineupLocked is the string 'false'
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
```

## F13. Projections in another unit shrink both gain bars a hundredfold (wrong action, low)

- **Where:** `src/audible/autopilot/lineup.py:34` (`MIN_GAIN = 0.5`) and `src/audible/autopilot/waivers.py:32` (`MIN_WAIVER_GAIN = 300` hundredths), both applied to `appliedTotal` as read. Nothing checks how large a projection is.
- **Input:** WR Four (bench) at 10.3 against FLEX WR Three at 10.0, a 0.3-point gain under `MIN_GAIN`. Then the same week with every `appliedTotal` ×100. In the waiver service, every roster and free-agent `appliedTotal` ×100.
- **What happens:** the control writes nothing. The ×100 run writes the swap with reason "+30.0 pts". The waiver card's links carry gains of 60000 and 45000 hundredths.
- **What should happen:** the `MIN_GAIN` comment says "a projection-only change smaller than this is noise from ESPN's rounding, and a write is never free".
- **Who notices, when:** Eric, if the "+30.0 pts" reasons look wrong to him.
- **Severity:** wrong action (low: needs a unit change).
- **Smallest fix:** in `week_projection`, raise `EspnDataError` for a weekly projection outside a plausible range (for example, |x| > 100).

Reproduction (`/tmp/r20815/test_http_cache.py`, `test_service_reads.py`):

```python
def test_points_hundredths_lineup(tmp_path):
    league = make_league().edit(304, proj=10.3)
    lineup(Net({league.league_id: league}), tmp_path / "a")
    league = make_league().edit(304, proj=10.3)
    for t in league.roster["teams"]:
        for e in t["roster"]["entries"]:
            for s in e["playerPoolEntry"]["player"]["stats"]:
                s["appliedTotal"] = round(s["appliedTotal"] * 100, 6)
    lineup(Net({league.league_id: league}), tmp_path / "b")
```

Output:

```
OUT == control: WR Four (bench, 6.0) set to 10.3 vs FLEX WR Three 10.0: gain 0.3 < 0.5
OUT exit 0
OUT posts []
OUT relay []
OUT STOP None
OUT == same, every appliedTotal x100
OUT exit 0
OUT posts [[(303, 23, 20), (304, 20, 23)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
OUT   | Fixture WR Three: FLEX -> BENCH (projection: +30.0 pts)
OUT   | Fixture WR Four: BENCH -> FLEX (projection: +30.0 pts)
OUT == FA and roster appliedTotal sent x100; gain bar is MIN_WAIVER_GAIN=300 hundredths
OUT x100 card: ('open', 1798610400000)
OUT   links: [('Adam Add', 60000), ('Bob Back', 45000)]
```

---

## Checked, holds

The ten situations of the brief, in order. Every item was run (outputs are in Appendix B). "Holds" means the pass stops with a named error or a notice, or it reaches the documented safe end.

**(1) Fields missing, null, empty, or of another type**
1. `status.latestScoringPeriod` as a string: `EspnDataError` "no status.latestScoringPeriod", notice `error EspnDataError`, exit 1. Holds.
2. `lineupSlotCounts` missing: `EspnDataError`, notice. Holds. (All values strings: F11.)
3. mRoster team `id` as a string `"2"`: `EspnDataError` "roster read has no team 2", notice. Holds.
4. League read with no `teams[]`: notice "no team for this cookie". Holds.
5. My `roster.entries` `[]`: nothing to move, nothing written. Holds (no wrong write; the read itself is not flagged).
6. `proTeamId` missing on a starter: read as a bye and benched. This is by design (`solve_lineup` docstring: "reads as a bye, which benches him rather than starting a player we know nothing about"). Holds.
7. `playerPoolEntry.player` missing on a starter: benched by the same rule. The notice names him by id (`201: RB -> BENCH (guard: 201 bye)`). Holds by design; the "bye" wording is cosmetic.
8. Projection `0.0` against no row: `projected 0` against `no projection`. Both are guarded, both benched. Holds.
9. `appliedTotal` null or missing, `scoringPeriodId` as a string, `stats` null: each reads as no projection (guarded). Holds.
10. Free agents: `onTeamId` missing reads as unrostered, as documented. `onTeamId` `"0"`, `3`, status `ONTEAM`, an unknown status, or a missing status: all left out. A `waiverProcessDate` string gives `None`, so no card (`chain` posts none without a cutoff). Holds.
11. Transactions: a transaction id as an int becomes a string, a `teamId` string gives None, a `playerId` string drops the item, and an item with a null id is skipped. Read-back requires `type == "WAIVER"` and the add/drop items, so any of these leads to "not listed", then STOP-CLAIMS. Holds (safe end).
12. `waiverRank` as a string gives None, so "every other team ahead" (the documented pessimistic answer). Holds.
13. `matchupPeriods` values as strings: the map is empty and `counted_weeks` falls back to `(week,)` with the current period's tier. Holds as documented.

**(2) Unknown ids and types**
14. Unknown lineup slot id with a count (slot 7, count 1): no player is eligible, the slot stays empty, nothing is written. Holds.
15. A player parked in an unknown slot (7): never moved. His position's empty starting slot is filled from the bench (`RB Three: BENCH -> RB`). Holds: the slot really is empty.
16. Unknown position id: the solver ignores position. Waivers pair adds and drops by equal `defaultPositionId`, so an unknown id only pairs with the same id. Holds.
17. Unknown transaction type (`WAIVER_SOMETHING_NEW`): parsed as text, and read-back then rejects "type …" and sets STOP-CLAIMS. Holds.
18. Unknown injury status: F4. Unknown tier: F3.

**(3) Statuses that come and go near kickoff**
19. OUT, INJURY_RESERVE, SUSPENSION, DOUBTFUL: guarded (control and test suite). QUESTIONABLE: started and named once a week. A null status reads as healthy, by design for D/STs (pitch §11 B3). Holds. Status flipping between runs: each run reads fresh, and the guard is re-applied while the player is unlocked. Holds.

**(4) Kickoffs**
20. A Wednesday game (Wed 18:00Z, run at 16:30Z) and a Saturday game (Sat 21:30Z, run at 20:00Z): the guard writes. Holds.
21. A game moved Sunday to Saturday and read fresh: the guard writes at the new time. Holds. (Inside the cache's six hours: F10.)
22. A game with no time yet: F1. A time of 0 or in seconds: F8. A postponed game: F10.

**(5) Stat rows**
23. Only the actual row (`statSourceId 0`), only the season total (`statSplitTypeId 0`), only last season's week, only another week, an unknown split type: each is ignored (None, or the right row). An actual 0.0 listed before the projection: the projection is used. Holds. (Two projection rows: F7.)

**(6) Decimals**
24. Hundredths are compared as integers (`round(x*100)`), and a 0.3 gain is dropped under `MIN_GAIN` (control in F13). A negative projection is guarded as `projected 0` (the wording is cosmetic). Holds. (Another unit: F13.)

**(7) Roster size, empty slot, two rosters**
25. An empty starting slot is filled from the bench (item 15). Holds.
26. A player listed twice on my roster: the POST carries the duplicate item and the run ends in STOP (`… between the write and its read-back`). The fake raised on the stale from-slot; real ESPN's answer is unknown, but any refusal also gives STOP. Holds (safe end).
27. My starter also listed on another team's roster: my lineup is unaffected, and the guard writes normally. Holds.

**(8) HTTP answers on the reads** (league week, mRoster, pro schedule; RB One OUT in each)
28. 200 with an error body: `EspnDataError` in all three, with a notice. Holds.
29. 200 with an HTML page, or a cut-off body: `JSONDecodeError`, notice, no write. Holds.
30. 302 to a login page: httpx does not follow it, `raise_for_status` raises `HTTPStatusError`, notice `error HTTPStatusError`, no write. Holds. (The notice does not say "renew cookies", but pitch §7 promises that text only for a 401.)
31. 401 and 403: `ESPN 401 for espn_davis_drive: renew cookies`, exit 0, no write. Holds.
32. 429: `HTTPStatusError`, notice, no write. No retry, by design. Holds.
33. 200 with a JSON list: mRoster gives `EspnDataError` "not a JSON object", while the league week and the schedule give `AttributeError`. Both notify and write nothing. Holds. The write and its read-back are in the earlier review (its "Checked, holds" item 10).

**(9) The autopilot's own cache** (`schedule-<season>.json`)
34. A file cut short, `null`, for another season, or with `fetched_at_ms` in the future (the clock went back): each is refused, the schedule is re-read from ESPN once, and the guard writes. Holds.
35. A cache file whose `kickoffs` is `{}` is accepted, and the run then idles. That skips the "no games" refusal the live parse applies. But the code only ever writes this file from a parsed `ProSchedule`, which cannot be empty, so this is unreachable from the code's own writers. Holds.
36. **No write uses an answer from `cache.py`:** the autopilot imports no `JsonCache`, `get_stale` or `get_season_*` (`grep` over `src/audible/autopilot/` finds none). With `JsonCache.get/get_stale/set/age_s` patched to raise, the lineup pass still reads, writes and reads back normally. Holds.

**(10) Playoff settings**
37. A matchup period of two scoring periods (`16:[16,17]`): `matchup_period_of(17) == 16`, `counted_weeks(16) == (16, 17)`, and the guard writes in week 16. Holds; the earlier review covered the second week. (Current period against the mapping: F9.)

Not reached: none.

---

## Appendix A: harness (`/tmp/r20815/conftest.py`, `/tmp/r20815/h.py`)

```python
"""Throwaway: cookie env + paths for reproductions against the real code. Never committed."""
import sys
sys.path.insert(0, "/work/tests/autopilot")
import pytest
from autopilot_fakes import RELAY_URL, S2_A, S2_B, SWID_A, SWID_B


@pytest.fixture(autouse=True)
def cookies(monkeypatch):
    monkeypatch.setenv("ESPN_SWID", SWID_A)
    monkeypatch.setenv("ESPN_S2", S2_A)
    monkeypatch.setenv("ESPN_SWID_ESPN2", SWID_B)
    monkeypatch.setenv("ESPN_S2_ESPN2", S2_B)
    monkeypatch.setenv("AUDIBLE_NOTIFY_URL", RELAY_URL)
```

```python
"""Throwaway harness: run the real lineup pass over the repo's fakes and print what it did."""
import json
from pathlib import Path
from autopilot_fakes import NOW, Net, make_league
from audible.autopilot.run import LineupOptions, run_lineup


def lineup(net, state: Path, now=NOW, apply=True, league="espn_davis_drive"):
    code = run_lineup(
        LineupOptions(leagues=(league,), apply=apply, state_dir=state, now=now),
        transport=net.espn, news_transport=net.news_transport,
        notify_transport=net.relay_transport, sleep=lambda _s: None,
    )
    stop = state / "STOP"
    print("OUT exit", code)
    print("OUT posts", [[(i["playerId"], i["fromLineupSlotId"], i["toLineupSlotId"])
                         for i in b["items"]] for _, b in net.posts])
    print("OUT relay", [r.splitlines()[0] for r in net.relay])
    for r in net.relay:
        for line in r.splitlines()[2:]:
            print("OUT   |", line)
    print("OUT STOP", stop.read_text().splitlines()[0] if stop.exists() else None)
    print("OUT unexpected", net.unexpected)
    return code
```

Helpers used above: `net_of(league) = Net({league.league_id: league})`; `_stats(league, pid)` returns that entry's `player.stats` list. `show(rig, label)` (service) prints the card state and cutoff, the relay posts and notices, and the `no-card` log rows. `Wrap` (HTTP shapes) answers one view list with a scripted `httpx.Response` and passes everything else to `Net`. `good_cache(fetched, kick)` builds a valid `schedule-2026.json` with every team at `kick` in week 16.

```python
class Wrap:
    """Net, except one read (by view list) answers *resp*."""
    def __init__(self, net, views, resp):
        self.net, self.views, self.resp = net, views, resp
        self.espn = httpx.MockTransport(self.h)
        self.news_transport, self.relay_transport = net.news_transport, net.relay_transport
        self.posts, self.relay, self.unexpected = net.posts, net.relay, net.unexpected

    def h(self, request):
        if request.url.host == "lm-api-reads.fantasy.espn.com" and request.url.params.get_list("view") == self.views:
            return self.resp(request)
        return self.net._espn(request)

ANSWERS = {
    "200 error body": lambda r: httpx.Response(200, json={"messages": ["Unable to process"], "details": [{"code": "GENERAL"}]}),
    "200 html": lambda r: httpx.Response(200, text="<!DOCTYPE html><html>Sign in</html>", headers={"content-type": "text/html"}),
    "302 to login": lambda r: httpx.Response(302, headers={"location": "https://www.espn.com/login"}),
    "401": lambda r: httpx.Response(401, json={"messages": ["no"]}),
    "403": lambda r: httpx.Response(403, json={"messages": ["no"]}),
    "429": lambda r: httpx.Response(429, text="Too Many Requests"),
    "cut-off body": lambda r: httpx.Response(200, content=b'{"teams": [{"id": 2, "roster": {"entr', headers={"content-type": "application/json"}),
    "200 []": lambda r: httpx.Response(200, json=[]),
}
VIEWS = {"league week": ["mTeam", "mSettings", "mStatus", "mMatchupScore"],
         "roster": ["mRoster"], "schedule": ["proTeamSchedules_wl"]}

@pytest.mark.parametrize("what", list(VIEWS))
@pytest.mark.parametrize("answer", list(ANSWERS))
def test_read_answers(tmp_path, what, answer):
    league = make_league().edit(201, status="OUT")
    lineup(Wrap(Net({league.league_id: league}), VIEWS[what], ANSWERS[answer]), tmp_path)

def good_cache(fetched_ms, kick_ms):
    return {"season": 2026, "fetched_at_ms": fetched_ms,
            "kickoffs": {str(t): {"16": kick_ms} for t in range(1, 17)} | {"17": {}}}

def test_no_write_uses_cache_py(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("cache.py used")
    for name in ("get", "get_stale", "set", "age_s"):
        monkeypatch.setattr(cache_mod.JsonCache, name, boom)
    league = make_league().edit(201, status="OUT")
    lineup(Net({league.league_id: league}), tmp_path)
```

## Appendix B: outputs of the "Checked, holds" runs

HTTP shapes (items 28–33). Each line is `<read> <answer>: exit / ESPN writes / notice / STOP`:

```
league week 200 error body: exit 1 / posts [] / 'error EspnDataError' (no status.latestScoringPeriod) / STOP None
roster      200 error body: exit 1 / posts [] / 'error EspnDataError' (roster read has no team 2) / STOP None
schedule    200 error body: exit 1 / posts [] / 'error EspnDataError' (pro schedule has no games) / STOP None
league week|roster|schedule 200 html:      exit 1 / posts [] / 'error JSONDecodeError' / STOP None
league week|roster|schedule 302 to login:  exit 1 / posts [] / 'error HTTPStatusError' / STOP None
league week|roster|schedule 401:           exit 0 / posts [] / 'ESPN 401 for espn_davis_drive: renew cookies' / STOP None
league week|roster|schedule 403:           exit 0 / posts [] / 'ESPN 401 for espn_davis_drive: renew cookies' / STOP None
league week|roster|schedule 429:           exit 1 / posts [] / 'error HTTPStatusError' / STOP None
league week|roster|schedule cut-off body:  exit 1 / posts [] / 'error JSONDecodeError' / STOP None
league week 200 []: exit 1 / posts [] / 'error AttributeError' / STOP None
roster      200 []: exit 1 / posts [] / 'error EspnDataError' (not a JSON object) / STOP None
schedule    200 []: exit 1 / posts [] / 'error AttributeError' / STOP None
```

(This is a condensed form of 24 parametrised runs. Each printed `OUT exit …`, `OUT posts []`, `OUT relay ['Audible <league>: …']`, `OUT STOP None`.)

Schedule cache (item 34–36):

```
OUT == schedule-2026.json is cut short; RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT   schedule fetched from ESPN: 1
OUT == schedule-2026.json is null; RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT   schedule fetched from ESPN: 1
OUT == schedule-2026.json is another season; RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT   schedule fetched from ESPN: 1
OUT == schedule-2026.json is clock went back (fetched 1 h in the future); RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT   schedule fetched from ESPN: 1
OUT == schedule-2026.json is kickoffs {}; RB One OUT
OUT posts []
OUT relay []
OUT   schedule fetched from ESPN: 0
OUT == JsonCache.get/get_stale/set raise; RB One OUT (lineup write must still happen)
OUT exit 0
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT relay ['Audible <league>: 2 lineup moves made, week 16']
OUT STOP None
```

Fields, ids, rosters (items 1–17, 25–27):

```
OUT == status.latestScoringPeriod is the string '16'          -> exit 1, relay ['… error EspnDataError']
OUT == settings.rosterSettings.lineupSlotCounts missing       -> exit 1, relay ['… error EspnDataError']
OUT == mRoster's team id is the string '2'                    -> exit 1, relay ['… error EspnDataError']
OUT == league read has no teams[]                             -> exit 0, relay ['… no team for this cookie in espn_davis_drive']
OUT == my roster.entries is []                                -> exit 0, posts [], relay []
OUT == RB One has no proTeamId                                -> posts [[(201, 2, 20), (203, 20, 2)]], '(guard: Fixture RB One bye)'
OUT == RB One's playerPoolEntry.player is missing             -> posts [[(201, 2, 20), (203, 20, 2)]], '201: RB -> BENCH (guard: 201 bye)'
OUT == RB One projected 0.0                                   -> posts [[(201, 2, 20), (203, 20, 2)]], '(guard: Fixture RB One projected 0)'
OUT == RB One with no week-16 row                             -> posts [[(201, 2, 20), (203, 20, 2)]], '(guard: Fixture RB One no projection)'
OUT == lineupSlotCounts gains slot 7 (OP) count 1             -> exit 0, posts [], relay []
OUT == RB One OUT and parked in slot 7                        -> posts [[(203, 20, 2)]], 'Fixture RB Three: BENCH -> RB (projection: +9.0 pts)'
OUT == my roster lists RB Three (203, bench) twice; RB One OUT -> exit 3, posts [[(201, 2, 20), (203, 20, 2), (203, 20, 2)]],
       STOP '… espn_davis_drive AssertionError between the write and its read-back'
OUT == RB One (201) also listed on team 5's roster; RB One OUT -> exit 0, posts [[(201, 2, 20), (203, 20, 2)]]
```

Parsers (items 9–13, 17, 23):

```
OUT   only the actual (source 0) row: week_projection -> None
OUT   only the season total (split 0): week_projection -> None
OUT   only last season's week-16: week_projection -> None
OUT   only week 15: week_projection -> None
OUT   actual 0.0 listed before projection 14.0: week_projection -> 14.0
OUT   split 2 row (unknown split) 99.0 + projection: week_projection -> 14.0
OUT   appliedTotal null: week_projection -> None
OUT   appliedTotal missing: week_projection -> None
OUT   scoringPeriodId string: week_projection -> None
OUT   stats null: week_projection -> None
OUT   projection then duplicate 0.0: week_projection -> 14.0
OUT   as recorded: read=1 agents=1 status=WAIVERS process_ms=None
OUT   onTeamId missing: read=1 agents=1 status=WAIVERS process_ms=None
OUT   onTeamId '0' (string): read=0 agents=0
OUT   onTeamId 3 (rostered): read=0 agents=0
OUT   status 'ONTEAM': read=0 agents=0
OUT   status unknown 'WAIVERS_PENDING': read=0 agents=0
OUT   status missing: read=0 agents=0
OUT   waiverProcessDate string: read=1 agents=1 status=WAIVERS process_ms=None
OUT    Transaction(id='t1', team_id=2, type='WAIVER_SOMETHING_NEW', status='PENDING', execution_type='EXECUTE', related_id=None, proposed_ms=None, process_ms=None, items=(TransactionItem(player_id=9001, type='ADD', from_team=None, to_team=2),))
OUT    Transaction(id='7', team_id=None, type='WAIVER', status='PENDING', execution_type='EXECUTE', related_id=None, proposed_ms=None, process_ms=None, items=())
OUT   waiver teams, rank as string: (WaiverTeam(team_id=2, waiver_rank=None, acquisitions=None),)
OUT == matchupPeriods values as strings {"16": ["16","17"]}
OUT   matchup_periods: {} counted_weeks(16): ((16,), 'NONE')
```

Days and playoff periods (items 20, 21, 37):

```
OUT == Wednesday game: now Wed 16:30Z, RB One's team kicks off Wed 18:00Z; RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT == Saturday game: now Sat 20:00Z, RB One's team kicks off Sat 21:30Z; RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT == game moved Sun->Sat, schedule read fresh (no cache file): now Sat 20:00Z, RB One's team kicks off Sat 21:30Z; RB One OUT
OUT posts [[(201, 2, 20), (203, 20, 2)]]
OUT == matchupPeriods {15:[15], 16:[16,17]}, scoring 16, current 16, WINNERS_BRACKET; RB One OUT
OUT   matchup_period_of(17): 16 counted_weeks(16): ((16, 17), 'WINNERS_BRACKET')
OUT posts [[(201, 2, 20), (203, 20, 2)]]
```
