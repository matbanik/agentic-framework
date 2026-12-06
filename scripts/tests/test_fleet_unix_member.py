"""AC-1026.12 of the fleet gaps plan: the POSIX member path and its bootstrap steps.

The patched-os.name tests follow the AC-29 POSIX tests of test_fleet_run.py: Python 3.12 picks the Path class
from os.name, so the patch covers the run_steps call only, and no Path is made while it is in place.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fleet_harness import fleet  # noqa: E402

SLEEPER = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"]
SHARD_ENV = {"FLEET_SHARD_INDEX": "1", "FLEET_SHARD_TOTAL": "2", "FLEET_SHARD": "1/2"}
PRINT_SHARD = [
    sys.executable, "-c",
    "import os; print('S=' + '|'.join(os.environ.get(k, '-') for k in "
    "('FLEET_SHARD_INDEX', 'FLEET_SHARD_TOTAL', 'FLEET_SHARD')), flush=True)",
]
PLIST_TAGS = {"key", "string", "array", "dict", "plist", "true", "false"}
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


class FakeGroup:
    """Stands in for os.killpg. SIGKILL, or SIGTERM when the group obeys it, ends the step's process."""

    def __init__(self, obeys_term: bool = False):
        self.obeys_term = obeys_term
        self.calls: list[tuple[int, int]] = []
        self.pid: int | None = None
        self.ended = False

    def killpg(self, pgid: int, sig: int) -> None:
        self.calls.append((pgid, sig))
        if self.ended:
            raise ProcessLookupError(3, "No such process")
        if sig == 9 or (sig == 15 and self.obeys_term):
            os.kill(pgid, 15)  # TerminateProcess on Windows, SIGTERM on POSIX: either ends the sleeper
            self.ended = True

    def signals(self) -> list[int]:
        return [sig for _, sig in self.calls if sig]


def run_as_posix(monkeypatch, tmp_path, group: FakeGroup, grace: float, steps=None, timeout_s: int = 2, **kw):
    """Run the steps with a POSIX os.name and the fake killpg. Returns (code, reason, Popen kwargs, log text)."""
    seen: dict = {}
    real_popen = subprocess.Popen

    def popen(argv, **popen_kw):
        seen.update(popen_kw)
        proc = real_popen(argv, **popen_kw)
        group.pid = proc.pid
        return proc

    def no_taskkill(argv, **_):
        raise AssertionError(f"the POSIX path ran {argv[0]}")

    log = tmp_path / "run.log"
    monkeypatch.setattr(fleet.subprocess, "Popen", popen)
    monkeypatch.setattr(fleet.subprocess, "run", no_taskkill)
    monkeypatch.setattr(fleet, "KILL_GRACE_S", grace)
    with monkeypatch.context() as m:
        m.setattr(fleet.os, "name", "posix")
        m.setattr(fleet.os, "killpg", group.killpg, raising=False)
        m.setattr(fleet.signal, "SIGKILL", 9, raising=False)
        m.setattr(fleet.signal, "SIGTERM", 15)
        code, reason = fleet.run_steps(steps or [SLEEPER], tmp_path, log, timeout_s, **kw)
    return code, reason, seen, log.read_text(encoding="utf-8", errors="replace")


# regression-guard
def test_ac1026_12_posix_each_step_starts_its_own_session(tmp_path, monkeypatch):
    # regression-guard: run_steps at FWB already starts a new session on POSIX.
    group = FakeGroup(obeys_term=True)
    _, reason, seen, _ = run_as_posix(monkeypatch, tmp_path, group, grace=5)
    assert reason == "timeout"
    assert seen.get("start_new_session") is True


# regression-guard
def test_ac1026_12_posix_a_timeout_stops_the_process_group(tmp_path, monkeypatch):
    # regression-guard: run_steps at FWB already sends SIGTERM, then SIGKILL, to the step's group.
    group = FakeGroup(obeys_term=False)
    code, reason, _, text = run_as_posix(monkeypatch, tmp_path, group, grace=1)
    assert (reason, code != 0) == ("timeout", True)
    assert group.signals() == [15, 9]
    assert {pgid for pgid, _ in group.calls} == {group.pid}
    assert "may survive" not in text and "taskkill" not in text


def test_ac1026_12_posix_run_steps_passes_the_step_env(tmp_path, monkeypatch):
    env = {**fleet.step_env(None), **SHARD_ENV}
    group = FakeGroup(obeys_term=True)
    code, reason, seen, text = run_as_posix(monkeypatch, tmp_path, group, grace=5, steps=[PRINT_SHARD], env=env)
    assert (code, reason) == (0, None), text
    assert seen.get("env") == env, "run_steps passes its env to each step"
    assert seen.get("start_new_session") is True
    assert "S=1|2|1/2" in text


GRANDCHILD = (
    "import os, signal, subprocess, sys, time\n"
    "code = ('import signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(8); '\n"
    "        'open(sys.argv[1], \"w\").close()')\n"
    "subprocess.Popen([sys.executable, '-c', code, sys.argv[1]])\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "print('S=' + os.environ.get('FLEET_SHARD', '-'), flush=True)\n"
    "time.sleep(60)\n"
)


@pytest.mark.skipif(os.name == "nt", reason="a real process group needs a POSIX host")
def test_ac1026_12_posix_a_real_group_gets_the_shard_env_and_is_killed(tmp_path, monkeypatch):
    monkeypatch.setattr(fleet, "KILL_GRACE_S", 1)
    sentinel = tmp_path / "s"
    (tmp_path / "spawner.py").write_text(GRANDCHILD, encoding="utf-8")
    log = tmp_path / "run.log"
    env = {**fleet.step_env(None), **SHARD_ENV}
    started = time.monotonic()
    code, reason = fleet.run_steps([[sys.executable, "spawner.py", str(sentinel)]], tmp_path, log, 2, env=env)
    assert (reason, code != 0) == ("timeout", True)
    text = log.read_text(encoding="utf-8")
    assert "S=1/2" in text and "may survive" not in text
    time.sleep(max(0, started + 10 - time.monotonic()))
    assert not sentinel.exists()


# The Linux and macOS bootstrap steps


def bootstrap_text() -> str:
    return fleet.bootstrap_files()["bootstrap.md"].decode("utf-8")


def section(name: str) -> str:
    match = re.search(rf"^## {re.escape(name)}\s*$(.*?)(?=^## |\Z)", bootstrap_text(), re.M | re.S)
    assert match, f"bootstrap.md has no ## {name} section"
    return match.group(1)


LINUX_NEEDS = (
    "[Service]", "User=<login>", "Environment=FLEET_HOME=<home>", "ExecStart=<python> <home>/fleet.py member",
    "Restart=on-failure", "[Install]", "systemctl daemon-reload", "systemctl enable --now fleet-member",
    "systemctl stop fleet-member", "systemctl start fleet-member", "steps 2, 4 and 5",
)
MACOS_NEEDS = (
    "<key>Label</key>", "<key>UserName</key>", "<string><login></string>", "<key>ProgramArguments</key>",
    "<string><python></string>", "<string><home>/fleet.py</string>", "<key>EnvironmentVariables</key>",
    "<key>FLEET_HOME</key>", "<string><home></string>", "<key>KeepAlive</key>", "<key>RunAtLoad</key>",
    "launchctl bootstrap system", "launchctl kickstart -k system/", "launchctl bootout system/",
    "steps 2, 4 and 5",
)


@pytest.mark.parametrize("name, needs", [("Linux", LINUX_NEEDS), ("macOS", MACOS_NEEDS)])
def test_ac1026_12_the_section_holds_the_service_form(name, needs):
    text = section(name)
    missing = [need for need in needs if need not in text]
    assert not missing, f"## {name} lacks: {missing}"


@pytest.mark.parametrize("name", ["Linux", "macOS"])
def test_ac1026_12_the_section_uses_only_the_three_placeholders(name):
    text = section(name)
    names = set(re.findall(r"<([A-Za-z_][\w-]*)>", text)) - PLIST_TAGS
    assert names == {"login", "home", "python"}, f"## {name} placeholders: {sorted(names)}"
    assert not IPV4.search(text), f"## {name} holds an address"
    assert "sudo bash" not in text


def test_ac1026_12_the_update_section_names_both_service_kinds():
    text = section("Update")
    assert "systemctl" in text, "## Update has no systemd step"
    assert "launchctl kickstart -k" in text, "## Update has no launchd step"
    assert "hash" in text
