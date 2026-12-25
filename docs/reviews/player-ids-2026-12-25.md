# Player-id joins: Sleeper, ESPN and nflverse (review, 2026-12-25)

Commit reviewed: `5d6cb30` (Merge commit '73265a7…' into merged), branch `lanes/q20918`. Read-and-reproduce only;
nothing in `src/` or `tests/` was changed.

**Result: 7 findings, all "wrong report"** (a number or a label from the wrong row, or a loss that is not said).
None changes a projection, a VORP or a rank: the joins reviewed here feed the opportunity overlay (flags,
`opp_rank`, `deviation`), the rookie flags, and the usage context that the MCP tools serve. Worst first:

| # | Severity | Finding |
|---|---|---|
| F1 | wrong report | A released or traded player keeps his old team's depth-chart slot (`depth_slot`) |
| F2 | wrong report | A player traded mid-season gets one team's route participation, which one depends on row order |
| F3 | wrong report | An id on two rows of the id map gives a player another player's usage and opportunity numbers, silently |
| F4 | wrong report | A rookie's draft-capital flag (`R1.009`) is joined by name alone: another player's pick lands on him |
| F5 | wrong report | A renamed column or an empty id map wipes every usage number, and the cockpit says usage is not degraded |
| F6 | wrong report | A gsis id with a blank around it is "matched" but joins nothing; the clean id in the id map is never tried |
| F7 | wrong report (conditional) | A player listed twice in the season roster file gets his current team, and the vacated shares, by row order |

Not reported again: everything in `docs/reviews/*-2026-12-25.md`. In particular the waiver role factor's use of a
stale depth row (waiver-advice F3), the MCP tools leaving out `usage_degraded` (mcp-answers F5), the news matcher's
name folding (news F3, F11, F12), two ESPN ids for one board player and the D/ST supplement (draft-sync, checked
list), and `player_lookup` namesakes (draft-advice 2, 3).

## How this was run

- `git status --porcelain` was empty before starting. Install: `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --no-dev --group sim --extra nflverse`.
- Every reproduction is a throwaway script under `/tmp/r20918/` (never committed). Each calls the real code:
  the real nflverse adapter functions (`route_participation_frame`, `depth_chart_slots_frame`, `id_map_frame`, ...)
  over a fake `nflreadpy` that returns small made-up frames in nflreadpy's column shapes, with the disk cache
  in a fresh temp folder (the same method as `tests/test_depth_chart_slots.py`), then `load_usage`, `Crosswalk`,
  `build_board_from_lines`, `build_supplement`, `CockpitService.warm_board` and `build_state`. The harness
  `h.py` is in the appendix. Run any of them with `.venv/bin/python /tmp/r20918/<name>.py`.
- No network, key, `.env` or cluster was used. Ids and names in the reproductions are made up (`00-T`, `9001`,
  "Made Up Cut"); names in the situation-8 tables are those already in the committed pinned boards.
- One test worker; no subagents. `/tmp` + `/work` stayed under 650 MB.

### Who reads these numbers (needed for "who notices")

- **Flags** (`opp+N`, `riser`, `vac+N%`, `rookie:*`, `R1.008`) are drawn in the page's *Signals* column and served
  by every MCP row (`mcp.py:506`). `opp_rank` and `deviation` are drawn on the page.
- **Usage context** (`target_share`, `air_yards_share`, `route_participation`, `snap_share`, `depth_slot`) is put on
  every `/api/state` row (`state.py:94-99`) but the page does not draw it; it reaches Eric through the MCP tools
  (`mcp.py:511-515`: `best_available`, `recommend`, `player_lookup`, `compare`), i.e. through Claude in chat.
- **`usage_degraded`** is in `/api/state` (`state.py:732`); the MCP tools leave it out (mcp-answers F5, known).

---

## F1. A released or traded player keeps his old team's depth-chart slot

- **File and line:** `src/audible/adapters/nflverse.py:426-435` (`depth_chart_slots_frame`: sort by `dt` and keep
  each player's newest row, `unique(subset=["gsis_id"], keep="first")`); read by `src/audible/draft/usage.py:143-149`.
- **Input:** a running back is RB2 on team AAA's week-1 chart, is released, and is on no later chart. A receiver is
  WR1 on AAA's chart until 12-10 and traded; BBB's 12-17 chart does not list him yet.
- **What happens:** `depth_slot` reads `RB2` for the released player (the board has him with no team) and `WR1` for
  the traded one (the board has him on BBB). Nothing says which team or which date the slot came from.
- **What should happen, and the source:** `usage.py` module docstring: "the depth-chart slot and the bye week are
  CURRENT-season, because those are the only ones you can act on"; `UsageContext.depth_slot`: "from the current
  depth chart"; `nflverse.py:426`: "`dt` is the snapshot timestamp; the LAST one is the current chart". A player
  who is not on his team's newest chart has no current slot: `None` ("absence is not zero").
- **Evidence in the pinned boards (situation 8):** players the board lists with **no team** but a depth slot:
  117 on `sleeper_boyfun`, 61 on `espn_davis_drive`, 166 on `espn_green_hope` (e.g. Brandon McManus K `PK1`,
  Trey Benson RB `RB8`, Elijah Mitchell RB `RB6`, Cam Akers RB `RB7`). The pinned boards keep only the slot, not its
  team or date, so they show the shape of the defect, not each case.
- **Who notices, when:** Claude reading `player_lookup` / `best_available` during the draft or a waiver chat tells
  Eric a free agent "is the RB2"; nothing in the answer marks it as old.
- **Severity:** wrong report.
- **Smallest fix:** in `depth_chart_slots_frame`, keep only rows whose `dt` is their team's newest `dt` before
  choosing one row per player. (The same frame feeds `news_factor.load_depth_rows`, so this also removes the stale
  teammate behind waiver-advice F3 at its source.)

Reproduction `/tmp/r20918/u3_stale_depth.py`:

```python
"""A running back is RB2 on AAA's week-1 chart, is released, and is on no later chart.
A receiver is traded from AAA to BBB this week; the newest BBB chart does not list him yet."""
import sys; sys.path.insert(0, "/tmp/r20918")
import polars as pl
from h import fake_nflverse, depth_frame
from audible.draft.usage import load_usage
from audible.adapters import nflverse

W1, W15 = "2026-09-03T07:00:00Z", "2026-12-17T07:00:00Z"
rows = [
    {"dt": W1, "team": "AAA", "gsis": "00-CUT", "pos": "RB", "rank": 2, "name": "Made Up Cut"},
    {"dt": W1, "team": "AAA", "gsis": "00-R1", "pos": "RB", "rank": 1},
    {"dt": W15, "team": "AAA", "gsis": "00-R1", "pos": "RB", "rank": 1},
    {"dt": W15, "team": "AAA", "gsis": "00-R3", "pos": "RB", "rank": 2},
    {"dt": W1, "team": "AAA", "gsis": "00-TRD", "pos": "WR", "rank": 1, "name": "Made Up Traded"},
    {"dt": "2026-12-10T07:00:00Z", "team": "AAA", "gsis": "00-TRD", "pos": "WR", "rank": 1},
    {"dt": W15, "team": "BBB", "gsis": "00-B1", "pos": "WR", "rank": 1},
]
ids = pl.DataFrame({"sleeper_id": ["9101", "9102", "9103", "9104"],
                    "gsis_id": ["00-CUT", "00-R1", "00-R3", "00-TRD"], "pfr_id": [None] * 4})
fake_nflverse(load_ff_playerids=lambda: ids, load_depth_charts=lambda seasons: depth_frame(rows))
print(nflverse.depth_chart_slots_frame(2026).sort("gsis_id").select(["gsis_id", "team", "pos_abb", "pos_rank"]).rows())
t = load_usage(2025, 2026, byes={})
for sid, who in (("9101", "released RB, board team None"), ("9102", "AAA RB1"), ("9103", "AAA RB2 now"),
                 ("9104", "traded WR, board team BBB")):
    print(f"{who:30s} depth_slot shown: {t.get(sid).depth_slot}")
```

Output:

```
[('00-B1', 'BBB', 'WR', 1), ('00-CUT', 'AAA', 'RB', 2), ('00-R1', 'AAA', 'RB', 1), ('00-R3', 'AAA', 'RB', 2), ('00-TRD', 'AAA', 'WR', 1)]
released RB, board team None   depth_slot shown: RB2
AAA RB1                        depth_slot shown: RB1
AAA RB2 now                    depth_slot shown: RB2
traded WR, board team BBB      depth_slot shown: WR1
```

(The first line is the derived frame: `00-CUT` keeps AAA `RB2` from week 1; `00-TRD` keeps AAA `WR1`.)

## F2. A player traded mid-season gets one team's route participation, chosen by row order

- **File and line:** `src/audible/adapters/nflverse.py:384-398` (route participation is grouped by
  `["gsis_id", "possession_team"]`, so a traded player has one row per team); `src/audible/draft/usage.py:113-119,140`
  (`spread` writes each row into the same player in turn, so the last row read wins).
- **Input:** a receiver on the field for 200 of AAA's 400 charted-route plays (weeks 1-8), then 380 of BBB's 400.
- **What happens:** `route_participation` is 0.5 on some builds and 0.95 on others. The frame is a polars
  `group_by` without `maintain_order`, so the order (and the number shown) can change from one build of the
  cache to the next. 12 builds gave both values.
- **What should happen, and the source:** `route_participation_frame` docstring: "Per-player pass-snap share for
  one season"; `UsageContext`: "mean ... prior season". One value for the season, from both teams' plays
  (here (200+380)/(400+400) = 0.725, or whatever single rule is chosen), the same on every build.
- **Who notices, when:** Claude quoting route participation for a player traded at last season's deadline;
  for a player who moved from a part-time to a full-time role the two numbers differ by a factor of two.
- **Severity:** wrong report.
- **Smallest fix:** in `route_participation_frame`, after the per-team count, group by `gsis_id` alone and sum
  `route_plays` and `team_route_plays` before dividing (keep `possession_team` out of the output, or keep the latest).

Reproduction `/tmp/r20918/u1_traded_routes.py`:

```python
"""A receiver traded mid-season: 200 routes on AAA's 400 charted-route plays (weeks 1-8),
then 380 of BBB's 400 (weeks 9-17). What route_participation does the board show?"""
import sys; sys.path.insert(0, "/tmp/r20918")
import polars as pl
from h import fake_nflverse, part_frame
from audible.draft.usage import load_usage
from audible.adapters import nflverse

plays = []
plays += [("AAA", ["00-T", "00-A1"], "GO")] * 200 + [("AAA", ["00-A1"], "GO")] * 200
plays += [("BBB", ["00-T", "00-B1"], "GO")] * 380 + [("BBB", ["00-B1"], "GO")] * 20
ids = pl.DataFrame({"sleeper_id": ["9001"], "gsis_id": ["00-T"], "pfr_id": ["TradeTr00"]})
results = set()
for trial in range(12):
    order = plays if trial % 2 == 0 else list(reversed(plays))
    fake_nflverse(load_ff_playerids=lambda: ids,
                  load_participation=lambda seasons, o=order: part_frame(o))
    print("frame rows for 00-T:", nflverse.route_participation_frame(2025).filter(pl.col("gsis_id") == "00-T")
          .sort("possession_team").select(["possession_team", "route_plays", "team_route_plays", "route_participation"]).rows()) if trial == 0 else None
    t = load_usage(2025, 2026, byes={})
    results.add(t.get("9001").route_participation)
print("route_participation shown over 12 builds:", sorted(results))
print("season over both teams would be (200+380)/(400+400) =", (200 + 380) / 800)
```

Output:

```
frame rows for 00-T: [('AAA', 200, 400, 0.5), ('BBB', 380, 400, 0.95)]
route_participation shown over 12 builds: [0.5, 0.95]
season over both teams would be (200+380)/(400+400) = 0.725
```

## F3. An id on two rows of the id map gives a player another player's numbers, silently

- **File and line:** `src/audible/crosswalk.py:55-61` (`_by_sleeper[str(sleeper_id)] = str(gsis_id)`: the last row
  wins); `src/audible/draft/usage.py:104-111` (`by_gsis` / `by_pfr` collect every sleeper id per gsis, and every gsis
  a sleeper id appears with), `:113-119` (`spread`: the later row's value overwrites).
- **Input:** the id map has sleeper id `9001` on two rows, once with the starter's gsis `00-S` and once with a
  backup's `00-B` (a duplicated or stale row); and gsis `00-X` on two sleeper ids (`9002`, `9003`).
- **What happens:** `9001` shows the backup's target share 0.02 and air-yards share 0.01 (his own are 0.30 / 0.40);
  the crosswalk resolves him to the backup `00-B` (source `ff_playerids`), so the opportunity overlay and its flags
  are the backup's. With the rows the other way round he gets his own. `9002` and `9003` both show `00-X`'s numbers.
  Nothing is logged, `missing_sources` does not mention it, and `audible crosswalk` counts all three as matched.
- **What should happen, and the source:** the crosswalk docstring: unmatched players are "Surfaced, never silently
  dropped or coerced to a default", and the only written rule in the repository for an ambiguous join,
  `espn_ids.py` module docstring: "the pair must be UNIQUE on both sides -- two Josh Allens means no match, not a
  guess ... A WRONG match ... silently and unrecoverably". An id that the map gives two answers for should resolve
  to nothing (unmatched, counted) rather than to whichever row came last.
- **Who notices, when:** nobody. The number looks like any other. Whether the DynastyProcess map carries such rows
  today could not be checked offline (the committed `ff_playerids_sample.json` has none); the code has no guard if it does.
- **Severity:** wrong report.
- **Smallest fix:** in `Crosswalk.__init__` and in `load_usage`, drop any sleeper id that the map pairs with more
  than one gsis (and any gsis paired with more than one sleeper id), and count the drops in the report /
  `missing_sources`.

Reproduction `/tmp/r20918/u2_dup_ids.py` (`missing_sources` lists the three loaders the fake does not provide):

```python
"""The id map carries one sleeper_id on two rows (two different gsis ids), and one gsis id on two
sleeper ids. What do the crosswalk (opportunity overlay) and the usage table do?"""
import sys; sys.path.insert(0, "/tmp/r20918")
import polars as pl
from h import fake_nflverse
from audible.draft.usage import load_usage
from audible.crosswalk import Crosswalk
from audible.models import RawPlayerLine

# 9001 = "Made Up Starter" (gsis 00-S, real row) but a second row also gives 9001 the gsis of a
# backup, 00-B (e.g. a stale/duplicated row). 9002 and 9003 both carry gsis 00-X.
rows = [
    {"sleeper_id": "9001", "gsis_id": "00-S", "pfr_id": "StarSt00", "name": "Made Up Starter"},
    {"sleeper_id": "9001", "gsis_id": "00-B", "pfr_id": "BackBa00", "name": "Made Up Backup"},
    {"sleeper_id": "9002", "gsis_id": "00-X", "pfr_id": "XavXa00", "name": "Made Up Xavier"},
    {"sleeper_id": "9003", "gsis_id": "00-X", "pfr_id": None, "name": "Made Up Xavier Sr"},
]
ids = pl.DataFrame(rows)
stats = pl.DataFrame({"player_id": ["00-S", "00-S", "00-B", "00-B", "00-X"],
                      "week": [1, 2, 1, 2, 1],
                      "target_share": [0.30, 0.30, 0.02, 0.02, 0.20],
                      "air_yards_share": [0.40, 0.40, 0.01, 0.01, 0.25]})
fake_nflverse(load_ff_playerids=lambda: ids,
              load_player_stats=lambda seasons, summary_level: stats)
t = load_usage(2025, 2026, byes={})
for sid in ("9001", "9002", "9003"):
    c = t.get(sid); print("usage", sid, "target_share", c.target_share, "air_yards_share", c.air_yards_share)
print("missing_sources:", t.missing_sources)

xw = Crosswalk(rows)
line = lambda pid: RawPlayerLine(pid, pid, "WR", frozenset({"WR"}), "AAA")
for pid in ("9001", "9002", "9003"):
    r = xw.resolve(line(pid)); print("crosswalk", pid, r.gsis_id, r.source)
rev = Crosswalk(list(reversed(rows)))
print("crosswalk, rows in the other order: 9001 ->", rev.resolve(line("9001")).gsis_id)
```

Output:

```
usage 9001 target_share 0.02 air_yards_share 0.01
usage 9002 target_share 0.2 air_yards_share 0.25
usage 9003 target_share 0.2 air_yards_share 0.25
missing_sources: ('snap_counts', 'participation', 'depth_charts')
crosswalk 9001 00-B ff_playerids
crosswalk 9002 00-X ff_playerids
crosswalk 9003 00-X ff_playerids
crosswalk, rows in the other order: 9001 -> 00-S
```

## F4. A rookie's draft-capital flag is joined by name alone

- **File and line:** `src/audible/draft/rookies.py:56-61` (`by_name[normalize_name(pfr_player_name)] = capital`: no
  position, team or uniqueness check; a second draftee of the same name overwrites the first);
  `src/audible/draft/board.py:155-161` (the name lookup is used whenever the gsis lookup misses, which is every
  rookie whose catalog and draft-table gsis are not both filled).
- **Input:** made-up 2026 draft table: LB "Made Up Smith" round 1 pick 9; WR "Twin Name" round 2 pick 40 and TE
  "Twin Name" round 6 pick 190; all with `gsis_id` null (as a fresh class is). Sleeper rookies: an undrafted RB
  "Made Up Smith", the two "Twin Name"s, and the LB as "Made Up Smith Jr.".
- **What happens:** the undrafted RB is flagged `R1.009` (the LB's pick); the round-2 WR is flagged `R6.190` (the
  TE's pick); the LB gets `R1.009` only because the suffix is folded away. `DraftCapital.position` and `.team` are
  read and never compared.
- **What should happen, and the source:** the page's help (`index.html:891-893`): "`R1.008` Where the **NFL**
  drafted him: round 1, pick 8"; the rule for name joins in `espn_ids.py` (exact name AND position, unique on both
  sides). A name that two draftees share, or a draftee at another position, should give no flag.
- **Who notices, when:** Eric on draft night, reading the Signals column; an undrafted rookie labelled a first-round
  pick reads as a reason to take him. The flag does not move the rank (board.py prices capital zero times).
- **Severity:** wrong report.
- **Smallest fix:** key `by_name` on `(normalized name, position bucket)`, drop keys that occur twice, and in
  `_project_line` use the name lookup only when the capital's position matches the line's.

Reproduction `/tmp/r20918/b1_rookie_capital.py`:

```python
"""Rookie draft capital is looked up by gsis first, then by normalised NAME alone.
(a) an undrafted rookie RB shares a name with a drafted rookie LB; (b) two drafted rookies share a
name; (c) a 1st-round rookie whose Sleeper name carries 'Jr.' and whose gsis is not yet in the
draft table, beside a drafted namesake without the suffix."""
from audible.config.loader import load_league
from audible.draft.board import build_board_from_lines
from audible.draft.rookies import DraftCapital, normalize_name
from audible.models import RawPlayerLine

cfg = load_league("/work/leagues/sleeper_boyfun.toml")
# load_draft_capital's own loop, over made-up draft_picks rows (gsis null for most of a new class)
picks = [
    {"round": 1, "pick": 9, "position": "LB", "team": "AAA", "gsis_id": None, "pfr_player_name": "Made Up Smith"},
    {"round": 2, "pick": 40, "position": "WR", "team": "BBB", "gsis_id": None, "pfr_player_name": "Twin Name"},
    {"round": 6, "pick": 190, "position": "TE", "team": "CCC", "gsis_id": None, "pfr_player_name": "Twin Name"},
]
import polars as pl
import audible.adapters.nflverse as nv
nv.draft_picks_frame = lambda seasons: pl.DataFrame(picks)
from audible.draft.rookies import load_draft_capital
by_gsis, by_name = load_draft_capital(2026)
print("by_name:", {k: (v.round, v.pick, v.position, v.team) for k, v in by_name.items()})

def line(pid, name, pos, team, gsis=None):
    return RawPlayerLine(pid, name, pos, frozenset({pos}), team,
                         stats={"rec": 30.0, "rec_yd": 300.0, "rush_yd": 100.0, "idp_tkl_solo": 20.0},
                         ids={"gsis_id": gsis} if gsis else {}, years_exp=0)
lines = [
    line("9201", "Made Up Smith", "RB", "DDD"),       # undrafted RB, not the LB picked 9th
    line("9202", "Twin Name", "WR", "BBB"),            # the round-2 WR
    line("9203", "Twin Name", "TE", "CCC"),            # the round-6 TE
    line("9204", "Made Up Smith Jr.", "LB", "AAA"),    # the actual LB picked 9th
]
board = build_board_from_lines(cfg, lines, dc_by_gsis=by_gsis, dc_by_name=by_name)
for e in sorted(board.entries, key=lambda e: e.player_id):
    print(f"{e.player_id} {e.name:20s} {e.position} {e.team}: flags {list(e.flags)}")
```

Output:

```
by_name: {'made up smith': (1, 9, 'LB', 'AAA'), 'twin name': (6, 190, 'TE', 'CCC')}
9201 Made Up Smith        RB DDD: flags ['rookie:offense', 'R1.009']
9202 Twin Name            WR BBB: flags ['rookie:offense', 'R6.190']
9203 Twin Name            TE CCC: flags ['rookie:offense', 'R6.190']
9204 Made Up Smith Jr.    LB AAA: flags ['rookie:idp', 'R1.009']
```

## F5. A renamed column or an empty id map wipes every usage number, and the cockpit says usage is not degraded

- **File and line:** `src/audible/draft/usage.py:95-99,128` (`_safe` wraps only the *fetch*; the `select` on the id
  map and the `group_by("player_id")` on weekly stats run outside it, so a missing column raises out of
  `load_usage`); `src/audible/draft/service.py:552-573` (`load_usage` runs inside the same `try` as the board build,
  after `self.board` is set, so the error lands in `board_error`); `src/audible/server/state.py:660-668` and
  `server/app.py:177-178` read `board_error` only when there is no board. Separately, an id map that answers with
  0 rows is not added to `missing_sources`.
- **Input:** (a) weekly `player_stats` arrives with its player column named `gsis_id` instead of `player_id`;
  (b) the id map answers with its columns and 0 rows. Everything else loads (snap counts did, and in (a) the
  target shares are there under the other name).
- **What happens:** (a) `board_error` holds `ColumnNotFoundError: unable to find column "player_id"`, `svc.usage`
  stays the empty table, every usage field on every row is `None`, and `/api/state` says `ok: True`,
  `usage_degraded: []`, no message. The snap share, which loaded, is gone too. (b) every usage field is `None`;
  `usage_degraded` names only the two sources the fake did not provide, not the empty id map. Only `/healthz`'s
  `origins` says `ff_playerids: empty`.
- **What should happen, and the source:** `usage.py` docstring: "each is wrapped so a failure costs one field
  rather than the board. `missing_sources` records what could not be read, so the cockpit can say a number is
  absent"; `service.py:555-556`: "a source that will not load costs a column rather than the draft";
  `service.py:571`: "surfaced to the UI, never swallowed". A source whose columns are wrong, or a spine with no
  rows, should be named in `missing_sources`, and the other sources should still load.
- **Who notices, when:** Claude answers "not measured" for every player's usage all evening, with no reason given
  anywhere the cockpit shows; nflverse's weekly stats have renamed a column before (`recent_team` became `team`).
- **Severity:** wrong report.
- **Smallest fix:** in `load_usage`, run each source's aggregation inside `_safe` too (and check the id map's three
  columns there), and add `ff_playerids` to `missing_sources` when it has 0 rows.

Reproduction `/tmp/r20918/u4_renamed_column.py` (output filtered with `grep "^--\|^   " | cut -c1-200`, because
`board_error` carries polars' multi-line query plan):

```python
"""One nflverse table arrives with a renamed column (weekly player_stats keys its player as
`gsis_id` instead of `player_id`). Real CockpitService.warm_board over a pinned board, then the
real build_state: what does the page get?"""
import sys, time, tempfile, logging
sys.path.insert(0, "/tmp/r20918"); sys.path.insert(0, "/work/scripts")
from pathlib import Path
import polars as pl
from h import fake_nflverse
from audible.config.loader import load_league
from audible.draft import service as svcmod
from audible.server import state as st
from qa_board_fixture import load_board
logging.disable(logging.CRITICAL)

BOARD = load_board("espn_davis_drive")
top = sorted(BOARD.entries, key=lambda e: e.vorp_rank)[0]
ids = pl.DataFrame({"sleeper_id": [top.player_id], "gsis_id": ["00-TOP"], "pfr_id": ["TopTo00"]})
good = pl.DataFrame({"player_id": ["00-TOP"], "week": [1], "target_share": [0.31], "air_yards_share": [0.4]})
snaps = pl.DataFrame({"pfr_player_id": ["TopTo00"], "offense_pct": [0.9]})

EMPTY_IDS = ids.clear()
for label, stats, idf in (("player_stats as published", good, ids),
                     ("player_stats with player_id renamed to gsis_id", good.rename({"player_id": "gsis_id"}), ids),
                     ("id map answered with 0 rows (columns intact)", good, EMPTY_IDS)):
    fake_nflverse(load_ff_playerids=lambda f=idf: f, load_player_stats=lambda s, summary_level, f=stats: f,
                  load_snap_counts=lambda s: snaps)
    st._gap_cache = {}; st._rank_cache = {}; st._bye_cache = {"ATL": 5}
    svcmod.build_board = lambda config: BOARD
    cfg = load_league("/work/leagues/espn_davis_drive.toml")
    svc = svcmod.CockpitService(cfg, state_dir=Path(tempfile.mkdtemp(prefix="aud", dir="/tmp/r20918")), slot_override=3)
    svc.warm_board()
    svc.session.draft_id = "d1"; svc.session.draft_status = "drafting"; svc.health.last_success = time.time()
    S = st.build_state(svc)
    row = next(p for p in S["available"] if p["id"] == top.player_id) if "available" in S else None
    if row is None:
        rows = [p for k in S for p in (S[k] if isinstance(S[k], list) else []) if isinstance(p, dict) and p.get("id") == top.player_id]
        row = rows[0] if rows else {}
    print(f"-- {label}")
    print("   board_error:", svc.board_error)
    print("   svc.usage:", None if svc.usage is None else f"{len(svc.usage.by_player_id)} rows, missing {svc.usage.missing_sources}")
    print("   nflverse origins:", __import__("audible.adapters.nflverse", fromlist=["x"]).origins())
    print("   /api/state ok:", S.get("ok"), " usage_degraded:", S.get("usage_degraded"), " message:", S.get("message"))
    print("  ", top.name, {k: row.get(k) for k in ("target_share", "snap_share", "depth_slot")})
```

Output:

```
-- player_stats as published
   board_error: None
   svc.usage: 1 rows, missing ('participation', 'depth_charts')
   nflverse origins: {'ff_playerids': 'network', 'player_stats_2025': 'network', 'snap_counts_2025': 'network'}
   /api/state ok: True  usage_degraded: ['participation', 'depth_charts']  message: None
   Jahmyr Gibbs {'target_share': 31.0, 'snap_share': 90.0, 'depth_slot': None}
-- player_stats with player_id renamed to gsis_id
   board_error: ColumnNotFoundError: unable to find column "player_id"; valid columns: ["gsis_id", "week", "target_share", "air_yards_share"]
   svc.usage: 0 rows, missing ()
   nflverse origins: {'ff_playerids': 'network', 'player_stats_2025': 'network'}
   /api/state ok: True  usage_degraded: []  message: None
   Jahmyr Gibbs {'target_share': None, 'snap_share': None, 'depth_slot': None}
-- id map answered with 0 rows (columns intact)
   board_error: None
   svc.usage: 0 rows, missing ('participation', 'depth_charts')
   nflverse origins: {'ff_playerids': 'empty', 'player_stats_2025': 'network', 'snap_counts_2025': 'network'}
   /api/state ok: True  usage_degraded: ['participation', 'depth_charts']  message: None
   Jahmyr Gibbs {'target_share': None, 'snap_share': None, 'depth_slot': None}
```

## F6. A gsis id with a blank around it is "matched" but joins nothing

- **File and line:** `src/audible/crosswalk.py:70-75` (a non-empty catalog `gsis_id` is taken as is, source
  `catalog`, and the id map is never consulted); `src/audible/adapters/sleeper.py:309` (`str(entry[k])`, no trim);
  `src/audible/draft/usage.py:109,116,145` (gsis compared untrimmed).
- **Input:** (a) the Sleeper catalog carries `" 00-0000001"` for a receiver; the id map has the clean
  `00-0000001` for the same sleeper id; the opportunity table has a row for `00-0000001`. (b) the depth chart,
  participation and weekly stats carry the gsis with a blank; the id map has it clean.
- **What happens:** (a) the crosswalk reports him `catalog`, matched, match rate 100%; the board gives him
  `modeled_xfp 0.00` and no flag, while an identical player with a clean id gets `opp+125`. (b) target share,
  route participation and depth slot are `None`; only the pfr-keyed snap share survives; nothing is reported.
- **What should happen, and the source:** `news_factor.py:80-81` already says of the same id: "nflverse's gsis id is
  a string like '00-0033873' ... compare trimmed", and `load_depth_rows` strips it; the crosswalk docstring promises
  an unmatched player is "Surfaced, never silently dropped". Ids should be compared trimmed, and a catalog id that
  joins nothing should not count as matched.
- **Who notices, when:** nobody: the `audible crosswalk` report says matched. No committed fixture has a padded id,
  so how often this happens upstream is not known here.
- **Severity:** wrong report (conditional on the input).
- **Smallest fix:** `.strip()` gsis ids where `RawPlayerLine.ids` is built and where `usage.py` / `Crosswalk` key them.

Reproductions `/tmp/r20918/x1_padded_gsis.py` and `/tmp/r20918/u5_padded_ids.py`:

```python
"""The Sleeper catalog's gsis_id carries a leading blank (' 00-0000001'); the id map has the
clean id for the same sleeper id. What does the crosswalk say and what does the board show?"""
from audible.config.loader import load_league
from audible.crosswalk import Crosswalk
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import OpportunityXfp
from audible.models import RawPlayerLine

cfg = load_league("/work/leagues/sleeper_boyfun.toml")
id_rows = [{"sleeper_id": "9301", "gsis_id": "00-0000001"}, {"sleeper_id": "9302", "gsis_id": "00-0000002"}]
xw = Crosswalk(id_rows)
stats = {"rec": 60.0, "rec_yd": 700.0, "rec_td": 4.0}
lines = [
    RawPlayerLine("9301", "Made Up Padded", "WR", frozenset({"WR"}), "AAA", stats=dict(stats),
                  ids={"gsis_id": " 00-0000001"}, years_exp=3),
    RawPlayerLine("9302", "Made Up Clean", "WR", frozenset({"WR"}), "AAA", stats=dict(stats),
                  ids={"gsis_id": "00-0000002"}, years_exp=3),
]
report = xw.resolve_all(lines)
for r in report.resolved: print("crosswalk:", r.sleeper_id, repr(r.gsis_id), r.source, "matched" if r.matched else "UNMATCHED")
print("match_rate:", report.match_rate)
comp = {"rec": 110.0, "rec_yd": 1400.0, "rec_td": 9.0}
opp = {g: OpportunityXfp(g, 17, dict(comp)) for g in ("00-0000001", "00-0000002")}
board = build_board_from_lines(cfg, lines, gsis_by_id={r.sleeper_id: r.gsis_id for r in report.resolved}, opp=opp)
for e in sorted(board.entries, key=lambda e: e.player_id):
    print(f"board: {e.name:16s} modeled_xfp {e.modeled_xfp:7.2f} opp_rank {e.opp_rank} flags {list(e.flags)}")
```

Output:

```
crosswalk: 9301 ' 00-0000001' catalog matched
crosswalk: 9302 '00-0000002' catalog matched
match_rate: 1.0
board: Made Up Padded   modeled_xfp    0.00 opp_rank 2 flags []
board: Made Up Clean    modeled_xfp  249.00 opp_rank 1 flags ['opp+125']
```

```python
"""usage.py: the same id written with a surrounding blank in one table (depth chart gsis ' 00-P',
participation gsis '00-P ') and clean in the id map; and the id map's sleeper_id as text in one
download and as an integer in another."""
import sys; sys.path.insert(0, "/tmp/r20918")
import polars as pl
from h import fake_nflverse, depth_frame, part_frame
from audible.draft.usage import load_usage

for label, ids in (("sleeper_id text", pl.DataFrame({"sleeper_id": ["9401"], "gsis_id": ["00-P"], "pfr_id": ["PadPa00"]})),
                   ("sleeper_id integer", pl.DataFrame({"sleeper_id": [9401], "gsis_id": ["00-P"], "pfr_id": ["PadPa00"]})),
                   ("sleeper_id float (1234.0 form)", pl.DataFrame({"sleeper_id": [9401.0], "gsis_id": ["00-P"], "pfr_id": ["PadPa00"]}))):
    for pad in ("", " "):
        dc = depth_frame([{"dt": "2026-12-17T07:00:00Z", "team": "AAA", "gsis": pad + "00-P", "pos": "WR", "rank": 1}])
        pt = part_frame([("AAA", ["00-P" + pad, "00-Q"], "GO")] * 3 + [("AAA", ["00-Q"], "GO")])
        stats = pl.DataFrame({"player_id": [pad + "00-P"], "week": [1], "target_share": [0.25], "air_yards_share": [0.3]})
        fake_nflverse(load_ff_playerids=lambda i=ids: i, load_depth_charts=lambda s, f=dc: f,
                      load_participation=lambda s, f=pt: f, load_player_stats=lambda s, summary_level, f=stats: f,
                      load_snap_counts=lambda s: pl.DataFrame({"pfr_player_id": ["PadPa00"], "offense_pct": [0.8]}))
        t = load_usage(2025, 2026, byes={})
        c = t.get("9401")
        print(f"{label:32s} gsis padded in nflverse tables={bool(pad)!s:5s}: "
              f"{None if c is None else (c.target_share, c.route_participation, c.snap_share, c.depth_slot)}"
              f"  keys={list(t.by_player_id)} missing={t.missing_sources}")
```

Output:

```
sleeper_id text                  gsis padded in nflverse tables=False: (0.25, 0.75, 0.8, 'WR1')  keys=['9401'] missing=()
sleeper_id text                  gsis padded in nflverse tables=True : (None, None, 0.8, None)  keys=['9401'] missing=()
sleeper_id integer               gsis padded in nflverse tables=False: (0.25, 0.75, 0.8, 'WR1')  keys=['9401'] missing=()
sleeper_id integer               gsis padded in nflverse tables=True : (None, None, 0.8, None)  keys=['9401'] missing=()
sleeper_id float (1234.0 form)   gsis padded in nflverse tables=False: None  keys=['9401.0'] missing=()
sleeper_id float (1234.0 form)   gsis padded in nflverse tables=True : None  keys=['9401.0'] missing=()
```

(The integer and text `sleeper_id` rows are in "Checked, holds"; the `1234.0` form is discussed there too.)

## F7. A player listed twice in the season roster file: current team and vacated shares follow row order (conditional)

- **File and line:** `src/audible/draft/signals.py:39-43` (`current_team_by_gsis`: `setdefault`, the first row wins)
  and `:66-71` (`team_vacated_shares`: `unique(subset=["gsis_id"])`, polars' default `keep="any"`).
- **Input:** last season 00-T had 40 targets for AAA and 30 for BBB; this season's roster file lists 00-T twice,
  AAA then BBB (or the reverse).
- **What happens:** with AAA first, 00-T's current team is AAA, AAA's vacated target share 0.167 and BBB's 0.3;
  with BBB first, BBB and AAA 0.5 (BBB nothing). The `vac+N%` flag of every AAA and BBB receiver and the
  `riser`/`vac` lookups for 00-T follow the file's row order.
- **What should happen, and the source:** `current_team_by_gsis` docstring: "gsis_id -> current-season team". With
  two rows, the latest (by week) is the current team, the same in both functions.
- **Who notices, when:** nobody; a `vac+15%` flag looks the same either way. Whether nflverse's seasonal roster
  file ever lists a player twice could not be checked offline; with one row per player (the first block of the
  output) the answer is right.
- **Severity:** wrong report (conditional on the input).
- **Smallest fix:** in both functions, sort by `week` (when present) and keep the last row per `gsis_id`.

Reproduction `/tmp/r20918/s1_signals.py`:

```python
"""signals.py over made-up nflverse frames: a player traded last season (a row per team), a player
listed twice on this season's roster file, a retired player, a rookie; and the bye join's team codes."""
import sys; sys.path.insert(0, "/tmp/r20918")
import polars as pl
from h import fake_nflverse
from audible.draft import signals

ps = pl.DataFrame({
    "player_id": ["00-T", "00-T", "00-A", "00-B", "00-RET", "00-B2"],
    "team":      ["AAA",  "BBB",  "AAA",  "BBB",  "AAA",    "BBB"],
    "week":      [3,       12,     3,      12,     5,        6],
    "targets":   [40,      30,     60,     70,     20,       0],
    "carries":   [0,       0,      0,      0,      0,        0],
})
for label, ros in (
    ("one roster row each", pl.DataFrame({"gsis_id": ["00-T", "00-A", "00-B", "00-B2", "00-ROOK"],
                                           "team": ["BBB", "AAA", "BBB", "BBB", "AAA"]})),
    ("00-T listed twice (AAA first, then BBB)", pl.DataFrame({"gsis_id": ["00-T", "00-T", "00-A", "00-B", "00-B2"],
                                                         "team": ["AAA", "BBB", "AAA", "BBB", "BBB"]})),
):
    outs = set()
    for trial in range(8):
        r = ros if trial % 2 == 0 else ros.reverse()
        fake_nflverse(load_player_stats=lambda s, summary_level: ps, load_rosters=lambda s, f=r: f)
        cur = signals.current_team_by_gsis(2026)
        vac = signals.team_vacated_shares(2025, 2026)
        outs.add((cur.get("00-T"), tuple(sorted((k, round(v.target, 3)) for k, v in vac.items()))))
    print(f"-- {label}")
    for o in sorted(outs, key=str): print("   00-T current team:", o[0], " vacated target share by team:", o[1])
```

Output:

```
-- one roster row each
   00-T current team: BBB  vacated target share by team: (('AAA', 0.5),)
-- 00-T listed twice (AAA first, then BBB)
   00-T current team: AAA  vacated target share by team: (('AAA', 0.167), ('BBB', 0.3))
   00-T current team: BBB  vacated target share by team: (('AAA', 0.5),)
```

---

## Situation 8: every join over the pinned boards and fixtures

**Committed fixtures** (`/tmp/r20918/s8_fixtures.py`): the crosswalk over `sleeper_players_sample.json` +
`ff_playerids_sample.json`, compared with the id map's name, team (DynastyProcess codes mapped: JAC→JAX, NEP→NE,
LVR→LV) and position; and `build_supplement` over `espn_league_sample.json`'s pool against the same catalog.
**0 players got a row with another name, team or position; 2 got none (the two team defences, by design).**
The supplement's 11 pairs are all the same person, team and position.

Output:

```
  no gsis: HOU    HOU (DEF)
  no gsis: LAR    LAR (DEF)
crosswalk over the catalog sample: 24 rosterable, 2 without a gsis, 0 joined to a row with another name/team/position
ESPN pool sample: 14 players; supplement pairs 11
  3918298 Josh Allen QB BUF -> 4984 Josh Allen QB BUF
  4429795 Jahmyr Gibbs RB DET -> 9221 Jahmyr Gibbs RB DET
  4430807 Bijan Robinson RB ATL -> 9509 Bijan Robinson RB ATL
  3117251 Christian McCaffrey RB SF -> 4034 Christian McCaffrey RB SF
  4362628 Ja'Marr Chase WR CIN -> 7564 Ja'Marr Chase WR CIN
  4426515 Puka Nacua WR LAR -> 9493 Puka Nacua WR LAR
  4430878 Jaxon Smith-Njigba WR SEA -> 9488 Jaxon Smith-Njigba WR SEA
  4361307 Trey McBride TE ARI -> 8130 Trey McBride TE ARI
  4432665 Brock Bowers TE LV -> 11604 Brock Bowers TE LV
  3953687 Brandon Aubrey K DAL -> 11533 Brandon Aubrey K DAL
  -16034 Texans D/ST DEF HOU -> HOU None DEF HOU
  catalog espn_id hits: [('3918298', 'Josh Allen', 'Josh Allen'), ('3117251', 'Christian McCaffrey', 'Christian McCaffrey')]
```

**Pinned boards** (`/tmp/r20918/s8_pinned.py`; `scripts/fixtures/qa-board-*.json`). The pinned usage table has no
name or team, so the checkable join is the depth slot's position against the board's position, and a depth slot
on a player the board has without a team. Summary lines (full output has the first 40 of each list):

```
== sleeper_boyfun: board 7626, usage rows 4530, board players with any usage number 2165
   without any usage number, by position: {'DB': '1297/1779', 'DL': '1015/1440', 'K': '112/157', 'LB': '826/1137', 'QB': '233/355', 'RB': '525/746', 'TE': '459/649', 'WR': '994/1363'}
   top-200 offense with no usage number: 0 []
   depth_slot at another position than the board's: 142
   free agents (no team) with a current depth slot: 117 [(167, 'Jake Moody', 'K', 'PK2'), (263, 'Zane Gonzalez', 'K', 'PK2'), (313, 'Brandon McManus', 'K', 'PK1'), (416, 'Younghoe Koo', 'K', 'PK2'), (417, 'Graham Gano', 'K', 'PK2'), (474, 'Cade York', 'K', 'PK2'), (513, 'Lenny Krieg', 'K', 'PK2'), (577, 'Joshua Karty', 'K', 'PK2'), (677, 'Lucas Havrisik', 'K', 'PK2'), (859, 'Terrion Arnold', 'DB', 'RCB2'), (866, 'Trey Benson', 'RB', 'RB8'), (947, 'Harrison Bryant', 'TE', 'TE4'), (1002, 'Tanner McLachlan', 'TE', 'TE8'), (1032, 'Baylor Cupp', 'TE', 'TE7'), (1048, 'Luke Lachey', 'TE', 'TE8')]
   DEF rows with usage: []
== espn_davis_drive: board 3302, usage rows 2145, board players with any usage number 947
   without any usage number, by position: {'DEF': '32/32', 'K': '112/157', 'QB': '233/355', 'RB': '525/746', 'TE': '459/649', 'WR': '994/1363'}
   top-200 offense with no usage number: 0 []
   depth_slot at another position than the board's: 124
   free agents (no team) with a current depth slot: 61 [(176, 'Jake Moody', 'K', 'PK2'), (237, 'Zane Gonzalez', 'K', 'PK2'), (268, 'Brandon McManus', 'K', 'PK1'), (342, 'Younghoe Koo', 'K', 'PK2'), (343, 'Graham Gano', 'K', 'PK2'), (379, 'Cade York', 'K', 'PK2'), (388, 'Trey Benson', 'RB', 'RB8'), (427, 'Lenny Krieg', 'K', 'PK2'), (465, 'Joshua Karty', 'K', 'PK2'), (565, 'Lucas Havrisik', 'K', 'PK2'), (587, 'Elijah Mitchell', 'RB', 'RB6'), (616, 'Harrison Bryant', 'TE', 'TE4'), (627, 'Kenny McIntosh', 'RB', 'RB5'), (631, 'Cam Akers', 'RB', 'RB7'), (679, 'Tanner McLachlan', 'TE', 'TE8')]
   DEF rows with usage: []
== espn_green_hope: board 3304, usage rows 2148, board players with any usage number 949
   without any usage number, by position: {'DEF': '32/32', 'K': '112/157', 'QB': '232/355', 'RB': '527/750', 'TE': '458/647', 'WR': '994/1363'}
   top-200 offense with no usage number: 0 []
   depth_slot at another position than the board's: 121
   free agents (no team) with a current depth slot: 166 [(258, 'Devin Neal', 'RB', 'RB4'), (284, 'Jam Miller', 'RB', 'KR3'), (308, 'Jarquez Hunter', 'RB', 'RB4'), (312, 'Elijah Mitchell', 'RB', 'RB6'), (334, 'Phil Mafah', 'RB', 'RB3'), (344, 'Kenny McIntosh', 'RB', 'RB5'), (345, 'Cam Akers', 'RB', 'RB7'), (347, 'Jamal Haynes', 'RB', 'RB6'), (354, 'Donovan Edwards', 'RB', 'RB4'), (362, 'Eric Gray', 'RB', 'KR3'), (378, 'Carlos Washington', 'RB', 'RB5'), (387, 'Jordan Mims', 'RB', 'RB6'), (388, 'Owen Wright', 'RB', 'RB6'), (397, 'Blake Watson', 'RB', 'RB7'), (406, 'Dante Miller', 'RB', 'RB7')]
   DEF rows with usage: []
```

- No top-200 offensive player is without a usage number on any of the three boards.
- The position mismatches are, as far as the pinned data shows, of two kinds: kick/punt returner slots
  (`PR1`, `KR1`, ...) — the bug that `tests/test_depth_chart_slots.py` already fixes, since the pinned boards were
  frozen before it; and two-way or listed-elsewhere players (Travis Hunter `LCB1`, Connor Heyward TE `FB1`), which
  the current rule allows when the newest snapshot has no fantasy-position row (documented in its docstring).
- The players without a team who carry a slot are F1.
- No D/ST row carries usage (bye joins by team instead; see below).

## Checked, holds

Each line: situation, what was fed, what the real code did.

**(1) Two players of one name**
- Same position, both in both sources (`e1_supplement.py`): ESPN supplement skips the pair (no match): the drafted
  player stays on the board, by design (`espn_ids.py` docstring).
- Different position (Chris Jonesy RB/TE): each matched to the right board id.
- One retired, still in the Sleeper catalog (father "Marvin Harrisonn" and son "… Jr."): the suffix folds them
  together and the pair is ambiguous, so no match (a miss, by design). In the rookie flags it is F4.
- One a rookie only Sleeper knows: ambiguous on the board side, no match.
- On one team (D/ST is keyed by team; players by name+position): no wrong pair.
- ESPN player missing from the Sleeper catalog with a retired Sleeper namesake ("Solo Namesake"): paired to the
  retired id, which is on no board, so the pick is off the board exactly as a miss would be; the documented rule
  (unique on both sides) is met. Not a finding.
- Crosswalk and usage use no names at all.

**(2) Ids** (`c1_misc.py`, `u5_padded_ids.py`, the polars check below)
- Missing / empty gsis in the catalog → id-map fallback, else `unmatched` (test_crosswalk covers it).
- Sleeper id `0` (int) is skipped, `"0"` is accepted; Sleeper has no player `0`. Holds.
- Text in one table and a number in the other: `sleeper_id` as int or text both key `"9401"`; ESPN ids are
  `str()`'d on both sides of `EspnIdBridge`; `espn_ids._as_int` accepts strings.
- `1234.0`: a float `sleeper_id` would key `"9401.0"` and blank the usage table silently (`u5_padded_ids.py`, last
  two lines), but neither loader produces one: nflreadpy reads the CSV with polars, which infers `Int64` (or
  `String` when the first 100 rows are empty) — checked by reading a made-up CSV both ways; the fallback reads all
  columns as text (`nflverse.py:197-200`). Holds.
- One id given to two players → F3. Changed since the last download: the catalog gsis is "authoritative" by the
  crosswalk docstring and wins over the id map; a new id missing from a stale map shows as `unmatched` in
  `audible crosswalk`. Holds as documented.

**(3) Names** (`e1_supplement.py`): suffix (`Kenneth Walker III`), initials with dots (`D.J.`/`DJ`), apostrophes
(straight and curly), hyphens all match; spaced initials (`D. J.`), accents (`José Ramírez`: the accented letters
are dropped, not folded), nickname (`Hollywood`/`Marquise`), changed surname (`Hines-Allenn`/`Allenn`) do not
match — misses, which the module chose over wrong matches. No wrong pair.

**(4) Teams**
- ESPN D/ST: all 32 `PRO_TEAM_BY_ID` codes match a Sleeper team code with the one alias WSH→WAS (`e1_supplement.py`).
- Byes: nflverse `LA` → `LAR` (`state.py:270`, measured over all 32 teams per its comment); a schedule spelling a
  team two ways would make 33 teams and fail the B1 check (`state.py:309`). Read only, not run.
- The id map's own team codes (`JAC`, `NEP`, `LVR`) are not used by any join.
- OAK→LV: only in seasons before 2020; no fold or board uses them.
- A trade this week / a free agent: the board's team is Sleeper's; the depth slot is F1; the vacated shares use
  nflverse's roster and stats codes on both sides, so they agree (`s1_signals.py`, first block, right answer).
- Team defence: no gsis, `unmatched` (test), no usage row, bye by team.

**(5) Positions**
- Two-way WR/DB: buckets to WR (test_adapters); in the depth chart the WR row beats the CB row in one snapshot
  (test_depth_chart_slots).
- Hybrid DL/LB: classified by granular position (test_adapters); no nflverse join exists for IDP.
- Fullback: Sleeper `FB` vs ESPN RB → no ESPN name match (a miss). `FB` is a fantasy position in the depth chart.
- Spelled differently: depth chart `PK` for K is shown as `PK1`; harmless.

**(6) Tables**
- Duplicate rows in ff_opportunity: totals and `games` both double, the per-game rate (what the board annualises)
  is unchanged (`c1_misc.py`). Duplicate rows in weekly stats / snap counts: means unchanged.
- A row per team for a traded player: weekly stats and snap counts group by player (fine); participation is F2;
  rosters is F7; vacated shares per (player, team) are right (`s1_signals.py`).
- Last season's rows beside this season's: every loader is asked for one season and cached under that season's key.
- Empty or half table, renamed column: F5. A half id map simply leaves the rest unmatched, which `audible crosswalk` counts.
- Snapshot: a hybrid DL/LB is written once per position asked (`c1_misc.py`, `[('9601','DL'), ('9601','LB')]`);
  nothing in `src/`, `sim/` or `scripts/` reads the snapshot files, so nothing double counts. Holds today.

**(7) What the user sees when a join fails**
- Usage: `None` on the row, never 0 (`state.py:93-99`, `mcp.py:507-515`); a failed fetch is named in
  `usage_degraded`. Exceptions: F5 (not named), F6 (silent).
- Opportunity overlay: an unmatched offensive player falls back to consensus for `opp_rank` (`board.py:344-356`,
  documented "so the column is never empty") and gets no flag; the page does not say the overlay is missing. As
  documented; not a finding.
- ESPN pick with no bridge entry: the pick counts, the player stays on the board, a warning is logged once (draft-sync review).
- Bye: blank for a player without a team.

## Not reached

Nothing in step 2 was left out. Not checked against live upstream data (no network): whether DynastyProcess's map
carries duplicate sleeper ids (F3), whether Sleeper's catalog carries padded gsis ids (F6), and whether nflverse's
season roster file lists a player twice (F7).

## Appendix: `/tmp/r20918/h.py` (shared harness)

{code("h")}
## Appendix: `/tmp/r20918/e1_supplement.py`, `s8_fixtures.py`, `s8_pinned.py`, `c1_misc.py`

{code("e1_supplement")}
{out("e1_supplement")}
{code("s8_fixtures")}
{code("s8_pinned")}
{code("c1_misc")}
{out("c1_misc")}
