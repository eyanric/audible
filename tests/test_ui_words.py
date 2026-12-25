"""The draft page says what the server knows (review F7, F8, F9 and F10 of
docs/reviews/draft-page-2026-12-25.md; F1 of draft-rehearsal-2026-12-25.md; F7 of
draft-sync-2026-12-25.md).

Five situations in which the page said something false:

  F9  `Marked taken: X` for a player the feed already had, and `Undone: X` when nothing was
      undone -- each planted or kept an Undo entry for a pick that was never recorded.
  F7  `updated just now` while the server had not yet reached the platform since a restart.
  F8  the pulsing NO PICKS chip in a commissioner's pause, which the server and the alert
      strip both say is not an alarm.
  F10 `Slot unresolved · board is still usable` (and "No picks yet.") with no board at all.

The browser, the cockpit boot and the page helpers are test_ui_desktop.py's, by import.
Its BOOT script is run with a few harness-only routes added (`/__feed`, `/__board`,
`/__health`, `/__reset`) so a test can move the SERVER while the page sits still; they
exist only in the child process these tests start. Clicks are real mouse coordinates.

    env AUDIBLE_UI_REQUIRED=1 .venv/bin/python -m pytest -p no:cacheprovider -rs \
        tests/test_ui_words.py
"""

from __future__ import annotations

import json
import re
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from unittest import mock

import pytest
from playwright.sync_api import Page

import test_ui_desktop as desktop
from test_ui_desktop import (  # noqa: F401
    NOT_MY_TURN_PICKS,
    Cockpit,
    _page,
    browser,
    undo_state,
)

# ---------------------------------------------------------------------------------------
# Harness routes, spliced into the child process of test_ui_desktop.BOOT. The braces are
# doubled where they would meet str.format; most lines simply avoid braces.
# ---------------------------------------------------------------------------------------
CONTROL = '''
from fastapi import Body
app = create_app(svc, warm=False)
BOARD = svc.board

def _fresh():
    svc.health.last_success = time.time()
    svc.health.last_error = None
    svc.health.poll_count = 5
    svc.health.paused = False
    svc.health.drafting_since = None
    svc.health.last_pick_change = None

@app.post("/__reset")
def reset():
    svc.board, svc.board_error = BOARD, None
    svc.session.picks, svc.session.manual_picks = [], []
    svc.session.draft_status = "drafting"
    _fresh()
    svc._invalidate()
    return dict(ok=True)

@app.post("/__feed")
def feed(ids: list[str] = Body(embed=True)):
    """The platform delivers exactly these picks, in this order; hand picks it has are dropped."""
    svc.session.picks = [
        Pick(pick_no=k, round=(k - 1) // TEAMS + 1, draft_slot=slot_of(k), player_id=pid)
        for k, pid in enumerate(ids, start=1)
    ]
    have = set(ids)
    svc.session.manual_picks = [m for m in svc.session.manual_picks if m.player_id not in have]
    svc._renumber_manual()
    svc._invalidate()
    return dict(ok=True)

@app.post("/__board")
def board(mode: str = Body(embed=True)):
    svc.board = BOARD if mode == "ready" else None
    svc.board_error = "boom" if mode == "failed" else None
    svc._invalidate()
    return dict(ok=True)

@app.post("/__health")
def health(
    first_success: bool = Body(True, embed=True),
    error: str | None = Body(None, embed=True),
    status: str = Body("drafting", embed=True),
    silence_s: float | None = Body(None, embed=True),
    paused: bool = Body(False, embed=True),
):
    """What the sync has done so far. `first_success` False is a server that was just started."""
    _fresh()
    now = time.time()
    if not first_success:
        svc.health.last_success = None
        svc.health.poll_count = 0
    svc.health.last_error = error
    svc.session.draft_status = status
    svc.health.paused = paused
    if silence_s is not None:
        svc.health.drafting_since = now - silence_s - 10
        svc.health.last_pick_change = now - silence_s
    svc._invalidate()
    return dict(ok=True)
'''

# The page's own poll tick is stopped so that a row the server no longer has stays on the
# screen -- the "stale row" the review's F9 needs. Nothing else of fetch is touched.
HOLD_JS = """
(() => {
  const realSetInterval = window.setInterval.bind(window);
  const h = window.__hold = { noTicks: false };
  window.setInterval = (fn, ms, ...a) =>
    realSetInterval(ms === 2000 ? () => { if (!h.noTicks) fn(...a); } : fn, ms, ...a);
})();
"""


def _boot_with_control(tmp, picks: int) -> Iterator[Cockpit]:
    marker = "uvicorn.run(create_app(svc, warm=False),"
    assert marker in desktop.BOOT
    patched = desktop.BOOT.replace(marker, CONTROL + "\nuvicorn.run(app,", 1)
    with mock.patch.object(desktop, "BOOT", patched):
        gen = desktop._boot(tmp, picks)
        cp = next(gen)
    try:
        yield cp
    finally:
        gen.close()


def ctl(cp: Cockpit, route: str, **body) -> None:
    req = urllib.request.Request(
        cp.url + route, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    urllib.request.urlopen(req, timeout=5).read()


def api(cp: Cockpit, path: str, player_id: str) -> dict:
    req = urllib.request.Request(
        cp.url + path, data=json.dumps({"player_id": player_id}).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    return json.loads(urllib.request.urlopen(req, timeout=5).read())


@pytest.fixture(scope="module")
def cockpit(tmp_path_factory) -> Iterator[Cockpit]:
    yield from _boot_with_control(tmp_path_factory.mktemp("ui-words"), NOT_MY_TURN_PICKS)


@dataclass
class Tab:
    page: Page
    cp: Cockpit
    console: list[str] = field(default_factory=list)


@pytest.fixture
def tab(browser, cockpit) -> Iterator[Tab]:  # noqa: F811
    ctl(cockpit, "/__reset")
    page, ctx = _page(browser, cockpit.url)
    ctx.add_init_script(HOLD_JS)
    t = Tab(page, cockpit)
    page.on("console", lambda m: t.console.append(m.text))
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function(
        "() => document.querySelectorAll('#bestBody tr.prow button.mark').length > 3",
        timeout=20_000,
    )
    try:
        yield t
    finally:
        ctx.close()


# ---------------------------------------------------------------------------------------
# helpers: real mouse coordinates, and what is on the screen
# ---------------------------------------------------------------------------------------
def click_at(page: Page, selector: str) -> None:
    box = page.locator(selector).first.bounding_box()
    assert box is not None, f"{selector} is not on the screen"
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.click(x, y)


def row_button(pid: str) -> str:
    return f'#bestBody tr.prow[data-id="{pid}"] button.mark'


def mark_by_click(t: Tab, pid: str) -> None:
    click_at(t.page, row_button(pid))
    t.page.wait_for_function(
        "id => !document.querySelector(`#bestBody tr.prow[data-id=\"${id}\"]`)",
        arg=pid, timeout=10_000,
    )


def stop_polling(t: Tab) -> None:
    t.page.evaluate("() => { window.__hold.noTicks = true; }")


def note(page: Page) -> str:
    return page.locator("#actionNote").inner_text().strip()


def wait_note_changes(page: Page, before: str) -> str:
    page.wait_for_function(
        "b => document.getElementById('actionNote').textContent.trim() !== b",
        arg=before, timeout=10_000,
    )
    return note(page)


def chip(page: Page) -> dict:
    return page.evaluate(
        """() => { const c = document.getElementById('syncChip');
                   return {text: document.getElementById('syncText').textContent.trim(),
                           cls: c.className, anim: getComputedStyle(c).animationName,
                           color: getComputedStyle(c).color}; }"""
    )


def settle(page: Page, ms: int = 2600) -> None:
    """A little over one poll: every server-side change above has reached the page."""
    page.wait_for_timeout(ms)


# =======================================================================================
# F9 -- the mark and the undo say what the server did
# =======================================================================================
def test_a_mark_of_a_player_the_feed_already_had_says_so_and_plants_no_undo(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    mark_by_click(tab, "p003")  # a real hand mistake, so there is something real to undo
    stop_polling(tab)
    ctl(cp, "/__feed", ids=["p001"])  # the feed delivers pick 1; this page does not know yet
    assert page.locator(row_button("p001")).count() == 1, "the stale row must still be shown"

    before = note(page)
    click_at(page, row_button("p001"))
    msg = wait_note_changes(page, before)

    assert "Marked taken" not in msg, msg
    assert re.search(r"already off the board", msg, re.I), msg
    assert "Player 001" in msg, msg
    assert cp.state()["undo"]["player_id"] == "p003"  # the server recorded nothing for p001
    assert undo_state(page)["label"] == "Undo: Player 003"
    done = page.evaluate("() => document.querySelectorAll('button.mark.is-done').length")
    assert done == 0, "the done style is for a pick that was recorded"

    # Undo takes back the real mistake, not a pick that never existed.
    click_at(page, "#undoBtn")
    msg = wait_note_changes(page, msg)
    assert msg == "Undone: Player 003", msg
    page.wait_for_function("() => document.getElementById('undoBtn').disabled === true")
    assert cp.state()["undo"]["available"] is False


def test_a_mark_after_the_draft_filled_up_says_the_draft_is_full(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    stop_polling(tab)
    # 128 picks, none of them p001: the draft is full and p001 is still on this page's board
    ctl(cp, "/__feed", ids=[f"p{n:03d}" for n in range(2, 130)])
    assert page.locator(row_button("p001")).count() == 1

    before = note(page)
    click_at(page, row_button("p001"))
    msg = wait_note_changes(page, before)

    assert "Marked taken" not in msg, msg
    assert re.search(r"draft is full", msg, re.I), msg
    assert not re.search(r"already off the board", msg, re.I), msg
    assert cp.state()["clock"]["complete"] is True
    assert cp.state()["undo"]["available"] is False
    assert undo_state(page)["disabled"] is True, "an Undo entry was planted for no pick"


def test_an_undo_of_a_pick_the_feed_took_over_says_he_was_picked_in_the_room(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    mark_by_click(tab, "p001")
    assert undo_state(page)["label"] == "Undo: Player 001"
    stop_polling(tab)
    ctl(cp, "/__feed", ids=["p001"])  # the room made the same pick; the feed has it now

    before = note(page)
    click_at(page, "#undoBtn")
    msg = wait_note_changes(page, before)

    assert "Undone" not in msg, msg
    assert re.search(r"picked in the room", msg, re.I), msg
    assert "Player 001" in msg, msg
    assert page.locator(row_button("p001")).count() == 0
    # the entry is gone: nothing is offered, and the server agrees there is nothing to undo
    page.wait_for_function("() => document.getElementById('undoBtn').disabled === true")
    assert undo_state(page)["label"] == "Undo"


def test_an_undo_already_done_elsewhere_says_he_is_already_back_and_offers_the_servers(
    tab: Tab,
) -> None:
    page, cp = tab.page, tab.cp
    mark_by_click(tab, "p002")
    mark_by_click(tab, "p001")
    assert undo_state(page)["label"] == "Undo: Player 001"
    stop_polling(tab)
    # another client (the MCP tool, a second tab) takes both back and makes a different pick
    api(cp, "/api/taken/undo", "p001")
    api(cp, "/api/taken/undo", "p002")
    api(cp, "/api/taken", "p003")

    before = note(page)
    click_at(page, "#undoBtn")
    msg = wait_note_changes(page, before)

    assert "Undone" not in msg, msg
    assert re.search(r"already back", msg, re.I), msg
    assert "Player 001" in msg, msg
    # what Undo offers now is the server's own, not the page's remembered Player 002
    assert undo_state(page)["label"] == "Undo: Player 003", undo_state(page)
    click_at(page, "#undoBtn")
    msg = wait_note_changes(page, msg)
    assert msg == "Undone: Player 003", msg
    assert cp.state()["undo"]["available"] is False


def test_a_real_mark_and_a_real_undo_are_worded_as_before(tab: Tab) -> None:
    """The ordinary case does not move: what the server did is what the page says."""
    page, cp = tab.page, tab.cp
    before = note(page)
    click_at(page, row_button("p001"))
    msg = wait_note_changes(page, before)
    assert msg == "Marked taken: Player 001", msg
    assert undo_state(page)["label"] == "Undo: Player 001"
    click_at(page, "#undoBtn")
    msg = wait_note_changes(page, msg)
    assert msg == "Undone: Player 001", msg
    assert page.locator(row_button("p001")).count() == 1
    assert cp.state()["undo"]["available"] is False


def test_an_answer_without_action_is_treated_as_before(tab: Tab) -> None:
    """An older server sends no `action`: the page keeps its old reading of a 200."""
    page = tab.page

    def strip_action(route):
        resp = route.fetch()
        body = resp.json()
        body.pop("action", None)
        route.fulfill(response=resp, json=body)

    page.route("**/api/taken", strip_action)
    before = note(page)
    click_at(page, row_button("p001"))
    msg = wait_note_changes(page, before)
    assert msg == "Marked taken: Player 001", msg
    assert undo_state(page)["label"] == "Undo: Player 001"


# =======================================================================================
# F7 -- a feed that has not yet succeeded is not fresh
# =======================================================================================
def test_a_feed_that_has_not_succeeded_since_the_restart_is_not_called_updated(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__feed", ids=[f"p{n:03d}" for n in range(1, 21)])  # restored from disk
    ctl(cp, "/__health", first_success=False)
    state = cp.state()["sync"]
    assert state["status"] == "starting" and state["age_s"] is None
    settle(page, 5200)  # more than two polls: the page's own count has restarted at least twice

    c = chip(page)
    assert "updated" not in c["text"].lower(), c
    assert re.search(r"waiting for the feed", c["text"], re.I), c
    assert re.search(r"picks shown are from disk", c["text"], re.I), c
    assert "warn" in c["cls"].split(), c
    assert c["anim"] in ("none", ""), "a warning, not the pulsing alarm"


def test_with_no_picks_the_starting_chip_does_not_claim_picks_from_disk(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__health", first_success=False)
    settle(page)
    c = chip(page)
    assert re.search(r"waiting for the feed", c["text"], re.I), c
    assert "disk" not in c["text"].lower(), c
    assert "updated" not in c["text"].lower(), c
    assert "warn" in c["cls"].split(), c


def test_after_the_first_success_the_chip_is_as_before(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__health", first_success=False)
    settle(page)
    ctl(cp, "/__health", first_success=True)
    settle(page)
    c = chip(page)
    assert re.match(r"updated ", c["text"]), c
    assert c["cls"].strip() == "", c


def test_a_first_poll_that_fails_is_as_before(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__health", first_success=False, error="boom")
    settle(page)
    c = chip(page)
    assert c["text"].startswith("Feed failing"), c
    assert "bad" in c["cls"].split(), c


# =======================================================================================
# F8 -- a pause is not the NO PICKS alarm
# =======================================================================================
def test_a_commissioner_pause_shows_the_silence_as_plain_text_not_the_alarm(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__feed", ids=[f"p{n:03d}" for n in range(1, 21)])
    ctl(cp, "/__health", status="paused", paused=True, silence_s=300)
    sync = cp.state()["sync"]
    assert sync["picks_stale"] is False and sync["picks_silent_s"] >= 300
    settle(page)

    c = chip(page)
    assert "dead" not in c["cls"].split(), c
    assert "NO PICKS" not in c["text"], c
    assert c["anim"] in ("none", ""), "nothing pulses in a pause"
    assert re.search(r"paused", c["text"], re.I), c
    assert re.search(r"5m 0\d", c["text"]), f"the silence is still shown: {c}"
    assert page.locator("#alert").is_hidden(), "the alert strip says no alarm"


def test_a_silent_feed_in_a_running_draft_is_still_the_alarm(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__feed", ids=[f"p{n:03d}" for n in range(1, 21)])
    ctl(cp, "/__health", status="drafting", silence_s=300)
    assert cp.state()["sync"]["picks_stale"] is True
    settle(page)

    c = chip(page)
    assert "dead" in c["cls"].split(), c
    assert c["text"].startswith("NO PICKS"), c
    assert c["anim"] == "deadPulse", c
    assert page.locator("#alert").is_visible()


# =======================================================================================
# F10 -- no usable board
# =======================================================================================
def header(page: Page) -> dict:
    return page.evaluate(
        """() => ({
          word: document.getElementById('clockWord').textContent.trim(),
          wordHidden: document.getElementById('clockWord').hidden,
          sub: document.getElementById('clockSub').textContent.trim(),
          roster: document.getElementById('rosterCalm').hidden
                    ? null : document.getElementById('rosterCalm').textContent.trim(),
          picks: document.getElementById('picksCalm').hidden
                    ? null : document.getElementById('picksCalm').textContent.trim(),
          counts: document.getElementById('countsEmpty').hidden
                    ? null : document.getElementById('countsEmpty').textContent.trim(),
          slot: document.getElementById('slotLine').textContent.trim(),
          notReady: !document.getElementById('notReady').hidden,
        })"""
    )


@pytest.mark.parametrize(
    ("mode", "word"),
    [("failed", r"board failed"), ("building", r"board not ready|building")],
)
def test_with_no_usable_board_the_header_and_the_columns_say_so(
    tab: Tab, mode: str, word: str
) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__feed", ids=[f"p{n:03d}" for n in range(1, 21)])  # the session holds 20 picks
    ctl(cp, "/__board", mode=mode)
    page.wait_for_function("() => !document.getElementById('notReady').hidden", timeout=10_000)
    h = header(page)

    assert h["word"] != "Slot unresolved", h
    assert "board is still usable" not in h["sub"], h
    assert not h["wordHidden"] and re.search(word, h["word"], re.I), h
    assert re.search(r"waiting for the board", h["roster"] or "", re.I), h
    assert re.search(r"waiting for the board", h["picks"] or "", re.I), h
    assert "No picks yet" not in (h["picks"] or ""), h
    assert re.search(r"waiting for the board", h["counts"] or "", re.I), h
    assert "unresolved" not in h["slot"], h
    assert "No roster yet" not in (h["roster"] or ""), h


def test_a_draft_that_really_has_no_picks_still_reads_no_picks_yet(tab: Tab) -> None:
    h = header(tab.page)
    assert not h["notReady"]
    assert h["picks"] == "No picks yet.", h
    assert h["word"] != "Slot unresolved", h


def test_the_calms_are_back_when_the_board_is_back(tab: Tab) -> None:
    page, cp = tab.page, tab.cp
    ctl(cp, "/__board", mode="failed")
    page.wait_for_function("() => !document.getElementById('notReady').hidden", timeout=10_000)
    ctl(cp, "/__board", mode="ready")
    page.wait_for_function("() => document.getElementById('notReady').hidden", timeout=10_000)
    h = header(page)
    assert h["picks"] == "No picks yet.", h
    # the word is hidden again when the clock is back (its old text may stay in the DOM)
    assert h["wordHidden"] or not re.search(r"board", h["word"], re.I), h
    assert "board is still usable" not in h["sub"] and "no clock until" not in h["sub"], h
