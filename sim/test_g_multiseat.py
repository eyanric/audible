"""G-multiseat: several chooser seats in one draft.

The board and the fit are built by hand, in this file, so the gate needs no pinned data and
every RNG path in `simulate_draft` runs: the season multiplier, per-draft board noise, the
scheduled K/DEF targets, second specialists, the off-board plan and `_weighted` inside the
pick loop.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date

import pytest

from sim.room import (
    BoardRow,
    Fit,
    SeasonBoard,
    SimPick,
    draft_digest,
    simulate_draft,
    slot_on_clock,
)

SEASON = 2024
_BUCKETS = ("r1-4", "r5-8", "r9-12", "r13-16")
_POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")


def build_board() -> SeasonBoard:
    """130 skill players, then 10 defences and 14 kickers: 154 rows, ranked in that order."""
    layout = (
        ["RB", "WR", "WR", "RB", "TE", "QB", "WR", "RB", "WR", "RB"] * 10
        + ["QB", "TE", "WR", "RB", "TE"] * 4
        + ["WR"] * 10
    )
    layout += ["DEF"] * 10 + ["K"] * 14
    rows = tuple(
        BoardRow(
            rank=i, adp=float(i) + 0.5, name=f"P{i:03d} {pos}", position=pos,
            team=f"T{i % 32:02d}", stdev=2.0 + i / 40.0, times_drafted=100,
        )
        for i, pos in enumerate(layout, start=1)
    )
    return SeasonBoard(
        season=SEASON, rows=rows, provenance=("ffc_adp",),
        asof=date(SEASON, 8, 30), roots=("hand-built",),
    )


def build_fit() -> Fit:
    sigma = {
        pos: {b: 4.0 + 3.0 * k + (0.5 * j) for k, b in enumerate(_BUCKETS)}
        for j, pos in enumerate(_POSITIONS)
    }
    zeros_f = {pos: 0.0 for pos in _POSITIONS}
    return Fit(
        mu={"QB": 8.0, "RB": -2.0, "WR": 1.0, "TE": 5.0, "K": 0.0, "DEF": 0.0},
        sigma=sigma,
        cell_n={pos: {b: 20 for b in _BUCKETS} for pos in _POSITIONS},
        pooled=(),
        scheduled=frozenset({"K", "DEF"}),
        pick_mu={"K": 107.0, "DEF": 98.0},
        pick_sd={"K": 9.0, "DEF": 11.0},
        clock_ratio=zeros_f, clock_sd_pick=zeros_f, clock_sd_resid=zeros_f,
        clock_n={pos: 40 for pos in _POSITIONS},
        clock_unclassified=(),
        clock_resolvable={pos: True for pos in _POSITIONS},
        supply_ratio=zeros_f,
        supply_avail={pos: 10 for pos in _POSITIONS},
        supply_drafted={pos: 10 for pos in _POSITIONS},
        supply_by_season={pos: (1.0,) for pos in _POSITIONS},
        rank_corr=zeros_f, rank_slope=zeros_f,
        caps={"QB": 3, "RB": 7, "WR": 7, "TE": 3, "K": 2, "DEF": 2},
        cap_hist={pos: {1: 1} for pos in _POSITIONS},
        joined=600, total=640,
        offboard={"K": 7, "DEF": 4, "RB": 3, "WR": 2, "QB": 2},
        position_n={pos: 100 for pos in _POSITIONS},
        round_sigma={b: 6.0 + 2.0 * k for k, b in enumerate(_BUCKETS)},
        round_n={b: 100 for b in _BUCKETS},
        seasons=(SEASON,),
        second_specialist_p={"K": 0.1, "DEF": 0.15},
        offboard_per_draft=(1, 2, 4, 4, 7),
        offboard_bucket_p={"r13-16": 0.9, "r9-12": 0.1},
        offboard_position_p={"K": 0.35, "DEF": 0.2, "RB": 0.2, "WR": 0.1, "QB": 0.15},
        offboard_cells=(
            ("r13-16", "K"), ("r13-16", "K"), ("r13-16", "DEF"), ("r13-16", "RB"),
            ("r13-16", "WR"), ("r13-16", "QB"), ("r9-12", "WR"),
        ),
        season_sigma={SEASON: 1.0},
        season_sigma_mean=1.0,
        season_sigma_tau=0.12,
    )


def lowest_rank_chooser(overall, taken, rows, *, remaining, unfilled, counts):  # noqa: ANN001, ANN201
    """The lowest-ranked board index still available."""
    return next(i for i in range(len(rows)) if not taken[i])


# --- digests recorded BEFORE `choosers` existed ------------------------------------------
#
# Seeds 0-19 on the hand-built board and fit above, recorded against the parent commit with
# `simulate_draft(board, fit, seed)` and with `chooser=lowest_rank_chooser, chooser_seat=3`.
# They are what "every existing call stays byte-identical" means in bytes.

BASELINE_NO_CHOOSER: tuple[str, ...] = (
    "9300e3245f5b8175622ecd02efaa58e84efe5e7d973063bb66cbd41dbab6625c",
    "101631b4a244da08ba317245f383ab9d95095267bb8d2522162f1498bf5f190f",
    "23bda45aa3a6d23cb7c7ccb0c86671c37cfd56face46dac6cd4649f33425e7c2",
    "292b3720fa224237f9286e19f70447d7e8f73b82f04e60e8854f62d1c9ae9f8e",
    "46d95c18f14e2d33a3b90823197f0eb1efb794de127ca5fb618ccdcf56acff63",
    "8858266789b79832d98175476b528150eb23e9c3d7568e55c526308b6841436f",
    "d29dd05f96112a2a09fba9e5e6f524071484eec32e7f572938b686bd710e1e0a",
    "c588fe86db425e10616d4093e44ebfa87826233cde7d0e99255679d38e61378c",
    "139bbb0ded9d7c712f0eac36b457a84b4e095d9230d783aea7afa8e6db05672b",
    "e04e8030a63029e667c1b2ec17863d45e7c3711e1216974a6f0542450baa1823",
    "7d6ab0de6adbd02a84368352994c9aad8e633eb7171ff965213f0a27bd398aa7",
    "1e247ee4d12ee003f71f1be0334f6feae165b0c99162d7ec823accdd227c9938",
    "b55e54966a753dc2212448f9af6b34d272428f6644eb0da619573384aa3a056b",
    "13e1c4d93e81938b3b9ef20edbcc4c2f8275d89935b2ba8558f9b0b8c8539833",
    "0abbbc47594a9df8960c3e10b9327821fe9940e2452dd2cee38d01cc4e40ca78",
    "b48b41fec1362d3ab75fa3b88c1f466831ff1e67a692bac780c99f0f7fc8334c",
    "664b08b432e2e2f2e50f7f6147058f77560f9b544dddda505832b67fe952d742",
    "bfb703076e3b6c525a7a7bde0aca52073be2b6962eec7df10f82fd8f803d9c17",
    "4ae538e165691ef39cb482e9dcf57f5cf3c49a093d120e8875f04c5b47329b40",
    "b1ee2d4a8e596dfece2fb8689c81216d3d44d281d6081b07ceb4017f59970b28",
)

BASELINE_SEAT3: tuple[str, ...] = (
    "623c12e2a955e530302ec43702779fe23a6c1fb561421b43470e09cf20754790",
    "b20b987280e5ed8c0eb0035ffb6f3f3b5294ce888de1f4b18f844dde7ce70727",
    "43c02fa433926cb90536167b313e8b0067f31f3aebfb7bda9077e89b6dab5a68",
    "6bd54c397f96883432e93ca01ba15181469973c15fe7cd62e79ea8bb85d6e64b",
    "b67c9ed1daa1fce7d7ecbcc2bf3a58b3acf46eb1f9ba7415cb5b33d3789246f8",
    "8a46fbd164d59f8ab1d2701064515aedb778c4e1da9f2d3db0f27f639df40c14",
    "caa78587279fff33786d60a4d2a06d1f65ed38c852efbc1f5069ae5a4ec039f2",
    "3b0d2bfc5e1d04afa1891d4dc14c259c40cd59191922f6642d261e971ecc8bc0",
    "7c91fd394936c318dcb90882f540f93dab6ae7530568f86f233821a871daebf4",
    "522e013e3b021ec341da13475a9132af62aaf6a46ecd043603566264378af9b1",
    "8c8816c1049ec0dc8164cb04c69265aaeb768f194176401f909909456820d138",
    "28b1bbb90673a58a42ab4842cef82ac3e7a8a16c8fd7a23931201ff9edc39ac0",
    "05172d4bf74472c1424acf067a6254f64315fc05f3e71eb5d9a081086c54efdd",
    "f9a24bff9835ef8ed8e1c7c806bcc9667399d8079f72e8b7dd19c4c133a5896a",
    "2205e325f5b082c38ce89dba968d66b6c281d428e62a1a878c5a56e8a7ea762d",
    "6ce4501b2ac403ae69f598da7020afc122dca06c4a9bf41d97a6a6c845b5646a",
    "6e4d21bdbcf22c2271a37415b18ef83d8e7737b758f241254872ab5c385f4099",
    "3d5f41f99aca4cbfbbc505e4bb9c102c20d95fafcb572789ca36e4f1730d2535",
    "a744b005455352616e40fe85bed5dde6f6cb1946e99a73d1e0515011b3cd190a",
    "b04f259b59fa3d2df60232e529ede58f2d6bab32b5f5ab560a536940efcbde1f",
)

SEEDS = range(20)


def _highest_rank_skill(overall, taken, rows, *, remaining, unfilled, counts):  # noqa: ANN001, ANN201
    """The WORST-ranked unscheduled player still available: a different answer from seat 3's."""
    return next(
        i for i in range(len(rows) - 1, -1, -1)
        if not taken[i] and rows[i].position not in ("K", "DEF")
    )


def _first_wr_or_te(overall, taken, rows, *, remaining, unfilled, counts):  # noqa: ANN001, ANN201
    return next(
        (i for i in range(len(rows)) if not taken[i] and rows[i].position in ("WR", "TE")), -1
    )


@pytest.fixture(scope="module")
def board() -> SeasonBoard:
    return build_board()


@pytest.fixture(scope="module")
def fit() -> Fit:
    return build_fit()


def test_1_existing_calls_are_byte_identical(board: SeasonBoard, fit: Fit) -> None:
    assert len(BASELINE_NO_CHOOSER) == len(BASELINE_SEAT3) == 20
    for seed in SEEDS:
        assert draft_digest(simulate_draft(board, fit, seed)) == BASELINE_NO_CHOOSER[seed], seed
        picks = simulate_draft(board, fit, seed, chooser=lowest_rank_chooser, chooser_seat=3)
        assert draft_digest(picks) == BASELINE_SEAT3[seed], seed


def test_2_chooser_pair_equals_choosers_mapping(board: SeasonBoard, fit: Fit) -> None:
    for seed in SEEDS:
        old = simulate_draft(board, fit, seed, chooser=lowest_rank_chooser, chooser_seat=3)
        new = simulate_draft(board, fit, seed, choosers={3: lowest_rank_chooser})
        assert draft_digest(new) == draft_digest(old) == BASELINE_SEAT3[seed], seed


def _spy(
    seat: int, fn: Callable[..., int], calls: dict[int, list[tuple[int, int, bool]]]
) -> Callable[..., int]:
    def inner(overall, taken, rows, **kw):  # noqa: ANN001, ANN003, ANN202
        # Exactly today's argument shape.
        assert set(kw) == {"remaining", "unfilled", "counts"}
        answer = fn(overall, taken, rows, **kw)
        legal = answer is not None and answer >= 0 and not taken[answer]
        calls[seat].append((overall, answer, legal))
        return answer

    return inner


def test_3_each_chooser_is_called_only_for_its_own_seat(board: SeasonBoard, fit: Fit) -> None:
    makers: dict[int, Callable[..., int]] = {
        2: lowest_rank_chooser, 5: _highest_rank_skill, 7: _first_wr_or_te,
    }
    for seed in SEEDS:
        calls: dict[int, list[tuple[int, int, bool]]] = defaultdict(list)
        wrapped = {seat: _spy(seat, fn, calls) for seat, fn in makers.items()}
        picks = simulate_draft(board, fit, seed, choosers=wrapped)
        assert len(picks) == 128
        by_overall: dict[int, SimPick] = {p.overall: p for p in picks}
        assert set(calls) == {2, 5, 7}, (seed, sorted(calls))
        for seat, seen in calls.items():
            assert seen, (seed, seat)
            for overall, answer, legal in seen:
                assert slot_on_clock(overall) == seat, (seed, seat, overall)
                pick = by_overall[overall]
                assert pick.seat == seat and not pick.offboard
                if legal:
                    assert pick.name == board.rows[answer].name, (seed, seat, overall)
            # Never asked at an off-board spot, so the questions plus the seat's off-board
            # picks cannot exceed its sixteen picks.
            offboard = sum(1 for p in picks if p.seat == seat and p.offboard)
            assert len(seen) + offboard <= 16, (seed, seat)


def test_4_both_forms_at_once_raise(board: SeasonBoard, fit: Fit) -> None:
    with pytest.raises(ValueError, match="not both"):
        simulate_draft(
            board, fit, 0, choosers={1: lowest_rank_chooser},
            chooser=lowest_rank_chooser, chooser_seat=3,
        )
    with pytest.raises(ValueError, match="not both"):
        simulate_draft(board, fit, 0, choosers={1: lowest_rank_chooser}, chooser_seat=3)
    with pytest.raises(ValueError, match="not both"):
        simulate_draft(
            board, fit, 0, choosers={1: lowest_rank_chooser}, chooser=lowest_rank_chooser
        )


def _counting(asked: list[int]) -> Callable[..., int]:
    def inner(overall, taken, rows, **kw):  # noqa: ANN001, ANN003, ANN202
        asked.append(overall)
        return -1

    return inner


def test_5_minus_one_falls_through_to_the_bots(board: SeasonBoard, fit: Fit) -> None:
    def never(overall, taken, rows, **kw):  # noqa: ANN001, ANN003, ANN202
        return -1

    for seed in SEEDS:
        asked: list[int] = []
        picks = simulate_draft(
            board, fit, seed, choosers={3: _counting(asked), 6: never}
        )
        assert len(picks) == 128
        assert sum(1 for p in picks if p.seat == 3) == 16
        assert asked
        # Falling through draws nothing from the RNG, so it is the no-chooser draft exactly.
        assert draft_digest(picks) == BASELINE_NO_CHOOSER[seed], seed
