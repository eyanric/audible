# 20822 gates

Baseline (untouched code): tests/autopilot 354 passed.

G1 red first: the 71 tests of tests/autopilot/test_autopilot_odd_answers.py on the UNTOUCHED src/ (src stashed,
test file kept): 44 fail (red-before.txt), 27 pass (green-before.txt: controls and guards of answers that were
already right, e.g. an Out starter ESPN has locked gets no line, a known consolation tier stays silent).

G2 failure injection: 50 one-fix-at-a-time reversals (each applied alone, the new test file run, the source
restored byte for byte afterwards); every one fails at least one new test (injections.txt). The first pass had
three that failed none (gather's own pass-through of the set to the solver and to the candidate filter, and a
badly built "odd lines join the moves notice" mutation): two tests and a better mutation were added, and the
whole list was run again: 50 of 50.

G3 ordinary answers: the 354 existing tests in tests/autopilot pass without an edit (no existing test file
changed); tests/autopilot now 425 passed.
Full suite: 1012 passed, 5 skipped, 1 xfailed, 0 failed.

Lint: ruff check src tests/autopilot clean; ruff check . has the one error it has on the base (sim/runner.py).
pyright (uvx, --pythonpath .venv): only the 11 polars-import errors that exist without the nflverse extra.
