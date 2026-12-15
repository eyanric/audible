# Releasing

Releases are cut by a lane release entry on Haven, not by hand. A job on a branch prepares the
files below; the lane controller runs the suite at merge, then tags `main` and publishes a
GitHub Release once the release entry ends done. **A job never tags or pushes.**

## Version places

The version lives in four places, and `tests/test_version.py` checks that they agree:

- `pyproject.toml` (`[project] version`)
- `src/audible/__init__.py` (`__version__`)
- `uv.lock` (the `audible` entry)
- `VERSION` (read by Haven's publisher at the release commit)

The same test also checks that the newest dated section of `CHANGELOG.md` is this version and that `docs/release-notes/vX.Y.Z.md` exists for it.

## Steps for a release commit

1. Move what is under `Unreleased` in `CHANGELOG.md` into a dated `## [X.Y.Z] - YYYY-MM-DD`
   section, and leave an empty `## [Unreleased]` above it.
2. Set the version in the four places above (`uv lock` updates `uv.lock`).
3. Add `docs/release-notes/vX.Y.Z.md`: the objective, what the exit check ran and what passed,
   skips, and what was not checked. Earlier notes in [release-notes/](release-notes/) are the model.
4. Rewrite [STATE.md](STATE.md) as the final commit, per its own header.
5. Run the checks CI runs (`.github/workflows/ci.yml`): `uv sync --extra nflverse`,
   `uv run playwright install --with-deps chromium`, `uv run ruff check .`, `uv run pyright`,
   `AUDIBLE_UI_REQUIRED=1 uv run pytest -rs`, and `uv run pytest sim/test_g_ffa_scrape.py -m slow -rs`.

## The image

`.github/workflows/image.yml` publishes `ghcr.io/eyanric/audible` on every push to `main`, tagged
`sha-<full commit>` and `latest`, which resolve to the same image. Pin the digest, not `latest`.
To read the digest for the current `main`:

```bash
SCOPE='repository:eyanric/audible:pull'
TOKEN=$(curl -s "https://ghcr.io/token?scope=$SCOPE&service=ghcr.io" | cut -d'"' -f4)
curl -sI -H "Authorization: Bearer $TOKEN" \
  -H 'Accept: application/vnd.oci.image.index.v1+json' \
  https://ghcr.io/v2/eyanric/audible/manifests/latest | grep -i docker-content-digest
```

## Recorded digests (history, August 2026)

Written for the 2026 drafts, which are over. Digests were not re-checked in this rewrite and
the `pre-draft-known-good` tag is not in this clone, so treat all of it as a record. An old
digest is kept beside a new one, never overwritten: a rollback target must still exist.

| digest | what it was |
|---|---|
| `sha256:d3cdb2a101aaddfb88515956e93163d2f7bfa106273dd5da6e688d67339be570` | `main` @ `39a13f3`, the digest the old Docker launcher in `scripts/draft-day.cmd` pinned (that launcher now runs from source); it predates the pre-draft sprint (replacement-level fix, scoring guards, phone-drivable cockpit), so it is not a safe rollback target |
| `sha256:803a9fd04c6cb2f10381dc9c3e69986d9d7adb9b9bd3a447091f429ebd17969f` | `main` @ `d01332a`, every fix through PR #28 |
| `sha256:3814af139b68db35e5be672988378386564533c77221402e8aca5c4b1b87e3ad` | `main` @ `1d5096b`, the first image that resolves the draft seat from config with no network (seat-8 pin, SEAT DRIFT guard) |

Renovate in `eyanric/haven` moves the cluster's digest on every push to `main`, so a digest
written down goes stale. What the cluster runs is in `kubernetes/apps/audible/deployment.yaml`
on `haven@main`; this was not checked in this rewrite, and Renovate behaviour has not been checked since 2026-09-05 (see [STATE.md](STATE.md)). The draft-night runbook is in `eyanric/haven`
([runbooks.md](runbooks.md)).

No-Docker fallback: `uv run --extra nflverse audible serve --host 127.0.0.1 --port 8080 --league espn_davis_drive` (as `scripts/draft-day.cmd` runs it).
