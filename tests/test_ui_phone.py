"""The draft page says whose row it is -- on a phone and at 1440 px -- and a draft mirrored by
hand says it has started (review F1, F4, F7 of docs/reviews/draft-page-night-2026-12-25.md).

F1  At 360, 390 and 430 px wide the player's name cell was 0 px (or 40 px) wide in every Grab now
    and Best available row: a position chip, cut-off numbers and a TAKEN button, and no name.
F4  League B mirrored by hand stays `pre_draft` on the platform for the whole draft, and the
    header, the strip and the tab title said "not started" until the last pick.
F7  At 1366 and 1440 px most names were cut ("Jahmyr G…") and a bye of week 10 to 14 was drawn as
    "W…" at every width.

HOW THESE TESTS STAY OFF THE MACHINE'S SPEED. Page time stands still (the clock is installed
and paused before the page loads, as in test_ui_pointer.py); nothing here sleeps, and nothing
fails because a poll came late. The page is loaded once per state and measured; the answers
that matter come over the real network and are waited for by what the page shows.

The boards are the pinned ones of both leagues (scripts/fixtures/qa-board-*.json). The cockpit,
page and browser helpers are test_ui_desktop.py's and test_ui_pointer.py's, by import.

    env AUDIBLE_UI_REQUIRED=1 .venv/bin/python -m pytest -p no:cacheprovider -rs \
        tests/test_ui_phone.py
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator

import pytest
from playwright.sync_api import Browser, Page

from test_ui_desktop import (  # noqa: F401
    REPO,
    SRC,
    Cockpit,
    browser,
)
from test_ui_pointer import (
    BOOT_SYNTH,
    DEADLINE_S,
    KEEP_FRESH,
    PAUSE_AFTER_S,
    T0,
    _post,
    _reset,
    _start,
    _state,
)

# One board per league: (seat, the picks that put the clock on that seat).
LEAGUES = {"espn_davis_drive": 8, "sleeper_boyfun": 5}
BOOT_BOARD = """
import sys, time
sys.path.insert(0, r"{src}"); sys.path.insert(0, r"{scripts}")
from pathlib import Path
import uvicorn
import audible.server.state as st
st._gap_cache = {{}}
st._bye_cache = {{}}
from audible.config.loader import load_all_leagues
from audible.draft.service import CockpitService
from audible.server import create_app
from qa_board_fixture import load_board, load_usage_table

LEAGUE = "{league}"
cfg = load_all_leagues()[LEAGUE]
sd = Path(r"{state}"); sd.mkdir(parents=True, exist_ok=True)
[p.unlink() for p in sd.glob("*.json")]
svc = CockpitService(cfg, state_dir=sd, slot_override={seat})
svc.board = load_board(LEAGUE)
svc.usage = load_usage_table(LEAGUE)
svc.session.draft_id = "uitest"
svc.session.rounds = cfg.draft_rounds
svc.session.draft_status = "drafting"
svc.session.slot, svc.session.slot_source = {seat}, "override"
svc.health.last_success = time.time()
""" + KEEP_FRESH + """create_app(svc, warm=False), host="127.0.0.1", port={port},
            log_level="warning")
"""

PHONE_WIDTHS = (360, 390, 430)
ACT_MIN_W, ACT_MIN_H = 84, 44  # the button's tap target on a phone
NAME_MIN_W = 110  # a phone's name cell
DESKTOP_NAME_MIN_W = 150  # at 1366 and 1440 px


# ---------------------------------------------------------------------------------------
# servers and pages
# ---------------------------------------------------------------------------------------
@pytest.fixture(scope="module", params=list(LEAGUES))
def board(request, tmp_path_factory) -> Iterator[tuple[Cockpit, str, int]]:
    """A pinned board of one league, platform `drafting`, no picks; seat as in LEAGUES."""
    league, seat = request.param, LEAGUES[request.param]
    tmp = tmp_path_factory.mktemp(f"phone-{league}")
    yield from ((cp, league, seat) for cp in _start(lambda port: BOOT_BOARD.format(
        src=SRC, scripts=REPO / "scripts", state=tmp, league=league, seat=seat, port=port)))


def at_picks(cp: Cockpit, n: int) -> None:
    """Exactly n hand picks on the server (the best player each time), through the page's own
    endpoint."""
    _reset(cp)
    for pid in [p["id"] for p in _state(cp)["best_available"][:n]]:
        _post(cp, "/api/taken", pid)


def open_page(
    chromium: Browser, cp: Cockpit, width: int, *, touch: bool = True,
    patch: Callable[[dict], None] | None = None,
) -> Page:
    """A page whose time stands still. `patch` edits /api/state on its way in (a state the
    server cannot be put in cheaply)."""
    ctx = chromium.new_context(
        viewport={"width": width, "height": 844 if touch else 900},
        has_touch=touch, is_mobile=touch)
    page = ctx.new_page()
    page.clock.install(time=T0)
    page.clock.pause_at(T0 + PAUSE_AFTER_S)
    if patch:
        def handler(route) -> None:
            body = route.fetch().json()
            patch(body)
            route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
        page.route("**/api/state*", handler)
    page.goto(cp.url, wait_until="domcontentloaded")
    page.wait_for_function(
        "() => document.querySelectorAll('#bestBody tr.prow button.mark').length > 3",
        timeout=DEADLINE_S * 1000)
    return page


def old_data(body: dict) -> None:
    """The header's longest line: `board data: 123 days old`."""
    body["data"] = {"sources": 3, "oldest_age_s": 10627200.0, "oldest_days": 123.0,
                    "stale": True, "oldest_input": "nflverse stats files"}


def finished(body: dict) -> None:
    body["clock"]["complete"] = True


# What is drawn, read off the page. A cell is "whole" when none of its content is clipped.
MEASURE = """() => {
  const R = el => el.getBoundingClientRect();
  const shown = el => getComputedStyle(el).display !== 'none';
  const clipped = el => el.scrollWidth > el.clientWidth + 0.5;
  const out = {vw: innerWidth, docW: document.documentElement.scrollWidth, lists: {}, over: []};
  const lists = [['best', '#bestBody', '#bestScroll'], ['grab', '#grabBody', '#grabScroll']];
  for (const [key, sel, scroll] of lists) {
    const rows = [...document.querySelectorAll(sel + ' tr.prow')];
    const L = {n: rows.length, heights: [...new Set(rows.map(r => Math.round(R(r).height)))],
               nameW: Math.min(...rows.map(r => R(r.querySelector('.c-name')).width)),
          ownCut: rows.filter(r => R(r.querySelector('.pname')).right
                                   > R(r.querySelector('.c-name')).right - 6 + 0.5)
                      .map(r => r.querySelector('.pname').textContent),
               btnW: Math.min(...rows.map(r => R(r.querySelector('button.mark')).width)),
               btnH: Math.min(...rows.map(r => R(r.querySelector('button.mark')).height)),
               words: [...new Set(rows.map(r =>
                 r.querySelector('button.mark').textContent.trim()))],
               clipped: []};
    for (const r of rows) {
      for (const c of ['.c-pos', '.c-cons', '.c-vorp', '.c-surv', '.c-act']) {
        const td = r.querySelector(c);
        if (shown(td) && clipped(td)) L.clipped.push(c + ':' + td.textContent.trim());
      }
      const b = r.querySelector('button.mark');
      if (clipped(b)) L.clipped.push('button:' + b.textContent.trim());
    }
    out.lists[key] = L;
    const sc = document.querySelector(scroll), t = sc.querySelector('table');
    if (sc.scrollWidth > sc.clientWidth + 0.5 || R(t).right > R(sc).right + 0.5) {
      out.over.push(key + ' ' + sc.scrollWidth + '>' + sc.clientWidth);
    }
  }
  out.heads = [...document.querySelectorAll('#bestPanel thead th.sortable')].map(th =>
    ({key: th.dataset.sort, shown: shown(th), w: R(th).width, clipped: clipped(th)}));
  const css = v => parseFloat(getComputedStyle(document.documentElement).getPropertyValue(v));
  out.rowVar = css('--grab-row-h');
  out.grabBox = R(document.getElementById('grabScroll')).height;
  out.cap = css('--grab-cap');
  return out;
}"""


def measure(page: Page) -> dict:
    return page.evaluate(MEASURE)


def check_rows(m: dict, where: str, screen: int) -> list[str]:
    """Everything F1 asks of the two lists, as a list of what is wrong. `screen` is the width
    asked for: a phone browser answers a page that is too wide by widening `innerWidth`, so
    the page's own `vw` would agree with the page whatever it did."""
    bad: list[str] = []
    if m["docW"] != screen:
        bad.append(f"{where}: the page is {m['docW']} wide on a {screen} screen")
    bad += [f"{where}: overflows its panel: {o}" for o in m["over"]]
    for key, L in m["lists"].items():
        if L["n"] == 0:
            # nobody is at risk before my own pick, so Grab now may be empty; the board is not
            if key == "best":
                bad.append(f"{where}: {key} has no rows")
            continue
        if L["nameW"] < NAME_MIN_W:
            bad.append(f"{where}: {key} name cell {L['nameW']:.0f} px < {NAME_MIN_W}")
        if L["btnW"] < ACT_MIN_W or L["btnH"] < ACT_MIN_H:
            bad.append(f"{where}: {key} button {L['btnW']:.0f}x{L['btnH']:.0f} px")
        if len(L["heights"]) != 1:
            bad.append(f"{where}: {key} rows differ in height: {L['heights']}")
        if L["clipped"]:
            bad.append(f"{where}: {key} cut off: {sorted(set(L['clipped']))[:6]}")
    return bad


# =======================================================================================
# F1. THE NAME ON A PHONE
# =======================================================================================
def test_a_phone_row_shows_the_name_and_whole_numbers(browser, board) -> None:  # noqa: F811
    """Grab now and Best available, three widths, before the draft, at pick 6 and on my own
    pick, with the longest header line. The name cell, the button, the numbers, the page."""
    cp, league, seat = board
    bad: list[str] = []
    states = {"before the draft": 0, "pick 6": 5, "my own pick": seat - 1}
    for label, n in states.items():
        at_picks(cp, n)
        page = open_page(browser, cp, PHONE_WIDTHS[0], patch=old_data)
        try:
            assert "days old" in page.inner_text("#dataAge")
            for width in PHONE_WIDTHS:  # the same page, turned: one load per state
                page.set_viewport_size({"width": width, "height": 844})
                m = measure(page)
                where = f"{league} {width}px {label}"
                bad += check_rows(m, where, width)
                want = "DRAFT HIM" if n == seat - 1 else "TAKEN"
                for key, L in m["lists"].items():
                    if L["n"] and L["words"] != [want]:
                        bad.append(f"{where}: {key} buttons say {L['words']}, not {want}")
                # the Grab now panel keeps the height it reserves, whatever the row height
                grab = m["lists"]["grab"]
                if grab["n"] and abs(m["rowVar"] - grab["heights"][0]) > 0.5:
                    bad.append(f"{where}: --grab-row-h {m['rowVar']} but a Grab row is "
                               f"{grab['heights']}")
                if grab["n"] and abs(m["grabBox"] - m["cap"] * m["rowVar"]) > 0.5:
                    bad.append(f"{where}: Grab now box {m['grabBox']} px, not "
                               f"{m['cap']} x {m['rowVar']}")
        finally:
            page.context.close()
    assert not bad, "\n".join(bad)


def test_the_phone_words_of_the_button_fit(browser, board) -> None:  # noqa: F811
    """SENDING…, DRAFTED (on my pick) and DRAFT OVER are drawn in full in a
    cell no wider than the narrowest phone gives."""
    cp, league, seat = board
    bad: list[str] = []

    at_picks(cp, seat - 1)  # my pick: a tap marks MY player
    page = open_page(browser, cp, 360)
    try:
        held: list = []
        page.route("**/api/taken", lambda route: held.append(route))
        button = page.locator("#bestBody tr.prow button.mark").first
        # below the fold of a phone: bring it between the pinned top bar and the thumb bar
        page.evaluate(
            "() => window.scrollBy(0, document.querySelector('#bestBody button.mark')"
            ".getBoundingClientRect().top - 300)")
        box = button.bounding_box()
        assert box is not None
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_function(
            "() => document.querySelector('#bestBody button.mark.is-pending')",
            timeout=DEADLINE_S * 1000)
        m = measure(page)
        sending = m["lists"]["best"]
        if "SENDING…" not in sending["words"]:
            bad.append(f"{league}: no SENDING… drawn: {sending['words']}")
        bad += check_rows(
            {**m, "lists": {"best": sending}}, f"{league} 360px SENDING…", 360)
        for route in held:
            route.continue_()
        page.wait_for_function(
            "() => document.querySelector('#bestBody button.mark.is-done')",
            timeout=DEADLINE_S * 1000)
        m = measure(page)
        if "DRAFTED" not in m["lists"]["best"]["words"]:
            bad.append(f"{league}: no DRAFTED drawn: {m['lists']['best']['words']}")
        bad += check_rows(m, f"{league} 360px DRAFTED", 360)
    finally:
        page.context.close()

    at_picks(cp, 2)
    page = open_page(browser, cp, 360, patch=finished)
    try:
        m = measure(page)
        for key, L in m["lists"].items():
            if L["n"] and L["words"] != ["DRAFT OVER"]:
                bad.append(f"{league}: {key} buttons say {L['words']}, not DRAFT OVER")
        bad += check_rows(m, f"{league} 360px DRAFT OVER", 360)
    finally:
        page.context.close()
    assert not bad, "\n".join(bad)


def test_the_phone_headers_for_rank_value_and_survival_sort(browser, board) -> None:  # noqa: F811
    """The headers stay visible, whole, and a tap on one sorts the list."""
    cp, league, _ = board
    at_picks(cp, 0)
    page = open_page(browser, cp, PHONE_WIDTHS[0], patch=old_data)
    try:
        for width in PHONE_WIDTHS:
            page.set_viewport_size({"width": width, "height": 844})
            heads = {h["key"]: h for h in measure(page)["heads"]}
            for key in ("cons", "vorp", "surv"):
                assert heads[key]["shown"] and heads[key]["w"] > 0, f"{width}: {key} hidden"
                assert not heads[key]["clipped"], f"{league} {width}: the {key} header is cut off"
            for key in ("cons", "vorp", "surv"):
                th = page.locator(f"#bestPanel thead th[data-sort='{key}']")
                # the header is below the fold of a phone: bring it under the pinned top bar
                page.evaluate(
                    "k => window.scrollBy(0, document.querySelector("
                    "`#bestPanel thead th[data-sort='${k}']`).getBoundingClientRect().top - 300)",
                    key)
                box = th.bounding_box()
                assert box is not None
                page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.wait_for_function(
                    "k => document.querySelector(`#bestPanel thead th[data-sort='${k}']`)"
                    ".getAttribute('aria-sort')", arg=key, timeout=DEADLINE_S * 1000)
                m = measure(page)  # the arrow is drawn: the sorted header is still whole
                assert not [h for h in m["heads"] if h["shown"] and h["clipped"]], (
                    f"{league} {width}: sorted by {key}, a header is cut off")
                assert m["docW"] == width, f"{league} {width}: the page widened when sorted"
    finally:
        page.context.close()


def test_the_call_the_clock_and_four_grab_rows_fit_on_a_390_by_844_screen(
    browser, board,  # noqa: F811
) -> None:
    """They do today (the fourth Grab row ends above the thumb bar); a taller row, or a taller
    header, may not push it under."""
    cp, league, _ = board
    at_picks(cp, 0)
    page = open_page(browser, cp, 390, patch=old_data)
    try:
        r = page.evaluate("""() => {
          const R = id => document.querySelector(id).getBoundingClientRect();
          const rows = document.querySelectorAll('#grabBody tr.prow');
          return {call: R('#callPanel').bottom, clock: R('#clockNum').bottom,
                  fourth: rows.length > 3 ? rows[3].getBoundingClientRect().bottom : null,
                  bar: R('#thumbBar').top, top: R('#top').bottom};
        }""")
        assert r["fourth"] is not None, f"{league}: fewer than four Grab now rows"
        assert r["top"] < r["call"] <= r["bar"], r
        assert r["clock"] <= r["top"], r
        assert r["fourth"] <= r["bar"], f"{league}: the fourth Grab row ends under the bar: {r}"
    finally:
        page.context.close()


# =======================================================================================
# F7. THE NAME AND THE BYE AT 1366 AND 1440 PX
# =======================================================================================
BYE_JS = """() => {
  const R = el => el.getBoundingClientRect();
  const rows = [...document.querySelectorAll('#bestBody tr.prow, #grabBody tr.prow')];
  const bye = rows.map(r => r.querySelector('.c-bye')).filter(td => td.textContent.trim());
  const late = bye.filter(td => /^W1[0-4]$/.test(td.textContent.trim()));
  const first = document.querySelector('#bestBody tr.prow');
  const c = s => R(first.querySelector(s));
  return {docW: document.documentElement.scrollWidth, vw: innerWidth,
          late: late.length,
          cutBye: bye.filter(td => td.scrollWidth > td.clientWidth + 0.5).map(td => td.textContent),
          nameW: Math.min(...rows.map(r => R(r.querySelector('.c-name')).width)),
          ownCut: rows.filter(r => R(r.querySelector('.pname')).right
                                   > R(r.querySelector('.c-name')).right - 6 + 0.5)
                      .map(r => r.querySelector('.pname').textContent),
          nameLeft: c('.c-name').left, rankLeft: c('.c-cons').left, posLeft: c('.c-pos').left,
          byeW: c('.c-bye').width};
}"""


def test_names_are_whole_at_1440_and_byes_of_week_10_to_14_at_every_width(
    browser, board,  # noqa: F811
) -> None:
    cp, league, _ = board
    at_picks(cp, 0)
    bad: list[str] = []
    page = open_page(browser, cp, 600, touch=False)  # one load, the window resized
    try:
        for width in (600, 1366, 1440, 1500, 1920):
            page.set_viewport_size({"width": width, "height": 900})
            m = page.evaluate(BYE_JS)
            where = f"{league} {width}px"
            if m["late"] < 3:
                bad.append(f"{where}: only {m['late']} byes of week 10-14 to look at")
            if m["cutBye"]:
                bad.append(f"{where}: byes cut off: {sorted(set(m['cutBye']))}")
            if width > 900 and m["docW"] != width:
                bad.append(f"{where}: the page is {m['docW']} wide")
            if width in (1366, 1440) and m["nameW"] < DESKTOP_NAME_MIN_W:
                bad.append(f"{where}: name cell {m['nameW']:.0f} px < {DESKTOP_NAME_MIN_W}")
            if width in (1366, 1440) and m["ownCut"]:
                bad.append(f"{where}: names cut off: {m['ownCut'][:4]} ({len(m['ownCut'])})")
            if width >= 1500:
                # the name stays pinned and the numbers stay next to it: only the bye column
                # (a few pixels) may have moved them
                if abs(m["nameW"] - 360) > 0.5:
                    bad.append(f"{where}: the pinned name cell is {m['nameW']:.0f} px, not 360")
                if m["rankLeft"] - m["nameLeft"] > 360 + 44 + 40 + 38 + 12:
                    bad.append(f"{where}: Rank is {m['rankLeft'] - m['nameLeft']:.0f} px "
                               "from the name's left edge")
                if m["posLeft"] - m["nameLeft"] != 360:
                    bad.append(f"{where}: Pos moved to {m['posLeft'] - m['nameLeft']:.0f}")
    finally:
        page.context.close()
    assert not bad, "\n".join(bad)


# =======================================================================================
# F4. A DRAFT MIRRORED BY HAND HAS STARTED WHEN A PICK IS RECORDED
# =======================================================================================
SEE = """() => ({
  pickNo: document.getElementById('pickNo').textContent.trim(),
  word: document.getElementById('clockWord').hidden ? null
        : document.getElementById('clockWord').textContent.trim(),
  num: document.getElementById('clockNum').hidden ? null
       : document.getElementById('clockNum').textContent.trim(),
  alert: document.getElementById('alert').hidden ? null
         : document.getElementById('alertTitle').textContent.trim(),
  title: document.title,
  onclock: document.getElementById('top').classList.contains('onclock'),
})"""


def test_a_hand_mirrored_draft_has_started_once_a_pick_is_recorded(
    browser, tmp_path_factory,  # noqa: F811
) -> None:
    """League B's platform status is `pre_draft` through the whole draft. Before the first pick
    the page says so; from the first pick on it shows the clock, and on my own pick the
    on-the-clock look, in the header, the strip and the tab title alike."""
    tmp = tmp_path_factory.mktemp("phone-predraft")
    for cp in _start(lambda port: BOOT_SYNTH.format(
            src=SRC, state=tmp, picks=0, port=port, status="pre_draft", index="")):
        def look(cp: Cockpit = cp) -> dict:
            page = open_page(browser, cp, 1440, touch=False)
            try:
                return page.evaluate(SEE)
            finally:
                page.context.close()

        st = cp.state()
        assert st["draft"]["started"] is False and st["draft"]["status"] == "pre_draft"

        # no pick: everything as it was
        assert look() == {
            "pickNo": "PRE-DRAFT", "word": "Draft not started", "num": None,
            "alert": "Not started", "title": "audible · pre-draft", "onclock": False}

        # three picks by hand (seat 8: the fourth is somebody else's)
        ids = [p["id"] for p in st["best_available"][:7]]
        for pid in ids[:3]:
            _post(cp, "/api/taken", pid)
        st = cp.state()
        assert st["draft"]["started"] is False and len(st["recent_picks"]) == 3
        seen = look()
        assert seen == {
            "pickNo": "PICK 4", "word": None, "num": "4", "alert": None,
            "title": "in 4 · audible", "onclock": False}, seen

        # seven picks: pick 8 is mine (and, at seat 8 of 8, pick 9 as well)
        for pid in ids[3:]:
            _post(cp, "/api/taken", pid)
        st = cp.state()
        assert st["draft"]["started"] is False and st["next_mark"]["is_mine"] is True
        seen = look()
        assert seen == {
            "pickNo": "PICK 8+9", "word": "Two picks on the clock", "num": None, "alert": None,
            "title": "●● TWO PICKS · 8+9", "onclock": True}, seen
