"""AC-1026.9 to AC-1026.11 of the fleet gaps plan: result files, run proofs and the fetch verb."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fleet_harness import FLEET_PY, Hub, fleet, new_envelope, wait_until  # noqa: E402

PYTHON = Path(sys.executable).as_posix()
FIXTURE_NAME = "fixture"
FIXTURE_EMAIL = "1+fixture@users.noreply.github.com"
RESULT = "out/result.json"
PROOF_FIELDS = {
    "schema", "task", "member", "project", "command", "tree", "platform", "os_release", "fleet_version", "shard",
    "slot", "fresh_slot", "state", "reason", "exit_code", "duration_s", "started_at", "ended_at", "log_sha256",
    "result", "result_sha256", "result_error",
}
ISO_Z = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")
GOOD = {"v": 1, "project": "demo", "requires": ["python"], "commands": {"test": [["python", "-V"]]}}


def writer(code: str) -> list[str]:
    """A step that makes out/ and runs ``code`` in the slot."""
    return [PYTHON, "-c", "import json, os, sys; os.makedirs('out', exist_ok=True)\n" + code]


WRITE_GOOD = writer("open('out/result.json', 'w', encoding='utf-8').write(json.dumps({'passed': 3, 'failed': 0}))")
WRITE_BIG = writer("open('out/result.json', 'w', encoding='utf-8').write('[' + '0,' * 600000 + '0]')")
WRITE_BAD = writer("open('out/result.json', 'wb').write(b'\\xff not json')")
WRITE_AND_FAIL = writer(
    "open('out/result.json', 'w', encoding='utf-8').write(json.dumps({'passed': 0}))\nsys.exit(1)"
)
NOOP = [PYTHON, "-V"]


# AC-1026.9: results in the manifest


def test_ac1026_9_a_manifest_with_results_is_accepted():
    assert fleet.validate_manifest({**GOOD, "results": {"test": RESULT}}) is None
    assert fleet.validate_manifest({**GOOD, "results": {"test": "a" * 195 + ".json"}}) is None
    assert fleet.validate_manifest(GOOD) is None, "a manifest of the old form still passes"


@pytest.mark.parametrize(
    "results",
    [
        {"nosuch": RESULT},
        {"test": "/out/result.json"},
        {"test": "out/../result.json"},
        {"test": ".."},
        {"test": "out\\result.json"},
        {"test": "C:/out/result.json"},
        {"test": "c:result.json"},
        {"test": "a" * 196 + ".json"},
        {"test": ""},
        {"test": 3},
        {"test": None},
        RESULT,
        [RESULT],
    ],
)
def test_ac1026_9_a_bad_results_value_is_refused(results):
    assert fleet.validate_manifest({**GOOD, "results": results}) == "bad_field:results"


def test_ac1026_9_other_unknown_keys_are_still_refused():
    assert fleet.validate_manifest({**GOOD, "results": {"test": RESULT}, "extra": 1}) == (
        "bad_manifest:unknown_key:extra"
    )
    assert fleet.RESULT_PATH_MAX == 200 and fleet.RESULT_MAX_BYTES == 1048576
    assert fleet.PROOF_SCHEMA == "fleet-proof/1"


# Fixtures and helpers for AC-1026.10 and AC-1026.11


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, f"git {args}: {r.stderr}"
    return r.stdout.strip()


def new_repo(path: Path, project: str, commands: dict, results: dict) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "config", "user.name", FIXTURE_NAME)
    git(path, "config", "user.email", FIXTURE_EMAIL)
    git(path, "config", "commit.gpgsign", "false")
    (path / ".gitignore").write_text("out/\nlink\n", encoding="utf-8")
    (path / "tracked.txt").write_text("committed\n", encoding="utf-8")
    (path / ".agent").mkdir()
    manifest = {"v": 1, "project": project, "requires": ["python"], "commands": commands}
    if results:
        manifest["results"] = results
    (path / ".agent" / "fleet.json").write_text(json.dumps(manifest), encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "--no-verify", "-m", "first")
    return path


def last_json(r: subprocess.CompletedProcess) -> dict:
    assert r.stdout.strip(), r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def run_task(hub: Hub, repo: Path, command: str, *extra: str) -> dict:
    r = hub.cli("run", "alpha", "--repo", str(repo), command, *extra)
    assert r.returncode == 0, r.stdout + r.stderr
    return last_json(r)


def wait_task(hub: Hub, task: str) -> tuple[int, dict]:
    r = hub.cli("wait", task, "--timeout", "90", timeout=120)
    return r.returncode, last_json(r)


def proof_of(hub: Hub, out: dict) -> tuple[dict, bytes]:
    assert out.get("proof"), f"the wait output has no proof: {sorted(out)}"
    data = (hub.hub_dir / "blobs" / out["proof"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == out["proof"]
    return json.loads(data.decode("utf-8")), data


def slot_dir(member, project: str) -> Path:
    return member.home / "slots" / project


def run_case(hub: Hub, tmp_path: Path, project: str, steps: list, results: dict | None = None,
             *extra: str, command: str = "make") -> tuple[int, dict, dict, bytes]:
    repo = new_repo(tmp_path / "repo", project, {command: steps}, {command: RESULT} if results is None else results)
    run = run_task(hub, repo, command, *extra)
    code, out = wait_task(hub, run["task"])
    proof, data = proof_of(hub, out)
    return code, out, proof, data


@pytest.fixture(scope="module", autouse=True)
def global_identity(tmp_path_factory):
    config = tmp_path_factory.mktemp("gitconfig") / "global"
    config.write_text(f"[user]\n\tname = {FIXTURE_NAME}\n\temail = {FIXTURE_EMAIL}\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", str(config))
        yield


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rig")
    h = Hub(tmp)
    h.start()
    member = h.pair("alpha")
    member.start()
    wait_until(lambda: h.request("GET", "/v1/members", key=h.client().key)[1]["members"][0]["online"], timeout=40)
    yield h, member
    h.close()


# AC-1026.10: the proof of a run


def test_ac1026_10_a_completed_run_has_a_full_proof(rig, tmp_path):
    hub, member = rig
    repo = new_repo(tmp_path / "repo", "proof-good", {"make": [WRITE_GOOD]}, {"make": RESULT})
    run = run_task(hub, repo, "make")
    code, out = wait_task(hub, run["task"])
    assert code == 0, out
    proof, data = proof_of(hub, out)
    assert set(proof) == PROOF_FIELDS
    assert data == json.dumps(proof, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    written = (slot_dir(member, "proof-good") / RESULT).read_bytes()
    assert proof["schema"] == "fleet-proof/1"
    assert (proof["task"], proof["member"], proof["project"], proof["command"]) == (
        run["task"], "alpha", "proof-good", "make",
    )
    assert proof["tree"] == run["tree"] == out["tree"]
    assert proof["platform"] == {"sys_platform": sys.platform, "machine": platform.machine()}
    assert isinstance(proof["os_release"], str) and proof["os_release"]
    assert proof["fleet_version"] == hashlib.sha256(FLEET_PY.read_bytes()).hexdigest()
    assert (proof["shard"], proof["slot"], proof["fresh_slot"]) == (None, None, False)
    assert (proof["state"], proof["reason"], proof["exit_code"]) == ("completed", None, 0)
    assert type(proof["duration_s"]) in (int, float) and proof["duration_s"] >= 0
    assert ISO_Z.match(proof["started_at"]) and ISO_Z.match(proof["ended_at"])
    assert proof["started_at"] <= proof["ended_at"]
    assert proof["log_sha256"] == out["log"]
    assert proof["result"] == {"passed": 3, "failed": 0} == json.loads(written)
    assert proof["result_sha256"] == hashlib.sha256(written).hexdigest()
    assert proof["result_error"] is None


def test_ac1026_10_the_proof_names_the_run_options(rig, tmp_path):
    hub, _ = rig
    _, _, proof, _ = run_case(hub, tmp_path, "proof-options", [WRITE_GOOD], None,
                              "--shard", "1/2", "--slot", "p", "--fresh-slot")
    assert (proof["shard"], proof["slot"], proof["fresh_slot"]) == ({"k": 1, "n": 2}, "p", True)


def test_ac1026_10_a_command_without_results_has_null_result_fields(rig, tmp_path):
    hub, _ = rig
    _, _, proof, _ = run_case(hub, tmp_path, "proof-none", [NOOP], {})
    assert (proof["result"], proof["result_sha256"], proof["result_error"]) == (None, None, None)
    assert proof["state"] == "completed"


def assert_error(proof: dict, code: str) -> None:
    assert (proof["result"], proof["result_sha256"], proof["result_error"]) == (None, None, code)


def test_ac1026_10_no_file_gives_result_absent(rig, tmp_path):
    hub, _ = rig
    _, _, proof, _ = run_case(hub, tmp_path, "proof-absent", [NOOP])
    assert_error(proof, "result_absent")


def test_ac1026_10_a_stale_file_is_removed_before_the_run(rig, tmp_path):
    hub, member = rig
    stale = slot_dir(member, "proof-stale") / RESULT
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps({"old": True}), encoding="utf-8")
    _, _, proof, _ = run_case(hub, tmp_path, "proof-stale", [NOOP])
    assert_error(proof, "result_absent")
    assert not stale.exists(), "the stale file is removed before the run"


def test_ac1026_10_a_large_file_gives_result_too_large_and_a_warn_line(rig, tmp_path):
    hub, member = rig
    _, _, proof, _ = run_case(hub, tmp_path, "proof-big", [WRITE_BIG])
    assert_error(proof, "result_too_large")
    size = (slot_dir(member, "proof-big") / RESULT).stat().st_size
    assert size > fleet.RESULT_MAX_BYTES
    line = (
        f"limit_applied limit_name=RESULT_MAX_BYTES configured_value=1048576 observed_value={size} window=run"
    )
    log = member.home / "member-test.log"
    wait_until(lambda: line in log.read_text(encoding="utf-8", errors="replace"), timeout=10)


def test_ac1026_10_a_file_that_is_not_json_gives_result_not_json(rig, tmp_path):
    hub, _ = rig
    _, _, proof, _ = run_case(hub, tmp_path, "proof-bad", [WRITE_BAD])
    assert_error(proof, "result_not_json")


def test_ac1026_10_a_folder_at_the_result_path_is_kept(rig, tmp_path):
    hub, member = rig
    folder = slot_dir(member, "proof-folder") / RESULT
    folder.mkdir(parents=True)
    (folder / "inner.txt").write_text("kept\n", encoding="utf-8")
    _, _, proof, _ = run_case(hub, tmp_path, "proof-folder", [NOOP])
    assert_error(proof, "result_not_json")
    assert folder.is_dir() and (folder / "inner.txt").read_text(encoding="utf-8") == "kept\n"


@pytest.mark.skipif(os.name == "nt", reason="a file symlink needs extra rights on Windows")
def test_ac1026_10_a_file_link_out_of_the_slot_gives_result_outside_slot(rig, tmp_path):
    hub, member = rig
    outside = tmp_path / "outside.json"
    outside.write_bytes(b'{"outside": true}')
    link = slot_dir(member, "proof-link") / RESULT
    link.parent.mkdir(parents=True)
    os.symlink(outside, link)
    _, _, proof, _ = run_case(hub, tmp_path, "proof-link", [NOOP])
    assert_error(proof, "result_outside_slot")
    assert outside.read_bytes() == b'{"outside": true}'
    assert link.is_symlink()


def test_ac1026_10_a_linked_parent_folder_gives_result_outside_slot(rig, tmp_path):
    hub, member = rig
    target = tmp_path / "outside-dir"
    target.mkdir()
    sentinel = target / "result.json"
    sentinel.write_bytes(b'{"sentinel": 1}')
    slot = slot_dir(member, "proof-parent")
    slot.mkdir(parents=True)
    link = slot / "link"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)
    try:
        _, _, proof, _ = run_case(hub, tmp_path, "proof-parent", [NOOP], {"make": "link/result.json"})
        assert_error(proof, "result_outside_slot")
        assert sentinel.read_bytes() == b'{"sentinel": 1}', "the outside sentinel is unchanged"
    finally:
        if os.name == "nt":
            os.rmdir(link)
        else:
            os.unlink(link)


def test_ac1026_10_a_failed_run_has_a_proof(rig, tmp_path):
    hub, _ = rig
    code, out, proof, _ = run_case(hub, tmp_path, "proof-failed", [WRITE_AND_FAIL])
    assert code == fleet.EXIT_CODES["failed"], out
    assert (proof["state"], proof["reason"], proof["exit_code"]) == ("failed", "nonzero_exit", 1)
    assert proof["result"] == {"passed": 0} and proof["result_error"] is None


def test_ac1026_10_a_rejected_run_has_no_proof(rig, tmp_path):
    hub, _ = rig
    repo = new_repo(tmp_path / "repo", "proof-rejected", {"make": [NOOP]}, {"make": RESULT})
    run = run_task(hub, repo, "nosuch")
    code, out = wait_task(hub, run["task"])
    assert (code, out["state"], out["reason"]) == (fleet.EXIT_CODES["rejected"], "rejected", "unknown_command")
    assert "proof" in out, f"the wait output has no proof key: {sorted(out)}"
    assert out["proof"] is None


# AC-1026.11: fetch


def fetch(hub: Hub, task: str, out: Path):
    return hub.cli("fetch", task, "--out", str(out))


def test_ac1026_11_fetch_writes_the_proof_bytes(rig, tmp_path):
    hub, _ = rig
    _, out, _, data = run_case(hub, tmp_path, "fetch-good", [WRITE_GOOD])
    folder = tmp_path / "fetched"
    folder.mkdir()
    target = folder / "proof.json"
    r = fetch(hub, out["task"], target)
    assert r.returncode == 0, r.stdout + r.stderr
    assert hashlib.sha256(target.read_bytes()).hexdigest() == out["proof"]
    assert target.read_bytes() == data
    assert sorted(p.name for p in folder.iterdir()) == ["proof.json"], "no temp file is left"


def assert_fetch_refused(r: subprocess.CompletedProcess, folder: Path, code: str) -> None:
    assert r.returncode == 2, r.stdout + r.stderr
    assert code in r.stderr, f"expected {code}, got: {r.stderr.strip()}"
    assert list(folder.iterdir()) == [], "no out file after a failed fetch"


def test_ac1026_11_a_task_without_a_proof_gives_fetch_bad_no_proof(rig, tmp_path):
    hub, _ = rig
    repo = new_repo(tmp_path / "repo", "fetch-none", {"make": [NOOP]}, {"make": RESULT})
    run = run_task(hub, repo, "nosuch")
    assert wait_task(hub, run["task"])[0] == fleet.EXIT_CODES["rejected"]
    folder = tmp_path / "fetched"
    folder.mkdir()
    assert_fetch_refused(fetch(hub, run["task"], folder / "proof.json"), folder, "fetch_bad:no_proof")


def test_ac1026_11_a_changed_proof_blob_gives_fetch_bad_sha(rig, tmp_path):
    hub, _ = rig
    _, out, _, data = run_case(hub, tmp_path, "fetch-sha", [WRITE_GOOD])
    (hub.hub_dir / "blobs" / out["proof"]).write_bytes(data + b" ")
    folder = tmp_path / "fetched"
    folder.mkdir()
    assert_fetch_refused(fetch(hub, out["task"], folder / "proof.json"), folder, "fetch_bad:sha")


def claim_ping(hub: Hub, name: str):
    """Pair a second member, give it a ping task and claim the task. Returns (client, task id)."""
    member = hub.pair(name)
    client = member.hello()
    fleet.api(hub.client(), "POST", "/v1/tasks", new_envelope("orchestrator", name, "ping"))
    task = fleet.api(client, "GET", "/v1/tasks/next")["task"]
    assert task, "the ping task was not handed out"
    return client, task["task_id"]


def post_proof(client, task_id: str, proof) -> tuple[int, dict]:
    env = fleet.new_message(client.name, "orchestrator", "status", {"state": "completed", "proof": proof}, task_id)
    return fleet.hub_request(client, "POST", f"/v1/tasks/{task_id}/status", env)


def test_ac1026_11_a_blob_that_is_not_a_proof_gives_fetch_bad_schema(rig, tmp_path):
    hub, _ = rig
    client, task_id = claim_ping(hub, "beta")
    data = b'{"schema":"other/1"}'
    sha = hashlib.sha256(data).hexdigest()
    fleet.api(client, "PUT", f"/v1/blobs/{sha}", raw=data)
    status, reply = post_proof(client, task_id, sha)
    assert status == 200, reply
    folder = tmp_path / "fetched"
    folder.mkdir()
    assert_fetch_refused(fetch(hub, task_id, folder / "proof.json"), folder, "fetch_bad:schema")


def test_ac1026_11_an_out_path_that_cannot_be_written_gives_fetch_bad_out(rig, tmp_path):
    hub, _ = rig
    _, out, _, _ = run_case(hub, tmp_path, "fetch-out", [WRITE_GOOD])
    r = fetch(hub, out["task"], tmp_path / "missing" / "proof.json")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "fetch_bad:out" in r.stderr, f"expected fetch_bad:out, got: {r.stderr.strip()}"
    assert not (tmp_path / "missing").exists()


def test_ac1026_11_a_bad_proof_value_is_refused(rig):
    hub, _ = rig
    client, task_id = claim_ping(hub, "gamma")
    for value in ("xyz", "0" * 64, "A" * 64, 3, None):
        assert post_proof(client, task_id, value) == (400, {"error": "bad_field:proof"}), f"proof {value!r}"
