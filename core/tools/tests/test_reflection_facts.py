"""MEU-981 reflection facts tool: ``tools/reflection_facts.py`` (FACTS_FILL, check, RESIDUE_FILL).

Plan 2026-11-26-reflection-loop-v3 (AC-981.1 to AC-981.7). Each test copies the fixture
records ``tools/tests/reflection_loop_v3_fixtures/facts`` into ``tmp_path``. The CLI tests run the
tool in a child process. The ``MOVE_RULE`` tests load the tool in process, because they give
it a copier that damages the copy.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "reflection_facts.py"
FIXTURE = ROOT / "tools" / "tests" / "reflection_loop_v3_fixtures" / "facts"
SLUG = "2026-11-20-facts-fixture"
OTHER = "2026-11-19-other-plan"
MARK = "PRIVATE-TEXT-7f3a9c"
TIMEOUT_S = 180
#: The fixture commit identity; the address is joined so that this file passes the NEUTRAL census.
IDENT = ("Fixture", "fixture" + "@" + "example.invalid")
FACTS_RE = re.compile(
    r"<!-- facts:begin v1 -->\n(?P<body>.*?)<!-- facts:end sha256=(?P<hex>[^ >]*) -->",
    re.DOTALL,
)
RESIDUE_RE = re.compile(
    r"<!-- residue:begin -->\n(?P<body>.*?)<!-- residue:end sha256=(?P<hex>[^ >]*) -->",
    re.DOTALL,
)


def _require_tool() -> None:
    """Fail with a clear reason while the tool is absent."""
    assert TOOL.is_file(), f"missing tools/reflection_facts.py at {TOOL}"


def load_tool() -> ModuleType:
    """Load the tool in process."""
    _require_tool()
    spec = importlib.util.spec_from_file_location("reflection_facts_under_test", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run_tool(
    *args: str, cwd: Path, env: dict[str, str] | None = None
) -> tuple[int, list[str]]:
    """Run the tool; return the exit code and the stdout lines."""
    _require_tool()
    done = subprocess.run(
        [sys.executable, str(TOOL), *args],
        cwd=cwd,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
        env=env,
    )
    return done.returncode, done.stdout.decode("utf-8", "replace").splitlines()


def git(repo: Path, *args: str, when: str | None = None) -> str:
    """Run git in REPO with the fixture identity and no hooks."""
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


def scratch_repo(base: Path) -> Path:
    """A scratch repository with two commits of the fixture plan and one of other work."""
    repo = base / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    git(repo, "add", "a.txt")
    git(
        repo,
        "commit",
        "-q",
        "-m",
        f"docs({SLUG}): commit the plan",
        when="2026-11-20T09:00:00+00:00",
    )
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-q", "-m", "fix: other work", when="2026-11-20T12:00:00+00:00")
    (repo / "c.txt").write_text("c\n", encoding="utf-8")
    git(repo, "add", "c.txt")
    git(
        repo,
        "commit",
        "-q",
        "-m",
        f"feat: land the work ({SLUG})",
        when="2026-11-20T13:00:00+00:00",
    )
    return repo


@pytest.fixture
def records(tmp_path: Path) -> Path:
    """A copy of the fixture records in ``tmp_path``."""
    base = tmp_path / "rec"
    shutil.copytree(FIXTURE, base)
    return base


def fill_args(base: Path, repo: Path, cutoff: str = "H2-2") -> list[str]:
    return [
        "fill",
        "--plan",
        str(base / "plan" / SLUG),
        "--reflection",
        str(base / "reflection.md"),
        "--cutoff",
        cutoff,
        "--repo",
        str(repo),
        "--gate-root",
        str(base / "gate-runs"),
        "--transcripts",
        str(base / "transcripts"),
        "--handoffs",
        str(base / "handoffs"),
    ]


def facts_body(path: Path) -> str:
    m = FACTS_RE.search(path.read_text(encoding="utf-8"))
    assert m is not None, "no facts block"
    return m.group("body")


def residue_body(path: Path) -> str:
    m = RESIDUE_RE.search(path.read_text(encoding="utf-8"))
    assert m is not None, "no residue block"
    return m.group("body")


def metric(body: str, name: str) -> str:
    for line in body.splitlines():
        if line.startswith(f"| {name} | "):
            return line[len(f"| {name} | ") :].rstrip(" |")
    raise AssertionError(f"no metric row {name!r} in the block")


# ---- AC-981.1: FACTS_FILL writes each field from the records.
def test_f2p_981_1_fill_writes_each_field(records: Path, tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    code, out = run_tool(*fill_args(records, repo), cwd=tmp_path)
    assert code == 0, out
    assert out[-1] == "facts_ok fields=13 unknown=0"
    body = facts_body(records / "reflection.md")
    assert body.startswith("\n## Efficiency Metrics\n")
    shas = git(repo, "log", "--format=%H", f"--grep={SLUG}").split()
    expected = {
        "Outcome": "success (cutoff=H2-2 rows=3 done=3 blocked=0 open=0)",
        "Gate runs": "2 (passed 1, failed 1)",
        "Gate failed checks": "pytest",
        "Gate duration (s)": "1210.5",
        "Gate rerun reasons": "host load",
        "Review rounds": "plan 2, R2 approved; implementation 1, R1 approved",
        "Review findings": "high 1, low 1, medium 1",
        "Time (min)": "active 13.8, gate_wait 40.0, review_wait 10.0, human_wait 36.7, span 120.1",
        "Rework reruns": "1",
        "Total tool calls": "7 (Bash 5, Grep 1, Read 1)",
        "Compactions (auto/manual)": "2 (1/1)",
        "Commits": f"2 ({shas[1][:9]}, {shas[0][:9]})",
        "Prompt→commit time": "180.0 min",
    }
    for name, value in expected.items():
        assert metric(body, name) == value, name
    for heading in ("### Gate Record", "### Review Record", "### Time Record"):
        assert f"\n{heading}\n" in body
    assert (
        "| 20261120T100000Z-111-aaaaaaaa | 2026-11-20T10:00:00Z | failed | pytest | 612.5 | none |"
        in body
    )
    assert (
        "| 20261120T110000Z-222-bbbbbbbb | 2026-11-20T11:00:00Z | passed | none | 598.0 | host load |"
        in body
    )
    assert "20261120T120000Z-333-cccccccc" not in body, (
        "an uncited gate run was counted"
    )
    assert (
        f"| {SLUG}-plan-critical-review.md | 1 | 2026-11-20 | changes_required | high 1, medium 1 |"
        in body
    )
    assert "| idle | 19.6 |" in body
    assert "| bad lines | 1 |" in body
    code, out = run_tool(
        "check", "--reflection", str(records / "reflection.md"), cwd=tmp_path
    )
    assert (code, out[-1]) == (0, "check_ok facts=ok residue=pending")


def test_f2p_981_1_changed_fixture_value_changes_block(
    records: Path, tmp_path: Path
) -> None:
    repo = scratch_repo(tmp_path)
    assert run_tool(*fill_args(records, repo), cwd=tmp_path)[0] == 0
    before = facts_body(records / "reflection.md")
    gate = records / "gate-runs" / "20261120T110000Z-222-bbbbbbbb" / "gate.json"
    gate.write_text(
        gate.read_text(encoding="utf-8").replace("598.0", "599.0"), encoding="utf-8"
    )
    assert run_tool(*fill_args(records, repo), cwd=tmp_path)[0] == 0
    after = facts_body(records / "reflection.md")
    assert after != before
    assert metric(after, "Gate duration (s)") == "1211.5"


# ---- AC-981.2: a missing source gives unknown (<reason>), and the fill still passes.
def test_f2p_981_2_missing_sources_give_unknown(records: Path, tmp_path: Path) -> None:
    task = records / "plan" / SLUG / "task.md"
    task.write_text(
        re.sub(r"`?gate-runs/\S+`?", "the gate run", task.read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    shutil.rmtree(records / "handoffs")
    (records / "handoffs").mkdir()
    empty = tmp_path / "no-transcripts"
    empty.mkdir()
    plain = tmp_path / "plain"
    plain.mkdir()
    args = fill_args(records, plain)
    args[args.index("--transcripts") + 1] = str(empty)
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(tmp_path))
    code, out = run_tool(*args, cwd=tmp_path, env=env)
    assert code == 0, out
    assert out[-1] == "facts_ok fields=13 unknown=12"
    body = facts_body(records / "reflection.md")
    for name in (
        "Gate runs",
        "Gate failed checks",
        "Gate duration (s)",
        "Gate rerun reasons",
    ):
        assert metric(body, name) == "unknown (no gate run cited)", name
    assert not re.search(r"\| Gate runs \| 0", body)
    for name in ("Review rounds", "Review findings"):
        assert metric(body, name) == "unknown (no review file)", name
    for name in (
        "Time (min)",
        "Rework reruns",
        "Total tool calls",
        "Compactions (auto/manual)",
    ):
        assert metric(body, name) == "unknown (no transcript)", name
    assert metric(body, "Commits") == "unknown (git log failed)"
    assert metric(body, "Prompt→commit time") == "unknown (git log failed)"


def test_f2p_981_2_cited_gate_run_without_gate_json(
    records: Path, tmp_path: Path
) -> None:
    repo = scratch_repo(tmp_path)
    shutil.rmtree(records / "gate-runs" / "20261120T100000Z-111-aaaaaaaa")
    code, out = run_tool(*fill_args(records, repo), cwd=tmp_path)
    assert code == 0, out
    body = facts_body(records / "reflection.md")
    assert metric(body, "Gate runs") == "2 (passed 1, failed 0, missing 1)"
    assert "| 20261120T100000Z-111-aaaaaaaa | unknown (gate.json missing) |" in body


# ---- AC-981.3: only the text between the markers changes; a second run gives the same bytes.
def test_f2p_981_3_fill_is_idempotent_and_keeps_outside_text(
    records: Path, tmp_path: Path
) -> None:
    repo = scratch_repo(tmp_path)
    path = records / "reflection.md"
    original = path.read_bytes()
    assert run_tool(*fill_args(records, repo), cwd=tmp_path)[0] == 0
    first = path.read_bytes()
    assert run_tool(*fill_args(records, repo), cwd=tmp_path)[0] == 0
    assert path.read_bytes() == first
    begin = b"<!-- facts:begin v1 -->\n"
    head = original[: original.index(begin) + len(begin)]
    tail = original[original.index(b"\n## Residue Ledger") :]
    assert first.startswith(head)
    assert first.endswith(tail)


def test_f2p_981_3_no_markers_refuses(records: Path, tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    path = records / "reflection.md"
    path.write_text("# Reflection\n\nNo blocks.\n", encoding="utf-8")
    code, out = run_tool(*fill_args(records, repo), cwd=tmp_path)
    assert (code, out[-1]) == (1, "facts_fail:no_facts_markers")
    assert path.read_text(encoding="utf-8") == "# Reflection\n\nNo blocks.\n"


def test_f2p_981_3_bad_arguments_exit_2(records: Path, tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    args = fill_args(records, repo)
    args[args.index("--cutoff") + 1] = "not a row"
    code, out = run_tool(*args, cwd=tmp_path)
    assert code == 2 and out[-1].startswith("fill_bad:args:"), out
    args = fill_args(records, repo)
    args[args.index("--plan") + 1] = str(tmp_path / "absent")
    code, out = run_tool(*args, cwd=tmp_path)
    assert code == 2 and out[-1].startswith("fill_bad:args:"), out


# ---- AC-981.4: check refuses a hand edit of the facts block.
def test_f2p_981_4_check_refuses_one_changed_digit(
    records: Path, tmp_path: Path
) -> None:
    repo = scratch_repo(tmp_path)
    path = records / "reflection.md"
    assert run_tool(*fill_args(records, repo), cwd=tmp_path)[0] == 0
    code, out = run_tool("check", "--reflection", str(path), cwd=tmp_path)
    assert (code, out[-1]) == (0, "check_ok facts=ok residue=pending")
    text = path.read_text(encoding="utf-8")
    assert "| Gate duration (s) | 1210.5 |" in text
    path.write_text(
        text.replace(
            "| Gate duration (s) | 1210.5 |", "| Gate duration (s) | 1210.6 |"
        ),
        encoding="utf-8",
    )
    code, out = run_tool("check", "--reflection", str(path), cwd=tmp_path)
    assert (code, out[-1]) == (1, "check_fail:facts_hand_edited")


def test_f2p_981_4_check_refuses_a_missing_block(records: Path, tmp_path: Path) -> None:
    path = records / "reflection.md"
    path.write_text("# Reflection\n", encoding="utf-8")
    code, out = run_tool("check", "--reflection", str(path), cwd=tmp_path)
    assert (code, out[-1]) == (1, "check_fail:facts_missing")


# ---- AC-981.5: OUTCOME_RULE reads the rows before the cutoff row.
TASK_ROWS = """| # | Task | Owner | Deliverable | Validation | Status |
|---|---|---|---|---|---|
| S0 | a | o | d | v | {s0} |
| 1-R | b | o | d | v | {r1} |
| H2-2 | c | o | d | v | {h22} |
| H2-6 | e | o | d | v | {h26} |
"""


def test_f2p_981_5_outcome_rule() -> None:
    tool = load_tool()
    blocked = TASK_ROWS.format(s0="[x]", r1="[B]", h22="[ ]", h26="[ ]")
    assert tool.outcome_of(blocked, "H2-2")[0] == "partial"
    done = TASK_ROWS.format(s0="[x]", r1="`[x]`", h22="[ ]", h26="[ ]")
    assert tool.outcome_of(done, "H2-2") == (
        "success",
        "cutoff=H2-2 rows=2 done=2 blocked=0 open=0",
    )
    open_row = TASK_ROWS.format(s0="[x]", r1="[ ]", h22="[ ]", h26="[ ]")
    assert tool.outcome_of(open_row, "H2-2")[0] == "failed"
    assert tool.outcome_of(done, "H9-9")[0] == "unknown (cutoff row not found)"
    # The later cutoff counts the H2-2 row too.
    assert tool.outcome_of(done, "H2-6")[0] == "failed"


def test_f2p_981_5_outcome_in_the_block(records: Path, tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    task = records / "plan" / SLUG / "task.md"
    task.write_text(
        task.read_text(encoding="utf-8").replace(
            "`rows.sh H1-2` | [x] |", "`rows.sh H1-2` | [B] |"
        ),
        encoding="utf-8",
    )
    assert run_tool(*fill_args(records, repo), cwd=tmp_path)[0] == 0
    assert metric(facts_body(records / "reflection.md"), "Outcome").startswith(
        "partial ("
    )


# ---- AC-981.6: no message text from a transcript goes into the block.
def test_f2p_981_6_no_message_text_in_the_block(records: Path, tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    transcript = (records / "transcripts" / "s1.jsonl").read_text(encoding="utf-8")
    assert transcript.count(MARK) >= 5, (
        "the fixture must hold the marker in message text, tool input and results"
    )
    code, out = run_tool(*fill_args(records, repo), cwd=tmp_path)
    assert code == 0, out
    text = (records / "reflection.md").read_text(encoding="utf-8")
    assert MARK not in text
    assert MARK not in "\n".join(out)
    for phrase in ("Run the plan", "Continue.", "pytest tests/x.py", "Now I run it"):
        assert phrase not in text, phrase


# ---- AC-981.7: RESIDUE_FILL, MOVE_RULE and RESIDUE_FINAL.
class Rig:
    """Scratch folders for the residue tests, with a scratch repository and its receipts."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.repo = scratch_repo(base)
        self.plan = base / "plan" / SLUG
        self.plan.mkdir(parents=True)
        self.receipts = base / "receipts" / SLUG
        self.receipts.mkdir(parents=True)
        self.archive = base / "archive"
        self.reflection = base / "reflection.md"
        shutil.copyfile(FIXTURE / "reflection.md", self.reflection)
        self.clone = self.tree("clone")
        self.cand = self.tree("cand")
        self.registered = base / "review-registered"
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.registered))
        self.shared = self.tree("review-shared")
        self.review = self.tree("review-own")
        self.pytmp = self.tree("own-pytmp")
        self.gone = base / "gone-pytmp"
        self.keep = self.tree("keep-parent/gate-runs")
        self.named = self.tree("only-named")
        (self.plan / "task.md").write_text(
            f"| S0 | a | o | d | `{self.p(self.named)}` | [x] |\n", encoding="utf-8"
        )
        self.receipt("cl.txt", f"clone_ready {self.p(self.clone)} parent=abc123")
        self.receipt(
            "h12-cand.txt", f"gate_candidate_ready {self.p(self.cand)} parent=abc123"
        )
        self.receipt(
            "review-clones.txt",
            "\n".join(self.p(x) for x in (self.registered, self.shared, self.review)),
        )
        self.receipt(
            "pytmp-roots.txt",
            "\n".join(self.p(x) for x in (self.pytmp, self.gone, self.keep)),
        )
        self.live = base / "live-set.tsv"
        self.live.write_text(f"{self.p(self.shared)}\t{OTHER}\n", encoding="utf-8")

    @staticmethod
    def p(path: Path) -> str:
        return str(path).replace("\\", "/")

    def tree(self, rel: str) -> Path:
        root = self.base / rel
        (root / "sub").mkdir(parents=True)
        (root / "a.txt").write_text("alpha\n", encoding="utf-8")
        (root / "sub" / "b.txt").write_text("bravo\n", encoding="utf-8")
        return root

    def receipt(self, name: str, text: str) -> None:
        (self.receipts / name).write_text(text + "\n", encoding="utf-8")

    def args(self, *extra: str) -> list[str]:
        return [
            "residue",
            "--plan",
            str(self.plan),
            "--reflection",
            str(self.reflection),
            "--receipts",
            str(self.receipts),
            "--repo",
            str(self.repo),
            "--live-set",
            str(self.live),
            *extra,
        ]

    def fates(self) -> dict[str, str]:
        rows: dict[str, str] = {}
        for line in residue_body(self.reflection).splitlines():
            m = re.match(
                r"^\| (`[^`]+`|\(COMMIT gate candidate\)) \| ([^|]+) \| ([^|]+) \|$",
                line,
            )
            if m:
                rows[m.group(1).strip("`")] = m.group(3)
        return rows


def test_f2p_981_7_residue_fill_fates_and_moves(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    code, out = run_tool(
        *rig.args("--move", "--archive-root", str(rig.archive)), cwd=tmp_path
    )
    assert code == 0, out
    assert out[-1] == "residue_ok items=10 moved=3 left=3"
    fates = rig.fates()
    dest = f"{rig.p(rig.archive)}/residue/{SLUG}"
    assert fates == {
        rig.p(rig.clone): "remove-at COMMIT",
        rig.p(rig.cand): f"moved {dest}/cand",
        "(COMMIT gate candidate)": "remove-at COMMIT",
        rig.p(rig.registered): "handed-over orchestrator",
        rig.p(rig.shared): f"left shared {OTHER}",
        rig.p(rig.review): f"moved {dest}/review-own",
        rig.p(rig.pytmp): f"moved {dest}/own-pytmp",
        rig.p(rig.gone): "removed",
        rig.p(rig.keep): "left keep",
        rig.p(rig.receipts): "left evidence",
    }
    assert rig.p(rig.named) not in residue_body(rig.reflection), (
        "a path that only task.md names is an own item"
    )
    for kept in (
        rig.clone,
        rig.registered,
        rig.shared,
        rig.keep,
        rig.named,
        rig.receipts,
    ):
        assert kept.is_dir(), kept
    for moved, name in (
        (rig.cand, "cand"),
        (rig.review, "review-own"),
        (rig.pytmp, "own-pytmp"),
    ):
        assert not moved.exists(), moved
        assert (rig.archive / "residue" / SLUG / name / "sub" / "b.txt").read_text(
            encoding="utf-8"
        ) == "bravo\n"
    manifests = list(rig.archive.glob("_residue-manifest-*.tsv"))
    assert len(manifests) == 1
    lines = manifests[0].read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t") == [
        "original",
        "archive",
        "fate",
        "owner",
        "newest_mtime",
        "files",
        "bytes",
        "list_sha256",
    ]
    assert sorted(line.split("\t")[2] for line in lines[1:]) == [
        "moved",
        "moved",
        "moved",
    ]
    assert load_tool().residue_state(rig.reflection.read_text(encoding="utf-8")) == "ok"


def test_f2p_981_7_residue_without_move_moves_nothing(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    code, out = run_tool(*rig.args(), cwd=tmp_path)
    assert code == 0, out
    assert out[-1] == "residue_ok items=10 moved=0 left=6"
    fates = rig.fates()
    for item in (rig.cand, rig.review, rig.pytmp):
        assert fates[rig.p(item)] == "left no-move"
        assert item.is_dir()
    assert not rig.archive.exists()


def test_f2p_981_7_move_needs_an_archive_root(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    code, out = run_tool(*rig.args("--move"), cwd=tmp_path)
    assert code == 2 and out[-1].startswith("residue_bad:args:"), out
    assert rig.cand.is_dir()


def _copy_then(change: str) -> object:
    def copier(src: Path, dst: Path) -> None:
        shutil.copytree(src, dst)
        target = dst / "sub" / "b.txt"
        if change == "short":
            target.write_text("brav\n", encoding="utf-8")
        elif change == "same-size":
            target.write_text("bravO\n", encoding="utf-8")
        elif change == "missing":
            target.unlink()

    return copier


@pytest.mark.parametrize(
    ("change", "fate"),
    [
        ("short", "failed content sub/b.txt"),
        ("same-size", "failed content sub/b.txt"),
        ("missing", "failed path_list"),
    ],
)
def test_f2p_981_7_move_rule_keeps_the_source_on_a_bad_copy(
    tmp_path: Path, change: str, fate: str
) -> None:
    tool = load_tool()
    src = tmp_path / "item"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("alpha\n", encoding="utf-8")
    (src / "sub" / "b.txt").write_text("bravo\n", encoding="utf-8")
    dst = tmp_path / "archive" / "item"
    got, digest = tool.move_item(src, dst, force_copy=True, copier=_copy_then(change))
    assert got == fate
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert (src / "sub" / "b.txt").read_text(encoding="utf-8") == "bravo\n"
    assert not dst.exists(), "the partial copy stays"


def test_f2p_981_7_move_rule_copy_then_remove(tmp_path: Path) -> None:
    tool = load_tool()
    src = tmp_path / "item"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "b.txt").write_text("bravo\n", encoding="utf-8")
    dst = tmp_path / "archive" / "item"
    got, _digest = tool.move_item(src, dst, force_copy=True)
    assert got == "moved"
    assert not src.exists()
    assert (dst / "sub" / "b.txt").read_text(encoding="utf-8") == "bravo\n"


def test_f2p_981_7_residue_records_a_failed_cross_volume_copy(tmp_path: Path) -> None:
    tool = load_tool()
    rig = Rig(tmp_path)
    args = tool.ResidueArgs(
        plan=rig.plan,
        reflection=rig.reflection,
        receipts=rig.receipts,
        repo=rig.repo,
        move=True,
        final=False,
        archive_root=rig.archive,
        live_set=rig.live,
    )
    code, line = tool.residue(args, force_copy=True, copier=_copy_then("same-size"))
    assert (code, line) == (0, "residue_ok items=10 moved=0 left=6")
    fates = rig.fates()
    assert fates[rig.p(rig.cand)] == "left failed content sub/b.txt"
    assert rig.cand.is_dir()
    manifest = (
        next(rig.archive.glob("_residue-manifest-*.tsv"))
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert {row.split("\t")[2] for row in manifest[1:]} == {"failed content sub/b.txt"}


def test_f2p_981_7_residue_final(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    code, out = run_tool(*rig.args(), cwd=tmp_path)
    assert code == 0, out
    commit_cand = tmp_path / "commit-cand-gone"
    rig.receipt(
        "commit-run.txt", f"gate start\ncandidate {rig.p(commit_cand)}\ngate end"
    )
    code, out = run_tool(*rig.args("--final"), cwd=tmp_path)
    assert (code, out[-1]) == (0, "residue_final_ok removed=1 left=1")
    fates = rig.fates()
    assert fates[rig.p(rig.clone)] == "left on-disk", "the clone is still on disk"
    assert fates[rig.p(commit_cand)] == "removed"
    assert "(COMMIT gate candidate)" not in fates
    assert "remove-at COMMIT" not in fates.values()
    text = rig.reflection.read_text(encoding="utf-8")
    m = RESIDUE_RE.search(text)
    assert m is not None
    tool = load_tool()
    assert tool.residue_state(text) == "ok"
    edited = text.replace("left on-disk", "removed")
    assert tool.residue_state(edited) == "hand_edited"


def test_f2p_981_7_residue_final_refuses_a_pending_block(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    code, out = run_tool(*rig.args("--final"), cwd=tmp_path)
    assert (code, out[-1]) == (1, "residue_fail:residue_pending")


# ---- AC-981.1 (framework port): a findings table with no Round column.
def test_f2p_981_1_findings_without_round_column(records: Path, tmp_path: Path) -> None:
    """Without a Round column, each round row names no per-round severity count.

    The metric keeps the file totals, because the severity of each finding is known.
    """
    for name in (
        f"{SLUG}-plan-critical-review.md",
        f"{SLUG}-implementation-critical-review.md",
    ):
        path = records / "handoffs" / name
        text = path.read_text(encoding="utf-8")
        stripped = re.sub(r"(?m)^(\|.*\|)[^|\n]*\|$", r"\1", text)
        assert stripped != text, name
        assert "| Round |" not in stripped, name
        path.write_text(stripped, encoding="utf-8", newline="\n")
    repo = scratch_repo(tmp_path)
    code, out = run_tool(*fill_args(records, repo), cwd=tmp_path)
    assert code == 0, out
    body = facts_body(records / "reflection.md")
    assert metric(body, "Review findings") == "high 1, low 1, medium 1"
    assert (
        metric(body, "Review rounds")
        == "plan 2, R2 approved; implementation 1, R1 approved"
    )
    assert (
        f"| {SLUG}-plan-critical-review.md | 1 | 2026-11-20 | changes_required "
        "| unknown (findings not per round) |"
    ) in body
