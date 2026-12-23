"""The claims book as the waiver service uses it (job 4a): keyed by (league, week, add, drop),
safe across threads, and still the same file the old ``waivers`` command wrote."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from autopilot_fakes import S2_A, SWID_A

from audible.adapters.espn import EspnAdapter
from audible.autopilot.waiver_run import (
    STATE_FILED,
    STATE_PENDING,
    ClaimBook,
    ClaimRecord,
    post_claim_ids,
)
from audible.autopilot.waivers import WaiverPair
from audible.config import load_all_leagues

CONFIG = load_all_leagues()["espn_davis_drive"]
LEAGUE = CONFIG.key
WEEK = 17
ME = 1

OLD_FILE = [
    {"league": LEAGUE, "week": 16, "add": 9001, "drop": 203, "time": "2026-12-22T06:07:00Z",
     "state": "filed", "add_name": "Old Add", "drop_name": "Old Drop", "gain": 450,
     "id": "claim-1", "status": "PENDING"},
    {"league": LEAGUE, "week": 16, "add": 9002, "drop": 204, "time": "2026-12-22T06:07:01Z",
     "state": "pending", "add_name": "Maybe Add", "drop_name": "Maybe Drop", "gain": 320,
     "id": None, "status": None},
]


def _book(tmp_path: Path) -> ClaimBook:
    return ClaimBook.load(tmp_path / "claims.json")


def _adapter(handler: Any) -> EspnAdapter:
    return EspnAdapter(swid=SWID_A, espn_s2=S2_A, transport=httpx.MockTransport(handler))


def test_book_old_file_loads_and_has_drop_none(tmp_path: Path) -> None:
    path = tmp_path / "claims.json"
    path.write_text(json.dumps(OLD_FILE), encoding="utf-8")
    book = ClaimBook.load(path)
    assert [(r.add, r.drop, r.state) for r in book.records] == [
        (9001, 203, STATE_FILED), (9002, 204, STATE_PENDING),
    ]
    # drop None is today's meaning: any record for the add this week
    assert book.has(LEAGUE, 16, 9001) and book.has(LEAGUE, 16, 9002)
    assert not book.has(LEAGUE, 17, 9001) and not book.has("other", 16, 9001)
    # with a drop, only that exact pair: a chain may file the same add under another drop
    assert book.has(LEAGUE, 16, 9001, 203) and not book.has(LEAGUE, 16, 9001, 999)
    # the old entry point still works and writes the same format
    pair = WaiverPair(9003, "New Add", 205, "New Drop", "WAIVERS", 500, "+5.0 pts this week")
    record = book.add_pending(LEAGUE, 17, pair, "2026-12-29T00:00:00Z")
    assert (record.state, record.add, record.drop, record.gain) == (STATE_PENDING, 9003, 205, 500)
    again = ClaimBook.load(path)
    assert [r.to_json() for r in again.records[:2]] == OLD_FILE  # untouched
    assert len(again.records) == 3


def test_add_pending_link_before_post(tmp_path: Path) -> None:
    book = _book(tmp_path)
    book.scrub = lambda text: text.replace("SECRET", "***")
    record = book.add_pending_link(
        LEAGUE, WEEK, 9101, "Adam SECRET", 203, "Ben Benchrb", 600, "2026-12-29T17:00:00Z"
    )
    assert (record.state, record.id, record.gain) == (STATE_PENDING, None, 600)
    on_disk = json.loads((tmp_path / "claims.json").read_text(encoding="utf-8"))
    assert on_disk[0]["add"] == 9101 and on_disk[0]["drop"] == 203
    assert on_disk[0]["state"] == "pending" and on_disk[0]["add_name"] == "Adam ***"

    # the same guarantee through the POST: the record is already pending ON DISK when it leaves
    on_wire: list[list[dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        on_wire.append(json.loads((tmp_path / "claims.json").read_text(encoding="utf-8")))
        body = json.loads(request.content)
        assert body["type"] == "WAIVER" and body["executionType"] == "EXECUTE"
        assert [i["playerId"] for i in body["items"]] == [9101, 203]
        return httpx.Response(200, json={"id": "claim-77", "status": "PENDING"})

    assert post_claim_ids(book, _adapter(handler), CONFIG, ME, WEEK, record) is None
    assert on_wire[0][0]["state"] == "pending" and on_wire[0][0]["id"] is None
    done = ClaimBook.load(tmp_path / "claims.json").records[0]
    assert (done.state, done.id, done.status) == (STATE_FILED, "claim-77", "PENDING")
    assert (record.state, record.id) == (STATE_FILED, "claim-77")  # the caller's object too


@pytest.mark.parametrize(
    ("answer", "cause"),
    [
        (httpx.ReadTimeout("slow"), "ReadTimeout during the claim write"),
        (httpx.Response(409, json={"details": "PLAYER_NOT_AVAILABLE"}),
         "claim write answered HTTP 409"),
        (httpx.Response(200, text="<html>ok</html>"), "claim answer was not JSON"),
        (httpx.Response(200, json=["x"]), "claim answer was not a JSON object"),
        (httpx.Response(200, json={"status": "PENDING"}), "claim answer carried no id"),
        (httpx.Response(200, json={"id": "", "status": "PENDING"}), "claim answer carried no id"),
        (httpx.Response(200, json={"id": True}), "claim answer carried no id"),
    ],
)
def test_post_claim_ids_unconfirmed_returns_cause(
    tmp_path: Path, answer: httpx.Response | Exception, cause: str
) -> None:
    book = _book(tmp_path)
    record = book.add_pending_link(LEAGUE, WEEK, 9101, "A", 203, "D", 600, "t")

    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert post_claim_ids(book, _adapter(handler), CONFIG, ME, WEEK, record) == cause
    # whatever happened, the record stays pending: "never POST it again" is the safe answer
    kept = ClaimBook.load(tmp_path / "claims.json").records
    assert [(r.state, r.id) for r in kept] == [(STATE_PENDING, None)]
    assert book.has(LEAGUE, WEEK, 9101, 203)
    assert book.pending_without_id(LEAGUE, WEEK)


def test_post_claim_ids_does_not_hold_the_book_lock_across_the_post(tmp_path: Path) -> None:
    """Another thread can write the book while a slow POST is on the wire."""
    book = _book(tmp_path)
    record = book.add_pending_link(LEAGUE, WEEK, 9101, "A", 203, "D", 600, "t")
    other_done = threading.Event()

    def other() -> None:
        _book(tmp_path).add_pending_link(LEAGUE, WEEK, 9102, "B", 204, "E", 500, "t")
        other_done.set()

    def handler(_request: httpx.Request) -> httpx.Response:
        thread = threading.Thread(target=other)
        thread.start()
        assert other_done.wait(5), "the book lock was held across the POST"
        thread.join()
        return httpx.Response(200, json={"id": "claim-1"})

    assert post_claim_ids(book, _adapter(handler), CONFIG, ME, WEEK, record) is None
    saved = ClaimBook.load(tmp_path / "claims.json").records
    assert sorted((r.add, r.state) for r in saved) == [(9101, STATE_FILED), (9102, STATE_PENDING)]


def test_drops_this_week(tmp_path: Path) -> None:
    book = _book(tmp_path)
    assert book.drops_this_week(LEAGUE, WEEK) == set()
    assert not book.pending_without_id(LEAGUE, WEEK)
    first = book.add_pending_link(LEAGUE, WEEK, 9101, "A", 203, "D", 600, "t")
    book.add_pending_link(LEAGUE, WEEK, 9102, "B", 203, "D", 500, "t")  # a chain shares a drop
    book.add_pending_link(LEAGUE, WEEK, 9103, "C", 204, "E", 400, "t")
    book.add_pending_link(LEAGUE, WEEK - 1, 9104, "F", 777, "G", 400, "t")
    book.add_pending_link("other", WEEK, 9105, "H", 888, "I", 400, "t")
    assert book.drops_this_week(LEAGUE, WEEK) == {203, 204}
    assert book.drops_this_week(LEAGUE, WEEK - 1) == {777}
    assert book.pending_without_id(LEAGUE, WEEK)
    book.mark_filed(first, "claim-1", "PENDING")
    assert book.pending_without_id(LEAGUE, WEEK)  # the other two are still unconfirmed
    for record in list(book.this_week(LEAGUE, WEEK)):
        if record.state == STATE_PENDING:
            book.mark_filed(record, f"claim-{record.add}", None)
    assert not book.pending_without_id(LEAGUE, WEEK)
    assert book.drops_this_week(LEAGUE, WEEK) == {203, 204}  # filed claims still hold their drop


def test_book_two_threads_keep_both(tmp_path: Path) -> None:
    path = tmp_path / "claims.json"
    shared = ClaimBook.load(path)
    separate_a, separate_b = ClaimBook.load(path), ClaimBook.load(path)
    errors: list[BaseException] = []

    def work(book: ClaimBook, base: int) -> None:
        try:
            for i in range(50):
                record = book.add_pending_link(LEAGUE, WEEK, base + i, "A", base, "D", 500, "t")
                book.mark_filed(record, f"claim-{base + i}", "PENDING")
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    for first, second in ((shared, shared), (separate_a, separate_b)):
        path.unlink(missing_ok=True)
        threads = [
            threading.Thread(target=work, args=(first, 1000)),
            threading.Thread(target=work, args=(second, 2000)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        saved = ClaimBook.load(path).records
        assert len(saved) == 100
        expected = {1000 + i for i in range(50)} | {2000 + i for i in range(50)}
        assert {r.add for r in saved} == expected
        assert all(r.state == STATE_FILED and r.id == f"claim-{r.add}" for r in saved)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["claims.json"]  # no temp left


def test_claim_record_fields_unchanged() -> None:
    """The file format is the old one: a record round-trips with the same ten keys."""
    record = ClaimRecord.from_json(OLD_FILE[0])
    assert record.to_json() == OLD_FILE[0]
