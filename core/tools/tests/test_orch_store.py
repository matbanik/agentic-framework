"""MEU-930 the orchestration store: AC-930.1 and AC-930.2 (plan 2026-11-05-ao3-charter-ledger-store).

Row 930-R writes these tests before schema step 12 and ``tools/orch_store.py`` exist, so they
fail first (RED). Each test reaches a new symbol inside its body, after a plain check that the
file is there, so the file collects on the tree without them (G19). Do not skip, only, or
early-return (G36). The one exact pin of the newest step is in ``tests/tooling/test_orch_tick.py``
(AO3-D7, the AO4 ``SCHEMA_PIN``); the checks here are relative to ``cs.SCHEMA_VERSION``.

The contract these tests fix for ``orch_store.py <verb> --db <store> --op <key>
[--now-utc <time>] ...`` (``--now-utc`` is the test clock, as in ``credits_state.py``):

* ``campaign-open --charter <path> --session <transcript> --message <uuid> [--repo <dir>]``;
  ``campaign-close --campaign``; ``session-add --campaign --session --kind [--authority <uuid>]
  [--ledger-id L-n]``; ``session-state --campaign --session --state``.
* ``job-starting --campaign --session --kind`` (its ``--op`` is the key of the job);
  ``job-running --job <op> --run-id``; ``job-end --job <op> --exit <int>``.
* ``ledger-add --record <json file>`` (the record keys without ``id``, which the store gives);
  ``ledger-uphold --id L-n --message <uuid>``; ``ledger-overturn --id L-n --to <option>
  --message <uuid>``; ``jury-vote --ledger-id L-n --member --vote --blind true|false``.
* ``land-enqueue --campaign --session --journal-run --journal-dir``; ``land-state --id --state``.

Exit 0 is done, or the line ``op_seen <op>`` for a repeat; exit 2 has the refusal on its own
line of stdout or stderr; exit 3 is a refusal of the store. Every test uses a store and a fixture
repository under ``tmp_path``; no flag is patched.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import io
import json
import re
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools.tests.run_parameters_fixtures import build_fixture as bf
from test_credits_state import (
    ROOT,
    Out,
    Store,
    accept_args,
    at,
    child_env,
    finish,
    launched_args,
    parse_out,
    request_args,
    run_cli,
    write_manifest,
)
from tools import credits_state as cs

pytestmark = [pytest.mark.integration, pytest.mark.timeout(600)]

STORE_TOOL = ROOT / "tools" / "orch_store.py"
QUOTA_TOOL = ROOT / "tools" / "orch_quota.py"
GROUPING_REL = f".agent/context/grouping/{bf.GROUPING}.md"
#: A day after every clock that a test can see (the fixture clock and the real clock).
FAR = "2099-12-31T23:59:59Z"
CREDITS_SESSION = "bbbbbbbb-0000-4000-8000-000000000002"
OTHER_UUID = "cccccccc-0000-4000-8000-000000000003"
JOURNAL_DIR = "{{PROJECT_ROOT}}/.git"
LIMITS: dict[str, Any] = {
    "max_claude_workers": 2,
    "max_codex_reviews": 5,
    "restarts_per_hour": 2,
    "resume_after_usage_limit": True,
}
RECORD_KEYS = {
    "id",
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
}
TABLES: dict[str, set[str]] = {
    "campaigns": {
        "id",
        "charter_path",
        "charter_sha256",
        "authority_uuid",
        "state",
        "max_claude_workers",
        "max_codex_reviews",
        "restarts_per_hour",
        "resume_after_usage_limit",
        "tier_b",
        "expires",
        "opened_at",
        "closed_at",
    },
    "campaign_sessions": {
        "campaign",
        "session",
        "state",
        "kind",
        "authority_uuid",
        "ledger_id",
    },
    "jobs": {"op", "campaign", "session", "kind", "state", "run_id", "exit"},
    "ledger": RECORD_KEYS,
    "jury_votes": {"ledger_id", "member", "vote", "blind", "at"},
    "land_queue": {
        "id",
        "campaign",
        "session",
        "journal_run",
        "journal_dir",
        "state",
        "op",
        "at",
    },
}
VERBS = (
    "campaign-open",
    "campaign-close",
    "session-add",
    "session-state",
    "job-starting",
    "job-running",
    "job-end",
    "ledger-add",
    "ledger-uphold",
    "ledger-overturn",
    "jury-vote",
    "land-enqueue",
    "land-state",
)
WRITERS = {"tools/orch_store.py", "tools/credits_state.py"}
#: SQL keywords in capitals, as in the repository; prose ("update ledger") is not a match.
WRITE_SQL = re.compile(
    r"\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM"
    r"|DROP\s+TABLE|ALTER\s+TABLE)\s+[\"'`\[]?"
    r"(campaigns|campaign_sessions|jobs|ledger|jury_votes|land_queue)\b"
    r"|\b(?:insert\s+into|replace\s+into|delete\s+from)\s+"
    r"(?:campaigns|campaign_sessions|jobs|ledger|jury_votes|land_queue)\b"
)
#: The verbs of ``credits_msg.py`` at the base of the plan; a worker has no other write path.
MSG_VERBS = {"ack", "applied", "report", "decision", "wait", "tree", "phase"}


# --- helpers ------------------------------------------------------------------------------


class Said:
    """The exit code and the output of one command."""

    def __init__(self, code: int, stdout: str, stderr: str) -> None:
        self.code = code
        self.stdout = stdout
        self.stderr = stderr

    @property
    def lines(self) -> list[str]:
        """Each line of both streams, without the line ends."""
        text = f"{self.stdout}\n{self.stderr}"
        return [line.strip() for line in text.splitlines() if line.strip()]

    @property
    def records(self) -> list[dict[str, Any]]:
        """Each line that is one JSON object."""
        found: list[dict[str, Any]] = []
        for line in self.lines:
            with contextlib.suppress(ValueError):
                value: Any = json.loads(line)
                if isinstance(value, dict):
                    found.append(value)
        return found

    def __repr__(self) -> str:
        return f"exit {self.code}: {self.lines}"


def _main(module: str, argv: Sequence[str], env: Mapping[str, str] | None) -> Said:
    """Run ``main(argv)`` of a tool in this process."""
    main = getattr(importlib.import_module(f"tools.{module}"), "main", None)
    assert callable(main), f"tools/{module}.py has no main"
    out, err = io.StringIO(), io.StringIO()
    code: object = None
    with contextlib.ExitStack() as stack:
        if env is not None:
            stack.enter_context(bf.patched_environ(dict(env)))
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        try:
            code = main(list(argv))
        except SystemExit as exc:
            code = exc.code
    assert isinstance(code, int), (code, out.getvalue(), err.getvalue())
    return Said(code, out.getvalue(), err.getvalue())


def _store(
    db: Path,
    verb: str,
    *args: str,
    op: str,
    now: int = 0,
    env: Mapping[str, str] | None = None,
) -> Said:
    """One ``orch_store.py`` verb on ``db`` at ``T0 + now``."""
    assert STORE_TOOL.is_file(), "tools/orch_store.py is absent"
    argv = [verb, "--db", str(db), "--op", op, "--now-utc", at(now), *args]
    return _main("orch_store", argv, env)


def _done(
    db: Path,
    verb: str,
    *args: str,
    op: str,
    now: int = 0,
    env: Mapping[str, str] | None = None,
) -> Said:
    """One verb that must succeed."""
    said = _store(db, verb, *args, op=op, now=now, env=env)
    assert said.code == 0, (verb, said)
    return said


def _refused(db: Path, verb: str, *args: str, op: str, expected: str) -> Said:
    """One verb that must be refused with exit 2 and ``expected`` and write nothing."""
    before = _dump(db)
    said = _store(db, verb, *args, op=op)
    assert said.code == 2, said
    assert expected in said.lines, said
    assert "Traceback" not in said.stderr, said
    assert _dump(db) == before
    return said


def _ready() -> None:
    """The store step and the store tool are there (the first assertion of a test)."""
    assert 12 in cs.SCHEMA_STEPS, "credits_state.py has no schema step 12"
    assert STORE_TOOL.is_file(), "tools/orch_store.py is absent"


def _new_db(tmp_path: Path) -> Path:
    """A new store of the version of the tool."""
    root = tmp_path / "credits"
    root.mkdir(exist_ok=True)
    st = Store(root)
    st.init()
    return st.db


def _rows(db: Path, sql: str, *params: Any) -> list[dict[str, Any]]:
    """The rows of one query."""
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.row_factory = sqlite3.Row
        return [dict(row) for row in con.execute(sql, params).fetchall()]


def _one(db: Path, sql: str, *params: Any) -> dict[str, Any]:
    """The one row of a query."""
    rows = _rows(db, sql, *params)
    assert len(rows) == 1, (sql, params, rows)
    return rows[0]


def _columns(db: Path, table: str) -> set[str]:
    return {str(row["name"]) for row in _rows(db, f'PRAGMA table_info("{table}")')}


def _tables(db: Path) -> set[str]:
    sql = "SELECT name FROM sqlite_master WHERE type = 'table'"
    return {str(row["name"]) for row in _rows(db, sql)}


def _version(db: Path) -> int:
    return int(_one(db, "PRAGMA user_version")["user_version"])


def _transitions(db: Path) -> int:
    return int(_one(db, "SELECT COUNT(*) AS n FROM transitions")["n"])


def _dump(db: Path) -> dict[str, list[dict[str, Any]]]:
    """Each row of each table of the store."""
    return {name: _rows(db, f'SELECT * FROM "{name}"') for name in sorted(_tables(db))}


def _ownership(sid: str) -> list[str]:
    """The Session Ownership lines of one session that owns no file."""
    return [
        f"  {sid}:",
        "    tier: 1",
        "    owns: []",
        "    after: []",
        "    size: small",
        "    vm: false",
        "    e2e: false",
        "    hold: null",
    ]


def _build(tmp_path: Path) -> bf.Fixture:
    """A fixture repository whose grouping has a progress and an ownership section."""
    fx = bf.build(tmp_path / "fx", ROOT)
    text = fx.grouping_path.read_text(encoding="utf-8")
    extra = [
        "",
        "## Session Progress",
        "",
        "| Session | Status | Plan folder | Completed | Notes |",
        "|---------|--------|-------------|-----------|-------|",
        "| FX1 | pending | — | — | n |",
        "| FX2 | pending | — | — | n |",
        "",
        "## Session Ownership",
        "",
        "```yaml",
        "sessions:",
        *(line for sid in ("FX1", "FX2") for line in _ownership(sid)),
        "```",
        "",
    ]
    fx.grouping_path.write_bytes((text + "\n".join(extra)).encode("utf-8"))
    return fx


def _digest(text: str) -> str:
    """The digest of a grouping text without its ``## Session Progress`` section."""
    kept: list[str] = []
    inside = False
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            inside = line.strip() == "## Session Progress"
        if not inside:
            kept.append(line)
    return f"sha256:{hashlib.sha256(''.join(kept).encode('utf-8')).hexdigest()}"


def _charter(fx: bf.Fixture, name: str, **limits: Any) -> Path:
    """Write a valid charter of the two fixture sessions; return its path."""
    values = {**LIMITS, **limits}
    grouping = fx.grouping_path.read_bytes().decode("utf-8")
    workers = ("max_claude_workers", "max_codex_reviews")
    resume = ("resume_after_usage_limit", "restarts_per_hour")
    data: dict[str, Any] = {
        "charter": "campaign-charter/1",
        "id": name,
        "sessions": ["FX1", "FX2"],
        "order_rule": "advice only",
        "expires": FAR,
        "groupings": [{"path": GROUPING_REL, "sha256": _digest(grouping)}],
        "backends": {"default": "subscription-p", "allowed": ["subscription-p"]},
        "concurrency": {key: values[key] for key in workers},
        "decisions": {
            "mode": "hdp",
            "tier_b": {"M-5": "off", "M-6": "shadow", "M-8": "on"},
            "max_tier_b_rulings_per_day": 3,
            "pause_tier_b_on_any_overturn": True,
        },
        "quota": {key: values[key] for key in resume},
        "routing_policy": None,
        "commits": "none",
        "push": "never",
    }
    rel = f".agent/context/orchestration/{name}.charter.yaml"
    return fx.write_text(rel, yaml.safe_dump(data, sort_keys=False))


def _typed(fx: bf.Fixture, path: Path) -> str:
    """Type the start line of a charter; return the message uuid."""
    rel = path.relative_to(fx.repo).as_posix()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return fx.add_human(f"orchestrate start {rel} sha256:{digest}")


def _open_args(fx: bf.Fixture, path: Path, message: str) -> tuple[str, ...]:
    who = ("--session", fx.session, "--message", message)
    return ("--charter", str(path), *who, "--repo", str(fx.repo))


def _open(fx: bf.Fixture, db: Path, name: str, *, now: int = 0, **limits: Any) -> str:
    """Open a campaign with a typed charter; return the message uuid."""
    path = _charter(fx, name, **limits)
    uid = _typed(fx, path)
    args = _open_args(fx, path, uid)
    _done(db, "campaign-open", *args, op=f"open-{name}", now=now, env=fx.env())
    return uid


def _campaign(tmp_path: Path) -> tuple[bf.Fixture, Path, str]:
    """A fixture repository, a store with the open campaign of FX1, its authority uuid."""
    _ready()
    fx = _build(tmp_path)
    db = _new_db(tmp_path)
    uid = _open(fx, db, "camp-1")
    _done(db, "session-add", *FX1, "--kind", "planned", op="setup-session")
    return fx, db, uid


def _record(tmp_path: Path, name: str = "record", **over: Any) -> Path:
    """Write the JSON file of one valid ledger record (the store gives the id)."""
    data: dict[str, Any] = {
        "campaign": "camp-1",
        "session": "FX1",
        "stage": "execution",
        "tier": "B",
        "m_class": "M-5",
        "question": "Which text does the card show?",
        "options": [
            {"id": "A", "text": "show the text"},
            {"id": "B", "text": "hide the row"},
        ],
        "chosen": "A",
        "tldr": "The card shows the text.",
        "evidence": ["tools/orch.py:1"],
        "precedents": ["D-1"],
        "research": {"engine": "none", "sources": 0},
        "jury": {"members": ["m1", "m2"], "votes": ["A", "A"], "blind": True},
        "reversal_cost": "low",
        "dependents": [],
        "commits": [],
        "status": "provisional",
        "review_by": "2099-12-31",
        "revisit_if": "a user report",
        "human_message_reference": None,
    }
    data.update(over)
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
    return path


FX1 = ("--campaign", "camp-1", "--session", "FX1")
FX2 = ("--campaign", "camp-1", "--session", "FX2")


def _land_id(db: Path) -> str:
    return str(_one(db, "SELECT id FROM land_queue")["id"])


def _script(
    fx: bf.Fixture, db: Path, tmp_path: Path
) -> list[tuple[str, Callable[[], tuple[str, ...]]]]:
    """Each verb once, in an order that works, with a call that gives its arguments."""
    path = _charter(fx, "camp-2")
    uid = _typed(fx, path)
    record = str(_record(tmp_path))
    _done(db, "ledger-add", "--record", record, op="setup-record")
    answer = fx.add_human("an answer")
    vote = ("--ledger-id", "L-1", "--member", "m1", "--vote", "A", "--blind", "true")
    journal = ("--journal-run", "run-journal-1", "--journal-dir", JOURNAL_DIR)
    job = "op-job-starting"
    return [
        ("campaign-open", lambda: _open_args(fx, path, uid)),
        ("session-add", lambda: (*FX2, "--kind", "planned")),
        ("session-state", lambda: (*FX1, "--state", "running")),
        ("job-starting", lambda: (*FX1, "--kind", "worker")),
        ("job-running", lambda: ("--job", job, "--run-id", "run-1")),
        ("job-end", lambda: ("--job", job, "--exit", "0")),
        ("ledger-add", lambda: ("--record", record)),
        ("jury-vote", lambda: vote),
        ("ledger-uphold", lambda: ("--id", "L-1", "--message", answer)),
        ("ledger-overturn", lambda: ("--id", "L-2", "--to", "B", "--message", answer)),
        ("land-enqueue", lambda: (*FX1, *journal)),
        ("land-state", lambda: ("--id", _land_id(db), "--state", "landing")),
        ("campaign-close", lambda: ("--campaign", "camp-2")),
    ]


class Trace:
    """The SQL statements of every connection that a call opens."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.statements: list[str] = []
        connect = sqlite3.connect

        def traced(*args: Any, **kwargs: Any) -> sqlite3.Connection:
            con = connect(*args, **kwargs)
            con.set_trace_callback(self.statements.append)
            return con

        monkeypatch.setattr(sqlite3, "connect", traced)

    def count(self, pattern: str) -> int:
        """The number of statements that start with ``pattern``."""
        found = [re.match(pattern, text.strip(), re.I) for text in self.statements]
        return sum(match is not None for match in found)


# --- AC-930.1: the tables, the migration and the verbs ---------------------------------------


def test_f2p_ac930_1_schema_version_pin() -> None:
    """Step 12 is there, and the steps run from 1 to the newest (the exact pin is in AO4)."""
    assert cs.SCHEMA_VERSION >= 12
    assert set(cs.SCHEMA_STEPS) == set(range(1, cs.SCHEMA_VERSION + 1))


@pytest.mark.parametrize("table", sorted(TABLES))
def test_f2p_ac930_1_tables_created(tmp_path: Path, table: str) -> None:
    """Step 12 makes each table with the columns of 930-a."""
    db = _new_db(tmp_path)
    assert table in _tables(db)
    missing = TABLES[table] - _columns(db, table)
    assert not missing, (table, missing)


def test_f2p_ac930_1_primary_keys(tmp_path: Path) -> None:
    """The primary keys of 930-a: a campaign, a job and a record are unique."""
    db = _new_db(tmp_path)
    for table, column in {"campaigns": "id", "jobs": "op", "ledger": "id"}.items():
        info = _rows(db, f'PRAGMA table_info("{table}")')
        found = [str(row["name"]) for row in info if row["pk"]]
        assert found == [column], (table, found)


def _old_store(db: Path, schema: int) -> None:
    """A store of ``schema`` with one run and one quota event."""
    when = "2026-10-15T09:00:00Z"
    with contextlib.closing(sqlite3.connect(db)) as con:
        for step in range(1, schema + 1):
            for statement in cs.SCHEMA_STEPS[step]:
                con.execute(statement)
        con.execute(f"PRAGMA user_version = {schema}")
        con.execute(
            "INSERT INTO runs (run_id, state, kind, supervision, created_utc, updated_utc) "
            "VALUES ('old', 'stopped', 'exec', 'job', ?, ?)",
            (when, when),
        )
        con.execute(
            "INSERT INTO quota_events (at_utc, kind) VALUES (?, 'clean_end')", (when,)
        )
        con.commit()


@pytest.mark.parametrize("point", cs.CRASH_POINTS["init"])
def test_f2p_ac930_1_migration_crash_points(tmp_path: Path, point: str) -> None:
    """A v11 store is at 11 or at the newest step after a crash, never between; then it moves."""
    db = tmp_path / "state.db"
    _old_store(db, 11)
    env = {"CREDITS_TEST_CRASH_AT": f"init:{point}"}
    first = run_cli(db, "init", env=env)
    assert first.code == 9, first.show()
    done = point == "after_commit"
    new = set(TABLES)
    assert _version(db) == (cs.SCHEMA_VERSION if done else 11)
    assert new & _tables(db) == (new if done else set())
    assert run_cli(db, "init").code == 0
    assert _version(db) == cs.SCHEMA_VERSION
    assert new <= _tables(db)
    assert [row["run_id"] for row in _rows(db, "SELECT run_id FROM runs")] == ["old"]
    assert _one(db, "SELECT kind FROM quota_events")["kind"] == "clean_end"


def test_f2p_ac930_1_store_tool_migrates_an_old_store(tmp_path: Path) -> None:
    """The first verb on a v11 store brings it to the newest step and keeps its rows."""
    _ready()
    fx = _build(tmp_path)
    db = tmp_path / "state.db"
    _old_store(db, 11)
    _open(fx, db, "camp-1")
    assert _version(db) == cs.SCHEMA_VERSION
    assert _one(db, "SELECT id FROM campaigns")["id"] == "camp-1"
    assert _one(db, "SELECT run_id FROM runs")["run_id"] == "old"


def test_f2p_ac930_1_newer_store_is_refused(tmp_path: Path) -> None:
    """The store tool keeps the ``schema_too_new`` refusal of the engine, with no write."""
    _ready()
    db = _new_db(tmp_path)
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.execute(f"PRAGMA user_version = {cs.SCHEMA_VERSION + 1}")
    before = _dump(db)
    said = _store(db, "session-add", *FX1, "--kind", "planned", op="op-1")
    assert said.code == 3, said
    assert any("schema_too_new" in line for line in said.lines), said
    assert _dump(db) == before


@pytest.mark.parametrize("verb", VERBS)
def test_f2p_ac930_1_each_verb_one_transaction_one_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verb: str
) -> None:
    """Each verb is one ``BEGIN IMMEDIATE``, one COMMIT and one ``transitions`` row."""
    fx, db, _ = _campaign(tmp_path)
    script = _script(fx, db, tmp_path)
    names = [name for name, _ in script]
    for name, args in script[: names.index(verb)]:
        _done(db, name, *args(), op=f"op-{name}", env=fx.env())
    words = script[names.index(verb)][1]()
    before = _transitions(db)
    with monkeypatch.context() as patch:
        trace = Trace(patch)
        _done(db, verb, *words, op=f"op-{verb}", env=fx.env())
    assert _transitions(db) == before + 1
    assert trace.count(r"BEGIN\s+IMMEDIATE") == 1, trace.statements
    assert trace.count(r"BEGIN") == 1, trace.statements
    assert trace.count(r"COMMIT") == 1, trace.statements
    inside = False
    for text in trace.statements:
        word = text.strip().split(None, 1)[0].upper()
        if word in ("BEGIN", "COMMIT"):
            inside = word == "BEGIN"
        elif word in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
            assert inside, text


def test_f2p_ac930_1_campaign_open_stores_the_verified_limits(tmp_path: Path) -> None:
    """The campaign row has the charter, the authority and the limits of the check."""
    fx, db, uid = _campaign(tmp_path)
    row = _one(db, "SELECT * FROM campaigns")
    rel = ".agent/context/orchestration/camp-1.charter.yaml"
    digest = hashlib.sha256((fx.repo / rel).read_bytes()).hexdigest()
    assert row["id"] == "camp-1"
    assert str(row["charter_path"]).replace("\\", "/").endswith(rel)
    assert str(row["charter_sha256"]).removeprefix("sha256:") == digest
    assert row["authority_uuid"] == uid
    assert row["state"] == "open"
    assert row["max_claude_workers"] == 2
    assert row["max_codex_reviews"] == 5
    assert row["restarts_per_hour"] == 2
    assert bool(row["resume_after_usage_limit"]) is True
    assert row["expires"] == FAR
    assert json.loads(row["tier_b"]) == {"M-5": "off", "M-6": "shadow", "M-8": "on"}
    assert row["opened_at"] == at(0)
    assert row["closed_at"] is None
    _done(db, "campaign-close", "--campaign", "camp-1", op="close-1", now=30)
    row = _one(db, "SELECT * FROM campaigns")
    assert (row["state"], row["closed_at"]) == ("closed", at(30))


@pytest.mark.parametrize("case", ["not_typed", "sha_mismatch", "schema"])
def test_f2p_ac930_1_campaign_open_needs_the_check(tmp_path: Path, case: str) -> None:
    """A charter that fails the check of 929-b opens no campaign and writes nothing."""
    _ready()
    fx = _build(tmp_path)
    db = _new_db(tmp_path)
    workers = 9 if case == "schema" else 2
    path = _charter(fx, "camp-1", max_claude_workers=workers)
    message = _typed(fx, path)
    expected = "charter_bad:schema:/concurrency/max_claude_workers"
    if case == "not_typed":
        message, expected = str(uuid.uuid4()), "charter_bad:not_typed"
    elif case == "sha_mismatch":
        path.write_bytes(path.read_bytes() + b"# more\n")
        expected = "charter_bad:charter_sha_mismatch"
    before = _dump(db)
    args = _open_args(fx, path, message)
    said = _store(db, "campaign-open", *args, op="open-1", env=fx.env())
    assert said.code == 2, said
    assert any(line.startswith(expected) for line in said.lines), said
    assert _dump(db) == before


def test_f2p_ac930_1_land_queue_references_journal_run(tmp_path: Path) -> None:
    """A row holds the AG4 journal run and the common dir of its repository (AO3-D1 A)."""
    _, db, _ = _campaign(tmp_path)
    land = (*FX1, "--journal-run", "20261125T101112Z-ab", "--journal-dir")
    _done(db, "land-enqueue", *land, JOURNAL_DIR, op="land-1", now=5)
    row = _one(db, "SELECT * FROM land_queue")
    assert row["journal_run"] == "20261125T101112Z-ab"
    assert row["journal_dir"] == JOURNAL_DIR
    assert (row["campaign"], row["session"]) == ("camp-1", "FX1")
    assert (row["state"], row["op"], row["at"]) == ("queued", "land-1", at(5))
    number = _land_id(db)
    for step, state in enumerate(("landing", "landed")):
        args = ("--id", number, "--state", state)
        _done(db, "land-state", *args, op=f"land-state-{step}")
        row = _one(db, "SELECT * FROM land_queue")
        assert row["state"] == state
        assert row["journal_run"] == "20261125T101112Z-ab"


@pytest.mark.parametrize("missing", ["--journal-run", "--journal-dir"])
def test_f2p_ac930_1_land_queue_needs_the_journal(tmp_path: Path, missing: str) -> None:
    """A queue row with no journal reference is refused."""
    _, db, _ = _campaign(tmp_path)
    words = {"--journal-run": "run-1", "--journal-dir": JOURNAL_DIR}
    del words[missing]
    args = [word for pair in words.items() for word in pair]
    expected = f"store_bad:{missing.lstrip('-').replace('-', '_')}"
    _refused(db, "land-enqueue", *FX1, *args, op="land-1", expected=expected)


@pytest.mark.parametrize("state", ["parked", "abandoned"])
def test_f2p_ac930_1_land_queue_other_states(tmp_path: Path, state: str) -> None:
    """A queued land can be parked or abandoned."""
    _, db, _ = _campaign(tmp_path)
    land = (*FX1, "--journal-run", "run-1", "--journal-dir", JOURNAL_DIR)
    _done(db, "land-enqueue", *land, op="land-1")
    _done(db, "land-state", "--id", _land_id(db), "--state", state, op="land-2")
    assert _one(db, "SELECT state FROM land_queue")["state"] == state


# --- AC-930.1: the governor reads the limits of the open campaigns (930-c) -------------------


def _registered(st: Store, run: str, *, now: int) -> None:
    """A registered subscription run on its own lane."""
    path = write_manifest(st, run, lane=f"tree:P:/lane-{run}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["launch"].update(
        auth="subscription", claude_version="2.1.327", allowed_tools=["Read", "Edit"]
    )
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    facts = ("--cli-version", "9.9.9", "--kit-revision", "kitrev-fixture")
    st.ok("register", "--run-id", run, "--manifest", str(path), *facts, now=now)
    st.ok("registered", "--run-id", run, "--task-hash", f"taskhash-{run}", now=now)


def _attempt(
    st: Store, run: str, n: int, *, now: int, resume: bool = False
) -> dict[str, Any]:
    """Request, accept and admit segment ``n`` at ``now``; return the admit answer."""
    st.ok("request", *request_args(run, n, resume=resume), now=now - 6)
    st.ok("accept", *accept_args(run, n, CREDITS_SESSION), now=now - 1)
    words = ("--attempt-id", f"att-{run}-{n}", "--segment-id", f"seg-{run}-{n}")
    return st.ok("admit", *words, now=now)


def _opened(st: Store, run: str, n: int = 1, *, now: int) -> None:
    """Admit and launch segment ``n``; it stays open."""
    answer = _attempt(st, run, n, now=now)
    assert answer["outcome"] == "admitted", answer
    st.ok("launched", *launched_args(f"seg-{run}-{n}", now + 1), now=now + 1)


class Part:
    """The segment fields that ``finish`` reads."""

    def __init__(self, run: str, n: int) -> None:
        self.segment_id = f"seg-{run}-{n}"


def _ended(st: Store, run: str, n: int = 1, *, now: int) -> None:
    """End segment ``n``; the run is then finalizing."""
    part: Any = Part(run, n)
    finish(st, part, now=now, total=1.0)


def _stopped(st: Store, run: str, *, now: int) -> None:
    """A run with one finished segment, stopped at ``now`` and ready for a resume."""
    _registered(st, run, now=now - 60)
    _opened(st, run, now=now - 40)
    _ended(st, run, now=now - 20)
    words = ("--run-id", run, "--to", "stopped", "--class", "unknown")
    st.ok("classify", *words, now=now)


def _restart(st: Store, run: str, now: int) -> dict[str, Any]:
    """One try to resume; an admitted segment ends."""
    answer = _attempt(st, run, 2, now=now, resume=True)
    if answer["outcome"] == "admitted":
        _ended(st, run, 2, now=now + 1)
    return answer


def _quota(db: Path, *args: str, now: int) -> Out:
    """One ``orch_quota.py`` call in its own process."""
    proc = subprocess.run(
        [sys.executable, str(QUOTA_TOOL), "--db", str(db), "--now-utc", at(now), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env(),
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    return parse_out(proc.returncode, proc.stdout, proc.stderr)


def _payload(out: Out) -> dict[str, Any]:
    """The answer of one governor call; a call with no answer fails the test."""
    assert out.payload is not None, out.show()
    return out.payload


def _answer(db: Path, *args: str, now: int) -> dict[str, Any]:
    """The answer of one governor call that must succeed."""
    out = _quota(db, *args, now=now)
    assert out.code == 0, out.show()
    return _payload(out)


def _refusals(text: str, name: str) -> list[dict[str, Any]]:
    """The structured records of a stderr text with this ``limit_name``."""
    records = Said(0, "", text).records
    return [record for record in records if record.get("limit_name") == name]


def _governed(tmp_path: Path) -> tuple[bf.Fixture, Store]:
    """A fixture repository and an initialized store."""
    _ready()
    root = tmp_path / "credits"
    root.mkdir(exist_ok=True)
    st = Store(root)
    st.init()
    return _build(tmp_path), st


def test_f2p_ac930_1_governor_reads_campaign_limits(tmp_path: Path) -> None:
    """The worker admit uses the least ``max_claude_workers`` of the open campaigns."""
    fx, st = _governed(tmp_path)
    _open(fx, st.db, "camp-1", max_claude_workers=2)
    _open(fx, st.db, "camp-2", max_claude_workers=1)
    for number, run in enumerate(("r1", "r2", "r3", "r4")):
        _registered(st, run, now=10 + number)
    _opened(st, "r1", now=100)
    answer = _attempt(st, "r2", 1, now=200)
    assert (answer["outcome"], answer["reason"]) == ("rejected", "at_capacity")
    state = _answer(st.db, "state", now=210)
    assert (state["cap"], state["window"]) == (1, 1)
    seen = _answer(st.db, "admit", "--kind", "claude", now=210)
    assert (seen["verdict"], seen["window"]) == ("at_capacity", 1)
    _done(st.db, "campaign-close", "--campaign", "camp-2", op="close-2", now=220)
    assert _answer(st.db, "state", now=230)["cap"] == 2
    _opened(st, "r3", now=300)
    answer = _attempt(st, "r4", 1, now=400)
    assert (answer["outcome"], answer["reason"]) == ("rejected", "at_capacity")
    _done(st.db, "campaign-close", "--campaign", "camp-1", op="close-1", now=410)
    state = _answer(st.db, "state", now=420)
    assert state["cap"] == cs.DEFAULT_MAX_CLAUDE_WORKERS
    assert state["window"] == cs.START_WINDOW


def test_f2p_ac930_1_governor_codex_limit(tmp_path: Path) -> None:
    """``admit --kind codex`` uses the least ``max_codex_reviews``, else ``REVIEW_CAP``."""
    fx, st = _governed(tmp_path)
    _open(fx, st.db, "camp-1", max_codex_reviews=5)
    _open(fx, st.db, "camp-2", max_codex_reviews=2)
    codex = ("admit", "--kind", "codex", "--running")
    out = _quota(st.db, *codex, "2", now=10)
    seen = _payload(out)
    assert (seen["verdict"], seen["window"]) == ("at_capacity", 2)
    [record] = _refusals(out.stderr, "reviews")
    assert (record["configured_value"], record["observed_value"]) == (2, 2)
    assert record["window"]
    assert _answer(st.db, *codex, "1", now=10)["verdict"] == "allow"
    _done(st.db, "campaign-close", "--campaign", "camp-2", op="close-2", now=20)
    assert _answer(st.db, *codex, "4", now=30)["verdict"] == "allow"
    assert _answer(st.db, *codex, "5", now=30)["verdict"] == "at_capacity"
    _done(st.db, "campaign-close", "--campaign", "camp-1", op="close-1", now=40)
    cap = int(importlib.import_module("tools.orch").REVIEW_CAP)
    last = _answer(st.db, *codex, str(cap), now=50)
    assert (last["verdict"], last["window"]) == ("at_capacity", cap)
    assert _answer(st.db, *codex, str(cap - 1), now=50)["verdict"] == "allow"


def test_f2p_ac930_1_governor_restart_limit(tmp_path: Path) -> None:
    """The restart breaker opens at the least ``restarts_per_hour`` of the open campaigns."""
    fx, st = _governed(tmp_path)
    _open(fx, st.db, "camp-1", restarts_per_hour=3)
    _open(fx, st.db, "camp-2", restarts_per_hour=2)
    for number in (1, 2, 3):
        _stopped(st, f"r{number}", now=number * 100)
    assert _restart(st, "r1", 2000)["outcome"] == "admitted"
    assert _answer(st.db, "state", now=2500)["breaker"]["open"] is False
    assert _restart(st, "r2", 3000)["outcome"] == "admitted"
    assert _answer(st.db, "state", now=3100)["breaker"]["open"] is True
    answer = _restart(st, "r3", 3200)
    assert (answer["outcome"], answer["reason"]) == ("rejected", "breaker_open")
    assert answer["quota"]["configured_value"] == 2, answer
    out = _quota(st.db, "admit", "--kind", "codex", "--running", "0", now=3300)
    assert _payload(out)["verdict"] == "breaker_open"
    [record] = _refusals(out.stderr, "restarts_per_hour")
    assert (record["configured_value"], record["observed_value"]) == (2, 2)


def test_f2p_ac930_1_governor_restart_limit_zero(tmp_path: Path) -> None:
    """A charter can set 0 restarts for each hour: the second resume is refused for sure."""
    fx, st = _governed(tmp_path)
    _open(fx, st.db, "camp-1", restarts_per_hour=0)
    for number in (1, 2):
        _stopped(st, f"r{number}", now=number * 100)
    _restart(st, "r1", 2000)
    answer = _restart(st, "r2", 3000)
    assert (answer["outcome"], answer["reason"]) == ("rejected", "breaker_open")


def test_f2p_ac930_1_governor_restart_limit_zero_first_resume(tmp_path: Path) -> None:
    """With 0 restarts for each hour the first resume is refused and starts nothing."""
    fx, st = _governed(tmp_path)
    _open(fx, st.db, "camp-1", restarts_per_hour=0)
    _stopped(st, "r1", now=100)
    segments = _rows(st.db, "SELECT segment_id, state FROM segments ORDER BY 1")
    answer = _restart(st, "r1", 2000)
    assert (answer["outcome"], answer["reason"]) == ("rejected", "breaker_open")
    assert answer["quota"]["configured_value"] == 0, answer
    after = _rows(st.db, "SELECT segment_id, state FROM segments ORDER BY 1")
    assert after == segments
    started = "SELECT seq FROM quota_events WHERE kind = 'resume_started'"
    assert _rows(st.db, started) == []


# --- AC-930.2: the only writer, the jobs and the op key --------------------------------------


def _sources() -> list[Path]:
    """Every script of the tools, the skills and the hooks that could write the store."""
    found: list[Path] = []
    for top in ("tools", ".agent/skills", ".claude/hooks"):
        for pattern in ("*.py", "*.ps1"):
            found += (ROOT / top).rglob(pattern)
    tests = ROOT / "tools" / "tests"
    return [path for path in found if path.is_file() and tests not in path.parents]


def _writes(text: str) -> list[str]:
    """Each write of a new table in a script; literals on many lines are one statement."""
    joined = re.sub(r"[\"']\s*\n\s*f?[\"']", "", text)
    return [match[0] for match in WRITE_SQL.finditer(joined)]


@pytest.mark.pins
def test_f2p_ac930_2_only_engine_writes_new_tables() -> None:
    """Only ``orch_store.py`` and ``credits_state.py`` hold SQL that writes the new tables."""
    _ready()
    assert _writes('con.execute("insert into ledger (id) VALUES (?)")')
    assert _writes('con.execute("UPDATE"\n    " land_queue SET state = ?")')
    assert _writes("we update ledger rows here") == []
    sources = {path.relative_to(ROOT).as_posix(): path for path in _sources()}
    known = WRITERS | {"tools/credits_msg.py", "tools/orch.py"}
    assert known <= set(sources), known - set(sources)
    bad = {
        rel: found
        for rel, path in sources.items()
        if rel not in WRITERS
        and (found := _writes(path.read_text(encoding="utf-8", errors="replace")))
    }
    assert bad == {}
    own = STORE_TOOL.read_text(encoding="utf-8")
    assert "transact(" in own, "orch_store.py does not write through transact"
    assert re.search(r"execute\s*\(\s*f?[\"']\s*BEGIN", own) is None


@pytest.mark.pins
def test_p2p_ac930_2_workers_keep_the_message_verbs() -> None:
    """``credits_msg.py`` keeps its verbs and does not reach the orchestration store."""
    text = (ROOT / "tools" / "credits_msg.py").read_text(encoding="utf-8")
    found = set(re.findall(r"add_parser\(\s*\"([a-z_-]+)\"", text))
    assert found >= MSG_VERBS, found
    assert "orch_store" not in text
    assert "orch_ledger" not in text


def test_f2p_ac930_2_job_starting_then_running(tmp_path: Path) -> None:
    """A job is ``starting`` with no run id, then ``running`` with it, then ``ended``."""
    _, db, _ = _campaign(tmp_path)
    _done(db, "job-starting", *FX1, "--kind", "worker", op="job-1", now=1)
    row = _one(db, "SELECT * FROM jobs")
    assert (row["op"], row["campaign"], row["session"]) == ("job-1", "camp-1", "FX1")
    assert (row["kind"], row["state"]) == ("worker", "starting")
    assert (row["run_id"], row["exit"]) == (None, None)
    _done(db, "job-running", "--job", "job-1", "--run-id", "run-7", op="job-1-run")
    row = _one(db, "SELECT * FROM jobs")
    assert (row["state"], row["run_id"], row["exit"]) == ("running", "run-7", None)
    _done(db, "job-end", "--job", "job-1", "--exit", "3", op="job-1-end")
    row = _one(db, "SELECT * FROM jobs")
    assert (row["state"], row["run_id"], row["exit"]) == ("ended", "run-7", 3)


@pytest.mark.parametrize("verb", ["job-running", "job-end"])
def test_f2p_ac930_2_job_needs_a_start(tmp_path: Path, verb: str) -> None:
    """A job that was not written as ``starting`` cannot run or end."""
    _, db, _ = _campaign(tmp_path)
    more = ("--run-id", "run-7") if verb == "job-running" else ("--exit", "0")
    _refused(db, verb, "--job", "job-x", *more, op="op-x", expected="store_bad:job")


@pytest.mark.parametrize("verb", VERBS)
def test_f2p_ac930_2_op_key_repeat_no_change(tmp_path: Path, verb: str) -> None:
    """A repeat of one op with the same arguments changes nothing and says ``op_seen``."""
    fx, db, _ = _campaign(tmp_path)
    script = _script(fx, db, tmp_path)
    names = [name for name, _ in script]
    for name, args in script[: names.index(verb)]:
        _done(db, name, *args(), op=f"op-{name}", env=fx.env())
    words = script[names.index(verb)][1]()
    _done(db, verb, *words, op=f"op-{verb}", env=fx.env())
    before = _dump(db)
    said = _done(db, verb, *words, op=f"op-{verb}", now=60, env=fx.env())
    assert f"op_seen op-{verb}" in said.lines, said
    assert _dump(db) == before


@pytest.mark.parametrize("case", ["other_value", "other_verb"])
def test_f2p_ac930_2_op_key_conflict_refused(tmp_path: Path, case: str) -> None:
    """One op with other arguments, or with another verb, is a conflict; nothing changes."""
    _, db, _ = _campaign(tmp_path)
    op = "op:1.a_b-c"
    _done(db, "job-starting", *FX1, "--kind", "worker", op=op)
    verb, words = "job-starting", (*FX1, "--kind", "other")
    if case == "other_verb":
        verb, words = "session-add", (*FX2, "--kind", "planned")
    _refused(db, verb, *words, op=op, expected=f"store_bad:op_conflict:{op}")


@pytest.mark.parametrize(
    ("op", "observed"),
    [
        pytest.param("a" * 121, 121, id="long"),
        pytest.param("", 0, id="empty"),
        pytest.param("a b", 3, id="space"),
        pytest.param("a/b", 3, id="slash"),
        pytest.param("a\n", 2, id="newline"),
        pytest.param("é", 1, id="letter"),
    ],
)
def test_f2p_ac930_2_op_key_form(tmp_path: Path, op: str, observed: int) -> None:
    """A bad op key is ``store_bad:op`` with the record of the limit; nothing changes."""
    _, db, _ = _campaign(tmp_path)
    words = (*FX2, "--kind", "planned")
    said = _refused(db, "session-add", *words, op=op, expected="store_bad:op")
    [record] = [item for item in said.records if item.get("limit_name") == "op_length"]
    assert record["configured_value"] == 120
    assert record["observed_value"] == observed
    assert record["window"]


def test_f2p_ac930_2_op_key_longest(tmp_path: Path) -> None:
    """An op key of 120 characters is good."""
    _, db, _ = _campaign(tmp_path)
    op = ("Az09._:-" * 15)[:120]
    _done(db, "session-add", *FX2, "--kind", "planned", op=op)
    row = _one(db, "SELECT kind FROM campaign_sessions WHERE session = 'FX2'")
    assert row["kind"] == "planned"


@pytest.mark.parametrize(
    ("verb", "words", "arg"),
    [
        pytest.param("session-add", (*FX2, "--kind", "other"), "kind", id="kind"),
        pytest.param("session-add", FX2, "kind", id="no-kind"),
        pytest.param("land-state", ("--id", "1", "--state", "x"), "state", id="state"),
        pytest.param("land-state", ("--id", "99", "--state", "landed"), "id", id="id"),
        pytest.param("job-end", ("--job", "j", "--exit", "x"), "exit", id="exit"),
        pytest.param(
            "ledger-uphold", ("--id", "L-9", "--message", OTHER_UUID), "id", id="ledger"
        ),
        pytest.param(
            "ledger-uphold", ("--id", "L-1", "--message", "no"), "message", id="uuid"
        ),
        pytest.param("ledger-add", ("--record", "none.json"), "record", id="record"),
        pytest.param("campaign-close", ("--campaign", "none"), "campaign", id="camp"),
        pytest.param(
            "job-starting",
            ("--campaign", "none", "--session", "FX1", "--kind", "worker"),
            "campaign",
            id="job-camp",
        ),
    ],
)
def test_f2p_ac930_2_bad_argument_refused(
    tmp_path: Path, verb: str, words: tuple[str, ...], arg: str
) -> None:
    """A bad value is ``store_bad:<arg>``, exit 2, with no write and no traceback."""
    _, db, _ = _campaign(tmp_path)
    _refused(db, verb, *words, op="op-bad", expected=f"store_bad:{arg}")


@pytest.mark.parametrize("missing", ["db", "op"])
def test_f2p_ac930_2_db_and_op_are_required(tmp_path: Path, missing: str) -> None:
    """No verb has a default store or a default op key."""
    _, db, _ = _campaign(tmp_path)
    before = _dump(db)
    words = {"db": ["--db", str(db)], "op": ["--op", "op-1"]}
    del words[missing]
    named = [word for pair in words.values() for word in pair]
    argv = ["session-add", *named, *FX2, "--kind", "planned"]
    said = _main("orch_store", argv, None)
    assert said.code == 2, said
    assert f"store_bad:{missing}" in said.lines, said
    assert _dump(db) == before


def test_f2p_ac930_2_test_clock_is_refused_for_the_production_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``--now-utc`` is refused for the production store before any store is opened."""
    _ready()
    opened: list[object] = []

    def no_store(*args: Any, **_kwargs: Any) -> sqlite3.Connection:
        opened.append(args)
        raise sqlite3.OperationalError("a test opens no production store")

    monkeypatch.setattr(sqlite3, "connect", no_store)
    db = Path(cs.PRODUCTION_DB)
    said = _store(db, "session-add", *FX2, "--kind", "planned", op="op-1")
    assert said.code == 2, said
    assert "store_bad:now_utc" in said.lines, said
    assert opened == []


def test_f2p_ac930_2_rework_session_row(tmp_path: Path) -> None:
    """A rework session keeps its authority and its ledger record."""
    _, db, _ = _campaign(tmp_path)
    _done(db, "ledger-add", "--record", str(_record(tmp_path)), op="add-1")
    more = ("--kind", "rework", "--authority", OTHER_UUID, "--ledger-id", "L-1")
    _done(db, "session-add", *FX2, *more, op="rework-1")
    row = _one(db, "SELECT * FROM campaign_sessions WHERE session = 'FX2'")
    assert (row["campaign"], row["kind"]) == ("camp-1", "rework")
    assert (row["authority_uuid"], row["ledger_id"]) == (OTHER_UUID, "L-1")


def test_f2p_ac930_2_ledger_and_jury_rows(tmp_path: Path) -> None:
    """The ledger verbs give the global sequence, the answers and the votes."""
    _, db, _ = _campaign(tmp_path)
    for number in (1, 2):
        record = _record(tmp_path, f"r{number}", question=f"question {number}")
        said = _done(db, "ledger-add", "--record", str(record), op=f"add-{number}")
        assert any(f"L-{number}" in line for line in said.lines), said
    rows = _rows(db, "SELECT id, question FROM ledger ORDER BY question")
    assert [(row["id"], row["question"]) for row in rows] == [
        ("L-1", "question 1"),
        ("L-2", "question 2"),
    ]
    vote = ("--ledger-id", "L-2", "--member", "m1", "--vote", "B", "--blind", "false")
    _done(db, "jury-vote", *vote, op="vote-1", now=9)
    row = _one(db, "SELECT * FROM jury_votes")
    assert (row["ledger_id"], row["member"], row["vote"]) == ("L-2", "m1", "B")
    assert (bool(row["blind"]), row["at"]) == (False, at(9))
    _done(db, "ledger-uphold", "--id", "L-1", "--message", OTHER_UUID, op="up-1")
    over = ("--id", "L-2", "--to", "B", "--message", OTHER_UUID)
    _done(db, "ledger-overturn", *over, op="over-1")
    rows = _rows(db, "SELECT status, human_message_reference FROM ledger ORDER BY id")
    assert [tuple(row.values()) for row in rows] == [
        ("upheld", OTHER_UUID),
        ("overturned", OTHER_UUID),
    ]


def test_f2p_ac930_2_help_names_each_verb() -> None:
    """``orch_store.py --help`` runs as a script and names each verb."""
    _ready()
    proc = subprocess.run(
        [sys.executable, str(STORE_TOOL), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env(),
        cwd=ROOT,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    missing = [verb for verb in VERBS if verb not in proc.stdout]
    assert missing == []
