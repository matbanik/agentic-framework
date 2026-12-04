"""MEU-980 linked reflection reader: ``tools/linked_reflection.py pick`` (LINKED_PICK).

Plan 2026-11-26-reflection-loop-v3 (AC-980.1 to AC-980.5). Each unit test copies the
fixture repository ``tools/tests/reflection_loop_v3_fixtures/linked/repo`` (or writes a
small corpus) into ``tmp_path`` and runs the tool in a child process. The doc tests read
``create-plan.md`` and ``execution-session.md`` and mutated copies of them.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "linked_reflection.py"
FIXTURE = ROOT / "tools" / "tests" / "reflection_loop_v3_fixtures" / "linked" / "repo"
CREATE_PLAN = ROOT / ".agent" / "workflows" / "create-plan.md"
EXECUTION_SESSION = ROOT / ".agent" / "workflows" / "execution-session.md"
REFL = "docs/execution/reflections"
ALPHA_PLAN = "docs/execution/plans/2026-05-01-alpha-plan"
OTHER_SLUG = "2026-07-01-other-plan"
TIMEOUT_S = 120

#: The reflection part of the old Step 1 discovery command (AC-980.5 negative oracle).
OLD_DISCOVERY_PART = (
    "Get-ChildItem docs/execution/reflections/*.md | Sort-Object LastWriteTime,Name "
    "-Descending | Select-Object -First 1"
)
#: The old execution-session.md section 2 line (AC-980.5 negative oracle).
OLD_SESSION_LINE = (
    "Read the most recent reflection file from `docs/execution/reflections/` (sort by "
    "`LastWriteTime` descending to find the latest, since multiple same-day reflections "
    "sort by slug). Apply any rules from its \"Next Session Design Rules\" section to "
    "today's planning. Call out which rules you're applying so the human can verify."
)
#: The old Step 1 sentence of the framework ``create-plan.md`` (AC-980.5 negative oracle).
OLD_STEP1_LINE = (
    'If the most recent reflection has "Next Session Design Rules," apply those to '
    "today's planning."
)
#: The parts of the framework Step 1 discovery command, which stay (AC-980.5).
DISCOVERY_PARTS = (
    "tools/meu_status.py stats",
    "*> {{RECEIPTS_DIR}}/",
)
PICK = "tools/linked_reflection.py pick"
LINKED_RE = re.compile(r"^linked (\S+) key=(plan|meu|grouping) overlap=(\d+)$")


def _require_tool() -> None:
    """Fail with a clear reason while the tool is absent."""
    assert TOOL.is_file(), f"missing tools/linked_reflection.py at {TOOL}"


def run_pick(repo: Path, *args: str) -> tuple[int, list[str]]:
    """Run ``pick`` on ``repo``; return the exit code and the stdout lines."""
    _require_tool()
    done = subprocess.run(
        [sys.executable, str(TOOL), "pick", "--repo", str(repo), *args],
        cwd=repo,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    return done.returncode, done.stdout.decode("utf-8", "replace").splitlines()


def copy_repo(tmp_path: Path) -> Path:
    """Copy the fixture repository into ``tmp_path`` and return its root."""
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE, repo)
    return repo


def linked(lines: list[str]) -> list[tuple[str, str, int]]:
    """Return ``(file name, key, overlap)`` for each ``linked`` line."""
    out: list[tuple[str, str, int]] = []
    for line in lines:
        hit = LINKED_RE.match(line)
        if hit:
            out.append((Path(hit.group(1)).name, hit.group(2), int(hit.group(3))))
    return out


def body(lines: list[str]) -> list[str]:
    """Return the lines that are not ``skipped`` lines."""
    return [ln for ln in lines if not ln.startswith("skipped ")]


def write_reflection(folder: Path, name: str, front: str) -> Path:
    """Write ``folder/name`` with the frontmatter text ``front`` and a short body."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"---\n{front}---\n\n# Reflection\n", encoding="utf-8", newline="\n")
    return path


def set_mtime(path: Path, stamp: int) -> None:
    """Set the access and modify times of ``path`` to ``stamp``."""
    os.utime(path, (stamp, stamp))


# ---- AC-980.1: rank by LINK_ORDER, at most LINK_CAP lines, the decoy never prints.


def test_f2p_980_1_plan_rank_and_cap(tmp_path: Path) -> None:
    """The plan key ranks first, then more shared MEU ids; only three lines print."""
    repo = copy_repo(tmp_path)
    code, lines = run_pick(repo, "--plan", ALPHA_PLAN)
    assert code == 0, lines
    assert linked(lines) == [
        ("2026-05-02-alpha-plan-reflection.md", "plan", 0),
        ("2026-04-28-plansource-reflection.md", "plan", 0),
        ("2026-04-10-beta-reflection.md", "meu", 2),
    ], lines
    assert body(lines)[-1] == "linked_count 3", lines
    assert len([ln for ln in lines if ln.startswith("linked ")]) == 3, lines


def test_f2p_980_1_newest_unrelated_decoy_never_prints(tmp_path: Path) -> None:
    """The newest file by file time and by date is unrelated, so it never prints."""
    repo = copy_repo(tmp_path)
    decoy = repo / REFL / "2026-06-30-zeta-reflection.md"
    assert decoy.is_file()
    set_mtime(decoy, 2_000_000_000)
    runs = [
        run_pick(repo, "--plan", ALPHA_PLAN),
        run_pick(repo, "--slug", OTHER_SLUG, "--meu", "MEU-902"),
        run_pick(repo, "--slug", OTHER_SLUG, "--grouping", "groupings/g1.md"),
    ]
    for code, lines in runs:
        assert code == 0, lines
        assert linked(lines), lines
        assert all("zeta" not in ln for ln in lines), lines


def test_f2p_980_1_meu_overlap_ranks_more_shared_first(tmp_path: Path) -> None:
    """With two ids, the reflection that shares both ranks before the one that shares one."""
    repo = copy_repo(tmp_path)
    code, lines = run_pick(repo, "--slug", OTHER_SLUG, "--meu", "MEU-901", "--meu", "MEU-902")
    assert code == 0, lines
    assert linked(lines) == [
        ("2026-04-10-beta-reflection.md", "meu", 2),
        ("2026-04-20-gamma-reflection.md", "meu", 1),
    ], lines
    assert body(lines)[-1] == "linked_count 2", lines


def test_f2p_980_1_grouping_key(tmp_path: Path) -> None:
    """A reflection whose plan has the same grouping source links with key=grouping."""
    repo = copy_repo(tmp_path)
    code, lines = run_pick(repo, "--slug", OTHER_SLUG, "--grouping", "groupings/g1.md")
    assert code == 0, lines
    assert linked(lines) == [
        ("2026-05-02-alpha-plan-reflection.md", "grouping", 0),
        ("2026-04-28-plansource-reflection.md", "grouping", 0),
        ("2026-04-25-delta-reflection.md", "grouping", 0),
    ], lines


# ---- AC-980.2: no linked file prints only linked_none.


def test_f2p_980_2_unrelated_corpus_gives_linked_none(tmp_path: Path) -> None:
    """A corpus of unrelated files prints only ``linked_none``, not the newest file."""
    repo = copy_repo(tmp_path)
    code, lines = run_pick(repo, "--slug", OTHER_SLUG, "--meu", "MEU-999")
    assert code == 0, lines
    assert body(lines) == ["linked_none"], lines


def test_f2p_980_2_clean_corpus_prints_exactly_linked_none(tmp_path: Path) -> None:
    """With no bad file in the corpus, the whole output is the one line ``linked_none``."""
    folder = tmp_path / "repo" / REFL
    write_reflection(folder, "2026-01-02-one-reflection.md", 'date: "2026-01-02"\nproject: "one"\n')
    write_reflection(folder, "2026-01-03-two-reflection.md", 'date: "2026-01-03"\nproject: "two"\n')
    code, lines = run_pick(tmp_path / "repo", "--slug", OTHER_SLUG)
    assert code == 0, lines
    assert lines == ["linked_none"], lines


# ---- AC-980.3: only *-reflection.md files; bad frontmatter prints skipped.


def test_f2p_980_3_template_and_example_never_print(tmp_path: Path) -> None:
    """``TEMPLATE.md`` and ``EXAMPLE-v3.md`` carry the plan's project, and still never print."""
    repo = copy_repo(tmp_path)
    for name in ("TEMPLATE.md", "EXAMPLE-v3.md"):
        text = (repo / REFL / name).read_text(encoding="utf-8")
        assert 'project: "2026-05-01-alpha-plan"' in text, name
    code, lines = run_pick(repo, "--slug", "2026-05-01-alpha-plan")
    assert code == 0, lines
    assert all("TEMPLATE.md" not in ln and "EXAMPLE-v3.md" not in ln for ln in lines), lines
    assert ("2026-05-02-alpha-plan-reflection.md", "plan", 0) in linked(lines), lines


def test_f2p_980_3_bad_frontmatter_prints_skipped(tmp_path: Path) -> None:
    """A file with no frontmatter or a bad date prints ``skipped`` and does not count."""
    repo = copy_repo(tmp_path)
    code, lines = run_pick(repo, "--plan", ALPHA_PLAN)
    assert code == 0, lines
    skipped = [ln for ln in lines if ln.startswith("skipped ")]
    assert f"skipped {REFL}/2026-03-01-nofm-reflection.md no_frontmatter" in skipped, lines
    assert f"skipped {REFL}/2026-03-02-baddate-reflection.md bad_date" in skipped, lines
    assert all("nofm" not in ln and "baddate" not in ln for ln in body(lines)), lines


# ---- AC-980.4: ties break by date descending, then file name; file times change nothing.


def test_f2p_980_4_ties_by_date_then_name(tmp_path: Path) -> None:
    """Equal keys sort by ``date`` descending, then by file name ascending."""
    folder = tmp_path / "repo" / REFL
    write_reflection(folder, "2026-04-15-b-reflection.md", 'date: "2026-04-15"\nmeus: ["MEU-5"]\n')
    write_reflection(folder, "2026-04-15-a-reflection.md", 'date: "2026-04-15"\nmeus: ["MEU-5"]\n')
    write_reflection(folder, "2026-04-16-c-reflection.md", 'date: "2026-04-16"\nmeus: ["MEU-5"]\n')
    write_reflection(folder, "2026-04-01-d-reflection.md", 'date: "2026-04-01"\nmeus: ["MEU-5"]\n')
    code, lines = run_pick(tmp_path / "repo", "--slug", OTHER_SLUG, "--meu", "MEU-5")
    assert code == 0, lines
    assert linked(lines) == [
        ("2026-04-16-c-reflection.md", "meu", 1),
        ("2026-04-15-a-reflection.md", "meu", 1),
        ("2026-04-15-b-reflection.md", "meu", 1),
    ], lines


def test_f2p_980_4_swapped_file_times_change_nothing(tmp_path: Path) -> None:
    """Two runs with swapped file times print the same lines."""
    repo = copy_repo(tmp_path)
    files = sorted((repo / REFL).glob("*-reflection.md"))
    assert len(files) >= 4
    for k, path in enumerate(files):
        set_mtime(path, 1_600_000_000 + k * 1000)
    first = run_pick(repo, "--plan", ALPHA_PLAN)
    for k, path in enumerate(reversed(files)):
        set_mtime(path, 1_600_000_000 + k * 1000)
    second = run_pick(repo, "--plan", ALPHA_PLAN)
    assert first[0] == 0 and linked(first[1]), first
    assert first == second


def test_f2p_980_4_bad_arguments_exit_2(tmp_path: Path) -> None:
    """A bad argument exits 2 and prints no ``linked`` line."""
    repo = copy_repo(tmp_path)
    cases = [
        ("--slug", "not a slug"),
        ("--slug", OTHER_SLUG, "--meu", "meu-1"),
        ("--plan", ALPHA_PLAN, "--slug", OTHER_SLUG),
        ("--plan", "docs/execution/plans/no-such-plan"),
        ("--slug", OTHER_SLUG, "--grouping", "groupings/no-such.md"),
        ("--slug", OTHER_SLUG, "--unknown"),
        (),
    ]
    for args in cases:
        code, lines = run_pick(repo, *args)
        assert code == 2, (args, lines)
        assert not linked(lines), (args, lines)


# ---- AC-980.5: the two workflow docs run LINKED_PICK and name no reflection file time.


def section(text: str, start: str, end_prefix: str) -> str:
    """Return the lines of ``text`` from the heading ``start`` to the next ``end_prefix``."""
    lines = text.splitlines()
    begin = next((i for i, ln in enumerate(lines) if ln.strip() == start), None)
    if begin is None:
        return ""
    stop = next(
        (i for i in range(begin + 1, len(lines)) if lines[i].startswith(end_prefix)),
        len(lines),
    )
    return "\n".join(lines[begin:stop])


def create_plan_problems(text: str) -> list[str]:
    """Return the AC-980.5 problems of a ``create-plan.md`` text (empty when it passes)."""
    problems: list[str] = []
    step1 = section(text, "### 1. Discover What's Completed", "### ")
    if not step1:
        return ["no Step 1"]
    if PICK not in step1:
        problems.append("Step 1 does not run LINKED_PICK")
    discovery = [ln for ln in step1.splitlines() if "tools/meu_status.py stats" in ln]
    if len(discovery) != 1:
        problems.append(f"Step 1 has {len(discovery)} discovery commands")
    else:
        for part in DISCOVERY_PARTS:
            if part not in discovery[0]:
                problems.append(f"discovery lost part {part!r}")
    for line in text.splitlines():
        if "docs/execution/reflections" in line and "LastWriteTime" in line:
            problems.append(f"reflection file time: {line.strip()[:80]}")
    if "most recent reflection" in step1.lower():
        problems.append("Step 1 still reads the most recent reflection")
    if "Next Session Design Rules" not in step1:
        problems.append("Step 1 does not apply the Next Session Design Rules")
    return problems


def session_problems(text: str) -> list[str]:
    """Return the AC-980.5 problems of an ``execution-session.md`` text."""
    problems: list[str] = []
    part = section(text, "### 2. Check Previous Reflections", "### ")
    if not part:
        return ["no section 2"]
    if PICK not in part:
        problems.append("section 2 does not run LINKED_PICK")
    if "LastWriteTime" in part:
        problems.append("section 2 names LastWriteTime")
    if "most recent reflection" in part.lower():
        problems.append("section 2 still reads the most recent reflection")
    if "Next Session Design Rules" not in part:
        problems.append("section 2 does not apply the Next Session Design Rules")
    return problems


def test_f2p_980_5_create_plan_step1_runs_linked_pick() -> None:
    """``create-plan.md`` Step 1 runs LINKED_PICK and keeps the other discovery parts."""
    problems = create_plan_problems(CREATE_PLAN.read_text(encoding="utf-8"))
    assert problems == [], problems


def test_f2p_980_5_execution_session_section2_runs_linked_pick() -> None:
    """``execution-session.md`` section 2 runs LINKED_PICK and names no file time."""
    problems = session_problems(EXECUTION_SESSION.read_text(encoding="utf-8"))
    assert problems == [], problems


def test_f2p_980_5_old_create_plan_line_is_caught() -> None:
    """A copy of ``create-plan.md`` with the old reflection line fails the doc check."""
    text = CREATE_PLAN.read_text(encoding="utf-8")
    assert create_plan_problems(text) == []
    lines = text.splitlines()
    k = next(i for i, ln in enumerate(lines) if "tools/meu_status.py stats" in ln)
    marker = "; $code=$LASTEXITCODE"
    assert marker in lines[k]
    lines[k] = lines[k].replace(marker, f"; {OLD_DISCOVERY_PART}{marker}", 1)
    mutated = "\n".join(lines)
    assert any("reflection file time" in p for p in create_plan_problems(mutated))


def test_f2p_980_5_old_create_plan_sentence_is_caught() -> None:
    """A copy of ``create-plan.md`` with the old Step 1 sentence fails the doc check."""
    text = CREATE_PLAN.read_text(encoding="utf-8")
    assert create_plan_problems(text) == []
    heading = "### 1. Discover What's Completed\n"
    assert text.count(heading) == 1
    mutated = text.replace(heading, f"{heading}\n{OLD_STEP1_LINE}\n", 1)
    problems = create_plan_problems(mutated)
    assert "Step 1 still reads the most recent reflection" in problems, problems


def test_f2p_980_5_old_session_line_is_caught() -> None:
    """A copy of ``execution-session.md`` with the old section 2 line fails the doc check."""
    text = EXECUTION_SESSION.read_text(encoding="utf-8")
    assert session_problems(text) == []
    part = section(text, "### 2. Check Previous Reflections", "### ")
    heading = "### 2. Check Previous Reflections"
    mutated = text.replace(part, f"{heading}\n\n{OLD_SESSION_LINE}\n", 1)
    problems = session_problems(mutated)
    assert "section 2 names LastWriteTime" in problems, problems
    assert "section 2 does not run LINKED_PICK" in problems, problems
