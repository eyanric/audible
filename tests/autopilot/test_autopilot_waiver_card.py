"""The waiver card text, its relay limits, and the card store (job 4a). Offline."""

from __future__ import annotations

import dataclasses
import json
import re
import threading
from pathlib import Path
from typing import Any

import pytest
import test_autopilot_waiver_inputs as world

from audible.adapters.espn import Headline
from audible.autopilot import waiver_card as wc
from audible.autopilot.chain import ChainLink, ChainPlan, LeftOut, StarterComparison
from audible.autopilot.projection_history import ProjectionHistory, Reading
from audible.autopilot.waiver_inputs import ChainInputs

# Copied from the relay contract (Haven haven-notify), not imported from the code under test.
RELAY_VALUE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
RELAY_REF = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

NAME = "Davis Drive"


def _world() -> tuple[ChainInputs, ChainPlan]:
    old = ProjectionHistory()  # an earlier read before the news: the role factor applies
    old.record(world.LEAGUE, world.ADD, Reading(world.NEWS_AT - 1000, world.WEEK, 1100, None))
    inputs, _, _ = world.gather(news=world.star_news(), history=old)
    return inputs, inputs.build()


def _link(add_id: int = 1, **kw: Any) -> ChainLink:
    base: dict[str, Any] = {
        "add_id": add_id, "name": f"Add {add_id}", "position_id": 2, "score": 1200, "gain": 700,
        "gone_chance": 0.25, "waiver_process_ms": world.NOW + 3_600_000 * 15,
        "cutoff_ms": 1798610400000, "starter": None, "factor": 1.0, "factor_reason": None,
    }
    return ChainLink(**{**base, **kw})


def _plan(inputs: ChainInputs, links: tuple[ChainLink, ...], **kw: Any) -> ChainPlan:
    real = inputs.build()
    assert real.drop is not None
    base = dataclasses.replace(
        real, links=links, cutoff_ms=min((k.cutoff_ms or 0) for k in links) if links else None,
    )
    return dataclasses.replace(base, **kw)


def test_render_lines_and_order() -> None:
    inputs, plan = _world()
    card = wc.render(plan, inputs, league_name=NAME)
    assert card is not None and plan.drop is not None
    assert card.title == "Waiver claims, Davis Drive, week 17"
    lines = card.body.split("\n")
    first = plan.links[0]
    assert first.name == "Adam Add"
    starter = first.starter
    assert starter is not None
    assert lines[0] == (
        f"1. Add Adam Add (RB): +{first.gain / 100:.1f} over {plan.drop.name}; "
        f"vs your starter {starter.starter_name} {starter.difference / 100:+.1f}; "
        f"{first.gone_chance * 100:.0f}% likely gone first"
    )
    assert lines[1] == "   news: Adam Add expected to lead the backfield (1h ago)"
    assert lines[2].startswith("   role: Star Rusher OUT (depth ahead of Adam Add)")
    n = len(plan.links)
    second_at = 3
    assert lines[second_at].startswith("2. Add Bob Back (RB): +")
    tail = lines[-3:]
    assert tail == [
        f"Drop: {plan.drop.name} (pick another below)",
        f"Chance one lands: {plan.land_chance * 100:.0f}%",
        f"Decide by {wc.format_time(plan.cutoff_ms or 0)}; no answer = nothing filed",
    ]
    assert n == 2 and not any(line.startswith("Left out") for line in lines)  # no previous
    ben = next(o for o in card.select if o.value == "203")
    assert (ben.label, ben.description, ben.default) == (
        "Ben Benchrb (RB) 5.0", "bench, 5.0 pts", True,
    )
    assert [b.value for b in card.buttons] == ["approve", "deny"]
    assert [b.label for b in card.buttons] == ["Approve", "Deny"]


def test_render_without_starter_or_news_or_role() -> None:
    inputs, plan = _world()
    bare = dataclasses.replace(inputs, headlines={})
    link = _link(1, starter=None)
    card = wc.render(_plan(bare, (link,), drop=plan.drop), bare, league_name=NAME)
    assert card is not None
    assert card.body.split("\n")[0] == (
        f"1. Add Add 1 (RB): +7.0 over {plan.drop.name if plan.drop else ''}; 25% likely gone first"
    )
    assert "news:" not in card.body and "role:" not in card.body
    # a headline with no time has no age; a future one neither
    for stamp in (None, bare.built_ms + 60_000):
        h = dataclasses.replace(inputs, headlines={1: Headline("Short headline", stamp)})
        text = wc.render(_plan(h, (link,), drop=plan.drop), h, league_name=NAME)
        assert text is not None and "   news: Short headline\n" in text.body


def test_render_eastern_time() -> None:
    # Wed 2026-12-30 06:00Z is 1:00 AM EST (winter); 2026-07-01 17:30Z is 1:30 PM EDT
    assert wc.format_time(1798610400000) == "Wed 1:00 AM EST"
    assert wc.format_time(1798610400000 + 11 * 3_600_000) == "Wed 12:00 PM EST"
    assert wc.format_time(1782927000000) == "Wed 1:30 PM EDT"
    inputs, plan = _world()
    assert plan.cutoff_ms == 1798617600000 - 2 * 3_600_000
    card = wc.render(plan, inputs, league_name=NAME)
    assert card is not None and "Decide by Wed 1:00 AM EST; no answer = nothing filed" in card.body


def test_render_utc_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(_key: str) -> Any:
        raise wc.ZoneInfoNotFoundError("no tzdata")

    monkeypatch.setattr(wc, "ZoneInfo", missing)
    assert wc.format_time(1798610400000) == "06:00 UTC"
    inputs, plan = _world()
    card = wc.render(plan, inputs, league_name=NAME)
    assert card is not None
    assert "Decide by 06:00 UTC; no answer" in card.body and "EST" not in card.body


def test_render_body_cut_3500() -> None:
    inputs, plan = _world()
    long = "x" * 700
    links = tuple(
        _link(i, name=long, factor_reason=long, starter=StarterComparison(9, long, 500, 900, 400))
        for i in range(1, 5)
    )
    heads = {i: Headline(long, 0) for i in range(1, 5)}
    big = dataclasses.replace(inputs, headlines=heads)
    left = tuple(LeftOut(100 + i, long, long) for i in range(9))
    previous = wc.Snapshot(1, "D", tuple(
        wc.SnapshotLink(100 + i, long, "RB", 700, 5) for i in range(9)
    ), 5)
    card = wc.render(_plan(big, links, left_out=left), big, league_name=NAME, previous=previous)
    assert card is not None
    assert len(card.body) <= wc.BODY_MAX == 3500
    # whole lines only, and the decision lines survive the cut
    assert card.body.split("\n")[-1].startswith("Decide by") or "Decide by" in card.body
    assert "Decide by" in card.body and "Chance one lands" in card.body
    assert all(len(line) <= 700 for line in card.body.split("\n"))
    # a body that fits is left alone
    short = wc.render(plan, inputs, league_name=NAME)
    assert short is not None and len(short.body) < 3500
    # the relay's own limits hold for the posted JSON
    prompt = card.to_prompt(ref="r-1", callback="http://x/")
    assert len(prompt["title"]) <= 200 and len(prompt["body"]) <= 3500


def test_render_left_out_only_from_previous_max_5() -> None:
    inputs, plan = _world()
    now_ids = {k.add_id for k in plan.links}
    gone = [wc.SnapshotLink(500 + i, f"Gone {i}", "RB", 600, 5) for i in range(7)]
    kept = [wc.SnapshotLink(k.add_id, k.name, "RB", k.gain, 5) for k in plan.links]
    previous = wc.Snapshot(203, "Ben Benchrb", tuple(kept + gone), 5)
    with_reason = dataclasses.replace(plan, left_out=(LeftOut(500, "Gone 0", "under 3.0 pts"),))
    card = wc.render(with_reason, inputs, league_name=NAME, previous=previous)
    assert card is not None
    out = [x for x in card.body.split("\n") if x.startswith("Left out:")]
    assert len(out) == 5  # seven went, five are shown
    assert out[0] == "Left out: Gone 0: under 3.0 pts"
    assert out[1] == "Left out: Gone 1: no longer qualifies"
    assert not any(f"Left out: {k.name}" in card.body for k in plan.links)
    assert now_ids  # the adds still in the chain never appear as left out
    none_gone = wc.render(plan, inputs, league_name=NAME,
                          previous=wc.Snapshot(203, "B", tuple(kept), 5))
    assert none_gone is not None and "Left out" not in none_gone.body
    # the left-out lines come after the decision lines
    lines = card.body.split("\n")
    assert lines.index(out[0]) > max(i for i, x in enumerate(lines) if x.startswith("Decide by"))


def test_select_values_match_relay_regex() -> None:
    inputs, plan = _world()
    card = wc.render(plan, inputs, league_name=NAME)
    assert card is not None
    assert 1 <= len(card.select) <= 25 and sum(o.default for o in card.select) == 1
    assert plan.drop is not None
    default = next(o for o in card.select if o.default)
    assert default.value == str(plan.drop.player_id)
    for option in card.select:
        assert RELAY_VALUE.match(option.value) and 1 <= len(option.label) <= 80
        assert len(option.description) <= 100 and option.description.startswith("bench, ")
    assert RELAY_VALUE.match(str(-16004))  # an ESPN D/ST id is negative and still passes
    dst = dataclasses.replace(plan.droppables[0], player_id=-16004, name="N" * 200)
    odd = _plan(inputs, plan.links, droppables=(dst,), drop=dataclasses.replace(
        plan.drop, player_id=-16004))
    shown = wc.render(odd, inputs, league_name=NAME)
    assert shown is not None
    assert shown.select[0].value == "-16004" and shown.select[0].default
    assert len(shown.select[0].label) == 80
    prompt = shown.to_prompt(ref="a-b", callback="http://audible-waivers.audible.svc.cluster.local/x")
    assert prompt["kind"] == "card" and prompt["channel"] == "alerts"
    assert [o["value"] for o in prompt["options"]] == ["approve", "deny"]
    assert prompt["select"]["options"][0]["default"] is True
    assert len(prompt["select"]["placeholder"]) <= 150


def test_ref_matches_relay_regex() -> None:
    ref = wc.make_ref("espn_davis_drive", 17, 2, 1798563600000)
    assert ref == "espn_davis_drive-w17-2-29976060"
    assert RELAY_REF.match(ref) and len(ref) <= 64
    weird = wc.make_ref("my.league:1 x", 17, 12, 1798563600000)
    assert RELAY_REF.match(weird) and weird.startswith("my_league_1_x-w17-12-")
    with pytest.raises(ValueError, match="pattern"):
        wc.make_ref("l" * 70, 17, 1, 0)


def test_render_empty_plan_none() -> None:
    inputs, plan = _world()
    empty = dataclasses.replace(plan, drop=None, links=(), cutoff_ms=None, land_chance=0.0)
    assert wc.render(empty, inputs, league_name=NAME) is None
    assert wc.snapshot_of(empty) is None
    nothing_to_file = dataclasses.replace(inputs, free_agents=())
    assert wc.render(nothing_to_file.build(), nothing_to_file, league_name=NAME) is None


def test_render_none_cutoff_no_card() -> None:
    inputs, plan = _world()
    undated = dataclasses.replace(
        plan, links=(dataclasses.replace(plan.links[0], waiver_process_ms=None, cutoff_ms=None),
                     *plan.links[1:]), cutoff_ms=None,
    )
    assert undated.links and wc.render(undated, inputs, league_name=NAME) is None


# --- the store ------------------------------------------------------------------------------


def _snapshot(drop: int = 203, adds: tuple[int, ...] = (9101, 9102)) -> wc.Snapshot:
    links = tuple(wc.SnapshotLink(a, f"Add {a}", "RB", 600 + a % 7, 1798610400000) for a in adds)
    return wc.Snapshot(drop, f"Drop {drop}", links, 1798610400000)


def _store(tmp_path: Path) -> wc.CardStore:
    return wc.CardStore.in_dir(tmp_path / "state")


def test_snapshot_of_plan_and_json_roundtrip() -> None:
    _, plan = _world()
    snap = wc.snapshot_of(plan)
    assert snap is not None and plan.drop is not None
    assert snap.drop_id == plan.drop.player_id and snap.cutoff_ms == plan.cutoff_ms
    assert [k.add_id for k in snap.links] == [k.add_id for k in plan.links]
    assert snap.links[0].position == "RB" and snap.links[0].gain == plan.links[0].gain
    assert wc.Snapshot.from_json(json.loads(json.dumps(snap.to_json()))) == snap


def test_store_atomic_and_unreadable_raises(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert store.current("l", 17) is None and store.next_seq("l", 17) == 1
    record = store.create("l", 17, "l-w17-1-5", 1, _snapshot())
    assert record.state == wc.POSTING and record.drop_id == 203
    files = sorted(p.name for p in store.path.parent.iterdir())
    assert files == ["waiver-cards.json"]  # no temp file left behind
    assert wc.CardStore.in_dir(tmp_path / "state").get("l-w17-1-5") == record  # a fresh object
    # an unreadable file raises, and is never overwritten with an empty store
    for text in ("{not json", "[]", '{"version": 9, "cards": []}',
                 '{"version": 1, "cards": [{"league": "l"}]}'):
        store.path.write_text(text, encoding="utf-8")
        with pytest.raises(wc.CardStoreError):
            store.current("l", 17)
        with pytest.raises(wc.CardStoreError):
            store.create("l", 17, "other", 2, _snapshot())
        assert store.path.read_text(encoding="utf-8") == text
    store.path.unlink()
    store.path.mkdir()  # a directory where the file should be: an OSError, not "empty"
    with pytest.raises(wc.CardStoreError):
        store.records()


def test_store_save_failure_leaves_no_temp_and_keeps_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    store.create("l", 17, "a", 1, _snapshot())
    before = store.path.read_text(encoding="utf-8")

    def boom(_a: object, _b: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(wc.os, "replace", boom)
    with pytest.raises(OSError):
        store.create("l", 17, "b", 2, _snapshot())
    monkeypatch.undo()
    assert store.path.read_text(encoding="utf-8") == before
    assert [p.name for p in store.path.parent.iterdir()] == ["waiver-cards.json"]


def test_store_transitions_refuse_illegal(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create("l", 17, "r1", 1, _snapshot())
    legal = {
        wc.POSTING: {wc.OPEN, wc.FAILED, wc.EXPIRED, wc.REPLACED},
        wc.OPEN: {wc.APPROVED, wc.DENIED, wc.EXPIRED, wc.REPLACED, wc.FAILED},
        wc.APPROVED: {wc.FILING, wc.FAILED},
        wc.FILING: {wc.FILED, wc.FAILED},
    }
    for state in wc.STATES:
        for target in wc.STATES:
            store.path.unlink(missing_ok=True)
            store.create("l", 17, "x", 1, _snapshot())
            # walk to `state` by the shortest legal path
            path = {
                wc.POSTING: [], wc.OPEN: [wc.OPEN], wc.APPROVED: [wc.OPEN, wc.APPROVED],
                wc.FILING: [wc.OPEN, wc.APPROVED, wc.FILING],
                wc.FILED: [wc.OPEN, wc.APPROVED, wc.FILING, wc.FILED],
                wc.FAILED: [wc.FAILED], wc.DENIED: [wc.OPEN, wc.DENIED],
                wc.EXPIRED: [wc.EXPIRED], wc.REPLACED: [wc.REPLACED],
            }[state]
            for step in path:
                store.transition("x", step)
            if target in legal.get(state, set()):
                assert store.transition("x", target).state == target
            else:
                with pytest.raises(wc.IllegalTransition):
                    store.transition("x", target)
                assert (store.get("x") or pytest.fail("gone")).state == state
    with pytest.raises(KeyError):
        store.transition("nope", wc.OPEN)
    with pytest.raises(ValueError, match="cannot set"):
        store.transition("x", wc.OPEN, state="filed")
    with pytest.raises(ValueError, match="cannot set"):
        store.update("x", league="other")


def test_store_posting_before_post(tmp_path: Path) -> None:
    """The record is on disk, as ``posting``, by the time create() returns: before any POST."""
    store = _store(tmp_path)
    store.create("l", 17, "r1", 1, _snapshot())
    on_disk = json.loads(store.path.read_text(encoding="utf-8"))
    assert [(c["ref"], c["state"]) for c in on_disk["cards"]] == [("r1", "posting")]
    assert on_disk["cards"][0]["snapshot"]["links"][0]["add_id"] == 9101
    # the relay answered: open, with its time; a crash before this leaves `posting`
    opened = store.transition("r1", wc.OPEN, posted_ms=1234)
    assert (opened.state, opened.posted_ms) == (wc.OPEN, 1234)
    with pytest.raises(ValueError, match="already exists"):
        store.create("l", 17, "r1", 2, _snapshot())


def test_store_current_next_seq_and_update(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create("l", 17, "r1", 1, _snapshot())
    store.create("l", 17, "r2", store.next_seq("l", 17), _snapshot(204))
    store.create("m", 17, "r3", 1, _snapshot())
    assert store.next_seq("l", 17) == 3 and store.next_seq("l", 16) == 1
    current = store.current("l", 17)
    assert current is not None and current.ref == "r2"
    changed = store.update("r2", filed_ids=["tx-1", 2], logged_ids=("tx-1",), status_text="ok")
    assert changed.state == wc.POSTING  # no state change
    assert (changed.filed_ids, changed.logged_ids, changed.status_text) == (
        ("tx-1", "2"), ("tx-1",), "ok",
    )
    assert [r.ref for r in store.records("l", 17)] == ["r1", "r2"]
    assert store.get("zzz") is None


def test_store_two_threads_keep_both(tmp_path: Path) -> None:
    store = _store(tmp_path)
    other = _store(tmp_path)  # a second object over the same file: the lock is process-wide
    errors: list[BaseException] = []

    def work(target: wc.CardStore, tag: str) -> None:
        try:
            for i in range(50):
                ref = f"{tag}-{i}"
                target.create("l", 17, ref, i, _snapshot())
                target.update(ref, status_text=f"seen by {tag}")
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(s, t)) for s, t in ((store, "a"), (other, "b"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    refs = {r.ref for r in store.records()}
    assert len(refs) == 100 and refs == {f"{t}-{i}" for t in "ab" for i in range(50)}
    assert all(r.status_text and r.status_text.startswith("seen by") for r in store.records())
    assert [p.name for p in store.path.parent.iterdir()] == ["waiver-cards.json"]


def test_set_shown_saves_drop_and_links_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    store.create("l", 17, "r1", 1, _snapshot(203, (9101, 9102)))
    saves: list[str] = []
    real = store._save  # pyright: ignore[reportPrivateUsage]

    def counting(records: Any) -> None:
        saves.append("save")
        real(records)

    monkeypatch.setattr(store, "_save", counting)
    shown = store.set_shown("r1", _snapshot(204, (9102,)))
    assert saves == ["save"]  # ONE write for the drop and the links
    on_disk = json.loads(store.path.read_text(encoding="utf-8"))["cards"][0]
    assert on_disk["drop_id"] == 204 and on_disk["snapshot"]["drop_id"] == 204
    assert [k["add_id"] for k in on_disk["snapshot"]["links"]] == [9102]
    assert shown.snapshot == _snapshot(204, (9102,)) and shown.drop_id == 204
    assert shown.state == wc.POSTING  # showing a card does not change its state
