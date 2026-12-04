"""``ASK_DENY`` (MEU-931, plan 2026-11-05-ao4-engine-tick-workflow).

A PreToolUse hook that the worker settings name for the tool ``AskUserQuestion``. It reads the
hook input on stdin and always prints a deny. The reason names the run gate and the next free
decision id of the plan of the worker::

    Ask through the run gate: python tools/credits_msg.py decision D-<n> "<question>"

The plan comes from the environment name ``{{PROJECT_NAME_UPPER}}_ORCH_PLAN``, which the worker start writes
into the clone settings (AO4 EA-14). ``<n>`` is the highest ``D-<n>`` in the
``implementation-plan.md`` and the ``task.md`` of that plan, plus 1; with no id, it is 1. A bad
input still gives a deny. The hook never asks and always ends with exit 0.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

PLAN_ENV = "{{PROJECT_NAME_UPPER}}_ORCH_PLAN"
PLAN_FILES = ("implementation-plan.md", "task.md")
DECISION_RE = re.compile(r"\bD-(\d+)\b")
GATE = "Ask through the run gate: python tools/credits_msg.py decision"


def _payload(text: str) -> dict[str, object]:
    """The hook input as a dict; an empty dict for a bad input."""
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _question(payload: dict[str, object]) -> str:
    """The first question of the call, as one line; ``<question>`` when it has none."""
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        questions = tool_input.get("questions")
        if isinstance(questions, list) and questions and isinstance(questions[0], dict):
            text = questions[0].get("question")
            if isinstance(text, str) and text.strip():
                return " ".join(text.split())
    return "<question>"


def _plan_folder(payload: dict[str, object]) -> Path | None:
    """The plan folder of the worker: the first root that holds it."""
    plan = os.environ.get(PLAN_ENV, "").strip()
    if not plan:
        return None
    roots: list[str] = []
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        roots.append(cwd)
    project = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if project:
        roots.append(project)
    roots.append(os.getcwd())
    for root in roots:
        folder = Path(root) / plan
        if folder.is_dir():
            return folder
    return None


def next_decision(folder: Path | None) -> int:
    """The highest ``D-<n>`` of the plan files plus 1; 1 when the plan has none."""
    highest = 0
    if folder is not None:
        for name in PLAN_FILES:
            path = folder / name
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in DECISION_RE.finditer(text):
                highest = max(highest, int(match.group(1)))
    return highest + 1


def deny(stdin_text: str) -> dict[str, object]:
    """The deny output of one hook input."""
    payload = _payload(stdin_text)
    number = next_decision(_plan_folder(payload))
    question = _question(payload).replace('"', "'")
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f'{GATE} D-{number} "{question}"',
        }
    }


def main() -> int:
    """Read the hook input and print the deny; always exit 0."""
    try:
        text = sys.stdin.read()
    except (OSError, ValueError):
        text = ""
    print(json.dumps(deny(text)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
