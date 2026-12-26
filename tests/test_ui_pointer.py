"""The draft page marks the player that was meant (review F1, F2, F3 of
docs/reviews/draft-page-2026-12-25.md).

F1  A mark made with the pointer used to take the row away within ~30 ms, so the second click
    of a double click (or a second row clicked at once) landed on whoever slid into the place.
    Now the centre column stands still until 1.2 s after the last click in the lists.
F2  Enter in the search box marked the first match, not the row the highlight was on once the
    highlight had been moved into Grab now.
F3  After picks arrived above the highlight, a sort or a filter, one arrow press jumped several
    rows (the highlight's index was not refreshed by a repaint).

HOW THESE TESTS STAY OFF THE MACHINE'S SPEED. Page time stands still: the clock is installed
and paused before the page loads, and only the test moves it (`clock.run_for`). Answers come
over the real network and are not moved by the clock, so each test says for every click
whether the answer has been applied before the next one (it waits for the note), or holds the
request in `page.route` until the test releases it. Nothing here fails because a click was
slow, and nothing sleeps.

The cockpit, page and browser helpers are test_ui_desktop.py's, by import. The pinned-board
cases start a second cockpit over scripts/fixtures/qa-board-espn_davis_drive.json.

    env AUDIBLE_UI_REQUIRED=1 .venv/bin/python -m pytest -p no:cacheprovider -rs \
        tests/test_ui_pointer.py
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator

import pytest
from playwright.sync_api import Page

from test_ui_desktop import (  # noqa: F401
    BOOT,
    DESKTOP,
    REPO,
    SRC,
    Cockpit,
    _free_port,
    browser,
)

T0 = 1_800_000_000  # page time, seconds; it never moves unless a test moves it
PAUSE_AFTER_S = 600  # the clock is paused this long after the install time (see Ui.__init__)
FREEZE_MS = 1200  # the page's own number: 1.2 s after the last click in the lists
DEADLINE_S = 60.0  # real-time bound on waiting for an answer: a bound, never a pause

# Counts every request the page sends, at the moment it is sent (inside the click handler),
# so "no second POST" is proved by the page's own call and not by an event that may arrive late.
LOG_JS = """
(() => {
  const real = window.fetch.bind(window);
  window.__posts = [];
  window.fetch = function (url, opts) {
    if (opts && opts.method === 'POST') {
      let pid = null;
      try { pid = JSON.parse(opts.body).player_id; } catch (e) {}
      window.__posts.push([String(url).replace(location.origin, ''), pid]);
    }
    return real(url, opts);
  };
})();
"""

# A cockpit with no poll thread reports its feed as stale after ~20 s and failing after ~40 s of
# REAL time, and the page then shows the alert strip: a layout change that depends only on how
# long the machine took to get here. The page's clock stands still in these tests, so the server
# is kept fresh too (the desktop suite's BOOT, with this one thread added before it serves).
KEEP_FRESH = """
import threading
def _keep_fresh():
    while True:
        svc.health.last_success = time.time()
        time.sleep(0.5)
threading.Thread(target=_keep_fresh, daemon=True).start()
uvicorn.run("""

BOOT_SYNTH = BOOT.replace("uvicorn.run(", KEEP_FRESH, 1)

BOOT_PINNED = """
import sys, time
sys.path.insert(0, r"{src}"); sys.path.insert(0, r"{scripts}")
from pathlib import Path
import uvicorn
import audible.server.state as st
st._gap_cache = {{}}
st._bye_cache = {{}}
from audible.config.loader import load_all_leagues
from audible.draft.live import Pick
from audible.draft.service import CockpitService
from audible.server import create_app
from qa_board_fixture import load_board, load_usage_table

LEAGUE = "espn_davis_drive"
TEAMS = 8
cfg = load_all_leagues()[LEAGUE]
sd = Path(r"{state}"); sd.mkdir(parents=True, exist_ok=True)
[p.unlink() for p in sd.glob("*.json")]
svc = CockpitService(cfg, state_dir=sd, slot_override=8)
svc.board = load_board(LEAGUE)
svc.usage = load_usage_table(LEAGUE)

def slot_of(pick_no):
    rnd, idx = divmod(pick_no - 1, TEAMS)
    return idx + 1 if rnd % 2 == 0 else TEAMS - idx

ids = [e.player_id for e in svc.board.entries]
svc.session.draft_id = "uitest"
svc.session.rounds = cfg.draft_rounds
svc.session.draft_status = "drafting"
svc.session.slot, svc.session.slot_source = 8, "override"
svc.health.last_success = time.time()
svc.session.picks = [
    Pick(pick_no=n, round=(n - 1) // TEAMS + 1, draft_slot=slot_of(n), player_id=ids[n - 1])
    for n in range({picks})
    for n in [n + 1]
]
""" + KEEP_FRESH + """create_app(svc, warm=False), host="127.0.0.1", port={port},
            log_level="warning")
"""


# ---------------------------------------------------------------------------------------
# servers
# ---------------------------------------------------------------------------------------
def _start(script_for_port: Callable[[int], str]) -> Iterator[Cockpit]:
    port = _free_port()
    script = script_for_port(port)
    proc = subprocess.Popen(
        [sys.executable, "-c", script], cwd=REPO,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 300
    while True:
        if proc.poll() is not None:
            out = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
            raise RuntimeError(f"cockpit died on boot:\n{out}")
        try:
            with urllib.request.urlopen(url + "/healthz", timeout=1):
                break
        except (urllib.error.URLError, OSError, TimeoutError):
            if time.monotonic() > deadline:
                proc.terminate()
                raise RuntimeError("cockpit did not come up") from None
            time.sleep(0.1)
    try:
        yield Cockpit(url, proc)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            proc.kill()


@pytest.fixture(scope="module")
def synth(tmp_path_factory) -> Iterator[Cockpit]:
    """The synthetic 200-player board of test_ui_desktop.py, no picks made."""
    tmp = tmp_path_factory.mktemp("ptr-synth")
    yield from _start(lambda port: BOOT_SYNTH.format(
        src=SRC, state=tmp, picks=0, port=port, status="drafting", index=""))


@pytest.fixture(scope="module", params=[4, 26, 56])
def pinned(request, tmp_path_factory) -> Iterator[tuple[Cockpit, int]]:
    """The pinned League B board, seat 8, with the first N players of the board picked."""
    tmp = tmp_path_factory.mktemp(f"ptr-pinned-{request.param}")
    yield from ((cp, request.param) for cp in _start(lambda port: BOOT_PINNED.format(
        src=SRC, scripts=REPO / "scripts", state=tmp, picks=request.param, port=port)))


SERVER_WAIT_S = 120  # the cockpit's own answer on a loaded machine; a bound, not a pause


def _state(cp: Cockpit) -> dict:
    """`Cockpit.state` waits 5 s, which the pinned board's state exceeds on a busy machine."""
    with urllib.request.urlopen(cp.url + "/api/state", timeout=SERVER_WAIT_S) as r:
        return json.loads(r.read().decode())


def _post(cp: Cockpit, path: str, pid: str) -> dict:
    req = urllib.request.Request(
        cp.url + path, data=json.dumps({"player_id": pid}).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=SERVER_WAIT_S) as r:
        return json.loads(r.read().decode())


def _reset(cp: Cockpit) -> None:
    """No hand picks left on the server: every test starts from the same board."""
    for _ in range(200):
        undo = _state(cp).get("undo") or {}
        if undo.get("available") is not True:
            return
        _post(cp, "/api/taken/undo", undo["player_id"])
    raise AssertionError("could not clear the hand picks")


def best_ids(cp: Cockpit) -> list[str]:
    return [p["id"] for p in _state(cp)["best_available"]]


# ---------------------------------------------------------------------------------------
# the page, with its clock stopped
# ---------------------------------------------------------------------------------------
class Ui:
    """One page whose time stands still. Everything a test holds is let go in close()."""

    def __init__(self, browser, cp: Cockpit) -> None:  # noqa: F811
        self.cp = cp
        self.ctx = browser.new_context(viewport=DESKTOP, has_touch=False)
        self.page: Page = self.ctx.new_page()
        self.held: list = []
        self.page.add_init_script(LOG_JS)
        # install AND pause before the page's own script runs, or its timers run on by themselves
        # Paused a little AFTER the install time: real time passes between the two calls, and on
        # a busy machine "pause at T0" is already in the past ("Cannot fast-forward to the past").
        # Nothing is due yet -- the page has not loaded -- so the jump fires no timer.
        self.page.clock.install(time=T0)
        self.page.clock.pause_at(T0 + PAUSE_AFTER_S)

    def open(self) -> Ui:
        self.page.goto(self.cp.url, wait_until="domcontentloaded")
        self.page.wait_for_function(
            "() => document.querySelectorAll('#bestBody tr.prow button.mark').length > 3",
            timeout=DEADLINE_S * 1000,
        )
        return self

    def close(self) -> None:
        self.release()
        self.ctx.close()

    # -- time ------------------------------------------------------------------------
    def run(self, ms: int) -> None:
        if ms:
            self.page.clock.run_for(ms)

    # -- waiting: bounded by DEADLINE_S, never a fixed pause ---------------------------
    def until(self, what: str, cond: Callable[[], bool]) -> None:
        end = time.monotonic() + DEADLINE_S
        while not cond():
            if time.monotonic() > end:
                raise AssertionError(f"never happened: {what}")
            self.page.wait_for_timeout(5)

    def wait_note(self, text: str) -> None:
        self.page.wait_for_function(
            "t => document.getElementById('actionNote').textContent.trim() === t",
            arg=text, timeout=DEADLINE_S * 1000,
        )

    def wait_js(self, expr: str, arg=None) -> None:
        self.page.wait_for_function(expr, arg=arg, timeout=DEADLINE_S * 1000)

    # -- holding answers ---------------------------------------------------------------
    def hold_marks(self) -> None:
        self.page.route("**/api/taken", lambda route: self.held.append(route))

    def wait_held(self, n: int) -> None:
        self.until(f"{n} marks held", lambda: len(self.held) >= n)

    def release(self) -> None:
        held, self.held = self.held, []
        for route in held:
            with contextlib.suppress(Exception):  # the page may already be gone
                route.continue_()

    # -- looking ---------------------------------------------------------------------
    def posts(self) -> list[list[str]]:
        return self.page.evaluate("() => window.__posts")

    def marked_ids(self) -> list[str]:
        return [pid for path, pid in self.posts() if path == "/api/taken"]

    def names(self, scope: str = "best") -> list[str]:
        return self.page.eval_on_selector_all(
            f"#{scope}Body tr.prow .pname", "els => els.map(e => e.textContent.trim())")

    def ids(self, scope: str = "best") -> list[str]:
        return self.page.eval_on_selector_all(
            f"#{scope}Body tr.prow", "els => els.map(e => e.dataset.id)")

    def places(self) -> dict[str, float]:
        """Where every row of both lists stands on the screen."""
        return self.page.evaluate(
            """() => Object.fromEntries([...document.querySelectorAll('tr.prow')].map(tr =>
                 [tr.parentElement.id + ':' + tr.dataset.id, tr.getBoundingClientRect().top]))""")

    def row(self, pid: str, scope: str = "best") -> dict:
        return self.page.evaluate(
            """([pid, scope]) => {
                 const tr = document.querySelector(`#${scope}Body tr[data-id="${pid}"]`);
                 if (!tr) return {present: false};
                 const b = tr.querySelector('button.mark');
                 return {present: true, text: b.textContent.trim(),
                         done: b.classList.contains('is-done'),
                         pending: b.classList.contains('is-pending'),
                         top: tr.getBoundingClientRect().top};
               }""",
            [pid, scope])

    def selected(self) -> dict | None:
        return self.page.evaluate(
            """() => { const tr = document.querySelector('tr.prow.sel');
                       return tr ? {id: tr.dataset.id, scope: tr.parentElement.id,
                                    name: tr.querySelector('.pname').textContent.trim()}
                                 : null; }""")

    def undo_label(self) -> str:
        return self.page.evaluate("() => document.getElementById('undoBtn').textContent.trim()")

    def note(self) -> str:
        return self.page.evaluate("() => document.getElementById('actionNote').textContent.trim()")

    def hint(self) -> str | None:
        return self.page.evaluate(
            "() => { const h = document.getElementById('enterHint');"
            " return h.hidden ? null : h.textContent.trim(); }")

    # -- the pointer -----------------------------------------------------------------
    def spot(self, pid: str, scope: str = "best", part: str = "button.mark") -> tuple[float, float]:
        box = self.page.locator(f"#{scope}Body tr[data-id='{pid}'] {part}").bounding_box()
        assert box is not None, f"no {part} for {pid}"
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def click(self, at: tuple[float, float]) -> None:
        self.page.mouse.click(*at)

    def second_click_of_a_double(self) -> None:
        """Press and release with click_count=2 at the same place: two plain mouse.click calls
        send no `dblclick` event."""
        self.page.mouse.down(click_count=2)
        self.page.mouse.up(click_count=2)

    def click_then_answered(self, pid: str, name: str, scope: str = "best") -> tuple[float, float]:
        at = self.spot(pid, scope)
        self.click(at)
        self.wait_note(f"Marked taken: {name}")
        return at


@pytest.fixture
def ui(browser, synth) -> Iterator[Ui]:  # noqa: F811
    _reset(synth)
    u = Ui(browser, synth).open()
    try:
        yield u
    finally:
        u.close()


def server_taken(cp: Cockpit, among: list[str]) -> list[str]:
    left = set(best_ids(cp))
    return [p for p in among if p not in left]


def _type_query(ui: Ui, q: str) -> None:
    """Click into the search box (a pointer press, no mark) and type, as a person does after
    working the lists with the mouse."""
    ui.page.locator("#q").click()
    ui.page.keyboard.type(q)
    ui.wait_js("q => document.getElementById('q').value === q", q)


# =======================================================================================
# F1. A MARK MADE WITH THE POINTER FREEZES THE CENTRE COLUMN
# =======================================================================================
@pytest.mark.parametrize("gap", [0, 150])
def test_a_double_click_on_one_spot_records_one_player(ui: Ui, synth: Cockpit, gap: int) -> None:
    ids, names = ui.ids(), ui.names()
    before = ui.places()
    ui.click_then_answered(ids[0], names[0])  # the answer is applied before the second click
    ui.run(gap)
    assert ui.places() == before, "a row moved before the second click"
    ui.second_click_of_a_double()
    assert ui.marked_ids() == [ids[0]], f"the double click marked {ui.marked_ids()}"
    ui.run(FREEZE_MS)
    assert ui.marked_ids() == [ids[0]]
    assert server_taken(synth, ids[:4]) == [ids[0]]
    assert ui.note() == f"Marked taken: {names[0]}"
    assert ui.names()[0] == names[1], "after the freeze the next player takes the place"


def test_a_double_click_on_the_row_marks_once_and_stands_still(ui: Ui, synth: Cockpit) -> None:
    ids, names = ui.ids(), ui.names()
    before = ui.places()
    x, y = ui.spot(ids[0], part=".pname")
    ui.page.mouse.dblclick(x, y)
    ui.wait_note(f"Marked taken: {names[0]}")
    assert ui.places() == before
    ui.page.mouse.dblclick(x, y)  # the same spot again, after the answer
    assert ui.marked_ids() == [ids[0]]
    ui.run(FREEZE_MS)
    assert server_taken(synth, ids[:4]) == [ids[0]]


def test_a_double_click_with_the_answer_out_records_one_player(ui: Ui, synth: Cockpit) -> None:
    ids, names = ui.ids(), ui.names()
    ui.hold_marks()
    at = ui.spot(ids[0])
    ui.click(at)
    ui.wait_held(1)
    row = ui.row(ids[0])
    assert row["pending"] and row["text"] == "SENDING…"
    ui.run(150)
    ui.second_click_of_a_double()
    assert ui.marked_ids() == [ids[0]]
    ui.release()
    ui.wait_note(f"Marked taken: {names[0]}")
    ui.run(FREEZE_MS)
    assert ui.marked_ids() == [ids[0]]
    assert server_taken(synth, ids[:4]) == [ids[0]]


@pytest.mark.parametrize("gap", [0, 30, 150])
def test_two_rows_clicked_in_turn_record_those_two(ui: Ui, synth: Cockpit, gap: int) -> None:
    ids, names = ui.ids(), ui.names()
    aim = [ui.spot(ids[0]), ui.spot(ids[1])]  # both read before the first click
    before = ui.places()
    ui.click(aim[0])
    ui.wait_note(f"Marked taken: {names[0]}")
    ui.run(gap)
    assert ui.places() == before
    ui.click(aim[1])
    ui.wait_note(f"Marked taken: {names[1]}")
    assert ui.places() == before
    assert ui.marked_ids() == [ids[0], ids[1]]
    ui.run(FREEZE_MS)
    assert server_taken(synth, ids[:4]) == [ids[0], ids[1]]
    assert ui.names()[0] == names[2]


def test_two_rows_clicked_with_the_answers_out_record_those_two(ui: Ui, synth: Cockpit) -> None:
    ids, names = ui.ids(), ui.names()
    ui.hold_marks()
    aim = [ui.spot(ids[0]), ui.spot(ids[1])]
    before = ui.places()
    ui.click(aim[0])
    ui.wait_held(1)
    ui.run(30)
    ui.click(aim[1])
    ui.wait_held(2)
    assert ui.marked_ids() == [ids[0], ids[1]]
    ui.release()
    ui.wait_note(f"Marked taken: {names[1]}")
    assert ui.places() == before
    ui.run(FREEZE_MS)
    assert server_taken(synth, ids[:4]) == [ids[0], ids[1]]


def test_three_rows_700_ms_apart_record_those_three(ui: Ui, synth: Cockpit) -> None:
    ids, names = ui.ids(), ui.names()
    aim = [ui.spot(ids[i]) for i in range(3)]
    before = ui.places()
    for i in range(3):
        ui.click(aim[i])
        ui.wait_note(f"Marked taken: {names[i]}")
        assert ui.places() == before, f"a row moved before click {i + 2}"
        ui.run(700)  # each click starts the 1.2 s again; 3 x 700 is past 1.2 s from the first
    assert ui.marked_ids() == ids[:3]
    ui.run(FREEZE_MS - 700)
    assert server_taken(synth, ids[:5]) == ids[:3]
    assert ui.names()[0] == names[3]


def test_the_centre_column_does_not_move_until_1_2_s_after_the_last_click(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    call_before = ui.page.evaluate("() => document.getElementById('callName').textContent")
    pick_before = ui.page.evaluate("() => document.getElementById('pickNo').textContent")
    grab_before, best_before = ui.ids("grab"), ui.ids("best")
    assert ids[0] in grab_before, "the synthetic board lists the first player in Grab now too"
    ui.click_then_answered(ids[0], names[0])
    # what is NOT frozen shows the answer at once: header, note, Undo
    assert ui.page.evaluate("() => document.getElementById('pickNo').textContent") != pick_before
    assert ui.undo_label() == f"Undo: {names[0]}"
    # what is frozen stands as it was, with the marked player in both lists in the done style
    assert ui.page.evaluate("() => document.getElementById('callName').textContent") == call_before
    assert ui.ids("grab") == grab_before and ui.ids("best") == best_before
    for scope in ("grab", "best"):
        row = ui.row(ids[0], scope)
        assert row["done"] and row["text"] == "TAKEN" and not row["pending"], (scope, row)
    ui.run(FREEZE_MS - 100)
    assert ui.ids("grab") == grab_before and ui.ids("best") == best_before
    ui.run(100)
    assert ids[0] not in ui.ids("grab") and ids[0] not in ui.ids("best")
    assert ui.page.evaluate("() => document.getElementById('callName').textContent") != call_before


def test_a_marked_row_is_dead_to_clicks_and_keys_in_both_lists(ui: Ui, synth: Cockpit) -> None:
    ids, names = ui.ids(), ui.names()
    ui.click_then_answered(ids[0], names[0], "grab")  # he stands in Grab now and in Best available
    for scope in ("best", "grab"):
        at = ui.spot(ids[0], scope)
        ui.click(at)
        ui.page.mouse.dblclick(*at)
    assert ui.marked_ids() == [ids[0]]
    # a press on a held row does not select him, so a following `t` cannot send him again
    sel = ui.selected()
    assert sel is None or sel["id"] == ids[0]
    ui.page.keyboard.press("t")
    assert ui.marked_ids() == [ids[0]], "t sent a held player again"
    # ...but that press ended the freeze, and marked nobody
    assert ids[0] not in ui.ids("best")
    assert server_taken(synth, ids[:4]) == [ids[0]]


def test_enter_on_a_held_row_ends_the_freeze_and_marks_nobody(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    ui.page.keyboard.press("Escape")  # out of the search box: Enter is then the row's key
    ui.click_then_answered(ids[2], names[2])
    assert ui.selected()["id"] == ids[2]
    ui.page.keyboard.press("Enter")
    assert ui.marked_ids() == [ids[2]]
    assert ids[2] not in ui.ids("best")


def test_a_key_that_acts_on_the_lists_ends_the_freeze_then_marks_the_highlight(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    ui.page.keyboard.press("Escape")
    ui.click_then_answered(ids[0], names[0])
    assert ui.row(ids[0])["done"], "precondition: the marked row stands in the done style"
    # a plain press on another row highlights him (it is no mark and starts no freeze)
    ui.click(ui.spot(ids[6], part=".pname"))
    assert ui.selected()["id"] == ids[6]
    ui.page.keyboard.press("t")
    ui.wait_note(f"Marked taken: {names[6]}")
    assert ui.marked_ids() == [ids[0], ids[6]]
    assert ids[0] not in ui.ids("best"), "the freeze did not end before the key acted"


def test_three_quick_t_presses_still_mark_three_different_players_and_never_freeze(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    ui.page.keyboard.press("Escape")
    ui.click(ui.spot(ids[0], part=".pname"))  # highlight the first row; a press is not a mark
    for i in range(3):
        ui.page.keyboard.press("t")
        ui.wait_note(f"Marked taken: {names[i]}")
        assert ids[i] not in ui.ids("best"), "a mark by key must not hold its row"
    assert ui.marked_ids() == ids[:3]


@pytest.mark.parametrize("answer_out", [False, True], ids=["answered", "answer-out"])
def test_typing_ends_the_freeze_first(ui: Ui, answer_out: bool) -> None:
    ids, names = ui.ids(), ui.names()
    if answer_out:
        ui.hold_marks()
        ui.click(ui.spot(ids[0]))
        ui.wait_held(1)
    else:
        ui.click_then_answered(ids[0], names[0])
        assert ui.row(ids[0])["done"], "precondition: the marked row stands in the done style"
    _type_query(ui, "Player 0")
    if answer_out:
        # still under way and dead until its answer comes
        row = ui.row(ids[0])
        assert row["present"] and row["pending"] and row["text"] == "SENDING…"
        ui.click(ui.spot(ids[0]))
        assert ui.marked_ids() == [ids[0]]
        ui.release()
        ui.wait_note(f"Marked taken: {names[0]}")
    assert ids[0] not in ui.ids("best")


@pytest.mark.parametrize("how", ["sort", "filter", "digit"])
def test_a_sort_or_a_filter_ends_the_freeze_first(ui: Ui, how: str) -> None:
    ids, names = ui.ids(), ui.names()
    ui.page.keyboard.press("Escape")
    ui.click_then_answered(ids[0], names[0])
    assert ui.row(ids[0])["done"], "precondition: the marked row stands in the done style"
    if how == "sort":
        ui.page.locator("#bestPanel thead th.sortable").first.click()
    elif how == "filter":
        ui.page.locator("#tabs button[data-key='QB']").click()
    else:
        ui.page.keyboard.press("1")
    assert ids[0] not in ui.ids("best")
    assert ui.marked_ids() == [ids[0]]


def test_an_arrow_key_ends_the_freeze_and_moves_one_row_in_the_redrawn_list(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    ui.page.keyboard.press("Escape")
    ui.click_then_answered(ids[7], names[7])
    assert ui.row(ids[7])["done"], "precondition: the marked row stands in the done style"
    ui.page.keyboard.press("ArrowDown")
    after = ui.ids("best")
    assert ids[7] not in after, "the arrow acted on the frozen list"
    # the highlight held row 7's place (the next player slid in); one press moved one row
    assert ui.selected()["id"] == after[8], ui.selected()


def test_a_failed_mark_makes_its_row_live_again_at_once(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    before = ui.places()
    ui.page.route("**/api/taken", lambda route: route.abort())
    ui.click(ui.spot(ids[0]))
    ui.wait_note(f"Mark taken failed: {names[0]}")
    row = ui.row(ids[0])
    assert row["present"] and not row["pending"] and not row["done"] and row["text"] == "TAKEN"
    ui.page.unroute("**/api/taken")
    ui.click(ui.spot(ids[0]))  # live again: the next click marks him
    ui.wait_note(f"Marked taken: {names[0]}")
    assert ui.marked_ids() == [ids[0], ids[0]]
    assert ui.places() == before


def test_a_given_up_mark_makes_its_row_live_again_and_ends_the_freeze(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    ui.click_then_answered(ids[0], names[0])  # answered: held in the done style
    ui.hold_marks()
    ui.click(ui.spot(ids[1]))  # never answered
    ui.wait_held(1)
    ui.run(1300)  # 1.2 s after the last click is past, but a mark made in the freeze is still out
    assert ui.row(ids[0])["done"], "the freeze ended while a mark made in it was unanswered"
    assert ui.row(ids[1])["pending"] and ui.row(ids[1])["text"] == "SENDING…"
    ui.run(6700)  # the page gives a mark up 8 s after it was sent, by its own (stopped) clock
    ui.wait_js("() => /no answer in 8 s/.test(document.getElementById('actionNote').textContent)")
    row = ui.row(ids[1])
    assert row["present"] and row["text"] == "TAKEN" and not row["pending"] and not row["done"], row
    assert ids[0] not in ui.ids("best"), "the freeze did not end when the last mark was given up"


def test_a_state_without_a_usable_board_ends_the_freeze_at_once(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    ui.click_then_answered(ids[0], names[0])
    assert ui.row(ids[0])["done"], "precondition: the marked row stands in the done style"

    def board_down(route):
        body = route.fetch().json()
        body["board_ready"] = False
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    ui.page.route("**/api/state*", board_down)
    ui.run(2000)  # the page's own poll tick
    ui.wait_js("() => document.getElementById('bestPanel').hidden === true")
    ui.page.unroute("**/api/state*")
    ui.run(2000)
    ui.wait_js("() => document.getElementById('bestPanel').hidden === false")
    assert ids[0] not in ui.ids("best"), "the redraw after the freeze still shows the marked row"


def test_undo_inside_the_freeze_ends_it_and_the_player_comes_back_live(
    ui: Ui, synth: Cockpit
) -> None:
    ids, names = ui.ids(), ui.names()
    ui.click_then_answered(ids[0], names[0])
    assert ui.row(ids[0])["done"], "precondition: the marked row stands in the done style"
    ui.page.locator("#undoBtn").click()
    ui.wait_note(f"Undone: {names[0]}")
    ui.wait_js("id => !!document.querySelector(`#bestBody tr[data-id=\"${id}\"]`)", ids[0])
    row = ui.row(ids[0])
    assert row["text"] == "TAKEN" and not row["done"] and not row["pending"], row
    assert ui.ids("best")[0] == ids[0]
    assert server_taken(synth, ids[:4]) == []
    ui.click(ui.spot(ids[0]))
    ui.wait_note(f"Marked taken: {names[0]}")  # live: a click marks him again


def test_the_header_does_not_move_when_the_clock_goes_from_a_word_to_a_number(ui: Ui) -> None:
    """20875 found it: `.t-mid` was 66px tall and the clock number is 69px."""
    top = "() => document.getElementById('top').getBoundingClientRect().height"
    first_row = "() => document.querySelector('#bestBody tr.prow').getBoundingClientRect().top"
    number = (ui.page.evaluate(top), ui.page.evaluate(first_row))
    assert ui.page.evaluate("() => !document.getElementById('clockNum').hidden")

    def no_slot(route):
        body = route.fetch().json()
        body["clock"]["my_slot"] = None
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    ui.page.route("**/api/state*", no_slot)
    ui.run(2000)
    ui.wait_js("() => document.getElementById('clockNum').hidden === true")
    word = (ui.page.evaluate(top), ui.page.evaluate(first_row))
    assert word == number, f"header/first row moved from {number} to {word}"


# ---- the pinned board: the call panel (and at 56 the header) changes height after a mark ----
def test_on_the_pinned_board_two_rows_clicked_record_those_two(browser, pinned) -> None:  # noqa: F811
    cp, picks = pinned
    _reset(cp)
    u = Ui(browser, cp).open()
    try:
        ids, names = u.ids(), u.names()
        aim = [u.spot(ids[0]), u.spot(ids[1])]
        before = u.places()
        u.click(aim[0])
        u.wait_note(f"Marked taken: {names[0]}")
        assert u.places() == before, f"{picks} picks: a row moved after the first mark"
        u.run(30)
        u.click(aim[1])
        u.wait_note(f"Marked taken: {names[1]}")
        assert u.marked_ids() == [ids[0], ids[1]], f"{picks} picks: {u.marked_ids()}"
        assert u.places() == before
        u.run(FREEZE_MS)
        assert u.names()[0] == names[2]
    finally:
        u.close()


# =======================================================================================
# F2. ENTER MARKS THE HIGHLIGHTED ROW, GRAB NOW INCLUDED
# =======================================================================================
def test_enter_marks_the_grab_row_the_arrow_moved_the_highlight_to(ui: Ui, synth: Cockpit) -> None:
    ids = ui.ids()
    _type_query(ui, "Player 00")
    assert ui.selected()["id"] == ids[0] and ui.selected()["scope"] == "bestBody"
    ui.page.keyboard.press("ArrowUp")  # into Grab now: its last row
    sel = ui.selected()
    assert sel["scope"] == "grabBody", sel
    assert ui.hint() == f"↵ marks {sel['name']}"
    ui.page.keyboard.press("Enter")
    ui.wait_note(f"Marked taken: {sel['name']}")
    assert ui.marked_ids() == [sel["id"]]
    assert server_taken(synth, ids[:6]) == [sel["id"]]


def test_enter_marks_the_grab_row_that_was_clicked(ui: Ui) -> None:
    ids, names = ui.ids(), ui.names()
    _type_query(ui, "Player 00")
    ui.click(ui.spot(ids[2], "grab", ".pname"))
    assert ui.selected()["scope"] == "grabBody" and ui.selected()["id"] == ids[2]
    assert ui.hint() == f"↵ marks {names[2]}"
    ui.page.keyboard.press("Enter")
    ui.wait_note(f"Marked taken: {names[2]}")
    assert ui.marked_ids() == [ids[2]]


def test_enter_still_marks_the_first_match_when_the_highlight_is_on_it(ui: Ui) -> None:
    _type_query(ui, "Player 01")
    assert ui.hint() == "↵ marks Player 010"
    ui.page.keyboard.press("Enter")
    ui.wait_note("Marked taken: Player 010")
    assert ui.marked_ids() == ["p010"]


def test_a_query_with_no_match_marks_nobody_and_hints_nothing_from_grab_now(ui: Ui) -> None:
    ids = ui.ids()
    ui.click(ui.spot(ids[1], "grab", ".pname"))
    assert ui.selected()["scope"] == "grabBody"
    _type_query(ui, "zzzz")
    ui.wait_js("() => document.getElementById('bestEmpty').hidden === false")
    assert ui.hint() is None
    ui.page.keyboard.press("Enter")
    assert ui.marked_ids() == []


def test_an_empty_query_marks_nobody(ui: Ui) -> None:
    ui.click(ui.spot(ui.ids()[1], "grab", ".pname"))  # the highlight is in Grab now
    ui.page.keyboard.press("/")  # into the search box, which is empty
    assert ui.page.evaluate("() => document.activeElement.id") == "q"
    assert ui.hint() is None
    ui.page.keyboard.press("Enter")
    assert ui.marked_ids() == []


def test_a_repaint_that_takes_the_highlighted_match_moves_it_to_the_first_match(
    ui: Ui, synth: Cockpit
) -> None:
    ids = ui.ids()
    _type_query(ui, "Player 00")
    ui.page.keyboard.press("ArrowDown")
    ui.page.keyboard.press("ArrowDown")  # the third match
    assert ui.selected()["id"] == ids[2]
    _post(synth, "/api/taken", ids[2])  # the room takes him
    ui.run(2000)  # the page's own poll tick
    ui.wait_js("id => !document.querySelector(`#bestBody tr[data-id=\"${id}\"]`)", ids[2])
    sel = ui.selected()
    assert sel["scope"] == "bestBody" and sel["id"] == ids[0], sel


def test_a_repaint_never_puts_the_highlight_into_grab_now_under_a_query(
    ui: Ui, synth: Cockpit
) -> None:
    _type_query(ui, "Player 00")
    ui.page.keyboard.press("ArrowUp")
    sel = ui.selected()
    assert sel["scope"] == "grabBody"
    _post(synth, "/api/taken", sel["id"])
    ui.run(2000)
    ui.wait_js("id => !document.querySelector(`#grabBody tr[data-id=\"${id}\"]`)", sel["id"])
    now = ui.selected()
    assert now["scope"] == "bestBody" and now["id"] == ui.ids()[0], now
    assert ui.hint() == f"↵ marks {now['name']}"


# =======================================================================================
# F3. ONE ARROW PRESS MOVES ONE ROW FROM WHERE THE HIGHLIGHT IS
# =======================================================================================
def _one_row_below(ui: Ui) -> None:
    """One press must land on the row directly under the highlighted one."""
    below = ui.page.evaluate(
        "() => { const t = document.querySelector('tr.prow.sel').nextElementSibling;"
        " return t ? t.dataset.id : null; }")
    before = ui.selected()
    assert below is not None
    ui.page.keyboard.press("ArrowDown")
    after = ui.selected()
    assert after["id"] == below, f"one press moved from {before['name']} to {after['name']}"


def test_one_arrow_press_moves_one_row_after_picks_above(ui: Ui, synth: Cockpit) -> None:
    ids = ui.ids()
    ui.page.keyboard.press("Escape")
    for _ in range(12):
        ui.page.keyboard.press("ArrowDown")
    held = ui.selected()
    assert held["id"] not in ids[2:5]
    for pid in ids[2:5]:  # the room takes three players above him
        _post(synth, "/api/taken", pid)
    ui.run(2000)  # the page's own poll tick
    ui.wait_js("id => !document.querySelector(`#bestBody tr[data-id=\"${id}\"]`)", ids[4])
    assert ui.selected()["id"] == held["id"]
    _one_row_below(ui)


def test_one_arrow_press_moves_one_row_after_a_sort(ui: Ui) -> None:
    ui.page.keyboard.press("Escape")
    for _ in range(12):
        ui.page.keyboard.press("ArrowDown")
    held = ui.selected()
    for _ in range(2):  # the second click reverses: he lands near the end
        ui.page.locator("#bestPanel thead th[data-sort='cons']").click()
    assert ui.selected()["id"] == held["id"]
    _one_row_below(ui)


def test_one_arrow_press_moves_one_row_after_a_filter(ui: Ui) -> None:
    ui.page.keyboard.press("Escape")
    for _ in range(9):
        ui.page.keyboard.press("ArrowDown")
    held = ui.selected()
    pos = ui.page.evaluate(
        "id => document.querySelector(`#bestBody tr[data-id=\"${id}\"] .c-pos`).textContent.trim()",
        held["id"])
    ui.page.locator(f"#tabs button[data-key='{pos}']").click()
    assert ui.selected()["id"] == held["id"]
    _one_row_below(ui)


# =======================================================================================
# F3 of docs/reviews/draft-page-night-2026-12-25.md: THE PAGE DRAWS EVERY ROW IT IS SENT
# =======================================================================================
def test_every_player_the_server_sends_has_a_row(ui: Ui, synth: Cockpit) -> None:
    """The server now sends the players the market prices inside the draft as well (the rows
    marked `market_only`); with the page's cap at 140 they had no row until a search, a tab or
    a sort. Opening order, no search: every id sent is drawn."""
    sent = _state(synth)["best_available"]
    assert any(p["market_only"] for p in sent)
    drawn = ui.page.evaluate(
        "() => Array.from(document.querySelectorAll('#bestBody tr.prow')).map(tr => tr.dataset.id)")
    assert [p["id"] for p in sent if p["id"] not in set(drawn)] == []
