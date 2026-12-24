#!/usr/bin/env python3
"""validate_closeout_artifacts.py -- structural gates for the closeout artifact set.

Five checks, selected by which arguments are supplied:

  --handoff H --plan P                     handoff/plan binding, AC table, [B] rows
  --handoff H --plan P --ac-coverage-only   only: every plan AC-ID appears in the handoff
  --handoff H --handoff-structure-only      only: handoff structure, no plan needed
  --review F --review-state-only ...        parse the rolling review file -> state receipt
  --review F --review-state-receipt J ...   approval decided from the receipt on disk
  --reflection F --reflection-template T --reflection-schema S
  --reflection F ... --decision-source P [--decision-source H] [--decision-issue ID]
                                            plus: every decision recorded in the plan,
                                            handoff or issue is stated in full, and the
                                            reflection's Decisions Log holds no template example
  --stage S ... --ledger-db STORE           plus: each Decision Log entry with a ledger_id
                                            agrees with its record in the decision ledger

Exit codes, and the first line of output always names which:

  0  ``OK:``           the check passed
  1  ``REFUSE:``       the check ran and says no
  2  ``USAGE:``        the invocation is wrong
  3  ``FAIL-CLOSED:``  the check could not run

3 is distinct from 1 on purpose, everywhere, without exception. Collapsing them is
how a repo comes to believe an unrun check passed: a missing file, an unreadable
artifact and an absent dependency all produce "no findings", and "no findings"
reads as approval. The caller must be able to tell "the gate said no" from "the
gate never spoke" (V5).

Run ``--selftest`` to prove every refusal above can actually fire. A gate that
cannot fail is not a gate, and the only evidence that this one can is a case that
makes it.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
import re
import subprocess
import sys
import textwrap
import tempfile
import base64
import binascii
import unicodedata
from collections.abc import Collection, Sequence
from contextlib import redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, NamedTuple, cast

if __package__ == "tools":
    # PENDING_SETS stays importable here as the legacy sets: the stage tests read it.
    from tools.completion_preflight import (
        FORMAT_C5,
        PENDING_SETS,
        REFLECTION_V2,
        REFLECTION_V3,
        STAGE_GATE,
        STAGE_STATUS,
        STAGES,
        CloseoutFormatError,
        closeout_format,
        pending_set_for,
        reflection_version,
    )
    from tools.completion_preflight import check_plan_review as check_plan_review
    from tools.completion_preflight import screen_paths
    from tools.durable_evidence import blocked_evidence_problems, evidence_problems
else:
    from completion_preflight import (
        FORMAT_C5,
        PENDING_SETS,
        REFLECTION_V2,
        REFLECTION_V3,
        STAGE_GATE,
        STAGE_STATUS,
        STAGES,
        CloseoutFormatError,
        closeout_format,
        pending_set_for,
        reflection_version,
    )
    from completion_preflight import check_plan_review as check_plan_review
    from completion_preflight import screen_paths
    from durable_evidence import blocked_evidence_problems, evidence_problems

SCHEMA_VERSION = "closeout-review-state.v1"

#: THE ONE ALLOWLIST for the review-state receipt. ``write_state`` and ``read_state``
#: both use this tuple and nothing else may. A write path and a read path maintained
#: separately drift, and the drift is silent in the worst direction: the write
#: succeeds, every later read refuses the file it just wrote, and the state is
#: unrecoverable without hand-editing. Adding a field means adding it HERE, once.
#: (V42 -- the originating repo bricked a live review loop exactly this way.)
STATE_KEYS = (
    "schema_version",
    "review_path",
    "review_digest",
    "review_mode",
    "target_plan",
    "verdict",
    "rounds",
    "max_rounds",
    "open_findings",
)

REVIEW_MODES = ("plan", "execution", "discovery", "handoff", "multi-handoff")

AC_ID = re.compile(r"\bAC-(\d+)\b")
RECHECK_HEADING = re.compile(r"^##\s+Recheck\b", re.MULTILINE)
TABLE_ROW = re.compile(r"^\|(?!\s*[-: ]+\|)(.+)\|\s*$", re.MULTILINE)
PLAN_SLUG = re.compile(r"(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*)")
# A placeholder token, not a value. Any of these in a cell means the template was
# copied and not filled -- which passes every "is the section present" check.
PLACEHOLDER = re.compile(r"\{[A-Za-z0-9_|\\ .-]+\}|TBD|TODO|XXX|<[a-z-]+>")
# The specific unfilled markers REFLECTION-TEMPLATE.md ships. A copied-not-filled
# reflection has every required heading and every required schema field, so section
# and field checks both pass on it -- these strings are the only thing that tells a
# filled reflection from a fresh copy of the form.
UNFILLED = (
    "_Answer here_",
    "_Practice that worked well_",
    "_Ceremony without payoff_",
    "_Gap that caused problems_",
    "RULE-1: {description}",
    "{conversation-id}",
    "| ___ |",
)
# One field name at indent 2 inside the schema's `fields:` block.
SCHEMA_FIELD = re.compile(r"^  ([a-z_][a-z0-9_]*):\s*$")
YAML_FENCE = re.compile(r"```ya?ml\n(.*?)```", re.DOTALL)
RULE_LINE = re.compile(r"^RULE-\d+:\s*(\S.*)$", re.MULTILINE)

# ------------------------------------------------------ reflection v3 (MEU-982)
#
# A reflection's frontmatter ``template_version`` picks its contract: ``"3.0"`` is
# V3_CONTRACT, ``"2.0"`` or no key is v2 (the old reflections have no key), any other
# value is refused. The v3 template drops the self-scored Rule Adherence and adds a
# script-written facts block, fourteen session questions and a residue ledger.

#: The markers that a v3 reflection template holds. A v2 template keeps the framework
#: rule: its own headings are the contract, so no marker list is imposed on it.
REFLECTION_V3_TEMPLATE_MARKERS = (
    "Session Facts",
    "Friction Log",
    "Session Questions",
    "Pattern Extraction",
    "Next Session Design Rules",
    "Efficiency Metrics",
    "Residue Ledger",
    "Instruction Coverage",
)
#: The headings of the v2 template (6 ``##`` + 9 ``###``). They are held here, not read
#: from the template, so a v2 reflection keeps its contract when the template is v3.
V2_HEADINGS = (
    "## Execution Trace",
    "### Friction Log",
    "### Quality Signal Log",
    "### Workflow Signal Log",
    "### Decisions Log",
    "## Pattern Extraction",
    "### Patterns to KEEP",
    "### Patterns to DROP",
    "### Patterns to ADD",
    "### Calibration Adjustment",
    "## Next Session Design Rules",
    "## Next Day Outline",
    "## Efficiency Metrics",
    "### Rules Sampled for Adherence Check",
    "## Instruction Coverage",
)
#: V3_CONTRACT: the headings of a v3 reflection, each on a line of its own.
V3_HEADINGS = (
    "## Session Facts",
    "### Friction Log",
    "### Quality Signal Log",
    "### Workflow Signal Log",
    "### Session Questions",
    "### Decisions Log",
    "## Pattern Extraction",
    "## Next Session Design Rules",
    "## Efficiency Metrics",
    "## Residue Ledger",
    "## Instruction Coverage",
)
#: V3_QUESTIONS: the titles of the 14 session questions, in order.
V3_QUESTIONS = (
    "Residue ledger after cleanup",
    "Time with units, by bucket",
    "Gate record filled from `gate.json`",
    "Parallel or targeted runs",
    "Per review finding",
    "Changes after approval",
    "Other lanes",
    "Secrets",
    "Synthetic vs real evidence",
    "Human interaction",
    "Rule destination and supersession",
    "New harness conflicts only",
    "Overturned explanations",
    "Falsifiable check",
)
#: RULE_FIELDS: the lines of a v3 RULE-n block after its ``RULE-n:`` line.
RULE_FIELDS = ("SOURCE", "EXAMPLE", "DESTINATION", "SUPERSEDES")
RULE_DESTINATION_RE = re.compile(
    r"^(?:AGENTS\.md|GUARDRAILS\.md|TASK-TEMPLATE\.md|PLAN-TEMPLATE\.md"
    r"|reflection TEMPLATE\.md|memory|none|(?:workflow|skill|tool) \S+|KI \S+)$"
)
RULE_SUPERSEDES_RE = re.compile(r"^(?:none|\S+\.md#RULE-\d+)$")
RULE_FENCE_RE = re.compile(r"^```[^\n]*\n(?P<body>.*?)^```", re.MULTILINE | re.DOTALL)
QUESTION_START_RE = re.compile(r"^\s*\d+\.\s+\*\*")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
#: The Outcome row of the facts block: ``| Outcome | <outcome> (cutoff=<row> ...) |``.
FACTS_OUTCOME_RE = re.compile(
    r"^\| Outcome \| (?P<outcome>.+?) \(cutoff=(?P<cutoff>[^ )]+)", re.MULTILINE
)
#: ``session:`` of the Instruction Coverage block, as a block mapping or a flow mapping.
#: Read with a pattern, not a YAML parser, for the reason ``frontmatter`` gives.
SESSION_BLOCK_RE = re.compile(r"^session:[ \t]*\n(?P<body>(?:[ \t]+[^\n]*\n?|[ \t]*\n)*)", re.MULTILINE)
SESSION_FLOW_RE = re.compile(r"^session:[ \t]*\{(?P<body>[^}\n]*)\}", re.MULTILINE)


class Refuse(Exception):
    """The check ran and the answer is no."""


class FailClosed(Exception):
    """The check could not run. Never report this as a pass."""


class Usage(Exception):
    """The invocation is wrong."""


# --------------------------------------------------------------------------- io


def read_text(path: str, label: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FailClosed(
            f"{label} not found at {path}. This is not a pass: the check had nothing "
            f"to read, so it proved nothing about the artifact."
        )
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise FailClosed(f"{label} at {path} could not be read: {exc}")
    except UnicodeDecodeError as exc:
        raise FailClosed(
            f"{label} at {path} is not UTF-8 ({exc}). Refusing to guess an encoding: "
            f"a mis-decoded artifact fails structural checks for reasons that look "
            f"like content problems."
        )
    if not text.strip():
        raise Refuse(f"{label} at {path} is empty. An empty artifact is not a closeout.")
    return text


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def frontmatter(text: str, label: str) -> dict:
    """Parse leading ``---`` YAML frontmatter as flat ``key: value`` pairs.

    Deliberately not a YAML parser. The artifact templates all use flat scalar
    frontmatter, and a real YAML dependency would make this tool fail closed on
    machines that have every artifact but not PyYAML -- trading a check that
    works for one that is merely more general.
    """
    if not text.startswith("---"):
        raise Refuse(
            f"{label} has no YAML frontmatter. The frontmatter carries the fields "
            f"every other check reads (plan_source, review_mode, verdict); without "
            f"it there is nothing to bind the artifact to its target."
        )
    end = text.find("\n---", 3)
    if end == -1:
        raise Refuse(f"{label} has an unterminated frontmatter block (no closing ---).")
    out: dict[str, str] = {}
    for line in text[3:end].splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def table_cells(text: str, heading: str) -> list[list[str]]:
    """Rows of the first markdown table under ``heading``, as lists of cell strings."""
    return table_with_header(text, heading)[1]


CELL_SPLIT = re.compile(r"(?<!\\)\|")


def split_cells(row: str) -> list[str]:
    r"""Split a table row on *unescaped* pipes, then unescape the rest.

    ``str.split("|")`` was wrong for the tables this tool actually reads. Markdown needs
    a pipe inside a cell written ``\|``, and REVIEW-TEMPLATE's own placeholder rows are
    full of them: ``{Critical\|High\|Medium\|Low}``, ``{yes\|no}``,
    ``{open\|fixed\|accepted_risk}``. Splitting naively turned one such row into eleven
    cells against a seven-cell header, and every column located by position then pointed
    at the wrong cell -- silently, because a longer row raises nothing.
    """
    return [c.replace("\\|", "|") for c in CELL_SPLIT.split(row)]


def column_index(header: list[str], label: str) -> int | None:
    """Position of the column named ``label``, or ``None``.

    One helper for every column lookup, because the alternative -- each caller
    normalising the header its own way -- is how one check finds the ``**Status**``
    column and the next one does not.
    """
    for i, cell in enumerate(header):
        if cell.strip().strip("*`").lower() == label:
            return i
    return None


def table_with_header(text: str, heading: str) -> tuple[list[str], list[list[str]]]:
    """``(header cells, data rows)`` of the first markdown table under ``heading``.

    Callers that locate a column by label need the header; callers that only count
    rows use :func:`table_cells`. Same scan either way, so the two cannot disagree
    about which table they are reading.
    """
    idx = text.find(heading)
    if idx == -1:
        return [], []
    # Stop at the next same-or-higher-level heading so a later table is not read as
    # this section's -- the single most common way a "section present" check passes
    # while pointing at the wrong table.
    level = len(heading) - len(heading.lstrip("#"))
    stop = re.search(rf"^#{{1,{max(level, 1)}}}\s", text[idx + len(heading):], re.MULTILINE)
    body = text[idx + len(heading):]
    if stop:
        body = body[: stop.start()]
    rows = []
    for match in TABLE_ROW.finditer(body):
        cells = [c.strip() for c in split_cells(match.group(1))]
        if cells and not all(re.fullmatch(r"[-: ]*", c) for c in cells):
            rows.append(cells)
    if not rows:
        return [], []
    return rows[0], rows[1:]  # header, then the data rows


# ------------------------------------------------------------------- receipt io


def write_state(path: str, state: dict) -> None:
    payload = {k: state[k] for k in STATE_KEYS}
    p = Path(path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    except OSError as exc:
        raise FailClosed(
            f"could not write the review-state receipt to {path}: {exc}. The next "
            f"stage reads approval from this file, so a failed write must not look "
            f"like a passing check."
        )


def read_state(path: str) -> dict:
    raw = read_text(path, "review-state receipt")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise FailClosed(f"review-state receipt at {path} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        raise FailClosed(f"review-state receipt at {path} is not a JSON object.")
    missing = [k for k in STATE_KEYS if k not in data]
    if missing:
        raise FailClosed(
            f"review-state receipt at {path} is missing {', '.join(missing)}. It was "
            f"probably written by a different version of this tool; re-run the "
            f"--review-state-only stage rather than editing the receipt."
        )
    if data["schema_version"] != SCHEMA_VERSION:
        raise FailClosed(
            f"review-state receipt at {path} is {data['schema_version']!r}, this tool "
            f"writes {SCHEMA_VERSION!r}. Re-run the --review-state-only stage."
        )
    return data


# ---------------------------------------------------------------- handoff check


def plan_slug(plan_path: str) -> str:
    """The ``{date}-{project-slug}`` directory that identifies one plan.

    The slug, not the filename. Every plan is called ``implementation-plan.md``, so
    a handoff that merely mentions that filename is bound to no particular plan --
    which is the defect this whole check exists for.
    """
    parts = Path(plan_path).as_posix().split("/")
    for part in reversed(parts[:-1] if parts[-1].endswith(".md") else parts):
        match = PLAN_SLUG.fullmatch(part)
        if match:
            return match.group(1)
    raise Usage(
        f"cannot derive a plan slug from {plan_path!r}. Expected a path under "
        f"docs/execution/plans/{{YYYY-MM-DD}}-{{project-slug}}/."
    )


def check_handoff_binding(handoff_text: str, handoff_path: str, plan_path: str) -> list[str]:
    slug = plan_slug(plan_path)
    fm = frontmatter(handoff_text, f"handoff {handoff_path}")
    source = fm.get("plan_source", "")
    notes = []
    if not source:
        raise Refuse(
            f"handoff {handoff_path} has no plan_source in its frontmatter, so it is "
            f"not bound to any plan."
        )
    if slug not in source:
        raise Refuse(
            f"handoff {handoff_path} declares plan_source {source!r}, which does not "
            f"name the plan under review ({slug}). Every plan file is called "
            f"implementation-plan.md; matching the filename is not matching the plan, "
            f"and a handoff bound to the wrong plan passes every other check here."
        )
    if PLACEHOLDER.search(source):
        raise Refuse(
            f"handoff {handoff_path} plan_source is still a template placeholder "
            f"({source!r}). The field is present, which is why this needs its own "
            f"check rather than a presence test."
        )
    notes.append(f"plan_source binds to {slug}")
    return notes


def check_blocked_rows(text: str, path: str) -> list[str]:
    """Every ``[B]`` row needs a linked follow-up and row-bound evidence.

    ``[B]`` is the one status that closes a row without the work being done, so it
    is the only status worth a machine check: an unlinked ``[B]`` is indistinguishable
    from abandonment, and reads as completion in every tally.
    """
    blocked = [line for line in text.splitlines() if "[B]" in line and line.lstrip().startswith("|")]
    if not blocked:
        return ["no [B] rows"]
    bad = []
    for line in blocked:
        # The row's own AC-N identifier is stripped first. It matches every
        # ticket-shaped pattern below, so without this every [B] row on an AC table
        # would look like it cited a follow-up -- the check would be structurally
        # incapable of failing on exactly the table it was written for.
        row_id = split_cells(line.strip().strip("|"))[0].strip("`* ")
        problems = blocked_evidence_problems(line, row_id, text, Path(path))
        bad.extend(f"{row_id}: {problem}" for problem in problems)
    if bad:
        raise Refuse(
            f"Invalid [B] evidence in {path}:\n  " + "\n  ".join(bad)
        )
    return [f"{len(blocked)} [B] row(s), all with linked follow-up and blocker evidence"]


def check_ac_coverage(handoff_text: str, handoff_path: str, plan_text: str, plan_path: str) -> list[str]:
    plan_acs = {m.group(0) for m in AC_ID.finditer(plan_text)}
    if not plan_acs:
        raise Refuse(
            f"plan {plan_path} declares no AC-N identifiers. Coverage of an empty AC "
            f"set is vacuously complete, so this is refused rather than passed (V5)."
        )
    handoff_acs = {m.group(0) for m in AC_ID.finditer(handoff_text)}
    missing = sorted(plan_acs - handoff_acs, key=lambda s: int(s.split("-")[1]))
    if missing:
        raise Refuse(
            f"{len(missing)} plan AC(s) never appear in handoff {handoff_path}: "
            f"{', '.join(missing)}. A silently dropped AC is a blocker, not a "
            f"deferral (HANDOFF-TEMPLATE control C4) -- list it with a non-done "
            f"status instead of omitting it."
        )
    return [f"all {len(plan_acs)} plan AC(s) present in the handoff"]


def check_handoff_structure(text: str, path: str) -> list[str]:
    required = ["## Acceptance Criteria", "## Decision Log", "## Evidence"]
    absent = [h for h in required if h not in text]
    if absent:
        raise Refuse(
            f"handoff {path} is missing required section(s): {', '.join(absent)}."
        )
    # HDP-10: the section attests in a form the closeout reads, or not at all.
    decisions = handoff_decision_log(text, path)
    rows = table_cells(text, "## Acceptance Criteria")
    if not rows:
        raise Refuse(
            f"handoff {path} has an '## Acceptance Criteria' heading but no table "
            f"rows under it. The heading is what a presence check sees; the rows are "
            f"what a reviewer needs."
        )
    problems = evidence_problems(text)
    if problems:
        raise Refuse(f"handoff {path}: " + "; ".join(problems))
    return [
        f"required sections present; {len(rows)} AC row(s); "
        f"{len(decisions)} decision(s) logged; durable evidence present"
    ]


# ----------------------------------------------------------------- review check


def parse_review(text: str, path: str) -> dict:
    fm = frontmatter(text, f"review {path}")
    mode = fm.get("review_mode", "")
    verdict = fm.get("verdict", "")
    target = fm.get("target_plan", "")
    rounds = 1 + len(RECHECK_HEADING.findall(text))
    header, rows = table_with_header(text, "## Findings")
    blocking_col = column_index(header, "blocking")
    # The status is read from the column that says Status, not from wherever the row
    # happens to end. This used to scan ``cells[-2:]``, which is wrong in both
    # directions and worse in one:
    #
    #   * REVIEW-TEMPLATE's Findings table ends `... | Recommendation | Status |`, so
    #     the scan also read Recommendation -- a fix reading "open a follow-up issue"
    #     counted a *fixed* row as open, and the reviewer's remedy for that is to write
    #     vaguer recommendations.
    #   * Append one column (Owner, Round, Verified-by -- all things reviewers add) and
    #     Status moves out of the last two cells entirely. Every row then reads as not
    #     open, `open_findings` is 0, and an `approved` verdict sitting on top of open
    #     blocking findings passes the gate. A false approval is the failure this whole
    #     stage exists to prevent, and it arrived via a table edit nobody would think
    #     to re-verify.
    status_col = column_index(header, "status")
    if rows and status_col is None:
        raise Refuse(
            f"review {path} has a '## Findings' table with {len(rows)} row(s) but no "
            f"'Status' column, so no row's state can be determined. Refusing rather "
            f"than reading the last cell and hoping: guessing the column is how an open "
            f"blocking finding becomes invisible to the approval gate. Use the "
            f"REVIEW-TEMPLATE header, which names Status explicitly."
        )
    open_findings = 0
    for n, cells in enumerate(rows, 1):
        if len(cells) != len(header):
            raise Refuse(
                f"review {path}: Findings row {n} has {len(cells)} cell(s) but the "
                f"header has {len(header)}. Positional column lookup is meaningless on "
                f"a ragged row, and the failure is silent in the dangerous direction -- "
                f"an extra cell shifts Status out from under the reader and the row "
                f"stops counting as open. The usual cause is an unescaped pipe inside a "
                f"cell: write it as a backslash-pipe, the way REVIEW-TEMPLATE does."
            )
        status = cells[status_col]
        if status.strip() and not re.search(r"\bopen\b", status, re.IGNORECASE):
            continue
        # Falling through on an empty or absent Status cell is deliberate, and matches
        # the Blocking column's rule below: a row that does not say it is closed has
        # not been shown to be closed, so it counts. The template's unfilled
        # `{open|fixed|accepted_risk}` placeholder counts too -- it contains "open".
        # review-verdict.schema.v2 separates `blocking` from `severity`: an approval MAY
        # carry an open non-blocking finding. Counting those as blockers here would push
        # the reviewer back into recording real observations as prose to get the array
        # empty -- the exact v1 behaviour v2 dropped.
        #
        # Only an explicit negative exempts a row. A missing Blocking column (the legacy
        # table shape), an empty cell, or an unfilled `{yes|no}` placeholder cannot prove
        # a finding is non-blocking, so every open row still counts: the ambiguous case
        # refuses the approval rather than granting it.
        if blocking_col is not None and blocking_col < len(cells):
            cell = cells[blocking_col].strip().strip("*`").lower()
            if cell in ("no", "false", "non-blocking", "n"):
                continue
        open_findings += 1
    return {
        "review_mode": mode,
        "verdict": verdict,
        "target_plan": target,
        "rounds": rounds,
        "open_findings": open_findings,
    }


def check_review_state(
    text: str, path: str, expected_mode: str, expected_plan: str, max_rounds: int
) -> tuple[dict, list[str]]:
    parsed = parse_review(text, path)

    if parsed["review_mode"] not in REVIEW_MODES:
        raise Refuse(
            f"review {path} declares review_mode {parsed['review_mode']!r}, which is "
            f"not one of {', '.join(REVIEW_MODES)}. The mode selects the round budget, "
            f"so an unrecognised one has no budget to check against."
        )
    if expected_mode and parsed["review_mode"] != expected_mode:
        raise Refuse(
            f"review {path} is review_mode {parsed['review_mode']!r} but this gate "
            f"expected {expected_mode!r}. A plan review satisfying an execution gate "
            f"is the failure this argument exists to catch."
        )
    if expected_plan:
        want = plan_slug(expected_plan)
        if want not in parsed["target_plan"]:
            raise Refuse(
                f"review {path} targets {parsed['target_plan']!r}, which does not name "
                f"{want}. The rolling review file must be the one for THIS plan -- a "
                f"review of a sibling plan passes every content check here."
            )
    if parsed["rounds"] > max_rounds:
        raise Refuse(
            f"review {path} has {parsed['rounds']} round(s), over the cap of "
            f"{max_rounds}. Rounds are counted from this one rolling file (1 for the "
            f"initial pass plus one per '## Recheck' heading); forking a sibling "
            f"'-recheck'/'-final' file is how a capped loop becomes uncapped, so the "
            f"cap reads this path and only this path."
        )

    state = {
        "schema_version": SCHEMA_VERSION,
        "review_path": Path(path).as_posix(),
        "review_digest": digest(text),
        "review_mode": parsed["review_mode"],
        "target_plan": parsed["target_plan"],
        "verdict": parsed["verdict"],
        "rounds": parsed["rounds"],
        "max_rounds": max_rounds,
        "open_findings": parsed["open_findings"],
    }
    notes = [
        f"review_mode={state['review_mode']}",
        f"round {state['rounds']} of {max_rounds}",
        f"verdict={state['verdict'] or '(none)'}",
        f"open findings={state['open_findings']}",
    ]
    return state, notes


def check_approved_state(
    text: str, path: str, state: dict, expected_mode: str, expected_plan: str, max_rounds: int
) -> list[str]:
    """Approval is decided from the receipt on disk, not re-derived here (SIGN-10b).

    Re-parsing would make this stage a second opinion, and two parsers of the same
    file disagree eventually. But a receipt is only evidence about the file it was
    written from, so the digest is checked first: without that, editing the review
    to say ``approved`` after the receipt was written would pass, and "read from a
    receipt" would be a laundering step rather than a control.
    """
    if state["review_digest"] != digest(text):
        raise Refuse(
            f"review-state receipt was written from a different version of {path} "
            f"(digest {state['review_digest']} vs {digest(text)} now). Re-run the "
            f"--review-state-only stage against the current file. Accepting a stale "
            f"receipt would let an edit after the state check decide the verdict."
        )
    if state["review_path"] != Path(path).as_posix():
        raise Refuse(
            f"review-state receipt is about {state['review_path']!r}, not {path!r}."
        )
    if expected_mode and state["review_mode"] != expected_mode:
        raise Refuse(
            f"receipt records review_mode {state['review_mode']!r}, expected "
            f"{expected_mode!r}."
        )
    if expected_plan:
        want = plan_slug(expected_plan)
        if want not in state["target_plan"]:
            raise Refuse(
                f"receipt targets {state['target_plan']!r}, which does not name {want}."
            )
    if state["rounds"] > max_rounds:
        raise Refuse(
            f"receipt records {state['rounds']} round(s), over the cap of {max_rounds}."
        )
    if state["verdict"] != "approved":
        raise Refuse(
            f"receipt records verdict {state['verdict']!r}, not 'approved'. "
            f"'pending' and 'changes_required' are not approval, and neither is a "
            f"missing verdict field."
        )
    if state["open_findings"]:
        raise Refuse(
            f"receipt records {state['open_findings']} open finding(s) that are not "
            f"marked non-blocking while the verdict is 'approved'. Approval over a "
            f"blocking row is not approval -- close it, or mark it 'no' in the "
            f"Findings table's Blocking column if it genuinely does not gate approval "
            f"(review-verdict.schema.v2 allows an approval to carry non-blocking "
            f"findings; it does not allow one to carry blocking findings)."
        )
    return [
        f"approved at round {state['rounds']} of {max_rounds}, "
        f"0 open blocking findings"
    ]


# ------------------------------------------------------------- reflection check


def schema_required_fields(text: str, path: str) -> list[str]:
    """The reflection fields a filled reflection must emit.

    Read structurally, not as YAML. A PyYAML dependency would make this whole tool
    fail closed on a machine that has every artifact and every schema, trading a
    check that works for one that is merely more general.

    ``required: false`` is honoured, and that is the point rather than a nicety:
    ``slim_candidate`` is documented as encouraged by the lint gate and *never*
    schema-required, so a checker that demanded every field would contradict the
    schema it claims to enforce.
    """
    fields: dict[str, bool] = {}
    # Top-level scalars (`schema: v1`) sit outside the `fields:` block but are part
    # of the shape a reflection emits.
    for match in re.finditer(r"^([a-z_][a-z0-9_]*):[ \t]+\S", text, re.MULTILINE):
        fields[match.group(1)] = True

    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.rstrip() == "fields:")
    except StopIteration:
        raise FailClosed(
            f"{path} has no top-level 'fields:' block, so no field names could be "
            f"read and the schema arm would pass vacuously. Zero matches is evidence "
            f"only once the detector is proven able to match (V5)."
        )

    current = None
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith("  "):
            break  # a new top-level key ends the fields block
        match = SCHEMA_FIELD.match(line)
        if match:
            current = match.group(1)
            fields[current] = True
            continue
        # Indent exactly 4 == this field's own `required:`. Deeper ones belong to a
        # nested property (reflection.v1.yaml has one at indent 8 under review_churn)
        # and must not flip the parent's requiredness.
        if current and re.match(r"^ {4}required:\s*false\s*$", line):
            fields[current] = False

    required = [name for name, req in fields.items() if req]
    if not required:
        raise FailClosed(
            f"{path} yielded no required field names. Refusing to report a pass from "
            f"an empty expectation set (V5)."
        )
    return required


# ------------------------------------------------------------ decisions log

DECISION_STAGES = ("planning", "plan-review", "execution", "closeout", "triage", "grouping")
# A decision is the pair (ID, stage). Each stage log belongs to one namespace:
# inside a namespace an ID has one stage (a second stage is refused); across
# namespaces one ID with two stages is two decisions (KI
# CLOSEOUT-DECISION-ID-NAMESPACE-COLLISION, PE2-D7). A plain YAML decision source
# is read as a plan log.
DECISION_NAMESPACES: dict[str, str] = {
    "plan": "run",
    "handoff": "run",
    "issue": "issue",
    "grouping": "grouping",
}
# A session grouping's §8 table has these columns (the stage is always `grouping`) and
# may still be undecided, so `open` is a third resolution there.
GROUPING_DECISION_HEADERS = [
    "ID",
    "Question",
    "Resolution",
    "Chosen",
    "Source tag",
    "Reasoning (why this; why the alternatives lost)",
    "Human ref",
]
GROUPING_RESOLUTIONS = ("autonomous", "human", "open")
# Any fenced block, whatever its language tag. YAML_FENCE above only sees ```yaml,
# and a decision log that landed in a ```text fence has to be refused, not skipped.
# A fence may sit up to three columns in (CommonMark's indented-fence rule) and its
# body is dedented before it is read, so an indented record is still a record
# (HDP-15); four columns is an indented code block, which is not a fence anywhere.
# Three tildes open a fence exactly as three backticks do, and a fence closes only on
# its own marker (HDP-29): a `~~~` example left unmasked would stand in for a section
# or hide a record in prose.
FENCE = re.compile(
    r"^ {0,3}(?P<fence>```|~~~)(?P<lang>[^\n]*)\n(?P<body>.*?)\n {0,3}(?P=fence)[ \t]*$",
    re.MULTILINE | re.DOTALL,
)
# The discovery signal for a `decision_log` KEY, wherever YAML can put one: at the
# start of a line under any indentation (`  decision_log:` is a root key the author
# indented, not a different key -- HDP-15), after one or more `- ` sequence markers,
# or inside a flow collection after `{`, `[` or `,`; plain or quoted (HDP-27). It is
# deliberately a superset: `decision_log_keys` decides what a match means, so a match
# in a quoted scalar or a comment costs nothing, while a key this signal missed would
# never be walked at all. Quoted excerpts are excluded by fence context (```diff /
# ```patch fences are never read), not by ignoring shapes.
DECISION_LOG_KEY = re.compile(
    r"(?:^[ \t]*(?:-[ \t]+)*|[{,\[][ \t]*)(?:decision_log|\"decision_log\"|'decision_log')"
    r":(?=[ \t]|$|[,}\]])",
    re.MULTILINE,
)
# The same key inside one flow collection's text (HDP-28).
FLOW_DECISION_LOG_KEY = re.compile(
    r"[{,\[][ \t]*(?:decision_log|\"decision_log\"|'decision_log')[ \t]*:(?=[ \t]|$|[,}\]])"
)
EXCERPT_FENCE_LANGS = ("diff", "patch")
YAML_ITEM = re.compile(r"^(?P<indent>[ \t]*)-(?:[ \t]+|$)", re.MULTILINE)
# `key:` / `key: value`; keys are the snake_case protocol keys or a quoted string.
YAML_KEY = re.compile(r"^(?P<key>[A-Za-z0-9_][A-Za-z0-9_.\-]*|\"[^\"]*\"|'[^']*'):(?:[ \t]+(?P<value>.*)|)$")
YAML_BLOCK_SCALAR = re.compile(r"^[|>](?:[+-]?\d?|\d?[+-]?)$")
# The template closes the handoff's Decision Log with a horizontal rule; the rule is
# the section's frame, not its content (HDP-16).
TRAILING_RULE = re.compile(r"(?:\n[ \t]*(?:---|\*\*\*|___)[ \t]*)+\s*\Z")
# A session grouping is known by its §8 heading or by being the file a plan's
# frontmatter declares as `grouping_source`, never by its filename alone (HDP-18).
# The heading is matched against the file's structure (fences and comments blanked),
# so a quoted example of it is not a signal (HDP-25).
OPEN_DECISIONS_HEADING = re.compile(r"^## 8\. Open Decisions", re.MULTILINE)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# YAML's spellings of null; a frontmatter value that is one of these is absent (HDP-31).
YAML_NULLS = ("", "~", "null", "Null", "NULL")
# A known-issues file is its root-level `issues:` sequence, an inline comment allowed;
# an `issues:` nested under another key is a layout this reader does not support and
# says so rather than reading zero issues from it (HDP-17).
ISSUES_ROOT = re.compile(r"^issues:[ \t]*(?:#.*)?$", re.MULTILINE)
ISSUES_NESTED = re.compile(r"^[ \t]+issues:[ \t]*(?:#.*)?$", re.MULTILINE)
ENRICHMENT_KEY = re.compile(r"^[ \t]+enrichment:[ \t]*(?:#.*)?$", re.MULTILINE)


def fence_body(match: re.Match[str]) -> str:
    """A fence body with its common indentation removed (HDP-15)."""
    return textwrap.dedent(match.group("body"))


def markdown_structure(text: str) -> str:
    """``text`` with every fenced block and HTML comment blanked out, offsets kept.

    HDP-25: a heading quoted inside a fence or a comment is an example, not the
    file's structure; a ``~~~`` fence is masked like a ````` one (HDP-29). Each
    masked character becomes a space (newlines stay), so a match against the result
    slices the original text at the same offsets.
    """

    def blank(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return HTML_COMMENT.sub(blank, FENCE.sub(blank, text))


def _strip_inline_comment(value: str) -> str:
    quote: str | None = None
    for n, ch in enumerate(value):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (n == 0 or value[n - 1] in " \t"):
            return value[:n].rstrip()
    return value.rstrip()


# YAML 1.2 §5.7 escape characters a double-quoted scalar may spell after `\`; `x`,
# `u` and `U` take 2, 4 and 8 hex digits. Anything else (`\q`) is not YAML (HDP-22).
DQ_ESCAPES = "0abt\tnvfre \"/\\N_LP"
DQ_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}


def _scan_double_quoted(text: str, start: int, refuse) -> int:
    """Index just past the closing quote of the double-quoted scalar opening at ``start``."""
    n = start + 1
    while n < len(text):
        ch = text[n]
        if ch == "\\":
            if n + 1 >= len(text):
                break
            esc = text[n + 1]
            if esc in DQ_HEX_ESCAPES:
                width = DQ_HEX_ESCAPES[esc]
                digits = text[n + 2 : n + 2 + width]
                if len(digits) != width or any(d not in "0123456789abcdefABCDEF" for d in digits):
                    refuse(f"double-quoted scalar has a malformed \\{esc} escape in {text[start:]!r}")
                n += 2 + width
                continue
            if esc not in DQ_ESCAPES:
                refuse(f"double-quoted scalar has the escape \\{esc}, which is not YAML, in {text[start:]!r}")
            n += 2
            continue
        if ch == '"':
            return n + 1
        n += 1
    refuse(f"double-quoted scalar {text[start:]!r} does not close on its line")
    return len(text)


def _scan_single_quoted(text: str, start: int, refuse) -> int:
    """Index just past the closing quote of the single-quoted scalar at ``start``."""
    n = start + 1
    while n < len(text):
        if text[n] == "'":
            if n + 1 < len(text) and text[n + 1] == "'":
                n += 2
                continue
            return n + 1
        n += 1
    refuse(f"single-quoted scalar {text[start:]!r} does not close on its line")
    return len(text)


def _check_flow(value: str, refuse) -> None:
    """Refuse a flow collection that is not one balanced, well-formed `[...]` / `{...}`.

    A small recursive-descent walk (HDP-22): brackets pair by kind, every entry is a
    non-empty scalar or nested collection (a trailing comma is YAML and allowed, an
    empty entry `[a,,b]` is not), a mapping entry is `key: value` or a bare `key`, and
    nothing follows the closing bracket. Plain scalars end at `,` `]` `}` and, in a
    mapping, at `:`.
    """
    n = 0

    def skip_space() -> None:
        nonlocal n
        while n < len(value) and value[n] == " ":
            n += 1

    def scalar(stop: str) -> None:
        nonlocal n
        if value[n] == '"':
            n = _scan_double_quoted(value, n, refuse)
        elif value[n] == "'":
            n = _scan_single_quoted(value, n, refuse)
        else:
            start = n
            while n < len(value) and value[n] not in stop:
                n += 1
            plain = value[start:n].strip()
            if not plain:
                refuse(f"flow collection {value!r} has an empty entry")
            if plain[0] in "[{":
                refuse(f"flow collection {value!r} nests a collection where a scalar was expected")
            if ": " in plain or plain.endswith(":"):
                refuse(f"flow collection {value!r} holds ': ' inside a plain scalar; quote it")

    def item(stop: str) -> None:
        nonlocal n
        skip_space()
        if n >= len(value):
            refuse(f"flow collection {value!r} is not closed on its line")
        if value[n] == "[":
            sequence()
        elif value[n] == "{":
            mapping()
        else:
            scalar(stop)
        skip_space()

    def sequence() -> None:
        nonlocal n
        n += 1
        skip_space()
        while True:
            if n >= len(value):
                refuse(f"flow collection {value!r} is not closed on its line")
            if value[n] == "]":
                n += 1
                return
            if value[n] in ",}":
                refuse(f"flow collection {value!r} has an empty or mismatched entry at {value[n]!r}")
            item(",]}")
            if n >= len(value):
                refuse(f"flow collection {value!r} is not closed on its line")
            if value[n] == ",":
                n += 1
                skip_space()
            elif value[n] != "]":
                refuse(f"flow sequence {value!r} expected ',' or ']' at {value[n]!r}")

    def mapping() -> None:
        nonlocal n
        n += 1
        skip_space()
        while True:
            if n >= len(value):
                refuse(f"flow collection {value!r} is not closed on its line")
            if value[n] == "}":
                n += 1
                return
            if value[n] in ",]:":
                refuse(f"flow collection {value!r} has an empty or mismatched entry at {value[n]!r}")
            scalar(":,}]")
            skip_space()
            if n < len(value) and value[n] == ":":
                n += 1
                if n < len(value) and value[n] not in " ,}":
                    refuse(f"flow mapping {value!r} needs a space after ':'")
                skip_space()
                if n < len(value) and value[n] not in ",}":
                    item(",}]")
            if n >= len(value):
                refuse(f"flow collection {value!r} is not closed on its line")
            if value[n] == ",":
                n += 1
                skip_space()
            elif value[n] != "}":
                refuse(f"flow mapping {value!r} expected ',' or '}}' at {value[n]!r}")

    item(",]}")
    if n != len(value):
        refuse(f"text follows the flow collection {value!r}")


def _check_yaml_scalar(value: str, refuse) -> str:
    """Classify one value of the bounded grammar: empty / quoted / flow / block / plain."""
    value = _strip_inline_comment(value.strip())
    if not value:
        return "empty"
    if value[0] == '"':
        if _scan_double_quoted(value, 0, refuse) != len(value):
            refuse(f"text follows the double-quoted scalar {value!r}")
        return "quoted"
    if value[0] == "'":
        if _scan_single_quoted(value, 0, refuse) != len(value):
            refuse(f"text follows the single-quoted scalar {value!r}")
        return "quoted"
    if value[0] in "[{":
        _check_flow(value, refuse)
        return "flow"
    if YAML_BLOCK_SCALAR.match(value):
        return "block"
    if value[0] in "]}&*!%@`":
        refuse(f"scalar {value!r} starts with a YAML indicator this grammar does not read")
    if ": " in value or value.endswith(":"):
        refuse(f"plain scalar {value!r} contains ': '; quote it")
    return "plain"


def check_yaml_subset(text: str, label: str) -> None:
    """Refuse text outside the bounded YAML grammar this stdlib-only reader walks (HDP-19).

    The grammar, one construct per line: ``key:`` opening a nested block, ``key:
    scalar``, ``key: [flow]`` / ``key: {flow}`` balanced on that line, ``key: |`` /
    ``key: >`` whose deeper lines are opaque, ``- `` items at one indent, blank and
    ``#`` comment lines, and a ``#`` comment after a value. Quoted scalars open and
    close on one line (with YAML's escapes only), flow collections pair their
    brackets by kind and hold no empty entry, indentation is spaces, a dedent returns
    to an open level, one indentation level is either a mapping or a sequence (never
    both), and only an empty ``key:`` / bare ``-`` opens a deeper block -- a line
    indented under a scalar, quoted or flow value is refused (HDP-22). A record
    outside the grammar is refused as not valid YAML rather than read as a well-formed
    one or dropped, which is what ``yaml_sequence`` would otherwise do.
    """
    levels = [0]
    # The container kind of each open level, fixed by its first line.
    kinds: list[str | None] = [None]
    opened = True
    block_scalar_indent: int | None = None
    for number, raw in enumerate(text.splitlines(), 1):

        def refuse(why: str, number: int = number) -> None:
            raise Refuse(f"{label} is not valid YAML: line {number}: {why}.")

        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))
        if block_scalar_indent is not None:
            if not stripped or indent > block_scalar_indent:
                continue
            block_scalar_indent = None
        if not stripped or stripped.startswith("#"):
            continue
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            refuse("indented with a tab")
        if indent > levels[-1]:
            if not opened:
                refuse(f"unexpected indentation before {stripped!r}")
            levels.append(indent)
            kinds.append(None)
        elif indent < levels[-1]:
            while levels and levels[-1] > indent:
                levels.pop()
                kinds.pop()
            if not levels or levels[-1] != indent:
                refuse(f"{stripped!r} dedents to an indentation level that is not open")
        line_kind = "sequence" if stripped == "-" or stripped.startswith("- ") else "mapping"
        if kinds[-1] is None:
            kinds[-1] = line_kind
        elif kinds[-1] != line_kind:
            refuse(f"{stripped!r} mixes a mapping and a sequence at one indentation")
        content, column = stripped, indent
        if content == "-":
            opened = True
            continue
        if content.startswith("- "):
            inner = content[2:].lstrip()
            column = indent + len(content) - len(inner)
            content = inner
        key = YAML_KEY.match(content)
        if key is None:
            if column == indent:
                refuse(f"{stripped!r} is not a 'key: value' line")
            _check_yaml_scalar(content, refuse)
            opened = False
            continue
        kind = _check_yaml_scalar(key.group("value") or "", refuse)
        if kind == "block":
            block_scalar_indent = column
        # An item's mapping continues at the item's inner column; that level is a
        # mapping, and whether anything may sit deeper is decided by this value alone.
        if column > indent:
            levels.append(column)
            kinds.append("mapping")
        opened = kind == "empty"


class YamlLine(NamedTuple):
    """One key-bearing line of a bounded-grammar block, as the key walkers see it."""

    number: int
    column: int
    key: str | None
    value: str
    item: bool


def yaml_key_lines(text: str) -> Iterator[YamlLine]:
    """Every line of ``text`` that can carry a mapping key, with its mapping column.

    The walk follows the bounded grammar the way ``check_yaml_subset`` does -- blank
    and comment lines skipped, block-scalar bodies skipped, one or more ``- `` markers
    moving the key's column and flagging the line as the start of a sequence item --
    so the words ``decision_log:`` or ``id:`` inside a quoted scalar, a block scalar
    or a comment are text, not keys. A bare flow item (``- {a: b}``) is yielded with
    ``key`` None and the collection as its ``value``, so a walker can look inside it.
    """
    block_scalar_indent: int | None = None
    for number, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" \t"))
        if block_scalar_indent is not None:
            if not stripped or indent > block_scalar_indent:
                continue
            block_scalar_indent = None
        if not stripped or stripped.startswith("#") or stripped == "-":
            continue
        content, column, item = stripped, indent, False
        while content.startswith("- "):
            inner = content[2:].lstrip()
            column += len(content) - len(inner)
            content, item = inner, True
        key = YAML_KEY.match(content)
        if key is None:
            if content[0] in "[{":
                yield YamlLine(number, column, None, content, item)
            continue
        value = _strip_inline_comment((key.group("value") or "").strip())
        if YAML_BLOCK_SCALAR.match(value):
            block_scalar_indent = column
        yield YamlLine(number, column, _unquote(key.group("key")), value, item)


def decision_log_keys(text: str, label: str) -> None:
    """Refuse a ``decision_log:`` key anywhere but once at the root (HDP-20, HDP-24).

    A root key that parses can still hide a second log nested under another key
    (``wrapper:`` then ``decision_log:``), inside a flow collection
    (``wrapper: {decision_log: [...]}``, HDP-28), inside a sequence item
    (``- decision_log:``, HDP-27) or as a second root key that YAML's last-wins rule
    would silently take over the first; every one of those drops a recorded decision
    from the read, so each is refused by name. The lines come from
    ``yaml_key_lines``, so scalar text and comments are never keys; a flow
    collection is not walked but searched for the key, and any ``decision_log`` in
    one is refused, because the reader records a block sequence and nothing inside
    ``{...}`` / ``[...]`` would be read.
    """
    roots = 0
    for line in yaml_key_lines(text):
        if line.value[:1] in ("{", "[") and FLOW_DECISION_LOG_KEY.search(line.value):
            raise Refuse(
                f"{label} has a decision_log: inside a flow collection (line {line.number}); a "
                f"decision log is the block's root key written as a block sequence, and one "
                f"inside {{...}} or [...] would never be read (HDP-24, HDP-28)."
            )
        if line.key != "decision_log":
            continue
        if line.item:
            raise Refuse(
                f"{label} has a decision_log: inside a sequence item (line {line.number}); a "
                f"decision log is the block's root key, and one written under a `- ` marker "
                f"would never be read (HDP-27)."
            )
        if line.column > 0:
            raise Refuse(
                f"{label} has a decision_log: nested under another key (line {line.number}); a "
                f"decision log is the block's root key, and a nested one would never reach "
                f"be read (HDP-20, HDP-24)."
            )
        roots += 1
        if roots > 1:
            raise Refuse(
                f"{label} has a second root decision_log: key (line {line.number}); one block "
                f"records one log, and YAML would silently keep only the last (HDP-24)."
            )


def duplicate_mapping_key(text: str) -> tuple[str, int] | None:
    """``(key, line)`` of the first key written twice in one block mapping, else None.

    HDP-30: YAML keeps the last value of a repeated key, so ``id: D-1`` followed by
    ``id: D-LOST`` in one record reads whichever the reader happened to take and
    silently drops the other. Mappings are told apart by column and by ``- `` markers
    (a new item at the same column is a new mapping), so the same key name in two
    records, in two nested mappings, in a comment or in scalar text is never a
    duplicate. Keys inside a flow collection are outside this walk; ``check_yaml_subset``
    bounds their shape.
    """
    levels: list[tuple[int, set[str]]] = []
    for line in yaml_key_lines(text):
        while levels and levels[-1][0] > line.column:
            levels.pop()
        if line.item and levels and levels[-1][0] == line.column:
            levels.pop()
        if not levels or levels[-1][0] != line.column:
            levels.append((line.column, set()))
        if line.key is None:
            continue
        seen = levels[-1][1]
        if line.key in seen:
            return line.key, line.number
        seen.add(line.key)
    return None


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value.split(" #", 1)[0].strip()


def yaml_sequence(text: str, key: str, label: str, *, root: bool) -> list[str] | None:
    """The items of the first ``key:`` block sequence in ``text``, one string each.

    Stdlib only, like the rest of this file, so this is an indentation walk rather
    than a YAML parser: the sequence is every line indented deeper than the key,
    plus ``- `` lines at the key's own indent (YAML allows both), and an item is a
    ``- `` line at the first item's indent together with its continuation lines.
    ``root=True`` reads only a column-0 key (a fenced block's own root); otherwise
    the key may sit at any depth (an issue's ``enrichment.decision_log``). A quoted
    spelling of the key is the same key (HDP-27). Returns ``None`` when the key is
    absent; refuses an inline value that is not ``[]``.
    """
    spelled = rf"(?:{re.escape(key)}|\"{re.escape(key)}\"|'{re.escape(key)}')"
    pattern = rf"^{'' if root else '(?P<indent>[ \t]*)'}{spelled}:(?P<rest>[^\n]*)$"
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        return None
    depth = len(match.group("indent")) if not root else 0
    inline = match.group("rest").split("#", 1)[0].strip()
    if inline == "[]":
        return []
    if inline:
        raise Refuse(
            f"{label} {key}: has the inline value {inline!r}; the protocol records a "
            f"block sequence of decisions under it."
        )
    kept: list[str] = []
    for line in text[match.end():].splitlines(keepends=True):
        if line.strip():
            indent = len(line) - len(line.lstrip(" \t"))
            if indent < depth or (indent == depth and not YAML_ITEM.match(line)):
                break
        kept.append(line)
    body = "".join(kept)
    starts = list(YAML_ITEM.finditer(body))
    if not starts:
        return []
    item_indent = len(starts[0].group("indent"))
    starts = [m for m in starts if len(m.group("indent")) == item_indent]
    items: list[str] = []
    for n, start in enumerate(starts):
        end = starts[n + 1].start() if n + 1 < len(starts) else len(body)
        item = body[start.start(): end]
        # Rewrite the `- ` marker as spaces so every key of the item's mapping sits at
        # one column; a key at any deeper column belongs to a nested value.
        marker = start.end() - start.start()
        items.append(" " * marker + item[marker:])
    return items


def item_key(item: str, key: str) -> str | None:
    """The scalar of ``key:`` in a sequence item's own mapping, at any key order.

    The mapping's keys all sit at the column where the first key was written after
    ``- ``; ``yaml_sequence`` rewrote that marker as spaces, so the column is the
    indent of the item's first non-blank line, and ``research:`` / ``precedents:``
    values one level deeper cannot shadow the item's own ``id`` or ``stage``.
    """
    first = next((line for line in item.splitlines() if line.strip()), "")
    column = len(first) - len(first.lstrip(" \t"))
    match = re.search(rf"^[ \t]{{{column}}}{re.escape(key)}:(?P<value>[^\n]*)$", item, re.MULTILINE)
    if match is None:
        return None
    return _unquote(match.group("value"))


_NON_TEXT_SCALAR = re.compile(
    r"^(?:~|null|true|false|yes|no|on|off|[-+]?\d[\d_]*(?:\.\d*)?(?:[eE][-+]?\d+)?|[-+]?\.\d+)$",
    re.IGNORECASE,
)


def decision_field_text(item: str, key: str) -> str | None:
    """The text of ``key:`` in a sequence item, or None when it is blank or non-text.

    Text is a quoted string, a plain scalar that YAML does not read as a number, a
    boolean or null, or a block scalar (``|`` / ``>``) with a non-blank body. A
    missing key, an empty value, a flow collection and a nested block are not text.
    """
    lines = item.splitlines()
    first = next((line for line in lines if line.strip()), "")
    column = len(first) - len(first.lstrip(" \t"))
    for number, line in enumerate(lines):
        match = re.match(rf"^[ \t]{{{column}}}{re.escape(key)}:(?P<value>.*)$", line)
        if match is None:
            continue
        raw = match.group("value").strip()
        deeper = []
        for follow in lines[number + 1:]:
            if not follow.strip():
                continue
            if len(follow) - len(follow.lstrip(" \t")) <= column:
                break
            deeper.append(follow.strip())
        if raw[:1] in ("|", ">"):
            return " ".join(deeper) if deeper else None
        if not raw or raw.startswith("#"):
            return None
        if raw[:1] in ("[", "{"):
            return None
        if raw[:1] in ("\"", "'"):
            value = _unquote(raw)
            return value if value.strip() else None
        value = raw.split(" #", 1)[0].strip()
        if not value or _NON_TEXT_SCALAR.match(value):
            return None
        return value
    return None


def decision_entries(items: list[str] | None, label: str) -> list[tuple[str, str | None]]:
    """``(id, stage)`` for every item of a ``decision_log:`` sequence.

    Each entry must state its ``question``, ``chosen`` and ``reasoning`` as non-blank
    text, and a ``chosen`` that starts with ``pending`` is refused: the ruling
    belongs in the stage log before closeout (human-decision-protocol.md §6).

    A ``{template}`` slot anywhere in an item means the plan kept the example, and
    an example is not a decision -- refusing it is how an unfilled Decision Log is
    told apart from an empty one. The key itself with nothing under it is refused
    too: the protocol spells an empty log ``None.``, never as an empty record. A key
    written twice in one mapping of a record is refused before ``id`` or ``stage``
    is read, so no reading is first-wins where YAML is last-wins (HDP-30).
    """
    if items is None:
        return []
    if not items:
        raise Refuse(
            f"{label} decision_log has no items; an empty log is spelled None. "
            f"(human-decision-protocol.md §6)."
        )
    entries: list[tuple[str, str | None]] = []
    for n, item in enumerate(items, 1):
        check_yaml_subset(textwrap.dedent(item), f"{label} decision_log item {n}")
        duplicate = duplicate_mapping_key(item)
        if duplicate is not None:
            raise Refuse(
                f"{label} decision_log item {n} names the mapping key {duplicate[0]!r} twice "
                f"(item line {duplicate[1]}); YAML keeps only the last value, so the first "
                f"would be dropped silently (HDP-30)."
            )
        if PLACEHOLDER.search(item):
            raise Refuse(
                f"{label} decision_log item {n} still carries a template placeholder. "
                f"An unfilled example is not a decision; delete it or fill it."
            )
        decision_id = item_key(item, "id")
        if not decision_id:
            raise Refuse(
                f"{label} decision_log item {n} has no id; a decision that cannot be "
                f"named cannot be read at closeout."
            )
        stage = item_key(item, "stage")
        if stage is not None and stage not in DECISION_STAGES:
            raise Refuse(
                f"{label} decision_log entry {decision_id} names stage {stage!r}; the "
                f"protocol stages are {', '.join(DECISION_STAGES)}."
            )
        for field in ("question", "chosen", "reasoning"):
            if decision_field_text(item, field) is None:
                raise Refuse(
                    f"{label} decision_log entry {decision_id} has a blank or non-text "
                    f"{field}; each stage-log entry states the question, the choice and "
                    f"the reasoning (human-decision-protocol.md §6)."
                )
        if re.match(r"pending\b", (decision_field_text(item, "chosen") or "").strip(), re.IGNORECASE):
            raise Refuse(
                f"{label} decision_log entry {decision_id} is still pending; record "
                f"the ruling in `chosen` before closeout (human-decision-protocol.md §6)."
            )
        entries.append((decision_id, stage))
    return entries


def fenced_decision_logs(text: str, label: str) -> list[tuple[str, str | None]]:
    """Every decision recorded in ``text``'s fenced ``yaml`` blocks (HDP-10).

    A ``decision_log:`` root key inside a fence with any other language tag, or in
    prose outside every fence, is refused rather than skipped: the author meant to
    record a decision and the record would otherwise never be read.
    The key is discovered in every shape YAML can write it -- sequence item, flow
    map, quoted -- and ``decision_log_keys`` then decides whether that shape is a
    supported record (HDP-27); a ``~~~yaml`` fence is a fence like a ```yaml one
    (HDP-29).
    """
    entries: list[tuple[str, str | None]] = []
    for match in FENCE.finditer(text):
        lang, body = match.group("lang").strip(), fence_body(match)
        if lang in EXCERPT_FENCE_LANGS or not DECISION_LOG_KEY.search(body):
            continue
        if lang not in ("yaml", "yml"):
            raise Refuse(
                f"{label} records a decision_log: inside a {match.group('fence')}"
                f"{lang or 'plain'} fence; "
                f"a decision log is only read from a ```yaml fence "
                f"(human-decision-protocol.md §6)."
            )
        check_yaml_subset(body, f"{label} decision_log block")
        decision_log_keys(body, f"{label} decision_log block")
        items = yaml_sequence(body, "decision_log", label, root=True)
        if items is None:
            raise Refuse(
                f"{label} names decision_log: in a ```yaml fence that has no root "
                f"decision_log: key; a decision log is the fence's root key "
                f"(HDP-20, HDP-24)."
            )
        entries.extend(decision_entries(items, label))
    if DECISION_LOG_KEY.search(FENCE.sub("", text)):
        raise Refuse(
            f"{label} has a decision_log: line outside any fence; a decision log is "
            f"only read from a ```yaml fence (human-decision-protocol.md §6)."
        )
    return entries


def handoff_decision_log(text: str, path: str) -> list[tuple[str, str | None]]:
    """The handoff's ``## Decision Log`` is exactly ``None.`` or one ```yaml fence.

    Anything else -- prose, a ```text fence, a ```yaml block without the key, two
    fences, an empty list -- is refused, so a handoff cannot attest "no decisions"
    in words the closeout never reads (HDP-10). The template's instruction
    comment and its closing horizontal rule are the section's frame and are ignored,
    so a filled copy of the shipped template validates (HDP-16); the block's YAML is
    checked against the bounded grammar before it is read (HDP-19).
    """
    match = re.search(r"^## Decision Log[^\n]*\n(?P<body>.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if match is None:
        raise Refuse(f"handoff {path} is missing required section(s): ## Decision Log.")
    body = re.sub(r"<!--.*?-->", "", match.group("body"), flags=re.DOTALL).rstrip()
    body = TRAILING_RULE.sub("", body).strip()
    if body == "None.":
        return []
    fence = FENCE.fullmatch(body)
    if fence is None or len(FENCE.findall(body)) != 1 or fence.group("lang").strip() not in ("yaml", "yml"):
        raise Refuse(
            f"handoff {path} Decision Log must be exactly 'None.' or one fenced ```yaml "
            f"decision_log block (human-decision-protocol.md §6)."
        )
    label = f"handoff {path} Decision Log"
    block = fence_body(fence)
    check_yaml_subset(block, f"{label} block")
    decision_log_keys(block, f"{label} block")
    items = yaml_sequence(block, "decision_log", label, root=True)
    if items is None:
        raise Refuse(f"{label} ```yaml block has no root decision_log: key.")
    return decision_entries(items, label)


def handoff_decisions(text: str, path: str) -> list[tuple[str, str | None]]:
    """Every decision a handoff records, read exactly as the structure gate reads it.

    HDP-15: ``check_handoff_structure`` and the decision collector must share ONE
    interpretation of the handoff, or a record can pass the gate and never be
    read. The ``## Decision Log`` section is the only place a handoff
    records a decision; a ``decision_log:`` anywhere else in the file is refused.
    """
    entries = handoff_decision_log(text, path)
    section = re.search(r"^## Decision Log[^\n]*\n(?P<body>.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    elsewhere = text.replace(section.group(0), "", 1) if section else text
    if fenced_decision_logs(elsewhere, f"handoff {path}"):
        raise Refuse(
            f"handoff {path} records a decision_log: outside its ## Decision Log section; "
            f"a handoff records decisions only there (human-decision-protocol.md §6)."
        )
    return entries


def issue_decision_log(text: str, name: str, issue: str) -> list[tuple[str, str | None]]:
    """``enrichment.decision_log`` of one issue in a known-issues file (HDP-11).

    The ``issues:`` sequence may be written at any indent and an item's ``id:`` in
    any key order; the named issue must exist, because reading nothing from a file
    that does not hold it would let a wrong ``--decision-issue`` pass vacuously.
    """
    if not ISSUES_ROOT.search(text):
        raise Refuse(
            f"decision source {name} has no root-level issues: key"
            + (" (one sits nested under another key)" if ISSUES_NESTED.search(text) else "")
            + "; a known-issues file is read only from its root-level issues: sequence, "
            f"so issue {issue}'s enrichment.decision_log could not be read (HDP-17)."
        )
    items = yaml_sequence(text, "issues", f"known-issues {name}", root=True) or []
    for item in items:
        if item_key(item, "id") == issue:
            enrichment = ENRICHMENT_KEY.search(item)
            block = item[enrichment.start():] if enrichment else ""
            return decision_entries(
                yaml_sequence(block, "decision_log", f"issue {issue}", root=False),
                f"issue {issue}",
            )
    raise Refuse(
        f"decision source {name} has no issue {issue}; --decision-issue must name an "
        f"issue the file holds, or the check reads nothing and passes vacuously."
    )


def grouping_decisions(text: str, name: str) -> list[tuple[str, str | None]]:
    """Every D-row of a session grouping's ``## 8. Open Decisions`` table (HDP-13).

    §8 is optional and may read ``None.``; otherwise it is the canonical table (ID,
    Question, Resolution, Chosen, Source tag, Reasoning and Human ref; the stage is
    always ``grouping``), and every row -- decided or still ``open`` -- is read with
    stage ``grouping``. An ad-hoc table is refused: rows that cannot be read cannot
    be carried forward.
    The section is located in the file's structure: a ``## 8.`` inside a fence or a
    comment is an example that cannot stand in for it (HDP-25).
    """
    match = re.search(
        r"^## 8\.[^\n]*\n(?P<body>.*?)(?=^## |\Z)", markdown_structure(text), re.MULTILINE | re.DOTALL
    )
    if match is None:
        return []
    section = text[match.start(): match.end()]
    body = HTML_COMMENT.sub("", text[match.start("body"): match.end("body")])
    label = f"grouping {name} §8 Open Decisions"
    if body.strip() == "None.":
        return []
    header, rows = table_with_header(section, "## 8.")
    if [h.strip().lower() for h in header] != [h.lower() for h in GROUPING_DECISION_HEADERS]:
        raise Refuse(
            f"{label} must be 'None.' or the canonical table "
            f"{' | '.join(GROUPING_DECISION_HEADERS)}; an ad-hoc table cannot be "
            f"carried forward."
        )
    entries: list[tuple[str, str | None]] = []
    for n, cells in enumerate(rows, 1):
        if len(cells) != len(header) or PLACEHOLDER.search(" ".join(cells)):
            raise Refuse(f"{label} row {n} is ragged or still carries a template placeholder.")
        decision_id, resolution = cells[0].strip("`* "), cells[2].strip("`* ")
        if not decision_id:
            raise Refuse(f"{label} row {n} has a blank ID cell.")
        if resolution not in GROUPING_RESOLUTIONS:
            raise Refuse(
                f"{label} row {decision_id} resolution {resolution!r} is not one of "
                f"{', '.join(GROUPING_RESOLUTIONS)}."
            )
        entries.append((decision_id, "grouping"))
    return entries


def decision_sources(paths: list[str], issue: str | None) -> dict[str, list[str]]:
    """Every decision recorded in a stage log: ``id -> sorted list of its stages``.

    A markdown source is classified by its structure (HDP-23, HDP-25): a
    ``## 8. Open Decisions`` heading outside every fence and comment, or being the
    file a plan's frontmatter declares as ``grouping_source``, makes it a session
    grouping whose §8 D-rows are read; a ``plan_source`` frontmatter key or a
    ``handoff`` filename makes it a handoff, read through its ``## Decision Log``
    section the way the structure gate reads it; anything else is a plan whose
    fenced ``yaml`` blocks with a root ``decision_log:`` are read. A file carrying
    signals of two kinds -- a grouping that also declares a ``grouping_source``,
    carries handoff signals or records a ``decision_log:`` -- is refused rather than
    routed by whichever check ran first, and every file is classified before any
    declaration is enforced, so the refusal names the contradiction. A YAML source
    contributes a top-level ``decision_log:`` list, or -- with ``issue`` -- the
    ``enrichment.decision_log`` of that one issue in a known-issues file
    (human-decision-protocol.md §6). A plan that declares a real ``grouping_source``
    binds that one file, resolved from the plan's project root: it must be among the
    sources, or the grouping's decisions would be read from nothing
    (HDP-18, HDP-21) -- and a quoted §8 example in the plan never lifts that
    obligation (HDP-25).
    A decision is the pair of its ID and its stage (``DECISION_NAMESPACES``):
    inside one namespace (the plan and the handoffs, the issue, the grouping) an
    ID with two stages is refused; across namespaces it is two decisions, and the
    result maps the ID to the sorted list of its stages (PE2-D7).
    """
    # (namespace, ID) -> (stage, source): one stage for each ID inside a namespace.
    expected: dict[tuple[str, str], tuple[str, str]] = {}
    texts = [(path, read_text(path, "decision source")) for path in paths]
    declared: list[tuple[str, str]] = []
    for path, text in texts:
        if not path.lower().endswith((".yaml", ".yml")):
            source = declared_grouping_source(text)
            if source is not None:
                declared.append((path, source))
    kinds = {
        path: markdown_source_kind(path, text, declared)
        for path, text in texts
        if not path.lower().endswith((".yaml", ".yml"))
    }
    for plan_path, source in declared:
        if not any(path_matches_declared(path, source, plan_path) for path, _ in texts):
            raise Refuse(
                f"plan {Path(plan_path).name} declares grouping_source {source!r} "
                f"(resolved from the plan's project root as "
                f"{resolve_declared_source(source, plan_path)}); pass that file as a "
                f"--decision-source so its §8 decisions are read, since another "
                f"grouping or none at all cannot stand in for it (HDP-18)."
            )
    issue_read = False
    for path, text in texts:
        name = Path(path).name
        if path.lower().endswith((".yaml", ".yml")):
            if ISSUES_ROOT.search(text) or (issue and ISSUES_NESTED.search(text)):
                if not issue:
                    raise Usage(
                        f"decision source {name} is a known-issues file; pass "
                        f"--decision-issue ID to say whose enrichment.decision_log to read."
                    )
                kind, default_stage, label = "issue", "triage", f"issue {issue}"
                entries = issue_decision_log(text, name, issue)
                issue_read = True
            else:
                kind, default_stage, label = "plan", "planning", name
                decision_log_keys(text, f"decision source {name}")
                entries = decision_entries(yaml_sequence(text, "decision_log", name, root=True), name)
        elif kinds[path] == "grouping":
            kind, default_stage, label = "grouping", "grouping", f"grouping {name} §8"
            entries = grouping_decisions(text, name)
        elif kinds[path] == "handoff":
            kind, default_stage, label = "handoff", "execution", name
            entries = handoff_decisions(text, name)
        else:
            kind, default_stage, label = "plan", "planning", name
            entries = fenced_decision_logs(text, name)
        namespace = DECISION_NAMESPACES[kind]
        for decision_id, stage in entries:
            stage = stage or default_stage
            previous = expected.get((namespace, decision_id))
            if previous and previous[0] != stage:
                raise Refuse(
                    f"decision {decision_id} is recorded as {stage!r} in {label} but "
                    f"{previous[0]!r} in {previous[1]}; one decision has one stage."
                )
            expected.setdefault((namespace, decision_id), (stage, label))
    if issue and not issue_read:
        raise Refuse(
            f"--decision-issue {issue} was given but no --decision-source is a known-issues "
            f"file with a root-level issues: sequence, so its enrichment.decision_log was "
            f"not read (HDP-17)."
        )
    stages: dict[str, set[str]] = {}
    for (_, decision_id), (stage, _) in expected.items():
        stages.setdefault(decision_id, set()).add(stage)
    return {decision_id: sorted(found) for decision_id, found in stages.items()}


def markdown_source_kind(path: str, text: str, declared: list[tuple[str, str]]) -> str:
    """``grouping`` / ``handoff`` / ``plan`` for one markdown decision source (HDP-23).

    The signals are structural: a ``## 8. Open Decisions`` heading in the file's
    structure (never inside a fence or a comment, HDP-25, HDP-29) or being the file a
    plan declares as ``grouping_source`` says grouping; ``plan_source`` frontmatter
    (a YAML null is no value, HDP-31) or a ``handoff`` filename says handoff; a
    ``grouping_source`` declaration or a ``decision_log:`` key -- in any shape YAML
    can write one, HDP-27 -- says the file is not a grouping. A grouping that also
    carries any of the latter is refused rather than read as an empty grouping
    (HDP-23, HDP-26).
    """
    name = Path(path).name
    grouping_signals = [
        signal for signal, present in (
            ("a ## 8. Open Decisions heading", bool(OPEN_DECISIONS_HEADING.search(markdown_structure(text)))),
            ("being a plan's declared grouping_source", any(
                path_matches_declared(path, source, plan_path)
                for plan_path, source in declared if plan_path != path)),
        ) if present
    ]
    handoff_signals = [
        signal for signal, present in (
            ("plan_source frontmatter", frontmatter_value(text, "plan_source") is not None),
            ("a handoff filename", "handoff" in name.lower()),
        ) if present
    ]
    other_signals = handoff_signals + [
        signal for signal, present in (
            ("a grouping_source declaration", declared_grouping_source(text) is not None),
            ("a decision_log: key", bool(DECISION_LOG_KEY.search(text))),
        ) if present
    ]
    if grouping_signals and other_signals:
        raise Refuse(
            f"decision source {name} is a session grouping by "
            f"{' and '.join(grouping_signals)} but also carries "
            f"{' and '.join(other_signals)}; one file is one kind of source, so it "
            f"cannot be read as either (HDP-23, HDP-26)."
        )
    if grouping_signals:
        return "grouping"
    if handoff_signals:
        return "handoff"
    return "plan"


def frontmatter_value(text: str, key: str) -> str | None:
    """The unquoted scalar of ``key`` in a markdown file's YAML frontmatter, else None.

    A YAML null -- ``key: null`` in any of YAML's spellings, ``key: ~`` or ``key:``
    with nothing after it -- is an absent value, not a present one, so
    ``plan_source: null`` makes a file a handoff exactly as much as no ``plan_source``
    line does: not at all (HDP-31). A quoted ``"null"`` is a string and is present.
    """
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end == -1:
        return None
    match = re.search(rf"^{re.escape(key)}:[ \t]*(?P<value>[^\n]*)$", text[4:end], re.MULTILINE)
    if match is None:
        return None
    raw = _strip_inline_comment(match.group("value").strip())
    if raw in YAML_NULLS:
        return None
    return _unquote(raw)


def declared_grouping_source(text: str) -> str | None:
    """A plan's real ``grouping_source``; None when absent, null or still a template slot."""
    value = frontmatter_value(text, "grouping_source")
    if not value or value.lower() == "null" or PLACEHOLDER.search(value):
        return None
    return value


def project_root(plan_path: str) -> Path:
    """The root a plan's relative ``grouping_source`` is resolved from (HDP-21).

    A plan declares ``.agent/context/grouping/{file}.md`` relative to its repository,
    so the root is the nearest ancestor of the plan file that holds a ``.agent``
    directory, searched no higher than the plan's repository: an ancestor with a
    ``.git`` entry (a folder, or the file of a linked worktree or submodule) ends the
    search, as git's own discovery does. A plan with no such ancestor inside its
    repository resolves beside itself. The working directory never takes part, so
    the binding cannot move with ``cd``.
    """
    plan = Path(plan_path).resolve()
    for ancestor in plan.parents:
        if (ancestor / ".agent").is_dir():
            return ancestor
        if (ancestor / ".git").exists():
            return plan.parent
    return plan.parent


def resolve_declared_source(declared: str, plan_path: str) -> Path:
    """The one file a plan's ``grouping_source`` names, absolute and normalised."""
    declared_path = Path(declared.strip())
    if not declared_path.is_absolute():
        declared_path = project_root(plan_path) / declared_path
    return declared_path.resolve()


def path_matches_declared(path: str, declared: str, plan_path: str) -> bool:
    """Is ``path`` the very file the plan at ``plan_path`` declares as ``grouping_source``?

    HDP-18 / HDP-21: the declared value names exactly one file -- absolute as
    written, otherwise resolved from the plan's project root -- and the supplied
    path binds only when it is that same file on disk. There is no suffix match: a
    different file that shares the declared trailing path, or its basename, is
    another file, and a declared file that does not exist binds nothing.
    """
    try:
        return os.path.samefile(str(resolve_declared_source(declared, plan_path)), path)
    except OSError:
        return False


def check_decisions_log(sources: list[str], issue: str | None) -> str:
    """Read the stage logs of a closeout; every entry must be stated in full.

    human-decision-protocol.md §6: each decision has one record, in the log of the
    stage that made it (the plan, a handoff, a grouping's §8 or an issue's
    enrichment). The reflection's ``### Decisions Log`` is a short list with links,
    so it is not compared with the stage logs. A decision is the pair of its ID and
    its stage: two logs of one namespace that give one ID two stages are refused, and so is an entry with a blank or non-text ``question``,
    ``chosen`` or ``reasoning`` or a ``chosen`` that is still pending.
    """
    expected = decision_sources(sources, issue)
    count = sum(len(stages) for stages in expected.values())
    return f"{count} stage-log decision(s) read, each stated in full"


# The Decision Log keys that must agree with the linked record of the decision ledger, and
# the ones of them that a linked entry must have (MEU-930).
LEDGER_FIELDS = ("question", "options", "chosen", "stage", "human_message_reference")
LEDGER_REQUIRED_FIELDS = frozenset({"question", "chosen", "stage"})


def _ledger_text(value: Any) -> Any:
    """A string with LF line ends and no outer blanks; any other value as it is."""
    if not isinstance(value, str):
        return value
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _ledger_options(value: Any) -> Any:
    """The options as the ordered list of (id, text), from a list or a mapping.

    A value of another form is returned as it is, so it agrees with no record.
    """
    if isinstance(value, dict):
        mapping = cast("dict[Any, Any]", value)
        return [(_ledger_text(key), _ledger_text(text)) for key, text in mapping.items()]
    if not isinstance(value, list):
        return value
    pairs: list[tuple[Any, Any]] = []
    for item in cast("list[Any]", value):
        option = cast("dict[str, Any]", item) if isinstance(item, dict) else {}
        if set(option) != {"id", "text"}:
            return cast(Any, value)
        pairs.append((_ledger_text(option["id"]), _ledger_text(option["text"])))
    return pairs


def _ledger_value(field: str, value: Any) -> Any:
    """One field of an entry or a record in the form that the comparison reads."""
    return _ledger_options(value) if field == "options" else _ledger_text(value)


def _ledger_records(ledger_db: Path) -> dict[str, dict[str, Any]]:
    """Each record of the ledger, read only, with the fields that a linked entry repeats.

    The reader is the ``orch_store`` tool. A tree that has no ``orch_store`` cannot read
    the store, so the check cannot run: that is ``FailClosed``, never a pass.

    Raises:
        FailClosed: ``ledger_db_unreadable:<reason>``.
    """
    import sqlite3

    try:
        store = _module("orch_store")
        state = _module("credits_state")
    except ImportError as exc:
        raise FailClosed(
            f"ledger_db_unreadable: orch_store_unavailable ({type(exc).__name__}: {exc})"
        ) from exc
    try:
        with store.open_read(str(ledger_db)) as con:
            rows = con.execute(f"SELECT id, {', '.join(LEDGER_FIELDS)} FROM ledger").fetchall()
        records = {str(row["id"]): dict(row) for row in rows}
        for record in records.values():
            record["options"] = json.loads(record["options"])
    except state.Refusal as exc:
        raise FailClosed(f"ledger_db_unreadable: {exc.error}") from exc
    except (state.UsageError, sqlite3.Error, OSError, ValueError) as exc:
        raise FailClosed(f"ledger_db_unreadable: {type(exc).__name__}") from exc
    return records


def _issue_decision_items(text: str, issue: str) -> list[str]:
    """The raw ``enrichment.decision_log`` items of ``issue`` in a known-issues file."""
    for item in yaml_sequence(text, "issues", "known-issues", root=True) or []:
        if item_key(item, "id") == issue:
            enrichment = ENRICHMENT_KEY.search(item)
            block = item[enrichment.start():] if enrichment else ""
            return yaml_sequence(block, "decision_log", f"issue {issue}", root=False) or []
    return []


def _ledger_source_items(path: str, issue: str | None) -> list[str]:
    """The raw Decision Log items of one decision source (plan, handoff, YAML or issues).

    Only a ```yaml fence of a markdown file is read, as the decision gate reads it. The
    entry structure is checked by ``check_decisions_log``; this reader only finds items.
    """
    text = read_text(path, "decision source")
    name = Path(path).name
    if path.lower().endswith((".yaml", ".yml")):
        if ISSUES_ROOT.search(text) or (issue and ISSUES_NESTED.search(text)):
            return _issue_decision_items(text, issue) if issue else []
        return yaml_sequence(text, "decision_log", name, root=True) or []
    items: list[str] = []
    for match in FENCE.finditer(text):
        body = fence_body(match)
        if match.group("lang").strip() in ("yaml", "yml") and DECISION_LOG_KEY.search(body):
            items.extend(yaml_sequence(body, "decision_log", name, root=True) or [])
    return items


def _ledger_entry(item: str, name: str) -> dict[str, Any]:
    """The mapping of one linked Decision Log item.

    Raises:
        FailClosed: ``ledger_db_unreadable: pyyaml_missing`` without PyYAML.
        Refuse: the item is not a YAML mapping.
    """
    try:
        import yaml
    except ImportError as exc:
        raise FailClosed("ledger_db_unreadable: pyyaml_missing") from exc
    try:
        loaded = yaml.safe_load(textwrap.dedent(item))
    except yaml.YAMLError as exc:
        raise Refuse(f"{name} decision_log item with a ledger_id is not valid YAML: {exc}") from exc
    if not isinstance(loaded, dict):
        raise Refuse(f"{name} decision_log item with a ledger_id is not a mapping.")
    return cast("dict[str, Any]", loaded)


def check_linked_records(
    sources: list[str], issue: str | None, ledger_db: Path | str | None
) -> str | None:
    """Compare each Decision Log entry that has a ``ledger_id`` with its ledger record.

    MEU-930: the record must exist and agree on ``LEDGER_FIELDS``. An entry without the
    key is not read here, and a grouping's §8 rows have no such key. Returns an OK note,
    or None when no entry is linked.

    Raises:
        Refuse: ``ledger_db_missing`` (a linked entry and no ``--ledger-db``),
            ``ledger_missing:<id>`` or ``ledger_differs:<id>:<field>``.
        FailClosed: ``ledger_db_unreadable:<reason>``.
    """
    linked: list[dict[str, Any]] = []
    for path in sources:
        for item in _ledger_source_items(path, issue):
            if item_key(item, "ledger_id") is not None:
                linked.append(_ledger_entry(item, Path(path).name))
    if not linked:
        return None
    if ledger_db is None:
        raise Refuse("ledger_db_missing")
    records = _ledger_records(Path(ledger_db))
    for entry in linked:
        ledger_id = _ledger_text(entry["ledger_id"])
        record = records.get(ledger_id) if isinstance(ledger_id, str) else None
        if record is None:
            raise Refuse(f"ledger_missing:{ledger_id}")
        for field in LEDGER_FIELDS:
            value = _ledger_value(field, entry.get(field))
            same = value == _ledger_value(field, record[field])
            if field in LEDGER_REQUIRED_FIELDS and value is None:
                same = False
            if not same:
                raise Refuse(f"ledger_differs:{ledger_id}:{field}")
    return f"{len(linked)} linked decision(s) agree with the ledger"


def _refuse_unfilled(text: str, path: str) -> None:
    """Refuse a reflection that still holds a marker of the template."""
    found = [marker for marker in UNFILLED if marker in text]
    if found:
        raise Refuse(
            f"reflection {path} still contains {len(found)} unfilled template "
            f"marker(s): {', '.join(repr(f) for f in found[:4])}"
            + (" ..." if len(found) > 4 else "")
            + ". A copied-but-unfilled reflection satisfies every structural check "
            "here, which is why the markers are checked directly."
        )


def _coverage_block(text: str, path: str, schema_path: str | None) -> tuple[str, list[str]]:
    """The Instruction Coverage block, with the schema's required fields checked in it."""
    notes: list[str] = []
    # Looked for inside the fenced YAML block, not anywhere in the document. A
    # field name that appears only in the surrounding prose is a mention, not an
    # emission, and the aggregator reads the block.
    fences = YAML_FENCE.findall(text)
    if not fences:
        raise Refuse(
            f"reflection {path} has no fenced ```yaml block. The Instruction "
            f"Coverage section is defined as exactly one such block; without it "
            f"there is nothing for the aggregator to read."
        )
    block = max(fences, key=len)
    if schema_path:
        required = schema_required_fields(read_text(schema_path, "reflection schema"), schema_path)
        absent = [k for k in required if not re.search(rf"^{re.escape(k)}:", block, re.MULTILINE)]
        if absent:
            raise Refuse(
                f"reflection {path} omits {len(absent)} required field(s) from "
                f"{schema_path}: {', '.join(absent[:8])}"
                + (" ..." if len(absent) > 8 else "")
            )
        notes.append(f"all {len(required)} required schema field(s) emitted")
    return block, notes


def _check_rule_dispositions(text: str, path: str) -> list[str]:
    """Patterns to ADD/DROP need a RULE line, and each RULE needs its SOURCE line."""
    # Dispositions need a durable home. "Patterns to ADD/DROP" is where a reflection
    # decides something; `## Next Session Design Rules` is the only part of the
    # template that carries a decision into the next session. A reflection that
    # names patterns and writes no rule has produced observations and changed
    # nothing -- and it passes every section check, because the rules heading is
    # present and its body is empty.
    patterns = []
    for heading in ("### Patterns to ADD", "### Patterns to DROP"):
        for cell in re.findall(rf"{re.escape(heading)}\n(.*?)(?=\n#|\Z)", text, re.DOTALL):
            patterns += [
                line for line in cell.splitlines()
                if re.match(r"^\s*\d+\.\s+\S", line) and not PLACEHOLDER.search(line)
            ]
    rules = RULE_LINE.findall(text)
    if patterns and not rules:
        raise Refuse(
            f"reflection {path} names {len(patterns)} pattern(s) to ADD/DROP but "
            f"records no 'RULE-N:' under '## Next Session Design Rules'. A pattern "
            f"with no rule has no durable home: nothing carries it past this "
            f"session, and the observation is lost while the reflection reads as "
            f"complete."
        )
    if not rules:
        return ["no patterns raised, no design rules required"]
    # Each rule needs its SOURCE line: an unsourced rule is the "uncited best
    # practice" this framework rejects everywhere else (AV-6).
    blocks = re.findall(r"^RULE-\d+:.*?(?=^RULE-\d+:|\Z)", text, re.MULTILINE | re.DOTALL)
    unsourced = [b.splitlines()[0] for b in blocks if not re.search(r"^SOURCE:\s*\S", b, re.MULTILINE)]
    if unsourced:
        raise Refuse(
            f"reflection {path} has {len(unsourced)} design rule(s) with no "
            f"SOURCE line: {'; '.join(u[:60] for u in unsourced[:3])}. An "
            f"uncited rule is the 'best practice' the review checklist rejects "
            f"(AV-6) -- name the signal that produced it."
        )
    return [f"{len(rules)} design rule(s), all sourced"]


def _check_decisions_log_filled(text: str, path: str) -> None:
    """Refuse a Decisions Log that still holds the template example line."""
    # The Decisions Log is a short list of reversible choices with links, or None.
    # The template's example line left in place is not a list of choices.
    log = re.search(r"^### Decisions Log\n(?P<body>.*?)(?=^##+ |\Z)", text, re.MULTILINE | re.DOTALL)
    if log is not None and "_{" in log.group("body"):
        raise Refuse(
            f"reflection {path} Decisions Log still holds the template example; list the "
            f"reversible choices with links, or write None. (human-decision-protocol.md §6)."
        )


def check_reflection(
    text: str,
    path: str,
    template_path: str | None,
    schema_path: str | None,
    decision_sources_paths: list[str] | None = None,
    decision_issue: str | None = None,
    *,
    task: str | Path | None = None,
    require_residue: bool = False,
    final: bool = False,
) -> list[str]:
    """Check a reflection by its ``template_version``: V3_CONTRACT for v3, else v2.

    TASK is the plan's ``task.md`` for the v3 outcome check; None reads it from the
    reflection's ``plan_source``. REQUIRE_RESIDUE needs a filled residue ledger (the
    ``--require-residue`` flag and every ``--stage``). FINAL adds the ``--stage final``
    checks. A v2 reflection ignores the three.
    """
    version = reflection_version(text)
    if version not in (REFLECTION_V2, REFLECTION_V3):
        raise Refuse(
            f"reflection_version_unknown: {version} ({path}). The template_version key "
            f"selects the contract, and only {REFLECTION_V2} and {REFLECTION_V3} exist."
        )
    template = read_text(template_path, "reflection template") if template_path else None
    template_version = reflection_version(template) if template is not None else None
    if template_version is not None and template_version not in (REFLECTION_V2, REFLECTION_V3):
        raise Refuse(f"reflection_version_unknown: template {template_version} ({template_path})")
    if template is not None and template_version == REFLECTION_V3:
        for marker in REFLECTION_V3_TEMPLATE_MARKERS:
            if marker not in template:
                raise Refuse(f"reflection template missing {marker} ({template_path})")
    if version == REFLECTION_V3:
        return _check_reflection_v3(
            text,
            path,
            schema_path,
            decision_sources_paths,
            decision_issue,
            task=task,
            require_residue=require_residue,
            final=final,
        )

    notes = []

    # Checked before anything else. Every other arm below passes on a fresh copy of
    # the template -- the headings are all there and the fenced YAML block is
    # complete -- so an unfilled reflection is the one input that would otherwise
    # sail through the whole gate.
    _refuse_unfilled(text, path)

    if template is not None:
        if template_version == REFLECTION_V3:
            # A v2 reflection under the v3 template keeps the v2 contract.
            required = list(V2_HEADINGS)
            origin = "the v2 contract"
        else:
            headings = re.findall(r"^##+ .+$", template, re.MULTILINE)
            # Placeholder headings in the template are prompts, not required sections.
            required = [h for h in headings if not PLACEHOLDER.search(h)]
            origin = str(template_path)
        absent = [h for h in required if h not in text]
        if absent:
            raise Refuse(
                f"reflection {path} is missing {len(absent)} section(s) present in "
                f"{origin}: {', '.join(a.strip('# ') for a in absent[:6])}"
                + (" ..." if len(absent) > 6 else "")
            )
        notes.append(f"all {len(required)} template section(s) present")

    if schema_path:
        notes += _coverage_block(text, path, schema_path)[1]

    notes += _check_rule_dispositions(text, path)
    _check_decisions_log_filled(text, path)
    # human-decision-protocol.md §6: the stage logs hold the one record of each
    # decision; read them so a blank, pending or non-text entry is refused.
    if decision_sources_paths:
        notes.append(check_decisions_log(decision_sources_paths, decision_issue))
    return notes


def _section_lines(text: str, heading: str) -> list[str]:
    """The lines after the HEADING line, up to the next heading line (or the end)."""
    lines = text.splitlines()
    try:
        start = lines.index(heading) + 1
    except ValueError:
        return []
    out: list[str] = []
    for line in lines[start:]:
        if line.startswith("#"):
            break
        out.append(line)
    return out


def _check_v3_questions(text: str) -> None:
    """Each of V3_QUESTIONS is present, in its place, with a nonblank answer."""
    lines = _section_lines(text, "### Session Questions")
    for number, title in enumerate(V3_QUESTIONS, start=1):
        start = re.compile(rf"^\s*{number}\.\s+\*\*{re.escape(title)}:\*\*")
        index = next((i for i, line in enumerate(lines) if start.match(line)), None)
        if index is None:
            raise Refuse(f"question_missing:{number} ({title})")
        answer: list[str] = []
        for line in lines[index + 1 :]:
            if QUESTION_START_RE.match(line):
                break
            answer.append(line)
        if not HTML_COMMENT_RE.sub("", "\n".join(answer)).strip():
            raise Refuse(f"question_unanswered:{number} ({title})")


def _check_v3_rules(text: str) -> int:
    """Each RULE-n block of the design rules holds RULE_FIELDS with allowed values."""
    section = "\n".join(_section_lines(text, "## Next Session Design Rules")) + "\n"
    count = 0
    for fence in RULE_FENCE_RE.finditer(section):
        body = fence.group("body").splitlines()
        rule = re.match(r"(RULE-\d+):", body[0]) if body else None
        if rule is None:
            continue
        count += 1
        name = rule.group(1)
        fields: dict[str, str] = {}
        for line in body[1:]:
            key, sep, value = line.partition(":")
            if sep and key.strip() in RULE_FIELDS:
                fields[key.strip()] = value.strip()
        for key in RULE_FIELDS:
            if key not in fields:
                raise Refuse(f"rule_field_missing:{name}:{key}")
        if RULE_DESTINATION_RE.match(fields["DESTINATION"]) is None:
            raise Refuse(f"rule_destination_bad:{name}: {fields['DESTINATION']!r}")
        if RULE_SUPERSEDES_RE.match(fields["SUPERSEDES"]) is None:
            raise Refuse(f"rule_supersedes_bad:{name}: {fields['SUPERSEDES']!r}")
    return count


def _yaml_session_outcome(block: str) -> str | None:
    """``session.outcome`` of the Instruction Coverage block, or None when it has none."""
    match = SESSION_BLOCK_RE.search(block)
    if match is not None:
        found = re.search(r"^[ \t]+outcome:[ \t]*(?P<value>[^#\n]*)", match.group("body"), re.MULTILINE)
    else:
        flow = SESSION_FLOW_RE.search(block)
        found = (
            re.search(r"(?:^|,)\s*outcome:\s*(?P<value>[^,]*)", flow.group("body"))
            if flow is not None
            else None
        )
    if found is None:
        return None
    return found.group("value").strip().strip("\"'").strip() or None


def _v3_task_path(text: str, path: str, task: str | Path | None) -> Path:
    """TASK, else the ``task.md`` next to the reflection's ``plan_source``."""
    if task is not None:
        return Path(task)
    raw = frontmatter(text, f"reflection {path}").get("plan_source", "").strip()
    if not raw:
        raise Refuse("task_missing: no --task and no plan_source in the frontmatter")
    return _CORE_ROOT / Path(raw).parent / "task.md"


def _check_reflection_v3(
    text: str,
    path: str,
    schema_path: str | None,
    decision_sources_paths: list[str] | None,
    decision_issue: str | None,
    *,
    task: str | Path | None,
    require_residue: bool,
    final: bool,
) -> list[str]:
    """V3_CONTRACT: the answers, the headings, the rules, the YAML, the blocks, the outcome."""
    facts_tool = _module("reflection_facts")
    if "_Answer here_" in text:
        raise Refuse(f"answer_placeholder: reflection {path} still holds '_Answer here_'")
    _refuse_unfilled(text, path)
    for heading in V3_HEADINGS:
        if re.search(rf"(?m)^{re.escape(heading)}[ \t]*$", text) is None:
            raise Refuse(f"heading_missing:{heading} ({path})")
    notes = [f"all {len(V3_HEADINGS)} v3 heading(s) present"]
    _check_v3_questions(text)
    notes.append(f"all {len(V3_QUESTIONS)} session question(s) answered")
    _check_decisions_log_filled(text, path)
    notes += _check_rule_dispositions(text, path)
    rules = _check_v3_rules(text)
    notes.append(f"{rules} v3 rule block(s) complete")
    block, schema_notes = _coverage_block(text, path, schema_path)
    notes += schema_notes

    state = facts_tool.facts_state(text)
    if state != "ok":
        raise Refuse(f"facts_hand_edited: the facts block is {state}")
    try:
        facts = facts_tool.find_block(text, facts_tool.FACTS_BEGIN, facts_tool.FACTS_END_RE)
    except facts_tool.FactsError as exc:
        raise Refuse(f"facts_hand_edited: {exc}") from exc
    if facts is None:
        raise Refuse("facts_hand_edited: the facts block is missing")
    task_path = _v3_task_path(text, path, task)
    if not task_path.is_file():
        raise Refuse(f"task_missing: {task_path}")
    row = FACTS_OUTCOME_RE.search(facts.body(text))
    if row is None:
        raise Refuse("outcome_mismatch: the facts block has no Outcome row")
    recorded, cutoff = row.group("outcome"), row.group("cutoff")
    task_text = _read(task_path)
    computed, _detail = facts_tool.outcome_of(task_text, cutoff)
    if computed != recorded:
        raise Refuse(f"outcome_mismatch: the facts say {recorded}, task.md gives {computed}")
    stated = _yaml_session_outcome(block)
    if stated != recorded:
        raise Refuse(f"outcome_mismatch: the YAML says {stated}, the facts say {recorded}")
    notes.append(f"facts block intact; outcome {recorded} at cutoff {cutoff}")
    if final:
        rows = facts_tool.task_rows(task_text)
        last = rows[-1].row_id if rows else None
        if cutoff != last:
            raise Refuse(f"facts_stale: the facts cutoff is {cutoff}, the last row is {last}")

    residue = facts_tool.residue_state(text)
    if residue == "missing":
        raise Refuse("residue_missing")
    if residue == "hand_edited":
        raise Refuse("residue_hand_edited")
    if residue != "ok" and require_residue:
        raise Refuse("residue_pending: run RESIDUE_FILL (H2-3d)")
    if final:
        ledger = facts_tool.find_block(text, facts_tool.RESIDUE_BEGIN, facts_tool.RESIDUE_END_RE)
        open_items = [
            item.path
            for item in (facts_tool.parse_residue(ledger.body(text)) if ledger is not None else [])
            if item.fate == "remove-at COMMIT"
        ]
        if open_items:
            raise Refuse(f"residue_unresolved: run RESIDUE_FINAL (H2-6) for {open_items}")
    notes.append(f"residue ledger {residue}")
    # human-decision-protocol.md §6: the stage logs hold the one record of each decision.
    if decision_sources_paths:
        notes.append(check_decisions_log(decision_sources_paths, decision_issue))
    return notes


# ---------------------------------------------------------------------- dispatch


def run(args: argparse.Namespace) -> list[str]:
    """Dispatch to exactly one check. Returns the OK notes, or raises."""
    selected = [
        bool(args.review),
        bool(args.reflection),
        bool(args.handoff or args.plan),
    ]
    if sum(selected) != 1:
        raise Usage(
            "choose exactly one artifact family per invocation: --handoff/--plan, or "
            "--review, or --reflection. Mixing them in one call makes a single exit "
            "code stand for several independent checks, and the receipt no longer "
            "says which one failed."
        )

    if args.review:
        if args.review_state_only and args.review_state_receipt:
            raise Usage(
                "--review-state-only writes a receipt and --review-state-receipt reads "
                "one; passing both leaves it ambiguous which is authoritative."
            )
        if not args.review_state_only and not args.review_state_receipt:
            raise Usage(
                "--review needs either --review-state-only (parse and write the state "
                "receipt) or --review-state-receipt PATH (decide approval from it)."
            )
        if args.max_review_rounds is None:
            raise Usage("--review requires --max-review-rounds N.")
        if args.max_review_rounds < 1:
            raise Usage("--max-review-rounds must be at least 1.")
        if args.expected_review_mode and args.expected_review_mode not in REVIEW_MODES:
            raise Usage(
                f"--expected-review-mode must be one of {', '.join(REVIEW_MODES)}."
            )
        text = read_text(args.review, "review file")
        if args.review_state_only:
            if not args.output:
                raise Usage(
                    "--review-state-only requires --output PATH: the next stage reads "
                    "approval from that receipt, so there is no useful in-memory-only "
                    "form of this check."
                )
            state, notes = check_review_state(
                text,
                args.review,
                args.expected_review_mode,
                args.expected_target_plan,
                args.max_review_rounds,
            )
            write_state(args.output, state)
            return notes + [f"state receipt written to {args.output}"]
        state = read_state(args.review_state_receipt)
        return check_approved_state(
            text,
            args.review,
            state,
            args.expected_review_mode,
            args.expected_target_plan,
            args.max_review_rounds,
        )

    if getattr(args, "require_residue", False) and not args.reflection:
        raise Usage(
            "--require-residue checks the residue ledger of a v3 reflection; pass "
            "--reflection PATH."
        )

    if (args.decision_source or args.decision_issue) and not args.reflection:
        raise Usage(
            "--decision-source/--decision-issue read the stage logs of a closeout and "
            "check the reflection's Decisions Log; pass --reflection PATH."
        )

    if args.reflection:
        if not args.reflection_template and not args.reflection_schema:
            raise Usage(
                "--reflection needs --reflection-template and/or --reflection-schema. "
                "With neither, the only thing left to check is that the file is "
                "non-empty, which is not a gate."
            )
        if args.decision_issue and not args.decision_source:
            raise Usage(
                "--decision-issue names whose enrichment.decision_log to read; it needs "
                "a known-issues file passed with --decision-source."
            )
        text = read_text(args.reflection, "reflection")
        # A v3 reflection may name its --task (else its plan_source gives it), and
        # H2-3d adds --require-residue (MEU-982).
        return check_reflection(
            text,
            args.reflection,
            args.reflection_template,
            args.reflection_schema,
            args.decision_source,
            args.decision_issue,
            task=getattr(args, "task", None),
            require_residue=bool(getattr(args, "require_residue", False)),
        )

    # handoff family
    if args.handoff_structure_only:
        if not args.handoff:
            raise Usage("--handoff-structure-only requires --handoff PATH.")
        if args.plan:
            raise Usage(
                "--handoff-structure-only ignores --plan; drop one so the receipt says "
                "which check ran."
            )
        text = read_text(args.handoff, "handoff")
        return check_handoff_structure(text, args.handoff)

    if not (args.handoff and args.plan):
        raise Usage("this check requires both --handoff PATH and --plan PATH.")
    handoff_text = read_text(args.handoff, "handoff")
    plan_text = read_text(args.plan, "plan")

    if args.ac_coverage_only:
        return check_ac_coverage(handoff_text, args.handoff, plan_text, args.plan)

    notes = check_handoff_structure(handoff_text, args.handoff)
    notes += check_handoff_binding(handoff_text, args.handoff, args.plan)
    notes += check_ac_coverage(handoff_text, args.handoff, plan_text, args.plan)
    notes += check_blocked_rows(handoff_text, args.handoff)
    return notes


# ----------------------------------------------------------------- closeout stages
#
# The run-parameters closeout (R§4.6 "Check-by-stage matrix"): ``--stage`` runs fifteen
# checks over the whole closeout set and reports each on its own, so one defect never
# hides another. Each check raises Refuse (or FailClosed) for its defect and
# ``validate_stage`` records it as that check's failure. A legacy plan, one whose task
# carries no ``run_parameters`` block, never reads the run's store.

#: The closeout's own core directory: the root of the citation baseline.
_CORE_ROOT = Path(__file__).resolve().parent.parent


def _module(name: str) -> Any:
    """A sibling tool module, imported as ``tools.<name>`` when this one is."""
    return importlib.import_module(f"tools.{name}" if __package__ == "tools" else name)


def _rp() -> Any:
    """``run_parameters``, imported only when a stage needs it: it requires PyYAML."""
    return _module("run_parameters")


def screen_worker_changes(
    paths: Sequence[str], pins: Sequence[str], plan_slug: str
) -> list[tuple[str, str]]:
    """``SCREEN_RULE`` at C4: the worker's changes that fail the screen.

    ``paths`` are the repository-relative POSIX paths of the worker's own changes (the
    clone diff against its base, without the status records that the closeout tools
    write), ``pins`` the pinned paths and ``plan_slug`` the plan folder name. Each
    failing path comes back with its reason (``completion_preflight.screen_paths``); the
    C4 form also passes the session's own ``-implementation-critical-review.md``.

    Raises:
        ValueError: ``plan_slug`` is not one plan folder name (``plan_slug_bad``).
    """
    return screen_paths(paths, pins, plan_slug, review=True)


#: The run-parameters policy whose ``components`` keys are the pinned paths (C4 screen).
SCREEN_POLICY = Path(".agent") / "run-parameters.policy.json"
#: The grouping folder: a changed grouping file is a status record only while the
#: session's ``owns`` stay the same (``STATUS_RECORDS``).
SCREEN_GROUPING_ROOT = ".agent/context/grouping/"
#: The ``--screen-c4`` flags that the mode needs.
SCREEN_C4_FLAGS = ("repo", "plan_slug", "grouping", "session", "base", "commit")


def _status_records() -> list[str]:
    """``STATUS_RECORDS``: the ``commit_batch.POST_GATE_PATHS`` entries without ``{plan}``.

    The import is lazy, because ``commit_batch`` is a large module that only the
    ``--screen-c4`` mode needs.
    """
    commit_batch = _module("commit_batch")

    return [
        entry
        for entry in commit_batch.POST_GATE_PATHS
        if commit_batch.PLAN_TOKEN not in entry
    ]


def _record_match(path: str, entry: str) -> bool:
    """True when ``path`` is under the folder ``entry`` (a ``/`` end) or matches it.

    In ``entry``, ``*`` stands for one or more characters other than ``/``.
    """
    if entry.endswith("/"):
        return path.startswith(entry)
    pattern = "[^/]+".join(re.escape(part) for part in entry.split("*"))
    return re.fullmatch(pattern, path) is not None


def _git_out(repo: Path, *args: str) -> bytes | None:
    """The stdout bytes of ``git -C repo <args>``, or None when git fails."""
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _session_owns_at(
    repo: Path, ref: str, path: str, session: str
) -> tuple[str, ...] | str:
    """The ``owns`` of ``session`` in the grouping file ``path`` at ``ref``.

    A file that is absent at ``ref``, has no ownership block or does not list the
    session gives a reason text in place of the list, so two states compare equal only
    when both give the same list or the same reason.
    """
    lanes = _module("lanes")

    raw = _git_out(repo, "show", f"{ref}:{path}")
    if raw is None:
        return "absent"
    try:
        text = raw.decode("utf-8")
        block = lanes._ownership_block(
            text, Path(path), lanes.SESSION_OWNERSHIP_HEADING
        )
        specs = lanes.parse_session_spec(block)
    except UnicodeDecodeError:
        return "not_utf8"
    except lanes.Refusal as exc:
        return f"refused:{exc.reason}"
    for spec in specs:
        if spec.session == session:
            return tuple(spec.owns)
    return "no_session"


def _screen_pins(repo: Path) -> list[str] | None:
    """The ``components`` keys of the run-parameters policy, or None when unreadable."""
    try:
        data = json.loads((repo / SCREEN_POLICY).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    components = data.get("components") if isinstance(data, dict) else None
    return [str(key) for key in components] if isinstance(components, dict) else None


def screen_c4_lines(
    repo: Path, plan_slug: str, grouping: str, session: str, base: str, commit: str
) -> list[str]:
    """``--screen-c4``: the screen of a worker's own changes.

    The changes are ``git diff --name-only --no-renames -z <base> <commit>`` in
    ``repo`` without ``STATUS_RECORDS``. A grouping file is a status record only when
    the ``owns`` of ``session`` are the same at ``base`` and ``commit``; else it fails
    with ``owns_changed``. The other paths go through ``screen_worker_changes`` with the
    pins of the run-parameters policy. The result is ``screen_ok paths=<n>``, or one
    ``screen_bad:<path>:<reason>`` line for each failing path; a fault of the run is
    ``screen_bad:-:<reason>`` (``plan_slug_bad``, ``policy_bad`` or ``git_failed``).
    ``grouping`` names the grouping file of the session; any grouping file is checked.
    """
    del grouping  # the owns check reads each changed grouping file
    raw = _git_out(repo, "diff", "--name-only", "--no-renames", "-z", base, commit)
    if raw is None:
        return ["screen_bad:-:git_failed"]
    try:
        changed = [item for item in raw.decode("utf-8").split("\0") if item]
    except UnicodeDecodeError:
        return ["screen_bad:-:git_failed"]
    pins = _screen_pins(repo)
    if pins is None:
        return ["screen_bad:-:policy_bad"]
    records = _status_records()
    bad: list[str] = []
    paths: list[str] = []
    for path in changed:
        if path.startswith(SCREEN_GROUPING_ROOT):
            if _session_owns_at(repo, base, path, session) != _session_owns_at(
                repo, commit, path, session
            ):
                bad.append(f"screen_bad:{path}:owns_changed")
            continue
        if any(_record_match(path, entry) for entry in records):
            continue
        paths.append(path)
    try:
        failing = screen_worker_changes(paths, pins, plan_slug)
    except ValueError:
        return ["screen_bad:-:plan_slug_bad"]
    bad += [f"screen_bad:{path}:{reason}" for path, reason in failing]
    return bad or [f"screen_ok paths={len(paths)}"]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise Refuse(message)


def _read(path: Path | str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise Refuse(f"missing or unreadable file: {path}") from exc


def _json_load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(_read(path))
    except json.JSONDecodeError as exc:
        raise Refuse(f"invalid JSON: {path}: {exc}") from exc
    _require(isinstance(data, dict), f"JSON root must be object: {path}")
    return data


def _yaml_load(text: str, *, label: str) -> dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:
        raise FailClosed(f"PyYAML is required to read the {label}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise Refuse(f"{label} is not valid YAML: {exc}") from exc
    _require(isinstance(data, dict), f"{label} YAML root must be object")
    return data


def _frontmatter_data(text: str, *, label: str) -> dict[str, Any]:
    """A markdown file's YAML frontmatter as a mapping; ``{}`` when it has none."""
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    return _yaml_load(text[4:end], label=f"{label} frontmatter")


# -- task rows

TASK_ROW_ID_PATTERN = r"\d+[A-Za-z]?(?:-[\dA-Za-z]+)*|[A-Z][\dA-Z]*(?:-[\dA-Za-z]+)*"
TASK_ROW_RE = re.compile(
    rf"^\| (?P<id>{TASK_ROW_ID_PATTERN}) \|"
    r"(?:[^|]*\|){3,}"
    r" *`?(?P<status>\[[ x/B/]+\])`? *\|$"
)
DEFAULT_CLOSEOUT_REQUIRED_ROWS = frozenset({"H1-7", "H2-1", "H2-2", "H2-3", "H2-4", "H2-5"})
#: ``C_SETS``: the closeout rows a ``c5`` task needs, the C form of
#: ``DEFAULT_CLOSEOUT_REQUIRED_ROWS``. The row formats themselves are defined once, in
#: ``completion_preflight`` (``closeout_format``).
C_CLOSEOUT_REQUIRED_ROWS = frozenset({"C2", "C3", "C4"})
#: The refusal token of ``RP_BLOCK_RULE``: a ``c5`` task carries no ``run_parameters``.
C_FORMAT_RUN_PARAMETERS_TOKEN = "c_format_with_run_parameters"
_ROW_NUMBER = re.compile(r"[0-9]+")


def _parse_row_ids(row_spec: str, known: Collection[str] = ()) -> set[str]:
    """Row ids named by a comma list of ids and ascending ``a-b`` ranges.

    A digit pair ``a-b`` that is itself a row id of the task (``known``, e.g. the
    MEU-numbered ``622-1``) is that one row; otherwise it is the range ``a..b``, and
    a descending pair is refused rather than read as an empty selection. A pair that
    names a row while the rows of its range also exist is refused as ambiguous.
    Only ASCII digits count, so ``int`` never sees a character it cannot read.
    """
    wanted: set[str] = set()
    for part in row_spec.split(","):
        part = part.strip()
        pieces = part.split("-", 1)
        if len(pieces) == 2 and all(_ROW_NUMBER.fullmatch(piece) for piece in pieces):
            start, end = int(pieces[0]), int(pieces[1])
            span = {str(i) for i in range(start, end + 1)}
            if part in known:
                _require(
                    not span & set(known),
                    f"ambiguous row id {part}: it names a task row and the rows "
                    f"{sorted(span & set(known), key=_row_id_sort_key)} of the range "
                    f"{start}..{end}",
                )
                wanted.add(part)
                continue
            _require(start <= end, f"descending row range {part} (no task row is named {part})")
            wanted.update(span)
        elif part:
            wanted.add(part)
    return wanted


def _task_row_ids(text: str) -> set[str]:
    """Every row id ``TASK_ROW_RE`` finds in a task file."""
    return {match.group("id") for line in text.splitlines() if (match := TASK_ROW_RE.match(line))}


def _row_id_sort_key(value: str) -> tuple[int, int, str]:
    """Numeric ids first, in number order, then the others by text."""
    return (0, int(value), "") if _ROW_NUMBER.fullmatch(value) else (1, 0, value)


def _blocked_detail(problems: dict[str, list[str]]) -> str:
    """Render per-row ``[B]`` problems for the failure message (empty when none)."""
    parts = [f"{row_id}: {'; '.join(found)}" for row_id, found in problems.items()]
    return f" ({' | '.join(parts)})" if parts else ""


def _row_format(text: str) -> str:
    """Return the closeout row format of a task text (``FORMAT_RULE``).

    Raises:
        Refuse: The task holds both row formats (``closeout_format_mixed``).
    """
    try:
        return closeout_format(_task_row_ids(text))
    except CloseoutFormatError as exc:
        raise Refuse(str(exc)) from exc


def _closeout_required_rows(task: Path) -> set[str]:
    """The closeout rows a task needs: its ``closeout_required_rows`` override, or the
    default set of its row format (``C_CLOSEOUT_REQUIRED_ROWS`` for ``c5``).

    Raises:
        Refuse: The task holds both row formats (``closeout_format_mixed``).
    """
    text = _read(task)
    row_format = _row_format(text)
    override = _frontmatter_data(text.replace("\r\n", "\n"), label="task").get(
        "closeout_required_rows"
    )
    if isinstance(override, str) and override.strip():
        return _parse_row_ids(override, _task_row_ids(text))
    if row_format == FORMAT_C5:
        return set(C_CLOSEOUT_REQUIRED_ROWS)
    return set(DEFAULT_CLOSEOUT_REQUIRED_ROWS)


def _split_markdown_row(line: str) -> list[str]:
    """Split a markdown table row on unescaped pipes."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [part.strip().replace("\\|", "|") for part in re.split(r"(?<!\\)\|", body)]


# -- Validation cells that cannot fail (VACUOUS_DELIVERABLE_READ)

_TASK_ROW_ID_RE = re.compile(rf"^(?:{TASK_ROW_ID_PATTERN})$")
_FAIL_ASSERT_RE = re.compile(
    r"throw|Should|ValidationError|_validate_|--check|pytest|vitest|"
    r"Invoke-Pester|FailedCount|if\s*\(\s*-not|sys\.exit|"
    # An explicit non-zero exit (`-notmatch … { …; exit 1 }`) is a failing assertion.
    r"\bexit\s+[1-9]\d*\b"
)
_REPO_READ_RE = re.compile(
    r"(?:Get-Content|Get-ChildItem|(?<![A-Za-z_])(?:cat|type)(?![A-Za-z_]))"
    r"(?:\s+-\w+)*\s+"
    r"['\"]?(docs[/\\]|\.agent[/\\]|packages[/\\]|ui[/\\]|tests[/\\]|tools[/\\])",
    re.IGNORECASE,
)


def _receipt_display_re() -> re.Pattern[str]:
    """``Get-Content`` of the receipts folder: showing a receipt, not reading the repo."""
    scratch = _module("check_temp_citations").scratch_path_re().pattern
    return re.compile(rf"Get-Content\s+(?:-\w+\s+)*['\"]?(?:{scratch})", re.IGNORECASE)


def _decode_validation_cell(cell: str) -> str:
    text = cell.strip()
    if len(text) >= 2 and text.startswith("`") and text.endswith("`"):
        text = text[1:-1]
    return text


def _is_vacuous_deliverable_read(text: str) -> bool:
    """True when a Validation cell reads a repo path and cannot fail.

    Showing a receipt (``Get-Content`` of the receipts folder) is not a repo read, and
    a FAIL_ASSERT token means the cell can fail even if it also reads a repo path.
    """
    if _FAIL_ASSERT_RE.search(text):
        return False
    if _receipt_display_re().search(text) and not _REPO_READ_RE.search(text):
        return False
    return _REPO_READ_RE.search(text) is not None


def validate_task_validation_gates(task: Path) -> None:
    """Refuse Validation cells that only read a repo path with no FAIL_ASSERT.

    VACUOUS_DELIVERABLE_READ is a Get-Content / Get-ChildItem / cat / type of docs/,
    .agent/, packages/, ui/, tests/ or tools/ with no throw / Should /
    ValidationError / _validate_ / --check / pytest / vitest / Invoke-Pester /
    FailedCount / if (-not / sys.exit / a non-zero ``exit N``. A cell like that
    reports success whatever the file holds.
    """
    val_idx: int | None = None
    offenders: list[str] = []
    for line in _read(task).splitlines():
        if not line.startswith("|"):
            val_idx = None
            continue
        cells = _split_markdown_row(line)
        if not cells:
            continue
        if "Validation" in cells and cells[0] in {"#", "ID"}:
            val_idx = cells.index("Validation")
            continue
        if all(re.fullmatch(r":?-{3,}:?", cell or "-") for cell in cells):
            continue
        row_id = cells[0]
        if not _TASK_ROW_ID_RE.match(row_id):
            continue
        index = 4 if val_idx is None else val_idx
        if index < len(cells) and _is_vacuous_deliverable_read(_decode_validation_cell(cells[index])):
            offenders.append(row_id)
    _require(
        not offenders,
        "VACUOUS_DELIVERABLE_READ: Validation cell reads a repo path with no "
        f"FAIL_ASSERT (VACUOUS_H23_FIXTURE class): {offenders}",
    )


# -- task [B] rows: the task-file contract (### B-<row> block)
#
# A task row's evidence lives in a ``### B-<row id>`` block of the task file; the
# handoff contract of ``blocked_evidence_problems`` (a linked follow-up and a Reason
# line on the row) is the other accepted form. A row is accepted when either holds.

_FOLLOWUP_RE = re.compile(r"follow[-_ ]?up", re.IGNORECASE)
_COMMAND_FENCE_INFO = frozenset({"powershell", "pwsh", "bash", "sh"})
_HEADING_1_3 = re.compile(r"^ {0,3}#{1,3}(?:[ \t]|$)")
_FENCE_OPEN = re.compile(r"^ {0,3}(?P<run>`{3,}|~{3,})[ \t]*(?P<info>[^\s`]*)")
_MARKDOWN_LINK = re.compile(r"\[[^\]]+\]\([^)\s]+\)")
_BACKTICKED_PATH = re.compile(r"`(?:[\w.@-]+/)+[\w.@-]*`|`[\w.@-]+\.[A-Za-z0-9]+`")


def _fence_closes(line: str, run: str) -> bool:
    """Whether ``line`` closes a fence opened by ``run`` (CommonMark rules)."""
    stripped = line.strip()
    if len(line) - len(line.lstrip(" ")) > 3 or not stripped:
        return False
    char = run[0]
    length = len(stripped) - len(stripped.lstrip(char))
    return length >= len(run) and stripped == char * length


def _task_block_lines(task_text: str, row_id: str) -> list[str] | None:
    """The lines of the ``### B-<row_id>`` block, or None when it is absent."""
    heading = f"### B-{row_id}"
    lines = task_text.splitlines()
    open_run: str | None = None
    start: int | None = None
    for index, line in enumerate(lines):
        if open_run is not None:
            if _fence_closes(line, open_run):
                open_run = None
            continue
        opener = _FENCE_OPEN.match(line)
        if opener:
            open_run = opener.group("run")
            continue
        if not _HEADING_1_3.match(line):
            continue
        if start is not None:
            return lines[start:index]
        if line.strip() == heading:
            start = index + 1
    return None if start is None else lines[start:]


def _task_blocked_problems(row_line: str, row_id: str, task_text: str) -> list[str]:
    """Why a task ``[B]`` row's ``### B-<row>`` evidence is not accepted; [] = accepted.

    The block holds either a non-empty command fence and a non-empty ``text`` fence of
    pasted error lines (an external error or a missing dependency), or a ``Decision:``
    line with a markdown link or a backticked path (a human decision). A receipts-folder
    path may appear only inside the command fence: anywhere else it points a reader at
    a file the repository does not keep.
    """
    problems: list[str] = []
    if not _FOLLOWUP_RE.search(row_line):
        problems.append("row carries no linked follow-up")
    if not re.search(rf"(?<![\w-])B-{re.escape(row_id)}(?![\w-])", row_line):
        problems.append(f"row does not cite its evidence block B-{row_id}")
    lines = _task_block_lines(task_text, row_id)
    if lines is None:
        problems.append(f"task file has no `### B-{row_id}` evidence block")
        return problems
    prose: list[str] = []
    fences: list[tuple[str, list[str]]] = []
    run = ""
    current: list[str] | None = None
    for line in lines:
        if current is not None:
            if _fence_closes(line, run):
                current = None
            else:
                current.append(line)
            continue
        opener = _FENCE_OPEN.match(line)
        if opener:
            run = opener.group("run")
            current = []
            fences.append((opener.group("info").lower(), current))
            continue
        prose.append(line)
    filled = [(info, body) for info, body in fences if any(item.strip() for item in body)]
    has_command = any(info in _COMMAND_FENCE_INFO for info, _ in filled)
    has_error = any(info == "text" for info, _ in filled)
    has_decision = any(
        line.strip().startswith("Decision:")
        and (_MARKDOWN_LINK.search(line) or _BACKTICKED_PATH.search(line))
        for line in prose
    )
    if not (has_command and has_error) and not has_decision:
        problems.append(
            f"B-{row_id} holds neither a non-empty command fence plus a non-empty "
            "`text` fence of pasted error lines nor a `Decision:` line with a link"
        )
    scratch = _module("check_temp_citations").scratch_path_re()
    outside = prose + [line for info, body in fences if info not in _COMMAND_FENCE_INFO for line in body]
    if any(scratch.search(line) for line in outside):
        problems.append(
            f"B-{row_id} names a receipts-folder path outside the command fence; paste "
            "the lines and write `<scratch path>` in place of the path"
        )
    return problems


def _blocked_row_problems(row_line: str, row_id: str, task_text: str, task: Path) -> list[str]:
    """[] when either [B] contract accepts the row, else the task-file contract's problems."""
    problems = _task_blocked_problems(row_line, row_id, task_text)
    if not problems:
        return []
    try:
        if not blocked_evidence_problems(row_line, row_id, task_text, task):
            return []
    except (Refuse, FailClosed, ValueError, OSError):
        pass
    return problems


# -- run_parameters carriers (AC-B.13)

RUN_PARAMETERS_CLASSES = frozenset(
    {
        "two-way",
        "one-way-door",
        "product-preference",
        "source-conflict",
        "governance-value",
        "externally-blocked",
    }
)
_MANDATORY_ITEM_RE = re.compile(r"M-(?:1[0-4]|[1-9])")
_SESSION_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _run_parameters_block(block: Any, *, label: str) -> dict[str, Any]:
    """V-0 over one carrier's ``run_parameters`` block (the verifier's own check)."""
    rp = _rp()
    try:
        rp.check_block(block)
    except rp.Refusal as exc:
        raise Refuse(f"RUN_PARAMETERS: {label} run_parameters block is invalid: {exc}") from exc
    return cast("dict[str, Any]", block)


def _decision_log_entries(plan_text: str, *, label: str) -> list[dict[str, Any]]:
    """Every mapping entry of every ```yaml decision_log fence of a plan.

    ``fenced_decision_logs`` runs first, so a malformed or misplaced log is refused by
    the same rules the reflection's reconciliation applies.
    """
    fenced_decision_logs(plan_text, label)
    entries: list[dict[str, Any]] = []
    for fence in FENCE.finditer(plan_text):
        lang = fence.group("lang").strip().lower()
        block = fence_body(fence)
        if lang not in ("yaml", "yml") or DECISION_LOG_KEY.search(block) is None:
            continue
        items = _yaml_load(block, label=f"{label} decision_log block").get("decision_log")
        if isinstance(items, list):
            entries.extend(item for item in items if isinstance(item, dict))
    return entries


def _check_mandatory_and_class(plan_text: str, *, label: str) -> None:
    """The Decision Log's ``mandatory:`` and ``class:`` values of a run-parameters/1 plan."""
    for entry in _decision_log_entries(plan_text, label=label):
        decision_id = entry.get("id")
        if "mandatory" in entry:
            value = entry["mandatory"]
            ok = value == "none" or (
                isinstance(value, list)
                and bool(value)
                and all(isinstance(item, str) and _MANDATORY_ITEM_RE.fullmatch(item) for item in value)
                and len(set(value)) == len(value)
            )
            _require(
                ok,
                f"RUN_PARAMETERS: {label} decision {decision_id} has mandatory "
                f"{value!r}; write `mandatory: [M-n, ...]` with M-1 to M-14, or "
                "`mandatory: none`",
            )
        if "class" in entry:
            _require(
                entry["class"] in RUN_PARAMETERS_CLASSES,
                f"RUN_PARAMETERS: {label} decision {decision_id} has class "
                f"{entry['class']!r}; a run-parameters/1 plan uses the HDP §6 classes "
                f"{sorted(RUN_PARAMETERS_CLASSES)}",
            )


def validate_run_parameters(plan: Path, task: Path, *, grouping: Path | None = None) -> None:
    """Check a plan's ``run_parameters`` carriers (AC-B.13).

    A plan with no ``run_parameters`` block in either frontmatter is a legacy plan and
    passes unchanged. Otherwise both carriers hold a valid block with the same
    authorization; the task equals the plan unless it records a tightening and is
    within it; ``bound_sessions`` is a list of session uuids; the Decision Log uses
    the ``mandatory:`` and ``class:`` vocabulary. With ``grouping``, the plan's
    ``Run parameters:`` line there, when present, bounds the plan in the same way.
    """
    plan_text = _read(plan).replace("\r\n", "\n")
    plan_meta = _frontmatter_data(plan_text, label=f"plan {plan.name}")
    task_meta = _frontmatter_data(_read(task).replace("\r\n", "\n"), label=f"task {task.name}")
    if "run_parameters" not in plan_meta and "run_parameters" not in task_meta:
        return
    rp = _rp()
    _require(
        "run_parameters" in plan_meta and "run_parameters" in task_meta,
        f"RUN_PARAMETERS: {plan} and {task} must both carry a run_parameters block",
    )
    plan_block = _run_parameters_block(plan_meta["run_parameters"], label=str(plan))
    task_block = _run_parameters_block(task_meta["run_parameters"], label=str(task))
    _require(
        plan_block["authorization"] == task_block["authorization"],
        f"RUN_PARAMETERS: {task} authorization differs from {plan}",
    )
    plan_sigma = rp.sigma_of(plan_block)
    task_sigma = rp.sigma_of(task_block)
    if task_sigma != plan_sigma:
        _require(
            task_block["tightened_from"] in ("plan", "grouping") and rp.within(task_sigma, plan_sigma),
            f"RUN_PARAMETERS: {task} run parameters differ from {plan} without a "
            "recorded tightening (tightened_from) within the plan",
        )
    bound = task_meta.get("bound_sessions")
    _require(
        isinstance(bound, list)
        and all(isinstance(item, str) and _SESSION_UUID_RE.fullmatch(item) for item in bound),
        f"RUN_PARAMETERS: {task} bound_sessions must be a list of session uuids",
    )
    if grouping is not None:
        auth = plan_block["authorization"]
        try:
            line = rp.grouping_line_sigma(_read(grouping), str(auth["scope"]["plan"]), auth)
        except rp.Refusal as exc:
            raise Refuse(f"RUN_PARAMETERS: {grouping} Run parameters line is invalid: {exc}") from exc
        if line is not None and line != plan_sigma:
            _require(
                plan_block["tightened_from"] == "grouping" and rp.within(plan_sigma, line),
                f"RUN_PARAMETERS: {plan} run parameters are looser than, or differ "
                f"without a recorded tightening from, the {grouping} line",
            )
    _check_mandatory_and_class(plan_text, label=f"plan {plan.name}")


# -- metrics, context files and AC sets

METRICS_HEADERS = [
    "Date",
    "MEU(s)",
    "Tool Calls",
    "Time to First Green",
    "Tests Added",
    "Codex Findings",
    "Handoff Score",
    "Rule Adherence",
    "Prompt→Commit (min)",
    "Notes",
]


def _row_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _parse_markdown_table(text: str, headers: list[str], *, label: str) -> list[list[str]]:
    lines = text.splitlines()
    header_index = next(
        (i for i, line in enumerate(lines) if line.startswith("|") and _row_cells(line) == headers),
        None,
    )
    if header_index is None:
        raise Refuse(f"{label} table missing headers {headers}")
    _require(header_index + 1 < len(lines), f"{label} table missing separator")
    separator = _row_cells(lines[header_index + 1])
    _require(
        len(separator) == len(headers) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in separator),
        f"{label} table has malformed separator",
    )
    rows: list[list[str]] = []
    for line in lines[header_index + 2 :]:
        if not line.startswith("|"):
            break
        cells = _row_cells(line)
        _require(len(cells) == len(headers), f"{label} table row has wrong column count")
        _require(all(cell and "{" not in cell for cell in cells), f"{label} table has blank/placeholder cell")
        rows.append(cells)
    _require(bool(rows), f"{label} table has no rows")
    return rows


def _is_identifier_attachment(char: str) -> bool:
    return bool(char) and (
        char in {"_", "-"} or char.isalnum() or unicodedata.category(char).startswith("M")
    )


def _extract_standalone_matches(pattern: str, text: str) -> set[str]:
    values: set[str] = set()
    for match in re.finditer(pattern, text):
        previous = text[match.start() - 1] if match.start() else ""
        following = text[match.end()] if match.end() < len(text) else ""
        if not _is_identifier_attachment(previous) and not _is_identifier_attachment(following):
            values.add(match.group(0))
    return values


def _extract_meu_ids(text: str) -> set[str]:
    return _extract_standalone_matches(r"MEU-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", text)


METRICS_REQUEST = "metrics-row "


def _validate_metrics_row(metrics: Path, *, date_value: str, meu: str, handoff: Path | None = None) -> None:
    """TASK-TEMPLATE H2-3: the metrics row, or the lane plan's request for it.

    A lane plan never edits ``metrics``: its handoff carries a ``metrics-row``
    integration request that ``tools/lanes.py land`` applies, so before the land
    the row exists only in the request. When ``handoff`` has such a request, the
    request rows are checked by the same rule; else ``metrics`` is.

    Raises:
        Refuse: the row is missing, repeated or not fully populated.
    """
    requests: list[str] = []
    if handoff is not None:
        lanes = _module("lanes")  # the parser of the requests that the land applies
        requests = [
            request.removeprefix(METRICS_REQUEST)
            for _rid, request in lanes._request_rows(_read(handoff))
            if request.startswith(METRICS_REQUEST)
        ]
    if not requests:
        _check_metrics_rows(_read(metrics), date_value=date_value, meu=meu)
        return
    header = "| " + " | ".join(METRICS_HEADERS) + " |\n|" + "---|" * len(METRICS_HEADERS)
    table = "\n".join([header, *requests]) + "\n"
    _check_metrics_rows(table, date_value=date_value, meu=meu)


def _check_metrics_rows(text: str, *, date_value: str, meu: str) -> None:
    """One fully populated row of ``text``'s metrics table for ``date_value``/``meu``.

    Raises:
        Refuse: no such row, more than one, or a blank or pending cell.
    """
    rows = _parse_markdown_table(text, METRICS_HEADERS, label="metrics")
    matches = [row for row in rows if row[0] == date_value and meu in _extract_meu_ids(row[1])]
    _require(len(matches) == 1, "metrics must contain one exact date/MEU row")
    _require(
        all(cell.strip() and cell.strip().lower() != "pending" for cell in matches[0]),
        "metrics row must be fully populated",
    )


def _meu_args(value: list[str] | str | None) -> list[str]:
    """The MEUs of a closeout run: ``--meu`` repeats, and a caller may pass one ``str``."""
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


def _issue_args(value: list[str] | str | None) -> list[str]:
    """The resolved issues of a closeout run: ``--issue`` repeats, and a caller may pass one ``str``.

    An empty value names no issue.
    """
    if value is None:
        return []
    return [item for item in ([value] if isinstance(value, str) else value) if item]


def _args_plan(args: argparse.Namespace) -> str | None:
    """The plan slug of a run: ``--plan-slug``, else the ``--plan`` folder name, else None."""
    slug = getattr(args, "plan_slug", None)
    if slug:
        return str(slug)
    plan = getattr(args, "plan", None)
    return Path(plan).parent.name if plan else None


def _validate_metrics_rows(args: argparse.Namespace) -> None:
    """One metrics row per ``--meu``; with no ``--meu``, the check of a missing row."""
    for meu in _meu_args(args.meu) or [""]:
        _validate_metrics_row(Path(args.metrics), date_value=str(args.date), meu=meu)


def _focus_meu_tokens(focus_status: str) -> set[str]:
    """The ids that the ``**MEU:**`` field lists, split on commas, backticks stripped."""
    tokens: set[str] = set()
    for field in re.findall(r"^\*\*MEU:\*\*\s*(.*?)\s*$", focus_status, re.MULTILINE):
        tokens.update(part.strip().strip("`") for part in field.split(","))
    return tokens


def _focus_issue_list(focus_status: str) -> set[str]:
    """The ids of each ``**Resolved Issues:**`` line: a comma list, backticks optional."""
    tokens: set[str] = set()
    for field in re.findall(
        r"^\*\*Resolved Issues:\*\*[ \t]*(.*?)[ \t\r]*$", focus_status, re.MULTILINE
    ):
        tokens.update(part.strip().strip("`") for part in field.split(","))
    return tokens


def _own_status(focus_status: str, plan: str | None) -> str:
    """The text of the ``## Status`` section that can prove the state of ``plan``.

    A Status section may hold one block for each of several plans. A block starts at an
    ``**Outcome:**`` line and ends before the next blank line, heading line or
    ``**Outcome:**`` line. Its ``**Plan:**`` line is below its ``**Outcome:**`` line. The
    lines of another plan's block must not serve this plan.

    The whole section is read when it has no ``**Plan:**`` line, or when it has at most
    one ``**Outcome:**`` line and each ``**Plan:**`` line names ``plan``. Else only the
    blocks that name ``plan`` are read, and the layout must show which plan each field
    line is of: no ``**Plan:**``, ``**MEU:**`` or Resolved Issue line is outside a block,
    and from the first block with a ``**Plan:**`` line on, each block holds exactly one.
    Blocks with no ``**Plan:**`` line that stand above that block are not read.

    Limit: a line directly below this plan's block is read as this plan's when no blank
    line, heading, ``**Outcome:**`` line or ``**Plan:**`` line shows another owner.

    Raises:
        Refuse: the section has ``**Plan:**`` lines and none names ``plan``, or its
            layout does not show which block is of ``plan``.
    """
    if not plan:
        return focus_status
    named = re.compile(rf"(?<![\w-]){re.escape(plan)}(?![\w-])")

    def plan_lines(text: str) -> list[bool]:
        """One flag for each ``**Plan:**`` line of ``text``: does the line name ``plan``?"""
        return [bool(named.search(value)) for value in re.findall(r"(?m)^\*\*Plan:\*\*(.*)$", text)]

    flags = plan_lines(focus_status)
    if not flags:
        return focus_status
    _require(any(flags), f"current_focus Status has Plan lines and none names {plan}")
    lead, *pieces = re.split(r"(?mi)^(?=\*\*Outcome:\*\*)", focus_status)  # any case, as the approval check
    cut = [re.split(r"(?m)^(?=#|[^\S\n]*$)", piece, maxsplit=1) for piece in pieces]  # block, then the rest
    if all(flags) and len(cut) <= 1:
        return focus_status
    outside = lead + "".join(part for _, *rest in cut for part in rest)
    keyed = [(block, plan_lines(block)) for block, *_ in cut]
    first = next((index for index, (_, found) in enumerate(keyed) if found), len(keyed))
    _require(
        not re.search(r"(?m)^\*\*(?:Plan|MEU|Resolved Issues?):\*\*", outside)
        and all(len(found) == 1 for _, found in keyed[first:]),
        f"current_focus Status does not show which block is of {plan}: give each block "
        "a Plan line below its Outcome line and keep its lines together",
    )
    return "".join(block for block, found in keyed if found == [True])


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^{re.escape(heading)}\n(?P<body>.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if match is None:
        raise Refuse(f"missing section {heading}")
    return match.group("body")


def _validate_context_state(
    known_issues: Path,
    known_issues_yaml: Path,
    current_focus: Path,
    *,
    issue: str | None,
    meu: str | None,
    date_value: str,
    plan: str | None = None,
    any_of_meus: list[str] | None = None,
) -> None:
    """The closed issue's resolution in the known-issues SSOT, and the focus file's state.

    The YAML file is the source of truth for resolution; the markdown file is its
    rendered view, which must no longer list the issue as active. A closeout that
    resolves no issue checks only the focus file's outcome and MEU.

    ``plan`` is the plan slug. ``_own_status`` gives the text of the ``## Status`` section
    that can prove its state, or refuses the section.

    With two or more issues the caller checks each issue with ``meu=None`` and each MEU
    with ``issue=None``. ``any_of_meus`` then holds the ``--meu`` values, and the
    ``meu_links`` of the issue must name one of them (``issue_no_meu``).
    """
    known_text = _read(known_issues)
    focus = _read(current_focus)
    focus_status = _own_status(_section(focus, "## Status"), plan)
    if issue:
        active_text = known_text.split("## Mitigated / Workaround", 1)[0]
        _require(issue not in active_text, "resolved issue remains in active issues")
        issues = _yaml_load(_read(known_issues_yaml), label="known-issues").get("issues")
        _require(isinstance(issues, list), "known-issues.yaml missing issues list")
        entry = next(
            (item for item in cast("list[Any]", issues) if isinstance(item, dict) and item.get("id") == issue),
            None,
        )
        if entry is None:
            raise Refuse(f"issue {issue} missing from known-issues.yaml")
        _require(
            entry.get("status") == "resolved",
            f"issue {issue} not resolved in known-issues.yaml (status: {entry.get('status')!r})",
        )
        # PyYAML reads an unquoted ISO date as datetime.date; str() normalizes it.
        resolved = "" if entry.get("resolved") is None else str(entry.get("resolved"))
        _require(
            resolved == date_value,
            f"issue {issue} resolved date mismatch in known-issues.yaml "
            f"(expected {date_value}, found {resolved or 'none'})",
        )
        resolution = entry.get("resolution")
        _require(
            isinstance(resolution, str) and bool(resolution.strip()),
            f"issue {issue} resolution missing or empty in known-issues.yaml",
        )
        meu_links = entry.get("meu_links")
        if meu is not None:
            _require(
                isinstance(meu_links, list) and meu in meu_links,
                f"MEU {meu} not in meu_links for issue {issue} in known-issues.yaml",
            )
        if any_of_meus:
            _require(
                isinstance(meu_links, list)
                and bool({str(link) for link in cast("list[Any]", meu_links)} & set(any_of_meus)),
                f"issue_no_meu:{issue}",
            )
        _require(
            re.search(rf"^\*\*Resolved Issue:\*\*\s*`?{re.escape(issue)}`?\s*$", focus_status, re.MULTILINE)
            is not None
            or issue in _focus_issue_list(focus_status),
            "current_focus missing exact Resolved Issue field",
        )
    _require(
        re.search(r"^\*\*Outcome:\*\*\s*approved\s*$", focus_status, re.MULTILINE | re.IGNORECASE) is not None,
        "current_focus missing affirmative approved Outcome field",
    )
    if meu is not None:
        _require(meu in _focus_meu_tokens(focus_status), "current_focus missing exact MEU field")
    _require(len(known_text.splitlines()) < 100, "known_issues too long")
    _require(len(focus.splitlines()) < 30, "current_focus too long")


# Boundary-safe AC-ID grammar covering plain (AC-1), dotted (AC-370.1),
# alphanumeric-dotted (AC-3G.1a), prefixed (AC-SM15-1b) and suffixed (AC-303-E1)
# forms. ``AC_ID`` reads only the number, so it cannot tell AC-303-E1 from AC-303-E2;
# the final segment here must hold a digit, so "AC-303-E" alone does not match.
AC_RE = re.compile(r"AC-(?:[A-Za-z0-9]+[.-])*[A-Za-z0-9]*[0-9][A-Za-z0-9]*")
_AC_ATTACHMENT = re.compile(r"[A-Za-z0-9_-]")


def _first_cell_acs(cell: str) -> set[str]:
    """Standalone AC ids in one first table cell, after ``**`` and backticks are stripped."""
    cell = cell.strip("*`").strip()
    values: set[str] = set()
    for match in AC_RE.finditer(cell):
        before = cell[match.start() - 1] if match.start() else ""
        after = cell[match.end()] if match.end() < len(cell) else ""
        if not _AC_ATTACHMENT.fullmatch(before) and not _AC_ATTACHMENT.fullmatch(after):
            values.add(match.group(0))
    return values


def extract_acs(text: str) -> set[str]:
    """AC ids from Acceptance Criteria table cells (boundary-safe).

    Inside ``##``–``######`` Acceptance Criteria sections every cell of every table
    counts. With no such heading (criteria in a plan's FIC table) only the first cell
    of each table row counts: an id a later cell cites is a citation, not an own
    criterion. Prose is ignored.
    """
    sections = re.findall(r"(?ms)^#{2,6}\s+Acceptance Criteria\s*\n(.*?)(?=^#{2,6}\s|\Z)", text)
    values: set[str] = set()
    if not sections:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("|"):
                # Drop only the outer delimiter: in `|| AC-1.1 |` the first cell is empty.
                values.update(_first_cell_acs(stripped[1:].split("|", 1)[0]))
        return values
    for line in "\n".join(sections).splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            for cell in split_cells(stripped.strip("|")):
                values.update(_extract_standalone_matches(AC_RE.pattern, cell))
    return values


def validate_ac_sets(plan: Path, handoffs: list[Path]) -> None:
    """Refuse an AC missing from the handoffs or an extra AC not in the plan."""
    plan_acs = extract_acs(_read(plan))
    handoff_acs: set[str] = set()
    for path in handoffs:
        handoff_acs.update(extract_acs(_read(path)))
    missing = sorted(plan_acs - handoff_acs)
    _require(not missing, f"handoff missing plan ACs: {missing}")
    extra = sorted(handoff_acs - plan_acs)
    _require(not extra, f"handoff has extra ACs not in plan: {extra}")


# -- the stage matrix

#: The fifteen matrix rows of R§4.6, in order.
STAGE_CHECKS: tuple[str, ...] = (
    "required_inputs",
    "task_closeout",
    "plan_task_status",
    "handoff_ac",
    "approved_review",
    "reflection_decisions",
    "metrics_context",
    "provenance_citations",
    "pending_rows",
    "commit_manifest",
    "stop_gate",
    "run_parameters",
    "commit_ops",
    "publication_audit",
    "receipt_generation",
)
#: ``{check: (structural, readiness, final)}``: True where the stage runs the check.
STAGE_MATRIX: dict[str, tuple[bool, bool, bool]] = {
    **{check: (True, True, True) for check in STAGE_CHECKS},
    "commit_manifest": (False, True, True),
    "commit_ops": (False, True, True),
    "publication_audit": (False, False, True),
    "receipt_generation": (False, False, True),
}
#: The input paths every stage reads.
CLOSEOUT_INPUTS: tuple[str, ...] = (
    "plan",
    "task",
    "handoff_template",
    "review",
    "review_state_receipt",
    "reflection",
    "reflection_template",
    "reflection_schema",
    "metrics",
    "known_issues",
    "known_issues_yaml",
    "current_focus",
)
COMMIT_PACKET_SCHEMA = "commit-packet/1"
DEFAULT_EXECUTION_REVIEW_ROUNDS = 6
_OPEN_MARKS = frozenset({"[ ]", "[/]"})


def plan_inspect(repo: Path, plan: str) -> dict[str, Any]:
    """The run's authority for ``plan``: ``{"grant", "consumed", "ops"}``.

    The seam the stages read the store through; ``run_parameters.plan_report`` builds
    it from the grant records and the commit ops of ``store/ops/<plan>/``.
    """
    return _rp().plan_report(repo, plan)


def plan_audit(repo: Path, plan: str) -> dict[str, Any]:
    """The run's publication audit and its receipt state for ``plan``.

    Returns ``{"publication_audit": {"result", "foreign_movement"}, "receipt":
    "current" | "stale" | "missing"}`` from ``run_parameters.plan_audit``.
    """
    return _rp().plan_audit(repo, plan)


@dataclass
class _StageRun:
    """What one ``validate_stage`` call shares between its checks."""

    args: argparse.Namespace
    stage: str
    for_produce: bool
    handoffs: list[Path]
    legacy: bool
    commit_exec: bool
    inspected: dict[str, Any] | None = None
    audited: dict[str, Any] | None = None

    def repo(self) -> Path:
        repo = getattr(self.args, "repo", None)
        if repo is None:
            raise Refuse("a run-parameters plan needs --repo for its run checks")
        return Path(repo)

    def plan_slug(self) -> str:
        slug = getattr(self.args, "plan_slug", None)
        return str(slug) if slug else Path(self.args.plan).parent.name

    def inspect(self) -> dict[str, Any]:
        if self.inspected is None:
            self.inspected = plan_inspect(self.repo(), self.plan_slug())
        return self.inspected

    def audit(self) -> dict[str, Any]:
        if self.audited is None:
            self.audited = plan_audit(self.repo(), self.plan_slug())
        return self.audited

    def ops(self) -> list[dict[str, Any]]:
        ops = self.inspect().get("ops")
        if not isinstance(ops, list):
            raise Refuse("the run's inspect report has no ops list")
        return [op for op in cast("list[Any]", ops) if isinstance(op, dict)]


def _as_bool(value: Any) -> bool:
    """``value`` when it is a bool; anything else counts as true (fail closed)."""
    return value if isinstance(value, bool) else True


def _stage_classify(task: Path) -> tuple[bool, bool]:
    """``(legacy, commit_exec)`` of the task's ``run_parameters`` block.

    No block, or a ``manual``/``legacy`` block, is a legacy plan with no commit. A block
    that cannot be read or fails V-0 counts as a run with ``commit_exec`` true, so every
    run check still applies and the ``run_parameters`` check reports the defect.
    """
    try:
        meta = _frontmatter_data(_read(task).replace("\r\n", "\n"), label=f"task {task.name}")
    except (Refuse, FailClosed):
        return False, True
    if "run_parameters" not in meta:
        return True, False
    block = meta["run_parameters"]
    rp = _rp()
    try:
        kind = rp.check_block(block)
    except rp.Refusal:
        return False, True
    if kind != "v1":
        return True, False
    return False, _as_bool(block.get("commit_exec"))


def _resolve_handoffs(args: argparse.Namespace) -> list[Path]:
    handoff = getattr(args, "handoff", None)
    if handoff is None:
        return []
    return [Path(item) for item in (handoff if isinstance(handoff, list) else [handoff])]


def _stage_required_inputs(run: _StageRun) -> str | None:
    args = run.args
    _require(bool(run.handoffs), "a closeout stage requires at least one --handoff")
    _require(
        getattr(args, "known_issues_archive", None) is None,
        "--known-issues-archive is decommissioned: the archive file is frozen legacy; "
        "pass --known-issues-yaml",
    )
    for attr in CLOSEOUT_INPUTS:
        value = getattr(args, attr, None)
        if value is None:
            raise Refuse(f"closeout stage missing required path: {attr}")
        _read(value)
    for handoff in run.handoffs:
        _read(handoff)
    return None


def _stage_task_closeout(run: _StageRun) -> str | None:
    """The closeout rows exist and every Validation cell can fail; open rows are
    ``pending_rows``'s concern."""
    task = Path(run.args.task)
    missing = sorted(_closeout_required_rows(task) - _task_row_ids(_read(task)))
    _require(not missing, f"task missing closeout rows: {missing}")
    validate_task_validation_gates(task)
    return None


def _status_of(path: Path, label: str) -> Any:
    return _frontmatter_data(_read(path).replace("\r\n", "\n"), label=f"{label} {Path(path).name}").get("status")


def _stage_plan_task_status(run: _StageRun) -> str | None:
    want = STAGE_STATUS[run.stage]
    task_status = _status_of(run.args.task, "task")
    plan_status = _status_of(run.args.plan, "plan")
    _require(
        task_status == want and plan_status == want,
        f"PLAN_TASK_STATUS: the {run.stage} stage wants the task and the plan status "
        f"{want!r}; the task is {task_status!r} and the plan is {plan_status!r}",
    )
    return None


def _template_headings(template: Path) -> list[str]:
    """The ``## `` headings of the handoff template, cut before any ``{slot}``."""
    headings = []
    for line in _read(template).splitlines():
        if line.startswith("## "):
            heading = line.split("{", 1)[0].rstrip(" (")
            if heading != "##":
                headings.append(heading)
    return headings


def _stage_handoff_ac(run: _StageRun) -> str | None:
    headings = _template_headings(Path(run.args.handoff_template))
    for handoff in run.handoffs:
        text = _read(handoff)
        check_handoff_structure(text, str(handoff))
        source = frontmatter_value(text, "plan_source")
        _require(
            bool(source) and not PLACEHOLDER.search(source or ""),
            f"handoff {handoff} has no plan_source naming the plan it closes",
        )
        absent = [h for h in headings if not re.search(rf"^{re.escape(h)}\b", text, re.MULTILINE)]
        _require(not absent, f"handoff {handoff} is missing template section(s): {absent}")
        check_blocked_rows(text, str(handoff))
    validate_ac_sets(Path(run.args.plan), run.handoffs)
    return None


def _max_rounds(args: argparse.Namespace) -> int:
    return getattr(args, "max_review_rounds", None) or DEFAULT_EXECUTION_REVIEW_ROUNDS


def _stage_approved_review(run: _StageRun) -> str | None:
    args = run.args
    review = str(args.review)
    state = read_state(str(args.review_state_receipt))
    check_approved_state(
        read_text(review, "review"),
        review,
        state,
        args.expected_review_mode,
        args.expected_target_plan,
        _max_rounds(args),
    )
    return None


def _stage_reflection_decisions(run: _StageRun) -> str | None:
    args = run.args
    grouping = getattr(args, "grouping", None)
    issues = _issue_args(args.issue)
    sources = [str(args.plan), *(str(h) for h in run.handoffs)]
    if issues:
        sources.append(str(args.known_issues_yaml))
    if grouping is not None:
        _read(grouping)
        sources.append(str(grouping))
    for issue in issues or [None]:
        check_linked_records(sources, issue, getattr(args, "ledger_db", None))
    reflection = str(args.reflection)
    # V3_CONTRACT: each stage is structural or later, so a v3 reflection needs its
    # residue ledger; the final stage adds the facts_stale and residue_unresolved checks.
    check_reflection(
        read_text(reflection, "reflection"),
        reflection,
        str(args.reflection_template),
        str(args.reflection_schema),
        sources,
        issues[0] if issues else None,
        task=getattr(args, "task", None),
        require_residue=True,
        final=run.stage == "final",
    )
    # check_reflection reads the stage logs for the first issue; read them for the others.
    for issue in issues[1:]:
        check_decisions_log(sources, issue)
    return None


def _stage_metrics_context(run: _StageRun) -> str | None:
    args = run.args
    _validate_metrics_rows(args)
    issues = _issue_args(args.issue)
    meus = _meu_args(args.meu)
    # With two or more issues, each issue is checked with no MEU (it must link one of the
    # MEUs) and each MEU with no issue. Else each MEU is checked with the one issue.
    pairs: list[tuple[str | None, str | None]] = []
    if len(issues) > 1:
        pairs.extend((issue, None) for issue in issues)
        pairs.extend((None, meu) for meu in meus)
    else:
        pairs.extend((issues[0] if issues else None, meu) for meu in meus)
    for issue, meu in pairs:
        _validate_context_state(
            Path(args.known_issues),
            Path(args.known_issues_yaml),
            Path(args.current_focus),
            issue=issue,
            meu=meu,
            date_value=str(args.date),
            plan=_args_plan(args),
            any_of_meus=meus if len(issues) > 1 else None,
        )
    return None


def _stage_provenance_citations(run: _StageRun) -> str | None:
    """Each handoff cites the approved review it closes on, and no closeout file
    cites the receipts folder over its baseline."""
    args = run.args
    state = read_state(str(args.review_state_receipt))
    review = Path(args.review)
    for handoff in run.handoffs:
        text = _read(handoff)
        _require(
            str(review) in text or review.as_posix() in text,
            f"handoff {handoff} does not cite the review file {review}",
        )
        for key in ("review_digest", "verdict", "rounds"):
            _require(
                str(state[key]) in text,
                f"handoff {handoff} does not cite the review's {key} {state[key]!r}",
            )
    paths = [
        Path(os.path.abspath(path))
        for path in (args.plan, args.task, *run.handoffs, args.review, args.reflection)
    ]
    try:
        problems = _module("check_temp_citations").check(_CORE_ROOT, paths=paths)
    except (OSError, ValueError) as exc:
        raise Refuse(f"temp citations: the scanner could not run: {exc}") from exc
    _require(not problems, "temp citations: " + "; ".join(problems))
    return None


def _depends_column(lines: list[str]) -> int | None:
    """The index of the task table's ``Depends on`` column, or None when it has none."""
    for line in lines:
        if not line.startswith("|"):
            continue
        cells = [cell.lower() for cell in _split_markdown_row(line)]
        for name in ("depends on", "depends_on"):
            if name in cells and "status" in cells:
                return cells.index(name)
    return None


def _stage_pending_rows(run: _StageRun) -> str | None:
    """Every row is ``[x]``, open inside the stage's pending set, or an accepted ``[B]``
    whose dependencies are closed; at ``final`` H2-6 is provisional until the finalize op
    is reconciled. The pending set is the one of the task's row format
    (``pending_set_for``); a task that holds both formats is refused."""
    task = Path(run.args.task)
    text = _read(task)
    lines = text.splitlines()
    pending = pending_set_for(_row_format(text), run.stage)
    rows = [(match, line) for line in lines if (match := TASK_ROW_RE.match(line))]
    known = {match.group("id") for match, _ in rows}
    open_rows = {match.group("id") for match, _ in rows if match.group("status") in _OPEN_MARKS}
    depends_at = _depends_column(lines)
    bad: dict[str, str] = {}
    blocked: dict[str, list[str]] = {}
    for match, line in rows:
        row_id, status = match.group("id"), match.group("status")
        if status == "[x]" or (status in _OPEN_MARKS and row_id in pending):
            continue
        if status == "[B]":
            problems = _blocked_row_problems(line, row_id, text, task)
            cells = _split_markdown_row(line)
            if depends_at is not None and depends_at < len(cells):
                named = _parse_row_ids(cells[depends_at].replace("`", ""), known)
                waiting = sorted(named & open_rows, key=_row_id_sort_key)
                if waiting:
                    problems.append(f"it depends on the open rows {waiting}")
            if not problems:
                continue
            blocked[row_id] = problems
        bad[row_id] = status
    _require(
        not bad,
        f"task rows open outside the {run.stage} pending set {sorted(pending)}, or "
        f"blocked without accepted evidence: {bad}" + _blocked_detail(blocked),
    )
    if run.stage == "final" and not run.legacy and run.commit_exec:
        finalize = [op for op in run.ops() if op.get("act") == "finalize"]
        unreconciled = [f"{op.get('op')} at {op.get('phase')}" for op in finalize if op.get("phase") != "reconciled"]
        _require(
            bool(finalize) and not unreconciled,
            "provisional_mark: H2-6 is marked but the finalize op is not reconciled "
            f"({unreconciled or 'no finalize op'})",
        )
    return None


def _stage_commit_manifest(run: _StageRun) -> str | None:
    """The manifest's blobs equal the working tree's files (its parent is not checked:
    HEAD moves once the run commits)."""
    if not run.commit_exec:
        return "n/a"
    path = getattr(run.args, "commit_manifest", None)
    if path is None:
        raise Refuse("commit manifest: a commit_exec run needs --commit-manifest")
    packet = _json_load(Path(path))
    _require(
        packet.get("schema") == COMMIT_PACKET_SCHEMA,
        f"commit manifest: schema {packet.get('schema')!r} is not {COMMIT_PACKET_SCHEMA}",
    )
    _require(
        packet.get("plan") == run.plan_slug(),
        f"commit manifest: plan {packet.get('plan')!r} is not {run.plan_slug()!r}",
    )
    entries = packet.get("entries")
    if not isinstance(entries, list) or not entries:
        raise Refuse("commit manifest: entries must be a non-empty list")
    repo = run.repo()
    for entry in cast("list[Any]", entries):
        _require(
            isinstance(entry, dict) and isinstance(entry.get("path"), str),
            f"commit manifest: malformed entry {entry!r}",
        )
        rel = entry["path"]
        target = repo / rel
        if "delete" in entry:
            _require(not target.exists(), f"commit manifest: {rel} is deleted but the tree still holds it")
            continue
        try:
            data = base64.b64decode(entry.get("data", ""), validate=True)
        except (binascii.Error, ValueError, TypeError) as exc:
            raise Refuse(f"commit manifest: the data of {rel} is not base64: {exc}") from exc
        try:
            tree = target.read_bytes()
        except OSError as exc:
            raise Refuse(f"commit manifest: the tree file {rel} is unreadable: {exc}") from exc
        if data != tree and _is_plan_task(run, target):
            _refuse_packet_before_reserve(run, rel, data, tree)
        _require(data == tree, f"commit manifest: the blob of {rel} differs from the tree file")
    return None


def _is_plan_task(run: _StageRun, target: Path) -> bool:
    """Whether ``target`` (a manifest entry under the repository) is the plan's task.md."""
    try:
        return target.resolve() == Path(run.args.task).resolve()
    except OSError:
        return False


def _refuse_packet_before_reserve(run: _StageRun, rel: str, data: bytes, tree: bytes) -> None:
    """Refuse a task.md blob that was built before a reserve raised its store_seq.

    KI FINALIZE-RESERVE-AFTER-PACKET-STORE-SEQ (PE2-D3): ``reserve`` writes the
    plan's ``store_seq`` into task.md, so a packet built before it holds the old
    value. ``run.inspect()`` is ``plan_report``, whose ``consumed`` map is keyed by
    act (no plan level). Returns when the cause is not this one, so the caller keeps
    its generic message.
    """
    consumed = run.inspect().get("consumed", {})
    found = _rp().packet_before_reserve(data, tree, consumed)
    if found is None:
        return
    reserves = "; ".join(
        f"reserve {item['act']} (op {item['op_id']}, seq {item['seq']})"
        for item in found["reservations"]
    )
    raise Refuse(
        f"commit manifest: packet_before_reserve: the packet's {rel} holds "
        f"store_seq {found['packet_seq']}, the tree holds {found['tree_seq']}; "
        f"{reserves} ran after the packet was built. Build the packet again after "
        "the reserve (TASK-TEMPLATE.md H2-6)."
    )


def _stage_stop_gate(run: _StageRun) -> str | None:
    want = STAGE_GATE[run.stage]
    task = Path(run.args.task)
    gate = _frontmatter_data(_read(task).replace("\r\n", "\n"), label=f"task {task.name}").get("stop_gate")
    _require(gate == want, f"stop_gate is {gate!r}; the {run.stage} stage wants {want!r}")
    return None


def _refuse_c_format_run_parameters(plan: Path, task: Path) -> None:
    """``RP_BLOCK_RULE``: a ``c5`` task's plan carries no ``run_parameters`` block.

    A ``c5`` plan is run by the orchestrator, which holds the run's parameters, so a
    ``run_parameters`` block in either frontmatter is refused. A legacy task passes.

    Raises:
        Refuse: The task is ``c5`` and the plan or the task frontmatter holds a
            ``run_parameters`` block (``c_format_with_run_parameters``), or the task
            holds both row formats (``closeout_format_mixed``).
    """
    task_text = _read(task).replace("\r\n", "\n")
    if _row_format(task_text) != FORMAT_C5:
        return
    carriers = [
        label
        for label, text in (
            (f"plan {plan.name}", _read(plan).replace("\r\n", "\n")),
            (f"task {task.name}", task_text),
        )
        if "run_parameters" in _frontmatter_data(text, label=label)
    ]
    _require(
        not carriers,
        f"{C_FORMAT_RUN_PARAMETERS_TOKEN}: the task uses the C rows, so its plan "
        f"carries no run_parameters block; found in {carriers}",
    )


def _stage_run_parameters(run: _StageRun) -> str | None:
    _refuse_c_format_run_parameters(Path(run.args.plan), Path(run.args.task))
    grouping = getattr(run.args, "grouping", None)
    validate_run_parameters(
        Path(run.args.plan), Path(run.args.task), grouping=None if grouping is None else Path(grouping)
    )
    if not run.legacy:
        grant = run.inspect().get("grant")
        _require(
            grant in ("verified", "superseded"),
            f"RUN_PARAMETERS: the store's grant for {run.plan_slug()} is {grant!r}",
        )
    return None


def _stage_commit_ops(run: _StageRun) -> str | None:
    if not run.commit_exec:
        return "n/a"
    open_ops = [
        f"{op.get('op')} ({op.get('act')}) at {op.get('phase')}"
        for op in run.ops()
        if op.get("phase") != "reconciled"
    ]
    _require(not open_ops, f"commit ops not reconciled: {open_ops}")
    return None


def _stage_publication_audit(run: _StageRun) -> str | None:
    if run.legacy:
        return "n/a"
    if run.for_produce:
        return "deferred"
    if not run.commit_exec:
        return "n/a"
    audit = run.audit().get("publication_audit")
    if not isinstance(audit, dict):
        raise Refuse("the run's audit report has no publication_audit")
    result = cast("dict[str, Any]", audit).get("result")
    if result == "passed":
        return None
    if result == "failed":
        raise Refuse("audit_failed: a run publication is not on the branch's history")
    raise Refuse(f"publication audit {result}: the run's publications are unproven")


def _stage_receipt_generation(run: _StageRun) -> str | None:
    if run.legacy:
        return "n/a"
    if run.for_produce:
        return "deferred"
    receipt = run.audit().get("receipt")
    if receipt == "current":
        return None
    if receipt == "stale":
        raise Refuse("stale_generation: a run-owned file changed after the latest final receipt")
    if receipt == "missing":
        raise Refuse(
            f"receipt missing: {run.plan_slug()} has no final receipt, so H2-6 stays a "
            "provisional_mark until `final --produce` writes one"
        )
    raise Refuse(f"receipt state {receipt!r} is unknown")


_STAGE_CHECK_FNS = {
    "required_inputs": _stage_required_inputs,
    "task_closeout": _stage_task_closeout,
    "plan_task_status": _stage_plan_task_status,
    "handoff_ac": _stage_handoff_ac,
    "approved_review": _stage_approved_review,
    "reflection_decisions": _stage_reflection_decisions,
    "metrics_context": _stage_metrics_context,
    "provenance_citations": _stage_provenance_citations,
    "pending_rows": _stage_pending_rows,
    "commit_manifest": _stage_commit_manifest,
    "stop_gate": _stage_stop_gate,
    "run_parameters": _stage_run_parameters,
    "commit_ops": _stage_commit_ops,
    "publication_audit": _stage_publication_audit,
    "receipt_generation": _stage_receipt_generation,
}


def validate_stage(args: argparse.Namespace, stage: str, *, for_produce: bool = False) -> dict[str, Any]:
    """Run the R§4.6 check matrix for one closeout stage.

    Each of the fifteen checks runs on its own, so one defect never hides another, and
    reports ``pass``, ``fail``, ``n/a`` (the stage does not run it, or the plan has nothing
    for it to check) or ``deferred`` (``for_produce``: ``final --produce`` calls the final
    stage before its receipt exists, so the audit and the receipt wait for the seal).
    A legacy plan never reads the run's store.

    Args:
        args: The closeout paths, plus ``repo``, ``commit_manifest`` and ``plan_slug``
            for a run-parameters plan.
        stage: ``structural``, ``readiness`` or ``final``.
        for_produce: True for the call ``final --produce`` makes.

    Returns:
        ``{"status", "mode": "stage", "stage", "checks", "failures", "foreign_movement"}``.

    Raises:
        ValueError: ``stage`` is not one of the three stages.
    """
    if stage not in STAGES:
        raise ValueError(f"unknown closeout stage {stage!r}; use one of {', '.join(STAGES)}")
    legacy, commit_exec = _stage_classify(Path(args.task))
    run = _StageRun(
        args=args,
        stage=stage,
        for_produce=for_produce,
        handoffs=_resolve_handoffs(args),
        legacy=legacy,
        commit_exec=commit_exec,
    )
    column = STAGES.index(stage)
    checks: dict[str, str] = {}
    failures: dict[str, str] = {}
    for check in STAGE_CHECKS:
        if not STAGE_MATRIX[check][column]:
            checks[check] = "n/a"
            continue
        try:
            outcome = _STAGE_CHECK_FNS[check](run)
        except Exception as exc:  # noqa: BLE001 - every defect is reported as that check's failure
            checks[check] = "fail"
            failures[check] = str(exc) or type(exc).__name__
            continue
        checks[check] = outcome or "pass"
    foreign: list[Any] = []
    if run.audited is not None:
        audit = run.audited.get("publication_audit")
        if isinstance(audit, dict) and isinstance(audit.get("foreign_movement"), list):
            foreign = list(audit["foreign_movement"])
    return {
        "status": "FAIL" if failures else "PASS",
        "mode": "stage",
        "stage": stage,
        "checks": checks,
        "failures": failures,
        "foreign_movement": foreign,
    }


#: The ``--stage`` flags that name files; the CLI hands them to the checks as paths.
_STAGE_PATH_FLAGS = (
    *CLOSEOUT_INPUTS,
    "grouping",
    "commit_manifest",
    "repo",
    "known_issues_archive",
    "ledger_db",
)


def run_stage(args: argparse.Namespace) -> int:
    """The ``--stage`` CLI: print the stage JSON; 0 on PASS, 1 on FAIL, 2 on misuse."""
    if args.stage not in STAGES:
        print(f"USAGE: unknown closeout stage {args.stage!r}; use one of {', '.join(STAGES)}.")
        return 2
    if args.full:
        print("USAGE: --stage and --full are two modes; pass one.")
        return 2
    if args.for_produce and args.stage != "final":
        print("USAGE: --for-produce belongs to the final stage only.")
        return 2
    for attr in _STAGE_PATH_FLAGS:
        value = getattr(args, attr, None)
        if value is not None:
            setattr(args, attr, Path(value))
    args.handoff = [Path(item) for item in args.handoff or []]
    result = validate_stage(args, args.stage, for_produce=args.for_produce)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


# ---------------------------------------------------------------------- selftest

_GOOD_PLAN = """---
date: "2026-09-01"
template_version: "2.1"
---

# Implementation Plan

#### Acceptance Criteria

| AC | Type | Criterion | Source | Negative |
|---|---|---|---|---|
| AC-1 | unit | thing works | Spec | bad input rejected |
| AC-2 | integration | other thing works | Spec | bad input rejected |
"""

_GOOD_HANDOFF = """---
date: "2026-09-01"
project: "demo-thing"
plan_source: "docs/execution/plans/2026-09-01-demo-thing/implementation-plan.md"
template_version: "2.1"
---

# Handoff: 2026-09-01-demo-thing-handoff

## Acceptance Criteria

| AC | Type | Description | Source | Test(s) | Status |
|---|---|---|---|---|---|
| AC-1 | unit | thing works | Spec | test_a.py::test_thing | done |
| AC-2 | integration | other thing works | Spec | test_b.py::test_other | done |

## Decision Log

None.

## Evidence

```json
{"schema_version":"evidence.v1","check_id":"suite","command":"python -m unittest","cwd":".","scope":"unit suite","phase":"targeted","exit_code":0,"result":"pass","tested_state":"fixture-tree","output":"12 tests passed"}
```
"""

_GOOD_REVIEW = """---
date: "2026-09-02"
review_mode: "execution"
target_plan: "docs/execution/plans/2026-09-01-demo-thing/implementation-plan.md"
verdict: "approved"
findings_count: 1
template_version: "2.1"
---

# Critical Review: demo-thing

## Findings

| # | Severity | Finding | File:Line | Recommendation | Status |
|---|---|---|---|---|---|
| 1 | Low | naming nit | a.py:3 | rename | fixed |

## Verdict

`approved` -- behaviour matches the plan.
"""

#: The v2 Findings shape, where ``Blocking`` is its own column instead of being inferred
#: from severity. ``{blocking}`` is filled per arm: an OPEN row that is explicitly
#: non-blocking must not stop an approval, and anything else about an open row must.
_V2_REVIEW_TMPL = (
    _GOOD_REVIEW.replace(
        "| # | Severity | Finding | File:Line | Recommendation | Status |",
        "| # | Severity | Blocking | Finding | File:Line | Recommendation | Status |",
    )
    .replace("|---|---|---|---|---|---|", "|---|---|---|---|---|---|---|")
    .replace(
        "| 1 | Low | naming nit | a.py:3 | rename | fixed |",
        "| 1 | Low | {blocking} | naming nit | a.py:3 | rename | open |",
    )
)

# Shaped like REFLECTION-TEMPLATE.md: the ADD/DROP pattern lists, the design-rules
# block, and the fenced Instruction Coverage YAML.
_GOOD_REFLECTION_TEMPLATE = """# {YYYY-MM-DD} Meta-Reflection

## Execution Trace

### Friction Log

1. **What took longer than expected?**
   _Answer here_

### Decisions Log

- _{the choice in plain words}_ — [D-1](_{path to the stage log}_)

## Pattern Extraction

### Patterns to KEEP
1. _Practice that worked well_

### Patterns to DROP
1. _Ceremony without payoff_

### Patterns to ADD
1. _Gap that caused problems_

## Next Session Design Rules

```
RULE-1: {description}
SOURCE: {signal}
```

## Instruction Coverage

```yaml
schema: v1
session:
  id: "{conversation-id}"
loaded: {}
note: ""
```
"""

_GOOD_REFLECTION = """# 2026-09-02 Meta-Reflection

## Execution Trace

### Friction Log

1. **What took longer than expected?**
   The AC table reconciliation.

### Decisions Log

None.

## Pattern Extraction

### Patterns to KEEP
1. Writing the negative case beside the positive one.

### Patterns to DROP
1. Restating the plan in the handoff prose.

### Patterns to ADD
1. Check the AC table before claiming coverage.

## Next Session Design Rules

```
RULE-1: reconcile the handoff AC table against the plan before writing Evidence
SOURCE: two rounds lost to a dropped AC in this session
```

## Instruction Coverage

```yaml
schema: v1
session:
  id: abc-123
  task_class: tdd
  outcome: success
loaded:
  workflows: []
note: "nothing fought anything"
review_churn:
  rounds_to_approval: { execution: 1 }
```
"""

_DECISION_PLAN_TAIL = """
## Decision Log

```yaml
decision_log:
  - id: D-1
    stage: planning
    question: "Which store?"
    resolution: autonomous
    class: two-way
    chosen: "SQLite"
    source_tag: Local Canon
    precedents: ["docs/adr/001.md:10 — SQLite is the local store"]
    research: { engine: none, sources: [] }
    reasoning: "precedent converges; two-way door"
```
"""

_DECISION_ROW_D3 = (
    "| D-3 | triage | Scope the fix? | autonomous | New MEU | Local Canon "
    "| grouping ruling; two-way door | — |\n"
)

_DECISIONS_LOG_ROWS = (
    "### Decisions Log\n\n"
    "| ID | Stage | Question | Resolution | Chosen | Source tag "
    "| Reasoning (why this; why the alternatives lost) | Human ref |\n"
    "|----|-------|----------|------------|--------|------------"
    "|--------------------------------------------------|-----------|\n"
    "| D-1 | planning | Which store? | autonomous | SQLite | Local Canon "
    "| docs/adr/001.md:10 precedent; two-way door | — |\n" + _DECISION_ROW_D3
)

_DECISION_KNOWN_ISSUES = """issues:
- id: OTHER-ISSUE
  status: active
  enrichment:
    decision_log:
    - id: D-9
      stage: triage
- id: CORE-DEMO
  status: resolved
  enrichment:
    decided_by: "agent"
    decision_log:
    - id: D-3
      stage: triage
      question: "Scope the fix?"
      resolution: autonomous
      chosen: "New MEU"
      reasoning: "grouping ruling"
"""

# HDP-11: the same two issues with the sequence indented under `issues:` (2 spaces;
# the 4-space variant is derived), the decision items indented under their key, and
# the issue's `id:` written AFTER `status:` -- every shape a YAML author may pick.
_DECISION_KNOWN_ISSUES_INDENTED = """issues:
  - status: active
    id: OTHER-ISSUE
    enrichment:
      decision_log:
        - stage: triage
          id: D-9
  - status: resolved
    id: CORE-DEMO
    enrichment:
      decided_by: "agent"
      decision_log:
        - stage: triage
          id: D-3
          question: "Scope the fix?"
          resolution: autonomous
          chosen: "New MEU"
          reasoning: "grouping ruling"
"""

_DECISION_HANDOFF_ENTRY = """```yaml
decision_log:
  - id: D-2
    stage: execution
    question: "Retry budget?"
    resolution: autonomous
    chosen: "3"
    source_tag: Local Canon
    reasoning: "matches the client default; two-way door"
```
"""

# HDP-13: a session-grouping file whose §8 table carries one decided and one still-open
# D-row; both must reach the consuming session's reflection with stage `grouping`.
_GROUPING_ROW_D8 = (
    "| D-8 | Split S2? | open | — | — | needs the S1 outcome | — |\n"
)
_DECISION_GROUPING = (
    "# Session grouping\n\n## 1. MEU summary\n\n| MEU | slug |\n|---|---|\n| MEU-1 | demo |\n\n"
    "## 8. Open Decisions\n\n"
    "| ID | Question | Resolution | Chosen | Source tag "
    "| Reasoning (why this; why the alternatives lost) | Human ref |\n"
    "|----|----------|------------|--------|------------"
    "|--------------------------------------------------|-----------|\n"
    "| D-7 | One session or two? | autonomous | One | Local Canon "
    "| p15 precedent; two-way door | — |\n" + _GROUPING_ROW_D8 + "\n## 9. Notes\n"
)
_GROUPING_ROWS = (
    "| D-7 | grouping | One session or two? | autonomous | One | Local Canon "
    "| p15 precedent; two-way door | — |\n"
    "| D-8 | grouping | Split S2? | human | No | Human-approved "
    "| ruled after S1 | USER_EXPLICIT 2026-09-02 |\n"
)

# Shaped like reflection.v1.yaml: a top-level scalar, a `fields:` block with names at
# indent 2, an explicit `required: false`, and a nested `required: false` at indent 8
# that must NOT flip its parent to optional.
_GOOD_SCHEMA = """schema: v1

fields:
  session:
    description: "Session metadata"
    required: true
    properties:
      id:
        type: string
  loaded:
    description: "Files loaded"
    required: true
  note:
    description: "One sentence"
    type: string
  slim_candidate:
    description: "Encouraged by the lint gate, never schema-required"
    required: false
    type: array
  review_churn:
    description: "Churn signal"
    properties:
      finding_categories:
        type: object
        required: false
"""


def selftest() -> int:
    """Prove every refusal can fire, and that passing cases still pass.

    The second half is not decoration. A tool that refused every input would
    satisfy all the negative arms below, and the negative arms are the ones easy
    to write -- so the must-OK count is printed with the total, and a run where it
    is zero is a broken selftest however green it looks (V5).
    """
    results: list[tuple[str, str, str]] = []
    tmp = Path(tempfile.mkdtemp(prefix="closeout-selftest-"))

    def w(name: str, text: str) -> str:
        p = tmp / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    # The plan slug comes from the parent directory, so the good plan needs a real one.
    plan_dir = tmp / "docs" / "execution" / "plans" / "2026-09-01-demo-thing"
    plan_dir.mkdir(parents=True, exist_ok=True)
    (plan_dir / "implementation-plan.md").write_text(_GOOD_PLAN, encoding="utf-8")
    plan = str(plan_dir / "implementation-plan.md")

    handoff = w("handoff.md", _GOOD_HANDOFF)
    review = w("review.md", _GOOD_REVIEW)
    reflection = w("reflection.md", _GOOD_REFLECTION)
    template = w("REFLECTION-TEMPLATE.md", _GOOD_REFLECTION_TEMPLATE)
    schema = w("reflection.v1.yaml", _GOOD_SCHEMA)

    parser = build_parser()

    def arm(label: str, want: str, argv: list[str], must_say: str | None = None) -> None:
        """One arm. ``must_say`` is not optional decoration.

        A non-zero exit says something refused, not that the clause under test
        refused (V3). Several arms below construct an artifact that would trip two
        or three clauses if the logic were sloppy, and without a substring assertion
        an arm firing the WRONG clause is indistinguishable from a pass. So every
        negative arm names the clause it expects to reject it.
        """
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                code = main(argv, parser=parser)
        except SystemExit as exc:  # argparse's own exits
            code = int(exc.code or 0)
        text = buf.getvalue()
        got = {0: "0/OK", 1: "1/REFUSE", 2: "2/USAGE", 3: "3/FAIL-CLOSED"}.get(code, str(code))
        if got == want and must_say and must_say not in text:
            got = f"{want} but not for the expected reason: {text[:110]!r}"
        results.append((label, want, got))

    # -- must-OK arms ------------------------------------------------------------
    arm("handoff+plan-full-ok", "0/OK", ["--handoff", handoff, "--plan", plan])
    arm("ac-coverage-ok", "0/OK", ["--handoff", handoff, "--plan", plan, "--ac-coverage-only"])
    arm("handoff-structure-only-ok", "0/OK", ["--handoff", handoff, "--handoff-structure-only"])
    state_out = str(tmp / "state.json")
    arm(
        "review-state-ok",
        "0/OK",
        ["--review", review, "--review-state-only", "--expected-review-mode", "execution",
         "--expected-target-plan", plan, "--max-review-rounds", "6", "--output", state_out],
    )
    arm(
        "approved-state-ok",
        "0/OK",
        ["--review", review, "--review-state-receipt", state_out, "--approved-state-only",
         "--expected-review-mode", "execution", "--expected-target-plan", plan,
         "--max-review-rounds", "6"],
    )
    arm(
        "reflection-ok",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--reflection-schema", schema],
    )

    # -- handoff refusals -------------------------------------------------------
    wrong_plan_dir = tmp / "docs" / "execution" / "plans" / "2026-09-01-other-thing"
    wrong_plan_dir.mkdir(parents=True, exist_ok=True)
    (wrong_plan_dir / "implementation-plan.md").write_text(_GOOD_PLAN, encoding="utf-8")
    arm(
        "handoff-bound-to-other-plan-refused",
        "1/REFUSE",
        ["--handoff", handoff, "--plan", str(wrong_plan_dir / "implementation-plan.md")],
        must_say="does not name the plan under review",
    )
    arm(
        "handoff-placeholder-plan-source-refused",
        "1/REFUSE",
        ["--handoff", w("ph.md", _GOOD_HANDOFF.replace(
            'plan_source: "docs/execution/plans/2026-09-01-demo-thing/implementation-plan.md"',
            'plan_source: "docs/execution/plans/{YYYY-MM-DD}-2026-09-01-demo-thing/implementation-plan.md"')),
         "--plan", plan],
        must_say="still a template placeholder",
    )
    arm(
        "handoff-missing-ac-refused",
        "1/REFUSE",
        ["--handoff", w("noac2.md", _GOOD_HANDOFF.replace(
            "| AC-2 | integration | other thing works | Spec | test_b.py::test_other | done |\n", "")),
         "--plan", plan],
        must_say="never appear in handoff",
    )
    arm(
        "handoff-no-frontmatter-refused",
        "1/REFUSE",
        ["--handoff", w("nofm.md", _GOOD_HANDOFF.split("---\n", 2)[2]), "--plan", plan],
        must_say="no YAML frontmatter",
    )
    arm(
        "handoff-missing-section-refused",
        "1/REFUSE",
        ["--handoff", w("nosec.md", _GOOD_HANDOFF.replace("## Evidence", "## Notes")),
         "--plan", plan],
        must_say="missing required section",
    )
    arm(
        "handoff-empty-ac-table-refused",
        "1/REFUSE",
        ["--handoff", w("emptyac.md", re.sub(
            r"\| AC-\d.*\n", "", _GOOD_HANDOFF).replace(
            "| AC | Type | Description | Source | Test(s) | Status |\n|---|---|---|---|---|---|\n", "")),
         "--plan", plan],
        must_say="no table rows under it",
    )
    arm(
        "blocked-row-without-followup-refused",
        "1/REFUSE",
        ["--handoff", w("blocked.md", _GOOD_HANDOFF.replace(
            "| AC-2 | integration | other thing works | Spec | test_b.py::test_other | done |",
            "| AC-2 | integration | other thing works | Spec | test_b.py::test_other | [B] no time |")),
         "--plan", plan],
        must_say="no linked follow-up",
    )
    arm(
        "blocked-row-with-followup-ok",
        "0/OK",
        ["--handoff", w("blocked_ok.md", _GOOD_HANDOFF.replace(
            "| AC-2 | integration | other thing works | Spec | test_b.py::test_other | done |",
            "| AC-2 | integration | other thing works | Spec | test_b.py::test_other | [B] B-AC-2; follow-up [decision](https://example.org/issues/42) |")
            + "\n### B-AC-2\nReason: human-decision\nDecision: [pending decision](https://example.org/issues/42)\n"),
         "--plan", plan],
    )
    # In a properly-slugged directory on purpose: a plan at an unslugged path raises
    # USAGE from plan_slug, and this arm is about the empty-AC-set clause. An arm that
    # trips a different clause than the one it names is not evidence for that clause (V3).
    noac_dir = tmp / "docs" / "execution" / "plans" / "2026-09-01-demo-thing-noac"
    noac_dir.mkdir(parents=True, exist_ok=True)
    (noac_dir / "implementation-plan.md").write_text(
        '---\ndate: "2026-09-01"\n---\n\n# Plan with no criteria\n', encoding="utf-8"
    )
    arm(
        "plan-with-no-acs-refused",
        "1/REFUSE",
        ["--handoff", w("noac_handoff.md", _GOOD_HANDOFF.replace(
            "2026-09-01-demo-thing/implementation-plan.md",
            "2026-09-01-demo-thing-noac/implementation-plan.md")),
         "--plan", str(noac_dir / "implementation-plan.md")],
        must_say="declares no AC-N identifiers",
    )
    arm(
        "unslugged-plan-path-is-usage",
        "2/USAGE",
        ["--handoff", handoff, "--plan", w("loose-plan.md", _GOOD_PLAN)],
        must_say="cannot derive a plan slug",
    )

    # -- review refusals --------------------------------------------------------
    arm(
        "review-wrong-mode-refused",
        "1/REFUSE",
        ["--review", review, "--review-state-only", "--expected-review-mode", "plan",
         "--expected-target-plan", plan, "--max-review-rounds", "6", "--output", str(tmp / "s2.json")],
        must_say="expected 'plan'",
    )
    arm(
        "review-wrong-target-refused",
        "1/REFUSE",
        ["--review", review, "--review-state-only",
         "--expected-target-plan", str(wrong_plan_dir / "implementation-plan.md"),
         "--max-review-rounds", "6", "--output", str(tmp / "s3.json")],
        must_say="which does not name",
    )
    arm(
        "review-unknown-mode-refused",
        "1/REFUSE",
        ["--review", w("badmode.md", _GOOD_REVIEW.replace('review_mode: "execution"', 'review_mode: "vibes"')),
         "--review-state-only", "--max-review-rounds", "6", "--output", str(tmp / "s4.json")],
        must_say="is not one of",
    )
    over_cap = _GOOD_REVIEW + "\n## Recheck (2026-09-03)\n\n### Verdict\n\n`approved`\n"
    arm(
        "review-over-round-cap-refused",
        "1/REFUSE",
        ["--review", w("overcap.md", over_cap), "--review-state-only",
         "--max-review-rounds", "1", "--output", str(tmp / "s5.json")],
        must_say="over the cap of 1",
    )
    arm(
        "review-under-cap-ok",
        "0/OK",
        ["--review", w("undercap.md", over_cap), "--review-state-only",
         "--max-review-rounds", "6", "--output", str(tmp / "s6.json")],
    )

    # -- approval refusals ------------------------------------------------------
    pending_state = str(tmp / "pending.json")
    pending_review = w("pending.md", _GOOD_REVIEW.replace('verdict: "approved"', 'verdict: "pending"'))
    arm(
        "pending-state-write-ok",
        "0/OK",
        ["--review", pending_review, "--review-state-only", "--max-review-rounds", "6",
         "--output", pending_state],
    )
    arm(
        "pending-not-approval-refused",
        "1/REFUSE",
        ["--review", pending_review, "--review-state-receipt", pending_state,
         "--approved-state-only", "--max-review-rounds", "6"],
        must_say="not 'approved'",
    )
    open_state = str(tmp / "open.json")
    open_review = w("open.md", _GOOD_REVIEW.replace("| rename | fixed |", "| rename | open |"))
    arm(
        "open-findings-state-write-ok",
        "0/OK",
        ["--review", open_review, "--review-state-only", "--max-review-rounds", "6",
         "--output", open_state],
    )
    arm(
        "approved-with-open-findings-refused",
        "1/REFUSE",
        ["--review", open_review, "--review-state-receipt", open_state,
         "--approved-state-only", "--max-review-rounds", "6"],
        must_say="not marked non-blocking",
    )
    # -- v2's blocking/severity split -------------------------------------------
    # An approval may carry an OPEN non-blocking finding (that is the whole point of
    # separating the axes), and must not carry a blocking one. Both directions are
    # asserted: a check that refused every open row would silently restore v1 and push
    # reviewers back into hiding observations in prose.
    for label, blocking, expect, says in (
        ("nonblocking", "no", "0/OK", None),
        ("blocking", "yes", "1/REFUSE", "not marked non-blocking"),
        # A Blocking column whose cell was never filled in. Unknown is not "no": the
        # ambiguous row refuses the approval instead of being waved through.
        # The pipe is escaped because that is how the template writes it and how a
        # reviewer copying the template will leave it. An unescaped one is a ragged row
        # and has its own arm below.
        ("unfilled-blocking-cell", r"{yes\|no}", "1/REFUSE", "not marked non-blocking"),
    ):
        v2_review = w(f"v2-{label}.md", _V2_REVIEW_TMPL.replace("{blocking}", blocking))
        v2_state = str(tmp / f"v2-{label}.json")
        arm(
            f"v2-{label}-state-write-ok",
            "0/OK",
            ["--review", v2_review, "--review-state-only", "--max-review-rounds", "6",
             "--output", v2_state],
        )
        arm(
            f"approved-with-open-{label}-finding",
            expect,
            ["--review", v2_review, "--review-state-receipt", v2_state,
             "--approved-state-only", "--max-review-rounds", "6"],
            must_say=says,
        )
    # -- the Status column is found by name, not by position ---------------------
    # The reason this matters is the direction it fails in. `open_findings` used to be
    # read from the last two cells of each row, so appending one column -- Owner,
    # Round, Verified-by, all things reviewers add -- pushed Status out of range, every
    # row read as not-open, and an `approved` verdict over an open blocking finding
    # passed the gate. Nobody re-verifies a gate after adding a table column.
    _open_blocking = _V2_REVIEW_TMPL.replace("{blocking}", "yes")
    shifted = _open_blocking.replace(
        "| # | Severity | Blocking | Finding | File:Line | Recommendation | Status |",
        "| # | Severity | Blocking | Finding | File:Line | Recommendation | Status | Owner | Round |",
    ).replace(
        "|---|---|---|---|---|---|---|", "|---|---|---|---|---|---|---|---|---|"
    ).replace(
        "| 1 | Low | yes | naming nit | a.py:3 | rename | open |",
        "| 1 | Low | yes | naming nit | a.py:3 | rename | open | reviewer-a | 1 |",
    )
    shifted_review = w("shifted.md", shifted)
    shifted_state = str(tmp / "shifted.json")
    arm(
        "status-not-last-column-state-write-ok",
        "0/OK",
        ["--review", shifted_review, "--review-state-only", "--max-review-rounds", "6",
         "--output", shifted_state],
    )
    arm(
        "approved-with-status-not-last-column-refused",
        "1/REFUSE",
        ["--review", shifted_review, "--review-state-receipt", shifted_state,
         "--approved-state-only", "--max-review-rounds", "6"],
        must_say="not marked non-blocking",
    )
    # The other direction, and the reason "scan the whole row" is not the fix either:
    # a Recommendation of "open a follow-up issue" must not make a fixed row open. This
    # arm is must-OK, so a checker that counts any occurrence of the word fails it.
    recommendation_open = _GOOD_REVIEW.replace(
        "| 1 | Low | naming nit | a.py:3 | rename | fixed |",
        "| 1 | Low | naming nit | a.py:3 | open a follow-up issue | fixed |",
    )
    ro_review = w("rec-open.md", recommendation_open)
    ro_state = str(tmp / "rec-open.json")
    arm(
        "recommendation-saying-open-state-write-ok",
        "0/OK",
        ["--review", ro_review, "--review-state-only", "--max-review-rounds", "6",
         "--output", ro_state],
    )
    arm(
        "approved-over-fixed-row-with-open-in-recommendation-ok",
        "0/OK",
        ["--review", ro_review, "--review-state-receipt", ro_state,
         "--approved-state-only", "--max-review-rounds", "6"],
    )
    # No Status column at all: the state of no row can be determined, so there is
    # nothing to approve over. Refused rather than defaulted to zero open findings.
    arm(
        "findings-table-without-status-column-refused",
        "1/REFUSE",
        ["--review", w("nostatus.md", _GOOD_REVIEW.replace(
            "| # | Severity | Finding | File:Line | Recommendation | Status |",
            "| # | Severity | Finding | File:Line | Recommendation |",
        ).replace(
            "|---|---|---|---|---|---|", "|---|---|---|---|---|"
        ).replace(
            "| 1 | Low | naming nit | a.py:3 | rename | fixed |",
            "| 1 | Low | naming nit | a.py:3 | rename |",
        )),
         "--review-state-only", "--max-review-rounds", "6",
         "--output", str(tmp / "nostatus.json")],
        must_say="no 'Status' column",
    )
    # A raw pipe inside a cell. Positional lookup on a ragged row is meaningless, and
    # the shift lands on Recommendation -- which reads as a closed row.
    arm(
        "ragged-findings-row-refused",
        "1/REFUSE",
        ["--review", w("ragged.md", _V2_REVIEW_TMPL.replace("{blocking}", "{yes|no}")),
         "--review-state-only", "--max-review-rounds", "6",
         "--output", str(tmp / "ragged.json")],
        must_say="unescaped pipe",
    )

    # The laundering path: edit the review after the receipt was written.
    edited = w("edited.md", _GOOD_REVIEW + "\n<!-- changed after the state check -->\n")
    edited_state = str(tmp / "edited.json")
    arm(
        "edited-state-write-ok",
        "0/OK",
        ["--review", edited, "--review-state-only", "--max-review-rounds", "6",
         "--output", edited_state],
    )
    Path(edited).write_text(_GOOD_REVIEW + "\n<!-- edited again -->\n", encoding="utf-8")
    arm(
        "stale-receipt-digest-refused",
        "1/REFUSE",
        ["--review", edited, "--review-state-receipt", edited_state, "--approved-state-only",
         "--max-review-rounds", "6"],
        must_say="written from a different version",
    )

    # -- reflection refusals ----------------------------------------------------
    arm(
        "reflection-missing-section-refused",
        "1/REFUSE",
        ["--reflection", w("norefl.md", _GOOD_REFLECTION.replace("## Pattern Extraction", "## Notes")),
         "--reflection-template", template],
        must_say="missing 1 section",
    )
    arm(
        "reflection-missing-schema-field-refused",
        "1/REFUSE",
        ["--reflection", w("nofield.md", _GOOD_REFLECTION.replace(
            'note: "nothing fought anything"\n', "")),
         "--reflection-schema", schema],
        must_say="omits 1 required field",
    )
    # The other half of honouring `required: false`. Without this arm, a checker that
    # demanded every schema field would look identical to a correct one, and it would
    # contradict the schema's own "NEVER schema-required" note on slim_candidate.
    arm(
        "optional-schema-field-absent-ok",
        "0/OK",
        ["--reflection", reflection, "--reflection-schema", schema],
    )
    arm(
        "reflection-unfilled-template-refused",
        "1/REFUSE",
        ["--reflection", w("unfilled.md", _GOOD_REFLECTION_TEMPLATE),
         "--reflection-template", template, "--reflection-schema", schema],
        must_say="unfilled template marker",
    )
    arm(
        "reflection-no-yaml-fence-refused",
        "1/REFUSE",
        ["--reflection", w("nofence.md", _GOOD_REFLECTION.split("```yaml")[0]),
         "--reflection-schema", schema],
        must_say="no fenced ```yaml block",
    )
    arm(
        "patterns-without-design-rule-refused",
        "1/REFUSE",
        ["--reflection", w("norule.md", re.sub(
            r"```\nRULE-1:.*?```\n", "", _GOOD_REFLECTION, flags=re.DOTALL)),
         "--reflection-schema", schema],
        must_say="records no 'RULE-N:'",
    )
    arm(
        "unsourced-design-rule-refused",
        "1/REFUSE",
        ["--reflection", w("nosource.md", _GOOD_REFLECTION.replace(
            "SOURCE: two rounds lost to a dropped AC in this session\n", "")),
         "--reflection-schema", schema],
        must_say="with no SOURCE line",
    )
    arm(
        "schema-without-fields-block-fails-closed",
        "3/FAIL-CLOSED",
        ["--reflection", reflection,
         "--reflection-schema", w("nofields.yaml", "# just a comment\nversion: 1\n")],
        must_say="no top-level 'fields:' block",
    )

    # -- fail-closed arms -------------------------------------------------------
    arm(
        "absent-handoff-fails-closed",
        "3/FAIL-CLOSED",
        ["--handoff", str(tmp / "nope.md"), "--plan", plan],
        must_say="not found",
    )
    arm(
        "absent-receipt-fails-closed",
        "3/FAIL-CLOSED",
        ["--review", review, "--review-state-receipt", str(tmp / "nope.json"),
         "--approved-state-only", "--max-review-rounds", "6"],
        must_say="not found",
    )
    arm(
        "receipt-missing-key-fails-closed",
        "3/FAIL-CLOSED",
        ["--review", review, "--review-state-receipt",
         w("short.json", json.dumps({"schema_version": SCHEMA_VERSION})),
         "--approved-state-only", "--max-review-rounds", "6"],
        must_say="is missing",
    )
    arm(
        "receipt-wrong-schema-fails-closed",
        "3/FAIL-CLOSED",
        ["--review", review, "--review-state-receipt",
         w("oldver.json", json.dumps({k: "x" for k in STATE_KEYS})),
         "--approved-state-only", "--max-review-rounds", "6"],
        must_say="this tool writes",
    )
    arm(
        "empty-handoff-refused",
        "1/REFUSE",
        ["--handoff", w("empty.md", "   \n"), "--plan", plan],
        must_say="is empty",
    )

    # -- usage arms -------------------------------------------------------------
    arm("no-artifact-is-usage", "2/USAGE", [], must_say="exactly one artifact family")
    arm(
        "mixed-families-is-usage",
        "2/USAGE",
        ["--handoff", handoff, "--reflection", reflection],
        must_say="exactly one artifact family",
    )
    arm(
        "review-without-stage-is-usage",
        "2/USAGE",
        ["--review", review, "--max-review-rounds", "6"],
        must_say="either --review-state-only",
    )
    arm(
        "review-both-stages-is-usage",
        "2/USAGE",
        ["--review", review, "--review-state-only", "--review-state-receipt", state_out,
         "--max-review-rounds", "6"],
        must_say="which is authoritative",
    )
    arm(
        "state-only-without-output-is-usage",
        "2/USAGE",
        ["--review", review, "--review-state-only", "--max-review-rounds", "6"],
        must_say="requires --output",
    )
    arm(
        "review-without-cap-is-usage",
        "2/USAGE",
        ["--review", review, "--review-state-only", "--output", str(tmp / "s7.json")],
        must_say="--max-review-rounds",
    )
    arm(
        "reflection-without-reference-is-usage",
        "2/USAGE",
        ["--reflection", reflection],
        must_say="needs --reflection-template",
    )

    # -- decisions-log reconciliation (HDP-8) -----------------------------------
    decided_plan = w("decided-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL)
    decided_reflection = w(
        "decided-reflection.md",
        _GOOD_REFLECTION.replace("### Decisions Log\n\nNone.\n", _DECISIONS_LOG_ROWS),
    )
    known_issues = w("known-issues.yaml", _DECISION_KNOWN_ISSUES)
    arm(
        "decision-source-reconciled-ok",
        "0/OK",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", decided_plan],
    )
    arm(
        "decision-issue-source-reconciled-ok",
        "0/OK",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", decided_plan, "--decision-source", known_issues,
         "--decision-issue", "CORE-DEMO"],
    )
    arm(
        "decision-source-without-decisions-ok",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", plan],
    )
    arm(
        "decision-placeholder-entry-refused",
        "1/REFUSE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", w("unfilled-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'question: "Which store?"', 'question: "{one line}"'))],
        must_say="still carries a template placeholder",
    )
    arm(
        "decision-issue-without-source-is-usage",
        "2/USAGE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-issue", "CORE-DEMO"],
        must_say="--decision-issue",
    )
    arm(
        "decision-source-without-reflection-is-usage",
        "2/USAGE",
        ["--handoff", handoff, "--plan", plan, "--decision-source", decided_plan],
        must_say="pass --reflection",
    )
    arm(
        "decision-source-missing-fails-closed",
        "3/FAIL-CLOSED",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", str(tmp / "absent-plan.md")],
        must_say="decision source not found",
    )

    # -- stage-log entries are stated in full; the reflection list holds no example --
    arm(
        "decision-pending-chosen-refused",
        "1/REFUSE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", w("pending-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'chosen: "SQLite"', 'chosen: "pending the human ruling"'))],
        must_say="is still pending",
    )
    arm(
        "decision-non-text-chosen-refused",
        "1/REFUSE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", w("non-text-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'chosen: "SQLite"', "chosen: 3"))],
        must_say="blank or non-text chosen",
    )
    arm(
        "decision-blank-reasoning-in-log-refused",
        "1/REFUSE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", w("blank-reason-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'reasoning: "precedent converges; two-way door"', 'reasoning: ""'))],
        must_say="blank or non-text reasoning",
    )
    arm(
        "decision-block-scalar-reasoning-ok",
        "0/OK",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", w("block-reason-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'reasoning: "precedent converges; two-way door"',
             "reasoning: |\n      precedent converges; two-way door"))],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "reflection-decisions-log-example-refused",
        "1/REFUSE",
        ["--reflection", w("example-log-reflection.md", _GOOD_REFLECTION.replace(
            "### Decisions Log\n\nNone.\n",
            "### Decisions Log\n\n- _{the choice in plain words}_ — [D-1](_{path to the stage log}_)\n")),
         "--reflection-template", template],
        must_say="template example",
    )
    arm(
        "reflection-decisions-log-link-list-ok",
        "0/OK",
        ["--reflection", w("link-log-reflection.md", _GOOD_REFLECTION.replace(
            "### Decisions Log\n\nNone.\n",
            "### Decisions Log\n\n- Chose SQLite for the store — [D-1](plan.md)\n")),
         "--reflection-template", template],
    )

    # -- HDP-10: a Decision Log is None. or one ```yaml fence, nowhere else ---------
    handoff_none = "## Decision Log\n\nNone.\n"
    arm(
        "handoff-decision-log-missing-refused",
        "1/REFUSE",
        ["--handoff", w("nodl.md", _GOOD_HANDOFF.replace(handoff_none, "")),
         "--handoff-structure-only"],
        must_say="## Decision Log",
    )
    arm(
        "handoff-decision-log-prose-refused",
        "1/REFUSE",
        ["--handoff", w("prosedl.md", _GOOD_HANDOFF.replace(
            handoff_none, "## Decision Log\n\nNo decisions were made.\n")),
         "--handoff-structure-only"],
        must_say="exactly 'None.'",
    )
    arm(
        "handoff-decision-log-text-fence-refused",
        "1/REFUSE",
        ["--handoff", w("textdl.md", _GOOD_HANDOFF.replace(
            handoff_none, "## Decision Log\n\n" + _DECISION_HANDOFF_ENTRY.replace(
                "```yaml", "```text"))),
         "--handoff-structure-only"],
        must_say="```yaml",
    )
    arm(
        "handoff-decision-log-empty-list-refused",
        "1/REFUSE",
        ["--handoff", w("emptydl.md", _GOOD_HANDOFF.replace(
            handoff_none, "## Decision Log\n\n```yaml\ndecision_log: []\n```\n")),
         "--handoff-structure-only"],
        must_say="spelled None.",
    )
    arm(
        "handoff-decision-log-entries-ok",
        "0/OK",
        ["--handoff", w("dl.md", _GOOD_HANDOFF.replace(
            handoff_none,
            "## Decision Log\n\n<!-- kept from the template -->\n\n" + _DECISION_HANDOFF_ENTRY)),
         "--handoff-structure-only"],
    )
    arm(
        "decision-text-fence-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("textfence-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```yaml", "```text"))],
        must_say="```yaml",
    )
    arm(
        "decision-bare-key-outside-fence-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("bare-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```yaml\n", "").replace("```\n", ""))],
        must_say="outside any fence",
    )

    # -- HDP-11: issue sequences at any indent, mapping keys in any order ------------
    indented_issues = w("known-issues-indented.yaml", _DECISION_KNOWN_ISSUES_INDENTED)
    arm(
        "decision-issue-indented-sequence-ok",
        "0/OK",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", decided_plan, "--decision-source", indented_issues,
         "--decision-issue", "CORE-DEMO"],
    )
    arm(
        "decision-stage-before-id-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("stage-first-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "  - id: D-1\n    stage: planning\n", "  - stage: planning\n    id: D-1\n"))],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "decision-item-without-id-refused",
        "1/REFUSE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", w("noid-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "  - id: D-1\n    stage: planning\n", "  - stage: planning\n"))],
        must_say="has no id",
    )
    arm(
        "decision-empty-key-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("emptykey-plan.md", _GOOD_PLAN
                                + "\n## Decision Log\n\n```yaml\ndecision_log:\n```\n")],
        must_say="no items",
    )
    arm(
        "decision-issue-absent-refused",
        "1/REFUSE",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", decided_plan, "--decision-source", known_issues,
         "--decision-issue", "NOPE-1"],
        must_say="has no issue NOPE-1",
    )

    # -- HDP-12: a Decisions Log row must disclose, not just enumerate ---------------
    def rows_reflection(name: str, rows: str) -> str:
        return w(name, _GOOD_REFLECTION.replace("### Decisions Log\n\nNone.\n", rows))


    # -- HDP-13: grouping §8 D-rows are carried into the consuming session ----------
    grouping = w("demo-session-grouping.md", _DECISION_GROUPING)
    arm(
        "grouping-source-reconciled-ok",
        "0/OK",
        ["--reflection", rows_reflection("grouped.md", _DECISIONS_LOG_ROWS + _GROUPING_ROWS),
         "--reflection-template", template,
         "--decision-source", decided_plan, "--decision-source", grouping],
    )
    arm(
        "grouping-decisions-read",
        "0/OK",
        ["--reflection", decided_reflection, "--reflection-template", template,
         "--decision-source", decided_plan, "--decision-source", grouping],
        must_say="3 stage-log decision(s) read",
    )
    arm(
        "grouping-table-wrong-shape-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("adhoc-session-grouping.md", _DECISION_GROUPING.split(
             "## 8. Open Decisions")[0] + "## 8. Open Decisions\n\n| # | Question | Resolution |\n"
             "|---|---|---|\n| 1 | Split? | **Decided** — no |\n\n## 9. Notes\n")],
        must_say="canonical",
    )
    arm(
        "grouping-none-ok",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", plan,
         "--decision-source", w("none-session-grouping.md", _DECISION_GROUPING.split(
             "## 8. Open Decisions")[0] + "## 8. Open Decisions\n\nNone.\n\n## 9. Notes\n")],
    )


    # -- HDP-15: indentation must not hide a recorded decision -------------------
    def indented(text: str, *, fence_too: bool) -> str:
        return "\n".join(
            "  " + line if line and (fence_too or not line.startswith("```")) else line
            for line in text.splitlines()
        ) + "\n"

    d1_reflection = rows_reflection(
        "d1-only.md", _DECISIONS_LOG_ROWS.replace(_DECISION_ROW_D3, ""))
    arm(
        "decision-indented-fence-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("indented-fence-plan.md",
                                _GOOD_PLAN + indented(_DECISION_PLAN_TAIL, fence_too=True))],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "decision-indented-root-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("indented-root-plan.md",
                                _GOOD_PLAN + indented(_DECISION_PLAN_TAIL, fence_too=False))],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "decision-indented-fence-ok",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("indented-fence-plan.md",
                                _GOOD_PLAN + indented(_DECISION_PLAN_TAIL, fence_too=True))],
    )
    arm(
        "decision-diff-excerpt-ignored-ok",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("diff-plan.md", _GOOD_PLAN
                                + "\n## Notes\n\n```diff\n+decision_log:\n+  - id: D-Q\n```\n")],
    )
    arm(
        "decision-indented-outside-fence-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("indented-bare-plan.md", _GOOD_PLAN
                                + "\n## Decision Log\n\n  decision_log:\n    - id: D-1\n")],
        must_say="outside any fence",
    )
    indented_root_handoff = w("indented-root-handoff.md", _GOOD_HANDOFF.replace(
        "## Decision Log\n\nNone.", "## Decision Log\n\n"
        + indented(_DECISION_HANDOFF_ENTRY, fence_too=False)))
    arm(
        "handoff-indented-root-structure-ok",
        "0/OK",
        ["--handoff", indented_root_handoff, "--handoff-structure-only"],
        must_say="1 decision(s) logged",
    )
    arm(
        "handoff-indented-root-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", indented_root_handoff],
        must_say="1 stage-log decision(s) read",
    )

    # -- HDP-16: the shipped handoff template must validate once filled in --------
    template_shape = (
        "## Decision Log\n\n<!-- instruction comment -->\n\n{body}\n---\n")
    arm(
        "handoff-template-separator-none-ok",
        "0/OK",
        ["--handoff", w("sep-none-handoff.md", _GOOD_HANDOFF.replace(
            "## Decision Log\n\nNone.\n", template_shape.format(body="None.\n"))),
         "--handoff-structure-only"],
        must_say="0 decision(s) logged",
    )
    arm(
        "handoff-template-separator-block-ok",
        "0/OK",
        ["--handoff", w("sep-block-handoff.md", _GOOD_HANDOFF.replace(
            "## Decision Log\n\nNone.\n", template_shape.format(body=_DECISION_HANDOFF_ENTRY))),
         "--handoff-structure-only"],
        must_say="1 decision(s) logged",
    )
    arm(
        "handoff-separator-then-prose-refused",
        "1/REFUSE",
        ["--handoff", w("sep-prose-handoff.md", _GOOD_HANDOFF.replace(
            "## Decision Log\n\nNone.\n", template_shape.format(body="None.\n\nI chose SQLite.\n"))),
         "--handoff-structure-only"],
        must_say="exactly 'None.' or one fenced",
    )
    shipped_handoff_template = Path(__file__).resolve().parents[1] / "templates" / "HANDOFF-TEMPLATE.md"
    if shipped_handoff_template.is_file():
        shipped = shipped_handoff_template.read_text(encoding="utf-8")
        shipped_match = re.search(
            r"^## Decision Log\n(?P<body>.*?)(?=^## |\Z)", shipped, re.MULTILINE | re.DOTALL)
        shipped_body = shipped_match.group("body") if shipped_match else ""
        for label, filled, want, must in [
            ("shipped-handoff-template-none-ok",
             re.sub(r"```yaml.*?```\n", "None.\n", shipped_body, count=1, flags=re.DOTALL),
             "0/OK", "0 decision(s) logged"),
            ("shipped-handoff-template-block-ok",
             re.sub(r"```yaml.*?```\n", _DECISION_HANDOFF_ENTRY, shipped_body, count=1,
                    flags=re.DOTALL),
             "0/OK", "1 decision(s) logged"),
            ("shipped-handoff-template-unfilled-refused", shipped_body, "1/REFUSE", "placeholder"),
        ]:
            arm(
                label, want,
                ["--handoff", w(label + ".md", _GOOD_HANDOFF.replace(
                    "## Decision Log\n\nNone.\n", "## Decision Log\n" + filled)),
                 "--handoff-structure-only"],
                must_say=must,
            )
    else:
        results.append(("shipped-handoff-template-present", "0/OK", "template file missing"))

    # -- HDP-17: valid YAML comments and unsupported roots in known-issues ----------
    arm(
        "issues-inline-comment-read",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", decided_plan,
         "--decision-source", w("commented-issues.yaml", _DECISION_KNOWN_ISSUES.replace(
             "issues:", "issues: # current issues", 1)),
         "--decision-issue", "CORE-DEMO"],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "enrichment-inline-comment-read",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", decided_plan,
         "--decision-source", w("commented-enrichment.yaml", _DECISION_KNOWN_ISSUES.replace(
             "  enrichment:", "  enrichment: # facts")),
         "--decision-issue", "CORE-DEMO"],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "decision-log-inline-comment-read",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", decided_plan,
         "--decision-source", w("commented-log.yaml", _DECISION_KNOWN_ISSUES.replace(
             "    decision_log:", "    decision_log: # rulings")),
         "--decision-issue", "CORE-DEMO"],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "issues-nested-root-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("nested-issues.yaml", "container:\n" + "".join(
             "  " + line + "\n" for line in _DECISION_KNOWN_ISSUES.splitlines())),
         "--decision-issue", "CORE-DEMO"],
        must_say="root-level issues:",
    )

    # -- HDP-18: the grouping is the one the plan declares, whatever its filename ---
    unnamed_grouping = w("sessions.md", _DECISION_GROUPING)
    arm(
        "grouping-any-filename-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", plan, "--decision-source", unnamed_grouping],
        must_say="2 stage-log decision(s) read",
    )
    declared_plan = w("declared-plan.md", _GOOD_PLAN.replace(
        'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "'
        + Path(grouping).as_posix() + '"\n', 1))
    arm(
        "grouping-declared-supplied-ok",
        "0/OK",
        ["--reflection", rows_reflection("grouped-2.md", _DECISIONS_LOG_ROWS + _GROUPING_ROWS),
         "--reflection-template", template,
         "--decision-source", declared_plan, "--decision-source", grouping],
    )
    arm(
        "grouping-declared-not-supplied-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", declared_plan],
        must_say="declares grouping_source",
    )
    arm(
        "grouping-declared-other-file-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", declared_plan,
         "--decision-source", w("other-session-grouping.md", _DECISION_GROUPING.split(
             "## 8. Open Decisions")[0] + "## 8. Open Decisions\n\nNone.\n\n## 9. Notes\n")],
        must_say="declares grouping_source",
    )
    arm(
        "grouping-placeholder-source-ok",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("placeholder-plan.md", _GOOD_PLAN.replace(
             'date: "2026-09-01"\n',
             'date: "2026-09-01"\ngrouping_source: "{.agent/context/grouping/{file}.md | null}"\n', 1))],
    )

    # -- HDP-19: malformed YAML is refused, not read as a record --------------------
    arm(
        "handoff-malformed-yaml-refused",
        "1/REFUSE",
        ["--handoff", w("malformed-handoff.md", _GOOD_HANDOFF.replace(
            "## Decision Log\n\nNone.", "## Decision Log\n\n```yaml\ndecision_log:\n"
            "  - id: D-2\n    stage: execution\n    question: [oops\n```")),
         "--handoff-structure-only"],
        must_say="not valid YAML",
    )
    arm(
        "decision-malformed-matched-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("malformed-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'question: "Which store?"', "question: [oops"))],
        must_say="not valid YAML",
    )
    arm(
        "decision-unclosed-quote-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("unclosed-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             'chosen: "SQLite"', 'chosen: "SQLite'))],
        must_say="not valid YAML",
    )
    arm(
        "decision-dedent-to-unknown-level-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("dedent-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "    resolution: autonomous", "   resolution: autonomous"))],
        must_say="not valid YAML",
    )

    # -- HDP-20: a decision_log: nested under another key is refused, not read as empty
    nested_tail = "\n## Decision Log\n\n```yaml\nwrapper:\n" + "".join(
        "  " + line + "\n" for line in _DECISION_PLAN_TAIL.split("```yaml\n", 1)[1]
        .split("```", 1)[0].splitlines()) + "```\n"
    arm(
        "decision-nested-key-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("nested-plan.md", _GOOD_PLAN + nested_tail)],
        must_say="nested under",
    )
    arm(
        "decision-nested-key-yaml-file-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("nested.yaml", "wrapper:\n  decision_log:\n  - id: D-1\n")],
        must_say="nested under",
    )
    arm(
        "decision-root-key-matched-ok",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", decided_plan],
    )

    # -- HDP-21: the declared grouping binds one file, resolved from the plan's root --
    def grouping_at(path: Path, text: str) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    empty_grouping = _DECISION_GROUPING.split("## 8. Open Decisions")[0] + (
        "## 8. Open Decisions\n\nNone.\n\n## 9. Notes\n")
    bind = tmp / "bind"
    bound_actual = grouping_at(bind / ".agent" / "context" / "grouping" / "demo.md", _DECISION_GROUPING)
    bound_decoy = grouping_at(bind / "other" / ".agent" / "context" / "grouping" / "demo.md", empty_grouping)
    bound_plan = grouping_at(bind / "plan.md", _GOOD_PLAN.replace(
        'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "./.agent/context/grouping/demo.md "\n', 1))
    arm(
        "grouping-declared-same-suffix-decoy-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", bound_plan, "--decision-source", bound_decoy],
        must_say="declares grouping_source",
    )
    arm(
        "grouping-declared-root-resolved-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", bound_plan, "--decision-source", bound_actual],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "grouping-declared-root-resolved-ok",
        "0/OK",
        ["--reflection", rows_reflection("grouped-3.md", _DECISIONS_LOG_ROWS.split("| D-1")[0] + _GROUPING_ROWS),
         "--reflection-template", template,
         "--decision-source", bound_plan, "--decision-source", bound_actual],
    )
    base = tmp / "basename"
    (base / ".git").mkdir(parents=True)
    base_actual = grouping_at(base / "demo.md", _DECISION_GROUPING)
    base_decoy = grouping_at(base / "other" / "demo.md", empty_grouping)
    base_plan = grouping_at(base / "plan.md", _GOOD_PLAN.replace(
        'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "demo.md"\n', 1))
    arm(
        "grouping-declared-basename-decoy-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", base_plan, "--decision-source", base_decoy],
        must_say="declares grouping_source",
    )
    arm(
        "grouping-declared-basename-beside-plan-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", base_plan, "--decision-source", base_actual],
        must_say="2 stage-log decision(s) read",
    )
    # A `.git` entry ends the root search: an outer `.agent` above the plan's
    # repository (such as the home `~/.agent`) is never the plan's root.
    nest = tmp / "repo-boundary"
    (nest / ".agent").mkdir(parents=True)
    nest_decoy = grouping_at(nest / "demo.md", empty_grouping)
    nest_plan_text = _GOOD_PLAN.replace(
        'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "demo.md"\n', 1)
    (nest / "repo" / ".git").mkdir(parents=True)
    nest_plan = grouping_at(nest / "repo" / "plan.md", nest_plan_text)
    nest_actual = grouping_at(nest / "repo" / "demo.md", _DECISION_GROUPING)
    arm(
        "grouping-declared-repo-boundary-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", nest_plan, "--decision-source", nest_actual],
        must_say="2 stage-log decision(s) read",
    )
    (nest / "gitfile-repo").mkdir(parents=True)
    (nest / "gitfile-repo" / ".git").write_text("gitdir: ../elsewhere\n", encoding="utf-8")
    gitfile_plan = grouping_at(nest / "gitfile-repo" / "plan.md", nest_plan_text)
    gitfile_actual = grouping_at(nest / "gitfile-repo" / "demo.md", _DECISION_GROUPING)
    arm(
        "grouping-declared-repo-boundary-gitfile-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", gitfile_plan, "--decision-source", gitfile_actual],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "grouping-declared-repo-boundary-outer-decoy-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", nest_plan, "--decision-source", nest_decoy],
        must_say="declares grouping_source",
    )

    # -- HDP-22: the bounded grammar refuses malformed flow, escapes and mixed blocks --
    for label, extra in [
        ("flow-mismatched", "    extra: [oops}\n"),
        ("flow-empty-entry", "    extra: [a,,b]\n"),
        ("flow-map-mismatched", "    extra: {a: [1}\n"),
        ("invalid-escape", '    extra: "bad\\q"\n'),
        ("mixed-map-sequence", "    extra:\n      key: value\n      - item\n"),
        ("mixed-sequence-map", "    extra:\n      - item\n      key: value\n"),
        ("child-under-scalar", "    extra:\n      - id: X\n          child: invalid\n"),
        ("child-under-flow", "    extra: [a]\n      child: invalid\n"),
    ]:
        arm(
            f"decision-{label}-refused",
            "1/REFUSE",
            ["--reflection", d1_reflection, "--reflection-template", template,
             "--decision-source", w(f"{label}-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
                 "```\n", extra + "```\n"))],
            must_say="not valid YAML",
        )
    arm(
        "decision-flow-and-escapes-ok",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("flow-ok-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```\n",
             '    extra: {a: 1, b: [x, "y, z", \'q\'], c: [], d: }\n'
             '    escapes: "tab\\t quote\\" slash\\/ hex\\x41 uni\\u00e9 back\\\\"\n'
             "    trailing: [a, b, ]\n"
             "    nested:\n      - id: X\n        note: v\n      - id: Y\n"
             "    alone:\n      -\n        id: Z\n"
             "```\n"))],
    )

    # -- HDP-23: a source is classified by its structure, never by its filename -------
    arm(
        "grouping-named-plan-read-as-plan",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("grouping-parser-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL)],
        must_say="1 stage-log decision(s) read",
    )
    grouping_named_handoff = w("grouping-parser-handoff.md", _GOOD_HANDOFF.replace(
        "## Decision Log\n\nNone.", "## Decision Log\n\n" + _DECISION_HANDOFF_ENTRY))
    arm(
        "grouping-named-handoff-structure-ok",
        "0/OK",
        ["--handoff", grouping_named_handoff, "--handoff-structure-only"],
    )
    arm(
        "grouping-named-handoff-read-as-handoff",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", grouping_named_handoff],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "grouping-with-decision-log-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("mixed-grouping.md", _DECISION_GROUPING + _DECISION_PLAN_TAIL)],
        must_say="one kind of source",
    )
    arm(
        "handoff-with-open-decisions-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("mixed-handoff.md", _GOOD_HANDOFF + "\n## 8. Open Decisions\n\nNone.\n")],
        must_say="one kind of source",
    )
    declared_handoff_dir = tmp / "declared-handoff"
    (declared_handoff_dir / ".git").mkdir(parents=True)
    arm(
        "grouping-declared-with-plan-source-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", grouping_at(declared_handoff_dir / "plan.md", _GOOD_PLAN.replace(
             'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "demo.md"\n', 1)),
         "--decision-source", grouping_at(declared_handoff_dir / "demo.md", _GOOD_HANDOFF)],
        must_say="one kind of source",
    )

    # -- HDP-24: a valid root decision_log must not mask a second, nested one ------------
    hidden_block = (
        "wrapper:\n"
        "  decision_log:\n"
        "    - id: D-HIDDEN\n"
        "      stage: planning\n"
        '      question: "Hidden?"\n'
        "      resolution: autonomous\n"
        '      chosen: "yes"\n'
        "      source_tag: Local Canon\n"
        '      reasoning: "never reconciled"\n'
    )
    arm(
        "decision-root-plus-nested-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("root-plus-nested-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```\n", hidden_block + "```\n"))],
        must_say="nested under",
    )
    root_plus_nested_handoff = w("root-plus-nested-handoff.md", _GOOD_HANDOFF.replace(
        "## Decision Log\n\nNone.",
        "## Decision Log\n\n" + _DECISION_HANDOFF_ENTRY.replace(
            "```\n", hidden_block.replace("stage: planning", "stage: execution") + "```\n")))
    arm(
        "decision-root-plus-nested-handoff-structure-refused",
        "1/REFUSE",
        ["--handoff", root_plus_nested_handoff, "--handoff-structure-only"],
        must_say="nested under",
    )
    d2_reflection = rows_reflection("d2-only.md", _DECISIONS_LOG_ROWS.split("| D-1")[0] + (
        "| D-2 | execution | Retry budget? | autonomous | 3 | Local Canon "
        "| matches the client default; two-way door | — |\n"))
    arm(
        "decision-root-plus-nested-handoff-reconcile-refused",
        "1/REFUSE",
        ["--reflection", d2_reflection, "--reflection-template", template,
         "--decision-source", root_plus_nested_handoff],
        must_say="nested under",
    )
    arm(
        "decision-root-plus-nested-yaml-file-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("root-plus-nested.yaml",
                                "decision_log:\n- id: D-1\n  stage: planning\n" + hidden_block)],
        must_say="nested under",
    )
    arm(
        "decision-duplicate-root-key-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("duplicate-root-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```\n", "decision_log:\n  - id: D-HIDDEN\n    stage: planning\n```\n"))],
        must_say="second root decision_log",
    )
    arm(
        "decision-log-named-in-scalars-and-comments-ok",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("scalar-mention-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```\n",
             '    note: "see the decision_log: fence in the handoff"\n'
             "    # decision_log: is the root key of this block\n"
             "    memo: |\n"
             "      decision_log: mentioned inside a block scalar\n"
             "```\n"))],
    )

    # -- HDP-25: a heading inside a fence or comment is not the file's structure ---------
    fenced_heading = (
        "\n## Notes\n\nThe grouping template reads:\n\n"
        "```markdown\n## 8. Open Decisions\n\nNone.\n\n## 9. Notes\n```\n"
    )
    fenced = tmp / "fenced-heading"
    (fenced / ".git").mkdir(parents=True)
    fenced_plan = grouping_at(fenced / "plan.md", _GOOD_PLAN.replace(
        'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "demo.md"\n', 1) + fenced_heading)
    fenced_grouping = grouping_at(fenced / "demo.md", _DECISION_GROUPING)
    arm(
        "grouping-fenced-heading-declared-omitted-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", fenced_plan],
        must_say="declares grouping_source",
    )
    arm(
        "grouping-fenced-heading-declared-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", fenced_plan, "--decision-source", fenced_grouping],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "grouping-fenced-heading-declared-reconciled-ok",
        "0/OK",
        ["--reflection", rows_reflection("grouped-fenced.md", _DECISIONS_LOG_ROWS.split("| D-1")[0] + _GROUPING_ROWS),
         "--reflection-template", template,
         "--decision-source", fenced_plan, "--decision-source", fenced_grouping],
    )
    arm(
        "plan-fenced-heading-read-as-plan",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("fenced-heading-plan.md", _GOOD_PLAN + fenced_heading + _DECISION_PLAN_TAIL)],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "plan-commented-heading-read-as-plan",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("commented-heading-plan.md", _GOOD_PLAN + (
             "\n<!--\n## 8. Open Decisions\n\nNone.\n-->\n") + _DECISION_PLAN_TAIL)],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "grouping-declaring-grouping-source-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("self-declaring-grouping.md",
                                '---\ngrouping_source: "demo.md"\n---\n' + _DECISION_GROUPING)],
        must_say="one kind of source",
    )
    arm(
        "grouping-fenced-example-before-real-section-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("fenced-example-grouping.md", _DECISION_GROUPING.replace(
             "## 8. Open Decisions",
             "```markdown\n## 8. Open Decisions\n\nNone.\n\n## 9. Notes\n```\n\n"
             "<!--\n## 8. Open Decisions\n\nNone.\n-->\n\n## 8. Open Decisions", 1))],
        must_say="2 stage-log decision(s) read",
    )

    # -- HDP-27: a decision_log key is a key wherever YAML puts it ----------------------
    def fenced_plan(name: str, block: str) -> str:
        return w(name, _GOOD_PLAN + "\n## Decision Log\n\n```yaml\n" + block + "```\n")

    sequence_item_log = "- decision_log:\n    - id: D-HIDDEN\n      stage: planning\n"
    flow_only_log = "wrapper: {decision_log: [{id: D-HIDDEN, stage: planning}]}\n"
    arm(
        "decision-sequence-item-root-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", fenced_plan("sequence-item-plan.md", sequence_item_log)],
        must_say="sequence item",
    )
    arm(
        "decision-flow-only-nested-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", fenced_plan("flow-only-plan.md", flow_only_log)],
        must_say="flow collection",
    )
    arm(
        "decision-quoted-root-key-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", fenced_plan(
             "quoted-root-plan.md", '"decision_log":\n  - id: D-1\n    stage: planning\n    question: "Q?"\n'
             '    chosen: "A"\n    reasoning: "R"\n')],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "decision-sequence-item-outside-fence-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("sequence-item-prose-plan.md",
                                _GOOD_PLAN + "\n## Decision Log\n\n" + sequence_item_log)],
        must_say="outside any fence",
    )
    for shape, block in (("sequence-item", sequence_item_log), ("flow-only", flow_only_log)):
        arm(
            f"grouping-{shape}-log-in-other-section-refused",
            "1/REFUSE",
            ["--reflection", reflection, "--reflection-template", template,
             "--decision-source", w(f"grouping-{shape}-log.md", empty_grouping + (
                 "\n```yaml\n" + block + "```\n"))],
            must_say="one kind of source",
        )

    # -- HDP-28: a flow collection is walked for the key too --------------------------
    flow_beside_root = _DECISION_PLAN_TAIL.replace("```\n", flow_only_log + "```\n")
    arm(
        "decision-root-plus-flow-nested-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("root-plus-flow-plan.md", _GOOD_PLAN + flow_beside_root)],
        must_say="flow collection",
    )
    arm(
        "decision-root-plus-flow-nested-handoff-structure-refused",
        "1/REFUSE",
        ["--handoff", w("root-plus-flow-handoff.md", _GOOD_HANDOFF.replace(
            "## Decision Log\n\nNone.",
            "## Decision Log\n\n" + _DECISION_HANDOFF_ENTRY.replace(
                "```\n", flow_only_log.replace("planning", "execution") + "```\n"))),
         "--handoff-structure-only"],
        must_say="flow collection",
    )
    arm(
        "decision-root-plus-flow-nested-yaml-file-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("root-plus-flow.yaml",
                                "decision_log:\n- id: D-1\n  stage: planning\n" + flow_only_log)],
        must_say="flow collection",
    )
    arm(
        "decision-flow-scalars-naming-the-key-ok",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("flow-scalar-mention-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```\n",
             '    tags: ["decision_log: mention", "other"]\n'
             '    extra: { note: "decision_log: text" }\n'
             "```\n"))],
    )

    # -- HDP-29: a tilde fence is a fence ----------------------------------------------
    tilde_example = "~~~markdown\n## 8. Open Decisions\n\nNone.\n\n## 9. Notes\n~~~\n"
    arm(
        "grouping-tilde-fenced-example-before-real-section-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("tilde-example-grouping.md", _DECISION_GROUPING.replace(
             "## 8. Open Decisions", tilde_example + "\n## 8. Open Decisions", 1))],
        must_say="2 stage-log decision(s) read",
    )
    tilde = tmp / "tilde-heading"
    (tilde / ".git").mkdir(parents=True)
    tilde_plan = grouping_at(tilde / "plan.md", _GOOD_PLAN.replace(
        'date: "2026-09-01"\n', 'date: "2026-09-01"\ngrouping_source: "demo.md"\n', 1)
        + "\n## Notes\n\n" + tilde_example)
    tilde_grouping = grouping_at(tilde / "demo.md", _DECISION_GROUPING)
    arm(
        "grouping-tilde-fenced-heading-declared-reconciled-ok",
        "0/OK",
        ["--reflection", rows_reflection("grouped-tilde.md", _DECISIONS_LOG_ROWS.split("| D-1")[0] + _GROUPING_ROWS),
         "--reflection-template", template,
         "--decision-source", tilde_plan, "--decision-source", tilde_grouping],
    )
    arm(
        "plan-tilde-fenced-heading-read-as-plan",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("tilde-heading-plan.md",
                                _GOOD_PLAN + "\n## Notes\n\n" + tilde_example + _DECISION_PLAN_TAIL)],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "decision-tilde-yaml-fence-read",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("tilde-yaml-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```yaml\n", "~~~yaml\n").replace("```\n", "~~~\n"))],
        must_say="1 stage-log decision(s) read",
    )
    arm(
        "decision-tilde-text-fence-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("tilde-text-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```yaml\n", "~~~text\n").replace("```\n", "~~~\n"))],
        must_say="inside a ~~~text fence",
    )

    # -- HDP-30: a duplicate key inside one record is refused, not first-wins -----------
    duplicate_id = _DECISION_PLAN_TAIL.replace("  - id: D-1\n", "  - id: D-1\n    id: D-LOST\n")
    arm(
        "decision-duplicate-id-in-record-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("duplicate-id-plan.md", _GOOD_PLAN + duplicate_id)],
        must_say="'id' twice",
    )
    arm(
        "decision-duplicate-id-in-record-handoff-structure-refused",
        "1/REFUSE",
        ["--handoff", w("duplicate-id-handoff.md", _GOOD_HANDOFF.replace(
            "## Decision Log\n\nNone.",
            "## Decision Log\n\n" + _DECISION_HANDOFF_ENTRY.replace(
                "  - id: D-2\n", "  - id: D-2\n    id: D-LOST\n"))),
         "--handoff-structure-only"],
        must_say="'id' twice",
    )
    arm(
        "decision-duplicate-nested-key-yaml-file-refused",
        "1/REFUSE",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("duplicate-nested.yaml",
                                "decision_log:\n- id: D-1\n  stage: planning\n"
                                "  research:\n    engine: none\n    engine: tavily\n")],
        must_say="'engine' twice",
    )
    arm(
        "decision-same-key-in-distinct-mappings-ok",
        "0/OK",
        ["--reflection", d1_reflection, "--reflection-template", template,
         "--decision-source", w("distinct-mappings-plan.md", _GOOD_PLAN + _DECISION_PLAN_TAIL.replace(
             "```\n",
             "    alternatives:\n"
             "      - id: A-1\n"
             "        engine: none\n"
             "      - id: A-2\n"
             "        engine: none\n"
             '    # id: a comment is not a key\n'
             '    memo: "id: text is not a key"\n'
             "```\n"))],
    )

    # -- HDP-31: `plan_source: null` is no plan_source ---------------------------------
    arm(
        "grouping-plan-source-null-read-as-grouping",
        "0/OK",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("plan-source-null-grouping.md",
                                "---\nplan_source: null\n---\n" + _DECISION_GROUPING)],
        must_say="2 stage-log decision(s) read",
    )
    arm(
        "grouping-plan-source-null-reconciled-ok",
        "0/OK",
        ["--reflection", rows_reflection("grouped-null.md", _DECISIONS_LOG_ROWS.split("| D-1")[0] + _GROUPING_ROWS),
         "--reflection-template", template,
         "--decision-source", w("plan-source-tilde-grouping.md",
                                "---\nplan_source: ~\n---\n" + _DECISION_GROUPING)],
    )
    arm(
        "grouping-plan-source-string-refused",
        "1/REFUSE",
        ["--reflection", reflection, "--reflection-template", template,
         "--decision-source", w("plan-source-string-grouping.md",
                                '---\nplan_source: "null"\n---\n' + _DECISION_GROUPING)],
        must_say="one kind of source",
    )

    failures = [r for r in results if r[1] != r[2]]
    must_ok = sum(1 for r in results if r[1] == "0/OK")
    for label, want, got in results:
        flag = "ok  " if want == got else "FAIL"
        print(f"  {flag} {label} want={want} got={got}")
    print(
        f"\nRESULT: {len(results)} arm(s), {len(failures)} failure(s) "
        f"[{must_ok} must-OK arms, so the tool is not refusing everything]"
    )
    return 1 if failures else 0


# --------------------------------------------------------------------------- cli


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="validate_closeout_artifacts.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--handoff",
        action="append",
        default=None,
        help="the handoff; repeatable with --stage (the other modes read the last one)",
    )
    p.add_argument("--plan")
    p.add_argument("--handoff-structure-only", action="store_true")
    p.add_argument(
        "--ac-coverage-only",
        action="store_true",
        help="only prove every plan AC-ID appears in the handoff",
    )
    p.add_argument("--review")
    p.add_argument("--review-state-only", action="store_true")
    p.add_argument("--review-state-receipt")
    p.add_argument(
        "--approved-state-only",
        action="store_true",
        help="accepted for symmetry with --review-state-only; the receipt is what decides",
    )
    p.add_argument("--expected-review-mode", default="")
    p.add_argument("--expected-target-plan", default="")
    p.add_argument("--max-review-rounds", type=int)
    p.add_argument("--output")
    p.add_argument("--reflection")
    p.add_argument("--reflection-template")
    p.add_argument("--reflection-schema")
    p.add_argument(
        "--require-residue",
        action="store_true",
        help="a v3 reflection-only check that needs the filled residue ledger (H2-3d)",
    )
    p.add_argument(
        "--decision-source",
        action="append",
        default=None,
        help=(
            "plan / handoff markdown (fenced decision_log YAML), a session grouping (its "
            "## 8. Open Decisions table; the file a plan declares as grouping_source must "
            "be supplied) or a YAML file whose decisions must each have a row in the "
            "reflection's Decisions Log; repeatable"
        ),
    )
    p.add_argument(
        "--decision-issue",
        help="issue ID whose enrichment.decision_log to read from a known-issues --decision-source",
    )
    p.add_argument("--selftest", action="store_true", help="prove every refusal can fire")
    stage = p.add_argument_group("closeout stages (R§4.6)")
    stage.add_argument(
        "--stage",
        help=f"run one closeout stage's check matrix ({', '.join(STAGES)}) and print its JSON",
    )
    stage.add_argument(
        "--full",
        action="store_true",
        help="the whole closeout in one pass; a different mode from --stage",
    )
    stage.add_argument(
        "--for-produce",
        action="store_true",
        help="the final stage as `final --produce` calls it: the audit and the receipt wait",
    )
    for flag in (
        "--task",
        "--handoff-template",
        "--metrics",
        "--known-issues",
        "--known-issues-yaml",
        "--known-issues-archive",
        "--current-focus",
        "--grouping",
        "--ledger-db",
        "--commit-manifest",
        "--repo",
        "--plan-slug",
        "--date",
    ):
        stage.add_argument(flag)
    stage.add_argument(
        "--issue", action="append", help="A resolved issue of the plan; repeat it once per issue."
    )
    stage.add_argument("--meu", action="append", help="An MEU of the plan; repeat it once per MEU.")
    # The C4 screen of a small session's result.
    p.add_argument("--screen-c4", dest="screen_c4", action="store_true")
    p.add_argument("--session")
    p.add_argument("--base")
    p.add_argument("--commit")
    return p


def main(argv: list[str] | None = None, parser: argparse.ArgumentParser | None = None) -> int:
    parser = parser or build_parser()
    argv = sys.argv[1:] if argv is None else argv

    # argparse exits 2 on a bad flag, which already matches USAGE. Intercepting it
    # would only risk turning a malformed invocation into a different code.
    args = parser.parse_args(argv)

    if args.screen_c4:
        absent = [
            "--" + name.replace("_", "-")
            for name in SCREEN_C4_FLAGS
            if getattr(args, name) in (None, "")
        ]
        if absent:
            parser.error("--screen-c4 needs " + ", ".join(absent))
        lines = screen_c4_lines(
            Path(args.repo),
            args.plan_slug,
            args.grouping,
            args.session,
            args.base,
            args.commit,
        )
        print("\n".join(lines))
        return 0 if lines[0].startswith("screen_ok ") else 1

    if args.selftest:
        return selftest()
    if args.stage is not None:
        return run_stage(args)
    args.handoff = args.handoff[-1] if args.handoff else None

    try:
        notes = run(args)
    except Refuse as exc:
        print(f"REFUSE: {exc}")
        return 1
    except FailClosed as exc:
        print(f"FAIL-CLOSED: {exc}")
        return 3
    except Usage as exc:
        print(f"USAGE: {exc}")
        return 2
    print("OK: " + "; ".join(notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
