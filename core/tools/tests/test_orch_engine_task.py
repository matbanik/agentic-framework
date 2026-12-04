"""MEU-931 the engine task, the engine lease and the ask hook (plan 2026-11-05-ao4-engine-tick-workflow).

AC-931.11: ``ENGINE_TASK`` and ``LEASE``; AC-931.6 ``ASK_DENY`` (the hook and its settings
template). Row 931-R writes these tests before the engine files exist, so they fail first
(RED); each test reaches the new files inside its body (G19, G36).

No test registers a real scheduled task: ``register_engine_task.py`` runs only with
``--dry-run``. The engine lease and the store are in ``tmp_path``.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import psutil
import pytest

from test_orch_store import _main, _new_db, _one, _refused, _store
from test_credits_state import ROOT
from tools import credits_state as cs
from tools import os_lease

pytestmark = [pytest.mark.integration, pytest.mark.timeout(300)]

HOOK = ROOT / ".agent" / "orchestration" / "ask_deny_hook.py"
TEMPLATE = ROOT / ".agent" / "orchestration" / "worker-settings.local.json"
REGISTER = ROOT / ".agent" / "orchestration" / "register_engine_task.py"
TASK_NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
PLAN = "docs/execution/plans/2026-12-01-fx-work"
SESSION_NAMES = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
HOLD = (
    "import sys, time\n"
    "from pathlib import Path\n"
    "from tools import os_lease\n"
    "os_lease.acquire(Path(sys.argv[1]), wait_s=0, body=b'{}', record=False)\n"
    "print('held', flush=True)\n"
    "time.sleep(300)\n"
)


def _ready13() -> None:
    assert 13 in cs.SCHEMA_STEPS, "credits_state.py has no schema step 13"


def _env(**extra: str) -> dict[str, str]:
    """A copy of this process environment without the session names."""
    env = {key: value for key, value in os.environ.items() if key not in SESSION_NAMES}
    env.update({"PYTHONIOENCODING": "utf-8", **extra})
    return env


def _run(argv: list[str], *, cwd: Path, stdin: str = "", **extra: str) -> Any:
    return subprocess.run(
        argv,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(cwd),
        env=_env(**extra),
        check=False,
        timeout=120,
    )


def _identity(pid: int) -> tuple[str, str]:
    """The creation time and the boot id that the lease row records for ``pid``."""
    return f"{psutil.Process(pid).create_time():.3f}", f"{psutil.boot_time():.0f}"


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=60)
    return proc.pid


def _take(db: Path, holder: str, pid: int, created: str, boot: str, *, op: str) -> Any:
    args = (
        "--holder",
        holder,
        "--pid",
        str(pid),
        "--created-at",
        created,
        "--boot-id",
        boot,
    )
    return _store(db, "lease-take", *args, op=op)


def _tick_once(db: Path, repo: Path, notify: Path) -> Any:
    env = _env(AGENT_NOTIFY_HOME=str(notify))
    return _main("orch", ["tick", "--once", "--db", str(db), "--repo", str(repo)], env)


# --- ENGINE_TASK ---------------------------------------------------------------------------


def test_ac931_11_dry_run_xml_has_one_logon_trigger_every_5_minutes(
    tmp_path: Path,
) -> None:
    """``--dry-run`` prints the task XML: one logon trigger, a 5-minute repetition, the loop."""
    assert REGISTER.is_file(), "register_engine_task.py is absent"
    done = _run([sys.executable, str(REGISTER), "--dry-run"], cwd=ROOT)
    assert done.returncode == 0, done.stderr
    root = ET.fromstring(done.stdout.strip())
    triggers = root.find(f"{TASK_NS}Triggers")
    assert triggers is not None
    assert [child.tag for child in triggers] == [f"{TASK_NS}LogonTrigger"]
    interval = triggers.find(
        f"{TASK_NS}LogonTrigger/{TASK_NS}Repetition/{TASK_NS}Interval"
    )
    assert interval is not None and interval.text == "PT5M"
    execs = root.findall(f"{TASK_NS}Actions/{TASK_NS}Exec")
    assert len(execs) == 1
    line = " ".join((node.text or "") for node in execs[0])
    assert "orch.py" in line and "tick --loop" in line, line
    del tmp_path


def test_ac931_11_unregister_dry_run_prints_the_delete_command(tmp_path: Path) -> None:
    """``--unregister --dry-run`` prints the ``schtasks /Delete`` command and calls nothing."""
    assert REGISTER.is_file(), "register_engine_task.py is absent"
    done = _run([sys.executable, str(REGISTER), "--unregister", "--dry-run"], cwd=ROOT)
    assert done.returncode == 0, done.stderr
    assert "schtasks /Delete /TN {{PROJECT_NAME_TITLE}}\\OrchEngine /F" in done.stdout.splitlines()
    del tmp_path


# --- ASK_DENY ------------------------------------------------------------------------------


def test_ac931_6_worker_settings_name_the_hook_for_ask() -> None:
    """The template names ``ask_deny_hook.py`` as the PreToolUse hook of ``AskUserQuestion``."""
    assert TEMPLATE.is_file(), "worker-settings.local.json is absent"
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    entries = [
        e for e in data["hooks"]["PreToolUse"] if e.get("matcher") == "AskUserQuestion"
    ]
    assert len(entries) == 1
    commands = [hook["command"] for hook in entries[0]["hooks"]]
    assert len(commands) == 1 and "ask_deny_hook.py" in commands[0]


def _clone(tmp_path: Path, plan_text: str | None, task_text: str | None = None) -> Path:
    clone = tmp_path / "clone"
    folder = clone / PLAN
    folder.mkdir(parents=True)
    if plan_text is not None:
        (folder / "implementation-plan.md").write_text(plan_text, encoding="utf-8")
    if task_text is not None:
        (folder / "task.md").write_text(task_text, encoding="utf-8")
    return clone


def _deny(clone: Path, stdin: str) -> dict[str, Any]:
    assert HOOK.is_file(), "ask_deny_hook.py is absent"
    done = _run(
        [sys.executable, str(HOOK)], cwd=clone, stdin=stdin, **{"{{PROJECT_NAME_UPPER}}_ORCH_PLAN": PLAN}
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "deny"
    return out


def _ask(clone: Path, question: str = "Which text?") -> str:
    return json.dumps(
        {
            "cwd": str(clone),
            "hook_event_name": "PreToolUse",
            "tool_name": "AskUserQuestion",
            "tool_input": {"questions": [{"question": question}]},
        }
    )


def test_ac931_6_hook_denies_with_the_next_decision_id(tmp_path: Path) -> None:
    """The deny names the next free D-n of the plan and the question."""
    clone = _clone(tmp_path, "| D-1 | a |\n| D-3 | b |\n", "row D-5 of the task\n")
    out = _deny(clone, _ask(clone))
    reason = out["permissionDecisionReason"]
    assert reason.startswith(
        "Ask through the run gate: python tools/credits_msg.py decision D-6"
    )
    assert '"Which text?"' in reason


def test_ac931_6_hook_starts_at_d1(tmp_path: Path) -> None:
    """A plan with no decision id gives D-1."""
    clone = _clone(tmp_path, "No decisions yet.\n")
    out = _deny(clone, _ask(clone))
    assert "credits_msg.py decision D-1 " in out["permissionDecisionReason"]


def test_ac931_6_hook_denies_a_bad_input(tmp_path: Path) -> None:
    """A bad JSON input still prints a deny."""
    clone = _clone(tmp_path, "| D-2 | a |\n")
    out = _deny(clone, "{not json")
    assert "credits_msg.py decision D-" in out["permissionDecisionReason"]


# --- LEASE ---------------------------------------------------------------------------------


def test_ac931_11_second_engine_prints_lease_busy(tmp_path: Path) -> None:
    """While another handle holds ``orch-engine.lease``, a start prints ``lease_busy``, exit 0."""
    _ready13()
    db = _new_db(tmp_path)
    lease = os_lease.acquire(
        db.parent / "orch-engine.lease", wait_s=0, body=b"{}", record=False
    )
    try:
        said = _tick_once(db, tmp_path, tmp_path / "notify")
    finally:
        os_lease.release(lease)
    assert said.code == 0, said
    assert said.lines == ["lease_busy"], said
    assert _one(db, "SELECT COUNT(*) AS n FROM engine_lease")["n"] == 0


def test_ac931_11_a_dead_holder_loses_the_lease(tmp_path: Path) -> None:
    """When the holder process dies, the next start takes the lease and ticks."""
    _ready13()
    db = _new_db(tmp_path)
    path = db.parent / "orch-engine.lease"
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(path)],
        cwd=str(ROOT),
        env=_env(),
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "held"
        busy = _tick_once(db, tmp_path, tmp_path / "notify")
        assert busy.lines == ["lease_busy"], busy
    finally:
        proc.kill()
        proc.wait(timeout=60)
    said = _tick_once(db, tmp_path, tmp_path / "notify")
    assert said.code == 0, said
    assert said.lines[0].startswith("lease_ok"), said
    assert "tick_idle" in said.lines, said
    assert int(_one(db, "SELECT pid FROM engine_lease")["pid"]) == os.getpid()
    assert path.exists()


def test_ac931_11_a_stale_row_with_a_dead_pid_is_taken_over(tmp_path: Path) -> None:
    """``lease-take`` writes over a row whose pid is dead."""
    _ready13()
    db = _new_db(tmp_path)
    dead = _dead_pid()
    assert not psutil.pid_exists(dead)
    said = _take(db, "engine-old", dead, "1.000", "1", op="l-1")
    assert said.code == 0 and said.lines == ["lease_taken engine-old"], said
    created, boot = _identity(os.getpid())
    said = _take(db, "engine-new", os.getpid(), created, boot, op="l-2")
    assert said.code == 0 and said.lines == ["lease_taken engine-new"], said
    row = _one(db, "SELECT holder, pid FROM engine_lease")
    assert (row["holder"], row["pid"]) == ("engine-new", os.getpid())


def test_ac931_11_a_row_of_another_process_start_is_stale(tmp_path: Path) -> None:
    """A live pid with another creation time is a stale row, and ``lease-take`` writes over it."""
    _ready13()
    db = _new_db(tmp_path)
    _created, boot = _identity(os.getpid())
    assert _take(db, "engine-old", os.getpid(), "1.000", boot, op="l-1").code == 0
    created, boot = _identity(os.getpid())
    said = _take(db, "engine-new", os.getpid(), created, boot, op="l-2")
    assert said.lines == ["lease_taken engine-new"], said


def test_ac931_11_a_live_holder_row_is_refused(tmp_path: Path) -> None:
    """A row of a live process with the same creation time and boot id is not taken over."""
    _ready13()
    db = _new_db(tmp_path)
    created, boot = _identity(os.getpid())
    assert _take(db, "engine-a", os.getpid(), created, boot, op="l-1").code == 0
    args = ("--holder", "engine-b", "--pid", str(os.getpid()), "--created-at", created)
    _refused(
        db,
        "lease-take",
        *args,
        "--boot-id",
        boot,
        op="l-2",
        expected="lease_refused:live_holder",
    )
    assert _one(db, "SELECT holder FROM engine_lease")["holder"] == "engine-a"


def test_ac931_11_first_tick_runs_reconcile_before_a_start(tmp_path: Path) -> None:
    """After a start, a job that an earlier supervisor admitted becomes ``unknown`` first."""
    _ready13()
    from test_orch_store import FX1, _done
    from test_orch_tick import Clock, _engine, _two

    ot = importlib.import_module("tools.orch_tick")
    fx, db = _two(tmp_path)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="j-1", now=0)
    began = time.monotonic()
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(60))
    steps = engine.tick()
    assert steps[0] == "reconcile", steps
    assert fakes.runs.started == []
    assert _one(db, "SELECT state FROM jobs WHERE op = ?", "j-1")["state"] == "unknown"
    assert time.monotonic() - began < 60.0
