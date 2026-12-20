"""Tests of the CI feeder watchdog (``.agent/fleet/feeder_watchdog.sh``).

The script runs under bash with a fake ``schtasks`` and a fake ``taskkill`` first on ``PATH``,
one feeder in ``WATCHDOG_FEEDERS`` and its log in a temporary folder. No real task, feeder or
process is touched.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FLEET = REPO / ".agent" / "fleet"
OLD_S = 1000
LIMIT_S = 600

# The fake Task Scheduler logs each call. With FAKE_FRESH_BEAT set, the status query also
# refreshes the heartbeat: the feeder came back while this watchdog run was still at work.
FAKE_SCHTASKS = """#!/bin/bash
echo "$*" >> "$FAKE_CALLS"
if [ "$1" = /Query ]; then
    if [ -n "${FAKE_FRESH_BEAT:-}" ]; then touch "$FAKE_FRESH_BEAT"; fi
    echo '"\\Test\\feeder","N/A","Ready"'
fi
"""
FAKE_TASKKILL = """#!/bin/bash
echo "taskkill $*" >> "$FAKE_CALLS"
"""


def _find_bash() -> str | None:
    """Return the bash of the git install on Windows (never the WSL bash), else ``bash``."""
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    for base in Path(git).resolve().parents if git else ():
        candidate = base / "usr" / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


BASH = _find_bash()


def _posix(path: Path) -> str:
    """Return the bash form of a path (a drive path becomes /<drive>/...)."""
    text = str(path)
    if re.match(r"^[A-Za-z]:\\", text):
        return "/" + text[0].lower() + text[2:].replace("\\", "/")
    return text


def _run_watchdog(tmp_path: Path, *, fresh_during_run: bool) -> tuple[str, list[str]]:
    """Run the watchdog on one feeder with an old heartbeat; return its output and the calls."""
    assert BASH is not None
    fake_bin, feeder = tmp_path / "bin", tmp_path / "feeder"
    fake_bin.mkdir()
    feeder.mkdir()
    for name, text in (("schtasks", FAKE_SCHTASKS), ("taskkill", FAKE_TASKKILL)):
        (fake_bin / name).write_text(text, encoding="ascii", newline="\n")
        (fake_bin / name).chmod(0o755)
    beat, calls = feeder / "feeder.beat", tmp_path / "calls.txt"
    beat.touch()
    calls.touch()
    old = time.time() - OLD_S
    os.utime(beat, (old, old))
    env = os.environ | {
        "FAKE_BIN": _posix(fake_bin),
        "FAKE_CALLS": _posix(calls),
        "FAKE_FRESH_BEAT": _posix(beat) if fresh_during_run else "",
        "WATCHDOG_DRY_RUN": "0",
        "WATCHDOG_FEEDERS": f"\\Test\\feeder|{_posix(feeder)}|feeder.sh|{LIMIT_S}",
        "WATCHDOG_LOG": _posix(tmp_path / "watchdog.log"),
    }
    script = 'export PATH="$FAKE_BIN:/usr/bin:$PATH"; exec bash "$0"'
    done = subprocess.run(
        [BASH, "-c", script, _posix(FLEET / "feeder_watchdog.sh")],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return done.stdout, calls.read_text(encoding="utf-8").splitlines()


@pytest.mark.skipif(BASH is None, reason="needs Git Bash on Windows or bash elsewhere")
def test_old_heartbeat_restarts_the_feeder_once(tmp_path: Path) -> None:
    out, calls = _run_watchdog(tmp_path, fresh_during_run=False)
    assert out.startswith("restart:started")
    assert calls == [
        "/Query /TN \\Test\\feeder /FO CSV /NH",
        "/Run /TN \\Test\\feeder",
    ]


@pytest.mark.skipif(BASH is None, reason="needs Git Bash on Windows or bash elsewhere")
def test_heartbeat_that_turns_fresh_during_the_run_stops_the_restart(
    tmp_path: Path,
) -> None:
    out, calls = _run_watchdog(tmp_path, fresh_during_run=True)
    assert calls == ["/Query /TN \\Test\\feeder /FO CSV /NH"]
    assert out.startswith("skip:fresh_again")


def test_task_limit_keeps_the_host_of_a_slow_run_alive() -> None:
    """A run that Task Scheduler ends goes on without its host, beside the next run."""
    text = (FLEET / "register-watchdog.ps1").read_text(encoding="utf-8")
    assert "-ExecutionTimeLimit (New-TimeSpan -Hours 1)" in text
    assert "-MultipleInstances IgnoreNew" in text
