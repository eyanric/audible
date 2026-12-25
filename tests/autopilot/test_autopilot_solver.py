"""The pure lineup solver: the guard, the locks, ties, and exactness against brute force."""

from __future__ import annotations

import random
from datetime import timedelta
from fractions import Fraction

from autopilot_fakes import (
    ELIGIBLE,
    KICKOFF_MS,
    NOW,
    NOW_MS,
    SLOTS,
    WEEK,
    base_roster,
    kickoffs_for,
    make_league,
    minutes,
    player,
    replace,
    solve,
)

from audible.adapters.espn import RosterEntry
from audible.autopilot.lineup import (
    KNOWN_STATUSES,
    MIN_GAIN,
    UNSTARTABLE_STATUSES,
    solve_lineup,
)


def moved(result) -> dict[int, tuple[int, int]]:  # type: ignore[no-untyped-def]
    return {m.player_id: (m.from_slot, m.to_slot) for m in result.moves}


def test_out_starter_is_benched_for_healthy_bench() -> None:
    roster = replace(base_roster(), 201, injury_status="OUT", name="Star Back")
    result = solve(roster)
    # one swap: the OUT starter goes to the bench, the best healthy bench RB takes his slot
    assert moved(result) == {201: (2, 20), 203: (20, 2)}
    assert result.moves[0].to_slot == 20  # to-bench first, as the proven spike did
    assert result.has_guard
    assert result.moves[0].reason == "guard: Star Back OUT"
    assert result.moves[1].reason == "guard: Star Back OUT"


def test_no_move_into_locked_healthy_player() -> None:
    roster = replace(base_roster(), 201, injury_status="OUT")
    # the healthy bench RB's game has kicked off: he cannot move in
    result = solve(roster, kickoffs_for(roster, t203=minutes(-30)))
    assert result.targets[203] == 20
    assert 203 in result.locked
    # the next healthy bench RB takes the slot instead
    assert moved(result) == {201: (2, 20), 204: (20, 2)}
    # and an ESPN lineupLocked flag alone is enough
    flagged = replace(roster, 203, locked=True)
    assert solve(flagged).targets[203] == 20


def test_locked_starter_never_moves() -> None:
    roster = replace(base_roster(), 201, injury_status="OUT")
    result = solve(roster, kickoffs_for(roster, t201=minutes(-5)))  # his game started
    assert result.targets[201] == 2
    assert 201 not in moved(result)
    assert result.moves == ()
    # his slot is unavailable: the healthy bench RB is not moved in beside him
    assert result.targets[203] == 20
    # a kickoff inside the two-minute lead counts as locked too
    assert 201 in solve(roster, kickoffs_for(roster, t201=minutes(2))).locked
    assert 201 not in solve(roster, kickoffs_for(roster, t201=minutes(3))).locked


def test_dst_without_status_is_not_benched_for_status() -> None:
    roster = base_roster()
    dst = next(e for e in roster if e.player_id == 501)
    assert dst.injury_status is None and dst.projection == 7
    result = solve(roster)
    assert result.targets[501] == 16
    assert result.moves == ()
    assert 501 not in result.unstartable


def test_bye_and_zero_projection_are_benched() -> None:
    roster = replace(base_roster(), 302, proj=0.0)
    result = solve(roster, kickoffs_for(roster, t301=None))  # 301's team is on bye
    assert result.targets[301] == 20 and result.targets[302] == 20
    assert {k: v for k, v in result.unstartable.items() if k != 701} == {
        301: "bye", 302: "projected 0"
    }
    # the replacement chain all names the guarded players: FLEX WR to WR, bench WR to WR
    # and the best bench RB to FLEX
    assert moved(result) == {
        301: (4, 20), 302: (4, 20), 303: (23, 4), 304: (20, 4), 203: (20, 23)
    }
    assert all(m.reason.startswith("guard: ") for m in result.moves)
    assert all("P301 bye" in m.reason or "P302 projected 0" in m.reason for m in result.moves)
    assert next(m for m in result.moves if m.player_id == 301).reason == "guard: P301 bye"
    assert next(m for m in result.moves if m.player_id == 303).reason == (
        "guard: P301 bye, P302 projected 0"
    )


def test_ir_players_never_move() -> None:
    roster = base_roster()  # 701 is a WR in IR; make him look great and a WR starter OUT
    roster = replace(roster, 701, injury_status="ACTIVE", proj=99.0)
    roster = replace(roster, 301, injury_status="OUT")
    result = solve(roster)
    assert result.targets[701] == 21
    assert 701 not in moved(result)
    assert moved(result)[301] == (4, 20)
    # the 99-point IR WR does not fill the vacated WR slot: the FLEX WR does, and the best
    # bench RB takes the FLEX
    assert moved(result) == {301: (4, 20), 303: (23, 4), 203: (20, 23)}


def test_missing_projection_and_unknown_status() -> None:
    roster = replace(base_roster(), 202, proj=None)
    roster = replace(roster, 304, injury_status="MYSTERY")
    result = solve(roster)
    assert result.unstartable[202] == "no projection"
    assert result.unknown_statuses == (("P304", "MYSTERY"),)
    assert result.targets[202] == 20  # unstartable: benched
    # an unknown status is treated as startable
    assert 304 not in result.unstartable


def test_unstartable_stays_when_nobody_else_can_fill_the_slot() -> None:
    roster = [e for e in base_roster() if e.player_id != 601]  # no kicker besides...
    roster += [player(602, "K", 17, status="OUT", proj=8.0)]
    result = solve(roster)
    assert result.targets[602] == 17  # never empty a slot
    assert result.moves == ()
    assert result.stuck == ("P602 OUT",)


def test_empty_slot_is_filled_even_by_an_unstartable_player() -> None:
    roster = [e for e in base_roster() if e.player_id != 601]
    roster += [player(602, "K", 20, status="OUT", proj=8.0)]
    result = solve(roster)
    # the optimum never leaves the kicker slot empty ...
    assert result.optimum[602] == 17
    assert result.objective[:2] == (9, 8)  # nine slots filled, eight by startable players
    # ... but putting an Out kicker in gains nothing, so no write is made for it
    assert result.moves == () and result.dropped


def _hole_roster(te_hole: bool) -> list[RosterEntry]:
    """An OUT WR starts; the only healthy bench player who can start projects 0.3.

    With ``te_hole`` the TE slot is empty and TE One sits in FLEX (the optimum fills the hole,
    leaving the OUT starter where he is); the control keeps TE One in TE and a healthy RB in
    FLEX, so the optimum benches the OUT starter for the 0.3 WR."""
    roster = [
        player(101, "QB", 0, proj=20), player(201, "RB", 2, proj=14),
        player(202, "RB", 2, proj=12),
        player(301, "WR", 4, status="OUT", proj=15, name="Out Wr"),
        player(302, "WR", 4, proj=11), player(401, "TE", 23 if te_hole else 6, proj=9),
        player(501, "DST", 16, status=None, proj=7), player(601, "K", 17, proj=8),
        player(304, "WR", 20, proj=0.3, name="Deep Wr"),
        player(204, "RB", 20, status="OUT", proj=5),
    ]
    if not te_hole:
        roster.append(player(203, "RB", 23, proj=9))
    return roster


def test_control_without_empty_slot_benches_the_out_starter() -> None:
    result = solve(_hole_roster(te_hole=False))
    assert result.has_guard and not result.dropped
    assert moved(result) == {301: (4, 20), 304: (20, 4)}
    assert {m.reason for m in result.moves} == {"guard: Out Wr OUT"}


def test_small_change_that_fills_an_empty_slot_with_a_healthy_player_is_made() -> None:
    # The TE slot is empty: the optimum moves TE One FLEX -> TE and the 0.3 WR bench -> FLEX
    # (eight healthy starters against seven). That is not a projection-only change under
    # MIN_GAIN, though its gain (0.3) is under it.
    roster = _hole_roster(te_hole=True)
    result = solve(roster)
    assert result.gain == 0.3 < MIN_GAIN
    assert result.objective[:2] == (9, 8)
    assert not result.dropped
    assert moved(result) == {401: (23, 6), 304: (20, 23)}
    assert result.targets == result.optimum
    # it benches nobody, so it is no guard move: it waits for the time window like a
    # projection change, and says an empty slot is filled instead of a projection gain
    assert not result.has_guard and result.guarded == ()
    assert [m.reason for m in result.moves] == ["fills an empty slot"] * 2
    # the OUT starter is still in WR: the notice for him stays
    assert result.stuck == ("Out Wr OUT",)


def test_an_empty_slot_filled_by_an_unstartable_player_is_still_dropped() -> None:
    # more filled slots but no more healthy starters: nothing to write for
    roster = [e for e in base_roster() if e.player_id != 601]
    roster += [player(602, "K", 20, status="OUT", proj=8.0)]
    result = solve(roster)
    assert result.dropped and result.moves == ()


def test_small_projection_gain_is_still_dropped_when_no_slot_is_filled() -> None:
    roster = replace(replace(base_roster(), 202, proj=9.0), 203, proj=9.3)
    result = solve(roster)
    assert result.gain == 0.3 and result.dropped and result.moves == ()


def test_bigger_change_that_fills_an_empty_slot_keeps_its_projection_reason() -> None:
    # the new reason is only for what the minimum gain used to drop
    roster = _hole_roster(te_hole=True)
    roster = replace(roster, 304, proj=2.0)
    result = solve(roster)
    assert not result.dropped and not result.has_guard
    assert {m.reason for m in result.moves} == {"projection: +2.0 pts"}


def test_ties_keep_current_lineup() -> None:
    # RB two and the best bench RB project the same (and neither can beat the FLEX WR)
    tied = replace(base_roster(), 202, proj=9.0)
    result = solve(tied)
    assert result.moves == ()
    assert result.targets == {e.player_id: e.slot for e in tied}
    # all-equal projections everywhere: still no churn, every movable player is "kept"
    flat = [replace_all(e) for e in base_roster()]
    assert solve(flat).moves == ()
    assert solve(flat).objective[3] == len([e for e in flat if e.slot != 21])


def replace_all(e: RosterEntry) -> RosterEntry:
    return replace([e], e.player_id, projection=10.0 if e.slot != 21 else e.projection)[0]


def test_small_projection_gain_is_dropped() -> None:
    assert MIN_GAIN == 0.5
    rb2 = replace(base_roster(), 202, proj=9.0)
    small = replace(rb2, 203, proj=9.4)  # +0.4 over RB two
    result = solve(small)
    assert result.moves == ()
    assert result.dropped
    assert result.targets[203] == 20 and result.targets[202] == 2
    big = replace(rb2, 203, proj=9.6)  # +0.6
    result = solve(big)
    assert moved(result) == {202: (2, 20), 203: (20, 2)}
    assert not result.dropped and not result.has_guard
    assert result.moves[0].reason == "projection: +0.6 pts"


def test_guard_solution_keeps_projection_moves_too() -> None:
    # OUT starter forces a guard move; a +0.1 projection tweak rides along in the same solution
    roster = replace(base_roster(), 201, injury_status="OUT")
    roster = replace(roster, 304, proj=10.1)  # beats FLEX WR 303 (10.0) by 0.1
    result = solve(roster)
    assert result.has_guard
    assert 304 in moved(result) and 303 in moved(result)
    assert all(m.reason.startswith("guard:") for m in result.moves)


def test_questionable_starters_are_listed_with_kickoff() -> None:
    roster = replace(base_roster(), 301, injury_status="QUESTIONABLE")
    roster = replace(roster, 302, injury_status="QUESTIONABLE", locked=True)
    result = solve(roster, kickoffs_for(roster, t301=minutes(150)))
    assert [(q.player_id, q.kickoff_ms) for q in result.questionable] == [(301, minutes(150))]
    assert result.moves == ()


def test_known_status_vocabulary() -> None:
    assert {"OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"} == UNSTARTABLE_STATUSES
    assert UNSTARTABLE_STATUSES | {
        "ACTIVE", "QUESTIONABLE", "DAY_TO_DAY", "NORMAL"
    } == KNOWN_STATUSES


# --- exactness: an independent brute force over every legal assignment ---------------------

STATUSES = [
    None, "ACTIVE", "ACTIVE", "ACTIVE", "ACTIVE", "QUESTIONABLE", "OUT", "DOUBTFUL",
    "INJURY_RESERVE", "SUSPENSION", "DAY_TO_DAY", "NORMAL", "MYSTERY",
]
START = (0, 2, 4, 6, 16, 17, 23)


def _random_roster(rng: random.Random) -> tuple[list[RosterEntry], dict[int, int | None]]:
    kinds = ["QB"] * 2 + ["RB"] * 4 + ["WR"] * 4 + ["TE", "DST", "K"]
    capacity = dict(SLOTS)
    roster: list[RosterEntry] = []
    kickoffs: dict[int, int | None] = {}
    for i, kind in enumerate(kinds):
        pid = 100 + i
        slot = 20
        for s in rng.sample(ELIGIBLE[kind], len(ELIGIBLE[kind])):
            if s != 20 and capacity.get(s, 0) > 0 and rng.random() < 0.8:
                capacity[s] -= 1
                slot = s
                break
        roll = rng.random()
        proj = None if roll < 0.05 else 0.0 if roll < 0.12 else round(rng.uniform(0, 25), 1)
        status = None if kind == "DST" else rng.choice(STATUSES)
        roster.append(
            player(pid, kind, slot, status=status, proj=proj, locked=rng.random() < 0.12)
        )
        roll = rng.random()
        kickoffs[pid] = (
            None if roll < 0.07
            else NOW_MS - 3_600_000 if roll < 0.14
            else NOW_MS + 90_000 if roll < 0.20
            else KICKOFF_MS + 60_000 * rng.randrange(0, 600)
        )
    return roster, kickoffs


def _brute(
    roster: list[RosterEntry], kickoffs: dict[int, int | None]
) -> tuple[tuple[int, int, int, int], dict[int, int]]:
    """Maximise (filled, startable filled, hundredths, kept) over EVERY legal assignment.

    Written from the rules, not from the solver: its own locked/unstartable tests, its own
    capacity bookkeeping, plain recursion over players.
    """
    def locked(e: RosterEntry) -> bool:
        k = kickoffs[e.pro_team_id]
        return e.locked or (k is not None and k <= NOW_MS + 120_000)

    def startable(e: RosterEntry) -> bool:
        if e.injury_status in ("OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"):
            return False
        return kickoffs[e.pro_team_id] is not None and e.projection is not None and e.projection > 0

    movable = [e for e in roster if not locked(e) and e.slot != 21]
    free = dict(SLOTS)
    for e in roster:
        if e not in movable and e.slot in free:
            free[e.slot] -= 1
    free = {s: max(0, n) for s, n in free.items()}
    best: list[tuple[tuple[int, int, int, int], dict[int, int]]] = []
    picked: dict[int, int] = {}

    def go(i: int, filled: int, good: int, total: int, kept: int) -> None:
        if i == len(movable):
            score = (filled, good, total, kept)
            if not best or score > best[0][0]:
                best[:] = [(score, dict(picked))]
            return
        e = movable[i]
        ok = startable(e)
        hundredths = round(Fraction(str(e.projection)) * 100) if ok else 0
        for s in [x for x in e.eligible_slots if free.get(x, 0) > 0] + [20]:
            picked[e.player_id] = s
            if s == 20:
                go(i + 1, filled, good, total, kept + (e.slot == 20))
                continue
            free[s] -= 1
            go(i + 1, filled + 1, good + ok, total + hundredths, kept + (e.slot == s))
            free[s] += 1
        picked.pop(e.player_id, None)

    go(0, 0, 0, 0, 0)
    return best[0]


def test_solver_matches_brute_force() -> None:
    rng = random.Random(20387)
    moved_total = 0
    for case in range(300):
        roster, kickoffs = _random_roster(rng)
        result = solve_lineup(roster, SLOTS, WEEK, NOW_MS, kickoffs)
        best_score, _ = _brute(roster, kickoffs)
        assert result.objective == best_score, f"case {case}"

        # every assignment the solver returns is legal
        locked = {
            e.player_id
            for e in roster
            if e.locked
            or (kickoffs[e.pro_team_id] is not None and kickoffs[e.pro_team_id] <= NOW_MS + 120_000)  # type: ignore[operator]
        }
        used = dict.fromkeys(SLOTS, 0)
        for e in roster:
            target = result.optimum[e.player_id]
            if e.player_id in locked or e.slot == 21:
                assert target == e.slot, f"case {case}: a locked/IR player moved"
            else:
                assert target == 20 or target in e.eligible_slots, f"case {case}: ineligible"
            if target in used:
                used[target] += 1
        for slot, count in used.items():
            assert count <= SLOTS[slot], f"case {case}: slot {slot} over capacity"
        moved_total += sum(1 for e in roster if result.optimum[e.player_id] != e.slot)
    assert moved_total > 100  # the cases are not all trivially "no change"


def test_fill_an_empty_slot_waits_for_the_window_and_then_goes(make_net, run) -> None:  # type: ignore[no-untyped-def]
    # the review's run: TE slot empty (TE One in FLEX), WR One OUT, a 0.3 WR the only healthy bench
    league = make_league()
    league.edit(301, status="OUT").edit(401, slot=23).edit(303, slot=20, proj=0.3)
    for pid in (203, 204, 304, 402):
        league.edit(pid, status="OUT")
    net = make_net(league)
    net.all_kickoffs(minutes(150))  # 2.5 hours away: outside the 90-minute window
    assert run(net, "espn_davis_drive", apply=True) == 0
    assert net.posts == []
    # eighty minutes before the kickoff the same change goes, as a projection change does
    assert run(net, "espn_davis_drive", apply=True, now=NOW + timedelta(minutes=70)) == 0
    assert len(net.posts) == 1
    assert league.slots()[401] == 6 and league.slots()[303] == 23
    assert any("fills an empty slot" in text for text in net.relay)
