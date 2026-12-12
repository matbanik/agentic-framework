"""MEU-1068: ``tools/plan_precheck.py check`` (the plan check, its id and count checks).

Plan ``2026-12-08-a10-plan-precheck``, AC-1068.1 to AC-1068.11. Each test except the
AC-1068.11 test runs the tool as a child process on a fixture repository under ``tmp_path``
(a plan folder, ``artifacts/gate-calls.tsv`` and a fixture MEU registry). The AC-1068.11 test
reads the real plan folders of this repository and writes nothing. No test reads or writes the
live clones root, the live receipts root, the live known-issues files or the live registry files.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "plan_precheck.py"
TIMEOUT_S = 180
SLUG = "a10t-plan"
TRACEBACK = "Traceback (most recent call last)"

PLAN = """---
project: "a10t-plan"
meus: ["MEU-41", "MEU-42"]
status: "draft"
---

# Implementation Plan: fixture plan (MEU-41 to MEU-42)

## Handoff Set

| Scope | Canonical handoff | Review |
|---|---|---|
| MEU-41 | `a10t-41-handoff.md` | `a10t-review.md` |
| MEU-42 | `a10t-42-handoff.md` | the same review file |

## Named statements (single-statement rule)

### Process names

| Name | Definition |
|---|---|
| `S` | The slug `a10t-plan`. |
| `TOOL`, `DOC` | The tool and its doc. |

## Feature Intent Contract (MEU-41: first fixture MEU)

| AC | Type | Description | Source | Negative Test |
|---|---|---|---|---|
| AC-41.1 | unit | The first behavior. | Spec (G6 "one; two") | a bad input |
| AC-41.2 | unit | The second behavior, after AC-41.1. | Local Canon (the rule; the KI); Human-approved | a bad input |

## Feature Intent Contract (MEU-42: second fixture MEU)

| AC | Type | Description | Source | Negative Test |
|---|---|---|---|---|
| AC-42.1 | unit | The third behavior (AC-42.1..1). | Research-backed (a source) | a bad input |

## Verification Plan

The rows prove AC-41.1 to AC-41.2 and AC-42.1.
"""

TASK = """---
project: "a10t-plan"
meus: ["MEU-41", "MEU-42"]
status: "draft"
---

# Task - fixture plan (MEU-41 to MEU-42)

## Row conventions

- **Named statements.** Each upper-case name of this plan is defined one time in implementation-plan.md §Named statements: `S`, `TOOL`, `DOC`.

## Task Table

| # | Task | Owner | Deliverable | Validation | Depends on | Status |
|---|---|---|---|---|---|---|
| B | The base run; it needs `gate_rows_ok calls=2`. | tester | a receipt | `x` | — | [ ] |
| 41-R | Red of AC-41.1 and AC-41.2. | coder | tests | `x` | B | [ ] |
| 41-G | Green. | coder | code | `x` | 41-R | [ ] |
| 41-V | Checks. | tester | a receipt | `x` | 41-G | [ ] |
| 42-R | Red of AC-42.1. | coder | tests | `x` | 41-V | [ ] |
| 42-G | Green. | coder | code | `x` | 42-R | [ ] |
| 42-V | Checks. | tester | a receipt | `x` | 42-G, B | [ ] |
"""

GATE_CALLS = """# row<TAB>call
C1\tuv run python tools/validate_codebase.py --scope meu
C4\tuv run python tools/validate_codebase.py
"""

REGISTRY_MD = """# MEU registry (fixture)

| MEU | Slug | Matrix | Plan | Description | Status |
|---|---|---|---|---|---|
| MEU-41 | `a10t-first` | triage-41 | plan | The first fixture MEU. AC-41.1..2. | planned |
| MEU-42 | `a10t-second` | triage-42 | plan | The second fixture MEU. AC-42.1..1. | planned |
"""


def _status_entry(meu: str, slug: str, execution_plan: str | None) -> dict[str, object]:
    """One ``meu-status.yaml`` MEU entry with every key the schema requires."""
    return {
        "row_key": meu,
        "id": meu,
        "slug": slug,
        "phase": "A10T",
        "band": "P2.9",
        "matrix_item": f"triage-{meu.split('-', 1)[1]}",
        "build_ref": {
            "path": "execution/plans/a10t-plan/implementation-plan.md",
            "anchor": None,
            "text": "fixture",
        },
        "description": f"The fixture MEU {meu}.",
        "status": "pending",
        "status_labels": {"registry": "planned", "build_plan": "-"},
        "surface_overrides": None,
        "dependencies_raw": "",
        "dependency_parse_status": "none",
        "depends_on": [],
        "execution_plan": execution_plan,
        "updated": "2026-12-08",
        "closed_reason": None,
        "note": None,
    }


def _status_data(plan_41: str | None = None) -> dict[str, object]:
    """The fixture ``meu-status.yaml`` data (JSON text is valid YAML)."""
    own = f"docs/execution/plans/{SLUG}/implementation-plan.md"
    return {
        "version": 1,
        "phases": [
            {
                "id": "A10T",
                "name": "Fixture phase",
                "band": "P2.9",
                "sources": [],
                "execution_plans": [],
                "last_updated": None,
                "note": None,
            }
        ],
        "meus": [
            _status_entry(
                "MEU-41", "a10t-first", plan_41 if plan_41 is not None else own
            ),
            _status_entry("MEU-42", "a10t-second", own),
        ],
        "summary_bands": [],
        "narrative_sections": [],
    }


def _make_repo(
    base: Path,
    *,
    plan: str = PLAN,
    task: str | None = TASK,
    gate_calls: str | None = GATE_CALLS,
    registry_md: str = REGISTRY_MD,
    status: dict[str, object] | None = None,
) -> tuple[Path, Path]:
    """Write a fixture repository with one plan folder; return (repo, plan folder)."""
    repo = base / "a10t-repo"
    folder = repo / "docs" / "execution" / "plans" / SLUG
    (folder / "artifacts").mkdir(parents=True)
    (folder / "implementation-plan.md").write_text(plan, encoding="utf-8", newline="\n")
    if task is not None:
        (folder / "task.md").write_text(task, encoding="utf-8", newline="\n")
    if gate_calls is not None:
        (folder / "artifacts" / "gate-calls.tsv").write_text(
            gate_calls, encoding="utf-8", newline="\n"
        )
    context = repo / ".agent" / "context"
    context.mkdir(parents=True)
    (context / "meu-registry.md").write_text(
        registry_md, encoding="utf-8", newline="\n"
    )
    data = status if status is not None else _status_data()
    (context / "meu-status.yaml").write_text(
        json.dumps(data, indent=1), encoding="utf-8", newline="\n"
    )
    return repo, folder


def _child_env() -> dict[str, str]:
    """The current environment without ``PYTHONPATH``, with UTF-8 standard streams."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONPATH"}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run(
    args: list[str], cwd: Path | None = None, *, module: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run the tool (script form, or ``-m tools.plan_precheck`` from the repository root)."""
    head = ["-m", "tools.plan_precheck"] if module else [str(TOOL)]
    return subprocess.run(
        [sys.executable, *head, *args],
        cwd=ROOT if module else (cwd or ROOT),
        env=_child_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT_S,
        check=False,
    )


def _check(repo: Path, folder: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return _run(["check", "--plan", str(folder), "--repo", str(repo), *extra], cwd=repo)


def _out(proc: subprocess.CompletedProcess[str]) -> str:
    """The whole output of a run, for the assertion messages."""
    return f"exit={proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"


def _lines(proc: subprocess.CompletedProcess[str]) -> list[str]:
    """The stdout lines, less the ``precheck_skip:`` line that MEU-1069 adds with no ``--base``."""
    return [
        line
        for line in proc.stdout.splitlines()
        if line.strip() and not line.startswith("precheck_skip:")
    ]


def _finds(proc: subprocess.CompletedProcess[str], check: str) -> list[str]:
    """The FIND_FORM lines of one check."""
    return [line for line in _lines(proc) if line.startswith(f"precheck_find:{check}:")]


def _rewrite(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"fixture text not found: {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _load_tool() -> ModuleType:
    """Load the tool module from its file (a missing file raises FileNotFoundError)."""
    spec = importlib.util.spec_from_file_location("a10t_plan_precheck", TOOL)
    assert spec is not None and spec.loader is not None, f"cannot load {TOOL}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["a10t_plan_precheck"] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop("a10t_plan_precheck", None)
        raise
    return module


@pytest.fixture
def tool_module() -> Iterator[ModuleType]:
    module = _load_tool()
    try:
        yield module
    finally:
        sys.modules.pop("a10t_plan_precheck", None)


# ---- AC-1068.1: FIND_FORM and ADVISORY.


def test_f2p_1068_1_clean_plan_prints_precheck_ok(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    proc = _check(repo, folder)
    assert proc.returncode == 0, _out(proc)
    assert _lines(proc) == ["precheck_ok"], _out(proc)


def test_f2p_1068_1_two_findings_exit_zero_sorted(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| Research-backed (a source) |",
        "| Best practice |",
    )
    _rewrite(folder / "task.md", "| 42-G, B |", "| 42-G, ZZ |")
    proc = _check(repo, folder)
    assert proc.returncode == 0, _out(proc)
    lines = _lines(proc)
    assert lines[-1] == "precheck_findings n=2", _out(proc)
    finds = lines[:-1]
    assert len(finds) == 2, _out(proc)
    plan_rel = f"docs/execution/plans/{SLUG}"
    assert finds[0].startswith(f"precheck_find:depends_on:{plan_rel}/task.md:"), _out(
        proc
    )
    assert finds[0].endswith(":unknown_dep:ZZ"), _out(proc)
    assert finds[1].startswith(
        f"precheck_find:source_tags:{plan_rel}/implementation-plan.md:"
    ), _out(proc)
    for line in finds:
        parts = line.split(":", 4)
        assert len(parts) == 5 and parts[3].isdigit() and int(parts[3]) > 0, line


# ---- AC-1068.2: --strict, --json, precheck_bad.


def test_f2p_1068_2_strict_exit_codes(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    clean = _check(repo, folder, "--strict")
    assert clean.returncode == 0 and _lines(clean)[-1] == "precheck_ok", _out(clean)
    _rewrite(
        folder / "implementation-plan.md",
        "| Research-backed (a source) |",
        "| Best practice |",
    )
    dirty = _check(repo, folder, "--strict")
    assert dirty.returncode == 1, _out(dirty)
    assert _lines(dirty)[-1] == "precheck_findings n=1", _out(dirty)


def test_f2p_1068_2_json_object_matches_lines(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| Research-backed (a source) |",
        "| Best practice |",
    )
    _rewrite(folder / "task.md", "| 42-G, B |", "| 42-G, ZZ |")
    text = _check(repo, folder)
    proc = _check(repo, folder, "--json")
    assert proc.returncode == 0, _out(proc)
    data = json.loads(proc.stdout)
    assert list(data) == ["schema", "findings", "n"], _out(proc)
    assert data["schema"] == "plan-precheck/1"
    assert data["n"] == 2 == len(data["findings"])
    as_lines = [
        f"precheck_find:{f['check']}:{f['file']}:{f['line']}:{f['detail']}"
        for f in data["findings"]
    ]
    assert as_lines == _lines(text)[:-1], _out(text)


def test_f2p_1068_2_missing_task_is_precheck_bad(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path, task=None)
    proc = _check(repo, folder)
    assert proc.returncode == 2, _out(proc)
    assert _lines(proc) == ["precheck_bad:plan:task.md"], _out(proc)


def test_f2p_1068_2_usage_error_exit_two(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    proc = _check(repo, folder, "--no-such-flag")
    assert proc.returncode == 2, _out(proc)
    assert "precheck_find" not in proc.stdout and "precheck_ok" not in proc.stdout, (
        _out(proc)
    )
    assert "usage" in proc.stderr.lower(), _out(proc)


# ---- AC-1068.3: meu_set.


def test_f2p_1068_3_missing_v_row_names_the_row(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "task.md",
        "| 42-V | Checks. | tester | a receipt | `x` | 42-G, B | [ ] |\n",
        "",
    )
    proc = _check(repo, folder)
    finds = _finds(proc, "meu_set")
    assert len(finds) == 1, _out(proc)
    assert finds[0].endswith(":missing_row:42-V"), _out(proc)


def test_f2p_1068_3_meus_lists_differ_fic_and_handoff(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "task.md",
        'meus: ["MEU-41", "MEU-42"]',
        'meus: ["MEU-41", "MEU-42", "MEU-43"]',
    )
    proc = _check(repo, folder)
    details = sorted(line.split(":", 4)[4] for line in _finds(proc, "meu_set"))
    assert "meus_differ" in details, _out(proc)
    assert "missing_fic:MEU-43" in details, _out(proc)
    assert "missing_handoff_row:MEU-43" in details, _out(proc)
    assert {"missing_row:43-R", "missing_row:43-G", "missing_row:43-V"} <= set(
        details
    ), _out(proc)


# ---- AC-1068.4: ac_ids.


def test_f2p_1068_4_duplicate_gap_and_undefined(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    plan = folder / "implementation-plan.md"
    # A duplicate: a second AC-42.1 row. A gap: AC-41.2 becomes AC-41.3.
    _rewrite(
        plan,
        "| AC-42.1 | unit | The third behavior (AC-42.1..1). | Research-backed (a source) | a bad input |\n",
        "| AC-42.1 | unit | The third behavior (AC-42.1..1). | Research-backed (a source) | a bad input |\n"
        "| AC-42.1 | unit | A copy. | Spec | a bad input |\n",
    )
    _rewrite(
        plan,
        "| AC-41.2 | unit | The second behavior",
        "| AC-41.3 | unit | The second behavior",
    )
    # A cited id that no FIC table defines.
    _rewrite(
        folder / "task.md",
        "| 42-R | Red of AC-42.1. |",
        "| 42-R | Red of AC-42.1 and AC-42.7. |",
    )
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "ac_ids")]
    assert details.count("ac_duplicate:AC-42.1") == 1, _out(proc)
    assert details.count("ac_gap:AC-41.2") == 1, _out(proc)
    assert details.count("ac_undefined:AC-42.7") == 1, _out(proc)


def test_f2p_1068_4_prefix_must_match_meu(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md", "| AC-42.1 | unit |", "| AC-24.1 | unit |"
    )
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "ac_ids")]
    assert "ac_prefix:AC-24.1" in details, _out(proc)


# ---- AC-1068.5: source_tags.


def test_f2p_1068_5_best_practice_is_one_finding(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| Research-backed (a source) |",
        "| Best practice |",
    )
    proc = _check(repo, folder)
    finds = _finds(proc, "source_tags")
    assert len(finds) == 1, _out(proc)
    assert "Best practice" in finds[0], _out(proc)


def test_f2p_1068_5_semicolon_inside_parentheses_is_one_part(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    proc = _check(repo, folder)
    assert proc.returncode == 0, _out(proc)
    assert _finds(proc, "source_tags") == [], _out(proc)
    _rewrite(
        folder / "implementation-plan.md",
        "| Local Canon (the rule; the KI); Human-approved |",
        "| Local Canon (the rule; the KI); a guess |",
    )
    again = _check(repo, folder)
    finds = _finds(again, "source_tags")
    assert len(finds) == 1 and "a guess" in finds[0], _out(again)


# ---- AC-1068.6: depends_on.


def test_f2p_1068_6_unknown_id_and_cycle(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    task = folder / "task.md"
    _rewrite(
        task,
        "| 41-R | Red of AC-41.1 and AC-41.2. | coder | tests | `x` | B |",
        "| 41-R | Red of AC-41.1 and AC-41.2. | coder | tests | `x` | B, 41-G |",
    )
    _rewrite(
        task,
        "| 42-R | Red of AC-42.1. | coder | tests | `x` | 41-V |",
        "| 42-R | Red of AC-42.1. | coder | tests | `x` | 41-V, NOPE |",
    )
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "depends_on")]
    assert details.count("unknown_dep:NOPE") == 1, _out(proc)
    cycles = [d for d in details if d.startswith("cycle:")]
    assert len(cycles) == 1, _out(proc)
    assert set(cycles[0].removeprefix("cycle:").split("->")) == {"41-R", "41-G"}, _out(
        proc
    )


# ---- AC-1068.7: named.


def test_f2p_1068_7_defined_twice_and_listed_undefined(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| `TOOL`, `DOC` | The tool and its doc. |\n",
        "| `TOOL`, `DOC` | The tool and its doc. |\n| `S` | Again. |\n",
    )
    _rewrite(folder / "task.md", "`S`, `TOOL`, `DOC`.", "`S`, `TOOL`, `DOC`, `GHOST`.")
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "named")]
    assert details.count("defined_twice:S") == 1, _out(proc)
    assert details.count("listed_undefined:GHOST") == 1, _out(proc)
    assert len(details) == 2, _out(proc)


def test_f2p_1068_7_defined_not_listed(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(folder / "task.md", "`S`, `TOOL`, `DOC`.", "`S`, `TOOL`.")
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "named")]
    assert details == ["defined_unlisted:DOC"], _out(proc)


def test_f2p_1068_7_aliases_and_later_sentences(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| `S` | The slug `a10t-plan`. |\n",
        "| `S` | The slug `a10t-plan`. `P` is the folder, and `ALT` and `ALT2` are its copies. |\n",
    )
    _rewrite(
        folder / "task.md",
        "`S`, `TOOL`, `DOC`.",
        "`S`, `TOOL`, `DOC`, and the aliases `P` and `ALT` of `S`. `LATER` is a form of `TOOL`.",
    )
    proc = _check(repo, folder)
    assert _finds(proc, "named") == [], _out(proc)
    _rewrite(folder / "task.md", "`ALT` of `S`.", "`ALT` of `S`, `NOPE`.")
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "named")]
    assert details == ["listed_undefined:NOPE"], _out(proc)


# ---- AC-1068.8: counts.


def test_f2p_1068_8_gate_calls_claim_differs(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(folder / "task.md", "`gate_rows_ok calls=2`", "`gate_rows_ok calls=3`")
    (folder / "artifacts" / "gate-calls.tsv").write_text(
        GATE_CALLS + "C4\tprobe\nC4\tfull\n", encoding="utf-8", newline="\n"
    )
    proc = _check(repo, folder)
    finds = _finds(proc, "counts")
    assert len(finds) == 1, _out(proc)
    assert finds[0].endswith(":gate_calls:claim=3:declared=4"), _out(proc)


def test_f2p_1068_8_title_range_differs_from_meus(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md", "(MEU-41 to MEU-42)", "(MEU-41 to MEU-43)"
    )
    proc = _check(repo, folder)
    finds = _finds(proc, "counts")
    assert len(finds) == 1, _out(proc)
    assert ":title_meus:" in finds[0], _out(proc)


# ---- AC-1068.9: registry.


def test_f2p_1068_9_other_execution_plan_and_range(tmp_path: Path) -> None:
    status = _status_data(
        plan_41="docs/execution/plans/a10t-other/implementation-plan.md"
    )
    registry = REGISTRY_MD.replace("AC-42.1..1.", "AC-42.1..9.")
    repo, folder = _make_repo(tmp_path, status=status, registry_md=registry)
    proc = _check(repo, folder)
    details = sorted(line.split(":", 4)[4] for line in _finds(proc, "registry"))
    assert details == [
        "ac_range:MEU-42:registry=9:fic=1",
        "execution_plan:MEU-41:docs/execution/plans/a10t-other/implementation-plan.md",
    ], _out(proc)


def test_f2p_1068_9_missing_entry_and_row(tmp_path: Path) -> None:
    status = _status_data()
    meus = status["meus"]
    assert isinstance(meus, list)
    status["meus"] = meus[:1]
    registry = REGISTRY_MD.replace(
        "| MEU-42 | `a10t-second` | triage-42 | plan | The second fixture MEU. AC-42.1..1. | planned |\n",
        "",
    )
    repo, folder = _make_repo(tmp_path, status=status, registry_md=registry)
    proc = _check(repo, folder)
    details = sorted(line.split(":", 4)[4] for line in _finds(proc, "registry"))
    assert details == ["no_registry_row:MEU-42", "no_status_entry:MEU-42"], _out(proc)


# ---- AC-1068.10: VCA_READ, the run forms, no write.


def test_f2p_1068_10_script_from_another_folder(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    elsewhere = tmp_path / "a10t-elsewhere"
    elsewhere.mkdir()
    proc = _run(["check", "--plan", str(folder), "--repo", str(repo)], cwd=elsewhere)
    assert proc.returncode == 0, _out(proc)
    assert _lines(proc)[-1] == "precheck_ok", _out(proc)


def test_f2p_1068_10_module_form(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    proc = _run(["check", "--plan", str(folder), "--repo", str(repo)], module=True)
    assert proc.returncode == 0, _out(proc)
    assert _lines(proc)[-1] == "precheck_ok", _out(proc)


def test_f2p_1068_10_imports_are_stdlib_vca_and_ms_behind_guard() -> None:
    tree = ast.parse(TOOL.read_text(encoding="utf-8"))
    allowed_tools = {"tools.validate_closeout_artifacts", "tools.meu_status.model"}
    guard_line = 0
    first_tools_line = 0
    for node in tree.body:
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.UnaryOp)
            and isinstance(node.test.op, ast.Not)
        ):
            operand = node.test.operand
            if (
                isinstance(operand, ast.Name)
                and operand.id == "__package__"
                and not guard_line
            ):
                guard_line = node.lineno
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"relative import at line {node.lineno}"
            module = node.module or ""
            names = [
                f"{module}.{alias.name}"
                if module in {"tools", "tools.meu_status"}
                else module
                for alias in node.names
            ]
        for name in names:
            top = name.split(".")[0]
            if top == "tools":
                assert name in allowed_tools, (
                    f"tool import {name} at line {node.lineno}"
                )
                first_tools_line = first_tools_line or node.lineno
            else:
                assert top in sys.stdlib_module_names or top == "__future__", (
                    f"import {name}"
                )
    assert guard_line, "no module-level `if not __package__:` guard"
    assert first_tools_line > guard_line, "a tools import comes before the guard"


def test_f2p_1068_10_writes_nothing(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| Research-backed (a source) |",
        "| Best practice |",
    )
    before = _tree(tmp_path)
    for extra in ([], ["--json"], ["--strict"]):
        proc = _check(repo, folder, *extra)
        assert proc.returncode in (0, 1), _out(proc)
    assert _tree(tmp_path) == before


# ---- AC-1068.11: the real plan folders; a broken row is a finding.


def test_f2p_1068_11_broken_table_row_is_a_finding(tmp_path: Path) -> None:
    repo, folder = _make_repo(tmp_path)
    _rewrite(
        folder / "task.md",
        "| 41-G | Green. | coder | code | `x` | 41-R | [ ] |",
        "| 41-G | Green. |",
    )
    _rewrite(
        folder / "implementation-plan.md",
        "| AC-41.2 | unit | The second behavior, after AC-41.1. |",
        "| AC-41.2 |",
    )
    proc = _check(repo, folder)
    assert proc.returncode == 0, _out(proc)
    assert TRACEBACK not in proc.stdout + proc.stderr, _out(proc)
    assert ":internal:" not in proc.stdout, _out(proc)
    assert _lines(proc)[-1].startswith("precheck_findings n="), _out(proc)


def test_r1_1068_4_zero_ac_id_is_a_finding(tmp_path: Path) -> None:
    """An AC-n.0 id is a finding, and AC-n.1 stays required (review R1-F5)."""
    plan = PLAN.replace("AC-42.1..1", "AC-42.0").replace("AC-42.1", "AC-42.0")
    repo, folder = _make_repo(
        tmp_path, plan=plan, task=TASK.replace("AC-42.1", "AC-42.0")
    )
    proc = _check(repo, folder)
    details = [line.split(":", 4)[4] for line in _finds(proc, "ac_ids")]
    assert "ac_zero:AC-42.0" in details, _out(proc)
    assert "ac_gap:AC-42.1" in details, _out(proc)
