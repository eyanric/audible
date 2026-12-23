# pyright: strict
"""The waiver card: what Eric is shown, and the store that remembers what he was last shown.

Pitch ``docs/pitches/waiver-claims.md`` (job 4a). :func:`render` is pure text over a
``ChainPlan`` and its ``ChainInputs``; it computes no points (the chain did, in integer
hundredths) and formats them to one decimal. :class:`CardStore` is the one state file the card
needs, safe across the pass thread and the filing thread of the one service process.

The relay's card contract (Haven haven-notify) is why the limits are what they are: a title cut
at 200, a body at 3500 (shown as an embed), a select of 1 to 25 options whose values match
``^[A-Za-z0-9_.-]{1,32}$``, 1 to 5 buttons, and a ``ref`` matching ``^[A-Za-z0-9_-]{1,64}$``.
Options cannot change after posting: a changed chain is a NEW card under a new ref.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..adapters.espn import POSITION_ID_TO_BUCKET, Headline
from .chain import ChainLink, ChainPlan
from .waiver_inputs import ChainInputs

TITLE_MAX = 200
BODY_MAX = 3500
PLACEHOLDER = "Pick the player to drop"
LABEL_MAX = 80
DESCRIPTION_MAX = 100
LEFT_OUT_MAX = 5
# A free-text field from ESPN is cut so one long headline cannot push the decision lines out.
TEXT_MAX = 200
APPROVE = "approve"
DENY = "deny"

REF_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
VALUE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")


# --- the snapshot: what Eric was last shown -------------------------------------------------


@dataclass(frozen=True, slots=True)
class SnapshotLink:
    add_id: int
    name: str
    position: str
    gain: int  # hundredths
    cutoff_ms: int | None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """The chain as shown, small enough to keep in the store so it survives a restart."""

    drop_id: int
    drop_name: str
    links: tuple[SnapshotLink, ...]
    cutoff_ms: int | None  # the earliest link cutoff

    def to_json(self) -> dict[str, Any]:
        return {
            "drop_id": self.drop_id,
            "drop_name": self.drop_name,
            "cutoff_ms": self.cutoff_ms,
            "links": [
                {"add_id": k.add_id, "name": k.name, "position": k.position, "gain": k.gain,
                 "cutoff_ms": k.cutoff_ms}
                for k in self.links
            ],
        }

    @classmethod
    def from_json(cls, raw: object) -> Snapshot:
        data = _obj(raw, "snapshot")
        return cls(
            drop_id=_int(data, "drop_id"),
            drop_name=str(data["drop_name"]),
            cutoff_ms=_opt_int(data.get("cutoff_ms")),
            links=tuple(
                SnapshotLink(
                    add_id=_int(k, "add_id"),
                    name=str(k["name"]),
                    position=str(k["position"]),
                    gain=_int(k, "gain"),
                    cutoff_ms=_opt_int(k.get("cutoff_ms")),
                )
                for k in (_obj(x, "snapshot link") for x in _list(data.get("links")))
            ),
        )


def position_name(position_id: int) -> str:
    return POSITION_ID_TO_BUCKET.get(position_id, str(position_id))


def snapshot_of(plan: ChainPlan) -> Snapshot | None:
    """What a card for *plan* shows, or None when the plan has no drop or no links."""
    if plan.drop is None or not plan.links:
        return None
    return Snapshot(
        drop_id=plan.drop.player_id,
        drop_name=plan.drop.name,
        links=tuple(
            SnapshotLink(k.add_id, k.name, position_name(k.position_id), k.gain, k.cutoff_ms)
            for k in plan.links
        ),
        cutoff_ms=plan.cutoff_ms,
    )


# --- the card text --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SelectOption:
    label: str
    value: str
    description: str
    default: bool = False


@dataclass(frozen=True, slots=True)
class Button:
    label: str
    value: str


@dataclass(frozen=True, slots=True)
class CardText:
    title: str
    body: str
    placeholder: str
    select: tuple[SelectOption, ...]
    buttons: tuple[Button, ...]

    def to_prompt(self, *, ref: str, callback: str, channel: str = "alerts") -> dict[str, Any]:
        """The JSON the relay's ``/prompt`` takes for this card."""
        return {
            "kind": "card",
            "channel": channel,
            "title": self.title[:TITLE_MAX],
            "body": self.body[:BODY_MAX],
            "select": {
                "placeholder": self.placeholder[:150],
                "options": [
                    {"label": o.label, "value": o.value, "description": o.description,
                     **({"default": True} if o.default else {})}
                    for o in self.select
                ],
            },
            "options": [{"label": b.label, "value": b.value} for b in self.buttons],
            "ref": ref,
            "callback": callback,
        }


def _eastern() -> tzinfo | None:
    try:
        return ZoneInfo("America/New_York")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return None


def format_time(ms: int) -> str:
    """``Wed 1:00 AM EST`` in New York time; ``06:00 UTC`` when the zone database is missing
    (a time is never labelled EST unless it was converted to it)."""
    moment = datetime.fromtimestamp(ms / 1000, UTC)
    zone = _eastern()
    if zone is None:
        return f"{moment:%H:%M} UTC"
    local = moment.astimezone(zone)
    hour = local.hour % 12 or 12
    return f"{local:%a} {hour}:{local:%M} {'AM' if local.hour < 12 else 'PM'} {local:%Z}"


def _age(published_ms: int | None, now_ms: int) -> str | None:
    if published_ms is None or published_ms > now_ms:
        return None
    minutes = (now_ms - published_ms) // 60_000
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 24 * 60:
        return f"{minutes // 60}h"
    return f"{minutes // (24 * 60)}d"


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _points(hundredths: int) -> str:
    return f"{hundredths / 100:.1f}"


def _signed(hundredths: int) -> str:
    return f"{hundredths / 100:+.1f}"


def _percent(chance: float) -> str:
    return f"{chance * 100:.0f}%"


def _news_line(headline: Headline | None, now_ms: int) -> str | None:
    if headline is None:
        return None
    age = _age(headline.published_ms, now_ms)
    text = _cut(headline.text, TEXT_MAX)
    return f"   news: {text} ({age} ago)" if age is not None else f"   news: {text}"


# A line the body can lose, cheapest first, when it would run past BODY_MAX.
_KEEP, _DETAIL, _LEFT_OUT = 2, 1, 0


def _fit(lines: Sequence[tuple[int, str]], limit: int) -> str:
    """Join *lines*, dropping whole lines (left-out first, then news and role, latest first)
    until the text fits; the decision lines are the last to go."""
    kept = list(lines)
    for priority in (_LEFT_OUT, _DETAIL, _KEEP):
        while len("\n".join(t for _, t in kept)) > limit:
            victims = [i for i, (p, _) in enumerate(kept) if p == priority]
            if not victims:
                break
            del kept[victims[-1]]
    return "\n".join(t for _, t in kept)


def _link_lines(
    n: int, link: ChainLink, drop_name: str, inputs: ChainInputs
) -> list[tuple[int, str]]:
    head = (
        f"{n}. Add {_cut(link.name, LABEL_MAX)} ({position_name(link.position_id)}): "
        f"+{_points(link.gain)} over {_cut(drop_name, LABEL_MAX)}"
    )
    if link.starter is not None:
        head += (
            f"; vs your starter {_cut(link.starter.starter_name, LABEL_MAX)} "
            f"{_signed(link.starter.difference)}"
        )
    head += f"; {_percent(link.gone_chance)} likely gone first"
    lines = [(_KEEP, head)]
    news = _news_line(inputs.headlines.get(link.add_id), inputs.built_ms)
    if news is not None:
        lines.append((_DETAIL, news))
    if link.factor_reason:
        lines.append((_DETAIL, f"   role: {_cut(link.factor_reason, TEXT_MAX)}"))
    return lines


def render(
    plan: ChainPlan,
    inputs: ChainInputs,
    *,
    league_name: str,
    previous: Snapshot | None = None,
) -> CardText | None:
    """The card for *plan*, or None when there is nothing to ask: no links, or a link with no
    waiver date (``plan.cutoff_ms`` is None: Eric could not be given a time to decide by).

    *previous* is the chain Eric was last shown (the store's :class:`Snapshot`); the adds that
    were in it and are not now get a ``Left out`` line, at most five.
    """
    if plan.drop is None or not plan.links or plan.cutoff_ms is None:
        return None
    lines: list[tuple[int, str]] = []
    for n, link in enumerate(plan.links, start=1):
        lines.extend(_link_lines(n, link, plan.drop.name, inputs))
    lines.append((_KEEP, f"Drop: {_cut(plan.drop.name, LABEL_MAX)} (pick another below)"))
    lines.append((_KEEP, f"Chance one lands: {_percent(plan.land_chance)}"))
    lines.append((_KEEP, f"Decide by {format_time(plan.cutoff_ms)}; no answer = nothing filed"))
    if previous is not None:
        now = {k.add_id for k in plan.links}
        reasons = {x.player_id: x.reason for x in plan.left_out}
        gone = [k for k in previous.links if k.add_id not in now][:LEFT_OUT_MAX]
        for k in gone:
            reason = reasons.get(k.add_id, "no longer qualifies")
            lines.append((_LEFT_OUT, f"Left out: {_cut(k.name, LABEL_MAX)}: {_cut(reason, 100)}"))
    options = tuple(
        SelectOption(
            label=_cut(f"{e.name} ({position_name(e.position_id)}) {(e.projection or 0.0):.1f}",
                       LABEL_MAX),
            value=str(e.player_id),
            description=f"bench, {(e.projection or 0.0):.1f} pts",
            default=e.player_id == plan.drop.player_id,
        )
        for e in plan.droppables
    )
    return CardText(
        title=_cut(f"Waiver claims, {league_name}, week {inputs.week}", TITLE_MAX),
        body=_fit(lines, BODY_MAX),
        placeholder=PLACEHOLDER,
        select=options,
        buttons=(Button("Approve", APPROVE), Button("Deny", DENY)),
    )


def make_ref(league: str, week: int, seq: int, now_ms: int) -> str:
    """``<league>-w<week>-<seq>-<epoch minutes>`` made safe for the relay's ``ref`` pattern."""
    ref = re.sub(r"[^A-Za-z0-9_-]", "_", f"{league}-w{week}-{seq}-{now_ms // 60_000}")
    if not REF_PATTERN.match(ref):
        raise ValueError(f"ref {ref!r} does not fit the relay's pattern")
    return ref


# --- the store ------------------------------------------------------------------------------

POSTING, OPEN, APPROVED, FILING, FILED = "posting", "open", "approved", "filing", "filed"
FAILED, DENIED, EXPIRED, REPLACED = "failed", "denied", "expired", "replaced"
STATES = frozenset(
    {POSTING, OPEN, APPROVED, FILING, FILED, FAILED, DENIED, EXPIRED, REPLACED}
)
TRANSITIONS: dict[str, frozenset[str]] = {
    POSTING: frozenset({OPEN, FAILED, EXPIRED, REPLACED}),
    OPEN: frozenset({APPROVED, DENIED, EXPIRED, REPLACED, FAILED}),
    APPROVED: frozenset({FILING, FAILED}),
    FILING: frozenset({FILED, FAILED}),
}
# One lock for every load-modify-save of any store in this process: the service runs a pass
# thread and a filing thread, and each re-reads the file under it.
STORE_LOCK = threading.RLock()
VERSION = 1


class CardStoreError(RuntimeError):
    """waiver-cards.json exists and cannot be read. The caller stops: an empty store could post
    a second card for a chain Eric has already answered."""


class IllegalTransition(ValueError):
    """A state change the card's life does not allow (for example ``filed`` to ``open``)."""


@dataclass(frozen=True, slots=True)
class CardRecord:
    league: str
    week: int
    ref: str
    seq: int
    state: str
    drop_id: int  # the drop Eric last picked (the relay's stored pick)
    snapshot: Snapshot | None  # what he was last SHOWN
    posted_ms: int | None = None
    answered_ms: int | None = None
    filed_ids: tuple[str, ...] = ()  # ESPN ids of the claims filed for this card
    logged_ids: tuple[str, ...] = ()  # of those, the ones whose outcome is already logged
    status_text: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "league": self.league, "week": self.week, "ref": self.ref, "seq": self.seq,
            "state": self.state, "drop_id": self.drop_id,
            "snapshot": self.snapshot.to_json() if self.snapshot is not None else None,
            "posted_ms": self.posted_ms, "answered_ms": self.answered_ms,
            "filed_ids": list(self.filed_ids), "logged_ids": list(self.logged_ids),
            "status_text": self.status_text,
        }

    @classmethod
    def from_json(cls, raw: object) -> CardRecord:
        data = _obj(raw, "card")
        snap = data.get("snapshot")
        state = str(data["state"])
        if state not in STATES:
            raise ValueError(f"unknown state {state!r}")
        status = data.get("status_text")
        return cls(
            league=str(data["league"]),
            week=_int(data, "week"),
            ref=str(data["ref"]),
            seq=_int(data, "seq"),
            state=state,
            drop_id=_int(data, "drop_id"),
            snapshot=Snapshot.from_json(snap) if snap is not None else None,
            posted_ms=_opt_int(data.get("posted_ms")),
            answered_ms=_opt_int(data.get("answered_ms")),
            filed_ids=tuple(str(x) for x in _list(data.get("filed_ids"))),
            logged_ids=tuple(str(x) for x in _list(data.get("logged_ids"))),
            status_text=str(status) if status is not None else None,
        )


# The fields update() and transition() may set (never ``state`` through update).
_FIELDS = frozenset(
    {"drop_id", "snapshot", "posted_ms", "answered_ms", "filed_ids", "logged_ids", "status_text"}
)


def _obj(raw: object, what: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"{what} is not an object")
    return cast("dict[str, Any]", raw)


def _list(raw: object) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("not a list")
    return cast("list[Any]", raw)


def _opt_int(raw: object) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"not an integer: {raw!r}")
    return raw


def _int(data: Mapping[str, Any], key: str) -> int:
    value = _opt_int(data.get(key))
    if value is None:
        raise ValueError(f"{key} is missing")
    return value


@dataclass
class CardStore:
    """``<state-dir>/waiver-cards.json``. Every method re-reads the file under ``STORE_LOCK``,
    so two threads (or two store objects) never lose each other's records."""

    path: Path

    @classmethod
    def in_dir(cls, state_dir: Path) -> CardStore:
        return cls(state_dir / "waiver-cards.json")

    # -- file -------------------------------------------------------------------------------
    def _load(self) -> list[CardRecord]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise CardStoreError(f"waiver-cards.json cannot be read: {exc!r}") from exc
        try:
            raw: object = json.loads(text)
            doc = _obj(raw, "waiver-cards.json")
            if doc.get("version") != VERSION:
                raise ValueError(f"unknown version {doc.get('version')!r}")
            return [CardRecord.from_json(r) for r in _list(doc.get("cards"))]
        except (ValueError, KeyError, TypeError) as exc:
            raise CardStoreError(f"waiver-cards.json is unreadable: {exc!r}") from exc

    def _save(self, records: Sequence[CardRecord]) -> None:
        """Atomic and durable: a temp file named with the pid AND the thread, fsync, replace."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with tmp.open("w", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {"version": VERSION, "cards": [r.to_json() for r in records]},
                        indent=1, sort_keys=True,
                    )
                )
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    # -- reads ------------------------------------------------------------------------------
    def records(self, league: str | None = None, week: int | None = None) -> list[CardRecord]:
        with STORE_LOCK:
            return [
                r for r in self._load()
                if (league is None or r.league == league) and (week is None or r.week == week)
            ]

    def get(self, ref: str) -> CardRecord | None:
        with STORE_LOCK:
            return next((r for r in self._load() if r.ref == ref), None)

    def current(self, league: str, week: int) -> CardRecord | None:
        """The newest card (highest seq) for this league and week."""
        with STORE_LOCK:
            rows = [r for r in self._load() if r.league == league and r.week == week]
        return max(rows, key=lambda r: r.seq) if rows else None

    def next_seq(self, league: str, week: int) -> int:
        with STORE_LOCK:
            rows = [r.seq for r in self._load() if r.league == league and r.week == week]
        return max(rows, default=0) + 1

    # -- writes -----------------------------------------------------------------------------
    def create(
        self, league: str, week: int, ref: str, seq: int, snapshot: Snapshot
    ) -> CardRecord:
        """Record a card as ``posting``, on disk BEFORE it is posted: a crash after the POST
        then leaves a record, never a card nobody remembers."""
        record = CardRecord(
            league=league, week=week, ref=ref, seq=seq, state=POSTING,
            drop_id=snapshot.drop_id, snapshot=snapshot,
        )
        with STORE_LOCK:
            rows = self._load()
            if any(r.ref == ref for r in rows):
                raise ValueError(f"card {ref} already exists")
            rows.append(record)
            self._save(rows)
        return record

    def _change(self, ref: str, new_state: str | None, fields: Mapping[str, Any]) -> CardRecord:
        unknown = set(fields) - _FIELDS
        if unknown:
            raise ValueError(f"cannot set {sorted(unknown)}")
        with STORE_LOCK:
            rows = self._load()
            index = next((i for i, r in enumerate(rows) if r.ref == ref), None)
            if index is None:
                raise KeyError(ref)
            old = rows[index]
            changes: dict[str, Any] = {
                k: (tuple(str(x) for x in v) if k in ("filed_ids", "logged_ids") else v)
                for k, v in fields.items()
            }
            if new_state is not None:
                if new_state not in TRANSITIONS.get(old.state, frozenset()):
                    raise IllegalTransition(f"card {ref}: {old.state} -> {new_state}")
                changes["state"] = new_state
            rows[index] = replace(old, **changes)
            self._save(rows)
            return rows[index]

    def update(self, ref: str, **fields: Any) -> CardRecord:
        """Set fields (claim ids, status text, times) without changing the state."""
        return self._change(ref, None, fields)

    def set_shown(self, ref: str, snapshot: Snapshot) -> CardRecord:
        """What Eric was last shown: the drop and the links, saved together in one write."""
        return self._change(ref, None, {"drop_id": snapshot.drop_id, "snapshot": snapshot})

    def transition(self, ref: str, new_state: str, **fields: Any) -> CardRecord:
        """Move a card to *new_state*, refusing any move the card's life does not allow."""
        return self._change(ref, new_state, fields)
