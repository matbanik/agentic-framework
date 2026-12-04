"""The worker backends of the tick engine (MEU-931, plan 2026-11-05-ao4-engine-tick-workflow).

``BACKEND_API``: one interface ``Backend`` with ``start(manifest) -> RunRef``,
``poll(run) -> RunState``, ``message(run, text)``, ``stop(run)`` and ``collect(run) -> Result``.
The one adapter of this plan is ``SubscriptionP``: it starts one credits worker by
``WORKER_RECIPE`` in a scratch clone. ``FakeBackend`` is the test adapter.

The adapter writes nothing to the store. The engine (``tools/orch_tick.py``) writes each store
change through a verb of ``tools/orch_store.py`` (``STORE_ONLY``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

import psutil

ROOT = Path(__file__).resolve().parents[1]

#: The environment names of a Claude Code session; the worker start refuses each one.
SESSION_NAMES = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
#: ``WORKER_TOOLS``: the worker tool list. ``AskUserQuestion`` is not in it (``ASK_DENY``).
WORKER_TOOLS = "Bash,Read,Edit,Write,Glob,Grep"
WORKER_MODEL_CLASS = "isolated_worker"
WORKER_PERMISSION_MODE = "acceptEdits"
#: ``WORKER_ALLOWED``: the rules of the tools that ``acceptEdits`` approves (AO4 EA-29, ruling
#: AO4-LIVE-6). The subscription environment sets ``CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1``, and
#: then the CLI forces the mode to ``default`` unless the run declares its allowed tools. The
#: ``Edit`` rule covers each built-in tool that edits a file, ``Write`` too; ``./**`` holds it
#: to the working folder of the worker. ``Bash`` and ``AskUserQuestion`` are not in it.
WORKER_ALLOWED = "Read,Glob,Grep,Edit(./**)"
#: The settings template that the start copies into the clone (``ASK_DENY``).
SETTINGS_TEMPLATE = ".agent/orchestration/worker-settings.local.json"
SETTINGS_LOCAL = ".claude/settings.local.json"
PLAN_ENV = "{{PROJECT_NAME_UPPER}}_ORCH_PLAN"
#: The stderr line of the credits launcher when the run messages are on (``WORKER_RECIPE``).
MESSAGING_ON = "messaging on"
#: ``TIMEOUT_RULE``: the message before the kill.
END_TEXT = "The outer timeout is reached. End the turn now."
CREDITS_DIR = ".agent/skills/claude-credits"
LAUNCHER_SCRIPT = f"{CREDITS_DIR}/Invoke-ClaudeCredits.ps1"
MESSENGER_SCRIPT = f"{CREDITS_DIR}/Send-CreditsRunMessage.ps1"
CREDITS_MODULE = f"{CREDITS_DIR}/CreditsRun.psm1"
#: The job object name of one credits segment (``CreditsRun.psm1`` ``Stop-CreditsJobByName``).
JOB_NAME_PREFIX = "Local\\{{PROJECT_NAME_UPPER}}Credits-seg-"
STREAM_FILE = "stream.jsonl"
STATUS_FILE = "status.json"
#: The start of the last stdout line of ``executor_worktree.py clone`` (``clone_ready <path>
#: parent=<sha>``), AO4 EA-27.
CLONE_READY = "clone_ready "
#: ``TIME_VALUES`` defaults, in seconds.
START_GRACE_S = 60.0
KILL_GRACE_S = 30.0
POLL_S = 0.5
#: The bounded wait for a stopped process tree to end.
STOP_WAIT_S = 60.0
_TOOL_USE_ID_RE = re.compile(r"<tool-use-id>([^<]+)</tool-use-id>")
#: The slug rule of ``executor_worktree.py clone`` (``WORKTREE_SLUG_RE``), AO4 EA-27.
CLONE_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,40}")
_SLUG_BAD_RE = re.compile(r"[^a-z0-9]+")


class BackendError(Exception):
    """A failed backend call; ``token`` is the one-line reason."""

    def __init__(self, token: str, detail: str = "") -> None:
        super().__init__(f"{token}: {detail}" if detail else token)
        self.token = token
        self.detail = detail


class BackendRefused(BackendError):
    """A start that the backend refuses before it acts (``backend_refused:<reason>``)."""


@dataclass
class RunRef:
    """One started run: its run id and, when known, the process id of the launcher."""

    run_id: str
    pid: int | None = None


@dataclass
class RunState:
    """The state of one run at one poll."""

    alive: bool
    exit: int | None = None
    grew: bool = False


@dataclass
class Result:
    """The result of one ended run: the exit and the transcript text."""

    run_id: str
    exit: int | None
    transcript: str


class Backend(ABC):
    """The interface of a worker backend (``BACKEND_API``).

    Each method is abstract, so a backend that leaves one out cannot be made.
    """

    @abstractmethod
    def start(self, manifest: Mapping[str, Any]) -> RunRef:
        """Start the run of one job manifest."""

    @abstractmethod
    def poll(self, run: RunRef) -> RunState:
        """The state of a run now."""

    @abstractmethod
    def message(self, run: RunRef, text: str) -> int:
        """Send one message to a run; the result is the exit of the send."""

    @abstractmethod
    def stop(self, run: RunRef) -> None:
        """Stop a run: the end message, the kill grace, then the kill."""

    @abstractmethod
    def collect(self, run: RunRef) -> Result:
        """The result of an ended run."""


@dataclass
class _FakeRun:
    alive: bool = True
    exit: int | None = None


class FakeBackend(Backend):
    """A test backend: each run is alive until ``finish`` ends it."""

    def __init__(self) -> None:
        self.runs: dict[str, _FakeRun] = {}
        self.messages: list[tuple[str, str]] = []

    def start(self, manifest: Mapping[str, Any]) -> RunRef:
        """Record the run as alive."""
        run_id = str(manifest["run_id"])
        self.runs[run_id] = _FakeRun()
        return RunRef(run_id)

    def finish(self, run_id: str, code: int | None) -> None:
        """End a run with ``code``."""
        self.runs[run_id] = _FakeRun(alive=False, exit=code)

    def poll(self, run: RunRef) -> RunState:
        """The state that ``start`` and ``finish`` set."""
        found = self.runs.get(run.run_id)
        if found is None:
            return RunState(alive=False)
        return RunState(alive=found.alive, exit=found.exit)

    def message(self, run: RunRef, text: str) -> int:
        """Record the message."""
        self.messages.append((run.run_id, text))
        return 0

    def stop(self, run: RunRef) -> None:
        """End the run with a null exit."""
        self.finish(run.run_id, None)

    def collect(self, run: RunRef) -> Result:
        """The exit of the ended run and no transcript."""
        found = self.runs.get(run.run_id)
        return Result(run.run_id, None if found is None else found.exit, "")


@dataclass
class _Live:
    """What the adapter holds of one run that it started."""

    proc: subprocess.Popen[bytes] | None
    stream: Path
    size: int = 0
    messaging: threading.Event = field(default_factory=threading.Event)


def _pwsh() -> str:
    return shutil.which("pwsh") or "pwsh"


def default_launcher(repo: Path) -> list[str]:
    """The argv prefix of ``WORKER_RECIPE``: the credits launcher under PowerShell 7."""
    return [_pwsh(), "-NoProfile", "-File", str(repo / LAUNCHER_SCRIPT)]


def clone_slug(session: str, run_id: str) -> str:
    """The clone slug of one run of a session: ``<session in lower case>-<run id>``.

    The store takes ``[A-Za-z0-9._:-]{1,120}`` as a session name, but ``executor_worktree.py
    clone`` takes only ``[a-z0-9][a-z0-9-]{1,40}`` (AO4 EA-27). Each other character becomes
    ``-``, and the session part is cut so that the slug has at most 41 characters. The run id
    makes the slug of each run of one session unique. The ``orch.py start`` precedent is
    ``<session in lower case>-<key>``.

    Raises:
        BackendError: ``start_fail:clone_slug`` when the run id leaves no slug.
    """
    run = _SLUG_BAD_RE.sub("-", run_id.lower()).strip("-")
    head = _SLUG_BAD_RE.sub("-", session.lower()).strip("-")
    room = 41 - 1 - len(run)
    head = head[:room].strip("-") if room > 0 else ""
    slug = f"{head or 's'}-{run}"
    if not run or not CLONE_SLUG_RE.fullmatch(slug):
        raise BackendError(
            "start_fail:clone_slug", f"no clone slug for {session!r} {run_id!r}"
        )
    return slug


def default_cloner(repo: Path) -> Callable[[str, str], Path]:
    """The scratch clone of one session at ``base`` (``executor_worktree.py clone``)."""

    def clone(session: str, base: str) -> Path:
        argv = [
            sys.executable,
            str(repo / "tools" / "executor_worktree.py"),
            "clone",
            session,
            "--base",
            base,
        ]
        done = subprocess.run(
            argv, cwd=str(repo), capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            raise BackendError(
                "start_fail:clone", (done.stdout + done.stderr).strip()[-400:]
            )
        # AO4 EA-27: the clone tool prints "clone_ready <path> parent=<sha>" as its last line.
        for line in reversed(done.stdout.splitlines()):
            text = line.strip()
            if not text.startswith(CLONE_READY):
                continue
            path_text = text[len(CLONE_READY) :].rsplit(" parent=", 1)[0].strip()
            candidate = Path(path_text)
            if path_text and candidate.is_dir():
                return candidate
            raise BackendError("start_fail:clone", f"no clone folder: {text[-400:]}")
        raise BackendError("start_fail:clone", "the clone printed no clone_ready line")

    return clone


def default_messenger(argv: Sequence[str]) -> int:
    """Run one ``Send-CreditsRunMessage.ps1`` command; the result is its exit."""
    done = subprocess.run(list(argv), capture_output=True, check=False)
    return done.returncode


def default_killer(repo: Path) -> Callable[[str, RunRef], int]:
    """Stop the job object of one credits segment (``Stop-CreditsJobByName``)."""

    def kill(job_name: str, ref: RunRef) -> int:
        module = (repo / CREDITS_MODULE).as_posix()
        command = (
            f"Import-Module '{module}'; Stop-CreditsJobByName -JobName '{job_name}'"
        )
        done = subprocess.run(
            [_pwsh(), "-NoProfile", "-Command", command],
            capture_output=True,
            check=False,
        )
        if ref.pid is not None:
            _kill_tree(ref.pid)
        return done.returncode

    return kill


def _kill_tree(pid: int) -> None:
    """Kill ``pid`` and its child processes; a process that is gone is not an error."""
    try:
        proc = psutil.Process(pid)
        children = proc.children(recursive=True)
    except psutil.Error:
        return
    for child in children:
        try:
            child.kill()
        except psutil.Error:
            continue
    try:
        proc.kill()
    except psutil.Error:
        return


def _log(level: str, event: str, **fields: object) -> None:
    """One JSON log line on stderr."""
    print(json.dumps({"level": level, "event": event, **fields}), file=sys.stderr)


class SubscriptionP(Backend):
    """The credits worker adapter (``WORKER_RECIPE``, ``TIMEOUT_RULE``, ``NO_BG_END``)."""

    def __init__(
        self,
        repo: Path,
        store: Path,
        launcher: Sequence[str] | None = None,
        cloner: Callable[[str, str], Path] | None = None,
        messenger: Callable[[Sequence[str]], int] | None = None,
        killer: Callable[[str, RunRef], int] | None = None,
        env: Mapping[str, str] | None = None,
        start_grace_s: float = START_GRACE_S,
        kill_grace_s: float = KILL_GRACE_S,
        poll_s: float = POLL_S,
        runs_dir: Path | None = None,
    ) -> None:
        self.repo = Path(repo)
        self.store = Path(store)
        self.launcher = (
            list(launcher) if launcher is not None else default_launcher(self.repo)
        )
        self.cloner = cloner if cloner is not None else default_cloner(self.repo)
        self.messenger = messenger if messenger is not None else default_messenger
        self.killer = killer if killer is not None else default_killer(self.repo)
        self.env = dict(env) if env is not None else dict(os.environ)
        self.start_grace_s = float(start_grace_s)
        self.kill_grace_s = float(kill_grace_s)
        self.poll_s = float(poll_s)
        self.runs_dir = (
            Path(runs_dir) if runs_dir is not None else self.store.parent / "orch-runs"
        )
        self._live: dict[str, _Live] = {}

    # --- start --------------------------------------------------------------------------

    def start(self, manifest: Mapping[str, Any]) -> RunRef:
        """Start one credits worker in a new clone; wait for the ``messaging on`` line.

        Raises:
            BackendRefused: ``backend_refused:claude_session`` when the environment of the
                adapter names a Claude Code session (``WORKER_RECIPE`` 5).
            BackendError: ``start_fail:<reason>``; ``start_fail:containment_off`` when no
                ``messaging on`` line comes in the start grace (the run is killed first).
        """
        found = [name for name in SESSION_NAMES if name in self.env]
        if found:
            raise BackendRefused("backend_refused:claude_session", ",".join(found))
        run_id = str(manifest["run_id"])
        slug = clone_slug(str(manifest["session"]), run_id)
        clone = Path(self.cloner(slug, str(manifest["base"])))
        self._write_settings(clone, str(manifest["plan"]))
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        argv = self.argv(clone, manifest, str(uuid.uuid4()))
        stream = self.runs_dir / run_id / STREAM_FILE
        out_log = self.runs_dir / f"{run_id}.out.log"
        try:
            with out_log.open("wb") as out:
                proc = subprocess.Popen(
                    argv,
                    cwd=str(clone),
                    env=self.env,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.PIPE,
                )
        except OSError as exc:
            raise BackendError("start_fail:launch", str(exc)) from exc
        live = _Live(proc=proc, stream=stream)
        self._live[run_id] = live
        # AO4 R4: the pid file comes right after the launch, before the messaging wait, with
        # the start time and the boot time of the process. A later engine uses the pid only
        # when both still match, so a reused pid is not taken for the run.
        identity = _identity(proc.pid)
        pid_file = self.runs_dir / f"{run_id}.pid"
        pid_file.write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "pid": proc.pid,
                    "clone": str(clone),
                    "created": identity[0] if identity else None,
                    "boot": identity[1] if identity else None,
                }
            ),
            encoding="utf-8",
        )
        err_log = self.runs_dir / f"{run_id}.err.log"
        assert proc.stderr is not None  # stderr=PIPE above gives a pipe
        drain = threading.Thread(
            target=_drain, args=(proc.stderr, err_log, live.messaging), daemon=True
        )
        drain.start()
        ref = RunRef(run_id, proc.pid)
        if not live.messaging.wait(self.start_grace_s):
            self.killer(f"{JOB_NAME_PREFIX}{run_id}", ref)
            try:
                proc.wait(timeout=STOP_WAIT_S)
            except subprocess.TimeoutExpired:
                _kill_tree(proc.pid)
                proc.kill()
            raise BackendError(
                "start_fail:containment_off",
                f"no '{MESSAGING_ON}' line in {self.start_grace_s} s",
            )
        live.size = _size(stream)
        return ref

    def argv(
        self, clone: Path, manifest: Mapping[str, Any], session_id: str
    ) -> list[str]:
        """The launcher command line of one worker (``WORKER_RECIPE``); ``start`` runs it.

        The ``LIVE`` probe prints it with ``-ValidateOnly`` before the launch (AO4 EA-27).
        """
        run_id = str(manifest["run_id"])
        return [
            *self.launcher,
            "-Subscription",
            "-ModelClass",
            WORKER_MODEL_CLASS,
            "-PermissionMode",
            WORKER_PERMISSION_MODE,
            "-Tools",
            WORKER_TOOLS,
            "-AllowedTools",
            WORKER_ALLOWED,
            "-WorkingDirectory",
            str(clone),
            "-PromptFile",
            str(manifest["brief"]),
            "-DispatchId",
            run_id,
            "-OutputDir",
            str(self.runs_dir),
            "-SessionId",
            session_id,
            "-RunId",
            run_id,
            "-StateDb",
            str(self.store),
        ]

    def _write_settings(self, clone: Path, plan: str) -> None:
        """Copy the settings template into the clone and keep it out of git."""
        template = json.loads(
            (self.repo / SETTINGS_TEMPLATE).read_text(encoding="utf-8")
        )
        env = dict(template.get("env") or {})
        env[PLAN_ENV] = plan
        template["env"] = env
        target = clone / SETTINGS_LOCAL
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
        done = subprocess.run(
            ["git", "-C", str(clone), "rev-parse", "--git-path", "info/exclude"],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            raise BackendError("start_fail:exclude", done.stderr.strip())
        found = Path(done.stdout.strip())
        exclude = found if found.is_absolute() else clone / found
        exclude.parent.mkdir(parents=True, exist_ok=True)
        lines = (
            exclude.read_text(encoding="utf-8").splitlines()
            if exclude.is_file()
            else []
        )
        if SETTINGS_LOCAL not in lines:
            with exclude.open("a", encoding="utf-8", newline="\n") as fh:
                if lines and lines[-1] != "":
                    fh.write("\n")
                fh.write(SETTINGS_LOCAL + "\n")

    # --- poll, message, stop ------------------------------------------------------------

    def _live_of(self, run: RunRef) -> _Live:
        """The record of a run; a run of an earlier engine is found by its pid file."""
        live = self._live.get(run.run_id)
        if live is None:
            live = _Live(proc=None, stream=self.runs_dir / run.run_id / STREAM_FILE)
            live.size = _size(live.stream)
            self._live[run.run_id] = live
        return live

    def _pid(self, run: RunRef, live: _Live) -> int | None:
        if live.proc is not None:
            return live.proc.pid
        if run.pid is not None:
            return run.pid
        pid_file = self.runs_dir / f"{run.run_id}.pid"
        try:
            body = json.loads(pid_file.read_text(encoding="utf-8"))
            pid = int(body["pid"])
            mark = (str(body["created"]), str(body["boot"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        # AO4 R4: only the process with the start time and the boot time of the file.
        return pid if _identity(pid) == mark else None

    def _status_exit(self, run: RunRef) -> int | None:
        """The ``exit_code`` of the ``status.json`` of the dispatcher of an ended run (AO4 R4)."""
        try:
            body = json.loads(
                (self.runs_dir / run.run_id / STATUS_FILE).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return None
        code = body.get("exit_code") if isinstance(body, dict) else None
        if isinstance(code, bool) or not isinstance(code, int):
            return None
        return code

    def poll(self, run: RunRef) -> RunState:
        """The state of the run; ``grew`` is true when the transcript grew since the last poll."""
        live = self._live_of(run)
        size = _size(live.stream)
        grew = size > live.size
        live.size = max(size, live.size)
        if live.proc is not None:
            code = live.proc.poll()
            return RunState(alive=code is None, exit=code, grew=grew)
        ended = self._status_exit(run)
        if ended is not None:
            return RunState(alive=False, exit=ended, grew=grew)
        pid = self._pid(run, live)
        alive = pid is not None and psutil.pid_exists(pid)
        return RunState(alive=alive, exit=None, grew=grew)

    def message(self, run: RunRef, text: str) -> int:
        """Send one ``info`` message to the run (``Send-CreditsRunMessage.ps1``)."""
        argv = [
            _pwsh(),
            "-NoProfile",
            "-File",
            str(self.repo / MESSENGER_SCRIPT),
            "-StateDb",
            str(self.store),
            "-RunId",
            run.run_id,
            "-Kind",
            "info",
            "-Body",
            text,
        ]
        return int(self.messenger(argv))

    def stop(self, run: RunRef) -> None:
        """``TIMEOUT_RULE``: the end message, the kill grace, one kill, then wait until dead."""
        code = self.message(run, END_TEXT)
        if code != 0:
            _log("warning", "end_message_refused", run_id=run.run_id, exit=code)
        time.sleep(self.kill_grace_s)
        live = self._live_of(run)
        ref = RunRef(run.run_id, self._pid(run, live))
        self.killer(f"{JOB_NAME_PREFIX}{run.run_id}", ref)
        end = time.monotonic() + STOP_WAIT_S
        while self.poll(run).alive and time.monotonic() < end:
            time.sleep(self.poll_s)
        if self.poll(run).alive and ref.pid is not None:
            _kill_tree(ref.pid)
            end = time.monotonic() + STOP_WAIT_S
            while self.poll(run).alive and time.monotonic() < end:
                time.sleep(self.poll_s)

    # --- collect ------------------------------------------------------------------------

    def collect(self, run: RunRef) -> Result:
        """The exit and the transcript of an ended run (``NO_BG_END``).

        Raises:
            BackendError: ``collect_fail:background_open`` when the transcript ends with a
                background task that has no notification.
        """
        live = self._live_of(run)
        try:
            text = live.stream.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        still = open_background(text)
        if still:
            raise BackendError("collect_fail:background_open", ",".join(sorted(still)))
        code = live.proc.poll() if live.proc is not None else self._status_exit(run)
        return Result(run.run_id, code, text)


def _identity(pid: int) -> tuple[str, str] | None:
    """The start time (3 decimals) and the boot time (whole seconds) of a live ``pid``."""
    try:
        if not psutil.pid_exists(pid):
            return None
        started = f"{psutil.Process(pid).create_time():.3f}"
        return started, f"{psutil.boot_time():.0f}"
    except (psutil.Error, OSError, ValueError):
        return None


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _drain(pipe: IO[bytes], log_path: Path, seen: threading.Event) -> None:
    """Copy the stderr of the launcher to its log; set ``seen`` at the ``messaging on`` line."""
    with log_path.open("wb") as log:
        for raw in iter(pipe.readline, b""):
            log.write(raw)
            log.flush()
            if MESSAGING_ON in raw.decode("utf-8", "replace"):
                seen.set()
    pipe.close()


def _texts(content: object) -> list[str]:
    """Each text of a message content: a string, or the text parts of a list."""
    if isinstance(content, str):
        return [content]
    found: list[str] = []
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                for key in ("text", "content"):
                    value = part.get(key)
                    if isinstance(value, str):
                        found.append(value)
                    elif isinstance(value, list):
                        found.extend(_texts(value))
    return found


def open_background(transcript: str) -> set[str]:
    """The ids of background tool uses that have no task notification (``NO_BG_END``)."""
    opened: set[str] = set()
    closed: set[str] = set()
    for line in transcript.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        message = event.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if event.get("type") == "assistant" and isinstance(content, list):
            for part in content:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "tool_use"
                    and isinstance(part.get("input"), dict)
                    and part["input"].get("run_in_background") is True
                ):
                    opened.add(str(part.get("id")))
        for text in _texts(content):
            closed.update(_TOOL_USE_ID_RE.findall(text))
    return opened - closed
