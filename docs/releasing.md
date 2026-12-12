# Releasing

The version lives in four places, and `tests/test_version.py` checks that they agree:

- `pyproject.toml` (`[project] version`)
- `src/audible/__init__.py` (`__version__`)
- `uv.lock` (the `audible` entry)
- `VERSION` (read by Haven's publisher at the release commit)

A release moves what is under `Unreleased` in `CHANGELOG.md` into a dated `## [X.Y.Z] - YYYY-MM-DD`
section and adds `docs/release-notes/vX.Y.Z.md`.

A job never tags or pushes. Haven's lane controller tags and publishes the GitHub Release once the train's release entry ends done.
