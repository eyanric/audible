# What the MCP tools say against the board they come from, 2026-12-25 (read-and-reproduce; nothing fixed)

**Commit reviewed: `cdc5832`** (`Merge commit 'f23d1f0...' into merged`, branch `lanes/q20898`, equal to `refs/lanes/base` at the start). Working tree clean at the start (`git status --porcelain` empty).

Job: call the nine tools of `src/audible/server/mcp.py` through a real FastMCP in-memory `Client` (the path `tests/test_mcp.py` uses) over the pinned boards in `scripts/fixtures` (BoyFun = League A, 10 teams x 20 rounds, 7,626 entries; Davis Drive = League B, 8 teams x 16 rounds, 3,302 entries; loaded with `load_board` / `load_usage_table` of `scripts/qa_board_fixture.py`) and compare each answer with a value I worked out from the board and the picks, not by calling the code under test: my own snake arithmetic, my own pool (board entries minus the picks made), my own survival queue and logistic, and `GET /api/state` for the same player. The bye map is a made-up one (`state._bye_cache`), and the ESPN gap and rank caches are reset in every process. No network, key, cookie, `.env` or live league; ids in this document are the pinned fixtures' own, and the one made-up token used for situation 8 is not written here.

**Baseline.** `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs tests/test_mcp.py tests/test_mcp_answers.py tests/test_mcp_bye_week.py tests/test_mcp_names.py` on this tree: `127 passed in 7.77s`. Every reproduction below was RAN against this tree; its output is pasted as printed. Each is a script under `/tmp/r20898/final/` (never committed); the shared harness is in the appendix. Install: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim --extra nflverse`.

**Not reported again (as instructed).** Everything in `docs/reviews/draft-advice-2026-12-25.md` (16 findings: phantom ids, namesakes, name matching, position spellings, `/healthz`, drafted beyond 12 picks, after-last-pick, survival at no next pick, effective score, compare choices, `basis` wording, `recent_picks` limit, run rules, `draft_started`, module caches, NaN), `draft-sync-2026-12-25.md`, `draft-page-2026-12-25.md`, `draft-rehearsal-2026-12-25.md` and the other reviews of the day. Their fixes are in this tree (`tests/test_mcp_names.py`, `tests/test_mcp_answers.py`, `tests/test_taken_answers.py`); I checked the fixed behaviour held and report only what is new or what the fix did not reach. `survival()` being 1.0 at back-to-back turns is known and not reported.

## Result: 9 findings

| # | Severity | Finding |
|---|---|---|
| 1 | wrong action | A feed that answers every poll but delivers no pick reads `live` with no warning in all nine tools; the page flags it |
| 2 | wrong action | `mark_taken` and `undo_taken` say nothing about a missing board: a pick is recorded against any text, saved to disk, and is still a phantom pick after the restart |
| 3 | wrong action | `mark_taken(player_id=<a player's name>, off_board=True)` records the name as an off-board pick while the player stays on the board and first in `recommend` |
| 4 | wrong report | `recommend`, `my_roster` and `draft_status.unfilled_starting_slots` present an unknown roster as an empty one when the seat is unresolved |
| 5 | wrong report | `recommend`/`best_available`/`compare`/`player_lookup` all omit the page's data-age and degraded-usage warnings: a board built from 30-day-old inputs, or with usage context missing, looks the same as a fresh one |
| 6 | wrong report | `undo_taken(player_id=<an earlier mark>)` silently re-seats every later hand pick: a rival's player lands on my roster, and the answer only says "<id> is available again" |
| 7 | wrong report | The word "value" means two things in one row, and the one the order uses (VORP in points) is not published: `value` is a rank gap while `reason` and `effective_score` use VORP |
| 8 | wrong report | `recommend.basis` says only players who fill an open slot are considered, and returns players who fill none, when nobody left fills the slot |
| 9 | wrong report | A team code typed for a D/ST is searched inside player names across word boundaries, so `TB` reports "a player of this name was also DRAFTED: Amon-Ra St. Brown" |

Severity key: wrong action (a pick made on a wrong answer), missed action (an answer that hides a pick), wrong report (words or numbers the data does not support), cosmetic. Nothing is rated cosmetic. Findings 1-3 can change a pick directly; nothing here changes a platform (`mark_taken` writes local state only).

---

## 1. A feed that answers every poll but delivers no pick reads `live` with no warning in all nine tools; the page flags it

- **Severity:** wrong action
- **File and line:** src/audible/server/mcp.py:289-310 (`_sync` builds the staleness block from `status`, `age_s` and `last_success` only); src/audible/server/state.py:629-657 (`/api/state` `sync` also carries `picks_stale`, `picks_silent_s`, `pick_silence_limit_s`; none of them reaches a tool)
- **Input:** Davis Drive (League B), seat 8, 20 picks synced. A fake feed returns the same 20 picks with status `drafting` on 180 consecutive polls, 5 s apart (the shape of a 304 replay), through the real `CockpitService.poll_once`. Then every tool is called, and `GET /api/state` for comparison.
- **What happens:** `GET /api/state` says `picks_stale: true`, `picks_silent_s: 895.0` (limit 180). Every one of the nine tools says `status: live`, `warning: null`. Nothing in any answer says the feed has delivered nothing for 15 minutes, so a pick that was made in the room is missing from `best_available` and `recommend`, and the answer carries the "all clear".
- **What should happen:** The tools carry the same silence alarm the page does, or at least a `warning` once `picks_stale` is true.
- **Written source:** mcp.py module docstring: "Every board-returning tool reports staleness. Claude cannot know the sync stalled unless the payload says so, and confidently recommending a player who went three picks ago is the worst failure this system has." service.py:48-67 and state.py:638-647 describe `picks_stale` as the second clock that exists because "a 304 answers that yes while delivering nothing" (2026-09-05 and 2026-09-08 drafts); docs/STATE.md:105.
- **Who notices, and when:** Eric, mid-draft, when he asks Claude about his pick while the platform feed is quiet (the 2026-09-05 failure the second clock was built for). Claude says the data is live and recommends a player who is already gone. Nobody sees it until the pick is made.
- **Smallest fix:** Add `picks_stale`, `picks_silent_s` and `pick_silence_limit_s` to `_sync()` and make `warning` non-null ("no pick has arrived for N s while the draft is running") when `picks_stale` is true.

Reproduction (`/tmp/r20898/final/r1.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
from unittest import mock
from fastapi.testclient import TestClient
from audible.server.app import create_app
from audible.draft.sync import DraftUpdate
class FakeSync:                     # the feed answers every poll with the SAME 20 picks (what a 304 replay looks like)
    name="fake"
    def __init__(s,picks): s.picks=picks
    def poll(s,draft_id,*,want_meta,slot_locked): return DraftUpdate(draft_id="d1",picks=list(s.picks),status="drafting",rounds=16)
    def close(s): pass
svc=mk("espn_davis_drive",8); play(svc,20)
svc._sync=FakeSync(list(svc.session.picks))
clock=[1_800_000_000.0]
with mock.patch("audible.draft.service.time.time",lambda:clock[0]), mock.patch("audible.server.state.time.time",lambda:clock[0]):
    for i in range(1,181):                        # 15 minutes of polls, one per 5 s, every one succeeds
        clock[0]+=5; assert svc.poll_once()
    page=TestClient(create_app(svc,warm=False)).get("/api/state").json()["sync"]
    print("GET /api/state sync:",{k:page[k] for k in ("status","age_s","picks_stale","picks_silent_s","pick_silence_limit_s","poll_count")})
    for t,kw in [("draft_status",{}),("best_available",{}),("recommend",{}),("my_roster",{}),("recent_picks",{}),("player_lookup",{"name":"Dak Prescott"}),("compare",{"names":["Dak Prescott","Bo Nix"]}),("mark_taken",{"player_id":"zzz"}),("undo_taken",{})]:
        print(f"{t:14}", call(svc,t,**kw)["sync"])
```

Output as run:

```text
GET /api/state sync: {'status': 'live', 'age_s': 0.0, 'picks_stale': True, 'picks_silent_s': 895.0, 'pick_silence_limit_s': 180.0, 'poll_count': 180}
draft_status   {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
best_available {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
recommend      {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
my_roster      {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
recent_picks   {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
player_lookup  {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
compare        {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
mark_taken     {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
undo_taken     {'age_seconds': 0.0, 'status': 'live', 'last_success': '08:15:00', 'warning': None}
```

## 2. `mark_taken` and `undo_taken` say nothing about a missing board: a pick is recorded against any text, saved to disk, and is still a phantom pick after the restart

- **Severity:** wrong action (needs the board to have failed or still be building; it is then the only way to enter a pick)
- **File and line:** src/audible/server/mcp.py:235-236 (`unknown_id_message` returns None when `service.board is None`), :853-885 (`mark_taken` builds its note from `changed` only); the seven other tools return `board_ready: false` and a message (mcp.py:313-314)
- **Input:** Board build failed (`board_error` set, `board` None). `mark_taken("Jahmyr Gibbs")` (a name, not an id). Then a restart: a new service restores the state file and has the board.
- **What happens:** `changed: true`, `note: "marked unavailable locally"`, no `board_ready`, no message that no board exists and nothing was checked. The text is written to the state file as pick 1. After the restart the pick is `(1, 'Jahmyr Gibbs', '?', 1)` in `recent_picks`, the clock is at pick 2, and the real Jahmyr Gibbs is still first on `best_available`. `undo_taken` on the same service answers `zzz is available again` for an id that was never a player.
- **What should happen:** The two tools that write say, like the other seven, that there is no board and that the id was not checked; or refuse until the board is built.
- **Written source:** mcp.py:227-233 docstring of `unknown_id_message` ("With no board built yet there is nothing to check it against and it is accepted, as before") covers the acceptance, not the silence; tests/test_mcp_names.py `test_mark_taken_with_no_board_built_accepts_as_before_holds_today` pins the acceptance only; mcp.py:13-17 (every tool reports state of its data).
- **Who notices, and when:** Eric or Claude on a night the board build failed, the first time a pick is entered by hand. The clock, `picks_until_mine`, slack and the survival numbers are then wrong for the rest of the draft, and the same phantom is restored after every restart.
- **Smallest fix:** When `service.board is None`, have `mark_taken` and `undo_taken` return `_not_ready` (or add `board_ready: false` and a warning to the note) instead of recording an unchecked id.

Reproduction (`/tmp/r20898/final/r10.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
svc=mk("sleeper_boyfun",4); good=svc.board; svc.board=None; svc.board_error="RuntimeError: nflverse 404"
r=call(svc,"mark_taken",player_id="Jahmyr Gibbs"); print("no board, mark_taken:",{k:r[k] for k in ("changed","note","manual_picks_entered")}, "| board_ready key present:", "board_ready" in r)
print("state file on disk:",json.loads(svc._state_path.read_text())["manual_picks"][0]["player_id"])
# the operator fixes the cause and restarts: a new service restores the file and builds the board
svc2=mk("sleeper_boyfun",4); svc2.session=svc2._fresh_session(None); svc2._state_dir=svc._state_dir
print("restore:",svc2.restore()); 
rp=call(svc2,"recent_picks"); ds=call(svc2,"draft_status")
print("after restart: recent_picks =",[(p["pick_no"],p["name"],p["position"],p["slot"]) for p in rp["picks"]],"| current_pick",ds["current_pick"],"picks_until_mine",ds["picks_until_mine"],"| best available #1:",call(svc2,"best_available",limit=1)["players"][0]["name"])
```

Output as run:

```text
no board, mark_taken: {'changed': True, 'note': 'marked unavailable locally', 'manual_picks_entered': 1} | board_ready key present: False
state file on disk: Jahmyr Gibbs
restore: True
after restart: recent_picks = [(1, 'Jahmyr Gibbs', '?', 1)] | current_pick 2 picks_until_mine 2 | best available #1: Jahmyr Gibbs
```

## 3. `mark_taken(player_id=<a player's name>, off_board=True)` records the name as an off-board pick while the player stays on the board and first in `recommend`

- **Severity:** wrong action (low likelihood: needs the model to set `off_board` on a name)
- **File and line:** src/audible/server/mcp.py:862 (`refusal = None if off_board and text else unknown_id_message(...)`: with `off_board` the id-or-name check, and the hint that finds the player's id, are skipped)
- **Input:** Davis Drive, pick 1. `mark_taken("Jahmyr Gibbs")` (refused, with the id), then the same text with `off_board=True`.
- **What happens:** The second call returns `changed: true`, "recorded as an off-board pick (not on the board); the clock moved". The clock moves to pick 2, `recent_picks` shows `(1, 'Jahmyr Gibbs', '?')`, and `best_available` and `recommend` still put Jahmyr Gibbs first and `player_lookup` still finds him available.
- **What should happen:** Text that matches a board player by name is refused with his id, whether or not `off_board` is set (the docstring says the flag is for "a name no board tool returns").
- **Written source:** mcp.py:853-860 docstring: "Set `off_board` ONLY when the room drafted a player who is not on the board at all (a name no board tool returns)".
- **Who notices, and when:** Claude, after its first call is refused, if it reads the refusal as "the name is unknown" and sets the flag. Then Eric is told to draft the player who has already gone.
- **Smallest fix:** Keep the exact-name check (`_board_hint`) when `off_board` is set and refuse an exact name or id that is on the board.

Reproduction (`/tmp/r20898/final/r5.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
svc=mk("espn_davis_drive",8)
top=call(svc,"best_available",limit=1)["players"][0]; print("before: best available =",top["name"],"id",top["id"],"| current_pick",call(svc,"draft_status")["current_pick"])
r=call(svc,"mark_taken",player_id=top["name"]); print("mark_taken(name):",r["changed"],"|",r["note"])
r=call(svc,"mark_taken",player_id=top["name"],off_board=True); print("mark_taken(name, off_board=True):",r["changed"],"|",r["note"])
after=call(svc,"best_available",limit=1)["players"][0]; ds=call(svc,"draft_status")
print("after : best available =",after["name"],"| current_pick",ds["current_pick"],"| recommend top =",call(svc,"recommend",limit=1)["recommendations"][0]["name"])
print("recent_picks:",[(p["pick_no"],p["name"],p["position"]) for p in call(svc,"recent_picks")["picks"]])
print("player_lookup(name):",[(m["name"],m["position"]) for m in call(svc,"player_lookup",name=top["name"])["matches"]])
```

Output as run:

```text
before: best available = Jahmyr Gibbs id 9221 | current_pick 1
mark_taken(name): False | 'Jahmyr Gibbs' is not on the board, so nothing was recorded. That looks like a name, and the tool takes the id: Jahmyr Gibbs (RB, DET) is id 9221.
mark_taken(name, off_board=True): True | recorded as an off-board pick (not on the board); the clock moved
after : best available = Jahmyr Gibbs | current_pick 2 | recommend top = Jahmyr Gibbs
recent_picks: [(1, 'Jahmyr Gibbs', '?')]
player_lookup(name): [('Jahmyr Gibbs', 'RB')]
```

## 4. `recommend`, `my_roster` and `draft_status.unfilled_starting_slots` present an unknown roster as an empty one when the seat is unresolved

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:815-826 (`my_roster`), :686-692 (`basis`), :561 (`forced = slack is not None and slack <= 0`: a `None` slack falls into the "more picks than empty slots" branch); state.py:743-755 (`_my_entries` returns [] with no seat)
- **Input:** BoyFun, 40 picks made, seat unresolved (no `--slot`, no `draft_order` yet), against the same 40 picks with seat 4.
- **What happens:** With the seat unresolved `my_roster` returns 0 of 12 slots filled and `unfilled` of 12, `recommend.unfilled_starting_slots` lists all 12, every row says "fills an unfilled starting slot", and `basis` says "there are still more picks than empty slots, so roster need neither filters nor reorders" although `my_picks_remaining` and `slack_picks` are null (nobody can know). Only `draft_status` shows `my_slot: null, my_slot_source: unresolved`.
- **What should happen:** Unknown is reported as unknown: `my_roster` and the `basis` say the seat is not resolved and nothing about "my" roster can be stated.
- **Written source:** docs/STATE.md:243 "Never invent a draft slot. Unresolved is an explicit state"; mcp.py `_slim` comments on null survival for the unresolved seat; The Call already prints SEAT UNRESOLVED (tests/test_mcp_answers.py `test_an_unresolved_seat_keeps_its_own_text`).
- **Who notices, and when:** Eric or Claude in a hand-mirrored draft started without `--slot` (or before Sleeper publishes `draft_order`): "your roster is empty" and "you have plenty of picks" are read as facts.
- **Smallest fix:** In `my_roster` add `seat_resolved: false` and a message when `session.slot` is None; make `basis` say "my seat is not resolved, so how many picks I hold is unknown" when `slack_picks` is None.

Reproduction (`/tmp/r20898/final/r4.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
# Same 40 picks, once with the seat resolved (seat 4) and once unresolved (the seat is not known: no --slot, feed has not given draft_order)
for label,slot in (("seat 4 resolved",4),("seat UNRESOLVED",None)):
    svc=mk("sleeper_boyfun",slot); play(svc,40)
    ro=call(svc,"my_roster"); ds=call(svc,"draft_status"); rc=call(svc,"recommend",limit=2)
    print("==",label)
    print(" draft_status:",{k:ds[k] for k in ("current_pick","my_slot","my_slot_source","my_picks_remaining","slack_picks")})
    print(" my_roster keys:",sorted(ro)," filled:",sum(s["filled"] for s in ro["slots"]),"of",sum(s["total"] for s in ro["slots"]),"| starters_complete:",ro["starters_complete"],"| unfilled:",len(ro["unfilled"]))
    print(" recommend.basis[:95]:",rc["basis"][:95])
    print(" first rec reason:",rc["recommendations"][0]["reason"][:100])
```

Output as run:

```text
== seat 4 resolved
 draft_status: {'current_pick': 41, 'my_slot': 4, 'my_slot_source': 'override', 'my_picks_remaining': 16, 'slack_picks': 8}
 my_roster keys: ['slots', 'starters_complete', 'sync', 'unfilled']  filled: 4 of 12 | starters_complete: False | unfilled: 8
 recommend.basis[:95]: there are still more picks than empty slots, so roster need neither filters nor reorders; grab-
 first rec reason: VORP #37 (consensus #73); fills an unfilled starting slot; 37% to last the 3 rival picks before my n
== seat UNRESOLVED
 draft_status: {'current_pick': 41, 'my_slot': None, 'my_slot_source': 'unresolved', 'my_picks_remaining': None, 'slack_picks': None}
 my_roster keys: ['slots', 'starters_complete', 'sync', 'unfilled']  filled: 0 of 12 | starters_complete: False | unfilled: 12
 recommend.basis[:95]: there are still more picks than empty slots, so roster need neither filters nor reorders; grab-
 first rec reason: VORP #28 (consensus #25); fills an unfilled starting slot
```

## 5. `recommend`/`best_available`/`compare`/`player_lookup` all omit the page's data-age and degraded-usage warnings: a board built from 30-day-old inputs, or with usage context missing, looks the same as a fresh one

- **Severity:** wrong report
- **File and line:** src/audible/server/state.py:477-504 (`_data_vintage`), :625 (`"data"` in `/api/state`), :732 (`usage_degraded`); neither the key `"data"` nor `usage_degraded` appears anywhere in src/audible/server/mcp.py
- **Input:** BoyFun, 12 picks. The Sleeper player list in the cache folder is 30 days old (file mtime), and the usage table failed to load two sources (`missing_sources`).
- **What happens:** `GET /api/state` says `data.stale: true`, `oldest_days: 30.0`, `oldest_input: Sleeper player list`, and `usage_degraded: ['snap counts', 'depth charts']`. None of `draft_status`, `best_available`, `recommend`, `player_lookup`, `compare` mentions either; the rows' `target_share_pct`, `snap_share_pct`, `depth_slot` and `route_participation_pct` are all `null` with no sign that the whole table is missing and not just one player.
- **What should happen:** The tools say, once, that the board's inputs are older than `STALE_AFTER_DAYS` and that the usage context is degraded, as the page does.
- **Written source:** state.py:433-434: "Anything older than this is called out ... Eric should know before he trusts it"; state.py:621-625 ("on draft night a board built from a three-week-old cache is a different thing to trust"); mcp.py:3-6, 15-17 (the tool surface is meant to give the same answer as the page).
- **Who notices, and when:** Eric asking Claude on draft night after a cache refresh failed; he is not looking at the page's small "board data: N days old" line (static/index.html:1710-1715), and Claude has nothing to say about it.
- **Smallest fix:** Add a `data` block (`stale`, `oldest_days`, `oldest_input`) and `usage_degraded` to `_sync()` and put a sentence in `warning` when `stale` is true.

Reproduction (`/tmp/r20898/final/r2.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
import os, tempfile
import audible.adapters.cache as cachemod
from audible.draft.usage import UsageTable
tmp=Path(tempfile.mkdtemp(prefix="cache")); cachemod.DEFAULT_CACHE_DIR=tmp      # a cache folder whose one input file is 30 days old
f=tmp/"sleeper_players_nfl.json"; f.write_text("{}"); old=time.time()-30*86400; os.utime(f,(old,old))
svc=mk("sleeper_boyfun",4); play(svc,12)
svc.usage=UsageTable({}, {}, ("snap counts","depth charts"))                    # usage context failed to load for two sources
S=build_state(svc)
print("/api/state data        :",S["data"]); print("/api/state usage_degraded:",S["usage_degraded"])
for t,kw in [("draft_status",{}),("best_available",{"limit":1}),("recommend",{"limit":1}),("player_lookup",{"name":"Derrick Henry"}),("compare",{"names":["Derrick Henry","Saquon Barkley"]})]:
    r=call(svc,t,**kw); txt=json.dumps(r).lower()
    print(f"{t:14} top-level keys={sorted(r)}  mentions data age/degraded: {any(w in txt for w in ('days','oldest','vintage','degraded','stale input'))}")
p=call(svc,"best_available",limit=1)["players"][0]
print("row usage fields:",{k:p[k] for k in ("name","target_share_pct","air_yards_share_pct","route_participation_pct","snap_share_pct","depth_slot")})
```

Output as run:

```text
/api/state data        : {'sources': 1, 'oldest_age_s': 2592000.2, 'oldest_days': 30.0, 'stale': True, 'oldest_input': 'Sleeper player list'}
/api/state usage_degraded: ['snap counts', 'depth charts']
draft_status   top-level keys=['current_pick', 'draft_complete', 'draft_started', 'i_am_on_the_clock', 'my_next_pick', 'my_picks_remaining', 'my_slot', 'my_slot_source', 'on_the_clock_slot', 'picks_until_mine', 'rival_picks_before_my_next', 'round', 'slack_picks', 'sync', 'unfilled_starting_slots']  mentions data age/degraded: False
best_available top-level keys=['available_matching', 'note', 'of_which_priced_by_market', 'players', 'returned', 'sync']  mentions data age/degraded: False
recommend      top-level keys=['basis', 'my_picks_remaining', 'picks_until_mine', 'recommendations', 'rival_picks_before_my_next', 'run', 'slack_picks', 'starters_complete', 'sync', 'the_call', 'unfilled_starting_slots']  mentions data age/degraded: False
player_lookup  top-level keys=['already_drafted', 'found', 'matches', 'sync']  mentions data age/degraded: False
compare        top-level keys=['axes', 'chosen_among', 'drafted', 'not_available', 'notes', 'players', 'sync']  mentions data age/degraded: False
row usage fields: {'name': 'Derrick Henry', 'target_share_pct': None, 'air_yards_share_pct': None, 'route_participation_pct': None, 'snap_share_pct': None, 'depth_slot': None}
```

## 6. `undo_taken(player_id=<an earlier mark>)` silently re-seats every later hand pick: a rival's player lands on my roster, and the answer only says "<id> is available again"

- **Severity:** wrong report
- **File and line:** src/audible/draft/service.py:886-915 (`_renumber_manual` renumbers every hand pick contiguously after each undo) and :1015-1030 (`undo_taken`); src/audible/server/mcp.py:888-906 (the note names the id, not the player, and nothing about the others)
- **Input:** BoyFun seat 4, 3 synced picks. Marks for picks 4 (mine), 5, 6; then `undo_taken` of the id marked first.
- **What happens:** Before: my roster is [Ja'Marr Chase]. After the undo: `my roster=['Puka Nacua']`, `recent_picks` shows Puka Nacua as pick 4, `mine: true`, slot 4. Nobody picked Puka Nacua for my seat; he was marked as pick 5 (seat 5). The answer reads `7564 is available again` (an id) and says nothing about the re-seating,.
- **What should happen:** The note says that later hand picks moved up and which seat each is now attributed to, or `undo_taken(id)` refuses an id that is not the latest mark.
- **Written source:** service.py:1015 docstring "Reverse a manual pick and roll the clock back. With no id, the most recent one"; mcp.py `undo_taken` docstring "Reverse a `mark_taken`"; mcp.py `my_roster` "My team so far".
- **Who notices, and when:** Eric correcting a mis-mark made a few picks ago while mirroring by hand; `my_roster` and the next `recommend` then reason about a player who is not his.
- **Smallest fix:** Say in the note which later picks moved (and the seat each now has), name the player instead of the id, or only allow undoing the latest mark by id.

Reproduction (`/tmp/r20898/final/r6.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
svc=mk("sleeper_boyfun",4); o=order_by_adp(svc)
svc.session.picks=[Pick(pick_no=n,round=1,draft_slot=n,player_id=o[n-1].player_id) for n in (1,2,3)]; svc._invalidate()
nm={e.player_id:e.name for e in o}
ids=[o[i].player_id for i in (3,4,5)]          # three marks: picks 4 (my seat), 5, 6
for i in ids: call(svc,"mark_taken",player_id=i)
def show(tag):
    ro=call(svc,"my_roster"); rp=call(svc,"recent_picks",limit=3)["picks"]
    print(f"{tag:34} my roster={[p['name'] for s in ro['slots'] for p in s['players']]} | recent={[(p['pick_no'],p['name'],p['slot'],p['mine']) for p in rp]}")
show("after marking picks 4,5,6")
r=call(svc,"undo_taken",player_id=ids[0]); print("undo_taken(id of pick 4):",r["undone"],"|",r["note"])
show("after undoing the pick-4 mark")
```

Output as run:

```text
after marking picks 4,5,6          my roster=["Ja'Marr Chase"] | recent=[(6, 'Jaxon Smith-Njigba', 6, False), (5, 'Puka Nacua', 5, False), (4, "Ja'Marr Chase", 4, True)]
undo_taken(id of pick 4): 7564 | 7564 is available again
after undoing the pick-4 mark      my roster=['Puka Nacua'] | recent=[(5, 'Jaxon Smith-Njigba', 5, False), (4, 'Puka Nacua', 4, True), (3, 'Josh Allen', 3, False)]
```

## 7. The word "value" means two things in one row, and the one the order uses (VORP in points) is not published: `value` is a rank gap while `reason` and `effective_score` use VORP

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:359-363 (`_slim` docstring: "only points and value say by how much") and :406 (`"value": player.get("value")`), :614-623 (the `reason` text: "costs N points off his value", "counts 0.17 of his value"); src/audible/draft/board.py:91 and :363-383 (`value` = ADP rank minus our value rank)
- **Input:** Davis Drive, seat 8, 116 picks made. The recommend row for Mark Andrews, against the board entry.
- **What happens:** Row: `value: 39`, `marginal_start_factor: 0.1719`, `effective_score: 2.339`, reason "depth discount: counts 0.17 of his value". 39 x 0.17 = 6.70; the row's own `effective_score` is 2.339 because it is `max(0, vorp) x factor - penalty` with `vorp` = 13.60 points, a figure no tool returns (the only row field with VORP in it is the rank, `vorp_rank`). `value: 39` is `adp_rank 122 - value rank 83`: places, not points. A model reading the row cannot reproduce the order from its own numbers and may call 39 "points of value".
- **What should happen:** `value` is named and described as the rank gap (for example `market_gap_ranks`), and the points figure the order uses (`vorp`) is published beside `effective_score`, so "his value" in `reason` can be read off the row.
- **Written source:** mcp.py:359-363 (ranks say what order, "points and value say by how much"); mcp.py:614-623 reason text; board.py:91 comment on `value`.
- **Who notices, and when:** Claude explaining a recommendation to Eric; the numbers it quotes do not multiply out, and a rank gap is presented as a size.
- **Smallest fix:** Publish `vorp` (points) on every row and rename or document `value` as a rank gap; word `reason` in terms of `vorp`.

Reproduction (`/tmp/r20898/final/r3.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
svc=mk("espn_davis_drive",8); draft_with_roster(svc,116)       # 116 picks made, my seat has its starters, 3 picks to my next
by={e.player_id:e for e in svc.board.entries}
r=call(svc,"recommend",limit=6)
row=next(p for p in r["recommendations"] if p["name"]=="Mark Andrews"); e=by[row["id"]]
print("tool row   :",{k:row[k] for k in ("name","value","points","vorp_rank","marginal_start_factor","bye_conflict_penalty","effective_score")})
print("tool reason:",row["reason"])
print("board entry: vorp=%.2f  vorp_rank=%d  adp_rank=%d  value=%d" % (e.vorp,e.vorp_rank,e.adp_rank,e.value))
print("max(0,vorp) * factor - penalty =", round(max(0,e.vorp)*row["marginal_start_factor"]-row["bye_conflict_penalty"],3), "(== effective_score)")
print("value * factor                 =", round(row["value"]*row["marginal_start_factor"],3), "(what the reason's 'counts 0.17 of his value' gives if 'value' is the field)")
print("fields of the row that hold VORP in points:", [k for k in row if "vorp" in k])
```

Output as run:

```text
tool row   : {'name': 'Mark Andrews', 'value': 39, 'points': 132.5, 'vorp_rank': 83, 'marginal_start_factor': 0.1719, 'bye_conflict_penalty': 0.0, 'effective_score': 2.339}
tool reason: VORP #83 (consensus #122); bench depth -- fills no starting slot; 83% to last the 3 rival picks before my next; our opportunity model disagrees sharply with consensus here; depth discount: counts 0.17 of his value because I already hold more TE than I can start; ordered by effective score 2.34
board entry: vorp=13.60  vorp_rank=83  adp_rank=122  value=39
max(0,vorp) * factor - penalty = 2.338 (== effective_score)
value * factor                 = 6.704 (what the reason's 'counts 0.17 of his value' gives if 'value' is the field)
fields of the row that hold VORP in points: ['vorp_rank']
```

## 8. `recommend.basis` says only players who fill an open slot are considered, and returns players who fill none, when nobody left fills the slot

- **Severity:** wrong report (reachable on the pinned BoyFun board, which has no D/ST rows; unlikely on a real draft board)
- **File and line:** src/audible/draft/urgency.py:284-296 (`candidate_pool` falls back to every row when no row fills a need); src/audible/server/mcp.py:686-692 (`basis` keyed on `forced` alone)
- **Input:** BoyFun seat 4, 188 picks made, my last pick 197, `slack_picks` 0, one open slot (DEF).
- **What happens:** `basis` = "every remaining pick is committed to an unfilled starting slot, so only players who fill one are considered", and all five rows have `fills_a_need: false` (an LB, a TE, a DB, a QB, an RB). The pinned board has 0 DEF rows although `DEF` is in the config's starting slots.
- **What should happen:** `basis` says that nobody left fills the open slot and that the whole board was used.
- **Written source:** mcp.py:686-688 (the `basis` text itself); mcp.py:548-558 comment on the forced branch.
- **Who notices, and when:** Whoever asks on the last picks of a draft where the last K or D/ST has gone (or on the pinned BoyFun board, in QA).
- **Smallest fix:** Have `candidate_pool` return whether it fell back, and change `basis` when it did.
- **Note:** Observation, not counted: the pinned `qa-board-sleeper_boyfun.json` has 0 `DEF` entries while `leagues/sleeper_boyfun.toml:22` has a DEF slot (re-verified live 2026-09-05 per its comment). The pin may predate the DEF slot; I could not rebuild it offline to say.

Reproduction (`/tmp/r20898/final/r7.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
svc=mk("sleeper_boyfun",4); draft_with_roster(svc,188)    # cur 189; my last pick is 197; one empty starting slot (DEF)
r=call(svc,"recommend",limit=5)
print("DEF rows on this pinned board:",sum(1 for e in svc.board.entries if e.position=="DEF"),"| DEF in config.starting_slots:","DEF" in svc.config.starting_slots)
print("slack_picks",r["slack_picks"],"unfilled",r["unfilled_starting_slots"])
print("basis:",r["basis"][:150])
print("rows :",[(p["name"],p["position"],p["fills_a_need"]) for p in r["recommendations"]])
```

Output as run:

```text
DEF rows on this pinned board: 0 | DEF in config.starting_slots: True
slack_picks 0 unfilled ['DEF']
basis: every remaining pick is committed to an unfilled starting slot, so only players who fill one are considered; grab-now players (the market says they wi
rows : [('Devin Lloyd', 'LB', False), ('Dalton Schultz', 'TE', False), ('Kam Curl', 'DB', False), ('Geno Smith', 'QB', False), ('Tyrone Tracy', 'RB', False)]
```

## 9. A team code typed for a D/ST is searched inside player names across word boundaries, so `TB` reports "a player of this name was also DRAFTED: Amon-Ra St. Brown"

- **Severity:** wrong report
- **File and line:** src/audible/server/mcp.py:146,158-160 (`q_tight in tight`: the typed text with spaces removed is searched in every name with spaces removed) and :744-749 (the note); the matcher's own docstring :113-120 says a code "is never looked for inside a name"
- **Input:** Davis Drive, 30 picks made (Amon-Ra St. Brown went at pick 8). `player_lookup("TB")`, `player_lookup("SF")`, and `compare(["TB", "Dak Prescott"])`.
- **What happens:** `TB` finds the TB defence first (correct) but also lists `St. Brown` as "a player of this name" drafted at pick 8 (`amonrastbrown` contains `tb`), and the `note` says so; `compare` puts him in `also_drafted` for `TB`. `SF` lists `Thomas Fidone` (`thomasfidone`) among the matches. A two-letter code has no business matching across the end of one word and the start of the next.
- **What should happen:** A typed code (or any typed word that is a team code) finds the defence only; the "also drafted" note lists real namesakes only.
- **Written source:** mcp.py:113-120 (`_team_codes` docstring: `NO` and `DEN` are parts of `Nolan` and `Denzel`, "so they are never looked for inside a name"); mcp.py:139-141 (the tight comparison is for `Cee Dee` against `CeeDee`).
- **Who notices, and when:** Claude passing a D/ST code after a long draft: it is told that a drafted player of that name exists.
- **Smallest fix:** When `_team_codes(typed)` is non-empty, skip the tight/partial name matching for that query (or require the tight match to start and end on word boundaries).

Reproduction (`/tmp/r20898/final/r8.py`, run from `/work` with `.venv/bin/python`; it starts with `from hf import *`, the harness in the appendix):

```python
from hf import *
svc=mk("espn_davis_drive",8); play(svc,30)
for q in ("TB","SF"):
    r=call(svc,"player_lookup",name=q)
    print(f"player_lookup({q!r}): matches={[(m['name'],m['position']) for m in r['matches']][:4]}")
    print("    already_drafted:",[(d["name"],d["position"],d["pick_no"]) for d in r["already_drafted"]]); print("    note:",r.get("note"))
r=call(svc,"compare",names=["TB","Dak Prescott"])
print("compare(['TB','Dak Prescott']) chosen_among:",[(c["asked"],c["chosen"]["name"],[(d["name"],d["pick_no"]) for d in c["also_drafted"]]) for c in r["chosen_among"]])
```

Output as run:

```text
player_lookup('TB'): matches=[('TB', 'DEF'), ('Pat Bryant', 'WR'), ('Nick Westbrook-Ikhine', 'WR'), ('Vincent Blanchard', 'K')]
    already_drafted: [('Amon-Ra St. Brown', 'WR', 8)]
    note: A player of this name was also DRAFTED: Amon-Ra St. Brown (WR) at pick 8. The matches above are the ones still available.
player_lookup('SF'): matches=[('SF', 'DEF'), ('Chris Freeman', 'K'), ('John Lunsford', 'K'), ('Thomas Fidone', 'TE')]
    already_drafted: []
    note: None
compare(['TB','Dak Prescott']) chosen_among: [('TB', 'TB', [('Amon-Ra St. Brown', 8)])]
```

---

## Checked, holds

One line each; every item was run here. Scripts for these are under `/tmp/r20898/` (`s*.py`, not committed).

**Situation 1: `best_available` and `recommend` (both leagues, every position, flex and superflex).**
- `best_available`: BoyFun seats 1, 4, 10 and Davis Drive seats 1, 8, at the first pick, the middle (100 / 64 picks), the last rounds (188 / 116 picks), a full starting roster (80 / 64 picks, my seat taking the best-ADP player who fills an open slot) and after the last pick; every board position, every flex slot (`FLEX`, `SUPER_FLEX`, `IDP_FLEX`), and the spellings `SUPERFLEX`, `flex`, `D/ST`, `dst`, `pk`: ids and order, `available_matching`, `of_which_priced_by_market`, and `points`, `value`, `adp`, `vorp_rank`, `consensus_rank`, `position`, `team` of every returned row equal the board's own: 0 differences over 25 (league, seat, stage) cases.
- `recommend` at the same 25 cases: `picks_until_mine`, `rival_picks_before_my_next`, `my_picks_remaining`, `slack_picks`, the set of `grab_now` rows (top-N of the ADP queue of who is left, N = rival picks), `survives_by` (= ADP minus my next pick) and `survival_pct` (my own logistic, slope 1 + 0.3 x rivals) all equal my own numbers: 0 differences. After my last pick and at the end it returns no recommendations and `NO_PICK_LEFT`; at my last pick `the_call` says so.
- `recommend` puts a second D/ST first when the market says it goes (grab-now key leads): the row says so ("depth discount: counts 0.05 of his value", `fills_a_need: false`); documented ordering (`_ORDER_BASIS`), not reported.
- Wheel picks (seat 10 at picks 10-11, seat 1 at 20-21): rivals, horizon and `survives_by` agree with the snake.

**Situation 2: `player_lookup` and `compare`.** Accents: no board name carries an accent; `’` and `'` and `Ja'Marr` / `JaMarr` / `Jamarr` all find him (drafted or available, correctly reported). Suffixes: `Kenneth Walker III`, `C.J. Stroud Jr`, `Tommy Armstrong` / `Jr.` both ways. Initials and hyphens: `AJ Brown`, `a.j. brown`, `TJ`, `CJ`, `Amon Ra St Brown`, `amonra stbrown`. Nicknames: `Pat Mahomes`, `Cameron Ward`, `Chigoziem Okonkwo`, `Gabriel Davis`, `Hollywood Brown` answer "matched nobody ... check the spelling" (honest, not "may be drafted"); `Deebo`, `Mahomes`, `Dak` find him. Two players of one name: `Chris Jones` (DL, DB), `Byron Young` (LB, DL): both listed, `chosen_among` names the other, and `Lamar Jackson` / `Justin Jefferson` (QB or WR drafted, scrub available) report the drafted star in `already_drafted` / `also_drafted`. Team names: city, nickname, `city nickname`, `D/ST`, `defence`, codes, `Los Angeles` (LAR and LAC), `New York`; the DEF row comes first. Typing errors: `Jahmyr Gibs`, `Bijan Robinsn` answer "matched nobody". A drafted player: `found: false`, pick number and slot right at 10 pick numbers on both leagues (checked against the snake). A player off the board (a made-up name marked with `off_board=True` at pick 11): `player_lookup` finds him among the picks (pick 11, seat 6) and `compare` lists him under `drafted`; a name on no board and no pick says "matched nobody". Empty, blanks, `.`, `'`, `Æ`: "nothing was typed" for lookup and the empty-name message for compare (a letter with no ASCII form folds to nothing; no board name has one). Very long text: 90,000 characters, 0.19 s, "matched nobody". `compare` with 1 or 6 names refused by the schema; a name twice returns the player once with a note.

**Situation 3: next pick, picks until then, survival.** `draft_status` for BoyFun seats 1, 5, 10 and Davis Drive seats 1, 4, 8 at every pick count from 0 to the end (990 states): `current_pick`, `round`, `on_the_clock_slot`, `my_next_pick`, `picks_until_mine`, `i_am_on_the_clock`, `rival_picks_before_my_next`, `my_picks_remaining`, `draft_complete` equal my own snake arithmetic: 0 differences. After the draft: no next pick, no rivals, `draft_complete: true`.

**Situation 4: `my_roster` and `recent_picks`.** 60 hand marks by the tool on BoyFun seat 10 and Davis Drive seat 1: the roster holds exactly the players at my snake picks, `mine` flags are exactly my pick numbers, newest first, 30 rows for `limit=30`. A synced pick the feed corrects (pick 3 replaced): the new player is drafted, the old one available again in `best_available` and `player_lookup`. A hand pick the feed passes (pick 4 filled by another player): my seat's roster follows the feed and the hand pick moves to pick 5 (the documented `_reconcile_manual` rule). The undo of a non-latest mark is finding 6. `recent_picks`, `position_counts_last_10`, `runs`, `tier_cliffs` equal the page's own.

**Situation 5: `mark_taken` and `undo_taken`.** A wrong id (`zzz`, empty): refused, nothing recorded. The same id twice: "already marked by hand at pick N". A player already drafted by sync: "already drafted at pick N by sync". A name: refused with the id. An id with blanks around it is stripped by `mark_taken`. `undo_taken` with nothing marked: "nothing to undo"; with an id not marked, a synced id and an id undone twice: "was not marked by hand", with the list of what is. Two calls at the same moment (6 threads): 12 different ids all recorded with pick numbers 1-12 and no gap; the same id 6 times: one `changed: true`, five "already marked"; 12 mark-then-undo pairs: no pick left and the state file agrees. (Finding 3 and finding 2 are the exceptions.)

**Situation 6: feed late, failing, not started, no board, restart.** All nine tools carry the same `sync` block, and agree with `GET /api/state` on `status` and age, in: never synced with no error (`NEVER SYNCED (starting)`), never synced after 7 failures (`NEVER SYNCED (failing)`), last poll 15 s ago (`stale`), 45 s ago with 9 failures (`failing`). No board yet and a failed board: the seven read tools return `board_ready: false` and the build message, and `mark_taken` / `undo_taken` do not (finding 2; output in the appendix). A draft not started (`pre_draft`, 0 picks, seat 4): `draft_started: false`, `current_pick: 1`, `live`. A restart: the saved state restores the picks, the hand picks and the seat; the tools then say `NEVER SYNCED (starting)` until the first poll. The silent feed is finding 1, the stale inputs finding 5.

**Situation 7: numbers and units.** For 200 rows over BoyFun seat 4 (57 and 0 picks) and Davis Drive seats 8 (50) and 3 (90 picks), from `best_available`, `recommend`, `player_lookup`, `compare`: `consensus_rank`, `vorp_rank`, `opportunity_rank` (= `opp_rank`), `points`, `value`, `adp`, `platform_rank`, `fills_a_need`, `grab_now`, flags, the four usage shares, `depth_slot`, `bye_week`, `effective_score`, `marginal_start_factor`, `bye_conflict_penalty` and `survival_pct` equal `GET /api/state`'s row for the same id: 0 differences. `the_call` from `recommend` equals the page's `the_call`; `run`, `picks_until_mine`, the clock fields, the roster, the feed, the runs and the cliffs are equal. The one thing that does not read across is the word "value" (finding 7). A row outside the served slice carries null for the three scoring numbers, as documented (`_full_rows`).

**Situation 8: the bearer token** (a made-up token, `create_app(..., mcp_token=...)` over `fastapi.testclient`, the real `/mcp/` route, JSON-RPC `initialize` then `tools/call mark_taken`). No token: 401. A wrong token: 401. The right token with no scheme, with `Token`, with trailing blank: 401. `X-API-Key`, `X-Auth-Token`, `Proxy-Authorization: Bearer <right token>`: 401. The token in the query string on GET and on POST: 401. No attempt other than a correct `Authorization: Bearer <token>` (also with lower-case `bearer`) wrote a pick. The page's own routes (`GET /api/state`, `POST /api/taken`, `/healthz`) answer without any token by design (`serve()` comment, app.py:229-232: the edge proxy gates the public route).

**Known or by design, seen and not counted.** `round` after the draft shows R+1 (cosmetic). `my_roster` lists starting slots only; the bench is not in it (its docstring says "every starting slot"). `undo_taken` does not strip blanks around an id though `mark_taken` does (no caller adds them). The empty-name `compare` early return has no `drafted` key. `recommend` can put a player with no starting value first because `grab_now` leads the order (documented in mcp.py:578-582). The Green Hope pinned board (`qa-board-espn_green_hope.json`, a third league) was not used: the job names the two leagues.

## Not reached

Nothing from the list of eight situations was left out. Not done: no live feed, ESPN or Sleeper adapter (the brief says no network), no browser, so the page's rendering of `picks_stale` was not driven (its JSON was; static/index.html:1751-1765 reads `picks_silent_s` and the limit); up to 4 test workers were allowed and one process was used.

---

## Appendix: harness (`/tmp/r20898/final/hf.py`, as run)

`mk()` resets the module caches in `audible.server.state` (as `sim/seat.py` does), builds a `CockpitService` over a pinned board and its usage table, sets the seat as an override (`slot=None` means unresolved) and `last_success = now`. `call()` is a real FastMCP in-memory `Client` over `build_mcp(service)`.

```python
import sys, time, json, asyncio, tempfile, dataclasses
sys.path.insert(0, "/work/scripts"); sys.path.insert(0, "/work/src"); sys.path.insert(0, "/work/tests")
from pathlib import Path
from audible.config import load_league
from audible.draft.service import CockpitService
from audible.draft.live import Pick, snake_pick_numbers, my_slot_on_clock
from audible.server import state as st
from audible.server.mcp import build_mcp
from audible.server.state import build_state
from qa_board_fixture import load_board, load_usage_table
from fastmcp import Client

BYES = {"ARI":9,"ATL":5,"BAL":7,"BUF":7,"CAR":11,"CHI":5,"CIN":10,"CLE":9,"DAL":10,"DEN":12,"DET":8,"GB":5,"HOU":6,"IND":11,"JAX":8,"KC":10,"LV":8,"LAC":12,"LAR":8,"MIA":12,"MIN":6,"NE":14,"NO":11,"NYG":14,"NYJ":9,"PHI":9,"PIT":5,"SF":14,"SEA":8,"TB":9,"TEN":10,"WAS":12}
def mk(league, slot=None, status="drafting", usage=True):
    st._gap_cache = {}; st._rank_cache = {}; st._bye_cache = dict(BYES)
    cfg = load_league(Path("/work/leagues")/f"{league}.toml")
    svc = CockpitService(cfg, state_dir=Path(tempfile.mkdtemp(prefix="aud")), slot_override=slot)
    svc.board = load_board(league)
    if usage: svc.usage = load_usage_table(league)
    svc.session.draft_id="d1"; svc.session.draft_status=status
    svc.session.slot = slot; svc.session.slot_source = "override" if slot else "unresolved"
    svc.health.last_success = time.time()
    return svc
def order_by_adp(svc):
    return sorted(svc.board.entries, key=lambda e: (e.adp is None, e.adp or 0, e.vorp_rank))
def play(svc, n, ents=None):
    T, R = svc.config.num_teams, svc.session.rounds
    ents = ents or order_by_adp(svc)[:n]
    svc.session.picks = [Pick(pick_no=i+1, round=i//T+1, draft_slot=my_slot_on_clock(i+1, T, R), player_id=e.player_id) for i, e in enumerate(ents[:n])]
    svc._invalidate()
def call(svc, tool, token=None, **kw):
    async def go():
        async with Client(build_mcp(svc)) as c:
            r = await c.call_tool(tool, kw)
        d = getattr(r,"data",None)
        return d if isinstance(d,dict) else json.loads(r.content[0].text)
    return asyncio.run(go())
import logging; logging.disable(logging.CRITICAL)
from audible.draft.live import unfilled_slots
def draft_with_roster(svc, n):
    """ADP-order snake draft of n picks; my seat takes the best-ADP player who fills an open starting slot until its starters are full."""
    T, R, slot = svc.config.num_teams, svc.session.rounds, svc.session.slot
    pool = order_by_adp(svc); taken=set(); picks=[]; mine=[]
    for i in range(n):
        pn=i+1; s=my_slot_on_clock(pn,T,R); choice=None
        if s==slot:
            un=unfilled_slots(mine, svc.config); need={p for sl in un for p in svc.config.slot_eligibility[sl]}
            choice=next((e for e in pool if e.player_id not in taken and (e.eligible_positions & need) and e.adp is not None), None)
        if choice is None: choice=next(e for e in pool if e.player_id not in taken)
        taken.add(choice.player_id); picks.append(Pick(pick_no=pn,round=i//T+1,draft_slot=s,player_id=choice.player_id))
        if s==slot: mine.append(choice)
    svc.session.picks=picks; svc._invalidate()
```

### Appendix: the no-board sweep (situation 6; `/tmp/r20898/final/r9.py`)

```python
from hf import *
for label,err in (("board still building",None),("board build failed","RuntimeError: nflverse 404")):
    svc=mk("sleeper_boyfun",4); svc.board=None; svc.board_error=err; svc.health.last_success=None
    print("==",label)
    for t,kw in [("draft_status",{}),("best_available",{}),("recommend",{}),("my_roster",{}),("recent_picks",{}),("player_lookup",{"name":"Mahomes"}),("compare",{"names":["Mahomes","Hurts"]}),("mark_taken",{"player_id":"zzz"}),("undo_taken",{})]:
        r=call(svc,t,**kw)
        print(f" {t:14} board_ready={r.get('board_ready','<absent>')!s:8} sync={r['sync']['status']}/{(r['sync']['warning'] or '')[:12]!r} msg={(r.get('message') or r.get('note') or '')[:70]!r}")
svc=mk("sleeper_boyfun",4); svc.session.draft_status="pre_draft"; svc.health.last_success=time.time()
print("== feed not started (pre_draft, 0 picks, seat 4)")
for t in ("draft_status","recommend"):
    r=call(svc,t); print(f" {t:14}", {k:r[k] for k in r if k in ("current_pick","draft_started","picks_until_mine","draft_complete")}, r["sync"]["status"], r["sync"]["warning"])
```

Output as run:

```text
== board still building
 draft_status   board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 best_available board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 recommend      board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 my_roster      board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 recent_picks   board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 player_lookup  board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 compare        board_ready=False    sync=starting/'NEVER SYNCED' msg='Building the draft board from Sleeper and nflverse. This runs once at '
 mark_taken     board_ready=<absent> sync=starting/'NEVER SYNCED' msg='marked unavailable locally'
 undo_taken     board_ready=<absent> sync=starting/'NEVER SYNCED' msg='zzz is available again'
== board build failed
 draft_status   board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 best_available board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 recommend      board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 my_roster      board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 recent_picks   board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 player_lookup  board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 compare        board_ready=False    sync=starting/'NEVER SYNCED' msg='Board build failed - RuntimeError: nflverse 404. Fix the cause and res'
 mark_taken     board_ready=<absent> sync=starting/'NEVER SYNCED' msg='marked unavailable locally'
 undo_taken     board_ready=<absent> sync=starting/'NEVER SYNCED' msg='zzz is available again'
== feed not started (pre_draft, 0 picks, seat 4)
 draft_status   {'current_pick': 1, 'picks_until_mine': 3, 'draft_complete': False, 'draft_started': False} live None
 recommend      {'picks_until_mine': 3} live None
```

### Appendix: a player off the board (situation 2; `/tmp/r20898/final/r11.py`)

```python
from hf import *
svc=mk("espn_davis_drive",8); play(svc,10)
print(call(svc,"mark_taken",player_id="Rookie Nobody",off_board=True)["note"])
r=call(svc,"player_lookup",name="Rookie Nobody"); print({k:r[k] for k in ("found","message")}, r["already_drafted"])
r=call(svc,"compare",names=["Rookie Nobody","Dak Prescott"]); print("compare:",r["not_available"],[(d["name"],d["pick_no"]) for d in r["drafted"]])
```

Output as run:

```text
recorded as an off-board pick (not on the board); the clock moved
{'found': False, 'message': "No available player matches 'Rookie Nobody'. He has already been drafted."} [{'id': 'Rookie Nobody', 'name': 'Rookie Nobody', 'position': '?', 'team': None, 'pick_no': 11, 'by_slot': 6}]
compare: ['Rookie Nobody'] [('Rookie Nobody', 11)]
```
