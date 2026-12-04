#!/usr/bin/env python3
"""The agent-config integrity checker (23.13, MEU-757).

Usage:
    python tools/agent_config_integrity.py [check [--root PATH]]
    python tools/agent_config_integrity.py accept --commit SHA --by "QUOTE"
    python tools/agent_config_integrity.py override add --path P --sha256 H
        --reason R --session S --expires YYYY-MM-DD
    python tools/agent_config_integrity.py override list
    python tools/agent_config_integrity.py enroll-user --by "QUOTE"
    python tools/agent_config_integrity.py snapshot --out FILE
    python tools/agent_config_integrity.py compare --before FILE
    python tools/agent_config_integrity.py pr-diff --base SHA

The checker hashes the agent and IDE configuration of a git work tree (the
``PATH_SET``): the Claude, Codex, Cursor, MCP and VS Code config files, the
workflow files, the pre-commit config, the effective git hooks, every script a
Claude settings hook names, both dispatchers and this file. Every Python module
that a set ``.py`` file imports from inside the root is in the set too
(``IMPORT_CLOSURE``): the checker reads the imports and ``sys.path`` entries
without running the code. Folders are walked on disk, so tracked, staged,
untracked and ignored files all count; ``__pycache__`` folders, ``*.pyc``
files and ``*.sample`` hooks do not.

**check** (also the bare invocation, which ``tools/deps/verify.py`` runs with
``cwd`` = the root) compares the set with ``baseline.json`` in the state
folder ``<git common dir>/{{PROJECT_NAME}}-agent-config/``, which the main work tree
and every linked worktree share. With no baseline, the main work tree seeds
one (``agent_config_seeded``) and a linked worktree refuses
(``agent_config_no_baseline``). A delta line is ``changed``, ``added``,
``deleted`` or ``staged <path>``; ``absent <path>`` (a local-only file the
checked root lacks) is not a delta. A git hook is never local-only: a missing
hook is ``deleted``. A new set file in the index is ``staged`` even when the
work tree lacks it. An unexpired ``override`` for the exact path and hash
explains a ``changed`` or ``added`` delta; ``overrides.json`` is unreadable
when an entry has a bad hash or expires more than ``OVERRIDE_MAX_DAYS`` days
ahead. ``user_config`` lines
report the enrolled user files and never change the exit code.

After the baseline compare, ``check`` (and no other command) verifies the uv
environment ``<root>/.venv`` (``ENV_STEP``, MEU-900): every hashed ``RECORD``
file must exist and match (``env_record_missing``, ``env_hash_mismatch``), a
locked dist must be at a lock version (``env_version_drift``), a ``.pth`` file
or a ``sitecustomize``/``usercustomize`` module that no ``RECORD`` lists, or that
a dist outside ``uv.lock`` owns, is a delta (``env_unowned_pth``,
``env_foreign_pth``, ``env_unowned_customize``, ``env_foreign_customize``).
These lines add to ``agent_config_delta count=N``. Advisories (a dist that is
not in the lock, a lock or ``pyproject.toml`` that differs from ``HEAD``, an
unknown ``_virtualenv.py``) go to stderr as ``agent_config_advisory <text>``
and never change the exit code. The seed path does not run the step.

**accept** rewrites the baseline after a reviewed change, only from a clean
``HEAD``. **snapshot** and **compare** bracket a CI job without a baseline.
**pr-diff** lists the set paths a pull request changes, including the hook
code that the merge base names and imports; the paths are escaped, so a path
cannot start a workflow command or break the step summary.

The checker uses only the standard library and runs on Python 3.10 or later,
because CI runs it with the runner's system Python.

Exit codes: 0 no unexplained delta (or the command succeeded); 1 a delta, a
refusal or an error (``agent_config_error <reason>``); 2 a bad argument, any
error of ``pr-diff``, or a ``check`` of an environment without ``tomllib``
(``agent_config_error env-tomllib-missing``).
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import datetime as dt
import hashlib
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import TypeVar
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

BASELINE_SCHEMA = "agent-config-baseline.v1"
OVERRIDES_SCHEMA = "agent-config-overrides.v1"
USER_SCHEMA = "agent-config-user.v1"
SNAPSHOT_SCHEMA = "agent-config-snapshot.v1"
STATE_NAME = "{{PROJECT_NAME}}-agent-config"
BASELINE_NAME = "baseline.json"
OVERRIDES_NAME = "overrides.json"
USER_NAME = "user.json"

#: ``PATH_SET`` single files, relative to the root.
SET_FILES: tuple[str, ...] = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".mcp.json",
    ".pre-commit-config.yaml",
    "tools/Invoke-CodexDispatch.ps1",
    "tools/Invoke-ClaudeDispatch.ps1",
    "tools/agent_config_integrity.py",
)
#: ``PATH_SET`` folders, walked on disk.
SET_FOLDERS: tuple[str, ...] = (
    ".claude/hooks",
    ".claude/agents",
    ".codex",
    ".cursor",
    ".vscode",
    ".github/workflows",
)
#: The settings files whose hook commands name ``HOOK_TARGETS``.
SETTINGS_FILES: tuple[str, ...] = (
    ".claude/settings.json",
    ".claude/settings.local.json",
)
#: Longest form first, so ``$CLAUDE_PROJECT_DIR`` never eats the braced form.
PROJECT_DIR_VARS: tuple[str, ...] = ("${CLAUDE_PROJECT_DIR}", "$CLAUDE_PROJECT_DIR")
#: ``USER_RULE`` files, home-relative.
USER_FILES: tuple[str, ...] = ("~/.claude/settings.json", "~/.codex/config.toml")
TAGS: frozenset[str] = frozenset({"tracked", "local"})
SKIP_DIR = "__pycache__"
SKIP_SUFFIX = ".pyc"
HOOK_SAMPLE_SUFFIX = ".sample"
GLOB_CHARS = frozenset("*?[")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
OVERRIDE_MAX_DAYS = 30
GIT_TIMEOUT_S = 60.0
#: Variables that would point git at another repository than the checked root.
GIT_REDIRECTS: frozenset[str] = frozenset(
    {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}
)
#: The commands whose every error exits 2 (``CI_RULE``, D-11).
EXIT2_COMMANDS: frozenset[str] = frozenset({"pr-diff"})
#: How deep ``IMPORT_CLOSURE`` follows a path expression through assignments.
PATH_EXPR_DEPTH = 20
#: The calls that pass a path through unchanged.
PATH_SAME_CALLS: frozenset[str] = frozenset(
    {
        "str",
        "os.fspath",
        "Path",
        "pathlib.Path",
        "PurePath",
        "pathlib.PurePath",
        "os.path.abspath",
        "os.path.realpath",
        "os.path.normpath",
    }
)
#: The methods of a path that return the same path.
PATH_SAME_METHODS: frozenset[str] = frozenset({"resolve", "absolute", "expanduser"})

JsonObject = dict[str, object]
#: Reads a root-relative key; None when there is no such file.
Reader = Callable[[str], "str | None"]


class CheckerError(Exception):
    """A failure that ends the command with ``agent_config_error <reason>``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_GitOut = TypeVar("_GitOut", str, bytes)


class GitCommandError(CheckerError):
    """A git command that exited non-zero."""

    def __init__(self, args: Sequence[str], returncode: int, stderr: str) -> None:
        super().__init__(f"git-failed {args[0]}" if args else "git-failed")
        self.returncode = returncode
        self.stderr = stderr


class UsageError(Exception):
    """An argument that argparse accepts but the rule refuses (exit 2)."""


class EnvToolMissing(CheckerError):
    """``ENV_STEP`` found an environment but no ``tomllib`` to read ``uv.lock``.

    ``main`` maps it to exit 2 (fail closed), the one ``check`` error that does
    not exit 1: the environment cannot be verified at all.
    """

    def __init__(self) -> None:
        super().__init__("env-tomllib-missing")


# -- git -----------------------------------------------------------------------


def _git_env() -> dict[str, str]:
    """The environment of every checker git call.

    It drops the variables that redirect git to another repository, makes
    every pathspec literal and skips optional index locks, so the checker
    never writes ``index.lock`` next to a running git command.
    """
    env = {key: value for key, value in os.environ.items() if key not in GIT_REDIRECTS}
    env["GIT_LITERAL_PATHSPECS"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _git_checked(
    args: Sequence[str], call: Callable[[], subprocess.CompletedProcess[_GitOut]]
) -> _GitOut:
    """The stdout of ``call``, a git process; the shared error mapping.

    Raises:
        CheckerError: ``git-missing`` when no git executable is found.
        GitCommandError: git exited non-zero.
        subprocess.TimeoutExpired: git ran longer than ``GIT_TIMEOUT_S``.
    """
    try:
        done = call()
    except FileNotFoundError as exc:
        raise CheckerError("git-missing") from exc
    if done.returncode != 0:
        stderr = done.stderr
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="surrogateescape")
        raise GitCommandError(args, done.returncode, stderr)
    return done.stdout


def run_git(root: Path, *args: str, stdin: str | None = None) -> str:
    """Run ``git args`` in ``root`` and return its stdout as text.

    The environment is ``_git_env``.

    Raises:
        CheckerError: ``git-missing`` when no git executable is found.
        GitCommandError: git exited non-zero.
        subprocess.TimeoutExpired: git ran longer than ``GIT_TIMEOUT_S``.
    """
    return _git_checked(
        args,
        lambda: subprocess.run(
            ["git", *args],
            cwd=root,
            env=_git_env(),
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=GIT_TIMEOUT_S,
            check=False,
        ),
    )


def run_git_bytes(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    """Run ``git args`` in ``root`` with bytes in and out (no text mode).

    The environment, the timeout and the error mapping are those of
    ``run_git``.

    Raises:
        CheckerError: ``git-missing`` when no git executable is found.
        GitCommandError: git exited non-zero.
        subprocess.TimeoutExpired: git ran longer than ``GIT_TIMEOUT_S``.
    """
    return _git_checked(
        args,
        lambda: subprocess.run(
            ["git", *args],
            cwd=root,
            env=_git_env(),
            input=stdin,
            capture_output=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        ),
    )


def _absolute(root: Path, text: str) -> Path:
    """``text`` as git printed it, made absolute against ``root``."""
    path = Path(text)
    return path if path.is_absolute() else root / path


@dataclass(frozen=True)
class Repo:
    """The checked work tree and the git folders it uses."""

    root: Path
    git_dir: Path
    common_dir: Path
    hooks_dir: Path

    @property
    def is_main(self) -> bool:
        """True for the main work tree (its git dir is the common dir)."""
        return self.git_dir.resolve() == self.common_dir.resolve()

    @property
    def state_dir(self) -> Path:
        """``STATE_DIR``, shared by the main tree and every linked worktree."""
        return self.common_dir / STATE_NAME

    @property
    def main_root(self) -> Path | None:
        """The main work tree root, when the common dir is its ``.git`` folder."""
        return self.common_dir.parent if self.common_dir.name == ".git" else None


def resolve_repo(start: Path) -> Repo:
    """The work tree that holds ``start``.

    Raises:
        CheckerError: ``root-missing`` or ``not-a-work-tree``, or a git failure.
    """
    if not start.is_dir():
        raise CheckerError("root-missing")
    try:
        top = run_git(start, "rev-parse", "--show-toplevel").strip()
    except GitCommandError as exc:
        raise CheckerError("not-a-work-tree") from exc
    if not top:
        raise CheckerError("not-a-work-tree")
    root = Path(top)
    lines = run_git(
        root, "rev-parse", "--git-dir", "--git-common-dir", "--git-path", "hooks"
    ).splitlines()
    if len(lines) != 3:
        raise CheckerError("git-output rev-parse")
    git_dir, common_dir, hooks_dir = (_absolute(root, line.strip()) for line in lines)
    return Repo(root=root, git_dir=git_dir, common_dir=common_dir, hooks_dir=hooks_dir)


def head_commit(repo: Repo) -> str | None:
    """The full ``HEAD`` commit id, or None on an unborn branch."""
    try:
        return run_git(repo.root, "rev-parse", "--verify", "-q", "HEAD").strip() or None
    except GitCommandError:
        return None


def index_blobs(repo: Repo) -> dict[str, str]:
    """Every index path with its stage-0 blob; a conflicted path maps to ``""``."""
    blobs: dict[str, str] = {}
    for record in run_git(repo.root, "ls-files", "-s", "-z").split("\0"):
        if not record:
            continue
        meta, sep, path = record.partition("\t")
        parts = meta.split()
        if not sep or len(parts) != 3:
            raise CheckerError("git-output ls-files")
        if parts[2] == "0":
            blobs[path] = parts[1]
        else:
            blobs.setdefault(path, "")
    return blobs


def head_blobs(repo: Repo, head: str | None) -> dict[str, str]:
    """Every ``HEAD`` tree path with its blob (empty on an unborn branch)."""
    if head is None:
        return {}
    blobs: dict[str, str] = {}
    out = run_git(repo.root, "ls-tree", "-r", "-z", "--full-tree", head)
    for record in out.split("\0"):
        if not record:
            continue
        meta, sep, path = record.partition("\t")
        parts = meta.split()
        if not sep or len(parts) != 3:
            raise CheckerError("git-output ls-tree")
        blobs[path] = parts[2]
    return blobs


def worktree_blobs(repo: Repo, files: Mapping[str, Path]) -> dict[str, str]:
    """``git hash-object --stdin-paths`` of each file, so the clean filters apply.

    A file inside the root is passed root-relative, so its attributes apply as
    for ``git add``; a hook outside the root is passed as an absolute path.
    """
    keys = sorted(files)
    if not keys:
        return {}
    names: list[str] = []
    for key in keys:
        path = files[key]
        try:
            name = path.relative_to(repo.root).as_posix()
        except ValueError:
            name = path.as_posix()
        if "\n" in name or "\r" in name:
            raise CheckerError(f"unsupported-path-name {key!r}")
        names.append(name)
    out = run_git(
        repo.root, "hash-object", "--stdin-paths", stdin="\n".join(names) + "\n"
    )
    blobs = out.split()
    if len(blobs) != len(keys):
        raise CheckerError("git-output hash-object")
    return dict(zip(keys, blobs))


def committed_since(repo: Repo, commit: str | None, head: str | None, key: str) -> bool:
    """True when a commit after the baseline ``commit`` touched ``key``.

    With a null baseline commit, any commit reachable from ``HEAD`` counts.
    A key outside the work tree (a git hook) can never be committed.
    """
    if head is None or _outside_work_tree(key):
        return False
    revision = f"{commit}..HEAD" if commit else "HEAD"
    out = run_git(repo.root, "log", "-1", "--format=%H", revision, "--", key)
    return bool(out.strip())


def _outside_work_tree(key: str) -> bool:
    """True for a key git cannot track: an absolute path or one under ``.git/``."""
    return key.startswith(("/", ".git/")) or (len(key) > 1 and key[1] == ":")


# -- PATH_SET ------------------------------------------------------------------


@dataclass(frozen=True)
class PathSet:
    """The ``PATH_SET`` files present on disk, keyed by posix path."""

    files: dict[str, Path]
    unreadable: tuple[str, ...]
    unresolved: tuple[tuple[str, str], ...]
    hooks: frozenset[str] = frozenset()


def _raise_walk_error(exc: OSError) -> None:
    """``os.walk`` error hook: a folder that cannot be listed is an error."""
    raise CheckerError(f"unreadable {exc.filename}")


def _skipped(name: str) -> bool:
    """True for a compiled Python file, which ``PATH_SET`` leaves out (D-9)."""
    return name.endswith(SKIP_SUFFIX)


def _walk_folder(root: Path, folder: str) -> Iterator[tuple[str, Path]]:
    """Every file under ``root/folder``, except ``__pycache__`` and ``*.pyc``."""
    top = root / folder
    if not top.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(top, onerror=_raise_walk_error):
        dirnames[:] = sorted(name for name in dirnames if name != SKIP_DIR)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if not _skipped(name) and path.is_file():
                yield path.relative_to(root).as_posix(), path


def _hook_key(repo: Repo, path: Path) -> str:
    """The key of a git hook file, the same from the main tree and a worktree.

    A hook inside the root is root-relative (``githooks/pre-push``). A hook in
    the common hooks folder is relative to the main work tree root, so both
    read ``.git/hooks/<name>``. Any other hook is keyed by its absolute path.
    """
    resolved = path.resolve()
    for base in (repo.root, repo.main_root):
        if base is None:
            continue
        try:
            return resolved.relative_to(base.resolve()).as_posix()
        except ValueError:
            continue
    return resolved.as_posix()


def git_hooks(repo: Repo) -> dict[str, Path]:
    """``GIT_HOOKS``: the files git can run from the effective hooks folder.

    Git runs only the top-level files of that folder, so it is not walked
    deeper; ``*.sample`` files never run and are left out.
    """
    hooks: dict[str, Path] = {}
    if not repo.hooks_dir.is_dir():
        return hooks
    try:
        entries = sorted(repo.hooks_dir.iterdir())
    except OSError as exc:
        raise CheckerError(f"unreadable {repo.hooks_dir.as_posix()}") from exc
    for path in entries:
        name = path.name
        if name.endswith(HOOK_SAMPLE_SUFFIX) or _skipped(name) or not path.is_file():
            continue
        hooks[_hook_key(repo, path)] = path
    return hooks


def _hook_commands(data: object) -> Iterator[tuple[str, str]]:
    """Every ``hooks.<event>[].hooks[].command`` string of a settings document."""
    if not isinstance(data, dict):
        return
    hooks = data.get("hooks")  # pyright: ignore[reportUnknownMemberType] -- JSON object
    if not isinstance(hooks, dict):
        return
    for event, groups in hooks.items():  # pyright: ignore[reportUnknownVariableType] -- JSON object
        if not isinstance(event, str) or not isinstance(groups, list):
            continue
        for group in groups:  # pyright: ignore[reportUnknownVariableType] -- JSON array
            if not isinstance(group, dict):
                continue
            inner = group.get("hooks")  # pyright: ignore[reportUnknownMemberType] -- JSON object
            if not isinstance(inner, list):
                continue
            for hook in inner:  # pyright: ignore[reportUnknownVariableType] -- JSON array
                if isinstance(hook, dict):
                    command = hook.get("command")  # pyright: ignore[reportUnknownMemberType] -- JSON object
                    if isinstance(command, str):
                        yield event, command


def _target_key(root: Path, resolved_root: Path, token: str) -> str | None:
    """The root-relative key of ``token`` when it names a file inside the root."""
    if not token:
        return None
    candidate = Path(token)
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        if not candidate.is_file():
            return None
        return candidate.resolve().relative_to(resolved_root).as_posix()
    except (OSError, ValueError):
        return None


def _command_tokens(command: str, root_posix: str) -> list[str]:
    """The words of a hook command, with ``$CLAUDE_PROJECT_DIR`` expanded.

    The variable becomes the root as a posix path before
    ``shlex.split(posix=True)``, so Windows separators cannot become escapes.
    A command that does not split (an open quote) has no words.
    """
    expanded = command
    for variable in PROJECT_DIR_VARS:
        expanded = expanded.replace(variable, root_posix)
    try:
        return shlex.split(expanded, posix=True)
    except ValueError:
        return []


def hook_targets(
    root: Path,
) -> tuple[dict[str, Path], tuple[str, ...], tuple[tuple[str, str], ...]]:
    """``HOOK_TARGETS``: ``(targets, unreadable settings, unresolved commands)``."""
    targets: dict[str, Path] = {}
    unreadable: list[str] = []
    unresolved: list[tuple[str, str]] = []
    root_posix = root.as_posix()
    resolved_root = root.resolve()
    for rel in SETTINGS_FILES:
        settings = root / rel
        if not settings.is_file():
            continue
        try:
            data: object = json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            unreadable.append(rel)
            continue
        for event, command in _hook_commands(data):
            tokens = _command_tokens(command, root_posix)
            keys = [
                key
                for key in (_target_key(root, resolved_root, token) for token in tokens)
                if key is not None
            ]
            for key in keys:
                targets[key] = root / key
            if not keys:
                unresolved.append((event, command))
    return targets, tuple(unreadable), tuple(unresolved)


def _lexical_key(root_posix: str, token: str) -> str | None:
    """The key a hook command word names, by text only (no file system)."""
    prefix = root_posix.rstrip("/") + "/"
    if token.startswith(prefix):
        return _key_join("", token[len(prefix) :])
    return _key_join("", token)


# -- IMPORT_CLOSURE --------------------------------------------------------------


def _key_parent(key: str | None) -> str | None:
    """The folder key of ``key`` (``""`` is the root); None above the root."""
    if key is None or key == "":
        return None
    return posixpath.dirname(key)


def _key_join(base: str | None, rel: str) -> str | None:
    """``base/rel`` as a normalized key; None when it leaves the root.

    An absolute ``rel``, a key above the root and a key under ``.git`` are
    all outside the work tree, so they give None.
    """
    if base is None or not rel or rel.startswith(("/", "\\")):
        return None
    if len(rel) > 1 and rel[1] == ":":
        return None
    joined = posixpath.normpath(posixpath.join(base, rel.replace("\\", "/")))
    if joined == ".":
        return ""
    if joined == ".." or joined.startswith("../") or joined.startswith("/"):
        return None
    if joined == ".git" or joined.startswith(".git/"):
        return None
    return joined


def _dotted(node: ast.expr) -> str | None:
    """``a.b.c`` for a name or an attribute chain; None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return f"{head}.{node.attr}" if head is not None else None
    return None


def _constant_str(node: ast.expr) -> str | None:
    """The value of a string literal, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


@dataclass(frozen=True)
class _PathScope:
    """What a path expression in one file can refer to."""

    file_key: str
    env: Mapping[str, ast.expr]


def _join_all(base: str | None, parts: Sequence[ast.expr]) -> str | None:
    """``base`` joined with each string literal of ``parts``; None on any other part."""
    key = base
    for part in parts:
        text = _constant_str(part)
        if text is None:
            return None
        key = _key_join(key, text)
    return key


def _eval_call(node: ast.Call, scope: _PathScope, depth: int) -> str | None:
    """The key of a call that builds or passes on a path."""
    if node.keywords:
        return None
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in PATH_SAME_METHODS:
        return _eval_path(func.value, scope, depth) if not node.args else None
    if isinstance(func, ast.Attribute) and func.attr == "joinpath":
        return _join_all(_eval_path(func.value, scope, depth), node.args)
    name = _dotted(func)
    if not node.args or name is None:
        return None
    first = _eval_path(node.args[0], scope, depth)
    if name in PATH_SAME_CALLS:
        return _join_all(first, node.args[1:])
    if name == "os.path.dirname" and len(node.args) == 1:
        return _key_parent(first)
    if name == "os.path.join":
        return _join_all(first, node.args[1:])
    return None


def _eval_path(node: ast.expr, scope: _PathScope, depth: int = 0) -> str | None:
    """The key a path expression names, or None when the checker cannot tell.

    Only ``__file__``, names assigned in the same file, ``.parent``,
    ``.parents[n]``, ``/ "text"`` and the calls in ``PATH_SAME_CALLS``,
    ``PATH_SAME_METHODS``, ``os.path.dirname``, ``os.path.join`` and
    ``joinpath`` are understood.
    """
    if depth > PATH_EXPR_DEPTH:
        return None
    depth += 1
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return scope.file_key
        bound = scope.env.get(node.id)
        return _eval_path(bound, scope, depth) if bound is not None else None
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        return _key_parent(_eval_path(node.value, scope, depth))
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "parents"
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, int)
        and not isinstance(node.slice.value, bool)
        and node.slice.value >= 0
    ):
        key = _eval_path(node.value.value, scope, depth)
        for _ in range(node.slice.value + 1):
            key = _key_parent(key)
        return key
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _join_all(_eval_path(node.left, scope, depth), [node.right])
    if isinstance(node, ast.Call):
        return _eval_call(node, scope, depth)
    return None


def _module_keys(base: str, module: str) -> list[str]:
    """The files ``import module`` can load from the folder ``base``."""
    parts = [part for part in module.split(".") if part]
    keys: list[str] = []
    for count in range(1, len(parts) + 1):
        stem = "/".join(parts[:count])
        for rel in (f"{stem}.py", f"{stem}/__init__.py"):
            key = _key_join(base, rel)
            if key is not None:
                keys.append(key)
    return keys


def _bindings(tree: ast.Module) -> dict[str, ast.expr]:
    """Each name assigned in the file, bound to its last assigned value."""
    env: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            env[node.targets[0].id] = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            env[node.target.id] = node.value
    return env


@dataclass(frozen=True)
class _ImportFacts:
    """What one module file imports, before the search folders are known."""

    folder: str | None
    #: The absolute module names the file imports.
    modules: frozenset[str]
    #: The ``sys.path`` folders the file inserts or appends, inside the root.
    path_bases: frozenset[str]
    #: The files a relative import or ``spec_from_file_location`` names.
    files: frozenset[str]


_NO_IMPORTS = _ImportFacts(
    folder=None, modules=frozenset(), path_bases=frozenset(), files=frozenset()
)


def _import_facts(key: str, text: str) -> _ImportFacts:
    """The imports of the module ``key`` (``IMPORT_CLOSURE``).

    A file that does not parse imports nothing.
    """
    try:
        tree = ast.parse(text, filename=key)
    except (SyntaxError, ValueError, UnicodeError):
        return _NO_IMPORTS
    scope = _PathScope(file_key=key, env=_bindings(tree))
    folder = _key_parent(key)
    bases: set[str] = set()
    modules: set[str] = set()
    anchored: set[tuple[str, str]] = set()
    files: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names = [alias.name for alias in node.names if alias.name != "*"]
            if node.level == 0 and node.module:
                modules.add(node.module)
                modules.update(f"{node.module}.{name}" for name in names)
            elif node.level > 0:
                anchor = folder
                for _ in range(node.level - 1):
                    anchor = _key_parent(anchor)
                if anchor is None:
                    continue
                stem = node.module or ""
                if stem:
                    anchored.add((anchor, stem))
                anchored.update(
                    (anchor, f"{stem}.{name}" if stem else name) for name in names
                )
        elif isinstance(node, ast.Call):
            name = _dotted(node.func) or ""
            if name.endswith("path.insert") and len(node.args) >= 2:
                base = _eval_path(node.args[1], scope)
                if base is not None:
                    bases.add(base)
            elif name.endswith("path.append") and len(node.args) == 1:
                base = _eval_path(node.args[0], scope)
                if base is not None:
                    bases.add(base)
            elif name.endswith("spec_from_file_location") and len(node.args) >= 2:
                loaded = _eval_path(node.args[1], scope)
                if loaded is not None and loaded.endswith(".py"):
                    files.add(loaded)
            elif name.endswith("import_module") and node.args:
                text_arg = _constant_str(node.args[0])
                if text_arg is not None and not text_arg.startswith("."):
                    modules.add(text_arg)
    for anchor, module in anchored:
        files.update(_module_keys(anchor, module))
    return _ImportFacts(
        folder=folder,
        modules=frozenset(modules),
        path_bases=frozenset(bases),
        files=frozenset(files),
    )


def import_closure(seeds: Iterable[str], read: Reader) -> set[str]:
    """``IMPORT_CLOSURE``: every file reached from ``seeds`` through imports.

    ``sys.path`` is one list for the whole process, so an absolute import in
    any module is searched in the folder of each seed (a script Python runs
    puts its own folder first) and in every ``sys.path`` folder any reached
    module adds, as well as in the module's own folder. The search repeats
    until no new file is found. The result holds the seeds that exist and
    every imported file that ``read`` finds.
    """
    facts: dict[str, _ImportFacts] = {}
    missing: set[str] = set()
    pending = set(seeds)
    bases: set[str] = set()
    for key in pending:
        folder = _key_parent(key)
        if folder is not None:
            bases.add(folder)
    while pending:
        for key in sorted(pending):
            text = read(key)
            if text is None:
                missing.add(key)
                continue
            facts[key] = _import_facts(key, text)
            bases.update(facts[key].path_bases)
        found: set[str] = set()
        for fact in facts.values():
            search = bases | ({fact.folder} if fact.folder is not None else set())
            found.update(fact.files)
            for base in search:
                for module in fact.modules:
                    found.update(_module_keys(base, module))
        pending = found - set(facts) - missing
    return set(facts)


def _disk_reader(root: Path) -> Reader:
    """A reader of the files under ``root``, matching the case of each name.

    Python imports by exact name, so ``import Helper`` never reads
    ``helper.py`` on a case-insensitive file system.

    Raises (from the reader):
        CheckerError: ``unreadable <key>`` for a file that exists but cannot be read.
    """
    listings: dict[str, frozenset[str]] = {}

    def names_in(folder: str) -> frozenset[str]:
        if folder not in listings:
            try:
                listings[folder] = frozenset(os.listdir(root / folder))
            except OSError:
                listings[folder] = frozenset()
        return listings[folder]

    def read(key: str) -> str | None:
        parts = key.split("/")
        for count, part in enumerate(parts):
            if part not in names_in("/".join(parts[:count])):
                return None
        path = root / key
        if not path.is_file():
            return None
        try:
            return path.read_bytes().decode("utf-8", errors="surrogateescape")
        except OSError as exc:
            raise CheckerError(f"unreadable {key}") from exc

    return read


def _python_seeds(keys: Iterable[str]) -> list[str]:
    """The ``.py`` keys inside the work tree, where ``IMPORT_CLOSURE`` starts."""
    return sorted(
        key for key in keys if key.endswith(".py") and not _outside_work_tree(key)
    )


def enumerate_set(repo: Repo) -> PathSet:
    """The current ``PATH_SET`` of the root, with its ``IMPORT_CLOSURE``."""
    files: dict[str, Path] = {}
    for rel in SET_FILES:
        path = repo.root / rel
        if path.is_file():
            files[rel] = path
    for folder in SET_FOLDERS:
        files.update(_walk_folder(repo.root, folder))
    hooks = git_hooks(repo)
    files.update(hooks)
    targets, unreadable, unresolved = hook_targets(repo.root)
    files.update(targets)
    for key in sorted(import_closure(_python_seeds(files), _disk_reader(repo.root))):
        files.setdefault(key, repo.root / key)
    return PathSet(
        files=files,
        unreadable=unreadable,
        unresolved=unresolved,
        hooks=frozenset(hooks),
    )


def in_static_set(key: str) -> bool:
    """True for a set file or a file under a set folder (hooks and targets aside)."""
    if key in SET_FILES:
        return True
    parts = PurePosixPath(key).parts
    if SKIP_DIR in parts or _skipped(key):
        return False
    return any(key.startswith(f"{folder}/") for folder in SET_FOLDERS)


def with_known_keys(
    repo: Repo, files: Mapping[str, Path], keys: Sequence[str]
) -> dict[str, Path]:
    """``files`` plus every recorded key still present on disk under the root.

    A hook target dropped from the settings, or a settings file that no longer
    parses, still has its recorded scripts compared.
    """
    merged = dict(files)
    for key in keys:
        if key in merged or _outside_work_tree(key):
            continue
        path = repo.root / key
        if path.is_file():
            merged[key] = path
    return merged


def sha256_files(files: Mapping[str, Path]) -> dict[str, str]:
    """The sha256 of each file's bytes."""
    hashes: dict[str, str] = {}
    for key in sorted(files):
        try:
            hashes[key] = hashlib.sha256(files[key].read_bytes()).hexdigest()
        except OSError as exc:
            raise CheckerError(f"unreadable {key}") from exc
    return hashes


# -- STATE_DIR -----------------------------------------------------------------


def _read_json(path: Path) -> object | None:
    """The parsed JSON of ``path``, or None when it cannot be read or parsed."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None


def write_json(
    path: Path, data: Mapping[str, object], *, exclusive: bool = False
) -> None:
    """Write ``data`` atomically: a temp file in the same folder, then a rename.

    With ``exclusive``, the file is published only when it does not exist yet
    (a hard link, which fails on an existing name), so two seeds cannot
    replace each other.

    Raises:
        CheckerError: ``state-exists <name>`` or ``unwritable <name>``.
    """
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
    except OSError as exc:
        raise CheckerError(f"unwritable {path.name}") from exc
    temp = Path(temp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            _publish_new(temp, path)
        else:
            os.replace(temp, path)
    except OSError as exc:
        raise CheckerError(f"unwritable {path.name}") from exc
    finally:
        if temp.exists():
            temp.unlink()


def _publish_new(temp: Path, path: Path) -> None:
    """Give ``temp`` the name ``path`` only if ``path`` does not exist."""
    try:
        os.link(temp, path)
    except FileExistsError as exc:
        raise CheckerError(f"state-exists {path.name}") from exc
    except OSError:
        if path.exists():
            raise CheckerError(f"state-exists {path.name}") from None
        os.replace(temp, path)


@dataclass(frozen=True)
class Entry:
    """One ``baseline.json`` file entry; ``hook`` marks a git hook."""

    sha256: str
    tag: str
    blob: str
    hook: bool = False


@dataclass(frozen=True)
class Baseline:
    """A readable ``baseline.json``."""

    commit: str | None
    files: dict[str, Entry]


def _as_object(data: object) -> JsonObject | None:
    """``data`` as a JSON object with string keys, or None."""
    if not isinstance(data, dict):
        return None
    out: JsonObject = {}
    for key, value in data.items():  # pyright: ignore[reportUnknownVariableType] -- JSON object
        if not isinstance(key, str):
            return None
        out[key] = value
    return out


def parse_baseline(data: object) -> Baseline | None:
    """``BASELINE_RULE`` document, or None when its shape or schema is wrong."""
    doc = _as_object(data)
    if doc is None or doc.get("schema") != BASELINE_SCHEMA:
        return None
    commit = doc.get("commit")
    raw_files = _as_object(doc.get("files"))
    if (commit is not None and not isinstance(commit, str)) or raw_files is None:
        return None
    files: dict[str, Entry] = {}
    for key, raw in raw_files.items():
        entry = _as_object(raw)
        if entry is None:
            return None
        digest, tag, blob = entry.get("sha256"), entry.get("tag"), entry.get("blob")
        hook = entry.get("hook", False)
        if not (
            isinstance(digest, str)
            and isinstance(tag, str)
            and isinstance(blob, str)
            and isinstance(hook, bool)
        ):
            return None
        if tag not in TAGS:
            return None
        files[key] = Entry(sha256=digest, tag=tag, blob=blob, hook=hook)
    return Baseline(commit=commit, files=files)


def _now() -> str:
    """The current UTC time, ISO-8601 to the second."""
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def build_baseline(
    repo: Repo, pathset: PathSet, *, commit: str | None, seeded: bool, by: str
) -> JsonObject:
    """``BASELINE_RULE``: the baseline document of the current ``PATH_SET``.

    A git hook entry also has ``"hook": true``, so ``check`` never reads a
    missing hook as a local-only file.
    """
    hashes = sha256_files(pathset.files)
    blobs = worktree_blobs(repo, pathset.files)
    index = index_blobs(repo)
    files: JsonObject = {}
    for key in sorted(hashes):
        entry: JsonObject = {
            "sha256": hashes[key],
            "tag": "tracked" if key in index else "local",
            "blob": blobs[key],
        }
        if key in pathset.hooks:
            entry["hook"] = True
        files[key] = entry
    return {
        "schema": BASELINE_SCHEMA,
        "commit": commit,
        "accepted_at": _now(),
        "accepted_by": by,
        "seeded": seeded,
        "files": files,
    }


@dataclass(frozen=True)
class Override:
    """One ``overrides.json`` entry."""

    path: str
    sha256: str
    expires: dt.date
    reason: str
    session: str


def load_overrides(state_dir: Path) -> list[Override] | None:
    """The overrides (empty when there is no file), or None when unreadable.

    The file is also unreadable when an entry breaks a limit that
    ``override add`` sets: a hash that is not 64 lowercase hex digits, or an
    expiry more than ``OVERRIDE_MAX_DAYS`` days after today. An expiry in the
    past is readable; ``check`` reports it as ``override_expired``.
    """
    path = state_dir / OVERRIDES_NAME
    latest = dt.date.today() + dt.timedelta(days=OVERRIDE_MAX_DAYS)
    if not path.exists():
        return []
    doc = _as_object(_read_json(path))
    if doc is None or doc.get("schema") != OVERRIDES_SCHEMA:
        return None
    raw_entries = doc.get("entries")
    if not isinstance(raw_entries, list):
        return None
    overrides: list[Override] = []
    for raw in raw_entries:  # pyright: ignore[reportUnknownVariableType] -- JSON array
        entry = _as_object(raw)
        if entry is None:
            return None
        fields = [
            entry.get(name)
            for name in ("path", "sha256", "expires", "reason", "session")
        ]
        if not all(isinstance(value, str) for value in fields):
            return None
        path_v, sha_v, expires_v, reason_v, session_v = (str(value) for value in fields)
        try:
            expires = dt.date.fromisoformat(expires_v)
        except ValueError:
            return None
        if not SHA256_RE.fullmatch(sha_v) or expires > latest:
            return None
        overrides.append(
            Override(
                path=path_v,
                sha256=sha_v,
                expires=expires,
                reason=reason_v,
                session=session_v,
            )
        )
    return overrides


def override_verdict(
    overrides: Sequence[Override], key: str, digest: str, today: dt.date
) -> str | None:
    """``OVERRIDE_RULE``: ``ok``, ``expired``, ``mismatch``, or None (no override)."""
    for_path = [item for item in overrides if item.path == key]
    if not for_path:
        return None
    same_hash = [item for item in for_path if item.sha256 == digest]
    if any(today <= item.expires for item in same_hash):
        return "ok"
    if same_hash:
        return "expired"
    return "mismatch"


def user_hashes() -> dict[str, str]:
    """The sha256 of each ``USER_FILES`` file that exists, keyed by its label."""
    hashes: dict[str, str] = {}
    for label in USER_FILES:
        path = Path(os.path.expanduser(label))
        if path.is_file():
            try:
                hashes[label] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                raise CheckerError(f"unreadable {label}") from exc
    return hashes


def user_lines(state_dir: Path) -> list[str]:
    """``USER_RULE`` advisory lines; they never change the exit code."""
    path = state_dir / USER_NAME
    if not path.exists():
        return ["user_config unknown"]
    doc = _as_object(_read_json(path))
    enrolled = _as_object(doc.get("files")) if doc is not None else None
    if doc is None or doc.get("schema") != USER_SCHEMA or enrolled is None:
        return [f"user_config unreadable {USER_NAME}"]
    try:
        current = user_hashes()
    except CheckerError as exc:
        return [f"user_config {exc.reason}"]
    deltas = [
        label for label in USER_FILES if enrolled.get(label) != current.get(label)
    ]
    return [f"user_config delta {label}" for label in deltas] or ["user_config ok"]


# -- commands ------------------------------------------------------------------


def _one_line(text: str) -> str:
    """``text`` with its line breaks turned into spaces."""
    return " ".join(text.splitlines())


def _emit(lines: Sequence[str]) -> None:
    """Print each line to stdout."""
    for line in lines:
        print(line)


# -- ENV_STEP: the uv environment (MEU-900, D-2 A) -------------------------------

#: The one ``.pth`` that uv writes and no ``RECORD`` owns, with its exact bytes.
ENV_PTH_ALLOWLIST: Mapping[str, frozenset[bytes]] = {
    "_virtualenv.pth": frozenset(
        {b"import _virtualenv", b"import _virtualenv\n", b"import _virtualenv\r\n"}
    ),
}
#: Module names that ``site`` imports at every start (Python ``site`` docs).
ENV_CUSTOMIZE_NAMES: frozenset[str] = frozenset({"sitecustomize", "usercustomize"})
ENV_VIRTUALENV_PY = "_virtualenv.py"
#: The ``_virtualenv.py`` copies that uv writes (sha256); another copy is an
#: advisory only, because each uv release may write new bytes (uv 0.12.5, 0.9.5).
ENV_VIRTUALENV_KNOWN: frozenset[str] = frozenset(
    {
        "cfb3db86aaa53bb62b5ff764970bec2d71c9228590a0ebec57f6ec926cc0bf1a",  # pragma: allowlist secret
        "6cf30c56faf2a55228914dbbd17f8088ed371ebb08f5e7fa6fd931f913fcaf1d",  # pragma: allowlist secret
    }
)
#: RECORD hash names the check accepts; PyPA forbids md5 and sha1.
ENV_RECORD_ALGORITHMS: frozenset[str] = frozenset(
    name for name in hashlib.algorithms_guaranteed if name not in {"md5", "sha1"}
)
ENV_LOCK_ANCHORS: tuple[str, ...] = ("uv.lock", "pyproject.toml")
ENV_READ_CHUNK = 1 << 20
_PEP503_RUN = re.compile(r"[-_.]+")


@dataclass(frozen=True)
class EnvReport:
    """``ENV_STEP``'s delta lines (stdout, counted) and advisory texts (stderr)."""

    deltas: tuple[str, ...]
    advisories: tuple[str, ...]


@dataclass(frozen=True)
class _Dist:
    """One installed ``*.dist-info`` folder."""

    name: str
    version: str
    info: Path


def _pep503(name: str) -> str:
    """``name`` normalized per PEP 503: lower case, ``-``/``_``/``.`` runs as ``-``."""
    return _PEP503_RUN.sub("-", name).lower()


def _env_sites(venv: Path) -> list[Path]:
    """The site folders of ``venv``: ``Lib/site-packages`` on Windows, else
    ``lib/python3.*/site-packages``."""
    if os.name == "nt":
        candidates = [venv / "Lib" / "site-packages"]
    else:
        candidates = sorted(venv.glob("lib/python3.*/site-packages"))
    return [site for site in candidates if site.is_dir()]


def _lock_versions(root: Path) -> dict[str, frozenset[str]] | None:
    """The ``uv.lock`` packages as {PEP 503 name: lock versions}, or None with no lock.

    An entry with no ``version`` (a dynamic workspace package) is in the lock
    with an empty version set, so its installed version is not compared.

    Raises:
        EnvToolMissing: no ``tomllib`` (Python 3.10, or blocked).
        CheckerError: ``env-lock-unreadable`` for a lock that is not TOML.
    """
    try:
        import tomllib  # noqa: PLC0415 - Python 3.11+; check still runs on 3.10
    except ImportError as exc:
        raise EnvToolMissing() from exc
    lock = root / "uv.lock"
    if not lock.is_file():
        return None
    try:
        data = tomllib.loads(lock.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise CheckerError("env-lock-unreadable uv.lock") from exc
    packages: object = data.get("package", [])
    versions: dict[str, set[str]] = {}
    if isinstance(packages, list):
        for package in packages:
            if not isinstance(package, dict):
                continue
            name: object = package.get("name")
            version: object = package.get("version")
            if not isinstance(name, str):
                continue
            found = versions.setdefault(_pep503(name), set())
            if isinstance(version, str):
                found.add(version)
    return {name: frozenset(found) for name, found in versions.items()}


def _dist_identity(info: Path) -> tuple[str, str]:
    """(``Name``, ``Version``) from ``METADATA``, else from the folder name."""
    stem = info.name[: -len(".dist-info")]
    fallback_name, _, fallback_version = stem.partition("-")
    name, version = "", ""
    try:
        text = (info / "METADATA").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    for line in text.splitlines():
        if not line.strip():
            break
        key, sep, value = line.partition(":")
        if not sep:
            continue
        if key.strip().lower() == "name" and not name:
            name = value.strip()
        elif key.strip().lower() == "version" and not version:
            version = value.strip()
    return name or fallback_name, version or fallback_version


def _file_digest(path: Path, algorithm: str) -> bytes:
    """The ``algorithm`` digest of ``path``'s bytes, read in chunks.

    Raises:
        CheckerError: ``env-unreadable <path>`` for a file that cannot be read.
    """
    digest = hashlib.new(algorithm)
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(ENV_READ_CHUNK), b""):
                digest.update(chunk)
    except OSError as exc:
        raise CheckerError(f"env-unreadable {path.as_posix()}") from exc
    return digest.digest()


def _record_hash_ok(path: Path, field: str) -> bool:
    """True when ``field`` (``<algorithm>=<urlsafe b64>``) is a known hash of ``path``.

    An unknown or forbidden algorithm, or an empty value, is not a match (fail
    closed).
    """
    algorithm, sep, value = field.partition("=")
    if not sep or not value or algorithm not in ENV_RECORD_ALGORITHMS:
        return False
    encoded = base64.urlsafe_b64encode(_file_digest(path, algorithm)).rstrip(b"=")
    return encoded.decode("ascii") == value.rstrip("=")


def _read_small(path: Path) -> bytes:
    """``path``'s bytes.

    Raises:
        CheckerError: ``env-unreadable <path>`` for a file that cannot be read.
    """
    try:
        return path.read_bytes()
    except OSError as exc:
        raise CheckerError(f"env-unreadable {path.as_posix()}") from exc


def _owned_key(path: Path) -> str:
    """The comparison key of an absolute path (normalized, case per platform)."""
    return os.path.normcase(os.path.normpath(path))


def _check_records(
    site: Path, dists: Sequence[_Dist], deltas: list[str], advisories: list[str]
) -> dict[str, str]:
    """Hash every ``RECORD`` row of ``dists``; return {owned path key: dist name}."""
    owned: dict[str, str] = {}
    for dist in dists:
        record = dist.info / "RECORD"
        try:
            text = record.read_text(encoding="utf-8")
        except FileNotFoundError:
            advisories.append(f"env_record_absent {dist.name}")
            continue
        except (OSError, UnicodeDecodeError) as exc:
            raise CheckerError(f"env-unreadable {record.as_posix()}") from exc
        for row in csv.reader(text.splitlines()):
            if not row or not row[0]:
                continue
            rel = row[0]
            target = Path(os.path.normpath(site / rel))
            owned[_owned_key(target)] = dist.name
            field = row[1] if len(row) > 1 else ""
            if not field:
                continue
            if not target.is_file():
                deltas.append(f"env_record_missing {dist.name} {rel}")
            elif not _record_hash_ok(target, field):
                deltas.append(f"env_hash_mismatch {dist.name} {rel}")
    return owned


def _owner(entry: Path, owned: Mapping[str, str]) -> str | None:
    """The dist that lists ``entry``, or for a folder any file under it."""
    key = _owned_key(entry)
    found = owned.get(key)
    if found is not None or not entry.is_dir():
        return found
    prefix = key + os.sep
    for path_key, name in owned.items():
        if path_key.startswith(prefix):
            return name
    return None


def _check_site(
    site: Path,
    lock: Mapping[str, frozenset[str]] | None,
    deltas: list[str],
    advisories: list[str],
) -> None:
    """``ENV_STEP`` parts 3 to 5 for one site folder."""
    dists = [
        _Dist(name=_pep503(name), version=version, info=info)
        for info in sorted(site.glob("*.dist-info"))
        if info.is_dir()
        for name, version in [_dist_identity(info)]
    ]
    owned = _check_records(site, dists, deltas, advisories)
    if lock is not None:
        for dist in dists:
            want = lock.get(dist.name)
            if want is None:
                advisories.append(f"env_extra {dist.name}=={dist.version}")
            elif want and dist.version not in want:
                deltas.append(
                    f"env_version_drift {dist.name} installed={dist.version} "
                    f"lock={','.join(sorted(want))}"
                )
    for pth in sorted(site.glob("*.pth")):
        owner = _owner(pth, owned)
        if owner is None:
            allowed = ENV_PTH_ALLOWLIST.get(pth.name)
            if allowed is None or _read_small(pth) not in allowed:
                deltas.append(f"env_unowned_pth {pth.name}")
        elif lock is not None and owner not in lock:
            deltas.append(f"env_foreign_pth {pth.name} {owner}")
    for entry in sorted(site.iterdir()):
        if entry.name.split(".", 1)[0] not in ENV_CUSTOMIZE_NAMES:
            continue
        owner = _owner(entry, owned)
        if owner is None:
            deltas.append(f"env_unowned_customize {entry.name}")
        elif lock is not None and owner not in lock:
            deltas.append(f"env_foreign_customize {entry.name} {owner}")
    shim = site / ENV_VIRTUALENV_PY
    if shim.is_file() and _owner(shim, owned) is None:
        sha = _file_digest(shim, "sha256").hex()
        if sha not in ENV_VIRTUALENV_KNOWN:
            advisories.append(
                f"env_virtualenv_unknown {ENV_VIRTUALENV_PY} sha256={sha}"
            )


def env_step(repo: Repo) -> EnvReport:
    """``ENV_STEP``: verify ``<root>/.venv`` against ``uv.lock`` and its RECORDs.

    No ``.venv`` with a ``pyvenv.cfg``: nothing is printed or counted.

    Raises:
        EnvToolMissing: an environment but no ``tomllib``.
        CheckerError: a lock, RECORD or file that cannot be read, or a git failure.
    """
    venv = repo.root / ".venv"
    if not (venv / "pyvenv.cfg").is_file():
        return EnvReport(deltas=(), advisories=())
    lock = _lock_versions(repo.root)
    deltas: list[str] = []
    advisories: list[str] = []
    if lock is None:
        advisories.append("env_lock_absent")
    for site in _env_sites(venv):
        _check_site(site, lock, deltas, advisories)
    head = head_commit(repo)
    if head is not None:
        changed = run_git(
            repo.root, "diff", "--name-only", head, "--", *ENV_LOCK_ANCHORS
        )
        advisories.extend(
            f"env_lock_modified {line.strip()}"
            for line in changed.splitlines()
            if line.strip()
        )
    return EnvReport(deltas=tuple(deltas), advisories=tuple(advisories))


def _emit_status(lines: list[str], unexplained: int, files: int) -> int:
    """Print ``lines`` and the one status line; return the ``check`` exit code."""
    if unexplained:
        _emit([*lines, f"agent_config_delta count={unexplained}"])
        return 1
    _emit([*lines, f"agent_config_ok files={files}"])
    return 0


def cmd_check(root_arg: Path | None) -> int:
    """``CHECK_RULE`` with ``SEED_RULE``, ``LOCAL_ONLY_RULE`` and ``OVERRIDE_RULE``."""
    repo = resolve_repo(root_arg if root_arg is not None else Path.cwd())
    pathset = enumerate_set(repo)
    lines = [
        f"hook_target unresolved {event} {_one_line(command)}"
        for event, command in pathset.unresolved
    ]
    unreadable = [f"settings_unreadable {rel}" for rel in pathset.unreadable]
    baseline_path = repo.state_dir / BASELINE_NAME
    if not baseline_path.exists():
        if not repo.is_main:
            _emit([*lines, "agent_config_no_baseline"])
            return 1
        if unreadable:
            _emit([*lines, *unreadable, "agent_config_not_seeded settings-unreadable"])
            return 1
        commit = head_commit(repo)
        document = build_baseline(
            repo, pathset, commit=commit, seeded=True, by="auto-seed"
        )
        write_json(baseline_path, document, exclusive=True)
        files = document["files"]
        count = len(files) if isinstance(files, dict) else 0
        seeded = f"agent_config_seeded files={count} commit={commit or 'none'}"
        _emit([*lines, seeded, *user_lines(repo.state_dir)])
        return 0
    baseline = parse_baseline(_read_json(baseline_path))
    if baseline is None:
        _emit([*lines, f"agent_config_state_unreadable {BASELINE_NAME}"])
        return 1
    compared, unexplained, files = _compare_baseline(
        repo, pathset, baseline, lines, unreadable
    )
    env = env_step(repo)
    for text in env.advisories:
        print(f"agent_config_advisory {text}", file=sys.stderr)
    return _emit_status([*compared, *env.deltas], unexplained + len(env.deltas), files)


def _hook_role_delta(was_hook: bool, is_hook: bool) -> str | None:
    """The delta kind of a present file whose git hook role changed, or None.

    A hook that git no longer runs is ``deleted``; a file that git now runs
    as a hook is ``added``.
    """
    if was_hook == is_hook:
        return None
    return "deleted" if was_hook else "added"


# Git's text test (``convert.c`` ``gather_stats``) counts DEL and every byte below
# 0x20 other than BS, HT, LF, FF, CR and ESC as non-printable; NUL is one of them.
_NON_PRINTABLE = re.compile(rb"[\x00-\x07\x0b\x0e-\x1a\x1c-\x1f\x7f]")
_EOL_ATTRS = ("text", "eol", "filter", "working-tree-encoding", "ident")


def _check_attrs(
    repo: Repo, keys: Sequence[str], *, cached: bool
) -> dict[str, dict[str, str]]:
    """The ``_EOL_ATTRS`` values of each key, from the index or the work tree.

    ``cached`` takes the in-tree ``.gitattributes`` from the index; otherwise
    git reads them from the work tree. Both also apply ``$GIT_DIR/info/attributes``,
    ``core.attributesFile`` and the system attributes.

    Raises:
        CheckerError: ``git-output check-attr`` when the output is malformed.
        GitCommandError: git exited non-zero.
    """
    args = [
        "check-attr",
        *(["--cached"] if cached else []),
        "--stdin",
        "-z",
        *_EOL_ATTRS,
    ]
    out = run_git(repo.root, *args, stdin="".join(f"{key}\0" for key in keys))
    fields = out.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 3:
        raise CheckerError("git-output check-attr")
    values: dict[str, dict[str, str]] = {}
    for at in range(0, len(fields), 3):
        path, name, value = fields[at : at + 3]
        values.setdefault(path, {})[name] = value
    return values


def _eol_attrs_ok(values: Mapping[str, str] | None) -> bool:
    """True when the attributes make git's check-in a plain CRLF-to-LF conversion."""
    if values is None:
        return False
    return (
        values.get("text") in ("set", "auto")
        and values.get("eol") == "lf"
        and all(
            values.get(name) in ("unspecified", "unset")
            for name in ("filter", "working-tree-encoding", "ident")
        )
    )


def _eol_only(
    repo: Repo, candidates: dict[str, tuple[Path, str]], index: Mapping[str, str]
) -> set[str]:
    """The candidate keys whose only difference from the baseline is CRLF line endings.

    ``candidates`` maps each key whose raw sha256 differs from its baseline
    entry to its file and the entry's blob; ``index`` is ``index_blobs``. A key
    qualifies only when (i) it is inside the work tree and its entry has a
    blob, (ii) the index stores that blob, (iii) both attribute resolutions
    give ``text`` set or auto, ``eol=lf`` and no filter, encoding or ident,
    (iv) the file holds no non-printable byte, (v) no CR is left after
    CRLF becomes LF, and (vi) the converted bytes hash, with no filters, to
    the baseline blob. Every case the rule cannot prove stays ``changed``.

    Raises:
        CheckerError: a git call failed or printed malformed output.
    """
    keys = sorted(
        key
        for key, (_path, blob) in candidates.items()
        if blob and not _outside_work_tree(key) and index.get(key) == blob
    )
    if not keys:
        return set()
    from_index = _check_attrs(repo, keys, cached=True)
    from_tree = _check_attrs(repo, keys, cached=False)
    accepted: set[str] = set()
    for key in keys:
        if not (
            _eol_attrs_ok(from_index.get(key)) and _eol_attrs_ok(from_tree.get(key))
        ):
            continue
        path, blob = candidates[key]
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if _NON_PRINTABLE.search(data):
            continue
        converted = data.replace(b"\r\n", b"\n")
        if b"\r" in converted:
            continue
        stored = run_git_bytes(
            repo.root, "hash-object", "--no-filters", "--stdin", stdin=converted
        )
        if stored.decode("ascii", errors="replace").strip() == blob:
            accepted.add(key)
    return accepted


def _compare_baseline(
    repo: Repo,
    pathset: PathSet,
    baseline: Baseline,
    lines: list[str],
    unreadable: list[str],
) -> tuple[list[str], int, int]:
    """The ``check`` comparison against a readable baseline.

    It prints nothing: it returns (the lines, the unexplained count, the set
    file count), and ``cmd_check`` adds the ``ENV_STEP`` lines and prints the
    one status line (``_emit_status``).

    A recorded git hook is not added back from disk: a hook file that git no
    longer runs (``core.hooksPath`` moved) is ``deleted``. The hook role is
    compared too, so a hook file that stays in the set by a set folder and
    that git no longer runs is ``deleted``, and a set file that git now runs
    as a hook is ``added``, though its bytes are the same.
    """
    known = sorted(key for key, entry in baseline.files.items() if not entry.hook)
    current = with_known_keys(repo, pathset.files, known)
    hashes = sha256_files(current)
    index = index_blobs(repo)
    head = head_commit(repo)
    tree = head_blobs(repo, head)
    deltas: list[tuple[str, str]] = []
    notes: list[str] = []
    candidates = {
        key: (current[key], entry.blob)
        for key, entry in baseline.files.items()
        if key in hashes and hashes[key] != entry.sha256
    }
    eol_only = _eol_only(repo, candidates, index) if candidates else set()
    for key in sorted(set(baseline.files) | set(hashes)):
        entry = baseline.files.get(key)
        digest = hashes.get(key)
        if entry is None:
            deltas.append(("added", key))
        elif digest is None:
            if (
                entry.hook
                or _outside_work_tree(key)
                or key in index
                or entry.tag == "tracked"
                or committed_since(repo, baseline.commit, head, key)
            ):
                deltas.append(("deleted", key))
            else:
                notes.append(f"absent {key}")
        else:
            if digest != entry.sha256:
                if key in eol_only:
                    notes.append(f"eol_only {key}")
                else:
                    deltas.append(("changed", key))
            role = _hook_role_delta(entry.hook, key in pathset.hooks)
            if role is not None:
                deltas.append((role, key))
    for key in sorted(baseline.files):
        blob = index.get(key)
        if (
            blob is not None
            and blob != tree.get(key)
            and blob != baseline.files[key].blob
        ):
            deltas.append(("staged", key))
    for key in sorted(index):
        if key not in baseline.files and key not in hashes and in_static_set(key):
            deltas.append(("staged", key))
    unexplained = len(unreadable)
    lines.extend(unreadable)
    overrides = load_overrides(repo.state_dir)
    if overrides is None:
        lines.append(f"agent_config_state_unreadable {OVERRIDES_NAME}")
        unexplained += 1
        overrides = []
    today = dt.date.today()
    for kind, key in deltas:
        lines.append(f"{kind} {key}")
        verdict = None
        if kind in ("changed", "added"):
            verdict = override_verdict(overrides, key, hashes[key], today)
        if verdict == "ok":
            lines.append(f"override_ok {key}")
            continue
        if verdict is not None:
            lines.append(f"override_{verdict} {key}")
        unexplained += 1
    lines.extend(notes)
    lines.extend(user_lines(repo.state_dir))
    return lines, unexplained, len(hashes)


def _dirty_set_paths(repo: Repo, pathset: PathSet) -> list[str]:
    """Tracked ``PATH_SET`` paths that differ from ``HEAD`` (index or work tree)."""
    out = run_git(
        repo.root,
        "status",
        "--porcelain=v1",
        "-z",
        "--ignored=no",
        "--untracked-files=no",
        "--no-renames",
    )
    dirty: list[str] = []
    for record in out.split("\0"):
        if len(record) < 4:
            continue
        path = record[3:]
        if in_static_set(path) or path in pathset.files:
            dirty.append(path)
    return sorted(dirty)


def cmd_accept(commit_arg: str, by: str) -> int:
    """``BASELINE_RULE`` refresh: rewrite the baseline from a clean ``HEAD``."""
    quote = by.strip()
    if not quote:
        raise UsageError("--by needs the human's quoted words")
    repo = resolve_repo(Path.cwd())
    head = head_commit(repo)
    try:
        wanted = run_git(
            repo.root, "rev-parse", "--verify", "-q", f"{commit_arg}^{{commit}}"
        ).strip()
    except GitCommandError:
        _emit([f"accept_refused unknown-commit {commit_arg}"])
        return 1
    if head is None or wanted != head:
        _emit([f"accept_refused not-head {wanted}"])
        return 1
    pathset = enumerate_set(repo)
    if pathset.unreadable:
        _emit(
            [f"accept_refused settings-unreadable {rel}" for rel in pathset.unreadable]
        )
        return 1
    dirty = _dirty_set_paths(repo, pathset)
    if dirty:
        _emit([f"accept_refused dirty {path}" for path in dirty])
        return 1
    document = build_baseline(repo, pathset, commit=head, seeded=False, by=quote)
    write_json(repo.state_dir / BASELINE_NAME, document)
    files = document["files"]
    count = len(files) if isinstance(files, dict) else 0
    _emit([f"agent_config_accepted files={count} commit={head}"])
    return 0


def _override_key(raw: str) -> str:
    """The posix key of an ``override add --path`` value; a glob is refused."""
    text = raw.replace("\\", "/").strip()
    if not text or any(char in GLOB_CHARS for char in text):
        raise UsageError(f"override path must be one exact file: {raw!r}")
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts or ":" in text:
        raise UsageError(f"override path must be root-relative: {raw!r}")
    return path.as_posix()


def _override_expiry(raw: str, today: dt.date) -> dt.date:
    """``--expires``: a date after today and at most ``OVERRIDE_MAX_DAYS`` ahead."""
    try:
        expires = dt.date.fromisoformat(raw)
    except ValueError as exc:
        raise UsageError(f"--expires must be YYYY-MM-DD: {raw!r}") from exc
    if not today < expires <= today + dt.timedelta(days=OVERRIDE_MAX_DAYS):
        raise UsageError(
            f"--expires must be after {today.isoformat()} and at most "
            f"{OVERRIDE_MAX_DAYS} days ahead: {raw}"
        )
    return expires


def cmd_override_add(
    path_arg: str, digest_arg: str, reason: str, session: str, expires_arg: str
) -> int:
    """``OVERRIDE_RULE``: append one exact-path, exact-hash, dated override."""
    key = _override_key(path_arg)
    digest = digest_arg.strip().lower()
    if not SHA256_RE.fullmatch(digest):
        raise UsageError("--sha256 must be 64 hex characters")
    if not reason.strip() or not session.strip():
        raise UsageError("--reason and --session must not be empty")
    today = dt.date.today()
    expires = _override_expiry(expires_arg, today)
    repo = resolve_repo(Path.cwd())
    if key in SET_FOLDERS or (repo.root / key).is_dir():
        raise UsageError(f"override path is a folder: {key}")
    if not (in_static_set(key) or key in enumerate_set(repo).files):
        raise UsageError(f"override path is not a PATH_SET file: {key}")
    overrides = load_overrides(repo.state_dir)
    if overrides is None:
        _emit([f"agent_config_state_unreadable {OVERRIDES_NAME}"])
        return 1
    entries: list[JsonObject] = [
        {
            "path": item.path,
            "sha256": item.sha256,
            "expires": item.expires.isoformat(),
            "reason": item.reason,
            "session": item.session,
        }
        for item in overrides
    ]
    entries.append(
        {
            "path": key,
            "sha256": digest,
            "expires": expires.isoformat(),
            "reason": reason.strip(),
            "session": session.strip(),
            "added_at": _now(),
        }
    )
    write_json(
        repo.state_dir / OVERRIDES_NAME,
        {"schema": OVERRIDES_SCHEMA, "entries": entries},
    )
    _emit([f"override_added {key} expires={expires.isoformat()}"])
    return 0


def cmd_override_list() -> int:
    """Print every override entry."""
    repo = resolve_repo(Path.cwd())
    overrides = load_overrides(repo.state_dir)
    if overrides is None:
        _emit([f"agent_config_state_unreadable {OVERRIDES_NAME}"])
        return 1
    if not overrides:
        _emit(["override_none"])
        return 0
    _emit(
        [
            f"override {item.path} sha256={item.sha256} "
            f"expires={item.expires.isoformat()} session={item.session} "
            f"reason={_one_line(item.reason)}"
            for item in overrides
        ]
    )
    return 0


def cmd_enroll_user(by: str) -> int:
    """``USER_RULE``: record the hashes of the user config files."""
    quote = by.strip()
    if not quote:
        raise UsageError("--by needs the human's quoted words")
    repo = resolve_repo(Path.cwd())
    hashes = user_hashes()
    document: JsonObject = {
        "schema": USER_SCHEMA,
        "enrolled_at": _now(),
        "enrolled_by": quote,
        "files": dict(hashes),
    }
    write_json(repo.state_dir / USER_NAME, document)
    _emit([f"user_config_enrolled files={len(hashes)}"])
    return 0


def cmd_snapshot(out: Path) -> int:
    """``CI_RULE`` snapshot: the current set hashes, no baseline needed."""
    repo = resolve_repo(Path.cwd())
    pathset = enumerate_set(repo)
    hashes = sha256_files(pathset.files)
    write_json(
        out,
        {
            "schema": SNAPSHOT_SCHEMA,
            "files": dict(hashes),
            "hooks": sorted(pathset.hooks),
        },
    )
    _emit([f"agent_config_snapshot files={len(hashes)}"])
    return 0


@dataclass(frozen=True)
class Snapshot:
    """A ``CI_RULE`` snapshot: the set hashes and which keys were git hooks."""

    files: dict[str, str]
    hooks: frozenset[str]


def _load_snapshot(path: Path) -> Snapshot:
    """The ``files`` map and the ``hooks`` list of a snapshot file."""
    doc = _as_object(_read_json(path))
    files = _as_object(doc.get("files")) if doc is not None else None
    if doc is None or doc.get("schema") != SNAPSHOT_SCHEMA or files is None:
        raise CheckerError("snapshot-unreadable")
    hashes: dict[str, str] = {}
    for key, value in files.items():
        if not isinstance(value, str):
            raise CheckerError("snapshot-unreadable")
        hashes[key] = value
    hooks = doc.get("hooks")
    if not isinstance(hooks, list):
        raise CheckerError("snapshot-unreadable")
    names: set[str] = set()
    for name in hooks:  # pyright: ignore[reportUnknownVariableType] -- JSON array
        if not isinstance(name, str):
            raise CheckerError("snapshot-unreadable")
        names.add(name)
    return Snapshot(files=hashes, hooks=frozenset(names))


def cmd_compare(before_path: Path) -> int:
    """``CI_RULE`` compare: every set path that changed since the snapshot.

    A snapshot git hook is not added back from disk: a hook file that git no
    longer runs (``core.hooksPath`` moved) is ``deleted``, as in ``check``,
    and so is the hook role of a file that stays in the set.
    """
    snapshot = _load_snapshot(before_path)
    before = snapshot.files
    repo = resolve_repo(Path.cwd())
    known = sorted(key for key in before if key not in snapshot.hooks)
    pathset = enumerate_set(repo)
    current = with_known_keys(repo, pathset.files, known)
    hashes = sha256_files(current)
    lines: list[str] = []
    for key in sorted(set(before) | set(hashes)):
        if key not in before:
            lines.append(f"added {key}")
        elif key not in hashes:
            lines.append(f"deleted {key}")
        else:
            if before[key] != hashes[key]:
                lines.append(f"changed {key}")
            role = _hook_role_delta(key in snapshot.hooks, key in pathset.hooks)
            if role is not None:
                lines.append(f"{role} {key}")
    if lines:
        _emit([*lines, f"agent_config_delta count={len(lines)}"])
        return 1
    _emit([f"agent_config_ok files={len(hashes)}"])
    return 0


def _workflow_property(text: str) -> str:
    """``text`` escaped as a workflow command property (``file=``).

    ``%`` goes first, so the other escapes are not escaped again.
    """
    for raw, escaped in (
        ("%", "%25"),
        ("\r", "%0D"),
        ("\n", "%0A"),
        (":", "%3A"),
        (",", "%2C"),
    ):
        text = text.replace(raw, escaped)
    return text


def _code_span(text: str) -> str:
    """``text`` as one Markdown code span on one line.

    A line break becomes the two characters ``\\n`` (or ``\\r``). The fence is
    one backtick longer than the longest backtick run in the text, and a
    space pads a text that starts or ends with a backtick.
    """
    text = text.replace("\r", "\\r").replace("\n", "\\n")
    runs = re.findall(r"`+", text)
    fence = "`" * (max((len(run) for run in runs), default=0) + 1)
    if text.startswith("`") or text.endswith("`"):
        text = f" {text} "
    return f"{fence}{text}{fence}"


def _tree_reader(repo: Repo, commit: str) -> tuple[frozenset[str], Reader]:
    """The file names in the tree of ``commit`` and a reader of those files."""
    out = run_git(
        repo.root, "ls-tree", "-r", "-z", "--name-only", "--full-tree", commit
    )
    names = frozenset(name for name in out.split("\0") if name)
    cache: dict[str, str] = {}

    def read(key: str) -> str | None:
        if key not in names:
            return None
        if key not in cache:
            cache[key] = run_git(repo.root, "show", f"{commit}:{key}")
        return cache[key]

    return names, read


def base_hook_code(repo: Repo, commit: str) -> set[str]:
    """The hook targets the settings of ``commit`` name, with their imports.

    The merge base is read from git, not from disk, so a pull request that
    deletes or renames a hook target still lists it. Words are matched by text
    (``_lexical_key``), because the files are not on disk.
    """
    names, read = _tree_reader(repo, commit)
    root_posix = repo.root.as_posix()
    targets: set[str] = set()
    for rel in SETTINGS_FILES:
        text = read(rel)
        if text is None:
            continue
        try:
            data: object = json.loads(text)
        except ValueError:
            continue
        for _event, command in _hook_commands(data):
            for token in _command_tokens(command, root_posix):
                key = _lexical_key(root_posix, token)
                if key and read(key) is not None:
                    targets.add(key)
    seeds = targets | {key for key in _python_seeds(names) if in_static_set(key)}
    return targets | import_closure(seeds, read)


def cmd_pr_diff(base: str) -> int:
    """``CI_RULE`` pr-diff: the set paths in ``git diff <base>...HEAD``.

    The set is the current ``PATH_SET`` with the static rules, plus the hook
    code that the merge base names (``base_hook_code``).
    """
    repo = resolve_repo(Path.cwd())
    out = run_git(
        repo.root, "diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD"
    )
    merge_base = run_git(repo.root, "merge-base", base, "HEAD").strip()
    pathset = enumerate_set(repo)
    tracked = set(pathset.files) | base_hook_code(repo, merge_base)
    changed = sorted(
        {
            path
            for path in out.split("\0")
            if path and (in_static_set(path) or path in tracked)
        }
    )
    if changed:
        markdown = [f"## Agent-config paths changed ({len(changed)})", ""]
        markdown.extend(f"- {_code_span(path)}" for path in changed)
    else:
        markdown = [
            "## Agent-config paths changed (0)",
            "",
            "No agent-config path changed.",
        ]
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with open(summary, "a", encoding="utf-8", newline="\n") as stream:
                stream.write("\n".join(markdown) + "\n")
        except OSError as exc:
            raise CheckerError("step-summary-unwritable") from exc
    _emit(
        [
            *markdown,
            *(
                f"::warning file={_workflow_property(path)}::agent-config path changed"
                for path in changed
            ),
        ]
    )
    return 0


# -- entry point ---------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """The command-line parser; no subcommand means ``check``."""
    parser = argparse.ArgumentParser(
        prog="agent_config_integrity.py",
        description="Check the agent and IDE configuration against its baseline (23.13).",
    )
    parser.set_defaults(command=None, root=None)
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="compare the set with the baseline (default)")
    check.add_argument(
        "--root", type=Path, help="the work tree to check (default: cwd)"
    )

    accept = sub.add_parser("accept", help="rewrite the baseline from a clean HEAD")
    accept.add_argument("--commit", required=True, help="the commit; must be HEAD")
    accept.add_argument("--by", required=True, help="the human's quoted words")

    override = sub.add_parser("override", help="add or list overrides")
    override_sub = override.add_subparsers(dest="override_command", required=True)
    add = override_sub.add_parser("add", help="explain one path at one hash")
    add.add_argument("--path", required=True, help="one exact PATH_SET file")
    add.add_argument("--sha256", required=True, help="the explained file hash")
    add.add_argument("--reason", required=True, help="why the change is accepted")
    add.add_argument("--session", required=True, help="the session that reviewed it")
    add.add_argument(
        "--expires", required=True, help="YYYY-MM-DD, at most 30 days ahead"
    )
    override_sub.add_parser("list", help="print every override")

    enroll = sub.add_parser("enroll-user", help="record the user config hashes")
    enroll.add_argument("--by", required=True, help="the human's quoted words")

    snapshot = sub.add_parser("snapshot", help="write the set hashes (CI)")
    snapshot.add_argument("--out", required=True, type=Path, help="the snapshot file")

    compare = sub.add_parser("compare", help="compare the set with a snapshot (CI)")
    compare.add_argument("--before", required=True, type=Path, help="the snapshot file")

    pr_diff = sub.add_parser("pr-diff", help="list the set paths a PR changes (CI)")
    pr_diff.add_argument("--base", required=True, help="the base commit")
    return parser


def _dispatch(args: argparse.Namespace, command: str) -> int:
    """Run the parsed ``command``."""
    if command == "check":
        root: Path | None = args.root
        return cmd_check(root)
    if command == "accept":
        return cmd_accept(str(args.commit), str(args.by))
    if command == "override":
        if args.override_command == "add":
            return cmd_override_add(
                str(args.path),
                str(args.sha256),
                str(args.reason),
                str(args.session),
                str(args.expires),
            )
        return cmd_override_list()
    if command == "enroll-user":
        return cmd_enroll_user(str(args.by))
    if command == "snapshot":
        return cmd_snapshot(Path(args.out))
    if command == "compare":
        return cmd_compare(Path(args.before))
    if command == "pr-diff":
        return cmd_pr_diff(str(args.base))
    raise UsageError(f"unknown command: {command}")


def _exit_code(code: object) -> int:
    """The process exit code argparse asked for."""
    if code is None:
        return 0
    return code if isinstance(code, int) else 2


def main(argv: Sequence[str] | None = None) -> int:
    """Parse ``argv`` and run the command; return the exit code."""
    parser = build_parser()
    try:
        args = parser.parse_args(None if argv is None else list(argv))
    except SystemExit as exc:
        return _exit_code(exc.code)
    command = str(args.command) if args.command is not None else "check"
    error_exit = 2 if command in EXIT2_COMMANDS else 1
    try:
        return _dispatch(args, command)
    except UsageError as exc:
        print(f"agent_config_usage {exc}", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        _emit(["agent_config_error git-timeout"])
        return error_exit
    except EnvToolMissing as exc:
        _emit([f"agent_config_error {exc.reason}"])
        return 2
    except CheckerError as exc:
        _emit([f"agent_config_error {exc.reason}"])
        return error_exit


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(errors="backslashreplace")  # pyright: ignore[reportAttributeAccessIssue] -- TextIOWrapper
    sys.exit(main())
