# Changelog

The format is [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
