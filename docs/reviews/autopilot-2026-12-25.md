# Autopilot review for the end of the season (2026-12-25)

Read-and-reproduce review of `src/audible/autopilot/` for the last matchup, weeks with no games left and the first days of 2027. Nothing was fixed. Every finding below has a reproduction that was **run** against the real code with ESPN, the relay and the news API replaced by fakes (the repository's own `tests/autopilot/autopilot_fakes.py` and `tests/autopilot/test_autopilot_waiver_service.py` rigs, plus the small harness in the appendix). League, team, player and claim ids in the reproductions are the repository's fixture ids or made up; no cookie, address or token is printed.

**Result: 4 findings** (2 wrong action, 2 wrong report), worst first, then the list of what was checked and holds.

| # | Severity | One line |
|---|---|---|
| F1 | wrong action | STOP is read once per pass; a STOP written during the pass does not stop the pass's remaining writes (next league's lineup, second claim of a chain) |
| F2 | wrong action (needs one unverified ESPN fact) | no guard against a scoring period after 17: lineup writes and waiver claims are made for NFL week 18 |
| F3 | wrong report (outcome log) | a claim whose own process date is later is logged `no-outcome-row` before it has run, and is never corrected |
| F4 | wrong report (rare) | a second service process that re-queues a `filing` card turns a successful filing into "Not filed" plus STOP-CLAIMS |

## How this was run

- Baseline before any reproduction: `tests/autopilot` = 326 passed.
- The checkout's `.venv` was empty and the sandbox has no cached wheels, so dependencies were installed with the project's own locked command, `uv sync --frozen --no-dev --group sim` (`--frozen`: `uv.lock` cannot change; `git status` stayed empty). That is the only network use; ESPN and the relay were never contacted.
- Reproductions live in `/tmp/final/` (never committed). Run one with
  `PYTHONPATH=/tmp/final PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -s -q /tmp/final/<file>.py`.
  Lines starting `OUT` / `C<n>` are the reproduction's own prints; Audible's own console notices are left out of the outputs below.
- Test workers: 1 (no xdist, no subagents).

---

## F1. STOP is checked once per pass, not before each write — wrong action

**Where.** `src/audible/autopilot/run.py:363` reads STOP once into `run.stop_line`; `run.py:479` (`due and run.stop_line is None and run.options.apply`) is the only gate before `_apply` → `post_lineup` (`run.py:567`). `src/audible/autopilot/waiver_service.py:969` (`stopped = self._stopped()`) is the only STOP check in `_file` before the claim loop at `waiver_service.py:1031`–`1050`, which POSTs each link of the chain.

**Input.** (a) One lineup pass over two leagues; a STOP file appears after the first league's POST arrives (another pass writing STOP, or Eric creating it). (b) An approved chain of two claims; STOP appears after the first claim's POST.

**What happens.** (a) The second league's lineup is written anyway, and its notice says "2 lineup moves made" with no mention of STOP (`stop_line` is still `None`). (b) The second claim is added to the book and POSTed with STOP present; the card ends `filed`.

**What should happen, and the source.** "any surprise sets a STOP file that blocks all later writes until Eric removes it" (`run.py` module docstring); "STOP stops everything" (`docs/pitches/waiver-claims.md`, No-gos); "Before filing, Audible re-checks everything a run checks: STOP and STOP-CLAIMS ..." (same pitch, section 3). The service already treats the cutoff as a per-POST check ("a claim after the cutoff: checked ... before every POST", `waiver_service.py` docstring, and `test_cutoff_rechecked_before_each_post`); STOP gets one check per pass or per card.

**Who notices, when.** Nobody at the time: no notice says STOP was ignored. Eric would see it only by comparing the STOP file's time with a later "moves made" notice. STOP exists because a write misbehaved (pitch section 8, "Wrong write: writes stop until a fix job passes"), so the extra write is the very thing STOP is meant to prevent. The window is one pass (a lineup pass can last 4 read-back sleeps of 3 s per league), so this is rare; the cost, if it happens, is a roster move made after the stop.

**Severity.** Wrong action (rare window).

**Smallest fix.** Re-read STOP (and STOP-CLAIMS for claims) immediately before each `post_lineup` in `_apply` and before each `add_pending_link`/POST in the `_file` loop; if present, return the existing "writes are stopped" outcome.

### Reproduction F1a — `/tmp/final/f1a_lineup_stop_midpass.py`
```python
"""F1a: STOP appears while a lineup pass is running; the pass still writes the next league."""
import sys
from autopilot_fakes import Net, make_league, SWID_A, SWID_B, NOW
from audible.autopilot.run import LineupOptions, run_lineup
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_stop_appears_mid_pass(tmp_path, monkeypatch):
    import audible.autopilot.run as run_mod
    real = run_mod.load_all_leagues        # swap the two real league ids for made-up ones
    fake_ids = {"espn_davis_drive": "1111", "espn_green_hope": "2222"}
    monkeypatch.setattr(run_mod, "load_all_leagues",
                        lambda: {k: (c.model_copy(update={"league_id": fake_ids[k]}) if k in fake_ids else c) for k, c in real().items()})
    first = make_league("1111", swid=SWID_A).edit(201, status="OUT")     # made-up league ids
    second = make_league("2222", swid=SWID_B).edit(201, status="OUT")
    net = Net({"1111": first, "2222": second})
    def drop_stop():                      # as the first league's POST arrives, another process writes STOP
        (tmp_path / "STOP").write_text("2026-12-27T16:00:00Z other-pass manual stop\n")
    net.on_post = drop_stop
    rc = run_lineup(LineupOptions(leagues=("espn_davis_drive", "espn_green_hope"), apply=True, state_dir=tmp_path, now=NOW),
                    transport=net.espn, news_transport=net.news_transport,
                    notify_transport=net.relay_transport, sleep=lambda s: None)
    P("exit code:", rc)
    P("leagues written (0 = first, 1 = second):", [next(i for i, k in enumerate(net.leagues) if f"/leagues/{k}/" in u) for u, _ in net.posts])
    P("STOP file present when the second league was written:", (tmp_path / "STOP").exists())
```
Output:

```text
exit code: 0
leagues written (0 = first, 1 = second): [0, 1]
STOP file present when the second league was written: True
```

League 0 was written first; the second league was then written although STOP existed.

### Reproduction F1b — `/tmp/final/f1b_service_stop_between_claims.py`
```python
"""F1b: STOP appears after the first claim's POST; the second claim of the same chain is still POSTed."""
import sys
import test_autopilot_waiver_service as T
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_stop_between_claims(tmp_path):
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.open_card(); rig.approve()
    rig.e.on_post = lambda: (rig.state_dir / "STOP").write_text("2026-12-29T17:00:00Z lineup-pass write stopped\n")
    rig.drain()
    P("claims POSTed (week, add, drop):", rig.e.posts)
    P("STOP present at the second POST:", (rig.state_dir / "STOP").exists())
    P("card:", rig.rec().state, "-", rig.rec().status_text)
```
Output:

```text
claims POSTed (week, add, drop): [(17, 9101, 203), (17, 9102, 203)]
STOP present at the second POST: True
card: filed - Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Benchrb
```

---

## F2. Nothing refuses a scoring period after the last one (17) — wrong action, conditional

**Where.** Lineup: `src/audible/autopilot/run.py:436` (`nfl_week = week.scoring_period`) and `run.py:442` (tier from `currentMatchupPeriod`) — no upper bound on the week. Waivers: `src/audible/autopilot/waiver_inputs.py:76` `claim_week` returns `league_week.scoring_period` whatever it is, and `counted_weeks` (`waiver_inputs.py:96`; `:115` falls back to `league_week.matchup_period` when the mapping does not name the week); `LAST_SCORING_PERIOD = 17` (`:54`) is applied only to the *later* weeks (`:124`), not to the claim week.

**Input.** ESPN answers `status.latestScoringPeriod = 18` while `currentMatchupPeriod` is still 17 and Eric's last matchup (the final) has `playoffTierType = WINNERS_BRACKET`. ESPN's pro schedule has NFL week 18 kickoffs (the harness puts them on Sat 2027-01-09), so the lineup pass gets past its 3-hour kickoff gate. **These ESPN answers are not verified:** `docs/release-notes/v0.5.0.md:32` lists "latestScoringPeriod lag" among the unproven ESPN fields, and no fixture shows what ESPN reports after the final week. If ESPN keeps reporting 17 (or moves `currentMatchupPeriod` to 18 with no item for Eric — checked below, that is read-only), F2 does not occur.

**What happens.** The lineup pass benches an Out starter with `scoringPeriodId: 18`; the waiver service posts a "week 18" card, and after Approve POSTs claims with `scoringPeriodId 18` and ends `filed`.

**What should happen, and the source.** `waiver_inputs.py:53`: "The last NFL week fantasy scores; a later scoring period is never counted"; `docs/pitches/waiver-claims.md`: "A league counts only if Eric's team has a winners-bracket matchup in week 17" and "This season that is week 17 only"; `counted_weeks` docstring "(this season's answer is `(17,)` either way)". Week 18 is not a fantasy week, so there is nothing to set or claim for.

**Who notices, when.** Eric sees a "week 18" waiver card (he can Deny) and a "lineup moves made, week 18" notice in a finished season. The claim path would drop a real player for an add that scores nothing; the lineup path adds a write to his ESPN account after the season (the terms risk he accepted is about visible write patterns).

**Severity.** Wrong action, low impact, and only if ESPN reports week 18 that way.

**Smallest fix.** Treat any `scoring_period` above `LAST_SCORING_PERIOD` as "nothing to do" in `_run_league` (lineup) and in `claim_week`; share the constant instead of keeping it in `waiver_inputs.py` only.

### Reproduction F2a — `/tmp/final/f2a_lineup_week18.py` (uses the harness in the appendix)
```python
"""F2a: ESPN reports NFL week 18 with currentMatchupPeriod still 17 (Eric's final): the lineup run writes week 18."""
import sys
from datetime import datetime, UTC
from h import Esp, ms, run_lineup_on
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_week18(tmp_path):
    esp = Esp(week=18, mperiod=17, tier="WINNERS_BRACKET", mp_map={16: [16], 17: [17]}, kick=ms(2027, 1, 9, 21, 30))
    esp.edit(201, status="OUT")
    rc = run_lineup_on(esp, tmp_path, datetime(2027, 1, 9, 19, 0, tzinfo=UTC))
    P("exit code:", rc)
    P("POST scoringPeriodId:", [b["scoringPeriodId"] for b in esp.posts], "items:", [(i["playerId"], i["fromLineupSlotId"], i["toLineupSlotId"]) for b in esp.posts for i in b["items"]])
```
Output:

```text
exit code: 0
POST scoringPeriodId: [18] items: [(201, 2, 20), (203, 20, 2)]
```

### Reproduction F2b — `/tmp/final/f2b_service_week18.py`
```python
"""F2b: the same payload for the waiver service: a week-18 card is posted and, after Approve, claims are filed."""
import json, sys
import test_autopilot_waiver_service as T
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_week18(tmp_path, monkeypatch):
    rig = T.Rig(tmp_path / "state", apply=True)
    monkeypatch.setattr(T, "WEEK", 18)                      # the test module's week constant
    e = rig.e
    e.week_payload["status"]["latestScoringPeriod"] = 18    # currentMatchupPeriod stays 17 (the final), tier WINNERS_BRACKET
    for name in ("fa_payload", "roster_payload"):
        setattr(e, name, json.loads(json.dumps(getattr(e, name)).replace('"scoringPeriodId": 17', '"scoringPeriodId": 18')))
    e.pool = json.loads(json.dumps(e.pool).replace('"scoringPeriodId": 17', '"scoringPeriodId": 18'))
    rig.pass_()
    P("cards posted:", len(rig.relay.posts), "| title:", rig.relay.posts[0]["title"])
    P("Approve ->", rig.approve()["text"])
    rig.drain()
    P("claims POSTed (week, add, drop):", rig.e.posts)
    P("card:", rig.rec().state, "-", rig.rec().status_text)
```
Output:

```text
cards posted: 1 | title: Waiver claims, Davis Drive Alumni FF League, week 18
Approve -> Approved: filing
claims POSTed (week, add, drop): [(18, 9101, 203), (18, 9102, 203)]
card: filed - Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Benchrb
```

---

## F3. A later-dated claim is logged `no-outcome-row` before it has run, and is never corrected — wrong report

**Where.** `src/audible/autopilot/waiver_service.py:1162` (`process_ms = rec.snapshot.cutoff_ms + CUTOFF_BEFORE_MS`) and `:1188` (`waited_out=now_ms >= process_ms + OUTCOME_GRACE_MS`): one process time, the card's *earliest* link cutoff plus 2 h, is used for every claim of the chain; `logged_ids` then marks the claim done for good.

**Input.** A chain of two adds whose `waiverProcessDate` differ by a day (the pitch expects this: "each claim's cutoff is its add's `waiverProcessDate` minus 2 hours (review F4: a player dropped Tuesday may clear on a later day)"). ESPN has run the first claim; the second is still `PENDING` and runs 24 h after the first.

**What happens.** At the first claim's process time + 6 h the second claim is logged with status `no-outcome-row` (17 h before it runs). When ESPN later runs it (`FAILED_PLAYERALREADYDROPPED`), nothing is logged: its id is already in `logged_ids`.

**What should happen, and the source.** `waiver_service.py:129`: "A claim ESPN still lists as PENDING this long after **its** process date is logged as it stands" — per claim. The log is read by the 2027 pre-season pass that fits the likelihood constants (`docs/pitches/waiver-claims.md`, Done means), which would count a claim that had not been processed as having no outcome.

**Who notices, when.** Nobody live; the 2027 fitting reads a wrong row (`ours: False`, `no-outcome-row`) for a claim that really lost or won on the next day.

**Severity.** Wrong report (log only).

**Smallest fix.** Take each claim's process time from its own link (`SnapshotLink.cutoff_ms + CUTOFF_BEFORE_MS`, or the add's `waiverProcessDate`) in `_outcomes` instead of the card-wide earliest one.

### Reproduction F3 — `/tmp/final/f3_outcome_log.py`
```python
"""F3: a claim whose own waiverProcessDate is a day later is logged 'no-outcome-row' before it has run, and never corrected."""
import sys
import test_autopilot_waiver_service as T
from test_autopilot_waiver_service import ADD1, ADD2, PROCESS, DAY, HOUR
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_outcome_log(tmp_path):
    rig = T.Rig(tmp_path / "state", apply=True)
    rig.e.set_fa_process(ADD2, PROCESS + DAY)            # second add clears waivers one day later (pitch: 'a player dropped Tuesday may clear on a later day')
    rig.open_card(); rig.approve(); rig.drain()
    P("link cutoffs, hours after the card cutoff:", [(k.add_id, (k.cutoff_ms - rig.rec().snapshot.cutoff_ms) // HOUR) for k in rig.rec().snapshot.links])
    rig.e.add_process_row("claim-1", "EXECUTED", process_ms=PROCESS)   # ESPN has run the first claim only
    rig.clock.ms = PROCESS + 6 * HOUR + 1
    rig.pass_()
    for r in rig.log_lines("waiver-outcome"):
        P("logged:", {k: r[k] for k in ("time", "claim_id", "add", "status", "source", "claim_status")})
    P("hours until claim-2's own process date at that moment:", (PROCESS + DAY - rig.clock.ms) // HOUR)
    rig.e.add_process_row("claim-2", "FAILED_PLAYERALREADYDROPPED", process_ms=PROCESS + DAY)
    rig.clock.ms = PROCESS + DAY + 6 * HOUR
    rig.pass_()
    P("outcome rows after ESPN really ran claim-2:", len(rig.log_lines("waiver-outcome")), "| logged_ids:", rig.rec().logged_ids)
    P("claim-2 row still reads:", [r["status"] for r in rig.log_lines("waiver-outcome") if r["claim_id"] == "claim-2"])
```
Output:

```text
link cutoffs, hours after the card cutoff: [(9101, 0), (9102, 24)]
logged: {'time': '2026-12-30T14:00:00Z', 'claim_id': 'claim-1', 'add': 9101, 'status': 'EXECUTED', 'source': 'process-row', 'claim_status': 'PENDING'}
logged: {'time': '2026-12-30T14:00:00Z', 'claim_id': 'claim-2', 'add': 9102, 'status': 'no-outcome-row', 'source': 'claim-row', 'claim_status': 'PENDING'}
hours until claim-2's own process date at that moment: 17
outcome rows after ESPN really ran claim-2: 2 | logged_ids: ('claim-1', 'claim-2')
claim-2 row still reads: ['no-outcome-row']
```

---

## F4. A second service process that re-queues a `filing` card makes a successful filing read "Not filed" — wrong report (rare)

**Where.** `src/audible/autopilot/waiver_service.py:880` `requeue_unfinished` queues cards in `approved` **or `filing`**; `file_card` (`:911`) lets any queued `filing` card run; `_file` then meets the other process's `pending` book record without an id (`:998`) and writes STOP-CLAIMS. The state files are shared (RWX volume, `docs/pitches/waiver-claims.md` Data layer), and a Deployment rolling update runs the old and the new pod side by side.

**Input.** The new pod starts (and re-queues the card) while the old pod is inside the POST of the first claim of an approved chain.

**What happens.** No claim is POSTed twice (the pending record written before the POST protects that; B POSTs nothing). But B marks the card `failed` "Not filed: a claim is unconfirmed (check the ESPN app)" and writes STOP-CLAIMS (blocking the next week's claims too); A's later move to `filed` is refused by the card's life rules and silently dropped. ESPN holds both claims. Eric gets three notices: "Filed 2 claims", "claim writes stopped", "Not filed: a claim is unconfirmed".

**What should happen, and the source.** "every Approve files the chain (read back as pending) or says plainly why not" (`docs/pitches/waiver-claims.md`, Done means). The final state says "Not filed" while the chain is filed.

**Who notices, when.** Eric, within a minute, from the contradictory notices; the advice ("check the ESPN app") points him to the truth, but STOP-CLAIMS then stays until he removes it. The window is the length of one POST during a rollout, so this is rare.

**Severity.** Wrong report (no wrong write).

**Smallest fix.** Do not re-queue a card from `requeue_unfinished` that another live process is filing — simplest: at start only re-queue `approved` cards and `filing` cards older than the longest possible filing (the `answered_ms` is already stored), or hold a lock file in the state dir for the duration of `file_card`.

### Reproduction F4 — `/tmp/final/f4_two_service_processes.py`
```python
"""F4: a second service process (rolling update) re-queues the card while the first is inside its first claim POST."""
import sys
import test_autopilot_waiver_service as T
def P(*a): print("OUT", *a, file=sys.__stdout__)

def test_two_processes(tmp_path):
    a = T.Rig(tmp_path / "state", apply=True)
    a.open_card(); a.approve()
    ref = a.rec().ref
    b = T.Rig(a.state_dir, apply=True)                    # same state volume, same ESPN account
    b.e.created = a.e.created
    ran = []
    def b_starts():
        if not ran:
            ran.append(1); b.service.requeue_unfinished(); b.drain()
    a.e.on_post = b_starts
    a.drain()
    P("claims POSTed by A:", a.e.posts, "| by B:", b.e.posts)
    P("claims now pending at ESPN:", [(t.id, [i.player_id for i in t.items]) for t in a.e.created])
    P("card in the store:", a.store.get(ref).state, "-", a.store.get(ref).status_text)
    P("STOP-CLAIMS written:", (a.state_dir / "STOP-CLAIMS").exists())
    P("notices Eric got:", [t.splitlines()[0].split(": ", 1)[1][:90] for t in a.notify.texts + b.notify.texts])
```
Output:

```text
claims POSTed by A: [(17, 9101, 203), (17, 9102, 203)] | by B: []
claims now pending at ESPN: [('claim-1', [9101, 203]), ('claim-2', [9102, 203])]
card in the store: failed - Not filed: a claim is unconfirmed (check the ESPN app)
STOP-CLAIMS written: True
notices Eric got: ['Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Benchrb', 'claim writes stopped: 2026-12-29T17:00:00Z espn_davis_drive a claim is pending without an ', 'Not filed: a claim is unconfirmed (check the ESPN app)']
```

---

## Checked, holds

One line each; the outputs are in Appendix B. "Lineup" is `python -m audible.autopilot lineup` (`run.py`), "service" is `waiver_service.py`.

1. **Last fantasy week (17).** Lineup writes for tiers `WINNERS_BRACKET` and `NONE` (C1); the service posts its card and files after Approve (F-series rigs, C3). Holds.
2. **The week after it, no games left.** Lineup on Tue 2027-01-05 with no kickoff in 3 h: reads only the schedule, writes nothing (C1). Week 18 / matchup period 18 with no matchup item for Eric: lineup writes nothing and the service posts no card (C1, C3). Holds. (Week 18 *with* Eric's final still the current matchup period is F2.)
3. **A matchup period covering two NFL weeks.** Lineup in the second week (period 16 = weeks 16+17) writes with `scoringPeriodId 17`; `counted_weeks` gives `(16, 17)` for week 16 and `(17,)` for week 17, and drops a later week whose game is a consolation (C1, C3). Holds.
4. **Eliminated, consolation, third place, no matchup at all.** Tiers `LOSERS_CONSOLATION_LADDER`, `WINNERS_CONSOLATION_LADDER`, `LOSERS_BRACKET` and a missing matchup: lineup writes nothing, the service posts no card (C1, C3). Holds.
5. **NFL week 18 and the weeks after.** Idle after the last kickoff; no matchup item in week 18 is read-only (items 2 above). The conditional exception is F2.
6. **Kickoffs on Thursday, Saturday, Sunday morning, Christmas Day and New Year's Day, Eastern time.** The card's times render correctly in New York time (`Thu 8:15 PM EST`, `Sat 4:30 PM EST`, `Sun 9:30 AM EST`, `Fri 1:00 PM EST`, `Fri 12:00 AM EST`) (C3); lineup writes happen in each window and a New Year's Day run with the next kickoff over 3 h away writes nothing (C1). The lineup notice prints kickoffs as `Fri 01:15 UTC`: correct and labelled UTC, so not reported (style).
7. **A Sunday night game crossing the UTC date, and Thursday 2026-12-31 20:15 ET (= 2027-01-01 01:15Z), season 2026.** Both write once, read the season-2026 schedule once, and the run on 2027-01-01T00:05Z does not change season (C1). The ISO bucket for "once per text per week" is `iso2026-53` on 2026-12-31 through 2027-01-03 and `iso2027-01` on 2027-01-04 (C1). The daily log file is named by the UTC date, so the Thursday night run lands in `2027-01-01.jsonl` (cosmetic, not reported).
8. **A player ruled out after the claim was approved.** An Out add is skipped and the other add filed; an Out drop files nothing ("Ben Benchrb can't be dropped now") (C3). After the claims are filed nothing re-checks them or cancels one (`post_waiver_cancel` is not called by the service); no source promises that, so not reported.
9. **The STOP file appearing mid-pass.** F1.
10. **ESPN answering 401, 429, an empty body or half a payload between the write and the read-back.** Lineup: 401/403, 429, 500, an empty body, truncated JSON each set STOP at once ("... between the write and its read-back"), which `_apply`'s docstring says is intended; half the entries on the first read-back is retried and passes on the next read (C2). A 401/429/empty body on the write itself sets STOP (`write answered HTTP 401`, `write answer was not JSON`) (C2). Service: 401, 429, 500, empty body and a half-listed claim each use the 4 read-back attempts, then write STOP-CLAIMS and leave the card `failed` (C3). Holds as designed (safe end = write nothing more).
11. **Two passes overlapping.** Lineup: pass B inside pass A's POST — with ESPN assumed to refuse a stale from-slot with 409 (not verified), A writes STOP although the lineup is right (C2); by design ("any non-2xx stops"), and whether passes can overlap is Haven's CronJob concurrency setting, which is not in this repository. `waivers --apply-claims` overlap: one claim POST in total, the pending record written before the POST stops B (C4). Service: F4.
12. **A pod restart between posting a card and saving its state.** The record is saved as `posting` before the POST; after "relay got it, process died" the next pass re-posts the same ref, the relay answers duplicate, one card in the store (C3). Holds.
13. **A pod restart between filing a claim and saving it.** Died after the POST, before `mark_filed`: no second POST, card `failed` "a claim is unconfirmed", STOP-CLAIMS written. Died after the pending record, before the POST: nothing posted, same card text, no new card that week (C3). Never filed twice, never a second card. (The cost is a missed claim for that week, as designed: one card per week.)
14. **An answer arriving at the cutoff.** A tap 1 ms before the cutoff files; at the cutoff and 1 ms after it is refused and the card expires; approved at cutoff−1 ms with the filing thread reading the cutoff files nothing and says so (C3). Holds.
15. **Approve after a week-17 kickoff but before the cutoff.** The tap is acknowledged "Approved: filing" and the card then ends `failed` "week 17 is under way" with no POST (C3). The acknowledgement is the optimistic one the pitch specifies ([R8]); not reported.

---

## Appendix A — harness used by F2a and C1/C2 (`/tmp/final/h.py`, `/tmp/final/conftest.py`)

ESPN fakes for any week, built from the repository's own fixtures.

```python
"""Throwaway harness: ESPN fakes for any week, built from the repo's own fixtures. Never committed."""
from __future__ import annotations
import copy, json, sys
from datetime import datetime, UTC
from pathlib import Path
import httpx
sys.path.insert(0, "/work/tests/autopilot")
FIX = Path("/work/tests/fixtures/autopilot")
from autopilot_fakes import SWID_A, S2_A, RELAY_URL as RELAY  # the repo's own fixture values

def ms(y, mo, d, h=0, mi=0):
    return int(datetime(y, mo, d, h, mi, tzinfo=UTC).timestamp() * 1000)

def load(n): return json.loads((FIX / n).read_text())

class Esp:
    def __init__(self, *, week=16, mperiod=None, tier="NONE", mp_map=None, kick=None, kick_by_team=None,
                 lid="fixture", my=2):
        self.week = week
        self.mperiod = mperiod if mperiod is not None else week
        self.lid, self.my = lid, my
        lw = load("league_week.json")
        lw["status"]["latestScoringPeriod"] = week
        lw["status"]["currentMatchupPeriod"] = self.mperiod
        lw["scoringPeriodId"] = week
        if mp_map:
            lw["settings"]["scheduleSettings"] = {"matchupPeriods": {str(k): v for k, v in mp_map.items()}}
        sched = []
        if tier is not None:
            sched.append({"id": 1, "matchupPeriodId": self.mperiod, "playoffTierType": tier,
                          "home": {"teamId": my, "totalPoints": 0.0}, "away": {"teamId": 5, "totalPoints": 0.0}})
        lw["schedule"] = sched
        self.leaguew = lw
        r = load("roster.json")
        for t in r["teams"]:
            for e in t["roster"]["entries"]:
                for s in e["playerPoolEntry"]["player"]["stats"]:
                    if s["seasonId"] == 2026 and s["statSplitTypeId"] == 1 and s["scoringPeriodId"] == 16:
                        s["scoringPeriodId"] = week
        self.roster = r
        sc = load("pro_schedule.json")
        for t in sc["settings"]["proTeams"]:
            g = t["proGamesByScoringPeriod"]
            g.pop("15", None); g.pop("16", None)
            when = (kick_by_team or {}).get(t["id"], kick)
            if when is not None:
                g[str(week)] = [{"date": when, "scoringPeriodId": week}]
        self.sched = sc
        self.gets, self.posts, self.relay = [], [], []
        self.roster_reads = 0
        self.roster_script = {}   # nth mRoster read (1-based) -> callable(request)->Response
        self.write_script = []    # callables or Responses, popped per POST
        self.apply_writes = True
        self.on_post = None

    def mine(self):
        return next(t for t in self.roster["teams"] if t["id"] == 2)["roster"]["entries"]

    def edit(self, pid, *, status=..., slot=..., proj=...):
        e = next(e for e in self.mine() if e["playerId"] == pid)
        if slot is not ...: e["lineupSlotId"] = slot
        p = e["playerPoolEntry"]["player"]
        if status is not ...:
            if status is None: p.pop("injuryStatus", None)
            else: p["injuryStatus"] = status
        if proj is not ...:
            for s in p["stats"]:
                if (s["seasonId"], s["statSourceId"], s["statSplitTypeId"], s["scoringPeriodId"]) == (2026, 1, 1, self.week):
                    s["appliedTotal"] = proj
        return self

    def slots(self): return {e["playerId"]: e["lineupSlotId"] for e in self.mine()}

    def espn(self, request):
        u = request.url; cookie = request.headers.get("cookie", "")
        if u.host == "lm-api-writes.fantasy.espn.com":
            body = json.loads(request.content); self.posts.append(body)
            if self.on_post: self.on_post(body)
            if self.write_script:
                s = self.write_script.pop(0)
                r = s(request) if callable(s) else s
                if r is not None: return r
            if self.apply_writes:
                for it in body["items"]:
                    row = next(e for e in self.mine() if e["playerId"] == it["playerId"])
                    row["lineupSlotId"] = it["toLineupSlotId"]
            return httpx.Response(200, json={"id": "tx-1", "status": "EXECUTED"})
        views = u.params.get_list("view")
        if SWID_A not in cookie: return httpx.Response(401, json={})
        if u.path.endswith("/seasons/2026") and views == ["proTeamSchedules_wl"]:
            self.gets.append("schedule"); return httpx.Response(200, json=self.sched)
        if views == ["mRoster"]:
            self.roster_reads += 1; self.gets.append("roster")
            f = self.roster_script.get(self.roster_reads)
            if f:
                r = f(request)
                if r is not None: return r
            return httpx.Response(200, json=copy.deepcopy(self.roster))
        if views == ["mTeam", "mSettings", "mStatus", "mMatchupScore"]:
            self.gets.append("week"); return httpx.Response(200, json=copy.deepcopy(self.leaguew))
        return httpx.Response(599, text=f"unexpected {u}")

    def relay_h(self, request):
        self.relay.append(request.content.decode()); return httpx.Response(200)
    def news_h(self, request):
        return httpx.Response(200, json=load("news_empty.json"))

def run_lineup_on(esp, state, now, apply=True, league="espn_davis_drive"):
    from audible.autopilot.run import LineupOptions, run_lineup
    return run_lineup(LineupOptions(leagues=(league,), apply=apply, state_dir=state, now=now),
                      transport=httpx.MockTransport(esp.espn), news_transport=httpx.MockTransport(esp.news_h),
                      notify_transport=httpx.MockTransport(esp.relay_h), sleep=lambda s: None)
```
```python
import pytest, sys
sys.path.insert(0, "/tmp/repro")
from h import SWID_A, S2_A, RELAY
@pytest.fixture(autouse=True)
def cookies(monkeypatch):
    monkeypatch.setenv("ESPN_SWID", SWID_A); monkeypatch.setenv("ESPN_S2", S2_A)
    monkeypatch.setenv("AUDIBLE_NOTIFY_URL", RELAY)

@pytest.fixture(autouse=True)
def cookies_b(monkeypatch):
    from autopilot_fakes import SWID_B, S2_B
    monkeypatch.setenv("ESPN_SWID_ESPN2", SWID_B); monkeypatch.setenv("ESPN_S2_ESPN2", S2_B)
```

## Appendix B — outputs of the checks

Each file is in `/tmp/final/` and was run as shown in "How this was run".

### C1: `c1_lineup_calendar.py` — lineup across tiers, matchup periods, the week after, the clock

```text
C1 tier 'WINNERS_BRACKET': exit 0, lineup writes 1
C1 tier 'NONE': exit 0, lineup writes 1
C1 tier 'LOSERS_CONSOLATION_LADDER': exit 0, lineup writes 0
C1 tier 'WINNERS_CONSOLATION_LADDER': exit 0, lineup writes 0
C1 tier 'LOSERS_BRACKET': exit 0, lineup writes 0
C1 tier None: exit 0, lineup writes 0
C1 matchup period 16 = NFL weeks 16+17, run in week 17: exit 0, writes 1, scoringPeriodId [17]
C1 Tue 2027-01-05, no kickoff within 3 h: exit 0, writes 0, ESPN reads ['schedule']
C1 week 18 / matchup period 18, no matchup for Eric: exit 0, writes 0
C1 Thu night 2026-12-31 20:15 ET = 2027-01-01T01:15Z, run 2026-12-31T23:45Z: exit 0, writes 1, season-2026 schedule read 1x, log file ['2026-12-31.jsonl']
C1 same game, run 2027-01-01T00:05Z (UTC date already 2027): exit 0, writes 1, season-2026 schedule read 1x, log file ['2027-01-01.jsonl']
C1 Christmas Day Fri 2026-12-25 13:00 ET, run 16:20Z: exit 0, writes 1, season-2026 schedule read 1x, log file ['2026-12-25.jsonl']
C1 Saturday 2026-12-26 16:30 ET, run 20:00Z: exit 0, writes 1, season-2026 schedule read 1x, log file ['2026-12-26.jsonl']
C1 Sunday 13:00 ET, run 16:30Z: exit 0, writes 1, season-2026 schedule read 1x, log file ['2026-12-27.jsonl']
C1 Sunday night 20:20 ET = Mon 01:20Z, run Sun 23:55Z: exit 0, writes 1, season-2026 schedule read 1x, log file ['2026-12-27.jsonl']
C1 New Year's Day 2027-01-01 12:00Z, next kickoff Sat 21:30Z (more than 3 h): exit 0, writes 0, season-2026 schedule read 1x, log file []
C1 2026-12-31T23:59Z -> iso2026-53
C1 2027-01-01T00:05Z -> iso2026-53
C1 2027-01-03T23:59Z -> iso2026-53
C1 2027-01-04T00:05Z -> iso2027-01
```

### C2: `c2_lineup_faults.py` — ESPN faults around the lineup write; overlapping passes

```text
C2 read-back answered 401: exit 3, POSTs 1, roster reads 2, STOP: espn_davis_drive EspnAuthError between the write and its read-back
C2 read-back answered 429: exit 3, POSTs 1, roster reads 2, STOP: espn_davis_drive HTTPStatusError between the write and its read-back
C2 read-back answered 500: exit 3, POSTs 1, roster reads 2, STOP: espn_davis_drive HTTPStatusError between the write and its read-back
C2 read-back answered empty body: exit 3, POSTs 1, roster reads 2, STOP: espn_davis_drive JSONDecodeError between the write and its read-back
C2 read-back answered truncated JSON: exit 3, POSTs 1, roster reads 2, STOP: espn_davis_drive JSONDecodeError between the write and its read-back
C2 read-back answered half the entries, first read-back only: exit 0, POSTs 1, roster reads 3, STOP: None
C2 write answered 401: exit 3, POSTs 1, roster reads 1, STOP: espn_davis_drive write answered HTTP 401
C2 write answered 429: exit 3, POSTs 1, roster reads 1, STOP: espn_davis_drive write answered HTTP 429
C2 write answered empty body: exit 3, POSTs 1, roster reads 1, STOP: espn_davis_drive write answer was not JSON
C2 pass B exit: 0
C2 pass A exit 3, POSTs 2, STOP: espn_davis_drive write answered HTTP 409, final slots of 201/203: 20/2
```

### C3: `c3_service.py` — the waiver service: faults, restarts, cutoff, ruled out, tiers, weeks, Eastern times

```text
C3 claims read back with 401: POSTs 2, card failed, STOP-CLAIMS True, reads tried 4, text: Stopped: read-back never matched after 4 reads: EspnAuthError reading the claims
C3 claims read back with 429: POSTs 2, card failed, STOP-CLAIMS True, reads tried 4, text: Stopped: read-back never matched after 4 reads: HTTPStatusError reading the clai
C3 claims read back with 500: POSTs 2, card failed, STOP-CLAIMS True, reads tried 4, text: Stopped: read-back never matched after 4 reads: HTTPStatusError reading the clai
C3 claims read back with empty body: POSTs 2, card failed, STOP-CLAIMS True, reads tried 4, text: Stopped: read-back never matched after 4 reads: JSONDecodeError reading the clai
C3 claims read back with half the list: POSTs 2, card failed, STOP-CLAIMS True, reads tried 4, text: Stopped: read-back never matched after 4 reads: claim claim-2 is not listed (che
C3 claim POST answer http_500: POSTs 1, card failed, STOP-CLAIMS True, book [(9101, 'pending')]
C3 claim POST answer no_id: POSTs 1, card failed, STOP-CLAIMS True, book [(9101, 'pending')]
C3 claim POST answer raise: POSTs 1, card failed, STOP-CLAIMS True, book [(9101, 'pending')]
C3 died after POST, before the book was saved: ESPN POSTs before 1, after restart 0, card failed 'Not filed: a claim is unconfirmed (check the ESPN app)', STOP-CLAIMS True
C3 died after the pending record, before the POST: ESPN POSTs 0, card failed 'Not filed: a claim is unconfirmed (check the ESPN app)', cards this week 1, new Discord cards 0
C3 relay got the card, process died before 'posting -> open' (posting): relay received 2 POSTs with refs ['espn_davis_drive-w17-1-29976060'], cards in store 1, state now open
C3 tap at cutoff-1ms: answered 'Approved: filing', card filed, POSTs 2
C3 tap at cutoff: answered 'Not filed: past the cutoff', card expired, POSTs 0
C3 tap at cutoff+1ms: answered 'Not filed: past the cutoff', card expired, POSTs 0
C3 approved at cutoff-1ms, filing thread reads cutoff: answered 'Approved: filing', card failed 'Not filed: past the cutoff', POSTs 0
C3 first add ruled out after Approve: POSTs [(17, 9102, 203)], 'Filed 1 claims (pending): Bob Back; drop Ben Benchrb'
C3 drop ruled out after Approve: POSTs [], 'Not filed: Ben Benchrb can't be dropped now'
C3 first add ruled out AFTER the claims were filed: cancel calls [], card filed (nothing in the pitch or code re-checks a filed claim)
C3 approve after a week-17 kickoff, before the cutoff: answered 'Approved: filing', then card failed 'Not filed: week 17 is under way', POSTs 0
C3 matchup period 16 = NFL weeks 16+17, week 16: ((16, 17), 'WINNERS_BRACKET')
C3 same period, week 17: ((17,), 'WINNERS_BRACKET')
C3 one-week periods, week 16, final scheduled: ((16, 17), 'WINNERS_BRACKET')
C3 one-week periods, week 16, week-17 game is a consolation: ((16,), 'WINNERS_BRACKET')
C3 service, Eric's matchup tier LOSERS_CONSOLATION_LADDER: Discord cards 0
C3 service, Eric's matchup tier WINNERS_CONSOLATION_LADDER: Discord cards 0
C3 service, Eric's matchup tier NONE: Discord cards 1
C3 service, Eric's matchup tier no matchup: Discord cards 0
C3 service, week 18 / matchup period 18, no matchup item: Discord cards 0
C3 Thu night 2026-12-31 20:15 ET -> card shows 'Thu 8:15 PM EST'
C3 Sat 2026-12-26 16:30 ET -> card shows 'Sat 4:30 PM EST'
C3 Sun 09:30 ET -> card shows 'Sun 9:30 AM EST'
C3 Christmas Fri 13:00 ET -> card shows 'Fri 1:00 PM EST'
C3 SNF Sun 20:20 ET -> card shows 'Sun 8:20 PM EST'
C3 Fri 2027-01-01 00:00 ET -> card shows 'Fri 12:00 AM EST'
```

### C4: `c4_waivers_cli_overlap.py` — two `waivers --apply-claims` runs overlapping

```text
C4 pass B exit: 0
C4 pass A exit 0; claim POSTs in total: 1 (add, drop = [(9001, 304)])
```

### Source of the checks

#### `c1_lineup_calendar.py`

```python
"""Checked, holds: lineup run across the season-end calendar (tiers, matchup periods, week after, clock)."""
import sys, pytest
from datetime import datetime, UTC
from h import Esp, ms, run_lineup_on
from audible.autopilot.run import RunState
def P(*a): print("C1", *a, file=sys.__stdout__)

NOW17 = datetime(2026, 12, 31, 18, 30, tzinfo=UTC)          # 90 minutes before a 20:00Z kickoff
def mk(week=17, mperiod=17, tier="WINNERS_BRACKET", when=ms(2026, 12, 31, 20, 0), mp_map=None):
    esp = Esp(week=week, mperiod=mperiod, tier=tier, kick=when, mp_map=mp_map or {16: [16], 17: [17]})
    return esp.edit(201, status="OUT")

@pytest.mark.parametrize("tier", ["WINNERS_BRACKET", "NONE", "LOSERS_CONSOLATION_LADDER", "WINNERS_CONSOLATION_LADDER", "LOSERS_BRACKET", None])
def test_tiers(tmp_path, tier):
    esp = mk(tier=tier); rc = run_lineup_on(esp, tmp_path, NOW17)
    P(f"tier {tier!r}: exit {rc}, lineup writes {len(esp.posts)}")

def test_two_nfl_weeks_in_one_matchup_period(tmp_path):
    esp = mk(week=17, mperiod=16, mp_map={16: [16, 17]}); rc = run_lineup_on(esp, tmp_path, NOW17)
    P(f"matchup period 16 = NFL weeks 16+17, run in week 17: exit {rc}, writes {len(esp.posts)}, scoringPeriodId {[b['scoringPeriodId'] for b in esp.posts]}")

def test_week_after_the_last_game(tmp_path):
    esp = mk(); rc = run_lineup_on(esp, tmp_path, datetime(2027, 1, 5, 12, 0, tzinfo=UTC))
    P(f"Tue 2027-01-05, no kickoff within 3 h: exit {rc}, writes {len(esp.posts)}, ESPN reads {esp.gets}")

def test_week18_without_a_matchup_item(tmp_path):
    esp = Esp(week=18, mperiod=18, tier=None, kick=ms(2027, 1, 9, 21, 30)).edit(201, status="OUT")
    rc = run_lineup_on(esp, tmp_path, datetime(2027, 1, 9, 19, 0, tzinfo=UTC))
    P(f"week 18 / matchup period 18, no matchup for Eric: exit {rc}, writes {len(esp.posts)}")

@pytest.mark.parametrize("label,now,kick", [
    ("Thu night 2026-12-31 20:15 ET = 2027-01-01T01:15Z, run 2026-12-31T23:45Z", datetime(2026,12,31,23,45,tzinfo=UTC), ms(2027,1,1,1,15)),
    ("same game, run 2027-01-01T00:05Z (UTC date already 2027)", datetime(2027,1,1,0,5,tzinfo=UTC), ms(2027,1,1,1,15)),
    ("Christmas Day Fri 2026-12-25 13:00 ET, run 16:20Z", datetime(2026,12,25,16,20,tzinfo=UTC), ms(2026,12,25,18,0)),
    ("Saturday 2026-12-26 16:30 ET, run 20:00Z", datetime(2026,12,26,20,0,tzinfo=UTC), ms(2026,12,26,21,30)),
    ("Sunday 13:00 ET, run 16:30Z", datetime(2026,12,27,16,30,tzinfo=UTC), ms(2026,12,27,18,0)),
    ("Sunday night 20:20 ET = Mon 01:20Z, run Sun 23:55Z", datetime(2026,12,27,23,55,tzinfo=UTC), ms(2026,12,28,1,20)),
    ("New Year's Day 2027-01-01 12:00Z, next kickoff Sat 21:30Z (more than 3 h)", datetime(2027,1,1,12,0,tzinfo=UTC), ms(2027,1,2,21,30)),
])
def test_clock(tmp_path, label, now, kick):
    esp = Esp(week=16, tier="NONE", kick=kick, mp_map={16: [16]}).edit(201, status="OUT")
    rc = run_lineup_on(esp, tmp_path, now)
    logs = sorted(p.name for p in (tmp_path / "log").glob("*")) if (tmp_path / "log").exists() else []
    P(f"{label}: exit {rc}, writes {len(esp.posts)}, season-2026 schedule read {esp.gets.count('schedule')}x, log file {logs}")

def test_iso_week_bucket_around_new_year():
    class S: pass
    for t in (datetime(2026,12,31,23,59,tzinfo=UTC), datetime(2027,1,1,0,5,tzinfo=UTC), datetime(2027,1,3,23,59,tzinfo=UTC), datetime(2027,1,4,0,5,tzinfo=UTC)):
        s = S(); s.now = t; P(f"{t:%Y-%m-%dT%H:%MZ} -> {RunState.week_bucket(s, None)}")
```
#### `c2_lineup_faults.py`

```python
"""Checked, holds: ESPN misbehaving between the lineup write and its read-back, and on the write itself."""
import sys, json, copy, httpx, pytest
from datetime import datetime, UTC
from h import Esp, ms, run_lineup_on
def P(*a): print("C2", *a, file=sys.__stdout__)
NOW = datetime(2026, 12, 27, 16, 30, tzinfo=UTC)
def base(): return Esp(week=16, tier="NONE", kick=ms(2026, 12, 27, 18, 0), mp_map={16: [16]}).edit(201, status="OUT")
def stop(d): return (d / "STOP").read_text().splitlines()[0][21:] if (d / "STOP").exists() else None
def half(esp):  # a structurally valid answer holding only 7 of Eric's 15 entries
    r = copy.deepcopy(esp.roster); next(t for t in r["teams"] if t["id"] == 2)["roster"]["entries"][7:] = []
    return httpx.Response(200, json=r)
READBACK = {
  "401": lambda e: httpx.Response(401, json={}), "429": lambda e: httpx.Response(429, json={}),
  "500": lambda e: httpx.Response(500, text="boom"), "empty body": lambda e: httpx.Response(200, content=b""),
  "truncated JSON": lambda e: httpx.Response(200, content=json.dumps(e.roster).encode()[:2000]),
  "half the entries, first read-back only": half,
}
@pytest.mark.parametrize("name", list(READBACK))
def test_readback(tmp_path, name):
    esp = base(); esp.roster_script[2] = lambda req, n=name: READBACK[n](esp)   # read 1 = before the write, read 2 = first read-back
    rc = run_lineup_on(esp, tmp_path, NOW)
    P(f"read-back answered {name}: exit {rc}, POSTs {len(esp.posts)}, roster reads {esp.roster_reads}, STOP: {stop(tmp_path)}")

@pytest.mark.parametrize("name,resp", [("401", httpx.Response(401, json={})), ("429", httpx.Response(429, json={})), ("empty body", httpx.Response(200, content=b""))])
def test_write_answer(tmp_path, name, resp):
    esp = base(); esp.write_script = [resp]; esp.apply_writes = False
    rc = run_lineup_on(esp, tmp_path, NOW)
    P(f"write answered {name}: exit {rc}, POSTs {len(esp.posts)}, roster reads {esp.roster_reads}, STOP: {stop(tmp_path)}")

def test_overlapping_passes(tmp_path):
    """Pass B runs completely inside pass A's POST. ASSUMPTION (not verified): ESPN refuses a move whose from-slot is stale with 409."""
    esp = base()
    def stale(req):
        for it in json.loads(req.content)["items"]:
            if next(e for e in esp.mine() if e["playerId"] == it["playerId"])["lineupSlotId"] != it["fromLineupSlotId"]:
                return httpx.Response(409, json={})
    esp.write_script = [stale, stale]; done = []
    def b(body):
        if not done:
            done.append(1); d2 = tmp_path.parent / (tmp_path.name + "-B"); d2.mkdir()
            P("pass B exit:", run_lineup_on(esp, d2, NOW))
    esp.on_post = b
    rc = run_lineup_on(esp, tmp_path, NOW)
    P(f"pass A exit {rc}, POSTs {len(esp.posts)}, STOP: {stop(tmp_path)}, final slots of 201/203: {esp.slots()[201]}/{esp.slots()[203]}")
```
#### `c3_service.py`

```python
"""Checked, holds: the waiver service across faults, restarts, the cutoff, tiers and weeks."""
import sys, json, httpx, pytest, threading
import test_autopilot_waiver_service as T
from test_autopilot_waiver_service import ADD1, ADD2, DROP, NOW, PROCESS, CUTOFF, HOUR, DAY, WEEK
from audible.adapters.espn import EspnAuthError, parse_league_week
from audible.autopilot.waiver_inputs import counted_weeks
from audible.autopilot.waiver_card import format_time
def P(*a): print("C3", *a, file=sys.__stdout__)
def approved(tmp_path, name="s"):
    rig = T.Rig(tmp_path / name, apply=True); rig.open_card(); rig.approve(); return rig

@pytest.mark.parametrize("mode", ["401", "429", "500", "empty body", "half the list"])
def test_faults_between_claim_and_readback(tmp_path, mode):
    rig = approved(tmp_path); orig = rig.e.get_transactions
    def faulty(config, period):
        if rig.e.created:
            if mode == "401": raise EspnAuthError("401")
            if mode in ("429", "500"): raise httpx.HTTPStatusError(mode, request=httpx.Request("GET", "http://x"), response=httpx.Response(int(mode)))
            if mode == "empty body": raise json.JSONDecodeError("Expecting value", "", 0)
            return tuple(t for t in orig(config, period) if t.id != rig.e.created[1].id)
        return orig(config, period)
    rig.e.get_transactions = faulty; rig.drain(); rec = rig.rec()
    P(f"claims read back with {mode}: POSTs {len(rig.e.posts)}, card {rec.state}, STOP-CLAIMS {(rig.state_dir/'STOP-CLAIMS').exists()}, reads tried {len(rig.sleeps)}, text: {rec.status_text[:80]}")

def test_claim_post_answers(tmp_path):
    for mode in ("http_500", "no_id", "raise"):
        rig = T.Rig(tmp_path / mode, apply=True); rig.open_card(); rig.approve(); rig.e.claim_mode = mode; rig.drain()
        P(f"claim POST answer {mode}: POSTs {len(rig.e.posts)}, card {rig.rec().state}, STOP-CLAIMS {(rig.state_dir/'STOP-CLAIMS').exists()}, book {[(r.add, r.state) for r in rig.book().records]}")

class Died(BaseException): ...
def test_restart_after_post_before_book_save(tmp_path):
    rig = approved(tmp_path); ref = rig.rec().ref; orig = rig.e.post_waiver_claim
    def post(*a):
        orig(*a); raise Died()                # ESPN got it, the process dies before mark_filed
    rig.e.post_waiver_claim = post
    with pytest.raises(Died): rig.drain()
    b = T.Rig(rig.state_dir, apply=True); b.e.created = list(rig.e.created); b.service.requeue_unfinished(); b.drain()
    P(f"died after POST, before the book was saved: ESPN POSTs before {len(rig.e.posts)}, after restart {len(b.e.posts)}, card {b.store.get(ref).state} '{b.store.get(ref).status_text}', STOP-CLAIMS {(rig.state_dir/'STOP-CLAIMS').exists()}")

def test_restart_between_pending_record_and_post(tmp_path):
    rig = approved(tmp_path); ref = rig.rec().ref
    def post(*a): raise Died()
    rig.e.post_waiver_claim = post
    with pytest.raises(Died): rig.drain()
    b = T.Rig(rig.state_dir, apply=True); b.service.requeue_unfinished(); b.drain(); b.pass_()
    P(f"died after the pending record, before the POST: ESPN POSTs {len(rig.e.posts) + len(b.e.posts)}, card {b.store.get(ref).state} '{b.store.get(ref).status_text}', cards this week {len(b.store.records(T.DAVIS, WEEK))}, new Discord cards {len(b.relay.posts)}")

def test_restart_after_card_post_before_save(tmp_path):
    rig = T.Rig(tmp_path / "s", apply=True); rig.relay.post_script = ["land_then_timeout"]; rig.pass_()
    before = rig.rec().state
    b = T.Rig(rig.state_dir, apply=True); b.service.relay._transport = httpx.MockTransport(rig.relay.handler); b.pass_()
    P(f"relay got the card, process died before 'posting -> open' ({before}): relay received {len(rig.relay.posts)} POSTs with refs {sorted({p['ref'] for p in rig.relay.posts})}, cards in store {len(b.store.records(T.DAVIS, WEEK))}, state now {b.rec().state}")

def test_answer_at_the_cutoff(tmp_path):
    for label, t in (("cutoff-1ms", CUTOFF - 1), ("cutoff", CUTOFF), ("cutoff+1ms", CUTOFF + 1)):
        rig = T.Rig(tmp_path / label, apply=True); rig.open_card(); rig.clock.ms = t; out = rig.approve()["text"]; rig.drain()
        P(f"tap at {label}: answered '{out}', card {rig.rec().state}, POSTs {len(rig.e.posts)}")
    rig = T.Rig(tmp_path / "split", apply=True); rig.open_card(); rig.clock.ms = CUTOFF - 1; out = rig.approve()["text"]; rig.clock.ms = CUTOFF; rig.drain()
    P(f"approved at cutoff-1ms, filing thread reads cutoff: answered '{out}', card {rig.rec().state} '{rig.rec().status_text}', POSTs {len(rig.e.posts)}")

def test_ruled_out_after_approval(tmp_path):
    rig = approved(tmp_path, "a")
    next(a for a in rig.e.fa_payload["players"] if a["id"] == ADD1)["player"]["injuryStatus"] = "OUT"; rig.drain()
    P(f"first add ruled out after Approve: POSTs {rig.e.posts}, '{rig.rec().status_text}'")
    rig = approved(tmp_path, "b")
    next(e for e in rig.e._mine() if e["playerId"] == DROP)["playerPoolEntry"]["player"]["injuryStatus"] = "OUT"; rig.drain()
    P(f"drop ruled out after Approve: POSTs {rig.e.posts}, '{rig.rec().status_text}'")
    rig = approved(tmp_path, "c"); rig.drain()
    next(a for a in rig.e.fa_payload["players"] if a["id"] == ADD1)["player"]["injuryStatus"] = "OUT"; rig.clock.ms = NOW + 2 * HOUR; rig.pass_()
    P(f"first add ruled out AFTER the claims were filed: cancel calls {[c for c in rig.e.calls if 'cancel' in c]}, card {rig.rec().state} (nothing in the pitch or code re-checks a filed claim)")

def test_approve_after_the_thursday_kickoff(tmp_path):
    rig = T.Rig(tmp_path / "s", apply=True); rig.open_card()
    rig.set_kickoff(NOW + HOUR); rig.clock.ms = NOW + 2 * HOUR          # a week-17 game has started; the card's cutoff is still 11 h away
    out = rig.approve()["text"]; rig.drain()
    P(f"approve after a week-17 kickoff, before the cutoff: answered '{out}', then card {rig.rec().state} '{rig.rec().status_text}', POSTs {len(rig.e.posts)}")

def lw(status, mp, sched):
    return parse_league_week({"status": {"latestScoringPeriod": status[0], "currentMatchupPeriod": status[1]},
        "settings": {"scheduleSettings": {"matchupPeriods": {str(k): v for k, v in mp.items()}}, "rosterSettings": {"lineupSlotCounts": {"0": 1}}},
        "teams": [], "schedule": [{"matchupPeriodId": p, "playoffTierType": t, "home": {"teamId": 1}, "away": {"teamId": 2}} for p, t in sched]})
def test_counted_weeks():
    P("matchup period 16 = NFL weeks 16+17, week 16:", counted_weeks(None, lw((16, 16), {15: [15], 16: [16, 17]}, [(16, "WINNERS_BRACKET")]), 1, 16))
    P("same period, week 17:", counted_weeks(None, lw((17, 16), {15: [15], 16: [16, 17]}, [(16, "WINNERS_BRACKET")]), 1, 17))
    P("one-week periods, week 16, final scheduled:", counted_weeks(None, lw((16, 16), {16: [16], 17: [17]}, [(16, "WINNERS_BRACKET"), (17, "WINNERS_BRACKET")]), 1, 16))
    P("one-week periods, week 16, week-17 game is a consolation:", counted_weeks(None, lw((16, 16), {16: [16], 17: [17]}, [(16, "WINNERS_BRACKET"), (17, "LOSERS_CONSOLATION_LADDER")]), 1, 16))

@pytest.mark.parametrize("tier", ["LOSERS_CONSOLATION_LADDER", "WINNERS_CONSOLATION_LADDER", "NONE", "no matchup"])
def test_service_tiers(tmp_path, tier):
    rig = T.Rig(tmp_path / "s", apply=True)
    if tier == "no matchup":
        rig.e.week_payload["schedule"] = [i for i in rig.e.week_payload["schedule"] if not (i["matchupPeriodId"] == 17 and T.ME in (i["home"]["teamId"], i["away"]["teamId"]))]
    else:
        rig.e.set_tier(tier)
    rig.pass_()
    P(f"service, Eric's matchup tier {tier}: Discord cards {len(rig.relay.posts)}")

def test_week18_with_no_matchup(tmp_path, monkeypatch):
    rig = T.Rig(tmp_path / "s", apply=True); monkeypatch.setattr(T, "WEEK", 18)
    rig.e.week_payload["status"].update(latestScoringPeriod=18, currentMatchupPeriod=18)
    rig.pass_(); P(f"service, week 18 / matchup period 18, no matchup item: Discord cards {len(rig.relay.posts)}")

def test_times_in_eastern():
    from h import ms
    for label, t in [("Thu night 2026-12-31 20:15 ET", ms(2027,1,1,1,15)), ("Sat 2026-12-26 16:30 ET", ms(2026,12,26,21,30)),
                     ("Sun 09:30 ET", ms(2026,12,27,14,30)), ("Christmas Fri 13:00 ET", ms(2026,12,25,18,0)),
                     ("SNF Sun 20:20 ET", ms(2026,12,28,1,20)), ("Fri 2027-01-01 00:00 ET", ms(2027,1,1,5,0))]:
        P(f"{label} -> card shows '{format_time(t)}'")
```
#### `c4_waivers_cli_overlap.py`

```python
"""Checked, holds: two `waivers --apply-claims` processes overlapping (the older CLI path)."""
import sys
from autopilot_fakes import Net, make_league, SWID_A, NOW
from audible.autopilot.waiver_run import WaiverOptions, run_waivers
def P(*a): print("C4", *a, file=sys.__stdout__)
def test_overlap(tmp_path, monkeypatch):
    import audible.autopilot.waiver_run as mod
    real = mod.load_all_leagues       # swap the real league id for a made-up one
    monkeypatch.setattr(mod, "load_all_leagues", lambda: {k: (c.model_copy(update={"league_id": "1111"}) if k == "espn_davis_drive" else c) for k, c in real().items()})
    net = Net({"1111": make_league("1111", swid=SWID_A)}); n = []
    opts = WaiverOptions(leagues=("espn_davis_drive",), apply_claims=True, state_dir=tmp_path, now=NOW)
    def b():
        if not n:
            n.append(1); P("pass B exit:", run_waivers(opts, transport=net.espn, notify_transport=net.relay_transport))
    net.on_post = b
    rc = run_waivers(opts, transport=net.espn, notify_transport=net.relay_transport)
    P(f"pass A exit {rc}; claim POSTs in total: {len(net.posts)} (add, drop = {[(x['items'][0]['playerId'], x['items'][1]['playerId']) for _, x in net.posts]})")
```
