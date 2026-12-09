"""When everyone with value is priced to last, The Call names `recommend`'s pick.

Modelled on Davis Drive seat 8 pick 120, where it named a quarterback worth nothing while
`recommend` named a kicker worth 10.
"""

from __future__ import annotations

from typing import Any

from audible.draft.urgency import the_call

NEXT_PICK = 121


def _row(
    pid: str, name: str, position: str, rank: int, adp: float | None, effective: float,
    vorp: float | None = None,
) -> dict[str, Any]:
    return {"id": pid, "name": name, "position": position, "vorp_rank": rank, "adp": adp,
            "effective_score": effective, "vorp": effective if vorp is None else vorp,
            "grab_now": False, "fills_need": False}


PURDY = _row("purdy", "Brock Purdy", "QB", 140, 121.1, 0.0)
AUBREY = _row("aubrey", "Brandon Aubrey", "K", 90, 136.2, 10.0)
OTHER_K = _row("k2", "Other Kicker", "K", 100, 150.0, 4.0)


def _call(*rows: dict[str, Any]) -> dict[str, Any]:
    return the_call(list(rows), next_pick=NEXT_PICK, needs={}, available_entries=[])


def test_the_call_takes_recommends_pick_when_everyone_with_value_will_last() -> None:
    out = _call(PURDY, AUBREY, OTHER_K)

    assert out["pick"]["name"] == "Brandon Aubrey"
    assert out["fallback_took_recommend"] is True
    assert "took recommend's pick" in out["why_now"]
    assert "priced to last" in out["why_now"]
    assert "cushion" not in out["why_now"]
    assert [s["name"] for s in out["skipped_as_likely_to_last"]] == ["Other Kicker"]
    assert out["runner_up"]["name"] == "Brock Purdy"
    assert "Brock Purdy" in out["what_it_costs"]


def test_the_old_fallback_stands_when_recommends_first_row_is_worth_nothing() -> None:
    # Positive `vorp` discounted to nothing: the kicker rule keeps this quarterback first.
    discounted = _row("purdy", "Brock Purdy", "QB", 80, 121.1, 0.0, vorp=20.0)

    out = _call(discounted, AUBREY, OTHER_K)

    assert out["pick"]["name"] == "Brock Purdy"
    assert out["fallback_took_recommend"] is False
    assert "nobody pickable" in out["why_now"]


def test_the_rule_does_not_take_an_unpriced_first_row() -> None:
    # A player with no ADP is never filtered as likely to last, so the OLD fallback still
    # reaches him. What must not happen is the new rule claiming him.
    unpriced = _row("aubrey", "Brandon Aubrey", "K", 90, None, 10.0)

    out = _call(PURDY, unpriced, OTHER_K)

    assert out["fallback_took_recommend"] is False
    assert "took recommend's pick" not in out["why_now"]
    assert "nobody pickable" in out["why_now"]


def test_a_turn_with_an_eligible_valued_player_is_unchanged() -> None:
    soon = _row("rb", "Soon Gone", "RB", 95, 122.0, 3.0)

    out = _call(PURDY, AUBREY, soon)

    assert out["pick"]["name"] == "Soon Gone"
    assert out["fallback_took_recommend"] is False
    assert "picks of cushion" in out["why_now"]
    assert [s["name"] for s in out["skipped_as_likely_to_last"]] == ["Brandon Aubrey"]
