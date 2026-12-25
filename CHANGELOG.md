# Changelog

The format is [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Waiver claim chains: ranked waiver adds that share one drop, valued over every week Eric's team still plays, with a likelihood-based chain depth (how likely a team ahead takes each add) and a comparison with the starter each add would replace (waiver-claims jobs 2a, 2b, 4a, 4b)
- Role factor for waiver adds from depth charts and news timing: an add whose teammate ahead on the depth chart is out gets a 15% lift only while ESPN's projection has not moved since that news; other news is logged, never scored (waiver-claims jobs 2a, 2b, 4a, 4b)
- Waiver card inputs: which weeks count, teams ahead in the waiver order and their holes, news and role lines for each add, and the card store that remembers what Eric was last shown (waiver-claims jobs 2a, 2b, 4a, 4b)
- Waiver service: `python -m audible.autopilot waiver-service` posts one Discord card per league per week through Haven's relay, takes the drop pick, Approve and Deny from the relay's callback, files an approved chain only before its cutoff and only the adds and drop Eric last saw, and reads every claim back by id; a dry run unless `--apply-claims` (waiver-claims jobs 2a, 2b, 4a, 4b)

### Fixed

- Waiver outcome log: read the outcome from the PROCESS row ESPN writes when waivers run (same team, add and drop, a new id) instead of the filed claim's own row, which stays PENDING forever; a claim with no PROCESS row after six hours is logged `no-outcome-row`, a cancelled claim as cancelled (waiver-claims job 6)
- Autopilot STOP is read again before each write of a pass: a STOP written during a lineup pass stops the next league's lineup write (its notice says `not made`), and one written between the claims of a chain stops the rest of the chain (the card ends `Filed N of M claims (pending); the rest not filed: writes are stopped`, or `Not filed: writes are stopped` when none was filed) (season-end review F1)
- Autopilot writes nothing for a scoring period after 17 (`LAST_SCORING_PERIOD`, shared by the lineup run and the waiver service): no lineup write, no week-18 waiver card or claim, a week-17 card left open is still expired and closed, and the notices say the season is over instead of `under way` (season-end review F2)
- Waiver outcome log: each claim waits for its own add's process time (its link's cutoff plus two hours), so a claim that clears a day after the first is no longer logged `no-outcome-row` before it has run (season-end review F3)
- Waiver card `Chance one lands` is the chance that at least one add is still there (1 minus the product of the adds' gone chances), not the chance one is gone; the chain depth rule (backups until 90%, at most 4, at least 1) and the outcome log use the same number, and filing an approved card no longer applies the depth rule, so every approved add is filed (waiver-advice review F1)
- Waiver role factor: a player ahead on the depth chart counts only when ESPN's pool has him on the add's NFL team, so an OUT player who moved or was cut no longer lifts the add, and no news read is spent on him (waiver-advice review F3)
- Waiver cards: no card is posted, edited or replaced once its cutoff has passed; when every add's cutoff has passed and the week has no card, Eric gets one notice that the claim window was missed (waiver-advice review F4)
- Waiver chain: the default drop is the bench player with the lowest weighted score over the counted weeks, the number the gain is computed from, not the lowest this week (waiver-advice review F5)
- Autopilot: an NFL game that ESPN lists with no usable date (missing, null or text) is a game at an unknown time, not a bye. The lineup leaves that player where he is (an Out, IR, Doubtful or suspended starter ESPN has not locked is still replaced), the waiver path offers him neither as an add nor as a drop, the schedule cache keeps the games in their own `unknown_games` key (`kickoffs` unchanged), and the lineup run tells Eric once per player and week in a notice of its own (ESPN reads review F1)
- Autopilot: a free-agent read that answers 200 with no players (missing, not a list, or empty) raises `EspnDataError` as the draft pool does, so the waiver service sends its usual error notice once instead of posting no card in silence; a pool whose players none qualifies is still an answer (ESPN reads review F2)
- Autopilot lineup: a matchup tier the code does not know, or a matchup with no tier, keeps the lineup read-only and now sends one notice per league and week with the tier in its first line; no matchup, a known consolation tier, a read-only league and a scoring period after 17 stay silent (ESPN reads review F3)
- Autopilot lineup: an injury status outside the known ones, and an unstartable starter that stays in because nobody could replace him or his game is over by the schedule while ESPN has not locked him, are reported in one notice of their own, one line per player, said once (ESPN reads review F4)
- Autopilot lineup: when the cached schedule says an Out, IR, Doubtful or suspended starter's game is over while ESPN says he is not locked, the schedule is read again once per season and pass, past the cache, and the lineup is solved again; a failed re-read (a 401 too) says nothing, keeps the cache file and the old schedule (ESPN reads review F10, case a)
- Waiver path: a team defense (negative ESPN id) is read like any other player by the free-agent and pool parsers, so it can be offered as an add, claimed and read back; only id 0, -1, a missing id and one that is not an int are unreadable, and no news is asked for a defense (waiver-advice review F2)
- Depth chart: a player keeps his position row (QB, RB, WR, TE, FB, K) over his kick or punt return row, so a receiver listed WR3 and PR1 stays WR3 on the waiver role factor (he now counts as ahead of a lower-ranked add, and as an add he has depth data) and on the draft board (it said `PR1`); a draft cockpit keeps its cached `depth_chart_slots_2026` frame until its cache is wiped

## [0.5.0] - 2026-12-20

### Added

- ESPN lineup autopilot: `python -m audible.autopilot lineup` sets Davis Drive and Green Hope lineups before each kickoff (status guard plus solver, write with read-back, STOP file), live on Haven as CronJob audible-lineup (stories 20387, 20425)
- Autopilot notices carry their own title and priority for Haven's Discord relay (story 20389)
- ESPN waiver claims: `python -m audible.autopilot waivers`, a dry run unless `--apply-claims`; free-agent adds are suggestions only (story 20398)

### Fixed

- A notice quotes only news ESPN tags with that player's id; a general story is no longer shown under the wrong player (story 20429)

### Changed

- Approved pitch espn-autopilot; CLAUDE.md principle 4 allows the approved ESPN writes (story 20387)
- Docs rewrite: README, docs index, releasing, STATE and sim README (story 20268, 21c7727), and its review fixes: README league ids, routes, image smoke test (746ae4d)

### Offline tools (not in the image)

- sim: weekly D/ST points from nflverse play-by-play (bf8a961)
- sim: input manifest checker (e50bf1e)
- sim: several chooser seats in one draft (a3c1c6a, 2a91815)
- sim: season engine with schedule, lineups, waivers and playoffs (a19e4b6)
- sim: G0 data move check (cadc2c7)
- sim: a seat calls production's The Call (4bdbc20)
- notes: baselines and check lists for jobs 20441 and 20467 (7df9f9a, baf9611)

## [0.4.1] - 2026-12-12

### Added

- Planner spike proposal for v0.5.0 (S-plan) (story 20020)
- A VERSION file, checked against the other three version places

### Changed

- Releases are now tagged and published by Haven's lane controller

## [0.4.0] - 2026-12-09

- `verify_structure` checks what FLEX (ESPN and Sleeper) and SUPER_FLEX (Sleeper) accept, from ESPN's POSITION_MAP and Sleeper's help centre; Sleeper IDP_FLEX stays not checked, no source (handoff 1536)
- `docs/STATE.md` rewritten for 0.3.1 and `CLAUDE.md`'s League A IDP quirk line matches `leagues/sleeper_boyfun.toml` (handoff 1533)

## [0.3.1] - 2026-12-09

### Changed

- When every player with value is priced to last, The Call names `recommend`'s pick if it has value and an ADP, and serves `fallback_took_recommend` (handoff 1505)

## [0.3.0] - 2026-12-08

- `verify_structure` (ESPN and Sleeper) reports a same-name slot whose `slot_eligibility` differs, and logs the multi-position slots as not checked (handoff 1451).
- `SPECIALIST_GAP` quotes the measured board error and the latent D/ST gap instead of ~15 pts/season (handoff 1451).

### Changed

- League A: seven IDP scoring weights match the live Sleeper league as read 2026-12-08 (handoff 1452)
- League A: `draft_rounds` 19 -> 20, matching the live roster (handoff 1452)
- The Call ranks value first, over the same candidates and in the same order as `recommend`; an empty starting slot no longer jumps the order (handoff 1472)

### Fixed

- The Call, `survives_by` and `survival_arithmetic` measure to your pick after the one being made, and say so at your last pick (handoff 1472)
- The Call no longer names a player with no value or no ADP while a priced player with value is still pickable (handoff 1472)
- The final-pick test takes League A's team and round counts from its config instead of assuming 19 rounds (handoff 1494)

## [0.2.0] - 2026-12-08

Linux-ready.

### Added

- Linux evidence: the whole suite, browser tests included, and the ffa scraper gates pass on Linux and Windows; the browser libraries are listed in `docs/release-notes/v0.2.0.md`.
- Versioning: `CHANGELOG.md`, `docs/releasing.md`, `docs/release-notes/v0.2.0.md` and `tests/test_version.py`.

## [0.1.0] - 2026-12-08

Baseline, commit `c4387543`.

- Draft ordering: the bench discount cannot promote a specialist (`c438754`).
- qa-cockpit: `bye_week` is served from the full-pool MCP tools (`51fdaa6`).
- Scripts: the QA browser lookup, sim paths and diagnose-cockpit work on Linux too (`662b932`).
