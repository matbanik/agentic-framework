"""MEU-931 the backend interface and ``SubscriptionP`` (plan 2026-11-05-ao4-engine-tick-workflow).

AC-931.6: ``BACKEND_API``, ``WORKER_RECIPE``, ``WORKER_TOOLS``, ``ASK_DENY``, ``TIMEOUT_RULE``,
``NO_BG_END`` and ``START_HANDOFF``. Row 931-R writes these tests before
``tools/orch_backends.py`` exists, so they fail first (RED); each test reaches the new symbols
inside its body (G19, G36).

No test starts the real credits launcher or a real ``claude`` process. The launcher is a fake
CLI script in ``tmp_path``; its mode comes from ``FAKE_MODE`` in the environment that the test
gives to the adapter. The test never changes its own process environment: it gives the adapter
a copy without ``CLAUDECODE`` and ``CLAUDE_CODE_ENTRYPOINT``, or a copy with one of them.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import psutil
import pytest

from test_credits_state import ROOT
from tools import credits_state as cs

pytestmark = [pytest.mark.integration, pytest.mark.timeout(600)]

BACKENDS_TOOL = ROOT / "tools" / "orch_backends.py"
TICK_TOOL = ROOT / "tools" / "orch_tick.py"
HOOK = ROOT / ".agent" / "orchestration" / "ask_deny_hook.py"
TEMPLATE = ROOT / ".agent" / "orchestration" / "worker-settings.local.json"
WORKER_TOOLS = "Bash,Read,Edit,Write,Glob,Grep"
END_TEXT = "The outer timeout is reached. End the turn now."
PLAN = "docs/execution/plans/2026-12-01-fx-work"
SESSION_NAMES = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")

FAKE_LAUNCHER = r'''
"""A fake credits launcher: it records its command line and acts by FAKE_MODE."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


def options(argv):
    found = {}
    i = 0
    while i < len(argv):
        name = argv[i]
        if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
            found[name] = argv[i + 1]
            i += 2
        else:
            found[name] = True
            i += 1
    return found


def main():
    argv = sys.argv[1:]
    opts = options(argv)
    out = Path(os.environ["FAKE_OUT"])
    out.write_text(json.dumps({"argv": argv, "pid": os.getpid()}), encoding="utf-8")
    mode = os.environ.get("FAKE_MODE", "ok")
    stream = Path(opts["-OutputDir"]) / opts["-DispatchId"] / "stream.jsonl"
    stream.parent.mkdir(parents=True, exist_ok=True)
    if mode == "nomsg":
        time.sleep(120)
        return 0
    sys.stderr.write("claude-credits: messaging on: run %s\n" % opts["-RunId"])
    sys.stderr.flush()
    with stream.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "system", "subtype": "init"}) + "\n")
    if mode == "ignore":
        while True:
            time.sleep(0.1)
    if mode == "grow":
        time.sleep(0.5)
        with stream.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "message": {"content": []}}) + "\n")
        time.sleep(30)
        return 0
    if mode in ("bg", "bgdone"):
        use = {"type": "tool_use", "id": "toolu_bg1", "name": "Bash",
               "input": {"command": "sleep 100", "run_in_background": True}}
        with stream.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "message": {"content": [use]}}) + "\n")
            if mode == "bgdone":
                note = ("<task-notification><tool-use-id>toolu_bg1</tool-use-id>"
                        "<status>completed</status></task-notification>")
                fh.write(json.dumps({"type": "user", "message": {"content": note}}) + "\n")
        return 0
    if mode == "ask":
        clone = Path(opts["-WorkingDirectory"])
        settings = json.loads((clone / ".claude" / "settings.local.json").read_text("utf-8"))
        hooks = [h for entry in settings["hooks"]["PreToolUse"]
                 if entry.get("matcher") == "AskUserQuestion" for h in entry["hooks"]]
        command = hooks[0]["command"]
        rel = re.findall(r'"\$\{CLAUDE_PROJECT_DIR\}/([^"]+\.py)"', command)[0]
        env = dict(os.environ)
        env.update(settings.get("env", {}))
        env["CLAUDE_PROJECT_DIR"] = str(clone)
        payload = {"session_id": "fake", "cwd": str(clone), "hook_event_name": "PreToolUse",
                   "tool_name": "AskUserQuestion",
                   "tool_input": {"questions": [{"question": "Which text?"}]}}
        done = subprocess.run([sys.executable, str(clone / rel)], input=json.dumps(payload),
                              capture_output=True, text=True, env=env, cwd=str(clone),
                              check=False)
        Path(str(out) + ".hook").write_text(done.stdout, encoding="utf-8")
        Path(str(out) + ".command").write_text(command, encoding="utf-8")
    return 0


sys.exit(main())
'''


def _ob() -> ModuleType:
    """The backend module."""
    assert BACKENDS_TOOL.is_file(), "tools/orch_backends.py is absent"
    return importlib.import_module("tools.orch_backends")


def _env(mode: str, out: Path, **extra: str) -> dict[str, str]:
    """A copy of this process environment for the adapter, without the session names."""
    env = {key: value for key, value in os.environ.items() if key not in SESSION_NAMES}
    env.update({"FAKE_MODE": mode, "FAKE_OUT": str(out), **extra})
    return env


class Rig:
    """A fake launcher, a fake cloner, a fake messenger and a fake killer in ``tmp_path``."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.launcher = tmp_path / "fake_launcher.py"
        self.launcher.write_text(FAKE_LAUNCHER, encoding="utf-8", newline="\n")
        self.store = tmp_path / "credits" / "state.db"
        self.store.parent.mkdir()
        self.runs = tmp_path / "runs"
        self.out = tmp_path / "fake-out.json"
        self.clones: list[Path] = []
        self.messages: list[list[str]] = []
        self.message_code = 0
        self.kills: list[str] = []

    def cloner(self, session: str, base: str) -> Path:
        clone = self.tmp / "clones" / session
        clone.mkdir(parents=True)
        subprocess.run(
            ["git", "init", "-q", str(clone)], check=True, capture_output=True
        )
        hook = clone / ".agent" / "orchestration" / "ask_deny_hook.py"
        hook.parent.mkdir(parents=True)
        shutil.copyfile(HOOK, hook)
        plan = clone / PLAN
        plan.mkdir(parents=True)
        text = f"base {base}\n\n| D-1 | one |\n| D-3 | three |\n"
        (plan / "implementation-plan.md").write_text(text, encoding="utf-8")
        self.clones.append(clone)
        return clone

    def messenger(self, argv: Sequence[str]) -> int:
        self.messages.append(list(argv))
        return self.message_code

    def killer(self, job_name: str, ref: Any) -> int:
        self.kills.append(job_name)
        with_pid = ref.pid
        assert with_pid is not None
        try:
            proc = psutil.Process(int(with_pid))
            for child in proc.children(recursive=True):
                child.kill()
            proc.kill()
        except psutil.NoSuchProcess:
            pass
        return 0

    def backend(self, env: dict[str, str], **kw: Any) -> Any:
        args: dict[str, Any] = {
            "repo": ROOT,
            "store": self.store,
            "launcher": [sys.executable, str(self.launcher)],
            "cloner": self.cloner,
            "messenger": self.messenger,
            "killer": self.killer,
            "env": env,
            "start_grace_s": 30.0,
            "kill_grace_s": 0.5,
            "poll_s": 0.05,
            "runs_dir": self.runs,
        }
        args.update(kw)
        return _ob().SubscriptionP(**args)

    def manifest(self, run_id: str = "o-0123456789abcdef") -> dict[str, Any]:
        brief = self.tmp / f"{run_id}.brief.md"
        brief.write_text("# Brief\n", encoding="utf-8")
        return {
            "job": "job-1",
            "run_id": run_id,
            "session": "FX1",
            "base": "0" * 40,
            "plan": PLAN,
            "brief": str(brief),
        }

    def recorded(self) -> dict[str, Any]:
        return json.loads(self.out.read_text(encoding="utf-8"))


def _value(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def _wait_dead(backend: Any, ref: Any, limit: float = 30.0) -> Any:
    end = time.monotonic() + limit
    state = backend.poll(ref)
    while state.alive and time.monotonic() < end:
        time.sleep(0.05)
        state = backend.poll(ref)
    return state


def _settings_digest() -> str:
    return hashlib.sha256((ROOT / ".claude" / "settings.hooks.json").read_bytes()).hexdigest()


# --- BACKEND_API ---------------------------------------------------------------------------


def test_ac931_6_backend_interface_has_the_five_calls() -> None:
    """``Backend`` has start, poll, message, stop and collect; both adapters have them."""
    ob = _ob()
    for name in ("start", "poll", "message", "stop", "collect"):
        assert callable(getattr(ob.Backend, name, None)), name
        assert callable(getattr(ob.SubscriptionP, name, None)), name
        assert callable(getattr(ob.FakeBackend, name, None)), name
    fake = ob.FakeBackend()
    ref = fake.start({"job": "j", "run_id": "o-1"})
    assert ref.run_id == "o-1"
    assert fake.poll(ref).alive is True
    fake.finish("o-1", 0)
    assert fake.poll(ref).alive is False
    assert fake.collect(ref).exit == 0


# --- WORKER_RECIPE and WORKER_TOOLS --------------------------------------------------------


def test_ac931_6_start_runs_the_worker_recipe(tmp_path: Path) -> None:
    """The launcher gets the recipe flags; the clone gets the settings file and the exclude."""
    rig = Rig(tmp_path)
    before = _settings_digest()
    backend = rig.backend(_env("ok", rig.out))
    manifest = rig.manifest()
    ref = backend.start(manifest)
    assert ref.run_id == manifest["run_id"]
    argv = rig.recorded()["argv"]
    assert "-Subscription" in argv
    assert _value(argv, "-ModelClass") == "isolated_worker"
    assert _value(argv, "-RunId") == manifest["run_id"]
    assert _value(argv, "-StateDb") == str(rig.store)
    assert _value(argv, "-PermissionMode") == "acceptEdits"
    assert _value(argv, "-Tools") == WORKER_TOOLS
    assert "AskUserQuestion" not in _value(argv, "-Tools")
    assert _value(argv, "-WorkingDirectory") == str(rig.clones[0])
    assert _value(argv, "-PromptFile") == manifest["brief"]
    session_id = _value(argv, "-SessionId")
    assert session_id == session_id.lower() and len(session_id) == 36
    settings = rig.clones[0] / ".claude" / "settings.local.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert data["hooks"] == template["hooks"]
    exclude = subprocess.run(
        ["git", "-C", str(rig.clones[0]), "rev-parse", "--git-path", "info/exclude"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    path = Path(exclude) if Path(exclude).is_absolute() else rig.clones[0] / exclude
    assert (
        ".claude/settings.local.json" in path.read_text(encoding="utf-8").splitlines()
    )
    _wait_dead(backend, ref)
    assert _settings_digest() == before


def test_ac931_6_the_worker_ask_gets_the_deny(tmp_path: Path) -> None:
    """A fake CLI that calls ``AskUserQuestion`` gets the deny that names the run gate."""
    rig = Rig(tmp_path)
    backend = rig.backend(_env("ask", rig.out))
    ref = backend.start(rig.manifest())
    _wait_dead(backend, ref)
    hook_out = Path(str(rig.out) + ".hook")
    data = json.loads(hook_out.read_text(encoding="utf-8"))
    out = data["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "credits_msg.py decision D-4" in out["permissionDecisionReason"]


def test_ac931_6_no_messaging_line_gives_containment_off(tmp_path: Path) -> None:
    """With no ``messaging on`` line in the start grace, the run stops: ``containment_off``."""
    ob = _ob()
    rig = Rig(tmp_path)
    backend = rig.backend(_env("nomsg", rig.out), start_grace_s=1.0)
    manifest = rig.manifest()
    with pytest.raises(ob.BackendError) as caught:
        backend.start(manifest)
    assert caught.value.token == "start_fail:containment_off"
    assert rig.kills == ["Local\\{{PROJECT_NAME_UPPER}}Credits-seg-" + manifest["run_id"]]
    pid = int(rig.recorded()["pid"])
    end = time.monotonic() + 10.0
    while psutil.pid_exists(pid) and time.monotonic() < end:
        time.sleep(0.05)
    assert not psutil.pid_exists(pid)


@pytest.mark.parametrize("name", SESSION_NAMES)
def test_ac931_6_a_claude_session_name_refuses_the_start(
    tmp_path: Path, name: str
) -> None:
    """``CLAUDECODE`` or ``CLAUDE_CODE_ENTRYPOINT`` in the adapter's environment refuses."""
    ob = _ob()
    rig = Rig(tmp_path)
    backend = rig.backend(_env("ok", rig.out, **{name: "1"}))
    with pytest.raises(ob.BackendRefused) as caught:
        backend.start(rig.manifest())
    assert caught.value.token == "backend_refused:claude_session"
    assert not rig.out.exists()
    assert rig.clones == []


# --- TIMEOUT_RULE --------------------------------------------------------------------------


def test_ac931_6_stop_asks_then_kills_after_the_grace(tmp_path: Path) -> None:
    """A fake CLI that ignores the end message is killed after the kill grace."""
    rig = Rig(tmp_path)
    backend = rig.backend(_env("ignore", rig.out))
    manifest = rig.manifest()
    ref = backend.start(manifest)
    began = time.monotonic()
    backend.stop(ref)
    assert time.monotonic() - began >= 0.5
    assert backend.poll(ref).alive is False
    assert len(rig.messages) == 1
    argv = rig.messages[0]
    assert any(part.endswith("Send-CreditsRunMessage.ps1") for part in argv)
    assert _value(argv, "-StateDb") == str(rig.store)
    assert _value(argv, "-RunId") == manifest["run_id"]
    assert _value(argv, "-Kind") == "info"
    assert _value(argv, "-Body") == END_TEXT
    assert rig.kills == ["Local\\{{PROJECT_NAME_UPPER}}Credits-seg-" + manifest["run_id"]]


def test_ac931_6_a_refused_end_message_still_stops(tmp_path: Path) -> None:
    """A refused send is logged and ``stop`` goes on to the kill."""
    rig = Rig(tmp_path)
    rig.message_code = 1
    backend = rig.backend(_env("ignore", rig.out))
    ref = backend.start(rig.manifest())
    backend.stop(ref)
    assert backend.poll(ref).alive is False
    assert len(rig.kills) == 1


# --- poll, collect and NO_BG_END -----------------------------------------------------------


def test_ac931_6_poll_reports_transcript_growth(tmp_path: Path) -> None:
    """``poll`` reports ``grew`` when the transcript grew since the last poll."""
    rig = Rig(tmp_path)
    backend = rig.backend(_env("grow", rig.out))
    ref = backend.start(rig.manifest())
    seen = [backend.poll(ref).grew]
    end = time.monotonic() + 20.0
    while not any(seen[1:]) and time.monotonic() < end:
        time.sleep(0.1)
        seen.append(backend.poll(ref).grew)
    assert any(seen)
    assert backend.poll(ref).grew is False
    backend.stop(ref)


def test_ac931_6_open_background_task_is_refused(tmp_path: Path) -> None:
    """A transcript that ends with an open background task gives ``background_open``."""
    ob = _ob()
    rig = Rig(tmp_path)
    backend = rig.backend(_env("bg", rig.out))
    ref = backend.start(rig.manifest())
    assert _wait_dead(backend, ref).alive is False
    with pytest.raises(ob.BackendError) as caught:
        backend.collect(ref)
    assert caught.value.token == "collect_fail:background_open"


def test_ac931_6_a_closed_background_task_collects(tmp_path: Path) -> None:
    """A background task with its notification is closed; collect gives the exit."""
    rig = Rig(tmp_path)
    backend = rig.backend(_env("bgdone", rig.out))
    manifest = rig.manifest()
    ref = backend.start(manifest)
    assert _wait_dead(backend, ref).alive is False
    result = backend.collect(ref)
    assert (result.run_id, result.exit) == (manifest["run_id"], 0)
    assert "toolu_bg1" in result.transcript


# --- START_HANDOFF -------------------------------------------------------------------------


def test_ac931_6_the_tick_starts_what_the_decision_session_admitted(
    tmp_path: Path,
) -> None:
    """``job-start`` admits and calls no backend; the tick, with no session name, starts it."""
    assert 13 in cs.SCHEMA_STEPS, "credits_state.py has no schema step 13"
    assert TICK_TOOL.is_file(), "tools/orch_tick.py is absent"
    from test_orch_store import _one
    from test_orch_tick import Clock, _engine, _plan, _start, _two

    ot = importlib.import_module("tools.orch_tick")
    (tmp_path / "rig").mkdir()
    rig = Rig(tmp_path / "rig")
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    assert "backend" not in inspect.signature(ot.job_start).parameters
    said = _start(ot, fx, db, "FX1", op="h-1", plan=plan, base=base)
    assert said == "start_admitted h-1", said
    assert not rig.out.exists()
    assert _one(db, "SELECT state FROM jobs WHERE op = ?", "h-1")["state"] == "starting"
    backend = rig.backend(_env("ok", rig.out))
    engine, _fakes = _engine(ot, fx, db, tmp_path, clock=Clock(5), backend=backend)
    engine.tick()
    row = _one(db, "SELECT state, run_id FROM jobs WHERE op = ?", "h-1")
    assert row["run_id"] == ot.run_id_of("h-1")
    assert row["state"] in ("running", "ended")
    argv = rig.recorded()["argv"]
    assert _value(argv, "-RunId") == ot.run_id_of("h-1")
    brief = Path(_value(argv, "-PromptFile")).read_text(encoding="utf-8")
    assert "Leave your changes uncommitted. End at C3." in brief
