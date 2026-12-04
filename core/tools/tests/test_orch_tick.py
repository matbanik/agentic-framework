"""MEU-931 the tick engine (plan 2026-11-05-ao4-engine-tick-workflow).

AC-931.1, .2, .3, .5, .7, .8, .9, .12, .13, AC-27.C4 and the exact ``SCHEMA_PIN`` of the newest
store step (AO3-D7). Row 931-R writes these tests before schema step 13, ``tools/orch_tick.py``
and ``tools/orch_backends.py`` exist, so they fail first (RED). Each test reaches a new symbol
inside its body, after a plain check that the file or the step is there, so the file collects
on the tree without them (G19). Do not skip, only, or early-return (G36).

The contract these tests fix:

* ``orch_store.py`` new verbs, each with ``--db --op [--now-utc]`` (refusal: exit 2, one line,
  no write): ``session-move --campaign --session --from --to [--via resume] [--repo --run]``;
  ``job-admit --campaign --session --kind [--claims <json list>]`` (``job_admitted <op>``);
  ``job-launch --job --run-id`` (the run id of a ``starting`` job); ``job-unknown --job``;
  ``job-beat --job``; ``job-end --job --exit <int>|none``; ``manifest-put --job --body <json>``;
  ``cap-issue``, ``cap-revoke``, ``cap-consume``; ``lease-take``, ``lease-drop``;
  ``campaign-pause`` and ``campaign-resume --campaign``; ``note-add --campaign --session --kind
  --text``; ``notice-claim`` and ``notice-done``.
* ``tools/orch_tick.py``: ``STAGES``, ``SIDE_STATES``, ``TICK_ORDER``, ``run_id_of``,
  ``decision_argv``, ``Engine``, ``job_start``, ``authority_ref``, ``refresh_check``,
  ``stalled``, ``park_for_hit``, ``park_one``, ``write_digest``, ``brief_block``,
  ``result_refusal`` and ``status_rev``.

Every store and every repository is under ``tmp_path``. No test starts a real worker, a real
decision session or a real notice: the engine gets fakes for each one.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import re
import sqlite3
import time
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tools.tests.run_parameters_fixtures import build_fixture as bf
from test_orch_store import (
    FX1,
    FX2,
    Said,
    _build,
    _campaign,
    _columns,
    _done,
    _dump,
    _main,
    _new_db,
    _old_store,
    _one,
    _open,
    _refused,
    _rows,
    _store,
    _tables,
    _version,
)
from test_credits_state import ROOT, T0, at, run_cli
from tools import credits_state as cs
from tools import land_journal as lj

pytestmark = [pytest.mark.integration, pytest.mark.timeout(600)]

TICK_TOOL = ROOT / "tools" / "orch_tick.py"
BACKENDS_TOOL = ROOT / "tools" / "orch_backends.py"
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
SIDES = ("parked_decision", "parked_human", "parked_quota", "failed", "blocked")
PARKS = ("parked_decision", "parked_human", "parked_quota")
STATES = STAGES + SIDES
#: The stages that may move to a side state: each stage before ``landed``.
ACTIVE = STAGES[:8]
FORWARD = frozenset(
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
PROOFS = ("terminal_state", "verdicts", "validator", "landing_commit")
SESSION_ENTITY = "campaign_session"
PLAN_SLUG = "2026-12-01-fx-work"
CLAIM = "tools/a.py"
INPUT = "docs/build-plan/fx.md"
AUTH_SESSION = "dddddddd-0000-4000-8000-000000000004"
AUTH_MESSAGE = "eeeeeeee-0000-4000-8000-000000000005"
SQL_WORDS = re.compile(r"\b(INSERT|UPDATE|DELETE|CREATE)\b\s")
PUBLISH_TEXT = ("git push", "git merge", "git tag", '"push"', '"merge"', '"tag"')
REFUSED = ("push", "merge", "tag", "release", "deploy", "verdict", "rule-tier-c")


# --- helpers ------------------------------------------------------------------------------


def _ready13() -> None:
    """Schema step 13 and the engine file are there (the first assertion of a test)."""
    assert 13 in cs.SCHEMA_STEPS, "credits_state.py has no schema step 13"
    assert TICK_TOOL.is_file(), "tools/orch_tick.py is absent"


def _ot() -> ModuleType:
    """The engine module."""
    _ready13()
    return importlib.import_module("tools.orch_tick")


def _ob() -> ModuleType:
    """The backend module."""
    assert BACKENDS_TOOL.is_file(), "tools/orch_backends.py is absent"
    return importlib.import_module("tools.orch_backends")


def _sql(db: Path, sql: str, *params: Any) -> None:
    """One test-setup write (the engine itself writes only through the store verbs)."""
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.execute(sql, params)
        con.commit()


def _put(db: Path, session: str, state: str, campaign: str = "camp-1") -> None:
    """Set the state of a session directly (test setup only)."""
    _sql(
        db,
        "UPDATE campaign_sessions SET state = ? WHERE campaign = ? AND session = ?",
        state,
        campaign,
        session,
    )


def _state(db: Path, session: str, campaign: str = "camp-1") -> str:
    sql = "SELECT state FROM campaign_sessions WHERE campaign = ? AND session = ?"
    return str(_one(db, sql, campaign, session)["state"])


def _job(db: Path, op: str) -> dict[str, Any]:
    return _one(db, "SELECT * FROM jobs WHERE op = ?", op)


def _move(
    db: Path, session: str, frm: str, to: str, *extra: str, op: str, now: int = 0
) -> Said:
    who = ("--campaign", "camp-1", "--session", session)
    return _store(
        db, "session-move", *who, "--from", frm, "--to", to, *extra, op=op, now=now
    )


def _allowed(frm: str, to: str, *, via: bool, left: str | None) -> bool:
    """The oracle of ``MOVES`` (``left``: the stage that a parked session left)."""
    if frm == to or frm == "done":
        return False
    if frm in ("failed", "blocked"):
        if to == "queued":
            return via
        return frm == "blocked" and to == "failed" and not via
    if via:
        return False
    if frm in PARKS:
        return to in (left, "failed")
    if frm in ACTIVE and to in SIDES:
        return True
    return (frm, to) in FORWARD


def _admit(
    db: Path,
    session: str,
    *,
    op: str,
    kind: str = "exec",
    claims: Sequence[str] = (),
    now: int = 0,
) -> Said:
    who = ("--campaign", "camp-1", "--session", session)
    args = (*who, "--kind", kind, "--claims", json.dumps(list(claims)))
    return _store(db, "job-admit", *args, op=op, now=now)


def _two(tmp_path: Path, **limits: Any) -> tuple[bf.Fixture, Path]:
    """An open camp-1 with FX1 and FX2, both ``executing``."""
    _ready13()
    fx = _build(tmp_path)
    db = _new_db(tmp_path)
    _open(fx, db, "camp-1", **limits)
    _done(db, "session-add", *FX1, "--kind", "planned", op="add-1")
    _done(db, "session-add", *FX2, "--kind", "planned", op="add-2")
    _put(db, "FX1", "executing")
    _put(db, "FX2", "executing")
    return fx, db


def _commit_all(repo: Path, message: str) -> str:
    bf.git(repo, "add", "-A")
    bf.git(repo, "commit", "-q", "-m", message)
    return bf.git(repo, "rev-parse", "HEAD")


def _authorization() -> dict[str, Any]:
    return {
        "schema": "authorization/1",
        "source": "USER_EXPLICIT",
        "session": AUTH_SESSION,
        "message_uuid": AUTH_MESSAGE,
        "grants": ["exec_start"],
    }


def _plan(fx: bf.Fixture, *, bound: bool = False) -> tuple[str, str]:
    """A plan with a ``task.md``, one claim file and one input; ``(plan, base)``."""
    plan = f"docs/execution/plans/{PLAN_SLUG}"
    front: dict[str, Any] = {
        "project": PLAN_SLUG,
        "run_parameters": {"authorization": _authorization()},
        "bound_sessions": ["ffffffff-0000-4000-8000-000000000006"] if bound else [],
    }
    fx.write_text(f"{plan}/task.md", bf.frontmatter(front) + "\n# Task\n")
    fx.write_text(CLAIM, "VALUE = 1\n")
    fx.write_text(INPUT, "# fx input\n")
    return plan, _commit_all(fx.repo, "fixture plan")


def _expected_ref() -> str:
    block = json.dumps(_authorization(), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(block.encode("utf-8")).hexdigest()
    return f"{AUTH_SESSION}/{AUTH_MESSAGE}/sha256:{digest}"


def _ok(_kind: str) -> str | None:
    return None


def _ok2(_a: str, _b: str) -> str | None:
    return None


def _start(
    ot: ModuleType,
    fx: bf.Fixture,
    db: Path,
    session: str,
    *,
    op: str,
    plan: str,
    base: str,
    kind: str = "exec",
    now: int = 0,
    **kw: Any,
) -> str:
    """``job_start`` with owners that admit."""
    args: dict[str, Any] = {
        "db": db,
        "repo": fx.repo,
        "campaign": "camp-1",
        "session": session,
        "kind": kind,
        "op": op,
        "plan": plan,
        "base": base,
        "claims": [CLAIM],
        "inputs": [INPUT],
        "now": at(now),
        "quota": _ok,
        "grant": _ok,
        "facts": _ok2,
    }
    args.update(kw)
    return str(ot.job_start(**args))


class Clock:
    """A test clock: ``T0`` plus ``seconds``."""

    def __init__(self, seconds: int = 0) -> None:
        self.seconds = seconds

    def __call__(self) -> datetime:
        return T0 + timedelta(seconds=self.seconds)


class Runs:
    """A fake backend: it records each start and reports the states that a test sets."""

    def __init__(self, ob: ModuleType) -> None:
        self.ob = ob
        self.started: list[str] = []
        self.states: dict[str, Any] = {}
        self.exits: dict[str, int | None] = {}

    def start(self, manifest: dict[str, Any]) -> Any:
        self.started.append(str(manifest["job"]))
        return self.ob.RunRef(str(manifest["run_id"]))

    def poll(self, run: Any) -> Any:
        return self.states.get(run.run_id, self.ob.RunState(alive=True))

    def message(self, run: Any, text: str) -> None:
        del run, text

    def stop(self, run: Any) -> None:
        del run

    def collect(self, run: Any) -> Any:
        return self.ob.Result(run.run_id, self.exits.get(run.run_id, 0), "")


class Fakes:
    """The fakes of one engine and what they saw."""

    def __init__(self, ob: ModuleType) -> None:
        self.runs = Runs(ob)
        self.sent: list[str] = []
        self.launched: list[list[str]] = []
        self.quota_reason: str | None = None
        self.pushes: list[str] = []
        self.send_ok = True
        self.on_launch: Any = None

    def notify(self, cls: str, key: str, text: str) -> bool:
        del cls, text
        self.sent.append(key)
        if not self.send_ok:
            raise RuntimeError("send failed")
        return True

    def launch(self, argv: list[str]) -> int:
        self.launched.append(list(argv))
        if self.on_launch is not None:
            self.on_launch()
        return 0

    def quota(self, kind: str) -> str | None:
        del kind
        return self.quota_reason

    def push_queue(self) -> list[str]:
        return list(self.pushes)


def _engine(
    ot: ModuleType, fx: bf.Fixture, db: Path, tmp_path: Path, *, clock: Clock, **kw: Any
) -> tuple[Any, Fakes]:
    fakes = Fakes(_ob())
    args: dict[str, Any] = {
        "backend": fakes.runs,
        "clock": clock,
        "notify": fakes.notify,
        "launch": fakes.launch,
        "quota": fakes.quota,
        "push_queue": fakes.push_queue,
        "halt_path": tmp_path / "lanes" / "HALT",
        "runs_dir": tmp_path / "runs",
        "tick_wait_s": 0.01,
        "poll_s": 0.01,
    }
    args.update(kw)
    return ot.Engine(db, fx.repo, **args), fakes


def _notes(db: Path, kind: str) -> list[dict[str, Any]]:
    rows = _rows(db, "SELECT * FROM notices WHERE kind = 'orch_note'")
    return [row for row in rows if json.loads(row["body_json"])["kind"] == kind]


def _last_into(db: Path, session: str, state: str) -> int:
    sql = (
        "SELECT MAX(id) AS id FROM transitions WHERE entity = ? AND entity_id = ?"
        " AND to_state = ?"
    )
    return int(_one(db, sql, SESSION_ENTITY, f"camp-1/{session}", state)["id"])


# --- the exact pin and AC-931.13: the store step ------------------------------------------


def test_schema_pin_exact() -> None:
    """The one exact pin of the newest step of the store (AO3-D7)."""
    assert cs.SCHEMA_VERSION == 13
    assert set(cs.SCHEMA_STEPS) == set(range(1, 14))


def test_ac931_13_new_tables_and_columns(tmp_path: Path) -> None:
    """Step 13: the new job columns, the three new tables and ``campaigns.paused``."""
    _ready13()
    db = _new_db(tmp_path)
    assert {"attempt", "beat_at", "manifest_sha256", "claims_json", "exit"} <= _columns(
        db, "jobs"
    )
    assert {"engine_lease", "job_capabilities", "job_manifests"} <= _tables(db)
    assert {"holder", "pid", "created_at", "boot_id", "taken_at"} <= _columns(
        db, "engine_lease"
    )
    cap = {"id", "job", "issuer", "base", "plan_sha256", "policy_digest"}
    cap |= {"authority_ref", "scope_json", "ops_json", "expires_at", "state"}
    assert cap <= _columns(db, "job_capabilities")
    assert {"sha256", "job", "body_json"} <= _columns(db, "job_manifests")
    assert "paused" in _columns(db, "campaigns")


def _v12_rows(db: Path) -> None:
    """One campaign and one job, written as AO3 writes them."""
    when = "2026-10-15T09:00:00Z"
    _sql(
        db,
        "INSERT INTO campaigns (id, charter_path, charter_sha256, authority_uuid, state,"
        " max_claude_workers, max_codex_reviews, restarts_per_hour, resume_after_usage_limit,"
        " tier_b, expires, opened_at) VALUES ('camp-old', 'c.yaml', 'sha256:0', 'u', 'open',"
        " 2, 5, 2, 1, '{}', ?, ?)",
        "2099-12-31T23:59:59Z",
        when,
    )
    _sql(
        db,
        "INSERT INTO jobs (op, campaign, session, kind, state, run_id, exit, starting_at,"
        " running_at, ended_at) VALUES ('job-old', 'camp-old', 'S1', 'exec', 'ended', 'r-1',"
        " 7, ?, ?, ?)",
        when,
        when,
        when,
    )


def test_ac931_13_migrates_a_v12_store_and_keeps_each_job(tmp_path: Path) -> None:
    """An AO3 store moves to 13 in one step; the job row and the campaign stay."""
    _ready13()
    db = tmp_path / "state.db"
    _old_store(db, 12)
    _v12_rows(db)
    out = run_cli(db, "init")
    assert out.code == 0, out.show()
    assert _version(db) == 13
    job = _job(db, "job-old")
    assert (job["state"], job["run_id"], job["exit"], job["attempt"]) == (
        "ended",
        "r-1",
        7,
        0,
    )
    assert _one(db, "SELECT paused FROM campaigns")["paused"] == 0
    assert {"engine_lease", "job_capabilities", "job_manifests"} <= _tables(db)


@pytest.mark.parametrize("point", cs.CRASH_POINTS["init"])
def test_ac931_13_migration_is_one_transaction(tmp_path: Path, point: str) -> None:
    """A crash leaves a v12 store at 12 or at 13, never between; the job row stays."""
    _ready13()
    db = tmp_path / "state.db"
    _old_store(db, 12)
    _v12_rows(db)
    first = run_cli(db, "init", env={"CREDITS_TEST_CRASH_AT": f"init:{point}"})
    assert first.code == 9, first.show()
    done = point == "after_commit"
    assert _version(db) == (13 if done else 12)
    assert ("engine_lease" in _tables(db)) == done
    assert run_cli(db, "init").code == 0
    assert _version(db) == 13
    assert _job(db, "job-old")["exit"] == 7


def test_ac931_13_newer_store_is_refused(tmp_path: Path) -> None:
    """A version 14 store gives the AO3 refusal ``schema_too_new`` and no write."""
    _ready13()
    fx, db, _uid = _campaign(tmp_path)
    del fx
    _sql(db, "PRAGMA user_version = 14")
    before = _dump(db)
    said = _admit(db, "FX1", op="job-new")
    assert said.code == 3, said
    assert any("schema_too_new" in line for line in said.lines), said
    assert _dump(db) == before


def test_ac931_13_store_only_census() -> None:
    """The engine files hold no SQL write text and no ``session_state`` call (STORE_ONLY)."""
    _ready13()
    for path in (TICK_TOOL, BACKENDS_TOOL):
        assert path.is_file(), path
        text = path.read_text(encoding="utf-8")
        assert not SQL_WORDS.findall(text), (path.name, SQL_WORDS.findall(text))
        for needle in ("session_state(", '"session-state"', '"job-starting"'):
            assert needle not in text, (path.name, needle)


# --- AC-27.C4: the refused verbs ------------------------------------------------------------


def test_c4_engine_files_hold_no_publish_text() -> None:
    """No push, merge or tag text in the engine files."""
    _ready13()
    for path in (TICK_TOOL, BACKENDS_TOOL):
        assert path.is_file(), path
        text = path.read_text(encoding="utf-8")
        for needle in PUBLISH_TEXT:
            assert needle not in text, (path.name, needle)


@pytest.mark.parametrize("verb", REFUSED)
def test_c4_refused_verb(tmp_path: Path, verb: str) -> None:
    """Each refused verb gives ``refused:<verb>``, exit 1 and no store write."""
    _ready13()
    _fx, db, _uid = _campaign(tmp_path)
    before = _dump(db)
    said = _main("orch", [verb, "--db", str(db), "camp-1"], None)
    assert said.code == 1, said
    assert f"refused:{verb}" in said.lines, said
    assert _dump(db) == before


# --- AC-931.2: the moves and the admission ----------------------------------------------------


def test_ac931_2_states_and_tick_order() -> None:
    """The 10 stages, the 5 side states and the six steps of one tick."""
    ot = _ot()
    assert tuple(ot.STAGES) == STAGES
    assert tuple(ot.SIDE_STATES) == SIDES
    assert tuple(ot.TICK_ORDER) == (
        "reconcile",
        "quota",
        "collect",
        "land",
        "render",
        "wait",
    )


@pytest.mark.parametrize("frm", STATES)
def test_ac931_2_each_pair_of_the_15_states(tmp_path: Path, frm: str) -> None:
    """``session-move`` allows each move of ``MOVES`` and refuses each other move."""
    _ready13()
    fx, db, _uid = _campaign(tmp_path)
    left: str | None = None
    if frm in SIDES:
        left = "planning"
        _put(db, "FX1", left)
        assert _move(db, "FX1", left, frm, op="setup-move").code == 0
    else:
        _put(db, "FX1", frm)
    n = 0
    for to in STATES:
        for via in (False, True):
            n += 1
            extra = ("--via", "resume") if via else ()
            if (frm, to) == ("landed", "done") and not via:
                extra = ("--repo", str(fx.repo), "--run", "r-none")
                _refused(
                    db,
                    "session-move",
                    *FX1,
                    "--from",
                    frm,
                    "--to",
                    to,
                    *extra,
                    op=f"m{n}",
                    expected="done_refused:terminal_state",
                )
                continue
            if _allowed(frm, to, via=via, left=left):
                said = _move(db, "FX1", frm, to, *extra, op=f"m{n}")
                assert said.code == 0, (frm, to, via, said)
                assert _state(db, "FX1") == to
                _put(db, "FX1", frm)
                continue
            _refused(
                db,
                "session-move",
                *FX1,
                "--from",
                frm,
                "--to",
                to,
                *extra,
                op=f"m{n}",
                expected=f"move_refused:{frm}->{to}",
            )


def test_ac931_2_pending_moves_to_queued_only(tmp_path: Path) -> None:
    """A new session (AO3 ``pending``) moves to ``queued`` and to no other state."""
    _ready13()
    _fx, db, _uid = _campaign(tmp_path)
    for n, to in enumerate(("planning", "executing", "done", "failed")):
        _refused(
            db,
            "session-move",
            *FX1,
            "--from",
            "pending",
            "--to",
            to,
            op=f"p{n}",
            expected=f"move_refused:pending->{to}",
        )
    assert _move(db, "FX1", "pending", "queued", op="p-ok").code == 0
    assert _state(db, "FX1") == "queued"


def test_ac931_2_stale_old_state_is_refused(tmp_path: Path) -> None:
    """Compare and swap: a ``--from`` that is not the stored state is refused."""
    _ready13()
    _fx, db, _uid = _campaign(tmp_path)
    _put(db, "FX1", "planning")
    _refused(
        db,
        "session-move",
        *FX1,
        "--from",
        "queued",
        "--to",
        "planning",
        op="stale",
        expected="move_refused:queued->planning",
    )
    _refused(
        db,
        "session-move",
        *FX1,
        "--from",
        "planning",
        "--to",
        "bogus",
        op="bogus",
        expected="move_refused:planning->bogus",
    )


def test_ac931_2_admit_writes_one_starting_job(tmp_path: Path) -> None:
    """``job-admit`` inserts one ``starting`` job with its attempt and its claims."""
    _fx, db = _two(tmp_path)
    said = _admit(db, "FX1", op="job-1", claims=[CLAIM])
    assert said.code == 0, said
    assert "job_admitted job-1" in said.lines
    job = _job(db, "job-1")
    assert (job["state"], job["attempt"], job["run_id"]) == ("starting", 1, None)
    assert json.loads(job["claims_json"]) == [CLAIM]


def test_ac931_2_admit_refuses_a_busy_session(tmp_path: Path) -> None:
    """A second job of one session gives ``admit_refused:session_busy``, also when unknown."""
    _fx, db = _two(tmp_path)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="job-1")
    args = (*FX1, "--kind", "exec", "--claims", "[]")
    _refused(db, "job-admit", *args, op="job-2", expected="admit_refused:session_busy")
    _done(db, "job-unknown", "--job", "job-1", op="u-1")
    _refused(db, "job-admit", *args, op="job-3", expected="admit_refused:session_busy")


def test_ac931_2_admit_refuses_at_capacity(tmp_path: Path) -> None:
    """A campaign at ``max_claude_workers`` gives ``admit_refused:capacity``."""
    _fx, db = _two(tmp_path, max_claude_workers=1)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="job-1")
    args = (*FX2, "--kind", "exec", "--claims", "[]")
    _refused(db, "job-admit", *args, op="job-2", expected="admit_refused:capacity")


def test_ac931_2_admit_refuses_a_claimed_path(tmp_path: Path) -> None:
    """A claim path of another active job, or a folder that holds it, is refused."""
    _fx, db = _two(tmp_path)
    claims = json.dumps([CLAIM])
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", claims, op="job-1")
    for n, claim in enumerate((CLAIM, "tools/")):
        args = (*FX2, "--kind", "exec", "--claims", json.dumps([claim]))
        _refused(db, "job-admit", *args, op=f"c{n}", expected="admit_refused:claim")
    other = json.dumps(["docs/other.md"])
    _done(db, "job-admit", *FX2, "--kind", "exec", "--claims", other, op="job-ok")


def test_ac931_2_admit_refuses_a_stage_that_starts_no_job(tmp_path: Path) -> None:
    """A session in ``plan_review`` (no job starts there) gives ``admit_refused:stage``."""
    _fx, db = _two(tmp_path)
    for n, state in enumerate(("plan_review", "exec_review", "parked_human", "done")):
        _put(db, "FX1", state)
        args = (*FX1, "--kind", "exec", "--claims", "[]")
        _refused(db, "job-admit", *args, op=f"s{n}", expected="admit_refused:stage")


def test_ac931_2_admit_refuses_a_paused_or_closed_campaign(tmp_path: Path) -> None:
    """A paused campaign and a closed one give ``admit_refused:campaign``."""
    _fx, db = _two(tmp_path)
    _done(db, "campaign-pause", "--campaign", "camp-1", op="pause-1")
    assert _one(db, "SELECT paused FROM campaigns")["paused"] == 1
    args = (*FX1, "--kind", "exec", "--claims", "[]")
    _refused(db, "job-admit", *args, op="j1", expected="admit_refused:campaign")
    _done(db, "campaign-resume", "--campaign", "camp-1", op="resume-1")
    _done(db, "campaign-close", "--campaign", "camp-1", op="close-1")
    _refused(db, "job-admit", *args, op="j2", expected="admit_refused:campaign")


# --- AC-931.3: the four proofs of done -------------------------------------------------------


def _journal(repo: Path, run: str, proofs: dict[str, Any] | None) -> None:
    """A land journal to ``records_done``, then ``audit_done`` with ``proofs`` (None: none)."""
    steps: list[tuple[str, dict[str, Any]]] = [
        ("validation_claimed", {}),
        ("intent", {"carrier": "grant"}),
        ("authority_checked", {}),
        ("authority_consumed", {}),
        ("ref_moved", {}),
        ("sync_done", {}),
        ("records_done", {}),
    ]
    if proofs is not None:
        steps.append(("audit_done", {"carrier": "grant", "proofs": proofs}))
    for step, facts in steps:
        lj.append(repo, run, "FX1", "op-land", step, facts)


def _all_proofs() -> dict[str, Any]:
    return {
        "terminal_state": "closed",
        "verdicts": ["worker"],
        "validator": "pass",
        "landing_commit": f"{'a' * 40}->{'b' * 40}",
    }


@pytest.mark.parametrize("proof", PROOFS)
def test_ac931_3_done_needs_each_proof(tmp_path: Path, proof: str) -> None:
    """A missing proof gives ``done_refused:<proof>`` and no write."""
    _ready13()
    fx, db, _uid = _campaign(tmp_path)
    proofs = _all_proofs()
    del proofs[proof]
    _journal(fx.repo, "r-final", proofs)
    _put(db, "FX1", "landed")
    args = (*FX1, "--from", "landed", "--to", "done")
    run = ("--repo", str(fx.repo), "--run", "r-final")
    _refused(db, "session-move", *args, *run, op="d1", expected=f"done_refused:{proof}")


def test_ac931_3_done_with_the_four_proofs(tmp_path: Path) -> None:
    """With the four proofs of the final audit the session moves to ``done``."""
    _ready13()
    fx, db, _uid = _campaign(tmp_path)
    _journal(fx.repo, "r-final", _all_proofs())
    _put(db, "FX1", "landed")
    run = ("--repo", str(fx.repo), "--run", "r-final")
    assert _move(db, "FX1", "landed", "done", *run, op="d-ok").code == 0
    assert _state(db, "FX1") == "done"


def test_ac931_3_no_audit_record_is_refused(tmp_path: Path) -> None:
    """A journal with no ``audit_done`` line gives ``done_refused:terminal_state``."""
    _ready13()
    fx, db, _uid = _campaign(tmp_path)
    _journal(fx.repo, "r-open", None)
    _put(db, "FX1", "landed")
    args = (*FX1, "--from", "landed", "--to", "done")
    run = ("--repo", str(fx.repo), "--run", "r-open")
    _refused(
        db, "session-move", *args, *run, op="d2", expected="done_refused:terminal_state"
    )


# --- AC-931.7: retry, stall, reaper, protected paths, bound task, brief ----------------------


def test_ac931_7_third_red_gate_is_refused(tmp_path: Path) -> None:
    """Two failed attempts of one kind; the third admit gives ``admit_refused:retry_cap``."""
    _fx, db = _two(tmp_path)
    for n in (1, 2):
        _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op=f"g{n}")
        assert _job(db, f"g{n}")["attempt"] == n
        _done(db, "job-running", "--job", f"g{n}", "--run-id", f"r-g{n}", op=f"gr{n}")
        _done(db, "job-end", "--job", f"g{n}", "--exit", "1", op=f"ge{n}")
    args = (*FX1, "--kind", "exec", "--claims", "[]")
    _refused(db, "job-admit", *args, op="g3", expected="admit_refused:retry_cap")


def test_ac931_7_a_pass_resets_the_attempt(tmp_path: Path) -> None:
    """A job that ends with exit 0 starts the count again."""
    _fx, db = _two(tmp_path)
    exits = ("1", "0")
    for n, code in enumerate(exits, start=1):
        _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op=f"g{n}")
        _done(db, "job-end", "--job", f"g{n}", "--exit", code, op=f"ge{n}")
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="g3")
    assert _job(db, "g3")["attempt"] == 1


def test_ac931_7_retry_cap_parks_the_session_with_a_ki_note(tmp_path: Path) -> None:
    """At the cap, collect moves the session to ``parked_human`` and writes a ``ki`` note."""
    ot = _ot()
    ob = _ob()
    fx, db = _two(tmp_path)
    for n in (1, 2):
        _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op=f"g{n}")
        _done(db, "job-running", "--job", f"g{n}", "--run-id", f"r-g{n}", op=f"gr{n}")
        if n == 1:
            _done(db, "job-end", "--job", "g1", "--exit", "1", op="ge1")
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(60))
    fakes.runs.states["r-g2"] = ob.RunState(alive=False, exit=1)
    fakes.runs.exits["r-g2"] = 1
    engine.tick()
    assert _job(db, "g2")["state"] == "ended"
    assert _state(db, "FX1") == "parked_human"
    assert _state(db, "FX2") == "executing"
    assert len(_notes(db, "ki")) == 1


def test_ac931_7_reaper_ends_an_unknown_job_with_a_null_exit(tmp_path: Path) -> None:
    """An ``unknown`` job whose tree ended gets ``job-end --exit none``."""
    ot = _ot()
    ob = _ob()
    fx, db = _two(tmp_path)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="j-1")
    _done(db, "job-unknown", "--job", "j-1", op="u-1")
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(60))
    fakes.runs.states[ot.run_id_of("j-1")] = ob.RunState(alive=False, exit=None)
    engine.reconcile()
    job = _job(db, "j-1")
    assert (job["state"], job["exit"]) == ("ended", None)


def test_ac931_7_job_end_takes_none_and_an_unknown_job(tmp_path: Path) -> None:
    """The store side of the reaper: ``--exit none`` stores null; ``unknown`` may end."""
    _fx, db = _two(tmp_path)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="j-1")
    _done(db, "job-unknown", "--job", "j-1", op="u-1")
    said = _done(db, "job-end", "--job", "j-1", "--exit", "none", op="e-1")
    assert "job_ended j-1 none" in said.lines
    assert _job(db, "j-1")["exit"] is None
    _refused(db, "job-unknown", "--job", "j-1", op="u-2", expected="store_bad:job")


def test_ac931_7_stall_rule(tmp_path: Path) -> None:
    """A job is stalled when its last beat is older than the stall limit of its manifest."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    _put(db, "FX1", "executing")
    said = _start(ot, fx, db, "FX1", op="s-1", plan=plan, base=base, stall_s=50.0)
    assert said == "start_admitted s-1", said
    _done(db, "job-running", "--job", "s-1", "--run-id", "r-s1", op="sr", now=0)
    _done(db, "job-beat", "--job", "s-1", op="sb", now=10)
    assert _job(db, "s-1")["beat_at"] == at(10)
    assert ot.stalled(db, at(30)) == []
    assert ot.stalled(db, at(70)) == ["s-1"]


def test_ac931_7_protected_paths(tmp_path: Path) -> None:
    """A result that touches a protected path gives ``protected_path:<path>``."""
    ot = _ot()
    repo = ROOT
    for path in (
        ".claude/settings.json",
        "AGENTS.md",
        "GUARDRAILS.md",
        "tools/ref_guard.py",
    ):
        assert ot.result_refusal(repo, [path], []) == f"protected_path:{path}"
    assert (
        ot.result_refusal(repo, [".claude/settings.json"], [".claude/settings.json"])
        is None
    )
    assert ot.result_refusal(repo, ["tools/plain_new_file.py"], []) is None
    del tmp_path


def test_ac931_7_bound_task_edit_is_refused(tmp_path: Path) -> None:
    """A result that changes a ``task.md`` with a ``bound_sessions`` entry is refused."""
    ot = _ot()
    fx = _build(tmp_path)
    plan, _base = _plan(fx, bound=True)
    task = f"{plan}/task.md"
    assert ot.result_refusal(fx.repo, [task], []) == f"bound_task_edit:{task}"
    free = "docs/execution/plans/2026-12-02-free/task.md"
    fx.write_text(
        free, bf.frontmatter({"project": "free", "bound_sessions": []}) + "\n"
    )
    assert ot.result_refusal(fx.repo, [free], []) is None


def test_ac931_7_brief_lists_the_concurrent_sessions(tmp_path: Path) -> None:
    """The brief block names the charter, the ledger channel and each other session's claims."""
    ot = _ot()
    _fx, db = _two(tmp_path)
    _done(
        db,
        "job-admit",
        *FX1,
        "--kind",
        "exec",
        "--claims",
        json.dumps([CLAIM]),
        op="b1",
    )
    other = json.dumps(["docs/b.md"])
    _done(db, "job-admit", *FX2, "--kind", "exec", "--claims", other, op="b2")
    text = ot.brief_block(db, "camp-1", "FX1")
    assert "camp-1.charter.yaml" in text
    assert "credits_msg.py decision" in text
    assert "FX2" in text and "docs/b.md" in text
    assert "Leave your changes uncommitted. End at C3." in text
    assert "background" in text


# --- AC-931.1: the tick ------------------------------------------------------------------------


def test_ac931_1_one_tick_runs_the_steps_in_order(tmp_path: Path) -> None:
    """A tick with a fake clock records reconcile, quota, collect, land, render and wait."""
    ot = _ot()
    fx, db = _two(tmp_path)
    engine, _fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    assert engine.tick() == list(ot.TICK_ORDER)


def test_ac931_1_the_wait_ends_at_a_store_event(tmp_path: Path) -> None:
    """The wait ends at a new transition, or after the tick wait."""
    ot = _ot()
    fx, db = _two(tmp_path)
    engine, _fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    engine.tick()
    engine.tick_wait_s = 0.2
    began = time.monotonic()
    assert engine.wait() == "timeout"
    assert time.monotonic() - began >= 0.2
    engine.tick_wait_s = 30.0
    assert _move(db, "FX1", "executing", "exec_review", op="ev").code == 0
    began = time.monotonic()
    assert engine.wait() == "event"
    assert time.monotonic() - began < 10.0


def test_ac931_1_reconcile_marks_a_starting_job_without_a_run_unknown(
    tmp_path: Path,
) -> None:
    """A ``starting`` job of an earlier supervisor with no run becomes ``unknown``."""
    ot = _ot()
    fx, db = _two(tmp_path)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="j-1", now=0)
    engine, _fakes = _engine(ot, fx, db, tmp_path, clock=Clock(60))
    engine.reconcile()
    assert _job(db, "j-1")["state"] == "unknown"


def test_ac931_1_a_starting_job_with_a_run_id_stays_starting(tmp_path: Path) -> None:
    """A ``starting`` job that has its run id is not made ``unknown``."""
    ot = _ot()
    fx, db = _two(tmp_path)
    _done(db, "job-admit", *FX1, "--kind", "exec", "--claims", "[]", op="j-1", now=0)
    run = ot.run_id_of("j-1")
    _done(db, "job-launch", "--job", "j-1", "--run-id", run, op="l-1", now=0)
    engine, _fakes = _engine(ot, fx, db, tmp_path, clock=Clock(60))
    engine.reconcile()
    job = _job(db, "j-1")
    assert (job["state"], job["run_id"]) == ("starting", run)


def test_ac931_1_run_id_of_is_a_result_run_name(tmp_path: Path) -> None:
    """The run id of a job is fixed by its key and is a valid AG6 run name."""
    ot = _ot()
    first = ot.run_id_of("job-1")
    assert first == ot.run_id_of("job-1")
    assert first != ot.run_id_of("job-2")
    assert re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", first), first
    del tmp_path


def test_ac931_1_a_paused_campaign_starts_no_job(tmp_path: Path) -> None:
    """In a paused campaign the tick starts no job; the other steps still run."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))

    def decide() -> None:
        said = _start(ot, fx, db, "FX1", op="p-1", plan=plan, base=base, now=1)
        assert said == "start_admitted p-1", said
        _done(db, "campaign-pause", "--campaign", "camp-1", op="pause-1", now=1)

    fakes.on_launch = decide
    assert engine.tick() == list(ot.TICK_ORDER)
    assert fakes.runs.started == []
    assert _job(db, "p-1")["state"] == "starting"


def test_ac931_1_decision_command_line(tmp_path: Path) -> None:
    """The decision session runs under ``dontAsk`` with no write tool."""
    ot = _ot()
    argv = ot.decision_argv(tmp_path, tmp_path / "brief.md", "decide-1", 900)
    joined = " ".join(argv)
    assert "Invoke-ClaudeDispatch.ps1" in joined
    assert argv[argv.index("-ModelClass") + 1] == "coordinator"
    assert argv[argv.index("-PermissionMode") + 1] == "dontAsk"
    tools = argv[argv.index("-AllowedTools") + 1]
    assert "Bash(uv run python tools/orch.py:*)" in tools
    for name in ("Edit", "Write", "NotebookEdit", "AskUserQuestion"):
        assert name not in tools.split(","), tools
    assert argv[argv.index("-TimeoutSec") + 1] == "900"
    assert argv[argv.index("-DispatchId") + 1] == "decide-1"


def test_ac931_1_an_event_starts_one_decision_session(tmp_path: Path) -> None:
    """An event writes one decision request and starts one session; no event, no session."""
    ot = _ot()
    fx, db = _two(tmp_path)
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    engine.tick()
    assert len(fakes.launched) == 1
    argv = fakes.launched[0]
    assert argv[argv.index("-PermissionMode") + 1] == "dontAsk"
    assert len(_notes(db, "decision_request")) == 1
    engine.tick()
    assert len(fakes.launched) == 1
    assert _move(db, "FX1", "executing", "exec_review", op="ev").code == 0
    engine.tick()
    assert len(fakes.launched) == 2


# --- AC-931.5: the manifest and the refresh ----------------------------------------------------


def test_ac931_5_job_start_writes_the_manifest_and_the_capability(
    tmp_path: Path,
) -> None:
    """``job-start`` admits, writes the manifest with the hashes and issues the capability."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    said = _start(
        ot, fx, db, "FX1", op="m-1", plan=plan, base=base, outer_timeout_s=600.0
    )
    assert said == "start_admitted m-1", said
    job = _job(db, "m-1")
    assert job["state"] == "starting"
    row = _one(db, "SELECT * FROM job_manifests WHERE job = ?", "m-1")
    body = json.loads(row["body_json"])
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    assert row["sha256"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert job["manifest_sha256"] == row["sha256"]
    assert body["schema"] == "orch-manifest/1"
    assert body["claims"] == {CLAIM: bf.git(fx.repo, "rev-parse", f"{base}:{CLAIM}")}
    assert body["inputs"] == {INPUT: bf.git(fx.repo, "rev-parse", f"{base}:{INPUT}")}
    assert (body["outer_timeout_s"], body["stall_s"]) == (600.0, 1800.0)
    assert body["run_id"] == ot.run_id_of("m-1")
    cap = _one(db, "SELECT * FROM job_capabilities WHERE job = ?", "m-1")
    assert cap["state"] == "issued"
    assert cap["authority_ref"] == _expected_ref()
    assert cap["base"] == base
    assert json.loads(cap["scope_json"]) == [CLAIM]
    assert sorted(json.loads(cap["ops_json"])) == ["land", "note"]
    assert cap["expires_at"] == at(600 + 3600)


def test_ac931_5_an_owner_refusal_starts_no_job(tmp_path: Path) -> None:
    """A refusal of the quota or the grant gives ``start_refused:<owner>:<reason>``."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)

    def no_quota(_kind: str) -> str | None:
        return "window_full"

    def no_grant(_plan: str) -> str | None:
        return "not_verified"

    said = _start(ot, fx, db, "FX1", op="q-1", plan=plan, base=base, quota=no_quota)
    assert said == "start_refused:quota:window_full", said
    said = _start(ot, fx, db, "FX1", op="q-2", plan=plan, base=base, grant=no_grant)
    assert said == "start_refused:grant:not_verified", said
    assert _rows(db, "SELECT op FROM jobs") == []


def test_ac931_5_a_changed_claim_moves_the_session_to_refresh(tmp_path: Path) -> None:
    """Before Red, a changed claim hash on ``main`` gives ``refresh`` and a refresh job."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    _put(db, "FX1", "plan_approved")
    assert (
        _start(ot, fx, db, "FX1", op="r-1", plan=plan, base=base)
        == "start_admitted r-1"
    )
    fx.write_text(CLAIM, "VALUE = 2\n")
    _commit_all(fx.repo, "claim moved on main")
    assert ot.refresh_check(db, fx.repo, "r-1", now=at(5)) is True
    assert _state(db, "FX1") == "refresh"
    first = _job(db, "r-1")
    assert (first["state"], first["exit"]) == ("ended", None)
    kinds = [
        row["kind"]
        for row in _rows(db, "SELECT kind FROM jobs WHERE state = 'starting'")
    ]
    assert kinds == ["refresh"]


def test_ac931_5_an_unchanged_claim_gives_no_move(tmp_path: Path) -> None:
    """The same hashes give no move and keep the job."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    _put(db, "FX1", "plan_approved")
    assert (
        _start(ot, fx, db, "FX1", op="r-1", plan=plan, base=base)
        == "start_admitted r-1"
    )
    before = _dump(db)
    assert ot.refresh_check(db, fx.repo, "r-1", now=at(5)) is False
    assert _dump(db) == before


# --- AC-931.8: the park rule -------------------------------------------------------------------


def test_ac931_8_a_tier_a_ruling_does_not_park(tmp_path: Path) -> None:
    """A tier A hit leaves the session where it is and writes nothing."""
    ot = _ot()
    _fx, db = _two(tmp_path)
    before = _dump(db)
    out = ot.park_for_hit(
        db, campaign="camp-1", session="FX1", tier="A", reason="r", now=at(1)
    )
    assert out == "not_parked"
    assert _dump(db) == before


@pytest.mark.parametrize("tier", ["B", "C", "M"])
def test_ac931_8_a_tier_b_c_or_m_hit_parks_with_a_digest_entry(
    tmp_path: Path, tier: str
) -> None:
    """The session moves to ``parked_decision`` and the digest has a "Parked for you" entry."""
    ot = _ot()
    fx, db = _two(tmp_path)
    reason = f"tier {tier} hit on D-3"
    out = ot.park_for_hit(
        db, campaign="camp-1", session="FX1", tier=tier, reason=reason, now=at(1)
    )
    assert out == "parked FX1"
    assert _state(db, "FX1") == "parked_decision"
    assert _state(db, "FX2") == "executing"
    path = Path(ot.write_digest(db, fx.repo, "camp-1", now=at(2)))
    text = path.read_text(encoding="utf-8")
    section = text.split("## Parked for you", 1)[1]
    assert "FX1" in section and reason in section
    assert "FX2" not in section


# --- AC-931.9: HALT and the round cap ----------------------------------------------------------


def test_ac931_9_halt_parks_each_active_session_and_starts_none(tmp_path: Path) -> None:
    """With ``HALT`` the tick parks each active session as ``parked_human``, one notice each."""
    ot = _ot()
    fx, db = _two(tmp_path)
    halt = tmp_path / "lanes" / "HALT"
    halt.parent.mkdir(parents=True)
    halt.write_text("stop\n", encoding="utf-8")
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0), halt_path=halt)
    engine.tick()
    assert (_state(db, "FX1"), _state(db, "FX2")) == ("parked_human", "parked_human")
    assert fakes.runs.started == []
    assert fakes.launched == []
    human = [key for key in fakes.sent if ":parked_human:" in key]
    assert sorted(key.split(":")[2] for key in human) == ["FX1", "FX2"]


def test_ac931_9_job_start_gives_halted(tmp_path: Path) -> None:
    """With ``HALT``, ``job-start`` gives ``halted`` and writes no job."""
    ot = _ot()
    fx, db = _two(tmp_path)
    plan, base = _plan(fx)
    halt = tmp_path / "HALT"
    halt.write_text("stop\n", encoding="utf-8")
    assert (
        _start(ot, fx, db, "FX1", op="h-1", plan=plan, base=base, halt_path=halt)
        == "halted"
    )
    assert _rows(db, "SELECT op FROM jobs") == []


def test_ac931_9_a_round_cap_parks_one_session_only(tmp_path: Path) -> None:
    """A round cap in FX1 parks FX1; FX2 stays ``executing``."""
    ot = _ot()
    _fx, db = _two(tmp_path)
    out = ot.park_one(
        db, campaign="camp-1", session="FX1", reason="round_cap", now=at(1)
    )
    assert out == "parked FX1"
    assert (_state(db, "FX1"), _state(db, "FX2")) == ("parked_human", "executing")
    assert len(_notes(db, "park")) == 1


# --- AC-931.12: the notices --------------------------------------------------------------------


def test_ac931_12_one_notice_for_each_move_and_none_on_a_repeat(tmp_path: Path) -> None:
    """A move to ``parked_decision`` and to ``failed`` each give one notice, once."""
    ot = _ot()
    fx, db = _two(tmp_path)
    assert _move(db, "FX1", "executing", "parked_decision", op="pd").code == 0
    assert _move(db, "FX2", "executing", "failed", op="pf").code == 0
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    engine.tick()
    keys = {
        f"orch:camp-1:FX1:parked_decision:{_last_into(db, 'FX1', 'parked_decision')}",
        f"orch:camp-1:FX2:failed:{_last_into(db, 'FX2', 'failed')}",
    }
    assert set(fakes.sent) == keys
    engine.tick()
    assert sorted(fakes.sent) == sorted(keys)
    stored = {row["notice_key"] for row in _rows(db, "SELECT notice_key FROM notices")}
    assert keys <= stored


def test_ac931_12_no_notice_for_parked_quota(tmp_path: Path) -> None:
    """A move to ``parked_quota`` sends no notice."""
    ot = _ot()
    fx, db = _two(tmp_path)
    assert _move(db, "FX1", "executing", "parked_quota", op="pq").code == 0
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    engine.tick()
    assert not [key for key in fakes.sent if ":parked_quota:" in key]


def test_ac931_12_one_notice_for_each_new_push_entry(tmp_path: Path) -> None:
    """A new push-queue entry gives ``orch:push:<sha>`` once."""
    ot = _ot()
    fx, db = _two(tmp_path)
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    fakes.pushes = ["c" * 40]
    engine.tick()
    engine.tick()
    assert [key for key in fakes.sent if key.startswith("orch:push:")] == [
        f"orch:push:{'c' * 40}"
    ]


def test_ac931_12_a_failed_send_keeps_the_tick_going(tmp_path: Path) -> None:
    """A send that fails is logged; the tick ends all its steps; a repeat sends nothing."""
    ot = _ot()
    fx, db = _two(tmp_path)
    assert _move(db, "FX1", "executing", "parked_human", op="ph").code == 0
    engine, fakes = _engine(ot, fx, db, tmp_path, clock=Clock(0))
    fakes.send_ok = False
    assert engine.tick() == list(ot.TICK_ORDER)
    assert len(fakes.sent) == 1
    engine.tick()
    assert len(fakes.sent) == 1


# --- the engine verbs and the state revision -------------------------------------------------


def test_engine_verbs_carry_the_state_revision(tmp_path: Path) -> None:
    """``orch.py pause`` with a stale ``--rev`` gives ``stale_rev``; a fresh one pauses."""
    ot = _ot()
    _fx, db = _two(tmp_path)
    rev = ot.status_rev(db, "camp-1")
    assert re.fullmatch(r"[0-9a-f]{64}", rev), rev
    base = ["pause", "--db", str(db), "--campaign", "camp-1", "--key", "k-1"]
    before = _dump(db)
    stale = _main("orch", [*base, "--rev", "0" * 64], None)
    assert stale.code == 1, stale
    assert "stale_rev" in stale.lines, stale
    assert _dump(db) == before
    fresh = _main("orch", [*base[:-1], "k-2", "--rev", rev], None)
    assert fresh.code == 0, fresh
    assert _one(db, "SELECT paused FROM campaigns")["paused"] == 1
    assert _move(db, "FX1", "executing", "exec_review", op="ev").code == 0
    assert ot.status_rev(db, "camp-1") != rev
