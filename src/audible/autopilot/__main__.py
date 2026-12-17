# pyright: strict
"""Entry point: ``python -m audible.autopilot lineup --league <key> [--apply]``
(and ``waivers --league <key> [--apply-claims]``)."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
