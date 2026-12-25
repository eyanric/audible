"""Typed names, positions, hand marks and the pick feed, as Claude drives them on draft night.

Review 2026-12-25 (docs/reviews/draft-advice-2026-12-25.md), findings 1, 2, 3, 4, 6, 10, 12.
Each test is named for the rule it states; a test marked `holds today` passed on the code
before the fix and guards a behaviour the fix must not move.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from audible.config import LeagueConfig
from audible.draft.board import DraftBoard, DraftEntry
from audible.draft.live import Pick, my_slot_on_clock
from audible.draft.service import CockpitService
from audible.server.mcp import build_mcp
from audible.server.state import build_state
from test_mcp import _call, _entry

# id -> (name, position, team). Everything not listed is the generic `Player NNN` row.
NAMED: dict[int, tuple[str, str, str]] = {
    1: ("Justin Jefferson", "WR", "MIN"),
    2: ("Lamar Jackson", "QB", "BAL"),
    3: ("Josh Allen", "QB", "BUF"),
    5: ("Nico Collins", "WR", "HOU"),
    21: ("Josh Allenson", "TE", "XX"),  # a PARTIAL of "Josh Allen", ahead of him on the board
    22: ("Kenneth Walker", "RB", "SEA"),
    23: ("Marvin Harrison", "WR", "ARI"),
    24: ("A.J. Brown", "WR", "PHI"),
    25: ("Amon-Ra St. Brown", "WR", "DET"),
    26: ("CeeDee Lamb", "WR", "DAL"),
    27: ("Ja'Marr Chase", "WR", "CIN"),
    28: ("Josh Allen", "LB", "JAX"),  # the scrub namesake of the QB drafted at pick 3
    29: ("Lamar Jackson", "DB", "XX"),  # likewise for pick 2
    30: ("José Núñez", "TE", "XX"),
    31: ("Chris Jones", "DL", "KC"),
    32: ("Chris Jones", "DB", "XX"),
    33: ("Denzel Ward", "DB", "CLE"),  # `den` inside a name, ahead of the DEN defence
    34: ("Nolan Smith", "LB", "PHI"),  # `no` inside a name, ahead of the NO defence
    35: ("LAR", "DEF", "LAR"),
    36: ("DEN", "DEF", "DEN"),
    37: ("NO", "DEF", "NO"),
    38: ("Josh Hines-Allen", "DL", "JAX"),
}
for _k in range(100, 107):
    NAMED[_k] = ("Sam Smith", "WR", "XX")  # seven players one name, to cut the list at five

DRAFTED = 20  # picks 1..20 are in: well past the page's 12-row feed


def _named(i: int) -> DraftEntry:
    base = _entry(i)
    if i not in NAMED:
        return base
    name, pos, team = NAMED[i]
    return dataclasses.replace(
        base, name=name, position=pos, eligible_positions=frozenset({pos}), team=team
    )


def _service(tmp_path: Path, config: LeagueConfig) -> CockpitService:
    svc = CockpitService(config, state_dir=tmp_path, slot_override=4)
    svc.board = DraftBoard(config.key, [_named(i) for i in range(1, 201)])
    svc.session.draft_id = "d1"
    svc.session.draft_status = "drafting"
    svc.session.slot = 4
    svc.session.slot_source = "override"
    teams, rounds = config.num_teams, svc.session.rounds
    svc.session.picks = [
        Pick(pick_no=n, round=(n - 1) // teams + 1,
             draft_slot=my_slot_on_clock(n, teams, rounds) or 1, player_id=f"p{n:03d}")
        for n in range(1, DRAFTED + 1)
    ]
    svc.health.last_success = time.time()
    return svc


@pytest.fixture
def service(tmp_path: Path, sleeper_config: LeagueConfig) -> CockpitService:
    return _service(tmp_path, sleeper_config)


@pytest.fixture
def espn_service(tmp_path: Path, espn_config: LeagueConfig) -> CockpitService:
    return _service(tmp_path, espn_config)


def _names(body: dict[str, Any]) -> list[str]:
    return [m["name"] for m in body["matches"]]


# -- names: player_lookup (findings 3, 2, 6) -------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(("typed", "board_name"), [
    ("Kenneth Walker III", "Kenneth Walker"),
    ("Marvin Harrison Jr.", "Marvin Harrison"),
    ("marvin harrison jr", "Marvin Harrison"),
    ("AJ Brown", "A.J. Brown"),
    ("JaMarr Chase", "Ja'Marr Chase"),
    ("Amon Ra St Brown", "Amon-Ra St. Brown"),
    ("Cee Dee Lamb", "CeeDee Lamb"),
    ("Josh  Allen", "Josh Allen"),
    ("Jose Nunez", "José Núñez"),
    ("Josh Hines Allen", "Josh Hines-Allen"),
])
async def test_lookup_finds_a_name_typed_the_usual_way(
    service: CockpitService, typed: str, board_name: str
) -> None:
    body = await _call(service, "player_lookup", name=typed)
    assert body["found"] is True, body.get("message")
    assert _names(body)[0] == board_name


@pytest.mark.anyio
@pytest.mark.parametrize(("typed", "board_name"), [
    ("A.J. Brown", "A.J. Brown"), ("José Núñez", "José Núñez"),
])
async def test_lookup_finds_a_name_typed_exactly_as_the_board_spells_it_holds_today(
    service: CockpitService, typed: str, board_name: str
) -> None:
    """holds today."""
    body = await _call(service, "player_lookup", name=typed)
    assert _names(body)[0] == board_name


@pytest.mark.anyio
async def test_lookup_exact_full_name_comes_before_a_partial(service: CockpitService) -> None:
    """`Josh Allenson` is ahead of `Josh Allen` on the board; the exact name still leads."""
    body = await _call(service, "player_lookup", name="Josh Allen")
    assert _names(body)[:2] == ["Josh Allen", "Josh Allenson"]


@pytest.mark.anyio
async def test_lookup_partial_match_still_allowed_holds_today(service: CockpitService) -> None:
    body = await _call(service, "player_lookup", name="Hines")
    assert _names(body) == ["Josh Hines-Allen"]


@pytest.mark.anyio
@pytest.mark.parametrize("typed", [
    "Rams", "Rams defense", "Rams D/ST", "Los Angeles Rams", "lar defense", "LAR DST",
])
async def test_lookup_finds_a_defence_by_city_nickname_or_code(
    service: CockpitService, typed: str
) -> None:
    body = await _call(service, "player_lookup", name=typed)
    assert body["found"] is True, body.get("message")
    assert (body["matches"][0]["name"], body["matches"][0]["position"]) == ("LAR", "DEF")


@pytest.mark.anyio
@pytest.mark.parametrize(("typed", "code"), [("Denver", "DEN"), ("Broncos defense", "DEN"),
                                              ("DEN", "DEN"), ("no", "NO"), ("Saints", "NO"),
                                              ("New Orleans D/ST", "NO")])
async def test_a_team_code_is_the_whole_typed_word(
    service: CockpitService, typed: str, code: str
) -> None:
    """`NO` and `DEN` are also parts of `Nolan` and `Denzel`; the defence still leads."""
    body = await _call(service, "player_lookup", name=typed)
    assert body["matches"][0]["position"] == "DEF"
    assert body["matches"][0]["name"] == code


@pytest.mark.anyio
@pytest.mark.parametrize(("typed", "expected"), [("Nolan", "Nolan Smith"),
                                                  ("Denzel", "Denzel Ward")])
async def test_a_code_inside_a_name_does_not_find_the_defence_holds_today(
    service: CockpitService, typed: str, expected: str
) -> None:
    """holds today: part of a word is never a team code."""
    body = await _call(service, "player_lookup", name=typed)
    assert _names(body) == [expected]


@pytest.mark.anyio
@pytest.mark.parametrize("typed", ["", "   ", "..", "-"])
async def test_lookup_refuses_an_empty_name(service: CockpitService, typed: str) -> None:
    body = await _call(service, "player_lookup", name=typed)
    assert body["found"] is False
    assert "matches" not in body
    assert "player name" in body["message"]  # a refusal, not a search result
    assert "No available player" not in body["message"]


@pytest.mark.anyio
async def test_lookup_not_found_says_the_spelling_matched_nobody(
    service: CockpitService,
) -> None:
    body = await _call(service, "player_lookup", name="Zzyzx Qwerty")
    assert body["found"] is False
    assert "matched nobody on the board or among the picks" in body["message"]
    assert "may be drafted" not in body["message"]


@pytest.mark.anyio
async def test_lookup_reports_a_player_drafted_before_the_last_twelve_picks(
    service: CockpitService,
) -> None:
    """Pick 5 of 20 is outside the page's 12-row feed; he was still drafted at pick 5."""
    body = await _call(service, "player_lookup", name="Nico Collins")
    assert body["found"] is False
    drafted = body["already_drafted"]
    assert [(d["name"], d["pick_no"]) for d in drafted] == [("Nico Collins", 5)]
    assert drafted[0]["by_slot"] == service.session.picks[4].draft_slot
    assert "already been drafted" in body["message"]


@pytest.mark.anyio
async def test_lookup_names_the_drafted_star_beside_the_available_namesake(
    service: CockpitService,
) -> None:
    body = await _call(service, "player_lookup", name="Lamar Jackson")
    assert body["found"] is True
    assert [(m["name"], m["position"]) for m in body["matches"]] == [("Lamar Jackson", "DB")]
    assert [(d["name"], d["position"], d["pick_no"]) for d in body["already_drafted"]] == [
        ("Lamar Jackson", "QB", 2)
    ]


@pytest.mark.anyio
async def test_lookup_cut_at_five_says_how_many_fit(service: CockpitService) -> None:
    body = await _call(service, "player_lookup", name="Sam Smith")
    assert len(body["matches"]) == 5
    assert body["total_matches"] == 7


@pytest.mark.anyio
async def test_lookup_of_an_off_board_pick_is_found_among_the_picks(
    service: CockpitService,
) -> None:
    await _call(service, "mark_taken", player_id="Rookie Rodriguez", off_board=True)
    body = await _call(service, "player_lookup", name="Rookie Rodriguez")
    assert [d["pick_no"] for d in body["already_drafted"]] == [DRAFTED + 1]


# -- names: compare (finding 10) -------------------------------------------------------------


@pytest.mark.anyio
async def test_compare_finds_names_typed_the_usual_way(service: CockpitService) -> None:
    body = await _call(service, "compare", names=["AJ Brown", "Cee Dee Lamb", "Rams"])
    assert [p["name"] for p in body["players"]] == ["A.J. Brown", "CeeDee Lamb", "LAR"]
    assert body["not_available"] == []


@pytest.mark.anyio
async def test_compare_says_which_of_several_was_chosen(service: CockpitService) -> None:
    body = await _call(service, "compare", names=["Chris Jones", "Player 030"])
    chosen = [p["position"] for p in body["players"] if p["name"] == "Chris Jones"]
    assert chosen == ["DL"]
    [entry] = body["chosen_among"]
    assert entry["asked"] == "Chris Jones"
    assert entry["chosen"]["id"] == "p031"
    assert entry["others"] == [
        {"id": "p032", "name": "Chris Jones", "position": "DB", "team": "XX"}
    ]


@pytest.mark.anyio
async def test_compare_does_not_report_a_choice_when_one_player_fits_holds_today(
    service: CockpitService,
) -> None:
    body = await _call(service, "compare", names=["Kenneth Walker", "Player 030"])
    assert body.get("chosen_among", []) == []


@pytest.mark.anyio
async def test_compare_returns_a_repeated_player_once(service: CockpitService) -> None:
    body = await _call(service, "compare", names=["Kenneth Walker", "kenneth walker iii"])
    assert [p["id"] for p in body["players"]] == ["p022"]
    assert body["notes"], "the repeat must be said, not dropped silently"


@pytest.mark.anyio
async def test_compare_refuses_an_empty_name(service: CockpitService) -> None:
    body = await _call(service, "compare", names=["", "Kenneth Walker"])
    assert body["players"] == []
    assert body["message"]


@pytest.mark.anyio
async def test_compare_lists_a_drafted_player_as_drafted(service: CockpitService) -> None:
    body = await _call(service, "compare", names=["Nico Collins", "Kenneth Walker"])
    assert [p["name"] for p in body["players"]] == ["Kenneth Walker"]
    assert [(d["name"], d["pick_no"]) for d in body["drafted"]] == [("Nico Collins", 5)]


@pytest.mark.anyio
async def test_compare_says_a_chosen_namesake_has_a_drafted_twin(
    service: CockpitService,
) -> None:
    body = await _call(service, "compare", names=["Lamar Jackson", "Kenneth Walker"])
    [entry] = body["chosen_among"]
    assert entry["chosen"]["position"] == "DB"
    assert [(d["position"], d["pick_no"]) for d in entry["also_drafted"]] == [("QB", 2)]


# -- positions (finding 4) -------------------------------------------------------------------


async def _positions(svc: CockpitService, position: str) -> dict[str, Any]:
    body = await _call(svc, "best_available", position=position, limit=25)
    return body


@pytest.mark.anyio
@pytest.mark.parametrize("spelling", ["D/ST", "d/st", "DST", "Defense", " defense "])
async def test_defence_spellings_all_mean_def(service: CockpitService, spelling: str) -> None:
    body = await _positions(service, spelling)
    assert sorted(p["name"] for p in body["players"]) == ["DEN", "LAR", "NO"]
    assert body["available_matching"] == 3


@pytest.mark.anyio
@pytest.mark.parametrize("spelling", ["PK", "pk"])
async def test_pk_means_kicker(service: CockpitService, spelling: str) -> None:
    body = await _positions(service, spelling)
    assert body["players"]
    assert {p["position"] for p in body["players"]} == {"K"}


@pytest.mark.anyio
@pytest.mark.parametrize("spelling", ["DEF", "def", "K", "k"])
async def test_the_board_spellings_still_work_holds_today(
    service: CockpitService, spelling: str
) -> None:
    """holds today."""
    body = await _positions(service, spelling)
    assert body["players"]
    assert {p["position"] for p in body["players"]} <= {"DEF", "K"}


@pytest.mark.anyio
@pytest.mark.parametrize(("slot", "takes"), [
    ("IDP_FLEX", {"DL", "LB", "DB"}), ("idp_flex", {"DL", "LB", "DB"}),
    ("SUPER_FLEX", {"QB", "RB", "WR", "TE"}), ("SUPERFLEX", {"QB", "RB", "WR", "TE"}),
    ("flex", {"RB", "WR", "TE"}),
])
async def test_a_flex_slot_returns_the_positions_it_takes(
    service: CockpitService, slot: str, takes: set[str]
) -> None:
    body = await _positions(service, slot)
    assert body["players"], body.get("note")
    assert {p["position"] for p in body["players"]} == takes


@pytest.mark.anyio
@pytest.mark.parametrize("spelling", ["DE", "CB", "XYZ"])
async def test_an_unknown_position_is_refused_with_the_valid_ones(
    service: CockpitService, spelling: str
) -> None:
    body = await _positions(service, spelling)
    assert body["players"] == [] and body["returned"] == 0 and body["available_matching"] == 0
    note = body["note"]
    assert note and spelling in note
    for valid in ("QB", "DL", "LB", "DB", "DEF", "K", "IDP_FLEX", "SUPER_FLEX"):
        assert valid in note


@pytest.mark.anyio
async def test_the_valid_positions_are_this_leagues_own(espn_service: CockpitService) -> None:
    """No IDP in this league: DL is refused, and the note does not offer it."""
    body = await _positions(espn_service, "DL")
    assert body["players"] == []
    assert "FLEX" in body["note"] and "DEF" in body["note"]
    assert "LB" not in body["note"] and "IDP" not in body["note"]
    flex = await _positions(espn_service, "FLEX")
    assert {p["position"] for p in flex["players"]} == {"RB", "WR", "TE"}


@pytest.mark.anyio
async def test_a_position_the_league_starts_with_nobody_left_has_no_note_holds_today(
    service: CockpitService,
) -> None:
    """holds today: an honest empty list is not a refusal."""
    for pid in ("p035", "p036", "p037"):
        await _call(service, "mark_taken", player_id=pid)
    body = await _positions(service, "DEF")
    assert body["players"] == [] and body["note"] is None


@pytest.mark.anyio
async def test_the_position_parameter_says_what_it_takes(service: CockpitService) -> None:
    async with Client(build_mcp(service)) as client:
        tools = {t.name: t for t in await client.list_tools()}
    desc = tools["best_available"].inputSchema["properties"]["position"]["description"]
    for word in ("DEF", "D/ST", "K", "DL", "IDP_FLEX", "SUPER_FLEX"):
        assert word in desc


# -- hand marks (finding 1) ------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("text", ["zzz", "P050", "", "  "])
async def test_mark_taken_refuses_an_id_that_is_not_on_the_board(
    service: CockpitService, text: str
) -> None:
    before = (await _call(service, "draft_status"))["current_pick"]
    body = await _call(service, "mark_taken", player_id=text)
    assert body["changed"] is False
    assert "not on the board" in body["note"]
    assert service.session.manual_picks == []
    assert (await _call(service, "draft_status"))["current_pick"] == before


@pytest.mark.anyio
async def test_mark_taken_with_a_name_gives_the_id(service: CockpitService) -> None:
    body = await _call(service, "mark_taken", player_id="Kenneth Walker")
    assert body["changed"] is False
    assert "not on the board" in body["note"]
    assert "p022" in body["note"]
    assert service.session.manual_picks == []


@pytest.mark.anyio
async def test_mark_taken_off_board_records_the_pick_and_moves_the_clock(
    service: CockpitService,
) -> None:
    before = (await _call(service, "draft_status"))["current_pick"]
    body = await _call(service, "mark_taken", player_id="Rookie Rodriguez", off_board=True)
    assert body["changed"] is True
    assert [p.player_id for p in service.session.manual_picks] == ["Rookie Rodriguez"]
    assert (await _call(service, "draft_status"))["current_pick"] == before + 1


@pytest.mark.anyio
async def test_mark_taken_off_board_with_nothing_typed_is_refused(
    service: CockpitService,
) -> None:
    body = await _call(service, "mark_taken", player_id="  ", off_board=True)
    assert body["changed"] is False
    assert service.session.manual_picks == []


@pytest.mark.anyio
async def test_mark_taken_description_says_when_to_use_off_board(
    service: CockpitService,
) -> None:
    async with Client(build_mcp(service)) as client:
        tools = {t.name: t for t in await client.list_tools()}
    tool = tools["mark_taken"]
    assert "off_board" in tool.inputSchema["properties"]
    assert "off_board" in (tool.description or "")
    assert "not on the board" in (tool.description or "")


@pytest.mark.anyio
async def test_mark_taken_with_no_board_built_accepts_as_before_holds_today(
    tmp_path: Path, sleeper_config: LeagueConfig
) -> None:
    """holds today: with no board there is nothing to check an id against."""
    cold = CockpitService(sleeper_config, state_dir=tmp_path)
    body = await _call(cold, "mark_taken", player_id="anything")
    assert body["changed"] is True


@pytest.mark.anyio
async def test_mark_taken_says_which_kind_of_no_change_it_was(service: CockpitService) -> None:
    synced = await _call(service, "mark_taken", player_id="p001")
    assert synced["changed"] is False
    assert "pick 1" in synced["note"] and "sync" in synced["note"]

    assert (await _call(service, "mark_taken", player_id="p050"))["changed"] is True
    by_hand = await _call(service, "mark_taken", player_id="p050")
    assert by_hand["changed"] is False
    assert "by hand" in by_hand["note"]
    assert "sync" not in by_hand["note"]


@pytest.mark.anyio
async def test_mark_taken_says_the_draft_is_full(service: CockpitService) -> None:
    service.session.rounds = 2  # 10 teams x 2 rounds = the 20 picks already in
    body = await _call(service, "mark_taken", player_id="p050")
    assert body["changed"] is False
    assert "draft is full" in body["note"]
    assert service.session.manual_picks == []


@pytest.mark.anyio
async def test_undo_taken_of_an_id_never_marked_says_so(service: CockpitService) -> None:
    await _call(service, "mark_taken", player_id="p050")
    body = await _call(service, "undo_taken", player_id="p060")
    assert body["undone"] is None
    assert "p060" in body["note"] and "not marked" in body["note"]
    assert body["note"] != "nothing to undo"
    assert [p.player_id for p in service.session.manual_picks] == ["p050"]


@pytest.mark.anyio
async def test_undo_taken_with_nothing_marked_and_no_id_keeps_its_note_holds_today(
    service: CockpitService,
) -> None:
    """holds today."""
    body = await _call(service, "undo_taken")
    assert body["note"] == "nothing to undo"


# -- the pick feed (finding 12) --------------------------------------------------------------


@pytest.mark.anyio
async def test_recent_picks_returns_as_many_as_asked_for(service: CockpitService) -> None:
    body = await _call(service, "recent_picks", limit=30)
    assert [p["pick_no"] for p in body["picks"]] == list(range(DRAFTED, 0, -1))
    fifteen = await _call(service, "recent_picks", limit=15)
    assert [p["pick_no"] for p in fifteen["picks"]] == list(range(DRAFTED, DRAFTED - 15, -1))


@pytest.mark.anyio
async def test_recent_picks_rows_keep_their_shape_and_include_hand_picks_holds_today(
    service: CockpitService,
) -> None:
    """holds today: the row shape and the hand pick's place in it."""
    await _call(service, "mark_taken", player_id="p050")
    body = await _call(service, "recent_picks", limit=30)
    first = body["picks"][0]
    assert first == {"pick_no": DRAFTED + 1, "name": "Player 050", "position": "K",
                     "team": "XX", "slot": first["slot"], "mine": first["slot"] == 4}
    page = build_state(service)["recent_picks"]
    assert body["picks"][: len(page)] == page


def test_the_page_feed_stays_twelve_rows(service: CockpitService) -> None:
    """holds today: the page's own rows are not changed."""
    assert len(build_state(service)["recent_picks"]) == 12
