"""G-SEAT-CALL -- the sim's seat names the pick the cockpit names.

THE SEAT USED TO CALL AN OLDER THE CALL. `AudibleSeat.choose` rebuilt The Call's rows by hand
without `vorp`, `grab_now` and `fills_need`, skipped `candidate_pool`, and measured survival to
the pick being made (`my_next_pick`) instead of the one after it (`survival_horizon`), with no
`last_pick`. `real` minus a `no_*` ablation therefore measured an older Call than the page
renders, and season-sim check T4 (does The Call's timing term matter on the production board)
could not be answered from it.

Now every arm but `legacy` and `legacy_recommend` calls `state._the_call` itself. These gates
compare the seat's pick against `build_state(svc)["the_call"]` -- the page's own payload -- in
six hand-built states, each chosen because the old seat and production part ways in it (all
but EARLY and LAST, which are controls and must agree on both sides).

EXPECTED, measured against 12e9abd on 2026-12-18:

    state      production   old seat   why they part
    EARLY      a            a          control
    GRAB_NOW   g            x          old rows carry no `grab_now`: x's higher score wins
    WHEEL      x            y          survival measured to pick 16, not the next one, 17
    SLACK0     kk           bigwr      no `candidate_pool` narrowing at slack 0, no `fills_need`
    K_BENCH    wx           kk         no `vorp`, so the K/D-ST rule sees a zero-VORP specialist
    LAST       (parity)     (parity)   last pick of the draft

RED CHECK: with the old seat put back, the parity gate fails in GRAB_NOW, WHEEL, SLACK0 and
K_BENCH. MUTATION CHECK: with `survival_horizon` swapped for `my_next_pick` in the clock the
seat hands production, the WHEEL parity gate fails.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from audible.draft import urgency
from audible.server import state as state_mod
from audible.server.state import build_state
from sim import harness
from sim.harness import current_pick_after, entry, filler, standard_league
from sim.seat import AudibleSeat

Spec = tuple[str, str, int]  # (player id, position, board rank)

# Depth below anything a gate asserts on, so replacement baselines are not degenerate.
DEPTH = (
    ("wr", 40, "WR", 100), ("rb", 40, "RB", 200), ("te", 20, "TE", 300),
    ("qb", 20, "QB", 400), ("k", 10, "K", 500), ("df", 10, "DEF", 600),
)

MODES = ("real", "no_need", "no_bye", "no_urgency", "no_slice")


def mk(
    tmp_path: Path,
    mine: list[Spec],
    extra: list[Spec],
    adps: dict[str, float] | None = None,
    rounds: int | None = None,
    *,
    mode: str = "real",
) -> tuple[Any, AudibleSeat]:
    """A cockpit holding *mine*, with *extra* still available, and a seat reading it."""
    adps = adps or {}
    entries = [
        entry(pid, pid, pos, rank, adp=adps.get(pid)) for pid, pos, rank in (*mine, *extra)
    ]
    for prefix, count, pos, first in DEPTH:
        entries += filler(prefix, count, pos, first)
    league = standard_league()
    svc = harness.service(
        league, tmp_path,
        current_pick=current_pick_after(len(mine), league.num_teams),
        entries=entries, my_player_ids=[m[0] for m in mine],
    )
    if rounds:
        svc.session.rounds = rounds
    assert svc.board is not None
    seat = AudibleSeat(
        service=svc,
        board=svc.board,
        byes=state_mod.served_byes(svc),
        by_index={e.player_id: i for i, e in enumerate(svc.board.entries)},
        mode=mode,
    )
    return svc, seat


def pick_of(svc: Any, seat: AudibleSeat) -> str:
    """The id the seat takes. `unfilled=()` keeps the harness deadline out of it."""
    assert svc.board is not None
    index = seat.choose(0, taken=[False] * len(svc.board.entries), rows=[], remaining=0,
                        unfilled=())
    assert index >= 0, "the seat returned no pick"
    return str(svc.board.entries[index].player_id)


def production(svc: Any) -> str:
    return str(build_state(svc)["the_call"]["pick"]["id"])


# --- the six states --------------------------------------------------------------------

_SLACK0_MINE: list[Spec] = [
    ("q", "QB", 1), ("r1", "RB", 2), ("r2", "RB", 3),
    ("w1", "WR", 4), ("w2", "WR", 5), ("w3", "WR", 6),
    ("t", "TE", 7), ("f", "RB", 8),
    *[(f"b{i}", "RB", 8 + i) for i in range(1, 9)],
]

# name -> (mine, extra, adps, rounds, what production names)
STATES: dict[str, tuple[list[Spec], list[Spec], dict[str, float], int | None, str | None]] = {
    "EARLY": (
        [], [("a", "RB", 1), ("b", "WR", 2)], {}, None, "a",
    ),
    "GRAB_NOW": (
        [],
        [("x", "RB", 1), ("g", "WR", 3), *[(f"md{i}", "WR", 50 + i) for i in range(13)]],
        {**{f"md{i}": 1.0 + 0.6 * i for i in range(13)}, "g": 1.5, "x": 9.9},
        None, "g",
    ),
    "WHEEL": (
        [("m1", "QB", 40)],
        [("x", "RB", 1), ("x2", "RB", 4), ("y", "WR", 2), ("y2", "WR", 5)],
        {"x": 26.0, "x2": 100.0, "y": 16.0, "y2": 90.0},
        None, "x",
    ),
    "SLACK0": (
        _SLACK0_MINE,
        [("bigwr", "WR", 9), ("kk", "K", 30), ("dd", "DEF", 31)],
        {}, 18, "kk",
    ),
    "K_BENCH": (
        [*_SLACK0_MINE[:8], ("w4", "WR", 9), ("w5", "WR", 10)],
        [("wx", "WR", 11), ("kk", "K", 12)],
        {}, None, "wx",
    ),
    "LAST": (
        [*_SLACK0_MINE, ("b9", "RB", 17)],
        [("kk", "K", 30), ("wz", "WR", 31)],
        {}, 18, None,
    ),
}


def build(tmp_path: Path, name: str, *, mode: str = "real") -> tuple[Any, AudibleSeat]:
    mine, extra, adps, rounds, _ = STATES[name]
    return mk(tmp_path, mine, extra, adps, rounds, mode=mode)


@pytest.mark.parametrize("name", list(STATES))
def test_g1_the_seat_names_the_pick_the_page_names(tmp_path: Path, name: str) -> None:
    """PARITY: mode `real` takes exactly what `build_state`'s own payload names."""
    svc, seat = build(tmp_path, name)
    prod = production(svc)
    expected = STATES[name][4]
    if expected is not None:
        assert prod == expected, f"{name}: production now names {prod}, was measured as {expected}"
    assert pick_of(svc, seat) == prod


def test_g1_last_is_the_last_pick_of_the_draft(tmp_path: Path) -> None:
    """LAST must be what it says, or its parity row is a control for nothing."""
    svc, _ = build(tmp_path, "LAST")
    clock = build_state(svc)["clock"]
    assert clock["survival_horizon"] is None
    assert clock["my_picks_remaining"] == 1


def test_g2_no_urgency_ignores_the_grab_now_flag(tmp_path: Path) -> None:
    """With `grab_now` neutralised, x's higher `effective_score` wins where production
    (and `real`) names g."""
    svc, seat = build(tmp_path, "GRAB_NOW", mode="no_urgency")
    returned: list[dict[str, Any]] = []
    real_call = state_mod._the_call

    def spy(*args: Any, **kwargs: Any) -> dict[str, Any]:
        out = real_call(*args, **kwargs)
        returned.append(out)
        return out

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(state_mod, "_the_call", spy)
        picked = pick_of(svc, seat)
    assert len(returned) == 1
    assert returned[0]["pick"]["id"] == "x"
    assert picked == "x"
    assert production(svc) == "g", "the control: production's grab_now still names g"


def test_g2_no_urgency_skips_nobody_as_likely_to_last(tmp_path: Path) -> None:
    """With `survival_horizon` None `survives_by` is None everywhere, so the WHEEL filter that
    sends production past x does not run."""
    svc, seat = build(tmp_path, "WHEEL", mode="no_urgency")
    returned: list[dict[str, Any]] = []
    real_call = state_mod._the_call

    def spy(*args: Any, **kwargs: Any) -> dict[str, Any]:
        out = real_call(*args, **kwargs)
        returned.append(out)
        return out

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(state_mod, "_the_call", spy)
        pick_of(svc, seat)
    assert len(returned) == 1
    assert returned[0]["skipped_as_likely_to_last"] == []

    # The control, so the empty list means something: `real` does skip someone here.
    svc2, seat2 = build(tmp_path / "control", "WHEEL")
    with pytest.MonkeyPatch.context() as mp:
        returned.clear()
        mp.setattr(state_mod, "_the_call", spy)
        pick_of(svc2, seat2)
    assert returned[0]["skipped_as_likely_to_last"] != []


@pytest.mark.parametrize("mode", MODES)
def test_g3_an_unavailable_call_raises_instead_of_passing_silently(
    tmp_path: Path, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_the_call` swallows exceptions and answers `why_none == 'unavailable'`; in the sim
    that must be a RuntimeError, or a forfeited pick reads as an ordinary one."""
    svc, seat = build(tmp_path, "EARLY", mode=mode)

    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise ValueError("the call is broken")

    monkeypatch.setattr(urgency, "the_call", boom)
    with pytest.raises(RuntimeError, match="unavailable"):
        pick_of(svc, seat)


def test_g3_no_slice_restores_top_n_even_when_the_call_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc, seat = build(tmp_path, "EARLY", mode="no_slice")
    before = urgency.TOP_N

    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise ValueError("the call is broken")

    monkeypatch.setattr(urgency, "the_call", boom)
    with pytest.raises(RuntimeError):
        pick_of(svc, seat)
    assert before == urgency.TOP_N


@pytest.mark.parametrize("mode", ["legacy", "legacy_recommend"])
def test_g4_the_legacy_arms_do_not_call_production(
    tmp_path: Path, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They reproduce older code on purpose."""
    svc, seat = build(tmp_path, "WHEEL", mode=mode)
    calls: list[int] = []

    def spy(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append(1)
        return {"pick": None, "runner_up": None, "why_none": "spy"}

    monkeypatch.setattr(state_mod, "_the_call", spy)
    pick_of(svc, seat)
    assert calls == []


def test_g5_the_watch_keys_are_recommendation_orders_over_the_rows_the_call_got(
    tmp_path: Path,
) -> None:
    """B6's dead-key invariant reads these; they must describe the sort production runs."""
    svc, seat = build(tmp_path, "GRAB_NOW")
    seat.watch = SimpleNamespace(sort_keys=[], signal_keys={})
    pick_of(svc, seat)
    assert seat.watch.signal_keys == {0: "grab_now", 1: "effective_score"}
    assert seat.watch.sort_keys and all(len(k) == 3 for k in seat.watch.sort_keys)
    assert any(k[0] is False for k in seat.watch.sort_keys), "grab_now rows sort first"

    svc2, seat2 = build(tmp_path / "nu", "GRAB_NOW", mode="no_urgency")
    seat2.watch = SimpleNamespace(sort_keys=[], signal_keys={})
    pick_of(svc2, seat2)
    assert all(k[0] is True for k in seat2.watch.sort_keys), "no_urgency rows carry no grab_now"

    svc3, seat3 = build(tmp_path / "lg", "GRAB_NOW", mode="legacy")
    seat3.watch = SimpleNamespace(sort_keys=[], signal_keys={})
    pick_of(svc3, seat3)
    assert seat3.watch.signal_keys == {0: "effective_score"}
    assert all(len(k) == 2 for k in seat3.watch.sort_keys)
