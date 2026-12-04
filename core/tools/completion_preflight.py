"""Check the ``done`` evidence of one plan folder (report R§5.2, AC-E.2).

Plan: docs/execution/plans/2026-10-15-scheduled-credits-runs (Component E).
The credits monitor (``.agent/skills/claude-credits/Watch-CreditsRuns.ps1``)
runs this tool on the tree of a run whose final Status is ``DONE``. The run is
``done`` only when every check holds; else it is ``done_unverified`` and the
notice names the missing check ids.

Usage::

    completion_preflight.py --plan <folder> --tree <path> --json

``--plan`` is relative to ``--tree`` and must name one folder directly under
``<tree>/docs/execution/plans/``. ``--tree`` must be an existing directory.

stdout is one JSON object: ``ok`` (bool), ``missing`` (check ids in a fixed
order) and ``details`` (one reason per missing id). Exit codes: 0 ok, 1 one or
more checks missing, 2 usage error. The tool reads only.

The checks, in order:

* ``task_rows``: every task table row is ``[x]`` or a valid ``[B]``. A valid
  ``[B]`` row names a follow-up, cites ``B-<row>`` and the file holds a
  ``### B-<row>`` block.
* ``stop_gate``: the frontmatter ``stop_gate`` is ``released:done``.
* ``approved_verdict``: ``.agent/context/handoffs/{plan}-implementation-critical-review.md``
  exists, holds the review markers, and its last ``verdict:`` line is
  ``approved``.
* ``handoff``: ``{plan}-handoff.md`` when ``meus`` is empty, else
  ``{plan}-{MEU}-handoff.md`` for each MEU; each holds the handoff markers.
* ``reflection``: ``docs/execution/reflections/{plan}-reflection.md`` holds the
  reflection markers.
* ``metrics``: ``docs/execution/metrics.md`` has a table row that names the
  plan folder or one of its MEUs.

The markers are the patterns of ``.agent/skills/completion-preflight/SKILL.md``.
They match without regard to case, as ``Select-String`` does there.

The stage mode (plan docs/execution/plans/2026-10-17-run-parameters, B-4; report
R§4.6 "Check-by-stage matrix") checks a run that is still closing out::

    completion_preflight.py --stage structural|readiness|final --plan <folder> --tree <path>

stdout is one JSON object: ``ok``, ``stage``, ``missing`` and ``details``. The checks
are the six above plus ``plan_task_status``, with three changes: ``task_rows`` lets
the rows of the stage's pending set (``PENDING_SETS``) stay open, ``stop_gate`` is
``armed`` before ``final`` and ``released:done`` at it, and ``plan_task_status``
wants the plan's and the task's ``status`` equal to the stage's value. ``--stage``
with ``--json`` is a usage error, and so is a stage outside ``STAGES``.

The two closeout row formats (``FORMAT_RULE``): a task with any of the five rows
``C_ROW_IDS`` is in the ``c5`` format, and any other task is in the ``legacy`` format.
``closeout_format`` is the one statement of the rule; the closeout validator and the
stop gate call it. A task that holds C rows together with a legacy closeout row
(``LEGACY_CLOSEOUT_IDS`` or ``LEGACY_EXTRA_IDS``) is refused with
``closeout_format_mixed``. The checks read the format first: a ``c5`` task uses the
pending sets ``C_PENDING_SETS``, a legacy task ``PENDING_SETS``, and a mixed task fails
``task_rows`` with the refusal.

The small session adds two library checks that the closeout validator re-exports.
``check_plan_review`` accepts a plan whose ``{plan}-plan-critical-review.md`` exists,
and accepts a plan with no such file only when the run-store verb ``exemption-show``
(``tools/orch_store.py``, ``EXEMPTION``) prints ``exemption_ok`` for the session; that
verb is the one exemption check, so this module calls it as a process and reads no
store itself. ``screen_paths`` is ``SCREEN_RULE``: the changed paths that a small
session may hold (product source and tests, its own plan folder, handoff and
reflection, and at C4 its own execution review). The orchestrator screens the declared
write set at admission with it, and the closeout screens the worker's own changes at C4.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NoReturn

EXIT_OK = 0
EXIT_MISSING = 1
EXIT_USAGE = 2

PLANS_DIR = Path("docs") / "execution" / "plans"
HANDOFFS_DIR = Path(".agent") / "context" / "handoffs"
REFLECTIONS_DIR = Path("docs") / "execution" / "reflections"
METRICS_FILE = Path("docs") / "execution" / "metrics.md"

CHECK_IDS = (
    "task_rows",
    "stop_gate",
    "approved_verdict",
    "handoff",
    "reflection",
    "metrics",
)

#: The closeout stages, in order (R§4.6).
STAGES = ("structural", "readiness", "final")

#: The rows each stage lets stay open: the matrix's pending-rows column. The closeout
#: validator imports this constant, so both validators read one set.
PENDING_SETS: dict[str, frozenset[str]] = {
    "structural": frozenset({"H2-4", "H2-5", "COMMIT", "H2-6"}),
    "readiness": frozenset({"H2-5", "COMMIT", "H2-6"}),
    "final": frozenset(),
}

#: ``FORMAT_RULE``: the five closeout rows of the ``c5`` format, in order.
C_ROW_IDS: tuple[str, ...] = ("C1", "C2", "C3", "C4", "C5")
#: ``FORMAT_RULE``: the 21 closeout rows of the ``legacy`` format, in the order of the
#: legacy block of ``templates/TASK-TEMPLATE.md``.
LEGACY_CLOSEOUT_IDS: tuple[str, ...] = (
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
#: The old legacy rows outside the 21 that a ``c5`` task may not hold either: the seal
#: row of older task files (``FORMAT_RULE``).
LEGACY_EXTRA_IDS = frozenset({"H2-5a"})
#: The names ``closeout_format`` returns.
FORMAT_LEGACY = "legacy"
FORMAT_C5 = "c5"
#: The refusal token of a task that holds both row formats.
FORMAT_MIXED_TOKEN = "closeout_format_mixed"
#: The ``c5`` row whose ``[x]`` with ``released:done`` is DONE: the land row.
C_DONE_ROW = C_ROW_IDS[-1]

#: ``C_SETS``: the rows each stage lets stay open in a ``c5`` task (the C form of
#: ``PENDING_SETS``).
C_PENDING_SETS: dict[str, frozenset[str]] = {
    "structural": frozenset({"C3", "C4", "C5"}),
    "readiness": frozenset({"C4", "C5"}),
    "final": frozenset(),
}
#: The pending sets of each row format: one map for each format.
PENDING_SETS_BY_FORMAT: dict[str, dict[str, frozenset[str]]] = {
    FORMAT_LEGACY: PENDING_SETS,
    FORMAT_C5: C_PENDING_SETS,
}

#: The plan and task ``status`` each stage expects.
STAGE_STATUS = {
    "structural": "in_progress",
    "readiness": "in_progress",
    "final": "complete",
}

#: The task ``stop_gate`` each stage expects.
STAGE_GATE = {"structural": "armed", "readiness": "armed", "final": "released:done"}

#: The stage checks: the six legacy ids, then the plan and task status pair.
STAGE_CHECK_IDS = (*CHECK_IDS, "plan_task_status")

PLAN_FILE = "implementation-plan.md"

#: The plan-review file of a plan: ``{plan}`` and this suffix, under ``HANDOFFS_DIR``.
PLAN_REVIEW_SUFFIX = "-plan-critical-review.md"
#: The execution-review file of a plan: ``{plan}`` and this suffix, under ``HANDOFFS_DIR``.
EXECUTION_REVIEW_SUFFIX = "-implementation-critical-review.md"
#: The run-store tool whose ``exemption-show`` verb is the one exemption check.
STORE_TOOL = Path(__file__).resolve().parent / "orch_store.py"
#: The one answer of ``exemption-show`` that exempts a plan from its plan review.
EXEMPTION_OK = "exemption_ok"
#: How long the ``exemption-show`` process may run before the check refuses.
EXEMPTION_TIMEOUT_S = 60

#: ``SCREEN_RULE``: the roots of product source and its tests, which pass.
SCREEN_PRODUCT_ROOTS = ("packages/", "ui/", "tests/")
#: The tool and harness roots, which fail with the reason ``governed_root:<root>``.
SCREEN_GOVERNED_ROOTS = (".claude/", "tools/", ".github/")
#: The top-level policy files, which fail with the reason ``governance:<file>``.
SCREEN_GOVERNANCE_FILES = ("AGENTS.md", "GUARDRAILS.md")
#: A path with this component is a migration and fails with the reason ``migration``.
SCREEN_MIGRATIONS = "migrations"
#: The root of the agent records; a path under it that is not a record of the session
#: fails with the reason ``agent_path``.
SCREEN_AGENT_ROOT = ".agent/"

REVIEW_MARKERS = ("verdict:", "findings_count:", "Finding|Severity")
HANDOFF_MARKERS = (
    "Acceptance Criteria|AC-",
    "CACHE BOUNDARY",
    "Evidence|FAIL_TO_PASS",
    "Changed Files",
)
REFLECTION_MARKERS = (
    "Friction Log|Execution Trace",
    "Pattern Extraction|Patterns to KEEP",
    "Decisions Log",
    "Next Session Design Rules|RULE-",
    "Efficiency Metrics",
    "Rule Adherence",
    "Instruction Coverage|schema: v1",
    "sections:",
    "loaded:",
    "decisive_rules:",
)
#: The reflection template versions. A reflection with no ``template_version`` key is v2.
REFLECTION_V2 = "2.0"
REFLECTION_V3 = "3.0"
#: The v3 markers (MEU-982): the facts block replaces the fixed-value self-scores, so
#: ``Rule Adherence`` is gone, and the session questions and the residue ledger are new.
REFLECTION_MARKERS_V3 = (
    "Session Facts",
    "Friction Log|Execution Trace",
    "Session Questions",
    "Decisions Log",
    "Pattern Extraction|Patterns to KEEP",
    "Next Session Design Rules|RULE-",
    "Efficiency Metrics",
    "Residue Ledger",
    "Instruction Coverage|schema: v1",
    "sections:",
    "loaded:",
    "decisive_rules:",
)

STATUS_CELL_RE = re.compile(r"^`?\[(x|X| |/|B)\]`?$")
VERDICT_LINE_RE = re.compile(r"^\s*[*_`]*verdict[*_`]*\s*:\s*(.*?)\s*$", re.IGNORECASE)
FRONTMATTER_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")
FOLLOW_UP_RE = re.compile(r"follow[- ]up", re.IGNORECASE)
MEU_ID_RE = re.compile(r"^MEU-[A-Za-z0-9][A-Za-z0-9-]*$")
TOKEN_SPLIT_RE = re.compile(r"[\s,;()]+")


class UsageError(Exception):
    """A usage error: the tool exits 2 and checks nothing."""


class CloseoutFormatError(ValueError):
    """A task holds rows of both closeout formats (``closeout_format_mixed``)."""


def closeout_format(row_ids: Iterable[str]) -> str:
    """Return the closeout row format of a task from its row ids (``FORMAT_RULE``).

    A task with any id of ``C_ROW_IDS`` is ``c5``; any other task is ``legacy``. The body
    rows (``PC``, the implementation rows, ``FW`` and the others) keep their ids in both
    formats.

    Args:
        row_ids: The row ids of the task's tables.

    Returns:
        ``FORMAT_C5`` or ``FORMAT_LEGACY``.

    Raises:
        CloseoutFormatError: The task holds C rows together with a legacy closeout row
            (``LEGACY_CLOSEOUT_IDS`` or ``LEGACY_EXTRA_IDS``). The message starts with
            ``closeout_format_mixed``.
    """
    ids = frozenset(row_ids)
    c_rows = ids.intersection(C_ROW_IDS)
    if not c_rows:
        return FORMAT_LEGACY
    legacy_rows = ids.intersection(LEGACY_CLOSEOUT_IDS) | (ids & LEGACY_EXTRA_IDS)
    if legacy_rows:
        raise CloseoutFormatError(
            f"{FORMAT_MIXED_TOKEN}: the task holds the C rows {sorted(c_rows)} and the "
            f"legacy closeout rows {sorted(legacy_rows)}; a task uses one row format"
        )
    return FORMAT_C5


def pending_set_for(row_format: str, stage: str) -> frozenset[str]:
    """Return the rows that ``stage`` lets stay open in a task of ``row_format``.

    Raises:
        KeyError: ``row_format`` or ``stage`` is unknown.
    """
    return PENDING_SETS_BY_FORMAT[row_format][stage]


def task_row_ids(text: str) -> frozenset[str]:
    """Return the ids of the task-table rows of ``text``: rows whose last cell is a status.

    The rows are the ones ``check_task_rows`` reads, fenced copies included.
    """
    ids: set[str] = set()
    for line in text.splitlines():
        cells = table_cells(line)
        if not cells or len(cells) < 2 or not STATUS_CELL_RE.match(cells[-1]):
            continue
        ids.add(row_id(cells[0]))
    return frozenset(ids)


def _format_of_task(text: str) -> tuple[str, str | None]:
    """Return the row format of a task text and, for a mixed task, the refusal.

    A mixed task has no format of its own; it reads as ``legacy`` and its refusal is
    the second item, which the caller reports as the ``task_rows`` failure.
    """
    try:
        return closeout_format(task_row_ids(text)), None
    except CloseoutFormatError as exc:
        return FORMAT_LEGACY, str(exc)


class _Parser(argparse.ArgumentParser):
    """An argument parser whose errors exit 2 with one JSON line."""

    def error(self, message: str) -> NoReturn:
        emit({"ok": False, "missing": [], "error": f"usage: {message}"})
        sys.exit(EXIT_USAGE)


def emit(payload: dict[str, object]) -> None:
    """Write ``payload`` to stdout as one JSON line."""
    sys.stdout.write(json.dumps(payload, sort_keys=False) + "\n")
    sys.stdout.flush()


def build_parser() -> _Parser:
    """Return the CLI parser."""
    parser = _Parser(prog="completion_preflight.py", add_help=True)
    parser.add_argument("--plan", required=True, help="plan folder, relative to --tree")
    parser.add_argument("--tree", required=True, help="the tree root")
    parser.add_argument("--json", action="store_true", help="write one JSON line")
    parser.add_argument(
        "--stage",
        choices=STAGES,
        help="check one closeout stage instead of done (not with --json)",
    )
    parser.add_argument(
        "--plan-review",
        action="store_true",
        help="check only the plan review or its exemption",
    )
    parser.add_argument("--store", help="the run store of the exemption check")
    parser.add_argument("--campaign", help="the campaign of the exemption check")
    parser.add_argument("--session", help="the session of the exemption check")
    parser.add_argument("--repo", help="the repository of the campaign charter")
    parser.add_argument(
        "--timeout-s",
        type=_timeout_value,
        default=None,
        help=f"the exemption-show limit in seconds (default {EXEMPTION_TIMEOUT_S})",
    )
    return parser


def _timeout_value(text: str) -> float:
    """A ``--timeout-s`` value: a finite number above 0."""
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from exc
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"not a number above 0: {text!r}")
    return value


def _review_token(reason: str) -> str:
    """The refusal token of a plan-review reason (``--plan-review``).

    The token is the first word of the ``exemption-show`` answer when the reason holds
    one, else the first word of the reason, without a last ``:``.
    """
    marker = "and no exemption: "
    head, found, answer = reason.partition(marker)
    text = answer if found else head
    words = text.split()
    return words[0].rstrip(":") if words else "plan_review_bad"


def _plan_review_main(parser: _Parser, args: argparse.Namespace) -> int:
    """``--plan-review``: check only the plan review; write one JSON line.

    Exit 0 with ``{"ok": true}``, or exit 1 with ``{"ok": false, "token", "detail"}``.
    A missing store, campaign or session, or ``--json`` or ``--stage``, exits 2.
    """
    if args.json or args.stage is not None:
        parser.error("--plan-review does not take --json or --stage")
    absent = [
        flag
        for flag, value in (
            ("--store", args.store),
            ("--campaign", args.campaign),
            ("--session", args.session),
        )
        if not value
    ]
    if absent:
        parser.error("--plan-review needs " + ", ".join(absent))
    try:
        tree, plan_dir = resolve_plan(args.tree, args.plan)
    except (UsageError, OSError) as exc:
        emit({"ok": False, "missing": [], "error": f"usage: {exc}"})
        return EXIT_USAGE
    reason = check_plan_review(
        tree,
        plan_dir.name,
        db=Path(args.store),
        campaign=args.campaign,
        session=args.session,
        repo=None if args.repo is None else Path(args.repo),
        timeout_s=args.timeout_s,
    )
    if reason is None:
        emit({"ok": True})
        return EXIT_OK
    emit({"ok": False, "token": _review_token(reason), "detail": reason})
    return EXIT_MISSING


def resolve_plan(tree_arg: str, plan_arg: str) -> tuple[Path, Path]:
    """Return the resolved tree and plan folder, or raise ``UsageError``.

    The plan folder must be one folder directly under ``docs/execution/plans/``
    of the tree. It need not exist: an absent folder fails every check.
    """
    tree = Path(tree_arg)
    if not tree.is_dir():
        raise UsageError(f"the tree is not a directory: {tree_arg}")
    tree = tree.resolve()
    plan_rel = Path(plan_arg)
    if plan_rel.is_absolute():
        raise UsageError("--plan must be relative to --tree")
    plans_root = (tree / PLANS_DIR).resolve()
    plan = (tree / plan_rel).resolve()
    if plan.parent != plans_root:
        raise UsageError(
            f"the plan folder is not directly under {PLANS_DIR.as_posix()}/"
        )
    return tree, plan


def read_text(path: Path) -> str | None:
    """Return the UTF-8 text of ``path``, or None when it is not a readable file."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError, PermissionError):
        return None


def missing_markers(text: str, markers: Sequence[str]) -> list[str]:
    """Return the markers (regex patterns, any case) that ``text`` does not match."""
    return [m for m in markers if not re.search(m, text, re.IGNORECASE | re.MULTILINE)]


def frontmatter(text: str) -> dict[str, str]:
    """Return the top-level ``key: value`` pairs of the leading ``---`` block.

    Values keep their raw text, without an inline comment. A block list that
    follows a key with no value is joined as ``[a, b]`` in YAML flow form.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    pairs: dict[str, str] = {}
    current: str | None = None
    items: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = FRONTMATTER_KEY_RE.match(line)
        if match:
            if current is not None and items:
                pairs[current] = json.dumps(items)
            key: str = match.group(1)
            current, items = key, []
            pairs[key] = strip_comment(match.group(2))
            continue
        stripped = line.strip()
        if current is not None and stripped.startswith("- ") and not pairs[current]:
            items.append(unquote(strip_comment(stripped[2:])))
    if current is not None and items:
        pairs[current] = json.dumps(items)
    return pairs


def strip_comment(value: str) -> str:
    """Return ``value`` without a ``#`` comment that is outside quotes."""
    value = value.strip()
    if value.startswith(('"', "'")):
        end = value.find(value[0], 1)
        return value[: end + 1] if end > 0 else value
    hash_at = value.find(" #")
    return value[:hash_at].rstrip() if hash_at >= 0 else value


def unquote(value: str) -> str:
    """Return ``value`` without one pair of surrounding quotes."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_meus(raw: str | None) -> list[str] | None:
    """Return the MEU ids of the ``meus`` value, or None when it is not readable."""
    if raw is None:
        return None
    raw = raw.strip()
    if raw in ("", "[]", "null", "~"):
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        value = [unquote(part) for part in raw.strip("[]").split(",") if part.strip()]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    meus = [v.strip() for v in value]
    if not all(MEU_ID_RE.match(m) for m in meus):
        return None
    return meus


def table_cells(line: str) -> list[str] | None:
    """Return the cells of a Markdown table line, or None for any other line."""
    stripped = line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|")) or len(stripped) < 2:
        return None
    return [cell.strip() for cell in stripped[1:-1].split("|")]


def row_id(cell: str) -> str:
    """Return the row id of a first cell, without emphasis or code marks."""
    return cell.strip().strip("*_`").strip()


def check_task_rows(text: str, pending: frozenset[str] = frozenset()) -> str | None:
    """Return why the task rows fail, or None when every row is done or validly blocked.

    A row in ``pending`` may also be open (``[ ]`` or ``[/]``): a stage's pending set.
    """
    open_rows: list[str] = []
    bad_blocks: list[str] = []
    rows = 0
    for line in text.splitlines():
        cells = table_cells(line)
        if not cells or len(cells) < 2:
            continue
        status = STATUS_CELL_RE.match(cells[-1])
        if not status:
            continue
        rows += 1
        mark = status.group(1)
        rid = row_id(cells[0])
        if mark in ("x", "X"):
            continue
        if mark in (" ", "/") and rid in pending:
            continue
        if mark == "B" and valid_block(text, line, rid):
            continue
        (bad_blocks if mark == "B" else open_rows).append(rid)
    if rows == 0:
        return "no task rows"
    reasons = []
    if open_rows:
        reasons.append("open rows: " + ", ".join(open_rows))
    if bad_blocks:
        reasons.append("[B] rows without evidence: " + ", ".join(bad_blocks))
    return "; ".join(reasons) or None


def valid_block(text: str, line: str, rid: str) -> bool:
    """Return True when a ``[B]`` row names a follow-up, cites ``B-<row>`` and has its block."""
    if not rid:
        return False
    cite = re.compile(rf"(?<![A-Za-z0-9-])B-{re.escape(rid)}(?![A-Za-z0-9-])")
    block = re.compile(rf"^###\s+B-{re.escape(rid)}(?![A-Za-z0-9-])", re.MULTILINE)
    return bool(FOLLOW_UP_RE.search(line) and cite.search(line) and block.search(text))


def check_stop_gate(
    meta: dict[str, str], expected: str = "released:done"
) -> str | None:
    """Return why the stop gate fails, or None when it is ``expected``."""
    gate = unquote(meta.get("stop_gate", ""))
    if gate == expected:
        return None
    reason = f"stop_gate is {gate or 'absent'}"
    return (
        reason
        if expected == "released:done"
        else f"{reason}; the stage wants {expected}"
    )


def check_plan_task_status(
    task_meta: dict[str, str], plan_text: str | None, expected: str
) -> str | None:
    """Return why the plan and task statuses fail, or None when both are ``expected``."""
    if plan_text is None:
        return f"no {PLAN_FILE}"
    task_status = unquote(task_meta.get("status", ""))
    plan_status = unquote(frontmatter(plan_text).get("status", ""))
    if task_status == expected and plan_status == expected:
        return None
    return (
        f"PLAN_TASK_STATUS: task status is {task_status or 'absent'} and plan status "
        f"is {plan_status or 'absent'}; the stage wants {expected}"
    )


def check_review(path: Path) -> str | None:
    """Return why the implementation review fails, or None when it is approved."""
    text = read_text(path)
    if text is None:
        return f"no file {path.name}"
    absent = missing_markers(text, REVIEW_MARKERS)
    if absent:
        return "review markers missing: " + ", ".join(absent)
    verdicts = [m.group(1) for m in map(VERDICT_LINE_RE.match, text.splitlines()) if m]
    last = unquote(verdicts[-1].strip("*_` ")) if verdicts else ""
    return None if last.lower() == "approved" else f"last verdict is {last or 'empty'}"


def _plan_slug_fault(plan: str) -> str | None:
    """Why ``plan`` is not one plan folder name, or None when it is one."""
    if not plan or plan in (".", "..") or "/" in plan or "\\" in plan:
        return f"plan_slug_bad: {plan!r} is not one plan folder name"
    return None


def _exemption_show(
    db: Path,
    campaign: str,
    session: str,
    repo: Path | None,
    timeout_s: float | None = None,
) -> str | None:
    """Run ``orch_store.py exemption-show``; None on ``exemption_ok``, else why not.

    The verb opens the store read only. Only exit 0 with a first stdout line whose first
    word is ``exemption_ok`` exempts; any other answer, a timeout or a process that does
    not start is the reason that the check refuses. ``timeout_s`` limits the process
    (None: ``EXEMPTION_TIMEOUT_S``).
    """
    limit = EXEMPTION_TIMEOUT_S if timeout_s is None else timeout_s
    command = [
        sys.executable,
        str(STORE_TOOL),
        "exemption-show",
        "--db",
        str(db),
        "--campaign",
        campaign,
        "--session",
        session,
    ]
    if repo is not None:
        command += ["--repo", str(repo)]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="replace",
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=limit,
        )
    except subprocess.TimeoutExpired:
        return f"exemption_check_timeout: exemption-show ran over {limit:g} s"
    except OSError as exc:
        return f"exemption_check_failed: {exc}"
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    if done.returncode == EXIT_OK and first.split(" ", 1)[0] == EXEMPTION_OK:
        return None
    if first:
        return first
    errors = [line.strip() for line in done.stderr.splitlines() if line.strip()]
    tail = errors[-1] if errors else "no output"
    return f"exemption_check_failed: exemption-show exited {done.returncode}: {tail}"


def check_plan_review(
    tree: Path,
    plan: str,
    *,
    db: Path | str | None = None,
    campaign: str | None = None,
    session: str | None = None,
    repo: Path | None = None,
    timeout_s: float | None = None,
) -> str | None:
    """Return why the plan review fails, or None when it is present or exempted.

    The review is present when ``{plan}-plan-critical-review.md`` exists under ``tree``'s
    ``HANDOFFS_DIR``. With no such file the plan passes only under ``EXEMPTION``:
    ``exemption-show`` on the store ``db``, the ``campaign`` and the
    ``session`` prints ``exemption_ok`` (``repo`` names the repository of the campaign
    charter; when None, the verb's own repository). A plan with no file and no exemption
    asked for is refused as before, and so is a partial exemption request.
    ``timeout_s`` limits the ``exemption-show`` process (None: ``EXEMPTION_TIMEOUT_S``).
    """
    fault = _plan_slug_fault(plan)
    if fault is not None:
        return fault
    name = f"{plan}{PLAN_REVIEW_SUFFIX}"
    if (tree / HANDOFFS_DIR / name).is_file():
        return None
    if db is None and campaign is None and session is None:
        return f"no file {name}, and no small-session exemption was asked for"
    if db is None or not campaign or not session:
        return (
            f"no file {name}; the exemption check needs the store, the campaign and "
            "the session"
        )
    answer = _exemption_show(Path(db), campaign, session, repo, timeout_s)
    return None if answer is None else f"no file {name}, and no exemption: {answer}"


def _screen_path_fault(path: str) -> str | None:
    """Why ``path`` is not a repository-relative POSIX path, or None when it is one."""
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or path.startswith("/")
        or ":" in parts[0]
        or any(part in ("", ".", "..") for part in parts[:-1])
        or parts[-1] in (".", "..")
    ):
        return "path_bad"
    return None


def _session_record(path: str, plan: str, *, review: bool) -> bool:
    """True when ``path`` is a record of the session of ``plan`` that the screen passes.

    The records are the plan folder, the handoff (``{plan}-handoff.md`` or
    ``{plan}-<MEU>-handoff.md``), the reflection and, with ``review``, the execution
    review.
    """
    if path.startswith(f"{PLANS_DIR.as_posix()}/{plan}/"):
        return True
    if path == f"{REFLECTIONS_DIR.as_posix()}/{plan}-reflection.md":
        return True
    handoffs = f"{HANDOFFS_DIR.as_posix()}/"
    if not path.startswith(handoffs):
        return False
    name = path.removeprefix(handoffs)
    if name == f"{plan}-handoff.md":
        return True
    if review and name == f"{plan}{EXECUTION_REVIEW_SUFFIX}":
        return True
    middle = name.removeprefix(f"{plan}-").removesuffix("-handoff.md")
    return (
        name.startswith(f"{plan}-")
        and name.endswith("-handoff.md")
        and MEU_ID_RE.fullmatch(middle) is not None
    )


def _pinned(path: str, pins: Sequence[str]) -> str | None:
    """The pin that ``path`` hits (equal, or under a pinned folder ``…/``), or None."""
    for pin in pins:
        if path == pin or (pin.endswith("/") and path.startswith(pin)):
            return pin
        if path.endswith("/") and pin.startswith(path):
            return pin
    return None


def _screen_reason(
    path: str, pins: Sequence[str], plan: str, *, review: bool
) -> str | None:
    """The ``SCREEN_RULE`` reason that ``path`` fails with, or None when it passes."""
    if _screen_path_fault(path) is not None:
        return "path_bad"
    pin = _pinned(path, pins)
    if pin is not None:
        return f"pinned:{pin}"
    if SCREEN_MIGRATIONS in path.rstrip("/").split("/"):
        return "migration"
    if path in SCREEN_GOVERNANCE_FILES:
        return f"governance:{path}"
    for root in SCREEN_GOVERNED_ROOTS:
        if path.startswith(root):
            return f"governed_root:{root}"
    if path.startswith(SCREEN_PRODUCT_ROOTS) or _session_record(
        path, plan, review=review
    ):
        return None
    return "agent_path" if path.startswith(SCREEN_AGENT_ROOT) else "outside"


def screen_paths(
    paths: Sequence[str], pins: Sequence[str], plan: str, *, review: bool
) -> list[tuple[str, str]]:
    """``SCREEN_RULE``: each failing path with its reason, in input order.

    ``paths`` are repository-relative POSIX paths (a folder ends in ``/``), ``pins`` the
    pinned paths (the ``components`` keys of the run-parameters policy) and ``plan`` the
    plan folder name. A path passes when it is product source or its tests
    (``SCREEN_PRODUCT_ROOTS``) or a record of the session (``_session_record``; the
    execution review only with ``review``, the C4 form). The checks run in this order,
    and the first that hits is the reason: ``path_bad``, ``pinned:<pin>``, ``migration``,
    ``governance:<file>``, ``governed_root:<root>``, then the pass rules, then
    ``agent_path`` for another ``.agent/`` path and ``outside`` for any other path.

    Raises:
        ValueError: ``plan`` is not one plan folder name (``plan_slug_bad``).
    """
    fault = _plan_slug_fault(plan)
    if fault is not None:
        raise ValueError(fault)
    failing: list[tuple[str, str]] = []
    for path in paths:
        reason = _screen_reason(path, pins, plan, review=review)
        if reason is not None:
            failing.append((path, reason))
    return failing


def check_handoffs(handoffs: Path, plan: str, meus: list[str] | None) -> str | None:
    """Return why the handoffs fail, or None when each one holds the markers."""
    if meus is None:
        return "the meus value is not a list of MEU ids"
    names = (
        [f"{plan}-{meu}-handoff.md" for meu in meus] if meus else [f"{plan}-handoff.md"]
    )
    reasons = []
    for name in names:
        text = read_text(handoffs / name)
        if text is None:
            reasons.append(f"no file {name}")
            continue
        absent = missing_markers(text, HANDOFF_MARKERS)
        if absent:
            reasons.append(f"{name} markers missing: " + ", ".join(absent))
    return "; ".join(reasons) or None


def check_reflection(path: Path) -> str | None:
    """Return why the reflection fails, or None when it holds every marker."""
    text = read_text(path)
    if text is None:
        return f"no file {path.name}"
    version = reflection_version(text)
    if version == REFLECTION_V3:
        markers = REFLECTION_MARKERS_V3
    elif version == REFLECTION_V2:
        markers = REFLECTION_MARKERS
    else:
        return f"reflection_version_unknown: {version}"
    absent = missing_markers(text, markers)
    return ("reflection markers missing: " + ", ".join(absent)) if absent else None


def reflection_version(text: str) -> str:
    """The ``template_version`` of a reflection or template, or ``2.0`` when it has no key.

    The value loses its quotes and its spaces. The readers before v3 did not read the key,
    and the old reflections and the test fixtures have no key, so no key means v2.
    """
    raw = frontmatter(text).get("template_version")
    if raw is None:
        return REFLECTION_V2
    return raw.strip().strip("\"'").strip()


def check_metrics(path: Path, plan: str, meus: list[str] | None) -> str | None:
    """Return why the metrics check fails, or None when a row names the plan or an MEU."""
    text = read_text(path)
    if text is None:
        return "no metrics file"
    names = {plan, *(meus or [])}
    for line in text.splitlines():
        cells = table_cells(line)
        if not cells:
            continue
        for cell in cells:
            tokens = {t.strip("*_`") for t in TOKEN_SPLIT_RE.split(cell)}
            if cell.strip("*_` ") in names or tokens & names:
                return None
    return "no metrics row names the plan or its MEUs"


def run_checks(tree: Path, plan_dir: Path, stage: str | None = None) -> dict[str, str]:
    """Return the failing check ids, each with its reason, in check order.

    With no ``stage`` these are the six ``CHECK_IDS`` of ``done``; with a stage they
    are ``STAGE_CHECK_IDS``, read against that stage's pending set, gate and status.
    The task's row format is read first: a ``c5`` task uses ``C_PENDING_SETS``, and a
    task that holds both formats fails ``task_rows`` with ``closeout_format_mixed``.
    """
    plan = plan_dir.name
    task_text = read_text(plan_dir / "task.md")
    meta = frontmatter(task_text) if task_text is not None else {}
    meus = parse_meus(meta.get("meus")) if task_text is not None else None
    handoffs = tree / HANDOFFS_DIR
    row_format, mixed = (
        _format_of_task(task_text) if task_text is not None else (FORMAT_LEGACY, None)
    )
    pending = (
        pending_set_for(row_format, stage) if stage is not None else frozenset[str]()
    )
    gate = STAGE_GATE[stage] if stage is not None else "released:done"
    results: dict[str, str | None] = {
        "task_rows": "no task.md"
        if task_text is None
        else mixed or check_task_rows(task_text, pending),
        "stop_gate": "no task.md" if task_text is None else check_stop_gate(meta, gate),
        "approved_verdict": check_review(
            handoffs / f"{plan}-implementation-critical-review.md"
        ),
        "handoff": "no task.md"
        if task_text is None
        else check_handoffs(handoffs, plan, meus),
        "reflection": check_reflection(
            tree / REFLECTIONS_DIR / f"{plan}-reflection.md"
        ),
        "metrics": check_metrics(tree / METRICS_FILE, plan, meus),
    }
    if stage is None:
        order: tuple[str, ...] = CHECK_IDS
    else:
        order = STAGE_CHECK_IDS
        results["plan_task_status"] = (
            "no task.md"
            if task_text is None
            else check_plan_task_status(
                meta, read_text(plan_dir / PLAN_FILE), STAGE_STATUS[stage]
            )
        )
    return {key: reason for key in order if (reason := results[key]) is not None}


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI; return the exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.plan_review:
        return _plan_review_main(parser, args)
    stage: str | None = args.stage
    if stage is not None and args.json:
        emit(
            {"ok": False, "missing": [], "error": "usage: --stage and --json conflict"}
        )
        return EXIT_USAGE
    try:
        tree, plan_dir = resolve_plan(args.tree, args.plan)
    except (UsageError, OSError) as exc:
        emit({"ok": False, "missing": [], "error": f"usage: {exc}"})
        return EXIT_USAGE
    failures = run_checks(tree, plan_dir, stage)
    if stage is None:
        emit({"ok": not failures, "missing": list(failures), "details": failures})
    else:
        emit(
            {
                "ok": not failures,
                "stage": stage,
                "missing": list(failures),
                "details": failures,
            }
        )
    return EXIT_MISSING if failures else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
