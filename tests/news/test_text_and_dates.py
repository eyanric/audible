"""F5 (a bare `<`), F6 (12-hour dates and zones), F14 first half (a time from the future)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from audible.adapters.feeds import Feed, FeedAdapter, parse_feed
from audible.news.store import NewsStore

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "news"


def _utc(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=UTC).timestamp()


def _one(pub: str | None, tag="pubDate") -> float | None:
    date = f"<{tag}>{pub}</{tag}>" if pub is not None else ""
    xml = ("<rss version='2.0'><channel><item><guid>g</guid><title>Player: out</title>"
           f"{date}</item></channel></rss>")
    (item,) = parse_feed("t", xml)
    return item.published_at


# --- F5 ----------------------------------------------------------------------------

def _body(description_markup: str) -> str:
    xml = ("<rss version='2.0'><channel><item><guid>g</guid><title>Packers injury report</title>"
           f"<description>{description_markup}</description></item></channel></rss>")
    return parse_feed("t", xml)[0].body


def test_a_bare_less_than_keeps_the_text_after_it():
    body = _body("<![CDATA[Jacobs rushed for <50 yards in the loss. "
                 "Josh Jacobs (hamstring) will not play Sunday, per the team.]]>")
    assert body == ("Jacobs rushed for <50 yards in the loss. "
                    "Josh Jacobs (hamstring) will not play Sunday, per the team.")


def test_an_escaped_less_than_keeps_the_text_after_it():
    body = _body("Jacobs rushed for &lt;50 yards. Josh Jacobs (hamstring) will not play.")
    assert "will not play" in body and "<50 yards" in body


def test_tags_comments_and_entities_still_go():
    body = _body('<![CDATA[<p>Nacua <b>(groin)</b> &amp; Kupp<!-- hidden --> are '
                 '<a href="x">out</a></p>]]>')
    assert body == "Nacua (groin) & Kupp are out"


# --- F6 ----------------------------------------------------------------------------

ROTOWIRE_TIMES = {
    "nfl635468": _utc(2026, 8, 30, 23, 29),
    "nfl635467": _utc(2026, 8, 30, 23, 21),
    "nfl635463": _utc(2026, 8, 30, 23, 7),
}


def test_rotowire_fixture_items_get_their_real_instants():
    items = parse_feed("rw", (FIXTURES / "rotowire_news.xml").read_text(encoding="utf-8"))
    got = {i.guid.split(":", 1)[1]: i.published_at for i in items}
    for guid, ts in ROTOWIRE_TIMES.items():
        assert got[guid] == ts, guid
    stamps = sorted(got.values(), reverse=True)
    assert stamps[3:] == [_utc(2026, 8, 30, 22, 30), _utc(2026, 8, 30, 22, 17)]


@pytest.mark.parametrize("raw,expected", [
    ("Sun, 30 Aug 2026 4:29:00 PM PDT", _utc(2026, 8, 30, 23, 29)),
    ("Sun, 30 Aug 2026 9:15:00 AM PDT", _utc(2026, 8, 30, 16, 15)),
    ("Sun, 30 Aug 2026 12:15:00 PM PDT", _utc(2026, 8, 30, 19, 15)),
    ("Sun, 30 Aug 2026 12:15:00 AM PDT", _utc(2026, 8, 30, 7, 15)),
    ("Mon, 28 Dec 2026 4:29:00 PM PST", _utc(2026, 12, 29, 0, 29)),
    ("Fri, 25 Dec 2026 10:00:00 EST", _utc(2026, 12, 25, 15)),
    ("Fri, 25 Dec 2026 10:00:00 GMT", _utc(2026, 12, 25, 10)),
    ("Fri, 25 Dec 2026 10:00:00 Z", _utc(2026, 12, 25, 10)),
    ("Fri, 25 Dec 2026 10:00:00 +0100", _utc(2026, 12, 25, 9)),
    ("Fri, 25 Dec 2026 10:00:00 -0500", _utc(2026, 12, 25, 15)),
])
def test_dates_are_read_with_their_am_pm_and_zone(raw, expected):
    assert _one(raw) == expected


@pytest.mark.parametrize("raw", [
    "Fri, 25 Dec 2026 10:00:00",            # no zone
    "Fri, 25 Dec 2026 10:00:00 PM",         # AM/PM but no zone
    "Fri, 25 Dec 2026 10:00:00 EEST",       # nobody maps this for certain
    "Fri, 25 Dec 2026 10:00:00 BST",        # British Summer Time, or Bangladesh?
    "Fri, 25 Dec 2026 10:00:00 IST",        # India, Israel or Ireland
    "Fri, 25 Dec 2026 10:00:00 J",          # military letter
    "Fri, 25 Dec 2026 13:00:00 PM EST",     # 13 PM is not a time
    "not a date",
])
def test_a_date_without_a_sure_zone_is_unknown_never_utc(raw):
    assert _one(raw) is None


def test_atom_dates_keep_their_offset_and_unzoned_ones_are_unknown():
    assert _one("2026-12-25T10:00:00-05:00", tag="updated") == _utc(2026, 12, 25, 15)
    assert _one("2026-12-25T10:00:00Z", tag="updated") == _utc(2026, 12, 25, 10)
    assert _one("2026-12-25T10:00:00", tag="updated") is None


def test_espn_fixture_dates_parse_as_they_do_today():
    items = parse_feed("espn", (FIXTURES / "espn_nfl.xml").read_text(encoding="utf-8"))
    assert items and all(i.published_at is not None for i in items)


def test_probe_reads_the_same_instant():
    body = (FIXTURES / "rotowire_news.xml").read_bytes()
    feed = Feed("rw", "https://example.test/rss", "rw", True, 900, "player_news")
    now = _utc(2026, 8, 31, 0, 29)
    with FeedAdapter(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=body))) as adapter:
        result = adapter.probe(feed, now=now)
    assert result.newest_age_h == pytest.approx(1.0)
    assert result.healthy


# --- F14, first half ---------------------------------------------------------------

def _row(guid, published_at):
    return {"guid": guid, "feed_id": "f1", "title": guid, "body": "", "link": "",
            "published_at": published_at, "event_type": "noise", "severity": 0, "raw": ""}


def test_a_time_later_than_the_fetch_by_more_than_an_hour_is_stored_as_the_fetch_time(tmp_path):
    store = NewsStore(tmp_path / "n.sqlite3")
    now = time.time()
    store.upsert([
        _row("far", now + 5 * 3600), _row("year2099", _utc(2099, 1, 1, 0)),
        _row("near", now + 1800), _row("past", now - 2 * 3600), _row("undated", None),
    ])
    by = {i.guid: i for i in store.recent(hours=24, limit=10, now=now + 10)}
    assert by["far"].published_at == by["far"].fetched_at
    assert by["year2099"].published_at == by["year2099"].fetched_at
    assert by["near"].published_at == pytest.approx(now + 1800), "within the hour: left alone"
    assert by["past"].published_at == pytest.approx(now - 2 * 3600)
    assert by["undated"].published_at is None
    assert by["far"].published_at < now + 60
