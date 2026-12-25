"""FastAPI cockpit. One page, one poll loop, served from memory.

Two independent cadences, deliberately uncoupled: the service polls Sleeper every 5s in a
background thread, and the browser polls ``/api/state`` every 2s. A request never waits on an
upstream call, so a slow or failing Sleeper cannot make the page hang -- it only makes the
staleness indicator climb, which is exactly the information the user needs.
"""

from __future__ import annotations

import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from ..config.schema import LeagueConfig
from ..draft.service import CockpitService
from .state import build_state

log = logging.getLogger("audible.cockpit")

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX = STATIC_DIR / "index.html"

# Beyond this the cached board is too old to bet a pick on; /healthz starts failing.
BOARD_MAX_AGE_S = 12 * 3600


class PlayerRef(BaseModel):
    player_id: str | None = None


def _answer(service: CockpitService, kind: str, player_id: str | None, done: bool) -> dict:
    """The state, plus what the request itself did (review F9 of 2026-12-25).

    Both routes answer 200 with the whole state whether or not a pick was recorded or undone
    -- a player the feed already delivered, a full draft, a pick the feed took over -- so the
    page could not tell "recorded" from "nothing happened" and worded its note and kept its
    Undo stack from the browser's own guess. `action` is that answer, straight from what
    `mark_taken` / `undo_taken` returned. GET /api/state has no such key: it is not an answer.
    """
    return {
        **build_state(service),
        "action": {"kind": kind, "player_id": player_id, "done": done},
    }


# Why the last `_build_news_poller` call returned None while polling was asked for. A side
# channel because that function's contract (a poller or None) is what the tests patch.
_news_start_failure: str | None = None


def _start_failure_reason(exc: Exception) -> str:
    """What /healthz may say about a failed start: no path from this machine, no token.

    An OSError's message carries the file name, so only its type and `strerror` are used.
    Anything else keeps its message with absolute paths blanked and its length capped.
    """
    if isinstance(exc, OSError) and exc.strerror:
        return f"{type(exc).__name__}: {exc.strerror}"
    text = re.sub(r"(?<![\w.])(?:[A-Za-z]:)?[\\/][^\s'\"),;]+", "<path>", str(exc))
    return f"{type(exc).__name__}: {text}"[:200]


def _build_news_poller(service: CockpitService):
    """A NewsPoller, or None when polling is off or its inputs are missing.

    Every failure here returns None rather than raising: news arriving is a convenience,
    and the cockpit must start on a draft night whether or not it does. The reason is kept
    in `_news_start_failure` so /healthz can say why polling is not running.
    """
    global _news_start_failure
    from ..news.poll import NewsPoller, poll_enabled

    _news_start_failure = None
    if not poll_enabled():
        return None
    try:
        from ..news.entities import load_index

        board = service.board
        roster = {e.player_id for e in board.entries} if board and board.entries else None
        return NewsPoller(index=load_index(roster))
    except Exception as exc:  # noqa: BLE001 -- never let news stop the cockpit from starting
        log.warning("news polling requested but could not start: %s", exc)
        _news_start_failure = _start_failure_reason(exc)
        return None


def create_app(
    service: CockpitService, *, warm: bool = True, mcp_token: str | None = None
) -> FastAPI:
    # News is a passenger, never a driver: it is started after the board is warm, it is off
    # unless AUDIBLE_NEWS_POLL=1, and nothing it does can fail a request or move a number.
    global _news_start_failure
    _news_start_failure = None
    poller = _build_news_poller(service)
    news_off = {"enabled": False}
    if poller is None:
        from ..news.poll import poll_enabled

        if poll_enabled():
            # Asked for and not running: "disabled" would be a false report.
            news_off = {"enabled": True, "started": False,
                        "error": _news_start_failure or "polling did not start"}

    @asynccontextmanager
    async def cockpit_lifespan(app: FastAPI):
        service.restore()
        if warm:
            service.warm_board()
            service.start()
        if poller is not None:
            poller.start()
        yield
        if poller is not None:
            poller.stop()
        service.stop()

    # MCP rides the SAME process and the SAME service instance as the UI. Its session manager
    # needs its own lifespan, so the two are combined rather than one replacing the other --
    # dropping either leaves a half-initialised server that fails at the first tool call.
    from fastmcp.utilities.lifespan import combine_lifespans

    from .mcp import build_mcp

    mcp_app = build_mcp(service, auth_token=mcp_token).http_app(path="/")
    app = FastAPI(
        title="audible cockpit", docs_url=None, redoc_url=None,
        lifespan=combine_lifespans(cockpit_lifespan, mcp_app.lifespan),
    )
    app.mount("/mcp", mcp_app)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(INDEX, media_type="text/html")

    @app.get("/api/state")
    def api_state() -> JSONResponse:
        return JSONResponse(build_state(service))

    @app.post("/api/taken")
    def api_taken(ref: PlayerRef) -> JSONResponse:
        if ref.player_id:
            # Same rule as the `mark_taken` tool: an id off the board is not a pick. 422 with
            # a `detail`, because the page shows a failed mark for any answer that is not ok.
            from .mcp import unknown_id_message

            problem = unknown_id_message(service, ref.player_id)
            if problem is not None:
                raise HTTPException(status_code=422, detail=problem)
            done = service.mark_taken(ref.player_id)
        else:
            done = False
        return JSONResponse(_answer(service, "mark", ref.player_id, done))

    @app.post("/api/taken/undo")
    def api_taken_undo(ref: PlayerRef) -> JSONResponse:
        done = service.undo_taken(ref.player_id) is not None
        return JSONResponse(_answer(service, "undo", ref.player_id, done))

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        """Liveness is not the question -- a live process serving a stale board is the danger."""
        # A dead feed deliberately does NOT fail this (review 2026-12-25, finding 5): Haven
        # uses it as the readiness probe, and a 503 would pull the page mid-draft while the
        # draft is being mirrored by hand. Feed health is reported in the body instead.
        board = service.board
        age = service.health.age_s()
        problems: list[str] = []
        if board is None:
            problems.append(service.board_error or "board not built")
        elif not board.entries:
            problems.append("board is empty")
        if age is not None and age > BOARD_MAX_AGE_S:
            problems.append(f"last successful poll {age:.0f}s ago")

        # Where the board's inputs came from and how old they are. On draft night a board
        # built from a three-week-old cache is a different thing to trust than one built
        # ten minutes ago, and the difference must be visible without reading logs.
        from ..adapters.nflverse import cache_summary

        data = cache_summary()

        body: dict[str, Any] = {
            "ok": not problems,
            "problems": problems,
            "players": len(board.entries) if board else 0,
            "sync_age_s": round(age, 1) if age is not None else None,
            "sync_status": service.health.status(),
            "draft_id": service.session.draft_id,
            "picks": len(service.session.picks),
            "data": {
                "sources": data["keys"],
                "oldest_age_s": data["oldest_age_s"],
                "newest_age_s": data["newest_age_s"],
                "from_disk": data["from_disk"],
                "from_network": data["from_network"],
                "origin": (
                    "disk" if data["from_network"] == 0 and data["from_disk"] else
                    "network" if data["from_disk"] == 0 and data["from_network"] else
                    "mixed" if data["from_disk"] or data["from_network"] else "none"
                ),
            },
        }
        # Reporting, NOT readiness. `problems` is deliberately not appended to: a dead news
        # website must never be able to make the cockpit look unhealthy on a draft night.
        if poller is not None:
            try:
                body["news"] = poller.health()
            except Exception as exc:  # noqa: BLE001 -- health must not fail on a side channel
                body["news"] = {"error": str(exc)}
        else:
            body["news"] = news_off
        return JSONResponse(body, status_code=200 if not problems else 503)

    return app


def serve(
    config: LeagueConfig,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    draft_id: str | None = None,
    slot: int | None = None,
    user_name: str | None = None,
) -> None:
    import uvicorn

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s | %(message)s"
    )
    # TWO CHANNELS, NOT ONE, and collapsing them was the defect. An explicit --slot is an
    # operator instruction and still outranks the platform. The config seat is a FALLBACK --
    # `schema.py` has always documented it that way -- so it is handed over separately and is
    # used only when the live derivation says nothing.
    #
    # They were the same argument until 2026-09-07, which meant a config value beat a live
    # one. Green Hope is the case: the commissioner re-drew the pick order, ESPN said seat 6,
    # the config still said 1, and the cockpit served 1 for hours while logging the
    # disagreement it was ignoring.
    service = CockpitService(
        config, draft_id=draft_id,
        slot_override=slot, slot_fallback=config.draft_slot, user_name=user_name,
    )
    if slot is not None:
        log.info("draft slot OVERRIDDEN to %s by --slot; this beats the live pick order", slot)
    elif config.draft_slot is not None:
        log.info("draft slot fallback %s from %s.draft_slot; the live derivation wins "
                 "whenever it resolves", config.draft_slot, config.key)
    token = os.environ.get("MCP_AUTH_TOKEN") or None
    app = create_app(service, mcp_token=token)
    log.info("cockpit for [%s] %s -> http://%s:%d", config.key, config.name, host, port)
    # No app-level bearer is the EXPECTED state, not a problem: the public route is gated by
    # mcp-auth-proxy (GitHub OAuth) at the edge, and the LAN address is deliberately open, same
    # trust model as everything else on this network. A permanent scary warning during normal
    # operation only teaches you to stop reading the logs.
    log.info(
        "MCP at http://%s:%d/mcp  (%s)", host, port,
        "app-level bearer configured from MCP_AUTH_TOKEN" if token
        else "no app-level bearer; auth is expected at the proxy (LAN access is open)",
    )
    uvicorn.run(app, host=host, port=port, log_level="warning")
