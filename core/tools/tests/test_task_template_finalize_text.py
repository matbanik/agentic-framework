"""MEU-869 (PE2): the task template states the H2-6 order, the manual branch and the pair.

* AC-4: the H2-6 row gives the order (`verify` and `reserve` the `finalize` grant, then
  the marks, then the packet), the refusal token `packet_before_reserve`, and the recovery
  as a human ruling (KI FINALIZE-RESERVE-AFTER-PACKET-STORE-SEQ).
* AC-5: the Terminal steps paragraph gives the manual-plan branch: `final --produce`
  refuses such a plan as `legacy`, and `status --json --plan` reports `"done": true`
  (KI TASK-TEMPLATE-FINAL-PRODUCE-MANUAL; multi-agent-lanes D-P15).
* AC-7: the H2-4 row, which runs the closeout checks with `--issue`, states that a
  decision is the pair of its ID and its stage
  (KI CLOSEOUT-DECISION-ID-NAMESPACE-COLLISION; PE2-D15 A, EA-6).

The framework template is ``core/templates/TASK-TEMPLATE.md``. Do not skip, only, or
early-return (G36).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "TASK-TEMPLATE.md"
TERMINAL = "**Terminal steps (not rows).**"


def _text() -> str:
    return TEMPLATE.read_text(encoding="utf-8")


def _row(name: str) -> str:
    rows = [line for line in _text().splitlines() if line.startswith(f"| {name} |")]
    assert len(rows) == 1, (name, len(rows))
    return rows[0]


def _terminal() -> str:
    """The Terminal steps paragraph, with its line breaks folded to single spaces."""
    text = _text()
    start = text.index(TERMINAL)
    end = text.find("\n\n", start)
    return " ".join(text[start : end if end >= 0 else len(text)].split())


# -- AC-4: H2-6 ---------------------------------------------------------------------------


def test_f2p_ac4_h2_6_orders_reserve_then_marks_then_packet() -> None:
    row = _row("H2-6")
    assert re.search(r"`verify`.*`reserve`.*`finalize`.*marks.*packet", row), row


def test_f2p_ac4_h2_6_names_the_refusal_token() -> None:
    assert "packet_before_reserve" in _row("H2-6")


def test_f2p_ac4_h2_6_recovery_is_a_human_ruling() -> None:
    row = _row("H2-6")
    assert "human ruling" in row, row
    assert "D-1 A" in row, row


def test_p2p_ac4_h2_6_keeps_the_finalize_marks_and_grant() -> None:
    row = _row("H2-6")
    for token in (
        'status: "complete"',
        'stop_gate: "released:done"',
        "`finalize` grant",
    ):
        assert token in row, token


# -- AC-5: Terminal steps -------------------------------------------------------------------


def test_f2p_ac5_terminal_steps_give_the_manual_branch() -> None:
    para = _terminal()
    for token in (
        "authorization: {schema: manual}",
        "legacy",
        "status --json --plan",
        '"kind": "legacy"',
        '"done": true',
        "D-P15",
    ):
        assert token in para, (token, para)


def test_p2p_ac5_terminal_steps_keep_the_audit_and_the_version() -> None:
    para = _terminal()
    assert para.startswith(TERMINAL), para
    assert "final --produce" in para, para
    assert re.search(r'^template_version: "2\.7"$', _text(), re.MULTILINE)


# -- AC-7: H2-4 -----------------------------------------------------------------------------


def test_f2p_ac7_h2_4_states_a_decision_is_its_id_and_stage() -> None:
    assert "pair of its ID and its stage" in _row("H2-4")


def test_p2p_ac7_h2_4_still_names_the_grouping_rows() -> None:
    row = _row("H2-4")
    assert "structural stage" in row, row
    assert "`--issue`" in row, row
