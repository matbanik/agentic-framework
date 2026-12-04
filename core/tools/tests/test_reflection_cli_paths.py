"""The path arguments of the framework reflection tools (AC-FW.2, EA-28).

Plan 2026-11-26-reflection-loop-v3, review round 1, finding F5. A framework tool takes each
path as a required argument and has no project default: a run with no path argument exits
2. ``linked_reflection.py pick`` had the default ``--repo .``. ``reflection_facts.py fill``
had the default ``--repo .`` and found the gate-run root, the transcript folder and the
handoff folder from the project. ``reflection_facts.py residue`` had the default ``--repo .``.

The tests load each tool in process and parse its arguments only.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
LINKED = ROOT / "tools" / "linked_reflection.py"
FACTS = ROOT / "tools" / "reflection_facts.py"


def load(path: Path, name: str) -> ModuleType:
    """Load the tool at PATH in process under NAME."""
    assert path.is_file(), f"missing {path.name} at {path}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def exit_code(module: ModuleType, argv: list[str]) -> int:
    """Parse ARGV with the tool; return the exit code of the parser (0 when it parses)."""
    try:
        module.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


@pytest.fixture()
def rig(tmp_path: Path) -> dict[str, str]:
    """A repository folder, a plan folder, a reflection file and three record folders."""
    names = ("repo", "plan", "gates", "transcripts", "handoffs", "receipts")
    paths = {name: tmp_path / name for name in names}
    for path in paths.values():
        path.mkdir()
    refl = tmp_path / "reflection.md"
    refl.write_text("# Reflection\n", encoding="utf-8")
    out = {name: str(path) for name, path in paths.items()}
    out["reflection"] = str(refl)
    return out


def fill_args(rig: dict[str, str], skip: str = "") -> list[str]:
    """The ``fill`` arguments with each path, less the option SKIP."""
    pairs = [
        ("--plan", rig["plan"]),
        ("--reflection", rig["reflection"]),
        ("--cutoff", "H2-2"),
        ("--repo", rig["repo"]),
        ("--gate-root", rig["gates"]),
        ("--transcripts", rig["transcripts"]),
        ("--handoffs", rig["handoffs"]),
    ]
    return ["fill", *[x for opt, val in pairs if opt != skip for x in (opt, val)]]


def residue_args(rig: dict[str, str], skip: str = "") -> list[str]:
    """The ``residue`` arguments with each path, less the option SKIP."""
    pairs = [
        ("--plan", rig["plan"]),
        ("--reflection", rig["reflection"]),
        ("--receipts", rig["receipts"]),
        ("--repo", rig["repo"]),
    ]
    return ["residue", *[x for opt, val in pairs if opt != skip for x in (opt, val)]]


def test_f2p_fwpaths_pick_needs_repo(rig: dict[str, str]) -> None:
    tool = load(LINKED, "linked_reflection_paths_under_test")
    assert exit_code(tool, ["pick", "--plan", rig["plan"]]) == 2
    assert exit_code(tool, ["pick", "--repo", rig["repo"], "--plan", rig["plan"]]) == 0


@pytest.mark.parametrize("skip", ["--repo", "--gate-root", "--transcripts", "--handoffs"])
def test_f2p_fwpaths_fill_needs_each_path(rig: dict[str, str], skip: str) -> None:
    tool = load(FACTS, "reflection_facts_paths_under_test")
    assert exit_code(tool, fill_args(rig, skip)) == 2
    assert exit_code(tool, fill_args(rig)) == 0


def test_f2p_fwpaths_residue_needs_repo(rig: dict[str, str]) -> None:
    tool = load(FACTS, "reflection_facts_paths_under_test")
    assert exit_code(tool, residue_args(rig, "--repo")) == 2
    assert exit_code(tool, residue_args(rig)) == 0


def test_f2p_fwpaths_no_project_source() -> None:
    tool = load(FACTS, "reflection_facts_paths_under_test")
    for name in ("default_gate_root", "default_transcripts"):
        assert not hasattr(tool, name), f"{name} finds a path from the project"
