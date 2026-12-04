"""MEU-983: the CADENCE mode of the aggregator, the Lessons section, the section-id aliases
and the closeout caller (AC-983.1 to AC-983.5).

The corpora are built in a temporary folder from the fixtures under
``tools/tests/reflection_loop_v3_fixtures/cadence/``. Each CADENCE run is a real CLI run of
``tools/aggregate_reflections.py`` with explicit ``--input``, ``--registry``, ``--output``
and ``--action-log`` paths.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import tools.aggregate_reflections as agg

ROOT = Path(__file__).resolve().parents[2]
AGG = ROOT / "tools" / "aggregate_reflections.py"
FX = ROOT / "tools" / "tests" / "reflection_loop_v3_fixtures" / "cadence"
REGISTRY = FX / "registry.yaml"
TT = ROOT / "templates" / "TASK-TEMPLATE.md"
SMR = ROOT / ".agent" / "workflows" / "session-meta-review.md"

#: The aliases that AC-983.4 adds: each drifted id of the live audit with one target.
#: The targets are section ids of the tool's own alias vocabulary; the test registry
#: of ``alias_registry`` lists them, because a framework registry can name others.
NEW_ALIASES = {
    "agents-communication-policy": "communication_policy",
    "agents-execution-contract": "execution_contract",
    "agents-operating-model": "operating_model",
    "agents-planning-contract": "planning_contract",
    "agents-session-discipline": "session_discipline",
    "execution-contract-self-review-prohibition": "execution_contract",
    "pre-handoff-self-review": "pre_handoff_self_review_mandatory",
    "priority-0": "priority_0_system_constraints_non_negotiable",
    "priority-0-system-constraints": "priority_0_system_constraints_non_negotiable",
    "priority_0_system_constraints": "priority_0_system_constraints_non_negotiable",
}

THIN_SECTION = "  - { id: thin_rule, cited: false, influence: 0 }"


# ---- Helpers.


def write_corpus(
    folder: Path,
    count: int,
    *,
    date: str = "2026-11-20",
    start: int = 0,
    rare_cited: bool = False,
    thin: bool = True,
) -> list[str]:
    """Write COUNT reflections to FOLDER from the corpus template; return their names.

    Each reflection lists ``core_rule`` (cited) and ``rare_rule`` (cited when RARE_CITED).
    The first one also lists ``thin_rule`` when THIN, so ``thin_rule`` stays below the
    sample floor (INSUFFICIENT_DATA).
    """
    template = (FX / "corpus-reflection.md.tmpl").read_text(encoding="utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for i in range(start, start + count):
        name = f"{date}-fixture-{i:02d}-reflection.md"
        extra = THIN_SECTION if (thin and i == start) else ""
        text = (
            template.replace("@DATE@", date)
            .replace("@N@", f"{i:02d}")
            .replace("@RARE_CITED@", "true" if rare_cited else "false")
            .replace("@EXTRA@\n", extra + "\n" if extra else "")
        )
        (folder / name).write_bytes(text.encode("utf-8"))
        names.append(name)
    return names


def cadence(
    reflections: Path, reports: Path, log: Path, *extra: str
) -> tuple[int, list[str]]:
    """Run CADENCE; return the exit code and the stdout lines."""
    proc = subprocess.run(
        [
            sys.executable,
            str(AGG),
            "--cadence",
            "--input",
            str(reflections),
            "--registry",
            str(REGISTRY),
            "--output",
            str(reports),
            "--action-log",
            str(log),
            "--min-section-sample",
            "3",
            *extra,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        check=False,
    )
    return proc.returncode, [ln for ln in proc.stdout.splitlines() if ln.strip()]


def token_line(lines: list[str], token: str) -> str:
    """The one stdout line that starts with TOKEN."""
    hits = [ln for ln in lines if ln.startswith(token)]
    assert len(hits) == 1, (token, lines)
    return hits[0]


def reports_in(folder: Path) -> list[Path]:
    return sorted(folder.glob("coverage_*.md")) if folder.exists() else []


def log_rows(log: Path) -> list[str]:
    """The data rows of the action log (no header and no separator row)."""
    if not log.exists():
        return []
    rows = [
        ln
        for ln in log.read_text(encoding="utf-8").splitlines()
        if ln.startswith("| 2")
    ]
    return rows


def corpus_names(report: Path) -> list[str]:
    """The file names of the ``## Corpus`` list of REPORT."""
    lines = report.read_text(encoding="utf-8").splitlines()
    start = lines.index("## Corpus") + 1
    names: list[str] = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        m = re.match(r"^\s+- `([^`]+-reflection\.md)`$", line)
        if m:
            names.append(m.group(1))
    return names


def h2_3d_problems(tt_text: str) -> list[str]:
    """Why the H2-3d row of a TASK-TEMPLATE text does not run CADENCE after RESIDUE_FILL."""
    rows = [ln for ln in tt_text.splitlines() if ln.startswith("| H2-3d |")]
    if len(rows) != 1:
        return ["h2_3d_row_missing"]
    row = rows[0]
    problems: list[str] = []
    if "--cadence" not in row:
        problems.append("no_cadence")
    elif "RESIDUE_FILL" not in row or row.index("RESIDUE_FILL") > row.index(
        "--cadence"
    ):
        problems.append("cadence_before_residue")
    if "REFLECTION-ROLLUP-" not in row:
        problems.append("no_rollup_ki")
    return problems


def step6(smr_text: str) -> str:
    """The text of Step 6 of the meta-review workflow, up to the next ``## `` heading."""
    lines = smr_text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## Step 6:"))
    out: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        out.append(line)
    return "\n".join(out)


# ---- AC-983.1: below CADENCE_MIN, nothing is written; the corpus list counts new files.


def test_f2p_983_1_not_due_writes_nothing(tmp_path: Path) -> None:
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    log = tmp_path / "reports" / "action-log.md"
    write_corpus(reflections, 4)
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    assert token_line(lines, "cadence_not_due") == "cadence_not_due new=4"
    assert reports_in(reports) == []
    assert not log.exists()


def test_f2p_983_1_same_day_files_are_new(tmp_path: Path) -> None:
    """Five files dated on the day of the last report, absent from its list, give new=5."""
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    reports.mkdir()
    log = reports / "action-log.md"
    shutil.copyfile(FX / "coverage-listed.md", reports / "coverage_20261112_090000.md")
    write_corpus(reflections, 1, date="2026-11-01", thin=False, rare_cited=True)
    (reflections / "2026-11-01-fixture-00-reflection.md").rename(
        reflections / "2026-11-01-old-a-reflection.md"
    )
    write_corpus(reflections, 1, date="2026-11-02", thin=False, rare_cited=True)
    (reflections / "2026-11-02-fixture-00-reflection.md").rename(
        reflections / "2026-11-02-old-b-reflection.md"
    )
    write_corpus(reflections, 5, date="2026-11-12", rare_cited=True, thin=False)
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    line = token_line(lines, "cadence_report")
    assert " new=5 " in line + " ", line
    assert not any(ln.startswith("cadence_not_due") for ln in lines)


def test_f2p_983_1_old_report_uses_the_date(tmp_path: Path) -> None:
    """A report with no corpus list: a new file has a frontmatter date on or after its day."""
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    reports.mkdir()
    log = reports / "action-log.md"
    shutil.copyfile(FX / "coverage-no-list.md", reports / "coverage_20261110_000000.md")
    write_corpus(reflections, 3, date="2026-11-09")
    write_corpus(reflections, 3, date="2026-11-10", start=10, thin=False)
    write_corpus(reflections, 1, date="2026-11-11", start=20, thin=False)
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    assert token_line(lines, "cadence_not_due") == "cadence_not_due new=4"
    assert len(reports_in(reports)) == 1


# ---- AC-983.2: at or above CADENCE_MIN, the report pair, its list and the action-log rows.


def test_f2p_983_2_report_list_and_deferred_rows(tmp_path: Path) -> None:
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    log = reports / "action-log.md"
    names = write_corpus(reflections, 6)
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    line = token_line(lines, "cadence_report")
    written = reports_in(reports)
    assert len(written) == 1
    md = written[0]
    assert md.with_suffix(".json").is_file()
    assert line == f"cadence_report {md.as_posix()} new=6 recommendations=1"
    assert not any(ln.startswith("cadence_overdue") for ln in lines)
    assert corpus_names(md) == sorted(names)
    rollup = "REFLECTION-ROLLUP-" + datetime.now().strftime("%Y%m%d")
    rows = log_rows(log)
    assert len(rows) == 1, rows
    cells = [c.strip() for c in rows[0].strip("|").split("|")]
    assert cells[1:5] == [md.name, "PRUNING_CANDIDATE", "rare_rule", "deferred"], cells
    assert rollup in cells[5]
    assert not any("INSUFFICIENT_DATA" in row for row in rows), rows
    result = json.loads(md.with_suffix(".json").read_text(encoding="utf-8"))
    actions = {c["id"]: c["action"] for c in result["candidates"]}
    assert actions.get("thin_rule") == "INSUFFICIENT_DATA"
    # The list of the new report makes the next run count no file as new.
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    assert token_line(lines, "cadence_not_due") == "cadence_not_due new=0"
    assert len(reports_in(reports)) == 1
    assert len(log_rows(log)) == 1


def test_f2p_983_2_overdue_above_cap(tmp_path: Path) -> None:
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    log = reports / "action-log.md"
    write_corpus(reflections, 11)
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    assert " new=11 " in token_line(lines, "cadence_report") + " "
    assert token_line(lines, "cadence_overdue").startswith("cadence_overdue")


def test_f2p_983_2_no_recommendation_no_row(tmp_path: Path) -> None:
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    log = reports / "action-log.md"
    write_corpus(reflections, 5, rare_cited=True, thin=False)
    code, lines = cadence(reflections, reports, log)
    assert code == 0, lines
    assert token_line(lines, "cadence_report").endswith(" new=5 recommendations=0")
    assert len(reports_in(reports)) == 1
    assert log_rows(log) == []


def test_f2p_983_2_write_failure_exits_1(tmp_path: Path) -> None:
    reflections = tmp_path / "reflections"
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder\n", encoding="utf-8")
    log = tmp_path / "action-log.md"
    write_corpus(reflections, 6)
    code, lines = cadence(reflections, blocked, log)
    assert code == 1, lines
    assert not any(ln.startswith("cadence_report") for ln in lines)
    assert log_rows(log) == []


# ---- AC-983.3: the Lessons section.


def test_f2p_983_3_lessons_section(tmp_path: Path) -> None:
    reflections = tmp_path / "reflections"
    reports = tmp_path / "reports"
    shutil.copytree(FX / "lessons", reflections)
    result = agg.run_analysis(str(reflections), str(REGISTRY), str(reports))
    assert result is not None
    lessons = result["lessons"]
    alpha = "2026-11-20-alpha-reflection.md"
    beta = "2026-11-19-beta-reflection.md"
    assert lessons["rules"] == 4
    assert lessons["by_destination"] == {"AGENTS.md": 1, "skill closeout-check": 1}
    assert lessons["none"] == [f"{alpha}#RULE-2"]
    assert lessons["no_destination"] == [f"{beta}#RULE-1"]
    assert f"{alpha}#RULE-1" not in lessons["no_destination"]
    assert lessons["supersedes"] == [[f"{alpha}#RULE-3", f"{beta}#RULE-1"]]
    md = reports_in(reports)[0].read_text(encoding="utf-8")
    assert "## Lessons" in md
    assert "| `AGENTS.md` | 1 |" in md
    assert f"`{alpha}#RULE-2`" in md
    assert f"`{alpha}#RULE-3` supersedes `{beta}#RULE-1`" in md
    assert "No destination: 1" in md


# ---- AC-983.4: aliases only for a drifted id with one target.


def alias_registry(tmp_path: Path) -> Path:
    """A registry that lists each target of NEW_ALIASES once."""
    lines = ["sections:"]
    for target in sorted(set(NEW_ALIASES.values())):
        lines += [
            f"  - section_id: {target}",
            "    priority: P1",
            "    safety: false",
            "    auto_prune: false",
        ]
    path = tmp_path / "registry.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_f2p_983_4_new_aliases_have_one_target(tmp_path: Path) -> None:
    live = agg.load_registry(str(alias_registry(tmp_path)))
    assert set(live["sections"]) == set(NEW_ALIASES.values())
    for sid, target in NEW_ALIASES.items():
        assert agg.normalize_section_id(sid, live) == (target, "aliased"), sid
        assert agg.drift_targets(sid, live) == [target], sid


def test_f2p_983_4_two_targets_stay_unknown() -> None:
    registry = agg.load_registry(str(REGISTRY))
    assert agg.drift_targets("gate", registry) == ["gate_alpha", "gate_alpha_strict"]
    assert agg.normalize_section_id("gate", registry) == ("gate", "unknown")
    refs = [{"sections": [{"id": "gate", "cited": True, "influence": 1}]}]
    audit = agg.audit_section_ids(refs, registry)
    assert audit["unknown"] == {"gate": 1}
    assert audit["targets"] == {"gate": ["gate_alpha", "gate_alpha_strict"]}


# ---- AC-983.5: the closeout caller.


def test_f2p_983_5_h2_3d_runs_cadence_and_step6_names_it(tmp_path: Path) -> None:
    tt = TT.read_text(encoding="utf-8")
    assert h2_3d_problems(tt) == []
    lines = tt.splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.startswith("| H2-3d |"))
    lines[i] = lines[i].replace("--cadence", "")
    mutated = tmp_path / "TASK-TEMPLATE.md"
    mutated.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert "no_cadence" in h2_3d_problems(mutated.read_text(encoding="utf-8"))
    text = step6(SMR.read_text(encoding="utf-8"))
    assert "H2-3d" in text
    # The framework command spans lines with PowerShell backtick continuations.
    joined = re.sub(r" `\n\s*", " ", text)
    calls = [
        ln
        for ln in joined.splitlines()
        if "tools/aggregate_reflections.py --cadence" in ln
    ]
    assert len(calls) == 1, calls
    assert "--action-log .agent/reports/action-log.md" in calls[0]
    assert "--input docs/execution/reflections" in calls[0]
