# Releasing

The version lives in three places, and `tests/test_version.py` checks that they agree:

- `pyproject.toml` (`[project] version`)
- `src/audible/__init__.py` (`__version__`)
- `uv.lock` (the `audible` entry)

A release moves what is under `Unreleased` in `CHANGELOG.md` into a dated `## [X.Y.Z] - YYYY-MM-DD`
section and adds `docs/release-notes/vX.Y.Z.md`.

A job never tags or pushes. The runner publishes the GitHub Release from a release entry.
