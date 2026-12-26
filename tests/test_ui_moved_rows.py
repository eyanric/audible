"""No clicks on rows that moved (review docs/reviews/draft-page-night-2026-12-25.md, F2, F6, F8).

F2  The feed brings a pick between aiming and clicking, the list moves up, and the click marks
    the player who slid under the pointer. A press (mouse or touch) on a row's button, or a
    double click on a row, now marks nobody when a poll's answer put another player at that
    place in the 700 ms before the press.
F6  `Your team` draws starters only: a BENCH part now shows my other picks in pick order.
F8  Notes that outlive their cause: a failed or given-up note goes when a later good answer
    shows the cause is over (not before 3 s of page time); Grab now has its own words on a
    finished draft; after the last pick Undo is live only while the server has something to undo.

HOW THESE TESTS STAY OFF THE MACHINE'S SPEED. As in test_ui_pointer.py the page's clock is
installed and paused before the page loads and only the test moves it (`run`). A poll's answer
comes over the real network, so a test says which answer it waits for (`poll`) and never
sleeps. The room is a cockpit with two harness-only routes: `/__ctl/reset` puts the feed back
to its first N picks and `/__ctl/feed` is a pick the feed brings (the same call the poll loop
makes), so the page sees exactly what it sees on draft night.

    env AUDIBLE_UI_REQUIRED=1 .venv/bin/python -m pytest -p no:cacheprovider -rs \
        tests/test_ui_moved_rows.py
"""

from __future__ import annotations

import urllib.parse
import urllib.request
from collections.abc import Iterator

import pytest

from test_ui_desktop import (  # noqa: F401
    BOOT,
    REPO,
    SRC,
    Cockpit,
    browser,
)
from test_ui_pointer import (  # noqa: F401
    FREEZE_MS,
    KEEP_FRESH,
    LOG_JS,
    Ui,
    _post,
    _start,
    _state,
)

POLL_MS = 2000  # the page's own number
D1440 = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}

# The poll loop's own pick, and the way back to a known draft. Braces are doubled: BOOT is
# a `str.format` template.
CTL = """
app = create_app(svc, warm=False)
ALL = [Pick(pick_no=n, round=(n - 1) // TEAMS + 1, draft_slot=slot_of(n), player_id="p%03d" % n)
       for n in range(1, 129)]

@app.post("/__ctl/reset")
def _ctl_reset(n: int):
    with svc._lock:
        svc.session.picks = ALL[:n]
        svc.session.manual_picks = []
        svc.session.manual_superseded = []
        svc.session.manual_contradictions = {{}}
        svc._invalidate()
    return {{"picks": n}}

@app.post("/__ctl/feed")
def _ctl_feed(pid: str):
    with svc._lock:
        n = len(svc.session.picks) + 1
        svc.session.picks = svc.session.picks + [Pick(
            pick_no=n, round=(n - 1) // TEAMS + 1, draft_slot=slot_of(n), player_id=pid)]
        svc._reconcile_manual()
        svc._invalidate()
    return {{"picks": n}}

"""
BOOT_ROOM = BOOT.replace("uvicorn.run(create_app(svc, warm=False),", CTL + KEEP_FRESH + "app,", 1)

# Counts the /api/state answers the page has applied: it patches `Response.json`, so the count
# goes up before the page's own `.then` runs, and a test's next call sees the page after it.
COUNT_JS = """
(() => {
  const real = Response.prototype.json;
  window.__answers = 0;
  Response.prototype.json = function () {
    return real.call(this).then(v => {
      if (this.url.endsWith('/api/state')) window.__answers += 1;
      return v;
    });
  };
})();
"""


@pytest.fixture(scope="module")
def room(tmp_path_factory) -> Iterator[Cockpit]:
    """The synthetic 200-player board, seat 8 of 8, 96 picks fed (twelve of them mine)."""
    tmp = tmp_path_factory.mktemp("moved-room")
    yield from _start(lambda port: BOOT_ROOM.format(
        src=SRC, state=tmp, picks=96, port=port, status="drafting", index=""))


def ctl(cp: Cockpit, what: str, **query: object) -> None:
    url = f"{cp.url}/__ctl/{what}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(url, data=b"", method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()


def start_draft(cp: Cockpit, picks: int = 96) -> None:
    ctl(cp, "reset", n=picks)


class Page(Ui):
    """A `Ui` with a viewport of its own, optionally touch, that counts applied answers."""

    def __init__(self, browser, cp: Cockpit, viewport=D1440, touch: bool = False) -> None:  # noqa: F811
        self.cp = cp
        self.ctx = browser.new_context(
            viewport=viewport, has_touch=touch, is_mobile=touch, device_scale_factor=1)
        self.page = self.ctx.new_page()
        self.held: list = []
        self.page.add_init_script(LOG_JS)
        self.page.add_init_script(COUNT_JS)
        self.page.clock.install(time=1_800_000_000)
        self.page.clock.pause_at(1_800_000_000 + 600)

    def soon(self, expr: str) -> None:
        """A page's state that an applied answer has already made true: a short bound, because
        a wait that is not satisfied means the page is wrong, not slow."""
        self.page.wait_for_function(expr, timeout=3000)

    def answers(self) -> int:
        return self.page.evaluate("() => window.__answers")

    def poll(self) -> None:
        """One tick of the page's poll, and wait until its answer has been applied."""
        before = self.answers()
        self.run(POLL_MS)
        self.until("a poll's answer", lambda: self.answers() > before)

    def under(self, at: tuple[float, float]) -> str | None:
        """Who is drawn at this place on the screen."""
        return self.page.evaluate(
            """([x, y]) => { const el = document.elementFromPoint(x, y);
                             const tr = el && el.closest('tr.prow');
                             return tr ? tr.dataset.id : null; }""", list(at))

    def tap(self, at: tuple[float, float]) -> None:
        self.page.touchscreen.tap(*at)

    def grab_words(self) -> str:
        return self.page.evaluate("() => document.getElementById('grabEmpty').innerText")

    def undo_state(self) -> tuple[bool, str]:
        live, label = self.page.evaluate(
            "() => { const b = document.getElementById('undoBtn');"
            " return [!b.disabled, b.textContent.trim()]; }")
        return live, label

    def pick_no(self) -> str:
        return self.page.evaluate("() => document.getElementById('pickNo').textContent")


@pytest.fixture
def ui(browser, room) -> Iterator[Page]:  # noqa: F811
    start_draft(room)
    _reset_hand(room)
    p = Page(browser, room)
    p.open()
    try:
        yield p
    finally:
        p.close()


@pytest.fixture
def touch_ui(browser, room) -> Iterator[Page]:  # noqa: F811
    start_draft(room)
    p = Page(browser, room, touch=True)
    p.open()
    try:
        yield p
    finally:
        p.close()


def _reset_hand(cp: Cockpit) -> None:
    """`start_draft` clears the hand picks too; this is for a server that was left dirty."""
    undo = _state(cp).get("undo") or {}
    assert undo.get("available") is not True, "hand picks left over from an earlier test"


def slid(p: Page, room: Cockpit, row: int = 2) -> tuple[list[str], tuple[float, float]]:
    """The pointer rests on `row`'s button; the feed takes the player at the top; the page's
    poll answers and redraws. Returns the ids as they were and the place of the pointer."""
    ids = p.ids()
    at = p.spot(ids[row])
    p.page.mouse.move(*at)
    ctl(room, "feed", pid=ids[0])
    p.poll()
    assert p.ids()[0] == ids[1], "precondition: the list moved up by one"
    assert p.under(at) == ids[row + 1], "precondition: another player is under the pointer"
    return ids, at


MOVED_WORDS = ("moved", "click again")


def said_moved(p: Page) -> bool:
    note = p.note().lower()
    return all(w in note for w in MOVED_WORDS)


# =======================================================================================
# F2. NO CLICKS ON ROWS THAT MOVED
# =======================================================================================
def test_a_mouse_press_on_the_button_of_a_row_that_slid_marks_nobody(ui: Page, room) -> None:
    ids, at = slid(ui, room)
    ui.click(at)
    assert ui.marked_ids() == [], f"the press marked {ui.marked_ids()}, aimed at {ids[2]}"
    assert said_moved(ui), ui.note()
    assert ids[3] in {p["id"] for p in _state(room)["best_available"]}


def test_a_touch_press_on_the_button_of_a_row_that_slid_marks_nobody(touch_ui: Page, room) -> None:
    p = touch_ui
    ids = p.ids()
    at = p.spot(ids[2])
    ctl(room, "feed", pid=ids[0])
    p.poll()
    assert p.under(at) == ids[3]
    p.tap(at)
    assert p.marked_ids() == [], f"the tap marked {p.marked_ids()}, aimed at {ids[2]}"
    assert said_moved(p), p.note()


def test_a_double_click_on_a_row_that_slid_marks_nobody(ui: Page, room) -> None:
    ids, at = slid(ui, room)
    ui.page.mouse.dblclick(*ui.spot(ids[3], part=".pname"))
    assert ui.marked_ids() == []
    assert said_moved(ui), ui.note()


@pytest.mark.parametrize("gap, held", [(0, True), (650, True), (750, False)])
def test_the_press_is_judged_by_the_700_ms_before_it(ui: Page, room, gap: int, held: bool) -> None:
    ids, at = slid(ui, room)
    ui.run(gap)
    ui.click(at)
    assert ui.marked_ids() == ([] if held else [ids[3]])


def test_a_press_on_the_same_player_as_before_marks_at_once(ui: Page, room) -> None:
    ids = ui.ids()
    at = ui.spot(ids[1])
    ui.page.mouse.move(*at)
    ctl(room, "feed", pid=ids[5])  # below the pointer: nobody moves at its place
    ui.poll()
    assert ids[5] not in ui.ids() and ui.under(at) == ids[1]
    ui.click(at)
    assert ui.marked_ids() == [ids[1]]


def test_a_second_press_within_500_ms_of_a_held_one_is_held_too(ui: Page, room) -> None:
    ids, at = slid(ui, room)
    ui.click(at)
    ui.run(300)
    ui.click(at)
    assert ui.marked_ids() == [], "the second half of a double click marked"
    ui.run(700)  # no redraw since: the list stands where it stands
    ui.click(at)
    assert ui.marked_ids() == [ids[3]]


def test_a_press_after_500_ms_marks_even_inside_the_700_ms(ui: Page, room) -> None:
    ids, at = slid(ui, room)
    ui.click(at)
    assert ui.marked_ids() == []
    ui.run(550)  # 550 ms after the held press; the poll's redraw is 550 ms old
    ui.click(at)
    assert ui.marked_ids() == [ids[3]]


def test_a_held_press_leaves_no_highlight_for_t_or_enter(ui: Page, room) -> None:
    ids, at = slid(ui, room)
    ui.click(at)
    assert ui.marked_ids() == []
    sel = ui.selected()
    assert sel is None, f"the highlight is on {sel}"
    ui.page.keyboard.press("t")
    ui.page.keyboard.press("Enter")
    assert ui.marked_ids() == [], "a key after the held press marked somebody"
    ui.poll()  # the next redraw does not bring the highlight back to him either
    ui.page.keyboard.press("t")
    assert ui.marked_ids() == []


def test_a_redraw_the_user_caused_does_not_count(ui: Page, room) -> None:
    ids, at = slid(ui, room)
    ui.page.locator("#bestPanel thead th.sortable").first.click()  # a sort: the user's redraw
    who = ui.under(at)
    assert who is not None
    ui.click(at)
    assert ui.marked_ids() == [who]


def test_the_redraw_that_ends_the_freeze_does_not_count(ui: Page, room) -> None:
    ids = ui.ids()
    names = ui.names()
    ctl(room, "feed", pid=ids[1])  # the answer to the mark carries this pick as well
    ui.click_then_answered(ids[0], names[0])
    ui.run(FREEZE_MS)  # the freeze ends: the rows slide, by the user's own click
    at = ui.spot(ids[2])
    assert ui.ids()[0] == ids[2]
    ui.click(at)
    assert ui.marked_ids() == [ids[0], ids[2]]


def test_a_scroll_is_not_a_move(ui: Page) -> None:
    ui.page.evaluate("() => { document.getElementById('bestScroll').scrollTop = 132; }")
    ui.page.wait_for_timeout(100)
    ui.poll()  # a redraw of the same list, after the user's own scroll
    row = ui.page.evaluate(
        """() => { const sc = document.getElementById('bestScroll').getBoundingClientRect();
                   const tr = [...document.querySelectorAll('#bestBody tr.prow')]
                     .find(r => r.getBoundingClientRect().top >= sc.top + 60);
                   return tr.dataset.id; }""")
    at = ui.spot(row)
    assert ui.under(at) == row, "precondition: the row is on the screen"
    ui.click(at)
    assert ui.marked_ids() == [row]


@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_a_key_on_a_focused_button_is_not_held_back(ui: Page, room, key: str) -> None:
    ids, at = slid(ui, room)
    ui.page.locator(f"#bestBody tr[data-id='{ids[3]}'] button.mark").focus()
    ui.page.keyboard.press(key)
    assert ui.marked_ids() == [ids[3]]


# =======================================================================================
# F6. THE BENCH
# =======================================================================================
BENCH_JS = """() => {
  const box = document.getElementById('benchBox');
  if (!box || box.hidden) return null;
  return {
    title: box.querySelector('.bench-title').textContent.trim(),
    rows: [...box.querySelectorAll('.bench-row')].map(r =>
      [r.querySelector('.bench-name').textContent.trim(),
       r.querySelector('.chip').textContent.trim()]),
  };
}"""


def test_the_bench_is_drawn_under_the_starting_slots_in_pick_order(ui: Page, room) -> None:
    want = [[p["name"], p["position"]] for p in _state(room)["roster"]["bench"]]
    assert len(want) >= 3, "precondition: the room has a bench"
    got = ui.page.evaluate(BENCH_JS)
    assert got is not None, "no BENCH part"
    assert got["title"].upper().startswith("BENCH")
    assert got["rows"] == want
    below = ui.page.evaluate(
        """() => document.getElementById('benchBox').getBoundingClientRect().top
                 >= document.getElementById('rosterList').getBoundingClientRect().bottom - 1""")
    assert below, "the bench is not under the starting slots"


def test_there_is_no_bench_part_when_there_are_no_bench_picks(browser, room) -> None:  # noqa: F811
    start_draft(room, picks=0)
    p = Page(browser, room).open()
    try:
        assert p.page.evaluate(BENCH_JS) is None
        assert "BENCH" not in p.page.evaluate("() => document.querySelector('.col-left').innerText")
    finally:
        p.close()


def test_the_page_does_not_scroll_at_1440_by_900_but_the_roster_list_may(ui: Page, room) -> None:
    got = ui.page.evaluate(
        """() => { const doc = document.scrollingElement;
                   const sc = document.getElementById('rosterScroll');
                   const last = [...document.querySelectorAll('#benchBox .bench-row')].pop();
                   last.scrollIntoView({block: 'nearest'});
                   const r = last.getBoundingClientRect(), c = sc.getBoundingClientRect();
                   return {docH: doc.scrollHeight, winH: innerHeight, docTop: doc.scrollTop,
                           bodyTop: document.body.scrollTop,
                           lastInside: r.top >= c.top - 1 && r.bottom <= c.bottom + 1,
                           ownScroll: sc.scrollHeight > sc.clientHeight}; }""")
    assert got["docH"] <= got["winH"], got
    assert got["docTop"] == 0 and got["bodyTop"] == 0, got
    assert got["lastInside"], got


def test_the_bench_is_whole_on_a_phone(browser, room) -> None:  # noqa: F811
    start_draft(room)
    p = Page(browser, room, viewport=PHONE, touch=True).open()
    try:
        p.page.locator("#thumbRoster").tap()
        got = p.page.evaluate(
            """() => [...document.querySelectorAll('#benchBox .bench-row')].map(r => {
                 const b = r.getBoundingClientRect(), n = r.querySelector('.bench-name');
                 return {w: b.width, right: b.right, cut: n.scrollWidth > n.clientWidth}; })""")
        assert len(got) >= 3, got
        assert all(g["w"] > 0 and g["right"] <= 390 and not g["cut"] for g in got), got
    finally:
        p.close()


# =======================================================================================
# F8. NOTES THAT OUTLIVE THEIR CAUSE
# =======================================================================================
def _fail_marks(p: Page) -> None:
    p.page.route("**/api/taken", lambda route: route.abort())


def _lose_the_answer(p: Page, what: str) -> None:
    """The server does what it was asked; the page never sees the answer."""
    def handler(route) -> None:
        route.fetch()
        route.abort()
    p.page.route(what, handler)


def test_a_failed_mark_note_goes_after_3_s_when_the_board_still_has_him(ui: Page) -> None:
    ids, names = ui.ids(), ui.names()
    _fail_marks(ui)
    ui.click(ui.spot(ids[0]))
    ui.wait_note(f"Mark taken failed: {names[0]}")
    ui.poll()  # 2 s on screen
    assert ui.note() == f"Mark taken failed: {names[0]}", "the note went before 3 s"
    ui.poll()  # 4 s
    ui.soon("() => document.getElementById('actionNote').textContent.includes('again')")
    note = ui.note()
    assert names[0] in note and "mark him again" in note.lower() and "still" in note.lower(), note
    assert ids[0] in ui.ids()


def test_a_failed_mark_note_goes_when_his_mark_is_there(ui: Page) -> None:
    ids, names = ui.ids(), ui.names()
    _lose_the_answer(ui, "**/api/taken")
    ui.click(ui.spot(ids[0]))
    ui.wait_note(f"Mark taken failed: {names[0]}")
    ui.poll()
    assert ui.note() == f"Mark taken failed: {names[0]}", "the note went before 3 s"
    ui.poll()
    ui.soon("() => document.getElementById('actionNote').textContent === ''")
    assert ids[0] not in ui.ids()


def test_a_given_up_note_goes_when_a_later_answer_shows_the_pick_was_not_recorded(ui: Page) -> None:
    ids = ui.ids()
    ui.hold_marks()
    ui.click(ui.spot(ids[0]))
    ui.wait_held(1)
    ui.run(8000)  # the page gives the mark up
    ui.soon("() => document.getElementById('actionNote').textContent.includes('no answer')")
    assert "no answer" in ui.note(), "the note went at once"
    ui.poll()
    assert "no answer" in ui.note(), "the note went before 3 s"
    ui.poll()
    ui.soon("() => !document.getElementById('actionNote').textContent.includes('no answer')")
    note = ui.note()
    assert "mark him again" in note.lower(), note


def test_a_newer_request_note_wins_over_an_old_failed_one(ui: Page) -> None:
    ids, names = ui.ids(), ui.names()
    _fail_marks(ui)
    ui.click(ui.spot(ids[0]))
    ui.wait_note(f"Mark taken failed: {names[0]}")
    ui.page.unroute("**/api/taken")
    ui.run(FREEZE_MS)
    ui.click(ui.spot(ids[5]))
    ui.wait_note(f"Marked taken: {names[5]}")
    ui.poll()
    ui.poll()
    assert ui.note() == f"Marked taken: {names[5]}"


def _mark_then_fail_undo(p: Page, lose: bool) -> tuple[str, str]:
    ids, names = p.ids(), p.names()
    p.click_then_answered(ids[0], names[0])
    p.run(FREEZE_MS)
    if lose:
        _lose_the_answer(p, "**/api/taken/undo")
    else:
        p.page.route("**/api/taken/undo", lambda route: route.abort())
    p.page.locator("#undoBtn").click()
    p.wait_note(f"Undo failed: {names[0]}")
    return ids[0], names[0]


def test_a_failed_undo_note_says_he_is_still_marked_after_3_s(ui: Page) -> None:
    pid, name = _mark_then_fail_undo(ui, lose=False)
    ui.poll()
    assert ui.note() == f"Undo failed: {name}", "the note went before 3 s"
    ui.poll()
    ui.soon("() => document.getElementById('actionNote').textContent.includes('again')")
    note = ui.note()
    assert name in note and "still marked" in note.lower() and "undo again" in note.lower(), note
    assert pid not in ui.ids()


def test_a_failed_undo_note_goes_when_he_is_back(ui: Page) -> None:
    pid, name = _mark_then_fail_undo(ui, lose=True)
    ui.poll()
    assert ui.note() == f"Undo failed: {name}", "the note went before 3 s"
    ui.poll()
    ui.soon("() => document.getElementById('actionNote').textContent === ''")
    assert pid in ui.ids()


def test_grab_now_has_its_own_words_when_the_draft_is_over(browser, room) -> None:  # noqa: F811
    start_draft(room, picks=128)
    p = Page(browser, room).open()
    try:
        p.soon("() => document.getElementById('pickNo').textContent === 'DRAFT COMPLETE'")
        words = p.grab_words().lower()
        assert "over" in words, words
        assert "before your next pick" not in words and "nobody at risk" not in words, words
    finally:
        p.close()


def test_undo_after_the_last_pick_is_live_only_while_the_server_has_something_to_undo(
        browser, room) -> None:  # noqa: F811
    start_draft(room, picks=126)
    p = Page(browser, room).open()
    try:
        ids, names = p.ids(), p.names()
        p.click_then_answered(ids[0], names[0])
        assert p.undo_state() == (True, f"Undo: {names[0]}")
        ctl(room, "feed", pid=ids[0])  # the feed takes his pick over ...
        ctl(room, "feed", pid=ids[1])  # ... and brings the last one
        p.poll()
        p.soon("() => document.getElementById('pickNo').textContent === 'DRAFT COMPLETE'")
        assert _state(room)["undo"]["available"] is False
        assert p.undo_state() == (False, "Undo"), p.undo_state()
    finally:
        p.close()


def test_undo_after_the_last_pick_stays_live_when_my_hand_pick_is_the_last(browser, room) -> None:  # noqa: F811
    start_draft(room, picks=127)
    p = Page(browser, room).open()
    try:
        ids, names = p.ids(), p.names()
        p.click_then_answered(ids[0], names[0])
        p.poll()
        p.soon("() => document.getElementById('pickNo').textContent === 'DRAFT COMPLETE'")
        assert p.undo_state() == (True, f"Undo: {names[0]}")
        _post(room, "/api/taken/undo", ids[0])  # leave the room as it was
    finally:
        p.close()
