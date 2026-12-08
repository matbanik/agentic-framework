"""The dispatch wrapper's repository root: a worktree is a valid working directory (MEU-1038).

Ported from MEU-642 (AC-642.3; predicate ``WRAPPER_WORKTREE``). Acceptance criteria:
AC-1038.1 to AC-1038.4. The framework ``tools/Invoke-CodexDispatch.ps1`` keeps its
``{{RECEIPTS_DIR}}``, ``{{PROJECT_ROOT}}`` and ``{{PROJECT_NAME_UPPER}}`` tokens, so each
test writes an instantiated copy to ``tmp_path`` with the tokens replaced by test folders
and runs that copy in a real PowerShell host with ``-ValidateOnly``, against a temp git
repository and one of its worktrees. The token file is never run.

Model resolution runs before path validation, so the rig puts a stub ``ModelRegistry.psm1``
in ``tmp_path`` and points ``AGENT_MODEL_REGISTRY_HOME`` at it. The calls pass
``-NonReviewDispatch`` because the wrapper needs ``-LoopId`` or ``-NonReviewDispatch``, and
a non-review dispatch consumes no review round. The wrapper prints two fixed host lines
(``PRELUDE``) before it validates paths. No codex process is started and no dispatch
directory is made. The prompt file and the output directory live under the instantiated
receipts directory, because the wrapper accepts no other place for an output directory.
The rig is local to this file (rigs are copied between test files, never imported).
Multi-case tests run their cases in sequence inside one function (no parametrize).
Nothing skips, onlys or early-returns (G36): a missing PowerShell host fails the rig.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

MARKER = "WRAPPER_WORKTREE"
WRAPPER = Path(__file__).resolve().parents[2] / "tools" / "Invoke-CodexDispatch.ps1"
TOKEN_RE = re.compile(r"\{\{[A-Z_]+\}\}")
PROJECT_NAME_UPPER = "WRAPPERTEST"
DEFAULT_ROOT_PARAM = "[string]$RepoRoot = '{{PROJECT_ROOT}}'"
OK_LINE = "dispatch_args_ok"
PRELUDE = [
    "[ledger] -NonReviewDispatch: no round consumed, no loop bound.",
    "[kind] dispatch kind 'non-review', timeout 1800s.",
]
DISPATCH_ID = "gt6-validate"
REFUSED_WORKDIR = (
    "WorkingDirectory must be under the repository root or one of its worktrees."
)
REFUSED_SCHEMA = (
    "OutputSchema must be under the repository root or one of its worktrees."
)
REFUSED_PROMPT_HEAD = (
    "PromptFile must be under the repository root or one of its worktrees, or "
)
REVIEW_MODEL = "stub-review-model"
AUTHOR_VENDOR = "anthropic"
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
class Rig:
    """A temp repository, one worktree of it, and an instantiated wrapper copy."""

    host: str
    wrapper: Path
    project: Path
    receipts: Path
    registry_home: Path
    repo: Path
    worktree: Path
    foreign: Path
    prompt: Path
    runs: Path

    def refused_prompt(self) -> str:
        """The PromptFile refusal, with the instantiated receipts directory."""
        return REFUSED_PROMPT_HEAD + self.receipts.as_posix() + "."

    def args(self, workdir: Path | None, **overrides: str | Path | None) -> list[str]:
        """The wrapper arguments of AC-642.3 with ``workdir`` as the working directory.

        An override replaces one parameter's value; ``None`` leaves the parameter out,
        so the wrapper's own default applies.
        """
        values: dict[str, str | Path | None] = {
            "RepoRoot": self.repo,
            "WorkingDirectory": workdir,
            "PromptFile": self.prompt,
            "Model": REVIEW_MODEL,
            "AuthorVendor": AUTHOR_VENDOR,
            "DispatchId": DISPATCH_ID,
            "OutputDir": self.runs,
        }
        values.update(overrides)
        flat = ["-ValidateOnly", "-NonReviewDispatch"]
        for name, value in values.items():
            if value is not None:
                flat += [f"-{name}", str(value)]
        return flat

    def run(
        self, args: list[str], env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the instantiated wrapper in the PowerShell host and return the process."""
        child = dict(os.environ if env is None else env)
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
            *args,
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
    proc = subprocess.run(
        [
            "git",
            "-c",
            "user.name=gt6",
            "-c",
            "user.email=gt6@localhost",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert proc.returncode == 0, f"{MARKER}: rig: git {args} failed: {proc.stderr}"
    return proc.stdout


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _report(res: subprocess.CompletedProcess[str]) -> str:
    return f"exit {res.returncode}, stdout {res.stdout!r}, stderr {res.stderr[-600:]!r}"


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


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    host = shutil.which("powershell") or shutil.which("pwsh")
    assert host is not None, f"{MARKER}: rig: no PowerShell host on PATH (AC-642.3)"
    base = tmp_path.resolve()

    project = base / "project"
    receipts = base / "receipts"
    receipts.mkdir()
    wrapper = _instantiate(project, receipts)
    registry_home = base / "registry"
    (registry_home / "tools").mkdir(parents=True)
    (registry_home / "tools" / "ModelRegistry.psm1").write_text(
        STUB_REGISTRY, encoding="utf-8", newline=""
    )

    repo = base / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "docs" / "guide.md").write_bytes(b"# Guide\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", "seed")
    worktree = base / "repo-wt"
    _git(repo, "worktree", "add", "-q", "--detach", str(worktree), "HEAD")
    foreign = base / "foreign"
    foreign.mkdir()

    scratch = receipts / "gt6-wrapper"
    scratch.mkdir()
    prompt = scratch / "prompt.txt"
    prompt.write_text("validate only\n", encoding="utf-8")
    yield Rig(
        host,
        wrapper,
        project,
        receipts,
        registry_home,
        repo,
        worktree,
        foreign,
        prompt,
        scratch / "runs",
    )


def test_validate_only_accepts_worktree(rig: Rig) -> None:
    """AC-1038.3, AC-1038.4 — a worktree of ``-RepoRoot`` is an accepted working directory."""
    cases = (
        ("a worktree of the repository", rig.worktree),
        ("a directory inside that worktree", rig.worktree / "docs"),
        ("the repository root itself", rig.repo),
    )
    for label, workdir in cases:
        res = rig.run(rig.args(workdir))
        assert (res.returncode, _lines(res.stdout)) == (0, [*PRELUDE, OK_LINE]), (
            f"{MARKER}: {label}: {_report(res)}"
        )
        assert not (rig.runs / DISPATCH_ID).exists(), (
            f"{MARKER}: {label}: -ValidateOnly created the dispatch directory"
        )


# --- M42-4: the AC-642.3 negatives ---


def _accepted(rig: Rig, res: subprocess.CompletedProcess[str], label: str) -> None:
    assert (res.returncode, _lines(res.stdout)) == (0, [*PRELUDE, OK_LINE]), (
        f"{MARKER}: {label}: {_report(res)}"
    )
    assert not rig.runs.exists(), (
        f"{MARKER}: {label}: -ValidateOnly created the output directory"
    )


def _refused(
    rig: Rig, res: subprocess.CompletedProcess[str], message: str, label: str
) -> None:
    assert res.returncode == 1 and message in res.stderr, (
        f"{MARKER}: {label}: wanted exit 1 with {message!r}: {_report(res)}"
    )
    assert OK_LINE not in res.stdout, f"{MARKER}: {label}: a refusal printed {OK_LINE}"
    assert not rig.runs.exists(), (
        f"{MARKER}: {label}: a refused call created the output directory"
    )


def test_validate_only_refuses_paths_outside_every_root(rig: Rig) -> None:
    """AC-1038.4 negative — only the root and its listed worktrees are accepted."""
    sibling = rig.worktree.parent / "repo-wt-evil"
    sibling.mkdir()
    for label, workdir in (
        ("a directory that is neither the root nor a worktree", rig.foreign),
        ("a sibling whose name starts with the worktree's name", sibling),
    ):
        _refused(rig, rig.run(rig.args(workdir)), REFUSED_WORKDIR, label)

    inside = rig.worktree / "docs" / "guide.md"
    outside = rig.foreign / "outside.json"
    outside.write_bytes(b"{}")
    _refused(
        rig,
        rig.run(rig.args(rig.worktree, OutputSchema=outside)),
        REFUSED_SCHEMA,
        "an output schema outside every root",
    )
    _accepted(
        rig,
        rig.run(rig.args(rig.worktree, OutputSchema=inside)),
        "an output schema inside the worktree",
    )
    _refused(
        rig,
        rig.run(rig.args(rig.worktree, PromptFile=outside)),
        rig.refused_prompt(),
        "a prompt file outside every root and outside the receipts folder",
    )
    _accepted(
        rig,
        rig.run(rig.args(rig.worktree, PromptFile=inside)),
        "a prompt file inside the worktree",
    )

    missing = rig.foreign / "no-such-repo"
    for label, root in (("a missing", missing), ("an empty", "")):
        _refused(
            rig,
            rig.run(rig.args(rig.worktree, RepoRoot=root)),
            "RepoRoot does not exist.",
            f"{label} -RepoRoot",
        )
    # A root git cannot describe still accepts itself, and nothing else.
    _accepted(
        rig,
        rig.run(rig.args(rig.foreign, RepoRoot=rig.foreign)),
        "a -RepoRoot that is not a git repository, as its own working directory",
    )
    _refused(
        rig,
        rig.run(rig.args(rig.worktree, RepoRoot=rig.foreign)),
        REFUSED_WORKDIR,
        "a worktree of another repository",
    )


def test_default_repo_root_is_the_project_root_token(rig: Rig) -> None:
    """AC-1038.2 — the ``-RepoRoot`` default is the ``{{PROJECT_ROOT}}`` token.

    The framework file holds the token, not a literal path. In the instantiated copy the
    token is the test project folder, so without ``-RepoRoot`` the accepted roots are
    those of that folder.
    """
    text = WRAPPER.read_text(encoding="utf-8")
    assert text.count(DEFAULT_ROOT_PARAM) == 1, (
        f"{MARKER}: the wrapper declares {DEFAULT_ROOT_PARAM!r} "
        f"{text.count(DEFAULT_ROOT_PARAM)} times, not once"
    )
    _accepted(
        rig,
        rig.run(rig.args(None, RepoRoot=None)),
        "the wrapper's own default root and working directory",
    )
    _refused(
        rig,
        rig.run(rig.args(rig.worktree, RepoRoot=None)),
        REFUSED_WORKDIR,
        "a worktree of another repository under the default root",
    )


def test_validate_only_resolves_no_codex(rig: Rig) -> None:
    """AC-1038.3 negative — no codex is looked up, no directory made, nothing started."""
    names = ("codex", "codex.exe", "codex.cmd", "codex.bat", "codex.ps1")
    kept = [
        entry
        for entry in os.environ["PATH"].split(os.pathsep)
        if entry and not any((Path(entry) / name).is_file() for name in names)
    ]
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(kept)
    assert shutil.which("codex", path=env["PATH"]) is None, (
        f"{MARKER}: rig: the filtered PATH still resolves codex"
    )
    _accepted(
        rig,
        rig.run(rig.args(rig.worktree), env=env),
        "a PATH with no codex executable",
    )

    absent = "gt6-absent-codex"
    with_flag = rig.args(rig.worktree, CodexExecutable=absent)
    _accepted(rig, rig.run(with_flag, env=env), "a codex executable that is absent")
    # The same call without -ValidateOnly reaches the executable lookup and stops.
    _refused(
        rig,
        rig.run(with_flag[1:], env=env),
        f"Executable not found: {absent}",
        "the same call without -ValidateOnly",
    )
