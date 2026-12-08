"""MEU-869 (PE2) AC-6: a decision is the pair of its ID and its stage.

KI CLOSEOUT-DECISION-ID-NAMESPACE-COLLISION (the SR2 case): a grouping §8 row `D-5`
(stage `grouping`) and an issue triage `D-5` (stage `triage`) are two decisions in two
namespaces. Before this change the stage-log check keyed decisions by ID alone, so it
refused the pair as two stages of one decision. Inside one namespace (the plan and the
handoffs) a stage conflict is still refused.

PE2-D15 A (EA-6): since HD1 D-3 B the reflection's Decisions Log is not compared with the
stage logs, so AC-6 tests the stage-log check only. The check maps each ID to the sorted
list of its stages.

The framework reads the stage logs through ``decision_sources`` (the
``--decision-source`` and ``--decision-issue`` options). Do not skip, only, or
early-return (G36).
"""

from __future__ import annotations

from argparse import Namespace
from collections.abc import Mapping
from pathlib import Path

import pytest

from tools.tests.run_parameters_fixtures.closeout_cases import _full_closeout_args
from tools.validate_closeout_artifacts import Refuse, decision_sources

_GROUPING_HEADER = (
    "| ID | Question | Resolution | Chosen | Source tag "
    "| Reasoning (why this; why the alternatives lost) | Human ref |\n"
    "|----|----------|------------|--------|------------"
    "|--------------------------------------------------|-----------|\n"
)
_HANDOFF_NONE = "## Decision Log\n\nNone.\n"


def _decision_yaml(decision_id: str, stage: str) -> str:
    return (
        "```yaml\n"
        "decision_log:\n"
        f"  - id: {decision_id}\n"
        f"    stage: {stage}\n"
        '    question: "Which store?"\n'
        "    resolution: autonomous\n"
        "    class: two-way\n"
        '    chosen: "SQLite"\n'
        "    source_tag: Local Canon\n"
        '    precedents: ["docs/adr/001.md:10 — SQLite is the local store"]\n'
        "    research: { engine: none, sources: [] }\n"
        '    reasoning: "precedent converges; two-way door"\n'
        "```\n"
    )


def _record_plan_decision(args: Namespace, decision_id: str, stage: str) -> None:
    args.plan.write_text(
        args.plan.read_text(encoding="utf-8")
        + "\n## Decision Log\n\n"
        + _decision_yaml(decision_id, stage),
        encoding="utf-8",
    )


def _record_handoff_decision(args: Namespace, decision_id: str, stage: str) -> None:
    text = args.handoff.read_text(encoding="utf-8")
    assert _HANDOFF_NONE in text
    args.handoff.write_text(
        text.replace(
            _HANDOFF_NONE,
            "## Decision Log\n\n" + _decision_yaml(decision_id, stage),
        ),
        encoding="utf-8",
    )


def _record_issue_decision(args: Namespace, decision_id: str) -> None:
    args.known_issues_yaml.write_text(
        args.known_issues_yaml.read_text(encoding="utf-8") + "  enrichment:\n"
        '    decided_by: "agent"\n'
        "    decision_log:\n"
        f"    - id: {decision_id}\n"
        "      stage: triage\n"
        '      question: "Which store?"\n'
        "      resolution: autonomous\n"
        '      chosen: "SQLite"\n'
        "      source_tag: Local Canon\n"
        '      reasoning: "precedent converges"\n',
        encoding="utf-8",
    )


def _grouping_row(decision_id: str, resolution: str = "autonomous") -> str:
    return (
        f"| {decision_id} | Split the session? | {resolution} | Keep one session "
        "| Local Canon | precedent p15; two-way door | — |\n"
    )


def _write_grouping(tmp_path: Path, section_body: str) -> Path:
    grouping = tmp_path / "demo-session-grouping.md"
    grouping.write_text(
        "# Session grouping\n\n## 1. MEU summary\n\n| MEU | slug |\n|---|---|\n"
        "| MEU-1 | demo |\n\n## 8. Open Decisions\n\n"
        + section_body
        + "\n## 9. Notes\n",
        encoding="utf-8",
    )
    return grouping


def _check(args: Namespace, grouping: Path | None = None) -> Mapping[str, object]:
    paths = [str(args.plan), str(args.handoff), str(args.known_issues_yaml)]
    if grouping is not None:
        paths.append(str(grouping))
    return decision_sources(paths, args.issue)


def _edit_plan(args: Namespace, old: str, new: str) -> None:
    text = args.plan.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    args.plan.write_text(text.replace(old, new), encoding="utf-8")


def test_f2p_ac6_grouping_and_issue_share_an_id_with_two_stages(
    tmp_path: Path,
) -> None:
    """The SR2 case: grouping §8 `D-5` (grouping) and issue triage `D-5` (triage)."""
    args = _full_closeout_args(tmp_path)
    grouping = _write_grouping(tmp_path, _GROUPING_HEADER + _grouping_row("D-5"))
    _record_issue_decision(args, "D-5")
    assert _check(args, grouping) == {"D-5": ["grouping", "triage"]}


def test_f2p_ac6_handoff_and_issue_share_an_id_with_two_stages(
    tmp_path: Path,
) -> None:
    """The handoffs (`run`) and the issue (`issue`) are two namespaces."""
    args = _full_closeout_args(tmp_path)
    _record_handoff_decision(args, "D-2", "execution")
    _record_issue_decision(args, "D-2")
    assert _check(args) == {"D-2": ["execution", "triage"]}


def test_f2p_ac6_shared_id_with_one_stage_is_one_decision(tmp_path: Path) -> None:
    """The plan (`run`) and the issue (`issue`) both record `D-9` as `triage`."""
    args = _full_closeout_args(tmp_path)
    _record_plan_decision(args, "D-9", "triage")
    _record_issue_decision(args, "D-9")
    assert _check(args) == {"D-9": ["triage"]}


def test_p2p_ac6_one_namespace_still_refuses_a_stage_conflict(tmp_path: Path) -> None:
    """The plan and the handoffs are one namespace (`run`): `D-1` cannot have two stages."""
    args = _full_closeout_args(tmp_path)
    _record_plan_decision(args, "D-1", "planning")
    _record_handoff_decision(args, "D-1", "execution")
    with pytest.raises(Refuse, match=r"decision D-1 is recorded as 'execution'"):
        _check(args)


def test_p2p_ac6_shared_id_with_one_stage_still_passes(tmp_path: Path) -> None:
    args = _full_closeout_args(tmp_path)
    _record_plan_decision(args, "D-9", "triage")
    _record_issue_decision(args, "D-9")
    assert "D-9" in _check(args)


def test_p2p_ac6_blank_reasoning_still_refused(tmp_path: Path) -> None:
    args = _full_closeout_args(tmp_path)
    _record_plan_decision(args, "D-1", "planning")
    _edit_plan(args, 'reasoning: "precedent converges; two-way door"', 'reasoning: ""')
    with pytest.raises(Refuse, match=r"D-1 has a blank or non-text reasoning"):
        _check(args)


def test_p2p_ac6_pending_choice_still_refused(tmp_path: Path) -> None:
    args = _full_closeout_args(tmp_path)
    _record_plan_decision(args, "D-1", "planning")
    _edit_plan(args, 'chosen: "SQLite"', 'chosen: "pending the ruling"')
    with pytest.raises(Refuse, match=r"D-1 is still pending"):
        _check(args)
