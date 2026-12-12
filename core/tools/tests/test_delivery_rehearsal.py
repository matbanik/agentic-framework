"""MEU-1070: the delivery rehearsal ``tools/delivery_rehearsal.py run``.

Plan ``2026-12-08-a10-plan-precheck``, AC-1070.1 to AC-1070.9. Each test makes a fixture git
repository under ``tmp_path`` (the ``--main`` of the run) with one base commit, a fixture
``../.agent`` folder with the slug script and the registry, and ``commit-packet/1`` packets or a
``commit-batch/1`` batch on the base commit. The tool runs in-process. The seams ``run_hooks``,
``run_slugs`` and ``scan_secrets`` (``RH_SEAMS``) are patched in every test, so no test starts
pre-commit, pyright or the secrets scanner; each child process that the tool starts is recorded,
and only ``git`` may run. No test reads or writes the live clones root, the live receipts root,
the live known-issues files or the live registry files.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "delivery_rehearsal.py"
MODULE = "a10t_delivery_rehearsal"
SLUG = "2026-12-08-a10t-rehearsal"
GIT_ID = (
    "-c",
    "user.name=a10t",
    "-c",
    "user.email=a10t@example.invalid",
    "-c",
    "core.autocrlf=false",
)
SECRET_LIKE = "a10t-fixture-value-7f3kq9"
BASE_FILES = {
    ".pre-commit-config.yaml": b"repos: []\n# a10t parent config\n",
    "tools/a10t_one.py": b'"""One."""\n\nVALUE = 1\n',
    "tools/a10t_keep.py": b'"""Kept."""\n',
    "packages/zeta/src/zeta/__init__.py": b"",
    "packages/alpha/src/alpha/__init__.py": b"",
}


def _load_tool() -> ModuleType:
    """Load the tool module from its file (a missing file raises FileNotFoundError)."""
    spec = importlib.util.spec_from_file_location(MODULE, TOOL)
    assert spec is not None and spec.loader is not None, f"cannot load {TOOL}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(MODULE, None)
        raise
    return module


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *GIT_ID, "-C", str(repo), *args],
        capture_output=True,
        check=True,
    )
    return done.stdout.decode("utf-8").strip()


@dataclass
class Fixture:
    """The fixture main repository, its base commit and the folders of one run."""

    main: Path
    base: str
    receipts: Path
    registry: Path
    script: Path


@pytest.fixture
def repo(tmp_path: Path) -> Fixture:
    main = tmp_path / "main"
    for rel, data in BASE_FILES.items():
        target = main / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    _git(main.parent, "init", "-q", str(main))
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "--no-verify", "-m", "a10t base")
    agent = tmp_path / ".agent"
    (agent / "tools").mkdir(parents=True)
    script = agent / "tools" / "check_model_slugs.py"
    script.write_text("raise SystemExit(0)\n", encoding="utf-8")
    registry = agent / "model-registry.json"
    registry.write_text('{"a10t": "fixture"}\n', encoding="utf-8")
    return Fixture(
        main=main,
        base=_git(main, "rev-parse", "HEAD"),
        receipts=tmp_path / "a10t-receipts",
        registry=registry,
        script=script,
    )


def _packet(base: str, files: dict[str, bytes], message: str) -> dict[str, Any]:
    return {
        "schema": "commit-packet/1",
        "plan": SLUG,
        "branch": "main",
        "parent": base,
        "message": message,
        "author": {"name": "a10t", "email": "1+a10t@users.noreply.github.com"},
        "signing_fingerprint": "a10t-fingerprint",
        "entries": [
            {
                "path": path,
                "mode": "100644",
                "data": base64.b64encode(data).decode("ascii"),
            }
            for path, data in files.items()
        ],
    }


def _batch(packets: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema": "commit-batch/1",
        "plan": SLUG,
        "branch": "main",
        "count": len(packets),
        "packets": packets,
    }


def _write(path: Path, value: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


P1 = {
    "tools/a10t_one.py": b'"""One, packet 1."""\n\nVALUE = 11\n',
    "tools/a10t_two.py": b'"""Two, packet 1."""\n',
}
P2 = {"tools/a10t_one.py": b'"""One, packet 2."""\n\nVALUE = 22\n'}


def _two_packets(fx: Fixture, tmp_path: Path) -> Path:
    return _write(
        tmp_path / "in" / "batch.json",
        _batch(
            [
                _packet(fx.base, P1, "feat(tools): a10t packet one"),
                _packet(fx.base, P2, "feat(tools): a10t packet two"),
            ]
        ),
    )


@dataclass
class Seams:
    """The patched ``RH_SEAMS`` and the child processes that the tool started."""

    hooks: list[dict[str, Any]] = field(default_factory=list)
    slugs: list[dict[str, Any]] = field(default_factory=list)
    scans: list[dict[str, Any]] = field(default_factory=list)
    programs: list[str] = field(default_factory=list)
    hook_result: Callable[[int, Path, Path], int] | None = None
    slug_result: Callable[[int], int] | None = None
    scan_result: Callable[[int], list[str]] | None = None


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[ModuleType, Seams]]:
    module = _load_tool()
    seams = Seams()
    watched = ("tools/a10t_one.py", "tools/a10t_two.py", "tools/a10t_keep.py")

    def run_hooks(
        python: str,
        repo: Path,
        paths: list[str],
        env: dict[str, str],
        log: Path,
        config: Path,
    ) -> int:
        number = len(seams.hooks) + 1
        seams.hooks.append(
            {
                "python": python,
                "repo": Path(repo),
                "paths": list(paths),
                "env": dict(env),
                "config": Path(config).read_bytes(),
                "bytes": {
                    rel: (Path(repo) / rel).read_bytes()
                    for rel in watched
                    if (Path(repo) / rel).is_file()
                },
            }
        )
        log.write_text("check yaml...........Passed\n", encoding="utf-8")
        return seams.hook_result(number, Path(repo), log) if seams.hook_result else 0

    def run_slugs(
        script: Path, repo: Path, registry: Path, env: dict[str, str], log: Path
    ) -> int:
        seams.slugs.append(
            {"script": Path(script), "repo": Path(repo), "registry": Path(registry)}
        )
        log.write_text("slugs ok\n", encoding="utf-8")
        number = len(seams.slugs)
        return seams.slug_result(number) if seams.slug_result else 0

    def scan_secrets(
        main: Path, files: dict[str, bytes], parent: str, scratch_root: Path
    ) -> list[str]:
        seams.scans.append({"main": Path(main), "files": dict(files), "parent": parent})
        number = len(seams.scans)
        return seams.scan_result(number) if seams.scan_result else []

    real_run, real_popen = subprocess.run, subprocess.Popen

    def record(argv: Any) -> None:
        first = argv[0] if isinstance(argv, (list, tuple)) else str(argv).split()[0]
        seams.programs.append(Path(str(first)).stem.casefold())

    def fake_run(argv: Any, *args: Any, **kwargs: Any) -> Any:
        record(argv)
        return real_run(argv, *args, **kwargs)

    def fake_popen(argv: Any, *args: Any, **kwargs: Any) -> Any:
        record(argv)
        return real_popen(argv, *args, **kwargs)

    monkeypatch.setattr(module, "run_hooks", run_hooks)
    monkeypatch.setattr(module, "run_slugs", run_slugs)
    monkeypatch.setattr(module, "scan_secrets", scan_secrets)
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.delenv("{{PROJECT_NAME_UPPER}}_PRECOMMIT_PYTHON", raising=False)
    try:
        yield module, seams
    finally:
        sys.modules.pop(MODULE, None)


def _run(
    module: ModuleType,
    fx: Fixture,
    packet: Path,
    capsys: pytest.CaptureFixture[str],
    phase: str = "exec",
    python: str | None = sys.executable,
    registry: Path | None = None,
) -> tuple[int, list[str]]:
    argv = [
        "run",
        "--receipts",
        str(fx.receipts),
        "--phase",
        phase,
        "--main",
        str(fx.main),
    ]
    if python is not None:
        argv += ["--precommit-python", python]
    argv += ["--registry", str(registry or fx.registry), str(packet)]
    code = module.main(argv)
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    return code, lines


def _tokens(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith("rehearse_")]


# ---- AC-1070.1: the input is read with CB _read_input.


def test_f2p_1070_1_batch_with_plan_phase_is_refused(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys, phase="plan")
    assert code == 1
    assert lines[-1] == "rehearse_fail:input:batch_phase"
    assert seams.hooks == [] and seams.slugs == [] and seams.scans == []


def test_f2p_1070_1_unreadable_input_is_refused(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    code, lines = _run(module, repo, tmp_path / "absent.json", capsys)
    assert code == 1
    assert lines[-1] == "rehearse_fail:input:packet_file"
    assert seams.hooks == []


# ---- AC-1070.2: RH_TREE is the parent plus packets 1..i, with the exact bytes.


def test_f2p_1070_2_cumulative_tree_with_exact_bytes(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 0, lines
    first, second = seams.hooks
    assert sorted(first["paths"]) == sorted(P1)
    assert first["bytes"]["tools/a10t_one.py"] == P1["tools/a10t_one.py"]
    assert first["bytes"]["tools/a10t_two.py"] == P1["tools/a10t_two.py"]
    assert second["paths"] == ["tools/a10t_one.py"]
    assert second["bytes"]["tools/a10t_one.py"] == P2["tools/a10t_one.py"]
    assert second["bytes"]["tools/a10t_two.py"] == P1["tools/a10t_two.py"]
    assert second["bytes"]["tools/a10t_keep.py"] == BASE_FILES["tools/a10t_keep.py"]
    assert first["repo"] == repo.receipts / "rh-repo"


def test_f2p_1070_2_single_packet_is_a_batch_of_one(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    packet = _write(
        tmp_path / "in" / "one.json",
        _packet(repo.base, P2, "feat(tools): a10t one packet"),
    )
    code, lines = _run(module, repo, packet, capsys, phase="plan")
    assert code == 0, lines
    assert lines[-1] == "rehearse_ok packets=1"
    assert [call["paths"] for call in seams.hooks] == [["tools/a10t_one.py"]]


# ---- AC-1070.3: HOOK_PATH puts the rehearsed tree first.


def test_f2p_1070_3_hook_path_order_and_environment(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 0, lines
    tree = repo.receipts / "rh-repo"
    want = [
        tree / "packages" / "alpha" / "src",
        tree / "packages" / "zeta" / "src",
        tree,
        repo.main,
    ]
    for call in seams.hooks:
        env = call["env"]
        got = [Path(part) for part in env["PYTHONPATH"].split(os.pathsep) if part]
        assert [p.resolve() for p in got] == [p.resolve() for p in want]
        assert (
            Path(env["UV_PROJECT_ENVIRONMENT"]).resolve()
            == (repo.main / ".venv").resolve()
        )
        assert env["SKIP"] == "check-model-slugs"
        assert call["python"] == sys.executable


# ---- AC-1070.4: the full hook set of the parent config; failed hooks and changed files.


def test_f2p_1070_4_failed_hook_ids_from_the_log(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool

    def fail(number: int, tree: Path, log: Path) -> int:
        log.write_text(
            "trim trailing whitespace.................................................Passed\n"
            "ruff format..............................................................Failed\n"
            "- hook id: ruff-format\n"
            "- files were modified by this hook\n"
            "pyright..................................................................Failed\n"
            "- hook id: pyright\n"
            "- exit code: 1\n",
            encoding="utf-8",
        )
        return 1

    seams.hook_result = fail
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 1
    assert _tokens(lines) == [
        "rehearse_fail:1:hook:ruff-format",
        "rehearse_fail:1:hook:pyright",
    ]
    assert len(seams.hooks) == 1, "the first failure stops the run"
    assert (repo.receipts / "rh-1-hooks.txt").is_file()
    assert seams.slugs == [] and seams.scans == []
    assert not (repo.receipts / "rh-repo").exists()


def test_f2p_1070_4_file_changed_by_a_hook(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool

    def change(number: int, tree: Path, log: Path) -> int:
        if number == 2:
            (tree / "tools" / "a10t_one.py").write_bytes(b'"""Reformatted."""\n')
        return 0

    seams.hook_result = change
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:2:hook_changed:tools/a10t_one.py"]


def test_f2p_1070_4_hooks_use_the_parent_config(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    changed = dict(P2)
    changed[".pre-commit-config.yaml"] = b"repos: []\n# a10t packet config\n"
    packet = _write(
        tmp_path / "in" / "cfg.json",
        _packet(repo.base, changed, "feat(tools): a10t config packet"),
    )
    code, lines = _run(module, repo, packet, capsys)
    assert code == 0, lines
    (call,) = seams.hooks
    assert call["config"] == BASE_FILES[".pre-commit-config.yaml"]
    assert sorted(call["paths"]) == [".pre-commit-config.yaml", "tools/a10t_one.py"]


# ---- AC-1070.5: SLUG_RUN on each tree after its hooks.


def test_f2p_1070_5_slug_check_per_tree(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    seams.slug_result = lambda number: 1 if number == 2 else 0
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:2:model_slugs"]
    assert len(seams.hooks) == 2 and len(seams.slugs) == 2
    for call in seams.slugs:
        assert call["repo"] == repo.receipts / "rh-repo"
        assert call["registry"].resolve() == repo.registry.resolve()
        assert call["script"].resolve() == repo.script.resolve()


def test_f2p_1070_5_missing_registry_before_any_hook(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    code, lines = _run(
        module,
        repo,
        _two_packets(repo, tmp_path),
        capsys,
        registry=tmp_path / "none.json",
    )
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:0:model_slugs_setup"]
    assert seams.hooks == []


def test_f2p_1070_5_missing_script_before_any_hook(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    repo.script.unlink()
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:0:model_slugs_setup"]
    assert seams.hooks == []


# ---- AC-1070.6: PARENT_SCAN per packet; paths only.


def test_f2p_1070_6_parent_baseline_finding_is_a_path(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    files = {"a.json": json.dumps({"token": SECRET_LIKE}).encode("utf-8")}
    packet = _write(
        tmp_path / "in" / "scan.json",
        _packet(repo.base, files, "feat(tools): a10t scan packet"),
    )
    seams.scan_result = lambda number: ["a.json"]
    code, lines = _run(module, repo, packet, capsys)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:1:secret_parent_baseline:a.json"]
    (scan,) = seams.scans
    assert scan["files"] == files and scan["parent"] == repo.base
    assert scan["main"].resolve() == repo.main.resolve()
    assert SECRET_LIKE not in "\n".join(lines)
    for path in repo.receipts.rglob("*"):
        if path.is_file():
            assert SECRET_LIKE.encode() not in path.read_bytes(), path


def test_f2p_1070_6_scan_refusal_is_a_code(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool

    def refuse(number: int) -> list[str]:
        raise module.cb.rp.Refusal("secret_scan", "a10t scanner is absent")

    seams.scan_result = refuse
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:1:secret_scan:secret_scan"]
    assert "a10t scanner is absent" not in "\n".join(lines)


# ---- AC-1070.7: all pass; the scratch tree is removed on both routes.


def test_f2p_1070_7_all_pass_and_stale_tree_removed(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    stale = repo.receipts / "rh-repo" / "stale"
    stale.mkdir(parents=True)
    held = stale / "read-only.txt"
    held.write_text("a10t stale\n", encoding="utf-8")
    os.chmod(held, stat.S_IREAD)
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 0, lines
    assert lines[-1] == "rehearse_ok packets=2"
    assert len(seams.hooks) == 2 and len(seams.slugs) == 2 and len(seams.scans) == 2
    assert not (repo.receipts / "rh-repo").exists()
    assert sorted(p.name for p in repo.receipts.glob("rh-*-hooks.txt")) == [
        "rh-1-hooks.txt",
        "rh-2-hooks.txt",
    ]


def test_f2p_1070_7_missing_parent_is_a_setup_failure(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    packet = _write(
        tmp_path / "in" / "orphan.json",
        _packet("0" * 39 + "1", P2, "feat(tools): a10t orphan packet"),
    )
    code, lines = _run(module, repo, packet, capsys)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:0:parent"]
    assert seams.hooks == []
    assert not (repo.receipts / "rh-repo").exists()


# ---- AC-1070.8: PRECOMMIT_PY.


def test_f2p_1070_8_missing_env_python(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, seams = tool
    monkeypatch.setenv("{{PROJECT_NAME_UPPER}}_PRECOMMIT_PYTHON", str(tmp_path / "no-python.exe"))
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys, python=None)
    assert code == 1
    assert _tokens(lines) == ["rehearse_fail:0:precommit_python"]
    assert seams.hooks == []


def test_f2p_1070_8_argument_then_env_then_default(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, seams = tool
    env_python = tmp_path / "env-python.exe"
    env_python.write_bytes(b"")
    arg_python = tmp_path / "arg-python.exe"
    arg_python.write_bytes(b"")
    default_python = tmp_path / "default-python.exe"
    default_python.write_bytes(b"")
    monkeypatch.setattr(module, "DEFAULT_PRECOMMIT_PYTHON", str(default_python))
    batch = _two_packets(repo, tmp_path)
    monkeypatch.setenv("{{PROJECT_NAME_UPPER}}_PRECOMMIT_PYTHON", str(env_python))
    assert _run(module, repo, batch, capsys, python=str(arg_python))[0] == 0
    assert _run(module, repo, batch, capsys, python=None)[0] == 0
    monkeypatch.setenv("{{PROJECT_NAME_UPPER}}_PRECOMMIT_PYTHON", "")
    assert _run(module, repo, batch, capsys, python=None)[0] == 0
    pythons = [Path(call["python"]) for call in seams.hooks]
    assert pythons == [arg_python] * 2 + [env_python] * 2 + [default_python] * 2


# ---- AC-1070.9: RH_SEAMS; only git runs in the tests.


def test_f2p_1070_9_seams_and_git_only(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module, seams = tool
    fresh = _load_tool()
    try:
        for name in ("run_hooks", "run_slugs", "scan_secrets"):
            assert callable(getattr(fresh, name)), name
    finally:
        sys.modules[MODULE] = module
    code, lines = _run(module, repo, _two_packets(repo, tmp_path), capsys)
    assert code == 0, lines
    assert seams.programs and set(seams.programs) == {"git"}


def test_f2p_1070_9_unknown_argument_is_a_usage_error(
    tool: tuple[ModuleType, Seams], repo: Fixture, tmp_path: Path
) -> None:
    module, _seams = tool
    with pytest.raises(SystemExit) as stop:
        module.main(["run", "--no-such-option", str(tmp_path / "x.json")])
    assert stop.value.code == 2


# ---- Review round 1.


def test_r1_1070_2_packet_bytes_reach_hooks_without_checkout_conversion(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """R1-F3: an ``eol=crlf`` attribute does not change the bytes that the hooks read."""
    module, seams = tool
    files = dict(P2)
    files[".gitattributes"] = b"*.py text eol=crlf\n"
    packet = _write(
        tmp_path / "in" / "eol.json",
        _packet(repo.base, files, "feat(tools): a10t eol fixture"),
    )
    code, lines = _run(module, repo, packet, capsys)
    assert code == 0, lines
    hooked = seams.hooks[0]["bytes"]
    assert hooked["tools/a10t_one.py"] == P2["tools/a10t_one.py"]
    assert hooked["tools/a10t_keep.py"] == BASE_FILES["tools/a10t_keep.py"]


def test_r1_1070_9_tool_runs_git_and_each_seam(
    tool: tuple[ModuleType, Seams],
    repo: Fixture,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """R1-F6: the run itself starts git, and it calls each seam once per packet."""
    module, seams = tool
    packet = _two_packets(repo, tmp_path)
    seams.programs.clear()
    code, lines = _run(module, repo, packet, capsys)
    assert code == 0, lines
    assert seams.programs and set(seams.programs) == {"git"}
    assert (len(seams.hooks), len(seams.slugs), len(seams.scans)) == (2, 2, 2)
    assert _tokens(lines)[-1].startswith("rehearse_ok")
