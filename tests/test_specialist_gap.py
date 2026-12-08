"""SPECIALIST_GAP prints on every verify-scoring run, so it must say what was measured."""

from __future__ import annotations

from audible.adapters.espn import SPECIALIST_GAP


def test_gap_text_does_not_claim_a_current_15_point_loss() -> None:
    assert "~15" not in SPECIALIST_GAP


def test_gap_text_quotes_the_measurement() -> None:
    for figure in ("0.000000", "90 players", "-16.3", "-37.8", "+5.3"):
        assert figure in SPECIALIST_GAP
