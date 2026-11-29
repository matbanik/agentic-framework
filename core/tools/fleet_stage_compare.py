"""Capture one gate stage on a machine and compare two captures (fleet pilot A).

Verbs:

- ``capture --config <file> [--run-dir <dir>] [--out <file>]`` runs the configured
  gate argv with this interpreter (or reads a finished run folder), then prints
  the ``fleet-stage-record/1`` record as one JSON line between two marker lines.
- ``extract --log <file> --out <file>`` takes the one record out of a job log.
- ``compare A B [--markdown]`` prints each id, outcome and identity difference.
  The last line is ``compare_same``, ``compare_identity_only n=<k>`` (exit 0) or
  ``compare_differs ids=<i> outcomes=<o>`` (exit 1).
- ``member --status <file> --pick [--self <name>]`` picks a fleet member;
  ``member --config <file> --status <file>`` checks the configured member.

A boundary fault prints one ``<verb>_bad:<reason>`` line and exits 2. The record
never holds an environment value, and it never counts for a land.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

CONFIG_SCHEMA = "fleet-stage-compare/1"
RECORD_SCHEMA = "fleet-stage-record/1"
BEGIN = f"=== {RECORD_SCHEMA} begin ==="
END = f"=== {RECORD_SCHEMA} end ==="
CONFIG_KEYS = (
    "schema",
    "member",
    "stage",
    "check",
    "workers",
    "workers_env",
    "runs_dir_env",
    "gate",
    "tools",
    "secret_env_patterns",
    "components",
)
RECORD_KEYS = frozenset(
    {
        "schema",
        "stage",
        "slug",
        "tree",
        "tests",
        "duration_s",
        "stage_passed",
        "gate",
        "raw",
        "raw_unused",
        "hygiene",
        "workers",
        "counts_for_land",
        "preliminary",
    }
)
GATE_KEYS = ("key", "identity", "components_end", "tier", "check_only", "reused_from")
GATE_FIELDS = frozenset(
    {"scope", "files", "tier", "check_only", "coverage", "evidence_handoff"}
)
OUTCOMES = frozenset({"passed", "failed", "error", "skipped"})
NAME_RE = re.compile(r"^[a-z0-9-]{1,32}$")
ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
RUN_DIR_RE = re.compile(r"^GATE RUN DIR (.+)$")
WORKERS_MIN, WORKERS_MAX = 1, 64
FILE_LINES_MAX = 200
FILE_BYTES_MAX = 64 * 1024
TOOL_TIMEOUT_S = 60
GIT_TIMEOUT_S = 300
CELL_MAX = 80

Json = dict[str, object]


class Bad(Exception):
    """A boundary fault: printed as ``<verb>_bad:<reason>``, exit 2."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# --- shared helpers ----------------------------------------------------------


def _git(
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
    ok: tuple[int, ...] = (0,),
) -> str:
    """Run git in ``repo``; a refused exit code or a missing git is a boundary fault."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Bad(f"git:{type(exc).__name__}") from exc
    if result.returncode not in ok:
        raise Bad(f"git:{args[0]}")
    return result.stdout.strip()


def _slug(name: str) -> str:
    """File-name form of a stage name, the gate's own rule."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _home_path(path: Path) -> str:
    """A posix path with the user's home folder written as ``~``."""
    text = path.as_posix()
    home = Path.home().as_posix().rstrip("/")
    if home and (text == home or text.lower().startswith(home.lower() + "/")):
        return "~" + text[len(home) :]
    return text


def _home_text(text: str) -> str:
    """``text`` with each spelling of the user's home folder written as ``~``."""
    for home in sorted(
        {str(Path.home()), Path.home().as_posix()}, key=len, reverse=True
    ):
        home = home.rstrip("/\\")
        if home:
            text = re.sub(re.escape(home), "~", text, flags=re.IGNORECASE)
    return text


def _read_json(path: Path, reason: str) -> object:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise Bad(f"{reason}_unreadable") from exc
    lines = [ln for ln in text.splitlines() if not ln.startswith("[rtk]")]
    try:
        return json.loads("\n".join(lines))
    except json.JSONDecodeError as exc:
        raise Bad(reason) from exc


def _dumps(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


# --- config ------------------------------------------------------------------


def _check_provider(provider: object) -> bool:
    if not isinstance(provider, str):
        return False
    if provider in ("python", "distributions", "env_names", "git_excludes"):
        return True
    kind, sep, arg = provider.partition(":")
    if not sep or not arg:
        return False
    if kind == "gate":
        return arg in GATE_FIELDS
    if kind == "tool":
        return bool(TOOL_NAME_RE.match(arg))
    if kind == "git_path":
        return ".." not in arg.split("/")
    if kind == "env_file":
        return bool(ENV_NAME_RE.match(arg))
    if kind == "env_tree":
        var, eq, default = arg.partition("=")
        return bool(eq and ENV_NAME_RE.match(var) and default)
    return kind == "digest_only"


def load_config(path: Path) -> Json:
    """Read and check a ``fleet-stage-compare/1`` config; a fault is ``config:<key>``."""
    raw = _read_json(path, "config:json")
    if not isinstance(raw, dict):
        raise Bad("config:json")
    cfg: Json = {str(k): v for k, v in raw.items()}
    for key in cfg:
        if key not in CONFIG_KEYS:
            raise Bad(f"config:{key}")
    for key in CONFIG_KEYS:
        if key not in cfg:
            raise Bad(f"config:{key}")
    if cfg["schema"] != CONFIG_SCHEMA:
        raise Bad("config:schema")
    member = cfg["member"]
    if not (isinstance(member, str) and NAME_RE.match(member)):
        raise Bad("config:member")
    for key in ("stage", "check"):
        value = cfg[key]
        if not (isinstance(value, str) and value.strip()):
            raise Bad(f"config:{key}")
    workers = cfg["workers"]
    if type(workers) is not int or not WORKERS_MIN <= workers <= WORKERS_MAX:
        raise Bad("config:workers")
    for key in ("workers_env", "runs_dir_env"):
        value = cfg[key]
        if not (isinstance(value, str) and ENV_NAME_RE.match(value)):
            raise Bad(f"config:{key}")
    gate = cfg["gate"]
    if not (
        isinstance(gate, list) and gate and all(isinstance(a, str) and a for a in gate)
    ):
        raise Bad("config:gate")
    tools = cfg["tools"]
    if not (
        isinstance(tools, list)
        and all(isinstance(t, str) and TOOL_NAME_RE.match(t) for t in tools)
    ):
        raise Bad("config:tools")
    patterns = cfg["secret_env_patterns"]
    if not (
        isinstance(patterns, list) and all(isinstance(p, str) and p for p in patterns)
    ):
        raise Bad("config:secret_env_patterns")
    components = cfg["components"]
    if not isinstance(components, dict):
        raise Bad("config:components")
    for name, provider in components.items():
        if not (isinstance(name, str) and name and _check_provider(provider)):
            raise Bad("config:components")
    return cfg


def _str_list(value: object) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def _str_map(value: object) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


# --- raw identity values -----------------------------------------------------


def _file_value(path: Path | None) -> Json:
    if path is None:
        return {
            "path": None,
            "state": "unset",
            "sha256": None,
            "lines": None,
            "truncated": False,
        }
    shown = _home_path(path)
    if path.is_dir():
        return {
            "path": shown,
            "state": "directory",
            "sha256": None,
            "lines": None,
            "truncated": False,
        }
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return {
            "path": shown,
            "state": "absent",
            "sha256": None,
            "lines": None,
            "truncated": False,
        }
    sha = hashlib.sha256(data).hexdigest()
    if len(data) > FILE_BYTES_MAX:
        return {
            "path": shown,
            "state": "file",
            "sha256": sha,
            "lines": None,
            "truncated": True,
        }
    lines = data.decode("utf-8", "replace").splitlines()
    return {
        "path": shown,
        "state": "file",
        "sha256": sha,
        "lines": lines[:FILE_LINES_MAX],
        "truncated": len(lines) > FILE_LINES_MAX,
    }


def _tree_value(base: Path) -> Json:
    """A folder: its file count and the gate's recursive raw-byte digest (``__pycache__`` left out)."""
    shown = _home_path(base)
    if not base.is_dir():
        return {"path": shown, "state": "absent", "files": 0, "sha256": None}
    digest = hashlib.sha256()
    count = 0
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            full = Path(dirpath) / name
            rel = full.relative_to(base).as_posix()
            digest.update(rel.encode("utf-8", "surrogateescape") + b"\0")
            digest.update(hashlib.sha256(full.read_bytes()).digest())
            count += 1
    return {
        "path": shown,
        "state": "directory",
        "files": count,
        "sha256": digest.hexdigest(),
    }


def _tool_value(name: str) -> object:
    exe = shutil.which(name)
    if exe is None:
        return "missing"
    try:
        result = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TOOL_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "missing"
    return {"exit": result.returncode, "stdout": (result.stdout or "").strip()}


def _env_names(environ: dict[str, str]) -> list[str]:
    fold = sys.platform == "win32"
    return sorted({n.upper() if fold else n for n in environ})


def _git_excludes(repo: Path, environ: dict[str, str]) -> Json:
    configured = _git(repo, "config", "--path", "--get", "core.excludesFile", ok=(0, 1))
    if configured:
        path = Path(configured)
        return _file_value(path if path.is_absolute() else repo / path)
    xdg = environ.get("XDG_CONFIG_HOME", "")
    if xdg:
        return _file_value(Path(xdg) / "git" / "ignore")
    home = environ.get("HOME") or environ.get("USERPROFILE") or ""
    if not home:
        return _file_value(None)
    return _file_value(Path(home) / ".config" / "git" / "ignore")


def raw_entry(provider: str, repo: Path, gate: Json, environ: dict[str, str]) -> Json:
    """One ``raw.<name>`` entry: the provider, the raw value, and the reason a value is withheld."""
    kind, _, arg = provider.partition(":")
    value: object = None
    withheld: str | None = None
    if kind == "gate":
        value = gate.get(arg)
    elif kind == "python":
        value = {"version": sys.version, "platform": sys.platform}
    elif kind == "distributions":
        value = sorted(
            f"{d.metadata['Name']}=={d.version}"
            for d in importlib.metadata.distributions()
        )
    elif kind == "tool":
        value = _tool_value(arg)
    elif kind == "env_names":
        value, withheld = _env_names(environ), "values"
    elif kind == "git_excludes":
        value = _git_excludes(repo, environ)
    elif kind == "git_path":
        path = Path(_git(repo, "rev-parse", "--git-path", arg))
        value = _file_value(path if path.is_absolute() else repo / path)
    elif kind == "env_file":
        named = environ.get(arg)
        value = _file_value(None if named is None else Path(named))
    elif kind == "env_tree":
        var, _, default = arg.partition("=")
        value = _tree_value(Path(environ.get(var) or default))
    else:
        withheld = arg
    return {"provider": _home_text(provider), "value": value, "withheld": withheld}


# --- capture -----------------------------------------------------------------


def snapshot_tree(repo: Path) -> str:
    """The working-directory tree after a temp-index ``add -A`` (the fleet snapshot rule)."""
    index = Path(_git(repo, "rev-parse", "--git-path", "index"))
    index = index if index.is_absolute() else repo / index
    with tempfile.TemporaryDirectory(prefix="fleet-stage-index-") as tmp:
        temp_index = Path(tmp) / "index"
        if index.exists():
            shutil.copy2(index, temp_index)
        env = {**os.environ, "GIT_INDEX_FILE": str(temp_index)}
        _git(repo, "add", "-A", env=env)
        if (repo / ".agent" / "fleet.json").exists():
            _git(repo, "add", "-f", "--", ".agent/fleet.json", env=env)
        return _git(repo, "write-tree", env=env)


def _node_id(
    classname: str, name: str, repo: Path, cache: dict[str, str | None]
) -> str:
    """``path::Class::test``: the longest dotted prefix of the classname that is a ``.py`` file."""
    parts = classname.split(".") if classname else []
    for k in range(len(parts), 0, -1):
        candidate = "/".join(parts[:k]) + ".py"
        if candidate not in cache:
            cache[candidate] = candidate if (repo / candidate).is_file() else None
        found = cache[candidate]
        if found is not None:
            return "::".join([found, *parts[k:], name])
    return "::".join([classname, name]) if classname else name


def _outcome(case: ET.Element) -> str:
    tags = {child.tag for child in case}
    if "failure" in tags:
        return "failed"
    if "error" in tags:
        return "error"
    if "skipped" in tags:
        return "skipped"
    return "passed"


def read_tests(run_dir: Path, slug: str, repo: Path) -> dict[str, str]:
    files = [run_dir / f"{slug}{tail}.xml" for tail in ("", "-parallel", "-serial")]
    found = [f for f in files if f.is_file()]
    if not found:
        raise Bad("no_junit")
    tests: dict[str, str] = {}
    cache: dict[str, str | None] = {}
    for path in found:
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as exc:
            raise Bad("junit") from exc
        for case in root.iter("testcase"):
            node = _node_id(
                case.get("classname", ""), case.get("name", ""), repo, cache
            )
            if node in tests:
                raise Bad("duplicate_id")
            tests[node] = _outcome(case)
    return tests


def build_record(
    cfg: Json,
    repo: Path,
    run_dir: Path,
    tree: str,
    environ: dict[str, str],
    workers: object,
) -> Json:
    """The ``fleet-stage-record/1`` record of a finished run folder."""
    gate_obj = _read_json(run_dir / "gate.json", "gate_json")
    if not isinstance(gate_obj, dict):
        raise Bad("gate_json")
    gate: Json = {str(k): v for k, v in gate_obj.items()}
    if gate.get("reused_from") is not None:
        raise Bad("reused")
    python = gate.get("python")
    if not isinstance(python, dict) or python.get("version") != sys.version.split()[0]:
        raise Bad("python_mismatch")
    checks = gate.get("checks")
    if not isinstance(checks, list):
        raise Bad("gate_json")
    stage = str(cfg["stage"])
    entries = [c for c in checks if isinstance(c, dict) and c.get("name") == stage]
    if len(entries) != 1:
        raise Bad("stage_absent")
    entry: dict[object, object] = entries[0]
    components_end = gate.get("components_end")
    if not isinstance(components_end, dict):
        raise Bad("gate_json")
    slug = _slug(stage)
    tests = read_tests(run_dir, slug, repo)
    configured = _str_map(cfg["components"])
    raw: Json = {}
    for name in sorted(str(k) for k in components_end):
        provider = configured.get(name)
        raw[name] = (
            {"provider": "unmapped"}
            if provider is None
            else raw_entry(provider, repo, gate, environ)
        )
    patterns = _str_list(cfg["secret_env_patterns"])
    fold = sys.platform == "win32"
    secret_names = sorted(
        n
        for n in _env_names(environ)
        if any(fnmatch.fnmatchcase(n.upper() if fold else n, p) for p in patterns)
    )
    common = Path(_git(repo, "rev-parse", "--git-common-dir"))
    common = common if common.is_absolute() else repo / common
    return {
        "schema": RECORD_SCHEMA,
        "stage": stage,
        "slug": slug,
        "tree": tree,
        "tests": dict(sorted(tests.items())),
        "duration_s": entry.get("duration_s"),
        "stage_passed": entry.get("passed") is True,
        "gate": {k: gate.get(k) for k in GATE_KEYS},
        "raw": raw,
        "raw_unused": sorted(n for n in configured if n not in components_end),
        "hygiene": {
            "authority_store": (common / "run-parameters").is_dir(),
            "signing_key": bool(
                _git(repo, "config", "--get", "user.signingkey", ok=(0, 1))
            ),
            "gpgsign": _git(
                repo, "config", "--type=bool", "--get", "commit.gpgsign", ok=(0, 1)
            )
            == "true",
            "secret_env_names": secret_names,
        },
        "workers": workers,
        "counts_for_land": False,
        "preliminary": True,
    }


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _run_gate(cfg: Json, repo: Path, env: dict[str, str]) -> Path:
    """Run the gate argv, pass its output through, and return the folder of its ``GATE RUN DIR`` lines.

    The gate prints the line at its start and again at its end, so equal lines
    name one folder. No line, or two different folders, is ``no_run_dir``.
    """
    argv = [sys.executable, *_str_list(cfg["gate"])]
    run_dirs: list[str] = []
    out = sys.stdout.buffer
    try:
        proc = subprocess.Popen(
            argv,
            cwd=repo,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        raise Bad("gate_start") from exc
    assert proc.stdout is not None  # stdout=PIPE above
    for raw_line in proc.stdout:
        out.write(raw_line)
        out.flush()
        match = RUN_DIR_RE.match(raw_line.decode("utf-8", "replace").rstrip("\r\n"))
        if match:
            run_dirs.append(match.group(1).strip())
    code = proc.wait()
    sys.stdout.write(f"fleet-stage-compare: gate exit {code}\n")
    folders = list(dict.fromkeys(run_dirs))
    if len(folders) != 1:
        raise Bad("no_run_dir")
    return Path(folders[0])


def cmd_capture(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    repo = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel"))
    tree = snapshot_tree(repo)
    if args.run_dir:
        environ = dict(os.environ)
        seen = environ.get(str(cfg["workers_env"]))
        workers: object = int(seen) if seen is not None and seen.isdigit() else seen
        run_dir = Path(args.run_dir)
    else:
        runs = Path(tempfile.mkdtemp(prefix="fleet-stage-runs-"))
        if _inside(runs, repo):
            raise Bad("temp_in_repo")
        environ = {
            **os.environ,
            str(cfg["workers_env"]): str(cfg["workers"]),
            str(cfg["runs_dir_env"]): str(runs),
        }
        workers = cfg["workers"]
        sys.stdout.flush()
        run_dir = _run_gate(cfg, repo, environ)
    record = build_record(cfg, repo, run_dir, tree, environ, workers)
    line = _dumps(record)
    if args.out:
        Path(args.out).write_text(line + "\n", encoding="utf-8")
    sys.stdout.write(f"{BEGIN}\n{line}\n{END}\n")
    return 0


# --- record checks, extract and compare -------------------------------------


def check_record(rec: object) -> Json:
    """Check a record's shape; a fault is the bare reason."""
    if not isinstance(rec, dict):
        raise Bad("not_object")
    out: Json = {str(k): v for k, v in rec.items()}
    if any(k not in RECORD_KEYS for k in out):
        raise Bad("unknown_key")
    if any(k not in out for k in RECORD_KEYS):
        raise Bad("missing_key")
    if out["schema"] != RECORD_SCHEMA:
        raise Bad("schema")
    tests = out["tests"]
    if not isinstance(tests, dict):
        raise Bad("tests")
    if any(v not in OUTCOMES for v in tests.values()):
        raise Bad("outcome")
    if out["counts_for_land"] is not False:
        raise Bad("counts_for_land")
    if out["preliminary"] is not True:
        raise Bad("preliminary")
    gate = out["gate"]
    if not (isinstance(gate, dict) and isinstance(gate.get("components_end"), dict)):
        raise Bad("gate")
    if not isinstance(out["raw"], dict):
        raise Bad("raw")
    if not (isinstance(out["tree"], str) and isinstance(out["stage"], str)):
        raise Bad("tree")
    return out


def cmd_extract(args: argparse.Namespace) -> int:
    try:
        text = Path(args.log).read_bytes().decode("utf-8", "replace")
    except OSError as exc:
        raise Bad("log_unreadable") from exc
    lines = [ln.rstrip() for ln in text.splitlines()]
    begins = [i for i, ln in enumerate(lines) if ln == BEGIN]
    ends = [i for i, ln in enumerate(lines) if ln == END]
    if not begins:
        raise Bad("no_record")
    if len(begins) > 1 or len(ends) > 1:
        raise Bad("two_records")
    if len(ends) != 1 or ends[0] < begins[0]:
        raise Bad("markers")
    body = "\n".join(ln for ln in lines[begins[0] + 1 : ends[0]] if ln.strip())
    try:
        rec = json.loads(body)
    except json.JSONDecodeError as exc:
        raise Bad("json") from exc
    checked = check_record(rec)
    Path(args.out).write_text(_dumps(checked) + "\n", encoding="utf-8")
    print(f"extract_ok tests={len(_str_map(checked['tests']))}")
    return 0


def _load_record(path: str) -> Json:
    return check_record(_read_json(Path(path), "json"))


def _diff_lines(a: list[str], b: list[str]) -> tuple[list[str], list[str]]:
    """The entries only in ``a`` (removed) and only in ``b`` (added), each in its own order."""
    sa, sb = set(a), set(b)
    return [x for x in a if x not in sb], [x for x in b if x not in sa]


def raw_difference(a: object, b: object) -> str | None:
    """The text of one ``identity raw.<name>`` line, or None when the raw values are equal."""
    va = a.get("value") if isinstance(a, dict) else None
    vb = b.get("value") if isinstance(b, dict) else None
    if va == vb:
        return None
    if isinstance(va, list) and isinstance(vb, list):
        removed, added = _diff_lines([str(x) for x in va], [str(x) for x in vb])
        return f"removed={_dumps(removed)} added={_dumps(added)}"
    if (
        isinstance(va, dict)
        and isinstance(vb, dict)
        and "state" in va
        and "state" in vb
    ):
        parts: list[str] = []
        for key in ("path", "state", "files", "truncated"):
            if va.get(key) != vb.get(key):
                parts.append(f"{key}={_dumps(va.get(key))}->{_dumps(vb.get(key))}")
        la, lb = va.get("lines"), vb.get("lines")
        if isinstance(la, list) and isinstance(lb, list):
            removed, added = _diff_lines([str(x) for x in la], [str(x) for x in lb])
            if removed or added:
                parts.append(f"removed={_dumps(removed)} added={_dumps(added)}")
        if (
            not parts
            or (la is None or lb is None)
            and va.get("sha256") != vb.get("sha256")
        ):
            parts.append(f"sha256={va.get('sha256')}->{vb.get('sha256')}")
        return " ".join(parts)
    return f"{_dumps(va)} {_dumps(vb)}"


def _withheld(entry: object) -> object:
    return entry.get("withheld") if isinstance(entry, dict) else None


def _cell(value: object) -> str:
    if isinstance(value, dict) and "state" in value:
        text = f"{value.get('state')} {str(value.get('sha256') or '')[:12]}".strip()
    elif isinstance(value, list):
        text = f"{len(value)} entries"
    else:
        text = _dumps(value)
    text = text.replace("|", "\\|")
    return text if len(text) <= CELL_MAX else text[: CELL_MAX - 1] + "…"


def _markdown(
    a: Json,
    b: Json,
    ids_a: dict[str, str],
    ids_b: dict[str, str],
    diffs: list[str],
    changed: dict[str, str],
) -> list[str]:
    out = ["", "## Outcome counts", "", "| Outcome | A | B |", "|---|---|---|"]
    for outcome in sorted(OUTCOMES):
        out.append(
            f"| {outcome} | {sum(1 for v in ids_a.values() if v == outcome)} | {sum(1 for v in ids_b.values() if v == outcome)} |"
        )
    out += ["", "## Id and outcome differences", ""]
    out += [f"- `{d}`" for d in diffs] or ["- none"]
    out += [
        "",
        "## Identity components",
        "",
        "| Component | Provider | A | B | Differs | Withheld |",
        "|---|---|---|---|---|---|",
    ]
    raw_a, raw_b = a["raw"], b["raw"]
    assert isinstance(raw_a, dict) and isinstance(raw_b, dict)  # check_record
    ga, gb = a["gate"], b["gate"]
    assert isinstance(ga, dict) and isinstance(gb, dict)  # check_record
    names = sorted(
        set(map(str, ga["components_end"])) | set(map(str, gb["components_end"]))
    )
    for name in names:
        ea, eb = raw_a.get(name), raw_b.get(name)
        provider = (
            ea.get("provider")
            if isinstance(ea, dict)
            else (eb.get("provider") if isinstance(eb, dict) else "absent")
        )
        va = ea.get("value") if isinstance(ea, dict) else None
        vb = eb.get("value") if isinstance(eb, dict) else None
        withheld = _withheld(ea) or _withheld(eb) or ""
        detail = changed.get(name, "")
        out.append(
            f"| {name} | {provider} | {_cell(va)} | {_cell(vb)} | {detail.replace('|', chr(92) + '|') or 'no'} | {withheld} |"
        )
    out.append("")
    return out


def cmd_compare(args: argparse.Namespace) -> int:
    a = _load_record(args.a)
    b = _load_record(args.b)
    if a["tree"] != b["tree"]:
        raise Bad("tree_mismatch")
    if a["stage"] != b["stage"]:
        raise Bad("stage_mismatch")
    ids_a, ids_b = _str_map(a["tests"]), _str_map(b["tests"])
    lines = [f"tree {a['tree']}", f"stage {a['stage']}"]
    diffs: list[str] = []
    only_a = sorted(set(ids_a) - set(ids_b))
    only_b = sorted(set(ids_b) - set(ids_a))
    diffs += [f"only_in_a {i}" for i in only_a] + [f"only_in_b {i}" for i in only_b]
    flipped = sorted(i for i in set(ids_a) & set(ids_b) if ids_a[i] != ids_b[i])
    diffs += [f"outcome {i} {ids_a[i]} {ids_b[i]}" for i in flipped]
    lines += diffs
    ga, gb, raw_a, raw_b = a["gate"], b["gate"], a["raw"], b["raw"]
    assert isinstance(ga, dict) and isinstance(gb, dict)  # check_record
    assert isinstance(raw_a, dict) and isinstance(raw_b, dict)  # check_record
    ca, cb = _str_map(ga["components_end"]), _str_map(gb["components_end"])
    changed: dict[str, str] = {}
    for name in sorted(set(ca) | set(cb)):
        ea, eb = raw_a.get(name), raw_b.get(name)
        raw_text = raw_difference(ea, eb)
        if raw_text is not None:
            changed[name] = raw_text
            lines.append(f"identity raw.{name} {raw_text}")
        elif ca.get(name) != cb.get(name):
            if _withheld(ea) or _withheld(eb):
                changed[name] = "withheld"
                lines.append(f"identity_withheld {name}")
            else:
                changed[name] = f"{ca.get(name)}->{cb.get(name)}"
                lines.append(f"identity {name} {ca.get(name)} {cb.get(name)}")
    if args.markdown:
        lines += _markdown(a, b, ids_a, ids_b, diffs, changed)
    if only_a or only_b or flipped:
        lines.append(
            f"compare_differs ids={len(only_a) + len(only_b)} outcomes={len(flipped)}"
        )
        code = 1
    elif changed:
        lines.append(f"compare_identity_only n={len(changed)}")
        code = 0
    else:
        lines.append("compare_same")
        code = 0
    sys.stdout.write("\n".join(lines) + "\n")
    return code


# --- member ------------------------------------------------------------------


def _members(path: Path) -> list[Json]:
    try:
        status = _read_json(path, "status_shape")
    except Bad as exc:
        raise Bad("status_shape") from exc
    members = status.get("members") if isinstance(status, dict) else None
    if not isinstance(members, list):
        raise Bad("status_shape")
    out: list[Json] = []
    for m in members:
        if not (
            isinstance(m, dict)
            and isinstance(m.get("name"), str)
            and isinstance(m.get("state"), str)
            and isinstance(m.get("online"), bool)
            and isinstance(m.get("capabilities"), dict)
        ):
            raise Bad("status_shape")
        out.append({str(k): v for k, v in m.items()})
    return out


def cmd_member(args: argparse.Namespace) -> int:
    members = _members(Path(args.status))
    if args.pick:
        pool = [
            m
            for m in members
            if m["state"] == "approved" and m["name"] != args.self_name
        ]
        pool.sort(key=lambda m: (m["online"] is not True, str(m["name"])))
        if not pool:
            raise Bad("none")
        print(f"member_pick {pool[0]['name']}")
        return 0
    if not args.config:
        raise Bad("usage")
    cfg = load_config(Path(args.config))
    found = [m for m in members if m["name"] == cfg["member"]]
    if not found:
        raise Bad("unknown_member")
    member = found[0]
    if member["state"] != "approved":
        raise Bad("not_approved")
    if member["online"] is not True:
        raise Bad("offline")
    caps = member["capabilities"]
    assert isinstance(caps, dict)  # _members
    for tool in _str_list(cfg["tools"]):
        if not caps.get(tool):
            raise Bad(f"tool_missing:{tool}")
    print(f"member_ok {member['name']}")
    return 0


# --- entry -------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0] if __doc__ else None
    )
    sub = parser.add_subparsers(dest="verb", required=True)
    cap = sub.add_parser(
        "capture", help="Run (or read) the configured stage and print its record"
    )
    cap.add_argument(
        "--config", required=True, help="The fleet-stage-compare/1 config file"
    )
    cap.add_argument(
        "--run-dir", help="Read this finished gate run folder; do not run the gate"
    )
    cap.add_argument("--out", help="Also write the record to this file")
    ext = sub.add_parser("extract", help="Take the one record out of a job log")
    ext.add_argument("--log", required=True, help="The job log")
    ext.add_argument("--out", required=True, help="The record file to write")
    cmp_ = sub.add_parser(
        "compare", help="Compare two records; exit 1 on an id or outcome difference"
    )
    cmp_.add_argument("a", help="Record A (for example SUPER)")
    cmp_.add_argument("b", help="Record B (for example the member)")
    cmp_.add_argument(
        "--markdown",
        action="store_true",
        help="Also print markdown tables for a report",
    )
    mem = sub.add_parser(
        "member", help="Pick or check a fleet member from hub status JSON"
    )
    mem.add_argument(
        "--status", required=True, help="The hub status JSON ({'members': [...]})"
    )
    mem.add_argument(
        "--pick",
        action="store_true",
        help="Print the first approved member, online first",
    )
    mem.add_argument(
        "--self",
        dest="self_name",
        help="This machine's own member name, left out of the pick",
    )
    mem.add_argument("--config", help="Check the member that this config names")
    return parser


VERBS: dict[str, Callable[[argparse.Namespace], int]] = {
    "capture": cmd_capture,
    "extract": cmd_extract,
    "compare": cmd_compare,
    "member": cmd_member,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return VERBS[args.verb](args)
    except Bad as exc:
        sys.stdout.flush()
        print(f"{args.verb}_bad:{exc.reason}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
