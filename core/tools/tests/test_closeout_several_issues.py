"""MEU-1149 and MEU-1148: a closeout with several issues and a focus file with several plans.

``--issue`` repeats. With two or more issues each one links one of the ``--meu`` values, and
the Decision Log of each one is read. A ``## Status`` section may hold one block for each of
several plans, and only the block of the plan that closes may prove its state. The
review-state receipt is written with LF line ends.

Every module is imported inside a test body, so a missing name fails the test rather than the
collection.
"""

from __future__ import annotations

import importlib
import itertools
import json
from argparse import Namespace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tools.tests.run_parameters_fixtures.closeout_cases import _full_closeout_args

DATE = "2026-11-03"
MEU = "MEU-901"
OTHER_MEU = "MEU-902"
SLUG = "2026-11-03-demo-plan"
PEER = "2026-11-03-other-plan"
KNOWN = "## Active Issues\nNone.\n## Mitigated / Workaround\nNone.\n"

NO_OUTCOME = "current_focus missing affirmative approved Outcome field"
NO_MEU = "current_focus missing exact MEU field"
NO_ISSUE = "current_focus missing exact Resolved Issue field"
NOT_NAMED = f"current_focus Status has Plan lines and none names {SLUG}"
NOT_CLEAR = f"current_focus Status does not show which block is of {SLUG}"

TWO_ISSUES = "## Status\n**Outcome:** approved\n**MEU:** MEU-901, MEU-902\n"


def _vca() -> ModuleType:
    return importlib.import_module("tools.validate_closeout_artifacts")


def _entry(issue: str, meu: str) -> str:
    return (
        f"- id: {issue}\n"
        "  status: resolved\n"
        f"  resolved: '{DATE}'\n"
        "  resolution: Fixed and tested.\n"
        f"  meu_links: [{meu}]\n"
    )


def _run(
    tmp_path: Path,
    focus: str,
    *,
    meu: Any = MEU,
    issue: Any = None,
    links: dict[str, str] | None = None,
    plan_slug: str | None = None,
    plan: Path | None = None,
) -> Any:
    """A final-stage ``_StageRun`` with one metrics row for each MEU of the run.

    ``links`` maps each issue of the known-issues file to the MEU that it links.
    """
    vca = _vca()
    meus = [meu] if isinstance(meu, str) else list(meu)
    headers = vca.METRICS_HEADERS
    metrics = tmp_path / "metrics.md"
    metrics.write_text(
        "\n".join(
            [
                "| " + " | ".join(headers) + " |",
                "|" + "---|" * len(headers),
                *(
                    f"| {DATE} | {item} | 20 | 5 min | 10 | none | 7/7 | 100% | 60 | Complete |"
                    for item in meus
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    known = tmp_path / "known-issues.md"
    known.write_text(KNOWN, encoding="utf-8")
    ssot = tmp_path / "known-issues.yaml"
    entries = [_entry(key, value) for key, value in (links or {}).items()]
    ssot.write_text(
        "issues:\n" + "".join(entries) if entries else "issues: []\n", encoding="utf-8"
    )
    current = tmp_path / "current-focus.md"
    current.write_text(focus, encoding="utf-8")
    args = Namespace(
        metrics=metrics,
        date=DATE,
        meu=meu,
        issue=issue,
        known_issues=known,
        known_issues_yaml=ssot,
        current_focus=current,
        plan_slug=plan_slug,
        plan=plan,
    )
    return vca._StageRun(
        args=args,
        stage="final",
        for_produce=False,
        handoffs=[],
        legacy=True,
        commit_exec=False,
    )


def _passes(run: Any) -> None:
    assert _vca()._stage_metrics_context(run) is None


def _refusal(run: Any) -> str:
    vca = _vca()
    with pytest.raises(vca.Refuse) as caught:
        vca._stage_metrics_context(run)
    return str(caught.value)


def _two(tmp_path: Path, focus: str, **changes: Any) -> Any:
    """A run with two issues. Each issue links only one of the two MEUs."""
    values: dict[str, Any] = {
        "meu": [MEU, OTHER_MEU],
        "issue": ["KI-A", "KI-B"],
        "links": {"KI-A": MEU, "KI-B": OTHER_MEU},
    }
    values.update(changes)
    return _run(tmp_path, focus, **values)


# --- several issues ----------------------------------------------------------------


@pytest.mark.parametrize(
    "lines",
    [
        "**Resolved Issues:** `KI-A`, KI-B\n",
        "**Resolved Issue:** KI-A\n**Resolved Issue:** `KI-B`\n",
    ],
    ids=["comma-list", "one-line-each"],
)
def test_two_issues_with_their_own_meu_links_pass(tmp_path: Path, lines: str) -> None:
    """Each issue links one of the MEUs, and the focus file names both issues."""
    _passes(_two(tmp_path, TWO_ISSUES + lines))


def test_issue_that_links_no_meu_of_the_run_is_refused(tmp_path: Path) -> None:
    """The second issue links an MEU that the run does not name."""
    run = _two(
        tmp_path,
        TWO_ISSUES + "**Resolved Issues:** KI-A, KI-B\n",
        links={"KI-A": MEU, "KI-B": "MEU-999"},
    )
    assert _refusal(run) == "issue_no_meu:KI-B"


def test_second_issue_missing_from_the_focus_file_is_refused(tmp_path: Path) -> None:
    run = _two(tmp_path, TWO_ISSUES + "**Resolved Issues:** KI-A\n")
    assert _refusal(run) == NO_ISSUE


def test_second_issue_missing_from_the_known_issues_is_refused(tmp_path: Path) -> None:
    run = _two(
        tmp_path, TWO_ISSUES + "**Resolved Issues:** KI-A, KI-B\n", links={"KI-A": MEU}
    )
    assert _refusal(run) == "issue KI-B missing from known-issues.yaml"


def test_each_meu_is_still_checked_with_two_issues(tmp_path: Path) -> None:
    focus = f"## Status\n**Outcome:** approved\n**MEU:** {MEU}\n**Resolved Issues:** KI-A, KI-B\n"
    assert _refusal(_two(tmp_path, focus)) == NO_MEU


@pytest.mark.parametrize("issue", [None, []], ids=["none", "empty-list"])
def test_no_issue_checks_outcome_and_meu_only(tmp_path: Path, issue: Any) -> None:
    _passes(_run(tmp_path, TWO_ISSUES, issue=issue))


@pytest.mark.parametrize("issue", ["KI-A", ["KI-A"]], ids=["str", "list"])
def test_one_issue_passes(tmp_path: Path, issue: Any) -> None:
    focus = TWO_ISSUES + "**Resolved Issue:** KI-A\n"
    _passes(_run(tmp_path, focus, issue=issue, links={"KI-A": MEU}))


@pytest.mark.parametrize("issue", ["KI-A", ["KI-A"]], ids=["str", "list"])
def test_one_issue_still_links_each_meu(tmp_path: Path, issue: Any) -> None:
    """With one issue the rule does not change: its ``meu_links`` name each MEU."""
    focus = TWO_ISSUES + "**Resolved Issue:** KI-A\n"
    run = _run(tmp_path, focus, meu=OTHER_MEU, issue=issue, links={"KI-A": MEU})
    assert (
        _refusal(run)
        == f"MEU {OTHER_MEU} not in meu_links for issue KI-A in known-issues.yaml"
    )


def test_cli_issue_repeats(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The parser collects every ``--issue``."""
    vca = _vca()
    seen: list[Any] = []

    def capture(args: Any, stage: str, *, for_produce: bool) -> dict[str, Any]:
        seen.append(args.issue)
        return {"status": "PASS"}

    monkeypatch.setattr(vca, "validate_stage", capture)
    code = vca.main(["--stage", "structural", "--issue", "KI-A", "--issue", "KI-B"])
    capsys.readouterr()
    assert code == 0
    assert seen == [["KI-A", "KI-B"]]


# --- the Decision Log of each issue ------------------------------------------------


def _decision(chosen: str, *extra: str) -> str:
    lines = [
        "    - id: D-7",
        "      stage: triage",
        '      question: "Which store?"',
        "      resolution: autonomous",
        f'      chosen: "{chosen}"',
        "      source_tag: Local Canon",
        '      reasoning: "precedent converges"',
        *extra,
    ]
    return "".join(line + "\n" for line in lines)


def _reflection_run(tmp_path: Path, decision: str) -> Any:
    """The full closeout fixture with a second issue that records ``decision``."""
    args = _full_closeout_args(tmp_path)
    args.known_issues_yaml.write_text(
        args.known_issues_yaml.read_text(encoding="utf-8") + "- id: KI-SECOND\n"
        "  status: resolved\n"
        "  resolved: '2026-07-14'\n"
        "  resolution: Fixed and tested.\n"
        "  meu_links: [MEU-303-FU]\n"
        "  enrichment:\n"
        '    decided_by: "agent"\n'
        "    decision_log:\n" + decision,
        encoding="utf-8",
    )
    args.issue = [args.issue, "KI-SECOND"]
    return _vca()._StageRun(
        args=args,
        stage="structural",
        for_produce=False,
        handoffs=[args.handoff],
        legacy=True,
        commit_exec=False,
    )


def test_two_issues_with_complete_decisions_pass(tmp_path: Path) -> None:
    run = _reflection_run(tmp_path, _decision("SQLite"))
    assert _vca()._stage_reflection_decisions(run) is None


def test_second_issue_decision_must_be_stated_in_full(tmp_path: Path) -> None:
    vca = _vca()
    run = _reflection_run(tmp_path, _decision("pending the ruling"))
    with pytest.raises(vca.Refuse, match="D-7 is still pending"):
        vca._stage_reflection_decisions(run)


def test_second_issue_linked_decision_needs_the_ledger(tmp_path: Path) -> None:
    vca = _vca()
    run = _reflection_run(tmp_path, _decision("SQLite", "      ledger_id: L-1"))
    with pytest.raises(vca.Refuse, match="ledger_db_missing"):
        vca._stage_reflection_decisions(run)


# --- the Status block of the plan --------------------------------------------------


def _block(outcome: str, plan: str = SLUG, meu: str = MEU, issue: str = "") -> str:
    """One Status block in the documented order: the Plan line is below the Outcome line."""
    lines = [
        f"**Outcome:** {outcome}",
        f"**Plan:** docs/execution/plans/{plan}",
        f"**MEU:** {meu}",
        *([f"**Resolved Issue:** {issue}"] if issue else []),
    ]
    return "".join(line + "\n" for line in lines)


def _plan_first(outcome: str, plan: str = SLUG, meu: str = MEU) -> str:
    return f"**Plan:** {plan}\n**Outcome:** {outcome}\n**MEU:** {meu}\n"


def _status(*blocks: str) -> str:
    return "## Status\n" + "".join(blocks)


@pytest.mark.parametrize("peer", [PEER, f"{SLUG}-two"], ids=["peer", "longer-slug"])
def test_peer_approval_does_not_serve_the_plan(tmp_path: Path, peer: str) -> None:
    for blocks in (
        (_block("approved", peer), _block("changes_required")),
        (_block("changes_required"), _block("approved", peer)),
    ):
        assert _refusal(_run(tmp_path, _status(*blocks), plan_slug=SLUG)) == NO_OUTCOME


@pytest.mark.parametrize("own_first", [True, False], ids=["own-first", "peer-first"])
def test_peer_refusal_does_not_block_the_plan(tmp_path: Path, own_first: bool) -> None:
    blocks = [_block("approved"), _block("changes_required", PEER)]
    if not own_first:
        blocks.reverse()
    _passes(_run(tmp_path, _status(*blocks), plan_slug=SLUG))


def test_peer_meu_does_not_serve_the_plan(tmp_path: Path) -> None:
    focus = _status(_block("approved", PEER, meu=OTHER_MEU), _block("approved"))
    run = _run(tmp_path, focus, meu=OTHER_MEU, plan_slug=SLUG)
    assert _refusal(run) == NO_MEU


def test_peer_resolved_issue_does_not_serve_the_plan(tmp_path: Path) -> None:
    focus = _status(_block("approved", PEER, issue="KI-A"), _block("approved"))
    run = _run(tmp_path, focus, issue=["KI-A"], links={"KI-A": MEU}, plan_slug=SLUG)
    assert _refusal(run) == NO_ISSUE


def test_block_with_no_plan_line_does_not_serve_the_plan(tmp_path: Path) -> None:
    unkeyed = f"**Outcome:** approved\n**MEU:** {MEU}\n"
    focus = _status(unkeyed, _block("changes_required"))
    assert _refusal(_run(tmp_path, focus, plan_slug=SLUG)) == NO_OUTCOME


def test_plan_file_path_selects_the_block(tmp_path: Path) -> None:
    """With no ``--plan-slug`` the folder of the ``--plan`` file is the plan."""
    focus = _status(_block("approved", PEER), _block("changes_required"))
    plan = Path("docs/execution/plans") / SLUG / "implementation-plan.md"
    assert _refusal(_run(tmp_path, focus, plan=plan)) == NO_OUTCOME


def test_section_with_no_plan_line_is_read_whole(tmp_path: Path) -> None:
    focus = _status(
        f"**Outcome:** changes_required\n**MEU:** {OTHER_MEU}\n",
        f"**Outcome:** approved\n**MEU:** {MEU}\n",
    )
    _passes(_run(tmp_path, focus, plan_slug=SLUG))


def test_run_with_no_plan_reads_the_section_whole(tmp_path: Path) -> None:
    focus = _status(_block("approved", PEER), _block("changes_required"))
    _passes(_run(tmp_path, focus))


@pytest.mark.parametrize(
    "block",
    [
        _block("approved"),
        _plan_first("approved"),
        _plan_first("approved", f"`docs/execution/plans/{SLUG}/`"),
    ],
    ids=["plan-below-outcome", "plan-above-outcome", "quoted-path"],
)
def test_single_block_of_the_plan_passes(tmp_path: Path, block: str) -> None:
    _passes(_run(tmp_path, _status(block), plan_slug=SLUG))


@pytest.mark.parametrize(
    "block",
    [
        _block("approved", PEER),
        _block("approved", f"{SLUG}-two"),
        _block("approved", f"{SLUG}_v2"),
        _plan_first("approved", "none"),
    ],
    ids=["peer", "longer-slug", "underscore-slug", "no-slug"],
)
def test_status_that_names_only_other_plans_is_refused(
    tmp_path: Path, block: str
) -> None:
    assert _refusal(_run(tmp_path, _status(block), plan_slug=SLUG)) == NOT_NAMED


UNKEYED = f"**Outcome:** approved\n**MEU:** {MEU}\n"


@pytest.mark.parametrize(
    "blocks",
    [
        (_plan_first("changes_required"), _plan_first("approved", PEER)),
        (_plan_first("changes_required", PEER), _plan_first("approved")),
        (_plan_first("changes_required"), UNKEYED),
        (UNKEYED, _plan_first("changes_required")),
        (UNKEYED, _plan_first("changes_required"), _plan_first("approved", PEER)),
        (_block("changes_required"), UNKEYED),
        (_block("approved") + f"**Plan:** {PEER}\n", _block("approved", PEER)),
    ],
    ids=[
        "plan-above-outcome-own-first",
        "plan-above-outcome-peer-first",
        "plan-above-outcome-unkeyed-second",
        "plan-above-outcome-unkeyed-first",
        "plan-above-outcome-unkeyed-first-two-plans",
        "last-block-has-no-plan-line",
        "block-with-two-plans",
    ],
)
def test_blocks_that_cannot_be_told_apart_are_refused(
    tmp_path: Path, blocks: tuple[str, ...]
) -> None:
    message = _refusal(_run(tmp_path, _status(*blocks), plan_slug=SLUG))
    assert message.startswith(NOT_CLEAR), message


def _mixed(headed: bool, prior: str, own: str) -> str:
    """A block with no Plan line, then this plan's block with its Plan line above its
    Outcome line, then another plan's block in the documented order."""
    blocks = [prior, own, _block("approved", PEER)]
    if headed:
        blocks = [
            f"### Plan {number}\n{block}\n" for number, block in enumerate(blocks)
        ]
    return _status(*blocks)


HEADED = pytest.mark.parametrize("headed", [False, True], ids=["tight", "headed"])


@HEADED
def test_mixed_order_does_not_lend_the_outcome(tmp_path: Path, headed: bool) -> None:
    focus = _mixed(headed, UNKEYED, _plan_first("changes_required"))
    message = _refusal(_run(tmp_path, focus, plan_slug=SLUG))
    assert message.startswith(NOT_CLEAR), message


@HEADED
def test_mixed_order_does_not_lend_the_meu(tmp_path: Path, headed: bool) -> None:
    focus = _mixed(headed, UNKEYED, _plan_first("approved", meu=OTHER_MEU))
    message = _refusal(_run(tmp_path, focus, plan_slug=SLUG))
    assert message.startswith(NOT_CLEAR), message


@HEADED
def test_mixed_order_does_not_lend_the_resolved_issue(
    tmp_path: Path, headed: bool
) -> None:
    prior = UNKEYED + "**Resolved Issue:** KI-A\n"
    focus = _mixed(headed, prior, _plan_first("approved"))
    run = _run(tmp_path, focus, issue=["KI-A"], links={"KI-A": MEU}, plan_slug=SLUG)
    message = _refusal(run)
    assert message.startswith(NOT_CLEAR), message


@pytest.mark.parametrize("end", ["\n", "### Earlier work\n"], ids=["blank", "heading"])
def test_field_line_after_the_end_of_a_block_is_refused(
    tmp_path: Path, end: str
) -> None:
    """A blank line or a heading line ends a block, so this MEU line has no owner."""
    stray = f"**MEU:** {OTHER_MEU}\n"
    focus = _status(_block("approved"), end, stray, _block("approved", PEER))
    message = _refusal(_run(tmp_path, focus, meu=OTHER_MEU, plan_slug=SLUG))
    assert message.startswith(NOT_CLEAR), message


def test_outcome_line_in_any_case_starts_a_block(tmp_path: Path) -> None:
    """The approval check reads any case, so the block split does too."""
    focus = _status(_block("changes_required"), "**outcome:** approved\n")
    message = _refusal(_run(tmp_path, focus, plan_slug=SLUG))
    assert message.startswith(NOT_CLEAR), message


def test_blocks_with_headings_and_blank_lines_pass(tmp_path: Path) -> None:
    focus = _status(
        "### This plan\n",
        _block("approved"),
        "\n### Another plan\n",
        _block("changes_required", PEER),
    )
    _passes(_run(tmp_path, focus, plan_slug=SLUG))


def test_old_block_with_no_plan_line_above_does_not_block_the_plan(
    tmp_path: Path,
) -> None:
    old = f"**Outcome:** changes_required\n**MEU:** {OTHER_MEU}\n\n"
    _passes(_run(tmp_path, _status(old, _block("approved")), plan_slug=SLUG))


def _layout_block(kind: str, number: int) -> str:
    """Block ``number`` of a layout. U has no Plan line, P has its Plan line above its
    Outcome line and O below it. The second letter is o (this plan) or p (another)."""
    outcome = f"**Outcome:** block-{number}\n"
    fields = f"**MEU:** MEU-{number}\n**Resolved Issue:** KI-{number}\n"
    if kind == "U":
        return outcome + fields
    plan = f"**Plan:** {SLUG if kind[1] == 'o' else PEER} (block {number})\n"
    return plan + outcome + fields if kind[0] == "P" else outcome + plan + fields


def test_no_layout_serves_a_line_of_another_block() -> None:
    """Every order of 2 to 4 blocks, with and without a blank line between two blocks.

    The test writes the blocks, so it knows the owner of each line: the text that is read
    for the plan holds lines of the plan's own blocks only. A section with each block in
    the documented order is read, not refused. A section with no Plan line is read whole,
    as before, so it is not a part of this check.
    """
    vca = _vca()
    for size in (2, 3, 4):
        for kinds in itertools.product(["U", "Po", "Pp", "Oo", "Op"], repeat=size):
            if set(kinds) == {"U"}:
                continue
            blocks = [_layout_block(kind, number) for number, kind in enumerate(kinds)]
            own = {
                line
                for kind, block in zip(kinds, blocks)
                if kind.endswith("o")
                for line in block.splitlines()
            }
            documented = set(kinds) <= {"Oo", "Op"} and "Oo" in kinds
            for gaps in itertools.product(["", "\n"], repeat=size - 1):
                section = blocks[0] + "".join(map(str.__add__, gaps, blocks[1:]))
                try:
                    read = vca._own_status(section, SLUG)
                except vca.Refuse:
                    assert not documented, section
                    continue
                lines = {line for line in read.splitlines() if line}
                assert lines <= own, section
                assert not documented or lines == own, section


# --- the review-state receipt ------------------------------------------------------


def test_review_state_receipt_has_lf_line_ends(tmp_path: Path) -> None:
    """Before the change the receipt had CRLF line ends on Windows."""
    vca = _vca()
    receipt = tmp_path / "state.json"
    vca.write_state(str(receipt), {key: "x" for key in vca.STATE_KEYS})
    data = receipt.read_bytes()
    assert b"\n" in data
    assert b"\r" not in data


def test_receipt_with_crlf_line_ends_is_still_read(tmp_path: Path) -> None:
    vca = _vca()
    state = {key: "x" for key in vca.STATE_KEYS}
    state["schema_version"] = vca.SCHEMA_VERSION
    receipt = tmp_path / "state.json"
    receipt.write_bytes(
        (json.dumps(state, indent=2) + "\n").replace("\n", "\r\n").encode("utf-8")
    )
    assert vca.read_state(str(receipt)) == state
