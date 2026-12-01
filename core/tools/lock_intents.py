#!/usr/bin/env python3
"""Lock files with intents (MEU-958): write the three lock files again, and list the changes.

The session result record (MEU-957) carries ``dependency_intents``: each one is an
explicit upgrade, an exclusion, an override or a security fix, for one package of one
lock (``uv``, ``ui`` or ``mcp-server``). At the candidate build of the replay land,
``regenerate`` starts from the lock files of the parent P and writes them again from the
merged manifests of the candidate C; ``changes`` lists each package whose version differs
between P and C, marked by the intent that explains it. The replay land runs the copy of
this tool in the main tree, never the copy in the candidate (AG6-D4).

Usage:
  uv run python tools/lock_intents.py regenerate --candidate C --parent P
      --snapshot S --out FILE [--record R]
  uv run python tools/lock_intents.py changes --candidate C --parent P [--record R]

Outputs:
  regenerate  ``lock_ok <changed packages>`` (exit 0), the change list as JSON in
              ``--out``; or one ``lock_bad:<reason>`` line (exit 1).
  changes     one row for each changed package: ``<lock> <package> <version in P>
              <version in C> <mark>``. The version is ``-`` where the lock has no
              package; the mark is ``intent:<id>`` or ``unexplained``. Exit 0, also
              with unexplained rows (AG6-D11).
  both        ``record_bad:intent:<id>`` (exit 2) for an intent that does not check,
              before any resolver runs; ``lock_bad:path`` (exit 1) for a candidate
              inside the main tree.

Refusals: ``lock_bad:uv_version``, ``lock_bad:node_version``, ``lock_bad:npm_version``,
``lock_bad:<lock>:<reason>`` (``parse``, ``resolver_exit_<n>``, ``check``, ``timeout``,
``start``, ``manifest``), ``lock_bad:uv:span``, ``lock_bad:uv:options`` and
``lock_bad:uv:intent_not_in_manifest:<id>``.

The resolvers run with a clean environment: no ``VIRTUAL_ENV``, no ``UV_*`` and no
``npm_config_*`` variable. They also read no user or global configuration (R1-F8): each
uv resolution call gets ``--config-file`` (a private file with the settings of the
candidate only), and each npm install gets ``--userconfig`` and ``--globalconfig`` (empty
private files) and ``--lockfile-version`` (the version of the lock of P, or 3). The
private files are in a temporary folder outside the candidate, removed after the call.
The tool uses no network itself; the resolvers do.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import cast

import jsonschema

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Constant Classification (MEU-958): the pinned versions are module constants (class P);
# the resolver argv is a module constant that the tests patch (class I).
TOOL_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_REL = ".agent/schemas/session-result.v1.json"
MAX_RECORD_BYTES = 256 * 1024
REQUIRED_VERSIONS: Mapping[str, str] = {
    "uv": "0.12.5",
    "node": "24.21.0",
    "npm": "11.19.0",
}
LOCK_NAMES = ("uv", "ui", "mcp-server")
LOCK_FILES: Mapping[str, str] = {
    "uv": "uv.lock",
    "ui": "ui/package-lock.json",
    "mcp-server": "mcp-server/package-lock.json",
}
NPM_FOLDERS: Mapping[str, str] = {"ui": "ui", "mcp-server": "mcp-server"}
NPM_DEPENDENCY_KEYS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)
PYPROJECT = "pyproject.toml"
UV_CONFIG = "uv.toml"
# The [tool.uv] keys that uv refuses in a uv.toml file (uv 0.12.5); uv reads them from the
# workspace pyproject.toml itself, also under --config-file (R1-F8).
UV_PROJECT_ONLY_KEYS = frozenset(
    {
        "build-backend",
        "conflicts",
        "default-groups",
        "dependency-groups",
        "dev-dependencies",
        "environments",
        "managed",
        "package",
        "required-environments",
        "sources",
        "workspace",
    }
)
NPM_LOCK_VERSIONS = frozenset({1, 2, 3})
NPM_NEW_LOCK_VERSION = 3
NPM_MARKER = "node_modules/"
RUNTIME_FOLDERS = (
    ".venv",
    "node_modules",
    "ui/node_modules",
    "mcp-server/node_modules",
)
UPGRADE_REASONS = frozenset({"upgrade", "security"})
MANIFEST_REASONS = frozenset({"exclusion", "override"})
RESOLVER_TIMEOUT_S = 1800
GIT_TIMEOUT_S = 120
EXIT_OK = 0
EXIT_BAD = 1
EXIT_RECORD = 2
ABSENT = "-"
OPTIONS_RE = re.compile(r"^\[options\]\n.*?(?=^\[|\Z)", re.MULTILINE | re.DOTALL)
VERSION_RE = re.compile(r"(?<![\d.])(\d+\.\d+\.\d+)(?![\d.])")
SPAN_DAYS_RE = re.compile(r"(\d+)\s*(day|days|week|weeks|hour|hours)")
SPAN_ISO_RE = re.compile(r"P(\d+)D")
PEP503_RE = re.compile(r"[-_.]+")
REQUIREMENT_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
JsonObject = dict[str, object]


def _default_argv(name: str) -> list[str]:
    """The argv prefix of a resolver: its full path when the PATH has it."""
    return [shutil.which(name) or name]


# The argv prefix of each resolver, read at call time (the tests patch it to a stub).
RESOLVER_ARGV: Mapping[str, Sequence[str]] = {
    "uv": _default_argv("uv"),
    "node": _default_argv("node"),
    "npm": _default_argv("npm"),
}


# ---------------------------------------------------------------------------
# Errors and data
# ---------------------------------------------------------------------------


class LockBad(Exception):
    """A refusal: ``reason`` follows ``lock_bad:``; the build fails (exit 1)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"lock_bad:{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class RecordBad(Exception):
    """A record that does not check: ``reason`` follows ``record_bad:`` (exit 2)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"record_bad:{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class Intent:
    """One checked dependency intent of the record."""

    ident: str
    lock: str
    package: str
    reason: str
    spec: str


@dataclass(frozen=True)
class Row:
    """One changed package: its lock, name, versions in P and C, and its mark."""

    lock: str
    package: str
    in_parent: str
    in_candidate: str
    mark: str

    def line(self) -> str:
        """The row as printed: five space-separated fields."""
        return f"{self.lock} {self.package} {self.in_parent} {self.in_candidate} {self.mark}"

    def as_json(self) -> dict[str, str]:
        """The row as one JSON object of the ``--out`` file."""
        return {
            "lock": self.lock,
            "package": self.package,
            "parent": self.in_parent,
            "candidate": self.in_candidate,
            "mark": self.mark,
        }


# ---------------------------------------------------------------------------
# The record: one intent parser for both verbs
# ---------------------------------------------------------------------------


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> JsonObject:
    """``object_pairs_hook``: a repeated key is a refusal, not a silent last-wins."""
    out: JsonObject = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key} repeats")
        out[key] = value
    return out


def _schema() -> JsonObject:
    """The record schema of this tool's own repository (the main tree on a land)."""
    path = TOOL_ROOT / SCHEMA_REL
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordBad("schema_missing", f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict):
        raise RecordBad("schema_missing", f"{path} is not a JSON object")
    return data


def _intent_token(items: object, index: object) -> str:
    """The id of intent ``index`` for a refusal token, or ``#<index>`` when it has none."""
    if isinstance(items, list) and isinstance(index, int) and 0 <= index < len(items):
        item = items[index]
        ident = item.get("id") if isinstance(item, dict) else None
        if isinstance(ident, str) and re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", ident
        ):
            return ident
    return f"#{index}"


def parse_intents(record: Path | None) -> list[Intent]:
    """The dependency intents of the record file ``record`` (none for ``None``).

    Raises:
        RecordBad: ``missing``, ``size``, ``json``, ``schema:root``,
            ``schema:dependency_intents`` or ``intent:<id>`` (an intent that the
            schema refuses, or an id that repeats).
    """
    if record is None:
        return []
    try:
        raw = record.read_bytes()
    except OSError as exc:
        raise RecordBad("missing", f"cannot read {record}: {exc}") from None
    if len(raw) > MAX_RECORD_BYTES:
        raise RecordBad("size", f"{record} has {len(raw)} bytes")
    try:
        data: object = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise RecordBad("json", f"{record}: {exc}") from None
    if not isinstance(data, dict):
        raise RecordBad("schema:root", f"{record} is not a JSON object")
    items = data.get("dependency_intents", [])
    schema = _schema()
    defs = schema.get("$defs")
    if not isinstance(defs, dict) or "intent" not in defs:
        raise RecordBad("schema_missing", "the schema has no intent form")
    wrapper: JsonObject = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "array",
        "maxItems": 64,
        "items": {"$ref": "#/$defs/intent"},
        "$defs": defs,
    }
    errors = sorted(
        jsonschema.Draft202012Validator(wrapper).iter_errors(items),
        key=lambda e: [str(part) for part in e.absolute_path],
    )
    if errors:
        path = list(errors[0].absolute_path)
        if path:
            raise RecordBad(
                f"intent:{_intent_token(items, path[0])}", errors[0].message[:300]
            )
        raise RecordBad("schema:dependency_intents", errors[0].message[:300])
    out: list[Intent] = []
    seen: set[str] = set()
    for item in items if isinstance(items, list) else []:
        ident = str(item["id"])
        if ident in seen:
            raise RecordBad(f"intent:{ident}", f"the intent id {ident} repeats")
        seen.add(ident)
        out.append(
            Intent(
                ident=ident,
                lock=str(item["lock"]),
                package=str(item["package"]),
                reason=str(item["reason"]),
                spec=str(item["spec"]),
            )
        )
    return out


# ---------------------------------------------------------------------------
# Processes: the clean environment, git and the resolvers
# ---------------------------------------------------------------------------


def clean_env(base: Mapping[str, str]) -> dict[str, str]:
    """``base`` without ``VIRTUAL_ENV``, any ``UV_*`` and any ``npm_config_*`` variable.

    The match is case-insensitive. Every other variable stays, so the Windows
    essentials (``SYSTEMROOT``, ``PATH``, ``TEMP``) reach the resolver.
    """
    out: dict[str, str] = {}
    for key, value in base.items():
        upper = key.upper()
        if (
            upper == "VIRTUAL_ENV"
            or upper.startswith("UV_")
            or upper.startswith("NPM_CONFIG_")
        ):
            continue
        out[key] = value
    return out


def _resolver_env() -> dict[str, str]:
    """The clean environment of one resolver call."""
    env = clean_env(os.environ)
    env["PYTHONUTF8"] = "1"
    return env


def _git_env() -> dict[str, str]:
    """The process environment without ``GIT_*`` variables."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run git in ``cwd``; the completed process (not checked)."""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=_git_env(),
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LockBad("git", f"git {' '.join(args)} failed to run: {exc}") from None


def _git_text(cwd: Path, *args: str) -> str:
    """The stripped standard output of a git call that must succeed."""
    proc = _git(cwd, *args)
    if proc.returncode != 0:
        raise LockBad(
            "git",
            f"git {' '.join(args)} exited {proc.returncode}: "
            f"{proc.stderr.decode('utf-8', 'replace').strip()}",
        )
    return proc.stdout.decode("utf-8", "replace").strip()


def _commit_of(cand: Path, rev: str, name: str) -> str:
    """The commit id that ``rev`` names in ``cand``."""
    proc = _git(cand, "rev-parse", "--verify", f"{rev}^{{commit}}")
    if proc.returncode != 0:
        raise LockBad("revision", f"{name} {rev} is not a commit in {cand}")
    return proc.stdout.decode("utf-8", "replace").strip()


def _blob(cand: Path, commit: str, rel: str) -> bytes | None:
    """The bytes of ``rel`` at ``commit``; ``None`` when the commit has no such file."""
    probe = _git(cand, "cat-file", "-e", f"{commit}:{rel}")
    if probe.returncode != 0:
        return None
    proc = _git(cand, "show", f"{commit}:{rel}")
    if proc.returncode != 0:
        raise LockBad("git", f"git show {commit}:{rel} exited {proc.returncode}")
    return proc.stdout


def _run(
    role: str, args: Sequence[str], cwd: Path
) -> subprocess.CompletedProcess[bytes]:
    """Run the resolver ``role`` with ``args`` in ``cwd`` under the clean environment.

    Raises:
        LockBad: ``<role>:start`` (it cannot start) or ``<role>:timeout``.
    """
    prefix = list(RESOLVER_ARGV[role])
    try:
        return subprocess.run(
            [*prefix, *args],
            cwd=str(cwd),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=_resolver_env(),
            timeout=RESOLVER_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise LockBad(
            f"{role}:timeout", f"{role} ran over {RESOLVER_TIMEOUT_S} s"
        ) from None
    except OSError as exc:
        raise LockBad(f"{role}:start", f"cannot run {role}: {exc}") from None


def _tail(proc: subprocess.CompletedProcess[bytes]) -> str:
    """The last part of the output of a failed resolver, for the detail line."""
    text = (proc.stderr or b"") + b"\n" + (proc.stdout or b"")
    return text.decode("utf-8", "replace").strip()[-600:]


@contextmanager
def _private_folder() -> Iterator[Path]:
    """A private temporary folder for the configuration files of one resolver step.

    The folder is outside the candidate and is removed when the step ends.

    Raises:
        LockBad: ``io`` (the folder cannot be made).
    """
    try:
        holder = tempfile.TemporaryDirectory(
            prefix="lock-intents-", ignore_cleanup_errors=True
        )
    except OSError as exc:
        raise LockBad("io", f"cannot make a private folder: {exc}") from None
    with holder as name:
        yield Path(name)


def _toml_key(key: str) -> str:
    """A TOML key, always quoted (a JSON string is a TOML basic string)."""
    return _toml_value(key)


def _toml_value(value: object) -> str:
    """The inline TOML form of one value that ``tomllib`` read.

    Raises:
        LockBad: ``uv:config`` (a value of a type that TOML does not have).
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, list):
        items: list[object] = list(value)
        return "[" + ", ".join(_toml_value(item) for item in items) + "]"
    if isinstance(value, dict):
        table: dict[object, object] = dict(value)
        return (
            "{"
            + ", ".join(
                f"{_toml_key(str(k))} = {_toml_value(v)}" for k, v in table.items()
            )
            + "}"
        )
    raise LockBad(
        "uv:config", f"a uv setting of type {type(value).__name__} cannot be written"
    )


def uv_config_text(cand: Path) -> str:
    """The text of the one settings file of the uv calls: the candidate's own settings.

    Without ``--config-file``, uv reads the first ``uv.toml`` or ``[tool.uv]`` table of
    the project folder or a folder above it, and the user and the system ``uv.toml``.
    With it, uv reads that file only (R1-F8). This text is the ``uv.toml`` of the
    candidate root as written, or else its ``[tool.uv]`` table without the keys that uv
    reads from ``pyproject.toml`` itself (``UV_PROJECT_ONLY_KEYS``).

    Raises:
        LockBad: ``uv:config`` (the settings cannot be read or written).
    """
    own = cand / UV_CONFIG
    try:
        if own.is_file():
            return own.read_text(encoding="utf-8")
        data = tomllib.loads((cand / PYPROJECT).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise LockBad(
            "uv:config", f"cannot read the uv settings of {cand}: {exc}"
        ) from None
    tool = data.get("tool", {})
    table: object = tool.get("uv", {}) if isinstance(tool, dict) else {}
    if not isinstance(table, dict):
        raise LockBad("uv:config", f"[tool.uv] of {PYPROJECT} is not a table")
    settings: dict[object, object] = dict(table)
    return "".join(
        f"{_toml_key(str(key))} = {_toml_value(value)}\n"
        for key, value in settings.items()
        if key not in UV_PROJECT_ONLY_KEYS
    )


def npm_lock_version(lock: str, data: bytes | None) -> int:
    """The ``lockfileVersion`` of the lock of P; ``NPM_NEW_LOCK_VERSION`` for no lock.

    Raises:
        LockBad: ``<lock>:parse`` (the lock is not JSON, or has no version 1, 2 or 3).
    """
    if data is None:
        return NPM_NEW_LOCK_VERSION
    try:
        parsed: object = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise LockBad(
            f"{lock}:parse", f"{LOCK_FILES[lock]} of P does not parse: {exc}"
        ) from None
    version = parsed.get("lockfileVersion") if isinstance(parsed, dict) else None
    if (
        isinstance(version, bool)
        or not isinstance(version, int)
        or version not in NPM_LOCK_VERSIONS
    ):
        raise LockBad(
            f"{lock}:parse",
            f"{LOCK_FILES[lock]} of P has the lockfileVersion {version!r}",
        )
    return version


def check_versions(cwd: Path) -> None:
    """Check ``uv``, ``node`` and ``npm`` against ``REQUIRED_VERSIONS``.

    Raises:
        LockBad: ``<role>_version`` for the first tool that is missing or differs.
    """
    for role in ("uv", "node", "npm"):
        try:
            proc = _run(role, ["--version"], cwd)
        except LockBad as exc:
            raise LockBad(f"{role}_version", exc.detail) from None
        found = VERSION_RE.search(proc.stdout.decode("utf-8", "replace"))
        if (
            proc.returncode != 0
            or found is None
            or found.group(1) != REQUIRED_VERSIONS[role]
        ):
            raise LockBad(
                f"{role}_version",
                f"{role} must be {REQUIRED_VERSIONS[role]}; got "
                f"{proc.stdout.decode('utf-8', 'replace').strip() or _tail(proc)!r}",
            )


# ---------------------------------------------------------------------------
# The lock files
# ---------------------------------------------------------------------------


def _normalize(lock: str, name: str) -> str:
    """The comparison form of a package name (PEP 503 for ``uv``, as is for npm)."""
    return PEP503_RE.sub("-", name).lower() if lock == "uv" else name


def _join(versions: set[str]) -> str:
    return ",".join(sorted(versions))


def uv_versions(data: bytes) -> dict[str, str]:
    """The ``name -> version`` map of a ``uv.lock`` (versions of one name joined by comma).

    Raises:
        LockBad: ``uv:parse`` (the bytes are not a lock file of packages).
    """
    try:
        parsed = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise LockBad("uv:parse", f"uv.lock does not parse: {exc}") from None
    packages = parsed.get("package", [])
    if not isinstance(packages, list):
        raise LockBad("uv:parse", "uv.lock has no package list")
    found: dict[str, set[str]] = {}
    for item in packages:
        if not isinstance(item, dict):
            raise LockBad("uv:parse", "uv.lock has a package that is not a table")
        name, version = item.get("name"), item.get("version")
        if not isinstance(name, str):
            raise LockBad("uv:parse", "uv.lock has a package without a name")
        if version is None:
            continue
        if not isinstance(version, str):
            raise LockBad("uv:parse", f"uv.lock has a bad version for {name}")
        found.setdefault(_normalize("uv", name), set()).add(version)
    return {name: _join(versions) for name, versions in found.items()}


def _add_npm_version(
    lock: str, found: dict[str, set[str]], path: str, entry: dict[object, object]
) -> None:
    """Add the version of the install ``path`` to ``found``; skip an entry with no version.

    Raises:
        LockBad: ``<lock>:parse`` (the version is not a string).
    """
    version = entry.get("version")
    if version is None:
        return
    if not isinstance(version, str):
        raise LockBad(
            f"{lock}:parse", f"{LOCK_FILES[lock]} has a bad version for {path}"
        )
    found.setdefault(path.rsplit(NPM_MARKER, 1)[1], set()).add(version)


def _npm_v1_versions(lock: str, tree: object) -> dict[str, str]:
    """The ``name -> version`` map of the ``dependencies`` tree of a v1 lock (R2-F3).

    A nested entry is installed under its parent, so it gets the install path that the
    ``packages`` table of v2 gives it (``node_modules/<parent>/node_modules/<child>``).
    ``requires`` holds ranges, not installs, and is not read.

    Raises:
        LockBad: ``<lock>:parse`` (a ``dependencies`` value is not an object, or a
            version is not a string).
    """
    found: dict[str, set[str]] = {}
    pending: list[tuple[str, object]] = [("", tree)]
    while pending:
        prefix, table = pending.pop()
        if not isinstance(table, dict):
            where = f" under {prefix.rstrip('/')}" if prefix else ""
            raise LockBad(
                f"{lock}:parse",
                f"{LOCK_FILES[lock]} has a dependencies value{where} that is not an object",
            )
        entries = cast(dict[object, object], table)
        for name, entry in entries.items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            path = f"{prefix}{NPM_MARKER}{name}"
            item = cast(dict[object, object], entry)
            _add_npm_version(lock, found, path, item)
            nested = item.get("dependencies")
            if nested is not None:
                pending.append((f"{path}/", nested))
    return {name: _join(versions) for name, versions in found.items()}


def npm_versions(lock: str, data: bytes) -> dict[str, str]:
    """The ``name -> version`` map of a ``package-lock.json`` (all installs of a name).

    A lock with a ``packages`` table (v2, v3) is read from that table only; a lock
    without one (v1) is read from its ``dependencies`` tree.

    Raises:
        LockBad: ``<lock>:parse`` (the bytes are not a lock file of packages).
    """
    try:
        parsed: object = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise LockBad(
            f"{lock}:parse", f"{LOCK_FILES[lock]} does not parse: {exc}"
        ) from None
    if not isinstance(parsed, dict):
        raise LockBad(f"{lock}:parse", f"{LOCK_FILES[lock]} is not a JSON object")
    if "packages" not in parsed and "dependencies" in parsed:
        return _npm_v1_versions(lock, parsed["dependencies"])
    packages = parsed.get("packages", {})
    if not isinstance(packages, dict):
        raise LockBad(f"{lock}:parse", f"{LOCK_FILES[lock]} has no packages table")
    found: dict[str, set[str]] = {}
    for key, value in packages.items():
        if (
            not isinstance(key, str)
            or NPM_MARKER not in key
            or not isinstance(value, dict)
        ):
            continue
        _add_npm_version(lock, found, key, cast(dict[object, object], value))
    return {name: _join(versions) for name, versions in found.items()}


def lock_versions(lock: str, data: bytes | None) -> dict[str, str]:
    """The version map of one lock; empty for a lock that does not exist."""
    if data is None:
        return {}
    return uv_versions(data) if lock == "uv" else npm_versions(lock, data)


def build_rows(
    intents: Sequence[Intent],
    before: Mapping[str, Mapping[str, str]],
    after: Mapping[str, Mapping[str, str]],
) -> list[Row]:
    """One row for each package whose version differs; none for an unchanged one."""
    rows: list[Row] = []
    for lock in LOCK_NAMES:
        old, new = before.get(lock, {}), after.get(lock, {})
        for package in sorted(set(old) | set(new)):
            if old.get(package) == new.get(package):
                continue
            mark = "unexplained"
            for intent in intents:
                if intent.lock == lock and _normalize(lock, intent.package) == package:
                    mark = f"intent:{intent.ident}"
                    break
            rows.append(
                Row(
                    lock,
                    package,
                    old.get(package, ABSENT),
                    new.get(package, ABSENT),
                    mark,
                )
            )
    return rows


def _read_lock_versions(
    cand: Path, parent: str, *, from_candidate: bool
) -> dict[str, dict[str, str]]:
    """The version map of each lock in P, or in the working files of the candidate."""
    out: dict[str, dict[str, str]] = {}
    for lock in LOCK_NAMES:
        rel = LOCK_FILES[lock]
        if from_candidate:
            path = cand / rel
            try:
                data: bytes | None = path.read_bytes() if path.is_file() else None
            except OSError as exc:
                raise LockBad(f"{lock}:parse", f"cannot read {path}: {exc}") from None
        else:
            data = _blob(cand, parent, rel)
        out[lock] = lock_versions(lock, data)
    return out


# ---------------------------------------------------------------------------
# The cutoff of uv.lock and the options block
# ---------------------------------------------------------------------------


def _span(pyproject: Path) -> timedelta:
    """The ``exclude-newer`` span of ``pyproject.toml`` (``7 days`` or ``P7D``).

    Raises:
        LockBad: ``uv:span`` (the file or the setting is missing, or has another form).
    """
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise LockBad("uv:span", f"cannot read {pyproject}: {exc}") from None
    tool = data.get("tool", {})
    uv = tool.get("uv", {}) if isinstance(tool, dict) else {}
    text = uv.get("exclude-newer") if isinstance(uv, dict) else None
    if not isinstance(text, str):
        raise LockBad("uv:span", f"{pyproject} has no [tool.uv] exclude-newer span")
    text = text.strip()
    iso = SPAN_ISO_RE.fullmatch(text)
    if iso is not None:
        return timedelta(days=int(iso.group(1)))
    found = SPAN_DAYS_RE.fullmatch(text)
    if found is None:
        raise LockBad(
            "uv:span", f"exclude-newer {text!r} is not a span of days or weeks"
        )
    count, unit = int(found.group(1)), found.group(2)
    if unit.startswith("week"):
        return timedelta(weeks=count)
    if unit.startswith("hour"):
        return timedelta(hours=count)
    return timedelta(days=count)


def cutoff(cand: Path, parent: str, snapshot: str) -> str:
    """The ``--exclude-newer`` date: the later committer date of P and S, minus the span.

    The committer dates are read in UTC; the result is ``YYYY-MM-DDTHH:MM:SSZ``.
    """
    dates = [
        datetime.fromtimestamp(
            int(_git_text(cand, "log", "-1", "--format=%ct", rev)), timezone.utc
        )
        for rev in (parent, snapshot)
    ]
    when = max(dates) - _span(cand / PYPROJECT)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _options_block(text: str) -> str | None:
    """The ``[options]`` table of a ``uv.lock`` text, or ``None``."""
    found = OPTIONS_RE.search(text)
    return found.group(0) if found else None


def restore_options(parent_text: str, new_text: str) -> str:
    """``new_text`` with the ``[options]`` block of ``parent_text`` put back.

    Raises:
        LockBad: ``uv:options`` (the new lock has no block where P has one).
    """
    old, new = _options_block(parent_text), _options_block(new_text)
    if old is None and new is None:
        return new_text
    if new is None:
        raise LockBad("uv:options", "the new uv.lock has no [options] block to restore")
    replacement = old if old is not None else ""
    return new_text.replace(new, replacement, 1)


# ---------------------------------------------------------------------------
# Manifests
# ---------------------------------------------------------------------------


def _pyproject_strings(node: object) -> list[str]:
    """Every string of a parsed ``pyproject.toml`` (requirement lists included)."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [s for item in node for s in _pyproject_strings(item)]
    if isinstance(node, dict):
        return [s for item in node.values() for s in _pyproject_strings(item)]
    return []


def check_uv_manifest(cand: Path, intents: Sequence[Intent]) -> None:
    """Each ``exclusion`` or ``override`` intent of ``uv`` is in a manifest of C.

    Raises:
        LockBad: ``uv:intent_not_in_manifest:<id>`` for the first that is not.
    """
    wanted = [i for i in intents if i.lock == "uv" and i.reason in MANIFEST_REASONS]
    if not wanted:
        return
    try:
        data = tomllib.loads((cand / PYPROJECT).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise LockBad(
            "uv:manifest", f"cannot read {PYPROJECT} of the candidate: {exc}"
        ) from None
    strings = _pyproject_strings(data)
    for intent in wanted:
        want = _normalize("uv", intent.package)
        found = False
        for text in strings:
            name = REQUIREMENT_NAME_RE.match(text.strip())
            if (
                name is not None
                and _normalize("uv", name.group(0)) == want
                and intent.spec.replace(" ", "") in text.replace(" ", "")
            ):
                found = True
                break
        if not found:
            raise LockBad(
                f"uv:intent_not_in_manifest:{intent.ident}",
                f"{intent.package}{intent.spec} is in no requirement of {PYPROJECT}",
            )


def _manifest_has(manifest: Path, package: str, spec: str) -> bool:
    """Whether ``package.json`` holds ``package`` with the range ``spec``."""
    try:
        data: object = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    for key in NPM_DEPENDENCY_KEYS:
        table = data.get(key)
        if isinstance(table, dict) and table.get(package) == spec:
            return True
    return False


# ---------------------------------------------------------------------------
# Regenerate
# ---------------------------------------------------------------------------


def _check_candidate(cand: Path) -> Path:
    """The resolved candidate: a folder outside the main tree with no runtime in it.

    Raises:
        LockBad: ``path`` (not a folder, or inside the main tree) or ``path:<rel>``
            (a ``.venv`` or ``node_modules`` folder is there).
    """
    resolved = cand.resolve()
    if not resolved.is_dir():
        raise LockBad("path", f"{cand} is not a folder")
    root = TOOL_ROOT.resolve()
    if resolved == root or root in resolved.parents:
        raise LockBad("path", f"{resolved} is inside the main tree {root}")
    for rel in RUNTIME_FOLDERS:
        if (resolved / rel).exists():
            raise LockBad(
                f"path:{rel}", f"{resolved / rel} exists; the runtime must be clean"
            )
    return resolved


def _write(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as exc:
        raise LockBad("io", f"cannot write {path}: {exc}") from None


def _regenerate_uv(
    cand: Path, parent: str, snapshot: str, intents: Sequence[Intent]
) -> None:
    """Write ``uv.lock`` again from the lock of P and check it.

    Both uv calls read the settings of the candidate only (``uv_config_text``), never a
    user or a system ``uv.toml`` (R1-F8).
    """
    base = _blob(cand, parent, LOCK_FILES["uv"])
    if base is None:
        raise LockBad("uv:parse", f"P has no {LOCK_FILES['uv']}")
    base_text = base.decode("utf-8", "replace")
    check_uv_manifest(cand, intents)
    when = cutoff(cand, parent, snapshot)
    settings = uv_config_text(cand)
    _write(cand / LOCK_FILES["uv"], base)
    with _private_folder() as private:
        config = private / UV_CONFIG
        _write(config, settings.encode("utf-8"))
        isolated = ["--config-file", str(config)]
        args = ["lock", "--exclude-newer", when, *isolated]
        for intent in intents:
            if intent.lock == "uv" and intent.reason in UPGRADE_REASONS:
                args += ["--upgrade-package", f"{intent.package}{intent.spec}"]
        proc = _run("uv", args, cand)
        if proc.returncode != 0:
            raise LockBad(f"uv:resolver_exit_{proc.returncode}", _tail(proc))
        path = cand / LOCK_FILES["uv"]
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise LockBad("uv:parse", f"cannot read the new uv.lock: {exc}") from None
        uv_versions(text.encode("utf-8"))
        restored = restore_options(base_text, text)
        _write(path, restored.encode("utf-8"))
        uv_versions(restored.encode("utf-8"))
        check = _run("uv", ["lock", "--check", *isolated], cand)
    if check.returncode != 0:
        raise LockBad(
            "uv:check", f"uv lock --check exited {check.returncode}: {_tail(check)}"
        )


def _regenerate_npm(
    cand: Path, parent: str, lock: str, intents: Sequence[Intent]
) -> None:
    """Write one ``package-lock.json`` again from the lock of P.

    npm reads the ``.npmrc`` of the project folder and its own built-in file only: the
    user and the global configuration are empty private files, and the lock format is
    pinned to the format of the lock of P (R1-F8).
    """
    folder = cand / NPM_FOLDERS[lock]
    manifest = folder / "package.json"
    if not manifest.is_file():
        return
    base = _blob(cand, parent, LOCK_FILES[lock])
    version = npm_lock_version(lock, base)
    if base is not None:
        _write(cand / LOCK_FILES[lock], base)
    with _private_folder() as private:
        user, globalrc = private / "user.npmrc", private / "global.npmrc"
        _write(user, b"")
        _write(globalrc, b"")
        args = [
            "install",
            "--package-lock-only",
            "--ignore-scripts",
            f"--userconfig={user}",
            f"--globalconfig={globalrc}",
            f"--lockfile-version={version}",
        ]
        for intent in intents:
            if (
                intent.lock == lock
                and intent.reason in UPGRADE_REASONS
                and _manifest_has(manifest, intent.package, intent.spec)
            ):
                args.append(f"{intent.package}@{intent.spec}")
        proc = _run("npm", args, folder)
    if proc.returncode != 0:
        raise LockBad(f"{lock}:resolver_exit_{proc.returncode}", _tail(proc))
    try:
        data = (cand / LOCK_FILES[lock]).read_bytes()
    except OSError as exc:
        raise LockBad(
            f"{lock}:parse", f"cannot read the new {LOCK_FILES[lock]}: {exc}"
        ) from None
    npm_versions(lock, data)


def _snapshot(cand: Path) -> dict[str, bytes | None]:
    """The bytes of each lock file of the candidate (``None`` for an absent one)."""
    out: dict[str, bytes | None] = {}
    for rel in LOCK_FILES.values():
        path = cand / rel
        try:
            out[rel] = path.read_bytes() if path.is_file() else None
        except OSError:
            out[rel] = None
    return out


def _restore(cand: Path, saved: Mapping[str, bytes | None]) -> None:
    """Put the lock files back after a refusal (best effort; a failure is reported)."""
    for rel, data in saved.items():
        path = cand / rel
        try:
            if data is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(data)
        except OSError as exc:
            print(f"  cannot restore {path}: {exc}", file=sys.stderr)


def cmd_regenerate(args: argparse.Namespace) -> int:
    """``regenerate``: write the three lock files in the candidate and the change list."""
    intents = parse_intents(Path(args.record) if args.record else None)
    cand = _check_candidate(Path(args.candidate))
    parent = _commit_of(cand, args.parent, "parent")
    snapshot = _commit_of(cand, args.snapshot, "snapshot")
    check_versions(cand)
    saved = _snapshot(cand)
    try:
        _regenerate_uv(cand, parent, snapshot, intents)
        for lock in NPM_FOLDERS:
            _regenerate_npm(cand, parent, lock, intents)
        rows = build_rows(
            intents,
            _read_lock_versions(cand, parent, from_candidate=False),
            _read_lock_versions(cand, parent, from_candidate=True),
        )
    except LockBad:
        _restore(cand, saved)
        raise
    out = Path(args.out)
    _write(
        out,
        (json.dumps([row.as_json() for row in rows], indent=2) + "\n").encode("utf-8"),
    )
    print(f"lock_ok {len(rows)}", flush=True)
    return EXIT_OK


def cmd_changes(args: argparse.Namespace) -> int:
    """``changes``: print one row for each package whose version differs between P and C."""
    intents = parse_intents(Path(args.record) if args.record else None)
    cand = _check_candidate_path_only(Path(args.candidate))
    parent = _commit_of(cand, args.parent, "parent")
    rows = build_rows(
        intents,
        _read_lock_versions(cand, parent, from_candidate=False),
        _read_lock_versions(cand, parent, from_candidate=True),
    )
    for row in rows:
        print(row.line(), flush=True)
    return EXIT_OK


def _check_candidate_path_only(cand: Path) -> Path:
    """The resolved candidate for ``changes``: outside the main tree (no runtime check)."""
    resolved = cand.resolve()
    if not resolved.is_dir():
        raise LockBad("path", f"{cand} is not a folder")
    root = TOOL_ROOT.resolve()
    if resolved == root or root in resolved.parents:
        raise LockBad("path", f"{resolved} is inside the main tree {root}")
    return resolved


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """The argument parser of the two verbs (no abbreviation of an option)."""
    parser = argparse.ArgumentParser(
        prog="lock_intents",
        description="Write the lock files again from the merged manifests; list the changes.",
        allow_abbrev=False,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    regen = sub.add_parser(
        "regenerate",
        help="Write uv.lock and the two package locks again",
        allow_abbrev=False,
    )
    regen.add_argument("--candidate", required=True)
    regen.add_argument("--parent", required=True)
    regen.add_argument("--snapshot", required=True)
    regen.add_argument("--record")
    regen.add_argument("--out", required=True)
    regen.set_defaults(handler=cmd_regenerate)
    changes = sub.add_parser(
        "changes", help="List each package whose version changed", allow_abbrev=False
    )
    changes.add_argument("--candidate", required=True)
    changes.add_argument("--parent", required=True)
    changes.add_argument("--record")
    changes.set_defaults(handler=cmd_changes)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one verb; print its result token and return its exit code."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        code: int = args.handler(args)
        return code
    except RecordBad as exc:
        print(f"record_bad:{exc.reason}", flush=True)
        if exc.detail:
            print(f"  {exc.detail}", file=sys.stderr)
        return EXIT_RECORD
    except LockBad as exc:
        print(f"lock_bad:{exc.reason}", flush=True)
        if exc.detail:
            print(f"  {exc.detail}", file=sys.stderr)
        return EXIT_BAD


if __name__ == "__main__":
    sys.exit(main())
