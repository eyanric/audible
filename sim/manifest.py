"""Verify pinned sim inputs against a MANIFEST.sha256 file.

Why standalone: the runner records hashes but compares nothing; a Haven Job runs this
before each sweep so a drifted or truncated input fails loudly before any sim time is spent.

Manifest format, one per line: `<64 lowercase hex>  <relative/path>` (two spaces, forward
slashes). Problems are returned as strings, never raised.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

_CHUNK = 1024 * 1024
_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _parse(manifest: Path) -> tuple[dict[str, str], list[str]]:
    entries: dict[str, str] = {}
    problems: list[str] = []
    try:
        text = manifest.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return entries, [f"MANIFEST UNREADABLE {manifest}: {e}"]
    for n, line in enumerate(text.splitlines(), 1):
        m = _LINE.match(line)
        if not m:
            problems.append(f"MALFORMED line {n}: {line!r}")
            continue
        digest, rel = m.groups()
        if "\\" in rel:
            problems.append(f"MALFORMED line {n}: backslash in path {rel!r}")
            continue
        parts = PurePosixPath(rel).parts
        if rel.startswith("/") or ".." in parts or re.match(r"^[A-Za-z]:", rel):
            problems.append(f"REFUSED line {n}: path {rel!r} is absolute or contains '..'")
            continue
        if rel in entries:
            problems.append(f"MALFORMED line {n}: duplicate path {rel!r}")
            continue
        entries[rel] = digest
    return entries, problems


def _scan(root: Path, manifest: Path) -> tuple[list[str], int, int]:
    entries, problems = _parse(manifest)
    total_bytes = 0
    checked = 0
    for rel, want in sorted(entries.items()):
        p = root / rel
        if not p.is_file():
            problems.append(f"MISSING {rel}")
            continue
        size = p.stat().st_size
        if size == 0:
            problems.append(f"EMPTY {rel}")
            continue
        got = _sha256(p)
        if got != want:
            problems.append(f"MISMATCH {rel} expected {want} got {got}")
            continue
        checked += 1
        total_bytes += size
    return problems, checked, total_bytes


def _extras(root: Path, manifest: Path, listed: set[str]) -> list[str]:
    skip = manifest.resolve()
    out: list[str] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.resolve() == skip:
            continue
        rel = p.relative_to(root).as_posix()
        if rel not in listed:
            out.append(f"EXTRA {rel}")
    return out


def verify(root: Path, manifest: Path, *, allow_extra: bool = False) -> list[str]:
    return _verify(root, manifest, allow_extra)[0]


def _verify(root: Path, manifest: Path, allow_extra: bool) -> tuple[list[str], int, int]:
    problems, checked, total = _scan(root, manifest)
    if not allow_extra:
        entries, _ = _parse(manifest)
        problems.extend(_extras(root, manifest, set(entries)))
    return problems, checked, total


def write(root: Path, manifest: Path) -> None:
    """Hash every file under root (except the manifest itself) into a sorted manifest."""
    skip = manifest.resolve()
    lines = [
        f"{_sha256(p)}  {p.relative_to(root).as_posix()}"
        for p in root.rglob("*")
        if p.is_file() and p.resolve() != skip
    ]
    lines.sort(key=lambda s: s[66:])
    manifest.write_text("".join(f"{x}\n" for x in lines), encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sim.manifest")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--allow-extra", action="store_true")
    a = ap.parse_args(argv)
    problems, checked, total = _verify(a.root, a.manifest, a.allow_extra)
    if problems:
        for p in problems:
            print(p)
        print(f"MANIFEST FAILED {len(problems)} problems")
        return 1
    print(f"MANIFEST OK {checked} files {total} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
