"""AC-1026.7 and AC-1026.8 of the fleet gaps plan: shard values and named slots for a run."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fleet_harness import Hub, fleet, new_envelope, wait_until  # noqa: E402

PYTHON = Path(sys.executable).as_posix()
FIXTURE_NAME = "fixture"
FIXTURE_EMAIL = "1+fixture@users.noreply.github.com"
SHARD_NAMES = ("FLEET_SHARD_INDEX", "FLEET_SHARD_TOTAL", "FLEET_SHARD")
PRINT_SHARD = [
    PYTHON, "-c",
    "import os; print('S=' + '|'.join(os.environ.get(k, '-') for k in "
    "('FLEET_SHARD_INDEX', 'FLEET_SHARD_TOTAL', 'FLEET_SHARD')), flush=True)",
]
PARENT_SHARD = {"FLEET_SHARD": "9/9", "FLEET_SHARD_INDEX": "9", "FLEET_SHARD_TOTAL": "9"}


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, f"git {args}: {r.stderr}"
    return r.stdout.strip()


def new_repo(path: Path, project: str, commands: dict) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "config", "user.name", FIXTURE_NAME)
    git(path, "config", "user.email", FIXTURE_EMAIL)
    git(path, "config", "commit.gpgsign", "false")
    (path / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (path / "tracked.txt").write_text("committed\n", encoding="utf-8")
    (path / ".agent").mkdir()
    manifest = {"v": 1, "project": project, "requires": ["python"], "commands": commands}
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


def wait_task(hub: Hub, task: str, log: Path | None = None) -> tuple[int, dict]:
    args = ["wait", task, "--timeout", "90"] + (["--log", str(log)] if log else [])
    r = hub.cli(*args, timeout=120)
    return r.returncode, last_json(r)


def run_and_log(hub: Hub, repo: Path, tmp_path: Path, *extra: str) -> str:
    run = run_task(hub, repo, "show", *extra)
    log = tmp_path / f"log-{run['task']}.txt"
    code, out = wait_task(hub, run["task"], log)
    assert code == 0, out
    return log.read_text(encoding="utf-8", errors="replace")


@pytest.fixture(scope="module", autouse=True)
def global_identity(tmp_path_factory):
    config = tmp_path_factory.mktemp("gitconfig") / "global"
    config.write_text(f"[user]\n\tname = {FIXTURE_NAME}\n\temail = {FIXTURE_EMAIL}\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", str(config))
        yield


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    """One hub and one running member whose own environment sets the three shard names."""
    tmp = tmp_path_factory.mktemp("rig")
    h = Hub(tmp)
    h.start()
    member = h.pair("alpha")
    member.start(env=PARENT_SHARD)
    wait_until(lambda: h.request("GET", "/v1/members", key=h.client().key)[1]["members"][0]["online"], timeout=40)
    yield h, member
    h.close()


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path)
    h.start()
    yield h
    h.close()


# AC-1026.7: shard


def test_ac1026_7_a_shard_reaches_the_step(rig, tmp_path):
    hub, _ = rig
    repo = new_repo(tmp_path / "repo", "shard-on", {"show": [PRINT_SHARD]})
    text = run_and_log(hub, repo, tmp_path, "--shard", "2/3")
    assert "S=2|3|2/3" in text, f"the --shard values did not reach the step: {text!r}"


def test_ac1026_7_no_shard_means_no_shard_names_in_the_step(rig, tmp_path):
    hub, _ = rig
    repo = new_repo(tmp_path / "repo", "shard-off", {"show": [PRINT_SHARD]})
    text = run_and_log(hub, repo, tmp_path)
    assert "S=-|-|-" in text, f"FLEET_SHARD names of the member's environment reached a step with no shard: {text!r}"


@pytest.mark.parametrize("value", ["0/3", "4/3", "1/65", "x", "1/0", "2", " 1/3"])
def test_ac1026_7_a_bad_shard_is_refused_before_any_task(rig, tmp_path, value):
    hub, _ = rig
    repo = new_repo(tmp_path / "repo", "shard-bad", {"show": [PRINT_SHARD]})
    blobs = sorted(p.name for p in (hub.hub_dir / "blobs").iterdir())
    rows = hub.rows()
    r = hub.cli("run", "alpha", "--repo", str(repo), "show", "--shard", value)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "bad_field:shard" in r.stderr, f"--shard {value!r}: {r.stderr.strip()}"
    assert hub.rows() == rows and sorted(p.name for p in (hub.hub_dir / "blobs").iterdir()) == blobs


def test_ac1026_7_step_env_sets_or_removes_the_shard_names(monkeypatch):
    for name, value in PARENT_SHARD.items():
        monkeypatch.setenv(name, value)
    plain = fleet.step_env(None)
    assert not set(SHARD_NAMES) & set(plain), "step_env(None) keeps a shard name"
    assert plain.get("PATH") is not None or plain.get("Path") is not None, "the rest of the environment stays"
    shard = fleet.step_env({"k": 2, "n": 3})
    assert {name: shard[name] for name in SHARD_NAMES} == {
        "FLEET_SHARD_INDEX": "2", "FLEET_SHARD_TOTAL": "3", "FLEET_SHARD": "2/3",
    }


def test_ac1026_7_the_shard_limit_is_64():
    assert fleet.SHARD_MAX == 64


# AC-1026.8: slot


def slot_dir(member, project: str, label: str | None = None) -> Path:
    return member.home / "slots" / (f"{project}@{label}" if label else project)


def test_ac1026_8_a_named_slot_is_its_own_folder(rig, tmp_path):
    hub, member = rig
    repo = new_repo(tmp_path / "repo", "slotted", {"show": [PRINT_SHARD]})
    run_and_log(hub, repo, tmp_path, "--slot", "a")
    run_and_log(hub, repo, tmp_path, "--slot", "b")
    run_and_log(hub, repo, tmp_path)
    for label in ("a", "b", None):
        assert (slot_dir(member, "slotted", label) / "tracked.txt").exists(), f"slot folder for label {label}"


def test_ac1026_8_fresh_slot_removes_ignored_files_and_its_absence_keeps_them(rig, tmp_path):
    hub, member = rig
    repo = new_repo(tmp_path / "repo", "fresh", {"show": [PRINT_SHARD]})
    run_and_log(hub, repo, tmp_path, "--slot", "a")
    planted = slot_dir(member, "fresh", "a") / "ignored.txt"
    planted.write_text("planted\n", encoding="utf-8")
    run_and_log(hub, repo, tmp_path, "--slot", "a")
    assert planted.exists(), "a run without --fresh-slot keeps an ignored file"
    run_and_log(hub, repo, tmp_path, "--slot", "a", "--fresh-slot")
    assert not planted.exists(), "a --fresh-slot run removes an ignored file"
    assert (slot_dir(member, "fresh", "a") / "tracked.txt").exists()


@pytest.mark.parametrize("label", ["Bad/Name", "..", "a b", "-x" * 20])
def test_ac1026_8_a_bad_slot_label_is_refused(rig, tmp_path, label):
    hub, _ = rig
    repo = new_repo(tmp_path / "repo", "slot-bad", {"show": [PRINT_SHARD]})
    rows = hub.rows()
    r = hub.cli("run", "alpha", "--repo", str(repo), "show", "--slot", label)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "bad_field:slot" in r.stderr, f"--slot {label!r}: {r.stderr.strip()}"
    assert hub.rows() == rows


# The hub and the member share one check of the optional run fields.


def run_body(**over) -> dict:
    return {"project": "demo", "command": "test", "timeout_s": 60, **over}


BAD_OPTIONS = [
    ({"shard": {"k": 0, "n": 3}}, "bad_field:shard"),
    ({"shard": {"k": 4, "n": 3}}, "bad_field:shard"),
    ({"shard": {"k": 1, "n": 65}}, "bad_field:shard"),
    ({"shard": {"k": True, "n": 2}}, "bad_field:shard"),
    ({"shard": {"k": 1}}, "bad_field:shard"),
    ({"shard": {"k": 1, "n": 2, "x": 1}}, "bad_field:shard"),
    ({"shard": "1/2"}, "bad_field:shard"),
    ({"shard": None}, "bad_field:shard"),
    ({"slot": "Bad/Name"}, "bad_field:slot"),
    ({"slot": 3}, "bad_field:slot"),
    ({"fresh_slot": False}, "bad_field:fresh_slot"),
    ({"fresh_slot": "true"}, "bad_field:fresh_slot"),
]


@pytest.mark.parametrize("over, code", BAD_OPTIONS)
def test_ac1026_7_8_check_run_options_refuses_each_bad_value(over, code):
    with pytest.raises(fleet.Refuse) as caught:
        fleet.check_run_options(run_body(**over))
    assert caught.value.code == code


def test_ac1026_7_8_check_run_options_takes_the_good_values():
    assert fleet.check_run_options(run_body(shard={"k": 64, "n": 64}, slot="ci-1", fresh_slot=True)) is None
    assert fleet.check_run_options(run_body()) is None


def post_run(hub: Hub, to: str, body: dict):
    data = b"not a bundle"
    bundle = hashlib.sha256(data).hexdigest()
    fleet.api(hub.client(), "PUT", f"/v1/blobs/{bundle}", raw=data)
    env = new_envelope("orchestrator", to, "run", body=body,
                       refs={"commit": "a" * 40, "tree": "b" * 40, "bundle": bundle})
    return hub.request("POST", "/v1/tasks", env, key=hub.client().key)


@pytest.mark.parametrize("over, code", BAD_OPTIONS)
def test_ac1026_7_8_the_hub_refuses_each_bad_option(hub, over, code):
    hub.pair("beta")
    rows = hub.rows()
    assert post_run(hub, "beta", run_body(**over)) == (400, {"error": code})
    assert hub.rows() == rows


def test_ac1026_7_8_the_hub_takes_a_run_with_every_option(hub):
    hub.pair("beta")
    status, reply = post_run(hub, "beta", run_body(shard={"k": 2, "n": 3}, slot="a", fresh_slot=True))
    assert status == 200, f"a run with shard, slot and fresh_slot was refused: {reply}"
    assert tuple(fleet.RUN_BODY_FIELDS) == ("project", "command", "timeout_s")
    assert tuple(fleet.RUN_BODY_OPTIONAL) == ("shard", "slot", "fresh_slot")
