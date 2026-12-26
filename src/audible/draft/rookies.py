"""Rookie path (Addendum 01, C).

Rookies have no nflverse usage history, so they can't get an opportunity xFP -- but they
must never fall to null/replacement (a first-round RB at replacement is a board-breaking
bug). They're anchored on the consensus projection (which is rookie-aware) and tilted by
**NFL draft capital**, the best year-one predictor of role. The offense/IDP branch is a
label here (both resolve to consensus * draft-capital tilt); a fitted draft-capital->xFP
and a projected-snap->tackle model are deliberately deferred rather than faked.

The in-season crossover (``opportunity_weight``) is defined now but dormant at the draft
(games_played == 0): as snaps accrue, value shifts continuously from this prior to
observed opportunity so a rookie's number doesn't lurch the week the model flips.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from ..adapters.sleeper import POSITION_TO_BUCKET
from ..crosswalk import clean_id

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def normalize_name(name: str | None) -> str:
    """A join key for a person's name: lower case, accents folded, suffixes and punctuation gone.

    An accented letter is folded to its plain one (`José` -> `jose`), not deleted, so one man
    spelled with and without the accent in two sources gets one key. A hyphen or apostrophe is
    deleted, not spaced (`De-Von` and `DeVon` match). The ESPN pick bridge (`espn_ids`) keys on
    this too.
    """
    if not name:
        return ""
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch)
    )
    cleaned = re.sub(r"[^a-z\s]", "", folded.lower())
    parts = [p for p in cleaned.split() if p not in _SUFFIXES]
    return " ".join(parts)


# The position GROUP a name join compares: Sleeper's own bucket for a position, plus the draft
# table's `SAF` (safety), which Sleeper writes `S`/`SS`/`FS`. Anything else (an offensive
# lineman, a punter) is its own group and matches no fantasy position.
_DRAFT_EXTRA = {"SAF": "DB"}


def position_group(position: str | None) -> str:
    """The group a draft-table position or a board position falls in (see above)."""
    pos = (position or "").strip().upper()
    return _DRAFT_EXTRA.get(pos) or POSITION_TO_BUCKET.get(pos, pos)


NameKey = tuple[str, str]  # (normalized name, position group)


def name_key(name: str | None, position: str | None) -> NameKey | None:
    """The key a rookie is joined to the draft class by, or None without a name."""
    normalized = normalize_name(name)
    return (normalized, position_group(position)) if normalized else None


@dataclass(frozen=True, slots=True)
class DraftCapital:
    round: int
    pick: int
    position: str
    team: str


def load_draft_capital(
    season: int,
) -> tuple[dict[str, DraftCapital], dict[NameKey, DraftCapital]]:
    """Return (by gsis_id, by (normalized name, position group)) lookups for a draft class.

    The gsis lookup is the join. The name lookup is the fallback for a fresh class whose ids
    are not filled in yet, and it holds only a (name, group) that occurs ONCE in the class:
    two draftees of one name in one group have no right answer, so neither is in it. (The
    board side of the same rule -- once among its rookies -- is in `board.py`.)
    """
    from ..adapters.nflverse import draft_picks_frame

    df = draft_picks_frame([season])
    by_gsis: dict[str, DraftCapital] = {}
    by_name: dict[NameKey, DraftCapital] = {}
    repeated: set[NameKey] = set()
    for row in df.select(
        ["round", "pick", "position", "team", "gsis_id", "pfr_player_name"]
    ).iter_rows(named=True):
        if row["round"] is None or row["pick"] is None:
            continue
        capital = DraftCapital(
            int(row["round"]), int(row["pick"]),
            str(row["position"] or ""), str(row["team"] or ""),
        )
        gsis = clean_id(row["gsis_id"])
        if gsis is not None:
            by_gsis[gsis] = capital
        key = name_key(row["pfr_player_name"], row["position"])
        if key is not None:
            if key in by_name:
                repeated.add(key)
            by_name[key] = capital
    for key in repeated:
        del by_name[key]
    return by_gsis, by_name


# ~262 picks in a 7-round draft; map overall pick -> bounded tilt on the consensus anchor.
_LAST_PICK = 262


def draft_capital_factor(capital: DraftCapital | None, bound: float = 0.15) -> float:
    """Monotonic prior: pick 1 -> 1+bound, mid-draft -> ~1.0, late Day 3 -> 1-bound.

    A transparent heuristic tilt (not a fitted projection): early capital earns role,
    Day 3 rarely does in year one. Bounded so it nudges, never invents.

    NOT APPLIED TO THE BOARD, deliberately. Measurement on the 2026 class showed consensus
    already prices draft capital (mean consensus by round 125.8 / 58.8 / 38.0 / 22.5 / 15.0 /
    12.2 / 4.3; Spearman(pick, consensus) = -0.424), so multiplying by this counted the same
    signal twice. Kept because the shape is right and a future projection source that is *not*
    rookie-aware would need it -- but anything wiring it back in must first show that its
    projections do not already encode capital.
    """
    if capital is None:
        return 1.0
    pick = min(max(capital.pick, 1), _LAST_PICK)
    progress = (pick - 1) / (_LAST_PICK - 1)
    return (1.0 + bound) - 2.0 * bound * progress


def opportunity_weight(games_played: int, full_by: int = 5) -> float:
    """Crossover weight on observed opportunity vs the rookie prior (dormant at the draft).

    0 games -> 0.0 (pure prior); reaches 1.0 (observed-dominant) by ``full_by`` games.
    """
    if games_played <= 0:
        return 0.0
    return min(1.0, games_played / full_by)
