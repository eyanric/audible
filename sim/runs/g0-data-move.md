# G0 data move check

- Date: 2026-12-18
- Data repo: eyanric/audible-sim-data (private), expected commit b4bed459a3885f9b967801d693b0d4482ec8d701
- Free space on scratch volume: 427G available (475G total)
- Access result: REFUSED. `git clone --no-checkout` failed in 1s with
  `fatal: could not read Username for 'https://github.com': terminal prompts disabled`
  (no credential is available to this lane for that URL; no other credential, URL or route was tried).
- Checkout of the pinned commit: not run (no clone).
- Manifest command: not run. Last line: n/a
- File and byte counts: n/a (expected 721 files, 289179284 bytes)
- Tracked-set result: not run (expected 724 tracked files)
- check-attr text for MANIFEST.sha256: not run
- Clone wall time: 1s (failed)

G0: NOT RUN (access refused)
