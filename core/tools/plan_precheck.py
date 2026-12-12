"""The plan check: ids and counts that disagree between the files of a plan folder.

``plan_precheck.py check --plan <folder> [--base <rev>] [--repo <dir>] [--json] [--strict]``
reads ``implementation-plan.md``, ``task.md``, ``artifacts/gate-calls.tsv`` and the MEU
registry of ``--repo`` (``.agent/context/meu-status.yaml`` and ``meu-registry.md``) and prints
one line for each finding, ``precheck_find:<check>:<file>:<line>:<detail>``, sorted by check,
file and line, then ``precheck_ok`` or ``precheck_findings n=<n>``. ``--json`` prints one
``plan-precheck/1`` object instead.

The check is advisory (plan ``2026-12-08-a10-plan-precheck``, D-2): it exits 0 with or without
findings. ``--strict`` exits 1 when there is a finding. A usage error or a plan folder that
cannot be read is exit 2 (``precheck_bad:<why>``). An exception inside one check is the finding
``<check>:<file>:0:internal:<type>``, never a traceback. The tool reads files only and writes
nothing.

The checks (MEU-1068): ``meu_set``, ``ac_ids``, ``source_tags``, ``depends_on``, ``named``,
``counts`` and ``registry``. With ``--base <rev>`` (MEU-1069) also the path checks ``paths``,
``owns_cover``, ``anchors``, ``head_copy``, ``line_endings`` and ``deferred``, which take their
base facts from ``git cat-file -e`` and ``git show`` of the base commit in ``--repo``; ``git`` is
the only process that the tool starts. With no ``--base`` the first line is
``precheck_skip:paths:no_base``; a base that does not resolve is ``precheck_bad:base``.
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if not __package__:
    # Script mode (``python tools/plan_precheck.py``): the repository root holds ``tools``.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import validate_closeout_artifacts as vca  # noqa: E402
from tools.meu_status import model as ms_model  # noqa: E402

SCHEMA = "plan-precheck/1"
PLAN_FILE = "implementation-plan.md"
TASK_FILE = "task.md"
GATE_CALLS = "artifacts/gate-calls.tsv"
STATUS_FILE = ".agent/context/meu-status.yaml"
REGISTRY_FILE = ".agent/context/meu-registry.md"

#: The four source tags of AGENTS.md §Planning Contract.
SOURCE_TAGS = ("Spec", "Local Canon", "Research-backed", "Human-approved")
#: A Depends-on cell that names no row.
NO_DEPENDENCY = frozenset({"", "—", "–", "-", "none", "n/a", "N/A", "None"})

_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_FIC_HEADING = re.compile(r"Feature Intent Contract\b.*?\b(MEU-[A-Za-z0-9]+)\b")
_AC_ID = re.compile(r"^AC-([A-Za-z0-9]+)\.(\d+)$")
_AC_CITE = re.compile(r"(?<![\w-])AC-([A-Za-z0-9]+)\.(\d+)(?:\.\.(\d+))?(?!\d)")
_MEU_ID = re.compile(r"\bMEU-(\d+)\b")
_TITLE_RANGE = re.compile(r"\bMEU-(\d+)\s*(?:to|through|–|—|-|\.\.)\s*(?:MEU-)?(\d+)\b")
_GATE_CLAIM = re.compile(r"\bgate_rows_ok calls=(\d+)")
_BACKTICKED = re.compile(r"`([^`]+)`")
_NAMED_ITEM = re.compile(r"^\s*[-*]\s+\*\*Named statements\.?\*\*")
_UPPER_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
_ALIAS = re.compile(
    r"((?:`[^`]+`(?:,\s+and\s+|,\s+|\s+and\s+))*`[^`]+`)\s+(?:is|are)\s"
)
_REGISTRY_RANGE = r"\bAC-{num}\.1\.\.(\d+)"


class PrecheckBad(Exception):
    """A plan folder, file or argument that the check cannot use (exit 2)."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True, order=True)
class Finding:
    """One finding: ``precheck_find:<check>:<file>:<line>:<detail>``."""

    check: str
    file: str
    line: int
    detail: str

    def text(self) -> str:
        """The FIND_FORM line of the finding."""
        return f"precheck_find:{self.check}:{self.file}:{self.line}:{self.detail}"


@dataclass(frozen=True)
class Table:
    """A markdown table: its header cells, its rows as (1-based line, cells), its heading."""

    line: int
    header: tuple[str, ...]
    rows: tuple[tuple[int, tuple[str, ...]], ...]
    heading: str
    section: str

    def column(self, *names: str) -> int:
        """The index of the first header cell that starts with one of ``names`` (case folded), or -1."""
        wanted = tuple(n.casefold() for n in names)
        for index, cell in enumerate(self.header):
            if _plain(cell).casefold().startswith(wanted):
                return index
        return -1


@dataclass(frozen=True)
class Heading:
    """A markdown heading: its 1-based line, level and text."""

    line: int
    level: int
    text: str


@dataclass
class Doc:
    """One plan file: its path relative to the repository, its lines, tables and headings."""

    rel: str
    lines: list[str]
    front: dict[str, Any]
    front_error: str
    tables: list[Table] = field(default_factory=list)
    headings: list[Heading] = field(default_factory=list)


@dataclass
class Plan:
    """A plan folder and the context of one check run."""

    folder: Path
    repo: Path
    slug: str
    folder_rel: str
    plan: Doc
    task: Doc
    base: str | None = None

    @property
    def meus(self) -> list[str]:
        """The MEU ids of the plan front matter, else of the task front matter."""
        for doc in (self.plan, self.task):
            value = doc.front.get("meus")
            if isinstance(value, list) and value:
                return [str(item) for item in value]
        return []


def _plain(cell: str) -> str:
    """A cell without its surrounding emphasis and code marks."""
    return cell.strip().strip("*_").strip().strip("`").strip()


def _rel(path: Path, repo: Path) -> str:
    """``path`` relative to ``repo`` in POSIX form, else its absolute POSIX form."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(repo.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _read_text(path: Path, why: str) -> str:
    """The UTF-8 text of a file with LF line ends and no BOM; ``PrecheckBad(why)`` when unreadable."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise PrecheckBad(why) from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PrecheckBad(f"{why}:not_utf8") from exc
    return text.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")


def parse_doc(text: str, rel: str) -> Doc:
    """Split a plan file into its front matter, headings and tables (fenced blocks skipped)."""
    lines = text.split("\n")
    front: dict[str, Any] = {}
    front_error = ""
    try:
        front = vca._frontmatter_data(text, label=rel)  # pyright: ignore[reportPrivateUsage]
    except Exception as exc:  # noqa: BLE001 - any parse error of the front matter is reported, not raised
        front_error = type(exc).__name__
    if not isinstance(front, dict):
        front, front_error = {}, "not_a_mapping"
    doc = Doc(rel=rel, lines=lines, front=front, front_error=front_error)
    heading, section = "", ""
    fenced = False
    index = 0
    while index < len(lines):
        line = lines[index]
        if _FENCE.match(line):
            fenced = not fenced
            index += 1
            continue
        if fenced:
            index += 1
            continue
        match = _HEADING.match(line)
        if match:
            level, title = len(match.group(1)), match.group(2)
            doc.headings.append(Heading(index + 1, level, title))
            heading = title
            if level <= 2:
                section = title
            index += 1
            continue
        if (
            line.lstrip().startswith("|")
            and index + 1 < len(lines)
            and _SEPARATOR.match(lines[index + 1])
        ):
            header = tuple(vca._split_markdown_row(line))  # pyright: ignore[reportPrivateUsage]
            rows: list[tuple[int, tuple[str, ...]]] = []
            cursor = index + 2
            while cursor < len(lines) and lines[cursor].lstrip().startswith("|"):
                cells = tuple(vca._split_markdown_row(lines[cursor]))  # pyright: ignore[reportPrivateUsage]
                rows.append((cursor + 1, cells))
                cursor += 1
            doc.tables.append(Table(index + 1, header, tuple(rows), heading, section))
            index = cursor
            continue
        index += 1
    return doc


def _front_line(doc: Doc, key: str) -> int:
    """The line of a front-matter key, else 1."""
    for number, line in enumerate(doc.lines[:80], start=1):
        if line.startswith(f"{key}:"):
            return number
    return 1


def _meu_number(meu: str) -> str:
    return meu.split("-", 1)[1] if "-" in meu else meu


def task_tables(doc: Doc) -> list[Table]:
    """The task tables of ``task.md``: header ``#`` first and a ``Task`` column."""
    return [
        t
        for t in doc.tables
        if t.header and _plain(t.header[0]) == "#" and t.column("task") >= 0
    ]


def task_rows(doc: Doc) -> list[tuple[int, str, tuple[str, ...], Table]]:
    """Each task-table row as (line, row id, cells, table)."""
    out: list[tuple[int, str, tuple[str, ...], Table]] = []
    for table in task_tables(doc):
        for line, cells in table.rows:
            if cells and _plain(cells[0]):
                out.append((line, _plain(cells[0]), cells, table))
    return out


def fic_sections(doc: Doc) -> list[tuple[str, Heading, list[Table]]]:
    """Each FIC section of the plan as (MEU id, heading, tables until the next heading of its level)."""
    out: list[tuple[str, Heading, list[Table]]] = []
    for position, heading in enumerate(doc.headings):
        match = _FIC_HEADING.search(heading.text)
        if not match:
            continue
        end = len(doc.lines) + 1
        for later in doc.headings[position + 1 :]:
            if later.level <= heading.level:
                end = later.line
                break
        tables = [t for t in doc.tables if heading.line < t.line < end]
        out.append((match.group(1), heading, tables))
    return out


def fic_rows(doc: Doc) -> list[tuple[str, int, str, tuple[str, ...], Table]]:
    """Each AC row of each FIC table as (MEU id, line, AC id, cells, table)."""
    out: list[tuple[str, int, str, tuple[str, ...], Table]] = []
    for meu, _heading, tables in fic_sections(doc):
        for table in tables:
            if not table.header or not _plain(table.header[0]).upper().startswith("AC"):
                continue
            for line, cells in table.rows:
                ac = _plain(cells[0]) if cells else ""
                if ac:
                    out.append((meu, line, ac, cells, table))
    return out


def fic_counts(doc: Doc) -> dict[str, int]:
    """The number of distinct AC ids with the MEU's own prefix in each MEU's FIC tables."""
    seen: dict[str, set[str]] = {}
    for meu, _line, ac, _cells, _table in fic_rows(doc):
        match = _AC_ID.match(ac)
        if match and match.group(1) == _meu_number(meu):
            seen.setdefault(meu, set()).add(ac)
    return {meu: len(ids) for meu, ids in seen.items()}


# ---- ID_CHECKS (MEU-1068).


def check_meu_set(plan: Plan) -> list[Finding]:
    """The ``meus`` lists agree; each MEU has a FIC heading, a Handoff Set row and R, G, V rows."""
    out: list[Finding] = []
    for doc in (plan.plan, plan.task):
        if doc.front_error:
            out.append(
                Finding("meu_set", doc.rel, 1, f"front_matter:{doc.front_error}")
            )
    plan_meus = plan.plan.front.get("meus")
    task_meus = plan.task.front.get("meus")
    if plan_meus is None and task_meus is None:
        return out + [Finding("meu_set", plan.plan.rel, 1, "no_meus")]
    if plan_meus != task_meus:
        out.append(
            Finding(
                "meu_set", plan.task.rel, _front_line(plan.task, "meus"), "meus_differ"
            )
        )
    meus: list[str] = []
    for value in (plan_meus, task_meus):
        if isinstance(value, list):
            meus.extend(str(item) for item in value if str(item) not in meus)
    fic_meus = {meu for meu, _heading, _tables in fic_sections(plan.plan)}
    handoff_cells = [
        _plain(cells[0])
        for table in plan.plan.tables
        if "handoff set" in table.heading.casefold()
        for _line, cells in table.rows
        if cells
    ]
    row_ids = {row_id for _line, row_id, _cells, _table in task_rows(plan.task)}
    for meu in meus:
        if meu not in fic_meus:
            out.append(Finding("meu_set", plan.plan.rel, 0, f"missing_fic:{meu}"))
        if not any(
            re.search(rf"(?<![\w-]){re.escape(meu)}(?![\w])", cell)
            for cell in handoff_cells
        ):
            out.append(
                Finding("meu_set", plan.plan.rel, 0, f"missing_handoff_row:{meu}")
            )
        number = _meu_number(meu)
        for suffix in ("R", "G", "V"):
            if f"{number}-{suffix}" not in row_ids:
                out.append(
                    Finding(
                        "meu_set", plan.task.rel, 0, f"missing_row:{number}-{suffix}"
                    )
                )
    return out


def check_ac_ids(plan: Plan) -> list[Finding]:
    """FIC ids carry the MEU prefix, run from .1 with no gap, are unique; each cited id exists."""
    out: list[Finding] = []
    defined: set[str] = set()
    per_meu: dict[str, set[int]] = {}
    heading_of = {meu: heading for meu, heading, _tables in fic_sections(plan.plan)}
    for meu, line, ac, _cells, _table in fic_rows(plan.plan):
        match = _AC_ID.match(ac)
        if not match:
            continue
        if ac in defined:
            out.append(Finding("ac_ids", plan.plan.rel, line, f"ac_duplicate:{ac}"))
            continue
        defined.add(ac)
        if match.group(1) != _meu_number(meu):
            out.append(Finding("ac_ids", plan.plan.rel, line, f"ac_prefix:{ac}"))
            continue
        numbers = per_meu.setdefault(meu, set())
        number = int(match.group(2))
        if number < 1:
            # The ids run from .1; a .0 id is a finding, and .1 stays required (R1-F5).
            out.append(Finding("ac_ids", plan.plan.rel, line, f"ac_zero:{ac}"))
            continue
        numbers.add(number)
    for meu, numbers in per_meu.items():
        prefix = _meu_number(meu)
        top = max(numbers, default=0)
        for missing in sorted(set(range(1, max(top, 1) + 1)) - numbers):
            out.append(
                Finding(
                    "ac_ids",
                    plan.plan.rel,
                    heading_of[meu].line,
                    f"ac_gap:AC-{prefix}.{missing}",
                )
            )
    own = {_meu_number(meu) for meu in plan.meus}
    for doc in (plan.plan, plan.task):
        for number, line in enumerate(doc.lines, start=1):
            cited: list[str] = []
            for match in _AC_CITE.finditer(line):
                prefix, first, last = match.group(1), match.group(2), match.group(3)
                if prefix not in own:
                    continue
                cited.append(f"AC-{prefix}.{first}")
                if last is not None:
                    cited.append(f"AC-{prefix}.{last}")
            for ac in dict.fromkeys(cited):
                if ac not in defined:
                    out.append(Finding("ac_ids", doc.rel, number, f"ac_undefined:{ac}"))
    return out


def _source_parts(cell: str) -> list[str]:
    """The ``;``-separated parts of a Source cell, outside parentheses and code spans."""
    parts: list[str] = []
    depth, code, start = 0, False, 0
    for index, char in enumerate(cell):
        if char == "`":
            code = not code
        elif not code and char in "([":
            depth += 1
        elif not code and char in ")]":
            depth = max(0, depth - 1)
        elif not code and depth == 0 and char == ";":
            parts.append(cell[start:index])
            start = index + 1
    parts.append(cell[start:])
    return [part.strip() for part in parts if part.strip()]


def check_source_tags(plan: Plan) -> list[Finding]:
    """Each part of a FIC Source cell starts with one of ``SOURCE_TAGS``."""
    out: list[Finding] = []
    for _meu, line, ac, cells, table in fic_rows(plan.plan):
        column = table.column("source")
        if column < 0:
            out.append(
                Finding(
                    "source_tags", plan.plan.rel, table.line, f"no_source_column:{ac}"
                )
            )
            continue
        if column >= len(cells):
            out.append(Finding("source_tags", plan.plan.rel, line, f"short_row:{ac}"))
            continue
        parts = _source_parts(cells[column])
        if not parts:
            out.append(Finding("source_tags", plan.plan.rel, line, f"no_source:{ac}"))
        for part in parts:
            text = part.lstrip("*_` ")
            if not text.startswith(SOURCE_TAGS):
                out.append(
                    Finding(
                        "source_tags", plan.plan.rel, line, f"bad_tag:{ac}:{text[:60]}"
                    )
                )
    return out


def _cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    """Each elementary cycle that a depth-first search finds, once, rotated to its least id."""
    found: dict[tuple[str, ...], list[str]] = {}
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in graph.get(node, []):
            if state.get(nxt) == 1:
                cycle = stack[stack.index(nxt) :]
                pivot = cycle.index(min(cycle))
                key = tuple(cycle[pivot:] + cycle[:pivot])
                found.setdefault(key, list(key))
            elif nxt in graph and not state.get(nxt):
                visit(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if not state.get(node):
            visit(node)
    return [found[key] for key in sorted(found)]


def check_depends_on(plan: Plan) -> list[Finding]:
    """Each Depends-on id is a row id of the task table, and the graph has no cycle."""
    out: list[Finding] = []
    rows = task_rows(plan.task)
    known = {row_id for _line, row_id, _cells, _table in rows}
    graph: dict[str, list[str]] = {}
    line_of: dict[str, int] = {}
    for line, row_id, cells, table in rows:
        line_of.setdefault(row_id, line)
        column = table.column("depends")
        if column < 0:
            continue
        if column >= len(cells):
            out.append(
                Finding("depends_on", plan.task.rel, line, f"short_row:{row_id}")
            )
            continue
        cell = cells[column].replace("`", "").strip()
        if cell in NO_DEPENDENCY:
            continue
        try:
            ids = vca._parse_row_ids(cell, known)  # pyright: ignore[reportPrivateUsage]
        except vca.Refuse:
            out.append(
                Finding("depends_on", plan.task.rel, line, f"bad_dep:{cell[:60]}")
            )
            continue
        for dep in sorted(ids):
            if dep in NO_DEPENDENCY:
                continue
            if dep not in known:
                out.append(
                    Finding(
                        "depends_on", plan.task.rel, line, f"unknown_dep:{dep[:60]}"
                    )
                )
            else:
                graph.setdefault(row_id, []).append(dep)
    for node in known:
        graph.setdefault(node, [])
    for cycle in _cycles(graph):
        first = min(line_of.get(node, 0) for node in cycle)
        out.append(
            Finding(
                "depends_on",
                plan.task.rel,
                first,
                "cycle:" + "->".join(cycle + [cycle[0]]),
            )
        )
    return out


def _named_definitions(doc: Doc) -> list[tuple[str, int]]:
    """Each name of the §Named statements tables as (name, line)."""
    out: list[tuple[str, int]] = []
    for table in doc.tables:
        if "named statements" not in table.section.casefold():
            continue
        if not table.header or _plain(table.header[0]).casefold() != "name":
            continue
        for line, cells in table.rows:
            if not cells:
                continue
            names = _BACKTICKED.findall(cells[0]) or [_plain(cells[0])]
            out.extend((name.strip(), line) for name in names if name.strip())
    return out


def _named_aliases(doc: Doc) -> set[str]:
    """The upper-case aliases that a §Named statements definition cell defines ("`P` is ...")."""
    out: set[str] = set()
    for table in doc.tables:
        if "named statements" not in table.section.casefold():
            continue
        if not table.header or _plain(table.header[0]).casefold() != "name":
            continue
        for _line, cells in table.rows:
            for cell in cells[1:]:
                for match in _ALIAS.finditer(cell):
                    out.update(
                        n
                        for n in _BACKTICKED.findall(match.group(1))
                        if _UPPER_NAME.fullmatch(n)
                    )
    return out


def _first_sentence(text: str) -> str:
    """TEXT up to its first full stop outside backticks that ends a sentence."""
    inside = False
    for index, char in enumerate(text):
        if char == "`":
            inside = not inside
        elif (
            char == "."
            and not inside
            and (index + 1 == len(text) or text[index + 1].isspace())
        ):
            return text[:index]
    return text


def _named_item(doc: Doc) -> tuple[int, list[str]] | None:
    """The line and the name list of the task.md Row conventions "Named statements" item."""
    for number, line in enumerate(doc.lines, start=1):
        if not _NAMED_ITEM.match(line):
            continue
        text = line
        for more in doc.lines[number:]:
            if (
                not more.strip()
                or re.match(r"^\s*[-*]\s", more)
                or more.startswith("#")
            ):
                break
            text += " " + more.strip()
        _head, sep, tail = text.partition(": ")
        return number, _BACKTICKED.findall(_first_sentence(tail) if sep else "")
    return None


def check_named(plan: Plan) -> list[Finding]:
    """Each name is defined once, and the task.md name list equals the defined set.

    The name list is the first sentence of the item. A listed name that a definition cell
    defines as an alias ("`P` is ...", "`X` and `Y` are ...") is defined; an alias need not be listed.
    """
    out: list[Finding] = []
    defined = _named_definitions(plan.plan)
    first: dict[str, int] = {}
    for name, line in defined:
        if name in first:
            out.append(Finding("named", plan.plan.rel, line, f"defined_twice:{name}"))
        else:
            first[name] = line
    item = _named_item(plan.task)
    if item is None or not first:
        return out
    item_line, listed = item
    aliases = _named_aliases(plan.plan) - set(first)
    for name in dict.fromkeys(listed):
        if name not in first and name not in aliases:
            out.append(
                Finding("named", plan.task.rel, item_line, f"listed_undefined:{name}")
            )
    listed_set = set(listed)
    for name, line in first.items():
        if name not in listed_set:
            out.append(
                Finding("named", plan.plan.rel, line, f"defined_unlisted:{name}")
            )
    return out


def _title_meus(doc: Doc) -> set[int] | None:
    """The MEU numbers of the first H1 title (ranges expanded), or None when it names none."""
    for heading in doc.headings:
        if heading.level != 1:
            continue
        numbers: set[int] = set()
        for match in _TITLE_RANGE.finditer(heading.text):
            low, high = int(match.group(1)), int(match.group(2))
            if low <= high and high - low < 1000:
                numbers.update(range(low, high + 1))
        numbers.update(int(n) for n in _MEU_ID.findall(heading.text))
        return numbers or None
    return None


def check_counts(plan: Plan) -> list[Finding]:
    """``gate_rows_ok calls=<n>`` claims equal ``gate-calls.tsv``; the title range equals ``meus``."""
    out: list[Finding] = []
    claims = [
        (number, int(match.group(1)))
        for number, line in enumerate(plan.task.lines, start=1)
        for match in _GATE_CLAIM.finditer(line)
    ]
    if claims:
        path = plan.folder / GATE_CALLS
        if not path.is_file():
            for number, claim in claims:
                out.append(
                    Finding(
                        "counts",
                        plan.task.rel,
                        number,
                        f"gate_calls_missing:claim={claim}",
                    )
                )
        else:
            text = _read_text(path, "gate_calls")
            declared = sum(
                1
                for line in text.split("\n")
                if line.strip() and not line.lstrip().startswith("#")
            )
            for number, claim in claims:
                if claim != declared:
                    out.append(
                        Finding(
                            "counts",
                            plan.task.rel,
                            number,
                            f"gate_calls:claim={claim}:declared={declared}",
                        )
                    )
    title = _title_meus(plan.plan)
    meus = plan.meus
    if title is not None and meus and all(_MEU_ID.fullmatch(m) for m in meus):
        listed = {int(_meu_number(m)) for m in meus}
        if title != listed:
            line = next((h.line for h in plan.plan.headings if h.level == 1), 1)
            shown = ",".join(str(n) for n in sorted(title))
            out.append(
                Finding(
                    "counts",
                    plan.plan.rel,
                    line,
                    f"title_meus:{shown}:meus:{','.join(str(n) for n in sorted(listed))}",
                )
            )
    return out


_STATUS_CACHE: dict[tuple[str, int, int], tuple[dict[str, Any], list[str]]] = {}


def _status_data(path: Path) -> tuple[dict[str, Any], list[str]]:
    """The ``meu-status.yaml`` data (``MS`` ``model.load``) and its lines, cached by path and stamp."""
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    if key not in _STATUS_CACHE:
        data = ms_model.load(path)
        lines = _read_text(path, "meu_status").split("\n")
        _STATUS_CACHE.clear()
        _STATUS_CACHE[key] = (data, lines)
    return _STATUS_CACHE[key]


def check_registry(plan: Plan) -> list[Finding]:
    """Each MEU has a status entry for this plan and a registry row whose AC range ends at its FIC count."""
    out: list[Finding] = []
    meus = plan.meus
    if not meus:
        return out
    status_path = plan.repo / STATUS_FILE
    if not status_path.is_file():
        out.append(Finding("registry", STATUS_FILE, 0, "no_meu_status"))
    else:
        try:
            data, lines = _status_data(status_path)
        except Exception as exc:  # noqa: BLE001 - a registry that does not load is a finding, not a crash
            out.append(
                Finding(
                    "registry",
                    STATUS_FILE,
                    0,
                    f"meu_status_unreadable:{type(exc).__name__}",
                )
            )
        else:
            entries = {
                str(e.get("row_key")): e
                for e in data.get("meus", [])
                if isinstance(e, dict)
            }
            expected = f"docs/execution/plans/{plan.slug}/implementation-plan.md"
            for meu in meus:
                entry = entries.get(meu)
                if entry is None:
                    out.append(
                        Finding("registry", STATUS_FILE, 0, f"no_status_entry:{meu}")
                    )
                    continue
                if entry.get("execution_plan") != expected:
                    line = next(
                        (
                            n
                            for n, text in enumerate(lines, start=1)
                            if text == f"- row_key: {meu}"
                        ),
                        0,
                    )
                    out.append(
                        Finding(
                            "registry",
                            STATUS_FILE,
                            line,
                            f"execution_plan:{meu}:{entry.get('execution_plan')}",
                        )
                    )
    registry_path = plan.repo / REGISTRY_FILE
    if not registry_path.is_file():
        out.append(Finding("registry", REGISTRY_FILE, 0, "no_meu_registry"))
        return out
    registry_lines = _read_text(registry_path, "meu_registry").split("\n")
    counts = fic_counts(plan.plan)
    for meu in meus:
        row = next(
            (
                (n, text)
                for n, text in enumerate(registry_lines, start=1)
                if text.lstrip().startswith("|")
                and _plain(vca._split_markdown_row(text)[0]) == meu  # pyright: ignore[reportPrivateUsage]
            ),
            None,
        )
        if row is None:
            out.append(Finding("registry", REGISTRY_FILE, 0, f"no_registry_row:{meu}"))
            continue
        number, text = row
        match = re.search(_REGISTRY_RANGE.format(num=re.escape(_meu_number(meu))), text)
        fic = counts.get(meu, 0)
        if match and fic and int(match.group(1)) != fic:
            out.append(
                Finding(
                    "registry",
                    REGISTRY_FILE,
                    number,
                    f"ac_range:{meu}:registry={match.group(1)}:fic={fic}",
                )
            )
    return out


ID_CHECKS: tuple[tuple[str, Callable[[Plan], list[Finding]]], ...] = (
    ("meu_set", check_meu_set),
    ("ac_ids", check_ac_ids),
    ("source_tags", check_source_tags),
    ("depends_on", check_depends_on),
    ("named", check_named),
    ("counts", check_counts),
    ("registry", check_registry),
)


# ---- PATH_CHECKS (MEU-1069).

#: The main tree of the repository; a plan-folder script run with it as the current folder runs
#: the main tree's copy of the script (``CWD_TRACK``).
MAIN_TREE = "{{PROJECT_ROOT}}"
ANCHORS_TSV = "artifacts/anchors.tsv"
REVIEW_FILE = ".agent/context/handoffs/{slug}-plan-critical-review.md"
GIT_TIMEOUT_S = 60

_REPO_PATH = re.compile(r"[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*/?")
_FILE_SUFFIX = re.compile(r"\.[A-Za-z][A-Za-z0-9]*$")
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PLAN_SCRIPT = re.compile(
    r"^(?:\$\{?[AP]\}?/|(?:\./)?docs/execution/plans/[^/\s]+/)\S+$"
)
_OWNS_KEY = re.compile(r"^(owns|must_not_touch):\s*(.*?)\s*$")
_LIST_ITEM = re.compile(r"^\s+-\s+(.*?)\s*$")
_PREFIX_WORDS = frozenset(
    {
        "!",
        "{",
        "then",
        "do",
        "else",
        "elif",
        "if",
        "while",
        "until",
        "time",
        "exec",
        "command",
    }
)
_PYTHON_NAMES = frozenset(
    {"python", "python3", "python.exe", "python3.exe", "py", "py.exe"}
)
_PYTHON_ARG_OPTIONS = frozenset({"-X", "-W", "-Q"})
_UV_ARG_OPTIONS = frozenset(
    {
        "--with",
        "--project",
        "--python",
        "-p",
        "--directory",
        "--env-file",
        "--group",
        "--extra",
        "--package",
        "--index",
    }
)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run ``git -C <repo> <args>`` (the only process that ``PATH_CHECKS`` start)."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        timeout=GIT_TIMEOUT_S,
        check=False,
    )


def resolve_base(repo: Path, rev: str) -> str:
    """The commit id of ``rev`` in ``repo``; ``PrecheckBad("base")`` when it does not resolve."""
    if not rev or rev.startswith("-"):
        raise PrecheckBad("base")
    try:
        proc = _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PrecheckBad("base") from exc
    sha = proc.stdout.decode("ascii", "replace").strip()
    if proc.returncode != 0 or not sha:
        raise PrecheckBad("base")
    return sha


@functools.lru_cache(maxsize=4096)
def _base_has(repo: str, base: str, path: str) -> bool:
    """True when ``path`` (a file or a folder) is in the base commit (``git cat-file -e``)."""
    return (
        _git(Path(repo), "cat-file", "-e", f"{base}:{path.rstrip('/')}").returncode == 0
    )


@functools.lru_cache(maxsize=256)
def _base_text(repo: str, base: str, path: str) -> str | None:
    """The text of ``path`` in the base commit (``git show``), or None when it is absent."""
    proc = _git(Path(repo), "show", f"{base}:{path}")
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace")


def _repo_path(token: str, plan: Plan) -> str | None:
    """The repository path that a backticked token names, or None when it names no path.

    ``$P/<x>`` and ``$A/<x>`` (and ``artifacts/<x>``) are paths of the plan folder.
    """
    text = token.strip()
    for prefix, root in (
        ("$P/", plan.folder_rel),
        ("$A/", f"{plan.folder_rel}/artifacts"),
        ("artifacts/", f"{plan.folder_rel}/artifacts"),
    ):
        if text.startswith(prefix):
            text = f"{root}/{text[len(prefix) :]}"
            break
    if not _REPO_PATH.fullmatch(text) or text.startswith("-"):
        return None
    parts = text.rstrip("/").split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None
    if len(parts) > 1 and _UPPER_NAME.fullmatch(parts[0]):
        return (
            None  # ``NAME/<file>``: a folder that a named statement or a variable holds
        )
    return text if "/" in text or _FILE_SUFFIX.search(text) else None


def _name_texts(doc: Doc) -> dict[str, str]:
    """Each name of the §Named statements tables (and each alias) with its definition text."""
    out: dict[str, str] = {}
    for table in doc.tables:
        if "named statements" not in table.section.casefold():
            continue
        if not table.header or _plain(table.header[0]).casefold() != "name":
            continue
        for _line, cells in table.rows:
            if not cells:
                continue
            definition = " ".join(cells[1:])
            for name in _BACKTICKED.findall(cells[0]) or [_plain(cells[0])]:
                out.setdefault(name.strip(), definition)
            for match in _ALIAS.finditer(definition):
                for name in _BACKTICKED.findall(match.group(1)):
                    if _UPPER_NAME.fullmatch(name):
                        out.setdefault(name, definition)
    return out


@dataclass(frozen=True)
class FileRow:
    """One §Files Modified row: its line, its action and the paths and unknown names of its cell."""

    line: int
    action: str
    paths: tuple[str, ...]
    unknown: tuple[str, ...]


def _drop_remarks(text: str) -> str:
    """``text`` without its parenthesized remarks (parentheses inside backticks stay)."""
    kept: list[str] = []
    depth = 0
    in_code = False
    for char in text:
        if char == "`" and depth == 0:
            in_code = not in_code
        elif not in_code and char == "(":
            depth += 1
            continue
        elif not in_code and char == ")" and depth:
            depth -= 1
            continue
        if depth == 0:
            kept.append(char)
    return "".join(kept)


def _is_repo_path(plan: Plan, path: str) -> bool:
    """A path with a folder part is a repository path; a bare file name is one only when the
    base holds it at the repository root (else it names a file whose folder the cell omits)."""
    if "/" in path.rstrip("/"):
        return True
    return bool(plan.base) and _base_has(str(plan.repo), str(plan.base), path)


def files_modified(plan: Plan) -> list[FileRow]:
    """The §Files Modified rows of the plan, each File cell expanded by ``NAME_EXPAND``
    (one level deep, parenthesized remarks of a definition left out)."""
    names = _name_texts(plan.plan)
    out: list[FileRow] = []
    for table in plan.plan.tables:
        if "files modified" not in f"{table.heading}\n{table.section}".casefold():
            continue
        file_col, action_col = table.column("file", "path"), table.column("action")
        if file_col < 0 or action_col < 0:
            continue
        for line, cells in table.rows:
            if len(cells) <= max(file_col, action_col):
                continue
            words = _plain(cells[action_col]).casefold().split()
            action = words[0] if words else ""
            action = (
                "new"
                if action.startswith("new")
                else "modify"
                if action.startswith("modif")
                else action
            )
            paths: list[str] = []
            unknown: list[str] = []
            for token in _BACKTICKED.findall(cells[file_col]):
                token = token.strip()
                if _UPPER_NAME.fullmatch(token):
                    if token not in names:
                        unknown.append(token)
                        continue
                    for inner in _BACKTICKED.findall(_drop_remarks(names[token])):
                        path = (
                            None
                            if _UPPER_NAME.fullmatch(inner)
                            else _repo_path(inner, plan)
                        )
                        # A definition may name a file without its folder; only the
                        # expanded paths need the base test. An explicit File-cell path
                        # always stays, so a missing root file is a finding (R1-F4).
                        if path and _is_repo_path(plan, path):
                            paths.append(path)
                    continue
                path = _repo_path(token, plan)
                if path:
                    paths.append(path)
            out.append(
                FileRow(
                    line,
                    action,
                    tuple(dict.fromkeys(paths)),
                    tuple(dict.fromkeys(unknown)),
                )
            )
    return out


def _need_base(plan: Plan) -> str:
    if not plan.base:
        raise PrecheckBad("base")
    return plan.base


def check_paths(plan: Plan) -> list[Finding]:
    """Each ``new`` path is absent at the base and each ``modify`` path is present there."""
    base = _need_base(plan)
    out: list[Finding] = []
    for row in files_modified(plan):
        for name in row.unknown:
            out.append(
                Finding("paths", plan.plan.rel, row.line, f"unknown_name:{name}")
            )
        for path in row.paths:
            if row.action not in {"new", "modify"}:
                continue
            present = _base_has(str(plan.repo), base, path)
            if row.action == "new" and present:
                out.append(
                    Finding("paths", plan.plan.rel, row.line, f"new_present:{path}")
                )
            elif row.action == "modify" and not present:
                out.append(
                    Finding("paths", plan.plan.rel, row.line, f"modify_absent:{path}")
                )
    return out


def task_owns(doc: Doc) -> tuple[list[str], list[str]] | None:
    """The ``owns`` and ``must_not_touch`` lists of task.md, or None when it has no ``owns`` key."""
    lists: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in doc.lines:
        key = _OWNS_KEY.match(line)
        if key:
            current = lists.setdefault(key.group(1), [])
            inline = key.group(2)
            if inline.startswith("[") and inline.endswith("]"):
                current.extend(
                    i.strip().strip("'\"") for i in inline[1:-1].split(",") if i.strip()
                )
                current = None
            continue
        item = _LIST_ITEM.match(line)
        if item and current is not None:
            value = item.group(1).split(" #", 1)[0].strip().strip("'\"")
            if value:
                current.append(value)
            continue
        if line.strip() and not line.startswith((" ", "\t")):
            current = None
    if "owns" not in lists:
        return None
    return lists["owns"], lists.get("must_not_touch", [])


def _under(path: str, entry: str) -> bool:
    """True when ``path`` is the entry or lies under the entry's folder."""
    folder = entry.rstrip("/")
    return path.rstrip("/") == folder or path.startswith(folder + "/")


def check_owns_cover(plan: Plan) -> list[Finding]:
    """Each §Files Modified path is under an ``owns`` entry and under no ``must_not_touch`` entry."""
    _need_base(plan)
    rows = [row for row in files_modified(plan) if row.paths]
    if not rows:
        return []
    lists = task_owns(plan.task)
    if lists is None:
        return [Finding("owns_cover", plan.task.rel, 0, "no_owns")]
    owns, frozen = lists
    out: list[Finding] = []
    for row in rows:
        for path in row.paths:
            if any(_under(path, entry) for entry in frozen):
                out.append(
                    Finding(
                        "owns_cover", plan.plan.rel, row.line, f"must_not_touch:{path}"
                    )
                )
            if not any(_under(path, entry) for entry in owns):
                out.append(
                    Finding("owns_cover", plan.plan.rel, row.line, f"not_owned:{path}")
                )
    return out


def check_anchors(plan: Plan) -> list[Finding]:
    """Each ``<file><TAB><text>`` line of ``artifacts/anchors.tsv`` matches one line at the base."""
    base = _need_base(plan)
    path = plan.folder / ANCHORS_TSV
    if not path.is_file():
        return []
    rel = f"{plan.folder_rel}/{ANCHORS_TSV}"
    out: list[Finding] = []
    for number, line in enumerate(_read_text(path, "anchors").split("\n"), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        file, tab, text = line.partition("\t")
        text = text.strip("\t")
        if not tab or not file.strip() or not text:
            out.append(Finding("anchors", rel, number, "bad_line"))
            continue
        content = _base_text(str(plan.repo), base, file.strip())
        if content is None:
            out.append(Finding("anchors", rel, number, f"missing_file:{file.strip()}"))
            continue
        count = sum(1 for base_line in content.split("\n") if text in base_line)
        if count != 1:
            out.append(
                Finding(
                    "anchors", rel, number, f"count={count}:{file.strip()}:{text[:60]}"
                )
            )
    return out


def _shell_parts(text: str) -> list[str]:
    """Split a command line into command texts and the operators ``( ) && || ; | &`` (quote aware)."""
    parts: list[str] = []
    buffer: list[str] = []
    quote = ""
    depth = 0
    index = 0

    def flush() -> None:
        word = "".join(buffer).strip()
        if word:
            parts.append(word)
        buffer.clear()

    while index < len(text):
        char = text[index]
        pair = text[index : index + 2]
        if quote:
            buffer.append(char)
            if char == quote:
                quote = ""
            elif char == "\\" and quote == '"' and index + 1 < len(text):
                buffer.append(text[index + 1])
                index += 1
        elif char in "'\"":
            quote = char
            buffer.append(char)
        elif char == "\\" and index + 1 < len(text):
            buffer.append(pair)
            index += 1
        elif pair == "$(":
            depth += 1
            buffer.append(pair)
            index += 1
        elif depth:
            buffer.append(char)
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
        elif pair in {"&&", "||"}:
            flush()
            parts.append(pair)
            index += 1
        elif char in ";|&\n" and not (char == "&" and buffer and buffer[-1] in "<>"):
            if char == "&" and index + 1 < len(text) and text[index + 1] == ">":
                buffer.append(char)
            else:
                flush()
                parts.append(";" if char in "&\n" else char)
        elif char == "(" and not "".join(buffer).strip():
            flush()
            parts.append("(")
        elif char == ")":
            flush()
            parts.append(")")
        else:
            buffer.append(char)
        index += 1
    flush()
    return parts


def _words(command: str) -> list[str]:
    """The words of one command (quotes removed, backslashes kept)."""
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return command.split()


def _norm_dir(path: str) -> str:
    text = path.strip().replace("\\", "/").rstrip("/").casefold()
    if re.fullmatch(r"/[a-z]/.*", text):
        text = f"{text[1]}:{text[2:]}"
    return text


def _skip_options(words: list[str], start: int, with_arg: frozenset[str]) -> int:
    """The index of the first word at or after ``start`` that is not an option (or its value)."""
    index = start
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in with_arg else 1
    return index


def _script_of(words: list[str]) -> str | None:
    """The script that a ``bash``, ``python`` or ``uv run ... python`` command runs, else None."""
    if not words:
        return None
    head = words[0].replace("\\", "/")
    name = head.rsplit("/", 1)[-1].casefold()
    if name in {"bash", "sh", "bash.exe", "sh.exe"}:
        index = _skip_options(words, 1, frozenset({"-c", "-o"}))
        return (
            words[index] if index < len(words) and "-c" not in words[1:index] else None
        )
    if name == "uv" and len(words) > 1 and words[1] == "run":
        index = _skip_options(words, 2, _UV_ARG_OPTIONS)
        return _script_of(words[index:]) if index < len(words) else None
    if name in _PYTHON_NAMES:
        index = _skip_options(words, 1, _PYTHON_ARG_OPTIONS)
        if any(word in {"-m", "-c"} for word in words[1:index]):
            return None
        return words[index] if index < len(words) else None
    return None


def main_tree_scripts(command: str) -> list[str]:
    """The plan-folder scripts that ``command`` runs with ``{{PROJECT_ROOT}}`` as its current folder."""
    found: list[str] = []
    folders: list[str | None] = [None]
    written: set[str] = set()
    for part in _shell_parts(command):
        if part == "(":
            folders.append(folders[-1])
            continue
        if part == ")":
            if len(folders) > 1:
                folders.pop()
            continue
        if part in {"&&", "||", ";", "|"}:
            continue
        words = _words(part)
        while words and (words[0] in _PREFIX_WORDS or _ASSIGNMENT.match(words[0])):
            words = words[1:]
        if words[:2] == ["rtk", "proxy"]:
            words = words[2:]
        if not words:
            continue
        if words[0] == "cd":
            folders[-1] = _norm_dir(words[1]) if len(words) > 1 else None
            continue
        if words[:2] == ["git", "show"] and any(w.startswith("HEAD:") for w in words):
            for index, word in enumerate(words):
                if word == ">" and index + 1 < len(words):
                    written.add(words[index + 1])
                elif (
                    word.startswith(">") and not word.startswith(">&") and len(word) > 1
                ):
                    written.add(word[1:])
            continue
        script = _script_of(words)
        if (
            script
            and _PLAN_SCRIPT.match(script)
            and script not in written
            and folders[-1] == _norm_dir(MAIN_TREE)
        ):
            found.append(script)
    return found


def check_head_copy(plan: Plan) -> list[Finding]:
    """By ``CWD_TRACK``, no task-table cell runs a plan-folder script from the main tree."""
    _need_base(plan)
    out: list[Finding] = []
    for line, row_id, cells, _table in task_rows(plan.task):
        for cell in cells[1:]:
            for command in _BACKTICKED.findall(cell.replace("\\|", "|")):
                for script in main_tree_scripts(command):
                    out.append(
                        Finding(
                            "head_copy",
                            plan.task.rel,
                            line,
                            f"main_tree_script:{row_id}:{script}",
                        )
                    )
    return out


def check_line_endings(plan: Plan) -> list[Finding]:
    """A CR byte in a text file of the plan folder or in its plan-critical-review file."""
    _need_base(plan)
    files = sorted(p for p in plan.folder.rglob("*") if p.is_file())
    review = plan.repo / REVIEW_FILE.format(slug=plan.slug)
    if review.is_file():
        files.append(review)
    out: list[Finding] = []
    for path in files:
        data = path.read_bytes()
        if b"\x00" in data:
            continue
        index = data.find(b"\r")
        if index >= 0:
            out.append(
                Finding(
                    "line_endings",
                    _rel(path, plan.repo),
                    data.count(b"\n", 0, index) + 1,
                    "cr",
                )
            )
    return out


def check_deferred(plan: Plan) -> list[Finding]:
    """Each MEU of a §Out of Scope "Deferred-to MEU" cell has a ``meu-status.yaml`` entry."""
    _need_base(plan)
    cited: list[tuple[int, str]] = []
    for table in plan.plan.tables:
        if "out of scope" not in f"{table.heading}\n{table.section}".casefold():
            continue
        column = table.column("deferred")
        if column < 0:
            continue
        for line, cells in table.rows:
            if column < len(cells):
                cited.extend((line, f"MEU-{n}") for n in _MEU_ID.findall(cells[column]))
    status_path = plan.repo / STATUS_FILE
    if not cited or not status_path.is_file():
        return []
    data, _lines = _status_data(status_path)
    known = {str(e.get("row_key")) for e in data.get("meus", []) if isinstance(e, dict)}
    return [
        Finding("deferred", plan.plan.rel, line, f"no_status_entry:{meu}")
        for line, meu in cited
        if meu not in known
    ]


PATH_CHECKS: tuple[tuple[str, Callable[[Plan], list[Finding]]], ...] = (
    ("paths", check_paths),
    ("owns_cover", check_owns_cover),
    ("anchors", check_anchors),
    ("head_copy", check_head_copy),
    ("line_endings", check_line_endings),
    ("deferred", check_deferred),
)


# ---- The run.


def load_plan(folder: Path, repo: Path) -> Plan:
    """Read both plan files of ``folder``; ``PrecheckBad`` when the folder or a file is unreadable."""
    if not folder.is_dir():
        raise PrecheckBad("plan:folder")
    texts: dict[str, str] = {}
    for name in (PLAN_FILE, TASK_FILE):
        path = folder / name
        if not path.is_file():
            raise PrecheckBad(f"plan:{name}")
        texts[name] = _read_text(path, f"plan:{name}")
    folder_rel = _rel(folder, repo)
    return Plan(
        folder=folder,
        repo=repo,
        slug=folder.resolve().name,
        folder_rel=folder_rel,
        plan=parse_doc(texts[PLAN_FILE], f"{folder_rel}/{PLAN_FILE}"),
        task=parse_doc(texts[TASK_FILE], f"{folder_rel}/{TASK_FILE}"),
    )


def run_checks(
    plan: Plan, checks: Iterable[tuple[str, Callable[[Plan], list[Finding]]]]
) -> list[Finding]:
    """Run each check; an exception inside one check is its ``internal:<type>`` finding."""
    findings: list[Finding] = []
    for name, check in checks:
        try:
            findings.extend(check(plan))
        except Exception as exc:  # noqa: BLE001 - ADVISORY: one broken check never stops the others
            findings.append(
                Finding(name, plan.plan.rel, 0, f"internal:{type(exc).__name__}")
            )
    return sorted(set(findings))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plan_precheck.py", description=(__doc__ or "").split("\n", 1)[0]
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    check = verbs.add_parser("check", help="check one plan folder")
    check.add_argument(
        "--plan", required=True, help="the plan folder (both plan files)"
    )
    check.add_argument(
        "--base", default=None, help="the base revision for the path checks"
    )
    check.add_argument(
        "--repo",
        default=None,
        help="the repository folder (default: the current folder)",
    )
    check.add_argument(
        "--json", action="store_true", help="print one plan-precheck/1 object"
    )
    check.add_argument(
        "--strict", action="store_true", help="exit 1 when there is a finding"
    )
    return parser


def _resolve_inputs(args: argparse.Namespace) -> tuple[Path, Path]:
    """The repository and plan folders of the arguments; ``PrecheckBad`` when one is unusable."""
    repo = Path(args.repo) if args.repo else Path.cwd()
    if not repo.is_dir():
        raise PrecheckBad("repo")
    folder = Path(args.plan)
    if not folder.is_absolute() and not folder.exists() and (repo / folder).exists():
        folder = repo / folder
    return repo.resolve(), folder


def check_command(args: argparse.Namespace) -> int:
    """The ``check`` verb: print the findings (or the JSON object) and return the exit code."""
    try:
        repo, folder = _resolve_inputs(args)
        plan = load_plan(folder, repo)
        if args.base is not None:
            plan.base = resolve_base(repo, args.base)
    except PrecheckBad as bad:
        print(f"precheck_bad:{bad.why}")
        return 2
    checks = ID_CHECKS + PATH_CHECKS if plan.base else ID_CHECKS
    findings = run_checks(plan, checks)
    if args.json:
        payload = {
            "schema": SCHEMA,
            "findings": [
                {"check": f.check, "file": f.file, "line": f.line, "detail": f.detail}
                for f in findings
            ],
            "n": len(findings),
        }
        print(json.dumps(payload, ensure_ascii=True))
    else:
        if not plan.base:
            print("precheck_skip:paths:no_base")
        for finding in findings:
            print(finding.text())
        print("precheck_ok" if not findings else f"precheck_findings n={len(findings)}")
    return 1 if args.strict and findings else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point: parse the arguments (exit 2 on a usage error) and run the verb."""
    stream = sys.stdout
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(errors="backslashreplace")
    args = _build_parser().parse_args(argv)
    return check_command(args)


if __name__ == "__main__":
    sys.exit(main())
