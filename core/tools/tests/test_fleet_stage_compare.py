"""tools/fleet_stage_compare.py, the stage capture and compare tool (fleet pilot A).

The framework copy of the tests: the compare (AC-948.2), the land flags
(AC-948.3), the secret and hygiene checks (AC-948.6) and the boundary faults
(AC-948.7).

Each test runs the tool as a subprocess with ``sys.executable``, so an absent
tool fails the test and is not a collection error. The fixture is a git
repository under ``tmp_path`` whose config runs a fake gate: the fake gate
writes ``gate.json`` and the junit files into a new folder under the runs
variable, prints ``GATE RUN DIR <dir>`` and exits with a set code. No test runs
the real gate, the real fleet or the network.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "tools" / "fleet_stage_compare.py"
BEGIN = "=== fleet-stage-record/1 begin ==="
END = "=== fleet-stage-record/1 end ==="
STAGE = "Fake Stage (pytest)"
PLANT_NAME = "AG2_PLANT_SECRET_TOKEN"
PLANT_VALUE = "plant-value-948"
ID_ONE = "tests/test_a.py::test_one"
ID_TWO = "tests/test_a.py::test_two"
ID_THREE = "tests/test_a.py::TestGroup::test_three"
ID_FOUR = "tests/test_a.py::test_four"

FAKE_GATE = '''"""Fake gate for the fleet stage compare tests."""
import json
import os
import sys
from pathlib import Path

case = os.environ.get("AG2_FAKE_CASE", "pass")
run_dir = Path(os.environ["AG2_FAKE_RUNS"]) / "run-1"
run_dir.mkdir(parents=True, exist_ok=True)
keys = [
    "scope", "tier", "check", "python", "distributions", "version_git", "version_nope",
    "environment", "global_excludes", "info_exclude", "ripgrep_config", "registry_tools",
    "fingerprint", "unmapped_key",
]
components = json.loads(os.environ.get("AG2_FAKE_COMPONENTS") or "null") or {k: "d-" + k for k in keys}
checks = [{"name": "Other Stage", "passed": True, "blocking": True, "skipped": False,
           "not_run": False, "duration_s": 1.0, "message": ""}]
if case != "nostage":
    checks.append({"name": "Fake Stage (pytest)", "passed": case != "fail", "blocking": True,
                   "skipped": False, "not_run": False, "duration_s": 12.5, "message": ""})
gate = {
    "run_dir": str(run_dir),
    "reused_from": "prior-run" if case == "reuse" else None,
    "summary": {},
    "checks": checks,
    "key": "key-1",
    "identity": "identity-1",
    "components_end": components,
    "python": {"executable": sys.executable,
               "version": "0.0.0" if case == "pymismatch" else sys.version.split()[0]},
    "scope": None,
    "files": [],
    "tier": "full",
    "check_only": "fake",
    "coverage": False,
    "evidence_handoff": None,
    "workers_seen": os.environ.get("AG2_FAKE_WORKERS"),
}
(run_dir / "gate.json").write_text(json.dumps(gate), encoding="utf-8")
kinds = {
    "passed": "",
    "failed": '<failure message="boom">boom</failure>',
    "error": '<error message="err">err</error>',
    "skipped": '<skipped message="skip" />',
}


def suite(cases):
    body = "".join(
        '<testcase classname="%s" name="%s" time="0.010">%s</testcase>' % (c, n, kinds[k])
        for c, n, k in cases
    )
    return '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">%s</testsuite></testsuites>' % body


cases = [
    ("tests.test_a", "test_one", "passed"),
    ("tests.test_a", "test_two", "passed"),
    ("tests.test_a.TestGroup", "test_three", "passed"),
]
if case == "fail":
    cases = [
        ("tests.test_a", "test_one", "passed"),
        ("tests.test_a", "test_two", "failed"),
        ("tests.test_a.TestGroup", "test_three", "error"),
        ("tests.test_a", "test_four", "skipped"),
    ]
if case == "dup":
    cases = cases + [cases[0]]
slug = "fake-stage-pytest"
if case == "split":
    (run_dir / (slug + "-parallel.xml")).write_text(suite(cases[:2]), encoding="utf-8")
    (run_dir / (slug + "-serial.xml")).write_text(suite(cases[2:]), encoding="utf-8")
elif case != "nojunit":
    (run_dir / (slug + ".xml")).write_text(suite(cases), encoding="utf-8")
if case == "banner_twice":
    print("GATE RUN DIR " + str(run_dir))
if case == "banner_other":
    print("GATE RUN DIR " + str(run_dir.parent / "run-0"))
print("fake gate output line")
print("GATE RUN DIR " + str(run_dir))
sys.exit(int(os.environ.get("AG2_FAKE_EXIT", "1" if case == "fail" else "0")))
'''


def _git_env(tmp_path: Path) -> dict[str, str]:
    """The environment with git's global and system config kept out of the fixture."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    global_cfg = tmp_path / "gitconfig-global"
    if not global_cfg.exists():
        global_cfg.write_text("", encoding="utf-8")
    env = dict(os.environ)
    for name in (
        "AG2_FAKE_RUNS",
        "AG2_FAKE_WORKERS",
        "AG2_FAKE_CASE",
        "AG2_FAKE_COMPONENTS",
        PLANT_NAME,
    ):
        env.pop(name, None)
    env["GIT_CONFIG_GLOBAL"] = str(global_cfg)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["XDG_CONFIG_HOME"] = str(tmp_path / "xdg")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=True,
    )
    return result.stdout.strip()


def _config(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "schema": "fleet-stage-compare/1",
        "member": "ai-test-1",
        "stage": STAGE,
        "check": "fake",
        "workers": 4,
        "workers_env": "AG2_FAKE_WORKERS",
        "runs_dir_env": "AG2_FAKE_RUNS",
        "gate": ["gate/fake_gate.py"],
        "tools": ["git"],
        "secret_env_patterns": ["*SECRET*", "*TOKEN*", "*PASSWORD*"],
        "components": {
            "scope": "gate:scope",
            "tier": "gate:tier",
            "check": "gate:check_only",
            "python": "python",
            "distributions": "distributions",
            "version_git": "tool:git",
            "version_nope": "tool:ag2-no-such-tool-948",
            "environment": "env_names",
            "global_excludes": "git_excludes",
            "info_exclude": "git_path:info/exclude",
            "ripgrep_config": "env_file:AG2_FAKE_RG",
            "registry_tools": "env_tree:AG2_FAKE_TREE="
            + (tmp_path / "registry-tools").as_posix(),
            "fingerprint": "digest_only:tree",
            "extra_cfg": "digest_only:test",
        },
    }
    cfg.update(overrides)
    return cfg


def _repo(tmp_path: Path, **overrides: Any) -> tuple[Path, dict[str, str]]:
    """A committed fixture repository with the fake gate and the config ``fsc.json``."""
    env = _git_env(tmp_path)
    env["AG2_FAKE_RG"] = str(tmp_path / "rg.conf")
    (tmp_path / "rg.conf").write_text("--hidden\n", encoding="utf-8")
    tools_dir = tmp_path / "registry-tools"
    tools_dir.mkdir(exist_ok=True)
    (tools_dir / "resolve.txt").write_text("x\n", encoding="utf-8")
    repo = tmp_path / "repo"
    (repo / "gate").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "gate" / "fake_gate.py").write_text(FAKE_GATE, encoding="utf-8")
    (repo / "tests" / "test_a.py").write_text(
        "def test_one():\n    pass\n", encoding="utf-8"
    )
    (repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (repo / "fsc.json").write_text(
        json.dumps(_config(tmp_path, **overrides)), encoding="utf-8"
    )
    _git(repo, env, "init", "-q")
    _git(repo, env, "add", "-A")
    _git(
        repo,
        env,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-q",
        "-m",
        "init",
    )
    return repo, env


def _run(
    cwd: Path,
    env: dict[str, str],
    *args: str,
    case: str = "pass",
    extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    run_env = dict(env)
    run_env["AG2_FAKE_CASE"] = case
    run_env.update(extra or {})
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=run_env,
        timeout=180,
    )


def _record(out: str) -> dict[str, Any]:
    lines = [ln.rstrip("\r") for ln in out.splitlines()]
    start = lines.index(BEGIN)
    end = lines.index(END)
    assert end == start + 2, lines[start : end + 1]
    rec = json.loads(lines[start + 1])
    assert isinstance(rec, dict)
    return rec


def _capture(
    tmp_path: Path,
    case: str = "pass",
    extra: dict[str, str] | None = None,
    **overrides: Any,
) -> tuple[dict[str, Any], subprocess.CompletedProcess[str], Path, dict[str, str]]:
    repo, env = _repo(tmp_path, **overrides)
    result = _run(repo, env, "capture", "--config", "fsc.json", case=case, extra=extra)
    return _record(result.stdout), result, repo, env


def _write(path: Path, rec: dict[str, Any]) -> Path:
    path.write_text(json.dumps(rec), encoding="utf-8")
    return path


def _compare(
    tmp_path: Path, a: dict[str, Any], b: dict[str, Any], *flags: str
) -> subprocess.CompletedProcess[str]:
    pa = _write(tmp_path / "a.json", a)
    pb = _write(tmp_path / "b.json", b)
    return _run(tmp_path, _git_env(tmp_path), "compare", str(pa), str(pb), *flags)


def _lines(result: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln.rstrip("\r") for ln in (result.stdout + result.stderr).splitlines()]


def _copy(rec: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(rec))
    assert isinstance(out, dict)
    return out


def _tree_files(repo: Path) -> list[str]:
    return sorted(
        p.relative_to(repo).as_posix()
        for p in repo.rglob("*")
        if ".git" not in p.relative_to(repo).parts
    )


# AC-948.2 ------------------------------------------------------------------


def test_ag2_ac_948_2_same_records_compare_same(tmp_path: Path) -> None:
    rec, _, _, _ = _capture(tmp_path)
    assert rec["tests"] == {ID_ONE: "passed", ID_TWO: "passed", ID_THREE: "passed"}
    result = _compare(tmp_path, rec, _copy(rec))
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _lines(result)
    assert lines[-1] == "compare_same"
    assert f"tree {rec['tree']}" in lines
    assert f"stage {STAGE}" in lines


def test_ag2_ac_948_2_outcomes_and_split_halves(tmp_path: Path) -> None:
    rec, result, _, _ = _capture(tmp_path, case="fail")
    assert result.returncode == 0, result.stdout + result.stderr
    assert rec["tests"] == {
        ID_ONE: "passed",
        ID_TWO: "failed",
        ID_THREE: "error",
        ID_FOUR: "skipped",
    }
    assert rec["stage_passed"] is False
    split, _, _, _ = _capture(tmp_path / "split", case="split")
    assert split["tests"] == {ID_ONE: "passed", ID_TWO: "passed", ID_THREE: "passed"}
    assert split["stage_passed"] is True


def test_ag2_ac_948_2_flipped_outcome_exits_1(tmp_path: Path) -> None:
    rec, _, _, _ = _capture(tmp_path)
    flipped = _copy(rec)
    flipped["tests"][ID_TWO] = "failed"
    result = _compare(tmp_path, rec, flipped)
    assert result.returncode == 1
    lines = _lines(result)
    assert f"outcome {ID_TWO} passed failed" in lines
    assert lines[-1] == "compare_differs ids=0 outcomes=1"


def test_ag2_ac_948_2_id_only_in_b_exits_1(tmp_path: Path) -> None:
    rec, _, _, _ = _capture(tmp_path)
    fewer = _copy(rec)
    del fewer["tests"][ID_THREE]
    result = _compare(tmp_path, fewer, rec)
    assert result.returncode == 1
    lines = _lines(result)
    assert f"only_in_b {ID_THREE}" in lines
    assert lines[-1] == "compare_differs ids=1 outcomes=0"


def test_ag2_ac_948_2_identity_only_exits_0(tmp_path: Path) -> None:
    rec, _, _, _ = _capture(tmp_path)
    other = _copy(rec)
    other["gate"]["components_end"]["scope"] = "d-other"
    result = _compare(tmp_path, rec, other)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _lines(result)
    assert "identity scope d-scope d-other" in lines
    assert lines[-1] == "compare_identity_only n=1"


# AC-948.3 ------------------------------------------------------------------


def test_ag2_ac_948_3_record_never_counts_for_land(tmp_path: Path) -> None:
    rec, _, _, _ = _capture(tmp_path)
    assert rec["counts_for_land"] is False
    assert rec["preliminary"] is True
    bad = _copy(rec)
    bad["counts_for_land"] = True
    result = _compare(tmp_path, rec, bad)
    assert result.returncode == 2
    assert "compare_bad:counts_for_land" in _lines(result)


def test_ag2_ac_948_3_capture_writes_only_out(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path)
    before = _tree_files(repo)
    out = tmp_path / "out" / "record.json"
    out.parent.mkdir()
    result = _run(repo, env, "capture", "--config", "fsc.json", "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _tree_files(repo) == before
    assert json.loads(out.read_text(encoding="utf-8")) == _record(result.stdout)
    assert sorted(p.name for p in out.parent.iterdir()) == ["record.json"]


def test_ag2_ac_948_3_run_dir_mode_reads_a_finished_run(tmp_path: Path) -> None:
    rec, result, repo, env = _capture(tmp_path)
    run_dirs = [
        ln[len("GATE RUN DIR ") :].strip()
        for ln in _lines(result)
        if ln.startswith("GATE RUN DIR ")
    ]
    assert len(run_dirs) == 1
    out = tmp_path / "super.json"
    again = _run(
        repo,
        env,
        "capture",
        "--config",
        "fsc.json",
        "--run-dir",
        run_dirs[0],
        "--out",
        str(out),
    )
    assert again.returncode == 0, again.stdout + again.stderr
    sup = json.loads(out.read_text(encoding="utf-8"))
    assert sup["tree"] == rec["tree"]
    assert sup["tests"] == rec["tests"]
    assert sup["workers"] is None
    assert sup["counts_for_land"] is False


# AC-948.6 ------------------------------------------------------------------


def test_ag2_ac_948_6_secret_value_never_reaches_the_record(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path)
    out = tmp_path / "out.json"
    result = _run(
        repo,
        env,
        "capture",
        "--config",
        "fsc.json",
        "--out",
        str(out),
        extra={PLANT_NAME: PLANT_VALUE},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    rec = _record(result.stdout)
    assert PLANT_NAME in rec["raw"]["environment"]["value"]
    assert rec["raw"]["environment"]["withheld"] == "values"
    assert PLANT_NAME in rec["hygiene"]["secret_env_names"]
    assert PLANT_VALUE not in result.stdout
    assert PLANT_VALUE not in result.stderr
    assert PLANT_VALUE not in out.read_text(encoding="utf-8")
    assert rec["hygiene"]["authority_store"] is False
    assert rec["hygiene"]["signing_key"] is False
    dumped = json.dumps(rec["raw"]).replace("\\\\", "\\")
    for home in {str(Path.home()), Path.home().as_posix()}:
        assert home not in dumped


def test_ag2_ac_948_6_authority_store_and_signing_key_reported(tmp_path: Path) -> None:
    repo, env = _repo(tmp_path)
    (repo / ".git" / "run-parameters").mkdir()
    _git(repo, env, "config", "user.signingkey", "TESTKEY948")
    result = _run(repo, env, "capture", "--config", "fsc.json")
    assert result.returncode == 0, result.stdout + result.stderr
    rec = _record(result.stdout)
    assert rec["hygiene"]["authority_store"] is True
    assert rec["hygiene"]["signing_key"] is True
    assert "TESTKEY948" not in result.stdout


# AC-948.7 ------------------------------------------------------------------

CONFIG_FAULTS = [
    ("schema", {"schema": "fleet-stage-compare/0"}, "capture_bad:config:schema"),
    ("unknown_key", {"bogus": 1}, "capture_bad:config:bogus"),
    ("empty_gate", {"gate": []}, "capture_bad:config:gate"),
    ("bad_member", {"member": "Bad_Name"}, "capture_bad:config:member"),
    ("bad_provider", {"components": {"x": "nope:1"}}, "capture_bad:config:components"),
]
RUN_FAULTS = [
    ("reuse", "capture_bad:reused"),
    ("nojunit", "capture_bad:no_junit"),
    ("dup", "capture_bad:duplicate_id"),
    ("nostage", "capture_bad:stage_absent"),
    ("pymismatch", "capture_bad:python_mismatch"),
]
EXTRACT_FAULTS = [
    ("no_marker", "gate output only\n", "extract_bad:no_record"),
    (
        "two_records",
        f"{BEGIN}\n{{}}\n{END}\n{BEGIN}\n{{}}\n{END}\n",
        "extract_bad:two_records",
    ),
    ("bad_json", f"{BEGIN}\n{{not json\n{END}\n", "extract_bad:json"),
    ("non_object", f"{BEGIN}\n[1, 2]\n{END}\n", "extract_bad:not_object"),
]


@pytest.mark.parametrize(
    ("name", "override", "want"), CONFIG_FAULTS, ids=[c[0] for c in CONFIG_FAULTS]
)
def test_ag2_ac_948_7_config_faults(
    tmp_path: Path, name: str, override: dict[str, Any], want: str
) -> None:
    repo, env = _repo(tmp_path, **override)
    result = _run(repo, env, "capture", "--config", "fsc.json")
    assert result.returncode == 2, (name, result.stdout + result.stderr)
    assert _lines(result)[-1] == want
    assert "Traceback" not in result.stderr
    assert "GATE RUN DIR" not in result.stdout


@pytest.mark.parametrize(("case", "want"), RUN_FAULTS, ids=[c[0] for c in RUN_FAULTS])
def test_ag2_ac_948_7_gate_run_faults(tmp_path: Path, case: str, want: str) -> None:
    repo, env = _repo(tmp_path)
    result = _run(repo, env, "capture", "--config", "fsc.json", case=case)
    assert result.returncode == 2, (case, result.stdout + result.stderr)
    assert _lines(result)[-1] == want
    assert "Traceback" not in result.stderr
    assert BEGIN not in result.stdout


@pytest.mark.parametrize(
    ("name", "text", "want"), EXTRACT_FAULTS, ids=[c[0] for c in EXTRACT_FAULTS]
)
def test_ag2_ac_948_7_extract_faults(
    tmp_path: Path, name: str, text: str, want: str
) -> None:
    log = tmp_path / "member.log"
    log.write_text(text, encoding="utf-8")
    out = tmp_path / "member.json"
    result = _run(
        tmp_path, _git_env(tmp_path), "extract", "--log", str(log), "--out", str(out)
    )
    assert result.returncode == 2, (name, result.stdout + result.stderr)
    assert _lines(result)[-1] == want
    assert "Traceback" not in result.stderr
    assert not out.exists()


def test_ag2_ac_948_7_compare_faults(tmp_path: Path) -> None:
    rec, _, _, _ = _capture(tmp_path)
    extra = _copy(rec)
    extra["bogus"] = 1
    result = _compare(tmp_path, rec, extra)
    assert result.returncode == 2
    assert _lines(result)[-1] == "compare_bad:unknown_key"
    assert "Traceback" not in result.stderr
    bad = _copy(rec)
    bad["tests"][ID_ONE] = "flaky"
    result = _compare(tmp_path, rec, bad)
    assert result.returncode == 2
    assert _lines(result)[-1] == "compare_bad:outcome"
    assert "Traceback" not in result.stderr


def test_ag2_ac_948_1_a_repeated_run_dir_line_names_one_folder(tmp_path: Path) -> None:
    """EA-10: the real gate prints ``GATE RUN DIR`` at its start and at its end; equal lines name one folder."""
    repo, env = _repo(tmp_path)
    result = _run(repo, env, "capture", "--config", "fsc.json", case="banner_twice")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("GATE RUN DIR ") == 2
    rec = _record(result.stdout)
    assert rec["tests"][ID_ONE] == "passed"
    assert "Traceback" not in result.stderr


def test_ag2_ac_948_7_two_different_run_dirs_are_refused(tmp_path: Path) -> None:
    """EA-10: two different ``GATE RUN DIR`` folders stay a fault."""
    repo, env = _repo(tmp_path)
    result = _run(repo, env, "capture", "--config", "fsc.json", case="banner_other")
    assert result.returncode == 2, result.stdout + result.stderr
    assert _lines(result)[-1] == "capture_bad:no_run_dir"
    assert "Traceback" not in result.stderr
    assert BEGIN not in result.stdout
