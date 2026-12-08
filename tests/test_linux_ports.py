"""The scripts that were Windows-only: browser lookup, sim paths, diagnose-cockpit.sh."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("qa_browser", REPO / "scripts" / "qa_browser.py")
assert _spec and _spec.loader
qa_browser = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qa_browser)

EDGE = qa_browser.EDGE_CANDIDATES
CHROMIUM, CHROMIUM_BROWSER = "/usr/bin/chromium", "/usr/bin/chromium-browser"


def _find(platform: str, files: set[str], playwright: list[str], environ=None) -> str:
    return qa_browser.find_browser(
        platform=platform,
        environ=environ or {},
        exists=files.__contains__,
        find=lambda pattern: [p for p in playwright if Path(pattern).parts[-2] in Path(p).parts],
    )


def test_windows_picks_the_installed_browser_first() -> None:
    playwright = ["x/chromium-1/chrome-win64/chrome.exe"]
    assert _find("win32", set(EDGE), playwright) == EDGE[0]
    for path in EDGE:
        assert _find("win32", {path}, playwright) == path
    assert _find("win32", set(), playwright) == playwright[0]


def test_linux_picks_playwright_then_usr_bin() -> None:
    playwright = [
        "x/chromium-999/chrome-linux64/chrome",
        "x/chromium-1200/chrome-linux64/chrome",
    ]
    files = {*EDGE, CHROMIUM, CHROMIUM_BROWSER}
    assert _find("linux", files, playwright) == playwright[1]
    assert _find("linux", files, []) == CHROMIUM
    assert _find("linux", {CHROMIUM_BROWSER}, []) == CHROMIUM_BROWSER


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_nothing_found_names_every_place_looked(platform: str) -> None:
    looked: list[str] = []

    def missing(path: str) -> bool:
        looked.append(path)
        return False

    def none(pattern: str) -> list[str]:
        looked.append(pattern)
        return []

    with pytest.raises(SystemExit) as exc:
        qa_browser.find_browser(platform=platform, environ={}, exists=missing, find=none)
    expected = [*(EDGE if platform == "win32" else []), CHROMIUM, CHROMIUM_BROWSER]
    assert set(expected) <= set(looked)
    assert any("ms-playwright" in p for p in looked)
    for place in looked:
        assert place in str(exc.value)


def test_playwright_browsers_path_is_honoured() -> None:
    seen: list[str] = []
    with pytest.raises(SystemExit):
        qa_browser.find_browser(
            platform="linux",
            environ={"PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright"},
            exists=lambda _: False,
            find=lambda pattern: seen.append(pattern) or [],
        )
    assert seen and all(Path(p).parts[1] == "ms-playwright" for p in seen)


def test_qa_cockpit_delegates_to_the_shared_lookup() -> None:
    tree = ast.parse((REPO / "scripts" / "qa-cockpit.py").read_text(encoding="utf-8"))
    imported = {
        a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "qa_browser"
        for a in n.names
    }
    assert "find_browser" in imported
    assert not [
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "find_browser"
    ]


def test_no_drive_letter_goes_onto_sys_path() -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "*.py"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert tracked
    me = Path(__file__).resolve()
    offenders = [
        f"{name}:{number}"
        for name in tracked
        if (REPO / name).resolve() != me
        for number, line in enumerate((REPO / name).read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"sys\.path\.(insert|append)", line) and re.search(r"[A-Za-z]:[\\/]", line)
    ]
    assert offenders == []


def test_diagnose_cockpit_sh_parses_and_stops_only_its_own_process() -> None:
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash is not installed")
    script = "scripts/diagnose-cockpit.sh"
    subprocess.run([bash, "-n", script], cwd=REPO, check=True)
    text = (REPO / script).read_text(encoding="utf-8")
    assert not re.search(r"pkill|killall|taskkill|msedge", text)
    assert 'kill "$pid"' in text


@pytest.mark.skipif(sys.platform == "win32", reason="Windows drives the installed Edge")
@pytest.mark.skipif(
    os.environ.get("AUDIBLE_UI_REQUIRED", "1") != "1", reason="AUDIBLE_UI_REQUIRED is off"
)
def test_the_found_browser_serves_cdp(tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [qa_browser.find_browser(), "--headless=new", "--disable-gpu", "--no-first-run",
         *qa_browser.launch_flags(), f"--remote-debugging-port={port}",
         f"--user-data-dir={tmp_path}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 30
        while True:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/json/version", timeout=1
                ) as r:
                    assert json.load(r)["webSocketDebuggerUrl"]
                break
            except OSError:
                assert proc.poll() is None, f"browser exited {proc.returncode}"
                assert time.time() < deadline, "browser never served CDP"
                time.sleep(0.25)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
