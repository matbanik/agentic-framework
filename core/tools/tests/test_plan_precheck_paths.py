"""MEU-1069: the path checks of ``tools/plan_precheck.py check --base <rev>``.

Plan ``2026-12-08-a10-plan-precheck``, AC-1069.1 to AC-1069.9. Each test makes a fixture git
repository under ``tmp_path`` with a base commit and a fixture plan folder (the MEU-1068 fixture
plan with a Files Modified table, an Out of Scope table, an ``owns`` block and
``artifacts/anchors.tsv``). The tests run the tool as a child process, except the AC-1069.9 test,
which runs it in-process with a patched ``subprocess`` to record each process that it starts.
No test reads or writes the live clones root, the live receipts root, the live known-issues
files or the live registry files.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import pytest

from tools.tests.test_plan_precheck_ids import (
    PLAN,
    SLUG,
    TASK,
    _check,
    _finds,
    _load_tool,
    _make_repo,
    _out,
    _rewrite,
    _tree,
)

PLAN_REL = f"docs/execution/plans/{SLUG}"
GIT_ID = [
    "-c",
    "user.name=a10t",
    "-c",
    "user.email=a10t@example.invalid",
    "-c",
    "core.autocrlf=false",
]

NAMED_ROWS = """| `TOOL`, `DOC` | The tool and its doc. |
| `NEW_TESTS` | `tests/tooling/test_a10t_one.py` and `tests/tooling/test_a10t_two.py` (see `DEEP`). |
| `DEEP` | `tools/a10t_present.py`, named one level below `NEW_TESTS`. |
"""

PATH_SECTIONS = """
## Proposed Changes

### Files Modified

| File | Action | Summary |
|---|---|---|
| `tools/a10t_new.py` | new | MEU-41: the tool. |
| `tools/a10t_mod.py` | modify | MEU-42: an edit. |
| `docs/a10t_ref.md` | modify (`OWN_HUNKS`) | MEU-42: a hunk. |
| `NEW_TESTS` | new | the tests of each MEU. |
| the plan folder, the handoffs | new | closeout |

## Out of Scope

| Item | Kind | Deferred-to MEU | Basis |
|---|---|---|---|
| A later part | deferred | MEU-42 | the second MEU takes it. |
| Another part | out-of-scope | — | not this plan. |
"""

OWNS_BLOCK = """## Lane Ownership

```yaml
owns:
  - docs/execution/plans/a10t-plan/
  - tools/
  - tests/tooling/
  - docs/a10t_ref.md
must_not_touch:
  - tools/a10t_frozen.py
  - docs/blocked/
```

## Task Table
"""

ANCHORS = """# ANCHORS of a10t-plan: one <file><TAB><text> line. Lines starting with # are comments.
docs/a10t_ref.md\talpha anchor line
tools/a10t_mod.py\tdef a10t_mod
"""

REF_MD = "# Fixture doc\n\nalpha anchor line\nbeta twice\nbeta twice again\n"

BASE_FILES = {
    "tools/a10t_mod.py": "def a10t_mod() -> int:\n    return 1\n",
    "tools/a10t_present.py": "VALUE = 1\n",
    "tools/a10t_frozen.py": "FROZEN = 1\n",
    "docs/a10t_ref.md": REF_MD,
}


def _git(repo: Path, *args: str) -> str:
    """Run git in the fixture repository and return its stdout."""
    proc = subprocess.run(
        ["git", *GIT_ID, "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"git {args}: {proc.stdout}{proc.stderr}"
    return proc.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _make_git_repo(tmp_path: Path) -> tuple[Path, Path, str]:
    """The fixture repository with its base commit; return (repo, plan folder, base sha)."""
    plan = PLAN.replace("| `TOOL`, `DOC` | The tool and its doc. |\n", NAMED_ROWS)
    plan = plan.replace(
        "## Verification Plan", PATH_SECTIONS.lstrip() + "\n## Verification Plan"
    )
    task = TASK.replace(
        "`S`, `TOOL`, `DOC`.", "`S`, `TOOL`, `DOC`, `NEW_TESTS`, `DEEP`."
    )
    task = task.replace("## Task Table\n", OWNS_BLOCK)
    repo, folder = _make_repo(tmp_path, plan=plan, task=task)
    _write(folder / "artifacts" / "anchors.tsv", ANCHORS)
    for rel, text in BASE_FILES.items():
        _write(repo / rel, text)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "a10t base")
    return repo, folder, _git(repo, "rev-parse", "HEAD")


def _details(proc: subprocess.CompletedProcess[str], check: str) -> list[str]:
    """The detail parts of the FIND_FORM lines of one check."""
    return [line.split(":", 4)[4] for line in _finds(proc, check)]


def _add_files_row(folder: Path, row: str) -> None:
    _rewrite(
        folder / "implementation-plan.md",
        "| the plan folder, the handoffs | new | closeout |\n",
        f"| the plan folder, the handoffs | new | closeout |\n{row}\n",
    )


def _set_validation(folder: Path, row_id: str, cell: str) -> None:
    """Put ``cell`` in the Validation cell of one fixture task row."""
    path = folder / "task.md"
    lines = path.read_text(encoding="utf-8").split("\n")
    for index, line in enumerate(lines):
        if line.startswith(f"| {row_id} |"):
            cells = line.split(" | ")
            cells[4] = cell.replace("|", "\\|")
            lines[index] = " | ".join(cells)
            break
    else:
        raise AssertionError(f"fixture row not found: {row_id}")
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def _row_line(folder: Path, row_id: str) -> int:
    lines = (folder / "task.md").read_text(encoding="utf-8").split("\n")
    return next(
        n for n, line in enumerate(lines, start=1) if line.startswith(f"| {row_id} |")
    )


PATH_CHECK_NAMES = (
    "paths",
    "owns_cover",
    "anchors",
    "head_copy",
    "line_endings",
    "deferred",
)


def _path_finds(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for check in PATH_CHECK_NAMES for line in _finds(proc, check)]


# ---- AC-1069.1: no --base, a bad --base.


def test_f2p_1069_1_no_base_prints_skip_and_only_id_checks(tmp_path: Path) -> None:
    repo, folder, _base = _make_git_repo(tmp_path)
    _add_files_row(
        folder, "| `tools/a10t_present.py` | new | a path that a base run would find. |"
    )
    proc = _check(repo, folder)
    assert proc.returncode == 0, _out(proc)
    lines = proc.stdout.splitlines()
    assert lines.count("precheck_skip:paths:no_base") == 1, (
        f"precheck_skip line: {_out(proc)}"
    )
    assert _path_finds(proc) == [], (
        f"paths: no path check runs with no --base: {_out(proc)}"
    )


def test_f2p_1069_1_bad_base_is_precheck_bad_exit_two(tmp_path: Path) -> None:
    repo, folder, _base = _make_git_repo(tmp_path)
    proc = _check(repo, folder, "--base", "nosuchrev")
    assert proc.returncode == 2, f"paths: --base nosuchrev must exit 2: {_out(proc)}"
    assert proc.stdout.splitlines() == ["precheck_bad:base"], f"paths: {_out(proc)}"


# ---- AC-1069.2: paths, by the base commit and never the working tree.


def test_f2p_1069_2_new_present_and_modify_only_in_working_tree(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    clean = _check(repo, folder, "--base", base)
    assert clean.returncode == 0, _out(clean)
    assert "precheck_skip:paths:no_base" not in clean.stdout, (
        f"precheck_skip: {_out(clean)}"
    )
    assert _details(clean, "paths") == [], f"paths: {_out(clean)}"
    _add_files_row(folder, "| `tools/a10t_present.py` | new | present at the base. |")
    _add_files_row(
        folder, "| `tools/a10t_wt.py` | modify | only in the working tree. |"
    )
    _write(repo / "tools" / "a10t_wt.py", "X = 1\n")
    _write(repo / "tools" / "a10t_new.py", "Y = 1\n")
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    assert sorted(_details(proc, "paths")) == [
        "modify_absent:tools/a10t_wt.py",
        "new_present:tools/a10t_present.py",
    ], f"paths: {_out(proc)}"
    for line in _finds(proc, "paths"):
        assert line.startswith(
            f"precheck_find:paths:{PLAN_REL}/implementation-plan.md:"
        ), line
        assert int(line.split(":")[3]) > 0, line


# ---- AC-1069.3: NAME_EXPAND, one level deep; an unknown name.


def test_f2p_1069_3_name_expands_one_level_and_unknown_name(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    _write(repo / "tests" / "tooling" / "test_a10t_one.py", "")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "a10t one")
    base = _git(repo, "rev-parse", "HEAD")
    _add_files_row(folder, "| `GHOST_SET` | new | a name with no definition. |")
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    assert sorted(_details(proc, "paths")) == [
        "new_present:tests/tooling/test_a10t_one.py",
        "unknown_name:GHOST_SET",
    ], f"paths (NAME_EXPAND): {_out(proc)}"


# ---- AC-1069.4: owns_cover.


def test_f2p_1069_4_must_not_touch_and_not_owned(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    clean = _check(repo, folder, "--base", base)
    assert _details(clean, "owns_cover") == [], f"owns_cover: {_out(clean)}"
    _add_files_row(
        folder, "| `tools/a10t_frozen.py` | modify | a must_not_touch path. |"
    )
    _add_files_row(folder, "| `src/a10t_stray.py` | new | a path outside owns. |")
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    assert sorted(_details(proc, "owns_cover")) == [
        "must_not_touch:tools/a10t_frozen.py",
        "not_owned:src/a10t_stray.py",
    ], f"owns_cover: {_out(proc)}"


# ---- AC-1069.5: anchors, at the base commit.


def test_f2p_1069_5_anchor_no_match_and_two_matches(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    clean = _check(repo, folder, "--base", base)
    assert _details(clean, "anchors") == [], f"anchors: {_out(clean)}"
    # The working tree loses one base anchor and gains a new text: the base decides.
    _write(
        repo / "docs" / "a10t_ref.md",
        REF_MD.replace("alpha anchor line\n", "") + "worktree only line\n",
    )
    anchors = folder / "artifacts" / "anchors.tsv"
    _write(
        anchors,
        ANCHORS
        + "docs/a10t_ref.md\tno such anchor text\ndocs/a10t_ref.md\tbeta twice\n"
        "docs/a10t_ref.md\tworktree only line\n",
    )
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    finds = _finds(proc, "anchors")
    assert sorted(_details(proc, "anchors")) == [
        "count=0:docs/a10t_ref.md:no such anchor text",
        "count=0:docs/a10t_ref.md:worktree only line",
        "count=2:docs/a10t_ref.md:beta twice",
    ], f"anchors: {_out(proc)}"
    assert [int(line.split(":")[3]) for line in finds] == [4, 5, 6], (
        f"anchors: {_out(proc)}"
    )
    assert all(f":{PLAN_REL}/artifacts/anchors.tsv:" in line for line in finds), (
        f"anchors: {_out(proc)}"
    )


# ---- AC-1069.6: head_copy by CWD_TRACK.


def test_f2p_1069_6_main_tree_rows_script_is_one_finding(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    _set_validation(
        folder,
        "41-G",
        "`cd {{PROJECT_ROOT}} && S=a10t-plan; P=docs/execution/plans/$S; A=$P/artifacts; "
        "R=a10t-receipts/$S; rtk proxy bash $A/rows.sh c4 > $R/c4.txt 2>&1; c=$?; exit $c`",
    )
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    line = _row_line(folder, "41-G")
    assert _finds(proc, "head_copy") == [
        f"precheck_find:head_copy:{PLAN_REL}/task.md:{line}:main_tree_script:41-G:$A/rows.sh"
    ], f"head_copy: {_out(proc)}"


def test_f2p_1069_6_a7_c5_form_and_clone_group_are_not_findings(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    a7_c5 = (
        "(1) `cd {{PROJECT_ROOT}} && S=a10t-plan; P=docs/execution/plans/$S; A=$P/artifacts; "
        "R=a10t-receipts/$S; G=$(sed -n 's/^gate_run //p' $R/land-request.txt); G=${G%$'\\r'}; "
        '[ -n "$G" ] || { echo land_request_missing; exit 1; }; '
        "rtk proxy bash {{PROJECT_ROOT}}-wt/.clones/a10t-exec/$A/rows.sh busy > $R/busy.txt 2>&1; c=$?; "
        "rtk proxy git show HEAD:$A/rows.sh > $R/rows-landed.sh 2> $R/rows-show.txt || "
        "{ echo rows_show_bad; exit 1; }; rtk proxy bash $R/rows-landed.sh rm-exec > $R/rm.txt 2>&1; "
        "c=$?; exit $c`"
    )
    _set_validation(folder, "42-V", a7_c5)
    _set_validation(
        folder,
        "41-V",
        "`cd {{PROJECT_ROOT}}-wt/.clones/a10t-exec && A=docs/execution/plans/a10t-plan/artifacts; "
        "bash $A/rows.sh 41-V`",
    )
    # The group runs in the clone; after it the folder is {{PROJECT_ROOT}} again.
    _set_validation(
        folder,
        "42-G",
        "`cd {{PROJECT_ROOT}} && P=docs/execution/plans/a10t-plan; "
        "( cd {{PROJECT_ROOT}}-wt/.clones/a10t-exec && rtk proxy uv run --no-sync python $P/artifacts/a.py ); "
        "rtk proxy uv run python $P/artifacts/b.py; "
        ".venv/Scripts/python.exe docs/execution/plans/a10t-plan/artifacts/c.py`",
    )
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    line = _row_line(folder, "42-G")
    assert _finds(proc, "head_copy") == [
        f"precheck_find:head_copy:{PLAN_REL}/task.md:{line}:main_tree_script:42-G:$P/artifacts/b.py",
        f"precheck_find:head_copy:{PLAN_REL}/task.md:{line}:main_tree_script:42-G:"
        "docs/execution/plans/a10t-plan/artifacts/c.py",
    ], f"head_copy: {_out(proc)}"


# ---- AC-1069.7: line_endings.


def test_f2p_1069_7_crlf_task_and_review_file(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    review = (
        repo / ".agent" / "context" / "handoffs" / f"{SLUG}-plan-critical-review.md"
    )
    _write(review, "# Review\n\nround 1\n")
    clean = _check(repo, folder, "--base", base)
    assert _details(clean, "line_endings") == [], f"line_endings: {_out(clean)}"
    task = folder / "task.md"
    task.write_bytes(task.read_bytes().replace(b"\n", b"\r\n"))
    review.write_bytes(b"# Review\n\nround 1\r\nround 2\r\n")
    (folder / "artifacts" / "blob.bin").write_bytes(b"\x00\x01\r\n\x02")
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    assert _finds(proc, "line_endings") == [
        f"precheck_find:line_endings:.agent/context/handoffs/{SLUG}-plan-critical-review.md:3:cr",
        f"precheck_find:line_endings:{PLAN_REL}/task.md:1:cr",
    ], f"line_endings: {_out(proc)}"


# ---- AC-1069.8: deferred.


def test_f2p_1069_8_deferred_meu_without_status_entry(tmp_path: Path) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    _rewrite(
        folder / "implementation-plan.md",
        "| Another part | out-of-scope | — | not this plan. |\n",
        "| Another part | out-of-scope | — | not this plan. |\n"
        "| A far part | deferred | MEU-99999 | a later plan. |\n",
    )
    proc = _check(repo, folder, "--base", base)
    assert proc.returncode == 0, _out(proc)
    finds = _finds(proc, "deferred")
    assert _details(proc, "deferred") == ["no_status_entry:MEU-99999"], (
        f"deferred: {_out(proc)}"
    )
    assert finds[0].startswith(
        f"precheck_find:deferred:{PLAN_REL}/implementation-plan.md:"
    ), finds


# ---- AC-1069.9: only git, and no write.


def test_f2p_1069_9_path_checks_start_only_git_and_write_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, folder, base = _make_git_repo(tmp_path)
    _add_files_row(folder, "| `tools/a10t_present.py` | new | present at the base. |")
    _set_validation(folder, "41-G", "`cd {{PROJECT_ROOT}} && bash $A/rows.sh c4`")
    review = (
        repo / ".agent" / "context" / "handoffs" / f"{SLUG}-plan-critical-review.md"
    )
    _write(review, "# Review\r\n")
    before = _tree(repo)
    calls: list[list[str]] = []
    real_run = subprocess.run
    real_popen = subprocess.Popen

    def _argv(args: Any) -> list[str]:
        return (
            [str(args)]
            if isinstance(args, (str, bytes, os.PathLike))
            else [str(a) for a in args]
        )

    def run(args: Any, *rest: Any, **kwargs: Any) -> Any:
        calls.append(_argv(args))
        return real_run(args, *rest, **kwargs)

    def popen(args: Any, *rest: Any, **kwargs: Any) -> Any:
        calls.append(_argv(args))
        return real_popen(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", popen)
    module = _load_tool()
    main: Callable[[list[str]], int] = module.main
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.chdir(repo)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = main(
                ["check", "--plan", str(folder), "--repo", str(repo), "--base", base]
            )
    finally:
        sys.modules.pop("a10t_plan_precheck", None)
    text = out.getvalue()
    assert code == 0, f"paths: exit {code}\n{text}\n{err.getvalue()}"
    for check in ("paths", "head_copy", "line_endings"):
        assert f"precheck_find:{check}:" in text, f"{check}: no finding\n{text}"
    assert calls, f"paths: the path checks started no git process\n{text}"
    programs = {Path(argv[0]).name.lower().removesuffix(".exe") for argv in calls}
    assert programs == {"git"}, f"paths: a process other than git: {calls}"
    assert _tree(repo) == before, "paths: the check wrote a file"


def test_r1_1069_3_absent_root_level_modify_path_is_a_finding(tmp_path: Path) -> None:
    """A root-level File-cell path absent at the base stays in the check (review R1-F4)."""
    repo, folder, base = _make_git_repo(tmp_path)
    _add_files_row(folder, "| `a10t-missing.md` | modify | A missing root file. |")
    _write(repo / "a10t-missing.md", "working tree only\n")
    proc = _check(repo, folder, "--base", base)
    assert "modify_absent:a10t-missing.md" in _details(proc, "paths"), _out(proc)
