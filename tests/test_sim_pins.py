"""sim/conftest.py turns "the git-ignored pinned data is absent" into a skip, and nothing else.

Each case runs a throwaway gate in a SUBPROCESS: importing `sim` rebinds the cache folder
(`audible.adapters.cache.DEFAULT_CACHE_DIR`) for the whole process, and in-process pytester
would do exactly that to every other test. AUDIBLE_SIM_CACHE points the child at an empty
folder in tmp_path so it never touches the real caches.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_HEADER = """
import json
from sim import room
from sim.room import MissingPin
"""


def _run(tmp_path: Path, body: str, *, strict: bool = False) -> tuple[int, str]:
    cache = tmp_path / "sim-cache"
    cache.mkdir()
    gate = tmp_path / "test_throwaway.py"
    gate.write_text(_HEADER + textwrap.dedent(body))
    env = {k: v for k, v in os.environ.items() if k != "AUDIBLE_SIM_PINS"}
    env["AUDIBLE_SIM_CACHE"] = str(cache)
    if strict:
        env["AUDIBLE_SIM_PINS"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "sim.conftest", "-m", "slow",
         "-p", "no:cacheprovider", "-rsfE", str(gate)],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=240, check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


_MISSING = """
def test_gate():
    room.resolve_input("nflverse/never_pinned.parquet")
"""


def test_a_missing_pin_is_skipped_with_its_paths_in_the_reason(tmp_path: Path) -> None:
    code, out = _run(tmp_path, _MISSING)
    assert code == 0, out
    assert "1 skipped" in out, out
    assert "pinned data absent" in out, out
    assert str(tmp_path / "sim-cache" / "nflverse" / "never_pinned.parquet") in out, out
    assert str(REPO / "data" / "cache" / "nflverse" / "never_pinned.parquet") in out, out


def test_the_strict_switch_makes_a_missing_pin_fail(tmp_path: Path) -> None:
    code, out = _run(tmp_path, _MISSING, strict=True)
    assert code == 1, out
    assert "1 failed" in out and "MissingPin" in out, out


def test_a_plain_file_not_found_error_still_fails(tmp_path: Path) -> None:
    code, out = _run(
        tmp_path,
        """
        def test_gate():
            raise FileNotFoundError("sim/data/ffa/raw_stats_2019_wk0.csv is not on disk")
        """,
    )
    assert code == 1, out
    assert "1 failed" in out and "skipped" not in out, out


def test_an_assertion_raised_while_a_missing_pin_is_handled_still_fails(tmp_path: Path) -> None:
    # `__context__` is not `__cause__`: the missing pin here is only being handled.
    code, out = _run(
        tmp_path,
        """
        def test_gate():
            try:
                room.resolve_input("nflverse/never_pinned.parquet")
            except MissingPin:
                assert False, "a real defect found while a pin happened to be absent"
        """,
    )
    assert code == 1, out
    assert "1 failed" in out and "skipped" not in out, out


def test_an_assertion_error_still_fails(tmp_path: Path) -> None:
    code, out = _run(
        tmp_path,
        """
        def test_gate():
            assert 1 == 2
        """,
    )
    assert code == 1, out
    assert "1 failed" in out and "skipped" not in out, out


def test_a_pin_that_exists_but_is_corrupt_still_fails(tmp_path: Path) -> None:
    code, out = _run(
        tmp_path,
        """
        def test_gate():
            (room.SIM_CACHE / "corrupt.json").write_text("{not json")
            path, _root = room.resolve_input("corrupt.json")
            json.loads(path.read_text())
        """,
    )
    assert code == 1, out
    assert "1 failed" in out and "JSONDecodeError" in out and "skipped" not in out, out


def test_an_explicit_cause_that_is_a_missing_pin_is_skipped(tmp_path: Path) -> None:
    code, out = _run(
        tmp_path,
        """
        def test_gate():
            try:
                room.resolve_input("nflverse/never_pinned.parquet")
            except MissingPin as exc:
                raise RuntimeError("could not load the board") from exc
        """,
    )
    assert code == 0, out
    assert "1 skipped" in out and "pinned data absent" in out, out


_REFUSED_FROM_A_PIN = """
def test_gate():
    try:
        room.resolve_input("nflverse/never_pinned.parquet")
    except MissingPin as exc:
        raise SystemExit("PREFLIGHT FAILED: a pinned input is absent") from exc
"""


def test_a_refusal_raised_from_a_missing_pin_is_skipped(tmp_path: Path) -> None:
    # What `runner.preflight` does: a SystemExit whose explicit cause is the MissingPin.
    code, out = _run(tmp_path, _REFUSED_FROM_A_PIN)
    assert code == 0, out
    assert "1 skipped" in out and "pinned data absent" in out, out
    assert str(tmp_path / "sim-cache" / "nflverse" / "never_pinned.parquet") in out, out


def test_a_refusal_raised_from_a_missing_pin_fails_with_the_strict_switch(tmp_path: Path) -> None:
    code, out = _run(tmp_path, _REFUSED_FROM_A_PIN, strict=True)
    assert code == 1, out
    assert "1 failed" in out and "skipped" not in out, out


def test_a_refusal_that_hides_its_cause_still_fails(tmp_path: Path) -> None:
    # `from None` is the old preflight: the cause is gone, so the failure cannot be told apart.
    code, out = _run(
        tmp_path,
        """
        def test_gate():
            try:
                room.resolve_input("nflverse/never_pinned.parquet")
            except MissingPin:
                raise SystemExit("PREFLIGHT FAILED") from None
        """,
    )
    assert code == 1, out
    assert "1 failed" in out and "skipped" not in out, out
