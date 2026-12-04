"""``ENGINE_TASK`` (MEU-931, plan 2026-11-05-ao4-engine-tick-workflow).

Register the Windows scheduled task ``{{PROJECT_NAME_TITLE}}\\OrchEngine``. The task starts
``tools/orch.py tick --loop`` at logon and every 5 minutes; the engine lease (``LEASE``) keeps
one engine. ``--dry-run`` prints the task XML (or, with ``--unregister``, the delete command)
and calls nothing. The precedents are ``Register-CreditsRun.ps1`` and ``Watch-CreditsRuns.ps1``.

AO4 EA-27 (the live probe): ``--task-name`` names another task under ``{{PROJECT_NAME_TITLE}}\\``, ``--db``
gives the loop a store, and ``--log`` (only with ``--db``) runs the loop through
``cmd.exe /d /s /c`` with both streams sent to the log. Without these options the task is the
production task. A refusal prints ``task_name_bad``, ``db_bad`` or ``log_bad`` on stderr and
exits 2.

Usage::

    python .agent/orchestration/register_engine_task.py [--dry-run] [--unregister]
        [--task-name {{PROJECT_NAME_TITLE}}\\<name>] [--db <store>] [--log <file>]
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TASK_NAME = "{{PROJECT_NAME_TITLE}}\\OrchEngine"
TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
INTERVAL = "PT5M"
ENGINE_ARGS = "tools/orch.py tick --loop"
#: AO4 EA-27: a task name is one word under the ``{{PROJECT_NAME_TITLE}}`` folder.
TASK_NAME_RE = re.compile(r"{{PROJECT_NAME_TITLE}}\\[A-Za-z0-9_-]+")


class Refused(Exception):
    """A bad option; ``token`` is the one-word refusal."""

    def __init__(self, token: str, detail: str) -> None:
        super().__init__(f"{token}: {detail}")
        self.token = token


def _python(root: Path) -> str:
    """The Python of the repository venv, else this Python."""
    venv = root / ".venv" / "Scripts" / "python.exe"
    return str(venv) if venv.is_file() else sys.executable


def _sub(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    node = ET.SubElement(parent, f"{{{TASK_NS}}}{tag}")
    if text is not None:
        node.text = text
    return node


def _quoted_path(token: str, value: str) -> str:
    """A path that can sit in double quotes on a command line, else ``Refused``."""
    if not value or any(mark in value for mark in ('"', "\n", "\r")):
        raise Refused(token, f"the path cannot be quoted: {value!r}")
    return value


def engine_action(
    root: Path, db: str | None = None, log: str | None = None
) -> tuple[str, str]:
    """The command and the arguments of the task action (AO4 EA-27).

    Raises:
        Refused: ``db_bad`` or ``log_bad`` for a path with a double quote or a line end, and
            ``log_bad`` for ``--log`` without ``--db``.
    """
    python = _python(root)
    args = ENGINE_ARGS
    if db is not None:
        args = f'{args} --db "{_quoted_path("db_bad", db)}"'
    if log is None:
        return python, args
    if db is None:
        raise Refused("log_bad", "--log needs --db")
    target = _quoted_path("log_bad", log)
    comspec = os.environ.get("ComSpec") or "cmd.exe"
    return comspec, f'/d /s /c ""{python}" {args} > "{target}" 2>&1"'


def check_task_name(name: str) -> str:
    """The task name when it is one ``{{PROJECT_NAME_TITLE}}\\<word>``, else ``Refused`` ``task_name_bad``."""
    if not TASK_NAME_RE.fullmatch(name):
        raise Refused("task_name_bad", f"not one {{PROJECT_NAME_TITLE}}\\<word>: {name!r}")
    return name


def task_xml(
    root: Path, user: str, db: str | None = None, log: str | None = None
) -> str:
    """The task XML: one logon trigger with a 5-minute repetition, one exec action."""
    ET.register_namespace("", TASK_NS)
    task = ET.Element(f"{{{TASK_NS}}}Task", {"version": "1.2"})
    info = _sub(task, "RegistrationInfo")
    _sub(
        info, "Description", "{{PROJECT_NAME_TITLE}} campaign engine: orch.py tick --loop (MEU-931)."
    )
    triggers = _sub(task, "Triggers")
    logon = _sub(triggers, "LogonTrigger")
    _sub(logon, "Enabled", "true")
    _sub(logon, "UserId", user)
    repetition = _sub(logon, "Repetition")
    _sub(repetition, "Interval", INTERVAL)
    _sub(repetition, "StopAtDurationEnd", "false")
    principals = _sub(task, "Principals")
    principal = _sub(principals, "Principal")
    principal.set("id", "Author")
    _sub(principal, "UserId", user)
    _sub(principal, "LogonType", "InteractiveToken")
    _sub(principal, "RunLevel", "LeastPrivilege")
    settings = _sub(task, "Settings")
    _sub(settings, "MultipleInstancesPolicy", "IgnoreNew")
    _sub(settings, "DisallowStartIfOnBatteries", "false")
    _sub(settings, "StopIfGoingOnBatteries", "false")
    _sub(settings, "ExecutionTimeLimit", "PT0S")
    _sub(settings, "Enabled", "true")
    actions = _sub(task, "Actions")
    actions.set("Context", "Author")
    command, arguments = engine_action(root, db, log)
    action = _sub(actions, "Exec")
    _sub(action, "Command", command)
    _sub(action, "Arguments", arguments)
    _sub(action, "WorkingDirectory", str(root))
    return ET.tostring(task, encoding="unicode")


def delete_argv(name: str = TASK_NAME) -> list[str]:
    """The ``schtasks`` command line that removes the task."""
    return ["schtasks", "/Delete", "/TN", name, "/F"]


def _run(argv: list[str]) -> int:
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.stdout.strip():
        print(done.stdout.strip())
    if done.returncode != 0:
        print(
            done.stderr.strip() or f"schtasks exit {done.returncode}", file=sys.stderr
        )
    return done.returncode


def main(argv: Sequence[str] | None = None) -> int:
    """Register, or with ``--unregister`` remove, the engine task."""
    parser = argparse.ArgumentParser(description="Register the campaign engine task.")
    parser.add_argument("--dry-run", action="store_true", help="print and call nothing")
    parser.add_argument("--unregister", action="store_true", help="remove the task")
    parser.add_argument(
        "--repo", default=str(ROOT), help="the top of the main worktree"
    )
    parser.add_argument(
        "--task-name", default=TASK_NAME, help="the task, under {{PROJECT_NAME_TITLE}}\\ (EA-27)"
    )
    parser.add_argument("--db", default=None, help="the store of the loop (EA-27)")
    parser.add_argument(
        "--log", default=None, help="the file of both streams, with --db (EA-27)"
    )
    args = parser.parse_args(argv)
    try:
        name = check_task_name(args.task_name)
        if args.unregister:
            if args.dry_run:
                print(" ".join(delete_argv(name)))
                return 0
            return _run(delete_argv(name))
        xml = task_xml(Path(args.repo).resolve(), getpass.getuser(), args.db, args.log)
    except Refused as exc:
        print(f"{exc.token}: {exc}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(xml)
        return 0
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "orch-engine-task.xml"
        path.write_text(xml, encoding="utf-16")
        return _run(["schtasks", "/Create", "/XML", str(path), "/TN", name, "/F"])


if __name__ == "__main__":
    raise SystemExit(main())
