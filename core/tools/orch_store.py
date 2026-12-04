#!/usr/bin/env python3
"""The campaign state and the decision ledger in the run store (AO3 MEU-930).

Commands, each with ``--db <store> --op <key>``::

    orch_store.py campaign-open --charter <path> --session <s> --message <uuid> [--repo <main>]
    orch_store.py campaign-close --campaign <id>
    orch_store.py session-add --campaign <id> --session <s> --kind planned|rework
        [--authority <uuid>] [--ledger-id <L-n>]
    orch_store.py session-state --campaign <id> --session <s> --state <state>
    orch_store.py job-starting --campaign <id> --session <s> --kind <kind>
    orch_store.py job-running --job <op> --run-id <id>
    orch_store.py job-end --job <op> --exit <code>
    orch_store.py ledger-add --record <json file>
    orch_store.py ledger-uphold --id <L-n> --message <uuid>
    orch_store.py ledger-overturn --id <L-n> --to <option> --message <uuid>
    orch_store.py jury-vote --ledger-id <L-n> --member <m> --vote <option> --blind true|false
    orch_store.py land-enqueue --campaign <id> --session <s> --journal-run <run>
        --journal-dir <dir>
    orch_store.py land-state --id <n> --state queued|landing|landed|parked|abandoned

The engine verbs (AO4 MEU-931), with the same two arguments::

    orch_store.py session-move --campaign <id> --session <s> --from <state> --to <state>
        [--via resume] [--repo <main> --run <land run>]
    orch_store.py job-admit --campaign <id> --session <s> --kind <kind> [--claims <json>]
    orch_store.py job-launch --job <op> --run-id <id>
    orch_store.py job-unknown --job <op>
    orch_store.py job-beat --job <op>
    orch_store.py manifest-put --job <op> --body <json>
    orch_store.py cap-issue --id <id> --job <op> --issuer <i> --base <sha> --plan-sha256 <h>
        --policy-digest <d> --authority-ref <r> --scope <json> --ops <json> --expires-at <utc>
    orch_store.py cap-revoke --id <id>
    orch_store.py cap-consume --id <id> --job <op> --plan-sha256 <h> --paths <json>
        --operation <op>
    orch_store.py lease-take --holder <h> --pid <n> --created-at <t> --boot-id <b>
    orch_store.py lease-drop --holder <h>
    orch_store.py campaign-pause --campaign <id>
    orch_store.py campaign-resume --campaign <id>
    orch_store.py note-add --campaign <id> --session <s> --kind ki|park|decision_request
        --text <text>
    orch_store.py notice-claim --key <key> --subject <text>
    orch_store.py notice-done --key <key> --state sent|failed [--error <text>]

``job-end --exit none`` records a null exit. ``job-launch``, ``job-beat``, ``manifest-put``,
the capability and lease verbs, the pause verbs and the note and notice verbs write no
``transitions`` row: they are not store events, so they start no decision session.

Two verbs only read, with ``--db <store>`` and no ``--op`` (MEU-962, ``EXEMPTION``)::

    orch_store.py exemption-show --campaign <id> --session <s> [--repo <main>]
    orch_store.py exemption-count [--campaign <id>]

``exemption-show`` prints ``exemption_ok ledger=<L-n>`` (exit 0) when the session's
``small-session`` record is not overturned, is older than its first ``job-starting`` and
holds the ``owns_sha`` of the session's ``owns`` in the charter's grouping now. Any other
answer is one ``exemption_`` line (``none``, ``overturned``, ``late`` or ``stale``) and exit
1. ``exemption-count`` prints ``small_total=<n> small_returned=<m>``; a return is an
``overturned`` record. Both open the store read only: no write, no migration.

This file is the one writer of the tables of schema 13. Each write is one function and one
verb: one ``credits_state.transact`` that checks the facts, changes the rows and, for a change
of state, appends one ``transitions`` row. ``--op`` names the write. A repeat with the same arguments prints
``op_seen <op>``, changes nothing and exits 0; other arguments, or another verb, are
``store_bad:op_conflict:<op>``. A bad argument is ``store_bad:<argument>`` and exit 2; the form
of every argument is checked before the store is opened. A store of a newer schema is
``schema_too_new`` and exit 3; a busy store exits 75. The first verb on an older store migrates
it.

``ledger-uphold`` and ``ledger-overturn`` record a message uuid as given. Only
``orch_ledger.py answer`` reads the typed record of the human.

``--now-utc`` sets the clock of a test store. The production store refuses it.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import sqlite3
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, NoReturn, cast

import psutil
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import credits_state as cs  # noqa: E402
from tools import land_journal as lj  # noqa: E402
from tools import lanes  # noqa: E402
from tools import orch_charter  # noqa: E402
from tools import run_parameters as rp  # noqa: E402

PROFILE = "cli"
OP_MAX = 120
KEY_RE = re.compile(r"[A-Za-z0-9._:-]{1,120}")
LEDGER_ID_RE = re.compile(r"L-[1-9][0-9]{0,17}")
LAND_ID_RE = re.compile(r"[1-9][0-9]{0,17}")
EXIT_CODE_RE = re.compile(r"-?[0-9]{1,10}")
# The range of a process exit code: a signed or an unsigned 32-bit value.
EXIT_CODE_MIN = -(2**31)
EXIT_CODE_MAX = 2**32 - 1

SESSION_KINDS = ("planned", "rework")
LAND_STATES = ("queued", "landing", "landed", "parked", "abandoned")

# 930-d: the keys of one record of the ledger, without the ``id`` that the store gives.
RECORD_KEYS = (
    "campaign",
    "session",
    "stage",
    "tier",
    "m_class",
    "question",
    "options",
    "chosen",
    "tldr",
    "evidence",
    "precedents",
    "research",
    "jury",
    "reversal_cost",
    "dependents",
    "commits",
    "status",
    "review_by",
    "revisit_if",
    "human_message_reference",
)
RECORD_JSON_KEYS = frozenset(
    {
        "options",
        "evidence",
        "precedents",
        "research",
        "jury",
        "dependents",
        "commits",
    }
)
RECORD_ENUMS: dict[str, tuple[str, ...]] = {
    "tier": ("A", "B", "C"),
    "m_class": tuple(f"M-{number}" for number in range(1, 15)),
    "reversal_cost": ("low", "medium", "high"),
    "status": ("auto", "provisional", "upheld", "overturned", "superseded"),
}
RECORD_TEXT_KEYS = frozenset(
    {"campaign", "session", "stage", "question", "chosen", "tldr"}
)
RECORD_LIST_KEYS = frozenset({"evidence", "precedents", "dependents", "commits"})
JURY_KEYS = frozenset({"members", "votes", "blind"})
# An answer names an option by one word, so an option id holds no space and no comma.
OPTION_ID_RE = re.compile(r"[^\s,]+")

# ``SMALL_RECORD`` (MEU-962): the ledger stage and choice of a small-session record, the
# evidence item that holds its ``owns_sha``, and the status that ends the exemption.
SMALL_STAGE = "small-session"
SMALL_CHOICE = "small"
OWNS_SHA_PREFIX = "owns_sha="
OVERTURNED = "overturned"

# AO4 MEU-931 ``MOVES``: the stages of a session, the side states and the moves between them.
STAGES = (
    "queued",
    "planning",
    "plan_review",
    "plan_approved",
    "refresh",
    "executing",
    "exec_review",
    "closeout",
    "landed",
    "done",
)
SIDE_STATES = ("parked_decision", "parked_human", "parked_quota", "failed", "blocked")
PARKED_STATES = SIDE_STATES[:3]
# Each stage before ``landed`` may move to each side state.
ACTIVE_STAGES = STAGES[:8]
FORWARD_MOVES = frozenset(
    {
        ("queued", "planning"),
        ("planning", "plan_review"),
        ("plan_review", "plan_approved"),
        ("plan_approved", "executing"),
        ("plan_approved", "refresh"),
        ("refresh", "executing"),
        ("executing", "exec_review"),
        ("exec_review", "closeout"),
        ("closeout", "landed"),
        ("landed", "done"),
        ("plan_review", "planning"),
        ("exec_review", "executing"),
    }
)
# The state of a session that ``session-add`` writes; it moves to ``queued`` only.
NEW_STATE = "pending"
RESUME = "resume"
# ``ADMIT``: the stages that start a job, the job states that hold a slot, the retry cap.
JOB_STAGES = ("queued", "planning", "plan_approved", "refresh", "executing")
JOB_KINDS = ("plan", "exec", "refresh")
CAP_OPS = ("land", "note")
LAND_MARKS = ("committed", "landed")
RECOVERY_FROM = ("parked_human", "failed", "blocked")
ACTIVE_JOB_STATES = ("starting", "running", "unknown")
RETRY_CAP = 2
# ``FINAL_AUDIT``: the proofs of ``audit_done``, in the order of their refusal.
DONE_PROOFS = ("terminal_state", "verdicts", "validator", "landing_commit")
AUDIT_STEP = "audit_done"
NOTE_KINDS = ("ki", "park", "decision_request")
NOTICE_STATES = ("sent", "failed")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
PID_RE = re.compile(r"[1-9][0-9]{0,9}")


class StoreBad(Exception):
    """A refused argument or fact; ``reason`` is the whole output line (exit 2)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


class ArgumentBad(Exception):
    """A command line that argparse refuses; ``name`` is the argument, with underscores."""

    def __init__(self, name: str, detail: str) -> None:
        super().__init__(detail)
        self.name = name


class RecordBad(Exception):
    """A record of the ledger whose ``key`` is missing, unknown or has a bad value."""

    def __init__(self, key: str, detail: str) -> None:
        super().__init__(detail)
        self.key = key


@dataclass(frozen=True)
class Call:
    """The store, the operation key and the test clock of one write."""

    db: str
    op: str
    now_utc: str | None = None


@dataclass(frozen=True)
class Ruling:
    """One clause of an answer: an id range, and the option of an overturn (else None)."""

    clause: str
    first: int
    last: int
    option: str | None


# --- output ---------------------------------------------------------------------


def log(level: str, event: str, **fields: object) -> None:
    """Write one JSON line to stderr."""
    sys.stderr.write(
        json.dumps(
            {"level": level, "event": event, **fields}, sort_keys=True, default=str
        )
        + "\n"
    )


def one_line(text: str) -> str:
    """``text`` with each control or other unprintable character escaped."""
    return "".join(
        char
        if char.isprintable()
        else char.encode("unicode_escape", errors="surrogatepass").decode("ascii")
        for char in text
    )


def emit(line: str) -> None:
    """Write one line to stdout; a character that the console cannot show is escaped."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    text = one_line(line).encode(encoding, errors="backslashreplace").decode(encoding)
    sys.stdout.write(text + "\n")


# --- the form of the arguments ----------------------------------------------------


def _is_text(value: object) -> bool:
    """True for a string that is not blank and that UTF-8 can hold."""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _text(name: str, value: str) -> str:
    """A text argument: one line, not blank."""
    if not _is_text(value) or len(value.splitlines()) != 1:
        raise StoreBad(f"store_bad:{name}", "not one line of text")
    return value


def _match(name: str, pattern: re.Pattern[str], value: str) -> str:
    """An argument that a pattern holds as a whole."""
    if pattern.fullmatch(value) is None:
        raise StoreBad(f"store_bad:{name}", f"not {pattern.pattern}")
    return value


def _choice(name: str, allowed: Sequence[str], value: str) -> str:
    """An argument that is one of ``allowed``."""
    if value not in allowed:
        raise StoreBad(f"store_bad:{name}", f"not one of {', '.join(allowed)}")
    return value


def _check_op(op: str) -> None:
    """The operation key; a refusal logs the limit and the length that it saw."""
    if KEY_RE.fullmatch(op) is None:
        log(
            "warning",
            "op_refused",
            limit_name="op_length",
            configured_value=OP_MAX,
            observed_value=len(op),
            window="one call",
        )
        raise StoreBad("store_bad:op", f"not {KEY_RE.pattern}")


def _clock(call: Call) -> datetime:
    """The time of the call; a production store refuses a test clock."""
    if call.now_utc is None:
        return cs.production_clock()
    if cs.is_production_db(Path(call.db)):
        raise StoreBad("store_bad:now_utc", "the production store takes no test clock")
    try:
        return cs.parse_utc(call.now_utc)
    except ValueError as exc:
        raise StoreBad("store_bad:now_utc", str(exc)) from exc


def clock_of(db: str, now_utc: str | None) -> datetime:
    """The store clock for a read of ``db``."""
    return _clock(Call(db, "read", now_utc))


# --- a record of the ledger -----------------------------------------------------


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """A JSON object; a key that is there twice is refused."""
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a JSON object has one key twice")
    return found


def _constant(text: str) -> NoReturn:
    """Refuse ``NaN`` and the infinities, which are not JSON."""
    raise ValueError(f"{text} is not JSON")


def load_record(path: Path) -> dict[str, Any]:
    """The record of a JSON file, in the key order of 930-d.

    Raises:
        RecordBad: ``record`` for a file that cannot be read or is not one JSON object,
            else the first bad key.
    """
    try:
        data = json.loads(
            path.read_bytes().decode("utf-8"),
            object_pairs_hook=_object,
            parse_constant=_constant,
        )
    except (OSError, ValueError, RecursionError) as exc:
        raise RecordBad("record", str(exc)) from exc
    return check_record(data)


def check_record(data: object) -> dict[str, Any]:
    """The record ``data`` with exactly the keys of 930-d and a good value for each.

    An unknown key is reported first, then a missing key, then a bad value.

    Raises:
        RecordBad: the key that is refused, or ``record`` for a value that is no object.
    """
    if not isinstance(data, dict):
        raise RecordBad("record", "not a JSON object")
    record = cast("dict[str, Any]", data)
    for key in record:
        if key not in RECORD_KEYS:
            raise RecordBad(key, "not a key of a record")
    for key in RECORD_KEYS:
        if key not in record:
            raise RecordBad(key, "missing")
    for key in RECORD_KEYS:
        fault = _value_fault(key, record)
        if fault is not None:
            raise RecordBad(key, fault)
    return {key: record[key] for key in RECORD_KEYS}


def _value_fault(key: str, record: Mapping[str, Any]) -> str | None:
    """Why the value of ``key`` is bad, or None."""
    value = record[key]
    if key in RECORD_ENUMS:
        allowed = RECORD_ENUMS[key]
        if not isinstance(value, str) or value not in allowed:
            return f"not one of {', '.join(allowed)}"
    elif key in RECORD_TEXT_KEYS:
        if not _is_text(value):
            return "not a text"
        if key == "chosen" and value not in option_ids(record["options"]):
            return "not an option id"
    elif key in RECORD_JSON_KEYS:
        return _json_fault(key, value)
    elif key == "review_by":
        return None if value is None else _date_fault(value)
    elif key == "revisit_if":
        return None if value is None or _is_text(value) else "not a text or null"
    elif key == "human_message_reference" and value is not None:
        if not isinstance(value, str) or rp.UUID_RE.fullmatch(value) is None:
            return "not a message uuid or null"
    return None


def _json_fault(key: str, value: object) -> str | None:
    """Why the list or object of ``key`` is bad, or None."""
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except (UnicodeEncodeError, RecursionError) as exc:
        return str(exc)
    if key == "options":
        return _options_fault(value)
    if key in RECORD_LIST_KEYS:
        return None if isinstance(value, list) else "not a list"
    if not isinstance(value, dict):
        return "not an object"
    if key == "jury":
        jury = cast("dict[str, Any]", value)
        if set(jury) != JURY_KEYS:
            return f"not the keys {', '.join(sorted(JURY_KEYS))}"
        if not isinstance(jury["blind"], bool):
            return "blind is not a boolean"
    return None


def _options_fault(value: object) -> str | None:
    """Why the options are not an ordered list of one or more ``{id, text}``, or None."""
    if not isinstance(value, list) or not value:
        return "not a list of options"
    ids: list[str] = []
    for item in cast("list[object]", value):
        if not isinstance(item, dict):
            return "an option is not an object"
        option = cast("dict[str, object]", item)
        name, text = option.get("id"), option.get("text")
        if set(option) != {"id", "text"} or not _is_text(text):
            return "an option is not {id, text}"
        if not isinstance(name, str) or OPTION_ID_RE.fullmatch(name) is None:
            return "an option id is not one word"
        ids.append(name)
    return None if len(set(ids)) == len(ids) else "two options have one id"


def _date_fault(value: object) -> str | None:
    """Why the value is not a ``YYYY-MM-DD`` day, or None."""
    if not isinstance(value, str) or rp.DAY_RE.fullmatch(value) is None:
        return "not a YYYY-MM-DD day or null"
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        return str(exc)
    return None


def option_ids(options: object) -> list[str]:
    """The ids of the options of a record that ``_options_fault`` accepted."""
    if not isinstance(options, list):
        return []
    return [
        str(cast("dict[str, object]", option)["id"])
        for option in cast("list[object]", options)
        if isinstance(option, dict) and "id" in option
    ]


# --- one write --------------------------------------------------------------------


def _digest(verb: str, arguments: Mapping[str, object]) -> str:
    """The digest that tells a repeat of one write from another write."""
    text = json.dumps([verb, dict(arguments)], sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _seen(con: sqlite3.Connection, call: Call, digest: str) -> str | None:
    """``op_seen <op>`` for a repeat, None for a new operation key.

    Raises:
        StoreBad: ``store_bad:op_conflict:<op>`` when the key is of another write.
    """
    row = con.execute("SELECT digest FROM orch_ops WHERE op = ?", (call.op,)).fetchone()
    if row is None:
        return None
    if row["digest"] != digest:
        raise StoreBad(f"store_bad:op_conflict:{call.op}", "another write has this op")
    return f"op_seen {call.op}"


def _check_local(db: str) -> None:
    """Refuse a store that is not on a local volume."""
    reason = cs.store_not_local_reason(db)
    if reason is not None:
        raise cs.Refusal("store_not_local", reason)


def _check_not_newer(con: sqlite3.Connection) -> int:
    """The schema version of the store; a newer one than this code is refused."""
    version = cs.user_version(con)
    if version > cs.SCHEMA_VERSION:
        raise cs.Refusal(
            "schema_too_new",
            f"the store has schema {version}, this code has {cs.SCHEMA_VERSION}",
        )
    return version


@contextlib.contextmanager
def open_read(db: str) -> Iterator[sqlite3.Connection]:
    """The store, read only: no migration and no new file.

    Raises:
        Refusal: ``store_not_local``, ``store_unavailable``, ``schema_too_new`` or
            ``schema_too_old``.
    """
    _check_local(db)
    if not Path(db).is_file():
        raise cs.Refusal("store_unavailable", f"no store {db}")
    con = cs.open_store_read_only(db, cs.busy_timeout_ms(PROFILE))
    try:
        version = _check_not_newer(con)
        if version < cs.SCHEMA_VERSION:
            raise cs.Refusal(
                "schema_too_old",
                f"the store has schema {version}; a write verb migrates it",
            )
        yield con
    finally:
        con.close()


def _write(
    call: Call,
    verb: str,
    arguments: Mapping[str, object],
    body: Callable[[cs.Tx], str],
    *,
    quiet: bool = False,
) -> str:
    """Run ``body`` as the one transaction of ``verb``, once for each operation key.

    ``body`` returns the output line. The operation key is checked in the transaction, so two
    calls at one time do not both write. ``quiet`` writes no ``store_write`` log line: the
    output of a lease verb is its one line (``LEASE``).

    Raises:
        StoreBad: A bad operation key or test clock, or a refusal of ``body``.
        Refusal: A store that is not local or is newer.
        StoreBusy: The writer lock was not free.
        sqlite3.Error: The store cannot be opened or written.
    """
    _check_op(call.op)
    now = _clock(call)
    _check_local(call.db)
    digest = _digest(verb, arguments)
    busy_ms = cs.busy_timeout_ms(PROFILE)
    path = Path(call.db)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise cs.Refusal("store_unavailable", str(exc)) from exc
    con = cs.open_store(call.db, busy_ms)
    try:
        _check_not_newer(con)
        ctx = cs.Context(
            con=con,
            db=path,
            verb=verb,
            profile=PROFILE,
            now=now,
            crash_at=None,
            busy_tries=cs.BUSY_TRIES[PROFILE],
            clock=None if call.now_utc is not None else cs.production_clock,
        )
        if cs.migrate(ctx, crash_points=False):
            log("info", "store_migrated", verb=verb, version=cs.SCHEMA_VERSION)

        def run(tx: cs.Tx) -> cs.Outcome:
            seen = _seen(tx.con, call, digest)
            if seen is not None:
                return cs.Outcome("no_change", {"line": seen})
            line = body(tx)
            tx.con.execute(
                "INSERT INTO orch_ops (op, digest, output) VALUES (?, ?, ?)",
                (call.op, digest, line),
            )
            return cs.Outcome("changed", {"line": line})

        outcome = cs.transact(ctx, run)
    finally:
        con.close()
    if not quiet:
        log("info", "store_write", verb=verb, op=call.op, result=outcome.result)
    return str(outcome.payload["line"])


def _open_campaign(tx: cs.Tx, campaign: str) -> None:
    """Refuse a campaign that is not there or not open."""
    if (
        tx.row("SELECT 1 FROM campaigns WHERE id = ? AND state = 'open'", (campaign,))
        is None
    ):
        raise StoreBad("store_bad:campaign", "no open campaign has this id")


def _session_state(tx: cs.Tx, campaign: str, session: str) -> str:
    """The state of a session of a campaign; an unknown one is refused."""
    row = tx.row(
        "SELECT state FROM campaign_sessions WHERE campaign = ? AND session = ?",
        (campaign, session),
    )
    if row is None:
        raise StoreBad("store_bad:session", "the campaign has no such session")
    return str(row["state"])


def _campaign_exists(tx: cs.Tx, campaign: str) -> None:
    """Refuse a campaign that is not there."""
    if tx.row("SELECT 1 FROM campaigns WHERE id = ?", (campaign,)) is None:
        raise StoreBad("store_bad:campaign", "no campaign has this id")


# --- the campaign and its sessions --------------------------------------------------


def _charter_path(repo: Path, charter: str) -> str:
    """The charter path, relative to the repository when it is inside it."""
    path = (repo / charter).resolve()
    try:
        return path.relative_to(repo).as_posix()
    except ValueError:
        return path.as_posix()


def _checked_charter(
    repo: Path, charter: str, session: str, message: str
) -> orch_charter.CharterLimits:
    """The limits of a charter that its check accepts.

    Raises:
        StoreBad: ``charter_bad:<reason>`` or ``charter_widens:<key>``.
    """
    try:
        return orch_charter.check(repo, repo / charter, session, message)
    except rp.Refusal as exc:
        known = exc.reason.startswith(("charter_bad:", "charter_widens:"))
        reason = exc.reason if known else f"charter_bad:{exc.reason}"
        raise StoreBad(reason, str(exc)) from exc
    except (OSError, rp.GitError) as exc:
        raise StoreBad("charter_bad:io", str(exc)) from exc


def campaign_open(
    call: Call, *, charter: str, session: str, message: str, repo: Path
) -> str:
    """Open the campaign of a charter whose typed line is verified (930-b).

    A repeat is answered before the charter check, so it stays a repeat after the charter
    expires.
    """
    _check_op(call.op)
    _clock(call)
    _text("charter", charter)
    _text("session", session)
    _text("message", message)
    try:
        repo = repo.resolve()
        charter_path = _charter_path(repo, charter)
    except (OSError, ValueError) as exc:
        raise StoreBad("store_bad:charter", str(exc)) from exc
    arguments = {
        "charter": charter_path,
        "session": session,
        "message": message,
        "repo": repo.as_posix(),
    }
    seen = _seen_before(call, _digest("campaign-open", arguments))
    if seen is not None:
        return seen
    limits = _checked_charter(repo, charter, session, message)

    def body(tx: cs.Tx) -> str:
        if tx.row("SELECT 1 FROM campaigns WHERE id = ?", (limits.id,)) is not None:
            raise StoreBad("store_bad:campaign", "this campaign is already there")
        tx.con.execute(
            "INSERT INTO campaigns (id, charter_path, charter_sha256, authority_uuid, state,"
            " max_claude_workers, max_codex_reviews, restarts_per_hour,"
            " resume_after_usage_limit, tier_b, expires, opened_at, closed_at)"
            " VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                limits.id,
                charter_path,
                limits.sha256,
                message,
                limits.max_claude_workers,
                limits.max_codex_reviews,
                limits.restarts_per_hour,
                int(limits.resume_after_usage_limit),
                json.dumps(limits.tier_b),
                limits.expires,
                tx.ctx.now_utc,
            ),
        )
        tx.transition("campaign", limits.id, None, "open")
        return f"campaign_opened {limits.id}"

    return _write(call, "campaign-open", arguments, body)


def _seen_before(call: Call, digest: str) -> str | None:
    """``op_seen <op>`` when the store already holds this write; a read that makes no file."""
    _check_local(call.db)
    if not Path(call.db).is_file():
        return None
    con = cs.open_store_read_only(call.db, cs.busy_timeout_ms(PROFILE))
    try:
        if _check_not_newer(con) < cs.SCHEMA_VERSION:
            return None
        return _seen(con, call, digest)
    finally:
        con.close()


def campaign_close(call: Call, *, campaign: str) -> str:
    """Close an open campaign; its limits are not in force any more."""
    _text("campaign", campaign)

    def body(tx: cs.Tx) -> str:
        _open_campaign(tx, campaign)
        marks = ", ".join("?" for _ in ACTIVE_JOB_STATES)
        if tx.row(
            f"SELECT 1 FROM jobs WHERE campaign = ? AND state IN ({marks})",
            (campaign, *ACTIVE_JOB_STATES),
        ):
            # AO4 R11: a closed campaign is not read by the engine, so an active job of it
            # is not collected, landed or stopped. Stop or end its jobs first.
            raise StoreBad(
                "close_refused:active_jobs", "the campaign has an active job"
            )
        tx.con.execute(
            "UPDATE campaigns SET state = 'closed', closed_at = ?"
            " WHERE id = ? AND state = 'open'",
            (tx.ctx.now_utc, campaign),
        )
        tx.transition("campaign", campaign, "open", "closed")
        return f"campaign_closed {campaign}"

    return _write(call, "campaign-close", {"campaign": campaign}, body)


def _add_session(
    tx: cs.Tx,
    campaign: str,
    session: str,
    kind: str,
    authority: str | None,
    ledger_id: str | None,
) -> None:
    """Insert one session row and its transition."""
    tx.con.execute(
        "INSERT INTO campaign_sessions"
        " (campaign, session, state, kind, authority_uuid, ledger_id)"
        " VALUES (?, ?, 'pending', ?, ?, ?)",
        (campaign, session, kind, authority, ledger_id),
    )
    tx.transition("campaign_session", f"{campaign}/{session}", None, "pending")


def session_add(
    call: Call,
    *,
    campaign: str,
    session: str,
    kind: str,
    authority: str | None = None,
    ledger_id: str | None = None,
) -> str:
    """Add a session to an open campaign; a rework session needs its authority (M-8)."""
    _text("campaign", campaign)
    _text("session", session)
    _choice("kind", SESSION_KINDS, kind)
    if authority is not None:
        _match("authority", rp.UUID_RE, authority)
    elif kind == "rework":
        raise StoreBad("store_bad:authority", "a rework session needs its authority")
    if ledger_id is not None:
        _match("ledger_id", LEDGER_ID_RE, ledger_id)

    def body(tx: cs.Tx) -> str:
        _open_campaign(tx, campaign)
        if (
            tx.row(
                "SELECT 1 FROM campaign_sessions WHERE campaign = ? AND session = ?",
                (campaign, session),
            )
            is not None
        ):
            raise StoreBad("store_bad:session", "the campaign has this session already")
        if (
            ledger_id is not None
            and tx.row("SELECT 1 FROM ledger WHERE id = ?", (ledger_id,)) is None
        ):
            raise StoreBad("store_bad:ledger_id", "no record has this id")
        _add_session(tx, campaign, session, kind, authority, ledger_id)
        return f"session_added {campaign} {session}"

    arguments = {
        "campaign": campaign,
        "session": session,
        "kind": kind,
        "authority": authority,
        "ledger_id": ledger_id,
    }
    return _write(call, "session-add", arguments, body)


def session_state(call: Call, *, campaign: str, session: str, state: str) -> str:
    """Set the state of a session of a campaign."""
    _text("campaign", campaign)
    _text("session", session)
    _match("state", KEY_RE, state)

    def body(tx: cs.Tx) -> str:
        _campaign_exists(tx, campaign)
        old = _session_state(tx, campaign, session)
        tx.con.execute(
            "UPDATE campaign_sessions SET state = ? WHERE campaign = ? AND session = ?",
            (state, campaign, session),
        )
        tx.transition("campaign_session", f"{campaign}/{session}", old, state)
        return f"session_state {campaign} {session} {state}"

    arguments = {"campaign": campaign, "session": session, "state": state}
    return _write(call, "session-state", arguments, body)


# --- the jobs ---------------------------------------------------------------------


def job_starting(call: Call, *, campaign: str, session: str, kind: str) -> str:
    """Record a job before it starts; its key is the operation key."""
    _text("campaign", campaign)
    _text("session", session)
    _text("kind", kind)

    def body(tx: cs.Tx) -> str:
        _open_campaign(tx, campaign)
        _session_state(tx, campaign, session)
        tx.con.execute(
            "INSERT INTO jobs (op, campaign, session, kind, state, starting_at)"
            " VALUES (?, ?, ?, ?, 'starting', ?)",
            (call.op, campaign, session, kind, tx.ctx.now_utc),
        )
        tx.transition("job", call.op, None, "starting")
        return f"job_starting {call.op}"

    arguments = {"campaign": campaign, "session": session, "kind": kind}
    return _write(call, "job-starting", arguments, body)


def _job_state(tx: cs.Tx, job: str, allowed: Sequence[str]) -> str:
    """The state of a job; an unknown job or a state that is not allowed is refused."""
    row = tx.row("SELECT state FROM jobs WHERE op = ?", (job,))
    if row is None or row["state"] not in allowed:
        raise StoreBad(
            "store_bad:job",
            "no such job" if row is None else f"the job is {row['state']}",
        )
    return str(row["state"])


def job_running(call: Call, *, job: str, run_id: str) -> str:
    """Record that a starting job runs, with its run id."""
    _match("job", KEY_RE, job)
    _text("run_id", run_id)

    def body(tx: cs.Tx) -> str:
        old = _job_state(tx, job, ("starting",))
        tx.con.execute(
            "UPDATE jobs SET state = 'running', run_id = ?, running_at = ? WHERE op = ?",
            (run_id, tx.ctx.now_utc, job),
        )
        tx.transition("job", job, old, "running")
        return f"job_running {job}"

    return _write(call, "job-running", {"job": job, "run_id": run_id}, body)


def job_end(call: Call, *, job: str, exit_code: int | None) -> str:
    """Record the end of a job; a job that never ran ends from ``starting``.

    An ``unknown`` job also ends here (``REAPER``). ``exit_code`` None stores a null exit:
    the exit of the process tree is not known.
    """
    _match("job", KEY_RE, job)
    if exit_code is not None and not EXIT_CODE_MIN <= exit_code <= EXIT_CODE_MAX:
        raise StoreBad("store_bad:exit", "not a process exit code")
    shown = "none" if exit_code is None else str(exit_code)

    def body(tx: cs.Tx) -> str:
        old = _job_state(tx, job, ACTIVE_JOB_STATES)
        tx.con.execute(
            "UPDATE jobs SET state = 'ended', exit = ?, ended_at = ? WHERE op = ?",
            (exit_code, tx.ctx.now_utc, job),
        )
        tx.transition("job", job, old, "ended")
        return f"job_ended {job} {shown}"

    return _write(call, "job-end", {"job": job, "exit": exit_code}, body)


# --- the ledger -------------------------------------------------------------------


def ledger_add(call: Call, *, record: Mapping[str, Any]) -> str:
    """Add one record to the ledger and return its new id in the line.

    Raises:
        RecordBad: The record does not have the form of 930-d.
    """
    data = check_record(dict(record))

    def body(tx: cs.Tx) -> str:
        _campaign_exists(tx, str(data["campaign"]))
        newest = tx.row("SELECT MAX(CAST(SUBSTR(id, 3) AS INTEGER)) AS n FROM ledger")
        number = 1 if newest is None or newest["n"] is None else int(newest["n"]) + 1
        ledger_id = f"L-{number}"
        values = [
            json.dumps(data[key]) if key in RECORD_JSON_KEYS else data[key]
            for key in RECORD_KEYS
        ]
        marks = ", ".join("?" for _ in range(len(RECORD_KEYS) + 1))
        tx.con.execute(
            f"INSERT INTO ledger (id, {', '.join(RECORD_KEYS)}) VALUES ({marks})",
            (ledger_id, *values),
        )
        tx.transition("ledger", ledger_id, None, str(data["status"]))
        return f"ledger_added {ledger_id}"

    return _write(call, "ledger-add", data, body)


def _rule(tx: cs.Tx, row: sqlite3.Row, status: str, message: str) -> None:
    """Write the ruling of the human on one record, and its transition."""
    ledger_id = str(row["id"])
    tx.con.execute(
        "UPDATE ledger SET status = ?, human_message_reference = ? WHERE id = ?",
        (status, message, ledger_id),
    )
    tx.transition("ledger", ledger_id, str(row["status"]), status)


def _ledger_row(tx: cs.Tx, ledger_id: str) -> sqlite3.Row:
    """The record of an id; an unknown one is refused."""
    row = tx.row("SELECT * FROM ledger WHERE id = ?", (ledger_id,))
    if row is None:
        raise StoreBad("store_bad:id", "no record has this id")
    return row


def ledger_uphold(call: Call, *, ledger_id: str, message: str) -> str:
    """Record that the human upholds one record."""
    _match("id", LEDGER_ID_RE, ledger_id)
    _match("message", rp.UUID_RE, message)

    def body(tx: cs.Tx) -> str:
        _rule(tx, _ledger_row(tx, ledger_id), "upheld", message)
        return f"ledger_upheld {ledger_id}"

    arguments = {"id": ledger_id, "message": message}
    return _write(call, "ledger-uphold", arguments, body)


def ledger_overturn(call: Call, *, ledger_id: str, option: str, message: str) -> str:
    """Record that the human overturns one record to another of its options."""
    _match("id", LEDGER_ID_RE, ledger_id)
    _text("to", option)
    _match("message", rp.UUID_RE, message)

    def body(tx: cs.Tx) -> str:
        row = _ledger_row(tx, ledger_id)
        if option not in option_ids(json.loads(row["options"])):
            raise StoreBad("store_bad:to", "the record has no such option")
        _rule(tx, row, "overturned", message)
        return f"ledger_overturned {ledger_id} to {option}"

    arguments = {"id": ledger_id, "to": option, "message": message}
    return _write(call, "ledger-overturn", arguments, body)


def record_answer(call: Call, *, message: str, rulings: Sequence[Ruling]) -> str:
    """Apply a typed answer as one write: all of its rulings, or none (930-g).

    Each record gets its status and the message uuid. An overturned record also gets a
    ``rework`` session of its campaign whose authority is the message (M-8).

    Raises:
        StoreBad: ``answer_bad:unknown_id:<id>``, ``answer_bad:unknown_option:<id>:<option>``,
            or ``answer_bad:<clause>`` for a clause that contradicts an earlier one.
    """
    _match("message", rp.UUID_RE, message)

    def body(tx: cs.Tx) -> str:
        found = {str(row["id"]): row for row in tx.rows("SELECT * FROM ledger")}
        chosen = _answered(found, rulings)
        for ledger_id, option in chosen.items():
            row = found[ledger_id]
            _rule(tx, row, "upheld" if option is None else "overturned", message)
            if option is not None:
                rework = f"{row['session']}-rework-{ledger_id}-{message[:8]}"
                _add_session(
                    tx, str(row["campaign"]), rework, "rework", message, ledger_id
                )
        return "answered " + ", ".join(
            f"{ledger_id} upheld"
            if option is None
            else f"{ledger_id} overturned to {option}"
            for ledger_id, option in chosen.items()
        )

    arguments = {
        "message": message,
        "rulings": [
            [ruling.first, ruling.last, ruling.option, ruling.clause]
            for ruling in rulings
        ],
    }
    return _write(call, "answer", arguments, body)


def _answered(
    found: Mapping[str, sqlite3.Row], rulings: Sequence[Ruling]
) -> dict[str, str | None]:
    """The option of each record that the rulings name; None upholds it."""
    chosen: dict[str, str | None] = {}
    for ruling in rulings:
        # A range stops at its first unknown id, so a huge one costs nothing.
        for number in range(ruling.first, ruling.last + 1):
            ledger_id = f"L-{number}"
            if ledger_id not in found:
                raise StoreBad(f"answer_bad:unknown_id:{ledger_id}", ruling.clause)
            if chosen.setdefault(ledger_id, ruling.option) != ruling.option:
                raise StoreBad(f"answer_bad:{ruling.clause}", "two rulings on one id")
    for ledger_id, option in chosen.items():
        if option is not None and option not in option_ids(
            json.loads(found[ledger_id]["options"])
        ):
            raise StoreBad(f"answer_bad:unknown_option:{ledger_id}:{option}")
    return chosen


def jury_vote(
    call: Call, *, ledger_id: str, member: str, vote: str, blind: bool
) -> str:
    """Record the vote of one member of the jury on one record."""
    _match("ledger_id", LEDGER_ID_RE, ledger_id)
    _text("member", member)
    _text("vote", vote)

    def body(tx: cs.Tx) -> str:
        if tx.row("SELECT 1 FROM ledger WHERE id = ?", (ledger_id,)) is None:
            raise StoreBad("store_bad:ledger_id", "no record has this id")
        tx.con.execute(
            "INSERT INTO jury_votes (ledger_id, member, vote, blind, at)"
            " VALUES (?, ?, ?, ?, ?)",
            (ledger_id, member, vote, int(blind), tx.ctx.now_utc),
        )
        tx.transition("jury_vote", f"{ledger_id}/{member}", None, vote)
        return f"jury_voted {ledger_id} {member}"

    arguments = {
        "ledger_id": ledger_id,
        "member": member,
        "vote": vote,
        "blind": blind,
    }
    return _write(call, "jury-vote", arguments, body)


# --- the land queue ---------------------------------------------------------------


def land_enqueue(
    call: Call, *, campaign: str, session: str, journal_run: str, journal_dir: str
) -> str:
    """Add the land of a session of an open campaign to the queue."""
    _text("campaign", campaign)
    _text("session", session)
    _text("journal_run", journal_run)
    _text("journal_dir", journal_dir)

    def body(tx: cs.Tx) -> str:
        _open_campaign(tx, campaign)
        _session_state(tx, campaign, session)
        cursor = tx.con.execute(
            "INSERT INTO land_queue"
            " (campaign, session, journal_run, journal_dir, state, op, at)"
            " VALUES (?, ?, ?, ?, 'queued', ?, ?)",
            (campaign, session, journal_run, journal_dir, call.op, tx.ctx.now_utc),
        )
        land_id = int(cursor.lastrowid or 0)
        tx.transition("land", str(land_id), None, "queued")
        return f"land_queued {land_id}"

    arguments = {
        "campaign": campaign,
        "session": session,
        "journal_run": journal_run,
        "journal_dir": journal_dir,
    }
    return _write(call, "land-enqueue", arguments, body)


def land_state(call: Call, *, land_id: int, state: str) -> str:
    """Set the state of one land of the queue."""
    _match("id", LAND_ID_RE, str(land_id))
    _choice("state", LAND_STATES, state)

    def body(tx: cs.Tx) -> str:
        row = tx.row("SELECT state FROM land_queue WHERE id = ?", (land_id,))
        if row is None:
            raise StoreBad("store_bad:id", "the queue has no such land")
        tx.con.execute("UPDATE land_queue SET state = ? WHERE id = ?", (state, land_id))
        tx.transition("land", str(land_id), str(row["state"]), state)
        return f"land_state {land_id} {state}"

    return _write(call, "land-state", {"id": land_id, "state": state}, body)


# --- the small-session exemption (MEU-962, read only) ------------------------------


@dataclass(frozen=True)
class Exemption:
    """One answer of ``exemption-show``: its line, its exit code and the reason of it."""

    line: str
    code: int
    detail: str
    ledger_id: str | None = None


def owns_sha(owns: Sequence[str]) -> str:
    """The ``owns_sha`` digest: sha256 hex of the sorted ``owns`` list as compact JSON."""
    text = json.dumps(sorted(owns), separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _not_exempt(answer: str, detail: str, ledger_id: str | None = None) -> Exemption:
    """An answer that does not exempt; it exits 1."""
    return Exemption(answer, cs.EXIT_CHECK_FAILED, detail, ledger_id)


def _first_transition(con: sqlite3.Connection, ledger_id: str) -> int:
    """The ``transitions`` id of the ``ledger-add`` of one record.

    Raises:
        StoreBad: ``store_bad:ledger`` when the store holds no transition of the record.
    """
    row = con.execute(
        "SELECT MIN(id) AS first FROM transitions WHERE entity = 'ledger'"
        " AND entity_id = ?",
        (ledger_id,),
    ).fetchone()
    if row is None or row["first"] is None:
        raise StoreBad("store_bad:ledger", f"{ledger_id} has no transition")
    return int(row["first"])


def _first_job(con: sqlite3.Connection, campaign: str, session: str) -> int | None:
    """The ``transitions`` id of the first ``job-starting`` of a session, or None."""
    row = con.execute(
        "SELECT MIN(t.id) AS first FROM transitions AS t JOIN jobs AS j"
        " ON t.entity = 'job' AND t.entity_id = j.op"
        " WHERE t.to_state = 'starting' AND j.campaign = ? AND j.session = ?",
        (campaign, session),
    ).fetchone()
    return None if row is None or row["first"] is None else int(row["first"])


def _recorded_sha(evidence: str) -> str | None:
    """The one ``owns_sha=<hex>`` item of a record's evidence, or None."""
    try:
        items: object = json.loads(evidence)
    except ValueError:
        return None
    if not isinstance(items, list):
        return None
    found = [
        item.removeprefix(OWNS_SHA_PREFIX)
        for item in cast("list[object]", items)
        if isinstance(item, str) and item.startswith(OWNS_SHA_PREFIX)
    ]
    return found[0] if len(found) == 1 else None


def _grouping_owns(grouping: Path, session: str) -> list[str] | None:
    """The ``owns`` list of a session in one grouping's ``## Session Ownership`` yaml.

    The section is found by ``lanes``' section reader and its yaml is read as YAML, so a
    flow list (``owns: ["a"]``) reads as well as a block list. None means that the
    ``sessions`` map of the block does not hold the session.

    Raises:
        StoreBad: ``ownership_bad:io`` for a file that cannot be read as UTF-8,
            ``no_ownership`` or ``ownership_bad:<reason>`` for a section that is absent or
            not closed, ``ownership_bad:yaml`` for a block that is no YAML map of
            ``sessions``, and ``ownership_bad:owns:<session>`` for an ``owns`` value that
            is not a list of texts.
    """
    try:
        text = grouping.read_bytes().decode("utf-8")
        block = lanes._ownership_block(  # pyright: ignore[reportPrivateUsage]
            text, grouping, lanes.SESSION_OWNERSHIP_HEADING
        )
        data: object = yaml.safe_load("\n".join(block))
    except (OSError, ValueError) as exc:
        raise StoreBad("ownership_bad:io", f"{grouping}: {exc}") from exc
    except lanes.Refusal as exc:
        raise StoreBad(exc.reason, exc.detail or str(grouping)) from exc
    except yaml.YAMLError as exc:
        raise StoreBad("ownership_bad:yaml", f"{grouping}: {exc}") from exc
    sessions = (
        cast("dict[object, object]", data).get("sessions")
        if isinstance(data, dict)
        else None
    )
    if not isinstance(sessions, dict):
        raise StoreBad("ownership_bad:yaml", f"{grouping}: no sessions map")
    entry = cast("dict[object, object]", sessions).get(session)
    if entry is None:
        return None
    owns = (
        cast("dict[object, object]", entry).get("owns")
        if isinstance(entry, dict)
        else None
    )
    if not isinstance(owns, list):
        raise StoreBad(f"ownership_bad:owns:{session}", f"{grouping}: owns is no list")
    items = cast("list[object]", owns)
    if not all(isinstance(item, str) for item in items):
        raise StoreBad(
            f"ownership_bad:owns:{session}", f"{grouping}: owns item no text"
        )
    return [str(item) for item in items]


def current_owns(repo: Path, charter_path: str, session: str) -> list[str] | None:
    """The ``owns`` list of a session in the grouping that the charter names, or None.

    The charter is read as it is now, with its schema check only: a grouping that changed
    after ``campaign-open`` is read, not refused. None means that no grouping of the
    charter holds the session, or that two of them do.

    Raises:
        StoreBad: ``charter_bad:<reason>`` for a charter that cannot be read, or each
            refusal of ``_grouping_owns`` for a grouping whose ownership cannot be read.
    """
    path = Path(charter_path)
    if not path.is_absolute():
        path = repo / path
    try:
        charter = orch_charter.load(path)
    except rp.Refusal as exc:
        raise StoreBad(exc.reason, exc.detail or str(path)) from exc
    found: list[list[str]] = []
    for entry in charter["groupings"]:
        owns = _grouping_owns(repo / str(entry["path"]), session)
        if owns is not None:
            found.append(owns)
    return found[0] if len(found) == 1 else None


def exemption(db: str, *, campaign: str, session: str, repo: Path) -> Exemption:
    """The ``EXEMPTION`` answer of one session; the store is opened read only.

    ``exemption_ok ledger=<L-n>`` (exit 0) needs a ``small-session`` row of the session
    with the choice ``small`` that is not ``overturned``, whose ``ledger-add`` transition
    is older than the session's first ``job-starting`` transition, and whose ``owns_sha``
    equals the digest of the session's current ``owns``. The newest such row is the
    record. Each other answer exits 1: ``exemption_none`` (no campaign, session or small
    row), ``exemption_overturned`` (every small row is overturned), ``exemption_late``
    (each live row is not older than the first job) and ``exemption_stale`` (the
    ``owns`` changed, or the record or the grouping does not give it).

    Raises:
        StoreBad: A bad argument, or a charter or grouping that cannot be read.
        cs.Refusal: ``store_not_local``, ``store_unavailable``, ``schema_too_new`` or
            ``schema_too_old``.
    """
    _text("campaign", campaign)
    _text("session", session)
    with open_read(db) as con:
        found = con.execute(
            "SELECT charter_path FROM campaigns WHERE id = ?", (campaign,)
        ).fetchone()
        if found is None:
            return _not_exempt("exemption_none", "no campaign has this id")
        charter_path = str(found["charter_path"])
        member = con.execute(
            "SELECT 1 FROM campaign_sessions WHERE campaign = ? AND session = ?",
            (campaign, session),
        ).fetchone()
        if member is None:
            return _not_exempt("exemption_none", "the campaign has no such session")
        rows = con.execute(
            "SELECT id, status, evidence FROM ledger WHERE campaign = ? AND session = ?"
            " AND stage = ? AND chosen = ?",
            (campaign, session, SMALL_STAGE, SMALL_CHOICE),
        ).fetchall()
        if not rows:
            return _not_exempt("exemption_none", "the session has no small-session row")
        live = [row for row in rows if str(row["status"]) != OVERTURNED]
        if not live:
            return _not_exempt("exemption_overturned", "each small row is overturned")
        first_job = _first_job(con, campaign, session)
        timed = sorted(
            ((_first_transition(con, str(row["id"])), row) for row in live),
            key=lambda pair: pair[0],
        )
        early = [row for at, row in timed if first_job is None or at < first_job]
        if not early:
            return _not_exempt(
                "exemption_late", "each live small row is not older than the first job"
            )
        record = early[-1]
    ledger_id = str(record["id"])
    recorded = _recorded_sha(str(record["evidence"]))
    if recorded is None:
        return _not_exempt("exemption_stale", "the record has no owns_sha", ledger_id)
    owns = current_owns(repo.resolve(), charter_path, session)
    if owns is None:
        return _not_exempt(
            "exemption_stale", "the grouping gives no owns for the session", ledger_id
        )
    if owns_sha(owns) != recorded:
        return _not_exempt("exemption_stale", "the owns changed", ledger_id)
    return Exemption(
        f"exemption_ok ledger={ledger_id}", cs.EXIT_OK, "exempt", ledger_id
    )


def exemption_count(db: str, *, campaign: str | None) -> str:
    """``small_total=<n> small_returned=<m>`` over the small rows, of one campaign or all.

    A small row has the stage ``small-session`` and the choice ``small``; a return is an
    ``overturned`` one (AC-962.9). The store is opened read only.

    Raises:
        StoreBad: A bad ``--campaign``, or a campaign that the store does not hold.
        cs.Refusal: ``store_not_local``, ``store_unavailable``, ``schema_too_new`` or
            ``schema_too_old``.
    """
    if campaign is not None:
        _text("campaign", campaign)
    where = "stage = ? AND chosen = ?"
    params: tuple[str, ...] = (SMALL_STAGE, SMALL_CHOICE)
    with open_read(db) as con:
        if campaign is not None:
            known = con.execute(
                "SELECT 1 FROM campaigns WHERE id = ?", (campaign,)
            ).fetchone()
            if known is None:
                raise StoreBad("store_bad:campaign", "no campaign has this id")
            where += " AND campaign = ?"
            params = (*params, campaign)
        row = con.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(status = ?), 0) AS returned"
            f" FROM ledger WHERE {where}",
            (OVERTURNED, *params),
        ).fetchone()
    total = int(row["total"])
    returned = int(row["returned"])
    return f"small_total={total} small_returned={returned}"


def _show(args: argparse.Namespace) -> int:
    """Print the ``exemption-show`` answer and log its detail; return its exit code."""
    answer = exemption(
        str(args.db),
        campaign=args.campaign,
        session=args.session,
        repo=ROOT if args.repo is None else Path(args.repo),
    )
    log(
        "info",
        "exemption",
        answer=answer.line,
        detail=answer.detail,
        ledger=answer.ledger_id,
        campaign=args.campaign,
        session=args.session,
    )
    emit(answer.line)
    return answer.code


def _count(args: argparse.Namespace) -> int:
    """Print the ``exemption-count`` line; return 0."""
    emit(exemption_count(str(args.db), campaign=args.campaign))
    return cs.EXIT_OK


# --- the engine (AO4 MEU-931) -------------------------------------------------------


def move_allowed(frm: str, to: str, *, via: bool, left: str | None) -> bool:
    """Whether ``MOVES`` holds the move ``frm`` to ``to``.

    ``left`` is the state that a parked session left; ``via`` is a ``resume`` move.
    """
    if frm == to or frm == "done":
        return False
    if frm == NEW_STATE:
        return to == "queued" and not via
    if frm in ("failed", "blocked"):
        if to == "queued":
            return via
        return frm == "blocked" and to == "failed" and not via
    if via:
        return False
    if frm in PARKED_STATES:
        return to in (left, "failed")
    if frm in ACTIVE_STAGES and to in SIDE_STATES:
        return True
    return (frm, to) in FORWARD_MOVES


def _left_state(tx: cs.Tx, campaign: str, session: str, state: str) -> str | None:
    """The state that the newest move into ``state`` left; None when there is no move."""
    row = tx.row(
        "SELECT from_state FROM transitions WHERE entity = 'campaign_session'"
        " AND entity_id = ? AND to_state = ? ORDER BY id DESC LIMIT 1",
        (f"{campaign}/{session}", state),
    )
    return None if row is None else row["from_state"]


def _done_fault(repo: str | None, run: str | None) -> str | None:
    """The first missing proof of the final audit of ``run``; None when all four are there."""
    if repo is None or run is None:
        return "terminal_state"
    try:
        lines = lj.read(Path(repo), run)
    except (lj.JournalRefusal, OSError, ValueError, rp.Refusal, rp.GitError) as exc:
        log("warning", "done_journal_unread", run=run, detail=str(exc))
        return "terminal_state"
    if not lines or lines[-1]["step"] != AUDIT_STEP:
        return "terminal_state"
    proofs = lines[-1]["facts"].get("proofs")
    if not isinstance(proofs, dict):
        return "terminal_state"
    for proof in DONE_PROOFS:
        if not proofs.get(proof):
            return proof
    return None


def session_move(
    call: Call,
    *,
    campaign: str,
    session: str,
    frm: str,
    to: str,
    via: str | None = None,
    repo: str | None = None,
    run: str | None = None,
) -> str:
    """Move a session by one move of ``MOVES``, compared with its stored state.

    A move to ``done`` needs the four proofs of the final audit of ``run`` (``FINAL_AUDIT``).
    """
    _text("campaign", campaign)
    _text("session", session)
    _match("from", KEY_RE, frm)
    _match("to", KEY_RE, to)
    if via is not None:
        _choice("via", (RESUME,), via)
    if repo is not None:
        _text("repo", repo)
    if run is not None:
        _match("run", KEY_RE, run)

    def body(tx: cs.Tx) -> str:
        _campaign_exists(tx, campaign)
        old = _session_state(tx, campaign, session)
        left = _left_state(tx, campaign, session, old) if old in PARKED_STATES else None
        if old != frm or not move_allowed(frm, to, via=via is not None, left=left):
            raise StoreBad(f"move_refused:{frm}->{to}", f"the session is {old}")
        if to == "done":
            fault = _done_fault(repo, run)
            if fault is not None:
                raise StoreBad(f"done_refused:{fault}", "the final audit lacks a proof")
        tx.con.execute(
            "UPDATE campaign_sessions SET state = ? WHERE campaign = ? AND session = ?",
            (to, campaign, session),
        )
        tx.transition("campaign_session", f"{campaign}/{session}", old, to)
        return f"session_moved {campaign} {session} {to}"

    arguments = {
        "campaign": campaign,
        "session": session,
        "from": frm,
        "to": to,
        "via": via,
        "repo": repo,
        "run": run,
    }
    return _write(call, "session-move", arguments, body)


def _paths(name: str, text: str) -> list[str]:
    """A JSON list of path texts; any other value is ``store_bad:<name>``."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise StoreBad(f"store_bad:{name}", "not JSON") from exc
    if not isinstance(value, list) or not all(_is_text(item) for item in value):
        raise StoreBad(f"store_bad:{name}", "not a list of path texts")
    return [str(item) for item in value]


def covers(outer: str, inner: str) -> bool:
    """Whether the claim ``outer`` holds ``inner``: the same path, or a folder (``/``) of it."""
    return outer == inner or (outer.endswith("/") and inner.startswith(outer))


def claims_overlap(first: Sequence[str], second: Sequence[str]) -> bool:
    """Whether one claim of ``first`` and one claim of ``second`` touch the same path."""
    return any(covers(a, b) or covers(b, a) for a in first for b in second)


def _attempt(tx: cs.Tx, campaign: str, session: str, kind: str) -> int:
    """The attempt of a new job: 1 plus the failed ends of this kind since the last pass.

    A recovery move (AO4 R7) starts the count again: the human move of the session out of
    ``parked_human``, ``failed`` or ``blocked`` to a state that is not a side state. Only the
    ends after the last such move count.
    """
    marks = ", ".join("?" for _ in RECOVERY_FROM)
    sides = ", ".join("?" for _ in SIDE_STATES)
    boundary = tx.row(
        "SELECT MAX(id) AS id FROM transitions WHERE entity = 'campaign_session'"
        f" AND entity_id = ? AND from_state IN ({marks}) AND to_state NOT IN ({sides})",
        (f"{campaign}/{session}", *RECOVERY_FROM, *SIDE_STATES),
    )
    since = None if boundary is None else boundary["id"]
    failed = 0
    for row in tx.rows(
        "SELECT op, exit FROM jobs WHERE campaign = ? AND session = ? AND kind = ?"
        " AND state = 'ended' ORDER BY rowid DESC",
        (campaign, session, kind),
    ):
        if since is not None:
            ended = tx.row(
                "SELECT MAX(id) AS id FROM transitions WHERE entity = 'job'"
                " AND entity_id = ? AND to_state = 'ended'",
                (row["op"],),
            )
            if ended is None or ended["id"] is None or ended["id"] < since:
                break
        if row["exit"] == 0:
            break
        failed += 1
    return failed + 1


def _held_sessions(tx: cs.Tx, campaign: str, active: Sequence[sqlite3.Row]) -> set[str]:
    """The sessions that hold a worker slot: an active job, or a stage after ``queued``.

    The stages are ``planning`` to ``closeout`` (``ACTIVE_STAGES`` without ``queued``).
    """
    held = {str(row["session"]) for row in active}
    stages = ACTIVE_STAGES[1:]
    marks = ", ".join("?" for _ in stages)
    for row in tx.rows(
        f"SELECT session FROM campaign_sessions WHERE campaign = ? AND state IN ({marks})",
        (campaign, *stages),
    ):
        held.add(str(row["session"]))
    return held


def job_admit(
    call: Call, *, campaign: str, session: str, kind: str, claims: Sequence[str]
) -> str:
    """Admit one ``starting`` job after the five facts of ``ADMIT`` and the retry cap."""
    _text("campaign", campaign)
    _text("session", session)
    _choice("kind", JOB_KINDS, kind)
    claim_list = [_text("claims", claim) for claim in claims]

    def body(tx: cs.Tx) -> str:
        camp = tx.row(
            "SELECT state, paused, max_claude_workers FROM campaigns WHERE id = ?",
            (campaign,),
        )
        if camp is None or camp["state"] != "open" or camp["paused"]:
            raise StoreBad(
                "admit_refused:campaign", "the campaign is not open or paused"
            )
        stage = _session_state(tx, campaign, session)
        if stage not in JOB_STAGES:
            raise StoreBad("admit_refused:stage", "no job starts in this stage")
        marks = ", ".join("?" for _ in ACTIVE_JOB_STATES)
        active = tx.rows(
            f"SELECT session, claims_json FROM jobs WHERE campaign = ? AND state IN ({marks})",
            (campaign, *ACTIVE_JOB_STATES),
        )
        if any(row["session"] == session for row in active):
            raise StoreBad("admit_refused:session_busy", "the session has a job")
        if stage == "queued" and len(
            _held_sessions(tx, campaign, active) - {session}
        ) >= int(camp["max_claude_workers"]):
            # AO4 R13: a session that left ``queued`` keeps its slot between its jobs, so a
            # new session does not take the slot of a session in the middle of its stages.
            raise StoreBad("admit_refused:capacity", "the campaign has no free slot")
        if len(active) >= int(camp["max_claude_workers"]):
            raise StoreBad("admit_refused:capacity", "the campaign has no free slot")
        for row in active:
            if claims_overlap(claim_list, json.loads(row["claims_json"])):
                raise StoreBad("admit_refused:claim", f"{row['session']} holds a path")
        attempt = _attempt(tx, campaign, session, kind)
        if attempt > RETRY_CAP:
            raise StoreBad("admit_refused:retry_cap", f"attempt {attempt}")
        tx.con.execute(
            "INSERT INTO jobs (op, campaign, session, kind, state, starting_at, attempt,"
            " claims_json) VALUES (?, ?, ?, ?, 'starting', ?, ?, ?)",
            (
                call.op,
                campaign,
                session,
                kind,
                tx.ctx.now_utc,
                attempt,
                json.dumps(claim_list),
            ),
        )
        tx.transition("job", call.op, None, "starting")
        return f"job_admitted {call.op}"

    arguments = {
        "campaign": campaign,
        "session": session,
        "kind": kind,
        "claims": claim_list,
    }
    return _write(call, "job-admit", arguments, body)


def job_launch(call: Call, *, job: str, run_id: str) -> str:
    """Record the run id of a ``starting`` job before its backend start (``START_HANDOFF``)."""
    _match("job", KEY_RE, job)
    _match("run_id", KEY_RE, run_id)

    def body(tx: cs.Tx) -> str:
        _job_state(tx, job, ("starting",))
        tx.con.execute("UPDATE jobs SET run_id = ? WHERE op = ?", (run_id, job))
        return f"job_launched {job}"

    return _write(call, "job-launch", {"job": job, "run_id": run_id}, body)


def job_unknown(call: Call, *, job: str) -> str:
    """Mark a ``starting`` job of an earlier supervisor ``unknown`` (``JOB_MARKS``)."""
    _match("job", KEY_RE, job)

    def body(tx: cs.Tx) -> str:
        old = _job_state(tx, job, ("starting",))
        tx.con.execute("UPDATE jobs SET state = 'unknown' WHERE op = ?", (job,))
        tx.transition("job", job, old, "unknown")
        return f"job_unknown {job}"

    return _write(call, "job-unknown", {"job": job}, body)


def job_beat(call: Call, *, job: str) -> str:
    """Record a beat of a job whose transcript grew (``STALL_RULE``)."""
    _match("job", KEY_RE, job)

    def body(tx: cs.Tx) -> str:
        _job_state(tx, job, ("starting", "running"))
        tx.con.execute(
            "UPDATE jobs SET beat_at = ? WHERE op = ?", (tx.ctx.now_utc, job)
        )
        return f"job_beat {job}"

    return _write(call, "job-beat", {"job": job}, body)


def canonical_json(value: object) -> str:
    """The canonical JSON text of a manifest: sorted keys, no spaces."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def manifest_put(call: Call, *, job: str, manifest: Mapping[str, Any]) -> str:
    """Store the manifest of a job; its sha256 goes to ``jobs.manifest_sha256``."""
    _match("job", KEY_RE, job)
    text = canonical_json(dict(manifest))
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()

    def body(tx: cs.Tx) -> str:
        _job_state(tx, job, ACTIVE_JOB_STATES)
        if tx.row("SELECT 1 FROM job_manifests WHERE sha256 = ?", (sha,)) is None:
            tx.con.execute(
                "INSERT INTO job_manifests (sha256, job, body_json) VALUES (?, ?, ?)",
                (sha, job, text),
            )
        tx.con.execute("UPDATE jobs SET manifest_sha256 = ? WHERE op = ?", (sha, job))
        return f"manifest_put {job} {sha}"

    return _write(call, "manifest-put", {"job": job, "sha256": sha}, body)


def _manifest_body(text: str) -> dict[str, Any]:
    """The ``--body`` of ``manifest-put``: one JSON object."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise StoreBad("store_bad:body", "not JSON") from exc
    if not isinstance(value, dict):
        raise StoreBad("store_bad:body", "not a JSON object")
    return value


@dataclass(frozen=True)
class Capability:
    """The facts of one job capability (``CAPABILITY``)."""

    cap_id: str
    job: str
    issuer: str
    base: str
    plan_sha256: str
    policy_digest: str
    authority_ref: str
    scope: tuple[str, ...]
    ops: tuple[str, ...]
    expires_at: str


def _scope_entry(entry: str) -> None:
    """Refuse a scope entry that is not a relative repository path (AO4 R9).

    An entry is a file path or a folder path that ends in ``/``. It is refused as
    ``store_bad:scope`` when it is empty, absolute, has a drive or a back slash, or has an
    empty, ``.`` or ``..`` segment.
    """
    if (
        not isinstance(entry, str)
        or not entry
        or entry.startswith("/")
        or "\\" in entry
        or ":" in entry
    ):
        raise StoreBad("store_bad:scope", "not a relative repository path")
    body = entry[:-1] if entry.endswith("/") else entry
    if any(part in ("", ".", "..") for part in body.split("/")):
        raise StoreBad("store_bad:scope", "an empty, dot or parent segment")


def cap_issue(call: Call, *, cap: Capability) -> str:
    """Issue one job capability in the state ``issued``."""
    _match("id", KEY_RE, cap.cap_id)
    _match("job", KEY_RE, cap.job)
    _text("issuer", cap.issuer)
    _text("base", cap.base)
    _match("plan_sha256", SHA256_RE, cap.plan_sha256)
    _text("policy_digest", cap.policy_digest)
    _text("authority_ref", cap.authority_ref)
    for op in cap.ops:
        _choice("ops", CAP_OPS, op)
    for entry in cap.scope:
        _scope_entry(entry)
    try:
        cs.parse_utc(cap.expires_at)
    except ValueError as exc:
        raise StoreBad("store_bad:expires_at", str(exc)) from exc

    def body(tx: cs.Tx) -> str:
        if tx.row("SELECT 1 FROM jobs WHERE op = ?", (cap.job,)) is None:
            raise StoreBad("store_bad:job", "no such job")
        if tx.row("SELECT 1 FROM job_capabilities WHERE id = ?", (cap.cap_id,)):
            raise StoreBad("store_bad:id", "this capability is already there")
        tx.con.execute(
            "INSERT INTO job_capabilities (id, job, issuer, base, plan_sha256,"
            " policy_digest, authority_ref, scope_json, ops_json, expires_at, state)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'issued')",
            (
                cap.cap_id,
                cap.job,
                cap.issuer,
                cap.base,
                cap.plan_sha256,
                cap.policy_digest,
                cap.authority_ref,
                json.dumps(list(cap.scope)),
                json.dumps(list(cap.ops)),
                cap.expires_at,
            ),
        )
        return f"cap_issued {cap.cap_id}"

    arguments = {
        "id": cap.cap_id,
        "job": cap.job,
        "issuer": cap.issuer,
        "base": cap.base,
        "plan_sha256": cap.plan_sha256,
        "policy_digest": cap.policy_digest,
        "authority_ref": cap.authority_ref,
        "scope": list(cap.scope),
        "ops": list(cap.ops),
        "expires_at": cap.expires_at,
    }
    return _write(call, "cap-issue", arguments, body)


def cap_revoke(call: Call, *, cap_id: str) -> str:
    """Revoke an issued capability."""
    _match("id", KEY_RE, cap_id)

    def body(tx: cs.Tx) -> str:
        row = tx.row("SELECT state FROM job_capabilities WHERE id = ?", (cap_id,))
        if row is None:
            raise StoreBad("cap_refused:unknown", "no such capability")
        if row["state"] != "issued":
            raise StoreBad(
                f"cap_refused:{row['state']}", "the capability is not issued"
            )
        tx.con.execute(
            "UPDATE job_capabilities SET state = 'revoked' WHERE id = ?", (cap_id,)
        )
        return f"cap_revoked {cap_id}"

    return _write(call, "cap-revoke", {"id": cap_id}, body)


def cap_fault(
    row: Mapping[str, Any] | None,
    *,
    job: str,
    plan_sha256: str,
    paths: Sequence[str],
    operation: str,
    now: datetime,
) -> str | None:
    """The first refusal of one use of a capability row, in the order of ``CAPABILITY``."""
    if row is None:
        return "unknown"
    if row["state"] != "issued":
        return str(row["state"])
    if now > cs.parse_utc(str(row["expires_at"])):
        return "expired"
    if row["job"] != job:
        return "job"
    if row["plan_sha256"] != plan_sha256:
        return "plan"
    scope = json.loads(row["scope_json"])
    if not all(any(covers(claim, path) for claim in scope) for path in paths):
        return "scope"
    if operation not in json.loads(row["ops_json"]):
        return "ops"
    return None


def cap_consume(
    call: Call,
    *,
    cap_id: str,
    job: str,
    plan_sha256: str,
    paths: Sequence[str],
    operation: str,
) -> str:
    """Consume a capability one time; each refusal is ``cap_refused:<reason>``."""
    _match("id", KEY_RE, cap_id)
    _match("job", KEY_RE, job)
    _match("plan_sha256", SHA256_RE, plan_sha256)
    path_list = [_text("paths", path) for path in paths]
    _match("operation", KEY_RE, operation)

    def body(tx: cs.Tx) -> str:
        row = tx.row("SELECT * FROM job_capabilities WHERE id = ?", (cap_id,))
        fault = cap_fault(
            None if row is None else dict(row),
            job=job,
            plan_sha256=plan_sha256,
            paths=path_list,
            operation=operation,
            now=tx.ctx.now,
        )
        if fault is not None:
            raise StoreBad(
                f"cap_refused:{fault}", "the capability does not allow this use"
            )
        tx.con.execute(
            "UPDATE job_capabilities SET state = 'consumed' WHERE id = ?", (cap_id,)
        )
        return f"cap_consumed {cap_id}"

    arguments = {
        "id": cap_id,
        "job": job,
        "plan_sha256": plan_sha256,
        "paths": path_list,
        "operation": operation,
    }
    return _write(call, "cap-consume", arguments, body)


def _land_marks(tx: cs.Tx, job: str) -> list[str]:
    """The ``job_land`` marks of a job, oldest first (``committed``, then ``landed``)."""
    return [
        str(row["to_state"])
        for row in tx.rows(
            "SELECT to_state FROM transitions WHERE entity = 'job_land' AND entity_id = ?"
            " ORDER BY id",
            (job,),
        )
    ]


def _consumed_cap(tx: cs.Tx, cap_id: str, job: str) -> None:
    """Refuse a capability that is not a consumed capability of ``job``."""
    row = tx.row("SELECT job, state FROM job_capabilities WHERE id = ?", (cap_id,))
    if row is None:
        raise StoreBad("cap_refused:unknown", "no such capability")
    if row["job"] != job:
        raise StoreBad("cap_refused:job", "the capability is of another job")
    if row["state"] != "consumed":
        raise StoreBad(f"cap_refused:{row['state']}", "the capability is not consumed")


def cap_restore(call: Call, *, cap_id: str, job: str) -> str:
    """Give a consumed capability back when its commit did not move the ref (AO4 R5).

    The land of ``job`` has no ``committed`` mark: the commit step refused with
    ``parent_moved`` before it wrote a commit. The capability is ``issued`` again, so the
    next land of the job is one more attempt of the same capability.
    """
    _match("id", KEY_RE, cap_id)
    _match("job", KEY_RE, job)

    def body(tx: cs.Tx) -> str:
        _consumed_cap(tx, cap_id, job)
        if "committed" in _land_marks(tx, job):
            raise StoreBad("cap_refused:committed", "the land has a commit")
        tx.con.execute(
            "UPDATE job_capabilities SET state = 'issued' WHERE id = ?", (cap_id,)
        )
        tx.transition("capability", cap_id, "consumed", "issued")
        return f"cap_restored {cap_id}"

    return _write(call, "cap-restore", {"id": cap_id, "job": job}, body)


def land_mark(call: Call, *, job: str, cap_id: str, to: str) -> str:
    """Record one stage of the land of ``job`` after its consume (AO4 R5).

    ``committed`` follows the commit step; ``landed`` follows the capture and the cleanup and
    needs ``committed`` first. A land that finds ``committed`` and no ``landed`` runs only the
    capture and the cleanup again, and never a second commit.
    """
    _match("job", KEY_RE, job)
    _match("id", KEY_RE, cap_id)
    _choice("to", LAND_MARKS, to)

    def body(tx: cs.Tx) -> str:
        _consumed_cap(tx, cap_id, job)
        marks = _land_marks(tx, job)
        if to in marks:
            raise StoreBad(f"land_refused:{to}", "the land has this mark")
        prev = marks[-1] if marks else None
        if to == "landed" and prev != "committed":
            raise StoreBad("land_refused:not_committed", "the land has no commit")
        tx.transition("job_land", job, prev, to)
        return f"land_marked {job} {to}"

    return _write(call, "land-mark", {"job": job, "id": cap_id, "to": to}, body)


def land_mark_of(db: str, job: str) -> str | None:
    """The last ``job_land`` mark of ``job``, or None."""
    with open_read(db) as con:
        row = con.execute(
            "SELECT to_state FROM transitions WHERE entity = 'job_land' AND entity_id = ?"
            " ORDER BY id DESC LIMIT 1",
            (job,),
        ).fetchone()
    return None if row is None else str(row[0])


def cap_restores(db: str, cap_id: str) -> int:
    """The count of the restores of a capability (``consumed`` to ``issued``)."""
    with open_read(db) as con:
        row = con.execute(
            "SELECT COUNT(*) FROM transitions WHERE entity = 'capability' AND entity_id = ?"
            " AND from_state = 'consumed' AND to_state = 'issued'",
            (cap_id,),
        ).fetchone()
    return int(row[0])


def process_identity(pid: int) -> tuple[str, str] | None:
    """The creation time (3 decimals) and the boot id (whole seconds) of a live ``pid``."""
    try:
        if not psutil.pid_exists(pid):
            return None
        created = f"{psutil.Process(pid).create_time():.3f}"
    except (psutil.Error, OSError, ValueError):
        return None
    return created, f"{psutil.boot_time():.0f}"


def lease_take(
    call: Call, *, holder: str, pid: int, created_at: str, boot_id: str
) -> str:
    """Take the one engine lease row; a live other holder is refused (``LEASE``)."""
    _match("holder", KEY_RE, holder)
    _text("created_at", created_at)
    _text("boot_id", boot_id)

    def body(tx: cs.Tx) -> str:
        row = tx.row("SELECT * FROM engine_lease WHERE id = 1")
        if row is not None and row["holder"] != holder:
            identity = process_identity(int(row["pid"]))
            if identity == (str(row["created_at"]), str(row["boot_id"])):
                raise StoreBad("lease_refused:live_holder", f"{row['holder']} is alive")
        tx.con.execute(
            "INSERT OR REPLACE INTO engine_lease (id, holder, pid, created_at, boot_id,"
            " taken_at) VALUES (1, ?, ?, ?, ?, ?)",
            (holder, pid, created_at, boot_id, tx.ctx.now_utc),
        )
        return f"lease_taken {holder}"

    arguments = {
        "holder": holder,
        "pid": pid,
        "created_at": created_at,
        "boot_id": boot_id,
    }
    return _write(call, "lease-take", arguments, body, quiet=True)


def lease_drop(call: Call, *, holder: str) -> str:
    """Drop the engine lease row of ``holder``; the row of another holder stays."""
    _match("holder", KEY_RE, holder)

    def body(tx: cs.Tx) -> str:
        tx.con.execute(
            "DELETE FROM engine_lease WHERE id = 1 AND holder = ?", (holder,)
        )
        return f"lease_dropped {holder}"

    return _write(call, "lease-drop", {"holder": holder}, body, quiet=True)


def _set_paused(call: Call, verb: str, campaign: str, paused: int) -> str:
    """Set ``campaigns.paused`` of an open campaign."""
    _text("campaign", campaign)

    def body(tx: cs.Tx) -> str:
        _open_campaign(tx, campaign)
        tx.con.execute(
            "UPDATE campaigns SET paused = ? WHERE id = ?", (paused, campaign)
        )
        return f"campaign_{'paused' if paused else 'resumed'} {campaign}"

    return _write(call, verb, {"campaign": campaign}, body)


def campaign_pause(call: Call, *, campaign: str) -> str:
    """Pause a campaign: the tick starts no job of it."""
    return _set_paused(call, "campaign-pause", campaign, 1)


def campaign_resume(call: Call, *, campaign: str) -> str:
    """Resume a paused campaign."""
    return _set_paused(call, "campaign-resume", campaign, 0)


def note_add(call: Call, *, campaign: str, session: str, kind: str, text: str) -> str:
    """Write one engine note (a KI candidate, a park or a decision request).

    A note is a closed ``notices`` row of the kind ``orch_note``. It writes no transition, so
    a note is not a store event and does not start a decision session again.
    """
    _text("campaign", campaign)
    _text("session", session)
    _choice("kind", NOTE_KINDS, kind)
    _text("text", text)
    key = f"orch-note:{call.op}"

    def body(tx: cs.Tx) -> str:
        _campaign_exists(tx, campaign)
        note = {"kind": kind, "text": text, "campaign": campaign, "session": session}
        tx.con.execute(
            "INSERT INTO notices (notice_key, kind, subject, body_json, state,"
            " created_utc, closed_utc) VALUES (?, 'orch_note', ?, ?, 'note', ?, ?)",
            (key, text, json.dumps(note), tx.ctx.now_utc, tx.ctx.now_utc),
        )
        return f"note_added {key}"

    arguments = {"campaign": campaign, "session": session, "kind": kind, "text": text}
    return _write(call, "note-add", arguments, body)


def notice_claim(call: Call, *, key: str, subject: str) -> str:
    """Claim a notice key before the send (``NOTICE_KEY``); a taken key is refused."""
    _text("key", key)
    _text("subject", subject)

    def body(tx: cs.Tx) -> str:
        if tx.row("SELECT 1 FROM notices WHERE notice_key = ?", (key,)) is not None:
            raise StoreBad("notice_taken", "the notice key is already there")
        tx.con.execute(
            "INSERT INTO notices (notice_key, kind, subject, state, created_utc,"
            " closed_utc) VALUES (?, 'orch_notice', ?, 'claimed', ?, ?)",
            (key, subject, tx.ctx.now_utc, tx.ctx.now_utc),
        )
        return f"notice_claimed {key}"

    return _write(call, "notice-claim", {"key": key, "subject": subject}, body)


def notice_done(call: Call, *, key: str, state: str, error: str | None = None) -> str:
    """Record the result of the send of a claimed notice."""
    _text("key", key)
    _choice("state", NOTICE_STATES, state)
    if error is not None:
        _text("error", error)

    def body(tx: cs.Tx) -> str:
        row = tx.row(
            "SELECT 1 FROM notices WHERE notice_key = ? AND kind = 'orch_notice'",
            (key,),
        )
        if row is None:
            raise StoreBad("store_bad:key", "no claimed notice has this key")
        tx.con.execute(
            "UPDATE notices SET state = ?, attempts = attempts + 1, last_attempt_utc = ?,"
            " sent_utc = ?, last_error = ? WHERE notice_key = ?",
            (
                state,
                tx.ctx.now_utc,
                tx.ctx.now_utc if state == "sent" else None,
                error,
                key,
            ),
        )
        return f"notice_done {key} {state}"

    return _write(
        call, "notice-done", {"key": key, "state": state, "error": error}, body
    )


# --- the command line ---------------------------------------------------------------


class Parser(argparse.ArgumentParser):
    """A parser that raises ``ArgumentBad`` with the name of the bad argument."""

    def error(self, message: str) -> NoReturn:
        """Raise the first argument that the message names, else ``verb``."""
        match = re.search(r"--([a-z][a-z0-9-]*)", message)
        name = "verb" if match is None else match.group(1).replace("-", "_")
        raise ArgumentBad(name, message)


def run_cli(
    prefix: str, parser: argparse.ArgumentParser, argv: Sequence[str] | None
) -> int:
    """Run the verb of the command line and return the exit code.

    A refusal is one line on stdout and one JSON line on stderr. ``prefix`` starts the line
    of a bad command line.
    """
    try:
        args = parser.parse_args(argv)
        run = cast("Callable[[argparse.Namespace], int]", args.run)
        return run(args)
    except ArgumentBad as exc:
        return _refuse(f"{prefix}:{exc.name}", str(exc), cs.EXIT_USAGE)
    except StoreBad as exc:
        return _refuse(exc.reason, exc.detail, cs.EXIT_USAGE)
    except cs.UsageError as exc:
        return _refuse(f"{prefix}:usage", str(exc), cs.EXIT_USAGE)
    except cs.Refusal as exc:
        return _refuse(exc.error, exc.message, cs.EXIT_REFUSED)
    except cs.StoreBusy as exc:
        return _refuse("store_busy", str(exc), cs.EXIT_BUSY)
    except sqlite3.Error as exc:
        error = _sqlite_error(exc)
        code = cs.EXIT_BUSY if error == "store_busy" else cs.EXIT_REFUSED
        return _refuse(error, str(exc), code)


def _refuse(line: str, detail: str, code: int) -> int:
    """Print a refusal and return its exit code."""
    log("warning", "refused", reason=line, detail=detail, exit=code)
    emit(line)
    return code


def _sqlite_error(exc: sqlite3.Error) -> str:
    """The refusal of a store error, as ``credits_state.py`` names it."""
    code = cs.sqlite_code(exc)
    if code in cs.SQLITE_BUSY_CODES:
        return "store_busy"
    if code in cs.SQLITE_CORRUPT_CODES or "not a database" in str(exc):
        return "store_corrupt"
    if isinstance(exc, sqlite3.IntegrityError):
        return "constraint_violation"
    return "store_unavailable"


def call_of(args: argparse.Namespace) -> Call:
    """The store call of the arguments that every verb has."""
    return Call(str(args.db), str(args.op), args.now_utc)


def _exit_code(text: str) -> int | None:
    """The ``--exit`` value; ``none`` is a null exit (``REAPER``)."""
    if text == "none":
        return None
    return int(_match("exit", EXIT_CODE_RE, text))


def _pid(text: str) -> int:
    """The ``--pid`` value."""
    return int(_match("pid", PID_RE, text))


def _record_file(path: str) -> dict[str, Any]:
    """The record of the ``--record`` file; any fault is ``store_bad:record``."""
    try:
        return load_record(Path(path))
    except RecordBad as exc:
        raise StoreBad("store_bad:record", f"{exc.key}: {exc}") from exc


# Each verb: its arguments (``?`` marks an optional one) and its call.
VERBS: dict[str, tuple[tuple[str, ...], Callable[[argparse.Namespace], str]]] = {
    "campaign-open": (
        ("charter", "session", "message", "repo?"),
        lambda a: campaign_open(
            call_of(a),
            charter=a.charter,
            session=a.session,
            message=a.message,
            repo=ROOT if a.repo is None else Path(a.repo),
        ),
    ),
    "campaign-close": (
        ("campaign",),
        lambda a: campaign_close(call_of(a), campaign=a.campaign),
    ),
    "session-add": (
        ("campaign", "session", "kind", "authority?", "ledger-id?"),
        lambda a: session_add(
            call_of(a),
            campaign=a.campaign,
            session=a.session,
            kind=a.kind,
            authority=a.authority,
            ledger_id=a.ledger_id,
        ),
    ),
    "session-state": (
        ("campaign", "session", "state"),
        lambda a: session_state(
            call_of(a), campaign=a.campaign, session=a.session, state=a.state
        ),
    ),
    "job-starting": (
        ("campaign", "session", "kind"),
        lambda a: job_starting(
            call_of(a), campaign=a.campaign, session=a.session, kind=a.kind
        ),
    ),
    "job-running": (
        ("job", "run-id"),
        lambda a: job_running(call_of(a), job=a.job, run_id=a.run_id),
    ),
    "job-end": (
        ("job", "exit"),
        lambda a: job_end(call_of(a), job=a.job, exit_code=_exit_code(a.exit)),
    ),
    "ledger-add": (
        ("record",),
        lambda a: ledger_add(call_of(a), record=_record_file(a.record)),
    ),
    "ledger-uphold": (
        ("id", "message"),
        lambda a: ledger_uphold(call_of(a), ledger_id=a.id, message=a.message),
    ),
    "ledger-overturn": (
        ("id", "to", "message"),
        lambda a: ledger_overturn(
            call_of(a), ledger_id=a.id, option=a.to, message=a.message
        ),
    ),
    "jury-vote": (
        ("ledger-id", "member", "vote", "blind"),
        lambda a: jury_vote(
            call_of(a),
            ledger_id=a.ledger_id,
            member=a.member,
            vote=a.vote,
            blind=_choice("blind", ("true", "false"), a.blind) == "true",
        ),
    ),
    "land-enqueue": (
        ("campaign", "session", "journal-run", "journal-dir"),
        lambda a: land_enqueue(
            call_of(a),
            campaign=a.campaign,
            session=a.session,
            journal_run=a.journal_run,
            journal_dir=a.journal_dir,
        ),
    ),
    "land-state": (
        ("id", "state"),
        lambda a: land_state(
            call_of(a), land_id=int(_match("id", LAND_ID_RE, a.id)), state=a.state
        ),
    ),
    "session-move": (
        ("campaign", "session", "from", "to", "via?", "repo?", "run?"),
        lambda a: session_move(
            call_of(a),
            campaign=a.campaign,
            session=a.session,
            frm=getattr(a, "from"),
            to=a.to,
            via=a.via,
            repo=a.repo,
            run=a.run_name,
        ),
    ),
    "job-admit": (
        ("campaign", "session", "kind", "claims?"),
        lambda a: job_admit(
            call_of(a),
            campaign=a.campaign,
            session=a.session,
            kind=a.kind,
            claims=_paths("claims", "[]" if a.claims is None else a.claims),
        ),
    ),
    "job-launch": (
        ("job", "run-id"),
        lambda a: job_launch(call_of(a), job=a.job, run_id=a.run_id),
    ),
    "job-unknown": (("job",), lambda a: job_unknown(call_of(a), job=a.job)),
    "job-beat": (("job",), lambda a: job_beat(call_of(a), job=a.job)),
    "manifest-put": (
        ("job", "body"),
        lambda a: manifest_put(call_of(a), job=a.job, manifest=_manifest_body(a.body)),
    ),
    "cap-issue": (
        (
            "id",
            "job",
            "issuer",
            "base",
            "plan-sha256",
            "policy-digest",
            "authority-ref",
            "scope",
            "ops",
            "expires-at",
        ),
        lambda a: cap_issue(
            call_of(a),
            cap=Capability(
                cap_id=a.id,
                job=a.job,
                issuer=a.issuer,
                base=a.base,
                plan_sha256=a.plan_sha256,
                policy_digest=a.policy_digest,
                authority_ref=a.authority_ref,
                scope=tuple(_paths("scope", a.scope)),
                ops=tuple(_paths("ops", a.ops)),
                expires_at=a.expires_at,
            ),
        ),
    ),
    "cap-revoke": (("id",), lambda a: cap_revoke(call_of(a), cap_id=a.id)),
    "cap-consume": (
        ("id", "job", "plan-sha256", "paths", "operation"),
        lambda a: cap_consume(
            call_of(a),
            cap_id=a.id,
            job=a.job,
            plan_sha256=a.plan_sha256,
            paths=_paths("paths", a.paths),
            operation=a.operation,
        ),
    ),
    "lease-take": (
        ("holder", "pid", "created-at", "boot-id"),
        lambda a: lease_take(
            call_of(a),
            holder=a.holder,
            pid=_pid(a.pid),
            created_at=a.created_at,
            boot_id=a.boot_id,
        ),
    ),
    "lease-drop": (("holder",), lambda a: lease_drop(call_of(a), holder=a.holder)),
    "campaign-pause": (
        ("campaign",),
        lambda a: campaign_pause(call_of(a), campaign=a.campaign),
    ),
    "campaign-resume": (
        ("campaign",),
        lambda a: campaign_resume(call_of(a), campaign=a.campaign),
    ),
    "note-add": (
        ("campaign", "session", "kind", "text"),
        lambda a: note_add(
            call_of(a), campaign=a.campaign, session=a.session, kind=a.kind, text=a.text
        ),
    ),
    "notice-claim": (
        ("key", "subject"),
        lambda a: notice_claim(call_of(a), key=a.key, subject=a.subject),
    ),
    "notice-done": (
        ("key", "state", "error?"),
        lambda a: notice_done(call_of(a), key=a.key, state=a.state, error=a.error),
    ),
}


# Each read verb (MEU-962): its arguments and its run. It takes no ``--op``: it writes nothing.
READ_VERBS: dict[str, tuple[tuple[str, ...], Callable[[argparse.Namespace], int]]] = {
    "exemption-show": (("campaign", "session", "repo?"), _show),
    "exemption-count": (("campaign?",), _count),
}


# The parser keeps the handler of a verb in ``run`` (``set_defaults``), so an argument named
# ``run`` takes another destination.
ARG_DEST = {"run": "run_name"}


def add_arguments(parser: argparse.ArgumentParser, names: Sequence[str]) -> None:
    """Add one ``--name`` for each name; a name with ``?`` is optional."""
    for name in names:
        flag = name.removesuffix("?")
        dest = ARG_DEST.get(flag, flag.replace("-", "_"))
        parser.add_argument(f"--{flag}", dest=dest, required=not name.endswith("?"))


def _print_write(
    write: Callable[[argparse.Namespace], str],
) -> Callable[[argparse.Namespace], int]:
    """A verb that prints the line of its write."""

    def run(args: argparse.Namespace) -> int:
        emit(write(args))
        return cs.EXIT_OK

    return run


def build_parser() -> Parser:
    """The command line."""
    parser = Parser(
        prog="orch_store.py",
        allow_abbrev=False,
        description="The campaign state and the decision ledger.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb, (names, write) in VERBS.items():
        sub = verbs.add_parser(verb, allow_abbrev=False)
        add_arguments(sub, ("db", "op", *names, "now-utc?"))
        sub.set_defaults(run=_print_write(write))
    for verb, (names, run) in READ_VERBS.items():
        sub = verbs.add_parser(verb, allow_abbrev=False)
        add_arguments(sub, ("db", *names))
        sub.set_defaults(run=run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one verb and return the exit code."""
    return run_cli("store_bad", build_parser(), argv)


if __name__ == "__main__":
    raise SystemExit(main())
