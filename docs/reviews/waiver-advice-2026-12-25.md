Reviewed commit: 7d4c52dc729cd3fd16c0fda6c8faae309d772ed7 (branch base `refs/lanes/base`, tree clean at start)

# Waiver advice review, 2026-12-25

Scope: is the advice on a waiver card right? A read-and-reproduce review: nothing was fixed. Every
finding below has a script that calls the real code (`waiver_inputs.gather`, `chain.build_chain`,
`waiver_card.render`, the ESPN parsers, and for two of them the service rig from
`tests/autopilot/test_autopilot_waiver_service.py`) and its real output. The scripts live in `/tmp/repro`
and are not committed. The previous review (`docs/reviews/autopilot-2026-12-25.md`, claim filing) is
not repeated.

Baseline: `tests/autopilot` 336 passed; the whole suite (`env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest
-p no:cacheprovider -q`, one process) 923 passed, 5 skipped, 1 xfailed. Every name, id and number below is
invented test data; no real league, team, claim id, cookie or token is used.

## Findings, worst first

| # | Severity | One line |
|---|----------|----------|
| F1 | wrong action + wrong report | "Chance one lands" and the chain depth use the chance that SOME link is gone, not that one lands |
| F2 | missed action | A team defense on waivers (negative ESPN id) is dropped as "unreadable", so it is never offered |
| F3 | wrong action (ranking and gain) | The x1.15 role factor fires for an OUT player who is no longer on the add's NFL team |
| F4 | wrong report | A card is posted with a "Decide by" time that has already passed |
| F5 | wrong action (multi-week only) | The default drop is the lowest THIS week, not the lowest by the score the gain is computed from |

### F1. `Chance one lands` is the chance that a link is gone; the chain depth rule runs on the same inverted number

- File and line: `src/audible/autopilot/chain.py:316-320` (`_land`), used at `chain.py:437-438` (depth cut) and
  `chain.py:472` (`ChainPlan.land_chance`); shown at `src/audible/autopilot/waiver_card.py:278`.
- Input: any chain. Each link has `gone_chance` g (the chance a team ahead takes it first, `gone_chance()`).
- What happens: `_land` returns `1 - prod(1 - g)`, which is the chance that AT LEAST ONE link is gone. With one
  link that is 12% likely gone first the card prints `Chance one lands: 12%`; with Eric first in the order
  (g = 0) it prints `Chance one lands: 0%`; with two links each 82% likely gone it prints `97%`. The depth rule
  (`land >= LAND_TARGET` after `MIN_LINKS`) therefore stops adding backups exactly when the links are most
  likely to be taken (`not needed: chain lands 0.97` cut two backups while the real chance that one of the two
  is still there is 1 - 0.82^2 = 32%), and keeps filling to `CHAIN_MAX` when nobody is ahead of Eric (case D: four links, each 0% gone, `Chance one lands: 0%`).
- What should happen: the chance that at least one link is still there is `1 - prod(g)`. Written sources:
  `chain.py:137` (`land_chance  # 1 - product(gone_chance of each link)`), the pitch section 2 ("Backups are
  added until the chance of landing one is 90%, max 4, and at least 1 backup whenever another add clears the
  gain bar") and the card's own label. The card contradicts itself on one screen (20% likely gone first, 20%
  chance one lands). `tests/autopilot/test_autopilot_chain.py:231-250` encode the inverted number
  ("gone 0.04 each: nowhere near 0.90"), so those tests agree with the code but not with the sources.
- Who notices and when: Eric, on every card, as a wrong percentage; the backups are cut or added wrongly on
  every chain (the claim he approves has fewer or more backups than the pitch's rule gives). The outcome log
  (`waiver_service._numbers`) records the same wrong `land_chance`, which 2027 will fit constants against.
- Severity: wrong action (chain depth) and wrong report (the percentage).
- Smallest fix: make `_land` return `1 - prod(g)` (round 4), keep the `LAND_TARGET` comparison, and fix the
  chain tests that encode the old value.

Reproduction (`/tmp/repro/r06_land.py`, not committed; harness in the appendix):

```python
from base import *
RANKS = {1: 4, 2: 1, 3: 2, 4: 3}          # Eric is LAST: teams 2, 3, 4 claim before him
TXS = [{"id": f"t{t}", "teamId": t, "type": "WAIVER", "status": "EXECUTED", "executionType": "EXECUTE",
        "processDate": NOW - DAY, "proposedDate": NOW - DAY - 1000,
        "items": [{"playerId": 7000 + t, "type": "ADD", "fromTeamId": -1, "toTeamId": t}]} for t in (2, 3, 4)]

def go(label, fas, ranks, txs=TXS):
    P = base()
    weeks, tier, inputs, plan, text = run(P, fas, week_pl=week_payload(ranks=ranks), txs=txs)
    print(f"== {label}")
    print("teams ahead:", [(t.team_id, sorted(t.holes), t.active) for t in inputs.teams_ahead])
    for k in plan.links:
        print(f"  link {k.name}: gone_chance={k.gone_chance}")
    print("  plan.land_chance =", plan.land_chance, " left_out:", [(x.name, x.reason) for x in plan.left_out])
    print(text.body)

# A: ONE add, nobody ahead of Eric except 3 idle teams with no holes -> the add is almost surely still there
fa1 = [fa(player(9001, "Add One", "RB", 9001, 15.0))]
go("A one add, quiet league", fa1, RANKS, txs=[])
# B: four adds everybody is adding (percentChange 10), Eric last, 3 active teams ahead
fas = [fa(player(9001 + i, f"Add {i+1}", "RB", 9001 + i, 20.0 - i), chg=10.0) for i in range(4)]
go("B four hot adds, Eric last", fas, RANKS)
# C: Eric FIRST: nobody can take anything before his claim
go("C Eric first", fas[:1], {1: 1, 2: 2, 3: 3, 4: 4})
# D: Eric FIRST with four adds: nobody can take any, yet the chain is filled to CHAIN_MAX
go("D Eric first, four adds", fas, {1: 1, 2: 2, 3: 3, 4: 4})
```

Output:

```
== A one add, quiet league
teams ahead: [(2, [1, 2, 3, 4, 5, 16], False), (3, [1, 2, 3, 4, 5, 16], False), (4, [1, 2, 3, 4, 5, 16], False)]
  link Add One: gone_chance=0.1208
  plan.land_chance = 0.1208  left_out: []
1. Add Add One (RB): +10.0 over RB Four; vs your starter WR Flex +5.0; 12% likely gone first
Drop: RB Four (pick another below)
Chance one lands: 12%
Decide by Wed 10:00 AM EST; no answer = nothing filed
== B four hot adds, Eric last
teams ahead: [(2, [1, 2, 3, 4, 5, 16], True), (3, [1, 2, 3, 4, 5, 16], True), (4, [1, 2, 3, 4, 5, 16], True)]
  link Add 1: gone_chance=0.8244
  link Add 2: gone_chance=0.8244
  plan.land_chance = 0.9692  left_out: [('Add 3', 'not needed: chain lands 0.97'), ('Add 4', 'not needed: chain lands 0.97')]
1. Add Add 1 (RB): +15.0 over RB Four; vs your starter WR Flex +10.0; 82% likely gone first
2. Add Add 2 (RB): +14.0 over RB Four; vs your starter WR Flex +9.0; 82% likely gone first
Drop: RB Four (pick another below)
Chance one lands: 97%
Decide by Wed 10:00 AM EST; no answer = nothing filed
== C Eric first
teams ahead: []
  link Add 1: gone_chance=0.0
  plan.land_chance = 0.0  left_out: []
1. Add Add 1 (RB): +15.0 over RB Four; vs your starter WR Flex +10.0; 0% likely gone first
Drop: RB Four (pick another below)
Chance one lands: 0%
Decide by Wed 10:00 AM EST; no answer = nothing filed
== D Eric first, four adds
teams ahead: []
  link Add 1: gone_chance=0.0
  link Add 2: gone_chance=0.0
  link Add 3: gone_chance=0.0
  link Add 4: gone_chance=0.0
  plan.land_chance = 0.0  left_out: []
1. Add Add 1 (RB): +15.0 over RB Four; vs your starter WR Flex +10.0; 0% likely gone first
2. Add Add 2 (RB): +14.0 over RB Four; vs your starter WR Flex +9.0; 0% likely gone first
3. Add Add 3 (RB): +13.0 over RB Four; vs your starter WR Flex +8.0; 0% likely gone first
4. Add Add 4 (RB): +12.0 over RB Four; vs your starter WR Flex +7.0; 0% likely gone first
Drop: RB Four (pick another below)
Chance one lands: 0%
Decide by Wed 10:00 AM EST; no answer = nothing filed
```

The repo's own fixture league shows it too (`/tmp/repro/r13_repoint.py`, first card, then after the dropdown
pick; one add, 20% likely gone first, `Chance one lands: 20%`):

Output:

```
1. Add Adam Add (RB): +8.0 over Ben Benchrb; vs your starter Flex Flyer +3.0; 20% likely gone first
2. Add Bob Back (RB): +4.5 over Ben Benchrb; vs your starter Flex Flyer -0.5; 7% likely gone first
Drop: Ben Benchrb (pick another below)
Chance one lands: 26%
Decide by Wed 1:00 AM EST; no answer = nothing filed
----- pick Dee Depth (RB, 9.0)
1. Add Adam Add (RB): +4.0 over Dee Depth; vs your starter Flex Flyer +3.0; 20% likely gone first
Drop: Dee Depth (pick another below)
Chance one lands: 20%
Decide by Wed 1:00 AM EST; no answer = nothing filed
Left out: Bob Back: under 3.0 pts with Dee Depth
----- pick Benchy Wr (WR)
Drop set to Benchy Wr | No claim clears 3.0 pts with Benchy Wr. Pick another drop.
----- approve with the WR pick (empty chain)
Not saved: no claim with Benchy Wr
```

### F2. A team defense on waivers is never an add

- File and line: `src/audible/adapters/espn.py:925` (`parse_free_agents`: `if pid <= 0: unreadable += 1; continue`); the same
  test at `espn.py:738` (`parse_pool_statuses`).
- Input: a `kona_player_info` item for a defense, whose id is negative in ESPN's data (the repo's own fixture
  `tests/fixtures/espn_league_sample.json` has `"fullName": "Texans D/ST", "id": -16034`), status `WAIVERS`,
  `onTeamId` 0, with a projection.
- What happens: counted as `unreadable`, never reaches `add_candidates`, so no chain, card or claim ever names
  a defense, even with a worse bench defense on Eric's roster (output: `Broncos D/ST` is read as
  `unreadable=1`; the kicker beside it is offered).
- What should happen: a defense is a normal add. `waivers.py:10` (module docstring rule 2: "ADD candidates are free agents and waiver players the
  lineup guard would start") and `lineup.py:101` (`guard_label` docstring) ("One rule for rostered players and free
  agents alike ... A D/ST has no `injuryStatus` at all, so it is judged only by bye and projection") describe
  free-agent defenses being judged; `test_autopilot_waiver_card.py:190` states "an ESPN D/ST id is negative";
  the roster side (`parse_roster_entries`) accepts negative ids, so a bench defense is already droppable and
  selectable (`Def Bench (DEF) 2.0`, value `-16001`, passes the relay pattern).
- Who notices and when: Eric never sees a defense streaming card on Tuesday 12-29; nobody is told it was skipped
  (the `unreadable` counter is not shown). Only matters when Eric rosters a second defense, because a starter is
  never dropped by design (see Checked, holds).
- Severity: missed action.
- Smallest fix: accept negative ids in both parsers (reject only 0 / missing) and keep `_digits` in
  `news_factor.py` as is (no depth factor for D/ST).

Reproduction (`/tmp/repro/r04_kdst.py`, not committed; harness in the appendix):

```python
from base import *
P = base()
# a second K and second D/ST on Eric's bench, so a drop exists at both positions
P[602] = (20, player(602, "Kick Bench", "K", 602, 3.0), {})
P[502] = (20, player(502, "Def Bench", "DST", 502, 2.0), {})
# ESPN's D/ST ids are negative (the repo's own fixture: "Texans D/ST", id -16034)
fas = [
    fa(player(9201, "Kick Add", "K", 9201, 12.0)),
    fa(player(-16007, "Broncos D/ST", "DST", 7, 14.0), status="WAIVERS"),
]
reads_fa = parse_free_agents({"players": fas}, season=2026, week=17, weeks=(17,))
print("parse_free_agents: read=%d no_projection=%d unreadable=%d agents=%s" % (
    reads_fa.read, reads_fa.no_projection, reads_fa.unreadable, [a.name for a in reads_fa.agents]))
weeks, tier, inputs, plan, text = run(P, fas, kick_teams=[p["proTeamId"] for _, p, _ in P.values()] + [9201, 7])
show(plan)
print(text.body if text else None)
```

Output:

```
parse_free_agents: read=1 no_projection=0 unreadable=1 agents=['Kick Add']
drop: ChainDrop(player_id=602, name='Kick Bench', score=300)
 link: Kick Add score 1200 gain 900 gone 0.0822 factor 1.0 starter StarterComparison(starter_id=601, starter_name='Kick One', starter_hundredths=800, add_hundredths=1200, difference=400)
 left_out: []
 droppables: [('QB Two', 1), ('RB Four', 2), ('RB Three', 2), ('WR Bench', 3), ('TE Two', 4), ('Kick Bench', 5), ('Def Bench', 16)]
1. Add Kick Add (K): +9.0 over Kick Bench; vs your starter Kick One +4.0; 8% likely gone first
Drop: Kick Bench (pick another below)
Chance one lands: 8%
Decide by Wed 10:00 AM EST; no answer = nothing filed
```

### F3. The role factor fires for an OUT player who is not on the add's team any more

- File and line: `src/audible/autopilot/waiver_inputs.py:430-439` (teammates are built from the pool status
  without a team check; `Teammate` has no team field), `news_factor.py:132-190` (`role_factor`), `news_factor.py:160-163` (the docstring names the
  limitation).
- Input: nflverse depth rows say the add (rank 2) and an RB (rank 1) are both on team NYJ, from the "latest
  row per player" frame; ESPN's pool says that RB is `OUT` and now has a different `proTeamId` than the add
  (he moved teams; his old depth row is stale). The add's earlier read exists and the projection has not moved.
- What happens: factor 1.15 is applied, the score goes 11.00 -> 12.65, the gain 6.00 -> 7.65, and the card
  prints `+7.7 over RB Four` and `role: Star Rusher OUT (depth ahead of Add Back)`.
- What should happen: the pitch (section 1, "Role") says "a SAME-TEAM, same-position player ranked ahead of
  the add ... has ESPN `injuryStatus` OUT / INJURY_RESERVE / SUSPENSION (read from the on-team player pool)".
  The pool item already carries `PoolStatus.pro_team_id`; the add has `FreeAgent.pro_team_id`; they are never
  compared. The docstring calls the misfire a known limitation but the data to remove it is already read.
- Who notices and when: Eric reads `+7.7` and a role line that is false, and the chain can rank this add above
  a better one (or push a 2.9-point add over the 3.0 bar); no one can tell from the card.
- Severity: wrong action (ranking, bar) and wrong report.
- Smallest fix: in `gather`, when filling `ahead_of[fa.player_id]`, drop every id whose
  `statuses[tid].pro_team_id` differs from `fa.pro_team_id`.

Reproduction (`/tmp/repro/r07_stale.py`, not committed; harness in the appendix):

```python
from news_h import *
# the nflverse "latest row per player" keeps a cut/traded player on his OLD team (documented limitation).
# ESPN's own pool says the OUT player now plays for team 40 (proTeamId), the add plays for team 30.
h = ProjectionHistory(); prior_read(h)
out, _ = scen(history=h, mate_team=40)
link = summarize("S1 OUT 'teammate' is now on ESPN proTeamId 40 (add is on 30)", out)
print(out[4].body.splitlines()[0]); print(out[4].body.splitlines()[1])
# the same situation but the teammate is a different POSITION in ESPN's pool (WR) than the depth row (RB)
P = None
```

Output:

```
S1 OUT 'teammate' is now on ESPN proTeamId 40 (add is on 30): factor=Factor(multiplier=1.15, reason='Star Rusher OUT (depth ahead of Add Back); projection unchanged since') reason='Star Rusher OUT (depth ahead of Add Back); projection unchanged since'
    link score=1265 gain=765 starter_add=1100 drop=RB Four/500
1. Add Add Back (RB): +7.7 over RB Four; vs your starter WR Flex +1.0; 15% likely gone first
   role: Star Rusher OUT (depth ahead of Add Back); projection unchanged since
```

(Control, same inputs with the OUT player on the add's team: `r05_news.py` case N1 prints the same factor, so the
only thing that changes the answer is the team id, which the code does not read.)

### F4. A card can be posted after its own deadline

- File and line: `src/audible/autopilot/waiver_card.py:272` (`render` only refuses a missing cutoff, not a past
  one); `waiver_service.py:579-584` posts whatever `render` returns; `chain.py:455` (`cutoff = process - 2 h`).
- Input: a pass runs inside the last two hours before the claims process (a late ESPN week roll, a service
  restart, the pass loop a bit late). The add's `waiverProcessDate` is in 60 minutes, so its cutoff was 60 minutes ago.
- What happens: a card is posted and opens (state `open`) saying `Decide by Wed 1:00 AM EST; no answer =
  nothing filed` while it is already past that time; the Approve tap answers `Not filed: past the cutoff`; the
  next pass expires it. Eric gets a push for a card he cannot act on, and no message says the claim window
  was missed.
- What should happen: pitch section 3: the card gives "the deadline in his time" and the callback "refuses any tap
  after the cutoff"; the pre-mortem lists "the card arrived ... and the cutoff passed" as a failure to avoid. A card
  that is born closed is that failure with a wrong "Decide by".
- Who notices and when: Eric, on any pass that starts inside the last two hours before a claim date (a late ESPN week roll, a restart, a skipped hour).
- Severity: wrong report.
- Smallest fix: in `_cards` (or `render`) treat `plan.cutoff_ms <= now_ms` as no card, log `no-card`, and tell Eric once that the window
  was missed.

Reproduction (`/tmp/repro/r15_pastcutoff.py`, not committed; harness in the appendix):

```python
import sys, tempfile, pathlib
sys.path.insert(0, "/work/tests/autopilot")
import test_autopilot_waiver_service as T
tmp = pathlib.Path(tempfile.mkdtemp(prefix="rig", dir="/tmp"))
clock = T.Clock(T.NOW + 14 * T.HOUR)       # cutoff (process - 2h) was 1 h ago; claims process in 1 h
rig = T.Rig(tmp, apply=True, clock=clock)
print("now is", (T.PROCESS - clock.ms) // 60000, "min before the claims process; cutoff was", (clock.ms - T.CUTOFF) // 60000, "min ago")
rig.pass_()
print("cards posted:", len(rig.relay.posts))
if rig.relay.posts:
    print(rig.relay.posts[-1]["body"])
    rec = rig.rec(); print("record state:", rec.state)
    print("tap Approve ->", rig.approve()["text"])
print("notify texts:", [t[:90] for t in rig.notify.texts])
```

Output:

```
now is 60 min before the claims process; cutoff was 60 min ago
cards posted: 1
1. Add Adam Add (RB): +6.0 over Ben Benchrb; vs your starter Flex Flyer +1.0; 20% likely gone first
2. Add Bob Back (RB): +4.5 over Ben Benchrb; vs your starter Flex Flyer -0.5; 7% likely gone first
Drop: Ben Benchrb (pick another below)
Chance one lands: 26%
Decide by Wed 1:00 AM EST; no answer = nothing filed
record state: open
tap Approve -> Not filed: past the cutoff
notify texts: []
```

### F5. With more than one counted week the default drop is the lowest THIS week, not the lowest score

- File and line: `src/audible/autopilot/chain.py:405-409` (the per-position `lowest` by `_this_week_key`) against
  `chain.py:371-372` and `chain.py:412` (`drop_value` = `drop_score`, weighted over `weeks`), and the opposite
  choice in `waiver_inputs.py:310` (`_candidates` takes the minimum `drop_score`).
- Input: a final over two scoring periods (matchup period `16: [16, 17]`), `weeks == (16, 17)`. Bench RB Three:
  5.0 now, 12.0 next week. Bench RB Four: 6.0 now, no projection next week (counts 0). Add: 15.0 and 15.0.
- What happens: Audible's pick is RB Three (score 11.00, gain `+11.5`); re-pointing the same chain to RB Four
  (score 6.00) gives `+16.5`, a 5-point better move that the card never shows.
- What should happen: pitch section 1 "Gain = adjusted add score minus the drop's score" and `build_chain`'s
  docstring ("the drop is the per-position lowest whose chain has the best first gain"); `_candidates` already
  ranks drops by the weighted score, so the two places disagree.
- Who notices and when: Eric, only for a two-week matchup period, and only when two same-position bench players
  differ in next-week outlook (bye / no projection). The pitch says week-16 claims are "not this build", and at
  week 17 (`weeks == (17,)`) the two keys are the same, so this does not bite on the 12-29 card. It would on any
  card built while ESPN is still on the first week of a two-week final.
- Severity: wrong action (a worse default drop), multi-week only.
- Smallest fix: key `lowest` and the tie-break on `drop_value(e)` (the weighted score) instead of the this-week
  hundredths.

Reproduction (`/tmp/repro/r08_multiweek_drop.py`, not committed; harness in the appendix):

```python
from base import *
P = base()
def setw(pid, d):
    slot, p, k = P[pid]
    p["stats"] = [s for s in p["stats"] if s["statSourceId"] == 0]
    for w, v in d.items():
        p["stats"].append({"appliedTotal": v, "scoringPeriodId": w, "seasonId": 2026, "statSourceId": 1, "statSplitTypeId": 1})
# every other player: same points both weeks
for pid, (slot, p, k) in P.items():
    v = [s["appliedTotal"] for s in p["stats"] if s["statSourceId"] == 1][0]
    setw(pid, {16: v, 17: v})
setw(203, {16: 5.0, 17: 12.0})     # RB Three: lowest THIS week, but 12.0 next week
setw(204, {16: 6.0})               # RB Four: 6.0 this week, no projection next week (counts 0)
fas = [fa(player(9001, "Add Both", "RB", 9001, {16: 15.0, 17: 15.0}))]
two = week_payload(scoring=16, matchup=16, periods={"16": [16, 17]}, schedule=[(16, 1, 4, "WINNERS_BRACKET")])
weeks, tier, inputs, plan, text = run(P, fas, week_pl=two, week=16)
print("weeks", weeks)
print("picked drop:", plan.drop, "gain", plan.links[0].gain)
for e in plan.droppables:
    if e.position_id == 2:
        print("  alternative", e.name, "this-week", e.projection)
alt = inputs.build(drop_id=204)
print("with RB Four as drop: drop", alt.drop, "gain", alt.links[0].gain)
print(text.body.splitlines()[0])
```

Output:

```
weeks (16, 17)
picked drop: ChainDrop(player_id=203, name='RB Three', score=1100) gain 1150
  alternative RB Three this-week 5.0
  alternative RB Four this-week 6.0
with RB Four as drop: drop ChainDrop(player_id=204, name='RB Four', score=600) gain 1650
1. Add Add Both (RB): +11.5 over RB Three; vs your starter WR Flex +5.0; 8% likely gone first
```

## Checked, holds

Each line names the situation of step 2 and what the run showed. The script is in `/tmp/repro`, output below the list.

(1) Roster weeks and tier (`r01_weeks.py`)
- One-week final (matchup period 17 = [17], winners bracket): weeks `(17,)`, writable.
- Two-week final: week 16 gives `(16, 17)` (second week at weight 0.5), week 17 (second week) gives `(17,)`.
- Consolation (`LOSERS_CONSOLATION_LADDER`), third place (`WINNERS_CONSOLATION_LADDER`), no matchup (`None`) and an unknown tier are read-only; `NONE` is writable.
- Semifinal with a final that lists Eric counts both weeks; if the next period lists him in a consolation tier only the first counts.
- `claim_week` is None once any kickoff of the week passed, and for scoring period 18.

(2) Adds (`r02_adds.py`)
- Add on bye, `OUT`, `DOUBTFUL`, `INJURY_RESERVE`, `SUSPENSION`, projected 0 and with no projection this week are never in a chain; `QUESTIONABLE` is.
- Two-week: an add with no projection or 0 next week is left out with `no projection in week 17`; an add with both weeks is kept. (Adds filtered by status are not listed in `left_out`; the pitch does not ask for that.)

(3) Drops (`r03_drops.py`, `r09_marginal.py`, `r17_ahead.py`)
- Not droppable and never picked: a bench player who is OUT, DOUBTFUL, SUSPENSION, INJURY_RESERVE (bench or IR slot), locked (`lineupLocked`), on bye, with no projection, a current ESPN starter, and a bench player the solver would start (13.0 against a 12.0 starter). `QUESTIONABLE` stays droppable.
- A bench player 0.3 better than the FLEX starter (the solver drops that change as under `MIN_GAIN` 0.5) stays droppable; it holds because `lineup.py` itself calls that change noise.
- The only player at his position: a lone TE is the starter, so no TE drop exists and no TE add is offered; a lone starter is never droppable (pitch no-go "bench only").
- ESPN marks a player undroppable: the code reads no such field (`espn.py` has no droppable/locked-for-drop flag; checked by a source search in `r17_ahead.py`). Such a player would be offered in the dropdown and could be the drop of a filed claim; what ESPN then answers was not tested here (no network). No rule here covers it.
- A kicker or a defense that is a lone starter is never droppable, so streaming a K or D/ST needs a spare bench one (by the pitch no-go, not a defect).

(4) Gains (`r02_adds.py`, `r04_kdst.py`, `r12_misc.py`, `r05_news.py`)
- Gain is add score minus drop score in hundredths: 8.00 against 5.00 passes the 3.00 bar; 7.99 does not. Equal gains order by add id, equal drops by player id.
- `vs your starter` is the lowest solver starter in a slot the add can fill (FLEX included): an RB add is compared with the FLEX WR when that is the lowest eligible starter, which is the true marginal move. It uses the add's raw projection, no factor, and this week only.
- Kicker add: `+9.0 over Kick Bench; vs your starter Kick One +4.0`.
- A defense add: see F2.

(5) News factor (`r05_news.py`, `r07_stale.py`, `r16_depth.py`)
- Factor 1.15 when the teammate ahead is `OUT` or `INJURY_RESERVE` and the add's earlier read (same week) equals the current projection; 1.0 when `DOUBTFUL`, when he is back (`ACTIVE`), when there is no earlier read, when the earlier read is for another week, when the projection moved, when the depth load fails (`no depth data (RuntimeError)`), when it is empty, and when there is no news time and no status history.
- Applied once per add to the whole weighted score (`score({16: 15, 17: 15}, (16, 17), 1.15)` = 2588 = 2250 x 1.15 rounded once); the drop (500) and the starter comparison (1100) in the same run are unscaled.
- `depth_ahead`: add listed twice on one team uses his best rank; listed under two teams uses the better rank (no one ahead); listed at two positions uses the ESPN position; a teammate with no ESPN id in the spine, an add with no gsis, a teammate on another team's row, the rank-1 add, and K / D/ST give nobody ahead.
- The pre-news read is kept by `KEEP_PER_PLAYER = 20` readings: with the hourly pass it is lost 20 passes after the news (`r14_hist.py`: still there after 16, gone after 30). The Tuesday-to-Wednesday window is about 18 passes, so this holds for the 12-29 card; it would silently turn the factor off on a longer-lived card.
- A teammate who is a free agent is read from the pool too (the pool filter is FREEAGENT, WAIVERS and ONTEAM).

(6) Chance gone (`r06_land.py`, `r17_ahead.py`)
- Per-team p = 0.04 + 0.30 x trend (+0.10 with a hole at his position), x0.3 for a team with no executed add in 14 days, clamped; 3 idle teams with holes give 12% for one add, 3 active ones with holes and a trending add 82%.
- Eric first: nobody ahead, 0.0. Eric last: every other team. Eric's own rank None: every other team is ahead; another team's rank None: it is ahead; a tie is not ahead.
- The displayed gone percentages match `gone_chance`; only the derived "chance one lands" is wrong (F1).

(7) Names (`r12_misc.py`)
- Two players with one name (an add and the drop, and two adds) print identically on the card (`Add Alex Same ... over Alex Same`); the select value and the news match use the player id, and no written rule asks the card to disambiguate, so not reported.
- An add with no id in one source (no gsis, no ESPN id) gets no depth and no factor, nothing else.
- A defense drop (negative id) passes the relay's value pattern (`-16001`); a defense add: F2.

(8) Chain order (`r02_adds.py`, `r06_land.py`)
- Best gain first, ties by add id; one drop per chain; the chain's drop is the per-position lowest of the best first gain (F5 for multi-week); left-out reasons exist for no projection, depth cut and a re-pointed drop (`under 3.0 pts with X`, `not a WR`). The depth cut itself is wrong by F1.

(9) Card text (`r10_e2e.py`, `r12_misc.py`, `r13_repoint.py`)
- Every number except `Chance one lands` equals the plan's number (`+gain`, `vs your starter`, `likely gone first`, the earliest cutoff in New York time, the headline age from `built_ms`).
- The body stays under 3,500 characters (a 4-link chain with 90-character names and 400-character headlines is 1,651 characters; `_fit` drops left-out, then headline/role lines, before any decision line; the four decision lines per chain cannot reach the limit).
- After a dropdown change: the new drop and gains are recomputed (`+8.0` -> `+4.0 over Dee Depth`), an add that falls under 3.0 is listed as `Left out: Bob Back: under 3.0 pts with Dee Depth`, a drop at another position leaves no claim and the card says `No claim clears 3.0 pts with ...`; Approve with that pick is refused (`Not saved: no claim with ...`).

(10) Projections between card and filing (`r11_refile.py`, run, output not embedded because the notice text carries the league name)
- First add drops under the bar after approval: only the backup is filed (`Filed 1 claims`), the status text does not name the skipped first add. Drop's projection rises: the add under the bar is skipped. A later add rises above the first: the filing keeps the approved order ("in its order" is the written rule in `_file`'s docstring), so the better player is the backup. By design, not reported.

Other things that held: `counted_weeks` never counts a period at 18 or later; `teams_ahead` on a team without a roster read has no holes; the card refuses a tap whose select pick differs from the saved drop (`drop changed`); a link without a waiver date means no card at all (documented in `render`).

## Not reached

- Whether nflverse's `pos_rank` is a rank inside one `pos_slot` (for example WR1 / WR2 / WR3 slots each ranked from 1) or across the position: needs live nflverse data, which this review may not read. `depth_ahead` ignores `pos_slot`; if ranks restart per slot a WR1-slot starter could count as ahead of a WR2-slot add.
- Whether the relay sends `selected` when Eric never touches the dropdown (Approve with `selected=None` answers `Not saved: drop changed, pick it again`): relay code is outside this repository.
- ESPN's real `kona_player_info` item for a waiver defense (status, `onTeamId`): only the repo's fixture for the id sign was available.
- Real week-17 numbers, real waiver order and the real depth chart: no network.

## Appendix: harness and scripts

`/tmp/repro/h.py` (payload builders and the call chain):

```python
"""Throwaway harness: ESPN-shaped payloads -> the real parsers -> gather -> chain -> card."""
from __future__ import annotations
import copy
from collections.abc import Sequence
from typing import Any
from audible.adapters.espn import (
    parse_league_week, parse_roster_entries, parse_all_rosters, parse_free_agents,
    parse_transactions, FreeAgentPool, Headline,
)
from audible.autopilot import waiver_inputs as wi
from audible.autopilot.chain import ChainPlan
from audible.autopilot.news_factor import DepthRow
from audible.autopilot.projection_history import ProjectionHistory
from audible.autopilot.waiver_card import render
from audible.config import load_all_leagues

CONFIG = sorted((c for c in load_all_leagues().values() if c.platform == "espn"), key=lambda c: c.key)[0]
NOW = 1798563600000  # Tue 2026-12-29 17:00Z
DAY = 86_400_000
ME = 1
SLOTS = {"0": 1, "2": 2, "4": 2, "6": 1, "16": 1, "17": 1, "23": 1, "20": 7, "21": 1}
POS = {"QB": 1, "RB": 2, "WR": 3, "TE": 4, "K": 5, "DST": 16}
ELIG = {"QB": [0, 20, 21], "RB": [2, 23, 20, 21], "WR": [4, 23, 20, 21], "TE": [6, 23, 20, 21],
        "K": [17, 20, 21], "DST": [16, 20, 21]}


def player(pid: int, name: str, pos: str, team: int, proj: dict[int, float] | float | None,
           status: str | None = None, **extra: Any) -> dict[str, Any]:
    if isinstance(proj, (int, float)):
        proj = {17: float(proj)}
    stats: list[dict[str, Any]] = [{"appliedTotal": 100.0, "scoringPeriodId": 0, "seasonId": 2026,
                                    "statSourceId": 0, "statSplitTypeId": 0}]
    for w, v in (proj or {}).items():
        stats.append({"appliedTotal": v, "scoringPeriodId": w, "seasonId": 2026,
                      "statSourceId": 1, "statSplitTypeId": 1})
    p: dict[str, Any] = {"defaultPositionId": POS[pos], "eligibleSlots": ELIG[pos],
                         "fullName": name, "id": pid, "proTeamId": team, "stats": stats}
    if status:
        p["injuryStatus"] = status
    p.update(extra)
    return p


def entry(slot: int, p: dict[str, Any], locked: bool = False) -> dict[str, Any]:
    return {"lineupSlotId": slot, "playerId": p["id"],
            "playerPoolEntry": {"id": p["id"], "lineupLocked": locked, "player": p}}


def fa(p: dict[str, Any], status: str = "WAIVERS", process: int = NOW + DAY, chg: float = 0.0,
       owned: float = 10.0) -> dict[str, Any]:
    p = copy.deepcopy(p)
    p["ownership"] = {"percentChange": chg, "percentOwned": owned}
    return {"id": p["id"], "onTeamId": 0, "status": status, "waiverProcessDate": process,
            "player": p}


def week_payload(*, scoring: int = 17, matchup: int = 17, periods: dict[str, list[int]] | None = None,
                 schedule: list[tuple[int, int, int, str]] | None = None,
                 ranks: dict[int, int | None] | None = None) -> dict[str, Any]:
    periods = periods or {"15": [15], "16": [16], "17": [17]}
    schedule = schedule if schedule is not None else [(17, 1, 4, "WINNERS_BRACKET")]
    ranks = ranks if ranks is not None else {1: 3, 2: 1, 3: 2, 4: 4}
    return {
        "id": 1, "seasonId": 2026,
        "status": {"currentMatchupPeriod": matchup, "latestScoringPeriod": scoring},
        "settings": {"rosterSettings": {"lineupLocktimeType": "INDIVIDUAL_GAME",
                                        "lineupSlotCounts": SLOTS},
                     "scheduleSettings": {"matchupPeriods": periods}},
        "schedule": [{"matchupPeriodId": m, "home": {"teamId": h}, "away": {"teamId": a},
                      "playoffTierType": t} for m, h, a, t in schedule],
        "teams": [{"id": t, "owners": [f"{{OWNER-{t}}}"], "waiverRank": r,
                   "transactionCounter": {"acquisitions": 1}} for t, r in ranks.items()],
    }


class Reads:
    def __init__(self, rosters: dict[int, list[dict[str, Any]]], fas: list[dict[str, Any]],
                 pool: list[dict[str, Any]] | None = None,
                 txs: list[dict[str, Any]] | None = None) -> None:
        self.rosters = {"teams": [{"id": t, "roster": {"entries": e}} for t, e in rosters.items()]}
        self.fas = {"players": fas}
        self.pool = pool or []
        self.txs = {"transactions": txs or []}

    def get_roster(self, config, team_id, week, weeks: Sequence[int] = ()):
        return parse_roster_entries(self.rosters, team_id, season=2026, week=week, weeks=weeks)

    def get_all_rosters(self, config, week):
        return parse_all_rosters(self.rosters, season=2026, week=week)

    def get_free_agents(self, config, week, weeks: Sequence[int] = ()):
        return parse_free_agents(self.fas, season=2026, week=week, weeks=weeks)

    def get_player_pool(self, config):
        return copy.deepcopy(self.pool)

    def get_transactions(self, config, period):
        return parse_transactions(self.txs)


def kick(*teams: int, bye: Sequence[int] = (), at: int = NOW + 5 * DAY) -> dict[int, int | None]:
    k: dict[int, int | None] = {t: at for t in teams}
    for t in bye:
        k[t] = None
    return k


def card(*, reads: Reads, week_pl: dict[str, Any], kickoffs: dict[int, int | None],
         news=None, depth=None, history: ProjectionHistory | None = None, week: int = 17,
         drop_id: int | None = None, now: int = NOW):
    lw = parse_league_week(week_pl)
    weeks, tier = wi.counted_weeks(None, lw, ME, week)
    hist = history if history is not None else ProjectionHistory()
    inputs = wi.gather(
        adapter=reads, config=CONFIG, league_week=lw, team_id=ME, week=week, weeks=weeks,
        tier=tier, kickoffs=kickoffs, now_ms=now,
        news=news or (lambda pid: None), depth=depth or (lambda season: ([], [])), history=hist)
    plan = inputs.build(drop_id=drop_id)
    text = render(plan, inputs, league_name="Test League")
    return weeks, tier, inputs, plan, text


def show(plan: ChainPlan) -> None:
    print("drop:", plan.drop)
    for k in plan.links:
        print(" link:", k.name, "score", k.score, "gain", k.gain, "gone", k.gone_chance,
              "factor", k.factor, "starter", k.starter)
    print(" left_out:", [(x.name, x.reason) for x in plan.left_out])
    print(" droppables:", [(e.name, e.position_id) for e in plan.droppables])
```

`/tmp/repro/base.py` (Eric's invented roster and the run helper):

```python
from h import *

def base():
    """Eric's roster (team 1), pro team id = player id. Returns dict name->player and entries."""
    P = {}
    def add(pid, name, pos, proj, slot, status=None, **kw):
        P[pid] = (slot, player(pid, name, pos, pid, proj, status), kw)
    add(101, "QB One", "QB", 20, 0); add(102, "QB Two", "QB", 15, 20)
    add(201, "RB One", "RB", 14, 2); add(202, "RB Two", "RB", 12, 2)
    add(203, "RB Three", "RB", 9, 20); add(204, "RB Four", "RB", 5, 20)
    add(301, "WR One", "WR", 15, 4); add(302, "WR Two", "WR", 11, 4)
    add(303, "WR Flex", "WR", 10, 23); add(304, "WR Bench", "WR", 6, 20)
    add(401, "TE One", "TE", 9, 6); add(402, "TE Two", "TE", 4, 20)
    add(501, "Def One", "DST", 7, 16); add(601, "Kick One", "K", 8, 17)
    return P

def entries(P):
    return [entry(slot, p, kw.get("locked", False)) for slot, p, kw in P.values()]

def other_rosters():
    return {2: [], 3: [], 4: []}

def run(P, fas, kick_teams=None, bye=(), **kw):
    ks = kick_teams or sorted({p["proTeamId"] for _, p, _ in P.values()} | {f["player"]["proTeamId"] for f in fas})
    reads = Reads({ME: entries(P), **other_rosters()}, fas, kw.pop("pool", None), kw.pop("txs", None))
    return card(reads=reads, week_pl=kw.pop("week_pl", week_payload()), kickoffs=kick(*ks, bye=bye), **kw)
```

`/tmp/repro/news_h.py` (news-factor scenario helper):

```python
from base import *
from audible.adapters.espn import Headline
T_OUT = NOW - 1 * DAY       # when the OUT news was published
def scen(*, mate_status="OUT", mate_team=30, add_proj=11.0, depth=None, idmap=None, news_ms=T_OUT,
         history=None, pool_extra=(), add_status=None, extra_fas=(), raise_depth=False):
    P = base()
    add = player(9101, "Add Back", "RB", 30, add_proj, add_status)
    mate = player(8001, "Star Rusher", "RB", mate_team, 17.0, mate_status)
    pool = [{"id": 8001, "onTeamId": 2, "player": mate, "status": "ONTEAM"}] + list(pool_extra)
    depth_rows = depth if depth is not None else [
        DepthRow("00-8001", "NYJ", "RB", 1), DepthRow("00-9101", "NYJ", "RB", 2)]
    ids = idmap if idmap is not None else [
        {"espn_id": 8001, "gsis_id": "00-8001", "pfr_id": None},
        {"espn_id": 9101, "gsis_id": "00-9101", "pfr_id": None}]
    def depth_fn(season):
        if raise_depth: raise RuntimeError("down")
        return depth_rows, ids
    hist = history if history is not None else ProjectionHistory()
    def news(pid):
        return Headline("Star Rusher out", news_ms) if pid == 8001 and news_ms is not None else None
    fas = [fa(add, chg=4.0)] + list(extra_fas)
    out = run(P, fas, kick_teams=[p["proTeamId"] for _, p, _ in P.values()] + [30, 31, 32, 33],
              pool=pool, depth=depth_fn, news=news, history=hist)
    return out, hist

def prior_read(hist, hundredths_=1100, ms=NOW - 3 * DAY, week=17, status=None):
    from audible.autopilot.projection_history import Reading
    hist.record(CONFIG.key, 9101, Reading(ms, week, hundredths_, status))
def summarize(label, out):
    weeks, tier, inputs, plan, text = out
    link = plan.links[0] if plan.links else None
    print(f"{label}: factor={inputs.factors.get(9101)} reason={inputs.role_reasons.get(9101)!r}")
    if link: print(f"    link score={link.score} gain={link.gain} starter_add={link.starter.add_hundredths if link else None} drop={plan.drop.name}/{plan.drop.score}")
    return link
```
