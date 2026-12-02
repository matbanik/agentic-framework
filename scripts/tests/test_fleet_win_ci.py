"""Tests of the Windows CI fleet kit: the hub feeder, the member helper, the slot and the setup.

The feeder tests run the kit feeder under bash (the Git Bash of the git install on Windows,
never the WSL bash) with a fake ``ssh`` and a fake ``gh`` first on ``PATH``; nothing reaches
a machine or GitHub. The PowerShell tests run the member scripts in a temporary slot root
with test mutex names, a task-state file in place of the Task Scheduler and a copied
``ping.exe`` that stands in for the runner processes. Each test uses the test seams of the
kit (a short cycle, a 1 s ssh timeout, a 2 s lock wait and a fake clock).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
KIT = REPO / ".agent" / "fleet" / "win-ci"

KIT_FILES = (
    "members.example.conf",
    "setup-ci-slot.ps1",
    "win-ci-jit.ps1",
    "win-ci-lib.ps1",
    "win-ci-slot.cmd",
    "win-ci-slot.ps1",
    "win_jit_feeder.sh",
)
MEMBER_FILES = (
    "win-ci-lib.ps1",
    "win-ci-jit.ps1",
    "win-ci-slot.ps1",
    "win-ci-slot.cmd",
)


def _find_bash() -> str | None:
    """Return the bash of the git install on Windows (never the WSL bash), else ``bash``."""
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    if git is None:
        return None
    for base in Path(git).resolve().parents:
        candidate = base / "usr" / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


BASH = _find_bash()
PWSH = shutil.which("pwsh") if sys.platform == "win32" else None

NEEDS_BASH = pytest.mark.skipif(
    BASH is None, reason="needs Git Bash on Windows or bash elsewhere"
)
NEEDS_PWSH = pytest.mark.skipif(PWSH is None, reason="needs pwsh on Windows")

MARKER = "wincitestjitmarkerconfig"
NOW = "2030-01-01T00:00:00Z"
LATER = "2030-01-01T01:00:00Z"
SLOT_TASK = "\\Fleet\\WinCiSlot"
E2E_TASK = "\\Test\\E2E"
NAME_RE = re.compile(r"^ci-win-([a-z])-s1-[0-9]{14}$")


def kit(name: str) -> Path:
    """Return the path of one kit file; a missing file fails the test (the red reason)."""
    path = KIT / name
    assert path.is_file(), f"kit file missing: {name}"
    return path


def posix(path: Path) -> str:
    """Return the bash form of a path (a drive path becomes /<drive>/...)."""
    text = str(path)
    if sys.platform == "win32" and re.match(r"^[A-Za-z]:\\", text):
        return "/" + text[0].lower() + text[2:].replace("\\", "/")
    return text


def _write(path: Path, text: str, newline: str = "\n") -> None:
    with path.open("w", encoding="ascii", newline=newline) as fh:
        fh.write(text)


def _lines(*lines: str) -> str:
    return "".join(line + "\n" for line in lines)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _wait_for(check: Callable[[], bool], seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------- the hub feeder

FAKE_SSH = r"""#!/bin/bash
# Fake ssh: records argv and stdin, answers the member helper verbs from the state folder.
st=$WINCI_FAKE_STATE
printf '%s\n' "$*" >> "$st/ssh-argv.log"
while [ $# -gt 0 ]; do
    case "$1" in
        -o) shift 2 ;;
        -*) shift ;;
        *) break ;;
    esac
done
host=$1
verb=${2##*win-ci-jit.ps1 }
printf '%s %s\n' "$host" "$verb" >> "$st/ssh-calls.log"
[ -e "$st/$host.down" ] && exit 255
case "$verb" in
    status)
        printf 'need=%s\n' "$(cat "$st/$host.need" 2> /dev/null || echo need)"
        printf 'pending=%s\n' "$(cat "$st/$host.pending" 2> /dev/null || echo -)"
        printf 'current=%s\n' "$(cat "$st/$host.current" 2> /dev/null || echo -)"
        if [ -f "$st/$host.gone" ]; then sed 's/^/gone=/' "$st/$host.gone"; fi
        echo status_ok
        ;;
    put\ *)
        data=$(cat)
        printf '%s\n' "$data" >> "$st/ssh-stdin.log"
        if [ -z "$data" ]; then echo put_bad:empty; exit 2; fi
        if [ -f "$st/$host.putfail" ]; then cat "$st/$host.putfail"; exit 3; fi
        printf '%s\n' "${verb#put }" >> "$st/$host.puts"
        echo put_ok
        ;;
    gone-ack\ *)
        printf '%s\n' "${verb#gone-ack }" >> "$st/$host.acked"
        echo gone_ack_ok
        ;;
    *)
        echo fake_ssh_unknown
        exit 9
        ;;
esac
"""

FAKE_GH = r"""#!/bin/bash
# Fake gh: serves runners.tsv, answers generate-jitconfig with the marker, records deletes.
st=$WINCI_FAKE_STATE
printf '%s\n' "$*" >> "$st/gh-argv.log"
case "$*" in
    *generate-jitconfig*)
        cat > "$st/gh-input.json"
        if [ -f "$st/gh.genfail" ]; then echo "HTTP 422" >&2; exit 1; fi
        name=$(sed -n 's/.*"name": *"\([^"]*\)".*/\1/p' "$st/gh-input.json")
        id=$(cat "$st/next-id" 2> /dev/null || echo 900)
        echo $((id + 1)) > "$st/next-id"
        printf '%s\t%s\toffline\tfalse\n' "$id" "$name" >> "$st/runners.tsv"
        printf '%s\n' "$WINCI_FAKE_MARKER"
        ;;
    *"-X DELETE"*)
        id=${!#}
        id=${id##*/}
        printf '%s\n' "$id" >> "$st/deleted.log"
        awk -F'\t' -v id="$id" '$1 != id' "$st/runners.tsv" > "$st/runners.tmp"
        mv "$st/runners.tmp" "$st/runners.tsv"
        ;;
    *actions/runners*)
        cat "$st/runners.tsv" 2> /dev/null
        ;;
    *)
        echo fake_gh_unknown >&2
        exit 9
        ;;
esac
"""

HEAD = (
    "# test conf",
    "repo=owner/name",
    "pool=ci-win",
    "root=D:\\ci",
    "e2e_lock=/nonexistent/e2e.lock",
)
HEAD_NO_LOCK = ("repo=owner/name", "pool=ci-win", "root=D:\\ci")


class Hub:
    """A temporary hub folder with the kit feeder, plus a fake ssh and gh."""

    def __init__(self, tmp: Path) -> None:
        self.dir = tmp / "hub"
        self.state = tmp / "state"
        self.bin = tmp / "fakebin"
        for folder in (self.dir, self.state, self.bin):
            folder.mkdir()
        shutil.copyfile(kit("win_jit_feeder.sh"), self.dir / "win_jit_feeder.sh")
        _write(self.bin / "ssh", FAKE_SSH)
        _write(self.bin / "gh", FAKE_GH)
        for fake in ("ssh", "gh"):
            (self.bin / fake).chmod(0o755)

    def conf(self, text: str) -> None:
        _write(self.dir / "members.conf", text)

    def put_state(self, name: str, text: str) -> None:
        _write(self.state / name, text)

    def env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(
            WINCI_FAKE_STATE=posix(self.state),
            WINCI_FAKE_BIN=posix(self.bin),
            WINCI_FAKE_MARKER=MARKER,
            WINCI_SSH_TIMEOUT="1",
        )
        return env

    def argv(self, *args: str) -> list[str]:
        assert BASH is not None
        script = 'export PATH="$WINCI_FAKE_BIN:/usr/bin:$PATH"; exec bash "$0" "$@"'
        return [BASH, "-c", script, posix(self.dir / "win_jit_feeder.sh"), *args]

    def run(
        self, *args: str, timeout: float = 12.0
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.argv(*args),
            env=self.env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )

    def log(self) -> str:
        return _read(self.dir / "feeder.log")

    def read(self, name: str) -> str:
        return _read(self.state / name)


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    kit("win_jit_feeder.sh")
    return Hub(tmp_path)


def _last(proc: subprocess.CompletedProcess[str]) -> str:
    lines = proc.stdout.strip().splitlines()
    return lines[-1].strip() if lines else ""


CONF_BAD = {
    "repo_missing": (
        _lines("# t", "pool=ci-win", "root=D:\\ci", "member=a host-a"),
        "conf_bad:repo",
    ),
    "repo_form": (
        _lines("repo=not-a-repo", "pool=ci-win", "root=D:\\ci", "member=a host-a"),
        "conf_bad:repo",
    ),
    "pool": (
        _lines("repo=owner/name", "pool=Bad_Pool", "root=D:\\ci", "member=a host-a"),
        "conf_bad:pool",
    ),
    "root": (
        _lines("repo=owner/name", "pool=ci-win", "root=ci folder", "member=a host-a"),
        "conf_bad:root",
    ),
    "no_member": (_lines(*HEAD), "conf_bad:no_member"),
    "dup_role": (
        _lines(*HEAD, "member=a host-a", "member=a host-c"),
        "conf_bad:dup_role:a",
    ),
    "role": (_lines(*HEAD, "member=ab host-a"), "conf_bad:role:ab"),
    "two_e2e": (
        _lines(*HEAD, "member=a host-a e2e", "member=b host-b e2e"),
        "conf_bad:two_e2e",
    ),
    "e2e_lock_missing": (
        _lines(*HEAD_NO_LOCK, "member=b host-b e2e"),
        "conf_bad:e2e_lock_missing",
    ),
    "line_key": (_lines(*HEAD, "member=a host-a", "colour=red"), "conf_bad:line:7"),
    "line_flag": (_lines(*HEAD, "member=a host-a fast"), "conf_bad:line:6"),
    "line_no_alias": (_lines(*HEAD, "member=a"), "conf_bad:line:6"),
    "line_no_equals": (_lines(*HEAD, "member a host-a"), "conf_bad:line:6"),
}


@NEEDS_BASH
def test_conf_ok(hub: Hub) -> None:
    hub.conf(_lines(*HEAD, "member=a host-a", "member=b host-b e2e"))
    proc = hub.run("check-conf")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "conf_ok members=2"


@NEEDS_BASH
@pytest.mark.parametrize("case", sorted(CONF_BAD))
def test_conf_bad(hub: Hub, case: str) -> None:
    text, token = CONF_BAD[case]
    hub.conf(text)
    proc = hub.run("check-conf")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert _last(proc) == token


@NEEDS_BASH
def test_conf_refuses_start(hub: Hub) -> None:
    hub.conf(_lines(*HEAD))
    for args in (("once",), ("loop", "0.1")):
        proc = hub.run(*args, timeout=8.0)
        assert proc.returncode == 2, args
        assert _last(proc) == "conf_bad:no_member", args
    assert hub.read("ssh-argv.log") == ""
    assert hub.read("gh-argv.log") == ""
    bad = hub.run("bogus")
    assert bad.returncode == 2


@NEEDS_BASH
def test_feeder_feeds_need(hub: Hub) -> None:
    members = {
        "a": "need",
        "b": "busy",
        "c": "pending",
        "d": "paused",
        "f": "yield",
        "g": "slot_down",
    }
    hub.conf(_lines(*HEAD, *(f"member={r} host-{r}" for r in members)))
    for role, token in members.items():
        hub.put_state(f"host-{role}.need", token + "\n")
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "cycle members=6 fed=1"
    assert " cycle members=6 fed=1" in hub.log()
    puts = hub.read("host-a.puts").split()
    assert len(puts) == 1
    match = NAME_RE.match(puts[0])
    assert match is not None and match.group(1) == "a", puts
    for role in "bcdfg":
        assert not (hub.state / f"host-{role}.puts").exists(), role
    body = json.loads(hub.read("gh-input.json"))
    assert body["name"] == puts[0]
    assert body["labels"] == ["self-hosted", "Windows", "X64", "ci-win", "ci-win-a"]
    assert "repos/owner/name/actions/runners/generate-jitconfig" in hub.read(
        "gh-argv.log"
    )
    ssh_lines = hub.read("ssh-argv.log").splitlines()
    assert ssh_lines and all(
        line.startswith("-o BatchMode=yes -o ConnectTimeout=1 host-")
        for line in ssh_lines
    )
    assert f"D:\\ci\\bin\\win-ci-jit.ps1 put {puts[0]}" in hub.read("ssh-argv.log")


@NEEDS_BASH
def test_feeder_secret_not_logged(hub: Hub) -> None:
    hub.conf(_lines(*HEAD, "member=a host-a"))
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert MARKER in hub.read("ssh-stdin.log")
    assert MARKER not in proc.stdout + proc.stderr
    for name in ("ssh-argv.log", "ssh-calls.log", "gh-argv.log"):
        assert MARKER not in hub.read(name), name
    for path in hub.dir.iterdir():
        assert MARKER not in _read(path), path.name


@NEEDS_BASH
def test_feeder_put_sends_stdin_through_shell_input(hub: Hub) -> None:
    # The member's OpenSSH default shell (Windows PowerShell -c) also reads stdin, so a helper
    # started as a plain command can miss the end of a large configuration and hang. "put" must
    # hand the configuration on through the shell's $input pipe; the other verbs read no stdin.
    hub.conf(_lines(*HEAD, "member=a host-a"))
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "cycle members=1 fed=1"
    puts = hub.read("host-a.puts").split()
    assert len(puts) == 1
    put_lines = [
        line for line in hub.read("ssh-argv.log").splitlines() if " put " in line
    ]
    want = (
        "host-a $input | powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass"
        f" -File D:\\ci\\bin\\win-ci-jit.ps1 put {puts[0]}"
    )
    assert len(put_lines) == 1 and put_lines[0].endswith(want), put_lines
    status_lines = [
        line
        for line in hub.read("ssh-argv.log").splitlines()
        if line.endswith(" status")
    ]
    assert status_lines and all("$input" not in line for line in status_lines)


@NEEDS_BASH
def test_feeder_put_fail_deletes(hub: Hub) -> None:
    hub.conf(_lines(*HEAD, "member=a host-a"))
    hub.put_state("host-a.putfail", "busy_machine\n")
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "cycle members=1 fed=0"
    assert hub.read("deleted.log").split() == ["900"]
    assert " feed_fail a busy_machine" in hub.log()
    assert hub.read("runners.tsv") == ""


@NEEDS_BASH
def test_feeder_gen_fail_feeds_nothing(hub: Hub) -> None:
    hub.conf(_lines(*HEAD, "member=a host-a"))
    hub.put_state("gh.genfail", "1\n")
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "cycle members=1 fed=0"
    assert " feed_fail a put_bad:empty" in hub.log()
    assert hub.read("deleted.log") == ""
    assert not (hub.state / "host-a.puts").exists()


@NEEDS_BASH
def test_feeder_gone_and_stale(hub: Hub) -> None:
    hub.conf(_lines(*HEAD, "member=a host-a"))
    hub.put_state("host-a.need", "busy\n")
    hub.put_state("host-a.pending", "ci-win-a-s1-pend\n")
    hub.put_state("host-a.current", "ci-win-a-s1-cur\n")
    hub.put_state(
        "host-a.gone",
        _lines("ci-win-a-s1-old1", "ci-win-a-s1-old2", "ci-win-a-s1-vanished"),
    )
    rows = [
        ("11", "ci-win-a-s1-old1", "offline", "false"),
        ("12", "ci-win-a-s1-old2", "online", "true"),
        ("13", "ci-win-a-s1-stale", "offline", "false"),
        ("14", "ci-win-a-s1-pend", "offline", "false"),
        ("15", "ci-win-a-s1-busy", "online", "true"),
        ("16", "ci-win-a-s1-cur", "offline", "false"),
        ("17", "other-runner", "offline", "false"),
        ("18", "ci-win-b-s1-x", "offline", "false"),
        ("19", "ci-win-a-s1-idle", "online", "false"),
    ]
    hub.put_state("runners.tsv", "".join("\t".join(r) + "\n" for r in rows))
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "cycle members=1 fed=0"
    assert sorted(hub.read("deleted.log").split()) == ["11", "13"]
    assert hub.read("host-a.acked").split() == ["ci-win-a-s1-old1,ci-win-a-s1-vanished"]
    assert not (hub.state / "host-a.puts").exists()


@NEEDS_BASH
def test_feeder_skips_e2e_lock_and_unreachable(hub: Hub, tmp_path: Path) -> None:
    lock = tmp_path / "e2e.lock"
    lock.write_text("x\n", encoding="ascii")
    conf = ("repo=owner/name", "pool=ci-win", "root=D:\\ci", f"e2e_lock={posix(lock)}")
    hub.conf(_lines(*conf, "member=a host-a", "member=b host-b e2e"))
    hub.put_state("host-a.down", "1\n")
    proc = hub.run("once")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _last(proc) == "cycle members=2 fed=0"
    log = hub.log()
    assert " unreachable:a" in log
    assert re.search(r" skip_e2e_lock b$", log, re.M) is not None
    assert "host-b" not in hub.read("ssh-calls.log")
    lock.unlink()
    proc = hub.run("once")
    assert _last(proc) == "cycle members=2 fed=1"
    puts = hub.read("host-b.puts").split()
    assert len(puts) == 1 and puts[0].startswith("ci-win-b-s1-")


@NEEDS_BASH
def test_feeder_loop_stops_on_stop_file(hub: Hub) -> None:
    hub.conf(_lines(*HEAD, "member=a host-a"))
    hub.put_state("host-a.need", "busy\n")
    stop = hub.dir / "feeder.stop"
    stop.write_text("", encoding="ascii")
    proc = subprocess.Popen(
        hub.argv("loop", "0.1"),
        env=hub.env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert _wait_for(lambda: " cycle members=1 fed=0" in hub.log(), 8.0), hub.log()
        assert proc.poll() is None
        stop.write_text("", encoding="ascii")
        assert proc.wait(timeout=6.0) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    log = hub.log().splitlines()
    assert any(line.endswith(" stale_stop_removed") for line in log)
    assert any(" feeder_start" in line for line in log)
    assert log[-1].endswith(" feeder_stop")
    assert not stop.exists()


# ---------------------------------------------------------------- the member scripts

RUN_CMD = (
    "@echo off\n"
    '>"%~dp0envseen.txt" echo %ACTIONS_RUNNER_INPUT_JITCONFIG%\n'
    '"%~dp0bin\\wincitest-Listener.exe" -n 3 localhost >nul\n'
    "exit /b 0\n"
)


def _ping() -> Path:
    return (
        Path(os.environ.get("SystemRoot", os.environ.get("SYSTEMROOT", "")))
        / "System32"
        / "PING.EXE"
    )


class Slot:
    """A temporary slot root with the member scripts, a fake runner template and test names."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.root = tmp / "slotroot"
        (self.root / "bin").mkdir(parents=True)
        for name in MEMBER_FILES:
            shutil.copyfile(kit(name), self.root / "bin" / name)
        for sub in ("jit", "log"):
            (self.root / sub).mkdir()
        template = self.root / "runner" / "template"
        (template / "bin").mkdir(parents=True)
        shutil.copyfile(_ping(), template / "bin" / "wincitest-Listener.exe")
        _write(template / "run.cmd", RUN_CMD, newline="\r\n")
        self.states = tmp / "task-states.txt"
        self.set_states(f"{SLOT_TASK} Running")
        tag = uuid.uuid4().hex[:12]
        self.state_mutex = f"Global\\wincitest-state-{tag}"
        self.machine_mutex = f"Global\\wincitest-machine-{tag}"
        self.procs: list[subprocess.Popen[bytes]] = []

    def set_states(self, *lines: str) -> None:
        _write(self.states, _lines(*lines))

    def file(self, name: str) -> Path:
        return self.root / name

    def env(self, **extra: str) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("WINCI_SLOT_HOLD", None)
        env.update(
            WINCI_LOCK_SECONDS="2",
            WINCI_TASK_STATES=str(self.states),
            WINCI_NOW=NOW,
            WINCI_SLOT_POLL="0.2",
        )
        env.update(extra)
        return env

    def ps_argv(self, script: str, *args: str) -> list[str]:
        assert PWSH is not None
        return [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.root / "bin" / script),
            *args,
        ]

    def jit(
        self, *args: str, stdin: str = "", **extra: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.ps_argv("win-ci-jit.ps1", *args, "-StateMutexName", self.state_mutex),
            input=stdin,
            capture_output=True,
            text=True,
            env=self.env(**extra),
            timeout=30,
            check=False,
        )

    def slot_argv(self, *args: str) -> list[str]:
        return self.ps_argv(
            "win-ci-slot.ps1",
            *args,
            "-MutexName",
            self.machine_mutex,
            "-StateMutexName",
            self.state_mutex,
        )

    def slot_once(self, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.slot_argv("-Once"),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=self.env(**extra),
            timeout=30,
            check=False,
        )

    def start_runner(self, kind: str) -> subprocess.Popen[bytes]:
        job_bin = self.root / "runner" / "job" / "bin"
        job_bin.mkdir(parents=True, exist_ok=True)
        exe = job_bin / f"wincitest-{kind}.exe"
        if not exe.exists():
            shutil.copyfile(_ping(), exe)
        proc = subprocess.Popen(
            [str(exe), "-n", "60", "localhost"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.procs.append(proc)
        return proc

    def close(self) -> None:
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


@pytest.fixture
def slot(tmp_path: Path) -> Iterator[Slot]:
    for name in MEMBER_FILES:
        kit(name)
    member = Slot(tmp_path)
    try:
        yield member
    finally:
        member.close()


def _out(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


NEED_CASES = (
    "need",
    "slot_absent",
    "slot_disabled",
    "busy_listener",
    "busy_starting",
    "pending",
    "paused",
    "pause_expired",
    "yield",
    "yield_idle",
)


@NEEDS_PWSH
@pytest.mark.parametrize("case", NEED_CASES)
def test_jit_need_states(slot: Slot, case: str) -> None:
    expected = {
        "need": "need",
        "slot_absent": "slot_down",
        "slot_disabled": "slot_down",
        "busy_listener": "busy",
        "busy_starting": "busy",
        "pending": "pending",
        "paused": "paused",
        "pause_expired": "need",
        "yield": "yield",
        "yield_idle": "need",
    }[case]
    if case == "slot_absent":
        slot.set_states(f"{E2E_TASK} Ready")
    elif case == "slot_disabled":
        slot.set_states(f"{SLOT_TASK} Disabled")
    elif case == "busy_listener":
        slot.start_runner("Listener")
    elif case == "busy_starting":
        _write(slot.file("starting.txt"), "ci-win-a-s1-x\n")
    elif case == "pending":
        _write(slot.file("jit") / "ci-win-a-s1-x.jit", "abc=")
    elif case == "paused":
        _write(slot.file("pause.txt"), "e2e 2030-01-01T04:00:00Z\n")
    elif case == "pause_expired":
        _write(slot.file("pause.txt"), "e2e 2029-12-31T23:00:00Z\n")
    elif case in ("yield", "yield_idle"):
        _write(slot.file("yield-tasks.txt"), E2E_TASK + "\n")
        slot.set_states(
            f"{SLOT_TASK} Running",
            f"{E2E_TASK} {'Running' if case == 'yield' else 'Ready'}",
        )
    proc = slot.jit("need")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _out(proc) == [expected]


def _pause_lines(slot: Slot) -> list[str]:
    return (
        sorted(_read(slot.file("pause.txt")).split("\n")[:-1])
        if slot.file("pause.txt").exists()
        else []
    )


@NEEDS_PWSH
def test_jit_put_drain_resume(slot: Slot) -> None:
    jit_dir = slot.file("jit")
    empty = slot.jit("put", "ci-win-a-s1-1", stdin="")
    assert (empty.returncode, _out(empty)) == (2, ["put_bad:empty"])
    bad = slot.jit("put", "Bad_Name", stdin="abc=")
    assert (bad.returncode, _out(bad)) == (2, ["put_bad:name"])
    ok = slot.jit("put", "ci-win-a-s1-1", stdin="abc=\n")
    assert (ok.returncode, _out(ok)) == (0, ["put_ok"])
    assert (jit_dir / "ci-win-a-s1-1.jit").read_text(encoding="ascii") == "abc="
    second = slot.jit("put", "ci-win-a-s1-2", stdin="def=")
    assert (second.returncode, _out(second)) == (3, ["busy_machine"])
    drained = slot.jit("drain", "mr", "-Hours", "12")
    assert (drained.returncode, _out(drained)) == (0, ["drained"])
    assert _pause_lines(slot) == ["mr 2030-01-01T12:00:00Z"]
    assert list(jit_dir.iterdir()) == []
    assert _read(slot.file("gone.txt")).split() == ["ci-win-a-s1-1"]
    paused = slot.jit("put", "ci-win-a-s1-3", stdin="ghi=")
    assert (paused.returncode, _out(paused)) == (3, ["paused"])
    assert list(jit_dir.iterdir()) == []
    assert _out(slot.jit("drain", "e2e")) == ["drained"]
    assert _pause_lines(slot) == ["e2e 2030-01-01T04:00:00Z", "mr 2030-01-01T12:00:00Z"]
    again = slot.jit("drain", "e2e", WINCI_NOW=LATER)
    assert _out(again) == ["drained"]
    assert _pause_lines(slot) == ["e2e 2030-01-01T05:00:00Z", "mr 2030-01-01T12:00:00Z"]
    resumed = slot.jit("resume", "e2e")
    assert (resumed.returncode, _out(resumed)) == (0, ["resumed"])
    assert _pause_lines(slot) == ["mr 2030-01-01T12:00:00Z"]
    assert _out(slot.jit("resume", "mr")) == ["resumed"]
    assert _pause_lines(slot) == []


@NEEDS_PWSH
def test_jit_status_and_gone_ack(slot: Slot) -> None:
    assert _out(slot.jit("put", "ci-win-a-s1-1", stdin="abc=")) == ["put_ok"]
    assert _out(slot.jit("status")) == [
        "need=pending",
        "pending=ci-win-a-s1-1",
        "current=-",
        "status_ok",
    ]
    assert _out(slot.jit("drain", "e2e")) == ["drained"]
    assert _out(slot.jit("status")) == [
        "need=paused",
        "pending=-",
        "current=-",
        "gone=ci-win-a-s1-1",
        "status_ok",
    ]
    bad = slot.jit("gone-ack", "Bad!")
    assert bad.returncode == 2
    acked = slot.jit("gone-ack", "ci-win-a-s1-1,ci-win-a-s1-9")
    assert (acked.returncode, _out(acked)) == (0, ["gone_ack_ok"])
    assert _out(slot.jit("status")) == [
        "need=paused",
        "pending=-",
        "current=-",
        "status_ok",
    ]
    usage = slot.jit("bogus")
    assert usage.returncode == 2


@NEEDS_PWSH
def test_jit_drain_busy_and_idle(slot: Slot) -> None:
    _write(slot.file("starting.txt"), "ci-win-a-s1-x\n")
    starting = slot.jit("drain", "e2e")
    assert (starting.returncode, _out(starting)) == (3, ["busy_job"])
    assert _pause_lines(slot) == []
    slot.file("starting.txt").unlink()
    listener = slot.start_runner("Listener")
    worker = slot.start_runner("Worker")
    during_job = slot.jit("drain", "e2e")
    assert (during_job.returncode, _out(during_job)) == (3, ["busy_job"])
    assert _pause_lines(slot) == []
    assert listener.poll() is None
    worker.kill()
    worker.wait()
    _write(slot.file("running.txt"), "ci-win-a-s1-run\n")
    idle = slot.jit("drain", "e2e")
    assert (idle.returncode, _out(idle)) == (0, ["stopped_idle", "drained"])
    assert listener.wait(timeout=5) is not None
    assert _read(slot.file("gone.txt")).split() == ["ci-win-a-s1-run"]
    assert _pause_lines(slot) == ["e2e 2030-01-01T04:00:00Z"]


@NEEDS_PWSH
def test_drain_listener_accepts_job_before_stop(slot: Slot) -> None:
    """R1-F1: a job that the listener accepts after the first check keeps the drain busy."""
    _write(slot.file("pause.txt"), "other 2030-01-01T02:00:00Z\n")
    _write(slot.file("running.txt"), "ci-win-e-s1-run\n")
    listener = slot.start_runner("Listener")
    gate = slot.tmp / "drain-gate"
    _write(gate, "hold\n")
    drainer = subprocess.Popen(
        slot.ps_argv(
            "win-ci-jit.ps1", "drain", "e2e", "-StateMutexName", slot.state_mutex
        ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=slot.env(WINCI_DRAIN_GATE=str(gate), WINCI_LOCK_SECONDS="10"),
    )
    try:
        # The drain passed its first check and wrote its pause line; it waits at the gate.
        assert _wait_for(
            lambda: "e2e 2030-01-01T04:00:00Z" in _pause_lines(slot), 15.0
        ), _pause_lines(slot)
        worker = slot.start_runner("Worker")
        gate.unlink()
        out, err = drainer.communicate(timeout=30)
    finally:
        if drainer.poll() is None:
            drainer.kill()
            drainer.wait()
    assert (drainer.returncode, out.split()) == (3, ["busy_job"]), out + err
    assert _pause_lines(slot) == ["other 2030-01-01T02:00:00Z"]
    assert listener.wait(timeout=5) is not None
    assert worker.poll() is None
    # The control: the same gated drain with no job reports drained.
    worker.kill()
    worker.wait()
    _write(gate, "hold\n")
    control = subprocess.Popen(
        slot.ps_argv(
            "win-ci-jit.ps1", "drain", "e2e", "-StateMutexName", slot.state_mutex
        ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=slot.env(WINCI_DRAIN_GATE=str(gate), WINCI_LOCK_SECONDS="10"),
    )
    try:
        assert _wait_for(lambda: "e2e 2030-01-01T04:00:00Z" in _pause_lines(slot), 15.0)
        gate.unlink()
        out, err = control.communicate(timeout=30)
    finally:
        if control.poll() is None:
            control.kill()
            control.wait()
    assert (control.returncode, out.split()) == (0, ["drained"]), out + err
    assert _pause_lines(slot) == [
        "e2e 2030-01-01T04:00:00Z",
        "other 2030-01-01T02:00:00Z",
    ]


@NEEDS_PWSH
def test_drain_start_interleave(slot: Slot) -> None:
    _write(slot.file("jit") / "ci-win-a-s1-7.jit", "abc=")
    starter = subprocess.Popen(
        slot.slot_argv("-Once"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=slot.env(WINCI_SLOT_HOLD="5", WINCI_LOCK_SECONDS="10"),
    )
    drainer: subprocess.Popen[str] | None = None
    try:
        assert _wait_for(lambda: slot.file("starting.txt").exists(), 8.0)
        # The drain starts while the slot holds STATE_LOCK at the hold hook; it waits for the lock.
        drainer = subprocess.Popen(
            slot.ps_argv(
                "win-ci-jit.ps1", "drain", "e2e", "-StateMutexName", slot.state_mutex
            ),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=slot.env(WINCI_LOCK_SECONDS="10"),
        )
        timed_out = slot.jit("resume", "nobody", WINCI_LOCK_SECONDS="1")
        assert (timed_out.returncode, _out(timed_out)) == (5, ["state_lock_timeout"])
        raced_out, raced_err = drainer.communicate(timeout=20)
        assert (drainer.returncode, raced_out.split()) == (3, ["busy_job"]), (
            raced_out + raced_err
        )
        assert _pause_lines(slot) == []
        stdout, stderr = starter.communicate(timeout=20)
    finally:
        for proc in (starter, drainer):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait()
    assert starter.returncode == 0, stdout + stderr
    assert stdout.strip().splitlines()[-1] == "slot_job_exit 0"
    assert _read(slot.root / "runner" / "job" / "envseen.txt").strip() == "abc="
    # The other order: the drain comes first, so the slot sees the pause and starts nothing.
    assert _out(slot.jit("drain", "e2e")) == ["drained"]
    _write(slot.file("jit") / "ci-win-a-s1-8.jit", "def=")
    idle = slot.slot_once()
    assert _out(idle) == ["slot_idle:paused"]
    assert (slot.file("jit") / "ci-win-a-s1-8.jit").exists()
    assert _read(slot.root / "runner" / "job" / "envseen.txt").strip() == "abc="


@NEEDS_PWSH
def test_slot_mutex(slot: Slot) -> None:
    first = subprocess.Popen(
        slot.slot_argv(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=slot.env(),
    )
    slot.procs.append(first)
    log = slot.file("log") / "slot.log"
    assert _wait_for(lambda: " slot_start" in _read(log), 10.0), _read(log)
    second = subprocess.run(
        slot.slot_argv(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=slot.env(),
        timeout=30,
        check=False,
    )
    assert (second.returncode, _out(second)) == (4, ["machine_slot_running"])
    assert " machine_slot_running" in _read(log)
    assert first.poll() is None
    check = subprocess.run(
        slot.slot_argv("-CheckOnly"),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=slot.env(),
        timeout=30,
        check=False,
    )
    assert (check.returncode, _out(check)) == (0, ["slot_check_ok"])


@NEEDS_PWSH
def test_slot_honours_pause_and_yield(slot: Slot) -> None:
    pending = slot.file("jit") / "ci-win-a-s1-5.jit"
    _write(pending, "abc=")
    _write(slot.file("pause.txt"), "e2e 2030-01-01T04:00:00Z\n")
    assert _out(slot.slot_once()) == ["slot_idle:paused"]
    _write(slot.file("pause.txt"), "e2e 2029-12-31T23:00:00Z\n")
    _write(slot.file("yield-tasks.txt"), E2E_TASK + "\n")
    slot.set_states(f"{SLOT_TASK} Running", f"{E2E_TASK} Running")
    assert _out(slot.slot_once()) == ["slot_idle:yield"]
    assert pending.exists()
    assert not (slot.root / "runner" / "job" / "envseen.txt").exists()
    slot.set_states(f"{SLOT_TASK} Running", f"{E2E_TASK} Ready")
    ran = slot.slot_once()
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert _out(ran)[-1] == "slot_job_exit 0"
    assert not pending.exists()
    assert _read(slot.root / "runner" / "job" / "envseen.txt").strip() == "abc="
    assert not slot.file("starting.txt").exists()
    assert not slot.file("running.txt").exists()
    log = _read(slot.file("log") / "slot.log")
    assert " job_start ci-win-a-s1-5" in log
    assert " job_exit 0 ci-win-a-s1-5" in log
    assert "abc=" not in log
    assert _out(slot.slot_once()) == ["slot_idle:no_jit"]


LEAK_MARKER = "WinCiLeakOracle7f3a9c2e5b1d+/="
LEAKY_RUN_CMD = (
    "@echo off\n"
    '>"%~dp0envseen.txt" echo %ACTIONS_RUNNER_INPUT_JITCONFIG%\n'
    "echo %ACTIONS_RUNNER_INPUT_JITCONFIG%\n"
    "exit /b 0\n"
)


def _leaks(slot: Slot, ran: subprocess.CompletedProcess[str], marker: str) -> list[str]:
    """Return each place under log/ or in the slot's output that holds ``marker``."""
    found = [
        str(path.relative_to(slot.root))
        for path in sorted((slot.root / "log").rglob("*"))
        if path.is_file() and marker in _read(path)
    ]
    if marker in ran.stdout:
        found.append("stdout")
    if marker in ran.stderr:
        found.append("stderr")
    return found


@NEEDS_PWSH
def test_slot_jit_config_reaches_no_log(slot: Slot) -> None:
    """R1-F3: the configuration reaches the runner, never log/ (slot.log, runner.out,
    runner.err) or the slot's stdout and stderr."""
    assert re.fullmatch(r"[A-Za-z0-9+/=]+", LEAK_MARKER)
    _write(slot.file("jit") / "ci-win-a-s1-9.jit", LEAK_MARKER)
    ran = slot.slot_once()
    assert _out(ran)[-1] == "slot_job_exit 0", ran.stdout + ran.stderr
    assert _read(slot.root / "runner" / "job" / "envseen.txt").strip() == LEAK_MARKER
    assert (slot.file("log") / "runner.out").exists()
    assert _leaks(slot, ran, LEAK_MARKER) == []
    # The negative control: a runner that echoes the configuration to stdout is flagged.
    _write(slot.root / "runner" / "template" / "run.cmd", LEAKY_RUN_CMD, newline="\r\n")
    _write(slot.file("jit") / "ci-win-a-s1-10.jit", LEAK_MARKER)
    leaky = slot.slot_once()
    assert _out(leaky)[-1] == "slot_job_exit 0", leaky.stdout + leaky.stderr
    assert _leaks(slot, leaky, LEAK_MARKER) == ["log\\runner.out"]


# ---------------------------------------------------------------- the setup

REFUSALS = {
    "not_admin": "$s.IsAdmin = $false",
    "no_console_user": "$s.ConsoleUser = ''",
    "console_not_admin": "$s.ConsoleIsAdmin = $false",
    "slot_exists": "$s.SlotExists = $true",
    "runner_sha_bad": "$s.RunnerShaOk = $false",
    "pwsh_missing": "$s.PwshPath = ''",
    "git_missing": "$s.GitPath = ''",
    "longpaths_off": "$s.LongPaths = 0",
    "sac_on": "$s.SacState = 1",
}
GOOD_STATE = (
    "$s = @{ IsAdmin = $true; ConsoleUser = 'u1'; ConsoleIsAdmin = $true; SlotExists = $false; "
    "RunnerShaOk = $true; PwshPath = 'p'; GitPath = 'g'; LongPaths = 1; SacState = 0 }"
)


def _ps_command(
    command: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    assert PWSH is not None
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-Command", command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )


@NEEDS_PWSH
@pytest.mark.parametrize("token", list(REFUSALS))
def test_setup_refusals(token: str) -> None:
    lib = kit("win-ci-lib.ps1")
    order = list(REFUSALS)
    faults = "; ".join(REFUSALS[t] for t in order[order.index(token) :])
    command = f". '{lib}'; {GOOD_STATE}; {faults}; Get-WinCiSetupRefusal -State $s"
    proc = _ps_command(command)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _out(proc) == [token]


@NEEDS_PWSH
def test_setup_refusal_none_and_sac_evaluation() -> None:
    lib = kit("win-ci-lib.ps1")
    command = (
        f". '{lib}'; {GOOD_STATE}; $a = Get-WinCiSetupRefusal -State $s; "
        "$s.SacState = 2; $b = Get-WinCiSetupRefusal -State $s; "
        "'none=' + $a; 'eval=' + $b"
    )
    proc = _ps_command(command)
    assert _out(proc) == ["none=", "eval=sac_on"]


@NEEDS_PWSH
def test_setup_runner_zip_sha(tmp_path: Path) -> None:
    lib = kit("win-ci-lib.ps1")
    setup_text = kit("setup-ci-slot.ps1").read_text(encoding="ascii")
    pinned = re.search(r"^\$RUNNER_SHA = '([0-9a-f]{64})'", setup_text, re.M)
    assert pinned is not None
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"not a runner")
    command = (
        f". '{lib}'; $p = '{junk}'; $h = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash; "
        f"'pin=' + (Test-WinCiRunnerZip -Path $p -Sha '{pinned.group(1)}'); "
        "'own=' + (Test-WinCiRunnerZip -Path $p -Sha $h); "
        f"'gone=' + (Test-WinCiRunnerZip -Path ($p + '.x') -Sha $h)"
    )
    proc = _ps_command(command)
    assert _out(proc) == ["pin=False", "own=True", "gone=False"]


def _windows_powershell() -> str:
    """Return the Windows PowerShell 5.1 of this host: the shell that runs setup on a member."""
    shell = (
        Path(os.environ.get("SystemRoot", os.environ.get("SYSTEMROOT", "")))
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    assert shell.is_file(), f"Windows PowerShell missing: {shell}"
    return str(shell)


@NEEDS_PWSH
def test_python_version_probe_under_windows_powershell(tmp_path: Path) -> None:
    # Setup copies each Python of Program Files to the tool cache under its version. On a
    # member it runs under Windows PowerShell 5.1 with ErrorActionPreference Stop and its
    # stderr redirected: that shell strips the double quotes inside a native argument, and a
    # native stderr line then throws. NEEDS_PWSH holds this test to Windows hosts.
    lib = kit("win-ci-lib.ps1")
    noisy = tmp_path / "noisy.cmd"
    _write(noisy, "@echo off\r\necho failed 1>&2\r\nexit /b 1\r\n", newline="")
    expected = "%d.%d.%d" % sys.version_info[:3]
    command = (
        f"$ErrorActionPreference = 'Stop'; . '{lib}'; "
        f"'real=' + (Get-WinCiPythonVersion -Python '{sys.executable}'); "
        f"'noisy=' + (Get-WinCiPythonVersion -Python '{noisy}'); "
        f"'gone=' + (Get-WinCiPythonVersion -Python '{tmp_path / 'gone.exe'}'); "
        "'probe_done'"
    )
    proc = subprocess.run(
        [_windows_powershell(), "-NoProfile", "-NonInteractive", "-Command", command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _out(proc) == [f"real={expected}", "noisy=", "gone=", "probe_done"]
    setup_text = kit("setup-ci-slot.ps1").read_text(encoding="ascii")
    assert "Get-WinCiPythonVersion -Python $py" in setup_text
    assert "-c '" not in setup_text


@NEEDS_PWSH
def test_runner_env_file_has_one_line_per_variable(tmp_path: Path) -> None:
    # The runner reads its .env file as one KEY=value line per variable. In PowerShell the
    # comma binds tighter than +, so a list of 'KEY=' + (Join-Path ...) items joins them into
    # one line, and every job then fails at job start. Setup runs under Windows PowerShell 5.1
    # on a member, so the test runs the writer there.
    lib = kit("win-ci-lib.ps1")
    cache = tmp_path / "cache"
    target = tmp_path / "template" / ".env"
    target.parent.mkdir()
    command = (
        f"$ErrorActionPreference = 'Stop'; . '{lib}'; "
        f"Write-WinCiRunnerEnv -Path '{target}' -Cache '{cache}'; "
        "'env_done'"
    )
    proc = subprocess.run(
        [_windows_powershell(), "-NoProfile", "-NonInteractive", "-Command", command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _out(proc) == ["env_done"]
    expected = (
        f"RUNNER_TOOL_CACHE={cache / 'toolcache'}\r\n"
        f"DOTNET_INSTALL_DIR={cache / 'dotnet'}\r\n"
        f"PLAYWRIGHT_BROWSERS_PATH={cache / 'ms-playwright'}\r\n"
    )
    assert target.read_bytes() == expected.encode("ascii")
    setup_text = kit("setup-ci-slot.ps1").read_text(encoding="ascii")
    assert (
        "Write-WinCiRunnerEnv -Path (Join-Path $template '.env') -Cache $cache"
        in setup_text
    )
    assert "'RUNNER_TOOL_CACHE=' +" not in setup_text


def _snapshot(folder: Path) -> list[tuple[str, int, int]]:
    return sorted(
        (str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns)
        for p in folder.rglob("*")
    )


@NEEDS_PWSH
def test_setup_plan_changes_nothing(tmp_path: Path) -> None:
    setup = kit("setup-ci-slot.ps1")
    stage = tmp_path / "stage"
    stage.mkdir()
    for name in KIT_FILES:
        if name.endswith((".ps1", ".cmd")):
            shutil.copyfile(kit(name), stage / name)
    (stage / "actions-runner-win-x64-2.338.2.zip").write_bytes(b"not a runner")
    states = tmp_path / "task-states.txt"
    _write(states, "")
    root = tmp_path / "slotroot"
    env = dict(os.environ)
    env["WINCI_TASK_STATES"] = str(states)
    before = _snapshot(tmp_path)
    argv = [
        str(PWSH),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
    ]
    proc = subprocess.run(
        [*argv, str(stage / setup.name), "-Role", "b", "-Root", str(root), "-Plan"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = _out(proc)
    assert lines[-1] == "setup_plan_ok"
    refusal = [line for line in lines if line.startswith("plan_refusal=")]
    assert len(refusal) == 1
    assert refusal[0].split("=", 1)[1] in [*REFUSALS, "none"]
    assert len([line for line in lines if line.startswith("plan_step ")]) >= 6
    assert not root.exists()
    assert _snapshot(tmp_path) == before
    for args, token in (
        (("-Role", "ab"), "setup_bad:role"),
        (("-Role", "b", "-Root", "slotroot"), "setup_bad:root"),
    ):
        bad = subprocess.run(
            [*argv, str(stage / setup.name), *args, "-Plan"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
            check=False,
        )
        assert (bad.returncode, _out(bad)[-1:]) == (1, [token])
    assert _snapshot(tmp_path) == before


# ---------------------------------------------------------------- hygiene

HYGIENE_RULES = (
    ("ipv4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    (
        "email",
        re.compile(r"[A-Za-z0-9._%+-]+" + "@" + r"[A-Za-z0-9-]+\.[A-Za-z0-9.-]+"),
    ),
    ("user_path", re.compile(r"[A-Za-z]:\\Users\\", re.I)),
    ("host_drive", re.compile(r"\b[CPcp]:[/\\]")),
    ("project", re.compile("zori" + "vest", re.I)),
    ("pool_prefix", re.compile("z" + "v-", re.I)),
)


def hygiene_findings(path: Path) -> list[str]:
    """Return the hygiene faults of one kit file (empty when it is clean)."""
    data = path.read_bytes()
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return ["non_ascii"]
    findings: list[str] = []
    if path.suffix == ".cmd":
        if re.search(rb"(?<!\r)\n", data) or not data.endswith(b"\r\n"):
            findings.append("line_ends")
    elif b"\r" in data or not data.endswith(b"\n"):
        findings.append("line_ends")
    findings.extend(label for label, rule in HYGIENE_RULES if rule.search(text))
    return findings


def test_kit_hygiene(tmp_path: Path) -> None:
    for name in KIT_FILES:
        kit(name)
    assert sorted(p.name for p in KIT.iterdir()) == sorted(KIT_FILES)
    for name in KIT_FILES:
        assert hygiene_findings(KIT / name) == [], name
    planted = tmp_path / "win-ci-jit.ps1"
    planted.write_bytes(
        (KIT / "win-ci-jit.ps1").read_bytes()
        + ("# pool " + "z" + "v-" + "win\n").encode("ascii")
    )
    assert hygiene_findings(planted) == ["pool_prefix"]
    crlf = tmp_path / "win-ci-lib.ps1"
    crlf.write_bytes((KIT / "win-ci-lib.ps1").read_bytes().replace(b"\n", b"\r\n"))
    assert hygiene_findings(crlf) == ["line_ends"]
    wide = tmp_path / "members.example.conf"
    wide.write_bytes(
        (KIT / "members.example.conf").read_bytes() + "# caf\u00e9\n".encode()
    )
    assert hygiene_findings(wide) == ["non_ascii"]
    lf_cmd = tmp_path / "win-ci-slot.cmd"
    lf_cmd.write_bytes((KIT / "win-ci-slot.cmd").read_bytes().replace(b"\r\n", b"\n"))
    assert hygiene_findings(lf_cmd) == ["line_ends"]
    address = tmp_path / "win_jit_feeder.sh"
    # The address is built here, so this file holds no address text.
    planted = ".".join(("10", "1", "2", "3"))
    address.write_bytes(
        (KIT / "win_jit_feeder.sh").read_bytes() + f"# {planted}\n".encode()
    )
    assert hygiene_findings(address) == ["ipv4"]
