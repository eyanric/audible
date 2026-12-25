# Draft-night rehearsal: whole drafts through every fix at once (2026-12-25)

**Commit reviewed:** `0b2b2d4` (branch `lanes/q20863`, "Merge commit '32c894f…' into merged"). It holds the
seven draft-cockpit fixes merged on 2026-12-25 (`7931be3` names and answers, `95695f4` empty downloads,
`874f796` the state file, `3c6679d` the board's answers, `00707da` data age, `271a7fe` holds/seats/hand
picks, `32c894f` the board's season).
**Kind:** read-and-reproduce. Nothing under `src/`, `tests/` or `scripts/` was changed. Everything below
comes from throwaway scripts under `/tmp/r20863/` (not committed). Their code and output are in the appendix.

**Set-up (no network).** `create_app(service, warm=False)` under `fastapi.testclient.TestClient` (its
lifespan runs `service.restore()`). `service.board` and `service.usage` come from `load_board` /
`load_usage_table` in `scripts/qa_board_fixture.py`. `state._gap_cache = {}` and `state._bye_cache = {}` in
every process. The cache root points at a temporary folder, and each night has its own temporary `state_dir`.
Both configs are `model_copy(update={'league_id': 'L1'})`. Sleeper: a real `SleeperAdapter` whose `_client`
is an `httpx.Client` over a `MockTransport` serving drafts, draft, picks (with ETag/304), users and rosters
for ten made-up managers (`mgr1` is me, `--user mgr1`). ESPN: a real `EspnAdapter(swid=<a fixture team's
made-up SWID>, espn_s2='made-up-s2-cookie', transport=MockTransport)` serving `tests/fixtures/espn_draft_detail.json`
with the picks filled in, and an `EspnIdBridge({made-up espn id: board id})` covering the whole board. Both
syncs run unchanged (`SleeperSync`, `EspnSync`), with `slot_fallback=config.draft_slot` as `serve` passes it.
`time.time` is a fixed clock that the driver moves 5 s per poll. Hand actions go through `POST /api/taken`
and `POST /api/taken/undo`, the page state through `GET /api/state`, and the tools through FastMCP's
in-memory `Client` over `build_mcp(service)`, the object `create_app` mounts at `/mcp` (the path
`tests/test_mcp.py` uses).

**The driver** (`rig.py`, `nights.py`). A `Room` is the true draft: it picks from the pinned board by ADP
with seeded noise, takes rollbacks, and keeps every earlier list so a later poll can serve an older body. A
`Feed` serves the room or one of the faults. At **every poll and every hand action** the driver compares
`session.effective_picks()` and `service.view()` with the room: the pick on the clock, my seat, my next
pick, picks until me, who is taken (nobody drafted may be offered), my roster, and the state file read back
with `DraftSession.from_json` (picks, hand picks, seat). At every tenth pick, at and after my picks, and at
every poll from a fault until the cockpit agrees with the room again, it also fetches `/api/state`. That
fetch checks the served clock against the view, that no taken player is in `best_available`/`grab_now`/
`the_call`, `recent_picks[0]`, the team rosters, `next_mark` and `undo.available`, and records what the
page showed. A disagreement is filed as **behind** (the cockpit's picks are a prefix of the room's) or
**wrong** (anything else), with its length in seconds, its size in picks, and the page's status meanwhile.
Clean stretches make one pick per poll. During a fault and until it is over, polls are 5 s apart and the
room picks every 30 s.

**Seeds.** Clean nights: `100 + seat`. Single faults: `1000 + 10·i + j` (fault `i` in the order of the
table, pick `j` = early 7 / middle / late). Mixed nights: seeds `1`–`50`. Hand-mirrored night: `2001`,
`2002`. Tools: `3001`, `3002`. Hand-over: `4001`–`4011`. Overlapping faults: `6001`, `6002`, `6031`, `6041`, `6111`, `6112`, `6121`, `6122`. The three short scripts: `5101`, `5201`, `5301`. Every night
prints its seed (`"seed"` in each JSON line).

**What was played:** 175 whole or partial drafts, with 28,448 room picks, 38,176 comparisons with the
room, 15,370 `/api/state` reads and 512 MCP tool calls. No crash, no HTTP 500, no comparison of the
session with the view, the page or the file that failed (`anomalies: 0` in every night), and no seat that
differed from the room once the room had given one. Every night ended with the cockpit equal to the room
except one, the ESPN rehearsal in the hand-over (see *No written rule*, R1).

**Baseline.** `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs
tests/test_replay.py tests/test_draft_state_file.py tests/test_draft_slate_rules.py` on the untouched
tree: **`58 passed`** (last line at the end of this document). Install:
`UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim --extra nflverse`.

Severity scale: wrong action / missed action / wrong report / cosmetic.

---

## Findings, worst first

One finding. It is cosmetic.

### F1. A hand pick for a player the sync has already delivered is answered 200: the page says "Marked taken" and pushes an Undo entry for a pick that was never recorded

*Severity: cosmetic.*

- **Where.** `src/audible/server/app.py:101-112`. `api_taken` calls `service.mark_taken(ref.player_id)`
  and ignores its answer. It returns `build_state(service)` with 200 whether the pick was recorded or not.
  `CockpitService.mark_taken` (`src/audible/draft/service.py:996-1013`) returns `False` and stores nothing
  when the player is already in `taken_ids()`. On the page, `fireMark` guards only `S.complete`
  (`index.html:1284`), and `markTaken` pushes the id onto `takenStack` and says "Marked taken: X" on any
  200 (`index.html:2351-2356`).
- **Input.** Eric mirrors a pick by hand at the moment a poll brings the same pick: the third order of the
  "hand pick at the same moment as a poll" situation, where the poll lands first. The row is still on
  Eric's screen because the page refreshes after the poll. The other two orders hold (see *Checked, holds*).
- **What happens (measured, server half).** `POST /api/taken` answers 200. The hand picks are unchanged
  (`[]`) and `undo.available` is `False`. A following `POST /api/taken/undo` for the same id also answers
  200, and the player stays taken. The page half is read from the code, as in draft-sync F7: the page shows
  "Marked taken: X", puts X on top of `takenStack`, and the next Undo press posts X and shows "Undone: X"
  although nothing was undone.
- **What should happen, and the written source.** The page's own rule, stated twice for the 129th pick:
  "`mark_taken` rejects it cleanly -- returns False, stores nothing, throws nothing -- but `/api/taken`
  returns 200 with state either way, so the page flashed TAKEN and pushed an undo entry for a pick that was
  never recorded. A live-looking button that does nothing is what read as a freeze"
  (`index.html:168-172`), and "without this the page would flash a confirmation and push an undo entry for
  a pick that was never recorded" (`index.html:1281-1283`). The guard covers only a full draft. A player
  the sync already has is the same rejected mark.
- **Who notices, and when.** Eric, only if he reads the action line. An Undo pressed right after says
  "Undone: X" and changes nothing, and the press after that undoes his previous real hand pick. The board
  and the clock stay right throughout.
- **Smallest fix in words.** Have `/api/taken` say whether the pick was recorded (for example a `recorded`
  field, or the same note the `mark_taken` tool already builds with `_unchanged_note`). The page should then
  push onto `takenStack` and say "Marked taken" only when it was. Draft-sync F7 is the same fix for the undo
  route.

```python
"""Hand pick posted just after the poll that brought the same player (the third order of the race)."""
import rig
from rig import Night
from nights import open_draft, clean_to
n = Night("espn", 3, 5201, "race, poll first")
open_draft(n); clean_to(n, 20)
n.room.pick(); x = n.room.picks[-1]; n.poll("poll brings pick 21")
before = [p.player_id for p in n.cp.svc.session.manual_picks]
r = n.cp.client.post("/api/taken", json={"player_id": x})
print("POST /api/taken (already synced) ->", r.status_code, "| manual before", before, "after", [p.player_id for p in n.cp.svc.session.manual_picks],
      "| undo.available", r.json()["undo"]["available"])
u = n.cp.client.post("/api/taken/undo", json={"player_id": x})
print("POST /api/taken/undo for it ->", u.status_code, "| still taken:", x in n.cp.svc.session.taken_ids(), "| clock", u.json()["clock"]["current_pick"])
n.close()
```
```
POST /api/taken (already synced) -> 200 | manual before [] after [] | undo.available False
POST /api/taken/undo for it -> 200 | still taken: True | clock 22
```

---

## Differences the written rules allow: how long each lasted, and what the page showed

"Behind" means the cockpit showed fewer picks than the room, every one of them right. "Wrong" means it
showed picks the room no longer had, or a pick in the wrong place. Times are on the 5 s poll. During a fault
the room picks every 30 s. Each single fault was played at an early (7), a middle (Sleeper 100, ESPN 64) and
a late (Sleeper 192, ESPN 120) pick. All three gave the same times, except where the room finished the
draft inside the fault (noted).

| fault (platform) | longest time wrong | what the page showed meanwhile | rule that allows it |
|---|---|---|---|
| restart (both) | 0 s | "sync starting" with the restored picks, seat and clock until the first poll; then live | `restore()` comment: restored picks are "SHOWN AT ONCE, NOT TRUSTED" |
| restart with the network down for 2 min (both) | behind by up to 4 picks for 95 s (the outage itself); never wrong | "Feed failing" (`sync failing`) with the restored picks; `picks_stale` false (silence < 180 s) | a dead feed cannot deliver; `PICK_SILENCE_S = 180` (`service.py:74`) |
| empty list, 1 poll (both) | 0 s (held) | live | `_hold`: an empty list is held |
| empty list, 2 min (both) | behind by up to 4 picks for 95 s | `sync live`, `picks_stale` **false** throughout: nothing on the page said the feed was empty | `_hold`; `PICK_SILENCE_S` = two pick clocks, deliberately |
| empty list, 10 min (Sleeper; ESPN all-placeholder with `inProgress: true`) | behind by up to 20 picks for 575 s; never taken as a reset | live, then `picks_stale` true ("NO PICKS") from 180 s. Late in the draft, once the room finished: `draft complete` beside a clock at pick 121/193 | `_hold`: "With any other status an empty list is never accepted"; `complete` "applied as always" |
| ESPN body without `draftDetail`, 1 poll | 0 s (held) | live | `_hold` docstring |
| ESPN body without `draftDetail`, 10 min | **held 59 polls, taken as a reset on the 60th (300 s): the clock goes back to pick 1 and every drafted player is offered again** (27 / 84 / 128 picks behind at the early / middle / late start); 575 s in all; back within one poll of a whole body | `picks_stale` true from 180 s ("NO PICKS"); **from 300 s `draft pre_draft`, `sync live`, `picks_stale` false: no alarm while the board is at pick 1** | `_hold` docstring and `HOLD_RESET_POLLS = 60` (`service.py:89`), as the handoff states |
| ESPN all-placeholder **pre-draft** body (`inProgress: false`, the 2026-09-08 shape), 10 min | the same as the row above: a reset at 300 s, clock to pick 1, 575 s | the same: alarm from 180 s, silent `pre_draft` from 300 s | the same rule: the service cannot tell this body from one without `draftDetail` |
| short list (4 fewer, for 4 polls; both) | behind by 4 picks for 10 s: held 2 polls, taken on the third (clock back 4) | live | `_hold`: "the third poll in a row that brings the same short list or one that extends it" |
| commissioner rollback of 1 (both) | 0 s (taken at once) | live | `_hold`: "Shorter by one is a commissioner's undo … taken at once" |
| commissioner rollback of 5 (both) | wrong for 10 s: the 5 undone picks still shown (clock 5 ahead) for 2 polls, then taken | live | `_hold`, third poll |
| pause, 2 min (both) | 0 s | Sleeper: `draft paused` from the next metadata poll, `picks_stale` false. ESPN: nothing (2 min < 180 s; a longer ESPN pause raises NO PICKS) | `PAUSED_STATUS` comment (ESPN has no pause; a known false alarm) |
| older body one pick behind (both) | behind by 1 for 5 s: taken at once as a one-pick undo, the last pick back on the board for one poll | live | `_hold`: shorter by one is taken at once |
| older body three picks behind (both) | 0 s (held one poll) | live | `_hold` |
| hand pick at the same moment as a poll: poll waiting on the feed (body has the pick / body read before it) (both) | 0 s; both requests succeed, the hand pick is superseded or kept as it should be | live | `save()`/locks docstrings (one writer) |
| full disk, 2 min (both) | 0 s on the page; the state file behind the session for the 2 min | nothing; an ERROR in the log | `save()`: "logged as an error and nothing more" |
| *overlapping:* full disk, then the feed down, 3 picks mirrored by hand, a restart while the disk is still full (both) | the restart restores the file from before the disk filled: **the 3 hand picks are gone**, clock 55 → 51, behind by 5 picks for 35 s until the feed returns | `sync starting`, then failing; nothing about the disk | `save()` never raises and only logs. The loss is the file never written |
| *overlapping:* restart inside a short-list hold (both) | behind by 5 picks for 10 s (the count starts again after the restart, then the third poll) | live | `_SlateHold`: "a restart starts the count over" |
| *overlapping:* rollback of 5 while the feed serves an empty list (both) | wrong for 50 s: the undone picks stay until the empty list ends and two short polls are held | live | `_hold` (both parts) |
| *overlapping:* ESPN dead pre-draft body for 8 min after pick 60, mirrored by hand | the reset at 300 s drops the 60 synced picks and renumbers Eric's hand picks as picks 1–10 (clock 71 → 11): wrong for 185 s; back on the first whole body | NO PICKS at 180 s, then silent `pre_draft` | `_hold` reset; `_reconcile_manual` renumbers what "sync has not yet reached" |
| *overlapping:* ESPN body without `draftDetail` for 8 min with a restart at 4 min | never reset (the count started again); behind by up to 16 picks for 455 s | NO PICKS | `_SlateHold` docstring |
| ESPN mirrored by hand, typo **undone at once** with the page's Undo | wrong for one check (0 s) | `draft pre_draft`, live (the dead feed) | — |
| ESPN mirrored by hand, typo noticed two picks later, three page Undos and re-entry | wrong for 10 s while re-entering | as above | — |
| ESPN mirrored by hand, typo **never noticed**, the feed comes alive at pick 60 | the typo is kept and moved behind the synced picks at the first contradiction: **clock one pick ahead for 30 s** and the typed player off the board, until the room's next pick is synced; then taken out to `manual_superseded` | live, `picks_stale` false | `_reconcile_manual`: the first contradiction "keeps the pick and moves it behind", the second takes it out |
| 50 mixed nights (seeds 1–50; 26 Sleeper, 24 ESPN; 26 with two faults, 24 with three; 26 with Eric mirroring during long outages) | every difference was one of the rows above, with the same length; every night ended equal to the room | as above | as above |

The 300 s reset is the largest gap between what the page said and what the room did. From the 60th empty
`pre_draft` poll until a whole body returns, the board is back at pick 1 and the alarm is off, because a
`pre_draft` session clears `drafting_since`. This is the rule as the `_hold` docstring states it, and the
handoff puts it here, not among the findings. It is the same silence `docs/STATE.md` describes for 2026-09-08:
"A league with no `draft_starts_at` still depends on the feed saying the draft started". Neither league sets
`draft_starts_at` today.

---

## No written rule (decisions for Eric)

### R1. An ESPN rehearsal mirrored by hand stays in the state folder and becomes the real draft's first picks

There is one file per league key (`draft-state-espn_davis_drive.json`), and ESPN's draft id is the league
id. A mock entered by hand in the cockpit before the real draft (on the league's own pre-draft body) is
therefore restored on draft night as the real draft. `restore()` keeps it, and `_settle_restored_draft`
keeps it too ("ESPN reports its league id as the draft id, so it always matches"). The docstring says a file
with no id "is unknown rather than another draft, and is kept". The rule for Sleeper sets a rehearsal aside
only when it has a different draft id, which ESPN cannot have. Measured with a mock of 24 picks:

- **Feed delivers picks:** the page opens at R4.8 (pick 25) with 24 players off the board. As real picks
  arrive, the contradiction rule removes the mock picks about one per real pick, and the clock steps between
  pick 24 and 25. After 14 real picks the page still says pick 24/25 with 10 mock players off the board.
  It took 25 polls (125 s at one pick per poll) to clear in the hand-over night.
- **Feed dead (ESPN's measured reality, `docs/STATE.md`):** nothing clears it. The night ended with
  the cockpit at the mock's 24 picks while the room had made 128 (the hand-over night's `final: wrong`).
  The only ways back are 24 Undos or deleting the file.

Whether a rehearsal belongs in the live state folder, and how a new draft of the same ESPN league starts
empty, is not written anywhere in this repository (the runbook lives in `eyanric/haven`).

```
restored, before any poll          room at pick   1 | page  R4.8 pick  25 until_me    4 | synced  0 hand 24 | draft pre_draft, sync starting | mock players still off the board 24
first poll (pre-draft)             room at pick   1 | page  R4.8 pick  25 until_me    4 | synced  0 hand 24 | draft pre_draft, sync live | mock players still off the board 24
real pick 1 delivered              room at pick   2 | page  R4.8 pick  25 until_me    4 | synced  1 hand 23 | draft drafting, sync live | mock players still off the board 23
real pick 2 delivered              room at pick   3 | page  R3.8 pick  24 until_me    5 | synced  2 hand 21 | draft drafting, sync live | mock players still off the board 21
…
real pick 14 delivered             room at pick  15 | page  R4.8 pick  25 until_me    4 | synced 14 hand 10 | draft drafting, sync live | mock players still off the board 10
files in the state folder: ['draft-state-espn_davis_drive.json']
```
(full output and script: appendix, `mock_then_real.py`)

### R2. Undoing a hand pick that is not the last re-seats every later hand pick (two written rules disagree)

A typo found two picks late and fixed the way the MCP surface invites, with `undo_taken(player_id=<the
typo>)` and then `mark_taken(<the right player>)`, has these effects. The two later hand picks each slide one
number earlier and onto the seat before theirs. For one moment the page says I am on the clock
(`until_me 0`) while the room is at another seat's pick. The right player is then appended as the newest
pick, on the seat on the clock now. Measured on a dead ESPN feed: my real pick (A.J. Brown, pick 21) moved
to seat 4, and the player seat 3 took (Josh Allen) landed on my roster. Nothing sync-less corrects it.

Two written rules disagree. `_renumber_manual` (`service.py:891`) says a hand pick "lands on whichever team
is genuinely on the clock", and `mark_taken` (`:1000`) says it is attributed "because that is what happened
in the room". `tests/test_service.py:211` (`test_undoing_from_the_middle_leaves_no_hole`) requires the
later picks to close up ("numbering must stay contiguous"). The page's Undo only takes the last pick, and
three Undos plus re-entry is right (the hand-mirrored night, typo 2). Only the id form of the tool reaches
this. Keeping the later picks where they are, refusing a middle undo, or adding a "replace the player at
pick N" all break that test, so Eric has to choose.

```
before the fix:
   picks 18+ (no, seat, name): [(18, 2, 'Drake London'), (19, 3, 'Richard Mullaney'), (20, 4, 'Justin Jefferson'), (21, 5, 'A.J. Brown')]
   room 18+: [(18, 2, 'Drake London'), (19, 3, 'Josh Allen'), (20, 4, 'Justin Jefferson'), (21, 5, 'A.J. Brown')]
   my roster: ['A.J. Brown', 'James Cook', 'Jonathan Taylor']  clock R3.6 until_me 6
MCP undo_taken(typo) -> 3732 | 3732 is available again
after undo_taken(typo):
   picks 18+ (no, seat, name): [(18, 2, 'Drake London'), (19, 3, 'Justin Jefferson'), (20, 4, 'A.J. Brown')]
   …
   my roster: ['James Cook', 'Jonathan Taylor']  clock R3.5 until_me 0
MCP mark_taken(the right player for 19) -> True marked unavailable locally
after marking the right player:
   picks 18+ (no, seat, name): [(18, 2, 'Drake London'), (19, 3, 'Justin Jefferson'), (20, 4, 'A.J. Brown'), (21, 5, 'Josh Allen')]
   …
   my roster: ['James Cook', 'Jonathan Taylor', 'Josh Allen']  clock R3.6 until_me 6
room's roster for my seat 5: ['A.J. Brown', 'James Cook', 'Jonathan Taylor']
```
(full output and script: appendix, `undo_middle.py`)

---

## Checked, holds

One line each. The situation numbers are the handoff's step 2.

**(1) Clean nights**
- Sleeper, every seat 1–10, 200 picks each, the seat from `draft_order` at the opening poll (`--user mgr1`,
  no pin): at every poll the clock, my seat, my next pick, picks until me, who is taken, my roster and the
  file equal the room's. The `/api/state` checks agree. After the last pick the clock reads complete.
- ESPN, every seat 1–8, 128 picks each, the seat from `pickOrder` beating the config pin 8: the same.
  The SEAT DRIFT line is logged at every poll for seats other than 8, as `_apply_identity` says.

**(2) ESPN mirrored wholly by hand, feed alive at pick 60** (two nights, seats 5 and 3)
- 60 picks entered by hand on a dead feed: every right pick at the room's number and seat; `next_mark`
  matched the clock at every check.
- Typo undone at once, and typo fixed with three page Undos and re-entry: back to the room's picks at once.
- The feed comes alive at 60: all 59 right hand picks are superseded into `manual_superseded`, numbers and
  seats from the sync. The unnoticed typo goes as the table says. The rest of the draft is clean.

**(3) Each fault alone**, at an early, a middle and a late pick, both platforms (the ESPN-only rows on
ESPN). Every row of the table above was played: restart; restart with the network down; empty list for one
poll, 2 min and 10 min; short list; body without `draftDetail` (1 poll, 10 min); ESPN all-placeholder
pre-draft body (10 min); rollback of one and of five; pause; older body one and three behind; hand pick at
the same moment as a poll; full disk. Each ends equal to the room within the time in the table, the seat
never moves, and no taken player is ever offered.
- Hand pick while a poll waits on the feed, the body holding the pick: the POST is not blocked, and the pick
  is recorded and then superseded by the sync. With the body read before the pick, the hand pick stays at
  its number. Both requests 200, and the file is whole.
- Full disk: `save()` returns False and logs. The session, page and tools go on, and the first save after the
  disk frees writes the whole session (file equal to the session at every later check).

**(4) Mixed nights**: 50 seeded nights (seeds 1–50, 4 processes) with two or three faults in a row, plus
six overlapping combinations (full disk + feed down + hand picks + restart, restart inside a hold, rollback
inside an empty list, a reset with hand mirroring, a restart inside the 60-poll run). Every night ended
equal to the room, and every difference had a row in the table.

**(5) The tools on the clock at every fifth pick** (Sleeper seat 7, 312 calls; ESPN seat 2, 200 calls)
- `draft_status` pick, seat on the clock, my seat, next pick, picks until me and rival picks equal the
  model at every call. `recommend` agrees with it on picks until mine, rival picks, my picks remaining and
  slack.
- `recommend` and `best_available` never name a drafted player. `best_available`'s top is the board's top,
  and `recommend`'s `the_call` names the same player as the page's `the_call`.
- `survival_pct`, `grab_now`, `fills_a_need`, `effective_score` and `survives_by` are identical for the same
  player across `recommend`, `best_available`, `player_lookup` and `compare`.
- `player_lookup` of a drafted name lists him in `already_drafted` with the room's pick number and seat,
  and never among the matches. An available name finds him. A misspelled name says "matched nobody … check
  the spelling" and never claims "already drafted".
- `recent_picks` equals the room's last 12, with `mine` right.
- After the last pick: `draft_complete` true, `recommend` empty with "I have no pick left in this draft".

**(6) The hand-over**
- Sleeper rehearsal (`--draft-id R --slot 3` on a finished 200-pick draft), then draft night in the same
  folder without `--draft-id`/`--slot`. Before the first poll the page shows the rehearsal (complete, 200
  picks, seat 3; shown at once by rule). The first poll discovers `D1`, sets the file aside as
  `…aside-2026-R.json` and starts empty, with the seat unresolved until the order is published. The whole
  draft is then clean.
- A season-2026 file (40 synced + 2 hand picks) met by a temporary copy of the TOML with `season = 2027`,
  Sleeper and ESPN: refused before any poll and set aside as `…aside-2026-D1.json` / `…aside-2026-L1.json`.
  The 2027 draft is clean and the file ends with `season: 2027`.
- An ESPN rehearsal: see R1.

**Situations from earlier reviews seen again here, not new:** a poll that lands before a hand pick for the
same player gives F1. A hand pick superseded by the sync and then undone gives draft-sync F7, still as
written there (`race3.py` and the hand-race nights).

## Not reached

Nothing. Every situation in the handoff's step 2 was played; (4) ran 50 nights rather than 40.

---

## Appendix: the driver and the scripts, with their output

All under `/tmp/r20863/`, run with `/work/.venv/bin/python -W ignore <script>` (the `-W` hides
Starlette's `httpx` deprecation warning). `summ.py` prints each night's JSON line in short form:
`W` = one fault window (longest behind/wrong as `[seconds, clock off by, detail]` and the page states seen),
`EP(no fault)` = a difference outside any fault, `REW` = a clock that went back, `ANOM` = a failed
comparison (none occurred).

### `rig.py`

```python
"""Draft-night rehearsal rig (throwaway, not committed).

Plays whole drafts through the real `create_app` (HTTP routes + the same `build_mcp` the app
mounts), `CockpitService.restore`, real `SleeperSync`/`SleeperAdapter` and real
`EspnSync`/`EspnAdapter` over an httpx MockTransport, the pinned boards from scripts/fixtures and
a fixed clock. A driver-side model of the true draft (the Room) is compared with the session,
`service.view()` and (sampled) `/api/state` at every poll and hand action.
"""
from __future__ import annotations

import asyncio, copy, hashlib, json, logging, random, sys, tempfile, threading, time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path("/work")
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))
TMP = Path(tempfile.mkdtemp(prefix="reh-", dir="/tmp/r20863/run"))

import audible.adapters.cache as _cache
_cache.DEFAULT_CACHE_DIR = TMP / "cache"          # never the repo's data/cache
import httpx
from fastapi.testclient import TestClient
from fastmcp import Client

from audible.config import load_league
from audible.adapters.cache import JsonCache
from audible.adapters.espn import EspnAdapter
from audible.adapters.sleeper import SleeperAdapter
from audible.draft.service import CockpitService, DraftSession
import audible.draft.service as service_mod
from audible.draft.sync import EspnIdBridge, EspnSync, SleeperSync
import audible.server.state as state_mod
from audible.server import create_app
from audible.server.mcp import build_mcp
from qa_board_fixture import load_board, load_usage_table

# The two module caches, in the form they have on this commit (dict | None), set to {} so no
# state build fetches the schedule or the catalog.
state_mod._gap_cache = {}
state_mod._bye_cache = {}


class Clock:
    def __init__(self, start: float = 1_880_000_000.0) -> None:
        self.now = start
    def advance(self, s: float) -> None:
        self.now += s
    def __call__(self) -> float:
        return self.now


CLOCK = Clock()
time.time = CLOCK

# ---- log capture: counted, the first of each kind kept -------------------------------------
class LogBag(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO); self.items: list[tuple[float, str, str]] = []
    def emit(self, r: logging.LogRecord) -> None:
        try: msg = r.getMessage()
        except Exception: msg = str(r.msg)
        self.items.append((CLOCK.now, r.levelname, msg))
LOGS = LogBag()
for name in ("audible", "audible.cockpit"):
    lg = logging.getLogger(name); lg.addHandler(LOGS); lg.setLevel(logging.INFO); lg.propagate = False

CFG = {
    "sleeper": load_league(REPO / "leagues/sleeper_boyfun.toml").model_copy(update={"league_id": "L1"}),
    "espn": load_league(REPO / "leagues/espn_davis_drive.toml").model_copy(update={"league_id": "L1"}),
}
BOARD = {"sleeper": load_board("sleeper_boyfun"), "espn": load_board("espn_davis_drive")}
USAGE = {"sleeper": load_usage_table("sleeper_boyfun"), "espn": load_usage_table("espn_davis_drive")}
DETAIL = json.loads((REPO / "tests/fixtures/espn_draft_detail.json").read_text())
NAME = {k: {e.player_id: e.name for e in b.entries} for k, b in BOARD.items()}


def snake_seat(n: int, teams: int) -> int:
    """Independent of live.py: walk the room seat by seat."""
    rnd, idx = divmod(n - 1, teams)
    return idx + 1 if rnd % 2 == 0 else teams - idx


def my_numbers(seat: int, teams: int, rounds: int) -> list[int]:
    return [n for n in range(1, teams * rounds + 1) if snake_seat(n, teams) == seat]


# ---- the true draft --------------------------------------------------------------------------
class Room:
    def __init__(self, plat: str, seat: int, rng: random.Random) -> None:
        cfg = CFG[plat]
        self.plat, self.teams, self.rounds, self.seat, self.rng = plat, cfg.num_teams, cfg.draft_rounds, seat, rng
        self.total = self.teams * self.rounds
        self.status = "pre_draft"
        self.picks: list[str] = []          # board ids, index = pick_no - 1
        self.order = sorted(BOARD[plat].entries, key=lambda e: (e.adp is None, e.adp or 0, e.vorp_rank))
        self.snapshots: list[list[str]] = [[]]   # the list after each change, for older bodies
        self.typo_pool: list[str] = []

    def available(self) -> list[str]:
        gone = set(self.picks)
        return [e.player_id for e in self.order if e.player_id not in gone]

    def pick(self) -> str | None:
        if len(self.picks) >= self.total: return None
        av = self.available()
        i = min(int(self.rng.expovariate(1 / 3.0)), len(av) - 1)
        pid = av[i]; self.picks.append(pid); self.snapshots.append(list(self.picks))
        if len(self.picks) == self.total: self.status = "complete"
        return pid

    def rollback(self, k: int) -> list[str]:
        gone = self.picks[-k:]; del self.picks[-k:]; self.snapshots.append(list(self.picks))
        if self.status == "complete": self.status = "drafting"
        return gone

    def seat_of(self, n: int) -> int:
        return snake_seat(n, self.teams)

    def truth(self) -> list[tuple[int, str, int]]:
        return [(i + 1, p, self.seat_of(i + 1)) for i, p in enumerate(self.picks)]


def etag_of(obj: Any) -> str:
    return 'W/"' + hashlib.md5(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:16] + '"'


class Feed:
    """What the platform serves, and how it misbehaves. `mode`:
    None, "down", "empty", "short" (n fewer), "older" (body as of n picks ago, one poll),
    "no_detail" (ESPN), "dead" (ESPN all-placeholder pre-draft body: the 2026-09-08 shape),
    "paused" (the room stops; Sleeper says so)."""
    def __init__(self, room: Room) -> None:
        self.room = room; self.mode: str | None = None; self.n = 0
        self.requests = 0; self.gate: threading.Event | None = None; self.entered: threading.Event | None = None
        self.served_lists: list[int] = []

    def served_picks(self) -> list[str]:
        r = self.room
        if self.mode == "empty": return []
        if self.mode == "short": return r.picks[: max(0, len(r.picks) - self.n)]
        if self.mode == "older":
            snap = r.snapshots[max(0, len(r.snapshots) - 1 - self.n)]
            return list(snap)
        return list(r.picks)

    def _wait_gate(self) -> None:
        if self.gate is not None:
            if self.entered is not None: self.entered.set()
            self.gate.wait(10)


class SleeperFeed(Feed):
    def __init__(self, room: Room, draft_id: str = "D1") -> None:
        super().__init__(room); self.draft_id = draft_id
        t = room.teams
        others = [s for s in range(1, t + 1) if s != room.seat]
        self.seat_of_user = {"u1": room.seat, **{f"u{k}": others[k - 2] for k in range(2, t + 1)}}
        self.users = [{"user_id": f"u{k}", "display_name": f"mgr{k}"} for k in range(1, t + 1)]
        self.rosters = [{"roster_id": k, "owner_id": f"u{k}"} for k in range(1, t + 1)]
        self.roster_of_seat = {s: int(u[1:]) for u, s in self.seat_of_user.items()}
        self.other_drafts: dict[str, dict] = {}     # e.g. a finished rehearsal draft

    def draft_body(self, did: str) -> dict:
        if did in self.other_drafts: return self.other_drafts[did]["draft"]
        r = self.room
        status = "paused" if self.mode == "paused" else r.status
        return {"draft_id": did, "type": "snake", "status": status,
                "settings": {"rounds": r.rounds, "teams": r.teams, "pick_timer": 60},
                "draft_order": None if r.status == "pre_draft" else dict(self.seat_of_user),
                "slot_to_roster_id": {str(s): rid for s, rid in self.roster_of_seat.items()}}

    def picks_body(self, did: str) -> list[dict]:
        if did in self.other_drafts: return self.other_drafts[did]["picks"]
        r = self.room
        return [{"player_id": p, "pick_no": n, "round": (n - 1) // r.teams + 1, "draft_slot": r.seat_of(n),
                 "roster_id": self.roster_of_seat[r.seat_of(n)], "picked_by": "", "metadata": {}}
                for n, p in enumerate(self.served_picks(), start=1)]

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.mode == "down": raise httpx.ConnectError("network is down", request=req)
        p = req.url.path
        if p == "/v1/league/L1/drafts": return httpx.Response(200, json=[{"draft_id": self.draft_id}])
        if p == "/v1/league/L1/users": return httpx.Response(200, json=self.users)
        if p == "/v1/league/L1/rosters": return httpx.Response(200, json=self.rosters)
        if p.startswith("/v1/draft/") and p.endswith("/picks"):
            did = p.split("/")[3]
            self._wait_gate()
            body = self.picks_body(did); tag = etag_of(body); self.served_lists.append(len(body))
            if req.headers.get("If-None-Match") == tag: return httpx.Response(304, headers={"etag": tag})
            return httpx.Response(200, json=body, headers={"etag": tag})
        if p.startswith("/v1/draft/"):
            did = p.split("/")[3]
            if did != self.draft_id and did not in self.other_drafts: return httpx.Response(404, json=None)
            return httpx.Response(200, json=self.draft_body(did))
        return httpx.Response(404)


def espn_id(board_id: str) -> int:
    return 7_000_000 + int(hashlib.md5(board_id.encode()).hexdigest()[:6], 16)


class EspnFeed(Feed):
    def __init__(self, room: Room) -> None:
        super().__init__(room)
        order = DETAIL["settings"]["draftSettings"]["pickOrder"]
        my_team = order[room.seat - 1]
        team = next(t for t in DETAIL["teams"] if t["id"] == my_team)
        self.swid = team["primaryOwner"]
        self.bridge_map = {str(espn_id(e.player_id)): e.player_id for e in BOARD["espn"].entries}
        assert len(self.bridge_map) == len(BOARD["espn"].entries)

    def body(self) -> dict:
        r = self.room
        b = copy.deepcopy(DETAIL)
        for k in ("_my_swid", "_my_team_id", "_source"): b.pop(k, None)
        dd = b["draftDetail"]
        if self.mode == "dead":
            dd["inProgress"] = False; dd["drafted"] = False
            return b
        dd["inProgress"] = r.status in ("drafting", "paused") or (r.status == "complete" and False)
        dd["drafted"] = r.status == "complete"
        made = self.served_picks()
        by = {int(row["overallPickNumber"]): row for row in dd["picks"]}
        for n, pid in enumerate(made, start=1):
            by[n]["playerId"] = espn_id(pid)
        if self.mode == "no_detail": b.pop("draftDetail")
        return b

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.mode == "down": raise httpx.ConnectError("network is down", request=req)
        self._wait_gate()
        body = self.body(); tag = etag_of(body)
        self.served_lists.append(len(self.served_picks()) if self.mode not in ("no_detail", "dead") else -1)
        if req.headers.get("If-None-Match") == tag: return httpx.Response(304, headers={"etag": tag})
        return httpx.Response(200, json=body, headers={"etag": tag})


# ---- the cockpit -----------------------------------------------------------------------------
class Cockpit:
    """One process: a CockpitService, its sync over the fake feed, the real app with lifespan."""
    def __init__(self, plat: str, feed: Feed, state_dir: Path, *, draft_id: str | None = None,
                 slot: int | None = None, cfg=None) -> None:
        self.plat = plat
        cfg = cfg or CFG[plat]
        self.cfg = cfg
        if plat == "sleeper":
            ad = SleeperAdapter(cache=JsonCache(TMP / "cache"))
            ad._client.close()
            ad._client = httpx.Client(transport=httpx.MockTransport(feed.handle))
            sync = SleeperSync(cfg, adapter=ad, slot_override=slot, slot_fallback=cfg.draft_slot, user_name="mgr1")
            self.svc = CockpitService(cfg, draft_id=draft_id, state_dir=state_dir, slot_override=slot,
                                      slot_fallback=cfg.draft_slot, user_name="mgr1", sync=sync)
        else:
            ad = EspnAdapter(swid=feed.swid, espn_s2="made-up-s2-cookie", transport=httpx.MockTransport(feed.handle),
                             cache=JsonCache(TMP / "cache"))
            sync = EspnSync(cfg, adapter=ad, bridge=EspnIdBridge(dict(feed.bridge_map)), slot_override=slot,
                            slot_fallback=cfg.draft_slot)
            self.svc = CockpitService(cfg, draft_id=draft_id, state_dir=state_dir, slot_override=slot,
                                      slot_fallback=cfg.draft_slot, sync=sync)
        self.svc.board = BOARD[plat]; self.svc.usage = USAGE[plat]
        self.app = create_app(self.svc, warm=False)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.client.__enter__()   # lifespan: service.restore()
        self.mcp = build_mcp(self.svc)

    def close(self) -> None:
        self.client.__exit__(None, None, None)

    def state(self) -> dict:
        r = self.client.get("/api/state"); assert r.status_code == 200, r.text[:300]
        return r.json()

    def tool(self, _tool: str, **kw) -> dict:
        async def go():
            async with Client(self.mcp) as c:
                res = await c.call_tool(_tool, kw)
                return res.structured_content if res.structured_content is not None else json.loads(res.content[0].text)
        return asyncio.run(go())


# ---- comparison ------------------------------------------------------------------------------
def classify(eff: list[tuple[int, str, int]], truth: list[tuple[int, str, int]]) -> tuple[str, str]:
    if eff == truth: return "ok", ""
    if len(eff) < len(truth) and eff == truth[: len(eff)]: return "behind", f"{len(truth) - len(eff)} behind"
    i = next((k for k in range(min(len(eff), len(truth))) if eff[k] != truth[k]), min(len(eff), len(truth)))
    ext = sorted({p for _, p, _ in eff} - {p for _, p, _ in truth})
    miss = sorted({p for _, p, _ in truth} - {p for _, p, _ in eff})
    return "wrong", (f"cockpit {len(eff)} picks vs room {len(truth)}; first difference at pick {i + 1}: "
                     f"cockpit {eff[i] if i < len(eff) else None} room {truth[i] if i < len(truth) else None}; "
                     f"extra {ext[:4]} missing {miss[:4]}")


@dataclass
class Episode:
    kind: str; start: float; end: float | None; first: str; polls: int = 0
    page: set = field(default_factory=set); faults: set = field(default_factory=set)
    worst: int = 0; worst_detail: str = ""


class Night:
    """A night's bookkeeping: checks, episodes, rewinds, anomalies."""
    def __init__(self, plat: str, seat: int, seed: int, label: str) -> None:
        self.plat, self.seat, self.seed, self.label = plat, seat, seed, label
        self.rng = random.Random(seed)
        self.room = Room(plat, seat, random.Random(seed * 7 + 1))
        self.feed: Feed = SleeperFeed(self.room) if plat == "sleeper" else EspnFeed(self.room)
        self.state_dir = Path(tempfile.mkdtemp(prefix="state-", dir=TMP))
        self.cp = Cockpit(plat, self.feed, self.state_dir)
        self.open: dict[str, Episode] = {}
        self.closed: list[Episode] = []
        self.anomalies: list[str] = []
        self.active_faults: set[str] = set()
        self.last_current: int | None = None
        self.rewinds: list[str] = []
        self.disk_full = False
        self.checks = 0; self.states = 0; self.last_page: str = ""
        self.mirror = False
        self.pages: list = []; self.windows: list = []

    # -- comparisons
    def _ep(self, kind: str, bad: bool, detail: str, size: int = 0) -> None:
        ep = self.open.get(kind)
        if bad:
            if ep is None:
                ep = self.open[kind] = Episode(kind, CLOCK.now, None, detail)
            ep.polls += 1; ep.faults |= self.active_faults
            if abs(size) > abs(ep.worst) or not ep.worst_detail: ep.worst, ep.worst_detail = size, detail
            if self.last_page: ep.page.add(self.last_page)
        elif ep is not None:
            ep.end = CLOCK.now; self.closed.append(ep); del self.open[kind]

    def anomaly(self, s: str) -> None:
        if len(self.anomalies) < 60: self.anomalies.append(f"t+{CLOCK.now - T0:.0f}s {s}")

    def check(self, tag: str, full: bool = False) -> None:
        self.checks += 1
        svc, room = self.cp.svc, self.room
        eff = [(p.pick_no, p.player_id, p.draft_slot) for p in svc.session.effective_picks()]
        truth = room.truth()
        kind, detail = classify(eff, truth)
        v = svc.view()
        # clock fields, against the room
        cur_true = len(truth) + 1
        mine = my_numbers(room.seat, room.teams, room.rounds)
        if full or kind != "ok":
            self._page()
        off = (max((p[0] for p in eff), default=0) + 1) - cur_true
        self._ep("behind", kind == "behind", detail, off)
        self._ep("wrong", kind == "wrong", detail + f"; clock off by {off:+d}", off)
        seat_known = room.status != "pre_draft" or self.plat == "espn"
        self._ep("seat", seat_known and svc.session.slot != room.seat,
                 f"slot {svc.session.slot} ({svc.session.slot_source}) vs room {room.seat}")
        # view against the session (internal) and against the room (when the picks agree)
        if v is not None:
            if v.current_pick != (max((p[0] for p in eff), default=0) + 1):
                self.anomaly(f"{tag}: view.current_pick {v.current_pick} vs session top+1")
            ranked = {c.entry.player_id for c in v.ranked}
            on_board_taken = {p for _, p, _ in eff} & ranked
            if on_board_taken: self.anomaly(f"{tag}: taken but offered {sorted(on_board_taken)[:3]}")
            if kind == "ok":
                nxt = next((n for n in mine if n >= cur_true), None)
                exp = (cur_true, snake_seat(cur_true, room.teams) if cur_true <= room.total else None,
                       nxt, (nxt - cur_true) if nxt else None)
                got = (v.current_pick, v.on_the_clock, v.my_next_pick, v.picks_until_me)
                if svc.session.slot == room.seat and got != exp:
                    self.anomaly(f"{tag}: clock {got} vs room {exp}")
                roster_true = sorted(NAME[self.plat][p] for n, p, s in truth if s == room.seat and p in NAME[self.plat])
                if svc.session.slot == room.seat and sorted(v.my_roster) != roster_true:
                    self.anomaly(f"{tag}: my roster {len(v.my_roster)} vs room {len(roster_true)}")
                taken_true = {p for _, p, _ in truth}
                if taken_true & ranked: self.anomaly(f"{tag}: room-drafted offered {sorted(taken_true & ranked)[:3]}")
            if self.last_current is not None and v.current_pick < self.last_current:
                self.rewinds.append(f"t+{CLOCK.now - T0:.0f}s {tag}: clock {self.last_current} -> {v.current_pick} "
                                    f"(room at {cur_true}; faults {sorted(self.active_faults)})")
            self.last_current = v.current_pick
        # the state file, read back
        if not self.disk_full:
            try:
                f = DraftSession.from_json(json.loads(svc._state_path.read_text()))
                same = (f.picks == svc.session.picks and f.manual_picks == svc.session.manual_picks
                        and f.slot == svc.session.slot)
            except FileNotFoundError:
                same = not (svc.session.picks or svc.session.manual_picks)
            self._ep("file", not same, "state file differs from the session")
        if full: self.full_check(tag)

    def _page(self) -> None:
        st = self.cp.state(); self.states += 1
        c, sy = st.get("clock") or {}, st["sync"]
        self.pages.append((CLOCK.now, None))
        self.last_page = (f"{c.get('label')} pick {c.get('current_pick')} until_me {c.get('picks_until_me')} | "
                          f"sync {sy['status']} stale={sy['picks_stale']} | draft {st['draft']['status']}")
        self._last_state = st
        self.pages[-1] = (CLOCK.now, self.last_page)

    def full_check(self, tag: str) -> None:
        st = self._last_state; svc = self.cp.svc; v = svc.view()
        c = st["clock"]
        got = (c["current_pick"], c["slot_on_clock"], c["my_next_pick"], c["picks_until_me"], c["my_slot"])
        exp = (v.current_pick, v.on_the_clock, v.my_next_pick, v.picks_until_me, svc.session.slot)
        if got != exp: self.anomaly(f"{tag}: /api/state clock {got} vs view {exp}")
        taken = svc.session.taken_ids()
        bad = [p["id"] for p in st["best_available"] + st["grab_now"] if p["id"] in taken]
        if bad: self.anomaly(f"{tag}: /api/state offers taken {bad[:3]}")
        eff = svc.session.effective_picks()
        if eff and st["recent_picks"] and st["recent_picks"][0]["pick_no"] != eff[-1].pick_no:
            self.anomaly(f"{tag}: recent_picks top {st['recent_picks'][0]['pick_no']} vs {eff[-1].pick_no}")
        team_picks = sorted(p["pick_no"] for t in st["teams"] for p in t["picks"])
        if team_picks != [p.pick_no for p in eff if 1 <= p.draft_slot <= svc.config.num_teams]:
            self.anomaly(f"{tag}: teams hold {len(team_picks)} picks vs {len(eff)}")
        nm = st["next_mark"]
        if c["slot_on_clock"] is not None and nm["pick_no"] != c["current_pick"]:
            self.anomaly(f"{tag}: next_mark {nm['pick_no']} vs current {c['current_pick']}")
        call = (st.get("the_call") or {}).get("pick")
        if call and call["id"] in taken: self.anomaly(f"{tag}: the_call names taken {call['id']}")
        u = st["undo"]
        if u["available"] != bool(svc.session.manual_picks): self.anomaly(f"{tag}: undo.available {u['available']}")

    # -- actions
    def poll(self, tag: str = "poll", full: bool = False) -> bool:
        CLOCK.advance(5)
        ok = self.cp.svc.poll_once()
        if self.mirror_due(): pass
        self.check(tag, full)
        return ok

    def mirror_due(self) -> bool:
        return False

    def mark(self, pid: str, tag: str = "mark", full: bool = False) -> dict:
        r = self.cp.client.post("/api/taken", json={"player_id": pid})
        if r.status_code != 200: self.anomaly(f"{tag}: POST /api/taken {pid} -> {r.status_code} {r.text[:120]}")
        self.check(tag, full); return r.json() if r.status_code == 200 else {}

    def undo(self, pid: str | None, tag: str = "undo") -> dict:
        r = self.cp.client.post("/api/taken/undo", json={"player_id": pid})
        if r.status_code != 200: self.anomaly(f"{tag}: POST /api/taken/undo -> {r.status_code}")
        self.check(tag); return r.json() if r.status_code == 200 else {}

    def restart(self, **kw) -> None:
        self.cp.close()
        self.cp = Cockpit(self.plat, self.feed, self.state_dir, **kw)

    def close(self) -> None:
        for ep in list(self.open.values()):
            ep.end = None; self.closed.append(ep)
        self.open.clear()
        self.cp.close()

    def report(self) -> dict:
        eps = [{"kind": e.kind, "start": round(e.start - T0), "secs": None if e.end is None else round(e.end - e.start),
                "polls": e.polls, "first": e.first, "worst": e.worst, "worst_detail": e.worst_detail,
                "page": sorted(e.page)[:4], "faults": sorted(e.faults)}
               for e in self.closed]
        wins = []
        for name, a, b, c in self.windows:
            over = [e for e in self.closed if e.start <= c and (e.end is None or e.end >= a)]
            def dur(e): return round((e.end if e.end is not None else CLOCK.now) - max(e.start, a))
            per = {}
            for e in over:
                d = dur(e)
                if d >= per.get(e.kind, (-1,))[0]: per[e.kind] = (d, e.worst, e.worst_detail[:160])
            pages = [p for t, p in self.pages if a <= t <= c and p]
            stat = sorted({p.split(' | ', 1)[1] for p in pages})
            wins.append({"fault": name, "fault_s": round(b - a), "settled_s": round(c - b), "longest": per,
                         "page_status": stat[:6], "clock_labels": sorted({p.split(' | ')[0] for p in pages})[:3]})
        return {"label": self.label, "plat": self.plat, "seat": self.seat, "seed": self.seed,
                "picks_room": len(self.room.picks), "checks": self.checks, "states": self.states,
                "episodes": eps, "windows": wins, "anomalies": self.anomalies, "rewinds": self.rewinds,
                "final": classify([(p.pick_no, p.player_id, p.draft_slot) for p in self.cp.svc.session.effective_picks()],
                                  self.room.truth()) if self.cp else None}


T0 = CLOCK.now


def warn_lines(since: float = 0.0, levels=("WARNING", "ERROR")) -> list[str]:
    seen, out = set(), []
    for t, lv, m in LOGS.items:
        if t < since or lv not in levels or m.startswith("data age:"): continue
        k = m[:70]
        if k in seen: continue
        seen.add(k); out.append(f"{lv} {m[:220]}")
    return out
```

### `nights.py`

```python
"""The nights. `python nights.py <group> [seed] [n]`; prints JSON lines, one per night."""
from __future__ import annotations

import json, pathlib, random, sys, threading, traceback
import rig
from rig import CLOCK, Night, NAME, BOARD, CFG, my_numbers, snake_seat

SLOW_PICK_POLLS = 6          # during a fault the room picks every 30 s


def _mine_soon(n: Night) -> bool:
    r = n.room; nxt = len(r.picks) + 1
    return r.seat_of(nxt) == r.seat if nxt <= r.total else False


def _full(n: Night) -> bool:
    r = n.room; k = len(r.picks)
    return k % 10 == 0 or _mine_soon(n) or (k and r.seat_of(k) == r.seat)


def open_draft(n: Night, pre: int = 3) -> None:
    for _ in range(pre): n.poll("pre-draft")
    n.room.status = "drafting"
    n.poll("opens", full=True)


def clean_to(n: Night, upto: int, hand: bool = False) -> None:
    """One pick per poll."""
    while len(n.room.picks) < upto and n.room.status != "complete":
        n.room.pick()
        if hand: mirror(n)
        n.poll(f"pick {len(n.room.picks)}", full=_full(n))


def finish(n: Night, hand: bool = False) -> None:
    clean_to(n, n.room.total, hand)
    for _ in range(13): n.poll("after the last pick")
    n.poll("end", full=True)


def mirror(n: Night) -> None:
    """Eric mirrors by hand, in order, from what the page says the next pick is."""
    for _ in range(3):
        cur = max((p.pick_no for p in n.cp.svc.session.effective_picks()), default=0) + 1
        if cur > len(n.room.picks): return
        n.mark(n.room.picks[cur - 1], f"hand {cur}")


# ---- faults ----------------------------------------------------------------------------------
class FullDisk:
    def __init__(self, n: Night) -> None:
        self.n = n; self.orig = pathlib.Path.open; d = str(n.state_dir)
        def guarded(path, mode="r", *a, **k):
            if "w" in mode and str(path).startswith(d):
                raise OSError(28, "No space left on device")
            return self.orig(path, mode, *a, **k)
        self.guarded = guarded
    def on(self): pathlib.Path.open = self.guarded; self.n.disk_full = True
    def off(self): pathlib.Path.open = self.orig; self.n.disk_full = False


def slow_polls(n: Night, polls: int, tag: str, hand: bool = False, pick: bool = True) -> None:
    for i in range(polls):
        if pick and (i + 1) % SLOW_PICK_POLLS == 0 and n.room.status == "drafting":
            n.room.pick()
        if hand and n.mirror and i % 2 == 1: mirror(n)
        n.poll(f"{tag} {i + 1}/{polls}", full=True)


def hand_race(n: Night, variant: str) -> None:
    """A poll waiting on the feed while a hand pick is posted for the pick just made."""
    feed = n.feed; svc = n.cp.svc
    if variant == "poll-sees-it":
        n.room.pick(); pid = n.room.picks[-1]
    else:                                     # the body was read before the pick was made
        feed.mode, feed.n = "short", 0
        pid = None
    feed.gate, feed.entered = threading.Event(), threading.Event()
    result = {}
    def run():
        CLOCK.advance(5); result["ok"] = svc.poll_once()
    th = threading.Thread(target=run); th.start()
    feed.entered.wait(5)
    if pid is None:
        # the poll has the old body in hand; the room picks now and Eric types it at once
        body_len = len(n.room.picks); n.room.pick(); pid = n.room.picks[-1]
        feed.mode, feed.n = "short", len(n.room.picks) - body_len
    r = n.cp.client.post("/api/taken", json={"player_id": pid})
    feed.gate.set(); th.join(10); feed.gate = feed.entered = None
    feed.mode, feed.n = None, 0
    if r.status_code != 200 or not result.get("ok"):
        n.anomaly(f"hand race {variant}: POST {r.status_code} poll {result}")
    n.check(f"hand race {variant}", full=True)


FAULTS = {
    # name: platforms, polls of 5 s
    "restart": ("both", 0), "restart_down": ("both", 24), "empty_1": ("both", 1), "empty_2m": ("both", 24),
    "empty_10m": ("both", 120), "short": ("both", 4), "no_detail_1": ("espn", 1), "no_detail_10m": ("espn", 120),
    "dead_10m": ("espn", 120), "rollback_1": ("both", 6), "rollback_5": ("both", 6), "pause": ("both", 24),
    "older_1": ("both", 1), "older_3": ("both", 1), "hand_race": ("both", 0), "full_disk": ("both", 24),
}


def apply_fault(n: Night, name: str, hand: bool = False) -> dict:
    """Run one fault from now until it is over; return what to report about it."""
    feed, room = n.feed, n.room
    t0 = CLOCK.now; n.active_faults.add(name)
    polls = FAULTS[name][1]
    info = {"fault": name, "at_pick": len(room.picks), "t": round(t0 - rig.T0)}
    if name == "restart":
        n.restart(); n.check("after restart, before any poll", full=True)
        slow_polls(n, 3, "after restart")
    elif name == "restart_down":
        feed.mode = "down"; n.restart(); n.check("restarted, network down", full=True)
        slow_polls(n, polls, "network down", hand); feed.mode = None
    elif name.startswith(("empty", "no_detail", "dead")):
        feed.mode = "empty" if name.startswith("empty") else ("no_detail" if name.startswith("no_detail") else "dead")
        slow_polls(n, polls, name, hand); feed.mode = None
    elif name == "short":
        feed.mode, feed.n = "short", 4; slow_polls(n, polls, name, hand); feed.mode, feed.n = None, 0
    elif name.startswith("rollback"):
        k = int(name.split("_")[1]); info["rolled_back"] = room.rollback(k)
        slow_polls(n, polls, name)
    elif name == "pause":
        room.status, feed.mode = "drafting", "paused"
        slow_polls(n, polls, name, pick=False); feed.mode = None
    elif name.startswith("older"):
        k = int(name.split("_")[1])
        for _ in range(k): room.pick(); n.poll(f"pick {len(room.picks)} before the older body", full=True)
        feed.mode, feed.n = "older", k; n.poll(name, full=True); feed.mode, feed.n = None, 0
    elif name == "hand_race":
        hand_race(n, "poll-sees-it"); hand_race(n, "poll-read-before")
    elif name == "full_disk":
        fd = FullDisk(n); fd.on()
        try:
            slow_polls(n, polls // 2, name)
            if hand or n.rng.random() < 0.5:
                # Eric mirrors one pick by hand while the disk is full
                room.pick(); mirror(n)
            slow_polls(n, polls - polls // 2, name)
        finally:
            fd.off()
    n.active_faults.discard(name)
    info["fault_secs"] = round(CLOCK.now - t0)
    # "until it is over": 5 s polls until the cockpit agrees with the room again (max 2 min)
    for i in range(24):
        k, _ = rig.classify([(p.pick_no, p.player_id, p.draft_slot) for p in n.cp.svc.session.effective_picks()], room.truth())
        if k == "ok" and i >= 2: break
        n.poll(f"after {name} {i + 1}", full=True)
    info["settled_after_s"] = round(CLOCK.now - t0) - info["fault_secs"]
    n.windows.append((name, t0, t0 + info["fault_secs"], CLOCK.now))
    return info


def emit(obj: dict) -> None:
    print(json.dumps(obj, default=str), flush=True)


def night_clean(plat: str, seat: int, seed: int) -> dict:
    n = Night(plat, seat, seed, f"clean {plat} seat {seat}")
    open_draft(n); finish(n)
    out = n.report(); out["warnings"] = rig.warn_lines(); n.close(); return out


def night_fault(plat: str, fault: str, at: int, seed: int) -> dict:
    n = Night(plat, 1 + seed % CFG[plat].num_teams, seed, f"{fault} at pick {at} ({plat})")
    t = CLOCK.now
    open_draft(n); clean_to(n, at)
    info = apply_fault(n, fault)
    finish(n)
    out = n.report(); out["fault"] = info; out["warnings"] = rig.warn_lines(t); n.close(); return out


def night_mixed(seed: int) -> dict:
    rng = random.Random(seed)
    plat = rng.choice(["sleeper", "espn"])
    names = [k for k, (p, _) in FAULTS.items() if p == "both" or p == plat]
    k = rng.choice([2, 3])
    chosen = rng.sample(names, k)
    total = CFG[plat].num_teams * CFG[plat].draft_rounds
    ats = sorted(rng.sample(range(5, total - 12), k))
    seat = rng.randint(1, CFG[plat].num_teams)
    n = Night(plat, seat, seed, f"mixed seed {seed}: {plat} seat {seat} " + ", ".join(f"{f}@{a}" for f, a in zip(chosen, ats)))
    n.mirror = rng.random() < 0.5
    t = CLOCK.now
    open_draft(n)
    infos = []
    for f, a in zip(chosen, ats):
        clean_to(n, max(a, len(n.room.picks)))
        infos.append(apply_fault(n, f, hand=n.mirror))
    finish(n)
    out = n.report(); out["faults"] = infos; out["mirror"] = n.mirror; out["warnings"] = rig.warn_lines(t)
    n.close(); return out


if __name__ == "__main__":
    group = sys.argv[1]
    if group == "clean":
        for plat in ("sleeper", "espn"):
            for seat in range(1, CFG[plat].num_teams + 1):
                emit(night_clean(plat, seat, 100 + seat))
    elif group == "fault":
        plat = sys.argv[2]; names = sys.argv[3].split(",") if len(sys.argv) > 3 else list(FAULTS)
        total = CFG[plat].num_teams * CFG[plat].draft_rounds
        for i, f in enumerate(names):
            if FAULTS[f][0] not in ("both", plat): continue
            for j, at in enumerate((7, total // 2, total - 8)):
                try: emit(night_fault(plat, f, at, 1000 + 10 * i + j))
                except Exception: emit({"label": f"{f}@{at} {plat}", "crash": traceback.format_exc()})
    elif group == "mixed":
        start, count = int(sys.argv[2]), int(sys.argv[3])
        for s in range(start, start + count):
            print(f"# seed {s}", flush=True)
            try: emit(night_mixed(s))
            except Exception: emit({"label": f"mixed seed {s}", "crash": traceback.format_exc()})
```

### `summ.py`

```python
import json, sys
for f in sys.argv[1:]:
    for l in open(f):
        if l.startswith("#") or not l.strip(): continue
        r = json.loads(l)
        if "crash" in r: print("CRASH", r["label"], r["crash"][-900:]); continue
        print("==", r["label"], "| seat", r.get("seat"), "| seed", r.get("seed"), "| final", r["final"][0], "| checks", r["checks"], "states", r["states"],
              "| mirror" if r.get("mirror") else "")
        for w in r.get("windows", []):
            print("   W", w["fault"], f"fault {w['fault_s']}s settle {w['settled_s']}s", "longest", w["longest"], "| page", w["page_status"])
        for e in r["episodes"]:
            if not e["faults"]: print("   EP(no fault)", e["kind"], e["secs"], e["polls"], e["worst_detail"][:150])
        for a in r["anomalies"][:6]: print("   ANOM", a)
        for a in r["rewinds"][:6]: print("   REW", a)
        for k in ("log", "looks", "disagreements", "end", "before_alive", "asides"):
            if r.get(k): print("  ", k, json.dumps(r[k])[:1500])
        ws = [w for w in r.get("warnings", []) if "SEAT DRIFT" not in w]
        if ws and "-w" in sys.argv[0:1]: pass
```

**Output: (1) clean nights** (`summ.py out-clean.jsonl`)

```
== clean sleeper seat 1 | seat 1 | seed 101 | final ok | checks 218 states 42 
== clean sleeper seat 2 | seat 2 | seed 102 | final ok | checks 218 states 62 
== clean sleeper seat 3 | seat 3 | seed 103 | final ok | checks 218 states 62 
== clean sleeper seat 4 | seat 4 | seed 104 | final ok | checks 218 states 62 
== clean sleeper seat 5 | seat 5 | seed 105 | final ok | checks 218 states 62 
== clean sleeper seat 6 | seat 6 | seed 106 | final ok | checks 218 states 62 
== clean sleeper seat 7 | seat 7 | seed 107 | final ok | checks 218 states 62 
== clean sleeper seat 8 | seat 8 | seed 108 | final ok | checks 218 states 62 
== clean sleeper seat 9 | seat 9 | seed 109 | final ok | checks 218 states 62 
== clean sleeper seat 10 | seat 10 | seed 110 | final ok | checks 218 states 42 
== clean espn seat 1 | seat 1 | seed 101 | final ok | checks 146 states 37 
== clean espn seat 2 | seat 2 | seed 102 | final ok | checks 146 states 43 
== clean espn seat 3 | seat 3 | seed 103 | final ok | checks 146 states 43 
== clean espn seat 4 | seat 4 | seed 104 | final ok | checks 146 states 43 
== clean espn seat 5 | seat 5 | seed 105 | final ok | checks 146 states 43 
== clean espn seat 6 | seat 6 | seed 106 | final ok | checks 146 states 43 
== clean espn seat 7 | seat 7 | seed 107 | final ok | checks 146 states 43 
== clean espn seat 8 | seat 8 | seed 108 | final ok | checks 146 states 36
```

**Output: (3) single faults, Sleeper** (`summ.py out-fault-sleeper-0.jsonl out-fault-sleeper-A.jsonl out-fault-sleeper-B.jsonl`). `-0` is a first run of `nights.py fault sleeper`, stopped after six nights so the rest could be split over two processes (`-A`, `-B`, given the fault names). Its `restart_down` nights are repeated in `-A`

```
== restart at pick 7 (sleeper) | seat 1 | seed 1000 | final ok | checks 224 states 48 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart at pick 100 (sleeper) | seat 2 | seed 1001 | final ok | checks 224 states 68 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart at pick 192 (sleeper) | seat 3 | seed 1002 | final ok | checks 224 states 68 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 7 (sleeper) | seat 1 | seed 1010 | final ok | checks 241 states 68 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 100 (sleeper) | seat 2 | seed 1011 | final ok | checks 241 states 87 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 192 (sleeper) | seat 3 | seed 1012 | final ok | checks 241 states 89 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 7 (sleeper) | seat 1 | seed 1000 | final ok | checks 241 states 68 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 100 (sleeper) | seat 2 | seed 1001 | final ok | checks 241 states 87 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 192 (sleeper) | seat 3 | seed 1002 | final ok | checks 241 states 89 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== empty_1 at pick 7 (sleeper) | seat 1 | seed 1010 | final ok | checks 221 states 45 
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== empty_1 at pick 100 (sleeper) | seat 2 | seed 1011 | final ok | checks 221 states 65 
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== empty_1 at pick 192 (sleeper) | seat 3 | seed 1012 | final ok | checks 221 states 65 
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== empty_2m at pick 7 (sleeper) | seat 1 | seed 1020 | final ok | checks 240 states 67 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
== empty_2m at pick 100 (sleeper) | seat 2 | seed 1021 | final ok | checks 240 states 86 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
== empty_2m at pick 192 (sleeper) | seat 3 | seed 1022 | final ok | checks 240 states 88 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
== empty_10m at pick 7 (sleeper) | seat 1 | seed 1030 | final ok | checks 320 states 160 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== empty_10m at pick 100 (sleeper) | seat 2 | seed 1031 | final ok | checks 320 states 178 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== empty_10m at pick 192 (sleeper) | seat 3 | seed 1032 | final ok | checks 332 states 181 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -8, '8 behind']} | page ['sync live stale=False | draft complete', 'sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== short at pick 7 (sleeper) | seat 1 | seed 1040 | final ok | checks 224 states 48 
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+15445s short 3/4: clock 8 -> 4 (room at 8; faults ['short'])
== short at pick 100 (sleeper) | seat 2 | seed 1041 | final ok | checks 224 states 68 
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+17030s short 3/4: clock 101 -> 97 (room at 101; faults ['short'])
== short at pick 192 (sleeper) | seat 3 | seed 1042 | final ok | checks 224 states 68 
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+18610s short 3/4: clock 193 -> 189 (room at 193; faults ['short'])
== rollback_1 at pick 7 (sleeper) | seat 1 | seed 1050 | final ok | checks 226 states 50 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+18795s rollback_1 1/6: clock 8 -> 7 (room at 7; faults ['rollback_1'])
== rollback_1 at pick 100 (sleeper) | seat 2 | seed 1051 | final ok | checks 226 states 70 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+20390s rollback_1 1/6: clock 101 -> 100 (room at 100; faults ['rollback_1'])
== rollback_1 at pick 192 (sleeper) | seat 3 | seed 1052 | final ok | checks 226 states 70 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+21980s rollback_1 1/6: clock 193 -> 192 (room at 192; faults ['rollback_1'])
== rollback_5 at pick 7 (sleeper) | seat 1 | seed 1060 | final ok | checks 230 states 50 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 7 picks vs room 2; first difference at pick 3: cockpit (3, '9488', 3) room None; extra ['11564', '12527', '6813', '9221'] missing []; clock off by +5"]} | page ['sync live stale=False | draft drafting']
   REW t+22195s rollback_5 3/6: clock 8 -> 3 (room at 3; faults ['rollback_5'])
== rollback_5 at pick 100 (sleeper) | seat 2 | seed 1061 | final ok | checks 230 states 73 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 100 picks vs room 95; first difference at pick 96: cockpit (96, '5846', 5) room None; extra ['13294', '4960', '5846', '5991'] missing []; clock off by +"]} | page ['sync live stale=False | draft drafting']
   REW t+23810s rollback_5 3/6: clock 101 -> 96 (room at 96; faults ['rollback_5'])
== rollback_5 at pick 192 (sleeper) | seat 3 | seed 1062 | final ok | checks 230 states 71 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 192 picks vs room 187; first difference at pick 188: cockpit (188, '4081', 8) room None; extra ['13346', '13371', '4081', '5840'] missing []; clock off "]} | page ['sync live stale=False | draft drafting']
   REW t+25420s rollback_5 3/6: clock 193 -> 188 (room at 188; faults ['rollback_5'])
== pause at pick 7 (sleeper) | seat 1 | seed 1000 | final ok | checks 244 states 68 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft paused']
== pause at pick 100 (sleeper) | seat 2 | seed 1001 | final ok | checks 244 states 88 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft paused']
== pause at pick 192 (sleeper) | seat 3 | seed 1002 | final ok | checks 244 states 88 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft paused']
== older_1 at pick 7 (sleeper) | seat 1 | seed 1010 | final ok | checks 221 states 46 
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+3725s older_1: clock 9 -> 8 (room at 9; faults ['older_1'])
== older_1 at pick 100 (sleeper) | seat 2 | seed 1011 | final ok | checks 221 states 65 
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+5295s older_1: clock 102 -> 101 (room at 102; faults ['older_1'])
== older_1 at pick 192 (sleeper) | seat 3 | seed 1012 | final ok | checks 221 states 66 
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+6860s older_1: clock 194 -> 193 (room at 194; faults ['older_1'])
== older_3 at pick 7 (sleeper) | seat 1 | seed 1020 | final ok | checks 221 states 47 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== older_3 at pick 100 (sleeper) | seat 2 | seed 1021 | final ok | checks 221 states 66 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== older_3 at pick 192 (sleeper) | seat 3 | seed 1022 | final ok | checks 221 states 68 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== hand_race at pick 7 (sleeper) | seat 1 | seed 1030 | final ok | checks 220 states 46 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== hand_race at pick 100 (sleeper) | seat 2 | seed 1031 | final ok | checks 220 states 64 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== hand_race at pick 192 (sleeper) | seat 3 | seed 1032 | final ok | checks 220 states 66 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== full_disk at pick 7 (sleeper) | seat 1 | seed 1040 | final ok | checks 240 states 67 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== full_disk at pick 100 (sleeper) | seat 2 | seed 1041 | final ok | checks 240 states 86 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== full_disk at pick 192 (sleeper) | seat 3 | seed 1042 | final ok | checks 240 states 87 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
```

**Output: (3) single faults, ESPN** (`summ.py out-fault-espn.jsonl`)

```
== restart at pick 7 (espn) | seat 1 | seed 1000 | final ok | checks 152 states 43 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart at pick 64 (espn) | seat 2 | seed 1001 | final ok | checks 152 states 49 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart at pick 120 (espn) | seat 3 | seed 1002 | final ok | checks 152 states 49 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 7 (espn) | seat 3 | seed 1010 | final ok | checks 169 states 69 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 64 (espn) | seat 4 | seed 1011 | final ok | checks 169 states 68 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== restart_down at pick 120 (espn) | seat 5 | seed 1012 | final ok | checks 169 states 68 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== empty_1 at pick 7 (espn) | seat 5 | seed 1020 | final ok | checks 149 states 46 
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== empty_1 at pick 64 (espn) | seat 6 | seed 1021 | final ok | checks 149 states 46 
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== empty_1 at pick 120 (espn) | seat 7 | seed 1022 | final ok | checks 149 states 46 
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== empty_2m at pick 7 (espn) | seat 7 | seed 1030 | final ok | checks 168 states 67 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
== empty_2m at pick 64 (espn) | seat 8 | seed 1031 | final ok | checks 168 states 62 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
== empty_2m at pick 120 (espn) | seat 1 | seed 1032 | final ok | checks 168 states 63 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
== empty_10m at pick 7 (espn) | seat 1 | seed 1040 | final ok | checks 248 states 154 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== empty_10m at pick 64 (espn) | seat 2 | seed 1041 | final ok | checks 248 states 157 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== empty_10m at pick 120 (espn) | seat 3 | seed 1042 | final ok | checks 260 states 163 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -8, '8 behind']} | page ['sync live stale=False | draft complete', 'sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== short at pick 7 (espn) | seat 3 | seed 1050 | final ok | checks 152 states 49 
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+13390s short 3/4: clock 8 -> 4 (room at 8; faults ['short'])
== short at pick 64 (espn) | seat 4 | seed 1051 | final ok | checks 152 states 49 
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+14435s short 3/4: clock 65 -> 61 (room at 65; faults ['short'])
== short at pick 120 (espn) | seat 5 | seed 1052 | final ok | checks 152 states 49 
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+15475s short 3/4: clock 121 -> 117 (room at 121; faults ['short'])
== no_detail_1 at pick 7 (espn) | seat 5 | seed 1060 | final ok | checks 149 states 46 
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== no_detail_1 at pick 64 (espn) | seat 6 | seed 1061 | final ok | checks 149 states 46 
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== no_detail_1 at pick 120 (espn) | seat 7 | seed 1062 | final ok | checks 149 states 46 
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== no_detail_10m at pick 7 (espn) | seat 7 | seed 1070 | final ok | checks 248 states 158 
   W no_detail_10m fault 600s settle 10s longest {'behind': [575, -27, '27 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+18190s no_detail_10m 60/120: clock 8 -> 1 (room at 18; faults ['no_detail_10m'])
== no_detail_10m at pick 64 (espn) | seat 8 | seed 1071 | final ok | checks 248 states 153 
   W no_detail_10m fault 600s settle 10s longest {'behind': [575, -84, '84 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+19715s no_detail_10m 60/120: clock 65 -> 1 (room at 75; faults ['no_detail_10m'])
== no_detail_10m at pick 120 (espn) | seat 1 | seed 1072 | final ok | checks 260 states 157 
   W no_detail_10m fault 600s settle 10s longest {'behind': [575, -128, '128 behind']} | page ['sync live stale=False | draft complete', 'sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+21235s no_detail_10m 60/120: clock 121 -> 1 (room at 129; faults ['no_detail_10m'])
== dead_10m at pick 7 (espn) | seat 1 | seed 1080 | final ok | checks 248 states 154 
   W dead_10m fault 600s settle 10s longest {'behind': [575, -27, '27 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+21970s dead_10m 60/120: clock 8 -> 1 (room at 18; faults ['dead_10m'])
== dead_10m at pick 64 (espn) | seat 2 | seed 1081 | final ok | checks 248 states 157 
   W dead_10m fault 600s settle 10s longest {'behind': [575, -84, '84 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+23495s dead_10m 60/120: clock 65 -> 1 (room at 75; faults ['dead_10m'])
== dead_10m at pick 120 (espn) | seat 3 | seed 1082 | final ok | checks 260 states 163 
   W dead_10m fault 600s settle 10s longest {'behind': [575, -128, '128 behind']} | page ['sync live stale=False | draft complete', 'sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+25015s dead_10m 60/120: clock 121 -> 1 (room at 129; faults ['dead_10m'])
== rollback_1 at pick 7 (espn) | seat 3 | seed 1090 | final ok | checks 154 states 51 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+25455s rollback_1 1/6: clock 8 -> 7 (room at 7; faults ['rollback_1'])
== rollback_1 at pick 64 (espn) | seat 4 | seed 1091 | final ok | checks 154 states 51 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+26510s rollback_1 1/6: clock 65 -> 64 (room at 64; faults ['rollback_1'])
== rollback_1 at pick 120 (espn) | seat 5 | seed 1092 | final ok | checks 154 states 51 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+27560s rollback_1 1/6: clock 121 -> 120 (room at 120; faults ['rollback_1'])
== rollback_5 at pick 7 (espn) | seat 5 | seed 1100 | final ok | checks 158 states 53 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 7 picks vs room 2; first difference at pick 3: cockpit (3, '6786', 3) room None; extra ['12507', '4034', '6786', '9493'] missing []; clock off by +5"]} | page ['sync live stale=False | draft drafting']
   REW t+27775s rollback_5 3/6: clock 8 -> 3 (room at 3; faults ['rollback_5'])
== rollback_5 at pick 64 (espn) | seat 6 | seed 1101 | final ok | checks 158 states 51 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 64 picks vs room 59; first difference at pick 60: cockpit (60, '5927', 5) room None; extra ['12519', '2216', '5927', '7553'] missing []; clock off by +5"]} | page ['sync live stale=False | draft drafting']
   REW t+28850s rollback_5 3/6: clock 65 -> 60 (room at 60; faults ['rollback_5'])
== rollback_5 at pick 120 (espn) | seat 7 | seed 1102 | final ok | checks 158 states 54 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 120 picks vs room 115; first difference at pick 116: cockpit (116, '8136', 4) room None; extra ['11624', '5022', '8126', '8136'] missing []; clock off b"]} | page ['sync live stale=False | draft drafting']
   REW t+29920s rollback_5 3/6: clock 121 -> 116 (room at 116; faults ['rollback_5'])
== pause at pick 7 (espn) | seat 7 | seed 1110 | final ok | checks 172 states 69 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== pause at pick 64 (espn) | seat 8 | seed 1111 | final ok | checks 172 states 62 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== pause at pick 120 (espn) | seat 1 | seed 1112 | final ok | checks 172 states 63 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== older_1 at pick 7 (espn) | seat 1 | seed 1120 | final ok | checks 149 states 41 
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+32720s older_1: clock 9 -> 8 (room at 9; faults ['older_1'])
== older_1 at pick 64 (espn) | seat 2 | seed 1121 | final ok | checks 149 states 46 
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+33750s older_1: clock 66 -> 65 (room at 66; faults ['older_1'])
== older_1 at pick 120 (espn) | seat 3 | seed 1122 | final ok | checks 149 states 47 
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+34775s older_1: clock 122 -> 121 (room at 122; faults ['older_1'])
== older_3 at pick 7 (espn) | seat 3 | seed 1130 | final ok | checks 149 states 48 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== older_3 at pick 64 (espn) | seat 4 | seed 1131 | final ok | checks 149 states 48 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== older_3 at pick 120 (espn) | seat 5 | seed 1132 | final ok | checks 149 states 48 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== hand_race at pick 7 (espn) | seat 5 | seed 1140 | final ok | checks 148 states 47 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== hand_race at pick 64 (espn) | seat 6 | seed 1141 | final ok | checks 148 states 47 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== hand_race at pick 120 (espn) | seat 7 | seed 1142 | final ok | checks 148 states 45 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== full_disk at pick 7 (espn) | seat 7 | seed 1150 | final ok | checks 168 states 67 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== full_disk at pick 64 (espn) | seat 8 | seed 1151 | final ok | checks 168 states 62 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== full_disk at pick 120 (espn) | seat 1 | seed 1152 | final ok | checks 168 states 63 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
```

**Output: (4) mixed nights, seeds 1–50** (`summ.py out-mixed-1.jsonl out-mixed-2.jsonl out-mixed-21.jsonl out-mixed-31.jsonl out-mixed-41.jsonl`)

```
== mixed seed 1: sleeper seat 8 empty_10m@120, restart_down@131 | seat 8 | seed 1 | final ok | checks 343 states 205 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting', 'sync starting stale=False | draft drafting']
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== mixed seed 2: sleeper seat 5 restart_down@48, short@176 | seat 5 | seed 2 | final ok | checks 254 states 97 | mirror
   W restart_down fault 120s settle 10s longest {} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+2735s short 3/4: clock 177 -> 173 (room at 177; faults ['short'])
== mixed seed 3: sleeper seat 10 short@126, older_1@165 | seat 10 | seed 3 | final ok | checks 230 states 55 | mirror
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+3605s short 3/4: clock 127 -> 123 (room at 127; faults ['short'])
   REW t+3825s older_1: clock 167 -> 166 (room at 167; faults ['older_1'])
== mixed seed 4: sleeper seat 2 restart_down@28, hand_race@44, rollback_1@127 | seat 2 | seed 4 | final ok | checks 255 states 100 | mirror
   W restart_down fault 120s settle 10s longest {} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+4855s rollback_1 1/6: clock 128 -> 127 (room at 127; faults ['rollback_1'])
== mixed seed 5: espn seat 1 restart@36, older_3@88, no_detail_10m@104 | seat 1 | seed 5 | final ok | checks 257 states 165 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W no_detail_10m fault 600s settle 10s longest {'behind': [575, -124, '124 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+6205s no_detail_10m 60/120: clock 105 -> 1 (room at 115; faults ['no_detail_10m'])
== mixed seed 6: sleeper seat 10 full_disk@5, empty_10m@42, restart@174 | seat 10 | seed 6 | final ok | checks 368 states 190 | mirror
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== mixed seed 7: espn seat 2 older_1@11, rollback_5@14 | seat 2 | seed 7 | final ok | checks 161 states 56 | mirror
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 14 picks vs room 9; first difference at pick 10: cockpit (10, '9488', 7) room None; extra ['6794', '8130', '8138', '9224'] missing []; clock off by +5"]} | page ['sync live stale=False | draft drafting']
   REW t+8420s older_1: clock 13 -> 12 (room at 13; faults ['older_1'])
   REW t+8455s rollback_5 3/6: clock 15 -> 10 (room at 10; faults ['rollback_5'])
== mixed seed 8: sleeper seat 3 rollback_1@16, empty_1@26, empty_2m@185 | seat 3 | seed 8 | final ok | checks 255 states 99 | mirror
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_2m fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+9245s rollback_1 1/6: clock 17 -> 16 (room at 16; faults ['rollback_1'])
== mixed seed 9: espn seat 6 dead_10m@5, empty_1@91, hand_race@115 | seat 6 | seed 9 | final ok | checks 253 states 165 
   W dead_10m fault 600s settle 10s longest {'behind': [575, -25, '25 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+10740s dead_10m 60/120: clock 6 -> 1 (room at 16; faults ['dead_10m'])
== mixed seed 10: sleeper seat 5 rollback_5@57, older_1@123, restart@130 | seat 5 | seed 10 | final ok | checks 239 states 81 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 57 picks vs room 52; first difference at pick 53: cockpit (53, '12481', 8) room None; extra ['12481', '12519', '7543', '7588'] missing []; clock off by "]} | page ['sync live stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   REW t+11980s rollback_5 3/6: clock 58 -> 53 (room at 53; faults ['rollback_5'])
   REW t+12365s older_1: clock 125 -> 124 (room at 125; faults ['older_1'])
== mixed seed 11: espn seat 8 hand_race@28, dead_10m@29, older_3@80 | seat 8 | seed 11 | final ok | checks 253 states 163 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W dead_10m fault 600s settle 10s longest {'behind': [575, -50, '50 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+480s dead_10m 60/120: clock 31 -> 1 (room at 41; faults ['dead_10m'])
== mixed seed 12: espn seat 5 pause@6, empty_1@52, no_detail_1@66 | seat 5 | seed 12 | final ok | checks 178 states 75 
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 13: espn seat 3 short@23, rollback_5@33, empty_2m@90 | seat 3 | seed 13 | final ok | checks 193 states 85 | mirror
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 33 picks vs room 28; first difference at pick 29: cockpit (29, '8155', 4) room None; extra ['12514', '8130', '8137', '8155'] missing []; clock off by +5"]} | page ['sync live stale=False | draft drafting']
   W empty_2m fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+2305s short 3/4: clock 24 -> 20 (room at 24; faults ['short'])
   REW t+2385s rollback_5 3/6: clock 34 -> 29 (room at 29; faults ['rollback_5'])
== mixed seed 14: sleeper seat 2 empty_10m@70, hand_race@79 | seat 2 | seed 14 | final ok | checks 322 states 182 
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 15: sleeper seat 4 pause@14, hand_race@45 | seat 4 | seed 15 | final ok | checks 246 states 92 | mirror
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft paused']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 16: espn seat 7 full_disk@5, empty_10m@34, no_detail_1@62 | seat 7 | seed 16 | final ok | checks 273 states 183 
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 17: espn seat 5 pause@74, empty_10m@95, empty_1@103 | seat 5 | seed 17 | final ok | checks 297 states 189 | mirror
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 18: sleeper seat 4 older_3@66, rollback_5@90 | seat 4 | seed 18 | final ok | checks 233 states 77 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 90 picks vs room 85; first difference at pick 86: cockpit (86, '12545', 6) room None; extra ['12489', '12545', '13269', '5927'] missing []; clock off by"]} | page ['sync live stale=False | draft drafting']
   REW t+9170s rollback_5 3/6: clock 91 -> 86 (room at 86; faults ['rollback_5'])
== mixed seed 19: sleeper seat 9 pause@93, empty_2m@105 | seat 9 | seed 19 | final ok | checks 270 states 112 | mirror
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft paused']
   W empty_2m fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 20: sleeper seat 1 older_3@48, full_disk@88, restart_down@151 | seat 1 | seed 20 | final ok | checks 270 states 99 | mirror
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W restart_down fault 120s settle 10s longest {} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== mixed seed 21: sleeper seat 8 hand_race@60, rollback_1@77, older_3@127 | seat 8 | seed 21 | final ok | checks 231 states 78 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+420s rollback_1 1/6: clock 78 -> 77 (room at 77; faults ['rollback_1'])
== mixed seed 22: sleeper seat 2 restart@52, older_1@119 | seat 2 | seed 22 | final ok | checks 227 states 71 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+1805s older_1: clock 121 -> 120 (room at 121; faults ['older_1'])
== mixed seed 23: espn seat 7 restart@44, rollback_1@59 | seat 7 | seed 23 | final ok | checks 160 states 57 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+2630s rollback_1 1/6: clock 60 -> 59 (room at 59; faults ['rollback_1'])
== mixed seed 24: espn seat 2 no_detail_1@26, empty_1@29 | seat 2 | seed 24 | final ok | checks 152 states 49 
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 25: espn seat 8 no_detail_1@44, hand_race@86 | seat 8 | seed 25 | final ok | checks 151 states 41 | mirror
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
== mixed seed 26: sleeper seat 3 rollback_1@19, older_1@144 | seat 3 | seed 26 | final ok | checks 229 states 74 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+4715s rollback_1 1/6: clock 20 -> 19 (room at 19; faults ['rollback_1'])
   REW t+5385s older_1: clock 146 -> 145 (room at 146; faults ['older_1'])
== mixed seed 27: espn seat 6 rollback_1@13, empty_2m@37, restart_down@110 | seat 6 | seed 27 | final ok | checks 207 states 102 | mirror
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_2m fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W restart_down fault 120s settle 10s longest {} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   REW t+5830s rollback_1 1/6: clock 14 -> 13 (room at 13; faults ['rollback_1'])
== mixed seed 28: sleeper seat 4 pause@50, older_1@187 | seat 4 | seed 28 | final ok | checks 247 states 92 | mirror
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft paused']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+7825s older_1: clock 189 -> 188 (room at 189; faults ['older_1'])
== mixed seed 29: sleeper seat 7 older_1@27, full_disk@93, empty_10m@135 | seat 7 | seed 29 | final ok | checks 365 states 207 | mirror
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   REW t+8130s older_1: clock 29 -> 28 (room at 29; faults ['older_1'])
== mixed seed 30: espn seat 7 no_detail_1@11, empty_10m@55 | seat 7 | seed 30 | final ok | checks 251 states 161 
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== mixed seed 31: sleeper seat 2 restart_down@16, rollback_1@40, empty_1@180 | seat 2 | seed 31 | final ok | checks 252 states 97 
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+335s rollback_1 1/6: clock 41 -> 40 (room at 40; faults ['rollback_1'])
== mixed seed 32: sleeper seat 8 empty_1@65, empty_10m@183 | seat 8 | seed 32 | final ok | checks 343 states 181 | mirror
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft complete', 'sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== mixed seed 33: sleeper seat 9 empty_10m@141, rollback_5@171 | seat 9 | seed 33 | final ok | checks 352 states 190 | mirror
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 171 picks vs room 166; first difference at pick 167: cockpit (167, '8266', 7) room None; extra ['12501', '3257', '8134', '8266'] missing []; clock off b"]} | page ['sync live stale=False | draft drafting']
   REW t+4285s rollback_5 3/6: clock 172 -> 167 (room at 167; faults ['rollback_5'])
== mixed seed 34: espn seat 6 no_detail_10m@8, hand_race@54 | seat 6 | seed 34 | final ok | checks 250 states 162 
   W no_detail_10m fault 600s settle 10s longest {'behind': [575, -28, '28 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+4905s no_detail_10m 60/120: clock 9 -> 1 (room at 19; faults ['no_detail_10m'])
== mixed seed 35: espn seat 7 rollback_5@24, older_3@41 | seat 7 | seed 35 | final ok | checks 161 states 58 
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 24 picks vs room 19; first difference at pick 20: cockpit (20, '9224', 4) room None; extra ['10229', '5859', '8112', '8137'] missing []; clock off by +5"]} | page ['sync live stale=False | draft drafting']
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+5950s rollback_5 3/6: clock 25 -> 20 (room at 20; faults ['rollback_5'])
== mixed seed 36: espn seat 2 restart@41, older_1@106 | seat 2 | seed 36 | final ok | checks 155 states 53 | mirror
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+7185s older_1: clock 108 -> 107 (room at 108; faults ['older_1'])
== mixed seed 37: sleeper seat 2 older_3@117, short@140 | seat 2 | seed 37 | final ok | checks 227 states 71 
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+8120s short 3/4: clock 141 -> 137 (room at 141; faults ['short'])
== mixed seed 38: espn seat 1 empty_2m@52, restart_down@64, short@94 | seat 1 | seed 38 | final ok | checks 197 states 95 
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+9230s short 3/4: clock 95 -> 91 (room at 95; faults ['short'])
== mixed seed 39: sleeper seat 1 rollback_1@61, restart@106, empty_2m@149 | seat 1 | seed 39 | final ok | checks 254 states 81 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W empty_2m fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+9815s rollback_1 1/6: clock 62 -> 61 (room at 61; faults ['rollback_1'])
== mixed seed 40: espn seat 4 no_detail_10m@86, empty_10m@90 | seat 4 | seed 40 | final ok | checks 470 states 364 | mirror
   W no_detail_10m fault 600s settle 10s longest {'wrong': [305, -86, "cockpit 10 picks vs room 96; first difference at pick 1: cockpit (1, '4037', 1) room (1, '9221', 1); extra [] missing ['10229', '10232', '10859', '11560']; cloc"]} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
   REW t+11500s no_detail_10m 60/120: clock 97 -> 11 (room at 97; faults ['no_detail_10m'])
== mixed seed 41: espn seat 5 no_detail_10m@41, empty_1@78, no_detail_1@93 | seat 5 | seed 41 | final ok | checks 354 states 254 | mirror
   W no_detail_10m fault 600s settle 10s longest {'wrong': [305, -41, "cockpit 10 picks vs room 51; first difference at pick 1: cockpit (1, '6790', 1) room (1, '8138', 1); extra [] missing ['10229', '11584', '11604', '11632']; cloc"]} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+525s no_detail_10m 60/120: clock 52 -> 11 (room at 52; faults ['no_detail_10m'])
== mixed seed 42: sleeper seat 3 hand_race@62, empty_10m@67 | seat 3 | seed 42 | final ok | checks 322 states 181 
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {'behind': [575, -20, '20 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== mixed seed 43: sleeper seat 2 hand_race@99, empty_1@176, rollback_5@183 | seat 2 | seed 43 | final ok | checks 235 states 78 | mirror
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 183 picks vs room 178; first difference at pick 179: cockpit (179, '10917', 2) room None; extra ['10917', '2393', '3257', '6183'] missing []; clock off "]} | page ['sync live stale=False | draft drafting']
   REW t+3855s rollback_5 3/6: clock 184 -> 179 (room at 179; faults ['rollback_5'])
== mixed seed 44: espn seat 1 short@33, no_detail_1@42 | seat 1 | seed 44 | final ok | checks 158 states 49 | mirror
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   W no_detail_1 fault 5s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+4255s short 3/4: clock 34 -> 30 (room at 34; faults ['short'])
== mixed seed 45: espn seat 2 full_disk@7, empty_10m@43, restart_down@48 | seat 2 | seed 45 | final ok | checks 317 states 208 | mirror
   W full_disk fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W empty_10m fault 600s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting', 'sync starting stale=False | draft drafting']
   W restart_down fault 120s settle 10s longest {} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
== mixed seed 46: sleeper seat 3 restart@63, older_1@137, hand_race@167 | seat 3 | seed 46 | final ok | checks 229 states 75 
   W restart fault 15s settle 10s longest {} | page ['sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   W hand_race fault 10s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+7025s older_1: clock 139 -> 138 (room at 139; faults ['older_1'])
== mixed seed 47: espn seat 6 older_3@63, dead_10m@78 | seat 6 | seed 47 | final ok | checks 351 states 256 | mirror
   W older_3 fault 20s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W dead_10m fault 600s settle 10s longest {'wrong': [305, -78, "cockpit 10 picks vs room 88; first difference at pick 1: cockpit (1, '7021', 1) room (1, '6786', 1); extra [] missing ['10229', '10859', '11564', '11566']; cloc"]} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+8150s dead_10m 60/120: clock 89 -> 11 (room at 89; faults ['dead_10m'])
== mixed seed 48: espn seat 7 rollback_1@29, older_1@69 | seat 7 | seed 48 | final ok | checks 157 states 54 | mirror
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W older_1 fault 10s settle 10s longest {'behind': [5, -1, '1 behind']} | page ['sync live stale=False | draft drafting']
   REW t+8850s rollback_1 1/6: clock 30 -> 29 (room at 29; faults ['rollback_1'])
   REW t+9095s older_1: clock 71 -> 70 (room at 71; faults ['older_1'])
== mixed seed 49: sleeper seat 1 rollback_1@17, restart_down@135, short@146 | seat 1 | seed 49 | final ok | checks 255 states 82 
   W rollback_1 fault 30s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W restart_down fault 120s settle 10s longest {'behind': [95, -4, '4 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   W short fault 20s settle 10s longest {'behind': [10, -4, '4 behind']} | page ['sync live stale=False | draft drafting']
   REW t+9575s rollback_1 1/6: clock 18 -> 17 (room at 17; faults ['rollback_1'])
   REW t+10380s short 3/4: clock 147 -> 143 (room at 147; faults ['short'])
== mixed seed 50: espn seat 6 pause@65, rollback_5@93, empty_2m@103 | seat 6 | seed 50 | final ok | checks 210 states 103 | mirror
   W pause fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   W rollback_5 fault 30s settle 10s longest {'wrong': [10, 5, "cockpit 93 picks vs room 88; first difference at pick 89: cockpit (89, '10236', 8) room None; extra ['10236', '11586', '12533', '13281'] missing []; clock off b"]} | page ['sync live stale=False | draft drafting']
   W empty_2m fault 120s settle 10s longest {} | page ['sync live stale=False | draft drafting']
   REW t+11365s rollback_5 3/6: clock 94 -> 89 (room at 89; faults ['rollback_5'])
```

### `overlap.py`

```python
"""Faults that overlap rather than follow each other (the mixed nights run them in sequence)."""
from __future__ import annotations

import sys
import rig
from rig import CLOCK, Night, NAME
from nights import open_draft, clean_to, finish, slow_polls, mirror, emit, FullDisk


def window(n: Night, name: str, t0: float) -> None:
    for i in range(24):
        k, _ = rig.classify([(p.pick_no, p.player_id, p.draft_slot) for p in n.cp.svc.session.effective_picks()], n.room.truth())
        if k == "ok" and i >= 2: break
        n.poll(f"after {name} {i + 1}", full=True)
    n.windows.append((name, t0, t0, CLOCK.now))


def full_disk_restart(plat: str) -> dict:
    """The disk fills; the feed then dies; Eric mirrors three picks by hand; the pod restarts while the
    disk is still full; the disk frees; the feed returns."""
    n = Night(plat, 3, 6001 + (plat == "espn"), f"{plat}: full disk, feed down, 3 hand picks, restart while full")
    open_draft(n); clean_to(n, 50); t0 = CLOCK.now; n.active_faults.add("full disk + down + restart")
    fd = FullDisk(n); fd.on()
    slow_polls(n, 6, "disk full")
    n.feed.mode = "down"
    for _ in range(3): n.room.pick(); mirror(n); n.poll("down, mirrored", full=True)
    hand_before = [p.player_id for p in n.cp.svc.session.manual_picks]
    n.restart(); n.check("restarted while the disk is full", full=True)
    hand_after = [p.player_id for p in n.cp.svc.session.manual_picks]
    slow_polls(n, 6, "down after restart")
    fd.off(); n.feed.mode = None; n.active_faults.clear()
    window(n, "full disk + down + restart", t0)
    finish(n)
    out = n.report(); out.update(hand_before_restart=hand_before, hand_after_restart=hand_after, warnings=rig.warn_lines(t0)[:6])
    n.close(); return out


def restart_in_hold(plat: str) -> dict:
    """A short list (5 fewer) for 4 polls with a restart after its second poll."""
    n = Night(plat, 4, 6111 + (plat == "espn"), f"{plat}: restart in the middle of a short-list hold")
    open_draft(n); clean_to(n, 60); t0 = CLOCK.now; n.active_faults.add("short + restart")
    n.feed.mode, n.feed.n = "short", 5
    slow_polls(n, 2, "short"); n.restart(); slow_polls(n, 4, "short after restart")
    n.feed.mode, n.feed.n = None, 0; n.active_faults.clear(); window(n, "short list with a restart inside", t0)
    finish(n); out = n.report(); n.close(); return out


def rollback_in_empty(plat: str) -> dict:
    """The feed goes empty for a minute; meanwhile the commissioner rolls back five picks."""
    n = Night(plat, 5, 6121 + (plat == "espn"), f"{plat}: rollback of 5 while the feed serves an empty list")
    open_draft(n); clean_to(n, 70); t0 = CLOCK.now; n.active_faults.add("empty + rollback 5")
    n.feed.mode = "empty"; slow_polls(n, 4, "empty"); n.room.rollback(5); slow_polls(n, 8, "empty, rolled back")
    n.feed.mode = None; n.active_faults.clear(); window(n, "rollback of 5 inside an empty list", t0)
    finish(n); out = n.report(); n.close(); return out


def dead_mirror_reset() -> dict:
    """ESPN: 60 picks synced, then the all-placeholder pre-draft body for 8 minutes while Eric mirrors."""
    n = Night("espn", 6, 6031, "espn: dead body for 8 min after pick 60, mirrored by hand, then the feed returns")
    open_draft(n); clean_to(n, 60); t0 = CLOCK.now; n.active_faults.add("dead 8 min, mirrored")
    n.mirror = True; n.feed.mode = "dead"
    slow_polls(n, 96, "dead", hand=True)
    n.feed.mode = None; n.active_faults.clear(); window(n, "dead body 8 min, mirrored by hand", t0)
    finish(n); out = n.report(); n.close(); return out


def restart_in_reset_run() -> dict:
    """ESPN: a body without draftDetail for 8 minutes with a restart after 4 minutes."""
    n = Night("espn", 2, 6041, "espn: no draftDetail for 8 min, restart at 4 min")
    open_draft(n); clean_to(n, 40); t0 = CLOCK.now; n.active_faults.add("no_detail + restart")
    n.feed.mode = "no_detail"; slow_polls(n, 48, "no_detail"); n.restart(); slow_polls(n, 48, "no_detail after restart")
    n.feed.mode = None; n.active_faults.clear(); window(n, "no draftDetail 8 min, restart at 4", t0)
    finish(n); out = n.report(); n.close(); return out


if __name__ == "__main__":
    which = sys.argv[1]
    if which == "a":
        for p in ("sleeper", "espn"): emit(full_disk_restart(p))
        emit(dead_mirror_reset()); emit(restart_in_reset_run())
    else:
        for p in ("sleeper", "espn"): emit(restart_in_hold(p)); emit(rollback_in_empty(p))
```

**Output: (4) overlapping faults** (`summ.py out-overlap-a.jsonl out-overlap-b.jsonl`)

```
== sleeper: full disk, feed down, 3 hand picks, restart while full | seat 3 | seed 6001 | final ok | checks 234 states 80 
   W full disk + down + restart fault 0s settle 85s longest {'behind': [35, -5, '5 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync stale stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   REW t+315s restarted while the disk is full: clock 55 -> 51 (room at 55; faults ['full disk + down + restart'])
== espn: full disk, feed down, 3 hand picks, restart while full | seat 3 | seed 6002 | final ok | checks 162 states 60 
   W full disk + down + restart fault 0s settle 85s longest {'behind': [35, -5, '5 behind']} | page ['sync failing stale=False | draft drafting', 'sync live stale=False | draft drafting', 'sync stale stale=False | draft drafting', 'sync starting stale=False | draft drafting']
   REW t+1465s restarted while the disk is full: clock 55 -> 51 (room at 55; faults ['full disk + down + restart'])
== espn: dead body for 8 min after pick 60, mirrored by hand, then the feed returns | seat 6 | seed 6031 | final ok | checks 292 states 191 
   W dead body 8 min, mirrored by hand fault 0s settle 490s longest {'wrong': [185, -60, "cockpit 10 picks vs room 70; first difference at pick 1: cockpit (1, '11631', 1) room (1, '6786', 1); extra [] missing ['10229', '11564', '11584', '11604']; clo"]} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft', 'sync live stale=True | draft drafting']
   REW t+2560s dead 60/96: clock 71 -> 11 (room at 71; faults ['dead 8 min, mirrored'])
== espn: no draftDetail for 8 min, restart at 4 min | seat 2 | seed 6041 | final ok | checks 228 states 137 
   W no draftDetail 8 min, restart at 4 fault 0s settle 490s longest {'behind': [455, -16, '16 behind']} | page ['sync live stale=False | draft drafting', 'sync live stale=True | draft drafting']
== sleeper: restart in the middle of a short-list hold | seat 4 | seed 6111 | final ok | checks 226 states 70 
   W short list with a restart inside fault 0s settle 40s longest {'behind': [10, -5, '5 behind']} | page ['sync live stale=False | draft drafting']
   REW t+345s short after restart 3/4: clock 61 -> 56 (room at 61; faults ['short + restart'])
== sleeper: rollback of 5 while the feed serves an empty list | seat 5 | seed 6121 | final ok | checks 237 states 78 
   W rollback of 5 inside an empty list fault 0s settle 75s longest {'wrong': [50, 5, "cockpit 70 picks vs room 65; first difference at pick 66: cockpit (66, '8148', 6) room None; extra ['10859', '12490', '2133', '5892'] missing []; clock off by +"]} | page ['sync live stale=False | draft drafting']
   REW t+1575s after rollback of 5 inside an empty list 3: clock 71 -> 67 (room at 67; faults [])
== espn: restart in the middle of a short-list hold | seat 4 | seed 6112 | final ok | checks 154 states 51 
   W short list with a restart inside fault 0s settle 40s longest {'behind': [10, -5, '5 behind']} | page ['sync live stale=False | draft drafting']
   REW t+2660s short after restart 3/4: clock 61 -> 56 (room at 61; faults ['short + restart'])
== espn: rollback of 5 while the feed serves an empty list | seat 5 | seed 6122 | final ok | checks 165 states 61 
   W rollback of 5 inside an empty list fault 0s settle 75s longest {'wrong': [50, 5, "cockpit 70 picks vs room 65; first difference at pick 66: cockpit (66, '13279', 2) room None; extra ['11566', '12489', '13279', '7553'] missing []; clock off by"]} | page ['sync live stale=False | draft drafting']
   REW t+3530s after rollback of 5 inside an empty list 3: clock 71 -> 67 (room at 67; faults [])
```

The hand picks before and after the restart while the disk was full (`hand_before_restart` / `hand_after_restart` in the JSON lines), and the save error:

```
sleeper: full disk, feed down, 3 hand picks, restart while full {'hand_before_restart': ['8150', '6801', '7543'], 'hand_after_restart': []}
espn: full disk, feed down, 3 hand picks, restart while full {'hand_before_restart': ['6904', '4983', '11564'], 'hand_after_restart': []}
ERROR could not save draft state to /tmp/r20863/run/…/draft-state-sleeper_boyfun.json: OSError: [Errno 28] No space left on device
```

### `handnight.py`

```python
"""(2) An ESPN night mirrored wholly by hand, three typing mistakes, the feed alive at pick 60."""
from __future__ import annotations

import json, sys
import rig
from rig import CLOCK, Night, NAME
from nights import finish, slow_polls, emit


def far_player(n: Night, k: int) -> str:
    return n.room.order[2500 + k].player_id     # nobody drafts these tonight


def run(seed: int, seat: int, fix_middle_by_id: bool) -> dict:
    n = Night("espn", seat, seed, f"hand-mirrored ESPN seat {seat} seed {seed}"
              + (" (typo 2 fixed by MCP undo_taken(id))" if fix_middle_by_id else " (typo 2 fixed by three page Undos)"))
    rng = n.rng
    t1, t2, t3 = sorted(rng.sample(range(5, 52), 3))
    log = []
    n.feed.mode = "dead"
    for _ in range(3): n.poll("pre-draft")
    n.room.status = "drafting"; n.poll("opens (feed dead)", full=True)
    pending_fix = None
    while len(n.room.picks) < 60:
        n.room.pick(); k = len(n.room.picks); right = n.room.picks[-1]
        if k == t1:
            y = far_player(n, 1); n.mark(y, f"typo 1 at {k}", full=True)
            n.undo(None, "page Undo of typo 1"); n.mark(right, f"re-enter {k}", full=True)
            log.append(f"typo 1 at pick {k}: {y} typed for {right}, undone at once and re-entered")
        elif k == t2:
            y = far_player(n, 2); n.mark(y, f"typo 2 at {k}", full=True); pending_fix = (k, y)
            log.append(f"typo 2 at pick {k}: {y} typed for {right}, noticed two picks later")
        elif k == t3:
            y = far_player(n, 3); n.mark(y, f"typo 3 at {k}", full=True)
            log.append(f"typo 3 at pick {k}: {y} typed for {right}, never noticed")
        else:
            n.mark(right, f"hand {k}", full=(k % 10 == 0))
        if pending_fix and k == pending_fix[0] + 2:
            at, y = pending_fix; pending_fix = None
            if fix_middle_by_id:
                r = n.cp.tool("undo_taken", player_id=y); n.check("MCP undo_taken(typo 2)", full=True)
                n.mark(n.room.picks[at - 1], f"re-enter {at} at the end", full=True)
                log.append(f"  fixed by undo_taken({y}) then marking the right player: {r['note']}")
            else:
                for i in range(3): n.undo(None, f"page Undo {i + 1}/3")
                for m in (at, at + 1, at + 2): n.mark(n.room.picks[m - 1], f"re-enter {m}", full=True)
                log.append("  fixed by three page Undos and re-entering the three picks")
        n.poll(f"poll after pick {k}", full=(k % 10 == 0))
    st = n.cp.state()
    before = {"clock": st["clock"]["label"], "current": st["clock"]["current_pick"], "manual": len(n.cp.svc.session.manual_picks),
              "draft_status": st["draft"]["status"], "sync": st["sync"]["status"], "stale": st["sync"]["picks_stale"]}
    n.feed.mode = None                     # the feed comes alive at pick 60
    n.active_faults.add("feed alive at 60"); ta = CLOCK.now
    slow_polls(n, 36, "feed alive")        # 3 minutes at 5 s, the room picking every 30 s
    n.active_faults.clear(); n.windows.append(("feed alive at 60", ta, ta, CLOCK.now))
    finish(n)
    out = n.report()
    out.update(log=log, before_alive=before, superseded=len(n.cp.svc.session.manual_superseded),
               superseded_ids=[p.player_id for p in n.cp.svc.session.manual_superseded if p.player_id.startswith(tuple("0123456789")) and p.player_id not in n.room.picks],
               warnings=rig.warn_lines())
    n.close(); return out


if __name__ == "__main__":
    emit(run(int(sys.argv[1]) if len(sys.argv) > 1 else 2001, 5, False))
    emit(run(int(sys.argv[1]) + 1 if len(sys.argv) > 1 else 2002, 3, True))
```

**Output: (2) ESPN mirrored by hand** (`summ.py out-hand.jsonl`)

```
== hand-mirrored ESPN seat 5 seed 2001 (typo 2 fixed by three page Undos) | seat 5 | seed 2001 | final ok | checks 244 states 118 
   W feed alive at 60 fault 0s settle 180s longest {'wrong': [30, 1, "cockpit 61 picks vs room 60; first difference at pick 61: cockpit (61, '2583', 4) room None; extra ['2583'] missing []; clock off by +1"]} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft']
   EP(no fault) wrong 0 1 cockpit 6 picks vs room 6; first difference at pick 6: cockpit (6, '2578', 6) room (6, '9493', 6); extra ['2578'] missing ['9493']; clock off by +0
   EP(no fault) behind 0 1 1 behind
   EP(no fault) wrong 10 7 cockpit 28 picks vs room 30; first difference at pick 28: cockpit (28, '2580', 5) room (28, '10229', 5); extra ['2580'] missing ['10229', '7588', '813
   EP(no fault) behind 0 3 3 behind
   REW t+45s page Undo of typo 1: clock 7 -> 6 (room at 7; faults [])
   REW t+165s page Undo 1/3: clock 31 -> 30 (room at 31; faults [])
   REW t+165s page Undo 2/3: clock 30 -> 29 (room at 31; faults [])
   REW t+165s page Undo 3/3: clock 29 -> 28 (room at 31; faults [])
   log ["typo 1 at pick 6: 2578 typed for 9493, undone at once and re-entered", "typo 2 at pick 28: 2580 typed for 10229, noticed two picks later", "  fixed by three page Undos and re-entering the three picks", "typo 3 at pick 42: 2583 typed for 12481, never noticed"]
   before_alive {"clock": "R8.4", "current": 61, "manual": 60, "draft_status": "pre_draft", "sync": "live", "stale": false}
== hand-mirrored ESPN seat 3 seed 2002 (typo 2 fixed by MCP undo_taken(id)) | seat 3 | seed 2002 | final ok | checks 240 states 117 
   W feed alive at 60 fault 0s settle 180s longest {'wrong': [30, -1, "cockpit 38 picks vs room 39; first difference at pick 37: cockpit (37, '6801', 5) room (37, '4881', 5); extra [] missing ['4881']; clock off by -1"]} | page ['sync live stale=False | draft drafting', 'sync live stale=False | draft pre_draft']
   EP(no fault) wrong 0 1 cockpit 5 picks vs room 5; first difference at pick 5: cockpit (5, '2578', 5) room (5, '6813', 5); extra ['2578'] missing ['6813']; clock off by +0
   EP(no fault) behind 0 1 1 behind
   REW t+920s page Undo of typo 1: clock 6 -> 5 (room at 6; faults [])
   REW t+1090s MCP undo_taken(typo 2): clock 40 -> 39 (room at 40; faults [])
   log ["typo 1 at pick 5: 2578 typed for 6813, undone at once and re-entered", "typo 2 at pick 37: 2580 typed for 4881, noticed two picks later", "  fixed by undo_taken(2580) then marking the right player: 2580 is available again", "typo 3 at pick 51: 2583 typed for 5892, never noticed"]
   before_alive {"clock": "R8.4", "current": 61, "manual": 60, "draft_status": "pre_draft", "sync": "live", "stale": false}
```

### `tools.py`

```python
"""(5) The MCP tools on the clock at every fifth pick of a clean night: do they agree?"""
from __future__ import annotations

import sys
import rig
from rig import CLOCK, Night, NAME, my_numbers, snake_seat
from nights import open_draft, emit


def misspell(name: str) -> str:
    s = name.split()[-1]
    if len(s) < 4: return name + "zq"
    i = len(s) // 2
    return name.replace(s, s[:i - 1] + s[i] + s[i - 1] + s[i + 1:] + "x")


def run(plat: str, seat: int, seed: int) -> dict:
    n = Night(plat, seat, seed, f"tools {plat} seat {seat}")
    open_draft(n)
    bad: list[str] = []; calls = 0
    name_of = NAME[plat]
    def need(cond, msg):
        if not cond: bad.append(f"pick {len(n.room.picks) + 1}: {msg}")
    while n.room.status != "complete":
        n.room.pick(); n.poll(f"pick {len(n.room.picks)}")
        k = len(n.room.picks)
        if k % 5 or k >= n.room.total: continue
        truth = n.room.truth(); taken = {p for _, p, _ in truth}
        cur = k + 1; mine = my_numbers(seat, n.room.teams, n.room.rounds)
        nxt = next((m for m in mine if m >= cur), None)
        until = None if nxt is None else nxt - cur
        horizon = next((m for m in mine if m >= cur + 1), None)
        rivals = None if horizon is None else horizon - cur - (1 if until == 0 else 0)
        ds = n.cp.tool("draft_status"); rec = n.cp.tool("recommend", limit=5)
        ba = n.cp.tool("best_available", limit=10); rp = n.cp.tool("recent_picks", limit=12)
        st = n.cp.state(); calls += 4
        need((ds["current_pick"], ds["on_the_clock_slot"], ds["my_slot"], ds["my_next_pick"], ds["picks_until_mine"],
              ds["rival_picks_before_my_next"]) == (cur, snake_seat(cur, n.room.teams), seat, nxt, until, rivals),
             f"draft_status {ds['current_pick'], ds['on_the_clock_slot'], ds['my_slot'], ds['my_next_pick'], ds['picks_until_mine'], ds['rival_picks_before_my_next']} vs model {(cur, snake_seat(cur, n.room.teams), seat, nxt, until, rivals)}")
        need(ds["i_am_on_the_clock"] == (until == 0) and ds["draft_started"] and not ds["draft_complete"], "draft_status flags")
        for key_ds, key_rec in (("picks_until_mine", "picks_until_mine"), ("rival_picks_before_my_next", "rival_picks_before_my_next"),
                                ("my_picks_remaining", "my_picks_remaining"), ("slack_picks", "slack_picks")):
            need(ds[key_ds] == rec[key_rec], f"draft_status.{key_ds} {ds[key_ds]} vs recommend.{key_rec} {rec[key_rec]}")
        need(ds["my_picks_remaining"] == sum(1 for m in mine if m >= cur), f"my_picks_remaining {ds['my_picks_remaining']}")
        recs = rec.get("recommendations") or []
        if nxt is not None: need(len(recs) > 0, "recommend returned nothing with picks left")
        need(not ({r["id"] for r in recs} & taken), "recommend offers a drafted player")
        call = (rec.get("the_call") or {}).get("pick"); page_call = (st.get("the_call") or {}).get("pick")
        need(call is None or call["id"] not in taken, "the_call names a drafted player")
        need((call or {}).get("id") == (page_call or {}).get("id"),
             f"MCP the_call {(call or {}).get('id')} vs page the_call {(page_call or {}).get('id')}")
        players = ba["players"]
        need(not ({p["id"] for p in players} & taken), "best_available offers a drafted player")
        top = n.cp.svc.view().ranked[0].entry.player_id
        need(players[0]["id"] == top, f"best_available top {players[0]['id']} vs board top {top}")
        by_id = {p["id"]: p for p in players}
        for r in recs:
            if r["id"] in by_id:
                for f in ("survival_pct", "grab_now", "fills_a_need", "effective_score", "survives_by"):
                    need(r[f] == by_id[r["id"]][f], f"recommend vs best_available {r['id']} {f}: {r[f]} vs {by_id[r['id']][f]}")
        # lookups
        drafted_n, drafted_id, drafted_seat = truth[n.rng.randrange(len(truth))]
        avail = players[n.rng.randrange(min(5, len(players)))]
        lk_d = n.cp.tool("player_lookup", name=name_of[drafted_id])
        rows = [d for d in lk_d["already_drafted"] if d["id"] == drafted_id]
        need(rows and rows[0]["pick_no"] == drafted_n and rows[0]["by_slot"] == drafted_seat,
             f"lookup of drafted {name_of[drafted_id]} -> {lk_d.get('already_drafted')[:2]} (truth pick {drafted_n} seat {drafted_seat})")
        need(drafted_id not in {m["id"] for m in lk_d.get("matches") or []}, "lookup lists a drafted player as a match")
        lk_a = n.cp.tool("player_lookup", name=avail["name"])
        m = [x for x in lk_a.get("matches") or [] if x["id"] == avail["id"]]
        need(lk_a["found"] and m, f"lookup of available {avail['name']} not found")
        if m:
            for f in ("survival_pct", "grab_now", "fills_a_need", "effective_score", "survives_by", "vorp_rank"):
                need(m[0][f] == avail[f], f"lookup vs best_available {avail['id']} {f}: {m[0][f]} vs {avail[f]}")
        typo = misspell(avail["name"]); lk_t = n.cp.tool("player_lookup", name=typo)
        claims_drafted = "already been drafted" in (lk_t.get("message") or "")
        need(not claims_drafted or lk_t["already_drafted"], f"misspelled {typo!r}: {lk_t.get('message')}")
        need(not any(x["id"] in taken for x in lk_t.get("matches") or []), f"misspelled {typo!r} matched a drafted player")
        two = [p for p in players[:6] if p["id"] != avail["id"]][:1] + [avail]
        cmp_ = n.cp.tool("compare", names=[p["name"] for p in two]); calls += 4
        got = {p["id"]: p for p in cmp_["players"]}
        for p in two:
            if p["id"] in got:
                for f in ("survival_pct", "grab_now", "fills_a_need", "effective_score", "survives_by"):
                    need(got[p["id"]][f] == p[f], f"compare vs best_available {p['id']} {f}: {got[p['id']][f]} vs {p[f]}")
            else:
                need(any(c["chosen"]["id"] != p["id"] for c in cmp_["chosen_among"] if c["asked"] == p["name"]),
                     f"compare dropped {p['name']} ({cmp_['not_available']}, {cmp_['chosen_among'][:1]})")
        want = [(no, pid, s) for no, pid, s in reversed(truth[-12:])]
        gotp = [(r["pick_no"], r["name"], r["slot"], r["mine"]) for r in rp["picks"]]
        need(gotp == [(no, name_of.get(pid, pid), s, s == seat) for no, pid, s in want], "recent_picks vs the room")
        if n.rng.random() < 0.04: bad.append(f"(sample at pick {cur}) the_call {call and call['name']} | recommend {[r['name'] for r in recs[:3]]} | lookup typo {typo!r}: {lk_t.get('message')}")
    for _ in range(13): n.poll("after")
    ds = n.cp.tool("draft_status"); rec = n.cp.tool("recommend")
    end = {"draft_complete": ds["draft_complete"], "recommend": len(rec["recommendations"]), "message": rec.get("message"),
           "the_call": rec["the_call"].get("pick")}
    out = n.report(); out.update(tool_calls=calls, disagreements=bad, end=end); n.close(); return out


if __name__ == "__main__":
    emit(run("sleeper", 7, 3001))
    emit(run("espn", 2, 3002))
```

**Output: (5) the tools** (`summ.py out-tools.jsonl`). Lines starting `(sample …)` are random samples of the answers, not disagreements. Apart from them both nights had `disagreements: []` (`tool_calls` 312 and 200)

```
== tools sleeper seat 7 | seat 7 | seed 3001 | final ok | checks 217 states 1 
   disagreements ["(sample at pick 46) the_call Tetairoa McMillan | recommend ['Tetairoa McMillan', 'Jack Campbell', 'DeVonta Smith'] | lookup typo 'Ladd McCnokeyx': 'Ladd McCnokeyx' matched nobody on the board or among the picks made -- check the spelling.", "(sample at pick 176) the_call Jonah Coleman | recommend ['Jonah Coleman', 'Brandon Aubrey', \"Ka'imi Fairbairn\"] | lookup typo \"Ka'imi Faibrairnx\": \"Ka'imi Faibrairnx\" matched nobody on the board or among the picks made -- check the spelling."]
   end {"draft_complete": true, "recommend": 0, "message": "I have no pick left in this draft, so there is nothing to recommend.", "the_call": null}
== tools espn seat 2 | seat 2 | seed 3002 | final ok | checks 145 states 1 
   disagreements ["(sample at pick 6) the_call Bijan Robinson | recommend ['Bijan Robinson', 'Jonathan Taylor', 'James Cook'] | lookup typo 'James Cookx': 'James Cookx' matched nobody on the board or among the picks made -- check the spelling."]
   end {"draft_complete": true, "recommend": 0, "message": "I have no pick left in this draft, so there is nothing to recommend.", "the_call": null}
```

### `handover.py`

```python
"""(6) The hand-over: a rehearsal draft then the real one in the same folder; a 2026 file met by
a config with season = 2027 (a temporary copy of the TOML)."""
from __future__ import annotations

import json, random, sys, tempfile
from pathlib import Path
import rig
from rig import CLOCK, Night, Room, CFG, Cockpit, REPO
from nights import open_draft, finish, clean_to, mirror, emit
from audible.config import load_league


def asides(n: Night) -> list[str]:
    return sorted(p.name for p in n.state_dir.glob("*.aside-*"))


def first_look(n: Night, tag: str) -> dict:
    st = n.cp.state()
    return {"when": tag, "draft": st["draft"]["status"], "draft_id": st["draft"]["id"],
            "clock": st["clock"]["label"], "picks": len(n.cp.svc.session.picks), "hand": len(n.cp.svc.session.manual_picks),
            "complete": st["clock"]["complete"], "my_slot": st["clock"]["my_slot"], "asides": asides(n)}


def sleeper_rehearsal() -> dict:
    n = Night("sleeper", 6, 4001, "Sleeper: rehearsal --draft-id R --slot 3, then the real draft")
    other = Room("sleeper", 3, random.Random(9))
    other.status = "drafting"
    while other.status != "complete": other.pick()
    f = n.feed
    f.other_drafts["R"] = {
        "draft": {"draft_id": "R", "type": "snake", "status": "complete", "settings": {"rounds": 20},
                  "draft_order": {"x1": 3}, "slot_to_roster_id": {}},
        "picks": [{"player_id": p, "pick_no": i, "round": (i - 1) // 10 + 1, "draft_slot": other.seat_of(i)}
                  for i, p in enumerate(other.picks, start=1)]}
    n.restart(draft_id="R", slot=3)
    for _ in range(3): CLOCK.advance(5); n.cp.svc.poll_once()
    looks = [first_look(n, "rehearsal")]
    n.restart()                                    # draft night: no --draft-id, no --slot
    looks.append(first_look(n, "draft night, restored, before any poll"))
    n.last_current = None
    n.poll("draft night first poll", full=True)
    looks.append(first_look(n, "draft night after the first poll"))
    open_draft(n); finish(n)
    out = n.report(); out.update(looks=looks, asides=asides(n), warnings=rig.warn_lines()); n.close(); return out


def espn_rehearsal(feed_alive: bool) -> dict:
    n = Night("espn", 4, 4002 + feed_alive, f"ESPN: a mock mirrored by hand in the cockpit, then the real draft "
              f"({'feed delivers' if feed_alive else 'feed dead, mirrored by hand'})")
    mock = n.room; n.feed.mode = "dead"
    for _ in range(2): n.poll("league pre-draft, rehearsal")
    mock.status = "drafting"
    for _ in range(24):
        mock.pick(); n.mark(mock.picks[-1], f"mock {len(mock.picks)}")
    looks = [first_look(n, "end of the mock (24 picks by hand)")]
    # the real draft, days later, the same state folder; the league's own draft has not begun
    real = Room("espn", 4, random.Random(77)); n.room = real; n.feed.room = real; n.last_current = None
    n.feed.mode = None if feed_alive else "dead"
    CLOCK.advance(3 * 86400)
    n.restart()
    looks.append(first_look(n, "draft night, restored, before any poll"))
    n.poll("draft night first poll", full=True)
    looks.append(first_look(n, "draft night after the first poll"))
    for _ in range(3): n.poll("pre-draft")
    real.status = "drafting"; n.poll("opens", full=True)
    for k in range(12):
        real.pick()
        if not feed_alive: mirror(n)
        n.poll(f"pick {len(real.picks)}", full=True)
    looks.append(first_look(n, "after the real pick 12"))
    finish(n, hand=not feed_alive)
    out = n.report(); out.update(looks=looks, asides=asides(n), warnings=rig.warn_lines()); n.close(); return out


def season(plat: str) -> dict:
    n = Night(plat, 2, 4010 + (plat == "espn"), f"{plat}: a 2026 file met by a config with season = 2027")
    open_draft(n); clean_to(n, 40); n.feed.mode = "down"
    n.room.pick(); n.mark(n.room.picks[-1], "hand 41"); n.room.pick(); n.mark(n.room.picks[-1], "hand 42")
    n.feed.mode = None
    src = REPO / "leagues" / ("sleeper_boyfun.toml" if plat == "sleeper" else "espn_davis_drive.toml")
    tmp = Path(tempfile.mkdtemp(dir=rig.TMP)) / src.name
    text = src.read_text()
    assert "season = 2026" in text
    tmp.write_text(text.replace("season = 2026", "season = 2027", 1))
    cfg27 = load_league(tmp).model_copy(update={"league_id": "L1"})
    file_before = json.loads(n.cp.svc._state_path.read_text())
    real = Room(plat, 2, random.Random(88)); n.room = real; n.feed.room = real; n.last_current = None
    if plat == "sleeper": n.feed.draft_id = "D2027"
    CLOCK.advance(300 * 86400)
    n.restart(cfg=cfg27)
    looks = [{"file_before": {"season": file_before["season"], "picks": len(file_before["picks"]),
                              "hand": len(file_before["manual_picks"]), "draft_id": file_before["draft_id"]}},
             first_look(n, "2027 start, restored, before any poll")]
    n.poll("2027 first poll", full=True); looks.append(first_look(n, "2027 after the first poll"))
    open_draft(n); finish(n)
    f = json.loads(n.cp.svc._state_path.read_text())
    looks.append({"file_after": {"season": f["season"], "picks": len(f["picks"]), "draft_id": f["draft_id"]}})
    out = n.report(); out.update(looks=looks, asides=asides(n), warnings=rig.warn_lines()); n.close(); return out


if __name__ == "__main__":
    emit(sleeper_rehearsal())
    emit(espn_rehearsal(True))
    emit(espn_rehearsal(False))
    emit(season("sleeper"))
    emit(season("espn"))
```

**Output: (6) the hand-over** (`summ.py out-handover.jsonl`)

```
== Sleeper: rehearsal --draft-id R --slot 3, then the real draft | seat 6 | seed 4001 | final ok | checks 219 states 63 
   looks [{"when": "rehearsal", "draft": "complete", "draft_id": "R", "clock": "-", "picks": 200, "hand": 0, "complete": true, "my_slot": 3, "asides": []}, {"when": "draft night, restored, before any poll", "draft": "complete", "draft_id": "R", "clock": "-", "picks": 200, "hand": 0, "complete": true, "my_slot": 3, "asides": []}, {"when": "draft night after the first poll", "draft": "pre_draft", "draft_id": "D1", "clock": "R1.1", "picks": 0, "hand": 0, "complete": false, "my_slot": null, "asides": ["draft-state-sleeper_boyfun.aside-2026-R.json"]}]
   asides ["draft-state-sleeper_boyfun.aside-2026-R.json"]
== ESPN: a mock mirrored by hand in the cockpit, then the real draft (feed delivers) | seat 4 | seed 4003 | final ok | checks 173 states 60 
   EP(no fault) wrong 125 25 cockpit 24 picks vs room 0; first difference at pick 1: cockpit (1, '9221', 1) room None; extra ['11604', '12507', '12527', '3198'] missing []; clock 
   REW t+260355s pick 2: clock 25 -> 24 (room at 3; faults [])
   REW t+260365s pick 4: clock 25 -> 24 (room at 5; faults [])
   REW t+260375s pick 6: clock 25 -> 24 (room at 7; faults [])
   REW t+260385s pick 8: clock 24 -> 23 (room at 9; faults [])
   REW t+260395s pick 10: clock 24 -> 23 (room at 11; faults [])
   REW t+260405s pick 12: clock 23 -> 22 (room at 13; faults [])
   looks [{"when": "end of the mock (24 picks by hand)", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}, {"when": "draft night, restored, before any poll", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}, {"when": "draft night after the first poll", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}, {"when": "after the real pick 12", "draft": "drafting", "draft_id": "L1", "clock": "R3.6", "picks": 12, "hand": 9, "complete": false, "my_slot": 4, "asides": []}]
== ESPN: a mock mirrored by hand in the cockpit, then the real draft (feed dead, mirrored by hand) | seat 4 | seed 4002 | final wrong | checks 485 states 459 
   looks [{"when": "end of the mock (24 picks by hand)", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}, {"when": "draft night, restored, before any poll", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}, {"when": "draft night after the first poll", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}, {"when": "after the real pick 12", "draft": "pre_draft", "draft_id": "L1", "clock": "R4.8", "picks": 0, "hand": 24, "complete": false, "my_slot": 4, "asides": []}]
== sleeper: a 2026 file met by a config with season = 2027 | seat 2 | seed 4010 | final ok | checks 265 states 76 
   looks [{"file_before": {"season": 2026, "picks": 40, "hand": 2, "draft_id": "D1"}}, {"when": "2027 start, restored, before any poll", "draft": "pre_draft", "draft_id": null, "clock": "R1.1", "picks": 0, "hand": 0, "complete": false, "my_slot": null, "asides": ["draft-state-sleeper_boyfun.aside-2026-D1.json"]}, {"when": "2027 after the first poll", "draft": "pre_draft", "draft_id": "D2027", "clock": "R1.1", "picks": 0, "hand": 0, "complete": false, "my_slot": null, "asides": ["draft-state-sleeper_boyfun.aside-2026-D1.json"]}, {"file_after": {"season": 2027, "picks": 200, "draft_id": "D2027"}}]
   asides ["draft-state-sleeper_boyfun.aside-2026-D1.json"]
== espn: a 2026 file met by a config with season = 2027 | seat 2 | seed 4011 | final ok | checks 193 states 58 
   looks [{"file_before": {"season": 2026, "picks": 40, "hand": 2, "draft_id": "L1"}}, {"when": "2027 start, restored, before any poll", "draft": "pre_draft", "draft_id": null, "clock": "R1.1", "picks": 0, "hand": 0, "complete": false, "my_slot": null, "asides": ["draft-state-espn_davis_drive.aside-2026-L1.json"]}, {"when": "2027 after the first poll", "draft": "pre_draft", "draft_id": "L1", "clock": "R1.1", "picks": 0, "hand": 0, "complete": false, "my_slot": 2, "asides": ["draft-state-espn_davis_drive.aside-2026-L1.json"]}, {"file_after": {"season": 2027, "picks": 128, "draft_id": "L1"}}]
   asides ["draft-state-espn_davis_drive.aside-2026-L1.json"]
```

### `mock_then_real.py`

```python
"""ESPN: a mock mirrored by hand in the cockpit, then the real draft days later in the same state folder."""
import random, rig
from rig import CLOCK, Night, Room, NAME
n = Night("espn", 4, 5301, "mock then real")
mock = n.room; n.feed.mode = "dead"                      # the league itself is still pre-draft
n.poll("pre"); mock.status = "drafting"
for _ in range(24): mock.pick(); n.mark(mock.picks[-1], "mock pick by hand")
real = Room("espn", 4, random.Random(77)); n.room = n.feed.room = real; n.feed.mode = None
CLOCK.advance(3 * 86400); n.restart()                   # draft night: `audible serve --league espn_davis_drive`
def line(tag):
    st = n.cp.state(); s = n.cp.svc.session; c = st["clock"]
    print(f"{tag:<34} room at pick {len(real.picks) + 1:>3} | page {c['label']:>5} pick {c['current_pick']:>3} until_me {c['picks_until_me']!s:>4}"
          f" | synced {len(s.picks):>2} hand {len(s.manual_picks):>2} | draft {st['draft']['status']}, sync {st['sync']['status']}"
          f" | mock players still off the board {len(set(mock.picks) - set(real.picks) & s.taken_ids())}")
line("restored, before any poll"); CLOCK.advance(5); n.cp.svc.poll_once(); line("first poll (pre-draft)")
real.status = "drafting"
for k in range(1, 15):
    real.pick(); CLOCK.advance(5); n.cp.svc.poll_once(); line(f"real pick {k} delivered")
print("files in the state folder:", sorted(p.name for p in n.state_dir.iterdir()))
n.close()
```

**Output**

```
restored, before any poll          room at pick   1 | page  R4.8 pick  25 until_me    4 | synced  0 hand 24 | draft pre_draft, sync starting | mock players still off the board 24
first poll (pre-draft)             room at pick   1 | page  R4.8 pick  25 until_me    4 | synced  0 hand 24 | draft pre_draft, sync live | mock players still off the board 24
real pick 1 delivered              room at pick   2 | page  R4.8 pick  25 until_me    4 | synced  1 hand 23 | draft drafting, sync live | mock players still off the board 23
real pick 2 delivered              room at pick   3 | page  R3.8 pick  24 until_me    5 | synced  2 hand 21 | draft drafting, sync live | mock players still off the board 21
real pick 3 delivered              room at pick   4 | page  R3.8 pick  24 until_me    5 | synced  3 hand 20 | draft drafting, sync live | mock players still off the board 20
real pick 4 delivered              room at pick   5 | page  R3.8 pick  24 until_me    5 | synced  4 hand 19 | draft drafting, sync live | mock players still off the board 19
real pick 5 delivered              room at pick   6 | page  R3.8 pick  24 until_me    5 | synced  5 hand 18 | draft drafting, sync live | mock players still off the board 18
real pick 6 delivered              room at pick   7 | page  R4.8 pick  25 until_me    4 | synced  6 hand 18 | draft drafting, sync live | mock players still off the board 18
real pick 7 delivered              room at pick   8 | page  R3.8 pick  24 until_me    5 | synced  7 hand 16 | draft drafting, sync live | mock players still off the board 16
real pick 8 delivered              room at pick   9 | page  R3.8 pick  24 until_me    5 | synced  8 hand 15 | draft drafting, sync live | mock players still off the board 15
real pick 9 delivered              room at pick  10 | page  R3.8 pick  24 until_me    5 | synced  9 hand 14 | draft drafting, sync live | mock players still off the board 14
real pick 10 delivered             room at pick  11 | page  R3.8 pick  24 until_me    5 | synced 10 hand 13 | draft drafting, sync live | mock players still off the board 13
real pick 11 delivered             room at pick  12 | page  R3.8 pick  24 until_me    5 | synced 11 hand 12 | draft drafting, sync live | mock players still off the board 12
real pick 12 delivered             room at pick  13 | page  R3.8 pick  24 until_me    5 | synced 12 hand 11 | draft drafting, sync live | mock players still off the board 11
real pick 13 delivered             room at pick  14 | page  R3.8 pick  24 until_me    5 | synced 13 hand 10 | draft drafting, sync live | mock players still off the board 10
real pick 14 delivered             room at pick  15 | page  R4.8 pick  25 until_me    4 | synced 14 hand 10 | draft drafting, sync live | mock players still off the board 10
files in the state folder: ['draft-state-espn_davis_drive.json']
```

### `undo_middle.py`

```python
"""A hand-entered typo two picks back, fixed through the MCP `undo_taken(player_id)`, on a dead ESPN feed."""
import rig
from rig import Night, NAME
from nights import emit

n = Night("espn", 5, 5101, "undo of a middle hand pick")
n.feed.mode = "dead"
for _ in range(2): n.poll("pre")
n.room.status = "drafting"; n.poll("opens")
while len(n.room.picks) < 18:
    n.room.pick(); n.mark(n.room.picks[-1], "hand")
# picks 19, 20, 21: Eric types a wrong player for 19 (seat 6), then 20 (seat 5 = mine) and 21 right
n.room.pick(); typo = n.room.order[2600].player_id; n.mark(typo, "typo at 19")
n.room.pick(); n.mark(n.room.picks[-1], "hand 20 (mine)")
n.room.pick(); n.mark(n.room.picks[-1], "hand 21")
def show(tag):
    s = n.cp.svc.session; st = n.cp.state()
    rows = [(p.pick_no, p.draft_slot, NAME["espn"].get(p.player_id, p.player_id)) for p in s.effective_picks() if p.pick_no >= 18]
    print(f"{tag}:\n   picks 18+ (no, seat, name): {rows}\n   room 18+: {[(k + 1, n.room.seat_of(k + 1), NAME['espn'][p]) for k, p in enumerate(n.room.picks) if k >= 17]}"
          f"\n   my roster: {sorted(n.cp.svc.view().my_roster)}  clock {st['clock']['label']} until_me {st['clock']['picks_until_me']}")
show("before the fix")
r = n.cp.tool("undo_taken", player_id=typo); print("MCP undo_taken(typo) ->", r["undone"], "|", r["note"])
show("after undo_taken(typo)")
r = n.cp.tool("mark_taken", player_id=n.room.picks[18]); print("MCP mark_taken(the right player for 19) ->", r["changed"], r["note"])
show("after marking the right player")
truth_mine = sorted(NAME["espn"][p] for k, p in enumerate(n.room.picks) if n.room.seat_of(k + 1) == 5)
print("room's roster for my seat 5:", truth_mine)
n.close()
```

**Output**

```
before the fix:
   picks 18+ (no, seat, name): [(18, 2, 'Drake London'), (19, 3, 'Richard Mullaney'), (20, 4, 'Justin Jefferson'), (21, 5, 'A.J. Brown')]
   room 18+: [(18, 2, 'Drake London'), (19, 3, 'Josh Allen'), (20, 4, 'Justin Jefferson'), (21, 5, 'A.J. Brown')]
   my roster: ['A.J. Brown', 'James Cook', 'Jonathan Taylor']  clock R3.6 until_me 6
MCP undo_taken(typo) -> 3732 | 3732 is available again
after undo_taken(typo):
   picks 18+ (no, seat, name): [(18, 2, 'Drake London'), (19, 3, 'Justin Jefferson'), (20, 4, 'A.J. Brown')]
   room 18+: [(18, 2, 'Drake London'), (19, 3, 'Josh Allen'), (20, 4, 'Justin Jefferson'), (21, 5, 'A.J. Brown')]
   my roster: ['James Cook', 'Jonathan Taylor']  clock R3.5 until_me 0
MCP mark_taken(the right player for 19) -> True marked unavailable locally
after marking the right player:
   picks 18+ (no, seat, name): [(18, 2, 'Drake London'), (19, 3, 'Justin Jefferson'), (20, 4, 'A.J. Brown'), (21, 5, 'Josh Allen')]
   room 18+: [(18, 2, 'Drake London'), (19, 3, 'Josh Allen'), (20, 4, 'Justin Jefferson'), (21, 5, 'A.J. Brown')]
   my roster: ['James Cook', 'Jonathan Taylor', 'Josh Allen']  clock R3.6 until_me 6
room's roster for my seat 5: ['A.J. Brown', 'James Cook', 'Jonathan Taylor']
```

The warnings the holds log (one when a hold starts, one when it ends), from three ESPN single-fault nights:

```
short at pick 64 (espn)
    WARNING HOLDING A SHORT PICK LIST: the session has 64 synced picks up to pick 64 and the feed now says 60 (up to pick 60, status drafting). Keeping the picks, the clock and the hand picks as they are.
    WARNING short pick list no longer held: 3 polls in a row brought the same short list or one extending it: taking it as a rollback.
no_detail_10m at pick 64 (espn)
    WARNING HOLDING A SHORT PICK LIST: the session has 64 synced picks up to pick 64 and the feed now says 0 (up to pick 0, status pre_draft). Keeping the picks, the clock and the hand picks as they are.
    WARNING short pick list no longer held: 60 empty polls in a row said pre_draft: taking it as a reset.
full_disk at pick 64 (espn)
    ERROR could not save draft state to /tmp/r20863/run/…/draft-state-espn_davis_drive.json: OSError: [Errno 28] No space left on device
```

---

**Baseline, last line** (`env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs tests/test_replay.py tests/test_draft_state_file.py tests/test_draft_slate_rules.py`, on the tree as reviewed):

```
58 passed in 9.36s
```
