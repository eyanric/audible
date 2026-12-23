# pyright: strict
"""``python -m audible.autopilot lineup|waivers|waiver-service`` argument handling."""

from __future__ import annotations

import argparse
import sys
import traceback
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from .run import EXIT_ERROR, LineupOptions, run_lineup
from .waiver_run import WaiverOptions, run_waivers


def _iso_time(text: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO time: {text!r}") from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m audible.autopilot",
        description="Audible's ESPN autopilot (pitch docs/pitches/espn-autopilot.md).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    lineup = sub.add_parser(
        "lineup",
        help="set Eric's ESPN lineups (a dry run unless --apply)",
        description=(
            "Read each league's week, bench anyone Out / on bye / projected 0, and otherwise "
            "start the best legal lineup. Exits 0 normally, 1 on an unexpected error, 2 on "
            "bad arguments, 3 when writes were stopped this run."
        ),
    )
    lineup.add_argument(
        "--league", action="append", required=True, metavar="KEY",
        help="league key (leagues/*.toml), ESPN only; repeatable",
    )
    lineup.add_argument(
        "--apply", action="store_true",
        help="write the lineup to ESPN. Without it nothing is written (a dry run)",
    )
    lineup.add_argument(
        "--state-dir", type=Path, default=Path("autopilot-state"), metavar="DIR",
        help="STOP file, schedule cache, notified.json and log/ live here "
        "(default ./autopilot-state; created if missing)",
    )
    lineup.add_argument(
        "--now", type=_iso_time, default=None, metavar="ISO",
        help="pretend it is this time (tests and replays only); UTC unless it has an offset",
    )

    waivers = sub.add_parser(
        "waivers",
        # `--apply` would otherwise abbreviate to `--apply-claims`: it must be refused instead.
        allow_abbrev=False,
        help="file Eric's ESPN waiver claims (a dry run unless --apply-claims)",
        description=(
            "Rank free agents against Eric's droppable bench players. A waiver add becomes a "
            "claim; an immediate free-agent add is only suggested. Runs whenever started (no "
            "kickoff gate) but files nothing once the week's games have begun. Exits 0 "
            "normally, 1 on an unexpected error, 2 on bad arguments, 3 when claims were "
            "stopped this run."
        ),
    )
    waivers.add_argument(
        "--league", action="append", required=True, metavar="KEY",
        help="league key (leagues/*.toml), ESPN only; repeatable",
    )
    waivers.add_argument(
        "--apply-claims", action="store_true",
        help="file the claims with ESPN. Without it nothing is written (a dry run)",
    )
    waivers.add_argument(
        "--state-dir", type=Path, default=Path("autopilot-state"), metavar="DIR",
        help="STOP, STOP-CLAIMS, claims.json, notified.json and log/ live here "
        "(default ./autopilot-state; created if missing)",
    )
    waivers.add_argument(
        "--now", type=_iso_time, default=None, metavar="ISO",
        help="pretend it is this time (tests and replays only); UTC unless it has an offset",
    )

    service = sub.add_parser(
        "waiver-service",
        # `--apply` must be refused, not abbreviated to `--apply-claims`
        allow_abbrev=False,
        help="the waiver card service: one Discord card per league per week (long-running)",
        description=(
            "Post one Discord card per league per week through Haven's relay (AUDIBLE_PROMPT_URL), "
            "listen for Eric's taps on POST /answer, and file the approved claims. A claim is "
            "filed only after Approve, with the drop and adds Eric last saw, before the cutoff, "
            "and read back by id. Without --apply-claims nothing is ever written to ESPN. "
            "Environment: AUDIBLE_PROMPT_URL (required), AUDIBLE_CALLBACK_URL (default "
            "http://audible-waivers.audible.svc.cluster.local/answer), AUDIBLE_NOTIFY_URL, and "
            "each league's ESPN cookies. Exits 2 on bad arguments."
        ),
    )
    service.add_argument(
        "--league", action="append", required=True, metavar="KEY",
        help="league key (leagues/*.toml), ESPN only; repeatable",
    )
    service.add_argument(
        "--state-dir", type=Path, required=True, metavar="DIR",
        help="STOP, STOP-CLAIMS, waiver-cards.json, claims.json, notified.json, "
        "projection-history.json and log/ live here",
    )
    service.add_argument(
        "--port", type=int, default=8080, metavar="N",
        help="port for POST /answer and GET /healthz (default 8080)",
    )
    service.add_argument(
        "--apply-claims", action="store_true",
        help="file approved claims with ESPN. Without it nothing is written (a dry run)",
    )
    service.add_argument(
        "--every-minutes", type=int, default=60, metavar="N",
        help="minutes between passes (default 60; a pass also runs at start)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "waiver-service":
            from .waiver_service import ServiceOptions, serve

            return serve(
                ServiceOptions(
                    leagues=tuple(args.league),
                    state_dir=args.state_dir,
                    port=args.port,
                    apply_claims=bool(args.apply_claims),
                    every_minutes=args.every_minutes,
                )
            )
        if args.command == "waivers":
            return run_waivers(
                WaiverOptions(
                    leagues=tuple(args.league),
                    apply_claims=bool(args.apply_claims),
                    state_dir=args.state_dir,
                    now=args.now,
                )
            )
        return run_lineup(
            LineupOptions(
                leagues=tuple(args.league),
                apply=bool(args.apply),
                state_dir=args.state_dir,
                now=args.now,
            )
        )
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
