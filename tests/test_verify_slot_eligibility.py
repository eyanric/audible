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


def test_sleeper_flex_outside_its_meaning_is_drift_and_idp_flex_stays_unchecked(
    sleeper_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        rows = _sleeper(_with(sleeper_config, "FLEX", "RB"))
    assert rows == [("slot_eligibility[FLEX]", "RB", "RB/TE/WR")]
    assert "not checked: platform meaning not encoded: IDP_FLEX" in caplog.text
    assert "FLEX, IDP_FLEX" not in caplog.text
    assert "SUPER_FLEX" not in caplog.text


def test_espn_flex_is_checked_and_nothing_is_left_unchecked(
    espn_config: LeagueConfig, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert _espn(espn_config) == []
    assert "not checked" not in caplog.text


def test_espn_flex_outside_its_meaning_is_drift(espn_config: LeagueConfig) -> None:
    assert _espn(_with(espn_config, "FLEX", "RB")) == [
        ("slot_eligibility[FLEX]", "RB", "RB/TE/WR")
    ]


@pytest.mark.parametrize(
    ("fixture", "slot", "meaning"),
    [
        ("espn_config", "FLEX", {"RB", "WR", "TE"}),
        ("sleeper_config", "FLEX", {"RB", "WR", "TE"}),
        ("sleeper_config", "SUPER_FLEX", {"QB", "RB", "WR", "TE"}),
    ],
)
def test_flex_slot_matching_its_meaning_is_not_drift(
    request: pytest.FixtureRequest, fixture: str, slot: str, meaning: set[str]
) -> None:
    cfg: LeagueConfig = request.getfixturevalue(fixture)
    assert _with(cfg, slot, *sorted(meaning)).eligibility_drift()[0] == []


@pytest.mark.parametrize(
    ("fixture", "slot", "meaning"),
    [
        ("espn_config", "FLEX", {"RB", "WR", "TE"}),
        ("sleeper_config", "FLEX", {"RB", "WR", "TE"}),
        ("sleeper_config", "SUPER_FLEX", {"QB", "RB", "WR", "TE"}),
    ],
)
def test_flex_slot_missing_or_gaining_a_position_is_drift(
    request: pytest.FixtureRequest, fixture: str, slot: str, meaning: set[str]
) -> None:
    cfg: LeagueConfig = request.getfixturevalue(fixture)
    expected = "/".join(sorted(meaning))
    removed = sorted(meaning)[1:]
    assert _with(cfg, slot, *removed).eligibility_drift()[0] == [
        (f"slot_eligibility[{slot}]", "/".join(removed), expected)
    ]
    added = [*sorted(meaning), "K"]
    assert _with(cfg, slot, *added).eligibility_drift()[0] == [
        (f"slot_eligibility[{slot}]", "/".join(added), expected)
    ]


def test_a_slot_sourced_for_one_platform_stays_unchecked_on_the_other(
    espn_config: LeagueConfig,
) -> None:
    cfg = espn_config.model_copy(
        update={"slot_eligibility": {**espn_config.slot_eligibility, "SUPER_FLEX": ("RB",)}}
    )
    assert cfg.eligibility_drift() == ([], ["SUPER_FLEX"])


def test_sleeper_idp_flex_is_not_checked(sleeper_config: LeagueConfig) -> None:
    rows, unchecked = _with(sleeper_config, "IDP_FLEX", "DL").eligibility_drift()
    assert rows == []
    assert unchecked == ["IDP_FLEX"]
