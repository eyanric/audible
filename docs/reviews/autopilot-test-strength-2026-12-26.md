# Do the autopilot's tests bite? (2026-12-26)

**Commit reviewed: `780c0bc3b79d7bf534fa53b349b031122dd732d8`** (`780c0bc`, branch `lanes/q21085`, `refs/lanes/base`). Nothing was fixed and no test was added to the repository; every break and every test below was made in throw-away copies of the repository under `/tmp`. No ESPN, Discord or other service was contacted (the fakes of `tests/autopilot/` stood in for all of them). League names, ids, people and claims in this file are the fixtures' invented ones or placeholders (`league_a`, `league_b`, "the owner").

## Result

**287 deliberate breaks, one at a time, in seven groups.** 231 turned the suite red, 4 were found only because a test hung until the time limit, and **52 stayed green under the whole suite**. Of those, **34 are confirmed gaps** (the break changes an answer, an action or a message on an input that can happen, and a short test that passes on today's code fails on the break) and 18 change nothing anyone can see (listed with the reason).

**Findings in the code as it is: none.** No input I tried made today's code disagree with its docstrings, the pitch or the earlier reviews; all 34 gaps are in what the tests check, not in what the code does. (If a defect had turned up it would stand here, first.)

| group | breaks | red | hung | green: gap | green: no visible change |
|---|---:|---:|---:|---:|---:|
| 1. waiver_service.py | 41 | 27 | 0 | 12 | 2 |
| 2. waivers.py and waiver_run.py | 53 | 40 | 0 | 9 | 4 |
| 3. chain.py and waiver_inputs.py | 46 | 43 | 0 | 2 | 1 |
| 4. lineup.py and run.py | 42 | 36 | 0 | 4 | 2 |
| 5. waiver_card.py, news_factor.py, projection_history.py | 36 | 30 | 1 | 3 | 2 |
| 6. the ESPN adapter (`adapters/espn.py`, `draft/sync.py:espn_my_team_id`) | 48 | 43 | 0 | 1 | 4 |
| 7. cli.py (and the options/defaults it feeds) | 21 | 12 | 3 | 3 | 3 |
| **all** | **287** | **231** | **4** | **34** | **18** |

Reading guide. Severity classes are the brief's: *wrong action* (something is written that should not be), *missed action* (something that should be written is not), *wrong report* (a notice, card or log says something false), *cosmetic*. Worst first within each class.

| # | severity | break | one line |
|---|---|---|---|
| F-01 | wrong action | G7-12 | `serve()` hands `apply_claims=True` to the service, and no test notices |
| F-02 | wrong action | G1-41 | Any button value that is not `deny` is treated as Approve |
| F-03 | wrong action | G4-17 | A starter whose pro team is not in the schedule stays in the lineup |
| F-04 | wrong action | G1-06 | After a restart a claim `pending` without an id no longer stops the rest of the chain |
| F-05 | wrong action | G7-17 | `waiver-service` may run without `--state-dir` |
| F-06 | wrong action | G5-26 | A teammate ranked level with the add counts as "ahead" of him |
| F-07 | wrong action | G1-10 | Filing at the very millisecond of the cutoff is allowed |
| F-08 | wrong action | G2-09 | A waiver add whose game starts this very millisecond is still an add |
| F-09 | missed action | G1-34 | The filing rebuild lets adds the owner never saw push an approved add out of the chain |
| F-10 | missed action | G4-35 | Projection-only moves wait for the LATEST moved kickoff instead of the earliest |
| F-11 | missed action | G1-19 | A drop pick whose new chain is already past its cutoff is accepted, and the next Approve expires the card |
| F-12 | missed action | G3-41 | An add that clears the 3.00 bar only with the role factor is never given the factor |
| F-13 | missed action | G2-13 | `hundredths()` truncating instead of rounding drops a gain of exactly 3.00 (CLI waivers path) |
| F-14 | missed action | G2-15 | The CLI waiver run could refuse week 17, the last fantasy week, and no test would say |
| F-15 | missed action | G4-09 | A lineup gain of exactly 0.5 point is dropped as noise |
| F-16 | wrong report | G2-30 | The read-back accepts a claim ESPN lists as EXECUTED or FAILED |
| F-17 | wrong report | G5-01 | The card may print the wrong deadline |
| F-18 | wrong report | G2-47 | The read-back checks only the first filed claim |
| F-19 | wrong report | G1-25 | An exception after a claim left no longer writes STOP-CLAIMS |
| F-20 | wrong report | G2-51 | The read-back may look at the wrong week and the fake would never tell |
| F-21 | wrong report | G2-52 | Outcomes are read from the wrong week; the outcome log stays empty |
| F-22 | wrong report | G2-31 | The read-back accepts a claim that adds somebody else |
| F-23 | wrong report | G1-13 | STOP is not checked when filing starts; STOP-CLAIMS is written and a different reason is shown |
| F-24 | wrong report | G4-31 | After a lineup STOP the next league is still read and noticed |
| F-25 | wrong report | G1-40 | The card offers an add that a claim already holds this week |
| F-26 | wrong report | G1-26 | Filed ids are not saved after each claim; an exception after the first loses them |
| F-27 | wrong report | G5-39 | Readings are not kept in time order; the history's one promise is untested |
| F-28 | wrong report | G3-38 | A cancelled or failed claim makes a team look "active" |
| F-29 | wrong report | G7-24 | `/healthz` may claim that a dry-run service files claims |
| F-30 | wrong report | G1-27 | STOP-CLAIMS keeps the last cause, not the first |
| F-31 | cosmetic | G1-32 | A tap on a card the owner denied raises instead of saying "Closed" |
| F-32 | cosmetic | G1-29 | A duplicate queue entry re-runs a finished card |
| F-33 | cosmetic | G2-40 | Outcome rows are logged before the waivers have run |
| F-34 | cosmetic | G6-20 | `parse_free_agents` counts a non-available item as read |

### Rules a decision or the pitch names, and how many breaks hit each

| rule | breaks |
|---|---|
| Nothing is filed without his tap on that very claim | 13: G1-02, G1-03, G1-17, G1-18, G1-31, G1-32, G1-33, G1-34, G1-35, G1-36, G1-38, G1-41, G5-08 |
| Nothing is filed without `--apply-claims` | 16: G1-04, G1-28, G2-18, G7-01, G7-02, G7-03, G7-04, G7-05, G7-06, G7-07, G7-08, G7-09, G7-10, G7-11, G7-12, G7-24 |
| Nothing is filed after its deadline | 10: G1-01, G1-08, G1-09, G1-10, G1-11, G1-19, G3-21, G3-22, G5-01, G5-12 |
| Nothing is filed twice | 8: G1-05, G1-06, G1-20, G1-29, G1-35, G1-39, G2-20, G2-21 |
| Nothing is filed with STOP / STOP-CLAIMS there | 10: G1-12, G1-13, G1-14, G1-15, G4-18, G4-19, G4-20, G4-31, G4-38, G2-19 |
| The drop he picked is the drop filed | 7: G1-02, G1-17, G1-18, G1-30, G1-19, G3-08, G5-05 |
| What a restart remembers | 9: G1-06, G1-20, G1-21, G1-37, G1-40, G2-42, G5-12, G5-13, G5-14 |
| Who may be dropped | 8: G2-05, G2-06, G2-07, G2-08, G2-14, G3-08, G3-26, G3-44 |
| The chain: order, shared drop, depth, chance, cutoff | 13: G3-06, G3-07, G3-09, G3-10, G3-11, G3-12, G3-13, G3-14, G3-15, G3-20, G3-21, G3-22, G5-08 |
| Read after the write (by id, drop, add, status, week) | 10: G1-30, G2-29, G2-30, G2-31, G2-32, G2-33, G2-34, G2-47, G2-48, G2-51 |
| Lineup guard: locked / out / bye / doubtful / slots | 14: G4-01, G4-02, G4-03, G4-04, G4-05, G4-06, G4-07, G4-08, G4-10, G4-11, G4-12, G4-17, G4-40, G4-41 |
| Last week (17) and the weeks after | 6: G2-15, G3-30, G3-33, G4-24, G4-25, G1-22 |
| Body of each write, league and season it goes to | 16: G6-01, G6-02, G6-03, G6-04, G6-05, G6-06, G6-07, G6-08, G6-09, G6-11, G6-12, G6-13, G6-14, G6-48, G6-49, G6-50 |

## How this was run

- Untouched checkout: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --extra nflverse` (the only network use), then `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs`: **1639 passed, 147 skipped, 1 xfailed in 114.6 s** (the skips are the browser tests: no Chromium here). `git status` empty before and after.
- Four copies of the repository (`/tmp/mut/w1..w4`, sources and tests only, each with a `git init` + `git add` so `tests/test_linux_ports.py`, which runs `git ls-files`, can pass; the first six "caught" breaks were that test failing on a copy without `.git` and were re-run). The checkout's `.venv` was used with `PYTHONPATH=<copy>/src` and `PYTHONDONTWRITEBYTECODE=1`, `__pycache__` removed after each break so a stale `.pyc` cannot hide one. Untouched copy: **528 passed in 22.8 s** on the near set below, **1639 passed, 147 skipped, 1 xfailed in 106.6 s** on the whole suite.
- Obvious break first (M000: `now >= cutoff` made unreachable in the Approve callback): red at once, `test_autopilot_waiver_service.py::test_approve_after_cutoff_refused`.
- Each break is one small textual change, applied by a script that checks the old text occurs exactly once, runs the *near* set (`tests/autopilot` and the four `tests/test_espn*.py`: 528 tests, the relevant files first, `-x`), restores the file and checks its hash. A break that stays green is run against the **whole suite** (`tests`) before it counts. Limits: 240 s near, 480 s whole; a timeout kills the process group of the pytest it started by its saved id. At most three test workers ran at a time (one extra for a few seconds while a gap test was written).
- Whole-suite spot check with the summary line printed, for three of the green breaks (G1-41, G2-30, G4-17): `1639 passed, 147 skipped, 1 xfailed` each (179-181 s), exit 0, the untouched count. A break does not change collection, so every green break below has that same line.
- A gap test is a short test in a scratch copy (`tests/autopilot/test_gap_*.py`, using the repository's own `make_rig`, `Rig`, `Net` and `make_net` fixtures): it passes on today's code (all 35 together: pass) and fails on the break (checked one by one by `gapcheck.py`).
- Fuzz, for the one break whose reason is an argument (G4-13): 3 x 8 000 random rosters from the brute-force test's own generator, the solver with and without the break: 0 differences.

### What the gaps have in common (for the job that adds the tests)

1. **The line that wires a flag, not the flag.** `serve()`, `--state-dir`, the `/healthz` body, the button dispatch: tests replace the neighbour (`serve` stubbed, `WaiverService` built by hand) or drive only the values the card sends (F-01, F-02, F-05, F-29).
2. **A boundary one step from the tested one.** Exactly 3.00, exactly 0.5, `kickoff == now`, `now == cutoff`, equal depth ranks (F-06, F-07, F-08, F-13, F-15).
3. **Fakes that ignore an argument.** `FakeEspn.get_transactions` answers every period alike, and its `executed` listing never reaches the read-back (F-16, F-20, F-21).
4. **Paths only an exception or a restart reaches.** `file_card`'s `except`, a record `pending` without an id, a second STOP-CLAIMS cause, a tap on a denied card (F-04, F-19, F-26, F-30, F-31).
5. **Inputs the fixtures never build.** A starter on pro team 0, projection-only moves with two kickoffs, a better add between card and filing, a chain with differently dated links (F-03, F-09, F-10, F-11, F-17).

## Gaps, worst first

Each entry: where; the break as a diff; the input; what the code as it is does and what the broken code does; who would notice and when; the run that stayed green; the test. Line numbers are in commit `780c0bc`. "Observed" marks an output copied from the failing test run.

### F-01. `serve()` hands `apply_claims=True` to the service, and no test notices — wrong action

**Break G7-12** — `src/audible/autopilot/waiver_service.py:1436`

```diff
-apply_claims=options.apply_claims,
+apply_claims=True,
```
- **Input.** `waiver-service --league <a> --state-dir <dir>` started WITHOUT `--apply-claims` (the dry run the pitch demands before go-live). `cli.main` builds `ServiceOptions(apply_claims=False)`; `serve()` copies it into `WaiverService(...)`.
- **Code as it is.** `GET /healthz` answers `"apply_claims": false`; an Approve tap answers `Approved (dry run): nothing will be filed` and the card ends `failed: Dry run: nothing filed`.
- **With the break.** `GET /healthz` answers `"apply_claims": true` (observed). The same flag decides the Approve text (`waiver_service.py:906`) and the first guard of `_file` (`waiver_service.py:1000`); a service built with `apply_claims=True` is what the existing tests show filing after Approve (not re-run end to end through `serve()`).
- **Who notices, when.** Nobody, until a claim is filed in a run meant to write nothing; the first Approve tap of the dry run (gate G2 of the pitch) would be the first sign.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.7 s; whole suite: exit 0 in 147.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `test_cli_passes_options_to_the_service` replaces `serve` with a stub, so `serve()`'s own line is never run; the `WaiverService` tests build the service directly with the flag they want.
- **Test** (`test_gap_e.py`; passes on the code as it is, fails on G7-12):

```python
def test_gap_serve_passes_the_dry_run_default_on_to_the_service(tmp_path, monkeypatch):
    """G7-12: `waiver-service` without --apply-claims is a dry run; serve() must say so."""
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app))
    monkeypatch.setattr(ws.WaiverService, "start", lambda self: None)
    monkeypatch.setattr(ws.WaiverService, "stop", lambda self: None)
    code = ws.serve(ws.ServiceOptions(leagues=(LEAGUE_A,), state_dir=tmp_path / "s"),
                    environ={"AUDIBLE_PROMPT_URL": PROMPT})
    assert code == 0
    assert TestClient(seen["app"]).get("/healthz").json()["apply_claims"] is False
```

### F-02. Any button value that is not `deny` is treated as Approve — wrong action

**Break G1-41** — `src/audible/autopilot/waiver_service.py:854`

```diff
-if tap.value == APPROVE:
+if tap.value != DENY:
```
- **Input.** A tap `{value: "maybe", kind: "button", selected: <the card's drop id>}` on an open card (a stale card from another build, a hand-made POST to `/answer`, a relay that adds a button).
- **Code as it is.** `{"text": "Not saved: unknown button"}`; the card stays `open`; the filing queue is empty.
- **With the break.** `{"text": "Approved: filing"}`; the card is `approved` and queued; with `--apply-claims` the chain is filed.
- **Who notices, when.** Nobody at the time: the owner sees a filed claim he never approved, after the cutoff, in the ESPN app or in the notice "claim filed".
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 20.6 s; whole suite: exit 0 in 107.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The pitch's first rule is that nothing is filed without a tap on that very claim. `_answer_locked` has four exits (select, deny, approve, unknown); the tests drive only the first three.
- **Test** (`test_gap_i.py`; passes on the code as it is, fails on G1-41):

```python
def test_gap_a_button_value_that_is_not_approve_files_nothing(make_rig):
    """G1-41: a tap whose value is neither 'approve' nor 'deny' (a stale card, a new button) is refused."""
    rig = make_rig(apply=True)
    rec = rig.open_card()
    out = rig.tap(rec.ref, "maybe", selected=str(rec.drop_id))
    assert out["text"] == "Not saved: unknown button", out
    assert rig.rec().state == OPEN and rig.service.filing_queue.empty()
```

### F-03. A starter whose pro team is not in the schedule stays in the lineup — wrong action

**Break G4-17** — `src/audible/autopilot/lineup.py:211`

```diff
-kick = {e.player_id: kickoffs.get(e.pro_team_id) for e in roster}
+kick = {e.player_id: kickoffs.get(e.pro_team_id, 1) for e in roster}
```
- **Input.** A rostered starter (WR, id 301) with `proTeamId 0` (a released player ESPN still lists; the code's own comment calls proTeamId 0 "a free agent"). The week's kickoff table has no entry for team 0.
- **Code as it is.** `moves` = `{301: (4, 20)}`: he is read as a bye and benched.
- **With the break.** `moves` = `{}`; `locked` = `{301}`: the missing team reads as kickoff 1 ms after the epoch, a game long over, so he is "locked" and never moves.
- **Who notices, when.** The owner, at the end of the week, as a starter who scored 0 with a healthy bench behind him. No notice is sent.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 44.2 s; whole suite: exit 0 in 198.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Every bye test passes an explicit `None`; none leaves the team out of the table, which `solve_lineup`'s docstring says reads as a bye.
- **Test** (`test_gap_b.py`; passes on the code as it is, fails on G4-17):

```python
def moved(result):
    return {m.player_id: (m.from_slot, m.to_slot) for m in result.moves}

def test_gap_a_starter_whose_pro_team_is_not_in_the_schedule_is_benched():
    """G4-17: a rostered player whose pro team the schedule does not know (proTeamId 0, a released
    player) has no game: the guard reads it as a bye and benches him."""
    roster = base_roster()
    table = kickoffs_for(roster)
    roster = replace(roster, 301, pro_team_id=0)  # not in the table
    result = solve(roster, table)
    assert moved(result).get(301) == (4, 20), (moved(result), result.locked)
```

### F-04. After a restart a claim `pending` without an id no longer stops the rest of the chain — wrong action

**Break G1-06** — `src/audible/autopilot/waiver_service.py:1037`

```diff
-if book.pending_without_id(key, week):
+if False:
```
- **Input.** The process died after `add_pending_link` wrote claim 1 and before ESPN's answer was read; the card is `filing`; the restart re-queues it. Claim 2 is not in the book.
- **Code as it is.** No POST; the card is `failed`; `STOP-CLAIMS` exists.
- **With the break.** One POST (week 17, add 9102, drop 203): claim 2 goes out while claim 1 is unconfirmed, and no `STOP-CLAIMS` is written.
- **Who notices, when.** The owner, in the ESPN app, as a claim he cannot tie to a notice. Low harm: both claims share one drop, so at most one lands.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.4 s; whole suite: exit 0 in 128.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The restart test (`test_restart_resumes_never_refiles`) seeds a FILED record with an id; the pending-no-id record is only produced by a POST failing in the same process.
- **Test** (`test_gap_f.py`; passes on the code as it is, fails on G1-06):

```python
def test_gap_a_claim_pending_without_an_id_after_a_restart_stops_the_card(make_rig):
    """G1-06: the process died between writing claim 1 as pending and learning its id. Whether it went
    out is unknown: nothing more may be filed (the book says 'pending, no id'), STOP-CLAIMS is written."""
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.approve()
    rig.book().add_pending_link(LEAGUE_A, WEEK, ADD1, "Adam Add", DROP, "Ben Benchrb", 600, "2026-12-29T17:00:00Z")
    rig.store.transition(rec.ref, FILING)
    rig2 = make_rig(apply=True, state_dir=rig.state_dir)
    rig2.service.requeue_unfinished()
    rig2.drain()
    assert rig2.e.posts == [], rig2.e.posts
    assert (rig2.state_dir / "STOP-CLAIMS").exists()
    assert rig2.rec().state == FAILED
```

### F-05. `waiver-service` may run without `--state-dir` — wrong action

**Break G7-17** — `src/audible/autopilot/cli.py:109`

```diff
-"--state-dir", type=Path, required=True, metavar="DIR",
+"--state-dir", type=Path, default=Path("autopilot-state"), metavar="DIR",
```
- **Input.** `python -m audible.autopilot waiver-service --league <a>` (the argument forgotten in a manifest).
- **Code as it is.** argparse exits 2: `the following arguments are required: --state-dir`.
- **With the break.** The parser accepts it and the service runs on `./autopilot-state`: not the volume that holds `STOP`, `STOP-CLAIMS`, `claims.json` and `waiver-cards.json`. A STOP written there is not seen, the claims book is empty, the card store forgets every card.
- **Who notices, when.** Nobody; the service looks healthy.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 20.7 s; whole suite: exit 0 in 108.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The lineup and waivers parsers have a default state dir by design; only the service must not.
- **Test** (`test_gap_e.py`; passes on the code as it is, fails on G7-17):

```python
def test_gap_the_service_needs_a_state_dir():
    """G7-17: `waiver-service` without --state-dir must be refused (STOP and the card store live there)."""
    from audible.autopilot import cli
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["waiver-service", "--league", "x"])
    assert exc.value.code == 2
```

### F-06. A teammate ranked level with the add counts as "ahead" of him — wrong action

**Break G5-26** — `src/audible/autopilot/news_factor.py:123`

```diff
-if row.team != add_row.team or row.pos_abb != pos_abb or row.pos_rank >= add_row.pos_rank:
+if row.team != add_row.team or row.pos_abb != pos_abb or row.pos_rank > add_row.pos_rank:
```
- **Input.** Depth chart rows on one team and position: STAR rank 1, SECOND rank 2, the add rank 2.
- **Code as it is.** `depth_ahead(...)` = `(STAR,)`.
- **With the break.** `(STAR, SECOND)`: if SECOND is out, the add gets the 1.15 role factor he does not deserve.
- **Who notices, when.** The owner, on the card ("role: ... OUT" line) and in the chain order; no one would see why.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 32.0 s; whole suite: exit 0 in 153.5 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The depth tests use ranks 1, 2, 3 only; nflverse can list two players at one rank.
- **Test** (`test_gap_e.py`; passes on the code as it is, fails on G5-26):

```python
def test_gap_a_player_ranked_level_with_the_add_is_not_ahead_of_him():
    """G5-26: the add and SECOND share depth rank 2 on one team; only STAR (rank 1) is ahead."""
    rows = [
        DepthRow("00-0033002", "AAA", "RB", 1),  # STAR
        DepthRow("00-0033003", "AAA", "RB", 2),  # SECOND, level with the add
        DepthRow("00-0033001", "AAA", "RB", 2),  # the add
    ]
    assert depth_ahead(rows, _ids(), ADD, 2) == (STAR,)
```

### F-07. Filing at the very millisecond of the cutoff is allowed — wrong action

**Break G1-10** — `src/audible/autopilot/waiver_service.py:980`

```diff
-return cutoff_ms is not None and now_ms < cutoff_ms
+return cutoff_ms is not None and now_ms <= cutoff_ms
```
- **Input.** Approve at cutoff - 1 ms; the filing thread runs at exactly the cutoff.
- **Code as it is.** No POST; the card says `Not filed: past the cutoff`.
- **With the break.** Both claims are POSTed (observed: `[(17, 9101, 203), (17, 9102, 203)]`).
- **Who notices, when.** Nobody; one millisecond. The callback refuses at `now >= cutoff` (a test pins it), filing then disagrees with it.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.4 s; whole suite: exit 0 in 126.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The tests step 1 ms before and 1 s after the cutoff, never onto it.
- **Test** (`test_gap_f.py`; passes on the code as it is, fails on G1-10):

```python
def test_gap_filing_at_exactly_the_cutoff_millisecond_is_refused(make_rig):
    """G1-10: the callback refuses a tap at now >= cutoff; filing must refuse at the same instant."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.clock.ms = CUTOFF - 1
    rig.approve()
    rig.clock.ms = CUTOFF
    rig.drain()
    assert rig.e.posts == [], rig.e.posts
    assert rig.rec().status_text == "Not filed: past the cutoff"
```

### F-08. A waiver add whose game starts this very millisecond is still an add — wrong action

**Break G2-09** — `src/audible/autopilot/waivers.py:117`

```diff
-if kickoff is None or kickoff <= now_ms:
+if kickoff is None or kickoff < now_ms:
```
- **Input.** Free agent WR (+14.0 over the drop) whose pro team kicks off at `now_ms`.
- **Code as it is.** `rank_waivers(...).claims == ()`.
- **With the break.** One claim, `+14.0 pts` (observed).
- **Who notices, when.** Nobody; a one-millisecond window.
- **Severity.** wrong action.
- **The run that stayed green.** near set (528 tests): exit 0 in 22.3 s; whole suite: exit 0 in 121.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Same boundary class as the previous finding, in `add_candidates`.
- **Test** (`test_gap_f.py`; passes on the code as it is, fails on G2-09):

```python
def test_gap_an_add_whose_game_starts_this_very_millisecond_is_not_an_add():
    """G2-09: kickoff == now is a game that has started (add_candidates uses <=)."""
    roster = roster_with_positions()
    kick = table(roster)
    kick[FA_TEAM] = NOW_MS
    assert rank(roster, [fa(9001, WR, 20.0)], kickoffs=kick).claims == ()
```

### F-09. The filing rebuild lets adds the owner never saw push an approved add out of the chain — missed action

**Break G1-34** — `src/audible/autopilot/waiver_service.py:1061`

```diff
-excluded=frozenset(fa.player_id for fa in inputs.free_agents) - wanted,
+excluded=frozenset(),
```
- **Input.** The card shows a full chain (`CHAIN_MAX`; the test lowers it to 2, production is 4: Adam Add, Bob Back). Before the filing thread runs, a better add (14.0) appears on the waiver list.
- **Code as it is.** Both approved adds are POSTed: `[9101, 9102]`.
- **With the break.** Only Adam Add: `Filed 1 claims (pending): Adam Add; drop Ben Benchrb` — Bob Back is "no longer on waivers or under the bar".
- **Who notices, when.** The owner, in the notice that says 1 claim instead of 2 (the backup he approved is missing). Matters when the first add is taken by a team ahead.
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.6 s; whole suite: exit 0 in 127.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `excluded=... - wanted` at `waiver_service.py:1061` is the only thing that keeps unseen adds out of the rebuild; no test puts a new add on the list between card and filing.
- **Test** (`test_gap_f.py`; passes on the code as it is, fails on G1-34):

```python
def test_gap_a_better_add_that_appears_after_the_card_does_not_push_an_approved_add_out(make_rig, monkeypatch):
    """G1-34: the card shows a full chain (CHAIN_MAX, 2 here; 4 in production); a better add shows up on
    the waiver list before the filing thread runs. Both approved adds must still be filed."""
    monkeypatch.setattr(chain, "CHAIN_MAX", 2)
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.add_fa(9201, "Newly Added", 14.0)
    rig.drain()
    assert [p[1] for p in rig.e.posts] == [ADD1, ADD2], rig.rec().status_text
```

### F-10. Projection-only moves wait for the LATEST moved kickoff instead of the earliest — missed action

**Break G4-35** — `src/audible/autopilot/run.py:588`

```diff
-return min(times) if times else None
+return max(times) if times else None
```
- **Input.** Two projection-only swaps in one lineup: one for players whose game is 60 min away, one for players 300 min away (a Thursday game and a Sunday game).
- **Code as it is.** One lineup POST (the swap is due: its earliest kickoff is inside the 90-minute window).
- **With the break.** No POST: the whole change waits for the 300-minute game; by then the early game has locked its players.
- **Who notices, when.** The owner, as a Thursday player left on the bench or in a worse slot; no notice.
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 30.8 s; whole suite: exit 0 in 189.0 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `test_fill_an_empty_slot_waits_for_the_window_and_then_goes` has all kickoffs equal, so min and max agree.
- **Test** (`test_gap_b.py`; passes on the code as it is, fails on G4-35):

```python
def test_gap_earliest_moved_kickoff_decides_when_projection_moves_go(make_net, run):
    """G4-35: two projection-only swaps; the first player's game is 60 minutes away (inside the
    90-minute window), the second's 300 minutes away. The Thursday-style early swap must be written."""
    league = make_league()
    league.edit(203, proj=14.0)  # bench RB beats starter RB Two (12.0) by 2.0
    league.edit(304, proj=14.0)  # bench WR beats starter WR Two (11.0) by 3.0
    net = make_net(league)
    net.all_kickoffs(minutes(300))
    for team in (4, 5):  # RB Two (4) and RB Three (5)
        net.kickoff(team, minutes(60))
    assert run(net, LEAGUE_A, apply=True) == 0
    assert len(net.posts) == 1, net.relay
```

### F-11. A drop pick whose new chain is already past its cutoff is accepted, and the next Approve expires the card — missed action

**Break G1-19** — `src/audible/autopilot/waiver_service.py:880`

```diff
-if plan.cutoff_ms is not None and now >= plan.cutoff_ms:
+if False:
```
- **Input.** Open chain (RB drop) closes at +13 h. A WR add (Cy Cold) clears waivers earlier, cutoff +7 h. At +8 h the owner re-points the drop to the WR.
- **Code as it is.** `Not saved: a claim for Benchy Wr is past its cutoff`; the card stays `open` with the RB chain, still approvable until +13 h.
- **With the break.** `Drop set to Benchy Wr` with a body whose line reads `Decide by Tue 7:00 PM EST` (in the past); the snapshot now carries the past cutoff, so the next Approve is answered `Not filed: past the cutoff` and the card is `expired`.
- **Who notices, when.** The owner, right after his Approve tap, with the RB claims lost.
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 39.5 s; whole suite: exit 0 in 218.1 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `waiver_service.py:880` is the only check of the NEW chain's deadline; the callback's own cutoff check uses the OLD snapshot.
- **Test** (`test_gap_d.py`; passes on the code as it is, fails on G1-19):

```python
def test_gap_a_drop_pick_whose_chain_is_already_past_its_cutoff_is_refused(make_rig):
    """G1-19: the open chain closes at +13 h; a WR add (Cy Cold) closes at +7 h. At +8 h the owner
    re-points the drop to the WR: that chain's deadline is past, so the pick must be refused and the
    open card left alone (still approvable until +13 h)."""
    rig = make_rig(apply=True)
    rig.e.set_roster_projection(WR_DROP, 0.5)
    rig.e.set_fa_process(9103, PROCESS - 6 * HOUR)
    rec = rig.open_card()
    assert rec.drop_id == DROP
    rig.clock.ms = NOW + 8 * HOUR
    out = rig.select(rec.ref, WR_DROP)
    assert out["text"].startswith("Not saved:"), out
    assert rig.rec().drop_id == DROP and rig.rec().state == OPEN
    assert rig.approve(selected=str(DROP))["text"] == "Approved: filing"
```

### F-12. An add that clears the 3.00 bar only with the role factor is never given the factor — missed action

**Break G3-41** — `src/audible/autopilot/waiver_inputs.py:327`

```diff
-best = score(_add_projections(fa, this_week), weeks, ROLE_FACTOR)
+best = score(_add_projections(fa, this_week), weeks)
```
- **Input.** Adam Add projects 7.5; the drop 5.0 (raw gain 2.50); a teammate ahead of him is OUT, ESPN has not moved the add since (history has the same reading before the news). With 1.15: gain 3.62.
- **Code as it is.** `inputs.factors` has Adam Add; `build()` chain contains him.
- **With the break.** `factors` is empty, he is not a candidate in `_candidates`, the chain does not contain him: a claim the rules entitle the owner to is not offered.
- **Who notices, when.** Nobody; the add simply does not appear on the card.
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 39.8 s; whole suite: exit 0 in 197.9 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `_candidates` checks `score(..., ROLE_FACTOR)`; the factor tests use an add that clears the bar without it.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G3-41):

```python
def test_gap_an_add_that_clears_the_bar_only_with_the_role_factor_still_gets_it():
    """G3-41: raw gain 2.50 over the drop (under the 3.00 bar); with the 1.15 role factor 3.62."""
    payload = fx("free_agents.json")
    item = next(p for p in payload["players"] if p["id"] == ADD)
    for s in item["player"]["stats"]:
        if s["scoringPeriodId"] == W17 and s["statSourceId"] == 1 and s["statSplitTypeId"] == 1:
            s["appliedTotal"] = 7.5
    pool = parse_free_agents(payload, season=CONFIG.season, week=W17, weeks=(W17,))
    old = ProjectionHistory()
    old.record(LEAGUE, ADD, Reading(NEWS_AT - 1000, W17, 750, None))
    inputs, _, _ = gather(FakeReads(free_agents=pool), news=star_news(), history=old)
    assert ADD in inputs.factors
    assert ADD in [k.add_id for k in inputs.build().links], inputs.build().left_out
```

### F-13. `hundredths()` truncating instead of rounding drops a gain of exactly 3.00 (CLI waivers path) — missed action

**Break G2-13** — `src/audible/autopilot/waivers.py:60`

```diff
-return round(points * 100)
+return int(points * 100)
```
- **Input.** Add WR 8.20 over drop 5.20: `8.2 * 100 = 819.99999999999989`.
- **Code as it is.** `claims == [(9001, 304, gain 300)]`.
- **With the break.** `claims == ()`: the gain is 299 hundredths, under `MIN_WAIVER_GAIN`.
- **Who notices, when.** Nobody; a claim is silently not filed (`python -m audible.autopilot waivers`, the older path; the service's chain scores with `round()` itself).
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 26.7 s; whole suite: exit 0 in 162.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The threshold test uses 9.0/6.0-style numbers with no float error; 110 of the two-decimal values from 5.00 to 29.99 truncate low.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G2-13):

```python
def test_gap_a_gain_of_exactly_three_points_is_a_claim():
    """G2-13: add 8.20 over drop 5.20 is +3.00 in hundredths; float truncation makes it 2.99."""
    roster = roster_with_positions()
    roster = [dataclasses.replace(e, projection=5.2) if e.player_id == 304 else e for e in roster]
    plan = rank(roster, [fa(9001, WR, 8.2)])
    assert [(p.add_id, p.drop_id, p.gain) for p in plan.claims] == [(9001, 304, 300)], plan
```

### F-14. The CLI waiver run could refuse week 17, the last fantasy week, and no test would say — missed action

**Break G2-15** — `src/audible/autopilot/waiver_run.py:365`

```diff
-if week > LAST_SCORING_PERIOD:
+if week >= LAST_SCORING_PERIOD:
```
- **Input.** `waivers --league <a>` with `latestScoringPeriod = 17`.
- **Code as it is.** Reads the roster and free agents (`free_agents:<league>` among the requests).
- **With the break.** Returns at once: requests are only `schedule` and `week:<league>`, exit 0, "the season is over".
- **Who notices, when.** The owner, as a week-17 dry run that says nothing; it matters only if the CLI path is used for the final week.
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 42.1 s; whole suite: exit 0 in 212.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The fakes are fixed at week 16; the lineup run's week 17/18 edge is tested in `test_autopilot_season_end.py`, the CLI waiver run's is not.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G2-15):

```python
def test_gap_the_cli_waiver_run_works_for_week_17(make_net, waivers, monkeypatch):
    """G2-15: scoring period 17 is the last fantasy week; the CLI waiver run must still read it."""
    monkeypatch.setattr(autopilot_fakes, "WEEK", 17)
    league = only(make_league(), 9001)
    league.week["status"]["latestScoringPeriod"] = 17
    net = make_net(league)
    code = waivers(net, "league_a")
    assert any(g.startswith("free_agents:") for g in net.gets), (code, net.gets)
```

### F-15. A lineup gain of exactly 0.5 point is dropped as noise — missed action

**Break G4-09** — `src/audible/autopilot/lineup.py:310`

```diff
-small = gain_h < round(MIN_GAIN * 100)
+small = gain_h <= round(MIN_GAIN * 100)
```
- **Input.** Bench RB 9.5, starter RB 9.0 (nothing else changes).
- **Code as it is.** Two-player swap `{202: (2, 20), 203: (20, 2)}`.
- **With the break.** `moves = ()`, `dropped = True` (observed).
- **Who notices, when.** Nobody; half a point.
- **Severity.** missed action.
- **The run that stayed green.** near set (528 tests): exit 0 in 38.2 s; whole suite: exit 0 in 219.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Tests use +0.4 and +0.6 around the bar, not the bar.
- **Test** (`test_gap_b.py`; passes on the code as it is, fails on G4-09):

```python
def moved(result):
    return {m.player_id: (m.from_slot, m.to_slot) for m in result.moves}

def test_gap_a_gain_of_exactly_half_a_point_is_made():
    """G4-09: MIN_GAIN is 0.5 and the rule says a change SMALLER than it is dropped."""
    roster = replace(replace(base_roster(), 202, proj=9.0), 203, proj=9.5)
    result = solve(roster)
    assert moved(result) == {202: (2, 20), 203: (20, 2)}, (result.moves, result.dropped)
```

### F-16. The read-back accepts a claim ESPN lists as EXECUTED or FAILED — wrong report

**Break G2-30** — `src/audible/autopilot/waiver_service.py:1192`

```diff
-if tx.status != "PENDING":
+if False:
```
- **Input.** The claim POST is answered 2xx, but ESPN lists claim 1 and 2 with status `EXECUTED` (the add/drop happened at once: the pitch's pre-mortem number one) — the fake's `listing = "executed"` mode exists and is used only by the outcome tests.
- **Code as it is.** Card `failed`, text `Stopped: read-back ...`, `STOP-CLAIMS` written.
- **With the break.** Card `filed`: `Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Benchrb` (observed), no STOP-CLAIMS.
- **Who notices, when.** The owner, in the ESPN app, after the drop has already happened; the notice said "pending" and "cancel in the ESPN app before waivers run".
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 37.3 s; whole suite: exit 0 in 208.1 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `_claim_problem` has a test for each of: not listed, wrong drop, cancelled. The status line has none.
- **Test** (`test_gap_a.py`; passes on the code as it is, fails on G2-30):

```python
def test_gap_read_back_refuses_a_claim_espn_lists_executed(make_rig):
    """G2-30: the claim POST 'worked' but ESPN lists the claim EXECUTED (the drop is gone at once)."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.listing = "executed"
    rig.drain()
    after = rig.rec()
    assert (after.state, (rig.state_dir / "STOP-CLAIMS").exists()) == (FAILED, True), after.status_text
    assert after.status_text.startswith("Stopped: read-back")
```

### F-17. The card may print the wrong deadline — wrong report

**Break G5-01** — `src/audible/autopilot/waiver_card.py:279`

```diff
-lines.append((_KEEP, f"Decide by {format_time(plan.cutoff_ms)}; no answer = nothing filed"))
+lines.append((_KEEP, f"Decide by {format_time(plan.links[-1].cutoff_ms or plan.cutoff_ms)}; no answer = nothing filed"))
```
- **Input.** Adam Add (first link) clears waivers 3 h before Bob Back; the card's `Decide by` must be the EARLIEST link cutoff, the one the callback enforces.
- **Code as it is.** `Decide by Tue 10:00 PM EST`.
- **With the break.** `Decide by Wed 1:00 AM EST` (observed): the last link's cutoff; a tap in between is refused.
- **Who notices, when.** The owner, when the tap he made "before the deadline" is answered `past the cutoff`.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 22.1 s; whole suite: exit 0 in 136.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `test_cutoff_rechecked_before_each_post` puts the EARLIER date on the last link, where first/last/min coincide.
- **Test** (`test_gap_e.py`; passes on the code as it is, fails on G5-01):

```python
def test_gap_the_card_names_the_earliest_cutoff(make_rig):
    """G5-01: the two adds clear on different days; the card's 'Decide by' is the EARLIER cutoff."""
    rig = make_rig()
    rig.e.set_fa_process(9101, PROCESS - 3 * HOUR)  # Adam Add (first link) clears three hours earlier
    rig.pass_()
    body = rig.relay.posts[0]["body"]
    assert f"Decide by {format_time(CUTOFF - 3 * HOUR)};" in body, body.splitlines()[-1]
```

### F-18. The read-back checks only the first filed claim — wrong report

**Break G2-47** — `src/audible/autopilot/waiver_service.py:1176`

```diff
-p for i in ids
+p for i in ids[:1]
```
- **Input.** Two claims filed; ESPN lists claim 1 and not claim 2.
- **Code as it is.** Card `failed`, STOP-CLAIMS written.
- **With the break.** Card `filed`: `Filed 2 claims (pending): Adam Add, Bob Back; ...` (observed).
- **Who notices, when.** The owner, when the backup claim never shows up in the ESPN app.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.3 s; whole suite: exit 0 in 123.4 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The read-back tests hide, re-drop or cancel BOTH claims at once.
- **Test** (`test_gap_f.py`; passes on the code as it is, fails on G2-47):

```python
def test_gap_read_back_checks_every_filed_claim(make_rig):
    """G2-47: ESPN lists claim 1 but not claim 2."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    real = rig.e.get_transactions
    rig.e.get_transactions = lambda config, period: tuple(t for t in real(config, period) if t.id != "claim-2")
    rig.drain()
    assert rig.rec().state == FAILED and (rig.state_dir / "STOP-CLAIMS").exists(), rig.rec().status_text
```

### F-19. An exception after a claim left no longer writes STOP-CLAIMS — wrong report

**Break G1-25** — `src/audible/autopilot/waiver_service.py:958`

```diff
-if wrote[0]:
+if False:
```
- **Input.** The card store raises (`OSError: disk full`) right after the first POST.
- **Code as it is.** `STOP-CLAIMS` exists; a notice says claim writes are stopped.
- **With the break.** No STOP-CLAIMS; the card says `Not filed: OSError` although one claim is pending on ESPN (observed).
- **Who notices, when.** The owner learns "Not filed" and finds a pending claim in the ESPN app.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 37.3 s; whole suite: exit 0 in 207.8 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Only exceptions inside `post_claim_ids` (caught there) are tested; the `except Exception` in `file_card` is not run.
- **Test** (`test_gap_a.py`; passes on the code as it is, fails on G1-25):

```python
def test_gap_exception_after_a_claim_left_writes_stop_claims(make_rig, monkeypatch):
    """G1-25: the card store fails (disk full) after the first claim was POSTed."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(rig.service.store, "update", boom)
    rig.drain()
    assert len(rig.e.posts) == 1  # a claim did go out
    assert (rig.state_dir / "STOP-CLAIMS").exists(), rig.rec().status_text
```

### F-20. The read-back may look at the wrong week and the fake would never tell — wrong report

**Break G2-51** — `src/audible/autopilot/waiver_service.py:1171`

```diff
-txs = adapter.get_transactions(config, week)
+txs = adapter.get_transactions(config, week - 1)
```
- **Input.** ESPN lists the claims under the scoring period they were filed in (the adapter asks by `scoringPeriodId`, and its docstring says that is what selects the period).
- **Code as it is.** `filed`, no STOP-CLAIMS.
- **With the break.** `Stopped: read-back never matched after 4 reads: claim claim-1 is not listed` (observed) and STOP-CLAIMS: a good filing is reported as a failure and further claims are blocked.
- **Who notices, when.** The owner, as a false alarm right after a successful filing.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 26.6 s; whole suite: exit 0 in 119.3 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `FakeEspn.get_transactions` ignores its `period` argument for claims and PROCESS rows.
- **Test** (`test_gap_g.py`; passes on the code as it is, fails on G2-51):

```python
def period_aware(rig):
    """ESPN lists a claim and its PROCESS row under the scoring period they belong to, not under every period."""
    real = rig.e.get_transactions
    ours = lambda t: t.id.startswith(("claim-", "process-"))

    def get(config, period):
        txs = real(config, period)
        return txs if period == WEEK else tuple(t for t in txs if not ours(t))

    rig.e.get_transactions = get

def test_gap_the_read_back_after_filing_reads_the_claims_week(make_rig):
    """G2-51: the read-back must ask for the week the claims were filed in."""
    rig = make_rig(apply=True)
    period_aware(rig)
    rig.open_card()
    rig.approve()
    rig.drain()
    assert rig.rec().state == FILED and not (rig.state_dir / "STOP-CLAIMS").exists(), rig.rec().status_text
```

### F-21. Outcomes are read from the wrong week; the outcome log stays empty — wrong report

**Break G2-52** — `src/audible/autopilot/waiver_service.py:1229`

```diff
-week_txs = adapter.get_transactions(config, rec.week)
+week_txs = adapter.get_transactions(config, rec.week - 1)
```
- **Input.** Waivers have run; claim and PROCESS rows are listed under week 17 only.
- **Code as it is.** Two rows: `EXECUTED`, `FAILED_PLAYERALREADYDROPPED`.
- **With the break.** No rows (observed `{}`): the 2027 fit of the likelihood constants gets nothing.
- **Who notices, when.** The 2027 pre-season pass, months later.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 26.9 s; whole suite: exit 0 in 118.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Same cause as the previous finding.
- **Test** (`test_gap_g.py`; passes on the code as it is, fails on G2-52):

```python
def period_aware(rig):
    """ESPN lists a claim and its PROCESS row under the scoring period they belong to, not under every period."""
    real = rig.e.get_transactions
    ours = lambda t: t.id.startswith(("claim-", "process-"))

    def get(config, period):
        txs = real(config, period)
        return txs if period == WEEK else tuple(t for t in txs if not ours(t))

    rig.e.get_transactions = get

def test_gap_outcomes_are_read_from_the_claims_week(make_rig):
    """G2-52: after the waivers ran, the outcome of each claim is read from that week's rows."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    period_aware(rig)
    rig.e.add_process_row("claim-1", "EXECUTED")
    rig.e.add_process_row("claim-2", "FAILED_PLAYERALREADYDROPPED")
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    rows = {r["claim_id"]: r["status"] for r in rig.log_lines("waiver-outcome")}
    assert rows == {"claim-1": "EXECUTED", "claim-2": "FAILED_PLAYERALREADYDROPPED"}, rows
```

### F-22. The read-back accepts a claim that adds somebody else — wrong report

**Break G2-31** — `src/audible/autopilot/waiver_service.py:1196`

```diff
-if not any(i.type == "ADD" and i.player_id == record.add for i in tx.items):
+if False:
```
- **Input.** ESPN lists our claim id with an ADD item for another player (a request-body fault: the claim body is marked UNPROVEN live).
- **Code as it is.** Card `failed` + STOP-CLAIMS.
- **With the break.** Card `filed: Filed 2 claims (pending): ...` (observed).
- **Who notices, when.** The owner, in the ESPN app. Needs a body fault; `claim belongs to another team` (G2-33) is the same shape but cannot happen (ids are league-unique) and is listed under no visible change.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 34.3 s; whole suite: exit 0 in 227.9 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The wrong-drop listing is tested, the wrong-add one is not.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G2-31):

```python
def _list_wrong(rig, how):
    real = rig.e.get_transactions

    def get(config, period):
        out = []
        for t in real(config, period):
            if t.id.startswith("claim-"):
                if how == "add":
                    t = Transaction(t.id, t.team_id, t.type, t.status, t.execution_type, None, t.proposed_ms,
                                    None, tuple(TransactionItem(7777 if i.type == "ADD" else i.player_id, i.type,
                                                                i.from_team, i.to_team) for i in t.items))
                else:
                    t = dataclasses.replace(t, team_id=2)
            out.append(t)
        return tuple(out)

    rig.e.get_transactions = get

def test_gap_read_back_refuses_a_claim_for_another_add_or_team(make_rig, how):
    """G2-31 / G2-33: ESPN lists a claim with our id that adds somebody else / belongs to another team."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    _list_wrong(rig, how)
    rig.drain()
    after = rig.rec()
    assert after.state == "failed" and (rig.state_dir / "STOP-CLAIMS").exists(), after.status_text
```

### F-23. STOP is not checked when filing starts; STOP-CLAIMS is written and a different reason is shown — wrong report

**Break G1-13** — `src/audible/autopilot/waiver_service.py:1006`

```diff
-stopped = self._stopped()
+stopped = None
```
- **Input.** `STOP` exists; the book holds a claim under another drop; the owner's Approve was already queued.
- **Code as it is.** `Not filed: writes are stopped`; no STOP-CLAIMS.
- **With the break.** `Not filed: another drop already has a claim this week` (observed), a new `STOP-CLAIMS` file and a second notice; ESPN is read first.
- **Who notices, when.** The owner, as a second stop notice he did not cause.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 31.7 s; whole suite: exit 0 in 198.4 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The per-link STOP check (`:1091`) is tested, which also hides this line.
- **Test** (`test_gap_a.py`; passes on the code as it is, fails on G1-13):

```python
def test_gap_stop_present_when_card_is_filed_reads_nothing_and_says_stopped(make_rig):
    """G1-13: STOP exists and the book holds a claim under another drop; the card must say 'stopped'."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    book = rig.book()
    c = book.add_pending_link(LEAGUE_A, WEEK, 9999, "Old Add", 204, "Old Drop", 400, "2026-12-29T16:00:00Z")
    book.mark_filed(c, "claim-old", "PENDING")
    (rig.state_dir / "STOP").write_text("2026-12-29T16:30:00Z league_a test\n")
    rig.drain()
    after = rig.rec()
    assert after.status_text == "Not filed: writes are stopped", after.status_text
    assert not (rig.state_dir / "STOP-CLAIMS").exists()
```

### F-24. After a lineup STOP the next league is still read and noticed — wrong report

**Break G4-31** — `src/audible/autopilot/run.py:572`

```diff
-if run.stopped_this_run:
-break  # nothing more is touched this run, in any league
+if False:
+break
```
- **Input.** Two leagues; league A's lineup write is refused (HTTP 409) and STOP is written; league B has an OUT starter.
- **Code as it is.** League B is not read at all (`reads == 0`).
- **With the break.** League B is read twice and a notice `2 lineup moves not made, week 16: ... (writes stopped: ...)` is sent. Nothing is written (the STOP is re-read), so the harm is a notice and requests.
- **Who notices, when.** The owner, as a second notice naming the other league.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 31.0 s; whole suite: exit 0 in 202.4 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `run_lineup`'s `break` is the only thing that keeps league B untouched; the STOP tests use one league.
- **Test** (`test_gap_b.py`; passes on the code as it is, fails on G4-31):

```python
def test_gap_after_a_lineup_stop_the_next_league_is_not_even_read(make_net, run):
    """G4-31: the first league's write is refused (STOP); nothing more is touched this run, in any league."""
    league_a = make_league("<league-a id>")
    league_a.edit(201, status="OUT")
    league_a.write_mode = "status409"
    from autopilot_fakes import SWID_B
    league_b = make_league("<league-b id>", swid=SWID_B, mine_first=False)
    league_b.edit(201, status="OUT")
    net = make_net(league_a, league_b)
    assert run(net, LEAGUE_A, LEAGUE_B, apply=True) == 3
    assert league_b.reads == 0, [t for t in net.relay if "lineup move" in t]
```

### F-25. The card offers an add that a claim already holds this week — wrong report

**Break G1-40** — `src/audible/autopilot/waiver_service.py:559`

```diff
-excluded = frozenset(r.add for r in self._fresh_book().this_week(config.key, week))
+excluded = frozenset()
```
- **Input.** `claims.json` has a filed claim for Adam Add (the CLI run filed it); the service builds its card.
- **Code as it is.** Adam Add is not in the card.
- **With the break.** `1. Add Adam Add (RB): +6.0 over Ben Benchrb ...` is the first line (observed).
- **Who notices, when.** The owner, as a card that offers what he already claimed.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.3 s; whole suite: exit 0 in 108.6 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `excluded=` in `_cards` has no test.
- **Test** (`test_gap_i.py`; passes on the code as it is, fails on G1-40):

```python
def test_gap_the_card_does_not_offer_an_add_a_claim_already_holds(make_rig):
    """G1-40: a claim for Adam Add was already filed this week (the CLI run); the card must not offer him."""
    rig = make_rig(apply=True)
    book = rig.book()
    c = book.add_pending_link(LEAGUE_A, WEEK, ADD1, "Adam Add", DROP, "Ben Benchrb", 600, "2026-12-29T16:00:00Z")
    book.mark_filed(c, "claim-old", "PENDING")
    rig.pass_()
    body = rig.relay.posts[0]["body"]
    assert "Adam Add" not in body, body.splitlines()[0]
```

### F-26. Filed ids are not saved after each claim; an exception after the first loses them — wrong report

**Break G1-26** — `src/audible/autopilot/waiver_service.py:1106`

```diff
-self.store.update(rec.ref, filed_ids=ids)
```
- **Input.** After claim 1 is POSTed and booked, the log write raises.
- **Code as it is.** `filed_ids == ("claim-1",)` on the card.
- **With the break.** `filed_ids == ()` (observed): the outcome pass never logs claim 1.
- **Who notices, when.** The 2027 fit; and the owner if he reads the card store.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 37.2 s; whole suite: exit 0 in 209.8 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Only the happy path and restarts (where the book restores the ids) are tested.
- **Test** (`test_gap_a.py`; passes on the code as it is, fails on G1-26):

```python
def test_gap_filed_ids_survive_an_exception_after_the_first_claim(make_rig, monkeypatch):
    """G1-26: something raises after claim 1 was POSTed and recorded; the card must still name claim 1."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    real = ws.WaiverService._log

    def log(self, kind, now_ms, **fields):
        if fields.get("event") == "filed-claim":
            raise RuntimeError("log disk full")
        return real(self, kind, now_ms, **fields)

    monkeypatch.setattr(ws.WaiverService, "_log", log)
    rig.drain()
    assert rig.rec().filed_ids == ("claim-1",)
```

### F-27. Readings are not kept in time order; the history's one promise is untested — wrong report

**Break G5-39** — `src/audible/autopilot/projection_history.py:66`

```diff
-return sorted(self._data.get(league, {}).get(player_id, []), key=lambda r: r.read_ms)
+return list(self._data.get(league, {}).get(player_id, []))
-bucket.sort(key=lambda r: r.read_ms)
```
- **Input.** `record(t=2000)` then `record(t=1000)` for one player (a clock that stepped back, a replay).
- **Code as it is.** `latest` is the t=2000 reading; `last_before(1500)` is the t=1000 one.
- **With the break.** `latest` is the t=1000 reading (observed), so "unchanged since the news" is judged against the wrong reading. Either sort alone is enough: removing only one passes (that is why G5-34 and G5-35 are under no visible change).
- **Who notices, when.** Nobody; the factor is 1.15 on a guess.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 20.8 s; whole suite: exit 0 in 114.1 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The docstring of `_readings` promises it; no test records out of order.
- **Test** (`test_gap_j.py`; passes on the code as it is, fails on G5-39):

```python
def test_gap_readings_stay_in_time_order_when_an_older_one_is_recorded_late():
    """G5-34/35/39: the docstring promises a late-recorded older reading 'lands in time order'."""
    h = ProjectionHistory()
    h.record("L", 7, Reading(2000, 17, 1100, "OUT"))
    h.record("L", 7, Reading(1000, 17, 900, None))  # recorded late (clock stepped back, a replay)
    assert h.latest("L", 7) == Reading(2000, 17, 1100, "OUT")
    assert h.last_before("L", 7, 1500) == Reading(1000, 17, 900, None)
    assert h.status_since("L", 7) == 2000
```

### F-28. A cancelled or failed claim makes a team look "active" — wrong report

**Break G3-38** — `src/audible/autopilot/waiver_inputs.py:171`

```diff
-if tx.team_id != team_id or tx.status != "EXECUTED" or tx.execution_type == "CANCEL":
+if tx.team_id != team_id or tx.execution_type == "CANCEL":
```
- **Input.** Team 3 has a WAIVER row in the last 14 days with status `CANCELED` (claim cancelled in the app), EXECUTE type.
- **Code as it is.** `active_of(...) is False` (the team's gone-chance is x0.3).
- **With the break.** `True`: gone-chance x1, `% likely gone` on the card is up to 3.3x higher, chains get deeper.
- **Who notices, when.** The owner, as a different percentage on the card.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 23.2 s; whole suite: exit 0 in 124.5 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `test_active_last_14_days` varies the date, the team and the type but never the status.
- **Test** (`test_gap_h.py`; passes on the code as it is, fails on G3-38):

```python
def _tx(status: str, execution_type: str = "EXECUTE") -> Transaction:
    return Transaction(
        id="t1", team_id=3, type="WAIVER", status=status, execution_type=execution_type,
        related_id=None, proposed_ms=NOW - DAY, process_ms=NOW - 2 * DAY,
        items=(TransactionItem(9101, "ADD", -1, 3), TransactionItem(203, "DROP", 3, -1)),
    )

def test_gap_only_an_executed_add_makes_a_team_active():
    """G3-38: a claim that ended CANCELED (or failed) is not 'a team making moves'."""
    assert active_of([_tx("EXECUTED")], 3, NOW) is True
    assert active_of([_tx("CANCELED")], 3, NOW) is False
    assert active_of([_tx("FAILED_PLAYERALREADYDROPPED")], 3, NOW) is False
```

### F-29. `/healthz` may claim that a dry-run service files claims — wrong report

**Break G7-24** — `src/audible/autopilot/waiver_service.py:1399`

```diff
-"apply_claims": service.apply_claims},
+"apply_claims": True},
```
- **Input.** `GET /healthz` of a service built with `apply_claims=False`.
- **Code as it is.** `"apply_claims": false`.
- **With the break.** `true` (observed).
- **Who notices, when.** Whoever checks the pod's health before go-live.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 25.9 s; whole suite: exit 0 in 118.0 s (`1639 passed, 147 skipped, 1 xfailed`). Why: The healthz test reads `ok` and `leagues` only.
- **Test** (`test_gap_h.py`; passes on the code as it is, fails on G7-24):

```python
def test_gap_healthz_says_whether_the_service_files_claims(make_rig):
    """G7-24: /healthz of a dry-run service says apply_claims false; of a live one, true."""
    dry = make_rig()
    assert TestClient(ws.create_app(dry.service)).get("/healthz").json()["apply_claims"] is False
```

### F-30. STOP-CLAIMS keeps the last cause, not the first — wrong report

**Break G1-27** — `src/audible/autopilot/waiver_service.py:454`

```diff
-f"{first}\n{STOP_CLAIMS_ADVICE}\n" if existing is None else f"{existing}{first}\n"
+f"{first}\n{STOP_CLAIMS_ADVICE}\n"
```
- **Input.** Two claim failures in one pass (two leagues).
- **Code as it is.** First line: the first cause; the second appended.
- **With the break.** First line: `second cause` (observed); the first is lost, though the `_stop_claims` docstring says "first cause first".
- **Who notices, when.** The owner, when he reads the file to find out what went wrong first.
- **Severity.** wrong report.
- **The run that stayed green.** near set (528 tests): exit 0 in 28.3 s; whole suite: exit 0 in 227.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `_stop_claims` is only exercised once per test.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G1-27):

```python
def test_gap_stop_claims_keeps_the_first_cause_first(make_rig):
    """G1-27: two failures in one pass; the file must keep the FIRST cause on its first line."""
    rig = make_rig(apply=True)
    config = rig.service._leagues[LEAGUE_A].config
    state = rig.service._state(rig.service._file_adapters, rig.clock(), config)
    rig.service._stop_claims(state, config, "first cause", rig.clock())
    rig.service._stop_claims(state, config, "second cause", rig.clock())
    text = (rig.state_dir / "STOP-CLAIMS").read_text()
    assert text.splitlines()[0].endswith("first cause"), text
    assert "second cause" in text
```

### F-31. A tap on a card the owner denied raises instead of saying "Closed" — cosmetic

**Break G1-32** — `src/audible/autopilot/waiver_service.py:833`

```diff
-if rec is None or rec.state not in _LIVE:
+if rec is None or rec.state not in (*_LIVE, DENIED):
```
- **Input.** Deny, then a stale Approve tap on the same ref.
- **Code as it is.** `Closed: Denied: nothing filed`.
- **With the break.** `IllegalTransition: card ...: denied -> approved` escapes the callback (an unhandled exception: FastAPI answers the relay with a 500). Nothing is filed: the state machine still refuses.
- **Who notices, when.** The relay's log; the owner sees an error toast.
- **Severity.** cosmetic.
- **The run that stayed green.** near set (528 tests): exit 0 in 30.0 s; whole suite: exit 0 in 180.6 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Two layers guard this; the tests exercise neither tap-after-deny nor the state machine through the callback.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G1-32):

```python
def test_gap_a_tap_on_a_denied_card_is_answered_not_raised(make_rig):
    """G1-32: Deny, then a stale Approve tap on the same card: 'Closed', never an exception."""
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.deny()
    out = rig.tap(rec.ref, "approve", selected=str(rec.drop_id))
    assert out["text"].startswith("Closed:"), out
```

### F-32. A duplicate queue entry re-runs a finished card — cosmetic

**Break G1-29** — `src/audible/autopilot/waiver_service.py:948`

```diff
-elif rec.state != FILING:
+elif False:
```
- **Input.** The same approved ref is queued twice.
- **Code as it is.** The second entry is dropped before any request.
- **With the break.** Nine ESPN requests and a second `filing-done` log row and relay edit; no second POST (the book stops it).
- **Who notices, when.** Nobody.
- **Severity.** cosmetic.
- **The run that stayed green.** near set (528 tests): exit 0 in 35.0 s; whole suite: exit 0 in 196.2 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `test_double_approve_files_once` passes because the book guards the POST.
- **Test** (`test_gap_c.py`; passes on the code as it is, fails on G1-29):

```python
def test_gap_a_duplicate_queue_entry_does_nothing_more(make_rig):
    """G1-29: the same approved card is queued twice (a restart re-queues it while a tap did too)."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    assert rig.rec().state == FILED
    rig.e.calls.clear()
    rig.service.filing_queue.put(rig.rec().ref)
    rig.drain()
    assert rig.e.calls == []
    assert sum(1 for r in rig.log_lines("waiver-card") if r.get("event") == "filing-done") == 1
```

### F-33. Outcome rows are logged before the waivers have run — cosmetic

**Break G2-40** — `src/audible/autopilot/waiver_service.py:1226`

```diff
-if not todo or now_ms < process_ms:
+if not todo:
```
- **Input.** A claim cancelled in the app, two hours after filing, 13 h before the process time.
- **Code as it is.** No `waiver-outcome` row yet.
- **With the break.** Two rows with `cancelled: true` (observed) and two extra transaction reads per pass.
- **Who notices, when.** The 2027 fit; harmless.
- **Severity.** cosmetic.
- **The run that stayed green.** near set (528 tests): exit 0 in 36.6 s; whole suite: exit 0 in 153.7 s (`1639 passed, 147 skipped, 1 xfailed`). Why: `test_outcome_logged_once_after_kickoff` checks PENDING claims only, which wait anyway.
- **Test** (`test_gap_d.py`; passes on the code as it is, fails on G2-40):

```python
def test_gap_outcome_is_not_logged_before_the_waivers_have_run(make_rig):
    """G2-40: a filed claim is cancelled in the ESPN app; its outcome is logged only after the
    waiver run (cutoff + 2 h), not at the next pass."""
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    assert rig.rec().state == FILED
    rig.e.listing = "cancel"
    rig.clock.ms = NOW + 2 * HOUR  # long before the process time (+15 h)
    rig.e.calls.clear()
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []
    assert not [c for c in rig.e.calls if c.startswith("get_transactions") and c.endswith(":17")][1:]
```

### F-34. `parse_free_agents` counts a non-available item as read — cosmetic

**Break G6-20** — `src/audible/adapters/espn.py:948`

```diff
-if status not in FREE_AGENT_STATUSES:
+if False:
```
- **Input.** An item with `status: "ONTEAM"` and `onTeamId: 0`.
- **Code as it is.** Not in `pool.agents`.
- **With the break.** In `pool.agents` with status `ONTEAM`; `add_candidates` filters it later, so no claim results, but the console line `N free agents read` counts it.
- **Who notices, when.** Nobody.
- **Severity.** cosmetic.
- **The run that stayed green.** near set (528 tests): exit 0 in 21.8 s; whole suite: exit 0 in 135.4 s (`1639 passed, 147 skipped, 1 xfailed`). Why: Defence in depth with `add_candidates`; the docstring says "anything else ... is left out and not counted as read".
- **Test** (`test_gap_e.py`; passes on the code as it is, fails on G6-20):

```python
def test_gap_an_item_with_an_unlisted_status_and_no_team_is_not_a_free_agent():
    """G6-20: ESPN lists a player as ONTEAM (status) with onTeamId 0; he is not available."""
    payload = copy.deepcopy(load("free_agents.json"))
    item = payload["players"][0]
    item["status"] = "ONTEAM"
    item["onTeamId"] = 0
    pool = parse_free_agents(payload, season=2026, week=WEEK)
    assert item["id"] not in {a.player_id for a in pool.agents}, [a.status for a in pool.agents]
```

## Breaks that change nothing anyone can see

Green under the whole suite, and no input that can happen separates the two programs. The reason is given for each.

| break | file:line | break | reason |
|---|---|---|---|
| G4-11 | `lineup.py:233` | IR players become movable (moved into starting slots) | `and e.slot != IR_LINEUP_SLOT` is redundant: the next line already requires `e.slot in starting or e.slot == BENCH_LINEUP_SLOT`, and slot 21 is neither. |
| G4-13 | `lineup.py:260` | an Out player is as good as a healthy one for filling a slot | The "startable" tier is implied by the projection tier: an unstartable player contributes 0 and a startable one always more than 0, so the greedy basis of the matroid already maximises the number of startable players. 24 000 random rosters (3 seeds x 8 000, the brute-force test's generator) gave identical objectives and moves. |
| G2-20 | `waiver_run.py:475` | the CLI run POSTs a claim already in the book | `run.book.has(...)` repeats what `rank_waivers(filed=...)` already does: the same book records put the add in `used`, so the pair is never ranked. |
| G2-33 | `waiver_service.py:1202` | read-back accepts a claim of another team | `claim belongs to team N`: transaction ids are unique in a league; a row with our id under another team cannot be listed. |
| G2-35 | `waiver_service.py:1314` | outcome: the claim row itself can be its own process row | `t.id != claim_id` in `process_row`: the claim row itself never has `executionType PROCESS` (it stays `EXECUTE`, per the method's docstring). |
| G2-50 | `waiver_service.py:1112` | claims filed before a mid-chain failure are not recorded on the card | The per-claim `store.update(filed_ids=...)` already puts the ids on the card; returning `None` instead of `ids` after a mid-chain failure changes nothing. The pair (G1-26 + G2-50) is only visible on the exception path, which F-26 covers. |
| G1-11 | `waiver_service.py:980` | a claim with no cutoff counts as open | A card without a cutoff is never posted (`render` returns None), so `_cutoff_open(None, ...)` is not reached by any record the service writes. |
| G1-37 | `waiver_service.py:352` | a restart forgets the claims book | `WaiverService.__init__` loads the book from disk, but `_fresh_book()` reloads it before every use, so the first load is never read. |
| G3-19 | `chain.py:293` | the per-team ceiling P_MAX is gone | `P_MAX = 0.95` is above the largest per-team chance the constants can make (`P_BASE + P_TREND + P_HOLE = 0.44`). |
| G5-34 | `projection_history.py:66` | readings are not time-ordered | Sorting in `_readings`: `record()` sorts too. Removing one sort leaves the other (F-27 removes both). |
| G5-35 | `projection_history.py:71` | record() does not sort before trimming | Sorting in `record()`: `_readings` sorts too (see G5-34). |
| G6-17 | `espn.py:2084` | post_waiver_claim does not check for cookies | `post_waiver_claim` without the cookie check: every caller has read from ESPN first, and every read raises the same `EspnAuthError`. |
| G6-25 | `espn.py:563` | a season total stands in for the week's projection | `statSplitTypeId == 1`: no payload, fixture or code comment shows another split type sharing a `scoringPeriodId`; the season total has `scoringPeriodId 0`. The guard cannot be shown to matter. |
| G6-43 | `espn.py:526` | waiver rank 0 is unknown | `waiverRank` 0 does not occur (ranks are 1-based). |
| G6-45 | `sync.py:212` | SWID match is case-sensitive | `swid.strip()` without `.upper()`: ESPN's SWID is upper-case; a lower-case cookie gives the loud `no team for this cookie` notice and nothing is written. |
| G7-09 | `run.py:80` | LineupOptions.apply defaults to True | `LineupOptions.apply` default True: every caller (`cli.main`, the service's `_state`, the waiver run) passes `apply` explicitly, so the default is unused today. A one-line test would pin it. |
| G7-10 | `waiver_run.py:82` | WaiverOptions.apply_claims defaults to True | `WaiverOptions.apply_claims` default True: the same (`cli.main` and the tests pass it). |
| G7-11 | `waiver_service.py:307` | ServiceOptions.apply_claims defaults to True | `ServiceOptions.apply_claims` default True: `cli.main` always passes it; `serve()`'s use of it is F-01. |

Found only by a hang (counted as red above, but a test that hangs is not a test that fails; each needs a timeout):

| break | file:line | what |
|---|---|---|
| G5-32 | `projection_history.py:79` | `last_before` with `<=`: `_out_read_before` loops for ever; the suite detects it only by timing out. |
| G7-08 | `cli.py:92` | `allow_abbrev=True` on `waiver-service`: `--apply` starts the real service; the subprocess test never returns. |
| G7-14 | `waiver_service.py:1420` | A non-ESPN league accepted by `serve()`: the test starts the real server and never returns. |
| G7-16 | `waiver_service.py:1428` | `--every-minutes 0` accepted: the test starts the real server. |

## The full table of breaks

`near` = the first failing test of the near set; `SURVIVED` = the near set and then the whole suite passed. Line = first changed line in commit `780c0bc`.

### Group 1: waiver_service.py — nothing filed without the tap, the flag, in time, once, with no STOP; the drop picked is the drop filed; what a restart remembers

| id | file:line | break | result |
|---|---|---|---|
| G1-01 | `waiver_service.py:842` | a tap exactly at the cutoff is accepted (>= to >) | red: `test_autopilot_waiver_service.py::test_approve_after_cutoff_refused` |
| G1-02 | `waiver_service.py:899` | Approve no longer needs the relay's selected drop to equal the drop on the card | red: `test_autopilot_waiver_service.py::test_approve_requires_selected_equal_saved_drop` |
| G1-03 | `waiver_service.py:902` | Approve on a card whose chain is empty is accepted | red: `test_autopilot_waiver_service.py::test_approve_empty_chain_refused` |
| G1-04 | `waiver_service.py:1000` | filing proceeds without --apply-claims | red: `test_autopilot_waiver_service.py::test_no_second_card_after_deny_or_filed_or_expired` |
| G1-05 | `waiver_service.py:1076` | a claim already in the book is POSTed again | red: `test_autopilot_waiver_service.py::test_restart_resumes_never_refiles` |
| G1-06 | `waiver_service.py:1037` | an unconfirmed (pending, no id) claim no longer blocks filing | **SURVIVED** -> F-04 |
| G1-07 | `waiver_service.py:1034` | a second, different drop in the same week is no longer refused | red: `test_autopilot_waiver_service.py::test_one_drop_per_week` |
| G1-08 | `waiver_service.py:1004` | the card-level cutoff check before filing is dropped (per-claim check stays) | red: `test_autopilot_waiver_service.py::test_filing_after_cutoff_refused` |
| G1-09 | `waiver_service.py:1085` | the per-claim cutoff check before each POST is dropped | red: `test_autopilot_waiver_service.py::test_cutoff_rechecked_before_each_post` |
| G1-10 | `waiver_service.py:980` | _cutoff_open accepts the very millisecond of the cutoff | **SURVIVED** -> F-07 |
| G1-11 | `waiver_service.py:980` | a claim with no cutoff counts as open | **SURVIVED** -> no visible change |
| G1-12 | `waiver_service.py:1091` | STOP / STOP-CLAIMS is not re-read before each POST of a chain | red: `test_autopilot_season_end.py::test_f1b_stop_between_claims_files_no_later_claim` |
| G1-13 | `waiver_service.py:1006` | STOP is not checked at the start of filing a card | **SURVIVED** -> F-23 |
| G1-14 | `waiver_service.py:466` | _stopped() ignores STOP-CLAIMS | red: `test_autopilot_waiver_service.py::test_filing_rechecks_stop_tier_kickoff_eliminated_league` |
| G1-15 | `waiver_service.py:466` | _stopped() ignores STOP | red: `test_autopilot_season_end.py::test_f1b_stop_between_claims_files_no_later_claim` |
| G1-16 | `waiver_service.py:1009` | filing is allowed in the read-only (eliminated) league | red: `test_autopilot_waiver_service.py::test_filing_refuses_eliminated_league` |
| G1-17 | `waiver_service.py:1064` | the filing rebuild forgets the drop the owner picked | red: `test_autopilot_waiver_service.py::test_drop_no_longer_droppable_files_nothing` |
| G1-18 | `waiver_service.py:882` | a dropdown pick is not saved as the card's drop | red: `test_autopilot_waiver_service.py::test_select_repoints_and_keeps_snapshot` |
| G1-19 | `waiver_service.py:880` | a drop re-pick whose new chain is already past its cutoff is accepted | **SURVIVED** -> F-11 |
| G1-20 | `waiver_service.py:922` | a restart does not re-queue a card left in 'filing' | red: `test_autopilot_waiver_service.py::test_restart_resumes_never_refiles` |
| G1-21 | `waiver_service.py:444` | the claims book is not re-read from disk before filing | red: `test_autopilot_waiver_service.py::test_one_drop_per_week` |
| G1-22 | `waiver_service.py:1021` | filing no longer checks that the week is still the card's week / not under way | red: `test_autopilot_season_end.py::test_f2c_filing_after_the_season_rolls_to_18_says_so` |
| G1-23 | `waiver_service.py:1026` | filing ignores a consolation / read-only matchup tier | red: `test_autopilot_waiver_service.py::test_filing_rechecks_stop_tier_kickoff_eliminated_league` |
| G1-24 | `waiver_service.py:968` | the card is not closed after filing (buttons stay live) | red: `test_autopilot_waiver_service.py::test_approve_dry_run_files_nothing` |
| G1-25 | `waiver_service.py:958` | an exception during filing no longer writes STOP-CLAIMS | **SURVIVED** -> F-19 |
| G1-26 | `waiver_service.py:1106` | filed ids are not saved after each claim | **SURVIVED** -> F-26 |
| G1-27 | `waiver_service.py:454` | STOP-CLAIMS keeps only the latest cause, not the first | **SURVIVED** -> F-30 |
| G1-28 | `waiver_service.py:906` | Approve answer says 'filing' in a dry run and 'dry run' when claims are live | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G1-29 | `waiver_service.py:948` | a duplicate queue entry re-runs a finished card | **SURVIVED** -> F-32 |
| G1-30 | `waiver_service.py:1198` | read-back accepts a claim that drops somebody else | red: `test_autopilot_waiver_service.py::test_read_back_by_id_items_and_cancel` |
| G1-31 | `waiver_service.py:839` | a tap on a card still 'posting' is refused | red: `test_autopilot_waiver_service.py::test_tap_on_posting_record_counts` |
| G1-32 | `waiver_service.py:833` | a tap on a card the owner already denied is processed | **SURVIVED** -> F-31 |
| G1-33 | `waiver_service.py:1074` | filing walks the freshly rebuilt chain instead of the card's own adds | red: `test_autopilot_waiver_service.py::test_filed_drop_and_adds_are_last_shown` |
| G1-34 | `waiver_service.py:1061` | the filing rebuild lets adds the owner never saw compete for the chain's places | **SURVIVED** -> F-09 |
| G1-35 | `waiver_service.py:833` | a second Approve tap on an already approved card is processed | red: `test_autopilot_waiver_service.py::test_callback_never_calls_network` |
| G1-36 | `waiver_service.py:912` | Approve is acknowledged but the card is never queued for filing | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G1-37 | `waiver_service.py:352` | a restart forgets the claims book | **SURVIVED** -> no visible change |
| G1-38 | `waiver_service.py:909` | Approve does not move the card to 'approved' | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G1-39 | `waiver_service.py:1069` | the in-memory book is emptied right before filing (stale view) | red: `test_autopilot_waiver_service.py::test_restart_resumes_never_refiles` |
| G1-40 | `waiver_service.py:559` | the card offers adds that a claim already filed this week uses | **SURVIVED** -> F-25 |
| G1-41 | `waiver_service.py:854` | any unknown button value is treated as Approve | **SURVIVED** -> F-02 |

### Group 2: waivers.py and waiver_run.py — the read before each write, the read after it, the week, which outcome row is which claim, a failure half way

| id | file:line | break | result |
|---|---|---|---|
| G2-01 | `waivers.py:148` | a pair gaining exactly 3.00 pts no longer qualifies | red: `test_autopilot_waivers_rank.py::test_gain_threshold` |
| G2-02 | `waivers.py:33` | cap of claims per league per week 2 -> 3 | red: `test_autopilot_waivers_rank.py::test_each_player_once_best_gain_first_and_the_cap` |
| G2-03 | `waivers.py:137` | claims already filed no longer count against the cap | red: `test_autopilot_waivers_rank.py::test_each_player_once_best_gain_first_and_the_cap` |
| G2-04 | `waivers.py:138` | players in claims already filed are used again | red: `test_autopilot_waivers_rank.py::test_each_player_once_best_gain_first_and_the_cap` |
| G2-05 | `waivers.py:83` | a bench player the solver would start is droppable | red: `test_autopilot_chain.py::test_droppables_follow_drop_rules` |
| G2-06 | `waivers.py:87` | a player locked by kickoff (not by ESPN's flag) is droppable | red: `test_autopilot_waivers_rank.py::test_never_drops_ir_or_locked` |
| G2-07 | `waivers.py:90` | Out / Doubtful / bye / unprojected players are droppable | red: `test_autopilot_chain.py::test_droppables_follow_drop_rules` |
| G2-08 | `waivers.py:94` | the HIGHEST projected droppable per position is the drop | red: `test_autopilot_chain.py::test_droppables_capped_at_25` |
| G2-09 | `waivers.py:117` | an add whose game starts this very millisecond is still an add | **SURVIVED** -> F-08 |
| G2-10 | `waivers.py:168` | two claims may share one drop in the per-pair ranker | red: `test_autopilot_waivers_rank.py::test_each_player_once_best_gain_first_and_the_cap` |
| G2-11 | `waivers.py:170` | a FREEAGENT (immediate add) becomes a claim | red: `test_autopilot_waivers_rank.py::test_gain_threshold` |
| G2-12 | `waivers.py:162` | smallest gain first | red: `test_autopilot_waivers_rank.py::test_each_player_once_best_gain_first_and_the_cap` |
| G2-13 | `waivers.py:60` | hundredths truncates instead of rounding | **SURVIVED** -> F-13 |
| G2-14 | `waivers.py:81` | a player on a team whose game has no time yet is droppable | red: `test_autopilot_odd_answers.py::test_f1_in_the_waiver_path_a_game_with_no_date_is_neither_an_add_nor_a_drop` |
| G2-15 | `waiver_run.py:365` | the CLI waiver run refuses week 17 itself | **SURVIVED** -> F-14 |
| G2-16 | `waiver_run.py:379` | the CLI waiver run proceeds once some but not all games have started | red: `test_autopilot_waivers_run.py::test_week_under_way_files_nothing` |
| G2-17 | `waiver_run.py:385` | the CLI waiver run writes in the read-only league | red: `test_autopilot_waivers_run.py::test_waivers_eliminated_league_and_consolation_read_only` |
| G2-18 | `waiver_run.py:467` | the CLI waiver run files claims without --apply-claims | red: `test_autopilot_waivers_run.py::test_waivers_dry_run_never_posts` |
| G2-19 | `waiver_run.py:467` | the CLI waiver run files claims while STOP is present | red: `test_autopilot_waivers_run.py::test_claim_refused_sets_stop_claims` |
| G2-20 | `waiver_run.py:475` | the CLI run POSTs a claim already in the book | **SURVIVED** -> no visible change |
| G2-21 | `waiver_run.py:390` | the CLI run ignores claims already filed this week when ranking | red: `test_autopilot_waivers_run.py::test_cap_two_claims_per_week_counts_filed` |
| G2-22 | `waiver_run.py:494` | after a failed claim the CLI run goes on to POST the next claim | red: `test_autopilot_waivers_run.py::test_claim_refused_sets_stop_claims` |
| G2-23 | `waiver_run.py:529` | a 4xx answer to a claim write is read on as success | red: `test_autopilot_waiver_book.py::test_post_claim_ids_unconfirmed_returns_cause` |
| G2-24 | `waiver_run.py:539` | an answer with id: true counts as an id | red: `test_autopilot_waiver_book.py::test_post_claim_ids_unconfirmed_returns_cause` |
| G2-25 | `waiver_run.py:528` | an exception during the claim POST is read as success | red: `test_autopilot_waiver_book.py::test_post_claim_ids_unconfirmed_returns_cause` |
| G2-26 | `waiver_run.py:247` | drops_this_week returns the adds | red: `test_autopilot_waiver_book.py::test_drops_this_week` |
| G2-27 | `waiver_run.py:191` | this_week returns claims of every week | red: `test_autopilot_waiver_book.py::test_book_old_file_loads_and_has_drop_none` |
| G2-28 | `waiver_run.py:191` | this_week returns claims of every league | red: `test_autopilot_waiver_book.py::test_book_old_file_loads_and_has_drop_none` |
| G2-29 | `waiver_service.py:1168` | the claim read-back gets one attempt instead of four | red: `test_autopilot_waiver_service.py::test_read_back_by_id_items_and_cancel` |
| G2-30 | `waiver_service.py:1192` | read-back accepts a claim ESPN lists as FAILED / EXECUTED | **SURVIVED** -> F-16 |
| G2-31 | `waiver_service.py:1196` | read-back accepts a claim that adds somebody else | **SURVIVED** -> F-22 |
| G2-32 | `waiver_service.py:1200` | read-back accepts a claim that was cancelled | red: `test_autopilot_waiver_service.py::test_read_back_by_id_items_and_cancel` |
| G2-33 | `waiver_service.py:1202` | read-back accepts a claim of another team | **SURVIVED** -> no visible change |
| G2-34 | `waiver_service.py:1190` | read-back: a claim missing from ESPN's list is not a problem | red: `test_autopilot_waiver_service.py::test_read_back_by_id_items_and_cancel` |
| G2-35 | `waiver_service.py:1314` | outcome: the claim row itself can be its own process row | **SURVIVED** -> no visible change |
| G2-36 | `waiver_service.py:1315` | outcome: another team's process row for the same add and drop is taken as ours | red: `test_autopilot_waiver_service.py::test_outcome_ignores_other_team_and_other_drop_process_rows` |
| G2-37 | `waiver_service.py:1317` | outcome: the process row is matched on the add only (any drop) | red: `test_autopilot_waiver_service.py::test_outcome_ignores_other_team_and_other_drop_process_rows` |
| G2-38 | `waiver_service.py:1320` | outcome: the OLDEST process row wins instead of the newest | red: `test_autopilot_waiver_service.py::test_outcome_picks_latest_of_several_process_rows` |
| G2-39 | `waiver_service.py:1303` | outcome: 'ours' is true whenever somebody holds the add | red: `test_autopilot_waiver_service.py::test_outcome_ignores_other_team_and_other_drop_process_rows` |
| G2-40 | `waiver_service.py:1226` | outcome rows are logged before the waivers have run | **SURVIVED** -> F-33 |
| G2-41 | `waiver_service.py:1254` | outcome: every claim waits only for the card's earliest process time | red: `test_autopilot_season_end.py::test_f3_a_later_dated_claim_is_not_logged_before_it_has_run` |
| G2-42 | `waiver_service.py:1267` | outcome rows already logged are not remembered (logged again each pass) | red: `test_autopilot_season_end.py::test_f3_a_later_dated_claim_is_not_logged_before_it_has_run` |
| G2-43 | `waiver_service.py:1240` | outcome looks for the process row in the week before, not after | red: `test_autopilot_waiver_service.py::test_outcome_reads_week_plus_one_when_claim_week_has_no_process_row` |
| G2-44 | `waiver_service.py:1219` | no outcome is logged for a card that ended 'failed' after filing a first claim | red: `test_autopilot_season_end.py::test_rehearsal_f3_a_claim_filed_on_a_failed_card_gets_its_outcome_row` |
| G2-45 | `waiver_service.py:1257` | outcome: an undecided claim is logged as no-outcome-row at once | red: `test_autopilot_season_end.py::test_f3_a_later_dated_claim_is_not_logged_before_it_has_run` |
| G2-46 | `waiver_service.py:1067` | the fresh read just before filing no longer decides which adds are still fileable | red: `test_autopilot_waiver_service.py::test_filing_skips_add_no_longer_on_waivers` |
| G2-47 | `waiver_service.py:1176` | read-back checks only the first filed claim | **SURVIVED** -> F-18 |
| G2-48 | `waiver_service.py:1118` | the read-back after filing is skipped | red: `test_autopilot_waiver_service.py::test_read_back_by_id_items_and_cancel` |
| G2-49 | `waiver_service.py:1102` | after a failed claim POST the chain goes on to the next claim | red: `test_autopilot_season_end.py::test_rehearsal_f3_a_claim_filed_on_a_failed_card_gets_its_outcome_row` |
| G2-50 | `waiver_service.py:1112` | claims filed before a mid-chain failure are not recorded on the card | **SURVIVED** -> no visible change |
| G2-51 | `waiver_service.py:1171` | the read-back reads last week's transactions | **SURVIVED** -> F-20 |
| G2-52 | `waiver_service.py:1229` | outcomes are read from last week's transactions | **SURVIVED** -> F-21 |
| G2-53 | `waiver_run.py:389` | the CLI waiver run reads next week's free agents | red: `test_autopilot_waivers_run.py::test_claim_body_shape` |

### Group 3: chain.py and waiver_inputs.py — order of claims, shared drop, who may be dropped, chance one lands, cutoff, depth, players ahead in line

| id | file:line | break | result |
|---|---|---|---|
| G3-01 | `chain.py:49` | later counted weeks weigh 1.0 instead of 0.5 | red: `test_autopilot_card_advice.py::test_default_drop_is_the_lowest_weighted_score_not_the_lowest_this_week` |
| G3-02 | `chain.py:165` | an add with a bye in a later counted week is no longer excluded | red: `test_autopilot_chain.py::test_score_none_on_bye_or_zero` |
| G3-03 | `chain.py:185` | a drop with a bye later has no score | red: `test_autopilot_card_advice.py::test_default_drop_is_the_lowest_weighted_score_not_the_lowest_this_week` |
| G3-04 | `chain.py:168` | the role factor is never applied to the add's score | red: `test_autopilot_chain.py::test_factor_multiplies_add_score` |
| G3-05 | `chain.py:389` | a link gaining exactly 3.00 over the drop is no longer a link | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G3-06 | `chain.py:389` | an add at another position can be chained to the drop | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G3-07 | `chain.py:391` | the chain is ordered worst gain first | red: `test_autopilot_card_advice.py::test_land_chance_with_several_links_is_one_minus_the_product_of_gone` |
| G3-08 | `chain.py:398` | a dropdown pick may be any rostered player, a starter included | red: `test_autopilot_chain.py::test_repoint_to_non_droppable_raises` |
| G3-09 | `chain.py:425` | the highest-scored droppable per position is the default drop | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G3-10 | `chain.py:433` | the default drop is the one with the smallest first gain | red: `test_autopilot_card_advice.py::test_one_counted_week_picks_the_this_week_lowest_as_before` |
| G3-11 | `chain.py:326` | chance one lands is reported as the chance all are gone | red: `test_autopilot_card_advice.py::test_land_chance_is_the_chance_one_link_is_still_there` |
| G3-12 | `chain.py:452` | the filing rebuild applies the depth cut (an approved third add is dropped) | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G3-13 | `chain.py:454` | a chain may hold five links | red: `test_autopilot_card_advice.py::test_land_chance_with_several_links_is_one_minus_the_product_of_gone` |
| G3-14 | `chain.py:63` | no second add is kept once the first lands with 90% | red: `test_autopilot_card_advice.py::test_nobody_ahead_means_one_backup_and_no_more` |
| G3-15 | `chain.py:61` | backups are added until 99% not 90% | red: `test_autopilot_card_advice.py::test_depth_stops_when_the_chain_is_likely_to_land` |
| G3-16 | `chain.py:288` | the ownership trend term is always full | red: `test_autopilot_card_advice.py::test_land_chance_is_the_chance_one_link_is_still_there` |
| G3-17 | `chain.py:289` | the hole bonus goes to teams without a hole | red: `test_autopilot_card_advice.py::test_land_chance_is_the_chance_one_link_is_still_there` |
| G3-18 | `chain.py:291` | idle discount goes to active teams | red: `test_autopilot_card_advice.py::test_land_chance_is_the_chance_one_link_is_still_there` |
| G3-19 | `chain.py:293` | the per-team ceiling P_MAX is gone | **SURVIVED** -> no visible change |
| G3-20 | `chain.py:294` | gone chance reports the chance NOT gone | red: `test_autopilot_card_advice.py::test_land_chance_is_the_chance_one_link_is_still_there` |
| G3-21 | `chain.py:469` | a link's cutoff is two hours AFTER the waiver run | red: `test_autopilot_card_advice.py::test_all_links_past_their_cutoff_post_nothing_and_say_so_once` |
| G3-22 | `chain.py:482` | the card's deadline is the LATEST link cutoff | red: `test_autopilot_card_advice.py::test_one_link_still_open_posts_nothing_now_and_a_card_later` |
| G3-23 | `chain.py:365` | FREEAGENT players enter the claim chain | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G3-24 | `chain.py:265` | 'vs your starter' names the strongest starter, not the weakest | red: `test_autopilot_chain.py::test_starter_comparison_lowest_eligible_starter` |
| G3-25 | `chain.py:51` | the dropdown holds 26 options (Discord's limit is 25) | red: `test_autopilot_chain.py::test_droppables_capped_at_25` |
| G3-26 | `chain.py:359` | players already used by filed claims are offered again as drops | red: `test_autopilot_chain.py::test_excluded_ids_are_not_reused` |
| G3-27 | `chain.py:364` | adds already claimed this week are chained again | red: `test_autopilot_chain.py::test_excluded_ids_are_not_reused` |
| G3-29 | `chain.py:285` | the trend term is not capped at 1 | red: `test_autopilot_chain.py::test_gone_chance_math` |
| G3-30 | `waiver_inputs.py:86` | claim_week allows week 18 | red: `test_autopilot_season_end.py::test_f2b_service_posts_no_week_18_card` |
| G3-31 | `waiver_inputs.py:88` | a game starting this very millisecond does not make the week 'under way' | red: `test_autopilot_waiver_inputs.py::test_claim_week_none_after_a_kickoff` |
| G3-32 | `waiver_inputs.py:96` | a consolation tier takes claims | red: `test_autopilot_waiver_inputs.py::test_counted_weeks_later_writable_periods_count` |
| G3-33 | `waiver_inputs.py:127` | counted weeks reach week 18 | red: `test_autopilot_waiver_inputs.py::test_counted_weeks_later_writable_periods_count` |
| G3-34 | `waiver_inputs.py:127` | this week is counted twice | red: `test_autopilot_odd_answers.py::test_f1_the_service_never_offers_a_drop_on_an_unknown_game` |
| G3-35 | `waiver_inputs.py:162` | a team with exactly enough starters has a hole | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G3-36 | `waiver_inputs.py:160` | an Out / IR player counts as a startable body for hole detection | red: `test_autopilot_waiver_inputs.py::test_holes_by_exact_slots` |
| G3-37 | `waiver_inputs.py:55` | a team is 'active' only if it moved in 3 days | red: `test_autopilot_waiver_inputs.py::test_active_last_14_days` |
| G3-38 | `waiver_inputs.py:171` | a failed or pending claim makes a team look active | **SURVIVED** -> F-28 |
| G3-39 | `waiver_inputs.py:202` | teams BEHIND the owner are counted as ahead of him | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G3-40 | `waiver_inputs.py:387` | only this week's transactions are read for team activity | red: `test_autopilot_waiver_inputs.py::test_gather_reads_three_periods` |
| G3-41 | `waiver_inputs.py:327` | an add that clears the bar only with the role factor is not a candidate | **SURVIVED** -> F-12 |
| G3-42 | `waiver_inputs.py:424` | a depth-chart teammate now on another team still counts as ahead | red: `test_autopilot_card_advice.py::test_out_player_who_left_the_team_gives_no_factor_and_costs_no_news` |
| G3-44 | `chain.py:224` | a dropdown cut at 25 keeps arbitrary players instead of each position's lowest first | red: `test_autopilot_chain.py::test_droppables_capped_at_25` |
| G3-45 | `waiver_inputs.py:207` | teams ahead never have holes | red: `test_autopilot_waiver_inputs.py::test_teams_ahead_by_rank_and_none_rank` |
| G3-46 | `waiver_inputs.py:202` | every other team is counted as ahead, even those behind the owner | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G3-47 | `chain.py:325` | chance one lands sums the gone chances | red: `test_autopilot_card_advice.py::test_land_chance_is_the_chance_one_link_is_still_there` |
| G3-48 | `waiver_inputs.py:392` | the owner's own waiver rank is unknown (pessimistic: everyone is ahead) | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |

### Group 4: lineup.py and run.py — locked, injured, bye and doubtful players, slots, which moves are written and when, STOP, the last week

| id | file:line | break | result |
|---|---|---|---|
| G4-01 | `lineup.py:97` | a player kicking off within two minutes is not treated as locked | red: `test_autopilot_solver.py::test_locked_starter_never_moves` |
| G4-02 | `lineup.py:97` | locked needs both ESPN's flag and a past kickoff | red: `test_autopilot_odd_answers.py::test_f1_an_out_starter_ESPN_has_locked_is_left_where_he_is` |
| G4-03 | `lineup.py:97` | a kickoff exactly two minutes away is not locked | red: `test_autopilot_solver.py::test_locked_starter_never_moves` |
| G4-04 | `lineup.py:40` | a DOUBTFUL starter is no longer benched | red: `test_autopilot_solver.py::test_known_status_vocabulary` |
| G4-05 | `lineup.py:40` | an OUT starter is no longer benched | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G4-06 | `lineup.py:111` | a player on bye is startable | red: `test_autopilot_chain.py::test_droppables_follow_drop_rules` |
| G4-07 | `lineup.py:115` | a player projected exactly 0 is startable | red: `test_autopilot_solver.py::test_bye_and_zero_projection_are_benched` |
| G4-08 | `lineup.py:133` | an unstartable player adds his projection to the lineup total | red: `test_autopilot_solver.py::test_empty_slot_is_filled_even_by_an_unstartable_player` |
| G4-09 | `lineup.py:310` | a projection-only gain of exactly 0.5 is dropped as noise | **SURVIVED** -> F-15 |
| G4-10 | `lineup.py:321` | a guard move (bench an OUT starter) is dropped when its gain is under 0.5 | red: `test_autopilot_solver.py::test_control_without_empty_slot_benches_the_out_starter` |
| G4-11 | `lineup.py:233` | IR players become movable (moved into starting slots) | **SURVIVED** -> no visible change |
| G4-12 | `lineup.py:236` | players on a game with no time yet are moved for projection | red: `test_autopilot_odd_answers.py::test_f1_a_bench_player_on_a_game_with_no_date_is_not_promoted` |
| G4-13 | `lineup.py:260` | an Out player is as good as a healthy one for filling a slot | **SURVIVED** -> no visible change |
| G4-14 | `lineup.py:264` | no preference for leaving players where they are (extra, pointless moves) | red: `test_autopilot_notices.py::test_f5_two_different_changes_have_different_titles_the_same_change_the_same` |
| G4-15 | `lineup.py:296` | moves to the bench are no longer written first | red: `test_autopilot_odd_answers.py::test_f7_the_lineup_run_asks_no_news_for_a_defense` |
| G4-16 | `lineup.py:309` | an empty starting slot is no longer filled when the gain is under 0.5 | red: `test_autopilot_solver.py::test_small_change_that_fills_an_empty_slot_with_a_healthy_player_is_made` |
| G4-17 | `lineup.py:211` | a pro team missing from the schedule reads as a game in the past, not a bye | **SURVIVED** -> F-03 |
| G4-18 | `run.py:676` | the lineup is written in a dry run | red: `test_autopilot_notices.py::test_f5_not_made_and_dry_run_notices_name_the_players_before_any_stop_suffix` |
| G4-19 | `run.py:676` | the lineup is written while STOP is present | red: `test_autopilot_notices.py::test_f5_not_made_and_dry_run_notices_name_the_players_before_any_stop_suffix` |
| G4-20 | `run.py:674` | STOP is not re-read right before the write | red: `test_autopilot_season_end.py::test_f1a_stop_written_mid_pass_stops_the_next_leagues_lineup` |
| G4-21 | `run.py:648` | a guard move (OUT starter) waits until 90 minutes before kickoff | red: `test_autopilot_run.py::test_guard_moves_do_not_wait` |
| G4-22 | `run.py:648` | projection-only moves are written a day before kickoff | red: `test_autopilot_run.py::test_projection_moves_wait_for_90_minutes` |
| G4-23 | `run.py:56` | the run looks only one hour ahead for a kickoff | red: `test_autopilot_run.py::test_three_hour_window_edge` |
| G4-24 | `run.py:605` | lineup writes are allowed after the last scoring period | red: `test_autopilot_season_end.py::test_f2a_lineup_writes_nothing_in_week_18` |
| G4-25 | `run.py:67` | the last scoring period is 18 | red: `test_autopilot_odd_answers.py::test_f3_after_the_last_scoring_period_says_nothing` |
| G4-26 | `run.py:603` | lineup writes are allowed in the read-only league | red: `test_autopilot_odd_answers.py::test_f4_a_read_only_league_sends_none` |
| G4-27 | `run.py:604` | lineup writes are allowed in a consolation bracket | red: `test_autopilot_odd_answers.py::test_f3_an_unknown_tier_keeps_the_lineup_read_only_and_says_so_once` |
| G4-28 | `run.py:944` | the read-back after the lineup write is not compared | red: `test_autopilot_notices.py::test_f6_an_unreadable_or_unconfirmed_write_says_the_change_may_have_been_made` |
| G4-29 | `run.py:932` | a non-2xx answer to the lineup write is read on | red: `test_autopilot_notices.py::test_f6_a_refused_write_says_nobody_was_moved` |
| G4-30 | `run.py:948` | an exception between the lineup write and its read-back counts as success | red: `test_autopilot_notices.py::test_f6_an_unreadable_or_unconfirmed_write_says_the_change_may_have_been_made` |
| G4-31 | `run.py:572` | after a lineup STOP the next league is still processed | **SURVIVED** -> F-24 |
| G4-32 | `run.py:413` | the 'writes stopped' notice loses its urgent priority | red: `test_autopilot_notify_title.py::test_stop_notice_is_priority_5` |
| G4-33 | `run.py:357` | a cached pro schedule is trusted forever (a moved game is never re-read) | red: `test_autopilot_run.py::test_no_kickoff_within_3h_reads_no_league` |
| G4-34 | `run.py:59` | the lineup read-back gets one try, not four | red: `test_autopilot_run.py::test_readback_mismatch_sets_stop_and_blocks_later_writes` |
| G4-35 | `run.py:588` | projection-only moves wait for the latest moved kickoff, not the earliest | **SURVIVED** -> F-10 |
| G4-36 | `run.py:727` | a locked starter counts as a disputed lock (needless schedule re-read) | red: `test_autopilot_odd_answers.py::test_f10_no_re_read_when_nothing_disagrees` |
| G4-37 | `run.py:619` | a stale schedule is never re-read when an Out starter's game looks over | red: `test_autopilot_odd_answers.py::test_f10_a_postponed_game_is_re_read_once_and_the_guard_writes` |
| G4-38 | `run.py:519` | STOP is not read at the start of the lineup run | red: `test_autopilot_run.py::test_stop_file_blocks_writes_but_logs_and_says_so` |
| G4-39 | `run.py:929` | the read-back compares against the OLD lineup | red: `test_autopilot_notices.py::test_f2_a_notice_the_relay_refused_arrives_later_exactly_once` |
| G4-40 | `lineup.py:246` | slots held by locked players are offered again (overfilled lineup) | red: `test_autopilot_odd_answers.py::test_f1_a_healthy_starter_on_a_game_with_no_date_stays_and_is_reported` |
| G4-41 | `lineup.py:255` | a player may be moved into a slot he is not eligible for | red: `test_autopilot_chain.py::test_chain_shares_one_drop_best_first` |
| G4-42 | `run.py:928` | the lineup POST sends from and to slots swapped | red: `test_autopilot_notices.py::test_f2_a_notice_the_relay_refused_arrives_later_exactly_once` |

### Group 5: waiver_card.py, news_factor.py, projection_history.py — what the card says against what is filed, the factors and their limits, old readings

| id | file:line | break | result |
|---|---|---|---|
| G5-01 | `waiver_card.py:279` | the card names the LAST link's cutoff as the deadline | **SURVIVED** -> F-17 |
| G5-02 | `waiver_card.py:201` | points on the card are shown x10 | red: `test_autopilot_waiver_card.py::test_render_lines_and_order` |
| G5-03 | `waiver_card.py:209` | percentages on the card are off by a factor 10 | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G5-04 | `waiver_card.py:242` | the card shows the add's score as the gain over the drop | red: `test_autopilot_waiver_card.py::test_render_lines_and_order` |
| G5-05 | `waiver_card.py:293` | no option is marked as Audible's pick in the dropdown | red: `test_autopilot_waiver_card.py::test_render_lines_and_order` |
| G5-06 | `waiver_card.py:228` | when the body is too long, the decision lines are cut first | red: `test_autopilot_waiver_card.py::test_render_body_cut_3500` |
| G5-07 | `waiver_card.py:283` | 'Left out' lists the adds that are still in the chain | red: `test_autopilot_waiver_card.py::test_render_left_out_only_from_previous_max_5` |
| G5-08 | `waiver_card.py:113` | the snapshot (what is filed) lists the claims in reverse of the card's order | red: `test_autopilot_card_advice.py::test_filing_files_every_link_the_card_showed` |
| G5-09 | `waiver_card.py:180` | 12 o'clock is shown as 0:00 | red: `test_autopilot_waiver_card.py::test_render_eastern_time` |
| G5-10 | `waiver_card.py:179` | times are shown in UTC but labelled with an Eastern zone | red: `test_autopilot_waiver_card.py::test_render_eastern_time` |
| G5-11 | `waiver_card.py:187` | news age is ten times too big | red: `test_autopilot_waiver_card.py::test_render_lines_and_order` |
| G5-12 | `waiver_card.py:86` | a restart forgets the card's cutoff | red: `` |
| G5-13 | `waiver_card.py:489` | the oldest card, not the newest, is 'current' | red: `test_autopilot_waiver_card.py::test_store_current_next_seq_and_update` |
| G5-14 | `waiver_card.py:529` | card states can move in any order | red: `test_autopilot_waiver_card.py::test_store_transitions_refuse_illegal` |
| G5-15 | `waiver_card.py:37` | the card never says which adds were left out | red: `test_autopilot_waiver_card.py::test_render_left_out_only_from_previous_max_5` |
| G5-16 | `waiver_card.py:272` | a card is built for a chain with no deadline | red: `test_autopilot_card_advice.py::test_no_waiver_date_is_a_no_card_without_a_notice` |
| G5-17 | `waiver_card.py:278` | the card shows the chance none lands as 'chance one lands' | red: `test_autopilot_card_advice.py::test_the_card_prints_the_chance_one_lands` |
| G5-19 | `news_factor.py:29` | the role factor is 1.5 instead of 1.15 | red: `test_autopilot_news_factor.py::test_role_factor_out_starter_unchanged_projection` |
| G5-20 | `news_factor.py:30` | a DOUBTFUL teammate ahead of the add triggers the factor | red: `test_autopilot_news_factor.py::test_role_factor_out_starter_unchanged_projection` |
| G5-21 | `news_factor.py:229` | the factor applies even when ESPN already moved the add's projection | red: `test_autopilot_news_factor.py::test_role_factor_projection_moved` |
| G5-22 | `news_factor.py:226` | the earlier reading may be for another week | red: `test_autopilot_news_factor.py::test_role_factor_other_week_reading_ignored` |
| G5-23 | `news_factor.py:172` | a follow-up news item on an old injury dates a new status | red: `test_autopilot_news_factor.py::test_teammate_out_since_before_the_first_read_is_dated_by_the_item_unless_a_follow_up` |
| G5-24 | `news_factor.py:146` | the out status is dated by the last healthy reading, not the first out one | red: `test_autopilot_news_factor.py::test_role_factor_uses_status_since_without_news` |
| G5-25 | `news_factor.py:123` | players of other teams count as ahead of the add on the depth chart | red: `test_autopilot_news_factor.py::test_depth_ahead_same_team_and_position_lower_rank` |
| G5-26 | `news_factor.py:123` | a player ranked level with the add counts as ahead of him | **SURVIVED** -> F-06 |
| G5-27 | `news_factor.py:32` | kickers get a role factor | red: `test_autopilot_news_factor.py::test_depth_ahead_kicker_and_dst_none` |
| G5-29 | `projection_history.py:22` | history keeps only 2 readings per player | red: `test_autopilot_news_factor.py::test_follow_up_item_does_not_date_a_status_espn_already_priced_in` |
| G5-30 | `projection_history.py:23` | history is pruned after 3.6 hours | red: `test_autopilot_projection_history.py::test_prune_21_days` |
| G5-31 | `projection_history.py:113` | prune keeps the OLD readings and drops the new | red: `test_autopilot_projection_history.py::test_prune_21_days` |
| G5-32 | `projection_history.py:79` | a reading made at the same instant as the news counts as 'before' it | hang: killed by the 240 s limit (the test never returns) |
| G5-33 | `projection_history.py:79` | last_before ignores the week asked for | red: `test_autopilot_news_factor.py::test_role_factor_other_week_reading_ignored` |
| G5-34 | `projection_history.py:66` | readings are not time-ordered | **SURVIVED** -> no visible change |
| G5-35 | `projection_history.py:71` | record() does not sort before trimming | **SURVIVED** -> no visible change |
| G5-36 | `projection_history.py:139` | an unknown history version is read as if it were version 1 | red: `test_autopilot_projection_history.py::test_unknown_version_raises` |
| G5-37 | `projection_history.py:47` | a malformed history row is padded instead of skipped | red: `test_autopilot_projection_history.py::test_round_trip_and_bad_row_skipped` |
| G5-39 | `projection_history.py:66` | readings are never put in time order (both sorts removed) | **SURVIVED** -> F-27 |

### Group 6: the ESPN adapter (`adapters/espn.py`, `draft/sync.py:espn_my_team_id`) — the body of each write, odd or missing fields, refused sign-in, season and league

| id | file:line | break | result |
|---|---|---|---|
| G6-01 | `espn.py:1007` | the waiver claim body bids 1 instead of 0 | red: `test_autopilot_waiver_inputs.py::test_post_waiver_cancel_body` |
| G6-02 | `espn.py:1009` | the claim body adds the drop and drops the add | red: `test_autopilot_odd_answers.py::test_f7_the_claim_body_carries_the_negative_ids` |
| G6-03 | `espn.py:1005` | the claim body names scoringPeriodId week + 1 | red: `test_autopilot_waiver_inputs.py::test_post_waiver_cancel_body` |
| G6-04 | `espn.py:1001` | the claim body says isLeagueManager true | red: `test_autopilot_waiver_inputs.py::test_post_waiver_cancel_body` |
| G6-05 | `espn.py:1009` | the claim's ADD item goes to another team id | red: `test_autopilot_odd_answers.py::test_f7_the_claim_body_carries_the_negative_ids` |
| G6-06 | `espn.py:1010` | the claim's DROP item comes from nobody | red: `test_autopilot_odd_answers.py::test_f7_the_claim_body_carries_the_negative_ids` |
| G6-07 | `espn.py:861` | the lineup body names last week | red: `test_autopilot_adapter.py::test_lineup_body_shape` |
| G6-08 | `espn.py:867` | the lineup body swaps from and to slots | red: `test_autopilot_adapter.py::test_lineup_body_shape` |
| G6-09 | `espn.py:858` | the lineup body writes to the next team | red: `test_autopilot_adapter.py::test_lineup_body_shape` |
| G6-10 | `espn.py:1027` | the cancel body names no claim | red: `test_autopilot_waiver_inputs.py::test_post_waiver_cancel_body` |
| G6-11 | `espn.py:2047` | writes go to the reads host | red: `test_autopilot_adapter.py::test_the_write_is_returned_not_judged` |
| G6-12 | `espn.py:2044` | writes go to last season | red: `test_autopilot_run.py::test_guard_move_is_written_and_read_back` |
| G6-13 | `espn.py:1196` | reads go to the next league id | red: `test_espn.py::test_empty_pool_raises_instead_of_becoming_an_empty_board` |
| G6-14 | `espn.py:2044` | writes go to the next league id | red: `test_autopilot_adapter.py::test_the_write_is_returned_not_judged` |
| G6-15 | `espn.py:1214` | a 403 on a read is no longer 'sign-in refused' | red: `test_autopilot_adapter.py::test_reads_raise_auth_error_on_401_and_403` |
| G6-16 | `espn.py:2008` | a refused sign-in on the schedule read is a plain HTTP error (not an auth notice) | red: `test_autopilot_adapter.py::test_reads_raise_auth_error_on_401_and_403` |
| G6-17 | `espn.py:2084` | post_waiver_claim does not check for cookies | **SURVIVED** -> no visible change |
| G6-18 | `espn.py:2071` | post_lineup does not check for cookies | red: `test_autopilot_adapter.py::test_missing_cookies_never_reach_the_write_host` |
| G6-19 | `espn.py:2031` | an empty free-agent list reads as nobody being available | red: `test_autopilot_odd_answers.py::test_f2_the_real_adapter_raises_on_a_free_agent_read_with_no_players` |
| G6-20 | `espn.py:948` | a free-agent item with any status (rostered players too) becomes an add | **SURVIVED** -> F-34 |
| G6-21 | `espn.py:951` | a free-agent item with onTeamId set (rostered) becomes an add | red: `test_autopilot_waivers_rank.py::test_parser_keeps_only_unrostered_players_with_a_week_projection` |
| G6-22 | `espn.py:562` | the 'projection' is read from the ACTUAL points item | red: `test_autopilot_adapter.py::test_roster_entries_from_fixture` |
| G6-23 | `espn.py:564` | a projection of any scoring period stands in for this week's | red: `test_autopilot_adapter.py::test_roster_entries_from_fixture` |
| G6-24 | `espn.py:561` | a projection of any season stands in | red: `test_autopilot_adapter.py::test_no_projection_item_means_no_projection` |
| G6-25 | `espn.py:563` | a season total stands in for the week's projection | **SURVIVED** -> no visible change |
| G6-26 | `espn.py:566` | projection read from the wrong field | red: `test_autopilot_adapter.py::test_roster_entries_from_fixture` |
| G6-27 | `espn.py:838` | an empty schedule reads as everybody on bye | red: `test_autopilot_adapter.py::test_pro_schedule_from_fixture` |
| G6-28 | `espn.py:834` | a game with no usable date is silently a bye | red: `test_autopilot_odd_answers.py::test_f1_a_healthy_starter_on_a_game_with_no_date_stays_and_is_reported` |
| G6-29 | `espn.py:473` | scoring period and matchup period are swapped | red: `test_autopilot_odd_answers.py::test_f3_after_the_last_scoring_period_says_nothing` |
| G6-30 | `espn.py:438` | an away-team matchup is not found (tier None, read-only) | red: `test_autopilot_adapter.py::test_league_week_from_fixture` |
| G6-31 | `espn.py:442` | a matchup with no tier reads as NONE (writable) | red: `test_autopilot_odd_answers.py::test_f3_matchup_tier_tells_no_matchup_from_no_tier` |
| G6-32 | `espn.py:475` | an unreadable week reads as 0 (guard dropped) | red: `test_autopilot_adapter.py::test_league_week_without_a_week_is_an_error` |
| G6-33 | `espn.py:596` | the roster read takes the first team's roster, whoever's | red: `test_autopilot_adapter.py::test_roster_entries_from_fixture` |
| G6-34 | `espn.py:616` | ESPN's lineupLocked flag is ignored | red: `test_autopilot_odd_answers.py::test_f1_an_out_starter_ESPN_has_locked_is_left_where_he_is` |
| G6-35 | `espn.py:621` | the roster read drops every injury status | red: `test_autopilot_adapter.py::test_roster_entries_from_fixture` |
| G6-36 | `espn.py:615` | every rostered player is read as benched | red: `test_autopilot_adapter.py::test_roster_entries_from_fixture` |
| G6-37 | `espn.py:1953` | the roster read has no cache-buster | red: `test_autopilot_adapter.py::test_roster_read_asks_for_this_week_with_a_cache_buster` |
| G6-38 | `espn.py:1953` | the roster read does not ask for the scoring period | red: `test_autopilot_adapter.py::test_roster_read_asks_for_this_week_with_a_cache_buster` |
| G6-39 | `espn.py:1988` | the transactions read does not ask for the period | red: `test_autopilot_waiver_inputs.py::test_get_transactions_filter_header` |
| G6-40 | `espn.py:2024` | the free-agent read does not ask for the week | red: `test_autopilot_chain.py::test_get_free_agents_passes_weeks` |
| G6-41 | `espn.py:721` | any transaction naming the claim counts as its cancel | red: `test_autopilot_waiver_inputs.py::test_is_cancel_of` |
| G6-43 | `espn.py:526` | waiver rank 0 is unknown | **SURVIVED** -> no visible change |
| G6-44 | `sync.py:215` | the first team is 'mine', whoever owns it | red: `test_autopilot_adapter.py::test_league_week_from_fixture` |
| G6-45 | `sync.py:212` | SWID match is case-sensitive | **SURVIVED** -> no visible change |
| G6-47 | `espn.py:771` | the transactions read no longer asks for WAIVER rows | red: `test_autopilot_waiver_inputs.py::test_get_transactions_filter_header` |
| G6-48 | `espn.py:860` | the lineup body carries no memberId | red: `test_autopilot_adapter.py::test_lineup_body_shape` |
| G6-49 | `espn.py:1006` | the claim body proposes instead of executing | red: `test_autopilot_waiver_book.py::test_add_pending_link_before_post` |
| G6-50 | `espn.py:2053` | the write drops the X-Fantasy-Source header | red: `test_autopilot_adapter.py::test_the_write_is_returned_not_judged` |

### Group 7: cli.py (and the options/defaults it feeds) — defaults that write nothing

| id | file:line | break | result |
|---|---|---|---|
| G7-01 | `cli.py:45` | lineup --apply defaults to on | red: `test_autopilot_cli.py::test_defaults_are_a_dry_run_in_the_local_state_dir` |
| G7-02 | `cli.py:76` | waivers --apply-claims defaults to on | red: `test_autopilot_waivers_cli.py::test_defaults_are_a_dry_run_in_the_local_state_dir` |
| G7-03 | `cli.py:118` | waiver-service --apply-claims defaults to on | red: `test_autopilot_waiver_service.py::test_cli_passes_options_to_the_service` |
| G7-04 | `cli.py:139` | the service always gets apply_claims=True | red: `test_autopilot_waiver_service.py::test_cli_passes_options_to_the_service` |
| G7-05 | `cli.py:147` | the waivers command always gets apply_claims=True | red: `test_autopilot_waivers_cli.py::test_defaults_are_a_dry_run_in_the_local_state_dir` |
| G7-06 | `cli.py:155` | the lineup command always gets apply=True | red: `test_autopilot_cli.py::test_defaults_are_a_dry_run_in_the_local_state_dir` |
| G7-07 | `cli.py:61` | waivers: --apply abbreviates to --apply-claims | red: `test_autopilot_waivers_cli.py::test_waivers_rejects_apply_flag` |
| G7-08 | `cli.py:92` | waiver-service: --apply abbreviates to --apply-claims | hang: killed by the 240 s limit (the test never returns) |
| G7-09 | `run.py:80` | LineupOptions.apply defaults to True | **SURVIVED** -> no visible change |
| G7-10 | `waiver_run.py:82` | WaiverOptions.apply_claims defaults to True | **SURVIVED** -> no visible change |
| G7-11 | `waiver_service.py:307` | ServiceOptions.apply_claims defaults to True | **SURVIVED** -> no visible change |
| G7-12 | `waiver_service.py:1436` | serve() passes apply_claims=True | **SURVIVED** -> F-01 |
| G7-13 | `cli.py:162` | an unexpected error exits 0 | red: `test_autopilot_cli.py::test_an_unexpected_error_prints_the_traceback_and_exits_1` |
| G7-14 | `waiver_service.py:1420` | the service accepts a non-ESPN league | hang: killed by the 240 s limit (the test never returns) |
| G7-15 | `waiver_service.py:1425` | the service starts with no relay URL | red: `test_autopilot_waiver_service.py::test_cli_refuses_bad_arguments` |
| G7-16 | `waiver_service.py:1428` | --every-minutes 0 is accepted (busy loop) | hang: killed by the 240 s limit (the test never returns) |
| G7-17 | `cli.py:109` | the service defaults its state dir to ./autopilot-state | **SURVIVED** -> F-05 |
| G7-18 | `cli.py:41` | lineup with no --league picks a league | red: `test_autopilot_cli.py::test_defaults_are_a_dry_run_in_the_local_state_dir` |
| G7-19 | `waiver_run.py:290` | waivers accepts a non-ESPN league | red: `test_autopilot_waivers_cli.py::test_unknown_and_non_espn_leagues_exit_2` |
| G7-23 | `cli.py:22` | a --now without offset stays naive | red: `test_autopilot_cli.py::test_arguments_are_parsed` |
| G7-24 | `waiver_service.py:1399` | /healthz reports apply_claims true in a dry-run service | **SURVIVED** -> F-29 |

## Not reached

Nothing in the seven groups was skipped for time. Not tried, because no rule names it: breaks to the Discord relay client's retry wording, to `news_factor.snap_trend` and `headline_tags` (logged, never scored), to the projection history file format beyond the version and row checks, and to every line of `adapters/espn.py` outside the reads and writes the autopilot calls (the draft-day reads).

## Appendix: the imports of the gap tests

`LEAGUE_A` and `LEAGUE_B` in the tests stand for the two ESPN league keys of `leagues/*.toml` (the document does not name them); `make_league("<league-a id>")` stands for their ESPN league ids.

Every test above runs in `tests/autopilot/` of a scratch copy next to the repository's own tests; the fixtures it names (`make_rig`, `make_net`, `run`, `waivers`) come from `tests/autopilot/conftest.py` and `test_autopilot_waiver_service.py`.

Union over the ten files; each file imports only what it uses (`NOW`, `WEEK`, `STAR`, `ADD` come from the module the test file names).

```python
import autopilot_fakes
import copy
import dataclasses
import httpx
import json
import pytest
from audible.adapters.espn import Transaction, TransactionItem, parse_free_agents, parse_pro_schedule
from audible.autopilot import chain
from audible.autopilot.news_factor import DepthRow, depth_ahead
from audible.autopilot.projection_history import ProjectionHistory, Reading
from audible.autopilot.waiver_card import SnapshotLink, format_time
from audible.autopilot.waiver_inputs import active_of
from autopilot_fakes import NOW, NOW_MS, SWID_A, WEEK, base_roster, kickoffs_for, load, make_league, minutes, replace, solve
from datetime import timedelta
from fastapi.testclient import TestClient
from test_autopilot_news_factor import ADD, SECOND, STAR, _depth, _ids
from test_autopilot_waiver_inputs import ADD, CONFIG, DAY, FakeReads, LEAGUE, NEWS_AT, NOW, STAR, WEEK as W17, fx, gather, star_news
from test_autopilot_waiver_service import ADD1, ADD2, CALLBACK, CUTOFF, LEAGUE_A, DENIED, DROP, EXPIRED, FAILED, FILED, FILING, HOUR, NOW, OPEN, PROCESS, PROMPT, Rig, Transaction, TransactionItem, WEEK, WR_DROP, make_rig, ws
from test_autopilot_waivers_rank import FA_TEAM, WR, fa, rank, roster_with_positions, table
from test_autopilot_waivers_run import only
```
