# Lineup choice, checked by hand (2026-12-25)

Commit reviewed: `800a4eb9065711f7ea7842eb4e711a434a03d304` (branch `lanes/q20879`, = `refs/lanes/base`).

Read-and-reproduce review of the lineup choice (`src/audible/autopilot/lineup.py`, the parts of `run.py` that act on it) and of the waiver role factor (`src/audible/autopilot/news_factor.py`, `projection_history.py`). Nothing was fixed. Every finding has a reproduction that was **run** here against the real code; ESPN, the relay and the news API are the repository's own fakes (`tests/autopilot/autopilot_fakes.py`, `tests/autopilot/conftest.py`). Ids are the fixtures' or made up. Notice text below has the league's display name replaced by `<league>`. The findings of the three earlier reviews of today (`autopilot-`, `espn-reads-`, `waiver-advice-2026-12-25.md`) are not repeated.

**Result: 3 findings**, worst first, then what was checked and holds.

| # | Severity | One line |
|---|---|---|
| F1 | wrong report on the waiver card (a wrong action only if Eric approves it) | the role factor dates the teammate's status by his **newest** news item, so a follow-up item makes ESPN's own move look "not priced in" (x1.15 on top of it), and an old item hides a fresh status change (no x1.15) |
| F2 | missed action (under 0.5 projected points) | with an empty starting slot, the minimum-gain drop throws away a lineup that benches nobody but starts one more startable player, so an OUT starter stays in while a healthy bench player who could replace him sits |
| F3 | wrong report | an unstartable player moved *into* or *between* starting slots gets a move line ("projection: +3.0 pts" or "guard: ...") and, in the same pass, a second notice that "no move was made for him" |

## How this was run

- `git log --oneline -3` at the start: `800a4eb Merge commit '2bc00ba…' into merged`, `2bc00ba Review the draft page: ten reproduced findings, checked-and-holds list`, `02919f7 Merge commit 'b514b39…' into merged`. `git status --porcelain` was empty.
- Install: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim --extra nflverse` (the only network use).
- The existing suite on the untouched tree: `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs tests/autopilot` → last line `425 passed, 1 warning in 18.95s`.
- Throwaway scripts in `/tmp/r20879/` (never committed): `ref.py` (independent solver, Appendix A), `fuzz.py` (the 3,000 rosters and the single changes, Appendix B), `role.py` (role factor by hand), `test_repro.py` and `test_limits.py` (pytest files run with a copy of `tests/autopilot/conftest.py` that puts `tests/autopilot` on `sys.path`). Pytest runs: `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs -s /tmp/r20879/<file> --rootdir /tmp/r20879 -c /dev/null`. One worker, no subagents.

### The independent solver and the 3,000 rosters

`ref.py` is written from the documented rules (the `lineup.py` module docstring and the `solve_lineup` docstring), not from the code: its own lock test (`lineupLocked`, or kickoff ≤ now + 2 min), its own unstartable test, its own rule for a game with no time yet, and an exact search by dynamic programming over players with the remaining capacity of every starting slot as the state. It maximises `(filled, startable, hundredths, kept)` lexicographically; hundredths are computed from the decimal of the float, half-to-even. It shares no code with the Hungarian solver.

`fuzz.py` draws 3,000 seeded rosters (seed 20879): 2,362 of the configs' nine-slot shape (`QB, RB×2, WR×2, TE, FLEX, D/ST, K`, the `lineupSlotCounts` with ESPN's zero entries for slots 1, 3, 5, 7) and 638 of three shapes beyond it (two FLEX and three WR; an OP slot; RB/WR and WR/TE slots), with ESPN's real `eligibleSlots` lists (an RB carries 2, 3, 7, 23, 20, 21). 8 to 20 players, 0 to 2 in IR, team defences with negative ids and no status (no individual defenders), 32 pro teams so teammates share a kickoff, kickoffs before the pass (locked), inside the two-minute lead (0, 1 ms, 1 min, 119,999 ms, 120,000 ms), just after it (120,001 ms, 3 min), later in the week, bye (`None`), absent from the schedule, and "game with no time yet"; `lineupLocked` on 8 %; every status of the vocabulary plus an unknown one; projections `None`, 0, negative, under 0.7, many drawn from a pool of three values (ties), the rest 1 or 2 decimals; empty starting slots in 2,117 cases. Each roster is then solved again after each single change of step 2 (2): a player ruled OUT (2,634, never a D/ST), his game starting inside the lead between read and write (3,000), no projection (3,000), projection 0 (3,000), projection −1.5 (3,000).

For every case the check compares (a) the solver's objective with the reference's; (b) the objective the solver reports with the score of the optimum it returns; (c) for `optimum` and `targets`: no locked, IR, parked or pinned player moves, nobody goes to a slot he is not eligible for or to a non-starting slot, no slot over capacity; (d) no unstartable player in a starting slot while a movable startable bench player eligible for that slot sits; (e) the minimum-gain decision recomputed by its documented rule (moves, no guard move, gain < 0.50) and `targets` equal to the current lineup when dropped, else the optimum; (f) moves: to-bench first, one per changed player, each reason equal to `projection: +<gain> pts` or starting `guard: `; (g) no moved player kicks off within the lead.

Output (`.venv/bin/python /tmp/r20879/fuzz.py`, 24 s):

```
{'nine': 2362, 'moves': 2351, 'dropped': 220, 'guard': 1635, 'tie_cases': 2233, 'empty_slot': 2117, 'tbd': 854, 'locked_any': 2738, 'mut_ruled_out': 2634, 'mut_starts_now': 3000, 'mut_no_proj': 3000, 'mut_proj_0': 3000, 'mut_proj_neg': 3000, 'extra': 638}
cases with problems: 32
Counter({'guard:': 48})
```

The objective matched in all 3,000 rosters and all 14,634 changed rosters; checks (b), (c), (e), (f), (g) never failed. Every failure is check (d), and all 32 have one cause (classified: `(shape, dropped, filled rose, startable rose, gain<0.5) -> {('extra', True, True, True, True): 15, ('nine', True, True, True, True): 17}`): that is F2.

---

## F1. The role factor dates the teammate's status by his newest news item — wrong report on the waiver card

**Where.** `src/audible/autopilot/news_factor.py:174`–`176`:

```python
evidence = mate.news_published_ms
if evidence is None:
    evidence = history.status_since(league, teammate_id)
```

`news_published_ms` is filled in `src/audible/autopilot/waiver_inputs.py:459`–`462` from `news(tid)`, i.e. `EspnNewsClient.latest_news`, which returns the **first** (newest) feed item for that player (`src/audible/adapters/espn.py:1055`–`1074`), whatever it is about. Audible's own record of when the status arrived (`ProjectionHistory.status_since`) is used only when the teammate has no news at all.

**Input.** (a) The teammate ahead goes OUT on Monday. ESPN raises the add from 6.00 to 10.00 on Tuesday, and Audible's Tuesday pass reads 10.00. On Wednesday ESPN publishes a follow-up item on the teammate (a practice note, "will miss week 17"). The Wednesday waiver pass reads the add at 10.00. (b) The teammate's newest item is ten days old; ESPN shows him OUT since Tuesday; the add's projection has not moved.

**What happens.** (a) The evidence time is the Wednesday item; the newest read of the add before it is Tuesday's 10.00, equal to now, so the add gets x1.15: "projection unchanged since", on top of the move ESPN already made. (b) The evidence time is ten days ago; there is no read of the add for week 17 that old, so the factor is 1.0 ("no earlier read"), although Audible's history shows the status arrived after a read and the projection did not move.

**What should happen, and the source.** `docs/pitches/waiver-claims.md` section 1 (Role): x1.15 "only when that status or its news item was published after Audible's last stored read of the add's projection and the projection has not moved since (ESPN has not priced it in yet)"; the module docstring of `news_factor.py`: "ESPN has not priced it in yet (the add's projection has not moved since that news)". In (a) ESPN had priced it in; in (b) it had not. With the history-only time, the same inputs give the right answers (third line of each block below).

**Who notices, when.** Nobody: the card's role line reads "Mate One OUT (depth ahead of Add Back); projection unchanged since" in (a) and shows no role line in (b). It shows on any waiver card built after such a follow-up item (ESPN's feed often carries several items per injured starter in a week).

**Severity.** Wrong report on the card (the add's score, its gain, the chain order and the 3.0-point bar all use it); it becomes a wrong claim only through Eric's approval.

**Smallest fix, in words.** Take the time of the status from Audible's own history when it has one (`status_since`), and fall back to the news item only when the history cannot date it; or keep the news time only when it is not later than `status_since` (and not earlier than the last reading with another status).

**Reproduction** (`/tmp/r20879/role.py`, first part; the full file also holds the "Checked, holds" lines for the role factor):

```python
from audible.autopilot.news_factor import Teammate, role_factor
from audible.autopilot.projection_history import ProjectionHistory, Reading

H = 3_600_000
D = 24 * H
MON = 1_798_000_000_000           # an arbitrary Monday, epoch ms
L, ADD, MATE = "espn_davis_drive", 4001, 5001

def rf(teammates, hist, now_h=1000, ahead=(MATE,), week=17):
    r = role_factor(league=L, week=week, add_id=ADD, add_name="Add Back", add_hundredths=now_h,
                    ahead=ahead, teammates=teammates, history=hist)
    return (r.factor, r.reason, r.teammate_id, r.evidence_ms)

def hist(add_reads=(), mate_reads=()):
    h = ProjectionHistory()
    for t, w, v in add_reads: h.record(L, ADD, Reading(t, w, v, "ACTIVE"))
    for t, w, s in mate_reads: h.record(L, MATE, Reading(t, w, None, s))
    return h

# (a) OUT Monday, ESPN raised the add Tuesday, follow-up item Wednesday
h = hist(add_reads=[(MON - H, 17, 600), (MON + D, 17, 1000), (MON + 2 * D - H, 17, 1000)],
         mate_reads=[(MON - H, 17, "ACTIVE"), (MON + D, 17, "OUT"), (MON + 2 * D - H, 17, "OUT")])
print("  status_since(mate) =", (h.status_since(L, MATE) - MON) / H, "h after Monday 00:00")
wed = MON + 2 * D
print("  news = Wednesday follow-up ->", rf({MATE: Teammate(MATE, "Mate One", "OUT", wed)}, h))
print("  news = Monday item         ->", rf({MATE: Teammate(MATE, "Mate One", "OUT", MON)}, h))
print("  no news (history only)     ->", rf({MATE: Teammate(MATE, "Mate One", "OUT", None)}, h))

# (b) newest item 10 days old, OUT since Tuesday, projection unchanged
h = hist(add_reads=[(MON - H, 17, 1000), (MON + D + H, 17, 1000)],
         mate_reads=[(MON - H, 17, "ACTIVE"), (MON + D, 17, "OUT")])
old = MON - 10 * D
print("  news = 10 days old  ->", rf({MATE: Teammate(MATE, "Mate One", "OUT", old)}, h))
print("  no news             ->", rf({MATE: Teammate(MATE, "Mate One", "OUT", None)}, h))
```

Output:

```
=== F2a: teammate went OUT Monday; ESPN raised the add Tuesday (priced in); a follow-up
    news item about the teammate is published Wednesday
  status_since(mate) = 24.0 h after Monday 00:00
  news = Wednesday follow-up -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798172800000)
  news = Monday item         -> (1.0, 'projection moved since the news', 5001, 1798000000000)
  no news (history only)     -> (1.0, 'projection moved since the news', 5001, 1798086400000)
=== F2b: the teammate's newest news item is 10 days old; ESPN shows him OUT since Tuesday;
    the add's projection has not moved
  news = 10 days old  -> (1.0, 'no earlier read of Add Back', 5001, 1797136000000)
  no news             -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798086400000)
```

(The script's headings say "F2a/F2b" because it was written before the findings were ordered; they are this F1 (a) and (b).)

---

## F2. With an empty starting slot, the minimum-gain drop keeps an OUT starter in — missed action

**Where.** `src/audible/autopilot/lineup.py:297`–`299` and `309`:

```python
guard_ids = [e.player_id for e in raw_moves if e.slot in starting and label[e.player_id] is not None]
...
dropped = bool(raw_moves) and not guard_ids and gain_h < round(MIN_GAIN * 100)
```

A change counts as "guard" only if the optimum moves an unstartable starter. When a starting slot is empty, the optimum can raise the startable count by filling the hole instead (one more startable starter), leaving the unstartable starter where he is. That change is then treated as projection-only and, under 0.50 points, dropped whole.

**Input.** Nine-slot league. The TE slot is empty and TE One sits in FLEX; WR One (a starter) is OUT; the only healthy bench player who can play WR or FLEX projects 0.3 (the other bench players are OUT). The kickoff is an hour away, `--apply`.

**What happens.** The optimum moves TE One FLEX→TE and the 0.3 WR bench→FLEX (8 startable starters against 7 now), WR One stays in WR. No guard id, gain 0.30 < 0.50, so everything is dropped: no POST, WR One OUT stays in the lineup, the healthy WR stays on the bench, the TE slot stays empty. The only notice is "Fixture WR One OUT, left in WR … no move was made for him". The control without the hole (a healthy RB in FLEX, TE One in TE, same 0.3 WR) benches WR One for the 0.3 WR, as the guard should.

**What should happen, and the source.** `docs/pitches/espn-autopilot.md` section 4, Lineups 1: "Guard (hard): a starter who is Out, IR, Suspended, Doubtful, on bye, or projected 0 is benched for the best legal healthy bench player." `lineup.py` module docstring: "the value is the GUARD -- never start a player who is Out" and rule 3 "Fill every available starting slot instance". The minimum gain is for "a projection-only change" (`lineup.py:32`–`33`); this change raises the second tier, not only the projection.

**Who notices, when.** Eric, from the "left in WR" notice on the first pass inside three hours of a kickoff; he has to make the swap himself. Needs an empty starting slot (after a drop, a trade or a hand move to IR) and a rise under 0.50 points, which by the drop rule's own construction is the most the lineup can lose: every one of the 32 fuzz cases is a filler projected under 0.5.

**Severity.** Missed action (the guard swap), worth under 0.5 projected points.

**Smallest fix, in words.** Drop a change for `MIN_GAIN` only when the optimum's startable count (the objective's second tier) equals the current lineup's; a rise in that tier is a guard change. (A rise in `filled` alone with an unstartable filler, as in `test_empty_slot_is_filled_even_by_an_unstartable_player`, stays dropped.)

**Reproduction** (`/tmp/r20879/test_repro.py`; its `f1_` names predate the ordering of the findings):

```python
from autopilot_fakes import make_league, player, solve
DAVIS = "espn_davis_drive"

def f1_roster(te_hole: bool):
    r = [
        player(101, "QB", 0, proj=20), player(201, "RB", 2, proj=14), player(202, "RB", 2, proj=12),
        player(301, "WR", 4, status="OUT", proj=15, name="Out Wr"), player(302, "WR", 4, proj=11),
        player(401, "TE", 23 if te_hole else 6, proj=9),       # TE One in FLEX: the TE slot is empty
        player(501, "DST", 16, status=None, proj=7), player(601, "K", 17, proj=8),
        player(304, "WR", 20, proj=0.3, name="Deep Wr"),        # the only healthy bench player
        player(204, "RB", 20, status="OUT", proj=5),
    ]
    if not te_hole:
        r.append(player(203, "RB", 23, proj=9))  # control: FLEX is held by a healthy RB
    return r

def test_f1_solver():
    for hole in (True, False):
        roster = f1_roster(hole)
        res = solve(roster)
        print("--- TE slot empty" if hole else "--- control, no empty slot")
        print("optimum moves:", {pid: (next(e.slot for e in roster if e.player_id == pid), s)
                                 for pid, s in res.optimum.items()
                                 if s != next(e.slot for e in roster if e.player_id == pid)})
        print("objective", res.objective, "gain", res.gain, "has_guard", res.has_guard,
              "dropped", res.dropped)
        print("written moves:", [(m.name, m.from_slot, m.to_slot, m.reason) for m in res.moves])
        print("final: Out Wr in", res.targets[301], "| Deep Wr in", res.targets[304], "| stuck", res.stuck)

def test_f1_run(make_net, run, state_dir):
    lg = make_league()
    lg.edit(301, status="OUT").edit(401, slot=23).edit(303, slot=20, proj=0.3)
    for pid in (203, 204, 304, 402):
        lg.edit(pid, status="OUT")
    net = make_net(lg)
    assert run(net, DAVIS, apply=True) == 0
    print("POSTs:", len(net.posts))
    print("slots after:", {p: s for p, s in lg.slots().items() if p in (301, 303, 401)})
    for text in net.relay:
        print("NOTICE>>", text)
```

Output:

```
--- TE slot empty
optimum moves: {401: (23, 6), 304: (20, 23)}
objective (9, 8, 8130, 8) gain 0.3 has_guard False dropped True
written moves: []
final: Out Wr in 4 | Deep Wr in 20 | stuck ('Out Wr OUT',)
--- control, no empty slot
optimum moves: {301: (4, 20), 304: (20, 4)}
objective (9, 9, 9030, 9) gain 0.3 has_guard True dropped False
written moves: [('Out Wr', 4, 20, 'guard: Out Wr OUT'), ('Deep Wr', 20, 4, 'guard: Out Wr OUT')]
final: Out Wr in 20 | Deep Wr in 4 | stuck ()
POSTs: 0
slots after: {301: 4, 303: 20, 401: 23}
NOTICE>> Audible <league>: Fixture WR One OUT, left in WR, week 16

Fixture WR One OUT: still in WR; no move was made for him and ESPN has not locked him
```

(Slot ids: 4 WR, 6 TE, 20 bench, 23 FLEX. Before the change the lineup has 7 startable starters: QB, 2 RB, WR Two, TE One, D/ST, K.) The fuzz found the same in 17 nine-slot and 15 other-shape rosters, e.g. case 1184: TE slot empty, an OUT WR starting, a 0.11-point WR on the bench, `dropped True`, gain 0.11.

---

## F3. An unstartable player moved into or between starting slots is described twice, contradictorily — wrong report

**Where.** `src/audible/autopilot/lineup.py:302`–`307` (reasons), `327`–`330` (`stuck`: every unstartable player in a starting slot of the final lineup, moved or not) and `src/audible/autopilot/run.py:650`–`659` (`_odd_notice` turns each `stuck` entry into "still in <slot>; no move was made for him").

**Input.** (a) The K slot is empty and the only kicker is OUT on the bench; a +3.0 projection swap (RB Three 12.0 over RB Two 9.0) is due, kickoff in an hour, `--apply`. (b) Solver only: the second WR slot is empty, an OUT WR sits in FLEX, a healthy RB is on the bench.

**What happens.** (a) The pass POSTs three moves, the OUT kicker BENCH→K among them, and sends two notices: first "Fixture K OUT, left in K … still in K; no move was made for him", then "3 lineup moves made … Fixture K: BENCH -> K (projection: +3.0 pts)". He was not "still" in K, a move was made for him, and the move of an OUT player into the lineup is labelled as a projection gain. (b) The OUT WR is moved FLEX→WR with reason "guard: Out Wr OUT", i.e. described as a guard move, while he stays in the lineup; `stuck` names him too, so the pass would also say "no move was made for him".

**What should happen, and the source.** The lineup itself is what the solver documents ("Fill every available starting slot instance", filled slots first; `test_empty_slot_is_filled_even_by_an_unstartable_player`). The text is wrong against the code's own definitions: `stuck` is "unstartable starters left in place (no legal replacement)" (`lineup.py:81`), and the notice line says "no move was made for him"; a reason starting `guard:` is for moves that take an unstartable player out of a starting slot (`has_guard`, `lineup.py:76`). Pitch section 4, Notices: "every change with its reason".

**Who notices, when.** Eric, reading two Discord notices from one pass that disagree; only when a starting slot is empty.

**Severity.** Wrong report.

**Smallest fix, in words.** Leave out of `stuck` (and of the odd notice) every player the pass moves; give a move that puts an unstartable player into a starting slot its own reason ("fills an empty <slot>; <name> <label>"), and do not count a start-to-start move as a guard id.

**Reproduction** (`/tmp/r20879/test_repro.py`):

```python
def test_f3_run(make_net, run, state_dir):
    lg = make_league().edit(601, slot=20, status="OUT").edit(202, proj=9.0).edit(203, proj=12.0)
    net = make_net(lg)
    assert run(net, DAVIS, apply=True) == 0
    print("POSTs:", [[(i["playerId"], i["fromLineupSlotId"], i["toLineupSlotId"]) for i in b["items"]] for _, b in net.posts])
    for text in net.relay:
        print("NOTICE>>", text)

def test_f3b_solver():
    r = [
        player(101, "QB", 0, proj=20), player(201, "RB", 2, proj=14), player(202, "RB", 2, proj=12),
        player(302, "WR", 4, proj=11), player(401, "TE", 6, proj=9),
        player(301, "WR", 23, status="OUT", proj=15, name="Out Wr"),
        player(501, "DST", 16, status=None, proj=7), player(601, "K", 17, proj=8),
        player(203, "RB", 20, proj=9, name="Rb Three"),
    ]
    res = solve(r)
    print("moves:", [(m.name, m.from_slot, m.to_slot, m.reason) for m in res.moves])
    print("has_guard", res.has_guard, "guarded", res.guarded, "stuck", res.stuck)
```

Output:

```
POSTs: [[(202, 2, 20), (203, 20, 2), (601, 20, 17)]]
NOTICE>> Audible <league>: Fixture K OUT, left in K, week 16

Fixture K OUT: still in K; no move was made for him and ESPN has not locked him
NOTICE>> Audible <league>: 3 lineup moves made, week 16

Fixture RB Two: RB -> BENCH (projection: +3.0 pts)
Fixture RB Three: BENCH -> RB (projection: +3.0 pts)
Fixture K: BENCH -> K (projection: +3.0 pts)
moves: [('Rb Three', 20, 23, 'guard: Out Wr OUT'), ('Out Wr', 23, 4, 'guard: Out Wr OUT')]
has_guard True guarded ('Out Wr OUT',) stuck ('Out Wr OUT',)
```

---

## Checked, holds

One line each; outputs are in Appendix C unless quoted.

**(1) 3,000 random rosters** (fuzz above)
1. Objective equal to the independent solver in all 3,000 (2,362 nine-slot, 638 other shapes) and in all 14,634 changed rosters; the reported objective always equals the score of the returned optimum. Holds.
2. Slots and flex rules (FLEX, and beyond the configs: two FLEX, OP, RB/WR, WR/TE): no ineligible slot, no slot over capacity, nobody sent to a slot the league does not start. Holds.
3. Byes (`None` and absent from the schedule) and Out/IR/Suspended/Doubtful players: never started while an eligible movable startable bench player sits, except F2. Holds otherwise.
4. Locked games before the pass (kicked off), during it (inside the two-minute lead, at 0 ms, 1 ms, 1 min, 119,999 ms, 120,000 ms) and after it (120,001 ms, 3 min, later): no locked player moved in 2,738 rosters with at least one lock; a lock's slot is not refilled. Holds.
5. Empty slots (2,117 rosters): filled first, as documented; text: F3; drop: F2.
6. More bench than needed (up to 20 players) and short rosters (8 players for 9 slots): no difference from the reference. Holds.
7. Equal projections (2,233 rosters with ties): the "kept" tier matched in every case, and the result does not depend on roster order (3,000 rosters solved again shuffled: 0 differences). Holds.
8. The minimum gain applied by its documented rule (moves, no guard id, gain < 0.50) in every case; `targets` equal the current lineup when dropped and the optimum otherwise. Holds (the rule's gap is F2).
9. Games with no time yet (854 rosters): pinned unless an unstartable status is in a starting slot, as `solve_lineup` documents. Holds.
10. Projections with six decimals (3,000 rosters, `order.py`): 0 objective differences against the decimal half-to-even reference. Holds.

**(2) A single change in the week**
11. A player ruled out at 11:30 ET (fixture now + 30 min) for a 4:25 PM game: the 11:00 pass writes nothing, the 11:30 pass benches him at once for RB Three ("guard moves do not wait"). Holds.
12. A game that starts between reading and writing: the healthy bench RB's kickoff at read + 60,000 ms and + 120,000 ms: not moved in, RB Four is; at + 120,001 ms he is moved (and the POST follows within the same pass); `lineupLocked` at the read: not moved. Holds. Every league in a pass is solved with the pass's start time (`run.now_ms`), so the two-minute margin shrinks by the time the pass has already taken; a pass would need more than two minutes before a league's read, and a kickoff then inside the seconds between that read and its POST, and ESPN's refusal ends in STOP (the documented safe end). Not reported.
13. A player with no projection, a projection of 0, −0.0, and −1.5: guarded ("no projection" / "projected 0") and benched; in the fuzz no such player started while an eligible healthy one sat (except F2). A projection of 0.004 is "startable" with 0 hundredths and is benched for any positive bench player. Holds.

**(3) The role factor** (`role.py`)
14. Condition 1: OUT, INJURY_RESERVE, SUSPENSION fire; DOUBTFUL, QUESTIONABLE, no status, lowercase `out`, ACTIVE give "nobody ahead is out". Holds.
15. Condition 2: no news and no history, or an all-OUT history: "no time for the news"; ACTIVE→OUT→ACTIVE→OUT dates the last change. Holds. (Which time wins when there is news: F1.)
16. Condition 3: a read of the add at news − 1 ms counts, at news + 0 ms and + 1 ms it does not ("strictly before"); a read for week 16 does not count for week 17; the newest earlier read is the one compared. Holds.
17. Condition 4: hundredths 1000 against 1000 fires; 999, 1001 and `None` give "projection moved since the news". Holds.
18. Missing and old readings: none gives "no earlier read"; a 20-day-old read counts; a 22-day-old one is pruned (`KEEP_MS` 21 days) and gives "no earlier read". Holds.
19. Two teammates out: the first that qualifies wins (second named when the first has no time); both failing reports the first one's failure; both qualifying gives one factor of 1.15, never two. Holds.
20. Limits: `ROLE_FACTOR` 1.15; empty `ahead` is "no depth data". Holds.
21. Two players who share a name: everything keys on ids (`depth_ahead` returns the id of the one ahead; the teammate map is by id); only the reason text repeats the name. Holds.
22. The role factor never reaches the lineup: `lineup.py` and `run.py` import nothing from `news_factor`. Holds.

**(4) Numbers in the messages and the log**
23. Every projection-only move line carries `projection: +<gain>` with the solver's gain (fuzz check (f), and `+3.0` in F3 (a) for 12.0 − 9.0). Holds.
24. The log row of each player (a −1.5 starter, a DOUBTFUL starter, a locked FLEX, two fillers) carries the read projection and status, the solver's target slot, the kickoff and the lock the solver used; the POST carried exactly the logged target changes. Holds.

**(5) Written thresholds, at, under and over their limit** (none of these points is in `tests/autopilot`)
25. `MIN_GAIN` 0.5: gain 0.49 dropped; 0.50 and 0.51 made. Gains are compared in hundredths of each player's rounded projection (documented), so 9.499 over 9.0 counts as 0.50 and is made, 9.495 rounds to 949 and is dropped. Holds as documented.
26. `LOCK_LEAD_MS` two minutes: kickoff at now + 119,999 ms and + 120,000 ms locked, + 120,001 ms not (the suite tests 2 and 3 minutes). Holds.
27. `PROJECTION_WAIT_MS` 90 minutes: a projection move whose players kick off in 89 and 90 minutes is written, in 91 it waits (the suite tests 150 and 80). Holds.
28. Who is never benched: a D/ST without status projected 0.01 stays; a QUESTIONABLE starter stays and is named; an ACTIVE 99-point player in IR never moves; a DOUBTFUL starter is benched. Holds.

Not reached: none.

---

## Appendix A — the independent solver (`/tmp/r20879/ref.py`)

```python
"""Independent reference for the lineup choice, written from the documented rules
(lineup.py module docstring, solve_lineup docstring, pitch section 4). Never committed.

Exact search: dynamic programming over players with the state = remaining capacity of each
starting slot, maximising the lexicographic tuple (filled, startable, hundredths, kept).
No assignment algorithm, nothing imported from lineup.py."""
from __future__ import annotations
from decimal import Decimal, ROUND_HALF_EVEN
from functools import lru_cache

BENCH, IR = 20, 21
OUTS = {"OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"}
LEAD = 120_000

def hund(p):
    """Projection in hundredths, exact decimal of the float's shortest repr."""
    return int((Decimal(repr(p)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))

def facts(roster, slot_counts, now, kickoffs, tbd_teams=frozenset()):
    starting = {s: n for s, n in slot_counts.items() if n > 0 and s not in (BENCH, IR)}
    F = {}
    for e in roster:
        k = kickoffs.get(e.pro_team_id)
        tbd = e.pro_team_id in tbd_teams
        locked = e.locked or (k is not None and k <= now + LEAD)
        if e.injury_status in OUTS:
            ok = False
        elif tbd:
            ok = True
        elif k is None or e.projection is None or e.projection <= 0:
            ok = False
        else:
            ok = True
        movable = (not locked and e.slot != IR and (e.slot in starting or e.slot == BENCH)
                   and (not tbd or (not ok and e.slot in starting)))
        pts = hund(e.projection) if ok and e.projection is not None else 0
        F[e.player_id] = dict(locked=locked, ok=ok, movable=movable, pts=pts, k=k, tbd=tbd)
    return starting, F

def score(roster, starting, F, assign):
    """objective of an assignment pid->slot over movable players"""
    filled = good = tot = kept = 0
    for e in roster:
        f = F[e.player_id]
        if not f["movable"]:
            continue
        t = assign[e.player_id]
        if t in starting:
            filled += 1; good += f["ok"]; tot += f["pts"]
        if t == e.slot:
            kept += 1
    return (filled, good, tot, kept)

def solve(roster, slot_counts, now, kickoffs, tbd_teams=frozenset()):
    starting, F = facts(roster, slot_counts, now, kickoffs, tbd_teams)
    slots = sorted(starting)
    cap = dict(starting)
    for e in roster:
        if not F[e.player_id]["movable"] and e.slot in cap:
            cap[e.slot] -= 1
    cap0 = tuple(max(0, cap[s]) for s in slots)
    mov = [e for e in roster if F[e.player_id]["movable"]]

    @lru_cache(maxsize=None)
    def best(i, caps):
        if i == len(mov):
            return ((0, 0, 0, 0), ())
        e = mov[i]; f = F[e.player_id]
        # bench
        sub, path = best(i + 1, caps)
        cand = ((sub[0], sub[1], sub[2], sub[3] + (e.slot == BENCH)), (BENCH,) + path)
        for j, s in enumerate(slots):
            if caps[j] <= 0 or s not in e.eligible_slots:
                continue
            c = list(caps); c[j] -= 1
            sub, path = best(i + 1, tuple(c))
            v = (sub[0] + 1, sub[1] + f["ok"], sub[2] + f["pts"], sub[3] + (e.slot == s))
            if v > cand[0]:
                cand = (v, (s,) + path)
        return cand

    val, path = best(0, cap0)
    assign = {e.player_id: e.slot for e in roster}
    for e, s in zip(mov, path):
        assign[e.player_id] = s
    best.cache_clear()
    return dict(objective=val, assign=assign, starting=starting, F=F, cap0=dict(zip(slots, cap0)))
```

## Appendix B — the rosters and the checks (`/tmp/r20879/fuzz.py`)

```python
"""3,000 seeded random rosters vs the independent reference; then single-change mutations."""
from __future__ import annotations
import dataclasses, random, sys
from collections import Counter
sys.path.insert(0, "/tmp/r20879")
import ref
from audible.adapters.espn import RosterEntry
from audible.autopilot.lineup import solve_lineup

NOW = 1_766_000_000_000
ELIG = {"QB": (0, 7, 20, 21), "RB": (2, 3, 7, 23, 20, 21), "WR": (3, 4, 5, 7, 23, 20, 21),
        "TE": (5, 6, 7, 23, 20, 21), "K": (17, 20, 21), "DST": (16, 20, 21)}
POSID = {"QB": 1, "RB": 2, "WR": 3, "TE": 4, "K": 5, "DST": 16}
NINE = {0: 1, 1: 0, 2: 2, 3: 0, 4: 2, 5: 0, 6: 1, 7: 0, 16: 1, 17: 1, 23: 1, 20: 7, 21: 1}
EXTRA = [  # beyond the configs' shape (ESPN can express them); labelled separately
    {0: 1, 2: 2, 4: 3, 6: 1, 16: 1, 17: 1, 23: 2, 20: 6, 21: 2},
    {0: 1, 2: 2, 4: 2, 6: 1, 7: 1, 16: 1, 17: 1, 23: 1, 20: 6, 21: 1},
    {0: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 16: 1, 17: 1, 23: 1, 20: 7, 21: 1},
]
STAT = [None, "ACTIVE", "ACTIVE", "ACTIVE", "ACTIVE", "ACTIVE", "QUESTIONABLE", "OUT",
        "DOUBTFUL", "INJURY_RESERVE", "SUSPENSION", "DAY_TO_DAY", "NORMAL", "MYSTERY"]

def gen(rng):
    counts = dict(NINE) if rng.random() < 0.8 else dict(rng.choice(EXTRA))
    shape = "nine" if counts.get(7, 0) == 0 and counts.get(3, 0) == 0 and counts.get(23) == 1 and counts.get(4) == 2 else "extra"
    start = {s: n for s, n in counts.items() if n > 0 and s not in (20, 21)}
    nplayers = rng.randint(8, 20)
    base = ["QB", "RB", "RB", "WR", "WR", "TE", "K", "DST"]
    kinds = base[: rng.randint(5, 8)] if rng.random() < 0.15 else list(base)
    while len(kinds) < nplayers:
        kinds.append(rng.choice(["QB", "RB", "RB", "WR", "WR", "TE", "K", "DST"]))
    rng.shuffle(kinds)
    teams = list(range(1, 33))
    kick, tbd = {}, set()
    team_mode = {}
    for t in teams:
        r = rng.random()
        if r < 0.06: team_mode[t] = "absent"
        elif r < 0.12: kick[t] = None
        elif r < 0.20: kick[t] = NOW - rng.randrange(1, 4 * 3_600_000)
        elif r < 0.24: kick[t] = NOW + rng.choice([0, 1, 60_000, 119_999, 120_000])
        elif r < 0.27: kick[t] = NOW + rng.choice([120_001, 180_000])
        elif r < 0.30: tbd.add(t); kick[t] = None
        else: kick[t] = NOW + rng.randrange(3 * 60_000, 5 * 86_400_000)
    for t, m in team_mode.items():
        kick.pop(t, None)
    cap = dict(start)
    roster = []
    ir_left = counts.get(21, 0)
    tie_pool = [round(rng.uniform(0.5, 20), 1) for _ in range(3)]
    for i, k in enumerate(kinds):
        pid = -(16000 + i) if k == "DST" else 1000 + i
        status = None if k == "DST" else rng.choice(STAT)
        r = rng.random()
        proj = (None if r < 0.05 else 0.0 if r < 0.09 else round(-rng.uniform(0.1, 3), 1) if r < 0.12
                else round(rng.uniform(0.05, 0.7), 2) if r < 0.17 else rng.choice(tie_pool) if r < 0.40
                else round(rng.uniform(0.5, 30), rng.choice([1, 2])))
        slot = 20
        if ir_left and rng.random() < 0.15:
            slot = 21; ir_left -= 1
        elif rng.random() < 0.85:
            opts = [s for s in ELIG[k] if cap.get(s, 0) > 0]
            if opts:
                slot = rng.choice(opts); cap[slot] -= 1
        team = rng.choice(teams)
        roster.append(RosterEntry(pid, f"N{i}", slot, rng.random() < 0.08, ELIG[k], team, status,
                                  POSID[k], proj))
    return roster, counts, kick, frozenset(tbd), shape

def check(roster, counts, kick, tbd, now=NOW):
    """Returns a list of problem strings."""
    res = solve_lineup(roster, counts, 16, now, kick, tbd)
    R = ref.solve(roster, counts, now, kick, tbd)
    starting, F = R["starting"], R["F"]
    probs = []
    if res.objective != R["objective"]:
        probs.append(f"objective {res.objective} != ref {R['objective']}")
    own = ref.score(roster, starting, F, res.optimum)
    if own != res.objective:
        probs.append(f"reported objective {res.objective} but its optimum scores {own}")
    cur = {e.player_id: e.slot for e in roster}
    for name, a in (("optimum", res.optimum), ("targets", res.targets)):
        used = Counter()
        for e in roster:
            t = a[e.player_id]
            f = F[e.player_id]
            if not f["movable"] and t != e.slot:
                probs.append(f"{name}: unmovable {e.player_id} moved {e.slot}->{t}")
            if t != e.slot and t not in (20,) and t not in e.eligible_slots:
                probs.append(f"{name}: {e.player_id} to ineligible {t}")
            if t != e.slot and t != 20 and t not in starting:
                probs.append(f"{name}: {e.player_id} to non-starting {t}")
            if t in starting:
                used[t] += 1
        for s, n in used.items():
            if n > starting[s] and n > sum(1 for e in roster if e.slot == s):
                probs.append(f"{name}: slot {s} over capacity {n}>{starting[s]}")
    # guard: no unstartable movable starter while an eligible startable movable bench player sits
    for e in roster:
        t = res.targets[e.player_id]
        if t in starting and not F[e.player_id]["ok"] and F[e.player_id]["movable"]:
            for h in roster:
                if (res.targets[h.player_id] == 20 and F[h.player_id]["movable"] and F[h.player_id]["ok"]
                        and t in h.eligible_slots):
                    probs.append(f"guard: {e.player_id} ({e.injury_status},{e.projection}) starts in {t} while {h.player_id} sits")
    # minimum-gain rule, recomputed from the solver's own optimum
    changed = [e for e in roster if res.optimum[e.player_id] != e.slot]
    guard = any(e.slot in starting and not F[e.player_id]["ok"] for e in changed)
    cur_h = sum(F[e.player_id]["pts"] for e in roster if F[e.player_id]["movable"] and e.slot in starting)
    opt_h = R["objective"][2]
    gain = opt_h - cur_h
    exp_drop = bool(changed) and not guard and gain < 50
    if res.dropped != exp_drop:
        probs.append(f"dropped {res.dropped} expected {exp_drop} (gain {gain}, guard {guard})")
    if round(res.gain * 100) != gain:
        probs.append(f"gain {res.gain} vs {gain/100}")
    exp_targets = cur if exp_drop else res.optimum
    if res.targets != exp_targets:
        probs.append("targets differ from rule")
    if res.dropped and res.moves:
        probs.append("dropped but moves")
    # moves: to-bench first, one per changed player
    if not res.dropped:
        if {m.player_id for m in res.moves} != {e.player_id for e in changed}:
            probs.append("moves != changed")
        seen_non_bench = False
        for m in res.moves:
            if m.to_slot != 20: seen_non_bench = True
            elif seen_non_bench: probs.append("to-bench not first")
        for m in res.moves:
            if not guard and m.reason != f"projection: +{gain/100:.1f} pts":
                probs.append(f"reason {m.reason!r} gain {gain}")
            if guard and not m.reason.startswith("guard: "):
                probs.append(f"reason {m.reason!r} with guard")
    # nobody locked in moves; no moved player kicks off within the lead
    for m in res.moves:
        f = F[m.player_id]
        if f["locked"] or (f["k"] is not None and f["k"] <= now + 120_000):
            probs.append(f"move of locked {m.player_id}")
    return probs, res, R

MUT = ["ruled_out", "starts_now", "no_proj", "proj_0", "proj_neg"]

def mutate(rng, roster, kick, kind):
    idx = rng.randrange(len(roster))
    e = roster[idx]
    kick = dict(kick)
    if kind == "ruled_out":
        if e.position_id == 16: return None
        e = dataclasses.replace(e, injury_status="OUT")
    elif kind == "starts_now":
        # his game kicks off between the read (now) and the write: inside the two-minute lead
        kick[e.pro_team_id] = NOW + rng.choice([0, 30_000, 119_999, 120_000])
    elif kind == "no_proj":
        e = dataclasses.replace(e, projection=None)
    elif kind == "proj_0":
        e = dataclasses.replace(e, projection=0.0)
    elif kind == "proj_neg":
        e = dataclasses.replace(e, projection=-1.5)
    out = list(roster); out[idx] = e
    return out, kick, e.player_id

if __name__ == "__main__":
    rng = random.Random(20879)
    stats = Counter(); bad = []
    for case in range(3000):
        roster, counts, kick, tbd, shape = gen(rng)
        stats[shape] += 1
        probs, res, R = check(roster, counts, kick, tbd)
        stats["moves"] += bool(res.moves); stats["dropped"] += res.dropped; stats["guard"] += res.has_guard
        stats["tie_cases"] += len({e.projection for e in roster}) < len(roster)
        stats["empty_slot"] += any(sum(1 for e in roster if e.slot == s) < n for s, n in R["starting"].items())
        stats["tbd"] += bool(res.unknown_kickoff_ids)
        stats["locked_any"] += bool(res.locked)
        if probs: bad.append((case, "base", probs))
        for kind in MUT:
            m = mutate(rng, roster, kick, kind)
            if m is None: continue
            r2, k2, pid = m
            stats["mut_" + kind] += 1
            p2, res2, _ = check(r2, counts, k2, tbd)
            if kind == "starts_now" and pid in {x.player_id for x in res2.moves}:
                p2.append("moved a player whose game starts within the lead")
            if kind in ("ruled_out", "no_proj", "proj_0", "proj_neg"):
                tgt = res2.targets[pid]
                # if he still starts, there must be no movable startable eligible bench player
                pass  # covered by the generic guard check
            if p2: bad.append((case, kind, p2))
    print(dict(stats))
    print("cases with problems:", len(bad))
    kinds = Counter(p.split(" ")[0] for _, _, ps in bad for p in ps)
    print(kinds)
    for b in bad[:12]:
        print(b)

def classify_all():
    rng = random.Random(20879)
    out = Counter(); ex = []
    for case in range(3000):
        roster, counts, kick, tbd, shape = gen(rng)
        variants = [("base", roster, kick)]
        for kind in MUT:
            m = mutate(rng, roster, kick, kind)
            if m: variants.append((kind, m[0], m[1]))
        for kind, r, k in variants:
            probs, res, R = check(r, counts, k, tbd)
            if not probs: continue
            starting, F = R["starting"], R["F"]
            cur_good = sum(F[e.player_id]["ok"] for e in r if F[e.player_id]["movable"] and e.slot in starting)
            cur_fill = sum(1 for e in r if F[e.player_id]["movable"] and e.slot in starting)
            key = (shape, res.dropped, R["objective"][0] > cur_fill, R["objective"][1] > cur_good, round(res.gain*100) < 50)
            out[key] += 1
            if len(ex) < 3 and not res.dropped: ex.append((case, kind, probs))
    print("(shape, dropped, filled rose, startable rose, gain<0.5) ->", dict(out))
    print("not-dropped examples:", ex)
```

Order and many-decimal check (`/tmp/r20879/order.py`):

```python
import random, sys, dataclasses
sys.path.insert(0, "/tmp/r20879")
import fuzz, ref
from audible.autopilot.lineup import solve_lineup
rng = random.Random(7)
diff_order = mism = cases = 0
for case in range(3000):
    roster, counts, kick, tbd, shape = fuzz.gen(rng)
    roster = [dataclasses.replace(e, projection=round(e.projection + rng.uniform(-0.004, 0.004), 6))
              if e.projection is not None and e.projection > 0.01 else e for e in roster]
    a = solve_lineup(roster, counts, 16, fuzz.NOW, kick, tbd)
    sh = list(roster); rng.shuffle(sh)
    b = solve_lineup(sh, counts, 16, fuzz.NOW, kick, tbd)
    diff_order += (a.targets != b.targets or a.moves != b.moves)
    R = ref.solve(roster, counts, fuzz.NOW, kick, tbd)
    if a.objective != R["objective"]:
        mism += 1
        if mism <= 3: print("objective", a.objective, "ref", R["objective"])
    cases += 1
print("cases", cases, "order-dependent results", diff_order, "objective mismatches (6-decimal projections)", mism)
```

```
cases 3000 order-dependent results 0 objective mismatches (6-decimal projections) 0
```

## Appendix C — outputs of the "Checked, holds" runs

`.venv/bin/python /tmp/r20879/role.py` (the code is the F1 block plus the lines printed below; the script is kept in `/tmp/r20879/role.py`):

```python
print("=== the four conditions at their limits")
base = hist(add_reads=[(MON - 1, 17, 1000)])
T = lambda s, n=MON: {MATE: Teammate(MATE, "Mate One", s, n)}
for s in ("OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL", "QUESTIONABLE", None, "out", "ACTIVE"):
    print(f"  1. status {s!r:16} ->", rf(T(s), base))
print("  2. no news, all-OUT history       ->", rf(T("OUT", None), hist([(MON - 1, 17, 1000)], [(MON - 2 * D, 17, "OUT"), (MON, 17, "OUT")])))
print("  2. no news, no history            ->", rf(T("OUT", None), base))
print("  2. no news, ACTIVE->OUT->ACTIVE->OUT ->", rf(T("OUT", None), hist([(MON - 1, 17, 1000), (MON + 3 * H - 1, 17, 1000)], [(MON - 3 * H, 17, "OUT"), (MON - H, 17, "ACTIVE"), (MON + 3 * H, 17, "OUT")])))
for dt in (-1, 0, +1):
    print(f"  3. add read at news{dt:+d} ms       ->", rf(T("OUT"), hist([(MON + dt, 17, 1000)])))
print("  3. earlier read is for week 16    ->", rf(T("OUT"), hist([(MON - 1, 16, 1000)])))
print("  3. newest earlier read used       ->", rf(T("OUT"), hist([(MON - 5, 17, 1000), (MON - 2, 17, 900)])))
for v in (999, 1000, 1001, None):
    print(f"  4. earlier hundredths {v!s:5}      ->", rf(T("OUT"), hist([(MON - 1, 17, v)])))
print("=== missing and old readings")
old_h = hist([(MON - 22 * D, 17, 1000)]); old_h.prune(MON)
print("  reading 22 days old, pruned       ->", rf(T("OUT"), old_h))
print("  reading 20 days old               ->", rf(T("OUT"), hist([(MON - 20 * D, 17, 1000)])))
print("=== two teammates out")
two = {MATE: Teammate(MATE, "Mate One", "OUT", None), MATE2: Teammate(MATE2, "Mate Two", "INJURY_RESERVE", MON)}
print("  first fails (no time), second ok  ->", rf(two, base, ahead=(MATE, MATE2)))
two_bad = {MATE: Teammate(MATE, "Mate One", "OUT", None), MATE2: Teammate(MATE2, "Mate Two", "OUT", MON + 10)}
print("  both fail                         ->", rf(two_bad, hist([(MON + 20, 17, 900)]), ahead=(MATE, MATE2)))
print("  both qualify (one factor only)    ->", rf({MATE: Teammate(MATE, "Mate One", "OUT", MON), MATE2: Teammate(MATE2, "Mate Two", "OUT", MON)}, base, ahead=(MATE, MATE2)))
print("  nobody ahead / ahead not out      ->", rf({}, base, ahead=()), rf(T("ACTIVE"), base))
print("  ROLE_FACTOR =", ROLE_FACTOR)
print("=== two players who share a name")
same = {MATE: Teammate(MATE, "Add Back", "OUT", MON)}
print("  teammate named like the add       ->", rf(same, base))
rows = [DepthRow("00-A", "KC", "RB", 1), DepthRow("00-B", "KC", "RB", 2), DepthRow("00-C", "BUF", "RB", 1)]
ids = [{"espn_id": 5001, "gsis_id": "00-A"}, {"espn_id": 4001, "gsis_id": "00-B"}, {"espn_id": 5003, "gsis_id": "00-C"}]
print("  depth_ahead keys by id, not name  ->", depth_ahead(rows, ids, 4001, 2))
```

```
=== the four conditions at their limits
  1. status 'OUT'            -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  1. status 'INJURY_RESERVE' -> (1.15, 'Mate One INJURY_RESERVE (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  1. status 'SUSPENSION'     -> (1.15, 'Mate One SUSPENSION (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  1. status 'DOUBTFUL'       -> (1.0, 'nobody ahead is out', None, None)
  1. status 'QUESTIONABLE'   -> (1.0, 'nobody ahead is out', None, None)
  1. status None             -> (1.0, 'nobody ahead is out', None, None)
  1. status 'out'            -> (1.0, 'nobody ahead is out', None, None)
  1. status 'ACTIVE'         -> (1.0, 'nobody ahead is out', None, None)
  2. no news, all-OUT history       -> (1.0, 'no time for the news', 5001, None)
  2. no news, no history            -> (1.0, 'no time for the news', 5001, None)
  2. no news, ACTIVE->OUT->ACTIVE->OUT -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798010800000)
  3. add read at news-1 ms       -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  3. add read at news+0 ms       -> (1.0, 'no earlier read of Add Back', 5001, 1798000000000)
  3. add read at news+1 ms       -> (1.0, 'no earlier read of Add Back', 5001, 1798000000000)
  3. earlier read is for week 16    -> (1.0, 'no earlier read of Add Back', 5001, 1798000000000)
  3. newest earlier read used       -> (1.0, 'projection moved since the news', 5001, 1798000000000)
  4. earlier hundredths 999        -> (1.0, 'projection moved since the news', 5001, 1798000000000)
  4. earlier hundredths 1000       -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  4. earlier hundredths 1001       -> (1.0, 'projection moved since the news', 5001, 1798000000000)
  4. earlier hundredths None       -> (1.0, 'projection moved since the news', 5001, 1798000000000)
=== missing and old readings
  reading 22 days old, pruned       -> (1.0, 'no earlier read of Add Back', 5001, 1798000000000)
  reading 20 days old               -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
=== two teammates out
  first fails (no time), second ok  -> (1.15, 'Mate Two INJURY_RESERVE (depth ahead of Add Back); projection unchanged since', 5002, 1798000000000)
  both fail                         -> (1.0, 'no time for the news', 5001, None)
  both qualify (one factor only)    -> (1.15, 'Mate One OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  nobody ahead / ahead not out      -> (1.0, 'no depth data', None, None) (1.0, 'nobody ahead is out', None, None)
  ROLE_FACTOR = 1.15
=== two players who share a name
  teammate named like the add       -> (1.15, 'Add Back OUT (depth ahead of Add Back); projection unchanged since', 5001, 1798000000000)
  depth_ahead keys by id, not name  -> (5001,)
```

`test_limits.py`:

```python
"""Throwaway: written thresholds at, just under and just over their limits; in-week changes."""
from __future__ import annotations
import json
from pathlib import Path
from autopilot_fakes import (NOW_MS, KICKOFF_MS, base_roster, kickoffs_for, make_league, minutes,
                             replace, solve, week_later)

DAVIS = "espn_davis_drive"

def test_min_gain_limits():
    rb2 = replace(base_roster(), 202, proj=9.0)
    for p in (9.49, 9.5, 9.51, 9.499, 9.495, 9.505):
        r = solve(replace(rb2, 203, proj=p))
        print(f"MIN_GAIN bench {p} vs 9.0: gain={r.gain} dropped={r.dropped} moves={[m.reason for m in r.moves][:1]}")

def test_lock_lead_limits():
    roster = replace(base_roster(), 201, injury_status="OUT")
    for off in (120_000 - 1, 120_000, 120_000 + 1):
        r = solve(roster, kickoffs_for(roster, t201=NOW_MS + off))
        print(f"LOCK lead kickoff now+{off} ms: locked={201 in r.locked} moves={[(m.player_id, m.to_slot) for m in r.moves]}")
        r = solve(roster, kickoffs_for(roster, t203=NOW_MS + off))
        print(f"   bench RB 203 kickoff now+{off}: 203 moved in={any(m.player_id == 203 for m in r.moves)}, moved in instead={[m.player_id for m in r.moves if m.to_slot == 2]}")

def test_never_benched_rules():
    r = solve(replace(base_roster(), 501, proj=0.01))
    print("D/ST no status proj 0.01:", r.targets[501], r.unstartable.get(501))
    r = solve(replace(base_roster(), 201, injury_status="QUESTIONABLE"))
    print("QUESTIONABLE starter:", r.targets[201], [q.name for q in r.questionable])
    r = solve(replace(base_roster(), 201, injury_status="DOUBTFUL"))
    print("DOUBTFUL starter:", r.targets[201], r.moves[0].reason if r.moves else None)
    r = solve(replace(replace(base_roster(), 701, injury_status="ACTIVE", proj=99.0), 301, injury_status="OUT"))
    print("ACTIVE 99-pt player in IR:", r.targets[701])
    for p in (0.004, 0.005, 0.0, -0.0, -1.5):
        r = solve(replace(base_roster(), 201, proj=p))
        print(f"starter proj {p}: label={r.unstartable.get(201)} target={r.targets[201]}")

def _posts(net):
    return [[(i["playerId"], i["fromLineupSlotId"], i["toLineupSlotId"]) for i in b["items"]] for _, b in net.posts]

def test_wait_90_limits(make_net, run, state_dir):
    for away in (89, 90, 91):
        lg = make_league().edit(202, proj=9.0).edit(203, proj=12.0)
        net = make_net(lg)
        net.kickoff(4, minutes(away)).kickoff(5, minutes(away))
        sd = state_dir.parent / f"s{away}"
        from audible.autopilot.run import LineupOptions, run_lineup
        code = run_lineup(LineupOptions(leagues=(DAVIS,), apply=True, state_dir=sd, now=week_later(0)),
                          transport=net.espn, news_transport=net.news_transport,
                          notify_transport=net.relay_transport, sleep=lambda _s: None)
        print(f"projection move, kickoff in {away} min: exit {code}, posts {_posts(net)}")

def test_ruled_out_1130(make_net, run, state_dir):
    # the fixture NOW is 16:00Z (11:00 ET), kickoff 17:00Z. 11:00 run: healthy. 11:30 run: OUT.
    lg = make_league()
    net = make_net(lg)
    net.kickoff(3, minutes(5 * 60 + 25))   # RB One plays at 4:25 PM ET
    assert run(net, DAVIS, apply=True) == 0
    print("11:00 ET, healthy:", _posts(net))
    lg.edit(201, status="OUT")
    assert run(net, DAVIS, apply=True, now=week_later(30)) == 0
    print("11:30 ET, ruled out:", _posts(net))
    print(net.relay[-1])

def test_game_starts_between_read_and_write(make_net, run, state_dir):
    for off_ms in (60_000, 120_000, 120_001):
        lg = make_league().edit(201, status="OUT")
        net = make_net(lg)
        net.kickoff(5, NOW_MS + off_ms)  # RB Three, the healthy bench back
        from audible.autopilot.run import LineupOptions, run_lineup
        sd = state_dir.parent / f"k{off_ms}"
        run_lineup(LineupOptions(leagues=(DAVIS,), apply=True, state_dir=sd, now=week_later(0)),
                   transport=net.espn, news_transport=net.news_transport,
                   notify_transport=net.relay_transport, sleep=lambda _s: None)
        print(f"bench RB Three kicks off read+{off_ms} ms: posts {_posts(net)}")
    lg = make_league().edit(201, status="OUT").edit(203, locked=True)
    net = make_net(lg)
    assert run(net, DAVIS, apply=True) == 0
    print("RB Three lineupLocked at read:", _posts(net))

def test_log_numbers(make_net, run, state_dir):
    lg = make_league().edit(201, proj=-1.5).edit(302, status="DOUBTFUL").edit(303, locked=True)
    net = make_net(lg)
    assert run(net, DAVIS, apply=True) == 0
    rows = [json.loads(x) for f in (state_dir / "log").glob("*.jsonl") for x in f.read_text().splitlines()]
    for r in rows:
        if r["slot"] != r["target_slot"] or r["player_id"] in (201, 302, 303):
            print({k: r[k] for k in ("player_id", "slot", "target_slot", "injury_status", "projection", "kickoff", "locked", "mode")})
    print("posts", _posts(net))
    print(net.relay[-1])
```

```
MIN_GAIN bench 9.49 vs 9.0: gain=0.49 dropped=True moves=[]
MIN_GAIN bench 9.5 vs 9.0: gain=0.5 dropped=False moves=['projection: +0.5 pts']
MIN_GAIN bench 9.51 vs 9.0: gain=0.51 dropped=False moves=['projection: +0.5 pts']
MIN_GAIN bench 9.499 vs 9.0: gain=0.5 dropped=False moves=['projection: +0.5 pts']
MIN_GAIN bench 9.495 vs 9.0: gain=0.49 dropped=True moves=[]
MIN_GAIN bench 9.505 vs 9.0: gain=0.51 dropped=False moves=['projection: +0.5 pts']
LOCK lead kickoff now+119999 ms: locked=True moves=[]
   bench RB 203 kickoff now+119999: 203 moved in=False, moved in instead=[204]
LOCK lead kickoff now+120000 ms: locked=True moves=[]
   bench RB 203 kickoff now+120000: 203 moved in=False, moved in instead=[204]
LOCK lead kickoff now+120001 ms: locked=False moves=[(201, 20), (203, 2)]
   bench RB 203 kickoff now+120001: 203 moved in=True, moved in instead=[203]
D/ST no status proj 0.01: 16 None
QUESTIONABLE starter: 2 ['P201']
DOUBTFUL starter: 20 guard: P201 DOUBTFUL
ACTIVE 99-pt player in IR: 21
starter proj 0.004: label=None target=20
starter proj 0.005: label=None target=20
starter proj 0.0: label=projected 0 target=20
starter proj -0.0: label=projected 0 target=20
starter proj -1.5: label=projected 0 target=20
projection move, kickoff in 89 min: exit 0, posts [[(202, 2, 20), (203, 20, 2)]]
projection move, kickoff in 90 min: exit 0, posts [[(202, 2, 20), (203, 20, 2)]]
projection move, kickoff in 91 min: exit 0, posts []
11:00 ET, healthy: []
11:30 ET, ruled out: [[(201, 2, 20), (203, 20, 2)]]
bench RB Three kicks off read+60000 ms: posts [[(201, 2, 20), (204, 20, 2)]]
bench RB Three kicks off read+120000 ms: posts [[(201, 2, 20), (204, 20, 2)]]
bench RB Three kicks off read+120001 ms: posts [[(201, 2, 20), (203, 20, 2)]]
RB Three lineupLocked at read: [[(201, 2, 20), (204, 20, 2)]]
Fixture WR Two: WR -> BENCH (guard: Fixture WR Two DOUBTFUL)
Fixture RB Three: BENCH -> RB (guard: Fixture RB One projected 0, Fixture WR Two DOUBTFUL)
Fixture WR Four: BENCH -> WR (guard: Fixture RB One projected 0, Fixture WR Two DOUBTFUL)
{'player_id': 201, 'slot': 2, 'target_slot': 20, 'injury_status': 'ACTIVE', 'projection': -1.5, 'kickoff': '2026-12-27T17:00:00Z', 'locked': False, 'mode': 'apply'}
{'player_id': 203, 'slot': 20, 'target_slot': 2, 'injury_status': 'ACTIVE', 'projection': 9.0, 'kickoff': '2026-12-27T17:00:00Z', 'locked': False, 'mode': 'apply'}
{'player_id': 302, 'slot': 4, 'target_slot': 20, 'injury_status': 'DOUBTFUL', 'projection': 11.0, 'kickoff': '2026-12-27T17:00:00Z', 'locked': False, 'mode': 'apply'}
{'player_id': 303, 'slot': 23, 'target_slot': 23, 'injury_status': 'ACTIVE', 'projection': 10.0, 'kickoff': '2026-12-27T17:00:00Z', 'locked': True, 'mode': 'apply'}
{'player_id': 304, 'slot': 20, 'target_slot': 4, 'injury_status': 'ACTIVE', 'projection': 6.0, 'kickoff': '2026-12-27T17:00:00Z', 'locked': False, 'mode': 'apply'}
posts [[(201, 2, 20), (302, 4, 20), (203, 20, 2), (304, 20, 4)]]
Fixture WR Two: WR -> BENCH (guard: Fixture WR Two DOUBTFUL)
Fixture RB Three: BENCH -> RB (guard: Fixture RB One projected 0, Fixture WR Two DOUBTFUL)
Fixture WR Four: BENCH -> WR (guard: Fixture RB One projected 0, Fixture WR Two DOUBTFUL)
============================== 7 passed in 0.11s ===============================
```
