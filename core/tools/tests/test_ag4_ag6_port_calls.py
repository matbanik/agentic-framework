"""Call tests of the AG4 and AG6 port: the ported code runs, not only imports.

Each test calls a part of ``session_result``, ``result_snapshot``, ``orch``,
``lanes`` or ``lock_intents`` that the port adds. Before the port each test
fails for a missing module or a missing attribute; after the port each test
passes. Every repository is a scratch repository in ``tmp_path``. Names that
the framework sets at install time come from the module constants (for
example ``lanes.RESULT_LEDGER_FOLDER``), never from a literal text.
Do not skip, only, or early-return (G36).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import inspect
import json
import os
import re
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tools import lanes, orch, result_snapshot

PLAN = "2026-11-11-fixture-port-plan"
PLAN_DIR = f"docs/execution/plans/{PLAN}"
RECORD_REL = f"{PLAN_DIR}/session-result.json"
TASK_REL = f"{PLAN_DIR}/task.md"
GROUPING_REL = ".agent/context/grouping/2026-11-11-fixture-grouping.md"
RUN = "run-1000"
NEXT = "▶ NEXT"
SHA_RE = re.compile(r"[0-9a-f]{64}")
DATE_RE = re.compile(r"\d{4}-\d\d-\d\d")
DERIVED_KEYS = {
    "completion_date",
    "worker_rounds",
    "worker_verdict",
    "metrics_row",
    "hashes",
}
IDENTITY = {
    "GIT_AUTHOR_NAME": "fixture",
    "GIT_COMMITTER_NAME": "fixture",
    "GIT_AUTHOR_EMAIL": "fixture",
    "GIT_COMMITTER_EMAIL": "fixture",
}
GROUPING_TEXT = f"""# Fixture grouping

## Session Progress

Global cursor: **FX1** {NEXT}

| Session | Status | Plan folder | Completed | Notes |
|---|---|---|---|---|
| FX1 | {NEXT} | `{PLAN_DIR}/` | — | kept notes |
| FX2 | pending | `docs/execution/plans/2026-11-11-fixture-later/` | — | later |

### Session FX1 — fixture

Body of FX1.

### Session FX2 — fixture

Body of FX2.
"""
MEU_STATUS_TEXT = "meus:\n- row_key: MEU-1\n  status: pending\n"
KI_TEXT = "issues:\n- id: FIXTURE-OPEN-KI\n  status: open\n"
METRIC_CELLS = (
    "2026-11-30",
    "MEU-1",
    "12",
    "5",
    "3",
    "2",
    "8",
    "90",
    "40",
    "fixture notes",
)
SRC_PARAMS = ["source", "parent", "paths"]


# ---------------------------------------------------------------------------
# Helpers (none starts with the test prefix)
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    env = dict(os.environ)
    env.update(IDENTITY)
    done = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, (args, done.stdout, done.stderr)
    return done.stdout.strip()


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _repo(tmp_path: Path) -> Path:
    """A scratch repository with one commit."""
    repo = tmp_path / "scratch"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "core.autocrlf", "false")
    _write(repo, "README.md", "fixture\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "scratch seed")
    return repo


def _session_result() -> ModuleType:
    return importlib.import_module("tools.session_result")


def _ops(mark: str) -> list[dict[str, Any]]:
    return [
        {"id": "op-1", "kind": "meu-status", "meu": "MEU-1", "status": "approved"},
        {"id": "op-2", "kind": "build-plan-mark", "meu": "MEU-1", "mark": mark},
        {
            "id": "op-3",
            "kind": "tracker-row",
            "grouping": GROUPING_REL,
            "session": "FX1",
            "status": "done",
            "plan": PLAN,
        },
        {"id": "op-4", "kind": "next-marker", "grouping": GROUPING_REL, "session": "FX2"},
        {
            "id": "op-5",
            "kind": "grouping-cursor",
            "grouping": GROUPING_REL,
            "session": "FX2",
        },
        {
            "id": "op-6",
            "kind": "ki-add",
            "ki": "FIXTURE-NEW-KI",
            "title": "A fixture issue",
            "severity": "low",
            "component": "core",
        },
        {
            "id": "op-7",
            "kind": "ki-close",
            "ki": "FIXTURE-OPEN-KI",
            "text": "closed by the fixture",
            "proof": "README.md",
        },
    ]


def _record_repo(tmp_path: Path, mark: str) -> Path:
    """A scratch repository with the status files, a grouping file and a record."""
    repo = tmp_path / "scratch"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "core.autocrlf", "false")
    _write(repo, "README.md", "fixture\n")
    _write(repo, TASK_REL, "# Task\n")
    _write(repo, GROUPING_REL, GROUPING_TEXT)
    _write(repo, lanes.MEU_STATUS_FILE, MEU_STATUS_TEXT)
    _write(repo, lanes.KI_YAML_FILE, KI_TEXT)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "scratch seed")
    record = {
        "schema": "session-result/1",
        "session": "FX1",
        "plan": PLAN,
        "base": _git(repo, "rev-parse", "HEAD"),
        "operations": _ops(mark),
        "dependency_intents": [],
        "metrics": {},
        "derived": None,
    }
    _write(repo, RECORD_REL, json.dumps(record, indent=2) + "\n")
    return repo


def _store(repo: Path, digest: str) -> str:
    """A result ledger and one worker review event in the default store of ``repo``.

    Returns the sha256 of the verdict file that the event names.
    """
    common = repo / ".git" / lanes.RESULT_LEDGER_FOLDER
    (common / RUN).mkdir(parents=True)
    head = _git(repo, "rev-parse", "HEAD")
    ledger = {
        "schema": "result-ledger/1",
        "run": RUN,
        "clone": repo.as_posix(),
        "base": head,
        "commit": head,
        "tree": _git(repo, "rev-parse", "HEAD^{tree}"),
        "session": "FX1",
        "author_vendor": "anthropic",
    }
    (common / f"{RUN}.json").write_bytes((json.dumps(ledger) + "\n").encode("utf-8"))
    record = json.loads((repo / RECORD_REL).read_text(encoding="utf-8"))
    verdict = {
        "schema_version": "1.0",
        "date": "2026-11-30",
        "review_mode": "handoff",
        "target_plan": PLAN,
        "agent": "fixture-reviewer",
        "verdict": "approved",
        "summary": "fixture",
        "findings": [],
        "checklist_results": [],
        "operations_read": [op["id"] for op in record["operations"]],
    }
    final = repo.parent / "dispatch" / f"{RUN}-worker" / "final.json"
    final.parent.mkdir(parents=True)
    final.write_bytes((json.dumps(verdict, indent=2) + "\n").encode("utf-8"))
    sha = hashlib.sha256(final.read_bytes()).hexdigest()
    stamp = "2026-11-30T10:00:00Z"
    event = {
        "event": "review",
        "kind": "worker",
        "run": RUN,
        "session": "FX1",
        "key": {"record": digest},
        "author_vendor": "anthropic",
        "seen": None,
        "reviewed_at": stamp,
        "verdict": {
            "path": final.as_posix(),
            "sha256": sha,
            "verdict": "approved",
            "agent": "fixture-reviewer",
            "target_plan": PLAN,
        },
        "recorded": stamp,
    }
    line = json.dumps(event, sort_keys=True, separators=(",", ":"))
    (common / RUN / "events.jsonl").write_bytes((line + "\n").encode("utf-8"))
    return sha


def _call(
    module: ModuleType, capsys: pytest.CaptureFixture[str], *argv: str
) -> tuple[int, str]:
    code = module.main(list(argv))
    out = capsys.readouterr()
    return int(code), out.out + out.err


def _metric_row(cells: tuple[str, ...]) -> str:
    return result_snapshot.METRICS_ROW_PREFIX + "| " + " | ".join(cells) + " |"


def _changed(index: int) -> tuple[str, ...]:
    cells = list(METRIC_CELLS)
    cells[index] = cells[index] + "9"
    return tuple(cells)


def _derived_cases() -> tuple[bool, bool]:
    """``_derived_metrics`` on a change of one derived cell and of one other cell."""
    headers = list(lanes.METRICS_HEADERS)
    assert len(headers) == len(METRIC_CELLS), headers
    old = _metric_row(METRIC_CELLS)
    derived = headers.index(result_snapshot.DERIVED_METRICS_HEADERS[0])
    other = headers.index("Notes")
    return (
        result_snapshot._derived_metrics(old, _metric_row(_changed(derived))),
        result_snapshot._derived_metrics(old, _metric_row(_changed(other))),
    )


def _abandon_args(run: str | None, reason: str | None) -> argparse.Namespace:
    return argparse.Namespace(run=run, reason=reason, session=None, key=None, rev=None)


# ---------------------------------------------------------------------------
# T1: session_result digest, fill and check
# ---------------------------------------------------------------------------


def test_t1_session_result_digest_fill_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session_result = _session_result()
    from tools.meu_status.model import STATUS_ICONS

    repo = _record_repo(tmp_path, STATUS_ICONS["approved"])
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(repo)
    code, text = _call(session_result, capsys, "digest", "--record", RECORD_REL)
    assert code == 0, text
    found = SHA_RE.search(text)
    assert found is not None, text
    before = found.group(0)
    sha = _store(repo, before)
    code, text = _call(session_result, capsys, "fill", "--record", RECORD_REL, "--run", RUN)
    assert code == 0, text
    assert f"record_filled {before}" in text, text
    derived = json.loads((repo / RECORD_REL).read_text(encoding="utf-8"))["derived"]
    assert isinstance(derived, dict), derived
    assert set(derived) == DERIVED_KEYS, sorted(derived)
    assert DATE_RE.fullmatch(str(derived["completion_date"])), derived
    assert derived["worker_rounds"] == 1, derived
    assert sha in json.dumps(derived["worker_verdict"]), derived
    code, text = _call(session_result, capsys, "digest", "--record", RECORD_REL)
    assert code == 0 and before in text, "fill changes only the derived part"
    code, text = _call(
        session_result, capsys, "check", "--record", RECORD_REL, "--task", TASK_REL
    )
    assert code == 0, text
    assert f"record_ok {before}" in text, text


# ---------------------------------------------------------------------------
# T2: result_snapshot derived metrics cells and a usage refusal
# ---------------------------------------------------------------------------


def test_t2_result_snapshot_derived_metrics_and_usage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    only_derived, other_cell = _derived_cases()
    assert only_derived is True
    assert other_cell is False
    with pytest.raises(SystemExit) as stop:
        result_snapshot.main(["coverage"])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "--run" in err, err
    assert "invalid choice" not in err, err


# ---------------------------------------------------------------------------
# T3: orch land abandon refusals and stage
# ---------------------------------------------------------------------------


def test_t3_orch_land_abandon_refusals(tmp_path: Path) -> None:
    with pytest.raises(orch.lanes.Refusal) as no_run:
        orch._land_abandon(_abandon_args(None, None), tmp_path)
    assert no_run.value.reason == "abandon:run"
    with pytest.raises(orch.lanes.Refusal) as long_reason:
        orch._land_abandon(_abandon_args(RUN, "x" * 201), tmp_path)
    assert long_reason.value.reason == "abandon:reason"
    assert "abandon" in orch.STAGES


# ---------------------------------------------------------------------------
# T4: lanes cells, ancestry and the reconcile signatures
# ---------------------------------------------------------------------------


def test_t4_lanes_cells_ancestry_signatures(tmp_path: Path) -> None:
    assert lanes._cells("| a | b  |  c |") == ("a", "b", "c")
    repo = _repo(tmp_path)
    older = _git(repo, "rev-parse", "HEAD")
    _write(repo, "second.txt", "second\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "second")
    newer = _git(repo, "rev-parse", "HEAD")
    assert lanes._is_ancestor(repo, older, newer) is True
    assert lanes._is_ancestor(repo, newer, older) is False
    for func in (lanes._landed_side, lanes._reconcile_request):
        assert list(inspect.signature(func).parameters) == SRC_PARAMS, func


# ---------------------------------------------------------------------------
# T5: negative control of T2
# ---------------------------------------------------------------------------


def test_t5_derived_metrics_needs_lanes_cells(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(lanes, "_cells")
    with pytest.raises(AttributeError):
        _derived_cases()


# ---------------------------------------------------------------------------
# T6: lock_intents usage refusal
# ---------------------------------------------------------------------------


def test_t6_lock_intents_usage_refusal(capsys: pytest.CaptureFixture[str]) -> None:
    lock_intents = importlib.import_module("tools.lock_intents")
    with pytest.raises(SystemExit) as stop:
        lock_intents.main(["changes"])
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "--candidate" in err, err
