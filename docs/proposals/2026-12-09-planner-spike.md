release: v0.5.0
objective: v0.5.0 makes the 2027 in-season lineup tabs answerable and buildable: Audible can read one week's projections per league, place a roster into legal slots, and say which of the pitch's data assumptions (A1, A2, A3) hold, all read-only.
base: 9810c8b

## Story S1: Legal-lineup solver

```job
repo: eyanric/audible
handoff: handoffs/audible/S1.md
approved: PROPOSED, not approved
needs: none
exclusive: eyanric/audible#lineup-solver
claims: src/audible/lineup.py
# new: src/audible/lineup.py
claims: tests/test_lineup.py
# new: tests/test_lineup.py
# requirement: "The legal-lineup solver is small (slot eligibility is already in the configs), but tests must pin superflex and IDP_FLEX."
# runs-on: lanes
```

````handoff
# Legal-lineup solver (Tier B)

## Why
The 2027 lineup tab needs "the projected-best legal lineup" for a roster. Nothing in `src/audible` does that today: `draft/ordering.py` prices slots for drafting, not for filling a week's lineup. The pitch says the solver is small and that tests must pin superflex and IDP_FLEX. It is pure, deterministic math, so it gets no model call and no network.

## Paths
- New: `src/audible/lineup.py`, `tests/test_lineup.py`.
- Read: `src/audible/config/schema.py` (`LeagueConfig.starting_slots`, `slot_eligibility`, `slot_counts`), `leagues/sleeper_boyfun.toml` (SUPER_FLEX, FLEX, IDP_FLEX), `leagues/espn_davis_drive.toml`, `src/audible/idp.py`.
- Do not touch: `src/audible/draft/usage.py` and its tests, `CHANGELOG.md`, any other existing file.

## Steps
1. Read `slot_eligibility` and `starting_slots` in the four `leagues/*.toml` files and note which slot names each league uses and which positions each accepts.
2. In `src/audible/lineup.py` define a frozen dataclass `Candidate(player_id, name, eligible_positions, points)` and a frozen dataclass `Lineup(assignments, total, bench)`, where `assignments` maps each starting slot (a slot repeated in `starting_slots` gets its own index, such as `RB#1`) to a player id or `None`.
3. Implement `best_lineup(config, candidates)`: an exact maximum-total assignment of candidates to `config.starting_slots`, honouring `config.slot_eligibility`. A player fills at most one slot. A slot left empty (nobody eligible) is reported as `None`, never filled illegally. Pure Python, no new dependency (the roster is at most about 30 players and 12 slots, so an exact search with pruning or a Hungarian assignment is enough).
4. Make ties deterministic: equal totals resolve by a fixed order (higher single-slot points first, then player id ascending). The same input must give the same output on every run.
5. Implement `lineup_diff(current, best)` returning the swaps, the point gain, and `gain == 0.0` when the current lineup is already best.
6. In `tests/test_lineup.py`, pin: (a) a SUPER_FLEX slot takes a second QB over a worse RB/WR/TE, using the `sleeper_boyfun` config; (b) in a 1-QB config (`espn_davis_drive`) a second QB is never placed; (c) IDP_FLEX takes the best remaining DL, LB or DB, and a DL cannot fill a DB slot; (d) FLEX takes RB, WR or TE only; (e) an empty slot stays `None`; (f) two equal-point candidates give the same assignment when the input order is reversed; (g) the result is no worse than a brute-force check on a small hand-built roster.
7. Run `uv run pytest tests/test_lineup.py`, `uv run ruff check src/audible/lineup.py tests/test_lineup.py` and `uv run pyright src/audible/lineup.py`. Commit only the two new files.

## Done means
- `src/audible/lineup.py` exposes `best_lineup`, `lineup_diff`, `Candidate`, `Lineup`; `tests/test_lineup.py` covers cases (a) to (g) and passes offline.
- ruff and pyright are clean on the two files.
- `git diff --stat` against the base shows only the two new files.
- No league name appears in `lineup.py` (behaviour comes from the config only).

## Rules
- Read-only advice only: no platform writes, no network, no model calls, no new dependency.
- No league-specific branches in logic.
- Do not edit `CHANGELOG.md` or any existing file.

## Summary
Report the test counts, the command output for the three checks, and any league slot the solver could not express.
````

## Story S2: Weekly Sleeper projections scored under the league's config

```job
repo: eyanric/audible
handoff: handoffs/audible/S2.md
approved: PROPOSED, not approved
needs: none
exclusive: eyanric/audible#sleeper-weekly
claims: src/audible/adapters/sleeper.py
claims: tests/test_sleeper_weekly.py
# new: tests/test_sleeper_weekly.py
claims: tests/fixtures/sleeper_projections_week_sample.json
# new: tests/fixtures/sleeper_projections_week_sample.json
# requirement: "(ESPN's per-league projected total; Sleeper's projection recomputed under BoyFun's verified scoring)"
# runs-on: lanes
```

````handoff
# Weekly Sleeper projections, scored by the league config (Tier B)

## Why
The lineup tab needs a week's projected points per player for BoyFun, recomputed from the raw line under the league's own scoring, never from Sleeper's precomputed `pts_*`. `SleeperAdapter.get_projections(season, position, week)` already fetches one week's rows, but `raw_player_lines` and `player_projections` only read the season (no week argument). Nothing yet turns a week's rows into scored players.

## Paths
- Edit: `src/audible/adapters/sleeper.py` (add a week-aware path next to `raw_player_lines` and `player_projections`).
- New: `tests/test_sleeper_weekly.py`, `tests/fixtures/sleeper_projections_week_sample.json`.
- Read: `tests/fixtures/sleeper_projections_sample.json` and `tests/fixtures/sleeper_players_sample.json` (shape of the rows and the catalog), `tests/test_adapters.py` (how the adapter is tested offline), `src/audible/scoring/engine.py`, `src/audible/providers/base.py`.
- Do not touch: `src/audible/draft/usage.py` and its tests, `CHANGELOG.md`.

## Steps
1. Read `get_projections`, `raw_player_lines` and `player_projections` in `adapters/sleeper.py`, and the existing offline adapter tests, to see how a test injects rows without a network.
2. Add an optional `week: int | None = None` parameter to `raw_player_lines` that is passed to `get_projections`; with `week=None` behaviour and the disk-cache key stay exactly as today (the existing tests must pass unchanged).
3. Add `weekly_player_projections(config, week, season=None) -> list[PlayerProjection]` that scores each week line with `score_stat_line(line.stats, config.scoring_for(line.primary_position))`. It never reads a `pts_*` field.
4. Build `tests/fixtures/sleeper_projections_week_sample.json` by copying the row shape of the existing season sample (same keys, `player_id`, `stats`), with a handful of players across QB, RB, WR, TE, K, DEF and DL/LB/DB including IDP keys (`idp_tkl_solo`, `idp_sack`). Note in the test file that the fixture is hand-shaped from the season sample and that story S3 replaces it with a real week's response.
5. In `tests/test_sleeper_weekly.py` test: points equal the hand-computed value under `leagues/sleeper_boyfun.toml`; an IDP player is scored from `idp_*` keys; changing a scoring weight in a copied config changes the points; a row carrying a wrong `pts_half_ppr` is ignored; the week reaches the request path and the cache key (`_w{week}`), checked by stubbing the adapter's `_get`.
6. Run `uv run pytest tests/test_sleeper_weekly.py tests/test_adapters.py`, then `uv run ruff check src tests` and `uv run pyright`. Commit.

## Done means
- `weekly_player_projections` exists, is covered by tests that pass offline, and `tests/test_adapters.py` and `tests/test_scoring.py` pass unchanged.
- A grep of the new code finds no read of `pts_` fields.
- ruff and pyright are clean.
- The diff touches only `adapters/sleeper.py` and the two new test files.

## Rules
- Read-only: no platform writes. No network in tests.
- Do not change season behaviour or the season cache key.
- No league-specific branches; scoring comes from the config.
- Do not edit `CHANGELOG.md`.

## Summary
List the new function's signature, the tests added, and any field in the real week response that the fixture could not show.
````

## Story S3: Spike A2, does Sleeper serve weekly projections with IDP lines?

```job
repo: eyanric/audible
handoff: handoffs/audible/S3.md
approved: PROPOSED, not approved
needs: none
exclusive: eyanric/audible#spike-a2
claims: scripts/probe_weekly_sleeper.py
# new: scripts/probe_weekly_sleeper.py
claims: docs/spike-a2-sleeper-weekly.md
# new: docs/spike-a2-sleeper-weekly.md
# requirement: "**A2 (riskiest): BoyFun has weekly projections, IDP included.**"
# requirement: "**Kill:** no IDP lines, or no weekly lines. BoyFun then gets flags only."
# runs-on: frost
```

````handoff
# Spike A2: Sleeper weekly projections with IDP (Tier A)

## Why
A2 is the pitch's riskiest assumption: that `api.sleeper.com` serves weekly projections for BoyFun's IDP positions. It needs one read-only call for one week and a recorded answer. It runs on Frost because the lanes have no network beyond PyPI and npm. It needs no secret: the Sleeper endpoints are open. Kill criterion (registered with Eric's approval): no IDP lines, or no weekly lines, and BoyFun gets flags only. Eric accepts or rejects the undocumented source's missing terms at approval, not in this story.

## Paths
- New: `scripts/probe_weekly_sleeper.py`, `docs/spike-a2-sleeper-weekly.md`.
- Read: `src/audible/adapters/sleeper.py` (`get_projections` already takes `week`), `leagues/sleeper_boyfun.toml`, `docs/STATE.md` (Sleeper section), `CLAUDE.md` (principle 6).
- Do not touch: `src/audible/draft/usage.py` and its tests, `CHANGELOG.md`, any other existing file. Spike code is thrown away, so it lives in `scripts/` and never imports from the app beyond the adapter.

## Steps
1. Read `get_projections` and confirm the URL it builds, then confirm against the live endpoint, not memory, that a week path returns rows (principle 6).
2. Write `scripts/probe_weekly_sleeper.py`: for a `--season` and `--week` argument and each of QB, RB, WR, TE, K, DEF, DL, LB, DB, it makes one `get_projections(season, position, week)` call and prints, per position, the row count, how many rows have a non-empty `stats` map, and which of `idp_tkl_solo`, `idp_tkl_ast`, `idp_sack`, `idp_int`, `idp_ff`, `idp_fum_rec` appear. It writes nothing to Sleeper and must not use the disk cache for the verdict (force a fresh read).
3. Run it for week 14 of 2026 (the current week), then for one later week (15, 16 and 17) to answer A3 for Sleeper: do weeks after the current one return lines?
4. In `docs/spike-a2-sleeper-weekly.md` record the date and time, the exact commands, the counts per position per week, a verdict line `A2: PASS` or `A2: KILLED (no IDP lines | no weekly lines)`, and an A3-Sleeper line `weeks served after the current week: <list>`. Quote the response keys you saw; do not paste whole responses.
5. Name in the doc which keys of a real week row differ from the hand-shaped fixture that story S2 adds, so a later story can replace that fixture with a real one. Create no fixture file here.
6. Run `uv run ruff check scripts/probe_weekly_sleeper.py`. Commit the script and the doc.

## Done means
- `docs/spike-a2-sleeper-weekly.md` holds a dated verdict for A2 and an A3-Sleeper line, backed by per-position counts from a real call.
- The script runs read-only and takes `--season` and `--week`.
- The diff is only the two new files.

## Rules
- Read-only: no writes to Sleeper. No more than 40 requests in the run.
- No bulk catalog fetch (`/players/nfl` stays at most once a day).
- Report a kill as a kill; do not soften it. Do not edit the leagues.
- Do not edit `CHANGELOG.md`.

## Summary
First line the A2 verdict. Then the per-week table and anything unexpected in the response shape.
````

## Story S4: Spike A1, does ESPN serve each league's weekly projected total?

```job
repo: eyanric/audible
handoff: handoffs/audible/S4.md
approved: PROPOSED, not approved
needs: none
exclusive: eyanric/audible#spike-a1
claims: scripts/probe_weekly_espn.py
# new: scripts/probe_weekly_espn.py
claims: docs/spike-a1-espn-weekly.md
# new: docs/spike-a1-espn-weekly.md
claims: tests/fixtures/espn_weekly_projection_sample.json
# new: tests/fixtures/espn_weekly_projection_sample.json
# requirement: "**A1: ESPN serves each league's weekly projected total through Audible's adapters, with today's cookies.**"
# requirement: "**Kill:** missing for a league. That league gets flags only."
# runs-on: frost
```

````handoff
# Spike A1: ESPN weekly projected totals, per league (Tier A)

## Why
A1 is untested for weekly use: STATE.md's ESPN projection checks were season-level samples. The lineup tab for Danger Zone, Davis Drive and Green Hope needs each league's own weekly projected total. This runs on Frost because it needs ESPN session cookies. Kill criterion (registered with Eric's approval): a league with no weekly projected total gets flags only.

## Paths
- New: `scripts/probe_weekly_espn.py`, `docs/spike-a1-espn-weekly.md`, `tests/fixtures/espn_weekly_projection_sample.json`.
- Read: `src/audible/adapters/espn.py` (`EspnAdapter.for_league`, `_request`/`_get`, `pool_filter`, `_projected_stat_set`, `_live_points`), `docs/STATE.md` (ESPN auth section), `leagues/espn_danger_zone.toml`, `leagues/espn_davis_drive.toml`, `leagues/espn_green_hope.toml`.
- Do not touch: `src/audible/draft/usage.py` and its tests, `CHANGELOG.md`, any other existing file. No adapter edit: the probe calls the adapter's existing request helpers from the script.

## Steps
1. Read how `EspnAdapter.for_league(config)` picks cookies: Green Hope is on the second ESPN account and names its own env keys through the config, so the probe must go through `for_league` and never export cookies into the shell.
2. Write `scripts/probe_weekly_espn.py`: for a league key and `--week`, it opens `EspnAdapter.for_league(cfg)`, requests the player view with `scoringPeriodId` set to the week, and prints how many players carry a projected stat set for that period (the stat-set whose `statSourceId` is the projection and whose `scoringPeriodId` equals the week) and whether each carries a league-applied total (`appliedTotal`). Verify the exact view name and the stat-set fields against the live response before relying on them (principle 6); the season projection path uses `kona_player_info`, and the weekly path may differ.
3. Run it for each of the three ESPN leagues for week 14, then for one later week (15) to answer A3 for ESPN. A 401 is reported as "ESPN 401 for league X" with the league key and the env key names the adapter read, never their values.
4. Save one league's trimmed response (at most 10 players, no cookie, no SWID, no owner or team names, no personal data) to `tests/fixtures/espn_weekly_projection_sample.json` so a later lanes story can parse the weekly shape offline.
5. In `docs/spike-a1-espn-weekly.md` record the date, the commands, a per-league table (players with a weekly projection, with an applied total), a verdict line per league `A1 <league>: PASS` or `A1 <league>: KILLED (flags only)`, and the A3-ESPN line for week 15.
6. Run `uv run ruff check scripts/probe_weekly_espn.py`. Run `git diff --stat` and `grep -rn "swid\|espn_s2" tests/fixtures/espn_weekly_projection_sample.json` (case-insensitive) to confirm no credential reached the fixture. Commit.

## Done means
- `docs/spike-a1-espn-weekly.md` has a verdict for each of the three leagues backed by counts from a real call, plus an A3-ESPN line.
- The fixture holds no cookie, SWID, owner or team name.
- The diff is only the three new files, and no secret value is printed in the output or the doc.

## Rules
- Read-only: no writes to ESPN, one request per league per week at most.
- Never print an environment variable or a cookie value.
- Report a kill as a kill. Do not edit the leagues' TOML files to chase a gap.
- Do not edit `CHANGELOG.md`.

## Summary
First line one verdict per league. Then the table and the weekly response keys the later parser needs.
````

## Story S5: Gate in-season use on scoring drift only

```job
repo: eyanric/audible
handoff: handoffs/audible/S5.md
approved: PROPOSED, not approved
needs: none
exclusive: eyanric/audible#scoring-only-gate
claims: src/audible/cli.py
claims: tests/test_verify_scoring_only.py
# new: tests/test_verify_scoring_only.py
# requirement: "**Gate only on scoring drift.** Structure rows such as `draft_slot` and `draft_rounds` are draft-only and must not block in-season use."
# runs-on: lanes
```

````handoff
# verify-scoring --scoring-only for in-season use (Tier B)

## Why
Today `verify-scoring` exits 1 on any scoring drift or any structure row (`cli.py`, `cmd_verify_scoring` and `cmd_verify_scoring_espn`). In season, `draft_slot` and `draft_rounds` are draft-only facts, so a lineup tab that gates on the exit code would block on rows that do not matter. The pitch says to gate only on scoring drift. BoyFun's config has moved three times under the live league, so the scoring check itself must stay strict.

## Paths
- Edit: `src/audible/cli.py` (`cmd_verify_scoring`, `cmd_verify_scoring_espn`, the `verify-scoring` parser at `build_parser`).
- New: `tests/test_verify_scoring_only.py`.
- Read: `tests/test_sleeper_scoring_drift.py`, `tests/test_verify_seat_output.py`, `tests/test_verify_slot_eligibility.py` (how the commands are tested offline with stubbed adapters).
- Do not touch: `src/audible/draft/usage.py` and its tests, `CHANGELOG.md`, the adapters.

## Steps
1. Read `cmd_verify_scoring`, `cmd_verify_scoring_espn`, `_print_drift`, `_print_structure`, and the existing offline tests that stub the adapters.
2. Add a `--scoring-only` flag to the `verify-scoring` subparser (default off, so today's exit codes are unchanged).
3. With the flag on, the exit code is 1 only for scoring drift (and, for ESPN, the reception-points mismatch, which is scoring); structure and seat rows are still printed but labelled `(not gating)` and do not change the exit code. The `EspnDataError` exit 2 for disagreeing round derivations stays as it is.
4. In `tests/test_verify_scoring_only.py`, stub the adapters and test: without the flag, a `draft_rounds` row gives exit 1 (unchanged); with the flag, the same row gives exit 0 and is printed; with the flag, one scoring drift row still gives exit 1; for ESPN, a PPR mismatch still gives exit 1 with the flag.
5. Run `uv run pytest tests/test_verify_scoring_only.py tests/test_sleeper_scoring_drift.py tests/test_verify_seat_output.py tests/test_verify_slot_eligibility.py`, then `uv run ruff check src tests` and `uv run pyright`. Commit.

## Done means
- `audible verify-scoring <key> --scoring-only` exits 0 on a structure-only difference and 1 on scoring drift, proven by the new tests.
- Without the flag every existing exit code is unchanged, and the four existing verify tests pass untouched.
- ruff and pyright are clean; the diff is `cli.py` plus one new test file.

## Rules
- No change to what is compared, to the leagues' TOML files, or to the adapters.
- No platform writes. The tests run offline with stubs.
- Do not edit `CHANGELOG.md`.

## Summary
State the flag's help text, the exit-code table with and without the flag, and the tests added.
````

## Story S6: Walking skeleton: BoyFun's best legal lineup for a week

```job
repo: eyanric/audible
handoff: handoffs/audible/S6.md
approved: PROPOSED, not approved
needs: none
exclusive: eyanric/audible#lineup-skeleton
claims: src/audible/cli.py
claims: tests/test_lineup_cli.py
# new: tests/test_lineup_cli.py
# requirement: "Eric's roster, the projected-best legal lineup, and its difference from his current lineup;"
# requirement: "No writes to ESPN or Sleeper. Audible never sets a lineup or files a waiver claim."
# runs-on: lanes
# depends: S1 S2 S5
```

````handoff
# audible lineup: roster, best legal lineup, difference from current (Tier B)

## Why
The pitch's walking skeleton is a roster, the projected-best legal lineup, and its difference from the current lineup, plus one flag for a player who is out. The pitch builds it for Danger Zone (ESPN), but ESPN's weekly shape is still unknown until spike A1 (S4) is run. BoyFun's data (Sleeper rosters, the S2 weekly projections, the S1 solver) is all in hand and open, so this story builds the skeleton end to end for Sleeper as a CLI, read-only. The ESPN version follows in the next stage once A1 reports.

## Paths
- Edit: `src/audible/cli.py` (new `lineup` subcommand, placed after the `verify-scoring` parser that S5 also touches).
- New: `tests/test_lineup_cli.py`.
- Uses: `src/audible/lineup.py` (S1), `SleeperAdapter.weekly_player_projections` (S2), `SleeperAdapter.get_rosters` and `get_players_catalog` (existing).
- Do not touch: `src/audible/draft/usage.py` and its tests, `CHANGELOG.md`.

## Steps
1. Read `src/audible/lineup.py` and `weekly_player_projections` as merged, and `SleeperAdapter.get_rosters` (the roster dict carries `players`, `starters`, `roster_id`, `owner_id`).
2. Add `audible lineup <league> --week N --roster-id R` for a Sleeper league only (an ESPN key exits with a message that ESPN lands in the next stage). It reads the roster, builds `Candidate`s from the weekly projections for the roster's players, and runs `best_lineup`.
3. Print: the roster, the projected-best lineup slot by slot with points and the total, the current starters from the roster's `starters` list with their total, and the difference as `Sleeper projects +N over your current starter` for each swap (no imperative wording, no claim the choice wins).
4. Add one flag column: a rostered player whose catalog `injury_status` is `Out`, `IR` or `Doubtful` is marked, with the status text as the platform gives it. A player with no weekly projection is listed as "no projection", never as zero.
5. Do not add any write to Sleeper and do not add a function that could set a lineup.
6. In `tests/test_lineup_cli.py`, stub the adapter (no network) with a small roster built from `tests/fixtures/sleeper_players_sample.json` and the week fixture from S2, and test: the printed best lineup, the `+N` line equals the solver's gain, a zero gain prints "already the projected best", an out player is flagged, a player with no projection prints "no projection", and an ESPN league key exits non-zero with the message.
7. Run `uv run pytest tests/test_lineup_cli.py tests/test_lineup.py tests/test_sleeper_weekly.py`, `uv run ruff check src tests` and `uv run pyright`. Commit.

## Done means
- `uv run audible lineup sleeper_boyfun --week 14 --roster-id <n>` prints the roster, best legal lineup, current lineup and the per-swap `+N`, proven offline by the new tests against stubs.
- Every row's wording is "Sleeper projects +N", never an instruction.
- No code path calls a Sleeper write endpoint (the diff adds only GET calls).
- ruff and pyright are clean; the diff is `cli.py` plus one new test file.

## Rules
- Read-only: no platform writes, no model calls, no secrets.
- Do not edit the scoring, the solver or the adapters; if one is wrong, stop and say so.
- Do not change any draft cockpit behaviour.
- Do not edit `CHANGELOG.md`.

## Summary
Show one sample output from the stubbed run, the tests added, and what the Sleeper catalog gives for injury status.
````
