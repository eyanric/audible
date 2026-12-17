"""``python -m audible.autopilot lineup``: arguments, exit codes, and the module entry point."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from audible.autopilot import cli
from audible.autopilot.run import LineupOptions


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list[LineupOptions]:
    seen: list[LineupOptions] = []

    def fake_run(options: LineupOptions) -> int:
        seen.append(options)
        return 0

    monkeypatch.setattr(cli, "run_lineup", fake_run)
    return seen


def test_defaults_are_a_dry_run_in_the_local_state_dir(captured: list[LineupOptions]) -> None:
    assert cli.main(["lineup", "--league", "espn_davis_drive"]) == 0
    (options,) = captured
    assert options.leagues == ("espn_davis_drive",)
    assert options.apply is False  # without --apply nothing is written
    assert options.state_dir == Path("autopilot-state")
    assert options.now is None


def test_arguments_are_parsed(captured: list[LineupOptions], tmp_path: Path) -> None:
    argv = [
        "lineup", "--league", "espn_davis_drive", "--league", "espn_green_hope", "--apply",
        "--state-dir", str(tmp_path), "--now", "2026-12-27T16:00:00",
    ]
    assert cli.main(argv) == 0
    (options,) = captured
    assert options.leagues == ("espn_davis_drive", "espn_green_hope")
    assert options.apply is True and options.state_dir == tmp_path
    assert options.now == datetime(2026, 12, 27, 16, 0, tzinfo=UTC)  # naive means UTC


def test_now_keeps_an_explicit_offset(captured: list[LineupOptions]) -> None:
    cli.main(["lineup", "--league", "x", "--now", "2026-12-27T11:00:00-05:00"])
    (options,) = captured
    assert options.now == datetime(2026, 12, 27, 11, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert options.now == datetime(2026, 12, 27, 16, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "argv", [["lineup"], ["lineup", "--league", "x", "--now", "tomorrow"], []]
)
def test_bad_arguments_exit_2(argv: list[str], captured: list[LineupOptions]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    assert captured == []


def test_an_unexpected_error_prints_the_traceback_and_exits_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_options: LineupOptions) -> int:
        raise RuntimeError("kaboom")

    monkeypatch.setattr(cli, "run_lineup", boom)
    assert cli.main(["lineup", "--league", "espn_davis_drive"]) == 1
    assert "RuntimeError: kaboom" in capsys.readouterr().err


@pytest.mark.parametrize("league", ["sleeper_boyfun", "no_such_league"])
def test_a_league_that_is_not_espn_is_refused(league: str, tmp_path: Path) -> None:
    """Run as the CronJob will: ``python -m audible.autopilot``. It exits before any network."""
    done = subprocess.run(
        [sys.executable, "-m", "audible.autopilot", "lineup", "--league", league,
         "--state-dir", str(tmp_path / "state")],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 2
    assert not (tmp_path / "state").exists()  # refused before anything was touched
    assert league in done.stderr


def test_help_documents_the_flags() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "audible.autopilot", "lineup", "--help"],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0
    for flag in ("--league", "--apply", "--state-dir", "--now"):
        assert flag in done.stdout
