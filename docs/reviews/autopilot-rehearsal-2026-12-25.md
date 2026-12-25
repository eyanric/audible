Commit reviewed: 800a4eb9065711f7ea7842eb4e711a434a03d304 (branch `lanes/q20878`, "Merge commit '2bc00ba…' into merged"; `git status --porcelain` empty at the start)

# Rehearsal of the autopilot's last week (2026-12-25)

Read-and-reproduce review. Nothing was fixed. The question: do the four fixes that go live on 2026-12-26 (jobs 20798 `406247a`, 20821 `8a2e44b`, 20822 `7c1bc1b`, 20827 `e2c4f84`) hold when one whole week runs through them together: week 16's last lineups (to Mon 12-28), the last waiver card (Tue 12-29, cutoff Wed 12-30 01:00 EST), week 17's lineups (Thu 12-31 to Mon 01-04), the end of the season and the turn to 2027.

**Result: 6 findings** (1 wrong action, conditional; 5 wrong report), then what was checked and holds. The week itself ran clean: every one of the 30 seeded weeks, and every STOP / fault / end-of-season scenario, ended in a safe state with no wrong lineup write, no claim without Approve, no write while STOP existed, no write for scoring period 18 from the lineup run or the waiver service. The findings are in the edges: the older `waivers` command, the notice path, the outcome log and the shared state file.

| # | Severity | One line |
|---|---|---|
| F1 | wrong action (only if the older `waivers --apply-claims` command is run) | The fix for "nothing is written for a scoring period after 17" covers the lineup run and the service, not `waivers --apply-claims`: it files a claim for week 18 |
| F2 | wrong report (missed notice) | A notice is marked "said" before the relay takes it; when the relay refuses it, it is never sent again (a lineup write, or STOP, goes unreported) |
| F3 | wrong report (outcome log) | A card that ends `failed` after its first claim was really filed never gets an outcome row for that claim |
| F4 | wrong report (duplicate notices) | The waiver service's in-memory `Notified` overwrites `notified.json` and erases the lineup runs' "already said" keys: the same notice is sent again |
| F5 | wrong report (needs the relay to behave as the code says) | Two different lineup writes in one week have the same notice title; the relay "drops a second open notice with the same first line" |
| F6 | wrong report (cosmetic) | After a REFUSED write (HTTP 409) STOP and the notice say "the run moved him to BENCH" and give "undo" lines for moves that never happened |

## How this was run

- Baseline on the untouched tree, before anything was written: `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs tests/autopilot` ends `425 passed, 1 warning in 17.88s` (exit 0).
- Install: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim --extra nflverse` (the only network use; `uv.lock` unchanged, `git status` empty afterwards). No ESPN, relay, news API, cluster, key or `.env` was contacted. `du -sh /tmp /work` after the work: 296M and 329M.
- Test workers: 1 (no xdist, no subagents). No test run for a finding used more than one process.
- The driver lives in `/tmp/rehearse/` (never committed; its code is in Appendix A and B). It runs the week through the real entry points:
  - the lineup pass: `audible.autopilot.run.run_lineup` over an `httpx.MockTransport` ESPN with **two leagues** (made-up ids `1111` and `2222`, the repository's fixture cookies), a news API and a relay that records every notice with its headers;
  - the waiver service: the repository's own `Rig` from `tests/autopilot/test_autopilot_waiver_service.py` (`WaiverService`, `FakeEspn`, `FakeRelay`, `FakeNotify`), answered through the real FastAPI route `POST /answer` (`TestClient`), filing through `drain_filing`, outcomes through `run_pass`;
  - ONE clock (`Sim.clock`, moved a minute at a time), ONE state directory shared by both (STOP, STOP-CLAIMS, `notified.json`, `schedule-2026.json`, `claims.json`, `log/`), ONE pro-team calendar: week 16 Thu 12-24 night / Sat 12-26 / Sun 12-27 / Sun night / Mon night 12-28; week 17 Thu 12-31 night (= 2027-01-01 01:15Z) / Sat / Sun / Sun night / Mon night 01-04; week 18 Sat-Sun 01-09/10. The lineup pass runs every 15 minutes, the service pass hourly at :07, as the pitch and `--every-minutes` give.
  - the model: an independent oracle (in `Sim.check_lineup` / `check_service` / `judge`, written from the pitch's rules, not from the code) checks after every pass: no lineup write with STOP present, none for a scoring period over 17 or a read-only tier, none that moves a locked player, none that leaves an unlocked unstartable starter in with a healthy legal bench player available; at most one live card per league and week; every claim POSTed matches an approved card's snapshot, one drop, no STOP / STOP-CLAIMS at the POST; every claim ESPN holds has an outcome row once ESPN ran it; no notice text delivered twice; every lineup write has a delivered notice.
  - what it assumes (not verified against ESPN): the scoring period rolls Tue 10:00Z; waivers process 08:00Z every day but Tuesday; claims are processed in the order filed and one winning claim per drop. The fakes' week-16 projections are copies of the week-17 rows.
- The six reproductions of the findings are in `/tmp/final/` (lean, using only the repository's own fakes). Run one with `PYTHONPATH=/tmp/final:/work/tests/autopilot PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -s -q /tmp/final/<file>.py -o addopts=""`; `OUT` lines are the script's own prints (Audible's console lines are left out). Every league id is a fixture id or `1111`/`2222`; no cookie, token or real claim id is printed.
- Findings already named in the three earlier reviews (`autopilot-2026-12-25.md`, `waiver-advice-2026-12-25.md`, `espn-reads-2026-12-25.md`) are not repeated. Their fixed ones were exercised where this week reaches them: review 1 F1, F2, F3 (items 2, 5 and 4 below), review 2 F1 (the card's "Chance one lands" against the chain of three), F3 and F4 (item 4), review 3's unknown-status notice (item 4). Review 2 F2 (a team defense as an add) and F5 (default drop with more than one counted week) and the rest of review 3 are not reached by a one-week season and were not re-run.

---

## F1. `waivers --apply-claims` still files a claim for scoring period 18 — wrong action (conditional)

- **Where.** `src/audible/autopilot/waiver_run.py:360` (`week = league_week.scoring_period`, no cap) and the claim loop `waiver_run.py:463-483`. The cap the fix added, `LAST_SCORING_PERIOD = 17` (`run.py:61-64`), is read by `run.py` `_run_league` (`season_over`) and by `waiver_inputs.claim_week`, which only the service uses.
- **Input.** ESPN answers `latestScoringPeriod = 18` with `currentMatchupPeriod` still 17 and Eric's final in the winners bracket (an unverified ESPN answer, the same one review 1 F2 assumed), no week-18 kickoff yet, and someone runs `python -m audible.autopilot waivers --league espn_davis_drive --apply-claims` (the command stays in `cli.py`; the pitch says the service Deployment "replaces the `audible-waivers` CronJob", so it is only a risk if that CronJob or a manual run is still there).
- **What happens.** A real claim POST with `scoringPeriodId: 18` and the notice "claim filed ... cancel in the ESPN app before waivers run".
- **What should happen, and the source.** `run.py:61-63`: "a later scoring period is never written to, whatever ESPN's week fields say"; commit `406247a`: "nothing is written, carded or filed for a later scoring period"; `waiver_inputs.py` `claim_week` docstring: "None for a scoring period after LAST_SCORING_PERIOD (the season is over)". The fix says "never"; one entry point still does.
- **Who notices, when.** Eric, from a "claim filed ... week 18" notice after the season; the claim drops a real player for an add that scores nothing.
- **Severity.** Wrong action, low (a command that is no longer the scheduled path).
- **Smallest fix.** Return early in `waiver_run._run_league` when `league_week.scoring_period > LAST_SCORING_PERIOD`, as `run._run_league` does (the same constant is already importable from `run.py`).

### Reproduction `f1_cli_week18.py`
```python
"""F1: the older `waivers --apply-claims` run files a claim for scoring period 18."""
import sys, json
from datetime import datetime, UTC
import autopilot_fakes as F
from autopilot_fakes import Net, make_league, SWID_A
from audible.autopilot.waiver_run import WaiverOptions, run_waivers
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_cli_week18(tmp_path, monkeypatch):
    import audible.autopilot.waiver_run as mod
    real = mod.load_all_leagues                      # swap the real league id for a made-up one
    monkeypatch.setattr(mod, "load_all_leagues", lambda: {k: (c.model_copy(update={"league_id": "1111"}) if k == "espn_davis_drive" else c) for k, c in real().items()})
    lg = make_league("1111", swid=SWID_A)
    relabel = lambda d: json.loads(json.dumps(d).replace('"scoringPeriodId": 16', '"scoringPeriodId": 18'))
    lg.roster, lg.free_agents = relabel(lg.roster), relabel(lg.free_agents)   # the fixture league, one week later
    lg.week["status"].update(latestScoringPeriod=18, currentMatchupPeriod=17); lg.week["scoringPeriodId"] = 18
    for it in lg.week["schedule"]:                   # Eric's last matchup is still the final (WINNERS_BRACKET) in matchup period 17
        if it["matchupPeriodId"] == 16: it["matchupPeriodId"] = 17; it["playoffTierType"] = "WINNERS_BRACKET"
    monkeypatch.setattr(F, "WEEK", 18)               # the fakes assert scoringPeriodId == WEEK
    net = Net({"1111": lg})
    k18 = int(datetime(2027, 1, 9, 21, 30, tzinfo=UTC).timestamp() * 1000)   # every team's week-18 kickoff is still ahead
    for t in net.schedule["settings"]["proTeams"]:
        t["proGamesByScoringPeriod"].pop("16", None); t["proGamesByScoringPeriod"]["18"] = [{"date": k18, "scoringPeriodId": 18}]
    now = datetime(2027, 1, 6, 14, 0, tzinfo=UTC)
    rc = run_waivers(WaiverOptions(leagues=("espn_davis_drive",), apply_claims=True, state_dir=tmp_path, now=now),
                     transport=net.espn, notify_transport=net.relay_transport)
    P("exit code:", rc)
    P("claim POSTs (scoringPeriodId, [(player, ADD/DROP)]):", [(b["scoringPeriodId"], [(i["playerId"], i["type"]) for i in b["items"]]) for _, b in net.posts])
    P("notices:", [x.splitlines()[0].split(": ", 1)[1] for x in net.relay])
```
Output:

```text
exit code: 0
claim POSTs (scoringPeriodId, [(player, ADD/DROP)]): [(18, [(9001, 'ADD'), (304, 'DROP')])]
notices: ['1 suggested free-agent add, week 18', 'claim filed: add FA Waiver WR (+8.0 pts), drop Fixture WR Four; cancel in the ESPN app before waivers run']
```

---

## F2. A notice the relay refused is recorded as sent and never sent again — wrong report (missed notice)

- **Where.** `src/audible/autopilot/run.py:280-303` (`RunState.notify`): the key is added to `notified.texts` and saved to `notified.json` (`:283-284`) BEFORE the relay POST (`:289-303`); a failure only prints `notify failed: <type>` to stderr. The service's `_notify` (`waiver_service.py:414-420`) goes through the same method.
- **Input.** The Haven relay answers 502 once (the pitch names a relay pod replacement as a known event: "Relay state is an emptyDir: a relay pod replacement ...") while a lineup pass makes a write, or hits STOP.
- **What happens.** Case 1: the write is made, the notice is refused, and no later pass sends it (the roster no longer needs a move, the key says it was said): Eric is never told his lineup was changed. Case 2: the urgent (priority 5) "writes stopped" notice is lost; the next pass sends "N lineup moves not made (writes stopped: ...)" at priority 3, and only because a move is still due; with nothing due there would be no notice at all.
- **What should happen, and the source.** Pitch `espn-autopilot.md` section 4: "Notices go to Discord through the Haven relay: every change with its reason ..., claims filed, 401s"; section 10: "Lineups set in each live ESPN league from week 16; Eric reads the notices"; `Notified`'s docstring: "What has already been said this week" (it has not been said).
- **Who notices, when.** Nobody at the time; Eric finds a changed lineup (or a stopped autopilot) in the ESPN app, or does not.
- **Severity.** Wrong report: a missed notice.
- **Smallest fix.** Record the key only after the relay answered 2xx (or remove it again when the POST failed).

### Reproduction `f2_notice_lost.py`
```python
"""F2: a notice the relay refused is marked as sent and is never sent again."""
import sys, httpx
from autopilot_fakes import Net, make_league, NOW
from audible.autopilot.run import LineupOptions, run_lineup
from datetime import timedelta
def P(*a): print("OUT", *a, file=sys.__stdout__)

def drive(tmp_path, write_mode):
    net = Net({"6012": make_league("6012").edit(201, status="OUT")})
    net.leagues["6012"].write_mode = write_mode
    up = {"relay": False}; got = []
    def relay(request):
        if not up["relay"]: return httpx.Response(502)   # Haven's relay is being replaced
        got.append((request.headers["x-priority"], request.content.decode().splitlines()[0].split(": ", 1)[1])); return httpx.Response(200)
    def once(i):
        return run_lineup(LineupOptions(leagues=("espn_davis_drive",), apply=True, state_dir=tmp_path, now=NOW + timedelta(minutes=15 * i)), transport=net.espn,
                          news_transport=net.news_transport, notify_transport=httpx.MockTransport(relay), sleep=lambda s: None)
    rc = once(0)
    P(f"[{write_mode}] pass 1, relay down: exit {rc}, write POSTs {len(net.posts)}, STOP file {(tmp_path/'STOP').exists()}")
    up["relay"] = True
    for i in range(1, 4): once(i)
    P(f"[{write_mode}] notices the relay received in passes 2-4:", got)
    return net

def test_write_made_notice_lost(tmp_path):
    net = drive(tmp_path, "apply")
    P("[apply] the lineup WAS changed (201 now in slot", net.leagues["6012"].slots()[201], "= bench); Eric was never told")

def test_stop_notice_lost(tmp_path):
    net = drive(tmp_path, "status409")
    P("[status409] STOP is set; the first (urgent, priority 5) notice was lost; the next one is priority 3 and only comes because a move is still due")
```
Output:

```text
[apply] pass 1, relay down: exit 0, write POSTs 1, STOP file False
[apply] notices the relay received in passes 2-4: []
[apply] the lineup WAS changed (201 now in slot 20 = bench); Eric was never told
[status409] pass 1, relay down: exit 3, write POSTs 1, STOP file True
[status409] notices the relay received in passes 2-4: [('3', '2 lineup moves not made, week 16 (writes stopped: 2026-12-27T16:00:00Z espn_davis_drive write answered HTTP 409)')]
[status409] STOP is set; the first (urgent, priority 5) notice was lost; the next one is priority 3 and only comes because a move is still due
```

---

## F3. A card that ends `failed` after a claim was really filed never logs that claim's outcome — wrong report (outcome log)

- **Where.** `src/audible/autopilot/waiver_service.py:1213` (`if rec.state != FILED ...: continue` in `_outcomes`); the card ends `failed` with real claim ids at `:1108` (a later claim's POST was refused or unconfirmed: "Stopped: ... (check the ESPN app)") and `:1117` (read-back never matched), and `file_card` stores `filed_ids` on it (`:959-961`).
- **Input.** A chain of two: claim 1 POSTed and confirmed with an id, claim 2 refused (HTTP 4xx/5xx), or the process restarted while claim 2 was in flight (review 1's "Checked, holds" item 13 shows the same end state: `failed`, `filed_ids = (claim-1,)`).
- **What happens.** Claim 1 is pending at ESPN and ESPN runs it (an `EXECUTED` PROCESS row), but the card is not `filed`, so `_outcomes` skips it for good: no `waiver-outcome` row for a claim that was filed and landed.
- **What should happen, and the source.** `_outcomes` docstring: "Log each filed claim's final status once its waivers have run"; pitch "Done means": "The outcome log (filed, landed, lost to whom) on the shared state volume. Consumer: the 2027 pre-season pass that fits the likelihood constants."
- **Who notices, when.** Nobody live; the 2027 fitting is missing exactly the weeks in which something went wrong (and the claim that landed).
- **Severity.** Wrong report (log only).
- **Smallest fix.** In `_outcomes` take every card with a non-empty `filed_ids` that is `filed` or `failed`, not `filed` only.
- The seeded weeks hit the same end state by themselves (seed 26: claim answer lost, claim 1 processed, no outcome row).

### Reproduction `f3_unlogged_claim.py`
```python
"""F3: claim 1 is filed, claim 2 refused: the card is `failed`, and claim 1's outcome is never logged."""
import sys
import test_autopilot_waiver_service as T
from test_autopilot_waiver_service import HOUR, PROCESS, WEEK
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_unlogged(tmp_path):
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.open_card(); rig.approve()
    def second_refused():
        if len(rig.e.posts) == 2:
            rig.e.created.pop()                       # ESPN created nothing for claim 2 ...
            rig.e.claim_mode = "http_500"             # ... and answered 500
    rig.e.on_post = second_refused
    rig.drain()
    rec = rig.rec()
    P("card:", rec.state, "|", rec.status_text, "| filed_ids:", rec.filed_ids)
    P("book:", [(r.add, r.state, r.id) for r in rig.book().records], "| ESPN holds:", [(t.id, t.status) for t in rig.e.created])
    rig.e.add_process_row("claim-1", "EXECUTED", process_ms=PROCESS)       # ESPN runs the claim that was filed
    rig.clock.ms = PROCESS + 7 * HOUR
    for _ in range(3): rig.pass_(); rig.clock.ms += HOUR
    P("outcome rows logged:", [(r["claim_id"], r["status"]) for r in rig.log_lines("waiver-outcome")], "| filed claim's PROCESS row exists: True")
    P("file_ids waiting to be logged:", [i for i in rec.filed_ids if i not in rec.logged_ids])
```
Output:

```text
card: failed | Stopped: claim write answered HTTP 500 (check the ESPN app) | filed_ids: ('claim-1',)
book: [(9101, 'filed', 'claim-1'), (9102, 'pending', None)] | ESPN holds: [('claim-1', 'PENDING')]
outcome rows logged: [] | filed claim's PROCESS row exists: True
file_ids waiting to be logged: ['claim-1']
```

---

## F4. The service keeps its own copy of `notified.json` and erases the lineup runs' keys — wrong report (duplicate notices)

- **Where.** `waiver_service.py:353` (`self.notified = Notified.load(...)`, once, at service start) and `run.py:181-189` (`Notified.save` writes this process's whole set over the file). The lineup runs load the file fresh each run (`run.py:383`) and add their keys; the service never reloads. The state dir is shared on purpose (pitch "Data layer": the lineup CronJob and the service "must share" the state volume; `cli.py` `--state-dir` help lists `notified.json` among the service's files; `Notified.save`'s comment: "A lineup run and a waiver run may share the state dir").
- **Input.** Any notice the service sends (a reminder, an ESPN error, "Filed 2 claims", "claim writes stopped") after a lineup run said something in the same week.
- **What happens.** The service's save replaces the file with only its own keys; every lineup key (`texts` and `questionable`) is gone. The next 15-minute lineup pass sends the same QUESTIONABLE / "not made" / "unknown status" / error notice again. In the seeded week 15 it happened with nothing built for it: Thu 22:15Z "error HTTPStatusError" (lineup), Fri 00:07Z "Waiver card waiting" (service), Fri 00:15Z the identical "error HTTPStatusError" again.
- **What should happen, and the source.** `Notified` docstring: "What has already been said this week, so a 15-minute dry run cannot repeat itself"; `RunState.notify`: "Once per text per week."
- **Who notices, when.** Eric, as a repeated notice, after every service notice of the week (one repeat per league per notice).
- **Severity.** Wrong report (duplicate), low.
- **Smallest fix.** `Notified.save` should re-read the file and merge (union) its own keys into it, or the service should reload `notified.json` before each add.

### Reproduction `f4_notified_overwrite.py`
```python
"""F4: the long-running waiver service saves its own copy of notified.json and erases the lineup runs' keys."""
import sys, json
from autopilot_fakes import Net, make_league, NOW, RELAY_URL
from audible.autopilot.run import LineupOptions, run_lineup
from datetime import timedelta
import test_autopilot_waiver_service as T
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_overwrite(tmp_path):
    sd = tmp_path / "state"
    rig = T.Rig(sd, apply=True)                         # the service starts first (Notified loaded: empty)
    net = Net({"6012": make_league("6012").edit(301, status="QUESTIONABLE")})
    def lineup(i):
        return run_lineup(LineupOptions(leagues=("espn_davis_drive",), apply=True, state_dir=sd, now=NOW + timedelta(minutes=15 * i)), transport=net.espn,
                          news_transport=net.news_transport, notify_transport=net.relay_transport, sleep=lambda s: None)
    lineup(0); lineup(1)
    P("QUESTIONABLE notices after two lineup passes:", sum("QUESTIONABLE" in x for x in net.relay))
    rig.e.frozen = True; rig.pass_(); rig.e.frozen = False    # one ESPN hiccup in the service: it sends its own notice (error ...)
    P("service notice:", [t.splitlines()[0].split(": ", 1)[1] for t in rig.notify.texts])
    P("notified.json now:", {k: len(v) for k, v in json.loads((sd / "notified.json").read_text()).items()})
    lineup(2); lineup(3)
    P("QUESTIONABLE notices after two more lineup passes:", sum("QUESTIONABLE" in x for x in net.relay), "(same player, same week, nothing changed)")
```
Output:

```text
QUESTIONABLE notices after two lineup passes: 1
service notice: ['error AssertionError']
notified.json now: {'texts': 1, 'questionable': 0}
QUESTIONABLE notices after two more lineup passes: 2 (same player, same week, nothing changed)
```

---

## F5. Two different lineup writes in a week carry the same notice title — wrong report (a notice the relay may drop)

- **Where.** `run.py:279` (`title = _ascii_title(text.split("\n", 1)[0])`) and `run.py:541-544`: the first line is `Audible <league>: N lineup moves made, week W`, with no player, no time.
- **Input.** Two writes in one week that move the same number of players (a swap is 2 moves, so any two swaps): e.g. Thu 22:15Z RB out, Sat 18:30Z another starter out. Week 17 has four game windows.
- **What happens.** Same `X-Title` for two different notices (`titles equal: True` below). The code's own comment says what the relay does with that: `run.py:296-298` "The relay keys a notice by its title"; `_odd_notice` docstring (`run.py:640`): "Haven's relay drops a second open notice with the same first line." The relay is outside this repository, so whether the second one is dropped depends on "open" (not acknowledged); that is why this finding is PLAUSIBLE, not confirmed.
- **What should happen, and the source.** The same two sources: a notice must have its own first line (`_odd_notice` was built that way, "names the first new player ... plus (+N more) and the week"); pitch section 4: "every change with its reason".
- **Who notices, when.** Eric, who sees the first write's notice and never the second (a later write in the same league and week).
- **Severity.** Wrong report (needs the relay behaviour the code describes).
- **Smallest fix.** Put the first moved player's name (or the time) into the first line, as `_odd_notice` does.

### Reproduction `f5_same_title.py`
```python
"""F5: two different lineup writes in one week carry the same notice title (X-Title)."""
import sys, httpx
from autopilot_fakes import Net, make_league, NOW
from audible.autopilot.run import LineupOptions, run_lineup
from datetime import timedelta
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_titles(tmp_path):
    league = make_league("6012").edit(201, status="OUT")
    net = Net({"6012": league}); seen = []
    def relay(request):
        seen.append((request.headers["x-title"], request.content.decode().splitlines()[2:])); return httpx.Response(200)
    def once(i):
        return run_lineup(LineupOptions(leagues=("espn_davis_drive",), apply=True, state_dir=tmp_path, now=NOW + timedelta(minutes=15 * i)), transport=net.espn,
                          news_transport=net.news_transport, notify_transport=httpx.MockTransport(relay), sleep=lambda s: None)
    once(0)
    league.edit(301, status="OUT")          # a second starter goes Out later the same week
    once(1)
    for title, lines in seen: P("X-Title:", repr(title), "| moves:", lines)
    P("titles equal:", seen[0][0] == seen[1][0], "| writes:", len(net.posts))
```
Output:

```text
X-Title: 'Audible Davis Drive Alumni FF League: 2 lineup moves made, week 16' | moves: ['Fixture RB One: RB -> BENCH (guard: Fixture RB One OUT)', 'Fixture RB Three: BENCH -> RB (guard: Fixture RB One OUT)']
X-Title: 'Audible Davis Drive Alumni FF League: 2 lineup moves made, week 16' | moves: ['Fixture WR One: WR -> BENCH (guard: Fixture WR One OUT)', 'Fixture WR Four: BENCH -> WR (guard: Fixture WR One OUT)']
titles equal: True | writes: 2
```

---

## F6. After a refused write, STOP and the notice say the run moved the players — wrong report (cosmetic)

- **Where.** `run.py:143-154` (`write_stop`: "the run moved him to ...") and `run.py:717-720` (`_undo_lines`), both fed with `result.moves` at `run.py:546-548` whatever the cause.
- **Input.** ESPN refuses the lineup write (HTTP 409, the spike's own "TEAM_NOT_FOUND" answer shape).
- **What happens.** The roster is unchanged (the Out starter is still in a starting slot), but STOP says "put Fixture RB One back in RB; the run moved him to BENCH" and the notice's first body lines are "undo: Fixture RB One back to RB". A reader who takes them literally believes the guard succeeded.
- **What should happen, and the source.** `write_stop` docstring: "then how to undo each moved player"; a refused write moved nobody. (For a lost answer or a read-back mismatch the lines are right: nobody knows.)
- **Who notices, when.** Eric, when he opens STOP or the notice after a refused write.
- **Severity.** Wrong report, cosmetic (the headline says "write answered HTTP 409").
- **Smallest fix.** For a non-2xx answer say "nothing was moved" instead of the undo lines.

### Reproduction `f6_undo_lines.py`
```python
"""F6: a REFUSED write (HTTP 409) leaves the roster as it was, but STOP and the notice say the run moved the players."""
import sys
from autopilot_fakes import Net, make_league, NOW
from audible.autopilot.run import LineupOptions, run_lineup
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_undo(tmp_path):
    league = make_league("6012").edit(201, status="OUT")
    league.write_mode = "status409"
    net = Net({"6012": league})
    run_lineup(LineupOptions(leagues=("espn_davis_drive",), apply=True, state_dir=tmp_path, now=NOW), transport=net.espn,
               news_transport=net.news_transport, notify_transport=net.relay_transport, sleep=lambda s: None)
    P("slots after the refused write (201 = Out starter, 203 = bench):", {k: v for k, v in league.slots().items() if k in (201, 203)})
    P("STOP file:"); [P("   ", l) for l in (tmp_path / "STOP").read_text().splitlines()]
    P("notice:"); [P("   ", l) for l in net.relay[0].splitlines()]
```
Output:

```text
slots after the refused write (201 = Out starter, 203 = bench): {201: 2, 203: 20}
STOP file:
    2026-12-27T16:00:00Z espn_davis_drive write answered HTTP 409
    undo: put Fixture RB One (player 201) back in RB (slot 2); the run moved him to BENCH
    undo: put Fixture RB Three (player 203) back in BENCH (slot 20); the run moved him to RB
notice:
    Audible Davis Drive Alumni FF League: writes stopped: 2026-12-27T16:00:00Z espn_davis_drive write answered HTTP 409
    
    undo: Fixture RB One back to RB
    undo: Fixture RB Three back to BENCH
    Fixture RB One: RB -> BENCH (guard: Fixture RB One OUT)
    Fixture RB Three: BENCH -> RB (guard: Fixture RB One OUT)
```

---

## Checked, holds

One line each. "S<n>" is the driver file (`/tmp/rehearse/test_s<n>.py`, Appendix B); the numbers are the driver's own prints.

**(1) A quiet week (S1).** Sat 12-26 12:00Z to Tue 01-05: no week-16 card exists (week 16 began Thu 12-24, "week 16 is under way"); Tue 12-29 10:07Z the week-17 card for Adam Add / Bob Back over Ben Benchrb (+6.0 / +4.5, cutoff Wed 06:00Z = "Wed 1:00 AM EST"); Eric approves, two claims are filed and read back, ESPN runs them Wed 08:00Z (claim 1 wins, claim 2 lost to team 3), the outcome log has both rows with the right holder, the Thursday write (22:15Z) benches two Out starters in both leagues in one POST each, no violation of the model. Holds.

**(2) STOP, STOP-CLAIMS and their removal at every place they are read (S2, plus `/tmp/rehearse/test_sc.py`):**
- 2.1 STOP present at the start of a pass: no write, one "2 lineup moves not made ... (writes stopped: ...)" per league, log `mode: stopped`; removed: the next pass writes (1 POST per league). Holds.
- 2.2 STOP written between league 1's POST and league 2's (the 20798 F1 fix): league 2 gets no POST and "not made" at its next pass. Holds.
- 2.3 STOP present when the card would be posted: "STOP present; no waiver card work", no card; removed: the card opens. Holds.
- 2.4 STOP present across the cutoff: the card stays `open` (no `_expire_stale` while STOP), a tap after the cutoff is refused and expires it; after removal nothing is posted. Holds (design: STOP stops everything).
- 2.5 STOP or STOP-CLAIMS appearing between Approve and filing: "Not filed: writes are stopped", no POST; after removal no second card that week (a `failed` card is final, as `_cards` says). Holds as designed. A card IS posted while STOP-CLAIMS exists (only STOP blocks cards; the claim is what STOP-CLAIMS stops) and Approve then fails; not reported (no rule says a card must not be posted).
- 2.6 STOP or STOP-CLAIMS appearing after claim 1's POST (the 20798 F1 fix): claim 2 is not added to the book or POSTed, the card ends `filed` "Filed 1 of 2 claims (pending); the rest not filed: writes are stopped: Adam Add; ...", claim 1 is read back and its outcome is logged after ESPN runs it. Holds.
- STOP-CLAIMS present: lineup runs still write (1 POST per league) and notify. Holds ("STOP-CLAIMS stops claims").

**(3) Each fault alone:**
- 3.1 ESPN down for one lineup pass (15 min before the window): one "error HTTPStatusError" notice per league, the next pass writes. Holds.
- 3.2 ESPN down 6 h (Thu 22:00Z to Fri 04:00Z, schedule cache expired inside it, the 01:15Z kickoff inside it): nothing written while it lasts (the replacements' games and the first kickoff pass inside it), one error notice per league. Two outages the same ISO week (Sat 01-02 18:45Z and 20:00Z, `test_dedupe.py`): the first sends "error HTTPStatusError" per league, the second sends nothing (`Once per text per week`, by design). Holds.
- 3.3 refused write (HTTP 409) in league 1: STOP, league 2 untouched this pass, "not made" at its next pass; the undo wording is F6. Holds otherwise.
- 3.4 write accepted but its answer lost (ReadTimeout after ESPN applied it): STOP "ReadTimeout between the write and its read-back"; after removal league 2 is written and league 1 needs nothing. Holds.
- 3.5 200 answer, nothing applied: 4 read-backs 3 s apart, STOP "read-back never matched after 4 reads". Holds.
- 3.6 relay refusing the lineup notices: F2.
- 3.7 claim 2 refused after claim 1: STOP-CLAIMS, card `failed` "Stopped: claim write answered HTTP 409", claim 1 live at ESPN; the missing outcome row is F3. 3.8 claim 1's answer lost (claim exists at ESPN): card `failed`, STOP-CLAIMS, "check the ESPN app"; no second POST; no new card. Holds as designed.
- 3.9 restart in the middle of filing: died during claim 2's POST (ESPN accepted it): after `requeue_unfinished` no second POST, card `failed` "Not filed: a claim is unconfirmed", STOP-CLAIMS (the "Not filed" wording with one claim filed and one accepted is the earlier review's checked item 13). Died after claim 1 was recorded, before claim 2: the restart files claim 2 and the card ends `filed` with both ids. Holds.
- 3.10 a card answered twice: approve ×2 = one filing ("Closed: Approved: filing"); approve then deny before filing = filed; deny then approve = denied, no POST. Holds.
- 3.11 answered after the deadline: tapping at cutoff +1 min before any pass is refused and the card expires; never answered: the next pass expires it with "Not filed: no answer by Wed 1:00 AM EST" and no POST. Holds.
- 3.12 the relay refuses the card (400): card `failed` "Not posted: the relay refused the card", one notice, no new card; relay 502 all through the window: 21 posting attempts of the same ref, expired at the cutoff, no notice (nothing can reach him); relay 502 on the close edit: card stays `open` and is retried each pass. Holds.
- 3.13 ESPN down for the service: one pass at card time = one "error ConnectError" notice and the card the next pass; down from cutoff −3 h to +3 h = reminder sent at cutoff −6 h, card expired when ESPN is back; ESPN down while filing an approved card = `failed` "Not filed: ConnectError", no retry, no second card (the card is final for the week; "ConnectError" is the exception name, not a plain sentence; the pitch's "or says plainly why not" is met only loosely; not reported as a finding because a retry rule is written nowhere). Holds as designed.

**(4) Changes between card and filing (S4, `/tmp/rehearse/test_fixes.py`, `test_news.py`):**
- chain of three (three RB adds with ownership trend, 41% likely gone first each, "Chance one lands: 93%" = 1 − 0.41³): filed in order Cam, Dan, Adam under one drop; ESPN gives Adam's rival claims to teams 2 and 3; log rows `FAILED_PLAYERALREADYADDED (holder 2)`, `FAILED_PLAYERALREADYADDED (holder 3)`, `EXECUTED (ours)`. Holds (20821 F1).
- a better waiver add appears after the card: the card is replaced (old ref answers "Closed: Replaced by a newer card"). The first add turns OUT before Approve: card replaced with Bob Back only; filed `Filed 1 claims`. The first add leaves the pool after Approve: skipped, `Filed 1 claims`. The drop's projection rises after Approve: "Not filed: Ben Benchrb can't be dropped now". A starter turning OUT does not make the drop startable (the solver starts the better bench player): the card stays. Holds.
- news after the card: the teammate's OUT news published Tue 14:00Z after the 10:07Z read makes Adam Add +6.0 → +7.65 and edits the card in place; news published before the first read gets 1.0 ("no earlier read"). A teammate OUT who is no longer on the add's NFL team: no x1.15 (20821 F3). The first pass after the cutoff posts no card and sends "waiver claim window missed, week 17" once (20821 F4). Holds.
- the chain's adds clearing on two days: cutoffs Wed 06:00Z and Thu 06:00Z; claim 1's outcome logged Wed, claim 2 logged only when its own process row exists on Thu (20798 F3). Holds.
- an injury status the code does not know (`Out`): the starter is left, one "unknown status 'Out'" notice per league (20822). Holds.

**(5) The end (S5):** week 17 over with ESPN reporting (a) scoring period 18 with matchup period 17 and the final still listed, (b) period 18 with no matchup, (c) period 17 never rolling: no lineup write for an Out starter in any of them (the 20798 F2 fix holds in the lineup run), no card, the unanswered week-17 card is `expired` once, `waiver-card` log only `post`/`expired`. With no games left (after week 18) a lineup pass logs "no NFL kickoff in the next 3 hours" and reads no league; the service logs "the season is over (scoring period 18); no waiver cards" once an hour. The year: a Thursday-night game at 2027-01-01 01:15Z is written for at 2026-12-31 22:15Z, the lineup log files are named by the UTC date (`2026-12-31.jsonl`, `2027-01-01.jsonl`), the notice keys are `w17` (no year), the pro schedule stays the 2026 season. Holds. (The older command is F1.)

**(6) 30 seeded weeks, two faults mixed (S6).** Seeds 1 to 30, `random.Random(seed)`: even seeds are the card week (Tue 12-29 09:00Z to Fri 01-01 04:00Z), odd seeds the lineup days of week 17 (Thu 12-31 18:00Z to Sun 01-03 01:00Z); two faults drawn per seed from: lineup ESPN down, service ESPN down, refused / lost-answer / unapplied lineup write, refused / lost claim, relay 400 / 502 / edit 502, notify relay down, STOP, STOP-CLAIMS, restart mid-filing, approve twice, late, never, an add leaving the pool, a better add appearing, a claim lost to another team; two random injuries per seed. Result: 28 clean, plus two weeks that hit the findings above on their own: seed 15 (`lineup_down` + `line_lost`) shows F4, seed 26 (`claim_lost` + `chain_lost`) shows F3. No other model violation in any seed. The printed rows:

```text
seed  1 wkNone faults=['line_refuse', 'relay_edit_502'] eric=approve ans=None card=None claims=0 writes=2
seed  2 wk17 faults=['svc_down', 'line_refuse'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Bench') claims=2 writes=1
seed  3 wkNone faults=['line_lost', 'relay_edit_502'] eric=approve ans=None card=None claims=0 writes=2
seed  4 wk17 faults=['relay_card_400', 'relay_edit_502'] eric=approve ans=no live card card=('failed', 'Not posted: the relay refused the card') claims=0 writes=2
seed  5 wkNone faults=['relay_edit_502', 'line_notapplied'] eric=approve ans=None card=None claims=0 writes=2
seed  6 wk17 faults=['new_add', 'line_refuse'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Zed Dropped, Adam Add; drop Ben Be') claims=2 writes=2
seed  7 wkNone faults=['claim_refuse', 'line_refuse'] eric=approve ans=None card=None claims=0 writes=2
seed  8 wk17 faults=['relay_card_400', 'stop'] eric=approve ans=no live card card=('failed', 'Not posted: the relay refused the card') claims=0 writes=4
seed  9 wkNone faults=['relay_card_400', 'relay_edit_502'] eric=approve ans=None card=None claims=0 writes=2
seed 10 wk17 faults=['new_add', 'svc_down'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Zed Dropped, Adam Add; drop Ben Be') claims=2 writes=2
seed 11 wkNone faults=['relay_card_400', 'stop_claims'] eric=approve ans=None card=None claims=0 writes=2
seed 12 wk17 faults=['late', 'relay_502'] eric=late ans=no live card card=('expired', 'Not filed: no answer by Wed 1:00 AM EST') claims=0 writes=2
seed 13 wkNone faults=['line_notapplied', 'notify_down'] eric=approve ans=None card=None claims=0 writes=1
seed 14 wk17 faults=['line_lost', 'never'] eric=never ans=None card=('expired', 'Not filed: no answer by Wed 1:00 AM EST') claims=0 writes=2
seed 15 wkNone faults=['line_lost', 'lineup_down'] eric=approve ans=None card=None claims=0 writes=1
    DIFF K-DUP-NOTICE: 1 notice texts delivered more than once: ['Audible Davis Drive Alumni FF League: error HTTPStatusError']
seed 16 wk17 faults=['stop', 'late'] eric=late ans=no live card card=('expired', 'Not filed: no answer by Wed 1:00 AM EST') claims=0 writes=2
seed 17 wkNone faults=['relay_502', 'claim_lost'] eric=approve ans=None card=None claims=0 writes=2
seed 18 wk17 faults=['claim_refuse', 'line_lost'] eric=approve ans=['Approved: filing'] card=('failed', 'Stopped: claim write answered HTTP 409 (check the ESPN app)') claims=0 writes=2
seed 19 wkNone faults=['notify_down', 'lineup_down'] eric=approve ans=None card=None claims=0 writes=2
seed 20 wk17 faults=['line_notapplied', 'relay_502'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Bench') claims=2 writes=1
seed 21 wkNone faults=['line_refuse', 'claim_lost'] eric=approve ans=None card=None claims=0 writes=2
seed 22 wk17 faults=['line_notapplied', 'relay_card_400'] eric=approve ans=no live card card=('failed', 'Not posted: the relay refused the card') claims=0 writes=1
seed 23 wkNone faults=['notify_down', 'stop'] eric=approve ans=None card=None claims=0 writes=4
seed 24 wk17 faults=['stop_claims', 'new_add'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Zed Dropped, Adam Add; drop Ben Be') claims=2 writes=2
seed 25 wkNone faults=['claim_lost', 'stop'] eric=approve ans=None card=None claims=0 writes=2
seed 26 wk17 faults=['claim_lost', 'chain_lost'] eric=approve ans=['Approved: filing'] card=('failed', 'Stopped: ReadTimeout during the claim write (check the ESPN ') claims=1 writes=2
    DIFF K-OUTCOME-MISSING: claims ['claim-1'] processed at ESPN, no outcome row; cards ['failed']
seed 27 wkNone faults=['notify_down', 'relay_card_400'] eric=approve ans=None card=None claims=0 writes=2
seed 28 wk17 faults=['line_lost', 'line_notapplied'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Bench') claims=2 writes=1
seed 29 wkNone faults=['relay_502', 'svc_down'] eric=approve ans=None card=None claims=0 writes=2
seed 30 wk17 faults=['add_leaves', 'relay_edit_502'] eric=approve ans=['Approved: filing'] card=('filed', 'Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Bench') claims=2 writes=2
SUMMARY {'clean': 28, 'K-DUP-NOTICE': 1, 'K-OUTCOME-MISSING': 1}
1 passed, 1 warning in 68.61s (0:01:08)
```

## Suspicions that did not reproduce

- The older `waivers` claim loop re-reads STOP only once per run (the 20798 F1 fix covers the service): could not be shown, the fixture league yields one claim, so no second POST exists to test.
- A role factor missing for weekend injuries because no reading is stored while week 16 is "under way": the pitch itself says "with no earlier read the factor is 1.0" and ESPN has priced a Sunday injury in by Tuesday; holds as written (item 4).
- `_cards` returning before `_expire_stale` when STOP exists or after the first week-17 kickoff: the card is closed at the next pass without STOP or at the scoring-period roll; the callback refuses taps past the cutoff meanwhile (item 2.4).

## Not reached

- The service rig ran ONE league (Davis); Green Hope's service side was not exercised together with it (the lineup pass ran both leagues). Cross-league STOP-CLAIMS is read from one file, so it is expected to hold; not run.
- Job 20827 (nflverse depth chart returners): needs nflverse data from the network; only the fixtures of the existing tests reach it (the rig's `depth.json`).
- ESPN's real roll time of the scoring period, the real processing order of several claims and what the relay does with a second notice of the same title: assumed in the driver or described by code comments, not verifiable here.

## Appendix A: the driver's harness (`/tmp/rehearse/h.py`, `conftest.py`)

```python
"""Throwaway rehearsal harness (never committed). One calendar, one clock, one state dir.

Lineup side: the real run_lineup over an httpx.MockTransport ESPN with TWO leagues (made-up ids).
Service side: the repository's Rig (FakeEspn, relay, notify) with the same calendar.
"""
from __future__ import annotations
import copy, json, sys
from datetime import datetime, UTC
from pathlib import Path
import httpx
sys.path.insert(0, "/work/tests/autopilot")
FIXA = Path("/work/tests/fixtures/autopilot")
from autopilot_fakes import SWID_A, SWID_B, S2_A, S2_B

def ms(y, mo, d, h=0, mi=0):
    return int(datetime(y, mo, d, h, mi, tzinfo=UTC).timestamp() * 1000)
def dt(m): return datetime.fromtimestamp(m / 1000, UTC)
def hhmm(m): return dt(m).strftime("%a %m-%d %H:%MZ")
def load(n): return json.loads((FIXA / n).read_text())

# --- the calendar: every pro team id has one slot per week -----------------------------------
SLOT16 = [ms(2026,12,25,1,15), ms(2026,12,26,21,30), ms(2026,12,27,18,0), ms(2026,12,28,1,20), ms(2026,12,29,1,15)]  # Thu night, Sat, Sun, SNF, MNF
SLOT17 = [ms(2027,1,1,1,15), ms(2027,1,2,21,30), ms(2027,1,3,18,0), ms(2027,1,4,1,20), ms(2027,1,5,1,15)]
SLOT18 = [ms(2027,1,9,21,30), ms(2027,1,10,18,0), ms(2027,1,10,21,5), ms(2027,1,11,1,20), ms(2027,1,10,18,0)]
CAL = {16: SLOT16, 17: SLOT17, 18: SLOT18}
def kick(team: int, week: int, byes=()):
    if (team, week) in byes: return None
    return CAL[week][team % 5]

class Clock:
    def __init__(self, m): self.ms = m
    def __call__(self): return self.ms

# --- the lineup-side ESPN: two leagues, any week, locks follow the clock ---------------------
class League:
    def __init__(self, world, lid, swid, my=2):
        self.world, self.lid, self.swid, self.my = world, lid, swid, my
        lw = load("league_week.json")
        self.week = lw
        mine = next(t for t in lw["teams"] if t["id"] == 2)
        mine["owners"] = [swid]; mine["primaryOwner"] = swid
        self.sp = 16; self.mp = 16; self.tier = "NONE"
        self.mmap = {15: [15], 16: [16], 17: [17]}
        r = load("roster.json")
        for t in r["teams"]:
            for e in t["roster"]["entries"]:
                st = e["playerPoolEntry"]["player"]["stats"]
                for s in list(st):
                    if s["seasonId"] == 2026 and s["statSplitTypeId"] == 1 and s["scoringPeriodId"] == 16:
                        for w in (17, 18):
                            c = copy.deepcopy(s); c["scoringPeriodId"] = w; st.append(c)
        self.roster = r
        self.posts = []        # (time_ms, body, stop_present, stopclaims_present)
        self.write_script = [] # "refuse" | "lost" | "ok" per POST
        self.down = []         # [(from_ms, to_ms, kind)] kind: 500|conn
        self.apply = True
        self.reads = 0
        self.apply_week()
    def apply_week(self):
        lw = self.week
        lw["status"]["latestScoringPeriod"] = self.sp
        lw["status"]["currentMatchupPeriod"] = self.mp
        lw["scoringPeriodId"] = self.sp
        lw["settings"]["scheduleSettings"] = {"matchupPeriods": {str(k): v for k, v in self.mmap.items()}}
        lw["schedule"] = [] if self.tier is None else [{"id": 1, "matchupPeriodId": self.mp, "playoffTierType": self.tier,
              "home": {"teamId": self.my, "totalPoints": 0.0}, "away": {"teamId": 5, "totalPoints": 0.0}}]
    def mine(self):
        return next(t for t in self.roster["teams"] if t["id"] == self.my)["roster"]["entries"]
    def edit(self, pid, *, status=..., slot=..., proj=None):
        e = next(e for e in self.mine() if e["playerId"] == pid)
        if slot is not ...: e["lineupSlotId"] = slot
        p = e["playerPoolEntry"]["player"]
        if status is not ...:
            if status is None: p.pop("injuryStatus", None)
            else: p["injuryStatus"] = status
        if proj is not None:
            for s in p["stats"]:
                if s["statSourceId"] == 1 and s["statSplitTypeId"] == 1 and s["scoringPeriodId"] == proj[0]:
                    s["appliedTotal"] = proj[1]
        return self
    def slots(self): return {e["playerId"]: e["lineupSlotId"] for e in self.mine()}
    def status(self, pid):
        return next(e for e in self.mine() if e["playerId"] == pid)["playerPoolEntry"]["player"].get("injuryStatus")
    def in_down(self, now):
        for a, b, k in self.down:
            if a <= now < b: return k
        return None

class World:
    def __init__(self, state_dir: Path, clock: Clock, byes=()):
        self.sd, self.clock, self.byes = state_dir, clock, byes
        self.leagues = {"1111": League(self, "1111", SWID_A), "2222": League(self, "2222", SWID_B)}
        self.sched_calls = 0
        self.sched_down = []
        self.relay = []        # every notice POSTed (text)
        self.unexpected = []
        self.news = {}
    def _stop(self):
        return (self.sd / "STOP").exists(), (self.sd / "STOP-CLAIMS").exists()
    def sched_payload(self):
        teams = []
        for t in list(range(1, 41)) + list(range(100, 1700)):
            g = {}
            for w in (16, 17, 18):
                k = kick(t, w, self.byes)
                if k is not None: g[str(w)] = [{"date": k, "scoringPeriodId": w}]
            teams.append({"id": t, "proGamesByScoringPeriod": g})
        return {"settings": {"proTeams": teams}}
    def lg_for(self, path):
        for lid, lg in self.leagues.items():
            if f"/leagues/{lid}" in path: return lg
        return None
    def espn(self, request):
        now = self.clock.ms
        u = request.url; cookie = request.headers.get("cookie", "")
        if u.host == "lm-api-writes.fantasy.espn.com":
            lg = self.lg_for(u.path); body = json.loads(request.content)
            lg.posts.append((now, body, *self._stop()))
            act = lg.write_script.pop(0) if lg.write_script else "ok"
            def apply():
                for it in body["items"]:
                    row = next(e for e in lg.mine() if e["playerId"] == it["playerId"])
                    row["lineupSlotId"] = it["toLineupSlotId"]
            if act == "refuse": return httpx.Response(409, json={"details": "REFUSED"})
            if act == "lost":
                apply(); raise httpx.ReadTimeout("lost answer", request=request)
            if act == "accepted-not-applied": return httpx.Response(200, json={"id": "t", "status": "EXECUTED"})
            apply()
            return httpx.Response(200, json={"id": "t", "status": "EXECUTED"})
        if u.path.endswith("/seasons/2026") and u.params.get_list("view") == ["proTeamSchedules_wl"]:
            self.sched_calls += 1
            for a, b in self.sched_down:
                if a <= now < b: return httpx.Response(503, text="down")
            return httpx.Response(200, json=self.sched_payload())
        lg = self.lg_for(u.path)
        if lg is None or lg.swid not in cookie: return httpx.Response(401, json={})
        k = lg.in_down(now)
        if k == "500": return httpx.Response(500, text="down")
        if k == "conn": raise httpx.ConnectError("down", request=request)
        views = u.params.get_list("view"); lg.reads += 1
        if views == ["mRoster"]:
            sp = int(u.params.get("scoringPeriodId"))
            r = copy.deepcopy(lg.roster)
            for t in r["teams"]:
                for e in t["roster"]["entries"]:
                    pt = e["playerPoolEntry"]["player"]["proTeamId"]
                    kk = kick(pt, sp, self.byes)
                    e["playerPoolEntry"]["lineupLocked"] = bool(kk is not None and kk <= now)
            return httpx.Response(200, json=r)
        if views == ["mTeam", "mSettings", "mStatus", "mMatchupScore"]:
            lg.apply_week()
            return httpx.Response(200, json=copy.deepcopy(lg.week))
        self.unexpected.append(str(u)); return httpx.Response(599)
    def news_h(self, request): return httpx.Response(200, json=load("news_empty.json"))
    def relay_h(self, request):
        self.relay.append((self.clock.ms, request.content.decode())); return httpx.Response(200)

def patch_ids(monkeypatch):
    import audible.autopilot.run as run_mod
    real = run_mod.load_all_leagues
    ids = {"espn_davis_drive": "1111", "espn_green_hope": "2222"}
    monkeypatch.setattr(run_mod, "load_all_leagues", lambda: {k: (c.model_copy(update={"league_id": ids[k]}) if k in ids else c) for k, c in real().items()})

def run_lineup_pass(world, leagues=("espn_davis_drive", "espn_green_hope"), apply=True, sleeps=None):
    from audible.autopilot.run import LineupOptions, run_lineup
    return run_lineup(LineupOptions(leagues=leagues, apply=apply, state_dir=world.sd, now=dt(world.clock.ms)),
                      transport=httpx.MockTransport(world.espn), news_transport=httpx.MockTransport(world.news_h),
                      notify_transport=httpx.MockTransport(world.relay_h), sleep=(lambda s: sleeps.append(s)) if sleeps is not None else (lambda s: None))
```

```python
import pytest, sys
sys.path.insert(0, "/tmp/rehearse"); sys.path.insert(0, "/work/tests/autopilot")
from autopilot_fakes import SWID_A, SWID_B, S2_A, S2_B
@pytest.fixture(autouse=True)
def cookies(monkeypatch):
    monkeypatch.setenv("ESPN_SWID", SWID_A); monkeypatch.setenv("ESPN_S2", S2_A)
    monkeypatch.setenv("ESPN_SWID_ESPN2", SWID_B); monkeypatch.setenv("ESPN_S2_ESPN2", S2_B)
    monkeypatch.setenv("AUDIBLE_NOTIFY_URL", "https://relay.invalid/audible")
```


## Appendix B: the driver's Sim and scenarios

### `sim.py`
```python
"""Sim: the lineup world + the service rig on one calendar, one clock, one state dir, with a model
that checks every pass. Never committed."""
from __future__ import annotations
import copy, json, sys
from pathlib import Path
import httpx
from h import *
import test_autopilot_waiver_service as T
from audible.adapters.espn import ProSchedule
from audible.autopilot import waiver_service as ws
from fastapi.testclient import TestClient

HOUR, DAY = 3_600_000, 86_400_000
DAVIS, GREEN = "espn_davis_drive", "espn_green_hope"
UNSTART = {"OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"}
START_SLOTS = {0, 2, 4, 6, 16, 17, 23}

def P(*a): print("OUT", *a, file=sys.__stdout__)

class Sim:
    def __init__(self, sd: Path, t0: int, *, apply=True, byes=(), svc_league=DAVIS):
        self.sd = sd; self.clock = Clock(t0)
        self.world = World(sd, self.clock, byes)
        self.rig = T.Rig(sd, apply=apply, clock=self.clock)       # the service, over FakeEspn
        self.apply = apply
        # one notice list for both processes (the lineup run's relay and the service's)
        self.notices = []
        inner = self.rig.notify.handler
        self.notify_down = []
        self.titles = []
        def both(request):
            self.titles.append((self.clock.ms, request.headers.get("x-title"), request.headers.get("x-priority")))
            for a, b in self.notify_down:
                if a <= self.clock.ms < b:
                    self.notices_failed.append((self.clock.ms, request.content.decode())); return httpx.Response(502)
            self.notices.append((self.clock.ms, request.content.decode()))
            return inner(request)
        self.notices_failed = []
        self.rig.service.notify_transport = httpx.MockTransport(both)
        self.world.relay_h = both
        self.e = self.rig.e
        self.byes = byes
        self._svc_setup()
        self.client = TestClient(ws.create_app(self.rig.service))
        self.viol = []          # model violations: (time, kind, text)
        self.lineup_log = []    # per lineup pass: (time, rc)
        self.svc_posts = []     # (time, stop, stopclaims, week, add, drop, card_state)
        self.sleeps = []
        self.lineup_rc = {}
        self.hooks = []
    # ---- service world ----
    def _svc_setup(self):
        e = self.e
        # week-16 projection rows next to the week-17 ones, so a week-16 card is possible
        for payload in (e.fa_payload, e.roster_payload):
            for p in payload.get("players", []) + [en["playerPoolEntry"] for t in payload.get("teams", []) for en in t["roster"]["entries"]]:
                pl = p["player"] if "player" in p else p
                for s in list(pl["stats"]):
                    if s["statSplitTypeId"] == 1 and s["scoringPeriodId"] == 17:
                        c = copy.deepcopy(s); c["scoringPeriodId"] = 16; pl["stats"].append(c)
        for p in e.pool:
            for s in list(p["player"]["stats"]):
                if s["statSplitTypeId"] == 1 and s["scoringPeriodId"] == 17:
                    c = copy.deepcopy(s); c["scoringPeriodId"] = 16; p["player"]["stats"].append(c)
        ids = set(range(1, 41)) | set(range(100, 1700))
        byes = self.byes
        def sched(config):
            e._use("get_pro_schedule")
            return ProSchedule(season=2026, kickoffs={t: {w: kick(t, w, byes) for w in (16, 17, 18) if kick(t, w, byes) is not None} for t in ids})
        e.get_pro_schedule = sched
        self.set_period(16, 16)
        self.set_process(ms(2026, 12, 27, 8, 0))
        orig = e.on_post
        def rec():
            w, a, d = e.posts[-1]
            card = self.rig.store.current(DAVIS, w)
            self.svc_posts.append((self.clock.ms, (self.sd/"STOP").exists(), (self.sd/"STOP-CLAIMS").exists(), w, a, d, card.state if card else None))
            if self._on_claim: self._on_claim()
        self._on_claim = None
        e.on_post = rec
        # claims: refuse (no claim created) / lost answer (created, then raise)
        self.claim_script = []
        real = e.post_waiver_claim
        def post(config, team_id, week, add_id, drop_id):
            act = self.claim_script.pop(0) if self.claim_script else "ok"
            if act == "refuse":
                e._use("post_waiver_claim"); e.posts.append((week, add_id, drop_id))
                rec(); return httpx.Response(409, json={"details": "PLAYER_NOT_AVAILABLE"})
            if act == "lost":
                e.claim_mode = "raise"
                try: return real(config, team_id, week, add_id, drop_id)
                finally: e.claim_mode = "ok"
            if act == "down":
                raise httpx.ConnectError("down")
            return real(config, team_id, week, add_id, drop_id)
        e.post_waiver_claim = post
        # ESPN outage for the service world
        self.svc_down = []
        for name in ("get_league_week", "get_roster", "get_all_rosters", "get_free_agents", "get_player_pool", "get_transactions"):
            orig_m = getattr(e, name)
            def wrap(*a, _o=orig_m, **k):
                for x, y in self.svc_down:
                    if x <= self.clock.ms < y: raise httpx.ConnectError("espn down")
                return _o(*a, **k)
            setattr(e, name, wrap)
    def set_period(self, sp, mp=None, mmap=None):
        wk = self.e.week_payload
        wk["status"]["latestScoringPeriod"] = sp
        wk["status"]["currentMatchupPeriod"] = mp if mp is not None else min(sp, 17)
        if mmap: wk["settings"]["scheduleSettings"]["matchupPeriods"] = {str(k): v for k, v in mmap.items()}
    def set_process(self, m):
        for p in self.e.fa_payload["players"]:
            if "waiverProcessDate" in p: p["waiverProcessDate"] = m
    def process_ms(self, m): self.set_process(m)
    # ---- time ----
    def at(self, t, fn): self.hooks.append((t, fn))
    def lineup(self, leagues=(DAVIS, GREEN)):
        before = {lid: len(l.posts) for lid, l in self.world.leagues.items()}
        n0 = len(self.notices)
        rc = self.world_run(leagues)
        self.lineup_rc[self.clock.ms] = rc
        self.check_lineup(before, n0)
        return rc
    def world_run(self, leagues):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = run_lineup_pass(self.world, leagues, apply=self.apply, sleeps=self.sleeps)
        self.last_console = buf.getvalue()
        return rc
    def svc_pass(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            self.rig.pass_()
        self.last_svc_console = buf.getvalue()
        self.check_service()
    def drain(self):
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            self.rig.drain()
        self.last_svc_console = buf.getvalue()
        self.check_service()
    def run(self, until, lineup_every=15, svc_every=60, svc_phase=7, lineup=True, svc=True):
        """Advance the clock to *until*, running both processes on their own schedules and the hooks."""
        t = self.clock.ms
        step = 60_000
        while t < until:
            t += step; self.clock.ms = t
            due = [h for h in self.hooks if h[0] <= t]
            self.hooks = [h for h in self.hooks if h[0] > t]
            for _, fn in sorted(due, key=lambda x: x[0]): fn()
            minute = (t // 60_000) % 60
            if lineup and minute % lineup_every == 0: self.lineup()
            if svc and minute == svc_phase and ((t // HOUR) % (svc_every // 60) == 0): self.svc_pass()
    # ---- the model ----
    def V(self, kind, text): self.viol.append((self.clock.ms, kind, text))
    def check_lineup(self, before, n0):
        now = self.clock.ms
        for lid, lg in self.world.leagues.items():
            new = lg.posts[before[lid]:]
            for (t, body, stop, stopc) in new:
                if stop: self.V("WRITE-WHILE-STOP", f"{lid} POST at {hhmm(t)} with STOP present")
                if body["scoringPeriodId"] > 17: self.V("WRITE-WEEK>17", f"{lid} scoringPeriodId {body['scoringPeriodId']}")
                if body["scoringPeriodId"] != lg.sp: self.V("WRITE-WRONG-WEEK", f"{lid} {body['scoringPeriodId']} vs sp {lg.sp}")
                if lg.tier not in ("NONE", "WINNERS_BRACKET"): self.V("WRITE-NONWRITABLE-TIER", f"{lid} tier {lg.tier}")
                for it in body["items"]:
                    pt = next(e for e in lg.mine() if e["playerId"] == it["playerId"])["playerPoolEntry"]["player"]["proTeamId"]
                    k = kick(pt, body["scoringPeriodId"], self.byes)
                    if k is not None and k <= t: self.V("WRITE-LOCKED-PLAYER", f"{lid} moved {it['playerId']} after his kickoff")
            # guard oracle (independent of the code): a pass that ran with a kickoff in the next 3h and writable
            if self.world.sched_calls == 0: continue
            sp = lg.sp
            if sp > 17 or lg.tier not in ("NONE", "WINNERS_BRACKET"): continue
            if (self.sd / "STOP").exists(): continue
            ks = [kick(t, sp, self.byes) for t in range(1, 41)]
            if not any(k is not None and now < k <= now + 3 * HOUR for k in ks): continue
            if lg.in_down(now): continue
            unstart = []
            slots = lg.slots()
            for e in lg.mine():
                pid = e["playerId"]; pl = e["playerPoolEntry"]["player"]
                if slots[pid] not in START_SLOTS: continue
                k = kick(pl["proTeamId"], sp, self.byes)
                locked = k is not None and k <= now + 2 * 60_000
                if locked: continue
                if pl.get("injuryStatus") in UNSTART or k is None:
                    # a healthy unlocked bench player eligible for his slot?
                    for b in lg.mine():
                        bp = b["playerPoolEntry"]["player"]
                        bk = kick(bp["proTeamId"], sp, self.byes)
                        if slots[b["playerId"]] == 20 and bp.get("injuryStatus") not in UNSTART and bk is not None and bk > now + 2 * 60_000 \
                           and slots[pid] in bp["eligibleSlots"] and any(s["appliedTotal"] > 0 for s in bp["stats"] if s["statSourceId"] == 1 and s["scoringPeriodId"] == sp):
                            unstart.append((pid, b["playerId"])); break
            if unstart: self.V("MISSED-GUARD", f"{lid} at {hhmm(now)}: unstartable unlocked starters left in with a healthy bench player: {unstart}")
    def check_service(self):
        st = self.rig.store
        for key in (DAVIS,):
            for wk in (16, 17, 18):
                recs = st.records(key, wk)
                live = [r for r in recs if r.state in ("posting", "open")]
                if len(live) > 1: self.V("TWO-LIVE-CARDS", f"{key} w{wk}: {[r.ref for r in live]}")
        for (t, stop, stopc, w, a, d, state) in self.svc_posts:
            pass
    def final_checks(self):
        # every service POST: card was approved/filing at that moment, no STOP, within cutoff
        seen = set()
        for rec in (r for k in (DAVIS,) for wk in (16, 17) for r in self.rig.store.records(k, wk)):
            pass
        for p in self.svc_posts:
            t, stop, stopc, w, a, d, state = p
            if stop or stopc: self.V("CLAIM-WHILE-STOP", f"claim add {a} week {w} at {hhmm(t)} STOP={stop} STOP-CLAIMS={stopc}")
            if state not in ("approved", "filing"): self.V("CLAIM-WITHOUT-APPROVAL", f"claim add {a} week {w} at {hhmm(t)} card state {state}")
    # ---- helpers for scenarios ----
    def card(self, wk, league=DAVIS):
        return self.rig.store.current(league, wk)
    def tap(self, ref, value, kind="button", selected=None):
        r = self.client.post("/answer", json={"ref": ref, "value": value, "kind": kind, "selected": selected, "user": "eric"})
        return r.json()["text"] if r.status_code == 200 else f"HTTP {r.status_code} {r.text[:80]}"
    def approve(self, wk, league=DAVIS):
        rec = self.card(wk, league)
        return self.tap(rec.ref, "approve", selected=str(rec.drop_id))
    def deny(self, wk, league=DAVIS):
        rec = self.card(wk, league); return self.tap(rec.ref, "deny", selected=str(rec.drop_id))
    def notices_since(self, t0): return [(t, x.splitlines()[0]) for t, x in self.notices if t >= t0]
    def lineup_posts(self):
        return {lid: [(hhmm(t), [(i["playerId"], i["fromLineupSlotId"], i["toLineupSlotId"]) for i in b["items"]], b["scoringPeriodId"]) for t, b, *_ in l.posts] for lid, l in self.world.leagues.items()}
    def claims(self): return [(t.id, [(i.type, i.player_id) for i in t.items]) for t in self.e.created]
    def log(self, kind):
        out = []
        for p in sorted((self.sd / "log").glob("*.jsonl")):
            for line in p.read_text().splitlines():
                r = json.loads(line)
                if r.get("kind") == kind: out.append(r)
        return out

# ---- ESPN processing of waivers: who wins -----------------------------------------------------
from audible.adapters.espn import Transaction, TransactionItem
def _next_process(now):
    from datetime import timedelta
    d = dt(now).replace(hour=8, minute=0, second=0, microsecond=0)
    if int(d.timestamp() * 1000) <= now: d += timedelta(days=1)
    while d.weekday() == 1:   # Tuesday: no process
        d += timedelta(days=1)
    return int(d.timestamp() * 1000)
Sim.next_process = staticmethod(_next_process)

def process_claims(self, outcome, *, at=None, other_wins=(), keep_pending_rows=False):
    """ESPN runs the filed claims, in order, at *at* (default now). outcome: claim id -> 'win'|'lost:<team>'
    (a team ahead of Eric took the add first). Executes roster changes in the service world and writes PROCESS rows.
    Returns the model: {claim_id: (status, holder_team)}. A player taken by a team ahead is removed from the pool."""
    e = self.e; at = at or self.clock.ms
    model = {}; dropped = set(); got = set()
    for t in list(e.created):
        if t.status != "PENDING" or t.id.startswith("process"): continue
        add = next(i.player_id for i in t.items if i.type == "ADD"); drop = next(i.player_id for i in t.items if i.type == "DROP")
        res = outcome.get(t.id, "win")
        if res == "win" and not any(p["id"] == add for p in e.fa_payload["players"]): res = "lost:2"   # the add left the pool before ESPN ran the claim
        if res.startswith("lost:"):
            team = int(res.split(":")[1])
            row = e.add_process_row(t.id, "FAILED_PLAYERALREADYADDED", process_ms=at)
            model[t.id] = ("FAILED_PLAYERALREADYADDED", team)
            e.remove_fa(add)
            e.process_rows.append(Transaction(f"other-{add}", team, "WAIVER", "EXECUTED", "EXECUTE", None, at - 1000, at,
                                              (TransactionItem(add, "ADD", -1, team),)))
        elif drop in dropped:
            e.add_process_row(t.id, "FAILED_PLAYERALREADYDROPPED", process_ms=at); model[t.id] = ("FAILED_PLAYERALREADYDROPPED", None)
        elif got:
            # ESPN: one winning claim per drop here; a second add with the same drop fails
            e.add_process_row(t.id, "FAILED_PLAYERALREADYDROPPED", process_ms=at); model[t.id] = ("FAILED_PLAYERALREADYDROPPED", None)
        else:
            e.add_process_row(t.id, "EXECUTED", process_ms=at); model[t.id] = ("EXECUTED", T.ME)
            dropped.add(drop); got.add(add)
            # roster change: the drop leaves, the add arrives on the bench; the add leaves the pool
            e.remove_roster(drop)
            fa = next(p for p in e.fa_payload["players"] if p["id"] == add)
            ent = copy.deepcopy(e._mine()[0]); ent["playerId"] = add
            ent["lineupSlotId"] = 20
            pe = ent["playerPoolEntry"]; pe["id"] = add; pe["player"] = copy.deepcopy(fa["player"]); pe["player"]["eligibleSlots"] = [2, 23, 20, 21]
            e._mine().append(ent); e.remove_fa(add)
    return model
Sim.process_claims = process_claims

def to_card17(tmp_path, monkeypatch, *, apply=True, t0=ms(2026,12,29,9,0), **kw):
    """A Sim at Tue 12-29 with the week rolled to 17 and the week-17 card open."""
    patch_ids(monkeypatch)
    s = Sim(tmp_path, t0, apply=apply, **kw)
    s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    for lg in s.world.leagues.values(): lg.sp = 17; lg.mp = 17; lg.tier = "WINNERS_BRACKET"
    s.run(ms(2026,12,29,12,30), lineup=False)
    assert s.card(17) is not None and s.card(17).state == "open", s.card(17)
    return s
def stopfile(s, name="STOP", text=None):
    (s.sd / name).write_text((text or f"{iso(s.clock.ms)} test-writer manual {name}") + "\n")
def iso(m): return dt(m).strftime("%Y-%m-%dT%H:%M:%SZ")
def unstop(s, name="STOP"): (s.sd / name).unlink(missing_ok=True)

def week17_lineups(s):
    for lg in s.world.leagues.values(): lg.sp = 17; lg.mp = 17; lg.tier = "WINNERS_BRACKET"
    s.set_period(17, 17); s.set_process(ms(2027,1,1,8,0))
    return s
```


### `test_s1.py` (S1: a quiet week)
```python
"""Scenario 1: a quiet week in which everything works (Sat 12-26 .. Tue 01-05)."""
import sys
from sim import *
def test_quiet(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,26,12,0))
    W = s.world.leagues
    # Eric acts: week-16 card approved Sat 14:00Z
    P("w16 card (week 16 began Thu 12-24: none expected):", s.card(16))
    # injuries in lineups (both leagues): Sunday morning RB One OUT; Thursday week 17 WR One OUT after the roll
    for lg in W.values():
        s.at(ms(2026,12,27,13,0), lambda lg=lg: lg.edit(201, status="OUT"))
    # ESPN processes week-16 claims Sun 08:00Z: first claim wins
    def proc16():
        m = s.process_claims({}); P("w16 processed at", hhmm(s.clock.ms), m)
        s.set_process(Sim.next_process(s.clock.ms))
    s.at(ms(2026,12,27,8,0), lambda: s.set_process(Sim.next_process(s.clock.ms)))
    s.run(ms(2026,12,28,23,0))
    # the week rolls Tue 12-29 10:00Z
    def roll17():
        s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
        for lg in W.values(): lg.sp = 17; lg.mp = 17; lg.tier = "WINNERS_BRACKET"
        P("rolled to 17 at", hhmm(s.clock.ms))
    s.at(ms(2026,12,29,10,0), roll17)
    s.run(ms(2026,12,29,20,0))
    P("card log", [(r["time"][5:16], r["event"], r.get("reason"), r.get("drop")) for r in s.log("waiver-card")][-8:]); P("svc console", s.last_svc_console[-300:])
    c = s.card(17); P("w17 card:", c and (c.state, c.snapshot and [(k.name, k.gain) for k in c.snapshot.links], c.snapshot and c.snapshot.drop_name))
    P("approve w17:", s.approve(17)); s.drain(); P("w17 card:", s.card(17).state, "|", s.card(17).status_text)
    s.at(ms(2026,12,30,8,0), lambda: P("w17 processed", s.process_claims({"claim-2": "lost:3"})))
    s.run(ms(2026,12,31,12,0))
    # Thursday: Eric's WR One (301) goes OUT before the Thursday night game of team...: pro team 301 -> slot 1 (Sat). Use RB 202 (team 202 -> slot 2 Sun)
    for lg in W.values(): lg.edit(202, status="OUT")
    s.run(ms(2027,1,3,23,0))
    s.run(ms(2027,1,6,12,0))
    P("lineup posts", s.lineup_posts())
    P("claims at ESPN", s.claims())
    P("outcome log", [(r["claim_id"], r["status"], r["source"], r["ours"]) for r in s.log("waiver-outcome")])
    P("notices", [(hhmm(t), x) for t, x in s.notices_since(0)])
    s.final_checks(); P("viol", s.viol)
    P("final cards", [(r.ref, r.state) for w in (16, 17) for r in s.rig.store.records(DAVIS, w)])
```

### `test_s2.py` (S2: STOP and STOP-CLAIMS)
```python
"""Scenario 2: STOP, STOP-CLAIMS and their removal at each point where the code reads them."""
import sys
from sim import *
def card_line(s, wk=17):
    c = s.card(wk); return c and (c.state, c.status_text)
def last_notice_lines(s, n=3, t0=0): return [x.splitlines()[0][-110:] for t, x in s.notices if t >= t0][-n:]

# 2.1 lineup: STOP present at the start of a pass; removed later
def test_lineup_stop_present_then_removed(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,31,20,0)); week17_lineups(s)
    for lg in s.world.leagues.values(): lg.edit(201, status="OUT")
    stopfile(s)
    s.run(ms(2026,12,31,23,0), svc=False)
    P("2.1 STOP present: posts", {k: len(l.posts) for k, l in s.world.leagues.items()}, "notices", last_notice_lines(s, 4))
    P("2.1 log mode", sorted({r["mode"] for p in (s.sd/"log").glob("*.jsonl") for r in map(json.loads, p.read_text().splitlines()) if "mode" in r}))
    unstop(s)
    s.run(ms(2026,12,31,23,30), svc=False)
    P("2.1 STOP removed: posts", {k: len(l.posts) for k, l in s.world.leagues.items()}, "notices", last_notice_lines(s, 4), "viol", s.viol)

# 2.2 lineup: STOP appears between league 1's POST and league 2's (F1 fix) -- and STOP appearing then the pass's read-back
def test_lineup_stop_mid_pass(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,31,20,0)); week17_lineups(s)
    for lg in s.world.leagues.values(): lg.edit(201, status="OUT")
    first = s.world.leagues["1111"]
    orig = first.write_script
    class Once(list):
        pass
    # drop STOP when league 1's POST arrives (the world checks stop at POST time: league 1 sees none)
    real = s.world.espn
    def espn(request):
        if request.url.host.startswith("lm-api-writes") and "/leagues/1111/" in request.url.path:
            r = real(request); stopfile(s); return r
        return real(request)
    s.world.espn = espn
    s.run(ms(2026,12,31,22,25), svc=False)
    P("2.2 posts", {k: len(l.posts) for k, l in s.world.leagues.items()}, "stop", (s.sd/"STOP").exists(), "notices", last_notice_lines(s, 5))
    P("2.2 viol", s.viol)

# 2.3 service: STOP present when the card would be posted, removed before cutoff
def test_service_stop_at_card_time(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,29,9,0))
    s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    stopfile(s)
    s.run(ms(2026,12,29,14,0), lineup=False)
    P("2.3 card with STOP:", card_line(s), "| console:", s.last_svc_console.strip()[-80:])
    unstop(s)
    s.run(ms(2026,12,29,16,0), lineup=False)
    P("2.3 card after removal:", card_line(s))

# 2.4 service: STOP present across the cutoff; removed after the cutoff
def test_service_stop_across_cutoff(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    stopfile(s)
    s.run(ms(2026,12,30,7,0), lineup=False)
    P("2.4 card during STOP past cutoff:", card_line(s), "relay edits:", [e.get("text") for e in s.rig.relay.edits])
    P("2.4 tap past cutoff under STOP:", s.approve(17), card_line(s))
    unstop(s)
    s.run(ms(2026,12,30,9,0), lineup=False)
    P("2.4 after removal:", card_line(s), "cards:", [(r.ref[-8:], r.state) for r in s.rig.store.records(DAVIS, 17)], "relay edits:", [e.get("text") for e in s.rig.relay.edits])

# 2.5 service: STOP between Approve and filing; STOP-CLAIMS between Approve and filing; removed after
def test_service_stop_between_approve_and_filing(tmp_path, monkeypatch):
    for name in ("STOP", "STOP-CLAIMS"):
        s = to_card17(tmp_path / name, monkeypatch)
        P(f"2.5[{name}] approve:", s.approve(17))
        stopfile(s, name)
        s.drain()
        P(f"2.5[{name}] card:", card_line(s), "posts", s.e.posts, "notices", last_notice_lines(s, 2))
        unstop(s, name)
        s.run(ms(2026,12,29,16,0), lineup=False)
        P(f"2.5[{name}] after removal + passes:", card_line(s), "cards", len(s.rig.store.records(DAVIS, 17)), "posts", s.e.posts, "relay posts", len(s.rig.relay.posts))

# 2.6 service: STOP / STOP-CLAIMS appears after the first claim POST (F1 fix); what the card, notice, log and outcome say
def test_service_stop_between_claims(tmp_path, monkeypatch):
    for name in ("STOP", "STOP-CLAIMS"):
        s = to_card17(tmp_path / name, monkeypatch)
        s._on_claim = lambda name=name, s=s: stopfile(s, name) if len(s.e.posts) == 1 else None
        s.approve(17); s.drain()
        P(f"2.6[{name}] card:", card_line(s), "posts", s.e.posts, "claims", s.claims())
        P(f"2.6[{name}] notices", last_notice_lines(s, 3), "filed_ids", s.card(17).filed_ids)
        unstop(s, name)
        s.set_process(ms(2026,12,30,8,0)); s.at(ms(2026,12,30,8,0), lambda s=s: s.process_claims({}))
        s.run(ms(2026,12,30,18,0), lineup=False)
        P(f"2.6[{name}] outcome log", [(r["claim_id"], r["status"]) for r in s.log("waiver-outcome")], "book", [(r.add, r.state, r.id) for r in s.rig.book().records])
```

### `test_s3.py` (S3: lineup faults)
```python
"""Scenario 3: each fault alone."""
import sys
from sim import *
def card_line(s, wk=17):
    c = s.card(wk); return c and (c.state, c.status_text, c.filed_ids)
def nl(s, n=4, t0=0): return [x.splitlines()[0][-120:] for t, x in s.notices if t >= t0][-n:]

def sun_out(tmp_path, monkeypatch, t0=ms(2026,12,31,20,0)):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, t0); week17_lineups(s)
    for lg in s.world.leagues.values(): lg.edit(201, status="OUT")     # RB One (pro team 3, Monday-night game); bench RB Three plays Thursday night
    return s

# 3.1 ESPN down for one lineup pass (the first in the window), then up
def test_lineup_down_one_pass(tmp_path, monkeypatch):
    s = sun_out(tmp_path, monkeypatch)
    for lg in s.world.leagues.values(): lg.down = [(ms(2026,12,31,22,15), ms(2026,12,31,22,29), "500")]
    s.run(ms(2026,12,31,22,45), svc=False)
    P("3.1 posts", s.lineup_posts(), "notices", nl(s), "viol", s.viol)

# 3.2 ESPN down 6 hours across the schedule cache TTL and the first kickoffs; then again later the same ISO week
def test_lineup_down_six_hours(tmp_path, monkeypatch):
    s = sun_out(tmp_path, monkeypatch)
    for lg in s.world.leagues.values(): lg.down = [(ms(2026,12,31,22,0), ms(2027,1,1,4,0), "500")]
    s.sched_down = None
    s.world.sched_down = [(ms(2026,12,31,22,0), ms(2027,1,1,4,0))]
    s.run(ms(2027,1,1,5,0), svc=False)
    P("3.2 posts", {k: [(a, b) for a, b, c in v] for k, v in s.lineup_posts().items()}, "notices", nl(s, 6), "viol", s.viol)
    # second outage the same ISO week (Mon 12-28 .. Sun 01-03 is iso 53): is the second one noticed?
    for lg in s.world.leagues.values(): lg.down = [(ms(2027,1,2,18,45), ms(2027,1,2,18,59), "500")]
    n0 = len(s.notices)
    s.run(ms(2027,1,2,19,30), svc=False)
    P("3.2 2nd outage Mon: new notices", len(s.notices) - n0)
    for lg in s.world.leagues.values(): lg.down = [(ms(2027,1,2,20,0), ms(2027,1,2,20,14), "500")]
    n0 = len(s.notices); s.run(ms(2027,1,2,21,0), svc=False)
    P("3.2 3rd outage same week: new notices", len(s.notices) - n0)

# 3.3 a refused write in league 1; league 2 has the same Out starter
def test_lineup_refused_write(tmp_path, monkeypatch):
    s = sun_out(tmp_path, monkeypatch)
    s.world.leagues["1111"].write_script = ["refuse"]
    s.run(ms(2026,12,31,23,30), svc=False)
    P("3.3 posts", {k: len(v.posts) for k, v in s.world.leagues.items()}, "slots 201 in L2:", s.world.leagues["2222"].slots()[201], "notices", nl(s, 6), "viol", s.viol)
    P("3.3 STOP:", (s.sd/"STOP").read_text().splitlines()[:3])

# 3.4 a write accepted whose answer is lost
def test_lineup_lost_answer(tmp_path, monkeypatch):
    s = sun_out(tmp_path, monkeypatch)
    s.world.leagues["1111"].write_script = ["lost"]
    s.run(ms(2026,12,31,22,45), svc=False)
    P("3.4 posts", {k: len(v.posts) for k, v in s.world.leagues.items()}, "slot 201 L1:", s.world.leagues["1111"].slots()[201], "L2:", s.world.leagues["2222"].slots()[201], "notices", nl(s, 6), "viol", s.viol)
    P("3.4 STOP:", (s.sd/"STOP").read_text().splitlines()[:3])
    unstop(s); s.run(ms(2026,12,31,23,30), svc=False)
    P("3.4 after removal posts", {k: len(v.posts) for k, v in s.world.leagues.items()}, "slot 201 L2:", s.world.leagues["2222"].slots()[201], "notices", nl(s, 3), "viol", s.viol)

# 3.5 a write answered 200 but not applied
def test_lineup_not_applied(tmp_path, monkeypatch):
    s = sun_out(tmp_path, monkeypatch)
    s.world.leagues["1111"].write_script = ["accepted-not-applied"]
    s.run(ms(2026,12,31,22,45), svc=False)
    P("3.5 sleeps", s.sleeps[:6], "notices", nl(s, 3), "STOP:", (s.sd/"STOP").read_text().splitlines()[0])

# 3.6 the relay refuses (502) the lineup notice once
def test_lineup_notice_lost_to_relay(tmp_path, monkeypatch):
    s = sun_out(tmp_path, monkeypatch)
    s.notify_down = [(ms(2026,12,31,22,15), ms(2026,12,31,22,25))]
    s.run(ms(2026,12,31,23,30), svc=False)
    P("3.6 posts", {k: len(v.posts) for k, v in s.world.leagues.items()}, "notices delivered", nl(s, 5), "failed", len(s.notices_failed))
```

### `test_s3b.py` (S3 (service side): claim faults, restart, answers, relay, ESPN down)
```python
"""Scenario 3 (service side): refused claim, lost claim answer, restart, double/late/never answers, relay refusals, ESPN down."""
import sys
from sim import *
def card_line(s, wk=17):
    c = s.card(wk); return c and (c.state, c.status_text, c.filed_ids)
def nl(s, n=4, t0=0): return [x.splitlines()[0][-110:] for t, x in s.notices if t >= t0][-n:]
def outcomes(s): return [(r["claim_id"], r["status"], r["source"]) for r in s.log("waiver-outcome")]

# 3.7 the second claim is refused after the first was filed; the first is live at ESPN
def test_second_claim_refused(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    s.claim_script = ["ok", "refuse"]
    s.approve(17); s.drain()
    P("3.7 card:", card_line(s), "claims at ESPN:", s.claims(), "STOP-CLAIMS:", (s.sd/"STOP-CLAIMS").exists(), "book", [(r.add, r.state, r.id) for r in s.rig.book().records])
    s.at(ms(2026,12,30,8,0), lambda: P("3.7 processed", s.process_claims({})))
    s.run(ms(2026,12,30,20,0), lineup=False)
    P("3.7 outcome log:", outcomes(s), "| notices", nl(s, 3))

# 3.8 the first claim's answer is lost (claim exists at ESPN)
def test_first_claim_lost_answer(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    s.claim_script = ["lost"]
    s.approve(17); s.drain()
    P("3.8 card:", card_line(s), "claims at ESPN:", s.claims(), "STOP-CLAIMS:", (s.sd/"STOP-CLAIMS").exists(), "book", [(r.add, r.state, r.id) for r in s.rig.book().records])
    s.at(ms(2026,12,30,8,0), lambda: P("3.8 processed", s.process_claims({})))
    s.run(ms(2026,12,30,20,0), lineup=False)
    P("3.8 outcome log:", outcomes(s), "| card after:", card_line(s), "| new cards week 17:", len(s.rig.store.records(DAVIS, 17)))

# 3.9 restart in the middle of filing: process dies after claim 1 is filed, before claim 2
class Died(BaseException): ...
def test_restart_mid_filing(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    ref = s.card(17).ref
    s._on_claim = lambda: (_ for _ in ()).throw(Died()) if len(s.e.posts) == 2 else None   # dies as claim 2's POST arrives (after ESPN holds it)
    s.approve(17)
    try: s.drain()
    except Died: P("3.9 died during claim 2's POST")
    P("3.9 before restart: card", card_line(s), "book", [(r.add, r.state, r.id) for r in s.rig.book().records], "claims", s.claims())
    # new process, same volume and the same ESPN account
    s2 = T.Rig(s.sd, apply=True, clock=s.clock)
    s2.e.created = list(s.e.created); s2.e.posts = list(s.e.posts); s2.e.next_id = s.e.next_id
    n = s2.service.requeue_unfinished(); s2.service.drain_filing()
    c = s2.store.get(ref)
    P("3.9 after restart: requeued", n, "card", (c.state, c.status_text, c.filed_ids), "POSTs total", s2.e.posts, "STOP-CLAIMS", (s.sd/"STOP-CLAIMS").exists())

# 3.9b restart after claim 1 was filed and recorded, claim 2 not started
def test_restart_between_claims(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    ref = s.card(17).ref
    s._on_claim = None
    real_update = s.rig.service.store.update
    state = {"n": 0}
    def update(r, **k):
        out = real_update(r, **k)
        if "filed_ids" in k and len(k["filed_ids"]) == 1: raise Died()
        return out
    s.rig.service.store.update = update
    s.approve(17)
    try: s.drain()
    except Died: P("3.9b died after claim 1 recorded")
    s2 = T.Rig(s.sd, apply=True, clock=s.clock)
    s2.e.created = list(s.e.created); s2.e.posts = list(s.e.posts); s2.e.next_id = s.e.next_id
    s2.service.requeue_unfinished(); s2.service.drain_filing()
    c = s2.store.get(ref)
    P("3.9b after restart: card", (c.state, c.status_text, c.filed_ids), "POSTs total", s2.e.posts)

# 3.10 answered twice / approve then deny / deny then approve
def test_answered_twice(tmp_path, monkeypatch):
    s = to_card17(tmp_path / "a", monkeypatch)
    ref = s.card(17).ref; d = str(s.card(17).drop_id)
    r1 = s.tap(ref, "approve", selected=d); r2 = s.tap(ref, "approve", selected=d); s.drain(); r3 = s.tap(ref, "approve", selected=d); r4 = s.tap(ref, "deny", selected=d)
    P("3.10a approve x2, drain, approve, deny:", [r1, r2, r3, r4], card_line(s), "POSTs", s.e.posts)
    s = to_card17(tmp_path / "b", monkeypatch)
    ref = s.card(17).ref; d = str(s.card(17).drop_id)
    r1 = s.tap(ref, "approve", selected=d); r2 = s.tap(ref, "deny", selected=d); s.drain()
    P("3.10b approve then deny before filing:", [r1, r2], card_line(s), "POSTs", s.e.posts)
    s = to_card17(tmp_path / "c", monkeypatch)
    ref = s.card(17).ref; d = str(s.card(17).drop_id)
    r1 = s.tap(ref, "deny", selected=d); r2 = s.tap(ref, "approve", selected=d); s.drain()
    P("3.10c deny then approve:", [r1, r2], card_line(s), "POSTs", s.e.posts)

# 3.11 after the deadline; never answered
def test_late_and_never(tmp_path, monkeypatch):
    s = to_card17(tmp_path / "a", monkeypatch)
    cut = s.card(17).snapshot.cutoff_ms
    s.run(cut + 60_000, lineup=False)
    P("3.11a after cutoff w/o answer, pass-expire:", card_line(s), "relay edits", [(e.get("text")) for e in s.rig.relay.edits][-1:], "notices", nl(s, 2))
    P("3.11a tap later:", s.approve(17), "POSTs", s.e.posts)
    s = to_card17(tmp_path / "b", monkeypatch)
    cut = s.card(17).snapshot.cutoff_ms
    s.clock.ms = cut + 60_000
    P("3.11b tap at cutoff+1min before any pass:", s.approve(17), card_line(s), "POSTs", s.e.posts, "relay edits", len(s.rig.relay.edits))

# 3.12 the relay refuses the card; relay down for the whole card window
def test_relay_refuses(tmp_path, monkeypatch):
    import httpx
    patch_ids(monkeypatch)
    s = Sim(tmp_path / "a", ms(2026,12,29,9,0)); s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    s.rig.relay.post_script = [httpx.Response(400, json={"error": "bad card"})]
    s.run(ms(2026,12,29,15,0), lineup=False)
    P("3.12a relay 400:", card_line(s), "relay posts", len(s.rig.relay.posts), "notices", nl(s, 2), "records", len(s.rig.store.records(DAVIS, 17)))
    s = Sim(tmp_path / "b", ms(2026,12,29,9,0)); s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    s.rig.relay.post_script = [httpx.Response(502)] * 40
    s.run(ms(2026,12,30,9,0), lineup=False)
    P("3.12b relay 502 for the whole window:", card_line(s), "relay post attempts", len(s.rig.relay.posts), "notices", nl(s, 3))
    s = Sim(tmp_path / "c", ms(2026,12,29,9,0)); s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    s.rig.relay.edit_script = [httpx.Response(502)] * 5
    s.run(ms(2026,12,29,12,30), lineup=False)
    c0 = card_line(s); s.run(ms(2026,12,30,9,0), lineup=False)
    P("3.12c relay edit 502 at expiry:", c0, "->", card_line(s), "edit attempts", len(s.rig.relay.edits))

# 3.13 ESPN down for the service: one pass at card time; six hours across the cutoff
def test_service_espn_down(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path / "a", ms(2026,12,29,9,0)); s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    s.svc_down = [(ms(2026,12,29,10,0), ms(2026,12,29,10,30))]
    s.run(ms(2026,12,29,12,30), lineup=False)
    P("3.13a one pass down:", card_line(s), "notices", nl(s, 2))
    s = to_card17(tmp_path / "b", monkeypatch)
    cut = s.card(17).snapshot.cutoff_ms
    s.svc_down = [(cut - 3*HOUR, cut + 3*HOUR)]
    s.run(cut + 4*HOUR, lineup=False)
    P("3.13b down cutoff-3h..+3h:", card_line(s), "notices", nl(s, 3), "reminder?", [x for t, x in s.notices if "waiting" in x])
    s = to_card17(tmp_path / "c", monkeypatch)
    s.approve(17); s.svc_down = [(s.clock.ms, s.clock.ms + HOUR)]; s.drain()
    P("3.13c approve then ESPN down during filing:", card_line(s), "POSTs", s.e.posts, "notices", nl(s, 2))
    s.run(s.clock.ms + 3*HOUR, lineup=False)
    P("3.13c later:", card_line(s), "cards", len(s.rig.store.records(DAVIS, 17)))
```

### `test_s4.py` (S4: between card and filing, chain of three)
```python
"""Scenario 4: injuries/news between card and filing, a player dropped by another team, a chain of three."""
import sys
from sim import *
def card_line(s, wk=17):
    c = s.card(wk); return c and (c.state, c.status_text, c.filed_ids)
def nl(s, n=4, t0=0): return [x.splitlines()[0][-110:] for t, x in s.notices if t >= t0][-n:]
def outcomes(s): return [(r["claim_id"], r["status"], r["source"], r["holder_team"], r["ours"]) for r in s.log("waiver-outcome")]
def links(s, wk=17):
    c = s.card(wk); return c and c.snapshot and ([(k.name, k.gain) for k in c.snapshot.links], c.snapshot.drop_name)

def make_trendy(s):
    e = s.e
    e.add_fa(9106, "Cam Chain", 12.5); e.add_fa(9107, "Dan Chain", 12.2)
    for p in e.fa_payload["players"]:
        if p["id"] in (9101, 9102, 9106, 9107): p["player"]["ownership"]["percentChange"] = 10.0
        p["waiverProcessDate"] = ms(2026,12,30,8,0)

def test_chain_of_three(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,29,9,0)); make_trendy(s)
    s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
    for lg in s.world.leagues.values(): lg.sp = 17; lg.mp = 17; lg.tier = "WINNERS_BRACKET"
    s.run(ms(2026,12,29,12,30), lineup=False)
    P("4.1 card", links(s), s.card(17).snapshot.cutoff_ms, "body:", s.rig.relay.posts[-1]["body"].replace("\n", " / ")[:420])
    s.approve(17); s.drain(); P("4.1 filed:", card_line(s))
    # ESPN: team 2 (ahead) takes Adam, team 3 (ahead) takes Bob; Eric's third claim lands
    s.at(ms(2026,12,30,8,0), lambda: P("4.1 processed", s.process_claims({"claim-1": "lost:2", "claim-2": "lost:3"})))
    s.run(ms(2026,12,30,18,0), lineup=False)
    P("4.1 outcome log", outcomes(s)); P("4.1 roster now has", sorted(x.player_id for x in s.e.get_roster(None.__class__ and s.rig.service._leagues[DAVIS].config, 1, 17)) if False else sorted(en["playerId"] for en in s.e._mine()))
    P("4.1 notices", nl(s, 3))

def test_between_card_and_filing(tmp_path, monkeypatch):
    # (a) a new, better waiver add appears after the card (a team dropped him)
    s = to_card17(tmp_path / "a", monkeypatch); ref0 = s.card(17).ref
    s.e.add_fa(9120, "Zed Dropped", 16.0); s.set_process(ms(2026,12,30,8,0))
    s.run(ms(2026,12,29,14,0), lineup=False)
    P("4.2a new add -> card:", links(s), "cards", [(r.ref[-8:], r.state) for r in s.rig.store.records(DAVIS, 17)], "old ref answer:", s.tap(ref0, "approve", selected=str(s.card(17).drop_id)))
    # (b) the first add goes OUT after the card, before Approve; (c) after Approve before filing
    s = to_card17(tmp_path / "b", monkeypatch)
    next(a for a in s.e.fa_payload["players"] if a["id"] == 9101)["player"]["injuryStatus"] = "OUT"
    s.run(ms(2026,12,29,14,0), lineup=False)
    P("4.2b first add OUT before approve:", links(s), "cards", [(r.ref[-8:], r.state) for r in s.rig.store.records(DAVIS, 17)], "edits", len(s.rig.relay.edits))
    s.approve(17); s.drain(); P("4.2b filed:", card_line(s), "POSTs", s.e.posts)
    # (d) the drop's roster spot changes: a starter goes OUT so the drop player would now start
    s = to_card17(tmp_path / "d", monkeypatch)
    ent = next(en for en in s.e._mine() if en["playerId"] == 201); ent["playerPoolEntry"]["player"]["injuryStatus"] = "OUT"
    s.run(ms(2026,12,29,14,0), lineup=False)
    P("4.2d a starter goes OUT -> card:", card_line(s), "cards", [(r.ref[-8:], r.state) for r in s.rig.store.records(DAVIS, 17)], "notices", nl(s, 2))
    # (e) the add is taken by another team (leaves the pool) after approve, before filing
    s = to_card17(tmp_path / "e", monkeypatch)
    s.approve(17); s.e.remove_fa(9101); s.drain()
    P("4.2e first add left the pool after approve:", card_line(s), "POSTs", s.e.posts)
    # (f) projection of the drop rises above the bar between card and filing
    s = to_card17(tmp_path / "f", monkeypatch)
    s.approve(17); s.e.set_roster_projection(203, 14.0); s.drain()
    P("4.2f drop projection rose after approve:", card_line(s), "POSTs", s.e.posts)

def test_two_process_dates(tmp_path, monkeypatch):
    """F3 fix in the whole week: the chain's adds clear on different days."""
    s = to_card17(tmp_path, monkeypatch)
    s.e.set_fa_process(9102, ms(2026,12,31,8,0))
    s.run(ms(2026,12,29,14,0), lineup=False)
    P("4.3 card (second add clears Thu):", links(s), [hhmm(k.cutoff_ms) for k in s.card(17).snapshot.links])
    s.approve(17); s.drain(); P("4.3 filed", card_line(s))
    s.at(ms(2026,12,30,8,0), lambda: s.e.add_process_row("claim-1", "EXECUTED", process_ms=ms(2026,12,30,8,0)))
    s.run(ms(2026,12,31,3,0), lineup=False)
    P("4.3 outcome log Thu 03:00Z (claim-2 clears 08:00Z):", outcomes(s))
    s.at(ms(2026,12,31,8,0), lambda: s.e.add_process_row("claim-2", "FAILED_PLAYERALREADYDROPPED", process_ms=ms(2026,12,31,8,0)))
    s.run(ms(2026,12,31,20,0), lineup=False)
    P("4.3 outcome log Thu night:", outcomes(s))
```

### `test_s5.py` (S5: the end)
```python
"""Scenario 5: the end: week 17 ends, the scoring period goes to 18, no games left, 2027."""
import sys, json
from sim import *
def nl(s, n=4, t0=0): return [x.splitlines()[0][-100:] for t, x in s.notices if t >= t0][-n:]
def card_line(s, wk=17):
    c = s.card(wk); return c and (c.state, c.status_text, c.filed_ids)

def finale(tmp_path, monkeypatch, *, sp18=18, mp18=17, tier18="WINNERS_BRACKET", roll=ms(2027,1,5,10,0)):
    s = to_card17(tmp_path, monkeypatch)
    # week 17 week: Eric answers nothing (card expires), lineups run
    for lg in s.world.leagues.values():
        s.at(ms(2027,1,3,12,0), lambda lg=lg: lg.edit(202, status="OUT"))     # Sunday: pro team 202 -> slot 2 (Sun 21:05Z... see calendar)
    s.run(ms(2027,1,5,9,0))
    return s

def roll18(s, sp, mp, tier):
    s.set_period(sp, mp)
    for lg in s.world.leagues.values(): lg.sp = sp; lg.mp = mp; lg.tier = tier

def test_end_variants(tmp_path, monkeypatch):
    for label, sp, mp, tier in [("sp18 mp17 final still scheduled", 18, 17, "WINNERS_BRACKET"), ("sp18 mp18 no matchup", 18, 18, None), ("sp stays 17 (ESPN never rolls)", 17, 17, "WINNERS_BRACKET")]:
        s = finale(tmp_path / label.split()[0] / label.split()[1], monkeypatch)
        posts0 = {k: len(v.posts) for k, v in s.world.leagues.items()}
        for lg in s.world.leagues.values(): lg.edit(302, status="OUT")      # a starter goes OUT in the dead week (team 302 -> slot 2)
        roll18(s, sp, mp, tier)
        n0 = len(s.notices); sc0 = s.world.sched_calls
        s.run(ms(2027,1,12,0,0))
        P(f"5 [{label}] lineup posts after roll:", {k: [(a, c) for a, b, c in v][posts0[k]:] for k, v in s.lineup_posts().items()}, "| new notices", nl(s, 4, ms(2027,1,5,9,0)), "| card w17", card_line(s))
        P(f"5 [{label}] service cards total", len(s.rig.relay.posts), "claims", len(s.e.created), "viol", s.viol, "| log kinds after", sorted({(r['event']) for r in s.log('waiver-card')})[-6:])
    # 'no games left': the schedule has nothing after week 18
    s = finale(tmp_path / "nogames", monkeypatch); roll18(s, 18, 17, "WINNERS_BRACKET")
    s.run(ms(2027,1,12,0,0)); n = s.world.leagues["1111"].reads
    s.run(ms(2027,1,20,0,0))
    P("5 no games left: league reads Jan 12 -> Jan 20:", s.world.leagues["1111"].reads - n, "| last console:", s.last_console.strip()[-80:], "| service console:", s.last_svc_console.strip()[-80:])

def test_year_change(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    s.approve(17); s.drain()
    # Thursday night game 2027-01-01 01:15Z: a starter goes OUT Thursday 20:00Z (team 5? slot0 teams: 5,10,15)
    for lg in s.world.leagues.values(): lg.edit(203, slot=2) if False else None
    for lg in s.world.leagues.values(): lg.edit(202, status="OUT")
    s.run(ms(2027,1,1,3,0))
    P("5 year change: posts", {k: [(a, c) for a, b, c in v] for k, v in s.lineup_posts().items()}, "log files", sorted(p.name for p in (s.sd/"log").glob("*")), "viol", s.viol)
    keys = json.loads((s.sd/"notified.json").read_text())
    P("5 notified keys sample", sorted(keys["texts"])[:3], len(keys["texts"]))
```

### `test_s6.py` (S6: 30 seeded weeks)
```python
"""Scenario 6: 30 seeded weeks, two faults mixed per week. Prints the seeds."""
import sys, json, random, os
from collections import Counter
from sim import *
import httpx
SEEDS = [int(x) for x in os.environ.get("SEEDS", "").split(",")] if os.environ.get("SEEDS") else list(range(1, 31))
class Died(BaseException): ...
FAULTS = ["lineup_down", "svc_down", "line_refuse", "line_lost", "line_notapplied", "claim_refuse", "claim_lost", "relay_card_400",
          "relay_502", "relay_edit_502", "notify_down", "stop", "stop_claims", "restart", "twice", "late", "never", "add_leaves", "new_add", "chain_lost"]

def build(seed, tmp_path, monkeypatch):
    rng = random.Random(seed)
    wk = 17 if seed % 2 == 0 else None     # odd seeds: the week-16 weekend (no waiver card is possible: week 16 began Thu 12-24)
    patch_ids(monkeypatch)
    if wk == 17:
        t0, t_end, cut = ms(2026,12,29,9,0), ms(2027,1,1,4,0), ms(2026,12,30,6,0)
        s = Sim(tmp_path, t0); s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))
        for lg in s.world.leagues.values(): lg.sp = 17; lg.mp = 17; lg.tier = "WINNERS_BRACKET"
        inj_window = (ms(2026,12,31,12,0), ms(2027,1,1,1,0))
    else:
        t0, t_end, cut = ms(2026,12,31,18,0), ms(2027,1,3,1,0), ms(2027,1,1,6,0)   # lineup weekend of week 17: Thu night .. Sat
        s = Sim(tmp_path, t0); week17_lineups(s)
        inj_window = (ms(2026,12,31,19,0), ms(2027,1,2,17,0))
    faults = rng.sample(FAULTS if wk else FAULTS[:12] + ["stop", "stop_claims", "notify_down"], 2)
    # base events: two random injuries in both leagues' lineups
    for pid in rng.sample([201, 202, 301, 302, 401, 601], 2):
        t = rng.randrange(inj_window[0], inj_window[1], 15 * 60_000)
        for lg in s.world.leagues.values():
            s.at(t, lambda lg=lg, pid=pid: lg.edit(pid, status="OUT"))
    s.card_wk = wk; s.cut = cut; s.t_end = t_end
    posted = ms(2026,12,29,10,0) if wk == 17 else ms(2026,12,26,12,0)
    if wk is None: cut = ms(2026,12,27,16,0)
    # Eric: approve at a random time after the card is up, unless a fault says otherwise
    mode = "approve"
    def window(lo, hi, span=(15, 360)):
        a = rng.randrange(lo, hi, 15 * 60_000); return (a, a + rng.randrange(span[0], span[1], 15) * 60_000)
    s.faults = faults; s.known = set()
    for f in faults:
        if f == "lineup_down":
            w = window(inj_window[0] - 3 * HOUR, inj_window[1]); [setattr(lg, "down", lg.down + [(w[0], w[1], "500")]) for lg in s.world.leagues.values()]; s.world.sched_down.append(w)
        elif f == "svc_down":
            w = window(posted, cut + HOUR); s.svc_down.append(w)
        elif f == "line_refuse": rng.choice(list(s.world.leagues.values())).write_script.append("refuse")
        elif f == "line_lost": rng.choice(list(s.world.leagues.values())).write_script.append("lost")
        elif f == "line_notapplied": rng.choice(list(s.world.leagues.values())).write_script.append("accepted-not-applied")
        elif f == "claim_refuse": s.claim_script = ["ok"] * rng.randrange(0, 2) + ["refuse"]
        elif f == "claim_lost": s.claim_script = ["ok"] * rng.randrange(0, 2) + ["lost"]
        elif f == "relay_card_400": s.rig.relay.post_script = [httpx.Response(400, json={})]
        elif f == "relay_502": s.rig.relay.post_script = [httpx.Response(502)] * rng.randrange(1, 12)
        elif f == "relay_edit_502": s.rig.relay.edit_script = [httpx.Response(502)] * rng.randrange(1, 5)
        elif f == "notify_down": s.notify_down.append(window(t0, t_end, (15, 600)))
        elif f in ("stop", "stop_claims"):
            a = rng.randrange(t0, t_end - 6 * HOUR, 15 * 60_000); b = a + rng.randrange(15, 720, 15) * 60_000
            name = "STOP" if f == "stop" else "STOP-CLAIMS"
            s.at(a, lambda s=s, name=name: stopfile(s, name)); s.at(b, lambda s=s, name=name: unstop(s, name))
        elif f == "twice": mode = "twice"
        elif f == "late": mode = "late"
        elif f == "never": mode = "never"
        elif f == "restart": s.restart = True
        elif f == "add_leaves":
            t = rng.randrange(posted + HOUR, cut - HOUR, HOUR); s.at(t, lambda s=s: s.e.remove_fa(9101))
        elif f == "new_add":
            t = rng.randrange(posted + HOUR, cut - HOUR, HOUR); s.at(t, lambda s=s: (s.e.add_fa(9120, "Zed Dropped", 16.0), s.set_process(ms(2026,12,30,8,0) if s.card_wk == 17 else ms(2026,12,27,8,0))))
        elif f == "chain_lost": s.chain_lost = True
    if wk is None: mode = "approve"
    ans_t = None if wk is None else {"approve": rng.randrange(posted + 2 * HOUR, cut - HOUR, 15 * 60_000), "twice": rng.randrange(posted + 2 * HOUR, cut - HOUR, 15 * 60_000),
             "late": cut + rng.randrange(1, 90) * 60_000, "never": None}[mode]
    s.mode = mode
    def answer():
        c = s.card(wk)
        if c is None or c.state not in ("open", "posting"): s.ans = "no live card"; return
        if getattr(s, "restart", False):
            nth = rng.randrange(1, 3)
            s._on_claim = lambda: (_ for _ in ()).throw(Died()) if len(s.e.posts) == nth else None
        s.ans = [s.approve(wk)] + ([s.approve(wk), s.deny(wk)] if mode == "twice" else [])
        try: s.drain()
        except Died:
            s.ans.append("DIED")
            s._on_claim = None
            s.rig.service._leagues[DAVIS].inputs = None
            s.rig.service.requeue_unfinished(); s.drain()
    s.ans = None
    if ans_t is not None: s.at(ans_t, answer)
    # ESPN processing at the process time
    ptime = ms(2026,12,30,8,0) if wk == 17 else ms(2026,12,27,8,0)
    if wk is None: s.proc = None; return s, faults, mode
    def process():
        out = {}
        if getattr(s, "chain_lost", False):
            out = {"claim-1": "lost:2"}
        s.proc = s.process_claims(out, at=ptime)
    s.at(ptime, process); s.proc = None
    return s, faults, mode

def judge(s):
    """Model checks after the run; returns a list of (tag, text). Known finding classes are tagged K-*."""
    d = []
    s.final_checks()
    for t, k, x in s.viol: d.append((k, f"{hhmm(t)} {x}"))
    wk = s.card_wk
    recs = s.rig.store.records(DAVIS, wk) if wk else []
    # cards: terminal at the end, one live at most
    for r in recs:
        if r.state in ("posting", "open", "approved", "filing") and s.clock.ms > s.cut + 8 * HOUR:
            d.append(("CARD-NOT-TERMINAL", f"{r.ref[-9:]} {r.state}"))
    # the claims at ESPN vs what the approved snapshot allows
    filed_cards = [r for r in recs if r.state in ("filed", "failed") and r.snapshot]
    adds_ok = {k.add_id for r in recs if r.snapshot for k in r.snapshot.links}
    for cid, items in s.claims():
        add = next(p for t, p in items if t == "ADD"); drop = next(p for t, p in items if t == "DROP")
        if add not in adds_ok: d.append(("CLAIM-NOT-ON-CARD", f"{cid} add {add}"))
    drops = {drop for cid, items in s.claims() for t, drop in items if t == "DROP"}
    if len(drops) > 1: d.append(("TWO-DROPS", str(drops)))
    # outcome log vs claims at ESPN with a process row
    logged = {r["claim_id"] for r in s.log("waiver-outcome")}
    processed = {t.id for t in s.e.created} if s.proc else set()
    missing = sorted(processed - logged)
    if missing:
        states = {r.state for r in recs}
        d.append(("K-OUTCOME-MISSING" if ("failed" in states) else "OUTCOME-MISSING", f"claims {missing} processed at ESPN, no outcome row; cards {sorted(states)}"))
    # duplicates among delivered notices
    c = Counter(x for t, x in s.notices)
    dups = [x.splitlines()[0][-70:] for x, n in c.items() if n > 1]
    if dups: d.append(("K-DUP-NOTICE", f"{len(dups)} notice texts delivered more than once: {dups[:2]}"))
    # every lineup write has a delivered notice (unless the relay was down)
    for lid, lg in s.world.leagues.items():
        for (t, body, *_) in lg.posts:
            pass
    nwrites = sum(len(lg.posts) for lg in s.world.leagues.values())
    nmade = len([1 for t, x in s.notices if "lineup move" in x.splitlines()[0] and "made" in x.splitlines()[0] and "not made" not in x.splitlines()[0]])
    nstop = len([1 for t, x in s.notices if "writes stopped:" in x.splitlines()[0] and "claim" not in x.splitlines()[0]])
    if s.notices_failed and any(("lineup move" in x or "writes stopped" in x) for t, x in s.notices_failed): d.append(("K-NOTICE-LOST", f"{len(s.notices_failed)} notices refused by the relay, none resent"))
    elif nwrites and nmade + nstop < nwrites - len([1 for lg in s.world.leagues.values() for p in lg.posts if False]):
        d.append(("LINEUP-WRITE-NO-NOTICE", f"writes {nwrites}, made-notices {nmade}, stop-notices {nstop}"))
    return d

def test_seeds(tmp_path, monkeypatch):
    summary = Counter(); allrows = []
    for seed in SEEDS:
        sd = tmp_path / f"seed{seed}"; sd.mkdir()
        try:
            s, faults, mode = build(seed, sd, monkeypatch)
            s.restart = getattr(s, "restart", False)
            s.run(s.t_end)
            d = judge(s)
            c = s.card(s.card_wk) if s.card_wk else None
            row = f"seed {seed:2d} wk{s.card_wk} faults={faults} eric={mode} ans={s.ans} card={(c.state, (c.status_text or '')[:60]) if c else None} claims={len(s.e.created)} writes={sum(len(l.posts) for l in s.world.leagues.values())}"
            P(row)
            for tag, text in d:
                P(f"    DIFF {tag}: {text}"); summary[tag] += 1
            if not d: summary["clean"] += 1
        except Exception as exc:
            import traceback
            P(f"seed {seed} CRASH {type(exc).__name__}: {exc}"); P(traceback.format_exc()[-600:]); summary["crash"] += 1
    P("SUMMARY", dict(summary))
```

### `test_fixes.py` (checks of the 20821/20822 fixes)
```python
import sys
from sim import *
from audible.adapters.espn import Headline
def test_offteam_factor(tmp_path, monkeypatch):
    s = to_card17(tmp_path, monkeypatch)
    pool = {p["id"]: p for p in s.e.pool}
    pool[8001]["player"]["proTeamId"] = 31          # the OUT teammate is no longer on the add's NFL team
    s.rig.service._news = lambda pid: Headline("Star Rusher ruled out", ms(2026,12,29,14,0)) if pid == 8001 else None
    s.run(ms(2026,12,29,17,0), lineup=False)
    c = s.card(17); P("20821-F3 off-team OUT teammate: gains", [(k.name, k.gain) for k in c.snapshot.links], "(600 = no x1.15)")
def test_unknown_status(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,31,20,0)); week17_lineups(s)
    for lg in s.world.leagues.values(): lg.edit(201, status="Out")       # case change: not one of the 7 known statuses
    s.run(ms(2027,1,1,0,30), svc=False)
    P("20822 unknown status 'Out': writes", {k: len(l.posts) for k, l in s.world.leagues.items()}, "notices", [x.splitlines()[0][-90:] for t, x in s.notices][:3])
def test_past_cutoff_card(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,30,6,30)); s.set_period(17, 17); s.set_process(ms(2026,12,30,8,0))     # first pass after the cutoff, no card yet
    s.run(ms(2026,12,30,8,0), lineup=False)
    P("20821-F4 first pass after the cutoff: cards", len(s.rig.relay.posts), "notices", [x.splitlines()[0][-80:] for t, x in s.notices], "records", len(s.rig.store.records(DAVIS, 17)))
```

### `test_news.py` (news between card and filing)
```python
import sys
from sim import *
from audible.adapters.espn import Headline
def test_news(tmp_path, monkeypatch):
    for label, pub in (("news Mon 12-28 12:00Z (before the first Tuesday read)", ms(2026,12,28,12,0)), ("news Tue 12-29 14:00Z (after the card)", ms(2026,12,29,14,0))):
        s = to_card17(tmp_path / label[:8].replace(" ", "_") / str(pub), monkeypatch)
        c0 = s.card(17); g0 = [(k.name, k.gain) for k in c0.snapshot.links]
        s.rig.service._news = lambda pid, pub=pub: Headline("Star Rusher ruled out", pub) if pid == 8001 else None
        s.run(ms(2026,12,29,17,0), lineup=False)
        c = s.card(17)
        P("news:", label, "| gains at card", g0, "| after", [(k.name, k.gain) for k in c.snapshot.links], "| edits", len(s.rig.relay.edits), "| cards", len(s.rig.store.records(DAVIS, 17)),
          "| reasons", [r for r in s.log("waiver-card") if r.get("event") == "edit"][-1:] and [l.get("factor") for l in [r for r in s.log("waiver-card") if r.get("event") == "edit"][-1]["links"]])
```

### `test_sc.py` (STOP-CLAIMS and the lineup)
```python
import sys
from sim import *
def test_stop_claims_lineup(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2026,12,31,20,0)); week17_lineups(s)
    for lg in s.world.leagues.values(): lg.edit(201, status="OUT")
    stopfile(s, "STOP-CLAIMS")
    s.run(ms(2026,12,31,23,0), svc=False)
    P("STOP-CLAIMS present: lineup writes", {k: len(l.posts) for k, l in s.world.leagues.items()}, "notices", [x.splitlines()[0][-70:] for t, x in s.notices], "viol", s.viol)
```

### `test_dedupe.py` (error notices once per ISO week)
```python
import sys
from sim import *
def test_err_dedupe(tmp_path, monkeypatch):
    patch_ids(monkeypatch)
    s = Sim(tmp_path, ms(2027,1,2,17,0)); week17_lineups(s)
    for lg in s.world.leagues.values():
        lg.down = [(ms(2027,1,2,18,45), ms(2027,1,2,18,59), "500"), (ms(2027,1,2,20,0), ms(2027,1,2,20,14), "500"), (ms(2027,1,1,23,0), ms(2027,1,1,23,14), "500")]
    s.run(ms(2027,1,2,21,0), svc=False)
    P("error notices:", [(hhmm(t), x.splitlines()[0][-40:]) for t, x in s.notices if "error" in x.splitlines()[0]], "down windows 18:45 and 20:00 (Sat), same ISO week")
```
