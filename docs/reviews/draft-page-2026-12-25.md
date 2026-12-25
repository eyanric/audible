# Review of the draft page (`index.html`), 2026-12-25

**Commit reviewed:** `0b2b2d42f07ec388511725efdfd18a4b9ce2a536` (`0b2b2d4`, "Merge commit '32c894f…' into merged"), branch `lanes/q20864`, working tree clean at the start.
Read and reproduced only; nothing was fixed. Everything below was run against the real `create_app` and the real, unmodified `index.html` in a real headless Chromium (159.0.8154.59) driven over its debugging port.

## Result

Ten findings, worst first. Five of them (F1–F5) can make a click or key act on a player other than the one meant, or leave an action undone; the rest misreport.

| # | Severity | One line |
|---|---|---|
| F1 | wrong action | The marked row leaves the board ~30 ms after the click and the next player slides under the pointer, so the second click of an ordinary double click (or a second row clicked within ~100 ms) marks somebody else |
| F2 | wrong action | With text in the search box, `↑` moves the highlight into Grab now, and Enter then marks the first search match, not the highlighted row |
| F3 | wrong action | After a list shift (sync removed rows above the highlight, a re-sort) `↓`/`↑` moves relative to the stale index and skips rows |
| F4 | missed action | One unanswered poll stops all polling for good; Pause/Resume does not restart it; the board sits behind with only the small chip saying STALE |
| F5 | missed action | A mark that gets no answer is silent: no pending state, every retry on that row is dropped without a word, and the cell's "done" flash shows only when the mark failed |
| F6 | wrong report | An older answer (a poll, or the first of two marks) applied after a newer one puts a marked player back on the board and flips the note and Undo label back |
| F7 | wrong report | A server that has not completed its first poll (restart, slow first poll) is shown as green "updated just now", restored picks and all |
| F8 | wrong report | During a platform pause the chip pulses "NO PICKS · 4m 42s ago" while the server says `picks_stale: false` and the alert strip is silent |
| F9 | wrong report | A mark of a player sync already took says "Marked taken", pushes an Undo entry that does nothing, and the next `u` says "Undone" while the real mis-mark stays |
| F10 | wrong report | With the board failed or not built the header says "Slot unresolved · board is still usable" and the sides say "No roster yet" / "No picks yet" |

Known and not counted: `docs/qa-desktop-known.md` (the 140-row cap) and F7 of `docs/reviews/draft-sync-2026-12-25.md` (Undo of a hand pick sync has taken over answers 200 and says "Undone"). F9 below is the mark-side twin of that F7 and says so.

## How it was driven

* Server: `/tmp/q20864/server.py` (appendix A). `create_app(service, warm=False)`; `service.board` / `service.usage` from `load_board` / `load_usage_table` of `scripts/qa_board_fixture.py` over the pinned `scripts/fixtures/qa-board-*.json` (League B `espn_davis_drive`, 8 teams × 16 rounds, 3,302 entries; League A `sleeper_boyfun`, 10 × 20, 7,626 entries); `_gap_cache = {}` and `_bye_cache = {}` set in every process; a temporary `state_dir`; `config.model_copy(update={'league_id': 'L1'})`. A `FakeSync` (the draft-sync review's `FakeSync`) is injected and `service.start()` is called, so the poll loop runs and the page does not report a dead feed after 30 s. Harness-only control routes (`/__ctl/feed`, `/skew`, `/board`, `/rename`) exist in that file only. No network, no ESPN/Sleeper adapter was needed for the page cases, so the `EspnAdapter`/`MockTransport` route in the brief was not used; the feed cases drive `service.health` through the same `poll_once` the real adapters use.
* Browser: `/tools/current/bin/chromium --headless=new --no-sandbox --blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4`, driven by `/tmp/q20864/lib.mjs` (appendix B: node 22's `WebSocket`, no packages). `matchMedia('(hover:hover)')` is `true` in every run (printed as `hover=true`). Mouse and keys are real `Input.dispatch*` events at real coordinates. A wrapper around `fetch` injected before the page script (`Page.addScriptToEvaluateOnNewDocument`) can delay, hold, fail or rewrite a *real* answer; for the 3-hour run it also replaces `setTimeout/setInterval/Date/performance.now` with a virtual clock.
* Proof the set-up is right: `BOOT` from `tests/test_ui_desktop.py` (extracted with `ast`, since the module cannot be imported without playwright) was booted, and tests of that file were redone with the driver; they give what the file expects:

```
PASS button_reads_taken_when_next_mark_not_mine  next_mark={"pick_no":1,"slot":1,"is_mine":false} btn=TAKEN hover=true
PASS size_floor (40x96)  96x40
PASS button_reads_draft_him_when_next_mark_mine  next_mark={"pick_no":8,"slot":8,"is_mine":true} btn=DRAFT HIM bg=rgb(70, 207, 156)
PASS row_double_click_marks_exactly_once  label after dblclick="Undo: Player 001"; after one undo disabled=true; posts=["/api/taken p001","/api/taken/undo p001"]
PASS undo_survives_a_page_reload  server undo={"available":true,"player_id":"p002","name":"Player 002"} reload label ok=true second reload ok=true final disabled=true
ALL PASS
```

(tests redone: `test_button_reads_taken_when_the_next_mark_is_not_mine`, `test_row_action_button_meets_the_desktop_size_floor`, `test_button_reads_draft_him_when_the_next_mark_is_mine`, `test_row_double_click_marks_exactly_once`, `test_undo_survives_a_page_reload`.)
* Player ids from the pinned boards are masked as `#` in the outputs below; names are the boards' own. League id is `L1`. No cookie, token, claim id or real league/team id appears anywhere.

---

## F1. The row leaves under the pointer; a second click within the answer time marks the next player

*Severity: wrong action.*

* **Where.** `index.html:2351-2358` (`markTaken`: the answer goes to `applyState`), `:2042-2045` (`reconcile` removes the row), `:1260-1264` (the button's `click`), `:2349` (the only guard: `S.markPending[id]`, per id and only until the answer arrives).
* **Input.** Real server, League B, slot 8, no picks. Mouse click on the first row's button, then a second click **on the same coordinates** after a gap. (A) a double click: gap 0, 60, 150, 300 ms. (B) two different rows: click row 1's button, then row 2's button (coordinates read before the first click), gap 0, 30, 80, 150 ms. The POST is answered in 30–34 ms on this machine (`out/s2f.txt`: `answerMs` 30, 30, 31, 32, 33, 34).
* **What happens.** Once the answer lands the marked row is gone and everyone below moves up one place. The second click lands on the player who slid into the place: (A) from a 60 ms gap the double click marks Jahmyr Gibbs **and** Bijan Robinson, message and Undo name Bijan only; (B) from 30 ms the click aimed at Bijan (row 2) marks Puka Nacua (row 3). The note names the player the server marked, so nothing looks wrong, but it is not the player the click was aimed at.
* **What should happen, and the written source.** `index.html:487-495` ("THE BOARD MUST NOT MOVE UNDER THE CURSOR") is written for the panel above the board; the same contract applies to the row. `index.html:1275-1278` and `tests/test_ui_desktop.py::test_row_double_click_marks_exactly_once` ("One undo must clear it"): a double click must record one player. The test's `dblclick` has no gap, so both clicks land before the answer and it cannot see this.
* **Who notices, and when.** Eric, only if he reads the note after a double click or after two quick marks in a row; the wrong player is then on the server and has to be undone. On the night: a mistaken double click on the button (the button is 96×40, the same place for the row below), or marking two players seen in the room one after the other.
* **Smallest fix in words.** Do not remove the marked row from under the pointer for the length of the existing 1.2 s flash (keep it in place, disabled, then drop it), or ignore a click on a row whose player changed since the pointer went down.

Reproduction (`/tmp/q20864/s2a.mjs`, core; `reset()` undoes all hand picks and reloads):

```js
console.log('== A. one fast double click on the button (no gap), then a 150 ms human double click, then 300 ms');
for (const gap of [0, 60, 150, 300]) {
  await reset(tab);
  const s0 = await snap(tab); const first = s0.best[0].name, second = s0.best[1].name;
  const r = await tab.rect(BTN(1));
  const x = r.x + r.w / 2, y = r.y + r.h / 2;
  await tab.eval(`__net.log.length = 0`);
  await tab.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });
  await tab.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
  await tab.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  if (gap) await sleep(gap);
  await tab.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 2 });
  await tab.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 2 });
  await sleep(1500);
  const s = await snap(tab); const posts = await tab.eval(`__net.log.filter(x=>x.method==='POST').map(x=>x.url.replace(location.origin,'')+' '+x.pid)`);
  console.log(`gap ${gap}ms: intended ${J(first)} (next row was ${J(second)}); POSTs ${J(posts)}; server manual ${J(await manual())}; message ${J(s.note.text)}; undo ${J(s.undo.label)}`);
}

console.log('\n== B. two DIFFERENT rows: click row 1 button, then row 2 button (coordinates read before the first click) at 30/80/150 ms');
for (const gap of [0, 30, 80, 150]) {
  await reset(tab);
  const s0 = await snap(tab); const names = s0.best.slice(0, 4).map(r => r.name);
  const r1 = await tab.rect(BTN(1)), r2 = await tab.rect(BTN(2));
  await tab.eval(`__net.log.length = 0`);
  await tab.clickAt(r1.x + r1.w / 2, r1.y + r1.h / 2); if (gap) await sleep(gap);
  await tab.clickAt(r2.x + r2.w / 2, r2.y + r2.h / 2);
  await sleep(1500);
  const s = await snap(tab); const posts = await tab.eval(`__net.log.filter(x=>x.method==='POST').map(x=>x.pid)`);
  const ids = s0.best.slice(0, 4).map(r => r.id);
  console.log(`gap ${gap}ms: aimed at ${J(names.slice(0, 2))}; board order was ${J(names)}; POSTed ids ${J(posts)} = ${J(posts.map(p => names[ids.indexOf(p)]))}; message ${J(s.note.text)}; undo label ${J(s.undo.label)}`);
}
```

Output:

```
== A. one fast double click on the button (no gap), then a 150 ms human double click, then 300 ms
gap 0ms: intended "Jahmyr Gibbs" (next row was "Bijan Robinson"); POSTs ["/api/taken #"]; server manual ["#"]; message "Marked taken: Jahmyr Gibbs"; undo "Undo: Jahmyr Gibbs"
gap 60ms: intended "Jahmyr Gibbs" (next row was "Bijan Robinson"); POSTs ["/api/taken #","/api/taken #"]; server manual ["#","#"]; message "Marked taken: Bijan Robinson"; undo "Undo: Bijan Robinson"
gap 150ms: intended "Jahmyr Gibbs" (next row was "Bijan Robinson"); POSTs ["/api/taken #","/api/taken #"]; server manual ["#","#"]; message "Marked taken: Bijan Robinson"; undo "Undo: Bijan Robinson"
gap 300ms: intended "Jahmyr Gibbs" (next row was "Bijan Robinson"); POSTs ["/api/taken #","/api/taken #"]; server manual ["#","#"]; message "Marked taken: Bijan Robinson"; undo "Undo: Bijan Robinson"

== B. two DIFFERENT rows: click row 1 button, then row 2 button (coordinates read before the first click) at 30/80/150 ms
gap 0ms: aimed at ["Jahmyr Gibbs","Bijan Robinson"]; board order was ["Jahmyr Gibbs","Bijan Robinson","Puka Nacua","Ja'Marr Chase"]; POSTed ids ["#","#"] = ["Jahmyr Gibbs","Bijan Robinson"]; message "Marked taken: Bijan Robinson"; undo label "Undo: Bijan Robinson"
gap 30ms: aimed at ["Jahmyr Gibbs","Bijan Robinson"]; board order was ["Jahmyr Gibbs","Bijan Robinson","Puka Nacua","Ja'Marr Chase"]; POSTed ids ["#","#"] = ["Jahmyr Gibbs","Puka Nacua"]; message "Marked taken: Puka Nacua"; undo label "Undo: Puka Nacua"
gap 80ms: aimed at ["Jahmyr Gibbs","Bijan Robinson"]; board order was ["Jahmyr Gibbs","Bijan Robinson","Puka Nacua","Ja'Marr Chase"]; POSTed ids ["#","#"] = ["Jahmyr Gibbs","Puka Nacua"]; message "Marked taken: Puka Nacua"; undo label "Undo: Puka Nacua"
gap 150ms: aimed at ["Jahmyr Gibbs","Bijan Robinson"]; board order was ["Jahmyr Gibbs","Bijan Robinson","Puka Nacua","Ja'Marr Chase"]; POSTed ids ["#","#"] = ["Jahmyr Gibbs","Puka Nacua"]; message "Marked taken: Puka Nacua"; undo label "Undo: Puka Nacua"
```

---

## F2. Enter in the search box marks the first match, not the highlighted row, once the highlight is in Grab now

*Severity: wrong action (the green "↵ marks …" hint names the real target; nothing else does).*

* **Where.** `index.html:2302-2328` (`enterTarget`) and `:2464-2467` (the Enter branch of the typing handler). `enterTarget` honours the highlight only when `S.sel.scope === "best"`; otherwise it falls back to `body.firstElementChild` (`:2325`).
* **Input.** League A, slot 4, 29 picks made, so Grab now holds rows. Focus the search box, type `ja` (highlight goes to the first match, Jalen Hurts), press `↑` (the arrows move through Grab now and then the board, `:2480-2488`; the highlight lands on Jeremiyah Love in Grab now), press Enter.
* **What happens.** The highlighted row is Jeremiyah Love (class `sel`); Enter marks Jalen Hurts and says "Marked taken: Jalen Hurts".
* **What should happen, and the written source.** Search placeholder `index.html:963` "Enter marks the highlighted"; legend `:782` "enter mark highlighted"; help `:898` "mark the highlighted player as taken"; the comment at `:2317-2319` "Prefer the HIGHLIGHTED row … what is highlighted is the user's actual choice".
* **Who notices, and when.** Eric, if he reads the hint or the note after the fact; at pick speed, with eyes on the highlighted row, never before.
* **Smallest fix in words.** If the highlight is in Grab now, make Enter mark that row; or have `↑` stop at the first search match while a query is present.

Reproduction (`/tmp/q20864/s5b.mjs`, section 5b):

```js
console.log('\n== 5b. query typed, ArrowUp into the Grab-now rows, Enter');
await tab.key('/'); await sleep(100); await tab.type('ja'); await sleep(400);
let s = await snap(tab); console.log('enter hint', J(s.enterHint), '| highlighted', J(await selRow()));
await tab.key('ArrowUp'); await sleep(150); let h = await selRow(); s = await snap(tab);
console.log('after ArrowUp: highlighted', J(h), '| hint still says', J(s.enterHint));
await tab.eval(`__net.log.length=0`); await tab.key('Enter'); await sleep(600);
const posts = await tab.eval(`__net.log.filter(x=>x.method==='POST').map(x=>x.pid)`); s = await snap(tab);
console.log('Enter marked id', J(posts), '| highlighted row was', J(h && h.id + ' ' + h.name), '| message', J(s.note.text));
await tab.eval(`document.getElementById('q').value=''; document.getElementById('q').dispatchEvent(new Event('input'))`);
```

Output (League A, `s5b`):

```
== 5b. query typed, ArrowUp into the Grab-now rows, Enter
enter hint "↵ marks Jalen Hurts" | highlighted {"id":"#","name":"Jalen Hurts","scope":"bestBody","idx":5}
after ArrowUp: highlighted {"id":"#","name":"Jeremiyah Love","scope":"grabBody","idx":4} | hint still says "↵ marks Jalen Hurts"
Enter marked id ["#"] | highlighted row was "# Jeremiyah Love" | message "Marked taken: Jalen Hurts"
```

---

## F3. `↓` / `↑` move relative to a stale index after the list shifts under the highlight

*Severity: wrong action (the new highlight is visible; the previous one was where the eye was).*

* **Where.** `index.html:1466-1474` (`resolveSelection` repaints the selected id but never refreshes `S.selIdx`), `:1476-1485` (`moveSelection` starts from `S.selIdx`).
* **Input.** League B, 20 picks made. Blur the search box, press `↓` 8 times (highlight: DeVonta Smith, 3rd row of the board after Grab now). The feed then delivers three more picks that were rows above him; he is now 2nd. Press `↓` once.
* **What happens.** The highlight stays on DeVonta Smith after the shift, then one `↓` jumps to Emeka Egbuka, **six** rows further down; the row directly below him (Josh Allen) is skipped. The same happens after a re-sort or a filter change that moves the highlighted row. (League A repeat, `out/s5b.txt`: four rows skipped.)
* **What should happen, and the written source.** Help panel `index.html:899` "move the highlight" and the legend (`:783`) "move selection": one `↓` is one row from the highlighted row. `select()` (`:1429-1446`) does refresh `selIdx`; only the repaint path does not.
* **Who notices, and when.** Eric, when the feed delivers picks while he is arrowing to a player, which is exactly when he is on the board.
* **Smallest fix in words.** In `resolveSelection`, when the selected id is still present, set `S.selIdx` to its index.

Reproduction (`/tmp/q20864/s5.mjs`, section 5a):

```js
console.log('== 5a. ArrowDown after the list shifted under the highlight (sync removed 3 rows above it)');
await tab.key('Escape'); await sleep(200);
for (let i = 0; i < 8; i++) await tab.key('ArrowDown');
let before = await selRow(); let list0 = await names();
const pos0 = list0.findIndex(x => x.startsWith(before.id + ' '));
console.log('highlight', J(before), 'best list position', pos0, '| next row in list would be', J(list0[pos0 + 1]));
await ctl(PORT, 'feed', { picks: 23, status: 'drafting' }); await sleep(1800);
let mid = await selRow(); let list1 = await names(); const pos1 = list1.findIndex(x => x.startsWith(before.id + ' '));
console.log('after sync took 3 players above: highlight', J(mid), '| its position now', pos1, '| the row below it is', J(list1[pos1 + 1]));
await tab.key('ArrowDown'); await sleep(200); const after = await selRow();
console.log('pressed ArrowDown once -> highlight now', J(after), `(rows skipped: ${list1.findIndex(x => x.startsWith(after.id + ' ')) - pos1 - 1})`);

```

Output (League B, `s5`):

```
== 5a. ArrowDown after the list shifted under the highlight (sync removed 3 rows above it)
highlight {"id":"#","name":"DeVonta Smith","scope":"bestBody","idx":8} best list position 5 | next row in list would be "# Josh Allen"
after sync took 3 players above: highlight {"id":"#","name":"DeVonta Smith","scope":"bestBody","idx":2} | its position now 2 | the row below it is "# Josh Allen"
pressed ArrowDown once -> highlight now {"id":"#","name":"Emeka Egbuka","scope":"bestBody","idx":9} (rows skipped: 6)
```

---

## F4. One unanswered poll stops polling for good; Pause/Resume does not bring it back

*Severity: missed action (the chip does say STALE; nothing says what to do, and nothing recovers).*

* **Where.** `index.html:2259-2285`: `poll()` returns at `:2260` whenever `S.inflight` is true, and `S.inflight` is cleared only when the `fetch` settles (`:2284`). There is no timeout or abort. `setPaused(false)` (`:2418`) calls `poll()` and meets the same guard.
* **Input.** The page is healthy; one `GET /api/state` never gets an answer (a Wi-Fi blip that eats the response; the browser does not give up on such a request for minutes). The server stays healthy and goes on syncing (it moves from pick 21 to pick 31 during the test).
* **What happens.** No further `GET /api/state` is ever sent (3 sent in 60 s, the 3rd is the stuck one). The chip goes "slow · updated 15s ago" at 15 s and "STALE · last updated …" at 31 s and stays there; no alert strip, board not dimmed, rows still markable. After 60 s the page shows pick 21, the server pick 31. Pausing and resuming sends nothing.
* **What should happen, and the written source.** `server/app.py:1-8`: a slow upstream "only makes the staleness indicator climb, which is exactly the information the user needs" — the server side keeps that promise; the page's `index.html:2612-2613` ("the page can never look fresher than it is, even if polling has died completely") only promises the indicator. A poll loop that cannot restart while the server is healthy is outside what either comment accepts; the `Not updating` alert and the dimmed board (`:1768`, `:2237`) exist for exactly this and never trigger because `fetchFail` stays 0.
* **Who notices, and when.** Eric, if he looks at a 12 px chip; the board is behind by every pick since the blip.
* **Smallest fix in words.** Abort the poll's `fetch` after a few seconds (an `AbortController`) so it counts as a failed try and the next tick polls again.

Reproduction (`/tmp/q20864/s3c.mjs`):

```js
const tab = await Tab.open(`http://127.0.0.1:${PORT}/`); await sleep(2500);
console.log('one poll gets no answer (connection black-holed); the server itself stays healthy and keeps syncing');
await tab.eval(`__net.add({url:'/api/state', method:'GET', hang:true, once:true})`);
const t0 = Date.now();
for (const w of [3, 15, 31, 45, 60]) {
  await sleep(Math.max(0, w * 1000 - (Date.now() - t0)));
  if (w === 45) { await ctl(PORT, 'feed', { picks: 30, status: 'drafting' }); }
  const s = await snap(tab); const g = await tab.eval(`__net.log.filter(x=>x.method==='GET' && x.url.includes('/api/state')).length`);
  console.log(`  +${w}s chip=${J(s.sync.text)} [${s.sync.cls}] alert=${J(s.alert)} dim=${/lastknown/.test(s.boardCls)} pick=${J(s.pickNo)} (server is at pick ${(await state(PORT)).clock.current_pick}) | state GETs sent so far ${g}`);
}
console.log('  now Pause then Resume:'); await tab.key(' '); await sleep(300); await tab.key(' '); await sleep(3500);
let s = await snap(tab); console.log(`  after resume: chip=${J(s.sync.text)} pick=${J(s.pickNo)} GETs ${await tab.eval(`__net.log.filter(x=>x.method==='GET').length`)}`);
```

Output:

```
one poll gets no answer (connection black-holed); the server itself stays healthy and keeps syncing
  +3s chip="updated 3s ago" [] alert=null dim=false pick="PICK 21" (server is at pick 21) | state GETs sent so far 3
  +15s chip="slow · updated 15s ago" [warn] alert=null dim=false pick="PICK 21" (server is at pick 21) | state GETs sent so far 3
  +31s chip="STALE · last updated 15:02:32" [bad] alert=null dim=false pick="PICK 21" (server is at pick 21) | state GETs sent so far 3
  +45s chip="STALE · last updated 15:02:32" [bad] alert=null dim=false pick="PICK 21" (server is at pick 21) | state GETs sent so far 3
  +60s chip="STALE · last updated 15:02:32" [bad] alert=null dim=false pick="PICK 21" (server is at pick 31) | state GETs sent so far 3
  now Pause then Resume:
  after resume: chip="STALE · last updated 15:02:32" pick="PICK 21" GETs 3
```

---

## F5. A mark with no answer is silent, blocks every retry, and the "done" flash shows only when the mark failed

*Severity: missed action.*

* **Where.** `index.html:2349-2365` (`markTaken`: `S.markPending[id]` is cleared only in `.then`/`.catch`; no timeout), `:1279-1288` (`fireMark` returns silently when the id is pending), `:1290-1304` (`flashMark`, 1.2 s), `:2351-2358` (on success the row is removed, taking the flashed button with it).
* **Input.** League B. (a) The POST for the first row never gets an answer; wait 20 s; click the same row again at 2.3 s. (b) The POST is answered 422 (the id is no longer on the board; reproduced with updates paused and the board rebuilt without him; the server's own answer is `422 {"detail":"'#' is not on the board, so nothing was recorded."}`) or 500.
* **What happens.** (a) The cell flashes "TAKEN" in its done style for 1.2 s, then goes back to normal; the note stays empty, Undo stays disabled, the chip says "updated 2s ago" (polls still work), no alert. At 2.3 s the second click sends **0** POSTs and says nothing; the same at 20 s. The row stays live and dead until reload. (b) The cell shows the done style for 1.2 s **after the failure**, while the red "Mark taken failed: …" appears 900 px away in the 11 px note (capped at 250 px, `:529`). On a successful mark the flash is never seen (the row is gone in the same task; `flash null` at 120 ms in `out/s2e.txt`), so the cell's "done" appears only for marks that did not happen. At Eric's own turn the flashed label is "DRAFTED" (`:1294`; read from the code, not run on the failure path).
* **What should happen, and the written source.** `index.html:168-172`: "A live-looking button that does nothing is what read as a freeze". `:470-471` (F3): the confirmation belongs in the clicked cell — which implies it confirms something that happened.
* **Who notices, and when.** Eric, on a slow link or a hung server: he sees "TAKEN"/"DRAFTED", thinks the pick is recorded, or clicks again and nothing answers.
* **Smallest fix in words.** Flash only after the answer is 2xx; mark the row/button "sending…" while pending; time the POST out (~5 s), clear `markPending`, and say so.

Reproduction (`/tmp/q20864/s2c.mjs`, sections D and F):

```js
console.log('== D. 422: the row is for an id the board no longer has (updates paused, board rebuilt without him)');
{ await reset(tab); const s0 = await snap(tab); const A = s0.best[0];
  await tab.key(' '); await sleep(200); // pause
  await ctl(PORT, 'board', { drop: [A.id] });
  const st = await fetch(`http://127.0.0.1:${PORT}/api/taken`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ player_id: A.id }) });
  console.log('direct POST to server:', st.status, (await st.text()).slice(0, 220));
  await tab.eval(`__net.log.length=0`);
  await tab.click(BTN(1)); await sleep(150);
  console.log('150ms after click, the cell reads:', J(await tab.eval(btnState(A.id))));
  await sleep(1300);
  const s = await snap(tab); console.log('1.45s after click:', brief(s), '| cell', J(await tab.eval(btnState(A.id))), '| sync chip', J(s.sync.text), '| server manual', J(await info()), '| POST', J(await tab.eval(`__net.log.map(x=>x.url.replace(location.origin,'')+' '+x.status)`)));
  await tab.key(' '); await sleep(300); await ctl(PORT, 'board', {});
}

// ... (E: 500 and Undo, same shape; see out/s2c.txt) ...
console.log('\n== F. no answer for 20 s (POST never answered)');
{ await reset(tab); const s0 = await snap(tab); const A = s0.best[0];
  await tab.eval(`__net.rules.length=0; __net.add({url:'/api/taken', pid:${J(A.id)}, hang:true, once:true})`);
  await tab.click(BTN(1)); const t0 = Date.now();
  for (const at of [500, 2000, 5000, 10000, 20000]) {
    await sleep(Math.max(0, at - (Date.now() - t0))); const s = await snap(tab);
    console.log(`+${at}ms: cell ${J(await tab.eval(btnState(A.id)))} note ${J(s.note.text)} undo ${J(s.undo.label)} sync ${J(s.sync.text)} alert ${J(s.alert)}`);
    if (at === 2000) { await tab.eval(`__net.log.length=0`); await tab.click(BTN(1)); await sleep(300); const s2 = await snap(tab); console.log(`   (clicked the same row again at +2.3s: POSTs sent ${await tab.eval(`__net.log.filter(x=>x.method==='POST').length`)}, cell ${J(await tab.eval(btnState(A.id)))}, note ${J(s2.note.text)})`); }
  }
  console.log('server manual', J(await info()));
}
```

Output:

```
== D. 422: the row is for an id the board no longer has (updates paused, board rebuilt without him)
direct POST to server: 422 {"detail":"'#' is not on the board, so nothing was recorded."}
150ms after click, the cell reads: "TAKEN [is-done]"
1.45s after click: note="Mark taken failed: Jahmyr Gibbs" (red) undo="Undo" (disabled) top3=["Jahmyr Gibbs","Bijan Robinson","Puka Nacua"] | cell "TAKEN" | sync chip "updated 2s ago" | server manual [] | POST ["/api/taken 422"]

== E. 500 from the server
150ms after click, the cell reads: "TAKEN [is-done]" | note {"text":"Mark taken failed: Jahmyr Gibbs","err":true}
1.45s: note="Mark taken failed: Jahmyr Gibbs" (red) undo="Undo" (disabled) top3=["Jahmyr Gibbs","Bijan Robinson","Puka Nacua"] | cell "TAKEN"
...
== F. no answer for 20 s (POST never answered)
+500ms: cell "TAKEN [is-done]" note "" undo "Undo" sync "updated just now" alert null
+2000ms: cell "TAKEN" note "" undo "Undo" sync "updated 2s ago" alert null
   (clicked the same row again at +2.3s: POSTs sent 0, cell "TAKEN", note "")
+5000ms: cell "TAKEN" note "" undo "Undo" sync "updated 1s ago" alert null
+10000ms: cell "TAKEN" note "" undo "Undo" sync "updated 2s ago" alert null
+20000ms: cell "TAKEN" note "" undo "Undo" sync "updated 2s ago" alert null
server manual []

s2e (a successful mark, cell read 120 ms after the click):
mark 1: row Jaxon Smith-Njigba button read "DRAFT HIM" flash null | server recorded pick 8 "Jaxon Smith-Njigba" mine=true | message "Marked taken: Jaxon Smith-Njigba" | top "PICK 9" next btn "DRAFT HIM"
```

---

## F6. An older answer applied after a newer one puts the marked player back

*Severity: wrong report (for up to one poll, 2 s; the row can be re-marked in that window).*

* **Where.** `index.html:2249-2255` (`applyState` applies whatever arrives, in arrival order) from three callers: `poll` (`:2267-2271`), `markTaken` (`:2358`), `undoTaken` (`:2380`, `:2402`). Nothing orders them (no sequence number, no `In-Flight` guard against a poll that started before a mark).
* **Input.** (C1) Mark A, answer held 700 ms; 100 ms later mark B (answered at once). (C3) A poll's answer held 500 ms while a mark is answered at once. The hold stands in for the network delivering out of order; the server answered both correctly and in order.
* **What happens.** (C1) At 0.4 s B is gone and the note says "Marked taken: Bijan Robinson"; at 0.9 s A's older answer lands: B is back on the board with a live "TAKEN" button, the note and the Undo label say Gibbs again; the next poll (3.1 s) removes B. (C3) The marked player is gone for ~0.4 s and reappears for the rest of the poll interval. Clicking the reappeared B sends a mark the server ignores; the page says "Marked taken: Bijan Robinson" and pushes a second stack entry, so after Undo ×2 (both real picks undone) a third Undo is still enabled and says "Undone: Bijan Robinson" for a no-op.
* **What should happen, and the written source.** `index.html:1275-1278` ("the row leaves the board on the next poll"): a marked row does not come back; the comment at `:2208` (server truth decides Undo).
* **Who notices, and when.** Rarely: the race needs a poll in flight while a mark is made (about 1 in 60 marks at 30 ms answers on a 2 s poll), or a slow link, where it is likely.
* **Smallest fix in words.** Number requests; drop an answer that is older than the newest one already applied (or skip applying a poll answer when a mark/undo was sent after it).

Reproduction (`/tmp/q20864/s2b.mjs` C1, `s2b2.mjs`, C3):

```js
console.log('== C1. answers in the wrong order: mark A (answer held 700 ms), mark B 100 ms later (answer at once)');
{ await reset(tab); const s0 = await nm(); const [A, B] = [s0.best[0], s0.best[1]];
  await tab.eval(`__net.rules.length=0; __net.add({url:'/api/taken', pid:${J(A.id)}, after:700})`);
  await tab.click(BTN(1)); await sleep(100); await tab.click(BTN(2));
  await sleep(300); let s = await nm(); console.log(`t+0.4s (B answered, A's answer still held): ${brief(s)}`);
  await sleep(500); s = await nm(); console.log(`t+0.9s (A's older answer applied): ${brief(s)}; B on board: ${s.best.some(r => r.id === B.id)} (B btn ${J(s.best.find(r => r.id === B.id)?.btn)}); server manual ${J(await info())}`);
  await sleep(2200); s = await nm(); console.log(`t+3.1s (next poll): ${brief(s)}`);
}
// ...
console.log('\n== C3. an older POLL answer lands after the mark answer');
{ await reset(tab); const s0 = await nm(); const A = s0.best[0];
  await tab.eval(`__net.rules.length=0; __net.add({url:'/api/state', method:'GET', after:500})`);
  // wait until a poll is in flight, then click mark
  for (let i = 0; i < 100; i++) { if (await tab.eval(`__net.inflight`) > 0) break; await sleep(40); }
  await sleep(60); await tab.click(BTN(1));
  const trace = [];
  for (let k = 0; k < 9; k++) { await sleep(120); const s = await nm(); trace.push(`${(k + 1) * 120}ms: A on board=${s.best.some(r => r.id === A.id)} undo=${J(s.undo.label)} note=${J(s.note.text)}`); }
  console.log(trace.join('\n')); console.log('server manual', J(await info()));
  await tab.eval(`__net.rules.length=0`);
}
```

Output:

```
== C1. answers in the wrong order: mark A (answer held 700 ms), mark B 100 ms later (answer at once)
t+0.4s (B answered, A's answer still held): note="Marked taken: Bijan Robinson" undo="Undo: Bijan Robinson" board=["Puka Nacua","Ja'Marr Chase","Jonathan Taylor"]
t+0.9s (A's older answer applied): note="Marked taken: Jahmyr Gibbs" undo="Undo: Jahmyr Gibbs" board=["Bijan Robinson","Puka Nacua","Ja'Marr Chase"]; B on board: true (B btn "TAKEN"); server manual ["#","#"]
t+3.1s (next poll): note="Marked taken: Jahmyr Gibbs" undo="Undo: Jahmyr Gibbs" board=["Puka Nacua","Ja'Marr Chase","Jonathan Taylor"]
...
== C3. an older POLL answer lands after the mark answer
120ms: A on board=false undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
240ms: A on board=false undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
360ms: A on board=false undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
480ms: A on board=true undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
600ms: A on board=true undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
720ms: A on board=true undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
840ms: A on board=true undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
960ms: A on board=true undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
1080ms: A on board=true undo="Undo: Jahmyr Gibbs" note="Marked taken: Jahmyr Gibbs"
server manual ["#"]

s2b2 (the stale-row click, then Undo x4; s2b2.mjs repeats C1, then clicks the reappeared row and presses Undo):
A Jahmyr Gibbs # B Bijan Robinson #
B reappeared: true | undo Undo: Jahmyr Gibbs | note Marked taken: Jahmyr Gibbs
before undo #1: label "Undo: Bijan Robinson" disabled false server manual ["#","#"]
  undo #1: POST ["/api/taken/undo #"] note "Undone: Bijan Robinson" server manual ["#"] board top ["Bijan Robinson","Puka Nacua"]
before undo #2: label "Undo: Jahmyr Gibbs" disabled false server manual ["#"]
  undo #2: POST ["/api/taken/undo #"] note "Undone: Jahmyr Gibbs" server manual [] board top ["Jahmyr Gibbs","Bijan Robinson"]
before undo #3: label "Undo: Bijan Robinson" disabled false server manual []
  undo #3: POST ["/api/taken/undo #"] note "Undone: Bijan Robinson" server manual [] board top ["Jahmyr Gibbs","Bijan Robinson"]
before undo #4: label "Undo" disabled true server manual []
  undo #4: POST [] note "Undone: Bijan Robinson" server manual [] board top ["Jahmyr Gibbs","Bijan Robinson"]
```

---

## F7. A feed that has not completed its first poll is shown as fresh

*Severity: wrong report.*

* **Where.** `index.html:1681-1686` (`ageSeconds`: `age_s` null becomes `0`, then the page adds the time since *this page* received the answer, which resets every 2 s), `:1722-1743` (`renderSync`); `server/state.py:630` (`age_s: None`), `draft/service.py:144-148` (`status()` is `"starting"` until the first success when there is no error yet).
* **Input.** The server is restarted in the middle of a draft; its state file restores 20 picks (`service.py:463` `restore`, `:508` "SHOWN AT ONCE, NOT TRUSTED") and its first poll to the platform takes 60 s (a slow ESPN/Sleeper answer; a hung connection would do the same).
* **What happens.** For all 50 s watched the chip reads `updated just now` in the "ok" colour; the server says `status: "starting"`, `poll_count: 0`, `age_s: null`; the tooltip says "polls 0 · feed starting", but the visible text claims a fresh update. The 20 restored picks are shown as the live draft. When the first poll fails at once instead, the page is right ("Feed failing · last good —", alert, dimmed board).
* **What should happen, and the written source.** `index.html:2612-2613`: "the page can never look fresher than it is"; `service.py:508`: restored picks are shown but "NOT TRUSTED".
* **Who notices, and when.** Eric, after a deploy or crash mid-draft with the platform slow: for as long as the first poll takes (up to the adapter's timeout) the chip lies, and the draft may have moved on.
* **Smallest fix in words.** In `renderSync`, treat `sync.status === "starting"` (or `age_s == null`) as its own state: "waiting for the feed · picks are from disk".

Reproduction (`/tmp/q20864/s3b.mjs`, 3d-1; `delay` makes the injected sync sleep before answering):

```js
// seed a state file with 20 synced picks
let srv = await bootServer({ league: 'espn_davis_drive', picks: 20, status: 'drafting', slot: 8, port: PORT, state: sdir, poll: 0.5 }); await sleep(1500); srv.kill(); await sleep(800);

console.log('== 3d-1. server restarted mid-draft; its first poll to the platform takes 60 s (picks restored from disk)');
srv = await bootServer({ league: 'espn_davis_drive', picks: 20, status: 'drafting', slot: 8, port: PORT, state: sdir, fresh: false, sync: 2, delay: 60, poll: 0.5 });
let tab = await Tab.open(`http://127.0.0.1:${PORT}/`); let t0 = Date.now();
for (const w of [2, 8, 20, 35, 50]) { await sleep(Math.max(0, w * 1000 - (Date.now() - t0))); await line(tab, t0); }
const s = await snap(tab); console.log('  tooltip:', J(s.sync.title), '| first recent pick', J(s.picks[0]));
await tab.close(); srv.kill(); await sleep(800);
```

Output:

```
== 3d-1. server restarted mid-draft; its first poll to the platform takes 60 s (picks restored from disk)
  +  2s  chip="updated just now" [ok] alert=null dim=false pick="PICK 21" recent=12 | server: status=starting age=null err=null polls=0
  +  8s  chip="updated just now" [ok] alert=null dim=false pick="PICK 21" recent=12 | server: status=starting age=null err=null polls=0
  + 20s  chip="updated just now" [ok] alert=null dim=false pick="PICK 21" recent=12 | server: status=starting age=null err=null polls=0
  + 35s  chip="updated just now" [ok] alert=null dim=false pick="PICK 21" recent=12 | server: status=starting age=null err=null polls=0
  + 50s  chip="updated just now" [ok] alert=null dim=false pick="PICK 21" recent=12 | server: status=starting age=null err=null polls=0
  tooltip: "last pick 55s ago ago  ·  polls 0  ·  feed starting" | first recent pick "20Chase BrownRBCINT4"
```

---

## F8. A platform pause shows the pulsing "NO PICKS" alarm; the server and the alert strip say it is not one

*Severity: wrong report (false alarm).*

* **Where.** `index.html:1728-1733` (the chip's `dead` branch compares `picks_silent_s` with the limit and ignores the pause); `:1778` (the alert strip uses the server's `picks_stale`, which is `false` while paused); `state.py:652`; `service.py:115-117` and `:163-169`.
* **Input.** League A, 20 picks, draft status `paused` (Sleeper publishes one, `PAUSED_STATUS`), silence 260 s and then 350 s (aged by moving the server clock in 4 s steps while the feed stays healthy).
* **What happens.** The chip is the solid orange pulsing `dead` chip, "NO PICKS · 4m 42s ago", while `state.sync.picks_stale` is `false` and no alert is shown. When the draft is un-paused with no pick the alert strip appears.
* **What should happen, and the written source.** `service.py:115-117`: the silence is "still measured and still shown; it is simply not called a failure, because it is quiet on purpose"; `index.html:1779-1781` ("Server-computed, not re-derived here … exactly one definition of silent") is followed by the strip and not by the chip.
* **Who notices, and when.** Eric, for the whole of a commissioner pause; the alarm trains him to ignore the one chip meant for a dead feed.
* **Smallest fix in words.** Drive the chip's `dead` branch from `sync.picks_stale === true`, as the strip does.

Reproduction (`/tmp/q20864/s3a2.mjs`):

```js
let off = 0;
async function skewTo(target) { while (off < target) { off = Math.min(target, off + 4); await ctl(PORT, 'skew', { s: off }); await sleep(380); } }
const line = async (tag) => { const s = await snap(tab); const y = (await state(PORT)).sync;
  console.log(`  ${tag} chip=${J(s.sync.text)} [${s.sync.cls || 'ok'}] alert=${J(s.alert && (s.alert.title + ' / ' + s.alert.msg.slice(0, 60)))} dim=${/lastknown/.test(s.boardCls)} title=${J(s.title)} | server: status=${y.status} age=${y.age_s} silent=${y.picks_silent_s} picks_stale=${y.picks_stale}`); };
console.log('== silent feed (draft status drafting), silence aged by moving the server clock in 4 s steps while the feed stays healthy');
await sleep(3000);
for (const target of [60, 150, 176, 184, 240]) { await skewTo(target - 3); await sleep(2500); await line(`silence≈${target}:`); }
console.log('\n== the platform reports the draft paused');
await ctl(PORT, 'feed', { picks: 20, status: 'paused' }); await sleep(2500);
await line('paused, silence still counted:');
await skewTo(off + 60); await sleep(2500); await line('paused, +60 s:');
console.log('\n== un-pause but no new picks'); await ctl(PORT, 'feed', { picks: 20, status: 'drafting' }); await sleep(2500); await line('drafting again:');
```

Output:

```
== silent feed (draft status drafting), silence aged by moving the server clock in 4 s steps while the feed stays healthy
  silence≈60: chip="updated 1s ago" [ok] alert=null dim=false title="in 3 · audible" | server: status=live age=0.2 silent=71.9 picks_stale=false
  silence≈150: chip="updated 1s ago" [ok] alert=null dim=false title="in 3 · audible" | server: status=live age=0.1 silent=173.3 picks_stale=false
  silence≈176: chip="NO PICKS · 3m 24s ago" [dead] alert="No picks arriving / The feed is answering but has delivered no pick for 3m 24s w" dim=false title="in 3 · audible" | server: status=live age=0.2 silent=204.6 picks_stale=true
  silence≈184: chip="NO PICKS · 3m 35s ago" [dead] alert="No picks arriving / The feed is answering but has delivered no pick for 3m 34s w" dim=false title="in 3 · audible" | server: status=live age=0.3 silent=215.9 picks_stale=true
  silence≈240: chip="NO PICKS · 4m 39s ago" [dead] alert="No picks arriving / The feed is answering but has delivered no pick for 4m 38s w" dim=false title="in 3 · audible" | server: status=live age=0 silent=279.8 picks_stale=true

== the platform reports the draft paused
  paused, silence still counted: chip="NO PICKS · 4m 42s ago" [dead] alert=null dim=false title="in 3 · audible" | server: status=live age=0.2 silent=282.4 picks_stale=false
  paused, +60 s: chip="NO PICKS · 5m 50s ago" [dead] alert=null dim=false title="in 3 · audible" | server: status=live age=0.1 silent=350.7 picks_stale=false

== un-pause but no new picks
  drafting again: chip="NO PICKS · 5m 52s ago" [dead] alert="No picks arriving / The feed is answering but has delivered no pick for 5m 52s w" dim=false title="in 3 · audible" | server: status=live age=0 silent=353.4 picks_stale=true
```

---

## F9. Marking a player sync already took says "Marked taken" and plants an Undo entry that does nothing

*Severity: wrong report. Mark-side twin of F7 in `draft-sync-2026-12-25.md` (undo side, known).*

* **Where.** `index.html:2351-2358` (any 200 is a success: pushes `takenStack`, says "Marked taken"); `server/app.py:101-112` (`api_taken` answers 200 with state whether or not `service.mark_taken` recorded anything — `draft/service.py:1003-1004` returns `False` for an id already taken); `index.html:2395-2402` (Undo pops the stack top).
* **Input.** League B. Hand-mark Derrick Henry (a real mistake). Pause updates. The feed delivers pick 1 = Jahmyr Gibbs. The paused page still shows Gibbs; click his button, then press `u`.
* **What happens.** The server answers 200 and records nothing (`manual` still only Henry). The page says "Marked taken: Jahmyr Gibbs", the Undo label becomes "Undo: Jahmyr Gibbs"; `u` posts an undo for Gibbs, says "Undone: Jahmyr Gibbs"; Henry is still marked (the next `u` would undo him).
* **What should happen, and the written source.** Same as F7 of `draft-sync-2026-12-25.md`: the message should come from what the server did (`state.py:541-553`, `_undo`: "SERVER truth rather than the browser's stack").
* **Who notices, and when.** Eric, after pressing `u` to take back a mistake and seeing a different name; costs one extra keypress at pick speed, or a missed undo if he does not read it.
* **Smallest fix in words.** Same as the draft-sync F7: have `/api/taken` return whether it recorded a pick and word (and stack) from that.

Reproduction (`/tmp/q20864/s2d.mjs`, G3):

```js
console.log('\n== G3. mark a player the sync has already taken (stale row, updates paused), then Undo');
{ await reset(tab); const s0 = await snap(tab); const [A, B] = [s0.best[0], s0.best[1]];
  // first a genuine hand mistake on a different player, Z, so there is something real to undo
  const Z = s0.best[5]; await tab.click(BTN(6)); await sleep(600);
  let s = await snap(tab); console.log('hand-marked Z =', Z.name, '|', brief(s));
  await tab.key(' '); await sleep(200);              // pause: the page now holds a stale board
  await ctl(PORT, 'feed', { picks: 1, status: 'drafting' }); await sleep(1500); // sync delivers pick 1 = first id in board order (A)
  console.log('server manual', J((await info()).manual), 'server synced', (await info()).synced);
  const rowA = await tab.eval(`!!document.querySelector('#bestBody tr.prow[data-id="${A.id}"]')`);
  console.log('page (paused) still shows', A.name, ':', rowA);
  await tab.eval(`__net.log.length=0`); await tab.click(`#bestBody tr.prow[data-id="${A.id}"] button.mark`); await sleep(500); s = await snap(tab);
  console.log('clicked', A.name, '->', brief(s), '| POST', J(await tab.eval(`__net.log.map(x=>x.url.replace(location.origin,'')+' '+x.pid+' '+x.status)`)), '| server manual', J((await info()).manual), '(Z id', Z.id + ')');
  await tab.key('u'); await sleep(600); s = await snap(tab);
  console.log('pressed u ->', brief(s), '| server manual', J((await info()).manual), ' <- Z', Z.name, 'is still marked?', (await info()).manual.includes(Z.id));
}
```

Output:

```
== G3. mark a player the sync has already taken (stale row, updates paused), then Undo
hand-marked Z = Derrick Henry | note="Marked taken: Derrick Henry" undo="Undo: Derrick Henry" top3=["Jahmyr Gibbs","Bijan Robinson","Puka Nacua"]
server manual ["#"] server synced 1
page (paused) still shows Jahmyr Gibbs : true
clicked Jahmyr Gibbs -> note="Marked taken: Jahmyr Gibbs" undo="Undo: Jahmyr Gibbs" top3=["Bijan Robinson","Puka Nacua","Ja'Marr Chase"] | POST ["/api/taken # 200"] | server manual ["#"] (Z id #)
pressed u -> note="Undone: Jahmyr Gibbs" undo="Undo: Derrick Henry" top3=["Bijan Robinson","Puka Nacua","Ja'Marr Chase"] | server manual ["#"]  <- Z Derrick Henry is still marked? true
```

---

## F10. With no usable board the header says "Slot unresolved · board is still usable"

*Severity: wrong report.*

* **Where.** `index.html:1628-1630` (`clock.my_slot == null` → "Slot unresolved … board is still usable"), `:1856-1862`, `:2171-2172`; `server/state.py:660-670` (the payload for a missing board has no `clock`, `roster`, `recent_picks`).
* **Input.** Board build failed (`board_error` set) or still building (a restart on a cold cache takes "a minute or two", `state.py:664-667`), with 20 picks in the session.
* **What happens.** The centre panel is right ("The board is not usable" / "Board not ready"). The header says "PICK —" and, in the clock slot, "Slot unresolved · board is still usable · no countdown until your slot is known"; the left column says "No roster yet."; the right "No picks yet." although the session holds 20 picks and the slot is known.
* **What should happen, and the written source.** `index.html:2004` / `state.py:660-667`: the board is not usable. The header contradicts the panel beneath it.
* **Who notices, and when.** Eric, during a restart or a failed build mid-draft.
* **Smallest fix in words.** In `renderTop`, when `d.board_ready === false || d.ok === false`, show the not-ready word instead of "Slot unresolved", and keep "No roster/picks yet" for a board that really has none.

Reproduction (`/tmp/q20864/s4b.mjs`):

```js
for (const [label, body] of [['board build failed', { none: true, error: 'boom' }], ['board still building', { none: true }]]) {
  await ctl(PORT, 'board', body); await sleep(2800);
  const s = await snap(tab);
  console.log(`--- ${label}\n  top: ${J(s.pickNo)} ${J(s.pickOf)} | clock ${J(s.clock)} | title ${J(s.title)}\n  notReady ${J(s.notReady)} | alert ${J(s.alert)} | roster ${J(s.roster)} calm ${J(s.rosterCalm)} | picks ${J(s.picks)} ${J(s.picksCalm)} | undo ${J(s.undo)} | rows shown ${s.bestPanelShown} | chip ${J(s.sync.text)}`);
}
await ctl(PORT, 'board', {}); await sleep(2800);
const s = await snap(tab); console.log('--- board back: rows', s.best.length, J(s.pickNo), J(s.clock.num));
```

Output:

```
--- board build failed
  top: "PICK —" "of 128" | clock {"label":"","num":"","word":"Slot unresolved","sub":"board is still usable · no countdown until your slot is known","onclock":false} | title "audible"
  notReady {"title":"The board is not usable","msg":"Board build failed - boom. Fix the cause and restart; the cockpit will not guess."} | alert null | roster [] calm "No roster yet." | picks [] "No picks yet." | undo {"label":"Undo","disabled":true} | rows shown false | chip "updated 1s ago"
--- board still building
  top: "PICK —" "of 128" | clock {"label":"","num":"","word":"Slot unresolved","sub":"board is still usable · no countdown until your slot is known","onclock":false} | title "audible"
  notReady {"title":"Board not ready","msg":"Building the draft board from Sleeper and nflverse. This runs once at startup and takes a minute or two on a cold cache."} | alert null | roster [] calm "No roster yet." | picks [] "No picks yet." | undo {"label":"Undo","disabled":true} | rows shown false | chip "updated just now"
--- board back: rows 140 "PICK 21" "3"
```

---

## Checked, holds

(1) Every number and name against its state
* All 15 draft situations (before the draft, middle, not my turn, my turn, back-to-back, my last pick, after it, over; League B slot 8, League A slot 4, plus slots 10 and 1 for the other back-to-back seams 10+11, 190+191, 20+21 and the final pick 200): every cell of every Grab-now and Best-available row (name, position, team, bye, Rank, Value, Usage, Lasts, vs ESPN, flags, need tag), every Recent-picks row, every roster slot (dots, open count, names), the pick number, "of N", round label, countdown / "You're on the clock" / "Two picks on the clock", sub text, tab title and button label equal the state. **0 differences** in `s1.mjs` (`out/s1.txt`, `DIFF COUNT 0`) and in flags/need in `s1b.mjs` (0 in all situations).
* `PICK 8+9`, `PICK 120+121`, `PICK 10+11` appear exactly when `picks_until_me` and `opponent_picks_until_horizon` are both 0; at the second pick of the pair the page shows plain `PICK 9`.
* Button label (`DRAFT HIM`/`TAKEN`) follows `next_mark.is_mine`; at slot 8 three marks from pick 8: 8 and 9 recorded as mine, 10 as someone else's (`out/s2e.txt`).
* After my last pick the countdown reads "your pick in —" (no later pick); not wrong, though `my_picks_remaining: 0` is available.

(2) Mark and undo
* Double click with no gap (Playwright-style): one POST (`s2a`, gap 0). Double Enter in the search box: the second Enter has an empty query and does nothing (`enterTarget`, `:2314`).
* 422 (id not on the board) and 500: the red "Mark taken failed: <name>" names the player clicked; nothing is pushed on the stack; Undo right after stays disabled and `u` says "Nothing to undo" (`out/s2c.txt` D, E, E2). A good mark followed by a failed one, then Undo: undoes the good one, named correctly (E3).
* The name in "Marked taken" / "Undone" / Undo label is always the player the id belongs to (id and name are read from the same row at click time); the sleeper and ESPN labels agree with the server's attribution.
* Undo after a reload names the server's last hand pick, and undoes the right one, twice in a row (test redone, `out/proof.txt`).
* A mark whose answer is lost after the server recorded it: the note says "Mark taken failed" (red) while the server has the pick; within one poll the row is gone and Undo names him (`s2d` G2). A wrong message for ≤2 s, self-correcting; not counted.
* Undo pressed twice 150 ms apart with 400 ms answers: both posts name the same player (the stack pops on success), the second is a no-op and the note repeats "Undone: Bijan Robinson"; the label then falls back to the server's last pick and stays truthful (`s2d` G1). Not counted: mild.
* F7 of the draft-sync review (known): after sync took over a hand pick, the Undo label kept naming him for the rest of the 3 h run (`out/s7.txt`: `undo "Undo: Rome Odunze"` at 1 h, 2 h, 3 h while the server said `available: false`).

(3) The feed
* Upstream failing (server up): the chip stays green for 10 s, "slow · updated Ns ago" from 10 s, "STALE · last updated hh:mm:ss" at 30 s, "Feed failing · last good …" with the alert strip and a dimmed board at 33 s; back "updated 1s ago" 5 s after the upstream returns (`out/s3a.txt`). These are the documented thresholds (`STALE_AFTER_S` 10, `FAILING_AFTER_S` 30).
* Silent feed (answers, no new pick): the `NO PICKS` chip and the "No picks arriving" strip appear at the 180 s limit and not before (176 s: none; `out/s3a2.txt`).
* Server unreachable: "Not updating · last good …" and the strip and a dimmed board within 1 s; marks fail with "Mark taken failed"; 2 s after it returns the chip is green (`out/s3b.txt`, 3e).
* First poll raising at once after a restart: "Feed failing · last good —" (3d-2).
* Paused by the user: "Paused · frozen at …" (by design).

(4) Shapes `build_state` can send
* Board failed, board not built, view None, empty board (`best_available: []`): the Best-available panel and Grab-now are hidden (or "No players left on the board."), `S.nav` is emptied, Enter and `t` do nothing, the old rows are not shown as live (`out/s4.txt`; F10 is about the header only). With the empty board the Grab-now message still says "Take the best board player — the names below will still be there" with nothing below; cosmetic, not counted.
* Null in every nullable clock/sync/data/undo/next_mark/draft field and in every nullable row field (`vs_espn`, `espn_rank`, `team`, `opp_rank`, `bye`, `adp`, `adp_rank`, `consensus_rank` …) one at a time and all at once: no exception, no stale row kept, blanks as "—" / empty (251 variants, 0 console errors).

(5) Sort, filter, search and keys while the state changes
* 160-step random run (`s5b`): arrows, `t`, sorts on 4 columns, digit filters, queries, Escape, and the feed advancing: 40 marks by `t`, 0 where the id marked differed from the row highlighted at keydown (a capture-phase `keydown` listener recorded `tr.sel` at the instant of each press).
* After the highlighted player is taken, the highlight holds the same place in the list (design, `resolveSelection`); the key then acts on the new highlight, which is the one painted.

(6) Names
* `Dan O'Brien "Q" <b>bold</b> & co`, `<img src=x onerror=…>`, `</td><script>…</script>`, a 305-character name, and ``Ünï “quoted” \ back`tick ${x}``: shown exactly as typed in rows, The call, Recent picks, the Undo label and title, the note and "No player matches “<b”."; no element created, no script run (`window.__pwn` stays unset), row height stays 44 px and the button stays in place (`out/s6.txt`).

(7) Three simulated hours (`s7.mjs`, virtual clock, server clock moved with it)
* Requests: 5,372 `GET /api/state` in 180 min = 29.8/min (a 2 s poll is 30/min); timers: 2 (500 ms and 2000 ms) at the start and at the end; DOM nodes 2,881 → 2,828; JS heap 1.4–5.5 MB, flat; no exception, no console error (`out/s7.txt`).
* A server restart between two polls (state file kept) is not noticed and not harmful: the page has no instance id; `poll_count` fell from 1,093 to 10 and nothing on the page changed. With the state directory lost, hand picks are gone from the server and the page's Undo label goes on naming the lost pick (F7-known).

---

## Not reachable today

Shapes `build_state` cannot send, driven anyway (`out/s4.txt`, 251 variants):
* A top-level key missing while `board_ready` is true (`ok`, `board_ready`, `league`, `draft`, `next_mark`, `data`, `undo`, `sync`): the page renders as if nothing were wrong; `league`/`draft` blank the header line.
* `clock` missing or `clock.current_pick` null/missing: "PICK —"; `clock.picks_until_me` missing: "—".
* A row with `id` null or missing: all such rows collapse into one keyed `undefined`/`null` row (1 row shown instead of 140).
* `best_available` or `grab_now` missing: empty list, "No players left on the board."; no stale rows.

## Not reached

Nothing in the ordered list was left out. Not done within it: a run against the real ESPN/Sleeper adapters through `httpx.MockTransport` (the page cases do not depend on the adapter; the feed behaviours were driven through `poll_once` and `SyncHealth`); the touch layout (hover:none) and widths below 1500 px (layout matters count only when they hide or misstate something; none was seen at 1920×1080).

---

## Appendix A. `/tmp/q20864/server.py` (harness server)

```python
"""Real create_app over a pinned board; control routes at /__ctl/* (harness only, /tmp)."""
import sys, os, json, time, tempfile, threading
from pathlib import Path
REPO = Path("/work"); sys.path.insert(0, str(REPO/"src")); sys.path.insert(0, str(REPO/"scripts"))
import uvicorn
import audible.server.state as st
st._gap_cache = {}; st._bye_cache = {}
from audible.config import load_league
from audible.draft.live import Pick, my_slot_on_clock
from audible.draft.service import CockpitService
from audible.draft.sync import DraftUpdate
from audible.server import create_app
from qa_board_fixture import load_board, load_usage_table
from fastapi import Request
from fastapi.responses import JSONResponse

cfg = json.loads(os.environ["CFG"])  # league, picks, status, slot, port, state, sync(0/1)
league = cfg["league"]
config = load_league(REPO/"leagues"/f"{league}.toml").model_copy(update={"league_id": "L1"})
sd = Path(cfg["state"]); sd.mkdir(parents=True, exist_ok=True)
if cfg.get("fresh", True):
    [p.unlink() for p in sd.glob("*.json")]

class FakeSync:
    name = "fake"
    def __init__(s): s.next = None; s.calls = 0; s.delay = float(cfg.get("delay", 0))
    def poll(s, draft_id, *, want_meta, slot_locked):
        s.calls += 1
        if s.delay: time.sleep(s.delay)
        if isinstance(s.next, BaseException): raise s.next
        return s.next
    def close(s): pass

fs = FakeSync()
svc = CockpitService(config, state_dir=sd, slot_override=cfg.get("slot"), sync=fs, poll_interval_s=cfg.get("poll", 5.0))
FULL = load_board(league); USAGE = load_usage_table(league)
svc.board = FULL; svc.usage = USAGE
teams = config.num_teams; rounds = config.draft_rounds or 15
ids = [e.player_id for e in FULL.entries]
def picks_upto(n, order=None):
    order = order or ids
    return [Pick(pick_no=k, round=(k-1)//teams+1, draft_slot=my_slot_on_clock(k, teams, rounds) or 0, player_id=order[k-1]) for k in range(1, n+1)]
def upd(n, status):
    return DraftUpdate(draft_id="d1", picks=picks_upto(n), rounds=rounds, status=status, draft_type="snake")
status = cfg.get("status", "drafting")
fs.next = upd(cfg.get("picks", 0), status)
if cfg.get("raise"): fs.next = RuntimeError(cfg["raise"])
svc.session.draft_id = "d1"; svc.session.rounds = rounds
if cfg.get("slot"): svc.session.slot, svc.session.slot_source = cfg["slot"], "override"
svc.session.draft_status = status
if cfg.get("sync", 1) == 2:
    svc.start()
elif cfg.get("sync", 1):
    svc.poll_once(); svc.start()
else:
    svc.session.picks = picks_upto(cfg.get("picks", 0)); svc.health.last_success = time.time()

app = create_app(svc, warm=False)

# time skew: every time.time() in the process moves with the browser's virtual clock
_real = time.time; OFF = [0.0]
time.time = lambda: _real() + OFF[0]

@app.post("/__ctl/skew")
async def skew(r: Request):
    OFF[0] = float((await r.json())["s"]); return {"off": OFF[0]}
@app.post("/__ctl/feed")
async def feed(r: Request):
    b = await r.json()
    if "delay" in b: fs.delay = float(b["delay"])
    if b.get("raise"): fs.next = RuntimeError(b["raise"])
    elif b.get("silent"): pass  # keep serving the same answer: feed answers, delivers nothing new
    else: fs.next = upd(b["picks"], b.get("status", status))
    return {"calls": fs.calls}
@app.post("/__ctl/stop_sync")
async def stop_sync(r: Request):
    svc.stop(); return {"ok": True}
@app.post("/__ctl/board")
async def board(r: Request):
    b = await r.json()
    if b.get("none"):
        svc.board = None; svc.board_error = b.get("error")
    elif b.get("drop"):
        from audible.draft.board import DraftBoard
        drop = set(b["drop"]); svc.board = DraftBoard(FULL.league_key, [e for e in FULL.entries if e.player_id not in drop])
        svc.board_error = None
    else:
        svc.board = FULL; svc.board_error = None
    svc._invalidate(); return {"n": len(svc.board.entries) if svc.board else None}
@app.post("/__ctl/rename")
async def rename(r: Request):
    import dataclasses
    b = await r.json(); es = []
    for e in FULL.entries:
        if e.player_id in b["names"]: e = dataclasses.replace(e, name=b["names"][e.player_id])
        es.append(e)
    from audible.draft.board import DraftBoard
    svc.board = DraftBoard(FULL.league_key, es); svc._invalidate(); return {"ok": True}
@app.get("/__ctl/info")
async def info():
    return {"manual": [p.player_id for p in svc.session.manual_picks], "synced": len(svc.session.picks), "calls": fs.calls, "time": time.time()}

uvicorn.run(app, host="127.0.0.1", port=cfg["port"], log_level="warning")

```

## Appendix B. `/tmp/q20864/lib.mjs` (CDP driver, net wrapper, virtual clock)

```js
// Small CDP driver (node 22 built-in WebSocket, no packages).
import { spawn } from 'node:child_process';
export const sleep = (ms) => new Promise(r => setTimeout(r, ms));
export const BROWSER_PORT = 19222;

export async function startBrowser() {
  try { const r = await fetch(`http://127.0.0.1:${BROWSER_PORT}/json/version`); if (r.ok) return; } catch {}
  spawn('/tools/current/bin/chromium', ['--headless=new','--no-sandbox','--disable-gpu',
    `--remote-debugging-port=${BROWSER_PORT}`,'--user-data-dir=/tmp/q20864/prof0',
    '--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4',
    '--window-size=1920,1080','about:blank'], { stdio: 'ignore', detached: true }).unref();
  for (let i = 0; i < 40; i++) { try { const r = await fetch(`http://127.0.0.1:${BROWSER_PORT}/json/version`); if (r.ok) return; } catch {} await sleep(250); }
  throw new Error('browser did not start');
}

const FAKE_CLOCK = `
  const RealDate = Date; const realPerf = performance.now.bind(performance);
  let vnow = RealDate.now(); const vt0 = vnow; let tid = 1; const timers = new Map();
  window.__vnow = () => vnow;
  class VDate extends RealDate { constructor(...a) { if (a.length === 0) super(vnow); else super(...a); } static now() { return vnow; } }
  window.Date = VDate;
  performance.now = () => vnow - vt0;
  window.setTimeout = (fn, ms, ...a) => { const id = tid++; timers.set(id, { fn, at: vnow + Math.max(0, ms || 0), every: 0, a }); return id; };
  window.setInterval = (fn, ms, ...a) => { const id = tid++; ms = Math.max(1, ms || 0); timers.set(id, { fn, at: vnow + ms, every: ms, a }); return id; };
  window.clearTimeout = window.clearInterval = (id) => { timers.delete(id); };
  window.__timers = () => ({ count: timers.size, list: [...timers.values()].map(t => ({ every: t.every, in: t.at - vnow })) });
  const settle = async () => { for (let i = 0; i < 400; i++) { await new Promise(r => window.__RT.setTimeout(r, 0)); if (window.__net.inflight === 0 && i > 1) { await new Promise(r => window.__RT.setTimeout(r, 0)); return; } if (i > 2) await new Promise(r => window.__RT.setTimeout(r, 5)); } };
  window.__advance = async (ms) => {
    const end = vnow + ms;
    for (;;) {
      let best = null, bid = null;
      for (const [id, t] of timers) if (t.at <= end && (!best || t.at < best.at)) { best = t; bid = id; }
      if (!best) break;
      vnow = best.at;
      if (best.every) best.at += best.every; else timers.delete(bid);
      try { best.fn(...best.a); } catch (e) { console.error('timer threw', e); }
      await settle();
      if (window.__hook) await window.__hook(vnow - vt0);
    }
    vnow = end;
  };
`;

export function preScript({ fake = false } = {}) {
  return `(() => {
  const RT = { setTimeout: window.setTimeout.bind(window), clearTimeout: window.clearTimeout.bind(window) };
  window.__RT = RT;
  const realFetch = window.fetch.bind(window);
  const net = window.__net = { log: [], rules: [], inflight: 0, seq: 0, hold: [] };
  net.add = (r) => { net.rules.push(r); return r; };
  window.fetch = function (url, opts) {
    opts = opts || {};
    const body = opts.body ? (() => { try { return JSON.parse(opts.body); } catch { return opts.body; } })() : null;
    const method = (opts.method || 'GET').toUpperCase();
    const pid = body && body.player_id;
    const ent = { n: ++net.seq, method, url: String(url), pid, t0: Date.now(), done: null, status: null, err: null };
    net.log.push(ent);
    const rule = net.rules.find(r => !r.spent && (!r.url || ent.url.indexOf(r.url) >= 0) && (r.pid === undefined || r.pid === pid) && (!r.method || r.method === method) && (!r.when || r.when(ent)));
    if (rule && rule.once) rule.spent = true;
    ent.rule = rule ? (rule.name || 'rule') : null;
    net.inflight++;
    const fin = (st, err) => { ent.status = st; ent.err = err || null; ent.done = Date.now(); net.inflight--; };
    const wait = (ms) => new Promise(r => RT.setTimeout(r, ms));
    return (async () => {
      if (rule && rule.before) await wait(rule.before);
      if (rule && rule.hang) { await new Promise(() => {}); }
      if (rule && rule.fail) { fin(0, 'TypeError: Failed to fetch'); throw new TypeError('Failed to fetch'); }
      if (rule && rule.fake) {
        const f = rule.fake; if (rule.after) await wait(rule.after);
        fin(f.status);
        return new Response(typeof f.body === 'string' ? f.body : JSON.stringify(f.body), { status: f.status, headers: { 'Content-Type': 'application/json' } });
      }
      const resp = await realFetch(url, opts);
      let text = await resp.text();
      if (rule && rule.failAfter) { fin(0, 'lost'); throw new TypeError('Failed to fetch'); }
      if (rule && rule.mutate) { try { const j = JSON.parse(text); const out = rule.mutate(j, ent); text = JSON.stringify(out === undefined ? j : out); } catch (e) { text = '{bad'; } }
      if (rule && rule.after) await wait(rule.after);
      if (rule && rule.holdUntil) { await new Promise(res => net.hold.push(res)); }
      const status = rule && rule.status ? rule.status : resp.status;
      fin(status);
      return new Response(text, { status, headers: { 'Content-Type': 'application/json' } });
    })();
  };
  net.release = () => { const h = net.hold.splice(0); h.forEach(f => f()); };
  ${fake ? FAKE_CLOCK : ''}
})();`;
}

export class Tab {
  static async open(url, { fake = false, w = 1920, h = 1080, pre = '' } = {}) {
    const t = new Tab();
    const r = await fetch(`http://127.0.0.1:${BROWSER_PORT}/json/new?about:blank`, { method: 'PUT' });
    const info = await r.json();
    t.id = info.id;
    t.ws = new WebSocket(info.webSocketDebuggerUrl);
    await new Promise((res, rej) => { t.ws.onopen = res; t.ws.onerror = rej; });
    t.next = 1; t.pending = new Map(); t.console = []; t.exceptions = [];
    t.ws.onmessage = (m) => {
      const d = JSON.parse(m.data);
      if (d.id && t.pending.has(d.id)) { const p = t.pending.get(d.id); t.pending.delete(d.id); d.error ? p.rej(new Error(JSON.stringify(d.error))) : p.res(d.result); }
      else if (d.method === 'Runtime.consoleAPICalled') t.console.push(d.params.type + ': ' + d.params.args.map(a => a.value ?? a.description).join(' ').slice(0, 300));
      else if (d.method === 'Runtime.exceptionThrown') t.exceptions.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
    };
    await t.send('Page.enable'); await t.send('Runtime.enable');
    await t.send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    await t.send('Page.addScriptToEvaluateOnNewDocument', { source: preScript({ fake }) + pre });
    if (url) { await t.send('Page.navigate', { url }); await t.loaded(); }
    return t;
  }
  send(method, params = {}) { const id = this.next++; this.ws.send(JSON.stringify({ id, method, params })); return new Promise((res, rej) => this.pending.set(id, { res, rej })); }
  async loaded() { for (let i = 0; i < 100; i++) { const r = await this.eval('document.readyState'); if (r === 'complete' || r === 'interactive') { await sleep(100); return; } await sleep(100); } }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error('eval: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r.result.value;
  }
  async key(key, { ctrl = false, text } = {}) {
    const codes = { Enter: 13, Escape: 27, ArrowDown: 40, ArrowUp: 38, ' ': 32, Backspace: 8, PageDown: 34, PageUp: 33, Home: 36, End: 35 };
    const vk = codes[key] ?? (key.length === 1 ? key.toUpperCase().charCodeAt(0) : 0);
    const mods = ctrl ? 2 : 0;
    const printable = key.length === 1 && !ctrl; const txt = text ?? (printable ? key : (key === 'Enter' ? '\r' : undefined));
    await this.send('Input.dispatchKeyEvent', { type: txt && !ctrl ? 'keyDown' : 'rawKeyDown', key, code: key.length === 1 ? 'Key' + key.toUpperCase() : key, windowsVirtualKeyCode: vk, modifiers: mods, text: ctrl ? undefined : txt });
    await this.send('Input.dispatchKeyEvent', { type: 'keyUp', key, code: key.length === 1 ? 'Key' + key.toUpperCase() : key, windowsVirtualKeyCode: vk, modifiers: mods });
  }
  async type(s) { for (const ch of s) await this.key(ch); }
  async rect(sel) { return this.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; })()`); }
  async click(sel, { count = 1, dx = 0 } = {}) {
    const r = await this.rect(sel); if (!r) throw new Error('no element ' + sel);
    return this.clickAt(r.x + r.w / 2 + dx, r.y + r.h / 2, count);
  }
  async clickAt(x, y, count = 1) {
    await this.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });
    for (let i = 1; i <= count; i++) {
      await this.send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: i });
      await this.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: i });
    }
  }
  async close() { try { await fetch(`http://127.0.0.1:${BROWSER_PORT}/json/close/${this.id}`); } catch {} try { this.ws.close(); } catch {} }
}

export const SNAP = `(() => {
  const t = (id) => { const e = document.getElementById(id); return e ? (e.hidden ? '' : e.textContent.trim()) : null; };
  const rows = (sel) => [...document.querySelectorAll(sel + ' tr.prow')].map(tr => ({
    id: tr.dataset.id, name: tr.querySelector('.pname').textContent, pos: tr.querySelector('.chip').textContent,
    team: tr.querySelector('.c-team').textContent, bye: tr.querySelector('.c-bye').textContent,
    cons: tr.querySelector('.c-cons').textContent, vorp: tr.querySelector('.c-vorp').textContent, opp: tr.querySelector('.c-opp').textContent,
    surv: tr.querySelector('.c-surv').textContent, gap: tr.querySelector('.c-gap').textContent, flags: tr.querySelector('.c-flags').title,
    btn: tr.querySelector('button.mark').textContent, sel: tr.classList.contains('sel'), need: !tr.querySelector('.need-tag').hidden }));
  return {
    title: document.title, pickNo: t('pickNo'), pickOf: t('pickOf'), pickRound: t('pickRound'), league: t('leagueLine'),
    clock: { label: t('clockLabel'), num: t('clockNum'), word: t('clockWord'), sub: t('clockSub'), onclock: document.getElementById('top').classList.contains('onclock') },
    dataAge: t('dataAge'), sync: { text: t('syncText'), cls: document.getElementById('syncChip').className, title: document.getElementById('syncChip').title },
    alert: document.getElementById('alert').hidden ? null : { cls: document.getElementById('alert').className, title: t('alertTitle'), msg: t('alertMsg') },
    call: document.getElementById('callPanel').hidden ? null : { name: t('callName'), pos: t('callPos'), ranks: t('callRanks'), math: t('callMath'), why: t('callWhy') },
    grabHint: t('grabHint'), grabEmptyShown: !document.getElementById('grabEmpty').hidden, grabScrollShown: !document.getElementById('grabScroll').hidden,
    grab: rows('#grabBody'), best: rows('#bestBody'),
    bestPanelShown: !document.getElementById('bestPanel').hidden, notReady: document.getElementById('notReady').hidden ? null : { title: t('nrTitle'), msg: t('nrMsg') },
    bestEmpty: t('bestEmpty'), bestMore: t('bestMore'), enterHint: t('enterHint'),
    roster: [...document.querySelectorAll('#rosterList .slot')].map(s => s.querySelector('.slot-name').textContent + ' ' + s.querySelector('.slot-dots').textContent + ' ' + s.querySelector('.slot-open').textContent + ' | ' + s.querySelector('.slot-players').textContent),
    starterState: t('starterState'), slotLine: t('slotLine'), draftLine: t('draftLine'), rosterCalm: t('rosterCalm'),
    picks: [...document.querySelectorAll('#picksList .pick')].map(p => p.textContent), picksCalm: t('picksCalm'),
    counts: [...document.querySelectorAll('#countsChips .cnt')].map(p => p.textContent), countsEmpty: t('countsEmpty'),
    runs: [...document.querySelectorAll('#runsList .warnbox')].map(p => p.textContent), cliffs: [...document.querySelectorAll('#cliffsList .warnbox')].map(p => p.textContent),
    byes: [...document.querySelectorAll('#byeList .warnbox')].map(p => p.textContent),
    note: { text: t('actionNote'), err: document.getElementById('actionNote').classList.contains('err') },
    undo: { label: document.getElementById('undoBtn').textContent.trim(), disabled: document.getElementById('undoBtn').disabled },
    boardCls: document.getElementById('board').className, topCls: document.getElementById('top').className,
    focus: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : null,
    hover: matchMedia('(hover:hover)').matches
  };
})()`;
export const snap = (tab) => tab.eval(SNAP);
export async function ctl(port, path, body) { const r = await fetch(`http://127.0.0.1:${port}/__ctl/${path}`, body === undefined ? {} : { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }); return r.json(); }
export async function state(port) { return (await fetch(`http://127.0.0.1:${port}/api/state`)).json(); }
export const J = (x) => JSON.stringify(x);

```

## Appendix C. `/tmp/q20864/srv.mjs`

```js
import { spawn } from 'node:child_process';
import { sleep } from './lib.mjs';
export async function bootServer(cfg) {
  const p = spawn('/work/.venv/bin/python', ['/tmp/q20864/server.py'], { cwd: '/work', env: { ...process.env, CFG: JSON.stringify(cfg) }, stdio: ['ignore', 'pipe', 'pipe'] });
  let log = ''; p.stdout.on('data', d => log += d); p.stderr.on('data', d => log += d);
  for (let i = 0; i < 120; i++) { try { const r = await fetch(`http://127.0.0.1:${cfg.port}/healthz`); if (r.status) break; } catch {} await sleep(250); if (p.exitCode != null) throw new Error('server died ' + log); }
  return { p, log: () => log, kill: () => { try { p.kill('SIGKILL'); } catch {} } };
}

```
