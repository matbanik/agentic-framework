"""AC-1197.1 to AC-1197.6 of the fleet hub supervision plan.

The hub log, the lock and the pin guard, hub-check, hub-task and the runbook section.
No test registers, starts or changes a scheduled task, sends a real notice or binds the
hub port of the host: hubs run on a free port under a scratch FLEET_HOME, and hub-check
and hub-task run in process with the _notify and _run_ps seams patched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fleet_harness import FLEET_PY, Hub, fleet, free_port, run_cli, wait_until  # noqa: E402

os.environ["FLEET_TEST_NO_SIDE_EFFECTS"] = "1"

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
START_RE = re.compile(
    r"^hub_start at=(\S+) pid=(\d+) url=(\S+) fleet_py=([0-9a-f]{64}) prev=(clean|unclean)$"
)
HUB_FILES = ("hub.json", "hub.crt", "hub.key", "pairing.txt", "orchestrator.key")
FAKE_PIN = "a" * 64
FAKE_URL = "https://hub.example:8771"

# Runs the hub in a child process with the given sys.stdout/sys.stderr, and optionally
# raises a signal in it once the hub_start line is in the log.
RUNNER = r"""
import runpy, signal, sys, threading, time
from pathlib import Path
fleet_py, port, log, sig, quiet = sys.argv[1:6]
logp = Path(log)
def fire():
    end = time.monotonic() + 30
    while time.monotonic() < end:
        if logp.exists() and "hub_start " in logp.read_text(encoding="utf-8", errors="replace"):
            break
        time.sleep(0.05)
    time.sleep(0.2)
    signal.raise_signal(getattr(signal, sig))
if sig != "none":
    threading.Thread(target=fire, daemon=True).start()
if quiet == "1":
    sys.stdout = None
    sys.stderr = None
sys.argv = [fleet_py, "hub", "--port", port, "--log", log]
runpy.run_path(fleet_py, run_name="__main__")
"""


# ── Helpers ────────────────────────────────────────────────────────────


def sha_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def start_lines(*paths: Path) -> list[re.Match]:
    found = []
    for path in paths:
        for line in read_lines(path):
            m = START_RE.match(line)
            if m:
                found.append(m)
    return found


def wait_start(proc: subprocess.Popen, log: Path, count: int = 1, timeout: float = 15) -> list[re.Match]:
    def ready():
        lines = start_lines(log.with_name(log.name + ".1"), log)
        if len(lines) >= count:
            return lines
        if proc.poll() is not None:
            raise AssertionError(f"hub exited {proc.returncode} before hub_start; log={read_lines(log)}")
        return None

    return wait_until(ready, timeout=timeout)


def snapshot(hub_dir: Path, names) -> dict:
    return {n: (hub_dir / n).read_bytes() if (hub_dir / n).exists() else None for n in names}


def kill_all(*procs) -> None:
    for p in procs:
        if p is not None and p.poll() is None:
            p.kill()
            p.wait(10)
    for p in procs:
        if p is not None:
            assert p.poll() is not None


def spawn_runner(tmp: Path, sig: str, quiet: bool) -> tuple[subprocess.Popen, Path, Path]:
    home = tmp / "home"
    home.mkdir(parents=True, exist_ok=True)
    log = home / "hub" / "hub.log"
    out = open(tmp / "runner-out.txt", "ab")
    proc = subprocess.Popen(
        [sys.executable, "-c", RUNNER, str(FLEET_PY), str(free_port()), str(log), sig, "1" if quiet else "0"],
        env={**os.environ, "FLEET_HOME": str(home)},
        stdout=out,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
    )
    out.close()
    return proc, home, log


def run_main(capsys, *args: str) -> tuple[int, str, str]:
    """fleet.main in process; an argparse exit is returned as its code."""
    try:
        code = fleet.main(list(args))
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 2
    out, err = capsys.readouterr()
    return code, out, err


def fake_hub_json(home: Path, url: str = FAKE_URL, pin: str = FAKE_PIN, **extra) -> Path:
    hub_dir = home / "hub"
    hub_dir.mkdir(parents=True, exist_ok=True)
    (hub_dir / "hub.json").write_text(json.dumps({"url": url, "pin": pin, **extra}), encoding="utf-8")
    return hub_dir


def check_env(tmp: Path, monkeypatch, probe_result=None):
    """A scratch home with a hub.json, a patched hub_probe and a recording _notify."""
    home = tmp / "check-home"
    hub_dir = fake_hub_json(home)
    monkeypatch.setenv("FLEET_HOME", str(home))
    notes: list[str] = []
    calls: list[tuple] = []
    box = {"result": probe_result}

    def probe(url, pin, timeout_s):
        calls.append((url, pin, timeout_s))
        return box["result"]

    monkeypatch.setattr(fleet, "hub_probe", probe, raising=False)
    monkeypatch.setattr(fleet, "_notify", lambda message: notes.append(message), raising=False)
    return hub_dir, notes, calls, box


def check_state(hub_dir: Path) -> dict:
    return json.loads((hub_dir / "hub-check.json").read_text(encoding="utf-8"))


def age(path: Path, seconds: float) -> None:
    t = time.time() - seconds
    os.utime(path, (t, t))


def arg_tokens(text: str) -> list[str]:
    return [a if a else b for a, b in re.findall(r'"([^"]*)"|(\S+)', text)]


def task_parts(xml_text: str) -> ET.Element:
    return ET.fromstring(xml_text)


def one(root: ET.Element, path: str) -> ET.Element:
    found = root.findall(path, NS)
    assert len(found) == 1, (path, len(found))
    return found[0]


def text_of(root: ET.Element, path: str) -> str:
    return (one(root, path).text or "").strip()


def task_env(tmp: Path, monkeypatch, pythonw: bool = True) -> tuple[Path, Path, dict]:
    home = tmp / "task-home"
    hub_dir = fake_hub_json(home)
    monkeypatch.setenv("FLEET_HOME", str(home))
    bin_dir = tmp / "py bin"
    bin_dir.mkdir()
    python = bin_dir / "python.exe"
    python.write_bytes(b"")
    if pythonw:
        (bin_dir / "pythonw.exe").write_bytes(b"")
    monkeypatch.setattr(fleet.sys, "platform", "win32")
    monkeypatch.setattr(fleet.sys, "executable", str(python))
    for name in ("LOGNAME", "USER", "LNAME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("USERNAME", "tester")
    monkeypatch.setenv("USERDOMAIN", "TESTDOM")
    scripts: list[str] = []
    monkeypatch.setattr(fleet, "_run_ps", lambda script: scripts.append(script) or (0, "", ""), raising=False)
    return hub_dir, python, {"scripts": scripts}


# ── AC-1197.1: the hub log ─────────────────────────────────────────────


def test_hub_p2p_plain_start_serves_bootstrap(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        status, body = hub.request("GET", "/bootstrap/fleet.py")
        assert status == 200
        assert body == FLEET_PY.read_bytes()
    finally:
        hub.close()


def test_f2p_1197_start_line_after_bind(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        log = hub.hub_dir / "hub.log"
        (m,) = wait_start(hub.proc, log)
        at, pid, url, fleet_sha, prev = m.groups()
        datetime.fromisoformat(at.replace("Z", "+00:00"))
        assert int(pid) > 0
        assert url == hub.url()
        assert fleet_sha == sha_file(FLEET_PY)
        assert prev == "clean"
        assert b"\r\n" not in log.read_bytes()
        assert (hub.hub_dir / "hub.running").exists()
    finally:
        hub.close()


def test_f2p_1197_prev_unclean_after_kill(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        log = hub.hub_dir / "hub.log"
        (first,) = wait_start(hub.proc, log)
        assert first.group(5) == "clean"
        hub.stop()
        hub.port = free_port()
        hub.start()
        lines = wait_start(hub.proc, log, count=2)
        assert lines[-1].group(5) == "unclean"
        assert lines[-1].group(2) != first.group(2)
    finally:
        hub.close()


def test_f2p_1197_signal_stop_logs_reason_and_exits_zero(tmp_path):
    cases = [("SIGTERM", "signal:SIGTERM"), ("SIGINT", "interrupt")]
    if sys.platform == "win32":
        cases.append(("SIGBREAK", "signal:SIGBREAK"))
    for sig, reason in cases:
        case_dir = tmp_path / sig
        case_dir.mkdir()
        proc, home, log = spawn_runner(case_dir, sig, quiet=False)
        try:
            proc.wait(45)
        finally:
            kill_all(proc)
        assert proc.returncode == 0, (sig, proc.returncode, read_lines(case_dir / "runner-out.txt"))
        lines = read_lines(log)
        assert any(START_RE.match(line) for line in lines), lines
        assert lines[-1] == f"hub_stop reason={reason}", lines
        assert not (home / "hub" / "hub.running").exists()
        # A clean stop makes the next start clean.
        hub = Hub(case_dir)
        hub.home = home
        try:
            hub.start()
            assert wait_start(hub.proc, log, count=2)[-1].group(5) == "clean"
        finally:
            hub.close()


def test_f2p_1197_none_stdout_does_not_crash(tmp_path):
    proc, home, log = spawn_runner(tmp_path, "none", quiet=True)
    try:
        wait_start(proc, log)
        wait_until(lambda: (home / "hub" / "hub.json").exists(), timeout=10)
        cfg = json.loads((home / "hub" / "hub.json").read_text(encoding="utf-8"))
        assert fleet.hub_probe(cfg["url"], cfg["pin"], 10) == FLEET_PY.read_bytes()
        assert proc.poll() is None
    finally:
        kill_all(proc)


def test_f2p_1197_log_rotates_at_start_when_full(tmp_path):
    hub = Hub(tmp_path)
    hub.hub_dir.mkdir(parents=True, exist_ok=True)
    log = hub.hub_dir / "hub.log"
    old = b"old line\n" * (fleet.HUB_LOG_MAX_BYTES // 9 + 1)
    log.write_bytes(old)
    try:
        hub.start()
        wait_start(hub.proc, log)
        assert log.with_name("hub.log.1").read_bytes() == old
        assert b"old line" not in log.read_bytes()
    finally:
        hub.close()


def test_f2p_1197_log_line_rotates_before_overflow(tmp_path, monkeypatch):
    monkeypatch.setattr(fleet, "HUB_LOG_MAX_BYTES", 100, raising=False)
    log = tmp_path / "logs" / "hub.log"
    log.parent.mkdir()
    log.with_name("hub.log.1").write_text("older\n", encoding="utf-8")
    fleet.log_line(log, "a" * 60)
    assert log.read_bytes() == b"a" * 60 + b"\n"
    fleet.log_line(log, "b" * 60)
    assert log.with_name("hub.log.1").read_bytes() == b"a" * 60 + b"\n"
    assert log.read_bytes() == b"b" * 60 + b"\n"


def test_f2p_1197_handler_traceback_goes_to_log(tmp_path, monkeypatch, capsys):
    log = tmp_path / "hub.log"
    server = fleet.HubServer.__new__(fleet.HubServer)
    server.log_path = log
    monkeypatch.setattr(sys, "stderr", None)
    try:
        raise ValueError("boom-1197")
    except ValueError:
        server.handle_error(None, ("127.0.0.1", 1))
    text = log.read_text(encoding="utf-8")
    assert "Traceback" in text
    assert "ValueError: boom-1197" in text
    assert "boom-1197" not in capsys.readouterr().out


def test_f2p_1197_log_has_no_key_body_or_token(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        log = hub.hub_dir / "hub.log"
        wait_start(hub.proc, log)
        member = hub.pair("m1197")
        client = member.client()
        tool = next(iter(fleet.CAPABILITY_TOOLS))
        status, reply = fleet.hub_request(
            client, "POST", "/v1/hello", {"capabilities": {tool: "BODY-MARKER-1197"}}
        )
        assert status == 200, reply
        secrets_seen = [
            (hub.hub_dir / "orchestrator.key").read_text(encoding="utf-8").strip(),
            member.key(),
            member.code,
            reply["session"],
            "BODY-MARKER-1197",
        ]
        text = log.read_text(encoding="utf-8")
        for value in secrets_seen:
            assert value and value not in text
    finally:
        hub.close()


# ── AC-1197.2: the lock, the pin guard and the bind failure ────────────


def test_f2p_1197_second_hub_refuses_already_running(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        log = hub.hub_dir / "hub.log"
        wait_start(hub.proc, log)
        names = HUB_FILES + ("hub.log",)
        before = snapshot(hub.hub_dir, names)
        r = run_cli(hub.home, "hub", "--port", str(free_port()), timeout=30)
        assert r.returncode == 2, r.stdout + r.stderr
        assert "hub_already_running" in r.stderr
        assert snapshot(hub.hub_dir, names) == before
        assert hub.proc.poll() is None
    finally:
        hub.close()


def test_f2p_1197_expect_pin_without_certificate_refuses(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = run_cli(home, "hub", "--port", str(free_port()), "--expect-pin", FAKE_PIN, timeout=30)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "hub_pin_mismatch" in r.stderr
    hub_dir = home / "hub"
    for name in HUB_FILES + ("hub.log", "blobs"):
        assert not (hub_dir / name).exists(), name


def test_f2p_1197_expect_pin_differs_refuses_and_keeps_files(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        wait_start(hub.proc, hub.hub_dir / "hub.log")
        hub.stop()
        pin = hub.pin()
        other = "0" * 64 if pin != "0" * 64 else "1" * 64
        before = snapshot(hub.hub_dir, HUB_FILES)
        r = run_cli(hub.home, "hub", "--port", str(free_port()), "--expect-pin", other, timeout=30)
        assert r.returncode == 2, r.stdout + r.stderr
        assert "hub_pin_mismatch" in r.stderr
        assert snapshot(hub.hub_dir, HUB_FILES) == before
    finally:
        hub.close()


def test_f2p_1197_expect_pin_match_starts(tmp_path):
    hub = Hub(tmp_path)
    proc = None
    try:
        hub.start()
        log = hub.hub_dir / "hub.log"
        wait_start(hub.proc, log)
        hub.stop()
        port = free_port()
        out = open(tmp_path / "second-out.txt", "ab")
        proc = subprocess.Popen(
            [sys.executable, str(FLEET_PY), "hub", "--port", str(port), "--expect-pin", hub.pin()],
            env={**os.environ, "FLEET_HOME": str(hub.home)},
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        out.close()
        lines = wait_start(proc, log, count=2)
        assert lines[-1].group(3).endswith(f":{port}")
    finally:
        kill_all(proc)
        hub.close()


def test_f2p_1197_port_in_use_refuses_bind_fail(tmp_path):
    holder = socket.create_server(("127.0.0.1", 0))
    try:
        port = holder.getsockname()[1]
        home = tmp_path / "home"
        home.mkdir()
        r = run_cli(home, "hub", "--port", str(port), timeout=30)
        assert r.returncode == 2, r.stdout + r.stderr
        assert "hub_bind_fail" in r.stderr
        lines = read_lines(home / "hub" / "hub.log")
        assert lines and lines[-1] == "hub_stop reason=bind_fail", lines
        assert not any(START_RE.match(line) for line in lines)
    finally:
        holder.close()


# ── AC-1197.3: hub-check ───────────────────────────────────────────────


def test_f2p_1197_check_up_against_real_hub(tmp_path, monkeypatch, capsys):
    hub = Hub(tmp_path)
    try:
        hub.start()
        monkeypatch.setenv("FLEET_HOME", str(hub.home))
        notes: list[str] = []
        monkeypatch.setattr(fleet, "_notify", lambda message: notes.append(message), raising=False)
        code, out, err = run_main(capsys, "hub-check", "--notify")
        assert code == 0, out + err
        assert out.strip().splitlines()[0].startswith("hub_up"), out
        state = check_state(hub.hub_dir)
        assert state["fails"] == 0
        assert state["alerted"] is False
        assert state["db_alerted"] is False
        assert state["served_sha256"] == sha_file(FLEET_PY)
        assert state["disk_sha256"] == sha_file(FLEET_PY)
        assert read_lines(hub.hub_dir / "hub-check.log")[-1].startswith("hub_up")
        assert notes == []
    finally:
        hub.close()


def test_f2p_1197_hub_probe_pins_certificate(tmp_path):
    hub = Hub(tmp_path)
    try:
        hub.start()
        assert fleet.hub_probe(hub.url(), hub.pin(), 10) == FLEET_PY.read_bytes()
        assert fleet.hub_probe(hub.url(), "f" * 64 if hub.pin() != "f" * 64 else "e" * 64, 10) is None
    finally:
        hub.close()


def test_f2p_1197_hub_probe_times_out_on_silent_listener():
    silent = socket.create_server(("127.0.0.1", 0))
    try:
        port = silent.getsockname()[1]
        t0 = time.monotonic()
        assert fleet.hub_probe(f"https://127.0.0.1:{port}", FAKE_PIN, 0.05) is None
        assert time.monotonic() - t0 < 5
    finally:
        silent.close()


def test_f2p_1197_check_down_alerts_once_and_recovers(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch)
    expect = [(1, False), (2, True), (3, False)]
    for fails, alert in expect:
        code, out, err = run_main(capsys, "hub-check", "--notify", "--fail-after", "2")
        assert code == 5, out + err
        assert f"hub_down fails={fails}" in out
        assert ("hub_alert" in out) is alert, out
        assert len(notes) == 1 if fails >= 2 else notes == []
        state = check_state(hub_dir)
        assert state["fails"] == fails
        assert state["alerted"] is (fails >= 2)
    assert calls[0][:2] == (FAKE_URL, FAKE_PIN)
    log = read_lines(hub_dir / "hub-check.log")
    assert any(line.startswith("hub_down fails=1") for line in log)
    box["result"] = FLEET_PY.read_bytes()
    code, out, err = run_main(capsys, "hub-check", "--notify", "--fail-after", "2")
    assert code == 0, out + err
    assert out.strip().splitlines()[0].startswith("hub_recovered"), out
    assert len(notes) == 2
    state = check_state(hub_dir)
    assert state["fails"] == 0 and state["alerted"] is False
    code, out, err = run_main(capsys, "hub-check", "--notify", "--fail-after", "2")
    assert code == 0 and out.strip().splitlines()[0].startswith("hub_up"), out
    assert len(notes) == 2
    assert read_lines(hub_dir / "hub-check.log")[-1].startswith("hub_up")


def test_f2p_1197_check_alert_without_notify_flag_sends_nothing(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch)
    for _ in range(2):
        code, out, err = run_main(capsys, "hub-check", "--fail-after", "2")
        assert code == 5, out + err
    assert "hub_alert" in out
    assert notes == []


def test_f2p_1197_check_defaults_follow_constants(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fleet, "HUB_FAIL_AFTER", 3, raising=False)
    monkeypatch.setattr(fleet, "HUB_CHECK_TIMEOUT_S", 7, raising=False)
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch)
    alerts = []
    for _ in range(3):
        code, out, err = run_main(capsys, "hub-check", "--notify")
        assert code == 5, out + err
        alerts.append("hub_alert" in out)
    assert alerts == [False, False, True]
    assert len(notes) == 1
    assert [c[2] for c in calls] == [7, 7, 7]


def test_f2p_1197_check_sha_difference_never_alerts(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch, probe_result=b"another fleet.py")
    code, out, err = run_main(capsys, "hub-check", "--notify")
    assert code == 0, out + err
    assert out.strip().splitlines()[0].startswith("hub_up")
    state = check_state(hub_dir)
    assert state["served_sha256"] == hashlib.sha256(b"another fleet.py").hexdigest()
    assert state["disk_sha256"] == sha_file(FLEET_PY)
    assert notes == []


def test_f2p_1197_check_bad_state_file_resets(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch)
    bad_states = ["not json", json.dumps([1]), json.dumps({"fails": -1, "alerted": False, "db_alerted": False}),
                  json.dumps({"fails": 1, "alerted": "yes", "db_alerted": False})]
    for bad in bad_states:
        (hub_dir / "hub-check.json").write_text(bad, encoding="utf-8")
        code, out, err = run_main(capsys, "hub-check", "--fail-after", "5")
        assert code == 5, (bad, out + err)
        assert "hub_down fails=1" in out, (bad, out)
        assert check_state(hub_dir)["fails"] == 1
        assert any(line.startswith("state_reset") for line in read_lines(hub_dir / "hub-check.log"))


def test_f2p_1197_check_bad_config_refuses(tmp_path, monkeypatch, capsys):
    home = tmp_path / "cfg-home"
    monkeypatch.setenv("FLEET_HOME", str(home))
    monkeypatch.setattr(fleet, "_notify", lambda message: None, raising=False)
    code, out, err = run_main(capsys, "hub-check")
    assert code == 2 and "no_config:hub.json" in err, (code, out, err)
    bad = [
        {"url": FAKE_URL, "pin": FAKE_PIN, "extra": 1},
        {"url": FAKE_URL},
        {"url": "http://hub.example:8771", "pin": FAKE_PIN},
        {"url": "https://hub.example:0", "pin": FAKE_PIN},
        {"url": "https://hub.example:70000", "pin": FAKE_PIN},
        {"url": "https://hub.example", "pin": FAKE_PIN},
        {"url": FAKE_URL, "pin": "z" * 64},
        {"url": FAKE_URL, "pin": "a" * 63},
    ]
    hub_dir = home / "hub"
    hub_dir.mkdir(parents=True)
    for cfg in bad:
        (hub_dir / "hub.json").write_text(json.dumps(cfg), encoding="utf-8")
        code, out, err = run_main(capsys, "hub-check")
        assert code == 2 and "no_config:hub.json" in err, (cfg, code, out, err)


def test_f2p_1197_check_argument_ranges(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch, probe_result=b"x")
    code, out, err = run_main(
        capsys, "hub-check", "--fail-after", "10", "--db-stale-after", "0", "--timeout", "60"
    )
    assert code == 0, out + err
    code, out, err = run_main(capsys, "hub-check", "--fail-after", "1", "--db-stale-after", "1440", "--timeout", "1")
    assert code in (0, 5), out + err
    for args in (
        ("--fail-after", "0"),
        ("--fail-after", "11"),
        ("--fail-after", "two"),
        ("--db-stale-after", "-1"),
        ("--db-stale-after", "1441"),
        ("--timeout", "0.5"),
        ("--timeout", "61"),
        ("--timeout", "nan"),
    ):
        code, out, err = run_main(capsys, "hub-check", *args)
        assert code == 2, (args, code, out, err)


# ── AC-1197.4: the stale db alert ──────────────────────────────────────


def test_f2p_1197_db_stale_alerts_once_per_spell(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch, probe_result=FLEET_PY.read_bytes())
    db = hub_dir / "hub.db"
    wal = hub_dir / "hub.db-wal"
    db.write_bytes(b"")
    age(db, 20 * 60)
    for _ in range(2):
        code, out, err = run_main(capsys, "hub-check", "--notify", "--db-stale-after", "15")
        assert code == 5, out + err
        m = re.search(r"hub_db_stale age=(\d+)", out)
        assert m and int(m.group(1)) >= 20 * 60 - 5, out
    assert len(notes) == 1
    assert check_state(hub_dir)["db_alerted"] is True
    wal.write_bytes(b"")
    code, out, err = run_main(capsys, "hub-check", "--notify", "--db-stale-after", "15")
    assert code == 0 and "hub_db_stale" not in out, out + err
    assert check_state(hub_dir)["db_alerted"] is False
    age(wal, 20 * 60)
    code, out, err = run_main(capsys, "hub-check", "--notify", "--db-stale-after", "15")
    assert code == 5 and "hub_db_stale" in out, out + err
    assert len(notes) == 2


def test_f2p_1197_db_stale_zero_off_and_default_constant(tmp_path, monkeypatch, capsys):
    hub_dir, notes, calls, box = check_env(tmp_path, monkeypatch, probe_result=FLEET_PY.read_bytes())
    db = hub_dir / "hub.db"
    db.write_bytes(b"")
    age(db, 20 * 60)
    code, out, err = run_main(capsys, "hub-check", "--db-stale-after", "0")
    assert code == 0 and "hub_db_stale" not in out, out + err
    monkeypatch.setattr(fleet, "HUB_DB_STALE_MIN", 30, raising=False)
    code, out, err = run_main(capsys, "hub-check")
    assert code == 0 and "hub_db_stale" not in out, out + err
    monkeypatch.setattr(fleet, "HUB_DB_STALE_MIN", 10, raising=False)
    code, out, err = run_main(capsys, "hub-check")
    assert code == 5 and "hub_db_stale" in out, out + err
    # The db check runs only while the hub is up.
    (hub_dir / "hub-check.json").unlink()
    box["result"] = None
    code, out, err = run_main(capsys, "hub-check")
    assert code == 5 and "hub_down fails=1" in out and "hub_db_stale" not in out, out + err


# ── AC-1197.5: the task definitions and hub-task ───────────────────────


def build_xml(tmp: Path) -> tuple[dict, Path, Path]:
    python = tmp / "py bin" / "python.exe"
    log = tmp / "hub dir" / "hub.log"
    xml = fleet.hub_task_xml(FAKE_URL, FAKE_PIN, python, "TESTDOM\\tester", log)
    return xml, python, log


def test_f2p_1197_task_xml_hub_definition(tmp_path):
    xml, python, log = build_xml(tmp_path)
    assert set(xml) == {"Fleet hub", "Fleet hub check"}
    assert tuple(fleet.HUB_TASKS) == ("Fleet hub", "Fleet hub check")
    root = task_parts(xml["Fleet hub"])
    assert text_of(root, "t:RegistrationInfo/t:URI") == "\\Fleet\\Fleet hub"
    assert text_of(root, "t:Principals/t:Principal/t:LogonType") == "S4U"
    assert text_of(root, "t:Principals/t:Principal/t:UserId") == "TESTDOM\\tester"
    triggers = one(root, "t:Triggers")
    assert [c.tag.split("}")[1] for c in triggers] == ["TimeTrigger"]
    assert text_of(root, "t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == f"PT{fleet.HUB_RESTART_MIN}M"
    assert root.findall("t:Triggers/t:TimeTrigger/t:Repetition/t:Duration", NS) == []
    assert root.findall(".//t:BootTrigger", NS) == []
    assert text_of(root, "t:Settings/t:MultipleInstancesPolicy") == "IgnoreNew"
    assert text_of(root, "t:Settings/t:ExecutionTimeLimit") == "PT0S"
    assert text_of(root, "t:Settings/t:StartWhenAvailable") == "true"
    assert text_of(root, "t:Settings/t:Priority") == "5"
    fleet_py = Path(fleet.__file__).resolve()
    assert text_of(root, "t:Actions/t:Exec/t:Command") == str(python)
    assert arg_tokens(text_of(root, "t:Actions/t:Exec/t:Arguments")) == [
        "-I", str(fleet_py), "hub", "--host", "hub.example", "--port", "8771",
        "--log", str(log), "--expect-pin", FAKE_PIN,
    ]
    assert text_of(root, "t:Actions/t:Exec/t:WorkingDirectory") == str(fleet_py.parents[2])


def test_f2p_1197_task_xml_check_definition(tmp_path):
    xml, python, log = build_xml(tmp_path)
    root = task_parts(xml["Fleet hub check"])
    assert text_of(root, "t:RegistrationInfo/t:URI") == "\\Fleet\\Fleet hub check"
    assert text_of(root, "t:Principals/t:Principal/t:LogonType") == "InteractiveToken"
    assert text_of(root, "t:Principals/t:Principal/t:UserId") == "TESTDOM\\tester"
    kinds = sorted(c.tag.split("}")[1] for c in one(root, "t:Triggers"))
    assert kinds == ["LogonTrigger", "TimeTrigger"]
    assert text_of(root, "t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == f"PT{fleet.HUB_CHECK_MIN}M"
    assert text_of(root, "t:Settings/t:ExecutionTimeLimit") == "PT3M"
    fleet_py = Path(fleet.__file__).resolve()
    assert text_of(root, "t:Actions/t:Exec/t:Command") == str(python.with_name("pythonw.exe"))
    assert arg_tokens(text_of(root, "t:Actions/t:Exec/t:Arguments")) == [
        "-I", str(fleet_py), "hub-check", "--fail-after", str(fleet.HUB_FAIL_AFTER), "--notify",
    ]


def test_f2p_1197_task_xml_reads_constants_at_call_time(tmp_path, monkeypatch):
    first, _, _ = build_xml(tmp_path)
    again, _, _ = build_xml(tmp_path)
    assert first == again
    monkeypatch.setattr(fleet, "HUB_RESTART_MIN", 7)
    monkeypatch.setattr(fleet, "HUB_CHECK_MIN", 11)
    monkeypatch.setattr(fleet, "HUB_FAIL_AFTER", 4)
    xml, _, _ = build_xml(tmp_path)
    hub = task_parts(xml["Fleet hub"])
    check = task_parts(xml["Fleet hub check"])
    assert text_of(hub, "t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == "PT7M"
    assert text_of(check, "t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == "PT11M"
    assert "--fail-after 4 " in text_of(check, "t:Actions/t:Exec/t:Arguments") + " "


def test_f2p_1197_hub_task_refusals(tmp_path, monkeypatch, capsys):
    hub_dir, python, seen = task_env(tmp_path, monkeypatch, pythonw=False)
    for verb in ("show", "install", "check"):
        code, out, err = run_main(capsys, "hub-task", verb)
        assert code == 2 and "pythonw_missing" in err, (verb, code, out, err)
    (hub_dir / "hub.json").unlink()
    for verb in ("show", "install", "check"):
        code, out, err = run_main(capsys, "hub-task", verb)
        assert code == 2 and "no_config:hub.json" in err, (verb, code, out, err)
    monkeypatch.setattr(fleet.sys, "platform", "linux")
    for verb in ("show", "install", "check"):
        code, out, err = run_main(capsys, "hub-task", verb)
        assert code == 2 and "windows_only" in err, (verb, code, out, err)
    code, out, err = run_main(capsys, "hub-task", "show", "extra")
    assert code == 2
    assert seen["scripts"] == []


def test_f2p_1197_hub_task_show_and_install(tmp_path, monkeypatch, capsys):
    hub_dir, python, seen = task_env(tmp_path, monkeypatch)
    want = fleet.hub_task_xml(FAKE_URL, FAKE_PIN, python, "TESTDOM\\tester", hub_dir / "hub.log")
    code, out, err = run_main(capsys, "hub-task", "show")
    assert code == 0, out + err
    for text in want.values():
        assert text in out
    assert seen["scripts"] == []
    code, out, err = run_main(capsys, "hub-task", "install")
    assert code == 0, out + err
    assert len(seen["scripts"]) == 2
    for script, name in zip(seen["scripts"], ("Fleet hub", "Fleet hub check")):
        assert "Register-ScheduledTask" in script
        assert f"-TaskName '{name}'" in script
        assert "-TaskPath '\\Fleet\\'" in script
        assert "-Force" in script
        assert "'" + want[name].replace("'", "''") + "'" in script


def test_f2p_1197_hub_task_install_failure_shows_error(tmp_path, monkeypatch, capsys):
    hub_dir, python, seen = task_env(tmp_path, monkeypatch)
    monkeypatch.setattr(fleet, "_run_ps", lambda script: (1, "", "Access is denied."))
    code, out, err = run_main(capsys, "hub-task", "install")
    assert code != 0
    assert "Access is denied." in out + err


def test_f2p_1197_hub_task_check_reports_drift(tmp_path, monkeypatch, capsys):
    hub_dir, python, seen = task_env(tmp_path, monkeypatch)
    want = fleet.hub_task_xml(FAKE_URL, FAKE_PIN, python, "TESTDOM\\tester", hub_dir / "hub.log")
    registered = dict(want)

    def export(script):
        if "Export-ScheduledTask" not in script:
            return (1, "", "unexpected")
        for name in ("Fleet hub check", "Fleet hub"):
            if f"'{name}'" in script:
                return (0, registered[name], "") if registered.get(name) else (1, "", "not found")
        return (1, "", "no task")

    monkeypatch.setattr(fleet, "_run_ps", export)
    code, out, err = run_main(capsys, "hub-task", "check")
    assert code == 0, out + err
    assert out.strip().splitlines()[-1] == "task_ok"
    registered["Fleet hub"] = want["Fleet hub"].replace(
        f"<Interval>PT{fleet.HUB_RESTART_MIN}M</Interval>", "<Interval>PT59M</Interval>"
    )
    code, out, err = run_main(capsys, "hub-task", "check")
    assert code != 0 and "task_drift:Fleet hub:Interval" in out, out + err
    registered["Fleet hub"] = want["Fleet hub"]
    registered["Fleet hub check"] = want["Fleet hub check"].replace("--notify", "")
    code, out, err = run_main(capsys, "hub-task", "check")
    assert code != 0 and "task_drift:Fleet hub check:Arguments" in out, out + err
    registered["Fleet hub check"] = None
    code, out, err = run_main(capsys, "hub-task", "check")
    assert code != 0 and "task_drift:Fleet hub check:missing" in out, out + err


def export_seam(registered: dict):
    """An Export-ScheduledTask seam that returns `registered[name]` (None: no such task)."""

    def export(script):
        if "Export-ScheduledTask" not in script:
            return (1, "", "unexpected")
        for name in ("Fleet hub check", "Fleet hub"):
            if f"'{name}'" in script:
                return (0, registered[name], "") if registered.get(name) else (1, "", "not found")
        return (1, "", "no task")

    return export


def check_with_export(tmp: Path, monkeypatch, capsys, edits: dict) -> tuple[int, str, str]:
    """hub-task check when each registered task equals its built XML with `edits` applied."""
    tmp.mkdir(parents=True, exist_ok=True)
    hub_dir, python, _seen = task_env(tmp, monkeypatch)
    want = fleet.hub_task_xml(FAKE_URL, FAKE_PIN, python, "TESTDOM\\tester", hub_dir / "hub.log")
    registered = dict(want)
    for name, (old, new) in edits.items():
        assert registered[name].count(old) == 1, (name, old)
        registered[name] = registered[name].replace(old, new)
    monkeypatch.setattr(fleet, "_run_ps", export_seam(registered))
    return run_main(capsys, "hub-task", "check")


def test_f2p_1197_hub_task_check_disabled_trigger(tmp_path, monkeypatch, capsys):
    off_time = ("      <Enabled>true</Enabled>\n    </TimeTrigger>", "      <Enabled>false</Enabled>\n    </TimeTrigger>")
    code, out, err = check_with_export(tmp_path / "hub", monkeypatch, capsys, {"Fleet hub": off_time})
    assert code != 0 and "task_drift:Fleet hub:TriggerEnabled" in out, out + err
    assert "task_ok" not in out
    off_logon = ("<LogonTrigger>\n      <Enabled>true</Enabled>", "<LogonTrigger>\n      <Enabled>false</Enabled>")
    code, out, err = check_with_export(tmp_path / "check", monkeypatch, capsys, {"Fleet hub check": off_logon})
    assert code != 0 and "task_drift:Fleet hub check:TriggerEnabled" in out, out + err
    assert "task_ok" not in out


def test_f2p_1197_hub_task_check_finite_repetition(tmp_path, monkeypatch, capsys):
    finite = (
        "<StopAtDurationEnd>false</StopAtDurationEnd>",
        "<Duration>PT1M</Duration>\n        <StopAtDurationEnd>false</StopAtDurationEnd>",
    )
    code, out, err = check_with_export(tmp_path / "hub", monkeypatch, capsys, {"Fleet hub": finite})
    assert code != 0 and "task_drift:Fleet hub:Duration" in out, out + err
    assert "task_ok" not in out


def test_f2p_1197_hub_task_check_other_principal(tmp_path, monkeypatch, capsys):
    other = ("<UserId>TESTDOM\\tester</UserId>", "<UserId>OTHERDOM\\someone</UserId>")
    code, out, err = check_with_export(tmp_path / "hub", monkeypatch, capsys, {"Fleet hub": other})
    assert code != 0 and "task_drift:Fleet hub:UserId" in out, out + err
    assert "task_ok" not in out
    other_logon = (
        "  <UserId>TESTDOM\\tester</UserId>\n    </LogonTrigger>",
        "  <UserId>OTHERDOM\\someone</UserId>\n    </LogonTrigger>",
    )
    code, out, err = check_with_export(tmp_path / "check", monkeypatch, capsys, {"Fleet hub check": other_logon})
    assert code != 0 and "task_drift:Fleet hub check:LogonUser" in out, out + err
    assert "task_ok" not in out


def test_f2p_1197_hub_task_check_trigger_end_boundary(tmp_path, monkeypatch, capsys):
    """A trigger end boundary stops the repetition for good, so it is drift."""
    start = f"<StartBoundary>{fleet.TASK_START}</StartBoundary>"
    ends = (start, start + "\n      <EndBoundary>2026-01-02T00:00:00</EndBoundary>")
    code, out, err = check_with_export(tmp_path / "hub", monkeypatch, capsys, {"Fleet hub": ends})
    assert code != 0 and "task_drift:Fleet hub:EndBoundary" in out, out + err
    assert "task_ok" not in out


def test_hub_p2p_task_check_user_case_is_not_drift(tmp_path, monkeypatch, capsys):
    """Windows account names do not depend on case: a case-only difference is no drift."""
    case = ("<UserId>TESTDOM\\tester</UserId>", "<UserId>testdom\\TESTER</UserId>")
    code, out, err = check_with_export(tmp_path / "hub", monkeypatch, capsys, {"Fleet hub": case})
    assert code == 0, out + err
    assert out.strip().splitlines()[-1] == "task_ok"


# ── AC-1197.6: the runbook ─────────────────────────────────────────────


def test_f2p_1197_runbook_hub_section_last():
    text = (FLEET_PY.parent / "bootstrap.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## (.+?)\s*$", text, re.M)
    assert headings and headings[-1] == "Hub", headings
    section = text[text.rindex("\n## Hub"):]
    for needle in (
        "hub-task show",
        "hub-task install",
        "hub.log",
        "hub-check.log",
        "Fleet hub check",
        "hub-check",
        "prev=unclean",
        "Disable-ScheduledTask",
    ):
        assert needle in section, needle
