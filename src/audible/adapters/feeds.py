"""NFL news feeds: registry, conditional fetch, and parse.

READ-ONLY, like every adapter here. Nothing in this module writes to any platform.

CONDITIONAL GET, MEASURED. The house pattern is `SleeperAdapter.get_draft_picks`: send
`If-None-Match`, handle a 304 with an empty body, and keep the previous payload. That is
mirrored here, but with an honest caveat recorded at probe time on 2026-08-31: of the six
live feeds, only CBS served an `ETag` and **none** served `Last-Modified`. So the
conditional path is mostly inert against today's sources. It costs one header and it is
correct the moment a feed starts honouring it, which is why it is here rather than absent.

A feed that errors is logged and skipped. One bad feed never fails a poll -- news is a
convenience, and the board must not care whether a website is up.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import logging
import re
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "audible/0.1 (+personal)"
FEEDS_TOML = Path(__file__).resolve().parents[1] / "config" / "feeds.toml"
DEFAULT_TIMEOUT_S = 20.0


@dataclass(frozen=True, slots=True)
class Feed:
    id: str
    url: str
    name: str
    enabled: bool
    poll_interval_s: int
    kind: str  # "player_news" | "articles"


@dataclass(slots=True)
class FeedItem:
    """One entry, normalised across RSS 2.0 and Atom."""

    feed_id: str
    guid: str
    title: str
    body: str
    link: str
    published_at: float | None  # epoch seconds, UTC
    raw: str


@dataclass(slots=True)
class ProbeResult:
    feed_id: str
    url: str
    status: int | None
    content_type: str
    parses: str  # "rss" | "atom" | "unparseable" | "-"
    items: int
    newest_age_h: float | None
    etag: bool
    last_modified: bool
    error: str | None = None

    @property
    def healthy(self) -> bool:
        """Live enough to build on: parses, has items, and one is younger than a day."""
        return (
            self.status == 200
            and self.parses in ("rss", "atom")
            and self.items > 0
            and self.newest_age_h is not None
            and self.newest_age_h < 24.0
        )


def load_feeds(path: Path | None = None, *, include_disabled: bool = False) -> list[Feed]:
    """The registry. `enabled` is set by the probe, never by hand-optimism."""
    with (path or FEEDS_TOML).open("rb") as fh:
        raw = tomllib.load(fh)
    feeds = [
        Feed(
            id=str(f["id"]), url=str(f["url"]), name=str(f.get("name") or f["id"]),
            enabled=bool(f.get("enabled", False)),
            poll_interval_s=int(f.get("poll_interval_s", 900)),
            kind=str(f.get("kind") or "articles"),
        )
        for f in raw.get("feed", [])
    ]
    return feeds if include_disabled else [f for f in feeds if f.enabled]


_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}

# Zone names that mean one thing everywhere: the RFC 822 set, plus UTC. Anything else
# (EEST, BST, IST, a military letter) is read differently in different places, so a date
# that carries one is stored as unknown rather than guessed. Hours from UTC.
_ZONES = {
    "ut": 0, "utc": 0, "gmt": 0, "z": 0,
    "est": -5, "edt": -4, "cst": -6, "cdt": -5, "mst": -7, "mdt": -6, "pst": -8, "pdt": -7,
}

# RFC 822 / 2822, with the 12-hour variant Rotowire serves: `Sun, 30 Aug 2026 4:29:00 PM PDT`.
_RFC_DATE = re.compile(
    r"^\s*(?:[A-Za-z]{3,9},?\s+)?(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{2,4})\s+"
    r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(?:([AaPp][Mm])(?![A-Za-z]))?\s*(\S*)\s*$")
# ISO 8601 / W3C-DTF, as Atom serves it.
_ISO_DATE = re.compile(
    r"^\s*(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?"
    r"\s*(Z|z|[+-]\d{2}(?::?\d{2})?)?\s*$")
_NUMERIC_ZONE = re.compile(r"^([+-])(\d{2}):?(\d{2})?$")


def _zone_offset(zone: str) -> timedelta | None:
    """Offset of a zone token, or None when it is absent or not certain."""
    if not zone:
        return None
    named = _ZONES.get(zone.lower())
    if named is not None:
        return timedelta(hours=named)
    m = _NUMERIC_ZONE.match(zone)
    if not m:
        return None
    minutes = int(m.group(2)) * 60 + int(m.group(3) or 0)
    if minutes > 14 * 60 or int(m.group(3) or 0) > 59:
        return None
    return timedelta(minutes=minutes if m.group(1) == "+" else -minutes)


def parse_feed_date(text: object) -> float | None:
    """A feed date as UTC epoch seconds, or None when it cannot be placed for certain.

    feedparser drops the AM/PM and the zone of `4:29:00 PM PDT` and reads a zone it does
    not know as UTC, so this reads the raw text. A date with no zone, or one nobody can
    map for certain, is unknown -- never UTC: a wrong time looks like a real one, an
    unknown time does not.
    """
    if not isinstance(text, str):
        return None
    try:
        m = _RFC_DATE.match(text)
        if m:
            day, mon, year, hour, minute, sec, ampm, zone = m.groups()
            month = _MONTHS.get(mon[:3].lower())
            if month is None:
                return None
            y = int(year)
            if len(year) == 2:
                y += 2000 if y < 70 else 1900
            h = int(hour)
            if ampm:
                if not 1 <= h <= 12:
                    return None
                h = h % 12 + (12 if ampm.lower() == "pm" else 0)
            offset = _zone_offset(zone)
            if offset is None:
                return None
            tz = timezone(offset)
            return datetime(y, month, int(day), h, int(minute), int(sec or 0),
                            tzinfo=tz).timestamp()
        m = _ISO_DATE.match(text)
        if m:
            y, month, day, hour, minute, sec, zone = m.groups()
            offset = _zone_offset(zone or "")
            if offset is None:
                return None
            return datetime(int(y), int(month), int(day), int(hour), int(minute),
                            int(sec or 0), tzinfo=timezone(offset)).timestamp()
    except (ValueError, OverflowError):
        return None
    return None


def _entry_epoch(entry: Any) -> float | None:
    """The entry's own date text, read by `parse_feed_date`; never feedparser's guess."""
    for key in ("published", "updated"):
        ts = parse_feed_date(entry.get(key))
        if ts is not None:
            return ts
    return None


def _stable_guid(feed_id: str, link: str, title: str, entry_id: str | None) -> str:
    """A feed that omits <guid> still needs a stable key, or every poll re-inserts it.

    Falls back to sha256(link+title) per the store contract. Prefixed with the feed id so
    two sources syndicating the same wire story stay separate rows -- they usually differ
    in body, and collapsing them would lose the one that had the useful text.
    """
    if entry_id:
        return f"{feed_id}:{entry_id}"
    digest = hashlib.sha256(f"{link}\n{title}".encode()).hexdigest()
    return f"{feed_id}:sha256:{digest}"


class FeedAdapter:
    """Fetches and parses the registry. Holds ETag/Last-Modified per feed, in memory."""

    name = "feeds"

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
            transport=transport,
            follow_redirects=True,
        )
        self._etag: dict[str, str] = {}
        self._modified: dict[str, str] = {}
        # Set when a feed answers 429/503 with Retry-After; polling skips it until then.
        self._retry_after: dict[str, float] = {}
        # Why a fetch returned nothing. `fetch` never raises, so without this a dead
        # website is indistinguishable from a quiet one and /healthz reports a rolling
        # last_success straight through an outage.
        self._last_error: dict[str, str] = {}

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> FeedAdapter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- fetching ------------------------------------------------------------------
    def _conditional_headers(self, feed_id: str) -> dict[str, str]:
        headers: dict[str, str] = {}
        etag = self._etag.get(feed_id)
        if etag:
            headers["If-None-Match"] = etag
        modified = self._modified.get(feed_id)
        if modified:
            headers["If-Modified-Since"] = modified
        return headers

    def _remember(self, feed_id: str, resp: httpx.Response) -> None:
        etag = resp.headers.get("ETag")
        if etag:
            self._etag[feed_id] = etag
        modified = resp.headers.get("Last-Modified")
        if modified:
            self._modified[feed_id] = modified

    def _note_retry_after(self, feed_id: str, resp: httpx.Response) -> None:
        """Honour Retry-After. A news feed is never worth arguing with about rate limits."""
        value = resp.headers.get("Retry-After")
        if not value:
            self._retry_after[feed_id] = time.time() + 300.0
            return
        try:
            self._retry_after[feed_id] = time.time() + float(int(value))
        except ValueError:
            self._retry_after[feed_id] = time.time() + 300.0

    def deferred_until(self, feed_id: str) -> float | None:
        until = self._retry_after.get(feed_id)
        return until if until and until > time.time() else None

    def fetch(self, feed: Feed) -> list[FeedItem]:
        """Items for one feed. Empty on 304, on error, or while deferred by Retry-After.

        Never raises: the caller is a poll loop that must survive a dead website.
        """
        deferred = self.deferred_until(feed.id)
        if deferred is not None:
            log.info("feed %s deferred by Retry-After for %.0fs", feed.id, deferred - time.time())
            self._last_error[feed.id] = "deferred by Retry-After"
            return []
        try:
            resp = self._client.get(feed.url, headers=self._conditional_headers(feed.id))
        except httpx.HTTPError as exc:
            log.warning("feed %s fetch failed (%s); skipping this poll", feed.id, exc)
            self._last_error[feed.id] = f"{type(exc).__name__}: {exc}"
            return []

        if resp.status_code == 304:
            log.debug("feed %s unchanged (304)", feed.id)
            self._last_error.pop(feed.id, None)  # unchanged is a success, not a failure
            return []
        if resp.status_code in (429, 503):
            self._note_retry_after(feed.id, resp)
            log.warning("feed %s returned %s; backing off", feed.id, resp.status_code)
            self._last_error[feed.id] = f"HTTP {resp.status_code}"
            return []
        if resp.status_code != 200:
            log.warning("feed %s returned HTTP %s; skipping", feed.id, resp.status_code)
            self._last_error[feed.id] = f"HTTP {resp.status_code}"
            return []

        # Bytes, not text: the parser must see the XML declaration's charset. An HTTP
        # charset still wins over it, as the XML standard for HTTP says.
        items, problem = parse_feed_checked(feed.id, resp.content, charset=resp.charset_encoding)
        if problem:
            # A 200 that is no feed, or only part of one. The whole items before a cut are
            # still returned; the ETag is NOT remembered, or the next poll would be a 304
            # for a body we never fully had.
            log.warning("feed %s: %s", feed.id, problem)
            self._last_error[feed.id] = problem
            return items
        self._last_error.pop(feed.id, None)
        self._remember(feed.id, resp)
        return items

    def forget_validators(self, feed_id: str) -> None:
        """Drop one feed's ETag/Last-Modified so its next poll asks for the whole body.

        For a caller that could not keep what a 200 delivered: a 304 would say "you already
        have it" about items that were never stored.
        """
        self._etag.pop(feed_id, None)
        self._modified.pop(feed_id, None)

    def last_error(self, feed_id: str) -> str | None:
        """Why the last fetch returned nothing, or None if it succeeded."""
        return self._last_error.get(feed_id)

    # --- probing -------------------------------------------------------------------
    def probe(self, feed: Feed, *, now: float | None = None) -> ProbeResult:
        """One unconditional fetch, reporting what the source actually serves.

        Deliberately does NOT send conditional headers -- the point is to see the body.
        """
        now = now if now is not None else time.time()
        try:
            resp = self._client.get(feed.url)
        except httpx.HTTPError as exc:
            return ProbeResult(feed.id, feed.url, None, "-", "-", 0, None, False, False,
                               error=f"{type(exc).__name__}: {exc}")
        ct = resp.headers.get("Content-Type", "")
        etag = bool(resp.headers.get("ETag"))
        modified = bool(resp.headers.get("Last-Modified"))
        if resp.status_code != 200:
            return ProbeResult(feed.id, feed.url, resp.status_code, ct, "-", 0, None,
                               etag, modified)

        parsed, problem = _read(resp.content, resp.charset_encoding)
        entries = parsed.get("entries") or []
        version = str(parsed.get("version") or "")
        if not version and not entries:
            kind = "unparseable"
        elif version.startswith("atom"):
            kind = "atom"
        elif version:
            kind = "rss"
        else:
            kind = "rss" if entries else "unparseable"

        ages = []
        for e in entries:
            ts = _entry_epoch(e)
            if ts is not None:
                ages.append((now - ts) / 3600.0)
        return ProbeResult(feed.id, feed.url, resp.status_code, ct, kind, len(entries),
                           min(ages) if ages else None, etag, modified, error=problem)


_FIRST_ELEMENT = re.compile(r"<([A-Za-z_][\w:.\-]*)")  # skips <?xml, <!DOCTYPE, <!--
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_ITEM_END = re.compile(r"</\s*(?:item|entry)\s*>", re.IGNORECASE)
_FEED_ROOTS = {"rss", "feed", "rdf"}  # RSS 2.0 / RSS 0.9x, Atom, RSS 1.0 (rdf:RDF)


def _read(data: str | bytes, charset: str | None = None) -> tuple[Any, str | None]:
    """feedparser's answer for one body, and why that body is not a whole feed (or None).

    A feed is whole when it has an RSS or Atom root and that root is closed. Never feedparser's
    `bozo` and never the Content-Type: both are set by feeds that are fine (an unescaped
    ampersand, text/html), and a valid feed with a quirk must stay a success.

    A cut-off body keeps only the items whose closing tag arrived: feedparser would hand back
    the item the cut falls in half-built, and the store's first write of an item wins, so the
    half would stay for good.
    """
    import feedparser

    source: str | bytes = data
    if isinstance(data, bytes) and charset:
        with contextlib.suppress(LookupError):  # an unknown charset name: let feedparser guess
            source = data.decode(charset, errors="replace")
    if isinstance(source, str):
        source = source.lstrip("\ufeff")
    parsed = feedparser.parse(source)
    text = (source if isinstance(source, str)
            else source.decode(parsed.get("encoding") or "utf-8", errors="replace"))
    if not text.strip():
        return parsed, "empty body (HTTP 200 with nothing in it)"
    root = _FIRST_ELEMENT.search(_COMMENT.sub("", text))
    if root is None or root.group(1).rsplit(":", 1)[-1].lower() not in _FEED_ROOTS:
        return parsed, "not a feed: the answer has no RSS or Atom root element"
    name = root.group(1)
    if re.search(rf"</\s*{re.escape(name)}\s*>", text, re.IGNORECASE):
        return parsed, None
    ends = list(_ITEM_END.finditer(text))
    if ends:
        parsed = feedparser.parse(text[: ends[-1].end()])
    else:
        parsed["entries"] = []
    kept = len(parsed.get("entries") or [])
    return parsed, (f"cut off: the closing </{name}> tag is missing "
                    f"({kept} whole item(s) kept, the item cut in the middle dropped)")


def parse_feed_checked(
    feed_id: str, data: str | bytes, *, charset: str | None = None
) -> tuple[list[FeedItem], str | None]:
    """Items, and why the body is no whole feed (None when it is one).

    `data` should be the bytes of the answer: feedparser then reads the charset from the XML
    declaration. A charset given here (the HTTP one) wins over the declaration.
    """
    parsed, problem = _read(data, charset)
    if problem is None and parsed.get("bozo"):
        log.debug("feed %s parsed with warnings: %s", feed_id, parsed.get("bozo_exception"))
    return _items(feed_id, parsed), problem


def parse_feed(feed_id: str, text: str | bytes) -> list[FeedItem]:
    """RSS 2.0 or Atom into FeedItems. Malformed input yields what it can, never raises.

    feedparser is deliberately lenient -- it recovers entries from feeds with broken dates
    and unescaped entities, which real sports feeds serve regularly. `bozo` is therefore
    ignored here; `FeedAdapter.fetch` is what turns a non-feed or cut-off answer into a
    failed poll, using `parse_feed_checked`.
    """
    return parse_feed_checked(feed_id, text)[0]


def _items(feed_id: str, parsed: Any) -> list[FeedItem]:
    items: list[FeedItem] = []
    for entry in parsed.get("entries") or []:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        body = ""
        for key in ("summary", "description"):
            value = entry.get(key)
            if value:
                body = str(value).strip()
                break
        if not body:
            content = entry.get("content") or []
            if content:
                body = str(content[0].get("value") or "").strip()
        if not title and not body:
            continue
        items.append(FeedItem(
            feed_id=feed_id,
            guid=_stable_guid(feed_id, link, title, entry.get("id") or entry.get("guid")),
            title=title,
            body=_strip_html(body),
            link=link,
            published_at=_entry_epoch(entry),
            raw=str(entry.get("summary") or entry.get("title") or ""),
        ))
    return items


# A tag is `<` + a letter or `/`, or a `<!` / `<?` declaration, up to the next `>` with no
# further `<` in between. A `<` that opens none of these (a stat line: "<50 yards") is text,
# and so is everything after it.
_COMMENT_OR_TAG = re.compile(r"<!--.*?-->|<(?:/?[A-Za-z]|[!?])[^<>]*>", re.DOTALL)


def _strip_html(text: str) -> str:
    """Crude tag strip -- enough to match names in, and `raw` keeps the original.

    Deliberately not an HTML parser: this text is only ever read by the entity matcher and
    by a human over MCP, and both cope with stray markup better than they cope with a new
    dependency.
    """
    return html.unescape(_COMMENT_OR_TAG.sub("", text)).strip()


@dataclass(slots=True)
class ProbeReport:
    results: list[ProbeResult] = field(default_factory=list)

    @property
    def healthy(self) -> list[ProbeResult]:
        return [r for r in self.results if r.healthy]

    def gate_g3(self) -> bool:
        """G3: at least two feeds serving valid XML with an item younger than 24h."""
        return len(self.healthy) >= 2


def probe_all(feeds: list[Feed] | None = None) -> ProbeReport:
    feeds = feeds if feeds is not None else load_feeds(include_disabled=True)
    report = ProbeReport()
    with FeedAdapter() as adapter:
        for feed in feeds:
            report.results.append(adapter.probe(feed))
    return report
