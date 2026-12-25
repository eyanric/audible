"""F13 and F17: what counts as a failed answer, and which charset reads the bytes."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from audible.adapters.feeds import Feed, FeedAdapter
from audible.news.poll import poll_feed
from audible.news.store import NewsStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "news"

GOOD = """<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>
<item><guid>g1</guid><title>Puka Nacua: ruled out for Sunday</title><link>https://e.test/1</link>
<description>Nacua (groin) will not play.</description></item>
<item><guid>g2</guid><title>Josh Jacobs: limited in practice</title><link>https://e.test/2</link>
<description>Jacobs is limited.</description></item>
</channel></rss>"""


def _feed():
    return Feed(id="t", url="https://example.test/rss", name="t", enabled=True,
                poll_interval_s=900, kind="player_news")


@pytest.fixture()
def store(tmp_path):
    return NewsStore(tmp_path / "news.sqlite3")


def _poll_twice(store, make_response):
    """Two polls against a feed that sends an ETag; returns (first, second, requests)."""
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("if-none-match"))
        return make_response(request)

    with FeedAdapter(transport=httpx.MockTransport(handler)) as adapter:
        first = poll_feed(_feed(), adapter, None, store)
        second = poll_feed(_feed(), adapter, None, store)
    return first, second, seen


@pytest.mark.parametrize("label,body,words", [
    ("empty", "", "empty"),
    ("html", "<html><head><title>Just a moment...</title></head><body>Denied</body></html>",
     "not a feed"),
    ("plain text", "this is not xml at all", "not a feed"),
    ("cut before the first item", GOOD[: GOOD.index("<item>") + 20], "cut off"),
])
def test_a_200_that_is_not_a_whole_feed_is_a_failed_poll(store, label, body, words):
    first, second, seen = _poll_twice(
        store, lambda r: httpx.Response(200, text=body, headers={"ETag": '"v1"'}))
    assert first.error and words in first.error.lower(), (label, first.error)
    state = store.health()["feeds"]["t"]
    assert state["last_success"] is None and state["last_error"] == second.error
    assert seen == [None, None], "a failed answer's ETag must not be remembered"


def test_a_cut_keeps_the_whole_items_and_drops_the_one_it_falls_in(store):
    cut = GOOD.replace(
        "</channel></rss>",
        "<item><guid>g3</guid><title>Jose Alvarez: lim")
    first, _second, seen = _poll_twice(
        store, lambda r: httpx.Response(200, text=cut, headers={"ETag": '"v1"'}))
    assert first.error and "cut off" in first.error.lower()
    assert first.inserted == 2
    titles = sorted(i.title for i in store.recent(hours=24 * 365 * 10, now=None))
    assert titles == ["Josh Jacobs: limited in practice", "Puka Nacua: ruled out for Sunday"]
    assert seen == [None, None]


def test_a_well_formed_channel_without_items_is_a_success(store):
    empty = "<rss version='2.0'><channel><title>quiet</title></channel></rss>"
    first, _second, seen = _poll_twice(
        store, lambda r: httpx.Response(200, text=empty, headers={"ETag": '"v1"'}))
    assert first.error is None
    assert seen[1] == '"v1"', "a good answer's ETag is remembered"


def test_bozo_and_content_type_alone_do_not_fail_a_feed(store):
    """malformed.xml is a real fixture shape: bad entity, junk date; served as text/html."""
    body = (FIXTURES / "malformed.xml").read_bytes()
    first, _second, _seen = _poll_twice(
        store, lambda r: httpx.Response(200, content=body, headers={"Content-Type": "text/html"}))
    assert first.error is None and first.inserted == 2


@pytest.mark.parametrize("name", ["rotowire_news", "espn_nfl", "reddit_ff_atom"])
def test_the_fixtures_are_successes(store, name):
    body = (FIXTURES / f"{name}.xml").read_bytes()
    first, _second, _seen = _poll_twice(store, lambda r: httpx.Response(200, content=body))
    assert first.error is None and first.fetched > 0


# --- F17 ---------------------------------------------------------------------------

LATIN1 = ('<?xml version="1.0" encoding="ISO-8859-1"?><rss version="2.0"><channel>'
          "<item><guid>g1</guid><title>Jos\xe9 Alvarez: ruled out for Sunday</title></item>"
          "</channel></rss>").encode("latin-1")


def _titles(store):
    return [i.title for i in store.recent(hours=24, now=None)]


def test_a_charset_only_in_the_xml_declaration_is_honoured(store):
    first, _s, _seen = _poll_twice(store, lambda r: httpx.Response(200, content=LATIN1))
    assert first.error is None
    assert _titles(store) == ["José Alvarez: ruled out for Sunday"]


def test_a_charset_in_the_http_header_still_wins(store):
    """The XML declaration says Latin-1, the bytes are UTF-8, the header says UTF-8."""
    body = LATIN1.decode("latin-1").encode("utf-8")
    _poll_twice(store, lambda r: httpx.Response(
        200, content=body, headers={"Content-Type": "application/rss+xml; charset=utf-8"}))
    assert _titles(store) == ["José Alvarez: ruled out for Sunday"]


def test_a_header_charset_beats_a_different_declaration_the_other_way(store):
    """UTF-8 declared, bytes are Latin-1, the header says Latin-1: the header decides."""
    body = LATIN1.replace(b"ISO-8859-1", b"UTF-8")
    _poll_twice(store, lambda r: httpx.Response(
        200, content=body, headers={"Content-Type": "application/xml; charset=ISO-8859-1"}))
    assert _titles(store) == ["José Alvarez: ruled out for Sunday"]
