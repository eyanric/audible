# Draft advice review, 2026-12-25 (read-and-reproduce; nothing fixed)

**Commit reviewed: `8fab09e`** (`Merge commit 'e2c4f84...' into merged`, branch `lanes/q20841`, equal to `refs/lanes/base` at the start). Working tree clean.

Job: find what would give wrong advice on a 2027 draft night, through the nine MCP tools (`src/audible/server/mcp.py`) and the page's `/api/state` (`state.py`), over the pinned boards in `scripts/fixtures` (Davis Drive, Green Hope, BoyFun) and a made-up Danger Zone board (Davis Drive's rows, every ninth player stripped of ADP, under `leagues/espn_danger_zone.toml`: 10 teams, 16 rounds, seat 6). Seats used: Davis Drive 8, Green Hope 6, BoyFun 4, Danger Zone 6. Picks are made-up snake picks (the board drafted in ADP order, some with noise). No network, key, cookie or `.env`.

**Baseline.** `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs` over the ten named test files: `120 passed, 1 warning`. Every reproduction below was RAN against this tree; output is pasted as printed. Each finding is a script under `/tmp` (never committed); the harness every script imports is in the appendix, and the two helpers `order_by_adp` and `play` that most scripts also define are shown there too.

## Result: 16 findings

| # | Severity | Finding |
|---|---|---|
| 1 | wrong action | `mark_taken` records any string as a real pick (a typo, a name, an empty id), and says `changed: true`; when the draft is full or the player is already drafted it says `already marked` |
| 2 | wrong action | `player_lookup` answers about a scrub namesake and says nothing about the star who was drafted |
| 3 | missed action | Names are matched by raw substring: a suffix, a missing or extra space or period, or a defence's city name finds nothing, and the answer says the player "may be drafted" |
| 4 | missed action | `best_available(position=...)` returns an empty list for a spelling people use (D/ST, DST, PK, Defense, FLEX, SUPERFLEX) and for a position the league does not have, with no refusal and no note; the parameter text omits DEF |
| 5 | missed action | `/healthz` answers 200 `ok: true` when no poll has ever succeeded (even with 40 failures), and cannot fail for a dead feed inside any draft because the age limit is 12 hours |
| 6 | wrong report | `player_lookup` cannot say a player was drafted unless he was one of the last 12 picks |
| 7 | wrong report | After the last pick of the draft, `recommend` still recommends, says "THIS IS MY LAST PICK", and says every remaining pick is committed to an unfilled slot |
| 8 | wrong report | `survival_pct` reads 100 (and `priced_by_market: true`) on every priced player when there is no next pick to measure to: seat unresolved, my last pick, after the draft |
| 9 | wrong report | `recommend` orders rows by `effective_score` but publishes neither it nor the bye penalty on the rows, and each `reason` quotes only the VORP rank, so rows appear out of order with no stated cause |
| 10 | wrong report | `compare` silently takes the first fitting player, returns one player twice when asked twice, and treats an empty name as the top player |
| 11 | wrong report | `recommend.basis` says roster need is "the tiebreaker"; need is never compared, ties go to `vorp_rank` |
| 12 | wrong report | `recent_picks(limit=N)` accepts up to 30 and returns at most 12, without saying so |
| 13 | wrong report | `recent_picks.runs` and `recommend.run` use different definitions of a run and disagree at the same moment |
| 14 | wrong report | `draft_status.draft_started` is false after 20 hand-entered picks while `current_pick` is 21 |
| 15 | wrong report | `state.py` module caches serve one league's ESPN rank and gap columns to another league in the same process (including a Sleeper league) |
| 16 | wrong report | A NaN projection takes the whole page down (`/api/state` 500), and a NaN VORP is ranked as worth 0 without a word |

Severity key: wrong action (a pick made on a wrong answer), missed action (an answer that hides a pick), wrong report (words or numbers the data does not support), cosmetic. Nothing is rated cosmetic. Items 1-2 are the ones that can cost a pick directly.

Known and not reported (as instructed): `survival()` is 1.0 at back-to-back turns; The Call naming a zero-value player where `recommend` is also zero; the 0.05 backup-QB factor; specialist translation gaps; turns where The Call and `recommend` differ on purpose. Pick numbering, seats and clock arithmetic belong to `docs/reviews/draft-sync-2026-12-25.md`; here only recounted to confirm the tools repeat them (they do, see Checked).

---

## 1. `mark_taken` records any string as a real pick (a typo, a name, an empty id), and says `changed: true`; when the draft is full or the player is already drafted it says `already marked`

- **Severity:** wrong action
- **File and line:** src/audible/draft/service.py:649-666 (`mark_taken` never checks the id against the board); src/audible/server/mcp.py:439-453 (`note` is chosen from `changed` alone) and :455-465 (`undo_taken`)
- **Input:** `mark_taken(player_id="zzz")`, `mark_taken(player_id="Jahmyr Gibbs")` (a name in place of an id), `mark_taken(player_id="")`; and `mark_taken` with a real id after all 128 picks are in, and with an id the sync already drafted.
- **What happens:** Each bad id returns `changed: true, note: "marked unavailable locally"`. It is numbered as pick 1, 2, 3, attributed to seats 1, 2, 3, moves the clock (`picks_until_mine` 7 -> 4), and shows in `recent_picks` as a `?` position. The real player stays first on `best_available`, so the board did not change. `undo_taken("nope")` with three manual picks entered says `nothing to undo`; `undo_taken()` of the empty id says `" is available again"`. With the draft full, or with an id the sync already drafted, `mark_taken` returns `changed: false, note: "already marked"`: nothing was marked and nobody marked it.
- **What should happen:** An id that is not on the board is refused (or at least `changed: false` with a note that says why); a name is refused with a hint to use `id`; the note for a full draft says the draft is full, and for a synced pick says it was already drafted.
- **Written source:** mcp.py `mark_taken` docstring: "Takes the player `id` from any board tool, not a name"; service.py `mark_taken` docstring: "a PICK ... numbered, attributed, and it advances the clock, because that is what happened in the room" (it did not); service.py:663 comment "the draft is full; there is no pick left to record" (the tool then reports `already marked`).
- **Who notices, and when:** Eric or Claude on the clock, the first time a name or a mistyped id is passed. Every later number is off by the phantom picks (clock, `picks_until_mine`, rival picks, survival, `slack_picks`) until someone notices and undoes them, and the page's `POST /api/taken` has the same hole.
- **Smallest fix:** In `CockpitService.mark_taken` return a typed result (or raise) when `player_id` is not an entry on `self.board`; have the tool's `note` say which of: unknown id, already drafted (synced), already marked (manual), draft full.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("espn_davis_drive", slot=8, status="pre_draft")
base = call(svc, "draft_status")
print("baseline: current_pick", base["current_pick"], "picks_until_mine", base["picks_until_mine"])
for pid in ["zzz", "Jahmyr Gibbs", ""]:
    r = call(svc, "mark_taken", player_id=pid)
    print(repr(pid), "changed", r["changed"], "|", r["note"], "| manual", r["manual_picks_entered"])
ds = call(svc, "draft_status")
print("after: current_pick", ds["current_pick"], "picks_until_mine", ds["picks_until_mine"], "my_picks_remaining", ds["my_picks_remaining"])
print("recent_picks:", [(p["pick_no"], p["name"], p["position"], p["slot"]) for p in call(svc, "recent_picks")["picks"]])
print("best_available[0] is still:", call(svc, "best_available", limit=1)["players"][0]["name"])
r = call(svc, "undo_taken", player_id="nope"); print("undo_taken('nope'):", r["undone"], "|", r["note"], "| manual", r["manual_picks_entered"])
r = call(svc, "undo_taken"); print("undo_taken() ->", repr(r["undone"]), "|", repr(r["note"]))
# draft full
full = mk("espn_davis_drive", slot=8); play(full, 128)
extra = order_by_adp(full)[200].player_id
r = call(full, "mark_taken", player_id=extra); print("draft full, real id:", r["changed"], "|", r["note"], "| manual", r["manual_picks_entered"])
# already drafted by the sync
r = call(full, "mark_taken", player_id=order_by_adp(full)[5].player_id); print("drafted by sync:", r["changed"], "|", r["note"])
```

Output as run:

```text
baseline: current_pick 1 picks_until_mine 7
'zzz' changed True | marked unavailable locally | manual 1
'Jahmyr Gibbs' changed True | marked unavailable locally | manual 2
'' changed True | marked unavailable locally | manual 3
after: current_pick 4 picks_until_mine 4 my_picks_remaining 16
recent_picks: [(3, '', '?', 3), (2, 'Jahmyr Gibbs', '?', 2), (1, 'zzz', '?', 1)]
best_available[0] is still: Jahmyr Gibbs
undo_taken('nope'): None | nothing to undo | manual 3
undo_taken() -> '' | ' is available again'
draft full, real id: False | already marked | manual 0
drafted by sync: False | already marked
```

## 2. `player_lookup` answers about a scrub namesake and says nothing about the star who was drafted

- **Severity:** wrong action
- **File and line:** src/audible/server/mcp.py:363-382 (the `already_drafted` list is built only when `hits` is empty, line 367-368)
- **Input:** `player_lookup("Lamar Jackson")` and `player_lookup("Justin Jefferson")` after both stars (the QB and the WR) have been drafted. The board holds a second player of each name (a DB at board rank 6986, an LB at 1515).
- **What happens:** `found: true` with one match: the DB (or the LB), as if he were the player asked about. No `already_drafted` key, no note that a player of that name went at pick N.
- **What should happen:** The star is reported as drafted (pick number and seat), beside or before the namesake.
- **Written source:** player_lookup docstring: "Everything known about one player by name (partial matches allowed) ... and whether he is still available"; tests/test_mcp.py `test_player_lookup_distinguishes_missing_from_drafted` (only the case with no namesake).
- **Who notices, and when:** Whoever asks about a well-known name late in the draft; 93 names on the BoyFun board are shared by two or more players. The answer is read as "yes, available", and the reasoning built on it is about the wrong man.
- **Smallest fix:** Always search the drafted picks (all of them, see finding 6) as well as the pool and return both lists, marking each drafted match with its pick number; add `total_matches` so a cut at five is visible.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("sleeper_boyfun", slot=4); play(svc, 40)
for nm in ["Lamar Jackson", "Justin Jefferson"]:
    rows = [(e.player_id, e.position, e.vorp_rank, e.player_id in svc.session.taken_ids()) for e in svc.board.entries if e.name == nm]
    r = call(svc, "player_lookup", name=nm)
    print(nm, "| board rows (id, pos, vorp_rank, drafted):", rows)
    print("   tool:", {k: r[k] for k in r if k in ("found", "already_drafted", "message")}, [(m["name"], m["position"], m["vorp_rank"]) for m in r.get("matches", [])])
```

Output as run:

```text
Lamar Jackson | board rows (id, pos, vorp_rank, drafted): [('4881', 'QB', 23, True), ('6994', 'DB', 6986, False)]
   tool: {'found': True} [('Lamar Jackson', 'DB', 6986)]
Justin Jefferson | board rows (id, pos, vorp_rank, drafted): [('6794', 'WR', 24, True), ('13524', 'LB', 1515, False)]
   tool: {'found': True} [('Justin Jefferson', 'LB', 1515)]
```

## 3. Names are matched by raw substring: a suffix, a missing or extra space or period, or a defence's city name finds nothing, and the answer says the player "may be drafted"

- **Severity:** missed action
- **File and line:** src/audible/server/mcp.py:363,366 (`player_lookup`) and :395-396 (`compare`): `q in p["name"].lower()` after `.strip().lower()`
- **Input:** Players who are all available at pick 1 on the BoyFun / Davis Drive boards: `Kenneth Walker III`, `Marvin Harrison Jr.`, `Michael Pittman Jr.`, `Travis Etienne Jr.`, `Josh  Allen` (two spaces), `AJ Brown` (board: `A.J. Brown`), `Amon Ra St Brown`, `Cee Dee Lamb`, `JaMarr Chase`, `Josh Palmer` (board: `Joshua Palmer`), and `Rams` / `49ers` / `Rams defense` for D/ST (the board names them `LAR`, `SF`).
- **What happens:** `found: false` and the message "No available player matches ... He may be drafted, or outside the top of the board." for every one of them, although each is on the board and not drafted. (No board name carries an accent.) `compare` puts the name in `not_available`.
- **What should happen:** The player is found, or the answer says the spelling matched nobody (not that he may be drafted). The board spells most names without a suffix (`Kenneth Walker`, `Marvin Harrison`, `Brian Thomas`), so a name typed the usual way misses.
- **Written source:** player_lookup docstring "by name (partial matches allowed)"; the message itself, which names only two causes (drafted, or outside the top of the board).
- **Who notices, and when:** Eric typing or Claude passing a full name with a suffix; most likely on the clock with a name from a news item. He is told the player is probably gone.
- **Smallest fix:** Normalise both sides (lower-case, strip periods, apostrophes and hyphens to nothing or a space, collapse whitespace, drop a trailing Jr/Sr/II/III/IV) before the substring test, and give D/ST rows a searchable team name; change the not-found message to say the spelling matched no one.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("sleeper_boyfun", slot=4)
for q in ["Kenneth Walker III", "Marvin Harrison Jr.", "Michael Pittman Jr.", "Travis Etienne Jr.", "Josh  Allen", "AJ Brown",
          "Amon Ra St Brown", "Cee Dee Lamb", "JaMarr Chase", "Josh Palmer", "Kenneth Walker", "A.J. Brown"]:
    r = call(svc, "player_lookup", name=q)
    print(f"{q!r:24}", "FOUND " + str([m["name"] for m in r["matches"]][:2]) if r["found"] else "NOT FOUND | " + r["message"])
dd = mk("espn_davis_drive", slot=8)
for q in ["Rams", "Rams defense", "49ers", "LAR", "SF"]:
    r = call(dd, "player_lookup", name=q)
    print(f"{q!r:24}", "FOUND " + str([(m["name"], m["position"]) for m in r["matches"]][:2]) if r["found"] else "NOT FOUND | " + r["message"])
print(call(dd, "compare", names=["Rams", "Josh Allen"])["not_available"])
```

Output as run:

```text
'Kenneth Walker III'     NOT FOUND | No available player matches 'Kenneth Walker III'. He may be drafted, or outside the top of the board.
'Marvin Harrison Jr.'    NOT FOUND | No available player matches 'Marvin Harrison Jr.'. He may be drafted, or outside the top of the board.
'Michael Pittman Jr.'    NOT FOUND | No available player matches 'Michael Pittman Jr.'. He may be drafted, or outside the top of the board.
'Travis Etienne Jr.'     NOT FOUND | No available player matches 'Travis Etienne Jr.'. He may be drafted, or outside the top of the board.
'Josh  Allen'            NOT FOUND | No available player matches 'Josh  Allen'. He may be drafted, or outside the top of the board.
'AJ Brown'               NOT FOUND | No available player matches 'AJ Brown'. He may be drafted, or outside the top of the board.
'Amon Ra St Brown'       NOT FOUND | No available player matches 'Amon Ra St Brown'. He may be drafted, or outside the top of the board.
'Cee Dee Lamb'           NOT FOUND | No available player matches 'Cee Dee Lamb'. He may be drafted, or outside the top of the board.
'JaMarr Chase'           NOT FOUND | No available player matches 'JaMarr Chase'. He may be drafted, or outside the top of the board.
'Josh Palmer'            NOT FOUND | No available player matches 'Josh Palmer'. He may be drafted, or outside the top of the board.
'Kenneth Walker'         FOUND ['Kenneth Walker']
'A.J. Brown'             FOUND ['A.J. Brown']
'Rams'                   NOT FOUND | No available player matches 'Rams'. He may be drafted, or outside the top of the board.
'Rams defense'           NOT FOUND | No available player matches 'Rams defense'. He may be drafted, or outside the top of the board.
'49ers'                  NOT FOUND | No available player matches '49ers'. He may be drafted, or outside the top of the board.
'LAR'                    FOUND [('LAR', 'DEF'), ('Tony Pollard', 'RB')]
'SF'                     FOUND [('SF', 'DEF'), ('John Lunsford', 'K')]
['Rams']
```

## 4. `best_available(position=...)` returns an empty list for a spelling people use (D/ST, DST, PK, Defense, FLEX, SUPERFLEX) and for a position the league does not have, with no refusal and no note; the parameter text omits DEF

- **Severity:** missed action
- **File and line:** src/audible/server/mcp.py:208 (description `QB/RB/WR/TE/K/DL/LB/DB`) and :222-224 (exact match after `.upper()`)
- **Input:** Davis Drive: `position="D/ST"`, `"DST"`, `"PK"`, `"Defense"`, `"FLEX"`, `"DL"`, `"XYZ"`; BoyFun: `"IDP_FLEX"`, `"SUPER_FLEX"`, `"DE"`, `"CB"`.
- **What happens:** `available_matching: 0, returned: 0, players: [], note: null` for all of them. `"DEF"` works (32 defences) but is not in the parameter description. An empty list with a null note reads as "none left".
- **What should happen:** D/ST, DST, DEF, Defense all map to the board's `DEF`, `PK` to `K`; a name that is not a position the league can start (or a flex slot) is refused with the list of valid ones.
- **Written source:** best_available docstring: "look at a position in isolation"; `config/schema.py` `SAME_NAME_SLOTS` already treats `D/ST` as `DEF`; the board's positions are `config.positions`.
- **Who notices, and when:** Eric asking "best D/ST left" at the end of the draft, when a defence is a forced pick (`slack_picks <= 0`) and he has the least time to retype.
- **Smallest fix:** Add an alias map (D/ST, DST, Defense -> DEF; PK -> K) and reject any value outside `config.positions` with an explicit error naming the valid ones; list DEF in the parameter description.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
for lg, seat, poss in [("espn_davis_drive", 8, ["DEF", "D/ST", "DST", "PK", "Defense", "FLEX", "DL", "XYZ"]),
                       ("sleeper_boyfun", 4, ["DL", "IDP_FLEX", "SUPER_FLEX", "DE", "CB"])]:
    svc = mk(lg, slot=seat); print(lg, "positions the league has:", sorted(svc.config.positions))
    for pos in poss:
        r = call(svc, "best_available", position=pos, limit=3)
        print(f"  {pos!r:12} available_matching={r['available_matching']:4} returned={r['returned']} note={'set' if r['note'] else None} first={[p['name'] for p in r['players']][:2]}")
```

Output as run:

```text
espn_davis_drive positions the league has: ['DEF', 'K', 'QB', 'RB', 'TE', 'WR']
  'DEF'        available_matching=  32 returned=3 note=None first=['LAR', 'HOU']
  'D/ST'       available_matching=   0 returned=0 note=None first=[]
  'DST'        available_matching=   0 returned=0 note=None first=[]
  'PK'         available_matching=   0 returned=0 note=None first=[]
  'Defense'    available_matching=   0 returned=0 note=None first=[]
  'FLEX'       available_matching=   0 returned=0 note=None first=[]
  'DL'         available_matching=   0 returned=0 note=None first=[]
  'XYZ'        available_matching=   0 returned=0 note=None first=[]
sleeper_boyfun positions the league has: ['DB', 'DEF', 'DL', 'K', 'LB', 'QB', 'RB', 'TE', 'WR']
  'DL'         available_matching=1440 returned=3 note=set first=['Aidan Hutchinson', 'Myles Garrett']
  'IDP_FLEX'   available_matching=   0 returned=0 note=None first=[]
  'SUPER_FLEX' available_matching=   0 returned=0 note=None first=[]
  'DE'         available_matching=   0 returned=0 note=None first=[]
  'CB'         available_matching=   0 returned=0 note=None first=[]
```

## 5. `/healthz` answers 200 `ok: true` when no poll has ever succeeded (even with 40 failures), and cannot fail for a dead feed inside any draft because the age limit is 12 hours

- **Severity:** missed action
- **File and line:** src/audible/server/app.py:31 (`BOARD_MAX_AGE_S = 12 * 3600`) and :122 (`if age is not None and age > BOARD_MAX_AGE_S`)
- **Input:** (a) fresh service, `last_success` None; (b) `last_success` None, `last_error` set, `poll_count` 40; (c) `last_success` 3 hours ago; (d) 12 h + 5 s ago after `complete`.
- **What happens:** (a) 200 `ok: true`, `sync_status: starting`. (b) 200 `ok: true`, `sync_status: failing`, while every MCP tool says `NEVER SYNCED (failing)`. (c) 200 `ok: true` with `sync_status: failing`, MCP warning "Data is 10800s old (failing)". (d) 503 only after 12 h: `last successful poll 43205s ago`.
- **What should happen:** The module's own words: `_sync` calls never-synced "a strictly worse state than stale data"; `healthz` says "a live process serving a stale board is the danger". A probe that is 200 in (a)-(c) never reports the danger it exists for; drafts last 35 minutes to a couple of hours, so a 12-hour limit cannot trip during one.
- **Written source:** app.py `healthz` docstring; mcp.py `_sync` comment (lines 60-62); app.py:30 comment "Beyond this the cached board is too old to bet a pick on".
- **Who notices, and when:** Whatever watches the probe on draft night (the draft-night runbook lives outside this repository, per docs/STATE.md): a dead feed is green.
- **Smallest fix:** Report a problem when `age is None and last_error` (or `poll_count > 0` and never succeeded), and fail when `sync_status == 'failing'` while the session is `drafting` (the 30 s status already exists).

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
from fastapi.testclient import TestClient
from audible.server import app as app_mod
def hz(svc):
    with TestClient(app_mod.create_app(svc, warm=False)) as c:
        r = c.get("/healthz"); b = r.json()
        return r.status_code, {k: b[k] for k in ("ok", "problems", "sync_age_s", "sync_status")}
print("BOARD_MAX_AGE_S =", app_mod.BOARD_MAX_AGE_S)
svc = mk("espn_davis_drive", slot=8); svc.health.last_success = None
print("(a) before first poll:", hz(svc))
svc.health.last_error = "ConnectionError: boom"; svc.health.fail_streak = 40; svc.health.poll_count = 40
print("(b) every poll failed:", hz(svc)); print("    tool:", call(svc, "draft_status")["sync"]["warning"][:60])
svc = mk("espn_davis_drive", slot=8); svc.health.last_success = time.time() - 3 * 3600
print("(c) feed dead 3 h:", hz(svc)); print("    tool:", call(svc, "draft_status")["sync"]["warning"][:60])
svc.session.draft_status = "complete"; svc.health.last_success = time.time() - (app_mod.BOARD_MAX_AGE_S + 5)
print("(d) finished draft, 12h+5s:", hz(svc))
```

Output as run:

```text
BOARD_MAX_AGE_S = 43200
(a) before first poll: (200, {'ok': True, 'problems': [], 'sync_age_s': None, 'sync_status': 'starting'})
(b) every poll failed: (200, {'ok': True, 'problems': [], 'sync_age_s': None, 'sync_status': 'failing'})
    tool: NEVER SYNCED (failing) -- no successful update since start. 
(c) feed dead 3 h: (200, {'ok': True, 'problems': [], 'sync_age_s': 10800.0, 'sync_status': 'failing'})
    tool: Data is 10800s old (failing). Treat availability as unconfir
(d) finished draft, 12h+5s: (503, {'ok': False, 'problems': ['last successful poll 43205s ago'], 'sync_age_s': 43205.0, 'sync_status': 'failing'})
```

## 6. `player_lookup` cannot say a player was drafted unless he was one of the last 12 picks

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:368 reads `s["recent_picks"]`, which `state._recent_picks` (state.py:183) cuts to `RECENT_PICKS_LIMIT = 12`
- **Input:** `player_lookup("Josh Allen")` and `("Jahmyr Gibbs")` after 40 picks; both went in the first round.
- **What happens:** `found: false, already_drafted: [], message: "No available player matches 'Josh Allen'. He may be drafted, or outside the top of the board."` Only the last 12 picks can produce `He has already been drafted`.
- **What should happen:** The tool promises "whether he is still available"; a drafted player is reported as drafted with his pick number.
- **Written source:** player_lookup docstring (above); the tool's own message branch `if gone ... He has already been drafted.`
- **Who notices, and when:** Any lookup of a player drafted more than 12 picks ago: from pick 13 on, "drafted" and "never on the board" are the same answer.
- **Smallest fix:** Build `gone` from `service.session.effective_picks()` and the board by id, not from the 12-row feed.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("sleeper_boyfun", slot=4); play(svc, 40)
for nm in ["Josh Allen", "Jahmyr Gibbs", "Nico Collins"]:
    pick = next((p.pick_no for p in svc.session.picks if next(e for e in svc.board.entries if e.player_id == p.player_id).name == nm), None)
    r = call(svc, "player_lookup", name=nm)
    print(nm, "| really drafted at pick", pick, "|", r["found"], r["already_drafted"], "|", r["message"])
```

Output as run:

```text
Josh Allen | really drafted at pick 3 | False [] | No available player matches 'Josh Allen'. He may be drafted, or outside the top of the board.
Jahmyr Gibbs | really drafted at pick 2 | False [] | No available player matches 'Jahmyr Gibbs'. He may be drafted, or outside the top of the board.
Nico Collins | really drafted at pick 32 | False [{'name': 'Nico Collins', 'position': 'WR', 'pick_no': 32, 'by_slot': 9}] | No available player matches 'Nico Collins'. He has already been drafted.
```

## 7. After the last pick of the draft, `recommend` still recommends, says "THIS IS MY LAST PICK", and says every remaining pick is committed to an unfilled slot

- **Severity:** wrong report
- **File and line:** src/audible/draft/urgency.py:255-261 (`is_last_pick` is true whenever `survival_horizon is None and my_picks_remaining is not None`, which a finished draft satisfies with `my_picks_remaining == 0`); src/audible/server/mcp.py:346-352
- **Input:** Davis Drive seat 8, all 128 picks made.
- **What happens:** `the_call.pick` = Brandon Aubrey with `why_now: "THIS IS MY LAST PICK -- there is no later pick of mine to measure to, ..."`; every row's `survival_arithmetic` is the same sentence; `basis: "every remaining pick is committed to an unfilled starting slot, so only players who fill one are considered"` with `my_picks_remaining: 0`; `recommendations` hold K rows labelled `fills an unfilled starting slot`. `draft_status` beside it says `draft_complete: true`.
- **What should happen:** A finished draft answers that it is over (or `board_ready` with an empty recommendation and a plain message), not a last-pick call.
- **Written source:** urgency.py `is_last_pick` docstring: "The seat is resolved and holds no pick after this one"; `LAST_PICK` text; mcp.py `basis`; `draft_status.draft_complete`.
- **Who notices, and when:** Anyone calling `recommend` after the room finishes (the 2027 drafts end exactly this way), including Claude answering "what should I have done".
- **Smallest fix:** In `is_last_pick` require `my_picks_remaining >= 1`; in `recommend` return a short `draft_complete` answer when `clock['complete']`.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("espn_davis_drive", slot=8); play(svc, 128)
r = call(svc, "recommend", limit=2)
print({k: r[k] for k in ("picks_until_mine", "my_picks_remaining", "slack_picks", "rival_picks_before_my_next")})
print("basis:", r["basis"])
print("the_call.why_now:", r["the_call"]["why_now"])
for x in r["recommendations"]: print(x["name"], x["position"], "|", x["survival_arithmetic"][:40], "|", x["reason"][:70])
print("draft_status.draft_complete:", call(svc, "draft_status")["draft_complete"])
```

Output as run:

```text
{'picks_until_mine': None, 'my_picks_remaining': 0, 'slack_picks': -2, 'rival_picks_before_my_next': None}
basis: every remaining pick is committed to an unfilled starting slot, so only players who fill one are considered
the_call.why_now: THIS IS MY LAST PICK -- there is no later pick of mine to measure to, so nobody is filtered as likely to last; fills an empty K starting slot; ADP does not predict points at K -- this figure is low confidence
Brandon Aubrey K | THIS IS MY LAST PICK -- there is no late | VORP #94 (consensus #140); fills an unfilled starting slot; our opport
Cam Little K | THIS IS MY LAST PICK -- there is no late | VORP #106 (consensus #143); fills an unfilled starting slot; our oppor
draft_status.draft_complete: True
```

## 8. `survival_pct` reads 100 (and `priced_by_market: true`) on every priced player when there is no next pick to measure to: seat unresolved, my last pick, after the draft

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:127 (`round(player["survival"] * 100) if player.get("adp_known")`) with src/audible/draft/live.py:205-207 (`if not opponent_picks: return 1.0`; `opponent_picks` is None in these states)
- **Input:** BoyFun with the seat unresolved at pick 1 (`slot_source: unresolved`); Davis Drive seat 8 on its last pick (pick 121) and after the draft.
- **What happens:** `best_available` and `recommend` rows carry `survival_pct: 100, priced_by_market: true` while the same row's `survival_arithmetic` is `null` (seat unresolved) or `THIS IS MY LAST PICK ...`. The row contradicts itself. The code comment on `_slim` says reporting 100% "would read as 'safe to wait' on no evidence at all" and returns None for unpriced players only.
- **What should happen:** `survival_pct: null` whenever `survives_by`/the horizon is null, as it is for an unpriced player. (The back-to-back 1.0 of `survival()` is known and not reported here; this is the no-horizon case.)
- **Written source:** mcp.py `_slim` comment at :125-126 and :133-135 (None is unknown, never a number-shaped value); urgency.py `_arithmetic` docstring on the unresolved seat.
- **Who notices, and when:** Claude reading `survival_pct` as the odds a player lasts, before the seat resolves on Sleeper (documented as the normal pre-draft state) and at the final pick.
- **Smallest fix:** In `_slim` return None for `survival_pct` unless `next_pick is not None` (and the draft has a later pick of mine).

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("sleeper_boyfun", slot=None, status="pre_draft")
r = call(svc, "best_available", limit=2)
print("seat unresolved:", [(p["name"], p["survival_pct"], p["priced_by_market"], p["survives_by"], p["survival_arithmetic"]) for p in r["players"]])
svc = mk("espn_davis_drive", slot=8); play(svc, 120)
print("my last pick, pick", call(svc, "draft_status")["current_pick"])
r = call(svc, "best_available", limit=2)
print("  ", [(p["name"], p["survival_pct"], p["priced_by_market"], p["survival_arithmetic"][:25]) for p in r["players"]])
play(svc, 128); r = call(svc, "best_available", limit=2)
print("after the draft:", [(p["name"], p["survival_pct"], p["priced_by_market"], p["survival_arithmetic"][:25]) for p in r["players"]])
```

Output as run:

```text
seat unresolved: [('Jahmyr Gibbs', 100, True, None, None), ('Bijan Robinson', 100, True, None, None)]
my last pick, pick 121
   [('Matthew Golden', 100, True, 'THIS IS MY LAST PICK -- t'), ('Mark Andrews', 100, True, 'THIS IS MY LAST PICK -- t')]
after the draft: [('Brenton Strange', 100, True, 'THIS IS MY LAST PICK -- t'), ('Brandon Aubrey', 100, True, 'THIS IS MY LAST PICK -- t')]
```

## 9. `recommend` orders rows by `effective_score` but publishes neither it nor the bye penalty on the rows, and each `reason` quotes only the VORP rank, so rows appear out of order with no stated cause

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:101-159 (`_slim` drops `effective_score`, `marginal_start_factor`, `bye_conflict_penalty`) and :289-310 (the reason text)
- **Input:** Davis Drive seat 8 on its pick-18 turn holding Gibbs and Allen (made-up picks, 17 gone).
- **What happens:** Among the `grab_now` rows the list reads VORP #17, #21, #20: Drake London (#21) before Chase Brown (#20). Neither `reason` mentions a bye or a discount. The state has the cause (Chase Brown `bye_conflict_penalty` 1.95, effective 75.95, against London's 0.65 and 77.15) but only `the_call.pick` and `.runner_up` carry it.
- **What should happen:** Each row carries the number it was ordered by (and its two parts), or the reason names the bye collision; `state._score_rows` says the number is published "so the ordering is arguable instead of hidden".
- **Written source:** state.py `_score_rows` docstring: "publishing the number on the row makes the ordering arguable instead of hidden"; mcp.py `_slim` docstring (ranks say what order, only magnitudes say by how much).
- **Who notices, and when:** Claude explaining why #21 is ahead of #20: it will invent a football reason.
- **Smallest fix:** Add `effective_score`, `marginal_start_factor`, `bye_conflict_penalty` to `_slim` (the page already has them) and, when the penalty is above zero, add it to `reason`.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("espn_davis_drive", slot=8); T, R = 8, 16
E = {e.name: e for e in svc.board.entries}
mine = snake_pick_numbers(8, T, R)[:2]; held = [E["Jahmyr Gibbs"].player_id, E["Josh Allen"].player_id]
filler = (e for e in order_by_adp(svc) if e.player_id not in held)
svc.session.picks = [Pick(pick_no=k, round=(k-1)//T+1, draft_slot=my_slot_on_clock(k, T, R),
                          player_id=held[mine.index(k)] if k in mine else next(filler).player_id) for k in range(1, 18)]
svc._invalidate()
r = call(svc, "recommend", limit=8); s = st.build_state(svc)
eff = {p["id"]: (p["effective_score"], p["bye_conflict_penalty"]) for p in s["best_available"]}
print("row keys that carry an ordering score:", [k for k in r["recommendations"][0] if "eff" in k or "penalty" in k or "factor" in k])
for x in r["recommendations"][:6]:
    print("VORP #%-3d %-20s grab_now=%-5s state effective/penalty=%s | reason: %s" % (x["vorp_rank"], x["name"], x["grab_now"], eff[x["id"]], x["reason"][:44]))
```

Output as run:

```text
row keys that carry an ordering score: []
VORP #12  Nico Collins         grab_now=True  state effective/penalty=(91.95, 0.65) | reason: VORP #12 (consensus #36); fills an unfilled 
VORP #14  Kenneth Walker       grab_now=True  state effective/penalty=(86.05, 0.65) | reason: VORP #14 (consensus #42); fills an unfilled 
VORP #15  Brock Bowers         grab_now=True  state effective/penalty=(82.95, 0.65) | reason: VORP #15 (consensus #46); fills an unfilled 
VORP #17  A.J. Brown           grab_now=True  state effective/penalty=(79.65, 0.65) | reason: VORP #17 (consensus #41); fills an unfilled 
VORP #21  Drake London         grab_now=True  state effective/penalty=(77.15, 0.65) | reason: VORP #21 (consensus #45); fills an unfilled 
VORP #20  Chase Brown          grab_now=True  state effective/penalty=(75.95, 1.95) | reason: VORP #20 (consensus #49); fills an unfilled
```

## 10. `compare` silently takes the first fitting player, returns one player twice when asked twice, and treats an empty name as the top player

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:393-397
- **Input:** `compare(["Chris Jones", "Jahmyr Gibbs"])` (two Chris Joneses, DL at rank 466 and DB at 6808); `compare(["Allen", "Brown"])`; `compare(["Josh Allen", "josh allen"])`; `compare(["", ""])`.
- **What happens:** Each name resolves to the first row in board order with no word that more than one fitted: Chris Jones the DL, "Allen" = Josh Allen the QB, "Brown" = Amon-Ra St. Brown. Asking for Josh Allen twice returns him twice in `players`. `["", ""]` returns Jahmyr Gibbs twice. `not_available` is the only side channel and holds only misses.
- **What should happen:** When a name fits several players the answer names which was chosen (and the others), a repeated player is returned once with a note, an empty name is refused. A "side by side" of one player against himself is not a comparison.
- **Written source:** compare docstring: "Put 2-5 available players side by side on the same axes, so the tradeoff between them is explicit rather than inferred".
- **Who notices, and when:** Claude on the clock comparing `Allen` / `Brown` / `Jones`; it will describe the first fitting player as the one Eric meant.
- **Smallest fix:** Collect every fitting row per name; if more than one, return the first but add `chosen_among` with the others' ids/positions; de-duplicate by player id; reject blank names.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("sleeper_boyfun", slot=4)
def cmp(names):
    r = call(svc, "compare", names=names)
    return [(p["name"], p["position"], p["vorp_rank"]) for p in r["players"]], r["not_available"], sorted(set(r) - {"players", "not_available", "axes", "sync"})
print("Chris Jones rows:", [(e.position, e.vorp_rank) for e in svc.board.entries if e.name == "Chris Jones"])
for names in (["Chris Jones", "Jahmyr Gibbs"], ["Allen", "Brown"], ["Josh Allen", "josh allen"], ["", ""]):
    print(names, "->", cmp(names))
```

Output as run:

```text
Chris Jones rows: [('DL', 466), ('DB', 6808)]
['Chris Jones', 'Jahmyr Gibbs'] -> ([('Chris Jones', 'DL', 466), ('Jahmyr Gibbs', 'RB', 1)], [], [])
['Allen', 'Brown'] -> ([('Josh Allen', 'QB', 7), ('Amon-Ra St. Brown', 'WR', 10)], [], [])
['Josh Allen', 'josh allen'] -> ([('Josh Allen', 'QB', 7), ('Josh Allen', 'QB', 7)], [], [])
['', ''] -> ([('Jahmyr Gibbs', 'RB', 1), ('Jahmyr Gibbs', 'RB', 1)], [], [])
```

## 11. `recommend.basis` says roster need is "the tiebreaker"; need is never compared, ties go to `vorp_rank`

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:350-352 against src/audible/draft/ordering.py:279-316 (`scored` = `(-effective_score, vorp_rank)`)
- **Input:** Davis Drive, my picks fill every starter except DEF, 72 picks in, `slack_picks: 7` (so `basis` is the second string). Made-up board: every player past board rank 30 is worth exactly 0 over replacement, so the rest of the board ties at `effective_score` 0.
- **What happens:** `basis` = "league value first, with survival to my next pick ahead of it and roster need as the tiebreaker". The eight rows returned are all `fills_a_need: false`, in VORP-rank order (71, 72, 73, ...), while the defences (LAR #80, HOU #87, SEA #92), the only unfilled slot, have `fills_need: true` and the same `effective_score` 0.0 and are not among them.
- **What should happen:** Either need breaks the tie (a defence among the first rows) or the basis does not claim it. STATE.md records the decision that an empty slot "does not reorder anything", which is what the code does.
- **Written source:** docs/STATE.md "Standing decisions": "An empty starting slot does not reorder anything: `marginal_start_factor` pays no bonus for filling one."; ordering.py `marginal_start_factor` docstring.
- **Who notices, and when:** Claude quoting `basis` to explain a recommendation ("need is the tiebreaker") when need played no part; low stakes where ties only occur at zero value.
- **Smallest fix:** Reword the string: "league value first (grab-now players ahead of it), discounted for depth and byes; ties by board rank".

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
import dataclasses
svc = mk("espn_davis_drive", slot=8); T, R = 8, 16
svc.board = type(svc.board)(svc.board.league_key, [dataclasses.replace(e, vorp=0.0) if e.vorp_rank > 30 else e for e in svc.board.entries])
E = svc.board.entries
def top(pos, k=1, skip=0): return [e for e in E if e.position == pos][skip:skip+k]
mine_ids = [top("QB")[0], top("RB")[0], top("RB", 1, 1)[0], top("WR")[0], top("WR", 1, 1)[0], top("TE")[0], top("RB", 1, 2)[0], top("K")[0]]
mine = snake_pick_numbers(8, T, R); used = {e.player_id for e in mine_ids}
filler = (e for e in E if e.player_id not in used and e.position != "DEF")
svc.session.picks = [Pick(pick_no=k, round=(k-1)//T+1, draft_slot=my_slot_on_clock(k, T, R),
                          player_id=mine_ids[mine.index(k)].player_id if k in mine[:8] else next(filler).player_id) for k in range(1, mine[8])]
svc._invalidate()
ds = call(svc, "draft_status"); r = call(svc, "recommend", limit=8)
print({k: ds[k] for k in ("current_pick", "unfilled_starting_slots", "slack_picks")}); print("basis:", r["basis"])
s = st.build_state(svc); eff = {p["id"]: p["effective_score"] for p in s["best_available"]}
for x in r["recommendations"]: print(x["vorp_rank"], x["name"], x["position"], "fills_a_need", x["fills_a_need"], "effective", eff[x["id"]])
print("defences on the board tying at 0:", [(p["name"], p["vorp_rank"], p["effective_score"], p["fills_need"]) for p in s["best_available"] if p["position"] == "DEF"][:3])
```

Output as run:

```text
{'current_pick': 72, 'unfilled_starting_slots': ['DEF'], 'slack_picks': 7}
basis: league value first, with survival to my next pick ahead of it and roster need as the tiebreaker -- there are still more picks than empty slots
71 Rhamondre Stevenson RB fills_a_need False effective 0.0
72 Drake Maye QB fills_a_need False effective 0.0
73 George Kittle TE fills_a_need False effective 0.0
74 Travis Kelce TE fills_a_need False effective 0.0
75 Carnell Tate WR fills_a_need False effective 0.0
76 Courtland Sutton WR fills_a_need False effective 0.0
77 TreVeyon Henderson RB fills_a_need False effective 0.0
78 Jaylen Warren RB fills_a_need False effective 0.0
defences on the board tying at 0: [('LAR', 80, 0.0, True), ('HOU', 87, 0.0, True), ('SEA', 92, 0.0, True)]
```

## 12. `recent_picks(limit=N)` accepts up to 30 and returns at most 12, without saying so

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:422-431 (`limit` le=30, `s["recent_picks"][:limit]`) and src/audible/server/state.py:29,183 (`RECENT_PICKS_LIMIT = 12`)
- **Input:** `recent_picks(limit=30)` at pick 65 and pick 129 (Davis Drive).
- **What happens:** 12 picks are returned; no field says the list was cut.
- **What should happen:** The last 30 picks, or a refusal / note that 12 is the most served.
- **Written source:** `recent_picks` docstring "The last N picks" and the schema (`le=30`).
- **Who notices, and when:** Claude asked "what has gone in the last two rounds" in an 8-team league; it summarises 12 picks as 30.
- **Smallest fix:** Slice from `service.session.effective_picks()` for the tool (the page keeps its 12), or lower `le` to 12.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("espn_davis_drive", slot=8)
for n in (5, 64, 128):
    play(svc, n); rp = call(svc, "recent_picks", limit=30)
    print("picks made", n, "| limit=30 returned", len(rp["picks"]), "| keys:", sorted(set(rp) - {"picks", "sync"}))
```

Output as run:

```text
picks made 5 | limit=30 returned 5 | keys: ['position_counts_last_10', 'runs', 'tier_cliffs']
picks made 64 | limit=30 returned 12 | keys: ['position_counts_last_10', 'runs', 'tier_cliffs']
picks made 128 | limit=30 returned 12 | keys: ['position_counts_last_10', 'runs', 'tier_cliffs']
```

## 13. `recent_picks.runs` and `recommend.run` use different definitions of a run and disagree at the same moment

- **Severity:** wrong report
- **File and line:** src/audible/server/state.py:209-229 (window 10, count >= 3 is a run) against src/audible/draft/urgency.py:136-176 (window 8, needs half the window and >= 3) feeding `recommend.run`; src/audible/draft/live.py:242 is a third rule (>= max(3, 0.4*window)) used for `view.runs`, which `state.py` and `mcp.py` do not read (the CLI prints it)
- **Input:** The last 10 picks (made-up) hold 4 WR, 3 RB, 2 TE, 1 QB with only 3 of the WR in the last 8; and 3 WR among 7 RB spread over 10.
- **What happens:** `recent_picks.runs`: `WR run - 4 of the last 10` and `RB run - 3 of the last 10`; `recommend.run`: `run_position: null` (counts WR 3, RB 3 of 8). In the second input `recent_picks` flags a WR run of 3-of-10 as well as RB 7-of-10 while `recommend.run` says RB 6 of 8 and nothing for WR. Also `"WR run - 3 of the last 10"` is printed with only 3 picks made.
- **What should happen:** One definition of a run across both tools, or each labelled with its own window and rule.
- **Written source:** `recent_picks` docstring: "A run means the position is drying up faster than ADP implies." `detect_run` docstring ("Half the window at one position is a run worth naming"); `state._runs` ("3 of 10").
- **Who notices, and when:** Claude called `recent_picks` and `recommend` in one answer and reports a WR run from one and none from the other.
- **Smallest fix:** Make `state._runs` call `detect_run` (or share one constant window and rule), and print the real window length.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("espn_davis_drive", slot=8); T, R = 8, 16
def by(pos, k, skip=0): return [e for e in svc.board.entries if e.position == pos][skip:skip+k]
def setp(es):
    svc.session.picks = [Pick(pick_no=i+1, round=i//T+1, draft_slot=my_slot_on_clock(i+1, T, R), player_id=e.player_id) for i, e in enumerate(es)]; svc._invalidate()
def show(tag):
    rp = call(svc, "recent_picks"); rc = call(svc, "recommend", limit=1)
    print(tag, "\n   recent_picks.runs:", [r["text"] for r in rp["runs"]], "\n   recommend.run:", {k: rc["run"][k] for k in ("window", "counts", "run_position")})
w = by("WR", 4); r = by("RB", 7)
setp([w[0], by("TE", 1)[0], by("QB", 1)[0], w[3]] + by("RB", 2) + [w[1], w[2]] + by("RB", 1, 3) + by("TE", 1, 1)); show("4 WR / 3 RB / 2 TE / QB in 10:")
setp([w[0], r[0], r[1], r[2], w[1], r[3], r[4], r[5], w[2], r[6]]); show("3 WR + 7 RB spread over 10:")
setp(by("WR", 3)); show("only 3 picks made, all WR:")
```

Output as run:

```text
4 WR / 3 RB / 2 TE / QB in 10: 
   recent_picks.runs: ['WR run - 4 of the last 10', 'RB run - 3 of the last 10'] 
   recommend.run: {'window': 8, 'counts': {'TE': 1, 'RB': 3, 'WR': 3, 'QB': 1}, 'run_position': None}
3 WR + 7 RB spread over 10: 
   recent_picks.runs: ['RB run - 7 of the last 10', 'WR run - 3 of the last 10'] 
   recommend.run: {'window': 8, 'counts': {'RB': 6, 'WR': 2}, 'run_position': 'RB'}
only 3 picks made, all WR: 
   recent_picks.runs: ['WR run - 3 of the last 10'] 
   recommend.run: {'window': 3, 'counts': {'WR': 3}, 'run_position': 'WR'}
```

## 14. `draft_status.draft_started` is false after 20 hand-entered picks while `current_pick` is 21

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:199 and src/audible/server/state.py:543 (`started = draft_status not in ("pre_draft", "")`)
- **Input:** ESPN league mirrored by hand (the documented way, STATE.md "ESPN live picks"): the session stays `pre_draft`; 20 `mark_taken` calls.
- **What happens:** `draft_started: false`, `current_pick: 21`, `picks_until_mine: 1`. The page has `next_mark` for exactly this (state.py:545-556 comment: "the page just never said so, because it asked `draft.started` instead"); the tool exposes `draft_started` and not `next_mark`.
- **What should happen:** `draft_started` true once any pick (synced or manual) exists, or the field is not offered.
- **Written source:** state.py comment at 545-556; docs/STATE.md "Manual picks are real picks".
- **Who notices, and when:** Claude on a hand-mirrored ESPN draft states that the draft has not started.
- **Smallest fix:** `draft_started = status not in (pre_draft, '') or bool(effective_picks)` in `draft_status` (or build_state).

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
svc = mk("espn_green_hope", slot=6, status="pre_draft")
for e in svc.board.entries[:20]: call(svc, "mark_taken", player_id=e.player_id)
ds = call(svc, "draft_status")
print({k: ds[k] for k in ("current_pick", "round", "draft_started", "draft_complete", "picks_until_mine")})
```

Output as run:

```text
{'current_pick': 21, 'round': 3, 'draft_started': False, 'draft_complete': False, 'picks_until_mine': 1}
```

## 15. `state.py` module caches serve one league's ESPN rank and gap columns to another league in the same process (including a Sleeper league)

- **Severity:** wrong report
- **File and line:** src/audible/server/state.py:251-252 (`_gap_cache`, `_rank_cache`), :46 (`_player` reads `_rank_cache` for any league), :366-368 (`_espn_gaps` returns the cache whatever service asks: 366-368)
- **Input:** Two services in one process: Davis Drive then Green Hope; and Davis Drive then BoyFun (Sleeper). ESPN adapter and catalog replaced by fakes giving one made-up ESPN rank list (`/tmp` fakes, shown).
- **What happens:** Green Hope's page serves Davis Drive's `vs_espn` for 63 of 191 rows (the gap is computed from Davis Drive's VORP ranks). BoyFun, a Sleeper league whose `platform_rank` is documented as always null, serves `platform_rank` 1, 2, 4 on Gibbs, Bijan, Nacua after an ESPN league, and 112 rows carry an ESPN gap against 0 alone.
- **What should happen:** Each league's service reports its own columns; Sleeper has none.
- **Written source:** mcp.py `_slim` comment: `platform_rank` is "None on Sleeper, which publishes ADP markets and no displayed rank at all"; sim/seat.py `reset_state_caches` docstring ("THEY ARE KEYED BY NOTHING ... the first league or season through the process serves every later one").
- **Who notices, and when:** Nobody in deployment today (one league per process); it matters for the sim, a test, or a future combined server, where it is silent.
- **Smallest fix:** Key the caches by `config.key` (or hold them on the service).

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
import audible.adapters.espn as espn_mod, audible.adapters.sleeper as sl_mod, audible.draft.espn_ids as ei
base = load_board("espn_davis_drive")
catalog = {e.player_id: {"espn_id": "E" + e.player_id} for e in base.entries}
rank_order = sorted(base.entries, key=lambda e: (e.adp is None, e.adp or 0))
pool = [{"player": {"id": "E" + e.player_id, "draftRanksByRankType": {espn_mod.RANK_TYPE: {"rank": i + 1}}}} for i, e in enumerate(rank_order[:400])]
class FakeSleeper:
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def get_players_catalog(s): return catalog
class FakeEspn(FakeSleeper):
    @classmethod
    def for_league(cls, cfg): return cls()
    def get_player_pool(s, cfg): return pool
espn_mod.EspnAdapter = FakeEspn; sl_mod.SleeperAdapter = FakeSleeper; ei.build_supplement = lambda p, c: {}
dd = mk("espn_davis_drive", slot=8); gh = mk("espn_green_hope", slot=6); bf = mk("sleeper_boyfun", slot=4)
def fresh(): st._gap_cache = None; st._rank_cache = {}; st._bye_cache = {"DET": 6}    # the caches are what is under test
def cols(svc): return {p["id"]: (p["vs_espn"], p["espn_rank"]) for p in st.build_state(svc)["best_available"]}
fresh(); cols(dd); shared = cols(gh); fresh(); alone = cols(gh)
print("Green Hope rows (of %d) whose gap/rank differ from a fresh process:" % len(alone), sum(1 for k in alone if shared[k] != alone[k]))
fresh(); cols(dd); bf_shared = cols(bf); fresh(); bf_alone = cols(bf)
print("BoyFun rows with an ESPN gap: after Davis Drive in-process", sum(v[0] is not None for v in bf_shared.values()), "| alone", sum(v[0] is not None for v in bf_alone.values()))
fresh(); cols(dd); print("BoyFun MCP platform_rank after Davis Drive:", [(p["name"], p["platform_rank"]) for p in call(bf, "best_available", limit=3)["players"]])
fresh(); print("BoyFun MCP platform_rank alone:           ", [(p["name"], p["platform_rank"]) for p in call(bf, "best_available", limit=3)["players"]])
```

Output as run:

```text
Green Hope rows (of 191) whose gap/rank differ from a fresh process: 63
BoyFun rows with an ESPN gap: after Davis Drive in-process 112 | alone 0
BoyFun MCP platform_rank after Davis Drive: [('Jahmyr Gibbs', 1), ('Bijan Robinson', 2), ('Puka Nacua', 4)]
BoyFun MCP platform_rank alone:            [('Jahmyr Gibbs', None), ('Bijan Robinson', None), ('Puka Nacua', None)]
```

## 16. A NaN projection takes the whole page down (`/api/state` 500), and a NaN VORP is ranked as worth 0 without a word

- **Severity:** wrong report
- **File and line:** src/audible/server/app.py:99 (`JSONResponse(build_state(...))` refuses NaN); src/audible/server/state.py:782 (`max(0.0, float(row.get("vorp") or 0.0))`, NaN comparisons give 0.0) and :70,82 (`round(e.vorp, 2)`, `round(e.points, 1)` keep NaN)
- **Input:** A made-up board (Davis Drive, four rows edited): one player with `points = NaN`, one with `vorp = NaN`, one with `adp = None`, one with `team = None`. (No pinned board holds a NaN; whether the live build can produce one was not tested.)
- **What happens:** The tools return `null` for the NaN points (unknown, correct) and show the no-ADP player with `survival_pct: null, priced_by_market: false`, the no-team player with `bye_week: null` (correct). The NaN-VORP player (board rank 4, Ja'Marr Chase) gets `effective_score` 0.0 and is served as the 7th `recommend` row, behind players ranked 8, 9 and 10, with no word that his value is unknown. `GET /api/state` raises `ValueError: Out of range float values are not JSON compliant: nan` (HTTP 500), so the page shows nothing.
- **What should happen:** NaN is unknown on every surface: the page serves `null` and the row is not priced as zero-valued.
- **Written source:** state.py comments on `_player` ("None means ... which the page renders blank rather than as 0") and `_slim` ("None is UNKNOWN, never zero").
- **Who notices, and when:** Only if a NaN reaches the board. The page then fails at the one time it cannot be reloaded.
- **Smallest fix:** Map non-finite floats to None in `_player` (one helper), and treat a non-finite VORP as unpriced in `_score_rows`.

Reproduction (preamble: `from h_common import *`, plus the helpers `order_by_adp` / `play` from the appendix):

```python
import dataclasses
from fastapi.testclient import TestClient
from audible.server.app import create_app
svc = mk("espn_davis_drive", slot=8); es = list(svc.board.entries)
es[0] = dataclasses.replace(es[0], adp=None, adp_rank=None, value=None)   # Gibbs: no ADP
es[1] = dataclasses.replace(es[1], team=None)                              # Bijan: no team
es[2] = dataclasses.replace(es[2], points=float("nan"))                    # Nacua: NaN points
es[3] = dataclasses.replace(es[3], vorp=float("nan"))                      # Chase: NaN VORP
svc.board = type(svc.board)(svc.board.league_key, es); svc._invalidate()
for p in call(svc, "best_available", limit=4)["players"]:
    print(p["name"], "adp", p["adp"], "survival_pct", p["survival_pct"], "priced", p["priced_by_market"], "team", p["team"], "bye", p["bye_week"], "points", p["points"])
rec = call(svc, "recommend", limit=10)["recommendations"]
print("recommend order (name, vorp_rank):", [(x["name"], x["vorp_rank"]) for x in rec])
s = st.build_state(svc); print("state row for Chase: vorp", s["best_available"][3]["vorp"], "effective_score", s["best_available"][3]["effective_score"])
try:
    with TestClient(create_app(svc, warm=False)) as c: print("GET /api/state ->", c.get("/api/state").status_code)
except Exception as ex: print("GET /api/state raised", type(ex).__name__, ex)
```

Output as run:

```text
Jahmyr Gibbs adp None survival_pct None priced False team DET bye 6 points 268.4
Bijan Robinson adp 2.2 survival_pct 9 priced True team None bye None points 260.9
Puka Nacua adp 4.5 survival_pct 17 priced True team LAR bye 11 points None
Ja'Marr Chase adp 3.9 survival_pct 13 priced True team CIN bye 6 points 256.6
recommend order (name, vorp_rank): [('Bijan Robinson', 2), ('Puka Nacua', 3), ('Jonathan Taylor', 5), ('Jaxon Smith-Njigba', 8), ('Christian McCaffrey', 9), ('Amon-Ra St. Brown', 10), ("Ja'Marr Chase", 4), ('Jahmyr Gibbs', 1), ('Derrick Henry', 6), ('James Cook', 7)]
state row for Chase: vorp nan effective_score 0.0
GET /api/state raised ValueError Out of range float values are not JSON compliant: nan
```

---

## Checked, holds

- (1) `draft_status` clock block against a plain recount from the snake (current pick, round, seat on the clock, next pick, picks until mine, picks remaining, rival picks to the horizon, `draft_complete`): 4 leagues x 6 moments (first pick, end of round 1, the wheel, the middle, my last pick minus one, after the draft): 0 mismatches. Tool and `/api/state` clock fields identical at 9 moments x 4 leagues.
- (1) Row recount over 1,800 `best_available` + `recommend` rows at 9 moments x 4 leagues: `survives_by` = `adp - horizon` (rounded to 0.1), and `adp`, `points`, `vorp_rank`, `consensus_rank`, `team`, `position`, `name`, `value` equal the board entry: 0 mismatches. `of_which_priced_by_market`, `available_matching`, `my_roster.unfilled` (against an independent bipartite matching of my picks to slots) and `slack_picks` (= my remaining picks - unfilled): 0 mismatches.
- (1) `best_available` order is exactly the board's order minus the drafted; `recent_picks` `picks`, `position_counts_last_10`, `runs`, `tier_cliffs`, `my_roster` slots, and `recommend` `the_call` and `run`, are byte-equal to the same fields of `build_state`; every shared per-row field (bye, usage shares, depth slot, platform rank, grab_now, fills_a_need, flags, deviation) of `best_available` equals the page row for the same id. Only the `recent_picks` length differed (finding 12).
- (1) `tier_cliffs` recounted from the board (top two available at a position, points gap >= 15) at picks 0/30/64/100 on Davis Drive: equal. Within a position the board's order is never points-inverted on any pinned board, so "last before a drop" is true.
- (2) Case: `josh allen` finds Josh Allen. Hyphen, period and apostrophe typed exactly as the board spells them (`Amon-Ra St. Brown`, `A.J. Brown`, `Ja'Marr Chase`, `Josh Hines-Allen`, `D'Andre Swift`) are found. Leading/trailing blanks are stripped. A part of a name that fits many (`Allen`, `Brown`, `la`) returns up to five in board order (but see finding 2 on the lack of a count). No board name carries an accent, so accent handling was not reachable. `compare` with 1 or 6 names and `limit` 0 / 26 / 31 are refused by the schema.
- (2) A player drafted in the last 12 picks (`Nico Collins`, pick 32 of 40) is reported `He has already been drafted` with pick and seat; `mark_taken` of a real id marks him off `best_available` at once.
- (3) Positions that work: `QB RB WR TE K DEF`, any case, and surrounding blanks, on Davis Drive; `DL LB DB` on BoyFun. The pinned BoyFun board holds no `DEF` rows at all (positions: K QB RB WR TE LB DB DL) although the league starts a DEF, so D/ST spellings were exercised on Davis Drive only; whether the live BoyFun board has them was not testable offline.
- (4) Unknown values: no ADP -> `survival_pct: null`, `priced_by_market: false`, `survives_by: null`, and `recommend`'s reason says `unknown odds ... (the market does not price him)`, never `None%`; no team -> `bye_week: null`; usage absent -> `target_share_pct` etc. null (D/ST and K rows); `best_available.note` is set when any returned row is unpriced; a NaN `points` is served as `null` by the tools (but see finding 16 for the page). "No projection" has no representation: `DraftEntry.points` is a required float, so only NaN could stand for it.
- (5) `recommend`, swept every third pick on all four leagues (reason text against the row's own flags, survival percent and rival count in the reason against the row and the clock, `basis` against `slack_picks <= 0`, forced mode rows all `fills_a_need`, `grab_now` rows ahead of the rest): 0 mismatches except findings 9 and 11. With every starter filled (Davis Drive, `unfilled_starting_slots: []`, slack 7) rows read `bench depth -- fills no starting slot` and The Call names a bench WR with no need claim. With only specialists filling a need (my last pick, slack -2) the rows are K/DEF only, in `recommendation_order`. `limit=1` and `limit=25` give the same first row; The Call does not depend on `limit`.
- (6) `mark_taken` of a real id twice: `changed: false, already marked` (true there); `undo_taken` of a real manual id restores him and the clock; `undo_taken` after a sync superseded the manual pick says `nothing to undo` (true there); `mark_taken` before the draft opens works on a real id and the seat on the clock is attributed. The bad-id cases are finding 1.
- (7) `counts_last10` with fewer than ten picks counts the picks there are; unknown players (not on the board) are left out of `position_counts_last_10` and shown as `?` in `detect_run` counts and never as the run; hand-entered picks are counted like synced ones (4 hand-entered WR -> `WR 4`). The `3 of the last 10` wording with fewer picks is part of finding 13.
- (8) A fresh process per league: `/api/state` and the tools agree (see the byte-equal list above). A second league's service in the same process is finding 15; `bye_weeks(season)` also ignores its season argument after the first call (read in `state.py:327`, same root cause, not separately reproduced).
- (9) `/healthz`: 503 with `board not built` / the board error and with `board is empty`; 200 at 12 h - 5 s and 503 at 12 h + 5 s of poll age (strict `>`); 200 with no draft (`draft_id: null`) and an unpolled board. Before-first-poll, failing-since-boot and long-dead-feed are finding 5. `picks` in the body counts synced picks only (manual picks are not included): consistent with the field's source, not reported.

## Not reached

- Nothing in step 2's nine headings was left unrun. Not testable here: the live BoyFun board's D/ST rows (no network), any real NaN source, real ESPN pool ranks (finding 15 uses fakes), and the browser rendering of the page (the review reads `/api/state`, not `index.html`).

## Appendix: harness (`/tmp/h_common.py`, as run)

`mk()` sets `state._gap_cache = {}`, `state._rank_cache = {}` and `state._bye_cache` to a made-up map before it builds a service, as `sim/seat.py` does; finding 15 replaces them on purpose and says so. `call()` uses a real FastMCP in-memory `Client` over `build_mcp(service)`, the same path as `tests/test_mcp.py`.

```python
import sys, time, json, collections
sys.path.insert(0, "/work/scripts"); sys.path.insert(0, "/work/src"); sys.path.insert(0, "/work/tests")
import tempfile
from pathlib import Path
from audible.config import load_league
from audible.draft.service import CockpitService
from audible.draft.live import Pick, snake_pick_numbers, my_slot_on_clock
from audible.server import state as st
from audible.server.mcp import build_mcp
from qa_board_fixture import load_board, load_usage_table
import asyncio
from fastmcp import Client

def reset(byes=None):
    st._gap_cache = {}; st._rank_cache = {}
    st._bye_cache = dict(byes if byes is not None else {})

def mk(league, nstate=0, slot=None, status="drafting", usage=True, picks=0, byes=None):
    reset(byes if byes is not None else {"ARI":9,"ATL":5,"BAL":7,"BUF":7,"CAR":11,"CHI":5,"CIN":10,"CLE":9,"DAL":10,"DEN":12,"DET":8,"GB":5,"HOU":6,"IND":11,"JAX":8,"KC":10,"LV":8,"LAC":12,"LAR":8,"MIA":12,"MIN":6,"NE":14,"NO":11,"NYG":14,"NYJ":9,"PHI":9,"PIT":5,"SF":14,"SEA":8,"TB":9,"TEN":10,"WAS":12})
    cfg = load_league(Path("/work/leagues")/f"{league}.toml")
    svc = CockpitService(cfg, state_dir=Path(tempfile.mkdtemp(prefix="aud")), slot_override=slot)
    if league=="espn_danger_zone":
        import dataclasses
        b=load_board("espn_davis_drive")
        # made-up board for a league with none: Davis Drive's rows, re-labelled and thinned of ADP for every 9th player
        ents=[dataclasses.replace(e, adp=None, adp_rank=None, value=None) if i%9==4 else e for i,e in enumerate(b.entries)]
        svc.board=type(b)(league_key=league, entries=ents)
    else:
        svc.board = load_board(league)
    if usage:
        try: svc.usage = load_usage_table("espn_davis_drive" if league=="espn_danger_zone" else league)
        except Exception as e: print("usage fail", e)
    svc.session.draft_id="d1"; svc.session.draft_status=status
    svc.session.slot = slot; svc.session.slot_source = "override" if slot else "unresolved"
    svc.health.last_success = time.time()
    return svc

def set_picks(svc, n, offset=0):
    """first n board players (by board order, skipping offset) are drafted in snake order"""
    teams = svc.config.num_teams; rounds=svc.session.rounds
    ents = svc.board.entries[offset:offset+n]
    svc.session.picks = [Pick(pick_no=i+1, round=(i)//teams+1, draft_slot=my_slot_on_clock(i+1,teams,rounds), player_id=e.player_id) for i,e in enumerate(ents)]
    svc._invalidate()

def call(svc, tool, **kw):
    async def go():
        async with Client(build_mcp(svc)) as c:
            r = await c.call_tool(tool, kw)
        d = getattr(r,"data",None)
        return d if isinstance(d,dict) else json.loads(r.content[0].text)
    return asyncio.run(go())
```

Helpers defined at the top of every script that needs them:

```python
def order_by_adp(svc):
    return sorted(svc.board.entries, key=lambda e: (e.adp is None, e.adp or 0, e.vorp_rank))
def play(svc, n):
    """The first n players by ADP are drafted, in snake order."""
    T, R = svc.config.num_teams, svc.session.rounds
    svc.session.picks = [Pick(pick_no=i+1, round=i//T+1, draft_slot=my_slot_on_clock(i+1, T, R), player_id=e.player_id)
                         for i, e in enumerate(order_by_adp(svc)[:n])]
    svc._invalidate()
```
