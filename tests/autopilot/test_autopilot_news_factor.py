"""The waiver role factor and its logged signals (offline; loaders use a fake adapter)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from audible.autopilot import news_factor as nf
from audible.autopilot.news_factor import (
    ROLE_FACTOR,
    DepthRow,
    Teammate,
    depth_ahead,
    headline_tags,
    load_depth_rows,
    load_id_rows,
    role_factor,
    snap_trend,
)
from audible.autopilot.projection_history import ProjectionHistory, Reading

FIX = Path(__file__).parent.parent / "fixtures" / "autopilot" / "news_factor"
L = "espn_davis_drive"
ADD = 3047876
STAR, SECOND = 4000001, 4000002
WEEK = 17
NEWS = 1_000_000


def _depth() -> list[DepthRow]:
    return [DepthRow(r["gsis_id"], r["team"], r["pos_abb"], r["pos_rank"])
            for r in json.loads((FIX / "depth.json").read_text())]


def _ids() -> list[dict[str, Any]]:
    return json.loads((FIX / "id_map.json").read_text())


def _hist(*readings: tuple[int, int | None, str | None, int]) -> ProjectionHistory:
    """(read_ms, hundredths, status, week) readings of the add."""
    h = ProjectionHistory()
    for t, hundredths, status, week in readings:
        h.record(L, ADD, Reading(t, week, hundredths, status))
    return h


def _call(
    teammates: dict[int, Teammate], history: ProjectionHistory,
    ahead: tuple[int, ...] = (STAR, SECOND), hundredths: int = 900,
) -> nf.RoleFactor:
    return role_factor(
        league=L, week=WEEK, add_id=ADD, add_name="Adam Add", add_hundredths=hundredths,
        ahead=ahead, teammates=teammates, history=history,
    )


def _star(status: str | None = "OUT", news: int | None = NEWS) -> Teammate:
    return Teammate(STAR, "Star Back", status, news)


# --- depth_ahead --------------------------------------------------------------------------


def test_depth_ahead_same_team_and_position_lower_rank() -> None:
    # rank 1 and 2 RBs of AAA, best first; not the WR, not the other team, not the no-espn RB
    assert depth_ahead(_depth(), _ids(), ADD, 2) == (STAR, SECOND)
    # SECOND has only STAR ahead of him; STAR has nobody
    assert depth_ahead(_depth(), _ids(), SECOND, 2) == (STAR,)
    assert depth_ahead(_depth(), _ids(), STAR, 2) == ()
    # wrong ESPN position for the add (listed RB, ESPN says WR) or unknown add: nothing
    assert depth_ahead(_depth(), _ids(), ADD, 3) == ()
    assert depth_ahead(_depth(), _ids(), 999, 2) == ()


@pytest.mark.parametrize("kind", [int, float, str])
def test_depth_ahead_id_types(kind: Any) -> None:
    """int, 3047876.0 and '3047876' all match, for the add and for the players ahead."""
    ids = [
        {"espn_id": kind(ADD), "gsis_id": "00-0033001"},
        {"espn_id": kind(STAR), "gsis_id": "00-0033002"},
        {"espn_id": kind(SECOND), "gsis_id": "00-0033003"},
    ]
    assert depth_ahead(_depth(), ids, ADD, 2) == (STAR, SECOND)


@pytest.mark.parametrize("bad", [None, "abc", 3047876.5, True, ""])
def test_depth_ahead_bad_id_types(bad: object) -> None:
    ids = [{"espn_id": bad, "gsis_id": "00-0033001"}, *_ids()[1:3]]
    assert depth_ahead(_depth(), ids, ADD, 2) == ()  # the add has no usable id
    ids = [{"espn_id": ADD, "gsis_id": "00-0033001"},
           {"espn_id": bad, "gsis_id": "00-0033002"}, _ids()[2]]
    assert depth_ahead(_depth(), ids, ADD, 2) == (SECOND,)  # the teammate with a bad id is dropped


def test_depth_ahead_kicker_and_dst_none() -> None:
    assert depth_ahead(_depth(), _ids(), 4000005, 5) == ()
    assert depth_ahead(_depth(), _ids(), 4000005, 16) == ()
    assert 5 not in nf.POSITIONS and 16 not in nf.POSITIONS


# --- role_factor --------------------------------------------------------------------------


def test_role_factor_out_starter_unchanged_projection() -> None:
    h = _hist((NEWS - 10, 900, "ACTIVE", WEEK))
    got = _call({STAR: _star()}, h)
    assert got.factor == ROLE_FACTOR == 1.15
    assert got.reason == "Star Back OUT (depth ahead of Adam Add); projection unchanged since"
    assert (got.teammate_id, got.evidence_ms) == (STAR, NEWS)
    assert {"OUT", "INJURY_RESERVE", "SUSPENSION"} == nf.OUT_STATUSES
    for status in ("INJURY_RESERVE", "SUSPENSION"):
        assert _call({STAR: _star(status)}, h).factor == ROLE_FACTOR


def test_role_factor_projection_moved() -> None:
    h = _hist((NEWS - 20, 900, "ACTIVE", WEEK), (NEWS - 10, 1100, "ACTIVE", WEEK))
    got = _call({STAR: _star()}, h)
    assert (got.factor, got.reason) == (1.0, "projection moved since the news")


def test_role_factor_no_earlier_read() -> None:
    got = _call({STAR: _star()}, _hist())
    assert (got.factor, got.reason) == (1.0, "no earlier read of Adam Add")


def test_role_factor_news_older_than_read() -> None:
    # the only read came after the news: ESPN had the chance to price it in, we cannot tell
    h = _hist((NEWS + 10, 900, "ACTIVE", WEEK))
    got = _call({STAR: _star()}, h)
    assert (got.factor, got.reason) == (1.0, "no earlier read of Adam Add")
    # strictly before: a read at the very instant of the news does not count
    assert _call({STAR: _star()}, _hist((NEWS, 900, None, WEEK))).factor == 1.0


def test_role_factor_uses_status_since_without_news() -> None:
    h = _hist((NEWS - 10, 900, "ACTIVE", WEEK))
    h.record(L, STAR, Reading(NEWS - 100, WEEK, 1500, "ACTIVE"))
    h.record(L, STAR, Reading(NEWS, WEEK, None, "OUT"))
    got = _call({STAR: _star(news=None)}, h)
    assert (got.factor, got.evidence_ms) == (ROLE_FACTOR, NEWS)
    # no history of a change either: no time for the news
    bare = _hist((NEWS - 10, 900, "ACTIVE", WEEK))
    got = _call({STAR: _star(news=None)}, bare)
    assert (got.factor, got.reason) == (1.0, "no time for the news")


def test_role_factor_questionable_does_not_count() -> None:
    h = _hist((NEWS - 10, 900, "ACTIVE", WEEK))
    for status in ("QUESTIONABLE", "DOUBTFUL", "ACTIVE", None):
        got = _call({STAR: _star(status)}, h)
        assert (got.factor, got.reason) == (1.0, "nobody ahead is out")
    # a teammate missing from the pool is no evidence either
    assert _call({}, h).reason == "nobody ahead is out"
    assert _call({STAR: _star()}, h, ahead=()).reason == "no depth data"


def test_role_factor_other_week_reading_ignored() -> None:
    h = _hist((NEWS - 10, 900, "ACTIVE", WEEK - 1))
    got = _call({STAR: _star()}, h)
    assert (got.factor, got.reason) == (1.0, "no earlier read of Adam Add")


def test_status_since_none_without_change() -> None:
    h = ProjectionHistory()
    assert h.status_since(L, ADD) is None
    for t in (1, 2, 3):
        h.record(L, ADD, Reading(t, WEEK, 900, "OUT"))
    assert h.status_since(L, ADD) is None  # all-OUT proves nothing about when it arrived


def test_role_factor_first_qualifying_teammate_wins() -> None:
    h = _hist((NEWS - 10, 900, "ACTIVE", WEEK))
    second = Teammate(SECOND, "Second Back", "INJURY_RESERVE", NEWS - 5)
    # both out and both qualify: the first in `ahead` order wins
    got = _call({STAR: _star(), SECOND: second}, h)
    assert got.teammate_id == STAR and got.factor == ROLE_FACTOR
    got = _call({STAR: _star(), SECOND: second}, h, ahead=(SECOND, STAR))
    assert got.teammate_id == SECOND and got.evidence_ms == NEWS - 5
    # the first is out but its news predates our only read; the second's news is older still
    # than nothing: the first that QUALIFIES wins, not the first that is out
    late = Teammate(STAR, "Star Back", "OUT", NEWS - 10)  # read is not strictly before it
    got = _call({STAR: late, SECOND: Teammate(SECOND, "Second Back", "OUT", NEWS - 5)}, h)
    assert got.teammate_id == SECOND and got.factor == ROLE_FACTOR
    # one factor, never compounded
    assert got.factor == 1.15


# --- the time of the teammate's status: Audible's own history first, the news item second ----

H = 3_600_000
D = 24 * H
MON = 1_798_000_000_000  # an arbitrary Monday, epoch ms


def _mate_hist(
    add: tuple[tuple[int, int | None], ...] = (),
    star: tuple[tuple[int, str | None], ...] = (),
    second: tuple[tuple[int, str | None], ...] = (),
) -> ProjectionHistory:
    """(read_ms, hundredths) readings of the add and (read_ms, status) readings of teammates."""
    h = ProjectionHistory()
    for t, hundredths in add:
        h.record(L, ADD, Reading(t, WEEK, hundredths, "ACTIVE"))
    for t, status in star:
        h.record(L, STAR, Reading(t, WEEK, None, status))
    for t, status in second:
        h.record(L, SECOND, Reading(t, WEEK, None, status))
    return h


def test_follow_up_item_does_not_date_a_status_espn_already_priced_in() -> None:
    # Out Monday; ESPN raised the add 6.00 -> 10.00 on Tuesday (Audible read it); a follow-up
    # item about the teammate on Wednesday. The history dates the status: Tuesday's read.
    h = _mate_hist(
        add=((MON - H, 600), (MON + D, 1000), (MON + 2 * D - H, 1000)),
        star=((MON - H, "ACTIVE"), (MON + D, "OUT"), (MON + 2 * D - H, "OUT")),
    )
    wed = MON + 2 * D
    for news in (wed, MON, None):
        got = _call({STAR: _star(news=news)}, h, hundredths=1000)
        assert (got.factor, got.reason) == (1.0, "projection moved since the news"), news
        assert got.evidence_ms == MON + D


def test_old_item_does_not_hide_a_status_that_arrived_after_a_read() -> None:
    # the newest item is ten days old; Audible saw him go OUT on Tuesday and the add has not moved
    h = _mate_hist(
        add=((MON - H, 1000), (MON + D + H, 1000)),
        star=((MON - H, "ACTIVE"), (MON + D, "OUT")),
    )
    for news in (MON - 10 * D, None):
        got = _call({STAR: _star(news=news)}, h, hundredths=1000)
        assert (got.factor, got.evidence_ms) == (ROLE_FACTOR, MON + D), news


def test_teammate_out_since_before_the_first_read_is_dated_by_the_item_unless_a_follow_up() -> None:
    # every reading of him is OUT: the history cannot date it
    h = _mate_hist(add=((MON - D, 1000),), star=((MON, "OUT"), (MON + D, "OUT")))
    # no item: no time for the news (as before)
    got = _call({STAR: _star(news=None)}, h, hundredths=1000)
    assert (got.factor, got.reason) == (1.0, "no time for the news")
    # an item newer than our first OUT reading is a follow-up: it dates nothing
    got = _call({STAR: _star(news=MON + 2 * D)}, h, hundredths=1000)
    assert (got.factor, got.reason) == (1.0, "no time for the news")
    # an item from before any reading of him dates it, as today
    h2 = _mate_hist(add=((MON - 2 * D, 1000),), star=((MON, "OUT"), (MON + D, "OUT")))
    got = _call({STAR: _star(news=MON - D)}, h2, hundredths=1000)
    assert (got.factor, got.evidence_ms) == (ROLE_FACTOR, MON - D)


def test_teammate_questionable_in_the_last_read_and_out_now_is_dated_by_a_fresh_item() -> None:
    h = _mate_hist(add=((MON - D, 1000),), star=((MON - D, "ACTIVE"), (MON, "QUESTIONABLE")))
    got = _call({STAR: _star(news=MON + H)}, h, hundredths=1000)
    assert (got.factor, got.evidence_ms) == (ROLE_FACTOR, MON + H)
    # no history of him at all: the same
    got = _call({STAR: _star(news=MON + H)}, _mate_hist(add=((MON - D, 1000),)), hundredths=1000)
    assert (got.factor, got.evidence_ms) == (ROLE_FACTOR, MON + H)


def test_out_to_injury_reserve_is_one_status_dated_at_the_first_out_read() -> None:
    # OUT on Monday's read; ESPN raised the add on Tuesday; INJURY_RESERVE on Wednesday's read.
    # The status did not arrive on Wednesday: it arrived Monday, before the rise.
    h = _mate_hist(
        add=((MON - H, 600), (MON + D, 1000), (MON + 2 * D, 1000)),
        star=((MON - H, "ACTIVE"), (MON, "OUT"), (MON + D, "OUT"), (MON + 2 * D, "INJURY_RESERVE")),
    )
    for news in (None, MON + 2 * D):
        got = _call({STAR: _star("INJURY_RESERVE", news)}, h, hundredths=1000)
        assert (got.factor, got.reason) == (1.0, "projection moved since the news"), news
        assert got.evidence_ms == MON
    # SUSPENSION in the run counts the same
    h.record(L, STAR, Reading(MON + 3 * D, WEEK, None, "SUSPENSION"))
    assert _call({STAR: _star("SUSPENSION", None)}, h, hundredths=1000).evidence_ms == MON


def test_two_teammates_out_each_is_dated_on_its_own() -> None:
    # STAR's status is old news ESPN priced in (with a follow-up item); SECOND went out after
    # the add's last read and the add has not moved: SECOND wins, once
    h = _mate_hist(
        add=((MON - H, 600), (MON + D, 1000), (MON + 3 * D - H, 1000)),
        star=((MON - H, "ACTIVE"), (MON + D, "OUT"), (MON + 3 * D - H, "OUT")),
        second=((MON + D, "ACTIVE"), (MON + 3 * D - H, "ACTIVE")),
    )
    mates = {
        STAR: _star(news=MON + 3 * D),
        SECOND: Teammate(SECOND, "Second Back", "OUT", MON + 3 * D - 1),
    }
    got = _call(mates, h, hundredths=1000)
    assert (got.factor, got.teammate_id, got.evidence_ms) == (ROLE_FACTOR, SECOND, MON + 3 * D - 1)
    # both failing: the first one's failure is reported
    h.record(L, SECOND, Reading(MON + 3 * D, WEEK, None, "OUT"))
    h.record(L, ADD, Reading(MON + 3 * D, WEEK, 1200, "ACTIVE"))
    got = _call(mates, h, hundredths=1200)
    assert (got.factor, got.teammate_id) == (1.0, STAR)


# --- logged signals -----------------------------------------------------------------------


def _snaps(pfr: str, pcts: list[float | None], season: int = 2026) -> list[dict[str, Any]]:
    return [{"pfr_player_id": pfr, "season": season, "week": i + 1, "game_type": "REG",
             "offense_pct": p} for i, p in enumerate(pcts)]


def test_snap_trend() -> None:
    rows = _snaps("X", [0.2, 0.4, 0.6, 0.6, 0.7, 0.8])
    rows += _snaps("Y", [0.99] * 6)
    rows.reverse()  # order comes from (season, week), not the list
    recent, prior = snap_trend(rows, "X") or (0.0, 0.0)
    assert recent == pytest.approx(0.7) and prior == pytest.approx(0.4)
    # a playoff game counts, and the previous season sorts first
    rows = _snaps("X", [0.5, 0.5], season=2025) + _snaps("X", [0.9, 0.9], season=2026)
    rows.append({"pfr_player_id": "X", "season": 2026, "week": 19, "game_type": "WC",
                 "offense_pct": 0.9})
    got = snap_trend(rows, "X")
    assert got is not None and got == (pytest.approx(0.9), pytest.approx(0.5))
    # fewer than 2 games in either window: None
    assert snap_trend(_snaps("X", [0.5, 0.6, 0.7, 0.8]), "X") is None  # prior has 1
    assert snap_trend(_snaps("X", [0.5, 0.6, 0.7]), "X") is None
    assert snap_trend(_snaps("X", [0.5, 0.6, 0.7, 0.8, 0.9]), "X") is not None
    assert snap_trend(_snaps("X", [0.5, None, 0.7, None, 0.9]), "X") is None  # nulls ignored
    assert snap_trend(rows, "nobody") is None
    assert snap_trend(_snaps("X", [1, 2, 3, 4], ), "X", weeks=2) == (3.5, 1.5)


def test_headline_tags_uses_classifier() -> None:
    assert headline_tags("Star Back ruled out for Week 17") == ("injury_out",)
    assert headline_tags("Star Back suspended two games") == ("suspension",)
    assert headline_tags("Star Back enjoys a nice sandwich") == ()
    assert headline_tags("") == ()


# --- loaders ------------------------------------------------------------------------------


class _Frame:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def to_dicts(self) -> list[dict[str, Any]]:
        return self._rows


class _FakeNflverse:
    """Stands in for the adapter module; records whether each read ran inside refreshing()."""

    def __init__(self) -> None:
        self.inside = False
        self.reads: list[tuple[str, bool]] = []
        self.fail = False

    @contextmanager
    def refreshing(self) -> Iterator[None]:
        self.inside = True
        try:
            yield
        finally:
            self.inside = False

    def depth_chart_slots_frame(self, season: int) -> _Frame:
        self.reads.append((f"depth{season}", self.inside))
        if self.fail:
            raise OSError("network")
        rows = json.loads((FIX / "depth.json").read_text())
        for r in rows:
            r["pos_name"], r["pos_slot"] = "x", "y"  # extra columns dropped at the boundary
        rows += [
            {"gsis_id": "00-1", "team": "AAA", "pos_abb": "RB", "pos_rank": None},
            {"gsis_id": "00-2", "team": "AAA", "pos_abb": "RB", "pos_rank": 1.5},
            {"gsis_id": "00-3", "team": "AAA", "pos_abb": "RB", "pos_rank": "2"},
            {"gsis_id": None, "team": "AAA", "pos_abb": "RB", "pos_rank": 2},
        ]
        return _Frame(rows)

    def load_id_map(self) -> list[dict[str, Any]]:
        self.reads.append(("ids", self.inside))
        if self.fail:
            raise OSError("network")
        return [{**r, "sleeper_id": 1} for r in json.loads((FIX / "id_map.json").read_text())]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> _FakeNflverse:
    f = _FakeNflverse()
    monkeypatch.setattr(nf, "nflverse", f)
    return f


def test_loaders_use_refreshing_when_fresh(fake: _FakeNflverse) -> None:
    rows = load_depth_rows(2026, fresh=False)
    assert rows == _depth()  # bad pos_rank / id rows skipped, plain DepthRow
    ids = load_id_rows(fresh=False)
    assert ids[0] == {"espn_id": 3047876, "gsis_id": "00-0033001", "pfr_id": "AddeRB00"}
    assert fake.reads == [("depth2026", False), ("ids", False)]
    fake.reads.clear()
    load_depth_rows(2026, fresh=True)
    load_id_rows(fresh=True)
    assert fake.reads == [("depth2026", True), ("ids", True)]
    assert fake.inside is False
    # failure propagates (the caller turns it into factor 1.0, "no depth data")
    fake.fail = True
    with pytest.raises(OSError):
        load_depth_rows(2026, fresh=True)
    assert fake.inside is False
    with pytest.raises(OSError):
        load_id_rows(fresh=False)
