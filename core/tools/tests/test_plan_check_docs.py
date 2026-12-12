"""MEU-1071: the plan check and the packet rehearsal in the planning docs (AC-1071.8).

Plan ``2026-12-08-a10-plan-precheck``, ``DOC_HUNKS`` and ``CMD_BLOCK``. ``create-plan.md``
holds the three added texts of Step 4 (H1), the Step 5b re-dispatch line (H2) and the Step 5d
rehearsal line (H3), each next to its unchanged anchor lines; ``commands.md`` holds the receipt
block of the three tools directly before ``## Skills``, and a check (D-14) parses each form
of the block and of the added texts clean with the tool's own parser. That the
hunks remove no line of ``create-plan.md`` is the ``own_hunks`` check of the ``1071-G`` row (a
test that diffs the file against the plan's base would fail each later plan that edits it).
"""

from __future__ import annotations

import contextlib
import importlib
import io
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CREATE_PLAN = ROOT / ".agent" / "workflows" / "create-plan.md"
COMMANDS = ROOT / ".agent" / "docs" / "commands.md"

H1_A = (
    "- Run the plan check: `tools/plan_precheck.py check --plan docs/execution/plans/<slug> "
    "--base HEAD --repo .` (the receipt form is in `.agent/docs/commands.md` §Plan check and "
    "delivery rehearsal). It is advisory: fix each finding or state in the plan why it stays, "
    "before the review dispatch."
)
H1_B = (
    "- Rehearse the plan packet before the review snapshot: build it with "
    "`tools/plan_packet.py pc --clone <clone> --plan <slug> --receipts <dir> --message-file "
    "<file> --draft` and run `tools/delivery_rehearsal.py run --receipts <dir>/rehearsal "
    "--phase plan <dir>/pc-packet-single.json` on it; fix each hook, formatter, model-slug or "
    "secret failure before the dispatch."
)
H1_C = (
    "- The plan's `C1` row builds the draft exec batch with `tools/plan_packet.py` and "
    "rehearses it with `tools/delivery_rehearsal.py run --receipts <dir>/rehearsal --phase "
    "exec <batch>` before the `C2` dispatch."
)
H1_NEXT = "- A **Handoff Set** that names one canonical path per product MEU:"
H2_PREV = "4. Re-dispatch with corrections summary in the prompt"
H2 = (
    "   Before the re-dispatch, run the plan check and the packet rehearsal of Step 4 again on "
    "the corrected files."
)
H2_NEXT = "5. Continue loop"
H3_PREV = (
    "   `PC` `[x]` when its op is `reconciled`. A failed `PC` blocks the first "
    "implementation row."
)
H3 = (
    "   Run `tools/delivery_rehearsal.py run --receipts <dir>/rehearsal --phase plan "
    "<dir>/pc-packet-single.json` on the exact `PC` packet bytes before the commit."
)
H3_NEXT = "2. **`commit_plan: false`:** mark `PC` `[x] n/a`."
BLOCK_HEAD = "### Plan check and delivery rehearsal (exact evidence)"
BLOCK_NEXT = "## Skills"
BLOCK_FORMS = {
    ("plan_precheck.py", "check"),
    ("delivery_rehearsal.py", "run"),
    ("plan_packet.py", "pc"),
    ("plan_packet.py", "one"),
    ("plan_packet.py", "wrap"),
}
RUNS = (
    [H1_A, H1_B, H1_C, H1_NEXT],
    [H2_PREV, H2, H2_NEXT],
    [H3_PREV, H3, H3_NEXT],
)


FORM_RE = re.compile(r"tools/(?P<tool>[a-z_]+\.py)(?P<args>[^`\n*]*)")
RECEIPT_RE = re.compile(
    r" \*> \{\{RECEIPTS_DIR\}\}/<plan>/(?P<name>[^ ;]+)\.txt; \$code=\$LASTEXITCODE; "
    r"Get-Content \{\{RECEIPTS_DIR\}\}/<plan>/(?P=name)\.txt; exit \$code$"
)


@dataclass(frozen=True)
class Form:
    """One tool form of a text: the tool file, its arguments, the source file and line."""

    tool: str
    argv: tuple[str, ...]
    source: str
    line: str


@dataclass(frozen=True)
class Failure:
    """One form that does not parse clean: the form, the failure class and the detail."""

    form: Form
    cls: str
    detail: str


def _parse_failure(tool: str, argv: tuple[str, ...]) -> str | None:
    """The error of ``argv`` under the tool's own ``argparse`` parser, or None when it
    parses (the check of A7's ``check_command_forms.py``, R1-F1)."""
    module = importlib.import_module(f"tools.{tool.removesuffix('.py')}")
    build = getattr(module, "_build_parser", None)
    if build is None:
        return "no _build_parser"
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            build().parse_args(list(argv))
    except SystemExit as exc:
        lines = err.getvalue().strip().splitlines()
        return f"exit {exc.code}: {lines[-1] if lines else ''}"
    return None


def _extract_forms(text: str, source: str) -> list[Form]:
    """Each ``tools/<tool>.py <args>`` form of ``text`` (D-14: the check of A7's
    ``check_command_forms.py``, which the framework does not ship)."""
    forms: list[Form] = []
    for line in text.split("\n"):
        for match in FORM_RE.finditer(line):
            forms.append(
                Form(match["tool"], tuple(match["args"].split()), source, line.strip())
            )
    return forms


def _check_forms(forms: list[Form]) -> tuple[list[Failure], bool]:
    """The forms whose tool, verb or flag the tool does not define, the forms with
    arguments that the tool's own parser rejects, and each form of ``commands.md`` that is
    not in the receipt pattern; the second value is always False."""
    failures: list[Failure] = []
    for form in forms:
        path = ROOT / "tools" / form.tool
        if not path.is_file():
            failures.append(Failure(form, "tool", form.tool))
            continue
        code = path.read_text(encoding="utf-8")
        verb = form.argv[0] if form.argv and not form.argv[0].startswith("-") else None
        if verb is not None and not re.search(
            rf'add_parser\(\s*"{re.escape(verb)}"', code
        ):
            failures.append(Failure(form, "verb", verb))
        for arg in form.argv:
            if arg.startswith("--") and f'"{arg}"' not in code:
                failures.append(Failure(form, "flag", arg))
        if form.argv:
            detail = _parse_failure(form.tool, form.argv)
            if detail is not None:
                failures.append(Failure(form, "parse", detail))
        if form.source.endswith("commands.md") and (
            not form.line.startswith("uv run python tools/")
            or not RECEIPT_RE.search(form.line)
        ):
            failures.append(Failure(form, "receipt", form.line[:60]))
    return failures, False


def test_f2p_1187_6_check_fails_forms_the_parsers_reject() -> None:
    """A form that names a defined verb and defined flags but that its tool's own parser
    rejects fails the check: a value outside the choices, a missing required option and an
    option of another verb (R1-F1); the same form with valid arguments passes."""
    bad = {
        "choice": "tools/delivery_rehearsal.py run --receipts <dir>/rehearsal --phase "
        "banana <dir>/packet.json",
        "required": "tools/delivery_rehearsal.py run --receipts <dir>/rehearsal "
        "<dir>/packet.json",
        "other_verb": "tools/plan_packet.py one --clone <clone> --plan <plan> --receipts "
        "<dir> --paths-from <file> --message-file <file> --out <name> --draft",
    }
    for name, text in bad.items():
        forms = _extract_forms(text, ".agent/workflows/create-plan.md")
        assert len(forms) == 1, f"{name}: forms {len(forms)}"
        failures, budget_hit = _check_forms(forms)
        assert not budget_hit
        assert [failure.cls for failure in failures] == ["parse"], (
            name,
            [(f.cls, f.detail) for f in failures],
        )
    good = _extract_forms(
        "tools/delivery_rehearsal.py run --receipts <dir>/rehearsal --phase plan "
        "<dir>/packet.json",
        ".agent/workflows/create-plan.md",
    )
    assert len(good) == 1
    assert _check_forms(good) == ([], False)


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")


def _runs_missing(lines: list[str]) -> list[str]:
    """The first line of each ``RUNS`` run that ``lines`` does not hold in order."""
    missing: list[str] = []
    for run in RUNS:
        found = any(
            lines[start : start + len(run)] == run
            for start in range(len(lines) - len(run) + 1)
        )
        if not found:
            missing.append(run[0] if run[0] not in (H2_PREV, H3_PREV) else run[1])
    return missing


def _block(lines: list[str]) -> list[str]:
    """The ``CMD_BLOCK`` lines, from its heading to the line before ``BLOCK_NEXT``."""
    if BLOCK_HEAD not in lines:
        return []
    start = lines.index(BLOCK_HEAD)
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if lines[index].startswith(("## ", "### "))
        ),
        len(lines),
    )
    return lines[start:end]


def test_f2p_1071_8_create_plan_holds_the_three_hunks() -> None:
    missing = _runs_missing(_lines(CREATE_PLAN))
    assert not missing, f"create-plan.md: texts missing at their anchors: {missing}"


def test_f2p_1071_8_commands_block_before_dependency_maintenance() -> None:
    lines = _lines(COMMANDS)
    block = _block(lines)
    assert block, f"commands.md: block missing: {BLOCK_HEAD}"
    after = lines.index(BLOCK_HEAD) + len(block)
    assert after < len(lines) and lines[after] == BLOCK_NEXT, (
        f"commands.md: block missing directly before {BLOCK_NEXT}"
    )
    forms = _extract_forms("\n".join(block), ".agent/docs/commands.md")
    found = {(form.tool, form.argv[0]) for form in forms if form.argv}
    assert found == BLOCK_FORMS, (
        f"commands.md: forms missing from the block: {BLOCK_FORMS - found}"
    )


def test_f2p_1071_8_forms_scan_clean() -> None:
    block = _block(_lines(COMMANDS))
    assert block, f"commands.md: block missing: {BLOCK_HEAD}"
    missing = _runs_missing(_lines(CREATE_PLAN))
    assert not missing, f"create-plan.md: texts missing at their anchors: {missing}"
    forms = _extract_forms("\n".join(block), ".agent/docs/commands.md")
    forms += _extract_forms(
        "\n".join([H1_A, H1_B, H1_C, H2, H3]), ".agent/workflows/create-plan.md"
    )
    assert len(forms) >= 9, f"forms missing from the texts: {len(forms)}"
    failures, budget_hit = _check_forms(forms)
    assert not budget_hit
    assert not failures, [(f.form.tool, f.form.argv, f.cls, f.detail) for f in failures]


def test_p2p_1071_8_check_fails_a_doc_without_the_h1_a_text() -> None:
    complete = [line for run in RUNS for line in run]
    assert _runs_missing(complete) == []
    assert _runs_missing([line for line in complete if line != H1_A]) == [H1_A]
