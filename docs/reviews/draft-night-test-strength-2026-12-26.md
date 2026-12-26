# Do draft night's tests bite? (2026-12-26)

**Commit reviewed: `57fbbd763dc059171c6e2f7fe75ced70d749ddb5`** (`57fbbd7`, branch `lanes/q21100`, `refs/lanes/base`). Nothing was fixed and no test was added to the repository; every break and every test below was made in throw-away copies of the repository under `/tmp`. No ESPN, Sleeper, Discord or other service was contacted (the tests' own fakes and `httpx.MockTransport` stood in for all of them). League names, ids, people and claims in this file are placeholders (`league_a`, `league_b`, "the owner") or invented (`p001`, `Sam Madeup`, `a-test-token`); no id, cookie or token of a real account is in it, and none was read from a fixture to write it.

## Result

**246 deliberate breaks, one at a time, in the eight groups of the brief, none left unreached.** 145 turned the near tests red, 17 more were green near but red under the whole suite, 0 hung, and **84 stayed green under the whole suite**. Of those, **66 are confirmed gaps** (the break changes an answer, an action or a message on an input that can happen, and a short test passes on today's code and fails on the break) and 18 change nothing anyone can see (each with its reason, below).

The 66 gap breaks fall into **61 findings** (19 wrong action, 13 missed action, 21 wrong report, 8 cosmetic).

**Findings in the code as it is: one** (F-00, a cache manifest of the wrong shape answers `/healthz` with 500, against its own docstring). Everything else is in what the tests check, not in what the code does.

| group | breaks | red (near) | red (whole only) | hung | green: gap | green: no visible change |
|---|---:|---:|---:|---:|---:|---:|
| 1. picks from Sleeper and ESPN | 32 | 24 | 0 | 0 | 6 | 2 |
| 2. whose turn, which seat, the snake | 36 | 20 | 2 | 0 | 13 | 1 |
| 3. the draft restored after a restart, what is written and when | 33 | 24 | 0 | 0 | 5 | 4 |
| 4. who is taken off the board | 19 | 4 | 3 | 0 | 11 | 1 |
| 5. advice and state sent to the page | 37 | 18 | 5 | 0 | 12 | 2 |
| 6. the MCP answers | 37 | 26 | 2 | 0 | 5 | 4 |
| 7. the caches and snapshots | 31 | 23 | 0 | 0 | 5 | 3 |
| 8. which routes write, and what each refuses | 21 | 6 | 5 | 0 | 9 | 1 |
| **all** | **246** | **145** | **17** | **0** | **66** | **18** |

What stands out, in the order it matters on the night:

1. **The Sleeper picks-only poll** (11 of 12 polls) can deliver nothing and every test stays green (F-01). **A restart can bring back an undone hand pick** (F-02) and **the server never restores the file it saved** unless the lifespan runs (F-20). **The first draft in the list is never checked to be the newest** (F-03).
2. **The name match** (`draft/espn_ids.py`) is the code the module docstring says must never guess, and no test builds an ambiguous pair, a Washington defence or a catalog that disagrees with the pool (F-04, F-05, F-06).
3. **The seat**: a body that reorders the pick order mid-draft (F-07), a pick order redrawn before it (F-08), a seat outside the league on the Sleeper path (F-19) and the `--user` login name (F-25) have no test; the ESPN versions of some do.
4. **The routes and the token**: nothing tests that a configured `MCP_AUTH_TOKEN` reaches the route (F-16, F-17, F-18) or that a dead feed leaves `/healthz` at 200 (F-24).
5. **What the page and the tools say** has many single-boundary or single-field gaps (the round at the last pick of a round, the pick before mine, a run of exactly five, `undo` after a reload).

Severity classes are the brief's: *wrong action* (the owner would act on, or the system would keep, something false), *missed action* (something that should happen or show does not), *wrong report* (a number, label or notice says something false), *cosmetic*. Worst first inside each class. Line numbers are in commit `57fbbd7`. "Observed" marks an output copied from the failing test run.

## F-00. The code as it is: a cache manifest of the wrong shape answers `/healthz` with 500

`FrameCache.manifest()` (`src/audible/adapters/cache.py`, `manifest`) catches `json.JSONDecodeError` and `OSError` and says in its test (`test_datacache.py`) that an unreadable manifest is "treated as absent". A manifest that is **valid JSON of another shape** is not covered: `CacheEntry.from_json` and `raw.items()` raise on it. `/healthz` calls `cache_summary()` unguarded.

```text
manifest.json  {"a": {}}                   -> KeyError 'key'
manifest.json  []                           -> AttributeError: 'list' object has no attribute 'items'
manifest.json  {"a": null}                 -> TypeError: 'NoneType' object is not subscriptable
manifest.json  {"a": {"key":"a","rows":"x"}} -> ValueError: invalid literal for int() with base 10: 'x'
GET /healthz with manifest.json = []       -> 500 Internal Server Error   (observed, TestClient)
```

- **Input that can happen:** a manifest edited by hand, or written by another version of the code. (A write that is cut off is covered; `put()` writes through a temporary file.)
- **Who notices:** Haven's readiness probe, at the first probe after the file appears; `put()` would raise too, so `refresh-data` stops writing. Severity: wrong report (low likelihood). No fix was made.

## Gaps, worst first

| # | severity | break(s) | one line |
|---|---|---|---|
| F-01 | wrong action | G4-19 | A Sleeper poll that asks for picks only delivers none |
| F-02 | wrong action | G3-17 | An undone hand mark is not saved, so it comes back after a restart |
| F-03 | wrong action | G1-06 | The oldest draft of the league is taken instead of the newest |
| F-04 | wrong action | G4-07, G4-18, G4-08 | The name match guesses between two players of one name |
| F-05 | wrong action | G4-01 | The name-match supplement overwrites the catalog's own answer |
| F-06 | wrong action | G4-06, G4-11 | A team defence is not matched (WSH vs WAS; D/ST keyed on the wrong field) |
| F-07 | wrong action | G2-25 | A reordered ESPN body moves the seat in the middle of the draft |
| F-08 | wrong action | G2-23 | The seat does not follow a pick order redrawn before the draft |
| F-09 | wrong action | G1-16 | A hand pick is numbered from the count of synced picks, not their last number |
| F-10 | wrong action | G5-27 | `undo` names the first hand pick, not the last |
| F-11 | wrong action | G5-22 | The page's call measures tier cliffs over players already taken |
| F-12 | wrong action | G5-38 | The page's call is handed no slack, so roster need never binds there |
| F-13 | wrong action | G5-32 | A hybrid who fits the open slot is said to fill no need |
| F-14 | wrong action | G1-04 | A pick by a team the pick order does not know is credited to seat 1 |
| F-15 | wrong action | G7-30, G7-31 | The Sleeper adapter could send a POST and nothing would say |
| F-16 | wrong action | G8-11, G8-17 | A configured MCP bearer token is not applied |
| F-17 | wrong action | G8-12 | `serve` never reads `MCP_AUTH_TOKEN` |
| F-18 | wrong action | G8-18 | An empty bearer token is accepted |
| F-19 | wrong action | G2-13 | A Sleeper `draft_order` seat outside the league is used instead of the pin |
| F-20 | missed action | G3-31 | The server never restores the saved draft at startup |
| F-21 | missed action | G4-02 | A failing ESPN pool read stops the bridge, so no pick is ever translated |
| F-22 | missed action | G2-34 | No SWID cookie: the team lookup raises instead of leaving the seat unresolved |
| F-23 | missed action | G3-11 | A state file with a key missing stops the cockpit at startup |
| F-24 | missed action | G8-06 | A dead feed fails `/healthz`, and Haven pulls the page |
| F-25 | missed action | G2-17 | `--user` with the login name no longer finds the user |
| F-26 | missed action | G2-19 | A lower-case SWID no longer finds the owner's team |
| F-27 | missed action | G2-26 | An unresolved Sleeper seat is asked for only once a minute |
| F-28 | missed action | G7-06 | The players catalog is served from disk at any age |
| F-29 | missed action | G7-02 | A cut-off cache manifest raises |
| F-30 | missed action | G8-20 | The news poller is never started |
| F-31 | missed action | G5-17 | A player priced exactly at the market cutoff is not served to the page |
| F-32 | missed action | G2-22 | A Sleeper draft object without rounds sets the rounds to 18 |
| F-33 | wrong report | G1-27 | A failed poll stamps `last_success`: a dead feed reads `live` |
| F-34 | wrong report | G2-07 | The pick before mine is told as my clock for the rival-pick count |
| F-35 | wrong report | G2-11 | A seat one past the league is accepted |
| F-36 | wrong report | G2-28 | The round number is one too high at the last pick of every round |
| F-37 | wrong report | G2-30 | The next hand mark is announced for the pick already made |
| F-38 | wrong report | G2-31 | The pin reported beside the live seat is the config's, not the operator's |
| F-39 | wrong report | G1-10 | One pick undone counts as a delivery and resets the silence clock |
| F-40 | wrong report | G6-12 | `draft_status` says "on the clock" one pick early |
| F-41 | wrong report | G6-15 | `best_available(position=...)` filters the served slice, not every available player |
| F-42 | wrong report | G6-04 | A typed team code is searched inside player names |
| F-43 | wrong report | G6-05 | The exact spelling without spaces no longer comes before a longer name |
| F-44 | wrong report | G6-06 | A partial name typed with other spacing finds nobody |
| F-45 | wrong report | G5-11 | A run of exactly five is called medium |
| F-46 | wrong report | G5-12 | A QB run in a one-QB league is called a SUPERFLEX run |
| F-47 | wrong report | G5-26 | The run window holds nine picks, not ten |
| F-48 | wrong report | G5-34 | A paused draft reads as not started |
| F-49 | wrong report | G5-07 | The data-age line calls exactly 7.0 days stale |
| F-50 | wrong report | G8-07 | `/healthz` answers 200 for an empty board |
| F-51 | wrong report | G8-09 | `/healthz` says `network` when everything came from disk |
| F-52 | wrong report | G7-16 | An empty answer is counted as read from disk |
| F-53 | wrong report | G3-10 | An old state file's first-seen times are restamped at the restart |
| F-54 | cosmetic | G5-15 | ESPN rank 61 is not marked confident |
| F-55 | cosmetic | G5-18 | A position serves 31 rows, not 30 |
| F-56 | cosmetic | G1-32 | A locked Sleeper seat is derived again every metadata poll |
| F-57 | cosmetic | G4-05 | The "no board row" warning repeats on every poll |
| F-58 | cosmetic | G4-12 | The id bridge is rebuilt on every translation |
| F-59 | cosmetic | G4-14 | The bridge is not warmed when the sync is built |
| F-60 | cosmetic | G3-33 | `stop()` does not tell the poll loop to stop |
| F-61 | cosmetic | G8-15 | A start-failure reason has no length cap |

Each entry: where; the break as a two-line diff; the input; what the code as it is does and what the broken code does; who would notice and when; the run that stayed green; the test. Every test below was run in a scratch copy as `tests/test_gap_*.py`, using the repository's own fixtures (`sleeper_config`, `espn_config`, `rig`, `feed`, `slate`, `pk`, `_board_of`, `_entry` as imported at the top of each file in the appendix); it passes on the untouched copy and fails with the break applied (66 break/test pairs, all checked one by one).

### F-01. A Sleeper poll that asks for picks only delivers none — wrong action

**Break G4-19** — `draft/sync.py:126`: Sleeper: a picks-only poll delivers no picks

```diff
-                draft_id=draft_id, picks=parse_picks(self._adapter.get_draft_picks(draft_id))
+                draft_id=draft_id, picks=[]
```

- **Input.** Once the seat is resolved, eleven of every twelve Sleeper polls are picks-only (`want_meta=False`); the draft object is read once a minute. The feed has 40 picks; the session holds 40.
- **Code as it is.** `update.picks` holds the 40 picks; every pick the room makes shows within one 5-second poll.
- **With the break.** `update.picks == []`. The session holds 40 synced picks, so `_hold` takes the empty list for a bad answer and keeps the old slate: a pick made in the room reaches the board only on the once-a-minute metadata poll (observed in the gap test: `assert [] == ['p001']`).
- **Who notices, when.** The owner, on the clock, up to a minute after a rival's pick: the player is still on the board, still `grab_now`, still in `recommend`. Every draft night, from pick 1.
- **Severity.** wrong action.
- **The run that stayed green.** G4-19: near set (group 4, 8 files) exit 0 in 9.8 s; whole suite exit 0 in 168.6 s.
- **Test** (passes on the code as it is, fails on G4-19):

```python
def test_gap_G4_19_a_picks_only_poll_delivers_the_picks(sleeper_config) -> None:
    from audible.draft.sync import SleeperSync

    class Adapter:
        def get_draft_picks(self, draft_id):
            return [{"player_id": "p001", "pick_no": 1, "round": 1, "draft_slot": 1}]

    update = SleeperSync(sleeper_config, adapter=Adapter()).poll(
        "d1", want_meta=False, slot_locked=True)
    assert [p.player_id for p in update.picks] == ["p001"]
```

### F-02. An undone hand mark is not saved, so it comes back after a restart — wrong action

**Break G3-17** — `draft/service.py:1035`: undo_taken: an undo is not saved

```diff
-        self.save()
+(line removed)
```

- **Input.** The owner marks `p001` by hand (feed is lagging), taps Undo, and the cockpit restarts (deploy, crash, node move) before the next poll or mark.
- **Code as it is.** The file on disk holds no hand pick; after the restart `p001` is on the board.
- **With the break.** The file still holds `p001` as a hand pick (observed: `manual_picks` has one `Pick(pick_no=1, ..., player_id='p001', source='manual')` after the restart). The player the owner undid is off the board again, and the clock is one pick ahead.
- **Who notices, when.** The owner, after the next restart: a player taken back is missing from the board, and the clock reads one pick too far.
- **Severity.** wrong action.
- **The run that stayed green.** G3-17: near set (group 3, 7 files) exit 0 in 20.1 s; whole suite exit 0 in 144.5 s.
- **Test** (passes on the code as it is, fails on G3-17):

```python
def test_gap_G3_17_an_undo_survives_a_restart(tmp_path, sleeper_config) -> None:
    from test_server import _entry
    from audible.draft.board import DraftBoard

    first = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    first.board = DraftBoard(sleeper_config.key, [_entry(i) for i in range(1, 30)])
    first.session.slot, first.session.slot_source = 4, "override"
    assert first.mark_taken("p001") is True
    assert first.undo_taken("p001") == "p001"
    second = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    second.restore()
    assert second.session.manual_picks == []
```

### F-03. The oldest draft of the league is taken instead of the newest — wrong action

**Break G1-06** — `draft/sync.py:107`: Sleeper: the OLDEST draft of the league is taken

```diff
-return str(drafts[0]["draft_id"])
+return str(drafts[-1]["draft_id"])
```

- **Input.** `get_league_drafts` answers two drafts, most recent first: `d-new`, `d-old` (a mock or a recreated draft earlier in the year). No `--draft-id` is given: `serve` is started the way the runbook says.
- **Code as it is.** `poll(None, ...)` returns `draft_id == 'd-new'`.
- **With the break.** `draft_id == 'd-old'` (observed). The cockpit polls last year's or the mock's picks all night and shows them as the draft.
- **Who notices, when.** The owner at the start of the draft: the picks are those of another draft, the clock is wrong, and nothing says so (`status` of the old draft reads `complete`).
- **Severity.** wrong action.
- **The run that stayed green.** G1-06: near set (group 1, 10 files) exit 0 in 22.6 s; whole suite exit 0 in 166.6 s.
- **Test** (passes on the code as it is, fails on G1-06):

```python
def test_gap_G1_06_the_newest_draft_of_the_league_is_taken(sleeper_config) -> None:
    class Adapter:
        def get_league_drafts(self, league_id):  # Sleeper: most recent first
            return [{"draft_id": "d-new"}, {"draft_id": "d-old"}]

        def get_draft(self, draft_id):
            return {"status": "pre_draft", "type": "snake", "settings": {"rounds": 20}}

        def get_draft_picks(self, draft_id):
            return []

    update = SleeperSync(sleeper_config, adapter=Adapter()).poll(
        None, want_meta=True, slot_locked=False)
    assert update.draft_id == "d-new"
```

### F-04. The name match guesses between two players of one name — wrong action

**Break G4-07** — `draft/espn_ids.py:125`: espn_ids: two board players of one name -> first one taken

```diff
-        if len(espn_ids) != 1 or len(board_ids) != 1:
+        if len(espn_ids) != 1:
```

**Break G4-18** — `draft/espn_ids.py:121`: espn_ids: ambiguous board side truncated before the uniqueness test

```diff
+        board_ids = board_ids[:1]
```

**Break G4-08** — `draft/espn_ids.py:125`: espn_ids: two ESPN ids of one name -> first one matched

```diff
-        if len(espn_ids) != 1 or len(board_ids) != 1:
+        if len(board_ids) != 1:
```

- **Input.** The ESPN pool has one `Sam Madeup` (WR) and the Sleeper catalog has two (WR), or the pool has two ESPN ids of that name and the catalog one. Neither has an `espn_id` in the catalog. The room drafts one of them.
- **Code as it is.** `build_supplement` answers `{}` for the pair: no match, the pick counts and the clock moves, the player stays on the board and is named by its ESPN id (the documented, survivable miss).
- **With the break.** `{'9001': 's1'}` (observed, both variants): the first board player of that name is taken off the board and credited to the roster that drafted the other. The module's own docstring calls this "silently and unrecoverably" wrong. G4-18 (`board_ids[:1]` before the test) is the same defect and fails the same test.
- **Who notices, when.** The owner when the wrong man is missing from the best-available list, or when the roster of a rival shows a player who is still free. Only for ids the catalog leaves blank.
- **Severity.** wrong action.
- **The run that stayed green.** G4-07: near set (group 4, 8 files) exit 0 in 8.7 s; whole suite exit 0 in 159.6 s; G4-18: near set (group 4, 8 files) exit 0 in 11.3 s; whole suite exit 0 in 203.8 s; G4-08: near set (group 4, 8 files) exit 0 in 18.5 s; whole suite exit 0 in 153.5 s.
- **Test** (passes on the code as it is, fails on G4-07, G4-18, G4-08):

```python
def test_gap_G4_07_and_18_two_board_players_of_one_name_are_not_guessed(monkeypatch) -> None:
    from audible.draft.espn_ids import build_supplement

    monkeypatch.delenv("AUDIBLE_ESPN_NAME_MATCH", raising=False)
    pool = [{"player": {"id": 9001, "fullName": "Sam Madeup", "defaultPositionId": 3}}]
    catalog = {"s1": {"position": "WR", "full_name": "Sam Madeup"},
               "s2": {"position": "WR", "full_name": "Sam Madeup"}}
    assert build_supplement(pool, catalog) == {}

def test_gap_G4_08_two_espn_ids_of_one_name_are_not_guessed(monkeypatch) -> None:
    from audible.draft.espn_ids import build_supplement

    monkeypatch.delenv("AUDIBLE_ESPN_NAME_MATCH", raising=False)
    pool = [{"player": {"id": 9001, "fullName": "Sam Madeup", "defaultPositionId": 3}},
            {"player": {"id": 9002, "fullName": "Sam Madeup", "defaultPositionId": 3}}]
    catalog = {"s1": {"position": "WR", "full_name": "Sam Madeup"}}
    assert build_supplement(pool, catalog) == {}
```

### F-05. The name-match supplement overwrites the catalog's own answer — wrong action

**Break G4-01** — `draft/sync.py:279`: bridge: the name-match supplement overwrites the catalog

```diff
-                    built.setdefault(espn_id, board_id)
+                    built[espn_id] = board_id
```

- **Input.** Catalog: board `s1` has `espn_id 555` and the name `Old Name`; board `s2` is `Sam Madeup`. The ESPN pool lists id 555 as `Sam Madeup` (a renamed player, a reused id).
- **Code as it is.** `to_board_id(555) == 's1'`: the catalog wins; the name match only fills ids it left blank (the comment on `setdefault` says so).
- **With the break.** `'s2'` (observed `assert 's2' == 's1'`): the name match replaced the catalog's answer for an id the catalog had.
- **Who notices, when.** The owner when a drafted player stays on the board and another one disappears; only where the two sources disagree.
- **Severity.** wrong action.
- **The run that stayed green.** G4-01: near set (group 4, 8 files) exit 0 in 10.2 s; whole suite exit 0 in 159.0 s.
- **Test** (passes on the code as it is, fails on G4-01):

```python
def test_gap_G4_01_the_catalog_beats_the_name_match(monkeypatch, espn_config) -> None:
    catalog = {"s1": {"espn_id": "555", "position": "WR", "full_name": "Old Name"},
               "s2": {"position": "WR", "full_name": "Sam Madeup"}}
    pool = [{"player": {"id": 555, "fullName": "Sam Madeup", "defaultPositionId": 3}}]
    assert _bridge(monkeypatch, espn_config, catalog, pool).to_board_id(555) == "s1"
```

### F-06. A team defence is not matched (WSH vs WAS; D/ST keyed on the wrong field) — wrong action

**Break G4-06** — `draft/espn_ids.py:74`: espn_ids: Washington (WSH) not aliased to WAS

```diff
-            key = TEAM_ALIASES.get(abbrev, abbrev)
+            key = abbrev
```

**Break G4-11** — `draft/espn_ids.py:92`: espn_ids: board D/ST keyed by name, not team

```diff
-            key = str(player_id)
+            key = normalize_name(entry.get("full_name"))
```

- **Input.** League B drafts the Washington D/ST: ESPN id `-16028`, `proTeamId 28` (WSH). The catalog keys its defences by team code `WAS`.
- **Code as it is.** `build_supplement` answers `{'-16028': 'WAS'}`; the defence leaves the board.
- **With the break.** `{}` (observed, for both breaks: no alias, or the board side keyed on the name). The drafted defence stays on the board and can be recommended again.
- **Who notices, when.** The owner when a defence seen taken is offered as the best available D/ST, in the rounds where ESPN leagues draft them (League B has a D/ST slot).
- **Severity.** wrong action.
- **The run that stayed green.** G4-06: near set (group 4, 8 files) exit 0 in 18.8 s; whole suite exit 0 in 168.1 s; G4-11: near set (group 4, 8 files) exit 0 in 13.7 s; whole suite exit 0 in 170.1 s.
- **Test** (passes on the code as it is, fails on G4-06, G4-11):

```python
def test_gap_G4_06_and_11_a_team_defence_is_matched_on_the_team_with_wsh_as_was(monkeypatch) -> None:
    from audible.draft.espn_ids import build_supplement

    monkeypatch.delenv("AUDIBLE_ESPN_NAME_MATCH", raising=False)
    pool = [{"player": {"id": -16028, "defaultPositionId": 16, "proTeamId": 28}}]  # WSH
    catalog = {"WAS": {"position": "DEF", "full_name": "Washington Defense"}}
    assert build_supplement(pool, catalog) == {"-16028": "WAS"}
```

### F-07. A reordered ESPN body moves the seat in the middle of the draft — wrong action

**Break G2-25** — `draft/service.py:94`: ESPN pick_order seat no longer frozen mid-draft

```diff
-_FROZEN_SEAT_SOURCES = frozenset({SOURCE_DRAFT_ORDER, SOURCE_PICK_ORDER, SOURCE_OVERRIDE})
+_FROZEN_SEAT_SOURCES = frozenset({SOURCE_DRAFT_ORDER, SOURCE_OVERRIDE})
```

- **Input.** Drafting; the seat is 6, derived from `pickOrder`. One poll returns a body whose `pickOrder` puts this team at seat 2 (the case the freeze exists for: "a body that comes back reordered or short").
- **Code as it is.** The seat stays 6 (`pick_order`): the freeze holds.
- **With the break.** The seat becomes 2 (observed `assert (2, 'pick_order') == (6, 'pick_order')`): `picks_until_me`, `my_next_pick`, the roster and every need flip for as long as the bad body lasts; the next good body flips them back.
- **Who notices, when.** The owner, at that poll: the page says a different pick is the owner's, and the roster panel re-attributes the whole room. Seconds, repeating.
- **Severity.** wrong action.
- **The run that stayed green.** G2-25: near set (group 2, 9 files) exit 0 in 16.3 s; whole suite exit 0 in 178.2 s.
- **Test** (passes on the code as it is, fails on G2-25):

```python
def test_gap_G2_25_a_reordered_body_does_not_move_the_seat_mid_draft(rig) -> None:
    svc, _, _ = rig
    svc.session.slot, svc.session.slot_source, svc.session.draft_status = 6, "pick_order", "drafting"
    feed(rig, slate(10), identity=Identity("7", 7, 2, "pick_order", derived_slot=2))
    assert (svc.session.slot, svc.session.slot_source) == (6, "pick_order")
```

### F-08. The seat does not follow a pick order redrawn before the draft — wrong action

**Break G2-23** — `draft/service.py:769`: _apply_identity: the seat freezes before the draft runs

```diff
-            drafting and session.slot is not None and (
+            session.slot is not None and (
```

- **Input.** Pre-draft; the file or an earlier poll gave seat 3 (`pick_order`). The commissioner redraws the order (as on 2026-09-07); the next poll derives seat 6.
- **Code as it is.** The seat becomes 6.
- **With the break.** The seat stays 3 (observed `assert (3, 'pick_order') == (6, 'pick_order')`): the freeze is applied before the draft runs, so the seat stays 3 through the whole draft, and a restart restores it (and freezes it) as well.
- **Who notices, when.** The owner from the first pick: `picks_until_me` and every survival number are measured to the wrong turn.
- **Severity.** wrong action.
- **The run that stayed green.** G2-23: near set (group 2, 9 files) exit 0 in 13.2 s; whole suite exit 0 in 162.8 s.
- **Test** (passes on the code as it is, fails on G2-23):

```python
def test_gap_G2_23_the_seat_follows_a_redrawn_pick_order_before_the_draft(rig) -> None:
    svc, _, _ = rig
    svc.session.slot, svc.session.slot_source, svc.session.draft_status = 3, "pick_order", "pre_draft"
    feed(rig, [], status="pre_draft", identity=Identity("7", 7, 6, "pick_order", derived_slot=6))
    assert (svc.session.slot, svc.session.slot_source) == (6, "pick_order")
```

### F-09. A hand pick is numbered from the count of synced picks, not their last number — wrong action

**Break G1-16** — `draft/service.py:905`: _renumber_manual: hand picks numbered from the COUNT of synced picks, not the last pick number

```diff
-        base = max((p.pick_no for p in self.session.picks), default=0)
+        base = len(self.session.picks)
```

- **Input.** The feed delivered picks 1 to 5 and 7 (pick 6 was dropped by `parse_picks`, a row without a player id, or has not arrived). The owner marks `p050` by hand.
- **Code as it is.** The hand pick is pick 8, seat 8 (`(8, 8)`): after the last synced pick, with the snake's seat.
- **With the break.** Pick 7, seat 7 (`(7, 7)`, observed): it collides with a synced pick and is credited to the wrong team; the clock does not move.
- **Who notices, when.** The owner (or anyone mirroring by hand) with a missing synced row: a rival's pick lands on another roster, and the clock stays one pick behind.
- **Severity.** wrong action.
- **The run that stayed green.** G1-16: near set (group 1, 10 files) exit 0 in 39.5 s; whole suite exit 0 in 152.9 s.
- **Test** (passes on the code as it is, fails on G1-16):

```python
def test_gap_G1_16_a_hand_pick_follows_the_last_synced_pick_number(rig) -> None:
    svc, _, _ = rig
    feed(rig, [pk(n) for n in (1, 2, 3, 4, 5, 7)])  # pick 6 was not delivered
    assert svc.mark_taken("p050") is True
    mark = svc.session.manual_picks[0]
    assert (mark.pick_no, mark.draft_slot) == (8, 8)
```

### F-10. `undo` names the first hand pick, not the last — wrong action

**Break G5-27** — `server/state.py:599`: _undo: Undo names the FIRST hand pick

```diff
-    last = manual[-1]
+    last = manual[0]
```

- **Input.** The owner marks `p001`, then `p002`, by hand.
- **Code as it is.** `state['undo'] == {'available': True, 'player_id': 'p002', 'name': 'Pp002'}`: the Undo button names the pick it will take back (the most recent).
- **With the break.** `player_id: 'p001'`, `name: 'Pp001'` (observed). After a page reload the browser's stack is empty and `undoTaken()` sends the id the server names (`index.html`, `srvUndo.player_id`), so the tap takes back the FIRST mark and re-seats every later hand pick (rehearsal review R2).
- **Who notices, when.** The owner, on the first Undo after a reload with two hand marks: the button names a player not just marked and undoes that one. (A skipped browser test on `undo` might also see it.)
- **Severity.** wrong action.
- **The run that stayed green.** G5-27: near set (group 5, 13 files) exit 0 in 47.1 s; whole suite exit 0 in 180.6 s.
- **Test** (passes on the code as it is, fails on G5-27):

```python
def test_gap_G5_27_undo_names_the_most_recent_hand_pick(tmp_path, sleeper_config) -> None:
    entries = [live_entry(f"p{i:03d}", "WR", 300 - i, adp=float(i)) for i in range(1, 30)]
    svc = _service(tmp_path, sleeper_config, entries)
    assert svc.mark_taken("p001") and svc.mark_taken("p002")
    assert build_state(svc)["undo"] == {"available": True, "player_id": "p002",
                                        "name": "Pp002"}
```

### F-11. The page's call measures tier cliffs over players already taken — wrong action

**Break G5-22** — `server/state.py:930`: _the_call: drafted players offered as alternatives

```diff
-        available = [e for e in entries if e.player_id not in taken]
+        available = list(entries)
```

- **Input.** Seven WRs left (VORP 60, 58, 56, 54, 52, 20, 18) after four taken (200, 160, 120, 80), all priced to last past my next pick. Only the man above the 52 to 20 drop is worth taking now.
- **Code as it is.** `the_call.pick.id == 'w09'` (the 52 man at the cliff).
- **With the break.** `'w05'` (observed): with the four taken men in the pool the median drop rises, the 32-point drop is under the bar (33), no cliff is found, and the call falls back to the first row.
- **Who notices, when.** The owner on the clock: the call names the best man, who will last, instead of the one who will not. (`test_ui_phone.py` mentions the call and is skipped here.)
- **Severity.** wrong action.
- **The run that stayed green.** G5-22: near set (group 5, 13 files) exit 0 in 57.3 s; whole suite exit 0 in 196.3 s.
- **Test** (passes on the code as it is, fails on G5-22):

```python
def test_gap_G5_22_the_call_measures_cliffs_over_players_still_available(tmp_path, sleeper_config) -> None:
    vorps = [200, 160, 120, 80, 60, 58, 56, 54, 52, 20, 18]  # the first four are drafted
    entries = [live_entry(f"w{i:02d}", "WR", float(v), adp=float(100 + i))
               for i, v in enumerate(vorps, start=1)]
    picks = [_pk(n, f"w{n:02d}") for n in range(1, 5)]
    svc = _service(tmp_path, sleeper_config, entries, slot=10, picks=picks)
    call = build_state(svc)["the_call"]
    # everybody left is priced to last past my next pick; only the last man above the
    # 52 -> 20 drop (a cliff among the players STILL there) is worth taking now
    assert call["pick"]["id"] == "w09"
```

### F-12. The page's call is handed no slack, so roster need never binds there — wrong action

**Break G5-38** — `server/state.py:946`: _the_call: slack not passed, so need never binds

```diff
-                base["clock"]["slack_picks"],
+                None,
```

- **Input.** Three-round draft, seat 1: QB and RB taken, one WR slot left, one pick left (slack 0). A QB with higher value is on the board.
- **Code as it is.** `state['clock']['slack_picks'] == 0` and `the_call.pick.id == 'w1'` (the WR, the only man who fills the last slot).
- **With the break.** `'q2'` (observed): the page names the QB, while `recommend` (which does bind) would not.
- **Who notices, when.** The owner in the last rounds: the page and the MCP `recommend` disagree, and the page's pick leaves a starting slot empty.
- **Severity.** wrong action.
- **The run that stayed green.** G5-38: near set (group 5, 13 files) exit 0 in 55.3 s; whole suite exit 0 in 160.8 s.
- **Test** (passes on the code as it is, fails on G5-38):

```python
def test_gap_G5_38_the_page_call_obeys_need_once_every_remaining_pick_is_committed(tmp_path) -> None:
    config = LeagueConfig.model_validate({
        "key": "tri", "name": "tri", "platform": "sleeper", "league_id": "0", "season": 2026,
        "num_teams": 2, "starting_slots": ["QB", "RB", "WR"],
        "slot_eligibility": {"QB": ["QB"], "RB": ["RB"], "WR": ["WR"]}, "scoring": {"rec": 0.5},
    })
    entries = [live_entry("q1", "QB", 900, adp=1), live_entry("r1", "RB", 800, adp=2),
               live_entry("q2", "QB", 700, adp=3), live_entry("w1", "WR", 30, adp=4)]
    picks = [Pick(1, 1, 1, "q1"), Pick(2, 1, 2, "x1"), Pick(3, 2, 2, "x2"), Pick(4, 2, 1, "r1")]
    svc = _service(tmp_path, config, entries, slot=1, picks=picks)
    svc.session.rounds = 3  # my last pick is 5; one slot (WR) is still empty
    state = build_state(svc)
    assert state["clock"]["slack_picks"] == 0
    assert state["the_call"]["pick"]["id"] == "w1"
```

### F-13. A hybrid who fits the open slot is said to fill no need — wrong action

**Break G5-32** — `draft/live.py:216`: candidate.fills_need: primary position only (a DL/LB hybrid fills no LB need)

```diff
-fills_need=bool(e.eligible_positions & needs),
+fills_need=bool(e.position in needs),
```

- **Input.** IDP-style league: slots DL and LB; a DL is taken; the open slot is LB. The next man is listed DL with eligibility DL and LB.
- **Code as it is.** `fills_need` is True for that player (`[('h1', True)]`).
- **With the break.** `False` (observed): `recommend` reasons "bench depth" and, once need binds, drops that player from the pool.
- **Who notices, when.** The owner in League A (DE hybrids are `[DL, LB]` there) when the last open slot is the one the hybrid does fit.
- **Severity.** wrong action.
- **The run that stayed green.** G5-32: near set (group 5, 13 files) exit 0 in 57.3 s; whole suite exit 0 in 192.5 s.
- **Test** (passes on the code as it is, fails on G5-32):

```python
def test_gap_G5_32_a_hybrid_who_fits_the_open_slot_fills_a_need() -> None:
    config = LeagueConfig.model_validate({
        "key": "idp", "name": "idp", "platform": "sleeper", "league_id": "0", "season": 2026,
        "num_teams": 2, "starting_slots": ["DL", "LB"],
        "slot_eligibility": {"DL": ["DL"], "LB": ["LB"]}, "scoring": {"rec": 0.5},
    })
    dl = live_entry("d1", "DL", 200, adp=1)
    hybrid = live_entry("h1", "DL", 150, adp=2, eligible=frozenset({"DL", "LB"}))
    view = compute_view(DraftBoard("idp", [dl, hybrid]), [Pick(1, 1, 1, "d1")],
                        my_slot=1, config=config, rounds=2)
    assert view.unfilled == ["LB"]
    assert [(c.entry.player_id, c.fills_need) for c in view.ranked] == [("h1", True)]
```

### F-14. A pick by a team the pick order does not know is credited to seat 1 — wrong action

**Break G1-04** — `draft/sync.py:350`: espn_picks: a pick by an unknown team is credited to seat 1

```diff
-slot_by_team.get(int(team_id), 0)
+slot_by_team.get(int(team_id), 1)
```

- **Input.** An ESPN body whose settings carry no `draftSettings.pickOrder` (a body without news) but whose picks name team 3: `slot_by_team == {}`.
- **Code as it is.** `[('p005', 0)]`: seat 0 means unattributed (the standing decision: never invent a seat).
- **With the break.** `[('p005', 1)]` (observed): every pick of the body is attributed to seat 1.
- **Who notices, when.** Whoever holds seat 1, at the first such body: the rival picks fill that roster.
- **Severity.** wrong action.
- **The run that stayed green.** G1-04: near set (group 1, 10 files) exit 0 in 22.0 s; whole suite exit 0 in 169.3 s.
- **Test** (passes on the code as it is, fails on G1-04):

```python
def test_gap_G1_04_a_pick_by_a_team_not_in_the_pick_order_has_no_seat() -> None:
    body = {"picks": [{"playerId": 5, "teamId": 3, "overallPickNumber": 1, "roundId": 1}]}
    picks = espn_picks(body, {}, EspnIdBridge({"5": "p005"}))  # body with no pickOrder
    assert [(p.player_id, p.draft_slot) for p in picks] == [("p005", 0)]
```

### F-15. The Sleeper adapter could send a POST and nothing would say — wrong action

**Break G7-30** — `adapters/sleeper.py:97`: Sleeper _get: a POST (a write to the platform)

```diff
-        resp = self._client.get(url, params=params)
+        resp = self._client.post(url, params=params)
```

**Break G7-31** — `adapters/sleeper.py:135`: Sleeper picks poll: a POST (a write to the platform)

```diff
-        resp = self._client.get(
+        resp = self._client.post(
```

- **Input.** `_get` (every read) or the picks poll uses `post` instead of `get`; the tests answer any method.
- **Code as it is.** Every request the adapter makes is a GET (`['GET', 'GET']`).
- **With the break.** `['POST', 'GET']` / `['GET', 'POST']` (observed). Principle 4: Sleeper is read-only. Whatever the live API answers to a POST, no test would say; it would be seen at the first live read.
- **Who notices, when.** The owner at the first start after such an edit; the standing rule is "no writes to any platform".
- **Severity.** wrong action.
- **The run that stayed green.** G7-30: near set (group 7, 9 files) exit 0 in 35.1 s; whole suite exit 0 in 162.2 s; G7-31: near set (group 7, 9 files) exit 0 in 23.4 s; whole suite exit 0 in 164.3 s.
- **Test** (passes on the code as it is, fails on G7-30, G7-31):

```python
def test_gap_G7_30_and_31_the_sleeper_adapter_only_reads(tmp_path) -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        return httpx.Response(200, json=[] if "picks" in request.url.path else {})

    adapter = SleeperAdapter(cache=JsonCache(tmp_path))
    adapter._client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter.get_league("L")
    adapter.get_draft_picks("D")
    assert methods == ["GET", "GET"]
```

### F-16. A configured MCP bearer token is not applied — wrong action

**Break G8-11** — `server/app.py:133`: create_app: the MCP token is not passed on

```diff
-    mcp_app = build_mcp(service, auth_token=mcp_token).http_app(path="/")
+    mcp_app = build_mcp(service, auth_token=None).http_app(path="/")
```

**Break G8-17** — `server/mcp.py:586`: build_mcp: a configured bearer token is ignored

```diff
-        if auth_token else None
+        if False else None
```

- **Input.** `MCP_AUTH_TOKEN` is set; a client posts to `/mcp/` with no Authorization header.
- **Code as it is.** 401.
- **With the break.** 200 (observed, both for `create_app` not passing the token on and for `build_mcp` ignoring it): `mark_taken` and `undo_taken` (local writes) are open.
- **Who notices, when.** Nobody: anyone who can reach the port can change the draft state. The repository's own note says the proxy at the edge is the expected gate, so this matters only where the token was meant to be the guard.
- **Severity.** wrong action.
- **The run that stayed green.** G8-11: near set (group 8, 5 files) exit 0 in 10.7 s; whole suite exit 0 in 173.6 s; G8-17: near set (group 8, 5 files) exit 0 in 7.9 s; whole suite exit 0 in 169.7 s.
- **Test** (passes on the code as it is, fails on G8-11, G8-17):

```python
def test_gap_G8_11_and_17_a_configured_bearer_token_guards_the_mcp_route(
    tmp_path, sleeper_config
) -> None:
    svc = _service(tmp_path, sleeper_config, [live_entry("p001", "WR", 100, adp=1)])
    headers = {"Accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}}}
    with TestClient(create_app(svc, warm=False, mcp_token="a-test-token")) as client:
        assert client.post("/mcp/", json=body, headers=headers).status_code == 401
        ok = client.post("/mcp/", json=body, headers={**headers,
                         "Authorization": "Bearer a-test-token"})
        assert ok.status_code == 200
```

### F-17. `serve` never reads `MCP_AUTH_TOKEN` — wrong action

**Break G8-12** — `server/app.py:258`: serve: MCP_AUTH_TOKEN never read

```diff
-    token = os.environ.get("MCP_AUTH_TOKEN") or None
+    token = None
```

- **Input.** `MCP_AUTH_TOKEN=a-test-token` in the environment; `serve(config)`.
- **Code as it is.** `create_app(..., mcp_token='a-test-token')`.
- **With the break.** `mcp_token=None` (observed): the route is open although a token is configured.
- **Who notices, when.** Nobody; same as above.
- **Severity.** wrong action.
- **The run that stayed green.** G8-12: near set (group 8, 5 files) exit 0 in 16.8 s; whole suite exit 0 in 165.1 s.
- **Test** (passes on the code as it is, fails on G8-12):

```python
def test_gap_G8_12_serve_reads_the_mcp_token_from_the_environment(monkeypatch, sleeper_config) -> None:
    import uvicorn

    seen: dict[str, object] = {}
    monkeypatch.setenv("MCP_AUTH_TOKEN", "a-test-token")
    monkeypatch.setattr(app_mod, "CockpitService", lambda *a, **k: object())
    monkeypatch.setattr(app_mod, "create_app",
                        lambda service, **kw: seen.update(kw) or object())
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    app_mod.serve(sleeper_config)
    assert seen == {"mcp_token": "a-test-token"}
```

### F-18. An empty bearer token is accepted — wrong action

**Break G8-18** — `server/mcp.py:585`: build_mcp: an EMPTY bearer is accepted too

```diff
-StaticTokenVerifier(tokens={auth_token: {"client_id": "audible", "scopes": []}})
+StaticTokenVerifier(tokens={auth_token: {"client_id": "audible", "scopes": []}, "": {"client_id": "audible", "scopes": []}})
```

- **Input.** A client sends `Authorization: Bearer ` with nothing after it, with a token configured.
- **Code as it is.** 401.
- **With the break.** 200 (observed): the verifier's table gains an empty-string entry.
- **Who notices, when.** Nobody; a misconfigured client gets in silently.
- **Severity.** wrong action.
- **The run that stayed green.** G8-18: near set (group 8, 5 files) exit 0 in 7.6 s; whole suite exit 0 in 164.6 s.
- **Test** (passes on the code as it is, fails on G8-18):

```python
def test_gap_G8_18_an_empty_bearer_is_refused(tmp_path, sleeper_config) -> None:
    svc = _service(tmp_path, sleeper_config)
    headers = {"Accept": "application/json, text/event-stream", "Authorization": "Bearer "}
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}}}
    with TestClient(create_app(svc, warm=False, mcp_token="a-test-token")) as client:
        assert client.post("/mcp/", json=body, headers=headers).status_code == 401
```

### F-19. A Sleeper `draft_order` seat outside the league is used instead of the pin — wrong action

**Break G2-13** — `draft/identity.py:159`: resolve_slot: an out-of-range derived seat is used

```diff
-usable = derived if usable_slot(derived, teams) else None
+usable = derived
```

- **Input.** `draft_order = {'u1': 12}` in a 10-team league; the config pin is 4.
- **Code as it is.** `Identity(slot=4, source='config_pin', derived_slot=12)`.
- **With the break.** `slot=12, source='draft_order'` (observed): `compute_view` raises `draft slot 12 out of range` on every state build, so `/api/state` answers 500 for as long as the body lasts.
- **Who notices, when.** The owner, the page is dead until the body changes. (The ESPN path has `usable_slot` tests; the Sleeper one has none.)
- **Severity.** wrong action.
- **The run that stayed green.** G2-13: near set (group 2, 9 files) exit 0 in 11.1 s; whole suite exit 0 in 172.5 s.
- **Test** (passes on the code as it is, fails on G2-13):

```python
def test_gap_G2_13_a_draft_order_seat_outside_the_league_falls_back_to_the_pin() -> None:
    ident = resolve_slot({"draft_order": {"u1": 12}}, [], "u1", fallback=4, teams=10)
    assert (ident.slot, ident.source, ident.derived_slot) == (4, "config_pin", 12)
```

### F-20. The server never restores the saved draft at startup — missed action

**Break G3-31** — `server/app.py:115`: lifespan: the saved draft is not restored at startup

```diff
-        service.restore()
+(line removed)
```

- **Input.** A state file with two picks exists; the cockpit is restarted and the app starts (`TestClient(create_app(svc, warm=False))` runs the lifespan).
- **Code as it is.** `session.picks` holds `['p001', 'p002']` after startup.
- **With the break.** `[]` (observed). Only `service.restore()` is tested directly; the one call that `serve` makes lives in the lifespan. Hand picks and the seat from the file are lost (a Sleeper feed would refill the synced picks, an ESPN feed that delivers none would not).
- **Who notices, when.** The owner after a restart mid-draft, on a league mirrored by hand: the picks typed in are gone.
- **Severity.** missed action.
- **The run that stayed green.** G3-31: near set (group 3, 7 files) exit 0 in 29.2 s; whole suite exit 0 in 149.1 s.
- **Test** (passes on the code as it is, fails on G3-31):

```python
def test_gap_G3_31_the_server_restores_the_saved_draft_at_startup(tmp_path, sleeper_config) -> None:
    first = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    first.session.draft_id = "d1"
    first.session.picks = [Pick(1, 1, 1, "p001"), Pick(2, 1, 2, "p002")]
    first.save()
    second = CockpitService(sleeper_config, state_dir=tmp_path, slot_override=4)
    with TestClient(create_app(second, warm=False)):
        assert [p.player_id for p in second.session.picks] == ["p001", "p002"]
```

### F-21. A failing ESPN pool read stops the bridge, so no pick is ever translated — missed action

**Break G4-02** — `draft/sync.py:273`: bridge: a failing ESPN pool read is no longer survived

```diff
-            except Exception as exc:  # noqa: BLE001 -- degrade to catalog-only, never fail
+            except KeyError as exc:  # noqa: BLE001 -- degrade to catalog-only, never fail
```

- **Input.** At startup `get_player_pool` raises (ESPN answers 503). The catalog read works.
- **Code as it is.** The bridge falls back to the catalog map: `to_board_id(555) == 's1'` (logged: "falling back to the catalog-only bridge").
- **With the break.** `RuntimeError: ESPN 503` (observed) propagates out of `_load`: `warm()` fails at startup (caught and logged), then every `espn_picks` call raises again, so every poll fails.
- **Who notices, when.** The owner from the first pick: sync status `failing`, no picks, board never updates; recovers only when ESPN's pool answers.
- **Severity.** missed action.
- **The run that stayed green.** G4-02: near set (group 4, 8 files) exit 0 in 8.8 s; whole suite exit 0 in 161.8 s.
- **Test** (passes on the code as it is, fails on G4-02):

```python
def test_gap_G4_02_a_failing_espn_pool_leaves_the_catalog_bridge(monkeypatch, espn_config) -> None:
    catalog = {"s1": {"espn_id": "555", "position": "WR", "full_name": "Sam Madeup"}}
    bridge = _bridge(monkeypatch, espn_config, catalog, [], boom=True)
    assert bridge.to_board_id(555) == "s1"
```

### F-22. No SWID cookie: the team lookup raises instead of leaving the seat unresolved — missed action

**Break G2-34** — `draft/sync.py:210`: espn_my_team_id: a missing SWID is not guarded

```diff
-    if not swid:
-        return None
+(line removed)
```

- **Input.** `espn_my_team_id(teams, None)`: the adapter was built without a SWID.
- **Code as it is.** `None`: the seat is unresolved, the pin carries.
- **With the break.** `AttributeError: 'NoneType' object has no attribute 'strip'` (observed) out of every ESPN poll: the poll fails every time.
- **Who notices, when.** The owner, when starting without the cookie pair (a rehearsal on a public league, a lost `.env`).
- **Severity.** missed action.
- **The run that stayed green.** G2-34: near set (group 2, 9 files) exit 0 in 13.5 s; whole suite exit 0 in 160.0 s.
- **Test** (passes on the code as it is, fails on G2-34):

```python
def test_gap_G2_34_no_swid_leaves_the_seat_unresolved_instead_of_raising() -> None:
    assert espn_my_team_id([{"id": 3, "primaryOwner": "{X}"}], None) is None
```

### F-23. A state file with a key missing stops the cockpit at startup — missed action

**Break G3-11** — `draft/service.py:471`: restore: a file missing a key raises at startup

```diff
-        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
+        except json.JSONDecodeError as exc:
```

- **Input.** The state file is valid JSON with the right league key but a pick lacking `round` (an older or hand-edited file).
- **Code as it is.** `restore()` returns `False` and logs "ignoring unreadable draft state"; the cockpit starts empty.
- **With the break.** `KeyError: 'round'` (observed) out of `restore()` inside the lifespan: the server does not start.
- **Who notices, when.** The owner at the start of the night, with a file from another version in the state folder.
- **Severity.** missed action.
- **The run that stayed green.** G3-11: near set (group 3, 7 files) exit 0 in 14.6 s; whole suite exit 0 in 149.5 s.
- **Test** (passes on the code as it is, fails on G3-11):

```python
def test_gap_G3_11_a_state_file_missing_a_key_is_ignored_not_fatal(tmp_path, sleeper_config) -> None:
    svc = CockpitService(sleeper_config, state_dir=tmp_path)
    svc._state_path.write_text(json.dumps({"league_key": sleeper_config.key,
                                           "picks": [{"pick_no": 1}]}))
    assert svc.restore() is False
```

### F-24. A dead feed fails `/healthz`, and Haven pulls the page — missed action

**Break G8-06** — `server/app.py:221`: /healthz: a dead feed answers 503

```diff
-        return JSONResponse(body, status_code=200 if not problems else 503)
+        return JSONResponse(body, status_code=200 if not problems and service.health.status() != "failing" else 503)
```

- **Input.** The last successful poll was ten minutes ago (`sync_status` `failing`); board built.
- **Code as it is.** 200 with `sync_status: 'failing'` in the body (the decision of review 2026-12-25 finding 5: a dead feed must not pull the page while the draft is mirrored by hand).
- **With the break.** 503 (observed `assert (503, 'failing') == (200, 'failing')`).
- **Who notices, when.** The owner mid-draft, when the feed dies: the readiness probe fails and the page goes away just when hand entry is needed.
- **Severity.** missed action.
- **The run that stayed green.** G8-06: near set (group 8, 5 files) exit 0 in 6.8 s; whole suite exit 0 in 114.1 s.
- **Test** (passes on the code as it is, fails on G8-06):

```python
def test_gap_G8_06_a_dead_feed_does_not_pull_the_page(tmp_path, sleeper_config) -> None:
    svc = _service(tmp_path, sleeper_config)
    svc.health.last_success = time.time() - 600  # the feed has been dead ten minutes
    r = TestClient(create_app(svc, warm=False)).get("/healthz")
    assert (r.status_code, r.json()["sync_status"]) == (200, "failing")
```

### F-25. `--user` with the login name no longer finds the user — missed action

**Break G2-17** — `draft/identity.py:116`: user_id_for_name: username no longer matched

```diff
-for key in ("display_name", "username"):
+for key in ("display_name",):
```

- **Input.** Users: `display_name 'Coach A'`, `username 'coach_a'`; `serve --user coach_a`.
- **Code as it is.** `user_id_for_name` returns `'u1'`.
- **With the break.** `None` (observed): no `user_id`, no `draft_order` lookup; the seat is the pin (or unresolved).
- **Who notices, when.** The owner when the live order differs from the pin and the login was typed rather than the display name. (The runbook command is `--user <login>`.)
- **Severity.** missed action.
- **The run that stayed green.** G2-17: near set (group 2, 9 files) exit 0 in 13.7 s; whole suite exit 0 in 182.9 s.
- **Test** (passes on the code as it is, fails on G2-17):

```python
def test_gap_G2_17_a_login_name_finds_the_user() -> None:
    users = [{"user_id": "u1", "display_name": "Coach A", "username": "coach_a"}]
    assert user_id_for_name(users, "coach_a") == "u1"
```

### F-26. A lower-case SWID no longer finds the owner's team — missed action

**Break G2-19** — `draft/sync.py:212`: espn_my_team_id: SWID compared case-sensitively

```diff
-wanted = swid.strip().upper()
+wanted = swid.strip()
```

- **Input.** `.env` carries the SWID in lower case: `{ab12-cd34}`; the team's owner is `{AB12-CD34}`.
- **Code as it is.** `espn_my_team_id` answers 3.
- **With the break.** `None` (observed): seat unresolved, the pin carries; the live pick order is never used.
- **Who notices, when.** The owner after pasting the cookie in lower case; there is no message.
- **Severity.** missed action.
- **The run that stayed green.** G2-19: near set (group 2, 9 files) exit 0 in 13.5 s; whole suite exit 0 in 182.6 s.
- **Test** (passes on the code as it is, fails on G2-19):

```python
def test_gap_G2_19_a_lower_case_swid_finds_my_team() -> None:
    teams = [{"id": 3, "primaryOwner": "{AB12-CD34}", "owners": ["{AB12-CD34}"]}]
    assert espn_my_team_id(teams, "{ab12-cd34}") == 3
```

### F-27. An unresolved Sleeper seat is asked for only once a minute — missed action

**Break G2-26** — `draft/service.py:822`: poll_once: seat unresolved no longer forces a metadata poll

```diff
-                    or self.session.slot is None
+(line removed)
```

- **Input.** Seat unresolved (`slot None`), poll count 1.
- **Code as it is.** `want_meta == True`: the draft object (and `draft_order`) is asked for again on this poll.
- **With the break.** `want_meta == False` (observed): the seat can stay unresolved for up to 60 s after the order appears.
- **Who notices, when.** The owner when the draft opens: up to a minute of "seat unknown" at the start.
- **Severity.** missed action.
- **The run that stayed green.** G2-26: near set (group 2, 9 files) exit 0 in 26.0 s; whole suite exit 0 in 173.2 s.
- **Test** (passes on the code as it is, fails on G2-26):

```python
def test_gap_G2_26_an_unresolved_seat_asks_for_the_draft_object_again(rig) -> None:
    svc, _, _ = rig
    seen: list[bool] = []

    class Recorder(FakeSync):
        def poll(self, draft_id, *, want_meta, slot_locked):
            seen.append(want_meta)
            return DraftUpdate(draft_id="d1", picks=[], rounds=20, status="drafting")

    svc._sync = Recorder()
    svc.session.draft_id, svc.session.slot, svc.session.slot_source = "d1", None, "unresolved"
    svc._slot_override = None
    svc.health.poll_count = 1  # not the once-a-minute poll
    assert svc.poll_once() is True
    assert seen == [True]
```

### F-28. The players catalog is served from disk at any age — missed action

**Break G7-06** — `adapters/sleeper.py:54`: catalog TTL a year

```diff
-PLAYERS_TTL_S = 24 * 3600
+PLAYERS_TTL_S = 24 * 3600 * 365
```

- **Input.** The catalog on disk is 3 days old; the network answers.
- **Code as it is.** The fresh catalog is fetched (`PLAYERS_TTL_S` is one day).
- **With the break.** The three-day-old copy is returned (observed): a mover keeps the old team and bye (season-2027 review F5); the data-age line does show the file's real age, so the cost is the missing refetch, not a false label.
- **Who notices, when.** The owner on the first start after the trade deadline or in August: teams, byes and rookies from the old file, no refetch.
- **Severity.** missed action.
- **The run that stayed green.** G7-06: near set (group 7, 9 files) exit 0 in 28.6 s; whole suite exit 0 in 165.1 s.
- **Test** (passes on the code as it is, fails on G7-06):

```python
def test_gap_G7_06_a_three_day_old_catalog_is_fetched_again(tmp_path) -> None:
    cache = JsonCache(tmp_path)
    cache.set(PLAYERS_CACHE_KEY, {"old": {"team": "AAA"}})
    three_days_ago = time.time() - 3 * 86400
    os.utime(cache._path(PLAYERS_CACHE_KEY), (three_days_ago, three_days_ago))
    adapter = SleeperAdapter(cache=cache)
    adapter._get = lambda url, params=None: {"new": {"team": "BBB"}}  # type: ignore[method-assign]
    assert adapter.get_players_catalog() == {"new": {"team": "BBB"}}
```

### F-29. A cut-off cache manifest raises — missed action

**Break G7-02** — `adapters/cache.py:142`: FrameCache: an unreadable manifest raises

```diff
-        except (json.JSONDecodeError, OSError) as exc:
+        except OSError as exc:
```

- **Input.** `manifest.json` is cut off mid-string (an interrupted copy of the cache folder).
- **Code as it is.** `manifest() == {}`, `summary()['keys'] == 0`.
- **With the break.** `json.decoder.JSONDecodeError: Unterminated string starting at: line 1 column 26` (observed). `/healthz` calls the summary unguarded and answers 500; `put()` raises, so `refresh-data` fails too.
- **Who notices, when.** The owner at the first `/healthz` after the copy; Haven sees a failed probe.
- **Severity.** missed action.
- **The run that stayed green.** G7-02: near set (group 7, 9 files) exit 0 in 22.7 s; whole suite exit 0 in 168.2 s.
- **Test** (passes on the code as it is, fails on G7-02):

```python
def test_gap_G7_02_an_unreadable_manifest_reads_as_empty(tmp_path) -> None:
    cache = FrameCache(tmp_path)
    cache.manifest_path.write_text('{"ff_playerids": {"key": "ff_pla')  # cut off
    assert cache.manifest() == {}
    assert cache.summary()["keys"] == 0
```

### F-30. The news poller is never started — missed action

**Break G8-20** — `server/app.py:119`: lifespan: the news poller is not started

```diff
-        if poller is not None:
-            poller.start()
+(line removed)
```

- **Input.** `_build_news_poller` returns a poller (`AUDIBLE_NEWS_POLL=1`).
- **Code as it is.** The lifespan calls `start()` and, at shutdown, `stop()`: `['start', 'stop']`.
- **With the break.** `['stop']` (observed): the poller is never started, while `/healthz` reports it as configured.
- **Who notices, when.** The owner, when news items never arrive although polling was switched on.
- **Severity.** missed action.
- **The run that stayed green.** G8-20: near set (group 8, 5 files) exit 0 in 7.4 s; whole suite exit 0 in 143.2 s.
- **Test** (passes on the code as it is, fails on G8-20):

```python
def test_gap_G8_20_the_news_poller_is_started_with_the_server(tmp_path, sleeper_config, monkeypatch) -> None:
    calls: list[str] = []

    class Poller:
        def start(self): calls.append("start")
        def stop(self): calls.append("stop")
        def health(self): return {"enabled": True}

    monkeypatch.setattr(app_mod, "_build_news_poller", lambda service: Poller())
    svc = _service(tmp_path, sleeper_config, [live_entry("p001", "WR", 100, adp=1)])
    with TestClient(create_app(svc, warm=False)):
        pass
    assert calls == ["start", "stop"]
```

### F-31. A player priced exactly at the market cutoff is not served to the page — missed action

**Break G5-17** — `server/state.py:162`: market-only rows: boundary at the cutoff

```diff
-if c.entry.adp is not None and c.entry.adp <= cutoff
+if c.entry.adp is not None and c.entry.adp < cutoff
```

- **Input.** ADP exactly `num_teams * (rounds + 2)` (144.0 in an 8-team, 16-round draft), outside the value cut.
- **Code as it is.** The player is in `_market_only_ids`, so the page can draw and search that player.
- **With the break.** The player is not (observed `assert 'edge' in {...}`): the room can take that player and the page cannot show or mark the player (draft-page-night F3).
- **Who notices, when.** The owner if the room takes that one man; one player per draft at most.
- **Severity.** missed action.
- **The run that stayed green.** G5-17: near set (group 5, 13 files) exit 0 in 55.7 s; whole suite exit 0 in 201.0 s.
- **Test** (passes on the code as it is, fails on G5-17):

```python
def test_gap_G5_17_a_player_priced_exactly_at_the_market_cutoff_is_served(
    tmp_path, espn_config
) -> None:
    svc = _service(tmp_path, espn_config, [], slot=3)
    cutoff = st._market_cutoff(svc)
    entries = [live_entry(f"p{i:03d}", "WR", 500 - i, adp=float(i)) for i in range(1, 300)]
    entries.append(live_entry("edge", "WR", 1, adp=cutoff))
    svc.board = DraftBoard(espn_config.key, entries)
    view = svc.view()
    assert "edge" in st._market_only_ids(svc, view, served=set())
```

### F-32. A Sleeper draft object without rounds sets the rounds to 18 — missed action

**Break G2-22** — `draft/sync.py:141`: Sleeper: a draft without settings.rounds gets 18 and overwrites the config's

```diff
-rounds=int(settings["rounds"]) if settings.get("rounds") else None,
+rounds=int(settings["rounds"]) if settings.get("rounds") else 18,
```

- **Input.** `settings: {}` (the draft object does not carry `rounds`); the config says 20.
- **Code as it is.** `update.rounds is None`: the session keeps its rounds.
- **With the break.** `18` (observed): the draft ends at pick 180 in a 10-team league; `clock.complete` and `no_pick_left` are true two rounds early.
- **Who notices, when.** The owner in rounds 19 and 20 if Sleeper ever omits the field (the code is written for it; no body without it was seen).
- **Severity.** missed action.
- **The run that stayed green.** G2-22: near set (group 2, 9 files) exit 0 in 13.3 s; whole suite exit 0 in 178.2 s.
- **Test** (passes on the code as it is, fails on G2-22):

```python
def test_gap_G2_22_a_draft_object_without_rounds_leaves_the_rounds_alone(sleeper_config) -> None:
    class Adapter:
        def get_draft(self, draft_id):
            return {"status": "pre_draft", "type": "snake", "settings": {}}

        def get_draft_picks(self, draft_id):
            return []

    update = SleeperSync(sleeper_config, adapter=Adapter()).poll(
        "d1", want_meta=True, slot_locked=False)
    assert update.rounds is None
```

### F-33. A failed poll stamps `last_success`: a dead feed reads `live` — wrong report

**Break G1-27** — `draft/service.py:854`: poll_once: a FAILED poll stamps last_success (a dead feed reads live)

```diff
+                self.health.last_success = time.time()
```

- **Input.** The sync raises on the very first poll (`RuntimeError: feed down`).
- **Code as it is.** `last_success is None`, `status() == 'failing'`.
- **With the break.** `last_success` is set to now (observed): `status()` is `live`, `sync.age_s` is 0 and no warning shows, while nothing has ever been delivered.
- **Who notices, when.** The owner from the first poll of a dead feed: the page and every MCP tool say the data is fresh.
- **Severity.** wrong report.
- **The run that stayed green.** G1-27: near set (group 1, 10 files) exit 0 in 23.2 s; whole suite exit 0 in 178.7 s.
- **Test** (passes on the code as it is, fails on G1-27):

```python
def test_gap_G1_27_a_failed_poll_is_not_a_success(rig) -> None:
    svc, _, _ = rig

    class Down(FakeSync):
        def poll(self, draft_id, *, want_meta, slot_locked):
            raise RuntimeError("feed down")

    svc._sync = Down()
    assert svc.poll_once() is False
    assert svc.health.last_success is None
    assert svc.health.status() == "failing"
```

### F-34. The pick before mine is told as my clock for the rival-pick count — wrong report

**Break G2-07** — `draft/live.py:168`: compute_view: 'on my clock' one pick early

```diff
-on_my_clock = picks_until == 0
+on_my_clock = picks_until is not None and picks_until <= 1
```

- **Input.** Seat 1 of 10 holds pick 20; 18 picks are made; pick 19 is on the clock.
- **Code as it is.** `picks_until_me == 1`, `opponent_picks_until_horizon == 1`, `grab_now == ['p019']`.
- **With the break.** `opponent_picks_until_horizon == 0` (observed): nobody is flagged `grab_now` and every survival reads 100% one pick before my turn.
- **Who notices, when.** The owner at the pick before the owner's own, on every turn: "nobody at risk" when the next pick can take the player the owner wants.
- **Severity.** wrong report.
- **The run that stayed green.** G2-07: near set (group 2, 9 files) exit 0 in 11.2 s; whole suite exit 0 in 174.7 s.
- **Test** (passes on the code as it is, fails on G2-07):

```python
def test_gap_G2_07_the_pick_before_mine_has_one_rival_pick(sleeper_config) -> None:
    board = _board_of(60)
    picks = [Pick(n, (n - 1) // 10 + 1, my_slot_on_clock(n, 10, 20), f"p{n:03d}")
             for n in range(1, 19)]  # 18 made; seat 1 holds pick 20
    view = compute_view(board, picks, my_slot=1, config=sleeper_config, rounds=20)
    assert (view.current_pick, view.picks_until_me) == (19, 1)
    assert view.opponent_picks_until_horizon == 1
    assert [c.entry.player_id for c in view.best_available if c.grab_now] == ["p019"]
```

### F-35. A seat one past the league is accepted — wrong report

**Break G2-11** — `draft/live.py:155`: compute_view: slot teams+1 accepted

```diff
-if my_slot and not 1 <= my_slot <= teams:
+if my_slot and not 1 <= my_slot <= teams + 1:
```

- **Input.** `--slot 11` in a 10-team league.
- **Code as it is.** `ValueError: draft slot 11 out of range`: loud.
- **With the break.** No error (observed `DID NOT RAISE`): snake numbers for seat 11 are computed and no pick is ever mine.
- **Who notices, when.** The owner after a typo at start; nothing is flagged.
- **Severity.** wrong report.
- **The run that stayed green.** G2-11: near set (group 2, 9 files) exit 0 in 11.0 s; whole suite exit 0 in 170.8 s.
- **Test** (passes on the code as it is, fails on G2-11):

```python
def test_gap_G2_11_a_seat_outside_the_league_is_refused(sleeper_config) -> None:
    with pytest.raises(ValueError):
        compute_view(_board_of(30), [], my_slot=sleeper_config.num_teams + 1,
                     config=sleeper_config, rounds=20)
```

### F-36. The round number is one too high at the last pick of every round — wrong report

**Break G2-28** — `server/state.py:724`: state clock: round number off at every round end

```diff
-"round": (view.current_pick - 1) // service.config.num_teams + 1,
+"round": view.current_pick // service.config.num_teams + 1,
```

- **Input.** 10-team draft, pick 10 on the clock.
- **Code as it is.** `(current_pick, round, label) == (10, 1, 'R1.10')`.
- **With the break.** `(10, 2, 'R1.10')` (observed): `clock.round` (and the MCP `round`) read 2 while the label says R1.10.
- **Who notices, when.** The owner at every tenth pick (every last pick of a round). A skipped browser test might see the page's use of it.
- **Severity.** wrong report.
- **The run that stayed green.** G2-28: near set (group 2, 9 files) exit 0 in 17.6 s; whole suite exit 0 in 170.8 s.
- **Test** (passes on the code as it is, fails on G2-28):

```python
def test_gap_G2_28_the_round_turns_at_the_last_pick_of_a_round(rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(9))  # pick 10 is on the clock: still round 1 of a 10-team draft
    clock = build_state(svc)["clock"]
    assert (clock["current_pick"], clock["round"], clock["label"]) == (10, 1, "R1.10")
```

### F-37. The next hand mark is announced for the pick already made — wrong report

**Break G2-30** — `server/state.py:618`: _next_mark: the pick the next hand mark lands on, off by one

```diff
-    pick_no = base + len(session.manual_picks) + 1
+    pick_no = base + len(session.manual_picks)
```

- **Input.** Five synced picks; my seat is 6.
- **Code as it is.** `next_mark == {'pick_no': 6, 'slot': 6, 'is_mine': True}`.
- **With the break.** `{'pick_no': 5, 'slot': 5, 'is_mine': False}` (observed): the page tells the owner the next mark is not the owner's when it is.
- **Who notices, when.** The owner on every hand-mirrored draft: the page's "your pick" cue is one pick late. (`test_ui_desktop.py`, skipped here, covers the label.)
- **Severity.** wrong report.
- **The run that stayed green.** G2-30: near set (group 2, 9 files) exit 0 in 14.3 s; whole suite exit 0 in 181.7 s.
- **Test** (passes on the code as it is, fails on G2-30):

```python
def test_gap_G2_30_the_next_hand_mark_lands_after_the_last_synced_pick(rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(5))
    svc.session.slot = 6
    assert build_state(svc)["next_mark"] == {"pick_no": 6, "slot": 6, "is_mine": True}
```

### F-38. The pin reported beside the live seat is the config's, not the operator's — wrong report

**Break G2-31** — `draft/sync.py:403`: EspnSync: pinned seat prefers the config pin to --slot

```diff
-            self._slot_override if self._slot_override is not None else self._slot_fallback
+            self._slot_fallback if self._slot_fallback is not None else self._slot_override
```

- **Input.** ESPN with `--slot 3` and a config pin of 5.
- **Code as it is.** `Identity(slot=3, source='override', pinned_slot=3)`.
- **With the break.** `pinned_slot=5` (observed): the SEAT DRIFT line compares the platform with the wrong pin.
- **Who notices, when.** The owner reading the log: it names a pin not given.
- **Severity.** wrong report.
- **The run that stayed green.** G2-31: near set (group 2, 9 files) exit 0 in 24.7 s; whole suite exit 0 in 140.6 s.
- **Test** (passes on the code as it is, fails on G2-31):

```python
def test_gap_G2_31_the_pin_reported_beside_the_derivation_is_the_operators(
    detail, espn_config
) -> None:
    sync = EspnSync(espn_config, adapter=_adapter(detail, detail["_my_swid"]),
                    bridge=EspnIdBridge({}), slot_override=3, slot_fallback=5)
    ident = sync.poll(None, want_meta=True, slot_locked=False).identity
    assert (ident.slot, ident.source, ident.pinned_slot) == (3, "override", 3)
```

### F-39. One pick undone counts as a delivery and resets the silence clock — wrong report

**Break G1-10** — `draft/service.py:689`: _apply: a SHRUNK slate counts as a delivery and clears the silence warning

```diff
-            if after != before and after[0] >= before[0]:
+            if after != before:
```

- **Input.** 40 picks; at +170 s the commissioner undoes pick 40 (39 come back).
- **Code as it is.** `last_pick_change` is unchanged (the code's comment: a shrunk slate is not evidence the feed works).
- **With the break.** `last_pick_change` moves to now (observed): the 180-second warning is pushed back by an undo.
- **Who notices, when.** The owner when a feed that has stopped delivering shows one undo; the alarm comes late.
- **Severity.** wrong report.
- **The run that stayed green.** G1-10: near set (group 1, 10 files) exit 0 in 27.6 s; whole suite exit 0 in 161.6 s.
- **Test** (passes on the code as it is, fails on G1-10):

```python
def test_gap_G1_10_one_pick_undone_is_not_a_delivery(rig) -> None:
    svc, _, _ = rig
    feed(rig, slate(40))
    before = svc.health.last_pick_change
    feed(rig, slate(39))  # the commissioner undoes pick 40: taken at once
    assert len(svc.session.picks) == 39
    assert svc.health.last_pick_change == before
```

### F-40. `draft_status` says "on the clock" one pick early — wrong report

**Break G6-12** — `server/mcp.py:618`: draft_status: on the clock one pick early

```diff
-"i_am_on_the_clock": clock["picks_until_me"] == 0,
+"i_am_on_the_clock": clock["picks_until_me"] in (0, 1),
```

- **Input.** Two picks made; pick 3 is on the clock; my seat is 4.
- **Code as it is.** `(current_pick, picks_until_mine, i_am_on_the_clock) == (3, 1, False)`.
- **With the break.** `i_am_on_the_clock: True` (observed).
- **Who notices, when.** The owner asking Claude "am I up?" one pick before the owner's turn.
- **Severity.** wrong report.
- **The run that stayed green.** G6-12: near set (group 6, 6 files) exit 0 in 21.0 s; whole suite exit 0 in 172.1 s.
- **Test** (passes on the code as it is, fails on G6-12):

```python
@pytest.mark.anyio
async def test_gap_G6_12_the_pick_before_mine_is_not_my_clock(service: CockpitService) -> None:
    service.session.picks = [Pick(n, 1, n, f"p{n:03d}") for n in (1, 2)]  # pick 3 is on the clock
    body = await _call(service, "draft_status")
    assert (body["current_pick"], body["picks_until_mine"], body["i_am_on_the_clock"]) == (3, 1, False)
```

### F-41. `best_available(position=...)` filters the served slice, not every available player — wrong report

**Break G6-15** — `server/mcp.py:659`: best_available: the position filter runs over the served slice

```diff
-rows = s["best_available"] if view is None else _full_rows(service, view, s)
+rows = s["best_available"]
```

- **Input.** 300+ linebackers left, 30 of them in the served slice (top 60 plus 30 per position).
- **Code as it is.** `available_matching == 340`.
- **With the break.** `30` (observed): the tool says 30 linebackers exist.
- **Who notices, when.** The owner asking for a deep position (the documented "2 LBs when 1,136 exist" failure).
- **Severity.** wrong report.
- **The run that stayed green.** G6-15: near set (group 6, 6 files) exit 0 in 16.6 s; whole suite exit 0 in 153.3 s.
- **Test** (passes on the code as it is, fails on G6-15):

```python
@pytest.mark.anyio
async def test_gap_G6_15_a_position_filter_reads_every_available_player(
    service: CockpitService,
) -> None:
    entries = [live_entry(f"w{i:03d}", "WR", 500 - i, adp=float(i)) for i in range(1, 61)]
    entries += [live_entry(f"l{i:03d}", "LB", 300 - i, adp=None) for i in range(1, 341)]
    service.board = DraftBoard("league_a", entries)
    service.session.picks = []
    body = await _call(service, "best_available", position="LB", limit=5)
    assert body["available_matching"] == 340
```

### F-42. A typed team code is searched inside player names — wrong report

**Break G6-04** — `server/mcp.py:154`: _code_in_name: a team code is searched inside names (TB -> Amon-Ra St. Brown)

```diff
-    return name.startswith(q) or f" {q} " in f" {name} "
+    return q in name
```

- **Input.** `player_lookup('NE')`: the New England D/ST is named `NE`; a player is named `Kenneth Madeup`.
- **Code as it is.** Hits: only the defence `r0`.
- **With the break.** `['r0', 'r1']` (observed): `NE` is found inside `Kenneth`; the answer reports an extra "drafted" or available player.
- **Who notices, when.** The owner asking for a defence by its code; the same shape as mcp-answers finding 9, re-opened.
- **Severity.** wrong report.
- **The run that stayed green.** G6-04: near set (group 6, 6 files) exit 0 in 17.0 s; whole suite exit 0 in 174.9 s.
- **Test** (passes on the code as it is, fails on G6-04):

```python
def test_gap_G6_04_a_typed_team_code_is_not_searched_inside_names() -> None:
    rows = _rows(("NE", "DEF", "NE"), ("Kenneth Madeup", "RB", "XX"))
    assert [r["id"] for r in _match_names("NE", rows)] == ["r0"]
```

### F-43. The exact spelling without spaces no longer comes before a longer name — wrong report

**Break G6-05** — `server/mcp.py:182`: _match_names: spaces-removed comparison for exact dropped (CeeDee)

```diff
-        if q == name or q_tight == tight:
+        if q == name:
```

- **Input.** Rows `CeeDee Madeupson`, `CeeDee Madeup`; typed `Cee Dee Madeup`.
- **Code as it is.** `['r1', 'r0']`: the exact name first.
- **With the break.** `['r0', 'r1']` (observed): `compare` takes the first fit and compares the wrong man.
- **Who notices, when.** The owner comparing two players whose names share a start.
- **Severity.** wrong report.
- **The run that stayed green.** G6-05: near set (group 6, 6 files) exit 0 in 14.8 s; whole suite exit 0 in 166.1 s.
- **Test** (passes on the code as it is, fails on G6-05):

```python
def test_gap_G6_05_the_exact_spelling_without_spaces_comes_before_a_longer_name() -> None:
    rows = _rows(("CeeDee Madeupson", "WR", "XX"), ("CeeDee Madeup", "WR", "XX"))
    assert [r["id"] for r in _match_names("Cee Dee Madeup", rows)] == ["r1", "r0"]
```

### F-44. A partial name typed with other spacing finds nobody — wrong report

**Break G6-06** — `server/mcp.py:184`: _match_names: spaces-removed comparison for partial dropped

```diff
-(q in name or q_tight in tight)
+(q in name)
```

- **Input.** Typed `Cee Dee Made`; board has `CeeDee Madeup`.
- **Code as it is.** `['r0']`.
- **With the break.** `[]` (observed): "matched nobody on the board or among the picks".
- **Who notices, when.** The owner typing a name by ear.
- **Severity.** wrong report.
- **The run that stayed green.** G6-06: near set (group 6, 6 files) exit 0 in 17.6 s; whole suite exit 0 in 183.3 s.
- **Test** (passes on the code as it is, fails on G6-06):

```python
def test_gap_G6_06_a_partial_name_typed_with_other_spacing_is_found() -> None:
    rows = _rows(("CeeDee Madeup", "WR", "XX"))
    assert [r["id"] for r in _match_names("Cee Dee Made", rows)] == ["r0"]
```

### F-45. A run of exactly five is called medium — wrong report

**Break G5-11** — `server/state.py:280`: _runs: severity boundary at 5

```diff
-"high" if (hot or count >= 5) else "medium"
+"high" if (hot or count > 5) else "medium"
```

- **Input.** Five WRs in the last ten picks.
- **Code as it is.** `[('WR', 5, 'high')]`.
- **With the break.** `'medium'` (observed): sorting and the page's colour follow the severity.
- **Who notices, when.** The owner when the fifth in a row goes; the alert is quieter than the rule says.
- **Severity.** wrong report.
- **The run that stayed green.** G5-11: near set (group 5, 13 files) exit 0 in 53.4 s; whole suite exit 0 in 183.8 s.
- **Test** (passes on the code as it is, fails on G5-11):

```python
def test_gap_G5_11_five_of_ten_at_one_position_is_a_high_run(tmp_path, sleeper_config) -> None:
    entries = [live_entry(f"p{i:03d}", "WR", 300 - i, adp=float(i)) for i in range(1, 40)]
    picks = [_pk(n, f"p{n:03d}") for n in range(1, 6)]  # five WRs, nobody else
    runs = build_state(_service(tmp_path, sleeper_config, entries, picks=picks))["runs"]
    assert [(r["position"], r["count"], r["severity"]) for r in runs] == [("WR", 5, "high")]
```

### F-46. A QB run in a one-QB league is called a SUPERFLEX run — wrong report

**Break G5-12** — `server/state.py:273`: _runs: a QB run in a 1-QB league is called a SUPERFLEX run

```diff
-hot = position == "QB" and superflex
+hot = position == "QB"
```

- **Input.** League B (8 teams, 1 QB): three QBs in the first three picks.
- **Code as it is.** `[('QB', 'medium', False)]`: no superflex wording.
- **With the break.** `[('QB', 'high', True)]` (observed): "SUPERFLEX QB RUN", severity high, and it leads the column.
- **Who notices, when.** The owner in League B at the first QB run: a false alarm in the words reserved for League A.
- **Severity.** wrong report.
- **The run that stayed green.** G5-12: near set (group 5, 13 files) exit 0 in 40.6 s; whole suite exit 0 in 168.9 s.
- **Test** (passes on the code as it is, fails on G5-12):

```python
def test_gap_G5_12_a_qb_run_in_a_one_qb_league_is_not_a_superflex_run(tmp_path, espn_config) -> None:
    entries = [live_entry(f"q{i:02d}", "QB", 300 - i, adp=float(i)) for i in range(1, 12)]
    picks = [_pk(n, f"q{n:02d}", teams=8) for n in range(1, 4)]
    runs = build_state(_service(tmp_path, espn_config, entries, slot=3, picks=picks))["runs"]
    assert [(r["position"], r["severity"], "SUPERFLEX" in r["text"]) for r in runs] == [
        ("QB", "medium", False)]
```

### F-47. The run window holds nine picks, not ten — wrong report

**Break G5-26** — `server/state.py:244`: _counts_last10: a window of nine

```diff
-    for p in service.session.effective_picks()[-RUN_WINDOW:]:
+    for p in service.session.effective_picks()[-RUN_WINDOW + 1:]:
```

- **Input.** QBs at picks 1, 3 and 6 of the last ten.
- **Code as it is.** `counts_last10['QB'] == 3` and a QB run is listed.
- **With the break.** `2` (observed): no run.
- **Who notices, when.** The owner when the run straddles the oldest pick of the window.
- **Severity.** wrong report.
- **The run that stayed green.** G5-26: near set (group 5, 13 files) exit 0 in 43.9 s; whole suite exit 0 in 191.0 s.
- **Test** (passes on the code as it is, fails on G5-26):

```python
def test_gap_G5_26_the_run_window_is_ten_picks(tmp_path, sleeper_config) -> None:
    entries = ([live_entry(f"q{i:02d}", "QB", 300 - i, adp=float(i)) for i in range(1, 5)]
               + [live_entry(f"w{i:02d}", "WR", 200 - i, adp=float(50 + i)) for i in range(1, 12)])
    ids = ["q01", "w01", "q02", "w02", "w03", "q03", "w04", "w05", "w06", "w07"]  # QBs at 1, 3, 6
    picks = [_pk(n, pid) for n, pid in enumerate(ids, start=1)]
    state = build_state(_service(tmp_path, sleeper_config, entries, picks=picks))
    assert state["counts_last10"]["QB"] == 3
    assert any(r["position"] == "QB" and r["count"] == 3 for r in state["runs"])
```

### F-48. A paused draft reads as not started — wrong report

**Break G5-34** — `server/state.py:649`: draft.started: a paused draft is 'not started'

```diff
-"started": session.draft_status not in ("pre_draft", ""),
+"started": session.draft_status not in ("pre_draft", "", "paused"),
```

- **Input.** Sleeper pauses the draft: `status 'paused'`.
- **Code as it is.** `draft.started is True`.
- **With the break.** `False` (observed): the page says "Draft not started" during a pause (`test_ui_*` that read `started` are skipped here).
- **Who notices, when.** The owner during a pause.
- **Severity.** wrong report.
- **The run that stayed green.** G5-34: near set (group 5, 13 files) exit 0 in 47.2 s; whole suite exit 0 in 206.0 s.
- **Test** (passes on the code as it is, fails on G5-34):

```python
def test_gap_G5_34_a_paused_draft_has_started(tmp_path, sleeper_config) -> None:
    svc = _service(tmp_path, sleeper_config, [live_entry("p001", "WR", 100, adp=1)])
    svc.session.draft_status = "paused"
    assert build_state(svc)["draft"]["started"] is True
```

### F-49. The data-age line calls exactly 7.0 days stale — wrong report

**Break G5-07** — `server/state.py:541`: data age: stale at exactly 7.0 days

```diff
-"stale": (days is not None and days > STALE_AFTER_DAYS),
+"stale": (days is not None and days >= STALE_AFTER_DAYS),
```

- **Input.** Oldest input 7.0 days (the readout rounds to 0.1 day, so the whole 6.95 to 7.05 band reads 7.0).
- **Code as it is.** `(oldest_days, stale) == (7.0, False)`: stale is "older than 7 days".
- **With the break.** `stale: True` (observed): the warning arrives up to 2.4 hours early.
- **Who notices, when.** The owner, once. Cosmetic.
- **Severity.** wrong report.
- **The run that stayed green.** G5-07: near set (group 5, 13 files) exit 0 in 39.2 s; whole suite exit 0 in 184.7 s.
- **Test** (passes on the code as it is, fails on G5-07):

```python
def test_gap_G5_07_exactly_seven_days_is_not_stale(tmp_path, sleeper_config, monkeypatch) -> None:
    import audible.adapters.nflverse as nfl
    monkeypatch.setattr(nfl, "cache_summary", lambda: {"keys": 1, "oldest_age_s": 7.0 * 86400})
    monkeypatch.setattr(st, "_sleeper_input_ages", lambda service: [])
    svc = _service(tmp_path, sleeper_config, [live_entry("p001", "WR", 100, adp=1)])
    data = build_state(svc)["data"]
    assert (data["oldest_days"], data["stale"]) == (7.0, False)
```

### F-50. `/healthz` answers 200 for an empty board — wrong report

**Break G8-07** — `server/app.py:179`: /healthz: an empty board is 'ok'

```diff
-        elif not board.entries:
+        elif False:
```

- **Input.** Board built with no players (every projection empty).
- **Code as it is.** 503 with `problems == ['board is empty']`.
- **With the break.** 200 with `problems == []` (observed).
- **Who notices, when.** Haven's readiness probe says healthy for a board with nobody on it (season-2027 F4 shape).
- **Severity.** wrong report.
- **The run that stayed green.** G8-07: near set (group 8, 5 files) exit 0 in 7.8 s; whole suite exit 0 in 168.5 s.
- **Test** (passes on the code as it is, fails on G8-07):

```python
def test_gap_G8_07_an_empty_board_fails_the_probe(tmp_path, sleeper_config) -> None:
    svc = _service(tmp_path, sleeper_config, [])
    r = TestClient(create_app(svc, warm=False)).get("/healthz")
    assert (r.status_code, r.json()["problems"]) == (503, ["board is empty"])
```

### F-51. `/healthz` says `network` when everything came from disk — wrong report

**Break G8-09** — `server/app.py:206`: /healthz: origin disk/network swapped

```diff
-"disk" if data["from_network"] == 0 and data["from_disk"] else
-                    "network" if data["from_disk"] == 0 and data["from_network"] else
+"network" if data["from_network"] == 0 and data["from_disk"] else
+                    "disk" if data["from_disk"] == 0 and data["from_network"] else
```

- **Input.** Cache summary: 3 from disk, 0 from network.
- **Code as it is.** `data.origin == 'disk'`.
- **With the break.** `'network'` (observed).
- **Who notices, when.** The owner reading the probe to judge how fresh the board is.
- **Severity.** wrong report.
- **The run that stayed green.** G8-09: near set (group 8, 5 files) exit 0 in 7.1 s; whole suite exit 0 in 133.9 s.
- **Test** (passes on the code as it is, fails on G8-09):

```python
def test_gap_G8_09_healthz_says_disk_when_everything_came_from_disk(
    tmp_path, sleeper_config, monkeypatch
) -> None:
    monkeypatch.setattr(nflverse, "cache_summary", lambda: {
        "keys": 3, "oldest_age_s": 10.0, "newest_age_s": 1.0, "from_disk": 3, "from_network": 0})
    svc = _service(tmp_path, sleeper_config)
    svc.health.last_success = time.time()
    body = TestClient(create_app(svc, warm=False)).get("/healthz").json()
    assert body["data"]["origin"] == "disk"
```

### F-52. An empty answer is counted as read from disk — wrong report

**Break G7-16** — `adapters/nflverse.py:81`: cache_summary: empty answers counted as disk

```diff
-summary["from_disk"] = sum(1 for v in _ORIGINS.values() if v == "disk")
+summary["from_disk"] = sum(1 for v in _ORIGINS.values() if v != "network")
```

- **Input.** Origins: one `empty` (a schedule not yet published) and one `disk`.
- **Code as it is.** `(from_disk, from_network) == (1, 0)`.
- **With the break.** `(2, 0)` (observed): `/healthz` origin reads `disk` for an input that has no rows.
- **Who notices, when.** The owner in March or August when a schedule is empty.
- **Severity.** wrong report.
- **The run that stayed green.** G7-16: near set (group 7, 9 files) exit 0 in 23.4 s; whole suite exit 0 in 181.0 s.
- **Test** (passes on the code as it is, fails on G7-16):

```python
def test_gap_G7_16_an_empty_answer_is_not_counted_as_read_from_disk(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache_mod, "DEFAULT_CACHE_DIR", tmp_path)
    monkeypatch.setattr(nflverse, "_ORIGINS", {"schedules_2027": "empty", "ff_playerids": "disk"})
    summary = nflverse.cache_summary()
    assert (summary["from_disk"], summary["from_network"]) == (1, 0)
```

### F-53. An old state file's first-seen times are restamped at the restart — wrong report

**Break G3-10** — `draft/service.py:302`: from_json: old file no longer seeds first_seen from the picks

```diff
-        } or {p.player_id: p.first_seen for p in session.picks}
+        }
```

- **Input.** A file written before `first_seen_by_player` existed, one pick, no first_seen.
- **Code as it is.** `{'p001': None}`: unknown stays unknown.
- **With the break.** `{}` (observed): the next poll stamps the old pick "first seen" at the restart time, which is the bulk-reconciliation signature the field exists to detect.
- **Who notices, when.** Whoever reads the state file after a draft, to judge whether the feed trickled or arrived at once.
- **Severity.** wrong report.
- **The run that stayed green.** G3-10: near set (group 3, 7 files) exit 0 in 17.5 s; whole suite exit 0 in 178.9 s.
- **Test** (passes on the code as it is, fails on G3-10):

```python
def test_gap_G3_10_an_old_file_keeps_unknown_first_seen_unknown() -> None:
    old = {"league_key": "k", "picks": [{"pick_no": 1, "round": 1, "draft_slot": 1,
                                         "player_id": "p001"}]}
    assert DraftSession.from_json(old).first_seen_by_player == {"p001": None}
```

### F-54. ESPN rank 61 is not marked confident — cosmetic

**Break G5-15** — `server/state.py:64`: _player: confidence boundary at rank 61

```diff
-espn_rank is not None and gap is not None and espn_rank >= GAP_CONFIDENT_FROM
+espn_rank is not None and gap is not None and espn_rank > GAP_CONFIDENT_FROM
```

- **Input.** A player ESPN ranks exactly 61.
- **Code as it is.** `vs_espn_confident is True` (the gap is trusted from rank 61).
- **With the break.** `False` (observed).
- **Who notices, when.** The owner: one row's gap is shown as untrusted.
- **Severity.** cosmetic.
- **The run that stayed green.** G5-15: near set (group 5, 13 files) exit 0 in 48.8 s; whole suite exit 0 in 164.6 s.
- **Test** (passes on the code as it is, fails on G5-15):

```python
def test_gap_G5_15_espn_rank_61_is_where_the_gap_becomes_confident(monkeypatch) -> None:
    from audible.draft.live import Candidate
    monkeypatch.setitem(st._rank_cache, "p001", 61)
    cand = Candidate(live_entry("p001", "WR", 100, adp=1), grab_now=False, survival=1.0,
                     fills_need=True)
    assert st._player(cand, gaps={"p001": 3})["vs_espn_confident"] is True
```

### F-55. A position serves 31 rows, not 30 — cosmetic

**Break G5-18** — `server/state.py:138`: served pool: 31 per position

```diff
-            if depth >= PER_POSITION_DEPTH:
+            if depth > PER_POSITION_DEPTH:
```

- **Input.** 60 WRs in the global top and 60 LBs deeper.
- **Code as it is.** 30 LB rows are served.
- **With the break.** 31 (observed).
- **Who notices, when.** Nobody: one more row per position in the payload.
- **Severity.** cosmetic.
- **The run that stayed green.** G5-18: near set (group 5, 13 files) exit 0 in 58.3 s; whole suite exit 0 in 184.4 s.
- **Test** (passes on the code as it is, fails on G5-18):

```python
def test_gap_G5_18_each_position_serves_thirty_rows_not_thirty_one(tmp_path, sleeper_config) -> None:
    entries = [live_entry(f"w{i:03d}", "WR", 400 - i, adp=float(i)) for i in range(1, 61)] + [
        live_entry(f"l{i:03d}", "LB", 100 - i, adp=None) for i in range(1, 61)]
    svc = _service(tmp_path, sleeper_config, entries)
    served = st._served_pool(svc, svc.view())
    assert sum(1 for c in served if c.entry.position == "LB") == 30
```

### F-56. A locked Sleeper seat is derived again every metadata poll — cosmetic

**Break G1-32** — `draft/sync.py:146`: Sleeper: a locked seat is re-derived on every metadata poll (two extra requests)

```diff
-            identity=None if slot_locked else self._identity(draft),
+            identity=self._identity(draft),
```

- **Input.** Seat locked (`draft_order` known), metadata poll.
- **Code as it is.** `update.identity is None`; two requests (users, rosters) are skipped.
- **With the break.** An `Identity` is built (observed): `get_rosters` is called once a minute for the rest of the draft.
- **Who notices, when.** Nobody; two extra requests a minute. (An exception from either would fail the poll.)
- **Severity.** cosmetic.
- **The run that stayed green.** G1-32: near set (group 1, 10 files) exit 0 in 20.7 s; whole suite exit 0 in 170.9 s.
- **Test** (passes on the code as it is, fails on G1-32):

```python
def test_gap_G1_32_a_locked_seat_is_not_derived_again(sleeper_config) -> None:
    from audible.draft.sync import SleeperSync

    class Adapter:
        def get_draft(self, draft_id):
            return {"status": "drafting", "type": "snake", "settings": {"rounds": 20},
                    "draft_order": {"u1": 4}}

        def get_draft_picks(self, draft_id):
            return []

        def get_rosters(self, league_id):
            raise AssertionError("the rosters are asked for although the seat is locked")

    update = SleeperSync(sleeper_config, adapter=Adapter()).poll(
        "d1", want_meta=True, slot_locked=True)
    assert update.identity is None
```

### F-57. The "no board row" warning repeats on every poll — cosmetic

**Break G4-05** — `draft/sync.py:300`: bridge: the unmatched warning is repeated every poll

```diff
-        if espn_id not in self.unmatched:
+        if True:
```

- **Input.** An ESPN id with no board row, read on five polls.
- **Code as it is.** One warning.
- **With the break.** Five (observed): a long draft writes the line on every 5-second poll for every unmatched pick (the 18 MB log of the 2026-09-08 draft is this shape).
- **Who notices, when.** The owner, if the log volume matters; cosmetic.
- **Severity.** cosmetic.
- **The run that stayed green.** G4-05: near set (group 4, 8 files) exit 0 in 8.9 s; whole suite exit 0 in 146.6 s.
- **Test** (passes on the code as it is, fails on G4-05):

```python
def test_gap_G4_05_an_unmatched_id_is_warned_once_not_every_poll(
    caplog, monkeypatch, espn_config
) -> None:
    bridge = EspnIdBridge({"1": "s1"})
    with caplog.at_level(logging.WARNING, logger="audible.cockpit"):
        for _ in range(5):
            assert bridge.to_board_id(999) == "999"
    assert len([r for r in caplog.records if "no board row" in r.getMessage()]) == 1
```

### F-58. The id bridge is rebuilt on every translation — cosmetic

**Break G4-12** — `draft/sync.py:283`: bridge: the map is never kept (rebuilt on every pick)

```diff
-        self._map = built
-            log.info("ESPN->board id bridge: %d players", len(self._map))
+        log.info("ESPN->board id bridge: %d players", len(built))
+            return built
```

- **Input.** Five picks translated.
- **Code as it is.** The catalog is read once (`[1]`).
- **With the break.** Five times (observed `5 == 1`): a 15 MB read per pick per poll, 128 picks every 5 seconds.
- **Who notices, when.** The owner, as a slow poll; no wrong answer.
- **Severity.** cosmetic.
- **The run that stayed green.** G4-12: near set (group 4, 8 files) exit 0 in 9.5 s; whole suite exit 0 in 176.1 s.
- **Test** (passes on the code as it is, fails on G4-12):

```python
def test_gap_G4_12_the_bridge_reads_the_catalog_once_not_once_per_pick(
    monkeypatch, espn_config
) -> None:
    import audible.adapters.sleeper as sleeper_mod

    reads: list[int] = []

    class Counting(_Sleeper):
        def get_players_catalog(self):
            reads.append(1)
            return self._catalog

    monkeypatch.setattr(sleeper_mod, "SleeperAdapter",
                        lambda: Counting({"s1": {"espn_id": "1"}, "s2": {"espn_id": "2"}}))
    bridge = EspnIdBridge()
    for espn_id in (1, 2, 1, 2, 1):
        bridge.to_board_id(espn_id)
    assert len(reads) == 1
```

### F-59. The bridge is not warmed when the sync is built — cosmetic

**Break G4-14** — `draft/sync.py:382`: EspnSync: the bridge is not warmed at startup

```diff
-            self._bridge.warm()
+            pass
```

- **Input.** `EspnSync(...)` is constructed.
- **Code as it is.** The catalog is read at construction (`[1]`).
- **With the break.** Not read until the first pick (observed `[]`): the cold catalog fetch moves to the worst moment (its stated reason for `warm()`).
- **Who notices, when.** The owner at the first pick on a cold cache.
- **Severity.** cosmetic.
- **The run that stayed green.** G4-14: near set (group 4, 8 files) exit 0 in 8.7 s; whole suite exit 0 in 165.7 s.
- **Test** (passes on the code as it is, fails on G4-14):

```python
def test_gap_G4_14_the_bridge_is_warmed_when_the_sync_is_built(
    monkeypatch, detail, espn_config
) -> None:
    import audible.adapters.sleeper as sleeper_mod

    reads: list[int] = []

    class Counting(_Sleeper):
        def get_players_catalog(self):
            reads.append(1)
            return self._catalog

    monkeypatch.setattr(sleeper_mod, "SleeperAdapter", lambda: Counting({}))
    monkeypatch.setenv("AUDIBLE_ESPN_NAME_MATCH", "0")
    EspnSync(espn_config, adapter=_adapter(detail, detail["_my_swid"]))
    assert reads == [1]  # read at startup, not on the first pick
```

### F-60. `stop()` does not tell the poll loop to stop — cosmetic

**Break G3-33** — `draft/service.py:882`: stop: the poll loop is never told to stop

```diff
-        self._stop.set()
+(line removed)
```

- **Input.** `start()`, then `stop()`.
- **Code as it is.** The thread has ended.
- **With the break.** The thread is alive after `stop()` returned (observed, after the 5 s join timeout).
- **Who notices, when.** The owner at shutdown: the loop keeps polling a closed adapter.
- **Severity.** cosmetic.
- **The run that stayed green.** G3-33: near set (group 3, 7 files) exit 0 in 21.6 s; whole suite exit 0 in 178.3 s.
- **Test** (passes on the code as it is, fails on G3-33):

```python
def test_gap_G3_33_stop_ends_the_poll_loop(rig) -> None:
    svc, fake, _ = rig
    svc._poll_interval_s = 0.01
    svc._sync = fake
    svc.start()
    thread = svc._thread
    svc.stop()
    assert thread is not None and not thread.is_alive()
```

### F-61. A start-failure reason has no length cap — cosmetic

**Break G8-15** — `server/app.py:68`: _start_failure_reason: no length cap

```diff
-    return f"{type(exc).__name__}: {text}"[:200]
+    return f"{type(exc).__name__}: {text}"
```

- **Input.** An exception whose message is 500 characters.
- **Code as it is.** At most 200 characters.
- **With the break.** 514 (observed).
- **Who notices, when.** The owner reading `/healthz`.
- **Severity.** cosmetic.
- **The run that stayed green.** G8-15: near set (group 8, 5 files) exit 0 in 8.0 s; whole suite exit 0 in 158.8 s.
- **Test** (passes on the code as it is, fails on G8-15):

```python
def test_gap_G8_15_a_start_failure_reason_is_capped() -> None:
    assert len(app_mod._start_failure_reason(RuntimeError("x" * 500))) <= 200
```

## Green and nothing to see

These stayed green under the whole suite and I could not make any answer, action or message differ. Each has its reason; none is a style point.

| break | file:line | what it did | why nothing changes |
|---|---|---|---|
| G1-02 | `draft/sync.py:354` | espn_picks: ESPN picks no longer sorted | Every consumer sorts again: `effective_picks` sorts, `_hold` sorts its own key, the clock reads `max`; only `_pick_fingerprint` reads `picks[-1]`. G1-29 removes the second sort; with BOTH removed the whole suite is still green (`1639 passed, 147 skipped, 1 xfailed`). Visible only where a platform delivers picks out of order, which no recorded body does. |
| G1-29 | `draft/service.py:322` | effective_picks: hand picks are not merged in pick order | The synced picks are already sorted (G1-02) and hand picks are numbered after the last synced pick, so the concatenation is in order. Same double guard as G1-02. |
| G2-12 | `draft/identity.py:98` | usable_slot: seat 0 is a usable derivation | Seat 0: no platform numbers seats from 0 (ESPN `enumerate(start=1)`; Sleeper's `draft_order` is 1-based in the fixture), so `usable_slot(0)` is never asked on a real body. |
| G3-01 | `draft/service.py:474` | restore: another league's file accepted | The path of the file already carries the league key, and the next two checks (season, league id) refuse every other league's file I could build; only a file with this season and this league id under another key would differ. |
| G3-18 | `draft/service.py:437` | save: reports success when the write failed | `save()`'s return value has no reader: its three callers in `src/` (`poll_once`, `mark_taken`, `undo_taken`) ignore it; the failure is logged as before. |
| G3-26 | `draft/service.py:152` | status: boundary at exactly 10 s | A boundary at exactly 10.0 s of a continuous clock; reached only with an injected `now`. |
| G3-29 | `draft/service.py:148` | status: redundant fail_streak branch removed | A branch whose answer the next line gives too (`fail_streak and age >= 30` and `age >= 30` both return `failing`). |
| G4-15 | `draft/sync.py:259` | bridge: negative ESPN ids (D/ST) skipped in the catalog | The catalog carries no `espn_id` for team defences (fixture: `HOU` and `LAR` have `None`), so the ids it would skip do not exist; defences come from the name-match supplement (G4-06, G4-11). |
| G5-03 | `server/state.py:412` | served_byes: schedule and usage overlay swapped | In production `load_usage` is handed `bye_weeks()`, so the schedule and the usage table never disagree; the overlay order matters only for a pinned table that disagrees (a QA gate). |
| G5-29 | `server/state.py:623` | _next_mark: redundant None test removed | Removes a redundant `session.slot is not None` (`slot == None` is False for an int). |
| G6-02 | `server/mcp.py:108` | _stem: a lone suffix word matches every player | A lone suffix word typed alone (`III`): nobody types it. It turns "matches by substring" into "nothing was typed". |
| G6-10 | `server/mcp.py:1091` | undo_taken note: includes the undone pick in 'moved' | The id undone is no longer in `now`, so adding it to `later` is filtered by `if i in now`. |
| G6-23 | `server/mcp.py:569` | _basis: says nobody fills a need when only some do | `candidate_pool` returns either only the need-fillers or every row when none fills a need, so "some fill, some do not" cannot reach `_basis` in forced mode. |
| G6-24 | `server/mcp.py:908` | player_lookup: total reported at exactly 5 | Adds `already_drafted_total: 5` when exactly five are listed: it repeats the length of the list shown. |
| G7-23 | `snapshot.py:196` | snapshot: every non-refresh run refused ('stored copy') | `cmd_snapshot` sets `PROJECTIONS_REFRESH = True` before it asks (`cli.py:471-472`, with `refreshing(guard_empty=True)`); no other caller takes a snapshot outside a refresh. |
| G7-26 | `snapshot.py:244` | FantasyPros: an empty answer is captured | `capture()` refuses an empty answer with the same words (`empty answer (0 rows)`) right after `rows()` returns. |
| G7-29 | `snapshot.py:33` | today_utc: the local date | Differs only on a host whose zone is not UTC, between local and UTC midnight; this machine and the cluster run UTC. |
| G8-21 | `server/app.py:121` | lifespan: the service is not stopped at shutdown | At shutdown the process ends and the poll thread is a daemon; `stop()` only closes the sync adapter. |

## Rules a decision or a review names, and how many breaks hit each

| rule | breaks | red | green: gap | green: no visible change |
|---|---:|---:|---:|---:|
| Manual picks are real picks (STATE.md, standing decisions) | 12: G1-14, G1-16, G1-17, G1-18, G1-29, G1-30, G1-31, G2-30, G3-16, G3-17, G3-32, G5-27 | 7 | 4 | 1 |
| Never invent a draft slot (STATE.md) | 9: G1-04, G2-11, G2-12, G2-13, G2-14, G2-34, G2-35, G2-36, G6-36 | 4 | 4 | 1 |
| The seat: `--slot` beats the live order beats the pin; the seat freezes once the draft runs (draft-sync F3, STATE.md) | 8: G2-13, G2-23, G2-24, G2-25, G2-27, G2-31, G2-33, G8-13 | 4 | 4 | 0 |
| A short or empty pick list is held, not applied (draft-sync F2) | 8: G1-07, G1-08, G1-09, G1-10, G1-12, G1-13, G1-19, G1-27 | 6 | 2 | 0 |
| One poll loop, one session; `None` means unchanged (STATE.md) | 6: G1-05, G1-32, G2-26, G3-30, G3-33, G4-19 | 2 | 4 | 0 |
| ESPN ids are translated, and a wrong match is worse than a miss (`espn_ids.py` docstring, STATE.md) | 15: G4-01, G4-02, G4-03, G4-04, G4-05, G4-06, G4-07, G4-08, G4-09, G4-10, G4-11, G4-12, G4-14, G4-15, G4-18 | 4 | 10 | 1 |
| A restored file is only for the same league, season and draft (season-2027 F2) | 8: G3-01, G3-02, G3-03, G3-04, G3-05, G3-06, G3-13, G3-14 | 7 | 0 | 1 |
| The silence detector: two pick clocks, armed by the wall clock, quiet when paused (STATE.md, draft-sync) | 11: G1-10, G1-27, G3-20, G3-21, G3-22, G3-23, G3-24, G3-25, G3-26, G3-27, G3-28 | 8 | 2 | 1 |
| `/healthz` says what is true: a dead feed stays 200 (review 2026-12-25, finding 5), an empty board is 503 | 4: G8-06, G8-07, G8-08, G8-09 | 1 | 3 | 0 |
| `bye` and `bye_week` are one fact (STATE.md) | 5: G5-03, G5-36, G5-37, G5-05, G5-06 | 4 | 0 | 1 |
| The Call and `recommend` rank value first; need binds only when every pick is committed (STATE.md) | 11: G5-22, G5-23, G5-24, G5-38, G6-17, G6-18, G6-19, G6-20, G6-21, G6-22, G6-23 | 8 | 2 | 1 |
| An empty answer is not a copy; the network is an update mechanism (cache.py, season-2027 F4) | 15: G7-01, G7-02, G7-03, G7-05, G7-06, G7-07, G7-08, G7-09, G7-10, G7-11, G7-12, G7-13, G7-14, G7-15, G7-16 | 12 | 3 | 0 |
| A snapshot is never a stored copy or an empty file (snapshot.py, season-2027 F7) | 13: G7-17, G7-18, G7-19, G7-20, G7-21, G7-22, G7-23, G7-24, G7-25, G7-26, G7-27, G7-28, G7-29 | 10 | 0 | 3 |
| No writes to any platform; the MCP token guards the local writes (STATE.md, mcp.py) | 6: G7-30, G7-31, G8-11, G8-12, G8-17, G8-18 | 0 | 6 | 0 |
| `mark_taken` takes an id on the board, a name is refused (mcp-answers 3) | 8: G4-16, G4-17, G6-07, G6-08, G6-09, G8-01, G8-02, G8-03 | 8 | 0 | 0 |

## The full table of breaks

`near` is the group's nearby test files (list under *How this was run*); a break that stayed green there was run against `tests`. "red" names the first failing test.

| id | file:line | break | outcome |
|---|---|---|---|
| M000 | `draft/live.py` | obvious break first: `my_slot_on_clock` no longer ends at the last pick | red: `test_live.py::test_no_phantom_slot_after_the_draft_ends` |
| G1-01 | `draft/live.py:53` | parse_picks: Sleeper picks no longer sorted by pick number | red: `test_live.py::test_parse_picks_sorts_and_skips_empty` |
| G1-02 | `draft/sync.py:354` | espn_picks: ESPN picks no longer sorted | GREEN, whole suite too: no visible change |
| G1-03 | `draft/sync.py:343` | espn_picks: the -1 placeholder slate counts as picks | red: `test_espn_sync.py::test_pre_draft_slate_yields_no_picks` |
| G1-04 | `draft/sync.py:350` | espn_picks: a pick by an unknown team is credited to seat 1 | GREEN, whole suite too: **gap F-14** |
| G1-05 | `draft/sync.py:133` | Sleeper: a stale draft id is no longer re-discovered | red: `test_replay.py::test_draft_id_is_rediscovered_when_the_pinned_id_is_wrong` |
| G1-06 | `draft/sync.py:107` | Sleeper: the OLDEST draft of the league is taken | GREEN, whole suite too: **gap F-03** |
| G1-07 | `draft/service.py:610` | _hold: one pick undone by the commissioner is now held, not taken | red: `test_draft_slate_rules.py::test_a_slate_shorter_by_one_is_taken_at_once` |
| G1-08 | `draft/service.py:630` | _hold: a rollback needs 4 polls instead of 3 | red: `test_draft_slate_rules.py::test_a_rollback_of_five_picks_followed_by_a_pick_every_poll_is_accep` |
| G1-09 | `draft/service.py:606` | _hold: a NEW draft id with fewer picks is held as a short list | red: `test_draft_slate_rules.py::test_a_new_draft_id_takes_its_short_list_at_once` |
| G1-10 | `draft/service.py:689` | _apply: a SHRUNK slate counts as a delivery and clears the silence warning | GREEN, whole suite too: **gap F-39** |
| G1-11 | `draft/service.py:734` | _apply: first_seen restamped on every poll | red: `test_recorded_draft_window.py::test_g4_the_state_file_distinguishes_a_live_trickle_from_a_bulk_` |
| G1-12 | `draft/service.py:715` | _apply: a held (short) list is applied after all | red: `test_draft_slate_rules.py::test_a_slate_shorter_by_five_is_held` |
| G1-13 | `draft/service.py:670` | _apply: pre_draft taken over while a list is held | red: `test_draft_slate_rules.py::test_an_espn_body_without_draft_detail_does_not_rewind_the_draft` |
| G1-14 | `draft/service.py:979` | _reconcile_manual: a hand pick the sync covers is no longer superseded (double count) | red: `test_recorded_draft_window.py::test_g3_a_hand_entered_pick_survives_the_sync_that_supersedes_it` |
| G1-15 | `draft/service.py:985` | _reconcile_manual: second contradiction no longer removes the hand pick | red: `test_draft_slate_rules.py::test_a_mistyped_hand_pick_is_taken_out_at_the_second_contradiction` |
| G1-16 | `draft/service.py:905` | _renumber_manual: hand picks numbered from the COUNT of synced picks, not the last pick number | GREEN, whole suite too: **gap F-09** |
| G1-17 | `draft/service.py:1009` | mark_taken: a player already taken can be marked again | red: `test_service.py::test_mark_taken_is_idempotent_and_reversible` |
| G1-18 | `draft/service.py:1031` | undo_taken: undoes the LAST hand pick whichever one was named | red: `test_service.py::test_undoing_from_the_middle_leaves_no_hole` |
| G1-19 | `draft/service.py:662` | _apply: a changed draft id from the platform is never taken | red: `test_draft_slate_rules.py::test_a_new_draft_id_takes_its_short_list_at_once` |
| G1-20 | `adapters/sleeper.py:141` | Sleeper 304: answers an empty slate instead of the last one | red: `test_adapters.py::test_pick_poll_sends_etag_and_reuses_last_body_on_304` |
| G1-21 | `adapters/sleeper.py:131` | Sleeper: the If-None-Match of ANOTHER draft is sent | red: `test_adapters.py::test_pick_poll_keeps_etags_per_draft` |
| G1-22 | `adapters/sleeper.py:137` | Sleeper: the cache-busting query is constant (edge-cached picks) | red: `test_adapters.py::test_pick_poll_bypasses_the_edge_cache` |
| G1-23 | `adapters/sleeper.py:130` | Sleeper: no-cache header dropped | red: `test_adapters.py::test_pick_poll_bypasses_the_edge_cache` |
| G1-24 | `draft/live.py:47` | parse_picks: a pick with no player id is counted | red: `test_live.py::test_parse_picks_sorts_and_skips_empty` |
| G1-25 | `draft/sync.py:450` | ESPN: the draft id reported is the season | red: `test_espn_sync.py::test_rounds_come_from_roster_structure` |
| G1-26 | `draft/sync.py:160` | espn_draft_status: two lines swapped | red: `test_espn_sync.py::test_status_maps_espns_two_booleans` |
| G1-27 | `draft/service.py:854` | poll_once: a FAILED poll stamps last_success (a dead feed reads live) | GREEN, whole suite too: **gap F-33** |
| G1-28 | `draft/sync.py:346` | espn_picks: pick numbers off by one | red: `test_espn_sync.py::test_real_picks_are_read_once_the_slate_fills` |
| G1-29 | `draft/service.py:322` | effective_picks: hand picks are not merged in pick order | GREEN, whole suite too: no visible change |
| G1-30 | `draft/service.py:917` | _renumber_manual: a hand pick is attributed to seat 0 | red: `test_service.py::test_a_manual_mark_is_a_real_pick` |
| G1-31 | `draft/service.py:917` | _renumber_manual: a hand pick has round 0 | red: `test_service.py::test_a_manual_mark_is_a_real_pick` |
| G1-32 | `draft/sync.py:146` | Sleeper: a locked seat is re-derived on every metadata poll (two extra requests) | GREEN, whole suite too: **gap F-56** |
| G2-01 | `draft/live.py:60` | snake_pick_numbers: even rounds off by one | red: `test_live.py::test_snake_pick_numbers` |
| G2-02 | `draft/live.py:61` | snake_pick_numbers: every round a round late | red: `test_live.py::test_snake_pick_numbers` |
| G2-03 | `draft/live.py:67` | next_pick_after: at-or-after becomes strictly after | red: `test_live.py::test_next_pick_after` |
| G2-04 | `draft/live.py:278` | my_slot_on_clock: the LAST pick of the draft has nobody on the clock | red: `test_live.py::test_no_phantom_slot_after_the_draft_ends` |
| G2-05 | `draft/live.py:282` | my_slot_on_clock: even rounds off by one | red: `test_live.py::test_slot_on_clock_snakes` |
| G2-06 | `draft/live.py:164` | compute_view: clock from the record count, not the pick numbers | red: `test_live.py::test_clock_survives_a_dropped_pick_record` |
| G2-07 | `draft/live.py:168` | compute_view: 'on my clock' one pick early | GREEN, whole suite too: **gap F-34** |
| G2-08 | `draft/live.py:174` | compute_view: survival horizon at-or-after the current pick (silences grab-now on my own turn) | red: `test_live.py::test_grab_now_is_live_while_i_am_on_the_clock` |
| G2-09 | `draft/live.py:176` | compute_view: rival picks count includes my own pick | red: `test_live.py::test_grab_now_is_live_while_i_am_on_the_clock` |
| G2-10 | `draft/live.py:258` | my_picks_remaining excludes the pick on the clock | red: `test_the_call_horizon.py::test_the_final_pick_says_so_and_is_not_called_unresolved` |
| G2-11 | `draft/live.py:155` | compute_view: slot teams+1 accepted | GREEN, whole suite too: **gap F-35** |
| G2-12 | `draft/identity.py:98` | usable_slot: seat 0 is a usable derivation | GREEN, whole suite too: no visible change |
| G2-13 | `draft/identity.py:159` | resolve_slot: an out-of-range derived seat is used | GREEN, whole suite too: **gap F-19** |
| G2-14 | `draft/identity.py:75` | seat_conflict: a platform that said nothing contradicts the pin | red: `test_seat_precedence.py::test_a_config_pin_is_CARRIED_when_the_platform_cannot_say` |
| G2-15 | `draft/identity.py:107` | roster_id_for_user: co-owner fallback removed | red: `test_service.py::test_roster_join_survives_ragged_membership` |
| G2-16 | `draft/identity.py:114` | user_id_for_name: case matters | red: `test_service.py::test_user_lookup_by_display_name` |
| G2-17 | `draft/identity.py:116` | user_id_for_name: username no longer matched | GREEN, whole suite too: **gap F-25** |
| G2-18 | `draft/sync.py:175` | espn_slot_by_team: seats numbered from 0 | red: `test_seat_precedence.py::test_a_config_pin_that_disagrees_LOSES_to_the_live_pick_order` |
| G2-19 | `draft/sync.py:212` | espn_my_team_id: SWID compared case-sensitively | GREEN, whole suite too: **gap F-26** |
| G2-20 | `draft/sync.py:215` | espn_my_team_id: co-owner not found | red: `test_espn_sync.py::test_a_co_owned_team_still_resolves` |
| G2-21 | `draft/sync.py:201` | espn_rounds: IR slot counted as a drafted round | red: `test_espn_sync.py::test_rounds_come_from_roster_structure` |
| G2-22 | `draft/sync.py:141` | Sleeper: a draft without settings.rounds gets 18 and overwrites the config's | GREEN, whole suite too: **gap F-32** |
| G2-23 | `draft/service.py:769` | _apply_identity: the seat freezes before the draft runs | GREEN, whole suite too: **gap F-08** |
| G2-24 | `draft/service.py:772` | _apply_identity: an explicit --slot no longer replaces a restored seat | red: `   audible.cockpit:service.py:800 SEAT DRIFT: pinned slot 3 but the platform says 7. Serving 7 ` |
| G2-25 | `draft/service.py:94` | ESPN pick_order seat no longer frozen mid-draft | GREEN, whole suite too: **gap F-07** |
| G2-26 | `draft/service.py:822` | poll_once: seat unresolved no longer forces a metadata poll | GREEN, whole suite too: **gap F-27** |
| G2-27 | `draft/service.py:832` | poll_once: slot_locked ignores an explicit --slot | red: `test_seat_precedence.py::test_an_explicit_slot_at_this_start_replaces_a_restored_seat_while_the` |
| G2-28 | `server/state.py:724` | state clock: round number off at every round end | GREEN, whole suite too: **gap F-36** |
| G2-29 | `server/state.py:744` | state: slack_picks adds the open slots instead of subtracting | near set green; whole suite red: `test_draft_completes.py::test_every_seat_ends_with_a_legal_lineup[1]` |
| G2-30 | `server/state.py:618` | _next_mark: the pick the next hand mark lands on, off by one | GREEN, whole suite too: **gap F-37** |
| G2-31 | `draft/sync.py:403` | EspnSync: pinned seat prefers the config pin to --slot | GREEN, whole suite too: **gap F-38** |
| G2-32 | `draft/live.py:202` | grab_now: one more player flagged as gone | near set green; whole suite red: `test_server.py::test_grab_now_and_survival_never_contradict` |
| G2-33 | `draft/live.py:92` | place_into_slots: flex slots filled before specific ones | red: `test_live.py::test_unfilled_slots` |
| G2-34 | `draft/sync.py:210` | espn_my_team_id: a missing SWID is not guarded | GREEN, whole suite too: **gap F-22** |
| G2-35 | `draft/sync.py:428` | EspnSync: with no pin and no derivation the seat is 'config_pin' with slot None, not unresolved | red: `test_seat_precedence.py::test_no_pin_and_no_derivation_is_unresolved` |
| G2-36 | `draft/identity.py:167` | resolve_slot: with no pin and no derivation the seat is 'config_pin' with slot None | red: `test_service.py::test_unresolved_when_draft_order_is_absent` |
| G3-01 | `draft/service.py:474` | restore: another league's file accepted | GREEN, whole suite too: no visible change |
| G3-02 | `draft/service.py:483` | restore: a file of another season accepted | red: `test_draft_state_file.py::test_a_file_without_season_counts_as_2026_and_its_league_id_is_not_co` |
| G3-03 | `draft/service.py:485` | restore: a file of another league id accepted | red: `test_draft_state_file.py::test_a_file_from_another_league_id_is_refused` |
| G3-04 | `draft/service.py:489` | restore: a file with no draft id yet is treated as another draft | red: `test_draft_state_file.py::test_a_restored_id_of_none_is_unknown_not_another_draft[night]` |
| G3-05 | `draft/service.py:481` | restore: a legacy file (no season) is taken for this season | red: `test_draft_state_file.py::test_a_file_without_season_counts_as_2026_and_its_league_id_is_not_co` |
| G3-06 | `draft/service.py:513` | restore: a restored draft id is trusted, not verified | red: `test_draft_state_file.py::test_restored_picks_show_at_once_but_the_first_poll_asks_the_league` |
| G3-07 | `draft/service.py:515` | restore: drafting_since not restored | red: `test_draft_state_file.py::test_the_same_given_draft_id_keeps_everything` |
| G3-08 | `draft/service.py:270` | to_json: superseded hand picks not written | red: `test_recorded_draft_window.py::test_provenance_survives_a_restart` |
| G3-09 | `draft/service.py:271` | to_json: contradiction counts not written | red: `test_draft_slate_rules.py::test_the_contradiction_count_survives_a_restart_and_a_file_without_i` |
| G3-10 | `draft/service.py:302` | from_json: old file no longer seeds first_seen from the picks | GREEN, whole suite too: **gap F-53** |
| G3-11 | `draft/service.py:471` | restore: a file missing a key raises at startup | GREEN, whole suite too: **gap F-23** |
| G3-12 | `draft/service.py:453` | _set_aside: a second aside overwrites the first | red: `test_draft_state_file.py::test_a_set_aside_never_replaces_an_earlier_one` |
| G3-13 | `draft/service.py:542` | _settle_restored_draft: the old session is kept after being set aside | red: `test_draft_state_file.py::test_another_draft_replaces_the_restored_session` |
| G3-14 | `draft/service.py:544` | _settle_restored_draft: old draft's silence anchor survives | red: `test_draft_state_file.py::test_the_new_draft_is_applied_to_an_empty_session` |
| G3-15 | `draft/service.py:848` | poll_once: the state is not saved after a poll | red: `test_draft_state_file.py::test_a_poll_and_a_hand_pick_at_once_both_succeed` |
| G3-16 | `draft/service.py:1017` | mark_taken: a hand mark is not saved | red: `test_draft_state_file.py::test_a_poll_and_a_hand_pick_at_once_both_succeed` |
| G3-17 | `draft/service.py:1035` | undo_taken: an undo is not saved | GREEN, whole suite too: **gap F-02** |
| G3-18 | `draft/service.py:437` | save: reports success when the write failed | GREEN, whole suite too: no visible change |
| G3-19 | `draft/service.py:431` | save: temp file left behind on a failed write | red: `   audible.cockpit:service.py:434 could not save draft state to /tmp/pytest-of-node/pytest-95/t` |
| G3-20 | `draft/service.py:952` | _draft_is_due: the due window is unbounded | red: `test_recorded_draft_window.py::test_the_wall_clock_anchor_is_bounded_at_both_ends` |
| G3-21 | `draft/service.py:940` | _draft_is_due: a complete draft is still due | red: `test_recorded_draft_window.py::test_the_wall_clock_anchor_is_bounded_at_both_ends` |
| G3-22 | `draft/service.py:701` | _apply: wall-clock arming of the silence detector removed | red: `test_recorded_draft_window.py::test_g2_the_recorded_window_is_a_draft_the_cockpit_never_warned_` |
| G3-23 | `draft/service.py:704` | _apply: a due draft's anchor is cleared by pre_draft | red: `test_recorded_draft_window.py::test_g2_the_recorded_window_is_a_draft_the_cockpit_never_warned_` |
| G3-24 | `draft/service.py:136` | pick_silence_s: measured from the OLDER anchor | red: `test_sync_staleness.py::test_a_pick_arriving_clears_the_warning` |
| G3-25 | `draft/service.py:142` | picks_stale: boundary at exactly 180 s | red: `test_sync_staleness.py::test_injection_a_zero_threshold_makes_the_warning_permanent` |
| G3-26 | `draft/service.py:152` | status: boundary at exactly 10 s | GREEN, whole suite too: no visible change |
| G3-27 | `draft/service.py:162` | a pause clears the silence anchor | red: `test_sync_staleness.py::test_a_pause_is_quiet_on_purpose_and_is_not_called_a_failure` |
| G3-28 | `draft/service.py:703` | a paused draft is called silent | red: `test_sync_staleness.py::test_a_pause_is_quiet_on_purpose_and_is_not_called_a_failure` |
| G3-29 | `draft/service.py:148` | status: redundant fail_streak branch removed | GREEN, whole suite too: no visible change |
| G3-30 | `draft/service.py:872` | start: a second start spawns a second poll loop | red: `test_service.py::test_only_one_poll_loop_can_start` |
| G3-31 | `server/app.py:115` | lifespan: the saved draft is not restored at startup | GREEN, whole suite too: **gap F-20** |
| G3-32 | `draft/service.py:324` | taken_ids: hand picks not counted | red: `test_service.py::test_mark_taken_is_idempotent_and_reversible` |
| G3-33 | `draft/service.py:882` | stop: the poll loop is never told to stop | GREEN, whole suite too: **gap F-60** |
| G4-01 | `draft/sync.py:279` | bridge: the name-match supplement overwrites the catalog | GREEN, whole suite too: **gap F-05** |
| G4-02 | `draft/sync.py:273` | bridge: a failing ESPN pool read is no longer survived | GREEN, whole suite too: **gap F-21** |
| G4-03 | `draft/sync.py:305` | bridge: every unmatched ESPN id becomes the same id | red: `test_espn_sync.py::test_real_picks_are_read_once_the_slate_fills` |
| G4-04 | `draft/sync.py:322` | bridge: every translation re-announced on every poll | near set green; whole suite red: `test_recorded_draft_window.py::test_the_id_bridge_announces_each_pick_once_not_once_per_poll` |
| G4-05 | `draft/sync.py:300` | bridge: the unmatched warning is repeated every poll | GREEN, whole suite too: **gap F-57** |
| G4-06 | `draft/espn_ids.py:74` | espn_ids: Washington (WSH) not aliased to WAS | GREEN, whole suite too: **gap F-06** |
| G4-07 | `draft/espn_ids.py:125` | espn_ids: two board players of one name -> first one taken | GREEN, whole suite too: **gap F-04** |
| G4-08 | `draft/espn_ids.py:125` | espn_ids: two ESPN ids of one name -> first one matched | GREEN, whole suite too: **gap F-04** |
| G4-09 | `draft/espn_ids.py:48` | espn_ids: name matching off by default | red: `test_opportunity_views.py::test_f13_the_espn_supplement_matches_the_accent_and_the_hyphen` |
| G4-10 | `draft/espn_ids.py:65` | espn_ids: pool rows with a nested `player` not read | red: `test_opportunity_views.py::test_f13_the_espn_supplement_matches_the_accent_and_the_hyphen` |
| G4-11 | `draft/espn_ids.py:92` | espn_ids: board D/ST keyed by name, not team | GREEN, whole suite too: **gap F-06** |
| G4-12 | `draft/sync.py:283` | bridge: the map is never kept (rebuilt on every pick) | GREEN, whole suite too: **gap F-58** |
| G4-13 | `draft/live.py:159` | compute_view: my own picks stay on the board | red: `test_draft_slate_rules.py::test_a_rollback_of_five_picks_followed_by_a_pick_every_poll_is_accep` |
| G4-14 | `draft/sync.py:382` | EspnSync: the bridge is not warmed at startup | GREEN, whole suite too: **gap F-59** |
| G4-15 | `draft/sync.py:259` | bridge: negative ESPN ids (D/ST) skipped in the catalog | GREEN, whole suite too: no visible change |
| G4-16 | `server/mcp.py:261` | off-board refusal: a partial name counts as a board player | near set green; whole suite red: `test_mcp_honest.py::test_3_off_board_with_a_name_no_board_player_has_is_recorded[Kenneth]` |
| G4-17 | `server/mcp.py:263` | off-board refusal: a team defence's name no longer refused | near set green; whole suite red: `test_mcp_honest.py::test_3_off_board_with_a_defence_by_city_nickname_or_code_is_refused[Denver ` |
| G4-18 | `draft/espn_ids.py:121` | espn_ids: ambiguous board side truncated before the uniqueness test | GREEN, whole suite too: **gap F-04** |
| G4-19 | `draft/sync.py:126` | Sleeper: a picks-only poll delivers no picks | GREEN, whole suite too: **gap F-01** |
| G5-01 | `server/state.py:579` | _bye_collisions: a single player is a collision | red: `test_byes.py::test_different_positions_on_one_bye_are_not_a_collision` |
| G5-02 | `server/state.py:567` | _bye_collisions: rivals' picks counted as mine | red: `test_byes.py::test_another_teams_picks_are_not_mine` |
| G5-03 | `server/state.py:412` | served_byes: schedule and usage overlay swapped | GREEN, whole suite too: no visible change |
| G5-04 | `server/state.py:392` | bye_weeks: served although the consistency check failed | red: `test_byes.py::test_a_failed_check_serves_no_byes_at_all` |
| G5-05 | `server/state.py:317` | bye window: a week-14 bye makes ALL byes refused | red: `test_byes.py::test_a_sound_schedule_passes_all_four` |
| G5-06 | `server/state.py:312` | bye aliases: the Rams have no bye | red: `test_byes.py::test_the_rams_alias_is_applied` |
| G5-07 | `server/state.py:541` | data age: stale at exactly 7.0 days | GREEN, whole suite too: **gap F-49** |
| G5-08 | `server/state.py:535` | data age: the NEWEST input is reported as the oldest | red: `test_data_age.py::test_old_catalog_under_fresh_nflverse_is_counted` |
| G5-09 | `server/state.py:500` | data age: last season's projection files are aged | red: `test_data_age.py::test_old_projection_set_under_fresh_everything_is_counted` |
| G5-10 | `server/state.py:268` | _runs: three of ten is not a run | near set green; whole suite red: `test_mcp_answers.py::test_each_run_rule_says_its_own_window_and_rule` |
| G5-11 | `server/state.py:280` | _runs: severity boundary at 5 | GREEN, whole suite too: **gap F-45** |
| G5-12 | `server/state.py:273` | _runs: a QB run in a 1-QB league is called a SUPERFLEX run | GREEN, whole suite too: **gap F-46** |
| G5-13 | `server/state.py:284` | _runs: a QB run no longer leads in superflex | red: `test_server.py::test_superflex_qb_run_outranks_other_runs` |
| G5-14 | `server/state.py:81` | _player: unpriced players shown as priced | red: `test_server.py::test_unpriced_players_are_available_not_absent` |
| G5-15 | `server/state.py:64` | _player: confidence boundary at rank 61 | GREEN, whole suite too: **gap F-54** |
| G5-16 | `server/state.py:147` | market cutoff: the two slack rounds dropped | red: `test_served_pool.py::test_the_rows_are_in_value_order_nobody_twice_and_the_mark_is_exact` |
| G5-17 | `server/state.py:162` | market-only rows: boundary at the cutoff | GREEN, whole suite too: **gap F-31** |
| G5-18 | `server/state.py:138` | served pool: 31 per position | GREEN, whole suite too: **gap F-55** |
| G5-19 | `server/state.py:216` | _roster_bench: starters shown as the bench | red: `test_served_pool.py::test_the_bench_is_my_picks_that_fill_no_slot` |
| G5-20 | `server/state.py:834` | _slot_week_points: marginal starter off by one (and IndexError on a short board) | red: `test_server.py::test_unpriced_players_are_available_not_absent` |
| G5-21 | `server/state.py:895` | _score_rows: bye penalty in slot-weeks, not points | red: `test_the_call_value_first.py::test_seat_three_pick_115_is_not_the_unowned_kicker` |
| G5-22 | `server/state.py:930` | _the_call: drafted players offered as alternatives | GREEN, whole suite too: **gap F-11** |
| G5-23 | `server/state.py:945` | _the_call: market-only rows enter the call | red: `test_served_pool.py::test_nothing_but_the_mark_changed_in_the_state_or_in_recommend` |
| G5-24 | `server/state.py:952` | _the_call: next pick is the current one when on the clock | red: `test_the_call_horizon.py::test_every_surface_measures_to_my_following_pick` |
| G5-25 | `server/state.py:225` | _recent_picks: the FIRST twelve picks | near set green; whole suite red: `test_mcp_names.py::test_recent_picks_rows_keep_their_shape_and_include_hand_picks_holds_today[a` |
| G5-26 | `server/state.py:244` | _counts_last10: a window of nine | GREEN, whole suite too: **gap F-47** |
| G5-27 | `server/state.py:599` | _undo: Undo names the FIRST hand pick | GREEN, whole suite too: **gap F-10** |
| G5-28 | `server/state.py:694` | state sync: picks_stale always false | near set green; whole suite red: `test_mcp_honest.py::test_1_every_tool_carries_the_pick_silence_alarm[draft_status-kwargs0]` |
| G5-29 | `server/state.py:623` | _next_mark: redundant None test removed | GREEN, whole suite too: no visible change |
| G5-30 | `draft/live.py:92` | place_into_slots: eligibility test inverted to set difference | red: `test_recommend_bench.py::test_flex_filled_by_a_backup_does_not_hand_the_pick_to_a_defence` |
| G5-32 | `draft/live.py:216` | candidate.fills_need: primary position only (a DL/LB hybrid fills no LB need) | GREEN, whole suite too: **gap F-13** |
| G5-33 | `draft/live.py:224` | starters_complete never true: bench-phase recommendations blank | near set green; whole suite red: `test_live.py::test_recommendations_survive_a_full_starting_lineup` |
| G5-34 | `server/state.py:649` | draft.started: a paused draft is 'not started' | GREEN, whole suite too: **gap F-48** |
| G5-35 | `server/state.py:746` | clock.complete: true after MY last pick while the room still drafts | near set green; whole suite red: `test_mcp_answers.py::test_recommend_is_empty_with_the_reason[the-pick-after-my-last]` |
| G5-36 | `server/state.py:94` | _player: no bye column | red: `test_byes.py::test_the_row_gains_exactly_one_fact_under_two_names` |
| G5-37 | `server/state.py:117` | _player: no bye_week on the MCP surface | red: `test_byes.py::test_the_row_gains_exactly_one_fact_under_two_names` |
| G5-38 | `server/state.py:946` | _the_call: slack not passed, so need never binds | GREEN, whole suite too: **gap F-12** |
| G6-01 | `server/mcp.py:186` | _match_names: partial matches before exact ones | red: `test_mcp_honest.py::test_9_a_text_that_begins_a_name_still_finds_him` |
| G6-02 | `server/mcp.py:108` | _stem: a lone suffix word matches every player | GREEN, whole suite too: no visible change |
| G6-03 | `server/mcp.py:127` | _team_codes: a typed team CODE no longer finds the defence | red: `test_mcp_names.py::test_lookup_finds_a_defence_by_city_nickname_or_code[asyncio-lar defense]` |
| G6-04 | `server/mcp.py:154` | _code_in_name: a team code is searched inside names (TB -> Amon-Ra St. Brown) | GREEN, whole suite too: **gap F-42** |
| G6-05 | `server/mcp.py:182` | _match_names: spaces-removed comparison for exact dropped (CeeDee) | GREEN, whole suite too: **gap F-43** |
| G6-06 | `server/mcp.py:184` | _match_names: spaces-removed comparison for partial dropped | GREEN, whole suite too: **gap F-44** |
| G6-07 | `server/mcp.py:289` | unknown_id_message: any text accepted as an id | red: `test_mcp_names.py::test_mark_taken_refuses_an_id_that_is_not_on_the_board[asyncio-zzz]` |
| G6-08 | `server/mcp.py:1046` | mark_taken: padded id not trimmed | red: `test_mcp_names.py::test_mark_taken_off_board_with_nothing_typed_is_refused[asyncio]` |
| G6-09 | `server/mcp.py:1050` | mark_taken: off_board with a board player's NAME no longer refused | red: `test_mcp_honest.py::test_3_off_board_with_a_board_players_name_is_refused_with_his_id[Kenneth W` |
| G6-10 | `server/mcp.py:1091` | undo_taken note: includes the undone pick in 'moved' | GREEN, whole suite too: no visible change |
| G6-11 | `server/mcp.py:1095` | undo_taken note: 'mine' flag inverted | red: `test_mcp_honest.py::test_6_undo_of_an_earlier_mark_names_who_moved_and_where` |
| G6-12 | `server/mcp.py:618` | draft_status: on the clock one pick early | GREEN, whole suite too: **gap F-40** |
| G6-13 | `server/mcp.py:629` | draft_status: hand-mirrored draft reads as not started | red: `test_mcp_answers.py::test_draft_started_once_any_pick_exists_by_hand` |
| G6-14 | `server/mcp.py:673` | best_available: one row more than `returned` says | red: `test_mcp.py::test_best_available_ignores_roster_need[asyncio]` |
| G6-15 | `server/mcp.py:659` | best_available: the position filter runs over the served slice | GREEN, whole suite too: **gap F-41** |
| G6-16 | `server/mcp.py:323` | position filter: D/ST, DST, Defense aliases dropped | red: `test_mcp_names.py::test_defence_spellings_all_mean_def[asyncio-D/ST]` |
| G6-17 | `server/mcp.py:719` | recommend: need binds one pick late | red: `test_mcp_honest.py::test_8_basis_says_nobody_fills_the_open_slots_and_names_them` |
| G6-18 | `server/mcp.py:717` | recommend: market-only rows enter the pool | near set green; whole suite red: `test_served_pool.py::test_recommend_leaves_market_rows_out` |
| G6-19 | `server/mcp.py:747` | recommend: truncate THEN sort | red: `test_mcp_honest.py::test_7_the_order_can_be_reproduced_from_the_row` |
| G6-20 | `server/mcp.py:754` | recommend reason: need / bench wording inverted | red: `test_mcp_answers.py::test_reason_names_the_bye_collision_and_the_depth_discount_with_numbers` |
| G6-21 | `server/mcp.py:778` | recommend reason: 'bye collision costs 0.00' on every row | red: `test_mcp_answers.py::test_reason_names_the_bye_collision_and_the_depth_discount_with_numbers` |
| G6-22 | `server/mcp.py:785` | recommend reason: 'depth discount 1.00' on every row | red: `test_mcp_answers.py::test_reason_names_the_bye_collision_and_the_depth_discount_with_numbers` |
| G6-23 | `server/mcp.py:569` | _basis: says nobody fills a need when only some do | GREEN, whole suite too: no visible change |
| G6-24 | `server/mcp.py:908` | player_lookup: total reported at exactly 5 | GREEN, whole suite too: no visible change |
| G6-25 | `server/mcp.py:966` | compare: a player named twice listed twice | red: `test_mcp_names.py::test_compare_returns_a_repeated_player_once[asyncio]` |
| G6-26 | `server/mcp.py:957` | compare: the LAST fit is chosen, not the first | red: `test_mcp_names.py::test_compare_says_which_of_several_was_chosen[asyncio]` |
| G6-27 | `server/mcp.py:954` | compare: a drafted player is only 'not available', never 'drafted' | red: `test_mcp_names.py::test_compare_lists_a_drafted_player_as_drafted[asyncio]` |
| G6-28 | `server/mcp.py:1014` | recent_picks: the first N picks, oldest first | red: `test_mcp_names.py::test_recent_picks_returns_as_many_as_asked_for[asyncio]` |
| G6-29 | `server/mcp.py:367` | _sync: no warning for a feed that delivers no pick | red: `test_mcp_honest.py::test_1_every_tool_carries_the_pick_silence_alarm[draft_status-kwargs0]` |
| G6-30 | `server/mcp.py:379` | _sync: no warning for stale inputs | red: `test_mcp_honest.py::test_5_every_tool_carries_the_data_age_and_the_degraded_usage[draft_status-` |
| G6-31 | `server/mcp.py:386` | _sync: no warning for degraded usage | red: `test_mcp.py` |
| G6-32 | `server/mcp.py:356` | _sync: no warning while the feed is 'stale' or 'starting' | near set green; whole suite red: `test_draft_slot_pinned.py::test_a_stale_warning_still_reports_its_age` |
| G6-33 | `server/mcp.py:429` | _next_pick: the current pick, not the one after | red: `test_mcp_answers.py::test_survival_pct_is_null_without_a_later_pick[my-last-pick]` |
| G6-34 | `server/mcp.py:499` | _slim: a survival percentage with no later pick to survive to | red: `test_mcp_answers.py::test_survival_pct_is_null_without_a_later_pick[seat-unresolved]` |
| G6-35 | `server/mcp.py:456` | _full_rows: ordering numbers not merged into the full pool | red: `test_mcp_answers.py::test_every_row_carries_the_numbers_it_was_ordered_by` |
| G6-36 | `server/mcp.py:415` | _seat: the seat is always 'resolved' | red: `test_mcp_honest.py::test_4_my_roster_says_the_seat_is_not_known` |
| G6-37 | `server/mcp.py:873` | player_lookup: a blank name no longer answered | red: `test_mcp_names.py::test_lookup_refuses_an_empty_name[asyncio-]` |
| G7-01 | `adapters/cache.py:65` | JsonCache: a cut-off JSON file raises | red: `test_datacache.py::test_a_cut_off_json_file_is_absent_and_named_in_one_warning` |
| G7-02 | `adapters/cache.py:142` | FrameCache: an unreadable manifest raises | GREEN, whole suite too: **gap F-29** |
| G7-03 | `adapters/cache.py:169` | FrameCache: a corrupt parquet raises | red: `test_datacache.py::test_a_corrupt_frame_degrades_to_a_refetch` |
| G7-04 | `adapters/cache.py:195` | summary: oldest and newest swapped | red: `test_data_age.py::test_nflverse_only_readout_holds_today` |
| G7-05 | `adapters/sleeper.py:160` | catalog: a failed fetch with no copy returns None | red: `test_datacache.py::test_a_cut_off_catalog_with_no_network_raises_the_network_error` |
| G7-06 | `adapters/sleeper.py:54` | catalog TTL a year | GREEN, whole suite too: **gap F-28** |
| G7-07 | `adapters/sleeper.py:185` | projections: an empty stored copy counts as a copy | red: `test_empty_downloads.py::test_a_stored_empty_projection_copy_counts_as_no_copy` |
| G7-08 | `adapters/sleeper.py:215` | projections: an empty answer replaces a stored copy with rows | red: `test_empty_downloads.py::test_a_refresh_that_comes_back_empty_keeps_the_stored_projections` |
| G7-09 | `adapters/sleeper.py:227` | projections: a good answer is never cached | red: `test_empty_downloads.py::test_a_stored_empty_projection_copy_counts_as_no_copy` |
| G7-10 | `adapters/sleeper.py:204` | projections: a failed fetch with no copy returns None | red: `test_empty_downloads.py::test_a_failed_projection_fetch_with_nothing_stored_still_raises` |
| G7-11 | `adapters/nflverse.py:113` | nflverse: an empty stored frame counts as a copy | red: `test_empty_downloads.py::test_a_stored_copy_with_no_rows_counts_as_no_copy` |
| G7-12 | `adapters/nflverse.py:136` | nflverse: an empty answer is written over the copy | red: `test_empty_downloads.py::test_an_empty_answer_is_not_written` |
| G7-13 | `adapters/nflverse.py:125` | nflverse: a failed fetch with no copy returns None | red: `test_datacache.py::test_a_failed_fetch_with_no_cache_still_raises` |
| G7-14 | `adapters/nflverse.py:115` | nflverse: a disk read reported as network | red: `test_datacache.py::test_a_cached_source_never_touches_the_network` |
| G7-15 | `adapters/nflverse.py:64` | refreshing(): the refresh switch is not put back | red: `test_datacache.py::test_refreshing_goes_back_to_the_network` |
| G7-16 | `adapters/nflverse.py:81` | cache_summary: empty answers counted as disk | GREEN, whole suite too: **gap F-52** |
| G7-17 | `snapshot.py:140` | snapshot: an empty answer is written as a capture | red: `test_snapshot.py::test_a_source_with_no_rows_is_refused_and_writes_no_file` |
| G7-18 | `snapshot.py:137` | snapshot: --force ignored | red: `test_snapshot.py::test_capture_is_append_only_unless_forced` |
| G7-19 | `snapshot.py:97` | snapshot: an unreadable file is taken for a capture | red: `test_snapshot.py::test_a_broken_file_under_todays_name_is_set_aside_and_replaced[garbage]` |
| G7-20 | `snapshot.py:97` | snapshot: a file with 0 rows is taken for a capture | red: `test_snapshot.py::test_a_broken_file_under_todays_name_is_set_aside_and_replaced[zero rows]` |
| G7-21 | `snapshot.py:147` | snapshot: the broken file is not set aside | red: `test_snapshot.py::test_a_broken_file_under_todays_name_is_set_aside_and_replaced[garbage]` |
| G7-22 | `snapshot.py:106` | snapshot: a second broken file overwrites the first .broken | red: `test_snapshot.py::test_a_second_broken_file_gets_a_number` |
| G7-23 | `snapshot.py:196` | snapshot: every non-refresh run refused ('stored copy') | GREEN, whole suite too: no visible change |
| G7-24 | `snapshot.py:198` | snapshot: an empty position answer not reported | red: `test_empty_downloads.py::test_one_empty_sleeper_position_refuses_the_whole_source_and_names_it` |
| G7-25 | `snapshot.py:223` | snapshot: problems with a position no longer refuse the source | red: `test_empty_downloads.py::test_one_empty_sleeper_position_refuses_the_whole_source_and_names_it` |
| G7-26 | `snapshot.py:244` | FantasyPros: an empty answer is captured | GREEN, whole suite too: no visible change |
| G7-27 | `snapshot.py:247` | FantasyPros: a stored copy under a refresh is captured | red: `test_empty_downloads.py::test_the_snapshot_archives_todays_rankings_not_the_disk_copy` |
| G7-28 | `snapshot.py:158` | capture: one source raising a non-OS error stops the run | red: `test_snapshot.py::test_rows_that_cannot_be_stamped_are_refused_not_raised` |
| G7-29 | `snapshot.py:33` | today_utc: the local date | GREEN, whole suite too: no visible change |
| G7-30 | `adapters/sleeper.py:97` | Sleeper _get: a POST (a write to the platform) | GREEN, whole suite too: **gap F-15** |
| G7-31 | `adapters/sleeper.py:135` | Sleeper picks poll: a POST (a write to the platform) | GREEN, whole suite too: **gap F-15** |
| G8-01 | `server/app.py:157` | /api/taken: an unknown id answers 200 | red: `test_server.py::test_mark_taken_refuses_an_id_that_is_not_on_the_board` |
| G8-02 | `server/app.py:156` | /api/taken: unknown ids recorded as picks | red: `test_server.py::test_mark_taken_refuses_an_id_that_is_not_on_the_board` |
| G8-03 | `server/app.py:161` | /api/taken: done always true | red: `test_taken_answers.py::test_a_mark_for_a_player_the_feed_already_had_is_not_done` |
| G8-04 | `server/app.py:165` | /api/taken/undo: done always true | red: `test_taken_answers.py::test_an_undo_of_a_hand_pick_is_done_and_a_second_one_is_not` |
| G8-05 | `server/app.py:50` | _answer: an undo reports kind 'mark' | red: `test_taken_answers.py::test_an_undo_of_a_hand_pick_is_done_and_a_second_one_is_not` |
| G8-06 | `server/app.py:221` | /healthz: a dead feed answers 503 | GREEN, whole suite too: **gap F-24** |
| G8-07 | `server/app.py:179` | /healthz: an empty board is 'ok' | GREEN, whole suite too: **gap F-50** |
| G8-08 | `server/app.py:221` | /healthz: always 200 | red: `test_server.py::test_healthz_asserts_the_board_not_just_liveness` |
| G8-09 | `server/app.py:206` | /healthz: origin disk/network swapped | GREEN, whole suite too: **gap F-51** |
| G8-10 | `server/app.py:218` | /healthz: a failing news poller fails the probe | near set green; whole suite red: `news/test_server_wiring.py::test_news_never_contributes_to_problems` |
| G8-11 | `server/app.py:133` | create_app: the MCP token is not passed on | GREEN, whole suite too: **gap F-16** |
| G8-12 | `server/app.py:258` | serve: MCP_AUTH_TOKEN never read | GREEN, whole suite too: **gap F-17** |
| G8-13 | `server/app.py:251` | serve: the config pin outranks --slot and the live seat | near set green; whole suite red: `test_draft_slot_pinned.py::test_serve_carries_the_config_seat_as_a_FALLBACK_not_an_override` |
| G8-14 | `server/app.py:68` | _start_failure_reason: absolute paths shown in /healthz | near set green; whole suite red: `test_news_health.py::test_a_path_inside_another_kind_of_error_is_scrubbed` |
| G8-15 | `server/app.py:68` | _start_failure_reason: no length cap | GREEN, whole suite too: **gap F-61** |
| G8-16 | `server/app.py:66` | _start_failure_reason: an OSError message carries the file name | near set green; whole suite red: `test_news_health.py::test_an_unwritable_news_directory_says_why_without_the_path` |
| G8-17 | `server/mcp.py:586` | build_mcp: a configured bearer token is ignored | GREEN, whole suite too: **gap F-16** |
| G8-18 | `server/mcp.py:585` | build_mcp: an EMPTY bearer is accepted too | GREEN, whole suite too: **gap F-18** |
| G8-19 | `server/app.py:105` | /healthz: a news poller that was asked for and failed reads 'disabled' | near set green; whole suite red: `test_news_health.py::test_a_missing_catalog_is_enabled_but_not_started_with_the_reason` |
| G8-20 | `server/app.py:119` | lifespan: the news poller is not started | GREEN, whole suite too: **gap F-30** |
| G8-21 | `server/app.py:121` | lifespan: the service is not stopped at shutdown | GREEN, whole suite too: no visible change |

## How this was run

- **Install and baseline.** `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --extra nflverse` (the only network use), then `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs` on the untouched checkout: **1639 passed, 147 skipped, 1 xfailed in 109.6 s**, exit 0. `-rs` gives the reason for the skips: the browser tests, `could not launch Chromium: BrowserType.launch: Executable doesn't exist`. `git status --porcelain` was empty before and after.
- **Copies.** `/tmp/mut/base` is a copy of the working tree without `.venv` and `.git`, with a `git init` and one commit (so `tests/test_linux_ports.py`, which runs `git ls-files`, can pass); `w1`, `w2`, `w3` are three copies of it, one per worker. The checkout's `.venv` ran every test with `PYTHONPATH=<copy>/src` and `PYTHONDONTWRITEBYTECODE=1`; `__pycache__` was removed before and after each break so stale bytecode cannot hide one. `python -c 'import audible'` in a copy prints the copy's path.
- **Untouched copy green, one obvious break red.** Untouched, the eight near sets all passed (7.8 to 24.9 s each). Obvious break M000 (the end of the draft removed from `my_slot_on_clock`): red in 2.9 s, `test_live.py::test_no_phantom_slot_after_the_draft_ends`.
- **A break** is one textual change of a source file, applied by `/tmp/mut/run.py` only if the old text occurs exactly once, run against the group's near set with `-x`, the file put back and its hash checked. The near sets (files of `tests/`):
  - group 1: `test_live.py`, `test_espn_sync.py`, `test_sync_staleness.py`, `test_recorded_draft_window.py`, `test_draft_slate_rules.py`, `test_service.py`, `test_draft_completes.py`, `test_adapters.py`, `test_draft.py`, `test_replay.py`
  - group 2: `test_live.py`, `test_replay.py`, `test_draft_slot_pinned.py`, `test_seat_precedence.py`, `test_espn_seat_and_cookies.py`, `test_draft.py`, `test_service.py`, `test_espn_sync.py`, `test_the_call_horizon.py`
  - group 3: `test_draft_state_file.py`, `test_service.py`, `test_sync_staleness.py`, `test_recorded_draft_window.py`, `test_draft_slate_rules.py`, `test_draft_completes.py`, `test_seat_precedence.py`
  - group 4: `test_espn_sync.py`, `test_taken_answers.py`, `test_player_joins.py`, `test_opportunity_views.py`, `test_crosswalk.py`, `test_service.py`, `test_mcp_names.py`, `test_draft_slate_rules.py`
  - group 5: `test_server.py`, `test_byes.py`, `test_data_age.py`, `test_served_pool.py`, `test_mcp_bye_week.py`, `test_ordering.py`, `test_the_call.py`, `test_the_call_horizon.py`, `test_the_call_value_first.py`, `test_recommend_bench.py`, `test_specialist_ordering.py`, `test_specialist_gap.py`, `test_rankdelta.py`
  - group 6: `test_mcp.py`, `test_mcp_answers.py`, `test_mcp_honest.py`, `test_mcp_names.py`, `test_mcp_bye_week.py`, `test_taken_answers.py`
  - group 7: `test_datacache.py`, `test_empty_downloads.py`, `test_snapshot.py`, `test_adapters.py`, `test_data_age.py`, `test_board_season.py`, `test_depth_chart_slots.py`, `test_sim_pins.py`, `test_player_joins.py`
  - group 8: `test_server.py`, `test_taken_answers.py`, `test_mcp.py`, `test_mcp_answers.py`, `test_data_age.py`
- **A break that stayed green near was run against the whole suite (`tests`)** before it counted. Limits: 300 s near, 600 s whole; a timeout ends the process group of the pytest the script started, by its saved process id (nothing hung). Never more than three pytest processes of mine ran at a time (the gap tests used one or two while at most one break worker was still running). Whole-suite spot checks in a copy with no gap tests, printing the summary line: G1-27, G4-19, G5-38 and G8-06 each `1639 passed, 147 skipped, 1 xfailed` (145 to 178 s, exit 0). A break changes no collection, so every green break has that line. Two breaks together (G1-02 with G1-29, both sorts of the pick list removed) also: `1639 passed, 147 skipped, 1 xfailed`.
- **A gap test** is a short test in a copy (`tests/test_gap_*.py`, appendix), run once on the untouched copy (must pass) and once with the break applied (must fail), by `/tmp/mut/gapcheck.py`: 66 break/test pairs, all `untouched: pass, broken: fail`. The `observed` outputs are the assertion text of the failing run.
- **Browser tests.** 147 tests skip here (no Chromium). A break whose output only the page draws could be seen by a skipped test: the page-level fields `next_mark` (G2-30), `undo` (G5-27), `started` (G5-34) and `the_call` (G5-22, G5-38) are mentioned in `test_ui_desktop.py`, `test_ui_phone.py`, `test_ui_words.py` and `test_ui_network.py`. Their server-side outputs differ regardless, which is what the gap tests show; whether a Chromium run also reddens them was not tried.
- **What was read whole:** `src/audible/draft/{live,sync,service,identity,espn_ids}.py`, `server/{app,state,mcp}.py`, `snapshot.py`, `adapters/{cache,sleeper,nflverse}.py`, with the tests of each, and the reviews `draft-page-night`, `draft-rehearsal`, `draft-sync`, `mcp-answers` and `season-2027` of 2026-12-25, plus `How this was run` of `autopilot-test-strength-2026-12-26.md`. The breaks were chosen from what they would do on the night (a pick delivered late, a seat that moves, a restored file, the wrong man taken off the board, a notice that is missing), not from what is easy to type.

### What the gaps have in common (for the job that adds the tests)

1. **The line that wires, not the function it wires.** `app.py` `lifespan` (`restore`, the news poller), `create_app` and `serve` (the token), `healthz`: tests drive the neighbour (`service.restore()` directly, `build_mcp` alone) and not the wiring (F-20, F-16, F-17, F-24, F-30).
2. **The path that is not the default one.** The Sleeper picks-only poll, a locked seat, a poll after a restart, a body without a SWID, `pickOrder` or rounds (F-01, F-22, F-32).
3. **Fakes that return one shape.** Every mapping test uses unique names, and `MockTransport` answers any method (F-04, F-05, F-15).
4. **A boundary one step from the one tested**: the pick before mine, the last pick of a round, a run of exactly five, rank 61, 7.0 days.
5. **State that must survive a restart** is tested for the mark and not for the undo (F-02).

## Not reached

Nothing: all eight groups were done, each with 19 or more breaks. Out of this review's reach: `adapters/espn.py` and `cli.py` (read only for the lines the groups touch), the browser tests, and every network behaviour (no live service was asked).

## Appendix: what the gap tests import and share

Each test above is a complete function; this is everything else in the six scratch files `tests/test_gap_a.py` to `test_gap_f.py` (imports, fixtures and small helpers), so the tests can be run. `rig`, `feed`, `slate`, `pk`, `FakeSync` come from `tests/test_draft_slate_rules.py`; `_entry` (as `live_entry`) and `_board_of` from `tests/test_live.py`; `service` and `_call` from `tests/test_mcp.py`; `_adapter` and `detail` from `tests/test_espn_sync.py`. Nothing here is committed.

### `test_gap_a.py`

```python
"""Gap tests, groups 1 and 2: pass on the code as it is, fail on the named break.

Ids are the tests' own synthetic ones (`p001`..). Fixtures and helpers are the repository's:
`rig`, `feed`, `slate`, `pk` from tests/test_draft_slate_rules.py and `_board_of` from
tests/test_live.py.
"""

from __future__ import annotations
import pytest
from audible.draft.identity import resolve_slot
from audible.draft.live import Pick, compute_view, my_slot_on_clock
from audible.draft.sync import DraftUpdate, EspnIdBridge, SleeperSync, espn_picks
from test_draft_slate_rules import FakeSync, clock, feed, pk, rig, slate
from test_live import _board_of
from audible.draft.identity import Identity, user_id_for_name  # noqa: E402
from audible.draft.sync import espn_my_team_id  # noqa: E402
from audible.server.state import build_state  # noqa: E402
```

### `test_gap_b.py`

```python
"""Gap tests, groups 2 (rest), 3 and 4. Pass on the code as it is, fail on the named break."""

from __future__ import annotations
import json
import logging
import time
import pytest
from fastapi.testclient import TestClient
from audible.draft.identity import Identity
from audible.draft.live import Pick
from audible.draft.service import CockpitService, DraftSession
from audible.draft.sync import EspnIdBridge, EspnSync
from audible.server import create_app
from audible.server.state import build_state
from test_draft_slate_rules import clock, feed, pk, rig, slate
from test_espn_sync import _adapter, detail

class _Sleeper:
    def __init__(self, catalog):
        self._catalog = catalog

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_players_catalog(self):
        return self._catalog

def _bridge(monkeypatch, espn_config, catalog, pool, boom=False):
    import audible.adapters.sleeper as sleeper_mod

    monkeypatch.delenv("AUDIBLE_ESPN_NAME_MATCH", raising=False)
    monkeypatch.setattr(sleeper_mod, "SleeperAdapter", lambda: _Sleeper(catalog))

    class Pool:
        def get_player_pool(self, config):
            if boom:
                raise RuntimeError("ESPN 503")
            return pool

    return EspnIdBridge(adapter=Pool(), config=espn_config)
```

### `test_gap_c.py`

```python
"""Gap tests, group 5 (advice and state sent to the page)."""

from __future__ import annotations
import time
import pytest
from audible.config import LeagueConfig
from audible.draft.board import DraftBoard
from audible.draft.live import Pick, compute_view
from audible.draft.service import CockpitService
from audible.server import state as st
from audible.server.state import build_state
from test_live import _entry as live_entry

@pytest.fixture(autouse=True)
def _no_schedule_or_espn_fetch(monkeypatch):
    """No network: the two module caches that would fetch the schedule / the ESPN pool."""
    monkeypatch.setattr(st, "_bye_cache", {})
    monkeypatch.setattr(st, "_gap_cache", {})

def _service(tmp_path, config, entries, slot=4, picks=()):
    svc = CockpitService(config, state_dir=tmp_path, slot_override=slot)
    svc.board = DraftBoard(config.key, list(entries))
    svc.session.draft_id, svc.session.draft_status = "d1", "drafting"
    svc.session.slot, svc.session.slot_source = slot, "override"
    svc.session.picks = list(picks)
    svc.health.last_success = time.time()
    return svc

def _pk(n, pid, teams=10):
    from audible.draft.live import my_slot_on_clock
    return Pick(n, (n - 1) // teams + 1, my_slot_on_clock(n, teams, 20), pid)
```

### `test_gap_d.py`

```python
"""Gap tests, group 6 (the MCP answers)."""

from __future__ import annotations
import time
import pytest
from audible.draft.board import DraftBoard
from audible.draft.live import Pick
from audible.draft.service import CockpitService
from audible.server.mcp import _match_names
from test_live import _entry as live_entry
from test_mcp import _call, _entry, service

def _rows(*names_pos_team):
    return [{"id": f"r{i}", "name": n, "position": p, "team": t}
            for i, (n, p, t) in enumerate(names_pos_team)]
```

### `test_gap_e.py`

```python
"""Gap tests, groups 7 and 8 (caches and snapshots; the routes)."""

from __future__ import annotations
import os
import time
import pytest
from fastapi.testclient import TestClient
from audible.adapters import cache as cache_mod
from audible.adapters import nflverse
from audible.adapters.cache import FrameCache, JsonCache
from audible.adapters.sleeper import PLAYERS_CACHE_KEY, SleeperAdapter
from audible.draft.board import DraftBoard
from audible.draft.service import CockpitService
from audible.server import app as app_mod
from audible.server import create_app
from test_live import _entry as live_entry

def _service(tmp_path, config, entries):
    svc = CockpitService(config, state_dir=tmp_path, slot_override=4)
    svc.board = DraftBoard(config.key, list(entries))
    svc.session.draft_status, svc.session.slot, svc.session.slot_source = "drafting", 4, "override"
    svc.health.last_success = time.time()
    return svc
```

### `test_gap_f.py`

```python
"""Gap tests, the rest of groups 2, 3, 7 and 8."""

from __future__ import annotations
import time
import httpx
import pytest
from fastapi.testclient import TestClient
from audible.adapters import nflverse
from audible.adapters.cache import JsonCache
from audible.adapters.sleeper import SleeperAdapter
from audible.draft.board import DraftBoard
from audible.draft.service import CockpitService
from audible.draft.sync import espn_my_team_id
from audible.server import app as app_mod
from audible.server import create_app
from test_draft_slate_rules import FakeSync, clock, rig
from test_live import _entry as live_entry

def _service(tmp_path, config):
    svc = CockpitService(config, state_dir=tmp_path, slot_override=4)
    svc.board = DraftBoard(config.key, [live_entry("p001", "WR", 100, adp=1)])
    svc.session.draft_status, svc.session.slot, svc.session.slot_source = "drafting", 4, "override"
    return svc
```

