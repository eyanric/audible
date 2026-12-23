# Pitch (v3): Audible files waiver claims, Eric approves each one in Discord

Repo: eyanric/audible, goes to `docs/pitches/waiver-claims.md` once approved.
Amends: `docs/pitches/espn-autopilot.md` section 4 (Waivers), approved 2026-12-16 18:00 EST (up to 2 claims a week,
no per-claim approval, this week only, free-agent adds suggest-only), and its no-go "no write in an eliminated
league after B4" for one spike write (S1, below).
Review: v1 refuted by a fresh reviewer 2026-12-18 (5 blockers, 6 fixes, all folded; v1 kept as
`pitch.v1-pre-review.md`). Changes are marked [R1..R11].

## Eric's words
2026-12-17 21:48 EST (project chat): "Let's finish up the waiver wire work. What should we base it off? News and
stats? Projected points? I'm fine with audible drops as long as I get a discord notification to approve or deny
it and select a different player to drop IN the notification. I don't want to have to open the app for this. ...
We need to figure out the best way to judge waiver wire pickups and the best way to order our claims based on the
current waiver wire order. We can guesstimate how likely a player is to be claimed and if we're further down in
the order we can have multiple claims queued up to account for this."

## Problem
The merged waiver code (audible main 59443de, `src/audible/autopilot/waivers.py`) ranks one week only, files at
most 2 claims, has no backups when Eric is low in the order, and gives Eric no say per claim. It is a dry run
today (Haven CronJob `audible-waivers`, "7 6,20 * * 2,3", first run Tue 2026-12-22 06:07Z). Eric wants to approve
or deny each claim and swap the drop player without opening the ESPN app.

## Existing options, checked
- ESPN's app: what he wants to avoid. ESPN has no third-party claim API.
- Paid waiver assistants rank pickups but don't file ESPN claims or take answers from Discord. Not solved for free.
- Our own pieces: the claim POST body (`build_waiver_body`, unproven live), the free-agent read
  (`parse_free_agents`, unproven live), the claims book and STOP-CLAIMS (`waiver_run.py`), and Haven's relay
  `/prompt` (buttons only, live since 2026-12-16 for Letterboxd ratings).

## The design (answers to Eric's three questions)

### 1. What judges a pickup (v3, 2026-12-23: news weighs in, rules only)
Eric, 2026-12-22 21:42 EST: "Make sure you're not just using the projected points and are looking at news and stuff
to". v2 kept news display-only. v3 makes news part of the score with deterministic rules and no model call
(CLAUDE.md: "audible never calls a model"; a Claude read of news would need Eric's yes, not asked this season). By
Eric's words this amends two earlier no-gos: espn-autopilot.md ("No points adjustment ... log-only weeks 1-6, gate
G-A1") and news-decisions.md (news adjustments behind a gate), for waiver claims only. One live week gives almost
no data to fit the factors; they are logged so 2027 can.
- Base = sum of the player's ESPN projection over the weeks Eric's team still has a winners-bracket matchup, the next
  one weighted 0.5. A week with no matchup scores 0. This season that is week 17 only.
- Status comes from ESPN's structured `injuryStatus` only (as read today by the free-agent and roster parsers);
  a headline never excludes or cuts a player (review B2: `classify()` does not know who a headline is about).
- Role (SCORED): nflverse depth charts (`depth_chart_slots_frame`, latest snapshot, `pos_rank`), joined to ESPN ids
  through `load_ff_playerids`. If a same-team, same-position player ranked ahead of the add has ESPN `injuryStatus`
  OUT / INJURY_RESERVE / SUSPENSION (read from the on-team player pool), the add gets x1.15, but only when that
  status or its news item was published after Audible's last stored read of the add's projection and the projection
  has not moved since (ESPN has not priced it in yet). Otherwise x1.0. Audible starts storing each run's
  projections for adds and teammates now; with no earlier read the factor is 1.0. No ESPN depth order exists.
- Logged, not scored, this season (review F2, F3, F9): snap-share trend (nflverse `load_snap_counts`, freshness on
  Tuesday unproven), classified headlines (trade, signing, depth_chart_change, activated). They go on the card as
  context and into the outcome log.
- Gain = adjusted add score minus the drop's score. The card also shows the add against the starter he would replace
  (the lineup solver's starter at that slot), so "+N" is never only versus the bench player dropped.
- Filters unchanged: no Out, Doubtful, IR or suspended add, no bye in a counted week, no projection of 0, game not
  started.
- Each card lists the news behind each claim: ESPN headline matched by playerId, its `published` age, and any role
  factor with the teammate and status that caused it.
- Free-agent read: today's single read (POOL_LIMIT 2000; 906 and 915 read on 12-22) is kept.

### 2. How claims are ordered against the waiver order
- **One chain per league per week by default**: a ranked list of adds that all share ONE drop player, so at most
  one can land (assumption A6, tested in S1 [R2]). Inside a chain the order is best-first: whatever ESPN does
  between turns, only one of them can ever land, so the best available one is the one we want.
- **Depth from likelihood**: chance a target is gone before Eric's turn = 1 - product over teams ahead of him of
  (1 - p), where p rises with the player's ownership change this week (A3) and that team having a hole at his
  position, and is lower for a team with no transaction in 2 weeks. Backups are added until the chance of landing
  one is 90%, max 4, and at least 1 backup whenever another add clears the gain bar. Every backup still needs the
  3-point gain bar (`MIN_WAIVER_GAIN`) [R9]. The constants are guesses; every outcome is logged so 2027 can fit
  them.
- **Two chains (two different drops) only when both clear the bar**, and then [R1] ordered by expected value
  (chance available x gain), most-contested first, because a team that wins a claim moves to the end of the order
  (ESPN help: the winning team "will move to the end of the waiver order"). How ESPN walks one team's several
  claims (rounds, turns) is unsourced; S1 infers it from last week's processed claims and the order before and
  after. Until S1 says otherwise, only one chain is filed.
- The 2-a-week cap is replaced by the chain rules; suggestions get their own cap constant [R9].
- Free agents (no waiver) stay suggest-only, as approved.

### 3. Discord: approve, deny, change the drop
One Discord message per chain. The iPhone push opens that message; the buttons and dropdown are on the message, not
on the lock-screen banner (Discord pushes have no buttons). He never opens ESPN.
- Text: each claim (add, +gain, why, headline), the drop, the deadline in his time. Sent as an embed, since
  `/prompt` cuts text at 300 characters today [R8].
- Row 1: a dropdown (Discord string select, up to 25 options) of his droppable players. Only players that pass every
  drop rule the code enforces today (bench only, not a starter or a player the solver would start, not IR, not
  locked, not Out/Doubtful/suspended, not on bye, has a projection) [R9]. Default = Audible's pick. Picking another
  re-points the whole chain to that drop and recomputes every gain; any claim that falls under 3 points is dropped
  from the chain, and the card says so. A drop at another position is allowed only for claims of that same
  position [R9].
- Row 2: Approve and Deny buttons. Picking a drop keeps both buttons live [R8].
- On Approve: Audible answers the tap at once ("filing...") and files in the background, then edits the message to
  what was filed or why not [R8]. On Deny: nothing is filed.
- Before filing, Audible re-checks everything a run checks: STOP and STOP-CLAIMS, the tier (winners bracket or
  regular season only), Danger Zone read-only, no kickoff of that week passed, and the cutoff [R9][R11].
- Unanswered by the cutoff (2 hours before ESPN processes, read from the league each run): **skipped**, Audible's
  recommendation (Eric's pick on the approval card). The callback refuses any tap after the cutoff, since relay
  prompts stay tappable for 30 days [R11]. A reminder ping 6 hours before the cutoff.

Relay changes this needs (job 3) [R8]: an `audible` prompt channel (Eric picks the Discord channel), the Audible
callback prefix, namespace audible admitted on port 8081 (jellyfin only today), a select row plus button row, a
"keep components" reply so a drop pick doesn't close the card, an asker-side edit and ping of its own message, and
an embed body. Letterboxd ratings keep working unchanged (their tests stay green).

## Data layer
- Access: ESPN private read and write API with Eric's cookies (Haven Secrets `audible-secrets`,
  `audible-secrets-espn2`), as the lineup autopilot does today. Free.
- Reads per run: league settings (waiver order, process days and hour), rosters, free agents, recent transactions.
- Terms of service: Disney's terms forbid automated access; Eric accepted that risk on 2026-12-16 for this
  autopilot. Claims add a new write type, not a new kind of access.
- Sustainability: cookies expire about yearly; a failed read posts to Discord and writes nothing.
- State: the lineup CronJob and the new waiver service must share STOP, STOP-CLAIMS, claims.json and the outcome
  log (the 2027 review reads them). Today's PVC `audible-autopilot-state` is ReadWriteOnce (ceph-block). Decision
  [R7]: move it to a ReadWriteMany `ceph-fs` volume (the class exists: haven-lanes uses it), copying the current
  files once. The claims book is keyed by (league, week, add, drop) so a re-pointed claim can be filed [R9].

## Load-bearing assumptions (riskiest first)
- **A1 (riskiest): the WAIVER claim POST works for football, creates a PENDING claim (the drop is not executed at
  once), and pending claims can be read back.** Never proven: the spike proved only lineup moves. Test: S1.
- **A6: two claims sharing one drop never both land** [R2]. Test: S1.
- **A7: a pending claim can be cancelled.** Test: S1. If not, the dropdown and Deny lock once Approve files.
- **A2: ESPN serves next-week projections for free agents.** Test: S1 reads them.
- **A3: ownership change and the waiver order are readable.** Test: S1.
- **A5: the process day and hour.** The spike read `waiverProcessHour 11`, `waiverHours 24`, `waiverOrderReset
  true`, not the day or the zone of that hour. ESPN help: standard leagues process "daily between 3 a.m. and 5 a.m.
  ET". S1 reads the process days and last week's processed claims' times.
- **A4: the relay can carry select + buttons and keep them after a pick.** Discord allows it; the relay is ours.
  Test: the relay job's tests and one live card.

## Spike S1 (Haven Job, reads all leagues, writes in Danger Zone only)
Writing in Danger Zone breaks the approved no-go "no write in an eliminated league after B4" and the code's
`READ_ONLY_LEAGUES`. A claim that processes is permanent and puts a player into a pool other teams still use. So
it needs Eric's explicit yes on its own line of the approval card [R3], and:
1. Reads: acquisition settings, the waiver order, the last 2 weeks of transactions (type, status, time, team),
   free agents for this week and next with ownership fields, Danger Zone's pending claims before and after.
2. Writes, Danger Zone only: two claims sharing one drop. Adds = two waiver players projected 0 for the rest of the
   season; drop = a Danger Zone player no playoff team would want (a zero-projection kicker or D/ST, or a player
   done for the season) [R3]. Straight after each POST, read the roster: the drop must still be there [R5]. Then
   read pending claims, then try the cancel shape written into the job before it runs (taken from the same MIT
   client; if none exists, no cancel is tried and A7 counts as failed) [R3].
3. Safety: a hard EXPIRE before Danger Zone's next processing and a "filed already" marker on the state volume, so a
   Job Flux re-creates can never file again [R4]. Reads use no write host.
Kill criteria (set now, before S1) [R5]:
- K1: the POST fails for both body shapes, or a 2xx claim never shows as pending, or the drop leaves the roster
  before processing: no automatic filing. The card becomes "suggested" with a one-tap ESPN link, and since Eric
  said he doesn't want the app, the goal goes back to him.
- K2: pending claims can't be read back: no automatic filing (Done-means needs the read-back).
- K3: both shared-drop claims land: one claim per week only, no backups.
- K4: cancel fails: Approve is final; the dropdown and Deny close once filing starts.
- K5: no next-week projections: this week only. No waiver order or ownership change readable: a fixed 2-backup chain.

## Appetite
6 lane jobs (S1 included), released as the next Audible release after v0.5.0. Scope flexes, the budget doesn't.
1. S1 spike (Haven Job).
2. Audible: scoring over playoff weeks, the chain builder, likelihood, multi-page free-agent read, outcome log
   (pure code, offline tests).
3. Haven relay: select + buttons, keep-components reply, asker edit/ping, embed, audible channel and policy.
4. Audible: the waiver service (schedule from the league's process time, the card, the callback with the
   re-checks, background chain filing, cancel if A7 holds); offline tests.
5. Haven: state to ceph-fs, the service Deployment replaces the `audible-waivers` CronJob, dry run first.
6. Haven: live on Eric's push card.

## Walking skeleton
Dry run end to end: a run builds a chain, posts the card, Eric taps, the answer reaches Audible, which logs "would
file". Then one real Approve files one real chain.

## Rabbit holes
- How ESPN walks several claims per team: infer from data, don't guess; one chain until S1 says how.
- Relay state is an emptyDir: a relay pod replacement makes old buttons say "expired". Audible re-posts an
  unanswered card on its next run if the relay lost it.
- Don't build our own points model.

## No-gos
- Never drop a player the code's drop rules exclude (bench only; not a starter or a player the solver would start;
  not IR, locked, Out, Doubtful, suspended, on bye or unprojected) [R9].
- No instant free-agent adds this season. No writes in BoyFun, in consolation brackets, or in Danger Zone after S1.
- STOP stops everything; STOP-CLAIMS stops claims.
- No answer means no claim (unless Eric picks the other option).

## Pre-mortem (it's January and this failed because...)
- The claim shape was wrong and executed the drop at once. (S1 reads the roster after each POST.)
- A team ahead took the target and there was no backup. (At least 1 backup whenever one clears the bar.)
- The card arrived after he went to bed and the cutoff passed. (Card posted as soon as ESPN rolls the week;
  reminder 6 h before the cutoff.)
- He changed the drop and the backups dropped the old player too. (One drop per chain, re-pointed together.)
- The run started before ESPN rolled the week and did nothing (today's code exits when that week's kickoffs have
  passed) [R6]. (The service re-reads the scoring period every hour between weeks.)

## Done means (with the consumer of each signal)
- Each week his team is alive, Eric gets a card per chain; every Approve files the chain (read back as pending) or
  says plainly why not. Consumer: Eric.
- The outcome log (filed, landed, lost to whom) on the shared state volume. Consumer: the 2027 pre-season pass that
  fits the likelihood constants.
- Tier A (changes a running system): gates registered before S1 and before the live switch.

## Timeline (v3, from ESPN data read 2026-12-18 to 12-22)
- Waivers process every day but Tuesday, at about 08:10-09:10Z; the weekly run is Wednesday (S1). Week 16 games are
  12-24 to 12-28; week 17 (the final scoring period) 12-31 to 01-04.
- Week 16 claims (Wed 12-23 run): a one-time job in thread "File week 16 ESPN waiver claims"; not this build.
- **Go-live: the Wed 12-30 run** (about 08:00Z, 3 AM EST). Each claim's cutoff is its add's `waiverProcessDate`
  minus 2 hours (review F4: a player dropped Tuesday may clear on a later day). Cards post Tue 12-29 once
  week 16 is final. Jobs 2 to 5 must be live by Tue 12-29 morning. A league counts only if Eric's team has a
  winners-bracket matchup in week 17 (read the week-17 tier on Tuesday; a third-place game is read-only and the card
  says so).
- Gates before live: (G1) the 12-23 read after S1c's claims' date shows Hodge and Matlock not added and the Bengals
  D/ST kept, else cancel is unproven and Approve is final (K4); (G2) a dry-run card end to end Sat 12-26 to Mon
  12-28 on week-17 projections; (G3) claims are read back by id and date, never by status alone (stale PENDING seen
  in Green Hope history). Scope cut if late: role factor and news display stay, everything logged-only stays
  logged-only.
- Eric's word: card 2026-12-22 21:42 EST "Push, ask me in Discord first" (push word for this build; Discord
  approval per claim; unanswered = skip; Davis Drive and Green Hope).

## Open for Eric (on the approval card)
- The Danger Zone test claim (S1): yes or no.
- No answer by the cutoff: skip (recommended) or file.
