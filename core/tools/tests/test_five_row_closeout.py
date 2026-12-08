"""MEU-961: the five closeout rows C1 to C5 and the new grouping entry format.

Named Statements ``FORMAT_RULE``, ``C_OF``, ``C_SETS``, ``CHECK_HOMES``, ``C_TABLE``,
``PATH_BACK``, ``NEEDS_RULE``, ``EDGE_RULE`` and ``CARRY_LINE`` (AC-961.1 to AC-961.9).
``HOMES`` below names the test of each check and sweep.

The ``f2p`` tests load the readers inside each test and read new symbols with
``getattr(..., None)``, so the file collects at the base and each ``f2p`` test fails
with an AssertionError. The ``p2p`` tests fix today's behaviour that Green keeps.

Contracts (Green follows these):

1. Task rows. A row is a ``|`` table line whose last cell is a status (`` `[ ]` ``,
   ``[x]``, ``[/]``, ``[B]``); its id is the first cell without backticks and ``*``.
   Cells split on a ``|`` that has no ``\\`` before it. A row between two fence lines
   (lines that start with three backticks) is a fenced row. The Task Table section is
   ``## Task Table`` to the next ``## `` heading of ``templates/TASK-TEMPLATE.md``.
2. ``C_TABLE`` (AC-961.1). The unfenced rows of the Task Table section hold C1, C2, C3,
   C4, C5 in this order, and an unfenced ``FW`` row comes before C1.
3. A check is named in a C row when the whole row line holds its F id as a token
   (``F-02``; no letter, digit or ``-`` before it and no digit after it). Each id is
   written out; a range such as ``F-02..F-07`` does not count. F-01 stays neutral: no
   C row holds ``F-01``. Each sweep id (``S-1``) is in the row line of its ``runs_in``
   C row, and the C1 row holds ``S-4``, ``S-5`` and ``S-7`` (``C1-line``).
4. Sweeps (AC-961.2). The block of a sweep in ``execution-session.md`` §4b is its
   numbered bold item (``N. **Title**``) whose title holds the check name of ``HOMES``
   (no case), with the indented lines under it. The block names each home C row as a
   word (``C1-line`` is ``C1``).
5. ``NEEDS_RULE``. Both readers give each session ``needs`` (a sequence of the items).
   Old ``vm: true`` reads as an item ``vm`` and old ``e2e: true`` as ``display``. A
   session with ``needs`` and a ``vm`` or ``e2e`` key is refused with a reason that
   holds ``spec_mixed:<session>``. An unknown item is refused with a reason that holds
   ``needs`` and the session id. A new-format session (one with ``needs``) may leave out
   ``tier``; an old-format session without ``tier`` is still refused. In the orch
   fixture JSON a new-format session has no ``vm`` key.
6. ``EDGE_RULE``. An ``after`` item is an id or a map with ``session``, ``kind``,
   ``source``, ``artifact`` and ``reason`` (a double-quoted value in a grouping block,
   at the indent of the item plus two). The session id of an item reads from a string,
   a ``session`` attribute or a ``session`` key. ``same-function`` with ``reason: ""``
   is refused with a reason that holds the session id. An unknown kind gives a reason
   with ``edge_unknown:<from>:<to>`` in both readers. An unknown session gives
   ``edge_unknown:<from>:<to>`` and a cycle ``edge_cycle:`` (with each member id) in
   the orch readers, which see every session; ``tools/lanes.py`` reads one block, whose
   ``after`` lists name sessions of other grouping files, so it checks the kind only.
7. ``VM_CAP`` and ``E2E_CAP`` count the running sessions with a ``vm`` and a
   ``display`` item (``eligible`` resources ``vm`` and ``e2e``, ``vm_busy`` and
   ``e2e_busy``).
8. ``CARRY_LINE`` (AC-961.5). ``session-grouping.md`` has a paragraph with a
   ``Framework carry-over:`` line that names ``addition``, ``change``, ``removal`` and
   ``none``. In a grouping file each ``### Session <id> — <plan>`` section holds one line
   that starts with ``Framework carry-over:`` and whose first word is one of the four.
9. AC-961.6. In ``execution-session.md`` the ``#### Wait records`` subsection names C1
   to C5 as words; §4 keeps its ``#### Scratch clone`` subsection that names every
   session, and no list item of §4 runs ``executor_worktree.py create``.
10. AC-961.7. ``run_parameters.grouping_line_sigma`` reads a manual line the same way
    when the session's ownership entry has ``needs`` (and ``tools/lanes.py`` parses it).
11. ``PATH_BACK`` (AC-961.9). The bold line ``**Old closeout rows (the path back).**``
    is outside a fence, after the last C row; the next non-blank line opens the one
    fenced block of the template that holds legacy rows, and that block holds all 21
    legacy ids. The legacy task is the unfenced non-C ids plus the block ids.
12. 961-a. One paragraph of ``TASK-TEMPLATE.md`` outside the fences and the tables names
    the format ``c5`` (lower case, as a word) and ``legacy`` (no case).
13. 961-b. The ``## Handoff Set`` section of ``PLAN-TEMPLATE.md`` names C1 and C5.
14. 961-f. The ``### 4. Generate Plan`` section of ``create-plan.md`` names ``c5``,
    ``legacy`` and ``path back`` (no case for the last two); the ``### 0. Resolve run
    parameters`` and ``#### 5d. Commit the approved plan (PC)`` headings stay.
15. ``C_TABLE`` commands. The C4 and C5 rows together hold ``candidate``, ``full gate``,
    ``manifest``, ``commit_batch.py``, ``finalize`` and ``final audit`` (no case).
    The C3 row holds ``FACTS_FILL --cutoff C3`` before ``RESIDUE_FILL`` and holds
    ``CADENCE`` and ``--require-residue``; the C5 row holds ``RESIDUE_FINAL`` before
    ``FACTS_FILL --cutoff C5`` (MEU-1041, the reflection loop v3 steps of the C rows).
16.``session-grouping.md`` names ``needs`` (as `` `needs` `` or ``needs:``) and the
    items ``os:windows``, ``os:linux``, ``os:macos`` and ``display``; it names the kinds
    ``needs-output`` and ``same-function`` and the keys ``source`` and ``artifact``.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
TASK_TEMPLATE = "templates/TASK-TEMPLATE.md"
PLAN_TEMPLATE = "templates/PLAN-TEMPLATE.md"
EXECUTION_SESSION = ".agent/workflows/execution-session.md"
SESSION_GROUPING = ".agent/workflows/session-grouping.md"
CREATE_PLAN = ".agent/workflows/create-plan.md"

PREFLIGHT_MOD = "tools.completion_preflight"
VALIDATOR_MOD = "tools.validate_closeout_artifacts"
LANES_MOD = "tools.lanes"
ORCH_MOD = "tools.orch"
RUN_PARAMETERS_MOD = "tools.run_parameters"

C_IDS = ("C1", "C2", "C3", "C4", "C5")
C1_LINE_SWEEPS = ("S-4", "S-5", "S-7")
#: ``FORMAT_RULE``: the 21 closeout rows of the legacy table of ``TASK-TEMPLATE.md``.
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
LEGACY_OPEN = ("H2-4", "H2-5", "COMMIT", "H2-6")
C_OPEN = ("C3", "C4", "C5")
NEEDS_ITEMS = ("os:windows", "os:linux", "os:macos", "display", "vm")
EDGE_KINDS = ("needs-output", "same-function", "human", "external")
CARRY_KINDS = ("addition", "change", "removal", "none")
PATH_BACK_LINE = "**Old closeout rows (the path back).**"
MIXED_TOKEN = "closeout_format_mixed"
FIXTURE_PLAN = "c-table-fixture"
VALIDATION_CELL = "`python -m pytest tests/test_fixture.py`"
TABLE_HEADER = (
    "| # | Task | Owner | Deliverable | Validation | Status |\n"
    "|---|---|---|---|---|---|\n"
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
MANUAL_LINE = (
    "Run parameters: decisions=hdp · commit_plan=false · exec_after_plan=false · "
    "commit_exec=false · push=never · authorization=manual"
)
MANUAL_SIGMA = {
    "decisions": "hdp",
    "commit_plan": False,
    "exec_after_plan": False,
    "commit_exec": False,
    "push": "never",
}

STATUS_CELL_RE = re.compile(r"^`?\[[ xX/B]\]`?$")
CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
SWEEP_ITEM_RE = re.compile(r"^\d+\.\s+\*\*(.+?)\*\*")
SESSION_HEADER_RE = re.compile(r"^### Session (\S+) — ")
LIST_ITEM_RE = re.compile(r"^\s*(?:\d+\.|[-*])\s")
C_WORD_RE = re.compile(r"\bC[1-5]\b")


class Home(NamedTuple):
    """One check or sweep of ``CHECK_HOMES`` and where it runs."""

    check_id: str
    check: str
    runs_in: str
    homes: tuple[str, ...]
    test: str


class TaskRow(NamedTuple):
    """One task-table row of a document: its id, its line index and its fence state."""

    rid: str
    line_no: int
    line: str
    fenced: bool


#: ``CHECK_HOMES``: each legacy check (F) and each §4b sweep (S), the C row that runs
#: it, the C rows that its home names, and the test of this module that proves it.
HOMES: dict[str, Home] = {
    home.check_id: home
    for home in (
        Home("F-01", "PC plan commit", "PC", ("PC",), "test_f2p_961_check_F01"),
        Home("F-02", "H1-1 task state", "C1", ("C1",), "test_f2p_961_check_F02"),
        Home("F-03", "H1-3 MEU status", "C1", ("C1",), "test_f2p_961_check_F03"),
        Home("F-04", "H1-4 OpenAPI drift", "C1", ("C1",), "test_f2p_961_check_F04"),
        Home("F-05", "H1-5 handoff sources", "C1", ("C1",), "test_f2p_961_check_F05"),
        Home("F-06", "H1-6 handoff", "C1", ("C1",), "test_f2p_961_check_F06"),
        Home("F-07", "H1-6a AC table", "C1", ("C1",), "test_f2p_961_check_F07"),
        Home("F-08", "H1-7 review loop", "C2", ("C2",), "test_f2p_961_check_F08"),
        Home("F-09", "H2-1 reflection sources", "C3", ("C3",), "test_f2p_961_check_F09"),
        Home("F-10", "H2-2 reflection", "C3", ("C3",), "test_f2p_961_check_F10"),
        Home("F-11", "H2-3 metrics row", "C3", ("C3",), "test_f2p_961_check_F11"),
        Home("F-12", "H2-3a grouping tracker", "C3", ("C3",), "test_f2p_961_check_F12"),
        Home("F-13", "H2-3b known issues", "C3", ("C3",), "test_f2p_961_check_F13"),
        Home("F-14", "H2-4 structural stage", "C3", ("C3",), "test_f2p_961_check_F14"),
        Home("F-15", "H1-2 full gate", "C4", ("C4",), "test_f2p_961_check_F15"),
        Home("F-16", "H1-6b fresh evidence", "C4", ("C4",), "test_f2p_961_check_F16"),
        Home("F-17", "H2-5 manifest", "C4", ("C4",), "test_f2p_961_check_F17"),
        Home("F-18", "H2-3c landing", "C5", ("C5",), "test_f2p_961_check_F18"),
        Home("F-19", "COMMIT", "C5", ("C5",), "test_f2p_961_check_F19"),
        Home("F-20", "H2-6 finalize", "C5", ("C5",), "test_f2p_961_check_F20"),
        Home("F-21", "final audit and seal", "C5", ("C5",), "test_f2p_961_check_F21"),
        Home("F-22", "H1-7a review state", "C2", ("C2",), "test_f2p_961_check_F22"),
        Home("F-23", "H1-7b approval", "C2", ("C2",), "test_f2p_961_check_F23"),
        Home("S-1", "Claim-to-State", "C1", ("C1", "C2"), "test_f2p_961_sweep_S1"),
        Home("S-2", "Evidence Freshness", "C4", ("C4",), "test_f2p_961_sweep_S2"),
        Home("S-3", "Pre-Completion", "C1", ("C1",), "test_f2p_961_sweep_S3"),
        Home("S-4", "Fix-General", "C2", ("C2", "C1-line"), "test_f2p_961_sweep_S4"),
        Home("S-5", "Error Mapping", "C2", ("C2", "C1-line"), "test_f2p_961_sweep_S5"),
        Home("S-7", "Cross-Reference", "C2", ("C2", "C1-line"), "test_f2p_961_sweep_S7"),
        Home(
            "S-8", "Artifact Completeness", "C1", ("C1", "C5"), "test_f2p_961_sweep_S8"
        ),
    )
}


# --------------------------------------------------------------------------- helpers


def module(name: str) -> ModuleType:
    """Import one tool module by its package name."""
    return importlib.import_module(name)


def write(path: Path, text: str) -> Path:
    """Write ``text`` to ``path`` with LF line ends; create the parents; return the path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def read_doc(rel: str) -> str:
    """Return the framework file ``rel`` (relative to ``core/``) with LF line ends."""
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def copy_doc(tmp_path: Path, text: str, name: str) -> str:
    """Write a changed copy of a document to ``tmp_path`` and read it back."""
    return write(tmp_path / "copy" / name, text).read_text(encoding="utf-8")


def section(text: str, heading: str, stop: str) -> str:
    """Return the lines from the ``heading`` line to the next line that starts with ``stop``.

    ``stop`` is a tuple-like string of prefixes separated by ``|``. An absent heading gives
    an empty string.
    """
    lines = text.split("\n")
    starts = [n for n, line in enumerate(lines) if line.strip() == heading]
    if not starts:
        return ""
    prefixes = tuple(stop.split("|"))
    out = [lines[starts[0]]]
    for line in lines[starts[0] + 1 :]:
        if line.startswith(prefixes):
            break
        out.append(line)
    return "\n".join(out)


def table_cells(line: str) -> list[str] | None:
    """Return the cells of a table line (unescaped ``|`` split), or None for another line."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    parts = CELL_SPLIT_RE.split(stripped)
    return [part.strip() for part in parts[1:-1]]


def task_rows(text: str) -> list[TaskRow]:
    """Return the task-table rows of ``text`` in order, fenced rows marked."""
    rows: list[TaskRow] = []
    fenced = False
    for index, line in enumerate(text.split("\n")):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        cells = table_cells(line)
        if not cells or len(cells) < 2 or not STATUS_CELL_RE.match(cells[-1]):
            continue
        rid = cells[0].replace("`", "").replace("*", "").strip()
        if rid and not rid.startswith("-"):
            rows.append(TaskRow(rid, index, line, fenced))
    return rows


def task_table(text: str) -> str:
    """Return the ``## Task Table`` section of a task template."""
    return section(text, "## Task Table", "## ")


def main_rows(text: str) -> list[TaskRow]:
    """Return the unfenced rows of the Task Table section."""
    return [row for row in task_rows(task_table(text)) if not row.fenced]


def c_row(text: str, cid: str) -> str:
    """Return the unfenced Task Table line of row ``cid``, or an empty string."""
    return next((row.line for row in main_rows(text) if row.rid == cid), "")


def token_re(token: str) -> re.Pattern[str]:
    """Return a pattern for ``token`` as an id: no word char or ``-`` before, no digit after."""
    return re.compile(rf"(?<![\w-]){re.escape(token)}(?!\d)")


def c_table_problems(text: str) -> list[str]:
    """Return the ``C_TABLE`` shape problems of a task template (contract 2)."""
    ids = [row.rid for row in main_rows(text)]
    missing = [cid for cid in C_IDS if cid not in ids]
    if missing:
        return [f"c_table_missing:{','.join(missing)}"]
    problems: list[str] = []
    positions = [ids.index(cid) for cid in C_IDS]
    if positions != sorted(positions):
        problems.append("c_table_order")
    if "FW" not in ids or ids.index("FW") > positions[0]:
        problems.append("c_table_before_fw")
    return problems


def check_problems(text: str, home: Home) -> list[str]:
    """Return the problems of one check of ``HOMES`` in a template (contract 3)."""
    problems = c_table_problems(text)
    if problems:
        return problems
    pattern = token_re(home.check_id)
    if home.runs_in == "PC":
        return [
            f"{home.check_id}:claimed_by:{cid}"
            for cid in C_IDS
            if pattern.search(c_row(text, cid))
        ]
    if pattern.search(c_row(text, home.runs_in)):
        return []
    return [f"{home.check_id}:missing_in:{home.runs_in}"]


def drop_check(text: str, home: Home) -> str:
    """Return ``text`` with the check removed; for F-01, with the C1 row line claiming it."""
    if home.runs_in == "PC":
        line = c_row(text, "C1")
        return text.replace(line, f"{line} F-01", 1) if line else text
    return token_re(home.check_id).sub("", text)


def assert_check(tmp_path: Path, check_id: str) -> None:
    """AC-961.1 for one check: the template names it, and a copy without it fails."""
    home = HOMES[check_id]
    text = read_doc(TASK_TEMPLATE)
    assert check_problems(text, home) == [], (
        f"{check_id} ({home.check}) is not in the {home.runs_in} row of C_TABLE: "
        f"{check_problems(text, home)}"
    )
    changed = copy_doc(tmp_path, drop_check(text, home), "TASK-TEMPLATE.md")
    problems = check_problems(changed, home)
    assert any(check_id in problem for problem in problems), problems


def sweep_block(text: str, title: str) -> list[str]:
    """Return the §4b item lines of the sweep whose bold title holds ``title`` (contract 4)."""
    lines = section(text, "### 4b. Pre-Handoff Self-Review Protocol", "### ").split(
        "\n"
    )
    block: list[str] = []
    for line in lines:
        match = SWEEP_ITEM_RE.match(line)
        if match:
            if block:
                break
            if title.lower() in match.group(1).lower():
                block.append(line)
            continue
        if block:
            if line.strip() and not line[0].isspace():
                break
            block.append(line)
    return block


def sweep_problems(text: str, home: Home) -> list[str]:
    """Return the homes of one sweep that its §4b block does not name."""
    block = "\n".join(sweep_block(text, home.check))
    if not block:
        return [f"{home.check_id}:no_block"]
    cids = dict.fromkeys(item.removesuffix("-line") for item in home.homes)
    return [
        f"{home.check_id}:missing_home:{cid}"
        for cid in cids
        if not re.search(rf"\b{cid}\b", block)
    ]


def drop_home_lines(text: str, home: Home) -> str:
    """Return ``text`` without the lines of the sweep's block that name a C row."""
    block = set(sweep_block(text, home.check))
    return "\n".join(
        line
        for line in text.split("\n")
        if not (line in block and C_WORD_RE.search(line))
    )


def assert_sweep(tmp_path: Path, check_id: str) -> None:
    """AC-961.2 for one sweep: §4b names its homes, and a copy without them fails."""
    home = HOMES[check_id]
    text = read_doc(EXECUTION_SESSION)
    assert sweep_problems(text, home) == [], (
        f"execution-session.md §4b does not name the homes {home.homes} of "
        f"{check_id} ({home.check}): {sweep_problems(text, home)}"
    )
    changed = copy_doc(tmp_path, drop_home_lines(text, home), "execution-session.md")
    problems = sweep_problems(changed, home)
    assert any(check_id in problem for problem in problems), problems


# ------------------------------------------------------------------ lanes blocks


def needs_lines(items: Iterable[str]) -> list[str]:
    """Return a ``needs:`` key with its block list."""
    return ["    needs:", *(f"      - {item}" for item in items)]


def edge_lines(
    session: str,
    kind: str = "needs-output",
    reason: str = "the output of the earlier session",
) -> list[str]:
    """Return one ``after`` map item of ``EDGE_RULE``."""
    return [
        f"      - session: {session}",
        f"        kind: {kind}",
        '        source: "tools/earlier.py"',
        '        artifact: "earlier.json"',
        f'        reason: "{reason}"',
    ]


def entry(
    sid: str,
    *,
    tier: int | None = 1,
    after: Sequence[str] = (),
    extra: Sequence[str] = (),
) -> list[str]:
    """Return one session entry; ``after`` lines are item lines (``id_item`` or ``edge_lines``)."""
    lines = [f"  {sid}:"]
    if tier is not None:
        lines.append(f"    tier: {tier}")
    lines += ["    owns:", f"      - tools/{sid.lower()}.py"]
    lines += ["    after:", *after] if after else ["    after: []"]
    return lines + list(extra)


def id_item(session: str) -> str:
    """Return one plain ``after`` id item."""
    return f"      - {session}"


def block(*entries: Sequence[str]) -> list[str]:
    """Return a Session Ownership block of the entries."""
    lines = ["sessions:"]
    for item in entries:
        lines += list(item)
    return lines


def parse_outcome(lines: Sequence[str]) -> list[Any] | str:
    """Return ``lanes.parse_session_spec(lines)``, or the refusal reason."""
    lanes = module(LANES_MOD)
    try:
        return list(lanes.parse_session_spec(list(lines)))
    except lanes.Refusal as exc:
        return str(exc.reason)


def specs_by_id(outcome: list[Any] | str) -> dict[str, Any]:
    """Return the parsed specs by session id; a refusal fails the test with its reason."""
    assert not isinstance(outcome, str), f"refused: {outcome}"
    return {str(spec.session): spec for spec in outcome}


def needs_of(spec: Any) -> tuple[str, ...] | None:
    """Return the ``needs`` of a parsed session, or None when the reader has none."""
    needs = getattr(spec, "needs", None)
    return None if needs is None else tuple(str(item) for item in needs)


def after_ids(spec: Any) -> tuple[str, ...]:
    """Return the session ids of a parsed session's ``after`` items (contract 6)."""
    out: list[str] = []
    for item in spec.after:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            out.append(str(item.get("session")))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        else:
            out.append(str(getattr(item, "session", item)))
    return tuple(out)


def grouping_text(lines: Sequence[str]) -> str:
    """Return a small grouping file whose Session Ownership block is ``lines``."""
    body = "\n".join(lines)
    return f"# Fixture grouping\n\n## Session Ownership\n\n```yaml\n{body}\n```\n"


#: An old-format grouping file: four sessions with ``tier``, ``vm``, ``e2e`` and
#: ``hold``, and one section per session with its run-parameters and carry-over lines.
OLD_GROUPING = "\n".join(
    [
        "# Fixture grouping",
        "",
        "## Session Ownership",
        "",
        "```yaml",
        *block(
            entry("FX1", extra=["    vm: false", "    e2e: false"]),
            entry(
                "FX2",
                tier=2,
                after=[id_item("FX1")],
                extra=[
                    "    vm: false",
                    "    e2e: true",
                    "    hold:",
                    "      kind: external",
                    '      reason: "waits for an outside release"',
                ],
            ),
            entry(
                "FX3",
                tier=3,
                after=[id_item("FX2"), id_item("QX1")],
                extra=[
                    "    vm: true",
                    "    e2e: false",
                    "    hold:",
                    "      kind: human",
                    '      reason: "waits for a ruling"',
                ],
            ),
            entry("FX4", tier=4, after=[id_item("FX3")]),
        ),
        "```",
        "",
        "### Session FX1 — fixture-plan-one",
        "",
        MANUAL_LINE,
        "Framework carry-over: none.",
        "",
        "### Session FX2 — fixture-plan-two",
        "",
        MANUAL_LINE,
        "Framework carry-over: change to the shared closeout tools.",
        "",
        "### Session FX3 — fixture-plan-three",
        "",
        MANUAL_LINE,
        "Framework carry-over: addition of one workflow section.",
        "",
        "### Session FX4 — fixture-plan-four",
        "",
        MANUAL_LINE,
        "Framework carry-over: removal of one old row.",
        "",
        "## Session Progress",
        "",
    ]
)


def grouping_file(tmp_path: Path, text: str = OLD_GROUPING) -> Path:
    """Write a grouping file (the old-format fixture by default) to ``tmp_path``."""
    return write(tmp_path / "grouping" / "fixture-session-grouping.md", text)


def grouping_specs(path: Path) -> list[Any] | str:
    """Return the lanes parse of the Session Ownership block of a grouping file."""
    lanes = module(LANES_MOD)
    text = path.read_text(encoding="utf-8")
    try:
        lines = lanes._ownership_block(  # pyright: ignore[reportPrivateUsage]
            text, path, lanes.SESSION_OWNERSHIP_HEADING
        )
    except lanes.Refusal as exc:
        return str(exc.reason)
    return parse_outcome(lines)


# ------------------------------------------------------------------- orch fixtures


def spec_entry(lane: str, sid: str, **fields: Any) -> dict[str, Any]:
    """Return one ``orch-spec/1`` session: lane, size, owns, after, plus ``fields``."""
    value: dict[str, Any] = {
        "lane": lane,
        "size": "small",
        "owns": [f"tools/{sid.lower()}.py"],
        "after": [],
    }
    value.update(fields)
    return value


def old_entry(lane: str, sid: str, **fields: Any) -> dict[str, Any]:
    """Return one old-format session (``tier`` 1, ``vm`` false unless ``fields`` set them)."""
    return spec_entry(lane, sid, **{"tier": 1, "vm": False, **fields})


def edge_map(
    session: str, kind: str = "needs-output", reason: str = "the earlier output"
) -> dict[str, str]:
    """Return one ``after`` map of ``EDGE_RULE`` for the orch fixture."""
    return {
        "session": session,
        "kind": kind,
        "source": "tools/earlier.py",
        "artifact": "earlier.json",
        "reason": reason,
    }


def spec_outcome(
    tmp_path: Path,
    sessions: dict[str, dict[str, Any]],
    lanes: Sequence[str] | None = None,
) -> Any:
    """Return ``(lanes, sessions)`` of ``orch.load_spec`` on a fixture, or the refusal reason.

    ``lanes`` defaults to the lanes the sessions name.
    """
    orch = module(ORCH_MOD)
    if lanes is None:
        lanes = sorted({str(value["lane"]) for value in sessions.values()})
    data = {"schema": "orch-spec/1", "lanes": list(lanes), "sessions": sessions}
    path = write(tmp_path / "spec" / "spec.json", json.dumps(data))
    try:
        return orch.load_spec(path)
    except orch.lanes.Refusal as exc:
        return str(exc.reason)


def spec_sessions(outcome: Any) -> dict[str, Any]:
    """Return the sessions of a ``spec_outcome``; a refusal fails with its reason."""
    assert not isinstance(outcome, str), f"refused: {outcome}"
    return dict(outcome[1])


def groupings_outcome(paths: Sequence[Path], *, check_graph: bool = True) -> Any:
    """Return the sessions of ``orch._read_groupings``, or the refusal reason."""
    orch = module(ORCH_MOD)
    try:
        _lanes, sessions, _files = orch._read_groupings(  # pyright: ignore[reportPrivateUsage]
            list(paths), check_graph=check_graph
        )
    except orch.lanes.Refusal as exc:
        return str(exc.reason)
    return dict(sessions)


def eligible_view(
    tmp_path: Path, sessions: dict[str, Any], statuses: dict[str, str]
) -> dict[str, Any]:
    """Return ``orch.eligible`` for the sessions, one lane tree each."""
    orch = module(ORCH_MOD)
    lane_list = sorted({str(session.lane) for session in sessions.values()})
    result: dict[str, Any] = orch.eligible(
        lane_list, sessions, statuses, [], repo=tmp_path, trees="lanes"
    )
    return result


# ------------------------------------------------------------- task-file fixtures


def task_text(ids: Iterable[str], open_ids: Iterable[str]) -> str:
    """Return a task.md with one table; ``open_ids`` are ``[ ]``, the others ``[x]``."""
    opened = set(open_ids)
    rows = "".join(
        f"| {rid} | Row {rid} | coder | out | {VALIDATION_CELL} | "
        f"{'[ ]' if rid in opened else '[x]'} |\n"
        for rid in ids
    )
    return (
        "---\n"
        f'project: "{FIXTURE_PLAN}"\n'
        'status: "in_progress"\n'
        'stop_gate: "armed"\n'
        "meus: []\n"
        "---\n\n"
        "# Task\n\n" + TABLE_HEADER + rows
    )


def make_plan(tree: Path, ids: Iterable[str], open_ids: Iterable[str]) -> Path:
    """Write a fixture plan folder with ``task.md`` and ``implementation-plan.md``."""
    plan_dir = tree / "docs" / "execution" / "plans" / FIXTURE_PLAN
    write(plan_dir / "task.md", task_text(ids, open_ids))
    write(
        plan_dir / "implementation-plan.md",
        f'---\nproject: "{FIXTURE_PLAN}"\nstatus: "in_progress"\n---\n\n# Plan\n',
    )
    return plan_dir


def structural_checks(tree: Path, plan_dir: Path) -> dict[str, Any]:
    """Return the validator's ``--stage structural`` JSON for a fixture plan."""
    files = {
        name: write(tree / "stub" / name, text) for name, text in STUB_TEXT.items()
    }
    argv = [
        "--plan",
        str(plan_dir / "implementation-plan.md"),
        "--task",
        str(plan_dir / "task.md"),
        "--stage",
        "structural",
    ]
    for flag, name in (
        ("--handoff", "handoff.md"),
        ("--handoff-template", "handoff-template.md"),
        ("--review", "review.md"),
        ("--review-state-receipt", "review-state.json"),
        ("--reflection", "reflection.md"),
        ("--reflection-template", "reflection-template.md"),
        ("--reflection-schema", "reflection-schema.yaml"),
        ("--metrics", "metrics.md"),
        ("--known-issues", "known-issues.md"),
        ("--known-issues-yaml", "known-issues.yaml"),
        ("--current-focus", "current-focus.md"),
    ):
        argv += [flag, str(files[name])]
    buffer = io.StringIO()
    validator = module(VALIDATOR_MOD)
    with (
        mock.patch.object(sys, "argv", ["validate_closeout_artifacts.py", *argv]),
        contextlib.redirect_stdout(buffer),
    ):
        validator.main()
    parsed: Any = json.loads(buffer.getvalue())
    return dict(parsed)


def format_outcome(ids: Iterable[str]) -> str:
    """Return ``closeout_format(ids)``, ``refused: <text>`` when it raises, or ``absent``.

    The rule and its error are read with ``getattr``, so a reader without them gives
    ``absent`` and the test fails on its assertion.
    """
    preflight = module(PREFLIGHT_MOD)
    closeout_format = getattr(preflight, "closeout_format", None)
    error = getattr(preflight, "CloseoutFormatError", None)
    if closeout_format is None or error is None:
        return "absent"
    try:
        return str(closeout_format(frozenset(ids)))
    except error as exc:
        return f"refused: {exc}"


def template_row_ids(text: str) -> frozenset[str]:
    """Return ``completion_preflight.task_row_ids(text)``, or an empty set when absent."""
    reader = getattr(module(PREFLIGHT_MOD), "task_row_ids", None)
    return frozenset() if reader is None else frozenset(reader(text))


def fenced_blocks(text: str) -> list[tuple[int, int]]:
    """Return the ``(open, close)`` line indexes of each fenced block of ``text``."""
    blocks: list[tuple[int, int]] = []
    start: int | None = None
    for index, line in enumerate(text.split("\n")):
        if not line.lstrip().startswith("```"):
            continue
        if start is None:
            start = index
        else:
            blocks.append((start, index))
            start = None
    return blocks


def legacy_blocks(text: str) -> list[tuple[int, int]]:
    """Return the fenced blocks of ``text`` that hold legacy closeout rows."""
    rows = task_rows(text)
    return [
        (start, end)
        for start, end in fenced_blocks(text)
        if any(start < row.line_no < end and row.rid in LEGACY_IDS for row in rows)
    ]


def path_back_ids(text: str) -> list[str] | None:
    """Return the row ids of the ``PATH_BACK`` block (contract 11), or None when absent."""
    lines = text.split("\n")
    fences = fenced_blocks(text)
    marks = [
        n
        for n, line in enumerate(lines)
        if line.strip() == PATH_BACK_LINE
        and not any(start < n < end for start, end in fences)
    ]
    c_lines = [
        row.line_no for row in task_rows(text) if row.rid in C_IDS and not row.fenced
    ]
    if len(marks) != 1 or not c_lines or marks[0] < max(c_lines):
        return None
    after = [n for n in range(marks[0] + 1, len(lines)) if lines[n].strip()]
    opening = [block for block in fences if after and block[0] == after[0]]
    if not opening or legacy_blocks(text) != opening:
        return None
    start, end = opening[0]
    return [row.rid for row in task_rows(text) if start < row.line_no < end]


def legacy_task_ids(text: str) -> list[str]:
    """Return the legacy task of the template: unfenced non-C ids plus the block ids."""
    unfenced = [row.rid for row in task_rows(task_table(text)) if not row.fenced]
    block_ids = path_back_ids(text) or []
    return list(
        dict.fromkeys(rid for rid in (*unfenced, *block_ids) if rid not in C_IDS)
    )


def paragraphs(text: str) -> list[str]:
    """Return the paragraphs of ``text`` outside fences and tables."""
    fences = fenced_blocks(text)
    out: list[str] = []
    current: list[str] = []
    for index, line in enumerate(text.split("\n")):
        inside = any(start <= index <= end for start, end in fences)
        if inside or not line.strip() or line.strip().startswith("|"):
            if current:
                out.append("\n".join(current))
            current = []
            continue
        current.append(line)
    if current:
        out.append("\n".join(current))
    return out


def carry_line_problems(text: str) -> list[str]:
    """Return the ``CARRY_LINE`` problems of a grouping file (contract 8)."""
    problems: list[str] = []
    sid: str | None = None
    lines: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    for line in text.split("\n"):
        match = SESSION_HEADER_RE.match(line)
        if match or (sid is not None and re.match(r"^#{1,3} ", line)):
            if sid is not None:
                sections.append((sid, lines))
            sid, lines = (match.group(1), []) if match else (None, [])
            continue
        if sid is not None:
            lines.append(line)
    if sid is not None:
        sections.append((sid, lines))
    for name, body in sections:
        carry = [line for line in body if line.startswith("Framework carry-over:")]
        if len(carry) != 1:
            problems.append(f"{name}:carry_count:{len(carry)}")
            continue
        words = carry[0].removeprefix("Framework carry-over:").split()
        first = words[0].strip(".,;:").lower() if words else ""
        if first not in CARRY_KINDS:
            problems.append(f"{name}:carry_kind:{first}")
    return problems if sections else ["no_sessions"]


def workflow_carry_problems(text: str) -> list[str]:
    """Return the ``CARRY_LINE`` problems of ``session-grouping.md`` (contract 8)."""
    found = [para for para in paragraphs(text) if "Framework carry-over:" in para]
    if not found:
        return ["carry_line_missing"]
    return [
        f"carry_kind_missing:{kind}"
        for kind in CARRY_KINDS
        if not re.search(rf"\b{kind}\b", found[0])
    ]


def lane_worktree_steps(text: str) -> list[str]:
    """Return the list items of §4 that run ``executor_worktree.py create`` (contract 9)."""
    body = section(text, "### 4. Execute the Approved Plan", "### ")
    return [
        line
        for line in body.split("\n")
        if LIST_ITEM_RE.match(line) and "executor_worktree.py create" in line
    ]


# ===================================================== f2p: AC-961.1 (the 23 checks)


def test_f2p_961_check_F01(tmp_path: Path) -> None:
    """AC-961.1, F-01: the C table exists and no C row claims F-01 (PC stays neutral)."""
    assert_check(tmp_path, "F-01")


def test_f2p_961_check_F02(tmp_path: Path) -> None:
    """AC-961.1, F-02 (H1-1): the C1 row names F-02."""
    assert_check(tmp_path, "F-02")


def test_f2p_961_check_F03(tmp_path: Path) -> None:
    """AC-961.1, F-03 (H1-3): the C1 row names F-03."""
    assert_check(tmp_path, "F-03")


def test_f2p_961_check_F04(tmp_path: Path) -> None:
    """AC-961.1, F-04 (H1-4): the C1 row names F-04."""
    assert_check(tmp_path, "F-04")


def test_f2p_961_check_F05(tmp_path: Path) -> None:
    """AC-961.1, F-05 (H1-5): the C1 row names F-05."""
    assert_check(tmp_path, "F-05")


def test_f2p_961_check_F06(tmp_path: Path) -> None:
    """AC-961.1, F-06 (H1-6): the C1 row names F-06."""
    assert_check(tmp_path, "F-06")


def test_f2p_961_check_F07(tmp_path: Path) -> None:
    """AC-961.1, F-07 (H1-6a): the C1 row names F-07."""
    assert_check(tmp_path, "F-07")


def test_f2p_961_check_F08(tmp_path: Path) -> None:
    """AC-961.1, F-08 (H1-7): the C2 row names F-08."""
    assert_check(tmp_path, "F-08")


def test_f2p_961_check_F09(tmp_path: Path) -> None:
    """AC-961.1, F-09 (H2-1): the C3 row names F-09."""
    assert_check(tmp_path, "F-09")


def test_f2p_961_check_F10(tmp_path: Path) -> None:
    """AC-961.1, F-10 (H2-2): the C3 row names F-10."""
    assert_check(tmp_path, "F-10")


def test_f2p_961_check_F11(tmp_path: Path) -> None:
    """AC-961.1, F-11 (H2-3): the C3 row names F-11."""
    assert_check(tmp_path, "F-11")


def test_f2p_961_check_F12(tmp_path: Path) -> None:
    """AC-961.1, F-12 (H2-3a): the C3 row names F-12."""
    assert_check(tmp_path, "F-12")


def test_f2p_961_check_F13(tmp_path: Path) -> None:
    """AC-961.1, F-13 (H2-3b): the C3 row names F-13."""
    assert_check(tmp_path, "F-13")


def test_f2p_961_check_F14(tmp_path: Path) -> None:
    """AC-961.1, F-14 (H2-4): the C3 row names F-14."""
    assert_check(tmp_path, "F-14")


def test_f2p_961_check_F15(tmp_path: Path) -> None:
    """AC-961.1, F-15 (H1-2): the C4 row names F-15."""
    assert_check(tmp_path, "F-15")


def test_f2p_961_check_F16(tmp_path: Path) -> None:
    """AC-961.1, F-16 (H1-6b): the C4 row names F-16."""
    assert_check(tmp_path, "F-16")


def test_f2p_961_check_F17(tmp_path: Path) -> None:
    """AC-961.1, F-17 (H2-5): the C4 row names F-17."""
    assert_check(tmp_path, "F-17")


def test_f2p_961_check_F18(tmp_path: Path) -> None:
    """AC-961.1, F-18 (H2-3c): the C5 row names F-18."""
    assert_check(tmp_path, "F-18")


def test_f2p_961_check_F19(tmp_path: Path) -> None:
    """AC-961.1, F-19 (COMMIT): the C5 row names F-19."""
    assert_check(tmp_path, "F-19")


def test_f2p_961_check_F20(tmp_path: Path) -> None:
    """AC-961.1, F-20 (H2-6): the C5 row names F-20."""
    assert_check(tmp_path, "F-20")


def test_f2p_961_check_F21(tmp_path: Path) -> None:
    """AC-961.1, F-21 (the final audit and seal): the C5 row names F-21."""
    assert_check(tmp_path, "F-21")


def test_f2p_961_check_F22(tmp_path: Path) -> None:
    """AC-961.1, F-22 (H1-7a, the review state): the C2 row names F-22."""
    assert_check(tmp_path, "F-22")


def test_f2p_961_check_F23(tmp_path: Path) -> None:
    """AC-961.1, F-23 (H1-7b, the approved state): the C2 row names F-23."""
    assert_check(tmp_path, "F-23")


# ===================================================== f2p: AC-961.2 (the 7 sweeps)


def test_f2p_961_sweep_S1(tmp_path: Path) -> None:
    """AC-961.2, S-1 Claim-to-State: §4b names C1 and C2."""
    assert_sweep(tmp_path, "S-1")


def test_f2p_961_sweep_S2(tmp_path: Path) -> None:
    """AC-961.2, S-2 Evidence Freshness: §4b names C4."""
    assert_sweep(tmp_path, "S-2")


def test_f2p_961_sweep_S3(tmp_path: Path) -> None:
    """AC-961.2, S-3 Pre-Completion: §4b names C1."""
    assert_sweep(tmp_path, "S-3")


def test_f2p_961_sweep_S4(tmp_path: Path) -> None:
    """AC-961.2, S-4 Fix-General: §4b names C2 and the C1 line."""
    assert_sweep(tmp_path, "S-4")


def test_f2p_961_sweep_S5(tmp_path: Path) -> None:
    """AC-961.2, S-5 Error Mapping: §4b names C2 and the C1 line."""
    assert_sweep(tmp_path, "S-5")


def test_f2p_961_sweep_S7(tmp_path: Path) -> None:
    """AC-961.2, S-7 Cross-Reference: §4b names C2 and the C1 line."""
    assert_sweep(tmp_path, "S-7")


def test_f2p_961_sweep_S8(tmp_path: Path) -> None:
    """AC-961.2, S-8 Artifact Completeness: §4b names C1 and C5."""
    assert_sweep(tmp_path, "S-8")


def test_f2p_961_c_rows_name_each_sweep() -> None:
    """AC-961.2, contract 3: each sweep id is in its C row; C1 holds the C1-line sweeps."""
    text = read_doc(TASK_TEMPLATE)
    assert c_table_problems(text) == [], c_table_problems(text)
    sweeps = [home for home in HOMES.values() if home.check_id.startswith("S-")]
    missing = [
        f"{home.check_id}:{home.runs_in}"
        for home in sweeps
        if not token_re(home.check_id).search(c_row(text, home.runs_in))
    ]
    missing += [
        f"{sid}:C1-line"
        for sid in C1_LINE_SWEEPS
        if not token_re(sid).search(c_row(text, "C1"))
    ]
    assert missing == [], missing


# ======================================================= f2p: AC-961.3 NEEDS_RULE


def test_f2p_961_lanes_needs_items_accepted() -> None:
    """NEEDS_RULE: ``tools/lanes.py`` reads a ``needs:`` list of the five items."""
    specs = specs_by_id(
        parse_outcome(block(entry("X1", extra=needs_lines(NEEDS_ITEMS))))
    )
    assert set(needs_of(specs["X1"]) or ()) == set(NEEDS_ITEMS), needs_of(specs["X1"])


def test_f2p_961_lanes_old_vm_e2e_read_as_needs() -> None:
    """NEEDS_RULE: old ``vm: true`` and ``e2e: true`` read as ``vm`` and ``display``."""
    lines = block(entry("X1", extra=["    vm: true", "    e2e: true"]), entry("Y1"))
    specs = specs_by_id(parse_outcome(lines))
    assert set(needs_of(specs["X1"]) or ()) == {"vm", "display"}, needs_of(specs["X1"])
    assert needs_of(specs["Y1"]) == (), needs_of(specs["Y1"])


def test_f2p_961_lanes_needs_with_vm_or_e2e_is_spec_mixed() -> None:
    """NEEDS_RULE: ``needs`` together with ``vm`` or ``e2e`` gives ``spec_mixed:<session>``."""
    for key in ("    vm: true", "    e2e: true"):
        outcome = parse_outcome(block(entry("X1", extra=[*needs_lines(["vm"]), key])))
        assert isinstance(outcome, str) and "spec_mixed:X1" in outcome, (key, outcome)


def test_f2p_961_lanes_unknown_need_refused() -> None:
    """NEEDS_RULE: a known item is read; an unknown item is refused for its session."""
    specs_by_id(parse_outcome(block(entry("X1", extra=needs_lines(["os:linux"])))))
    for item in ("os:solaris", "gpu"):
        outcome = parse_outcome(block(entry("X1", extra=needs_lines([item]))))
        assert isinstance(outcome, str), (item, outcome)
        assert "needs" in outcome and "X1" in outcome, (item, outcome)


def test_f2p_961_lanes_new_format_tier_optional() -> None:
    """NEEDS_RULE: a new-format entry (with ``needs``) may leave out ``tier``."""
    lines = block(entry("X1", tier=None, extra=needs_lines(["display"])))
    specs = specs_by_id(parse_outcome(lines))
    assert needs_of(specs["X1"]) == ("display",), needs_of(specs["X1"])


def test_f2p_961_orch_spec_needs_accepted(tmp_path: Path) -> None:
    """NEEDS_RULE: ``orch.load_spec`` reads ``needs`` with the five items."""
    sessions = spec_sessions(
        spec_outcome(
            tmp_path, {"X1": spec_entry("X", "X1", tier=1, needs=list(NEEDS_ITEMS))}
        )
    )
    assert set(needs_of(sessions["X1"]) or ()) == set(NEEDS_ITEMS), needs_of(
        sessions["X1"]
    )


def test_f2p_961_orch_spec_old_vm_reads_as_needs(tmp_path: Path) -> None:
    """NEEDS_RULE: an old ``vm: true`` session reads as the item ``vm``."""
    sessions = spec_sessions(
        spec_outcome(
            tmp_path,
            {"X1": spec_entry("X", "X1", tier=1, vm=True), "Y1": old_entry("Y", "Y1")},
        )
    )
    assert needs_of(sessions["X1"]) == ("vm",), needs_of(sessions["X1"])
    assert needs_of(sessions["Y1"]) == (), needs_of(sessions["Y1"])


def test_f2p_961_orch_spec_needs_with_vm_is_spec_mixed(tmp_path: Path) -> None:
    """NEEDS_RULE: ``needs`` together with ``vm`` gives ``spec_mixed:<session>``."""
    outcome = spec_outcome(
        tmp_path, {"X1": spec_entry("X", "X1", tier=1, vm=True, needs=["vm"])}
    )
    assert isinstance(outcome, str) and "spec_mixed:X1" in outcome, outcome


def test_f2p_961_orch_spec_unknown_need_refused(tmp_path: Path) -> None:
    """NEEDS_RULE: a known item is read; an unknown item is refused for its session."""
    spec_sessions(
        spec_outcome(tmp_path, {"X1": spec_entry("X", "X1", tier=1, needs=["vm"])})
    )
    outcome = spec_outcome(
        tmp_path, {"X1": spec_entry("X", "X1", tier=1, needs=["gpu"])}
    )
    assert isinstance(outcome, str) and "needs" in outcome and "X1" in outcome, outcome


def test_f2p_961_orch_spec_tier_optional_with_needs(tmp_path: Path) -> None:
    """NEEDS_RULE: a new-format session (with ``needs``, no ``vm``) may leave out ``tier``."""
    sessions = spec_sessions(
        spec_outcome(tmp_path, {"X1": spec_entry("X", "X1", needs=["display"])})
    )
    assert needs_of(sessions["X1"]) == ("display",), needs_of(sessions["X1"])


def test_f2p_961_vm_and_display_caps_count_needs_items(tmp_path: Path) -> None:
    """NEEDS_RULE: ``VM_CAP`` and ``E2E_CAP`` count the ``vm`` and ``display`` items."""
    sessions = spec_sessions(
        spec_outcome(
            tmp_path,
            {
                "X1": spec_entry("X", "X1", needs=["vm", "display"]),
                "Y1": spec_entry("Y", "Y1", needs=["vm"]),
                "Z1": spec_entry("Z", "Z1", needs=["display"]),
            },
        )
    )
    statuses = {"X1": "in-progress", "Y1": "pending", "Z1": "pending"}
    view = eligible_view(tmp_path, sessions, statuses)
    assert view["resources"]["vm"]["observed_value"] == 1, view["resources"]["vm"]
    assert view["resources"]["e2e"]["observed_value"] == 1, view["resources"]["e2e"]
    assert "vm_busy" in view["excluded"].get("Y1", []), view["excluded"]
    assert "e2e_busy" in view["excluded"].get("Z1", []), view["excluded"]


def test_f2p_961_orch_groupings_read_needs_and_edges(tmp_path: Path) -> None:
    """NEEDS_RULE and EDGE_RULE in the grouping read; old ``e2e: true`` reads ``display``."""
    lines = block(
        entry("X1", extra=needs_lines(["vm"])),
        entry("Y1", after=edge_lines("X1"), extra=needs_lines(["display"])),
    )
    sessions = groupings_outcome([grouping_file(tmp_path, grouping_text(lines))])
    assert isinstance(sessions, dict), f"refused: {sessions}"
    assert needs_of(sessions["X1"]) == ("vm",), needs_of(sessions["X1"])
    assert after_ids(sessions["Y1"]) == ("X1",), sessions["Y1"].after
    old = groupings_outcome([grouping_file(tmp_path / "old")], check_graph=False)
    assert isinstance(old, dict), f"refused: {old}"
    assert needs_of(old["FX2"]) == ("display",), needs_of(old["FX2"])
    assert needs_of(old["FX3"]) == ("vm",), needs_of(old["FX3"])
    assert needs_of(old["FX1"]) == (), needs_of(old["FX1"])


# ======================================================== f2p: AC-961.4 EDGE_RULE


def test_f2p_961_lanes_after_edge_map_accepted() -> None:
    """EDGE_RULE: ``tools/lanes.py`` reads an ``after`` map item and a plain id together."""
    lines = block(
        entry("X1"),
        entry("Z1"),
        entry("Y1", after=[*edge_lines("X1"), id_item("Z1")]),
    )
    specs = specs_by_id(parse_outcome(lines))
    assert after_ids(specs["Y1"]) == ("X1", "Z1"), specs["Y1"].after


def test_f2p_961_lanes_edge_kinds_accepted() -> None:
    """EDGE_RULE: each of the four kinds is read."""
    for kind in EDGE_KINDS:
        lines = block(entry("X1"), entry("Y1", after=edge_lines("X1", kind)))
        outcome = parse_outcome(lines)
        assert not isinstance(outcome, str), (kind, outcome)


def test_f2p_961_lanes_same_function_needs_reason() -> None:
    """EDGE_RULE: ``same-function`` with a reason is read; with an empty reason refused."""
    good = block(entry("X1"), entry("Y1", after=edge_lines("X1", "same-function")))
    specs_by_id(parse_outcome(good))
    bad = block(entry("X1"), entry("Y1", after=edge_lines("X1", "same-function", "")))
    outcome = parse_outcome(bad)
    assert isinstance(outcome, str) and "Y1" in outcome, outcome


def test_f2p_961_lanes_unknown_kind_is_edge_unknown() -> None:
    """EDGE_RULE: an unknown kind gives ``edge_unknown:<from>:<to>``."""
    lines = block(entry("X1"), entry("Y1", after=edge_lines("X1", "sometimes")))
    outcome = parse_outcome(lines)
    assert isinstance(outcome, str) and "edge_unknown:Y1:X1" in outcome, outcome


def test_f2p_961_orch_spec_after_edge_map_accepted(tmp_path: Path) -> None:
    """EDGE_RULE: ``orch.load_spec`` reads an ``after`` map item."""
    sessions = spec_sessions(
        spec_outcome(
            tmp_path,
            {
                "X1": old_entry("X", "X1"),
                "Y1": old_entry("Y", "Y1", after=[edge_map("X1")]),
            },
        )
    )
    assert after_ids(sessions["Y1"]) == ("X1",), sessions["Y1"].after


def test_f2p_961_orch_spec_edge_kinds_accepted(tmp_path: Path) -> None:
    """EDGE_RULE: each of the four kinds is read by ``orch.load_spec``."""
    for kind in EDGE_KINDS:
        outcome = spec_outcome(
            tmp_path,
            {
                "X1": old_entry("X", "X1"),
                "Y1": old_entry("Y", "Y1", after=[edge_map("X1", kind)]),
            },
        )
        assert not isinstance(outcome, str), (kind, outcome)


def test_f2p_961_orch_spec_same_function_needs_reason(tmp_path: Path) -> None:
    """EDGE_RULE: ``same-function`` with an empty reason is refused for its session."""
    good = {
        "X1": old_entry("X", "X1"),
        "Y1": old_entry("Y", "Y1", after=[edge_map("X1", "same-function")]),
    }
    spec_sessions(spec_outcome(tmp_path, good))
    bad = {
        "X1": old_entry("X", "X1"),
        "Y1": old_entry("Y", "Y1", after=[edge_map("X1", "same-function", "")]),
    }
    outcome = spec_outcome(tmp_path, bad)
    assert isinstance(outcome, str) and "Y1" in outcome, outcome


def test_f2p_961_orch_spec_unknown_after_is_edge_unknown(tmp_path: Path) -> None:
    """EDGE_RULE: an unknown session or kind gives ``edge_unknown:<from>:<to>``."""
    unknown_session = {
        "X1": old_entry("X", "X1"),
        "Y1": old_entry("Y", "Y1", after=[edge_map("Q9")]),
    }
    outcome = spec_outcome(tmp_path, unknown_session)
    assert isinstance(outcome, str) and "edge_unknown:Y1:Q9" in outcome, outcome
    unknown_kind = {
        "X1": old_entry("X", "X1"),
        "Y1": old_entry("Y", "Y1", after=[edge_map("X1", "sometimes")]),
    }
    outcome = spec_outcome(tmp_path, unknown_kind)
    assert isinstance(outcome, str) and "edge_unknown:Y1:X1" in outcome, outcome


def test_f2p_961_orch_spec_cycle_is_edge_cycle(tmp_path: Path) -> None:
    """EDGE_RULE: a cycle of ``after`` maps gives ``edge_cycle:<path>``."""
    sessions = {
        "X1": old_entry("X", "X1", after=[edge_map("Y1")]),
        "Y1": old_entry("Y", "Y1", after=[edge_map("X1")]),
    }
    outcome = spec_outcome(tmp_path, sessions)
    assert isinstance(outcome, str) and "edge_cycle:" in outcome, outcome
    assert "X1" in outcome and "Y1" in outcome, outcome


def test_f2p_961_orch_groupings_unknown_and_cycle(tmp_path: Path) -> None:
    """EDGE_RULE: the grouping read refuses an unknown session and a cycle."""
    unknown = block(entry("X1"), entry("Y1", after=edge_lines("Q9")))
    outcome = groupings_outcome([grouping_file(tmp_path / "u", grouping_text(unknown))])
    assert isinstance(outcome, str) and "edge_unknown:Y1:Q9" in outcome, outcome
    cycle = block(
        entry("X1", after=edge_lines("Y1")), entry("Y1", after=edge_lines("X1"))
    )
    outcome = groupings_outcome([grouping_file(tmp_path / "c", grouping_text(cycle))])
    assert isinstance(outcome, str) and "edge_cycle:" in outcome, outcome


def test_f2p_961_session_grouping_names_needs_items() -> None:
    """NEEDS_RULE, contract 16: ``session-grouping.md`` names ``needs`` and its items."""
    text = read_doc(SESSION_GROUPING)
    missing = [] if re.search(r"`needs`|needs:", text) else ["needs"]
    missing += [
        item
        for item in ("os:windows", "os:linux", "os:macos", "display")
        if item not in text
    ]
    assert missing == [], f"session-grouping.md lacks {missing}"


def test_f2p_961_session_grouping_names_edge_kinds() -> None:
    """EDGE_RULE, contract 16: ``session-grouping.md`` names the edge kinds and keys."""
    text = read_doc(SESSION_GROUPING)
    missing = [
        token
        for token in ("needs-output", "same-function", "`source`", "`artifact`")
        if token not in text
    ]
    assert missing == [], f"session-grouping.md lacks {missing}"


# ======================================================= f2p: AC-961.5 CARRY_LINE


def test_f2p_961_session_grouping_carry_line(tmp_path: Path) -> None:
    """CARRY_LINE: the workflow has the ``Framework carry-over:`` line with its four kinds."""
    text = read_doc(SESSION_GROUPING)
    assert workflow_carry_problems(text) == [], workflow_carry_problems(text)
    changed = "\n".join(
        line for line in text.split("\n") if "Framework carry-over:" not in line
    )
    copy = copy_doc(tmp_path, changed, "session-grouping.md")
    assert workflow_carry_problems(copy) == ["carry_line_missing"]


# =================================================== f2p: AC-961.6 and AC-961.7


def test_f2p_961_wait_records_name_five_rows() -> None:
    """AC-961.6: the ``#### Wait records`` text names C1 to C5."""
    text = read_doc(EXECUTION_SESSION)
    waits = section(text, "#### Wait records", "#### |### ")
    assert waits, "execution-session.md has no '#### Wait records'"
    missing = [cid for cid in C_IDS if not re.search(rf"\b{cid}\b", waits)]
    assert missing == [], f"the wait text does not name {missing}"


def test_f2p_961_new_format_run_parameters_stay_manual(tmp_path: Path) -> None:
    """AC-961.7: a new-format entry (``needs``) keeps the manual ``Run parameters:`` line."""
    start, end = OLD_GROUPING.index("  FX1:\n"), OLD_GROUPING.index("  FX2:\n")
    old = "    vm: false\n    e2e: false\n"
    assert OLD_GROUPING[start:end].count(old) == 1, "the FX1 entry has no vm/e2e pair"
    entry_text = OLD_GROUPING[start:end].replace(old, "    needs:\n      - os:windows\n")
    path = grouping_file(tmp_path, OLD_GROUPING[:start] + entry_text + OLD_GROUPING[end:])
    specs = specs_by_id(grouping_specs(path))
    assert needs_of(specs["FX1"]) == ("os:windows",), needs_of(specs["FX1"])
    sigma = module(RUN_PARAMETERS_MOD).grouping_line_sigma(
        path.read_text(encoding="utf-8"), "fixture-plan-one", None
    )
    assert sigma == MANUAL_SIGMA, sigma


# ========================================== f2p: AC-961.9 PATH_BACK and the templates


def test_f2p_961_template_path_back_block_after_c_table() -> None:
    """PATH_BACK: the bold line follows C_TABLE and opens the one legacy block."""
    text = read_doc(TASK_TEMPLATE)
    assert c_table_problems(text) == [], c_table_problems(text)
    ids = path_back_ids(text)
    assert ids is not None, f"no {PATH_BACK_LINE} block after the C table"
    missing = [rid for rid in LEGACY_IDS if rid not in ids]
    assert missing == [], f"the path-back block lacks {missing}"


def test_f2p_961_template_old_block_builds_legacy_task(tmp_path: Path) -> None:
    """PATH_BACK: a task built from the old block reads legacy and passes structural."""
    text = read_doc(TASK_TEMPLATE)
    assert path_back_ids(text) is not None, f"no {PATH_BACK_LINE} block"
    ids = legacy_task_ids(text)
    assert format_outcome(ids) == "legacy", format_outcome(ids)
    tree = tmp_path / "tree"
    result = structural_checks(tree, make_plan(tree, ids, LEGACY_OPEN))
    for check in ("task_closeout", "pending_rows"):
        assert result["checks"].get(check) == "pass", result["failures"]


def test_f2p_961_template_c_table_builds_c5_task(tmp_path: Path) -> None:
    """PATH_BACK: a task built from the main table reads ``c5`` and passes structural."""
    text = read_doc(TASK_TEMPLATE)
    ids = list(dict.fromkeys(row.rid for row in main_rows(text)))
    assert format_outcome(ids) == "c5", format_outcome(ids)
    tree = tmp_path / "tree"
    result = structural_checks(tree, make_plan(tree, ids, C_OPEN))
    for check in ("task_closeout", "pending_rows"):
        assert result["checks"].get(check) == "pass", result["failures"]


def test_f2p_961_template_both_forms_read_mixed() -> None:
    """PATH_BACK: the template keeps both forms, so its row ids read mixed."""
    text = read_doc(TASK_TEMPLATE)
    outcome = format_outcome(template_row_ids(text))
    assert MIXED_TOKEN in outcome, outcome


def test_f2p_961_template_row_conventions_names_both_formats() -> None:
    """961-a: a TASK-TEMPLATE paragraph names the ``c5`` and the legacy format."""
    found = [
        para
        for para in paragraphs(read_doc(TASK_TEMPLATE))
        if re.search(r"\bc5\b", para) and "legacy" in para.lower()
    ]
    assert found, "no TASK-TEMPLATE paragraph names both 'c5' and 'legacy'"


def test_f2p_961_plan_template_handoff_set_names_c_rows() -> None:
    """961-b: the PLAN-TEMPLATE ``## Handoff Set`` section names the C rows."""
    body = section(read_doc(PLAN_TEMPLATE), "## Handoff Set", "## ")
    assert body, "PLAN-TEMPLATE.md has no '## Handoff Set'"
    missing = [cid for cid in ("C1", "C5") if not re.search(rf"\b{cid}\b", body)]
    assert missing == [], f"the Handoff Set does not name {missing}"


def test_f2p_961_create_plan_step4_names_both_formats() -> None:
    """961-f: ``create-plan.md`` Step 4 names ``c5``, legacy and the path back."""
    body = section(read_doc(CREATE_PLAN), "### 4. Generate Plan", "### ")
    assert body, "create-plan.md has no '### 4. Generate Plan'"
    missing = [] if re.search(r"\bc5\b", body) else ["c5"]
    missing += [word for word in ("legacy", "path back") if word not in body.lower()]
    assert missing == [], f"Step 4 does not name {missing}"


def test_f2p_961_c3_row_names_reflection_steps() -> None:
    """C_TABLE: the C3 row names ``FACTS_FILL --cutoff C3`` before ``RESIDUE_FILL``."""
    row = c_row(read_doc(TASK_TEMPLATE), "C3")
    facts = re.search(r"FACTS_FILL\s+--cutoff\s+C3", row)
    assert facts is not None, f"the C3 row lacks FACTS_FILL --cutoff C3: {row[:80]!r}"
    residue = row.find("RESIDUE_FILL")
    assert residue > facts.start(), (
        "RESIDUE_FILL does not follow FACTS_FILL --cutoff C3"
    )
    assert "CADENCE" in row and "--require-residue" in row, row


def test_f2p_961_c5_row_names_residue_final_then_facts_fill() -> None:
    """C_TABLE: the C5 row names ``RESIDUE_FINAL`` then ``FACTS_FILL --cutoff C5``."""
    row = c_row(read_doc(TASK_TEMPLATE), "C5")
    final = row.find("RESIDUE_FINAL")
    facts = re.search(r"FACTS_FILL\s+--cutoff\s+C5", row)
    assert final >= 0 and facts is not None, f"the C5 row lacks the steps: {row[:80]!r}"
    assert final < facts.start(), "FACTS_FILL --cutoff C5 does not follow RESIDUE_FINAL"


def test_f2p_961_c4_c5_rows_name_land_commands() -> None:
    """C_TABLE: the C4 and C5 rows name the candidate, the gate, the manifest and the seal."""
    text = read_doc(TASK_TEMPLATE)
    rows = (c_row(text, "C4") + "\n" + c_row(text, "C5")).lower()
    tokens = (
        "candidate",
        "full gate",
        "manifest",
        "commit_batch.py",
        "finalize",
        "final audit",
    )
    missing = [token for token in tokens if token not in rows]
    assert missing == [], f"the C4/C5 rows lack {missing}"


# ======================================================================== p2p


def test_p2p_961_lanes_old_grouping_parses_as_today(tmp_path: Path) -> None:
    """The old grouping format still parses in ``tools/lanes.py`` with today's values."""
    specs = specs_by_id(grouping_specs(grouping_file(tmp_path)))
    got = {
        sid: (
            spec.tier,
            tuple(spec.after),
            spec.vm,
            spec.e2e,
            None if spec.hold is None else spec.hold.kind,
        )
        for sid, spec in specs.items()
    }
    assert got == {
        "FX1": (1, (), False, False, None),
        "FX2": (2, ("FX1",), False, True, "external"),
        "FX3": (3, ("FX2", "QX1"), True, False, "human"),
        "FX4": (4, ("FX3",), False, False, None),
    }


def test_p2p_961_orch_old_grouping_reads_as_today(tmp_path: Path) -> None:
    """The old grouping format still reads in ``orch._read_groupings`` (facts read)."""
    sessions = groupings_outcome([grouping_file(tmp_path)], check_graph=False)
    assert isinstance(sessions, dict), f"refused: {sessions}"
    assert sorted(sessions) == ["FX1", "FX2", "FX3", "FX4"]
    assert {session.lane for session in sessions.values()} == {"FX"}
    assert [sid for sid, session in sessions.items() if session.e2e] == ["FX2"]
    assert [sid for sid, session in sessions.items() if session.vm] == ["FX3"]
    assert tuple(sessions["FX3"].after) == ("FX2", "QX1")


def test_p2p_961_lanes_tier_still_required_in_old_format() -> None:
    """``parse_session_spec`` still refuses an old-format entry with no ``tier``."""
    outcome = parse_outcome(block(entry("X1", tier=None, extra=["    vm: false"])))
    assert outcome == "ownership_bad:tier:X1", outcome


def test_p2p_961_lanes_refusals_as_today() -> None:
    """``parse_session_spec`` still refuses what it refuses today."""
    cases = {
        "tier 0": (block(entry("X1", tier=0)), "ownership_bad:tier:X1"),
        "extra key": (
            block(entry("X1", extra=["    colour: red"])),
            "ownership_bad:extra_key",
        ),
        "after self": (
            block(entry("X1", after=[id_item("X1")])),
            "ownership_bad:after:X1",
        ),
        "vm word": (block(entry("X1", extra=["    vm: maybe"])), "ownership_bad:vm:X1"),
        "duplicate": (block(entry("X1"), entry("X1")), "ownership_bad:duplicate:X1"),
    }
    for name, (lines, token) in cases.items():
        outcome = parse_outcome(lines)
        assert isinstance(outcome, str) and outcome.startswith(token), (name, outcome)


def test_p2p_961_lanes_old_vm_e2e_bools() -> None:
    """The old ``vm`` and ``e2e`` keys still read as booleans."""
    lines = block(entry("X1", extra=["    vm: true", "    e2e: false"]), entry("Y1"))
    specs = specs_by_id(parse_outcome(lines))
    assert (specs["X1"].vm, specs["X1"].e2e) == (True, False)
    assert (specs["Y1"].vm, specs["Y1"].e2e) == (False, False)


def test_p2p_961_orch_spec_old_format_as_today(tmp_path: Path) -> None:
    """``orch.load_spec`` reads the old format and refuses today's bad fields."""
    sessions = spec_sessions(
        spec_outcome(
            tmp_path,
            {
                "X1": old_entry("X", "X1"),
                "Y1": old_entry("Y", "Y1", after=["X1"], vm=True),
            },
        )
    )
    x1, y1 = sessions["X1"], sessions["Y1"]
    assert (x1.lane, x1.size, x1.tier, x1.owns, x1.after, x1.vm) == (
        "X",
        "small",
        1,
        ("tools/x1.py",),
        (),
        False,
    )
    assert (tuple(y1.after), y1.vm) == (("X1",), True)
    bad = {
        "key:X1:colour": old_entry("X", "X1", colour="red"),
        "size:X1": old_entry("X", "X1", size="huge"),
        "tier:X1": old_entry("X", "X1", tier=0),
    }
    for token, value in bad.items():
        assert spec_outcome(tmp_path, {"X1": value}) == token, token
    no_tier = spec_entry("X", "X1", vm=False)
    assert spec_outcome(tmp_path, {"X1": no_tier}) == "tier:X1"
    two = {"X1": old_entry("X", "X1"), "Y1": old_entry("Y", "Y1")}
    assert spec_outcome(tmp_path, two, lanes=["Y"]) == "lane:X1"


def test_p2p_961_orch_old_vm_caps(tmp_path: Path) -> None:
    """The old ``vm`` key still fills ``VM_CAP`` and excludes a second VM session."""
    sessions = spec_sessions(
        spec_outcome(
            tmp_path,
            {"X1": old_entry("X", "X1", vm=True), "Y1": old_entry("Y", "Y1", vm=True)},
        )
    )
    view = eligible_view(tmp_path, sessions, {"X1": "in-progress", "Y1": "pending"})
    assert view["resources"]["vm"]["observed_value"] == 1, view["resources"]["vm"]
    assert "vm_busy" in view["excluded"].get("Y1", []), view["excluded"]


def test_p2p_961_run_parameters_manual_old_format(tmp_path: Path) -> None:
    """AC-961.7: the old-format entry's manual ``Run parameters:`` line reads as today."""
    path = grouping_file(tmp_path)
    sigma = module(RUN_PARAMETERS_MOD).grouping_line_sigma(
        path.read_text(encoding="utf-8"), "fixture-plan-one", None
    )
    assert sigma == MANUAL_SIGMA, sigma


def test_p2p_961_grouping_carry_lines_fixture(tmp_path: Path) -> None:
    """CARRY_LINE: each session of the fixture grouping holds one carry-over line."""
    text = grouping_file(tmp_path).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert carry_line_problems(text) == []
    start = text.index("### Session FX2 — ")
    end = text.index("### Session FX3 — ")
    part = "\n".join(
        line
        for line in text[start:end].split("\n")
        if not line.startswith("Framework carry-over:")
    )
    changed = copy_doc(tmp_path, text[:start] + part + text[end:], "grouping.md")
    assert carry_line_problems(changed) == ["FX2:carry_count:0"]
    wrong = text.replace("Framework carry-over: none.", "Framework carry-over: maybe.")
    assert carry_line_problems(wrong) == ["FX1:carry_kind:maybe"]


def test_p2p_961_execution_session_clone_route(tmp_path: Path) -> None:
    """AC-961.6: §4 keeps the clone as each session's checkout and no lane-worktree step."""
    text = read_doc(EXECUTION_SESSION)
    clone = section(text, "#### Scratch clone (the default route)", "#### |### ")
    assert clone and "every session" in clone, clone[:200]
    assert lane_worktree_steps(text) == []
    step = (
        "- Make the lane worktree: run `executor_worktree.py create <slug> "
        "--lane-plan <plan dir>`."
    )
    changed = text.replace(
        "#### Scratch clone (the default route)\n",
        "#### Scratch clone (the default route)\n\n" + step + "\n",
        1,
    )
    copy = copy_doc(tmp_path, changed, "execution-session.md")
    assert lane_worktree_steps(copy) == [step]


def test_p2p_961_template_versions_stay() -> None:
    """PATH_BACK: ``template_version`` stays 2.7 (task) and 2.5 (plan)."""
    assert 'template_version: "2.7"' in read_doc(TASK_TEMPLATE)
    assert 'template_version: "2.5"' in read_doc(PLAN_TEMPLATE)


def test_p2p_961_template_legacy_task_passes_structural(tmp_path: Path) -> None:
    """PATH_BACK: the legacy task of the template passes the structural stage."""
    ids = legacy_task_ids(read_doc(TASK_TEMPLATE))
    assert all(rid in ids for rid in LEGACY_IDS), ids
    tree = tmp_path / "tree"
    result = structural_checks(tree, make_plan(tree, ids, LEGACY_OPEN))
    for check in ("task_closeout", "pending_rows"):
        assert result["checks"].get(check) == "pass", result["failures"]


def test_p2p_961_create_plan_run_parameters_text_stays() -> None:
    """961-f: the run-parameters headings of ``create-plan.md`` stay."""
    text = read_doc(CREATE_PLAN)
    for heading in (
        "### 0. Resolve run parameters",
        "#### 5d. Commit the approved plan (PC)",
    ):
        assert any(line.strip() == heading for line in text.split("\n")), heading


def test_p2p_961_homes_name_tests_in_module() -> None:
    """CHECK_HOMES: ``HOMES`` has 23 checks and 7 sweeps, each with a test of this module."""
    assert sorted(h for h in HOMES if h.startswith("F-")) == [
        f"F-{n:02d}" for n in range(1, 24)
    ]
    assert sorted(h for h in HOMES if h.startswith("S-")) == [
        f"S-{n}" for n in (1, 2, 3, 4, 5, 7, 8)
    ]
    names = set(globals())
    missing = [home.test for home in HOMES.values() if home.test not in names]
    assert missing == [], missing


# ============================ f2p: AC-961.3 owns in the new format (R1-F1, EA-29)

SHARED_OWNS = "tools/shared.py"


def shared_spec(lane: str, sid: str, tier: int | None, **fields: Any) -> dict[str, Any]:
    """Return one ``orch-spec/1`` session whose ``owns`` is ``SHARED_OWNS``."""
    value = spec_entry(lane, sid, owns=[SHARED_OWNS], **fields)
    if tier is not None:
        value["tier"] = tier
    return value


def shared_lines(
    sid: str,
    *,
    tier: int | None = None,
    after: Sequence[str] = (),
    new_format: bool = True,
) -> list[str]:
    """Return one grouping session entry whose ``owns`` is ``SHARED_OWNS``.

    A new-format entry writes ``needs: []``; an old-format entry writes no ``needs``.
    """
    lines = [f"  {sid}:"]
    if tier is not None:
        lines.append(f"    tier: {tier}")
    lines += ["    owns:", f"      - {SHARED_OWNS}"]
    lines += ["    after:", *after] if after else ["    after: []"]
    return lines + (["    needs: []"] if new_format else [])


def grouping_sessions(tmp_path: Path, lines: Sequence[str]) -> dict[str, Any]:
    """Return the ``orch._read_groupings`` sessions of a fixture grouping file."""
    sessions = groupings_outcome([grouping_file(tmp_path, grouping_text(lines))])
    assert isinstance(sessions, dict), f"refused: {sessions}"
    return sessions


def loose_card(tmp_path: Path) -> Any:
    """Return a reserving card of another lane that owns ``SHARED_OWNS``."""
    orch = module(ORCH_MOD)
    return orch.Reservation(
        lane="Q", worktree=str(tmp_path / "q"), owns=(SHARED_OWNS,), session=None
    )


def eligible_with_cards(
    tmp_path: Path, sessions: dict[str, Any], statuses: dict[str, str]
) -> dict[str, Any]:
    """Return ``orch.eligible`` with one loose card (``loose_card``), one tree per lane."""
    orch = module(ORCH_MOD)
    lane_list = sorted({str(session.lane) for session in sessions.values()})
    result: dict[str, Any] = orch.eligible(
        lane_list,
        sessions,
        statuses,
        [loose_card(tmp_path)],
        repo=tmp_path,
        trees="lanes",
    )
    return result


def test_f2p_961_orch_needs_owns_no_conflict_fixture(tmp_path: Path) -> None:
    """NEEDS_RULE: in the fixture read, ``owns`` refuses no new-format session."""
    for tier in (None, 1):
        sessions = spec_sessions(
            spec_outcome(
                tmp_path / f"t{tier}",
                {
                    "X1": shared_spec("X", "X1", tier, needs=[]),
                    "Y1": shared_spec("Y", "Y1", tier, needs=[]),
                },
            )
        )
        view = eligible_view(tmp_path, sessions, {"X1": "in-progress", "Y1": "pending"})
        assert view["eligible"] == ["Y1"], (tier, view["excluded"])


def test_f2p_961_orch_needs_owns_no_conflict_grouping(tmp_path: Path) -> None:
    """NEEDS_RULE: in the grouping read, ``owns`` refuses no new-format session."""
    for tier in (None, 1):
        sessions = grouping_sessions(
            tmp_path / f"t{tier}",
            block(shared_lines("X1", tier=tier), shared_lines("Y1", tier=tier)),
        )
        view = eligible_view(tmp_path, sessions, {"X1": "in-progress", "Y1": "pending"})
        assert view["eligible"] == ["Y1"], (tier, view["excluded"])


def test_f2p_961_orch_needs_owns_no_tier_edge_fixture(tmp_path: Path) -> None:
    """NEEDS_RULE: a shared ``owns`` adds no tier order; only the ``after`` edge stays."""
    orch = module(ORCH_MOD)
    sessions = spec_sessions(
        spec_outcome(
            tmp_path,
            {
                "X1": shared_spec("X", "X1", 1, needs=[], after=["X2"]),
                "X2": shared_spec("X", "X2", 2, needs=[]),
            },
        )
    )
    assert orch.must_follow(sessions["X1"], sessions) == ["X2"]
    assert orch.must_follow(sessions["X2"], sessions) == []


def test_f2p_961_orch_needs_owns_no_tier_edge_grouping(tmp_path: Path) -> None:
    """NEEDS_RULE: the grouping read gives no ``cycle`` from a shared ``owns``."""
    orch = module(ORCH_MOD)
    sessions = grouping_sessions(
        tmp_path,
        block(
            shared_lines("X1", tier=1, after=[id_item("X2")]),
            shared_lines("X2", tier=2),
        ),
    )
    assert orch.must_follow(sessions["X1"], sessions) == ["X2"]
    assert orch.must_follow(sessions["X2"], sessions) == []


def test_f2p_961_orch_needs_conflicts_keep_vm_only(tmp_path: Path) -> None:
    """NEEDS_RULE: ``conflicts`` of new-format sessions counts the ``vm`` item, not ``owns``."""
    orch = module(ORCH_MOD)
    plain = spec_sessions(
        spec_outcome(
            tmp_path / "plain",
            {
                "X1": shared_spec("X", "X1", None, needs=[]),
                "Y1": shared_spec("Y", "Y1", None, needs=[]),
            },
        )
    )
    assert orch.conflicts(plain["X1"], plain) == {}
    vm = spec_sessions(
        spec_outcome(
            tmp_path / "vm",
            {
                "X1": shared_spec("X", "X1", None, needs=["vm"]),
                "Y1": shared_spec("Y", "Y1", None, needs=["vm"]),
            },
        )
    )
    assert orch.conflicts(vm["X1"], vm) == {"Y1": orch.Conflict((), True)}


def test_f2p_961_orch_needs_owns_no_card_conflict(tmp_path: Path) -> None:
    """NEEDS_RULE: a reserving card's ``owns`` refuses no new-format session."""
    sessions = spec_sessions(
        spec_outcome(tmp_path, {"Y1": shared_spec("Y", "Y1", None, needs=[])})
    )
    view = eligible_with_cards(tmp_path, sessions, {"Y1": "pending"})
    assert view["eligible"] == ["Y1"], view["excluded"]


def test_p2p_961_orch_old_format_owns_rules_stay(tmp_path: Path) -> None:
    """PATH_BACK: old-format sessions keep the ``owns`` conflict and the tier order."""
    orch = module(ORCH_MOD)
    pair = spec_sessions(
        spec_outcome(
            tmp_path / "pair",
            {
                "X1": old_entry("X", "X1", owns=[SHARED_OWNS]),
                "Y1": old_entry("Y", "Y1", owns=[SHARED_OWNS]),
            },
        )
    )
    view = eligible_view(tmp_path, pair, {"X1": "in-progress", "Y1": "pending"})
    assert view["excluded"].get("Y1") == [f"conflict:X1:{SHARED_OWNS}"], view
    assert set(orch.conflicts(pair["X1"], pair)) == {"Y1"}
    card = eligible_with_cards(tmp_path, pair, {"X1": "pending", "Y1": "done"})
    assert card["excluded"].get("X1") == [f"conflict:Q:{SHARED_OWNS}"], card
    tiers = grouping_sessions(
        tmp_path / "tiers",
        block(
            shared_lines("X1", tier=1, new_format=False),
            shared_lines("X2", tier=2, new_format=False),
        ),
    )
    assert orch.must_follow(tiers["X2"], tiers) == ["X1"]
    assert orch.must_follow(tiers["X1"], tiers) == []
