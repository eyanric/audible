# Cheat sheet, second pass over the repaired whole, 2026-12-26 (read-and-reproduce; nothing fixed)

**Commit reviewed: `780c0bc`** (`780c0bc3b79d7bf534fa53b349b031122dd732d8`, "Merge commit 'ddf159e...' into merged", branch `lanes/q21086`, equal to `refs/lanes/base` at the start). `git status --porcelain` was empty.

**What was reviewed.** The three repairs of 2026-12-26 that followed `docs/reviews/cheat-sheet-2026-12-26.md`, i.e. every commit after `834c654` that touches `src/`:
`cfb569d` (snapshot: ask every source, write through a temporary file, set broken files aside), `d572c0e` (JsonCache: a cut-off file is absent), `3a679dc` (cheat sheet: print layout, every draft player and target, input age, empty positions), `02964cd` (F8), `496d696` (F9), `59f4a08` (F10, F12), `e8430c7` (F13). Eight files changed in `src/` between `834c654` and `780c0bc`: `adapters/cache.py`, `cli.py`, `draft/board.py`, `draft/cheatsheet.py`, `draft/opportunity.py`, `draft/rookies.py`, `draft/signals.py`, `snapshot.py`. I read them whole with their tests (`tests/test_cheatsheet.py`, `test_opportunity_views.py`, `test_snapshot.py`, `test_datacache.py`, `test_empty_downloads.py`, `test_player_joins.py`), and the two earlier documents (`cheat-sheet-2026-12-26.md`, `board-numbers-2026-12-25.md`).

**Baseline.** `UV_CACHE_DIR=/tmp/uv-cache uv sync --frozen --extra nflverse`, then `env AUDIBLE_UI_REQUIRED=0 .venv/bin/python -m pytest -p no:cacheprovider -rs`, once, before anything else: **1639 passed, 147 skipped, 1 xfailed, 0 failed**, exit 0 (counted from the progress characters; the log ends with the Playwright notice and has no summary line). The 147 skips are 146 browser tests that look for Playwright's own Chromium download (not installed here) or need `AUDIBLE_UI_REQUIRED`, and one with no pinned statId-63 lines. The cheat-sheet browser tests are not among them: they run against `/tools/current/bin/chromium` and pass.

**How it was run.** Two copies of the repository under `/tmp`, made with `git archive`: `/tmp/before` = `834c654` (the code before the first fix) and `/tmp/today` = `780c0bc`. Every script is in `/tmp/r21086` (throwaway, not committed), imports the real code of one copy through `ROOT=/tmp/before|/tmp/today` (`common.py`, appendix), and is listed in this document with its output as printed. nflverse loaders and the Sleeper HTTP call were replaced by invented frames and a fake `_get`; no service was asked anything. The pinned boards in `scripts/fixtures/` were read for counts, ranks and layout only; no name or id from them appears here. Every name, team and number below is invented. The league files are named by their keys; the one league display name that the command prints is replaced by `<league name>`. The only network use was the package installs: `uv sync`, and `pypdfium2` + `pillow` installed into `/tmp/r21086/pylib` (not the project) to read and rasterise the printed PDFs. The browser is the one the repository's own print tests use: Playwright driving `/tools/current/bin/chromium`, `page.pdf()`.

**Known and not reported.** What the earlier reviews name (board-numbers F1-F3, player-ids, season-2027, backtest, draft-advice, cheat-sheet 1-13), and what CLAUDE.md, `docs/STATE.md` and the fixed code's own docstrings state as a choice: the position tables show the first 40, every draft player and every counted target and say how many are not shown (`shown_in_position`); a frame missing a modeled column gives no opportunity view and one warning (`season_opportunity`); a frame with no `season_type` column is read whole (`_regular_season`); `normalize_name` deletes a hyphen rather than spacing it; the ESPN name bridge refuses any name that is not unique on both sides.

## Result: 5 findings

| # | Severity | Finding |
|---|---|---|
| 1 | wrong report | The sheet's "Oldest input" is the oldest frame anywhere in the nflverse cache, including frames this board never reads (a backtest season); one old backtest run makes every later sheet say it is that old |
| 2 | missed action (latent) | Since the snapshot repair every capture file is mode 0600 (`mkstemp`), where it was 0644/0664 by the umask; no fix asked for that, and a reader under another user cannot open the archive |
| 3 | wrong report | `audible byes --player NAME` answers with the first of two players of one name and says "not on the board" for a spelling without the accent |
| 4 | cosmetic | On a screen narrower than about 900 px (tablet, phone, half a laptop window) the two-column screen layout overprints flags onto the next column's names; print is fine |
| 5 | cosmetic | The accent fold of the F13 repair (and of the MCP and news folds) deletes letters with a stroke or ligature (`ø`, `ł`, `đ`, `æ`, `ß`, `ı`) instead of folding them, so `Bjørn Ødegård` and `Bjorn Odegard` are two people |

Severity key as in the earlier reviews: wrong action (a pick made on a wrong answer), missed action (an answer or capture that is not there), wrong report (words or numbers the data does not support), cosmetic.

---

## 1. "Oldest input" counts frames the board never reads: wrong report

- **File and line:** `src/audible/server/state.py:526-532` (`_data_vintage` takes `cache_summary()["oldest_age_s"]`, the oldest entry of the whole nflverse manifest; `FrameCache.summary`, `src/audible/adapters/cache.py:187-198`, is `max` over every key), used by `src/audible/cli.py:397-400` (new in `3a679dc`) and printed by `src/audible/draft/cheatsheet.py:216` ("Oldest input: ...") and by the command ("oldest input: ...").
- **Input:** the invented `espn_davis_drive` universe of `s1_cli.py` (appendix), network up, every input fetched today; then one more frame in the same cache, `ff_opportunity_2023`, fetched 200 days ago. A frame of another season is exactly what `audible backtest --prior P --cur C` leaves: `backtest/harness.py:63` calls `build_board(config, prior_season, cur_season)`, which caches `ff_opportunity_P`, `player_stats_P`, `rosters_C`, `draft_picks_C` beside the live board's, and `refresh-data` never refreshes them (it rebuilds the current boards only, `cli.py:814-819`).
- **What happens:** the same board, built from the same five frames (`draft_picks_2026, ff_opportunity_2025, ff_playerids, player_stats_2025, rosters_2026`, all fetched today), goes from "oldest input: 0.0 days old" to "oldest input: 200.0 days old", on the page and in the command's output.
- **What should happen, and the source:** `_data_vintage` docstring: "How old the board's **inputs** are"; `tests/test_data_age.py`: the label "counts every input of the board"; the sheet's own word is "Oldest input". A cached frame that this board does not read is not an input. The repair of cheat-sheet finding 3 was meant to make the paper say how old its inputs are.
- **Who notices, and when:** Eric, on draft day 2027, after any backtest run in the off-season: a sheet printed minutes after `refresh-data` says its inputs are months old. Either he does not trust a fresh sheet, or he learns to ignore the line, and then the line says nothing on the day it is true. The cockpit's "board data: N days old" label reads the same function and says the same.
- **Smallest fix:** count only the frames the board build read: the keys `nflverse` recorded in `_ORIGINS` during `build_board` (or the key list `build_board` uses for the league's seasons), not the whole manifest.

Reproduction `/tmp/r21086/s3_age.py` (imports the universe and `run_cli` of `s1_cli.py`, appendix):

```python
from s1_cli import *
from audible.adapters.cache import FrameCache
from audible.draft.board import build_board  # noqa
run_cli("1. fresh universe, network up","cheatsheet espn_davis_drive --date 2026-12-26".split())
fc=FrameCache(CACHE)
fc.put("ff_opportunity_2023",pl.DataFrame({"player_id":["00-1"],"week":[1]}),source="nflverse/ff_opportunity")   # e.g. left by `audible backtest`
m=json.loads(fc.manifest_path.read_text()); m["ff_opportunity_2023"]["fetched_at"]=time.time()-200*86400; fc.manifest_path.write_text(json.dumps(m))
nflverse._ORIGINS.clear()
run_cli("2. same, plus a 200-day-old 2023 frame in the cache that this board does not read","cheatsheet espn_davis_drive --date 2026-12-26".split())
import audible.draft.board as bmod
print("   keys the board build asked nflverse for:",sorted(nflverse._ORIGINS))
```

Output (`ROOT=/tmp/today`, log lines removed):

```
1. fresh universe, network up -> exit 0
   Building cheat sheet for [espn_davis_drive] <league name> (value=vorp)...
     145 players; tiers/pos: QB=1, RB=1, WR=1, TE=1, K=0, DEF=0
     71 targets within ADP top-200 (of 145 drafted-range players)
     oldest input: 0.0 days old
     No players on the board for: K, DEF
     CSV  -> /tmp/today/cheatsheets/espn_davis_drive_2026-12-26.csv
     HTML -> /tmp/today/cheatsheets/espn_davis_drive_2026-12-26.html
2. same, plus a 200-day-old 2023 frame in the cache that this board does not read -> exit 0
   Building cheat sheet for [espn_davis_drive] <league name> (value=vorp)...
     145 players; tiers/pos: QB=1, RB=1, WR=1, TE=1, K=0, DEF=0
     71 targets within ADP top-200 (of 145 drafted-range players)
     oldest input: 200.0 days old
     No players on the board for: K, DEF
     CSV  -> /tmp/today/cheatsheets/espn_davis_drive_2026-12-26.csv
     HTML -> /tmp/today/cheatsheets/espn_davis_drive_2026-12-26.html
   keys the board build asked nflverse for: ['draft_picks_2026', 'ff_opportunity_2025', 'ff_playerids', 'player_stats_2025', 'rosters_2026']
```

---

## 2. Snapshot captures are written mode 0600 since the repair: missed action (latent)

- **File and line:** `src/audible/snapshot.py:73-74` (`tempfile.mkstemp(...)` creates the temporary file with mode 0600, whatever the umask) and `:151` (`os.replace(tmp, path)` keeps that mode on the capture). Introduced by `cfb569d`.
- **Input:** one capture of an invented source with the real `capture`, under umask 022 and 002, on the code before the fixes and on today's.
- **What happens:** before: 0644 under umask 022, 0664 under umask 002 (the file follows the umask like every other file the project writes). Today: 0600 under both. The ten-week run of situation 5 shows every capture and every `.broken` file at 0600.
- **What should happen, and the source:** this is a difference between the two trees that no fix explains: `cfb569d`'s message and docstrings speak of a temporary file and an atomic move, nothing of who may read the archive. The archive exists to be read later ("You can never backtest rankings you didn't save", `snapshot.py` docstring); the other cache writers (`JsonCache.set`, `FrameCache.put`) create their temporary files with `open`/`write_parquet` and so keep the umask's mode.
- **Who notices, and when:** nobody while the writer and every reader are the same user. The first reader under another user gets `Permission denied` on every week since the repair: the cockpit image runs as `USER audible` (`Dockerfile:45`), so a host cron writing the archive for a container to read, a backup job, or Eric's own account reading files a container wrote. No code in `src/` reads the archive yet (the honesty-gate backtest is future work), so it is latent.
- **Smallest fix:** after `mkstemp`, `os.chmod(tmp, 0o666 & ~umask)` (read the umask once with `os.umask`), or create the temporary name with `mkstemp` and write through `open(name, "wb")` after `os.chmod`.

Reproduction `/tmp/r21086/s5_mode.py`:

```python
from common import *
import os, stat, shutil
from audible.snapshot import capture
class Src:
    name="fantasypros_rankings"
    def rows(self): return [{"player_id":"1","rank":1}]
out=Path("/tmp/r21086/scratch/mode_"+os.path.basename(ROOT)); shutil.rmtree(out,ignore_errors=True)
for um in (0o022,0o002):
    os.umask(um)
    r=capture(Src(),date=f"2027-08-0{2 if um==0o022 else 3}",out_dir=out)
    print(f"umask {oct(um)}: capture {r.path.name} mode {oct(stat.S_IMODE(r.path.stat().st_mode))}; folder mode {oct(stat.S_IMODE(r.path.parent.stat().st_mode))}")
```

Output:

```
=== before
umask 0o22: capture 2027-08-02.parquet mode 0o644; folder mode 0o755
umask 0o2: capture 2027-08-03.parquet mode 0o664; folder mode 0o755
=== today
umask 0o22: capture 2027-08-02.parquet mode 0o600; folder mode 0o755
umask 0o2: capture 2027-08-03.parquet mode 0o600; folder mode 0o755
```

---

## 3. `audible byes --player`: first of two same-named players, and "not on the board" for an accent: wrong report

- **File and line:** `src/audible/cli.py:1517-1520` (`hit = next((e for e in board.entries if e.name.lower() == name), None)`). Not touched by the fixes; found by situation 6 (every place that joins on a name).
- **Input:** a board with two invented receivers named `Mike Example` (teams AAA, bye 5, and BBB, bye 12) and one named `José Núñez` (CCC, bye 9, on my roster); `audible byes espn_davis_drive --player "Mike Example,Jose Nunez"`. `build_board`, `bye_consistency` and `CockpitService` are stand-ins (script below).
- **What happens:** exit 0; one line for `Mike Example` with AAA's bye week 5 and nothing for the BBB player; `'jose nunez': not on the board` although `José Núñez` is on the board and on the roster.
- **What should happen, and the source:** `cmd_byes` docstring: "a wrong bye is the kind of error someone plans a month of lineups around". Elsewhere a typed name is folded and every fit is listed: `server/mcp.py` `_match_names` ("accents gone", returns every row a typed name fits; situation 6 line D shows it listing both players).
- **Who notices, and when:** Eric, planning a lineup or a trade around byes in-season, who asks for the man on BBB and is told week 5, or asks without the accent and is told the player is not there.
- **Smallest fix:** match with the MCP fold (`_stem`) and print every fit (name, position, team, bye), or say "N players of that name" when there is more than one.

Reproduction `/tmp/r21086/s6.py`, part F (the whole script is under situation 6):

```python
from audible import cli
import audible.draft as draft_pkg, audible.server.state as state_mod, audible.draft.service as svc_mod
from audible.draft.board import DraftEntry
def de(pid,name,team):
    return DraftEntry(player_id=pid,name=name,position="WR",eligible_positions=frozenset({"WR"}),team=team,model="consensus",points=100.0,modeled_xfp=0.0,carried=0.0,
        consensus=100.0,vorp=10.0,vorp_rank=1,consensus_rank=1,opp_rank=1,deviation=False,scarcity=1.0,scarcity_rank=1,adp=None,adp_rank=None,value=None,flags=())
board=DraftBoard(league_key=cfg.key,entries=[de("b1","Mike Example","AAA"),de("b2","Mike Example","BBB"),de("b3","José Núñez","CCC")])
draft_pkg.build_board=lambda c: board
state_mod.bye_consistency=lambda season: {"teams":32,"b1":True,"b2":True,"b3":True,"multi_bye":[],"outside_window":[],"byes":{"AAA":5,"BBB":12,"CCC":9},"ok":True,"b4":True,"week_mismatch":[],"per_week":{5:1,9:1,12:1}}
class Pick: player_id="b3"; draft_slot=1; pick_no=1
class Sess:
    slot=1
    def effective_picks(self): return [Pick()]
class FakeSvc:
    def __init__(self,c): self.session=Sess(); self.board=None
    def restore(self): pass
svc_mod.CockpitService=FakeSvc
buf=io.StringIO()
with contextlib.redirect_stdout(buf):
    try: rc=cli.main(["byes",cfg.key,"--player","Mike Example,Jose Nunez"])
    except BaseException as e: rc=f"raised {type(e).__name__}: {e}"
print("F. byes --player 'Mike Example,Jose Nunez' -> exit",rc)
print("   "+"\n   ".join(l for l in buf.getvalue().splitlines() if "Example" in l or "nunez" in l.lower() or "board" in l))
```

Output (same on both trees):

```
F. byes --player 'Mike Example,Jose Nunez' -> exit 0
     Mike Example              WR   AAA  bye week 5
     'jose nunez': not on the board
```

---

## 4. On a narrow screen the two-column layout overprints the next column: cosmetic

- **File and line:** `src/audible/draft/cheatsheet.py:175` (`td,th{... white-space:nowrap}`) and `:183` (`.cols{column-count:2}`); the repair of finding 1 lets names and flags wrap only inside `@media print` (`:184-186`).
- **Input:** `render_html` of the three pinned boards and of the invented 120-player board of `s3_print.py` (long, accented names, four flags on every fourth player), screen media, window widths 1280 to 390 px.
- **What happens:** at 900 px and up the pinned boards fit. At 800 px 7 to 11 cells run past their column (by up to 24 px), at 768 px 21 to 34 cells (up to 40 px), at 390 px 624 to 935 cells and the page scrolls sideways. The invented board, whose names are longer, already overflows at 1024 px. I looked at the picture of the 740 px screen layout (the screen-media PDF at Letter width): the QB table's flags print over the RB column's names, and the RB flags are cut at the page edge. The print layout of the same sheets has no overflow at all (situation 3).
- **What should happen, and the source:** the module docstring: "a printable, connectivity-free artifact"; the repaired print rule (a row is no wider than its column, cheat-sheet review finding 1 and `tests/test_cheatsheet.py::test_print_nothing_runs_off_its_column_or_the_page`). The HTML file is the same artifact when it is opened on a tablet or a phone because the printer or the network failed on draft night, the reason the sheet exists.
- **Who notices, and when:** Eric, only if he reads the sheet on a screen narrower than about 900 px; on a desktop window it is fine.
- **Smallest fix:** apply the print rule's wrapping (`.pos td:first-child, td.flag {white-space:normal}`) outside `@media print` too, or drop to one column below a width (`@media (max-width: 900px) {.cols{column-count:1}}`).

Reproduction `/tmp/r21086/s3_screen.py` (imports `board()` and the Playwright setup from `s3_print.py`, situation 3):

```python
from s3_print import *
JS="""()=>{let m=0,n=0;document.querySelectorAll('.pos').forEach(p=>{const r=p.getBoundingClientRect();p.querySelectorAll('td').forEach(td=>{const g=document.createRange();g.selectNodeContents(td);for(const q of g.getClientRects()) if(q.width>0&&q.right>r.right+0.5){n++;m=Math.max(m,q.right-r.right);break}})});return [n,Math.round(m),document.documentElement.scrollWidth]}"""
with sync_playwright() as pw:
    br=pw.chromium.launch(executable_path="/tools/current/bin/chromium",args=["--no-sandbox"])
    sheets={k:cs_mod.render_html(cs_mod.build_cheatsheet(pinned(k),LEAGUES[k],"d")) for k in ("espn_davis_drive","espn_green_hope","sleeper_boyfun")}
    sheets["invented (s3_print board, 120)"]=cs_mod.render_html(cs_mod.build_cheatsheet(board("espn_davis_drive",120),LEAGUES["espn_davis_drive"],"d"))
    for k,h in sheets.items():
        res={}
        for w in (1280,1024,900,800,768,390):
            pg=br.new_page(viewport={"width":w,"height":900}); pg.emulate_media(media="screen"); pg.set_content(h); res[w]=pg.evaluate(JS); pg.close()
        print(k,"| width: [cells past their column, worst px, page scrollWidth]",res)
    br.close()
```

Output:

```
espn_davis_drive | width: [cells past their column, worst px, page scrollWidth] {1280: [0, 0, 1280], 1024: [0, 0, 1024], 900: [0, 0, 900], 800: [7, 13, 800], 768: [21, 29, 770], 390: [624, 218, 581]}
espn_green_hope | width: [cells past their column, worst px, page scrollWidth] {1280: [0, 0, 1280], 1024: [0, 0, 1024], 900: [0, 0, 900], 800: [11, 24, 800], 768: [34, 40, 768], 390: [660, 229, 574]}
sleeper_boyfun | width: [cells past their column, worst px, page scrollWidth] {1280: [0, 0, 1280], 1024: [0, 0, 1024], 900: [0, 0, 900], 800: [8, 18, 800], 768: [27, 34, 768], 390: [935, 223, 510]}
invented (s3_print board, 120) | width: [cells past their column, worst px, page scrollWidth] {1280: [0, 0, 1280], 1024: [30, 92, 1098], 900: [30, 154, 1036], 800: [150, 204, 986], 768: [270, 220, 970], 390: [470, 409, 781]}
```

---

## 5. The accent fold deletes letters with a stroke or ligature: cosmetic

- **File and line:** `src/audible/draft/rookies.py:37-40` (`unicodedata.normalize("NFKD", ...)` then `re.sub(r"[^a-z\s]", "", ...)`; NFKD has no decomposition for `ø Ø ł Ł đ æ ß ı`, so they reach the regex and are deleted). The same holds for `server/mcp.py:96-99` (`_fold`) and `news/entities.py:73-76` (`normalize`), which were not changed by the fixes.
- **Input:** `normalize_name("Bjørn Ødegård")` against `normalize_name("Bjorn Odegard")`, `"Łukasz Wąs"` against `"Lukasz Was"`; the ESPN pick bridge with `Bjørn Ødegård` on one side and `Bjorn Odegard` on the other; the rookie pick lookup with the draft class spelling `Bjørn Ødegård` and the board `Bjorn Odegard`; the MCP lookup typed `bjorn odegard`.
- **What happens:** `'bjrn degard'` against `'bjorn odegard'`, `'ukasz was'` against `'lukasz was'`; the ESPN bridge returns `{}` (the pick is not removed from the board), the rookie gets no `R` flag, the MCP lookup finds nobody. Of 20,000 random strings in situation 2, the only non-ASCII letters the repaired fold still deletes are `Ø ß æ ø đ ı Ł ł` (and the curly apostrophe, which is deleted on purpose like `'`).
- **What should happen, and the source:** `normalize_name` docstring (new in `e8430c7`): "An accented letter is folded to its plain one (`José` -> `jose`), not deleted, so one man spelled with and without the accent in two sources gets one key"; `_fold`: "accents gone"; `normalize`: "de-accented". A stroke is a diacritic in the same sense, and the result is the very case the repair names: one man, two keys.
- **Who notices, and when:** rarely; a player whose name carries one of these letters in one source and the plain letter in the other. On an ESPN draft night his pick stays on the board (the bridge's "visible, annoying, survivable" miss), and `player_lookup` does not find him by the plain spelling.
- **Smallest fix:** after NFKD, map the few letters NFKD leaves alone (`ø→o, ł→l, đ→d, æ→ae, œ→oe, ß→ss, ı→i`, capitals likewise) before the regex, in one shared helper used by all three folds.

Reproduction: `/tmp/r21086/s6.py`, parts A to D (situation 6, below), and `s2_cmp.py` part A (situation 2). Output lines:

```
   'Bjørn Ødegård'          'Bjorn Odegard'          -> 'bjrn degard'          'bjorn odegard'        False
   'Łukasz Wąs'             'Lukasz Was'             -> 'ukasz was'            'lukasz was'           False
B. rookie pick flags: [('Jose Nunez', ['R1.009']), ('Bjorn Odegard', []), ('Kai Doe', [])] | by_name keys [('bjrn degard', 'WR'), ('jose nunez', 'WR')]
   stroke letter                  {}
   'bjorn odegard'          -> []
   letters the fold leaves to be deleted: ['Ø', 'ß', 'æ', 'ø', 'đ', 'ı', 'Ł', 'ł', '’']
```

---

## Situation 1: every reproduction of the two documents, run again on today's code

Each line was run on `/tmp/before` and on `/tmp/today` with the same script; the scripts are listed after the table. "As asked" = the document's smallest fix; "another way, as good" = a different fix with the same effect.

| Document, finding | Before (`834c654`) | Today (`780c0bc`) | Verdict |
|---|---|---|---|
| cheat-sheet 1, print overprints its column | worst overflow 96 / 102 / 101 px at 816 px, 121 / 128 / 126 px at 740 px, page scrolls | 0 px everywhere, page width = viewport (`s1_print.py`); and 0 in all 48 print cases of situation 3 | fixed, as asked (names and flags wrap in print) |
| cheat-sheet 2, page cut at 80/40 | 7 / 4 / 1 counted targets and 15 / 16 / 33 draft-range players absent | 0 and 0 on all three pinned boards (`s1_cs.py`) | fixed, as asked (draft and targets always printed; heading says "N of M shown"; skipped rows counted) |
| cheat-sheet 3, today's date over inputs of any age; empty K/DEF unsaid | header "Generated 2026-12-26." only | "Oldest input: 242.0 days old." on page and command; "No players on the board for: K, DEF" on both (`s1_cli.py`) | fixed, as asked, but see finding 1 (the age counts frames that are not inputs) |
| cheat-sheet 4, one raising source aborts the snapshot | `run()` raised `ConnectError`, second source called 0 times | both reported: `('sleeper_projections', 0, 'ConnectError: boom'), ('fantasypros_rankings', 1, None)` (`s1_snap.py a`) | fixed, as asked |
| cheat-sheet 5, in-place write; broken file kept as "exists"; `--force` destroys | full disk left 6000-byte files, next run `skipped`, the 12-20 file destroyed | full disk refused, nothing left under the name; next run writes; 12-20 file intact with 50 rows; truncated and zero-byte files are set aside and rewritten (`s1_snap.py`) | fixed, as asked (temporary file + replace; validity read), but see finding 2 (file mode) |
| cheat-sheet 6, cut-off cache JSON ends the command | `JSONDecodeError` traceback, no sheet | one warning naming the file, the file refetched, sheet written, exit 0 (`s1_cli.py` B, C) | fixed, as asked |
| cheat-sheet 7, "VORP (superflex)" on 1-QB sheets | "Ranked by VORP (superflex)" on all four | "Ranked by VORP" on all four (`s1_cs.py`) | fixed, as asked |
| cheat-sheet 8, missing modeled column is a silent zero | 22 flags flip from `opp+20..` to `opp-21..` | no view at all (0 views, 0 flags) and a warning naming `receptions_exp` (`s1_opp.py`) | fixed, as asked ("log loudly and return {}") |
| cheat-sheet 9, playoff rows in trajectory and shares | factor 0.811, a rested starter is a faller | 1.0 for both twins (`s1_opp.py`) | fixed, as asked |
| cheat-sheet 10, view of zero or less is "no view" | view 0.0 ranks 1, view -8.0 ranks 2, view 0.35 ranks 33 | 0.35 ranks 31, 0.0 ranks 32, -8.0 ranks 33 of 33 (`s1_opp.py`) | fixed, as asked (`has_view`) |
| cheat-sheet 11, scarcity metric breaks per-position order | 17 / 7 / 7 / 5 / 6 inversions, QB 18 tiers | 0 inversions everywhere, QB 10 tiers (`s1_cs.py`) | fixed, as asked (points order before tiering) |
| cheat-sheet 12, `carried` always 0, `modeled_xfp` holds both | `carried 0.0`, `modeled -8.0` for a view that is all carried | `modeled 0.0`, `carried -8.0`; their sum equals the old field on 1,519 differing entries of situation 2 | fixed, as asked |
| cheat-sheet 13, accented letters deleted | `'jos nez'` vs `'jose nunez'` | `'jose nunez'` both; `name_key` equal (`s1_opp.py`) | fixed, as asked; letters with a stroke still deleted (finding 5) |
| board-numbers F1, negative bench share | (already fixed before `834c654`) best TE starter keeps VORP 5.0, empty TE pool computes | same (`s1_bn.py`) | still fixed (largest remainder when the rounded share goes below zero) |
| board-numbers F2, `scoring_by_position` typo accepted | rejected by the schema | rejected (`s1_bn.py`) | still fixed |
| board-numbers F3, equal ADP ranked by row order | ranks equal in both row orders | equal (`s1_bn.py`) | still fixed (tie broken by player id) |

Scripts (all in `/tmp/r21086`, `ROOT` selects the tree): `s1_cs.py` (findings 2, 7, 11), `s1_opp.py` (8, 9, 10, 12, 13), `s1_snap.py` (4, 5, run as three processes `a`, `full` with `RLIMIT_FSIZE`, `after`), `s1_cli.py` (3, 6, the real `cli.main(["cheatsheet", ...])`), `s1_print.py` (1), `s1_bn.py` (board-numbers F1-F3). They are the earlier documents' own reproductions, adapted to read from `ROOT`.

`s1_cs.py`:

```python
from common import *
from htmlp import parse_html
import re
for key in ("espn_davis_drive","espn_green_hope","sleeper_boyfun"):
    cfg=LEAGUES[key]; board=pinned(key)
    cs=cs_mod.build_cheatsheet(board,cfg,"2026-12-26")
    p=parse_html(cs_mod.render_html(cs))
    printed=set()
    top=[r for r in p.tables[0]["rows"][1:] if "skip" not in r["cls"]]
    for e in cs.overall[:len(top)]: printed.add(e.player_id)
    for (pos,tps),tb in zip(cs.by_position.items(),p.tables[1:]):
        rows=[r for r in tb["rows"] if "tier" not in r["cls"] and "skip" not in r["cls"]]
        names=[r["cells"][0] for r in rows]
        it=iter(tps)
        for nm in names:
            for tp in it:
                if tp.entry.name==nm: printed.add(tp.entry.player_id); break
    cli_t=[e for e in cs.overall if e.adp_rank is not None and e.adp_rank<=200 and (e.value or 0)>=12]
    picks=cfg.num_teams*cfg.draft_rounds if cfg.draft_rounds else None
    in_draft=[e for e in cs.overall if picks and e.adp_rank is not None and e.adp_rank<=picks]
    print(f"F2 {key}: counted targets {len(cli_t)} absent {sum(e.player_id not in printed for e in cli_t)} | draft-range players {len(in_draft)} absent {sum(e.player_id not in printed for e in in_draft)}")
for key,cfg in LEAGUES.items():
    b=pinned(key) if key!="espn_danger_zone" else None
    if b is None:
        from madeup import board_for; b=board_for(cfg)
    sub=re.search(r"Ranked by ([^.]*)\.",cs_mod.render_html(cs_mod.build_cheatsheet(b,cfg,"d"))).group(1)
    print(f"F7 {key}: 'Ranked by {sub}'")
from madeup import board_for
cfg=LEAGUES["espn_davis_drive"].model_copy(update={"value_metric":"scarcity"})
cs=cs_mod.build_cheatsheet(board_for(cfg),cfg,"d")
for pos,tps in cs.by_position.items():
    pts=[tp.entry.points for tp in tps]
    print("F11",pos,"inversions",sum(1 for i in range(len(pts)-1) if pts[i]<pts[i+1]-1e-9),"tiers",max([tp.tier for tp in tps] or [0]))
```

```
=== before
F2 espn_davis_drive: counted targets 50 absent 7 | draft-range players 128 absent 15
F2 espn_green_hope: counted targets 60 absent 4 | draft-range players 128 absent 16
F2 sleeper_boyfun: counted targets 36 absent 1 | draft-range players 200 absent 33
F7 espn_danger_zone: 'Ranked by VORP (superflex)'
F7 espn_davis_drive: 'Ranked by VORP (superflex)'
F7 espn_green_hope: 'Ranked by VORP (superflex)'
F7 sleeper_boyfun: 'Ranked by VORP (superflex)'
F11 QB inversions 17 tiers 18
F11 RB inversions 7 tiers 20
F11 WR inversions 7 tiers 13
F11 TE inversions 5 tiers 24
F11 K inversions 6 tiers 7
F11 DEF inversions 0 tiers 1
=== today
F2 espn_davis_drive: counted targets 50 absent 0 | draft-range players 128 absent 0
F2 espn_green_hope: counted targets 60 absent 0 | draft-range players 128 absent 0
F2 sleeper_boyfun: counted targets 36 absent 0 | draft-range players 200 absent 0
F7 espn_danger_zone: 'Ranked by VORP'
F7 espn_davis_drive: 'Ranked by VORP'
F7 espn_green_hope: 'Ranked by VORP'
F7 sleeper_boyfun: 'Ranked by VORP'
F11 QB inversions 0 tiers 10
F11 RB inversions 0 tiers 1
F11 WR inversions 0 tiers 1
F11 TE inversions 0 tiers 1
F11 K inversions 0 tiers 4
F11 DEF inversions 0 tiers 1
```

`s1_opp.py`:

```python
from fakes import *
import polars as pl, random, logging, sys
logging.basicConfig(level=logging.WARNING,stream=sys.stdout,format="   [log] %(message)s")
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.signals import trajectory_factors, team_vacated_shares
from audible.draft.coverage import MODELED_COMPONENTS
from audible.draft.rookies import normalize_name, name_key
cfg=LEAGUES["sleeper_boyfun"]
# F8
rnd=random.Random(1)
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
    flags=sorted({x for e in b.entries for x in e.flags if x.startswith("opp")})
    print("F8 dropped",drop,"| views",len(opp),"| flagged",sum(1 for e in b.entries if any(x.startswith('opp') for x in e.flags)),"sample",flags[:3])
# F9
rows=[]
def add(p,team,weeks,t,st="REG"):
    for w in weeks: rows.append({"player_id":p,"team":team,"week":w,"season_type":st,"targets":t,"carries":0})
add("00-wr","AAA",range(1,18),8); add("00-wr","AAA",range(19,22),4,"POST"); add("00-wr2","BBB",range(1,18),8)
fr=pl.DataFrame(rows); install({"load_player_stats":lambda s,summary_level: fr})
t=trajectory_factors(2025)
print("F9",{k:(round(v.factor,3),round(v.recent_mean,2),round(v.season_mean,2)) for k,v in sorted(t.items())})
# F10 / F12
cols=list(MODELED_COMPONENTS)
def row(g,w,v):
    r={"player_id":g,"season":2025,"week":w}; r.update({c:v for c in cols}); return r
rows=[]; lines=[]; gs={}
rnd=random.Random(3)
for i in range(30):
    g=f"00-F{i:04d}"; gs[f"f{i}"]=g
    for w in range(1,18): rows.append(row(g,w,0.0)|{"receptions_exp":rnd.uniform(2,6),"rec_yards_gained_exp":rnd.uniform(30,90),"rec_touchdown_exp":rnd.uniform(.1,.5)})
    lines.append(RawPlayerLine(f"f{i}",f"Filler {i}","WR",frozenset({"WR"}),"AAA",{"rec":50+i,"rec_yd":600+10*i,"rec_td":4,cfg.adp_market:float(i+1)},years_exp=4))
for pid,fl in (("zeroA",0.0),("zeroB",8.0),("zeroC",0.0)):
    g="00-"+pid; gs[pid]=g
    for w in range(1,6): rows.append(row(g,w,0.001 if pid=="zeroC" else 0.0))
    lines.append(RawPlayerLine(pid,f"Injured {pid}","WR",frozenset({"WR"}),"AAA",{"rec":90,"rec_yd":1100,"rec_td":7,"fum_lost":fl,cfg.adp_market:float({"zeroA":40,"zeroB":41,"zeroC":42}[pid])},years_exp=4))
install({"load_ff_opportunity":lambda seasons,stat_type: pl.DataFrame(rows)})
b=build_board_from_lines(cfg,lines,gsis_by_id=gs,opp=season_opportunity([2025]))
for e in b.entries:
    if e.player_id.startswith("zero"):
        print("F10/F12",e.player_id,"view",round(e.modeled_xfp+e.carried,2),"modeled",round(e.modeled_xfp,2),"carried",round(e.carried,2),"opp_rank",e.opp_rank,"of",len(b.entries),"deviation",e.deviation)
print("F13",repr(normalize_name("José Núñez Jr.")),repr(normalize_name("Jose Nunez")),name_key("José Núñez","WR")==name_key("Jose Nunez","WR"),repr(normalize_name("De'Von O'Brien-Smith III")))
```

```
=== before
F8 dropped None | views 40 | flagged 22 sample ['opp+20', 'opp+21', 'opp+22']
F8 dropped receptions_exp | views 40 | flagged 22 sample ['opp-21', 'opp-22', 'opp-23']
F9 {'00-wr': (0.811, 6.0, 7.4), '00-wr2': (1.0, 8.0, 8.0)}
F10/F12 zeroA view 0.0 modeled 0.0 carried 0.0 opp_rank 1 of 33 deviation False
F10/F12 zeroC view 0.35 modeled 0.35 carried 0.0 opp_rank 33 of 33 deviation True
F10/F12 zeroB view -8.0 modeled -8.0 carried 0.0 opp_rank 2 of 33 deviation False
F13 'jos nez' 'jose nunez' False 'devon obriensmith'
=== today
F8 dropped None | views 40 | flagged 22 sample ['opp+20', 'opp+21', 'opp+22']
   [log] ff_opportunity frame has no receptions_exp column(s): no opportunity view is built (a missing component would be scored as zero for every player)
F8 dropped receptions_exp | views 0 | flagged 0 sample []
F9 {'00-wr': (1.0, 8.0, 8.0), '00-wr2': (1.0, 8.0, 8.0)}
F10/F12 zeroA view 0.0 modeled 0.0 carried 0.0 opp_rank 32 of 33 deviation True
F10/F12 zeroC view 0.35 modeled 0.35 carried 0.0 opp_rank 31 of 33 deviation True
F10/F12 zeroB view -8.0 modeled 0.0 carried -8.0 opp_rank 33 of 33 deviation True
F13 'jose nunez' 'jose nunez' True 'devon obriensmith'
```

`s1_snap.py` (three processes per tree: `a`, then `full` under `RLIMIT_FSIZE` = 6000 bytes, then `after`):

```python
from common import *
import tempfile, httpx, resource, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
import polars as pl
from audible.snapshot import capture, run, SourceNotCaptured
class Src:
    def __init__(s,name,rows=None,exc=None): s.name=name; s._r=rows; s._e=exc; s.calls=0
    def rows(s):
        s.calls+=1
        if s._e: raise s._e
        return [dict(r) for r in s._r]
phase=sys.argv[1]; d=Path("/tmp/r21086/scratch/snap_"+os.path.basename(ROOT))
if phase=="a":
    import shutil; shutil.rmtree(d,ignore_errors=True); d.mkdir(parents=True)
    s1=Src("sleeper_projections",exc=httpx.ConnectError("boom")); s2=Src("fantasypros_rankings",[{"player_id":"1","rank":1}])
    try: res=run([s1,s2],date="2026-12-27",out_dir=d); print("F4 results",[(r.source,r.rows,r.refused) for r in res])
    except Exception as e: print("F4 run() raised",type(e).__name__,"second called",s2.calls)
    (d/"rank").mkdir(); (d/"rank"/"2026-12-29.parquet").write_bytes(b"PAR1\x00garbage")
    r=capture(Src("rank",[{"player_id":"1","rank":1}]),date="2026-12-29",out_dir=d)
    print("F5/3 truncated today: skipped",r.skipped,"rows",r.rows,"files",sorted(p.name for p in (d/"rank").iterdir()))
    (d/"rank"/"2026-12-30.parquet").write_bytes(b"")
    r=capture(Src("rank",[{"player_id":"1","rank":1}]),date="2026-12-30",out_dir=d)
    print("F5/3 zero-byte today: skipped",r.skipped,"rows",r.rows)
    g=capture(Src("fp",[{"player_id":str(i),"rank":i,"pad":"x"*200} for i in range(50)]),date="2026-12-20",out_dir=d); print("good",g.rows)
elif phase=="full":
    resource.setrlimit(resource.RLIMIT_FSIZE,(6000,resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
    big=[{"player_id":str(i),"rank":i,"pad":"x"*200} for i in range(5000)]
    try: r=capture(Src("fp",big),date="2026-12-27",out_dir=d); print("F5 full new day: refused",r.refused)
    except Exception as e: print("F5 full new day raised",type(e).__name__)
    try: r=capture(Src("fp",big),date="2026-12-20",out_dir=d,force=True); print("F5 full --force: refused",r.refused)
    except Exception as e: print("F5 full --force raised",type(e).__name__)
elif phase=="after":
    r=capture(Src("fp",[{"player_id":"1","rank":1}]),date="2026-12-27",out_dir=d)
    print("F5 next run: skipped",r.skipped,"rows",r.rows)
    for day in ("2026-12-27","2026-12-20"):
        p=d/"fp"/f"{day}.parquet"
        try: print("  ",day,"rows readable",pl.read_parquet(p).height)
        except Exception as e: print("  ",day,"unreadable",type(e).__name__)
    print("   dir:",sorted(p.name for p in (d/"fp").iterdir()))
```

```
=== before
F4 run() raised ConnectError second called 0
F5/3 truncated today: skipped True rows 0 files ['2026-12-29.parquet']
F5/3 zero-byte today: skipped True rows 0
good 50
F5 full new day raised ComputeError
F5 full --force raised ComputeError
F5 next run: skipped True rows 0
   2026-12-27 unreadable ComputeError
   2026-12-20 unreadable ComputeError
   dir: ['2026-12-20.parquet', '2026-12-27.parquet']
=== today
F4 results [('sleeper_projections', 0, 'ConnectError: boom'), ('fantasypros_rankings', 1, None)]
F5/3 truncated today: skipped False rows 1 files ['2026-12-29.parquet', '2026-12-29.parquet.broken']
F5/3 zero-byte today: skipped False rows 1
good 50
F5 full new day: refused ComputeError: parquet: File out of specification: underlying IO error: File too large (os error 27)
F5 full --force: refused ComputeError: parquet: File out of specification: underlying IO error: File too large (os error 27)
F5 next run: skipped False rows 1
   2026-12-27 rows readable 1
   2026-12-20 rows readable 50
   dir: ['2026-12-20.parquet', '2026-12-27.parquet']
```

`s1_cli.py` is listed in the appendix (it is also the base of finding 1). Its output (log lines about the empty K/DEF answers removed; the before tree's first run is identical to its second):

```
=== before
F3-2 network down, inputs 242 days old -> exit 0
   Building cheat sheet for [espn_davis_drive] <league name> (value=vorp)...
     145 players; tiers/pos: QB=1, RB=1, WR=1, TE=1, K=0, DEF=0
     71 targets within ADP top-200 (of 145 drafted-range players)
     CSV  -> /tmp/before/cheatsheets/espn_davis_drive_2026-12-26.csv
     HTML -> /tmp/before/cheatsheets/espn_davis_drive_2026-12-26.html
   sheet header: Ranked by VORP (superflex). Generated 2026-12-26. Consensus projection of record; opportunity/tilt flags are advisory. Target = value &gt;&gt; ADP, reach = value &lt;&lt; ADP.
   empty-position line: []
F6-B truncated catalog, network up -> exit raised JSONDecodeError: Unterminated string starting at: line 1 column 4996 (char 4995)
F6-C truncated WR projections, network up -> exit raised JSONDecodeError: Unterminated string starting at: line 1 column 4996 (char 4995)
=== today
F3-2 network down, inputs 242 days old -> exit 0
   Building cheat sheet for [espn_davis_drive] <league name> (value=vorp)...
     145 players; tiers/pos: QB=1, RB=1, WR=1, TE=1, K=0, DEF=0
     71 targets within ADP top-200 (of 145 drafted-range players)
     oldest input: 242.0 days old
     No players on the board for: K, DEF
     CSV  -> /tmp/today/cheatsheets/espn_davis_drive_2026-12-26.csv
     HTML -> /tmp/today/cheatsheets/espn_davis_drive_2026-12-26.html
   sheet header: Ranked by VORP. Generated 2026-12-26. Oldest input: 242.0 days old. 71 targets within ADP top-200 (of 145 drafted-range players). Consensus projection of record; opportunity/tilt flags are advisory. T
   empty-position line: ['No players on the board for: K, DEF']
   [log] unreadable cached JSON /tmp/r21086/scratch/cache_today/sleeper_players_nfl.json (Unterminated string starting at: line 1 column 4996 (char 4995)); treating it as absent
F6-B truncated catalog, network up -> exit 0
   [log] unreadable cached JSON /tmp/r21086/scratch/cache_today/sleeper_projections_2026_WR.json (Expecting ':' delimiter: line 1 column 301 (char 300)); treating it as absent
F6-C truncated WR projections, network up -> exit 0
```

`s1_print.py`:

```python
from common import *
from playwright.sync_api import sync_playwright
JS="""()=>{let m=0;document.querySelectorAll('.pos').forEach(p=>{const r=p.getBoundingClientRect();p.querySelectorAll('td').forEach(td=>{const g=document.createRange();g.selectNodeContents(td);for(const q of g.getClientRects()) if(q.width>0) m=Math.max(m,q.right-r.right)})});return [Math.round(m),document.documentElement.scrollWidth]}"""
with sync_playwright() as pw:
    br=pw.chromium.launch(executable_path="/tools/current/bin/chromium",args=["--no-sandbox"])
    for key in ("espn_davis_drive","espn_green_hope","sleeper_boyfun"):
        h=cs_mod.render_html(cs_mod.build_cheatsheet(pinned(key),LEAGUES[key],"2026-12-26"))
        out=[]
        for w in (816,740):
            pg=br.new_page(viewport={"width":w,"height":1000}); pg.emulate_media(media="print"); pg.set_content(h); out.append((w,pg.evaluate(JS))); pg.close()
        print(key,"(width, [worst px past its column, page scrollWidth]):",out)
    br.close()
```

```
=== before
espn_davis_drive (width, [worst px past its column, page scrollWidth]): [(816, [96, 816]), (740, [121, 760])]
espn_green_hope (width, [worst px past its column, page scrollWidth]): [(816, [102, 816]), (740, [128, 760])]
sleeper_boyfun (width, [worst px past its column, page scrollWidth]): [(816, [101, 824]), (740, [126, 774])]
=== today
espn_davis_drive (width, [worst px past its column, page scrollWidth]): [(816, [0, 816]), (740, [0, 740])]
espn_green_hope (width, [worst px past its column, page scrollWidth]): [(816, [0, 816]), (740, [0, 740])]
sleeper_boyfun (width, [worst px past its column, page scrollWidth]): [(816, [0, 816]), (740, [0, 740])]
```

`s1_bn.py` (board-numbers F1-F3, from that review's `s2j_f2.py`, `s1d_typo.py`, `s7b_order.py`):

```python
from common import *
from audible.config.schema import LeagueConfig
from audible.models.player import PlayerProjection, RawPlayerLine
from audible.value import assign_starters, rostered_counts, compute_vorp
from audible.draft.board import build_board_from_lines
def pp(pid,pos,pts): return PlayerProjection(player_id=pid,name=pid,primary_position=pos,eligible_positions=frozenset([pos]),team="XX",points=float(pts))
def mini(**kw):
    base=dict(key="mini",name="mini",platform="sleeper",league_id="0",season=2026,num_teams=2,
        starting_slots=("QB","RB","RB","WR","FLEX","SUPER_FLEX","K","DEF","IDP_FLEX"),
        slot_eligibility={"QB":("QB",),"RB":("RB",),"WR":("WR",),"FLEX":("RB","WR","TE"),"SUPER_FLEX":("QB","RB","WR","TE"),"K":("K",),"DEF":("DEF",),"IDP_FLEX":("DL","LB","DB")},scoring={"rec":1.0})
    base.update(kw); return LeagueConfig(**base)
el={"QB":("QB",),"RB":("RB",),"WR":("WR",),"TE":("TE",),"FLEX":("RB","WR","TE"),"SUPER_FLEX":("QB","RB","WR","TE")}
def pool(n=12): return [pp(f"{pos}{i:02d}",pos,100-i*5-d) for d,pos in enumerate(("QB","RB","WR","TE")) for i in range(n)]
cfg=mini(num_teams=1,starting_slots=("QB","RB","WR","TE","SUPER_FLEX","FLEX","FLEX"),slot_eligibility=el,replacement_bench_slots=2)
ps=pool(); st=assign_starters(ps,cfg); print("BN-F1 A rostered:",dict(sorted(rostered_counts(ps,cfg,st).items())))
ent,lv=compute_vorp(ps,cfg); te=[e for e in ent if e.projection.primary_position=="TE"]
print("   best TE vorp",te[0].vorp,"is_starter",te[0].is_starter,"TE baseline",lv["TE"].points)
try: compute_vorp([p for p in pool() if p.primary_position!="TE"],cfg); print("   no TE pool: computed")
except Exception as e: print("   no TE pool:",type(e).__name__,e)
c=LEAGUES["espn_davis_drive"].model_dump(); c["scoring_by_position"]={"Rb":{"rec":0.0}}
try: LeagueConfig(**c); print("BN-F2 'Rb' loads")
except Exception as e: print("BN-F2 'Rb' rejected")
cfg=LEAGUES["espn_davis_drive"]
def L(pid,rec_yd,adp): return RawPlayerLine(player_id=pid,name=pid,primary_position="WR",eligible_positions=frozenset({"WR"}),team="XX",stats={"rec_yd":rec_yd,"rec":50.0,cfg.adp_market:adp},years_exp=3)
lines=[L("w_a",1200.0,30.0),L("w_b",1100.0,30.0),L("w_c",1000.0,12.0),L("w_d",900.0,45.0)]
for order in (lines,lines[::-1]):
    b=build_board_from_lines(cfg,list(order)); print("BN-F3",[(e.player_id,e.adp_rank,e.value) for e in sorted(b.entries,key=lambda e:e.player_id)])
```

```
=== before   (identical on today)
BN-F1 A rostered: {'QB': 3, 'RB': 3, 'TE': 1, 'WR': 2}
   best TE vorp 5.0 is_starter True TE baseline 92.0
   no TE pool: computed
BN-F2 'Rb' rejected
BN-F3 [('w_a', 2, 1), ('w_b', 3, 1), ('w_c', 1, -2), ('w_d', 4, 0)]
BN-F3 [('w_a', 2, 1), ('w_b', 3, 1), ('w_c', 1, -2), ('w_d', 4, 0)]
```

---

## Situation 2: what each fix changed beside its finding (before vs today on invented inputs)

`s2_dump.py` and `s2_dump2.py` run the same seeded invented inputs through each tree and write JSON; `s2_cmp.py`, `s2_cmp2.py`, `s2_cmp3.py` compare and attribute each difference. Inputs: 20,000 random names (ASCII, accented and stroke letters, curly and straight apostrophes, hyphens, suffixes, fullwidth letters, ligatures, combining marks, non-breaking spaces); 48 boards and sheets (4 league files x vorp/scarcity x 6 seeds, 0-60 players per position, 10% empty stat lines, 15% no ADP, DL/LB hybrids, years_exp 0); 40 random opportunity/player-stats/roster frames (dropped modeled columns, nulls, padded ids, POST weeks 18-21, a `season_type` column present or not, lower-case and null `season_type`, missing roster rows); 60 boards built with all overlays; eight odd JSON cache files. Every difference falls into a kind a fix explains; **0 unexplained**:

| Kind of difference | Count | Explained by |
|---|---|---|
| `normalize_name` output | 12,766 of 20,000 strings | F13: each differs only where the old rule applied to the NFKD-stripped string gives today's key (0 exceptions) |
| per-position order and CSV `pos_tier` | 137 position lists, 4,586 CSV rows, all under `value_metric = "scarcity"`; 0 under vorp | `3a679dc` (finding 11): points order before tiering |
| sheet HTML, command output | every sheet | `3a679dc` (findings 1, 2, 3, 7): print CSS, extra rows and skip rows, header age, targets line, empty-position line; the CSV is unchanged except `pos_tier` above |
| `season_opportunity` | 18 of 40 seeds, exactly the 18 with a dropped modeled column | F8 |
| trajectory and vacated shares | 30 of 40 seeds, exactly the 30 with a `season_type` column (they all carry POST rows) | F9 |
| `opp_rank`, `deviation`, `flags`, view | in boards with a dropped column (F8), with POST rows (F9), or with a view of zero or less (F10: 271 ranks, 27 deviations) | F8, F9, F10 |
| `DraftEntry.carried` / `.modeled_xfp` split | 1,519 entries; their sum equals the old `modeled_xfp` to 1e-6 everywhere | F12 |
| `JsonCache` on a cut, empty, BOM-prefixed, Latin-1 file or a directory | raised before; `None` + one warning today; valid files identical | `d572c0e` (finding 6) |
| snapshot: raising source, empty answer, 0-row or unreadable existing file, failed write | raised / wrote a 0-row file / skipped before; refused / refused / set aside and rewritten today | `cfb569d` (findings 4, 5); the 0-row rule is the module docstring's "came back empty is not archived" |
| **snapshot file mode 0600** | every capture | **no fix: finding 2** |

`s2_dump.py`:

```python
from fakes import *
import json, random, sys, logging, math
logging.disable(logging.CRITICAL)
import polars as pl
from audible.draft.rookies import normalize_name
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.signals import trajectory_factors, team_vacated_shares, current_team_by_gsis
from audible.draft.coverage import MODELED_COMPONENTS
from audible.models.player import RawPlayerLine
from audible.adapters.cache import JsonCache
out={}
rnd=random.Random(2112)
alpha=list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")+list("éÉèüÜñÑçøØßæłŁđıİőŌãåÅ")+list("'’-. ,")+["Jr.","Sr","III","IV","V","ﬁ","Ａ","Ⅲ","²","́"," ","\t"]
names=[]
for i in range(20000):
    names.append("".join(rnd.choice(alpha) for _ in range(rnd.randint(0,14))))
out["names"]=[normalize_name(n) for n in names]
def rand_lines(cfg,seed):
    r=random.Random(seed); L=[]; idx=0
    for pos in sorted(cfg.positions):
        for j in range(r.randint(0,60)):
            idx+=1
            st={"rec":r.uniform(0,100),"rec_yd":r.uniform(0,1400),"rec_td":r.uniform(0,10),"rush_yd":r.uniform(0,1300),"rush_td":r.uniform(0,12),
                "pass_yd":r.uniform(0,4800) if pos=="QB" else 0,"pass_td":r.uniform(0,35) if pos=="QB" else 0,"fgm_30_39":r.uniform(0,10),"xpm":r.uniform(0,40),
                "sack":r.uniform(0,50),"int":r.uniform(0,15),"idp_tkl_solo":r.uniform(0,90),"idp_sack":r.uniform(0,10),"fum_lost":r.uniform(0,3)}
            if r.random()<0.1: st={}
            if r.random()<0.85: st[cfg.adp_market]=float(r.choice([r.uniform(1,300),round(r.uniform(1,300))]))
            elig={pos}
            if pos=="DL" and r.random()<0.3: elig={"DL","LB"}
            L.append(RawPlayerLine(f"p{pos}{idx:04d}",f"Nm {pos}{idx}",pos,frozenset(elig),r.choice(["AAA","BBB",None]),st,years_exp=r.choice([0,1,3,8])))
    return L
from audible.draft import cheatsheet as cs
sheets={}
for key,cfg0 in LEAGUES.items():
    for metric in ("vorp","scarcity"):
        cfg=cfg0.model_copy(update={"value_metric":metric})
        for seed in range(6):
            b=build_board_from_lines(cfg,rand_lines(cfg,seed*7+len(key)))
            s=cs.build_cheatsheet(b,cfg,"2026-12-26")
            k=f"{key}/{metric}/{seed}"
            sheets[k]={"csv":cs.render_csv(s),
                "overall":[e.player_id for e in s.overall],
                "bypos":{p:[(tp.entry.player_id,tp.tier) for tp in tps] for p,tps in s.by_position.items()},
                "board":[(e.player_id,e.vorp_rank,e.consensus_rank,e.opp_rank,e.deviation,e.scarcity_rank,e.adp_rank,e.value,list(e.flags),round(e.points,6),round(e.modeled_xfp+e.carried,6),round(e.carried,6)) for e in b.entries]}
out["sheets"]=sheets
opp_res={}
for seed in range(40):
    r=random.Random(1000+seed)
    drop=[c for c in MODELED_COMPONENTS if r.random()<0.05]
    rows=[]; ps=[]; ros=[]
    for i in range(30):
        g=f"00-{seed:03d}{i:04d}"; team=r.choice(["AAA","BBB","CCC"])
        for w in range(1,r.randint(1,22)):
            st=("REG" if w<=17 else "POST")
            row={"player_id":(" " if r.random()<0.05 else "")+g,"season":2025,"week":w}
            for c in MODELED_COMPONENTS:
                if c in drop: continue
                row[c]=None if r.random()<0.03 else r.uniform(-0.5,5)
            if r.random()<0.5 or w<=17: rows.append(row)
            prow={"player_id":g,"team":team if w<9 or i%7 else "BBB","week":w,"targets":r.randint(0,12),"carries":r.randint(0,20)}
            if seed%4!=0: prow["season_type"]=st if seed%9 else r.choice(["REG","POST","reg",None])
            ps.append(prow)
        if r.random()<0.9: ros.append({"gsis_id":g,"team":r.choice(["AAA","BBB","CCC"])})
    install({"load_ff_opportunity":lambda seasons,stat_type,rows=rows: pl.DataFrame(rows,infer_schema_length=None),
             "load_player_stats":lambda s,summary_level,ps=ps: pl.DataFrame(ps,infer_schema_length=None),
             "load_rosters":lambda s,ros=ros: pl.DataFrame(ros,schema={"gsis_id":pl.String,"team":pl.String})})
    o=season_opportunity([2025]); t=trajectory_factors(2025); v=team_vacated_shares(2025,2026)
    opp_res[seed]={"opp":{k:[x.games,{c:round(y,6) for c,y in sorted(x.components.items())}] for k,x in sorted(o.items())},
                   "traj":{k:[round(x.factor,6),round(x.recent_mean,6),round(x.season_mean,6)] for k,x in sorted(t.items())},
                   "vac":{k:[round(x.target,6),round(x.carry,6)] for k,x in sorted(v.items())}}
out["opp"]=opp_res
import tempfile, os
d=Path(tempfile.mkdtemp(dir="/tmp/r21086/scratch")); jc=JsonCache(d)
cases={"ok":b'{"a":1}',"cut":b'{"a":',"empty":b"","latin1":'{"a":"\xe9"}'.encode("latin-1"),"bom":b'\xef\xbb\xbf{"a":1}',"nan":b'{"a":NaN}',"list":b"[1,2]","dir":None}
jres={}
for k,v in cases.items():
    p=d/f"{k}.json"
    if v is None: p.mkdir()
    else: p.write_bytes(v)
    try: jres[k]=["ok",repr(jc.get_stale(k)),repr(jc.get(k,1e9))]
    except Exception as e: jres[k]=["raised",type(e).__name__]
out["json"]=jres
json.dump(out,open(sys.argv[1],"w"),sort_keys=True,default=str)
print("dumped",sys.argv[1])
```

`s2_cmp.py`:

```python
import json, unicodedata, re, csv, io
from collections import Counter
B=json.load(open("scratch/s2_before.json")); T=json.load(open("scratch/s2_today.json"))
import random
rnd=random.Random(2112)
alpha=list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")+list("éÉèüÜñÑçøØßæłŁđıİőŌãåÅ")+list("'’-. ,")+["Jr.","Sr","III","IV","V","ﬁ","Ａ","Ⅲ","²","́"," ","\t"]
names=["".join(rnd.choice(alpha) for _ in range(rnd.randint(0,14))) for i in range(20000)]
SUF={"jr","sr","ii","iii","iv","v"}
def old(n):
    if not n: return ""
    return " ".join(p for p in re.sub(r"[^a-z\s]","",n.lower()).split() if p not in SUF)
def folded_old(n):
    if not n: return ""
    return old("".join(c for c in unicodedata.normalize("NFKD",n) if not unicodedata.combining(c)))
nd=Counter(); unexpl=[]
for n,b,t in zip(names,B["names"],T["names"]):
    assert b==old(n)
    if b!=t:
        nd["diff"]+=1
        if t!=folded_old(n): unexpl.append(n)
print("A names: differ",nd["diff"],"of",len(names),"| not explained by fold-then-old-rule:",len(unexpl))
left=Counter(ch for n in names for ch in n if not ch.isascii() and not unicodedata.combining(ch) and not unicodedata.decomposition(ch))
print("   letters the fold leaves to be deleted:",sorted(left))
kinds=Counter(); ex={}
for k in B["sheets"]:
    b=B["sheets"][k]; t=T["sheets"][k]
    if b["overall"]!=t["overall"]: kinds["overall order"]+=1
    bb={r[0]:r for r in b["board"]}; tb={r[0]:r for r in t["board"]}
    for pid in bb:
        x,y=bb[pid],tb[pid]
        for i,name in enumerate(["id","vorp_rank","consensus_rank","opp_rank","deviation","scarcity_rank","adp_rank","value","flags","points","view","carried"]):
            if x[i]!=y[i]: kinds[f"board.{name}"]+=1
    rb=list(csv.reader(io.StringIO(b["csv"]))); rt=list(csv.reader(io.StringIO(t["csv"])))
    for x,y in zip(rb,rt):
        if x[:2]+x[3:]!=y[:2]+y[3:]: kinds["csv non-tier column"]+=1
        elif x[2]!=y[2]:
            kinds["csv pos_tier"+("(scarcity)" if "/scarcity/" in k else "(vorp)")]+=1; ex.setdefault("tier",(k,x[:4],y[:4]))
    for p in b["bypos"]:
        if [i for i,_ in b["bypos"][p]]!=[i for i,_ in t["bypos"][p]]:
            kinds["bypos order"+("(scarcity)" if "/scarcity/" in k else "(vorp)")]+=1; ex.setdefault("order"+k.split('/')[1],(k,p))
print("B sheets:",dict(kinds)); print("   examples:",ex)
ck=Counter()
for s in B["opp"]:
    b=B["opp"][s]; t=T["opp"][s]
    for part in ("opp","traj","vac"):
        if b[part]!=t[part]: ck[part]+=1
print("C opp/signals seeds differing:",dict(ck))
print("D json before:",B["json"]); print("  json today:",T["json"])
```

```
A names: differ 12766 of 20000 | not explained by fold-then-old-rule: 0
   letters the fold leaves to be deleted: ['Ø', 'ß', 'æ', 'ø', 'đ', 'ı', 'Ł', 'ł', '’']
B sheets: {'csv pos_tier(scarcity)': 4586, 'bypos order(scarcity)': 137}
   examples: {'tier': ('espn_danger_zone/scarcity/0', ['1', 'QB', '1', 'Nm QB75'], ['1', 'QB', '3', 'Nm QB75']), 'orderscarcity': ('espn_danger_zone/scarcity/0', 'DEF')}
C opp/signals seeds differing: {'traj': 30, 'vac': 30, 'opp': 18}
D json before: {'bom': ['raised', 'JSONDecodeError'], 'cut': ['raised', 'JSONDecodeError'], 'dir': ['raised', 'IsADirectoryError'], 'empty': ['raised', 'JSONDecodeError'], 'latin1': ['raised', 'UnicodeDecodeError'], 'list': ['ok', '[1, 2]', '[1, 2]'], 'nan': ['ok', "{'a': nan}", "{'a': nan}"], 'ok': ['ok', "{'a': 1}", "{'a': 1}"]}
  json today: {'bom': ['ok', 'None', 'None'], 'cut': ['ok', 'None', 'None'], 'dir': ['ok', 'None', 'None'], 'empty': ['ok', 'None', 'None'], 'latin1': ['ok', 'None', 'None'], 'list': ['ok', '[1, 2]', '[1, 2]'], 'nan': ['ok', "{'a': nan}", "{'a': nan}"], 'ok': ['ok', "{'a': 1}", "{'a': 1}"]}
```

`s2_cmp3.py` (which seeds differ, against the facts the seeds were built with):

```python
import json, random
from collections import Counter
B=json.load(open("scratch/s2_before.json"))["opp"]; T=json.load(open("scratch/s2_today.json"))["opp"]
MC=["receptions_exp","rec_yards_gained_exp","rec_touchdown_exp","rec_two_point_conv_exp","rush_yards_gained_exp","rush_touchdown_exp","rush_two_point_conv_exp","pass_yards_gained_exp","pass_touchdown_exp","pass_interception_exp","pass_two_point_conv_exp"]
c=Counter()
for s in B:
    seed=int(s); r=random.Random(1000+seed); drop=[x for x in MC if r.random()<0.05]
    has_st=seed%4!=0
    od=B[s]["opp"]!=T[s]["opp"]; sd=(B[s]["traj"]!=T[s]["traj"]) or (B[s]["vac"]!=T[s]["vac"])
    c[("opp differs" if od else "opp same", "a column dropped" if drop else "all columns")]+=1
    c[("traj/vac differ" if sd else "traj/vac same", "season_type column" if has_st else "no season_type")]+=1
for k,v in sorted(c.items()): print(k,v)
```

```
('opp differs', 'a column dropped') 18
('opp same', 'all columns') 22
('traj/vac differ', 'season_type column') 30
('traj/vac same', 'no season_type') 10
```

`s2_dump2.py` (60 boards with every overlay) and `s2_cmp2.py`:

```python
# s2_dump2.py
from fakes import *
import json, random, sys, logging
logging.disable(logging.CRITICAL)
import polars as pl
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.signals import trajectory_factors, team_vacated_shares, current_team_by_gsis
from audible.draft.coverage import MODELED_COMPONENTS
from audible.models.player import RawPlayerLine
res={}
for seed in range(60):
    r=random.Random(5000+seed)
    drop=[c for c in MODELED_COMPONENTS if r.random()<0.03]
    has_st=seed%3!=0
    cfg=list(LEAGUES.values())[seed%4]
    rows=[];ps=[];ros=[];lines=[];gs={}
    for i in range(60):
        pos=r.choice(["QB","RB","WR","TE"]); g=f"00-{seed:03d}{i:04d}"; pid=f"s{i}"
        team=r.choice(["AAA","BBB","CCC","DDD"])
        zero=r.random()<0.1
        if r.random()<0.9:
            gs[pid]=g
            for w in range(1,r.randint(2,21)):
                row={"player_id":g,"season":2025,"week":w}
                for c in MODELED_COMPONENTS:
                    if c not in drop: row[c]=0.0 if zero else r.uniform(0,4)*(30 if "yards" in c else 1)
                rows.append(row)
                p={"player_id":g,"team":team,"week":w,"targets":r.randint(0,12),"carries":r.randint(0,15)}
                if has_st: p["season_type"]="REG" if w<=17 else "POST"
                ps.append(p)
            ros.append({"gsis_id":g,"team":r.choice(["AAA","BBB","CCC","DDD"])})
        st={"rec":r.uniform(0,90),"rec_yd":r.uniform(0,1100),"rec_td":r.uniform(0,8),"rush_yd":r.uniform(0,1000),"rush_td":r.uniform(0,8),
            "pass_yd":r.uniform(0,4500) if pos=="QB" else 0,"pass_td":r.uniform(0,30) if pos=="QB" else 0,"fum_lost":r.uniform(0,12 if zero else 2),
            "rec_40p":r.uniform(0,3),"rush_40p":r.uniform(0,2),cfg.adp_market:float(r.randint(1,120))}
        lines.append(RawPlayerLine(pid,f"Nm {i}",pos,frozenset({pos}),team,st,years_exp=r.choice([0,2,5])))
    install({"load_ff_opportunity":lambda seasons,stat_type,rows=rows: pl.DataFrame(rows),
             "load_player_stats":lambda s,summary_level,ps=ps: pl.DataFrame(ps),
             "load_rosters":lambda s,ros=ros: pl.DataFrame(ros)})
    opp=season_opportunity([2025]); traj=trajectory_factors(2025); vac=team_vacated_shares(2025,2026); teams=current_team_by_gsis(2026)
    b=build_board_from_lines(cfg,lines,gsis_by_id=gs,opp=opp,traj=traj,vacated=vac,teams=teams)
    res[seed]={"meta":{"drop":drop,"has_st":has_st,"league":cfg.key},
      "entries":{e.player_id:[e.vorp_rank,e.consensus_rank,e.opp_rank,e.deviation,e.adp_rank,e.value,list(e.flags),round(e.points,6),round(e.modeled_xfp+e.carried,6),round(e.carried,6),e.model] for e in b.entries}}
json.dump(res,open(sys.argv[1],"w"),sort_keys=True)
print("ok")
```

```python
# s2_cmp2.py
import json
from collections import Counter
B=json.load(open("scratch/s2b_before.json")); T=json.load(open("scratch/s2b_today.json"))
F=["vorp_rank","consensus_rank","opp_rank","deviation","adp_rank","value","flags","points","view","carried","model"]
c=Counter(); unexpl=[]
for s in B:
    m=T[s]["meta"]; b=B[s]["entries"]; t=T[s]["entries"]
    for pid in b:
        for i,f in enumerate(F):
            if b[pid][i]!=t[pid][i]:
                if f=="view" and abs(b[pid][i]-t[pid][i])<1e-6: continue
                why=None
                if m["drop"]: why="F8 (a modeled column missing: no views)"
                elif m["has_st"] and f in ("flags","view","opp_rank","deviation"): why="F9 (POST rows dropped)"
                elif f=="carried": why="F12 (carried now its own number)"
                elif f in ("opp_rank","deviation") and any(v[8]<=0 for v in t.values()): why="F10 (a view <= 0 ranks as a view)"
                c[(f,why)]+=1
                if why is None: unexpl.append((s,pid,f,b[pid][i],t[pid][i]))
for k,v in sorted(c.items(),key=str): print(k,v)
print("unexplained:",len(unexpl),unexpl[:5])
```

```
('carried', 'F12 (carried now its own number)') 1519
('deviation', 'F10 (a view <= 0 ranks as a view)') 27
('deviation', 'F8 (a modeled column missing: no views)') 521
('deviation', 'F9 (POST rows dropped)') 63
('flags', 'F8 (a modeled column missing: no views)') 651
('flags', 'F9 (POST rows dropped)') 141
('opp_rank', 'F10 (a view <= 0 ranks as a view)') 271
('opp_rank', 'F8 (a modeled column missing: no views)') 1056
('opp_rank', 'F9 (POST rows dropped)') 1020
('view', 'F8 (a modeled column missing: no views)') 651
('view', 'F9 (POST rows dropped)') 133
unexplained: 0 []
```

(`vorp_rank`, `consensus_rank`, `adp_rank`, `value`, `points` and `model` never differ: the overlay stays a flag.)

---

## Situation 3: the printed sheet

`s3_print.py` builds invented boards for the three league shapes the configs know (superflex with defensive players: `sleeper_boyfun`; one quarterback, 8 teams: `espn_davis_drive`; one quarterback, 10 teams: `espn_danger_zone`) with 1, 25, 120 and 400 players. Names rotate through six invented shapes, all with a unique `ZZnnnY` token: short, `Zéphyrin-Ñúñez Ó'Brien-Lefèvre III`, `Jean-Baptiste Montgomery-Fitzgerald Jr.`, a Vietnamese name with stacked diacritics, `D'Andre St. Clair-Okonkwo`, and a two-letter surname; every fourth player carries four flags, a third has no team, a ninth no ADP; the K position is left empty. No league file has no kicker or no defence; the empty position is the case the configs can reach (`sleeper_boyfun`'s pinned board has no DEF). Each sheet is printed by Chromium (`page.pdf`, 0.4 in margins) on Letter and A4, with print media (the sheet's print layout: three columns) and with screen media (its screen layout: two columns; a browser's print uses print media, so the screen rows show the screen layout at a paper width, which is finding 4). The PDF is read back with pdfium: every `ZZnnnY` token counted against the rows the sheet should print (`OVERALL_ROWS` plus `shown_in_position`), every glyph box inside the page, overlapping glyph boxes of different lines counted, the last line of each page checked for a stranded heading or tier bar, page 1 checked for "Generated 2026-12-26", "3.2 days old" (the age passed in), the command's targets line and the empty-position line. The DOM is measured at the page's content width for text past its cell or column.

I looked at the pictures: `sleeper_boyfun`, 400 players, Letter, print, pages 1 to 5 (rasterised at 1.6x): names wrap inside their column, accents render, tier bars sit above their first row, rows break between pages whole, the "N players not shown" rows and "40 of 50 shown" headings are there. The same board on screen media at Letter width shows finding 4. A 36-letter unbroken surname, print, Letter: the RB table widens and its flags spill into the next column (last line below).

Output, print media (screen-media lines are finding 4; `not_listed` = players the design leaves off: beyond 40 per position, outside the draft, not a counted target):

```
sleeper_boyfun    n=  1 Letter print  pages= 1 layout_bad=[] expected_rows=2 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n=  1 A4     print  pages= 1 layout_bad=[] expected_rows=2 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n= 25 Letter print  pages= 1 layout_bad=[] expected_rows=50 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n= 25 A4     print  pages= 1 layout_bad=[] expected_rows=50 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n=120 Letter print  pages= 3 layout_bad=[] expected_rows=200 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n=120 A4     print  pages= 3 layout_bad=[] expected_rows=200 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n=400 Letter print  pages= 5 layout_bad=[] expected_rows=400 missing=[] extra=[] not_listed=80 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
sleeper_boyfun    n=400 A4     print  pages= 5 layout_bad=[] expected_rows=400 missing=[] extra=[] not_listed=80 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n=  1 Letter print  pages= 1 layout_bad=[] expected_rows=2 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=['p1:DEF — 0 of 0 shown']
espn_davis_drive  n=  1 A4     print  pages= 1 layout_bad=[] expected_rows=2 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=['p1:DEF — 0 of 0 shown']
espn_davis_drive  n= 25 Letter print  pages= 1 layout_bad=[] expected_rows=50 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n= 25 A4     print  pages= 1 layout_bad=[] expected_rows=50 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n=120 Letter print  pages= 3 layout_bad=[] expected_rows=200 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n=120 A4     print  pages= 3 layout_bad=[] expected_rows=200 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n=400 Letter print  pages= 4 layout_bad=[] expected_rows=280 missing=[] extra=[] not_listed=200 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n=400 A4     print  pages= 4 layout_bad=[] expected_rows=280 missing=[] extra=[] not_listed=200 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_danger_zone  n=  1 Letter print  pages= 1 layout_bad=[] expected_rows=2 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=['p1:DEF — 0 of 0 shown']
espn_danger_zone  n=  1 A4     print  pages= 1 layout_bad=[] expected_rows=2 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=['p1:DEF — 0 of 0 shown']
espn_danger_zone  n= 25 Letter print  pages= 1 layout_bad=[] expected_rows=50 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_danger_zone  n= 25 A4     print  pages= 1 layout_bad=[] expected_rows=50 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_danger_zone  n=120 Letter print  pages= 3 layout_bad=[] expected_rows=200 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_danger_zone  n=120 A4     print  pages= 3 layout_bad=[] expected_rows=200 missing=[] extra=[] not_listed=0 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_danger_zone  n=400 Letter print  pages= 4 layout_bad=[] expected_rows=280 missing=[] extra=[] not_listed=200 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_danger_zone  n=400 A4     print  pages= 4 layout_bad=[] expected_rows=280 missing=[] extra=[] not_listed=200 problems=[] header_age=True header_targets=True empty_named=True stranded=[]
espn_davis_drive  n=120 Letter print  pages= 3 layout_bad=['past column: 306 12px', 'past column: -15 35px'] expected_rows=200 missing=[] extra=[] not_listed=0 problems=["p2 58 overlapping glyph pairs e.g. ['0/Z', '1/ơ', '0/a']"] header_age=True header_targets=True empty_named=True stranded=[]
```

(The `stranded` hits for one player are the empty positions' headings, `DEF — 0 of 0 shown`, last on a one-page sheet; there is nothing below them to keep them with. The last line is the 36-letter surname.) The threshold for one unbroken word, from `s3_thresh.py`: up to 16 letters print fits on Letter and A4; from 18 letters the flags cell of that row runs 1 to 48 px past its column. Checked, holds below: no realistic surname is one 18-letter word.

`s3_print.py`:

```python
import sys; sys.path.insert(0,"/tmp/r21086/pylib")
from common import *
import json, re, itertools
from audible.draft.board import DraftEntry, DraftBoard
from playwright.sync_api import sync_playwright
import pypdfium2 as pdfium
POSS={"sleeper_boyfun":["QB","RB","WR","TE","K","DEF","DL","LB","DB"],"espn_davis_drive":["QB","RB","WR","TE","K","DEF"],"espn_danger_zone":["QB","RB","WR","TE","K","DEF"]}
def name_for(i):
    v=i%6
    if v==0: return f"ZZ{i:03d}Y Smith"
    if v==1: return f"ZZ{i:03d}Y Zéphyrin-Ñúñez Ó'Brien-Lefèvre III"
    if v==2: return f"ZZ{i:03d}Y Jean-Baptiste Montgomery-Fitzgerald Jr."
    if v==3: return f"ZZ{i:03d}Y Đặng Thị Phương Thảo"
    if v==4: return f"ZZ{i:03d}Y D'Andre St. Clair-Okonkwo"
    return f"ZZ{i:03d}Y Al"
def board(key,n,empty="K",longword=False):
    poss=[p for p in POSS[key] if p!=empty]
    es=[]
    for i in range(1,n+1):
        pos=poss[(i*7)%len(poss)]
        pts=400-i*0.9-(15 if i%11==0 else 0)
        adp=i+((i*37)%41)-20 if i%9 else None
        nm=name_for(i)
        if longword and i==3: nm=f"ZZ{i:03d}Y Wolfeschlegelsteinhausenbergerdorff"
        es.append(DraftEntry(player_id=f"id{i}",name=nm,position=pos,eligible_positions=frozenset({pos}),team=["AAA","BB",None][i%3],
            model="consensus",points=pts,modeled_xfp=0.0,carried=0.0,consensus=pts,vorp=pts-100,vorp_rank=i,consensus_rank=i,opp_rank=i,
            deviation=False,scarcity=pts,scarcity_rank=i,adp=float(adp) if adp and adp>0 else None,adp_rank=adp if adp and adp>0 else None,
            value=(adp-i) if adp and adp>0 else None,flags=("opp+180","riser","vac+15%","R1.005") if i%4==0 else ()))
    priced=sorted([e for e in es if e.adp is not None],key=lambda e:(e.adp,e.player_id))
    rank={e.player_id:j+1 for j,e in enumerate(priced)}
    from dataclasses import replace
    es=[replace(e,adp_rank=rank.get(e.player_id),value=(rank[e.player_id]-e.vorp_rank) if e.player_id in rank else None) for e in es]
    return DraftBoard(league_key=key,entries=es)
LAYOUT="""() => {
 const bad=[]; const vw=document.documentElement.clientWidth;
 if (document.documentElement.scrollWidth>vw) bad.push('page scrolls '+document.documentElement.scrollWidth+'>'+vw);
 document.querySelectorAll('.pos').forEach(p=>{const pr=p.getBoundingClientRect();
   p.querySelectorAll('td').forEach(td=>{const r=document.createRange(); r.selectNodeContents(td);
     for (const q of r.getClientRects()) if (q.width>0 && q.right>pr.right+0.5){bad.push('past column: '+td.textContent.slice(0,40)+' '+Math.round(q.right-pr.right)+'px');break;}})});
 document.querySelectorAll('td,th').forEach(td=>{const r=document.createRange(); r.selectNodeContents(td); const e=td.getBoundingClientRect().right;
   for (const q of r.getClientRects()) if (q.width>0 && q.right>e+0.5){bad.push('past cell: '+td.textContent.slice(0,40));break;}});
 return bad;}"""
PAPER={"Letter":(816,1056),"A4":(794,1123)}
def check_pdf(pdf_bytes, cs, shown_expect):
    doc=pdfium.PdfDocument(pdf_bytes)
    found={}; problems=[]; pages=len(doc)
    for pi in range(pages):
        pg=doc[pi]; W,H=pg.get_size(); tp=pg.get_textpage()
        n=tp.count_chars(); text=tp.get_text_range()
        boxes=[tp.get_charbox(k) for k in range(n)]
        for (l,b,r,t) in boxes:
            if l< -0.5 or r> W+0.5 or b< -0.5 or t> H+0.5: problems.append(f"p{pi+1} char outside page"); break
        grid={}
        chars=[(k,boxes[k]) for k in range(n) if text[k].strip() and boxes[k][2]-boxes[k][0]>0.3]
        for k,(l,b,r,t) in chars:
            for gx in range(int(l//20),int(r//20)+1):
                for gy in range(int(b//20),int(t//20)+1): grid.setdefault((gx,gy),[]).append(k)
        ov=set()
        for cell in grid.values():
            for a,c in itertools.combinations(cell,2):
                if abs(a-c)<=1: continue
                l1,b1,r1,t1=boxes[a]; l2,b2,r2,t2=boxes[c]
                iw=min(r1,r2)-max(l1,l2); ih=min(t1,t2)-max(b1,b2)
                if iw>0.8 and ih>0.8 and iw*ih>0.3*min((r1-l1)*(t1-b1),(r2-l2)*(t2-b2)): ov.add((min(a,c),max(a,c)))
        if ov: problems.append(f"p{pi+1} {len(ov)} overlapping glyph pairs e.g. {[text[a]+'/'+text[c] for a,c in list(ov)[:3]]}")
        for m in re.finditer(r"ZZ(\d{3})Y",text): found.setdefault(int(m.group(1)),[]).append(pi+1)
        lines=[x.strip() for x in text.splitlines() if x.strip()]
        found.setdefault("_pages",[]).append(lines[-3:] if lines else [])
        found.setdefault("_text",[]).append(text)
    return pages,found,problems
def run(br, key, n, paper, media, empty="K", longword=False, save=None):
    cfg=LEAGUES[key]; b=board(key,n,empty,longword)
    cs=cs_mod.build_cheatsheet(b,cfg,"2026-12-26",oldest_days=3.25)
    html=cs_mod.render_html(cs)
    W,H=PAPER[paper]; m=38
    pg=br.new_page(viewport={"width":W-2*m,"height":H}); pg.emulate_media(media=media); pg.set_content(html)
    lay=pg.evaluate(LAYOUT)
    pdf=pg.pdf(format=paper,margin={k:"0.4in" for k in ("top","bottom","left","right")},print_background=True)
    pg.close()
    if save: Path(save).write_bytes(pdf)
    exp={}
    for e in cs.overall[:cs_mod.OVERALL_ROWS]: exp[int(e.name[2:5])]=exp.get(int(e.name[2:5]),0)+1
    for pos,tps in cs.by_position.items():
        for tp,s in zip(tps,cs_mod.shown_in_position(cs,pos)):
            if s: exp[int(tp.entry.name[2:5])]=exp.get(int(tp.entry.name[2:5]),0)+1
    pages,found,problems=check_pdf(pdf,cs,exp)
    got={k:len(v) for k,v in found.items() if isinstance(k,int)}
    miss=[k for k in exp if got.get(k,0)<exp[k]]; extra=[k for k in got if got[k]>exp.get(k,0)]
    never=[i for i in range(1,n+1) if i not in exp]
    p1=found["_text"][0]
    hdr_ok=("Generated 2026-12-26" in p1.replace("\r\n"," ").replace("\n"," ")) and ("3.2 days old" in p1 or "3.2 days old" in p1.replace("\n"," "))
    tl=cs_mod.targets_line(cs.overall)
    hdr_targets=tl.replace(" ","") in re.sub(r"\s+","",p1)
    empty_line=("No players on the board for" in re.sub(r"\s+"," ",p1))
    strand=[f"p{i+1}:{l[-1][:30]}" for i,l in enumerate(found["_pages"]) if l and re.match(r"^(Tier \d+|QB|RB|WR|TE|K|DEF|DL|LB|DB) ?(—|$)|^Tier \d+$|^By position",l[-1])]
    print(f"{key:17s} n={n:3d} {paper:6s} {media:6s} pages={pages:2d} layout_bad={lay[:2]} expected_rows={sum(exp.values())} missing={miss[:5]} extra={extra[:5]} not_listed={len(never)} problems={problems[:2]} header_age={hdr_ok} header_targets={hdr_targets} empty_named={empty_line} stranded={strand[:3]}")
    return cs
if __name__=="__main__":
    with sync_playwright() as pw:
        br=pw.chromium.launch(executable_path="/tools/current/bin/chromium",args=["--no-sandbox"])
        for key in ("sleeper_boyfun","espn_davis_drive","espn_danger_zone"):
            for n in (1,25,120,400):
                for paper in ("Letter","A4"):
                    for media in ("print","screen"):
                        run(br,key,n,paper,media,save=f"/tmp/r21086/scratch/pdf_{key}_{n}_{paper}_{media}.pdf")
        run(br,"espn_davis_drive",120,"Letter","print",longword=True,save="/tmp/r21086/scratch/pdf_longword.pdf")
        br.close()
```

`s3_thresh.py` (part a, unbroken surname length; part b was replaced by `s3_screen.py` in finding 4):

```python
from s3_print import *
from dataclasses import replace
with sync_playwright() as pw:
    br=pw.chromium.launch(executable_path="/tools/current/bin/chromium",args=["--no-sandbox"])
    def bad(html,w,media):
        pg=br.new_page(viewport={"width":w,"height":1000}); pg.emulate_media(media=media); pg.set_content(html); r=pg.evaluate(LAYOUT); pg.close(); return r
    for L in (14,16,18,20,22,24,26,28):
        b=board("espn_davis_drive",120)
        es=[replace(e,name=("Xavier "+"Abcdefghijklmnopqrstuvwxyzabcdefghij"[:L])) if e.player_id=="id3" else e for e in b.entries]
        es=[replace(e,flags=("opp+180","riser","vac+15%")) if e.player_id=="id3" else e for e in es]
        cs=cs_mod.build_cheatsheet(DraftBoard(league_key=b.league_key,entries=es),LEAGUES["espn_davis_drive"],"d")
        h=cs_mod.render_html(cs)
        print("print, surname of",L,"letters: Letter",bad(h,740,"print")[:2],"| A4",bad(h,718,"print")[:2])
    br.close()
```

```
print, surname of 14 letters: Letter [] | A4 []
print, surname of 16 letters: Letter [] | A4 []
print, surname of 18 letters: Letter ['past column: opp+180 riser vac+15% R1.005 1px', 'past column: opp+180 riser vac+15% R1.005 1px'] | A4 ['past column: opp+180 riser vac+15% R1.005 8px', 'past column: opp+180 riser vac+15% R1.005 8px']
print, surname of 20 letters: Letter ['past column: opp+180 riser vac+15% R1.005 10px', 'past column: opp+180 riser vac+15% R1.005 10px'] | A4 ['past column: opp+180 riser vac+15% R1.005 17px', 'past column: opp+180 riser vac+15% R1.005 17px']
print, surname of 22 letters: Letter ['past column: opp+180 riser vac+15% R1.005 22px', 'past column: opp+180 riser vac+15% R1.005 22px'] | A4 ['past column: opp+180 riser vac+15% R1.005 30px', 'past column: opp+180 riser vac+15% R1.005 30px']
print, surname of 24 letters: Letter ['past column: opp+180 riser vac+15% R1.005 36px', 'past column: opp+180 riser vac+15% R1.005 36px'] | A4 ['past column: opp+180 riser vac+15% R1.005 44px', 'past column: opp+180 riser vac+15% R1.005 44px']
print, surname of 26 letters: Letter ['past column: opp+180 riser vac+15% R1.005 48px', 'past column: opp+180 riser vac+15% R1.005 48px'] | A4 ['past column: -3 3px', 'past column: -15 3px']
print, surname of 28 letters: Letter ['past column: -3 8px', 'past column: -15 8px'] | A4 ['past column: -3 15px', 'past column: -15 15px']
```

(The cell that runs out is the four-flag cell of other rows of the same table: one long name widens the table's name column for every row.)

---

## Situation 4: the opportunity views worked out again

`s4.py` builds an invented season of 300 players on 16 invented teams (QB/RB/WR/TE in proportion), each team with a bye week, six teams with one to three playoff games (`season_type` `POST`, weeks 19-21), a mid-season trade (team rows change after week 8, a new team in the next roster file), injured players with three games, six players with no id, ids written with a leading blank, null expected parts and null targets, a drift so some players rise and some fall, and rookies. Four variants: `full`, `missingcol` (no `rush_two_point_conv_exp`), `underway` (weeks 1-9 only, no playoffs, a roster file with a `week` column whose latest week moves some players), `nost` (no `season_type` column). My calculator (`mine()`, plain Python, no polars and nothing from `audible` but the league's `scoring_for`) applies the written rules: views summed per trimmed id with null as 0, games = rows, `x 17 / games`; trajectory on REG rows (all rows without the column), last 6 by week over the season mean, bounded 0.8-1.2; vacated shares on REG rows from (player, team) sums, current team = latest roster row; overlay = modeled x trajectory x vacated + carried; flags at +-20 points, 1.10/0.90, 1.05; ranks by `(-score, id)`, a view whenever the player has one; deviation at 18 places. Compared with the real `season_opportunity`, `trajectory_factors`, `team_vacated_shares`, `current_team_by_gsis` and `build_board_from_lines` in `sleeper_boyfun` and `espn_davis_drive`:

```
full       sleeper_boyfun   views 300 | rank/dev diffs 0 | flag diffs 0 (of 281 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
full       espn_davis_drive views 300 | rank/dev diffs 0 | flag diffs 0 (of 279 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
   [log] ff_opportunity frame has no rush_two_point_conv_exp column(s): no opportunity view is built (a missing component would be scored as zero for every player)
missingcol sleeper_boyfun   views   0 | rank/dev diffs 0 | flag diffs 0 (of 5 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
   [log] ff_opportunity frame has no rush_two_point_conv_exp column(s): no opportunity view is built (a missing component would be scored as zero for every player)
missingcol espn_davis_drive views   0 | rank/dev diffs 0 | flag diffs 0 (of 5 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
underway   sleeper_boyfun   views 300 | rank/dev diffs 0 | flag diffs 0 (of 288 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
underway   espn_davis_drive views 300 | rank/dev diffs 0 | flag diffs 0 (of 287 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
nost       sleeper_boyfun   views 300 | rank/dev diffs 0 | flag diffs 0 (of 281 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
nost       espn_davis_drive views 300 | rank/dev diffs 0 | flag diffs 0 (of 278 flagged) [] | view diffs 0 | traj diffs 0 of 300 | vac diffs 0 of 16 teams
```

(The 5 flagged in `missingcol` are the rookies' `rookie:offense` flags.) The script:

```python
from fakes import *
import polars as pl, random, sys, logging
logging.basicConfig(level=logging.WARNING,stream=sys.stdout,format="   [log] %(message)s")
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines
from audible.draft.opportunity import season_opportunity
from audible.draft.signals import trajectory_factors, team_vacated_shares, current_team_by_gsis
COMP={"receptions_exp":"rec","rec_yards_gained_exp":"rec_yd","rec_touchdown_exp":"rec_td","rec_two_point_conv_exp":"rec_2pt",
 "rush_yards_gained_exp":"rush_yd","rush_touchdown_exp":"rush_td","rush_two_point_conv_exp":"rush_2pt","pass_yards_gained_exp":"pass_yd",
 "pass_touchdown_exp":"pass_td","pass_interception_exp":"pass_int","pass_two_point_conv_exp":"pass_2pt"}
CARRIED=("rush_40p","rec_40p","rec_30_39","fum_lost")
TEAMS=[f"T{i:02d}" for i in range(16)]
def season(variant,seed):
    r=random.Random(seed)
    bye={t:r.randint(5,14) for t in TEAMS}; playoff={t:(r.randint(1,3) if i<6 else 0) for i,t in enumerate(TEAMS)}
    last_week=9 if variant=="underway" else 17
    opp=[];ps=[];ros=[];lines=[];gs={}
    for i in range(300):
        pos=["QB","RB","RB","WR","WR","WR","TE"][i%7]; g=f"00-{i:07d}"; pid=f"x{i}"; team=TEAMS[i%16]
        traded=(i%37==5); new_team=TEAMS[(i+3)%16]
        injured=(i%41==7)
        if i%50!=49: gs[pid]=g
        gw=[w for w in range(1,last_week+2) if w<=last_week and w!=bye[team]]
        if injured: gw=gw[:3]
        weeks=[(w,"REG") for w in gw]
        if variant!="underway":
            weeks+= [(18+k,"POST") for k in range(1,playoff[team if not traded else new_team]+1)]
        rate={c:0.0 for c in COMP}
        if pos=="QB": rate.update(pass_yards_gained_exp=r.uniform(150,290),pass_touchdown_exp=r.uniform(.8,2.2),pass_interception_exp=r.uniform(.3,1),rush_yards_gained_exp=r.uniform(0,40),pass_two_point_conv_exp=r.uniform(0,.1))
        else: rate.update(receptions_exp=r.uniform(.5,8),rec_yards_gained_exp=r.uniform(5,90),rec_touchdown_exp=r.uniform(0,.7),rush_yards_gained_exp=r.uniform(0,90) if pos=="RB" else 0.0,rush_touchdown_exp=r.uniform(0,.8) if pos=="RB" else 0.0,rec_two_point_conv_exp=r.uniform(0,.05))
        drift=r.uniform(-.4,.4)
        for w,st in weeks:
            f=1+drift*(w-9)/9
            row={"player_id":(" "+g if w==3 and i%13==0 else g),"season":2025,"week":w,"season_type":st}
            for c in COMP: row[c]=None if (w==4 and i%17==0 and c=="receptions_exp") else max(0.0,rate[c]*f*r.uniform(.6,1.4))
            opp.append(row)
            t=team if not (traded and w>8) else new_team
            ps.append({"player_id":g,"team":t,"week":w,"season_type":st,"targets":None if (w==5 and i%19==0) else int(max(0,(rate["receptions_exp"]*1.4)*f*r.uniform(.5,1.5))),"carries":int(max(0,rate["rush_yards_gained_exp"]/4.3*f*r.uniform(.5,1.5)))})
        cur=new_team if traded else (TEAMS[(i+5)%16] if i%11==0 else team)
        if variant=="underway":
            ros.append({"gsis_id":g,"team":team,"week":1}); ros.append({"gsis_id":g,"team":cur,"week":9})
        else: ros.append({"gsis_id":g,"team":cur})
        st={"rec":r.uniform(0,100),"rec_yd":r.uniform(0,1300),"rec_td":r.uniform(0,10),"rush_yd":r.uniform(0,1200),"rush_td":r.uniform(0,10),
            "pass_yd":r.uniform(2500,4800) if pos=="QB" else 0.0,"pass_td":r.uniform(10,35) if pos=="QB" else 0.0,"pass_int":r.uniform(5,15) if pos=="QB" else 0.0,
            "rush_40p":r.uniform(0,2),"rec_40p":r.uniform(0,3),"rec_30_39":r.uniform(0,3),"fum_lost":r.uniform(0,3),"adp_half_ppr":float(r.randint(1,250)),"adp_ppr":float(r.randint(1,250)),"adp_std":float(r.randint(1,250))}
        lines.append(RawPlayerLine(pid,f"Nm {i}",pos,frozenset({pos}),cur,st,years_exp=0 if i%60==59 else 4))
    if variant=="missingcol":
        for row in opp: row.pop("rush_two_point_conv_exp")
    if variant=="nost":
        for row in ps: row.pop("season_type")
    return opp,ps,ros,lines,gs
def mine(cfg,opp,ps,ros,lines,gs):
    views={}
    if all(c in opp[0] for c in COMP):
        for row in opp:
            g=row["player_id"].strip(); v=views.setdefault(g,{"games":0,**{c:0.0 for c in COMP}})
            v["games"]+=1
            for c in COMP: v[c]+=row[c] or 0.0
    has_st="season_type" in ps[0]
    reg=[p for p in ps if (p.get("season_type")=="REG" if has_st else True)]
    by={}
    for p in reg: by.setdefault(p["player_id"],[]).append(p)
    traj={}
    for g,rows in by.items():
        rows=sorted(rows,key=lambda p:p["week"]); o=[(p["targets"] or 0)+(p["carries"] or 0) for p in rows]
        sm=sum(o)/len(o); rm=sum(o[-6:])/len(o[-6:])
        traj[g]=1.0 if sm<=0 else min(1.2,max(0.8,rm/sm))
    latest={}
    for rr in ros:
        w=rr.get("week",-1)
        if rr["gsis_id"] not in latest or w>latest[rr["gsis_id"]][0]: latest[rr["gsis_id"]]=(w,rr["team"])
    cur={g:t for g,(w,t) in latest.items()}
    pt={}; tt={}
    for p in reg:
        k=(p["player_id"],p["team"]); a=pt.setdefault(k,[0,0]); a[0]+=p["targets"] or 0; a[1]+=p["carries"] or 0
        b=tt.setdefault(p["team"],[0,0]); b[0]+=p["targets"] or 0; b[1]+=p["carries"] or 0
    vac={}
    for (g,t),(a,c) in pt.items():
        if cur.get(g)!=t:
            v=vac.setdefault(t,[0.0,0.0]); v[0]+=a/max(tt[t][0],1); v[1]+=c/max(tt[t][1],1)
    res={}
    for L in lines:
        sc=cfg.scoring_for(L.primary_position); cons=sum(w*L.stats.get(k,0.0) for k,w in sc.items())
        g=gs.get(L.player_id); flags=[]; view=None
        if L.years_exp!=0 and g in views:
            v=views[g]; mod=sum(sc.get(COMP[c],0.0)*v[c] for c in COMP)*17/max(v["games"],1)
            tf=traj.get(g,1.0); vv=vac.get(cur.get(g,"")); vf=1.0
            if vv:
                if L.primary_position in("WR","TE"): vf=1+min(.15,.5*vv[0])
                elif L.primary_position=="RB": vf=1+min(.15,.5*vv[1])
            car=sum(sc.get(k,0.0)*L.stats.get(k,0.0) for k in CARRIED)
            view=mod*tf*vf+car; gap=view-cons
            if gap>20: flags.append(f"opp+{gap:.0f}")
            elif gap<-20: flags.append(f"opp{gap:.0f}")
            if tf>1.10: flags.append("riser")
            elif tf<0.90: flags.append("faller")
            if vf>1.05: flags.append(f"vac+{round((vf-1)*100)}%")
        if L.years_exp==0: flags=["rookie:offense"]
        res[L.player_id]=dict(cons=cons,view=view,flags=flags)
    rk=lambda d:{p:i+1 for i,(p,_) in enumerate(sorted(d.items(),key=lambda kv:(-kv[1],kv[0])))}
    cr=rk({p:v["cons"] for p,v in res.items()}); orr=rk({p:(v["view"] if v["view"] is not None else v["cons"]) for p,v in res.items()})
    for p in res: res[p].update(cr=cr[p],orank=orr[p],dev=abs(cr[p]-orr[p])>18)
    return res,traj,{t:tuple(v) for t,v in vac.items()}
for variant in ("full","missingcol","underway","nost"):
    opp,ps,ros,lines,gs=season(variant,7)
    install({"load_ff_opportunity":lambda seasons,stat_type: pl.DataFrame(opp,infer_schema_length=None),
             "load_player_stats":lambda s,summary_level: pl.DataFrame(ps,infer_schema_length=None),
             "load_rosters":lambda s: pl.DataFrame(ros,infer_schema_length=None)})
    for key in ("sleeper_boyfun","espn_davis_drive"):
        cfg=LEAGUES[key]
        o=season_opportunity([2025]); t=trajectory_factors(2025); v=team_vacated_shares(2025,2026); tm=current_team_by_gsis(2026)
        b=build_board_from_lines(cfg,lines,gsis_by_id=gs,opp=o,traj=t,vacated=v,teams=tm)
        me,mt,mv=mine(cfg,opp,ps,ros,lines,gs)
        e={x.player_id:x for x in b.entries}
        d_rank=sum(1 for p in me if (me[p]["cr"],me[p]["orank"],me[p]["dev"])!=(e[p].consensus_rank,e[p].opp_rank,e[p].deviation))
        d_flag=[(p,me[p]["flags"],list(e[p].flags)) for p in me if me[p]["flags"]!=list(e[p].flags)]
        d_view=sum(1 for p in me if me[p]["view"] is not None and abs(me[p]["view"]-(e[p].modeled_xfp+e[p].carried))>1e-6)
        d_traj=sum(1 for g in mt if abs(mt[g]-t[g].factor)>1e-9)+len(set(mt)^set(t))
        d_vac=sum(1 for k in mv if abs(mv[k][0]-v[k].target)>1e-9 or abs(mv[k][1]-v[k].carry)>1e-9)+len(set(mv)^set(v))
        nflag=sum(1 for p in me if me[p]["flags"])
        print(f"{variant:10s} {key:16s} views {len(o):3d} | rank/dev diffs {d_rank} | flag diffs {len(d_flag)} (of {nflag} flagged) {d_flag[:2]} | view diffs {d_view} | traj diffs {d_traj} of {len(mt)} | vac diffs {d_vac} of {len(mv)} teams")
```

---

## Situation 5: the weekly capture over ten invented weeks

`s5.py` runs ten weekly dates, two runs each, every run in its own process (`s5_step.py`, real `capture`), on both trees. Per week: W1 ok/ok; W2 source down/ok; W3 empty/empty; W4-W7 killed by `SIGKILL` right after `mkstemp`, after the parquet write, after the `fsync`, just before `os.replace`, then a normal run; W8 disk full (`RLIMIT_FSIZE` 4000 bytes, `SIGXFSZ` ignored) then a normal run; W9 killed right after `os.replace`, then a normal run; W10 down/down. Then W9's file cut to 200 bytes by hand and run again, and three `--force` runs over W1 (source down, disk full, killed before the replace). After each week every earlier file is hashed again.

```
=== today
W01 2027-08-02 run1 ok        kill=-               -> rows=40 skipped=False refused=None
W01 2027-08-02 run2 ok        kill=-               -> rows=0 skipped=True refused=None
W02 2027-08-09 run1 down      kill=-               -> rows=0 skipped=False refused=ConnectionError: source down (simulated)
W02 2027-08-09 run2 ok        kill=-               -> rows=40 skipped=False refused=None
W03 2027-08-16 run1 empty     kill=-               -> rows=0 skipped=False refused=empty answer (0 rows)
W03 2027-08-16 run2 empty     kill=-               -> rows=0 skipped=False refused=empty answer (0 rows)
W04 2027-08-23 run1 ok        kill=after_mkstemp   -> KILLED
W04 2027-08-23 run2 ok        kill=-               -> rows=40 skipped=False refused=None
W05 2027-08-30 run1 ok        kill=after_write     -> KILLED
W05 2027-08-30 run2 ok        kill=-               -> rows=40 skipped=False refused=None
W06 2027-09-06 run1 ok        kill=after_fsync     -> KILLED
W06 2027-09-06 run2 ok        kill=-               -> rows=40 skipped=False refused=None
W07 2027-09-13 run1 ok        kill=before_replace  -> KILLED
W07 2027-09-13 run2 ok        kill=-               -> rows=40 skipped=False refused=None
W08 2027-09-20 run1 big full  kill=-               -> rows=0 skipped=False refused=ComputeError: parquet: File out of specification: Invalid thrift: transport error
W08 2027-09-20 run2 ok        kill=-               -> rows=40 skipped=False refused=None
W09 2027-09-27 run1 ok        kill=after_replace   -> KILLED
W09 2027-09-27 run2 ok        kill=-               -> rows=0 skipped=True refused=None
W10 2027-10-04 run1 down      kill=-               -> rows=0 skipped=False refused=ConnectionError: source down (simulated)
W10 2027-10-04 run2 down      kill=-               -> rows=0 skipped=False refused=ConnectionError: source down (simulated)
W09 broken by hand, run   -> rows=40 skipped=False refused=None
W01 --force, source down   -> rows=0 skipped=False refused=ConnectionError: source down (simulated) | W01 unchanged: True
W01 --force, disk full     -> rows=0 skipped=False refused=ComputeError: parquet: File out of specification: Invalid thrift: transport error | W01 unchanged: True
W01 --force, kill before replace -> KILLED | W01 unchanged: True
  .2027-08-02.m4_2znf9.tmp                 mode 0o600 rows -
  .2027-08-23.3y7c4qdt.tmp                 mode 0o600 rows -
  .2027-08-30.m_k8ugab.tmp                 mode 0o600 rows -
  .2027-09-06.vv3eetj2.tmp                 mode 0o600 rows -
  .2027-09-13.aktzh3xy.tmp                 mode 0o600 rows -
  2027-08-02.parquet                       mode 0o600 rows 40
  2027-08-09.parquet                       mode 0o600 rows 40
  2027-08-23.parquet                       mode 0o600 rows 40
  2027-08-30.parquet                       mode 0o600 rows 40
  2027-09-06.parquet                       mode 0o600 rows 40
  2027-09-13.parquet                       mode 0o600 rows 40
  2027-09-20.parquet                       mode 0o600 rows 40
  2027-09-27.parquet                       mode 0o600 rows 40
  2027-09-27.parquet.broken                mode 0o600 rows -
```

No "earlier files changed" line was printed: no earlier file changed or disappeared after any week. Every week whose source answered at least once has a readable file; W3 and W10 (no answer that day) have none, as the module says. For contrast, the same run on the code before the fixes (a kill hook that the old code never reaches simply does not fire):

```
=== before
W02 2027-08-09 run1 down      kill=-               -> raised ConnectionError source down (simulated)
W03 2027-08-16 run1 empty     kill=-               -> rows=0 skipped=False refused=None
W05 2027-08-30 run1 ok        kill=after_write     -> KILLED
W05 2027-08-30 run2 ok        kill=-               -> rows=0 skipped=True refused=None
W08 2027-09-20 run1 big full  kill=-               -> raised ComputeError parquet: File out of specification: Invalid thrift: transpor
W08 2027-09-20 run2 ok        kill=-               -> rows=0 skipped=True refused=None
W09 broken by hand, run   -> rows=0 skipped=True refused=None
W01 --force, disk full     -> raised ComputeError parquet: File out of specification: Invalid thrift: transpor | W01 unchanged: False
  2027-08-16.parquet                       mode 0o644 rows 0
  2027-09-20.parquet                       mode 0o644 rows ComputeError
  2027-09-27.parquet                       mode 0o644 rows ComputeError
```

(lines identical to today's or uninformative left out; W5's capture survived the kill on the old code only because the write had finished.)

`s5_step.py`:

```python
import sys, os, signal, resource
from common import *
import audible.snapshot as sn
out=Path(sys.argv[1]); date=sys.argv[2]; mode=sys.argv[3]; kill_at=sys.argv[4] if len(sys.argv)>4 else ""
force = "force" in mode
class Src:
    name="fantasypros_rankings"
    def rows(self):
        if "down" in mode: raise ConnectionError("source down (simulated)")
        if "empty" in mode: return []
        n=3000 if "big" in mode else 40
        return [{"player_id":str(i),"rank":i,"week_tag":date,"pad":"x"*50} for i in range(n)]
def die(where):
    if kill_at==where: os.kill(os.getpid(), signal.SIGKILL)
import tempfile as _tf
real_mkstemp=_tf.mkstemp
def mk(*a,**k):
    r=real_mkstemp(*a,**k); die("after_mkstemp"); return r
_tf.mkstemp=mk
import polars as pl
real_write=pl.DataFrame.write_parquet
def wp(self,path,*a,**k):
    real_write(self,path,*a,**k); die("after_write")
pl.DataFrame.write_parquet=wp
real_fsync=os.fsync
def fs(fd): real_fsync(fd); die("after_fsync")
os.fsync=fs
real_replace=os.replace
def rp(a,b): die("before_replace"); real_replace(a,b); die("after_replace")
os.replace=rp
if hasattr(sn,'_set_aside'):
    real_aside=sn._set_aside
    def sa(p): r=real_aside(p); die("after_set_aside"); return r
    sn._set_aside=sa
if "full" in mode:
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE,(4000,resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
try:
    r=sn.capture(Src(),date=date,out_dir=out,force=force); print(f"rows={r.rows} skipped={r.skipped} refused={r.refused}")
except Exception as e: print("raised",type(e).__name__,str(e)[:60])
```

`s5.py`:

```python
import subprocess, hashlib, os, shutil, sys, stat
from pathlib import Path
import polars as pl
ROOT=os.environ["ROOT"]; out=Path(f"/tmp/r21086/scratch/s5_{os.path.basename(ROOT)}"); shutil.rmtree(out,ignore_errors=True); out.mkdir(parents=True)
import datetime
D=lambda w:(datetime.date(2027,8,2)+datetime.timedelta(days=7*(w-1))).isoformat()
def step(date,mode,kill=""):
    p=subprocess.run([sys.executable,"/tmp/r21086/s5_step.py",str(out),date,mode]+([kill] if kill else []),capture_output=True,text=True,env=dict(os.environ))
    return (p.stdout.strip() or ("KILLED" if p.returncode==-9 else p.stderr.strip()[-120:]))
plan={1:[("ok","")]*2, 2:[("down",""),("ok","")], 3:[("empty",""),("empty","")], 4:[("ok","after_mkstemp"),("ok","")],
      5:[("ok","after_write"),("ok","")], 6:[("ok","after_fsync"),("ok","")], 7:[("ok","before_replace"),("ok","")],
      8:[("big full",""),("ok","")], 9:[("ok","after_replace"),("ok","")], 10:[("down",""),("down","")]}
def hashes(): return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((out/"fantasypros_rankings").glob("*")) if p.is_file()} if (out/"fantasypros_rankings").exists() else {}
log=[]
for w in range(1,11):
    before=hashes()
    for i,(mode,kill) in enumerate(plan[w]):
        log.append(f"W{w:02d} {D(w)} run{i+1} {mode:9s} kill={kill or '-':15s} -> {step(D(w),mode,kill)}")
    after=hashes()
    changed=[n for n in before if n in after and before[n]!=after[n]]; gone=[n for n in before if n not in after]
    if changed or gone: log.append(f"   !! earlier files changed {changed} gone {gone}")
p9=out/"fantasypros_rankings"/f"{D(9)}.parquet"; good9=p9.read_bytes() if p9.exists() else b"PAR1"*100; p9.write_bytes(good9[:200])
log.append(f"W09 broken by hand, run   -> {step(D(9),'ok')}")
h1=hashes()[f'{D(1)}.parquet']
log.append(f"W01 --force, source down   -> {step(D(1),'down force')} | W01 unchanged: {hashes()[f'{D(1)}.parquet']==h1}")
log.append(f"W01 --force, disk full     -> {step(D(1),'big full force')} | W01 unchanged: {hashes()[f'{D(1)}.parquet']==h1}")
log.append(f"W01 --force, kill before replace -> {step(D(1),'ok force','before_replace')} | W01 unchanged: {hashes()[f'{D(1)}.parquet']==h1}")
print("\n".join(log))
d=out/"fantasypros_rankings"
for f in sorted(d.iterdir()):
    try: h=pl.read_parquet(f).height if f.suffix==".parquet" else "-"
    except Exception as e: h=type(e).__name__
    print(f"  {f.name:40s} mode {oct(stat.S_IMODE(f.stat().st_mode))} rows {h}")
```

Two more runs for situation 5 are in "Checked, holds" (`s5_overlap.py`, and the polars shape check).

---

## Situation 6: names through every join

The places in `src/` that join on a player's name: `draft/rookies.py` (`normalize_name`/`name_key`: draft pick by name for a rookie), `draft/espn_ids.py` (ESPN pick bridge, keys on `normalize_name`), `server/mcp.py` (`_fold`/`_stem`/`_match_names`: a typed name), `news/entities.py` (`normalize`/`PlayerIndex`: news to player), `cli.py:1519` (`byes --player`). (`draft/identity.py` matches a Sleeper user's display name, not a player; `sim/` is a separate harness and was not run.) `s6.py`, on both trees:

```python
from fakes import *
import io, contextlib, logging, polars as pl
logging.disable(logging.CRITICAL)
from audible.draft.rookies import normalize_name, name_key, load_draft_capital
from audible.draft import espn_ids
from audible.models.player import RawPlayerLine
from audible.draft.board import build_board_from_lines, DraftBoard
cfg=LEAGUES["espn_davis_drive"]
pairs=[("José Núñez","Jose Nunez"),("Marvin Example Jr.","Marvin Example"),("Ja'Marr Sample","JaMarr Sample"),("Ja’Marr Sample","Ja'Marr Sample"),
       ("Amon-Ra St. Example","Amon Ra St. Example"),("D.J. Example","DJ Example"),("D. J. Example","DJ Example"),("Bjørn Ødegård","Bjorn Odegard"),("Łukasz Wąs","Lukasz Was")]
print("A. normalize_name: same key?")
for a,b in pairs: print(f"   {a!r:24} {b!r:24} -> {normalize_name(a)!r:22} {normalize_name(b)!r:22} {normalize_name(a)==normalize_name(b)}")
dp=pl.DataFrame({"round":[1,2,3,3],"pick":[9,40,70,80],"position":["WR","WR","RB","RB"],"team":["AAA","BBB","CCC","DDD"],
  "gsis_id":[None,None,None,None],"pfr_player_name":["José Núñez","Bjørn Ødegård","Kai Doe","Kaí Doe"]})
install({"load_draft_picks":lambda s: dp}); g,n=load_draft_capital(2026)
lines=[RawPlayerLine("r1","Jose Nunez","WR",frozenset({"WR"}),"AAA",{"rec":50,cfg.adp_market:30.0},years_exp=0),
       RawPlayerLine("r2","Bjorn Odegard","WR",frozenset({"WR"}),"BBB",{"rec":40,cfg.adp_market:31.0},years_exp=0),
       RawPlayerLine("r3","Kai Doe","RB",frozenset({"RB"}),"CCC",{"rush_yd":400,cfg.adp_market:32.0},years_exp=0)]
b=build_board_from_lines(cfg,lines,dc_by_gsis=g,dc_by_name=n)
print("B. rookie pick flags:",[(e.name,[f for f in e.flags if f.startswith('R')]) for e in sorted(b.entries,key=lambda e:e.player_id)],"| by_name keys",sorted(n))
def espn(pid,name,pos=3): return {"player":{"id":pid,"fullName":name,"defaultPositionId":pos,"proTeamId":1}}
def cat(name,pos="WR"): return {"full_name":name,"position":pos}
cases={
 "accent differs":([espn(1,"José Núñez")],{"s1":cat("Jose Nunez")}),
 "two men fold to one":([espn(1,"José Núñez"),espn(2,"Jose Nunez")],{"s1":cat("José Núñez"),"s2":cat("Jose Nunez")}),
 "hyphen vs space":([espn(1,"Amon-Ra St. Example")],{"s1":cat("Amon Ra St. Example")}),
 "stroke letter":([espn(1,"Bjørn Ødegård")],{"s1":cat("Bjorn Odegard")}),
 "suffix only one side":([espn(1,"Marvin Example Jr.")],{"s1":cat("Marvin Example")}),
 "father and son, one position":([espn(1,"Mike Example Sr."),espn(2,"Mike Example Jr.")],{"s1":cat("Mike Example Sr."),"s2":cat("Mike Example Jr.")}),
 "curly apostrophe":([espn(1,"Ja’Marr Sample")],{"s1":cat("Ja'Marr Sample")}),
}
print("C. ESPN pick bridge (espn id -> board id):")
for k,(pool,catalog) in cases.items(): print(f"   {k:30s} {espn_ids.build_supplement(pool,catalog)}")
from audible.server.mcp import _match_names
rows=[{"name":"José Núñez","position":"WR","team":"AAA"},{"name":"Jose Nunez","position":"WR","team":"BBB"},{"name":"Amon-Ra St. Example","position":"WR","team":"CCC"},
      {"name":"Bjørn Ødegård","position":"TE","team":"DDD"},{"name":"Marvin Example Jr.","position":"WR","team":"EEE"}]
print("D. MCP _match_names:")
for typed in ("jose nunez","José Núñez","amon ra st example","AmonRa St Example","bjorn odegard","marvin example","Marvin Example Jr"):
    print(f"   {typed!r:24} -> {[(r['name'],r['team']) for r in _match_names(typed,rows)]}")
from audible.news.entities import PlayerIndex
idx=PlayerIndex({"s1":{"full_name":"José Núñez","position":"WR","team":"AAA"},"s2":{"full_name":"Jose Nunez","position":"WR","team":"BBB"},
                 "s3":{"full_name":"Bjørn Ødegård","position":"TE","team":"DDD"},"s4":{"full_name":"Amon-Ra St. Example","position":"WR","team":"CCC"}})
for t in ("Jose Nunez questionable","Bjorn Odegard out","Amon-Ra St. Example limited"):
    m=idx.match(t); print(f"E. news {t!r:34} -> {m.player_id} {m.confidence}")
# F: `audible byes --player`, listed under finding 3
```

```
=== before
A. normalize_name: same key?
   'José Núñez'             'Jose Nunez'             -> 'jos nez'              'jose nunez'           False
   'Marvin Example Jr.'     'Marvin Example'         -> 'marvin example'       'marvin example'       True
   "Ja'Marr Sample"         'JaMarr Sample'          -> 'jamarr sample'        'jamarr sample'        True
   'Ja’Marr Sample'         "Ja'Marr Sample"         -> 'jamarr sample'        'jamarr sample'        True
   'Amon-Ra St. Example'    'Amon Ra St. Example'    -> 'amonra st example'    'amon ra st example'   False
   'D.J. Example'           'DJ Example'             -> 'dj example'           'dj example'           True
   'D. J. Example'          'DJ Example'             -> 'd j example'          'dj example'           False
   'Bjørn Ødegård'          'Bjorn Odegard'          -> 'bjrn degrd'           'bjorn odegard'        False
   'Łukasz Wąs'             'Lukasz Was'             -> 'ukasz ws'             'lukasz was'           False
B. rookie pick flags: [('Jose Nunez', []), ('Bjorn Odegard', []), ('Kai Doe', ['R3.070'])] | by_name keys [('bjrn degrd', 'WR'), ('jos nez', 'WR'), ('ka doe', 'RB'), ('kai doe', 'RB')]
C. ESPN pick bridge (espn id -> board id):
   accent differs                 {}
   two men fold to one            {'1': 's1', '2': 's2'}
   hyphen vs space                {}
   stroke letter                  {}
   suffix only one side           {'1': 's1'}
   father and son, one position   {}
   curly apostrophe               {'1': 's1'}
D. MCP _match_names:
   'jose nunez'             -> [('José Núñez', 'AAA'), ('Jose Nunez', 'BBB')]
   'José Núñez'             -> [('José Núñez', 'AAA'), ('Jose Nunez', 'BBB')]
   'amon ra st example'     -> [('Amon-Ra St. Example', 'CCC')]
   'AmonRa St Example'      -> [('Amon-Ra St. Example', 'CCC')]
   'bjorn odegard'          -> []
   'marvin example'         -> [('Marvin Example Jr.', 'EEE')]
   'Marvin Example Jr'      -> [('Marvin Example Jr.', 'EEE')]
E. news 'Jose Nunez questionable'          -> None none
E. news 'Bjorn Odegard out'                -> None none
E. news 'Amon-Ra St. Example limited'      -> s4 exact_title
=== today
A. normalize_name: same key?
   'José Núñez'             'Jose Nunez'             -> 'jose nunez'           'jose nunez'           True
   'Marvin Example Jr.'     'Marvin Example'         -> 'marvin example'       'marvin example'       True
   "Ja'Marr Sample"         'JaMarr Sample'          -> 'jamarr sample'        'jamarr sample'        True
   'Ja’Marr Sample'         "Ja'Marr Sample"         -> 'jamarr sample'        'jamarr sample'        True
   'Amon-Ra St. Example'    'Amon Ra St. Example'    -> 'amonra st example'    'amon ra st example'   False
   'D.J. Example'           'DJ Example'             -> 'dj example'           'dj example'           True
   'D. J. Example'          'DJ Example'             -> 'd j example'          'dj example'           False
   'Bjørn Ødegård'          'Bjorn Odegard'          -> 'bjrn degard'          'bjorn odegard'        False
   'Łukasz Wąs'             'Lukasz Was'             -> 'ukasz was'            'lukasz was'           False
B. rookie pick flags: [('Jose Nunez', ['R1.009']), ('Bjorn Odegard', []), ('Kai Doe', [])] | by_name keys [('bjrn degard', 'WR'), ('jose nunez', 'WR')]
C. ESPN pick bridge (espn id -> board id):
   accent differs                 {'1': 's1'}
   two men fold to one            {}
   hyphen vs space                {}
   stroke letter                  {}
   suffix only one side           {'1': 's1'}
   father and son, one position   {}
   curly apostrophe               {'1': 's1'}
D. MCP _match_names:   (identical to before)
E. news ...            (identical to before)
F. byes --player 'Mike Example,Jose Nunez' -> exit 0
     Mike Example              WR   AAA  bye week 5
     'jose nunez': not on the board
```

Findings 3 and 5 come from these lines; the rest is in "Checked, holds".

---

## Checked, holds

**(1) Earlier reproductions.** All 13 findings of the cheat-sheet review and board-numbers F1-F3 are fixed on today's code; table above.

**(2) What the fixes changed beside their findings**
- Names: every one of the 12,766 changed `normalize_name` keys is the old rule applied to the NFKD-stripped string; suffix removal, apostrophes and the empty name are unchanged (`s2_cmp.py`).
- Sheets: under `vorp` the overall order, CSV and per-position order are byte-identical before and after on 24 random boards; only `scarcity` boards change, by the points order (`s2_cmp.py`).
- Board overlay: `vorp_rank`, `consensus_rank`, `adp_rank`, `value`, `points` and `model` never move on 60 boards with every overlay; every overlay difference falls under F8, F9, F10 or F12 (`s2_cmp2.py`, `s2_cmp3.py`).
- JsonCache: valid files (objects, lists, `NaN`) read the same; only unreadable ones changed, from an exception to `None` with a warning (`s2_cmp.py` D). A UTF-8 file with a BOM is now "absent" where it raised before; no writer in the project adds a BOM.
- Snapshot: the changes are the documented ones; file mode is finding 2.
- `cmd_cheatsheet`: the targets line is the same count with the same words (`is_counted_target` is the old inline rule); the new lines are the age and empty-position lines.

**(3) The printed sheet**
- Print media, Letter and A4, 1 to 400 players, three league shapes: every row the sheet should print is in the PDF exactly as often as expected (top 80 + position rows), no glyph outside the page, no overlapping glyphs, no text past its cell or column, header true (generated date, the age passed in, the command's targets line, the empty-position line), no heading or tier bar stranded at a page end (48 cases, `s3_print.py`). Pictures looked at: rows break between pages, never inside one.
- Players left off by design (`not_listed` 80 or 200 at 400 players) are those past 40 at their position, outside `num_teams x draft_rounds` and not a counted target; each table's heading says "N of M shown" and a "K players not shown" row stands where they are, so nothing is cut silently.
- A player with no ADP past the first 40 of his position is never added to the position table ("no ADP is never added", `shown_in_position` docstring): by design.
- One unbroken surname of 18+ letters runs out of its column in print (`s3_thresh.py`). The pinned boards' longest piece of a name between blanks and hyphens (where Chromium may break) is 14 letters, under the 16 that fit; so not reported.
- A position table that continues into the next column or page has no repeated position heading; the order of the tables makes it readable (looked at on page 3 of the 400-player Letter print). Layout choice, not reported.
- Screen layout at 900 px and up: fits on all three pinned boards (finding 4 is below that).

**(4) Opportunity views**
- 300 players, playoffs, byes, a trade, a missing column, a season under way, no `season_type`: views, trajectory, vacated shares, ranks, deviation and flags equal my own arithmetic exactly in two leagues (`s4.py`).
- A missing modeled column: no views and one warning naming it; the sheet then carries no `opp` flags and says nothing on the page about it. That is the fix's stated behaviour (the review asked for "raise, or log loudly and return {}"), so not reported.

**(5) The weekly capture**
- Down, empty, killed after `mkstemp` / after the write / after `fsync` / before or after `os.replace`, disk full, a broken file under the day's name, `--force` with the source down, the disk full or a kill: no week that could be kept is lost and no earlier file changes (`s5.py`). W3 and W10 (the source never answered that day) have no file, which the module docstring requires.
- A kill leaves a hidden `.<date>.<random>.tmp` file that no later run removes (five after the ten weeks). Nothing reads the archive by glob, and the names do not end in `.parquet`; disk only, not reported.
- Two runs of one day that overlap (the morning run's source is still answering when the evening run finishes): the morning run replaces the evening file with its own capture of the same day (`s5_overlap.py`: `the day's file now holds the ['morning'] capture`). Both are captures of that date and no other date is touched; the old code did the same. Not reported.
- A source whose shape changes: `pl.DataFrame(rows)` infers types from the first 100 rows. Run here (polars 1.42.0): int-then-float rows are stored as Int64 with the floats truncated (1.5 → 1, 2.7 → 2), a key that first appears after row 100 is dropped, None-then-string raises (the capture is then refused with the error, not lost silently). The two real sources cannot produce the first two: `SleeperProjectionsSource` writes a fixed set of keys, and the fixture captured from the live API carries `pts_*` as floats on all nine positions (14 of 24 whole numbers, still floats); `FantasyProsRankingsSource` returns rows of a typed frame. Not reported.
- `sleeper` half-answered (one position empty or from disk): refused for the whole source, by the module's stated rule (`SourceNotCaptured`).

**(6) Names**
- Accents: `José Núñez` / `Jose Nunez` now share a key in all four folds; the ESPN bridge now matches a pick whose accent differs (`C. accent differs`), and the rookie gets his pick (`B`).
- Suffixes: `Jr.`, `Sr`, `III` dropped in all folds; the MCP lookup finds a suffixed name typed with or without the suffix.
- Apostrophes, straight and curly: deleted alike everywhere.
- Hyphens: `normalize_name` deletes them (`amonra`), MCP and news space them (`amon ra`); each join compares like with like, and the deletion is the docstring's stated choice, so `Amon-Ra` against `Amon Ra` across ESPN and Sleeper is a miss by design.
- Two men who fold to one name: the ESPN bridge drops both (`{}`) where the old code matched both by their spelling; the draft-pick lookup drops both from `by_name` (`Kai Doe`/`Kaí Doe`: the old code gave the board's `Kai Doe` the pick `R3.070` by spelling alone, which could be the other man's); the news index refuses (`None none`); the MCP lookup lists both. Every join refuses rather than guesses, as `espn_ids` and `rookies` say they must. Only `byes --player` picks one (finding 3).
- Initials: `D.J.` and `DJ` share a key everywhere; `D. J.` (spaced) differs from `DJ` in `normalize_name` but not in the news fold; no document promises it for `normalize_name`.

**Disk.** `/tmp` + `/work` stayed under 1.3 GiB (`du -sh`: 639M and 551M at the largest).

## Not reached

- Whether the live `ff_opportunity` weekly frame carries playoff weeks: `season_opportunity` counts every row it is given (the F9 repair filtered `player_stats` only). If it does, a playoff team's per-game rate includes January games. No network to look, and no fixture of that frame in the repository.
- A real printer, and browsers other than this Chromium.
- `sim/` (the separate harness with its own name joins) was not run.

## After the commit

`git diff --name-only refs/lanes/base HEAD` lists this file only; the second suite run is in `/work/21086-summary.md`.

---

## Appendix: helper modules (throwaway, `/tmp/r21086`, not committed)

`common.py`:

```python
import sys, os
ROOT = os.environ.get("ROOT", "/tmp/today")
sys.path.insert(0, ROOT + "/src"); sys.path.insert(0, ROOT + "/scripts")
import audible; assert audible.__file__.startswith(ROOT), audible.__file__
from pathlib import Path
from audible.config import load_all_leagues
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft import cheatsheet as cs_mod
LEAGUES = load_all_leagues()
def pinned(key):
    import qa_board_fixture as q
    return q.load_board(key, Path(f"{ROOT}/scripts/fixtures/qa-board-{key}.json"))
```

`fakes.py`:

```python
from common import *
from types import SimpleNamespace
import tempfile
from audible.adapters import nflverse
from audible.adapters.cache import FrameCache
def install(loaders, tmp=None):
    tmp=Path(tmp or tempfile.mkdtemp(prefix="nfl",dir="/tmp/r21086/scratch"))
    nflverse.FrameCache=lambda *a,**k: FrameCache(tmp)
    nflverse._ORIGINS.clear(); getattr(nflverse,"_EMPTY_ANSWERS",{}).clear()
    nflverse._require_nflreadpy=lambda: SimpleNamespace(**loaders)
    return tmp
```

(`common.py` as run also held the earlier review's `entry()` helper, which no script here uses.) `madeup.py` (invented boards for `s1_cs.py`) is the earlier review's `madeup.py` with `ROOT`; `htmlp.py` is the earlier review's HTML table reader (`parse_html`), unchanged.

`s1_cli.py` (the invented universe behind finding 1 and cheat-sheet findings 3 and 6):

```python
from fakes import *
import io, contextlib, json, os, time, sys, shutil, logging, re
import polars as pl, httpx
from audible import cli
from audible.adapters import sleeper, cache as cache_mod
logging.basicConfig(level=logging.WARNING,stream=sys.stdout,format="   [log] %(message)s")
CACHE=Path("/tmp/r21086/scratch/cache_"+os.path.basename(ROOT)); shutil.rmtree(CACHE,ignore_errors=True); CACHE.mkdir(parents=True)
cache_mod.DEFAULT_CACHE_DIR=CACHE
OUT=Path(ROOT+"/cheatsheets"); shutil.rmtree(OUT,ignore_errors=True)
cfg=LEAGUES["espn_davis_drive"]
catalog={}; proj={"QB":[],"RB":[],"WR":[],"TE":[]}; n=0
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
from audible.draft.coverage import MODELED_COMPONENTS
frames={"load_ff_playerids":lambda: ids,
 "load_draft_picks":lambda s: pl.DataFrame({"round":[1],"pick":[1],"position":["QB"],"team":["AAA"],"gsis_id":["00-0000001"],"pfr_player_name":["x"]}),
 "load_ff_opportunity":lambda seasons,stat_type: pl.DataFrame({"player_id":[c["gsis_id"] for c in catalog.values()],"season":[2025]*n,"week":[1]*n,**{c:[3.0]*n for c in MODELED_COMPONENTS}}),
 "load_rosters":lambda s: pl.DataFrame({"gsis_id":[c["gsis_id"] for c in catalog.values()],"team":["AAA"]*n}),
 "load_player_stats":lambda s,summary_level: pl.DataFrame({"player_id":[c["gsis_id"] for c in catalog.values()],"team":["AAA"]*n,"week":[1]*n,"targets":[4]*n,"carries":[1]*n})}
install(frames,tmp=CACHE)
def run_cli(label,argv):
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf):
        try: rc=cli.main(argv)
        except BaseException as e: rc=f"raised {type(e).__name__}: {str(e)[:90]}"
    print(label,"-> exit",rc); print("   "+"\n   ".join(buf.getvalue().strip().splitlines()))
if __name__=="__main__":
    run_cli("F3-1 online, fresh","cheatsheet espn_davis_drive --date 2026-12-26".split())
    old=time.time()-242*86400
    for p in CACHE.rglob("*.json"): os.utime(p,(old,old))
    mf=CACHE/"nflverse"/"manifest.json"; m=json.loads(mf.read_text())
    for k in m: m[k]["fetched_at"]=old
    mf.write_text(json.dumps(m))
    online["v"]=False
    def boom(*a,**k): raise httpx.ConnectError("network is down (simulated)")
    nflverse._require_nflreadpy=lambda: SimpleNamespace(**{k:boom for k in frames})
    run_cli("F3-2 network down, inputs 242 days old","cheatsheet espn_davis_drive --date 2026-12-26".split())
    html=(OUT/"espn_davis_drive_2026-12-26.html").read_text()
    print("   sheet header:",re.sub("<[^>]+>","",re.search(r"<p class='sub'>Ranked.*?</p>",html,re.S).group(0))[:200])
    print("   empty-position line:",re.findall(r"No players on the board for:[^<]*",html))
    online["v"]=True; nflverse._require_nflreadpy=lambda: SimpleNamespace(**frames)
    (CACHE/"sleeper_players_nfl.json").write_text(json.dumps(catalog)[:5000])
    run_cli("F6-B truncated catalog, network up","cheatsheet espn_davis_drive --date 2026-12-26".split())
    (CACHE/"sleeper_projections_2026_WR.json").write_text(json.dumps(proj["WR"])[:300])
    run_cli("F6-C truncated WR projections, network up","cheatsheet espn_davis_drive --date 2026-12-26".split())
```

`s5_overlap.py`:

```python
from common import *
import shutil, polars as pl
from audible.snapshot import capture
out=Path("/tmp/r21086/scratch/overlap"); shutil.rmtree(out,ignore_errors=True)
class Fast:
    name="fantasypros_rankings"
    def rows(self): return [{"player_id":str(i),"rank":i,"run":"evening"} for i in range(30)]
class Slow:
    name="fantasypros_rankings"
    def rows(self):
        r=capture(Fast(),date="2027-08-02",out_dir=out)        # the evening run starts and ends meanwhile
        print("evening run (inside the slow morning call):",r.rows,"rows, skipped",r.skipped)
        return [{"player_id":str(i),"rank":i,"run":"morning"} for i in range(30)]
r=capture(Slow(),date="2027-08-02",out_dir=out)
print("morning run returns:",r.rows,"rows, skipped",r.skipped,"refused",r.refused)
df=pl.read_parquet(out/"fantasypros_rankings"/"2027-08-02.parquet")
print("the day's file now holds the",df["run"].unique().to_list(),"capture; files:",sorted(p.name for p in (out/"fantasypros_rankings").iterdir()))
```

```
evening run (inside the slow morning call): 30 rows, skipped False
morning run returns: 30 rows, skipped False refused None
the day's file now holds the ['morning'] capture; files: ['2027-08-02.parquet']
```

The polars shape check (situation 5, "Checked, holds"):

```python
import polars as pl
print(pl.__version__)
for name,rows in [('int then float',[{'a':1}]*150+[{'a':1.5}]),('None then str',[{'a':None}]*150+[{'a':'x'}]),('key appears late',[{'a':1}]*150+[{'a':1,'b':2}]),('str then int',[{'a':'x'}]*150+[{'a':3}])]:
    try: df=pl.DataFrame(rows); print(name,'->',df.schema, df.height, df.columns)
    except Exception as e: print(name,'-> raised',type(e).__name__,str(e)[:100])
print(pl.DataFrame([{'a':1}]*150+[{'a':1.5},{'a':2.7}]).tail(2)['a'].to_list())
```

```
1.42.0
int then float -> Schema({'a': Int64}) 151 ['a']
None then str -> raised ComputeError could not append value: "x" of type: str to the builder; make sure that all rows have the same schem
key appears late -> Schema({'a': Int64}) 151 ['a']
str then int -> Schema({'a': String}) 151 ['a']
[1, 2]
```
