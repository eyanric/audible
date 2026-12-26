# Do the board's tests bite? 235 deliberate breaks, 91 gaps, 2026-12-26 (nothing fixed)

**Commit reviewed: `57fbbd7`** (`57fbbd763dc059171c6e2f7fe75ced70d749ddb5`, "Merge commit '3c31867...' into merged", branch `lanes/q21099`, equal to `refs/lanes/base`). `git status --porcelain` was empty before the run and after it.

**What this is.** The board's points, ranks and flags decide Eric's picks, and the tests are what stands between a later change and a silent fault there. This review breaks the code on purpose, one small rule at a time, in a copy, and asks whether any test goes red. A break that the whole suite lets through *and* that changes an answer, an action or a message on an input that can really happen is a **gap**. Nothing was fixed and no test was added to the repository; the gap tests below were written and run in scratch copies under `/tmp` and are printed in the appendix for the job that adds them.

**The code as it is: no defect found.** Every one of the 91 gap tests passes on today's code with a hand-worked expected value, and no break exposed behaviour the code's own comments contradict. There is no finding of the "code is wrong" kind.

## Result

| | |
|---|---|
| breaks tried | **235**, in 7 groups (25 / 27 / 25 / 44 / 49 / 36 / 29) |
| red on the nearby tests | 110 |
| green nearby, red on the whole suite | 17 |
| green on the whole suite | **108** |
| of those: gaps (see below) | **91**, in 16 findings |
| of those: `no visible change` | **17** |
| timeouts | 0 |

Severity key as in the earlier reviews: wrong action (a pick or a file accepted on a wrong answer), missed action (a build or an answer that is not there), wrong report (words or numbers the data does not support), cosmetic.

| # | Severity | Finding | Breaks |
|---|---|---|---|
| F-01 | wrong action | League A's scoring weights: nine are in no test | G1-14, G1-15, G1-16, G1-17, G1-18, G1-19, G1-21, G1-22, G1-23 |
| F-02 | wrong action | League B's kicker and D/ST weights are in no test | G1-06, G1-07, G1-11, G1-12, G1-13 |
| F-03 | wrong action | The league's ADP market is in no test, nor are the defaults a new file would get | G3-16, G3-19, G3-13, G3-12 |
| F-04 | wrong action | A mistyped league file is accepted | G3-14, G3-10, G3-15, G3-05, G3-01, G3-02, G3-04 |
| F-05 | wrong action | The Call and the availability arithmetic | G5-24, G5-26, G5-27, G5-28, G5-29, G5-30, G5-39 |
| F-06 | missed action | An all-zero usage season stops the board | G4-30 |
| F-07 | wrong report | A negative stat line scores as a positive one | G1-01 |
| F-08 | wrong report | The opportunity overlay's flags and factors | G4-02, G4-03, G4-04, G4-05, G4-06, G4-07, G4-08, G4-09, G4-10, G4-11, G4-12, G5-10, G4-14, G4-31, G4-34 |
| F-09 | wrong report | Ties are ordered by the feed, not by id | G2-01, G2-12, G2-20, G5-07, G5-08 |
| F-10 | wrong report | Below-replacement VORP and two-position players | G2-11, G2-16 |
| F-11 | wrong report | The IDP projection model used by the backtest | G2-22, G2-24, G2-25, G2-26 |
| F-12 | wrong report | `value` and `vorp_rank`: ADP 0.0 and the base of the rank | G5-02, G5-09 |
| F-13 | wrong report | Cheat sheet: target and reach lines, and tiers | G5-11, G5-12, G5-13, G5-14, G5-15, G5-16, G5-17, G5-18, G5-19, G5-20, G7-29 |
| F-14 | wrong report | Cheat sheet: CSV columns and the table text | G7-11, G7-12, G7-13, G7-14, G7-27, G7-02, G7-03, G7-08, G7-09 |
| F-15 | wrong report | Id joins and usage numbers | G6-32, G6-35, G6-39, G6-12, G6-15, G6-23, G6-11, G6-09 |
| F-16 | cosmetic | `audible configs` prints the playoff week | G3-20 |

### What the gaps have in common (for the job that adds the tests)

1. **Data files nobody reads back.** Both league files are pinned for some keys and not others: the weights of League A's IDP and D/ST, all of League B's K and D/ST, the ADP market, and every default are in no test (F-01 to F-03). One test per scoring key, worked by hand, closes 14 breaks.
2. **A boundary one step from the tested one.** +12 and -12, ADP rank 200, an 8.0 drop, exactly 10 picks of cushion, a factor of exactly 1.10 (F-13, F-05, F-08).
3. **The rule is in a comment, not a test.** 'Player id breaks every tie', 'a blank is not an id', 'a bad file is refused' are each tested at one of their call sites and not the others (F-04, F-09, F-15).
4. **Tests that stop at the heading.** The cheat sheet tests check that rows and headings exist, not the numbers in the CSV columns or the sign and tier on a row (F-14).

## How this was run

- Untouched checkout: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --extra nflverse`, then `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs`: **1639 passed, 147 skipped, 1 xfailed in 179 s** (an earlier run of the same command: 2 min 40 s). The skips are the browser tests (no Chromium here). `git status` was empty after it.
- Three copies of the repository (`/tmp/mut/w1..w3`, made with `git archive` of the commit, each with a `git init` and one commit so that `tests/test_linux_ports.py`, which runs `git ls-files`, can pass). The checkout's `.venv` was used with `PYTHONPATH=<copy>/src` (checked: `audible.__file__` points into the copy) and `PYTHONDONTWRITEBYTECODE=1`; `__pycache__` was removed from the copy after every break so no stale bytecode can hide one.
- Untouched copy, the near sets of the seven groups: all green (7 to 24 s each).
- Obvious break first: G1-02 (the per-position override loses to the base table) went red at once: `test_scoring.py::test_espn_pays_receptions_to_receivers_but_not_backs`.
- Each break is one small textual change made by a script that checks the old text occurs exactly once, runs the *near* tests (the files named for its group, `-x`, 240 s limit), restores the file and compares its hash (all 235 restored). A break that stayed green was run against the **whole suite** (`tests`, 600 s limit; the slowest took 260 s) before it counted. A timeout would kill the process group of the pytest the script had started, by its saved process id; none occurred. At most three test workers ran at a time.
- Near sets: group 1 `test_scoring`, `test_config`, `test_scoring_reaches_every_surface`, `test_sleeper_scoring_drift`, `test_espn_stat_equivalence`; group 2 `test_value`, `test_replacement_baseline`, `test_idp`, `test_draft`, `test_backtest`; group 3 `test_config`, `test_seat_precedence`, `test_draft_slot_pinned`, `test_verify_slot_eligibility`, `test_scoring`; group 4 `test_opportunity_views`, `test_board_season`, `test_player_joins`, `test_draft`, `test_anchoring`; group 5 the draft, rank, ordering, The Call, byes, cheat sheet and board-season tests; group 6 `test_crosswalk`, `test_player_joins`, `test_mcp_bye_week`, `test_mcp_honest`, `test_board_season`, `test_mcp_names`; group 7 `test_cheatsheet`.
- Whole-suite spot check with the summary line printed, for three green breaks (G1-22, G4-30, G5-09): `1639 passed, 147 skipped, 1 xfailed` each, exit 0, the untouched count. A break does not change collection, so every green break below has that line.
- A gap test is a short test in a scratch copy (`tests/test_gap_*.py`), written from a hand-worked expected value (never copied from the code's output). All 91 pass on today's code (together, in one run) and each fails on its own break (`gapcheck`: the break applied, the one test run, the file restored and re-hashed). The text of the failing assertion is quoted as "Observed".
- The `no visible change` claims were each checked by running a small probe (random pools, the three pinned boards rendered, a REG/POST frame) against the untouched and the broken copy and comparing a digest; the probe is named in the reason.
- Everything on the page is invented: players are `Made W1`-style names, numbers are worked by hand. The pinned boards were read for counts and orders only; no name, id or number from them is printed. League files are named by their file path, never by display name or id.
- Network: only the package install. No service was asked anything.

League A is the Sleeper file and League B the 8-team ESPN file under `leagues/` (CLAUDE.md describes both); their file names are written `<league A file>` and `<league B file>` here.

## Findings, worst first

### F-01. League A's scoring weights: nine are in no test: wrong action

**Who notices, when.** Every IDP, QB, K and D/ST projection on League A's board and cheat sheet is scored through these. Only `pass_int`, `rec`, `rec_40p`, `rush_40p`, `bonus_fd_wr`, `fgm_yds`, `idp_tkl_solo`, `idp_sack` and `idp_int` are pinned (`tests/test_config.py:57-65`). A weight edited in the file (or mangled in a merge) changes the board the same day and nothing goes red; only `audible verify-scoring`, which needs the live league, would see it, and nobody runs it from a test. Eric notices on draft night as a player ranked wrongly, or never.

**Break G1-14** — `leagues/<league A file>.toml:122` — League A assisted tackle 1 instead of 0.5

```diff
-idp_tkl_ast = 0.5
+idp_tkl_ast = 1
```
- **Input.** League A, one assisted tackle (LB).
- **Code as it is.** 0.5 points.
- **With the break.** 1.0 points. Observed: `assert 1.0 == 0.5 ± 5.0e-07`
- **The run that stayed green.** near set: exit 0 in 13.6 s; whole suite: exit 0 in 242.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_14]` (passes on today's code, fails on G1-14): see the appendix.

**Break G1-15** — `leagues/<league A file>.toml:117` — League A pass defended 1 instead of 2

```diff
-idp_pass_def = 2
+idp_pass_def = 1
```
- **Input.** League A, one pass defended (DB).
- **Code as it is.** 2.0 points.
- **With the break.** 1.0 points. Observed: `assert 1.0 == 2.0 ± 2.0e-06`
- **The run that stayed green.** near set: exit 0 in 10.6 s; whole suite: exit 0 in 246.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_15]` (passes on today's code, fails on G1-15): see the appendix.

**Break G1-16** — `leagues/<league A file>.toml:123` — League A tackle for loss 0

```diff
-idp_tkl_loss = 1
+idp_tkl_loss = 0
```
- **Input.** League A, one tackle for loss (LB).
- **Code as it is.** 1.0 points.
- **With the break.** 0.0 points. Observed: `assert 0.0 == 1.0 ± 1.0e-06`
- **The run that stayed green.** near set: exit 0 in 9.0 s; whole suite: exit 0 in 246.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_16]` (passes on today's code, fails on G1-16): see the appendix.

**Break G1-17** — `leagues/<league A file>.toml:112` — League A IDP forced fumble 1 instead of 3

```diff
-idp_ff = 3
+idp_ff = 1
```
- **Input.** League A, one forced fumble (DL).
- **Code as it is.** 3.0 points.
- **With the break.** 1.0 points. Observed: `assert 1.0 == 3.0 ± 3.0e-06`
- **The run that stayed green.** near set: exit 0 in 14.6 s; whole suite: exit 0 in 244.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_17]` (passes on today's code, fails on G1-17): see the appendix.

**Break G1-18** — `leagues/<league A file>.toml:105` — League A 50+ miss -1

```diff
-fgmiss_50p = -0.5
+fgmiss_50p = -1
```
- **Input.** League A, one missed field goal from 50+ (K).
- **Code as it is.** -0.5 points.
- **With the break.** -1.0 points. Observed: `assert -1.0 == -0.5 ± 5.0e-07`
- **The run that stayed green.** near set: exit 0 in 10.9 s; whole suite: exit 0 in 247.6 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_18]` (passes on today's code, fails on G1-18): see the appendix.

**Break G1-19** — `leagues/<league A file>.toml:130` — League A D/ST shutout 14 -> 10

```diff
-pts_allow_0 = 14
+pts_allow_0 = 10
```
- **Input.** League A, one shutout (D/ST).
- **Code as it is.** 14.0 points.
- **With the break.** 10.0 points. Observed: `assert 10.0 == 14.0 ± 1.4e-05`
- **The run that stayed green.** near set: exit 0 in 9.1 s; whole suite: exit 0 in 250.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_19]` (passes on today's code, fails on G1-19): see the appendix.

**Break G1-21** — `leagues/<league A file>.toml:121` — League A IDP safety 2

```diff
-idp_safe = 3
+idp_safe = 2
```
- **Input.** League A, one IDP safety (DB).
- **Code as it is.** 3.0 points.
- **With the break.** 2.0 points. Observed: `assert 2.0 == 3.0 ± 3.0e-06`
- **The run that stayed green.** near set: exit 0 in 10.4 s; whole suite: exit 0 in 250.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_21]` (passes on today's code, fails on G1-21): see the appendix.

**Break G1-22** — `leagues/<league A file>.toml:128` — League A passing TD 6

```diff
-pass_td = 4
+pass_td = 6
```
- **Input.** League A, one passing touchdown (QB); a 30-TD season.
- **Code as it is.** 4.0 points (120 for 30).
- **With the break.** 6.0 points (180 for 30). Observed: `assert 6.0 == 4.0 ± 4.0e-06`
- **The run that stayed green.** near set: exit 0 in 9.0 s; whole suite: exit 0 in 251.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_22]` (passes on today's code, fails on G1-22): see the appendix.

**Break G1-23** — `leagues/<league A file>.toml:147` — League A D/ST sack 0

```diff
-sack = 1
+sack = 0
```
- **Input.** League A, one team sack (D/ST).
- **Code as it is.** 1.0 point.
- **With the break.** 0.0 points. Observed: `assert 0.0 == 1.0 ± 1.0e-06`
- **The run that stayed green.** near set: exit 0 in 9.8 s; whole suite: exit 0 in 248.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_23]` (passes on today's code, fails on G1-23): see the appendix.

### F-02. League B's kicker and D/ST weights are in no test: wrong action

**Who notices, when.** Only the QB weights are checked, by one test (`tests/test_espn.py::test_qb_recomputation_matches_espns_own_total`; it caught G1-05, G1-08, G1-09 and G1-10 in the whole suite). Nothing scores a kicker or a defence from League B's file, so a K or D/ST weight can move with every test green. K and D/ST are the positions League B drafts last, and their VORP is the most sensitive to their weights.

**Break G1-06** — `leagues/<league B file>.toml:78` — League B 50+ yard field goal worth 4

```diff
-fgm_50p = 5
+fgm_50p = 4
```
- **Input.** League B, one 50+ yard field goal (K).
- **Code as it is.** 5.0 points.
- **With the break.** 4.0 points. Observed: `assert 4.0 == 5.0 ± 5.0e-06`
- **The run that stayed green.** near set: exit 0 in 10.7 s; whole suite: exit 0 in 236.3 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_06]` (passes on today's code, fails on G1-06): see the appendix.

**Break G1-07** — `leagues/<league B file>.toml:91` — League B D/ST 14-20 points allowed bucket 2

```diff
-pts_allow_14_20 = 1
+pts_allow_14_20 = 2
```
- **Input.** League B, one game with 14-20 points allowed (D/ST).
- **Code as it is.** 1.0 point.
- **With the break.** 2.0 points. Observed: `assert 2.0 == 1.0 ± 1.0e-06`
- **The run that stayed green.** near set: exit 0 in 9.2 s; whole suite: exit 0 in 236.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_07]` (passes on today's code, fails on G1-07): see the appendix.

**Break G1-11** — `leagues/<league B file>.toml:82` — League B D/ST sack worth 2

```diff
-sack = 1
+sack = 2
```
- **Input.** League B, one team sack (D/ST).
- **Code as it is.** 1.0 point.
- **With the break.** 2.0 points. Observed: `assert 2.0 == 1.0 ± 1.0e-06`
- **The run that stayed green.** near set: exit 0 in 9.1 s; whole suite: exit 0 in 232.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_11]` (passes on today's code, fails on G1-11): see the appendix.

**Break G1-12** — `leagues/<league B file>.toml:86` — League B safety worth 3

```diff
-safe = 2
+safe = 3
```
- **Input.** League B, one safety (D/ST).
- **Code as it is.** 2.0 points.
- **With the break.** 3.0 points. Observed: `assert 3.0 == 2.0 ± 2.0e-06`
- **The run that stayed green.** near set: exit 0 in 11.2 s; whole suite: exit 0 in 250.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_12]` (passes on today's code, fails on G1-12): see the appendix.

**Break G1-13** — `leagues/<league B file>.toml:79` — League B extra point worth 2

```diff
-xpm = 1
+xpm = 2
```
- **Input.** League B, one extra point (K).
- **Code as it is.** 1.0 point.
- **With the break.** 2.0 points. Observed: `assert 2.0 == 1.0 ± 1.0e-06`
- **The run that stayed green.** near set: exit 0 in 9.9 s; whole suite: exit 0 in 249.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_weight[g1_13]` (passes on today's code, fails on G1-13): see the appendix.

### F-03. The league's ADP market is in no test, nor are the defaults a new file would get: wrong action

**Who notices, when.** `adp_market` decides every ADP rank and so every `value`, target and reach on the board. The two files set it, and no test reads it back; the doc beside League A's value says why one market must be used (mixing markets corrupts every value number). The defaults matter for the 2027 file Eric has not written yet: a file that omits a key silently gets the default. Eric would see odd targets on draft night.

**Break G3-16** — `leagues/<league A file>.toml:64` — League A priced on the 2QB market, not IDP

```diff
-adp_market = "adp_idp"
+adp_market = "adp_2qb"
```
- **Input.** League A's file read back: `adp_market`.
- **Code as it is.** `adp_idp`.
- **With the break.** `adp_2qb`; every ADP rank and every `value` on League A's board is then drawn from the 2QB market (no IDP prices). Observed: `AssertionError: assert 'adp_2qb' == 'adp_idp'`
- **The run that stayed green.** near set: exit 0 in 7.7 s; whole suite: exit 0 in 247.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g3_16` (passes on today's code, fails on G3-16): 

```python
def test_gap_g3_16(sleeper_config):
    assert sleeper_config.adp_market == "adp_idp"
```

**Break G3-19** — `leagues/<league B file>.toml:47` — League B priced on full PPR ADP

```diff
-adp_market = "adp_half_ppr"
+adp_market = "adp_ppr"
```
- **Input.** League B's file read back: `adp_market`.
- **Code as it is.** `adp_half_ppr`.
- **With the break.** `adp_ppr`; every ADP rank and `value` on League B's board moves. Observed: `AssertionError: assert 'adp_ppr' == 'adp_half_ppr'`
- **The run that stayed green.** near set: exit 0 in 11.4 s; whole suite: exit 0 in 233.6 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g3_19` (passes on today's code, fails on G3-19): 

```python
def test_gap_g3_19(espn_config):
    assert espn_config.adp_market == "adp_half_ppr"
```

**Break G3-13** — `src/audible/config/schema.py:185` — default ADP market full PPR

```diff
-adp_market: str = "adp_half_ppr"
+adp_market: str = "adp_ppr"
```
- **Input.** a new league file that omits `adp_market` (the 2027 file).
- **Code as it is.** `adp_half_ppr`.
- **With the break.** `adp_ppr`. Observed: `AssertionError: assert 'adp_ppr' == 'adp_half_ppr'`
- **The run that stayed green.** near set: exit 0 in 7.8 s; whole suite: exit 0 in 246.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g3_13` (passes on today's code, fails on G3-13): 

```python
def test_gap_g3_13():
    assert LeagueConfig.model_validate(BASE).adp_market == "adp_half_ppr"
```

**Break G3-12** — `src/audible/config/schema.py:180` — default value metric scarcity

```diff
-value_metric: str = "vorp"
+value_metric: str = "scarcity"
```
- **Input.** a new league file that omits `value_metric`.
- **Code as it is.** `vorp`.
- **With the break.** `scarcity` (the metric the files call pathological on flat positions). Observed: `AssertionError: assert 'scarcity' == 'vorp'`
- **The run that stayed green.** near set: exit 0 in 7.1 s; whole suite: exit 0 in 245.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g3_12` (passes on today's code, fails on G3-12): 

```python
def test_gap_g3_12():
    assert LeagueConfig.model_validate(BASE).value_metric == "vorp"
```

### F-04. A mistyped league file is accepted: wrong action

**Who notices, when.** `extra="forbid"`, the duplicate-key refusal, the `DST` refusal and the four range checks all sit untested. The two that bite are G3-14 (a typo in an optional key is read as 'not set': the bench share disappears and the board is wrong with no word said) and G3-10 (a copied file with the same key replaces the first). Eric notices when writing next season's file, by a board that is wrong without a message.

**Break G3-14** — `src/audible/config/schema.py:52` — a misspelt league-file key is silently ignored

```diff
-model_config = ConfigDict(frozen=True, extra="forbid")
+model_config = ConfigDict(frozen=True, extra="ignore")
```
- **Input.** a league file with `replacment_bench_slots = 7` (one letter missing).
- **Code as it is.** refused: `Extra inputs are not permitted`.
- **With the break.** loads; bench share silently 0, replacement at RB17/WR25 instead of RB35/WR52. Observed: `Failed: DID NOT RAISE ValidationError`
- **The run that stayed green.** near set: exit 0 in 10.2 s; whole suite: exit 0 in 244.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_refused[g3_14]` (passes on today's code, fails on G3-14): see the appendix.

**Break G3-10** — `src/audible/config/loader.py:29` — duplicate league key not refused

```diff
-        if cfg.key in leagues:
+        if False:
```
- **Input.** a copied league file whose `key` was not changed.
- **Code as it is.** refused: `duplicate league key 'same'`.
- **With the break.** loads; the later file silently replaces the earlier, one league vanishes from `load_all_leagues()`. Observed: `Failed: DID NOT RAISE ValueError`
- **The run that stayed green.** near set: exit 0 in 6.8 s; whole suite: exit 0 in 246.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g3_10` (passes on today's code, fails on G3-10): 

```python
def test_gap_g3_10(tmp_path):
    for name in ("a.toml", "b.toml"):
        (tmp_path / name).write_text(
            'key="same"\nname="x"\nplatform="espn"\nleague_id="1"\nseason=2026\nnum_teams=8\n'
            'starting_slots=["QB"]\n[slot_eligibility]\nQB=["QB"]\n[scoring]\nrec=0.5\n')
    with pytest.raises(ValueError, match="duplicate"):
        _laa(tmp_path)
```

**Break G3-15** — `src/audible/config/schema.py:203` — unknown position DST accepted

```diff
-            unknown = set(eligible) - KNOWN_POSITIONS
+            unknown = set(eligible) - KNOWN_POSITIONS - {'DST'}
```
- **Input.** slot eligibility spelled `DST` instead of `DEF`.
- **Code as it is.** refused: unknown positions ['DST'].
- **With the break.** loads; no player is ever DST, so the D/ST slot is never filled and D/ST has no baseline. Observed: `Failed: DID NOT RAISE ValidationError`
- **The run that stayed green.** near set: exit 0 in 7.1 s; whole suite: exit 0 in 249.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_refused[g3_15]` (passes on today's code, fails on G3-15): see the appendix.

**Break G3-05** — `src/audible/config/schema.py:193` — empty starting_slots accepted

```diff
-        if not self.starting_slots:
-            raise ValueError("starting_slots must be non-empty")
```
- **Input.** `starting_slots = []`.
- **Code as it is.** refused: `starting_slots must be non-empty`.
- **With the break.** loads; no lineup to value. Observed: `Failed: DID NOT RAISE ValidationError`
- **The run that stayed green.** near set: exit 0 in 7.1 s; whole suite: exit 0 in 229.5 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_refused[g3_05]` (passes on today's code, fails on G3-05): see the appendix.

**Break G3-01** — `src/audible/config/schema.py:59` — num_teams = 0 accepted

```diff
-num_teams: int = Field(gt=0)
+num_teams: int = Field(ge=0)
```
- **Input.** `num_teams = 0`.
- **Code as it is.** refused.
- **With the break.** loads (no starter slots exist, every player is 'replacement'). Observed: `Failed: DID NOT RAISE ValidationError`
- **The run that stayed green.** near set: exit 0 in 8.3 s; whole suite: exit 0 in 247.5 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_refused[g3_01]` (passes on today's code, fails on G3-01): see the appendix.

**Break G3-02** — `src/audible/config/schema.py:95` — draft_rounds = 0 accepted

```diff
-draft_rounds: int | None = Field(default=None, gt=0)
+draft_rounds: int | None = Field(default=None, ge=0)
```
- **Input.** `draft_rounds = 0`.
- **Code as it is.** refused.
- **With the break.** loads. Observed: `Failed: DID NOT RAISE ValidationError`
- **The run that stayed green.** near set: exit 0 in 9.6 s; whole suite: exit 0 in 247.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_refused[g3_02]` (passes on today's code, fails on G3-02): see the appendix.

**Break G3-04** — `src/audible/config/schema.py:145` — negative bench slots accepted

```diff
-replacement_bench_slots: int = Field(default=0, ge=0)
+replacement_bench_slots: int = Field(default=0)
```
- **Input.** `replacement_bench_slots = -7` (sign typo).
- **Code as it is.** refused.
- **With the break.** loads; read as no bench at all (bench <= 0 returns early). Observed: `Failed: DID NOT RAISE ValidationError`
- **The run that stayed green.** near set: exit 0 in 7.1 s; whole suite: exit 0 in 247.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_refused[g3_04]` (passes on today's code, fails on G3-04): see the appendix.

### F-05. The Call and the availability arithmetic: wrong action

**Who notices, when.** G5-24 is the one that moves a pick: a candidate priced exactly 10 picks past my next turn is one the rule calls 'can wait', and the break names him. The others change what the answer says: TE no longer marked low-confidence, cliffs named on five players or on a flat position's noise, a 'run' called after four picks, a negative `short` in the roster table. Eric notices on the clock, as a reason he cannot check.

**Break G5-24** — `src/audible/draft/urgency.py:424` — a player exactly 10 picks past my turn is not 'will last'

```diff
-will_last = gap is not None and gap >= SURVIVAL_SAFE
+will_last = gap is not None and gap > SURVIVAL_SAFE
```
- **Input.** candidate with ADP 82.0, my next pick 72 (cushion exactly 10.0).
- **Code as it is.** `pick` None: priced to last.
- **With the break.** named as the pick. Observed: `AssertionError: assert ({'id': 'p1', 'name': 'Made p1', 'position': 'WR', 'board_rank': 1, ...} is None)`
- **The run that stayed green.** near set: exit 0 in 24.4 s; whole suite: exit 0 in 222.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_24` (passes on today's code, fails on G5-24): 

```python
def test_gap_g5_24():
    row = {"id": "p1", "name": "Made p1", "position": "WR", "vorp_rank": 1, "adp": 82.0,
           "grab_now": False, "fills_need": True}
    out = the_call([row], next_pick=72, needs={}, available_entries=[])      # 82.0 - 72 = 10.0 cushion
    assert out["pick"] is None and "priced to last" in out["why_none"]
```

**Break G5-26** — `src/audible/draft/urgency.py:64` — TE survival figure no longer marked low confidence

```diff
-NOISE_FLOOR_POSITIONS = frozenset({"QB", "TE", "K", "DEF"})
+NOISE_FLOOR_POSITIONS = frozenset({"QB", "K", "DEF"})
```
- **Input.** `confidence('TE')`.
- **Code as it is.** `low`.
- **With the break.** `usable`; a TE survival figure is no longer marked as noise. Observed: `AssertionError: assert 'usable' == 'low'`
- **The run that stayed green.** near set: exit 0 in 28.0 s; whole suite: exit 0 in 216.3 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_26` (passes on today's code, fails on G5-26): 

```python
def test_gap_g5_26(): assert confidence("TE") == "low"
```

**Break G5-27** — `src/audible/draft/urgency.py:105` — cliffs read on 5-player positions

```diff
-    if len(rows) < 6:
+    if len(rows) < 5:
```
- **Input.** an available position with 5 players, VORP 100, 80, 79, 78, 77.
- **Code as it is.** no cliff.
- **With the break.** cliff after rank 1, 20.0 points. Observed: `AssertionError: assert [Cliff(positi...=1, gap=20.0)] == []`
- **The run that stayed green.** near set: exit 0 in 28.7 s; whole suite: exit 0 in 211.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_27` (passes on today's code, fails on G5-27): 

```python
def test_gap_g5_27(): assert position_cliffs(_rows([100.0, 80.0, 79.0, 78.0, 77.0]), "WR") == []
```

**Break G5-28** — `src/audible/draft/urgency.py:113` — a cliff exactly at the bar is not a cliff

```diff
-        if d >= bar
+        if d > bar
```
- **Input.** six players with VORP 100, 92, 91, 90, 89, 88 (one drop of exactly 8.0).
- **Code as it is.** cliff after rank 1, gap 8.0.
- **With the break.** no cliff. Observed: `assert [] == [(1, 8.0)]`
- **The run that stayed green.** near set: exit 0 in 20.3 s; whole suite: exit 0 in 207.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_28` (passes on today's code, fails on G5-28): 

```python
def test_gap_g5_28():
    c = position_cliffs(_rows([100.0, 92.0, 91.0, 90.0, 89.0, 88.0]), "WR")
    assert [(x.after_rank, x.gap) for x in c] == [(1, 8.0)]
```

**Break G5-29** — `src/audible/draft/urgency.py:109` — cliff absolute floor dropped

```diff
-    bar = max(_CLIFF_FACTOR * typical, _CLIFF_FLOOR)
+    bar = _CLIFF_FACTOR * typical
```
- **Input.** a flat K position, VORP 10, 9, 8, 7, 3, 2, 1.
- **Code as it is.** no cliff.
- **With the break.** cliff after rank 4, 4.0 points. Observed: `AssertionError: assert [Cliff(positi...k=4, gap=4.0)] == []`
- **The run that stayed green.** near set: exit 0 in 24.0 s; whole suite: exit 0 in 200.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_29` (passes on today's code, fails on G5-29): 

```python
def test_gap_g5_29(): assert position_cliffs(_rows([10.0, 9.0, 8.0, 7.0, 3.0, 2.0, 1.0], "K"), "K") == []
```

**Break G5-30** — `src/audible/draft/urgency.py:170` — a run is two picks

```diff
-    is_run = n * 2 >= len(picks) and n >= 3
+    is_run = n * 2 >= len(picks) and n >= 2
```
- **Input.** the first four picks are QB, QB, RB, WR.
- **Code as it is.** no run.
- **With the break.** run at QB (2 of 4). Observed: `AssertionError: assert 'QB' is None`
- **The run that stayed green.** near set: exit 0 in 23.6 s; whole suite: exit 0 in 201.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_30` (passes on today's code, fails on G5-30): 

```python
def test_gap_g5_30():
    picks = [{"position": p} for p in ("QB", "QB", "RB", "WR")]       # four picks into the draft
    assert detect_run(picks)["run_position"] is None
```

**Break G5-39** — `src/audible/draft/urgency.py:201` — need 'short' can go negative

```diff
-        return max(0, self.required - self.held)
+        return self.required - self.held
```
- **Input.** `RosterNeed('RB', required 2, held 3)`.
- **Code as it is.** `short` 0.
- **With the break.** `short` -1; the roster table in the payload prints `short -1`. Observed: `AssertionError: assert -1 == 0 + where -1 = RosterNeed(position='RB', required=2, held=3, eligible=None).short`
- **The run that stayed green.** near set: exit 0 in 24.7 s; whole suite: exit 0 in 234.3 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_39` (passes on today's code, fails on G5-39): 

```python
def test_gap_g5_39(): assert RosterNeed("RB", 2, 3).short == 0
```

### F-06. An all-zero usage season stops the board: missed action

**Who notices, when.** Any player with no target and no carry in the regular season (a kicker, if the weekly frame carries kickers, as nflverse's does; a quarterback who never ran) has a season mean of 0; the guard `season_mean <= 0` is the only thing between that and a division by zero, and no test has such a player. Eric notices at the first board build of a season whose frame carries one; `build_board` and everything after it stop.

**Break G4-30** — `src/audible/draft/signals.py:186` — a player with zero season usage divides by zero

```diff
-factor = 1.0 if season_mean <= 0 else min(hi, max(lo, recent_mean / season_mean))
+factor = 1.0 if season_mean < 0 else min(hi, max(lo, recent_mean / season_mean))
```
- **Input.** a kicker (or a QB who never rushed) with 0 targets and 0 carries in all 17 weeks, `trajectory_factors(2025)`.
- **Code as it is.** factor 1.0.
- **With the break.** `ZeroDivisionError: float division by zero`; `build_board` stops. Observed: `ZeroDivisionError: float division by zero`
- **The run that stayed green.** near set: exit 0 in 10.8 s; whole suite: exit 0 in 255.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_30` (passes on today's code, fails on G4-30): 

```python
def test_gap_g4_30(monkeypatch):
    # a kicker (or a QB who never ran) has no targets and no carries all year
    rows = [("00-K", w, 0) for w in range(1, 18)]
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    assert signals.trajectory_factors(2025)["00-K"].factor == 1.0
```

### F-07. A negative stat line scores as a positive one: wrong report

**Who notices, when.** `score_stat_line` is also used on actual season lines (`verify-actuals`, the backtest), where a rushing line can be negative. Only invented positive lines are tested. The backtest and `verify-actuals` would be a little off, and `verify-actuals` would be read as a scoring mismatch.

**Break G1-01** — `src/audible/scoring/engine.py:24` — a negative stat (a QB's -3 rushing yards) scores as positive

```diff
-weight * stats.get(key, 0.0) for
+weight * abs(stats.get(key, 0.0)) for
```
- **Input.** a quarterback's season line with -3 rushing yards (three kneel-downs), weight 0.1.
- **Code as it is.** -0.3 points.
- **With the break.** +0.3 points. Observed: `assert 0.30000000000000004 == -0.3 ± 3.0e-07`
- **The run that stayed green.** near set: exit 0 in 13.6 s; whole suite: exit 0 in 165.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g1_01` (passes on today's code, fails on G1-01): 

```python
def test_gap_g1_01():
    # a quarterback kneels three times: -3 rushing yards
    assert score_stat_line({"rush_yd": -3.0}, {"rush_yd": 0.1}) == pytest.approx(-0.3)
```

### F-08. The opportunity overlay's flags and factors: wrong report

**Who notices, when.** The overlay does not drive the ranking, but its flags (`opp+NN`, `riser`, `faller`, `vac+NN%`, the deviation marker) are what Eric reads to decide to override the board. Annualising, the vacated-share field, its cap and its team, both thresholds, the deviation band and the recent-weeks order are untested; so is which players count as rookies. A wrong flag is read as a reason.

**Break G4-02** — `src/audible/draft/board.py:180` — opportunity not annualized: a player with 9 games reads half

```diff
-annualized = modeled_xfp(o, scoring) * (ANNUAL_GAMES / max(o.games, 1))
+annualized = modeled_xfp(o, scoring)
```
- **Input.** a WR with 9 games of half-season usage: 30 rec, 350 yd, 2 TD (62.0 points in 9 games).
- **Code as it is.** modeled_xfp 117.11 (62 x 17/9).
- **With the break.** 62.0, so the view reads half a season for anyone who missed games. Observed: `assert 62.0 == 117.11111111111111 ± 1.2e-04`
- **The run that stayed green.** near set: exit 0 in 19.2 s; whole suite: exit 0 in 237.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_02` (passes on today's code, fails on G4-02): 

```python
def test_gap_g4_02():
    # nine games of half-season usage: 62 points in 9 games is 117.1 over 17
    e = _one(comp={"rec": 30.0, "rec_yd": 350.0, "rec_td": 2.0}, games=9)
    assert e.modeled_xfp == pytest.approx(62.0 * 17 / 9)
```

**Break G4-03** — `src/audible/draft/board.py:186` — WR/TE vacated bonus reads the carry share

```diff
-vac_factor = 1.0 + min(0.15, 0.5 * vac.target)
+vac_factor = 1.0 + min(0.15, 0.5 * vac.carry)
```
- **Input.** a WR on a team that lost 20% of the targets (`VacatedShares(target 0.2, carry 0.0)`).
- **Code as it is.** modeled 136.4, flag `vac+10%`.
- **With the break.** modeled 124.0, no flag (reads the carry share). Observed: `assert (124.0 == 136.4 ± 1.4e-04`
- **The run that stayed green.** near set: exit 0 in 11.8 s; whole suite: exit 0 in 248.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_03` (passes on today's code, fails on G4-03): 

```python
def test_gap_g4_03():
    e = _one(vacated={"AAA": VacatedShares(0.2, 0.0)})
    assert e.modeled_xfp == pytest.approx(124.0 * 1.10) and "vac+10%" in e.flags
```

**Break G4-04** — `src/audible/draft/board.py:188` — RB vacated bonus reads the target share

```diff
-vac_factor = 1.0 + min(0.15, 0.5 * vac.carry)
+vac_factor = 1.0 + min(0.15, 0.5 * vac.target)
```
- **Input.** an RB on a team that lost 20% of the carries (`VacatedShares(0.0, 0.2)`).
- **Code as it is.** flag `vac+10%`.
- **With the break.** no flag (reads the target share). Observed: `AssertionError: assert 'vac+10%' in () + where () = DraftEntry(player_id='w1', name='Made W1', position='RB', eligible_positions=frozenset({'RB'}), team='AAA', `
- **The run that stayed green.** near set: exit 0 in 11.1 s; whole suite: exit 0 in 247.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_04` (passes on today's code, fails on G4-04): 

```python
def test_gap_g4_04():
    e = _one(pos="RB", stats={"rush_yd": 800.0, "rush_td": 6.0, CFG.adp_market: 20.0},
             comp={"rush_yd": 800.0, "rush_td": 6.0}, vacated={"AAA": VacatedShares(0.0, 0.2)})
    assert "vac+10%" in e.flags
```

**Break G4-05** — `src/audible/draft/board.py:186` — vacated cap 0.15 -> 0.5

```diff
-vac_factor = 1.0 + min(0.15, 0.5 * vac.target)
+vac_factor = 1.0 + min(0.5, 0.5 * vac.target)
```
- **Input.** a WR on a team that lost 60% of the targets.
- **Code as it is.** modeled 142.6, flag `vac+15%` (cap 0.15).
- **With the break.** modeled 161.2, flag `vac+30%` (cap 0.5). Observed: `assert (161.20000000000002 == 142.6 ± 1.4e-04`
- **The run that stayed green.** near set: exit 0 in 21.6 s; whole suite: exit 0 in 244.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_05` (passes on today's code, fails on G4-05): 

```python
def test_gap_g4_05():
    e = _one(vacated={"AAA": VacatedShares(0.6, 0.0)})
    assert e.modeled_xfp == pytest.approx(124.0 * 1.15) and "vac+15%" in e.flags
```

**Break G4-06** — `src/audible/draft/board.py:201` — vacated flag boundary

```diff
-if vac_factor > 1.05:
+if vac_factor >= 1.05:
```
- **Input.** vacated target share exactly 0.1: factor 1.05.
- **Code as it is.** no `vac` flag.
- **With the break.** flag `vac+5%`. Observed: `AssertionError: assert not ['vac+5%']`
- **The run that stayed green.** near set: exit 0 in 12.0 s; whole suite: exit 0 in 247.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_06` (passes on today's code, fails on G4-06): 

```python
def test_gap_g4_06():
    e = _one(vacated={"AAA": VacatedShares(0.1, 0.0)})     # 1 + 0.5*0.1 = 1.05 exactly
    assert not [f for f in e.flags if f.startswith("vac")]
```

**Break G4-07** — `src/audible/draft/board.py:182` — vacated shares keyed by the CATALOG team, not the current-season roster team

```diff
-vac = vacated.get(teams.get(gsis, ""))
+vac = vacated.get(line.team or "")
```
- **Input.** catalog team `AAA` (stale), this season's roster file `BBB`, BBB lost 20% of the targets.
- **Code as it is.** flag `vac+10%`.
- **With the break.** no flag (looked up under the catalog team). Observed: `AssertionError: assert 'vac+10%' in () + where () = DraftEntry(player_id='w1', name='Made W1', position='WR', eligible_positions=frozenset({'WR'}), team='AAA', `
- **The run that stayed green.** near set: exit 0 in 11.1 s; whole suite: exit 0 in 250.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_07` (passes on today's code, fails on G4-07): 

```python
def test_gap_g4_07():
    # the catalog still says AAA; this season's roster file says BBB, and BBB lost 0.2 of the targets
    e = _one(team="AAA", teams={"00-W1": "BBB"}, vacated={"BBB": VacatedShares(0.2, 0.0)})
    assert "vac+10%" in e.flags
```

**Break G4-08** — `src/audible/draft/board.py:193` — buy-tilt threshold 20 -> 2

```diff
-if gap > 20:
+if gap > 2:
```
- **Input.** opportunity view 10 points above consensus.
- **Code as it is.** no flag.
- **With the break.** flag `opp+10`. Observed: `AssertionError: assert not ['opp+10']`
- **The run that stayed green.** near set: exit 0 in 17.7 s; whole suite: exit 0 in 235.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_08` (passes on today's code, fails on G4-08): 

```python
def test_gap_g4_08():
    e = _one(comp={"rec": 60.0, "rec_yd": 800.0, "rec_td": 4.0})      # +10 over consensus
    assert not [f for f in e.flags if f.startswith("opp")]
```

**Break G4-09** — `src/audible/draft/board.py:195` — sell-tilt threshold sign

```diff
-elif gap < -20:
+elif gap < 20:
```
- **Input.** opportunity view 10 points below consensus.
- **Code as it is.** no flag.
- **With the break.** flag `opp-10`. Observed: `AssertionError: assert not ['opp-10']`
- **The run that stayed green.** near set: exit 0 in 12.5 s; whole suite: exit 0 in 246.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_09` (passes on today's code, fails on G4-09): 

```python
def test_gap_g4_09():
    e = _one(comp={"rec": 60.0, "rec_yd": 600.0, "rec_td": 4.0})      # -10 under consensus
    assert not [f for f in e.flags if f.startswith("opp")]
```

**Break G4-10** — `src/audible/draft/board.py:197` — riser boundary

```diff
-if traj_factor > 1.10:
+if traj_factor >= 1.10:
```
- **Input.** trajectory factor exactly 1.10 (recent mean 5.5 vs season mean 5.0).
- **Code as it is.** no `riser`.
- **With the break.** `riser`. Observed: `AssertionError: assert 'riser' not in ('riser',) + where ('riser',) = DraftEntry(player_id='w1', name='Made W1', position='WR', eligible_positions=frozenset({'W`
- **The run that stayed green.** near set: exit 0 in 11.6 s; whole suite: exit 0 in 246.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_10` (passes on today's code, fails on G4-10): 

```python
def test_gap_g4_10():
    assert "riser" not in _one(traj=TrajInfo(1.10, 5.5, 5.0)).flags
```

**Break G4-11** — `src/audible/draft/board.py:199` — faller threshold 0.90 -> 0.99

```diff
-elif traj_factor < 0.90:
+elif traj_factor < 0.99:
```
- **Input.** trajectory factor 0.95 (4.75 vs 5.0).
- **Code as it is.** no `faller`.
- **With the break.** `faller`. Observed: `AssertionError: assert 'faller' not in ('faller',) + where ('faller',) = DraftEntry(player_id='w1', name='Made W1', position='WR', eligible_positions=frozenset(`
- **The run that stayed green.** near set: exit 0 in 20.6 s; whole suite: exit 0 in 239.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_11` (passes on today's code, fails on G4-11): 

```python
def test_gap_g4_11():
    assert "faller" not in _one(traj=TrajInfo(0.95, 4.75, 5.0)).flags
```

**Break G4-12** — `src/audible/draft/board.py:401` — deviation boundary

```diff
-deviation=abs(opp_rank[pid] - consensus_rank[pid]) > DEVIATION_BAND
+deviation=abs(opp_rank[pid] - consensus_rank[pid]) >= DEVIATION_BAND
```
- **Input.** consensus rank 1, opportunity rank 19: a gap of exactly 18 = DEVIATION_BAND.
- **Code as it is.** `deviation=False`.
- **With the break.** `deviation=True`. Observed: `AssertionError: assert ((1, 19) == (1, 19)`
- **The run that stayed green.** near set: exit 0 in 11.5 s; whole suite: exit 0 in 248.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_12` (passes on today's code, fails on G4-12): 

```python
def test_gap_g4_12():
    e = _dev_board(112.0)                  # fillers above 112: #0..#17 -> opportunity rank 19
    assert (e.consensus_rank, e.opp_rank) == (1, 19) and e.deviation is False
```

**Break G5-10** — `src/audible/draft/board.py:112` — deviation band 18 -> 8

```diff
-DEVIATION_BAND = 18
+DEVIATION_BAND = 8
```
- **Input.** consensus rank 1, opportunity rank 11: a gap of 10.
- **Code as it is.** `deviation=False`.
- **With the break.** `deviation=True` (band 8). Observed: `AssertionError: assert ((1, 11) == (1, 11)`
- **The run that stayed green.** near set: exit 0 in 26.9 s; whole suite: exit 0 in 258.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_10` (passes on today's code, fails on G5-10): 

```python
def test_gap_g5_10():
    from audible.draft.board import OpportunityXfp
    fill = [RawPlayerLine(f"f{i:02d}", f"F{i}", "WR", frozenset({"WR"}), "AAA",
                          stats={"rec_yd": (200.0 - 5 * i) * 10}, years_exp=4) for i in range(30)]
    x = RawPlayerLine("x", "X", "WR", frozenset({"WR"}), "AAA", stats={"rec_yd": 3000.0}, years_exp=4)
    b = build_board_from_lines(CFG, fill + [x], gsis_by_id={"x": "00-X"},
                               opp={"00-X": OpportunityXfp("00-X", 17, {"rec_yd": 1520.0})})
    e = {e.player_id: e for e in b.entries}["x"]
    assert (e.consensus_rank, e.opp_rank) == (1, 11) and e.deviation is False
```

**Break G4-14** — `src/audible/draft/board.py:163` — second-year players treated as rookies (no opportunity view)

```diff
-    if line.years_exp == 0:
+    if line.years_exp <= 1:
```
- **Input.** a second-year WR (`years_exp=1`) with a full opportunity row.
- **Code as it is.** model `consensus`, modeled_xfp 124.0.
- **With the break.** model `rookie`, modeled 0.0, no flags, draft-capital branch. Observed: `AssertionError: assert ('rookie' == 'consensus'`
- **The run that stayed green.** near set: exit 0 in 12.9 s; whole suite: exit 0 in 245.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_14` (passes on today's code, fails on G4-14): 

```python
def test_gap_g4_14():
    e = _one(years_exp=1)
    assert e.model == "consensus" and e.modeled_xfp == pytest.approx(124.0)
```

**Break G4-31** — `src/audible/draft/signals.py:175` — recent games taken in row order, not week order

```diff
-pl.col("opp").sort_by("week").tail(recent_games).mean()
+pl.col("opp").tail(recent_games).mean()
```
- **Input.** weekly rows written week 17 first (targets = week number).
- **Code as it is.** recent mean 14.5, factor 1.2 (riser).
- **With the break.** recent mean 3.5, factor 0.8 (faller). Observed: `assert (3.5 == 14.5 ± 1.5e-05`
- **The run that stayed green.** near set: exit 0 in 10.2 s; whole suite: exit 0 in 253.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_31` (passes on today's code, fails on G4-31): 

```python
def test_gap_g4_31(monkeypatch):
    rows = [("00-W", w, w) for w in range(17, 0, -1)]      # the file lists week 17 first
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    t = signals.trajectory_factors(2025)["00-W"]
    assert t.recent_mean == pytest.approx(14.5) and t.factor == pytest.approx(1.2)
```

**Break G4-34** — `src/audible/draft/signals.py:178` — upper bound doubled

```diff
-    lo, hi = 1.0 - bound, 1.0 + bound
+    lo, hi = 1.0 - bound, 1.0 + 2 * bound
```
- **Input.** recent/season ratio 1.61.
- **Code as it is.** factor capped at 1.2.
- **With the break.** factor capped at 1.4 (upper bound doubled). Observed: `assert 1.4 == 1.2 ± 1.2e-06`
- **The run that stayed green.** near set: exit 0 in 10.9 s; whole suite: exit 0 in 231.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g4_34` (passes on today's code, fails on G4-34): 

```python
def test_gap_g4_34(monkeypatch):
    rows = [("00-W", w, w) for w in range(1, 18)]          # recent/season = 14.5/9 = 1.61 -> capped
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    assert signals.trajectory_factors(2025)["00-W"].factor == pytest.approx(1.2)
```

### F-09. Ties are ordered by the feed, not by id: wrong report

**Who notices, when.** The documented rule is 'player id breaks every tie, so the feed's row order moves nothing'. Four of the five places that apply it have no test (ADP rank ties are the one that does: it failed G5-03 in the whole suite). With the break the same inputs give a different order depending on how the source lists them, so a replay of a past draft does not reproduce and `vorp_rank`, scarcity rank or `consensus_rank` of two equal players can swap between two builds.

**Break G2-01** — `src/audible/value/replacement.py:51` — ranking tie-break by player id dropped (input order decides ties)

```diff
-return sorted(players, key=lambda p: (-p.points, p.player_id))
+return sorted(players, key=lambda p: -p.points)
```
- **Input.** two QBs projected 300.0 exactly, one QB slot, feed order q2, q1.
- **Code as it is.** starter {q1}.
- **With the break.** starter {q2}; flips with the feed order. Observed: `AssertionError: assert {'q2'} == {'q1'}`
- **The run that stayed green.** near set: exit 0 in 8.0 s; whole suite: exit 0 in 232.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_01` (passes on today's code, fails on G2-01): 

```python
def test_gap_g2_01(order):
    pool = [_p(i, "QB", 300.0) for i in order]
    assert assign_starters(pool, QB1) == {"q1"}
```

**Break G2-12** — `src/audible/value/replacement.py:211` — VORP order tie-break by id dropped

```diff
-entries.sort(key=lambda e: (-e.vorp, e.projection.player_id))
+entries.sort(key=lambda e: -e.vorp)
```
- **Input.** two QBs of equal VORP, feed order q2, q1.
- **Code as it is.** [q1, q2, q3].
- **With the break.** [q2, q1, q3]. Observed: `AssertionError: assert ['q2', 'q1', 'q3'] == ['q1', 'q2', 'q3']`
- **The run that stayed green.** near set: exit 0 in 11.8 s; whole suite: exit 0 in 241.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_12` (passes on today's code, fails on G2-12): 

```python
def test_gap_g2_12(order):
    pool = [_p(i, "QB", 300.0) for i in order] + [_p("q3", "QB", 250.0)]
    entries, _ = compute_vorp(pool, QB1)
    assert [e.projection.player_id for e in entries] == ["q1", "q2", "q3"]
```

**Break G2-20** — `src/audible/value/scarcity.py:30` — VONA order tie-break dropped

```diff
-ranked.sort(key=lambda p: (-p.points, p.player_id))
+ranked.sort(key=lambda p: -p.points)
```
- **Input.** QBs b, a (300.0 each) and c (250.0), window 1.
- **Code as it is.** {a: 0, b: 50, c: 0}.
- **With the break.** {a: 50, b: 0, c: 0}: which of two equal players gets the 50 depends on the feed. Observed: `AssertionError: assert {'b': 0.0, 'a...0.0, 'c': 0.0} == {'a': 0.0, 'b...0.0, 'c': 0.0}`
- **The run that stayed green.** near set: exit 0 in 7.8 s; whole suite: exit 0 in 248.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_20` (passes on today's code, fails on G2-20): 

```python
def test_gap_g2_20():
    pool = [_p("b", "QB", 300.0), _p("a", "QB", 300.0), _p("c", "QB", 250.0)]
    assert scarcity_values(pool, QB1, window=1) == {"a": 0.0, "b": 50.0, "c": 0.0}
```

**Break G5-07** — `src/audible/draft/board.py:355` — scarcity rank tie by input order

```diff
-sorted(scarcity.items(), key=lambda kv: (-kv[1], kv[0]))
+sorted(scarcity.items(), key=lambda kv: -kv[1])
```
- **Input.** a QB pair and a WR pair with the same two scarcity values, QBs fed first.
- **Code as it is.** scarcity ranks a=1, z=2, b=3, y=4.
- **With the break.** z=1, a=2, y=3, b=4. Observed: `assert [2, 1, 4, 3] == [1, 2, 3, 4]`
- **The run that stayed green.** near set: exit 0 in 27.6 s; whole suite: exit 0 in 256.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_07` (passes on today's code, fails on G5-07): 

```python
def test_gap_g5_07():
    # a QB pair and a WR pair with the same two scarcity values; the feed lists the QBs first
    by = _by([_wr("z", "QB", 1000.0), _wr("y", "QB", 600.0), _wr("a", "WR", 1000.0), _wr("b", "WR", 600.0)])
    assert [by[k].scarcity_rank for k in ("a", "z", "b", "y")] == [1, 2, 3, 4]
```

**Break G5-08** — `src/audible/draft/board.py:372` — consensus/opp rank tie by input order

```diff
-for i, (pid, _) in enumerate(sorted(score.items(), key=lambda kv: (-kv[1], kv[0])))
+for i, (pid, _) in enumerate(sorted(score.items(), key=lambda kv: -kv[1]))
```
- **Input.** two identical receivers fed w2, w1.
- **Code as it is.** `consensus_rank` w1=1, w2=2.
- **With the break.** w1=2, w2=1. Observed: `AssertionError: assert (2 == 1) + where 2 = DraftEntry(player_id='w1', name='Made w1', position='WR', eligible_positions=frozenset({'WR'}), team='AAA', model='c`
- **The run that stayed green.** near set: exit 0 in 29.0 s; whole suite: exit 0 in 255.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_08` (passes on today's code, fails on G5-08): 

```python
def test_gap_g5_08():
    by = _by([_wr("w2"), _wr("w1")])               # identical lines, fed in reverse id order
    assert by["w1"].consensus_rank == 1 and by["w2"].consensus_rank == 2
```

### F-10. Below-replacement VORP and two-position players: wrong report

**Who notices, when.** G2-11: VORP is clamped at zero in the break, so the board's `vorp` column and its order below replacement are wrong (they print 0.0 for -100 and -150); the CSV `vorp` column carries it. G2-16: a player eligible at two offensive positions is placed on his primary position only, which moves a replacement level (RB 150.0 becomes 190.0) and with it every VORP at that position.

**Break G2-11** — `src/audible/value/replacement.py:206` — VORP clamped at zero: everyone below replacement ties

```diff
-vorp=p.points - levels[p.primary_position].points,
+vorp=max(0.0, p.points - levels[p.primary_position].points),
```
- **Input.** QB1 300, QB2 200 (replacement), QB3 100, QB4 50.
- **Code as it is.** VORP 100 / 0 / -100 / -150.
- **With the break.** 100 / 0 / 0 / 0; QB3 and QB4 tie and are ordered by id. Observed: `AssertionError: assert [('q1', 100.0..., ('q4', 0.0)] == [('q1', 100.0...'q4', -150.0)]`
- **The run that stayed green.** near set: exit 0 in 7.4 s; whole suite: exit 0 in 245.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_11` (passes on today's code, fails on G2-11): 

```python
def test_gap_g2_11():
    pool = [_p("q1", "QB", 300.0), _p("q2", "QB", 200.0), _p("q3", "QB", 100.0), _p("q4", "QB", 50.0)]
    entries, levels = compute_vorp(pool, QB1)
    assert levels["QB"].points == 200.0
    assert [(e.projection.player_id, e.vorp) for e in entries] == [
        ("q1", 100.0), ("q2", 0.0), ("q3", -100.0), ("q4", -150.0)]
```

**Break G2-16** — `src/audible/value/replacement.py:72` — slot eligibility read from primary position only (hybrid IDP never uses its second position)

```diff
-if filled[idx] or not (player.eligible_positions & eligible):
+if filled[idx] or not ({player.primary_position} & eligible):
```
- **Input.** two RB/WR hybrids (200, 190), RB 150, WR 100, slots RB and WR.
- **Code as it is.** RB replacement 150.0.
- **With the break.** RB replacement 190.0 (the hybrid cannot take the WR slot). Observed: `AssertionError: assert 190.0 == 150.0 + where 190.0 = ReplacementLevel(position='RB', points=190.0, starters_used=1, rostered=1, replacement_rank=2).points`
- **The run that stayed green.** near set: exit 0 in 11.9 s; whole suite: exit 0 in 236.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_16` (passes on today's code, fails on G2-16): 

```python
def test_gap_g2_16():
    cfg = _cfg(["RB", "WR"], {"RB": ["RB"], "WR": ["WR"]})
    pool = [_p("r1", "RB", 200.0, {"RB", "WR"}), _p("r3", "RB", 190.0, {"RB", "WR"}),
            _p("r2", "RB", 150.0), _p("w1", "WR", 100.0)]
    assert replacement_levels(pool, cfg)["RB"].points == 150.0
```

### F-11. The IDP projection model used by the backtest: wrong report

**Who notices, when.** `idp_projection` feeds only the backtest (`backtest/harness.py:67`), not the board, so Eric would see it in a backtest verdict for League A's IDP, which is what chose VORP over scarcity. The stickiness table, the games threshold, the games divisor and the mean's own threshold are pinned by nothing.

**Break G2-22** — `src/audible/idp.py:115` — a player with exactly 6 games dropped

```diff
-if p.gp < min_games or p.position not in STICKINESS_WEIGHTS:
+if p.gp <= min_games or p.position not in STICKINESS_WEIGHTS:
```
- **Input.** an LB with exactly 6 games, `idp_projection` default `min_games=6`.
- **Code as it is.** projected.
- **With the break.** dropped. Observed: `AssertionError: assert 'p' in {} + where {} = idp_projection({'p': PlayerIdp(player_id='p', position='LB', gp=6, snaps=0.0, stats={'idp_tkl_solo': 60.0, 'gp': 6`
- **The run that stayed green.** near set: exit 0 in 10.9 s; whole suite: exit 0 in 244.6 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_22` (passes on today's code, fails on G2-22): 

```python
def test_gap_g2_22(sleeper_config):
    assert "p" in idp_projection({"p": _lb("p", 6, 60)}, sleeper_config)
```

**Break G2-24** — `src/audible/idp.py:98` — positional mean divides by 17 not games played

```diff
-stat: sum(p.stats.get(stat, 0.0) / p.gp for p in players) / len(players)
+stat: sum(p.stats.get(stat, 0.0) / EXPECTED_GAMES for p in players) / len(players)
```
- **Input.** two LBs at 10 solo tackles a game (17 games and 6 games).
- **Code as it is.** 170.0 projected points.
- **With the break.** 154.05 (mean divided by 17 games, not by games played). Observed: `assert 154.05 == 170.0 ± 1.7e-04`
- **The run that stayed green.** near set: exit 0 in 7.4 s; whole suite: exit 0 in 250.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_24` (passes on today's code, fails on G2-24): 

```python
def test_gap_g2_24(sleeper_config):
    out = idp_projection({"p1": _lb("p1", 17, 170), "p2": _lb("p2", 6, 60)}, sleeper_config)
    assert out["p1"] == pytest.approx(170.0)
```

**Break G2-25** — `src/audible/idp.py:32` — LB solo-tackle stickiness digits swapped 0.71 -> 0.17

```diff
-"idp_tkl_solo": 0.71, "idp_tkl_ast": 0.71, "idp_tkl_loss": 0.50,
+"idp_tkl_solo": 0.17, "idp_tkl_ast": 0.71, "idp_tkl_loss": 0.50,
```
- **Input.** LB 20 tackles a game and LB 0, mean 10.
- **Code as it is.** (0.71x20 + 0.29x10) x 17 = 290.7.
- **With the break.** 198.9 (stickiness digits swapped to 0.17). Observed: `assert 198.89999999999998 == 290.7 ± 2.9e-04`
- **The run that stayed green.** near set: exit 0 in 10.5 s; whole suite: exit 0 in 251.6 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_25` (passes on today's code, fails on G2-25): 

```python
def test_gap_g2_25(sleeper_config):
    out = idp_projection({"p1": _lb("p1", 17, 340), "p2": _lb("p2", 17, 0)}, sleeper_config)
    assert out["p1"] == pytest.approx((0.71 * 20 + 0.29 * 10) * 17)
```

**Break G2-26** — `src/audible/idp.py:94` — positional mean excludes 6-game players

```diff
-if p.position == pos and p.gp >= min_games]
+if p.position == pos and p.gp > min_games]
```
- **Input.** an LB with 6 games and one with 17 games.
- **Code as it is.** 194.65 (mean 15 over both).
- **With the break.** 219.3 (the 6-game player left out of the mean). Observed: `assert 219.3 == 194.64999999999998 ± 1.9e-04`
- **The run that stayed green.** near set: exit 0 in 7.4 s; whole suite: exit 0 in 249.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g2_26` (passes on today's code, fails on G2-26): 

```python
def test_gap_g2_26(sleeper_config):
    out = idp_projection({"p1": _lb("p1", 6, 60), "p2": _lb("p2", 17, 340)}, sleeper_config)
    assert out["p1"] == pytest.approx((0.71 * 10 + 0.29 * 15) * 17)
```

### F-12. `value` and `vorp_rank`: ADP 0.0 and the base of the rank: wrong report

**Who notices, when.** G5-09: a board whose best player is `vorp_rank` 0 reads 'board #0' in The Call and prints rank 0 in the cheat sheet (the pinned boards are read from files, so no test builds a board and looks at rank 1). G5-02: an ADP of 0.0 becomes the best ADP rank and shifts every `value` below it by one.

**Break G5-02** — `src/audible/draft/board.py:118` — ADP 0.0 read as a real ADP (rank 1)

```diff
-if value is None or value <= 0 or value >= _ADP_UNDRAFTED:
+if value is None or value < 0 or value >= _ADP_UNDRAFTED:
```
- **Input.** a receiver whose ADP is 0.0.
- **Code as it is.** `adp` None (not drafted).
- **With the break.** `adp` 0.0, ADP rank 1. Observed: `AssertionError: assert 0.0 is None + where 0.0 = DraftEntry(player_id='a', name='Made a', position='WR', eligible_positions=frozenset({'WR'}), team='AAA', model`
- **The run that stayed green.** near set: exit 0 in 34.9 s; whole suite: exit 0 in 242.3 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_02` (passes on today's code, fails on G5-02): 

```python
def test_gap_g5_02():
    assert _by([_wr("a", adp=0.0), _wr("b", adp=30.0, rec_yd=900.0)])["a"].adp is None
```

**Break G5-09** — `src/audible/draft/board.py:347` — VORP rank starts at 0

```diff
-vorp_rank = {e.projection.player_id: i + 1 for i, e in enumerate(vorp_entries)}
+vorp_rank = {e.projection.player_id: i for i, e in enumerate(vorp_entries)}
```
- **Input.** any board.
- **Code as it is.** `vorp_rank` of the best player is 1.
- **With the break.** 0. Observed: `assert 0 == 1 + where 0 = min(<generator object test_gap_g5_09.<locals>.<genexpr> at 0x7f8769bf47c0>)`
- **The run that stayed green.** near set: exit 0 in 28.8 s; whole suite: exit 0 in 254.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_09` (passes on today's code, fails on G5-09): 

```python
def test_gap_g5_09():
    assert min(e.vorp_rank for e in build_board_from_lines(CFG, [_wr("a"), _wr("b", rec_yd=900.0)]).entries) == 1
```

### F-13. Cheat sheet: target and reach lines, and tiers: wrong report

**Who notices, when.** The tests keep the target rule in one place but never put a player on the boundary (+12, -12, ADP rank 200), and no test has a flat position or a long tail. The printed sheet's colours, header count and CSV tag then differ from the rule in the file, and its tiers (drawn from the average step over the top 48) are cut from the wrong average. Eric notices at the printout, in the room.

**Break G5-11** — `src/audible/draft/cheatsheet.py:24` — target threshold 12 -> 14

```diff
-TARGET = 12
+TARGET = 14
```
- **Input.** a player with value +12, ADP rank 50: CSV `target` column.
- **Code as it is.** `TARGET`.
- **With the break.** blank (threshold 14). Observed: `AssertionError: assert '' == 'TARGET'`
- **The run that stayed green.** near set: exit 0 in 28.3 s; whole suite: exit 0 in 256.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_11` (passes on today's code, fails on G5-11): 

```python
def test_gap_g5_11(): assert _csv_row(_entry(12))["target"] == "TARGET"
```

**Break G5-12** — `src/audible/draft/cheatsheet.py:77` — exactly +12 is not a counted target

```diff
-        (entry.value or 0) >= TARGET
+        (entry.value or 0) > TARGET
```
- **Input.** value exactly +12, ADP rank 50: `is_counted_target`.
- **Code as it is.** True.
- **With the break.** False; the header and the command count one fewer. Observed: `AssertionError: assert False + where False = is_counted_target(DraftEntry(player_id='a', name='Made a', position='WR', eligible_positions=frozenset({'WR'}), tea`
- **The run that stayed green.** near set: exit 0 in 28.6 s; whole suite: exit 0 in 254.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_12` (passes on today's code, fails on G5-12): 

```python
def test_gap_g5_12(): assert is_counted_target(_entry(12))
```

**Break G5-13** — `src/audible/draft/cheatsheet.py:79` — a target at ADP rank exactly 200 not counted

```diff
-        and entry.adp_rank <= TARGET_ADP_RANK
+        and entry.adp_rank < TARGET_ADP_RANK
```
- **Input.** value +15, ADP rank exactly 200.
- **Code as it is.** True.
- **With the break.** False. Observed: `AssertionError: assert False + where False = is_counted_target(DraftEntry(player_id='a', name='Made a', position='WR', eligible_positions=frozenset({'WR'}), tea`
- **The run that stayed green.** near set: exit 0 in 26.7 s; whole suite: exit 0 in 259.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_13` (passes on today's code, fails on G5-13): 

```python
def test_gap_g5_13(): assert is_counted_target(_entry(15, adp_rank=200))
```

**Break G5-14** — `src/audible/draft/cheatsheet.py:86` — drafted-range count excludes rank 200

```diff
-        e for e in entries if e.adp_rank is not None and e.adp_rank <= TARGET_ADP_RANK
+        e for e in entries if e.adp_rank is not None and e.adp_rank < TARGET_ADP_RANK
```
- **Input.** `targets_line` with one +15 player at ADP rank 200.
- **Code as it is.** `1 targets within ADP top-200 (of 1 drafted-range players)`.
- **With the break.** `0 targets ... (of 0 ...)`. Observed: `AssertionError: assert '0 targets wi...ange players)' == '1 targets wi...ange players)'`
- **The run that stayed green.** near set: exit 0 in 30.2 s; whole suite: exit 0 in 258.6 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_14` (passes on today's code, fails on G5-14): 

```python
def test_gap_g5_14(): assert targets_line([_entry(15, adp_rank=200)]) == "1 targets within ADP top-200 (of 1 drafted-range players)"
```

**Break G5-15** — `src/audible/draft/cheatsheet.py:161` — CSV reach tag boundary

```diff
-tag = "TARGET" if (e.value or 0) >= TARGET else "REACH" if (e.value or 0) <= REACH else ""
+tag = "TARGET" if (e.value or 0) >= TARGET else "REACH" if (e.value or 0) < REACH else ""
```
- **Input.** value exactly -12: CSV `target` column.
- **Code as it is.** `REACH`.
- **With the break.** blank. Observed: `AssertionError: assert '' == 'REACH'`
- **The run that stayed green.** near set: exit 0 in 29.6 s; whole suite: exit 0 in 257.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_15` (passes on today's code, fails on G5-15): 

```python
def test_gap_g5_15(): assert _csv_row(_entry(-12))["target"] == "REACH"
```

**Break G5-16** — `src/audible/draft/cheatsheet.py:194` — HTML reach colour boundary

```diff
-    if v <= REACH:
+    if v < REACH:
```
- **Input.** value exactly -12: HTML row class.
- **Code as it is.** `reach`.
- **With the break.** empty. Observed: `AssertionError: assert '' == 'reach'`
- **The run that stayed green.** near set: exit 0 in 27.3 s; whole suite: exit 0 in 255.0 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_16` (passes on today's code, fails on G5-16): 

```python
def test_gap_g5_16(): assert _row_class(_entry(-12)) == "reach"
```

**Break G5-17** — `src/audible/draft/cheatsheet.py:192` — HTML target colour boundary

```diff
-    if v >= TARGET:
+    if v > TARGET:
```
- **Input.** value exactly +12: HTML row class.
- **Code as it is.** `target`.
- **With the break.** empty. Observed: `AssertionError: assert '' == 'target'`
- **The run that stayed green.** near set: exit 0 in 29.1 s; whole suite: exit 0 in 252.6 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_17` (passes on today's code, fails on G5-17): 

```python
def test_gap_g5_17(): assert _row_class(_entry(12)) == "target"
```

**Break G5-18** — `src/audible/draft/cheatsheet.py:68` — tier break on a gap exactly at the threshold

```diff
-        if i < depth and (points[i - 1] - points[i]) > threshold:
+        if i < depth and (points[i - 1] - points[i]) >= threshold:
```
- **Input.** points 100..93 then 85 (one drop of exactly 8.0, the noise floor).
- **Code as it is.** one tier.
- **With the break.** a second tier starts at 85. Observed: `assert [1, 1, 1, 1, 1, 1, ...] == [1, 1, 1, 1, 1, 1, ...]`
- **The run that stayed green.** near set: exit 0 in 28.6 s; whole suite: exit 0 in 254.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_18` (passes on today's code, fails on G5-18): 

```python
def test_gap_g5_18():
    pts = [100, 99, 98, 97, 96, 95, 94, 93, 85]        # one drop of exactly 8.0 = the noise floor
    assert compute_tiers([float(p) for p in pts]) == [1] * 9
```

**Break G5-19** — `src/audible/draft/cheatsheet.py:63` — tier noise floor min_gap dropped

```diff
-    threshold = max(min_gap, gap_factor * avg)
+    threshold = gap_factor * avg
```
- **Input.** a flat position, 10.0, 9.5, 9.0, 8.5, 8.0, 7.0, 6.5 (K or D/ST scale).
- **Code as it is.** one tier.
- **With the break.** a second tier at 7.0 (a 1.0 step). Observed: `assert [1, 1, 1, 1, 1, 2, ...] == [1, 1, 1, 1, 1, 1, ...]`
- **The run that stayed green.** near set: exit 0 in 27.1 s; whole suite: exit 0 in 253.5 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_19` (passes on today's code, fails on G5-19): 

```python
def test_gap_g5_19():
    kicker = [10.0, 9.5, 9.0, 8.5, 8.0, 7.0, 6.5]      # a flat position: one 1.0 step among 0.5s
    assert compute_tiers(kicker) == [1] * 7
```

**Break G5-20** — `src/audible/draft/cheatsheet.py:68` — tiers keep cutting at index depth (off by one)

```diff
-        if i < depth and (points[i - 1]
+        if i <= depth and (points[i - 1]
```
- **Input.** 50 players, a 453-point cliff behind the 48th.
- **Code as it is.** players 49 and 50 stay in the last tier (1).
- **With the break.** a new tier (2) opens at the 49th. Observed: `assert [2, 2] == [1, 1]`
- **The run that stayed green.** near set: exit 0 in 30.4 s; whole suite: exit 0 in 244.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g5_20` (passes on today's code, fails on G5-20): 

```python
def test_gap_g5_20():
    pts = [1000.0 - i for i in range(48)] + [500.0, 499.0]   # a 453-point cliff behind the 48th
    assert compute_tiers(pts, depth=48)[48:] == [1, 1]
```

**Break G7-29** — `src/audible/draft/cheatsheet.py:60` — tier average gap taken over all players, not the top 48

```diff
-    head = points[:depth]
+    head = points
```
- **Input.** 48 players 10 apart, one 12-point step at the 6th, then a 150-player tail 0.1 apart.
- **Code as it is.** one tier.
- **With the break.** tier 2 opens at the 12-point step: the tail lowers the cliff bar. Observed: `assert [1, 2, 3, 4, 5, 6, ...] == [1, 1, 1, 1, 1, 1, ...]`
- **The run that stayed green.** near set: exit 0 in 17.1 s; whole suite: exit 0 in 205.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_29` (passes on today's code, fails on G7-29): 

```python
def test_gap_g7_29():
    # 48 players 10 points apart with one 12-point step at the 6th, then a 150-player tail
    head = [1000.0 - 10 * i - (2 if i >= 5 else 0) for i in range(48)]
    tail = [head[-1] - 0.1 * (j + 1) for j in range(150)]
    assert compute_tiers(head + tail) == [1] * 198
```

### F-14. Cheat sheet: CSV columns and the table text: wrong report

**Who notices, when.** G7-11 swaps the VORP and scarcity values under each other's header; G7-13 prints value 0 as blank (reads as unpriced); G7-12 numbers the CSV from 0; G7-14 and G7-27 lose the `+` and the tier number in the overall table; G7-02/03 print 39 or 41 rows a position; G7-08/09 miscount or mis-pluralise the 'not shown' row. The existing tests check headings and that rows exist, not these values.

**Break G7-11** — `src/audible/draft/cheatsheet.py:164` — CSV vorp and scarcity columns swapped

```diff
-            f"{e.points:.1f}", cs.value_metric, f"{e.vorp:.1f}", f"{e.scarcity:.1f}",
+            f"{e.points:.1f}", cs.value_metric, f"{e.scarcity:.1f}", f"{e.vorp:.1f}",
```
- **Input.** an entry with VORP 50.0 and scarcity 30.0: CSV row.
- **Code as it is.** vorp 50.0, scarcity 30.0.
- **With the break.** vorp 30.0, scarcity 50.0 under the other's header. Observed: `AssertionError: assert ('30.0', '50.0') == ('50.0', '30.0')`
- **The run that stayed green.** near set: exit 0 in 17.6 s; whole suite: exit 0 in 247.4 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_11` (passes on today's code, fails on G7-11): 

```python
def test_gap_g7_11():
    row = list(csv.DictReader(io.StringIO(render_csv(_sheet([_e("a", vorp=50.0, scar=30.0)])))))[0]
    assert (row["vorp"], row["scarcity"]) == ("50.0", "30.0")
```

**Break G7-12** — `src/audible/draft/cheatsheet.py:160` — CSV overall rank starts at 0

```diff
-    for i, e in enumerate(cs.overall, 1):
+    for i, e in enumerate(cs.overall, 0):
```
- **Input.** CSV, first row.
- **Code as it is.** `overall` 1.
- **With the break.** 0. Observed: `AssertionError: assert '0' == '1'`
- **The run that stayed green.** near set: exit 0 in 16.5 s; whole suite: exit 0 in 240.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_12` (passes on today's code, fails on G7-12): 

```python
def test_gap_g7_12():
    row = list(csv.DictReader(io.StringIO(render_csv(_sheet([_e("a")])))))[0]
    assert row["overall"] == "1"
```

**Break G7-13** — `src/audible/draft/cheatsheet.py:165` — CSV: a value of 0 printed blank

```diff
-            f"{e.adp:.0f}" if e.adp is not None else "", e.value if e.value is not None else "",
+            f"{e.adp:.0f}" if e.adp else "", e.value if e.value else "",
```
- **Input.** a player with value 0 and ADP rank 100: CSV `value`.
- **Code as it is.** `0`.
- **With the break.** blank (reads as unpriced). Observed: `AssertionError: assert '' == '0'`
- **The run that stayed green.** near set: exit 0 in 17.1 s; whole suite: exit 0 in 241.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_13` (passes on today's code, fails on G7-13): 

```python
def test_gap_g7_13():
    row = list(csv.DictReader(io.StringIO(render_csv(_sheet([_e("a", value=0, adp_rank=100)])))))[0]
    assert row["value"] == "0"
```

**Break G7-14** — `src/audible/draft/cheatsheet.py:236` — overall table drops the + sign on values

```diff
-        val = f"{e.value:+d}" if e.value is not None else "-"
+        val = f"{e.value:d}" if e.value is not None else "-"
```
- **Input.** overall table, a player with value +5.
- **Code as it is.** `+5`.
- **With the break.** `5`. Observed: `(output names the league)`
- **The run that stayed green.** near set: exit 0 in 14.8 s; whole suite: exit 0 in 222.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_14` (passes on today's code, fails on G7-14): 

```python
def test_gap_g7_14():
    html = render_html(_sheet([_e("a", value=5, adp_rank=100)]))
    assert ">+5<" in html.split("By position")[0]
```

**Break G7-27** — `src/audible/draft/cheatsheet.py:232` — overall table loses the position tier

```diff
-    tier_of = {tp.entry.player_id: tp.tier for tps in cs.by_position.values() for tp in tps}
+    tier_of = {}
```
- **Input.** overall table, a QB in tier 1.
- **Code as it is.** pos cell `QB1`.
- **With the break.** `QB`. Observed: `(output names the league)`
- **The run that stayed green.** near set: exit 0 in 22.9 s; whole suite: exit 0 in 237.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_27` (passes on today's code, fails on G7-27): 

```python
def test_gap_g7_27():
    html = render_html(_sheet([_e("a")]))
    assert "<td>QB1</td>" in html.split("By position")[0]
```

**Break G7-02** — `src/audible/draft/cheatsheet.py:28` — position table one row short

```diff
-POSITION_ROWS = 40
+POSITION_ROWS = 39
```
- **Input.** a position of 60 players, no ADP.
- **Code as it is.** 40 shown.
- **With the break.** 39 shown. Observed: `AssertionError: assert 39 == 40 + where 39 = sum([True, True, True, True, True, True, ...])`
- **The run that stayed green.** near set: exit 0 in 18.7 s; whole suite: exit 0 in 259.7 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_02` (passes on today's code, fails on G7-02): 

```python
def test_gap_g7_02():
    cs = _sheet(_many(60, value=0))
    assert sum(shown_in_position(cs, "QB")) == 40
```

**Break G7-03** — `src/audible/draft/cheatsheet.py:110` — position table one row long

```diff
-        i < POSITION_ROWS
+        i <= POSITION_ROWS
```
- **Input.** the same position.
- **Code as it is.** the 41st player is not printed.
- **With the break.** printed (41 shown). Observed: `assert True is False`
- **The run that stayed green.** near set: exit 0 in 17.5 s; whole suite: exit 0 in 259.3 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_03` (passes on today's code, fails on G7-03): 

```python
def test_gap_g7_03():
    cs = _sheet(_many(60, value=0))
    assert shown_in_position(cs, "QB")[40] is False
```

**Break G7-08** — `src/audible/draft/cheatsheet.py:245` — overall 'not shown' count one short

```diff
-        out.append(_skip_row(len(cs.overall) - len(top), 8))
+        out.append(_skip_row(len(cs.overall) - OVERALL_ROWS - 1, 8))
```
- **Input.** 100 players on the board: overall table.
- **Code as it is.** `20 players not shown`.
- **With the break.** `19 players not shown`. Observed: `(output names the league)`
- **The run that stayed green.** near set: exit 0 in 17.0 s; whole suite: exit 0 in 256.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_08` (passes on today's code, fails on G7-08): 

```python
def test_gap_g7_08():
    html = render_html(_sheet(_many(100, value=0)))
    assert "20 players not shown" in html.split("By position")[0]
```

**Break G7-09** — `src/audible/draft/cheatsheet.py:204` — '1 players not shown'

```diff
-    noun = "player" if n == 1 else "players"
+    noun = "player" if n == 0 else "players"
```
- **Input.** 81 players on the board.
- **Code as it is.** `1 player not shown`.
- **With the break.** `1 players not shown`. Observed: `(output names the league)`
- **The run that stayed green.** near set: exit 0 in 19.2 s; whole suite: exit 0 in 256.3 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g7_09` (passes on today's code, fails on G7-09): 

```python
def test_gap_g7_09():
    html = render_html(_sheet(_many(81, value=0)))
    assert "1 player not shown" in html.split("By position")[0]
```

### F-15. Id joins and usage numbers: wrong report

**Who notices, when.** G6-35 (the board's id-map fallback in `build_board`) and G6-32/39 (the draft-class joins) lose flags and opportunity views for players whose ids the catalog lacks or writes with a blank; G6-12 shows a true zero share as unknown; G6-15 gives the worse depth slot; G6-23 reads 'bye 0' for a player with no team; G6-11 reports a 100% match on an empty list; G6-09 is latent (Sleeper's own ids carry no blanks).

**Break G6-32** — `src/audible/draft/rookies.py:54` — position group ignores Sleeper's own buckets (DE vs DL)

```diff
-    return _DRAFT_EXTRA.get(pos) or POSITION_TO_BUCKET.get(pos, pos)
+    return _DRAFT_EXTRA.get(pos) or pos
```
- **Input.** a rookie DL; the draft table lists him as `DE`.
- **Code as it is.** flags `rookie:idp`, `R1.003`.
- **With the break.** `rookie:idp` only: pick not found. Observed: `AssertionError: assert 'R1.003' in ('rookie:idp',) + where ('rookie:idp',) = DraftEntry(player_id='r1', name='Made Edge', position='DL', eligible_positions=froz`
- **The run that stayed green.** near set: exit 0 in 27.7 s; whole suite: exit 0 in 233.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_32` (passes on today's code, fails on G6-32): 

```python
def test_gap_g6_32():
    cap = DraftCapital(1, 3, "DE", "AAA")
    rook = _line("r1", "DL", name="Made Edge", years_exp=0)
    b = build_board_from_lines(CFG, [rook], dc_by_name={name_key("Made Edge", "DE"): cap})
    assert "R1.003" in b.entries[0].flags
```

**Break G6-35** — `src/audible/draft/board.py:275` — board bypasses the id map fallback (catalog id only)

```diff
-        gsis_by_id={line.player_id: xwalk.resolve(line).gsis_id for line in lines},
+        gsis_by_id={line.player_id: line.ids.get('gsis_id') for line in lines},
```
- **Input.** a WR with no gsis id in the Sleeper catalog; the id map pairs him with 00-W1; `build_board`.
- **Code as it is.** opportunity view built (modeled 124.0).
- **With the break.** no view (0.0): id-map fallback bypassed. Observed: `assert 0.0 == 124.0 ± 1.2e-04`
- **The run that stayed green.** near set: exit 0 in 26.2 s; whole suite: exit 0 in 249.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_35` (passes on today's code, fails on G6-35): 

```python
def test_gap_g6_35(monkeypatch):
    import audible.adapters.sleeper as sl
    import audible.crosswalk as cw
    import audible.draft.board as bd
    lines = [_line("w1", name="Made W1", stats={"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0}),
             _line("q1", "QB"), _line("r1", "RB"), _line("t1", "TE")]
    class FakeSleeper:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raw_player_lines(self, config, season): return lines
    monkeypatch.setattr(sl, "SleeperAdapter", FakeSleeper)
    monkeypatch.setattr(cw.Crosswalk, "from_nflverse", classmethod(lambda cls: cls([{"sleeper_id": "w1", "gsis_id": "00-W1"}])))
    monkeypatch.setattr(bd, "season_opportunity", lambda seasons: {"00-W1": OpportunityXfp("00-W1", 17, {"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0})})
    monkeypatch.setattr(bd, "trajectory_factors", lambda s: {})
    monkeypatch.setattr(bd, "team_vacated_shares", lambda a, b: {})
    monkeypatch.setattr(bd, "current_team_by_gsis", lambda s: {})
    monkeypatch.setattr(bd, "load_draft_capital", lambda s: ({}, {}))
    e = {e.player_id: e for e in bd.build_board(CFG).entries}["w1"]
    assert e.modeled_xfp == pytest.approx(124.0)
```

**Break G6-39** — `src/audible/draft/rookies.py:99` — draft class ids not trimmed

```diff
-        gsis = clean_id(row["gsis_id"])
+        gsis = row["gsis_id"]
```
- **Input.** draft class row with gsis id ' 00-R1' (a blank in front).
- **Code as it is.** keyed `00-R1`.
- **With the break.** keyed ` 00-R1`: the rookie's pick can never be found by his id. Observed: `AssertionError: assert {' 00-R1'} == {'00-R1'}`
- **The run that stayed green.** near set: exit 0 in 42.1 s; whole suite: exit 0 in 259.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_39` (passes on today's code, fails on G6-39): 

```python
def test_gap_g6_39(fake):
    picks = pl.DataFrame({"round": [1], "pick": [3], "position": ["WR"], "team": ["AAA"],
                          "gsis_id": [" 00-R1"], "pfr_player_name": ["Made Rook"]})
    fake(load_draft_picks=lambda seasons: picks)
    by_gsis, _ = load_draft_capital(2026)
    assert set(by_gsis) == {"00-R1"}
```

**Break G6-12** — `src/audible/draft/usage.py:172` — a 0.0 share is dropped (reads as unknown, not zero)

```diff
-                    if val is not None:
+                    if val:
```
- **Input.** a player with a target share and air-yards share of exactly 0.0 all season.
- **Code as it is.** `target_share` 0.0.
- **With the break.** `None`: shown as unknown, not zero. Observed: `AssertionError: assert None == 0.0 + where None = UsageContext(target_share=None, air_yards_share=None, route_participation=None, snap_share=None, depth_slot=No`
- **The run that stayed green.** near set: exit 0 in 33.1 s; whole suite: exit 0 in 225.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_12` (passes on today's code, fails on G6-12): 

```python
def test_gap_g6_12(fake):
    stats = pl.DataFrame({"player_id": ["00-Q"] * 2, "week": [1, 2], "target_share": [0.0, 0.0],
                          "air_yards_share": [0.0, 0.0]})
    fake(load_ff_playerids=lambda: _ids([{"sleeper_id": "9001", "gsis_id": "00-Q", "pfr_id": "QbQb00"}]),
         load_player_stats=lambda s, summary_level: stats)
    assert load_usage(2025, 2026, byes={}).get("9001").target_share == 0.0
```

**Break G6-15** — `src/audible/draft/usage.py:220` — two raw ids that trim to one: the WORSE depth rank wins

```diff
-slots[gsis] = min(slots.get(gsis, (int(rank), str(abb))), (int(rank), str(abb)))
+slots[gsis] = max(slots.get(gsis, (int(rank), str(abb))), (int(rank), str(abb)))
```
- **Input.** depth chart rows ' 00-P' rank 3 and '00-P' rank 1 for one player.
- **Code as it is.** `WR1`.
- **With the break.** `WR3`. Observed: `AssertionError: assert 'WR3' == 'WR1'`
- **The run that stayed green.** near set: exit 0 in 21.8 s; whole suite: exit 0 in 221.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_15` (passes on today's code, fails on G6-15): 

```python
def test_gap_g6_15(fake):
    rows = [("2026-12-17T07:00:00Z", "AAA", " 00-P", "WR", 3), ("2026-12-17T07:00:00Z", "AAA", "00-P", "WR", 1)]
    dc = pl.DataFrame({"dt": [r[0] for r in rows], "team": [r[1] for r in rows], "gsis_id": [r[2] for r in rows],
                       "pos_abb": [r[3] for r in rows], "pos_name": [r[3] for r in rows],
                       "pos_slot": [1] * 2, "pos_rank": [r[4] for r in rows]})
    fake(load_ff_playerids=lambda: _ids([{"sleeper_id": "9401", "gsis_id": "00-P", "pfr_id": "PadPa00"}]),
         load_depth_charts=lambda s: dc)
    assert load_usage(2025, 2026, byes={}).get("9401").depth_slot == "WR1"
```

**Break G6-23** — `src/audible/draft/usage.py:61` — bye of an unknown team reads 0

```diff
-        return self.bye_by_team.get(str(team)) if team else None
+        return self.bye_by_team.get(str(team)) if team else 0
```
- **Input.** `UsageTable.bye(None)` (a free agent, no team).
- **Code as it is.** None.
- **With the break.** 0. Observed: `AssertionError: assert 0 is None + where 0 = bye(None)`
- **The run that stayed green.** near set: exit 0 in 21.4 s; whole suite: exit 0 in 232.8 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_23` (passes on today's code, fails on G6-23): 

```python
def test_gap_g6_23():
    assert UsageTable({}, {"AAA": 5}).bye(None) is None
```

**Break G6-11** — `src/audible/crosswalk.py:94` — match rate of an empty list reads 100%

```diff
-        return len(self.matched) / len(self.resolved) if self.resolved else 0.0
+        return len(self.matched) / len(self.resolved) if self.resolved else 1.0
```
- **Input.** `audible crosswalk` over zero lines.
- **Code as it is.** match rate 0.0.
- **With the break.** 1.0 (100%). Observed: `assert 1.0 == 0.0 + where 1.0 = CrosswalkReport(resolved=[], matched=[], unmatched=[], dropped=0).match_rate`
- **The run that stayed green.** near set: exit 0 in 24.8 s; whole suite: exit 0 in 248.9 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_11` (passes on today's code, fails on G6-11): 

```python
def test_gap_g6_11():
    assert Crosswalk([]).resolve_all([]).match_rate == 0.0
```

**Break G6-09** — `src/audible/crosswalk.py:125` — fallback looks up the untrimmed sleeper id

```diff
-        fallback_gsis = self._by_sleeper.get(clean_id(line.player_id) or "")
+        fallback_gsis = self._by_sleeper.get(line.player_id)
```
- **Input.** an id-map pair 9004 / 00-OK; the line's `player_id` is ' 9004 ' with blanks.
- **Code as it is.** gsis `00-OK`, source ff_playerids.
- **With the break.** unmatched. Observed: `(output names the league)`
- **The run that stayed green.** near set: exit 0 in 22.5 s; whole suite: exit 0 in 255.2 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g6_09` (passes on today's code, fails on G6-09): 

```python
def test_gap_g6_09():
    xw = Crosswalk([{"sleeper_id": "9004", "gsis_id": "00-OK"}])
    assert xw.resolve(_line(" 9004 ")).gsis_id == "00-OK"
```

### F-16. `audible configs` prints the playoff week: cosmetic

**Who notices, when.** The only reader of `playoff_week_start` is this line; its value can change with every test green. Eric would see the wrong week the next time he runs the command.

**Break G3-20** — `leagues/<league A file>.toml:26` — League A playoff start week 16

```diff
-playoff_week_start = 15
+playoff_week_start = 16
```
- **Input.** `audible configs`, League A.
- **Code as it is.** prints `playoffs 6@wk15`.
- **With the break.** prints `playoffs 6@wk16` (file edited to 16) with every test green. Observed: `(output names the league)`
- **The run that stayed green.** near set: exit 0 in 8.4 s; whole suite: exit 0 in 244.1 s (`1639 passed, 147 skipped, 1 xfailed`).
- **Test** `test_gap_g3_20` (passes on today's code, fails on G3-20): 

```python
def test_gap_g3_20(capsys):
    assert cli.main(["configs"]) == 0
    assert "playoffs 6@wk15" in capsys.readouterr().out
```

## `no visible change`: green on the whole suite, and nothing anyone can see

| Break | Where | Break | Reason |
|---|---|---|---|
| G2-03 | `src/audible/value/replacement.py:80` | hybrid DL/LB prefers the slot that is NOT its primary position | League A has one IDP slot (`IDP_FLEX`) that takes DL, LB and DB; League B has none. The break only changes which of two *equal-sized* slots a hybrid DL/LB fills first, and no league file has two such slots a hybrid could take. Compared on 20 shuffled pools per league file (all four): identical digest. |
| G2-19 | `src/audible/value/scarcity.py:23` | explicit window of 0 ignored | `scarcity_values` is called once, in `board.py`, without a window; nobody passes 0. |
| G2-23 | `src/audible/idp.py:125` | IDP scored with base table (no position override) | Only League A has IDP and it has no `scoring_by_position`, so `scoring_for(p)` is `scoring` for every IDP player. Same four-league pool digest as G2-03: identical. |
| G3-24 | `leagues/<league A file>.toml:28` | League A waiver type | `waiver_type` (like `faab_budget`, `trade_deadline_week`) is read nowhere in `src/`: it is data about the league and nothing uses it. |
| G4-25 | `src/audible/draft/signals.py:52` | regular season filter becomes 'not POST' (preseason weeks creep in) | The player-stats `season_type` holds `REG` and `POST` only, so `!= 'POST'` selects the same rows as `== 'REG'` (checked on a REG/POST frame: identical factors). A third value (`PRE`) would differ; none is in the frames read here. Not checked against a live frame. |
| G4-44 | `src/audible/draft/rookies.py:141` | crossover weight at 0 games | `min(1.0, 0/5)` is 0.0, the same as the early return: equal for every game count 0..8. |
| G5-21 | `src/audible/draft/cheatsheet.py:136` | position order rounds points to whole numbers | Every league file uses `value_metric = "vorp"`, in which a position's overall order is already points-descending; rounding the sort key to whole points only reorders players inside one point, and then keeps that order. Position tables of the three pinned boards: identical digest. A scarcity league would show it (none exists). |
| G5-43 | `src/audible/draft/ordering.py:167` | depth index with dedicated 0 (flex-only slots) | `dedicated_slots` is 0 only for positions with no slot of their own (DL, LB, DB in League A); they start in one slot, which returns `UNSTARTABLE_FACTOR` before `depth_index` is read. No position in the four files has two or more startable slots and no dedicated one. |
| G5-47 | `src/audible/draft/ordering.py:294` | undiscounted specialist compare uses negative VORP | `recommendation_order` takes the larger of the clamped score and `effective_score`, and `effective_score` is the clamped base times a factor <= 1 minus the same penalty, so removing the clamp never wins that comparison. 3000 random row sets: identical order. |
| G6-38 | `src/audible/draft/opportunity.py:62` | opportunity ids with null/blank | The only difference is an extra `''` key in the dict `season_opportunity` returns; the board looks ids up after `clean_id`, which never produces `''`. |
| G7-07 | `src/audible/draft/cheatsheet.py:228` | overall header claims 80 shown on a short board | Needs a board of fewer than 80 players; every board has thousands (the three pinned boards, rendered both ways: identical). |
| G7-15 | `src/audible/draft/cheatsheet.py:96` | a board fetched today (0.0 days) says 'unknown' | `oldest_days` is a float age in days, never exactly 0.0 outside a test with frozen time. |
| G7-22 | `src/audible/draft/cheatsheet.py:199` | player names not HTML-escaped | Needs `&`, `<` or `>` in a name; none of the three pinned boards has one (apostrophes print the same escaped or not). Rendered both ways: identical. |
| G7-23 | `src/audible/draft/cheatsheet.py:212` | league name not escaped in title | The league names contain none of `& < > "`; the title is the same text. |
| G7-25 | `src/audible/draft/cheatsheet.py:135` | position tables in board order, tiers read over a non-points list | Within one position the board's order (VORP) and the points order are the same list (VORP is points minus one constant); pinned boards rendered both ways: identical. |
| G7-26 | `src/audible/draft/cheatsheet.py:100` | no empty positions: an empty bold paragraph is still written | `''` and `None` are both false in the only caller (`if empty:`). |
| G7-28 | `src/audible/draft/cheatsheet.py:244` | '0 players not shown' row printed on a board of exactly 80 | Needs a board of exactly 80 players. |

## Every break tried

Columns: id; group; where (line numbers at the reviewed commit); the break; the nearby run; the whole-suite run (only when the nearby run stayed green); what stopped it, if anything.

| id | grp | where | break | near | whole | stopped by |
|---|---|---|---|---|---|---|
| G1-01 | 1 | `src/audible/scoring/engine.py:24` | a negative stat (a QB's -3 rushing yards) scores as positive | green | green | stayed green |
| G1-02 | 1 | `src/audible/config/schema.py:261` | per-position override loses to the base table | red | - | near: test_scoring.py::test_espn_pays_receptions_to_receivers_but_not_backs |
| G1-03 | 1 | `src/audible/config/schema.py:259` | a position not listed falls back to ZERO instead of the base table | red | - | near: test_scoring.py::test_espn_pays_receptions_to_receivers_but_not_backs |
| G1-04 | 1 | `src/audible/config/schema.py:258` | override looked up under a mangled position key | red | - | near: test_scoring.py::test_espn_pays_receptions_to_receivers_but_not_backs |
| G1-05 | 1 | `leagues/<league B file>.toml:62` | League B interception weight halved | green | red | whole: test_espn.py::test_qb_recomputation_matches_espns_own_total |
| G1-06 | 1 | `leagues/<league B file>.toml:78` | League B 50+ yard field goal worth 4 | green | green | stayed green |
| G1-07 | 1 | `leagues/<league B file>.toml:91` | League B D/ST 14-20 points allowed bucket 2 | green | green | stayed green |
| G1-08 | 1 | `leagues/<league B file>.toml:71` | League B fumble lost -1 | green | red | whole: test_espn.py::test_qb_recomputation_matches_espns_own_total |
| G1-09 | 1 | `leagues/<league B file>.toml:60` | League B passing yard unit (0.04 -> 0.004) | green | red | whole: test_espn.py::test_qb_recomputation_matches_espns_own_total |
| G1-10 | 1 | `leagues/<league B file>.toml:65` | League B rushing TD worth 4 | green | red | whole: test_espn.py::test_qb_recomputation_matches_espns_own_total |
| G1-11 | 1 | `leagues/<league B file>.toml:82` | League B D/ST sack worth 2 | green | green | stayed green |
| G1-12 | 1 | `leagues/<league B file>.toml:86` | League B safety worth 3 | green | green | stayed green |
| G1-13 | 1 | `leagues/<league B file>.toml:79` | League B extra point worth 2 | green | green | stayed green |
| G1-14 | 1 | `leagues/<league A file>.toml:122` | League A assisted tackle 1 instead of 0.5 | green | green | stayed green |
| G1-15 | 1 | `leagues/<league A file>.toml:117` | League A pass defended 1 instead of 2 | green | green | stayed green |
| G1-16 | 1 | `leagues/<league A file>.toml:123` | League A tackle for loss 0 | green | green | stayed green |
| G1-17 | 1 | `leagues/<league A file>.toml:112` | League A IDP forced fumble 1 instead of 3 | green | green | stayed green |
| G1-18 | 1 | `leagues/<league A file>.toml:105` | League A 50+ miss -1 | green | green | stayed green |
| G1-19 | 1 | `leagues/<league A file>.toml:130` | League A D/ST shutout 14 -> 10 | green | green | stayed green |
| G1-20 | 1 | `leagues/<league A file>.toml:139` | League A 30-39 yard catch bonus 1.5 | green | red | whole: test_draft.py::test_carried_value_only_carried_keys |
| G1-21 | 1 | `leagues/<league A file>.toml:121` | League A IDP safety 2 | green | green | stayed green |
| G1-22 | 1 | `leagues/<league A file>.toml:128` | League A passing TD 6 | green | green | stayed green |
| G1-23 | 1 | `leagues/<league A file>.toml:147` | League A D/ST sack 0 | green | green | stayed green |
| G1-24 | 1 | `leagues/<league A file>.toml:107` | League A fumble lost -2 | green | red | whole: test_draft.py::test_carried_value_only_carried_keys |
| G1-25 | 1 | `leagues/<league A file>.toml:115` | League A IDP int 3 (the 3 is the old halved weight) | red | - | near: test_config.py::test_sleeper_config_matches_hand_won_spec |
| G2-01 | 2 | `src/audible/value/replacement.py:51` | ranking tie-break by player id dropped (input order decides ties) | green | green | stayed green |
| G2-02 | 2 | `src/audible/value/replacement.py:79` | most specific open slot no longer preferred (flex filled before dedicated slot) | red | - | near: test_value.py::test_superflex_pulls_a_qb_into_flex |
| G2-03 | 2 | `src/audible/value/replacement.py:80` | hybrid DL/LB prefers the slot that is NOT its primary position | green | green | stayed green |
| G2-04 | 2 | `src/audible/value/replacement.py:135` | bench share also handed to one-slot positions (K, D/ST) | red | - | near: test_replacement_baseline.py::test_specialist_vorp_never_beats_a_mid_tier_starter |
| G2-05 | 2 | `src/audible/value/replacement.py:130` | bench size forgets the team count | red | - | near: test_replacement_baseline.py::test_specialist_vorp_never_beats_a_mid_tier_starter |
| G2-06 | 2 | `src/audible/value/replacement.py:146` | bench share rounds down instead of to nearest | red | - | near: test_replacement_baseline.py::test_replacement_lands_where_the_market_drafts |
| G2-07 | 2 | `src/audible/value/replacement.py:149` | one-unit overshoot of the rounded bench shares no longer repaired | red | - | near: test_replacement_baseline.py::test_a_starter_is_never_the_replacement_when_the_bench_shares_would_overshoot |
| G2-08 | 2 | `src/audible/value/replacement.py:166` | spare bench units go to the SMALLEST fractions | red | - | near: test_replacement_baseline.py::test_a_starter_is_never_the_replacement_when_the_bench_shares_would_overshoot |
| G2-09 | 2 | `src/audible/value/replacement.py:189` | replacement is the last rostered player, not the first unrostered one (off by one) | red | - | near: test_value.py::test_replacement_levels |
| G2-10 | 2 | `src/audible/value/replacement.py:189` | a thin pool (fewer players than rostered) uses the last player's points as replacement instead of 0 | red | - | near: test_value.py::test_replacement_levels |
| G2-11 | 2 | `src/audible/value/replacement.py:206` | VORP clamped at zero: everyone below replacement ties | green | green | stayed green |
| G2-12 | 2 | `src/audible/value/replacement.py:211` | VORP order tie-break by id dropped | green | green | stayed green |
| G2-13 | 2 | `src/audible/value/replacement.py:136` | which position absorbs the bench rounding depends on dict order, not name | red | - | near: test_replacement_baseline.py::test_bench_shares_hold_for_random_league_shapes |
| G2-14 | 2 | `src/audible/value/replacement.py:126` | starters_count counts every player at the position | red | - | near: test_value.py::test_replacement_levels |
| G2-15 | 2 | `src/audible/value/replacement.py:64` | one team's lineup missing from the starter pool | red | - | near: test_value.py::test_superflex_pulls_a_qb_into_flex |
| G2-16 | 2 | `src/audible/value/replacement.py:72` | slot eligibility read from primary position only (hybrid IDP never uses its second position) | green | green | stayed green |
| G2-17 | 2 | `src/audible/value/scarcity.py:33` | VONA window one rank short | red | - | near: test_backtest.py::test_scarcity_discounts_flat_positions |
| G2-18 | 2 | `src/audible/value/scarcity.py:34` | VONA sign flipped | red | - | near: test_backtest.py::test_scarcity_discounts_flat_positions |
| G2-19 | 2 | `src/audible/value/scarcity.py:23` | explicit window of 0 ignored | green | green | stayed green |
| G2-20 | 2 | `src/audible/value/scarcity.py:30` | VONA order tie-break dropped | green | green | stayed green |
| G2-21 | 2 | `src/audible/idp.py:123` | IDP shrinkage weights swapped (sticky stats regress) | red | - | near: test_idp.py::test_regresses_noise_keeps_tackles |
| G2-22 | 2 | `src/audible/idp.py:115` | a player with exactly 6 games dropped | green | green | stayed green |
| G2-23 | 2 | `src/audible/idp.py:125` | IDP scored with base table (no position override) | green | green | stayed green |
| G2-24 | 2 | `src/audible/idp.py:98` | positional mean divides by 17 not games played | green | green | stayed green |
| G2-25 | 2 | `src/audible/idp.py:32` | LB solo-tackle stickiness digits swapped 0.71 -> 0.17 | green | green | stayed green |
| G2-26 | 2 | `src/audible/idp.py:94` | positional mean excludes 6-game players | green | green | stayed green |
| G2-27 | 2 | `src/audible/idp.py:124` | IDP season length 16 not 17 | red | - | near: test_idp.py::test_lone_player_projects_to_prior |
| G3-01 | 3 | `src/audible/config/schema.py:59` | num_teams = 0 accepted | green | green | stayed green |
| G3-02 | 3 | `src/audible/config/schema.py:95` | draft_rounds = 0 accepted | green | green | stayed green |
| G3-03 | 3 | `src/audible/config/schema.py:135` | draft_slot = 0 accepted | red | - | near: test_draft_slot_pinned.py::test_a_nonsense_seat_is_rejected_by_the_schema[0] |
| G3-04 | 3 | `src/audible/config/schema.py:145` | negative bench slots accepted | green | green | stayed green |
| G3-05 | 3 | `src/audible/config/schema.py:193` | empty starting_slots accepted | green | green | stayed green |
| G3-06 | 3 | `src/audible/config/schema.py:121` | naive draft_starts_at accepted | green | red | whole: test_recorded_draft_window.py::test_a_naive_draft_start_is_rejected |
| G3-07 | 3 | `src/audible/config/schema.py:211` | override for a position the league lacks accepted | red | - | near: test_config.py::test_an_override_for_a_position_the_league_does_not_have_is_refused |
| G3-08 | 3 | `src/audible/config/schema.py:237` | eligibility drift only when league's slot is WIDER than the platform's | red | - | near: test_verify_slot_eligibility.py::test_sleeper_flex_outside_its_meaning_is_drift_and_idp_flex_stays_unchecked |
| G3-09 | 3 | `src/audible/config/schema.py:43` | ESPN FLEX meaning drops TE (drift reported against League B's own file) | red | - | near: test_verify_slot_eligibility.py::test_espn_reports_a_wrong_same_name_slot |
| G3-10 | 3 | `src/audible/config/loader.py:29` | duplicate league key not refused | green | green | stayed green |
| G3-11 | 3 | `src/audible/config/schema.py:171` | default cookie env name for s2 is the swid name | green | red | whole: autopilot/test_autopilot_run.py::test_log_lines_and_no_secret_in_output |
| G3-12 | 3 | `src/audible/config/schema.py:180` | default value metric scarcity | green | green | stayed green |
| G3-13 | 3 | `src/audible/config/schema.py:185` | default ADP market full PPR | green | green | stayed green |
| G3-14 | 3 | `src/audible/config/schema.py:52` | a misspelt league-file key is silently ignored | green | green | stayed green |
| G3-15 | 3 | `src/audible/config/schema.py:203` | unknown position DST accepted | green | green | stayed green |
| G3-16 | 3 | `leagues/<league A file>.toml:64` | League A priced on the 2QB market, not IDP | green | green | stayed green |
| G3-17 | 3 | `leagues/<league B file>.toml:35` | League B seat 7 | red | - | near: test_draft_slot_pinned.py::test_the_league_pins_the_seat |
| G3-18 | 3 | `leagues/<league B file>.toml:37` | League B bench 6 | red | - | near: test_config.py::test_league_b_structure_is_the_one_the_baselines_were_derived_from |
| G3-19 | 3 | `leagues/<league B file>.toml:47` | League B priced on full PPR ADP | green | green | stayed green |
| G3-20 | 3 | `leagues/<league A file>.toml:26` | League A playoff start week 16 | green | green | stayed green |
| G3-21 | 3 | `leagues/<league A file>.toml:75` | League A IDP_FLEX loses DB | red | - | near: test_config.py::test_positions_are_derived_from_eligibility |
| G3-22 | 3 | `leagues/<league A file>.toml:72` | League A SUPER_FLEX loses TE | red | - | near: test_verify_slot_eligibility.py::test_sleeper_reports_a_wrong_same_name_slot |
| G3-23 | 3 | `leagues/<league B file>.toml:54` | League B FLEX loses TE | red | - | near: test_verify_slot_eligibility.py::test_espn_reports_a_wrong_same_name_slot |
| G3-24 | 3 | `leagues/<league A file>.toml:28` | League A waiver type | green | green | stayed green |
| G3-25 | 3 | `src/audible/config/schema.py:267` | slot_counts counts each slot once | red | - | near: test_config.py::test_sleeper_config_matches_hand_won_spec |
| G4-01 | 4 | `src/audible/draft/board.py:42` | annualize to 16 games | red | - | near: test_opportunity_views.py::test_f12_the_view_is_modeled_plus_carried_and_the_two_are_kept_apart |
| G4-02 | 4 | `src/audible/draft/board.py:180` | opportunity not annualized: a player with 9 games reads half | green | green | stayed green |
| G4-03 | 4 | `src/audible/draft/board.py:186` | WR/TE vacated bonus reads the carry share | green | green | stayed green |
| G4-04 | 4 | `src/audible/draft/board.py:188` | RB vacated bonus reads the target share | green | green | stayed green |
| G4-05 | 4 | `src/audible/draft/board.py:186` | vacated cap 0.15 -> 0.5 | green | green | stayed green |
| G4-06 | 4 | `src/audible/draft/board.py:201` | vacated flag boundary | green | green | stayed green |
| G4-07 | 4 | `src/audible/draft/board.py:182` | vacated shares keyed by the CATALOG team, not the current-season roster team | green | green | stayed green |
| G4-08 | 4 | `src/audible/draft/board.py:193` | buy-tilt threshold 20 -> 2 | green | green | stayed green |
| G4-09 | 4 | `src/audible/draft/board.py:195` | sell-tilt threshold sign | green | green | stayed green |
| G4-10 | 4 | `src/audible/draft/board.py:197` | riser boundary | green | green | stayed green |
| G4-11 | 4 | `src/audible/draft/board.py:199` | faller threshold 0.90 -> 0.99 | green | green | stayed green |
| G4-12 | 4 | `src/audible/draft/board.py:401` | deviation boundary | green | green | stayed green |
| G4-13 | 4 | `src/audible/draft/board.py:377` | a zero-or-negative opportunity view falls back to consensus rank | red | - | near: test_opportunity_views.py::test_f10_a_zero_or_negative_view_ranks_last_and_disagrees |
| G4-14 | 4 | `src/audible/draft/board.py:163` | second-year players treated as rookies (no opportunity view) | green | green | stayed green |
| G4-15 | 4 | `src/audible/draft/board.py:167` | two same-name rookies each take one draft pick by name | red | - | near: test_player_joins.py::test_f4_two_board_rookies_of_one_name_and_group_give_no_flag |
| G4-16 | 4 | `src/audible/draft/board.py:171` | draft-capital flag loses zero padding (R1.9 vs R1.009) | red | - | near: test_player_joins.py::test_f4_a_name_alone_does_not_give_a_rookie_another_mans_pick |
| G4-17 | 4 | `src/audible/draft/board.py:264` | prior season two years back | red | - | near: test_board_season.py::test_build_board_asks_for_the_seasons_of_the_config[2026] |
| G4-18 | 4 | `src/audible/draft/board.py:279` | current team read from the PRIOR season roster | red | - | near: test_board_season.py::test_build_board_asks_for_the_seasons_of_the_config[2026] |
| G4-19 | 4 | `src/audible/draft/board.py:278` | vacated shares seasons swapped | red | - | near: test_board_season.py::test_build_board_asks_for_the_seasons_of_the_config[2026] |
| G4-20 | 4 | `src/audible/draft/board.py:276` | opportunity read from the current season | red | - | near: test_board_season.py::test_build_board_asks_for_the_seasons_of_the_config[2026] |
| G4-21 | 4 | `src/audible/draft/board.py:277` | trajectory read from the current season | red | - | near: test_board_season.py::test_build_board_asks_for_the_seasons_of_the_config[2026] |
| G4-22 | 4 | `src/audible/draft/board.py:271` | draft class of the wrong year | red | - | near: test_board_season.py::test_build_board_asks_for_the_seasons_of_the_config[2026] |
| G4-23 | 4 | `src/audible/draft/board.py:39` | TE not offense: no opportunity view, missing TE hole is only a warning | red | - | near: test_board_season.py::test_a_started_offensive_position_without_a_projection_line_stops_the_board[TE-2026] |
| G4-24 | 4 | `src/audible/draft/board.py:235` | only a missing QB stops the board | red | - | near: test_board_season.py::test_a_started_offensive_position_without_a_projection_line_stops_the_board[RB-2026] |
| G4-25 | 4 | `src/audible/draft/signals.py:52` | regular season filter becomes 'not POST' (preseason weeks creep in) | green | green | stayed green |
| G4-26 | 4 | `src/audible/draft/signals.py:86` | two teams in the latest week: the last row wins instead of 'no team' | red | - | near: test_player_joins.py::test_f7_two_teams_in_his_latest_week_means_no_team_and_no_vacated_share[False] |
| G4-27 | 4 | `src/audible/draft/signals.py:84` | equal-week row replaces instead of adding | red | - | near: test_player_joins.py::test_f7_two_teams_in_his_latest_week_means_no_team_and_no_vacated_share[False] |
| G4-28 | 4 | `src/audible/draft/signals.py:142` | a player missing from the current roster file counts as staying | red | - | near: test_player_joins.py::test_f7_the_latest_week_decides_the_team_in_both_functions[False] |
| G4-29 | 4 | `src/audible/draft/signals.py:140` | a player with two teams in his latest week counts as departed | red | - | near: test_player_joins.py::test_f7_two_teams_in_his_latest_week_means_no_team_and_no_vacated_share[False] |
| G4-30 | 4 | `src/audible/draft/signals.py:186` | a player with zero season usage divides by zero | green | green | stayed green |
| G4-31 | 4 | `src/audible/draft/signals.py:175` | recent games taken in row order, not week order | green | green | stayed green |
| G4-32 | 4 | `src/audible/draft/signals.py:158` | recent window 5 games | red | - | near: test_board_season.py::test_the_loaders_signatures_keep_their_other_parameters |
| G4-33 | 4 | `src/audible/draft/signals.py:186` | trajectory ratio inverted (riser reads as faller) | red | - | near: test_opportunity_views.py::test_f9_a_frame_without_season_type_is_used_whole |
| G4-34 | 4 | `src/audible/draft/signals.py:178` | upper bound doubled | green | green | stayed green |
| G4-35 | 4 | `src/audible/draft/opportunity.py:56` | season expected components averaged instead of summed | red | - | near: test_player_joins.py::test_f6_the_opportunity_table_is_keyed_without_blanks |
| G4-36 | 4 | `src/audible/draft/opportunity.py:44` | one missing modeled column no longer voids the view | red | - | near: test_opportunity_views.py::test_f8_a_frame_without_one_modeled_component_gives_no_view_and_names_it |
| G4-37 | 4 | `src/audible/draft/coverage.py:24` | receiving yards expected mapped to the rushing yards weight | red | - | near: test_player_joins.py::test_f6_the_opportunity_table_is_keyed_without_blanks |
| G4-38 | 4 | `src/audible/draft/coverage.py:43` | fumbles lost not carried into the opportunity view | red | - | near: test_opportunity_views.py::test_f10_a_zero_or_negative_view_ranks_last_and_disagrees |
| G4-39 | 4 | `src/audible/draft/opportunity.py:77` | rush 40+ bonus dropped from the carried part | red | - | near: test_draft.py::test_carried_value_only_carried_keys |
| G4-40 | 4 | `src/audible/draft/rookies.py:48` | draft-table SAF never joins DB rookies by name | red | - | near: test_player_joins.py::test_f4_the_group_is_the_sleeper_bucket_plus_saf_to_db |
| G4-41 | 4 | `src/audible/draft/rookies.py:104` | repeated draftee names stop being dropped | red | - | near: test_player_joins.py::test_f4_two_draftees_of_one_name_and_group_give_no_flag |
| G4-42 | 4 | `src/audible/draft/rookies.py:24` | II/III/IV suffixes kept in name keys | red | - | near: test_opportunity_views.py::test_f13_normalize_name_folds_accents_and_still_deletes_a_hyphen |
| G4-43 | 4 | `src/audible/draft/opportunity.py:54` | opportunity ids not trimmed before the sum | red | - | near: test_player_joins.py::test_f6_the_opportunity_table_is_keyed_without_blanks |
| G4-44 | 4 | `src/audible/draft/rookies.py:141` | crossover weight at 0 games | green | green | stayed green |
| G5-01 | 5 | `src/audible/draft/board.py:118` | ADP 999.0 (undrafted) read as a real ADP | green | red | whole: test_backtest_fold.py::test_the_value_the_fold_judges_is_the_value_the_board_shows[vorp] |
| G5-02 | 5 | `src/audible/draft/board.py:118` | ADP 0.0 read as a real ADP (rank 1) | green | green | stayed green |
| G5-03 | 5 | `src/audible/draft/board.py:362` | equal-ADP tie by feed order | green | red | whole: test_player_joins.py::test_board_f3_equal_adp_is_ranked_by_player_id_not_by_feed_order[False] |
| G5-04 | 5 | `src/audible/draft/board.py:296` | value uses raw board rank (universe size) not dense rank over priced players | green | red | whole: test_backtest_fold.py::test_market_value_rank_is_dense_over_the_priced_players_only |
| G5-05 | 5 | `src/audible/draft/board.py:404` | value sign flipped | green | red | whole: test_backtest_fold.py::test_the_value_the_fold_judges_is_the_value_the_board_shows[vorp] |
| G5-06 | 5 | `src/audible/draft/board.py:382` | value metric choice swapped | green | red | whole: test_backtest_fold.py::test_the_value_the_fold_judges_is_the_value_the_board_shows[vorp] |
| G5-07 | 5 | `src/audible/draft/board.py:355` | scarcity rank tie by input order | green | green | stayed green |
| G5-08 | 5 | `src/audible/draft/board.py:372` | consensus/opp rank tie by input order | green | green | stayed green |
| G5-09 | 5 | `src/audible/draft/board.py:347` | VORP rank starts at 0 | green | green | stayed green |
| G5-10 | 5 | `src/audible/draft/board.py:112` | deviation band 18 -> 8 | green | green | stayed green |
| G5-11 | 5 | `src/audible/draft/cheatsheet.py:24` | target threshold 12 -> 14 | green | green | stayed green |
| G5-12 | 5 | `src/audible/draft/cheatsheet.py:77` | exactly +12 is not a counted target | green | green | stayed green |
| G5-13 | 5 | `src/audible/draft/cheatsheet.py:79` | a target at ADP rank exactly 200 not counted | green | green | stayed green |
| G5-14 | 5 | `src/audible/draft/cheatsheet.py:86` | drafted-range count excludes rank 200 | green | green | stayed green |
| G5-15 | 5 | `src/audible/draft/cheatsheet.py:161` | CSV reach tag boundary | green | green | stayed green |
| G5-16 | 5 | `src/audible/draft/cheatsheet.py:194` | HTML reach colour boundary | green | green | stayed green |
| G5-17 | 5 | `src/audible/draft/cheatsheet.py:192` | HTML target colour boundary | green | green | stayed green |
| G5-18 | 5 | `src/audible/draft/cheatsheet.py:68` | tier break on a gap exactly at the threshold | green | green | stayed green |
| G5-19 | 5 | `src/audible/draft/cheatsheet.py:63` | tier noise floor min_gap dropped | green | green | stayed green |
| G5-20 | 5 | `src/audible/draft/cheatsheet.py:68` | tiers keep cutting at index depth (off by one) | green | green | stayed green |
| G5-21 | 5 | `src/audible/draft/cheatsheet.py:136` | position order rounds points to whole numbers | green | green | stayed green |
| G5-22 | 5 | `src/audible/draft/cheatsheet.py:126` | overall order by the wrong metric | red | - | near: test_cheatsheet.py::test_pinned_boards_keep_their_order_and_tiers[<league B>] |
| G5-23 | 5 | `src/audible/draft/urgency.py:48` | 'can wait' cushion 10 -> 5 | red | - | near: test_the_call.py::test_the_threshold_is_the_one_that_was_pre_registered |
| G5-24 | 5 | `src/audible/draft/urgency.py:424` | a player exactly 10 picks past my turn is not 'will last' | green | green | stayed green |
| G5-25 | 5 | `src/audible/draft/urgency.py:80` | survival sign flipped | red | - | near: test_the_call.py::test_survival_is_exactly_adp_minus_next_pick |
| G5-26 | 5 | `src/audible/draft/urgency.py:64` | TE survival figure no longer marked low confidence | green | green | stayed green |
| G5-27 | 5 | `src/audible/draft/urgency.py:105` | cliffs read on 5-player positions | green | green | stayed green |
| G5-28 | 5 | `src/audible/draft/urgency.py:113` | a cliff exactly at the bar is not a cliff | green | green | stayed green |
| G5-29 | 5 | `src/audible/draft/urgency.py:109` | cliff absolute floor dropped | green | green | stayed green |
| G5-30 | 5 | `src/audible/draft/urgency.py:170` | a run is two picks | green | green | stayed green |
| G5-31 | 5 | `src/audible/draft/urgency.py:170` | half the window is not a run | red | - | near: test_the_call.py::test_unresolved_picks_are_counted_but_never_called_a_run |
| G5-32 | 5 | `src/audible/draft/urgency.py:164` | unknown-position picks can be the run | red | - | near: test_the_call.py::test_unresolved_picks_are_counted_but_never_called_a_run |
| G5-33 | 5 | `src/audible/draft/urgency.py:252` | need score: shared slot outranks dedicated slot | red | - | near: test_the_call.py::test_a_kicker_scores_nothing_from_an_open_flex |
| G5-34 | 5 | `src/audible/draft/urgency.py:248` | any position fills any open slot | red | - | near: test_the_call.py::test_only_an_idp_can_score_for_the_idp_slot |
| G5-35 | 5 | `src/audible/draft/urgency.py:292` | need-only pool starts one pick late | red | - | near: test_the_call.py::test_the_call_names_a_player_who_can_actually_fill_the_hole |
| G5-36 | 5 | `src/audible/draft/urgency.py:272` | a seat with no picks left reads as 'last pick' | green | red | whole: test_mcp_answers.py::test_is_last_pick_only_while_exactly_the_last_pick_is_still_to_be_made |
| G5-37 | 5 | `src/audible/draft/urgency.py:397` | zero-value player worth naming | red | - | near: test_the_call_fallback.py::test_the_call_takes_recommends_pick_when_everyone_with_value_will_last |
| G5-38 | 5 | `src/audible/draft/urgency.py:256` | the walk looks at 6 candidates, not 12 | red | - | near: test_the_call.py::test_the_call_never_names_a_player_outside_the_top_twelve |
| G5-39 | 5 | `src/audible/draft/urgency.py:201` | need 'short' can go negative | green | green | stayed green |
| G5-40 | 5 | `src/audible/draft/ordering.py:87` | absence rate unit (0.19 -> 0.019) | red | - | near: test_ordering.py::test_surplus_at_a_multi_slot_position_decays_rather_than_collapsing |
| G5-41 | 5 | `src/audible/draft/ordering.py:153` | depth discount starts one player early | red | - | near: test_ordering.py::test_a_second_kicker_or_defence_is_worth_almost_nothing |
| G5-42 | 5 | `src/audible/draft/ordering.py:157` | one-slot positions treated as multi-slot (second K or D/ST gets depth discount) | red | - | near: test_ordering.py::test_a_second_kicker_or_defence_is_worth_almost_nothing |
| G5-43 | 5 | `src/audible/draft/ordering.py:167` | depth index with dedicated 0 (flex-only slots) | green | green | stayed green |
| G5-44 | 5 | `src/audible/draft/ordering.py:217` | bye cost linear not convex | red | - | near: test_ordering.py::test_a_shared_bye_costs_more_than_an_unshared_one |
| G5-45 | 5 | `src/audible/draft/ordering.py:210` | bye weeks after week 9 never counted | red | - | near: test_ordering.py::test_a_shared_bye_costs_more_than_an_unshared_one |
| G5-46 | 5 | `src/audible/draft/ordering.py:276` | bye penalty added instead of subtracted | red | - | near: test_ordering.py::test_a_negative_value_is_the_callers_problem_not_a_sign_flip |
| G5-47 | 5 | `src/audible/draft/ordering.py:294` | undiscounted specialist compare uses negative VORP | green | green | stayed green |
| G5-48 | 5 | `src/audible/draft/ordering.py:92` | a second K / D/ST is not discounted | red | - | near: test_ordering.py::test_surplus_at_a_multi_slot_position_decays_rather_than_collapsing |
| G5-49 | 5 | `src/audible/draft/ordering.py:95` | D/ST can ride the bench discount up the order | green | red | whole: test_specialist_ordering.py::test_the_bench_discount_cannot_lift_a_specialist[DEF] |
| G6-01 | 6 | `src/audible/crosswalk.py:60` | a sleeper id with exactly two gsis ids still joins | red | - | near: test_player_joins.py::test_f3_crosswalk_an_id_with_two_partners_resolves_to_nothing[False] |
| G6-02 | 6 | `src/audible/crosswalk.py:61` | a gsis id on exactly two sleeper ids still joins | red | - | near: test_player_joins.py::test_f3_crosswalk_an_id_with_two_partners_resolves_to_nothing[False] |
| G6-03 | 6 | `src/audible/crosswalk.py:64` | a pair is kept if EITHER id is unambiguous | red | - | near: test_player_joins.py::test_f3_crosswalk_an_id_with_two_partners_resolves_to_nothing[False] |
| G6-04 | 6 | `src/audible/crosswalk.py:111` | dropped count ignores ambiguous gsis ids | red | - | near: test_player_joins.py::test_f3_the_crosswalk_report_counts_what_it_dropped |
| G6-05 | 6 | `src/audible/crosswalk.py:37` | a blank is an id | red | - | near: test_player_joins.py::test_f3_a_blank_is_not_an_id_so_it_is_not_a_second_partner |
| G6-06 | 6 | `src/audible/crosswalk.py:36` | ids not trimmed | red | - | near: test_player_joins.py::test_f3_a_blank_is_not_an_id_so_it_is_not_a_second_partner |
| G6-07 | 6 | `src/audible/crosswalk.py:80` | an empty-after-trim gsis id counts as a match | red | - | near: test_player_joins.py::test_f6_a_blank_gsis_is_not_a_match |
| G6-08 | 6 | `src/audible/crosswalk.py:120` | catalog id not trimmed: a blank catalog id wins over the id-map fallback | red | - | near: test_player_joins.py::test_f6_crosswalk_trims_the_catalog_id_and_a_blank_catalog_id_falls_back |
| G6-09 | 6 | `src/audible/crosswalk.py:125` | fallback looks up the untrimmed sleeper id | green | green | stayed green |
| G6-10 | 6 | `src/audible/crosswalk.py:53` | a blank partner is an id | red | - | near: test_player_joins.py::test_f3_a_blank_is_not_an_id_so_it_is_not_a_second_partner |
| G6-11 | 6 | `src/audible/crosswalk.py:94` | match rate of an empty list reads 100% | green | green | stayed green |
| G6-12 | 6 | `src/audible/draft/usage.py:172` | a 0.0 share is dropped (reads as unknown, not zero) | green | green | stayed green |
| G6-13 | 6 | `src/audible/draft/usage.py:90` | an empty table is not named as missing | red | - | near: test_player_joins.py::test_f5_an_empty_table_names_its_source[player_stats-load_player_stats] |
| G6-14 | 6 | `src/audible/draft/usage.py:93` | a table with only some of its columns is not named as missing | red | - | near: test_player_joins.py::test_f5_one_missing_share_column_names_the_source_and_the_other_still_loads |
| G6-15 | 6 | `src/audible/draft/usage.py:220` | two raw ids that trim to one: the WORSE depth rank wins | green | green | stayed green |
| G6-16 | 6 | `src/audible/draft/usage.py:223` | depth slot off by one (WR2 shown for the WR1) | red | - | near: test_player_joins.py::test_f6_usage_joins_ids_written_with_a_blank_in_any_nflverse_table |
| G6-17 | 6 | `src/audible/draft/usage.py:184` | target/air-yards share summed over weeks, not averaged | red | - | near: test_player_joins.py::test_f6_two_spellings_of_one_id_in_one_table_are_one_player |
| G6-18 | 6 | `src/audible/draft/usage.py:195` | snap share is the best week, not the mean | red | - | near: test_player_joins.py::test_f6_two_spellings_of_one_id_in_one_table_are_one_player |
| G6-19 | 6 | `src/audible/draft/usage.py:179` | target share read from the current season | red | - | near: test_board_season.py::test_warm_board_asks_for_the_seasons_of_the_config[2026] |
| G6-20 | 6 | `src/audible/draft/usage.py:210` | depth chart read from last season | red | - | near: test_board_season.py::test_warm_board_asks_for_the_seasons_of_the_config[2026] |
| G6-21 | 6 | `src/audible/draft/usage.py:190` | snap share read from the current season | red | - | near: test_board_season.py::test_warm_board_asks_for_the_seasons_of_the_config[2026] |
| G6-22 | 6 | `src/audible/draft/usage.py:202` | route participation read from the current season | red | - | near: test_board_season.py::test_warm_board_asks_for_the_seasons_of_the_config[2026] |
| G6-23 | 6 | `src/audible/draft/usage.py:61` | bye of an unknown team reads 0 | green | green | stayed green |
| G6-24 | 6 | `src/audible/draft/usage.py:144` | an id map missing one of its two id columns is not named | red | - | near: test_player_joins.py::test_f5_an_id_map_without_its_columns_names_ff_playerids |
| G6-25 | 6 | `src/audible/draft/usage.py:133` | usage frame ids not trimmed | red | - | near: test_player_joins.py::test_f6_two_spellings_of_one_id_in_one_table_are_one_player |
| G6-29 | 6 | `src/audible/draft/rookies.py:37` | accented letters deleted (the old behaviour), not folded | green | red | whole: test_opportunity_views.py::test_f13_normalize_name_folds_accents_and_still_deletes_a_hyphen |
| G6-30 | 6 | `src/audible/draft/rookies.py:40` | hyphen/apostrophe spaced, not deleted | green | red | whole: test_draft.py::test_normalize_name_strips_suffixes_and_punct |
| G6-31 | 6 | `src/audible/draft/rookies.py:63` | name key uses the raw position, not the group (S vs DB) | red | - | near: test_player_joins.py::test_f4_the_group_is_the_sleeper_bucket_plus_saf_to_db |
| G6-32 | 6 | `src/audible/draft/rookies.py:54` | position group ignores Sleeper's own buckets (DE vs DL) | green | green | stayed green |
| G6-33 | 6 | `src/audible/draft/board.py:164` | name join overrides the gsis join | red | - | near: test_player_joins.py::test_f4_the_gsis_id_joins_before_any_name |
| G6-34 | 6 | `src/audible/draft/board.py:331` | board does not trim the id it looks up | red | - | near: test_player_joins.py::test_f6_a_padded_catalog_id_reaches_the_opportunity_overlay |
| G6-35 | 6 | `src/audible/draft/board.py:275` | board bypasses the id map fallback (catalog id only) | green | green | stayed green |
| G6-36 | 6 | `src/audible/draft/signals.py:78` | roster file ids not trimmed | red | - | near: test_player_joins.py::test_f6_signals_are_keyed_without_blanks |
| G6-37 | 6 | `src/audible/draft/signals.py:92` | a player with exactly two teams in his latest week gets the first by set order | red | - | near: test_player_joins.py::test_f7_two_teams_in_his_latest_week_means_no_team_and_no_vacated_share[False] |
| G6-38 | 6 | `src/audible/draft/opportunity.py:62` | opportunity ids with null/blank | green | green | stayed green |
| G6-39 | 6 | `src/audible/draft/rookies.py:99` | draft class ids not trimmed | green | green | stayed green |
| G7-01 | 7 | `src/audible/draft/cheatsheet.py:27` | overall table one row short | red | - | near: test_cheatsheet.py::test_skipped_players_are_counted_in_a_row_and_in_the_heading |
| G7-02 | 7 | `src/audible/draft/cheatsheet.py:28` | position table one row short | green | green | stayed green |
| G7-03 | 7 | `src/audible/draft/cheatsheet.py:110` | position table one row long | green | green | stayed green |
| G7-04 | 7 | `src/audible/draft/cheatsheet.py:114` | the draft's last pick (rank = teams x rounds) is not printed | red | - | near: test_cheatsheet.py::test_pinned_boards_page_holds_every_counted_target_and_draft_pick[<league C>] |
| G7-05 | 7 | `src/audible/draft/cheatsheet.py:116` | counted targets deep in a position table not printed | red | - | near: test_cheatsheet.py::test_every_draft_player_and_counted_target_is_on_the_page[<league B>] |
| G7-06 | 7 | `src/audible/draft/cheatsheet.py:253` | position header claims every player is shown | red | - | near: test_cheatsheet.py::test_skipped_players_are_counted_in_a_row_and_in_the_heading |
| G7-07 | 7 | `src/audible/draft/cheatsheet.py:228` | overall header claims 80 shown on a short board | green | green | stayed green |
| G7-08 | 7 | `src/audible/draft/cheatsheet.py:245` | overall 'not shown' count one short | green | green | stayed green |
| G7-09 | 7 | `src/audible/draft/cheatsheet.py:204` | '1 players not shown' | green | green | stayed green |
| G7-10 | 7 | `src/audible/draft/cheatsheet.py:151` | rookie:branch internal flag printed | red | - | near: test_cheatsheet.py::test_print_nothing_runs_off_its_column_or_the_page[<league C>-740] |
| G7-11 | 7 | `src/audible/draft/cheatsheet.py:164` | CSV vorp and scarcity columns swapped | green | green | stayed green |
| G7-12 | 7 | `src/audible/draft/cheatsheet.py:160` | CSV overall rank starts at 0 | green | green | stayed green |
| G7-13 | 7 | `src/audible/draft/cheatsheet.py:165` | CSV: a value of 0 printed blank | green | green | stayed green |
| G7-14 | 7 | `src/audible/draft/cheatsheet.py:236` | overall table drops the + sign on values | green | green | stayed green |
| G7-15 | 7 | `src/audible/draft/cheatsheet.py:96` | a board fetched today (0.0 days) says 'unknown' | green | green | stayed green |
| G7-16 | 7 | `src/audible/draft/cheatsheet.py:146` | empty-positions line lists the populated ones | red | - | near: test_cheatsheet.py::test_a_league_position_with_no_player_is_named |
| G7-17 | 7 | `src/audible/draft/cheatsheet.py:23` | League A's DB table missing from the sheet | red | - | near: test_cheatsheet.py::test_pinned_boards_page_holds_every_counted_target_and_draft_pick[<league A>] |
| G7-18 | 7 | `src/audible/draft/cheatsheet.py:209` | sheet header names the wrong metric | red | - | near: test_cheatsheet.py::test_header_names_the_metric_only[<league D>] |
| G7-19 | 7 | `src/audible/draft/cheatsheet.py:90` | targets line numbers swapped | red | - | near: test_cheatsheet.py::test_header_prints_the_command_count_in_the_commands_words |
| G7-20 | 7 | `src/audible/draft/cheatsheet.py:144` | league without draft_rounds assumed 16 rounds | red | - | near: test_cheatsheet.py::test_without_draft_rounds_only_the_target_rule_adds_rows |
| G7-21 | 7 | `src/audible/draft/cheatsheet.py:265` | tier header printed on every row but the first of a tier | red | - | near: test_cheatsheet.py::test_renders_csv_and_html |
| G7-22 | 7 | `src/audible/draft/cheatsheet.py:199` | player names not HTML-escaped | green | green | stayed green |
| G7-23 | 7 | `src/audible/draft/cheatsheet.py:212` | league name not escaped in title | green | green | stayed green |
| G7-25 | 7 | `src/audible/draft/cheatsheet.py:135` | position tables in board order, tiers read over a non-points list | green | green | stayed green |
| G7-26 | 7 | `src/audible/draft/cheatsheet.py:100` | no empty positions: an empty bold paragraph is still written | green | green | stayed green |
| G7-27 | 7 | `src/audible/draft/cheatsheet.py:232` | overall table loses the position tier | green | green | stayed green |
| G7-28 | 7 | `src/audible/draft/cheatsheet.py:244` | '0 players not shown' row printed on a board of exactly 80 | green | green | stayed green |
| G7-29 | 7 | `src/audible/draft/cheatsheet.py:60` | tier average gap taken over all players, not the top 48 | green | green | stayed green |
| G7-30 | 7 | `src/audible/draft/cheatsheet.py:258` | position tables do not say where players were left out | red | - | near: test_cheatsheet.py::test_skipped_players_are_counted_in_a_row_and_in_the_heading |

## Groups

| group | breaks | red nearby | red on whole | green (gaps) | green (no visible change) |
|---|---|---|---|---|---|
| 1 scoring | 25 | 4 | 6 | 15 | 0 |
| 2 replacement, VORP, scarcity, IDP | 27 | 15 | 0 | 9 | 3 |
| 3 league files and checks | 25 | 10 | 2 | 12 | 1 |
| 4 opportunity, trajectory, vacated, rookies | 44 | 27 | 0 | 15 | 2 |
| 5 ranks, ties, ADP, value, tiers, flags, urgency | 49 | 17 | 7 | 22 | 3 |
| 6 id joins, usage, coverage | 36 | 25 | 2 | 8 | 1 |
| 7 the cheat sheet | 29 | 12 | 0 | 10 | 7 |

Rules a decision or pitch names, and how many breaks each had: League B pays RB nothing per reception, confirmed by the commissioner 2026-08-17 (G1-02, G1-03: both red at once); VORP not scarcity for both leagues (G5-06, G5-22: red); League B's bench share of 7 (G2-04 to G2-10, G3-18: red); The Call ranks value first and measures to the pick after the one being made (G5-23, G5-25, G5-35, G5-36: G5-36 red only on the whole suite); one ADP market per league (G3-16, G3-19: gaps, {F("The league")}); id with two partners joins nothing (G6-01 to G6-04: red).

## Not reached

None: every group of the brief was reached and every break in the table was run to the end.

## Checked, holds

The caught breaks are the evidence that these hold; the notable ones: the per-position override and its base fallback (G1-02, G1-03, G1-04 red), League B's QB, fumble, rushing-TD and passing-yard weights (G1-05, G1-08, G1-09, G1-10, red on the whole suite only, one test), the replacement baseline and its bench share (G2-02, G2-04 to G2-10, G2-13 to G2-15, G2-17, G2-18 red), the ADP-undrafted marker 999.0 and the tie-break by id for ADP (G5-01, G5-03 red on the whole suite only), the market rank and the sign of `value` (G5-04, G5-05, G5-06 red on the whole suite only), the id pair rules (G6-01 to G6-08, G6-10 red), the usage seasons (G6-19 to G6-22 red).

## After the commit

`git diff --name-only --no-renames refs/lanes/base HEAD` shows this one file. The suite was run once more after the commit: it passes (count in the summary).

## Appendix: the gap tests (scratch, `tests/test_gap_a.py` ... `d.py` in `/tmp/mut/w1`; not in the repository)

They use the repository's own fixtures (`espn_config`, `sleeper_config`) and its own helpers; the player names and numbers are invented. Put them under `tests/` with the names below; each test id maps to a break id (`g4_30` is G4-30, and so on).

### test_gap_a.py (groups 1-3)

```python
"""Gap tests, groups 1-3 (scratch; invented numbers; never committed)."""
from __future__ import annotations
import pytest
from pydantic import ValidationError
from audible import cli
from audible.config import LeagueConfig, load_all_leagues
from audible.config.loader import load_all_leagues as _laa
from audible.idp import PlayerIdp, idp_projection
from audible.models.player import PlayerProjection
from audible.scoring import score_stat_line
from audible.value import compute_vorp, scarcity_values
from audible.value.replacement import assign_starters, replacement_levels


# ---- group 1: weights nobody pins (one unit of the stat, worked by hand) -------------------
WEIGHTS = [
    # id, league fixture, position, stat line, expected points
    ("g1_06", "espn_config", "K", {"fgm_50p": 1}, 5.0),
    ("g1_07", "espn_config", "DEF", {"pts_allow_14_20": 1}, 1.0),
    ("g1_11", "espn_config", "DEF", {"sack": 1}, 1.0),
    ("g1_12", "espn_config", "DEF", {"safe": 1}, 2.0),
    ("g1_13", "espn_config", "K", {"xpm": 1}, 1.0),
    ("g1_14", "sleeper_config", "LB", {"idp_tkl_ast": 1}, 0.5),
    ("g1_15", "sleeper_config", "DB", {"idp_pass_def": 1}, 2.0),
    ("g1_16", "sleeper_config", "LB", {"idp_tkl_loss": 1}, 1.0),
    ("g1_17", "sleeper_config", "DL", {"idp_ff": 1}, 3.0),
    ("g1_18", "sleeper_config", "K", {"fgmiss_50p": 1}, -0.5),
    ("g1_19", "sleeper_config", "DEF", {"pts_allow_0": 1}, 14.0),
    ("g1_21", "sleeper_config", "DB", {"idp_safe": 1}, 3.0),
    ("g1_22", "sleeper_config", "QB", {"pass_td": 1}, 4.0),
    ("g1_23", "sleeper_config", "DEF", {"sack": 1}, 1.0),
]

@pytest.mark.parametrize("bid,fixture,pos,stats,expected", WEIGHTS, ids=[w[0] for w in WEIGHTS])
def test_gap_weight(request, bid, fixture, pos, stats, expected):
    cfg = request.getfixturevalue(fixture)
    assert score_stat_line(stats, cfg.scoring_for(pos)) == pytest.approx(expected)

def test_gap_g1_01():
    # a quarterback kneels three times: -3 rushing yards
    assert score_stat_line({"rush_yd": -3.0}, {"rush_yd": 0.1}) == pytest.approx(-0.3)


# ---- group 2 -------------------------------------------------------------------------------
def _cfg(slots, elig, num_teams=1, **extra):
    return LeagueConfig.model_validate({
        "key": "t", "name": "t", "platform": "sleeper", "league_id": "0", "season": 2026,
        "num_teams": num_teams, "starting_slots": slots, "slot_eligibility": elig,
        "scoring": {"rec": 0.5}, **extra})

def _p(pid, pos, pts, elig=None):
    return PlayerProjection(pid, pid, pos, frozenset(elig or {pos}), "AAA", pts)

QB1 = _cfg(["QB"], {"QB": ["QB"]})

@pytest.mark.parametrize("order", [("q1", "q2"), ("q2", "q1")])
def test_gap_g2_01(order):
    pool = [_p(i, "QB", 300.0) for i in order]
    assert assign_starters(pool, QB1) == {"q1"}   # the tie goes to the lower id, whatever the feed order

@pytest.mark.parametrize("order", [("q1", "q2"), ("q2", "q1")])
def test_gap_g2_12(order):
    pool = [_p(i, "QB", 300.0) for i in order] + [_p("q3", "QB", 250.0)]
    entries, _ = compute_vorp(pool, QB1)
    assert [e.projection.player_id for e in entries] == ["q1", "q2", "q3"]

def test_gap_g2_20():
    pool = [_p("b", "QB", 300.0), _p("a", "QB", 300.0), _p("c", "QB", 250.0)]
    assert scarcity_values(pool, QB1, window=1) == {"a": 0.0, "b": 50.0, "c": 0.0}

def test_gap_g2_11():
    pool = [_p("q1", "QB", 300.0), _p("q2", "QB", 200.0), _p("q3", "QB", 100.0), _p("q4", "QB", 50.0)]
    entries, levels = compute_vorp(pool, QB1)
    assert levels["QB"].points == 200.0
    assert [(e.projection.player_id, e.vorp) for e in entries] == [
        ("q1", 100.0), ("q2", 0.0), ("q3", -100.0), ("q4", -150.0)]

def test_gap_g2_16():
    cfg = _cfg(["RB", "WR"], {"RB": ["RB"], "WR": ["WR"]})
    pool = [_p("r1", "RB", 200.0, {"RB", "WR"}), _p("r3", "RB", 190.0, {"RB", "WR"}),
            _p("r2", "RB", 150.0), _p("w1", "WR", 100.0)]
    assert replacement_levels(pool, cfg)["RB"].points == 150.0

def _lb(pid, gp, solo):
    return PlayerIdp(pid, "LB", gp, 0.0, {"idp_tkl_solo": float(solo), "gp": float(gp)})

def test_gap_g2_22(sleeper_config):
    assert "p" in idp_projection({"p": _lb("p", 6, 60)}, sleeper_config)

def test_gap_g2_24(sleeper_config):
    out = idp_projection({"p1": _lb("p1", 17, 170), "p2": _lb("p2", 6, 60)}, sleeper_config)
    assert out["p1"] == pytest.approx(170.0)      # both play at 10 a game, so the mean is 10 a game

def test_gap_g2_25(sleeper_config):
    out = idp_projection({"p1": _lb("p1", 17, 340), "p2": _lb("p2", 17, 0)}, sleeper_config)
    assert out["p1"] == pytest.approx((0.71 * 20 + 0.29 * 10) * 17)

def test_gap_g2_26(sleeper_config):
    out = idp_projection({"p1": _lb("p1", 6, 60), "p2": _lb("p2", 17, 340)}, sleeper_config)
    assert out["p1"] == pytest.approx((0.71 * 10 + 0.29 * 15) * 17)


# ---- group 3 -------------------------------------------------------------------------------
BASE = {"key": "t", "name": "t", "platform": "espn", "league_id": "1", "season": 2026,
        "num_teams": 8, "starting_slots": ["QB"], "slot_eligibility": {"QB": ["QB"]},
        "scoring": {"rec": 0.5}}

@pytest.mark.parametrize("bid,patch", [
    ("g3_01", {"num_teams": 0}), ("g3_02", {"draft_rounds": 0}),
    ("g3_04", {"replacement_bench_slots": -7}), ("g3_05", {"starting_slots": []}),
    ("g3_14", {"replacment_bench_slots": 7}),
    ("g3_15", {"starting_slots": ["QB", "DST"], "slot_eligibility": {"QB": ["QB"], "DST": ["DST"]}}),
], ids=lambda x: x if isinstance(x, str) else "")
def test_gap_refused(bid, patch):
    with pytest.raises(ValidationError):
        LeagueConfig.model_validate({**BASE, **patch})

def test_gap_g3_10(tmp_path):
    for name in ("a.toml", "b.toml"):
        (tmp_path / name).write_text(
            'key="same"\nname="x"\nplatform="espn"\nleague_id="1"\nseason=2026\nnum_teams=8\n'
            'starting_slots=["QB"]\n[slot_eligibility]\nQB=["QB"]\n[scoring]\nrec=0.5\n')
    with pytest.raises(ValueError, match="duplicate"):
        _laa(tmp_path)

def test_gap_g3_12():
    assert LeagueConfig.model_validate(BASE).value_metric == "vorp"

def test_gap_g3_13():
    assert LeagueConfig.model_validate(BASE).adp_market == "adp_half_ppr"

def test_gap_g3_16(sleeper_config):
    assert sleeper_config.adp_market == "adp_idp"

def test_gap_g3_19(espn_config):
    assert espn_config.adp_market == "adp_half_ppr"

def test_gap_g3_20(capsys):
    assert cli.main(["configs"]) == 0
    assert "playoffs 6@wk15" in capsys.readouterr().out
```

### test_gap_b.py (group 4)

```python
"""Gap tests, group 4 (opportunity view, trajectory, vacated, rookies). Invented players."""
from __future__ import annotations
from pathlib import Path
from typing import Any
import pytest
from audible.adapters import nflverse
from audible.config.loader import load_league
from audible.draft import signals
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import OpportunityXfp
from audible.draft.signals import TrajInfo, VacatedShares
from audible.models import RawPlayerLine

pl = pytest.importorskip("polars")
CFG = load_league(Path(__file__).resolve().parents[1] / "leagues" / "<league A file>.toml")
WR_STATS = {"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0, CFG.adp_market: 20.0}   # 30 + 70 + 24 = 124
WR_COMP = {"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0}

def _one(*, pos="WR", stats=None, comp=None, games=17, traj=None, vacated=None, teams=None,
         team="AAA", years_exp=4):
    line = RawPlayerLine("w1", "Made W1", pos, frozenset({pos}), team,
                         stats=dict(stats or WR_STATS), years_exp=years_exp)
    opp = {"00-W1": OpportunityXfp("00-W1", games, dict(comp or WR_COMP))}
    b = build_board_from_lines(CFG, [line], gsis_by_id={"w1": "00-W1"}, opp=opp,
                               traj={"00-W1": traj} if traj else None, vacated=vacated,
                               teams=teams if teams is not None else {"00-W1": team})
    return b.entries[0]

def test_gap_g4_02():
    # nine games of half-season usage: 62 points in 9 games is 117.1 over 17
    e = _one(comp={"rec": 30.0, "rec_yd": 350.0, "rec_td": 2.0}, games=9)
    assert e.modeled_xfp == pytest.approx(62.0 * 17 / 9)

def test_gap_g4_03():
    e = _one(vacated={"AAA": VacatedShares(0.2, 0.0)})
    assert e.modeled_xfp == pytest.approx(124.0 * 1.10) and "vac+10%" in e.flags

def test_gap_g4_04():
    e = _one(pos="RB", stats={"rush_yd": 800.0, "rush_td": 6.0, CFG.adp_market: 20.0},
             comp={"rush_yd": 800.0, "rush_td": 6.0}, vacated={"AAA": VacatedShares(0.0, 0.2)})
    assert "vac+10%" in e.flags

def test_gap_g4_05():
    e = _one(vacated={"AAA": VacatedShares(0.6, 0.0)})
    assert e.modeled_xfp == pytest.approx(124.0 * 1.15) and "vac+15%" in e.flags

def test_gap_g4_06():
    e = _one(vacated={"AAA": VacatedShares(0.1, 0.0)})     # 1 + 0.5*0.1 = 1.05 exactly
    assert not [f for f in e.flags if f.startswith("vac")]

def test_gap_g4_07():
    # the catalog still says AAA; this season's roster file says BBB, and BBB lost 0.2 of the targets
    e = _one(team="AAA", teams={"00-W1": "BBB"}, vacated={"BBB": VacatedShares(0.2, 0.0)})
    assert "vac+10%" in e.flags

def test_gap_g4_08():
    e = _one(comp={"rec": 60.0, "rec_yd": 800.0, "rec_td": 4.0})      # +10 over consensus
    assert not [f for f in e.flags if f.startswith("opp")]

def test_gap_g4_09():
    e = _one(comp={"rec": 60.0, "rec_yd": 600.0, "rec_td": 4.0})      # -10 under consensus
    assert not [f for f in e.flags if f.startswith("opp")]

def test_gap_g4_10():
    assert "riser" not in _one(traj=TrajInfo(1.10, 5.5, 5.0)).flags

def test_gap_g4_11():
    assert "faller" not in _one(traj=TrajInfo(0.95, 4.75, 5.0)).flags

def _dev_board(view: float):
    """X is #1 on consensus (300); his opportunity view is `view`; 30 fillers 200, 195, ... 55."""
    fill = [RawPlayerLine(f"f{i:02d}", f"F{i}", "WR", frozenset({"WR"}), "AAA",
                          stats={"rec_yd": (200.0 - 5 * i) * 10}, years_exp=4) for i in range(30)]
    x = RawPlayerLine("x", "X", "WR", frozenset({"WR"}), "AAA", stats={"rec_yd": 3000.0}, years_exp=4)
    opp = {"00-X": OpportunityXfp("00-X", 17, {"rec_yd": view * 10})}
    b = build_board_from_lines(CFG, fill + [x], gsis_by_id={"x": "00-X"}, opp=opp)
    return {e.player_id: e for e in b.entries}["x"]

def test_gap_g4_12():
    e = _dev_board(112.0)                  # fillers above 112: #0..#17 -> opportunity rank 19
    assert (e.consensus_rank, e.opp_rank) == (1, 19) and e.deviation is False

def test_gap_g4_14():
    e = _one(years_exp=1)
    assert e.model == "consensus" and e.modeled_xfp == pytest.approx(124.0)

def _weekly(rows):
    return pl.DataFrame({"player_id": [r[0] for r in rows], "team": ["AAA"] * len(rows),
                         "week": [r[1] for r in rows], "season_type": ["REG"] * len(rows),
                         "targets": [r[2] for r in rows], "carries": [0] * len(rows)})

def _patch(mp, **frames):
    for n, f in frames.items():
        mp.setattr(nflverse, n, lambda seasons, _f=f: _f)

def test_gap_g4_30(monkeypatch):
    # a kicker (or a QB who never ran) has no targets and no carries all year
    rows = [("00-K", w, 0) for w in range(1, 18)]
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    assert signals.trajectory_factors(2025)["00-K"].factor == 1.0

def test_gap_g4_31(monkeypatch):
    rows = [("00-W", w, w) for w in range(17, 0, -1)]      # the file lists week 17 first
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    t = signals.trajectory_factors(2025)["00-W"]
    assert t.recent_mean == pytest.approx(14.5) and t.factor == pytest.approx(1.2)

def test_gap_g4_34(monkeypatch):
    rows = [("00-W", w, w) for w in range(1, 18)]          # recent/season = 14.5/9 = 1.61 -> capped
    _patch(monkeypatch, player_stats_frame=_weekly(rows))
    assert signals.trajectory_factors(2025)["00-W"].factor == pytest.approx(1.2)
```

### test_gap_c.py (group 5)

```python
"""Gap tests, group 5 (ranks, ADP, value, tiers, flags, urgency). Invented players."""
from __future__ import annotations
from pathlib import Path
from types import SimpleNamespace
import csv, io
import pytest
from audible.config.loader import load_league
from audible.draft.board import build_board_from_lines, DraftEntry
from audible.draft.cheatsheet import (compute_tiers, is_counted_target, targets_line, render_csv,
                                      _row_class)
from audible.draft.urgency import (confidence, position_cliffs, detect_run, RosterNeed, the_call)
from audible.models import RawPlayerLine

CFG = load_league(Path(__file__).resolve().parents[1] / "leagues" / "<league A file>.toml")
def _wr(pid, pos="WR", rec_yd=1000.0, adp=None, extra=None):
    s = {"rec_yd": rec_yd, **(extra or {})}
    if adp is not None: s[CFG.adp_market] = adp
    return RawPlayerLine(pid, f"Made {pid}", pos, frozenset({pos}), "AAA", stats=s, years_exp=4)
def _by(lines): return {e.player_id: e for e in build_board_from_lines(CFG, lines).entries}

def test_gap_g5_02():
    assert _by([_wr("a", adp=0.0), _wr("b", adp=30.0, rec_yd=900.0)])["a"].adp is None

def test_gap_g5_07():
    # a QB pair and a WR pair with the same two scarcity values; the feed lists the QBs first
    by = _by([_wr("z", "QB", 1000.0), _wr("y", "QB", 600.0), _wr("a", "WR", 1000.0), _wr("b", "WR", 600.0)])
    assert [by[k].scarcity_rank for k in ("a", "z", "b", "y")] == [1, 2, 3, 4]

def test_gap_g5_08():
    by = _by([_wr("w2"), _wr("w1")])               # identical lines, fed in reverse id order
    assert by["w1"].consensus_rank == 1 and by["w2"].consensus_rank == 2

def test_gap_g5_09():
    assert min(e.vorp_rank for e in build_board_from_lines(CFG, [_wr("a"), _wr("b", rec_yd=900.0)]).entries) == 1

def test_gap_g5_10():
    from audible.draft.board import OpportunityXfp
    fill = [RawPlayerLine(f"f{i:02d}", f"F{i}", "WR", frozenset({"WR"}), "AAA",
                          stats={"rec_yd": (200.0 - 5 * i) * 10}, years_exp=4) for i in range(30)]
    x = RawPlayerLine("x", "X", "WR", frozenset({"WR"}), "AAA", stats={"rec_yd": 3000.0}, years_exp=4)
    b = build_board_from_lines(CFG, fill + [x], gsis_by_id={"x": "00-X"},
                               opp={"00-X": OpportunityXfp("00-X", 17, {"rec_yd": 1520.0})})
    e = {e.player_id: e for e in b.entries}["x"]
    assert (e.consensus_rank, e.opp_rank) == (1, 11) and e.deviation is False

def _entry(value, adp_rank=50, pid="a"):
    return DraftEntry(player_id=pid, name=f"Made {pid}", position="WR", eligible_positions=frozenset({"WR"}),
        team="AAA", model="consensus", points=100.0, modeled_xfp=0.0, carried=0.0, consensus=100.0,
        vorp=50.0, vorp_rank=1, consensus_rank=1, opp_rank=1, deviation=False, scarcity=30.0,
        scarcity_rank=1, adp=float(adp_rank) if adp_rank else None, adp_rank=adp_rank, value=value, flags=())

def _csv_row(entry):
    from audible.draft.cheatsheet import build_cheatsheet
    from audible.draft.board import DraftBoard
    cs = build_cheatsheet(DraftBoard("x", [entry]), CFG, "2026-12-26")
    return list(csv.DictReader(io.StringIO(render_csv(cs))))[0]

def test_gap_g5_11(): assert _csv_row(_entry(12))["target"] == "TARGET"
def test_gap_g5_12(): assert is_counted_target(_entry(12))
def test_gap_g5_13(): assert is_counted_target(_entry(15, adp_rank=200))
def test_gap_g5_14(): assert targets_line([_entry(15, adp_rank=200)]) == "1 targets within ADP top-200 (of 1 drafted-range players)"
def test_gap_g5_15(): assert _csv_row(_entry(-12))["target"] == "REACH"
def test_gap_g5_16(): assert _row_class(_entry(-12)) == "reach"
def test_gap_g5_17(): assert _row_class(_entry(12)) == "target"

def test_gap_g5_18():
    pts = [100, 99, 98, 97, 96, 95, 94, 93, 85]        # one drop of exactly 8.0 = the noise floor
    assert compute_tiers([float(p) for p in pts]) == [1] * 9

def test_gap_g5_19():
    kicker = [10.0, 9.5, 9.0, 8.5, 8.0, 7.0, 6.5]      # a flat position: one 1.0 step among 0.5s
    assert compute_tiers(kicker) == [1] * 7

def test_gap_g5_20():
    pts = [1000.0 - i for i in range(48)] + [500.0, 499.0]   # a 453-point cliff behind the 48th
    assert compute_tiers(pts, depth=48)[48:] == [1, 1]

def test_gap_g5_24():
    row = {"id": "p1", "name": "Made p1", "position": "WR", "vorp_rank": 1, "adp": 82.0,
           "grab_now": False, "fills_need": True}
    out = the_call([row], next_pick=72, needs={}, available_entries=[])      # 82.0 - 72 = 10.0 cushion
    assert out["pick"] is None and "priced to last" in out["why_none"]

def test_gap_g5_26(): assert confidence("TE") == "low"

def _rows(vorps, pos="WR"):
    return [SimpleNamespace(position=pos, vorp=v, player_id=f"p{i}") for i, v in enumerate(vorps)]
def test_gap_g5_27(): assert position_cliffs(_rows([100.0, 80.0, 79.0, 78.0, 77.0]), "WR") == []
def test_gap_g5_28():
    c = position_cliffs(_rows([100.0, 92.0, 91.0, 90.0, 89.0, 88.0]), "WR")
    assert [(x.after_rank, x.gap) for x in c] == [(1, 8.0)]
def test_gap_g5_29(): assert position_cliffs(_rows([10.0, 9.0, 8.0, 7.0, 3.0, 2.0, 1.0], "K"), "K") == []

def test_gap_g5_30():
    picks = [{"position": p} for p in ("QB", "QB", "RB", "WR")]       # four picks into the draft
    assert detect_run(picks)["run_position"] is None
def test_gap_g5_39(): assert RosterNeed("RB", 2, 3).short == 0
```

### test_gap_d.py (groups 6-7)

```python
"""Gap tests, groups 6 (joins, usage) and 7 (cheat sheet). Invented players."""
from __future__ import annotations
import csv, io
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import pytest
from audible.adapters import nflverse
from audible.adapters.cache import FrameCache
from audible.config.loader import load_league
from audible.crosswalk import Crosswalk
from audible.draft.board import DraftBoard, DraftEntry, build_board_from_lines
from audible.draft.cheatsheet import (build_cheatsheet, compute_tiers, render_csv, render_html,
                                      shown_in_position, POSITION_ROWS)
from audible.draft.opportunity import OpportunityXfp
from audible.draft.rookies import DraftCapital, load_draft_capital, name_key
from audible.draft.usage import UsageTable, load_usage
from audible.models import RawPlayerLine

pl = pytest.importorskip("polars")
REPO = Path(__file__).resolve().parents[1]
CFG = load_league(REPO / "leagues" / "<league A file>.toml")
B = load_league(REPO / "leagues" / "<league B file>.toml")

@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(nflverse, "FrameCache", lambda *a, **k: FrameCache(tmp_path))
    monkeypatch.setattr(nflverse, "_ORIGINS", {})
    monkeypatch.setattr(nflverse, "_EMPTY_ANSWERS", {}, raising=False)
    def install(**loaders):
        for p in tmp_path.glob("*"):
            if p.is_file(): p.unlink()
        nflverse._EMPTY_ANSWERS.clear()
        monkeypatch.setattr(nflverse, "_require_nflreadpy", lambda: SimpleNamespace(**loaders))
    return install

def _line(pid, pos="WR", **kw):
    return RawPlayerLine(pid, kw.pop("name", pid), pos, frozenset({pos}), "AAA",
                         stats=kw.pop("stats", {"rec_yd": 300.0}), ids=kw.pop("ids", {}),
                         years_exp=kw.pop("years_exp", 3))
def _ids(rows):
    cols = ("sleeper_id", "gsis_id", "pfr_id")
    return pl.DataFrame({c: [r.get(c) for r in rows] for c in cols}, schema={c: pl.String for c in cols})

# ---- group 6 -------------------------------------------------------------------------------
def test_gap_g6_09():
    xw = Crosswalk([{"sleeper_id": "9004", "gsis_id": "00-OK"}])
    assert xw.resolve(_line(" 9004 ")).gsis_id == "00-OK"

def test_gap_g6_11():
    assert Crosswalk([]).resolve_all([]).match_rate == 0.0

def test_gap_g6_12(fake):
    stats = pl.DataFrame({"player_id": ["00-Q"] * 2, "week": [1, 2], "target_share": [0.0, 0.0],
                          "air_yards_share": [0.0, 0.0]})
    fake(load_ff_playerids=lambda: _ids([{"sleeper_id": "9001", "gsis_id": "00-Q", "pfr_id": "QbQb00"}]),
         load_player_stats=lambda s, summary_level: stats)
    assert load_usage(2025, 2026, byes={}).get("9001").target_share == 0.0

def test_gap_g6_15(fake):
    rows = [("2026-12-17T07:00:00Z", "AAA", " 00-P", "WR", 3), ("2026-12-17T07:00:00Z", "AAA", "00-P", "WR", 1)]
    dc = pl.DataFrame({"dt": [r[0] for r in rows], "team": [r[1] for r in rows], "gsis_id": [r[2] for r in rows],
                       "pos_abb": [r[3] for r in rows], "pos_name": [r[3] for r in rows],
                       "pos_slot": [1] * 2, "pos_rank": [r[4] for r in rows]})
    fake(load_ff_playerids=lambda: _ids([{"sleeper_id": "9401", "gsis_id": "00-P", "pfr_id": "PadPa00"}]),
         load_depth_charts=lambda s: dc)
    assert load_usage(2025, 2026, byes={}).get("9401").depth_slot == "WR1"

def test_gap_g6_23():
    assert UsageTable({}, {"AAA": 5}).bye(None) is None

def test_gap_g6_32():
    cap = DraftCapital(1, 3, "DE", "AAA")
    rook = _line("r1", "DL", name="Made Edge", years_exp=0)
    b = build_board_from_lines(CFG, [rook], dc_by_name={name_key("Made Edge", "DE"): cap})
    assert "R1.003" in b.entries[0].flags

def test_gap_g6_35(monkeypatch):
    import audible.adapters.sleeper as sl
    import audible.crosswalk as cw
    import audible.draft.board as bd
    lines = [_line("w1", name="Made W1", stats={"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0}),
             _line("q1", "QB"), _line("r1", "RB"), _line("t1", "TE")]
    class FakeSleeper:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raw_player_lines(self, config, season): return lines
    monkeypatch.setattr(sl, "SleeperAdapter", FakeSleeper)
    monkeypatch.setattr(cw.Crosswalk, "from_nflverse", classmethod(lambda cls: cls([{"sleeper_id": "w1", "gsis_id": "00-W1"}])))
    monkeypatch.setattr(bd, "season_opportunity", lambda seasons: {"00-W1": OpportunityXfp("00-W1", 17, {"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0})})
    monkeypatch.setattr(bd, "trajectory_factors", lambda s: {})
    monkeypatch.setattr(bd, "team_vacated_shares", lambda a, b: {})
    monkeypatch.setattr(bd, "current_team_by_gsis", lambda s: {})
    monkeypatch.setattr(bd, "load_draft_capital", lambda s: ({}, {}))
    e = {e.player_id: e for e in bd.build_board(CFG).entries}["w1"]
    assert e.modeled_xfp == pytest.approx(124.0)      # the id map, not the catalog, supplied his gsis id

def test_gap_g6_39(fake):
    picks = pl.DataFrame({"round": [1], "pick": [3], "position": ["WR"], "team": ["AAA"],
                          "gsis_id": [" 00-R1"], "pfr_player_name": ["Made Rook"]})
    fake(load_draft_picks=lambda seasons: picks)
    by_gsis, _ = load_draft_capital(2026)
    assert set(by_gsis) == {"00-R1"}

# ---- group 7 -------------------------------------------------------------------------------
def _e(pid, pos="QB", pts=100.0, vorp=50.0, scar=30.0, vr=1, value=5, adp_rank=None):
    return DraftEntry(player_id=pid, name=f"Made {pid}", position=pos, eligible_positions=frozenset({pos}),
        team="AAA", model="consensus", points=pts, modeled_xfp=0.0, carried=0.0, consensus=pts,
        vorp=vorp, vorp_rank=vr, consensus_rank=vr, opp_rank=vr, deviation=False, scarcity=scar,
        scarcity_rank=vr, adp=float(adp_rank) if adp_rank else None, adp_rank=adp_rank, value=value, flags=())
def _sheet(entries, cfg=B):
    return build_cheatsheet(DraftBoard("x", entries), cfg, "2026-12-26")
def _many(n, pos="QB", **kw):
    return [_e(f"p{i:03d}", pos, pts=500.0 - i, vorp=500.0 - i, vr=i + 1, **kw) for i in range(n)]

def test_gap_g7_02():
    cs = _sheet(_many(60, value=0))
    assert sum(shown_in_position(cs, "QB")) == 40

def test_gap_g7_03():
    cs = _sheet(_many(60, value=0))
    assert shown_in_position(cs, "QB")[40] is False       # the 41st is not printed

def test_gap_g7_08():
    html = render_html(_sheet(_many(100, value=0)))
    assert "20 players not shown" in html.split("By position")[0]

def test_gap_g7_09():
    html = render_html(_sheet(_many(81, value=0)))
    assert "1 player not shown" in html.split("By position")[0]

def test_gap_g7_11():
    row = list(csv.DictReader(io.StringIO(render_csv(_sheet([_e("a", vorp=50.0, scar=30.0)])))))[0]
    assert (row["vorp"], row["scarcity"]) == ("50.0", "30.0")

def test_gap_g7_12():
    row = list(csv.DictReader(io.StringIO(render_csv(_sheet([_e("a")])))))[0]
    assert row["overall"] == "1"

def test_gap_g7_13():
    row = list(csv.DictReader(io.StringIO(render_csv(_sheet([_e("a", value=0, adp_rank=100)])))))[0]
    assert row["value"] == "0"

def test_gap_g7_14():
    html = render_html(_sheet([_e("a", value=5, adp_rank=100)]))
    assert ">+5<" in html.split("By position")[0]

def test_gap_g7_27():
    html = render_html(_sheet([_e("a")]))
    assert "<td>QB1</td>" in html.split("By position")[0]

def test_gap_g7_29():
    # 48 players 10 points apart with one 12-point step at the 6th, then a 150-player tail
    head = [1000.0 - 10 * i - (2 if i >= 5 else 0) for i in range(48)]
    tail = [head[-1] - 0.1 * (j + 1) for j in range(150)]
    assert compute_tiers(head + tail) == [1] * 198
```
