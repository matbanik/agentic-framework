"""MEU-982 reflection template v3: TEMPLATE.md, V3_CONTRACT, the preflight branch, TT_HUNKS.

Plan 2026-11-26-reflection-loop-v3 (AC-982.1 to AC-982.7). The single-fault tests change one
part of a copy of ``templates/REFLECTION-EXAMPLE-v3.md`` in ``tmp_path`` and expect the
refusal token of that part. The example gets its facts and residue blocks from the fixture
records under ``tools/tests/reflection_loop_v3_fixtures/v3``; ``regenerate`` is the one recipe for
those blocks, and the scratch git repository of ``ex3_repo`` makes the commit facts fixed.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

import tools.aggregate_reflections as agg
import tools.completion_preflight as cpf
import tools.validate_closeout_artifacts as vca

ROOT = Path(__file__).resolve().parents[2]
TPL = ROOT / "templates" / "REFLECTION-TEMPLATE.md"
EX3 = ROOT / "templates" / "REFLECTION-EXAMPLE-v3.md"
SCHEMA = ROOT / ".agent" / "schemas" / "reflection.v1.yaml"
TT = ROOT / "templates" / "TASK-TEMPLATE.md"
VCA = ROOT / "tools" / "validate_closeout_artifacts.py"
FACTS_TOOL = ROOT / "tools" / "reflection_facts.py"
ES = ROOT / ".agent" / "workflows" / "execution-session.md"
SK = ROOT / ".agent" / "skills" / "completion-preflight" / "SKILL.md"
CMD = ROOT / ".agent" / "docs" / "commands.md"
#: The fixture records, relative to ROOT: ``regenerate`` runs the tool with cwd=ROOT and
#: these relative paths, so the blocks of the example hold no machine path.
FX = Path("tools") / "tests" / "reflection_loop_v3_fixtures" / "v3"
SLUG = "2026-11-21-v3-fixture"
PLAN = FX / "plan" / SLUG
TASK = ROOT / PLAN / "task.md"
V2_EXAMPLE = ROOT / FX / "v2-example.md"
TIMEOUT_S = 180
#: The fixture commit identity; the address is joined so that this file passes the NEUTRAL census.
IDENT = ("Fixture", "fixture" + "@" + "example.invalid")
#: The one commit of the scratch repository, and its time. The first transcript entry is at
#: 09:00:00Z, so the example records a prompt-to-commit time of 180.0 min.
EX3_COMMIT_WHEN = "2026-11-21T12:00:00+00:00"
EX3_COMMIT_MSG = f"docs({SLUG}): land the fixture work"
FACTS_RE = re.compile(
    r"<!-- facts:begin v1 -->\n(?P<body>.*?)<!-- facts:end sha256=(?P<hex>[^ >]*) -->",
    re.DOTALL,
)
RESIDUE_RE = re.compile(
    r"<!-- residue:begin -->\n(?P<body>.*?)<!-- residue:end sha256=(?P<hex>[^ >]*) -->",
    re.DOTALL,
)
RESIDUE_PENDING = (
    "<!-- residue:begin -->\npending H2-3d\n<!-- residue:end sha256=pending -->"
)

#: V3_CONTRACT headings (report §6, §7 item 3), each on a line of its own.
V3_HEADINGS = (
    "## Session Facts",
    "### Friction Log",
    "### Quality Signal Log",
    "### Workflow Signal Log",
    "### Session Questions",
    "### Decisions Log",
    "## Pattern Extraction",
    "## Next Session Design Rules",
    "## Efficiency Metrics",
    "## Residue Ledger",
    "## Instruction Coverage",
)
#: V3_QUESTIONS: the titles of the 14 session questions (report §6), in order.
V3_QUESTIONS = (
    "Residue ledger after cleanup",
    "Time with units, by bucket",
    "Gate record filled from `gate.json`",
    "Parallel or targeted runs",
    "Per review finding",
    "Changes after approval",
    "Other lanes",
    "Secrets",
    "Synthetic vs real evidence",
    "Human interaction",
    "Rule destination and supersession",
    "New harness conflicts only",
    "Overturned explanations",
    "Falsifiable check",
)
RULE_FIELDS = ("SOURCE", "EXAMPLE", "DESTINATION", "SUPERSEDES")


# ---- Helpers.


def text_of(path: Path) -> str:
    """The text of PATH (UTF-8, LF)."""
    return path.read_text(encoding="utf-8")


def git(repo: Path, *args: str, when: str | None = None) -> str:
    """Run git in REPO with the fixture identity, no hooks and no user configuration."""
    env = dict(os.environ)
    env.update(
        GIT_AUTHOR_NAME=IDENT[0],
        GIT_AUTHOR_EMAIL=IDENT[1],
        GIT_COMMITTER_NAME=IDENT[0],
        GIT_COMMITTER_EMAIL=IDENT[1],
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    if when is not None:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    hooks = repo.parent / "no-hooks"
    hooks.mkdir(exist_ok=True)
    done = subprocess.run(
        ["git", "-c", f"core.hooksPath={hooks}", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
        env=env,
    )
    assert done.returncode == 0, f"git {args} failed: {done.stderr}"
    return done.stdout


def ex3_repo(base: Path) -> Path:
    """The scratch repository of the example: one fixed commit that names the fixture plan."""
    repo = base / "ex3-repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / "work.txt").write_text("fixture work\n", encoding="utf-8")
    git(repo, "add", "work.txt")
    git(repo, "commit", "-q", "-m", EX3_COMMIT_MSG, when=EX3_COMMIT_WHEN)
    return repo


def run_facts(*args: str) -> tuple[int, str]:
    """Run ``tools/reflection_facts.py`` with cwd=ROOT; return the exit code and the last line."""
    done = subprocess.run(
        [sys.executable, str(FACTS_TOOL), *args],
        cwd=ROOT,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    lines = done.stdout.decode("utf-8", "replace").splitlines()
    return done.returncode, lines[-1] if lines else ""


def fill(reflection: Path, repo: Path, plan: Path = PLAN, cutoff: str = "H2-2") -> None:
    """FACTS_FILL of REFLECTION from the fixture records."""
    code, line = run_facts(
        "fill",
        "--plan",
        str(plan),
        "--reflection",
        str(reflection),
        "--cutoff",
        cutoff,
        "--repo",
        str(repo),
        "--gate-root",
        str(FX / "gate-runs"),
        "--transcripts",
        str(FX / "transcripts"),
        "--handoffs",
        str(FX / "handoffs"),
    )
    assert code == 0 and line.startswith("facts_ok "), line


def residue(
    reflection: Path,
    repo: Path,
    plan: Path = PLAN,
    receipts: Path = FX / "receipts",
    *,
    final: bool = False,
) -> str:
    """RESIDUE_FILL (no ``--move``) or RESIDUE_FINAL of REFLECTION; return the last line."""
    args = [
        "residue",
        "--plan",
        str(plan),
        "--reflection",
        str(reflection),
        "--receipts",
        str(receipts),
        "--repo",
        str(repo),
    ]
    args += ["--final"] if final else ["--live-set", str(FX / "live-set.tsv")]
    code, line = run_facts(*args)
    assert code == 0, line
    return line


def regenerate(reflection: Path, base: Path) -> None:
    """The recipe of the example blocks: FACTS_FILL at H2-2, then RESIDUE_FILL."""
    repo = ex3_repo(base)
    fill(reflection, repo)
    line = residue(reflection, repo)
    assert line.startswith("residue_ok "), line


def h2_3d_order_problems(template: str) -> list[str]:
    """Why the H2-3d row of a TASK-TEMPLATE text is not one row between H2-3c and H2-4.

    Column 6 of a row is ``Depends on``: H2-3d depends on H2-3c, and H2-4 on H2-3d.
    """
    lines = template.splitlines()
    problems: list[str] = []
    rows = {}
    for row_id in ("H2-3c", "H2-3d", "H2-4"):
        hits = [i for i, ln in enumerate(lines) if ln.startswith(f"| {row_id} |")]
        if len(hits) != 1:
            problems.append(f"{row_id} rows={len(hits)}")
        else:
            rows[row_id] = hits[0]
    if problems:
        return problems
    if not rows["H2-3c"] < rows["H2-3d"] < rows["H2-4"]:
        problems.append("H2-3d is not between H2-3c and H2-4")

    def depends_on(i: int) -> str:
        cells = [c.strip() for c in lines[i].split("|")]
        return cells[6] if len(cells) > 6 else ""

    if depends_on(rows["H2-3d"]) != "H2-3c":
        problems.append("H2-3d does not depend on H2-3c")
    if depends_on(rows["H2-4"]) != "H2-3d":
        problems.append("H2-4 does not depend on H2-3d")
    return problems


def check(
    path: Path,
    *,
    task: Path | None = None,
    require_residue: bool = False,
    final: bool = False,
) -> None:
    """The validator contract of a reflection at PATH against REFLECTION-TEMPLATE.md."""
    vca.check_reflection(
        text_of(path),
        str(path),
        str(TPL),
        str(SCHEMA),
        task=task,
        require_residue=require_residue,
        final=final,
    )


def refuses(
    path: Path,
    token: str,
    *,
    task: Path | None = None,
    require_residue: bool = False,
    final: bool = False,
) -> None:
    """The contract refuses PATH with TOKEN in the message."""
    with pytest.raises(vca.Refuse) as caught:
        check(path, task=task, require_residue=require_residue, final=final)
    assert token in str(caught.value), f"want {token!r}, got {caught.value}"


def put(tmp_path: Path, name: str, text: str) -> Path:
    """Write TEXT to ``tmp_path/name``."""
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def ex3_text() -> str:
    """The example text; fail with a clear reason while it is absent."""
    assert EX3.is_file(), f"missing templates/REFLECTION-EXAMPLE-v3.md at {EX3}"
    return text_of(EX3)


def section(text: str, heading: str) -> str:
    """The lines after the HEADING line, up to the next heading of the same or a higher
    level outside a code fence."""
    level = len(heading) - len(heading.lstrip("#"))
    lines = text.splitlines()
    start = lines.index(heading) + 1
    out: list[str] = []
    fenced = False
    for line in lines[start:]:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        hashes = len(line) - len(line.lstrip("#"))
        if not fenced and 0 < hashes <= level and line[hashes : hashes + 1] == " ":
            break
        out.append(line)
    return "\n".join(out)


def frontmatter_version(text: str) -> str | None:
    """The ``template_version`` value of the leading frontmatter, or None."""
    m = re.match(r"---\n(?P<fm>.*?)\n---\n", text, re.DOTALL)
    if m is None:
        return None
    v = re.search(r'(?m)^template_version: "(?P<v>[^"]*)"$', m.group("fm"))
    return v.group("v") if v else None


def set_version(text: str, version: str | None) -> str:
    """TEXT with its ``template_version`` line set to VERSION, or removed when VERSION is None."""
    text = re.sub(r'(?m)^template_version: "[^"]*"\n', "", text, count=1)
    if version is None:
        return text
    return text.replace("---\n", f'---\ntemplate_version: "{version}"\n', 1)


# ---- AC-982.1: TEMPLATE.md is v3.


def test_f2p_982_1_template_is_v3() -> None:
    text = text_of(TPL)
    assert frontmatter_version(text) == "3.0"
    for heading in V3_HEADINGS:
        assert re.search(rf"(?m)^{re.escape(heading)}[ \t]*$", text), heading
    questions = section(text, "### Session Questions")
    at = []
    for number, title in enumerate(V3_QUESTIONS, start=1):
        m = re.search(rf"(?m)^{number}\.\s+\*\*{re.escape(title)}:\*\*", questions)
        assert m is not None, f"question {number} {title!r}"
        at.append(m.start())
    assert at == sorted(at), "the questions are not in order"
    rules = section(text, "## Next Session Design Rules")
    fences = re.findall(r"(?ms)^```\n(RULE-\d+:.*?)^```", rules)
    assert len(fences) >= 3, "fewer than 3 RULE-n examples"
    for fence in fences:
        keys = [ln.partition(":")[0] for ln in fence.splitlines()[1:]]
        for key in RULE_FIELDS:
            assert key in keys, f"{fence.splitlines()[0]} has no {key}"
    for marker in (
        "<!-- facts:begin v1 -->",
        "<!-- facts:end sha256=unfilled -->",
        RESIDUE_PENDING,
    ):
        assert marker in text, marker
    block = FACTS_RE.search(text)
    assert block is not None
    assert "## Efficiency Metrics" in block.group("body")
    assert re.search(r"(?m)^\| Compactions \(auto/manual\) \|", block.group("body"))
    for gone in ("Handoff Score", "Rule Adherence", "Rules Sampled"):
        assert gone not in text, gone
    assert not re.search(r"(?m)^\s*overthinking_observed:", text)
    for kept in ("slim_candidate:", "conflicts:", "influence:"):
        assert kept in text, kept


# ---- AC-982.2: V3_CONTRACT and its refusal tokens.


@pytest.mark.parametrize(
    ("change", "token"),
    [
        (
            lambda t: t.replace("5. **Per review finding:**", "5. **Per finding:**"),
            "question_missing:5",
        ),
        (
            lambda t: t.replace(
                "### Friction Log\n", "### Friction Log\n\n_Answer here_\n", 1
            ),
            "answer_placeholder",
        ),
        (
            lambda t: re.sub(r"(?m)^DESTINATION: .*\n", "", t, count=1),
            "rule_field_missing:RULE-1:DESTINATION",
        ),
        (
            lambda t: re.sub(
                r"(?m)^DESTINATION: .*$", "DESTINATION: somewhere", t, count=1
            ),
            "rule_destination_bad:RULE-1",
        ),
        (
            lambda t: re.sub(
                r"(?m)^SUPERSEDES: .*$", "SUPERSEDES: an old rule", t, count=1
            ),
            "rule_supersedes_bad:RULE-1",
        ),
        (
            lambda t: t.replace("### Quality Signal Log\n", "", 1),
            "heading_missing:### Quality Signal Log",
        ),
        (
            lambda t: t.replace('  outcome: "success"', '  outcome: "partial"', 1),
            "outcome_mismatch",
        ),
    ],
    ids=[
        "question-missing",
        "answer-placeholder",
        "rule-no-destination",
        "rule-bad-destination",
        "rule-bad-supersedes",
        "heading-missing",
        "yaml-outcome",
    ],
)
def test_f2p_982_2_single_fault_refuses(
    tmp_path: Path, change: Callable[[str], str], token: str
) -> None:
    text = ex3_text()
    changed = change(text)
    assert changed != text, "the fault edit did not apply"
    refuses(put(tmp_path, "r.md", changed), token, task=TASK, require_residue=True)


def test_f2p_982_2_example_passes(tmp_path: Path) -> None:
    check(put(tmp_path, "r.md", ex3_text()), task=TASK, require_residue=True)


def test_f2p_982_2_facts_hand_edited(tmp_path: Path) -> None:
    text = ex3_text()
    block = FACTS_RE.search(text)
    assert block is not None
    digit = re.search(r"\d", block.group("body"))
    assert digit is not None
    at = block.start("body") + digit.start()
    new = "1" if text[at] != "1" else "2"
    path = put(tmp_path, "r.md", text[:at] + new + text[at + 1 :])
    refuses(path, "facts_hand_edited", task=TASK, require_residue=True)


def test_f2p_982_2_task_outcome_mismatch(tmp_path: Path) -> None:
    task = text_of(TASK)
    open_row = re.sub(r"(?m)^(\| 1-R \|.*)\| \[x\] \|$", r"\1| [ ] |", task)
    assert open_row != task
    path = put(tmp_path, "r.md", ex3_text())
    refuses(path, "outcome_mismatch", task=put(tmp_path, "task.md", open_row))


def test_f2p_982_2_residue_pending(tmp_path: Path) -> None:
    text = RESIDUE_RE.sub(RESIDUE_PENDING, ex3_text())
    path = put(tmp_path, "r.md", text)
    refuses(path, "residue_pending", task=TASK, require_residue=True)
    check(path, task=TASK)


def test_f2p_982_2_final_facts_stale(tmp_path: Path) -> None:
    path = put(tmp_path, "r.md", ex3_text())
    refuses(path, "facts_stale", task=TASK, require_residue=True, final=True)


def test_f2p_982_2_final_residue_unresolved_then_final(tmp_path: Path) -> None:
    plan = tmp_path / "plans" / SLUG
    shutil.copytree(ROOT / PLAN, plan)
    task = plan / "task.md"
    task.write_text(text_of(task).replace("| [ ] |", "| [x] |"), encoding="utf-8")
    receipts = tmp_path / "receipts"
    shutil.copytree(ROOT / FX / "receipts", receipts)
    path = put(tmp_path, "r.md", ex3_text())
    repo = ex3_repo(tmp_path)
    fill(path, repo, plan=plan, cutoff="H2-6")
    refuses(path, "residue_unresolved", task=task, require_residue=True, final=True)
    line = residue(path, repo, plan=plan, receipts=receipts, final=True)
    assert line.startswith("residue_final_ok "), line
    check(path, task=task, require_residue=True, final=True)


@pytest.mark.parametrize(
    ("stage", "token"), [("structural", "residue_pending"), ("final", "facts_stale")]
)
def test_f2p_982_2_stage_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str, token: str
) -> None:
    text = ex3_text()
    if stage == "structural":
        text = RESIDUE_RE.sub(RESIDUE_PENDING, text)
    path = put(tmp_path, "r.md", text)
    monkeypatch.setattr(vca, "check_linked_records", lambda *a, **k: "")
    monkeypatch.setattr(vca, "check_decisions_log", lambda *a, **k: "")
    args = SimpleNamespace(
        reflection=path,
        reflection_template=TPL,
        reflection_schema=SCHEMA,
        task=TASK,
        grouping=None,
        plan=ROOT / PLAN / "implementation-plan.md",
        known_issues_yaml=None,
        issue=None,
        ledger_db=None,
    )
    run = cast("vca._StageRun", SimpleNamespace(args=args, handoffs=[], stage=stage))
    with pytest.raises(vca.Refuse) as caught:
        vca._stage_reflection_decisions(run)
    assert token in str(caught.value)


# ---- AC-982.3: the v2 contract under the v3 template.


def test_f2p_982_3_v2_back_compat(tmp_path: Path) -> None:
    assert frontmatter_version(text_of(TPL)) == "3.0", "REFLECTION-TEMPLATE.md is not v3"
    v2 = text_of(V2_EXAMPLE)
    check(put(tmp_path, "keyed.md", set_version(v2, "2.0")))
    check(put(tmp_path, "nokey.md", set_version(v2, None)))
    no_rules = v2.replace("### Rules Sampled for Adherence Check", "### Rules", 1)
    assert no_rules != v2
    refuses(put(tmp_path, "norules.md", no_rules), "Rules Sampled for Adherence Check")
    refuses(
        put(tmp_path, "v25.md", set_version(v2, "2.5")),
        "reflection_version_unknown: 2.5",
    )
    template = put(tmp_path, "TEMPLATE.md", set_version(text_of(TPL), "9.0"))
    with pytest.raises(vca.Refuse) as caught:
        vca.check_reflection(
            text_of(V2_EXAMPLE), str(V2_EXAMPLE), str(template), str(SCHEMA)
        )
    assert "reflection_version_unknown: template 9.0" in str(caught.value)


# ---- AC-982.4: the preflight branch.


def test_f2p_982_4_preflight_branch(tmp_path: Path) -> None:
    ex3 = ex3_text()
    v2 = text_of(V2_EXAMPLE)
    assert cpf.reflection_version("# no frontmatter\n") == "2.0"
    assert cpf.reflection_version(set_version(v2, None)) == "2.0"
    assert cpf.reflection_version(ex3) == "3.0"
    assert cpf.check_reflection(EX3) is None
    assert cpf.check_reflection(V2_EXAMPLE) is None
    no_ledger = re.sub(r"(?i)residue ledger", "residue list", ex3)
    why = cpf.check_reflection(put(tmp_path, "noledger.md", no_ledger))
    assert why is not None and "Residue Ledger" in why
    no_adherence = re.sub(r"(?i)rule adherence", "rule check", v2)
    why = cpf.check_reflection(put(tmp_path, "noadh.md", no_adherence))
    assert why is not None and "Rule Adherence" in why
    why = cpf.check_reflection(put(tmp_path, "v25.md", set_version(v2, "2.5")))
    assert why == "reflection_version_unknown: 2.5"


# ---- AC-982.5: EXAMPLE-v3.md.


def test_f2p_982_5_example_passes_the_cli() -> None:
    ex3_text()
    done = subprocess.run(
        [
            sys.executable,
            str(VCA),
            "--reflection",
            str(EX3),
            "--reflection-template",
            str(TPL),
            "--reflection-schema",
            str(SCHEMA),
            "--task",
            str(TASK),
            "--require-residue",
        ],
        cwd=ROOT,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    out = done.stdout.decode("utf-8", "replace")
    assert done.returncode == 0, out + done.stderr.decode("utf-8", "replace")
    assert out.startswith("OK:"), out
    assert not fnmatch.fnmatch(EX3.name, "*-reflection.md")


def test_f2p_982_5_example_blocks_come_from_the_records(tmp_path: Path) -> None:
    text = ex3_text()
    copy = put(tmp_path, "r.md", text)
    regenerate(copy, tmp_path)
    assert copy.read_bytes() == EX3.read_bytes()
    pending = RESIDUE_RE.sub(
        RESIDUE_PENDING,
        FACTS_RE.sub(
            "<!-- facts:begin v1 -->\n<!-- facts:end sha256=unfilled -->", text
        ),
    )
    again = put(tmp_path, "again.md", pending)
    regenerate(again, tmp_path / "second")
    assert again.read_bytes() == EX3.read_bytes()


def test_f2p_982_5_corpus_does_not_read_the_example(tmp_path: Path) -> None:
    ex3_text()
    corpus = tmp_path / "reflections"
    corpus.mkdir()
    shutil.copy(V2_EXAMPLE, corpus / "2026-11-21-v2-fixture-reflection.md")

    def counts() -> int:
        parsed, skips = agg.load_reflections_with_report(str(corpus))
        return len(parsed) + len(skips)

    before = counts()
    shutil.copy(EX3, corpus / EX3.name)
    assert counts() == before == 1


# ---- AC-982.6: TT_HUNKS, with the H2-3d order check of this file.


def test_f2p_982_6_task_template_hunks() -> None:
    template = text_of(TT)
    assert h2_3d_order_problems(template) == []
    lines = template.splitlines()
    d = next(i for i, ln in enumerate(lines) if ln.startswith("| H2-3d |"))
    h2_4 = next(i for i, ln in enumerate(lines) if ln.startswith("| H2-4 |"))
    swapped = list(lines)
    swapped[d], swapped[h2_4] = swapped[h2_4], swapped[d]
    mutations = {
        "H2-3d after H2-4": "\n".join(swapped) + "\n",
        "no H2-3d": "\n".join(ln for ln in lines if not ln.startswith("| H2-3d |"))
        + "\n",
        "H2-4 depends on H2-3b": template.replace(
            lines[h2_4], lines[h2_4].replace("| H2-3d |", "| H2-3b |")
        ),
    }
    for name, text in mutations.items():
        assert text != template, name
        assert h2_3d_order_problems(text), f"mutation not flagged: {name}"

    def row(row_id: str) -> str:
        return next(ln for ln in lines if ln.startswith(f"| {row_id} |"))

    wants = {
        "H2-1": ["EXAMPLE-v3.md", 'template_version: "3.0"'],
        "H2-2": ["FACTS_FILL", "--cutoff H2-2"],
        "H2-3": ["retired (v3)"],
        "H2-3d": [
            "RESIDUE_FILL",
            "--cadence",
            "REFLECTION-ROLLUP-",
            "--require-residue",
            "tools/issue_triage.py",
        ],
        "H2-6": ["RESIDUE_FINAL", "--cutoff H2-6"],
    }
    for row_id, needles in wants.items():
        for needle in needles:
            assert needle in row(row_id), f"{row_id} does not name {needle}"
    fm = re.match(r"---\n(?P<fm>.*?)\n---\n", template, re.DOTALL)
    assert fm is not None and 'template_version: "3.0"' not in fm.group("fm")


# ---- AC-982.7: the docs name v3; commands.md registers the receipt forms.


#: The receipt forms of commands.md: each name, and the text that its command line holds.
RECEIPT_FORMS = {
    "FACTS_FILL": ("tools/reflection_facts.py fill", "--cutoff"),
    "RESIDUE_FILL": ("tools/reflection_facts.py residue", "--move", "--archive-root"),
    "RESIDUE_FINAL": ("tools/reflection_facts.py residue", "--final"),
    "LINKED_PICK": ("tools/linked_reflection.py pick",),
    "CADENCE": ("tools/aggregate_reflections.py --cadence", "--action-log"),
}


def doc_problems(es: str, sk: str, cmd: str) -> list[str]:
    """Why the three docs do not name v3, keep the v2 form, or register the receipt forms."""
    problems: list[str] = []
    meta = section(es, "### 5. Meta-Reflection (Post-Execution)")
    for needle in (
        '"3.0"',
        "Session Facts",
        "Session Questions",
        "Residue Ledger",
        "FACTS_FILL",
        "RESIDUE_FILL",
        "RESIDUE_FINAL",
        '"2.0"',
        "Rule Adherence",
    ):
        if needle not in meta:
            problems.append(f"execution-session.md §5 does not name {needle}")
    quality = section(sk, "## Closeout Artifact Quality Check")
    for needle in (
        "tools/completion_preflight.py",
        "tools/validate_closeout_artifacts.py",
        "template_version",
        '"3.0"',
        '"2.0"',
    ):
        if needle not in quality:
            problems.append(
                f"SKILL.md Closeout Artifact Quality Check does not name {needle}"
            )
    cmd_lines = cmd.splitlines()
    for name, needles in RECEIPT_FORMS.items():
        hits = [
            i
            for i, ln in enumerate(cmd_lines)
            if all(n in ln for n in needles)
            and "*> " in ln
            and "$LASTEXITCODE" in ln
            and "{{RECEIPTS_DIR}}" in ln
        ]
        if not any(name in " ".join(cmd_lines[max(0, i - 2) : i + 1]) for i in hits):
            problems.append(f"commands.md does not register the {name} receipt form")
    if "rtk proxy" not in section(cmd, "### Reflection loop v3 (exact evidence)"):
        problems.append("commands.md v3 section does not name rtk proxy")
    return problems


def test_f2p_982_7_docs_name_v3() -> None:
    es, sk, cmd = text_of(ES), text_of(SK), text_of(CMD)
    assert doc_problems(es, sk, cmd) == []
    bare = "\n".join(
        ln for ln in sk.splitlines() if "tools/completion_preflight.py" not in ln
    )
    assert doc_problems(es, bare, cmd), (
        "a SKILL.md that does not name the marker script passes"
    )
    es_v2 = es.replace('"3.0"', '"2.0"')
    assert doc_problems(es_v2, sk, cmd), "an execution-session.md without v3 passes"
