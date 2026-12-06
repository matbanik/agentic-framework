"""AC-1026.2 to AC-1026.6 of the fleet gaps plan: the facts a member reports about itself."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fleet_harness import FLEET_PY, Hub, fleet, run_cli, wait_until  # noqa: E402

EXPECTED_KEYS = (
    "os", "os_release", "arch", "cores", "memory_gb", "load", "executables", "disposable", "restorable",
    "fleet_version",
)
EXTRA_TOOLS = ("bash", "sh", "docker", "xvfb-run", "sudo")
GOOD_FACTS = {
    "os": "linux", "os_release": "Linux-6.8-x86_64-with-glibc2.39", "arch": "x86_64", "cores": 4,
    "memory_gb": 15.5, "load": 0.25, "executables": ["bash", "git", "python"], "disposable": False,
    "restorable": False, "fleet_version": "a" * 64,
}
PYTHON = Path(sys.executable).as_posix()
FIXTURE_NAME = "fixture"
FIXTURE_EMAIL = "1+fixture@users.noreply.github.com"


def fleet_sha() -> str:
    return hashlib.sha256(FLEET_PY.read_bytes()).hexdigest()


def write_member_json(home: Path, **extra) -> None:
    home.mkdir(parents=True, exist_ok=True)
    cfg = {"hub": "https://127.0.0.1:9", "pin": "0" * 64, "name": "alpha", "key": "fixture-key", **extra}
    (home / "member.json").write_text(json.dumps(cfg), encoding="utf-8")


def plant_tool(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        (folder / f"{name}.cmd").write_text("@exit /b 0\n", encoding="ascii")
    else:
        path = folder / name
        path.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        path.chmod(0o755)


# AC-1026.2: member_facts


def test_ac1026_2_fact_keys_and_tools_are_the_design_lists():
    assert tuple(fleet.FACT_KEYS) == EXPECTED_KEYS, "FACT_KEYS"
    assert tuple(fleet.FACT_TOOLS) == tuple(fleet.CAPABILITY_TOOLS) + EXTRA_TOOLS, "FACT_TOOLS"
    assert (fleet.FACT_TEXT_MAX, fleet.FACTS_REFRESH_S) == (128, 60), "FACT_TEXT_MAX and FACTS_REFRESH_S"


def test_ac1026_2_member_facts_has_exactly_the_keys_and_types(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    plant_tool(tools, "xvfb-run")
    plant_tool(tools, "fleetfaketool")
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ.get('PATH', '')}")
    facts = fleet.member_facts({})
    assert set(facts) == set(EXPECTED_KEYS), f"member_facts keys: {sorted(facts)}"
    for key in ("os", "os_release", "arch"):
        assert isinstance(facts[key], str) and 1 <= len(facts[key]) <= 128, key
    assert facts["os"] == sys.platform
    assert type(facts["cores"]) is int and 1 <= facts["cores"] <= 1024
    memory = facts["memory_gb"]
    assert memory is None or (type(memory) in (int, float) and 0 <= memory <= 65536)
    if os.name == "nt":
        assert facts["load"] is None, "load is null on Windows"
    else:
        assert facts["load"] is None or (type(facts["load"]) in (int, float) and facts["load"] >= 0)
    names = facts["executables"]
    assert names == sorted(set(names)), "executables is sorted and unique"
    assert set(names) <= set(fleet.FACT_TOOLS)
    assert "xvfb-run" in names, "a planted tool of FACT_TOOLS is found"
    assert "fleetfaketool" not in names, "a tool outside FACT_TOOLS never appears"
    assert facts["disposable"] is False and facts["restorable"] is False
    assert facts["fleet_version"] == fleet_sha()
    for key, value in facts.items():
        values = value if isinstance(value, list) else [value]
        for item in values:
            if isinstance(item, str):
                assert "/" not in item and "\\" not in item, f"{key} holds a path separator: {item}"


def test_ac1026_2_member_facts_pass_their_own_check():
    assert fleet.validate_facts(fleet.member_facts({})) is None


def test_ac1026_2_member_json_flags_reach_the_facts(tmp_path):
    home = tmp_path / "member"
    write_member_json(home, disposable=True)
    cfg = fleet.load_member_config(home)
    facts = fleet.member_facts(cfg)
    assert (facts["disposable"], facts["restorable"]) == (True, False)
    assert fleet.load_member_client(home).name == "alpha", "the client loads with the optional flags"


@pytest.mark.parametrize("key, value", [("disposable", "yes"), ("disposable", 1), ("restorable", None)])
def test_ac1026_2_a_non_bool_flag_stops_the_member_start(tmp_path, key, value):
    home = tmp_path / "member"
    write_member_json(home, **{key: value})
    r = run_cli(home, "member", timeout=60)
    assert r.returncode == 2, r.stdout + r.stderr
    assert f"bad_config:{key}" in r.stderr, f"expected bad_config:{key}, got: {r.stderr.strip()}"


@pytest.mark.parametrize(
    "change, code",
    [
        ({"bogus": 1}, "unknown_field:bogus"),
        ({"os": None}, "bad_field:facts"),
        ({"os": ""}, "bad_field:facts"),
        ({"os": "x" * 129}, "bad_field:facts"),
        ({"os_release": 3}, "bad_field:facts"),
        ({"arch": ["x86_64"]}, "bad_field:facts"),
        ({"cores": 0}, "bad_field:facts"),
        ({"cores": 1025}, "bad_field:facts"),
        ({"cores": True}, "bad_field:facts"),
        ({"cores": 2.0}, "bad_field:facts"),
        ({"memory_gb": -1}, "bad_field:facts"),
        ({"memory_gb": 65536.5}, "bad_field:facts"),
        ({"memory_gb": "16"}, "bad_field:facts"),
        ({"memory_gb": True}, "bad_field:facts"),
        ({"memory_gb": math.nan}, "bad_field:facts"),
        ({"load": -0.1}, "bad_field:facts"),
        ({"load": math.inf}, "bad_field:facts"),
        ({"load": "0.1"}, "bad_field:facts"),
        ({"executables": ["python", "bash"]}, "bad_field:facts"),
        ({"executables": ["bash", "bash"]}, "bad_field:facts"),
        ({"executables": ["fleetfaketool"]}, "bad_field:facts"),
        ({"executables": "bash"}, "bad_field:facts"),
        ({"disposable": 1}, "bad_field:facts"),
        ({"restorable": "true"}, "bad_field:facts"),
        ({"fleet_version": "A" * 64}, "bad_field:facts"),
        ({"fleet_version": "a" * 63}, "bad_field:facts"),
        ({"os_release": "ghp_" + "x" * 36}, "secret_in_message"),
    ],
)
def test_ac1026_2_validate_facts_refuses_each_bad_value(change, code):
    with pytest.raises(fleet.Refuse) as caught:
        fleet.validate_facts({**GOOD_FACTS, **change})
    assert caught.value.code == code


@pytest.mark.parametrize("key", EXPECTED_KEYS)
def test_ac1026_2_validate_facts_refuses_a_missing_key(key):
    with pytest.raises(fleet.Refuse) as caught:
        fleet.validate_facts({k: v for k, v in GOOD_FACTS.items() if k != key})
    assert caught.value.code == f"missing_field:{key}"


@pytest.mark.parametrize("value", [None, [], "facts", 3])
def test_ac1026_2_validate_facts_refuses_a_non_object(value):
    with pytest.raises(fleet.Refuse) as caught:
        fleet.validate_facts(value)
    assert caught.value.code == "bad_field:facts"


def test_ac1026_2_validate_facts_takes_null_memory_and_load():
    assert fleet.validate_facts({**GOOD_FACTS, "memory_gb": None, "load": None}) is None


# AC-1026.3 and AC-1026.4: the hub stores the facts and status shows them


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, f"git {args}: {r.stderr}"
    return r.stdout.strip()


def new_repo(path: Path, project: str, steps: list[list[str]]) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "config", "user.name", FIXTURE_NAME)
    git(path, "config", "user.email", FIXTURE_EMAIL)
    git(path, "config", "commit.gpgsign", "false")
    (path / ".agent").mkdir()
    manifest = {"v": 1, "project": project, "requires": ["python"], "commands": {"test": steps}}
    (path / ".agent" / "fleet.json").write_text(json.dumps(manifest), encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "--no-verify", "-m", "first")
    return path


@pytest.fixture(scope="module", autouse=True)
def global_identity(tmp_path_factory):
    config = tmp_path_factory.mktemp("gitconfig") / "global"
    config.write_text(f"[user]\n\tname = {FIXTURE_NAME}\n\temail = {FIXTURE_EMAIL}\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", str(config))
        yield


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path)
    h.start()
    yield h
    h.close()


def member_entry(hub: Hub, name: str) -> dict:
    r = hub.cli("status")
    assert r.returncode == 0, r.stdout + r.stderr
    return next(m for m in json.loads(r.stdout)["members"] if m["name"] == name)


def wait_online(hub: Hub, name: str) -> dict:
    return wait_until(lambda: (lambda e: e if e["online"] else None)(member_entry(hub, name)), timeout=40)


def session_of(hub: Hub, name: str) -> str:
    with sqlite3.connect(hub.db) as con:
        return con.execute("SELECT session FROM members WHERE name=?", (name,)).fetchone()[0]


def test_ac1026_3_status_shows_each_fact_flat_in_the_member_entry(hub):
    alpha = hub.pair("alpha")
    alpha.start()
    entry = wait_online(hub, "alpha")
    assert "facts_at" in entry, f"the member entry has no facts_at: {sorted(entry)}"
    for key in EXPECTED_KEYS:
        assert key in entry, f"the member entry has no fact {key}"
    assert type(entry["facts_at"]) in (int, float)
    assert entry["os"] == sys.platform
    assert entry["fleet_version"] == fleet_sha()
    assert type(entry["cores"]) is int and isinstance(entry["executables"], list)
    assert entry["capabilities"] is not None, "capabilities stay in the entry"


def test_ac1026_3_a_member_without_facts_shows_null_facts(hub):
    beta = hub.pair("beta")
    beta.hello()
    entry = member_entry(hub, "beta")
    assert "facts_at" in entry, f"the member entry has no facts_at: {sorted(entry)}"
    assert entry["facts_at"] is None
    for key in EXPECTED_KEYS:
        assert key in entry and entry[key] is None, f"fact {key} is not null for a member without facts"


def test_ac1026_3_a_hello_with_an_unknown_fact_key_is_refused(hub):
    beta = hub.pair("beta")
    beta.hello()
    before = {k: v for k, v in member_entry(hub, "beta").items() if k != "online"}
    body = {"capabilities": {}, "facts": {**GOOD_FACTS, "bogus": 1}}
    status, reply = hub.request("POST", "/v1/hello", body, key=beta.key())
    assert (status, reply) == (400, {"error": "unknown_field:bogus"}), "the hub checks each facts key"
    assert {k: v for k, v in member_entry(hub, "beta").items() if k != "online"} == before


def test_ac1026_3_a_hello_with_good_facts_is_stored(hub):
    beta = hub.pair("beta")
    status, reply = hub.request("POST", "/v1/hello", {"capabilities": {}, "facts": GOOD_FACTS}, key=beta.key())
    assert status == 200, f"a hello with facts was refused: {reply}"
    entry = member_entry(hub, "beta")
    assert {key: entry.get(key) for key in EXPECTED_KEYS} == GOOD_FACTS, "the facts are flat in the entry"


def test_ac1026_4_the_refresh_moves_facts_at_and_keeps_the_task(tmp_path):
    hub = Hub(tmp_path)
    hub.start()
    try:
        alpha = hub.pair("alpha")
        alpha.start(env={"FLEET_FACTS_REFRESH_S": "0.2"})
        wait_online(hub, "alpha")
        repo = new_repo(tmp_path / "repo", "long", [[PYTHON, "-c", "import time; time.sleep(12)"]])
        r = hub.cli("run", "alpha", "--repo", str(repo), "test")
        assert r.returncode == 0, r.stdout + r.stderr
        task = json.loads(r.stdout.strip().splitlines()[-1])["task"]
        client = hub.client()
        path = f"/v1/tasks/{task}"
        wait_until(lambda: fleet.api(client, "GET", path)["state"] == "working", timeout=30)
        session = session_of(hub, "alpha")
        first = member_entry(hub, "alpha").get("facts_at")
        assert first is not None, "facts_at is not set for a member that sent facts"
        later = wait_until(lambda: (lambda e: e if (e.get("facts_at") or 0) > first else None)(
            member_entry(hub, "alpha")), timeout=10)
        assert later["facts_at"] > first
        assert session_of(hub, "alpha") == session, "the refresh keeps the session"
        assert fleet.api(client, "GET", path)["state"] == "working", "the refresh does not fail the task"
        # The control: a second hello in the same check fails the working task.
        alpha.hello()
        info = wait_until(lambda: (lambda i: i if i["state"] == "failed" else None)(
            fleet.api(client, "GET", path)), timeout=10)
        assert info["status"]["reason"] == "member_restarted"
    finally:
        hub.close()


@pytest.mark.parametrize(
    "body, code",
    [
        ({"facts": {**GOOD_FACTS, "cores": 0}}, "bad_field:facts"),
        ({"facts": "x"}, "bad_field:facts"),
        ({"facts": {**GOOD_FACTS, "bogus": 1}}, "unknown_field:bogus"),
        ({}, "missing_field:facts"),
        ({"facts": GOOD_FACTS, "other": 1}, "unknown_field:other"),
    ],
)
def test_ac1026_4_a_bad_facts_post_is_refused(hub, body, code):
    beta = hub.pair("beta")
    client = beta.hello()
    status, reply = fleet.hub_request(client, "POST", "/v1/facts", body)
    assert (status, reply) == (400, {"error": code}), f"POST /v1/facts: {status} {reply}"


def test_ac1026_4_a_good_facts_post_keeps_the_session(hub):
    beta = hub.pair("beta")
    client = beta.hello()
    session = session_of(hub, "beta")
    status, reply = fleet.hub_request(client, "POST", "/v1/facts", {"facts": GOOD_FACTS})
    assert status == 200, f"POST /v1/facts: {status} {reply}"
    assert session_of(hub, "beta") == session
    entry = member_entry(hub, "beta")
    assert entry.get("cores") == GOOD_FACTS["cores"] and entry.get("facts_at") is not None


# AC-1026.5: the hello and refresh fallbacks for an old hub


def stub_calls(monkeypatch, answers: list):
    calls: list[tuple[str, str, object]] = []

    def call(client, method, path, body=None, raw=None):
        calls.append((method, path, body))
        answer = answers.pop(0)
        if isinstance(answer, str):
            raise fleet.Refuse(answer)
        return answer

    monkeypatch.setattr(fleet, "member_call", call)
    return calls


def stub_client():
    return fleet.Client("https://127.0.0.1:9", "0" * 64, "fixture-key", name="alpha", capabilities={})


def test_ac1026_5_a_hub_that_takes_facts_gets_one_hello(monkeypatch):
    calls = stub_calls(monkeypatch, [{"session": "s1"}])
    client = stub_client()
    assert fleet.member_hello(client, GOOD_FACTS) is True
    assert client.session == "s1"
    assert calls == [("POST", "/v1/hello", {"capabilities": {}, "facts": GOOD_FACTS})]


def test_ac1026_5_an_old_hub_gets_one_hello_without_facts(monkeypatch):
    calls = stub_calls(monkeypatch, ["unknown_field:facts", {"session": "s2"}])
    client = stub_client()
    assert fleet.member_hello(client, GOOD_FACTS) is False, "the refresh turns off"
    assert client.session == "s2"
    assert calls == [
        ("POST", "/v1/hello", {"capabilities": {}, "facts": GOOD_FACTS}),
        ("POST", "/v1/hello", {"capabilities": {}}),
    ]


def test_ac1026_5_another_hello_refusal_is_raised_after_one_call(monkeypatch):
    calls = stub_calls(monkeypatch, ["bad_field:capabilities", {"session": "never"}])
    with pytest.raises(fleet.Refuse) as caught:
        fleet.member_hello(stub_client(), GOOD_FACTS)
    assert caught.value.code == "bad_field:capabilities"
    assert len(calls) == 1


def test_ac1026_5_the_refresh_posts_the_facts(monkeypatch):
    calls = stub_calls(monkeypatch, [{"ok": True}])
    assert fleet.refresh_facts(stub_client(), GOOD_FACTS) is True
    assert calls == [("POST", "/v1/facts", {"facts": GOOD_FACTS})]


def test_ac1026_5_a_404_on_the_refresh_turns_it_off(monkeypatch):
    calls = stub_calls(monkeypatch, ["not_found"])
    assert fleet.refresh_facts(stub_client(), GOOD_FACTS) is False
    assert len(calls) == 1


def test_ac1026_5_another_refresh_refusal_is_raised(monkeypatch):
    calls = stub_calls(monkeypatch, ["stale_session"])
    with pytest.raises(fleet.Refuse) as caught:
        fleet.refresh_facts(stub_client(), GOOD_FACTS)
    assert caught.value.code == "stale_session"
    assert len(calls) == 1


def test_ac1026_5_the_refresh_period_reads_the_environment_only_when_set(monkeypatch):
    monkeypatch.delenv("FLEET_FACTS_REFRESH_S", raising=False)
    assert fleet.facts_refresh_s() == fleet.FACTS_REFRESH_S
    monkeypatch.setenv("FLEET_FACTS_REFRESH_S", "0.2")
    assert fleet.facts_refresh_s() == 0.2


# AC-1026.6: the members table gains the facts columns


FWB_MEMBERS = """
CREATE TABLE members (
    name TEXT PRIMARY KEY,
    key_sha256 TEXT NOT NULL,
    session TEXT,
    last_seen REAL,
    capabilities TEXT
);
"""


def members_columns(db: Path) -> list[str]:
    with sqlite3.connect(db) as con:
        return [row[1] for row in con.execute("PRAGMA table_info(members)")]


def members_state(db: Path) -> tuple:
    with sqlite3.connect(db) as con:
        sql = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='members'").fetchone()[0]
        rows = con.execute("SELECT name, key_sha256, capabilities FROM members ORDER BY name").fetchall()
    return sql, rows


def test_ac1026_6_an_old_database_gains_the_columns_once(tmp_path):
    hub = Hub(tmp_path)
    hub.hub_dir.mkdir(parents=True)
    with sqlite3.connect(hub.db) as con:
        con.executescript(FWB_MEMBERS)
        con.execute("INSERT INTO members (name, key_sha256, capabilities) VALUES ('old', ?, '{}')", ("c" * 64,))
    con.close()
    try:
        hub.start()
        columns = members_columns(hub.db)
        assert "facts" in columns and "facts_at" in columns, f"members columns: {columns}"
        first = members_state(hub.db)
        assert first[1] == [("old", "c" * 64, "{}")], "the row is kept"
        hub.stop()
        time.sleep(0.2)
        hub.start()
        assert members_state(hub.db) == first, "a second start changes nothing"
        assert members_columns(hub.db).count("facts") == 1
    finally:
        hub.close()
