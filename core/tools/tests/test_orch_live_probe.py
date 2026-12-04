"""MEU-931 the fixes that the live probe needs (plan 2026-11-05-ao4-engine-tick-workflow, EA-27).

Execution amendment EA-27 (Stop condition 4, before the ``LIVE`` launch) found six defects of
the MEU-931 code. This file holds their Red tests. The Red tests of row 931-R stay frozen
(``red-snap/931``), so the new tests are in this new file.

1. ``ENGINE_TASK`` (AC-931.11): ``register_engine_task.py`` had a fixed task name and no store
   option, so a probe engine task would tick the production store. The registrar now takes
   ``--task-name`` (under ``{{PROJECT_NAME_TITLE}}\\``), ``--db`` and ``--log``. With ``--log`` the action is
   ``cmd.exe /d /s /c`` with a redirect of both streams to the log.
2. ``WORKER_RECIPE`` (1) (AC-931.6): ``default_cloner`` read the last word of the last stdout
   line, but ``executor_worktree.py clone`` prints ``clone_ready <path> parent=<sha>``. So each
   real start failed with ``start_fail:clone``. The cloner now reads the path of the
   ``clone_ready`` line.
3. ``START_HANDOFF`` (AC-931.5): ``grant_owner`` gave the plan folder of ``job_start`` to
   ``run_parameters.py verify exec_start --plan``, which takes only a slug. So each real start
   was refused with ``binding: plan_slug``. The owner now gives the slug of the folder.
4. ``QUOTA_CHECK``: ``quota_owner`` read only the exit code of ``orch_quota.py admit``, which
   exits 0 with each verdict. So a job was admitted when the verdict was ``breaker_open``,
   ``parked_quota`` or ``at_capacity``. The owner now reads the JSON verdict.
5. ``WORKER_RECIPE`` (1): ``start`` gave the session name to the cloner, but the store takes
   ``[A-Za-z0-9._:-]{1,120}`` and ``executor_worktree.py clone`` takes only
   ``[a-z0-9][a-z0-9-]{1,40}``. So the clone of a session such as ``FX1`` was refused. ``start``
   now gives ``clone_slug(session, run_id)``.
6. ``NOTICE_KEY``: ``orch_ledger.py push-queue`` exits 3 while a record blocks the push and
   still lists the waiting commits. ``queue_owner`` raised on each non-zero exit, so a blocked
   queue sent no push notice. The owner now reads the commit lines of exit 0 and exit 3.

``SubscriptionP.argv`` gives the launcher command line of ``start``, so the ``LIVE`` probe can
save the exact dry argv before its launch.

No test registers a real scheduled task (``--dry-run`` only) or makes a real clone (a fake
``tools/executor_worktree.py`` in ``tmp_path``).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from test_credits_state import ROOT

pytestmark = [pytest.mark.integration, pytest.mark.timeout(300)]

REGISTER = ROOT / ".agent" / "orchestration" / "register_engine_task.py"
TASK_NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
SESSION_NAMES = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
PROBE_TASK = "{{PROJECT_NAME_TITLE}}\\OrchLiveProbeEngine"
PARENT = "a" * 40


def _env() -> dict[str, str]:
    """A copy of this process environment without the session names."""
    env = {key: value for key, value in os.environ.items() if key not in SESSION_NAMES}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _register(*args: str) -> Any:
    return subprocess.run(
        [sys.executable, str(REGISTER), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        env=_env(),
        check=False,
        timeout=120,
    )


def _exec_of(xml: str) -> tuple[str, str]:
    """The command and the arguments of the one exec action of a task XML."""
    root = ET.fromstring(xml.strip())
    execs = root.findall(f"{TASK_NS}Actions/{TASK_NS}Exec")
    assert len(execs) == 1, xml
    command = execs[0].find(f"{TASK_NS}Command")
    arguments = execs[0].find(f"{TASK_NS}Arguments")
    assert command is not None and arguments is not None, xml
    return command.text or "", arguments.text or ""


# --- ENGINE_TASK: the probe options of the registrar ---------------------------------------


def test_ea27_register_db_and_log_reach_the_action(tmp_path: Path) -> None:
    """``--db`` goes to ``tick --loop``; ``--log`` wraps the action in ``cmd.exe`` with a redirect."""
    db = tmp_path / "live" / "state.db"
    log = tmp_path / "live" / "engine-task.txt"
    done = _register(
        "--dry-run", "--task-name", PROBE_TASK, "--db", str(db), "--log", str(log)
    )
    assert done.returncode == 0, done.stderr
    root = ET.fromstring(done.stdout.strip())
    triggers = root.find(f"{TASK_NS}Triggers")
    assert triggers is not None
    assert [child.tag for child in triggers] == [f"{TASK_NS}LogonTrigger"]
    command, arguments = _exec_of(done.stdout)
    assert Path(command).name.lower() == "cmd.exe", command
    assert arguments.startswith('/d /s /c "'), arguments
    assert f'tools/orch.py tick --loop --db "{db}"' in arguments, arguments
    assert arguments.endswith(f' > "{log}" 2>&1"'), arguments


def test_ea27_register_db_without_log_keeps_the_python_action(tmp_path: Path) -> None:
    """``--db`` alone keeps the Python action and adds the store to the loop arguments."""
    db = tmp_path / "state.db"
    done = _register("--dry-run", "--db", str(db))
    assert done.returncode == 0, done.stderr
    command, arguments = _exec_of(done.stdout)
    assert Path(command).name.lower().startswith("python"), command
    assert arguments == f'tools/orch.py tick --loop --db "{db}"', arguments


def test_ea27_register_default_has_no_store_option() -> None:
    """With no option the action stays ``tools/orch.py tick --loop`` (the production store)."""
    done = _register("--dry-run")
    assert done.returncode == 0, done.stderr
    command, arguments = _exec_of(done.stdout)
    assert Path(command).name.lower().startswith("python"), command
    assert arguments == "tools/orch.py tick --loop", arguments


def test_ea27_unregister_uses_the_probe_task_name() -> None:
    """``--unregister --task-name`` removes only the named task."""
    done = _register("--unregister", "--dry-run", "--task-name", PROBE_TASK)
    assert done.returncode == 0, done.stderr
    assert f"schtasks /Delete /TN {PROBE_TASK} /F" in done.stdout.splitlines()


@pytest.mark.parametrize(
    "name", ["OrchLiveProbe", "Other\\OrchEngine", "{{PROJECT_NAME_TITLE}}\\", "{{PROJECT_NAME_TITLE}}\\a b"]
)
def test_ea27_register_refuses_a_task_name_outside_the_project_folder(name: str) -> None:
    """A task name that is not one ``{{PROJECT_NAME_TITLE}}\\<word>`` is refused; nothing is printed or called."""
    done = _register("--dry-run", "--task-name", name)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert done.stdout.strip() == "", done.stdout
    assert "task_name_bad" in done.stderr, done.stderr


@pytest.mark.parametrize("option", ["--db", "--log"])
def test_ea27_register_refuses_a_path_with_a_quote(option: str, tmp_path: Path) -> None:
    """A store or log path with a double quote cannot be quoted safely and is refused."""
    bad = str(tmp_path / 'a"b.db')
    args = ["--dry-run", option, bad]
    if option == "--log":
        args += ["--db", str(tmp_path / "state.db")]
    done = _register(*args)
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert done.stdout.strip() == "", done.stdout
    assert f"{option[2:]}_bad" in done.stderr, done.stderr


def test_ea27_register_log_needs_db(tmp_path: Path) -> None:
    """``--log`` without ``--db`` is refused: a probe log of the production store is not wanted."""
    done = _register("--dry-run", "--log", str(tmp_path / "engine-task.txt"))
    assert done.returncode == 2, (done.stdout, done.stderr)
    assert done.stdout.strip() == "", done.stdout
    assert "log_bad" in done.stderr, done.stderr


# --- WORKER_RECIPE (1): the clone path of executor_worktree.py clone ------------------------


def _fake_repo(tmp_path: Path, body: str) -> Path:
    """A folder whose ``tools/executor_worktree.py`` runs ``body``."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "tools" / "executor_worktree.py").write_text(body, encoding="utf-8")
    return repo


def _cloner(repo: Path) -> Any:
    from tools import orch_backends as ob

    return ob.default_cloner(repo)


def test_ea27_cloner_reads_the_path_of_the_clone_ready_line(tmp_path: Path) -> None:
    """``clone_ready <path> parent=<sha>`` gives ``<path>``, also when it holds a space."""
    clone = tmp_path / "clone dir" / "ao4-live-probe"
    clone.mkdir(parents=True)
    body = (
        "import sys\n"
        "assert sys.argv[1:] == ['clone', 'ao4-live-probe', '--base', %r], sys.argv\n"
        "print('runtime_linked node_modules')\n"
        "print('clone_ready %s parent=%s')\n" % (PARENT, clone.as_posix(), PARENT)
    )
    repo = _fake_repo(tmp_path, body)
    found = _cloner(repo)("ao4-live-probe", PARENT)
    assert Path(found).resolve() == clone.resolve()


def test_ea27_cloner_refuses_a_refusal_line(tmp_path: Path) -> None:
    """A refusal of the clone tool (exit 1) is ``start_fail:clone`` with the refusal line."""
    from tools import orch_backends as ob

    repo = _fake_repo(tmp_path, "print('clone_bad:exists')\nraise SystemExit(1)\n")
    with pytest.raises(ob.BackendError) as caught:
        _cloner(repo)("ao4-live-probe", PARENT)
    assert caught.value.token == "start_fail:clone"
    assert "clone_bad:exists" in caught.value.detail


def test_ea27_cloner_refuses_a_ready_line_of_a_missing_folder(tmp_path: Path) -> None:
    """A ``clone_ready`` line whose folder is absent is ``start_fail:clone``."""
    from tools import orch_backends as ob

    gone = (tmp_path / "gone").as_posix()
    repo = _fake_repo(tmp_path, f"print('clone_ready {gone} parent={PARENT}')\n")
    with pytest.raises(ob.BackendError) as caught:
        _cloner(repo)("ao4-live-probe", PARENT)
    assert caught.value.token == "start_fail:clone"


def test_ea27_cloner_refuses_output_with_no_ready_line(tmp_path: Path) -> None:
    """Exit 0 with no ``clone_ready`` line is ``start_fail:clone``, even when a line names a folder."""
    from tools import orch_backends as ob

    repo = _fake_repo(tmp_path, f"print('made {tmp_path.as_posix()}')\n")
    with pytest.raises(ob.BackendError) as caught:
        _cloner(repo)("ao4-live-probe", PARENT)
    assert caught.value.token == "start_fail:clone"


# --- START_HANDOFF: the grant owner gets the plan slug -------------------------------------

FAKE_RUN_PARAMETERS = r'''
"""A fake run_parameters.py: it records its arguments and refuses a --plan that is not a slug."""
import json
import os
import re
import sys
from pathlib import Path

argv = sys.argv[1:]
Path(os.environ["FAKE_RP_OUT"]).write_text(json.dumps(argv), encoding="utf-8")
plan = argv[argv.index("--plan") + 1]
if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-[a-z0-9-]+", plan):
    print(json.dumps({"result": "refused", "reason": "binding", "detail": "plan_slug"}))
    raise SystemExit(1)
print(json.dumps({"result": "verified"}))
'''


def _fake_rp_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A folder whose ``tools/run_parameters.py`` is the fake; ``(repo, argv record)``."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "tools" / "run_parameters.py").write_text(
        FAKE_RUN_PARAMETERS, encoding="utf-8", newline="\n"
    )
    out = tmp_path / "rp-argv.json"
    monkeypatch.setenv("FAKE_RP_OUT", str(out))
    return repo, out


def test_ea27_grant_owner_verifies_the_plan_slug(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``job_start`` gives the plan folder; ``verify exec_start`` gets the slug of that folder.

    ``run_parameters.py`` refuses a path with ``binding: plan_slug``, so a grant owner that
    passes the folder refuses each real start.
    """
    from tools import orch_tick as ot

    repo, out = _fake_rp_repo(tmp_path, monkeypatch)
    ask = ot.grant_owner(repo)
    assert ask("docs/execution/plans/2026-12-01-fx-work") is None
    argv = json.loads(out.read_text(encoding="utf-8"))
    assert argv[argv.index("verify") : argv.index("verify") + 2] == [
        "verify",
        "exec_start",
    ]
    assert argv[argv.index("--plan") + 1] == "2026-12-01-fx-work"
    assert argv[argv.index("--repo") + 1] == str(repo)


def test_ea27_grant_owner_gives_the_refusal_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refusal of ``verify exec_start`` is the first line of its output."""
    from tools import orch_tick as ot

    repo, _out = _fake_rp_repo(tmp_path, monkeypatch)
    said = ot.grant_owner(repo)("docs/execution/plans/Not A Slug")
    assert said is not None and "plan_slug" in said


# --- QUOTA_CHECK: the quota owner reads the verdict of orch_quota.py admit ----------------

FAKE_ORCH_QUOTA = r'''
"""A fake orch_quota.py: it prints the answer of FAKE_QUOTA_OUT and exits FAKE_QUOTA_EXIT."""
import os
import sys

sys.stdout.write(os.environ["FAKE_QUOTA_OUT"] + "\n")
raise SystemExit(int(os.environ["FAKE_QUOTA_EXIT"]))
'''


def _fake_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, out: str, code: int
) -> Path:
    """A folder whose ``tools/orch_quota.py`` prints ``out`` and exits ``code``."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "tools" / "orch_quota.py").write_text(
        FAKE_ORCH_QUOTA, encoding="utf-8", newline="\n"
    )
    monkeypatch.setenv("FAKE_QUOTA_OUT", out)
    monkeypatch.setenv("FAKE_QUOTA_EXIT", str(code))
    return repo


def _answer(verdict: str) -> str:
    """One answer of ``orch_quota.py admit``, in the form of its ``answer_of``."""
    return json.dumps(
        {
            "verdict": verdict,
            "window": 2,
            "running": 0,
            "limited": False,
            "resets_at_utc": None,
            "retry_after_utc": None,
        }
    )


def test_ea27_quota_owner_allows_an_allow_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The verdict ``allow`` with exit 0 admits the job."""
    from tools import orch_tick as ot

    repo = _fake_quota(tmp_path, monkeypatch, _answer("allow"), 0)
    assert ot.quota_owner(repo, tmp_path / "state.db")("claude") is None


@pytest.mark.parametrize("verdict", ["breaker_open", "parked_quota", "at_capacity"])
def test_ea27_quota_owner_refuses_a_refusing_verdict(
    verdict: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``admit`` exits 0 with each verdict; a verdict other than ``allow`` refuses the job.

    The owner read only the exit code, so the quota step of ``job_start`` and of the tick
    admitted a job when the breaker was open, the quota was parked or the window was full.
    """
    from tools import orch_tick as ot

    repo = _fake_quota(tmp_path, monkeypatch, _answer(verdict), 0)
    said = ot.quota_owner(repo, tmp_path / "state.db")("claude")
    assert said is not None and verdict in said


def test_ea27_quota_owner_refuses_an_answer_it_cannot_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 0 with no JSON verdict refuses the job; the owner never admits on doubt."""
    from tools import orch_tick as ot

    repo = _fake_quota(tmp_path, monkeypatch, "not json", 0)
    said = ot.quota_owner(repo, tmp_path / "state.db")("claude")
    assert said is not None and "quota_unreadable" in said


def test_ea27_quota_owner_gives_the_error_of_a_refused_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-zero exit refuses the job with the first line of the answer."""
    from tools import orch_tick as ot

    out = json.dumps({"error": "store_locked", "message": "busy"})
    repo = _fake_quota(tmp_path, monkeypatch, out, 2)
    said = ot.quota_owner(repo, tmp_path / "state.db")("claude")
    assert said is not None and "store_locked" in said


# --- WORKER_RECIPE (1): the clone slug of a session ------------------------------------------


@pytest.mark.parametrize(
    "session",
    ["FX1", "CN5b", "AO4.rework:2_x", "-lead-", "...", "Z" * 120],
)
def test_ea27_clone_slug_is_a_slug_of_the_real_clone_tool(session: str) -> None:
    """A session name of the store (``KEY_RE``) gives a slug that ``executor_worktree.py`` takes.

    The store takes ``[A-Za-z0-9._:-]{1,120}`` as a session name, but the clone tool takes only
    ``[a-z0-9][a-z0-9-]{1,40}``. So the clone of a session such as ``FX1`` was refused.
    """
    from tools import executor_worktree as ew
    from tools import orch_backends as ob
    from tools import orch_store as st

    assert st.KEY_RE.fullmatch(session)
    slug = ob.clone_slug(session, "o-0123456789abcdef")
    assert ew.WORKTREE_SLUG_RE.fullmatch(slug), slug
    assert slug.endswith("-o-0123456789abcdef")


def test_ea27_clone_slug_keeps_the_session_and_differs_for_each_run() -> None:
    """The slug starts with the session in lower case; two runs of one session differ."""
    from tools import orch_backends as ob

    one = ob.clone_slug("FX1", "o-0123456789abcdef")
    two = ob.clone_slug("FX1", "o-fedcba9876543210")
    assert one == "fx1-o-0123456789abcdef"
    assert one != two


def test_ea27_start_gives_the_cloner_a_slug_of_the_real_clone_tool(
    tmp_path: Path,
) -> None:
    """``start`` gives the cloner the clone slug of the session and the run, not the name."""
    from test_orch_backends import Rig, _env, _wait_dead
    from tools import executor_worktree as ew

    rig = Rig(tmp_path)
    given: list[str] = []
    fake = rig.cloner

    def cloner(session: str, base: str) -> Path:
        given.append(session)
        return fake(session, base)

    backend = rig.backend(_env("ok", rig.out), cloner=cloner)
    manifest = rig.manifest()
    ref = backend.start(manifest)
    _wait_dead(backend, ref)
    assert given == ["fx1-" + manifest["run_id"]]
    assert ew.WORKTREE_SLUG_RE.fullmatch(given[0])


# --- NOTICE_KEY: the push queue of orch_ledger.py push-queue --------------------------------

FAKE_ORCH_LEDGER = r'''
"""A fake orch_ledger.py: it prints FAKE_LEDGER_OUT and exits FAKE_LEDGER_EXIT."""
import os
import sys

sys.stdout.write(os.environ["FAKE_LEDGER_OUT"].replace("|n", "\n") + "\n")
raise SystemExit(int(os.environ["FAKE_LEDGER_EXIT"]))
'''

#: The lines of ``orch_ledger.py push-queue`` in the forms of ``verb_push_queue``.
QUEUE_LINES = [
    "overdue LD-7 review_by 2026-11-30",
    "0123456789ab LD-7 | One commit",
    "abcdef012345 | Two commit",
    "overturns M-2: 1",
]


def _fake_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[str], code: int
) -> Path:
    """A folder whose ``tools/orch_ledger.py`` prints ``lines`` and exits ``code``."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "tools" / "orch_ledger.py").write_text(
        FAKE_ORCH_LEDGER, encoding="utf-8", newline="\n"
    )
    monkeypatch.setenv("FAKE_LEDGER_OUT", "|n".join(lines))
    monkeypatch.setenv("FAKE_LEDGER_EXIT", str(code))
    return repo


def test_ea27_queue_owner_reads_the_commit_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 0: the sha of each commit line; the other lines give none."""
    from tools import orch_tick as ot

    repo = _fake_ledger(tmp_path, monkeypatch, QUEUE_LINES, 0)
    assert ot.queue_owner(repo, tmp_path / "state.db")() == [
        "0123456789ab",
        "abcdef012345",
    ]


def test_ea27_queue_owner_reads_the_commits_of_a_blocked_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``push-queue`` exits 3 (``EXIT_REFUSED``) while a record blocks the push, and it still
    lists each waiting commit. Each commit still waits for the human, so each gets its notice.

    The owner raised on each non-zero exit, so one open medium-cost record stopped every push
    notice.
    """
    from tools import credits_state as cs
    from tools import orch_tick as ot

    lines = [*QUEUE_LINES, "push_blocked:LD-7", "ledger_missing:LD-9"]
    repo = _fake_ledger(tmp_path, monkeypatch, lines, cs.EXIT_REFUSED)
    assert ot.queue_owner(repo, tmp_path / "state.db")() == [
        "0123456789ab",
        "abcdef012345",
    ]


@pytest.mark.parametrize("code", [2, 9, 75])
def test_ea27_queue_owner_raises_on_another_exit(
    code: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A usage, crash or busy exit is not a queue: the owner raises ``OSError``."""
    from tools import orch_tick as ot

    repo = _fake_ledger(tmp_path, monkeypatch, ["store_busy"], code)
    with pytest.raises(OSError, match="store_busy"):
        ot.queue_owner(repo, tmp_path / "state.db")()


# --- WORKER_RECIPE: the dry argv of the live probe -----------------------------------------


def test_ea27_argv_is_the_argv_that_start_runs(tmp_path: Path) -> None:
    """``SubscriptionP.argv`` gives the argv of ``start``, so the dry argv of ``LIVE`` is exact.

    The fake launcher of ``test_orch_backends`` records its arguments; the launcher prefix is the
    Python and the script.
    """
    from test_orch_backends import Rig, _env, _wait_dead

    rig = Rig(tmp_path)
    backend = rig.backend(_env("ok", rig.out))
    manifest = rig.manifest()
    ref = backend.start(manifest)
    _wait_dead(backend, ref)
    recorded = rig.recorded()["argv"]
    session_id = recorded[recorded.index("-SessionId") + 1]
    argv = backend.argv(rig.clones[0], manifest, session_id)
    assert argv[: len(backend.launcher)] == backend.launcher
    assert argv[len(backend.launcher) :] == recorded


# --- WORKER_RECIPE: the declared edit tools (EA-29, defect 7) ------------------------------

#: The stderr line of CLI 2.1.335 in the first ``LIVE`` run (``RECEIPTS/live-run1/runs/
#: o-ccb606a2aad146b1/stderr.txt``). The subscription environment sets
#: ``CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`` (``CreditsRun.psm1`` ``Set-CreditsSubscriptionEnv``),
#: so the CLI forces the mode to ``default`` and ``acceptEdits`` alone writes no file.
FORCED_LINE = (
    "⚠ Permission mode forced to default — CLAUDE_CODE_SUBPROCESS_ENV_SCRUB is set "
    "(allowed_non_write_users hardening). Declare allowedTools explicitly, or set "
    "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=0 to opt out."
)
#: The rules of the tools that ``acceptEdits`` approves (ruling AO4-LIVE-6). An ``Edit`` rule
#: covers each built-in tool that edits a file, ``Write`` too, and ``./**`` is the working
#: folder of the worker, so no rule approves a write outside the clone. ``Bash`` and
#: ``AskUserQuestion`` are not in it.
EDIT_TOOLS = "Read,Glob,Grep,Edit(./**)"


def test_ea29_argv_declares_the_edit_tools(tmp_path: Path) -> None:
    """The worker argv declares ``-AllowedTools``, because the CLI asks for it (``FORCED_LINE``).

    The list is the set that ``acceptEdits`` approves, with the edit rule held to the working
    folder (ruling AO4-LIVE-6), so a forced ``default`` mode gives the same tools as
    ``acceptEdits``. ``Bash`` still asks (a deny under ``-p``), and
    ``AskUserQuestion`` stays out (``ASK_DENY``). The ``-Tools`` list does not change.
    """
    from test_orch_backends import Rig, _env, _value

    rig = Rig(tmp_path)
    backend = rig.backend(_env("ok", rig.out))
    argv = backend.argv(
        tmp_path, rig.manifest(), "00000000-0000-4000-8000-000000000000"
    )
    rest = argv[len(backend.launcher) :]
    assert "Declare allowedTools explicitly" in FORCED_LINE
    assert _value(rest, "-PermissionMode") == "acceptEdits"
    assert _value(rest, "-Tools") == "Bash,Read,Edit,Write,Glob,Grep"
    assert rest.count("-AllowedTools") == 1
    allowed = _value(rest, "-AllowedTools")
    assert allowed == EDIT_TOOLS
    names = [rule.split("(")[0] for rule in allowed.split(",")]
    assert "Bash" not in names
    assert "AskUserQuestion" not in names
    assert set(names) <= set(_value(rest, "-Tools").split(","))
    assert [
        rule for rule in allowed.split(",") if rule.startswith(("Edit", "Write"))
    ] == ["Edit(./**)"]
