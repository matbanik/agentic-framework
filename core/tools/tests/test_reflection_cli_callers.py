"""The shipped callers of the framework reflection tools (AC-FW.2, EA-29).

Plan 2026-11-26-reflection-loop-v3, review round 2, finding R2-F1. Each path argument of
``linked_reflection.py`` and ``reflection_facts.py`` is required in the framework copy
(EA-28). The command forms that the framework ships in its workflows, its command registry
and its templates must then give each required path, or a normal run exits 2.

The tests find each command form in the shipped files, put a scratch path in place of each
path value, and parse the arguments in process with the tool's own parser.
"""

from __future__ import annotations

import importlib.util
import re
import shlex
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TOOLS = {
    "linked_reflection": ROOT / "tools" / "linked_reflection.py",
    "reflection_facts": ROOT / "tools" / "reflection_facts.py",
}
# Each shipped file that holds a command form, with the number of forms it holds.
CALLERS = {
    ".agent/docs/commands.md": 4,
    ".agent/workflows/create-plan.md": 1,
    ".agent/workflows/execution-session.md": 1,
    ".agent/workflows/session-meta-review.md": 1,
    "templates/TASK-TEMPLATE.md": 3,
    "templates/REFLECTION-TEMPLATE.md": 1,
    "templates/REFLECTION-EXAMPLE-v3.md": 1,
}
CALL_RE = re.compile(r"tools/(reflection_facts|linked_reflection)\.py[ \t]+([^\r\n]*)")
STOPS = ("*>", "`", "-->", ")", ";", "|")
PLACEHOLDER_RE = re.compile(r"\{\{[A-Z_]+\}\}\S*|<[^<>]*>|\{[^{}]*\}")
# The option that takes a path, and the scratch path that the test puts in its place.
PATH_OPTS = {
    "--repo": "repo",
    "--plan": "plan",
    "--reflection": "reflection",
    "--receipts": "receipts",
    "--gate-root": "gates",
    "--transcripts": "transcripts",
    "--handoffs": "handoffs",
    "--archive-root": "archive",
    "--grouping": "grouping",
}


def load(name: str) -> ModuleType:
    """Load the framework tool NAME in process."""
    path = TOOLS[name]
    assert path.is_file(), f"missing {path.name} at {path}"
    spec = importlib.util.spec_from_file_location(f"{name}_callers_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def forms(rel: str) -> list[tuple[str, str]]:
    """Each (tool, argument text) command form in the shipped file REL."""
    text = (ROOT / rel).read_text(encoding="utf-8")
    found = []
    for match in CALL_RE.finditer(text):
        args = match.group(2)
        for stop in STOPS:
            if stop in args:
                args = args[: args.index(stop)]
        if "--" in args:
            found.append((match.group(1), args.strip()))
    return found


def argv_of(args: str, rig: dict[str, str]) -> list[str]:
    """The argument list of ARGS, with a scratch path for each path value."""
    tokens = shlex.split(PLACEHOLDER_RE.sub("X", args))
    out = []
    for i, token in enumerate(tokens):
        prev = tokens[i - 1] if i else ""
        if prev in PATH_OPTS and not token.startswith("--"):
            out.append(rig[PATH_OPTS[prev]])
        elif prev == "--cutoff":
            out.append("H2-2")
        else:
            out.append(token)
    return out


@pytest.fixture()
def rig(tmp_path: Path) -> dict[str, str]:
    """A scratch folder for each path option, and a scratch reflection and grouping file."""
    out = {}
    for name in ("repo", "plan", "receipts", "gates", "transcripts", "handoffs", "archive"):
        (tmp_path / name).mkdir()
        out[name] = str(tmp_path / name)
    for name in ("reflection", "grouping"):
        path = tmp_path / f"{name}.md"
        path.write_text(f"# {name}\n", encoding="utf-8")
        out[name] = str(path)
    return out


def exit_code(module: ModuleType, argv: list[str]) -> int:
    """Parse ARGV with the tool; return the exit code of the parser (0 when it parses)."""
    try:
        module.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def test_fwcallers_forms_found() -> None:
    for rel, count in CALLERS.items():
        assert len(forms(rel)) == count, (rel, forms(rel))


@pytest.mark.parametrize("rel", sorted(CALLERS))
def test_f2p_fwcallers_parse(rel: str, rig: dict[str, str]) -> None:
    tools = {name: load(name) for name in TOOLS}
    bad = []
    for tool, args in forms(rel):
        code = exit_code(tools[tool], argv_of(args, rig))
        if code != 0:
            bad.append((tool, args, code))
    assert not bad, bad
