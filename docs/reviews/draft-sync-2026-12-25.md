# Draft sync review: lost or misplaced picks (2026-12-25)

**Commit reviewed:** `8fab09e` (branch `lanes/q20840`, "Merge commit 'e2c4f84…' into merged").
**Kind:** read-and-reproduce. Nothing under `src/` or `tests/` was changed. Every finding below comes
from a throwaway script under `/tmp/r20840/` (not committed) that drives the real `CockpitService`,
`SleeperSync`, `EspnSync`, `EspnAdapter`, `SleeperAdapter` and `build_state` against fake upstreams
(the tests' fakes and `httpx.MockTransport`), a temporary state folder and a patched `time.time`. The
shared helper `common.py` is in the appendix, and each script's output is pasted as it ran.

**Baseline.** `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs` over
`tests/test_service.py test_sync_staleness.py test_espn_sync.py test_draft_completes.py
test_draft_slot_pinned.py test_seat_precedence.py test_recorded_draft_window.py test_replay.py`:
**113 passed, 1 skipped** (skip: `test_sync_staleness.py:342`, no pinned ESPN stat lines with a statId 63
carrier on this machine). Install: `uv sync --frozen --no-dev --group sim --extra nflverse`.

**Known, not findings (the handoff lists them):** a paused ESPN draft reads as silence (`service.py:136-141`);
ESPN's empty pick feed and the missing `draft_starts_at` (`docs/STATE.md`).

Severity scale: wrong action / missed action / wrong report / cosmetic.

---

## Findings, worst first

### F1. Two saves at once: `save()` raises, a pick that worked is reported as failed, and a kill can leave a state file that `restore()` throws away

*Severity: wrong action (and lost state after a restart).* Confirms the chat's suspicion.

- **Where.** `src/audible/draft/service.py:316-331`. `save()` runs **outside** `self._lock`. Its callers
  `poll_once` (`:532`), `mark_taken` (`:665`) and `undo_taken` (`:681`) release the lock first. Every
  save writes the same `draft-state-<key>.tmp` and then calls `tmp.replace(...)`. Two saves at once interleave:
  one renames the shared tmp away, the other's `replace` raises `FileNotFoundError`, or a writer keeps
  writing into an inode the other has already renamed onto the state path.
- **Input.** The poll loop polls and saves while a hand-entered pick or an undo is posted (`/api/taken`,
  `/api/taken/undo`, `server/app.py:101-110`).
- **What happens (measured).**
  1. `mark_taken`/`undo_taken` raise **after** the session has changed: 115 of 300 marks and 141 of 300
     undos came back HTTP 500 although the server had done them.
  2. `poll_once` catches the raise as a failed poll: 245 "failed" polls out of 1000, each setting
     `last_error = FileNotFoundError…` and bumping `fail_streak`. The chip's tooltip then shows
     `feed error: FileNotFoundError…` on a healthy feed.
  3. A reader saw a **half-written state file in 3,730 of 11,324 reads** during the race.
  4. Killing the process during the race (`os._exit`, as an OOM kill or a pod roll would) left a file
     that `restore()` rejected ("ignoring unreadable draft state") in **10 of 30 runs**. Each of those
     restarts came up with an empty session and lost three hand picks saved safely before the race began.
  5. Numbering held: no pick number twice, no hole. After the race ended, the file matched the session in
     every run.
- **What Eric sees.** The page reads only `r.ok` (`index.html:2292-2293`). A mark answered with 500 shows
  **"Mark taken failed: X"** in red although X is recorded, and `takenStack` does not get X
  (`index.html:2351-2366`). His next **Undo** posts the stack's top, an *older* pick, and the server
  removes that correct pick while X stays (reproduction b below). An undo answered 500 shows
  "Undo failed" although it was done. After a crash in the bad window, the restarted cockpit has no
  hand-entered picks: on ESPN, where every pick is entered by hand, that is the whole draft.
- **What should happen, and the written source.** `service.py:331` says "atomic: a crash mid-write must
  not corrupt the session". `DraftSession` (`service.py:182`) says "Serialisable so a crash costs nothing".
  `poll_once` (`service.py:506`) says "Never raises", and a save is not a feed failure. `docs/STATE.md`
  (Standing decisions) says "Manual picks are real picks".
- **Who notices, and when.** Eric, mid-draft, as a red "failed" message on a pick that worked, or as an
  empty board after a restart. It is rare at a 5 s poll with one person clicking: each click has to land in
  the poll's few-millisecond save. The hammer below makes it certain.
- **Smallest fix in words.** Take the snapshot (`to_json`) and the write under the service lock, or a
  dedicated save lock, and use a per-write unique tmp name (e.g. `NamedTemporaryFile` in the same
  directory) before `replace`. Keep a save failure out of the feed's health.

Reproduction (threads, 1000 of each):
```python
"""(8) a poll, a hand-entered pick and an undo at once, 1000 times each, real CockpitService."""
import json, threading, collections, traceback, sys
from common import *
sys.setswitchinterval(1e-6)   # make the scheduler switch threads often, as a busy pod would
s, fs = svc_with_fake(rounds=20)
synced = [pk(n, f"p{n:03d}") for n in range(1, 41)]
fs.next = upd(synced)
errors = collections.Counter(); where = {}
poll_fail_reasons = collections.Counter()
N = 1000
def poller():
    for i in range(N):
        ok = s.poll_once()
        if not ok: poll_fail_reasons[s.health.last_error.split(":")[0]] += 1
def marker(tag):
    for i in range(N):
        try:
            s.mark_taken(f"m{tag}{i % 50:02d}")
            s.undo_taken()
        except Exception as e:
            k = f"{tag}: {type(e).__name__}: {str(e)[:70]}"; errors[k] += 1
ts = [threading.Thread(target=poller), threading.Thread(target=marker, args=("a",)), threading.Thread(target=marker, args=("b",))]
[t.start() for t in ts]; [t.join() for t in ts]
print("exceptions raised to the caller of mark_taken/undo_taken:", dict(errors) or "none")
print("polls that returned False (counted as feed failures):", dict(poll_fail_reasons) or "none",
      "| health.fail_streak now", s.health.fail_streak, "| last_error", s.health.last_error)
eff = s.session.effective_picks()
nums = [p.pick_no for p in eff]
print("effective picks", len(eff), "| duplicate numbers:", len(nums) - len(set(nums)),
      "| holes:", sorted(set(range(1, max(nums) + 1)) - set(nums))[:5], "| manual left", [p.player_id for p in s.session.manual_picks])
# the file against the session, after the dust settles (no final save)
on_disk = json.loads(s._state_path.read_text())
print("file == session:", on_disk["manual_picks"] == [{"pick_no": p.pick_no, "round": p.round, "draft_slot": p.draft_slot,
      "player_id": p.player_id, "source": p.source, "first_seen": p.first_seen} for p in s.session.manual_picks],
      "| file manual:", [m["player_id"] for m in on_disk["manual_picks"]])
```
```
exceptions raised to the caller of mark_taken/undo_taken: {"a: FileNotFoundError: [Errno 2] No such file or directory: '/tmp/tmpsnzgwo9v/draft-state-sle": 386, "b: FileNotFoundError: [Errno 2] No such file or directory: '/tmp/tmpsnzgwo9v/draft-state-sle": 369}
polls that returned False (counted as feed failures): {'FileNotFoundError': 245} | health.fail_streak now 0 | last_error None
effective picks 41 | duplicate numbers: 0 | holes: [] | manual left ['ma00']
file == session: True | file manual: ['ma00']
```
What the HTTP routes answer while the poll loop saves:
```python
"""(8) what Eric sees: POST /api/taken and /api/taken/undo while the poll loop saves."""
import threading, collections, sys, time as _t
from fastapi.testclient import TestClient
from common import *
from audible.server import create_app
s, fs = svc_with_fake(rounds=20)
fs.next = upd([pk(n, f"p{n:03d}") for n in range(1, 41)])
stop = threading.Event()
def poller():
    while not stop.is_set(): s.poll_once()
c = TestClient(create_app(s, warm=False), raise_server_exceptions=False)
th = threading.Thread(target=poller); th.start()
codes = collections.Counter(); lied = collections.Counter()
for i in range(300):
    pid = f"p{300 + i % 50:03d}"
    r = c.post("/api/taken", json={"player_id": pid}); codes[("mark", r.status_code)] += 1
    if r.status_code != 200 and pid in {p.player_id for p in s.session.manual_picks}: lied["mark: 500 but recorded"] += 1
    before = [p.player_id for p in s.session.manual_picks]
    r = c.post("/api/taken/undo", json={"player_id": pid}); codes[("undo", r.status_code)] += 1
    if r.status_code != 200 and pid not in {p.player_id for p in s.session.manual_picks} and pid in before:
        lied["undo: 500 but done"] += 1
    for p in list(s.session.manual_picks): s.undo_taken(p.player_id) if False else None
stop.set(); th.join()
print("responses:", dict(codes)); print("action applied although the page was told it failed:", dict(lied))
print("poll_once returned False on save collisions; health.last_error now:", s.health.last_error)
```
```
responses: {('mark', 200): 185, ('undo', 200): 159, ('undo', 500): 141, ('mark', 500): 115}
action applied although the page was told it failed: {'undo: 500 but done': 141, 'mark: 500 but recorded': 115}
poll_once returned False on save collisions; health.last_error now: None
```
Half-written file seen by a reader during the race:
```python
"""(8) can the file on disk be half-written or behind the session while the race runs?"""
import json, threading, collections, sys
from common import *
sys.setswitchinterval(1e-6)
s, fs = svc_with_fake(rounds=20)
fs.next = upd([pk(n, f"p{n:03d}") for n in range(1, 41)])
stop = threading.Event(); seen = collections.Counter()
def poller():
    while not stop.is_set(): s.poll_once()
def reader():
    while not stop.is_set():
        try: txt = s._state_path.read_text()
        except FileNotFoundError: seen["missing"] += 1; continue
        try: json.loads(txt); seen["whole"] += 1
        except json.JSONDecodeError: seen["HALF-WRITTEN"] += 1
def marker():
    for i in range(2000):
        try: s.mark_taken(f"m{i % 40}")
        except Exception: pass
        try: s.undo_taken()
        except Exception: pass
ts = [threading.Thread(target=f) for f in (poller, reader, marker)]
[t.start() for t in ts]; ts[2].join(); stop.set(); [t.join() for t in ts[:2]]
print("reads of the state file during the race:", dict(seen))
```
```
reads of the state file during the race: {'missing': 10, 'whole': 7584, 'HALF-WRITTEN': 3730}
```
Kill during the race, then restart and `restore()`:
```python
"""(8) kill the process mid-race (as an OOM kill or pod roll would), then restart and restore()."""
import os, sys, subprocess, tempfile, threading, random
from common import *
if len(sys.argv) > 1:      # child: the cockpit, racing; dies abruptly
    d = Path(sys.argv[1]); sys.setswitchinterval(1e-6)
    fs = FakeSync(); s = CockpitService(SLEEPER, state_dir=d, slot_override=4, sync=fs)
    s.session.draft_id = "d1"; s.session.rounds = 20
    fs.next = upd([pk(n, f"p{n:03d}") for n in range(1, 41)])
    for pid in ("h1", "h2", "h3"): s.mark_taken(pid)          # three hand picks, safely saved
    def poller():
        while True: s.poll_once()
    def marker():
        i = 0
        while True:
            try: s.mark_taken(f"m{i}"); s.undo_taken(f"m{i}")
            except Exception: pass
            i += 1
    for f in (poller, marker): threading.Thread(target=f, daemon=True).start()
    threading.Timer(random.uniform(0.2, 0.6), lambda: os._exit(9)).start()
    threading.Event().wait()
lost = 0; runs = 30
for k in range(runs):
    d = Path(tempfile.mkdtemp())
    subprocess.run([sys.executable, __file__, str(d)], stderr=subprocess.DEVNULL)
    r = CockpitService(SLEEPER, state_dir=d)
    ok = r.restore()
    hand = [p.player_id for p in r.session.manual_picks if p.player_id.startswith("h")] if ok else []
    if not ok or hand != ["h1", "h2", "h3"]: lost += 1
print(f"{lost} of {runs} kills left a state file that restore() rejected or that lost the three earlier hand picks")
```
```
ignoring unreadable draft state /tmp/tmpgfacqmhp/draft-state-sleeper_boyfun.json: Expecting value: line 1 column 1 (char 0)
ignoring unreadable draft state /tmp/tmpt25gfoib/draft-state-sleeper_boyfun.json: Expecting value: line 1 column 1 (char 0)
ignoring unreadable draft state /tmp/tmpgc49q1h0/draft-state-sleeper_boyfun.json: Expecting ':' delimiter: line 1 column 8192 (char 8191)
ignoring unreadable draft state /tmp/tmppw928zsj/draft-state-sleeper_boyfun.json: Expecting value: line 1 column 8192 (char 8191)
ignoring unreadable draft state /tmp/tmp_3q4qxji/draft-state-sleeper_boyfun.json: Expecting value: line 1 column 8193 (char 8192)
ignoring unreadable draft state /tmp/tmpzcgg3e2_/draft-state-sleeper_boyfun.json: Expecting property name enclosed in double quotes: line 1 column 8187 (char 8186)
ignoring unreadable draft state /tmp/tmp2ylpbi0_/draft-state-sleeper_boyfun.json: Expecting ',' delimiter: line 1 column 8193 (char 8192)
ignoring unreadable draft state /tmp/tmpetr4v1ne/draft-state-sleeper_boyfun.json: Expecting value: line 1 column 1 (char 0)
ignoring unreadable draft state /tmp/tmpfskp2spv/draft-state-sleeper_boyfun.json: Expecting ':' delimiter: line 1 column 8193 (char 8192)
ignoring unreadable draft state /tmp/tmploh2mfgh/draft-state-sleeper_boyfun.json: Expecting value: line 1 column 1 (char 0)
10 of 30 kills left a state file that restore() rejected or that lost the three earlier hand picks
```
The server half of the page's Undo after a 500. In part b, `save` is replaced by one that raises
`FileNotFoundError`. That stands in for the collision measured above, so the sequence is deterministic. Part a
belongs to F7.
```python
"""(2)/(8) the server half of what the page's Undo button sends."""
from fastapi.testclient import TestClient
from common import *
from audible.server import create_app
clock = install_clock()
s, fs = svc_with_fake(rounds=20); feed(s, fs, [pk(n, f"p{n:03d}") for n in range(1, 41)])
c = TestClient(create_app(s, warm=False))
# a) undo of a hand pick that sync has since superseded (page takenStack still holds it)
c.post("/api/taken", json={"player_id": "p041"})
feed(s, fs, [pk(n, f"p{n:03d}") for n in range(1, 42)])
r = c.post("/api/taken/undo", json={"player_id": "p041"})
print("a) undo superseded p041 -> HTTP", r.status_code, "| server undo.available", r.json()["undo"]["available"],
      "| p041 still taken:", "p041" in s.session.taken_ids(), "| page then prints 'Undone: p041' (index.html:2395-2398)")
# b) mark A ok, mark B answered 500 (recorded), page stack is [A]; Undo sends A (index.html:2395)
s2, fs2 = svc_with_fake(rounds=20); feed(s2, fs2, [pk(n, f"p{n:03d}") for n in range(1, 41)])
c2 = TestClient(create_app(s2, warm=False), raise_server_exceptions=False)
c2.post("/api/taken", json={"player_id": "p300"})
orig = CockpitService.save
CockpitService.save = lambda self: (_ for _ in ()).throw(FileNotFoundError("tmp renamed by the other saver"))  # the collision s8 measured
r = c2.post("/api/taken", json={"player_id": "p301"}); CockpitService.save = orig
print("b) mark p301 -> HTTP", r.status_code, "| recorded anyway:", [p.player_id for p in s2.session.manual_picks])
r = c2.post("/api/taken/undo", json={"player_id": "p300"})
print("   page's Undo sends the stack top p300 -> HTTP", r.status_code, "| manual now", [p.player_id for p in s2.session.manual_picks],
      "(p301, the pick Eric meant to undo, stays; p300, a correct pick, is gone)")
```
```
a) undo superseded p041 -> HTTP 200 | server undo.available False | p041 still taken: True | page then prints 'Undone: p041' (index.html:2395-2398)
b) mark p301 -> HTTP 500 | recorded anyway: ['p300', 'p301']
   page's Undo sends the stack top p300 -> HTTP 200 | manual now ['p301'] (p301, the pick Eric meant to undo, stays; p300, a correct pick, is gone)
```

### F2. An empty or shorter pick list mid-draft rewinds the clock and puts drafted players back on the board, and the state file is overwritten with it

*Severity: wrong action.*

- **Where.** `src/audible/draft/service.py:493-499`: `session.picks` is replaced by `update.picks` whatever
  its length. `live.py:341` then derives the clock from `max(pick_no)`. `save()` follows at `:532`.
- **Input.** Mid-draft, after 40 synced picks, a poll returns 35 picks, or none. On ESPN the empty case is
  an all-placeholder body with `inProgress: true`; `service.py:447-451` names exactly that body as one a
  broken feed sends.
- **What happens (measured).** 40 → 35: the clock goes from pick 41 back to 36, and `picks_until_me` goes
  from 3 to 1. 40 → 0: the clock goes back to **pick 1**, every drafted player is offered again (`p001_avail=True`),
  `status=live`, `picks_stale=False`, and the state file is saved with `picks: 0`. Through the real ESPN path,
  24 synced picks plus two hand picks became 0 synced picks. The two hand picks were renumbered as **picks
  1 and 2 for seats 1 and 2**; one of them had been seat 8's pick, which is my seat. The page showed the clock
  at pick 3. It all comes back on the next full body. The ledger (`first_seen_by_player`) survives the empty
  slate, but the board does not use it.
- **What should happen, and the written source.** `tests/test_replay.py:77` says "the clock never rewinds,
  ever". `service.py:447-451` says a slate that shrank "is not evidence the feed is working… the exact moment
  the feed broke". That rule is applied only to `last_pick_change`; the board takes the slate anyway.
  `DraftSession` says "Serialisable so a crash costs nothing", yet this save overwrites the last good picks.
- **Who notices, and when.** Eric, at once if it lasts: the board refills with first-round players and
  the clock reads R1.1. The danger is a single bad body landing as he picks, because the page gives no
  warning. A commissioner's undo of the last pick legitimately shrinks the slate by one (Checked, holds,
  below), so the fix must not refuse every shrink.
- **Smallest fix in words.** When the platform still says `drafting`, refuse a slate whose highest pick
  number is lower than the session's by more than a commissioner's undo can explain (e.g. empty, or
  shorter by more than one). Keep the old picks, and leave `picks_stale` and silence to say the feed is wrong.

```python
"""(1) poll shapes through the real CockpitService.poll_once + build_state."""
import json
from common import *
clock = install_clock()
def show(tag, s):
    st = build_state(s); c = st["clock"]
    ranked = {c_.entry.player_id for c_ in s.view().ranked}
    print(f"{tag:<32} picks={len(s.session.picks):>3} cur={c['current_pick']:>3} "
          f"on_clock={c['slot_on_clock']} until_me={c['picks_until_me']} "
          f"p001_avail={'p001' in ranked} stale={st['sync']['picks_stale']} status={st['sync']['status']}")
full = [pk(n, f"p{n:03d}") for n in range(1, 41)]
s, fs = svc_with_fake(); feed(s, fs, full); show("40 picks", s)
clock.advance(5); feed(s, fs, full[:35]); show("then 35 (shrank)", s)
clock.advance(5); feed(s, fs, []); show("then EMPTY mid-draft", s)
print("  state file picks after the empty poll:", len(json.loads(s._state_path.read_text())["picks"]))
clock.advance(5); feed(s, fs, full); show("then 40 again", s)

s, fs = svc_with_fake(); feed(s, fs, list(reversed(full))); show("40 out of order", s)
print("  first 3 pick_no in session.picks:", [p.pick_no for p in s.session.picks[:3]],
      "effective:", [p.pick_no for p in s.session.effective_picks()[:3]])
s, fs = svc_with_fake(); feed(s, fs, [p for p in full if p.pick_no != 20]); show("gap at 20", s)
s.mark_taken("p300"); print("  hand pick after gap ->", [(p.pick_no, p.draft_slot) for p in s.session.manual_picks])
s, fs = svc_with_fake(); feed(s, fs, full[:39] + [pk(40, "p001")]); show("p001 at 1 and 40", s)
print("  session picks:", len(s.session.picks), "distinct players:", len({p.player_id for p in s.session.picks}))
s, fs = svc_with_fake(); feed(s, fs, full); lpc = s.health.last_pick_change
clock.advance(30); feed(s, fs, full[:39] + [pk(40, "p200")]); show("commish undo: 40 -> p200", s)
print("  p040 back on board:", "p040" in {c.entry.player_id for c in s.view().ranked},
      "p200 gone:", "p200" not in {c.entry.player_id for c in s.view().ranked},
      "last_pick_change moved:", s.health.last_pick_change != lpc)
s, fs = svc_with_fake(); feed(s, fs, full); lpc = s.health.last_pick_change; clock.advance(30)
feed(s, fs, [pk(n, "p300" if n == 10 else f"p{n:03d}") for n in range(1, 41)]); show("mid-slate fix: 10 -> p300", s)
print("  p010 available again:", "p010" in {c.entry.player_id for c in s.view().ranked},
      "last_pick_change moved:", s.health.last_pick_change != lpc)
```
```
40 picks                         picks= 40 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
then 35 (shrank)                 picks= 35 cur= 36 on_clock=5 until_me=1 p001_avail=False stale=False status=live
then EMPTY mid-draft             picks=  0 cur=  1 on_clock=1 until_me=3 p001_avail=True stale=False status=live
  state file picks after the empty poll: 0
then 40 again                    picks= 40 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
40 out of order                  picks= 40 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
  first 3 pick_no in session.picks: [40, 39, 38] effective: [1, 2, 3]
gap at 20                        picks= 39 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
  hand pick after gap -> [(41, 1)]
p001 at 1 and 40                 picks= 40 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
  session picks: 40 distinct players: 39
commish undo: 40 -> p200         picks= 40 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
  p040 back on board: True p200 gone: True last_pick_change moved: True
mid-slate fix: 10 -> p300        picks= 40 cur= 41 on_clock=1 until_me=3 p001_avail=False stale=False status=live
  p010 available again: True last_pick_change moved: False
```
The same through the real `EspnAdapter` → `EspnSync` → `poll_once`, with two hand-entered picks:
```python
"""(1) via real EspnAdapter -> EspnSync -> CockpitService.poll_once: filled slate, then all-placeholder."""
import json, tempfile
from common import *
clock = install_clock()
detail = espn_detail()
id_map = {str(9000 + n): f"p{n:03d}" for n in range(1, 129)}
state = {"body": espn_filled(detail, [(n, 9000 + n) for n in range(1, 25)])}
def handler(req):
    return httpx.Response(200, json=state["body"], headers={"etag": f'W/"{clock.now}"'})
s = CockpitService(DAVIS, state_dir=Path(tempfile.mkdtemp()), slot_fallback=8,
                   sync=espn_sync(DAVIS, handler, id_map=id_map, slot_fallback=8))
s.board = board()
def show(tag):
    st = build_state(s); c = st["clock"]
    ranked = {x.entry.player_id for x in s.view().ranked}
    print(f"{tag:<44} synced={len(s.session.picks):>2} manual={[(p.player_id,p.pick_no,p.draft_slot) for p in s.session.manual_picks]} "
          f"cur={c['current_pick']} on_clock={c['slot_on_clock']} until_me={c['picks_until_me']} "
          f"p001_avail={'p001' in ranked} status={st['sync']['status']} stale={st['sync']['picks_stale']}")
assert s.poll_once(); show("24 real picks")
s.mark_taken("p025"); s.mark_taken("p026"); show("+ two hand-entered (25, 26)")
clock.advance(5); state["body"] = espn_filled(detail, [])  # all-placeholder, inProgress still True
assert s.poll_once(); show("all-placeholder body, inProgress=True")
print("   file:", {k: len(v) for k, v in json.loads(s._state_path.read_text()).items() if k in ("picks", "manual_picks")})
```
```
24 real picks                                synced=24 manual=[] cur=25 on_clock=8 until_me=0 p001_avail=False status=live stale=False
+ two hand-entered (25, 26)                  synced=24 manual=[('p025', 25, 8), ('p026', 26, 7)] cur=27 on_clock=6 until_me=13 p001_avail=False status=live stale=False
all-placeholder body, inProgress=True        synced= 0 manual=[('p025', 1, 1), ('p026', 2, 2)] cur=3 on_clock=3 until_me=5 p001_avail=True status=live stale=False
   file: {'picks': 0, 'manual_picks': 2}
```

### F3. A config pin beats the live Sleeper `draft_order` whenever the order first appears in the poll where the draft opens, and a restart does not cure it

*Severity: wrong action (every timing number uses the wrong seat).*

- **Where.** `src/audible/draft/service.py:393-439`. `update.status` is written to the session (`:393-394`)
  **before** the freeze test (`:411-412`: `drafting and session.slot is not None`). A config pin has
  already put a slot in the session pre-draft (`source config_pin`). So the first poll that carries
  `draft_order` also carries `status: drafting`, finds the seat "frozen" at the pin, and ignores the
  live seat. `restore()` brings back slot 5 and `draft_status: drafting`, so the restarted cockpit freezes
  the pin again.
- **Input.** A Sleeper league with a `draft_slot` pin (5) and the user resolvable (`--user`), with
  `draft_order` null pre-draft and `{me: 3}` from the opening poll. `docs/STATE.md` ("`draft_order` is
  `null` until the draft opens") and `identity.py:7-8` describe exactly this. With the order published on a
  pre-draft meta poll, the live seat wins (second case in the output).
- **What happens (measured).** It serves `my_slot 5 (config_pin)` and `my_next_pick 5`; the room says seat 3.
  The log says **"Serving 3 (draft_order) -- the platform is winning"** on the same tick it serves 5. It also
  says "If the room really did move, restart the cockpit"; after a restart it still served 5 (config_pin).
- **What should happen, and the written source.** `identity.resolve_slot` docstring (`identity.py:131-148`):
  the live derivation outranks the config fallback, and "A fallback that beats a live answer is not a
  fallback". `tests/test_seat_precedence.py:145-157`: "`draft_order` is null until the draft actually opens
  -- the pin's whole job" and `test_sleeper_draft_order_beats_a_config_pin`. `service.py:410` says "The seat
  still settles from the platform".
- **Who notices, and when.** Nobody on the page: it shows seat 5 labelled `config_pin`, which looks
  deliberate. Eric finds out when "on the clock: you" fires on someone else's pick. Today League A has no
  `draft_slot` pin (`leagues/sleeper_boyfun.toml`; STATE.md table says "derived"), so this needs a 2027 pin,
  or a pin on any Sleeper league. An explicit `--slot` is unaffected.
- **Smallest fix in words.** Freeze only a seat that came from the platform (`draft_order`/`pick_order`) or
  an override, or decide "frozen" from the session's status *before* this update. A seat carried from the
  config pin must still give way to the first live derivation. The log line should name the seat actually served.

```python
"""(4) the seat: Sleeper draft_order that arrives with the opening, against a config pin."""
import json, tempfile, logging
from common import *
logging.basicConfig(level=logging.ERROR, format="  LOG %(levelname)s %(message)s")
clock = install_clock()
d25 = json.loads((FIX / "sleeper_draft_2025.json").read_text())
me = d25["me"]["user_id"]
class Adapter:
    def __init__(self): self.status = "pre_draft"; self.order = None
    def get_league_drafts(self, lid): return [{"draft_id": "d1"}]
    def get_draft(self, did):
        return {"settings": {"rounds": 20}, "status": self.status, "type": "snake",
                "draft_order": self.order, "slot_to_roster_id": d25["draft"]["slot_to_roster_id"]}
    def get_users(self, lid): return d25["users"]
    def get_rosters(self, lid): return d25["rosters"]
    def get_draft_picks(self, did): return []
    def close(self): pass
for opening_takes_polls in (0, 1):
    a = Adapter()
    s = CockpitService(SLEEPER, state_dir=Path(tempfile.mkdtemp()), slot_fallback=5, user_name="eyanric",
                       sync=SleeperSync(SLEEPER, adapter=a, slot_fallback=5, user_name="eyanric"))
    s.board = board()
    for _ in range(3): s.poll_once(); clock.advance(5)
    print(f"pre-draft: slot {s.session.slot} ({s.session.slot_source})")
    if opening_takes_polls:   # order published while still pre_draft, seen on a meta poll, THEN opened
        a.order = {me: 3}
        while s.health.poll_count % 12: s.poll_once(); clock.advance(5)
        s.poll_once(); clock.advance(5); a.status = "drafting"
    else:                     # docs: draft_order is null until the draft opens -> both arrive together
        a.order = {me: 3}; a.status = "drafting"
    for _ in range(30): s.poll_once(); clock.advance(5)
    st = build_state(s)
    print(f"case {'order-before-open' if opening_takes_polls else 'order-with-open'}: status {s.session.draft_status}, "
          f"served my_slot {st['clock']['my_slot']} ({st['clock']['my_slot_source']}), my_next_pick {st['clock']['my_next_pick']}; "
          f"draft_order says 3 (first pick 3)")

# The log's advice: "If the room really did move, restart the cockpit."
print("restart, as the log advises:")
a2 = Adapter(); a2.order = {me: 3}; a2.status = "drafting"
r = CockpitService(SLEEPER, state_dir=s._state_dir, slot_fallback=5, user_name="eyanric",
                   sync=SleeperSync(SLEEPER, adapter=a2, slot_fallback=5, user_name="eyanric"))
r.board = board()
# rebuild the order-with-open file first
a3 = Adapter(); s3 = CockpitService(SLEEPER, state_dir=Path(tempfile.mkdtemp()), slot_fallback=5, user_name="eyanric",
     sync=SleeperSync(SLEEPER, adapter=a3, slot_fallback=5, user_name="eyanric")); s3.board = board()
s3.poll_once(); a3.order = {me: 3}; a3.status = "drafting"
for _ in range(13): s3.poll_once()
r = CockpitService(SLEEPER, state_dir=s3._state_dir, slot_fallback=5, user_name="eyanric",
                   sync=SleeperSync(SLEEPER, adapter=a2, slot_fallback=5, user_name="eyanric"))
r.board = board(); r.restore()
for _ in range(13): r.poll_once()
print(f"  before restart slot {s3.session.slot} ({s3.session.slot_source}); after restart slot {r.session.slot} ({r.session.slot_source})")
```
Output (stderr log lines first, then stdout; the two log lines repeat on every meta poll, so duplicates are removed):
```
  LOG ERROR SEAT CHANGED MID-DRAFT: the platform now says 3 but this draft is in progress and the seat is frozen at 5 (config_pin). Ignoring the change. If the room really did move, restart the cockpit.
  LOG ERROR SEAT DRIFT: pinned slot 5 but the platform says 3. Serving 3 (draft_order) -- the platform is winning; the config pin is stale and should be corrected. Verify the draft room before trusting any timing number.
pre-draft: slot 5 (config_pin)
case order-with-open: status drafting, served my_slot 5 (config_pin), my_next_pick 5; draft_order says 3 (first pick 3)
case order-before-open: status drafting, served my_slot 3 (draft_order), my_next_pick 3; draft_order says 3 (first pick 3)
restart, as the log advises:
  before restart slot 5 (config_pin); after restart slot 5 (config_pin)
```

### F4. A hand-entered player the sync later contradicts is kept and pushed one pick later: the clock runs one pick ahead and later hand picks shift seat

*Severity: wrong action.*

- **Where.** `src/audible/draft/service.py:636-647` (`_reconcile_manual`) keys on the **player**. A manual pick
  is dropped only if the synced slate contains that player. Otherwise it is kept and renumbered after the last
  synced pick (`_renumber_manual`, `:575-594`), even when the sync has already filled the number it was
  entered at with someone else.
- **Input.** The feed died at pick 40. Eric mirrored picks 41-45 by hand but typed `p142` for pick 42 (truth
  `p042`). The sync then delivered 41-43, then 41-45.
- **What happens (measured).** After the sync delivers 41-43, `p142` becomes **pick 44 (seat 4, my seat)**, and
  the correct hand picks `p044`/`p045` slide to picks 45/46 and seats 5/6. The clock shows (47, seat 7, 10 until
  me) against the truth (46, 6, 11). After the sync delivers 41-45, `p142` sits at pick 46 for seat 6 and the
  clock stays one ahead for the rest of the draft. `p142` is off the board although nobody drafted him.
  Nothing on the page says so. Undo can remove him, but only if Eric knows to.
- **What should happen, and the written source.** `_reconcile_manual` docstring (`service.py:628-635`):
  "Anything sync has **not yet reached** is kept and renumbered to follow it". Pick 42 *was* reached.
  `tests/test_replay.py`'s invariants ("the board drains: taken players are never offered") assume the board
  holds only real picks.
- **Who notices, and when.** Eric, only if he compares the label (R5.7) with the room. The likely moment is the
  wheel of his own turn, where one pick decides "you're on the clock".
- **Smallest fix in words.** Also supersede, or flag for review, a manual pick whose pick number the sync now
  covers with a different player, and list it in `manual_superseded`. Or surface "hand pick X contradicted by
  sync" on the page instead of keeping it silently.

```python
"""(2) hand-entered picks, then a sync that covers all / some / other players."""
from common import *
clock = install_clock()
def eff(s): return [(p.pick_no, p.draft_slot, p.player_id, p.source[0]) for p in s.session.effective_picks() if p.pick_no > 38]
def cur(s): c = build_state(s)["clock"]; return c["current_pick"], c["slot_on_clock"], c["picks_until_me"]
base = [pk(n, f"p{n:03d}") for n in range(1, 41)]   # sync delivered 1..40, then the feed died
def setup():
    s, fs = svc_with_fake(); feed(s, fs, base)
    for pid in ("p041", "p042", "p043", "p044", "p045"): assert s.mark_taken(pid)
    return s, fs
print("truth: picks 41..45 = p041..p045; Eric mirrors them by hand")
s, fs = setup(); print("A hand-entered          ", eff(s), cur(s))
feed(s, fs, base + [pk(n, f"p{n:03d}") for n in range(41, 46)])
print("A sync covers ALL       ", eff(s), cur(s), "superseded", [p.player_id for p in s.manual_provenance()], "undo->", s.undo_taken())
s, fs = setup(); feed(s, fs, base + [pk(n, f"p{n:03d}") for n in range(41, 44)])
print("B sync covers SOME(41-43)", eff(s), cur(s))
print("  undo ->", s.undo_taken(), eff(s), cur(s))
# C: one hand entry was the wrong player (typed p142 for pick 42; really p042)
s, fs = svc_with_fake(); feed(s, fs, base)
for pid in ("p041", "p142", "p043", "p044", "p045"): assert s.mark_taken(pid)
print("C hand-entered (42 typo p142)", eff(s), cur(s))
feed(s, fs, base + [pk(n, f"p{n:03d}") for n in range(41, 44)])
print("C sync 41-43 (42=p042)  ", eff(s), cur(s), "p142 on board:", "p142" in {c.entry.player_id for c in s.view().ranked})
feed(s, fs, base + [pk(n, f"p{n:03d}") for n in range(41, 46)])
print("C sync 41-45            ", eff(s), cur(s), "(truth: (46, 6, 11))")
# D: hand-entered player the sync later gives another seat
s, fs = svc_with_fake(); feed(s, fs, base); s.mark_taken("p050")
print("D hand p050 at 41 seat", s.session.manual_picks[0].draft_slot)
feed(s, fs, base + [pk(41, "p041"), pk(42, "p042"), pk(43, "p050")])
print("D sync puts p050 at 43  ", eff(s), cur(s), "superseded", [(p.player_id,p.pick_no) for p in s.manual_provenance()])
# E: near the end -- manual picks pushed past the last pick vanish
s, fs = svc_with_fake(rounds=20); feed(s, fs, [pk(n, f"p{n:03d}") for n in range(1, 198)])
for pid in ("p398", "p399"): assert s.mark_taken(pid)
print("E hand 198,199          ", [(p.pick_no, p.player_id) for p in s.session.manual_picks])
feed(s, fs, [pk(n, f"p{n:03d}") for n in range(1, 201)])
print("E sync 1..200 (others at 198,199): manual", s.session.manual_picks, "superseded", s.manual_provenance(),
      "p398 on board:", "p398" in {c.entry.player_id for c in s.view().ranked})
```
```
truth: picks 41..45 = p041..p045; Eric mirrors them by hand
A hand-entered           [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 'm'), (42, 2, 'p042', 'm'), (43, 3, 'p043', 'm'), (44, 4, 'p044', 'm'), (45, 5, 'p045', 'm')] (46, 6, 11)
A sync covers ALL        [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 's'), (42, 2, 'p042', 's'), (43, 3, 'p043', 's'), (44, 4, 'p044', 's'), (45, 5, 'p045', 's')] (46, 6, 11) superseded ['p041', 'p042', 'p043', 'p044', 'p045'] undo-> None
B sync covers SOME(41-43) [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 's'), (42, 2, 'p042', 's'), (43, 3, 'p043', 's'), (44, 4, 'p044', 'm'), (45, 5, 'p045', 'm')] (46, 6, 11)
  undo -> p045 [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 's'), (42, 2, 'p042', 's'), (43, 3, 'p043', 's'), (44, 4, 'p044', 'm')] (45, 5, 12)
C hand-entered (42 typo p142) [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 'm'), (42, 2, 'p142', 'm'), (43, 3, 'p043', 'm'), (44, 4, 'p044', 'm'), (45, 5, 'p045', 'm')] (46, 6, 11)
C sync 41-43 (42=p042)   [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 's'), (42, 2, 'p042', 's'), (43, 3, 'p043', 's'), (44, 4, 'p142', 'm'), (45, 5, 'p044', 'm'), (46, 6, 'p045', 'm')] (47, 7, 10) p142 on board: False
C sync 41-45             [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 's'), (42, 2, 'p042', 's'), (43, 3, 'p043', 's'), (44, 4, 'p044', 's'), (45, 5, 'p045', 's'), (46, 6, 'p142', 'm')] (47, 7, 10) (truth: (46, 6, 11))
D hand p050 at 41 seat 1
D sync puts p050 at 43   [(39, 2, 'p039', 's'), (40, 1, 'p040', 's'), (41, 1, 'p041', 's'), (42, 2, 'p042', 's'), (43, 3, 'p050', 's')] (44, 4, 0) superseded [('p050', 41)]
E hand 198,199           [(198, 'p398'), (199, 'p399')]
E sync 1..200 (others at 198,199): manual [] superseded [] p398 on board: True
```
(Cases A, B and D hold; see Checked, holds. Case E is F6.)

### F5. A state file from another draft of the league pins the next start to that draft: it never discovers tonight's

*Severity: missed action (the cockpit shows a finished draft instead of the live one).*

- **Where.** `src/audible/draft/service.py:346-348`: `keep_id = self.session.draft_id or restored.draft_id`.
  Without `--draft-id`, the id in the file wins. `SleeperSync.poll` (`sync.py:121-135`) re-discovers only when
  the id is None or `get_draft` raises, and an old draft that still exists does not raise.
- **Input.** A rehearsal, `serve --league sleeper_boyfun --draft-id <a completed draft> --slot 3` (the rehearsal
  that `identity.py:135-136` describes), then on draft night `serve --league sleeper_boyfun --user …` with the
  same state folder (`DEFAULT_CACHE_DIR`, one file per league key).
- **What happens (measured).** After 13 polls: `session.draft_id rehearsal`, `discover()` called 0 times, picks
  polled only from the rehearsal draft, served `draft.status complete`, `clock.complete True`, 180 picks.
- **What should happen, and the written source.** `cli.py:995`: `--draft-id` "override (**default: discovered
  each start**)". `sync.py:98-103`: discovery finds the league's draft.
- **Who notices, and when.** Eric, at the first look on draft night: the page says "Draft complete". He loses
  the minutes it takes to work out why, then deletes the file or passes `--draft-id`. (A 2026 file met by a 2027
  start belongs to `docs/reviews/season-2027-2026-12-25.md` and is not judged here.)
- **Smallest fix in words.** Don't carry a restored `draft_id` unless it was given on this start, or check it
  against `get_league_drafts` on the first meta poll. If the file is for a different draft, set it aside rather
  than restore its picks.

```python
"""(3) a state file from another draft of the same league: a rehearsal run with --draft-id."""
import json, tempfile
from common import *
clock = install_clock()
d25 = json.loads((FIX / "sleeper_draft_2025.json").read_text())
class Adapter:   # the shape of tests/test_replay.py's fake Sleeper adapter
    def __init__(self): self.get_draft_ids = []; self.picks_ids = []; self.discovered = 0
    def get_league_drafts(self, lid): self.discovered += 1; return [{"draft_id": "tonight"}]
    def get_draft(self, did):
        self.get_draft_ids.append(did)
        if did == "rehearsal":
            return {**d25["draft"], "draft_id": "rehearsal", "status": "complete"}
        return {"settings": {"rounds": 20}, "status": "pre_draft", "type": "snake",
                "draft_order": None, "slot_to_roster_id": {}}
    def get_users(self, lid): return d25["users"]
    def get_rosters(self, lid): return d25["rosters"]
    def get_draft_picks(self, did):
        self.picks_ids.append(did)
        if did == "rehearsal":
            return [{"player_id": f"p{n:03d}", "pick_no": n, "round": (n-1)//10+1,
                     "draft_slot": my_slot_on_clock(n, 10, 18)} for n in range(1, 181)]
        return []
    def close(self): pass
state_dir = Path(tempfile.mkdtemp())
# rehearsal: `audible serve --league sleeper_boyfun --draft-id rehearsal --slot 3`
a = Adapter()
reh = CockpitService(SLEEPER, state_dir=state_dir, draft_id="rehearsal", slot_override=3,
                     sync=SleeperSync(SLEEPER, adapter=a, slot_override=3))
reh.restore(); reh.board = board(); assert reh.poll_once(); reh.mark_taken("p399") if False else None
print("rehearsal: draft", reh.session.draft_id, "status", reh.session.draft_status, "picks", len(reh.session.picks))
# draft night: `audible serve --league sleeper_boyfun --user eyanric` (no --draft-id: "discovered each start")
b = Adapter()
night = CockpitService(SLEEPER, state_dir=state_dir, user_name="eyanric",
                       sync=SleeperSync(SLEEPER, adapter=b, user_name="eyanric"))
night.restore(); night.board = board()
for _ in range(13): clock.advance(5); night.poll_once()
st = build_state(night)
print("draft night after 13 polls: session.draft_id", night.session.draft_id, "| discover() calls", b.discovered,
      "| ids polled for picks", sorted(set(b.picks_ids)))
print("  served: draft.status", st["draft"]["status"], "| clock.complete", st["clock"]["complete"],
      "| picks", len(night.session.picks), "| my_slot", st["clock"]["my_slot"], st["clock"]["my_slot_source"],
      "| best_available top", [p["id"] for p in st["best_available"][:3]])
```
```
rehearsal: draft rehearsal status complete picks 180
draft night after 13 polls: session.draft_id rehearsal | discover() calls 0 | ids polled for picks ['rehearsal']
  served: draft.status complete | clock.complete True | picks 180 | my_slot 3 draft_order | best_available top ['p181', 'p182', 'p183']
```

### F6. Hand picks pushed past the last pick of the draft vanish without a record

*Severity: wrong report (audit trail).*

- **Where.** `src/audible/draft/service.py:588-589`: `_renumber_manual` `break`s past `teams × rounds` and
  drops the rest. `_reconcile_manual` (`:640-647`) adds only *covered* picks to `manual_superseded`.
- **Input.** League A (10 × 20), 197 synced picks, hand picks `p398` and `p399` at 198-199, then a sync
  delivers 1-200 with other players at 198-199 (case E in the F4 output).
- **What happens.** `manual_picks []` and `manual_superseded []`: nothing in the session or file records that
  `p398`/`p399` were ever entered. The board is right: they are offered again.
- **What should happen, and the written source.** `service.py:193-199` (`manual_superseded`): "dropping the
  RECORD too is what made green_hope's post-mortem impossible… it exists so the evening stays auditable", and
  `tests/test_recorded_draft_window.py::test_g3…`.
- **Who notices, and when.** Only a post-mortem reading the state file.
- **Smallest fix in words.** Move picks that fall off the end into `manual_superseded` (or a sibling list)
  rather than dropping them.

### F7. Undo of a hand pick that sync has since superseded answers 200, and the page says "Undone"

*Severity: cosmetic.*

- **Where.** `service.py:676-677` returns None, and `/api/taken/undo` answers 200 with `undo.available: false`.
  The page (`index.html:2395-2398`) prints "Undone: X" on any 200 and pops its stack.
- **Measured (server half; the page half is read from the code, no browser).** See `s2b_undo_http.py` (a): HTTP
  200, `undo.available False`, `p041` still taken.
- **What should happen, and the written source.** `server/state.py:477-489` (`_undo`): the Undo control takes
  "SERVER truth rather than the browser's stack". Here the message comes from the browser's stack.
- **Who notices.** Eric, if he notices the player did not come back. The board itself is right (sync has him).
- **Smallest fix in words.** Have the undo route return whether anything was undone, and word the page message
  from that.

---

## No written rule (behaviour reproduced; no doc, docstring or test says what should happen)

All from `s4b_shapes.py` and `s7_fresh.py` below. These are decisions for Eric, not defects measured against a rule.

- **Linear drafts.** Sleeper `type: "linear"` and ESPN `draftSettings.type: "LINEAR"` are **read and served**
  (`draft.type`), and then the draft is **silently treated as a snake**: Sleeper linear at pick 11 serves seat 10
  on the clock (linear: seat 1); ESPN `LINEAR` at pick 9 serves seat 8 and "my pick now" (linear: seat 1, mine in 7).
  Hand picks are attributed by the same snake (`_renumber_manual`). The ESPN string `LINEAR` is synthetic; no
  capture in the repo shows ESPN's real non-snake value.
- **Third-round reversal.** Sleeper `settings.reversal_round` (present in `tests/fixtures/sleeper_draft_2025.json`,
  value 0) is **not read**. With `reversal_round: 3`, pick 21 serves seat 1 (3RR: seat 10) and my next pick 24 (3RR: 27).
- **Auction.** Sleeper `type: "auction"` is served as `draft.type`, and a snake clock, `picks_until_me` and
  `grab_now` are computed anyway.
- **Traded picks.** `parse_picks` keeps only `draft_slot`; a pick's `roster_id` is not read and
  `/draft/{id}/traded_picks` is not fetched. Seat 4's traded-away pick 17 is served as "picks_until_me 0", and the
  player taken with it lands on **my** roster.
- **Keepers.** A Sleeper pick flagged `is_keeper` is a normal pick at its number and counts on its seat's roster.
  That is probably right, but nothing says so.
- **Wall clock jumping backwards.** The silence clocks are wall-clock (`service.py:319-324`, on purpose, to carry
  across restarts). After a −30 min jump, `picks_silent_s` reads 0 and `picks_stale` stays False through 3 real
  minutes of silence (truth: 180 s, the alarm limit). It stays blind for the jump's length plus 180 s. A forward
  jump of 1 h raises a false "NO PICKS · 1h" until the next pick (status returns to `live` after one poll).

```python
"""(4) odd team count, linear / third-round-reversal drafts, keepers, traded picks."""
import json, tempfile
from common import *
from audible.draft.live import snake_pick_numbers, compute_view
clock = install_clock()
# odd team count: 9 teams, slot 5 -- snake numbers and the clock at every pick
nine = SLEEPER.model_copy(update={"num_teams": 9})
ok = True
for slot in range(1, 10):
    # independent: walk the room seat by seat, reversing every round
    order = []
    for rnd in range(20):
        seats = list(range(1, 10)) if rnd % 2 == 0 else list(range(9, 0, -1))
        order += seats
    mine = [i + 1 for i, seat in enumerate(order) if seat == slot]
    for n in range(1, 181):
        v = compute_view(board(), [pk(k, f"p{k:03d}", 9, 20) for k in range(1, n)], slot, nine, 20)
        exp_next = next((m for m in mine if m >= n), None)
        if v.my_next_pick != exp_next or (v.picks_until_me == 0) != (n in mine): ok = False
print("9 teams, every seat, every pick: my_next_pick / on-my-clock agree with an independent snake:", ok,
      "| seat 5 first picks", snake_pick_numbers(5, 9, 20)[:4])
# linear / 3RR, read from the platform
d25 = json.loads((FIX / "sleeper_draft_2025.json").read_text())
class Adapter:
    def __init__(self, typ, rr, n): self.typ, self.rr, self.n = typ, rr, n
    def get_league_drafts(self, lid): return [{"draft_id": "d1"}]
    def get_draft(self, did):
        return {"settings": {"rounds": 20, "reversal_round": self.rr}, "status": "drafting", "type": self.typ,
                "draft_order": None, "slot_to_roster_id": {}}
    def get_users(self, lid): return []
    def get_rosters(self, lid): return []
    def get_draft_picks(self, did):
        return [{"player_id": f"p{n:03d}", "pick_no": n, "round": (n-1)//10+1, "draft_slot": 0} for n in range(1, self.n + 1)]
    def close(self): pass
for typ, rr, n, truth in (("linear", 0, 10, "linear: pick 11 = seat 1, seat 4 next = 14"),
                       ("snake", 3, 20, "3RR: round 3 runs 10..1, pick 21 = seat 10, seat 4 next = 27")):
    s = CockpitService(SLEEPER, state_dir=Path(tempfile.mkdtemp()), slot_override=4,
                       sync=SleeperSync(SLEEPER, adapter=Adapter(typ, rr, n), slot_override=4))
    s.board = board(); assert s.poll_once(); st = build_state(s)
    print(f"Sleeper type={typ} reversal_round={rr}: served draft.type={st['draft']['type']} pick {st['clock']['current_pick']} "
          f"on clock seat {st['clock']['slot_on_clock']}, my_next_pick {st['clock']['my_next_pick']}  [truth: {truth}]")
    s.mark_taken("p300"); print("   next hand pick attributed to seat", s.session.manual_picks[0].draft_slot)
# ESPN draftSettings.type LINEAR
detail = espn_detail(); body = espn_filled(detail, [(n, 9000 + n) for n in range(1, 9)])
body["settings"]["draftSettings"]["type"] = "LINEAR"
s = CockpitService(DAVIS, state_dir=Path(tempfile.mkdtemp()), slot_fallback=8,
    sync=espn_sync(DAVIS, lambda r: httpx.Response(200, json=body), id_map={str(9000+n): f"p{n:03d}" for n in range(1, 129)}, slot_fallback=8))
s.board = board(); assert s.poll_once(); st = build_state(s)
print(f"ESPN type=LINEAR: served draft.type={st['draft']['type']} pick {st['clock']['current_pick']} on clock seat {st['clock']['slot_on_clock']} "
      f"my_slot {st['clock']['my_slot']} picks_until_me {st['clock']['picks_until_me']}  [truth if linear: seat 1 on clock, seat 8 in 7]")
# traded pick: my seat 4's round-2 pick (17) belongs to seat 9's roster; keeper at pick 4 (mine)
picks = [{"player_id": f"p{n:03d}", "pick_no": n, "round": (n-1)//10+1, "draft_slot": my_slot_on_clock(n, 10, 20),
          "roster_id": 9 if n == 17 else None, "is_keeper": n == 4 or None} for n in range(1, 17)]
from audible.draft.live import parse_picks
s, fs = svc_with_fake(); feed(s, fs, parse_picks(picks)); st = build_state(s)
print(f"traded pick: pick {st['clock']['current_pick']}, picks_until_me {st['clock']['picks_until_me']} (seat 4 traded pick 17 away; truth: not mine, next is 24)")
feed(s, fs, parse_picks(picks + [{"player_id": "p017", "pick_no": 17, "round": 2, "draft_slot": 4, "roster_id": 9}]))
print("   p017 (made by roster 9 with seat 4's pick) on my roster:", "Player 017" in s.view().my_roster, "| keeper p004 on my roster:", "Player 004" in s.view().my_roster)
s = CockpitService(SLEEPER, state_dir=Path(tempfile.mkdtemp()), slot_override=4,
                   sync=SleeperSync(SLEEPER, adapter=Adapter("auction", 0, 3), slot_override=4))
s.board = board(); assert s.poll_once(); st = build_state(s)
print(f"Sleeper type=auction: served draft.type={st['draft']['type']}, clock pick {st['clock']['current_pick']} seat {st['clock']['slot_on_clock']}, "
      f"picks_until_me {st['clock']['picks_until_me']}, grab_now {len(st['grab_now'])}  [an auction has no seat order]")
```
```
9 teams, every seat, every pick: my_next_pick / on-my-clock agree with an independent snake: True | seat 5 first picks [5, 14, 23, 32]
Sleeper type=linear reversal_round=0: served draft.type=linear pick 11 on clock seat 10, my_next_pick 17  [truth: linear: pick 11 = seat 1, seat 4 next = 14]
   next hand pick attributed to seat 10
Sleeper type=snake reversal_round=3: served draft.type=snake pick 21 on clock seat 1, my_next_pick 24  [truth: 3RR: round 3 runs 10..1, pick 21 = seat 10, seat 4 next = 27]
   next hand pick attributed to seat 1
ESPN type=LINEAR: served draft.type=linear pick 9 on clock seat 8 my_slot 8 picks_until_me 0  [truth if linear: seat 1 on clock, seat 8 in 7]
traded pick: pick 17, picks_until_me 0 (seat 4 traded pick 17 away; truth: not mine, next is 24)
   p017 (made by roster 9 with seat 4's pick) on my roster: True | keeper p004 on my roster: True
Sleeper type=auction: served draft.type=auction, clock pick 4 seat 4, picks_until_me 0, grab_now 5  [an auction has no seat order]
```

---

## Checked, holds

One line each. Scripts and outputs follow the list.

**(1) Poll shapes** (`s1_slate.py`)
- Out-of-order slate: `effective_picks()` sorts by number. Clock 41, board right.
- Gap in the numbers (20 missing): clock from `max(pick_no)` = 41. The next hand pick is 41, not 20 (`live.py:339-341`).
- One player twice (picks 1 and 40): 39 distinct players taken, clock 41, no crash.
- Commissioner's undo of the last pick, seat given another player: the undone player returns to the board, the
  new one leaves, and `last_pick_change` moves.
- Correction in the middle of the slate (pick 10): the board is right. `last_pick_change` does not move, which
  is right, because no new pick arrived.

**(2) Hand picks and sync** (`s2_manual.py`)
- Sync covers all hand picks: all superseded and kept in `manual_superseded`, numbers and seats from sync,
  and undo has nothing to take.
- Sync covers some: the rest keep their numbers (44, 45). Undo takes the last hand pick and the clock steps back.
- A hand-entered player the sync gives another seat at another number: sync wins and the hand pick is superseded.

**(3) State file** (`s3_state.py`)
- Stopped between the tmp write and the rename (single writer): the old file is intact and restores. Only the
  unsaved pick is lost, and a stale `.tmp` is overwritten by the next save.
- Cut short: `restore()` returns False and starts fresh without crashing (`test_restore_tolerates_a_corrupt_file`).
- Unknown fields (top level and per pick), and a missing `manual_superseded`: restores.
- Restart in the middle of a round with hand picks: the clock, seat, board, `picks_stale` and undo target are
  identical before and after.

**(4) Seat**
- Draft order missing pre-draft: `config_pin` or `unresolved`, never invented. Order published pre-draft and seen
  on a meta poll: the live seat wins (F3's second case). Override, pin and live disagreeing: the override wins and
  the drift is logged (existing tests pass).
- ESPN pick order changed after `inProgress` is set: frozen on purpose (`service.py:398-410`,
  `test_the_seat_is_frozen_once_the_draft_is_in_progress`).
- Odd team count (9): `my_next_pick` and "on my clock" match an independent seat-by-seat walk at every pick for
  every seat (`s4b_shapes.py`).

**(5) Clock** (`s5_clock.py`)
- First pick, the wheel (seat 10 at 10/11, seat 1 at 20/21), last pick (200) and after completion
  (`complete True`, all turn fields None) are right.
- A platform `complete` with only 150 picks keeps a running clock and stands the silence alarm down. That
  follows `_NOT_RUNNING` (`service.py:131-134`), so it is checked, not a finding.

**(6) Ids** (`s6_ids.py`, `s6b_bridge.py`)
- A player the bridge does not know: the pick counts and the clock moves. The player stays on the board and the
  miss is logged once (`EspnIdBridge` docstring).
- Team defense: ESPN's negative D/ST ids match by team through the supplement (`-16012 → KC`). With no bridge
  entry the raw id is kept and counted.
- Two ESPN ids for one board player: the real `_load()` maps both (the catalog's `201→p010` plus a name match
  `202→p010`), and if both are drafted the player is listed twice on my roster. It is reachable only if the Sleeper
  catalog's `espn_id` names a different live ESPN player, and the bridge trusts the catalog by design
  (`sync.py:264-266`), so it is listed here rather than as a finding.

**(7) Freshness** (`s7_fresh.py`, real adapters on `MockTransport`)
- 304 for 4 minutes (Sleeper; ESPN with its forced full body every sixth poll): `status live` and
  `picks_stale True` after 180 s. The page shows "NO PICKS" (`index.html:1729-1734`).
- Timeout, a 200 that is not JSON, 401: the poll fails, picks are kept, `last_error` names the cause,
  `status` becomes `stale` and then `failing` after 30 s, and the page says "Feed failing (…)".
- Paused (Sleeper): `picks_stale False` while silence is still counted, and it clears when play resumes. Sleeper
  status is re-read only on a meta poll (about every 60 s), so a pause shows up to a minute late.
- Wall clock jumps: see No written rule.

**(8) Threads**
- No pick number twice and no hole after 1000 concurrent poll + mark + undo rounds. The failures are all in
  `save()` (F1).

```python
"""(3) the state file."""
import json, tempfile, pathlib
from common import *
clock = install_clock()
base = [pk(n, f"p{n:03d}") for n in range(1, 44)]
# a) stopped between tmp write and replace
s, fs = svc_with_fake(); feed(s, fs, base[:40]); s.mark_taken("p300")
good = s._state_path.read_text()
orig = pathlib.Path.replace
def boom(self, target): raise KeyboardInterrupt("killed between write and rename")
pathlib.Path.replace = boom
try: s.mark_taken("p301")
except KeyboardInterrupt as e: print("a) killed:", e)
pathlib.Path.replace = orig
print("a) state file unchanged:", s._state_path.read_text() == good, " leftover .tmp:", s._state_path.with_suffix('.tmp').exists())
r = CockpitService(SLEEPER, state_dir=s._state_dir); print("a) restore:", r.restore(), "manual:", [p.player_id for p in r.session.manual_picks], "(p301 lost: it was never written)")
# b) cut short
s._state_path.write_text(good[: len(good) // 2])
r = CockpitService(SLEEPER, state_dir=s._state_dir); ok = r.restore(); print("b) truncated restore:", ok, "picks", len(r.session.picks), "manual", r.session.manual_picks)
# c) unknown field + missing optional fields
blob = json.loads(good); blob["future_field"] = {"x": 1}; blob["picks"][0]["is_keeper"] = True; del blob["manual_superseded"]
s._state_path.write_text(json.dumps(blob))
r = CockpitService(SLEEPER, state_dir=s._state_dir); print("c) unknown fields restore:", r.restore(), len(r.session.picks), [p.player_id for p in r.session.manual_picks])
# d) restart in the middle of a round, with hand picks and the silence anchors
s, fs = svc_with_fake(); feed(s, fs, base); s.mark_taken("p300"); s.mark_taken("p301")
s.health.drafting_since = clock.now - 400; s.health.last_pick_change = clock.now - 400; s.save()
before = build_state(s)
r = CockpitService(SLEEPER, state_dir=s._state_dir, slot_override=4, sync=fs); r.board = board(); assert r.restore()
r.health.last_success = clock.now
after = build_state(r)
keys = ("current_pick", "slot_on_clock", "my_next_pick", "picks_until_me", "my_slot")
print("d) clock before", [before["clock"][k] for k in keys], "after", [after["clock"][k] for k in keys],
      "board same:", [p["id"] for p in before["best_available"]] == [p["id"] for p in after["best_available"]],
      "picks_stale", before["sync"]["picks_stale"], after["sync"]["picks_stale"], "undo", after["undo"]["player_id"])
```
```
ignoring unreadable draft state /tmp/tmpk_z0m67s/draft-state-sleeper_boyfun.json: Unterminated string starting at: line 1 column 2916 (char 2915)
a) killed: killed between write and rename
a) state file unchanged: True  leftover .tmp: True
a) restore: True manual: ['p300'] (p301 lost: it was never written)
b) truncated restore: False picks 0 manual []
c) unknown fields restore: True 40 ['p300']
d) clock before [46, 6, 57, 11, 4] after [46, 6, 57, 11, 4] board same: True picks_stale True True undo p301
```
```python
"""(5) whose turn, picks until mine, my next pick: first/last pick, the turn, complete."""
from common import *
clock = install_clock()
def at(slot, n_done, status="drafting"):
    s, fs = svc_with_fake(slot=slot); feed(s, fs, [pk(k, f"p{k:03d}") for k in range(1, n_done + 1)], status)
    c = build_state(s)["clock"]
    return (c["current_pick"], c["slot_on_clock"], c["picks_until_me"], c["my_next_pick"], c["survival_horizon"],
            c["opponent_picks_until_horizon"], c["my_picks_remaining"], c["complete"])
print("fields: current_pick, slot_on_clock, picks_until_me, my_next_pick, horizon, opp_picks, my_picks_remaining, complete")
for slot, n in ((1, 0), (10, 0), (10, 9), (10, 10), (1, 19), (1, 20), (4, 196), (1, 199), (10, 199), (1, 200)):
    print(f" seat {slot:>2} after {n:>3} picks:", at(slot, n))
print(" seat 1, status 'complete' but only 150 picks:", at(1, 150, "complete"))
```
```
fields: current_pick, slot_on_clock, picks_until_me, my_next_pick, horizon, opp_picks, my_picks_remaining, complete
 seat  1 after   0 picks: (1, 1, 0, 1, 20, 18, 20, False)
 seat 10 after   0 picks: (1, 1, 9, 10, 10, 9, 20, False)
 seat 10 after   9 picks: (10, 10, 0, 10, 11, 0, 20, False)
 seat 10 after  10 picks: (11, 10, 0, 11, 30, 18, 19, False)
 seat  1 after  19 picks: (20, 1, 0, 20, 21, 0, 19, False)
 seat  1 after  20 picks: (21, 1, 0, 21, 40, 18, 18, False)
 seat  4 after 196 picks: (197, 4, 0, 197, None, None, 1, False)
 seat  1 after 199 picks: (200, 1, 0, 200, None, None, 1, False)
 seat 10 after 199 picks: (200, 1, None, None, None, None, 0, False)
 seat  1 after 200 picks: (201, None, None, None, None, None, 0, True)
 seat 1, status 'complete' but only 150 picks: (151, 10, 9, 160, 160, 9, 5, False)
```
```python
"""(6) id bridge: unknown id, two ESPN ids for one board player, a team defense."""
import tempfile
from common import *
from audible.draft.espn_ids import build_supplement
clock = install_clock()
detail = espn_detail()
def run(made, id_map, tag):
    body = espn_filled(detail, made)
    bridge = EspnIdBridge(id_map)
    s = CockpitService(DAVIS, state_dir=Path(tempfile.mkdtemp()), slot_fallback=8,
        sync=EspnSync(DAVIS, adapter=EspnAdapter(swid=detail["_my_swid"], espn_s2="s2",
              transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))), bridge=bridge, slot_fallback=8))
    s.board = board(); assert s.poll_once(); st = build_state(s)
    ranked = [c.entry.player_id for c in s.view().ranked]
    print(f"{tag}: picks {[p.player_id for p in s.session.picks]} cur {st['clock']['current_pick']} "
          f"unmatched {sorted(bridge.unmatched)} my_roster {s.view().my_roster}")
    return s, ranked
# unknown id at pick 2; pick 8 and 9 are mine (seat 8)
s, ranked = run([(1, 101), (2, 555), (3, 103)], {"101": "p001", "103": "p003"}, "unknown id 555")
print("   clock still counts the pick: cur==4 ->", build_state(s)["clock"]["current_pick"] == 4)
# two ESPN ids mapped to one board player (catalog says 201 -> p010, name match says 202 -> p010)
s, ranked = run([(8, 201), (9, 202)], {"201": "p010", "202": "p010"}, "two ESPN ids -> p010 (both mine, 8 & 9)")
print("   p010 listed", s.view().my_roster.count("Player 010"), "times on my roster; session picks", len(s.session.picks))
# team defense: ESPN D/ST ids are negative (-16000 - proTeamId); the name-match keys D/ST on team
pool = [{"player": {"id": -16012, "defaultPositionId": 16, "proTeamId": 12, "fullName": "Chiefs D/ST"}},
        {"player": {"id": -16001, "defaultPositionId": 16, "proTeamId": 1, "fullName": "Falcons D/ST"}}]
catalog = {"KC": {"position": "DEF", "full_name": None}, "ATL": {"position": "DEF"}}
sup = build_supplement(pool, catalog); print("D/ST supplement:", sup)
s, ranked = run([(1, -16012)], sup, "D/ST pick -16012")
s, ranked = run([(1, -16012)], {}, "D/ST pick with no bridge entry")
```
```
unknown id 555: picks ['p001', '555', 'p003'] cur 4 unmatched ['555'] my_roster []
   clock still counts the pick: cur==4 -> True
two ESPN ids -> p010 (both mine, 8 & 9): picks ['p010', 'p010'] cur 10 unmatched [] my_roster ['Player 010', 'Player 010']
   p010 listed 2 times on my roster; session picks 2
D/ST supplement: {'-16012': 'KC', '-16001': 'ATL'}
D/ST pick -16012: picks ['KC'] cur 2 unmatched [] my_roster []
D/ST pick with no bridge entry: picks ['-16012'] cur 2 unmatched ['-16012'] my_roster []
```
```python
"""(6) the real EspnIdBridge._load: catalog + name-match can give one board player two ESPN ids."""
from common import *
import audible.adapters.sleeper as sl
catalog = {"p010": {"espn_id": "201", "position": "WR", "full_name": "Ten Guy"},
           "p011": {"espn_id": "211", "position": "WR", "full_name": "Eleven Guy"}}
sl.SleeperAdapter.get_players_catalog = lambda self, force=False: catalog   # no network
class Pool:
    def get_player_pool(self, config):
        return [{"player": {"id": 202, "defaultPositionId": 3, "proTeamId": 1, "fullName": "Ten Guy"}},
                {"player": {"id": 211, "defaultPositionId": 3, "proTeamId": 1, "fullName": "Eleven Guy"}}]
b = EspnIdBridge(adapter=Pool(), config=DAVIS)
m = b._load()
print("bridge:", m, "| board ids with >1 ESPN id:", sorted({v for v in m.values() if list(m.values()).count(v) > 1}))
```
```
bridge: {'201': 'p010', '211': 'p011', '202': 'p010'} | board ids with >1 ESPN id: ['p010']
```
```python
"""(7) freshness through real adapters on httpx.MockTransport, a patched wall clock."""
import tempfile
from common import *
from audible.adapters.cache import JsonCache
clock = install_clock()
def sync_view(s):
    st = build_state(s)["sync"]
    return f"status={st['status']:<8} picks_stale={st['picks_stale']!s:<5} silent={st['picks_silent_s']} err={(st['last_error'] or '')[:60]}"
# ---- Sleeper: real SleeperAdapter, mock transport
mode = {"m": "picks", "n": 5}
def sl_handler(req):
    p = req.url.path
    if p.endswith("/drafts"): return httpx.Response(200, json=[{"draft_id": "d1"}])
    if p.endswith("/draft/d1"): return httpx.Response(200, json={"settings": {"rounds": 20}, "status": mode.get("status", "drafting"), "type": "snake", "draft_order": None})
    if p.endswith("/picks"):
        m = mode["m"]
        if m == "timeout": raise httpx.ReadTimeout("timed out", request=req)
        if m == "html": return httpx.Response(200, text="<html>cloudflare</html>")
        if m == "401": return httpx.Response(401, json={"error": "nope"})
        if m == "304" and "If-None-Match" in req.headers: return httpx.Response(304)
        return httpx.Response(200, json=[{"player_id": f"p{n:03d}", "pick_no": n, "round": 1, "draft_slot": n} for n in range(1, mode["n"] + 1)], headers={"etag": 'W/"e1"'})
    return httpx.Response(404)
ad = SleeperAdapter(cache=JsonCache(Path(tempfile.mkdtemp()))); ad._client = httpx.Client(transport=httpx.MockTransport(sl_handler))
s = CockpitService(SLEEPER, state_dir=Path(tempfile.mkdtemp()), slot_override=4, sync=SleeperSync(SLEEPER, adapter=ad, slot_override=4))
s.board = board()
print("Sleeper:")
assert s.poll_once(); print(" 200, 5 picks             ", sync_view(s))
mode["m"] = "304"
for i in range(48): clock.advance(5); s.poll_once()
print(" 304 for 4 minutes        ", sync_view(s), "| picks", len(s.session.picks))
for m in ("timeout", "html", "401"):
    mode["m"] = m; clock.advance(5); ok = s.poll_once()
    print(f" {m:<8} poll ok={ok!s:<5}     ", sync_view(s), "| picks kept", len(s.session.picks))
for i in range(6): clock.advance(5); s.poll_once()
print(" 401 for 35s more         ", sync_view(s))
mode.update(m="picks", status="paused"); clock.advance(5); s.health.poll_count = 0; s.poll_once()
print(" paused (meta poll)       ", sync_view(s), "paused", s.health.paused)
mode.update(status="drafting"); s.health.poll_count = 0; clock.advance(5); s.poll_once(); mode["n"] = 6; clock.advance(5); s.poll_once()
print(" resumed, a pick arrives  ", sync_view(s))
clock.advance(3600); print(" wall clock +1h, no poll  ", sync_view(s))
s.poll_once(); print("  ...after one poll        ", sync_view(s))
mode["n"] = 7; s.poll_once(); print("  ...a pick arrives        ", sync_view(s))
clock.advance(-1800); print(" wall clock -30min        ", sync_view(s))
for i in range(36): clock.advance(5); s.poll_once()   # 3 more minutes, no new pick
print("  ...3 real minutes later  ", sync_view(s), "(truth: 180s of silence)")
# ---- ESPN: real EspnAdapter: 304 on every conditional request, a 200 not JSON, 401
print("ESPN:")
detail = espn_detail(); body = espn_filled(detail, [(n, 9000 + n) for n in range(1, 4)])
emode = {"m": "200"}
def es_handler(req):
    m = emode["m"]
    if m == "304" and "If-None-Match" in req.headers: return httpx.Response(304)
    if m == "html": return httpx.Response(200, text="<html>maintenance</html>")
    if m == "401": return httpx.Response(401)
    return httpx.Response(200, json=body, headers={"etag": 'W/"x"'})
e = CockpitService(DAVIS, state_dir=Path(tempfile.mkdtemp()), slot_fallback=8,
                   sync=espn_sync(DAVIS, es_handler, id_map={str(9000+n): f"p{n:03d}" for n in range(1, 129)}, slot_fallback=8))
e.board = board(); assert e.poll_once(); print(" 200, 3 picks             ", sync_view(e))
emode["m"] = "304"
for i in range(48): clock.advance(5); e.poll_once()
print(" 304s for 4 min (every 6th full) ", sync_view(e))
for m in ("html", "401"):
    emode["m"] = m; clock.advance(5); ok = e.poll_once(); print(f" {m:<5} poll ok={ok!s:<5}        ", sync_view(e))
```
```
Sleeper:
 200, 5 picks              status=live     picks_stale=False silent=0.0 err=
 304 for 4 minutes         status=live     picks_stale=True  silent=240.0 err= | picks 5
 timeout  poll ok=False      status=live     picks_stale=True  silent=245.0 err=ReadTimeout: timed out | picks kept 5
 html     poll ok=False      status=stale    picks_stale=True  silent=250.0 err=JSONDecodeError: Expecting value: line 1 column 1 (char 0) | picks kept 5
 401      poll ok=False      status=stale    picks_stale=True  silent=255.0 err=HTTPStatusError: Client error '401 Unauthorized' for url 'ht | picks kept 5
 401 for 35s more          status=failing  picks_stale=True  silent=285.0 err=HTTPStatusError: Client error '401 Unauthorized' for url 'ht
 paused (meta poll)        status=live     picks_stale=False silent=290.0 err= paused True
 resumed, a pick arrives   status=live     picks_stale=False silent=0.0 err=
 wall clock +1h, no poll   status=failing  picks_stale=True  silent=3600.0 err=
  ...after one poll         status=live     picks_stale=True  silent=3600.0 err=
  ...a pick arrives         status=live     picks_stale=False silent=0.0 err=
 wall clock -30min         status=live     picks_stale=False silent=0.0 err=
  ...3 real minutes later   status=live     picks_stale=False silent=0.0 err= (truth: 180s of silence)
ESPN:
 200, 3 picks              status=live     picks_stale=False silent=0.0 err=
 304s for 4 min (every 6th full)  status=live     picks_stale=True  silent=240.0 err=
 html  poll ok=False         status=live     picks_stale=True  silent=245.0 err=JSONDecodeError: Expecting value: line 1 column 1 (char 0)
 401   poll ok=False         status=stale    picks_stale=True  silent=250.0 err=EspnAuthError: ESPN rejected the cookies for [espn_davis_dri
```

## Not reached

Nothing. All eight situations in the handoff's step 2 were driven.

---

## Appendix: `common.py` (the shared throwaway helper)

```python
"""Shared throwaway helpers: real CockpitService/syncs, fake upstreams (tests' shapes)."""
from __future__ import annotations
import copy, json, sys, time
from pathlib import Path
from typing import Any
import httpx
REPO = Path("/work")
sys.path.insert(0, str(REPO / "src"))
from audible.config import load_league, LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.live import Pick, my_slot_on_clock
from audible.draft.service import CockpitService
from audible.draft.sync import DraftUpdate, SleeperSync, EspnSync, EspnIdBridge
from audible.adapters.espn import EspnAdapter
from audible.adapters.sleeper import SleeperAdapter
from audible.server.state import build_state

FIX = REPO / "tests" / "fixtures"
SLEEPER = load_league(REPO / "leagues" / "sleeper_boyfun.toml")
DAVIS = load_league(REPO / "leagues" / "espn_davis_drive.toml")
GREEN = load_league(REPO / "leagues" / "espn_green_hope.toml")
POSITIONS = ["RB", "WR", "QB", "WR", "RB", "TE", "WR", "QB", "LB", "K"]

def entry(i: int) -> DraftEntry:   # tests/test_sync_staleness.py::_entry
    pos = POSITIONS[(i - 1) % len(POSITIONS)]
    return DraftEntry(player_id=f"p{i:03d}", name=f"Player {i:03d}", position=pos,
        eligible_positions=frozenset({pos}), team="XX", model="consensus",
        points=400.0 - i, modeled_xfp=0.0, carried=0.0, consensus=400.0 - i,
        vorp=400.0 - i, vorp_rank=i, consensus_rank=i, opp_rank=i, deviation=False,
        scarcity=400.0 - i, scarcity_rank=i, adp=float(i), adp_rank=i, value=0, flags=())

def board(n: int = 400) -> DraftBoard:
    return DraftBoard("x", [entry(i) for i in range(1, n + 1)])

class Clock:   # tests/test_recorded_draft_window.py::Clock
    def __init__(self, start: float = 1_900_000_000.0) -> None: self.now = start
    def advance(self, s: float) -> None: self.now += s
    def __call__(self) -> float: return self.now

def install_clock(start: float = 1_900_000_000.0) -> Clock:
    c = Clock(start); time.time = c  # patched like the tests' monkeypatch.setattr(time, "time", ...)
    return c

def pk(no: int, pid: str, teams: int = 10, rounds: int = 20) -> Pick:
    return Pick(pick_no=no, round=(no - 1) // teams + 1,
                draft_slot=my_slot_on_clock(no, teams, rounds) or 0, player_id=pid)

def upd(picks, status="drafting", rounds=None) -> DraftUpdate:
    return DraftUpdate(draft_id="d1", picks=list(picks), rounds=rounds, status=status,
                       draft_type="snake")

def espn_detail() -> dict[str, Any]:
    return json.loads((FIX / "espn_draft_detail.json").read_text())

def espn_filled(detail, made, in_progress=True, drafted=False):
    """tests/test_espn_sync.py::_drafted"""
    payload = copy.deepcopy(detail)
    payload["draftDetail"]["inProgress"] = in_progress
    payload["draftDetail"]["drafted"] = drafted
    by = {int(p["overallPickNumber"]): p for p in payload["draftDetail"]["picks"]}
    for overall, pid in made:
        by[overall]["playerId"] = pid
    return payload

class Seq:
    """A MockTransport handler serving a mutable response."""
    def __init__(self): self.resp = None; self.calls = []
    def __call__(self, request):
        self.calls.append(request)
        r = self.resp(request) if callable(self.resp) else self.resp
        return r

def espn_sync(config, handler, *, id_map=None, swid=None, **kw) -> EspnSync:
    ad = EspnAdapter(swid=swid or espn_detail()["_my_swid"], espn_s2="s2",
                     transport=httpx.MockTransport(handler))
    return EspnSync(config, adapter=ad, bridge=EspnIdBridge(id_map or {}), **kw)

class FakeSync:
    """DraftSync double: returns the queued DraftUpdate (or raises it)."""
    name = "fake"
    def __init__(self): self.next = None
    def poll(self, draft_id, *, want_meta, slot_locked):
        if isinstance(self.next, BaseException): raise self.next
        return self.next
    def close(self): pass

def svc_with_fake(config=SLEEPER, slot=4, rounds=20, clock=None, **kw):
    import tempfile
    fs = FakeSync()
    s = CockpitService(config, state_dir=Path(tempfile.mkdtemp()), slot_override=slot, sync=fs, **kw)
    s.board = board(); s.session.draft_id = "d1"; s.session.slot = slot
    s.session.slot_source = "override"; s.session.rounds = rounds
    return s, fs

def feed(s, fs, picks, status="drafting", rounds=None):
    fs.next = upd(picks, status, rounds); assert s.poll_once() is True
```
