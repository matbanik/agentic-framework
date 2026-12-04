"""Text tests of the orchestrate workflow, the Campaign mode role section and the campaign skill.

Each test reads one of the four text files of this package and a mutated copy of it in
``tmp_path``: the real file must pass its check, and the mutated copy must fail it. Before the
port each test fails at its plain check that the file or the section is there. The tests read
only these four files:

- ``.agent/workflows/orchestrate.md``
- ``.agent/workflows/README.md``
- ``.agent/roles/orchestrator.md``
- ``.agent/skills/campaign-orchestration/SKILL.md``

Do not skip, only, or early-return (G36).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".agent" / "workflows" / "orchestrate.md"
README = ROOT / ".agent" / "workflows" / "README.md"
ROLE = ROOT / ".agent" / "roles" / "orchestrator.md"
SKILL = ROOT / ".agent" / "skills" / "campaign-orchestration" / "SKILL.md"

#: Each workflow verb and its one ``orch.py`` engine verb.
WORKFLOW_MOVES = {
    "start": "campaign-start",
    "status": "status",
    "digest": "digest",
    "review": "review",
    "pause": "pause",
    "resume": "resume",
    "stop": "campaign-stop",
}
VERBS_HEADING = "## Verbs"
ROW_RE = re.compile(r"^\|\s*`([a-z-]+)`\s*\|\s*`([a-z-]+)`\s*\|")
WORKFLOW_REF = "`.agent/workflows/orchestrate.md`"
COMMAND_CELL = "`orchestrate`"
#: The approval rule of the role (Must Do item 7).
APPROVAL_RULE = (
    "7. Require explicit human approval before merge, release, or deploy actions."
)
MUST_DO_HEADING = "## Must Do"
CAMPAIGN_HEADING = "## Campaign mode"
VERDICT_RE = re.compile(r"never authors an `approved` verdict", re.IGNORECASE)
#: One heading for each of the five topics of the skill.
SKILL_HEADINGS = (
    "## Write a charter",
    "## Read the digest",
    "## Answer rulings",
    "## Read the end states",
    "## Recover a stopped campaign",
)
SKILL_NAME = "campaign-orchestration"


# --- checks ---------------------------------------------------------------------------------


def _read(path: Path) -> str:
    """The text of a file; a plain check first, so an absent file fails with its name."""
    assert path.is_file(), f"{path.relative_to(ROOT).as_posix()} is absent"
    return path.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str | None:
    """The lines under ``heading`` up to the next heading of the same level, or None."""
    lines = text.splitlines()
    level = heading.split(" ", 1)[0] + " "
    for start, line in enumerate(lines):
        if line.strip() == heading:
            body: list[str] = []
            for nxt in lines[start + 1 :]:
                if nxt.startswith(level):
                    break
                body.append(nxt)
            return "\n".join(body)
    return None


def workflow_moves(text: str) -> tuple[dict[str, str], list[str]]:
    """The verb table of the workflow: the map and each problem of it."""
    problems: list[str] = []
    table = _section(text, VERBS_HEADING)
    if table is None:
        return {}, ["no_verbs_section"]
    moves: dict[str, str] = {}
    for line in table.splitlines():
        match = ROW_RE.match(line.strip())
        if match is None:
            continue
        verb, target = match.group(1), match.group(2)
        if verb in moves:
            problems.append(f"verb_twice:{verb}")
        moves[verb] = target
    if moves != WORKFLOW_MOVES:
        problems.append(f"moves_differ:{sorted(moves.items())}")
    return moves, problems


def readme_problems(text: str) -> list[str]:
    """The README has one row for the workflow, with its command name."""
    rows = [
        line
        for line in text.splitlines()
        if line.startswith("|") and WORKFLOW_REF in line
    ]
    if len(rows) != 1:
        return [f"readme_rows:{len(rows)}"]
    cells = [cell.strip() for cell in rows[0].strip().strip("|").split("|")]
    if not cells or cells[0] != COMMAND_CELL:
        return ["readme_no_command"]
    return []


def role_problems(text: str) -> list[str]:
    """Must Do keeps the approval rule, and Campaign mode cites it with the verdict rule."""
    problems: list[str] = []
    must_do = _section(text, MUST_DO_HEADING)
    if must_do is None or must_do.splitlines().count(APPROVAL_RULE) != 1:
        problems.append("approval_rule_moved")
    section = _section(text, CAMPAIGN_HEADING)
    if section is None:
        return [*problems, "no_campaign_mode"]
    flat = " ".join(section.split())
    if "Must Do item 7" not in flat:
        problems.append("section_no_approval_rule")
    if VERDICT_RE.search(flat) is None:
        problems.append("section_no_verdict_rule")
    return problems


def skill_problems(text: str) -> list[str]:
    """The skill names itself and has one heading for each topic."""
    problems: list[str] = []
    head = text.split("---", 2)
    if len(head) < 3 or not text.startswith("---"):
        return ["no_frontmatter"]
    front = head[1]
    if f"name: {SKILL_NAME}" not in front.splitlines():
        problems.append("skill_name")
    if not any(
        line.startswith("description: ") and len(line) > 20
        for line in front.splitlines()
    ):
        problems.append("skill_description")
    found = [line.strip() for line in text.splitlines() if line.startswith("## ")]
    for heading in SKILL_HEADINGS:
        count = found.count(heading)
        if count != 1:
            problems.append(f"heading:{heading}:{count}")
    return problems


def _mutate(tmp_path: Path, name: str, text: str, old: str, new: str) -> str:
    """Write a copy of ``text`` with ``old`` replaced in ``tmp_path``; return the copy text."""
    assert old in text, f"the mutation anchor is absent: {old!r}"
    path = tmp_path / name
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path.read_text(encoding="utf-8")


# --- the workflow verbs -----------------------------------------------------------------------


def test_workflow_verbs_map_to_one_engine_verb_each(tmp_path: Path) -> None:
    """The verb table equals ``WORKFLOW_MOVES``; a copy that renames a verb fails."""
    text = _read(WORKFLOW)
    moves, problems = workflow_moves(text)
    assert problems == []
    assert moves == WORKFLOW_MOVES
    bad = _mutate(tmp_path, "orchestrate.md", text, "| `stop` |", "| `halt` |")
    _moves, bad_problems = workflow_moves(bad)
    assert any(p.startswith("moves_differ") for p in bad_problems)


def test_workflow_verb_twice_fails(tmp_path: Path) -> None:
    """A copy with one verb row two times fails."""
    text = _read(WORKFLOW)
    row = next(ln for ln in text.splitlines() if ln.startswith("| `pause` |"))
    bad = _mutate(tmp_path, "orchestrate.md", text, row + "\n", row + "\n" + row + "\n")
    _moves, bad_problems = workflow_moves(bad)
    assert "verb_twice:pause" in bad_problems


def test_readme_row_names_the_workflow(tmp_path: Path) -> None:
    """The README has one row for the workflow; a copy with no row fails."""
    _read(WORKFLOW)
    text = _read(README)
    assert readme_problems(text) == []
    row = next(ln for ln in text.splitlines() if WORKFLOW_REF in ln)
    bad = _mutate(tmp_path, "README.md", text, row + "\n", "")
    assert "readme_rows:0" in readme_problems(bad)


# --- the role section -------------------------------------------------------------------------


def test_campaign_mode_keeps_the_approval_rule(tmp_path: Path) -> None:
    """Must Do keeps item 7 and Campaign mode cites it; a copy with no item 7 fails."""
    text = _read(ROLE)
    assert _section(text, CAMPAIGN_HEADING) is not None, "no Campaign mode section"
    assert role_problems(text) == []
    bad = _mutate(tmp_path, "orchestrator.md", text, APPROVAL_RULE + "\n", "")
    assert "approval_rule_moved" in role_problems(bad)


def test_campaign_mode_has_the_verdict_rule(tmp_path: Path) -> None:
    """The section says the role never authors an ``approved`` verdict; a copy without fails."""
    text = _read(ROLE)
    section = _section(text, CAMPAIGN_HEADING)
    assert section is not None, "no Campaign mode section"
    assert VERDICT_RE.search(" ".join(section.split())) is not None
    flat_text = re.sub(
        r"never\s+authors\s+an\s+`approved`\s+verdict",
        "may write a verdict",
        text,
        flags=re.IGNORECASE,
    )
    path = tmp_path / "orchestrator.md"
    path.write_text(flat_text, encoding="utf-8")
    assert "section_no_verdict_rule" in role_problems(path.read_text(encoding="utf-8"))


# --- the skill ----------------------------------------------------------------------------------


@pytest.mark.parametrize("heading", SKILL_HEADINGS)
def test_skill_has_one_heading_for_each_topic(tmp_path: Path, heading: str) -> None:
    """The skill has the five topic headings; a copy with one heading gone fails."""
    text = _read(SKILL)
    assert skill_problems(text) == []
    bad = _mutate(tmp_path, "SKILL.md", text, heading + "\n", "### Other\n")
    assert f"heading:{heading}:0" in skill_problems(bad)


def test_skill_frontmatter_names_the_skill(tmp_path: Path) -> None:
    """The frontmatter names the skill; a copy with another name fails."""
    text = _read(SKILL)
    bad = _mutate(tmp_path, "SKILL.md", text, f"name: {SKILL_NAME}\n", "name: other\n")
    assert "skill_name" in skill_problems(bad)
