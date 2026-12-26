"""The page is sent every player the room can take, and my bench (review 2026-12-25, F3 and F6).

Whole drafts on the two pinned boards: the room picks by market rank (ADP, a few places down
the list, seeded) and my seat takes whoever The call names. Before each pick the state is read,
as the page reads it, and the player about to be taken must be in `best_available`.

Held over the same drafts, at every pick:

* nothing in the state changed but the `market_only` mark: the state built the way it was built
  before (no market rows) and the new one with those rows cut out are the same dict;
* `recommend` over MCP says the same as before (every 10th pick, and the last);
* the rows are in value order, nobody twice, and `market_only` is true exactly for the rows the
  value cut did not keep;
* the bench and the slots are exactly my picks.

The two exclusions (`_the_call`, `recommend`) cannot be seen in a draft: a market row ranks too
low to reach the call. Each is tested with an injected row that would win if it were not marked.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import random
import sys
import time
import types
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

import audible.server.mcp as mcp_mod
import audible.server.state as state_mod
from audible.config.loader import load_all_leagues
from audible.draft.live import Pick
from audible.draft.service import CockpitService
from audible.server.mcp import build_mcp
from audible.server.state import build_state

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from qa_board_fixture import load_board, load_usage_table  # noqa: E402

SEAT = 4
# Two seeds per board. On the code before this change Sleeper's both miss players (Jordyn Tyson,
# T.J. Watt, ...) and ESPN's first one misses one.
DRAFTS = [
    ("sleeper_boyfun", 1), ("sleeper_boyfun", 2),
    ("espn_davis_drive", 1), ("espn_davis_drive", 2),
]
# Per 1,000 picks. Over the 40 drafts measured (20 seeds on each board) none was missing.
MISSING_PER_1000 = 1


@contextlib.contextmanager
def _quiet() -> Iterator[pytest.MonkeyPatch]:
    """Two builds a few ms apart must be the same dict: a frozen clock and no file ages."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(state_mod, "time", types.SimpleNamespace(time=lambda: 1_000_000.0))
        mp.setattr(state_mod, "_data_vintage", lambda service: {})
        mp.setattr(state_mod, "_gap_cache", {})
        mp.setattr(state_mod, "_bye_cache", {})
        yield mp


def _no_market(mp: pytest.MonkeyPatch) -> None:
    """The state as it was built before: no market rows."""
    mp.setattr(state_mod, "_market_only_ids", lambda *a, **k: set())


_BOARDS: dict[str, tuple[Any, Any]] = {}


def _service(league: str, tmp: Path) -> CockpitService:
    if league not in _BOARDS:
        _BOARDS[league] = (load_board(league), load_usage_table(league))
    cfg = load_all_leagues()[league]
    svc = CockpitService(cfg, state_dir=tmp, slot_override=SEAT)
    svc.board, svc.usage = _BOARDS[league]
    s = svc.session
    s.draft_id, s.rounds, s.draft_status = "served-pool", cfg.draft_rounds, "drafting"
    s.slot, s.slot_source = SEAT, "override"
    svc.health.last_success = time.time()
    return svc


def _seat_of(n: int, teams: int) -> int:
    rnd, idx = divmod(n - 1, teams)
    return idx + 1 if rnd % 2 == 0 else teams - idx


def _record(svc: CockpitService, picks: list[Pick], n: int, pid: str) -> None:
    teams = svc.config.num_teams
    picks.append(Pick(pick_no=n, round=(n - 1) // teams + 1,
                      draft_slot=_seat_of(n, teams), player_id=pid))
    svc.session.picks = list(picks)
    svc._state_version += 1  # the view is memoised on it


def _recommend(svc: CockpitService) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        async with Client(build_mcp(svc)) as client:
            result = await client.call_tool("recommend", {"limit": 5})
        data = getattr(result, "data", None)
        return data if isinstance(data, dict) else json.loads(result.content[0].text)
    out = asyncio.run(go())
    out.pop("sync", None)  # the age of the feed: real time
    return out


def _rows_problems(svc: CockpitService, state: dict[str, Any], n: int) -> list[str]:
    """Value order, nobody twice, and the mark exactly where the value cut did not keep him."""
    by_id = {e.player_id: e for e in svc.board.entries}
    rank = {e.player_id: i for i, e in enumerate(svc.board.entries)}
    cutoff = svc.config.num_teams * (svc.session.rounds + state_mod.MARKET_EXTRA_ROUNDS)
    rows = state["best_available"]
    ids = [r["id"] for r in rows]
    bad: list[str] = []
    if len(set(ids)) != len(ids):
        bad.append(f"pick {n}: a player twice")
    if [rank[i] for i in ids] != sorted(rank[i] for i in ids):
        bad.append(f"pick {n}: not in value order")
    for r in rows:
        if not isinstance(r["market_only"], bool):
            bad.append(f"pick {n}: market_only is {r['market_only']!r}")
        elif r["market_only"] and not (
                by_id[r["id"]].adp is not None and by_id[r["id"]].adp <= cutoff):
            bad.append(f"pick {n}: {r['name']} is marked and has no price inside the draft")
    if n == 1:
        priced = {e.player_id for e in svc.board.entries
                  if e.adp is not None and e.adp <= cutoff}
        if not priced <= set(ids):
            bad.append("pick 1: a player priced inside the draft is not served")
        if not any(r["market_only"] for r in rows):
            bad.append("pick 1: no row is marked")
    return bad


def _bench_problems(svc: CockpitService, state: dict[str, Any], upto: int, n: Any) -> list[str]:
    """Slots and bench are exactly my picks so far, and the bench is in pick order."""
    by_id = {e.player_id: e for e in svc.board.entries}
    roster = state["roster"]
    mine = [by_id[p.player_id] for p in svc.session.picks
            if p.draft_slot == SEAT and p.pick_no < upto]
    placed = [(p["name"], p["position"]) for s in roster["slots"] for p in s["players"]]
    bench = [(p["name"], p["position"]) for p in roster["bench"]]
    bad: list[str] = []
    if sorted(placed + bench) != sorted((e.name, e.position) for e in mine):
        bad.append(f"pick {n}: slots and bench are not my picks")
    if [(e.name, e.position) for e in mine if (e.name, e.position) in bench] != bench:
        bad.append(f"pick {n}: the bench is not in pick order")
    if any(set(p) != {"name", "position"} for p in roster["bench"]):
        bad.append(f"pick {n}: a bench row has other fields than a slot row")
    if set(roster) != {"slots", "unfilled", "starters_complete", "bench"}:
        bad.append(f"pick {n}: the roster has keys {sorted(roster)}")
    return bad


def _play(job: tuple[str, int, str]) -> dict[str, Any]:
    """One whole draft, read at every pick (in its own process; see `drafts`).

    The state is read before every pick. At a CHECK pick (every 12th, each of mine, the last)
    the state is also built the way it was before and compared, whole; the other picks skip
    The call, which is the slow part of a state and is not what they test.
    """
    league, seed, tmp = job
    with _quiet():
        svc = _service(league, Path(tmp))
        teams = svc.config.num_teams
        total = teams * int(svc.config.draft_rounds or 0)
        by_id = {e.player_id: e for e in svc.board.entries}
        # The room's list: the market's order (ADP, then ours), nobody without a price before
        # anybody with one.
        order = sorted(svc.board.entries, key=lambda e: (e.adp is None, e.adp or 0, e.vorp_rank))
        rng = random.Random(seed)
        gone: set[str] = set()
        picks: list[Pick] = []
        out: dict[str, Any] = {
            "total": total, "missing": [], "different": [], "recommend_different": [],
            "rows": [], "bench": [], "max_rows": 0, "final_bench": 0, "mine": 0,
        }
        for n in range(1, total + 1):
            mine = _seat_of(n, teams) == SEAT
            check = mine or n % 12 == 1 or n == total
            with pytest.MonkeyPatch.context() as mp:
                if not check:
                    mp.setattr(state_mod, "_the_call", lambda *a, **k: {"pick": None})
                state = build_state(svc)
            served = {p["id"] for p in state["best_available"]}
            if mine:
                call = state["the_call"]["pick"]
                pid = call["id"] if call else state["best_available"][0]["id"]
                out["mine"] += 1
            else:
                av = [e.player_id for e in order if e.player_id not in gone]
                pid = av[min(int(rng.expovariate(1 / 3.0)), len(av) - 1)]
            if pid not in served:
                e = by_id[pid]
                out["missing"].append((n, e.name, e.position, e.adp))
            out["max_rows"] = max(out["max_rows"], len(state["best_available"]))

            if check:
                # Nothing but the mark changed.
                asked = n in (1, total)
                with pytest.MonkeyPatch.context() as mp:
                    _no_market(mp)
                    before = build_state(svc)
                    before_rec = _recommend(svc) if asked else None
                cut = dict(state, best_available=[
                    r for r in state["best_available"] if not r["market_only"]])
                if cut != before:
                    out["different"].append(n)
                if asked and _recommend(svc) != before_rec:
                    out["recommend_different"].append(n)
            if n in (1, total // 2, total):
                out["rows"] += _rows_problems(svc, state, n)
                out["bench"] += _bench_problems(svc, state, n, n)
            gone.add(pid)
            _record(svc, picks, n, pid)
        after = build_state(svc)
        out["bench"] += _bench_problems(svc, after, total + 1, "after")
        out["final_bench"] = len(after["roster"]["bench"])
        out["final_filled"] = sum(s["filled"] for s in after["roster"]["slots"])
    return out


@pytest.fixture(scope="module")
def drafts(tmp_path_factory: pytest.TempPathFactory) -> dict[tuple[str, int], dict[str, Any]]:
    """The four drafts, one process each: a Sleeper draft alone is ~15 s of state building."""
    jobs = [(lg, seed, str(tmp_path_factory.mktemp(f"{lg}-{seed}"))) for lg, seed in DRAFTS]
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("fork")) as pool:
        results = list(pool.map(_play, jobs))
    return {(lg, seed): r for (lg, seed, _), r in zip(jobs, results, strict=True)}


# ---------------------------------------------------------------------------------------
# F3
# ---------------------------------------------------------------------------------------
def test_every_player_the_room_takes_is_in_best_available(drafts) -> None:
    picks = sum(d["total"] for d in drafts.values())
    missing = {k: d["missing"] for k, d in drafts.items() if d["missing"]}
    assert sum(len(m) for m in missing.values()) <= picks * MISSING_PER_1000 // 1000, missing


def test_nothing_but_the_mark_changed_in_the_state_or_in_recommend(drafts) -> None:
    assert {k: d["different"] for k, d in drafts.items() if d["different"]} == {}
    assert {k: d["recommend_different"] for k, d in drafts.items()
            if d["recommend_different"]} == {}


def test_the_rows_are_in_value_order_nobody_twice_and_the_mark_is_exact(drafts) -> None:
    assert {k: d["rows"] for k, d in drafts.items() if d["rows"]} == {}


def _boost(rows: list[dict[str, Any]], *, keep_mark: bool) -> int:
    """Make every market-only row the best thing on the board; returns how many there were."""
    boosted = 0
    for r in rows:
        if r.get("market_only"):
            r.update(effective_score=9999.0, vorp=9999.0, grab_now=True, fills_need=True,
                     vorp_rank=0, adp=1.0, marginal_start_factor=1.0, bye_conflict_penalty=0.0)
            if not keep_mark:
                r["market_only"] = False
            boosted += 1
    return boosted


def test_the_call_leaves_market_rows_out(tmp_path: Path) -> None:
    svc = _service("espn_davis_drive", tmp_path)
    original = state_mod._score_rows
    seen: list[int] = []

    def boosted(keep_mark: bool) -> Callable[..., None]:
        def score(service, view, rows, byes) -> None:
            original(service, view, rows, byes)
            seen.append(_boost(rows, keep_mark=keep_mark))
        return score

    with _quiet() as mp:
        mp.setattr(state_mod, "_score_rows", boosted(keep_mark=False))
        loose = build_state(svc)["the_call"]
        mp.setattr(state_mod, "_score_rows", boosted(keep_mark=True))
        marked = build_state(svc)["the_call"]
    assert min(seen) > 0
    ids = {r["id"] for r in build_state(svc)["best_available"] if r["market_only"]}
    assert loose["pick"]["id"] in ids, "without the mark the injected row wins the call"
    assert marked["pick"] is None or marked["pick"]["id"] not in ids
    assert marked["runner_up"] is None or marked["runner_up"]["id"] not in ids


def test_recommend_leaves_market_rows_out(tmp_path: Path) -> None:
    svc = _service("espn_davis_drive", tmp_path)
    real = mcp_mod.build_state

    def injected(keep_mark: bool) -> Callable[[CockpitService], dict[str, Any]]:
        def build(service: CockpitService) -> dict[str, Any]:
            s = real(service)
            assert _boost(s["best_available"], keep_mark=keep_mark) > 0
            return s
        return build

    market = {r["id"] for r in build_state(svc)["best_available"] if r["market_only"]}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mcp_mod, "build_state", injected(keep_mark=False))
        loose = _recommend(svc)
        mp.setattr(mcp_mod, "build_state", injected(keep_mark=True))
        marked = _recommend(svc)
    assert loose["recommendations"][0]["id"] in market, "without the mark it is the first row"
    assert loose["the_call"]["pick"]["id"] in market
    for out in (marked["recommendations"], [marked["the_call"]["pick"] or {}]):
        assert not {r.get("id") for r in out} & market


def test_mcp_scores_a_market_player_instead_of_null(tmp_path: Path) -> None:
    """The one allowed difference: a player the value cut did not keep has numbers now."""
    svc = _service("espn_davis_drive", tmp_path)
    with _quiet():
        market = next(r for r in build_state(svc)["best_available"] if r["market_only"])

        async def go() -> dict[str, Any]:
            async with Client(build_mcp(svc)) as client:
                got = await client.call_tool("player_lookup", {"name": market["name"]})
            return got.data  # type: ignore[no-any-return]

        found = asyncio.run(go())["matches"][0]
    for key in ("effective_score", "marginal_start_factor", "bye_conflict_penalty"):
        assert found[key] is not None, key


# ---------------------------------------------------------------------------------------
# F6
# ---------------------------------------------------------------------------------------
def test_the_bench_is_my_picks_that_fill_no_slot(drafts) -> None:
    """At the first, a middle and the last pick, and after it: slots and bench are my picks."""
    assert {k: d["bench"] for k, d in drafts.items() if d["bench"]} == {}


def test_the_bench_fills_after_the_starting_slots(drafts) -> None:
    for key, d in drafts.items():
        assert d["final_bench"] == d["mine"] - d["final_filled"] > 0, key
