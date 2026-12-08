"""The dispatch wrapper accepts a scratch clone and a gate candidate (MEU-1039).

Ported from MEU-950 (AC-950.3; predicate ``WRAPPER_CLONE_ROOTS``). Acceptance criteria:
AC-1039.1 to AC-1039.4. A scratch clone under ``<RepoRoot>-wt/.clones`` and a gate
candidate under ``<RepoRoot>-wt/.gate-candidates``, made by ``tools/executor_worktree.py``,
are valid ``-WorkingDirectory`` values when their marker in ``.git`` names the
``-RepoRoot``. A marker that names another repository, a marker that does not parse, a
marker with a key outside the marker key set, and a valid marker outside those folders
are refused.

The framework ``tools/Invoke-CodexDispatch.ps1`` keeps its ``{{RECEIPTS_DIR}}``,
``{{PROJECT_ROOT}}`` and ``{{PROJECT_NAME_UPPER}}`` tokens, so each test writes an
instantiated copy to ``tmp_path`` with the tokens replaced by test folders and runs that
copy under ``pwsh`` with ``-ValidateOnly`` (``INSTANTIATE_COPY``). The token file is never
run. Model resolution runs before path validation, so the rig puts a stub
``ModelRegistry.psm1`` in ``tmp_path`` and points ``AGENT_MODEL_REGISTRY_HOME`` at it. The
calls pass ``-NonReviewDispatch`` because the wrapper needs ``-LoopId`` or
``-NonReviewDispatch``; the wrapper prints two fixed host lines (``PRELUDE``) before it
validates paths. No codex process is started and no dispatch directory is made. The rig is
local to this file (rigs are copied between test files, never imported). Multi-case tests
run their cases in sequence inside one function (no parametrize). Nothing skips, onlys or
early-returns (G36): a missing ``pwsh`` host fails the rig.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools import executor_worktree as ew

MARKER = "WRAPPER_CLONE_ROOTS"
ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "tools" / "Invoke-CodexDispatch.ps1"
SKILL = ROOT / ".agent" / "skills" / "cli-dispatch" / "SKILL.md"
COMMANDS = ROOT / ".agent" / "docs" / "commands.md"
TOKEN_RE = re.compile(r"\{\{[A-Z_]+\}\}")
PROJECT_NAME_UPPER = "WRAPPERTEST"
OK_LINE = "dispatch_args_ok"
PRELUDE = [
    "[ledger] -NonReviewDispatch: no round consumed, no loop bound.",
    "[kind] dispatch kind 'non-review', timeout 1800s.",
]
DISPATCH_ID = "ag3-1039-validate"
REFUSED_WORKDIR = (
    "WorkingDirectory must be under the repository root or one of its worktrees."
)
REVIEW_MODEL = "stub-review-model"
AUTHOR_VENDOR = "anthropic"
GIT_NAME = "fixture"
GIT_EMAIL = "fixture@localhost"
STUB_REGISTRY = """\
function Resolve-AgentModel {
    [CmdletBinding()]
    param(
        [string]$Class,
        [string]$Harness,
        [string]$Project,
        [string]$AuthorVendor,
        [string]$Slug,
        [string]$Effort
    )
    $slugOut = if ([string]::IsNullOrEmpty($Slug)) { 'stub-model' } else { $Slug }
    $effortOut = if ([string]::IsNullOrEmpty($Effort)) { 'medium' } else { $Effort }
    [pscustomobject]@{
        slug             = $slugOut
        effort           = $effortOut
        effort_clamped   = $false
        resolution       = 'stub'
        registry_version = '0'
        registry_sha256  = ('0' * 64)
        overlay_sha256   = $null
        overlay_path     = $null
    }
}
Export-ModuleMember -Function Resolve-AgentModel
"""


@dataclass
class Target:
    """A temp repository, its ``<repo>-wt`` folder and an instantiated wrapper copy."""

    host: str
    wrapper: Path
    registry_home: Path
    repo: Path
    parent: Path
    other: Path
    tmp: Path
    prompt: Path
    runs: Path

    def args(self, workdir: Path) -> list[str]:
        values: dict[str, str | Path] = {
            "RepoRoot": self.repo,
            "WorkingDirectory": workdir,
            "PromptFile": self.prompt,
            "Model": REVIEW_MODEL,
            "AuthorVendor": AUTHOR_VENDOR,
            "DispatchId": DISPATCH_ID,
            "OutputDir": self.runs,
        }
        flat = ["-ValidateOnly", "-NonReviewDispatch"]
        for name, value in values.items():
            flat += [f"-{name}", str(value)]
        return flat

    def run(self, workdir: Path) -> subprocess.CompletedProcess[str]:
        child = dict(os.environ)
        child.pop("AGENT_MODEL_REGISTRY", None)
        child["AGENT_MODEL_REGISTRY_HOME"] = str(self.registry_home)
        child.pop(f"{PROJECT_NAME_UPPER}_AUTHOR_VENDOR", None)
        cmd = [
            self.host,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.wrapper),
            *self.args(workdir),
        ]
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=child,
            stdin=subprocess.DEVNULL,
            timeout=300,
            check=False,
        )


def _git(repo: Path, *args: str) -> str:
    """Run git in ``repo`` and return its stripped standard output."""
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert proc.returncode == 0, f"{MARKER}: rig: git {args} failed: {proc.stderr}"
    return proc.stdout.strip()


def _report(res: subprocess.CompletedProcess[str]) -> str:
    return f"exit {res.returncode}, stdout {res.stdout!r}, stderr {res.stderr[-600:]!r}"


def _accepted(tg: Target, workdir: Path, label: str) -> None:
    res = tg.run(workdir)
    lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    assert (res.returncode, lines) == (0, [*PRELUDE, OK_LINE]), f"{label}: {_report(res)}"
    assert not tg.runs.exists(), f"{label}: -ValidateOnly created the output directory"


def _refused(tg: Target, workdir: Path, label: str) -> None:
    res = tg.run(workdir)
    assert res.returncode == 1 and REFUSED_WORKDIR in res.stderr, (
        f"{label}: wanted exit 1 with {REFUSED_WORKDIR!r}: {_report(res)}"
    )
    assert OK_LINE not in res.stdout, f"{label}: a refusal printed {OK_LINE}"
    assert not tg.runs.exists(), f"{label}: a refused call created the output directory"


def _instantiate(project: Path, receipts: Path) -> Path:
    """Write the wrapper with its tokens replaced by test values (``INSTANTIATE_COPY``)."""
    text = WRAPPER.read_text(encoding="utf-8")
    for token, value in (
        ("{{RECEIPTS_DIR}}", receipts.as_posix()),
        ("{{PROJECT_ROOT}}", project.as_posix()),
        ("{{PROJECT_NAME_UPPER}}", PROJECT_NAME_UPPER),
        ("{{PROJECT_NAME_TITLE}}", "WrapperTest"),
        ("{{PROJECT_NAME}}", "wrappertest"),
    ):
        text = text.replace(token, value)
    left = TOKEN_RE.findall(text)
    assert not left, f"{MARKER}: rig: tokens left after instantiation: {sorted(set(left))}"
    copy = project / "tools" / "Invoke-CodexDispatch.ps1"
    copy.parent.mkdir(parents=True)
    copy.write_text(text, encoding="utf-8", newline="")
    return copy


def _repo(path: Path, hooks: Path) -> str:
    """A repository at ``path`` with one commit on ``main``: its ``HEAD``."""
    (path / "docs").mkdir(parents=True)
    (path / "docs" / "guide.md").write_bytes(b"# Guide\n")
    _git(path, "init", "-q", "-b", "main")
    for key, value in (
        ("core.autocrlf", "false"),
        ("commit.gpgsign", "false"),
        ("core.hooksPath", hooks.as_posix()),
        ("user.name", GIT_NAME),
        ("user.email", GIT_EMAIL),
    ):
        _git(path, "config", key, value)
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "seed")
    return _git(path, "rev-parse", "HEAD")


def _shared_clone(source: Path, path: Path) -> str:
    """A shared clone of ``source`` at ``path``, detached at its ``HEAD``, no branch."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _git(
        path.parent,
        "clone",
        "--quiet",
        "--shared",
        "--no-checkout",
        "--config",
        "core.autocrlf=false",
        "--",
        str(source),
        str(path),
    )
    head = _git(source, "rev-parse", "HEAD")
    _git(path, "checkout", "--quiet", "--detach", head)
    for ref in _git(path, "for-each-ref", "--format=%(refname)", "refs/heads").splitlines():
        if ref.strip():
            _git(path, "update-ref", "-d", ref.strip())
    return head


def _marker_text(path: Path, name: str, text: str) -> None:
    (path / ".git" / name).write_text(text, encoding="utf-8", newline="\n")


def _clone_marker(main: Path, slug: str, parent: str, **extra: str) -> str:
    marker = {
        "schema": ew.CLONE_SCHEMA,
        "main": str(main),
        "slug": slug,
        "parent": parent,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **extra,
    }
    return json.dumps(marker, indent=2) + "\n"


def _candidate_marker(clone: Path, parent: str, tree: str) -> str:
    marker = {
        "schema": ew.GATE_CANDIDATE_SCHEMA,
        "parent": parent,
        "tree": tree,
        "batch_sha256": "a" * 64,
        "clone": str(clone),
        "plan": "2026-11-01-fixture-plan",
    }
    assert set(marker) == set(ew.GATE_CANDIDATE_KEYS), "the marker key set of PK3"
    return json.dumps(marker, indent=2) + "\n"


def _scratch_clone(tg: Target, path: Path, main: Path | None = None) -> Path:
    """A scratch clone of the target repository with its PK3 marker."""
    head = _shared_clone(tg.repo, path)
    _marker_text(path, ew.CLONE_MARKER, _clone_marker(main or tg.repo, path.name, head))
    return path


def _gate_candidate(tg: Target, path: Path, clone: Path) -> Path:
    """A gate candidate of the target repository whose marker names ``clone``."""
    head = _shared_clone(tg.repo, path)
    tree = _git(path, "rev-parse", "HEAD^{tree}")
    _marker_text(path, ew.GATE_CANDIDATE_MARKER, _candidate_marker(clone, head, tree))
    return path


@contextmanager
def _target(tmp_path: Path) -> Iterator[Target]:
    host = shutil.which("pwsh")
    assert host is not None, f"{MARKER}: AC-1039 runs the wrapper under pwsh"
    base = tmp_path.resolve()
    receipts = base / "receipts"
    receipts.mkdir()
    wrapper = _instantiate(base / "project", receipts)
    registry_home = base / "registry"
    (registry_home / "tools").mkdir(parents=True)
    (registry_home / "tools" / "ModelRegistry.psm1").write_text(
        STUB_REGISTRY, encoding="utf-8", newline=""
    )
    hooks = base / "no-hooks"
    hooks.mkdir()
    repo = base / "repo"
    _repo(repo, hooks)
    other = base / "other"
    _repo(other, hooks)
    scratch = receipts / "ag3-1039-wrapper"
    scratch.mkdir(parents=True)
    prompt = scratch / "prompt.txt"
    prompt.write_text("validate only\n", encoding="utf-8")
    yield Target(
        host=host,
        wrapper=wrapper,
        registry_home=registry_home,
        repo=repo,
        parent=base / "repo-wt",
        other=other,
        tmp=base,
        prompt=prompt,
        runs=scratch / "runs",
    )


@pytest.mark.timeout(900)
def test_f2p_ac1039_1_clone_target_validates(tmp_path: Path) -> None:
    with _target(tmp_path) as tg:
        clone = _scratch_clone(tg, tg.parent / ew.CLONE_FOLDER / "sess-a")
        _accepted(tg, clone, "a scratch clone of the repository")
        _accepted(tg, clone / "docs", "a folder inside that scratch clone")
        _accepted(tg, tg.repo, "the repository root itself")


@pytest.mark.timeout(900)
def test_f2p_ac1039_2_candidate_target_validates(tmp_path: Path) -> None:
    with _target(tmp_path) as tg:
        clone = _scratch_clone(tg, tg.parent / ew.CLONE_FOLDER / "sess-a")
        candidate = _gate_candidate(
            tg, tg.parent / ew.GATE_CANDIDATE_FOLDER / "sess-a", clone
        )
        _accepted(tg, candidate, "a gate candidate of the repository")
        _accepted(tg, candidate / "docs", "a folder inside that gate candidate")


@pytest.mark.timeout(1500)
def test_f2p_ac1039_3_foreign_marker_refused(tmp_path: Path) -> None:
    with _target(tmp_path) as tg:
        clones = tg.parent / ew.CLONE_FOLDER
        candidates = tg.parent / ew.GATE_CANDIDATE_FOLDER
        good = _scratch_clone(tg, clones / "sess-good")
        _accepted(tg, good, "the positive control: a valid scratch clone")

        foreign = _scratch_clone(tg, clones / "sess-foreign", main=tg.other)
        _refused(tg, foreign, "a clone marker whose main is another repository")
        outside = _scratch_clone(tg, tg.parent / "elsewhere" / "sess-out")
        _refused(tg, outside, "a valid clone marker outside <RepoRoot>-wt/.clones")
        stray = _scratch_clone(tg, tg.tmp / "stray" / ew.CLONE_FOLDER / "sess-stray")
        _refused(tg, stray, "a .clones folder that is not under <RepoRoot>-wt")
        bad = clones / "sess-bad"
        _shared_clone(tg.repo, bad)
        _marker_text(bad, ew.CLONE_MARKER, "{not json\n")
        _refused(tg, bad, "a clone marker that does not parse")
        extra = clones / "sess-extra"
        head = _shared_clone(tg.repo, extra)
        _marker_text(
            extra,
            ew.CLONE_MARKER,
            _clone_marker(tg.repo, "sess-extra", head, note="not a PK3 key"),
        )
        _refused(tg, extra, "a clone marker with a key outside the PK3 key set")

        _refused(
            tg,
            _gate_candidate(tg, candidates / "cand-foreign", foreign),
            "a candidate whose clone names another repository",
        )
        plain = tg.tmp / "plain"
        plain.mkdir()
        _refused(
            tg,
            _gate_candidate(tg, candidates / "cand-plain", plain),
            "a candidate whose clone has no clone marker",
        )
        _refused(
            tg,
            _gate_candidate(tg, tg.parent / "elsewhere" / "cand-out", good),
            "a valid candidate marker outside <RepoRoot>-wt/.gate-candidates",
        )


def test_f2p_ac1039_4_skill_and_commands_name_the_target() -> None:
    skill = SKILL.read_text(encoding="utf-8")
    worktree = (
        "the wrapper accepts the `-RepoRoot` (default `{{PROJECT_ROOT}}`) and any git "
        "worktree of it"
    )
    assert worktree in skill, "the worktree sentence stays (TG-SKILLWT)"
    anchor = "without launching Codex."
    assert anchor in skill, "the worktree sentence ends the anchor"
    start = skill.index(anchor) + len(anchor)
    end = skill.find("### Routine Code Review", start)
    assert end > start, "the paragraph after the worktree sentence"
    span = skill[start:end].replace("`", "").lower()
    for phrase in (
        "scratch clone",
        "gate candidate",
        "-workingdirectory",
        "marker",
        "worker review",
        "integration review",
        "-authorvendor",
    ):
        assert phrase in span, f"D2 sentence lacks {phrase!r}: {span!r}"

    lines = COMMANDS.read_text(encoding="utf-8").splitlines()
    rows = [
        line
        for line in lines
        if "Invoke-CodexDispatch.ps1 -WorkingDirectory <worktree>" in line
    ]
    assert len(rows) == 1, rows
    assert "or a marker-checked scratch clone or gate candidate" in rows[0], rows[0]
    for command in ("take", "fetch", "scope", "brief", "review", "drop"):
        assert any(f"result_snapshot.py {command}" in line for line in lines), command
    assert any("lanes.py land replay" in line for line in lines), "land replay row"
