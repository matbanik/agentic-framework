"""MEU-1041 (port of AC-960.4b): the worker end, ``stop_gate: "released:worker-end"``.

Source: the project ``tests/tooling/test_small_session_branch.py`` tests of AC-960.4b
(lines 976 to 1014 at 1f6a08985), with their fixture helpers (``SLUG``, ``C5_IDS``, the
review texts, ``gate``, ``worker_end_plan`` and ``assert_worker_end_refused``). The plan
fixture is the framework ``test_dual_row_format.make_plan``.

``worker-end`` is the stop of a worker that hands a ``c5`` plan back to the orchestrator.
The gate accepts it only for a task in the ``c5`` format whose rows ``C1`` to ``C3`` are
``[x]`` and whose ``<plan>-implementation-critical-review.md`` passes the preflight's
``check_review``. A legacy task, an open ``C3``, no review file and a review whose last
verdict is not ``approved`` are refused.

Each store is a new tree under ``tmp_path``; no test reads the real plans folder.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Sequence
from pathlib import Path

from tools.tests.test_dual_row_format import LEGACY_IDS, make_plan, write

STOP_GATE_MOD = "tools.stop_gate"

SLUG = "2026-12-02-small-fixture"
C5_IDS = ("PC", "1", "C1", "C2", "C3", "C4", "C5")
HANDOFFS = Path(".agent") / "context" / "handoffs"
APPROVED_REVIEW = (
    "# Implementation critical review\n\n"
    "verdict: approved\n"
    "findings_count: 0\n\n"
    "| Finding | Severity |\n|---|---|\n"
)
CHANGES_REVIEW = APPROVED_REVIEW.replace(
    "verdict: approved", "verdict: changes_required"
)


def gate(tree: Path) -> tuple[bool, str, str, int, str | None]:
    """Return ``stop_gate.evaluate_detail`` for ``tree``."""
    module = importlib.import_module(STOP_GATE_MOD)
    verdict: tuple[bool, str, str, int, str | None] = module.evaluate_detail(tree)
    return verdict


def worker_end_plan(
    tree: Path,
    ids: Sequence[str] = C5_IDS,
    *,
    open_ids: Iterable[str] = ("C4", "C5"),
    review: str | None = APPROVED_REVIEW,
) -> Path:
    """A plan released with ``worker-end``, with or without a review file; its task."""
    plan_dir = make_plan(
        tree, ids, open_ids=open_ids, gate="released:worker-end", slug=SLUG
    )
    if review is not None:
        write(tree / HANDOFFS / f"{SLUG}-implementation-critical-review.md", review)
    return plan_dir / "task.md"


def assert_worker_end_refused(tree: Path) -> None:
    """Assert that the gate selects the ``worker-end`` plan and refuses the stop."""
    done, reason, kind, _, task_file = gate(tree)
    assert task_file is not None and SLUG in task_file, (
        f"the worker-end plan is not armed (worker-end is not a release): {kind} {reason}"
    )
    assert done is False, f"worker-end accepted: {kind} {reason}"


# --------------------------------------------------------------- AC-960.4b worker end


def test_f2p_962_ac960_4b_worker_end_is_a_release_reason() -> None:
    """AC-960.4b: ``worker-end`` is a sanctioned release reason (D-2 A)."""
    reasons = importlib.import_module(STOP_GATE_MOD).RELEASE_REASONS
    assert "worker-end" in reasons, sorted(reasons)


def test_f2p_962_ac960_4b_worker_end_accepted(tmp_path: Path) -> None:
    """AC-960.4b: a ``c5`` plan with C1 to C3 done and an approved review may stop."""
    tree = tmp_path / "tree"
    worker_end_plan(tree)
    done, reason, kind, _, task_file = gate(tree)
    assert kind == "released", f"worker-end is not a release: {kind} {reason}"
    assert done is True and "worker-end" in reason, reason
    assert task_file is not None and SLUG in task_file


def test_f2p_962_ac960_4b_worker_end_refused_for_legacy(tmp_path: Path) -> None:
    """AC-960.4b: ``worker-end`` on a legacy plan is refused."""
    tree = tmp_path / "tree"
    legacy = ("PC", "1", *LEGACY_IDS)
    worker_end_plan(tree, legacy, open_ids=("H2-5", "COMMIT", "H2-6"))
    assert_worker_end_refused(tree)


def test_f2p_962_ac960_4b_worker_end_refused_c3_open(tmp_path: Path) -> None:
    """AC-960.4b: ``worker-end`` with C3 open is refused."""
    tree = tmp_path / "tree"
    worker_end_plan(tree, open_ids=("C3", "C4", "C5"))
    assert_worker_end_refused(tree)


def test_f2p_962_ac960_4b_worker_end_refused_without_review(tmp_path: Path) -> None:
    """AC-960.4b: ``worker-end`` with no review file is refused."""
    tree = tmp_path / "tree"
    worker_end_plan(tree, review=None)
    assert_worker_end_refused(tree)


def test_f2p_962_ac960_4b_worker_end_refused_unapproved_review(tmp_path: Path) -> None:
    """AC-960.4b: ``worker-end`` with a review whose last verdict is not approved is refused."""
    tree = tmp_path / "tree"
    worker_end_plan(tree, review=CHANGES_REVIEW)
    assert_worker_end_refused(tree)
