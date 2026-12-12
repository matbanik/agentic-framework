"""The ``check_model_slugs.py`` wrapper carries the located tool's arguments and exit code (MEU-1199).

The framework copy of ``.agent/tools/check_model_slugs.py`` is a locate-and-forward wrapper:
it finds the real tool in the registry home and runs it with ``runpy``. The empty file-scope
refusal (``files_matched_nothing``) lives in the real tool, so a framework project gets it only
when the wrapper passes ``--files`` through unchanged and returns the tool's non-zero exit.
These tests run the wrapper against a stub tool in a temporary registry home.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WRAPPER = REPO / ".agent" / "tools" / "check_model_slugs.py"

STUB = """\
import json
import sys

print(json.dumps(sys.argv[1:]))
sys.exit({code})
"""


def run_wrapper(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the wrapper with ``home`` as the only registry home."""
    env = {
        key: value for key, value in os.environ.items() if key != "AGENT_MODEL_REGISTRY"
    }
    env["AGENT_MODEL_REGISTRY_HOME"] = str(home)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(WRAPPER), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def make_home(tmp_path: Path, code: int) -> Path:
    """A registry home whose ``tools/check_model_slugs.py`` echoes its arguments."""
    home = tmp_path / "registry-home"
    tools = home / "tools"
    tools.mkdir(parents=True)
    (tools / "check_model_slugs.py").write_text(
        STUB.format(code=code), encoding="utf-8"
    )
    return home


ARGS = ("--project", ".", "--files", "docs/nope.md", "--enforce")


def test_the_wrapper_returns_the_tool_refusal(tmp_path: Path) -> None:
    """A non-zero exit of the real tool (an empty --files scope) is the wrapper's exit."""
    proc = run_wrapper(make_home(tmp_path, 1), *ARGS)
    assert proc.returncode == 1, proc.stderr
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == list(ARGS)


@pytest.mark.parametrize("code", [0, 2])
def test_the_wrapper_passes_each_exit_code_through(tmp_path: Path, code: int) -> None:
    proc = run_wrapper(make_home(tmp_path, code), *ARGS)
    assert proc.returncode == code, proc.stderr
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == list(ARGS)
