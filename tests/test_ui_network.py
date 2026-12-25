"""The draft page when the network loses or reorders answers (review F4, F5, F6 of
docs/reviews/draft-page-2026-12-25.md).

WHY THIS FILE EXISTS. The page trusted every request to come back, once, in order. One
poll that never answered stopped all updates; a mark that never answered showed TAKEN,
recorded nothing and refused every retry in silence; an answer that landed late put a
player who had just been marked back on the board. None of that is visible to a test that
waits for a healthy server, so these tests sit between the page and its own `fetch` and
hold, delay, fail or lose answers on purpose (an init script, `NET_JS`).

The browser, cockpit boot and page helpers are test_ui_desktop.py's, by import. Real mouse
coordinates for every click; real delays (the page gives up after 8 s).

    env AUDIBLE_UI_REQUIRED=1 .venv/bin/python -m pytest -p no:cacheprovider -rs \
        tests/test_ui_network.py
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field

import pytest
from playwright.sync_api import Page

# The browser fixture and the cockpit/page helpers are the desktop suite's own.
from test_ui_desktop import (  # noqa: F401
    NOT_MY_TURN_PICKS,
    Cockpit,
    _boot,
    _page,
    board_names,
    browser,
    undo_state,
)

GIVE_UP_S = 8.0  # the page's POLL_TIMEOUT_MS / ACTION_TIMEOUT_MS
SENDING = "SENDING…"
NOT_KNOWN = re.compile(r"not known.*next update", re.I)

# ---------------------------------------------------------------------------------------
# The network, as the page sees it. Installed before the page's own script runs.
#
# A rule says what happens to the NEXT matching request:
#   hang      never reaches the server, never answers
#   lose      the server gets it and answers, the page never hears
#   hangbody  headers arrive, the body never finishes (errors only when aborted)
#   status    a made-up answer with `status`, nothing reaches the server
#   fail      a network error
#   (none)    the real answer, after `before` ms (before reaching the server) and
#             `after` ms (before the page hears it); `hold` waits for release()
# Every pending request rejects with an AbortError when the page aborts it, as a real
# fetch does -- otherwise a hang could never be given up and the test would blame the page.
# `noTicks` stops the page's 2 s poll tick, so a poll that appears is one the page chose.
# ---------------------------------------------------------------------------------------
NET_JS = """
(() => {
  const realFetch = window.fetch.bind(window);
  const realSetInterval = window.setInterval.bind(window);
  const net = window.__net = { log: [], rules: [], held: [], noTicks: false,
                               inflightState: 0, maxInflightState: 0 };
  window.setInterval = (fn, ms, ...a) =>
    realSetInterval(ms === 2000 ? () => { if (!net.noTicks) fn(...a); } : fn, ms, ...a);
  const abortErr = () => new DOMException('The operation was aborted.', 'AbortError');
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const J = { 'Content-Type': 'application/json' };
  window.fetch = function (url, opts) {
    opts = opts || {};
    const method = (opts.method || 'GET').toUpperCase();
    let pid = null;
    try { pid = (JSON.parse(opts.body || 'null') || {}).player_id ?? null; } catch (e) {}
    const ent = { url: String(url), method, pid, t0: performance.now(), t1: null,
                  status: null, outcome: 'pending', rule: null };
    net.log.push(ent);
    const isState = ent.url.includes('/api/state');
    const rule = net.rules.find(r => !r.spent && (!r.url || ent.url.includes(r.url))
      && (!r.method || r.method === method) && (r.pid === undefined || r.pid === pid));
    if (rule && rule.once) rule.spent = true;
    if (rule) ent.rule = rule.mode || 'delay';
    if (isState) net.maxInflightState = Math.max(net.maxInflightState, ++net.inflightState);
    let settled = false;
    const done = (outcome, status) => {
      if (settled) return; settled = true;
      ent.outcome = outcome; ent.status = status ?? null; ent.t1 = performance.now();
      if (isState) net.inflightState--;
    };
    const sig = opts.signal;
    return new Promise((resolve, reject) => {
      if (sig) {
        const onAbort = () => { done('aborted'); reject(abortErr()); };
        if (sig.aborted) return onAbort();
        sig.addEventListener('abort', onAbort);
      }
      (async () => {
        const mode = rule && rule.mode;
        if (rule && rule.before) await sleep(rule.before);
        if (mode === 'hang') return;
        if (mode === 'fail') { done('failed'); return reject(new TypeError('Failed to fetch')); }
        if (mode === 'status') {
          done('status', rule.status);
          return resolve(new Response(JSON.stringify({ detail: 'refused' }),
                                      { status: rule.status, headers: J }));
        }
        const resp = await realFetch(url, { ...opts, signal: undefined });
        if (mode === 'lose') return;
        if (mode === 'hangbody') {
          const stream = new ReadableStream({ start(c) {
            c.enqueue(new TextEncoder().encode('{'));
            if (sig) sig.addEventListener('abort', () => {
              try { c.error(abortErr()); } catch (e) {}
            });
          } });
          return resolve(new Response(stream, { status: 200, headers: J }));
        }
        const text = await resp.text();
        if (rule && rule.after) await sleep(rule.after);
        if (mode === 'hold') await new Promise(r => net.held.push(r));
        done('ok', resp.status);
        resolve(new Response(text, { status: resp.status, headers: J }));
      })().catch(reject);
    });
  };
  net.release = () => net.held.splice(0).forEach(f => f());
})();
"""


# ---------------------------------------------------------------------------------------
# fixtures and helpers
# ---------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def cockpit(tmp_path_factory) -> Iterator[Cockpit]:
    """One server for the file; each test starts by undoing every hand pick on it."""
    yield from _boot(tmp_path_factory.mktemp("ui-network"), NOT_MY_TURN_PICKS)


def api_post(cp: Cockpit, path: str, player_id: str) -> None:
    req = urllib.request.Request(
        cp.url + path, data=json.dumps({"player_id": player_id}).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    urllib.request.urlopen(req, timeout=5).read()


def reset_server(cp: Cockpit) -> None:
    for _ in range(50):
        u = cp.state().get("undo") or {}
        if u.get("available") is not True:
            return
        api_post(cp, "/api/taken/undo", u["player_id"])


@dataclass
class Tab:
    page: Page
    cp: Cockpit
    console: list[str] = field(default_factory=list)


@pytest.fixture
def tab(browser, cockpit) -> Iterator[Tab]:  # noqa: F811
    reset_server(cockpit)
    page, ctx = _page(browser, cockpit.url)
    ctx.add_init_script(NET_JS)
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


def add_rule(page: Page, **rule) -> None:
    page.evaluate("r => window.__net.rules.push(r)", rule)


def ticks(page: Page, on: bool) -> None:
    page.evaluate("on => { window.__net.noTicks = !on; }", on)


def net_log(page: Page, method: str | None = None, url: str | None = None) -> list[dict]:
    return page.evaluate(
        """([m, u]) => window.__net.log.filter(
             e => (!m || e.method === m) && (!u || e.url.includes(u)))""",
        [method, url],
    )


def posts(page: Page, path: str) -> list[dict]:
    return net_log(page, "POST", path)


def polls(page: Page) -> list[dict]:
    return net_log(page, "GET", "/api/state")


def row_id(page: Page, n: int) -> str:
    return page.get_attribute(f"#bestBody tr.prow:nth-child({n})", "data-id") or ""


def click_row_button(page: Page, n: int = 1, coords=None) -> None:
    """A real mouse click at the centre of row n's action button (coords read earlier when
    given, as a person aims at where the row WAS)."""
    if coords is None:
        coords = button_centre(page, n)
    page.mouse.move(*coords)
    page.mouse.click(*coords)


def button_centre(page: Page, n: int = 1) -> tuple[float, float]:
    box = page.locator(f"#bestBody tr.prow:nth-child({n}) button.mark").bounding_box()
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def click_undo(page: Page) -> None:
    box = page.locator("#undoBtn").bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.click(x, y)


def button_state(page: Page, n: int = 1) -> dict:
    return page.evaluate(
        """(n) => { const b = document.querySelector(
             '#bestBody tr.prow:nth-child(' + n + ') button.mark');
           return {text: b.textContent.trim(), done: b.classList.contains('is-done')}; }""",
        n,
    )


def note(page: Page) -> dict:
    return page.evaluate(
        """() => { const n = document.getElementById('actionNote');
                  return {text: n.textContent.trim(), err: n.classList.contains('err')}; }"""
    )


def on_board(page: Page, pid: str) -> bool:
    return page.evaluate(
        "id => !!document.querySelector('tr.prow[data-id=\"' + id + '\"]')", pid
    )


def wait_gone(page: Page, pid: str, timeout_ms: int = 5_000) -> None:
    try:
        page.wait_for_function(
            "id => !document.querySelector('tr.prow[data-id=\"' + id + '\"]')",
            arg=pid, timeout=timeout_ms,
        )
    except Exception as exc:
        raise AssertionError(f"{pid} is still on the board; net log: {net_log(page)}") from exc


def wait_back(page: Page, pid: str, timeout_ms: int = 5_000) -> None:
    try:
        page.wait_for_function(
            "id => !!document.querySelector('tr.prow[data-id=\"' + id + '\"]')",
            arg=pid, timeout=timeout_ms,
        )
    except Exception as exc:
        raise AssertionError(f"{pid} is not back on the board; net log: {net_log(page)}") from exc


def wait_undo_idle(page: Page, timeout_ms: int = 5_000) -> None:
    """Nothing left to undo and none under way (it is disabled while an undo is sent)."""
    page.wait_for_function(
        "() => { const b = document.getElementById('undoBtn');"
        " return b.disabled && b.textContent.trim() === 'Undo'; }",
        timeout=timeout_ms,
    )


def wait_note(page: Page, pattern: str, timeout_ms: int = 12_000) -> None:
    page.wait_for_function(
        "re => new RegExp(re, 'i').test(document.getElementById('actionNote').textContent)",
        arg=pattern, timeout=timeout_ms,
    )


def wait_undo_label(page: Page, label: str, timeout_ms: int = 4_000) -> None:
    page.wait_for_function(
        "l => document.getElementById('undoBtn').textContent.trim() === l",
        arg=label, timeout=timeout_ms,
    )


def watch_player(page: Page, pid: str) -> None:
    """Sample the DOM every 10 ms: did the player come back after he had gone?"""
    page.evaluate(
        """(id) => {
             const w = window.__watch = { gone: false, back: false, samples: 0 };
             const t = setInterval(() => {
               const here = !!document.querySelector('tr.prow[data-id="' + id + '"]');
               w.samples++;
               if (!here) w.gone = true; else if (w.gone) w.back = true;
             }, 10);
             w.stop = () => clearInterval(t);
           }""",
        pid,
    )


def watch_result(page: Page) -> dict:
    return page.evaluate("() => { window.__watch.stop(); return {...window.__watch}; }")


def watch_button(page: Page, n: int = 1) -> None:
    """Record every state row n's button passes through (text, done style)."""
    page.evaluate(
        """(n) => {
             const b = document.querySelector(
               '#bestBody tr.prow:nth-child(' + n + ') button.mark');
             const seen = window.__btnSeen = [
               {text: b.textContent.trim(), done: b.classList.contains('is-done')}];
             new MutationObserver(() => seen.push(
               {text: b.textContent.trim(), done: b.classList.contains('is-done')}))
               .observe(b, {attributes: true, childList: true, subtree: true, characterData: true});
           }""",
        n,
    )


def button_seen(page: Page) -> list[dict]:
    return page.evaluate("() => window.__btnSeen")


def pause_resume(page: Page) -> None:
    page.click("#pauseBtn")
    page.click("#pauseBtn")


# ---------------------------------------------------------------------------------------
# F4. A poll without an answer is given up
# ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["hang", "hangbody"])
def test_a_poll_without_an_answer_is_given_up_and_updates_go_on(tab: Tab, mode: str) -> None:
    """Review F4: one unanswered GET /api/state stopped all polling for good. `hangbody` is
    the answer whose headers came and whose body never ends: the give-up must cover it."""
    page = tab.page
    add_rule(page, url="/api/state", method="GET", mode=mode, once=True)
    page.wait_for_function(
        "() => window.__net.log.some(e => e.rule && e.url.includes('/api/state'))",
        timeout=6_000,
    )
    t_hang = time.monotonic()
    before = page.inner_text("#pickNo")
    api_post(tab.cp, "/api/taken", row_id(page, 1))  # the draft moves on meanwhile

    page.wait_for_function(
        "b => document.getElementById('pickNo').textContent.trim() !== b",
        arg=before.strip(), timeout=12_000,
    )
    assert time.monotonic() - t_hang < 12.0
    hung = next(e for e in polls(page) if e["rule"])
    assert hung["outcome"] == "aborted", hung
    held_s = (hung["t1"] - hung["t0"]) / 1000
    assert GIVE_UP_S - 0.5 <= held_s <= GIVE_UP_S + 1.0, held_s
    # counted as a failed poll like any other
    assert any("poll failed" in m for m in tab.console), tab.console
    assert page.evaluate("() => window.__net.maxInflightState") <= 1


def test_resume_after_a_pause_asks_at_once_even_when_a_poll_hangs(tab: Tab) -> None:
    """Review F4: Pause/Resume sent nothing while a poll hung. And the abort the page
    makes itself is not a failed poll; two polls are never under way at once."""
    page = tab.page
    ticks(page, False)
    add_rule(page, url="/api/state", method="GET", mode="hang", once=True)
    pause_resume(page)  # the resume's poll is the one that hangs
    page.wait_for_function(
        "() => window.__net.log.some(e => e.rule && e.url.includes('/api/state'))",
        timeout=3_000,
    )
    n_before = len(polls(page))
    before = page.inner_text("#pickNo")
    api_post(tab.cp, "/api/taken", row_id(page, 1))
    t_resume = time.monotonic()
    pause_resume(page)
    page.wait_for_function(
        "n => window.__net.log.filter(e => e.url.includes('/api/state')).length > n",
        arg=n_before, timeout=1_500,
    )
    assert time.monotonic() - t_resume < 1.5
    page.wait_for_function(
        "b => document.getElementById('pickNo').textContent.trim() !== b",
        arg=before.strip(), timeout=3_000,
    )
    hung = next(e for e in polls(page) if e["rule"])
    assert hung["outcome"] == "aborted", hung
    assert not any("poll failed" in m for m in tab.console), tab.console
    assert page.evaluate("() => window.__net.maxInflightState") <= 1


# ---------------------------------------------------------------------------------------
# F5. A mark or undo without an answer
# ---------------------------------------------------------------------------------------
def test_a_mark_never_answered_says_so_and_can_be_retried(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    victim = board_names(page)[0]
    pid = row_id(page, 1)
    add_rule(page, url="/api/taken", method="POST", mode="hang", once=True)
    coords = button_centre(page, 1)
    t_click = time.monotonic()
    click_row_button(page, 1, coords)

    # under way: its button says so, in words that are not the done state
    page.wait_for_function(
        "() => document.querySelector('#bestBody tr.prow button.mark')"
        ".textContent.trim() !== 'TAKEN'",
        timeout=1_000,
    )
    st = button_state(page, 1)
    assert st == {"text": SENDING, "done": False}, st
    # the row accepts no second mark: not by the button, not by a double click on the name
    page.wait_for_timeout(300)
    click_row_button(page, 1, coords)
    box = page.locator("#bestBody tr.prow").first.bounding_box()
    assert box is not None
    page.mouse.dblclick(box["x"] + 60, box["y"] + box["height"] / 2)
    page.wait_for_timeout(300)
    assert len(posts(page, "/api/taken")) == 1

    # given up after ~8 s: the note says it is not known, the row can be marked again
    wait_note(page, NOT_KNOWN.pattern, timeout_ms=10_000)
    assert GIVE_UP_S - 0.5 <= time.monotonic() - t_click <= GIVE_UP_S + 1.5
    assert button_state(page, 1) == {"text": "TAKEN", "done": False}
    # ... and a poll is sent at once (the tick is off, so this one is the page's choice)
    first = posts(page, "/api/taken")[0]
    assert first["outcome"] == "aborted"
    n_polls = len(polls(page))
    page.wait_for_timeout(500)
    later = polls(page)
    assert len(later) > n_polls - 1
    assert any(0 <= p["t0"] - first["t1"] < 300 for p in later), (first, later[-3:])

    coords = button_centre(page, 1)  # the dblclick scrolled the row into view: aim afresh
    click_row_button(page, 1, coords)
    wait_gone(page, pid, 5_000)
    assert len(posts(page, "/api/taken")) == 2
    wait_undo_label(page, f"Undo: {victim}")
    assert note(page)["text"] == f"Marked taken: {victim}"


def test_the_done_style_appears_only_after_the_answer(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    victim, victim_id = board_names(page)[0], row_id(page, 1)
    add_rule(page, url="/api/taken", method="POST", after=900, once=True)
    watch_button(page, 1)
    click_row_button(page, 1)
    page.wait_for_timeout(500)
    assert button_state(page, 1) == {"text": SENDING, "done": False}
    assert not any(s["done"] for s in button_seen(page)), button_seen(page)
    wait_note(page, "Marked taken", timeout_ms=3_000)
    seen = button_seen(page)
    assert any(s["done"] and s["text"] == "TAKEN" for s in seen), seen
    # a mark made with the pointer holds the screen: he leaves 1.2 s after the click, not at once
    wait_gone(page, victim_id, 5_000)
    assert victim not in board_names(page)


@pytest.mark.parametrize("status", [422, 500])
def test_a_refused_mark_shows_the_red_note_and_no_done_style(tab: Tab, status: int) -> None:
    page = tab.page
    ticks(page, False)
    victim = board_names(page)[0]
    add_rule(page, url="/api/taken", method="POST", mode="status", status=status, once=True)
    watch_button(page, 1)
    click_row_button(page, 1)
    wait_note(page, "failed", timeout_ms=3_000)
    page.wait_for_timeout(1_500)  # the old flash lasted 1.2 s after the failure
    n = note(page)
    assert n["err"] and victim in n["text"], n
    assert not any(s["done"] for s in button_seen(page)), button_seen(page)
    assert button_state(page, 1) == {"text": "TAKEN", "done": False}
    assert undo_state(page)["disabled"] is True


def test_a_mark_whose_answer_is_lost_though_the_server_recorded_it(tab: Tab) -> None:
    """Within one poll of the give-up the row is gone and Undo names him."""
    page = tab.page
    ticks(page, False)
    victim = board_names(page)[0]
    pid = row_id(page, 1)
    add_rule(page, url="/api/taken", method="POST", mode="lose", once=True)
    click_row_button(page, 1)
    wait_note(page, NOT_KNOWN.pattern, timeout_ms=10_000)
    assert tab.cp.state()["undo"]["player_id"] == pid  # the server did record him
    wait_gone(page, pid, 1_500)
    wait_undo_label(page, f"Undo: {victim}", timeout_ms=1_500)
    assert undo_state(page)["disabled"] is False


def test_a_retry_after_a_lost_answer_records_nothing_twice(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    victim = board_names(page)[0]
    pid = row_id(page, 1)
    coords = button_centre(page, 1)
    add_rule(page, url="/api/taken", method="POST", mode="lose", once=True)
    click_row_button(page, 1, coords)
    # the tick is off, so the next poll is the one the give-up sends; it takes 1.5 s to
    # reach the server, so the row is still on the board when he is clicked again
    add_rule(page, url="/api/state", method="GET", before=1_500, once=True)
    wait_note(page, NOT_KNOWN.pattern, timeout_ms=10_000)
    assert on_board(page, pid)
    click_row_button(page, 1, coords)
    wait_gone(page, pid, 5_000)
    page.wait_for_timeout(2_000)  # let any held poll land; it must not bring him back
    assert not on_board(page, pid)
    wait_undo_label(page, f"Undo: {victim}")
    click_undo(page)
    wait_undo_idle(page)
    assert on_board(page, pid)
    assert tab.cp.state()["undo"].get("available") is not True  # one pick, one undo


def test_a_lost_mark_on_top_of_an_earlier_mark_never_undoes_the_earlier_player(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    a_name, a_id = board_names(page)[0], row_id(page, 1)
    click_row_button(page, 1)
    wait_undo_label(page, f"Undo: {a_name}")
    wait_gone(page, a_id, 5_000)  # a pointer mark holds the screen: he leaves 1.2 s after the click
    b_name, b_id = board_names(page)[0], row_id(page, 1)
    add_rule(page, url="/api/taken", method="POST", mode="lose", pid=b_id, once=True)
    click_row_button(page, 1)
    wait_note(page, NOT_KNOWN.pattern, timeout_ms=10_000)
    # the next applied state's `undo` replaces the page's own stack: B is the last pick
    wait_undo_label(page, f"Undo: {b_name}", timeout_ms=2_000)
    click_undo(page)
    wait_back(page, b_id, 5_000)
    undos = posts(page, "/api/taken/undo")
    assert [u["pid"] for u in undos] == [b_id], undos
    assert not on_board(page, a_id), "the earlier player was taken back"
    wait_undo_label(page, f"Undo: {a_name}")


def test_a_lost_undo_on_top_of_an_earlier_mark_never_takes_back_the_wrong_player(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    a_name, a_id = board_names(page)[0], row_id(page, 1)
    click_row_button(page, 1)
    wait_undo_label(page, f"Undo: {a_name}")
    wait_gone(page, a_id, 5_000)  # a pointer mark holds the screen: he leaves 1.2 s after the click
    b_name, b_id = board_names(page)[0], row_id(page, 1)
    click_row_button(page, 1)
    wait_undo_label(page, f"Undo: {b_name}")

    add_rule(page, url="/api/taken/undo", method="POST", mode="lose", once=True)
    t_click = time.monotonic()
    click_undo(page)
    # while it is under way the button says so, and takes no second undo
    page.wait_for_timeout(300)
    assert undo_state(page) == {"present": True, "disabled": True, "label": "Undoing…"}
    click_undo(page)
    wait_note(page, NOT_KNOWN.pattern, timeout_ms=10_000)
    assert GIVE_UP_S - 0.5 <= time.monotonic() - t_click <= GIVE_UP_S + 1.5
    assert len(posts(page, "/api/taken/undo")) == 1

    # the server did undo B: its `undo` now names A, so the page's stack must too
    wait_undo_label(page, f"Undo: {a_name}", timeout_ms=2_000)
    assert on_board(page, b_id) and not on_board(page, a_id)
    click_undo(page)
    wait_back(page, a_id, 5_000)
    assert [u["pid"] for u in posts(page, "/api/taken/undo")] == [b_id, a_id]


# ---------------------------------------------------------------------------------------
# F6. Answers are applied in the order the requests were sent
# ---------------------------------------------------------------------------------------
def test_c1_the_first_of_two_marks_answered_last_does_not_bring_the_second_back(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    names = board_names(page)
    a_name, b_name = names[0], names[1]
    a_id, b_id = row_id(page, 1), row_id(page, 2)
    c1, c2 = button_centre(page, 1), button_centre(page, 2)
    add_rule(page, url="/api/taken", method="POST", pid=a_id, after=700, once=True)
    watch_player(page, b_id)
    click_row_button(page, 1, c1)
    page.wait_for_timeout(100)
    click_row_button(page, 2, c2)

    page.wait_for_timeout(300)  # B answered, A's answer still held
    assert note(page)["text"] == f"Marked taken: {b_name}"
    wait_undo_label(page, f"Undo: {b_name}", timeout_ms=500)
    page.wait_for_timeout(1_000)  # A's older answer has landed
    w = watch_result(page)
    assert w["gone"] and not w["back"], f"B came back on the board: {w}"
    assert not on_board(page, b_id) and not on_board(page, a_id)
    assert note(page)["text"] == f"Marked taken: {b_name}", note(page)
    assert undo_state(page)["label"] == f"Undo: {b_name}"
    assert a_name != b_name


def test_c3_a_poll_that_started_before_a_mark_does_not_bring_him_back(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    victim, pid = board_names(page)[0], row_id(page, 1)
    # a poll that reads the server before the mark and is heard 600 ms later
    add_rule(page, url="/api/state", method="GET", after=600, once=True)
    watch_player(page, pid)
    pause_resume(page)
    click_row_button(page, 1)
    page.wait_for_timeout(1_300)
    w = watch_result(page)
    assert w["gone"] and not w["back"], f"the marked player came back: {w}"
    assert note(page)["text"] == f"Marked taken: {victim}"
    assert page.evaluate("() => window.__net.maxInflightState") <= 2


def test_a_poll_that_overtakes_a_mark_drops_the_marks_state_but_not_its_news(tab: Tab) -> None:
    """The mark reaches the server late; a poll sent after it reads the server first and
    is applied. The mark's own state is older and is dropped: its note and Undo entry are
    still handled, the page asks at once, and until that answer lands he is not shown live."""
    page = tab.page
    ticks(page, False)
    victim, pid = board_names(page)[0], row_id(page, 1)
    add_rule(page, url="/api/taken", method="POST", before=700, once=True)
    click_row_button(page, 1)
    pause_resume(page)  # the poll is sent after the mark, reaches the server before it
    page.wait_for_function(
        "() => window.__net.log.filter(e => e.method === 'GET' && e.outcome === 'ok').length >= 1"
        " && window.__net.log.some(e => e.method === 'GET' && e.t0 > "
        "window.__net.log.find(x => x.method === 'POST').t0 && e.outcome === 'ok')",
        timeout=3_000,
    )
    assert on_board(page, pid)  # the poll's state still lists him
    n_polls = len(polls(page))
    add_rule(page, url="/api/state", method="GET", before=1_500, once=True)
    page.wait_for_function(  # the mark's answer: note + Undo entry
        "() => /Marked taken/.test(document.getElementById('actionNote').textContent)",
        timeout=3_000,
    )
    assert undo_state(page)["label"] == f"Undo: {victim}"
    # a pointer mark holds the screen: he stands there (dead, in the done style) and leaves
    # 1.2 s after the click -- never back to a live row from the poll's older state
    assert page.evaluate(
        "id => { const b = document.querySelector('tr.prow[data-id=\"' + id + '\"] button.mark');"
        " return !b || b.classList.contains('is-done'); }", pid
    ), "a player whose mark was answered 2xx is shown as live"
    wait_gone(page, pid, 5_000)
    page.wait_for_timeout(300)
    assert len(polls(page)) == n_polls + 1, "the page did not poll at once"
    page.wait_for_timeout(1_800)  # the held poll lands: still gone
    assert not on_board(page, pid)


def test_two_marks_answered_in_reverse_order_then_two_undos(tab: Tab) -> None:
    page = tab.page
    ticks(page, False)
    a_name, b_name = board_names(page)[:2]
    a_id, b_id = row_id(page, 1), row_id(page, 2)
    c1, c2 = button_centre(page, 1), button_centre(page, 2)
    add_rule(page, url="/api/taken", method="POST", pid=a_id, after=700, once=True)
    click_row_button(page, 1, c1)
    page.wait_for_timeout(100)
    click_row_button(page, 2, c2)
    page.wait_for_timeout(1_200)
    # both recorded, once each; the latest pick (B) is the one Undo names
    wait_undo_label(page, f"Undo: {b_name}", timeout_ms=500)
    click_undo(page)
    wait_undo_label(page, f"Undo: {a_name}", timeout_ms=3_000)
    assert on_board(page, b_id) and not on_board(page, a_id)
    click_undo(page)
    wait_undo_idle(page)
    assert [u["pid"] for u in posts(page, "/api/taken/undo")] == [b_id, a_id]
    assert on_board(page, a_id) and on_board(page, b_id)
    assert note(page)["text"] == f"Undone: {a_name}"
