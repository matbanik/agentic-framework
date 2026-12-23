"""Tests for the ``freeze`` and ``note`` verbs of ``tools/issue_triage.py``.

A ``freeze`` entry (``date``, ``reason``, ``thaw``) parks an open issue as a
``candidate`` record that triage, bucket and the default render leave out, until
``promote``, ``dismiss`` or ``resolve`` takes the entry away.
``note`` appends a dated note to a record that is not resolved or dismissed;
the filing text of the ladder uses it for a repeat sighting.

Every store lives under pytest's tmp_path; no test reads the real repository
tree.
"""

from __future__ import annotations

import difflib
import importlib.util
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools.issue_triage.bucket import bucket_issues
from tools.issue_triage.model import IssueTriageError, load, save
from tools.issue_triage.render import render_markdown
from tools.issue_triage.triage import generate_triage_output
from tools.issue_triage.verify import verify_issues

CLI_PATH = Path(__file__).resolve().parents[1] / "issue_triage.py"


def _cli() -> Any:
    spec = importlib.util.spec_from_file_location("issue_triage_cli_freeze", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _issue(**overrides: Any) -> dict[str, Any]:
    issue: dict[str, Any] = {
        "id": "OPEN-ONE",
        "title": "An issue",
        "severity": "medium",
        "component": "core",
        "status": "open",
        "discovered": "2026-06-01",
        "root_cause": "",
        "blast_radius": "",
    }
    issue.update(overrides)
    return issue


def _entry(
    reason: str = "not-seen", thaw: str = "second sighting", day: Any = "2026-12-01"
) -> dict[str, Any]:
    return {"date": day, "reason": reason, "thaw": thaw}


def _store(tmp_path: Path, *issues: dict[str, Any]) -> Path:
    path = tmp_path / "known-issues.yaml"
    save({"version": 1, "issues": list(issues)}, path)
    return path


def _run(
    capsys: pytest.CaptureFixture[str], path: Path, *args: str
) -> tuple[Any, str, str]:
    argv = ["--yaml", str(path), "--md", str(path.with_suffix(".md")), *args]
    try:
        code: Any = _cli().main(argv)
    except SystemExit as stop:  # argparse refuses an argument list this way
        code = stop.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_freeze_writes_the_entry_and_changes_nothing_else(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(tmp_path, _issue(), _issue(id="OTHER", title="Second"))
    before = path.read_text(encoding="utf-8")
    first_day = date.today().isoformat()
    code, out, err = _run(
        capsys,
        path,
        "freeze",
        "OPEN-ONE",
        "--reason",
        "not-seen",
        "--thaw",
        "second sighting",
    )
    last_day = date.today().isoformat()
    assert code == 0, err
    assert "OK: Froze 'OPEN-ONE' (reason not-seen, thaw second sighting)" in out

    frozen = load(path)["issues"][0]
    assert frozen["status"] == "candidate"
    assert list(frozen["freeze"]) == ["date", "reason", "thaw"]
    day = frozen["freeze"]["date"]
    assert day in (first_day, last_day)

    after = path.read_text(encoding="utf-8")
    delta = list(
        difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
    )[2:]
    assert [line[1:] for line in delta if line.startswith("-")] == ["  status: open"]
    assert [line[1:] for line in delta if line.startswith("+")] == [
        "  status: candidate",
        "  freeze:",
        f"    date: '{day}'",
        "    reason: not-seen",
        "    thaw: second sighting",
    ]

    code, _, err = _run(
        capsys,
        path,
        "freeze",
        "OPEN-ONE",
        "--reason",
        "later",
        "--thaw",
        "the next release",
    )
    assert code == 0, err
    again = load(path)["issues"][0]
    assert again["freeze"]["reason"] == "later"
    assert again["freeze"]["thaw"] == "the next release"
    assert path.read_text(encoding="utf-8").count("freeze:") == 1


@pytest.mark.parametrize(
    "status", ["resolved", "dismissed", "mitigated", "workaround", "in_progress"]
)
def test_freeze_refuses_another_status(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], status: str
) -> None:
    path = _store(tmp_path, _issue(status=status))
    before = path.read_bytes()
    code, _, err = _run(
        capsys, path, "freeze", "OPEN-ONE", "--reason", "later", "--thaw", "x"
    )
    assert code == 1
    assert f"ERROR: freeze_refused:status:{status}" in err
    assert path.read_bytes() == before


def test_freeze_refuses_a_missing_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(tmp_path, _issue())
    before = path.read_bytes()
    code, _, err = _run(
        capsys, path, "freeze", "NOT-THERE", "--reason", "later", "--thaw", "x"
    )
    assert code == 1
    assert "ERROR: Issue 'NOT-THERE' not found" in err
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("args", "expected_code", "needle"),
    [
        (("--thaw", "x"), 2, "--reason"),
        (("--reason", "later"), 2, "--thaw"),
        (("--reason", "bogus", "--thaw", "x"), 2, "invalid choice: 'bogus'"),
        (("--reason", "later", "--thaw", ""), 1, "ERROR: freeze_refused:thaw"),
        (("--reason", "later", "--thaw", "   "), 1, "ERROR: freeze_refused:thaw"),
        (("--reason", "later", "--thaw", "one\ntwo"), 1, "ERROR: freeze_refused:thaw"),
    ],
    ids=[
        "no-reason",
        "no-thaw",
        "unknown-reason",
        "empty-thaw",
        "blank-thaw",
        "two-line-thaw",
    ],
)
def test_freeze_refuses_bad_arguments(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    args: tuple[str, ...],
    expected_code: int,
    needle: str,
) -> None:
    path = _store(tmp_path, _issue())
    before = path.read_bytes()
    code, _, err = _run(capsys, path, "freeze", "OPEN-ONE", *args)
    assert code == expected_code
    assert needle in err
    assert path.read_bytes() == before


BAD_ENTRIES: dict[str, tuple[Any, str]] = {
    "missing-key": ({"date": "2026-12-01", "reason": "later"}, "candidate"),
    "extra-key": ({**_entry(), "by": "me"}, "candidate"),
    "bad-date": (_entry(day="12/01/2026"), "candidate"),
    "date-not-text": (_entry(day=date(2026, 12, 1)), "candidate"),
    "unknown-reason": (_entry(reason="someday"), "candidate"),
    "empty-thaw": (_entry(thaw=""), "candidate"),
    "not-a-mapping": ("later", "candidate"),
    "open-record": (_entry(), "open"),
}


@pytest.mark.parametrize("name", sorted(BAD_ENTRIES))
def test_load_and_save_refuse_a_bad_entry(tmp_path: Path, name: str) -> None:
    entry, status = BAD_ENTRIES[name]
    data = {
        "version": 1,
        "issues": [_issue(id="BAD-ONE", status=status, freeze=entry)],
    }
    path = tmp_path / "known-issues.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    with pytest.raises(IssueTriageError, match="BAD-ONE"):
        load(path)
    target = tmp_path / "saved.yaml"
    with pytest.raises(IssueTriageError, match="BAD-ONE"):
        save(data, target)
    assert not target.exists()


def test_freeze_then_promote_gives_the_original_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(tmp_path, _issue(), _issue(id="OTHER"))
    original = path.read_bytes()
    code, _, err = _run(
        capsys, path, "freeze", "OPEN-ONE", "--reason", "part-idle", "--thaw", "x"
    )
    assert code == 0, err
    assert path.read_bytes() != original
    code, _, err = _run(capsys, path, "promote", "OPEN-ONE")
    assert code == 0, err
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    ("verb", "extra", "status"),
    [
        ("resolve", ("--resolution", "done"), "resolved"),
        ("dismiss", (), "dismissed"),
    ],
)
def test_resolve_and_dismiss_take_the_entry_away(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    verb: str,
    extra: tuple[str, ...],
    status: str,
) -> None:
    path = _store(tmp_path, _issue(status="candidate", freeze=_entry()))
    code, _, err = _run(capsys, path, verb, "OPEN-ONE", *extra)
    assert code == 0, err
    record = load(path)["issues"][0]
    assert record["status"] == status
    assert "freeze" not in record


def test_verify_reports_a_completed_meu_of_a_frozen_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "tools.issue_triage.verify._check_meu_completion", lambda links: list(links)
    )
    data = {
        "version": 1,
        "issues": [
            _issue(
                id="FROZEN", status="candidate", freeze=_entry(), meu_links=["MEU-1"]
            ),
            _issue(id="FROZEN-BARE", status="candidate", freeze=_entry()),
            _issue(id="PLAIN", status="candidate", meu_links=["MEU-1"]),
        ],
    }
    findings = verify_issues(data)
    assert [(f["issue_id"], f["type"]) for f in findings] == [
        ("FROZEN", "meu_completed")
    ]


def test_bucket_and_triage_leave_out_candidates_and_dismissed(tmp_path: Path) -> None:
    data = {
        "version": 1,
        "issues": [
            _issue(id="OPEN-NEW", category="MEU-NEW"),
            _issue(
                id="FROZEN-NEW",
                category="MEU-NEW",
                status="candidate",
                freeze=_entry(),
            ),
            _issue(id="PLAIN-NEW", category="MEU-NEW", status="candidate"),
            _issue(id="GONE-NEW", category="MEU-NEW", status="dismissed"),
            _issue(id="PLAIN-DEFER", category="DEFER", status="candidate"),
            _issue(id="OPEN-DEFER", category="DEFER"),
            _issue(id="DONE-NEW", category="MEU-NEW", status="resolved"),
        ],
    }
    batched = [i for batch in bucket_issues(data) for i in batch["issues"]]
    assert batched == ["OPEN-NEW"]
    output = tmp_path / "triage.yaml"
    generate_triage_output(data, output)
    result = yaml.safe_load(output.read_text(encoding="utf-8"))
    assert [e["id"] for e in result["actionable"]] == ["OPEN-NEW"]
    assert [e["id"] for e in result["deferred"]] == ["OPEN-DEFER"]
    assert [e["id"] for e in result["archived"]] == ["DONE-NEW"]
    assert [i for b in result["proposed_batches"] for i in b["issues"]] == ["OPEN-NEW"]


def test_list_marks_a_frozen_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path,
        _issue(id="FROZEN", status="candidate", freeze=_entry(reason="low-value")),
        _issue(id="PLAIN", status="candidate"),
    )
    code, out, err = _run(capsys, path, "list", "--status", "candidate")
    assert code == 0, err
    lines = out.splitlines()
    frozen_line = next(line for line in lines if "FROZEN" in line)
    plain_line = next(line for line in lines if "PLAIN" in line)
    assert frozen_line.endswith("An issue [freeze: low-value]")
    assert plain_line.endswith("An issue")
    code, out, err = _run(capsys, path, "list", "--status", "candidate", "--json")
    assert code == 0, err
    records = json.loads(out)
    assert records[0]["freeze"] == _entry(reason="low-value")
    assert "freeze" not in records[1]


def test_render_lists_only_candidates_with_no_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path,
        _issue(),
        _issue(id="PLAIN", status="candidate"),
        _issue(id="FROZEN", status="candidate", freeze=_entry()),
    )
    code, _, err = _run(capsys, path, "render", "--include-candidates")
    assert code == 0, err
    shown = path.with_suffix(".md").read_text(encoding="utf-8")
    assert "`PLAIN`" in shown
    assert "`FROZEN`" not in shown
    only_frozen = {
        "version": 1,
        "issues": [_issue(id="FROZEN", status="candidate", freeze=_entry())],
    }
    assert "## Candidates" not in render_markdown(only_frozen, include_candidates=True)


def _noted(path: Path) -> dict[str, Any]:
    issues: list[dict[str, Any]] = load(path)["issues"]
    return next(i for i in issues if i["id"] == "NOTE-001")


def test_note_appends_a_dated_note(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(tmp_path, _issue(id="NOTE-001", notes="First line."))
    code, out, err = _run(
        capsys, path, "note", "NOTE-001", "--text", "  Second note.  "
    )
    assert code == 0, f"issue_triage note rc={code}: {out} {err}"
    assert "OK: Noted 'NOTE-001'" in out, f"issue_triage note: {out} {err}"
    notes = _noted(path)["notes"]
    stamp = f"**{date.today().isoformat()}:** Second note."
    assert notes == f"First line.\n\n{stamp}", f"issue_triage note notes: {notes!r}"


def test_note_on_absent_notes_has_no_leading_blank_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(tmp_path, _issue(id="NOTE-001"))
    code, out, err = _run(capsys, path, "note", "NOTE-001", "--text", "Only note.")
    assert code == 0, f"issue_triage note rc={code}: {out} {err}"
    notes = _noted(path)["notes"]
    assert notes == f"**{date.today().isoformat()}:** Only note.", (
        f"issue_triage note notes: {notes!r}"
    )


@pytest.mark.parametrize(
    ("overrides", "target", "text", "message"),
    [
        ({}, "MISSING-001", "A note.", "ERROR: Issue 'MISSING-001' not found"),
        (
            {"status": "resolved", "resolved": "2026-06-02", "resolution": "Done."},
            "NOTE-001",
            "A note.",
            "ERROR: Issue 'NOTE-001' is resolved",
        ),
        (
            {"status": "dismissed"},
            "NOTE-001",
            "A note.",
            "ERROR: Issue 'NOTE-001' is dismissed",
        ),
        ({}, "NOTE-001", "   ", "ERROR: empty note"),
        ({}, "NOTE-001", "", "ERROR: empty note"),
    ],
    ids=["unknown", "resolved", "dismissed", "blank", "empty"],
)
def test_note_refusals_leave_the_file_unchanged(
    overrides: dict[str, Any],
    target: str,
    text: str,
    message: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _store(tmp_path, _issue(id="NOTE-001", **overrides))
    before = path.read_bytes()
    code, out, err = _run(capsys, path, "note", target, "--text", text)
    assert code == 1, f"issue_triage note rc={code}: {out} {err}"
    assert message in err.splitlines(), f"issue_triage note stderr: {err}"
    assert path.read_bytes() == before, "issue_triage note changed the file"
