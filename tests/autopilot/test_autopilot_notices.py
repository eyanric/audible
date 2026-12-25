"""Never lose an autopilot notice (docs/reviews/autopilot-rehearsal-2026-12-25.md F2, F5, F6 and
docs/reviews/lineup-choice-2026-12-25.md F3).

F2  a notice the relay refused is kept in notified.json (``unsent``) and sent again, late
F5  the first line of a lineup-moves or QUESTIONABLE notice names its first player
F6  STOP and the notice say only what is known about a write
F3  a player who cannot play and IS moved into a starting slot is "planned for", not "left in"

Offline, on the repository's fixtures; every name and number is invented test data.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_autopilot_waiver_service as T
from autopilot_fakes import NOW, RELAY_URL, Net, make_league

from audible.autopilot.run import LineupOptions, run_lineup
from audible.autopilot.waiver_run import WaiverOptions, run_waivers

MakeNet = Callable[..., Net]
DAVIS = "espn_davis_drive"
DAVIS_NAME = "Davis Drive Alumni FF League"
FIRST_TRIED = "2026-12-27T16:00:00Z"  # NOW, as the pass writes it


class Relay:
    """A relay that records every attempt (title, priority, body) and answers ``status``."""

    def __init__(self, status: int | Callable[[int], int] = 200) -> None:
        self.status = status
        self.seen: list[tuple[str, str, str]] = []
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == RELAY_URL
        self.seen.append(
            (request.headers["x-title"], request.headers["x-priority"], request.content.decode())
        )
        code = self.status(len(self.seen) - 1) if callable(self.status) else self.status
        return httpx.Response(code)


def lineup(
    net: Net, state: Path, relay: Relay, *, now: Any = NOW, apply: bool = True,
    transport: httpx.BaseTransport | None = None,
) -> int:
    return run_lineup(
        LineupOptions(leagues=(DAVIS,), apply=apply, state_dir=state, now=now),
        transport=transport or net.espn,
        news_transport=net.news_transport,
        notify_transport=relay.transport,
        sleep=lambda _s: None,
    )


def first(text: str) -> str:
    return text.split("\n", 1)[0]


def saved(state: Path) -> dict[str, Any]:
    return json.loads((state / "notified.json").read_text(encoding="utf-8"))


LATER = NOW + timedelta(days=1)  # every kickoff is behind: "no NFL kickoff in the next 3 hours"


# === F2: a refused notice is sent again ======================================================


def test_f2_a_notice_the_relay_refused_arrives_later_exactly_once(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    down, up = Relay(502), Relay(200)

    assert lineup(net, state_dir, down) == 0
    assert len(net.posts) == 1  # the lineup WAS changed
    ((title, priority, body),) = down.seen
    kept = saved(state_dir)["unsent"]
    assert [(k["title"], k["priority"], k["first_tried"]) for k in kept] == [
        (title, priority, FIRST_TRIED)
    ]
    assert set(kept[0]) == {"key", "title", "text", "priority", "first_tried"}
    assert kept[0]["key"] in saved(state_dir)["texts"]  # it counts as said

    # the next pass has no kickoff near and nothing to write: the notice still goes out first
    assert lineup(net, state_dir, up, now=LATER) == 0
    ((late_title, late_priority, late_body),) = up.seen
    assert (late_title, late_priority) == (title, priority)  # the relay keys on the title
    assert first(late_body) == f"{first(body)} (sent late, first tried {FIRST_TRIED})"
    assert late_body.split("\n", 1)[1] == body.split("\n", 1)[1]
    assert "unsent" not in saved(state_dir) or saved(state_dir)["unsent"] == []

    assert lineup(net, state_dir, up, now=LATER + timedelta(minutes=15)) == 0
    assert len(up.seen) == 1  # exactly once


def test_f2_a_kept_notice_is_not_built_a_second_time(make_net: MakeNet, state_dir: Path) -> None:
    net = make_net(make_league().edit(301, status="QUESTIONABLE"))
    relay = Relay(502)
    for i in range(3):
        assert lineup(net, state_dir, relay, apply=False, now=NOW + timedelta(minutes=15 * i)) == 0
    # one first try, then one try per later pass for the SAME kept notice; never a second one
    assert len(relay.seen) == 3
    assert len(saved(state_dir)["unsent"]) == 1
    assert len({t for t, _, _ in relay.seen}) == 1
    assert [b.count("QUESTIONABLE") for _, _, b in relay.seen[1:]] == [2, 2]  # title + line
    assert all("(sent late" in first(b) for _, _, b in relay.seen[1:])


def test_f2_a_4xx_skips_that_notice_and_any_other_failure_stops_the_rest(
    make_net: MakeNet, state_dir: Path
) -> None:
    league = make_league().edit(201, status="OUT").edit(302, status="INACTIVE")
    net = make_net(league)
    assert lineup(net, state_dir, Relay(502)) == 0  # two notices (the moves, the odd status)
    kept = saved(state_dir)["unsent"]
    assert len(kept) == 2
    order = [k["title"] for k in kept]

    server_error = Relay(500)
    lineup(net, state_dir, server_error, now=LATER)
    assert [t for t, _, _ in server_error.seen] == order[:1]  # oldest first; the rest wait
    assert len(saved(state_dir)["unsent"]) == 2

    refused_then_ok = Relay(lambda i: 400 if i == 0 else 200)
    lineup(net, state_dir, refused_then_ok, now=LATER + timedelta(minutes=15))
    assert [t for t, _, _ in refused_then_ok.seen] == order  # one try each, in order
    assert [k["title"] for k in saved(state_dir)["unsent"]] == order[:1]  # the 4xx one is kept


def test_f2_notices_older_than_48_hours_are_dropped_with_a_line(
    make_net: MakeNet, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league())
    state_dir.mkdir()
    old = {"key": "k-old", "title": "T old", "text": "Audible x: old", "priority": "3",
           "first_tried": "2026-12-25T15:59:59Z"}
    new = {"key": "k-new", "title": "T new", "text": "Audible x: new", "priority": "3",
           "first_tried": "2026-12-25T16:00:01Z"}
    (state_dir / "notified.json").write_text(
        json.dumps({"texts": ["k-old", "k-new"], "questionable": [], "unsent": [old, new]})
    )
    relay = Relay(200)
    assert lineup(net, state_dir, relay) == 0  # NOW is 2026-12-27T16:00:00Z
    assert [t for t, _, _ in relay.seen] == ["T new"]
    assert "dropped" in capsys.readouterr().out
    assert "k-old" in saved(state_dir)["texts"]  # still said: it is never built again


def test_f2_at_most_20_are_kept_the_oldest_dropped_with_a_line(
    make_net: MakeNet, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league())
    state_dir.mkdir()
    rows = [
        {"key": f"k{i:02d}", "title": f"T{i:02d}", "text": f"Audible x: {i}", "priority": "3",
         "first_tried": f"2026-12-27T{i // 4:02d}:{(i % 4) * 15:02d}:00Z"}
        for i in range(22)
    ]
    (state_dir / "notified.json").write_text(
        json.dumps({"texts": [r["key"] for r in rows], "questionable": [], "unsent": rows})
    )
    assert lineup(net, state_dir, Relay(503)) == 0
    assert [k["title"] for k in saved(state_dir)["unsent"]] == [f"T{i:02d}" for i in range(2, 22)]
    assert capsys.readouterr().out.count("dropped") == 2


def test_f2_a_file_without_unsent_loads_as_before_and_stays_that_shape(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league().edit(301, status="QUESTIONABLE"))
    state_dir.mkdir()
    (state_dir / "notified.json").write_text(json.dumps({"texts": ["a"], "questionable": ["b"]}))
    assert lineup(net, state_dir, Relay(200), apply=False) == 0
    assert set(saved(state_dir)) == {"texts", "questionable"}  # nothing refused: no new key
    assert "a" in saved(state_dir)["texts"] and "b" in saved(state_dir)["questionable"]


def test_f2_the_file_stays_readable_by_an_older_version(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    assert lineup(net, state_dir, Relay(502)) == 0
    data = saved(state_dir)
    # what the old loader reads: two lists of strings
    assert isinstance(data["texts"], list) and all(isinstance(t, str) for t in data["texts"])
    assert isinstance(data["questionable"], list)


def test_f2_the_relay_url_is_never_printed_or_stored(
    make_net: MakeNet, state_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    lineup(net, state_dir, Relay(502))
    lineup(net, state_dir, Relay(502), now=LATER)
    seen = capsys.readouterr()
    assert RELAY_URL not in (state_dir / "notified.json").read_text(encoding="utf-8")
    assert RELAY_URL not in seen.out + seen.err and "relay.invalid" not in seen.out + seen.err


def test_f2_without_a_relay_url_nothing_is_kept(
    make_net: MakeNet, state_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AUDIBLE_NOTIFY_URL")
    net = make_net(make_league().edit(201, status="OUT"))
    relay = Relay(200)
    assert lineup(net, state_dir, relay) == 0
    assert relay.seen == [] and set(saved(state_dir)) == {"texts", "questionable"}


def test_f2_the_waiver_run_sends_what_is_kept_before_it_reads_anything(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league())
    state_dir.mkdir()
    row = {
        "key": "k1", "title": "Audible x: a lineup move",
        "text": "Audible x: a lineup move\n\nbody", "priority": "5",
        "first_tried": "2026-12-27T15:00:00Z",
    }
    (state_dir / "notified.json").write_text(
        json.dumps({"texts": ["k1"], "questionable": [], "unsent": [row]})
    )
    relay = Relay(200)
    run_waivers(
        WaiverOptions(leagues=(DAVIS,), state_dir=state_dir, now=NOW + timedelta(days=1)),
        transport=net.espn, notify_transport=relay.transport,
    )
    assert relay.seen == [(
        "Audible x: a lineup move", "5",
        "Audible x: a lineup move (sent late, first tried 2026-12-27T15:00:00Z)\n\nbody",
    )]
    assert saved(state_dir).get("unsent", []) == []


def test_f2_the_service_sends_what_is_kept_at_the_start_of_a_pass_even_under_stop(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    rig = T.Rig(state)
    relay = Relay(502)
    rig.service.notify_transport = relay.transport
    rig.e.frozen = True  # ESPN hiccup: the service notices it, and the relay refuses the notice
    rig.pass_()
    ((title, priority, body),) = relay.seen
    assert len(saved(state)["unsent"]) == 1

    rig.e.frozen = False
    (state / "STOP").write_text("2026-12-29T17:00:00Z lineup stopped\n", encoding="utf-8")
    relay.status = 200
    rig.pass_()  # STOP: no card work, but the kept notice goes first
    assert len(relay.seen) == 2
    assert relay.seen[1][:2] == (title, priority)
    assert first(relay.seen[1][2]).endswith("(sent late, first tried 2026-12-29T17:00:00Z)")
    assert first(relay.seen[1][2]).startswith(first(body))
    rig.pass_()
    assert len(relay.seen) == 2


# === F5: the first line names the first player ================================================


def test_f5_two_different_changes_have_different_titles_the_same_change_the_same(
    make_net: MakeNet, state_dir: Path, tmp_path: Path
) -> None:
    league = make_league().edit(201, status="OUT")
    net = make_net(league)
    relay = Relay()
    lineup(net, state_dir, relay)
    league.edit(301, status="OUT")  # a second starter goes Out later the same week
    lineup(net, state_dir, relay, now=NOW + timedelta(minutes=15))
    (t1, _, b1), (t2, _, b2) = relay.seen
    assert t1 != t2
    assert first(b1) == f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: " \
        "Fixture RB One out, Fixture RB Three in"
    assert first(b2) == f"Audible {DAVIS_NAME}: 2 lineup moves made, week 16: " \
        "Fixture WR One out, Fixture WR Four in"

    again = make_net(make_league().edit(201, status="OUT"))
    twin = Relay()
    lineup(again, tmp_path / "other", twin)
    assert twin.seen[0][0] == t1  # the same change, the same title


def test_f5_not_made_and_dry_run_notices_name_the_players_before_any_stop_suffix(
    make_net: MakeNet, state_dir: Path, tmp_path: Path
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    dry = Relay()
    lineup(net, state_dir, dry, apply=False)
    assert first(dry.seen[0][2]) == (
        f"Audible {DAVIS_NAME}: 2 lineup moves would be made, week 16 (dry run): "
        "Fixture RB One out, Fixture RB Three in"
    )
    other = tmp_path / "stopped"
    other.mkdir()
    (other / "STOP").write_text("2026-12-20T01:00:00Z boom\n", encoding="utf-8")
    stopped = Relay()
    lineup(net, other, stopped)
    assert first(stopped.seen[0][2]) == (
        f"Audible {DAVIS_NAME}: 2 lineup moves not made, week 16: "
        "Fixture RB One out, Fixture RB Three in (writes stopped: 2026-12-20T01:00:00Z boom)"
    )


def test_f5_a_single_move_names_the_player_in_and_more_moves_are_counted(
    make_net: MakeNet, state_dir: Path, tmp_path: Path
) -> None:
    net = make_net(make_league().edit(601, slot=20))  # the K slot is empty, a healthy K waits
    relay = Relay()
    lineup(net, state_dir, relay)
    assert first(relay.seen[0][2]) == (
        f"Audible {DAVIS_NAME}: 1 lineup move made, week 16: Fixture K in"
    )
    three = make_net(make_league().edit(601, slot=20, status="OUT").edit(202, proj=9.0)
                     .edit(203, proj=12.0))
    relay3 = Relay()
    lineup(three, tmp_path / "three", relay3)
    assert first(relay3.seen[-1][2]) == (
        f"Audible {DAVIS_NAME}: 3 lineup moves made, week 16: "
        "Fixture RB Two out, Fixture RB Three in (+1 more)"
    )


def test_f5_the_questionable_notice_names_its_first_player(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league().edit(301, status="QUESTIONABLE").edit(401, status="QUESTIONABLE"))
    relay = Relay()
    lineup(net, state_dir, relay, apply=False)
    assert first(relay.seen[0][2]) == (
        f"Audible {DAVIS_NAME}: 2 QUESTIONABLE starters, week 16: Fixture WR One (+1 more)"
    )


# === F6: STOP and the notice say what is known ================================================


def _answering(net: Net, status: int) -> httpx.BaseTransport:
    """ESPN as the fixtures answer it, except that the lineup write is answered *status*."""
    inner = net.espn

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "lm-api-writes.fantasy.espn.com":
            net.posts.append((str(request.url), json.loads(request.content)))
            return httpx.Response(status, json={"details": "x"})
        return inner.handle_request(request)

    return httpx.MockTransport(handler)


@pytest.mark.parametrize("status", [400, 401, 404, 409, 422, 499])
def test_f6_a_refused_write_says_nobody_was_moved(
    make_net: MakeNet, state_dir: Path, status: int
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    relay = Relay()
    assert lineup(net, state_dir, relay, transport=_answering(net, status)) == 3
    stop = (state_dir / "STOP").read_text(encoding="utf-8").splitlines()
    assert stop[0] == f"2026-12-27T16:00:00Z espn_davis_drive write answered HTTP {status}"
    assert not any("undo" in line or "the run moved" in line for line in stop)
    assert any(line.startswith("not made:") and "Fixture RB One" in line for line in stop[1:])
    body = relay.seen[0][2].splitlines()
    assert "undo" not in relay.seen[0][2] and "may have been made" not in relay.seen[0][2]
    assert "not made:" in body[2:]
    assert "Fixture RB One: RB -> BENCH (guard: Fixture RB One OUT)" in body[3:]


@pytest.mark.parametrize("status", [301, 302, 408, 500, 502, 503])
def test_f6_any_other_answer_says_the_change_may_have_been_made(
    make_net: MakeNet, state_dir: Path, status: int
) -> None:
    net = make_net(make_league().edit(201, status="OUT"))
    relay = Relay()
    assert lineup(net, state_dir, relay, transport=_answering(net, status)) == 3
    stop = (state_dir / "STOP").read_text(encoding="utf-8").splitlines()
    assert stop[0].endswith(f"write answered HTTP {status}")
    assert any("may have been made" in line and "ESPN app" in line for line in stop[1:])
    undo = [line for line in stop if line.startswith("undo:")]
    assert len(undo) == 2 and "Fixture RB One" in undo[0] and "back in RB (slot 2)" in undo[0]
    assert not any(line.startswith("not made:") for line in stop)
    body = relay.seen[0][2]
    assert "may have been made" in body and "ESPN app" in body
    assert "undo: Fixture RB One back to RB" in body and "not made:" not in body


@pytest.mark.parametrize("mode", ["ignore", "html", "raise"])
def test_f6_an_unreadable_or_unconfirmed_write_says_the_change_may_have_been_made(
    make_net: MakeNet, state_dir: Path, mode: str
) -> None:
    net = make_net(make_league(write_mode=mode).edit(201, status="OUT"))
    relay = Relay()
    assert lineup(net, state_dir, relay) == 3
    stop = (state_dir / "STOP").read_text(encoding="utf-8")
    assert "may have been made" in stop and "undo: put Fixture RB One" in stop
    assert "not made:" not in stop
    assert "may have been made" in relay.seen[0][2]


# === F3 (lineup-choice review): a moved player is not "left in" ================================


def _k_scenario() -> Any:
    # the K slot is empty and the only kicker is OUT on the bench; a +3.0 swap is due too
    return make_league().edit(601, slot=20, status="OUT").edit(202, proj=9.0).edit(203, proj=12.0)


def _odd(relay: Relay) -> tuple[str, str]:
    (found,) = [(t, b) for t, _, b in relay.seen if "lineup move" not in first(b)]
    return found


def test_f3_a_player_who_is_moved_into_a_slot_is_planned_not_left_in(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(_k_scenario())
    relay = Relay()
    assert lineup(net, state_dir, relay) == 0
    assert [i["playerId"] for i in net.posts[0][1]["items"]] == [202, 203, 601]  # he IS moved
    title, body = _odd(relay)
    tail = "planned for K; no healthy player is available to move there"
    assert title == f"Audible {DAVIS_NAME}: Fixture K OUT, {tail}, week 16"
    assert f"Fixture K OUT: {tail}" in body.splitlines()
    assert "no move was made for him" not in body and "still in" not in body
    assert "Fixture K: BENCH -> K" in "\n".join(b for _, _, b in relay.seen)  # the move line stays


def test_f3_the_same_line_is_built_in_a_dry_run_and_under_stop(
    make_net: MakeNet, state_dir: Path, tmp_path: Path
) -> None:
    net = make_net(_k_scenario())
    dry = Relay()
    lineup(net, state_dir, dry, apply=False)
    stopped_dir = tmp_path / "stopped"
    stopped_dir.mkdir()
    (stopped_dir / "STOP").write_text("2026-12-20T01:00:00Z boom\n", encoding="utf-8")
    stopped = Relay()
    lineup(net, stopped_dir, stopped)
    for relay in (dry, stopped):
        _, body = _odd(relay)
        assert "Fixture K OUT: planned for K; no healthy player is available to move there" in body
        assert "no move was made for him" not in body
    assert net.posts == []


def test_f3_a_player_who_cannot_be_replaced_is_still_left_in(
    make_net: MakeNet, state_dir: Path
) -> None:
    net = make_net(make_league().edit(501, proj=-1.0))  # the only D/ST: nobody to start
    relay = Relay()
    lineup(net, state_dir, relay)
    body = relay.seen[0][2]
    assert "still in" in body and "no move was made for him" in body
