# pyright: strict
"""``python -m audible.autopilot lineup`` argument handling."""

from __future__ import annotations

import argparse
import sys
import traceback
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from .run import EXIT_ERROR, LineupOptions, run_lineup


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    options = LineupOptions(
        leagues=tuple(args.league),
        apply=bool(args.apply),
        state_dir=args.state_dir,
        now=args.now,
    )
    try:
        return run_lineup(options)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
