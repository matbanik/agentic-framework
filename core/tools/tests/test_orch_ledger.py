"""MEU-930 the decision ledger: AC-930.3 to AC-930.8 (plan 2026-11-05-ao3-charter-ledger-store).

Row 930-R writes these tests before ``tools/orch_ledger.py``, ``typed_answer`` and the
``--ledger-db`` check exist, so they fail first (RED). Each test reaches a new symbol inside its
body, after a plain check that the file is there, so the file collects on the tree without them
(G19). Do not skip, only, or early-return (G36).

The contract these tests fix for ``orch_ledger.py <verb> ... [--now-utc <time>]``:

* ``add --db --op --record <json file>``: the file has each record key of 930-d without ``id``,
  which the store gives. ``options`` is an ordered list of ``{"id", "text"}``. The answer names
  the new ``L-n``. A bad record is the line ``ledger_bad:<key>`` and exit 2.
* ``trailer --id L-n`` prints ``Decision-Ref: L-n``.
* ``digest --db --campaign --repo`` writes
  ``<repo>/.agent/context/orchestration/<campaign>-decisions.md``.
* ``answer --db --session --message --repo`` reads the typed record; a refusal is its own line
  of stdout or stderr and exit 2. A repeat of one message changes nothing.
* ``push-queue --db [--repo]`` lists ``origin/main..main``: one line for each commit with its
  short sha and its ids, ``push_blocked:L-n`` lines with exit 3, and a count for each M class.
* ``validate_closeout_artifacts.py --stage structural --ledger-db <store>`` exits 1 with the
  reason (the framework runs the ledger check in a closeout stage).

Every test uses a store, a fixture repository and a scratch remote under ``tmp_path``; no flag
is patched.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from tools.tests.run_parameters_fixtures import build_fixture as bf
from test_credits_state import ROOT, Store, at, child_env
from test_validate_closeout_stages import _case

pytestmark = [pytest.mark.integration, pytest.mark.timeout(600)]

STORE_TOOL = ROOT / "tools" / "orch_store.py"
LEDGER_TOOL = ROOT / "tools" / "orch_ledger.py"
CLOSEOUT_TOOL = ROOT / "tools" / "validate_closeout_artifacts.py"
GROUPING_REL = f".agent/context/grouping/{bf.GROUPING}.md"
#: A day after every clock that a test can see (the fixture clock and the real clock).
FAR = "2099-12-31T23:59:59Z"
COMMITTER = "fixture"
COMMITTER_EMAIL = "fixture"
RECORD_KEYS = (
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
)
OPTIONS = [{"id": "A", "text": "show the text"}, {"id": "B", "text": "hide the row"}]
#: The day before the test clock ``T0`` (2026-10-15T12:00:00Z), and a day far after it.
PAST_DAY = "2026-10-14"
FAR_DAY = "2099-12-31"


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


def _ready() -> None:
    """The two tools are there (the first assertion of a test)."""
    assert STORE_TOOL.is_file(), "tools/orch_store.py is absent"
    assert LEDGER_TOOL.is_file(), "tools/orch_ledger.py is absent"


def _ledger(
    verb: str, *args: str, now: int = 0, env: Mapping[str, str] | None = None
) -> Said:
    """One ``orch_ledger.py`` verb at ``T0 + now``."""
    assert LEDGER_TOOL.is_file(), "tools/orch_ledger.py is absent"
    clock = () if verb == "trailer" else ("--now-utc", at(now))
    return _main("orch_ledger", [verb, *args, *clock], env)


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


def _dump(db: Path) -> dict[str, list[dict[str, Any]]]:
    """Each row of each table of the store."""
    tables = _rows(db, "SELECT name FROM sqlite_master WHERE type = 'table'")
    names = sorted(str(row["name"]) for row in tables)
    return {name: _rows(db, f'SELECT * FROM "{name}"') for name in names}


def _set(db: Path, record: str, **values: Any) -> None:
    """Set columns of one record of a scratch store (the set-up of a test only)."""
    columns = ", ".join(f"{name} = ?" for name in values)
    with contextlib.closing(sqlite3.connect(db)) as con:
        sql = f"UPDATE ledger SET {columns} WHERE id = ?"
        assert con.execute(sql, (*values.values(), record)).rowcount == 1
        con.commit()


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


def _open(fx: bf.Fixture, db: Path, name: str) -> None:
    """Open a campaign of the two fixture sessions with a typed charter."""
    grouping = fx.grouping_path.read_bytes().decode("utf-8")
    data: dict[str, Any] = {
        "charter": "campaign-charter/1",
        "id": name,
        "sessions": ["FX1", "FX2"],
        "order_rule": "advice only",
        "expires": FAR,
        "groupings": [{"path": GROUPING_REL, "sha256": _digest(grouping)}],
        "backends": {"default": "subscription-p", "allowed": ["subscription-p"]},
        "concurrency": {"max_claude_workers": 2, "max_codex_reviews": 5},
        "decisions": {
            "mode": "hdp",
            "tier_b": {"M-5": "off", "M-6": "shadow", "M-8": "on"},
            "max_tier_b_rulings_per_day": 3,
            "pause_tier_b_on_any_overturn": True,
        },
        "quota": {"resume_after_usage_limit": True, "restarts_per_hour": 2},
        "routing_policy": None,
        "commits": "none",
        "push": "never",
    }
    rel = f".agent/context/orchestration/{name}.charter.yaml"
    path = fx.write_text(rel, yaml.safe_dump(data, sort_keys=False))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    uid = fx.add_human(f"orchestrate start {rel} sha256:{digest}")
    who = ("--session", fx.session, "--message", uid, "--repo", str(fx.repo))
    argv = ["campaign-open", "--db", str(db), "--op", f"open-{name}"]
    argv += ["--now-utc", at(0), "--charter", str(path), *who]
    said = _main("orch_store", argv, fx.env())
    assert said.code == 0, said


def _setup(tmp_path: Path) -> tuple[bf.Fixture, Path]:
    """A fixture repository and a store with the open campaign ``camp-1``."""
    _ready()
    fx = _build(tmp_path)
    root = tmp_path / "credits"
    root.mkdir(exist_ok=True)
    st = Store(root)
    st.init()
    _open(fx, st.db, "camp-1")
    return fx, st.db


def _data(**over: Any) -> dict[str, Any]:
    """One valid record without its id."""
    data: dict[str, Any] = {
        "campaign": "camp-1",
        "session": "FX1",
        "stage": "planning",
        "tier": "B",
        "m_class": "M-5",
        "question": "Which text does the card show?",
        "options": OPTIONS,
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
        "review_by": FAR_DAY,
        "revisit_if": "a user report",
        "human_message_reference": None,
    }
    data.update(over)
    return data


def _add_data(tmp_path: Path, db: Path, data: object, *, op: str, now: int = 0) -> Said:
    """``add`` of one record file."""
    path = tmp_path / f"record-{op}.json"
    path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
    args = ("--db", str(db), "--op", op, "--record", str(path))
    return _ledger("add", *args, now=now)


def _add(tmp_path: Path, db: Path, number: int, **over: Any) -> str:
    """Add record ``number`` (the next one of the store); return its id."""
    data = _data(**{"question": f"question {number}?", **over})
    said = _add_data(tmp_path, db, data, op=f"add-{number}", now=number)
    assert said.code == 0, said
    record = f"L-{number}"
    assert any(re.search(rf"\b{record}\b", line) for line in said.lines), said
    return record


def _answer(fx: bf.Fixture, db: Path, message: str, *, now: int = 60) -> Said:
    """``answer`` of one message of the fixture session."""
    who = ("--session", fx.session, "--message", message, "--repo", str(fx.repo))
    return _ledger("answer", "--db", str(db), *who, now=now, env=fx.env())


def _typed_answer(fx: bf.Fixture, db: Path, text: str) -> tuple[Said, str]:
    """Type an answer in the fixture session and run ``answer`` on it."""
    uid = fx.add_human(text)
    return _answer(fx, db, uid), uid


def _states(db: Path) -> list[tuple[Any, Any]]:
    """The status and the reference of each record, in the order of the ids."""
    sql = "SELECT status, human_message_reference FROM ledger ORDER BY id"
    return [tuple(row.values()) for row in _rows(db, sql)]  # type: ignore[misc]


def _run_digest(fx: bf.Fixture, db: Path, campaign: str = "camp-1") -> str:
    """Run ``digest`` and return the text of its file."""
    args = ("--db", str(db), "--campaign", campaign, "--repo", str(fx.repo))
    said = _ledger("digest", *args, env=fx.env())
    assert said.code == 0, said
    path = fx.repo / f".agent/context/orchestration/{campaign}-decisions.md"
    assert path.is_file(), said
    return path.read_bytes().decode("utf-8")


def _ids(text: str) -> list[str]:
    """Each record id of a text, at its first place."""
    return list(dict.fromkeys(re.findall(r"\bL-\d+\b", text)))


def _refused_answer(
    fx: bf.Fixture, db: Path, message: str, expected: str, entries: Sequence[str]
) -> None:
    """``answer`` refuses, writes nothing, and the digest keeps its entries."""
    before, text = _dump(db), _run_digest(fx, db)
    assert set(entries) <= set(_ids(text)), text
    said = _answer(fx, db, message)
    assert said.code == 2, said
    assert expected in said.lines, said
    assert "Traceback" not in said.stderr, said
    assert _dump(db) == before
    assert _run_digest(fx, db) == text


# --- AC-930.3: the record and its trailer ----------------------------------------------------


def _stored(raw: object) -> object:
    """A stored column value; a JSON text is read."""
    if isinstance(raw, str):
        with contextlib.suppress(ValueError):
            return json.loads(raw)
    return raw


def test_f2p_ac930_3_record_fields_exact(tmp_path: Path) -> None:
    """``add`` keeps each field of the record as given, and the store gives the id."""
    _, db = _setup(tmp_path)
    data = _data(
        tier="A",
        m_class="M-14",
        reversal_cost="high",
        status="auto",
        commits=["a" * 40],
        dependents=["L-9"],
    )
    said = _add_data(tmp_path, db, data, op="add-1")
    assert said.code == 0, said
    row = _one(db, "SELECT * FROM ledger")
    assert set(RECORD_KEYS) <= set(row)
    assert row["id"] == "L-1"
    for key, value in data.items():
        assert value in (row[key], _stored(row[key])), (key, value, row[key])


def test_f2p_ac930_3_add_is_one_store_op(tmp_path: Path) -> None:
    """``add`` writes one ``transitions`` row; the same op again adds no record."""
    _, db = _setup(tmp_path)
    count = "SELECT COUNT(*) AS n FROM transitions"
    before = int(_one(db, count)["n"])
    assert _add_data(tmp_path, db, _data(), op="add-1").code == 0
    assert int(_one(db, count)["n"]) == before + 1
    full = _dump(db)
    again = _add_data(tmp_path, db, _data(), op="add-1", now=30)
    assert again.code == 0, again
    assert "op_seen add-1" in again.lines, again
    assert _dump(db) == full
    other = _add_data(tmp_path, db, _data(chosen="B"), op="add-1", now=30)
    assert other.code == 2, other
    assert "store_bad:op_conflict:add-1" in other.lines, other
    assert _dump(db) == full


def _refused_record(tmp_path: Path, db: Path, data: object, key: str) -> None:
    """``add`` refuses a record with the key, and the store does not change."""
    before = _dump(db)
    said = _add_data(tmp_path, db, data, op="bad")
    assert said.code == 2, said
    assert f"ledger_bad:{key}" in said.lines, said
    assert "Traceback" not in said.stderr, said
    assert _dump(db) == before


def test_f2p_ac930_3_missing_or_extra_key_refused(tmp_path: Path) -> None:
    """Each key is needed, no other key is allowed, and the store gives the id."""
    _, db = _setup(tmp_path)
    for key in RECORD_KEYS[1:]:
        data = _data()
        del data[key]
        _refused_record(tmp_path, db, data, key)
    _refused_record(tmp_path, db, _data(extra=1), "extra")
    _refused_record(tmp_path, db, _data(id="L-7"), "id")


@pytest.mark.parametrize(
    ("key", "values"),
    [
        ("tier", ("D", "a", "", None, 1)),
        ("m_class", ("M-0", "M-15", "M-05", "m-5", "M5", None)),
        ("reversal_cost", ("none", "High", None)),
        ("status", ("open", "pending", "AUTO", None)),
    ],
)
def test_f2p_ac930_3_bad_enum_refused(
    tmp_path: Path, key: str, values: tuple[object, ...]
) -> None:
    """A value outside the list of its key is ``ledger_bad:<key>``."""
    _, db = _setup(tmp_path)
    for value in values:
        _refused_record(tmp_path, db, _data(**{key: value}), key)


@pytest.mark.parametrize(
    ("key", "values"),
    [
        ("question", ("", "  ", None, 3)),
        ("options", ([], "A", [{"id": "A"}], [OPTIONS[0], OPTIONS[0]], None)),
        ("chosen", ("C", "", None, ["A"])),
        ("evidence", ("a text", None)),
        ("jury", ({}, {"members": [], "votes": []}, ["m1"], "m1")),
        ("review_by", ("soon", 5, "2026-13-01")),
        ("human_message_reference", ("no", 5, "")),
    ],
)
def test_f2p_ac930_3_bad_value_refused(
    tmp_path: Path, key: str, values: tuple[object, ...]
) -> None:
    """A value of the wrong form is ``ledger_bad:<key>``."""
    _, db = _setup(tmp_path)
    for value in values:
        _refused_record(tmp_path, db, _data(**{key: value}), key)


def test_f2p_ac930_3_trailer_line() -> None:
    """``trailer`` prints the one line of the commit trailer; a bad id is refused."""
    said = _ledger("trailer", "--id", "L-12")
    assert (said.code, said.stdout.strip()) == (0, "Decision-Ref: L-12")
    for bad in ("12", "L-0", "L-01", "l-1", "L-1 x", "L-1\nDecision-Ref: L-2", ""):
        refused = _ledger("trailer", "--id", bad)
        assert refused.code == 2, (bad, refused)
        assert "ledger_bad:id" in refused.lines, (bad, refused)
        assert "Decision-Ref" not in refused.stdout, (bad, refused)


# --- AC-930.4: the closeout check of the linked entries --------------------------------------


def _entry(record: str | None, **over: Any) -> dict[str, Any]:
    """One Decision Log entry that says what the record of ``_data`` says."""
    entry: dict[str, Any] = {
        "id": "D-77",
        "stage": "planning",
        "question": "question 1?",
        "resolution": "autonomous",
        "class": "two-way",
        "options": OPTIONS,
        "chosen": "A",
        "source_tag": "Spec",
        "precedents": [],
        "research": "none",
        "reasoning": "It is clear.",
    }
    if record is not None:
        entry["ledger_id"] = record
    entry.update(over)
    return entry


def _closeout(
    tmp_path: Path,
    entry: Mapping[str, Any],
    ledger_db: Path | None,
    where: str = "plan",
) -> Said:
    """``validate_closeout_artifacts.py --stage structural`` with one entry in the plan or the
    handoff. The framework stage case is ``_full_closeout_args`` plus the structural carriers
    (task and plan status ``in_progress``, ``stop_gate: armed``), so only the ledger check
    can fail."""
    args = _case(tmp_path, "structural", legacy=True).args
    block = yaml.dump(
        {"decision_log": [dict(entry)]}, Dumper=_IndentDumper, sort_keys=False, width=1 << 16
    )
    body = f"## Decision Log\n\n```yaml\n{block}```\n"
    handoff = Path(_first(args.handoff))
    # A command span is not a citation of the scratch folder, wherever tmp_path is.
    cited = handoff.read_text(encoding="utf-8")
    cited = cited.replace(str(args.review), f"`type {args.review}`")
    handoff.write_text(cited, encoding="utf-8", newline="\n")
    target = args.plan if where == "plan" else handoff
    text = target.read_text(encoding="utf-8")
    if where == "plan":
        text += f"\n{body}"
    else:
        assert "## Decision Log\n\nNone.\n" in text
        text = text.replace("## Decision Log\n\nNone.\n", body)
    target.write_text(text, encoding="utf-8", newline="\n")
    argv = [sys.executable, str(CLOSEOUT_TOOL), "--stage", "structural"]
    for name, value in vars(args).items():
        if value is None or isinstance(value, bool):
            continue
        values = value if isinstance(value, list) else [value]
        for item in values:
            argv += [f"--{name.replace('_', '-')}", str(item)]
    if ledger_db is not None:
        argv += ["--ledger-db", str(ledger_db)]
    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env(),
        cwd=ROOT,
        timeout=300,
        check=False,
    )
    return Said(proc.returncode, proc.stdout, proc.stderr)


class _IndentDumper(yaml.SafeDumper):
    """A safe dumper in the framework stage log grammar: each sequence is indented under
    its key, and a text with a line end is one double-quoted line with ``\\n`` escapes,
    because the grammar refuses a quoted scalar that does not close on its line."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        super().increase_indent(flow, False)


def _one_line_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    """Represent a text with a line end as a double-quoted scalar on one line."""
    style = '"' if "\n" in value or "\r" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_IndentDumper.add_representer(str, _one_line_str)


def _first(value: Any) -> Any:
    """The first item of a list, or the value."""
    return value[0] if isinstance(value, list) else value


def _linked(
    tmp_path: Path, where: str = "plan", record: str = "L-1", **over: Any
) -> tuple[Said, Path]:
    """A closeout with one entry that names record 1 of a store."""
    _, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    return _closeout(tmp_path, _entry(record, **over), db, where), db


def _failed(said: Said, reason: str) -> None:
    """The closeout check failed with exit 1 and this reason only."""
    assert said.code == 1, said
    found = re.findall(r"ledger_[a-z_]+(?::[\w:-]+)?", f"{said.stdout}\n{said.stderr}")
    assert set(found) == {reason}, said


@pytest.mark.parametrize("where", ["plan", "handoff"])
def test_f2p_ac930_4_full_accepts_equal_record(tmp_path: Path, where: str) -> None:
    """An entry that says the same as its record is accepted; the store does not change."""
    said, db = _linked(tmp_path, where)
    assert said.code == 0, said
    assert _one(db, "SELECT status FROM ledger")["status"] == "provisional"


@pytest.mark.parametrize("where", ["plan", "handoff"])
def test_f2p_ac930_4_full_fails_missing_record(tmp_path: Path, where: str) -> None:
    """An entry whose record is absent fails with ``ledger_missing:<id>``."""
    said, _ = _linked(tmp_path, where, record="L-9")
    _failed(said, "ledger_missing:L-9")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("question", "Another question?", id="question"),
        pytest.param("chosen", "B", id="chosen"),
        pytest.param("options", [*reversed(OPTIONS)], id="options-order"),
        pytest.param("options", OPTIONS[:1], id="options-fewer"),
        pytest.param(
            "options", [OPTIONS[0], {"id": "B", "text": "other"}], id="options-text"
        ),
    ],
)
def test_f2p_ac930_4_full_fails_different_record(
    tmp_path: Path, field: str, value: Any
) -> None:
    """A field that differs from the record fails with ``ledger_differs:<id>:<field>``."""
    said, _ = _linked(tmp_path, **{field: value})
    _failed(said, f"ledger_differs:L-1:{field}")


def test_f2p_ac930_4_full_fails_stage_mismatch(tmp_path: Path) -> None:
    """Another stage fails, also in a log whose own stage agrees with the entry."""
    said, _ = _linked(tmp_path, "handoff", stage="execution")
    _failed(said, "ledger_differs:L-1:stage")


@pytest.mark.parametrize("side", ["log", "ledger"])
def test_f2p_ac930_4_full_fails_reference_mismatch(tmp_path: Path, side: str) -> None:
    """A human reference on one side only fails; an absent reference is null."""
    _, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    reference = str(uuid.uuid4())
    entry = _entry("L-1")
    if side == "log":
        entry["human_message_reference"] = reference
    else:
        _set(db, "L-1", human_message_reference=reference)
    said = _closeout(tmp_path, entry, db)
    _failed(said, "ledger_differs:L-1:human_message_reference")


def test_f2p_ac930_4_full_accepts_equal_reference(tmp_path: Path) -> None:
    """The same reference on both sides is equal."""
    _, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    reference = str(uuid.uuid4())
    _set(db, "L-1", human_message_reference=reference)
    entry = _entry("L-1", human_message_reference=reference)
    assert _closeout(tmp_path, entry, db).code == 0


@pytest.mark.parametrize("field", ["question", "chosen", "stage"])
@pytest.mark.parametrize("form", ["absent", "null"])
def test_f2p_ac930_4_full_fails_missing_required_field(
    tmp_path: Path, field: str, form: str
) -> None:
    """A linked entry without a required field fails with that field."""
    _, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    entry = _entry("L-1")
    if form == "absent":
        del entry[field]
    else:
        entry[field] = None
    _failed(_closeout(tmp_path, entry, db), f"ledger_differs:L-1:{field}")


@pytest.mark.parametrize("form", ["space", "line-ends", "map"])
def test_f2p_ac930_4_full_normalizes_the_text(tmp_path: Path, form: str) -> None:
    """Outer space, line ends and the form of the options are not a difference."""
    _, db = _setup(tmp_path)
    _add(tmp_path, db, 1, question="first line\nsecond line")
    entry = _entry("L-1", question="first line\nsecond line")
    if form == "space":
        entry["question"] = "  first line\nsecond line \n"
        entry["chosen"] = " A "
    elif form == "line-ends":
        entry["question"] = "first line\r\nsecond line"
    else:
        entry["options"] = {"A": "show the text", "B": "hide the row "}
    said = _closeout(tmp_path, entry, db)
    assert said.code == 0, said


def test_f2p_ac930_4_full_needs_ledger_db(tmp_path: Path) -> None:
    """A linked entry without ``--ledger-db`` fails: there is no default store."""
    _failed(_closeout(tmp_path, _entry("L-1"), None), "ledger_db_missing")


def test_f2p_ac930_4_log_without_ledger_id_takes_the_option(tmp_path: Path) -> None:
    """A log with no linked entry passes with ``--ledger-db`` too."""
    _, db = _setup(tmp_path)
    said = _closeout(tmp_path, _entry(None), db)
    assert said.code == 0, said


def test_p2p_ac930_4_log_without_ledger_id_unchanged(tmp_path: Path) -> None:
    """A log with no linked entry needs no ledger."""
    said = _closeout(tmp_path, _entry(None), None)
    assert said.code == 0, said


# --- AC-930.5: the digest --------------------------------------------------------------------

HEADINGS = (
    r"parked for you",
    r"before the next push",
    r"provisional,? low",
    r"tier a\b",
)


def _sections(text: str) -> list[str]:
    """The text of each section, in the order of the plan."""
    heads = [
        (match.start(), match[0])
        for match in re.finditer(r"^#+[ \t].*$", text, re.MULTILINE)
    ]
    starts: list[int] = []
    for pattern in HEADINGS:
        found = [pos for pos, head in heads if re.search(pattern, head, re.I)]
        assert len(found) == 1, (pattern, text)
        starts += found
    assert starts == sorted(starts), text
    ends = [*starts[1:], len(text)]
    return [text[start:end] for start, end in zip(starts, ends, strict=True)]


def test_f2p_ac930_5_digest_sections_order(tmp_path: Path) -> None:
    """The sections stand in the order of the plan, and each record is in its section."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1, tier="A", status="auto")
    _add(tmp_path, db, 2)
    _add(tmp_path, db, 3, reversal_cost="medium")
    _add(tmp_path, db, 4, tier="C", reversal_cost="high")
    _add(tmp_path, db, 5, tier="A", status="auto")
    parked, before, low, tier_a = _sections(_run_digest(fx, db))
    assert _ids(parked) == ["L-4"]
    assert _ids(before) == ["L-3"]
    assert _ids(low) == ["L-2"]
    assert re.search(r"(?<![\w-])2(?![\w-])", tier_a), tier_a
    assert "question 4?" in parked
    assert "question 3?" in before
    assert "question 2?" in low


def test_f2p_ac930_5_digest_overdue_first(tmp_path: Path) -> None:
    """In a section: the overdue records, then the high reversal cost, then the oldest."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2, review_by=PAST_DAY)
    _add(tmp_path, db, 3)
    _add(tmp_path, db, 4, tier="C")
    _add(tmp_path, db, 5, tier="C", reversal_cost="high")
    _add(tmp_path, db, 6, tier="C", review_by=PAST_DAY)
    _add(tmp_path, db, 7, tier="C", reversal_cost="high")
    parked, _, low, _ = _sections(_run_digest(fx, db))
    assert _ids(low) == ["L-2", "L-1", "L-3"]
    assert _ids(parked) == ["L-6", "L-5", "L-7", "L-4"]


def test_f2p_ac930_5_digest_drops_answered_records(tmp_path: Path) -> None:
    """A record that the human answered is not a question any more."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2)
    said, _ = _typed_answer(fx, db, "uphold L-1")
    assert said.code == 0, said
    _, _, low, _ = _sections(_run_digest(fx, db))
    assert _ids(low) == ["L-2"]


def test_f2p_ac930_5_digest_path(tmp_path: Path) -> None:
    """The digest of one campaign is one LF file; a second run gives the same bytes."""
    fx, db = _setup(tmp_path)
    _open(fx, db, "camp-2")
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2, campaign="camp-2")
    before = _dump(db)
    folder = fx.repo / ".agent" / "context" / "orchestration"
    first = _run_digest(fx, db)
    assert _ids(first) == ["L-1"]
    assert "\r" not in first
    assert _run_digest(fx, db) == first
    names = {path.name for path in folder.iterdir()}
    assert names == {
        "camp-1.charter.yaml",
        "camp-2.charter.yaml",
        "camp-1-decisions.md",
    }
    assert _dump(db) == before


@pytest.mark.parametrize("campaign", ["../camp-1", "none", ""])
def test_f2p_ac930_5_digest_bad_campaign(tmp_path: Path, campaign: str) -> None:
    """A campaign that the store does not have gives no file."""
    fx, db = _setup(tmp_path)
    args = ("--db", str(db), "--campaign", campaign, "--repo", str(fx.repo))
    said = _ledger("digest", *args, env=fx.env())
    assert said.code == 2, said
    assert list(fx.repo.rglob("*-decisions.md")) == []


# --- AC-930.6: the human's answer ------------------------------------------------------------


def _headless(fx: bf.Fixture, text: str) -> str:
    """The user record that a headless run writes (no origin, an sdk turn)."""
    return fx.add_record(
        {
            "type": "user",
            "uuid": str(uuid.uuid4()),
            "parentUuid": None,
            "sessionId": fx.session,
            "isSidechain": False,
            "timestamp": bf.FIXTURE_CLOCK,
            "cwd": fx.display,
            "version": "fixture",
            "userType": "external",
            "entrypoint": "sdk-cli",
            "turnOrigin": "sdk",
            "promptSource": "sdk",
            "promptId": str(uuid.uuid4()),
            "message": {"role": "user", "content": text},
        },
        fx.session,
    )


@pytest.mark.parametrize("case", ["headless", "assistant", "hook", "absent"])
def test_f2p_ac930_6_answer_needs_typed_record(tmp_path: Path, case: str) -> None:
    """A message that no human typed is ``charter_bad:not_typed`` and changes nothing."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    text = "uphold L-1"
    if case == "headless":
        message = _headless(fx, text)
    elif case == "assistant":
        message = fx.add_assistant(text)
    elif case == "hook":
        message = fx.add_hook_frame(text)
    else:
        message = str(uuid.uuid4())
    _refused_answer(fx, db, message, "charter_bad:not_typed", ["L-1"])


def test_f2p_ac930_6_uphold_sets_the_reference(tmp_path: Path) -> None:
    """``uphold`` sets the status and the uuid; a repeat of the message changes nothing."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2)
    said, uid = _typed_answer(fx, db, "uphold L-1")
    assert said.code == 0, said
    assert _states(db) == [("upheld", uid), ("provisional", None)]
    assert _rows(db, "SELECT * FROM campaign_sessions WHERE kind = 'rework'") == []
    before = _dump(db)
    again = _answer(fx, db, uid, now=90)
    assert again.code == 0, again
    assert _dump(db) == before


@pytest.mark.parametrize(
    ("text", "states"),
    [
        pytest.param("uphold L-1 to L-3", "uuup", id="uphold"),
        pytest.param("uphold L-2 to L-2", "pupp", id="one"),
        pytest.param("overturn L-2 to L-3 to B", "poop", id="overturn"),
        pytest.param("uphold L-1 to L-2, overturn L-3 to L-4 to B", "uuoo", id="two"),
        pytest.param("uphold L-4,overturn L-1 to B , uphold L-3", "opuu", id="three"),
    ],
)
def test_f2p_ac930_6_range_answer_parsed(
    tmp_path: Path, text: str, states: str
) -> None:
    """A range names each record from the first id to the last id, both included."""
    fx, db = _setup(tmp_path)
    for number in (1, 2, 3, 4):
        _add(tmp_path, db, number)
    said, uid = _typed_answer(fx, db, text)
    assert said.code == 0, said
    words = {"u": "upheld", "o": "overturned", "p": "provisional"}
    assert _states(db) == [
        (words[mark], None if mark == "p" else uid) for mark in states
    ]


def test_f2p_ac930_6_overturn_creates_rework_session(tmp_path: Path) -> None:
    """Each overturned record has one rework row with the uuid as its authority."""
    fx, db = _setup(tmp_path)
    for number in (1, 2, 3):
        _add(tmp_path, db, number)
    said, uid = _typed_answer(fx, db, "overturn L-1 to L-2 to B, uphold L-3")
    assert said.code == 0, said
    rows = _rows(db, "SELECT * FROM campaign_sessions ORDER BY ledger_id")
    assert [(row["campaign"], row["kind"], row["ledger_id"]) for row in rows] == [
        ("camp-1", "rework", "L-1"),
        ("camp-1", "rework", "L-2"),
    ]
    assert {row["authority_uuid"] for row in rows} == {uid}
    assert all(str(row["session"] or "").strip() for row in rows), rows
    before = _dump(db)
    assert _answer(fx, db, uid, now=90).code == 0
    assert _dump(db) == before


def test_f2p_ac930_6_unknown_id_refused_no_write(tmp_path: Path) -> None:
    """An id that the store does not have refuses the full answer."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    expected = "answer_bad:unknown_id:L-9"
    for text in ("uphold L-9", "uphold L-1, uphold L-9", "overturn L-9 to B"):
        _refused_answer(fx, db, fx.add_human(text), expected, ["L-1"])


def test_f2p_ac930_6_unknown_id_in_range_refused_no_write(tmp_path: Path) -> None:
    """A range with one unknown id refuses the full answer, with the first unknown id."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2)
    expected = "answer_bad:unknown_id:L-3"
    texts = (
        "uphold L-1 to L-3",
        "overturn L-2 to L-3 to B",
        "uphold L-1 to L-99999999999",
    )
    for text in texts:
        _refused_answer(fx, db, fx.add_human(text), expected, ["L-1", "L-2"])


def test_f2p_ac930_6_unknown_option_refused_no_write(tmp_path: Path) -> None:
    """An option that the record does not have refuses the full answer."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2, options=OPTIONS[:1])
    cases = (
        ("overturn L-1 to C", "answer_bad:unknown_option:L-1:C"),
        ("uphold L-2, overturn L-1 to C", "answer_bad:unknown_option:L-1:C"),
        ("overturn L-1 to L-2 to B", "answer_bad:unknown_option:L-2:B"),
    )
    for text, expected in cases:
        _refused_answer(fx, db, fx.add_human(text), expected, ["L-1", "L-2"])


def test_f2p_ac930_6_bad_clause_refused_no_write(tmp_path: Path) -> None:
    """A clause of another form is ``answer_bad:<clause>`` and refuses the full answer."""
    fx, db = _setup(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2)
    cases = (
        ("approve L-1", "approve L-1"),
        ("uphold L-1, approve L-2", "approve L-2"),
        ("uphold 1", "uphold 1"),
        ("overturn L-1", "overturn L-1"),
        ("uphold L-2 to L-1", "uphold L-2 to L-1"),
        ("please uphold L-1", "please uphold L-1"),
    )
    for text, clause in cases:
        message = fx.add_human(text)
        _refused_answer(fx, db, message, f"answer_bad:{clause}", ["L-1", "L-2"])


# --- AC-930.7 and AC-930.8: the push queue ---------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return bf.git(repo, *args)


def _remote_repo(tmp_path: Path) -> tuple[Path, Path]:
    """A scratch repository on ``main`` with a bare remote that has its first commit."""
    remote, repo = tmp_path / "remote.git", tmp_path / "work"
    remote.mkdir()
    repo.mkdir()
    _git(remote, "init", "-q", "--bare", "-b", "main")
    _git(repo, "init", "-q", "-b", "main")
    for key, value in (
        ("user.name", COMMITTER),
        ("user.email", COMMITTER_EMAIL),
        ("commit.gpgsign", "false"),
        ("core.autocrlf", "false"),
        ("core.hooksPath", str(tmp_path / "no-hooks")),
    ):
        _git(repo, "config", key, value)
    _git(repo, "remote", "add", "origin", str(remote))
    first = _commit(repo, "first")
    _git(remote, "fetch", "-q", str(repo), "main:main")
    _git(repo, "update-ref", "refs/remotes/origin/main", first)
    return repo, remote


def _commit(repo: Path, subject: str, *ids: str) -> str:
    """One empty commit with its ``Decision-Ref:`` trailers; return its sha."""
    message = subject
    if ids:
        message += "\n\n" + "\n".join(f"Decision-Ref: {name}" for name in ids)
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _queue(db: Path, repo: Path, *, now: int = 120) -> Said:
    """``push-queue`` of one repository."""
    return _ledger("push-queue", "--db", str(db), "--repo", str(repo), now=now)


def _blocked(said: Said) -> list[str]:
    """The ids of the ``push_blocked`` lines."""
    prefix = "push_blocked:"
    return [line.removeprefix(prefix) for line in said.lines if line.startswith(prefix)]


def test_f2p_ac930_7_medium_unanswered_blocks_push_queue(tmp_path: Path) -> None:
    """A medium record with no human answer in the range blocks, until the answer."""
    fx, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    _add(tmp_path, db, 1, reversal_cost="medium")
    _add(tmp_path, db, 2, reversal_cost="medium")
    _add(tmp_path, db, 3)
    _commit(repo, "one", "L-1", "L-3")
    said = _queue(db, repo)
    assert said.code == 3, said
    assert _blocked(said) == ["L-1"], said
    answered, _ = _typed_answer(fx, db, "uphold L-1")
    assert answered.code == 0, answered
    said = _queue(db, repo)
    assert (said.code, _blocked(said)) == (0, []), said


@pytest.mark.parametrize("status", ["auto", "provisional", "upheld", "overturned"])
def test_f2p_ac930_7_medium_auto_unanswered_blocks_push_queue(
    tmp_path: Path, status: str
) -> None:
    """The status of a medium record does not replace the human reference."""
    _, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    _add(tmp_path, db, 1, reversal_cost="medium", tier="A")
    _set(db, "L-1", status=status)
    _commit(repo, "one", "L-1")
    said = _queue(db, repo)
    assert (said.code, _blocked(said)) == (3, ["L-1"]), said
    _set(db, "L-1", human_message_reference=str(uuid.uuid4()))
    said = _queue(db, repo)
    assert (said.code, _blocked(said)) == (0, []), said


def test_f2p_ac930_7_superseded_medium_does_not_block(tmp_path: Path) -> None:
    """A superseded medium record is closed, so it does not block."""
    _, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    _add(tmp_path, db, 1, reversal_cost="medium")
    _add(tmp_path, db, 2, reversal_cost="high")
    _set(db, "L-1", status="superseded")
    _commit(repo, "one", "L-1", "L-2")
    said = _queue(db, repo)
    assert (said.code, _blocked(said)) == (0, []), said


def test_f2p_ac930_7_each_blocked_record_once(tmp_path: Path) -> None:
    """Each blocked record of the range has one line, also when two commits name it."""
    _, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    for number in (1, 2):
        _add(tmp_path, db, number, reversal_cost="medium")
    _commit(repo, "one", "L-1")
    _commit(repo, "two", "L-2", "L-1")
    said = _queue(db, repo)
    assert said.code == 3, said
    assert sorted(_blocked(said)) == ["L-1", "L-2"], said


def test_f2p_ac930_7_overdue_to_top(tmp_path: Path) -> None:
    """An overdue provisional record stands at the top of the queue."""
    _, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2, review_by=PAST_DAY)
    _add(tmp_path, db, 3)
    for number in (1, 2, 3):
        _commit(repo, f"commit {number}", f"L-{number}")
    said = _queue(db, repo)
    assert said.code == 0, said
    ids = _ids(said.stdout)
    assert ids[0] == "L-2", said
    assert sorted(ids) == ["L-1", "L-2", "L-3"], said


def test_f2p_ac930_7_overturn_count_per_m_class(tmp_path: Path) -> None:
    """The queue counts the overturned records of each M class."""
    _, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    for number, m_class in enumerate(("M-5", "M-6", "M-5", "M-8", "M-5"), start=1):
        _add(tmp_path, db, number, m_class=m_class)
        _commit(repo, f"commit {number}", f"L-{number}")
    for record in ("L-1", "L-2", "L-3"):
        _set(db, record, status="overturned", human_message_reference=str(uuid.uuid4()))
    said = _queue(db, repo)
    assert said.code == 0, said
    assert re.search(r"\bM-5\b[^\d\n]*\b2\b", said.stdout), said
    assert re.search(r"\bM-6\b[^\d\n]*\b1\b", said.stdout), said
    assert not re.search(r"\bM-8\b[^\d\n]*\b[1-9]\b", said.stdout), said


def test_f2p_ac930_8_push_queue_lists_commits_with_refs(tmp_path: Path) -> None:
    """Each commit of ``origin/main..main`` is one line with its ids; no other commit is."""
    _, db = _setup(tmp_path)
    repo, _ = _remote_repo(tmp_path)
    for number in (1, 2, 3):
        _add(tmp_path, db, number)
    old = _commit(repo, "old", "L-3")
    _git(repo, "update-ref", "refs/remotes/origin/main", old)
    shas = {
        _commit(repo, "one", "L-1"): ["L-1"],
        _commit(repo, "none: Decision-Ref is not a trailer of this subject"): [],
        _commit(repo, "two", "L-2", "L-1"): ["L-1", "L-2"],
    }
    before = _dump(db)
    said = _queue(db, repo)
    assert said.code == 0, said
    for sha, ids in shas.items():
        lines = [line for line in said.stdout.splitlines() if sha[:7] in line]
        assert len(lines) == 1, (sha, said)
        assert sorted(_ids(lines[0])) == ids, lines
    assert old[:7] not in said.stdout, said
    assert "L-3" not in said.stdout, said
    assert _dump(db) == before


def test_f2p_ac930_8_push_queue_without_a_store(tmp_path: Path) -> None:
    """An empty range needs no store; the call makes no file in the repository."""
    repo, _ = _remote_repo(tmp_path)
    said = _queue(tmp_path / "absent" / "state.db", repo)
    assert said.code == 0, said
    assert _git(repo, "status", "--porcelain") == ""


@pytest.mark.pins
def test_f2p_ac930_8_never_pushes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No process of ``push-queue`` sends a ref, and the tool holds no such command."""
    _, db = _setup(tmp_path)
    repo, remote = _remote_repo(tmp_path)
    _add(tmp_path, db, 1)
    _add(tmp_path, db, 2, reversal_cost="medium")
    argvs: list[list[str]] = []
    popen = subprocess.Popen.__init__

    def recorded(self: Any, args: Any, *rest: Any, **kwargs: Any) -> None:
        words = args.split() if isinstance(args, str) else [str(word) for word in args]
        argvs.append(words)
        popen(self, args, *rest, **kwargs)

    def no_shell(command: object) -> int:
        raise AssertionError(f"a shell command: {command!r}")

    refs = _git(remote, "for-each-ref"), _git(repo, "rev-parse", "origin/main")
    for number, code in ((1, 0), (2, 3)):
        _commit(repo, f"commit {number}", f"L-{number}")
        with monkeypatch.context() as patch:
            patch.setattr(subprocess.Popen, "__init__", recorded)
            patch.setattr(os, "system", no_shell)
            said = _queue(db, repo)
        assert said.code == code, said
    assert argvs, "push-queue started no git process"
    for words in argvs:
        assert not {"push", "send-pack", "http-push"} & set(words), words
    now = _git(remote, "for-each-ref"), _git(repo, "rev-parse", "origin/main")
    assert now == refs
    for path in (LEDGER_TOOL, STORE_TOOL):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        texts = [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]
        assert not {"push", "send-pack", "http-push"} & set(texts), path
        assert not [text for text in texts if re.search(r"\bgit\s+push\b", text)], path


def test_f2p_ac930_8_help_names_each_verb() -> None:
    """``orch_ledger.py --help`` runs as a script and names each verb."""
    _ready()
    proc = subprocess.run(
        [sys.executable, str(LEDGER_TOOL), "--help"],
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
    verbs = ("add", "trailer", "digest", "answer", "push-queue")
    assert [verb for verb in verbs if verb not in proc.stdout] == []
