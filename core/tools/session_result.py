#!/usr/bin/env python3
"""The session result record (MEU-957): check, digest, fill and apply.

A worker session writes one record, ``docs/execution/plans/<plan>/session-result.json``,
in place of edits to the shared status files (design section 9.5). The record holds
typed operations; this tool checks them (C1), fills the derived part from the result
store after the worker review, and applies them on the candidate of the replay land.
The lane replay runs the copy of this tool in the main tree, never the copy in the
candidate (AG6-D4).

Usage:
  uv run python tools/session_result.py check --record R --task T [--base B]
      [--snapshot S] [--store DIR]
  uv run python tools/session_result.py digest --record R
  uv run python tools/session_result.py fill --record R --run RUN [--store DIR]
  uv run python tools/session_result.py apply --candidate C --record R --run RUN
      [--store DIR]

Outputs:
  check   ``record_ok <sha256>`` (exit 0) or ``record_bad:<reason>`` (exit 2).
  digest  the sha256 of the authored part (every key but ``derived``), exit 0.
  fill    ``record_filled <sha256>`` (exit 0); it writes ``derived`` only.
  apply   ``applied <id>`` for each operation (exit 0); ``record_bad:<reason>``
          (exit 2) for a record that does not check, or ``record_apply:<id>:<reason>``
          (exit 1) when an operation cannot apply. Every operation is checked before
          the first write, and a failed write puts every touched file back.

An unknown option is an argparse usage error (exit 2). The store is
``<git common dir>/{{PROJECT_NAME}}-results`` unless ``--store`` names it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jsonschema
import yaml

from tools import lanes
from tools.meu_status.model import STATUS_ICONS

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Constant Classification (MEU-957): the record limits are module constants.
MAX_RECORD_BYTES = 256 * 1024
MAX_OPERATIONS = 64
TOOL_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_REL = ".agent/schemas/session-result.v1.json"
SCHEMA_ID = "session-result/1"
PLANS_DIR = "docs/execution/plans"
RECORD_NAME = "session-result.json"
TASK_NAME = "task.md"
GROUPING_DIR = ".agent/context/grouping/"
MEU_REGISTRY_FILE = ".agent/context/meu-registry.md"
BUILD_PLAN_FILE = "docs/BUILD_PLAN.md"
# No operation writes these files: the baselines and the current focus (AC-957.6).
FORBIDDEN_FILES = (*lanes.BASELINE_FILES, lanes.CURRENT_FOCUS_FILE)
DERIVED_KEYS = (
    "completion_date",
    "worker_rounds",
    "worker_verdict",
    "metrics_row",
    "hashes",
)
METRIC_KEYS = (
    "tool_calls",
    "time_to_first_green",
    "tests_added",
    "codex_findings",
    "handoff_score",
    "rule_adherence",
    "prompt_to_commit",
    "notes",
)
NEXT_MARKER = "▶ NEXT"
DONE_STATUS = "done"
PENDING_STATUS = "pending"
EMPTY_CELL = "—"
EVENTS_NAME = "events.jsonl"
# R1-F13: the append-only ledger of the derived parts that fill wrote, per run.
FILLS_NAME = "fills.jsonl"
REVIEW_EVENT = "review"
VOID_EVENT = "void"
WORKER_KIND = "worker"
APPROVED = "approved"
# R2-F2: the reconcile record of a reconciler run (replay_reconcile.py ``record``).
RECONCILE_NAME = "reconcile.json"
RECONCILER_ROLE = "reconciler"
TOOL_TIMEOUT_S = 600
EXIT_OK = 0
EXIT_APPLY = 1
EXIT_BAD = 2

JsonObject = dict[str, object]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class RecordBad(Exception):
    """A record that does not check: ``reason`` follows ``record_bad:``."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"record_bad:{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


class ApplyFailed(Exception):
    """An operation that cannot apply: ``record_apply:<op>:<reason>``."""

    def __init__(self, op: str, reason: str, detail: str = "") -> None:
        super().__init__(f"record_apply:{op}:{reason}: {detail}")
        self.op = op
        self.reason = reason
        self.detail = detail


class StateProblem(Exception):
    """An operation that does not fit the files it edits (``op`` and ``reason``)."""

    def __init__(self, op: str, reason: str, detail: str = "") -> None:
        super().__init__(f"{op}:{reason}: {detail}")
        self.op = op
        self.reason = reason
        self.detail = detail


# ---------------------------------------------------------------------------
# Record loading and the structural layer
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Record:
    """A loaded record: its repository-relative path, the file bytes and the data."""

    root: Path
    rel: str
    raw: bytes
    data: JsonObject

    @property
    def plan(self) -> str:
        """The plan folder slug the record names."""
        return _text(self.data, "plan")

    @property
    def operations(self) -> list[JsonObject]:
        """The operations, each a checked object."""
        ops = self.data.get("operations")
        return (
            [op for op in ops if isinstance(op, dict)] if isinstance(ops, list) else []
        )

    @property
    def derived(self) -> JsonObject | None:
        """The derived part, or None for an authored record."""
        value = self.data.get("derived")
        return value if isinstance(value, dict) else None


def _text(data: Mapping[str, object], key: str) -> str:
    """``data[key]`` when it is a string, else the empty string."""
    value = data.get(key)
    return value if isinstance(value, str) else ""


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> JsonObject:
    """A JSON object hook that refuses a repeated key.

    Raises:
        ValueError: a key repeats in one object.
    """
    out: JsonObject = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate key {key!r}")
        out[key] = value
    return out


def _no_constant(name: str) -> object:
    """A JSON constant hook that refuses NaN and the infinities.

    Raises:
        ValueError: always; the record holds no such number.
    """
    raise ValueError(f"the number {name} is not allowed")


def _repo_rel(root: Path, given: str, what: str) -> str:
    """The repository-relative POSIX path of ``given`` (relative or absolute in ``root``).

    Raises:
        RecordBad: ``path`` (outside the repository, unsafe, or through a link).
    """
    if not given or "\0" in given:
        raise RecordBad("path", f"the {what} path is empty")
    candidate = Path(given)
    if candidate.is_absolute():
        try:
            rel = candidate.resolve().relative_to(root).as_posix()
        except ValueError:
            raise RecordBad(
                "path", f"the {what} {given} is outside the repository {root}"
            ) from None
    else:
        rel = given
    if not lanes._safe_repo_path(rel) or lanes._through_link(root, rel):
        raise RecordBad("path", f"the {what} {given} is not a safe repository path")
    return rel


def _load_record(root: Path, given: str) -> Record:
    """Read and parse the record file ``given``.

    Raises:
        RecordBad: ``path``, ``missing``, ``size`` (over ``MAX_RECORD_BYTES``),
            ``json`` (not strict UTF-8 JSON) or ``schema:root`` (not an object).
    """
    rel = _repo_rel(root, given, "record")
    path = root / rel
    if not path.is_file():
        raise RecordBad("missing", f"{rel} is not a file in {root}")
    try:
        size = path.stat().st_size
        if size > MAX_RECORD_BYTES:
            raise RecordBad(
                "size", f"{rel} has {size} bytes; the limit is {MAX_RECORD_BYTES}"
            )
        raw = path.read_bytes()
    except OSError as exc:
        raise RecordBad("missing", f"cannot read {rel}: {exc}") from None
    return _parse_record(root, rel, raw)


def _parse_record(root: Path, rel: str, raw: bytes) -> Record:
    """Parse the record bytes ``raw`` of the repository path ``rel``.

    Raises:
        RecordBad: ``size`` (over ``MAX_RECORD_BYTES``), ``json`` (not strict UTF-8
            JSON) or ``schema:root`` (not an object).
    """
    if len(raw) > MAX_RECORD_BYTES:
        raise RecordBad(
            "size", f"{rel} has {len(raw)} bytes; the limit is {MAX_RECORD_BYTES}"
        )
    try:
        data: object = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_no_constant,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise RecordBad("json", f"{rel}: {exc}") from None
    if not isinstance(data, dict):
        raise RecordBad("schema:root", f"{rel} is not a JSON object")
    return Record(root=root, rel=rel, raw=raw, data=data)


def _schema() -> JsonObject:
    """The record schema of this tool's own repository (the main tree on a land).

    Raises:
        RecordBad: ``schema_missing`` (the schema file cannot be read).
    """
    path = TOOL_ROOT / SCHEMA_REL
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordBad("schema_missing", f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict):
        raise RecordBad("schema_missing", f"{path} is not a JSON object")
    return data


def _safe_token(value: object, index: int) -> str:
    """``value`` when it is a well-formed id, else ``#<index>`` (for a refusal token)."""
    if isinstance(value, str) and lanes._KI_ID_RE.fullmatch(value) and len(value) <= 64:
        return value
    return f"#{index}"


def _schema_errors(
    schema: Mapping[str, object], instance: object
) -> list[jsonschema.ValidationError]:
    """The errors of ``instance`` against ``schema`` (Draft 2020-12).

    The instance is taken through a JSON round trip, so it is checked in the form
    the record file holds.
    """
    document = json.loads(json.dumps(instance, ensure_ascii=False))
    return list(jsonschema.Draft202012Validator(schema).iter_errors(document))


def _schema_reason(data: JsonObject, error: jsonschema.ValidationError) -> str:
    """The refusal reason of one schema error of the authored part."""
    path = list(error.absolute_path)
    if not path:
        if error.validator == "additionalProperties":
            allowed = (
                error.schema.get("properties", {})
                if isinstance(error.schema, dict)
                else {}
            )
            extra = sorted(key for key in data if key not in allowed)
            return f"schema:{extra[0]}" if extra else "schema:root"
        if error.validator == "required":
            required: object = error.validator_value
            missing = sorted(
                key
                for key in (required if isinstance(required, list) else [])
                if isinstance(key, str) and key not in data
            )
            return f"schema:{missing[0]}" if missing else "schema:root"
        return "schema:root"
    head = path[0]
    if head in ("operations", "dependency_intents") and len(path) > 1:
        index = path[1]
        items = data.get(str(head))
        item = (
            items[index]
            if isinstance(items, list) and isinstance(index, int) and index < len(items)
            else None
        )
        ident = _safe_token(
            item.get("id") if isinstance(item, dict) else None, int(index)
        )
        return f"op:{ident}:schema" if head == "operations" else f"intent:{ident}"
    return f"schema:{head}"


def _check_structure(record: Record) -> str:
    """The structural layer: the schema of the authored part and the record-wide rules.

    Returns:
        The digest of the authored part.

    Raises:
        RecordBad: the first structural refusal.
    """
    data = record.data
    ops = data.get("operations")
    if isinstance(ops, list) and len(ops) > MAX_OPERATIONS:
        raise RecordBad(
            "schema:operations", f"{len(ops)} operations; the limit is {MAX_OPERATIONS}"
        )
    authored = dict(data, derived=None) if "derived" in data else dict(data)
    errors = sorted(
        _schema_errors(_schema(), authored),
        key=lambda e: [str(part) for part in e.absolute_path],
    )
    if errors:
        first = errors[0]
        raise RecordBad(_schema_reason(data, first), first.message[:300])
    seen_ops: set[str] = set()
    added: set[str] = set()
    for op in record.operations:
        ident = _text(op, "id")
        if ident in seen_ops:
            raise RecordBad(
                f"op:{ident}:duplicate", f"the operation id {ident} repeats"
            )
        seen_ops.add(ident)
        _check_op_fields(op, ident, added)
    seen_intents: set[str] = set()
    intents = data.get("dependency_intents")
    for intent in intents if isinstance(intents, list) else []:
        ident = _text(intent, "id") if isinstance(intent, dict) else ""
        if ident in seen_intents:
            raise RecordBad(f"intent:{ident}", f"the intent id {ident} repeats")
        seen_intents.add(ident)
    return _digest(data)


def _check_op_fields(op: JsonObject, ident: str, added: set[str]) -> None:
    """The rules of one operation that the schema does not hold.

    Raises:
        RecordBad: ``op:<id>:reason`` (closed with no reason), ``op:<id>:forbidden_file``,
            ``op:<id>:path``, ``op:<id>:ki_duplicate`` or ``op:<id>:proof``.
    """
    kind = _text(op, "kind")
    if (
        kind == "meu-status"
        and _text(op, "status") == "closed"
        and not _text(op, "reason")
    ):
        raise RecordBad(f"op:{ident}:reason", "a closed status needs a reason")
    grouping = _text(op, "grouping")
    if grouping:
        if grouping in FORBIDDEN_FILES:
            raise RecordBad(
                f"op:{ident}:forbidden_file", f"no operation writes {grouping}"
            )
        if not grouping.startswith(GROUPING_DIR) or not lanes._safe_repo_path(grouping):
            raise RecordBad(f"op:{ident}:path", f"{grouping} is not a grouping file")
    if kind == "ki-add":
        ki = _text(op, "ki")
        if ki in added:
            raise RecordBad(f"op:{ident}:ki_duplicate", f"{ki} is added twice")
        added.add(ki)
    if kind == "ki-close":
        proof = _text(op, "proof")
        if ".." in proof.split("::", 1)[0].split("/"):
            raise RecordBad(
                f"op:{ident}:proof", f"the proof {proof} leaves the repository"
            )


def _digest(data: Mapping[str, object]) -> str:
    """The sha256 of the authored part: every key but ``derived``, canonical JSON."""
    authored = {key: value for key, value in data.items() if key != "derived"}
    text = json.dumps(
        authored, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check_location(record: Record) -> None:
    """The record lives in the folder of the plan it names.

    Raises:
        RecordBad: ``plan`` (another path).
    """
    want = f"{PLANS_DIR}/{record.plan}/{RECORD_NAME}"
    if record.rel != want:
        raise RecordBad(
            "plan", f"the record of plan {record.plan} is {want}, not {record.rel}"
        )


# ---------------------------------------------------------------------------
# Git and the store
# ---------------------------------------------------------------------------


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    """Run git in ``root`` with the cleaned lane environment.

    Raises:
        RecordBad: ``git`` (git cannot start).
    """
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=lanes._git_env(),
            timeout=TOOL_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RecordBad("git", f"git {' '.join(args)}: {exc}") from None


def _git_line(root: Path, *args: str) -> str:
    """The first output line of a git command that must succeed.

    Raises:
        RecordBad: ``repo`` (git exits nonzero).
    """
    proc = _git(root, *args)
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", "replace").strip()
        raise RecordBad("repo", f"git {' '.join(args)} in {root}: {message}")
    return proc.stdout.decode("utf-8", "replace").strip()


def _repo_root(start: Path) -> Path:
    """The top of the repository that holds ``start``.

    Raises:
        RecordBad: ``repo`` (``start`` is not in a git working tree).
    """
    return Path(_git_line(start, "rev-parse", "--show-toplevel")).resolve()


def _default_store(root: Path) -> Path:
    """``<git common dir of root>/{{PROJECT_NAME}}-results``."""
    common = Path(_git_line(root, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = root / common
    return common.resolve() / lanes.RESULT_LEDGER_FOLDER


@dataclass
class RunReviews:
    """The worker reviews of one run: the ones no void cancels, in order, and the count.

    ``voids`` holds the worker void events of the run, which can also cancel a review
    of another run of the same lineage (R2-F1, ``_void_later``).
    """

    run: str
    live: list[JsonObject] = field(default_factory=list)
    count: int = 0
    voids: list[JsonObject] = field(default_factory=list)


def _events(path: Path) -> list[JsonObject]:
    """The JSON events of one event file.

    Raises:
        RecordBad: ``store`` (the file cannot be read or a line is not an object).
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise RecordBad("store", f"cannot read {path}: {exc}") from None
    events: list[JsonObject] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            event: object = json.loads(line)
        except ValueError as exc:
            raise RecordBad("store", f"{path}:{number}: {exc}") from None
        if not isinstance(event, dict):
            raise RecordBad("store", f"{path}:{number} is not a JSON object")
        events.append(event)
    return events


def _run_reviews(store: Path, run: str) -> RunReviews:
    """The worker reviews of ``run`` (``<store>/<run>/events.jsonl``).

    A later ``void`` event of kind ``worker`` cancels every earlier worker review
    whose key it names. A run with no event file has no review.

    Raises:
        RecordBad: ``store`` (an unreadable event file).
    """
    found = RunReviews(run=run)
    path = store / run / EVENTS_NAME
    if not path.is_file():
        return found
    for event in _events(path):
        if event.get("kind") != WORKER_KIND:
            continue
        if event.get("event") == REVIEW_EVENT:
            found.count += 1
            found.live.append(event)
        elif event.get("event") == VOID_EVENT:
            voided = event.get("voided")
            found.voids.append(event)
            found.live = [
                review for review in found.live if review.get("key") != voided
            ]
    return found


def _event_moment(value: object) -> datetime | None:
    """The UTC time of an event ``recorded`` field; None when it is not a time.

    A time without a zone is read as UTC (as ``result_snapshot.py`` reads it).
    """
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _void_later(void: Mapping[str, object], review: Mapping[str, object]) -> bool:
    """R2-F1: True when a void of another run was recorded after the review.

    The ``recorded`` times compare as UTC times; when one of them is not a time, the
    texts compare (the rule of ``result_snapshot.py`` ``_void_after``).
    """
    void_time = _event_moment(void.get("recorded"))
    review_time = _event_moment(review.get("recorded"))
    if void_time is not None and review_time is not None:
        return void_time > review_time
    return str(void.get("recorded")) > str(review.get("recorded"))


def _read_store_object(path: Path) -> JsonObject | None:
    """The JSON object of a store file; None when the file does not exist.

    Raises:
        RecordBad: ``store`` (the file cannot be read or is not a JSON object).
    """
    if not path.is_file():
        return None
    try:
        data: object = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise RecordBad("store", f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict):
        raise RecordBad("store", f"{path} is not a JSON object")
    return data


def _ledger_of(store: Path, run: str) -> JsonObject | None:
    """The result ledger ``<store>/<run>.json`` of ``run``; None when there is none.

    The keys are read as ``lanes.py`` ``_replay_ledger`` reads them (run, base,
    commit, session); an entry whose ``run`` is not ``run`` is not its ledger.

    Raises:
        RecordBad: ``store`` (the file cannot be read or is not a JSON object).
    """
    ledger = _read_store_object(store / f"{run}.json")
    if ledger is None or ledger.get("run") != run:
        return None
    return ledger


def _store_ledgers(store: Path) -> list[tuple[str, JsonObject]]:
    """Each (run, ledger) of the store, sorted by run; an absent store has none.

    A file at the top of the store that is not the ledger of its run name is not
    read as one.

    Raises:
        RecordBad: ``store`` (the store or a ledger file cannot be read).
    """
    if not store.is_dir():
        return []
    try:
        paths = sorted(store.glob("*.json"))
    except OSError as exc:
        raise RecordBad("store", f"cannot list {store}: {exc}") from None
    found: list[tuple[str, JsonObject]] = []
    for path in paths:
        if not lanes.REPLAY_RUN_RE.fullmatch(path.stem):
            continue
        ledger = _ledger_of(store, path.stem)
        if ledger is not None:
            found.append((path.stem, ledger))
    return found


def _session_runs(store: Path, session: str) -> list[str]:
    """R2-F1: the runs of the store whose ledger names ``session``, sorted.

    These runs are the lineage of a record of ``session``: the run of the reviewed
    snapshot W, the run of the final snapshot S and any other snapshot of it.

    Raises:
        RecordBad: ``store`` (the store or a ledger file cannot be read).
    """
    return [
        run for run, ledger in _store_ledgers(store) if ledger.get("session") == session
    ]


@dataclass(frozen=True)
class Reconcile:
    """R2-F2: the reconcile record of a reconciler run (the fields this tool reads)."""

    run: str
    base: str
    sides: tuple[str, str]
    sessions: tuple[str, str]


def _reconcile_of(store: Path, run: str) -> Reconcile | None:
    """R2-F2: the ``reconcile.json`` of ``run`` when it is a reconciler's record.

    The record counts only with role ``reconciler``, its own run name, a text base
    and two side runs and two sessions; any other file (or none) gives None.

    Raises:
        RecordBad: ``store`` (the file cannot be read or is not a JSON object).
    """
    body = _read_store_object(store / run / RECONCILE_NAME)
    if body is None or body.get("role") != RECONCILER_ROLE or body.get("run") != run:
        return None
    base, sides, sessions = body.get("base"), body.get("sides"), body.get("sessions")
    if not isinstance(base, str) or not isinstance(sides, list):
        return None
    if not isinstance(sessions, list) or len(sides) != 2 or len(sessions) != 2:
        return None
    side_one, side_two = sides
    session_one, session_two = sessions
    named = (side_one, side_two, session_one, session_two)
    if not all(isinstance(value, str) for value in named):
        return None
    return Reconcile(
        run=run,
        base=base,
        sides=(str(side_one), str(side_two)),
        sessions=(str(session_one), str(session_two)),
    )


def _apply_lineage(record: Record, store: Path, run: str) -> list[str]:
    """R2-F1/R2-F2: the lineage runs of the record when ``run`` belongs to it.

    ``run`` belongs to the record's lineage when its ledger names the record session,
    or when it is a reconciler run whose ``reconcile.json`` names that session. The
    lineage is then every run of the record session (``_session_runs``).

    Raises:
        RecordBad: ``run`` (``run`` is of another session or has no ledger) or
            ``store``.
    """
    session = _text(record.data, "session")
    ledger = _ledger_of(store, run)
    if ledger is None:
        raise RecordBad("run", f"{run} has no result ledger in {store}")
    if ledger.get("session") != session:
        reconcile = _reconcile_of(store, run)
        if reconcile is None or session not in reconcile.sessions:
            raise RecordBad(
                "run",
                f"{run} is not a run of session {session} nor a reconcile of it",
            )
    return _session_runs(store, session)


def _verdict_of(event: Mapping[str, object]) -> JsonObject:
    """The ``verdict`` object of a review event, or an empty object."""
    verdict = event.get("verdict")
    return verdict if isinstance(verdict, dict) else {}


def _check_run_name(run: str) -> None:
    """A run id is one path part.

    Raises:
        RecordBad: ``run`` (another shape).
    """
    if not lanes.REPLAY_RUN_RE.fullmatch(run):
        raise RecordBad("run", f"{run!r} is not a run id")


# ---------------------------------------------------------------------------
# The derived part
# ---------------------------------------------------------------------------


def _metrics_row(record: Record, completion_date: str) -> str | None:
    """The metrics table row of the record (``docs/execution/metrics.md``), or None.

    An empty ``metrics`` object gives no row. ``meus`` defaults to the MEUs of the
    ``meu-status`` operations; a missing cell is ``—``; a pipe is escaped.
    """
    metrics = record.data.get("metrics")
    if not isinstance(metrics, dict) or not metrics:
        return None
    meus = _text(metrics, "meus")
    if not meus:
        named = [
            _text(op, "meu")
            for op in record.operations
            if _text(op, "kind") == "meu-status"
        ]
        meus = ", ".join(dict.fromkeys(named))
    cells = [completion_date, meus or EMPTY_CELL]
    cells += [_text(metrics, key) or EMPTY_CELL for key in METRIC_KEYS]
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


def _verify_derived(record: Record, digest: str, store: Path, run: str | None) -> None:
    """The derived part is what ``fill`` writes from the store for this record.

    The keys and types follow the schema; ``hashes.authored`` is the digest; the
    metrics row is the one the record gives; a live worker review of the record's
    lineage has the key ``record`` equal to the digest, verdict ``approved`` and the
    verdict path and sha256 of ``worker_verdict``; ``worker_rounds`` is the count of
    that run's worker reviews. R1-F13: the ``fills.jsonl`` of that run holds the fill
    of the digest, ``completion_date`` and verdict sha256, so an edited
    ``completion_date`` does not check.

    R2-F1: the lineage is every run whose ledger names the record session (the review
    of W and the fill sit in R1, ``apply`` gets the final run R2). With ``run`` (apply)
    that run must belong to the lineage (``_apply_lineage``). A worker void of another
    lineage run that is recorded after a review cancels it, as in
    ``result_snapshot.py`` ``_live_reviews``.

    Raises:
        RecordBad: ``authored_derived`` (any mismatch), ``run`` (the apply run is not
            of the lineage) or ``store``.
    """
    derived = record.derived
    if derived is None:
        raise RecordBad("authored_derived", "the record has no derived part")
    schema = _schema()
    sub = {
        "$schema": schema.get("$schema"),
        "$defs": schema.get("$defs"),
        "$ref": "#/$defs/derived",
    }
    errors = _schema_errors(sub, derived)
    if errors:
        raise RecordBad("authored_derived", errors[0].message[:300])
    hashes = derived.get("hashes")
    verdict = derived.get("worker_verdict")
    if not isinstance(hashes, dict) or not isinstance(verdict, dict):
        raise RecordBad("authored_derived", "hashes or worker_verdict is not an object")
    if hashes.get("authored") != digest:
        raise RecordBad(
            "authored_derived", "hashes.authored is not the digest of the record"
        )
    if hashes.get("verdict") != verdict.get("sha256"):
        raise RecordBad("authored_derived", "hashes.verdict is not the verdict sha256")
    completion = _text(derived, "completion_date")
    if derived.get("metrics_row") != _metrics_row(record, completion):
        raise RecordBad("authored_derived", "metrics_row is not the row of the metrics")
    session = _text(record.data, "session")
    if run is None:
        runs = _session_runs(store, session)
    else:
        runs = _apply_lineage(record, store, run)
    lineage = [_run_reviews(store, name) for name in runs]
    for reviews in lineage:
        name = reviews.run
        for review in reviews.live:
            given = _verdict_of(review)
            voided = any(
                void.get("voided") == review.get("key") and _void_later(void, review)
                for other in lineage
                if other.run != name
                for void in other.voids
            )
            if (
                not voided
                and _record_key(review) == digest
                and given.get("verdict") == APPROVED
                and given.get("path") == verdict.get("path")
                and given.get("sha256") == verdict.get("sha256")
            ):
                if derived.get("worker_rounds") != reviews.count:
                    raise RecordBad(
                        "authored_derived",
                        f"worker_rounds is not the {reviews.count} worker reviews of {name}",
                    )
                if _filled_entry(
                    store, name, digest, completion, verdict.get("sha256")
                ):
                    return
    raise RecordBad(
        "authored_derived",
        f"no approved worker review in {store} holds this record with a fill of its "
        f"completion_date {completion} in {FILLS_NAME}",
    )


def _record_key(review: Mapping[str, object]) -> object:
    """R1-F1: the ``record`` digest of a review key; None for another key shape.

    A worker review key is ``{"tree": <W tree>, "record": <digest>}``; a reader of the
    record digest does not need the other key fields.
    """
    key = review.get("key")
    return key.get("record") if isinstance(key, dict) else None


def _fills_path(store: Path, run: str) -> Path:
    """R1-F13: the ``fills.jsonl`` of ``run`` in the store."""
    return store / run / FILLS_NAME


def _filled_entry(
    store: Path, run: str, digest: str, completion: str, verdict_sha: object
) -> bool:
    """R1-F13: True when the fills of ``run`` hold this digest, date and verdict sha256.

    A missing ``fills.jsonl`` holds no fill.

    Raises:
        RecordBad: ``store`` (the file cannot be read, or a line is not a JSON object).
    """
    path = _fills_path(store, run)
    if not path.exists():
        return False
    try:
        lines = path.read_bytes().decode("utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise RecordBad("store", f"cannot read {path}: {exc}") from None
    for number, line in enumerate(lines, start=1):
        try:
            entry: object = json.loads(line)
        except ValueError as exc:
            raise RecordBad("store", f"{path} line {number}: {exc}") from None
        if not isinstance(entry, dict):
            raise RecordBad("store", f"{path} line {number} is not a JSON object")
        if (
            entry.get("digest") == digest
            and entry.get("completion_date") == completion
            and entry.get("verdict_sha256") == verdict_sha
        ):
            return True
    return False


def _append_fill(store: Path, run: str, derived: Mapping[str, object]) -> None:
    """R1-F13: append the fill of ``derived`` to the ``fills.jsonl`` of ``run``.

    One LF-ended JSON object per line: ``digest``, ``completion_date``,
    ``verdict_sha256`` and ``recorded`` (UTC). The file is only appended to.

    Raises:
        RecordBad: ``store`` (the file cannot be written).
    """
    hashes = derived.get("hashes")
    held = hashes if isinstance(hashes, dict) else {}
    entry = {
        "digest": held.get("authored"),
        "completion_date": derived.get("completion_date"),
        "verdict_sha256": held.get("verdict"),
        "recorded": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
    }
    line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    path = _fills_path(store, run)
    try:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    except OSError as exc:
        raise RecordBad("store", f"cannot append to {path}: {exc}") from None


def _fill(record: Record, digest: str, store: Path, run: str) -> JsonObject:
    """The derived part of ``record`` from the ledger and the worker reviews of ``run``.

    Raises:
        RecordBad: ``run``, ``no_ledger``, ``ledger`` (another session),
            ``no_review`` (the last live worker review is not an approval of this
            record), ``verdict`` (the verdict file does not match) or ``store``.
    """
    _check_run_name(run)
    ledger_path = store / f"{run}.json"
    if not ledger_path.is_file():
        raise RecordBad("no_ledger", f"{ledger_path} does not exist")
    try:
        ledger: object = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordBad("ledger", f"cannot read {ledger_path}: {exc}") from None
    if not isinstance(ledger, dict):
        raise RecordBad("ledger", f"{ledger_path} is not a JSON object")
    session = _text(record.data, "session")
    if ledger.get("session") not in (None, session):
        raise RecordBad("ledger", f"the ledger of {run} is not of session {session}")
    reviews = _run_reviews(store, run)
    if not reviews.live:
        raise RecordBad("no_review", f"{run} has no live worker review")
    last = reviews.live[-1]
    given = _verdict_of(last)
    if _record_key(last) != digest or given.get("verdict") != APPROVED:
        raise RecordBad(
            "no_review",
            f"the last worker review of {run} is not an approval of this record",
        )
    path_text = _text(given, "path")
    sha = _text(given, "sha256")
    try:
        raw = Path(path_text).read_bytes() if path_text else b""
    except OSError as exc:
        raise RecordBad("verdict", f"cannot read {path_text}: {exc}") from None
    if not path_text or hashlib.sha256(raw).hexdigest() != sha:
        raise RecordBad(
            "verdict", f"the verdict file {path_text} does not have sha256 {sha}"
        )
    try:
        content: object = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RecordBad("verdict", f"{path_text}: {exc}") from None
    if not isinstance(content, dict) or content.get("verdict") != APPROVED:
        raise RecordBad("verdict", f"{path_text} is not an approved verdict")
    completion = date.today().isoformat()
    return {
        "completion_date": completion,
        "worker_rounds": reviews.count,
        "worker_verdict": {"path": path_text, "sha256": sha},
        "metrics_row": _metrics_row(record, completion),
        "hashes": {"authored": digest, "verdict": sha},
    }


# ---------------------------------------------------------------------------
# The state layer: every operation against the files it edits
# ---------------------------------------------------------------------------


def _yaml_mapping(root: Path, rel: str, op: str) -> JsonObject:
    """The YAML mapping of ``root/rel``.

    Raises:
        StateProblem: ``<op>:no_file`` (absent or unreadable, or not a mapping).
    """
    path = lanes._repo_file(root, rel)
    if path is None:
        raise StateProblem(op, "no_file", f"{rel} is not a file")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StateProblem(op, "no_file", f"cannot read {rel}: {exc}") from None
    return _yaml_text(text, rel, op)


def _yaml_text(text: str, rel: str, op: str) -> JsonObject:
    """The YAML mapping of the text ``text`` of the file ``rel`` (a safe loader).

    Raises:
        StateProblem: ``<op>:no_file`` (not YAML, or not a mapping).
    """
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        data: object = yaml.load(text, Loader=loader)  # noqa: S506 - a safe loader
    except yaml.YAMLError as exc:
        raise StateProblem(op, "no_file", f"cannot read {rel}: {exc}") from None
    if not isinstance(data, dict):
        raise StateProblem(op, "no_file", f"{rel} is not a YAML mapping")
    return data


def _records_by_id(
    data: Mapping[str, object], list_key: str, id_key: str
) -> dict[str, JsonObject]:
    """The objects of ``data[list_key]`` by their ``id_key``."""
    items = data.get(list_key)
    out: dict[str, JsonObject] = {}
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get(id_key), str):
            out[str(item[id_key])] = item
    return out


@dataclass(frozen=True)
class Table:
    """A ``Session`` table of a grouping file: its header columns and body rows."""

    columns: dict[str, int]
    rows: dict[str, int]


def _session_table(lines: Sequence[str]) -> Table | None:
    """The first table whose header starts with ``Session`` and has a ``Status`` column.

    ``rows`` maps the session id of each body row to its line index; a session that
    repeats maps to -1.
    """
    for index, line in enumerate(lines[:-1]):
        if not line.lstrip().startswith("|"):
            continue
        cells = lanes._cells(line)
        if not cells or cells[0] != "Session" or "Status" not in cells:
            continue
        if not lanes._SEPARATOR_RE.fullmatch(lines[index + 1].strip()):
            continue
        columns = {name: position for position, name in enumerate(cells)}
        rows: dict[str, int] = {}
        for body in range(index + 2, len(lines)):
            if not lines[body].lstrip().startswith("|"):
                break
            session = lanes._cells(lines[body])[0] if lanes._cells(lines[body]) else ""
            rows[session] = -1 if session in rows else body
        return Table(columns=columns, rows=rows)
    return None


def _join_cells(cells: Sequence[str]) -> str:
    """One Markdown table row of ``cells``."""
    return "| " + " | ".join(cells) + " |"


class GroupingText:
    """The text of one grouping file, edited in memory one operation at a time."""

    def __init__(self, rel: str, text: str) -> None:
        """Hold ``text`` and keep its newline style."""
        self.rel = rel
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.trailing = text.endswith(("\n", "\r"))
        self.lines = text.splitlines()

    def text(self) -> str:
        """The edited text, with the newline style and the last newline kept."""
        body = self.newline.join(self.lines)
        return body + self.newline if self.trailing else body

    def _row(
        self, op: str, session: str, needed: Sequence[str]
    ) -> tuple[Table, int, list[str]]:
        """The table, the line index and the cells of the row of ``session``.

        Raises:
            StateProblem: ``no_table`` (no table, or a needed column is missing),
                ``no_row`` (no row of ``session``) or ``ambiguous_row``.
        """
        table = _session_table(self.lines)
        if table is None or any(name not in table.columns for name in needed):
            raise StateProblem(
                op, "no_table", f"{self.rel} has no session table with {needed}"
            )
        line = table.rows.get(session)
        if line is None:
            raise StateProblem(
                op, "no_row", f"{self.rel} has no row of session {session}"
            )
        if line < 0:
            raise StateProblem(
                op, "ambiguous_row", f"{self.rel} has two rows of {session}"
            )
        cells = list(lanes._cells(self.lines[line]))
        if len(cells) < len(table.columns):
            raise StateProblem(
                op, "no_table", f"the row of {session} has too few cells"
            )
        return table, line, cells

    def tracker_row(self, op: str, session: str, plan: str, completed: str) -> None:
        """Mark the row of ``session`` done, with its plan folder and date; Notes stay."""
        table, line, cells = self._row(
            op, session, ("Status", "Plan folder", "Completed")
        )
        cells[table.columns["Status"]] = DONE_STATUS
        cells[table.columns["Plan folder"]] = f"`{PLANS_DIR}/{plan}/`"
        cells[table.columns["Completed"]] = completed
        self.lines[line] = _join_cells(cells)

    def next_marker(self, op: str, session: str) -> None:
        """Move the ``▶ NEXT`` status to the row of ``session``."""
        table, line, cells = self._row(op, session, ("Status",))
        status = table.columns["Status"]
        for session_id, other in table.rows.items():
            if other < 0 or session_id == session:
                continue
            row = list(lanes._cells(self.lines[other]))
            if status < len(row) and NEXT_MARKER in row[status]:
                row[status] = (
                    row[status].replace(NEXT_MARKER, "").strip() or PENDING_STATUS
                )
                self.lines[other] = _join_cells(row)
        cells[status] = NEXT_MARKER
        self.lines[line] = _join_cells(cells)

    def cursor(self, op: str, session: str) -> None:
        """Point the ``Global cursor`` line at ``session``.

        Raises:
            StateProblem: ``no_cursor`` (no cursor line) or the ``_row`` refusals.
        """
        self._row(op, session, ())
        text = self.newline.join(self.lines)
        if lanes._CURSOR_RE.search(text) is None:
            raise StateProblem(op, "no_cursor", f"{self.rel} has no Global cursor line")
        text = lanes._CURSOR_RE.sub(
            lambda m: m.group(1) + session + m.group(3), text, count=1
        )
        self.lines = text.split(self.newline)


@dataclass
class Plan:
    """What applying the record writes: the grouping texts and the derived values."""

    groupings: dict[str, GroupingText] = field(default_factory=dict)
    meu_ops: list[JsonObject] = field(default_factory=list)
    ki_ops: list[JsonObject] = field(default_factory=list)
    marks: list[JsonObject] = field(default_factory=list)
    metrics_row: str | None = None


def _grouping(root: Path, plan: Plan, op: str, rel: str) -> GroupingText:
    """The in-memory text of the grouping file ``rel``, read once.

    Raises:
        StateProblem: ``no_grouping`` (absent, through a link, or unreadable).
    """
    held = plan.groupings.get(rel)
    if held is not None:
        return held
    path = lanes._repo_file(root, rel)
    if path is None:
        raise StateProblem(op, "no_grouping", f"{rel} is not a file")
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StateProblem(op, "no_grouping", f"cannot read {rel}: {exc}") from None
    held = GroupingText(rel, text)
    plan.groupings[rel] = held
    return held


def _plan_state(record: Record, root: Path, completed: str) -> Plan:
    """Check every operation against the files of ``root``; the edits to make.

    The grouping edits run in memory in record order; the status and issue files
    are read once and the operations are checked against their predicted state.

    Raises:
        StateProblem: the first operation that does not fit.
    """
    plan = Plan()
    meus: dict[str, JsonObject] = {}
    issues: dict[str, JsonObject] = {}
    status_after: dict[str, str] = {}
    closed: set[str] = set()
    added: set[str] = set()
    for op in record.operations:
        ident = _text(op, "id")
        kind = _text(op, "kind")
        if kind in ("meu-status", "build-plan-mark"):
            if not meus:
                meus = _records_by_id(
                    _yaml_mapping(root, lanes.MEU_STATUS_FILE, ident), "meus", "row_key"
                )
            meu = _text(op, "meu")
            if meu not in meus:
                raise StateProblem(
                    ident, "no_meu", f"{meu} is not in {lanes.MEU_STATUS_FILE}"
                )
            if kind == "meu-status":
                status_after[meu] = _text(op, "status")
                plan.meu_ops.append(op)
            else:
                plan.marks.append(op)
        elif kind in ("tracker-row", "next-marker", "grouping-cursor"):
            text = _grouping(root, plan, ident, _text(op, "grouping"))
            session = _text(op, "session")
            if kind == "tracker-row":
                text.tracker_row(ident, session, _text(op, "plan"), completed)
            elif kind == "next-marker":
                text.next_marker(ident, session)
            else:
                text.cursor(ident, session)
        elif kind in ("ki-add", "ki-close"):
            if not issues:
                issues = _records_by_id(
                    _yaml_mapping(root, lanes.KI_YAML_FILE, ident), "issues", "id"
                )
            ki = _text(op, "ki")
            known = ki in issues or ki in added
            if kind == "ki-add":
                if known:
                    raise StateProblem(
                        ident, "ki_exists", f"{ki} is already a known issue"
                    )
                added.add(ki)
            else:
                if not known:
                    raise StateProblem(
                        ident, "ki_missing", f"{ki} is not a known issue"
                    )
                current = _text(issues.get(ki, {}), "status")
                if ki in closed or current == "resolved":
                    raise StateProblem(
                        ident, "ki_resolved", f"{ki} is already resolved"
                    )
                closed.add(ki)
            plan.ki_ops.append(op)
        else:
            raise StateProblem(ident, "kind", f"the kind {kind!r} has no state rule")
    for op in plan.marks:
        meu = _text(op, "meu")
        final = status_after.get(meu) or _text(meus[meu], "status")
        want = STATUS_ICONS.get(final, "")
        if _text(op, "mark") != want:
            raise StateProblem(
                _text(op, "id"),
                "mark",
                f"{meu} ends {final}, whose mark is {want or 'none'}",
            )
    plan.metrics_row = _metrics_row(record, completed)
    if plan.metrics_row is not None:
        _metrics_lines(root, plan.metrics_row)
    return plan


def _metrics_lines(root: Path, row: str) -> tuple[Path, list[str], int, str]:
    """The metrics file, its lines, the index the row goes after, and its newline.

    Raises:
        StateProblem: ``metrics:no_metrics`` (no file or no table) or
            ``metrics:columns`` (the row has another column count).
    """
    path = lanes._repo_file(root, lanes.METRICS_FILE)
    if path is None:
        raise StateProblem(
            "metrics", "no_metrics", f"{lanes.METRICS_FILE} is not a file"
        )
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StateProblem(
            "metrics", "no_metrics", f"cannot read {path}: {exc}"
        ) from None
    lines = text.splitlines()
    anchor = lanes._metrics_anchor(lines)
    if anchor is None:
        raise StateProblem(
            "metrics", "no_metrics", f"{lanes.METRICS_FILE} has no metrics table"
        )
    if lanes._cell_count(row) != anchor[1]:
        raise StateProblem(
            "metrics", "columns", f"the row does not have {anchor[1]} cells"
        )
    return path, lines, anchor[0], "\r\n" if "\r\n" in text else "\n"


# ---------------------------------------------------------------------------
# Apply: the writes, with every touched file put back on a failure
# ---------------------------------------------------------------------------


def _run_tool(root: Path, op: str, tool: str, *args: str) -> None:
    """Run the candidate's own ``tools/<tool>`` in the candidate (it edits the candidate).

    Raises:
        ApplyFailed: ``<op>:tool`` (the tool cannot start, times out, or exits nonzero).
    """
    env = dict(lanes._git_env(), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    command = [sys.executable, str(root / "tools" / tool), *args]
    try:
        proc = subprocess.run(
            command,
            cwd=str(root),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            env=env,
            timeout=TOOL_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApplyFailed(op, "tool", f"cannot run {tool}: {exc}") from None
    if proc.returncode != 0:
        output = (proc.stderr or proc.stdout).decode("utf-8", "replace").strip()
        raise ApplyFailed(
            op, "tool", f"{tool} {args[:2]} exited {proc.returncode}: {output[-500:]}"
        )


def _snapshot(root: Path, rels: Sequence[str]) -> dict[str, bytes | None]:
    """The bytes of each file (None for an absent file), to put back on a failure.

    Raises:
        ApplyFailed: ``backup:io`` (a file cannot be read).
    """
    saved: dict[str, bytes | None] = {}
    for rel in rels:
        path = root / rel
        try:
            saved[rel] = path.read_bytes() if path.is_file() else None
        except OSError as exc:
            raise ApplyFailed("backup", "io", f"cannot read {rel}: {exc}") from None
    return saved


def _restore(root: Path, saved: Mapping[str, bytes | None]) -> list[str]:
    """Put every saved file back; the files that could not be put back."""
    failed: list[str] = []
    for rel, data in saved.items():
        path = root / rel
        try:
            if data is None:
                path.unlink(missing_ok=True)
            elif not path.is_file() or path.read_bytes() != data:
                lanes._replace_atomically(path, data)
        except OSError as exc:
            failed.append(f"{rel} ({exc})")
    return failed


def _write_meus(root: Path, plan: Plan) -> None:
    """The ``meu-status`` operations through the candidate's ``meu_status.py``, then render.

    Raises:
        ApplyFailed: ``<op>:tool``.
    """
    for op in plan.meu_ops:
        args = ["update", _text(op, "meu"), _text(op, "status")]
        if _text(op, "reason"):
            args += ["--reason", _text(op, "reason")]
        _run_tool(root, _text(op, "id"), "meu_status.py", *args)
    if plan.meu_ops:
        _run_tool(root, _text(plan.meu_ops[-1], "id"), "meu_status.py", "render")


def _write_issues(root: Path, plan: Plan, completed: str) -> None:
    """The ``ki-add`` and ``ki-close`` operations through ``issue_triage.py``, then render.

    Raises:
        ApplyFailed: ``<op>:tool``.
    """
    files = [
        "--yaml",
        str(root / lanes.KI_YAML_FILE),
        "--md",
        str(root / lanes.KI_MD_FILE),
    ]
    for op in plan.ki_ops:
        ident = _text(op, "id")
        if _text(op, "kind") == "ki-add":
            args = [
                "add",
                "--id",
                _text(op, "ki"),
                "--title",
                _text(op, "title"),
                "--severity",
                _text(op, "severity"),
                "--component",
                _text(op, "component"),
                "--discovered",
                _text(op, "discovered") or completed,
            ]
            if _text(op, "status"):
                args += ["--add-status", _text(op, "status")]
            if _text(op, "root_cause"):
                args += ["--root-cause", _text(op, "root_cause")]
            if _text(op, "blast_radius"):
                args += ["--blast-radius", _text(op, "blast_radius")]
        else:
            resolution = f"{_text(op, 'text')} Proof: {_text(op, 'proof')}"
            args = ["resolve", _text(op, "ki"), "--resolution", resolution]
        _run_tool(root, ident, "issue_triage.py", *files, *args)
    if plan.ki_ops:
        _run_tool(
            root, _text(plan.ki_ops[-1], "id"), "issue_triage.py", *files, "render"
        )


def _write_metrics(root: Path, row: str) -> None:
    """Insert the metrics row at the top of the metrics table, once.

    Raises:
        ApplyFailed: ``metrics:<reason>``.
    """
    try:
        path, lines, after, newline = _metrics_lines(root, row)
    except StateProblem as exc:
        raise ApplyFailed(exc.op, exc.reason, exc.detail) from None
    if row in (line.strip() for line in lines):
        return
    lines.insert(after + 1, row)
    try:
        lanes._replace_atomically(path, (newline.join(lines) + newline).encode("utf-8"))
    except OSError as exc:
        raise ApplyFailed("metrics", "io", f"cannot write {path}: {exc}") from None


def _check_marks(root: Path, plan: Plan) -> None:
    """Each ``build-plan-mark`` is the BUILD_PLAN mark the status file now holds.

    Raises:
        ApplyFailed: ``<op>:mark``.
    """
    if not plan.marks:
        return
    try:
        meus = _records_by_id(
            _yaml_mapping(root, lanes.MEU_STATUS_FILE, "marks"), "meus", "row_key"
        )
    except StateProblem as exc:
        raise ApplyFailed(_text(plan.marks[0], "id"), "mark", exc.detail) from None
    for op in plan.marks:
        meu = meus.get(_text(op, "meu"), {})
        labels = meu.get("status_labels")
        label = labels.get("build_plan") if isinstance(labels, dict) else None
        if label != _text(op, "mark"):
            raise ApplyFailed(
                _text(op, "id"), "mark", f"the BUILD_PLAN mark is {label!r}"
            )


def _apply(root: Path, plan: Plan, completed: str) -> None:
    """Write every edit of ``plan`` in ``root``; on a failure put every file back.

    Raises:
        ApplyFailed: the first write that fails (the files are restored).
    """
    touched = [
        lanes.MEU_STATUS_FILE,
        MEU_REGISTRY_FILE,
        BUILD_PLAN_FILE,
        lanes.KI_YAML_FILE,
        lanes.KI_MD_FILE,
        lanes.METRICS_FILE,
        *plan.groupings,
    ]
    saved = _snapshot(root, touched)
    steps: list[Callable[[], None]] = [
        lambda: _write_groupings(root, plan),
        lambda: _write_meus(root, plan),
        lambda: _write_issues(root, plan, completed),
        lambda: _write_metrics(root, plan.metrics_row) if plan.metrics_row else None,
        lambda: _check_marks(root, plan),
    ]
    try:
        for step in steps:
            step()
    except ApplyFailed as exc:
        failed = _restore(root, saved)
        if failed:
            raise ApplyFailed(
                exc.op, exc.reason, f"{exc.detail}; NOT restored: {', '.join(failed)}"
            ) from None
        raise


def _write_groupings(root: Path, plan: Plan) -> None:
    """Write the edited grouping texts.

    Raises:
        ApplyFailed: ``grouping:io``.
    """
    for rel, held in plan.groupings.items():
        try:
            lanes._replace_atomically(root / rel, held.text().encode("utf-8"))
        except OSError as exc:
            raise ApplyFailed("grouping", "io", f"cannot write {rel}: {exc}") from None


# ---------------------------------------------------------------------------
# The applied record: the record and its outcomes in the blobs of a commit (R1-F6)
# ---------------------------------------------------------------------------

FileReader = Callable[[str], str | None]
REGULAR_MODES = (b"100644", b"100755")
RESOLVED_STATUS = "resolved"


def _check_commit(root: Path, commit: str) -> None:
    """``commit`` is the full name of a commit of the repository of ``root``.

    Raises:
        RecordBad: ``commit``.
    """
    if not lanes.REPLAY_OID_RE.fullmatch(commit):
        raise RecordBad("commit", f"{commit!r} is not a full commit name")
    proc = _git(root, "cat-file", "-e", f"{commit}^{{commit}}")
    if proc.returncode != 0:
        raise RecordBad("commit", f"{commit} is not a commit of {root}")


def _commit_blob(root: Path, commit: str, rel: str) -> bytes | None:
    """The bytes of the regular file ``rel`` of ``commit``; None when C has no such file.

    A link, a submodule or a folder at ``rel`` is no file.

    Raises:
        RecordBad: ``commit`` (git cannot read the tree or the blob).
    """
    listed = _git(root, "ls-tree", "-z", commit, "--", rel)
    if listed.returncode != 0:
        message = listed.stderr.decode("utf-8", "replace").strip()
        raise RecordBad("commit", f"git ls-tree {commit} {rel}: {message}")
    entry = listed.stdout.split(b"\0", 1)[0]
    meta, _tab, path = entry.partition(b"\t")
    parts = meta.split()
    if (
        len(parts) != 3
        or parts[0] not in REGULAR_MODES
        or parts[1] != b"blob"
        or path.decode("utf-8", "replace") != rel
    ):
        return None
    blob = _git(root, "cat-file", "blob", parts[2].decode("ascii", "replace"))
    if blob.returncode != 0:
        raise RecordBad("commit", f"git cannot read the blob of {rel} in {commit}")
    return blob.stdout


def commit_reader(root: Path, commit: str) -> FileReader:
    """A reader of the files of ``commit``: the UTF-8 text of a path, or None.

    None stands for a path that C does not hold as a regular file, or that is not
    UTF-8. The working tree is never read.
    """

    def read(rel: str) -> str | None:
        data = _commit_blob(root, commit, rel)
        if data is None:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    return read


def applied_record(root: Path, commit: str, given: str) -> tuple[Record, str]:
    """The filled record ``given`` as the blob of ``commit``, and its digest.

    The record passes the structural layer and lives in the folder of its plan.

    Raises:
        RecordBad: ``commit``, ``path``, ``missing`` (C holds no such file), ``size``,
            ``json``, a structural refusal, ``plan`` or ``not_filled``.
    """
    _check_commit(root, commit)
    rel = _repo_rel(root, given, "record")
    raw = _commit_blob(root, commit, rel)
    if raw is None:
        raise RecordBad("missing", f"{rel} is not a file of {commit}")
    record = _parse_record(root, rel, raw)
    digest = _check_structure(record)
    _check_location(record)
    if record.derived is None:
        raise RecordBad("not_filled", f"the record of {commit} has no derived part")
    return record, digest


def _read_yaml(read: FileReader, rel: str, op: str) -> JsonObject:
    """The YAML mapping of the file ``rel`` that ``read`` gives.

    Raises:
        StateProblem: ``<op>:no_file``.
    """
    text = read(rel)
    if text is None:
        raise StateProblem(op, "no_file", f"{rel} is not a file")
    return _yaml_text(text, rel, op)


def _replay_grouping(held: GroupingText, op: JsonObject, completed: str) -> None:
    """Run the grouping operation ``op`` on ``held`` again (the fixed-point check).

    Raises:
        StateProblem: the ``GroupingText`` refusals (no table, no row, no cursor).
    """
    ident = _text(op, "id")
    kind = _text(op, "kind")
    session = _text(op, "session")
    if kind == "tracker-row":
        held.tracker_row(ident, session, _text(op, "plan"), completed)
    elif kind == "next-marker":
        held.next_marker(ident, session)
    else:
        held.cursor(ident, session)


def postconditions(record: Record, read: FileReader) -> int:
    """Prove each outcome of the applied ``record`` in the files that ``read`` gives.

    No precondition applies: the files are the state after the apply (R1-F6). For
    each operation, in record order:

    * ``meu-status``: the last status that the record gives a MEU is its status.
    * ``build-plan-mark``: the mark is the ``status_labels.build_plan`` of the MEU.
    * ``ki-add``: the issue exists; it is ``resolved`` when the record also closes
      it, else it has the status of the operation, else it is not resolved.
    * ``ki-close``: the issue is ``resolved``.
    * ``tracker-row``, ``next-marker``, ``grouping-cursor``: each grouping file is at
      the fixed point of its operations; running them again with the
      ``completion_date`` of the derived part changes no byte.

    Then the metrics row of the record, when it has one, is a line of the metrics
    file. A record with no operations (and no metrics row) proves nothing and gives
    0: the terminal state of a record that changes no tracker file.

    Returns:
        The count of the operations whose outcome holds.

    Raises:
        StateProblem: ``<op>:outcome`` (an outcome does not hold), ``<op>:no_file``,
            ``<op>:no_grouping``, ``<op>:no_meu``, ``<op>:kind``, the grouping
            refusals, or ``metrics:no_metrics`` and ``metrics:outcome``.
    """
    derived = record.derived or {}
    completed = _text(derived, "completion_date")
    ops = record.operations
    last_status: dict[str, str] = {}
    for op in ops:
        if _text(op, "kind") == "meu-status":
            last_status[_text(op, "meu")] = _text(op, "id")
    closing = {_text(op, "ki") for op in ops if _text(op, "kind") == "ki-close"}
    meus: dict[str, JsonObject] | None = None
    issues: dict[str, JsonObject] | None = None
    groupings: dict[str, tuple[str, str, GroupingText]] = {}
    for op in ops:
        ident = _text(op, "id")
        kind = _text(op, "kind")
        if kind in ("meu-status", "build-plan-mark"):
            if meus is None:
                meus = _records_by_id(
                    _read_yaml(read, lanes.MEU_STATUS_FILE, ident), "meus", "row_key"
                )
            meu = _text(op, "meu")
            held = meus.get(meu)
            if held is None:
                raise StateProblem(
                    ident, "no_meu", f"{meu} is not in {lanes.MEU_STATUS_FILE}"
                )
            if kind == "meu-status":
                if last_status.get(meu) == ident and _text(held, "status") != _text(
                    op, "status"
                ):
                    raise StateProblem(
                        ident,
                        "outcome",
                        f"{meu} is {_text(held, 'status')!r}, not {_text(op, 'status')!r}",
                    )
            else:
                labels = held.get("status_labels")
                label = labels.get("build_plan") if isinstance(labels, dict) else None
                if label != _text(op, "mark"):
                    raise StateProblem(
                        ident, "outcome", f"the BUILD_PLAN mark of {meu} is {label!r}"
                    )
        elif kind in ("tracker-row", "next-marker", "grouping-cursor"):
            rel = _text(op, "grouping")
            if rel not in groupings:
                text = read(rel)
                if text is None:
                    raise StateProblem(ident, "no_grouping", f"{rel} is not a file")
                groupings[rel] = (ident, text, GroupingText(rel, text))
            _replay_grouping(groupings[rel][2], op, completed)
        elif kind in ("ki-add", "ki-close"):
            if issues is None:
                issues = _records_by_id(
                    _read_yaml(read, lanes.KI_YAML_FILE, ident), "issues", "id"
                )
            ki = _text(op, "ki")
            item = issues.get(ki)
            if item is None:
                raise StateProblem(ident, "outcome", f"{ki} is not a known issue")
            status = _text(item, "status")
            if kind == "ki-close" or ki in closing:
                good = status == RESOLVED_STATUS
            elif _text(op, "status"):
                good = status == _text(op, "status")
            else:
                good = status != RESOLVED_STATUS
            if not good:
                raise StateProblem(ident, "outcome", f"{ki} has the status {status!r}")
        else:
            raise StateProblem(ident, "kind", f"the kind {kind!r} has no outcome rule")
    for rel, (first, text, held) in groupings.items():
        if held.text() != text:
            raise StateProblem(
                first, "outcome", f"{rel} is not the result of its operations"
            )
    row = _metrics_row(record, completed)
    if row is not None:
        metrics = read(lanes.METRICS_FILE)
        if metrics is None:
            raise StateProblem(
                "metrics", "no_metrics", f"{lanes.METRICS_FILE} is not a file"
            )
        if row not in (line.strip() for line in metrics.splitlines()):
            raise StateProblem(
                "metrics", "outcome", f"{lanes.METRICS_FILE} has no row of the record"
            )
    return len(ops)


# ---------------------------------------------------------------------------
# Verbs
# ---------------------------------------------------------------------------


def _store_of(root: Path, given: str | None) -> Path:
    """The store folder: ``--store`` or the default of ``root``."""
    return Path(given).resolve() if given else _default_store(root)


def _check_task(record: Record, root: Path, given: str) -> None:
    """The task file is the ``task.md`` of the record's plan.

    Raises:
        RecordBad: ``path`` or ``task``.
    """
    rel = _repo_rel(root, given, "task")
    want = f"{PLANS_DIR}/{record.plan}/{TASK_NAME}"
    if rel != want:
        raise RecordBad("task", f"the task of plan {record.plan} is {want}, not {rel}")
    if lanes._repo_file(root, rel) is None:
        raise RecordBad("task", f"{rel} is not a file")


def _reconciled_base(
    record: Record, store: Path, base: str, snapshot: str | None
) -> bool:
    """R2-F2: True when ``snapshot`` is a reconciler run that carries the record onto P.

    A record-bearing reconcile keeps the worker base B in the record while the
    reconciler's snapshot has base P (``base``). It holds when a run of the store has
    the commit ``snapshot`` and base P, its ``reconcile.json`` has role
    ``reconciler`` and base P and names the record session, and the side run of that
    session has a ledger of that session with base B. Without ``snapshot`` it never
    holds.

    Raises:
        RecordBad: ``store`` (a ledger or a reconcile record cannot be read).
    """
    if snapshot is None:
        return False
    session = _text(record.data, "session")
    recorded = _text(record.data, "base")
    for run, ledger in _store_ledgers(store):
        if ledger.get("commit") != snapshot or ledger.get("base") != base:
            continue
        reconcile = _reconcile_of(store, run)
        if reconcile is None or reconcile.base != base:
            continue
        for side, named in zip(reconcile.sides, reconcile.sessions, strict=True):
            if named != session or not lanes.REPLAY_RUN_RE.fullmatch(side):
                continue
            held = _ledger_of(store, side)
            if (
                held is not None
                and held.get("session") == session
                and held.get("base") == recorded
            ):
                return True
    return False


def _check_base(
    record: Record,
    root: Path,
    base: str | None,
    store: Path | None = None,
    snapshot: str | None = None,
) -> None:
    """``base`` is the record's base, or the base is a commit of the repository.

    R2-F2: a ``base`` that is not the record's base checks only for a record-bearing
    reconcile (``_reconciled_base`` of ``store`` and ``snapshot``); the record base
    is not rewritten.

    Raises:
        RecordBad: ``base`` or ``store``.
    """
    recorded = _text(record.data, "base")
    if base is not None:
        if base != recorded and (
            store is None or not _reconciled_base(record, store, base, snapshot)
        ):
            raise RecordBad("base", f"the record base {recorded} is not {base}")
        return
    proc = _git(root, "cat-file", "-e", f"{recorded}^{{commit}}")
    if proc.returncode != 0:
        raise RecordBad("base", f"{recorded} is not a commit of {root}")


def _check_snapshot(record: Record, root: Path, snapshot: str | None) -> None:
    """The record file is the blob of the record path in commit ``snapshot``.

    Raises:
        RecordBad: ``snapshot``.
    """
    if snapshot is None:
        return
    if not lanes.REPLAY_OID_RE.fullmatch(snapshot):
        raise RecordBad("snapshot", f"{snapshot!r} is not a commit name")
    proc = _git(root, "cat-file", "blob", f"{snapshot}:{record.rel}")
    if proc.returncode != 0 or proc.stdout != record.raw:
        raise RecordBad("snapshot", f"{record.rel} is not the file of {snapshot}")


def cmd_check(args: argparse.Namespace) -> int:
    """``check``: the structural and state layers; ``record_ok <digest>``.

    With ``--applied --commit <C>`` (the two go together) the check is of the applied
    record in the blobs of C: ``record_applied <digest>`` (``_check_applied``).

    Raises:
        RecordBad: the first refusal (``op:<id>:<reason>`` for a state problem).
    """
    if args.applied or args.commit is not None:
        return _check_applied(args)
    root = _repo_root(Path.cwd())
    record = _load_record(root, args.record)
    digest = _check_structure(record)
    _check_location(record)
    _check_task(record, root, args.task)
    store = _store_of(root, args.store)
    _check_base(record, root, args.base, store, args.snapshot)
    _check_snapshot(record, root, args.snapshot)
    completed = date.today().isoformat()
    if record.derived is not None:
        _verify_derived(record, digest, store, None)
        completed = _text(record.derived, "completion_date")
    try:
        _plan_state(record, root, completed)
    except StateProblem as exc:
        raise RecordBad(f"op:{exc.op}:{exc.reason}", exc.detail) from None
    print(f"record_ok {digest}")
    return EXIT_OK


def _check_applied(args: argparse.Namespace) -> int:
    """``check --applied --commit <C>``: the applied record and its outcomes in C.

    The record, the task and the tracker files are the blobs of C; the working tree
    is not read. The record checks structurally, its derived part is the fill of the
    store, and each outcome holds (``postconditions``); no precondition applies.
    Prints ``record_applied <digest> operations=<n>``.

    Raises:
        RecordBad: ``commit`` (only one of the two options, or C is not a commit),
            the ``applied_record`` refusals, ``task``, ``base``, ``snapshot``,
            ``authored_derived``, ``store`` or ``op:<id>:<reason>``.
    """
    if not args.applied or not args.commit:
        raise RecordBad("commit", "--applied and --commit <C> go together")
    root = _repo_root(Path.cwd())
    record, digest = applied_record(root, args.commit, args.record)
    read = commit_reader(root, args.commit)
    task = _repo_rel(root, args.task, "task")
    want = f"{PLANS_DIR}/{record.plan}/{TASK_NAME}"
    if task != want:
        raise RecordBad("task", f"the task of plan {record.plan} is {want}, not {task}")
    if read(task) is None:
        raise RecordBad("task", f"{task} is not a file of {args.commit}")
    store = _store_of(root, args.store)
    _check_base(record, root, args.base, store, args.snapshot)
    _check_snapshot(record, root, args.snapshot)
    _verify_derived(record, digest, store, None)
    try:
        count = postconditions(record, read)
    except StateProblem as exc:
        raise RecordBad(f"op:{exc.op}:{exc.reason}", exc.detail) from None
    print(f"record_applied {digest} operations={count}")
    return EXIT_OK


def cmd_digest(args: argparse.Namespace) -> int:
    """``digest``: the sha256 of the authored part of a record that checks structurally."""
    root = _repo_root(Path.cwd())
    record = _load_record(root, args.record)
    print(_check_structure(record))
    return EXIT_OK


def cmd_fill(args: argparse.Namespace) -> int:
    """``fill``: write the derived part from the store; nothing else of the file changes.

    The fill is first appended to the run's ``fills.jsonl`` (R1-F13), which ``check``
    and ``apply`` read back.

    Raises:
        RecordBad: a structural refusal or a store refusal of ``_fill``.
    """
    root = _repo_root(Path.cwd())
    record = _load_record(root, args.record)
    digest = _check_structure(record)
    _check_location(record)
    store = _store_of(root, args.store)
    derived = _fill(record, digest, store, args.run)
    _append_fill(store, args.run, derived)
    data = dict(record.data)
    data["derived"] = derived
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    try:
        lanes._replace_atomically(root / record.rel, text.encode("utf-8"))
    except OSError as exc:
        raise RecordBad("io", f"cannot write {record.rel}: {exc}") from None
    print(f"record_filled {digest}")
    return EXIT_OK


def cmd_apply(args: argparse.Namespace) -> int:
    """``apply``: check everything in the candidate, then write every operation.

    Raises:
        RecordBad: the record does not check (``candidate``, ``not_filled``,
            ``authored_derived`` and the structural refusals).
        ApplyFailed: an operation that does not fit or cannot be written.
    """
    given = Path(args.candidate)
    if not given.is_dir():
        raise RecordBad("candidate", f"{args.candidate} is not a folder")
    root = _repo_root(given)
    if root != given.resolve():
        raise RecordBad("candidate", f"{args.candidate} is not the top of a repository")
    _check_run_name(args.run)
    record = _load_record(root, args.record)
    digest = _check_structure(record)
    _check_location(record)
    if record.derived is None:
        raise RecordBad("not_filled", "fill the record after the worker review first")
    _verify_derived(record, digest, _store_of(root, args.store), args.run)
    completed = _text(record.derived, "completion_date")
    try:
        plan = _plan_state(record, root, completed)
    except StateProblem as exc:
        raise ApplyFailed(exc.op, exc.reason, exc.detail) from None
    _apply(root, plan, completed)
    for op in record.operations:
        print(f"applied {_text(op, 'id')}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    """The argument parser of the four verbs."""
    parser = argparse.ArgumentParser(
        prog="session_result",
        description="Check, digest, fill and apply a session result record.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="Check a record (C1)")
    check.add_argument("--record", required=True)
    check.add_argument("--task", required=True)
    check.add_argument("--base")
    check.add_argument("--snapshot")
    check.add_argument("--store")
    check.add_argument(
        "--applied",
        action="store_true",
        help="Check the applied record and its outcomes in the blobs of --commit",
    )
    check.add_argument("--commit", help="The commit C of an --applied check")
    check.set_defaults(handler=cmd_check)
    digest = sub.add_parser("digest", help="Print the digest of the authored part")
    digest.add_argument("--record", required=True)
    digest.set_defaults(handler=cmd_digest)
    fill = sub.add_parser("fill", help="Write the derived part from the store")
    fill.add_argument("--record", required=True)
    fill.add_argument("--run", required=True)
    fill.add_argument("--store")
    fill.set_defaults(handler=cmd_fill)
    apply = sub.add_parser("apply", help="Apply a filled record in a candidate")
    apply.add_argument("--candidate", required=True)
    apply.add_argument("--record", required=True)
    apply.add_argument("--run", required=True)
    apply.add_argument("--store")
    apply.set_defaults(handler=cmd_apply)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one verb; print its result token and return its exit code."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    handler: Callable[[argparse.Namespace], int] = args.handler
    try:
        return handler(args)
    except RecordBad as exc:
        print(f"record_bad:{exc.reason}", flush=True)
        if exc.detail:
            print(f"  {exc.detail}", file=sys.stderr)
        return EXIT_BAD
    except ApplyFailed as exc:
        print(f"record_apply:{exc.op}:{exc.reason}", flush=True)
        if exc.detail:
            print(f"  {exc.detail}", file=sys.stderr)
        return EXIT_APPLY
    except lanes.Refusal as exc:
        print(f"record_bad:lanes:{exc.reason}", flush=True)
        if exc.detail:
            print(f"  {exc.detail}", file=sys.stderr)
        return EXIT_BAD


if __name__ == "__main__":
    sys.exit(main())
