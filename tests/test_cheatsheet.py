from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

import pytest

from audible import cli
from audible import snapshot as snapshot_mod
from audible.adapters import cache as cache_mod
from audible.adapters import sleeper as sleeper_mod
from audible.adapters.cache import CacheEntry, FrameCache
from audible.config import LeagueConfig, load_all_leagues
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.cheatsheet import build_cheatsheet, compute_tiers, render_csv, render_html

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from qa_board_fixture import load_board  # noqa: E402


def test_compute_tiers_breaks_at_cliffs() -> None:
    # gaps: 2,2,2,24,2,2,26 -> avg ~8.6, threshold ~12 -> breaks after the 24 and 26 drops
    pts = [100, 98, 96, 94, 70, 68, 66, 40]
    assert compute_tiers(pts, gap_factor=1.4, min_gap=8, depth=48) == [1, 1, 1, 1, 2, 2, 2, 3]


def test_compute_tiers_edge_cases() -> None:
    assert compute_tiers([]) == []
    assert compute_tiers([50.0]) == [1]
    # a smooth slope with no cliff stays one tier
    assert compute_tiers([100, 99, 98, 97, 96], min_gap=8) == [1, 1, 1, 1, 1]


def _entry(pid: str, pos: str, pts: float, vrank: int, srank: int, value: int) -> DraftEntry:
    return DraftEntry(
        player_id=pid, name=f"Player {pid}", position=pos,
        eligible_positions=frozenset({pos}), team="X", model="consensus",
        points=pts, modeled_xfp=0.0, carried=0.0, consensus=pts, vorp=pts, vorp_rank=vrank,
        consensus_rank=vrank, opp_rank=vrank, deviation=False,
        scarcity=pts, scarcity_rank=srank, adp=float(vrank + value), adp_rank=vrank + value,
        value=value, flags=("opp+30",),
    )


def test_renders_csv_and_html(sleeper_config) -> None:
    board = DraftBoard(
        league_key="x",
        entries=[
            _entry("a", "QB", 300, 1, 1, +20),
            _entry("b", "QB", 260, 2, 2, -15),
            _entry("c", "RB", 280, 3, 3, +5),
        ],
    )
    cs = build_cheatsheet(board, sleeper_config, "2026-06-27")
    csv_text = render_csv(cs)
    assert "overall,pos,pos_tier,name" in csv_text
    assert "Player a" in csv_text and "TARGET" in csv_text and "REACH" in csv_text

    html_text = render_html(cs)
    assert "<table" in html_text and "Player a" in html_text and "Tier 1" in html_text


# ---------------------------------------------------------------------------------------
# Review of 2026-12-26 (docs/reviews/cheat-sheet-2026-12-26.md), findings 1, 2, 3, 7 and 11.
# Made-up players and numbers only; the pinned boards are read for counts and positions.
# ---------------------------------------------------------------------------------------
LEAGUES = load_all_leagues()
PINNED = ["espn_davis_drive", "espn_green_hope", "sleeper_boyfun"]
CHROMIUM = Path("/tools/current/bin/chromium")
DAY = 86400.0
POS_ORDER = ["QB", "RB", "WR", "TE", "K", "DEF", "DL", "LB", "DB"]


class _Page(HTMLParser):
    """The sheet's tables: heading text, and per row its class and cell texts."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[dict] = []
        self.headings: list[tuple[str, str]] = []
        self.text: list[str] = []
        self._row: dict | None = None
        self._cell: list[str] | None = None
        self._head: tuple[str, list[str]] | None = None
        self._last_h: str = ""

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        if tag == "table":
            self.tables.append({"heading": self._last_h, "rows": []})
        elif tag == "tr":
            self._row = {"cls": a.get("class") or "", "cells": []}
        elif tag in ("td", "th"):
            self._cell = []
        elif tag in ("h2", "h3"):
            self._head = (tag, [])

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row["cells"].append("".join(self._cell))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.tables[-1]["rows"].append(self._row)
            self._row = None
        elif tag in ("h2", "h3") and self._head is not None:
            self._last_h = "".join(self._head[1])
            self.headings.append((tag, self._last_h))
            self._head = None

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._cell is not None:
            self._cell.append(data)
        elif self._head is not None:
            self._head[1].append(data)


def _parse(html_text: str) -> _Page:
    p = _Page()
    p.feed(html_text)
    return p


def _position_tables(page: _Page) -> dict[str, dict]:
    """Position heading -> table, for the tables after the overall one."""
    out = {}
    for t in page.tables[1:]:
        out[t["heading"].split()[0]] = t
    return out


def _player_rows(table: dict) -> list[list[str]]:
    return [r["cells"] for r in table["rows"] if "tier" not in r["cls"] and "skip" not in r["cls"]]


def _made_up_board(
    config: LeagueConfig, counts: dict[str, int] | None = None,
    adp_override: dict[str, int | None] | None = None,
) -> DraftBoard:
    """A board over this league's positions: points fall down each list, ADP equals the
    board rank unless `adp_override` (player name -> adp_rank or None) says otherwise."""
    counts = counts or {"QB": 20, "RB": 50, "WR": 75, "TE": 20, "K": 12, "DEF": 12,
                        "DL": 30, "LB": 30, "DB": 30}
    base = {"QB": 300, "RB": 330, "WR": 360, "TE": 200, "K": 90, "DEF": 80,
            "DL": 150, "LB": 170, "DB": 130}
    rows: list[tuple[float, str, str]] = []
    for pos in POS_ORDER:
        if pos not in config.positions:
            continue
        for j in range(counts.get(pos, 0)):
            pts = base[pos] - 3.1 * j - 0.01 * j * j - 14.0 * (j // 10)  # a cliff every ten
            rows.append((pts, pos, f"{pos}{j:02d} Madeupname"))
    rows.sort(key=lambda r: (-r[0], r[1]))
    entries = []
    for rank, (pts, pos, name) in enumerate(rows, 1):
        adp_rank = (adp_override or {}).get(name, rank)
        flags = ("opp+80", "riser", "vac+15%") if rank % 3 == 0 else ("opp+12",)
        entries.append(DraftEntry(
            player_id=name, name=name, position=pos, eligible_positions=frozenset({pos}),
            team="XYZ", model="consensus", points=pts, modeled_xfp=0.0, carried=0.0,
            consensus=pts, vorp=pts - 50, vorp_rank=rank, consensus_rank=rank, opp_rank=rank,
            deviation=False, scarcity=pts, scarcity_rank=rank,
            adp=float(adp_rank) if adp_rank is not None else None, adp_rank=adp_rank,
            value=(adp_rank - rank) if adp_rank is not None else None, flags=flags,
        ))
    return DraftBoard(league_key=config.key, entries=entries)


def _counted_targets(board: DraftBoard) -> list[DraftEntry]:
    return [e for e in board.entries
            if (e.value or 0) >= 12 and e.adp_rank is not None and e.adp_rank <= 200]


# ----- finding 7: the header names the metric, never a league shape ------------------------


@pytest.mark.parametrize("key", sorted(LEAGUES))
def test_header_names_the_metric_only(key: str) -> None:
    cfg = LEAGUES[key]
    html_text = render_html(build_cheatsheet(_made_up_board(cfg), cfg, "2026-12-26"))
    sub = re.search(r"Ranked by ([^.]*)\.", html_text)
    assert sub is not None
    assert sub.group(1).strip() == "VORP"
    assert "superflex" not in html_text.lower() and "1-qb" not in html_text.lower()


def test_header_for_scarcity_is_scarcity_only() -> None:
    cfg = LEAGUES["espn_davis_drive"].model_copy(update={"value_metric": "scarcity"})
    html_text = render_html(build_cheatsheet(_made_up_board(cfg), cfg, "2026-12-26"))
    sub = re.search(r"Ranked by ([^.]*)\.", html_text)
    assert sub is not None and sub.group(1).strip() == "scarcity / VONA"


# ----- finding 11: position lists are in points order before the tiers are counted ---------


def test_scarcity_league_positions_are_in_points_order_and_tiered_on_it() -> None:
    cfg = LEAGUES["espn_davis_drive"].model_copy(update={"value_metric": "scarcity"})
    board = _made_up_board(cfg)
    # scramble the scarcity ranks so the metric order is NOT the points order
    scrambled = [
        replace(e, scarcity_rank=(i * 37) % len(board.entries) + 1)
        for i, e in enumerate(board.entries)
    ]
    cs = build_cheatsheet(DraftBoard(board.league_key, scrambled), cfg, "2026-12-26")
    for pos, tps in cs.by_position.items():
        pts = [tp.entry.points for tp in tps]
        assert all(a >= b - 1e-9 for a, b in zip(pts, pts[1:], strict=False)), pos
        assert [tp.tier for tp in tps] == compute_tiers(pts), pos
    page = _position_tables(_parse(render_html(cs)))
    for pos, tps in cs.by_position.items():
        printed = [r[0] for r in _player_rows(page[pos])]
        assert printed == [tp.entry.name for tp in tps[: len(printed)]], pos


@pytest.mark.parametrize("key", sorted(LEAGUES))
def test_vorp_leagues_keep_their_order_and_tiers(key: str) -> None:
    cfg = LEAGUES[key]
    board = _made_up_board(cfg)
    cs = build_cheatsheet(board, cfg, "2026-12-26")
    for pos, tps in cs.by_position.items():
        old = [e for e in cs.overall if e.position == pos]  # today's order: overall filtered
        assert len(old) == len(tps)
        assert all(abs(a.points - b.entry.points) < 1e-9 for a, b in zip(old, tps, strict=True))
        assert [tp.tier for tp in tps] == compute_tiers([e.points for e in old])


@pytest.mark.parametrize("key", PINNED)
def test_pinned_boards_keep_their_order_and_tiers(key: str) -> None:
    cfg = LEAGUES[key]
    board = load_board(key)
    cs = build_cheatsheet(board, cfg, "2026-12-26")
    for pos, tps in cs.by_position.items():
        old = [e for e in cs.overall if e.position == pos]
        assert all(abs(a.points - b.entry.points) < 1e-9 for a, b in zip(old, tps, strict=True))
        assert [tp.tier for tp in tps] == compute_tiers([e.points for e in old])


# ----- finding 2: the page holds the whole draft and every counted target -------------------


def _page_players(page: _Page) -> set[tuple[str, str]]:
    """(position heading, name) of every player row in the position tables."""
    return {(pos, r[0]) for pos, t in _position_tables(page).items() for r in _player_rows(t)}


def _expected_on_page(cs, board: DraftBoard, cfg: LeagueConfig) -> set[tuple[str, str]]:
    draft = cfg.num_teams * cfg.draft_rounds if cfg.draft_rounds else None
    need = {(e.position, e.name) for e in _counted_targets(board)}
    if draft is not None:
        need |= {(e.position, e.name) for e in board.entries
                 if e.adp_rank is not None and e.adp_rank <= draft}
    return need


def _deep_board(cfg: LeagueConfig) -> DraftBoard:
    """WRs 41..47 are inside a 128-pick draft; WR70 is a counted target past it, WR74 would be
    one but for ADP rank 201, WR65 has no ADP, WR62 sits just outside an 8-team draft."""
    return _made_up_board(cfg, adp_override={
        "WR70 Madeupname": 199, "WR74 Madeupname": 201,
        "WR65 Madeupname": None, "WR62 Madeupname": 129,
    })


@pytest.mark.parametrize("key", ["espn_davis_drive", "espn_green_hope", "espn_danger_zone"])
def test_every_draft_player_and_counted_target_is_on_the_page(key: str) -> None:
    cfg = LEAGUES[key]
    board = _deep_board(cfg)
    cs = build_cheatsheet(board, cfg, "2026-12-26")
    page = _parse(render_html(cs))
    on_page = _page_players(page) | {
        (e.position, e.name) for e in cs.overall[:80]}
    missing = _expected_on_page(cs, board, cfg) - on_page
    assert not missing, sorted(missing)[:8]
    # a counted target below the draft is there; a player with no ADP or ADP past 200 is not
    assert ("WR", "WR70 Madeupname") in on_page
    assert ("WR", "WR74 Madeupname") not in _page_players(page)
    assert ("WR", "WR65 Madeupname") not in _page_players(page)


@pytest.mark.parametrize("key", PINNED)
def test_pinned_boards_page_holds_every_counted_target_and_draft_pick(key: str) -> None:
    cfg = LEAGUES[key]
    board = load_board(key)
    cs = build_cheatsheet(board, cfg, "2026-12-26")
    page = _parse(render_html(cs))
    first80 = {(e.position, e.name) for e in cs.overall[:80]}
    missing = _expected_on_page(cs, board, cfg) - _page_players(page) - first80
    assert not missing, sorted(missing)[:8]


def test_without_draft_rounds_only_the_target_rule_adds_rows() -> None:
    cfg = LEAGUES["espn_davis_drive"].model_copy(update={"draft_rounds": None})
    board = _deep_board(cfg)
    page = _parse(render_html(build_cheatsheet(board, cfg, "2026-12-26")))
    shown = _page_players(page)
    assert ("WR", "WR70 Madeupname") in shown  # counted target
    # inside a 128-pick draft but neither first 40 of WR nor a target: not added
    assert ("WR", "WR44 Madeupname") not in shown


def test_skipped_players_are_counted_in_a_row_and_in_the_heading() -> None:
    cfg = LEAGUES["espn_davis_drive"]
    board = _deep_board(cfg)
    cs = build_cheatsheet(board, cfg, "2026-12-26")
    page = _parse(render_html(cs))
    for pos, tps in cs.by_position.items():
        table = _position_tables(page)[pos]
        shown = len(_player_rows(table))
        m = re.search(r"(\d+) of (\d+)", table["heading"])
        assert m, table["heading"]
        assert (int(m.group(1)), int(m.group(2))) == (shown, len(tps))
        skipped = sum(
            int(re.search(r"(\d+) players? not shown", r["cells"][0]).group(1))  # type: ignore[union-attr]
            for r in table["rows"] if "not shown" in r["cells"][0]
        )
        assert skipped == len(tps) - shown, pos
    over = page.tables[0]
    m = re.search(r"(\d+) of (\d+)", over["heading"])
    assert m and (int(m.group(1)), int(m.group(2))) == (80, len(cs.overall))


def test_header_prints_the_command_count_in_the_commands_words() -> None:
    cfg = LEAGUES["espn_davis_drive"]
    board = _deep_board(cfg)
    html_text = render_html(build_cheatsheet(board, cfg, "2026-12-26"))
    drafted = [e for e in board.entries if e.adp_rank is not None and e.adp_rank <= 200]
    n = len(_counted_targets(board))
    assert f"{n} targets within ADP top-200 (of {len(drafted)} drafted-range players)" in html_text


def test_tier_bar_is_in_the_tables_of_extra_players() -> None:
    cfg = LEAGUES["espn_davis_drive"]
    page = _parse(render_html(build_cheatsheet(_deep_board(cfg), cfg, "2026-12-26")))
    for t in _position_tables(page).values():
        assert not t["rows"] or "tier" in t["rows"][0]["cls"]


# ----- finding 3: the age of the inputs and the empty positions ----------------------------


@pytest.fixture
def cache_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "cache"
    monkeypatch.setattr(cache_mod, "DEFAULT_CACHE_DIR", root)
    from audible.server import state as state_mod

    getattr(state_mod, "_MISSING_LOGGED", set()).clear()
    return root


def _age_file(root: Path, key: str, age_days: float) -> None:
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{key}.json"
    path.write_text("{}", encoding="utf-8")
    then = time.time() - age_days * DAY
    os.utime(path, (then, then))


def _fill_inputs(root: Path, cfg: LeagueConfig, *, nfl_days: float, sleeper_days: float) -> None:
    _age_file(root, sleeper_mod.PLAYERS_CACHE_KEY, sleeper_days)
    for pos in sorted(cfg.positions):
        _age_file(root, sleeper_mod.projection_key(cfg.season, pos), sleeper_days)
    now = time.time()
    FrameCache(root)._write_manifest(  # noqa: SLF001 -- a manifest without parquet is enough
        {"k0": CacheEntry("k0", "test", now - nfl_days * DAY, "", 1)}
    )


def _run_cheatsheet(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    board: DraftBoard, key: str = "espn_davis_drive",
) -> tuple[str, str]:
    import audible.draft as draft_pkg

    monkeypatch.setattr(snapshot_mod, "SNAPSHOTS_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(draft_pkg, "build_board", lambda cfg: board)
    assert cli.main(["cheatsheet", key, "--date", "2026-12-26"]) == 0
    out = capsys.readouterr().out
    html_text = (tmp_path / "cheatsheets" / f"{key}_2026-12-26.html").read_text(encoding="utf-8")
    return out, html_text


def test_page_and_output_say_how_old_the_inputs_are(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    cache_root: Path,
) -> None:
    cfg = LEAGUES["espn_davis_drive"]
    _fill_inputs(cache_root, cfg, nfl_days=3.0, sleeper_days=242.0)
    out, html_text = _run_cheatsheet(capsys, monkeypatch, tmp_path, _made_up_board(cfg))
    assert "242.0 days old" in out
    assert "242.0 days old" in html_text
    assert re.search(r"Generated 2026-12-26[^<]*242\.0 days old", html_text)


def test_age_is_unknown_when_no_input_file_is_there(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    cache_root: Path,
) -> None:
    cfg = LEAGUES["espn_davis_drive"]
    out, html_text = _run_cheatsheet(capsys, monkeypatch, tmp_path, _made_up_board(cfg))
    assert re.search(r"\bunknown\b", out)
    assert re.search(r"Generated 2026-12-26[^<]*\bunknown\b", html_text)
    assert "days old" not in html_text


def test_a_league_position_with_no_player_is_named(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    cache_root: Path,
) -> None:
    cfg = LEAGUES["espn_davis_drive"]
    board = _made_up_board(cfg, counts={"QB": 20, "RB": 40, "WR": 50, "TE": 20})  # no K, DEF
    out, html_text = _run_cheatsheet(capsys, monkeypatch, tmp_path, board)
    assert "No players on the board for: K, DEF" in html_text
    assert "No players on the board for: K, DEF" in out


def test_pinned_boyfun_board_names_its_missing_position() -> None:
    cfg = LEAGUES["sleeper_boyfun"]
    html_text = render_html(build_cheatsheet(load_board("sleeper_boyfun"), cfg, "2026-12-26"))
    assert "No players on the board for: DEF" in html_text


# ----- finding 1: the printed layout --------------------------------------------------------


@pytest.fixture(scope="module")
def chromium() -> Iterator:
    pw_mod = pytest.importorskip("playwright.sync_api")
    with pw_mod.sync_playwright() as pw:
        try:
            if CHROMIUM.exists():
                b = pw.chromium.launch(executable_path=str(CHROMIUM), args=["--no-sandbox"])
            else:
                b = pw.chromium.launch()
        except Exception as exc:  # neither browser starts: the only skip, whatever UI_REQUIRED
            pytest.skip(f"no Chromium could be started: {exc}")
        try:
            yield b
        finally:
            b.close()


def _board_for_layout(key: str) -> tuple[LeagueConfig, DraftBoard]:
    cfg = LEAGUES[key]
    return cfg, (load_board(key) if key in PINNED else _made_up_board(cfg))


LAYOUT_BOARDS = [*PINNED, "espn_danger_zone"]

MEASURE = """() => {
  const tol = 0.5, bad = [];
  const vw = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > vw)
    bad.push('page scrolls: ' + document.documentElement.scrollWidth + ' > ' + vw);
  document.querySelectorAll('.pos').forEach(p => {
    const pr = p.getBoundingClientRect();
    const t = p.querySelector('table').getBoundingClientRect();
    if (t.right > pr.right + tol)
      bad.push('table past its column: ' + p.querySelector('h3').textContent
               + ' ' + Math.round(t.right) + ' > ' + Math.round(pr.right));
  });
  document.querySelectorAll('table').forEach(t => {
    if (t.getBoundingClientRect().right > vw + tol) bad.push('table past the page');
  });
  let cells = 0;
  document.querySelectorAll('td,th').forEach(td => {
    cells++;
    const r = document.createRange(); r.selectNodeContents(td);
    const edge = td.getBoundingClientRect().right;
    for (const q of r.getClientRects())
      if (q.width > 0 && q.right > edge + tol) {
        bad.push('text past its cell: ' + td.textContent.slice(0, 30)
                 + ' ' + Math.round(q.right) + ' > ' + Math.round(edge));
        break;
      }
  });
  return {bad, cells};
}"""


def _open(browser, html_text: str, width: int, media: str):
    page = browser.new_page(viewport={"width": width, "height": 1000})
    page.emulate_media(media=media)
    page.set_content(html_text)
    return page


@pytest.mark.parametrize("width", [816, 740])
@pytest.mark.parametrize("key", LAYOUT_BOARDS)
def test_print_nothing_runs_off_its_column_or_the_page(chromium, key: str, width: int) -> None:
    cfg, board = _board_for_layout(key)
    page = _open(chromium, render_html(build_cheatsheet(board, cfg, "2026-12-26")), width, "print")
    try:
        res = page.evaluate(MEASURE)
    finally:
        page.close()
    assert res["cells"] > 100
    assert res["bad"][:5] == []


@pytest.mark.parametrize("key", LAYOUT_BOARDS)
def test_print_rows_stay_whole_and_only_names_and_flags_wrap(chromium, key: str) -> None:
    cfg, board = _board_for_layout(key)
    page = _open(chromium, render_html(build_cheatsheet(board, cfg, "2026-12-26")), 740, "print")
    try:
        res = page.evaluate("""() => {
          const bad = [];
          document.querySelectorAll('tr').forEach(tr => {
            if (getComputedStyle(tr).breakInside !== 'avoid') bad.push('row may break');
          });
          document.querySelectorAll('h3,.tier').forEach(e => {
            if (getComputedStyle(e).breakAfter !== 'avoid') bad.push('heading/tier may strand');
          });
          document.querySelectorAll('.pos').forEach(p => {
            if (getComputedStyle(p).breakInside === 'avoid') bad.push('position may not break');
          });
          document.querySelectorAll('.pos tr:not(.tier):not(.skip) td').forEach(td => {
            const ws = getComputedStyle(td).whiteSpace;
            const wraps = ws === 'normal';
            const mayWrap = td === td.parentElement.firstElementChild
              || td.classList.contains('flag');
            if (wraps !== mayWrap) bad.push('wrap rule: ' + td.className + ' ' + ws);
          });
          return bad.slice(0, 5);
        }""")
    finally:
        page.close()
    assert res == []


@pytest.mark.parametrize("key", LAYOUT_BOARDS)
def test_print_is_at_most_five_letter_pages(chromium, key: str) -> None:
    cfg, board = _board_for_layout(key)
    page = _open(chromium, render_html(build_cheatsheet(board, cfg, "2026-12-26")), 816, "print")
    try:
        margin = {"top": "0.4in", "bottom": "0.4in", "left": "0.4in", "right": "0.4in"}
        pdf = page.pdf(format="Letter", margin=margin, print_background=True)
    finally:
        page.close()
    counts = re.findall(rb"/Count (\d+)", pdf)
    assert counts, "no page tree in the PDF"
    assert int(max(counts, key=int)) <= 5


@pytest.mark.parametrize("media", ["print", "screen"])
@pytest.mark.parametrize("key", ["espn_davis_drive", "espn_danger_zone"])
def test_every_tier_bar_is_dark_in_print_and_on_screen(chromium, key: str, media: str) -> None:
    cfg, board = _board_for_layout(key)
    page = _open(chromium, render_html(build_cheatsheet(board, cfg, "2026-12-26")), 1280, media)
    try:
        res = page.evaluate("""() => {
          const bars = [...document.querySelectorAll('tr.tier')];
          const even = bars.filter(tr => [...tr.parentElement.children].indexOf(tr) % 2 === 1);
          return {n: bars.length, even: even.length,
                  colors: [...new Set(bars.map(tr => getComputedStyle(tr).backgroundColor))],
                  cells: [...new Set(bars.map(
                    tr => getComputedStyle(tr.firstElementChild).color))]};
        }""")
    finally:
        page.close()
    assert res["n"] > 0 and res["even"] > 0  # the bars an even-row stripe used to paint over
    assert res["colors"] == ["rgb(51, 51, 51)"]
    assert res["cells"] == ["rgb(255, 255, 255)"]


def test_command_and_page_count_targets_with_one_rule(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    cache_root: Path,
) -> None:
    cfg = LEAGUES["espn_davis_drive"]
    board = _deep_board(cfg)
    out, html_text = _run_cheatsheet(capsys, monkeypatch, tmp_path, board)
    drafted = [e for e in board.entries if e.adp_rank is not None and e.adp_rank <= 200]
    line = f"{len(_counted_targets(board))} targets within ADP top-200 " \
           f"(of {len(drafted)} drafted-range players)"
    assert line in out and line in html_text


def test_the_module_reads_no_files_and_not_the_server() -> None:
    src = (REPO / "src" / "audible" / "draft" / "cheatsheet.py").read_text(encoding="utf-8")
    assert "server" not in re.sub(r"^\s*#.*$", "", src, flags=re.M).split('"""', 2)[2]
