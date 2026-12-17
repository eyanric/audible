"""``python -m audible.autopilot waivers``: its own claim flag, its exit codes, the entry point."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from audible.autopilot import cli
from audible.autopilot.waiver_run import WaiverOptions, run_waivers


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> list[WaiverOptions]:
    seen: list[WaiverOptions] = []

    def fake_run(options: WaiverOptions) -> int:
        seen.append(options)
        return 0

    monkeypatch.setattr(cli, "run_waivers", fake_run)
    return seen


def test_defaults_are_a_dry_run_in_the_local_state_dir(captured: list[WaiverOptions]) -> None:
    assert cli.main(["waivers", "--league", "espn_davis_drive"]) == 0
    (options,) = captured
    assert options.leagues == ("espn_davis_drive",)
    assert options.apply_claims is False  # without --apply-claims nothing is written
    assert options.state_dir == Path("autopilot-state") and options.now is None


def test_arguments_are_parsed(captured: list[WaiverOptions], tmp_path: Path) -> None:
    argv = [
        "waivers", "--league", "espn_davis_drive", "--league", "espn_green_hope",
        "--apply-claims", "--state-dir", str(tmp_path), "--now", "2026-12-29T15:00:00",
    ]
    assert cli.main(argv) == 0
    (options,) = captured
    assert options.leagues == ("espn_davis_drive", "espn_green_hope")
    assert options.apply_claims is True and options.state_dir == tmp_path
    assert options.now == datetime(2026, 12, 29, 15, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "argv",
    [
        ["waivers", "--league", "espn_davis_drive", "--apply"],
        ["waivers", "--league", "espn_davis_drive", "--appl"],  # no abbreviation of the claim flag
        ["waivers", "--league", "espn_davis_drive", "--apply=1"],
    ],
)
def test_waivers_rejects_apply_flag(argv: list[str], captured: list[WaiverOptions]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    assert captured == []


def test_the_lineup_command_still_takes_apply() -> None:
    parsed = cli.build_parser().parse_args(["lineup", "--league", "x", "--apply"])
    assert parsed.apply is True
    with pytest.raises(SystemExit):  # and the claim flag belongs to waivers only
        cli.build_parser().parse_args(["lineup", "--league", "x", "--apply-claims"])


@pytest.mark.parametrize("argv", [["waivers"], ["waivers", "--league", "x", "--now", "soon"]])
def test_bad_arguments_exit_2(argv: list[str], captured: list[WaiverOptions]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2 and captured == []


def test_unknown_and_non_espn_leagues_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_waivers(WaiverOptions(("no_such_league",), state_dir=tmp_path)) == 2
    assert run_waivers(WaiverOptions(("sleeper_boyfun",), state_dir=tmp_path)) == 2
    err = capsys.readouterr().err
    assert "unknown league: no_such_league" in err
    assert "league sleeper_boyfun is sleeper; the autopilot is ESPN only" in err
    assert list(tmp_path.iterdir()) == []  # refused before anything was created


def test_module_entry_point_help_and_apply_refusal() -> None:
    base = [sys.executable, "-m", "audible.autopilot", "waivers"]
    out = subprocess.run([*base, "--help"], capture_output=True, text=True, check=False)
    assert out.returncode == 0 and "--apply-claims" in out.stdout
    assert "--state-dir" in out.stdout and "--now" in out.stdout
    bad = subprocess.run(
        [*base, "--league", "espn_davis_drive", "--apply"],
        capture_output=True, text=True, check=False,
    )
    assert bad.returncode == 2 and "unrecognized arguments: --apply" in bad.stderr
