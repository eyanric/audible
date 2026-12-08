"""verify_structure compares what each same-name slot accepts, not only how many there are."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest

from audible.adapters.espn import EspnAdapter
from audible.adapters.sleeper import SleeperAdapter
from audible.config import LeagueConfig

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _espn(cfg: LeagueConfig):
    detail = json.loads((FIXTURES / "espn_draft_detail.json").read_text(encoding="utf-8"))
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, json=detail))
    with EspnAdapter(swid="{x}", espn_s2="s2", transport=transport) as adapter:
        return adapter.verify_structure(cfg)


def _sleeper(cfg: LeagueConfig):
    bench = ["BN"] * (cfg.draft_rounds - len(cfg.starting_slots))
    live = {
        "roster_positions": list(cfg.starting_slots) + bench,
        "settings": {"num_teams": cfg.num_teams},
    }
    adapter = SleeperAdapter()
    adapter.close()
    adapter._client = httpx.Client(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=live))
    )
    with adapter:
        return adapter.verify_structure(cfg)


def _with(cfg: LeagueConfig, slot: str, *positions: str) -> LeagueConfig:
    return cfg.model_copy(
        update={"slot_eligibility": {**cfg.slot_eligibility, slot: positions}}
    )


def test_espn_reports_a_wrong_same_name_slot(espn_config: LeagueConfig) -> None:
    assert _espn(_with(espn_config, "RB", "WR")) == [("slot_eligibility[RB]", "WR", "RB")]


def test_sleeper_reports_a_wrong_same_name_slot(sleeper_config: LeagueConfig) -> None:
    assert _sleeper(_with(sleeper_config, "RB", "WR")) == [("slot_eligibility[RB]", "WR", "RB")]


@pytest.mark.parametrize("slot", ["QB", "RB", "WR", "TE", "K", "DEF", "D/ST", "DL", "LB", "DB"])
def test_a_widened_same_name_slot_is_drift(sleeper_config: LeagueConfig, slot: str) -> None:
    own = "DEF" if slot == "D/ST" else slot
    other = "WR" if own != "WR" else "RB"
    rows = _sleeper(_with(sleeper_config, slot, own, other))
    assert (f"slot_eligibility[{slot}]", f"{own}/{other}", own) in rows


def test_multi_position_slots_are_listed_as_not_checked(
    sleeper_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert _sleeper(_with(sleeper_config, "FLEX", "RB")) == []
    assert (
        "not checked: platform meaning not encoded: FLEX, IDP_FLEX, SUPER_FLEX" in caplog.text
    )


def test_espn_lists_flex_as_not_checked(
    espn_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert _espn(espn_config) == []
    assert "not checked: platform meaning not encoded: FLEX" in caplog.text
