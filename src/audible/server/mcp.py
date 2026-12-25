"""MCP surface over the running cockpit.

`audible` makes no model calls and holds no API key. It *exposes* itself: Claude reads these
tools and reasons about the numbers conversationally, while the ranking stays deterministic
Python. That split is the whole point -- the engine is testable and replayable, and it gives
the same answer whether you read it in the browser or ask about it in chat.

Every tool is a projection over :func:`audible.server.state.build_state`, reading the ONE
warmed :class:`CockpitService` the HTTP server already owns. No tool builds a board, opens a
session, or starts a poll loop; a second poller would disagree with the first about who is
available with no way to tell which is right.

Two rules the tools cannot break:

* **Every board-returning tool reports staleness.** Claude cannot know the sync stalled unless
  the payload says so, and confidently recommending a player who went three picks ago is the
  worst failure this system has.
* **Nothing writes to a platform.** ``mark_taken`` mutates local draft state only.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Literal

from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from pydantic import Field

from ..draft import ordering
from ..draft.live import LiveView
from ..draft.service import CockpitService
from ..draft.urgency import (
    LAST_PICK,
    NO_PICK_LEFT,
    candidate_pool,
    confidence,
    detect_run,
    is_last_pick,
    no_pick_left,
    roster_needs,
    survives_by,
    the_call,
)
from .state import RUNS_RULE, build_state, served_byes
from .state import _player as _state_player

# Responses are read on a 60-second clock, so they are capped hard. A dump of 60 players is
# not more useful than 10; it is less useful.
MAX_ROWS = 25
DEFAULT_ROWS = 10


# -- typed names ---------------------------------------------------------------------------
# One matcher for `player_lookup` and `compare`, so a name typed the usual way finds the same
# player in both. Review 2026-12-25 finding 3: a raw substring test missed `Kenneth Walker III`
# (the board spells him `Kenneth Walker`), `AJ Brown` (`A.J. Brown`), `Cee Dee Lamb`
# (`CeeDee Lamb`) and every defence, and the answer then said the player "may be drafted".

_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})
_DEF_WORDS = re.compile(r"\b(?:d\s*/\s*st|dst|defen[sc]e|def)\b", re.IGNORECASE)

# (code as the board spells it, city, nickname). The repository's own table
# (`news/entities.py` TEAM_WORDS) has nicknames only, no cities, and none of it is shaped for
# a typed "Denver defense", so the 32 teams are written out here once.
_TEAMS: tuple[tuple[str, str, str], ...] = (
    ("ARI", "Arizona", "Cardinals"), ("ATL", "Atlanta", "Falcons"),
    ("BAL", "Baltimore", "Ravens"), ("BUF", "Buffalo", "Bills"),
    ("CAR", "Carolina", "Panthers"), ("CHI", "Chicago", "Bears"),
    ("CIN", "Cincinnati", "Bengals"), ("CLE", "Cleveland", "Browns"),
    ("DAL", "Dallas", "Cowboys"), ("DEN", "Denver", "Broncos"),
    ("DET", "Detroit", "Lions"), ("GB", "Green Bay", "Packers"),
    ("HOU", "Houston", "Texans"), ("IND", "Indianapolis", "Colts"),
    ("JAX", "Jacksonville", "Jaguars"), ("KC", "Kansas City", "Chiefs"),
    ("LV", "Las Vegas", "Raiders"), ("LAC", "Los Angeles", "Chargers"),
    ("LAR", "Los Angeles", "Rams"), ("MIA", "Miami", "Dolphins"),
    ("MIN", "Minnesota", "Vikings"), ("NE", "New England", "Patriots"),
    ("NO", "New Orleans", "Saints"), ("NYG", "New York", "Giants"),
    ("NYJ", "New York", "Jets"), ("PHI", "Philadelphia", "Eagles"),
    ("PIT", "Pittsburgh", "Steelers"), ("SF", "San Francisco", "49ers"),
    ("SEA", "Seattle", "Seahawks"), ("TB", "Tampa Bay", "Buccaneers"),
    ("TEN", "Tennessee", "Titans"), ("WAS", "Washington", "Commanders"),
)
# Other spellings of a code or nickname that people type and feeds use.
_TEAM_EXTRA: tuple[tuple[str, str], ...] = (
    ("JAC", "JAX"), ("WSH", "WAS"), ("niners", "SF"), ("bucs", "TB"), ("pats", "NE"),
)


def _fold(text: str) -> str:
    """Lower-case, accents gone, periods and apostrophes removed, hyphens and runs of blanks
    one space. `A.J. Brown` and `AJ Brown` both fold to `aj brown`; `Amon-Ra St. Brown` and
    `Amon Ra St Brown` both to `amon ra st brown`."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[.'\u2019`]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return text.strip()


def _stem(text: str) -> str:
    """`_fold`, with one trailing Jr/Sr/II/III/IV/V dropped -- on both sides, since the board
    spells most names without a suffix and people type them with one. A lone suffix word is
    kept: stripped to nothing it would match every player."""
    words = _fold(text).split()
    if len(words) > 1 and words[-1] in _SUFFIXES:
        words.pop()
    return " ".join(words)


def _team_codes(typed: str) -> frozenset[str]:
    """The team codes a typed phrase names, or none.

    A city, a nickname, `city nickname`, or a code. The code counts only as the WHOLE typed
    word (optionally with `defense` / `D/ST` around it): `NO` and `DEN` are parts of `Nolan`
    and `Denzel`, so they are never looked for inside a name. A city shared by two teams
    (Los Angeles, New York) names both.
    """
    phrase = _fold(_DEF_WORDS.sub(" ", typed))
    if not phrase:
        return frozenset()
    found: set[str] = set()
    for code, city, nickname in _TEAMS:
        city_f, nick_f = _fold(city), _fold(nickname)
        if phrase in (code.lower(), city_f, nick_f, f"{city_f} {nick_f}"):
            found.add(code)
    for word, code in _TEAM_EXTRA:
        if phrase == _fold(word):
            found.add(code)
    return frozenset(found)


def _match_names(typed: str, rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows (dicts with `name`, `position`, `team`) that a typed name fits.

    An exact full-name match comes before a partial one; within each, the order given (board
    order). A defence is found by city, nickname or code. The comparison runs on the folded
    names, and a second time with every space removed so `Cee Dee Lamb` finds `CeeDee Lamb`.
    A blank (or punctuation-only) `typed` fits nobody.
    """
    q = _stem(typed)
    if not q:
        return []
    q_tight = q.replace(" ", "")
    codes = _team_codes(typed)
    exact: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for row in rows:
        if row["position"] == "DEF":
            code = str(row.get("team") or row["name"]).upper()
            if code in codes or str(row["name"]).upper() in codes:
                exact.append(row)
                continue
        name = _stem(str(row["name"]))
        tight = name.replace(" ", "")
        if q == name or q_tight == tight:
            exact.append(row)
        elif q in name or q_tight in tight:
            partial.append(row)
    return exact + partial


# -- the pick feed -------------------------------------------------------------------------


def _all_picks(service: CockpitService) -> list[dict[str, Any]]:
    """Every pick made, synced and by hand, oldest first, joined to the board by id.

    The page keeps a 12-row feed (`state.RECENT_PICKS_LIMIT`); the tools that answer "was he
    drafted" and "the last N picks" read from here instead, or a pick older than twelve is the
    same answer as a player who was never on the board. A pick whose id is not on the board is
    kept, named by the id it was recorded under.
    """
    board = service.board
    by_id = {e.player_id: e for e in board.entries} if board else {}
    out: list[dict[str, Any]] = []
    for p in service.session.effective_picks():
        entry = by_id.get(p.player_id)
        out.append({
            "id": p.player_id,
            "pick_no": p.pick_no,
            "name": entry.name if entry else p.player_id,
            "position": entry.position if entry else "?",
            "team": entry.team if entry else None,
            "slot": p.draft_slot,
            "mine": p.draft_slot == service.session.slot,
        })
    return out


def _drafted_rows(service: CockpitService) -> list[dict[str, Any]]:
    """`_all_picks` in board order (off-board picks last, by pick number), so a name that fits
    several drafted players lists them the way it lists the available ones."""
    board = service.board
    order = {e.player_id: i for i, e in enumerate(board.entries)} if board else {}
    far = len(order)
    return sorted(_all_picks(service), key=lambda r: (order.get(r["id"], far), r["pick_no"]))


def _drafted_view(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": row["id"], "name": row["name"], "position": row["position"],
            "team": row["team"], "pick_no": row["pick_no"], "by_slot": row["slot"]}


def _who(p: Mapping[str, Any]) -> dict[str, Any]:
    return {"id": p["id"], "name": p["name"], "position": p["position"], "team": p["team"]}


def _board_hint(service: CockpitService, text: str) -> str:
    """Why `text` is not a board id, and the id when it is a player's name."""
    board = service.board
    entries = board.entries if board else []
    rows = [{"id": e.player_id, "name": e.name, "position": e.position, "team": e.team}
            for e in entries]
    hits = _match_names(text, rows)
    exact = [r for r in hits if _stem(r["name"]) == _stem(text)]
    near = exact or (hits if 0 < len(hits) <= 3 and len(_stem(text)) >= 3 else [])
    if not near:
        return ""
    ids = "; ".join(f"{r['name']} ({r['position']}, {r['team']}) is id {r['id']}"
                    for r in near[:3])
    return f" That looks like a name, and the tool takes the id: {ids}."


def unknown_id_message(service: CockpitService, text: str) -> str | None:
    """None when `text` may be marked taken; otherwise why it may not.

    An id is accepted only when it is on the board. With no board built yet there is nothing
    to check it against and it is accepted, as before. Shared by the `mark_taken` tool and
    `POST /api/taken` so the two cannot disagree about what a real id is.
    """
    board = service.board
    if board is None:
        return None
    if text in {e.player_id for e in board.entries}:
        return None
    shown = f"{text!r}" if text.strip() else "an empty id"
    return (f"{shown} is not on the board, so nothing was recorded."
            + _board_hint(service, text))


def _unchanged_note(service: CockpitService, text: str) -> str:
    """Why `mark_taken` changed nothing: drafted by sync, marked by hand, or no pick left."""
    for p in service.session.picks:
        if p.player_id == text:
            return f"already drafted at pick {p.pick_no} by sync; nothing to mark"
    for p in service.session.manual_picks:
        if p.player_id == text:
            return f"already marked by hand at pick {p.pick_no}"
    return "the draft is full: every pick is already made, so there is no pick to record"


_POSITION_ALIASES = {
    "D/ST": "DEF", "DST": "DEF", "DEFENSE": "DEF", "DEFENCE": "DEF", "PK": "K",
}


def _flex_key(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _position_filter(config: Any, typed: str) -> tuple[frozenset[str] | None, str]:
    """(positions to keep, or None when `typed` names nothing this league has; the label).

    Valid: a position this league rosters (any case; D/ST, DST, Defense -> DEF; PK -> K), or
    one of its slots in `slot_eligibility`, which stands for the positions that slot takes.
    """
    want = typed.strip().upper()
    want = _POSITION_ALIASES.get(want, want)
    if want in config.positions:
        return frozenset({want}), want
    for slot, eligible in config.slot_eligibility.items():
        if _flex_key(slot) == _flex_key(want):
            return frozenset(eligible), slot
    return None, want


def _position_help(config: Any) -> str:
    flex = [f"{slot} ({'/'.join(eligible)})" for slot, eligible in config.slot_eligibility.items()
            if len(eligible) > 1]
    text = "Positions: " + ", ".join(sorted(config.positions))
    if flex:
        text += ". Flex slots: " + ", ".join(flex)
    return text


def _sync(state: dict[str, Any]) -> dict[str, Any]:
    """The staleness block every board-returning tool must carry."""
    sync = state.get("sync") or {}
    age = sync.get("age_s")
    return {
        "age_seconds": age,
        "status": sync.get("status"),
        "last_success": sync.get("last_success"),
        # A null age is NOT "0s old" and must not render as "Data is Nones old": null means
        # the sync has never succeeded since this process started, which is a strictly worse
        # state than stale data and has to read that way. A malformed alarm is a broken alarm.
        "warning": (
            None if sync.get("status") == "live"
            else (
                f"Data is {age:.0f}s old ({sync.get('status')}). "
                "Treat availability as unconfirmed and check the draft room before acting."
                if isinstance(age, int | float)
                else f"NEVER SYNCED ({sync.get('status')}) -- no successful update since "
                     "start. Nothing here reflects the live draft room; enter picks by hand."
            )
        ),
    }


def _not_ready(state: dict[str, Any]) -> dict[str, Any]:
    return {"board_ready": False, "message": state.get("message"), "sync": _sync(state)}


def _next_pick(s: Mapping[str, Any]) -> int | None:
    """My pick after the one being made, or None before the seat resolves or at my last.

    Not `my_next_pick`: on the clock that is the current pick, and "will he last until now"
    is always yes.
    """
    return (s.get("clock") or {}).get("survival_horizon")


def _horizon(s: Mapping[str, Any]) -> dict[str, Any]:
    """What `_slim` needs to do the availability arithmetic."""
    return {"next_pick": _next_pick(s), "last_pick": is_last_pick(s.get("clock") or {})}


_SCORE_KEYS = ("effective_score", "marginal_start_factor", "bye_conflict_penalty")


def _full_rows(
    service: CockpitService, view: LiveView, s: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Every available player, joined the same way as a row in the served slice.

    The ordering numbers are computed once, in `state._score_rows`, over the served slice
    only; a player in it carries the same three here, and one deeper than that carries
    none (null, not zero: he was never scored).
    """
    byes = served_byes(service)
    usage = getattr(service, "usage", None)
    scored = {p["id"]: p for p in s["best_available"]}
    rows = [_state_player(c, byes=byes, usage=usage) for c in view.ranked]
    for row in rows:
        served = scored.get(row["id"])
        if served is not None:
            row.update({k: served.get(k) for k in _SCORE_KEYS})
    return rows


def _slim(
    player: dict[str, Any], *, next_pick: int | None = None, last_pick: bool = False
) -> dict[str, Any]:
    """One player, trimmed to what a decision actually needs.

    IT USED TO DROP `points` AND `value`, and that was the whole problem. A model reading
    this surface mid-draft had ranks but no magnitudes, so it could not tell a one-point
    gap from a forty-point one and reasoned from general football knowledge instead --
    while the board's own numbers sat right there, invisible to it. Ranks say what order;
    only points and value say by how much.

    `survives_by` is `adp - next_pick`, computed here and shown as the subtraction that
    produced it. It deliberately does NOT go through `live.survival()`, which returns 1.0
    for everyone at a back-to-back turn -- see `draft/urgency.py`.
    """
    adp = player.get("adp")
    return {
        "id": player["id"],
        "name": player["name"],
        "position": player["position"],
        "team": player["team"],
        "consensus_rank": player["consensus_rank"],
        "vorp_rank": player["vorp_rank"],
        "opportunity_rank": player["opp_rank"],
        # None, not a number, when the market does not price him: survival is UNKNOWN there,
        # and reporting 100% would read as "safe to wait" on no evidence at all.
        #
        # Also None when there is no later pick of mine to measure to (seat unresolved, my
        # last pick, draft over): `live.survival()` returns 1.0 there because it has nobody to
        # survive, and "100%" beside a null `survives_by` contradicts itself. `priced_by_market`
        # below is a fact about the player and keeps its meaning.
        "survival_pct": (
            round(player["survival"] * 100)
            if player.get("adp_known") and next_pick is not None else None
        ),
        "priced_by_market": player.get("adp_known", True),
        "fills_a_need": player["fills_need"],
        "grab_now": player["grab_now"],
        "opportunity_disagrees": player["deviation"],
        "flags": player["flags"],
        # Displayed usage context, prior season. None is UNKNOWN, never zero -- reporting a
        # missing target share as 0% would read as "never targeted" rather than "not measured".
        # `route_participation_pct` is a PROXY: share of the team's charted-route plays he was
        # on the field for, not charted routes run, so a blocking tight end still counts.
        "target_share_pct": player.get("target_share"),
        "air_yards_share_pct": player.get("air_yards_share"),
        "route_participation_pct": player.get("route_participation"),
        "snap_share_pct": player.get("snap_share"),
        "depth_slot": player.get("depth_slot"),
        "bye_week": player.get("bye_week"),
        # -- the magnitudes, and the availability arithmetic ------------------------------
        "points": player.get("points"),
        "value": player.get("value"),
        "adp": adp,
        # ESPN's own displayed rank -- the list the other nine people are staring at. None
        # on Sleeper, which publishes ADP markets and no displayed rank at all, and None
        # for most of the ESPN board too: measured 57 of the top 200 carry one. ADP is the
        # primary quantity precisely because it is the one with full coverage.
        "platform_rank": player.get("espn_rank"),
        "survives_by": survives_by(adp, next_pick),
        "survival_arithmetic": (
            LAST_PICK if last_pick
            else None if (adp is None or next_pick is None)
            else f"ADP {adp} - next pick {next_pick} = {survives_by(adp, next_pick):+}"
        ),
        "survival_confidence": confidence(player.get("position")),
        # The number `recommend` orders by and its two parts, as `state._score_rows` computed
        # them (null where the row was never scored). A row that sits above a better VORP
        # rank has to be able to say why.
        "effective_score": player.get("effective_score"),
        "marginal_start_factor": player.get("marginal_start_factor"),
        "bye_conflict_penalty": player.get("bye_conflict_penalty"),
    }


# What `ordering.recommendation_order` does, in its own terms. Roster need appears nowhere in
# it: an empty slot narrows the pool once every pick is committed (`candidate_pool`) and
# otherwise changes nothing, so this must not call need a tiebreaker (review 2026-12-25, 11).
_ORDER_BASIS = (
    "grab-now players (the market says they will be gone before my next pick) come first, "
    "then league value discounted for depth (the weeks he would actually start) and for bye "
    "collisions with my roster; ties go to the lower VORP rank; a kicker or defence never "
    "moves up because of another player's bench discount"
)


def build_mcp(service: CockpitService, *, auth_token: str | None = None) -> FastMCP:
    """The MCP server, bound to an already-warmed service."""
    auth = (
        StaticTokenVerifier(tokens={auth_token: {"client_id": "audible", "scopes": []}})
        if auth_token else None
    )
    mcp: FastMCP = FastMCP(name="audible", auth=auth)
    # The league's own positions and flex slots, so the parameter says what THIS league takes.
    position_help = (
        _position_help(service.config)
        + ". Any case; D/ST, DST and Defense mean DEF, PK means K; a flex slot returns the "
          "positions it takes. Anything else returns no players and a note."
    )

    def state() -> dict[str, Any]:
        return build_state(service)

    # -- clock ------------------------------------------------------------------
    @mcp.tool
    def draft_status() -> dict[str, Any]:
        """Where the draft stands right now: whose pick it is, how many picks until mine, and
        how fresh the data is. Call this first in any conversation about the live draft, and
        again whenever more than a few picks may have passed."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        clock, roster = s["clock"], s["roster"]
        return {
            "current_pick": clock["current_pick"],
            "round": clock["round"],
            "on_the_clock_slot": clock["slot_on_clock"],
            "my_slot": clock["my_slot"],
            "my_slot_source": clock["my_slot_source"],
            "picks_until_mine": clock["picks_until_me"],
            "i_am_on_the_clock": clock["picks_until_me"] == 0,
            "my_next_pick": clock["my_next_pick"],
            "rival_picks_before_my_next": clock["opponent_picks_until_horizon"],
            # How many picks I still hold, and how many are left over once every unfilled
            # starting slot has one reserved for it. Negative or zero means the rest of my
            # draft is committed and `recommend` stops offering bench depth.
            "my_picks_remaining": clock["my_picks_remaining"],
            "slack_picks": clock["slack_picks"],
            "draft_complete": clock["complete"],
            # The page's `draft.started` follows the platform status, which stays `pre_draft`
            # for a league mirrored by hand. Any pick, synced or by hand, means it started.
            "draft_started": s["draft"]["started"] or bool(s["recent_picks"]),
            "unfilled_starting_slots": roster["unfilled"],
            "sync": _sync(s),
        }

    # -- the board --------------------------------------------------------------
    @mcp.tool
    def best_available(
        limit: Annotated[int, Field(ge=1, le=MAX_ROWS)] = DEFAULT_ROWS,
        # `Field` as the DEFAULT, not inside `Annotated`: this module's annotations are strings
        # (`from __future__ import annotations`) and resolve against module globals, where the
        # league's `position_help` does not exist; a default is evaluated here, where it does.
        position: str | None = Field(default=None, description=position_help),
    ) -> dict[str, Any]:
        """The raw value board: the best players left, in league-value order, IGNORING what my
        roster needs. Use this to answer "who is the best player available" or to look at a
        position in isolation. For "who should I actually take", use `recommend` instead --
        this tool will happily put a fourth running back at the top."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        # Filter the FULL ranked pool, never the served slice. The slice is a global top-N by
        # value, so filtering it answers "how many LBs are in the top 60" (2) when the question
        # is "how many LBs are available" (1,136).
        view = service.view()
        rows = s["best_available"] if view is None else _full_rows(service, view, s)
        refusal: str | None = None
        if position and position.strip():
            keep, label = _position_filter(service.config, position)
            if keep is None:
                # An empty list with no note reads as "none left". A name this league cannot
                # start is a different answer and has to say so, with the ones it can.
                rows = []
                refusal = (f"{position.strip()!r} is not a position in this league. "
                           + _position_help(service.config) + ".")
            else:
                rows = [p for p in rows if p["position"] in keep]
        priced = sum(1 for p in rows if p.get("adp_known"))
        return {
            "players": [_slim(p, **_horizon(s)) for p in rows[:limit]],
            "returned": min(len(rows), limit),
            "available_matching": len(rows),
            "of_which_priced_by_market": priced,
            "note": refusal or ("Players the market does not price are still AVAILABLE; their "
                                "survival is unknown, not high." if priced < len(rows) else None),
            "sync": _sync(s),
        }

    @mcp.tool
    def recommend(
        limit: Annotated[int, Field(ge=1, le=MAX_ROWS)] = 5,
    ) -> dict[str, Any]:
        """What to actually draft at my next pick, weighing league value against my unfilled
        starting slots and against how likely each player is to survive until I pick again.
        This is the roster-aware answer and the one to use on the clock. Each row carries a
        deterministic reason; the ranking is computed in Python, not inferred here."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        clock = s["clock"]
        rivals = clock["opponent_picks_until_horizon"]
        unfilled = s["roster"]["unfilled"]
        none_left = no_pick_left(clock)
        # An unfilled starting slot is only a CONSTRAINT once every remaining pick is
        # committed to one. Before that it is a preference, and treating it as a filter is
        # how this tool recommended a D/ST in round 7: six picks in, FLEX was already filled
        # by a backup tight end, so every RB, WR and TE on the board read `fills_need: False`
        # and the best "need" left was the top defence at VORP #80 -- over a wide receiver at
        # #34. Follow that and you draft five tight ends and two defences.
        #
        # 16 rounds against 9 starting slots means 7 of my picks are bench. So: count the
        # picks I still hold, subtract the slots still empty, and only when that slack runs
        # out does need become binding. It is the same omission the replacement baseline had
        # -- modelling the starting lineup and forgetting the bench that gets drafted around it.
        pool = s["best_available"]
        slack = clock["slack_picks"]
        forced = slack is not None and slack <= 0
        # Forced: only need-fillers can be considered. Otherwise rank the whole board.
        candidates = candidate_pool(pool, slack)
        # SORT, THEN TRUNCATE. This used to slice `candidates[: limit * 3]` FIRST and sort
        # the slice, so urgency was only ever considered among players who were already
        # near the top by board value -- and a `grab_now` candidate sitting one row past
        # the cut was dropped before the thing that made him urgent was looked at. The
        # whole point of the sort is that it can promote from below the cut.
        #
        # THE SECOND KEY IS A SCALAR, AND THAT IS THE FIX. It used to be
        # `(not grab_now, vorp_rank, not fills_need)`, and `vorp_rank` is a UNIQUE integer:
        # a tiebreaker after a unique key is never compared, so roster need was computed,
        # published, and then discarded. Three separately-reported bugs were that one dead
        # key. `effective_score` -- board value, discounted by how many weeks the player
        # would actually start, less what his bye collisions cost -- composes instead of
        # queueing, and `draft/ordering.py` says how it is built.
        #
        # `grab_now` STAYS a leading key rather than being folded into the scalar. Urgency
        # already reached the ordering and was not the bug; folding it in would change its
        # behaviour, and that is a separate decision from making need and byes count.
        # `vorp_rank` remains last as a total order, so the below-replacement tail (whose
        # value clamps to zero) keeps the board's own sequence rather than an arbitrary one.
        # The one exception to the scalar, K and D/ST, is in `ordering.recommendation_order`.
        # After my last pick (the room may still be drafting) and after the draft there is
        # nothing to rank: ranking anyway produced "THIS IS MY LAST PICK" and a kicker for a
        # pick that does not exist.
        ranked = [] if none_left else ordering.recommendation_order(candidates)[:limit]

        out = []
        for p in ranked:
            row = _slim(p, **_horizon(s))
            bits = [f"VORP #{p['vorp_rank']} (consensus #{p['consensus_rank']})"]
            bits.append("fills an unfilled starting slot" if p["fills_need"]
                        else "bench depth -- fills no starting slot")
            # survival_pct is None for a player the market does not price, and formatting
            # that straight produced "None% to last the 5 rival picks" -- a number-shaped
            # non-number, in the one field the model is told to read as the reason.
            if rivals is not None:
                bits.append(
                    f"{row['survival_pct']}% to last the {rivals} rival picks before my next"
                    if row["survival_pct"] is not None
                    else f"unknown odds to last the {rivals} rival picks before my next "
                         f"(the market does not price him)"
                )
            if p["grab_now"]:
                bits.append("unlikely to survive -- take him now or lose him")
            if p["deviation"]:
                bits.append("our opportunity model disagrees sharply with consensus here")
            # The two things that move a row off plain VORP order, with their numbers; see
            # `ordering.effective_score` (value x factor - penalty).
            penalty = row["bye_conflict_penalty"]
            if isinstance(penalty, int | float) and penalty > 0:
                week = p.get("bye_week")
                bits.append(
                    f"bye collision{f' (week {week})' if week else ''} with my roster costs "
                    f"{penalty:.2f} points off his value"
                )
            factor = row["marginal_start_factor"]
            if isinstance(factor, int | float) and factor < 1.0:
                bits.append(
                    f"depth discount: counts {factor:.2f} of his value because I already "
                    f"hold more {p['position']} than I can start"
                )
            if row["effective_score"] is not None and (
                (isinstance(penalty, int | float) and penalty > 0)
                or (isinstance(factor, int | float) and factor < 1.0)
            ):
                bits.append(f"ordered by effective score {row['effective_score']:.2f}")
            row["reason"] = "; ".join(bits)
            out.append(row)

        # -- Tasks 3-5: opportunity cost, alongside the value ranking, never inside it ----
        # `the_call` reads the SAME frozen rows `out` was built from, after they are built.
        # It cannot reorder the board; it selects from it and says why.
        needs = roster_needs(s["roster"]["slots"], service.config.slot_eligibility)
        entries = getattr(service.board, "entries", []) if service.board else []
        taken = service.session.taken_ids()
        available = [e for e in entries if e.player_id not in taken]
        # The same candidates this tool just sorted, with the fields that sort reads.
        # `_slim` is the trimmed player payload: it lacks some and renames `fills_need`.
        call = the_call(
            [
                _slim(p, **_horizon(s)) | {
                    "vorp": p.get("vorp"),
                    "fills_need": p["fills_need"],
                    "effective_score": p.get("effective_score"),
                    "marginal_start_factor": p.get("marginal_start_factor"),
                    "bye_conflict_penalty": p.get("bye_conflict_penalty"),
                }
                for p in candidates
            ],
            next_pick=_next_pick(s), last_pick=is_last_pick(clock),
            no_pick_left=none_left,
            needs=needs, available_entries=available,
        )

        if none_left:
            return {
                "the_call": call,
                "run": detect_run(s["recent_picks"]),
                "recommendations": [],
                "message": NO_PICK_LEFT,
                "unfilled_starting_slots": unfilled,
                "starters_complete": s["roster"]["starters_complete"],
                "picks_until_mine": clock["picks_until_me"],
                "rival_picks_before_my_next": rivals,
                "my_picks_remaining": 0,
                "slack_picks": slack,
                # True only when the clock is complete: after my last pick the room may
                # still be drafting.
                "draft_complete": clock["complete"],
                "basis": NO_PICK_LEFT,
                "sync": _sync(s),
            }

        return {
            "the_call": call,
            "run": detect_run(s["recent_picks"]),
            "recommendations": out,
            "unfilled_starting_slots": unfilled,
            "starters_complete": s["roster"]["starters_complete"],
            "picks_until_mine": clock["picks_until_me"],
            "rival_picks_before_my_next": rivals,
            "my_picks_remaining": clock["my_picks_remaining"],
            "slack_picks": slack,
            "basis": (
                "every remaining pick is committed to an unfilled starting slot, so only "
                "players who fill one are considered; " + _ORDER_BASIS
                if forced else
                "there are still more picks than empty slots, so roster need neither filters "
                "nor reorders; " + _ORDER_BASIS
            ),
            "sync": _sync(s),
        }

    @mcp.tool
    def player_lookup(name: str) -> dict[str, Any]:
        """Everything known about one player by name (partial matches allowed; a suffix such as
        Jr. or III, accents, periods and spacing do not matter; a defence by city, nickname or
        code): all three ranks, survival, flags, and whether he is still available. Players
        already drafted that fit the name come back in `already_drafted` with their pick
        number, also when an available player of the same name fits."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        if not _stem(name):
            return {
                "found": False,
                "already_drafted": [],
                "message": "Give a player name to look up; nothing was typed.",
                "sync": _sync(s),
            }
        view = service.view()  # search the full pool, not the served slice
        pool = s["best_available"] if view is None else _full_rows(service, view, s)
        hits = _match_names(name, pool)
        # Every pick made, not the page's 12-row feed: from pick 13 on "drafted" and "was
        # never on the board" were the same answer. Searched even when someone available fits,
        # or the star who went at pick 3 is answered with his scrub namesake.
        gone = _match_names(name, _drafted_rows(service))
        drafted = [_drafted_view(r) for r in gone[:5]]
        if not hits:
            return {
                "found": False,
                "already_drafted": drafted,
                **({"already_drafted_total": len(gone)} if len(gone) > 5 else {}),
                "message": (
                    f"No available player matches {name!r}. He has already been drafted."
                    if gone else
                    f"{name!r} matched nobody on the board or among the picks made -- check "
                    "the spelling."
                ),
                "sync": _sync(s),
            }
        out: dict[str, Any] = {
            "found": True,
            "matches": [_slim(p, **_horizon(s)) for p in hits[:5]],
            "already_drafted": drafted,
        }
        if len(hits) > 5:
            out["total_matches"] = len(hits)
        if len(gone) > 5:
            out["already_drafted_total"] = len(gone)
        if gone:
            out["note"] = (
                "A player of this name was also DRAFTED: "
                + "; ".join(f"{d['name']} ({d['position']}) at pick {d['pick_no']}"
                            for d in drafted)
                + ". The matches above are the ones still available."
            )
        out["sync"] = _sync(s)
        return out

    @mcp.tool
    def compare(names: Annotated[list[str], Field(min_length=2, max_length=5)]) -> dict[str, Any]:
        """Put 2-5 available players side by side on the same axes, so the tradeoff between
        them is explicit rather than inferred from separate lookups. A name that fits several
        players takes the first and says which others fit (`chosen_among`); a player named
        twice comes back once; one already drafted is listed under `drafted`."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        if any(not _stem(n) for n in names):
            return {
                "players": [],
                "not_available": [],
                "message": "Every name must be a player name; an empty one was given, so "
                           "nothing was compared.",
                "sync": _sync(s),
            }
        view = service.view()  # full pool, so a deep player is comparable
        pool = s["best_available"] if view is None else _full_rows(service, view, s)
        drafted_pool = _drafted_rows(service)
        found: list[dict[str, Any]] = []
        missing: list[str] = []
        drafted_out: list[dict[str, Any]] = []
        chosen_among: list[dict[str, Any]] = []
        notes: list[str] = []
        seen: set[str] = set()
        for n in names:
            fits = _match_names(n, pool)
            gone = _match_names(n, drafted_pool)
            if not fits:
                missing.append(n)
                if gone:
                    drafted_out.append({"asked": n, **_drafted_view(gone[0])})
                continue
            hit = fits[0]
            if len(fits) > 1 or gone:
                chosen_among.append({
                    "asked": n,
                    "chosen": _who(hit),
                    "others": [_who(p) for p in fits[1:6]],
                    **({"others_total": len(fits) - 1} if len(fits) > 6 else {}),
                    "also_drafted": [_drafted_view(r) for r in gone[:5]],
                })
            if hit["id"] in seen:
                notes.append(f"{n!r} is {hit['name']} ({hit['id']}), who was already named; "
                             "he is listed once.")
                continue
            seen.add(hit["id"])
            found.append(_slim(hit, **_horizon(s)))
        return {
            "players": found,
            "not_available": missing,
            "drafted": drafted_out,
            "chosen_among": chosen_among,
            "notes": notes,
            "axes": ["consensus_rank", "vorp_rank", "opportunity_rank", "survival_pct",
                     "fills_a_need"],
            "sync": _sync(s),
        }

    # -- context ----------------------------------------------------------------
    @mcp.tool
    def my_roster() -> dict[str, Any]:
        """My team so far: every starting slot, who fills it, and what is still open."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        r = s["roster"]
        return {
            "slots": r["slots"],
            "unfilled": r["unfilled"],
            "starters_complete": r["starters_complete"],
            "sync": _sync(s),
        }

    @mcp.tool
    def recent_picks(
        limit: Annotated[int, Field(ge=1, le=30)] = 12,
    ) -> dict[str, Any]:
        """The last N picks plus positional run detection -- what the room is doing right now.
        A run means the position is drying up faster than ADP implies."""
        s = state()
        if not s.get("board_ready"):
            return _not_ready(s)
        return {
            # From every pick made, not the page's 12 rows: `limit` up to 30 means 30.
            "picks": [
                {k: r[k] for k in ("pick_no", "name", "position", "team", "slot", "mine")}
                for r in reversed(_all_picks(service)[-limit:])
            ],
            "position_counts_last_10": s["counts_last10"],
            "runs": s["runs"],
            # `recommend.run` counts by another rule and window; each says its own.
            "runs_rule": RUNS_RULE,
            "tier_cliffs": s["cliffs"],
            "sync": _sync(s),
        }

    # -- local availability override --------------------------------------------
    @mcp.tool
    def mark_taken(player_id: str, off_board: bool = False) -> dict[str, Any]:
        """Mark a player unavailable in MY LOCAL board only -- nothing is ever written to
        Sleeper or ESPN. This is the fallback when live sync lags or for a league with no
        sync at all. Idempotent, and `undo_taken` fully reverses it. Takes the player `id`
        from any board tool, not a name; an id that is not on the board is refused and
        nothing is recorded. Set `off_board` ONLY when the room drafted a player who is not
        on the board at all (a name no board tool returns): the text given is then recorded
        as that pick so the clock still moves."""
        text = player_id.strip()
        refusal = None if off_board and text else unknown_id_message(service, text)
        if off_board and not text:
            refusal = "an empty id is not a player, so nothing was recorded."
        on_board = (
            service.board is not None
            and text in {e.player_id for e in service.board.entries}
        )
        changed = False if refusal else service.mark_taken(text)
        if refusal:
            note = refusal
        elif changed:
            note = ("recorded as an off-board pick (not on the board); the clock moved"
                    if off_board and not on_board and service.board is not None
                    else "marked unavailable locally")
        else:
            note = _unchanged_note(service, text)
        s = state()
        return {
            "player_id": text,
            "changed": changed,
            "note": note,
            "manual_picks_entered": len(service.session.manual_picks),
            "sync": _sync(s),
        }

    @mcp.tool
    def undo_taken(player_id: str | None = None) -> dict[str, Any]:
        """Reverse a `mark_taken`. With no id, reverses the most recent one."""
        undone = service.undo_taken(player_id)
        s = state()
        if undone is not None:
            note = f"{undone} is available again"
        elif player_id is None:
            note = "nothing to undo"
        else:
            marked = [p.player_id for p in service.session.manual_picks]
            note = (f"{player_id!r} was not marked by hand, so there is nothing to undo."
                    + (f" Marked by hand: {', '.join(marked)}." if marked else
                       " Nothing is marked by hand."))
        return {
            "undone": undone,
            "note": note,
            "manual_picks_entered": len(service.session.manual_picks),
            "sync": _sync(s),
        }

    return mcp


__all__ = ["build_mcp"]


# Kept narrow on purpose: the tool surface is the API, and every extra tool is one more thing
# for a model to pick wrongly at pick 47 with forty seconds on the clock.
ToolName = Literal[
    "draft_status", "best_available", "recommend", "my_roster",
    "player_lookup", "compare", "recent_picks", "mark_taken", "undo_taken",
]
