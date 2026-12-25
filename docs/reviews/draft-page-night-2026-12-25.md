# Review of the draft page: whole drafts played by clicking (2026-12-25)

**Commit reviewed:** `2630721cf9ab92a39eb2add6987fc189421c5e18` (`2630721`, "Merge commit '8b429c0…' into merged"), branch `lanes/q20935`, working tree clean at the start.

```
$ git log --oneline -3
2630721 Merge commit '8b429c06a5ff65d077cf01d5639c7fcdcc2bddbd' into merged
8b429c0 Notes of job 20906: busy-machine runs and timings
b348a15 A held row leaves the under-way look when its answer lands; notes of job 20906
$ git status --porcelain
(empty)
```

Read and reproduced only; nothing under `src/`, `tests/` or `scripts/` was changed, and no picture is in the repository. Everything below ran against the real `create_app`, the real unmodified `index.html`, the real `SleeperSync`/`EspnSync` with their real adapters over `httpx.MockTransport`, and the pinned boards, in headless Chromium (`chromium_headless_shell` 151.0.7922.34, Playwright 1.62.0). League id is `L1`, every manager and pick is made up, no cookie or token exists anywhere in the set-up.

## Result

Eight findings, worst first. Two of them (F1, F2) can make a tap or click act on a player other than the one meant; two (F3, F5) leave a pick that cannot be recorded or advised on the page; the rest misreport.

| # | Severity | One line |
|---|---|---|
| F1 | wrong action | On a phone (390 and 360 wide) the name cell of every Grab now / Best available row is 0 px wide: rows show a position chip, cut-off numbers and a TAKEN / DRAFT HIM button, and no name |
| F2 | wrong action (rare) | The feed redraws the list under a resting pointer (no click has happened, so the F1 freeze is not in force) and the next click marks the player who slid under it |
| F3 | missed action | A player the room takes who is outside the served pool (top 60 + 30 per position) cannot be drawn or searched on the page ("No player matches"); every pick after a skipped one is numbered and attributed one place early |
| F4 | wrong report | League B mirrored by hand (platform status `pre_draft`) shows "PRE-DRAFT / Draft not started / there is no clock yet" for 127 of 128 picks, with no on-the-clock cue for my own pick, while the server holds the clock and the MCP tool says the draft started |
| F5 | missed action | League A has a DEF starting slot and a DEF tab, but the board has no team defence: "DST ○ 1 OPEN" to the last pick of all four 200-pick nights, and the tab says "No player matches DEF." |
| F6 | wrong report | "Your team" draws starters only: 9 of my 20 picks (Sleeper) and 7 of 16 (ESPN) are drawn nowhere in the panel, with no word that a bench exists |
| F7 | cosmetic | At 1440 px wide 28 of the first 40 names are cut ("Jahmyr G…"); at every width a bye of week 10–14 is drawn as "W…" (22 of 40 rows) |
| F8 | cosmetic | Notes outlive their cause: "Mark taken failed" 5 minutes after the network came back, "…the next update will tell" after it told, a live "Undo: X" and "Marked taken: X" on a finished draft, and "Nobody at risk before your next pick" after the last pick |

Known and not counted (already in `docs/reviews/*-2026-12-25.md` or `docs/qa-desktop-known.md`): the 140-row cap; the Undo label that goes on naming a hand pick the feed has taken over (draft-sync F7; the answer now says "was picked in the room", the label does not clear until Undo is pressed: see the table below, it was seen in 24 of the 45 races of night 3); "Take the best board player — the names below will still be there" on an empty board (draft-page review, "cosmetic, not counted"; F8 only adds the draft-over case).

## How it was driven

* **Server** (`/tmp/q20935/hs.py`, appendix A): `create_app(service, warm=False)` under uvicorn on localhost; `service.start()` is called after the app's own `restore()`; the service's poll interval is 1.0 s (default 5.0 s) to shorten the nights, so a feed pick reaches the page after at most 1 s + the page's own 2 s poll instead of 5 s + 2 s; real wall clock. Sleeper: the real `SleeperAdapter` over a `MockTransport` serving drafts, picks (ETag/304), users and rosters for ten made-up managers. ESPN: the real `EspnAdapter` with a made-up SWID and cookie over a `MockTransport` serving `tests/fixtures/espn_draft_detail.json` with the picks filled in, and an `EspnIdBridge` for the whole board. Boards: `scripts/fixtures/qa-board-sleeper_boyfun.json` (10 teams × 20 rounds, 200 picks, SUPERFLEX + IDP) and `qa-board-espn_davis_drive.json` (8 × 16 = 128). `state._gap_cache = {}` and `state._bye_cache = {}`. The room (`Room`, from the rehearsal appendix) picks by ADP with seeded noise. Harness-only control routes (`/__ctl/*`: room picks, feed mode, API delay, forced poll) exist in that file only. A restart is a real `SIGTERM` and a new process over the same state folder.
* **Browser:** Playwright, desktop 1440×900 with a mouse, phone 390×844 (device scale 2, touch, `is_mobile`). `SNAP_JS` (appendix B) reads the text and state of what is drawn (a hidden element reads as nothing); the driver clicks, taps, types and presses keys at the coordinates of the drawn button or row. It never calls the page's functions.
* **Comparison** (appendix B, `diff`): after every pick the page's pick on the clock, round label, "your next pick", countdown or word, "of N", Recent picks (12 rows, `YOU` / `T<n>`), the last-10 counts, my roster, Grab now, Best available (names, buttons), The call, the note and the Undo label are compared with (1) the driver's own model of the draft (picks it made or saw made, the seat, the snake) and (2) `GET /api/state` read at the same moment. A difference is timed from the first look until the first look at which nothing differs.
* **My picks** are chosen by the page: on my turn the driver reads The call (or, if there is none, the first Best row) and makes that player the room's pick. In all four 200-pick nights every one of my 20 picks was The call.
* **Nights and seeds.** (1) Sleeper, feed marks everybody: seats 1, 5, 10, seeds 101, 105, 110. (2) ESPN seat 4, hand only: seed 202 (`n2`), repeated with garbage-collected memory readings as seed 707 (`n7`), and the double-click cases in `night2b.py` (seed 222). (3) Sleeper seat 4, 45 races, seed 313. (4) Sleeper seat 4, seeds 601–623. (5) ESPN seat 8 and Sleeper with a 60-player board, seeds 504, 505, 507. (6) Phone: Sleeper seat 5 (seed 605) and ESPN seat 4 by hand (seed 606). (7) Memory, time and console of the above.

## The differences a written rule allows, and how long they lasted

Measured over all nights (`stats.py`, appendix C). None of these is counted as a finding.

| What the page shows differently from the model / `/api/state` | Rule | Lasted |
|---|---|---|
| A feed pick is not in the header, roster, Recent picks yet | server polls 5 s (here 1 s), page polls every 2 s (`app.py:3-7`, `POLL_MS`) | feed pick → header: mean 1.75–1.83 s, max 2.26 s desktop (600 picks), max 3.15 s on the phone run (3 other browsers busy); server `/api/state` itself: max 1.85 s |
| After the header shows the pick, something else still differs (call, grab, best, buttons) | a state is drawn as a whole | at most 0.50 s (desktop), 0.20 s (phone) over 800 picks; **0 picks ended in a difference** |
| After a **pointer** mark the centre column (The call, Grab now, Best available, the TAKEN/DRAFT HIM labels) still shows the marked player in the done style, the old buttons and the old list | F1 freeze, `index.html:1069-1073`, `FREEZE_MS` 1200 | click-marks, ESPN hand night: min 0.93 s, median 1.40 s, max 1.56 s (and 2.58 s once: the 128th mark, which also flips the header); second run 1.24 / 1.33 / 1.47 s. Header, roster, Recent picks, counts, note, Undo: 0.1–0.3 s |
| Mark by search + Enter or by `t` | no freeze | 0.07–0.42 s |
| A held row flashes `DRAFTED` / `TAKEN` | `flashMark`, `index.html:1415` | until the redraw (same as the freeze row) |
| Undo label names a hand pick the feed has already taken over; `/api/state` says `undo.available: false` | `index.html:2415-2424` (the browser's stack may name, never disable); draft-sync F7 | **until Undo is pressed or another mark is made** (no end): 24 of 45 races in night 3. Pressing it answers "X was picked in the room" and clears it |
| Server restart: chip "Not updating", board dimmed | `index.html:1899`, `2568-2571` | down 2.8 s / 3.5 s; chip "Not updating" and alert 0.5 s / 2.2 s after the process was gone; page equal to the room again 2.2 s / 3.1 s after the server answered |
| No network 30 s / 5 min: "Not updating · last good hh:mm:ss", alert, dimmed board | same | recovered 1.7 s / 2.1 s (30 s) and 0.8 s / 0.6 s (5 min) after the network came back |
| One answer that never comes (30 s black hole) | `POLL_TIMEOUT_MS` 8000 | chip "updated 9s ago" at 9 s, "Not updating" at 12 s; a mark in the hole: `SENDING…`, then the 8 s give-up note at 23 s; recovered 0.4 s / 0.6 s |
| Tab frozen 10 min (lifecycle `frozen`; see Not reached) | none written | page equal again 2.2 s / 2.5 s after waking |

## Findings, worst first

### F1. On a phone the player name is not drawn in any row

*Severity: wrong action.*

* **Where.** `index.html:345` (`.ptable{table-layout:fixed;width:100%}`), `:352` (`col.w-gap{width:62px}`), `:649-657` (the ≤520 px block hides Team and Bye and narrows Pos/Rank/Surv, but not the 62 px "vs ESPN" column), `:688-689` (touch: `col.w-act{width:112px}`, cell padding 8 px). With the name column the only elastic one, it gets what is left of the panel: at 390 px the Best-available panel is 370 px wide and the fixed columns add up to 38 + 38 + 38 + 38 + 44 + 62 + 112 = 370 px, so the name column is 0 px.
* **Input.** Sleeper, night 1 at 390×844 touch (`n6`), ESPN by hand at 390×844 (`n6h`); the script below measures the cells at 390, 430 and 360 wide.
* **What happens.** At 390 and at 360 every Grab now row and every Best available row has a name cell 0 px wide (the text is in the DOM and clipped to nothing): a position chip, three numbers cut to "1…", a percentage and a TAKEN / DRAFT HIM button. At 430 the name gets 40 px ("Ja…"). The only player named on the screen is The call's. Looking at the screenshots at pick 6 and pick 131 of `n6` confirms it to the eye. (The phone nights' driver found rows by their DOM text, which a person cannot do: it is the reason the 128-pick phone hand night only proves that the taps land, not that a person could aim them.)
* **What should happen, and the written source.** `index.html:39-44` ("the mobile fallback is the last-resort surface on draft night"); the touch block gives the name its own size (`.c-name{font-size:15px}`, `:692`) and the button an `aria-label` "Mark taken: <name>" (`:1566`): the row is meant to say whose button it is. The comment at `:659-668` names the aim: "DRIVABLE", not just "FIT".
* **Who notices, and when.** Eric on a phone, from the first row on, at pick speed: he taps TAKEN on a row he cannot name; the note names the player after the fact, and the wrong player is on the server until he undoes it. Nothing on the desktop shows it.
* **Smallest fix in words.** Under 520 px hide the vs-ESPN column (empty for Sleeper) and the Usage column and give the button 92 px, so the name cell gets at least ~110 px; or lay each row out as two lines, name over numbers.

Reproduction (`/tmp/q20935/repro_phone_names.py`, run against a Sleeper night's server):

```python
"""Repro: at 390x844 with touch, how wide is the player-name cell of every Grab now / Best available row, and what is drawn."""
import sys, json
from playwright.sync_api import sync_playwright
port = sys.argv[1]
JS = """() => {
  const q = (sel) => Array.from(document.querySelectorAll(sel));
  const rows = q('#bestBody tr.prow').slice(0, 8);
  const g = q('#grabBody tr.prow').slice(0, 5);
  const w = (el) => Math.round(el.getBoundingClientRect().width);
  const sc = document.getElementById('bestScroll');
  return {viewport: innerWidth, bestScrollClientW: sc.clientWidth, bestScrollScrollW: sc.scrollWidth, scrollLeft: sc.scrollLeft,
    nameCellW_best: rows.map(r => w(r.querySelector('.c-name'))), nameCellW_grab: g.map(r => w(r.querySelector('.c-name'))),
    namesDrawn: rows.map(r => r.querySelector('.pname').textContent).slice(0, 4),
    colWidths: Array.from(document.querySelectorAll('#bestPanel col')).map(c => c.getBoundingClientRect().width|0),
    visibleCols: Array.from(rows[0].children).map(td => [td.className, getComputedStyle(td).display, w(td)]).filter(x => x[1] !== 'none')};
}"""
with sync_playwright() as p:
    b = p.chromium.launch()
    for W, H in ((390, 844), (430, 932), (360, 800)):
        ctx = b.new_context(viewport={"width": W, "height": H}, has_touch=True, is_mobile=True, device_scale_factor=2)
        pg = ctx.new_page(); pg.goto(f"http://127.0.0.1:{port}/"); pg.wait_for_timeout(2500)
        print(W, "x", H, json.dumps(pg.evaluate(JS)))
        if W == 390: pg.screenshot(path="/tmp/q20935/shots/phone_names_390.png")
        ctx.close()
    b.close()
```

Output (`names drawn` are DOM text; `nameCellW_*` are the drawn widths in CSS px):

```
390 x 844 {"viewport": 390, "bestScrollClientW": 370, "bestScrollScrollW": 370, "scrollLeft": 0, "nameCellW_best": [0, 0, 0, 0, 0, 0, 0, 0], "nameCellW_grab": [0, 0, 0, 0, 0], "namesDrawn": ["Jack Campbell", "Mike Evans", "Nakobe Dean", "Terry McLaurin"], "colWidths": [0, 38, 0, 0, 38, 38, 38, 44, 62, 0, 112], "visibleCols": [["c-name", "table-cell", 0], ["c-pos", "table-cell", 38], ["c-num c-cons num", "table-cell", 38], ["c-num c-vorp num", "table-cell", 38], ["c-num c-opp num", "table-cell", 38], ["c-num c-surv num high", "table-cell", 44], ["c-gap num", "table-cell", 62], ["c-act", "table-cell", 112]]}
430 x 932 {"viewport": 430, "bestScrollClientW": 410, "bestScrollScrollW": 410, "scrollLeft": 0, "nameCellW_best": [40, 40, 40, 40, 40, 40, 40, 40], "nameCellW_grab": [40, 40, 40, 40, 40], "namesDrawn": ["Jack Campbell", "Mike Evans", "Nakobe Dean", "Terry McLaurin"], "colWidths": [40, 38, 0, 0, 38, 38, 38, 44, 62, 0, 112], "visibleCols": [["c-name", "table-cell", 40], ["c-pos", "table-cell", 38], ["c-num c-cons num", "table-cell", 38], ["c-num c-vorp num", "table-cell", 38], ["c-num c-opp num", "table-cell", 38], ["c-num c-surv num high", "table-cell", 44], ["c-gap num", "table-cell", 62], ["c-act", "table-cell", 112]]}
360 x 800 {"viewport": 360, "bestScrollClientW": 340, "bestScrollScrollW": 370, "scrollLeft": 0, "nameCellW_best": [0, 0, 0, 0, 0, 0, 0, 0], "nameCellW_grab": [0, 0, 0, 0, 0], "namesDrawn": ["Jack Campbell", "Mike Evans", "Nakobe Dean", "Terry McLaurin"], "colWidths": [0, 38, 0, 0, 38, 38, 38, 44, 62, 0, 112], "visibleCols": [["c-name", "table-cell", 0], ["c-pos", "table-cell", 38], ["c-num c-cons num", "table-cell", 38], ["c-num c-vorp num", "table-cell", 38], ["c-num c-opp num", "table-cell", 38], ["c-num c-surv num high", "table-cell", 44], ["c-gap num", "table-cell", 62], ["c-act", "table-cell", 112]]}
```

### F2. A feed pick moves the list under a resting pointer; the click then marks the player who slid under it

*Severity: wrong action (rare: needs a feed pick to be drawn between the aim and the click).*

* **Where.** `index.html:1349-1354` (`freezeTouch` is called only from `fireMark`, `:1328`, i.e. after a click), `:2456` (`if (!S.freeze) renderCentre(d)`: with no click before, every poll redraws the centre column), `:1137-1155` (`reconcile` removes the taken row and moves the rows below up).
* **Input.** Sleeper seat 4, three picks made. The pointer is moved onto the third row of Best available and left there (nothing is clicked). The room takes the first player on the list (a feed pick). The page's next poll lands.
* **What happens.** One second later the row under the unmoved pointer is another player; a click marks him ("Marked taken: Jonathan Taylor") instead of the one the pointer was on (Christian McCaffrey).
* **What should happen, and the written source.** `index.html:493` ("THE BOARD MUST NOT MOVE UNDER THE CURSOR"), and `:1069-1073`, the fix of F1 of the earlier review ("no row changes its place") which holds the column only after a click. The pointer resting on a row is the state in which a hand mark begins.
* **Who notices, and when.** Eric when the feed (Sleeper, or ESPN when it works) and his hand are both on the board: about 1 click in 100 at one feed pick per 30 s (arithmetic: a 0.3 s aim-to-press window against a pick every 30 s; not measured); he sees "Marked taken: <other name>" in the note after the fact.
* **Smallest fix in words.** Hold the redraw of the centre column while the pointer is over a row of it (`pointerenter`/`pointerleave` on the lists, with the existing `FREEZE_MS` after leaving), as already done after a click; or ignore a click whose row's player changed since `pointerdown`.

Reproduction (`/tmp/q20935/repro_shift.py`):

```python
"""Repro: the pointer rests on a row (Best available, third row); the FEED delivers the player at the top; the page redraws on its next poll
and a different player is under the pointer; the click then marks him. No click has happened before, so the F1 freeze is not in force.
Sleeper seat 4, real server + real browser at 1440x900."""
import sys, time, json
from playwright.sync_api import sync_playwright
from lib import *
srv = Srv("shift", "sleeper", 4, 18701, seed=7, publish=1, status="drafting"); srv.start(); srv.ids()
srv.ctl("pick", {"n": 3})
try:
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(srv.url + "/"); page.wait_for_timeout(3000)
        rows = lambda: page.evaluate("Array.from(document.querySelectorAll('#bestBody tr.prow')).slice(0,6).map(r=>r.querySelector('.pname').textContent)")
        print("before:", rows())
        bb = page.locator("#bestBody tr.prow").nth(2).locator("button.mark").bounding_box()
        x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
        aimed = page.evaluate("document.elementFromPoint(%f,%f).closest('tr').querySelector('.pname').textContent" % (x, y))
        page.mouse.move(x, y); print("pointer rests on:", aimed)
        # the feed delivers the player at the top of the list (a real room pick of the board's #1 available)
        top = page.evaluate("document.querySelector('#bestBody tr.prow').dataset.id")
        srv.ctl("pickid", {"id": top}); t0 = time.time()
        for _ in range(100):
            now = page.evaluate("document.elementFromPoint(%f,%f).closest('tr').querySelector('.pname').textContent" % (x, y))
            if now != aimed: break
            page.wait_for_timeout(100)
        print("after %.1fs the row under the same pointer position is: %s   (list now %s)" % (time.time() - t0, now, rows()[:4]))
        posts = []
        page.on("request", lambda r: posts.append(json.loads(r.post_data)["player_id"]) if r.method == "POST" else None)
        page.mouse.down(); page.mouse.up(); page.wait_for_timeout(900)
        print("click marked:", [srv.by_id[i][1] for i in posts], "| the player aimed at was:", aimed)
        print("note:", page.evaluate("document.getElementById('actionNote').textContent"))
        b.close()
finally:
    srv.stop()
```

Output:

```
before: ['Puka Nacua', "Ja'Marr Chase", 'Christian McCaffrey', 'Jonathan Taylor', 'Josh Allen', 'James Cook']
pointer rests on: Christian McCaffrey
after 1.0s the row under the same pointer position is: Jonathan Taylor   (list now ["Ja'Marr Chase", 'Christian McCaffrey', 'Jonathan Taylor', 'Josh Allen'])
click marked: ['Jonathan Taylor'] | the player aimed at was: Christian McCaffrey
note: Marked taken: Jonathan Taylor
```

### F3. A player outside the served pool cannot be found, drawn or marked on the page

*Severity: missed action (and, after it, wrong reports: every later hand pick is one off).*

* **Where.** `server/state.py:24` (`BEST_AVAILABLE_LIMIT = 60`), `:28` (`PER_POSITION_DEPTH = 30`), `:116-136` (`_served_pool`); `index.html:2099-2114` (`filteredBest` filters only what was served), `:2253-2261` (the empty text "No player matches …" and "showing 140 of 240 — narrow with search").
* **Input.** A hand-mirrored ESPN draft (League B). At pick 82 the room takes Jordyn Tyson (WR, board rank 223, ADP 90.3). The served pool at that moment is 180 rows (the best 30 of each of the 6 positions; the best 60 overall lie inside them), and he is not among the 30 WR served. Eric looks for him (the list, then `/`, then his name).
* **What happens.** He is not in the list; the search box says "No player matches “Jordyn Tyson”." and Enter marks nobody. Picks the page could not take, per draft: ESPN hand night `n2` 1 of 128 (`UNMARKABLE`), `n7` 0, `n6h` 0; `repro_pool.py` on ESPN seeds 1, 202, 303: 0, 0, 1 of 128; on Sleeper seed 11 (League A, 200 picks, deeper IDP board) 8 of 200 (below). Marking anything else instead (or skipping him) numbers every later hand pick one early: after skipping pick 82 and marking 83 and 84 the server says pick 82 and 83, `picks_until_me: 0` when the room is at pick 85 and my next pick is 93 (`repro_skip.py`, below).
* **What should happen, and the written source.** `state.py:116-125` ("A filter therefore never reads a pool that was cut before it ran"; "every position filter and every name search … could only ever see those N rows" is the defect that docstring says it removed); the search box placeholder `index.html:972` ("Search players — Enter marks the highlighted"); `index.html:2261` ("narrow with search"). `POST /api/taken` and the MCP `mark_taken` accept any board id, so the server could record him; only the page cannot name him. (Eric can still ask Claude to call `mark_taken` through MCP.)
* **Who notices, and when.** Eric, mirroring League B by hand: the first time the room takes a player well above his board rank (ADP 90, board rank 223 here). He sees nothing wrong until the "pick on the clock" and "your next pick" are one early and "You're on the clock" shows a pick before his turn.
* **Smallest fix in words.** Serve every player when a query is typed (or add the names of the not-served board to the answer of `/api/state` as a search index), or raise `PER_POSITION_DEPTH` to the league's roster depth × teams.

Reproduction 1 (`/tmp/q20935/repro_pool.py`: the room picks by ADP with noise; before each pick the script reads what the page is served, then records the pick as a click does):

```python
"""Repro: how many picks of a whole draft are for a player the page is not given (so it can neither draw nor search him).
Real create_app via hs.py; the room picks by ADP with noise (the same Room as the nights); for each pick the script asks
GET /api/state (what the page is served) whether the player is in best_available at the moment before the pick, then records
the pick by POST /api/taken (what a click does). usage: repro_pool.py <plat> <seat> <seed> <port>"""
import sys, json, time
from lib import *
plat, seat, seed, port = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
srv = Srv(f"pool_{plat}_{seed}", plat, seat, port, seed=seed, publish=0, status="pre_draft"); srv.start(); srv.ids()
miss = []
try:
    for n in range(1, srv.total + 1):
        pid = srv.ctl("pick", {"n": 1})["picked"][0]
        st = srv.state(); served = {p["id"] for p in st["best_available"]}
        if pid not in served:
            e = srv.by_id[pid]
            miss.append((n, e[1], e[2], e[3], e[4]))
        sc, _ = srv.post("/api/taken", {"player_id": pid}); assert sc == 200
    print(f"{plat} seed {seed}: {len(miss)} of {srv.total} picks were for a player NOT in the served pool (served {len(st['best_available'])} rows at the end)")
    for m in miss: print("   pick %3d %-22s %-3s board rank %4d  ADP %s" % m)
finally:
    srv.stop()
```

Output (ESPN seed 303 and Sleeper seed 11; ESPN seeds 1 and 202 gave 0 of 128):

```
espn seed 303: 1 of 128 picks were for a player NOT in the served pool (served 178 rows at the end)
   pick  82 Jordyn Tyson           WR  board rank  223  ADP 90.3
```
```
sleeper seed 11: 8 of 200 picks were for a player NOT in the served pool (served 240 rows at the end)
   pick  94 Jordyn Tyson           WR  board rank  317  ADP 93.4
   pick 112 T.J. Watt              LB  board rank  325  ADP 108.9
   pick 134 Micah Parsons          LB  board rank  696  ADP 139.7
   pick 140 Nik Bonitto            LB  board rank  276  ADP 138.4
   pick 153 Jordyn Brooks          LB  board rank  255  ADP 146.2
   pick 180 Rueben Bain            DL  board rank  368  ADP 176.0
   pick 188 Dillon Thieneman       DB  board rank  356  ADP 193.1
   pick 189 Jayden Higgins         WR  board rank 1821  ADP 190.7
```

Reproduction 2 (`/tmp/q20935/repro_skip.py`, the same seed 303 up to pick 82, then 83 and 84 marked):

```python
"""Repro: what the page's numbering does when one pick (the unmarkable one) is skipped and the next ones are marked.
ESPN seat 4, hand mirror. The room's picks 1..81 are marked; pick 82 (Jordyn Tyson) cannot be found on the page; 83-84 are marked by the API call a click makes."""
import sys, json
from lib import *
srv = Srv("skip", "espn", 4, 18708, seed=303, publish=0, status="pre_draft"); srv.start(); srv.ids()
try:
    picks = []
    for n in range(1, 85):
        pid = srv.ctl("pick", {"n": 1})["picked"][0]; picks.append(pid)
        if n == 82:
            st = srv.state(); print(f"pick 82 = {srv.by_id[pid][1]}: in the served best_available? {pid in {p['id'] for p in st['best_available']}}  (served rows {len(st['best_available'])}); next_mark before: {st['next_mark']}")
            continue
        sc, _ = srv.post("/api/taken", {"player_id": pid}); assert sc == 200
    st = srv.state()
    for p in st["recent_picks"][:3]:
        pid = [i for i in picks if srv.by_id[i][1] == p["name"]][0]
        print(f"server records {p['name']:<20} as pick {p['pick_no']} (room pick {picks.index(pid) + 1}) seat T{p['slot']} {'YOU' if p['mine'] else ''}")
    print("clock now:", {k: st['clock'][k] for k in ('current_pick', 'picks_until_me', 'my_next_pick')}, "| room's clock would be: current_pick 85, my_next_pick", srv.my_numbers()[[i for i,x in enumerate(srv.my_numbers()) if x>=85][0]])
finally:
    srv.stop()
```

Output:

```
pick 82 = Jordyn Tyson: in the served best_available? False  (served rows 180); next_mark before: {'pick_no': 82, 'slot': 2, 'is_mine': False}
server records RJ Harvey            as pick 83 (room pick 84) seat T3 
server records Tony Pollard         as pick 82 (room pick 83) seat T2 
server records Rhamondre Stevenson  as pick 81 (room pick 81) seat T1 
clock now: {'current_pick': 84, 'picks_until_me': 0, 'my_next_pick': 84} | room's clock would be: current_pick 85, my_next_pick 93
```

And the night itself (`night2.py`, `UNMARKABLE` record of `n2`, the typed search with its text and the pool size): `n 82, who Jordyn Tyson, pos WR, page_says "No player matches “Jordyn Tyson”.", served 180, board_rank 223, adp 90.3`.

### F4. A hand-mirrored League B says "Draft not started" through the whole draft

*Severity: wrong report (hides the on-the-clock cue for my own pick for 127 picks).*

* **Where.** `index.html:1736` (`var started = draft.started !== false`), `:1779-1781` ("PRE-DRAFT"), `:1800-1802` ("Draft not started" and `snake · 16 rounds`), `:1829` (the orange on-the-clock style needs `started`), `:1849` (tab title "audible · pre-draft"), `:1988-1990` (the strip "Not started … there is no clock yet"); `server/state.py:607` (`started` = platform status not `pre_draft`).
* **Input.** ESPN seat 4, the platform says `pre_draft` throughout (the shape of League B mirrored by hand); marks by click, search and `t` (`n2`, `n7`, `n6h`), and the script below with three clicks.
* **What happens.** For picks 1–127 the header reads "PRE-DRAFT" and, big, "DRAFT NOT STARTED"; a strip says "Not started. The draft has not started. Board and roster shape are live; there is no clock yet."; the tab title stays "audible · pre-draft"; the header never turns orange and never counts down to my pick. The server meanwhile says `clock.current_pick`, `picks_until_me` 0 and `next_mark.is_mine: true` at my pick (output below), and Recent picks fills with the marks. At pick 128 the header flips to "DRAFT COMPLETE".
* **What should happen, and the written source.** `server/mcp.py:626-628`: "The page's `draft.started` follows the platform status, which stays `pre_draft` for a league mirrored by hand. Any pick, synced or by hand, means it started." (the MCP tool applies it: `draft_started = started or bool(recent_picks)`); `state.py:610-619` and `tests/test_ui_desktop.py:436-437, 480-482` ("League B reports `pre_draft` through an entire hand-mirrored round"): the row buttons were fixed for it, the header and the strip were not.
* **Who notices, and when.** Eric, mirroring League B by hand: at every pick, and above all on his own turn, when nothing on the header says so; he sees "PRE-DRAFT" beside a Recent-picks list of 100 picks.
* **Smallest fix in words.** In `renderTop` and `renderAlert` use `started = draft.started !== false || recent_picks.length > 0`, as `mcp.py:628` does.

Reproduction (`/tmp/q20935/repro_predraft.py`):

```python
"""Repro: League B (ESPN) mirrored by hand. The platform says pre_draft for the whole draft; three real clicks record picks 1-3;
what does the header say, and what does the server know."""
import json, time
from playwright.sync_api import sync_playwright
from lib import *
srv = Srv("predraft", "espn", 4, 18702, seed=9, publish=0, status="pre_draft"); srv.start(); srv.ids()
try:
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(srv.url + "/"); page.wait_for_timeout(2500)
        def show(tag):
            sn = snap(page); st = srv.state(); c = st["clock"]
            print(f"{tag:14s} page: pickNo={sn['pickNo']!r} word={sn['word']!r} sub={sn['sub']!r} alert={(sn['alert'] or {}).get('title')!r} tab-title={sn['title']!r} onclock-style={'onclock' in sn['topCls']}")
            print(f"{'':14s} state: draft.started={st['draft']['started']} status={st['draft']['status']!r} recent_picks={len(st['recent_picks'])} clock.current_pick={c['current_pick']} picks_until_me={c['picks_until_me']} my_next_pick={c['my_next_pick']} next_mark={st['next_mark']}")
            print(f"{'':14s} mcp rule (mcp.py:626): draft_started = started or bool(recent_picks) = {st['draft']['started'] or bool(st['recent_picks'])}")
        show("0 picks")
        for k in range(1, 4):
            bb = page.locator("#bestBody tr.prow").first.locator("button.mark").bounding_box()
            page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2); page.wait_for_timeout(2600)
            show(f"{k} hand pick(s)")
        page.screenshot(path="/tmp/q20935/shots/predraft_3picks.png")
        b.close()
finally:
    srv.stop()
```

Output:

```
0 picks        page: pickNo='PRE-DRAFT' word='Draft not started' sub='snake · 16 rounds' alert='Not started' tab-title='audible · pre-draft' onclock-style=False
               state: draft.started=False status='pre_draft' recent_picks=0 clock.current_pick=1 picks_until_me=3 my_next_pick=4 next_mark={'pick_no': 1, 'slot': 1, 'is_mine': False}
               mcp rule (mcp.py:626): draft_started = started or bool(recent_picks) = False
1 hand pick(s) page: pickNo='PRE-DRAFT' word='Draft not started' sub='snake · 16 rounds' alert='Not started' tab-title='audible · pre-draft' onclock-style=False
               state: draft.started=False status='pre_draft' recent_picks=1 clock.current_pick=2 picks_until_me=2 my_next_pick=4 next_mark={'pick_no': 2, 'slot': 2, 'is_mine': False}
               mcp rule (mcp.py:626): draft_started = started or bool(recent_picks) = True
2 hand pick(s) page: pickNo='PRE-DRAFT' word='Draft not started' sub='snake · 16 rounds' alert='Not started' tab-title='audible · pre-draft' onclock-style=False
               state: draft.started=False status='pre_draft' recent_picks=2 clock.current_pick=3 picks_until_me=1 my_next_pick=4 next_mark={'pick_no': 3, 'slot': 3, 'is_mine': False}
               mcp rule (mcp.py:626): draft_started = started or bool(recent_picks) = True
3 hand pick(s) page: pickNo='PRE-DRAFT' word='Draft not started' sub='snake · 16 rounds' alert='Not started' tab-title='audible · pre-draft' onclock-style=False
               state: draft.started=False status='pre_draft' recent_picks=3 clock.current_pick=4 picks_until_me=0 my_next_pick=4 next_mark={'pick_no': 4, 'slot': 4, 'is_mine': True}
               mcp rule (mcp.py:626): draft_started = started or bool(recent_picks) = True
```

Night evidence: `n2` and `n7` headers over the 128 marks: `(PRE-DRAFT, Draft not started)` × 127 and `(DRAFT COMPLETE, Draft complete)` × 1 (`sum2.py`, appendix C).

### F5. League A's DEF slot and DEF tab have nothing behind them

*Severity: missed action (the page cannot advise, list or take a defence for a slot the league scores).*

* **Where.** `leagues/sleeper_boyfun.toml:14-22` (12 starters incl. a `DEF` slot, "Re-verified against the live league 2026-09-05"), `scripts/fixtures/qa-board-sleeper_boyfun.json` (no `DEF` entry), `index.html:2280-2284` (the DEF tab is drawn from the roster's slots), `:2014-2043` (the slot row).
* **Input.** Night 1 at seats 1, 5, 10 and on the phone: my 20 picks are all The call.
* **What happens.** "DST ○ 1 OPEN" from pick 1 to pick 200; in all four nights The call never named a defence and the final roster has the DST slot empty; the DEF tab (key `6`) reads "No player matches DEF." The board that the page is served has 0 DEF of 7,626 entries (positions: RB 746, WR 1,363, QB 355, TE 649, LB 1,137, K 157, DL 1,440, DB 1,779). (League B's board has 32 DEF and fills the slot.)
* **What should happen, and the written source.** `sleeper_boyfun.toml:14-22`: the DEF slot is real; `CLAUDE.md` principle 1 (the value engine "derives replacement baselines and scarcity from the config"): a slot in the config is a slot the engine should be able to fill. Whether the *live* board has the same hole cannot be seen offline: the pinned fixture is what `scripts/qa_board_fixture.py` froze.
* **Who notices, and when.** Eric in League A, from the DEF tab or from "1 open" at the end of the draft: a start slot that is empty in week 1 (waivers fix it, the draft did not help).
* **Smallest fix in words.** Put the 32 team defences on League A's board (`build_board` for Sleeper), or, if Sleeper's projection source has none, hide the DEF tab and the DST open-slot count for a league whose board has no DEF and say so in the call.

Reproduction (`/tmp/q20935/repro_def.py`):

```python
"""Repro: League A has a DEF starting slot and a DEF tab. What is behind them?"""
from collections import Counter
from playwright.sync_api import sync_playwright
from lib import *
srv = Srv("deftab", "sleeper", 4, 18704, seed=3, publish=1, status="drafting"); srv.start(); srv.ids()
try:
    print("board positions:", dict(Counter(e[2] for e in srv.ids()["entries"])))
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(srv.url + "/"); page.wait_for_timeout(2500)
        sn = snap(page); print("tabs drawn:", sn["tabs"]); print("roster slots:", [(s["slot"], s["dots"], s["open"]) for s in sn["roster"]])
        st = srv.state(); print("state.best_available positions:", dict(Counter(p["position"] for p in st["best_available"])), "| unfilled:", st["roster"]["unfilled"])
        idx = [t.rstrip("*") for t in sn["tabs"]].index("DEF"); page.locator("#q").blur(); page.keyboard.press(str(idx)); page.wait_for_timeout(400)
        s2 = snap(page); print(f"press {idx} (DEF tab): rows={len(s2['best'])} text={s2['bestEmpty']!r}")
        print("the call at pick 1:", sn["callName"], "| a DEF in recommend/the_call across 20 rounds of calls: see night 1 (never)")
        b.close()
finally:
    srv.stop()
```

Output:

```
board positions: {'RB': 746, 'WR': 1363, 'QB': 355, 'TE': 649, 'LB': 1137, 'K': 157, 'DL': 1440, 'DB': 1779}
tabs drawn: ['ALL*', 'QB', 'RB', 'WR', 'TE', 'K', 'DEF', 'DL', 'LB', 'DB']
roster slots: [('QB', '○', '1 open'), ('RB', '○○', '2 open'), ('WR', '○○○', '3 open'), ('TE', '○', '1 open'), ('FLEX', '○', '1 open'), ('SFLX', '○', '1 open'), ('K', '○', '1 open'), ('DST', '○', '1 open'), ('IDP', '○', '1 open')]
state.best_available positions: {'RB': 30, 'WR': 30, 'QB': 30, 'TE': 30, 'LB': 30, 'K': 30, 'DL': 30, 'DB': 30} | unfilled: ['QB', 'RB', 'RB', 'WR', 'WR', 'WR', 'TE', 'FLEX', 'SUPER_FLEX', 'K', 'DEF', 'IDP_FLEX']
press 6 (DEF tab): rows=0 text='No player matches DEF.'
the call at pick 1: Jahmyr Gibbs | a DEF in recommend/the_call across 20 rounds of calls: see night 1 (never)
```

### F6. "Your team" shows starters only; the bench is invisible

*Severity: wrong report.*

* **Where.** `server/state.py:166-175` (`_roster_slots`: "Every starting slot and exactly who fills it"), `:707`; `index.html:2010-2043` (`renderRoster` draws what it gets; `:1092` has a label `BN: "BENCH"` that nothing sends).
* **Input.** Any complete draft: night 1 seats 1, 5, 10 and the phone, night 2 and night 7.
* **What happens.** After the starting slots are full, each pick goes nowhere in the panel: at the end of a 20-round Sleeper draft the panel draws 11 of my 20 players; at the end of the 16-round ESPN draft 9 of 16. Recent picks shows the last 12 picks only, so the bench picks of rounds 13–19 are drawn nowhere after twelve more picks. The head line says "1 open" or "STARTERS SET": it does not say that a bench exists or how many players are not drawn.
* **What should happen, and the written source.** The panel's title "Your team" and `index.html:1092` (the page is prepared to label a bench slot); `my_roster` (names of all picks) already exists on the view (`draft/live.py:266`).
* **Who notices, and when.** Eric from round 10 on, asking "who is on my bench" or checking "did I already take a second TE"; the answer is not on the page (it is in the MCP tools).
* **Smallest fix in words.** Send and draw the picks that no starting slot took (a "BENCH" row), or say "bench: N more" in the footer.

Reproduction (`/tmp/q20935/repro_bench.py`, reads what the nights recorded at pick 200 / 128):

```python
"""Repro (reads what the nights recorded): my drafted players vs the players "Your team" draws, at the end of each draft."""
import json
for nm in ("n1s1", "n1s5", "n1s10", "n6", "n2", "n6h"):
    try: L = [json.loads(l) for l in open(f"/tmp/q20935/out/{nm}.jsonl")]
    except FileNotFoundError: continue
    for j in L:
        if j["kind"] == "over":
            drawn = [x for s in j["roster"] for x in ([y.strip() for y in s["who"].split(", ")] if s["who"] else [])]
            print(f"{nm:6s} drafted by me: {len(j['mine']):2d}   players 'Your team' draws: {len(drawn):2d}   not drawn anywhere on the page: {len(j['mine']) - len(drawn)}   starters line: {j['starter']!r}")
```

Output:

```
n1s1   drafted by me: 20   players 'Your team' draws: 11   not drawn anywhere on the page: 9   starters line: '1 open'
n1s5   drafted by me: 20   players 'Your team' draws: 11   not drawn anywhere on the page: 9   starters line: '1 open'
n1s10  drafted by me: 20   players 'Your team' draws: 11   not drawn anywhere on the page: 9   starters line: '1 open'
n6     drafted by me: 20   players 'Your team' draws: 11   not drawn anywhere on the page: 9   starters line: None
n2     drafted by me: 16   players 'Your team' draws:  9   not drawn anywhere on the page: 7   starters line: 'starters set'
```

### F7. Names cut at 1440 px; bye weeks 10–14 drawn as "W…" at every width

*Severity: cosmetic (information on the screen that cannot be read).*

* **Where.** `index.html:349` (`col.w-bye{width:38px}`; with 6 px padding each side 26 px are left, and "W10" does not fit: `scrollWidth` > `clientWidth` in the repro), `:361-364` (the name column is pinned at 360 px only from 1500 px wide; below that it is what is left: 96 px at 1440), `:388-391` (`overflow:hidden;text-overflow:ellipsis`).
* **Input.** Night 2's server at 1440, 1500 and 1920 wide; the first 40 Best-available rows.
* **What happens.** At 1440 × 900 (the size this review was asked to drive) 28 of 40 names are cut (e.g. D'Andre Swift, Terry McLaurin, Jameson Williams, Christian Watson); at 1500 and 1920 none. At every width 22 of the 40 rows have a bye of week 10–14 drawn as "W…" ("W10", "W11" cut): half the board's byes cannot be read, and the cell has no tooltip.
* **What should happen, and the written source.** `index.html:987` (the Bye header tooltip: "W7 means he scores nothing in week 7"): the cell exists to say that; `:355-360` (the comment on the 1500 px rule: the numbers must stay next to the player).
* **Who notices, and when.** Eric on a 1440-wide laptop at the first row; the bye of any player drafted in a bye-heavy week 10–14.
* **Smallest fix in words.** `col.w-bye{width:46px}`, and below 1500 px let `col.w-flags` shrink (it is 200 px fixed) so the name column keeps about 150 px.

Reproduction (`/tmp/q20935/repro_trunc.py`):

```python
"""Repro: how many drawn names and bye weeks are cut off ("…") at 1440x900 (the review's size), and at 1500/1920."""
import sys, json
from playwright.sync_api import sync_playwright
port = sys.argv[1]
JS = """() => {
  const rows = Array.from(document.querySelectorAll('#bestBody tr.prow')).slice(0, 40);
  const cut = (el) => el.scrollWidth > el.clientWidth;
  const nameCut = rows.filter(r => cut(r.querySelector('.c-name')));
  const byeCut = rows.filter(r => r.querySelector('.c-bye').textContent && cut(r.querySelector('.c-bye')));
  const w = (sel) => document.querySelector(sel).getBoundingClientRect().width;
  return {rows: rows.length, nameCut: nameCut.length, byeCut: byeCut.length,
    nameColW: Math.round(rows[0].querySelector('.c-name').getBoundingClientRect().width),
    sample: nameCut.slice(0, 4).map(r => r.querySelector('.pname').textContent),
    byeSample: byeCut.slice(0, 4).map(r => [r.querySelector('.pname').textContent, r.querySelector('.c-bye').textContent, r.querySelector('.c-bye').offsetWidth]),
    longestName: Math.max(...rows.map(r => r.querySelector('.pname').scrollWidth))};
}"""
with sync_playwright() as p:
    b = p.chromium.launch()
    for W in (1440, 1500, 1920):
        pg = b.new_page(viewport={"width": W, "height": 900}); pg.goto(f"http://127.0.0.1:{port}/"); pg.wait_for_timeout(2500)
        print(W, json.dumps(pg.evaluate(JS))); pg.close()
    b.close()
```

Output:

```
1440 {"rows": 40, "nameCut": 28, "byeCut": 22, "nameColW": 96, "sample": ["D'Andre Swift", "Terry McLaurin", "Jameson Williams", "Christian Watson"], "byeSample": [["D'Andre Swift", "W10", 38], ["Christian Watson", "W11", 38], ["Rome Odunze", "W10", 38], ["Jayden Reed", "W11", 38]], "longestName": 0}
1500 {"rows": 40, "nameCut": 0, "byeCut": 22, "nameColW": 360, "sample": [], "byeSample": [["D'Andre Swift", "W10", 38], ["Christian Watson", "W11", 38], ["Rome Odunze", "W10", 38], ["Jayden Reed", "W11", 38]], "longestName": 0}
1920 {"rows": 40, "nameCut": 0, "byeCut": 22, "nameColW": 360, "sample": [], "byeSample": [["D'Andre Swift", "W10", 38], ["Christian Watson", "W11", 38], ["Rome Odunze", "W10", 38], ["Jayden Reed", "W11", 38]], "longestName": 0}
```

### F8. Messages that outlive what they were about

*Severity: cosmetic.*

* **Where.** `index.html:2593-2599` (`setNote`: the note changes only with a newer request), `:2587-2590` (`givenUpMessage`: "… Not known whether the pick was recorded — the next update will tell."), `:2405-2409` (`renderAction` never clears it), `:952-955` and `:2227` (the Grab now "Nobody at risk before your next pick" message is the answer to an empty list, also when the draft is over), `:2421-2424` (the Undo label of the browser's stack).
* **Input.** (a) The network off for 5 minutes with a mark attempted; (b) a 30 s black hole with a mark attempted; (c) a finished draft.
* **What happens.** (a) After the network returns and the page is equal again within 0.8 s, the red note still says "Mark taken failed: Puka Nacua", and keeps saying it. (b) After recovery the note still says "… the next update will tell", though it has told (the row is still on the board, `undo.available` false). (c) After pick 128 or 200 the note still names the last mark ("Marked taken: Chris Rodriguez"), the Undo button is enabled ("Undo: Chris Rodriguez") although the server may hold nothing to undo, and Grab now says "Nobody at risk before your next pick. Take the best board player — the names below will still be there." on a draft with no next pick.
* **What should happen, and the written source.** `index.html:2587-2590` promises that the next update will tell; the F5/F9 fixes of the earlier review made the note say what the server did, and the note is the only place that says it.
* **Who notices, and when.** Eric a minute after a blip, looking at the red note and wondering whether he has to mark that player again.
* **Smallest fix in words.** Clear the note when a later poll shows the cause gone (an `appliedSeq` newer than the note's request with no failure), and give Grab now its own text when `S.complete`.

Reproduction: `night4.py off300` and `hang30` (`/tmp/q20935/night4.py`; the relevant lines of its output, ids masked):

```
  * mark_offline {'name': 'Puka Nacua', 'note': 'Mark taken failed: Puka Nacua', 'err': 'True', 'undo': 'Undo', 'btn': 'TAKEN'}
  * offline_off {}
  * recovered {'seconds': '0.8'}
  * after {'note': 'Mark taken failed: Puka Nacua', 'undo': 'Undo', 'state_undo': "{'available': False, 'player_id': None, 'name': None}", 'model_picks': '14', 'state_picks': '14'}
  * mark_hang {'name': 'Christian McCaffrey', 'btn': 'SENDING…', 'note': ''}
  * recovered {'seconds': '0.4'}
  * after {'note': 'Christian McCaffrey: no answer in 8 s. Not known whether the pick was recorded — the next update will tell.', 'undo': 'Undo', 'state_undo': "{'available': False, 'player_id': None, 'name': None}"}
```

and `night5.py end` after pick 128 (`over` record) and `n2` after pick 128: `note 'Marked taken: Chris Rodriguez', undo 'Undo: Chris Rodriguez', undoDis False, grabEmpty 'Nobody at risk before your next pick. Take the best board player — the names below will still be there.'`.


## What is wrong to the eye (ten screenshots, looked at, not committed)

Points are `n<night>_<pick>` in `/tmp/q20935/shots/`.

1. **Night 1, pick 1, seat 1 (1440×900).** Names are cut in both tables ("Jahmyr G…", "Bijan Rob…", "Puka Nac…") although the row has no other long cell; the Bye column reads "W…" for week 10+. "Undo" in the Grab now header is a barely visible outline (disabled). → F7.
2. **Night 1, pick 61.** The back-to-back turn is clear ("PICK 61", "You're on the clock", "Recent picks 60 … YOU"). The roster's full RB slot is drawn grey and its heading is dimmer than the open ones, which reads as "unavailable" rather than "done". "Shared bye weeks: RB week 6" is fine. Names cut again ("D'Andre …", "David Mo…").
3. **Night 1, pick 190.** The call is a TE with a "LOW CONFIDENCE AT TE" flag, correct. Grab now holds one row and the panel is reserved to five rows high, so 200 px of empty box sit under it; Best available is six kicker rows because the best remaining players are kickers. "DST ○ 1 OPEN" has been in the panel since pick 1 (F5).
4. **Night 1, after pick 200.** Three "Draft complete" headings (big word, pick number, strip) say the same thing; Grab now says "Nobody at risk before your next pick. Take the best board player" on a finished draft; 140 rows of greyed "DRAFT OVER" buttons are kept. → F8.
5. **Night 2, pick 13, 0.3 s after a click (ESPN, hand).** The header says **PRE-DRAFT** / **DRAFT NOT STARTED** and a strip says "Not started … there is no clock yet" while Recent picks has 13 picks and the button on the row reads DRAFTED. The same player is in the done style in Grab now and in Best available. → F4.
6. **Night 2, pick 100.** Same header, 100 picks in. Names cut ("Jayden R…", "Jordan A…", "Michael P…").
7. **Night 2, after pick 128.** Draft complete is drawn correctly (the only pick of 128 that is); a live "Undo: Chris Rodriguez" and the note "Marked taken: Chris Rodriguez" stay on a finished draft; the roster shows 9 of my 16 picks. → F6, F8.
8. **Night 6, pick 6 (phone).** No names in the rows: position chip, "23", "5", "7" cut to "6…", "1…", a button. "YOUR PICK IN" wraps to two lines next to a 56 px number. → F1.
9. **Night 6, pick 131 (phone).** Same; Grab now has three rows and a 200 px empty box under them. → F1.
10. **Night 6 (phone, 390×844 repro).** Same at 390; the numbers in the Rank / Value / Usage columns are cut after one character ("1…", "8…"). → F1.

## Checked, holds

(1) Night 1: whole clean Sleeper drafts, the feed marks everybody (600 picks, 60 of them mine)
* Seat 1, seat 5 and seat 10, 200 picks each: pick on the clock, round label, "of 200", "your next pick · N", countdown, "You're on the clock", "Two picks on the clock" / `PICK n+m` at 20+21, 40+41, 60+61 … (seat 1) and 10+11, 30+31 … (seat 10), Recent picks (12 rows, YOU/T<n>), last-10 counts, Grab now, Best available, The call, the Undo label, the tab title: **0 differences** once the header had caught up. The call was never a player already taken.
* Roster: equal to my picks as far as starters go; the bench is F6.
* After pick 200: "DRAFT COMPLETE", "200 of 200", "200 picks made", the strip, tab title "audible · complete", every button `DRAFT OVER` and disabled, Undo disabled; after 8 more seconds the chip still "updated 1s ago".
* Page memory (CDP `Performance.getMetrics`, GC'd for the later runs): start → end: 1.18 → 1.76 MB, 5,062 → 4,942 nodes, 607 → 587 listeners (seat 1); 1.18 → 1.53 MB, 5,028 → 4,953, 603 → 587 (seat 5); 1.18 → 1.55 MB, 5,057 → 4,934, 607 → 587 (seat 10); phone 1.22 → 2.62 MB, 5,029 → 4,966, 603 → 600. Hand night with a forced GC before each reading (`n7`): 1.0 → 2.88 MB at pick 75 and 2.90 MB at 128, nodes 4,981 → 5,121. No growth.
* Console: 0 errors, 0 warnings, 0 failed requests in all of nights 1, 2, 5, 6, 7 and the faults that have no network fault. (Network faults log one `console.error` per failed poll by design: 34 in 30 s, 302–304 in 5 min.)
* Longest time from a feed pick to its place on the page: 2.26 s desktop, 3.15 s phone.

(2) Night 2: ESPN, hand only
* 128 picks (`n2`) and 128 picks (`n7`): click 82 + 77 (+ 10 in five doubles in `n7`), search + Enter 29 + 27 (5 and 8 of them because the row was not in view), `t` 16 + 14 (`t` only after a single click on the row's name cell; the highlighted row was the target every time: 0 `t_select_mismatch`), 0 `search_hint_mismatch` (the green "↵ marks X" always named the player typed). After every mark the note, the Undo label and `/api/state` named the player marked.
* Two quick clicks: 5 doubles in `n7` (gaps 80 and 120 ms) and 12 cases in `night2b.py` (gaps 30, 40, 60, 80, 120, 160, 200, 350 ms; a double click on one button at 0 and 100 ms; a click, 1.4 s wait, then the second row; a click then `t` inside the freeze): the server recorded exactly the players aimed at, once each, every time. (Two doubles in the first `n2` run were skipped because the second row was not in view, and one was lost because the driver aimed at a row scrolled out of the panel; neither is the page.)
* Three wrong marks undone with `u`, the Undo button and Ctrl+Z in the search box, in each hand night: "Undone: <name>", the player back on the board in both lists, the Undo label back to "Undo", server and page equal in 0.05–0.3 s.
* The `t` key, Enter in the search box and the buttons all say `DRAFT HIM` exactly on my turns and `TAKEN` on the others, in both lists, as soon as the freeze ends.

(3) Night 3: feed and hand at once (45 races, 10 offsets from the mark 400 ms before the feed to 800 ms after, click / search + Enter / `t`)
* The mark first (16 races, offsets −400 … −50 ms): "Marked taken: X", then the feed takes X: one pick for X in the state every time. The feed first (29 races, offsets 0 … +800 ms): "Already off the board: X" every time, nothing recorded twice, nothing recorded for a wrong player, never a different player marked. 0 differences with the model (except the Undo label, above). Undo pressed 15 times after races: 11 × "X was picked in the room", 4 × "Nothing to undo"; never a wrong undo.
* A name typed in the search box and the feed taking him before Enter: the box keeps the query and says "No player matches “…”"; Enter marks nobody.

(4) Night 4: one fault each at an early (pick 7–9) and a late (pick 152–154) pick
* Server restart (SIGTERM, new process, same state folder): chip "Not updating", alert and dimmed board at the first failed poll (0.5 s / 2.2 s after the process was gone); equal to the room 2.2 s / 3.1 s after it answered, restored picks included.
* No network 30 s and 5 min: "Not updating · last good …", alert, dimmed board; a mark made offline says "Mark taken failed: <name>" in red, nothing recorded, the row stays live; equal in ≤2.1 s after the network returns; the picks the room made meanwhile are all there.
* 30 s black hole (no answer at all): the 8 s limits work (F4 of the earlier review is fixed): "Not updating" at 12 s, a mark shows `SENDING…` then the give-up note; polling resumes by itself.
* A 6 s answer on every API request (below the 8 s limit): marks and polls all complete; the chip never alarms; a feed pick made while a mark is out shows up with the next answer; the server holds the mark once.
* Tab frozen for 10 minutes (while the room made 30 picks): after waking, equal in 2.2–2.5 s, no alarm, no error.
* Page reloaded three times in a row at pick 9 and at pick 153: first paint 0.18–0.36 s; the server's one hand pick is named on Undo after every reload; Undo after the reload undoes that pick (once); the rest equal.
* Two tabs: both show the same pick within one poll; the same player clicked in both within 100 ms: tab A "Marked taken", tab B "Already off the board", one pick; Undo in B undoes A's pick; Undo again in A says "<name> is already back".

(5) Night 5: the last rounds
* ESPN seat 8, 117 picks fed, 118–119 fed, 120+121 mine: `PICK 120+121`, "Two picks on the clock", "picks 120 and 121 · back to back", tab title "●● TWO PICKS · 120+121"; K tab key (`5`) lists 30 kickers with the first one's button `DRAFT HIM`; the kicker and the defence were chosen from the page and clicked; the page's roster showed K and DST filled, "STARTERS SET" after the last pick.
* After pick 128 (fed): "DRAFT COMPLETE"; clicking a button (disabled, nothing sent), `t`, double click and Enter after the end: "Draft complete — every pick has been made", no POST; `u`: one POST, "PHI was picked in the room" (nothing was undoable), no state change. Four minutes of watching: chip "updated 1–2s ago" throughout, no alert beyond "Draft complete", no "NO PICKS" alarm.
* ESPN seat 8 mirrored by hand to the end (127 marks by the API, the 128th by a click): "DRAFT COMPLETE" and "Draft complete" at the last mark; Undo on it reopens the draft as "PICK 128" with the player back on the board; Enter in the search box marks him again and completes it; watched 215 s with no alarm.
* Empty lists (Sleeper with a 60-player board): at 60 picks Best available reads "No players left on the board.", Grab now "Nobody at risk …", The call hidden, `t`, arrows, `g`, `b`, Enter in a search for "zz", digit tabs: nothing sent, no error; after one rollback the lists come back (1 row, call back) in 1.5 s.
* Full roster: "STARTERS SET" in green on ESPN after the last starter; on Sleeper (night 1) "1 open" stays, F5.

(6) Night 6: the same clean night at 390×844, touch (`n6`, 200 picks, feed) and the hand night by taps (`n6h`, ESPN seat 4, 128 picks)
* 200 picks, seat 5, every 10th pick and every pick of mine read through Board → Roster → Runs → Board by tapping the thumb bar: 0 differences in any section, 0 console errors; the thumb bar's Undo is disabled with no hand pick and says "Undo: <name>" with one.
* `n6h`: 87 taps on a row's button, 41 searches (tap the box, type, Enter on the keyboard), three wrong marks undone with the thumb bar's Undo: server, model and page equal at every pick, click-marks held the centre column 0.85–1.41 s (median 1.31 s), 0 console errors, memory after GC 1.04 → 2.97 MB and 4,981 → 5,123 nodes; the header read PRE-DRAFT for 127 of the 128 (F4). Two earlier phone runs were thrown away because of my driver, not the page: its taps scrolled rows under the pinned header, and a mouse click on the Undo button does not work in a touch context.
* The pinned header is 171 of 844 px (20 %), the thumb bar 61 px: 12 rows fully visible with the Best list scrolled to the top; checked because a cover of the rows looked likely in a first run (`repro_phone_header.py`, appendix C). It is not a finding.

(7) Over one whole night: see (1) for memory, nodes, longest lag and console.

Other suspicions that did not reproduce:
* A double click / second row marks somebody else (draft-page review F1): fixed, see (2).
* ↑/↓ after the list shifts jumps rows; Enter after ↑ in a search marks the first match (F2, F3 of the earlier review): fixed; arrows were used in night 3's race searches without a wrong mark.
* A poll that never answers stops polling for good (F4), a lost mark is silent (F5), answers applied out of order (F6), a restarted server shown as fresh (F7), a platform pause as a dead feed (F8), "Marked taken" for a player the feed already had (F9): all fixed; the 30 s black hole, the 6 s answers, the races and the restart above show it.
* "NO PICKS" alarm in a hand-only draft: none in 128 picks (the silence clock only runs when the platform says the draft is running).
* A mark of a player on both Grab now and Best available leaves one of the two live: no, both rows follow (`markRows`).
* The tab digits (`5` for K, `6` for DEF, `0` for ALL) in night 5: filtered and cleared, and a mark made under the K and DEF tabs recorded the right player.
* The sticky header covers rows on the phone: no, 20 %.
* Pick 129: never offered (button `DRAFT OVER`, disabled; keys say so).

## Not reached

* **Quick double taps on a phone.** The double-click driver (`night2b.py`) needs the Best list to scroll inside its panel; on the phone the page scrolls, so it cannot place the second tap. The phone hand night does one tap per pick (`n6h`).
* **A tab that is really hidden.** Headless Chromium keeps every tab "visible" even when another tab is brought to the front (`document.visibilityState` stayed `visible`), so a hidden tab's timer throttling could not be reproduced. The 10-minute case used the lifecycle state `frozen` (what Chrome does to a background tab after about five minutes) and then `active`.
* **A real ESPN or Sleeper draft room, real latency, real cookies.** Not allowed here (no network).
* **Real phone browsers.** Chromium's emulation of a 390×844 touch device only; no iOS Safari. The zoom-on-focus rule (16 px search box) and the 100dvh behaviour cannot be seen in it.
* **League B with a real live feed delivering `pre_draft` and `inProgress` flips.** Only the two shapes the fixture allows (`pre_draft` for the whole draft; `drafting`).

## Appendix A. The harness server

The control routes and the wiring (the room, the two feeds and the `Room`/`SleeperFeed`/`EspnFeed` classes are those of `docs/reviews/draft-rehearsal-2026-12-25.md`, appendix, `rig.py`, copied unchanged):

```python
# ---- harness ---------------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plat", required=True); ap.add_argument("--seat", type=int, required=True)
    ap.add_argument("--port", type=int, required=True); ap.add_argument("--dir", required=True)
    ap.add_argument("--seed", type=int, default=1); ap.add_argument("--poll", type=float, default=1.0)
    ap.add_argument("--publish", type=int, default=1); ap.add_argument("--small", type=int, default=0)
    ap.add_argument("--status", default="pre_draft")
    a = ap.parse_args()
    d = Path(a.dir); d.mkdir(parents=True, exist_ok=True)
    _cache.DEFAULT_CACHE_DIR = d / "cache"
    plat = a.plat
    cfg = CFG[plat]
    board = BOARD[plat]
    if a.small:
        board = type(board)(league_key=board.league_key, entries=board.entries[: a.small])
    room_file = d / "room.json"
    rng = random.Random(a.seed)
    room = Room(plat, a.seat, rng)
    if a.small:
        ids = {e.player_id for e in board.entries}
        room.order = [e for e in room.order if e.player_id in ids]
    room.status = a.status
    published = [bool(a.publish)]
    if room_file.exists():
        j = json.loads(room_file.read_text()); room.picks = j["picks"]; room.status = j["status"]; published[0] = j["published"]
        room.snapshots = [list(room.picks)]
        rng.seed(a.seed * 1000 + len(room.picks))
    def save_room():
        room_file.write_text(json.dumps({"picks": room.picks, "status": room.status, "published": published[0]}))
    feed = SleeperFeed(room) if plat == "sleeper" else EspnFeed(room)
    orig_served = feed.served_picks
    feed.served_picks = lambda: orig_served() if published[0] else []
    feed.delay = 0.0
    inner = feed.handle
    def handle(req):
        if feed.delay: time.sleep(feed.delay)
        return inner(req)
    feed_state_dir = d / "state"
    if plat == "sleeper":
        ad = SleeperAdapter(cache=JsonCache(d / "cache")); ad._client.close()
        ad._client = httpx.Client(transport=httpx.MockTransport(handle))
        sync = SleeperSync(cfg, adapter=ad, slot_override=None, slot_fallback=cfg.draft_slot, user_name="mgr1")
        svc = CockpitService(cfg, draft_id=None, state_dir=feed_state_dir, slot_override=None,
                             slot_fallback=cfg.draft_slot, user_name="mgr1", sync=sync, poll_interval_s=a.poll)
    else:
        ad = EspnAdapter(swid=feed.swid, espn_s2="made-up-s2-cookie", transport=httpx.MockTransport(handle), cache=JsonCache(d / "cache"))
        sync = EspnSync(cfg, adapter=ad, bridge=EspnIdBridge(dict(feed.bridge_map)), slot_override=None, slot_fallback=cfg.draft_slot)
        svc = CockpitService(cfg, draft_id=None, state_dir=feed_state_dir, slot_override=None,
                             slot_fallback=cfg.draft_slot, sync=sync, poll_interval_s=a.poll)
    svc.board = board; svc.usage = USAGE[plat]
    app = create_app(svc, warm=False)
    orig = app.router.lifespan_context
    @asynccontextmanager
    async def lc(app_):
        async with orig(app_):
            svc.start()
            yield
    app.router.lifespan_context = lc

    api_delay = [0.0]
    @app.middleware("http")
    async def slow(request: Request, call_next):
        if api_delay[0] and request.url.path.startswith("/api/"):
            await asyncio.sleep(api_delay[0])
        return await call_next(request)
    async def body(request: Request) -> dict:
        try: return await request.json()
        except Exception: return {}
    @app.get("/__ctl/room")
    def c_room():
        return {"picks": room.picks, "status": room.status, "total": room.total, "mode": feed.mode, "published": published[0],
                "seat": room.seat, "t": time.time(), "delay": feed.delay}
    @app.post("/__ctl/pick")
    async def c_pick(request: Request):
        j = await body(request); out = []
        for _ in range(int(j.get("n", 1))):
            p = room.pick()
            if p: out.append(p)
        save_room(); return {"picked": out, "t": time.time(), "n": len(room.picks)}
    @app.post("/__ctl/pickid")
    async def c_pickid(request: Request):
        j = await body(request)
        if j["id"] in room.picks: return {"error": "already"}
        room.picks.append(j["id"]); room.snapshots.append(list(room.picks))
        if len(room.picks) == room.total: room.status = "complete"
        save_room(); return {"t": time.time(), "n": len(room.picks)}
    @app.post("/__ctl/mode")
    async def c_mode(request: Request):
        j = await body(request); feed.mode = j.get("mode"); feed.n = int(j.get("n", 0))
        if "delay" in j: feed.delay = float(j["delay"])
        return {"mode": feed.mode}
    @app.post("/__ctl/status")
    async def c_status(request: Request):
        j = await body(request); room.status = j["status"]; save_room(); return {"status": room.status}
    @app.post("/__ctl/publish")
    async def c_pub(request: Request):
        j = await body(request); published[0] = bool(j["on"]); save_room(); return {"published": published[0]}
    @app.post("/__ctl/rollback")
    async def c_rb(request: Request):
        j = await body(request); g = room.rollback(int(j.get("k", 1))); save_room(); return {"gone": g}
    @app.post("/__ctl/apidelay")
    async def c_apidelay(request: Request):
        j = await body(request); api_delay[0] = float(j.get("s", 0)); return {"s": api_delay[0]}
    @app.post("/__ctl/pollnow")
    async def c_pollnow(request: Request):
        t = time.time(); ok = svc.poll_once(); return {"ok": ok, "t0": t, "t1": time.time()}
    @app.get("/__ctl/ids")
    def c_ids():
        return {"entries": [[e.player_id, e.name, e.position, e.vorp_rank, e.adp] for e in board.entries], "teams": room.teams, "rounds": room.rounds}
    @app.get("/__ctl/avail")
    def c_avail():
        return {"avail": room.available()[:60]}
    save_room()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")

if __name__ == "__main__":
    main()
```

## Appendix B. What was read and what was compared

`SNAP_JS`: everything the driver reads from the page.

```python
SNAP_JS = r"""
() => {
  const $ = id => document.getElementById(id);
  const vis = e => !!e && !e.hidden && e.getClientRects().length > 0;
  const T = e => e ? e.textContent.trim().replace(/\s+/g, ' ') : null;
  const txt = id => { const e = $(id); return (e && vis(e)) ? T(e) : null; };
  const rows = id => Array.from($(id).querySelectorAll(':scope > tr.prow')).map(tr => {
    const b = tr.querySelector('button.mark');
    return {id: tr.dataset.id, name: T(tr.querySelector('.pname')), pos: T(tr.querySelector('.chip')),
      btn: T(b), dis: b.disabled, cls: b.className, sel: tr.classList.contains('sel'),
      need: !tr.querySelector('.need-tag').hidden, cells: Array.from(tr.children).slice(2, 9).map(td => T(td))};
  });
  const out = {};
  out.pickNo = txt('pickNo'); out.pickOf = txt('pickOf'); out.pickRound = txt('pickRound');
  out.league = txt('leagueLine');
  out.label = txt('clockLabel'); out.num = txt('clockNum'); out.word = txt('clockWord'); out.sub = txt('clockSub');
  out.topCls = $('top').className; out.title = document.title;
  out.sync = txt('syncText'); out.syncCls = $('syncChip').className; out.syncTitle = $('syncChip').title;
  out.alert = vis($('alert')) ? {title: T($('alertTitle')), msg: T($('alertMsg')), cls: $('alert').className} : null;
  out.dataAge = txt('dataAge');
  out.pause = T($('pauseBtn'));
  out.callShown = vis($('callPanel')); out.callName = txt('callName'); out.callPos = txt('callPos'); out.callRanks = txt('callRanks');
  out.callWhy = txt('callWhy'); out.callMath = txt('callMath');
  out.grabShown = vis($('grabScroll')); out.grabEmpty = txt('grabEmpty'); out.grabHint = txt('grabHint');
  out.grab = vis($('grabScroll')) ? rows('grabBody') : [];
  out.bestShown = vis($('bestPanel')); out.best = vis($('bestPanel')) ? rows('bestBody') : [];
  out.bestEmpty = txt('bestEmpty'); out.bestMore = txt('bestMore');
  out.notReady = vis($('notReady')) ? {t: txt('nrTitle'), m: txt('nrMsg')} : null;
  out.note = T($('actionNote')); out.noteErr = $('actionNote').classList.contains('err');
  out.undo = T($('undoBtn')); out.undoDis = $('undoBtn').disabled; out.undoTitle = $('undoBtn').title;
  out.thumbUndoDis = $('thumbUndo') ? $('thumbUndo').disabled : null;
  out.roster = Array.from($('rosterList').children).map(s => ({slot: T(s.querySelector('.slot-name')), dots: T(s.querySelector('.slot-dots')), open: T(s.querySelector('.slot-open')), who: T(s.querySelector('.slot-players'))}));
  out.rosterCalm = txt('rosterCalm'); out.starter = txt('starterState'); out.slotLine = txt('slotLine'); out.draftLine = txt('draftLine');
  out.picks = Array.from($('picksList').children).map(p => Array.from(p.children).map(c => T(c)));
  out.picksCalm = txt('picksCalm'); out.picksHint = txt('picksHint');
  out.counts = Array.from($('countsChips').children).map(c => T(c)); out.countsEmpty = txt('countsEmpty');
  out.runs = Array.from($('runsList').children).map(c => T(c)); out.cliffs = Array.from($('cliffsList').children).map(c => T(c));
  out.runsCalm = txt('runsCalm'); out.cliffsCalm = txt('cliffsCalm');
  out.tabs = Array.from($('tabs').children).filter(vis).map(b => T(b) + (b.getAttribute('aria-pressed') === 'true' ? '*' : ''));
  out.q = $('q').value; out.enterHint = txt('enterHint');
  out.focus = document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : null;
  out.visState = document.visibilityState; out.boardCls = $('board').className;
  out.vis = {roster: vis($('rosterList')), right: vis($('picksList')), board: vis($('bestScroll')) || vis($('grabScroll')), top: vis($('pickNo')), clock: vis($('clockSub'))};
  return out;
}
"""


def snap(page):
    return page.evaluate(SNAP_JS)
```

`Model` (the driver's own model of the draft) and `diff` (what is compared at every pick):

```python
class Model:
    """The driver's own model of the draft: the ordered list of (pick_no, player_id) the PAGE should
    show as taken, the seat, and the numbers derived from them. Independent of /api/state."""
    def __init__(self, srv: Srv):
        srv.ids(); self.s = srv; self.picks: list[str] = []      # ids, index = pick_no-1
        self.mine = set(srv.my_numbers()); self.hand: list[str] = []   # ids in the order the page marked them by hand

    @property
    def cur(self): return len(self.picks) + 1
    @property
    def total(self): return self.s.total
    @property
    def over(self): return len(self.picks) >= self.total
    def name(self, pid): return self.s.by_id[pid][1]
    def pos(self, pid): return self.s.by_id[pid][2]
    def my_next(self):
        for n in sorted(self.mine):
            if n >= self.cur: return n
        return None
    def my_ids(self): return [p for i, p in enumerate(self.picks) if (i + 1) in self.mine]
    def expect(self):
        """What the header, roster side, recent picks and counts must say (strings)."""
        e = {}
        if self.over:
            e["pickNo"] = "DRAFT COMPLETE"; e["word"] = "Draft complete"; e["sub"] = f"{self.total} picks made"
        else:
            two = self.cur in self.mine and (self.cur + 1) in self.mine and self.cur + 1 <= self.total
            e["pickNo"] = f"PICK {self.cur}+{self.cur + 1}" if two else f"PICK {self.cur}"
            mn = self.my_next()
            if self.cur in self.mine:
                e["word"] = "Two picks on the clock" if two else "You're on the clock"
                e["sub"] = f"picks {self.cur} and {self.cur + 1} · back to back" if two else f"pick {self.cur}"
            else:
                e["num"] = str(mn - self.cur) if mn is not None else "—"
                e["sub"] = f"your next pick · {mn}" if mn is not None else ""
        e["of"] = f"of {self.total}" if not self.over else f"{self.total} of {self.total}"
        last = list(range(len(self.picks), max(0, len(self.picks) - 12), -1))
        e["recent"] = [(n, self.name(self.picks[n - 1]), "YOU" if n in self.mine else f"T{self.s.seat_of(n)}") for n in last]
        cnt = {}
        for p in self.picks[-10:]: cnt[self.pos(p)] = cnt.get(self.pos(p), 0) + 1
        e["counts"] = cnt
        e["mine_names"] = sorted(self.name(p) for p in self.my_ids())
        e["taken_names"] = {self.name(p) for p in self.picks}
        e["taken_ids"] = set(self.picks)
        e["btn"] = ("DRAFT OVER" if self.over else "DRAFT HIM" if self.cur in self.mine else "TAKEN")
        return e

def roster_differs(sn, rn, model_names):
    """True when the page's roster shows a player the model does not have, or hides one while a slot is open
    for his position... (the bench -- players with no starting slot left -- is a known omission, reported by
    the nights separately, so it must not hold every later settle)."""
    if rn == model_names: return False
    if set(rn) <= set(model_names) and len(rn) < len(model_names): return False
    return True


def diff(sn, st, model: Model, scope="all", filt_all=True):
    """Differences between what the page draws, the model and /api/state. Returns list[str]."""
    d = []
    ex = model.expect()
    c = st.get("clock") or {}
    prestart = bool(st.get("draft") and st["draft"].get("started") is False and model.picks)
    if prestart:
        for k in ("pickNo", "word", "sub", "num"): ex.pop(k, None)
        ex["pickNo"] = sn["pickNo"]; ex["word"] = sn["word"] or ""; ex["sub"] = sn["sub"] or ""
        if sn["pickNo"] != "PRE-DRAFT": d.append(f"prestart header {sn['pickNo']!r}")
    # ---- page vs model
    if sn["pickNo"] != ex["pickNo"]: d.append(f"pickNo page={sn['pickNo']!r} model={ex['pickNo']!r}")
    if (sn["pickOf"] or "") != ex["of"]: d.append(f"pickOf page={sn['pickOf']!r} model={ex['of']!r}")
    for k in ("word", "sub"):
        if k in ex and (sn[k] or "") != ex[k]: d.append(f"clock.{k} page={sn[k]!r} model={ex[k]!r}")
    if "num" in ex and sn["num"] != ex["num"]: d.append(f"clock.num page={sn['num']!r} model={ex['num']!r}")
    if "word" not in ex and sn["word"] and not prestart: d.append(f"clock.word shown {sn['word']!r} but model has a countdown")
    V = sn.get("vis", {})
    rec = [(int(p[0]), p[1], p[4]) for p in sn["picks"]]
    if V.get("right", True) and rec != ex["recent"]: d.append(f"recent picks page={rec[:3]}.. model={ex['recent'][:3]}..")
    cnt = {}
    for t in sn["counts"]:
        m = re.match(r"([A-Z]+)(\d+)$", t.replace(" ", ""))
        if m: cnt[m.group(1)] = int(m.group(2))
    if V.get("right", True) and cnt != ex["counts"]: d.append(f"counts page={cnt} model={ex['counts']}")
    rn = roster_names(sn)
    if V.get("roster", True) and roster_differs(sn, rn, ex["mine_names"]): d.append(f"roster page={rn} model={ex['mine_names']}")
    for scope_name, rows in (("grab", sn["grab"]), ("best", sn["best"])):
        bad = [r for r in rows if r["id"] in ex["taken_ids"]]
        if bad: d.append(f"{scope_name} shows TAKEN player(s) {[r['name'] for r in bad][:3]}")
        wrongbtn = [r for r in rows if r["btn"] in ("TAKEN", "DRAFT HIM", "DRAFT OVER") and r["btn"] != ex["btn"]]
        if wrongbtn: d.append(f"{scope_name} {len(wrongbtn)} of {len(rows)} buttons read {wrongbtn[0]['btn']!r}, model {ex['btn']!r}")
    if sn["callName"] and sn["callName"] in ex["taken_names"]:
        cid = ((st.get("the_call") or {}).get("pick") or {}).get("id")
        if cid in ex["taken_ids"]: d.append(f"the call names TAKEN {sn['callName']}")
    if model.over:
        if sn["grab"] or sn["best"]:
            pass
    # ---- page vs /api/state
    if st.get("ok") and st.get("board_ready"):
        cp = c.get("current_pick")
        if cp != model.cur and not model.over and not prestart: d.append(f"state.current_pick={cp} model={model.cur}")
        if sn["bestShown"] and filt_all:
            sb = [p["name"] for p in st["best_available"][:140]]
            pb = [r["name"] for r in sn["best"]]
            if pb != sb: d.append(f"best list page(first)={pb[:3]}.. n={len(pb)} state(first)={sb[:3]}.. n={len(sb)}")
        if sn["grabShown"] or sn["grabEmpty"]:
            sg = [p["name"] for p in st["grab_now"][:5]]
            pg = [r["name"] for r in sn["grab"]]
            if pg != sg: d.append(f"grab page={pg} state={sg}")
        sc = ((st.get("the_call") or {}).get("pick") or {}).get("name")
        if (sn["callName"] or None) != sc: d.append(f"call page={sn['callName']!r} state={sc!r}")
        u = st.get("undo") or {}
        exp_undo = ("Undo: " + u["name"]) if u.get("available") and u.get("name") else ("Undo last pick" if u.get("available") else "Undo")
        if sn["undo"] != exp_undo and not sn["undo"].startswith("Undoing"):
            d.append(f"undo page={sn['undo']!r} state={exp_undo!r}")
        sr = sorted(strip_pos(p["name"]) for s in st["roster"]["slots"] for p in s["players"])
        if V.get("roster", True) and roster_differs(sn, rn, sr): d.append(f"roster page={rn} state={sr}")
        srec = [(p["pick_no"], p["name"], "YOU" if p["mine"] else f"T{p['slot']}") for p in st["recent_picks"][:12]]
        if V.get("right", True) and rec != srec: d.append(f"recent page={rec[:2]} state={srec[:2]}")
    return d
```

## Appendix C. The scripts of the findings, and `stats.py`

Each script was run here; its output is under its finding. `repro_phone_header.py`, the check that came out clean:

```python
"""Repro: how much of a 390x844 phone screen the pinned header and thumb bar take, and how many board rows are left, scrolled to the Best list."""
import sys, json
from playwright.sync_api import sync_playwright
port = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, device_scale_factor=2)
    pg = ctx.new_page(); pg.goto(f"http://127.0.0.1:{port}/"); pg.wait_for_timeout(2500)
    pg.evaluate("document.getElementById('bestPanel').scrollIntoView({block:'start'})"); pg.wait_for_timeout(300)
    r = pg.evaluate("""() => { const h = document.getElementById('top').getBoundingClientRect(), t = document.getElementById('thumbBar').getBoundingClientRect();
      const free = innerHeight - h.height - t.height; const pos = getComputedStyle(document.getElementById('top')).position;
      const vis = Array.from(document.querySelectorAll('#bestBody tr.prow, #grabBody tr.prow')).filter(r => { const b = r.getBoundingClientRect(); return b.top >= h.bottom && b.bottom <= t.top; }).length;
      return {innerHeight, headerH: Math.round(h.height), headerPos: pos, thumbBarH: Math.round(t.height), freeH: Math.round(free), pctFree: Math.round(100*free/innerHeight), rowsFullyVisibleNow: vis}; }""")
    print(json.dumps(r)); b.close()
```

Output:

```
{"innerHeight": 844, "headerH": 171, "headerPos": "sticky", "thumbBarH": 61, "freeH": 612, "pctFree": 73, "rowsFullyVisibleNow": 12}
```

`stats.py` (the numbers of the table above) and its output:

```python
import json, statistics as S
def load(n): return [json.loads(l) for l in open(f'/tmp/q20935/out/{n}.jsonl')]
print("== night 1 / 6 feed lag (page header shows the pick after the room made it) and settle")
for n in ('n1s1','n1s5','n1s10','n6'):
    L=load(n); P=[j for j in L if j['kind']=='pick']
    lag=[j['lag'] for j in P]; st=[j['settle'] for j in P if j['settle'] is not None]
    st_lag=[j['state_lag'] for j in P if j.get('state_lag')]
    mine=[j for j in P if j['mine']]
    print(f"{n}: picks {len(P)} (mine {len(mine)}, all from The call: {all(j['how']=='call' for j in mine)}), comparisons with differences after the header caught up: {sum(1 for j in P if j['diffs'])}; feed->header mean {S.mean(lag):.2f} median {S.median(lag):.2f} max {max(lag):.2f}; server state lag max {max(st_lag):.2f}; header->all equal max {max(st):.2f}")
    mm=[j for j in L if j['kind']=='metrics']; print("   metrics", [(m['at'],m['picks'],m['heap_mb'],m['nodes'],m['listeners']) for m in mm if m['at']!='mid'], "console", [len(j['items']) for j in L if j['kind']=='console'])
    print("   mobile-cycle diffs", sum(1 for j in L if j['kind']=='mobile_cycle_diff'))
print("== night 2 / 7")
for n in ('n2','n7','n6h'):
    L=load(n); P=[j for j in L if j['kind']=='pick']
    cl=[j['settle'] for j in P if j.get('method')=='click']; ot=[j['settle'] for j in P if j.get('method') in ('search','t')]
    print(n, len(P), 'click settle min/med/max %.2f/%.2f/%.2f'%(min(cl),S.median(cl),max(cl)), 'search+t %.2f/%.2f/%.2f'%(min(ot),S.median(ot),max(ot)))
```

```
== night 1 / 6 feed lag (page header shows the pick after the room made it) and settle
n1s1: picks 200 (mine 20, all from The call: True), comparisons with differences after the header caught up: 0; feed->header mean 1.80 median 1.80 max 2.23; server state lag max 1.85; header->all equal max 0.41
   metrics [('start', 0, 1.18, 5062, 607), ('end', 200, 1.76, 4942, 587)] console [0]
   mobile-cycle diffs 0
n1s5: picks 200 (mine 20, all from The call: True), comparisons with differences after the header caught up: 0; feed->header mean 1.76 median 1.77 max 2.24; server state lag max 1.60; header->all equal max 0.50
   metrics [('start', 0, 1.18, 5028, 603), ('end', 200, 1.53, 4953, 587)] console [0]
   mobile-cycle diffs 0
n1s10: picks 200 (mine 20, all from The call: True), comparisons with differences after the header caught up: 0; feed->header mean 1.83 median 1.83 max 2.26; server state lag max 1.65; header->all equal max 0.39
   metrics [('start', 0, 1.18, 5057, 607), ('end', 200, 1.55, 4934, 587)] console [0]
   mobile-cycle diffs 0
n6: picks 200 (mine 20, all from The call: True), comparisons with differences after the header caught up: 0; feed->header mean 1.75 median 1.87 max 3.15; server state lag max 1.41; header->all equal max 0.20
   metrics [('start', 0, 1.22, 5029, 603), ('end', 200, 2.62, 4966, 600)] console [0]
   mobile-cycle diffs 0
== night 2 / 7
n2 128 click settle min/med/max 0.93/1.40/2.58 search+t 0.07/0.27/0.42
n7 118 click settle min/med/max 1.24/1.33/1.47 search+t 0.07/0.21/0.33
n6h 128 click settle min/med/max 0.85/1.31/1.41 search+t 0.04/0.18/0.25
```

The four UI and server test files (`test_ui_pointer.py`, `test_ui_network.py`, `test_ui_words.py`, `test_server.py`) were run after this file was written; their last lines are in the job's summary, not in the repository.
