"""MEU-960: the closeout readers accept the legacy rows and the five C rows.

Named Statements ``FORMAT_RULE``, ``C_SETS`` and ``RP_BLOCK_RULE``, and the
control binding: the row-id sets and the format rule are defined once, in
``tools/completion_preflight.py``, and the other readers import them.

The ``f2p`` tests read the new symbols of ``tools/completion_preflight.py`` inside each
test with ``getattr(..., None)``, so the file collects at the base and each ``f2p`` test
fails with an AssertionError. The ``p2p`` tests fix the legacy behaviour that Green
keeps: the pending sets, the required rows, the stop gate DONE and a valid ``manual``
``run_parameters`` block on a legacy task.
"""

from __future__ import annotations

import ast
import contextlib
import importlib
import io
import json
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
PREFLIGHT_MOD = "tools.completion_preflight"
VALIDATOR_MOD = "tools.validate_closeout_artifacts"
STOP_GATE_MOD = "tools.stop_gate"
PREFLIGHT_PATH = ROOT / "tools" / "completion_preflight.py"
VALIDATOR_PATH = ROOT / "tools" / "validate_closeout_artifacts.py"
STOP_GATE_PATH = ROOT / "tools" / "stop_gate.py"

C_IDS = ("C1", "C2", "C3", "C4", "C5")
#: ``FORMAT_RULE``: the 21 legacy closeout ids, in the order of ``TASK-TEMPLATE.md``.
LEGACY_IDS = (
    "H1-1",
    "H1-2",
    "H1-3",
    "H1-4",
    "H1-5",
    "H1-6",
    "H1-6a",
    "H1-6b",
    "H1-7",
    "H1-7a",
    "H1-7b",
    "H2-1",
    "H2-2",
    "H2-3",
    "H2-3a",
    "H2-3b",
    "H2-3c",
    "H2-4",
    "H2-5",
    "COMMIT",
    "H2-6",
)
#: Rows that are not closeout rows and keep their ids in both formats.
BODY_IDS = ("PC", "1", "2", "FW")
MIXED_TOKEN = "closeout_format_mixed"
RP_TOKEN = "c_format_with_run_parameters"

C5_PLAN = "c5-fixture"
LEGACY_PLAN = "legacy-fixture"
VALIDATION_CELL = "`python -m pytest tests/test_fixture.py`"
TABLE_HEADER = (
    "| # | Task | Owner | Deliverable | Validation | Status |\n"
    "|---|---|---|---|---|---|\n"
)
RP_BLOCK = (
    "run_parameters:\n"
    '  schema: "run-parameters/1"\n'
    '  decisions: "hdp"\n'
    "  commit_plan: false\n"
    "  exec_after_plan: false\n"
    "  commit_exec: false\n"
    '  push: "never"\n'
    '  tightened_from: "none"\n'
    "  authorization:\n"
    '    schema: "manual"\n'
)
STUB_TEXT: dict[str, str] = {
    "handoff-template.md": "# Handoff template\n",
    "review-state.json": "{}\n",
    "reflection-template.md": "# Reflection template\n",
    "reflection-schema.yaml": "schema: v1\n",
    "known-issues.md": "# Known issues\n",
    "known-issues.yaml": "issues: []\n",
    "current-focus.md": "# Current focus\n",
    "handoff.md": "# Handoff\n",
    "review.md": "# Review\n",
    "reflection.md": "# Reflection\n",
    "metrics.md": "# Metrics\n",
}

OPEN_ROWS_RE = re.compile(r"\[([^\]]*)\]")


# --------------------------------------------------------------------------- helpers


def new_name(module_name: str, name: str) -> Any:
    """Return ``name`` from ``module_name``, or None when the module lacks it."""
    return getattr(importlib.import_module(module_name), name, None)


def module(name: str) -> ModuleType:
    """Import one of the three readers by its package name."""
    return importlib.import_module(name)


def write(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` with LF line ends; create the parents; return the path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def task_row(row_id: str, mark: str) -> str:
    """Return one task-table row with a Validation cell that can fail."""
    return f"| {row_id} | Row {row_id} | coder | out | {VALIDATION_CELL} | {mark} |\n"


def task_text(
    ids: Iterable[str],
    *,
    open_ids: Iterable[str] = (),
    status: str = "in_progress",
    gate: str = "armed",
    extra_meta: str = "",
    slug: str = C5_PLAN,
) -> str:
    """Return a task.md with one table; ``open_ids`` are ``[ ]``, the others ``[x]``."""
    opened = set(open_ids)
    rows = "".join(task_row(rid, "[ ]" if rid in opened else "[x]") for rid in ids)
    return (
        "---\n"
        f'project: "{slug}"\n'
        f'status: "{status}"\n'
        f'stop_gate: "{gate}"\n'
        "meus: []\n"
        f"{extra_meta}"
        "---\n\n"
        "# Task\n\n" + TABLE_HEADER + rows
    )


def make_plan(
    tree: Path,
    ids: Iterable[str],
    *,
    open_ids: Iterable[str] = (),
    status: str = "in_progress",
    gate: str = "armed",
    extra_meta: str = "",
    task_meta: str = "",
    slug: str = C5_PLAN,
) -> Path:
    """Write a plan folder with ``task.md`` and ``implementation-plan.md``; return it.

    ``extra_meta`` goes into both frontmatters, ``task_meta`` into the task's only.
    """
    plan_dir = tree / "docs" / "execution" / "plans" / slug
    write(
        plan_dir / "task.md",
        task_text(
            ids,
            open_ids=open_ids,
            status=status,
            gate=gate,
            extra_meta=extra_meta + task_meta,
            slug=slug,
        ),
    )
    write(
        plan_dir / "implementation-plan.md",
        "---\n"
        f'project: "{slug}"\n'
        f'status: "{status}"\n'
        f"{extra_meta}"
        "---\n\n# Plan\n\nThe fixture plan.\n",
    )
    return plan_dir


def stubs(tree: Path) -> dict[str, Path]:
    """Write the stub closeout inputs under ``tree/stub``; return them by file name."""
    return {name: write(tree / "stub" / name, text) for name, text in STUB_TEXT.items()}


def capture(call: Callable[[], int]) -> tuple[int, str]:
    """Run ``call`` with stdout captured; return its exit code and its stdout."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = call()
    return code, buffer.getvalue()


def run_validator(argv: list[str]) -> tuple[int, str]:
    """Run the closeout validator CLI in-process with ``argv``; return exit code and stdout."""
    validator = module(VALIDATOR_MOD)
    with mock.patch.object(sys, "argv", ["validate_closeout_artifacts.py", *argv]):
        return capture(validator.main)


def closeout_argv(plan_dir: Path, files: Mapping[str, Path]) -> list[str]:
    """Return the validator's closeout path flags for ``plan_dir`` and the stub ``files``."""
    return [
        "--plan",
        str(plan_dir / "implementation-plan.md"),
        "--task",
        str(plan_dir / "task.md"),
        "--handoff",
        str(files["handoff.md"]),
        "--handoff-template",
        str(files["handoff-template.md"]),
        "--review",
        str(files["review.md"]),
        "--review-state-receipt",
        str(files["review-state.json"]),
        "--reflection",
        str(files["reflection.md"]),
        "--reflection-template",
        str(files["reflection-template.md"]),
        "--reflection-schema",
        str(files["reflection-schema.yaml"]),
        "--metrics",
        str(files["metrics.md"]),
        "--known-issues",
        str(files["known-issues.md"]),
        "--known-issues-yaml",
        str(files["known-issues.yaml"]),
        "--current-focus",
        str(files["current-focus.md"]),
    ]


def validator_stage(tree: Path, plan_dir: Path, stage: str) -> dict[str, Any]:
    """Return the validator's ``--stage`` JSON for a fixture plan with stub inputs."""
    _, out = run_validator([*closeout_argv(plan_dir, stubs(tree)), "--stage", stage])
    try:
        parsed: Any = json.loads(out)
    except ValueError:
        return {"checks": {}, "failures": {"_raw": out}}
    return dict(parsed) if isinstance(parsed, dict) else {"failures": {"_raw": out}}


def preflight_checks(tree: Path, plan_dir: Path, stage: str | None) -> dict[str, str]:
    """Return the preflight's failing checks for ``plan_dir`` at ``stage``."""
    failures: dict[str, str] = module(PREFLIGHT_MOD).run_checks(tree, plan_dir, stage)
    return failures


def gate_reading(tree: Path) -> str:
    """Return the stop gate's verdict for ``tree`` as one stable line.

    The reason text is prose, so only the open-row sample in its brackets is kept.
    """
    done, reason, kind, count, task_file = module(STOP_GATE_MOD).evaluate_detail(tree)
    sample = OPEN_ROWS_RE.search(reason) if kind == "open_rows" else None
    rows = sample.group(1) if sample else "-"
    return f"done={done} kind={kind} open={count} rows={rows} task={task_file}"


def format_outcome(ids: frozenset[str]) -> str:
    """Return ``closeout_format(ids)``, ``refused: <text>`` when it raises, or ``absent``.

    The rule and its error are read with ``getattr``, so a reader without them gives
    ``absent`` and the test fails on its assertion.
    """
    closeout_format = new_name(PREFLIGHT_MOD, "closeout_format")
    error = new_name(PREFLIGHT_MOD, "CloseoutFormatError")
    if closeout_format is None or error is None:
        return "absent"
    try:
        return str(closeout_format(ids))
    except error as exc:
        return f"refused: {exc}"


def definitions(source: str, name: str) -> int:
    """Count the assignments to ``name`` and the functions named ``name`` in ``source``."""
    count = 0
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name == name
        ):
            count += 1
        elif isinstance(node, ast.Assign):
            count += sum(
                1 for t in node.targets if isinstance(t, ast.Name) and t.id == name
            )
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            count += int(node.target.id == name)
    return count


def literal_copies(source: str, ids: Iterable[str]) -> int:
    """Count the set, list and tuple literals in ``source`` that hold every one of ``ids``."""
    wanted = set(ids)
    count = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Set | ast.List | ast.Tuple):
            held = {
                elt.value
                for elt in node.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            }
            count += int(wanted <= held)
    return count


# =================================================================== f2p: FORMAT_RULE


def test_f2p_960_1_c_row_ids_are_c1_to_c5() -> None:
    """FORMAT_RULE: ``C_ROW_IDS`` holds ``C1`` to ``C5`` and nothing else."""
    c_ids = new_name(PREFLIGHT_MOD, "C_ROW_IDS")
    assert c_ids is not None, "completion_preflight has no C_ROW_IDS"
    assert set(c_ids) == set(C_IDS)


def test_f2p_960_2_legacy_closeout_ids_are_the_twenty_one() -> None:
    """FORMAT_RULE: ``LEGACY_CLOSEOUT_IDS`` holds the 21 legacy ids."""
    legacy_ids = new_name(PREFLIGHT_MOD, "LEGACY_CLOSEOUT_IDS")
    assert legacy_ids is not None, "completion_preflight has no LEGACY_CLOSEOUT_IDS"
    legacy = list(legacy_ids)
    assert len(legacy) == len(set(legacy)) == 21
    assert set(legacy) == set(LEGACY_IDS)


def test_f2p_960_3_legacy_task_is_legacy() -> None:
    """FORMAT_RULE: no C id gives ``legacy``, with or without body rows."""
    assert format_outcome(frozenset({*BODY_IDS, *LEGACY_IDS})) == "legacy"
    assert format_outcome(frozenset({"PC", "1", "H1-1", "H2-6"})) == "legacy"
    assert format_outcome(frozenset(BODY_IDS)) == "legacy"


def test_f2p_960_4_c_task_is_c5() -> None:
    """FORMAT_RULE: any C id gives ``c5``; body rows keep their ids."""
    assert format_outcome(frozenset({*BODY_IDS, *C_IDS})) == "c5"
    assert format_outcome(frozenset({"PC", "C1"})) == "c5"


def test_f2p_960_5_c_ids_with_any_legacy_id_are_mixed() -> None:
    """FORMAT_RULE negative: C ids with any one of the 21 legacy ids are refused."""
    outcomes = {
        legacy: format_outcome(frozenset({*BODY_IDS, *C_IDS, legacy}))
        for legacy in LEGACY_IDS
    }
    not_refused = {k: v for k, v in outcomes.items() if MIXED_TOKEN not in v}
    assert not not_refused, f"not refused as {MIXED_TOKEN}: {not_refused}"


def test_f2p_960_6_c_ids_with_h2_5a_are_mixed() -> None:
    """FORMAT_RULE negative: the old seal row ``H2-5a`` beside C ids is refused too."""
    assert MIXED_TOKEN in format_outcome(frozenset({"PC", *C_IDS, "H2-5a"}))


# ========================================================== f2p: C_SETS in the readers


def test_f2p_960_7_preflight_structural_lets_c3_to_c5_stay_open(tmp_path: Path) -> None:
    """C_SETS: the structural pending set of a ``c5`` task is C3, C4, C5."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C3", "C4", "C5"))
    failures = preflight_checks(tree, plan_dir, "structural")
    assert "task_rows" not in failures, failures.get("task_rows")
    make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C2", "C3"))
    failures = preflight_checks(tree, plan_dir, "structural")
    assert "C2" in failures.get("task_rows", ""), failures


def test_f2p_960_8_preflight_readiness_and_final_c_sets(tmp_path: Path) -> None:
    """C_SETS: readiness lets C4 and C5 stay open; final lets none."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C4", "C5"))
    failures = preflight_checks(tree, plan_dir, "readiness")
    assert "task_rows" not in failures, failures.get("task_rows")
    make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C3", "C4", "C5"))
    failures = preflight_checks(tree, plan_dir, "readiness")
    assert "C3" in failures.get("task_rows", ""), failures
    make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C5",), status="complete")
    failures = preflight_checks(tree, plan_dir, "final")
    assert "C5" in failures.get("task_rows", ""), failures


def test_f2p_960_9_validator_structural_pending_rows_c_set(tmp_path: Path) -> None:
    """C_SETS: the validator's structural ``pending_rows`` accepts C3 to C5 open."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C3", "C4", "C5"))
    result = validator_stage(tree, plan_dir, "structural")
    assert result["checks"].get("pending_rows") == "pass", result["failures"]


def test_f2p_960_10_validator_readiness_pending_rows_c_set(tmp_path: Path) -> None:
    """C_SETS: readiness accepts C4 and C5 open and refuses C3 open."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C4", "C5"))
    result = validator_stage(tree, plan_dir, "readiness")
    assert result["checks"].get("pending_rows") == "pass", result["failures"]
    make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C3", "C4", "C5"))
    result = validator_stage(tree, plan_dir, "readiness")
    assert "C3" in result["failures"].get("pending_rows", ""), result["failures"]


def test_f2p_960_11_validator_required_rows_are_c2_c3_c4(tmp_path: Path) -> None:
    """C_SETS: a ``c5`` task needs C2, C3, C4, not the legacy rows."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C3", "C4", "C5"))
    result = validator_stage(tree, plan_dir, "structural")
    assert result["checks"].get("task_closeout") == "pass", result["failures"]
    make_plan(tree, (*BODY_IDS, "C1", "C2", "C4", "C5"), open_ids=("C4", "C5"))
    result = validator_stage(tree, plan_dir, "structural")
    refusal = result["failures"].get("task_closeout", "")
    assert "C3" in refusal, result["failures"]
    assert "H1-7" not in refusal, refusal


def test_f2p_960_13_validator_refuses_a_mixed_task(tmp_path: Path) -> None:
    """FORMAT_RULE negative: the validator stage refuses C ids with ``H2-6``."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS, "H2-6"))
    result = validator_stage(tree, plan_dir, "structural")
    assert result.get("status") == "FAIL", result
    assert MIXED_TOKEN in json.dumps(result["failures"]), result["failures"]


def test_f2p_960_14_preflight_refuses_a_mixed_task(tmp_path: Path) -> None:
    """FORMAT_RULE negative: the preflight refuses C ids with ``H1-1``, done and stage mode."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(tree, (*BODY_IDS, *C_IDS, "H1-1"), gate="released:done")
    assert MIXED_TOKEN in json.dumps(preflight_checks(tree, plan_dir, None))
    make_plan(tree, (*BODY_IDS, *C_IDS, "H1-1"))
    assert MIXED_TOKEN in json.dumps(preflight_checks(tree, plan_dir, "structural"))


def test_f2p_960_15_c_task_with_run_parameters_is_refused(tmp_path: Path) -> None:
    """RP_BLOCK_RULE: a ``c5`` task with a ``run_parameters`` block is refused.

    The block is a valid ``manual`` block in both carriers (``test_p2p_960_5``), so only
    the rule can refuse.
    """
    tree = tmp_path / "tree"
    plan_dir = make_plan(
        tree,
        (*BODY_IDS, *C_IDS),
        open_ids=("C3", "C4", "C5"),
        extra_meta=RP_BLOCK,
        task_meta="bound_sessions: []\n",
    )
    result = validator_stage(tree, plan_dir, "structural")
    assert RP_TOKEN in json.dumps(result["failures"]), result["failures"]


def test_f2p_960_16_stop_gate_c5_open_is_not_done(tmp_path: Path) -> None:
    """A ``c5`` plan with C5 open is not DONE, even with ``released:done``."""
    tree = tmp_path / "tree"
    make_plan(tree, (*BODY_IDS, *C_IDS), open_ids=("C5",), gate="released:done")
    done = module(STOP_GATE_MOD).evaluate_detail(tree)[0]
    assert done is False, gate_reading(tree)
    make_plan(tree, (*BODY_IDS, *C_IDS), gate="released:done")
    assert module(STOP_GATE_MOD).evaluate_detail(tree)[0] is True, gate_reading(tree)


# ============================================================ f2p: control binding


def test_f2p_960_17_one_definition_of_each_id_set() -> None:
    """Control binding: ``FORMAT_RULE`` is defined once, in the preflight; the others import it."""
    preflight = PREFLIGHT_PATH.read_text(encoding="utf-8")
    validator = VALIDATOR_PATH.read_text(encoding="utf-8")
    stop_gate = STOP_GATE_PATH.read_text(encoding="utf-8")
    names = ("C_ROW_IDS", "LEGACY_CLOSEOUT_IDS", "closeout_format")
    assert {n: definitions(preflight, n) for n in names} == dict.fromkeys(names, 1)
    for label, source in (("validator", validator), ("stop_gate", stop_gate)):
        assert {n: definitions(source, n) for n in names} == dict.fromkeys(names, 0), (
            label
        )
        assert literal_copies(source, C_IDS) == 0, f"{label} holds a copy of the C ids"
        assert literal_copies(source, LEGACY_IDS) == 0, f"{label} copies the legacy ids"
    imports = [
        alias.name
        for node in ast.walk(ast.parse(validator))
        if isinstance(node, ast.ImportFrom) and node.module == PREFLIGHT_MOD
        for alias in node.names
    ]
    assert "closeout_format" in imports, imports
    assert "closeout_format" in stop_gate and "completion_preflight" in stop_gate


# ====================================================================== p2p: legacy


def test_p2p_960_1_legacy_preflight_pending_sets(tmp_path: Path) -> None:
    """The preflight's legacy pending sets are unchanged, read by behaviour."""
    tree = tmp_path / "tree"
    ids = (*BODY_IDS, *LEGACY_IDS)
    plan_dir = make_plan(
        tree, ids, open_ids=("H2-4", "H2-5", "COMMIT", "H2-6"), slug=LEGACY_PLAN
    )
    assert "task_rows" not in preflight_checks(tree, plan_dir, "structural")
    assert "H2-4" in preflight_checks(tree, plan_dir, "readiness").get("task_rows", "")
    make_plan(tree, ids, open_ids=("H2-5", "COMMIT", "H2-6"), slug=LEGACY_PLAN)
    assert "task_rows" not in preflight_checks(tree, plan_dir, "readiness")
    make_plan(tree, ids, open_ids=("H2-6",), status="complete", slug=LEGACY_PLAN)
    assert "H2-6" in preflight_checks(tree, plan_dir, "final").get("task_rows", "")


def test_p2p_960_2_legacy_validator_pending_rows(tmp_path: Path) -> None:
    """The validator's legacy ``pending_rows`` sets are unchanged."""
    tree = tmp_path / "tree"
    ids = (*BODY_IDS, *LEGACY_IDS)
    plan_dir = make_plan(
        tree, ids, open_ids=("H2-4", "H2-5", "COMMIT", "H2-6"), slug=LEGACY_PLAN
    )
    assert (
        validator_stage(tree, plan_dir, "structural")["checks"]["pending_rows"]
        == "pass"
    )
    readiness = validator_stage(tree, plan_dir, "readiness")
    assert "H2-4" in readiness["failures"].get("pending_rows", ""), readiness
    make_plan(tree, ids, open_ids=("H2-5", "COMMIT", "H2-6"), slug=LEGACY_PLAN)
    assert (
        validator_stage(tree, plan_dir, "readiness")["checks"]["pending_rows"] == "pass"
    )


def test_p2p_960_3_legacy_required_rows(tmp_path: Path) -> None:
    """A legacy task still needs H2-1, and the full legacy set passes ``task_closeout``."""
    tree = tmp_path / "tree"
    without = tuple(r for r in LEGACY_IDS if r != "H2-1")
    plan_dir = make_plan(tree, (*BODY_IDS, *without), slug=LEGACY_PLAN)
    result = validator_stage(tree, plan_dir, "structural")
    assert "H2-1" in result["failures"].get("task_closeout", ""), result["failures"]
    make_plan(
        tree,
        (*BODY_IDS, *LEGACY_IDS),
        open_ids=("H2-4", "H2-5", "COMMIT", "H2-6"),
        slug=LEGACY_PLAN,
    )
    result = validator_stage(tree, plan_dir, "structural")
    assert result["checks"].get("task_closeout") == "pass", result["failures"]


def test_p2p_960_4_legacy_stop_gate_done(tmp_path: Path) -> None:
    """A legacy ``released:done`` is honoured as recorded; armed open rows block."""
    tree = tmp_path / "tree"
    ids = (*BODY_IDS, *LEGACY_IDS)
    make_plan(tree, ids, open_ids=("H2-6",), gate="released:done", slug=LEGACY_PLAN)
    done, _, kind, *_ = module(STOP_GATE_MOD).evaluate_detail(tree)
    assert (done, kind) == (True, "released")
    make_plan(tree, ids, open_ids=("H2-6",), slug=LEGACY_PLAN)
    assert gate_reading(tree).startswith("done=False kind=open_rows open=1 rows=H2-6")


def test_p2p_960_5_legacy_task_with_run_parameters_passes(tmp_path: Path) -> None:
    """RP_BLOCK_RULE control: the ``manual`` block is valid on a legacy task."""
    tree = tmp_path / "tree"
    plan_dir = make_plan(
        tree,
        (*BODY_IDS, *LEGACY_IDS),
        open_ids=("H2-4", "H2-5", "COMMIT", "H2-6"),
        extra_meta=RP_BLOCK,
        task_meta="bound_sessions: []\n",
        slug=LEGACY_PLAN,
    )
    result = validator_stage(tree, plan_dir, "structural")
    assert result["checks"].get("run_parameters") == "pass", result["failures"]
