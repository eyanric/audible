"""Fetch -> match -> classify -> store, and the background loop that drives it.

NOT A CRONJOB, and the reason is infrastructural rather than stylistic: `ceph-block` is
RWO/RBD and node-scoped, so a CronJob pod and the Deployment pod cannot both hold the news
volume. The poll therefore lives inside the process that already has it mounted.

NEWS NEVER GATES THE BOARD. Every failure here is logged and swallowed. `/healthz` gains a
`news` block so the state is visible, but it is reporting, not readiness -- a dead website
must never be able to make the cockpit look unhealthy on a draft night.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass

from ..adapters.feeds import Feed, FeedAdapter, load_feeds
from .classify import classify
from .entities import PlayerIndex
from .store import NewsStore

log = logging.getLogger(__name__)

ENV_POLL_ENABLED = "AUDIBLE_NEWS_POLL"
DEFAULT_INTERVAL_S = 900.0


def poll_enabled() -> bool:
    return os.environ.get(ENV_POLL_ENABLED, "0").strip().lower() in ("1", "true", "yes", "on")


@dataclass(slots=True)
class PollResult:
    feed_id: str
    fetched: int
    inserted: int
    skipped: int
    matched: int
    error: str | None = None
    # False when the outcome could not be written to the store either (a full disk): the
    # store then knows nothing of this poll, and only the poller's memory has the error.
    recorded: bool = True


def _record(store: NewsStore, feed_id: str, **kw) -> bool:
    """`store.record_poll`, but a store that cannot take it is a False, not an exception."""
    try:
        store.record_poll(feed_id, **kw)
    except Exception as exc:  # noqa: BLE001 -- the store may be the thing that is broken
        log.warning("feed %s: could not record the poll: %s", feed_id, exc)
        return False
    return True


def poll_feed(
    feed: Feed, adapter: FeedAdapter, index: PlayerIndex | None, store: NewsStore
) -> PollResult:
    """One feed, end to end. Never raises."""
    try:
        items = adapter.fetch(feed)
    except Exception as exc:  # noqa: BLE001 -- a poll loop must survive any website
        log.warning("feed %s failed: %s", feed.id, exc)
        error = str(exc)
        return PollResult(feed.id, 0, 0, 0, 0, error=error,
                          recorded=_record(store, feed.id, ok=False, error=error))

    rows: list[dict[str, object]] = []
    matched = 0
    try:
        for item in items:
            player_id = None
            confidence = None
            if index is not None:
                m = index.match(item.title, item.body)
                player_id, confidence = m.player_id, m.confidence
                if player_id:
                    matched += 1
            c = classify(item.title, item.body)
            rows.append({
                "guid": item.guid, "feed_id": item.feed_id, "title": item.title,
                "body": item.body, "link": item.link, "published_at": item.published_at,
                "player_id": player_id, "match_confidence": confidence,
                "event_type": c.event_type, "severity": c.severity, "raw": item.raw,
            })
        inserted, skipped = store.upsert(rows)
    except Exception as exc:  # noqa: BLE001 -- one feed's store failure must not stop the rest
        # The adapter already remembered this answer's ETag/Last-Modified, and the feed would
        # now answer 304 to "have I seen this": the items would never come again.
        adapter.forget_validators(feed.id)
        error = f"store write failed: {type(exc).__name__}: {exc}"
        log.warning("feed %s: %s", feed.id, error)
        return PollResult(feed.id, len(items), 0, 0, matched, error=error,
                          recorded=_record(store, feed.id, ok=False, error=error))
    # An empty fetch is ambiguous -- unchanged feed, or dead website. Ask the adapter which,
    # or /healthz reports a rolling last_success straight through an outage.
    failure = adapter.last_error(feed.id)
    recorded = _record(store, feed.id, ok=failure is None, items=inserted, error=failure)
    return PollResult(feed.id, len(items), inserted, skipped, matched, error=failure,
                      recorded=recorded)


def poll_once(
    *, store: NewsStore | None = None, index: PlayerIndex | None = None,
    feeds: list[Feed] | None = None, adapter: FeedAdapter | None = None,
) -> list[PollResult]:
    store = store or NewsStore()
    feeds = feeds if feeds is not None else load_feeds()
    owns_adapter = adapter is None
    adapter = adapter or FeedAdapter()
    try:
        return [poll_feed(f, adapter, index, store) for f in feeds]
    finally:
        if owns_adapter:
            adapter.close()


class NewsPoller:
    """Background thread for `serve`. Per-feed intervals; one slow feed delays only itself."""

    def __init__(self, store: NewsStore | None = None, index: PlayerIndex | None = None) -> None:
        self._store = store or NewsStore()
        self._index = index
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next: dict[str, float] = {}
        # Errors the store could not take (a full disk). Kept here so `health()` still says
        # why; cleared by the next poll of that feed that the store did record.
        self._unrecorded: dict[str, tuple[float, str]] = {}

    def start(self) -> None:
        if not poll_enabled():
            log.info("news polling disabled (set %s=1 to enable)", ENV_POLL_ENABLED)
            return
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="news-poll", daemon=True)
        self._thread.start()
        log.info("news polling started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None

    def _run(self) -> None:
        feeds = load_feeds()
        with FeedAdapter() as adapter:
            while not self._stop.is_set():
                now = time.time()
                for feed in feeds:
                    if self._stop.is_set():
                        break
                    if self._next.get(feed.id, 0.0) > now:
                        continue
                    try:
                        result = poll_feed(feed, adapter, self._index, self._store)
                        if result.recorded:
                            self._unrecorded.pop(feed.id, None)
                        elif result.error:
                            self._unrecorded[feed.id] = (time.time(), result.error)
                        log.info("news %s: %d fetched, %d new, %d matched",
                                 feed.id, result.fetched, result.inserted, result.matched)
                    except Exception as exc:  # noqa: BLE001 -- never kill the thread
                        log.warning("news poll for %s raised: %s", feed.id, exc)
                    self._next[feed.id] = time.time() + (
                        feed.poll_interval_s or DEFAULT_INTERVAL_S)
                self._stop.wait(30.0)

    def health(self) -> dict[str, object]:
        """The store's block, with the errors the store could not take laid over it."""
        try:
            block = self._store.health()
        except Exception as exc:  # noqa: BLE001 -- a broken store is itself the news here
            block = {"error": f"store unreadable: {type(exc).__name__}: {exc}", "feeds": {}}
        feeds = block.get("feeds")
        if self._unrecorded and isinstance(feeds, dict):
            for feed_id, (at, error) in dict(self._unrecorded).items():
                known = feeds.get(feed_id)
                entry: dict[str, object] = dict(known) if isinstance(known, dict) else {
                    "last_success": None, "last_error": None, "items_seen": 0}
                entry["last_error"] = error
                entry["last_attempt"] = at
                feeds[feed_id] = entry
        return block
