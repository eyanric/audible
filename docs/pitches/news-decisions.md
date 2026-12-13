# Pitch: Flare and Audible use news to make their own decisions

Status: APPROVED by Eric, 2026-12-13 12:44 EST: "Approved." (project chat, answering the summary of draft v2). The kill criteria below are registered by this commit, before any spike. Drafts and the fresh review are in the project files (flare-news/).
Proposed homes once approved: `docs/pitches/news-decisions.md` in eyanric/flare (sections 1-3 and F) and in eyanric/audible (sections 1-3 and A), each pointing at the other.
It replaces the purpose of `pitch-news-reader-v3-DRAFT.md` (a digest for Eric) and drops the "news never changes decisions" no-gos there and in `pitch-audible-lineup-waiver-v2-DRAFT.md`. It keeps v3's Audible app shell and league tabs, because the 2027 lineup/waiver tabs are built on them.

## 1. Eric's ask

2026-12-13 12:33 EST: "I meant more so Flare and Audible use it themselves to help make decisions. I don't particularly care too much about keeping up on my own end for this."

So this is D (decide), which the Dec 7 drafts ruled out. A digest is out. Both tools change purpose (rule 13). "News makes the decision better" is an edge claim, so each half is Tier A: registered gates, held-out data, a decision row.

## 2. What exists already (checked 2026-12-13)

**In Eric's repos**
- **Audible already has a news pipeline.** `src/audible/news/` (poll, entities matcher, rule classifier) reads 7 RSS feeds from `src/audible/config/feeds.toml` (Rotowire, CBS, ESPN, Yahoo, Reddit r/fantasyfootball, FantasyPros dead with a 404). The CLI calls it "display only; never ranks".
  - Its registered matcher gate (`docs/news-matcher-gate.md`) passed recall at 91.7% (22/24, on players rostered in Davis Drive only).
  - It **failed precision**: the junk Sleeper entry "Duplicate Player" matched a headline. The fix was deliberately not applied, and a strict-xfail test pins it. One item resolves to at most one player.
  - The classifier is regex with no model. Its severity is unsigned: 3 = out or suspended, 2 = doubtful, questionable, activated, role change or trade. So it says how big news is, not which way it points.
- **Audible has no in-season engine.** Its ESPN adapter reads season-total projections only (`adapters/espn.py`, statSplitTypeId 0), not weekly ones.
  - The lineup/waiver tabs are a 2027 build. Eric approved both Dec 7 pitches on 2026-12-07 at 08:21 EST ("All pitches are approved", recorded in project memory). The v2 file's own status line was never updated.
- **Flare's Lane L** (`flare/lane_l/`, `claude-sonnet-5-5`) is log-only. Once a month it has Claude score each company's latest 10-Q or 10-K from EDGAR. It sits under a $60 FLARE workspace limit plus a $60 in-code cap (v3.5, sections 4 and 6). The pitch puts month 1 at up to about $45 and later months at $15-30.
- **Flare's paper bot** trades frozen 12-1 momentum from a 503-line universe file, rebalanced monthly, under 60 blocks a quarter.
  - Holds stay until a name ranks below 20 (v3.6, Rebalance).
  - A rule change is a new variant and restarts K2.
  - K2 is session 90 counted from the actual first fill. The restart under way in "Get Flare back online" moves that date.
- **K0** tested that signal on 90 held-out months (signal months 2019-04 to 2026-09, training bars to 2019-04-30). Its pre-read ended in STOP.

**Elsewhere**
- **Benching a player who is out is solved by free or existing tools:**
  - Sleeper AutoSubs (a commissioner setting; support.sleeper.com 9731991);
  - NFL.com Auto Swap Inactives;
  - Yahoo's Start Active Players;
  - FantasyPros Auto-Pilot, which is paid (MVP), covers ESPN and swaps out inactive players after late news;
  - ESPN Quick Lineup, which sets lineups from ESPN's rankings. Whether it benches an Out player is unverified.

  Platform projections already move with injury news. The part not solved anywhere is role news (depth chart, snap share) read before the projections catch up.
- **News on top of momentum has thin published support.**
  - Anic, Barbon, Seiz and Zarattini (arXiv 2510.26228) had GPT-4o mini score 1-day news for whether it supports continuation, inside a 50-name momentum book. Out of sample (about 15 months after the cutoff), alpha was 3.26% a year, significant only at the 10% level, with 2 bps costs.
  - Chan (2003, JFE) found that bad-news stocks keep drifting and large no-news moves reverse, mainly in small, illiquid names.
  - That is a reason to test, not evidence of an edge for Flare's 10 large names.
- **An LLM can't be backtested before its training cutoff.** Gao, Jiang and Yan (arXiv 2512.23847) find predictive power concentrated where the model likely remembers the outcome, and gone after the cutoff. Glasserman and Lin (arXiv 2309.17322) find that in-sample, general knowledge of big firms distorts even more than look-ahead.
- **That rules out an LLM backtest now.** `claude-sonnet-5-5`, like every current Claude model, has a training-data cutoff of Jun 2026 (platform.claude.com models overview, read today). That leaves 4 or 5 clean months. **An LLM news backtest for Flare is impossible now**, and a live forward test can't be powered before K2.

## 3. Shared rules

- **No-gos:**
  - paid feeds;
  - scraping;
  - writes to ESPN or Sleeper;
  - anything that changes the live Flare paper run before K2;
  - real trades;
  - model tools or agent loops in a decision path;
  - sharing signals;
  - sending any feed's text to Claude before that feed's terms are read and allow it.

  Reddit's terms restrict AI use, so `reddit_ff` never goes to a model.
- **Data terms still unread** (each is a spike item, and a bar means that source is out):
  - Alpaca's Market Data Master Services Agreement (Benzinga headlines; the news docs carry no license text);
  - Rotowire, CBS, ESPN and Yahoo RSS terms;
  - ESPN's terms for automated reads;
  - Sleeper's undocumented projections, which the lineup pitch already left to Eric.
- **Runs:** Haven only. Every lane reads only published outputs (`ledger.json`, the ConfigMap), never the bot's ceph-block volume, which attaches to one node at a time.
- **Variant accounting:** a new append-only log, `docs/gates/news-variant-log.md`, that counts every route tried. K0's log stays closed.
- **Spend:** routes F and A below make no model calls in their gated parts. The only Claude use now is F's forward shadow (F5), capped in code at $5 a month. That leaves room under the FLARE workspace's $60 limit beside Lane L's $15-30.

---

## F. Flare: a news veto on the momentum book, tested without a model

### F1. Route
Use rule-based news that has a long, look-ahead-free history, not an LLM.

**Event set:** the bad-news 8-K items on EDGAR:
- 1.03 bankruptcy;
- 2.06 impairment;
- 3.01 delisting notice;
- 4.01 auditor change;
- 4.02 non-reliance on past statements;
- 5.02 departure of the CEO or CFO.

If Alpaca's terms allow it, Benzinga headlines join, scored with a fixed finance word list (Loughran-McDonald). That is not a model and not tuned.

**News book:** the live rule, except that a candidate with a bad-news event in the 30 days before the decision date is not bought, and a held name with one is sold at that rebalance as a rule exit, under the same block caps and pairing rule. The bad-news event set is fixed from the training window (to 2019-04-30) only.

### F2. Appetite
**5 jobs:**
- 1 spike (terms, coverage and power, no model);
- 2 for the held-out backtest;
- 1 for the forward shadow lane on Haven;
- 1 for fixes.

Scope flexes, the budget doesn't.

### F3. Assumptions, cheapest killing test first
- **FA1 (riskiest, costs nothing): the test can see a plausible effect.** From training-window bars and EDGAR item history only: how many candidate-months carry an event, and the minimum detectable mean monthly difference (news book minus live book) at 80% power over 90 months, with Newey-West errors. **Kill:** events in under 3% of candidate-months, or a minimum detectable effect above 0.5% a month. The route stops before the backtest.
- **FA2: Benzinga can be used.** Read the agreement. Kill: barred. Then 8-K items only.
- **FA3: EDGAR's item tagging covers 2016-2026 for the universe.** Spot check on 20 names. Kill: items missing for more than 10% of filings. Then this route stops.

### F4. Gates
Registered in their own commit on approval, with every number fixed, before any held-out read:
- **G-F1:** mean monthly (news book minus live book) over the 90 held-out months, after Flare's cost model. Newey-West t above 2.0 × √(the news variant count), Bonferroni on the new log.
- **G-F2:** news book max drawdown no worse than the live book's.
- **G-F3 (mechanism):** vetoed or sold names' next-month mean return below the live book's mean that month. Sign test across months with at least one veto, at least 20 such months, p < 0.05.
- **Failure injections before release:** a veto on random names must fail; a veto that peeks at next-month returns must pass.
- **Disclosed:** the held-out months' momentum returns were already seen in K0. The news overlay's results were not.
- Measured once. A failure is reported, not tuned and re-run.

### F5. Forward shadow (log only)
From the next rebalance, a Haven CronJob writes the news book's picks, hashed, before the fill, beside the live book. A second column has Claude (`claude-sonnet-5-5`, cap $5 a month) read the same events plus any allowed headlines and say "contradicts continuation: yes or no". It is post-cutoff by construction, logged only and never gated before K2, because about 4 rebalances can't be powered. It is the start of the evidence for a later LLM route.

### F6. What the result feeds
A decision row headed `D-NEXT`, for Eric at K2, carries:
- the G-F1 to G-F3 result;
- the shadow's months.

If the gates passed, the row offers the news veto as the next paper variant (a new 90-session run). The live run is never changed mid-test.

### F7. Kill criteria (registered with approval, before the spike)
- FA1 to FA3 as above.
- G-F1 or G-F3 fails: no news variant is offered at K2. A kill applies to the 8-K and word-list veto, not the goal.
- Shadow spend over $5 in a month: it stops that month.

### F8. Pre-mortem
- Large caps rarely file bad-news 8-Ks: FA1 catches that at zero cost.
- It passed by luck among routes: Bonferroni on the new log.
- It quietly touched the live run: a no-go. The lane reads only `ledger.json`.
- Block caps stopped the news book from acting: logged per month. The mechanism gate G-F3 doesn't depend on fills.

---

## A. Audible: news in lineup and waiver decisions

### A1. What is realistic this season: nothing that changes a decision
Week 14 runs to Mon 2026-12-14. Weeks 15, 16 and 17 start Thu Dec 17, Dec 24 and Dec 31.

Before Audible could use news, it would need all of this, and none of it exists:
- the matcher fix plus its own fresh 100-item audit (at least 48 h of collection);
- weekly ESPN projections (new adapter code);
- the lineup engine (the 2027 build).

Benching an inactive player is already free:
- Sleeper AutoSubs for BoyFun, if the commissioner turns it on (Eric checks that in the Sleeper app);
- ESPN Quick Lineup for the other three leagues, as decided Dec 7.

**So no Audible build this season.**

### A2. Route for 2027, inside the approved lineup/waiver build
- **Status guard (no gate needed):** a player the platform marks Out, IR or suspended is never placed in a lineup. That is the platform's own data, already part of the lineup pitch's "flags".
- **Role news:** each week, a news step reads matched items for rostered players and free agents and outputs a signed expected-points adjustment with a reason.
  - It runs **log-only for 2027 weeks 1-6**, scored against the same week's platform projection snapshot (taken at a fixed time, Thursday 09:00 ET), then actual points.
  - It is switched on in the tab from week 7 only if the gate passes.
  - Model text goes only to feeds whose terms allow it, so possibly Sleeper status plus allowed feeds only.
- **Before 2027:** the matcher fix and its fresh gate sample run in the 2027 preseason (Aug), like the 2026 one.

### A3. Appetite
**3 jobs**, added to the lineup build's own 4:
- 1 matcher fix plus fresh gate;
- 1 news step plus logging;
- 1 scorer that writes the week-6 gate result.

### A4. Assumptions, cheapest killing test first
- **AA1 (terms, costs nothing):** which feeds allow model use. Kill: none, and Sleeper alone is too thin (under 1 event a week per rostered team). The role-news arm then stops, and the status guard stays.
- **AA2:** the matcher passes its own precision gate after the fix. Kill: fail. Then no adjustment.
- **AA3:** enough events. Under 150 qualifying player-weeks by week 6 means "not powered" and stays off.

### A5. Gate (registered before 2027 week 1)
- **G-A1:** on player-weeks where the news step made a non-zero adjustment, the adjusted projection's mean absolute error is below the platform snapshot's. Paired by player-week, standard errors clustered by NFL game, t above 2.0. One arm, so no multiplicity.
- **Failure injections:** a shuffled adjustment fails; an adjustment built from actual points passes.
- **Cost:** sized from 2027 preseason token counts before registering. Sonnet 5.5 is $2 in and $10 out per million tokens, with thinking always on.

### A6. Kill criteria
AA1 to AA3 as above. If G-A1 fails, news stays a flag column in the tab. A kill applies to this arm, not the goal.

### A7. Pre-mortem
- The feeds died: the probe runs weekly; under 2 healthy allowed feeds stops the arm.
- ESPN cookies expired: Sleeper-only weeks are logged as such.
- It shipped too late: the log-only weeks are inside the season, so the switch-on comes in week 7 at the latest.

---

## 4. Walking skeleton
- Flare: the FA1 arithmetic written to `docs/spikes/`, with no API call.
- Audible: nothing until the 2027 build. Its own skeleton is in the lineup pitch.

## 5. Rabbit holes
- full article text;
- sentiment as a product;
- tuning word lists or prompts on outcomes (a change is a new variant);
- a real-time trading loop (Flare decides monthly);
- mapping players across ESPN and Sleeper.

## 6. Done, and who consumes each signal
- **Flare:** the gate result and the shadow log go to the K2 decision row (Eric). Nothing else reads them.
- **Audible:** the week-6 gate result goes to the 2027 lineup build's switch-on step. The log goes to the scorer only.

## 7. For Eric
Approve this pitch and its kill criteria in your own words. One choice is folded in, which you can overrule: no Audible work this season.

## Reviewer findings folded in (v1 → v2)
A fresh reviewer, given the files and not my conclusion, refuted v1. Here is how each finding was handled:
1. **FA1 was certain to kill** (Sonnet 5.5 cutoff Jun 2026, about 4 clean months). Verified on the models page. The LLM backtest is dropped. Flare's gated route is now rule-based on 2019-2026, and the LLM is forward log-only.
2. **The fallback was unplanned.** It is now F5, with its consumer in F6.
3. **Spend was wrong.** The limit is $60, not $150, and new spend could starve Lane L into a STOP. Verified in v3.5. Gated routes now use no model, the shadow is capped at $5, and Audible has no spend now.
4. **"The lineup build isn't approved."** Not taken: the approval is in the record (2026-12-07 08:21 EST). The dependency on v3's app shell is kept explicitly.
5. **The R arm had no direction, and the subsets differed.** R is dropped. There is one signed arm, clustered errors and a fixed snapshot time.
6. **The C arm broke the terms gate.** Model text now goes only to feeds whose terms allow it, and Reddit never does.
7. **G-F1's bar was unspecified and leaned on K0's log.** Now Bonferroni on a new news log.
8. **The news book was undefined, and months were autocorrelated.** Held names, blocks and Newey-West are now defined, and G-F3 has a test.
9. **The FA4 probe was misplaced.** Dropped with the LLM backtest.
10. **The Anic summary was overstated.** Corrected in section 2. Glasserman and Lin's distraction finding is added.
11. **The shadow could touch the bot's volume.** It now reads only `ledger.json`.
12. **The K2 date was stale.** Now "session 90 from the actual first fill".
13. **The Audible season timeline didn't fit, and weekly projections weren't implemented.** Verified in `espn.py`. No Audible build this season.
14. **Code-description errors.** Path, severities and recall scope corrected.
15. **"Solved" claims were partly unverified.** NFL.com and Yahoo tools added, and the Quick Lineup gap is marked unverified.
16. **Secrets were unverified.** Moot this season. They are checked in the 2027 build.
17. **The cost estimate had no basis.** Removed. 2027 cost is sized from token counts before registering.
