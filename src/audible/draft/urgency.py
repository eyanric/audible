"""Opportunity cost at the serving boundary -- DISPLAYED and never ranked.

THE QUESTION THIS ANSWERS. The board answers "who is best?". On the clock the only
question that matters is "who is best *among those who will not survive to my next
turn?*". Those are different lists, and taking the wrong one converts a pick into
nothing: you could have had the scarce player AND the one who was going to last.

Measured on the completed DDAFFL draft, seat 8. At pick 57, with 14 opponents before
his next turn at 72, the board offered David Montgomery (VORP #40, ADP 46.9),
D'Andre Swift (#43, 48.7) and Josh Jacobs (#46, 27.1). Swift went at 58 -- the very
next pick -- and Montgomery at 63. Both were gone long before 72. That is what a pick
costs when availability is invisible.

WHY NOT `survival()`. `live.survival()` SHORT-CIRCUITS on `opponent_picks_until_horizon`:
its first statement is `if not opponent_picks: return 1.0`. It does not divide by that
number -- the divisor is `slope = 1.0 + 0.3 * opponent_picks`, which is never zero -- so
there is no exception to catch and nothing that looks broken from the outside. Seat 8
of 8 in a snake drafts in back-to-back PAIRS -- 8/9, 24/25, 40/41, 56/57 -- so at the
first pick of every pair `opponent_picks = 0` and survival returns 1.0 for everyone. It
goes quiet at exactly the moment two picks are on the clock. This module does not fix it
and does not call it: it shows the subtraction instead, so a wrong number is a visibly
wrong number rather than a confident one.

WHAT THIS IS NOT. Nothing here enters the BOARD's sort. This module is imported by the
state builder and the MCP surface, never by `board.py`, `value/` or `scoring/` -- the board
is built, ranked and frozen before any of this is looked up. Same contract, and the same
mutation gate, as `draft/usage.py`.

It does order its own output, and saying "nothing here enters the sort" flatly is how that
got missed. The distinction is which sort: `vorp_rank` arrives already decided and leaves
untouched, and The Call selects from that frozen list. What it selects BY is
`draft/ordering.py`'s `recommendation_order` -- the same order `recommend` serves, over the
same candidate pool.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .ordering import recommendation_order

# A candidate whose ADP is this far past my next pick is one the market says I can wait
# for. Threshold, not a model: it is the number the pre-registration fixed, and it is
# shown next to the arithmetic that produced it so it can be argued with.
SURVIVAL_SAFE = 10

# Positions where ADP does not predict points, from #36's leave-one-year-out fit against
# the `1/sqrt(n-1)` noise floor in `docs/pre-registration-repaired-instrument.md`:
#
#     RB  rho 0.547 vs floor 0.130   usable
#     WR      0.464        0.122     usable
#     TE      0.253        0.229     MARGINAL -- clears by 0.024, weak in 4 folds of 5
#     QB      0.187        0.204     below
#     DEF     0.103        0.289     below
#     K      -0.017        0.277     below
#
# A survival figure for one of these is arithmetic on a number that does not carry
# signal. It is still shown -- hiding it would hide the picks it was built for -- but it
# is marked everywhere it appears. An unmarked confident number at QB is the failure the
# reach annotation reproduced twice.
NOISE_FLOOR_POSITIONS = frozenset({"QB", "TE", "K", "DEF"})

# #36's cliff rule, unchanged: a gap counts only if it is large in absolute terms AND
# against the position's own normal step, or every position reports its own noise as
# structure.
_CLIFF_DEPTH = 40
_CLIFF_FACTOR = 3.0
_CLIFF_FLOOR = 8.0


def survives_by(adp: float | None, next_pick: int | None) -> float | None:
    """``adp - next_pick``. Positive means the market expects him to last that many picks
    past my next turn. None when either side is unknown -- never 0, which would read as
    "exactly on the bubble" rather than "not measured"."""
    if adp is None or next_pick is None:
        return None
    return round(adp - next_pick, 1)


def confidence(position: str | None) -> str:
    """``"low"`` where ADP is at or below its noise floor for this position."""
    return "low" if (position or "").upper() in NOISE_FLOOR_POSITIONS else "usable"


@dataclass(frozen=True, slots=True)
class Cliff:
    """A drop in VORP big enough to be structure rather than the position's normal step."""

    position: str
    after_rank: int      # positional rank of the last man ABOVE the drop
    gap: float           # VORP points lost by waiting past him


def position_cliffs(entries: Sequence[Any], position: str) -> list[Cliff]:
    """Cliffs among the AVAILABLE players at *position*, best-first by VORP.

    Entries must already be the available pool in board order. Returns at most five, which
    is #36's cap -- past that they are deep-bench noise (its QB run reported cliffs at
    overall #350 and #2977).
    """
    rows = [e for e in entries if getattr(e, "position", None) == position][:_CLIFF_DEPTH]
    if len(rows) < 6:
        return []
    drops = [rows[i].vorp - rows[i + 1].vorp for i in range(len(rows) - 1)]
    typical = statistics.median(drops)
    bar = max(_CLIFF_FACTOR * typical, _CLIFF_FLOOR)
    return [
        Cliff(position=position, after_rank=i + 1, gap=round(d, 1))
        for i, d in enumerate(drops)
        if d >= bar
    ][:5]


def next_cliff_after(
    entries: Sequence[Any], position: str, positional_rank: int
) -> Cliff | None:
    """The first cliff at or after *positional_rank*, or None."""
    return next(
        (c for c in position_cliffs(entries, position) if c.after_rank >= positional_rank),
        None,
    )


def at_a_cliff(entries: Sequence[Any], player_id: str, position: str) -> Cliff | None:
    """The cliff this player is the last man above, if he is one."""
    rows = [e for e in entries if getattr(e, "position", None) == position][:_CLIFF_DEPTH]
    rank = next((i + 1 for i, e in enumerate(rows) if e.player_id == player_id), None)
    if rank is None:
        return None
    return next((c for c in position_cliffs(entries, position) if c.after_rank == rank), None)


def detect_run(recent: Iterable[Mapping[str, Any]], window: int = 8) -> dict[str, Any]:
    """Positional distribution of the last *window* picks, and the run if there is one.

    THE RESPONSE TO A RUN IS USUALLY NOT TO JOIN IT. Nine picks spent on quarterbacks are
    nine not spent on backs and receivers, so the non-QB board gets CHEAPER while the run
    is on. Joining late is how you take the fourth-best remaining player at that position
    at a reach. The exception is a real tier cliff, which is why `cliff_gap` rides along:
    per #36 quarterback has exactly ONE cliff, at Allen, and then 21 flat ranks, so a QB
    run after Allen is almost never worth joining -- while tight end is a four-cliff
    staircase inside the top five at 13-16 points each.
    """
    picks = list(recent)[:window]
    # Said in the payload because `recent_picks.runs` counts by a different rule and window
    # (state.RUN_WINDOW): two rules is fine, two unlabelled rules is how a model reports a
    # WR run from one tool and none from the other.
    rule = (f"a run is at least 3 picks and at least half of the last {window} picks "
            f"at one position")
    counts: dict[str, int] = {}
    for p in picks:
        pos = str(p.get("position") or "?").upper()
        counts[pos] = counts.get(pos, 0) + 1
    if not picks:
        return {"window": 0, "counts": {}, "run_position": None, "run_count": 0,
                "advice": None, "rule": rule}
    # "?" is what `_recent_picks` writes for a pick whose player is not on the board -- an
    # ESPN id the bridge could not translate, most often. It is an absence of information,
    # not a position, and counting it as one produced "7 of the last 8 picks were ?" with
    # reach advice attached. Shown in the counts, never eligible to be the run.
    named = {k: v for k, v in counts.items() if k != "?"}
    if not named:
        return {"window": len(picks), "counts": counts, "run_position": None,
                "run_count": 0, "advice": None, "rule": rule}
    pos, n = max(named.items(), key=lambda kv: (kv[1], kv[0]))
    # Half the window at one position is a run worth naming. Below that it is a draft.
    is_run = n * 2 >= len(picks) and n >= 3
    return {
        "window": len(picks),
        "counts": counts,
        "run_position": pos if is_run else None,
        "run_count": n if is_run else 0,
        "advice": (
            f"{n} of the last {len(picks)} picks were {pos}. A run makes every OTHER "
            f"position cheaper, so joining it late is usually how you reach. Join only "
            f"for a named tier cliff."
        ) if is_run else None,
        "rule": rule,
    }


@dataclass(frozen=True, slots=True)
class RosterNeed:
    """A starting slot: how many the league demands, how many are filled, and WHO can fill it.

    `eligible` is the league's own `slot_eligibility` for this slot. It is not decoration:
    without it every flex reads as universal, and a slot only a linebacker can fill hands
    the same credit to a kicker.
    """

    position: str
    required: int
    held: int
    eligible: frozenset[str] | None = None

    @property
    def short(self) -> int:
        return max(0, self.required - self.held)

    @property
    def fills(self) -> frozenset[str]:
        """Positions that can start in this slot. A slot with no declared eligibility is
        dedicated to the position it is named for -- which is what `QB`, `K` and `DEF` are."""
        return self.eligible if self.eligible is not None else frozenset({self.position})


def roster_needs(
    slots: Iterable[Mapping[str, Any]],
    eligibility: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, RosterNeed]:
    """Read the served roster block into per-position need. Visible, so it can be argued
    with: Eric must be able to see why The Call prefers a back and disagree.

    `eligibility` is `LeagueConfig.slot_eligibility`, and passing it is what makes this
    league-aware rather than league-shaped. BoyFun's `IDP_FLEX` takes DL/LB/DB and its
    `SUPER_FLEX` takes QB/RB/WR/TE; Danger Zone has neither. None of that can be inferred
    from the slot name.
    """
    elig = {str(k).upper(): frozenset(str(v).upper() for v in vals)
            for k, vals in (eligibility or {}).items()}
    out: dict[str, RosterNeed] = {}
    for s in slots:
        pos = str(s.get("slot") or "").upper()
        if not pos:
            continue
        out[pos] = RosterNeed(position=pos, required=int(s.get("total") or 0),
                              held=int(s.get("filled") or 0), eligible=elig.get(pos))
    return out


def _need_score(position: str, needs: Mapping[str, RosterNeed]) -> int:
    """How badly this position is wanted: 2 for a slot only he can fill, 1 for a shared one.

    IT ASKS THE LEAGUE WHO CAN FILL A SLOT rather than guessing from its name. The first
    version walked a hardcoded ("FLEX", "SUPER_FLEX", "IDP_FLEX") list and returned 1 if
    ANY of them was short, for ANY position -- so with only `IDP_FLEX` open on BoyFun a
    tight end scored the same as a linebacker, The Call named the tight end because value
    breaks the tie, and its own reason string said "TE still fills a flex" while the roster
    panel beside it read `IDP_FLEX: 0/1 short 1`. A required starting slot would never have
    been recommended for.
    """
    pos = position.upper()
    best = 0
    for need in needs.values():
        if need.short <= 0 or pos not in need.fills:
            continue
        # A slot only this position can fill is a harder constraint than a shared one:
        # someone else can take the flex, nobody else can take the kicker slot.
        best = max(best, 2 if len(need.fills) == 1 else 1)
    return best


TOP_N = 12

LAST_PICK = "THIS IS MY LAST PICK -- there is no later pick of mine to measure to"


NO_PICK_LEFT = "I have no pick left in this draft, so there is nothing to recommend."


def is_last_pick(clock: Mapping[str, Any]) -> bool:
    """Exactly one pick of mine is still to be made, and it is the last.

    `survival_horizon` is None for that, for an unresolved seat AND for every state after my
    last pick, and these must never be reported as each other. `my_picks_remaining` counts
    the pick being made: None when the seat is unknown, 0 once my last pick is behind me
    (the room may still be drafting, or the clock may be complete). Only 1 is the last pick.
    """
    return clock.get("survival_horizon") is None and clock.get("my_picks_remaining") == 1


def no_pick_left(clock: Mapping[str, Any]) -> bool:
    """I hold no pick to make: my last is made (`my_picks_remaining` 0) or the clock is over.

    The two are different states and both land here -- the room can keep drafting after my
    last pick, and a draft can end with the seat never resolved.
    """
    return bool(clock.get("complete")) or clock.get("my_picks_remaining") == 0


def candidate_pool(
    rows: Sequence[dict[str, Any]], slack_picks: int | None
) -> list[dict[str, Any]]:
    """The rows `recommend` and The Call both choose from.

    An unfilled starting slot is a CONSTRAINT only once every remaining pick is committed to
    one. One function, so the two surfaces cannot read that rule differently.
    """
    if slack_picks is not None and slack_picks <= 0:
        need = [p for p in rows if p["fills_need"]]
        if need:
            return need
    return list(rows)


def _arithmetic(
    adp: float | None, next_pick: int | None, gap: float | None, last_pick: bool
) -> str:
    """The subtraction, or the specific reason there isn't one.

    THE TWO REASONS ARE NOT THE SAME REASON. This used to say "no ADP for this player"
    whenever the figure was missing -- including when the player had a perfectly good ADP
    and it was the SEAT that was unknown. On BoyFun that is the state right up to kickoff:
    Sleeper's `slot_to_roster_id` is an identity map that lies until the draft opens, so
    `my_next_pick` is None and every row read "no ADP" about players whose ADP was on the
    screen beside it. A wrong explanation for a missing number is worse than none, because
    it sends you looking in the wrong place at the one moment you cannot afford to.
    """
    if gap is not None:
        return f"ADP {adp} - next pick {next_pick} = {gap:+}"
    if last_pick:
        return LAST_PICK
    if next_pick is None:
        return ("MY SEAT IS NOT RESOLVED YET, so there is no next pick to subtract from. "
                "Sleeper does not publish a truthful draft order until the draft opens. "
                "This row is ordered by value only.")
    return "no ADP for this player -- availability unknown, not high"


def _why_not(best: Mapping[str, Any], runner: Mapping[str, Any] | None) -> str | None:
    """One line on the candidate that came second, in the terms it lost on.

    NAMES THE DECIDING TERM. "board #21 against #20" is not a reason when the better board
    rank is the one that LOST -- which is the normal case now that a surplus player is
    demoted below someone ranked beneath him. Reading that without the scalar beside it is
    how you talk yourself back into the pick the tool just argued against.
    """
    if runner is None:
        return None
    line = (f"board #{runner['player'].get('vorp_rank')} against "
            f"#{best['player'].get('vorp_rank')}")
    if best["grab_now"] and not runner["grab_now"]:
        line += ", and is not expected to be gone before my next turn"
    elif runner["effective"] < best["effective"]:
        line += (f", and scores {runner['effective']:.0f} against "
                 f"{best['effective']:.0f} once the weeks he would actually start, and his "
                 f"bye, are priced in")
    elif runner["effective"] > best["effective"]:
        # Only the specialist rule puts a higher score second -- see `recommendation_order`.
        line += ", and a K or D/ST does not move up on another player's bench discount"
    return line


def the_call(
    candidates: Sequence[Mapping[str, Any]],
    *,
    next_pick: int | None,
    needs: Mapping[str, RosterNeed],
    available_entries: Sequence[Any],
    last_pick: bool = False,
    no_pick_left: bool = False,
) -> dict[str, Any]:
    """One named pick -- `recommend`'s order, minus who can wait -- and the runner-up.

    It NEVER invents a candidate and NEVER reorders the board: `vorp_rank` arrives and leaves
    exactly as the value engine set it. *candidates* are `recommend`'s own pool (see
    `candidate_pool`), and they are walked in `recommendation_order`, so value leads and
    roster need only matters when the pool has been narrowed to need-fillers.

    THE FILTER IS THE FEATURE. A candidate the market says will still be there well after
    my next turn is not a pick, he is a later pick -- unless waiting costs a tier cliff.

    *next_pick* is the pick AFTER the one being made (`survival_horizon`). Measured to the
    pick being made, "will he last until now" is the question, and the answer is always yes.
    With *last_pick* there is no later pick, so nobody can wait and nothing is filtered.

    A player worth nothing over replacement, or one the market never drafts, is not named
    while anyone with value and a price is pickable: a tier cliff would otherwise exempt a
    kicker nobody takes from the will-last filter. Rows without `effective_score` were never
    scored, which is not the same as scoring zero, so this does not apply to them.

    When everyone with value and a price will last, waiting is no reason to name a player
    worth nothing, so `recommend`'s first row is named if it has both. Only the first: taking
    a later valued row would be a ranking neither surface has.

    With *no_pick_left* (see :func:`no_pick_left`) there is no pick to name: the answer says
    so, before anything else, and never reads as an unresolved seat or as a last pick.
    """
    if no_pick_left:
        return {"pick": None, "runner_up": None, "considered": 0,
                "fallback_took_recommend": False, "why_none": NO_PICK_LEFT}
    if not candidates:
        return {"pick": None, "runner_up": None, "considered": 0,
                "fallback_took_recommend": False,
                "why_none": "no candidates on the board"}

    ordered = recommendation_order(
        [{**p, "grab_now": bool(p.get("grab_now"))} for p in candidates]
    )
    has_scores = any(p.get("effective_score") is not None for p in ordered)

    def worth_naming(p: Mapping[str, Any]) -> bool:
        return not has_scores or (
            float(p.get("effective_score") or 0.0) > 0 and p.get("adp") is not None
        )

    def entry(p: Mapping[str, Any], gap: float | None, cliff: Cliff | None) -> dict[str, Any]:
        pos = str(p.get("position") or "").upper()
        return {
            "player": p, "position": pos, "survives_by": gap, "cliff": cliff,
            "need": _need_score(pos, needs),
            "confidence": confidence(pos),
            "grab_now": p["grab_now"],
            "effective": float(p.get("effective_score") or 0.0),
        }

    def walk(
        rows: Sequence[Mapping[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
        """The first TOP_N rows that survive the filter. The cap counts only those: spending
        it on rows that are then thrown away leaves nothing to choose between."""
        scored: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        considered = 0
        for p in rows:
            if len(scored) >= TOP_N:
                break
            considered += 1
            pos = str(p.get("position") or "").upper()
            gap = survives_by(p.get("adp"), next_pick)
            will_last = gap is not None and gap >= SURVIVAL_SAFE
            # `at_a_cliff` rescans the available pool, so it is asked only where its answer
            # can change anything.
            cliff = at_a_cliff(available_entries, str(p.get("id")), pos) if will_last else None
            if will_last and cliff is None:
                skipped.append({"name": p.get("name"), "survives_by": gap})
                continue
            scored.append(entry(p, gap, cliff))
        return scored, skipped, considered

    eligible, skipped, considered = walk([p for p in ordered if worth_naming(p)])
    nothing_worth_naming = not eligible
    if nothing_worth_naming:
        eligible, skipped, considered = walk(ordered)
    first = ordered[0]
    took_recommend = (
        nothing_worth_naming
        and float(first.get("effective_score") or 0.0) > 0
        and first.get("adp") is not None
    )
    if not eligible and not took_recommend:
        return {
            "pick": None, "runner_up": None, "considered": considered,
            "fallback_took_recommend": False,
            "why_none": (f"every one of the {considered} candidates looked at is priced to "
                         f"last past pick {next_pick} and none is at a tier cliff -- take "
                         f"the best available at a position you actually need"),
        }

    if took_recommend:
        # Priced and not eligible, so the walk over `ordered` skipped this row, and first.
        best = entry(first, survives_by(first.get("adp"), next_pick), None)
        skipped = skipped[1:]
        # What this displaced is the old fallback's pick, whatever its position.
        runner = other_pos = eligible[0] if eligible else None
    else:
        best = eligible[0]
        other_pos = next((s for s in eligible[1:] if s["position"] != best["position"]), None)
        runner = eligible[1] if len(eligible) > 1 else None

    def render(s: Mapping[str, Any] | None) -> dict[str, Any] | None:
        if s is None:
            return None
        p = s["player"]
        cliff: Cliff | None = s["cliff"]
        return {
            "id": p.get("id"), "name": p.get("name"), "position": s["position"],
            "board_rank": p.get("vorp_rank"),
            "platform_rank": p.get("platform_rank"),
            "adp": p.get("adp"),
            "survives_by": s["survives_by"],
            "survival_arithmetic": _arithmetic(
                p.get("adp"), next_pick, s["survives_by"], last_pick
            ),
            "survival_confidence": s["confidence"],
            "at_tier_cliff": None if cliff is None else
                f"{cliff.position}{cliff.after_rank}, {cliff.gap} pts below him",
            "fills_need": s["need"] > 0,
            # The ordering, published rather than implied. A recommendation whose reason
            # cannot be checked against the number that produced it is a recommendation you
            # have to take on trust at the one moment there is no time to.
            "effective_score": s["effective"],
            "marginal_start_factor": p.get("marginal_start_factor"),
            "bye_conflict_penalty": p.get("bye_conflict_penalty"),
            "bye_week": p.get("bye_week"),
        }

    why = []
    if best["need"] == 2:
        why.append(f"fills an empty {best['position']} starting slot")
    elif best["need"] == 1:
        why.append(f"{best['position']} still fills a flex")
    if best["cliff"] is not None:
        why.append(f"last man above a {best['cliff'].gap}-point {best['position']} cliff")
    if took_recommend:
        pass  # A cushion is why a player can wait; it is not a reason to take him now.
    elif best["survives_by"] is not None and best["survives_by"] < 0:
        why.append(f"the market takes him {abs(best['survives_by'])} picks BEFORE my next turn")
    elif best["survives_by"] is not None:
        why.append(f"only {best['survives_by']} picks of cushion past my next turn")
    if best["confidence"] == "low":
        why.append(f"ADP does not predict points at {best['position']} -- "
                   f"this figure is low confidence")
    factor = best["player"].get("marginal_start_factor")
    if isinstance(factor, int | float) and factor < 1.0:
        why.append(f"and even HE is discounted to {factor:.2f} of his value -- I already "
                   f"hold more {best['position']} than I can start")
    penalty = best["player"].get("bye_conflict_penalty")
    if isinstance(penalty, int | float) and penalty > 0:
        why.append(f"costs {penalty:.0f} points of bye collision against this roster")

    cost = None
    if other_pos is not None:
        cost = (f"passing {other_pos['player'].get('name')} "
                f"({other_pos['position']}, board #{other_pos['player'].get('vorp_rank')})")

    if took_recommend:
        why.insert(0, "everyone with value over replacement and a market price is priced to "
                      "last, so The Call took recommend's pick")
    elif nothing_worth_naming:
        why.insert(0, "nobody pickable has both value over replacement and a market price, "
                      "so this is simply the first in recommend's order")
    # Said once, at the top, rather than left to be inferred from a row of nulls.
    if last_pick:
        why.insert(0, f"{LAST_PICK}, so nobody is filtered as likely to last")
    elif next_pick is None:
        why.insert(0, "SEAT UNRESOLVED -- no availability arithmetic yet, "
                      "this is value only")

    return {
        "pick": render(best),
        "runner_up": render(runner),
        "seat_resolved": next_pick is not None or last_pick,
        "why_now": "; ".join(why) or "best available among those who will not last",
        "what_it_costs": cost,
        "why_not_the_runner_up": _why_not(best, runner),
        "considered": considered,
        "fallback_took_recommend": took_recommend,
        # Capped: the walk can pass a long tail of players the market says will keep, and
        # a hundred names is not a reason, it is a wall of text on a sixty-second clock.
        "skipped_as_likely_to_last": skipped[:TOP_N],
        "roster_need": [
            {"slot": n.position, "required": n.required, "held": n.held, "short": n.short}
            for n in sorted(needs.values(), key=lambda n: n.position)
        ],
    }
