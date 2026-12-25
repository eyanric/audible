"""Every gate in this package is slow-marked and offline.

The mark is applied here rather than on each test so that adding a gate cannot forget it
and quietly grow the fast suite that gates Tuesday.

A gate that cannot run because the git-ignored pinned data (data/sim-cache, data/cache) is not
on this machine is SKIPPED, not failed, so a clean checkout's red is only real red. The
conversion is narrow on purpose -- see `_missing_pin`. Set AUDIBLE_SIM_PINS=1 on a machine
that should hold the data and nothing is converted.
"""

from __future__ import annotations

import os

import pytest

from .room import MissingPin


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        item.add_marker(pytest.mark.slow)


def _missing_pin(exc: BaseException | None) -> MissingPin | None:
    """The MissingPin behind *exc* if the test failed ONLY because pinned data is absent.

    Looks at the exception itself and its explicit ``__cause__`` chain (``raise ... from``).
    Never ``__context__``: an AssertionError raised while a MissingPin was merely being
    handled is a real failure that happens to sit beside one.
    """
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, MissingPin):
            # If any path exists the data IS here and the failure is something else.
            return None if any(p.exists() for p in exc.paths) else exc
        seen.add(id(exc))
        exc = exc.__cause__
    return None


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    outcome = yield
    report = outcome.get_result()
    if os.environ.get("AUDIBLE_SIM_PINS") == "1":
        return
    if not report.failed or report.when not in ("setup", "call") or call.excinfo is None:
        return
    pin = _missing_pin(call.excinfo.value)
    if pin is None:
        return
    paths = ", ".join(str(p) for p in pin.paths)
    path, lineno, _name = item.location
    report.outcome = "skipped"
    report.longrepr = (path, lineno, f"Skipped: pinned data absent: {paths}")
