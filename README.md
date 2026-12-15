# audible

A personal, self-hosted fantasy-football decision engine for a fixed set of redraft leagues.
It values the same player differently in each league, because each league's scoring and roster
structure is data in `leagues/*.toml` and the value engine derives replacement levels and
scarcity from that data. It serves a draft-day cockpit (web page) and an MCP endpoint, and it
never calls a language model: all numbers are deterministic Python.

Version 0.4.1 (`VERSION`). All four 2026 drafts are over; see [docs/STATE.md](docs/STATE.md)
for current status and open items.

## Leagues

| config | platform | shape |
|---|---|---|
| `sleeper_boyfun` | Sleeper | 10 teams, half-PPR, superflex, IDP |
| `espn_danger_zone` | ESPN | 10 teams, full PPR |
| `espn_davis_drive` | ESPN | 8 teams, 1-QB, half-PPR for WR/TE |
| `espn_green_hope` | ESPN | 8 teams, 1-QB, standard scoring (no PPR) |

Details and verified platform facts are in [docs/STATE.md](docs/STATE.md).

## Principles

1. **Config-driven.** Scoring, slots and slot eligibility live in `leagues/*.toml`, validated
   by `src/audible/config/schema.py`. Logic has no per-league branches.
2. **Deterministic math.** Scoring, VORP, projection blending and ordering are pure, tested
   Python. `audible` makes no model calls and holds no API key.
3. **Adapter isolation.** Each data source sits behind `src/audible/adapters/`.
4. **Read-only.** Nothing writes to Sleeper, ESPN or nflverse. Secrets come from `.env`.
5. **Opportunity over production.** Volume and role inputs lead the box score.

[CLAUDE.md](CLAUDE.md) holds the full project context for coding sessions.

## Run it

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/). The live commands also need network
access to Sleeper, ESPN and nflverse hosts.

```bash
uv sync --extra nflverse     # --extra nflverse is needed for serve, live, draft, cheatsheet
uv run audible configs       # validate and summarise every league config
uv run audible serve --league sleeper_boyfun            # cockpit on 127.0.0.1:8080
uv run audible serve --league sleeper_boyfun --port 8081 --host 0.0.0.0
```

`serve` shows one league at a time. It serves `/` (the cockpit), `/api/state`, `POST /api/taken` and
`POST /api/taken/undo`, `/healthz` (200 when the board is ready, 503 while it is not) and the MCP endpoint at `/mcp`.

The `Dockerfile` builds one image, run as user `audible` on port 8080, whose default command is
`audible serve --league sleeper_boyfun --host 0.0.0.0 --port 8080`. Override the command to
serve another league. `leagues/` is copied into the image, so a new league file needs a new
image. `data/cache` inside the container holds the board cache and draft state.
`.github/workflows/image.yml` builds it on pull requests that touch the build inputs and boots
that local build to check `/healthz` and `/`. On pushes to `main` it also publishes
`ghcr.io/eyanric/audible` tagged `sha-<commit>` and `latest`, and boots the published image
with the same checks.

### Commands

`uv run audible <command> --help` lists each one's options.

| command | what it does |
|---|---|
| `configs` | validate and summarise league configs |
| `verify-scoring <league>` | compare config scoring and structure with the live league (network) |
| `verify-actuals <league>` | recompute a finished season against ESPN's totals (ESPN leagues, secrets) |
| `vorp <league>` | replacement baselines and VORP |
| `serve --league <league>` | the draft-day cockpit |
| `live <league> --slot N` | live draft decision view in the terminal |
| `refresh-data [league]` | pull every board input to disk so `serve` can run offline |
| `cheatsheet`, `draft`, `byes`, `crosswalk`, `snapshot` | pre-draft reports and data capture |
| `anchoring`, `draft-quality`, `rank-check`, `backtest`, `idp-stickiness`, `injury-coverage` | analysis and gates |
| `news probe\|poll\|show\|stats` | news ingestion; display only, never ranks |

## Secrets and environment

Copy `.env.example` to `.env` (git-ignored) and fill it in. The code reads:

| variable | use |
|---|---|
| `ESPN_SWID`, `ESPN_S2` | ESPN cookies for the default account (leagues `6012`, `485267278`); SWID keeps its braces |
| `ESPN_SWID_ESPN2`, `ESPN_S2_ESPN2` | second ESPN account, named by `espn_green_hope.toml` |
| `MCP_AUTH_TOKEN` | optional bearer token for `/mcp`; empty means no app-level auth |
| `AUDIBLE_ESPN_NAME_MATCH` | set to `0` to disable ESPN-to-Sleeper name matching |
| `AUDIBLE_NEWS_POLL` | set to `1` to enable the news poller |
| `AUDIBLE_NEWS_DIR` | directory for the news store (default `data/news`, git-ignored) |
| `AUDIBLE_UI_REQUIRED` | tests only; `1` (default) makes a missing browser a failure |

Sleeper and nflverse need no credentials.

## Test it

```bash
uv run pytest                # offline suite over tests/fixtures
uv run ruff check .
uv run pyright
uv run playwright install --with-deps chromium   # once; the browser tests need it (root, network)
```

`tests/test_ui_desktop.py` and one test in `tests/test_linux_ports.py` drive a real browser and
fail without Chromium. `.github/workflows/ci.yml` runs ruff, pyright, `pytest -rs` with
`AUDIBLE_UI_REQUIRED=1`, and `sim/test_g_ffa_scrape.py -m slow`. The defect-reproduction gates
in `sim/` run separately; see [sim/README.md](sim/README.md).

## Changes and releases

Code changes run as lane jobs on Haven, Eric's home Kubernetes cluster. A Claude Code session
works on a branch of a fresh clone. The lane controller runs the suite and merges to `main`; a
job does not tag or push. A release is a lane release entry that tags `main` and publishes a
GitHub Release.

The version lives in `pyproject.toml`, `src/audible/__init__.py`, `uv.lock` and `VERSION`, and
`tests/test_version.py` checks they agree. Each release moves `Unreleased` in
[CHANGELOG.md](CHANGELOG.md) into a dated section and adds `docs/release-notes/vX.Y.Z.md`.
See [docs/releasing.md](docs/releasing.md).

## Folder map

| path | contents |
|---|---|
| `leagues/` | league configs (TOML) |
| `src/audible/config/` | schema, loader, `feeds.toml` |
| `src/audible/scoring/`, `value/`, `providers/` | scoring engine, replacement and VORP, projection blending |
| `src/audible/adapters/` | Sleeper, ESPN, nflverse, feeds, disk cache |
| `src/audible/draft/` | board, live draft sync, ordering, cheat sheet, usage signals |
| `src/audible/server/` | FastAPI cockpit, MCP tools, `static/index.html` |
| `src/audible/news/`, `analysis/`, `backtest/` | news pipeline, draft analysis, out-of-sample gates |
| `tests/` | offline suite and fixtures |
| `sim/` | defect-reproduction gates and simulation work ([sim/README.md](sim/README.md)) |
| `scripts/` | QA, diagnostics, pinned boards in `scripts/fixtures/`, `draft-day.cmd` (Windows) |
| `docs/` | state, release process, gates, history; see [docs/README.md](docs/README.md) |
