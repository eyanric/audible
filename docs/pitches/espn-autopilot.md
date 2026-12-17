# Pitch (v2): Audible runs Eric's ESPN teams in season: lineups, waivers, news

Status: APPROVED by Eric, 2026-12-16 18:00 EST (card "Approve, Audible sets lineups": pitch and kill criteria approved, ESPN terms risk accepted, immediate free-agent adds suggest-only). Spike run 2026-12-17 02:03Z (results in section 11). Built from 2026-12-17.
Home: `docs/pitches/espn-autopilot.md` in eyanric/audible.
Amends: the Dec 7 lineup/waiver pitch (approved 2026-12-07 08:21 EST; a read-only 2027 build), section A of `docs/pitches/news-decisions.md` (approved 2026-12-13 12:44 EST; no Audible build this season), and the repo's CLAUDE.md rule 4 ("ToS-clean, read-only ... No writes to any platform").

## 0. Eric's ask

2026-12-16 17:53 EST: "I'd really prefer it to be free. ... Start the news work, waiver wire work, and lineup setting work now. Since I'm probably leaving Boyfun at the end of this season, that means we will only be in ESPN leagues for the forseeable future so we need to figure out a better way to interact with that website."

What changes:
- **Now, not 2027.**
- **Audible acts on ESPN.** "Lineup setting" means Audible writes the lineup. That lifts the "no writes" no-go, for ESPN only: a change of purpose (rule 13).
- **ESPN only.** BoyFun/Sleeper is dropped from this work.
- **Free.** No paid feed or service, no Claude call in any decision.

## 1. The way to drive ESPN, and what it costs (checked 2026-12-16)

- **Audible already uses ESPN's private web API** for reads (`lm-api-reads.fantasy.espn.com`, `src/audible/adapters/espn.py`), with two browser cookies per account. They sit in Haven Secrets `audible-secrets` (Davis Drive 6012, Danger Zone 485267278) and `audible-secrets-espn2` (Green Hope 73131979, exported as `ESPN_SWID_ESPN2`/`ESPN_S2_ESPN2`, per `leagues/espn_green_hope.toml`). Both worked on 2026-12-13.
- **The same service takes writes**: POST `lm-api-writes.fantasy.espn.com/apis/v3/games/<sport>/seasons/<yr>/segments/0/leagues/<id>/transactions/` with the same cookies. An MIT project (github.com/i-am-david-weinstein/espn-fantasy-mcp, last commit 2026-08-23, fantasy baseball) sends `type: ROSTER` with `LINEUP` items (`fromLineupSlotId`/`toLineupSlotId`), `FREEAGENT` adds/drops and `WAIVER` claims. Football is untested by us (B4).
  - **We take only the payload shape from it.** Its bench slot (16) is football's D/ST; football's bench is 20 and IR 21 (`espn.py` `LINEUP_SLOT_TO_NAME`, `NON_STARTER_LINEUP_SLOTS`). It treats `team_id` as a list index and defaults the week to the matchup period. Audible uses the real teamId from `espn_my_team_id` (`draft/sync.py`), derived from the cookie on every run, and the NFL week as `scoringPeriodId`.
- **The fallback** is a browser robot on a logged-in page: slower, brittle, same cookies. Only if B4 kills, and then as a new pitch.
- **Free tools that exist:** ESPN Quick Lineup (one tap per league, Out-benching unverified). FantasyPros Auto-Pilot is paid. Nothing free sets three ESPN lineups unattended and rechecks after inactives.
- **ESPN's terms.** Disney's Terms of Use (updated 2024-05-24, ESPN is listed), §2.B(x), forbid accessing Disney products "using a robot, spider, script, or other automated means", and allow suspending accounts. Audible's existing reads were never terms-clean either; CLAUDE.md's "ToS-clean" line was wrong for ESPN and is corrected by this pitch. Writes add a visible pattern on Eric's own accounts. **The risk is to his two ESPN accounts.** It is his call.

### What it is worth (from our own season review, 2026-12-13)
- Starting by ESPN projection would have netted only about **+7 points** over Eric's own lineups all season, across the three leagues.
- Starting players ESPN projected at 0 (out, bye) cost about **56 points**, plus 3 injury cases.
- So the value is the **guard** (never start an Out, bye or zero-projected player, rechecked after inactives), not the optimizer. The optimizer comes almost free with it, so it stays, but the pitch claims no edge from it.

## 2. Appetite and timing

**5 jobs** on Haven lanes: 1 spike, 1 solver + reads, 1 lineup CronJob + Discord, 1 waivers + status log, 1 fixes. Release Audible v0.5.0. Scope flexes, the budget doesn't.

**Week 15 is effectively conceded** (its first game is Thu Dec 17). The target is **week 16 Sunday** (Dec 27). Week 17 starts Dec 31. What carries past the season is the same code for 2027.

**Leagues** (read mid-week 14; the spike re-reads after week 14 closed Mon Dec 14):
- Davis Drive: 7-6, a top-6 seed of 6; may have a week-15 bye if top 2.
- Green Hope: 10-3, seed 1; regular season runs to week 15 (4 playoff teams).
- Danger Zone: 10-16 with 6th at 16-10: **eliminated**. Used only for the write test (B4), never written to after.

## 3. Load-bearing assumptions, cheapest killing test first (spike = job 1)

- **B1 (free read): Haven pods reach the write host.** One `OPTIONS`/`HEAD` from a pod in ns `audible`. Kill: blocked, then fix the egress before anything else.
- **B2 (free read): ESPN serves this week's projection per league** (`stats` with `statSplitTypeId` 1 and the week's `scoringPeriodId`, `appliedTotal` under the league's scoring), **and for each remaining playoff week** (waiver horizon). Today the adapter reads season totals only (`_projected_stat_set`). Kill for a league: over 10% of rostered players missing this week's projection; that league gets the guard only. No future weeks: waivers use this week only.
- **B3 (free read): ESPN serves status** (`injuryStatus` or equivalent) per rostered player, plus the game kickoff times (pro schedule), the league's waiver process time and FAAB setting, and each playoff matchup's length. Kill: no status field, then nothing is written in that league.
- **B4 (one reversible write, riskiest): a football lineup write works and reads back.**
  - Where: **Danger Zone** (Eric eliminated), on a weekday far from kickoff.
  - Test: swap a starter with a same-position bench player whose games haven't started; read back; swap back; read back.
  - Pass: both read-backs exact, final roster equals the start.
  - Failure injection: the same write with **teamId 99** (no such team) must be refused. Never a real other team.
  - If the swap-back fails: Discord at once with the exact move to undo; Eric fixes it in the app (his step), and writes stay off.
  - Kill: a refused write or a mismatch. Then this drops to advice-only: the same runs, posting the moves to Discord for Eric to make.

Spike code is thrown away. Kill criteria registered on approval, before the spike.

## 4. What Audible does

All moves use ESPN's own projections and status. The thresholds below are Audible's own choices, untested; they are named so Eric can change them.

**Lineups (per live league, per run)**
1. **Guard (hard):** a starter who is Out, IR, Suspended, Doubtful, on bye, or projected 0 is benched for the best legal healthy bench player.
2. **Best lineup:** otherwise, the legal lineup with the highest ESPN projected total for that week.
3. Never touch a player whose game has started, or move a player into a slot whose game has started.
4. **Questionable in a late game:** start if ESPN projects him highest; the notice names him and the kickoff, so Eric can swap before his own kickoff.

**When it runs:** a CronJob every 15 minutes on NFL game days only (any day ESPN's pro schedule has a game, so Thursday, Saturday, Christmas Day and Monday are covered). A run acts when a kickoff is 90 to 45 minutes away (inactives come out about 90 minutes before kickoff; to confirm in the spike from ESPN status timestamps), plus one run each morning. Most runs read only and exit. Writes happen only when the lineup changes.

**Waivers**
- Run 2 hours before each league's waiver process time (read in B3).
- Rank free agents by ESPN projection over the weeks Eric is still playing (or this week only, if B2 says so) against his weakest bench player at that position.
- **Claims** (cancellable until processed): gain at least 3 projected points a week, at most 2 per league per week, never dropping a starter. FAAB leagues: minimum bid.
- **Immediate free-agent adds** (not cancellable; the dropped player goes to waivers): suggest only this season, unless Eric says otherwise.

**News**
- This season, news = ESPN's own status, re-read every run (the guard), plus the latest matching headline from Audible's existing RSS pipeline (`src/audible/news/`, already reads ESPN, Rotowire, CBS and Yahoo) shown in each notice.
- No points adjustment: that is an edge claim, untestable in three weeks. The approved 2027 plan stands (log-only weeks 1-6, gate G-A1).
- **Log:** every run writes status, projection and headline per rostered player as JSON lines to the CronJob's own small volume (the news volume is ceph-block ReadWriteOnce and held by the Deployment). Read by the 2027 G-A1 scorer. Injury status history doesn't exist today (season review), so it starts now.

**Notices** go to Discord through the Haven relay (`haven-notify`): every change with its reason ("Out, 11:31", "ESPN projects +4.2"), claims filed, 401s. The relay's NetworkPolicy lists allowed namespaces; job 3 adds `audible`.

## 5. Walking skeleton

The solver and reads, dry run: for Green Hope, this week, read roster, status, projections and kickoffs; print the lineup it would set and the diff; write nothing. Job 3 then turns writes on.

## 6. Rabbit holes
Audible's own projections; trades; FAAB strategy; Sleeper; a browser robot.

## 7. No-gos
- No paid data, no Claude call in any decision.
- No trades, no league-manager actions, no immediate add/drop on its own this season.
- Never write to a team that isn't Eric's: teamId from the cookie every run, never cached, never a list index. Danger Zone and Green Hope both have teamId 2, so the league id is checked with it.
- No write in an eliminated league after B4.
- No change to the draft cockpits.
- On 401: nothing written, Discord says "ESPN 401 for league X: renew cookies".

## 8. Kill criteria (registered on approval)
- B1 to B4 as above.
- **Any ESPN warning, captcha, or account notice: all writes stop.**
- **Wrong write:** a run that leaves an Out/IR/bye/0-projected starter when a healthy legal bench player existed, moves a locked player, or reads back a mismatch: writes stop until a fix job passes. Before writes go live, a failure injection (roster with an Out starter and a healthy bench player) must make the solver move him, and one with the healthy player's game already locked must not.
- **This season:** not live for week 16 Sunday: the season part stops and the code carries to 2027 week 1.
- **2027 use:** Eric overrides Audible's lineup in more than 2 of the first 4 weeks: writes switch off, back to advice.

## 9. Pre-mortem
- ESPN changed the write format: every write is read back; a mismatch stops writes.
- A false "Out" benched a star: the status is ESPN's; the notice lets Eric undo it before kickoff.
- Cookies expired mid-playoffs: 401 stops writes and alerts; Eric renews them.
- ESPN flagged the account: Eric's accepted risk; any notice stops everything. Writes are a few a week per league; reads every 15 minutes on game days only.
- Davis Drive bye week: no matchup, so no writes that week.

## 10. Done, and who uses each output
- Lineups set in each live ESPN league from week 16; Eric reads the notices.
- Claims filed; Eric reads the notices and can cancel on ESPN.
- The status log, read by the 2027 G-A1 scorer.
- Done = B1-B4 recorded, failure injections passing, writes live, one full week run, v0.5.0 released.

## For Eric
1. Approve this pitch and its kill criteria.
2. Accept the ESPN terms risk to your two ESPN accounts, or say advice-only.
3. Immediate free-agent adds: suggest only (recommended this season), or let Audible do them.

## Review findings folded in (v1 → v2), fresh reviewer given the files, not my conclusion
1. B1's teamId injection could write to a real team: now teamId 99.
2. The live write test was in a live playoff league with no revert plan: now Danger Zone, with a Discord alert and Eric's manual undo.
3. The baseball client's bench slot (16 = D/ST in football), list-index team id and matchup-period default would make wrong writes: named and excluded.
4. Season facts were stale: Danger Zone is eliminated, Davis Drive may have a bye; the spike re-reads.
5. Fixed run times missed TNF, Saturday, Christmas and MNF inactives: now every 15 minutes on game days, acting 90-45 minutes before each kickoff.
6. The payoff wasn't stated: the season review's +7 vs 56 points added; the guard leads.
7. "Tier B" overstated: the thresholds are named as Audible's own choices.
8. Assumptions reordered, free reads first.
9. Waiver timing added (read in B3).
10. Green Hope env names, shared teamId 2, and `espn_my_team_id` (not `derived_draft_slot`) stated.
11. The log has its own volume; headlines come from the existing RSS pipeline; "no history" wording corrected.
12. CLAUDE.md's read-only rule is amended here, and the reads' terms status stated plainly.
13. Kill criteria added for any ESPN notice and a failed revert; week 15 named as conceded; the advice-only fallback replaces "build the Dec 7 tabs now".

## 11. Spike result (Job audible-espn-spike-1, 2026-12-17 02:03Z; gates registered 2026-12-16, never loosened)
- B1 PASS: the write host answered (403 to a bare GET) from namespace audible.
- B2 PASS in all three leagues: every rostered non-bye player had this week's projection (statSourceId 1, statSplitTypeId 1, scoringPeriodId = the week).
- B3 PASS in Davis Drive and Green Hope; FAIL in Danger Zone (it stays failed): rostered D/STs carry no injuryStatus field, so the 90% bar missed with 2 D/STs. Every non-D/ST player had it. The build reads status per player and treats a D/ST as having no status (never benched for status).
- B4 PASS in Danger Zone: a write for teamId 99 was refused (409 TEAM_NOT_FOUND); a starter/bench swap returned 200 and read back exactly; the swap-back returned 200 and the roster equalled the start.
- Also read: lineupLocktimeType INDIVIDUAL_GAME, traditional waivers with no FAAB, waiverProcessHour 11, one-week playoff matchups; ESPN's player-news endpoint answers without cookies.
