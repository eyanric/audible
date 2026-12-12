import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _version() -> str:
    return tomllib.loads(_read("pyproject.toml"))["project"]["version"]


def test_the_four_version_places_agree():
    locked = [p for p in tomllib.loads(_read("uv.lock"))["package"] if p["name"] == "audible"]
    found = re.search(r'^__version__ = "([^"]+)"', _read("src/audible/__init__.py"), re.M)

    assert found is not None
    assert [p["version"] for p in locked] == [_version()]
    assert found.group(1) == _version()
    assert _read("VERSION").strip() == _version()


def test_the_newest_changelog_section_is_this_version():
    dated = re.findall(
        r"^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}$", _read("CHANGELOG.md"), re.M
    )

    assert dated[:1] == [_version()]


def test_this_version_has_release_notes():
    assert (ROOT / "docs" / "release-notes" / f"v{_version()}.md").is_file()
