# Cheat-sheet review, 2026-12-26 (read-and-reproduce; nothing fixed)

**Commit reviewed: `6bf7361`** (`6bf736198055a9b963994f38676292adf5842110`, "Merge commit 'ec83d8d...' into merged", branch `lanes/q21046`, equal to `refs/lanes/base` at the start). `git status --porcelain` was empty.

Job: read the printed cheat sheet (`src/audible/draft/cheatsheet.py`, the `cheatsheet` command) and the modules whose numbers it prints (`draft/coverage.py`, `opportunity.py`, `signals.py`, `rookies.py`, `board.py`'s projection path, `snapshot.py`, `providers/`), drive the real code, and say what is wrong. Nothing was fixed. Every finding has a reproduction that was **run** against the real code; the code and its output are pasted as printed. Findings 1 to 13 are ordered worst first.

**Baseline.** `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --extra nflverse`, then `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs -q`, run once in the background before anything else: **1549 passed, 147 skipped, 1 xfailed, 0 failed** (counted from the progress lines: the log ends with the Chromium notice and carries no final summary line; the skips are the browser tests, `AUDIBLE_UI_REQUIRED is off`, and one test with no pinned statId-63 lines). The suite is run again at the end, see the last section.

**How the reproductions ran.** On a copy of the repository under `/tmp/repo` (the `cheatsheet` command writes into `<repo>/cheatsheets` and `snapshot` into `<repo>/snapshots`, so it was never run in `/work`), with `PYTHONPATH=/tmp/repo/src`. Boards: the three pinned fixture boards in `scripts/fixtures` (read only for counts, ranks and positions; no name or id from them is quoted here), and made-up boards built with the real `build_board_from_lines` for all four league files (Danger Zone has no pinned board). nflverse frames and the Sleeper adapter's HTTP call were replaced by made-up frames and a fake `_get`; the network was never touched. The one browser measurement used the Chromium at `/tools/current/bin/chromium` through the installed Playwright, with print media emulated. Helper modules shared by the scripts are in the appendix.

**Known and not reported.** What the five 2026-12-25 reviews already name (board-numbers F1-F3, player-ids F1-F7, season-2027 F1-F8 including the snapshot reading the disk copy, backtest F1-F6, draft-advice 1-16), and what CLAUDE.md and `docs/STATE.md` state as limits. The per-game annualisation of the opportunity overlay (one game scaled to 17) is in board-numbers' "Checked" list and is not repeated.

## Result: 13 findings

| # | Severity | Finding |
|---|---|---|
| 1 | missed action | Printed, the position tables are wider than their column: names, projections and flags overprint the next column, and the third column runs off the page |
| 2 | missed action | The printed page stops at 80 overall and 40 per position; targets inside the draft are absent from it, while the CSV and the command's "targets" line count them |
| 3 | wrong report | The sheet is stamped with today's date over inputs of any age; nothing on it or in the command's output says how old they are, or that K and D/ST are empty |
| 4 | missed action | `audible snapshot`: one source that raises aborts the run; the other source (the current-only rankings) is never asked, and no per-source report is printed |
| 5 | missed action | `audible snapshot`: the parquet is written in place; a failed write leaves a broken file that the next run reports as `skipped (exists)`, and `--force` destroys a good file the same way |
| 6 | missed action | A cache JSON file that is cut off ends `cheatsheet` with a bare `JSONDecodeError`, with the network up and no fallback (the frame cache degrades; the JSON cache does not) |
| 7 | wrong report | Every sheet says "Ranked by VORP (superflex)", including the three 1-QB leagues |
| 8 | wrong report | A renamed or missing expected-component column is a silent zero: every opportunity flag flips |
| 9 | wrong report | Postseason rows count in the "recent six games" trajectory and in the team shares; a rested starter becomes a "faller" |
| 10 | wrong report | An opportunity view of zero or less is treated as "no view": opportunity rank 1 and no disagreement, while 0.35 ranks last and disagrees sharply |
| 11 | wrong report (latent: no league file reaches it) | With `value_metric = "scarcity"` the per-position order is not points order and the tier cliffs are meaningless |
| 12 | wrong report (latent: nothing serves the field) | `DraftEntry.carried` is 0 for every player and `modeled_xfp` holds modeled plus carried; the docstring says both are surfaced separately |
| 13 | cosmetic | `normalize_name` deletes an accented letter instead of folding it, so "José" and "Jose" are two rookies |

Severity key as in the earlier reviews: wrong action (a pick made on a wrong answer), missed action (an answer or a capture that is not there), wrong report (words or numbers the data does not support), cosmetic.

---

## 1. Printed, the position tables overprint the next column and run off the page: missed action

- **File and line:** `src/audible/draft/cheatsheet.py:109` (`td,th{... white-space:nowrap}`), `:115-116` (`.cols{column-count:2}` and, in print, `column-count:3`), `:167-183` (the position tables).
- **Input:** `render_html` of the Davis Drive board (any board; the pinned one was used), opened as print media at a US-letter width (816 px, no page margin, the best case) in Chromium 159. The same at 740 px (letter less 0.4 in margins).
- **What happens:** Each cell is `nowrap`, so a position table is as wide as its widest row (name + team + projection + value + flags, 257 to 357 px), but the print layout gives each of the three columns 255 px. The table spills out of its column over the next one: at 816 px the RB table ends 102 px past its column, WR 85 px, TE 89 px; at 740 px the third column's K table ends at 760 px, past the 740 px page (both runs are in the output) (`documentElement.scrollWidth` 760). I looked at the rendered page: flags such as `opp+80 riser` print over the first name of the next column, and the K block is cut at the page edge. On screen at 1280 px nothing overflows (checked, see "Checked, holds").
- **What should happen, and the source:** the file's own docstring: "a printable, connectivity-free artifact" and the page rule `.pos{break-inside:avoid}` (a block meant to stay whole inside one column). A printed line must be readable: the sheet is what Eric drafts from "if the network or the page fails on draft night" (this job's reason). No test renders the print layout.
- **Who notices, and when:** Eric, the first time he prints the sheet, on paper, on draft night, when he reads the tier of a name that is overprinted. The flags are the part that is lost (they are the last cell, and they sit under the next column's names).
- **Smallest fix:** in the `@media print` rule let cells wrap (`td,th{white-space:normal}`) or drop `nowrap` on `.flag` and the name, so a row is no wider than its column. The fix was tried on the saved HTML: with `@media print{td,th{white-space:normal} .pos table{table-layout:fixed}}` the worst overflow goes from 102 px to 0 (second script below).


Reproduction `/tmp/r21046/s4b.py` (throwaway, not committed):

```python
from common import *
import sys, json
from playwright.sync_api import sync_playwright
key=sys.argv[1]; vw=int(sys.argv[2]); media=sys.argv[3]
cfg=LEAGUES[key]; b=pinned(key)
cs=cs_mod.build_cheatsheet(b,cfg,"2026-12-26")
html=cs_mod.render_html(cs)
Path(f"/tmp/r21046/{key}.html").write_text(html,encoding="utf-8")
JS="""()=>{
 const out={pos:[],overall:null};
 const vw=document.documentElement.clientWidth;
 const tb=document.querySelector('table'); const r=tb.getBoundingClientRect();
 out.overall={tableRight:Math.round(r.right),vw:vw,docScrollW:document.documentElement.scrollWidth};
 document.querySelectorAll('.pos').forEach(p=>{
   const pr=p.getBoundingClientRect(); const t=p.querySelector('table').getBoundingClientRect();
   let maxRight=0; p.querySelectorAll('td').forEach(td=>{maxRight=Math.max(maxRight,td.getBoundingClientRect().right)});
   out.pos.push({h:p.querySelector('h3').textContent,divL:Math.round(pr.left),divR:Math.round(pr.right),tableR:Math.round(t.right),maxTdRight:Math.round(maxRight),over:Math.round(maxRight-pr.right)});
 });
 return out;}"""
with sync_playwright() as pw:
    br=pw.chromium.launch(executable_path="/tools/current/bin/chromium",args=["--no-sandbox"])
    pg=br.new_page(viewport={"width":vw,"height":1000})
    pg.emulate_media(media=media)
    pg.set_content(html)
    res=pg.evaluate(JS)
    print(key,media,"viewport",vw,json.dumps(res["overall"]))
    for p in res["pos"]: print("  ",p)
    br.close()
```

Output:

```
espn_davis_drive print viewport 816 {"tableRight": 808, "vw": 816, "docScrollW": 816}
   {'h': 'QB', 'divL': 8, 'divR': 263, 'tableR': 307, 'maxTdRight': 307, 'over': 44}
   {'h': 'RB', 'divL': 8, 'divR': 263, 'tableR': 365, 'maxTdRight': 365, 'over': 102}
   {'h': 'WR', 'divL': 281, 'divR': 535, 'tableR': 620, 'maxTdRight': 620, 'over': 85}
   {'h': 'TE', 'divL': 281, 'divR': 535, 'tableR': 625, 'maxTdRight': 625, 'over': 89}
   {'h': 'K', 'divL': 553, 'divR': 808, 'tableR': 810, 'maxTdRight': 810, 'over': 2}
   {'h': 'DEF', 'divL': 553, 'divR': 808, 'tableR': 808, 'maxTdRight': 808, 'over': 0}
espn_davis_drive print viewport 740 {"tableRight": 732, "vw": 740, "docScrollW": 760}
   {'h': 'QB', 'divL': 8, 'divR': 237, 'tableR': 307, 'maxTdRight': 307, 'over': 70}
   {'h': 'RB', 'divL': 8, 'divR': 237, 'tableR': 365, 'maxTdRight': 365, 'over': 127}
   {'h': 'WR', 'divL': 255, 'divR': 485, 'tableR': 595, 'maxTdRight': 595, 'over': 110}
   {'h': 'TE', 'divL': 255, 'divR': 485, 'tableR': 599, 'maxTdRight': 599, 'over': 115}
   {'h': 'K', 'divL': 503, 'divR': 732, 'tableR': 760, 'maxTdRight': 760, 'over': 28}
   {'h': 'DEF', 'divL': 503, 'divR': 732, 'tableR': 732, 'maxTdRight': 732, 'over': 0}
```


The fix check (`s4d.py`, same page, same width):

```python
from common import *
import json
from playwright.sync_api import sync_playwright
html=Path("/tmp/r21046/espn_davis_drive.html").read_text()
variants={"as shipped":html,
 "flags may wrap + names may wrap in print":html.replace("@media print{","@media print{td,th{white-space:normal} .pos table{table-layout:fixed} ")}
JS="""()=>{let m=0;document.querySelectorAll('.pos').forEach(p=>{const r=p.getBoundingClientRect();p.querySelectorAll('td').forEach(td=>{m=Math.max(m,td.getBoundingClientRect().right-r.right)})});return [Math.round(m),document.documentElement.scrollWidth]}"""
with sync_playwright() as pw:
    br=pw.chromium.launch(executable_path="/tools/current/bin/chromium",args=["--no-sandbox"])
    for k,v in variants.items():
        pg=br.new_page(viewport={"width":816,"height":1000}); pg.emulate_media(media="print"); pg.set_content(v)
        print(k,"-> worst overflow px, page scrollWidth:",pg.evaluate(JS)); pg.close()
    br.close()
```

```
as shipped -> worst overflow px, page scrollWidth: [102, 816]
flags may wrap + names may wrap in print -> worst overflow px, page scrollWidth: [0, 816]
```

---


## 2. The printed page stops at 80 overall and 40 per position, and says so only for "overall": missed action

- **File and line:** `src/audible/draft/cheatsheet.py:152` (`cs.overall[:80]`) and `:170` (`players[:40]`); `src/audible/cli.py:395-396` (the command's target count is taken from the whole board).
- **Input:** the three pinned boards, rendered, then read back with an HTML parser of my own; the players on the page are the first 80 of the overall table plus the first 40 rows of each position table. Draft size is `num_teams x draft_rounds` (128, 128, 200).
- **What happens:** A player ranked below 80 overall and below 40 at his position is on the page nowhere. In Davis Drive 15 of the 128 players the market drafts are not on the page, and 7 of the 50 targets the command counts ("N targets within ADP top-200") are missing, among them WRs with value +46 and +43; Green Hope misses 4 of 60 (RBs worth +94, +60, +43, +38); BoyFun 1 of 36. The CSV has all of them (3302, 3304 and 7626 rows). The overall table's heading says "Top overall"; the position tables' heading, "By position - tiers", does not say they are cut at 40.
- **What should happen, and the source:** the module docstring: "per-position tiers with the value cliffs marked, value-vs-ADP deltas (targets / reaches)"; the command prints "`{targets} targets within ADP top-200`" and the page is the offline copy of the same board. A target that the command counts and the page does not show is a pick the printed sheet cannot suggest. (I found no document that states the 80/40 cut as a limit.)
- **Who notices, and when:** Eric, in rounds 10 to 16 of an 8-team league, looking on paper for the late WR or RB the sheet "should" have as a target; he finds a position table that stops at 40 and no row for the player, and cannot tell that he was cut.
- **Smallest fix:** print every player whose ADP rank is inside the draft (or `num_teams x draft_rounds` rows overall) and every target/reach inside it, or cut the position tables by the draft size and say so in the heading; make the command count what the page shows.


Reproduction `/tmp/r21046/f1.py` (throwaway, not committed):

```python
# F1 -- targets the printed page leaves out. Run: PYTHONPATH=<copy>/src python f1.py
from common import *
from s1 import parse_html
for key in ("espn_davis_drive","espn_green_hope","sleeper_boyfun"):
    cfg=LEAGUES[key]; board=pinned(key)                       # the pinned fixture board
    cs=cs_mod.build_cheatsheet(board,cfg,"2026-12-26")
    tables=parse_html(cs_mod.render_html(cs))
    printed=set(e.player_id for e in cs.overall[:80])         # top overall rows
    for (pos,tps),tb in zip(cs.by_position.items(),tables[1:]):
        n=len([r for r in tb["rows"] if "tier" not in r["cls"]])   # rows really present in the HTML
        printed|={tp.entry.player_id for tp in tps[:n]}
    csv_targets=[e for e in cs.overall if (e.value or 0)>=12]
    drafted=[e for e in cs.overall if e.adp_rank is not None and e.adp_rank<=200]
    cli_targets=[e for e in drafted if (e.value or 0)>=12]    # what cmd_cheatsheet prints
    miss=[e for e in cli_targets if e.player_id not in printed]
    print(f"{key}: CLI says {len(cli_targets)} targets in ADP top-200; on the printed page {len(cli_targets)-len(miss)}; absent {len(miss)}")
    print("   absent:",[(e.position,"board rank",e.vorp_rank,"ADP rank",e.adp_rank,f"value {e.value:+d}") for e in miss])
```

Output:

```
espn_davis_drive: CLI says 50 targets in ADP top-200; on the printed page 43; absent 7
   absent: [('WR', 'board rank', 95, 'ADP rank', 119, 'value +24'), ('WR', 'board rank', 96, 'ADP rank', 108, 'value +12'), ('WR', 'board rank', 100, 'ADP rank', 146, 'value +46'), ('WR', 'board rank', 101, 'ADP rank', 115, 'value +14'), ('WR', 'board rank', 102, 'ADP rank', 145, 'value +43'), ('WR', 'board rank', 105, 'ADP rank', 127, 'value +22'), ('WR', 'board rank', 113, 'ADP rank', 128, 'value +15')]
espn_green_hope: CLI says 60 targets in ADP top-200; on the printed page 56; absent 4
   absent: [('RB', 'board rank', 81, 'ADP rank', 140, 'value +60'), ('RB', 'board rank', 83, 'ADP rank', 176, 'value +94'), ('RB', 'board rank', 107, 'ADP rank', 149, 'value +43'), ('RB', 'board rank', 137, 'ADP rank', 173, 'value +38')]
sleeper_boyfun: CLI says 36 targets in ADP top-200; on the printed page 35; absent 1
   absent: [('WR', 'board rank', 166, 'ADP rank', 178, 'value +14')]
```


The 80/40 cut as counts (`s1b.py`: players the market drafts that are on neither table):

```
espn_davis_drive draft picks 128 ADP-in-range 128 not on printed page 15 Counter({'WR': 13, 'RB': 2})
   of which TARGET: 5  best missing value rank: 91
espn_green_hope draft picks 128 ADP-in-range 128 not on printed page 16 Counter({'RB': 8, 'WR': 8})
   of which TARGET: 0  best missing value rank: 92
sleeper_boyfun draft picks 200 ADP-in-range 200 not on printed page 33 Counter({'WR': 20, 'RB': 8, 'LB': 4, 'DB': 1})
   of which TARGET: 1  best missing value rank: 149
```

---


## 3. The sheet is stamped with today's date over inputs of any age, and over empty sections: wrong report

- **File and line:** `src/audible/cli.py:376-402` (`cmd_cheatsheet`: `date = args.date or today_utc()`, no age read), `src/audible/draft/cheatsheet.py:140` (`Generated {cs.date}`); the disk-first rule is `src/audible/adapters/cache.py` (module docstring: "Present means used"), `adapters/sleeper.py:184-190` (projections are read from disk at any age).
- **Input:** a Davis Drive board built from a disk cache in which every file is 242 days old (JSON file mtimes and the nflverse manifest `fetched_at` set back), the network down (the fake `_get` and every nflreadpy loader raise `ConnectError`), `audible cheatsheet espn_davis_drive --date 2026-12-26`. The made-up universe has no K or D/ST projections.
- **What happens:** exit 0; the sheet says "Generated 2026-12-26" and nothing else about its inputs; the page has no age, no "stale" and no cache note (a search of the HTML for "days old", "stale", "data age", "fetched", "as of" finds none). The only trace is one log line about the players catalog; the 242-day-old projections and nflverse frames say nothing at all. The same run printed `K=0, DEF=0` tiers on the console and wrote empty K and DEF sections on the page (a warning in the log only), so a sheet with no kickers and no defences reads like a finished one.
- **What should happen, and the source:** `tests/test_data_age.py` docstring: "The page's 'board data: N days old' label counts every input of the board" (review season-2027 F5): the cockpit says how old its inputs are; `cache.py` docstring: `/healthz` "can say how old the board's inputs are". The paper copy is the one place that cannot be asked later. `board.py:_check_projected_positions` says a missing K or D/ST "cost a warning" because the board "is still usable" on screen.
- **Who notices, and when:** Eric, after the draft, or never: he prints the sheet at the table in August 2027 from a laptop that has not refreshed since December, and the page tells him it was generated that day.
- **Smallest fix:** have `cmd_cheatsheet` read the age of every input the way `build_state` does (the Sleeper JSON mtimes and the nflverse manifest), print it on the page next to "Generated", and name any league position with zero players on the page and in the command's output.


Reproduction `/tmp/r21046/s9.py` (throwaway, not committed; uses the helpers in the appendix):

```python
from fakes import *
import argparse, io, contextlib, json, os, time, sys, shutil, tempfile, logging
import polars as pl, httpx
from audible import cli
from audible.adapters import sleeper, cache as cache_mod
logging.basicConfig(level=logging.WARNING,stream=sys.stdout,format="   [log] %(message)s")
CACHE=Path("/tmp/r21046/cache9"); shutil.rmtree(CACHE,ignore_errors=True); CACHE.mkdir()
cache_mod.DEFAULT_CACHE_DIR=CACHE
OUT=Path("/tmp/repo/cheatsheets"); shutil.rmtree(OUT,ignore_errors=True)
cfg=LEAGUES["espn_davis_drive"]
# made-up league universe
catalog={}; proj={"QB":[],"RB":[],"WR":[],"TE":[]}
n=0
for pos,cnt in (("QB",20),("RB",40),("WR",60),("TE",25)):
    for j in range(cnt):
        n+=1; pid=str(9000+n)
        catalog[pid]={"full_name":f"Made {pos} {j}","team":"AAA","position":pos,"fantasy_positions":[pos],"years_exp":3,"gsis_id":f"00-{n:07d}"}
        q=1-j/cnt
        st={"rec":80*q,"rec_yd":900*q,"rec_td":6*q,"rush_yd":(900*q if pos=="RB" else 0),"rush_td":5*q if pos=="RB" else 0,
            "pass_yd":4500*q if pos=="QB" else 0,"pass_td":30*q if pos=="QB" else 0,cfg.adp_market:float(n)}
        proj[pos].append({"player_id":pid,"stats":st})
online={"v":True}
def fake_get(self,url,params=None):
    if not online["v"]: raise httpx.ConnectError("network is down (simulated)")
    if url.endswith("/players/nfl"): return catalog
    pos=[v for k,v in params if k=="position[]"][0]
    return proj.get(pos,[])
sleeper.SleeperAdapter._get=fake_get
ids=pl.DataFrame([{"sleeper_id":p,"gsis_id":c["gsis_id"]} for p,c in catalog.items()])
frames={"load_ff_playerids":lambda: ids,
 "load_draft_picks":lambda s: pl.DataFrame({"round":[1],"pick":[1],"position":["QB"],"team":["AAA"],"gsis_id":["00-0000001"],"pfr_player_name":["x"]}),
 "load_ff_opportunity":lambda seasons,stat_type: pl.DataFrame({"player_id":[c["gsis_id"] for c in catalog.values()],"season":[2025]*n,"week":[1]*n,"receptions_exp":[3.0]*n}),
 "load_rosters":lambda s: pl.DataFrame({"gsis_id":[c["gsis_id"] for c in catalog.values()],"team":["AAA"]*n}),
 "load_player_stats":lambda s,summary_level: pl.DataFrame({"player_id":[c["gsis_id"] for c in catalog.values()],"team":["AAA"]*n,"week":[1]*n,"targets":[4]*n,"carries":[1]*n})}
tmp=install(frames,tmp=CACHE/"nfl")
def run_cli(label,argv):
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf):
        try: rc=cli.main(argv)
        except BaseException as e: rc=f"raised {type(e).__name__}: {str(e)[:70]}"
    print(label,"-> exit",rc); print("   "+"\n   ".join(buf.getvalue().strip().splitlines()))
run_cli("1. online, fresh","cheatsheet espn_davis_drive --date 2026-12-26".split())
# age every input 242 days and take the network away
old=time.time()-242*86400
for p in CACHE.rglob("*.json"): os.utime(p,(old,old))
mf=CACHE/"nfl"/"nflverse"/"manifest.json"; m=json.loads(mf.read_text())
for k in m: m[k]["fetched_at"]=old
mf.write_text(json.dumps(m))
online["v"]=False
def boom(*a,**k): raise httpx.ConnectError("network is down (simulated)")
nflverse._require_nflreadpy=lambda: SimpleNamespace(**{k:boom for k in frames})
run_cli("2. network down, every input 242 days old, today's date","cheatsheet espn_davis_drive --date 2026-12-26".split())
html=(OUT/"espn_davis_drive_2026-12-26.html").read_text()
import re
print("   sheet says:",re.search(r"Generated [^.]*\.",html).group(0),"| mentions age/old/stale:",bool(re.search(r"days old|stale|data age|fetched|as of",html,re.I)))
print("   files:",sorted(p.name for p in OUT.iterdir()))
```

Output:

```
1. online, fresh -> exit 0
   Building cheat sheet for [espn_davis_drive] Davis Drive Alumni FF League (value=vorp)...
     145 players; tiers/pos: QB=1, RB=1, WR=1, TE=1, K=0, DEF=0
     71 targets within ADP top-200 (of 145 drafted-range players)
     CSV  -> /tmp/repo/cheatsheets/espn_davis_drive_2026-12-26.csv
     HTML -> /tmp/repo/cheatsheets/espn_davis_drive_2026-12-26.html
   [log] players catalog fetch failed (network is down (simulated)); using the cached copy
2. network down, every input 242 days old, today's date -> exit 0
   Building cheat sheet for [espn_davis_drive] Davis Drive Alumni FF League (value=vorp)...
     145 players; tiers/pos: QB=1, RB=1, WR=1, TE=1, K=0, DEF=0
     71 targets within ADP top-200 (of 145 drafted-range players)
     CSV  -> /tmp/repo/cheatsheets/espn_davis_drive_2026-12-26.csv
     HTML -> /tmp/repo/cheatsheets/espn_davis_drive_2026-12-26.html
   sheet says: Generated 2026-12-26. | mentions age/old/stale: False
   files: ['espn_davis_drive_2026-12-26.csv', 'espn_davis_drive_2026-12-26.html']
```

---


## 4. `audible snapshot`: one source that raises aborts the run and the other is never asked: missed action

- **File and line:** `src/audible/snapshot.py:95` (`run` is a list comprehension over `capture`, which catches only `SourceNotCaptured`), `src/audible/cli.py:430-472` (`cmd_snapshot` has no handler and prints its per-source lines only after `run` returns).
- **Input:** `audible snapshot` (default sources `sleeper rankings`) on the weekly cron when the first source raises an ordinary error, here `httpx.ConnectError` from the Sleeper call (no stored copy to fall back to; a fake adapter stands in for the HTTP call), while FantasyPros rankings answer.
- **What happens:** `run` raises on the first source, the rankings source is never called (`second source called: 0`), no file is written for either, nothing is printed but a traceback; the command ends by the uncaught exception (Python status 1). Had the first source raised `SourceNotCaptured` instead (the case the code handles), the second is captured and both are reported (`2b` below).
- **What should happen, and the source:** `nflverse.py:249` ("Current-only (no historical archive), so we snapshot it weekly -- see audible.snapshot") and the `snapshot.py` docstring ("You can never backtest rankings you didn't save"). The rankings of that week exist only that week; losing them because Sleeper was unreachable is losing the thing the command is for, and the two sources are independent.
- **Who notices, and when:** nobody on the day (cron; the traceback goes to a mail or a log); in August 2027 when the backtest asks for the weeks it cannot have.
- **Smallest fix:** in `capture` catch `Exception` per source and return a refused `SnapshotResult` with the error text, so `run` always visits every source and `cmd_snapshot` prints and exits 1 after all of them.


Reproduction `/tmp/r21046/s8a.py` (the generic sources, parts 1, 2, 2b, 3) and `s8d.py` (the real `cmd_snapshot` with a fake Sleeper adapter that raises `ConnectError`):

```python
from common import *
import argparse, io, contextlib, os, tempfile
import polars as pl
from audible import snapshot as sn
from audible.snapshot import capture, run, SourceNotCaptured
class Src:
    def __init__(s,name,rows=None,exc=None): s.name=name; s._r=rows; s._e=exc; s.calls=0
    def rows(s):
        s.calls+=1
        if s._e: raise s._e
        return [dict(r) for r in s._r]
d=Path(tempfile.mkdtemp(prefix="snap",dir="/tmp/r21046"))
# 1. same day twice
a=Src("rank",[{"player_id":"1","rank":1}])
r1=capture(a,date="2026-12-26",out_dir=d); a._r=[{"player_id":"1","rank":9}]
r2=capture(a,date="2026-12-26",out_dir=d)
print("1. second run: skipped",r2.skipped,"calls",a.calls,"rank kept",pl.read_parquet(r1.path)["rank"].to_list())
# 2. two sources, first fails with an ordinary error (a dropped connection), second is fine
import httpx
s1=Src("sleeper_projections",exc=httpx.ConnectError("boom")); s2=Src("fantasypros_rankings",[{"player_id":"1","rank":1}])
try:
    res=run([s1,s2],date="2026-12-27",out_dir=d); print("2. results",res)
except Exception as e:
    print("2. run() raised",type(e).__name__,"| second source called:",s2.calls,"| files:",sorted(p.name for p in d.rglob("2026-12-27*")))
# 2b. same two, but the first refuses (SourceNotCaptured): second still captured
s1=Src("sleeper_projections",exc=SourceNotCaptured("empty answer for WR")); s2=Src("fantasypros_rankings",[{"player_id":"1","rank":1}])
res=run([s1,s2],date="2026-12-28",out_dir=d); print("2b.",[(r.source,r.rows,r.refused) for r in res])
# 3. unreadable file under today's name -> next run
(d/"rank"/"2026-12-29.parquet").write_bytes(b"PAR1\x00garbage")
r=capture(Src("rank",[{"player_id":"1","rank":1}]),date="2026-12-29",out_dir=d)
print("3. truncated file for today ->  skipped:",r.skipped,"refused:",r.refused)
try: pl.read_parquet(d/"rank"/"2026-12-29.parquet")
except Exception as e: print("   reading it back:",type(e).__name__)
(d/"rank"/"2026-12-30.parquet").write_bytes(b"")
r=capture(Src("rank",[{"player_id":"1","rank":1}]),date="2026-12-30",out_dir=d)
print("   zero-byte file ->  skipped:",r.skipped)
```

```python
from common import *
import argparse, sys, time, httpx
from audible import cli
from audible.adapters import nflverse, sleeper
class FakeAdapter:
    def get_projections(self,season,position): raise httpx.ConnectError("name resolution failed (simulated)")
    def close(self): pass
sleeper.SleeperAdapter=FakeAdapter
nflverse.load_rankings=lambda rank_type="draft": [{"player_id":"1","rank":1}]
nflverse.rankings_key=lambda t: "ff_rankings_"+t
args=argparse.Namespace(season=None,sources=["sleeper","rankings"],date="2026-12-26",force=False)
try:
    rc=cli.cmd_snapshot(args); print("exit",rc)
except BaseException as e:
    print("cmd_snapshot raised",type(e).__name__,str(e)[:100])
import glob; print("snapshot files:",sorted(glob.glob("/tmp/repo/snapshots/**/*.parquet",recursive=True)))
# via main(): exit code
rc=None
try: rc=cli.main(["snapshot","--date","2026-12-26"])
except BaseException as e: print("main() raised",type(e).__name__)
```

Output:

```
1. second run: skipped True calls 1 rank kept [1]
2. run() raised ConnectError | second source called: 0 | files: []
2b. [('sleeper_projections', 0, 'empty answer for WR'), ('fantasypros_rankings', 1, None)]
3. truncated file for today ->  skipped: True refused: None
   reading it back: ComputeError
   zero-byte file ->  skipped: True
```

```
Snapshotting ['sleeper_projections', 'fantasypros_rankings'] (season 2026) ...
cmd_snapshot raised ConnectError name resolution failed (simulated)
snapshot files: []
```

---


## 5. `audible snapshot`: the file is written in place, so a failed write is kept as the day's capture, and `--force` destroys a good one: missed action

- **File and line:** `src/audible/snapshot.py:58-62` (`_write_parquet` writes straight to the final path), `:75` (`if path.exists() and not force`), `:84`.
- **Input:** a volume that fills during the write (reproduced with `RLIMIT_FSIZE` = 6000 bytes and the real `polars.write_parquet`, `SIGXFSZ` ignored so the write fails with an I/O error), then the next run with space back; and a `--force` run over a good file while the volume is full. Also by hand: a file under today's name that is cut off, or empty.
- **What happens:** the write raises `ComputeError` and leaves a 6000-byte file under the dated name. The next run finds `path.exists()` and prints `skipped (exists)` with exit 0 and writes nothing (`skipped = True rows written 0`); the file cannot be read (`ComputeError`). With `--force`, the failed overwrite truncates the good 2026-12-20 file to 6000 unreadable bytes. A zero-byte or truncated file under today's name is skipped the same way (`s8a.py` part 3).
- **What should happen, and the source:** `snapshot.py` docstring: "Append-only: a past date's file is never overwritten", and "a file of last year's rankings under this week's name is worse than no file, because nothing would ever say so" (the same argument: a broken file under this week's name says nothing). `adapters/cache.py:77` and `:164` (`FrameCache.put`) write a temp file and `replace` it, "atomic: a crash mid-write must not poison the cache": the snapshot store is the one writer here that does not.
- **Who notices, and when:** nobody until the backtest reads the file; a week of current-only rankings is gone and the log says `skipped (exists)`.
- **Smallest fix:** write to `path.with_suffix(".tmp")` and `replace` it into place (as `FrameCache.put` does); and treat an existing file as captured only if `pl.read_parquet_schema(path)` succeeds.

Reproduction `/tmp/r21046/s8c.py`, run as three processes (`setup`, `full` with the size limit, `after` without):

```python
from common import *
import resource, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
import polars as pl
from audible.snapshot import capture
class Src:
    name="fantasypros_rankings"
    def __init__(s,n): s.n=n
    def rows(s): return [{"player_id":str(i),"rank":i,"pad":"x"*200} for i in range(s.n)]
d=Path("/tmp/r21046/fulldisk"); phase=sys.argv[1]
if phase=="setup":
    import shutil; shutil.rmtree(d,ignore_errors=True)
    g=capture(Src(50),date="2026-12-20",out_dir=d); print("good capture:",g.rows,"rows",g.path.stat().st_size,"bytes")
elif phase=="full":
    resource.setrlimit(resource.RLIMIT_FSIZE,(6000,resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
    try: capture(Src(5000),date="2026-12-27",out_dir=d)
    except Exception as e: print("(a) new day, disk full -> raised:",type(e).__name__)
    p=d/"fantasypros_rankings"/"2026-12-27.parquet"; print("    file left behind:",p.exists(),p.stat().st_size,"bytes")
    try: capture(Src(5000),date="2026-12-20",out_dir=d,force=True)
    except Exception as e: print("(b) --force over the good 2026-12-20 file, disk full -> raised:",type(e).__name__)
elif phase=="after":
    r=capture(Src(5000),date="2026-12-27",out_dir=d)
    print("(a) next run, space back: skipped =",r.skipped,"rows written",r.rows,"refused",r.refused)
    for day in ("2026-12-27","2026-12-20"):
        p=d/"fantasypros_rankings"/f"{day}.parquet"
        try: print("   ",day,p.stat().st_size,"bytes, rows readable:",pl.read_parquet(p).height)
        except Exception as e: print("   ",day,p.stat().st_size,"bytes, readable: no ->",type(e).__name__)
```

Output:

```
good capture: 50 rows 2699 bytes
(a) new day, disk full -> raised: ComputeError
    file left behind: True 6000 bytes
(b) --force over the good 2026-12-20 file, disk full -> raised: ComputeError
(a) next run, space back: skipped = True rows written 0 refused None
    2026-12-27 6000 bytes, readable: no -> ComputeError
    2026-12-20 6000 bytes, readable: no -> ComputeError
```

---


## 6. A cache JSON file that is cut off ends the command with a bare `JSONDecodeError`: missed action (low)

- **File and line:** `src/audible/adapters/cache.py:54-60` (`JsonCache.get`) and `:62-71` (`get_stale`): `json.load` is not guarded; callers `adapters/sleeper.py:153` (catalog) and `:184` (projections).
- **Input:** `sleeper_players_nfl.json` cut at 5000 bytes, then `sleeper_projections_2026_WR.json` cut at 300 bytes, network up, `audible cheatsheet espn_davis_drive`. (The code's own `set` is atomic, so a cut file needs an outside cause: a copy of the cache folder to the draft laptop that was interrupted, a disk problem.)
- **What happens:** `JSONDecodeError: Unterminated string starting at: line 1 column 4996 (char 4995)` (and `Expecting ':' delimiter` for the projections), a traceback, no sheet; neither the message nor the exception names the file, and the network, which was up, is not tried. With no cache and no network, the same command ends in a `ConnectError` traceback with no file written (A below); an unknown league is a clean `SystemExit` (D).
- **What should happen, and the source:** `cache.py` `FrameCache.get`: "a corrupt file must degrade, not crash" (`except Exception ... will refetch`), and the module docstring: "a stale entry rather than fail". The JSON cache is the same cache, with the opposite behaviour.
- **Who notices, and when:** Eric on draft night, if the cache folder was damaged; he gets a traceback in place of a sheet, and no hint which file to delete.
- **Smallest fix:** in `JsonCache.get` and `get_stale` catch `json.JSONDecodeError`/`OSError`, log the file name, and return `None` so the adapter fetches or raises its own clear error.

Reproduction `/tmp/r21046/s9b.py` (it re-uses the first half of `s9.py`, listed in finding 3):

```python
exec(open("s9.py").read().split("def run_cli")[0])
def run_cli(label,argv):
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf):
        try: rc=cli.main(argv)
        except BaseException as e: rc=f"raised {type(e).__name__}: {str(e)[:90]}"
    print(label,"-> exit",rc); 
    for l in buf.getvalue().strip().splitlines(): print("   "+l)
print("files before:",sorted(p.name for p in OUT.glob("*")) if OUT.exists() else [])
# A. nothing on disk, network down
online["v"]=False
def boom(*a,**k): raise httpx.ConnectError("network is down (simulated)")
nflverse._require_nflreadpy=lambda: SimpleNamespace(**{k:boom for k in frames})
run_cli("A. no cache, no network","cheatsheet espn_davis_drive --date 2026-12-26".split())
print("   files after:",sorted(p.name for p in OUT.glob("*")) if OUT.exists() else [])
# B. a catalog file cut off mid-write, network available
online["v"]=True
nflverse._require_nflreadpy=lambda: SimpleNamespace(**frames)
(CACHE/"sleeper_players_nfl.json").write_text(json.dumps(catalog)[:5000])
run_cli("B. truncated catalog json on disk, network up","cheatsheet espn_davis_drive --date 2026-12-26".split())
# C. a projections file cut off
(CACHE/"sleeper_players_nfl.json").unlink()
(CACHE/"sleeper_projections_2026_WR.json").write_text(json.dumps(proj["WR"])[:300])
run_cli("C. truncated WR projections json, network up","cheatsheet espn_davis_drive --date 2026-12-26".split())
# D. unknown league / bad date
run_cli("D. unknown league","cheatsheet nope".split())
run_cli("E. date with a path in it","cheatsheet espn_davis_drive --date ../../../tmp/r21046/escaped".split()) if False else None
```

Output:

```
files before: []
A. no cache, no network -> exit raised ConnectError: network is down (simulated)
   Building cheat sheet for [espn_davis_drive] Davis Drive Alumni FF League (value=vorp)...
   files after: []
B. truncated catalog json on disk, network up -> exit raised JSONDecodeError: Unterminated string starting at: line 1 column 4996 (char 4995)
   Building cheat sheet for [espn_davis_drive] Davis Drive Alumni FF League (value=vorp)...
C. truncated WR projections json, network up -> exit raised JSONDecodeError: Expecting ':' delimiter: line 1 column 301 (char 300)
   Building cheat sheet for [espn_davis_drive] Davis Drive Alumni FF League (value=vorp)...
D. unknown league -> exit raised SystemExit: unknown league 'nope'. Known: espn_danger_zone, espn_davis_drive, espn_green_hope, sleeper
```

---


## 7. Every sheet says "Ranked by VORP (superflex)", also the three 1-QB leagues: wrong report

- **File and line:** `src/audible/draft/cheatsheet.py:134` (`metric = "VORP (superflex)" if cs.value_metric == "vorp" else "scarcity / VONA (1-QB)"`); the docstring at `:3-5` says the same ("VORP for superflex A, scarcity/VONA for 1-QB B").
- **Input:** `render_html` for each of the four league files.
- **What happens:** the subtitle of Danger Zone, Davis Drive and Green Hope (one `QB` slot, no `SUPER_FLEX`) reads "Ranked by VORP (superflex)".
- **What should happen, and the source:** `docs/STATE.md` "Standing decisions": "`value_metric = "vorp"`, not scarcity/VONA" for every league (the three ESPN files set `value_metric = "vorp"`, with a comment in `espn_davis_drive.toml:41-44`); the printed words must follow the config, not the 2026 plan.
- **Who notices, and when:** Eric reading the header of a 1-QB sheet; he is told the ranking assumes superflex.
- **Smallest fix:** label by `cs.value_metric` only ("VORP" / "scarcity / VONA"), or by the league's slots when the shape is wanted.

Reproduction `/tmp/r21046/f2.py`:

```python
from madeup import *
import re
for key,cfg in LEAGUES.items():
    cs=cs_mod.build_cheatsheet(board_for(cfg),cfg,"2026-12-26")
    sub=re.search(r"Ranked by ([^.]*)\.",cs_mod.render_html(cs)).group(1)
    print(f"{key}: value_metric={cfg.value_metric!r} QB slots={sum(1 for s in cfg.starting_slots if s=='QB')} SUPER_FLEX={'SUPER_FLEX' in cfg.starting_slots}  -> sheet says 'Ranked by {sub}'")
e=entry("z","WR",-0.4,1); 
print("negative proj prints as:",f"{e.points:.0f}")
```

Output:

```
espn_danger_zone: value_metric='vorp' QB slots=1 SUPER_FLEX=False  -> sheet says 'Ranked by VORP (superflex)'
espn_davis_drive: value_metric='vorp' QB slots=1 SUPER_FLEX=False  -> sheet says 'Ranked by VORP (superflex)'
espn_green_hope: value_metric='vorp' QB slots=1 SUPER_FLEX=False  -> sheet says 'Ranked by VORP (superflex)'
sleeper_boyfun: value_metric='vorp' QB slots=1 SUPER_FLEX=True  -> sheet says 'Ranked by VORP (superflex)'
negative proj prints as: -0
```

---


## 8. A renamed or missing expected-component column is a silent zero: wrong report

- **File and line:** `src/audible/draft/opportunity.py:34` (`comp_cols = [c for c in MODELED_COMPONENTS if c in df.columns]`), used at `:37-50`.
- **Input:** an `ff_opportunity` weekly frame without `receptions_exp` (a renamed upstream column), 40 made-up receivers whose expected season equals their projection plus a little; `season_opportunity`, then the real `build_board_from_lines` for `sleeper_boyfun`.
- **What happens:** `season_opportunity` returns 10 components instead of 11, no log, no error; every receiver's modeled xFP loses `rec x 0.5 x receptions`, the mean overlay falls from 194.5 to 151.7 against a consensus of 176.2, and the 22 players flagged flip from `opp+20..` (buy) to `opp-21..` (sell). The flags are what the sheet prints beside each name.
- **What should happen, and the source:** `coverage.py` docstring: "Every league scoring key resolves to one of three states so the carried tail is an audited decision, never a silent zero" and "verified against the live 159 columns": the modeled columns are the audited set, and a missing one is a decision nobody made. The sister rule for usage: review player-ids F5 ("a renamed column ... wipes every usage number, and the cockpit says usage is not degraded"), fixed by naming what did not load.
- **Who notices, and when:** Eric, at the table, reading `opp-22 faller` beside half the receivers in August 2027 after a nflverse column rename; nothing in the logs says why.
- **Smallest fix:** in `season_opportunity` raise (or log loudly and return `{}`) when any `MODELED_COMPONENTS` column is absent from the frame.

Reproduction `/tmp/r21046/f4.py`:

```python
from fakes import *
import polars as pl, random, logging, sys
logging.basicConfig(level=logging.INFO,stream=sys.stdout,format="   [log] %(message)s")
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.coverage import MODELED_COMPONENTS
cfg=LEAGUES["sleeper_boyfun"]; rnd=random.Random(1)
def frame(drop):
    rows=[]
    for i in range(40):
        for w in range(1,18):
            r={"player_id":f"00-{i:07d}","season":2025,"week":w}
            r.update({c:(rnd.uniform(3,7) if c=="receptions_exp" else rnd.uniform(40,90) if c=="rec_yards_gained_exp" else rnd.uniform(.2,.6) if c=="rec_touchdown_exp" else 0.0) for c in MODELED_COMPONENTS if c!=drop})
            rows.append(r)
    return pl.DataFrame(rows)
lines=[RawPlayerLine(f"w{i}",f"Made WR {i}","WR",frozenset({"WR"}),"AAA",{"rec":99-i,"rec_yd":1100-8*i,"rec_td":7,cfg.adp_market:float(i+1)},years_exp=4) for i in range(40)]
gs={f"w{i}":f"00-{i:07d}" for i in range(40)}
for drop in (None,"receptions_exp"):
    f=frame(drop); install({"load_ff_opportunity":lambda seasons,stat_type: f})
    opp=season_opportunity([2025])
    b=build_board_from_lines(cfg,lines,gsis_by_id=gs,opp=opp)
    flags=[x for e in b.entries for x in e.flags if x.startswith("opp")]
    print("column dropped:",drop,"| components read:",len(next(iter(opp.values())).components),"| players flagged opp+/opp-:",len(flags),"of",len(b.entries),"| sample",sorted(set(flags))[:3],"| mean modeled_xfp",round(sum(e.modeled_xfp for e in b.entries)/40,1),"vs mean consensus",round(sum(e.consensus for e in b.entries)/40,1))
```

Output:

```
column dropped: None | components read: 11 | players flagged opp+/opp-: 22 of 40 | sample ['opp+20', 'opp+21', 'opp+22'] | mean modeled_xfp 194.5 vs mean consensus 176.2
column dropped: receptions_exp | components read: 10 | players flagged opp+/opp-: 22 of 40 | sample ['opp-21', 'opp-22', 'opp-23'] | mean modeled_xfp 151.7 vs mean consensus 176.2
```

---


## 9. Postseason rows count in the trajectory and in the team shares: wrong report

- **File and line:** `src/audible/draft/signals.py:139-147` (`trajectory_factors`: `group_by("player_id")`, `sort_by("week").tail(recent_games)`), `:91-104` (`team_vacated_shares` sums every row); no filter on `season_type`.
- **Input:** a `player_stats` weekly frame with `season_type` `REG` for weeks 1-17 and `POST` for weeks 19-21 (the frame `load_player_stats(..., summary_level="week")` returns, per `sim/backfill.py:86,199-206`, which validates exactly `{"REG", "POST"}` in this frame): a receiver with 8 targets in each of 17 games and 4 in each of 3 playoff games, and a twin on a team that missed the playoffs. I did not fetch the live frame (no network): that the live weekly frame carries POST rows is taken from that validation code.
- **What happens:** the playoff games are three of his "last six": recent mean 6.0 against a season mean of 7.4, factor 0.811, which is under the 0.90 line for the `faller` flag. Regular season only: 1.0 and no flag. The twin is 1.0 either way, so two identical seasons get different flags by whether the team played in January. The team totals in `team_vacated_shares` include playoff plays in numerator and denominator.
- **What should happen, and the source:** `signals.py` docstring: "last-N-game usage vs the season average" of the prior season; `sim/adp_join.py:255` counts `season_type == "REG"` only for the same frame.
- **Who notices, and when:** Eric reading `faller` or `riser` beside a player from a deep-playoff team (the flag is advisory, bounded to 0.8-1.2).
- **Smallest fix:** filter `season_type == "REG"` when the column exists, in both functions.

Reproduction `/tmp/r21046/f3.py`:

```python
from fakes import *
import polars as pl
from audible.draft.signals import trajectory_factors, team_vacated_shares
rows=[]
def add(p,team,weeks,t,st="REG"):
    for w in weeks: rows.append({"player_id":p,"team":team,"week":w,"season_type":st,"targets":t,"carries":0})
# a receiver with a steady 8 targets for 17 regular-season games, then 3 playoff games in which he saw 4 (game-script / injury)
add("00-wr","AAA",range(1,18),8); add("00-wr","AAA",range(19,22),4,"POST")
# the same receiver on a team that did not make the playoffs
add("00-wr2","BBB",range(1,18),8)
fr=pl.DataFrame(rows)
install({"load_player_stats":lambda s,summary_level: fr})
t=trajectory_factors(2025)
print("with the POST rows the code reads:",{k:(round(v.factor,3),round(v.recent_mean,2),round(v.season_mean,2)) for k,v in t.items()})
reg=fr.filter(pl.col("season_type")=="REG")
install({"load_player_stats":lambda s,summary_level: reg})
t=trajectory_factors(2025)
print("regular season only:             ",{k:(round(v.factor,3),round(v.recent_mean,2),round(v.season_mean,2)) for k,v in t.items()})
print("flags a board would carry at factor<0.90:", "faller" )
```

Output:

```
with the POST rows the code reads: {'00-wr2': (1.0, 8.0, 8.0), '00-wr': (0.811, 6.0, 7.4)}
regular season only:              {'00-wr': (1.0, 8.0, 8.0), '00-wr2': (1.0, 8.0, 8.0)}
flags a board would carry at factor<0.90: faller
```

---


## 10. An opportunity view of zero or less is treated as "no view": wrong report

- **File and line:** `src/audible/draft/board.py:373` (`m.modeled if m.modeled > 0 else m.consensus`), feeding `opp_rank` and `deviation` (`:391-394`), served as `opportunity_rank` and `opportunity_disagrees` (`server/mcp.py:489,506`) and the page's opp column.
- **Input:** three receivers with the same consensus (about 190 to 197) and an injured prior season (5 games): expected components all zero (A), all 0.001 (C), and zero with a heavy fumble line so the carried tail is -8 (B); 30 ordinary receivers around them; `sleeper_boyfun`.
- **What happens:** A (view 0.0) gets `opp_rank` 1 and `deviation False`; B (view -8.0) gets `opp_rank` 2, `deviation False`; C (view 0.35) gets `opp_rank` 33, last, `deviation True`. The player with the worst opportunity view reads as the best-ranked and in agreement with consensus; a hair more reads as the last and in sharp disagreement.
- **What should happen, and the source:** the comment at `board.py:361-363`: "The opportunity view only exists for matched offense; everyone else falls back to consensus". A matched player has a view, whatever its sign.
- **Who notices, and when:** Claude or Eric on `player_lookup`/`recommend` for a player back from a lost year: "opportunity disagrees: False" next to an opportunity rank of 1.
- **Smallest fix:** test for the presence of an opportunity row (`m.model`/a flag on `_Proj`), not for `modeled > 0`.

Reproduction `/tmp/r21046/s6b.py`:

```python
from fakes import *
import polars as pl
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.coverage import MODELED_COMPONENTS
cfg=LEAGUES["sleeper_boyfun"]
cols=list(MODELED_COMPONENTS)
def row(g,w,v): 
    r={"player_id":g,"season":2025,"week":w}; r.update({c:v for c in cols}); return r
rows=[]
# 30 filler receivers with a real season so ranks are spread
lines=[];gs={}
import random; rnd=random.Random(3)
for i in range(30):
    g=f"00-F{i:04d}"; gs[f"f{i}"]=g
    for w in range(1,18): rows.append(row(g,w,0.0)|{"receptions_exp":rnd.uniform(2,6),"rec_yards_gained_exp":rnd.uniform(30,90),"rec_touchdown_exp":rnd.uniform(.1,.5)})
    lines.append(RawPlayerLine(f"f{i}",f"Filler {i}","WR",frozenset({"WR"}),"AAA",{"rec":50+i,"rec_yd":600+10*i,"rec_td":4,cfg.adp_market:float(i+1)},years_exp=4))
# two receivers who were injured all of 2025: expected components 0 for 5 games
for pid,fl in (("zeroA",0.0),("zeroB",8.0),("zeroC",0.0)):
    g="00-"+pid; gs[pid]=g
    for w in range(1,6): rows.append(row(g,w,0.001 if pid=="zeroC" else 0.0))
    lines.append(RawPlayerLine(pid,f"Injured {pid}","WR",frozenset({"WR"}),"AAA",{"rec":90,"rec_yd":1100,"rec_td":7,"fum_lost":fl,cfg.adp_market:float({"zeroA":40,"zeroB":41,"zeroC":42}[pid])},years_exp=4))
install({"load_ff_opportunity":lambda seasons,stat_type: pl.DataFrame(rows)})
opp=season_opportunity([2025])
b=build_board_from_lines(cfg,lines,gsis_by_id=gs,opp=opp)
for e in b.entries:
    if e.player_id.startswith("zero"):
        print(e.player_id,"fum_lost",[l.stats.get("fum_lost",0) for l in lines if l.player_id==e.player_id][0],"consensus",round(e.consensus,1),"opp view (modeled_xfp)",round(e.modeled_xfp,2),"consensus_rank",e.consensus_rank,"opp_rank",e.opp_rank,"deviation",e.deviation)
```

Output:

```
zeroA fum_lost 0.0 consensus 197.0 opp view (modeled_xfp) 0.0 consensus_rank 1 opp_rank 1 deviation False
zeroC fum_lost 0.0 consensus 197.0 opp view (modeled_xfp) 0.35 consensus_rank 2 opp_rank 33 deviation True
zeroB fum_lost 8.0 consensus 189.0 opp view (modeled_xfp) -8.0 consensus_rank 3 opp_rank 2 deviation False
```

---


## 11. With `value_metric = "scarcity"` the per-position list is not in points order, so the tiers mean nothing: wrong report (latent)

- **File and line:** `src/audible/draft/cheatsheet.py:67-76` (the per-position list is the overall list filtered, i.e. in metric order) feeding `compute_tiers(points)` whose docstring says "Tier numbers per (points-desc) player".
- **Input:** `espn_davis_drive` with `value_metric` switched to `scarcity` (`model_copy`; the schema accepts it, `config/schema.py:189`), a made-up board, the real `build_board_from_lines` and `build_cheatsheet`.
- **What happens:** within a position the points are out of order (17 inversions in 40 quarterbacks; the first six QB projections print as 295, 314, 229, 79, 112, 127), so gaps go negative or large at random and the QB table has 18 tiers against 10 for the same players under VORP.
- **What should happen, and the source:** the `compute_tiers` docstring above; the module docstring still describes scarcity as League B's metric ("scarcity/VONA for 1-QB B").
- **Who notices, and when:** nobody today: no league file sets scarcity (all four say `vorp`, so the three 1-QB files and BoyFun are fine; on the three pinned boards the only out-of-order pairs are floating-point noise of about 1e-15). It bites the day someone sets it, as the module's own docstring invites.
- **Smallest fix:** sort each position's players by points before `compute_tiers` (and print them in that order, or say that the order is the metric's).

Reproduction `/tmp/r21046/s2b.py`:

```python
from madeup import *
cfg=LEAGUES["espn_davis_drive"].model_copy(update={"value_metric":"scarcity"})
b=board_for(cfg)
cs=cs_mod.build_cheatsheet(b,cfg,"d")
for pos,tps in cs.by_position.items():
    pts=[tp.entry.points for tp in tps]
    inv=sum(1 for i in range(len(pts)-1) if pts[i]<pts[i+1]-1e-9)
    tiers=[tp.tier for tp in tps]
    print(pos,"n",len(pts),"points-order inversions",inv,"tiers",max(tiers) if tiers else 0, "first 6 points",[round(x) for x in pts[:6]])
cs2=cs_mod.build_cheatsheet(board_for(LEAGUES["espn_davis_drive"]),LEAGUES["espn_davis_drive"],"d")
print("same board under vorp, QB tiers:",max(tp.tier for tp in cs2.by_position["QB"]),"QB inversions:",sum(1 for a,b2 in zip(cs2.by_position['QB'],cs2.by_position['QB'][1:]) if a.entry.points<b2.entry.points-1e-9))
```

Output:

```
QB n 40 points-order inversions 17 tiers 18 first 6 points [295, 314, 229, 79, 112, 127]
RB n 90 points-order inversions 7 tiers 20 first 6 points [219, 216, 155, 250, 245, 222]
WR n 120 points-order inversions 7 tiers 13 first 6 points [224, 62, 232, 226, 222, 220]
TE n 45 points-order inversions 5 tiers 24 first 6 points [229, 203, 192, 177, 172, 166]
K n 20 points-order inversions 6 tiers 7 first 6 points [106, 59, 102, 71, 92, 114]
DEF n 32 points-order inversions 0 tiers 1 first 6 points [103, 100, 97, 94, 92, 89]
same board under vorp, QB tiers: 10 QB inversions: 0
```

---


## 12. `DraftEntry.carried` is 0 for everyone and `modeled_xfp` holds modeled plus carried: wrong report (latent)

- **File and line:** `src/audible/draft/board.py:188` (`opp_view = annualized * traj_factor * vac_factor + carried_value(...)`) and `:200` (`_Proj(consensus, "consensus", opp_view, 0.0, ...)`: the `carried` argument is the literal `0.0`); `draft/opportunity.py:5-7` ("xFP = modeled + carried ... Both are surfaced separately").
- **Input:** 200 made-up players (QB, RB, WR, TE) through `season_opportunity`, `trajectory_factors`, `team_vacated_shares`, `current_team_by_gsis` and `build_board_from_lines` for `sleeper_boyfun`: a zero season (six games of zero expected), one game, a mid-season trade (two team rows), a null expected part and a missing carried stat. I computed each player's xFP by hand from the raw frames (sum of weight x component, x 17/games, x trajectory, x vacated, + weight x carried stats) before looking at the code's.
- **What happens:** the total matches my hand figure for all 200 (nothing counted twice, nothing lost: 0 differences). But `entry.carried` is 0.0 for all 200 while the hand carried tail is non-zero for all 200, and `entry.modeled_xfp` is the sum of the two.
- **What should happen, and the source:** the docstring above and the field names: `modeled_xfp` modeled, `carried` carried.
- **Who notices, and when:** nobody now: neither field is served (`grep` finds no reader in `src/` but `board.py`) and the CSV has no such column. The first person to print them sees a "carried" of 0 and a "modeled" that includes it.
- **Smallest fix:** pass `modeled=annualized*traj_factor*vac_factor` and `carried=carried_value(...)` separately, and use their sum where `m.modeled` is used as the view.

Reproduction `/tmp/r21046/s6.py`:

```python
from fakes import *
import polars as pl, random, math
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.signals import trajectory_factors, team_vacated_shares, current_team_by_gsis
from audible.draft.coverage import MODELED_COMPONENTS
cfg=LEAGUES["sleeper_boyfun"]
rnd=random.Random(7)
POS=["QB","RB","WR","TE"]; TEAMS=["AAA","BBB","CCC","DDD"]
comp_cols=list(MODELED_COMPONENTS)
opp_rows=[];ps_rows=[];ros=[];lines=[];gsis_by={}
kind={}
for i in range(200):
    pid=f"p{i:03d}"; g=f"00-{i:07d}"; pos=POS[i%4]; team=TEAMS[i%4 if i%8<4 else (i+1)%4]
    k=("zero" if i%25==0 else "one" if i%25==1 else "trade" if i%25==2 else "nullpart" if i%25==3 else "plain")
    kind[pid]=k
    games={"zero":6,"one":1,"trade":14,"nullpart":12,"plain":rnd.randint(4,17)}[k]
    for w in range(1,games+1):
        row={"player_id":g,"season":2025,"week":w}
        for c in comp_cols:
            row[c]=0.0 if k=="zero" else (None if (k=="nullpart" and c in("rec_touchdown_exp","pass_yards_gained_exp") ) else round(rnd.uniform(0,3)*(40 if "yards" in c else 1)/ (1 if "yards" in c else 3),3))
        opp_rows.append(row)
        t0 = team if (k!="trade" or w<=7) else TEAMS[(TEAMS.index(team)+1)%4]
        ps_rows.append({"player_id":g,"team":t0,"week":w,"targets":rnd.randint(0,10) if pos!="QB" else 0,"carries":rnd.randint(0,20) if pos in("RB","QB") else 0})
    ros.append({"gsis_id":g,"team":team})
    stats={"rec":rnd.uniform(0,90),"rec_yd":rnd.uniform(0,1000),"rec_td":rnd.uniform(0,8),"rush_yd":rnd.uniform(0,900),"rush_td":rnd.uniform(0,6),
           "pass_yd":rnd.uniform(0,4500) if pos=="QB" else 0,"pass_td":rnd.uniform(0,30) if pos=="QB" else 0,"pass_int":rnd.uniform(0,15) if pos=="QB" else 0,
           "rush_40p":rnd.uniform(0,3),"rec_40p":rnd.uniform(0,3),"rec_30_39":rnd.uniform(0,3),"fum_lost":rnd.uniform(0,4),cfg.adp_market:float(i+1)}
    if k=="nullpart": stats.pop("rec_40p")   # carried part missing from the consensus line
    lines.append(RawPlayerLine(player_id=pid,name=f"Made {i}",primary_position=pos,eligible_positions=frozenset({pos}),team=team,stats=stats,years_exp=4))
    gsis_by[pid]=g
frames={"load_ff_opportunity":lambda seasons,stat_type: pl.DataFrame(opp_rows),
        "load_player_stats":lambda seasons,summary_level: pl.DataFrame(ps_rows),
        "load_rosters":lambda seasons: pl.DataFrame(ros)}
install(frames)
opp=season_opportunity([2025]); traj=trajectory_factors(2025); vac=team_vacated_shares(2025,2026); teams=current_team_by_gsis(2026)
board=build_board_from_lines(cfg,lines,gsis_by_id=gsis_by,opp=opp,traj=traj,vacated=vac,teams=teams)
ent={e.player_id:e for e in board.entries}
# --- by hand, from the code comments' rule, with my own arithmetic over the raw frames
def by_hand(line,g):
    sc=cfg.scoring_for(line.primary_position)
    rows=[r for r in opp_rows if r["player_id"]==g]
    n=len(rows)
    tot={c:sum((r[c] or 0.0) for r in rows) for c in comp_cols}
    modeled=sum(sc.get(MODELED_COMPONENTS[c],0.0)*tot[c] for c in comp_cols)
    ann=modeled*17/max(n,1)
    # trajectory
    prow=sorted([r for r in ps_rows if r["player_id"]==g],key=lambda r:r["week"])
    opps=[r["targets"]+r["carries"] for r in prow]
    sm=sum(opps)/len(opps); rm=sum(opps[-6:])/len(opps[-6:])
    tf=1.0 if sm<=0 else min(1.2,max(0.8,rm/sm))
    # vacated
    pos=line.primary_position; team=teams.get(g)
    # shares last season by team
    return ann,tf,modeled,n
tot_bad=0; shown=0
carried_keys=("rush_40p","rec_40p","rec_30_39","fum_lost")
for line in lines:
    g=gsis_by[line.player_id]; e=ent[line.player_id]
    ann,tf,modeled,n=by_hand(line,g)
    sc=cfg.scoring_for(line.primary_position)
    carried=sum(sc.get(k,0.0)*line.stats.get(k,0.0) for k in carried_keys)
    # vacated share by hand
    pos=line.primary_position
    team=next(r["team"] for r in ros if r["gsis_id"]==g)
    # team totals last season
    tt=sum(r["targets"] for r in ps_rows if r["team"]==team); tc=sum(r["carries"] for r in ps_rows if r["team"]==team)
    gone_t=gone_c=0.0
    seen=set()
    for r in ps_rows:
        if r["team"]!=team: continue
        key=r["player_id"]
        if key in seen: continue
        seen.add(key)
        pt=sum(x["targets"] for x in ps_rows if x["player_id"]==key and x["team"]==team)
        pc=sum(x["carries"] for x in ps_rows if x["player_id"]==key and x["team"]==team)
        cur=next((x["team"] for x in ros if x["gsis_id"]==key),None)
        if cur!=team:
            gone_t+=pt/max(tt,1); gone_c+=pc/max(tc,1)
    vf=1.0
    if pos in("WR","TE"): vf=1+min(.15,.5*gone_t)
    elif pos=="RB": vf=1+min(.15,.5*gone_c)
    exp=ann*tf*vf+carried
    got=e.modeled_xfp
    if abs(exp-got)>1e-6:
        tot_bad+=1
        if shown<6: shown+=1; print("DIFF",kind[line.player_id],line.player_id,pos,"by hand",round(exp,3),"code",round(got,3),"| carried hand",round(carried,3),"entry.carried",e.carried)
print("players",len(lines),"| modeled_xfp differs from by-hand:",tot_bad)
print("entry.carried nonzero for:",sum(1 for e in board.entries if e.carried!=0),"of",len(board.entries),"| hand carried nonzero for",sum(1 for l in lines if sum(cfg.scoring_for(l.primary_position).get(k,0)*l.stats.get(k,0) for k in carried_keys)!=0))
for k in ("zero","one","trade","nullpart"):
    pid=next(p for p,v in kind.items() if v==k); e=ent[pid]
    print(k,pid,"points(consensus)",round(e.points,1),"modeled_xfp",round(e.modeled_xfp,1),"carried field",e.carried,"flags",e.flags)
```

Output:

```
players 200 | modeled_xfp differs from by-hand: 0
entry.carried nonzero for: 0 of 200 | hand carried nonzero for 200
zero p000 points(consensus) 217.2 modeled_xfp 0.9 carried field 0.0 flags ('opp-216',)
one p001 points(consensus) 159.8 modeled_xfp 346.2 carried field 0.0 flags ('opp+186',)
trade p002 points(consensus) 129.2 modeled_xfp 418.9 carried field 0.0 flags ('opp+290',)
nullpart p003 points(consensus) 188.9 modeled_xfp 273.4 carried field 0.0 flags ('opp+84', 'faller')
```

---


## 13. `normalize_name` deletes an accented letter instead of folding it: cosmetic

- **File and line:** `src/audible/draft/rookies.py:29` (`re.sub(r"[^a-z\s]", "", name.lower())`).
- **Input:** `normalize_name("José Núñez Jr.")` against `normalize_name("Jose Nunez")`; `"De'Von O'Brien-Smith III"`.
- **What happens:** `'jos nez'` against `'jose nunez'`, so `name_key` differs and a rookie whose two sources spell the accent differently gets no `R1.005` draft-pick flag from the name fallback (a missing flag, never another man's pick). A hyphen is deleted, not spaced: `'devon obriensmith'`.
- **What should happen, and the source:** the join's own docstring (`load_draft_capital`): the name lookup "is the fallback for a fresh class whose ids are not filled in yet"; for it to work the same man in two spellings must get one key.
- **Who notices, and when:** nobody: a flag is absent on a rookie with an accented name in one source and not the other (I did not check whether the live sources differ; the id join is the primary path).
- **Smallest fix:** `unicodedata.normalize("NFKD", ...)` and drop combining marks before the regex; turn hyphens into spaces.

Reproduction `/tmp/r21046/s7b.py` (rookie path and signals, whole script):

```python
from fakes import *
import polars as pl
from audible.draft.rookies import *
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
print("factor:",{p:round(draft_capital_factor(DraftCapital(1,p,"WR","AAA")),4) for p in (-5,0,1,131,262,300)},"None->",draft_capital_factor(None))
print("weight:",[opportunity_weight(g) for g in (-1,0,1,4,5,6,17)])
print("normalize:",repr(normalize_name("José Núñez Jr.")),repr(normalize_name("Jose Nunez")),"| apostrophe",repr(normalize_name("De'Von O'Brien-Smith III")),"| empty",repr(normalize_name(None)),repr(normalize_name("III")))
print("name_key equal for accent/no-accent:",name_key("José Núñez","WR")==name_key("Jose Nunez","WR"))
# draft class with a null pick, a null round (undrafted), a repeated name in one group, SAF
dp=pl.DataFrame({"round":[1,2,None,3,3,4],"pick":[5,40,None,70,80,110],"position":["WR","SAF","WR","RB","RB","OT"],
  "team":["AAA","BBB","CCC","DDD","EEE","FFF"],"gsis_id":["00-1"," 00-2 ",None,None,None,"00-6"],
  "pfr_player_name":["Made Up","Safe Guy","Nopick Man","Same Name","Same Name","Big Tackle"]})
install({"load_draft_picks":lambda s: dp})
g,n=load_draft_capital(2026)
print("by_gsis",{k:(v.round,v.pick) for k,v in g.items()},"| by_name keys",sorted(n))
# rookie with no draft pick through the board
cfg=LEAGUES["espn_davis_drive"]
lines=[RawPlayerLine("r1","Nopick Man","WR",frozenset({"WR"}),"CCC",{"rec":50,"rec_yd":600,"rec_td":4,cfg.adp_market:30.0},years_exp=0),
       RawPlayerLine("r2","Made Up","WR",frozenset({"WR"}),"AAA",{"rec":50,"rec_yd":600,"rec_td":4,cfg.adp_market:31.0},years_exp=0),
       RawPlayerLine("r3","Safe Guy","DB",frozenset({"DB"}),"BBB",{"idp_tkl_solo":60},years_exp=0)]
b=build_board_from_lines(LEAGUES["sleeper_boyfun"],lines,gsis_by_id={"r2":"00-1","r3":"00-2"},dc_by_gsis=g,dc_by_name=n)
for e in b.entries: print(e.name,e.model,e.flags,"points",round(e.points,1))
from audible.draft.cheatsheet import _flags
print("printed flags:",[ (e.name,_flags(e)) for e in b.entries])
# empty roster file through the board path
fr2=pl.DataFrame([{"player_id":"00-b2","team":"BBB","week":w,"targets":5,"carries":2} for w in range(1,5)]+[{"player_id":"00-b1","team":"BBB","week":w,"targets":5,"carries":2} for w in range(1,5)])
ros0=pl.DataFrame({"gsis_id":[],"team":[]},schema={"gsis_id":pl.String,"team":pl.String})
from audible.draft.signals import *
from audible.draft.opportunity import season_opportunity
install({"load_player_stats":lambda s,summary_level: fr2,"load_rosters":lambda s: ros0})
v=team_vacated_shares(2025,2026); t=current_team_by_gsis(2026)
from audible.draft.opportunity import OpportunityXfp
opp={"00-b1":OpportunityXfp("00-b1",17,{"rec":100.0,"rec_yd":1200.0,"rec_td":8.0})}
l=RawPlayerLine("b1","Made B1","WR",frozenset({"WR"}),"BBB",{"rec":100.0,"rec_yd":1200.0,"rec_td":8.0,cfg.adp_market:20.0},years_exp=3)
bb=build_board_from_lines(cfg,[l],gsis_by_id={"b1":"00-b1"},opp=opp,vacated=v,teams=t)
print("empty roster file: vacated",{k:round(x.target,2) for k,x in v.items()},"teams",t,"flags",bb.entries[0].flags)
```

Output:

```
factor: {-5: 1.15, 0: 1.15, 1: 1.15, 131: 1.0006, 262: 0.85, 300: 0.85} None-> 1.0
weight: [0.0, 0.0, 0.2, 0.8, 1.0, 1.0, 1.0]
normalize: 'jos nez' 'jose nunez' | apostrophe 'devon obriensmith' | empty '' ''
name_key equal for accent/no-accent: False
by_gsis {'00-1': (1, 5), '00-2': (2, 40), '00-6': (4, 110)} | by_name keys [('big tackle', 'OT'), ('made up', 'WR'), ('safe guy', 'DB')]
Nopick Man rookie ('rookie:offense',) points 109.0
Made Up rookie ('rookie:offense', 'R1.005') points 109.0
Safe Guy rookie ('rookie:idp', 'R2.040') points 60.0
printed flags: [('Nopick Man', ''), ('Made Up', 'R1.005'), ('Safe Guy', 'R2.040')]
empty roster file: vacated {'BBB': 1.0} teams {} flags ()
```

---


## Checked, holds

Each line is a suspicion that did not reproduce (or reproduced as the design says), one line each, by the situation in the job.

**(1) The sheet against its board**
- Every player once, in board order: on the pinned boards (3302, 3304 and 7626 players) the CSV has one row per board entry, `overall` runs 1..N, and the order equals the metric order (`vorp_rank`); 0 field mismatches (position, name, team, proj to 1 decimal, vorp, scarcity, ADP, value) against the board, read back with `csv.reader` (`s1.py`). Names are not unique (3285 distinct names in 3302 rows): two men of one name are two rows, and I compared by row order, not by name.
- Printed against CSV: with an HTML parser of my own, the first 80 printed rows equal the CSV rows in rank, name, position+tier, team, projection, ADP, value, flags and the target/reach row class, on the three pinned boards and on made-up boards for all four league files (`s1d.py`: 0 mismatches; Danger Zone only on a made-up board); the position tables equal the CSV's first 40 per position in order and tier. The projection is one decimal in the CSV and none in print: they agree to 0.05 (my first reader double-rounded and reported false mismatches; it was fixed to compare against the entry).
- Rank/ADP rounding: CSV and page both use `.0f` on the same value, so they agree (a half rounds to even: `2.5` prints `2`); a negative projection under 0.5 prints `-0` (cosmetic, not reported).
- Written file: UTF-8 without a BOM, `\r\n` row ends from `csv.writer` (the file is written with `write_text`); reading it back with `newline=''` and with the default gives the same 13 rows. On Windows `write_text` would turn `\r\n` into `\r\r\n`; I did not run Windows (Not reached).

**(2) Tiers and cliffs**
- 20000 random lists (0 to 120 players, negative, zero and repeated values) against my own implementation of the docstring rule: 0 differences. Equal values: one tier. One player: `[1]`. Empty: `[]`. Negative values: cliffs found as for positive. A cliff after player 48 is not marked ("players past depth fall in the final tier") and a cliff between 47 and 48 is (`s2.py`).
- Position with none: BoyFun's `DEF` has no players on the pinned board; the page prints an empty `<h3>DEF</h3><table></table>` and the command prints `DEF=0` (cosmetic, not reported). On the pinned boards per-position points are in descending order except 1e-15 float noise (`s2a.py`).

**(3) Targets and reaches**
- Sign: `value = adp_rank - rank among the players the market prices`; TARGET only at value >= 12, REACH only at <= -12; checked on made-up boards for all four files and on the pinned ones; a positive value is a player we rank above the market (`s3.py`, 0 violations).
- Missing ADP: ADP and value are blank in the CSV and `-` on the page, no tag; on the pinned boards 0, 1 and 2 players inside our draft-size top had no ADP (`s3b.py`).
- 8 and 10 teams: `TARGET = 12` / `REACH = -12` is the same number of picks for both (1.5 rounds in 8 teams, 1.2 in 10); no document gives a scaling rule, so not reported. Players with an ADP rank past the end of the draft are tagged when their value is >= 12 (417, 77 and 354 rows of the CSVs on the pinned boards); nothing says to suppress them.

**(4) Names and lines**
- Comma, quote, accent, apostrophe, a leading `=`, `+`, `-`, `@`, a newline, markup, padding spaces, a 60-letter name: every one reads back from the CSV identical with 13 fields per row, and identical from the HTML (`html.escape`) (`s4.py`). A leading `=` is written as is, so a spreadsheet would evaluate it; no document says names are neutralised and no league source has such a name, so not reported.
- No team: blank in the CSV, `-` on the page. Two positions: a hybrid appears once, under his primary bucket (CLAUDE.md says so). No bye: the sheet prints no bye week at all (no source says it should).
- Widest lines: finding 1; the screen layout (1280 px, two columns) has 0 px overflow for all positions (Green Hope run).

**(5) The coverage table**
- 72 distinct scoring keys over the four files and every per-position table: 11 modeled, 4 carried, 57 ignored, each key in exactly one state. Tried key by key against the real code (`season_opportunity` over a frame with all eleven expected columns, then `modeled_xfp` and `carried_value` with a weight of 1 on each key): the stated state equals what the engine does for all 72 (`s5.py`, 0 differences).
- Three offensive keys, `fum`, `fum_rec` and `fum_rec_td`, are "ignored" although the docstring lists first downs, kicker, D/ST and IDP as the ignored set. No number moves: the fixture of live Sleeper projections carries no `fum` or `fum_rec_td` for offense and `fum_rec` only on D/ST rows, so there is nothing to drop. Not reported.

**(6) Expected points**
- 200 made-up players, including a zero season, one game, a mid-season trade (rows of two teams summed once), a null expected part and a missing carried stat: `modeled_xfp` equals my hand figure for all 200; nothing counted twice (finding 12 is the field name only). Vacated shares, the 0.15 cap and the trajectory bound were part of the hand figure.
- A single game or a zero season scaled to 17 games: by design, in board-numbers' "Checked" list.

**(7) Signals and rookies**
- Trajectory: bounded to 0.8-1.2 (a steady drop to zero reads 0.8, a fourfold rise 1.2); a season mean of 0, one game, and a null `targets` give 1.0 (`s7.py`). A team with nobody gone is absent from the vacated table and gets no factor; a team with everyone gone gets 1.0 and the +15% cap.
- A roster file for the new season that is published but empty makes every team's prior offence "gone" in `team_vacated_shares` (1.0 each), but in the board path `teams` is empty too, so the lookup is by `""`, finds nothing, and no `vac+` flag is printed (`s7b.py`, last line).
- Rookies: `draft_capital_factor` is 1.15 at pick 1 and below, 0.85 at 262 and above, 1.0 for no pick and 1.0006 at pick 131 (it is not wired into the board, as its docstring says); `opportunity_weight` is 0 at 0 games and 1.0 from 5; a rookie with no draft pick gets `rookie:*` and no `R` flag and keeps his consensus points; a pick with a null round or pick is skipped; two draftees of one name in one group are in neither lookup; `SAF` joins `DB`.

**(8) The weekly snapshot**
- A second run on one day: `skipped (exists)`, the source is not asked again, the stored rank is unchanged (`s8a.py`, part 1); with `--force` the file is rewritten (existing test).
- Two sources of which one answers with an empty or stored copy: `SourceNotCaptured`, the other is captured, both are reported and the command exits 1 (`2b`).
- Change of year: the file name is the UTC date and the rows carry `season`; the weekly capture of a 2027 date holding 2026 data is season-2027 F7, not repeated.
- A 100-row run of rows without `pts_*` ahead of rows that have them makes `pl.DataFrame(rows)` raise `ComputeError` (`s8e.py`); the sampled live rows of all nine positions carry `pts_std/half/ppr`, so it does not happen on that data.
- An unreadable older file: `capture` never reads an older file, so it cannot be hurt by one; an unreadable file under today's name is finding 5.

**(9) The commands**
- `cheatsheet`: unknown league is a clean `SystemExit` with the known keys; no cache and no network is a `ConnectError` traceback (exit 1) and writes no file, so no older sheet is replaced; the files are named by date, so a sheet of an earlier date is never overwritten by a new one. (Same-date rerun overwrites, which is intended.) Truncated cache JSON and old inputs: findings 6 and 3.
- `snapshot`: stored copy or empty answer: "NOT WRITTEN for this date -- ..." and exit 1, no file. A failing source: finding 4.
- `draft` (calls `build_board` and the same signals): same input path as `cheatsheet`; not run separately.

## Not reached

- A real printer or the PDF of a browser other than Chromium 159 (the overlap in finding 1 is measured in a print-media layout at two widths, not on paper).
- Windows line endings of the CSV, and Excel's reading of a CSV with no BOM.
- Whether the live `load_player_stats` weekly frame carries POST rows (finding 9 takes it from `sim/backfill.py`), and whether the live nflverse and Sleeper names differ in accents (finding 13): no network.
- `cmd_draft` as a command of its own.

## After the commit

`git diff --name-only refs/lanes/base HEAD` lists this file only; the second suite run is in `/work/21046-summary.md`.

---

## Appendix: helper modules the scripts import (throwaway, `/tmp/r21046`, not committed)

`common.py`:

```python
import sys, os
sys.path.insert(0, "/tmp/repo/src"); sys.path.insert(0, "/tmp/repo/scripts")
import audible; assert audible.__file__.startswith("/tmp/repo"), audible.__file__
from pathlib import Path
from audible.config import load_league, load_all_leagues
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft import cheatsheet as cs_mod
LEAGUES = load_all_leagues()
def entry(pid, pos, pts, vrank, srank=None, value=0, name=None, team="XX", adp=None, adp_rank=None, flags=()):
    return DraftEntry(player_id=pid, name=name or f"Player {pid}", position=pos,
        eligible_positions=frozenset({pos}), team=team, model="consensus", points=pts,
        modeled_xfp=0.0, carried=0.0, consensus=pts, vorp=pts, vorp_rank=vrank,
        consensus_rank=vrank, opp_rank=vrank, deviation=False, scarcity=pts,
        scarcity_rank=srank if srank is not None else vrank,
        adp=adp, adp_rank=adp_rank, value=value, flags=tuple(flags))
def pinned(key):
    import qa_board_fixture as q
    return q.load_board(key, Path(f"/tmp/repo/scripts/fixtures/qa-board-{key}.json"))
```

`fakes.py`:

```python
from common import *
from types import SimpleNamespace
import tempfile
from audible.adapters import nflverse
from audible.adapters.cache import FrameCache
def install(loaders, tmp=None):
    tmp=Path(tmp or tempfile.mkdtemp(prefix="nfl",dir="/tmp/r21046"))
    nflverse.FrameCache=lambda *a,**k: FrameCache(tmp)
    nflverse._ORIGINS.clear(); getattr(nflverse,"_EMPTY_ANSWERS",{}).clear()
    nflverse._require_nflreadpy=lambda: SimpleNamespace(**loaders)
    return tmp
```

`madeup.py`:

```python
from common import *
import random
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
def lines_for(cfg, seed=0, n_each=None):
    rnd=random.Random(seed); out=[]
    idx=0
    mk=lambda pos,stats,name,team="AA",yrs=5,elig=None: RawPlayerLine(player_id=f"m{pos}{idx:04d}", name=name, primary_position=pos, eligible_positions=frozenset(elig or {pos}), team=team, stats=stats, years_exp=yrs)
    counts={"QB":40,"RB":90,"WR":120,"TE":45,"K":20,"DEF":32,"DL":60,"LB":60,"DB":60}
    for pos in sorted(cfg.positions):
        for j in range(counts.get(pos,30)):
            idx+=1
            q=1-j/counts.get(pos,30)
            if pos=="QB": st={"pass_yd":4800*q+rnd.uniform(0,300),"pass_td":35*q+rnd.uniform(0,3),"pass_int":12,"rush_yd":300*q}
            elif pos=="RB": st={"rush_yd":1300*q,"rush_td":10*q,"rec":60*q,"rec_yd":450*q,"rec_td":3*q}
            elif pos in("WR","TE"): st={"rec":100*q,"rec_yd":1300*q,"rec_td":9*q}
            elif pos=="K": st={"fgm_30_39":10*q+rnd.uniform(0,2),"fgm_40_49":8*q,"xpm":40*q+10}
            elif pos=="DEF": st={"sack":45*q+10,"int":14*q,"def_td":2*q,"pts_allow_14_20":6*q+2}
            elif pos in("DL","LB","DB"): st={"idp_tkl_solo":70*q,"idp_tkl_ast":30*q,"idp_sack":9*q}
            else: st={}
            st[cfg.adp_market]=float(1+ (idx*1.37)%900) if rnd.random()>0.2 else 999.0
            out.append(mk(pos,st,f"Name {pos}{idx}"))
    return out
def board_for(cfg, seed=0):
    return build_board_from_lines(cfg, lines_for(cfg,seed))
```

`s1.py` (its `parse_html` reader is imported by `f1.py`; the file also does the pinned-board comparison of the first Checked line):

```python
from common import *
import csv, io, re
from html.parser import HTMLParser
class P(HTMLParser):
    def __init__(s): super().__init__(); s.tables=[]; s.cur=None; s.row=None; s.cell=None; s.h=[]; s.hn=None
    def handle_starttag(s,t,a):
        a=dict(a)
        if t=="table": s.tables.append({"h":s.hn,"rows":[]})
        if t=="tr": s.row={"cls":a.get("class",""),"cells":[]}
        if t in("td","th"): s.cell=""; s.colspan=a.get("colspan")
        if t in("h2","h3"): s.hn=""; s.inh=t
    def handle_endtag(s,t):
        if t in("td","th"): s.row["cells"].append(s.cell); s.cell=None
        if t=="tr": s.tables[-1]["rows"].append(s.row); s.row=None
        if t in("h2","h3"): s.inh=None
    def handle_data(s,d):
        if s.cell is not None: s.cell+=d
        elif getattr(s,"inh",None): s.hn=(s.hn or "")+d
def parse_html(h):
    p=P(); p.feed(h); return p.tables
def main():
  for key,cfg in LEAGUES.items():
      try: board=pinned(key); src="pinned"
      except SystemExit: board=None
      if board is None:
          print(key,"no pinned board"); continue
      cs=cs_mod.build_cheatsheet(board,cfg,"2026-12-26")
      rows=list(csv.reader(io.StringIO(cs_mod.render_csv(cs))))
      hdr,body=rows[0],rows[1:]
      ids=[e.player_id for e in board.entries]
      print(key,"board",len(board.entries),"csv rows",len(body),"unique names",len({r[3] for r in body}))
      # order = metric rank
      order_ok=[e.vorp_rank for e in cs.overall]==sorted(e.vorp_rank for e in board.entries)
      print("  overall order == vorp_rank order:",order_ok, "csv overall col 1..N:",[int(r[0]) for r in body]==list(range(1,len(body)+1)))
      bad=0
      for r,e in zip(body,cs.overall):
          d=dict(zip(hdr,r))
          exp=(e.position,e.name,e.team or "",f"{e.points:.1f}",f"{e.vorp:.1f}",f"{e.scarcity:.1f}",f"{e.adp:.0f}" if e.adp is not None else "",str(e.value) if e.value is not None else "")
          got=(d["pos"],d["name"],d["team"],d["proj"],d["vorp"],d["scarcity"],d["adp"],d["value"])
          if exp!=got: bad+=1
      print("  csv field mismatches vs board:",bad)
      t=parse_html(cs_mod.render_html(cs))
      top=t[0]["rows"][1:]
      print("  html overall rows:",len(top),"of",len(body))
      # compare html top rows with csv
      mism=0
      for hr,r in zip(top,body):
          d=dict(zip(hdr,r)); c=hr["cells"]
          # '#',player,pos+tier,tm,proj,adp,val,flags
          ok = c[0]==d["overall"] and c[1]==d["name"] and c[2]==d["pos"]+d["pos_tier"] and c[3]==(d["team"] or "-")
          ok = ok and c[4]==f"{float(d['proj']):.0f}" and c[5]==(d["adp"] or "-") and c[6]==(("%+d"%int(d["value"])) if d["value"]!="" else "-")
          ok = ok and c[7]==d["flags"]
          cls={"TARGET":"target","REACH":"reach","":""}[d["target"]]
          ok = ok and hr["cls"]==cls
          if not ok:
              mism+=1
              if mism<=3: print("   MISMATCH",c,d)
      print("  html top rows mismatching csv:",mism)
      # per position
      pos_tables=t[1:]
      for (pos,tps),tb in zip(cs.by_position.items(),pos_tables):
          printed=[r for r in tb["rows"] if "tier" not in r["cls"]]
          print(f"  {pos}: board {len(tps)} printed {len(printed)} tiers {tps[-1].tier if tps else 0}")

if __name__=='__main__': main()
```
