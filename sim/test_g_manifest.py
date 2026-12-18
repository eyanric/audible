"""Gates for sim.manifest. Slow-marked by sim/conftest.py."""

from __future__ import annotations

from pathlib import Path

from sim import manifest as mf

H = "a" * 64


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "a.csv").write_bytes(b"alpha")
    (root / "sub" / "b.csv").write_bytes(b"beta")
    return root, tmp_path / "MANIFEST.sha256"


def _with_manifest(tmp_path: Path, *lines: str) -> tuple[Path, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    root, m = _tree(tmp_path)
    m.write_text("".join(f"{x}\n" for x in lines))
    return root, m


def test_1_write_then_verify_ok(tmp_path: Path) -> None:
    root, m = _tree(tmp_path)
    mf.write(root, m)
    assert mf.verify(root, m) == []
    assert m.read_text().splitlines()[1].endswith("  sub/b.csv")


def test_2_changed_byte_names_file(tmp_path: Path) -> None:
    root, m = _tree(tmp_path)
    mf.write(root, m)
    (root / "sub" / "b.csv").write_bytes(b"betA")
    problems = mf.verify(root, m)
    assert len(problems) == 1 and "sub/b.csv" in problems[0]
    assert problems[0].count("expected") == 1 and "got" in problems[0]


def test_3_missing_file(tmp_path: Path) -> None:
    root, m = _tree(tmp_path)
    mf.write(root, m)
    (root / "a.csv").unlink()
    problems = mf.verify(root, m)
    assert any("MISSING a.csv" in p for p in problems)


def test_3b_empty_file(tmp_path: Path) -> None:
    root, m = _tree(tmp_path)
    mf.write(root, m)
    (root / "a.csv").write_bytes(b"")
    assert any("EMPTY a.csv" in p for p in mf.verify(root, m))


def test_4_extra_file(tmp_path: Path) -> None:
    root, m = _tree(tmp_path)
    mf.write(root, m)
    (root / "x.csv").write_bytes(b"x")
    assert mf.verify(root, m) == ["EXTRA x.csv"]
    assert mf.verify(root, m, allow_extra=True) == []
    assert mf.main(["--root", str(root), "--manifest", str(m)]) == 1
    assert mf.main(["--root", str(root), "--manifest", str(m), "--allow-extra"]) == 0


def test_5_bad_lines_each_a_problem(tmp_path: Path) -> None:
    good = mf.hashlib.sha256(b"alpha").hexdigest()
    for i, bad in enumerate(
        (
            f"{H}  ../x",
            f"{H}  /etc/x",
            f"{H}  sub\\b.csv",
            "abc123  a.csv",
            f"{H.upper()}  a.csv",
        )
    ):
        root, m = _with_manifest(tmp_path / str(i), f"{good}  a.csv", f"{H}  sub/b.csv", bad)
        problems = mf.verify(root, m, allow_extra=True)
        assert any(p.startswith(("MALFORMED line 3", "REFUSED line 3")) for p in problems), bad
        assert mf.main(["--root", str(root), "--manifest", str(m), "--allow-extra"]) == 1
    root, m = _with_manifest(tmp_path / "dup", f"{good}  a.csv", f"{good}  a.csv")
    assert any("duplicate" in p for p in mf.verify(root, m, allow_extra=True))
    assert mf.main(["--root", str(root), "--manifest", str(m), "--allow-extra"]) == 1


def test_5b_manifest_under_root_not_extra(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    m = root / "MANIFEST.sha256"
    mf.write(root, m)
    assert "MANIFEST.sha256" not in m.read_text()
    assert mf.verify(root, m) == []


def test_6_main_exit_codes_and_summary(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    root, m = _tree(tmp_path)
    mf.write(root, m)
    assert mf.main(["--root", str(root), "--manifest", str(m)]) == 0
    assert capsys.readouterr().out.strip() == "MANIFEST OK 2 files 9 bytes"
    (root / "a.csv").write_bytes(b"zzzzz")
    assert mf.main(["--root", str(root), "--manifest", str(m)]) == 1
    out = capsys.readouterr().out
    assert "MISMATCH a.csv" in out and out.strip().endswith("MANIFEST FAILED 1 problems")
