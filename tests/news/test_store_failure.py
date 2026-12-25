"""F4: a failed store write is a failed poll, never an exception, and the items come again."""

from __future__ import annotations

import httpx
import pytest

from audible.adapters.feeds import Feed, FeedAdapter
from audible.news.poll import ENV_POLL_ENABLED, NewsPoller, poll_feed, poll_once
from audible.news.store import NewsStore

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><guid>g1</guid><title>Puka Nacua ruled out for Sunday</title>
<link>https://example.test/1</link><description>The Rams WR will not play.</description></item>
</channel></rss>"""


def _feed(fid="f1", url=None):
    return Feed(id=fid, url=url or f"https://example.test/{fid}", name=fid,
                enabled=True, poll_interval_s=900, kind="player_news")


class FlakyStore(NewsStore):
    """Fails `upsert` for the feeds in `bad` (a full disk, a locked file)."""

    bad: set[str] = set()
    record_fails = False

    def upsert(self, rows):
        rows = list(rows)
        if any(r["feed_id"] in self.bad for r in rows):
            raise OSError("database or disk is full")
        return super().upsert(rows)

    def record_poll(self, feed_id, **kw):
        if self.record_fails and feed_id in self.bad:
            raise OSError("database or disk is full")
        return super().record_poll(feed_id, **kw)


def _etag_handler(seen):
    """A feed that honours If-None-Match, like CBS does."""
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("if-none-match"),
                     request.headers.get("if-modified-since")))
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, text=RSS, headers={
            "ETag": '"v1"', "Last-Modified": "Fri, 25 Dec 2026 10:00:00 GMT"})
    return handler


@pytest.fixture()
def store(tmp_path):
    s = FlakyStore(tmp_path / "news.sqlite3")
    s.bad = set()
    s.record_fails = False
    return s


def test_a_failed_write_is_a_failed_poll_and_the_items_come_again(store):
    seen: list = []
    store.bad = {"f1"}
    with FeedAdapter(transport=httpx.MockTransport(_etag_handler(seen))) as adapter:
        first = poll_feed(_feed(), adapter, None, store)  # must not raise
        assert first.error and "disk is full" in first.error
        state = store.health()["feeds"]["f1"]
        assert state["last_error"] and "disk is full" in state["last_error"]
        assert state["last_success"] is None

        store.bad = set()
        second = poll_feed(_feed(), adapter, None, store)

    assert seen[1][1:] == (None, None), "the remembered ETag/Last-Modified must be dropped"
    assert (second.fetched, second.inserted, second.error) == (1, 1, None)
    assert store.stats()["total"] == 1
    assert store.health()["feeds"]["f1"]["last_error"] is None


def test_two_feeds_do_not_affect_each_other(store):
    seen: list = []
    store.bad = {"a"}
    feeds = [_feed("a"), _feed("b")]
    with FeedAdapter(transport=httpx.MockTransport(_etag_handler(seen))) as adapter:
        results = poll_once(store=store, index=None, feeds=feeds, adapter=adapter)
        by_id = {r.feed_id: r for r in results}
        assert by_id["a"].error and by_id["b"].error is None and by_id["b"].inserted == 1
        health = store.health()["feeds"]
        assert health["a"]["last_error"] and health["b"]["last_error"] is None

        store.bad = set()
        poll_once(store=store, index=None, feeds=feeds, adapter=adapter)

    second_round = {path: inm for path, inm, _ in seen[2:]}
    assert second_round["/a"] is None, "feed a lost its validators"
    assert second_round["/b"] == '"v1"', "feed b keeps its own"


def test_when_the_store_cannot_take_the_error_the_poller_keeps_it(store, monkeypatch):
    """A full disk: record_poll fails too. NewsPoller.health() still says why."""
    import time

    import audible.news.poll as poll_mod

    store.bad = {"f1"}
    store.record_fails = True
    monkeypatch.setenv(ENV_POLL_ENABLED, "1")
    monkeypatch.setattr(poll_mod, "load_feeds", lambda **kw: [_feed()])
    monkeypatch.setattr(
        poll_mod, "FeedAdapter",
        lambda: FeedAdapter(transport=httpx.MockTransport(_etag_handler([]))))
    poller = NewsPoller(store=store)
    poller.start()
    try:
        deadline = time.time() + 5
        block: dict = {}
        while time.time() < deadline:
            block = poller.health()
            if block.get("feeds", {}).get("f1", {}).get("last_error"):
                break
            time.sleep(0.05)
    finally:
        poller.stop()
    assert "disk is full" in str(block["feeds"]["f1"]["last_error"])


def test_poll_feed_does_not_raise_when_nothing_can_be_written(store):
    store.bad = {"f1"}
    store.record_fails = True
    with FeedAdapter(transport=httpx.MockTransport(_etag_handler([]))) as adapter:
        result = poll_feed(_feed(), adapter, None, store)
    assert result.error and "disk is full" in result.error
