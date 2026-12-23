"""The waiver service (job 4b): cards, the callback, filing and read-back, restart.

Offline. ESPN, the relay and the notify endpoint are fakes that record every request and fail
the test on any they do not expect; the clock is injected. The scenario is job 4a's fixture
league (``fixtures/autopilot/waiver_service``): Eric is team 1, week 17, the best drop is Ben
Benchrb (203) for the chain Adam Add (9101) then Bob Back (9102), cutoff 13 h after NOW.
"""

from __future__ import annotations

import copy
import inspect
import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from autopilot_fakes import S2_A, SWID_A, SWID_B
from fastapi.testclient import TestClient

from audible.adapters.espn import (
    FreeAgentPool,
    LeagueWeek,
    ProSchedule,
    RosterEntry,
    Transaction,
    TransactionItem,
    parse_all_rosters,
    parse_free_agents,
    parse_league_week,
    parse_roster_entries,
    parse_transactions,
)
from audible.autopilot import cli
from audible.autopilot import waiver_service as ws
from audible.autopilot.news_factor import DepthRow
from audible.autopilot.run import READBACK_ATTEMPTS, READBACK_INTERVAL_S
from audible.autopilot.waiver_card import (
    APPROVED,
    DENIED,
    EXPIRED,
    FAILED,
    FILED,
    FILING,
    OPEN,
    POSTING,
    REPLACED,
    CardRecord,
    CardStore,
    Snapshot,
    SnapshotLink,
)
from audible.autopilot.waiver_run import ClaimBook
from audible.config import load_all_leagues

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "autopilot" / "waiver_service"
HOUR = 3_600_000
DAY = 24 * HOUR
NOW = 1798563600000  # Tue 2026-12-29 17:00Z; the fixtures are built around it
WEEK = 17
ME = 1
DROP, DROP2, WR_DROP = 203, 204, 304
ADD1, ADD2 = 9101, 9102
PROCESS = 1798617600000  # the fixture adds' waiverProcessDate, NOW + 15 h
CUTOFF = PROCESS - 2 * HOUR  # NOW + 13 h
DAVIS, GREEN = "espn_davis_drive", "espn_green_hope"
PROMPT = "http://haven-notify.haven-notify.svc.cluster.local:8081/prompt"
CALLBACK = "http://audible-waivers.audible.svc.cluster.local/answer"
NOTIFY_URL = "https://relay.invalid/audible"


def fx(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


# --- fakes ----------------------------------------------------------------------------------


class Clock:
    def __init__(self, ms: int = NOW) -> None:
        self.ms = ms

    def __call__(self) -> int:
        return self.ms


class FakeEspn:
    """An ESPN adapter over the fixtures that records every call. ``frozen`` fails every call."""

    def __init__(self, swid: str = SWID_A) -> None:
        self.swid = swid
        self.week_payload: dict[str, Any] = json.loads(
            json.dumps(fx("league_week.json")).replace(SWID_A, swid)
        )
        self.fa_payload: dict[str, Any] = fx("free_agents.json")
        self.roster_payload: dict[str, Any] = fx("mroster.json")
        self.pool: list[dict[str, Any]] = fx("pool.json")["players"]
        self.base_txs = parse_transactions(fx("mtransactions2.json"))
        self.kickoff_ms = NOW + 5 * DAY
        self.kick_override: dict[int, int] = {}
        self.lock = threading.Lock()
        self.calls: list[str] = []
        self.unexpected: list[str] = []
        self.frozen = False
        self.posts: list[tuple[int, int, int]] = []  # (week, add, drop)
        self.created: list[Transaction] = []
        self.next_id = 1
        self.claim_mode = "ok"  # ok | no_id | http_500 | raise
        self.listing = "ok"  # ok | hidden | wrong_drop | cancel | executed
        # PROCESS rows ESPN writes when waivers run: new ids, listed under `process_period`
        # (None: any period) while the claim rows themselves stay PENDING
        self.process_rows: list[Transaction] = []
        self.process_period: int | None = None
        self.lag = 0  # reads of the transactions before a new claim is listed
        self.readbacks = 0
        self.on_post: Callable[[], None] | None = None

    # -- scenario edits ---------------------------------------------------------------------
    def _fa(self, pid: int) -> dict[str, Any]:
        return next(p for p in self.fa_payload["players"] if p["id"] == pid)

    def set_fa_projection(self, pid: int, value: float) -> None:
        for s in self._fa(pid)["player"]["stats"]:
            if s["scoringPeriodId"] == WEEK:
                s["appliedTotal"] = value

    def set_fa_process(self, pid: int, ms: int | None) -> None:
        if ms is None:
            self._fa(pid).pop("waiverProcessDate", None)
        else:
            self._fa(pid)["waiverProcessDate"] = ms

    def remove_fa(self, pid: int) -> None:
        self.fa_payload["players"] = [p for p in self.fa_payload["players"] if p["id"] != pid]

    def set_fa_status(self, pid: int, status: str) -> None:
        self._fa(pid)["status"] = status

    def add_fa(self, new_pid: int, name: str, projection: float) -> None:
        item = copy.deepcopy(self._fa(ADD1))
        item["id"] = item["player"]["id"] = new_pid
        item["player"]["fullName"] = name
        self.fa_payload["players"].append(item)
        self.set_fa_projection(new_pid, projection)

    def rename_fa(self, pid: int, name: str) -> None:
        self._fa(pid)["player"]["fullName"] = name

    def _mine(self) -> list[dict[str, Any]]:
        return next(t for t in self.roster_payload["teams"] if t.get("id") == ME)["roster"][
            "entries"
        ]

    def set_roster_projection(self, pid: int, value: float) -> None:
        entry = next(e for e in self._mine() if e["playerId"] == pid)
        for s in entry["playerPoolEntry"]["player"]["stats"]:
            if s["scoringPeriodId"] == WEEK:
                s["appliedTotal"] = value

    def remove_roster(self, pid: int) -> None:
        mine = next(t for t in self.roster_payload["teams"] if t.get("id") == ME)
        mine["roster"]["entries"] = [e for e in self._mine() if e["playerId"] != pid]

    def rename_roster(self, pid: int, name: str) -> None:
        entry = next(e for e in self._mine() if e["playerId"] == pid)
        entry["playerPoolEntry"]["player"]["fullName"] = name

    def set_tier(self, tier: str) -> None:
        for item in self.week_payload["schedule"]:
            if item["matchupPeriodId"] == WEEK and ME in (
                item["home"]["teamId"], item["away"]["teamId"]
            ):
                item["playoffTierType"] = tier

    def seed_claim(self, claim_id: str, add: int, drop: int) -> None:
        """A claim that was filed before a restart: ESPN lists it PENDING."""
        self.created.append(self._tx(claim_id, add, drop))

    @staticmethod
    def _tx(claim_id: str, add: int, drop: int, status: str = "PENDING") -> Transaction:
        return Transaction(
            id=claim_id, team_id=ME, type="WAIVER", status=status, execution_type="EXECUTE",
            related_id=None, proposed_ms=NOW, process_ms=None,
            items=(TransactionItem(add, "ADD", -1, ME), TransactionItem(drop, "DROP", ME, -1)),
        )

    def add_process_row(
        self, claim_id: str, status: str, *, team: int = ME, drop: int | None = None,
        add: int | None = None, process_ms: int | None = PROCESS,
    ) -> Transaction:
        """A PROCESS row for the filed claim *claim_id*: same items, a new id, the outcome."""
        claim = next(t for t in self.created if t.id == claim_id)
        a = add if add is not None else next(i.player_id for i in claim.items if i.type == "ADD")
        d = drop if drop is not None else next(
            i.player_id for i in claim.items if i.type == "DROP"
        )
        row = Transaction(
            id=f"process-{len(self.process_rows) + 1}", team_id=team,
            type="WAIVER_ERROR" if status.startswith("FAILED") else "WAIVER", status=status,
            execution_type="PROCESS", related_id=None, proposed_ms=NOW, process_ms=process_ms,
            items=(TransactionItem(a, "ADD", -1, team), TransactionItem(d, "DROP", team, -1)),
        )
        self.process_rows.append(row)
        return row

    # -- the adapter surface ----------------------------------------------------------------
    def _use(self, name: str) -> None:
        if self.frozen:
            self.unexpected.append(f"{name} while frozen")
            raise AssertionError(f"ESPN call {name} while frozen")
        self.calls.append(name)

    def get_league_week(self, config: Any) -> LeagueWeek:
        self._use("get_league_week")
        return parse_league_week(copy.deepcopy(self.week_payload))

    def get_pro_schedule(self, config: Any) -> ProSchedule:
        self._use("get_pro_schedule")
        ids: set[int] = set()
        for payload in (self.roster_payload, self.fa_payload):
            for team in payload.get("teams", []):
                for e in team["roster"]["entries"]:
                    ids.add(int(e["playerPoolEntry"]["player"]["proTeamId"]))
            for p in payload.get("players", []):
                ids.add(int(p["player"]["proTeamId"]))
        for p in self.pool:
            ids.add(int(p["player"]["proTeamId"]))
        return ProSchedule(
            season=2026,
            kickoffs={i: {WEEK: self.kick_override.get(i, self.kickoff_ms)} for i in ids},
        )

    def get_roster(
        self, config: Any, team_id: int, week: int, weeks: Any = ()
    ) -> list[RosterEntry]:
        self._use("get_roster")
        return parse_roster_entries(
            copy.deepcopy(self.roster_payload), team_id, season=config.season, week=week,
            weeks=weeks,
        )

    def get_all_rosters(self, config: Any, week: int) -> dict[int, list[RosterEntry]]:
        self._use("get_all_rosters")
        return parse_all_rosters(
            copy.deepcopy(self.roster_payload), season=config.season, week=week
        )

    def get_free_agents(self, config: Any, week: int, weeks: Any = ()) -> FreeAgentPool:
        self._use("get_free_agents")
        return parse_free_agents(
            copy.deepcopy(self.fa_payload), season=config.season, week=week, weeks=weeks
        )

    def get_player_pool(self, config: Any) -> list[dict[str, Any]]:
        self._use("get_player_pool")
        return copy.deepcopy(self.pool)

    def get_transactions(self, config: Any, period: int) -> tuple[Transaction, ...]:
        self._use(f"get_transactions:{period}")
        with self.lock:
            mine = list(self.created)
            if mine:
                self.readbacks += 1
                if self.lag > 0:
                    self.lag -= 1
                    mine = []
        listed = list(self.base_txs)
        if self.process_period is None or period == self.process_period:
            listed += self.process_rows
        if self.listing == "hidden":
            # ours is not listed; a STALE pending claim of another id for the same add and drop is
            for t in self.created:
                add = next(i.player_id for i in t.items if i.type == "ADD")
                drop = next(i.player_id for i in t.items if i.type == "DROP")
                listed.append(self._tx(f"stale-{t.id}", add, drop))
            return tuple(listed)
        for t in mine:
            if self.listing == "wrong_drop":
                t = Transaction(
                    t.id, t.team_id, t.type, t.status, t.execution_type, None, NOW, None,
                    tuple(
                        TransactionItem(WR_DROP if i.type == "DROP" else i.player_id,
                                        i.type, i.from_team, i.to_team)
                        for i in t.items
                    ),
                )
            if self.listing == "executed":
                t = Transaction(
                    t.id, t.team_id, t.type, "EXECUTED", t.execution_type, None, NOW,
                    PROCESS, t.items,
                )
            listed.append(t)
            if self.listing == "cancel":
                listed.append(
                    Transaction(f"cancel-{t.id}", ME, "WAIVER", "CANCELED", "CANCEL", t.id,
                                NOW, None, ())
                )
        return tuple(listed)

    def post_waiver_claim(
        self, config: Any, team_id: int, week: int, add_id: int, drop_id: int
    ) -> httpx.Response:
        self._use("post_waiver_claim")
        with self.lock:
            self.posts.append((week, add_id, drop_id))
            claim_id = f"claim-{self.next_id}"
            self.next_id += 1
            self.created.append(self._tx(claim_id, add_id, drop_id))
        if self.on_post is not None:
            self.on_post()
        if self.claim_mode == "raise":
            raise httpx.ReadTimeout("timed out")
        if self.claim_mode == "http_500":
            return httpx.Response(500, json={})
        if self.claim_mode == "no_id":
            return httpx.Response(200, json={"status": "PENDING"})
        return httpx.Response(200, json={"id": claim_id, "status": "PENDING"})

    def close(self) -> None:
        return None


def check_card(payload: dict[str, Any]) -> list[str]:
    """Violations of the relay's card contract (Haven haven-notify)."""
    import re

    bad: list[str] = []
    if payload.get("kind") != "card" or payload.get("channel") != "alerts":
        bad.append("kind/channel")
    if len(payload["title"]) > 200 or len(payload["body"]) > 3500:
        bad.append("title/body too long")
    select = payload["select"]
    options = select["options"]
    if not 1 <= len(options) <= 25 or len(select["placeholder"]) > 150:
        bad.append("select size")
    if sum(1 for o in options if o.get("default")) > 1:
        bad.append("two defaults")
    for o in options:
        if not 1 <= len(o["label"]) <= 80 or len(o["description"]) > 100:
            bad.append(f"option text {o['label']!r}")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", o["value"]):
            bad.append(f"option value {o['value']!r}")
    if not 1 <= len(payload["options"]) <= 5:
        bad.append("buttons")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", payload["ref"]):
        bad.append("ref")
    if not payload["callback"].startswith("http://audible-waivers.audible.svc.cluster.local/"):
        bad.append("callback")
    return bad


class FakeRelay:
    """Haven's relay: /prompt and /prompt/edit, with scripted failures."""

    def __init__(self) -> None:
        self.posts: list[dict[str, Any]] = []
        self.edits: list[dict[str, Any]] = []
        self.live: set[str] = set()
        self.post_script: list[Any] = []
        self.edit_script: list[Any] = []
        self.states_at_post: list[str | None] = []
        self.probe: Callable[[str], str | None] = lambda _ref: None
        self.unexpected: list[str] = []
        self.frozen = False
        self.lock = threading.Lock()

    def forget(self) -> None:
        """A new relay pod: it remembers no card."""
        self.live.clear()

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if self.frozen or request.method != "POST" or url not in (PROMPT, PROMPT + "/edit"):
            self.unexpected.append(f"{request.method} {url}")
            return httpx.Response(599)
        body = json.loads(request.content)
        with self.lock:
            return self._post(request, body) if url == PROMPT else self._edit(request, body)

    def _scripted(self, script: list[Any], request: httpx.Request) -> httpx.Response | None:
        if not script:
            return None
        item = script.pop(0)
        if isinstance(item, httpx.Response):
            return item
        if item == "land_then_timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        raise item

    def _post(self, request: httpx.Request, body: dict[str, Any]) -> httpx.Response:
        self.posts.append(body)
        self.states_at_post.append(self.probe(body["ref"]))
        for violation in check_card(body):
            self.unexpected.append(f"card contract: {violation}")
        if self.post_script and self.post_script[0] == "land_then_timeout":
            self.live.add(body["ref"])
        answer = self._scripted(self.post_script, request)
        if answer is not None:
            return answer
        if body["ref"] in self.live:
            return httpx.Response(200, json={"event": "none", "reason": "duplicate", "id": "m1"})
        self.live.add(body["ref"])
        return httpx.Response(200, json={"event": "message", "id": f"m{len(self.posts)}"})

    def _edit(self, request: httpx.Request, body: dict[str, Any]) -> httpx.Response:
        self.edits.append(body)
        answer = self._scripted(self.edit_script, request)
        if answer is not None:
            return answer
        if body["ref"] not in self.live:
            return httpx.Response(404, json={"error": "unknown card"})
        if body.get("close"):
            self.live.discard(body["ref"])
        return httpx.Response(200, json={"event": "edited"})


class FakeNotify:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.unexpected: list[str] = []
        self.frozen = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.frozen or request.method != "POST" or str(request.url) != NOTIFY_URL:
            self.unexpected.append(f"{request.method} {request.url}")
            return httpx.Response(599)
        self.texts.append(request.content.decode("utf-8"))
        return httpx.Response(200)


def depth_rows() -> tuple[list[DepthRow], list[dict[str, Any]]]:
    rows = [
        DepthRow(r["gsis_id"], r["team"], r["pos_abb"], r["pos_rank"]) for r in fx("depth.json")
    ]
    return rows, fx("id_map.json")


class Rig:
    """One service over fakes. ``espn`` is per league; the relay and notify are shared."""

    def __init__(
        self, state_dir: Path, *, apply: bool = False, leagues: tuple[str, ...] = (DAVIS,),
        clock: Clock | None = None,
    ) -> None:
        self.state_dir = state_dir
        self.clock = clock or Clock()
        self.espn = {
            key: FakeEspn(SWID_B if key == GREEN else SWID_A) for key in leagues
        }
        self.relay = FakeRelay()
        self.notify = FakeNotify()
        self.sleeps: list[float] = []
        configs = [load_all_leagues()[k] for k in leagues]
        self.service = ws.WaiverService(
            configs, state_dir, apply_claims=apply, prompt_url=PROMPT, callback_url=CALLBACK,
            clock=self.clock, adapter_factory=lambda c: self.espn[c.key],  # type: ignore[arg-type,return-value]
            news=lambda _pid: None, depth=lambda _season: depth_rows(),
            relay_transport=httpx.MockTransport(self.relay.handler),
            notify_transport=httpx.MockTransport(self.notify.handler),
            sleep=self.sleeps.append, lock_timeout=0.3,
        )
        self.relay.probe = lambda ref: (r.state if (r := self.store.get(ref)) else None)
        self.league = leagues[0]

    @property
    def e(self) -> FakeEspn:
        return self.espn[self.league]

    @property
    def store(self) -> CardStore:
        return self.service.store

    def pass_(self) -> None:
        self.service.run_pass()

    def rec(self, league: str | None = None) -> CardRecord:
        found = self.store.current(league or self.league, WEEK)
        assert found is not None
        return found

    def open_card(self) -> CardRecord:
        self.pass_()
        rec = self.rec()
        assert rec.state == OPEN
        return rec

    def tap(
        self, ref: str, value: str, kind: str = "button", selected: str | None = None
    ) -> dict[str, Any]:
        return self.service.answer(
            ws.Tap(ref=ref, value=value, kind=kind, selected=selected, user="eric")
        )

    def select(self, ref: str, drop: int) -> dict[str, Any]:
        return self.tap(ref, str(drop), "select", selected=str(drop))

    def approve(self, ref: str | None = None, selected: str | None = None) -> dict[str, Any]:
        rec = self.store.get(ref) if ref else self.rec()
        assert rec is not None
        return self.tap(rec.ref, "approve", selected=selected or str(rec.drop_id))

    def deny(self) -> dict[str, Any]:
        rec = self.rec()
        return self.tap(rec.ref, "deny", selected=str(rec.drop_id))

    def drain(self) -> None:
        self.service.drain_filing()

    def set_kickoff(self, ms: int) -> None:
        for e in self.espn.values():
            e.kickoff_ms = ms
        (self.state_dir / "schedule-2026.json").unlink(missing_ok=True)

    def book(self) -> ClaimBook:
        return ClaimBook.load(self.state_dir / "claims.json")

    def log_lines(self, kind: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for path in sorted((self.state_dir / "log").glob("*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("kind") == kind:
                    out.append(row)
        return out

    def freeze(self, on: bool = True) -> None:
        for e in self.espn.values():
            e.frozen = on
        self.relay.frozen = on
        self.notify.frozen = on

    def all_unexpected(self) -> list[str]:
        out = self.relay.unexpected + self.notify.unexpected
        for e in self.espn.values():
            out += e.unexpected
        return out

    def writes(self) -> int:
        return sum(len(e.posts) for e in self.espn.values())


@pytest.fixture
def make_rig(tmp_path: Path) -> Iterator[Callable[..., Rig]]:
    made: list[Rig] = []

    def factory(**kwargs: Any) -> Rig:
        kwargs.setdefault("state_dir", tmp_path / "state")
        rig = Rig(**kwargs)
        made.append(rig)
        return rig

    yield factory
    for rig in made:
        assert rig.all_unexpected() == [], f"unexpected requests: {rig.all_unexpected()}"


def two_best_drops(rig: Rig) -> None:
    """Make Dee Depth (204) the default drop, so Ben Benchrb (203) is a dropdown pick."""
    rig.e.set_roster_projection(DROP2, 4.5)


# --- cards: one per league and week -----------------------------------------------------------


def test_one_card_per_league_week(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(leagues=(DAVIS, GREEN))
    for _ in range(3):
        rig.pass_()
        rig.clock.ms += 5 * 60_000
    assert len(rig.relay.posts) == 2
    assert {p["ref"].split("-w")[0] for p in rig.relay.posts} == {DAVIS, GREEN}
    for league in (DAVIS, GREEN):
        records = rig.store.records(league, WEEK)
        assert len(records) == 1 and records[0].state == OPEN
    first = rig.relay.posts[0]
    assert first["callback"] == CALLBACK and first["title"].startswith("Waiver claims")
    assert [o["value"] for o in first["options"]] == ["approve", "deny"]
    assert any(o.get("default") and o["value"] == str(DROP) for o in first["select"]["options"])


def test_no_second_card_after_deny_or_filed_or_expired(make_rig: Callable[..., Rig]) -> None:
    # denied
    rig = make_rig()
    rig.open_card()
    assert rig.deny()["text"] == "Denied: nothing filed"
    rig.pass_()
    assert len(rig.relay.posts) == 1 and rig.rec().state == DENIED

    # expired (no answer by the cutoff), then more passes
    rig2 = make_rig(state_dir=rig.state_dir.parent / "state2")
    rig2.open_card()
    rig2.clock.ms = CUTOFF + 1
    rig2.pass_()
    assert rig2.rec().state == EXPIRED
    rig2.clock.ms += HOUR
    rig2.pass_()
    assert len(rig2.relay.posts) == 1 and len(rig2.store.records(DAVIS, WEEK)) == 1

    # filed
    rig3 = make_rig(state_dir=rig.state_dir.parent / "state3", apply=True)
    rig3.open_card()
    rig3.approve()
    rig3.drain()
    assert rig3.rec().state == FILED
    rig3.clock.ms += HOUR
    rig3.pass_()
    assert len(rig3.relay.posts) == 1 and len(rig3.store.records(DAVIS, WEEK)) == 1

    # failed (a dry-run approve ends failed)
    rig4 = make_rig(state_dir=rig.state_dir.parent / "state4")
    rig4.open_card()
    rig4.approve()
    rig4.drain()
    assert rig4.rec().state == FAILED
    rig4.pass_()
    assert len(rig4.relay.posts) == 1


def test_posting_record_before_post_and_repost_same_ref_after_502_or_timeout(
    make_rig: Callable[..., Rig],
) -> None:
    rig = make_rig()
    rig.relay.post_script = [httpx.Response(502, text="bad gateway")]
    rig.pass_()
    rec = rig.rec()
    assert rec.state == POSTING and rig.relay.states_at_post == [POSTING]  # on disk BEFORE the POST
    # the answer is lost after the card landed: a timeout
    rig.relay.post_script = ["land_then_timeout"]
    rig.pass_()
    assert rig.rec().state == POSTING
    # the relay answers duplicate with its id: the record opens
    rig.pass_()
    assert rig.rec().state == OPEN
    refs = {p["ref"] for p in rig.relay.posts}
    assert refs == {rec.ref} and len(rig.relay.posts) == 3
    assert len(rig.store.records(DAVIS, WEEK)) == 1
    # a connection error leaves it posting too
    rig2 = make_rig(state_dir=rig.state_dir.parent / "state2")
    rig2.relay.post_script = [httpx.ConnectError("refused")]
    rig2.pass_()
    assert rig2.rec().state == POSTING
    rig2.pass_()
    assert rig2.rec().state == OPEN and len({p["ref"] for p in rig2.relay.posts}) == 1


def test_relay_400_fails_the_card_without_a_new_one(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    rig.relay.post_script = [httpx.Response(400, json={"error": "bad"})]
    rig.pass_()
    assert rig.rec().state == FAILED
    rig.pass_()
    assert len(rig.relay.posts) == 1
    assert any("refused" in t for t in rig.notify.texts)


def test_edit_404_reposts_new_ref(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    old = rig.open_card()
    rig.relay.forget()  # a new relay pod
    rig.e.set_fa_projection(ADD2, 9.4)  # the card's numbers moved: an edit is due
    rig.pass_()
    records = rig.store.records(DAVIS, WEEK)
    assert [r.state for r in sorted(records, key=lambda r: r.seq)] == [REPLACED, OPEN]
    new = rig.rec()
    assert new.ref != old.ref and new.drop_id == old.drop_id
    assert rig.relay.posts[-1]["ref"] == new.ref
    assert new.snapshot is not None and new.snapshot.links[1].gain == 440


def test_edit_502_keeps_old_snapshot(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    old = rig.open_card()
    rig.e.set_fa_projection(ADD2, 9.4)
    rig.relay.edit_script = [httpx.Response(502, text="down")]
    rig.pass_()
    assert rig.rec().snapshot == old.snapshot  # still what Eric was last shown
    rig.pass_()  # the relay is back
    after = rig.rec()
    assert after.ref == old.ref and after.snapshot != old.snapshot
    assert after.snapshot is not None and after.snapshot.links[1].gain == 440
    assert len(rig.relay.posts) == 1 and len(rig.relay.edits) == 2


@pytest.mark.parametrize("scenario", ["gain_only", "first_link", "link_left_pool"])
def test_replace_only_when_first_link_changes_or_link_leaves_pool(
    make_rig: Callable[..., Rig], scenario: str
) -> None:
    rig = make_rig()
    old = rig.open_card()
    if scenario == "gain_only":
        rig.e.set_fa_projection(ADD2, 9.4)
    elif scenario == "first_link":
        rig.e.set_fa_projection(ADD2, 14.0)  # Bob Back now outranks Adam Add
    else:
        rig.e.remove_fa(ADD2)  # a claimed link left the waiver pool
    rig.pass_()
    records = sorted(rig.store.records(DAVIS, WEEK), key=lambda r: r.seq)
    if scenario == "gain_only":
        assert [r.state for r in records] == [OPEN] and records[0].ref == old.ref
        assert len(rig.relay.posts) == 1 and len(rig.relay.edits) == 1
    else:
        assert [r.state for r in records] == [REPLACED, OPEN]
        assert rig.relay.edits[-1]["text"] == "Replaced by a newer card"
        assert rig.relay.edits[-1]["close"] is True
        assert rig.rec().drop_id == old.drop_id  # Eric's saved drop is carried over
        assert len(rig.relay.posts) == 2


def test_saved_drop_not_droppable_closes_card(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    old = rig.open_card()
    rig.e.remove_roster(DROP)
    rig.pass_()
    rec = rig.rec()
    assert rec.ref == old.ref and rec.state == FAILED
    assert rec.status_text == "Not filed: Ben Benchrb can't be dropped now"
    assert rig.relay.edits[-1]["close"] is True
    rig.pass_()
    assert len(rig.relay.posts) == 1  # no new card that week


def test_none_cutoff_no_card(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    for pid in (ADD1, ADD2):
        rig.e.set_fa_process(pid, None)  # no waiver date: Eric could not be told when to decide
    rig.pass_()
    assert rig.relay.posts == [] and rig.store.records() == []
    assert rig.log_lines("waiver-card")[-1]["event"] == "no-card"


# --- the callback -----------------------------------------------------------------------------


def test_select_repoints_and_keeps_snapshot(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    two_best_drops(rig)
    rec = rig.open_card()
    assert rec.drop_id == DROP2
    answer = rig.select(rec.ref, DROP)
    assert answer["text"] == "Drop set to Ben Benchrb" and answer["keep"] is True
    assert "Add Adam Add" in answer["body"] and "Drop: Ben Benchrb" in answer["body"]
    after = rig.rec()
    assert after.state == OPEN and after.drop_id == DROP
    snap = after.snapshot
    assert snap is not None and snap.drop_id == DROP  # the drop and its links, written together
    assert [(k.add_id, k.gain) for k in snap.links] == [(ADD1, 600), (ADD2, 450)]
    assert snap.cutoff_ms == CUTOFF
    # the next pass sees the same chain: no edit and no new card
    rig.pass_()
    assert rig.rec().snapshot == snap and len(rig.relay.edits) == 0


def test_select_non_droppable_not_saved(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    rec = rig.open_card()
    for value in ("101", "999999", "abc"):  # a starter, nobody, not a number
        answer = rig.tap(rec.ref, value, "select")
        assert answer["text"].startswith("Not saved:") and "keep" not in answer
    assert rig.rec() == rec  # nothing changed


def test_tap_on_posting_record_counts(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    two_best_drops(rig)
    rig.relay.post_script = [httpx.Response(502, text="down")]
    rig.pass_()
    rec = rig.rec()
    assert rec.state == POSTING  # the relay in fact posted it; we did not hear
    answer = rig.select(rec.ref, DROP)
    assert answer["keep"] is True
    after = rig.rec()
    assert after.state == OPEN and after.drop_id == DROP  # a tap proves the card is up
    # and the next pass re-posts nothing: it is open, its Snapshot is the tap's
    rig.pass_()
    assert len(rig.relay.posts) == 1


def test_callback_never_calls_network(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    two_best_drops(rig)
    rec = rig.open_card()
    calls = {k: list(e.calls) for k, e in rig.espn.items()}
    sent = (len(rig.relay.posts), len(rig.relay.edits), len(rig.notify.texts))
    rig.freeze()
    assert rig.select(rec.ref, DROP)["keep"] is True
    assert rig.select(rec.ref, 304)["keep"] is True  # an empty chain
    assert rig.tap(rec.ref, "approve", selected=str(DROP))["text"].startswith("Not saved")
    assert rig.select(rec.ref, DROP)["keep"] is True
    assert rig.approve()["text"] == "Approved: filing"
    assert rig.approve()["text"].startswith("Closed: ")
    assert rig.tap("no-such-ref", "approve")["text"].startswith("Closed")
    # a restart: no cached inputs yet, and still no request
    fresh = ws.WaiverService(
        [load_all_leagues()[DAVIS]], rig.state_dir, apply_claims=True, prompt_url=PROMPT,
        clock=rig.clock,
    )
    other = fresh.store.current(DAVIS, WEEK)
    assert other is not None
    assert fresh.answer(ws.Tap(ref=other.ref, value="deny", kind="button", selected=str(DROP)))[
        "text"
    ].startswith("Closed")
    rig.freeze(False)
    assert {k: list(e.calls) for k, e in rig.espn.items()} == calls
    assert (len(rig.relay.posts), len(rig.relay.edits), len(rig.notify.texts)) == sent


def test_callback_without_cached_inputs_asks_to_retry(
    make_rig: Callable[..., Rig], tmp_path: Path
) -> None:
    rig = make_rig()
    rec = rig.open_card()
    fresh = ws.WaiverService(
        [load_all_leagues()[DAVIS]], rig.state_dir, apply_claims=False, prompt_url=PROMPT,
        clock=rig.clock,
    )
    answer = fresh.answer(ws.Tap(ref=rec.ref, value=str(DROP), kind="select", selected="203"))
    assert answer["text"] == "Not saved: try again in a minute"
    # a Deny needs no inputs
    assert fresh.answer(ws.Tap(ref=rec.ref, value="deny", kind="button", selected="203"))[
        "text"
    ] == "Denied: nothing filed"


def test_callback_busy_lock_timeout(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    rec = rig.open_card()
    league = rig.service._leagues[DAVIS]  # pyright: ignore[reportPrivateUsage]
    client = TestClient(ws.create_app(rig.service))
    body = {"ref": rec.ref, "value": "deny", "kind": "button", "selected": str(DROP)}
    with league.lock:  # a pass is mid-change in this league
        response = client.post("/answer", json=body)
    assert response.status_code == 200
    assert response.json() == {"text": "Not saved: busy, tap again"}
    assert rig.rec().state == OPEN  # nothing was decided
    assert client.post("/answer", json=body).json()["text"] == "Denied: nothing filed"


def test_answer_is_sync_def(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    app = ws.create_app(rig.service)
    routes = {r.path: r for r in app.routes if hasattr(r, "endpoint")}  # type: ignore[attr-defined]
    assert not inspect.iscoroutinefunction(routes["/answer"].endpoint)  # type: ignore[attr-defined]
    assert not inspect.iscoroutinefunction(routes["/healthz"].endpoint)  # type: ignore[attr-defined]
    assert TestClient(app).get("/healthz").json()["ok"] is True


# --- approval and filing ---------------------------------------------------------------------


def test_deny_files_nothing(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    assert rig.deny() == {"text": "Denied: nothing filed"}
    rig.drain()
    assert rig.rec().state == DENIED and rig.writes() == 0
    assert rig.service.filing_queue.empty()


def test_unanswered_never_files(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.clock.ms = CUTOFF
    rig.pass_()
    after = rig.rec()
    assert after.state == EXPIRED and after.status_text is not None
    assert after.status_text.startswith("Not filed: no answer by ")
    assert rig.relay.edits[-1]["close"] is True and rig.relay.edits[-1]["ref"] == rec.ref
    assert rig.writes() == 0
    assert rig.approve()["text"].startswith("Closed: Not filed: no answer by")
    rig.drain()
    assert rig.writes() == 0 and rig.service.filing_queue.empty()


def test_approve_requires_selected_equal_saved_drop(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    wrong = rig.approve(selected=str(DROP2))
    assert wrong["text"] == "Not saved: drop changed, pick it again"
    assert rig.rec().state == OPEN and rig.service.filing_queue.empty()
    missing = rig.tap(rec.ref, "approve", selected=None)
    assert missing["text"] == "Not saved: drop changed, pick it again"
    assert rig.approve(selected=str(DROP))["text"] == "Approved: filing"
    assert rig.rec().state == APPROVED


def test_approve_empty_chain_refused(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    answer = rig.select(rec.ref, WR_DROP)  # no WR add clears 3.0 pts over Benchy Wr
    assert answer["keep"] is True and "No claim clears 3.0 pts with Benchy Wr" in answer["body"]
    after = rig.rec()
    assert after.state == OPEN and after.drop_id == WR_DROP
    assert after.snapshot is not None and after.snapshot.links == ()
    assert after.snapshot.cutoff_ms == CUTOFF  # the earlier cutoff is kept
    refused = rig.approve()
    assert refused["text"] == "Not saved: no claim with Benchy Wr"
    assert rig.rec().state == OPEN
    # the empty card still expires, and a restart still sees its cutoff
    rig.clock.ms = CUTOFF + 1
    rig.pass_()
    assert rig.rec().state == EXPIRED and rig.writes() == 0


def test_filed_drop_and_adds_are_last_shown(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    two_best_drops(rig)
    rec = rig.open_card()
    assert rec.drop_id == DROP2
    rig.select(rec.ref, DROP)
    shown = rig.rec().snapshot
    assert shown is not None and shown.drop_id == DROP
    # the numbers move and the edit fails: Eric still sees (and approves) the select's chain
    rig.e.set_fa_projection(ADD2, 9.4)
    rig.relay.edit_script = [httpx.Response(502, text="down")]
    rig.pass_()
    assert rig.rec().snapshot == shown
    assert rig.approve()["text"] == "Approved: filing"
    rig.drain()
    assert rig.e.posts == [(WEEK, ADD1, DROP), (WEEK, ADD2, DROP)]  # never the default drop 204
    done = rig.rec()
    assert done.state == FILED and done.snapshot == shown
    assert done.status_text == "Filed 2 claims (pending): Adam Add, Bob Back; drop Ben Benchrb"
    gains = {r.add: r.gain for r in rig.book().records}
    assert gains == {ADD1: 600, ADD2: 450}  # the Snapshot's numbers, not the edit's 440


def test_double_approve_files_once(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    assert rig.approve()["text"] == "Approved: filing"
    assert rig.approve()["text"] == "Closed: Approved: filing"
    assert rig.deny()["text"] == "Closed: Approved: filing"  # a Deny after Approve starts nothing
    rig.service.filing_queue.put(rec.ref)  # even a stray duplicate queue entry
    rig.drain()
    assert rig.e.posts == [(WEEK, ADD1, DROP), (WEEK, ADD2, DROP)]
    rig.service.filing_queue.put(rec.ref)
    rig.drain()
    assert len(rig.e.posts) == 2 and rig.rec().state == FILED


def test_approve_dry_run_files_nothing(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=False)
    rec = rig.open_card()
    before = list(rig.e.calls)
    assert rig.approve()["text"] == "Approved (dry run): nothing will be filed"
    rig.drain()
    assert rig.e.posts == [] and rig.e.calls == before  # no write, not even a read
    assert not (rig.state_dir / "STOP-CLAIMS").exists()
    assert rig.book().records == []
    after = rig.rec()
    assert after.state == FAILED and after.status_text == "Dry run: nothing filed"
    would = rig.log_lines("waiver-card")
    assert any(r["event"] == "would file" and r["drop"] == DROP for r in would)
    assert rig.relay.edits[-1]["text"] == "Dry run: nothing filed"
    assert rig.relay.edits[-1]["ref"] == rec.ref


def test_approve_after_cutoff_refused(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.clock.ms = CUTOFF
    assert rig.approve()["text"] == "Not filed: past the cutoff"
    assert rig.rec().state == EXPIRED and rig.service.filing_queue.empty()
    assert rig.tap(rec.ref, "deny")["text"] == "Closed: Not filed: past the cutoff"
    rig.drain()
    assert rig.writes() == 0


def test_filing_after_cutoff_refused(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.clock.ms = CUTOFF - 1_000
    assert rig.approve()["text"] == "Approved: filing"
    rig.clock.ms = CUTOFF + 1_000  # the filing thread got to it late
    rig.drain()
    after = rig.rec()
    assert after.state == FAILED and after.status_text == "Not filed: past the cutoff"
    assert rig.writes() == 0 and not (rig.state_dir / "STOP-CLAIMS").exists()


def test_cutoff_rechecked_before_each_post(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.e.set_fa_process(ADD2, PROCESS - 30 * 60_000)  # Bob Back runs half an hour earlier
    rec = rig.open_card()
    assert rec.snapshot is not None and rec.snapshot.cutoff_ms == CUTOFF - 30 * 60_000
    link2_cutoff = rec.snapshot.links[1].cutoff_ms
    assert link2_cutoff == CUTOFF - 30 * 60_000
    rig.clock.ms = link2_cutoff - 10 * 60_000
    rig.approve()
    rig.e.on_post = lambda: setattr(rig.clock, "ms", link2_cutoff + 1)  # time passes in the POST
    rig.drain()
    assert rig.e.posts == [(WEEK, ADD1, DROP)]  # the second is not filed
    done = rig.rec()
    assert done.state == FILED and done.status_text == (
        "Filed 1 claims (pending): Adam Add; drop Ben Benchrb"
    )


@pytest.mark.parametrize("what", ["stop", "stop_claims", "tier", "kickoff"])
def test_filing_rechecks_stop_tier_kickoff_danger_zone(
    make_rig: Callable[..., Rig], what: str
) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    assert rig.approve()["text"] == "Approved: filing"
    if what == "stop":
        (rig.state_dir / "STOP").write_text("2026-12-29T17:00:00Z test stop\n")
    elif what == "stop_claims":
        (rig.state_dir / "STOP-CLAIMS").write_text("2026-12-29T17:00:00Z test stop\n")
    elif what == "tier":
        rig.e.set_tier("LOSERS_CONSOLATION_LADDER")
    else:
        rig.set_kickoff(NOW - HOUR)  # the week's games have begun
    rig.drain()
    assert rig.rec().state == FAILED and rig.writes() == 0
    assert rig.rec().status_text is not None
    assert rig.rec().status_text.startswith("Not filed:")  # type: ignore[union-attr]


def test_filing_refuses_danger_zone(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True, leagues=("espn_danger_zone",))
    snap = Snapshot(DROP, "Ben Benchrb", (SnapshotLink(ADD1, "Adam Add", "RB", 600, CUTOFF),),
                    CUTOFF)
    rec = rig.store.create("espn_danger_zone", WEEK, "dz-w17-1-1", 1, snap)
    rig.store.transition(rec.ref, "open")
    rig.store.transition(rec.ref, APPROVED)
    rig.service.filing_queue.put(rec.ref)
    rig.drain()
    after = rig.store.get(rec.ref)
    assert after is not None and after.state == FAILED
    assert after.status_text == "Not filed: this league is read-only"
    assert rig.writes() == 0
    rig.pass_()  # and a pass never posts a card for it
    assert rig.relay.posts == []


def test_one_drop_per_week(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    other = rig.book().add_pending_link(
        DAVIS, WEEK, 9103, "Cy Cold", WR_DROP, "Benchy Wr", 400, "2026-12-29T17:00:00Z"
    )
    book = rig.book()
    book.mark_filed(next(r for r in book.records if r.add == 9103), "old-1", "PENDING")
    assert other.drop == WR_DROP
    assert rig.approve()["text"] == "Approved: filing"
    rig.drain()
    assert rig.writes() == 0
    assert (rig.state_dir / "STOP-CLAIMS").exists()
    after = rig.rec()
    assert after.state == FAILED
    assert after.status_text == "Not filed: another drop already has a claim this week"


def test_filing_only_approved_adds_in_order(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.add_fa(9150, "Newcomer Nick", 20.0)  # would now lead the chain
    rig.e.set_fa_process(9150, PROCESS)
    rig.drain()
    assert rig.e.posts == [(WEEK, ADD1, DROP), (WEEK, ADD2, DROP)]
    assert rig.rec().state == FILED


def test_filing_skips_add_no_longer_on_waivers(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.set_fa_status(ADD1, "FREEAGENT")  # Adam Add cleared waivers
    rig.drain()
    assert rig.e.posts == [(WEEK, ADD2, DROP)]
    assert rig.rec().status_text == "Filed 1 claims (pending): Bob Back; drop Ben Benchrb"


def test_drop_no_longer_droppable_files_nothing(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.remove_roster(DROP)
    rig.drain()
    after = rig.rec()
    assert rig.writes() == 0 and after.state == FAILED
    assert after.status_text == "Not filed: Ben Benchrb can't be dropped now"
    assert not (rig.state_dir / "STOP-CLAIMS").exists()


@pytest.mark.parametrize("listing", ["hidden", "wrong_drop", "cancel"])
def test_read_back_by_id_items_and_cancel(make_rig: Callable[..., Rig], listing: str) -> None:
    ok = make_rig(apply=True)
    ok.open_card()
    ok.approve()
    ok.drain()
    assert ok.rec().state == FILED and not (ok.state_dir / "STOP-CLAIMS").exists()

    rig = make_rig(apply=True, state_dir=ok.state_dir.parent / "bad")
    rig.open_card()
    rig.approve()
    rig.e.listing = listing  # a stale PENDING of another id / the wrong drop item / a CANCEL
    rig.drain()
    after = rig.rec()
    assert after.state == FAILED and (rig.state_dir / "STOP-CLAIMS").exists()
    assert after.status_text is not None and after.status_text.startswith("Stopped: read-back")
    assert len(rig.e.posts) == 2  # both went out before the read-back looked
    # every attempt was made, with the lineup's spacing, before it gave up
    assert rig.sleeps == [READBACK_INTERVAL_S] * READBACK_ATTEMPTS


def test_read_back_retries_before_stop(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.lag = 2  # ESPN lists the claims on the third read
    rig.drain()
    assert rig.rec().state == FILED and not (rig.state_dir / "STOP-CLAIMS").exists()
    assert rig.sleeps == [READBACK_INTERVAL_S] * 3
    # never listed: the attempts run out, then STOP-CLAIMS
    rig2 = make_rig(apply=True, state_dir=rig.state_dir.parent / "never")
    rig2.open_card()
    rig2.approve()
    rig2.e.lag = 1_000
    rig2.drain()
    assert rig2.rec().state == FAILED and (rig2.state_dir / "STOP-CLAIMS").exists()
    assert rig2.sleeps == [READBACK_INTERVAL_S] * READBACK_ATTEMPTS


@pytest.mark.parametrize("mode", ["no_id", "http_500", "raise"])
def test_unconfirmed_claim_writes_stop_claims(make_rig: Callable[..., Rig], mode: str) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.e.claim_mode = mode
    rig.drain()
    assert len(rig.e.posts) == 1  # the second claim is not tried after an unconfirmed one
    assert (rig.state_dir / "STOP-CLAIMS").exists()
    after = rig.rec()
    assert after.state == FAILED and after.status_text is not None
    assert after.status_text.startswith("Stopped:")
    pending = [r for r in rig.book().records if r.id is None]
    assert len(pending) == 1  # recorded BEFORE the POST, and never POSTed again
    # a restart (the card is failed, so nothing re-queues) and a fresh pass post nothing more
    rig.pass_()
    assert len(rig.e.posts) == 1


def test_restart_resumes_never_refiles(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.approve()
    # the process died after the first claim was filed and recorded, with the card in `filing`
    book = rig.book()
    claim = book.add_pending_link(DAVIS, WEEK, ADD1, "Adam Add", DROP, "Ben Benchrb", 600,
                                  "2026-12-29T17:00:00Z")
    book.mark_filed(claim, "claim-pre", "PENDING")
    rig.store.transition(rec.ref, FILING)
    rig2 = make_rig(apply=True, state_dir=rig.state_dir)  # the restarted process
    rig2.e.seed_claim("claim-pre", ADD1, DROP)
    assert rig2.service.requeue_unfinished() == 1
    rig2.drain()
    assert rig2.e.posts == [(WEEK, ADD2, DROP)]  # only the link not in the book
    done = rig2.store.get(rec.ref)
    assert done is not None and done.state == FILED
    assert done.filed_ids == ("claim-pre", "claim-1")
    assert sorted(r.add for r in rig2.book().records) == [ADD1, ADD2]
    # a second restart finds nothing to do
    assert rig2.service.requeue_unfinished() == 0


def test_restart_past_cutoff_fails(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rec = rig.open_card()
    rig.approve()  # approved, never filed: the process died
    rig2 = make_rig(apply=True, state_dir=rig.state_dir, clock=Clock(CUTOFF + 1))
    assert rig2.service.requeue_unfinished() == 1
    rig2.drain()
    after = rig2.store.get(rec.ref)
    assert after is not None and after.state == FAILED
    assert after.status_text == "Not filed: past the cutoff"
    assert rig2.writes() == 0


def test_two_leagues_concurrent_keep_both_records(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True, leagues=(DAVIS, GREEN))
    rig.pass_()
    refs = {k: rig.rec(k).ref for k in (DAVIS, GREEN)}
    for ref in refs.values():
        assert rig.approve(ref)["text"] == "Approved: filing"
    failures: list[BaseException] = []

    def guarded(fn: Callable[[], None]) -> Callable[[], None]:
        def run() -> None:
            try:
                fn()
            except BaseException as exc:  # noqa: BLE001
                failures.append(exc)
        return run

    def passes() -> None:
        for _ in range(4):
            rig.pass_()

    threads = [
        threading.Thread(target=guarded(rig.drain)), threading.Thread(target=guarded(passes))
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert failures == []
    states = {r.league: r.state for r in rig.store.records()}
    assert states == {DAVIS: FILED, GREEN: FILED}
    assert sorted((r.league, r.add) for r in rig.book().records) == [
        (DAVIS, ADD1), (DAVIS, ADD2), (GREEN, ADD1), (GREEN, ADD2),
    ]
    for league in (DAVIS, GREEN):
        assert len(rig.espn[league].posts) == 2
    assert len(rig.store.records()) == 2  # every card record survived the interleaved saves


def test_reminder_once_6h_before(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    rig.open_card()

    def reminders() -> list[str]:
        return [t for t in rig.notify.texts if "Waiver card waiting" in t]

    rig.clock.ms = CUTOFF - 7 * HOUR
    rig.pass_()
    assert reminders() == []
    rig.clock.ms = CUTOFF - 5 * HOUR
    rig.pass_()
    assert len(reminders()) == 1 and ", decide by " in reminders()[0]
    rig.clock.ms = CUTOFF - 4 * HOUR
    rig.pass_()
    assert len(reminders()) == 1


def test_outcome_logged_once_after_kickoff(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    done = rig.rec()
    assert done.state == FILED and len(done.filed_ids) == 2
    rig.clock.ms = PROCESS - HOUR
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []  # waivers have not run
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []  # still PENDING an hour after: wait for ESPN
    rig.e.listing = "executed"
    rig.pass_()
    rows = rig.log_lines("waiver-outcome")
    assert sorted(r["claim_id"] for r in rows) == ["claim-1", "claim-2"]
    assert {r["status"] for r in rows} == {"EXECUTED"} and all(r["ours"] for r in rows)
    assert rig.rec().logged_ids == ("claim-1", "claim-2") and rig.rec().state == FILED
    # the week's games begin: no card work any more, and the outcome is not logged again
    rig.set_kickoff(PROCESS + 2 * HOUR)
    rig.clock.ms = PROCESS + 3 * HOUR
    rig.pass_()
    rig.pass_()
    assert len(rig.log_lines("waiver-outcome")) == 2
    assert len(rig.relay.posts) == 1


def _filed_rig(make_rig: Callable[..., Rig]) -> Rig:
    rig = make_rig(apply=True)
    rig.open_card()
    rig.approve()
    rig.drain()
    assert len(rig.rec().filed_ids) == 2
    return rig


def _outcome_rows(rig: Rig) -> dict[str, dict[str, Any]]:
    return {r["claim_id"]: r for r in rig.log_lines("waiver-outcome")}


def test_outcome_reads_process_row_failed(make_rig: Callable[..., Rig]) -> None:
    rig = _filed_rig(make_rig)
    # ESPN's live shape: the claim rows stay PENDING; a PROCESS row with a new id has the outcome
    new = rig.e.add_process_row("claim-1", "FAILED_INVALIDPLAYERSOURCE", team=ME)
    rig.e.add_process_row("claim-2", "FAILED_INVALIDPLAYERSOURCE", team=ME)
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    rows = _outcome_rows(rig)
    assert sorted(rows) == ["claim-1", "claim-2"]
    one = rows["claim-1"]
    assert one["status"] == "FAILED_INVALIDPLAYERSOURCE" and one["source"] == "process-row"
    assert one["outcome_id"] == new.id and one["claim_status"] == "PENDING"
    assert not one["ours"]
    assert rig.rec().logged_ids == ("claim-1", "claim-2")
    rig.pass_()
    assert len(rig.log_lines("waiver-outcome")) == 2  # logged once


def test_outcome_reads_process_row_executed(make_rig: Callable[..., Rig]) -> None:
    rig = _filed_rig(make_rig)
    rig.e.add_process_row("claim-1", "EXECUTED")
    rig.e.add_process_row("claim-2", "FAILED_PLAYERALREADYDROPPED")
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    rows = _outcome_rows(rig)
    assert rows["claim-1"]["status"] == "EXECUTED" and rows["claim-1"]["ours"]
    assert rows["claim-1"]["source"] == "process-row"
    assert rows["claim-2"]["status"] == "FAILED_PLAYERALREADYDROPPED"
    assert not rows["claim-2"]["ours"]


def test_outcome_reads_week_plus_one_when_claim_week_has_no_process_row(
    make_rig: Callable[..., Rig],
) -> None:
    rig = _filed_rig(make_rig)
    rig.e.add_process_row("claim-1", "EXECUTED")
    rig.e.add_process_row("claim-2", "EXECUTED")
    rig.e.process_period = WEEK + 1
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    assert {r["source"] for r in rig.log_lines("waiver-outcome")} == {"process-row"}
    assert f"get_transactions:{WEEK + 1}" in rig.e.calls


def test_outcome_picks_latest_of_several_process_rows(make_rig: Callable[..., Rig]) -> None:
    rig = _filed_rig(make_rig)
    rig.e.add_process_row("claim-1", "FAILED_INVALIDPLAYERSOURCE", process_ms=None)
    rig.e.add_process_row("claim-1", "FAILED_INVALIDPLAYERSOURCE", process_ms=PROCESS)
    last = rig.e.add_process_row("claim-1", "EXECUTED", process_ms=PROCESS + HOUR)
    rig.e.add_process_row("claim-2", "EXECUTED")
    rig.clock.ms = PROCESS + 2 * HOUR
    rig.pass_()
    assert _outcome_rows(rig)["claim-1"]["outcome_id"] == last.id


def test_outcome_ignores_other_team_and_other_drop_process_rows(
    make_rig: Callable[..., Rig],
) -> None:
    rig = _filed_rig(make_rig)
    rig.e.add_process_row("claim-1", "EXECUTED", team=2)  # another team's claim for the add
    rig.e.add_process_row("claim-1", "EXECUTED", drop=WR_DROP)  # ours, but another drop
    rig.e.add_process_row("claim-2", "EXECUTED", add=ADD1 + 5000)  # another player
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []  # nothing matches: still waiting
    rig.clock.ms = PROCESS + 7 * HOUR
    rig.pass_()
    rows = _outcome_rows(rig)
    assert {r["status"] for r in rows.values()} == {"no-outcome-row"}
    assert {r["outcome_id"] for r in rows.values()} == {None}
    # the other team's EXECUTED add of ADD1 is still the holder
    assert rows["claim-1"]["holder_team"] == 2 and not rows["claim-1"]["ours"]


def test_outcome_no_process_row_waits_then_logs_no_outcome_row(
    make_rig: Callable[..., Rig],
) -> None:
    rig = _filed_rig(make_rig)
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []
    rig.clock.ms = PROCESS + 5 * HOUR
    rig.pass_()
    assert rig.log_lines("waiver-outcome") == []
    rig.clock.ms = PROCESS + 6 * HOUR
    rig.pass_()
    rows = _outcome_rows(rig)
    assert sorted(rows) == ["claim-1", "claim-2"]
    for row in rows.values():
        assert row["status"] == "no-outcome-row" and row["claim_status"] == "PENDING"
        assert row["source"] == "claim-row" and row["outcome_id"] is None
    assert rig.rec().logged_ids == ("claim-1", "claim-2")


def test_outcome_cancelled_claim(make_rig: Callable[..., Rig]) -> None:
    rig = _filed_rig(make_rig)
    rig.e.listing = "cancel"  # a CANCEL row for each claim; the claim rows also stay listed
    rig.e.add_process_row("claim-1", "EXECUTED")  # must not be looked at
    rig.clock.ms = PROCESS + HOUR
    rig.e.calls.clear()
    rig.pass_()
    rows = _outcome_rows(rig)
    assert sorted(rows) == ["claim-1", "claim-2"]
    assert all(r["status"] == "CANCELED" and r["cancelled"] for r in rows.values())
    assert all(r["outcome_id"] is None for r in rows.values())
    assert f"get_transactions:{WEEK + 1}" not in rig.e.calls


def test_outcome_claim_row_canceled_status(make_rig: Callable[..., Rig]) -> None:
    rig = _filed_rig(make_rig)
    rig.e.add_process_row("claim-2", "EXECUTED")
    first = rig.e.created[0]
    rig.e.created[0] = replace(first, status="CANCELED")
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    rows = _outcome_rows(rig)
    assert rows["claim-1"]["cancelled"] is True and rows["claim-1"]["status"] == "CANCELED"
    assert rows["claim-2"]["status"] == "EXECUTED" and "cancelled" not in rows["claim-2"]


def test_outcome_claim_row_missing_falls_back_to_the_book(make_rig: Callable[..., Rig]) -> None:
    rig = _filed_rig(make_rig)
    rig.e.add_process_row("claim-1", "FAILED_INVALIDPLAYERSOURCE")
    rig.e.created.clear()  # the claim rows are no longer listed: the book has add and drop
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    one = _outcome_rows(rig)["claim-1"]
    assert one["status"] == "FAILED_INVALIDPLAYERSOURCE" and one["source"] == "process-row"


def test_waiver_card_log_has_the_chain_numbers(make_rig: Callable[..., Rig]) -> None:
    rig = make_rig()
    rig.open_card()
    post = next(r for r in rig.log_lines("waiver-card") if r["event"] == "post")
    assert post["result"] == "posted" and post["drop"] == DROP and post["land_chance"] > 0
    assert [(k["add"], k["score"], k["gain"]) for k in post["links"]] == [
        (ADD1, 1100, 600), (ADD2, 950, 450),
    ]
    assert {"factor", "gone_chance"} <= set(post["links"][0])


def test_no_secret_in_logs_or_answers(
    make_rig: Callable[..., Rig], capsys: pytest.CaptureFixture[str]
) -> None:
    rig = make_rig(apply=True)
    rig.e.rename_fa(ADD1, f"Adam {S2_A}")
    rig.e.rename_roster(DROP, f"Ben {SWID_A}")
    rec = rig.open_card()
    answers = [
        rig.select(rec.ref, DROP),
        rig.tap(rec.ref, "approve", selected="1"),
        rig.approve(),
        rig.approve(),
    ]
    rig.drain()
    rig.e.listing = "executed"
    rig.clock.ms = PROCESS + HOUR
    rig.pass_()
    out = capsys.readouterr()
    haystacks = [
        json.dumps(answers), out.out, out.err, json.dumps(rig.relay.posts),
        json.dumps(rig.relay.edits), "\n".join(rig.notify.texts),
    ]
    for path in (rig.state_dir / "log").glob("*.jsonl"):
        haystacks.append(path.read_text(encoding="utf-8"))
    assert rig.log_lines("waiver-card") and rig.log_lines("waiver-outcome")
    joined = "\n".join(haystacks)
    for secret in (S2_A, SWID_A, SWID_A.strip("{}")):
        assert secret not in joined
    assert "[redacted]" in joined  # the names were there, and were scrubbed


# --- the command ----------------------------------------------------------------------------


def test_cli_refuses_bad_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUDIBLE_PROMPT_URL", PROMPT)
    state = str(tmp_path / "s")
    assert cli.main(["waiver-service", "--league", "sleeper_boyfun", "--state-dir", state]) == 2
    assert cli.main(["waiver-service", "--league", "no_such", "--state-dir", state]) == 2
    monkeypatch.delenv("AUDIBLE_PROMPT_URL")
    assert cli.main(["waiver-service", "--league", DAVIS, "--state-dir", state]) == 2
    monkeypatch.setenv("AUDIBLE_PROMPT_URL", PROMPT)
    assert cli.main(
        ["waiver-service", "--league", DAVIS, "--state-dir", state, "--every-minutes", "0"]
    ) == 2
    with pytest.raises(SystemExit) as exit_:  # `--apply` is not an abbreviation of --apply-claims
        cli.main(["waiver-service", "--league", DAVIS, "--state-dir", state, "--apply"])
    assert exit_.value.code == 2


@dataclass
class _Served:
    options: list[ws.ServiceOptions] = field(default_factory=list[ws.ServiceOptions])


def test_cli_passes_options_to_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _Served()

    def fake_serve(options: ws.ServiceOptions) -> int:
        seen.options.append(options)
        return 0

    monkeypatch.setattr(ws, "serve", fake_serve)
    argv = ["waiver-service", "--league", DAVIS, "--league", GREEN, "--state-dir", str(tmp_path),
            "--port", "9000", "--apply-claims", "--every-minutes", "30"]
    assert cli.main(argv) == 0
    (options,) = seen.options
    assert options == ws.ServiceOptions(
        leagues=(DAVIS, GREEN), state_dir=tmp_path, port=9000, apply_claims=True, every_minutes=30
    )
    assert cli.main(["waiver-service", "--league", DAVIS, "--state-dir", str(tmp_path)]) == 0
    assert seen.options[-1].apply_claims is False and seen.options[-1].port == 8080
