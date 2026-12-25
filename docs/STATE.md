# audible — carry-forward state

**Read this first. Rewrite it as your final commit.**

This file exists because the previous carry-forward lived outside the repo, so the session that
needed to update it could not reach it. Everything a new session needs to avoid re-deriving
settled facts belongs here, in the repo, versioned with the code it describes.

Rules for editing:

- **Verified facts only.** If it was measured against a live API, say so and give the number.
- **Record the decision, not just the finding.** "Flagged not fixed" is the useful half.
- **Delete what stops being true.** A stale line here is worse than no line.
- A line about Haven, the cluster or a live platform that the writer could not check says
  "not checked since <date>" and is never asserted as current.

Last rewritten **2026-12-15 (UTC)**, at release 0.4.1, by the docs job for story 20268. Every fact
below was read from a file in the repo that day or carried forward from the 2026-12-09 rewrite; carried
facts keep their own dates. On this tree (Debian 12, CPython 3.12, no Chromium installed) `uv run pytest`
without `tests/test_ui_desktop.py` and the one CDP test in `tests/test_linux_ports.py` gave
**591 passed, 1 skipped, 1 xfailed**; those browser tests fail here for want of Chromium, so the
full-suite figure is the controller's. `uv run audible verify-scoring sleeper_boyfun` read the live
Sleeper league on 2026-12-15 and reported scoring (72 keys) and structure faithful.

---

## Where things stand

No draft is pending: all four 2026 drafts are over. The next time a draft screen can matter is the
2027 drafts; the only thing that can change an in-season week is League A's config.

Shipped (details in `CHANGELOG.md` and `docs/release-notes/`):

- **0.2.0** Linux-ready; versioning files.
- **0.3.0** The Call ranks value first, in `recommend`'s own order. The Call, `survives_by` and
  `survival_arithmetic` measure to the pick after the one being made. League A's seven IDP weights and
  `draft_rounds` (19 -> 20) match the live league as read 2026-12-08. `verify_structure` checks
  same-name slot eligibility. `SPECIALIST_GAP` quotes measured figures.
- **0.3.1** When every player with value is priced to last, The Call names `recommend`'s pick if it has
  value and an ADP (`fallback_took_recommend`). Eric chose this on 2026-12-08.

- **0.4.0** `verify_structure` checks FLEX (ESPN, Sleeper) and SUPER_FLEX (Sleeper) eligibility against quoted
  platform sources; STATE.md rewritten.
- **0.4.1** Releases are tagged and published by Haven's lane controller; a `VERSION` file joins the version
  checks; the planner spike proposal for v0.5.0 (`docs/proposals/`).

News: `docs/pitches/news-decisions.md` is approved (2026-12-13) and says no Audible build this season; the news
arm joins the 2027 lineup build. The existing pipeline (`src/audible/news/`) stays display-only.

The Call and `recommend` still differ at a few turns (dry run on the pinned boards, 0.3.1 gate F3:
Davis Drive 3 of 128, Green Hope 4 of 128, BoyFun 30 of 200). They share the effective score; `recommend`
orders through `recommendation_order` (`draft/ordering.py`), which keeps a specialist from being promoted
by discounting the players around it.

## The leagues

| key | platform / id | shape | market | seat | draft |
|---|---|---|---|---|---|
| `sleeper_boyfun` | Sleeper `1361543954771738624` | 10-team, half-PPR, SUPERFLEX, IDP, 20 rounds | `adp_idp` | derived | complete |
| `espn_danger_zone` | ESPN `485267278` | 10-team, full PPR, 16 rounds | `adp_ppr` | 6 | complete |
| `espn_davis_drive` | ESPN `6012` | 8-team, 1-QB, half-PPR WR/TE, 0.0 RB, 16 rounds | `adp_half_ppr` | 8 | complete |
| `espn_green_hope` | ESPN `73131979` | 8-team, 1-QB, STANDARD (zero PPR), 16 rounds | `adp_std` | 6 | complete (2026-09-08) |

The cockpit addresses, per-league deployments and the Haven side are not in this table: not checked
since 2026-09-06.

`espn_green_hope` is the only league on the **second ESPN account**: it names `ESPN_SWID_ESPN2` /
`ESPN_S2_ESPN2` (`espn_swid_env` / `espn_s2_env`), and `EspnAdapter.for_league(config)` threads those
key NAMES, not values, so a missing key fails loudly rather than serving the default account.
Both accounts live in `.env` at once and one process serves either. Measured 2026-09-05/06, the
accounts were strictly disjoint (league `6012` and `485267278` answered 200 for account 1 and 401 for
account 2; `73131979` the reverse; a bad id answers 400); not re-measured since. **Do not go back to
exporting cookies into a shell**: one process then serves one account.

It is also the only **zero-PPR** league (`statId 53` absent from its live scoring), and pays six-point
passing TDs and raw passing yards (`statId 3`).

**The seat is derived, not trusted.** Order is `--slot` > live derivation (SWID against
`teams[].owners`) > config pin; `slot_source` says which. `verify_structure` reports a `draft_slot`
row, so a wrong pin is a non-zero exit from `verify-scoring`. Green Hope's commissioner re-drew the
order on 2026-09-07 (seat 1 -> 6) and only that check noticed. Danger Zone's pin was 5 against a derived
6 and is 6 now. An order that moved once can move again: check the derived seat before each draft.

**Only `espn_green_hope` sets `draft_starts_at`** (`config/schema.py`). It exists because the stale-pick
detector needs an anchor that does not ride ESPN's response. Set it, with an explicit UTC offset, for
every league's 2027 draft. Green Hope's value is a past instant kept as the regression's coordinate.

`.env` key names (`.env.example`): `ESPN_SWID`, `ESPN_S2`, `ESPN_SWID_ESPN2`, `ESPN_S2_ESPN2`, `MCP_AUTH_TOKEN`
(leave empty; the public route is gated elsewhere). There is no model API key and there will not be one.
Other variables the code reads: `AUDIBLE_ESPN_NAME_MATCH`, `AUDIBLE_NEWS_POLL`, `AUDIBLE_NEWS_DIR`.

---

## ESPN live picks: the feed served none, so picks are entered by hand

Measured on the 2026-09-08 Green Hope draft and replayed in `tests/test_recorded_draft_window.py`
(572 polls lifted from the pod log): the forced full body fired every sixth poll all through the draft
(`DRAFT_FULL_BODY_EVERY = 6`), and every one of them, for the 35 minutes the draft ran, was an
all-placeholder slate. Picks appeared in one step, on a full-body poll, 16 seconds BEFORE the ETag
advanced. **The ETag was never the cause**, and the earlier "validate whether the ETag advances" item
is refuted. An earlier note says 2026-08-30 (league 6012) looked the same. Until there is another data
source, mirror every pick by hand, in order. Manual picks are real picks and advance the clock.

The stale-pick detector had a hole of its own: `drafting_since` armed only on `draftDetail.inProgress`,
which rides the same response as the picks, so the cockpit served `sync: live`, `picks_stale: false`
through the whole draft after 30,680 successful polls and zero errors. It is now also armed from the
wall clock against `draft_starts_at` (`draft/service.py`, `3263084`). A league with no
`draft_starts_at` still depends on the feed saying the draft started.

## ESPN — verified, do not re-derive

### Auth and transport

- `League(league_id, year, espn_s2, SWID)` (braces kept), read from `.env`. Read-only.
- Endpoint: `lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{year}/segments/0/leagues/{id}`.
- Not edge-cached (measured: `x-cache: Miss from cloudfront`, `must-revalidate`, no `age`). The draft view
  uses a conditional GET with `If-None-Match` and **no cache-buster**; a repeat returns 304, 0 bytes, and
  every sixth poll takes a full body. **Sleeper needs a cache-buster; ESPN does not. Do not generalise
  either way.**
- A 401 names the league and the two env keys it read. "Wrong account" and "expired session" are different
  problems and ESPN answers both with a bare 401.

### Player pool

- `view=kona_player_info` plus an `X-Fantasy-Filter` header. **`sortDraftRanks` is mandatory**: without
  it the endpoint returns 200 with zero players and no error; an empty pool raises. Pool saturated at
  1,026 when last measured (2026-08/09; not re-measured).
- `playerRankType = "STANDARD"`. Per-season ranks exist 400/400 for 2023-2025 and are absent for
  2021-2022 (arbitrary order, silently). STANDARD is not a zero-PPR ordering: it matches PPR at the top
  and diverges for non-receiving backs. Do not use it as a market baseline for a half-PPR field.

### Translation map

- **RB / WR / TE:** exact via statIds `{3, 4, 20, 19, 24, 25, 26, 42, 43, 44, 53, 72}`; `statId 63`
  (offensive fumble recovered for a TD) maps to `fum_rec_td` and every league config pays it (6).
  That closed the only known residual in `verify-actuals`: with 63 paid, any residual is a new finding.
- **QB passing yards ride an equivalent pair**, `statId 8` (25-yard buckets) and `statId 3` (raw). ESPN
  ships both on every line whatever the league pays, so translation filters by `scored_stat_ids`.
  Without the filter a QB is doubled; with the wrong preference he scores zero passing yards and
  still looks plausible.
- **K and D/ST are never translated.** They take ESPN's own league-applied `appliedTotal`
  (`SOURCE_SPECIALIST`). Over 90 specialists the board error is 0.000000. The gap is latent: translating
  D/ST would cost a mean -16.3 pts/season (-37.8 to +5.3) from the yards-allowed rule. Leave it alone.
  `SPECIALIST_GAP` says so.
- `verify-actuals` exits by BASIS, not league: actuals reconcile exactly (Davis Drive and Green Hope
  12/12, exit 0, measured 2026-09-06); projections carry fractional expected values and can differ.
  K and D/ST report SKIP by design.

### Draft detail

- `view=mDraftDetail` -> `draftDetail.{drafted, inProgress, picks}`. **Pre-draft returns a complete
  placeholder slate** (teams x rounds entries, every `playerId: -1`): filter `playerId != -1` and use
  `drafted` / `inProgress` for real state. Pick fields: `playerId`, `teamId`, `roundId`,
  `roundPickNumber`, `overallPickNumber`.
- `settings.draftSettings.pickOrder` is teamIds in draft-slot order, real commissioner data (not an
  identity map).
- The seat is derived against `teams[].owners`, **not just `primaryOwner`**: at least one team in 6012
  is co-owned. An out-of-range derivation is refused and the pin carries instead.
- `settings.size` is the live team count. **One request per tick**: `mDraftDetail` + `mTeam` +
  `mSettings` ride one GET, pinned by a test. `verify_structure` costs two and is off the poll path.
- ESPN derives rounds two ways and requires agreement: `max(roundId)` over the slate and
  `sum(lineupSlotCounts) - IR`. Disagreement raises `EspnDataError` (exit 2). An absent slate is not a
  disagreement.

### Verification commands

`verify-scoring <league>` exits 0 faithful, 1 on drift, 2 when the two round derivations disagree. It
compares scoring, `num_teams`, `draft_rounds`, `draft_slot` and `slot_eligibility`. Only a value that is
**present and different** is drift: a stat ESPN does not list and an absent config key both read 0.0.
Slot eligibility is compared for same-name slots and for FLEX (ESPN and Sleeper) and SUPER_FLEX
(Sleeper) against quoted platform sources; Sleeper IDP_FLEX is logged "not checked" (see Open). It needs live access, so it does not run offline; the 2026-12-09 rewrite did not run
it against a live league.

---

## Sleeper — verified, do not re-derive

- Projections/stats on `api.sleeper.com` (undocumented, Rotowire); league/roster/players on
  `api.sleeper.app/v1`. Never trust precomputed `pts_*`: recompute from the raw line.
- **`/picks` IS edge-cached** (`s-maxage=30`, measured 57s stale against a 60s pick timer). Every poll
  needs a unique cache-busting param, then `If-None-Match` for the cheap 304. Opposite of ESPN.
- **`settings.draft_rounds` is a KEEPER ARTIFACT** (live League A served `3` on a twenty-slot roster).
  Rounds are `roster_positions` minus `IR`/`TAXI`, which was 20 when read 2026-12-08 (12 starters + 8 BN).
- `draft_order` is `null` until the draft opens, so `my_slot: unresolved` pre-draft is expected.
  `slot_to_roster_id` exists pre-draft as an identity map and **lies**: never derive a slot from it.
- Users and rosters are not 1:1: 9 users, 10 rosters, two with `owner_id: null`.
- ADP `999.0` means "undrafted in this market", not a real ADP.
- League A's roster and scoring have moved under the config on 2026-08-15, 2026-09-05 and 2026-12-08
  (`leagues/sleeper_boyfun.toml` comments), each found by `verify-scoring`. **Live wins and the config
  changes.**

---

## Known breakage being worked around

**nflreadpy 0.1.5 cannot reach DynastyProcess.** It hardcodes
`https://github.com/dynastyprocess/data/raw/master/files/`, which answered 404 with an HTML page when
measured 2026-08-17 (`raw.githubusercontent.com/...` returned 200); 0.1.5 was the latest release then,
and this has not been re-measured. `adapters/nflverse.py` tries nflreadpy first and falls back to the raw
host for the two affected loaders, so it resumes using upstream on its own once fixed; **delete the
workaround block then.** The fallback reads every column as a string on purpose (an ID spine: a float
`sleeper_id` becomes `"4034.0"` and fails the join silently).

**nflreadpy caches in memory only**, which is why the disk cache exists.

### The origin dance

`origin` is `_ORIGINS`, a **process-global** in `adapters/nflverse.py`, written once per source at load.
A fresh pod reports `mixed`; `refresh-data` changes nothing because it runs in a separate process; a
**container** restart re-reads the surviving `emptyDir` and converges to `disk`; a **pod roll** wipes the
`emptyDir` and goes back to `mixed`. **Refresh after the last deploy, never before.** Read `origin` from
`/healthz` and the league key from `/api/state`; neither endpoint has both. (Behaviour as recorded
2026-09; not checked since.)

---

## Haven and the cluster: not checked since 2026-09-06

This job cannot reach Haven. These were true on the dates given and are not asserted now.
The draft-night runbook is in `eyanric/haven` at `docs/runbooks/draft-night.md` (this repo's `docs/runbooks.md` points to it). Code jobs for this repo run as lane jobs on Haven since 2026-12-10; the lane controller merges to `main` and a release entry tags it (`docs/releasing.md`).

- Per-league cockpits at `.111` (BoyFun), `.112` (Danger Zone), `.113` (Green Hope; PR open on
  2026-09-06); `.110` was stuck (the Cilium announcer never picked it up). Not checked since 2026-09-06.
- The image bakes `leagues/` in (`COPY leagues/`), so a new league TOML needs a published image and a
  repinned digest before a Deployment can serve it. The container must export the env names the CONFIG
  asks for, and the Deployment and the TOML must agree. Not checked since 2026-09-06.
- Renovate's freeze on `ghcr.io/eyanric/**` was deleted by PR #344 on 2026-09-02 (live rule:
  `automerge: true, minimumReleaseAge: '0 days'`, so a digest bump rolls pods unattended). Not checked
  since 2026-09-05.
- `mcp-audible` proxied to `audible.audible.svc.cluster.local:80` with no Service of that name, so the
  `audible-mcp` connector 502'd. Not checked since 2026-09-06.
- The Flux `apps` Kustomization has no per-app suspend; suspending it freezes every app. The 2026-09-06
  reading was that the freeze was off. Not checked since 2026-09-06.

---

## Standing decisions

- **`leagues/*.toml` does not change** to chase a *translation* gap. Flag it here instead. (A live-vs-config
  **drift** is the opposite: live wins and the config changes.)
- **Manual picks are real picks**: numbered, attributed, and they advance the clock. Indistinguishable
  downstream from synced picks.
- **Never invent a draft slot.** Unresolved is an explicit state; `slot = 0` once meant "me" and silently
  attributed the whole room to one roster. Both platforms derive the seat and return `None` with source
  `unresolved` when they cannot.
- **One poll loop, one `DraftSession`.** Everything platform-shaped lives behind
  `DraftSync.poll(draft_id, want_meta=, slot_locked=) -> DraftUpdate`; `None` means "unchanged".
- **ESPN picks arrive in ESPN's id space; the board is in Sleeper's.** `EspnIdBridge` translates via the
  Sleeper catalog's `espn_id`; an id that will not translate keeps its ESPN value and is counted and logged.
- **Consensus is the projection of record.** The opportunity model lost out-of-sample at every position;
  it rides as a flag overlay, never as a multiplier.
- **`value_metric = "vorp"`**, not scarcity/VONA (VONA edged it in backtest, +28 vs +24, but has a junk-tail
  pathology on flat positions that produces a QB-dominated board).
- **Nothing new enters the sort.** `draft/usage.py` is imported by the state builder and the MCP surface,
  never `board.py`, `value/` or `scoring/`. The `usage_in_sort` mutation (`scripts/qa_mutation_gate.py`)
  reorders the board by target share while keeping ranks a clean 1..N, and only that check catches it.
- **`bye` and `bye_week` are one fact**, reconciled in `build_state` before either name is served.
  `value/`, `scoring/` and `providers/` cannot import the bye accessor.
- **The Call and `recommend` rank value first** (Eric's choice, 2026-12-08 15:13 EST). An empty starting
  slot does not reorder anything: `marginal_start_factor` pays no bonus for filling one.
- No model calls inside `audible`, ever. No writes to any platform.

---

## Method that transferred, from the completed drafts

### Board vs its own market: measure it per league, carry no rule across

Measured 2026-09-06 by one method (`delta_rounds = (market ADP rank - board rank) / num_teams`); not
re-measured since, and League A's config has changed since (2026-12-08):

| league | market | first K | first DEF |
|---|---|---|---|
| `sleeper_boyfun` | `adp_idp` | board 83 vs adp 212 = **+12.9** | board 74 vs adp 287 = **+21.3** |
| `espn_danger_zone` | `adp_ppr` | board 127 vs adp 93 = **-3.4** | board 116 vs adp 88 = **-2.8** |
| `espn_green_hope` | `adp_std` | board 98 vs adp 121 = **+2.9** | board 92 vs adp 123 = **+3.9** |

Green Hope was then re-measured against the pinned board on the same day, by the method above: the first K is
board rank 102 against ADP rank 121 (+2.4 rounds), and the first DEF board rank 94 against ADP rank 123
(+3.6 rounds); 109.5 and 110.1 are the ADP values of those two players, not ranks. Specialists never enter the bench
allocation (`_startable_slots(config, pos) >= 2` gates them out), so `replacement_bench_slots` cannot fix
a League-A-shaped inflation; it is 0 for League A on purpose (`leagues/sleeper_boyfun.toml`: superflex
doubles QB demand and a demand-weighted bench runs QB off the end of real supply).

Recorded 2026-09 and not re-measured: in 8-team Davis Drive no K or D/ST went in the first 128 picks; in
10-team Danger Zone the first DEF went at 88 and the first K at 93.

`scripts/qa_board_invariants.py` check B holds a specialist's VORP under the board's own startable floor
(`STARTABLE_DEPTH = 24`, about the 24th RB or WR). Pinned boards live in `scripts/fixtures/` for
`espn_davis_drive`, `espn_green_hope` and `sleeper_boyfun` (none for Danger Zone).

### `recommend` and roster balance

`recommend` once sorted by `(not grab_now, vorp_rank, not fills_need)` with `vorp_rank` unique, so need was
published and then discarded (a dry run produced 10 WR, 2 RB, 1 TE). It now sorts by `effective_score`
(`vorp * marginal_start_factor - bye penalty`) and orders through `recommendation_order`. A legal lineup
does not exist in every bye week structurally (RB slots take only RB and the roster held two); that is
priced convexly, because linear slot-weeks are conserved and discriminate nothing.
**A hand-built projection silently drops what it does not name**: `the_call` once rebuilt its rows by hand
and dropped `effective_score`.

### Opportunity cost, and `survival()`

`recommend` answers "who is best among those who will not survive to my next turn?" using
`survives_by = ADP - next_pick`, shown as that subtraction. It does not call `live.survival()`, which
returns 1.0 for everyone when `opponent_picks` is 0 (`if not opponent_picks: return 1.0`,
`draft/live.py:206-207`). That is literally true with no rival pick between two of mine; planning the pair
together is a missing feature, not a bug, and `draft/urgency.py` bypasses it with visible subtraction.
ADP is the primary quantity because it has full coverage (ESPN's displayed rank covered 57 of the board's
top 200 when measured); every QB, TE, K and DEF figure is marked `survival_confidence: "low"`.

### Reach annotation: attempted twice, failed twice, not built

R1 fired 12 times against a ceiling of 8, six on quarterbacks. R2 failed its pre-registered sensitivity
gate at -3; 13 of its 15 firings were kickers and defences, below the ADP noise floor. DDAFFL's "worst
pick" (Burrow, taken at 57 against an `adp_half_ppr` of 54.5) was never a reach. **Do not re-attempt**
without answering: is there any position where the ADP market both carries signal (RB and WR only) and is
disagreed with often enough to be worth a column? On this evidence, no.

### Data enrichment: what shipped, what was refused

Six usage numbers per player (target share, air-yards share, route participation, snap share, depth-chart
slot, bye) are in `_slim()`, so the MCP surface carries them; they are not board columns. Route
participation is a proxy (a TE who stays in to block counts). The cache is derived-and-pinned, not raw.
nflverse schedules spell the Rams `LA` and the board says `LAR`; only that measured difference is mapped.
**Sleeper ADP fallback refused**: 67.5% of the board is unpriced, but 0 of the top 128 and 1 of the top 300
(measured 2026-09). Re-measure if a league is ever served past about rank 250.

---

## Open / next

Nothing here is urgent: all four 2026 drafts are over.

**Eric's decisions (not mine to make):**

1. **`median_match`**: the config says `true` (`leagues/sleeper_boyfun.toml:24`), the live league's
   `league_average_match` was recorded as 0, and `tests/fixtures/sleeper_league.json` still holds 1. Set it
   false or delete the field. It touches one CLI print line (`cli.py:50`), `config/schema.py:82` if
   deleted, and no number. Read the live value first.
2. **The backup-QB factor of 0.05** (`draft/ordering.py:92,161`, `UNSTARTABLE_FACTOR`): in all three ESPN leagues a second and
   third QB count 0.05 of their value; in superflex League A the second QB is 1.0 and the third 0.1719 (1438's
   measurement). Whether 0.05 is right is his call; no change is proposed.

**Open work:**

3. **`survival()` at back-to-back turns** (above). Feature: plan a wheel pair together
   (`draft/live.py`). Seat 8 in Davis Drive has it at every turn; seat 6 in Green Hope never does.
4. **Sleeper IDP_FLEX eligibility is not checked against the platform** (no public source;
   `adapters/sleeper.py:344` logs it "not checked"). The committed config is not known to be wrong.
5. **Where `recommend` is also worth zero, The Call still names a zero-value player** (5 Davis Drive turns,
   6 BoyFun turns; 0.3.1 notes).
6. **Set `draft_starts_at` with each 2027 draft date** (above).
7. **ESPN live picks**: no feed source delivered picks in the one draft recorded (above). Hand entry stands.
8. **League A's live `waiver_type` is 0; the config says `faab`** (`leagues/sleeper_boyfun.toml:28`; the
   0.3.0 notes recorded it; not re-read since).
9. **1472's BoyFun gate figures were measured before 1452's scoring and round change** and not measured
   again (0.3.0 notes).
10. **No live draft check was made for 0.3.0 to 0.4.1.** The 2026-12-15 Linux run above (Debian 12, the Dockerfile's
    base family) passed offline tests apart from the browser tests, which need
    `uv run playwright install --with-deps chromium`. `docs/release-notes/v0.2.0.md` lists Ubuntu 24.04
    package names; the lanes' tools image base is not known.
11. **Haven items** (the section above): not checked since 2026-09-06.
12. **`tests/test_ui_desktop.py::test_best_available_does_not_move_when_the_grab_list_empties`** was an
    intermittent Playwright layout-timing flake on 2026-09-06; it did not fail in the 2026-12-09 run.
13. **Two `sim/test_g_call.py` gates were red on 0.3.0 to 0.4.1; settled 2026-12-25: the gates were stale, the engine is right.**
    `test_the_call_looks_past_a_slice_full_of_one_surplus_position` and
    `test_the_call_still_agrees_with_recommend_when_the_answer_is_deep` expected The Call to name
    `wr_open` on `_slice_case`. Evidence (real `recommend` tool, main 110faa6): `recommend`'s first row, the
    MCP `the_call` and the page's The Call all name `rb_top1`. `rb_top1`: grab_now True, effective_score 59.351,
    vorp 380.0, vorp_rank 20, marginal_start_factor 0.1562, fills_need False. `wr_open`: grab_now False,
    effective_score 360.0, vorp 360.0, vorp_rank 40, factor 1.0, fills_need False. All 14 backs are `grab_now`; the
    receiver is the 15th by ADP against 14 rival picks, so he is not. `recommendation_order` puts `grab_now` first,
    then `effective_score` (docstring; pinned by `tests/test_the_call_value_first.py::test_a_player_about_to_go_leads_as_in_recommend`),
    so a back correctly leads. The gates predate that rule. They now run a 13-back board (receiver `grab_now` too,
    board rank 40, outside the top 12) where both surfaces name him, and assert all three surfaces agree on both
    boards. Failure injections, reverted: capping by raw board rank before ordering fails both gates; sorting The Call
    by `effective_score` alone fails the agreement gate. Nothing under `src/` changed.
