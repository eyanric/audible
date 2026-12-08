"""Which Chromium the QA scripts and diagnose-cockpit.sh drive. Importing this does nothing.

    python scripts/qa_browser.py          the browser's path
    python scripts/qa_browser.py --flags  the extra launch flags for this platform
"""

from __future__ import annotations

import glob
import os
import re
import sys
from collections.abc import Callable, Mapping

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

SYSTEM_CANDIDATES = ["/usr/bin/chromium", "/usr/bin/chromium-browser"]


def _revision(path: str) -> int:
    m = re.search(r"chromium-(\d+)", path)
    return int(m.group(1)) if m else 0


def _playwright_patterns(platform: str, environ: Mapping[str, str]) -> list[str]:
    # Found on disk rather than by asking Playwright, which would start its driver process.
    if platform == "win32":
        default = os.path.join(environ.get("LOCALAPPDATA", ""), "ms-playwright")
        builds = ["chrome-win64/chrome.exe", "chrome-win/chrome.exe"]
    else:
        default = os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright")
        builds = ["chrome-linux64/chrome", "chrome-linux/chrome"]
    root = environ.get("PLAYWRIGHT_BROWSERS_PATH") or default
    return [os.path.join(root, "chromium-*", *b.split("/")) for b in builds]


def find_browser(
    platform: str = sys.platform,
    environ: Mapping[str, str] = os.environ,
    exists: Callable[[str], bool] = os.path.exists,
    find: Callable[[str], list[str]] = glob.glob,
) -> str:
    looked: list[str] = []
    for path in EDGE_CANDIDATES if platform == "win32" else []:
        looked.append(path)
        if exists(path):
            return path
    patterns = _playwright_patterns(platform, environ)
    looked.extend(patterns)
    builds = [path for pattern in patterns for path in find(pattern)]
    if builds:
        return max(builds, key=_revision)
    for path in SYSTEM_CANDIDATES:
        looked.append(path)
        if exists(path):
            return path
    raise SystemExit(
        "no Chromium browser found; QA needs one for CDP. Looked in:\n  " + "\n  ".join(looked)
    )


def launch_flags(platform: str = sys.platform) -> list[str]:
    # Playwright passes these itself; a Chromium started directly on a CI runner or in a pod
    # has no usable sandbox and a tiny /dev/shm. The pages driven are the local cockpit only.
    return [] if platform == "win32" else ["--no-sandbox", "--disable-dev-shm-usage"]


if __name__ == "__main__":
    print("\n".join(launch_flags()) if "--flags" in sys.argv[1:] else find_browser())
