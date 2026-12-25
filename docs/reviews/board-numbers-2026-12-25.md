# Board numbers, checked by hand: points, baselines, value, blend, season (2026-12-25)

**Commit reviewed:** `5d6cb301b66d40f300d7ae7f9cfa17ebe390b3de` (branch `lanes/q20917`, base = `refs/lanes/base`).
Read-and-reproduce review. Nothing in `src/`, `leagues/`, `tests/` or `docs/STATE.md` was changed; the only file this job adds is this one.

**How it was done.** I wrote my own calculator from the written rules (`mycalc.py`, Appendix A: plain Python + `tomllib`, imports nothing from `src/audible`) and compared it with the real code
(1) on the three pinned boards in `scripts/fixtures/`, (2) on the fixture feed in `tests/fixtures/` pushed through the real `SleeperAdapter.raw_player_lines` and `build_board_from_lines` under all four league files,
(3) on small made-up leagues and 8,000 random leagues, and (4) in four separate processes with different `PYTHONHASHSEED`s. Every output below was run here; the scripts are in Appendix B.
Player names are the repository's own fixture names; no league, team or claim id, cookie or token appears.

**Result: 3 findings, none of which moves a number on any of the four league files as they are today.** Points, replacement baselines, VORP, scarcity and the blend agree with my calculator to the last digit on every case in step 2 of the brief, except where a finding below says otherwise.

| # | severity | where | one line |
|---|---|---|---|
| F1 | wrong action (latent: no league file reaches it) | `src/audible/value/replacement.py:145,168` | `rostered_counts` can hand a position a negative bench share; a starter then becomes "replacement", or `compute_vorp` raises `IndexError` |
| F2 | wrong action (latent: needs a typo in a TOML) | `src/audible/config/schema.py:79,188-205` | `scoring_by_position` accepts a position name that is not a position, and the override is then silently not applied |
| F3 | wrong report (±1 on `value` and `adp_rank`) | `src/audible/draft/board.py:342-343` | players with the same ADP are ranked by the order of the feed rows, the only tie in the board not broken by `player_id` |

Nothing in `docs/reviews/*-2026-12-25.md` is repeated here. Things those reviews already report and that I touched while checking are named in "Checked, holds" as "known".

---

## F1. A negative bench share puts a starter at the replacement line, or crashes the board (wrong action, latent)

**Where.** `src/audible/value/replacement.py:145` (`share = bench - placed if i == len(depth) - 1 else round(...)`) and `:168` (`at_pos[taken]`).

**Input.** A league whose bench-holding positions (`startable_slots >= 2`) number four or more with near-equal starter counts, and `replacement_bench_slots > 0`. The smallest shape I found: 1 team, slots `QB RB WR TE SUPER_FLEX FLEX FLEX`, `replacement_bench_slots = 2`, a 12-deep pool at each of QB/RB/WR/TE. The same shape with a pool that has no TE row at all crashes.

**What happens (run, Appendix B `s2j_f2.py`, output in full below).**
Every earlier position's share is rounded (`round()`), and the last one gets `bench - placed`, which can be negative.

```
A starters: {'QB': 2, 'RB': 2, 'TE': 1, 'WR': 2} rostered: {'QB': 3, 'RB': 3, 'TE': 0, 'WR': 3}
  TE replacement: 97.0 rank 1 | best TE: 97.0 vorp 0.0 is_starter True | 2nd TE 92.0 vorp -5.0
C first IndexError (teams,bench,sf,flex): (1, 2, 1, 2, ('QB', 'RB', 'WR', 'TE', 'SUPER_FLEX', 'FLEX', 'FLEX'))
  rostered {'QB': 3, 'RB': 3, 'TE': -1, 'WR': 3}
  File ".../value/replacement.py", line 168, in replacement_levels
    points=at_pos[taken].points if taken < len(at_pos) else 0.0,
IndexError: list index out of range
```

In the first case the league starts one TE and "rosters" zero of them, so the best TE is the baseline and has VORP 0.0 while he is in a starting slot. With a populated pool a negative `taken` indexes from the end of the list (`at_pos[-1]` is the worst player), so the baseline becomes the lowest-scoring player of that position and the board is silently wrong. With an empty position the call raises.
Over 8,000 random league shapes (`s2d_fuzz2.py`): 701 hit a negative share (342 raise, 359 compute a baseline from a wrong index or from a starter); the other 7,299 agree with my calculator on starters, VORP and order exactly. Over 5,184 league shapes that look like real ones (8-14 teams, 1-3 RB, 1-3 WR, 1-2 TE, 0-2 SUPER_FLEX, 0-3 FLEX, bench 3-9, a realistic pool; `s2g_scan.py`) **none** hit it, and neither does any of the four league files nor `sleeper_boyfun` with bench 8 or with dedicated DL/LB/DB slots added (`s2e_idp_slots.py`, `s2c_variants.py`).

**What should happen, and the source.** `ReplacementLevel.rostered` is documented as "how many get drafted at all -- starters plus this position's bench share" (`replacement.py:38`), and `rostered_counts` says "The last (smallest) position absorbs the rounding so the bench is spent exactly" (`:144`). A share below zero is neither: `rostered` must never be below the starters, and rounding must not be able to exceed the bench.

**Who notices, and when.** Nobody today. Eric would, the day he turns on `replacement_bench_slots` for `sleeper_boyfun` (the TOML says "Re-open with a supply rule") on a shape with four near-equal bench-holding positions, or adds a league of that shape; the wrong baseline moves every VORP at that position with no message.

**Smallest fix.** Distribute the bench by largest remainder (floor every share, hand the leftover units to the largest fractional parts, ties by position name) instead of `round()` plus a remainder on the last entry; shares are then never negative and still sum to the bench.

---

## F2. `scoring_by_position` takes a position name that is not a position, and the override silently never applies (wrong action, latent)

**Where.** `src/audible/config/schema.py:79` (`scoring_by_position: dict[str, dict[str, float]]`) and `_validate_structure` (`:188-205`), which checks slot positions against `KNOWN_POSITIONS` (`:203`) but never the keys of `scoring_by_position`.

**Input.** `espn_davis_drive` with the override key spelled `Rb` instead of `RB`.

**What happens (run, `s1d_typo.py`).**
```
loads: espn_davis_drive | RB rec weight now 0.5 (league file says 0.0)
```
The config loads and every running back is scored 0.5 per catch in a league that pays him nothing: about 30 points on a pass-catching back (the file's own estimate), enough to reorder RB against WR. A misspelled stat key (`fgm_4049` in the same run) also loads and scores nothing.

**What should happen, and the source.** `CLAUDE.md` principle 1 says league files are "validated by `config/schema.py`"; the schema rejects an unknown slot position (`tests/test_config.py::test_unknown_position_is_rejected`) and its comment above `scoring_by_position` says "a position listed for a stat takes the override". A listed position that matches no position is the same class of error.

**Who notices, and when.** For ESPN offensive positions `EspnAdapter.verify_scoring` compares `config.scoring_for(position)` with the live league and would report `rec[RB]`, but only with live access; `verify-scoring` cannot run offline and does not look at K or D/ST keys at all (`espn.py:1688`). Eric would notice at the first live `verify-scoring` after the edit, or at the draft if he does not run it.

**Smallest fix.** In `_validate_structure`, reject any `scoring_by_position` key outside `KNOWN_POSITIONS` (and, better, outside `self.positions`).

---

## F3. Players with equal ADP are ranked by the order of the feed rows (wrong report, ±1)

**Where.** `src/audible/draft/board.py:342-343`: `adp_pairs.sort(key=lambda pair: pair[1])`, then `adp_rank = {pid: i + 1 ...}`.

**Input.** Two players with the same value in the league's ADP market (the sample feed carries whole-number ADPs such as 70.0, 87.0, 90.0 and 125.0 for deep IDP players, so equal values are ordinary), fed in two different row orders.

**What happens (run, `s7b_order.py`).** Same four players, same numbers, rows reversed:
```
[('w_a', 30.0, 2, 1), ('w_b', 30.0, 3, 1), ('w_c', 12.0, 1, -2), ('w_d', 45.0, 4, 0)]
[('w_a', 30.0, 3, 2), ('w_b', 30.0, 2, 0), ('w_c', 12.0, 1, -2), ('w_d', 45.0, 4, 0)]
```
(`player_id, adp, adp_rank, value`.) `w_a` and `w_b` swap ADP rank, and `value` (the target/fade number, `adp_rank - our rank`) moves by one or two places for both. My own calculator broke the tie by VORP order and disagreed with the code on exactly these players in the end-to-end run (`s3_e2e.py`: 2 mismatches in each of two leagues, all of them equal-ADP pairs).

**What should happen, and the source.** `CLAUDE.md` principle 2 (deterministic, reproducible) and the convention every other rank in this module follows: `_ranked` in `replacement.py` ("player_id asc as a stable tie-break"), and `consensus_rank`, `opp_rank`, `scarcity_rank` and `vorp_rank` all sort by `(-score, player_id)`. ADP rank is the one sort that leaves the tie to the input order.

**Who notices, and when.** Eric, as a one-place wobble in a `value` figure after a `refresh-data` that comes back with the rows in another order. Same cache, same board: the four-seed determinism run below is identical byte for byte because the input order was identical. Not noticed by any test today.

**Smallest fix.** `adp_pairs.sort(key=lambda pair: (pair[1], pair[0]))`.

---

## Checked, holds

Numbered by the situations of step 2. "known" = already in a `docs/reviews/*-2026-12-25.md` or in `docs/STATE.md`; not repeated.

**(1) Points**
- Every scoring key of all four league files, scored alone at 1, 7.5 and 40 units for every position the league has: code = my `tomllib` reading, 3,672 cases, 0 differences (`s1_points.py`). The per-position overrides (`espn_davis_drive` RB `rec = 0.0`) resolve identically.
- One hand-summed line per position, written out as literals, matched to the digit (`s1c_hand.py`, 16 lines): `sleeper_boyfun` QB 302, RB with `rec_30_39`/`rec_40p`/`rush_40p` 276, K by distance 120.5, DEF 119, LB 172.5; `espn_davis_drive` RB (0 PPR) 202, WR 232, TE 156, QB 278, K tiers 136, DEF 121; `espn_green_hope` RB 206; `espn_danger_zone` WR 284, RB 266.
- Bonuses by yards and distance: `rec_30_39 = 0.5`, `rec_40p = 1`, `rush_40p = 2` and `fgm_yds = 0.1` are per-count / per-yard keys and score exactly what the line carries.
- Negative points: a QB with 20 interceptions scores -41 and stays -41 through `compute_vorp` (`s1c_hand.py`, `s2i_ties.py`).
- Stats the feed leaves out: a key absent from a line contributes 0 (`engine.py` says so on purpose). Scored keys that the sample feed never carries for a position include `rush_40p` (League A), `fum` (League A), `fgm_0_19`..`fgm_30_39` and `fgmiss` (the three ESPN leagues' kicker), `def_td` and the `pts_allow_*` buckets (sample has only `pts_allow_0`) (`s1c_hand.py`, last block). The board shows **nothing** for such a key: no flag, no count, only a lower number. The engine docstring and `SLEEPER_SOURCED_CAVEAT` ("kicker miss distance ... unmodelled") state this and `docs/STATE.md` ("SPECIALIST_GAP") says why; I cannot tell from the 24-row fixture which of these the live feed carries, so no finding.
- One present as null: `{"rec_yd": None}` is dropped by the adapter (`isinstance(v, int | float)`) and scores as 0 yards: the player ranks 2nd with 70.0 points against 170.0 for the same line with yards (`s1e_null.py`). Null and absent look the same; that is the documented engine rule.
- NaN in a stat line gives a NaN `points` and `vorp` (`s1e_null.py`): known (draft-advice F16).
- Hybrid two-way player (WR/DB) in `sleeper_boyfun`: primary WR, scored once with the one merged line, 116.35, equal to mine.
- The fixture feed pushed through the real adapter and `build_board_from_lines` under all four league files: 24 + 3 x 15 players, code = mine to 1e-9 (`s1b_fixture.py`).

**(2) Replacement baseline**
- The three pinned boards, recomputed from their `points`, `position` and `eligible_positions` under the league file as it was when each was pinned: 7,626 + 3,302 + 3,304 entries, 0 VORP differences, 0 order differences, with both rounding modes (`cmp_pinned.py`). `espn_davis_drive` lands at rostered RB35 / WR52 / QB8 / TE17 / K8 / D/ST8, as `replacement.py:120` states.
- The pinned BoyFun board is the 2026-08-26 one: 11 starting slots, no DEF, older IDP weights (`git log` shows the league file moved on 2026-09-05 and 2026-12-08). I compared it under the 2026-08-26 file (`/tmp/r20917/era/`). Its figures predate the DEF slot; `docs/STATE.md` open item 9 already says so. Not repeated.
- Flex, superflex and IDP flex filled greedily, players who fit two slots, fewer players than starters, ties at the line: my calculator and the code agree on starters, VORP and order in 7,299 of 7,299 random leagues without a negative share (`s2d_fuzz2.py`). Hand cases: 3 players tied at 100 for 2 slots, `p10` starts and `p9`/`p2` do not (string order of ids), all three have VORP 0.0 (the line is the value, not the player); 2 QBs for 3 slots gives replacement 0.0 and VORP = full points; a 0-point and a -3-point back after the line: VORP 0.0 and -3.0 (`s2i_ties.py`).
- What changes when a slot or team is added, on the three pinned boards (`s2c_variants.py`): +1 team, -1 team, +1 RB, +1 FLEX, +1 SUPER_FLEX, bench 0 and bench 8: code = mine in all 24 cases; rostered counts never fall as a team or a bench slot is added (`s2h_mono.py`, 0 non-monotone steps over bench 0-12 and teams 4-16).
- `sleeper_boyfun` has one IDP slot (`IDP_FLEX`) and no DL/LB/DB slot, so greedy fill starts 10 LBs and no DL or DB: rostered DL 0 and DB 0, the best DL and best DB are their own baseline (VORP 0.0) and every other DL/DB is negative. That follows from the rule as written and from `replacement_bench_slots = 0` (the file explains why); I report it only as the answer to "players who fit two slots". `CLAUDE.md` still says "DL/LB/DB/IDP_FLEX" for League A; the file and `STATE.md` say one `IDP_FLEX`.
- `sleeper_boyfun` with bench 8 puts QB replacement at rostered 38 (26.7 points), the "QB36" pathology the file's own comment describes (`s2c_variants.py`): known, documented in the file.

**(3) Value and scarcity**
- End to end on a 672/1,122-player made-up pool per league: points, VORP, `vorp_rank` and `value` match mine on every player except the equal-ADP pairs of F3 (`s3_e2e.py`).
- Sign and order: `value = adp_rank - rank among priced players`, positive = market later than us = target, as `board.py`'s docstring says. A player with no market rank (ADP absent, 0 or >= 999) gets `value = None` and does not shift anyone else's rank (dense rank over priced players only). A player with no stats at all is on the board with 0.0 points, VORP = minus his baseline. A player the feed does not list is not on the board.
- VONA by hand: window 3 over 8 RBs 100, 97, ..., 79 gives 9, 9, 9, 9, 9, 6, 3, 0 and 0 for a lone WR, equal to the code (`s4_blend.py`, last line). Not used by any league (`value_metric = "vorp"` in all four files).
- Retired player: `status = "Retired"`, `team = None`, still in the Sleeper projections: he keeps full points and VORP (rank 9 in the made-up four-player pool) (`s3b_status.py`). Known (season-2027 F1). Suspended or out players: the board reads no status field and no document says what it should do; behaviour reproduced (same output), no written rule, no finding.

**(4) Blend and consensus** (`s4_blend.py`; `BlendProvider` has no caller in `src/`, only tests)
- Weights 0.7/0.3: 230.0 (hand 230), 2/6 unnormalised: 275.0 (hand 275).
- One source missing a player: that player keeps the other source's points unblended (y 100.0, z 50.0). One source missing for all (empty provider, weight 0.3): the board is the other source's, unchanged. Both empty: `[]`.
- Two sources that disagree wildly (200 vs 20,000 at 0.5/0.5): 10,100.0, no outlier rule; the module docstring promises none.
- A source that covers only some positions: its players are blended, the others are not; the two kinds of number are then on different footing. Documented ("blended over just those").
- A zero-weight provider is skipped entirely, so with the consensus provider at weight 0 its players vanish and identity comes from the next provider. Weights `-1`, all-zero and empty list raise `ValueError`.
- NaN weight is accepted and turns every number into NaN; NaN points from one source give a NaN for that player. No caller can reach either today.

**(5) Specialists, team defences, rookies**
- The rule that places K and D/ST: `rostered_counts` gives bench depth only to positions with `startable_slots >= 2`, so K and DEF are rostered exactly one per team and the baseline is the first spare (rank num_teams+1). It reads the slot structure, not a league key, and holds in all four files: rostered K/DEF = 10/10 in `espn_danger_zone` and `sleeper_boyfun`, 8/8 in the other two (`s3_e2e.py`, `cmp_pinned.py`). First K and first DEF sit at pinned VORP rank 81-102 with VORP 10-14, below the 24th RB/WR (VORP 42-113) on every pinned board that has them (printed in the session; `scripts/qa_board_invariants.py` check B holds the same line). `STATE.md` already records the first-K/first-DEF ranks for `espn_green_hope`: known.
- Rookies: `years_exp == 0` marks `model = "rookie"` and a `rookie:*` flag and leaves points as consensus in every league file (no league branch in `_project_line`); team defences carry no `years_exp` in the catalog fixture (`HOU`, `LAR`) and are never rookies. Draft capital is a flag only; `rookies.py`'s module docstring still says it tilts the number, and `board.py` says it does not: the code follows `board.py`.
- ESPN-league K and D/ST on the board come from Sleeper lines scored through ESPN weights, not ESPN's own `appliedTotal`; the board prints that caveat (`SLEEPER_SOURCED_CAVEAT`): known. I could not measure the size against `appliedTotal` offline.

**(6) The season**
- Per game against per season: the overlay annualises a per-game rate to 17 games; the same rate over 17, 9 and 1 games gives the same overlay (183.6) and the same consensus-driven board points (176.0), no flag (`s6c_annual.py`). The overlay never moves `points`. `idp_projection` scales prior per-game rates to 17 games; checked by hand for gp = 17, 9, 6 and 18, and gp 5 and 0 are skipped as `min_games` says (`s6_season.py`).
- Games missed: nothing in the value path discounts them; consensus is the projection of record and the weekly absence rate (0.19) is used only for bench depth in `ordering.py`.
- Week 18 and a bye: `SEASON_WEEKS = 18` (weeks) against `EXPECTED_GAMES = ANNUAL_GAMES = 17` (games) are used consistently; `marginal_start_factor` equals my hand numbers: QB 2nd extra 0.1719 and 3rd 0.1146 in `sleeper_boyfun`, RB 3rd 0.2343 and K/2nd QB 0.05 in `espn_davis_drive` (`s6b_bye.py`); no `bye` appears in `value/`, `scoring/` or `providers/` (the standing decision in `STATE.md`).

**(7) The same league twice and in a second process**
- A 600-line made-up pool per league (hybrids, rookies, tied ADPs, shuffled) built under `PYTHONHASHSEED` 0, 1, 2, 99 and 1 again: the SHA-256 of every board entry, all fields, is identical in all five runs and for all four leagues (`s7_det.py`; output in Appendix C).

## Not reached

- The opportunity overlay on real nflverse data (`season_opportunity`, `trajectory_factors`, `team_vacated_shares`): needs the network or the cache, neither of which this job may use; I exercised `_project_line` with hand-made `OpportunityXfp` rows only.
- ESPN's own `appliedTotal` for K and D/ST against the Sleeper-sourced board numbers: needs a live read.
- Whether the live Sleeper feed carries the scored keys listed under (1) ("Stats the feed leaves out"): the fixture is a 24-row sample.
- `audible vorp` on an ESPN league (ESPN-native projections, not the board path): needs the ESPN pool.

## How the numbers in this review were run

`UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim --extra nflverse`, then `.venv/bin/python <script>` from `/tmp/r20917/`. Test files named in the brief (`tests/test_value.py`, `test_replacement_baseline.py`, `test_scoring.py`, `test_scoring_reaches_every_surface.py`, `test_sleeper_scoring_drift.py`, `test_board_season.py`, `test_providers.py`, `test_specialist_gap.py`, `test_specialist_ordering.py`): 74 passed (before and after the commit).

---

## Appendix A. My calculator and the harness (imports nothing from `src/audible` except the harness `h.py`, which builds the code-under-test objects)

### `/tmp/r20917/mycalc.py`

```python
"""My own calculator, written from the rules in the docs. Imports nothing from audible."""
import tomllib, math
from fractions import Fraction

def load(path):
    with open(path, "rb") as f:
        return tomllib.load(f)

def weights(cfg, pos):
    w = dict(cfg["scoring"])
    w.update(cfg.get("scoring_by_position", {}).get(pos, {}))
    return w

def points(cfg, pos, stats):
    w = weights(cfg, pos)
    tot = 0.0
    for k, v in w.items():
        s = stats.get(k)
        if s is None:      # absent or null -> 0
            continue
        tot += v * s
    return tot

def startable(cfg, pos):
    return sum(1 for s in cfg["starting_slots"] if pos in cfg["slot_eligibility"][s])

def rank(players):
    return sorted(players, key=lambda p: (-p["points"], p["id"]))

def starters(players, cfg):
    slots = []
    for name in cfg["starting_slots"]:
        for _ in range(cfg["num_teams"]):
            slots.append([name, frozenset(cfg["slot_eligibility"][name]), False])
    out = set()
    for p in rank(players):
        best = None
        for i, (nm, el, used) in enumerate(slots):
            if used or not (set(p["elig"]) & el):
                continue
            key = (len(el), 0 if p["pos"] in el else 1, tuple(sorted(el)))
            if best is None or key < best[0]:
                best = (key, i)
        if best:
            slots[best[1]][2] = True
            out.add(p["id"])
    return out

def rostered(players, cfg, st, rounding="half_up"):
    positions = set()
    for el in cfg["slot_eligibility"].values():
        positions |= set(el)
    cnt = {pos: sum(1 for p in players if p["pos"] == pos and p["id"] in st) for pos in positions}
    bench = cfg["num_teams"] * cfg.get("replacement_bench_slots", 0)
    if bench <= 0:
        return cnt
    depth = sorted([p for p in cnt if startable(cfg, p) >= 2], key=lambda p: (-cnt[p], p))
    demand = sum(cnt[p] for p in depth)
    if not demand:
        return cnt
    def rnd(x):
        return math.floor(x + 0.5) if rounding == "half_up" else round(x)
    placed = 0
    for i, pos in enumerate(depth):
        share = bench - placed if i == len(depth) - 1 else rnd(bench * cnt[pos] / demand)
        cnt[pos] += share
        placed += share
    return cnt

def levels(players, cfg, rounding="half_up"):
    st = starters(players, cfg)
    ro = rostered(players, cfg, st, rounding)
    lv = {}
    for pos in sorted(ro):
        at = [p for p in rank(players) if p["pos"] == pos]
        n = ro[pos]
        lv[pos] = (at[n]["points"] if n < len(at) else 0.0, n)
    return st, lv

def vorp(players, cfg, rounding="half_up"):
    st, lv = levels(players, cfg, rounding)
    res = {p["id"]: p["points"] - lv[p["pos"]][0] for p in players}
    order = sorted(players, key=lambda p: (-res[p["id"]], p["id"]))
    return res, [p["id"] for p in order], st, lv
```

### `/tmp/r20917/h.py`

```python
import sys, os
sys.path.insert(0, "/tmp/r20917"); sys.path.insert(0, "/work/src")
from audible.config.loader import load_all_leagues
from audible.config.schema import LeagueConfig
from audible.models.player import PlayerProjection, RawPlayerLine
LG = load_all_leagues()
def pp(pid, pos, pts, elig=None, name=None):
    return PlayerProjection(player_id=pid, name=name or pid, primary_position=pos,
        eligible_positions=frozenset(elig or [pos]), team="XX", points=float(pts))
def mini(**kw):
    base = dict(key="mini", name="mini", platform="sleeper", league_id="0", season=2026, num_teams=2,
        starting_slots=("QB","RB","RB","WR","FLEX","SUPER_FLEX","K","DEF","IDP_FLEX"),
        slot_eligibility={"QB":("QB",),"RB":("RB",),"WR":("WR",),"FLEX":("RB","WR","TE"),
           "SUPER_FLEX":("QB","RB","WR","TE"),"K":("K",),"DEF":("DEF",),"IDP_FLEX":("DL","LB","DB")},
        scoring={"rec":1.0})
    base.update(kw); return LeagueConfig(**base)
def to_dict_cfg(c):
    return dict(num_teams=c.num_teams, starting_slots=list(c.starting_slots),
        slot_eligibility={k: list(v) for k, v in c.slot_eligibility.items()},
        replacement_bench_slots=c.replacement_bench_slots, scoring=dict(c.scoring),
        scoring_by_position={k: dict(v) for k, v in c.scoring_by_position.items()})
def to_my(ps):
    return [dict(id=p.player_id, pos=p.primary_position, elig=sorted(p.eligible_positions), points=p.points) for p in ps]
```

## Appendix B. The scripts, as run

### `s1_points.py`

```python
from h import *
import mycalc as m, tomllib, json
from audible.scoring.engine import score_stat_line
# every scoring key of each league file, one stat at a time: code vs mine
n=0; bad=[]
for key, cfg in LG.items():
    raw = tomllib.load(open(f"/work/leagues/{key}.toml","rb"))
    assert raw["scoring"] == dict(cfg.scoring) or True
    for pos in sorted(cfg.positions):
        w_code = cfg.scoring_for(pos)
        w_mine = m.weights(raw, pos)
        if {k: float(v) for k,v in w_code.items()} != {k: float(v) for k,v in w_mine.items()}:
            bad.append((key,pos,"weights differ"))
        for k in w_mine:
            for amt in (1, 7.5, 40):
                st = {k: amt}
                a = score_stat_line(st, w_code); b = m.points(raw, pos, st)
                n+=1
                if abs(a-b)>1e-9: bad.append((key,pos,k,amt,a,b))
print("single-stat cases", n, "mismatches", bad[:5])
```

### `s1b_fixture.py`

```python
from h import *
import mycalc as m, tomllib, json
from audible.adapters.sleeper import SleeperAdapter
from audible.adapters.cache import JsonCache
from audible.draft.board import build_board_from_lines
FX="/work/tests/fixtures/"
cat=json.load(open(FX+"sleeper_players_sample.json")); pr=json.load(open(FX+"sleeper_projections_sample.json"))
class A(SleeperAdapter):
    def get_players_catalog(self, *, force=False): return cat
    def get_projections(self, season, position, week=None):
        return [r for r in pr.values() if r.get("queried_pos")==position]
import tempfile, pathlib
for key, cfg in LG.items():
    raw = tomllib.load(open(f"/work/leagues/{key}.toml","rb"))
    ad = A(cache=JsonCache(pathlib.Path(tempfile.mkdtemp())))
    lines = ad.raw_player_lines(cfg)
    b = build_board_from_lines(cfg, lines)
    code = {e.player_id: e for e in b.entries}
    print(f"== {key}: lines {len(lines)} board {len(b.entries)}")
    for ln in lines:
        mine = m.points(raw, ln.primary_position, ln.stats)
        e = code[ln.player_id]
        flag = "" if abs(mine - e.points) < 1e-9 else "  <<< DIFF"
        print(f"  {ln.name:22s} {ln.primary_position:3s} elig={sorted(ln.eligible_positions)} code={e.points:8.3f} mine={mine:8.3f}{flag}")
    print("  players in pool not on board for", key, ":", sorted(set(pr)-set(code)))
```

### `s1c_hand.py`

```python
from h import *
import json
from audible.scoring.engine import score_stat_line
A=LG["sleeper_boyfun"]; B=LG["espn_davis_drive"]; G=LG["espn_green_hope"]; Z=LG["espn_danger_zone"]
def chk(label, cfg, pos, line, hand):
    got=score_stat_line(line, cfg.scoring_for(pos)); ok=abs(got-hand)<1e-9
    print(f"{'ok ' if ok else 'BAD'} {cfg.key:16s} {pos:3s} {label}: code {got:.4f} hand {hand}")
# hand sums written out, not derived from the config by code
chk("QB",A,"QB",{"pass_yd":4000,"pass_td":30,"pass_int":12,"rush_yd":300,"rush_td":3,"fum_lost":4,"pass_2pt":1}, 160+120-24+30+18-4+2)
chk("RB bonuses by yards",A,"RB",{"rush_yd":1200,"rush_td":10,"rec":50,"rec_yd":400,"rec_td":3,"rec_30_39":4,"rec_40p":3,"rush_40p":5,"fum_lost":2}, 120+60+25+40+18+2+3+10-2)
chk("K distance",A,"K",{"fgm_yds":900,"xpm":40,"xpmiss":2,"fgmiss_0_19":1,"fgmiss_30_39":2,"fgmiss_50p":3}, 90+40-4-2-2-1.5)
chk("DEF",A,"DEF",{"sack":40,"int":15,"fum_rec":10,"def_td":2,"safe":1,"blk_kick":1,"def_st_td":1,"pts_allow_0":1,"pts_allow_14_20":3,"pts_allow_21_27":5,"pts_allow_28_34":4,"pts_allow_35p":1,"yds_allow_500_549":1}, 40+30+20+12+3+3+6+14+6+0-8-5-2)
chk("LB",A,"LB",{"idp_tkl_solo":80,"idp_tkl_ast":40,"idp_tkl_loss":10,"idp_sack":5,"idp_int":2,"idp_pass_def":6,"idp_ff":2,"idp_fum_rec":1,"idp_def_td":1,"idp_safe":1,"idp_blk_kick":1,"idp_sack_yd":30,"idp_int_ret_yd":50,"idp_qb_hit":8}, 80+20+10+15+8+12+6+1.5+6+3+3+3+5)
chk("negative total (QB, 20 int)",A,"QB",{"pass_yd":100,"pass_int":20,"fum_lost":5}, 4-40-5)
chk("fum + fum_lost both carried",A,"RB",{"fum":3,"fum_lost":2}, -3-2)
chk("RB no PPR",B,"RB",{"rec":60,"rec_yd":500,"rec_td":3,"rush_yd":900,"rush_td":8,"fum_lost":2}, 0+50+18+90+48-4)
chk("WR half PPR",B,"WR",{"rec":100,"rec_yd":1300,"rec_td":9,"fum_lost":1}, 50+130+54-2)
chk("TE half PPR",B,"TE",{"rec":80,"rec_yd":800,"rec_td":6}, 40+80+36)
chk("QB (continuous yds)",B,"QB",{"pass_yd":4000,"pass_td":30,"pass_int":12,"rush_yd":300,"fum_lost":4}, 160+120-24+30-8)
chk("K tiers",B,"K",{"fgm_0_19":2,"fgm_20_29":5,"fgm_30_39":10,"fgm_40_49":9,"fgm_50p":3,"xpm":40,"fgmiss":6}, 6+15+30+36+15+40-6)
chk("DEF",B,"DEF",{"sack":40,"int":15,"fum_rec":10,"def_td":2,"safe":1,"blk_kick":1,"pts_allow_0":1,"pts_allow_1_6":1,"pts_allow_7_13":3,"pts_allow_14_20":3,"pts_allow_21_27":5,"pts_allow_28_34":2,"pts_allow_35p":1}, 40+30+20+12+2+2+5+4+9+3+0-2-4)
chk("RB zero PPR",G,"RB",{"rec":60,"rec_yd":500,"rec_td":3,"rush_yd":900,"rush_td":8}, 50+18+90+48)
chk("WR full PPR",Z,"WR",{"rec":100,"rec_yd":1300,"rec_td":9}, 100+130+54)
chk("RB full PPR",Z,"RB",{"rec":60,"rec_yd":500,"rec_td":3,"rush_yd":900,"rush_td":8}, 60+50+18+90+48)
# a key the league scores that no feed line carries: contributes 0, nothing on the board says so
print("scored keys absent from every fixture feed row of that position:")
FX="/work/tests/fixtures/"; cat=json.load(open(FX+"sleeper_players_sample.json")); pr=json.load(open(FX+"sleeper_projections_sample.json"))
bypos={}
for pid,row in pr.items():
    pos=(cat[pid].get("position") or "DEF"); pos={"DE":"DL","DT":"DL","NT":"DL"}.get(pos,pos)
    bypos.setdefault(pos,set()).update(row["stats"])
for cfg in (A,B):
    for pos in sorted(cfg.positions):
        w=cfg.scoring_for(pos)
        # only the keys that plausibly belong to the position
        if pos in bypos:
            miss=sorted(k for k,v in w.items() if v!=0 and k not in bypos[pos])
            fam={"QB":("pass_","rush_","rec","fum"),"RB":("rush_","rec","fum"),"WR":("rush_","rec","fum"),"TE":("rush_","rec","fum"),"K":("fg","xp"),"DEF":("sack","int","fum_rec","def_","safe","blk","pts_allow","yds_allow","st_"),"DL":("idp_",),"LB":("idp_",),"DB":("idp_",)}[pos]
            miss=[k for k in miss if k.startswith(fam) or k in fam]
            print(f"  {cfg.key:18s} {pos:3s} {miss}")
```

### `s1d_typo.py`

```python
from h import *
c=LG["espn_davis_drive"].model_dump()
c["scoring_by_position"]={"Rb":{"rec":0.0}}      # typo for RB
c["scoring"]["fgm_4049"]=4                        # typo'd stat key
cfg=LeagueConfig(**c)
print("loads:", cfg.key, "| RB rec weight now", cfg.scoring_for("RB")["rec"], "(league file says 0.0)")
```

### `s1e_null.py`

```python
from h import *
import json, tempfile, pathlib
from audible.adapters.sleeper import SleeperAdapter
from audible.adapters.cache import JsonCache
from audible.draft.board import build_board_from_lines
cat={"1":{"player_id":"1","full_name":"Nully WR","position":"WR","fantasy_positions":["WR"],"team":"AAA","years_exp":3},
     "2":{"player_id":"2","full_name":"Clean WR","position":"WR","fantasy_positions":["WR"],"team":"BBB","years_exp":3},
     "3":{"player_id":"3","full_name":"Nan WR","position":"WR","fantasy_positions":["WR"],"team":"CCC","years_exp":3}}
rows={"WR":[{"player_id":"1","stats":{"rec":80,"rec_yd":None,"rec_td":5}},      # null rec_yd
            {"player_id":"2","stats":{"rec":80,"rec_yd":1000,"rec_td":5}},
            {"player_id":"3","stats":{"rec":80,"rec_yd":float("nan"),"rec_td":5}}]}
class A(SleeperAdapter):
    def get_players_catalog(self, *, force=False): return cat
    def get_projections(self, season, position, week=None): return rows.get(position,[])
cfg=LG["espn_davis_drive"]
ad=A(cache=JsonCache(pathlib.Path(tempfile.mkdtemp())))
lines=ad.raw_player_lines(cfg)
b=build_board_from_lines(cfg,lines)
for e in b.entries: print(e.name,"points",e.points,"vorp",e.vorp,"rank",e.vorp_rank)
```

### `cmp_pinned.py`

```python
import json, sys
sys.path.insert(0, "/tmp/r20917")
import mycalc as m
for lg in ("sleeper_boyfun", "espn_davis_drive", "espn_green_hope"):
    cfg = m.load(f"/tmp/r20917/era/{lg}.toml")
    b = json.load(open(f"/work/scripts/fixtures/qa-board-{lg}.json"))
    es = b["entries"]
    pl = [dict(id=e["player_id"], pos=e["position"], elig=e["eligible_positions"], points=e["points"]) for e in es]
    for rounding in ("half_up", "bankers"):
        res, order, st, lv = m.vorp(pl, cfg, rounding)
        bad = [e for e in es if abs(res[e["player_id"]] - e["vorp"]) > 1e-6]
        rank_bad = sum(1 for i, e in enumerate(es) if order[i] != e["player_id"])
        print(lg, rounding, "n", len(es), "vorp mismatches", len(bad), "order mismatches", rank_bad)
        if bad[:3]: print("   e.g.", [(e["name"], e["position"], e["vorp"], round(res[e["player_id"]],4)) for e in bad[:3]])
    print("  levels (pts, rostered):", {k: (round(v[0],2), v[1]) for k, v in lv.items()})
    print("  starters:", {pos: sum(1 for p in pl if p['pos']==pos and p['id'] in st) for pos in lv})
    # pinned vorp_rank agrees with order of entries?
    print("  ranks sorted:", all(es[i]["vorp_rank"]==i+1 for i in range(len(es))))
```

### `s2_fuzz_lib.py`

```python
from h import *
import mycalc as m, random
from audible.value import compute_vorp, assign_starters, rostered_counts
POS_OFF=["QB","RB","WR","TE"]; POS_IDP=["DL","LB","DB"]
def rand_cfg(r):
    slots=[]; elig={"QB":("QB",),"RB":("RB",),"WR":("WR",),"TE":("TE",),"K":("K",),"DEF":("DEF",),
        "FLEX":("RB","WR","TE"),"SUPER_FLEX":("QB","RB","WR","TE"),"IDP_FLEX":("DL","LB","DB"),
        "DL":("DL",),"LB":("LB",),"DB":("DB",)}
    for s,mx in [("QB",2),("RB",3),("WR",3),("TE",2),("FLEX",3),("SUPER_FLEX",2),("K",1),("DEF",1),("IDP_FLEX",3),("DL",2),("LB",2),("DB",1)]:
        slots += [s]*r.randint(0,mx)
    if not slots: slots=["QB"]
    return mini(num_teams=r.randint(1,4), starting_slots=tuple(slots), slot_eligibility={k:v for k,v in elig.items() if k in slots},
                replacement_bench_slots=r.randint(0,4))
def rand_players(r, cfg):
    ps=[]; i=0
    for pos in sorted(cfg.positions):
        for _ in range(r.randint(0,14)):
            i+=1
            el={pos}
            if pos in ("DL","LB") and r.random()<.4: el|={"DL","LB"}&set(cfg.positions)
            if pos=="WR" and "DB" in cfg.positions and r.random()<.1: el|={"DB"}
            el&=set(cfg.positions)|{pos}
            ps.append(pp(f"p{r.randint(0,99):02d}_{i}", pos, r.choice([r.randint(-5,40), r.randint(0,8)*5, 0, r.random()*300]), el))
    return ps
```

### `s2d_fuzz2.py`

```python
from s2_fuzz_lib import *
from audible.value import compute_vorp, assign_starters, rostered_counts
import collections
c=collections.Counter(); first={}
for seed in range(8000):
    r=random.Random(seed); cfg=rand_cfg(r); ps=rand_players(r,cfg)
    if not ps: continue
    st=assign_starters(ps,cfg); ro=rostered_counts(ps,cfg,st)
    cnt={k:sum(1 for p in ps if p.primary_position==k and p.player_id in st) for k in cfg.positions}
    neg = any(ro[k]<cnt[k] for k in cnt)
    try:
        ent,lv=compute_vorp(ps,cfg); crash=None
    except Exception as ex:
        crash=type(ex).__name__
    d=to_dict_cfg(cfg)
    if neg:
        c[("neg_share","crash:"+str(crash))]+=1; first.setdefault(("neg_share","crash:"+str(crash)),seed); continue
    res,order,mst,mylv=m.vorp(to_my(ps),d,"bankers")
    k=("neg_share" if neg else "ok","crash:"+crash if crash else "no-crash")
    if crash is None:
        same = [e.projection.player_id for e in ent]==order and st==mst
        k += ("same-as-mine" if same else "DIFF-from-mine",)
    c[k]+=1; first.setdefault(k,seed)
for k,v in sorted(c.items()): print(v,k,"first seed",first[k])
```

### `s2c_variants.py`

```python
from h import *
import mycalc as m, json, copy
from audible.value import compute_vorp
from audible.value.replacement import assign_starters, rostered_counts
def board(lg):
    b=json.load(open(f"/work/scripts/fixtures/qa-board-{lg}.json"))
    return [PlayerProjection(player_id=e["player_id"],name=e["name"],primary_position=e["position"],
        eligible_positions=frozenset(e["eligible_positions"]),team=e["team"],points=e["points"]) for e in b["entries"]]
def variant(lg, **chg):
    c = LG[lg].model_dump()
    for k,v in chg.items(): c[k]=v
    return LeagueConfig(**c)
tests = []
for lg in ("espn_davis_drive","espn_green_hope","sleeper_boyfun"):
    base = LG[lg]
    ps = board(lg)
    tests.append((lg,"as configured",base,ps))
    tests.append((lg,"+1 team",variant(lg,num_teams=base.num_teams+1),ps))
    tests.append((lg,"-1 team",variant(lg,num_teams=base.num_teams-1),ps))
    sl=list(base.starting_slots)
    tests.append((lg,"+1 RB slot",variant(lg,starting_slots=tuple(sl+["RB"])),ps))
    tests.append((lg,"+1 FLEX slot",variant(lg,starting_slots=tuple(sl+["FLEX"])),ps))
    el={k:tuple(v) for k,v in base.slot_eligibility.items()}
    if "SUPER_FLEX" not in el:
        el["SUPER_FLEX"]=("QB","RB","WR","TE")
    tests.append((lg,"+1 SUPER_FLEX slot",variant(lg,starting_slots=tuple(sl+["SUPER_FLEX"]),slot_eligibility=el),ps))
    tests.append((lg,"bench=8/team",variant(lg,replacement_bench_slots=8),ps))
    tests.append((lg,"bench=0",variant(lg,replacement_bench_slots=0),ps))
for lg,name,cfg,ps in tests:
    try:
        ent,lv=compute_vorp(ps,cfg)
    except Exception as ex:
        print(f"{lg:18s} {name:20s} CRASH {type(ex).__name__}: {ex}"); continue
    c=to_dict_cfg(cfg)
    res,order,st,mylv=m.vorp(to_my(ps),c,"bankers")
    same=[e.projection.player_id for e in ent]==order
    desc={k:(v.rostered,round(v.points,1)) for k,v in sorted(lv.items())}
    print(f"{lg:18s} {name:20s} same-as-mine={same}  rostered/points {desc}")
```

### `s2e_idp_slots.py`

```python
from s2c_variants import board, variant, LG, compute_vorp, assign_starters, rostered_counts, to_dict_cfg
from h import *
base=LG["sleeper_boyfun"]; ps=board("sleeper_boyfun")
el={k:tuple(v) for k,v in base.slot_eligibility.items()}; el.update({"DL":("DL",),"LB":("LB",),"DB":("DB",)})
for bench in (0,8):
    cfg=variant("sleeper_boyfun", starting_slots=tuple(base.starting_slots)+("DL","LB","DB"), slot_eligibility=el, replacement_bench_slots=bench)
    st=assign_starters(ps,cfg); ro=rostered_counts(ps,cfg,st)
    cnt={k:sum(1 for p in ps if p.primary_position==k and p.player_id in st) for k in cfg.positions}
    print("bench/team",bench,"starters",dict(sorted(cnt.items())),"rostered",dict(sorted(ro.items())))
    try: compute_vorp(ps,cfg); print("  computed")
    except Exception as e: print("  CRASH",type(e).__name__,e)
```

### `s2g_scan.py`

```python
from h import *
from audible.value import assign_starters, rostered_counts
el={"QB":("QB",),"RB":("RB",),"WR":("WR",),"TE":("TE",),"FLEX":("RB","WR","TE"),"SUPER_FLEX":("QB","RB","WR","TE"),"K":("K",),"DEF":("DEF",)}
tot=0; hit=[]
for teams in (8,10,12,14):
 for rb in (1,2,3):
  for wr in (1,2,3):
   for te in (1,2):
    for sf in (0,1,2):
     for fx in (0,1,2,3):
      for bench in (3,5,6,7,8,9):
        slots=("QB",)+("RB",)*rb+("WR",)*wr+("TE",)*te+("SUPER_FLEX",)*sf+("FLEX",)*fx+("K","DEF")
        cfg=mini(num_teams=teams,starting_slots=slots,slot_eligibility={k:v for k,v in el.items() if k in slots},replacement_bench_slots=bench)
        # pool with realistic depth: 40 QB, 110 RB, 150 WR, 60 TE, 36 K, 32 DEF
        ps=[pp(f"{pos}{i:03d}",pos,300-i*(300/n)-d) for d,(pos,n) in enumerate((("QB",40),("RB",110),("WR",150),("TE",60),("K",36),("DEF",32))) for i in range(n)]
        st=assign_starters(ps,cfg); ro=rostered_counts(ps,cfg,st)
        cnt={k:sum(1 for p in ps if p.primary_position==k and p.player_id in st) for k in ro}
        tot+=1
        if any(ro[k]<cnt[k] for k in ro): hit.append((teams,rb,wr,te,sf,fx,bench,cnt,ro))
print(tot,"realistic-ish shapes;",len(hit),"with rostered < starters")
for h_ in hit[:3]: print(h_)
```

### `s2h_mono.py`

```python
from s2c_variants import board, variant, LG
from audible.value import assign_starters, rostered_counts
import io, contextlib
viol=[]
for lg in ("espn_davis_drive","espn_green_hope"):
    ps=board(lg)
    prev=None
    for bench in range(0,13):
        cfg=variant(lg,replacement_bench_slots=bench)
        ro=rostered_counts(ps,cfg,assign_starters(ps,cfg))
        if prev:
            for k in ro:
                if ro[k]<prev[k]: viol.append((lg,"bench",bench,k,prev[k],ro[k]))
        prev=ro
    prev=None
    for t in range(4,17):
        cfg=variant(lg,num_teams=t)
        ro=rostered_counts(ps,cfg,assign_starters(ps,cfg))
        if prev:
            for k in ro:
                if ro[k]<prev[k]: viol.append((lg,"teams",t,k,prev[k],ro[k]))
        prev=ro
print("non-monotone steps:",viol[:10], len(viol))
```

### `s2i_ties.py`

```python
from h import *
from audible.value import compute_vorp
cfg=mini(num_teams=1,starting_slots=("RB","RB"),slot_eligibility={"RB":("RB",)})
ps=[pp("p9","RB",100),pp("p10","RB",100),pp("p2","RB",100),pp("p1","RB",120),pp("p0","RB",80)]
ent,lv=compute_vorp(ps,cfg)
print([(e.projection.player_id,e.vorp,e.is_starter) for e in ent]); print({k:(v.points,v.rostered,v.replacement_rank) for k,v in lv.items()})
# fewer players than starters; and zero players at a position
cfg2=mini(num_teams=3,starting_slots=("QB","RB"),slot_eligibility={"QB":("QB",),"RB":("RB",)})
ps2=[pp("q1","QB",300),pp("q2","QB",250),pp("r1","RB",100)]
ent,lv=compute_vorp(ps2,cfg2); print("fewer players than starters:",[(e.projection.player_id,e.vorp,e.is_starter) for e in ent],{k:(v.points,v.rostered) for k,v in lv.items()})
# zero points / negative points player at the line
ps3=[pp("a","RB",10),pp("b","RB",0),pp("c","RB",-3),pp("d","RB",0)]
cfg3=mini(num_teams=1,starting_slots=("RB",),slot_eligibility={"RB":("RB",)})
ent,lv=compute_vorp(ps3,cfg3); print("zero/negative:",[(e.projection.player_id,e.projection.points,e.vorp) for e in ent],{k:v.points for k,v in lv.items()})
```

### `s2j_f2.py`

```python
from h import *
from audible.value import assign_starters, rostered_counts, compute_vorp
el={"QB":("QB",),"RB":("RB",),"WR":("WR",),"TE":("TE",),"FLEX":("RB","WR","TE"),"SUPER_FLEX":("QB","RB","WR","TE")}
def pool(n=12): return [pp(f"{pos}{i:02d}",pos,100-i*5-d) for d,pos in enumerate(("QB","RB","WR","TE")) for i in range(n)]
# A. smallest league shape the sweep found: 1 team, bench 2/team
cfg=mini(num_teams=1,starting_slots=("QB","RB","WR","TE","SUPER_FLEX","FLEX","FLEX"),
         slot_eligibility=el,replacement_bench_slots=2)
ps=pool(); st=assign_starters(ps,cfg); ro=rostered_counts(ps,cfg,st)
cnt={k:sum(1 for p in ps if p.primary_position==k and p.player_id in st) for k in ro}
print("A starters:",dict(sorted(cnt.items())),"rostered:",dict(sorted(ro.items())))
ent,lv=compute_vorp(ps,cfg)
te=[e for e in ent if e.projection.primary_position=="TE"]
print("  TE replacement:",lv["TE"].points,"rank",lv["TE"].replacement_rank,"| best TE:",te[0].projection.points,"vorp",te[0].vorp,"is_starter",te[0].is_starter,"| 2nd TE",te[1].projection.points,"vorp",te[1].vorp)
# B. the same shape with 4 teams and an empty TE pool entry -> the share goes negative and indexes from the end
for teams,bench in ((2,4),(3,3)):
    cfg=mini(num_teams=teams,starting_slots=("QB","RB","WR","TE","SUPER_FLEX","SUPER_FLEX","FLEX"),slot_eligibility=el,replacement_bench_slots=bench)
    ps=pool(); 
    st=assign_starters(ps,cfg); ro=rostered_counts(ps,cfg,st)
    try: compute_vorp(ps,cfg); res="computed"
    except Exception as e: res=f"{type(e).__name__}: {e}"
    print("B teams",teams,"bench",bench,"rostered",dict(sorted(ro.items())),"->",res)
# C. search the same family for the crash: a position with no player on the board (e.g. no TE row yet) and a negative share
found=None
for teams in (1,2,3,4):
  for bench in range(1,6):
    for sf in (1,2):
      for fx in (1,2,3):
        slots=("QB","RB","WR","TE")+("SUPER_FLEX",)*sf+("FLEX",)*fx
        cfg=mini(num_teams=teams,starting_slots=slots,slot_eligibility=el,replacement_bench_slots=bench)
        ps=[p for p in pool() if p.primary_position!="TE"]
        try: compute_vorp(ps,cfg)
        except IndexError as e:
            found=found or (teams,bench,sf,fx,slots)
print("C first IndexError (teams,bench,sf,flex):",found)
if found:
    teams,bench,sf,fx,slots=found
    cfg=mini(num_teams=teams,starting_slots=slots,slot_eligibility=el,replacement_bench_slots=bench)
    ps=[p for p in pool() if p.primary_position!="TE"]
    st=assign_starters(ps,cfg); print("  rostered",dict(sorted(rostered_counts(ps,cfg,st).items())))
    compute_vorp(ps,cfg)
```

### `s3_e2e.py`

```python
from h import *
import mycalc as m, tomllib, random
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
def pool(cfg, seed):
    r=random.Random(seed); lines=[]; i=0
    for pos in sorted(cfg.positions):
        for k in range(150 if pos not in("K","DEF") else 36):
            i+=1
            st={}
            for key in list(cfg.scoring_for(pos)):
                if r.random()<.35: st[key]=round(r.random()*r.choice([1,5,40,400]),2)
            if r.random()<.5: st[cfg.adp_market]=round(r.random()*300+1,3)   # unique-ish ADP
            if r.random()<.1: st[cfg.adp_market]=999.0
            if r.random()<.05: st={}                       # a player with no projected stats at all
            el={pos}
            if pos in("DL","LB") and k%3==0: el|={"DL","LB"}
            lines.append(RawPlayerLine(player_id=f"p{i:05d}",name=f"N{i}",primary_position=pos,eligible_positions=frozenset(el),team="XX",stats=st,years_exp=r.choice([0,1,4])))
    return lines
tot_bad=0
for key,cfg in LG.items():
    raw=tomllib.load(open(f"/work/leagues/{key}.toml","rb"))
    lines=pool(cfg,11)
    b=build_board_from_lines(cfg,lines)
    pl=[dict(id=l.player_id,pos=l.primary_position,elig=sorted(l.eligible_positions),points=m.points(raw,l.primary_position,l.stats)) for l in lines]
    res,order,st,lv=m.vorp(pl,to_dict_cfg(cfg),"bankers")
    # market value by my own definition: ADP rank over priced players; ours = rank among priced by my vorp order
    adp={l.player_id:l.stats.get(cfg.adp_market) for l in lines}
    priced=[p for p in order if adp[p] is not None and 0<adp[p]<999.0]
    adp_rank={p:i+1 for i,p in enumerate(sorted(priced,key=lambda p:adp[p]))}
    mkt={p:i+1 for i,p in enumerate(priced)}
    bad=[]
    for e in b.entries:
        pid=e.player_id; exp_val=(adp_rank[pid]-mkt[pid]) if pid in adp_rank else None
        if abs(e.points-[x for x in pl if x["id"]==pid][0]["points"])>1e-9 or abs(e.vorp-res[pid])>1e-9 or e.value!=exp_val or e.vorp_rank!=order.index(pid)+1:
            bad.append(pid)
    tot_bad+=len(bad)
    print(f"{key}: n={len(lines)} mismatches vs my calc: {len(bad)}  levels(rostered,pts)={ {k:(v[1],round(v[0],1)) for k,v in lv.items()} }")

print("---- detail of mismatches")
for key,cfg in LG.items():
    raw=tomllib.load(open(f"/work/leagues/{key}.toml","rb"))
    lines=pool(cfg,11); b=build_board_from_lines(cfg,lines)
    by={l.player_id:l for l in lines}
    pl=[dict(id=l.player_id,pos=l.primary_position,elig=sorted(l.eligible_positions),points=m.points(raw,l.primary_position,l.stats)) for l in lines]
    res,order,st,lv=m.vorp(pl,to_dict_cfg(cfg),"bankers")
    adp={l.player_id:l.stats.get(cfg.adp_market) for l in lines}
    priced=[p for p in order if adp[p] is not None and 0<adp[p]<999.0]
    adp_rank={p:i+1 for i,p in enumerate(sorted(priced,key=lambda p:adp[p]))}
    mkt={p:i+1 for i,p in enumerate(priced)}
    P={x["id"]:x for x in pl}
    for e in b.entries:
        pid=e.player_id; exp_val=(adp_rank[pid]-mkt[pid]) if pid in adp_rank else None
        if abs(e.points-P[pid]["points"])>1e-9 or abs(e.vorp-res[pid])>1e-9 or e.value!=exp_val or e.vorp_rank!=order.index(pid)+1:
            print(key,pid,e.position,"stats adp",by[pid].stats.get(cfg.adp_market),"code pts/vorp/rank/value",e.points,round(e.vorp,3),e.vorp_rank,e.value,"| mine",P[pid]["points"],round(res[pid],3),order.index(pid)+1,exp_val,"adp_rank code/mine",e.adp_rank,adp_rank.get(pid))
```

### `s3b_status.py`

```python
from h import *
import json, tempfile, pathlib
from audible.adapters.sleeper import SleeperAdapter
from audible.adapters.cache import JsonCache
from audible.draft.board import build_board_from_lines
FX="/work/tests/fixtures/"
cat=json.load(open(FX+"sleeper_players_sample.json")); pr=json.load(open(FX+"sleeper_projections_sample.json"))
cat=json.loads(json.dumps(cat))
cat["4034"].update(status="Retired", active=False, team=None, injury_status=None)         # McCaffrey: retired
cat["9509"].update(status="Active", injury_status="Suspension")                           # Bijan: suspended
cat["9221"].update(status="Inactive", injury_status="Out")                                # Gibbs: out
class A(SleeperAdapter):
    def get_players_catalog(self, *, force=False): return cat
    def get_projections(self, season, position, week=None): return [r for r in pr.values() if r.get("queried_pos")==position]
cfg=LG["espn_davis_drive"]
ad=A(cache=JsonCache(pathlib.Path(tempfile.mkdtemp())))
b=build_board_from_lines(cfg, ad.raw_player_lines(cfg))
for e in b.entries:
    if e.player_id in ("4034","9509","9221","7564"): print(e.name, "team",e.team,"points",e.points,"vorp",round(e.vorp,1),"rank",e.vorp_rank,"flags",e.flags)
```

### `s4_blend.py`

```python
from h import *
from audible.providers import BlendProvider, ConsensusProvider
from audible.value import scarcity_values
import math, mycalc as m
cfg=mini()
class P:
    def __init__(s,name,rows): s.name=name; s.rows=rows
    def projections(s,config): return s.rows
def pr(pid,pos,pts): return pp(pid,pos,pts)
def blend(ws): return {p.player_id:p.points for p in BlendProvider(ws).projections(cfg)}
a=P("c",[pr("x","RB",200),pr("y","RB",100),pr("k1","K",120)])
b=P("o",[pr("x","RB",300),pr("z","WR",50)])
print("2 sources 0.7/0.3  :",blend([(a,.7),(b,.3)]), " hand: x=0.7*200+0.3*300=230, y=100 (only a), z=50 (only b), k1=120")
print("opp missing for all (empty)  :",blend([(a,.7),(P("o",[]),.3)]))
print("both empty :",blend([(P("a",[]),.5),(P("b",[]),.5)]))
print("wild disagreement x 200 vs 20000 :",blend([(a,.5),(P("o",[pr("x","RB",20000)]),.5)]))
print("zero-weight first provider:",blend([(a,0),(b,1)]), "<- y,k1 vanish; identity from b")
print("weights not normalised 2/6 :",blend([(a,2),(b,6)]), " hand x=(2*200+6*300)/8=275")
for bad in ([(a,-1)],[(a,0)],[]):
    try: BlendProvider(bad)
    except Exception as e: print("rejects",bad and bad[0][1],type(e).__name__)
try:
    r=blend([(a,float('nan'))]); print("NaN weight accepted ->",r)
except Exception as e: print("nan weight:",type(e).__name__,e)
nanp=P("o",[pr("x","RB",float('nan'))]); print("NaN points from one source ->",blend([(a,.5),(nanp,.5)]))
# scarcity vs hand
ps=[pp(f"r{i}","RB",100-i*3) for i in range(8)]+[pp("w0","WR",90)]
cfg2=mini(num_teams=3)
sv=scarcity_values(ps,cfg2)
print("VONA window=3:", {k:round(v,1) for k,v in sv.items()}, " hand: r0=100-91=9? (r3=91) ->",100-91, " r6 (i+3>n-1=7 -> r7=79) =", 82-79, " r7=0, w0=0")
```

### `s6_season.py`

```python
from h import *
from audible.idp import PlayerIdp, idp_projection, STICKINESS_WEIGHTS, PROJECTED_STATS, EXPECTED_GAMES
cfg=LG["sleeper_boyfun"]
def P(pid,gp,solo,sack=0.0,pos="LB"): return PlayerIdp(pid,pos,gp,0.0,{"idp_tkl_solo":solo,"idp_sack":sack})
prior={"full":P("full",17,85,4),"half":P("half",9,45,2),"six":P("six",6,30,1),"five":P("five",5,25,1),"zero":P("zero",0,0,0),"eighteen":P("eighteen",18,90,4)}
out=idp_projection(prior,cfg)
print("projected pts:",{k:round(v,2) for k,v in out.items()})
# my own calc
w=STICKINESS_WEIGHTS["LB"]; sc=cfg.scoring
elig=[p for p in prior.values() if p.gp>=6]
mean={s:sum(p.stats.get(s,0)/p.gp for p in elig)/len(elig) for s in PROJECTED_STATS}
def mine(p):
    tot=0
    for s in PROJECTED_STATS:
        rate=p.stats.get(s,0)/p.gp; ww=w.get(s,.1)
        tot+=sc.get(s,0)*(ww*rate+(1-ww)*mean[s])*17
    return tot
print("mine        :",{k:round(mine(p),2) for k,p in prior.items() if p.gp>=6})
print("EXPECTED_GAMES",EXPECTED_GAMES,"| season weeks in ordering.py: 18 (bye included) vs 17 games")
```

### `s6b_bye.py`

```python
from h import *
from audible.draft.ordering import marginal_start_factor, WEEKLY_ABSENCE_RATE, UNSTARTABLE_FACTOR
import subprocess
A=LG["sleeper_boyfun"]; B=LG["espn_davis_drive"]
def f(cfg,pos,held): return marginal_start_factor(pos,config=cfg,unfilled=[],held_counts={pos:held})
q=WEEKLY_ABSENCE_RATE
print("A QB held 1 (slots 2):",f(A,"QB",1),"| held 2:",round(f(A,"QB",2),4),"hand",round((1-(1-q)**2)/(1+(2-1)),4),"| held 3:",round(f(A,"QB",3),4),"hand",round((1-(1-q)**2)/(1+(3-1)),4))
print("B RB held 2:",f(B,"RB",2),"| held 3 (slots 3, dedicated 2):",round(f(B,"RB",3),4),"hand",round((1-(1-q)**3)/(1+(3-2)),4))
print("B K held 1:",f(B,"K",1),"expected",UNSTARTABLE_FACTOR,"| B QB held 1:",f(B,"QB",1))
print(subprocess.run("grep -rn -i 'bye' /work/src/audible/value /work/src/audible/scoring /work/src/audible/providers | grep -v '^.*:.*#' | head -5; echo '(grep exit shown above: any hit is listed)'",shell=True,capture_output=True,text=True).stdout)
```

### `s6c_annual.py`

```python
from h import *
from audible.draft.board import _project_line
from audible.draft.opportunity import OpportunityXfp
cfg=LG["espn_davis_drive"]
line=RawPlayerLine(player_id="w1",name="W One",primary_position="WR",eligible_positions=frozenset({"WR"}),team="XX",
    stats={"rec":80.0,"rec_yd":1000.0,"rec_td":6.0,cfg.adp_market:40.0},years_exp=4)
# one player's expected components over a whole season's worth of usage, spread over g games: same per-game rate 
per_game={"rec":5.0,"rec_yd":62.0,"rec_td":0.35}
for g in (17,9,1):
    comps={k:v*g for k,v in per_game.items()}
    o=OpportunityXfp("g1",g,comps)
    pr=_project_line(line,cfg,gsis="g1",opp={"g1":o},traj={},vacated={},teams={},dc_by_gsis={},dc_by_name={})
    print(f"games={g:2d}: consensus {pr.consensus:.1f}  overlay (annualised to 17) {pr.modeled:.1f}  flags {pr.flags}  points on board {pr.points:.1f}")
```

### `s7_det.py`

```python
import sys, json, hashlib, random, dataclasses
sys.path.insert(0,"/tmp/r20917"); sys.path.insert(0,"/work/src")
from audible.config.loader import load_all_leagues
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
LG=load_all_leagues()
def pool(cfg, seed=7):
    r=random.Random(seed); lines=[]; i=0
    poss=sorted(cfg.positions)
    for pos in poss:
        for k in range(120 if pos not in ("K","DEF") else 40):
            i+=1
            st={"pass_yd":r.randint(0,40)*100.0 if pos=="QB" else 0.0,"pass_td":r.randint(0,35),"rush_yd":r.randint(0,12)*100.0,
                "rec":float(r.randint(0,10)*10),"rec_yd":r.randint(0,13)*100.0,"rec_td":r.randint(0,10),
                "fgm_40_49":float(r.randint(0,10)),"xpm":float(r.randint(20,45)),"sack":float(r.randint(10,50)),
                "idp_tkl_solo":float(r.randint(0,10)*10),"idp_sack":float(r.randint(0,12)),
                # ADP with deliberate ties
                cfg.adp_market: float(r.choice([999.0]+[x*0.5 for x in range(2,200)]))}
            el={pos}
            if pos in("DL","LB") and k%4==0: el|={"DL","LB"}
            lines.append(RawPlayerLine(player_id=f"{r.randint(1,99999)}_{i}" if k%7 else f"{i}",name=f"N{i}",primary_position=pos,
                eligible_positions=frozenset(el),team="XX",stats=st,years_exp=r.choice([0,1,5])))
    r.shuffle(lines)
    return lines
out={}
for key,cfg in LG.items():
    b=build_board_from_lines(cfg,pool(cfg))
    blob=json.dumps([[ (sorted(v) if isinstance(v,frozenset) else list(v) if isinstance(v,tuple) else v) for v in dataclasses.astuple(e)] for e in b.entries],sort_keys=True)
    out[key]=hashlib.sha256(blob.encode()).hexdigest()[:16]
print(json.dumps(out))
```

### `s7b_order.py`

```python
import sys, random
sys.path.insert(0,"/tmp/r20917"); sys.path.insert(0,"/work/src")
from audible.config.loader import load_all_leagues
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
cfg = load_all_leagues()["espn_davis_drive"]
def L(pid, pos, rec_yd, adp):
    return RawPlayerLine(player_id=pid, name=pid, primary_position=pos, eligible_positions=frozenset({pos}),
                         team="XX", stats={"rec_yd": rec_yd, "rec": 50.0, cfg.adp_market: adp}, years_exp=3)
# two receivers the market prices identically (ADP 30.0), different projections
lines = [L("w_a","WR",1200.0,30.0), L("w_b","WR",1100.0,30.0), L("w_c","WR",1000.0,12.0), L("w_d","WR",900.0,45.0)]
for order in (lines, lines[::-1]):
    b = build_board_from_lines(cfg, list(order))
    print([ (e.player_id, e.adp, e.adp_rank, e.value) for e in sorted(b.entries, key=lambda e: e.player_id)])
```

## Appendix C. Outputs, as printed

### `s1_points`

```
single-stat cases 3672 mismatches []
```

### `s1b_fixture`

```
== espn_danger_zone: lines 15 board 15
  HOU                    DEF elig=['DEF'] code= 109.000 mine= 109.000
  LAR                    DEF elig=['DEF'] code= 111.000 mine= 111.000
  Brandon Aubrey         K   elig=['K'] code= 118.000 mine= 118.000
  Ka'imi Fairbairn       K   elig=['K'] code= 114.000 mine= 114.000
  Drake Maye             QB  elig=['QB'] code= 309.760 mine= 309.760
  Lamar Jackson          QB  elig=['QB'] code= 312.000 mine= 312.000
  Josh Allen             QB  elig=['QB'] code= 351.500 mine= 351.500
  Christian McCaffrey    RB  elig=['RB'] code= 291.000 mine= 291.000
  Jahmyr Gibbs           RB  elig=['RB'] code= 307.900 mine= 307.900
  Bijan Robinson         RB  elig=['RB'] code= 324.900 mine= 324.900
  Brock Bowers           TE  elig=['TE'] code= 234.500 mine= 234.500
  Trey McBride           TE  elig=['TE'] code= 240.900 mine= 240.900
  Ja'Marr Chase          WR  elig=['WR'] code= 305.100 mine= 305.100
  Jaxon Smith-Njigba     WR  elig=['WR'] code= 284.600 mine= 284.600
  Puka Nacua             WR  elig=['WR'] code= 312.500 mine= 312.500
  players in pool not on board for espn_danger_zone : ['10898', '11710', '12530', '3973', '4070', '5226', '8280', '8289', '8359']
== espn_davis_drive: lines 15 board 15
  HOU                    DEF elig=['DEF'] code= 109.000 mine= 109.000
  LAR                    DEF elig=['DEF'] code= 111.000 mine= 111.000
  Brandon Aubrey         K   elig=['K'] code= 118.000 mine= 118.000
  Ka'imi Fairbairn       K   elig=['K'] code= 114.000 mine= 114.000
  Drake Maye             QB  elig=['QB'] code= 309.760 mine= 309.760
  Lamar Jackson          QB  elig=['QB'] code= 312.000 mine= 312.000
  Josh Allen             QB  elig=['QB'] code= 351.500 mine= 351.500
  Christian McCaffrey    RB  elig=['RB'] code= 221.000 mine= 221.000
  Jahmyr Gibbs           RB  elig=['RB'] code= 247.900 mine= 247.900
  Bijan Robinson         RB  elig=['RB'] code= 260.900 mine= 260.900
  Brock Bowers           TE  elig=['TE'] code= 188.000 mine= 188.000
  Trey McBride           TE  elig=['TE'] code= 191.400 mine= 191.400
  Ja'Marr Chase          WR  elig=['WR'] code= 250.600 mine= 250.600
  Jaxon Smith-Njigba     WR  elig=['WR'] code= 235.100 mine= 235.100
  Puka Nacua             WR  elig=['WR'] code= 259.000 mine= 259.000
  players in pool not on board for espn_davis_drive : ['10898', '11710', '12530', '3973', '4070', '5226', '8280', '8289', '8359']
== espn_green_hope: lines 15 board 15
  HOU                    DEF elig=['DEF'] code= 109.000 mine= 109.000
  LAR                    DEF elig=['DEF'] code= 111.000 mine= 111.000
  Brandon Aubrey         K   elig=['K'] code= 118.000 mine= 118.000
  Ka'imi Fairbairn       K   elig=['K'] code= 114.000 mine= 114.000
  Drake Maye             QB  elig=['QB'] code= 367.760 mine= 367.760
  Lamar Jackson          QB  elig=['QB'] code= 366.000 mine= 366.000
  Josh Allen             QB  elig=['QB'] code= 405.500 mine= 405.500
  Christian McCaffrey    RB  elig=['RB'] code= 221.000 mine= 221.000
  Jahmyr Gibbs           RB  elig=['RB'] code= 247.900 mine= 247.900
  Bijan Robinson         RB  elig=['RB'] code= 260.900 mine= 260.900
  Brock Bowers           TE  elig=['TE'] code= 141.500 mine= 141.500
  Trey McBride           TE  elig=['TE'] code= 141.900 mine= 141.900
  Ja'Marr Chase          WR  elig=['WR'] code= 196.100 mine= 196.100
  Jaxon Smith-Njigba     WR  elig=['WR'] code= 185.600 mine= 185.600
  Puka Nacua             WR  elig=['WR'] code= 205.500 mine= 205.500
  players in pool not on board for espn_green_hope : ['10898', '11710', '12530', '3973', '4070', '5226', '8280', '8289', '8359']
== sleeper_boyfun: lines 24 board 24
  Calen Bullock          DB  elig=['DB'] code=  79.500 mine=  79.500
  Travis Hunter          WR  elig=['DB', 'WR'] code= 116.350 mine= 116.350
  Marcus Jones           DB  elig=['DB'] code=  68.500 mine=  68.500
  HOU                    DEF elig=['DEF'] code= 119.000 mine= 119.000
  LAR                    DEF elig=['DEF'] code= 121.000 mine= 121.000
  Myles Garrett          DL  elig=['DL'] code=  96.500 mine=  96.500
  Poona Ford             DL  elig=['DL'] code=  71.000 mine=  71.000
  Aidan Hutchinson       DL  elig=['DL'] code= 101.500 mine= 101.500
  Brandon Aubrey         K   elig=['K'] code= 119.600 mine= 119.600
  Ka'imi Fairbairn       K   elig=['K'] code= 118.500 mine= 118.500
  Tuli Tuipulotu         DL  elig=['DL', 'LB'] code=  84.500 mine=  84.500
  T.J. Watt              LB  elig=['DL', 'LB'] code=  79.500 mine=  79.500
  Nik Bonitto            LB  elig=['DL', 'LB'] code=  84.500 mine=  84.500
  Drake Maye             QB  elig=['QB'] code= 312.760 mine= 312.760
  Lamar Jackson          QB  elig=['QB'] code= 316.000 mine= 316.000
  Josh Allen             QB  elig=['QB'] code= 354.500 mine= 354.500
  Christian McCaffrey    RB  elig=['RB'] code= 268.500 mine= 268.500
  Jahmyr Gibbs           RB  elig=['RB'] code= 287.900 mine= 287.900
  Bijan Robinson         RB  elig=['RB'] code= 304.500 mine= 304.500
  Brock Bowers           TE  elig=['TE'] code= 202.950 mine= 202.950
  Trey McBride           TE  elig=['TE'] code= 207.250 mine= 207.250
  Ja'Marr Chase          WR  elig=['WR'] code= 267.950 mine= 267.950
  Jaxon Smith-Njigba     WR  elig=['WR'] code= 250.950 mine= 250.950
  Puka Nacua             WR  elig=['WR'] code= 276.050 mine= 276.050
  players in pool not on board for sleeper_boyfun : []
```

### `s1c_hand`

```
ok  sleeper_boyfun   QB  QB: code 302.0000 hand 302
ok  sleeper_boyfun   RB  RB bonuses by yards: code 276.0000 hand 276
ok  sleeper_boyfun   K   K distance: code 120.5000 hand 120.5
ok  sleeper_boyfun   DEF DEF: code 119.0000 hand 119
ok  sleeper_boyfun   LB  LB: code 172.5000 hand 172.5
ok  sleeper_boyfun   QB  negative total (QB, 20 int): code -41.0000 hand -41
ok  sleeper_boyfun   RB  fum + fum_lost both carried: code -5.0000 hand -5
ok  espn_davis_drive RB  RB no PPR: code 202.0000 hand 202
ok  espn_davis_drive WR  WR half PPR: code 232.0000 hand 232
ok  espn_davis_drive TE  TE half PPR: code 156.0000 hand 156
ok  espn_davis_drive QB  QB (continuous yds): code 278.0000 hand 278
ok  espn_davis_drive K   K tiers: code 136.0000 hand 136
ok  espn_davis_drive DEF DEF: code 121.0000 hand 121
ok  espn_green_hope  RB  RB zero PPR: code 206.0000 hand 206
ok  espn_danger_zone WR  WR full PPR: code 284.0000 hand 284
ok  espn_danger_zone RB  RB full PPR: code 266.0000 hand 266
scored keys absent from every fixture feed row of that position:
  sleeper_boyfun     DB  ['idp_blk_kick', 'idp_def_td', 'idp_fum_ret_yd', 'idp_int_ret_yd', 'idp_pass_def', 'idp_sack_yd', 'idp_safe', 'idp_tkl_loss']
  sleeper_boyfun     DEF ['def_st_ff', 'def_st_fum_rec', 'def_st_td', 'def_td', 'fum_rec_td', 'pts_allow_14_20', 'pts_allow_1_6', 'pts_allow_28_34', 'pts_allow_35p', 'pts_allow_7_13', 'safe', 'st_ff', 'st_fum_rec', 'st_td', 'yds_allow_500_549', 'yds_allow_550p']
  sleeper_boyfun     DL  ['idp_def_td', 'idp_fum_ret_yd', 'idp_int_ret_yd', 'idp_pass_def', 'idp_sack_yd', 'idp_tkl_loss']
  sleeper_boyfun     K   ['fgmiss_0_19', 'fgmiss_20_29', 'fgmiss_30_39']
  sleeper_boyfun     LB  ['idp_blk_kick', 'idp_def_td', 'idp_fum_ret_yd', 'idp_int_ret_yd', 'idp_pass_def', 'idp_sack_yd', 'idp_safe', 'idp_tkl_loss']
  sleeper_boyfun     QB  ['fum', 'fum_rec', 'fum_rec_td', 'rec', 'rec_2pt', 'rec_30_39', 'rec_40p', 'rec_td', 'rec_yd', 'rush_40p']
  sleeper_boyfun     RB  ['fum', 'fum_rec', 'fum_rec_td', 'rec_2pt', 'rush_40p']
  sleeper_boyfun     TE  ['fum', 'fum_rec', 'fum_rec_td', 'rush_2pt', 'rush_40p', 'rush_td']
  sleeper_boyfun     WR  ['fum', 'fum_rec', 'fum_rec_td', 'rush_2pt', 'rush_40p', 'rush_td']
  espn_davis_drive   DEF ['def_td', 'fum_rec_td', 'pts_allow_14_20', 'pts_allow_1_6', 'pts_allow_28_34', 'pts_allow_35p', 'pts_allow_7_13', 'safe']
  espn_davis_drive   K   ['fgm_0_19', 'fgm_20_29', 'fgm_30_39', 'fgmiss']
  espn_davis_drive   QB  ['fum_rec', 'fum_rec_td', 'rec', 'rec_2pt', 'rec_td', 'rec_yd']
  espn_davis_drive   RB  ['fum_rec', 'fum_rec_td', 'rec_2pt']
  espn_davis_drive   TE  ['fum_rec', 'fum_rec_td', 'rush_2pt', 'rush_td']
  espn_davis_drive   WR  ['fum_rec', 'fum_rec_td', 'rush_2pt', 'rush_td']
```

### `s1d_typo`

```
loads: espn_davis_drive | RB rec weight now 0.5 (league file says 0.0)
```

### `s1e_null`

```
Clean WR points 170.0 vorp 170.0 rank 1
Nully WR points 70.0 vorp 70.0 rank 2
Nan WR points nan vorp nan rank 3
```

### `cmp_pinned`

```
sleeper_boyfun half_up n 7626 vorp mismatches 0 order mismatches 0
sleeper_boyfun bankers n 7626 vorp mismatches 0 order mismatches 0
  levels (pts, rostered): {'DB': (218.0, 0), 'DL': (189.0, 0), 'K': (107.7, 10), 'LB': (214.0, 10), 'QB': (261.94, 20), 'RB': (159.75, 27), 'TE': (141.5, 10), 'WR': (159.0, 33)}
  starters: {'DB': 0, 'DL': 0, 'K': 10, 'LB': 10, 'QB': 20, 'RB': 27, 'TE': 10, 'WR': 33}
  ranks sorted: True
espn_davis_drive half_up n 3302 vorp mismatches 0 order mismatches 0
espn_davis_drive bankers n 3302 vorp mismatches 0 order mismatches 0
  levels (pts, rostered): {'DEF': (97.0, 8), 'K': (108.0, 8), 'QB': (290.2, 8), 'RB': (120.3, 35), 'TE': (118.9, 17), 'WR': (127.4, 52)}
  starters: {'DEF': 8, 'K': 8, 'QB': 8, 'RB': 16, 'TE': 8, 'WR': 24}
  ranks sorted: True
espn_green_hope half_up n 3304 vorp mismatches 0 order mismatches 0
espn_green_hope bankers n 3304 vorp mismatches 0 order mismatches 0
  levels (pts, rostered): {'DEF': (97.0, 8), 'K': (108.0, 8), 'QB': (343.42, 8), 'RB': (57.9, 50), 'TE': (86.9, 17), 'WR': (112.0, 37)}
  starters: {'DEF': 8, 'K': 8, 'QB': 8, 'RB': 23, 'TE': 8, 'WR': 17}
  ranks sorted: True
```

### `s2d_fuzz2`

```
342 ('neg_share', 'crash:IndexError') first seed 7
359 ('neg_share', 'crash:None') first seed 3
7299 ('ok', 'no-crash', 'same-as-mine') first seed 0
```

### `s2c_variants`

```
espn_davis_drive   as configured        same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (35, 120.3), 'TE': (17, 118.9), 'WR': (52, 127.4)}
espn_davis_drive   +1 team              same-as-mine=True  rostered/points {'DEF': (9, 96.0), 'K': (9, 108.0), 'QB': (9, 289.3), 'RB': (39, 105.3), 'TE': (19, 113.6), 'WR': (59, 105.4)}
espn_davis_drive   -1 team              same-as-mine=True  rostered/points {'DEF': (7, 97.0), 'K': (7, 108.0), 'QB': (7, 290.9), 'RB': (30, 132.1), 'TE': (16, 122.0), 'WR': (45, 135.9)}
espn_davis_drive   +1 RB slot           same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (48, 61.4), 'TE': (16, 122.0), 'WR': (48, 134.9)}
espn_davis_drive   +1 FLEX slot         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (40, 103.1), 'TE': (16, 122.0), 'WR': (56, 107.6)}
espn_davis_drive   +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (30, 129.9), 'RB': (30, 132.1), 'TE': (15, 124.5), 'WR': (45, 135.9)}
espn_davis_drive   bench=8/team         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (37, 108.9), 'TE': (19, 113.6), 'WR': (56, 107.6)}
espn_davis_drive   bench=0              same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (16, 171.0), 'TE': (8, 138.3), 'WR': (24, 176.2)}
espn_green_hope    as configured        same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (50, 57.9), 'TE': (17, 86.9), 'WR': (37, 112.0)}
espn_green_hope    +1 team              same-as-mine=True  rostered/points {'DEF': (9, 96.0), 'K': (9, 108.0), 'QB': (9, 341.7), 'RB': (50, 57.9), 'TE': (19, 84.9), 'WR': (48, 101.9)}
espn_green_hope    -1 team              same-as-mine=True  rostered/points {'DEF': (7, 97.0), 'K': (7, 108.0), 'QB': (7, 344.5), 'RB': (45, 78.9), 'TE': (16, 89.0), 'WR': (30, 127.6)}
espn_green_hope    +1 RB slot           same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (48, 65.7), 'TE': (16, 89.0), 'WR': (48, 101.9)}
espn_green_hope    +1 FLEX slot         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (48, 65.7), 'TE': (16, 89.0), 'WR': (48, 101.9)}
espn_green_hope    +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (30, 161.2), 'RB': (43, 81.5), 'TE': (15, 89.8), 'WR': (32, 123.9)}
espn_green_hope    bench=8/team         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (54, 56.1), 'TE': (18, 85.8), 'WR': (40, 107.0)}
espn_green_hope    bench=0              same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (23, 142.8), 'TE': (8, 105.6), 'WR': (17, 147.0)}
sleeper_boyfun     as configured        same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (27, 159.8), 'TE': (10, 141.5), 'WR': (33, 159.0)}
sleeper_boyfun     +1 team              same-as-mine=True  rostered/points {'DB': (1, 214.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (11, 107.7), 'LB': (10, 214.0), 'QB': (22, 238.8), 'RB': (29, 151.1), 'TE': (11, 140.5), 'WR': (37, 150.7)}
sleeper_boyfun     -1 team              same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (9, 108.7), 'LB': (9, 219.0), 'QB': (18, 265.9), 'RB': (23, 164.6), 'TE': (9, 146.9), 'WR': (31, 164.5)}
sleeper_boyfun     +1 RB slot           same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (30, 148.8), 'TE': (10, 141.5), 'WR': (40, 147.8)}
sleeper_boyfun     +1 FLEX slot         same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (30, 148.8), 'TE': (10, 141.5), 'WR': (40, 147.8)}
sleeper_boyfun     +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (29, 156.0), 'RB': (28, 151.3), 'TE': (10, 141.5), 'WR': (33, 159.0)}
sleeper_boyfun     bench=8/team         same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (38, 26.7), 'RB': (51, 64.4), 'TE': (19, 122.2), 'WR': (62, 110.9)}
sleeper_boyfun     bench=0              same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (27, 159.8), 'TE': (10, 141.5), 'WR': (33, 159.0)}
```

### `s2e_idp_slots`

```
espn_davis_drive   as configured        same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (35, 120.3), 'TE': (17, 118.9), 'WR': (52, 127.4)}
espn_davis_drive   +1 team              same-as-mine=True  rostered/points {'DEF': (9, 96.0), 'K': (9, 108.0), 'QB': (9, 289.3), 'RB': (39, 105.3), 'TE': (19, 113.6), 'WR': (59, 105.4)}
espn_davis_drive   -1 team              same-as-mine=True  rostered/points {'DEF': (7, 97.0), 'K': (7, 108.0), 'QB': (7, 290.9), 'RB': (30, 132.1), 'TE': (16, 122.0), 'WR': (45, 135.9)}
espn_davis_drive   +1 RB slot           same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (48, 61.4), 'TE': (16, 122.0), 'WR': (48, 134.9)}
espn_davis_drive   +1 FLEX slot         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (40, 103.1), 'TE': (16, 122.0), 'WR': (56, 107.6)}
espn_davis_drive   +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (30, 129.9), 'RB': (30, 132.1), 'TE': (15, 124.5), 'WR': (45, 135.9)}
espn_davis_drive   bench=8/team         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (37, 108.9), 'TE': (19, 113.6), 'WR': (56, 107.6)}
espn_davis_drive   bench=0              same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (16, 171.0), 'TE': (8, 138.3), 'WR': (24, 176.2)}
espn_green_hope    as configured        same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (50, 57.9), 'TE': (17, 86.9), 'WR': (37, 112.0)}
espn_green_hope    +1 team              same-as-mine=True  rostered/points {'DEF': (9, 96.0), 'K': (9, 108.0), 'QB': (9, 341.7), 'RB': (50, 57.9), 'TE': (19, 84.9), 'WR': (48, 101.9)}
espn_green_hope    -1 team              same-as-mine=True  rostered/points {'DEF': (7, 97.0), 'K': (7, 108.0), 'QB': (7, 344.5), 'RB': (45, 78.9), 'TE': (16, 89.0), 'WR': (30, 127.6)}
espn_green_hope    +1 RB slot           same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (48, 65.7), 'TE': (16, 89.0), 'WR': (48, 101.9)}
espn_green_hope    +1 FLEX slot         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (48, 65.7), 'TE': (16, 89.0), 'WR': (48, 101.9)}
espn_green_hope    +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (30, 161.2), 'RB': (43, 81.5), 'TE': (15, 89.8), 'WR': (32, 123.9)}
espn_green_hope    bench=8/team         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (54, 56.1), 'TE': (18, 85.8), 'WR': (40, 107.0)}
espn_green_hope    bench=0              same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (23, 142.8), 'TE': (8, 105.6), 'WR': (17, 147.0)}
sleeper_boyfun     as configured        same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (27, 159.8), 'TE': (10, 141.5), 'WR': (33, 159.0)}
sleeper_boyfun     +1 team              same-as-mine=True  rostered/points {'DB': (1, 214.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (11, 107.7), 'LB': (10, 214.0), 'QB': (22, 238.8), 'RB': (29, 151.1), 'TE': (11, 140.5), 'WR': (37, 150.7)}
sleeper_boyfun     -1 team              same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (9, 108.7), 'LB': (9, 219.0), 'QB': (18, 265.9), 'RB': (23, 164.6), 'TE': (9, 146.9), 'WR': (31, 164.5)}
sleeper_boyfun     +1 RB slot           same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (30, 148.8), 'TE': (10, 141.5), 'WR': (40, 147.8)}
sleeper_boyfun     +1 FLEX slot         same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (30, 148.8), 'TE': (10, 141.5), 'WR': (40, 147.8)}
sleeper_boyfun     +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (29, 156.0), 'RB': (28, 151.3), 'TE': (10, 141.5), 'WR': (33, 159.0)}
sleeper_boyfun     bench=8/team         same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (38, 26.7), 'RB': (51, 64.4), 'TE': (19, 122.2), 'WR': (62, 110.9)}
sleeper_boyfun     bench=0              same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (27, 159.8), 'TE': (10, 141.5), 'WR': (33, 159.0)}
bench/team 0 starters {'DB': 10, 'DEF': 0, 'DL': 7, 'K': 10, 'LB': 23, 'QB': 20, 'RB': 27, 'TE': 10, 'WR': 33} rostered {'DB': 10, 'DEF': 0, 'DL': 7, 'K': 10, 'LB': 23, 'QB': 20, 'RB': 27, 'TE': 10, 'WR': 33}
  computed
bench/team 8 starters {'DB': 10, 'DEF': 0, 'DL': 7, 'K': 10, 'LB': 23, 'QB': 20, 'RB': 27, 'TE': 10, 'WR': 33} rostered {'DB': 16, 'DEF': 0, 'DL': 12, 'K': 10, 'LB': 37, 'QB': 32, 'RB': 44, 'TE': 16, 'WR': 53}
  computed
```

### `s2g_scan`

```
5184 realistic-ish shapes; 0 with rostered < starters
```

### `s2h_mono`

```
espn_davis_drive   as configured        same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (35, 120.3), 'TE': (17, 118.9), 'WR': (52, 127.4)}
espn_davis_drive   +1 team              same-as-mine=True  rostered/points {'DEF': (9, 96.0), 'K': (9, 108.0), 'QB': (9, 289.3), 'RB': (39, 105.3), 'TE': (19, 113.6), 'WR': (59, 105.4)}
espn_davis_drive   -1 team              same-as-mine=True  rostered/points {'DEF': (7, 97.0), 'K': (7, 108.0), 'QB': (7, 290.9), 'RB': (30, 132.1), 'TE': (16, 122.0), 'WR': (45, 135.9)}
espn_davis_drive   +1 RB slot           same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (48, 61.4), 'TE': (16, 122.0), 'WR': (48, 134.9)}
espn_davis_drive   +1 FLEX slot         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (40, 103.1), 'TE': (16, 122.0), 'WR': (56, 107.6)}
espn_davis_drive   +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (30, 129.9), 'RB': (30, 132.1), 'TE': (15, 124.5), 'WR': (45, 135.9)}
espn_davis_drive   bench=8/team         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (37, 108.9), 'TE': (19, 113.6), 'WR': (56, 107.6)}
espn_davis_drive   bench=0              same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 290.2), 'RB': (16, 171.0), 'TE': (8, 138.3), 'WR': (24, 176.2)}
espn_green_hope    as configured        same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (50, 57.9), 'TE': (17, 86.9), 'WR': (37, 112.0)}
espn_green_hope    +1 team              same-as-mine=True  rostered/points {'DEF': (9, 96.0), 'K': (9, 108.0), 'QB': (9, 341.7), 'RB': (50, 57.9), 'TE': (19, 84.9), 'WR': (48, 101.9)}
espn_green_hope    -1 team              same-as-mine=True  rostered/points {'DEF': (7, 97.0), 'K': (7, 108.0), 'QB': (7, 344.5), 'RB': (45, 78.9), 'TE': (16, 89.0), 'WR': (30, 127.6)}
espn_green_hope    +1 RB slot           same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (48, 65.7), 'TE': (16, 89.0), 'WR': (48, 101.9)}
espn_green_hope    +1 FLEX slot         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (48, 65.7), 'TE': (16, 89.0), 'WR': (48, 101.9)}
espn_green_hope    +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (30, 161.2), 'RB': (43, 81.5), 'TE': (15, 89.8), 'WR': (32, 123.9)}
espn_green_hope    bench=8/team         same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (54, 56.1), 'TE': (18, 85.8), 'WR': (40, 107.0)}
espn_green_hope    bench=0              same-as-mine=True  rostered/points {'DEF': (8, 97.0), 'K': (8, 108.0), 'QB': (8, 343.4), 'RB': (23, 142.8), 'TE': (8, 105.6), 'WR': (17, 147.0)}
sleeper_boyfun     as configured        same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (27, 159.8), 'TE': (10, 141.5), 'WR': (33, 159.0)}
sleeper_boyfun     +1 team              same-as-mine=True  rostered/points {'DB': (1, 214.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (11, 107.7), 'LB': (10, 214.0), 'QB': (22, 238.8), 'RB': (29, 151.1), 'TE': (11, 140.5), 'WR': (37, 150.7)}
sleeper_boyfun     -1 team              same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (9, 108.7), 'LB': (9, 219.0), 'QB': (18, 265.9), 'RB': (23, 164.6), 'TE': (9, 146.9), 'WR': (31, 164.5)}
sleeper_boyfun     +1 RB slot           same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (30, 148.8), 'TE': (10, 141.5), 'WR': (40, 147.8)}
sleeper_boyfun     +1 FLEX slot         same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (30, 148.8), 'TE': (10, 141.5), 'WR': (40, 147.8)}
sleeper_boyfun     +1 SUPER_FLEX slot   same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (29, 156.0), 'RB': (28, 151.3), 'TE': (10, 141.5), 'WR': (33, 159.0)}
sleeper_boyfun     bench=8/team         same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (38, 26.7), 'RB': (51, 64.4), 'TE': (19, 122.2), 'WR': (62, 110.9)}
sleeper_boyfun     bench=0              same-as-mine=True  rostered/points {'DB': (0, 218.0), 'DEF': (0, 0.0), 'DL': (0, 189.0), 'K': (10, 107.7), 'LB': (10, 214.0), 'QB': (20, 261.9), 'RB': (27, 159.8), 'TE': (10, 141.5), 'WR': (33, 159.0)}
non-monotone steps: [] 0
```

### `s2i_ties`

```
[('p1', 20.0, True), ('p10', 0.0, True), ('p2', 0.0, False), ('p9', 0.0, False), ('p0', -20.0, False)]
{'RB': (100.0, 2, 3)}
fewer players than starters: [('q1', 300.0, True), ('q2', 250.0, True), ('r1', 100.0, True)] {'QB': (0.0, 2), 'RB': (0.0, 1)}
zero/negative: [('a', 10.0, 10.0), ('b', 0.0, 0.0), ('d', 0.0, 0.0), ('c', -3.0, -3.0)] {'RB': 0.0}
```

### `s2j_f2`

```
A starters: {'QB': 2, 'RB': 2, 'TE': 1, 'WR': 2} rostered: {'QB': 3, 'RB': 3, 'TE': 0, 'WR': 3}
  TE replacement: 97.0 rank 1 | best TE: 97.0 vorp 0.0 is_starter True | 2nd TE 92.0 vorp -5.0
B teams 2 bench 4 rostered {'QB': 6, 'RB': 6, 'TE': 5, 'WR': 5} -> computed
B teams 3 bench 3 rostered {'QB': 9, 'RB': 7, 'TE': 7, 'WR': 7} -> computed
C first IndexError (teams,bench,sf,flex): (1, 2, 1, 2, ('QB', 'RB', 'WR', 'TE', 'SUPER_FLEX', 'FLEX', 'FLEX'))
  rostered {'QB': 3, 'RB': 3, 'TE': -1, 'WR': 3}
Traceback (most recent call last):
  File "/tmp/r20917/s2j_f2.py", line 40, in <module>
    compute_vorp(ps,cfg)
  File "/work/src/audible/value/replacement.py", line 181, in compute_vorp
    levels = replacement_levels(players, config, starters)
             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/work/src/audible/value/replacement.py", line 168, in replacement_levels
    points=at_pos[taken].points if taken < len(at_pos) else 0.0,
           ~~~~~~^^^^^^^
IndexError: list index out of range
```

### `s3_e2e`

```
espn_danger_zone: n=672 mismatches vs my calc: 2  levels(rostered,pts)={'DEF': (10, 1267.9), 'K': (10, 2047.7), 'QB': (10, 3047.5), 'RB': (45, 1552.3), 'TE': (42, 1489.6), 'WR': (43, 1519.7)}
espn_davis_drive: n=672 mismatches vs my calc: 0  levels(rostered,pts)={'DEF': (8, 2082.0), 'K': (8, 2154.3), 'QB': (8, 3676.5), 'RB': (41, 1852.5), 'TE': (28, 1960.6), 'WR': (35, 1871.5)}
espn_green_hope: n=672 mismatches vs my calc: 0  levels(rostered,pts)={'DEF': (8, 2074.4), 'K': (8, 2376.4), 'QB': (8, 3677.2), 'RB': (45, 1831.3), 'TE': (24, 2079.0), 'WR': (35, 1866.8)}
sleeper_boyfun: n=1122 mismatches vs my calc: 2  levels(rostered,pts)={'DB': (4, 5943.9), 'DEF': (10, 2643.4), 'DL': (4, 5615.5), 'K': (10, 2953.0), 'LB': (2, 5514.9), 'QB': (20, 3934.7), 'RB': (20, 3568.1), 'TE': (20, 3560.3), 'WR': (30, 3557.2)}
---- detail of mismatches
espn_danger_zone p00606 WR stats adp 153.378 code pts/vorp/rank/value 1907.7499999999998 388.056 113 112 | mine 1907.7499999999998 388.056 113 111 adp_rank code/mine 164 163
espn_danger_zone p00355 RB stats adp 153.378 code pts/vorp/rank/value 1261.934 -290.35 220 57 | mine 1261.934 -290.35 220 58 adp_rank code/mine 163 164
sleeper_boyfun p01001 WR stats adp 245.594 code pts/vorp/rank/value 542.7082 -3014.448 631 99 | mine 542.7081999999999 -3014.448 631 98 adp_rank code/mine 371 370
sleeper_boyfun p00309 DL stats adp 245.594 code pts/vorp/rank/value 973.3389999999999 -4642.161 957 -20 | mine 973.3389999999999 -4642.161 957 -19 adp_rank code/mine 370 371
```

### `s3b_status`

```
Bijan Robinson team ATL points 260.90000000000003 vorp 260.9 rank 4 flags ()
Ja'Marr Chase team CIN points 250.6 vorp 250.6 rank 6 flags ()
Jahmyr Gibbs team DET points 247.9 vorp 247.9 rank 7 flags ()
Christian McCaffrey team None points 221.0 vorp 221.0 rank 9 flags ()
```

### `s4_blend`

```
2 sources 0.7/0.3  : {'x': 230.0, 'y': 100.0, 'k1': 120.00000000000001, 'z': 50.0}  hand: x=0.7*200+0.3*300=230, y=100 (only a), z=50 (only b), k1=120
opp missing for all (empty)  : {'x': 200.0, 'y': 100.0, 'k1': 120.00000000000001}
both empty : {}
wild disagreement x 200 vs 20000 : {'x': 10100.0, 'y': 100.0, 'k1': 120.0}
zero-weight first provider: {'x': 300.0, 'z': 50.0} <- y,k1 vanish; identity from b
weights not normalised 2/6 : {'x': 275.0, 'y': 100.0, 'k1': 120.0, 'z': 50.0}  hand x=(2*200+6*300)/8=275
rejects -1 ValueError
rejects 0 ValueError
rejects [] ValueError
NaN weight accepted -> {'x': nan, 'y': nan, 'k1': nan}
NaN points from one source -> {'x': nan, 'y': 100.0, 'k1': 120.0}
VONA window=3: {'r0': 9.0, 'r1': 9.0, 'r2': 9.0, 'r3': 9.0, 'r4': 9.0, 'r5': 6.0, 'r6': 3.0, 'r7': 0.0, 'w0': 0.0}  hand: r0=100-91=9? (r3=91) -> 9  r6 (i+3>n-1=7 -> r7=79) = 3  r7=0, w0=0
```

### `s6_season`

```
projected pts: {'full': 96.5, 'half': 96.11, 'six': 94.44, 'eighteen': 96.11}
mine        : {'full': 96.5, 'half': 96.11, 'six': 94.44, 'eighteen': 96.11}
EXPECTED_GAMES 17 | season weeks in ordering.py: 18 (bye included) vs 17 games
```

### `s6b_bye`

```
A QB held 1 (slots 2): 1.0 | held 2: 0.1719 hand 0.1719 | held 3: 0.1146 hand 0.1146
B RB held 2: 1.0 | held 3 (slots 3, dedicated 2): 0.2343 hand 0.2343
B K held 1: 0.05 expected 0.05 | B QB held 1: 0.05
/work/src/audible/value/replacement.py:108:      players into starters every week through byes and injuries, so they get hoarded.
(grep exit shown above: any hit is listed)
```

### `s6c_annual`

```
games=17: consensus 176.0  overlay (annualised to 17) 183.6  flags ()  points on board 176.0
games= 9: consensus 176.0  overlay (annualised to 17) 183.6  flags ()  points on board 176.0
games= 1: consensus 176.0  overlay (annualised to 17) 183.6  flags ()  points on board 176.0
```

### `s7_det`

```
PYTHONHASHSEED=0 {"espn_danger_zone": "d2c66e11d11f8baa", "espn_davis_drive": "9a663cf6a9afe190", "espn_green_hope": "a38129e115bae906", "sleeper_boyfun": "09b0b38e6ee9255a"}
PYTHONHASHSEED=1 {"espn_danger_zone": "d2c66e11d11f8baa", "espn_davis_drive": "9a663cf6a9afe190", "espn_green_hope": "a38129e115bae906", "sleeper_boyfun": "09b0b38e6ee9255a"}
PYTHONHASHSEED=2 {"espn_danger_zone": "d2c66e11d11f8baa", "espn_davis_drive": "9a663cf6a9afe190", "espn_green_hope": "a38129e115bae906", "sleeper_boyfun": "09b0b38e6ee9255a"}
PYTHONHASHSEED=99 {"espn_danger_zone": "d2c66e11d11f8baa", "espn_davis_drive": "9a663cf6a9afe190", "espn_green_hope": "a38129e115bae906", "sleeper_boyfun": "09b0b38e6ee9255a"}
```

### `s7b_order`

```
[('w_a', 30.0, 2, 1), ('w_b', 30.0, 3, 1), ('w_c', 12.0, 1, -2), ('w_d', 45.0, 4, 0)]
[('w_a', 30.0, 3, 2), ('w_b', 30.0, 2, 0), ('w_c', 12.0, 1, -2), ('w_d', 45.0, 4, 0)]
```
