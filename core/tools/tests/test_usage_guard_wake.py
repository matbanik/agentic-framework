"""Tests for the wake of a quota hold (MEU-1221, AC-1221.22 and .24).

The hook is ``tools/usage_guard_hook.py``. While a pause is on, it holds each tool
call. The wake lets three more kinds of call run: the three cron tools, the one tool
search that loads them and a ``Read`` of the status receipt of the guard. With them,
a session can read the end of the hold and set one timer for it. Every other call is
held as before. The hold notice is a line of the orchestrator, not output of the hook.

No test starts the real Claude program or sends an email, and no test writes the
user settings. Each test uses a scratch home under ``tmp_path`` and a fake clock.
The one process test uses a pause end that is far away; a call that passes ends at
once, and a call that is held would wait past the limit of the test.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import smtplib
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD = REPO_ROOT / "tools" / "usage_guard.py"
HOOK = REPO_ROOT / "tools" / "usage_guard_hook.py"

T0 = 1_800_000_000.0
HOLD_S = 600.0
BASE_PY = Path(getattr(sys, "_base_executable", sys.executable)).as_posix()
OWN_PY = Path(sys.executable).as_posix()
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FAIL_OPEN_S = 5.0

RECEIPT = "usage-guard-status.txt"
API_KEYS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
)
HOOK_ENV_KEYS = (*API_KEYS, "CLAUDE_CODE_ENTRYPOINT")

Call = dict[str, object]


# -- Harness ----------------------------------------------------------------------


def _load(name: str, path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load a module of the tree under test from its path."""
    assert path.is_file(), path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _no_smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test of this file sends mail: both SMTP classes raise."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("no_smtp: a test of the wake opened a mail connection")

    monkeypatch.setattr(smtplib, "SMTP", refuse)
    monkeypatch.setattr(smtplib, "SMTP_SSL", refuse)


@pytest.fixture(name="hook")
def _hook_fixture(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The hook module, loaded from its path, with a clean hook environment."""
    for key in HOOK_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    return _load("usage_guard_hook", HOOK, monkeypatch)


@pytest.fixture(name="ug")
def _ug_fixture(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The guard module, loaded from its path."""
    return _load("usage_guard", GUARD, monkeypatch)


@pytest.fixture(name="box")
def _box_fixture(tmp_path: Path, hook: ModuleType) -> Path:
    """A scratch home that holds the hook script. The path has no space."""
    folder = tmp_path / "box"
    folder.mkdir()
    (folder / "usage_guard_hook.py").write_bytes(HOOK.read_bytes())
    return folder


def _tool(name: str, **tool_input: object) -> Call:
    return {"tool_name": name, "tool_input": tool_input}


def _stdin(call: Call) -> bytes:
    return json.dumps({"hook_event_name": "PreToolUse", **call}).encode()


GOOD_CALL = _tool("Bash", command="echo held")


def _write_pause(home: Path, end_at: float) -> None:
    doc = {
        "schema": "usage-guard-pause/1",
        "origin": "auto",
        "started_at": end_at - 100,
        "end_at": end_at,
        "windows": [],
    }
    (home / "pause.json").write_bytes(json.dumps(doc).encode())


class _Clock:
    """A fake clock. Each sleep moves it."""

    def __init__(self, start: float = T0) -> None:
        self.t = start
        self.slept = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.t += seconds
        assert self.slept < 1_000_000, "endless hold"


class _FakeStdin:
    """Stdin of a hook call."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    @property
    def buffer(self) -> io.BytesIO:
        return io.BytesIO(self.data)


def _call(
    hook: ModuleType,
    home: Path,
    call: Call,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    start: float = T0,
) -> tuple[int, str, float]:
    """Call ``main`` of the hook in this process: exit code, output, seconds held."""
    clock = _Clock(start)
    monkeypatch.setattr(sys, "stdin", _FakeStdin(_stdin(call)))
    capsys.readouterr()
    code = hook.main(
        ["-c", "--home", home.as_posix()], poll=5.0, now=clock.now, sleep=clock.sleep
    )
    captured = capsys.readouterr()
    return code, captured.out + captured.err, clock.slept


def _runs_free(
    hook: ModuleType,
    home: Path,
    call: Call,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> bool:
    """True when the call ends at once, with exit 0 and no output."""
    return _call(hook, home, call, monkeypatch, capsys) == (0, "", 0.0)


def _is_held(
    hook: ModuleType,
    home: Path,
    call: Call,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> bool:
    """True when the call waits for the whole hold, then ends with no output."""
    code, out, slept = _call(hook, home, call, monkeypatch, capsys)
    return (code, out) == (0, "") and slept == pytest.approx(HOLD_S)


def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() not in HOOK_ENV_KEYS}


def _run_process(
    args: list[str], call: Call, label: str
) -> subprocess.CompletedProcess[bytes]:
    """Run one hook process. A call that waits fails the test at the limit."""
    try:
        return subprocess.run(
            args,
            input=_stdin(call),
            capture_output=True,
            env=_clean_env(),
            timeout=FAIL_OPEN_S,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"wake_pass_held:{label}:the process still waits")


# -- The calls ----------------------------------------------------------------------

WAKE_CALLS: dict[str, Callable[[Path], Call]] = {
    "cron_create": lambda home: _tool(
        "CronCreate", cron="7 9 15 12 *", prompt="read the status", recurring=False
    ),
    "cron_delete": lambda home: _tool("CronDelete", id="job-1"),
    "cron_list": lambda home: _tool("CronList"),
    "search_create": lambda home: _tool("ToolSearch", query="select:CronCreate"),
    "search_two": lambda home: _tool("ToolSearch", query="select:CronCreate,CronList"),
    "search_three": lambda home: _tool(
        "ToolSearch", query="select:CronCreate,CronDelete,CronList"
    ),
    "search_extra_key": lambda home: _tool(
        "ToolSearch", query="select:CronCreate", max_results=1
    ),
    "read_forward": lambda home: _tool(
        "Read", file_path=f"{home.as_posix()}/{RECEIPT}"
    ),
    "read_backslash": lambda home: _tool(
        "Read", file_path=str(home).replace("/", "\\") + "\\" + RECEIPT
    ),
    "read_with_limit": lambda home: _tool(
        "Read", file_path=f"{home.as_posix()}/{RECEIPT}", limit=50
    ),
    "read_other_folder": lambda home: _tool(
        "Read", file_path=f"{home.parent.as_posix()}/other/{RECEIPT}"
    ),
    "read_bare_name": lambda home: _tool("Read", file_path=RECEIPT),
}

STILL_HELD: dict[str, Callable[[Path], Call]] = {
    "search_free_text": lambda home: _tool("ToolSearch", query="cron"),
    "search_mixed": lambda home: _tool("ToolSearch", query="select:CronCreate,Bash"),
    "search_other": lambda home: _tool("ToolSearch", query="select:Bash"),
    "search_space": lambda home: _tool(
        "ToolSearch", query="select:CronCreate, CronList"
    ),
    "search_trailing_comma": lambda home: _tool(
        "ToolSearch", query="select:CronCreate,"
    ),
    "search_newline": lambda home: _tool("ToolSearch", query="select:CronCreate\n"),
    "search_lower_case": lambda home: _tool("ToolSearch", query="select:croncreate"),
    "search_keyword": lambda home: _tool("ToolSearch", query="+cron create"),
    "search_no_query": lambda home: _tool("ToolSearch"),
    "search_number": lambda home: _tool("ToolSearch", query=5),
    "read_read_receipt": lambda home: _tool(
        "Read", file_path=f"{home.as_posix()}/usage-guard-read.txt"
    ),
    "read_backup": lambda home: _tool(
        "Read", file_path=f"{home.as_posix()}/{RECEIPT}.bak"
    ),
    "read_prefixed": lambda home: _tool(
        "Read", file_path=f"{home.as_posix()}/x-{RECEIPT}"
    ),
    "read_inside_a_folder": lambda home: _tool(
        "Read", file_path=f"{home.as_posix()}/{RECEIPT}/other.txt"
    ),
    "read_number": lambda home: _tool("Read", file_path=1),
    "grep_receipt": lambda home: _tool(
        "Grep", pattern="x", path=f"{home.as_posix()}/{RECEIPT}"
    ),
    "glob_receipt": lambda home: _tool("Glob", pattern=f"**/{RECEIPT}"),
    "write_receipt": lambda home: _tool(
        "Write", file_path=f"{home.as_posix()}/{RECEIPT}", content="x"
    ),
    "bash_cat": lambda home: _tool("Bash", command=f"cat {home.as_posix()}/{RECEIPT}"),
    "powershell_type": lambda home: _tool(
        "PowerShell", command=f"Get-Content {home.as_posix()}/{RECEIPT}"
    ),
    "cron_lower_case": lambda home: _tool("croncreate"),
    "cron_suffix": lambda home: _tool("CronCreateX"),
    "cron_update": lambda home: _tool("CronUpdate"),
    "cron_without_input": lambda home: {"tool_name": "CronCreate"},
    "cron_text_input": lambda home: {"tool_name": "CronCreate", "tool_input": "x"},
    "bash_echo": lambda home: GOOD_CALL,
    "task_call": lambda home: _tool("Task", prompt="cron"),
}

TODAY_PASSES: dict[str, Callable[[ModuleType, Path], Call]] = {
    "guard_status_bash": lambda hook, home: _tool(
        "Bash", command=f"{OWN_PY} {home.as_posix()}/usage_guard.py status"
    ),
    "guard_status_powershell": lambda hook, home: _tool(
        "PowerShell", command=f"{OWN_PY} -I {home.as_posix()}/usage_guard.py status"
    ),
    "guard_resume": lambda hook, home: _tool(
        "Bash", command=f"{OWN_PY} {home.as_posix()}/usage_guard.py resume"
    ),
    "skill_file": lambda hook, home: _tool(
        "Read", file_path=f"{home.as_posix()}/{hook.SKILL_FILE}"
    ),
    "skill_call": lambda hook, home: _tool("Skill", skill=hook.SKILL_NAME),
}


# -- AC-1221.22: the calls that pass during a hold ---------------------------------


@pytest.mark.parametrize("name", sorted(WAKE_CALLS))
def test_f2p_1221_22_a_wake_call_passes_during_a_hold(
    hook: ModuleType, box: Path, name: str
) -> None:
    """AC-1221.22: each cron tool, its tool search and the status receipt pass."""
    call = WAKE_CALLS[name](box)
    assert hook.passes(call, box.as_posix()) is True, f"wake_pass_held:{name}"


@pytest.mark.parametrize("name", sorted(WAKE_CALLS))
def test_f2p_1221_22_a_wake_call_ends_main_at_once_with_no_hold(
    hook: ModuleType,
    box: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """AC-1221.22: through the real main, a wake call is not held and prints nothing."""
    _write_pause(box, T0 + HOLD_S)
    call = WAKE_CALLS[name](box)
    assert _runs_free(hook, box, call, monkeypatch, capsys), f"wake_pass_held:{name}"


def test_f2p_1221_22_the_receipt_name_folds_case_only_on_windows(
    hook: ModuleType, box: Path
) -> None:
    """AC-1221.22: an upper case name passes on Windows only, as the skill file does."""
    home = box.as_posix()
    lower = _tool("Read", file_path=f"{home}/{RECEIPT}")
    upper = _tool("Read", file_path=f"{home}/{RECEIPT.upper()}")
    assert hook.passes(lower, home) is True, "wake_pass_held:lower_case_name"
    assert hook.passes(upper, home) is (sys.platform == "win32"), (
        "wake_pass_held:upper_case_name"
    )


def test_f2p_1221_22_the_status_receipt_is_a_module_value(hook: ModuleType) -> None:
    """AC-1221.22: the hook names the one receipt file that the skill documents."""
    assert getattr(hook, "STATUS_RECEIPT", None) == RECEIPT, (
        "wake_pass_held:no_STATUS_RECEIPT"
    )


def test_f2p_1221_22_a_wake_call_ends_a_real_hook_process_at_once(
    ug: ModuleType, box: Path
) -> None:
    """AC-1221.22: the real hook entry ends a wake call at once, with no output."""
    _write_pause(box, time.time() + HOLD_S)
    entry = ug.hook_entry(box.as_posix(), BASE_PY)
    args = [entry["command"], *entry["args"]]
    for name in ("cron_create", "search_create", "read_forward"):
        began = time.monotonic()
        done = _run_process(args, WAKE_CALLS[name](box), name)
        assert (done.returncode, done.stdout, done.stderr) == (0, b"", b""), name
        assert time.monotonic() - began < FAIL_OPEN_S, f"wake_pass_held:{name}"


@pytest.mark.parametrize("name", sorted(STILL_HELD))
def test_p2p_1221_22_a_call_that_is_held_today_stays_held(
    hook: ModuleType, box: Path, name: str
) -> None:
    """AC-1221.22: no other tool search, receipt, tool or form passes."""
    call = STILL_HELD[name](box)
    assert hook.passes(call, box.as_posix()) is False, f"passes_too_much:{name}"


@pytest.mark.parametrize(
    "name",
    [
        "search_free_text",
        "search_mixed",
        "read_read_receipt",
        "grep_receipt",
        "bash_cat",
    ],
)
def test_p2p_1221_22_a_held_call_waits_for_the_end_of_the_hold(
    hook: ModuleType,
    box: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """AC-1221.22: through the real main, a call that is not a wake call waits."""
    _write_pause(box, T0 + HOLD_S)
    call = STILL_HELD[name](box)
    assert _is_held(hook, box, call, monkeypatch, capsys), f"not_held:{name}"


@pytest.mark.parametrize("name", sorted(TODAY_PASSES))
def test_p2p_1221_22_a_call_that_passes_today_still_passes(
    hook: ModuleType, box: Path, name: str
) -> None:
    """AC-1221.22: the guard commands, the skill file and the skill call keep passing."""
    call = TODAY_PASSES[name](hook, box)
    assert hook.passes(call, box.as_posix()) is True, f"pass_lost:{name}"


# -- AC-1221.24: the hook stays silent ---------------------------------------------


def test_p2p_1221_24_an_interactive_held_call_prints_nothing(
    hook: ModuleType,
    box: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-1221.24: the hold notice is not hook output; a held call prints nothing."""
    _write_pause(box, T0 + 12)
    code, out, slept = _call(hook, box, GOOD_CALL, monkeypatch, capsys)
    assert (code, out) == (0, "")
    assert slept == pytest.approx(12)


@pytest.mark.parametrize("name", sorted(TODAY_PASSES))
def test_p2p_1221_24_a_passed_call_prints_nothing(
    hook: ModuleType,
    box: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """AC-1221.24: a call that passes ends at once with no output, headless or not."""
    _write_pause(box, T0 + HOLD_S)
    call = TODAY_PASSES[name](hook, box)
    assert _runs_free(hook, box, call, monkeypatch, capsys), name
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")
    assert _runs_free(hook, box, call, monkeypatch, capsys), f"{name}:headless"


def test_p2p_1221_24_a_headless_held_call_prints_only_the_deny_answer(
    hook: ModuleType,
    box: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC-1221.24: a headless run gets the one deny line of today and no wait."""
    _write_pause(box, T0 + HOLD_S)
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")
    code, out, slept = _call(hook, box, GOOD_CALL, monkeypatch, capsys)
    assert (code, slept) == (0, 0.0)
    (line,) = out.splitlines()
    doc = json.loads(line)
    assert set(doc) == {"continue", "stopReason", "hookSpecificOutput"}
    assert doc["continue"] is False
    assert isinstance(doc["stopReason"], str) and doc["stopReason"]
    specific = doc["hookSpecificOutput"]
    assert set(specific) == {
        "hookEventName",
        "permissionDecision",
        "permissionDecisionReason",
    }
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "deny"
    assert specific["permissionDecisionReason"] == doc["stopReason"]


@pytest.mark.parametrize("name", ["cron_create", "search_create", "read_forward"])
def test_f2p_1221_24_a_headless_wake_call_passes_and_prints_nothing(
    hook: ModuleType,
    box: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """AC-1221.24: a wake call is not denied in a headless run; the hook stays silent."""
    _write_pause(box, T0 + HOLD_S)
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "sdk-cli")
    call = WAKE_CALLS[name](box)
    assert _call(hook, box, call, monkeypatch, capsys) == (0, "", 0.0), (
        f"wake_pass_held:{name}:headless"
    )
