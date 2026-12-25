"""Typed, validated league configuration.

The whole engine is config-driven: scoring weights, roster structure, and slot
eligibility live in data (``leagues/*.toml``) and are validated here. The value
engine *derives* replacement baselines and positional scarcity from this object,
so two leagues run through one engine with no league-specific branches.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Recognised fantasy-position universe. This is a validation allowlist only --
# the value engine derives a league's actual positions from its slot eligibility,
# never from this constant.
KNOWN_POSITIONS: frozenset[str] = frozenset(
    {"QB", "RB", "WR", "TE", "K", "DEF", "DL", "LB", "DB"}
)


# Slots named for one position accept exactly that position on both platforms. Multi-position
# slots are keyed by platform in FLEX_SLOT_MEANINGS below, because each meaning is sourced
# for one platform at a time.
SAME_NAME_SLOTS: dict[str, str] = {p: p for p in KNOWN_POSITIONS} | {"D/ST": "DEF"}


class Platform(StrEnum):
    SLEEPER = "sleeper"
    ESPN = "espn"


# What each platform lets into a multi-position slot, sourced in handoff 1536 (not from memory):
#  * ESPN FLEX: espn_api 0.46.0 espn_api/football/constant.py POSITION_MAP line 25,
#    `23: 'RB/WR/TE'`.
#  * Sleeper FLEX and SUPER_FLEX: support.sleeper.com article 4172355 ("How can I add additional
#    roster positions?"): `Flex = WR, RB, or TE`, `Super Flex = QB, WR, RB, or TE`.
# Sleeper IDP_FLEX is absent on purpose: no public Sleeper page read names its positions, so it
# stays "not checked" rather than being encoded from memory.
FLEX_SLOT_MEANINGS: dict[tuple[Platform, str], frozenset[str]] = {
    (Platform.ESPN, "FLEX"): frozenset({"RB", "WR", "TE"}),
    (Platform.SLEEPER, "FLEX"): frozenset({"RB", "WR", "TE"}),
    (Platform.SLEEPER, "SUPER_FLEX"): frozenset({"QB", "RB", "WR", "TE"}),
}


class LeagueConfig(BaseModel):
    """One league's complete, validated configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    name: str
    platform: Platform
    league_id: str
    season: int
    num_teams: int = Field(gt=0)

    # Starting lineup with positions expanded (e.g. ("QB", "RB", "RB", ...)).
    # Bench/IR slots are excluded -- only slots that demand a weekly starter.
    starting_slots: tuple[str, ...]
    # Each distinct slot name -> the fantasy positions allowed to fill it.
    slot_eligibility: dict[str, tuple[str, ...]]
    # Raw scoring weights keyed by stat key (Sleeper stat vocabulary).
    scoring: dict[str, float]
    # Per-position overrides layered on `scoring`, keyed by position then stat key. Empty for
    # every Sleeper league, which scores a stat identically for everyone.
    #
    # League B needs it: the commissioner pays 0.5 per reception to WR and TE and 0.0 to RB,
    # deliberately (confirmed 2026-08-17). A flat table cannot express that, and the difference
    # is worth ~30 points a season on a pass-catching back -- enough to reorder RB against WR.
    #
    # Semantics match ESPN's, which was verified rather than assumed: a position listed for a
    # stat takes the override, a position NOT listed falls back to the base weight. Measured on
    # 12 players who record stats where the two rules differ: fallback-to-base matched 12/12,
    # fallback-to-zero 0/12.
    scoring_by_position: dict[str, dict[str, float]] = Field(default_factory=dict)

    # League context / quirks (optional metadata).
    median_match: bool = False
    playoff_teams: int | None = None
    playoff_week_start: int | None = None
    trade_deadline_week: int | None = None
    waiver_type: str | None = None
    faab_budget: int | None = None

    # How many rounds this league's draft runs. Structural, unlike `replacement_bench_slots`
    # below, which is a model knob. Live sync overrides it the moment it answers; this is what
    # the clock uses BEFORE that, and until now that was a hardcoded 18 -- League A's number,
    # sitting in shared logic. On League B's 16-round draft an 18-round clock overstates the
    # picks you have left, which is exactly the quantity `recommend` uses to decide whether an
    # empty starting slot is still optional.
    draft_rounds: int | None = Field(default=None, gt=0)

    # When this league's draft is scheduled to open, as an ISO-8601 instant WITH an offset
    # (e.g. 2026-09-08T19:00:00-04:00). The silence detector's anchor, and it has to come
    # from OUTSIDE the feed.
    #
    # Until 2026-09-08 `drafting_since` armed only on `draft_status == "drafting"`, which for
    # ESPN is `draftDetail.inProgress` -- the same object that carries the picks. A feed that
    # goes quiet therefore stops delivering picks AND never starts the clock AND leaves
    # `pick_silence_s()` returning None, so nothing can ever be called stale. green_hope's
    # 2026-09-08 draft ran 35 minutes that way: 30,680 successful polls, zero errors, and
    # `sync: live` on the page the whole time. A guard whose trigger rides the response it is
    # guarding is not a guard.
    #
    # Wall-clock is the one anchor no upstream can suppress. Leagues that leave this unset
    # keep exactly the old behaviour -- the status still arms it -- so this widens the
    # detector without arming it on a quiet Tuesday for anyone who has not opted in.
    draft_starts_at: datetime | None = None

    @field_validator("draft_starts_at")
    @classmethod
    def _start_must_carry_an_offset(cls, value: datetime | None) -> datetime | None:
        """Reject a naive instant. `datetime.timestamp()` reads one as LOCAL time, and the
        cockpit runs in a UTC container while it is configured from a machine in ET -- so the
        same TOML would arm the silence clock four hours apart in the two places. A bare TOML
        date (`2026-09-08`) parses naive too, and would arm nineteen hours early."""
        if value is not None and value.tzinfo is None:
            raise ValueError(
                "draft_starts_at needs an explicit UTC offset "
                "(e.g. 2026-09-08T19:00:00-04:00); a naive instant is read as local time "
                "and the cockpit's container does not share the author's timezone"
            )
        return value

    # My seat, when the platform cannot be asked. Draft-day sync resolves the slot from
    # ESPN's pickOrder, but a dead sync leaves it None -- and an unresolved slot silently
    # strips picks_until_me, my_next_pick and slack_picks out of every recommendation, so
    # `recommend` degrades to best-available WITHOUT SAYING SO. Pinning the known seat here
    # makes the timing term survive an outage. Live pickOrder disagreeing with it is logged
    # loudly rather than swallowed.
    draft_slot: int | None = Field(default=None, ge=1)

    # Bench rounds per team that the replacement baseline prices in. This is a MODEL knob,
    # not a structural fact: 0 means "price in none", which pins replacement at starters+1.
    #
    # It matters because replacement level is meant to be the first player on the WAIVER
    # WIRE. In a 16-round draft against 9 starting slots, 7 of every team's picks are bench
    # and those players are not on the wire. Leaving them in the pool sets a baseline that is
    # far too shallow at RB/WR/TE and exactly right at D/ST and K -- nobody drafts a backup
    # D/ST -- so it inflates D/ST and K relative to every position that actually gets hoarded.
    replacement_bench_slots: int = Field(default=0, ge=0)

    # Which environment keys carry THIS league's ESPN cookies.
    #
    # ESPN auth is a browser session, and a session belongs to one account. Two of these
    # leagues live on one ESPN account and a third lives on another, so "the ESPN cookies"
    # is not a single pair -- it is a pair per account, and the league is what says which.
    #
    # Until now `adapters/espn.py` read the fixed names ESPN_SWID / ESPN_S2 from the process
    # environment, so serving a second account meant exporting different values into the
    # shell before launching -- one process, one account, and every other league 401s for as
    # long as that shell lives. Naming the keys here lets both accounts sit in `.env`
    # permanently and lets one process serve leagues on either.
    #
    # The defaults are the historical names, so a league that says nothing behaves exactly as
    # it did.
    #
    # THIS IS NOT ONLY A DEVELOPER-MACHINE CONCERN, which is how it was first described and
    # the description was wrong. Whatever a league names here is what its CONTAINER must
    # export too: `EspnAdapter.for_league` reads these names and there is NO fallback to the
    # defaults, because falling back is precisely how a process silently serves the wrong
    # account. A pod that exports ESPN_SWID against a config asking for ESPN_SWID_ESPN2
    # resolves both cookies to None and serves a correct board attached to no draft. The
    # Secret's KEYS can stay ESPN_SWID / ESPN_S2; it is the exported variable NAMES that have
    # to match. See haven's kubernetes/apps/audible/deployment-green-hope.yaml.
    espn_swid_env: str = "ESPN_SWID"
    espn_s2_env: str = "ESPN_S2"

    # Adapter drift guards.
    expected_reception_points: float | None = None
    notes: str | None = None

    # Which value metric drives targets-vs-ADP, learned from the backtest per league:
    # "vorp" (over-replacement) for deep/scarce formats (superflex + IDP); "scarcity"
    # (VONA, dropoff-slope) for shallow/flat formats (1-QB), where it beats VORP OOS.
    value_metric: str = "vorp"

    # The single Sleeper ADP field that prices this league's market. One league gets exactly
    # one market: ADP ranks drawn from different markets (e.g. adp_2qb for offense and
    # adp_idp for IDP) are not comparable, so pooling them corrupts every value number.
    adp_market: str = "adp_half_ppr"

    @model_validator(mode="after")
    def _validate_structure(self) -> LeagueConfig:
        if self.value_metric not in ("vorp", "scarcity"):
            raise ValueError(
                f"value_metric must be 'vorp' or 'scarcity', got {self.value_metric!r}"
            )
        if not self.starting_slots:
            raise ValueError("starting_slots must be non-empty")
        for slot in self.starting_slots:
            if slot not in self.slot_eligibility:
                raise ValueError(
                    f"slot {slot!r} in starting_slots has no slot_eligibility entry"
                )
        for slot, eligible in self.slot_eligibility.items():
            if not eligible:
                raise ValueError(f"slot {slot!r} has empty eligibility")
            unknown = set(eligible) - KNOWN_POSITIONS
            if unknown:
                raise ValueError(
                    f"slot {slot!r} references unknown positions {sorted(unknown)}"
                )
        # A key that is not one of this league's positions never matches a player, so the
        # override would silently not apply (`Rb` scoring every back on the base table).
        for position in self.scoring_by_position:
            if position not in self.positions:
                raise ValueError(
                    f"scoring_by_position key {position!r} is not a position of this league; "
                    f"it may be one of {', '.join(sorted(self.positions))}"
                )
        return self

    @property
    def positions(self) -> frozenset[str]:
        """Positions this league rosters, derived from slot eligibility."""
        out: set[str] = set()
        for eligible in self.slot_eligibility.values():
            out.update(eligible)
        return frozenset(out)

    def eligibility_drift(self) -> tuple[list[tuple[str, str, str]], list[str]]:
        """``(drift rows, slots not checked)`` for ``slot_eligibility``."""
        drift: list[tuple[str, str, str]] = []
        unchecked: list[str] = []
        for slot, eligible in sorted(self.slot_eligibility.items()):
            position = SAME_NAME_SLOTS.get(slot)
            meaning = FLEX_SLOT_MEANINGS.get((self.platform, slot))
            if position is not None:
                meaning = frozenset({position})
            if meaning is None:
                unchecked.append(slot)
            elif frozenset(eligible) != meaning:
                drift.append(
                    (f"slot_eligibility[{slot}]", "/".join(eligible), "/".join(sorted(meaning)))
                )
        return drift, unchecked

    def scoring_for(self, position: str) -> dict[str, float]:
        """The effective scoring weights for *position*: base, with that position's overrides.

        Resolution lives here rather than in the engine because league shape is data, and
        `score_stat_line` stays a pure function of one weights table. A league with no
        overrides -- every Sleeper league -- returns `scoring` unchanged, so nothing that
        predates position-scoped scoring changes behaviour or identity.

        `position` is REQUIRED, and that is the point. It used to default to None, which
        returned the BASE table -- the one that pays a running back 0.5 a catch in a league
        that pays him nothing. Every call site already passed a position, so the default
        bought nothing and made the silently-wrong call spellable. Now it is a type error.
        """
        if not self.scoring_by_position:
            return self.scoring
        overrides = self.scoring_by_position.get(position)
        if not overrides:
            return self.scoring
        return {**self.scoring, **overrides}

    def slot_counts(self) -> dict[str, int]:
        """How many of each starting slot the league demands per team."""
        counts: dict[str, int] = {}
        for slot in self.starting_slots:
            counts[slot] = counts.get(slot, 0) + 1
        return counts
