"""Wrong advice on the waiver card (docs/reviews/waiver-advice-2026-12-25.md, F1, F3, F4, F5).

F1  "Chance one lands" is the chance that at least one link is still there, and the chain depth
    rule runs on that number; the filing step does not apply the depth rule.
F3  A player ahead on the depth chart counts only on the add's own NFL team (ESPN's pool).
F4  No card is posted, edited or replaced once the plan's cutoff has passed.
F5  The default drop is the lowest by the weighted score the gain is computed from.

Offline, on invented names and numbers: the chain helpers of test_autopilot_chain, the service
rig of test_autopilot_waiver_service and the gather helpers of test_autopilot_waiver_inputs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import test_autopilot_chain as C
import test_autopilot_waiver_inputs as world
import test_autopilot_waiver_service as T

from audible.adapters.espn import Headline
from audible.autopilot.chain import CHAIN_MAX, MIN_LINKS
from audible.autopilot.projection_history import ProjectionHistory, Reading
from audible.autopilot.waiver_card import EXPIRED, FILED, OPEN

MakeRig = Callable[..., T.Rig]


@pytest.fixture
def make_rig(tmp_path: Path) -> Iterator[MakeRig]:
    made: list[T.Rig] = []

    def factory(**kwargs: Any) -> T.Rig:
        rig = T.Rig(tmp_path / "state", **kwargs)
        made.append(rig)
        return rig

    yield factory
    for rig in made:
        assert rig.all_unexpected() == [], f"unexpected requests: {rig.all_unexpected()}"


# --- F1: the chance one lands -----------------------------------------------------------------


def test_land_chance_is_the_chance_one_link_is_still_there() -> None:
    # one link, one active team ahead, no trend: gone 0.04, so it is still there with 0.96
    p = C.plan([C.fa(9101, proj=14.0)], teams=C.teams(1))
    assert p.links[0].gone_chance == 0.04
    assert p.land_chance == 0.96  # 1 - 0.04
    # nobody ahead of Eric: nothing can be taken first, so one lands for sure
    first = C.plan([C.fa(9101, proj=14.0)])
    assert first.links[0].gone_chance == 0.0
    assert first.land_chance == 1.0  # 1 - 0
    # no links: 0
    assert C.plan([]).land_chance == 0.0


def test_land_chance_with_several_links_is_one_minus_the_product_of_gone() -> None:
    # three active teams ahead, every add trending at the full rate: p = 0.34 per team, so each
    # link is gone 1 - 0.66^3 = 1 - 0.287496 = 0.7125. Still there: 1 - 0.7125^n.
    # n = 1: 0.2875; n = 2: 1 - 0.50765625 = 0.4923; n = 3: 1 - 0.36170 = 0.6383;
    # n = 4: 1 - 0.25772 = 0.7423: under 0.90 at the cap, so the chain stops at CHAIN_MAX.
    adds = [C.fa(9100 + i, proj=20.0 - i, change=10.0) for i in range(5)]
    p = C.plan(adds, teams=C.teams(3))
    assert [lk.gone_chance for lk in p.links] == [0.7125] * 4
    assert p.land_chance == 0.7423
    assert len(p.links) == CHAIN_MAX
    assert [(x.player_id, x.reason) for x in p.left_out] == [(9104, "chain full")]


def test_depth_stops_when_the_chain_is_likely_to_land() -> None:
    # one active team ahead, trending: gone 0.34 each. Still there: 1 - 0.34^n:
    # n = 1: 0.66; n = 2: 1 - 0.1156 = 0.8844 (under 0.90, one more link);
    # n = 3: 1 - 0.039304 = 0.9607, so the chain stops with three links.
    adds = [C.fa(9100 + i, proj=20.0 - i, change=10.0) for i in range(5)]
    p = C.plan(adds, teams=C.teams(1))
    assert [lk.add_id for lk in p.links] == [9100, 9101, 9102]
    assert p.land_chance == 0.9607
    assert {(x.player_id, x.reason) for x in p.left_out} == {
        (9103, "not needed: chain lands 0.96"), (9104, "not needed: chain lands 0.96"),
    }


def test_nobody_ahead_means_one_backup_and_no_more() -> None:
    # Eric first: every gone chance is 0, so one link already lands for sure; the pitch still
    # wants one backup when another add clears the bar, and no more than that.
    adds = [C.fa(9100 + i, proj=20.0 - i) for i in range(4)]
    p = C.plan(adds)
    assert len(p.links) == MIN_LINKS == 2
    assert p.land_chance == 1.0
    assert [(x.player_id, x.reason) for x in p.left_out] == [
        (9102, "not needed: chain lands 1.00"), (9103, "not needed: chain lands 1.00"),
    ]


def test_the_card_prints_the_chance_one_lands(make_rig: MakeRig) -> None:
    rig = make_rig()
    rig.pass_()
    body = rig.relay.posts[-1]["body"]
    assert "20% likely gone first" in body and "7% likely gone first" in body
    # gone 0.2003 and 0.0706: both gone is 0.2003 x 0.0706 = 0.014142, so one lands 0.9859
    assert "Chance one lands: 99%" in body
    post = next(r for r in rig.log_lines("waiver-card") if r["event"] == "post")
    assert post["land_chance"] == 0.9859  # the outcome log holds the same number


def _rig_with_adds(make_rig: MakeRig, trending: list[float], *, apply: bool) -> T.Rig:
    """Eric last in the order (three teams ahead) and one RB add per entry of *trending*, best
    first (Adam Add, Bob Back, then new ones), each with that percentChange."""
    rig = make_rig(apply=apply)
    for team in rig.e.week_payload["teams"]:
        team["waiverRank"] = 4 if team["id"] == T.ME else team["id"] - 1
    extra = [(9106, "Cal Cover", 8.5), (9107, "Dan Dash", 8.0)]
    for pid, name, projection in extra[: max(0, len(trending) - 2)]:
        rig.e.add_fa(pid, name, projection)
    for pid, change in zip((T.ADD1, T.ADD2, 9106, 9107), trending, strict=False):
        rig.e._fa(pid)["player"]["ownership"]["percentChange"] = change  # pyright: ignore
    return rig


@pytest.mark.parametrize(
    ("trending", "adds"),
    [([10.0, 10.0, 0.0], [T.ADD1, T.ADD2, 9106]),
     ([10.0, 10.0, 10.0, 10.0], [T.ADD1, T.ADD2, 9106, 9107])],
)
def test_filing_files_every_link_the_card_showed(
    make_rig: MakeRig, trending: list[float], adds: list[int]
) -> None:
    # Three teams ahead. With trend 10, 10, 0 the gone chances are 0.4856, 0.4856, 0.0914:
    # still there 1 - 0.4856^2 = 0.7642 after two links, 1 - 0.0216 = 0.9784 after three.
    # With four trending adds 1 - 0.4856^3 = 0.8855 after three (under 0.90), so four links.
    rig = _rig_with_adds(make_rig, trending, apply=True)
    rig.open_card()
    snap = rig.rec().snapshot
    assert snap is not None and [k.add_id for k in snap.links] == adds
    assert rig.approve()["text"] == "Approved: filing"
    rig.drain()
    assert rig.rec().state == FILED
    # every approved add is filed, in the card's order: the filing step must not cut the
    # chain by "chance one lands" (it has no teams ahead, so that chance is 1.0 there)
    assert [(w, a, d) for w, a, d in rig.e.posts] == [(T.WEEK, a, T.DROP) for a in adds]
    assert rig.rec().status_text.startswith(f"Filed {len(adds)} claims")


# --- F3: the depth chart counts only the add's own team ---------------------------------------


def _pool_with_star_on(pro_team_id: int, status: str = "ONTEAM") -> list[dict[str, Any]]:
    pool = world.fx("pool.json")["players"]
    star = next(p for p in pool if p["id"] == world.STAR)
    star["player"]["proTeamId"] = pro_team_id
    star["status"] = status
    if status == "FREEAGENT":
        star["onTeamId"] = 0
    return pool


def _old_read() -> ProjectionHistory:
    old = ProjectionHistory()
    old.record(world.LEAGUE, world.ADD, Reading(world.NEWS_AT - 1000, world.WEEK, 1100, None))
    return old


def test_out_player_on_the_same_team_still_gives_the_role_factor() -> None:
    inputs, _, _ = world.gather(
        world.FakeReads(pool=_pool_with_star_on(30)), news=world.star_news(), history=_old_read()
    )
    assert world.ADD in inputs.factors  # the control: only the team id differs below
    assert "Star Rusher OUT" in inputs.role_reasons[world.ADD]


@pytest.mark.parametrize(("pro_team", "status"), [(40, "ONTEAM"), (0, "FREEAGENT")])
def test_out_player_who_left_the_team_gives_no_factor_and_costs_no_news(
    pro_team: int, status: str
) -> None:
    news = world.News({world.STAR: Headline("Star Rusher ruled out", world.NEWS_AT)})
    inputs, _, _ = world.gather(
        world.FakeReads(pool=_pool_with_star_on(pro_team, status)), news=news,
        history=_old_read(),
    )
    assert world.ADD not in inputs.factors
    assert "Star Rusher" not in inputs.role_reasons[world.ADD]
    assert world.STAR not in news.asked  # no request from the news budget for him
    chain = inputs.build()
    assert chain.links and chain.links[0].factor == 1.0
    assert chain.links[0].gain == 600  # the add's own 11.00 over the 5.00 drop, no x1.15


# --- F4: nothing is posted once the cutoff has passed -----------------------------------------


def _no_card_rows(rig: T.Rig) -> list[dict[str, Any]]:
    return [r for r in rig.log_lines("waiver-card") if r["event"] == "no-card"]


def _quiet(rig: T.Rig) -> tuple[int, int, int]:
    return len(rig.relay.posts), len(rig.relay.edits), len(rig.store.records(T.DAVIS, T.WEEK))


def test_all_links_past_their_cutoff_post_nothing_and_say_so_once(make_rig: MakeRig) -> None:
    rig = make_rig(clock=T.Clock(T.NOW + 14 * T.HOUR))  # cutoff (process - 2 h) was 1 h ago
    for _ in range(3):
        rig.pass_()
        rig.clock.ms += 5 * 60_000
    assert _quiet(rig) == (0, 0, 0)  # no card, no edit, no record
    rows = _no_card_rows(rig)
    assert len(rows) == 3 and {r["reason"] for r in rows} == {"past-cutoff"}
    assert rig.notify.texts == [
        "Audible Davis Drive Alumni FF League: waiver claim window missed, week 17"
    ]  # one notice over three passes: the league and the week, no time, no player
    assert not re.search(r"Adam|Bob|\d:\d\d|[AP]M|EST", rig.notify.texts[0])


def test_one_link_still_open_posts_nothing_now_and_a_card_later(make_rig: MakeRig) -> None:
    rig = make_rig()
    rig.e.set_fa_process(T.ADD1, T.NOW + T.HOUR)  # Adam's cutoff was an hour ago
    rig.pass_()
    assert _quiet(rig) == (0, 0, 0)
    assert [r["reason"] for r in _no_card_rows(rig)] == ["past-cutoff"]
    assert rig.notify.texts == []  # Bob's window is open: only a log line
    rig.e.remove_fa(T.ADD1)  # Adam's claim was processed and he left the waiver pool
    rig.pass_()
    assert len(rig.relay.posts) == 1 and rig.rec().state == OPEN
    assert [k.add_id for k in rig.rec().snapshot.links] == [T.ADD2]  # type: ignore[union-attr]
    assert rig.notify.texts == []


def test_no_links_is_a_no_card_without_a_notice(make_rig: MakeRig) -> None:
    rig = make_rig(clock=T.Clock(T.NOW + 14 * T.HOUR))
    for pid in (T.ADD1, T.ADD2):
        rig.e.remove_fa(pid)
    rig.pass_()
    assert _quiet(rig) == (0, 0, 0)
    assert [r["reason"] for r in _no_card_rows(rig)] == ["no-links"]
    assert rig.notify.texts == []


def test_no_waiver_date_is_a_no_card_without_a_notice(make_rig: MakeRig) -> None:
    rig = make_rig(clock=T.Clock(T.NOW + 14 * T.HOUR))
    rig.e.set_fa_process(T.ADD1, None)
    rig.pass_()
    assert _quiet(rig) == (0, 0, 0)
    assert [r["reason"] for r in _no_card_rows(rig)] == ["no-waiver-date"]
    assert rig.notify.texts == []


def test_open_card_is_left_alone_when_the_rebuilt_plan_is_past_its_cutoff(
    make_rig: MakeRig,
) -> None:
    rig = make_rig()
    old = rig.open_card()
    assert old.snapshot is not None and old.snapshot.cutoff_ms == T.CUTOFF
    # ESPN moves both waiver dates to an hour from now: the rebuilt plan's cutoff is an hour
    # past, while the card's own cutoff (13 h out) is still open
    rig.clock.ms = T.NOW + 30 * 60_000
    for pid in (T.ADD1, T.ADD2):
        rig.e.set_fa_process(pid, T.NOW + T.HOUR)
    before = _quiet(rig)
    rig.pass_()
    assert _quiet(rig) == before  # no edit, no second card
    assert rig.rec().ref == old.ref and rig.rec().state == OPEN
    assert [r["reason"] for r in _no_card_rows(rig)] == ["past-cutoff"]
    assert rig.notify.texts == []  # a record exists for the week: no "missed" notice
    # a link leaving the pool would replace the card; past the cutoff it does not
    rig.e.remove_fa(T.ADD1)
    rig.pass_()
    assert _quiet(rig) == before and rig.rec().ref == old.ref
    # and the card expires on its own cutoff
    rig.clock.ms = T.CUTOFF + 1
    rig.pass_()
    assert rig.rec().state == EXPIRED and len(rig.relay.posts) == 1


# --- F5: the default drop is the lowest by the weighted score -----------------------------------


def _two_week_roster(week16_17: dict[int, tuple[float, ...]]) -> list[Any]:
    """The chain test roster with bench RBs 203 and 204 given [week 16, week 17] projections."""
    out = []
    for e in C.roster():
        if e.player_id in week16_17:
            values = week16_17[e.player_id]
            e = replace(
                e, projection=values[0], projections=tuple(zip((16, 17), values, strict=False))
            )
        out.append(e)
    return out


def test_default_drop_is_the_lowest_weighted_score_not_the_lowest_this_week() -> None:
    # RB Three 5.0 now and 12.0 next week: 5.00 + 0.5 x 12.00 = 11.00. RB Four 6.0 now and no
    # projection next week (counts 0): 6.00. The add is 15.0 and 15.0: 15.00 + 7.50 = 22.50.
    r = _two_week_roster({203: (5.0, 12.0), 204: (6.0,)})
    add = C.fa(9201, "RB", 15.0, projections=((16, 15.0), (17, 15.0)))
    p = C.plan([add], r=r, weeks=[16, 17])
    assert p.drop is not None and (p.drop.player_id, p.drop.score) == (204, 600)
    assert p.links[0].gain == 1650  # 22.50 - 6.00, not 22.50 - 11.00 = 11.50
    # the dropdown pick for the other one still works and gives the smaller gain
    other = C.plan([add], r=r, weeks=[16, 17], drop_id=203)
    assert other.drop is not None and other.links[0].gain == 1150


def test_default_drop_ties_go_to_this_weeks_points_then_the_player_id() -> None:
    add = C.fa(9201, "RB", 15.0, projections=((16, 15.0), (17, 15.0)))
    # 203: 2.0 now, 8.0 next week = 2.00 + 4.00 = 6.00; 204: 6.0 now, none next = 6.00. A tie:
    # the lower this-week points (203, 2.0) win
    r = _two_week_roster({203: (2.0, 8.0), 204: (6.0,)})
    p = C.plan([add], r=r, weeks=[16, 17])
    assert p.drop is not None and (p.drop.player_id, p.drop.score) == (203, 600)
    # the same on both weeks: the lower player id
    same = _two_week_roster({203: (4.0, 4.0), 204: (4.0, 4.0)})
    q = C.plan([add], r=same, weeks=[16, 17])
    assert q.drop is not None and q.drop.player_id == 203


def test_one_counted_week_picks_the_this_week_lowest_as_before() -> None:
    adds = [C.fa(9201, "RB", 14.0), C.fa(9101, "WR", 14.0)]
    p = C.plan(adds)
    # the lowest RB is 204 (5.0) and the lowest WR 305 (4.0); the WR chain gains more (10.0)
    assert p.drop is not None and (p.drop.player_id, p.drop.score) == (305, 400)
    assert [lk.gain for lk in p.links] == [1000]
