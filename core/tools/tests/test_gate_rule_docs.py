"""The one full gate runs once, after the review approves (MEU-984 in the D6 wording).

Ported from the project test of MEU-984 (AC-984.1 to .7) with the framework paths and the
framework D6 wording: inside the review rounds the D6 static and targeted checks only, and
after approval one fresh full gate (H1-2). Each test checks the real file first. Then it
writes each mutated copy of the Negative Test column to ``tmp_path``, reads it back and
proves that the same check refuses it. ``test_f2p_fw_old_rule_census`` is framework-only:
no shipped file under ``core/`` states the old rule (a full gate before the final review).
Do not skip, only, or early-return (G36).
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TT = ROOT / "templates" / "TASK-TEMPLATE.md"
ES = ROOT / ".agent" / "workflows" / "execution-session.md"
CD = ROOT / ".agent" / "skills" / "cli-dispatch" / "SKILL.md"
ECR = ROOT / ".agent" / "workflows" / "execution-critical-review.md"
HT = ROOT / "templates" / "HANDOFF-TEMPLATE.md"
TS = ROOT / ".agent" / "docs" / "testing-strategy.md"
CMD = ROOT / ".agent" / "docs" / "commands.md"

Docs = dict[str, str]
Check = Callable[[Docs], list[str]]

#: AC-984.1: the H1 rows in file order, and the Depends-on cell of six rows. The framework
#: has the review rows H1-7a and H1-7b, and H1-6b (the D6 full-evidence check) runs after
#: the gate.
H1_ORDER = (
    "H1-1",
    "H1-3",
    "H1-4",
    "H1-5",
    "H1-6",
    "H1-6a",
    "H1-7",
    "H1-7a",
    "H1-7b",
    "H1-2",
    "H1-2a",
    "H1-6b",
)
DEPENDS = {
    "H1-3": "H1-1",
    "H1-7": "H1-6a",
    "H1-2": "H1-7b",
    "H1-2a": "H1-2",
    "H1-6b": "H1-2a",
    "H2-1": "H1-6b",
}
#: The approval row: the divider sits between it and H1-2.
APPROVAL_ROW = "H1-7b"
DIVIDER = "After approval — the one full gate — continue, not a stop"
ROW_ID = re.compile(r"^\| (H[12]-\d+[ab]?) \|")
CELL_SPLIT = re.compile(r"(?<!\\)\|")
DEPENDS_CELL = 5

#: AC-984.2: the two routes of H1-2a.
NO_DELTA_IN_CANDIDATE = re.compile(
    r"no tree delta runs in the candidate", re.IGNORECASE
)
#: The main-tree route compares the D6 input identity of the gate with the tree.
MAIN_ROUTE = "D6 input identity"

#: AC-984.3: the correction loop and the D6 checks.
ES_REVIEW_HEADING = "### 4c. Auto-Dispatch Execution Critical Review"
TS_PIPELINE_HEADING = "## Validation Pipeline"
TS_LADDER_LEAD = "Run cheap static checks then affected targeted checks."
ES_TARGETED = "run the D6 targeted checks on the touched files"
ROUNDS = "Inside the review rounds"
ROUND_TIERS = "the D6 static and targeted checks"
AFTER_APPROVAL = "After approval, one fresh full gate runs once (H1-2)"
OLD_TIERS_TAIL = "one fresh full gate on the final tree before re-dispatch"
TS_REUSE = (
    "never the post-approval receipt: the H1-2 fresh full gate never reuses a result"
)
REUSE_RE = re.compile(r"\breus", re.IGNORECASE)

#: AC-984.4: the review input and the two gate labels.
PRE_LABEL = "`pre-review (MEU scope)`"
POST_LABEL = "`post-approval (full)`"
PRE_GATE = "run the D6 static and targeted checks once on the main tree"
ES_CLONE = (
    "The full gate of `H1-2` runs once, after the review approves, "
    "on a gate candidate, never in the clone."
)
CD_TREE = "the one full gate (H1-2) runs after approval"
DR7 = (
    "| DR-7 | Evidence freshness | Handoff-claimed counts match the targeted receipts "
    "and the pre-review MEU-scope gate |"
)
DR7_OLD = "| DR-7 | Evidence freshness | Handoff-claimed counts match reproduced command output |"
HT_RECHECK = (
    "4. Run the targeted and MEU-scope commands independently. "
    "The full gate runs after approval."
)
HT_QGR_HEADING = "### Quality Gate Results"

#: AC-984.5: the identity file before each dispatch, the identity check first in H1-2.
IDENTITY_FILE = "identity-r<n>.sha"
IDENTITY_FOREIGN = "identity_foreign:<path>"

#: AC-984.6: a red after approval, and the re-pin of a pinned file.
NO_KI_WAIVER = "Never file the red as a known issue to pass the gate"

#: AC-984.7: the v2.1 blockquote and bullet.
BLOCKQUOTE_ADD = "Then the one full gate (H1-2) and its check (H1-2a) run once."
BULLET_LEAD = "- **The review barrier resolves the old reflection↔review cycle:**"
SEQUENCES_LEAD = (
    "The one full gate runs once, after the review approves, in one of three sequences:"
)
OLD_BULLET_TAIL = (
    "The fresh full gate (H1-2) and the tree-delta check (H1-2a) run after the "
    "handoffs, so the gated tree is the reviewed tree."
)

#: OLD_RULE_SITES: the old rule (a full gate before the final review), case folded and
#: whitespace folded, and the D6 wording that each site file states after the port.
OLD_RULE_RE = re.compile(
    r"full gate precedes final implementation review|before final implementation review, run"
    r"|full gate (?:on|against) the final review (?:state|inputs)|full gate before re-review"
    r"|fresh full validation before re-review|review follows one fresh full gate"
    r"|missing full evidence requires a fresh run|on the final tree before re-dispatch"
    r"|verify the handoff's fresh full-gate state"
    r"|for final implementation review include fresh full evidence"
    r"|verify the full gate is fresh and matches current d6 inputs"
    r"|verify a fresh passing full gate against"
    r"|require a fresh full run; a targeted probe cannot repair"
    r"|rerun affected checks and full before approval|observed red/green/full results"
)
D6_SITE_RE = re.compile(r"after approval|inside the review rounds")
#: The core/AGENTS.md line changes only through its own diff, so the census skips it.
AGENTS_LINE_FILE = "AGENTS.md"
OLD_RULE_SITES = (
    ".agent/docs/commands.md",
    ".agent/docs/testing-strategy.md",
    ".agent/skills/cli-dispatch/SKILL.md",
    ".agent/skills/pre-handoff-review/SKILL.md",
    ".agent/skills/quality-gate/SKILL.md",
    ".agent/workflows/execution-critical-review.md",
    ".agent/workflows/execution-session.md",
    ".agent/workflows/tdd-implementation.md",
    "templates/HANDOFF-TEMPLATE.md",
    "templates/PLAN-TEMPLATE.md",
    "templates/REVIEW-TEMPLATE.md",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _fold(text: str) -> str:
    """``text`` with each whitespace run folded to one space."""
    return " ".join(text.split())


def _section(text: str, heading: str) -> str:
    """The lines from ``heading`` to the next heading of the same or a higher level."""
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == heading]
    if len(starts) != 1:
        return ""
    level = len(heading) - len(heading.lstrip("#"))
    end = next(
        (
            i
            for i in range(starts[0] + 1, len(lines))
            if lines[i].startswith("#")
            and len(lines[i]) - len(lines[i].lstrip("#")) <= level
        ),
        len(lines),
    )
    return "\n".join(lines[starts[0] : end])


_BLOCK_START = re.compile(r"^(?:[-*] |\d+\. |#|\||>|```)")


def _logical(text: str) -> list[str]:
    """The logical lines of ``text``: a hard-wrapped paragraph or list item joined to one
    line. A blank line, a heading, a table row, a quote, a fence or a new list item starts
    a new logical line; fenced lines stay as they are."""
    out: list[str] = []
    joinable = False
    fenced = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
            out.append(line)
            joinable = False
            continue
        if fenced or not line:
            if line:
                out.append(line)
            joinable = False
            continue
        if joinable and not _BLOCK_START.match(line):
            out[-1] = f"{out[-1]} {line}"
            continue
        out.append(line)
        joinable = not line.startswith(("#", "|", ">"))
    return out


def _row(text: str, row_id: str) -> str | None:
    """The one table row whose first cell is ``row_id``, or ``None``."""
    rows = [line for line in text.splitlines() if line.startswith(f"| {row_id} |")]
    return rows[0] if len(rows) == 1 else None


def _cells(row: str) -> list[str]:
    return CELL_SPLIT.split(row.strip().strip("|"))


def _depends(row: str) -> str:
    cells = _cells(row)
    return cells[DEPENDS_CELL].strip().strip("`") if len(cells) > DEPENDS_CELL else ""


def _edit_row(text: str, row_id: str, edit: Callable[[str], str]) -> str:
    """``text`` with the one ``row_id`` row passed through ``edit``."""
    row = _row(text, row_id)
    assert row is not None, f"no single {row_id} row to mutate"
    return text.replace(row, edit(row), 1)


def _set_depends(row: str, value: str) -> str:
    cells = _cells(row)
    cells[DEPENDS_CELL] = f" {value} "
    return "|" + "|".join(cells) + "|"


def _lines_with(text: str, needle: str) -> list[str]:
    return [line for line in _logical(text) if needle in line]


def _assert_checked(
    tmp_path: Path,
    check: Check,
    real: Docs,
    mutations: Callable[[], dict[str, Docs]],
    ac: str,
) -> None:
    """The real docs pass ``check``; each mutated copy, read back from disk, fails it.

    ``mutations`` runs only after the real docs pass, so a mutation never fails for
    a reason other than the check. Each mutation names only the docs it changes;
    the other docs come from ``real``.
    """
    problems = check(real)
    assert not problems, f"{ac}:\n" + "\n".join(problems)
    for name, delta in mutations().items():
        docs: Docs = {**real, **delta}
        assert docs != real, f"{ac}: the mutation {name!r} changed nothing"
        folder = tmp_path / re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")
        folder.mkdir()
        copies: Docs = {}
        for key, body in docs.items():
            path = folder / f"{re.sub(r'[^A-Za-z0-9.-]+', '_', key)}.md"
            path.write_text(body, encoding="utf-8")
            copies[key] = path.read_text(encoding="utf-8")
        assert check(copies), f"{ac}: the check accepted the copy {name!r}"


def _order_problems(docs: Docs) -> list[str]:
    """AC-984.1: H1 order, the Depends-on cells and the after-approval divider."""
    tt = docs["tt"]
    lines = tt.splitlines()
    found = [
        (i, m.group(1))
        for i, line in enumerate(lines)
        if (m := ROW_ID.match(line)) and m.group(1).startswith("H1-")
    ]
    ids = tuple(row_id for _, row_id in found)
    problems: list[str] = []
    if ids != H1_ORDER:
        problems.append(f"TASK-TEMPLATE H1 rows are {ids}, not {H1_ORDER}")
    for row_id, want in DEPENDS.items():
        row = _row(tt, row_id)
        got = None if row is None else _depends(row)
        if got != want:
            problems.append(f"TASK-TEMPLATE {row_id} depends on {got!r}, not {want!r}")
    at = {row_id: i for i, row_id in found}
    dividers = [
        i for i, line in enumerate(lines) if line.startswith("| |") and DIVIDER in line
    ]
    if len(dividers) != 1:
        problems.append(
            f"TASK-TEMPLATE has {len(dividers)} divider rows {DIVIDER!r}, not 1"
        )
    elif not (
        APPROVAL_ROW in at
        and "H1-2" in at
        and at[APPROVAL_ROW] < dividers[0] < at["H1-2"]
    ):
        problems.append(
            f"TASK-TEMPLATE divider does not sit between {APPROVAL_ROW} and H1-2"
        )
    return problems


def _old_order(tt: str) -> str:
    """The rows H1-2 and H1-2a back before the H1-7 row (the base order)."""
    lines = tt.splitlines(keepends=True)
    review = next(i for i, line in enumerate(lines) if line.startswith("| H1-7 |"))
    gate = [
        i for i, line in enumerate(lines) if line.startswith(("| H1-2 |", "| H1-2a |"))
    ]
    moved = [lines[i] for i in gate]
    kept = [line for i, line in enumerate(lines) if i not in gate]
    at = kept.index(lines[review])
    return "".join(kept[:at] + moved + kept[at:])


def test_f2p_984_1_h1_order_and_divider(tmp_path: Path) -> None:
    """AC-984.1: H1-7 before H1-2 and H1-2a, the Depends-on chain and the divider."""
    tt = _text(TT)
    _assert_checked(
        tmp_path,
        _order_problems,
        {"tt": tt},
        lambda: {
            "old order": {"tt": _old_order(tt)},
            "H2-1 depends on H1-7": {
                "tt": _edit_row(tt, "H2-1", lambda r: _set_depends(r, "H1-7"))
            },
            "no divider": {
                "tt": "".join(
                    line for line in tt.splitlines(keepends=True) if DIVIDER not in line
                )
            },
        },
        "AC-984.1",
    )


def _delta_problems(docs: Docs) -> list[str]:
    """AC-984.2: H1-2a names both routes, and no tree delta in the candidate."""
    row = _row(docs["tt"], "H1-2a")
    if row is None:
        return ["TASK-TEMPLATE has no single H1-2a row"]
    problems = [
        f"TASK-TEMPLATE H1-2a does not name {needle!r}"
        for needle in (
            MAIN_ROUTE,
            "--check-gated",
            "`gated_ok`",
            "immediately after H1-2",
        )
        if needle not in row
    ]
    if not NO_DELTA_IN_CANDIDATE.search(row):
        problems.append(
            "TASK-TEMPLATE H1-2a does not say no tree delta runs in the candidate"
        )
    return problems


def test_f2p_984_2_h1_2a_routes(tmp_path: Path) -> None:
    """AC-984.2: the D6 identity on the main tree, ``--check-gated`` on the candidate."""
    tt = _text(TT)
    _assert_checked(
        tmp_path,
        _delta_problems,
        {"tt": tt},
        lambda: {
            "no --check-gated": {
                "tt": _edit_row(
                    tt, "H1-2a", lambda r: r.replace("--check-gated", "--checked")
                )
            },
            "no gated_ok": {
                "tt": _edit_row(tt, "H1-2a", lambda r: r.replace("gated_ok", "ok"))
            },
        },
        "AC-984.2",
    )


def _ladder_problems(docs: Docs) -> list[str]:
    """AC-984.3: the D6 checks inside the rounds, one full gate after approval."""
    problems: list[str] = []
    review = _section(docs["es"], ES_REVIEW_HEADING)
    if not review:
        return [f"execution-session.md has no single {ES_REVIEW_HEADING!r}"]
    if "re-run quality gates" in review:
        problems.append("execution-session.md §4c still says 're-run quality gates'")
    changes = _lines_with(review, "- If `changes_required`")
    if len(changes) != 1 or ES_TARGETED not in changes[0]:
        problems.append(
            "execution-session.md §4c changes_required does not run the targeted checks"
        )
    tiers = _lines_with(review, "**Correction-round tiers:**")
    if len(tiers) != 1:
        problems.append("execution-session.md §4c has no single tiers line")
    else:
        line = tiers[0]
        if "before re-dispatch" in line:
            problems.append(
                "execution-session.md §4c tiers line keeps 'before re-dispatch'"
            )
        problems.extend(
            f"execution-session.md §4c tiers line does not name {needle!r}"
            for needle in (ROUNDS, ROUND_TIERS, AFTER_APPROVAL)
            if needle not in line
        )
    approved = _lines_with(review, "- If `approved`")
    if len(approved) != 1 or "H1-2 and H1-2a" not in approved[0]:
        problems.append(
            "execution-session.md §4c approved line does not run H1-2 and H1-2a"
        )
    reuse = [line for line in _logical(review) if REUSE_RE.search(line)]
    if not reuse or not all(re.search(r"\bnever\b", line) for line in reuse):
        problems.append("execution-session.md §4c reuse line lost 'never'")
    pipeline = _section(docs["ts"], TS_PIPELINE_HEADING)
    ladder = [line for line in _logical(pipeline) if line.startswith(TS_LADDER_LEAD)]
    if len(ladder) != 1:
        problems.append("testing-strategy.md has no single D6 checks paragraph")
    else:
        if "before re-dispatch" in ladder[0]:
            problems.append(
                "testing-strategy.md D6 checks paragraph keeps 'before re-dispatch'"
            )
        problems.extend(
            f"testing-strategy.md D6 checks paragraph does not name {needle!r}"
            for needle in (ROUNDS, ROUND_TIERS, AFTER_APPROVAL)
            if needle not in ladder[0]
        )
    if TS_REUSE not in _fold(pipeline):
        problems.append(
            "testing-strategy.md reuse line does not name the post-approval receipt"
        )
    return problems


def test_f2p_984_3_rounds_targeted_full_gate_after(tmp_path: Path) -> None:
    """AC-984.3: the es correction loop and the testing-strategy D6 checks."""
    real = {"es": _text(ES), "ts": _text(TS)}
    _assert_checked(
        tmp_path,
        _ladder_problems,
        real,
        lambda: {
            "es keeps re-run quality gates": {
                **real,
                "es": real["es"].replace(ES_TARGETED, "re-run quality gates"),
            },
            "es tiers keep before re-dispatch": {
                **real,
                "es": real["es"].replace(AFTER_APPROVAL, OLD_TIERS_TAIL),
            },
            "ts ladder keeps before re-dispatch": {
                **real,
                "ts": real["ts"].replace(AFTER_APPROVAL, OLD_TIERS_TAIL),
            },
        },
        "AC-984.3",
    )


def _review_input_problems(docs: Docs) -> list[str]:
    """AC-984.4: H1-1 runs the D6 checks, H1-2 the labelled full gate; DOC_HUNKS."""
    problems: list[str] = []
    first = _row(docs["tt"], "H1-1") or ""
    gate = _row(docs["tt"], "H1-2") or ""
    if not (PRE_GATE in first and PRE_LABEL in first):
        problems.append(
            "TASK-TEMPLATE H1-1 does not run the D6 checks with their label"
        )
    if POST_LABEL not in gate:
        problems.append(
            "TASK-TEMPLATE H1-2 does not paste under the post-approval label"
        )
    if ES_CLONE not in docs["es"]:
        problems.append(
            "execution-session.md §Scratch clone does not run H1-2 after approval"
        )
    if CD_TREE not in _fold(docs["cd"]):
        problems.append(
            "cli-dispatch SKILL.md does not say the H1-2 gate runs after approval"
        )
    if DR7 not in docs["ecr"].splitlines():
        problems.append(
            "execution-critical-review.md DR-7 does not name the targeted receipts"
        )
    results = _section(docs["ht"], HT_QGR_HEADING)
    fences = [line for line in results.splitlines() if line.startswith("```")]
    if not (PRE_LABEL in results and POST_LABEL in results and len(fences) >= 4):
        problems.append(
            "handoff TEMPLATE.md Quality Gate Results lacks the two labelled blocks"
        )
    if HT_RECHECK not in docs["ht"]:
        problems.append(
            "handoff TEMPLATE.md Recheck step 4 does not defer the full gate"
        )
    return problems


def test_f2p_984_4_review_input_labels(tmp_path: Path) -> None:
    """AC-984.4: ``REVIEW_INPUT`` and ``DOC_HUNKS`` (1), (3), (4) and (5)."""
    real = {
        "tt": _text(TT),
        "es": _text(ES),
        "cd": _text(CD),
        "ecr": _text(ECR),
        "ht": _text(HT),
    }
    _assert_checked(
        tmp_path,
        _review_input_problems,
        real,
        lambda: {
            "DR-7 old text": {**real, "ecr": real["ecr"].replace(DR7, DR7_OLD)},
            "one unlabelled block": {
                **real,
                "ht": real["ht"].replace(PRE_LABEL, "").replace(POST_LABEL, ""),
            },
        },
        "AC-984.4",
    )


def _identity_problems(docs: Docs) -> list[str]:
    """AC-984.5: H1-7 writes the identity file; H1-2 checks it before the candidate."""
    problems: list[str] = []
    review = _row(docs["tt"], "H1-7") or ""
    gate = _row(docs["tt"], "H1-2") or ""
    if IDENTITY_FILE not in review:
        problems.append("TASK-TEMPLATE H1-7 does not write the identity file")
    if IDENTITY_FOREIGN not in gate:
        problems.append("TASK-TEMPLATE H1-2 does not refuse identity_foreign:<path>")
    if "new review round" not in gate:
        problems.append(
            "TASK-TEMPLATE H1-2 does not send an own change to a new review round"
        )
    check_at = gate.find(IDENTITY_FILE)
    candidate_at = gate.find("gate-candidate")
    if check_at < 0 or candidate_at < 0 or check_at > candidate_at:
        problems.append(
            "TASK-TEMPLATE H1-2 does not check the identity before the candidate"
        )
    return problems


def _check_after_candidate(row: str) -> str:
    """H1-2 with its identity text moved to the end of the task cell."""
    cells = _cells(row)
    task = cells[1]
    start = task.find("First run the identity check")
    end = task.find("The blocking full gate", start)
    assert 0 <= start < end, "no identity text to move in H1-2"
    block = task[start:end]
    cells[1] = task[:start] + task[end:].rstrip() + " " + block.rstrip() + " "
    return "|" + "|".join(cells) + "|"


def test_f2p_984_5_identity_file_and_check(tmp_path: Path) -> None:
    """AC-984.5: ``IDENTITY_FILE`` in H1-7, ``IDENTITY_CHECK`` first in H1-2."""
    tt = _text(TT)
    _assert_checked(
        tmp_path,
        _identity_problems,
        {"tt": tt},
        lambda: {
            "no identity_foreign": {
                "tt": _edit_row(
                    tt, "H1-2", lambda r: r.replace(IDENTITY_FOREIGN, "a refusal")
                )
            },
            "check after the candidate": {
                "tt": _edit_row(tt, "H1-2", _check_after_candidate)
            },
        },
        "AC-984.5",
    )


def _red_problems(docs: Docs) -> list[str]:
    """AC-984.6: ``POST_APPROVAL_RED`` in H1-2 and ``PIN_REPIN`` in H1-7."""
    problems: list[str] = []
    gate = _row(docs["tt"], "H1-2") or ""
    review = _row(docs["tt"], "H1-7") or ""
    problems.extend(
        f"TASK-TEMPLATE H1-2 does not say {needle!r}"
        for needle in (
            "not a reviewer finding",
            "counts toward the round cap",
            "needs no round",
            NO_KI_WAIVER,
            "M-11",
        )
        if needle not in gate
    )
    problems.extend(
        f"TASK-TEMPLATE H1-7 does not say {needle!r}"
        for needle in (
            "run_parameters.py status --json",
            "`enabled: true`",
            "`component_drift`",
        )
        if needle not in review
    )
    return problems


def test_f2p_984_6_post_approval_red_and_repin(tmp_path: Path) -> None:
    """AC-984.6: a red after approval is no finding and no KI; H1-7 re-pins."""
    tt = _text(TT)
    _assert_checked(
        tmp_path,
        _red_problems,
        {"tt": tt},
        lambda: {
            "a KI may pass the red": {
                "tt": _edit_row(
                    tt,
                    "H1-2",
                    lambda r: r.replace(NO_KI_WAIVER, "File the red as a known issue"),
                )
            },
            "H1-7 without enabled": {
                "tt": _edit_row(
                    tt, "H1-7", lambda r: r.replace("`enabled: true`", "`ready`")
                )
            },
        },
        "AC-984.6",
    )


def _sequence_problems(docs: Docs) -> list[str]:
    """AC-984.7: the v2.1 blockquote and the bullet of the three sequences."""
    tt = docs["tt"]
    problems: list[str] = []
    if BLOCKQUOTE_ADD not in _fold(tt.replace("\n> ", "\n")):
        problems.append("TASK-TEMPLATE v2.1 blockquote does not name the one full gate")
    bullets = _lines_with(tt, BULLET_LEAD)
    if len(bullets) != 1:
        return [*problems, "TASK-TEMPLATE has no single review-barrier bullet"]
    bullet = bullets[0]
    if OLD_BULLET_TAIL in bullet:
        problems.append(
            "TASK-TEMPLATE review-barrier bullet keeps the old last sentence"
        )
    problems.extend(
        f"TASK-TEMPLATE review-barrier bullet does not name {needle!r}"
        for needle in (
            SEQUENCES_LEAD,
            MAIN_ROUTE,
            "--check-gated",
            "`gated_ok`",
            "the `c5` format",
            "C4",
        )
        if needle not in bullet
    )
    return problems


def test_f2p_984_7_three_sequences(tmp_path: Path) -> None:
    """AC-984.7: the v2.1 bullet names ``THREE_SEQUENCES``."""
    tt = _text(TT)

    def old_tail() -> str:
        line = next(
            raw for raw in tt.splitlines() if raw.startswith(BULLET_LEAD)
        )
        return tt.replace(line, line[: line.index(SEQUENCES_LEAD)] + OLD_BULLET_TAIL)

    _assert_checked(
        tmp_path,
        _sequence_problems,
        {"tt": tt},
        lambda: {"old last sentence": {"tt": old_tail()}},
        "AC-984.7",
    )


def _shipped_files() -> list[str]:
    """``GATE_CENSUS`` scope: each tracked file under ``ROOT`` with no ``tests`` part."""
    done = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return sorted(
        rel
        for rel in done.stdout.decode("utf-8").split("\0")
        if rel and "tests" not in rel.split("/")[:-1] and (ROOT / rel).is_file()
    )


def _census_docs() -> Docs:
    """The text of each ``GATE_CENSUS`` file outside ``AGENTS_LINE_FILE``."""
    docs: Docs = {}
    for rel in _shipped_files():
        if rel == AGENTS_LINE_FILE:
            continue
        try:
            docs[rel] = (ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return docs


def _census_problems(docs: Docs) -> list[str]:
    """``GATE_CENSUS`` outside the AGENTS line is 0; each site file has a D6 hit."""
    problems = [
        f"{rel} states the old rule: {match.group(0)!r}"
        for rel, body in docs.items()
        for match in OLD_RULE_RE.finditer(_fold(body).lower())
    ]
    for rel in OLD_RULE_SITES:
        if rel not in docs:
            problems.append(f"{rel} is not a shipped file")
        elif not D6_SITE_RE.search(_fold(docs[rel]).lower()):
            problems.append(f"{rel} does not state the D6 rule (after approval)")
    return problems


def test_f2p_fw_old_rule_census(tmp_path: Path) -> None:
    """``OLD_RULE_SITES``: no shipped file outside the AGENTS line states the old rule."""
    real = _census_docs()
    ts = OLD_RULE_SITES[1]
    review = OLD_RULE_SITES[-1]
    _assert_checked(
        tmp_path,
        _census_problems,
        real,
        lambda: {
            "old rule back": {
                ts: real[ts] + "\nBefore final implementation review, run one fresh full gate.\n"
            },
            "no D6 rule in a site": {
                review: D6_SITE_RE.sub("later", _fold(real[review]).lower())
            },
        },
        "OLD_RULE_SITES",
    )
