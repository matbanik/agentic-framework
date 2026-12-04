"""NEUTRAL census of the reflection loop v3 port (MEU-980 to MEU-983).

The new tools, their tests, the fixture records and the v3 example reflection must name
no project, no owner, no email address and no drive path. The pattern is built from
joined parts, so that this file passes its own census.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tools" / "tests"

#: Case-insensitive: a project name, an owner name, an email address, a drive path.
NEUTRAL_RE = re.compile(
    "|".join(
        (
            "zori" + "vest",
            "mat" + "banik",
            r"[A-Za-z0-9._%+-]+" + "@" + r"[A-Za-z0-9.-]+\.[a-z]{2,}",
            r"\b[PC]" + ":" + r"[/\\]",
        )
    ),
    re.IGNORECASE,
)

TOOLS = (
    "aggregate_reflections.py",
    "append_action_log.py",
    "linked_reflection.py",
    "reflection_facts.py",
)
TEST_FILES = (
    "test_aggregate_reflections.py",
    "test_aggregate_reflections_cadence.py",
    "test_append_action_log.py",
    "test_linked_reflection.py",
    "test_reflection_facts.py",
    "test_reflection_port_census.py",
    "test_reflection_v3_contract.py",
)
FIXTURES = TESTS / "reflection_loop_v3_fixtures"
EXAMPLE = ROOT / "templates" / "REFLECTION-EXAMPLE-v3.md"


def census_paths() -> list[Path]:
    """Every file of the census, in a fixed order."""
    paths = [ROOT / "tools" / name for name in TOOLS]
    paths += [TESTS / name for name in TEST_FILES]
    paths += sorted(p for p in FIXTURES.rglob("*") if p.is_file())
    paths.append(EXAMPLE)
    return paths


def scan(paths: list[Path]) -> list[str]:
    """Return ``path:line: match`` for each NEUTRAL hit in PATHS."""
    hits: list[str] = []
    for path in paths:
        text = path.read_bytes().decode("utf-8", "replace")
        for n, line in enumerate(text.splitlines(), 1):
            for m in NEUTRAL_RE.finditer(line):
                hits.append(f"{path.name}:{n}: {m.group(0)!r}")
    return hits


def test_census_files_exist() -> None:
    paths = census_paths()
    missing = [str(p) for p in paths if not p.is_file()]
    assert missing == [], missing
    assert len([p for p in paths if p.is_relative_to(FIXTURES)]) > 0


def test_census_has_no_hit() -> None:
    hits = scan(census_paths())
    assert hits == [], hits


def test_census_finds_a_planted_name(tmp_path: Path) -> None:
    planted = tmp_path / "planted.md"
    planted.write_text("a line\nthe " + "Zori" + "vest" + " app\n", encoding="utf-8")
    assert scan([planted]) == ["planted.md:2: " + repr("Zori" + "vest")]


def test_census_finds_a_planted_drive_and_email(tmp_path: Path) -> None:
    planted = tmp_path / "planted.txt"
    planted.write_text(
        "C" + ":/Temp/x\n" + "owner" + "@" + "example.org\n", encoding="utf-8"
    )
    hits = scan([planted])
    assert len(hits) == 2, hits
