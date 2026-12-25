"""Tests for the ``classify`` and ``unlinked`` verbs of ``tools/issue_triage.py``.

``classify`` sets the category and the priority of one open record and links its
MEUs. ``unlinked`` lists the open records with no MEU link and writes nothing.

Every store lives under pytest's tmp_path. One test reads the command lines of
the two verbs from ``.agent/docs/commands.md`` and runs them on such a store.
"""

from __future__ import annotations

import importlib.util
import json
import shlex
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tools.issue_triage.model import load, save

CLI_PATH = Path(__file__).resolve().parents[1] / "issue_triage.py"
COMMANDS = Path(__file__).resolve().parents[2] / ".agent" / "docs" / "commands.md"
RUN = "uv run python tools/issue_triage.py "
LOW = ["--category", "TECH-DEBT", "--priority", "P4"]


def _cli() -> Any:
    spec = importlib.util.spec_from_file_location("issue_triage_cli_classify", CLI_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _issue(ident: str, **overrides: Any) -> dict[str, Any]:
    issue: dict[str, Any] = {
        "id": ident,
        "title": f"{ident} title",
        "severity": "medium",
        "component": "core",
        "status": "open",
        "discovered": "2026-06-01",
        "root_cause": "",
        "blast_radius": "",
    }
    issue.update(overrides)
    return issue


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


def _record(path: Path, ident: str) -> dict[str, Any]:
    return next(issue for issue in load(path)["issues"] if issue["id"] == ident)


def test_classify_sets_the_triage_fields_and_links_each_meu_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = _issue("KI-OTHER")
    path = _store(tmp_path, _issue("KI-A"), other)
    expand = ["classify", "KI-A", "--category", "MEU-EXPAND", "--priority", "P2"]
    meus = ["--meu", "MEU-1076", "--meu", "MEU-1077", "--meu", "MEU-1076"]
    first_day = date.today().isoformat()
    code, out, err = _run(capsys, path, *expand, *meus, "--reason", "one cause")
    last_day = date.today().isoformat()
    assert code == 0, err
    assert out.strip() == "OK: Classified 'KI-A' MEU-EXPAND P2"
    record = _record(path, "KI-A")
    assert (record["category"], record["priority"]) == ("MEU-EXPAND", "P2")
    assert record["meu_links"] == ["MEU-1076", "MEU-1077"]
    assert record["notes"] in (
        f"**{first_day}:** triage: one cause",
        f"**{last_day}:** triage: one cause",
    )
    assert _record(path, "KI-OTHER") == other

    code, _, err = _run(capsys, path, *expand, "--meu", "MEU-1076")
    assert code == 0, err
    assert _record(path, "KI-A")["meu_links"] == ["MEU-1076", "MEU-1077"]


def test_classify_appends_the_reason_and_accepts_an_existing_link(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path,
        _issue("KI-N", status="workaround", notes="kept"),
        _issue("KI-L", meu_links=["MEU-5"]),
    )
    blocked = ["classify", "KI-N", "--category", "BLOCKED", "--priority", "P3"]
    first_day = date.today().isoformat()
    code, _, err = _run(capsys, path, *blocked, "--meu", "MEU-7", "--reason", "more")
    last_day = date.today().isoformat()
    assert code == 0, err
    assert _record(path, "KI-N")["notes"] in (
        f"kept\n\n**{first_day}:** triage: more",
        f"kept\n\n**{last_day}:** triage: more",
    )

    linked = ["classify", "KI-L", "--category", "BLOCKED", "--priority", "P3"]
    code, _, err = _run(capsys, path, *linked)
    assert code == 0, err
    assert _record(path, "KI-L")["meu_links"] == ["MEU-5"]
    assert "notes" not in _record(path, "KI-L")


@pytest.mark.parametrize(
    ("ident", "category", "message"),
    [
        ("KI-X", "TECH-DEBT", "ERROR: Issue 'KI-X' not found"),
        ("KI-R", "TECH-DEBT", "ERROR: Issue 'KI-R' is resolved"),
        ("KI-D", "TECH-DEBT", "ERROR: Issue 'KI-D' is dismissed"),
        ("KI-C", "TECH-DEBT", "ERROR: Issue 'KI-C' is candidate"),
        ("KI-A", "MEU-EXPAND", "ERROR: Issue 'KI-A' needs --meu for MEU-EXPAND"),
        ("KI-A", "BLOCKED", "ERROR: Issue 'KI-A' needs --meu for BLOCKED"),
    ],
)
def test_classify_refuses_a_record_without_a_write(
    ident: str,
    category: str,
    message: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _store(
        tmp_path,
        _issue("KI-A"),
        _issue("KI-R", status="resolved"),
        _issue("KI-D", status="dismissed"),
        _issue("KI-C", status="candidate"),
    )
    before = path.read_bytes()
    code, _, err = _run(
        capsys, path, "classify", ident, "--category", category, "--priority", "P2"
    )
    assert code == 1, err
    assert message in err, err
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--category", "CLOSE", "--priority", "P3"], "argument --category"),
        (["--category", "DESIGN-DECISION", "--priority", "P3"], "argument --category"),
        (["--category", "NOT-ONE", "--priority", "P3"], "argument --category"),
        (["--category", "TECH-DEBT", "--priority", "P9"], "argument --priority"),
        ([*LOW, "--meu", "1076"], "argument --meu"),
        (["--priority", "P3"], "required: --category"),
        (["--category", "TECH-DEBT"], "required: --priority"),
    ],
)
def test_classify_refuses_a_bad_argument_list_without_a_write(
    extra: list[str],
    message: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _store(tmp_path, _issue("KI-A"))
    before = path.read_bytes()
    code, _, err = _run(capsys, path, "classify", "KI-A", *extra)
    assert code == 2, err
    assert message in err, err
    assert path.read_bytes() == before


def test_unlinked_lists_the_open_records_with_no_link_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path,
        _issue("KI-A"),
        _issue("KI-B", status="mitigated", category="DEFER", priority="P3"),
        _issue("KI-C", meu_links=["MEU-1"]),
        _issue("KI-D", status="resolved"),
        _issue("KI-E", status="candidate"),
        _issue("KI-F", status="in_progress", category="DEFER"),
        _issue("KI-G", status="workaround", category="TECH-DEBT", priority="P4"),
    )
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    code, out, err = _run(capsys, path, "unlinked")
    assert code == 0, err
    assert out.splitlines() == [
        "KI-A\tmedium\tcore\t-\t-",
        "KI-B\tmedium\tcore\tDEFER\tP3",
        "KI-F\tmedium\tcore\tDEFER\t-",
        "KI-G\tmedium\tcore\tTECH-DEBT\tP4",
        "unlinked total=4 untriaged=2",
    ]
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert not path.with_suffix(".md").exists()


def test_unlinked_counts_the_ids_that_the_registry_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path, _issue("BAR"), _issue("FOO-BAR"), _issue("KI-Z"), _issue("KI-Y")
    )
    registry = tmp_path / "meu-registry.md"
    registry.write_text(
        "| MEU-5 | closes FOO-BAR |\n"
        "MEU-6 mentions KI-Z outside a table\n"
        "| no id here KI-Y |\n",
        encoding="utf-8",
    )
    code, out, err = _run(capsys, path, "unlinked", "--registry", str(registry))
    assert code == 0, err
    assert out.splitlines()[-1] == "unlinked total=4 untriaged=4 registry_named=1"


def _report(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    line: str,
    *issues: dict[str, Any],
) -> tuple[int, dict[str, list[str]]]:
    """``registry_named`` and each listed id's ``registry_meus`` for one line."""
    path = _store(tmp_path, *issues)
    registry = tmp_path / "meu-registry.md"
    registry.write_text(line + "\n", encoding="utf-8")
    code, out, err = _run(
        capsys, path, "unlinked", "--json", "--registry", str(registry)
    )
    assert code == 0, err
    report = json.loads(out)
    meus = {entry["id"]: entry["registry_meus"] for entry in report["issues"]}
    return report["registry_named"], meus


def _named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str
) -> tuple[int, list[str]]:
    """``registry_named`` and ``registry_meus`` of KI-A for a one-line registry."""
    named, meus = _report(tmp_path, capsys, line, _issue("KI-A"))
    return named, meus["KI-A"]


@pytest.mark.parametrize(
    "cell",
    ["KI-Ab", "KI-A_", "_KI-A", "KI-A_MORE", "xKI-A", "MY_KI-A", "KI-A.1", "v1.KI-A"],
)
def test_unlinked_does_not_count_a_longer_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cell: str
) -> None:
    assert _named(tmp_path, capsys, f"| MEU-7 | {cell} |") == (0, [])


def test_unlinked_counts_only_the_id_that_the_whole_token_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    both = (_issue("KI-A"), _issue("KI-A_.1"))
    named, meus = _report(tmp_path, capsys, "| MEU-7 | KI-A_.1 |", *both)
    assert (named, meus) == (1, {"KI-A": [], "KI-A_.1": ["MEU-7"]})


def test_unlinked_reads_a_stored_id_as_written_before_it_drops_a_mark(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # "_KI-A_" is an id of its own here, so the row does not name KI-A.
    both = (_issue("KI-A"), _issue("_KI-A_", status="resolved"))
    named, meus = _report(tmp_path, capsys, "| MEU-7 | _KI-A_ |", *both)
    assert (named, meus) == (0, {"KI-A": []})


@pytest.mark.parametrize(
    "ident", ["DISC-src/a.py:3", "DISC-src\\a.py:3", "DISC-my src/a.py:3"]
)
def test_unlinked_counts_a_discovered_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], ident: str
) -> None:
    named, meus = _report(tmp_path, capsys, f"| MEU-7 | {ident} |", _issue(ident))
    assert (named, meus) == (1, {ident: ["MEU-7"]})


@pytest.mark.parametrize(
    "cell",
    [
        "KI-A.",
        "`KI-A`",
        "**KI-A**",
        "_KI-A_",
        "__KI-A__",
        "_KI-A_.",
        "_KI-A._",
        "[KI-A](known-issues.md)",
        "Fixes:KI-A",
        "KI-A/KI-B",
    ],
)
def test_unlinked_counts_an_id_with_a_mark_next_to_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cell: str
) -> None:
    assert _named(tmp_path, capsys, f"| MEU-7 | {cell} |") == (1, ["MEU-7"])


@pytest.mark.parametrize(
    ("cell", "meus"),
    [
        ("MEU-2 and MEU-2", ["MEU-2"]),
        ("MEU-3, MEU-2, MEU-3", ["MEU-3", "MEU-2"]),
        ("MEU-68.3e", ["MEU-68.3e"]),
        ("_MEU-2_, MEU-90a.", ["MEU-2", "MEU-90a"]),
        ("xMEU-2, MEU-3_old, MEU-4", ["MEU-4"]),
    ],
)
def test_unlinked_lists_each_whole_meu_id_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    cell: str,
    meus: list[str],
) -> None:
    assert _named(tmp_path, capsys, f"| {cell} | KI-A |") == (1, meus)


def test_unlinked_refuses_a_missing_registry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(tmp_path, _issue("KI-A"))
    code, out, err = _run(
        capsys, path, "unlinked", "--registry", str(tmp_path / "none.md")
    )
    assert code == 1, err
    assert "ERROR: registry not found" in err, err
    assert out == ""


def test_unlinked_prints_json_and_has_a_strict_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path, _issue("KI-A"), _issue("KI-B", category="DEFER", priority="P3")
    )
    code, out, err = _run(capsys, path, "unlinked", "--json")
    assert code == 0, err
    report = json.loads(out)
    assert set(report) == {"schema", "total", "untriaged", "registry_named", "issues"}
    assert report["schema"] == "ki-unlinked/1"
    assert (report["total"], report["untriaged"], report["registry_named"]) == (
        2,
        1,
        None,
    )
    keys = ["category", "component", "id", "priority", "registry_meus", "severity"]
    assert [sorted(entry) for entry in report["issues"]] == [keys, keys]

    code, _, err = _run(capsys, path, "unlinked", "--strict")
    assert code == 1, err
    code, _, err = _run(capsys, path, "classify", "KI-A", *LOW)
    assert code == 0, err
    code, _, err = _run(capsys, path, "unlinked", "--strict")
    assert code == 0, err

    registry = tmp_path / "meu-registry.md"
    registry.write_text("| MEU-7 | KI-B |\n", encoding="utf-8")
    code, out, err = _run(
        capsys, path, "unlinked", "--json", "--registry", str(registry)
    )
    assert code == 0, err
    report = json.loads(out)
    assert report["registry_named"] == 1
    assert [entry["registry_meus"] for entry in report["issues"]] == [[], ["MEU-7"]]


def test_the_command_lines_of_the_two_verbs_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _store(
        tmp_path, _issue("KI-A"), _issue("KI-B", category="DEFER", priority="P3")
    )
    registry = tmp_path / "meu-registry.md"
    registry.write_text("| MEU-7 | KI-B |\n", encoding="utf-8")
    values = {
        "<ID>": "KI-A",
        "<CATEGORY>": "TECH-DEBT",
        "<PRIORITY>": "P4",
        "<MEU-ID>": "MEU-1",
        "<TEXT>": "why",
        ".agent/context/meu-registry.md": str(registry),
    }
    shapes = []
    for line in COMMANDS.read_text(encoding="utf-8").splitlines():
        if not line.startswith((f"{RUN}classify ", f"{RUN}unlinked")):
            continue
        command = line.removeprefix(RUN).split("  #")[0].strip()
        words = [word.strip("[]") for word in shlex.split(command)]
        shapes.append((words[0], tuple(w for w in words if w.startswith("--"))))
        code, _, err = _run(capsys, path, *[values.get(w, w) for w in words])
        assert code == 0, (line, err)
    assert shapes == [
        ("classify", ("--category", "--priority", "--meu", "--reason")),
        ("unlinked", ()),
        ("unlinked", ("--json",)),
        ("unlinked", ("--strict", "--registry")),
    ]
