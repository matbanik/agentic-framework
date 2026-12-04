"""MEU-931 the corrections of execution review round 1 (plan 2026-11-05-ao4-engine-tick-workflow).

Each test states the correct behaviour of one finding R1 to R11 or R13 of the round 1 review
(``.agent/context/handoffs/2026-11-05-ao4-engine-tick-workflow-implementation-critical-review.md``).
The reviewer reproduced each defect with the fakes of this file; these tests invert the
reproductions. They were written before the corrections and failed first (RED, AO4 EA-32).

Each test uses a store under ``tmp_path``, the fake backend or a fake stage runner, and no real
worker, git commit, gate or decision session. R12 is the content of the framework port diff;
``rows.sh fwv`` checks it.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psutil
import pytest

from test_orch_store import _new_db
from test_credits_state import T0, at
from tools import orch_backends as ob
from tools import orch_store as st
from tools import orch_tick as ot

pytestmark = [pytest.mark.integration, pytest.mark.timeout(600)]

CLAIM = "tools/a.py"
PLAN_SHA = "b" * 64
DISPATCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
TASK = (
    b"---\nrun_parameters:\n  authorization:\n    session: typed-session\n"
    b"    message_uuid: typed-message\n---\n# Task\n"
)


# --- helpers ------------------------------------------------------------------------------------


@contextlib.contextmanager
def _con(db: Path) -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(db)
    try:
        con.row_factory = sqlite3.Row
        yield con
        con.commit()
    finally:
        con.close()


def _seed(tmp_path: Path, *, campaign: str = "camp", workers: int = 2) -> Path:
    """A store with one open campaign and one ``executing`` session S1 (test setup SQL)."""
    db = _new_db(tmp_path)
    with _con(db) as con:
        con.execute(
            "INSERT INTO campaigns (id, charter_path, charter_sha256, authority_uuid, state,"
            " max_claude_workers, max_codex_reviews, restarts_per_hour,"
            " resume_after_usage_limit, tier_b, expires, opened_at)"
            " VALUES (?, 'fixture.yaml', 'sha256:0', 'fixture', 'open', ?, 2, 2, 1, '{}',"
            " '2099-12-31T23:59:59Z', ?)",
            (campaign, workers, at(0)),
        )
        con.execute(
            "INSERT INTO campaign_sessions (campaign, session, state, kind)"
            " VALUES (?, 'S1', 'executing', 'planned')",
            (campaign,),
        )
    return db


def _sql(db: Path, sql: str, *params: object) -> None:
    with _con(db) as con:
        con.execute(sql, params)


def _row(db: Path, sql: str, *params: object) -> dict[str, Any] | None:
    with _con(db) as con:
        found = con.execute(sql, params).fetchone()
    return None if found is None else dict(found)


def _value(db: Path, sql: str, *params: object) -> Any:
    found = _row(db, sql, *params)
    assert found is not None, sql
    return next(iter(found.values()))


def _call(db: Path, key: str, seconds: int = 0) -> st.Call:
    return st.Call(str(db), key, at(seconds))


def _ki_notes(db: Path) -> int:
    rows = 0
    with _con(db) as con:
        for row in con.execute(
            "SELECT body_json FROM notices WHERE kind = 'orch_note'"
        ):
            if json.loads(row["body_json"]).get("kind") == "ki":
                rows += 1
    return rows


def _engine(
    db: Path,
    tmp_path: Path,
    *,
    backend: Any = None,
    launched: list[list[str]] | None = None,
    launch: Callable[[list[str]], int] | None = None,
    seconds: int = 0,
) -> Any:
    def record(argv: list[str]) -> int:
        if launched is not None:
            launched.append(list(argv))
        return 0

    return ot.Engine(
        db,
        tmp_path,
        backend=backend if backend is not None else ob.FakeBackend(),
        clock=lambda: T0 + timedelta(seconds=seconds),
        notify=lambda *a: True,
        launch=launch if launch is not None else record,
        quota=lambda kind: None,
        push_queue=lambda: [],
        halt_path=tmp_path / "HALT",
        runs_dir=tmp_path / "runs",
        tick_wait_s=0,
    )


def _admit(db: Path, key: str, *, kind: str = "exec", session: str = "S1") -> None:
    st.job_admit(
        _call(db, key), campaign="camp", session=session, kind=kind, claims=[CLAIM]
    )


def _manifest(db: Path, key: str, *, kind: str = "exec") -> None:
    """Admit ``key`` and store its manifest (no capability)."""
    _admit(db, key, kind=kind)
    body = ot.Manifest(
        ot.MANIFEST_SCHEMA,
        key,
        "camp",
        "S1",
        kind,
        "docs/execution/plans/fx",
        "a" * 40,
        {CLAIM: "absent"},
        {},
        86400,
        1800,
        ot.run_id_of(key),
    ).body()
    st.manifest_put(_call(db, key + ".manifest"), job=key, manifest=body)


def _capability(
    cap_id: str,
    job: str,
    *,
    scope: tuple[str, ...] = (CLAIM,),
    ops: tuple[str, ...] = ("land", "note"),
) -> st.Capability:
    return st.Capability(
        cap_id,
        job,
        "fixture",
        "a" * 40,
        PLAN_SHA,
        "sha256:" + "c" * 64,
        "typed-ref",
        scope,
        ops,
        at(90000),
    )


def _cap(db: Path, key: str) -> None:
    st.cap_issue(_call(db, key + ".issue"), cap=_capability("cap-" + key, key))


def _cap_state(db: Path, key: str) -> str:
    return str(
        _value(db, "SELECT state FROM job_capabilities WHERE id = ?", "cap-" + key)
    )


def _job_state(db: Path, key: str) -> str:
    return str(_value(db, "SELECT state FROM jobs WHERE op = ?", key))


def _session_state(db: Path, session: str = "S1") -> str:
    return str(
        _value(db, "SELECT state FROM campaign_sessions WHERE session = ?", session)
    )


def _patch_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """The task file and the blob hashes of a repository that is not there."""
    monkeypatch.setattr(ot, "_git_bytes", lambda *a: TASK)
    monkeypatch.setattr(ot, "_blob", lambda *a: "absent")


def _job_start(db: Path, tmp_path: Path, key: str) -> str:
    return str(
        ot.job_start(
            db=db,
            repo=tmp_path,
            campaign="camp",
            session="S1",
            kind="exec",
            op=key,
            plan="docs/execution/plans/fx",
            base="a" * 40,
            claims=[CLAIM],
            inputs=[],
            now=at(0),
            quota=lambda k: None,
            grant=lambda p: None,
            halt_path=tmp_path / "HALT",
        )
    )


def _lander(
    db: Path, tmp_path: Path, runner: Callable[[str, Any], tuple[int, str]]
) -> Any:
    return ot.Lander(
        tmp_path,
        db,
        runner=runner,
        reviews=lambda s: {"worker": {"key": "review"}},
        scope=lambda r: [],
    )


def _land(lander: Any, op: str) -> str:
    return str(
        lander.land(
            campaign="camp",
            session="S1",
            job="j1",
            cap="cap-j1",
            plan_sha256=PLAN_SHA,
            paths=[CLAIM],
            run="r1",
            op=op,
            now=at(0),
        )
    )


# --- R1: a start failure and a crash after the end reach the retry park -------------------------


def test_r1_two_start_failures_park_the_session_with_one_ki_note(
    tmp_path: Path,
) -> None:
    """Two failed starts reach the retry cap: ``parked_human`` and one ``ki`` note."""
    db = _seed(tmp_path)

    class Fails(ob.FakeBackend):
        def start(self, manifest: Any) -> ob.RunRef:
            raise ob.BackendError("start_fail:containment_off")

    engine = _engine(db, tmp_path, backend=Fails())
    for key in ("j1", "j2"):
        _manifest(db, key)
        _cap(db, key)
        engine._start_jobs()
    assert _session_state(db) == "parked_human"
    assert _ki_notes(db) == 1


def test_r1_a_crash_after_the_job_end_is_parked_by_the_next_reconcile(
    tmp_path: Path,
) -> None:
    """A failed end at the cap with no park yet (a crash) is parked once by reconcile."""
    db = _seed(tmp_path)
    for key in ("j1", "j2"):
        _admit(db, key)
        st.job_end(_call(db, key + ".end"), job=key, exit_code=1)
    engine = _engine(db, tmp_path)
    engine.reconcile()
    assert _session_state(db) == "parked_human"
    assert _ki_notes(db) == 1
    engine.reconcile()
    assert _ki_notes(db) == 1


# --- R2: an event of a paused campaign is decided after the resume ------------------------------


def test_r2_an_event_during_a_pause_is_decided_after_the_resume(tmp_path: Path) -> None:
    """A job end while the campaign is paused starts a decision session at the resume."""
    db = _seed(tmp_path)
    launched: list[list[str]] = []
    engine = _engine(db, tmp_path, launched=launched)
    engine._decide()
    assert len(launched) == 1
    st.campaign_pause(_call(db, "pause"), campaign="camp")
    _sql(
        db,
        "INSERT INTO transitions (entity, entity_id, from_state, to_state, verb, owner,"
        " at_utc) VALUES ('job', 'old', 'running', 'ended', 'fixture', 'fixture', ?)",
        at(1),
    )
    engine._decide()
    assert len(launched) == 1
    st.campaign_resume(_call(db, "resume"), campaign="camp")
    engine._decide()
    assert len(launched) == 2


# --- R8: the decision dispatch id and the launch failure ----------------------------------------


def _dispatch_ids(launched: list[list[str]]) -> list[str]:
    return [argv[argv.index("-DispatchId") + 1] for argv in launched]


def test_r8_two_engines_use_two_dispatch_ids_and_one_request_note(
    tmp_path: Path,
) -> None:
    """A restarted engine gives a new dispatch id; the decision request note stays one."""
    db = _seed(tmp_path)
    launched: list[list[str]] = []
    _engine(db, tmp_path, launched=launched)._decide()
    _engine(db, tmp_path, launched=launched)._decide()
    ids = _dispatch_ids(launched)
    assert len(ids) == 2 and ids[0] != ids[1], ids
    assert all(DISPATCH_RE.fullmatch(i) for i in ids), ids
    count = _value(
        db,
        "SELECT COUNT(*) AS n FROM notices WHERE kind = 'orch_note'"
        " AND body_json LIKE '%decision_request%'",
    )
    assert count == 1


def test_r8_a_long_campaign_id_gives_a_valid_dispatch_id(tmp_path: Path) -> None:
    """A campaign id with a colon and 100 characters still gives a valid dispatch id."""
    db = _seed(tmp_path, campaign="c:" + "x" * 100)
    launched: list[list[str]] = []
    _engine(db, tmp_path, launched=launched)._decide()
    ids = _dispatch_ids(launched)
    assert len(ids) == 1 and DISPATCH_RE.fullmatch(ids[0]), ids


def test_r8_a_failed_decision_launch_is_tried_again(tmp_path: Path) -> None:
    """A launch that raises or exits non-zero does not mark the event as decided."""
    db = _seed(tmp_path)
    tries: list[int] = []

    def launch(argv: list[str]) -> int:
        tries.append(1)
        if len(tries) == 1:
            raise OSError("pwsh is not there")
        return 1 if len(tries) == 2 else 0

    engine = _engine(db, tmp_path, launch=launch)
    for _ in range(4):
        engine._decide()
    assert len(tries) == 3


# --- R3: an interrupted admission -------------------------------------------------------------


def test_r3_an_interrupted_admission_is_not_started_and_a_replay_completes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job with no capability does not start; the repeat of its key issues it."""
    db = _seed(tmp_path)
    _patch_repo(monkeypatch)
    issue = st.cap_issue

    def interrupted(*a: Any, **kw: Any) -> str:
        raise st.cs.StoreBusy("fixture interruption")

    monkeypatch.setattr(st, "cap_issue", interrupted)
    with pytest.raises(st.cs.StoreBusy):
        _job_start(db, tmp_path, "j1")
    backend = ob.FakeBackend()
    engine = _engine(db, tmp_path, backend=backend)
    engine._start_jobs()
    assert backend.runs == {}
    assert _job_state(db, "j1") == "starting"
    monkeypatch.setattr(st, "cap_issue", issue)
    assert _job_start(db, tmp_path, "j1") == "start_admitted j1"
    assert _cap_state(db, "j1") == "issued"
    engine._start_jobs()
    assert _job_state(db, "j1") == "running"


def test_r3_an_admission_with_no_capability_ends_after_the_start_grace(
    tmp_path: Path,
) -> None:
    """After the start grace, a job with no capability ends and is not started."""
    db = _seed(tmp_path)
    _manifest(db, "j1")
    backend = ob.FakeBackend()
    _engine(db, tmp_path, backend=backend, seconds=61)._start_jobs()
    assert backend.runs == {}
    assert _job_state(db, "j1") == "ended"


def test_r3_the_job_start_verb_repeat_completes_the_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``orch.py job-start`` with a stored admission key completes the admission."""
    db = _seed(tmp_path)
    _patch_repo(monkeypatch)
    _admit(db, "j1")
    monkeypatch.setattr(ot, "quota_owner", lambda repo, store: lambda kind: None)
    monkeypatch.setattr(ot, "grant_owner", lambda repo: lambda plan: None)
    args = SimpleNamespace(
        db=str(db),
        repo=str(tmp_path),
        campaign="camp",
        session="S1",
        kind="exec",
        key="j1",
        plan="docs/execution/plans/fx",
        base="a" * 40,
        claims=json.dumps([CLAIM]),
        inputs="[]",
        rev="0" * 64,
    )
    assert ot._v_job_start(args) == 0
    assert _cap_state(db, "j1") == "issued"
    assert _value(db, "SELECT manifest_sha256 FROM jobs WHERE op = 'j1'") is not None


# --- R4: the recovery of a run of an earlier engine ---------------------------------------------


def _subscription(tmp_path: Path) -> ob.SubscriptionP:
    return ob.SubscriptionP(
        tmp_path, tmp_path / "state.db", runs_dir=tmp_path / "runs", env={}
    )


def test_r4_a_restarted_backend_reads_the_dispatcher_exit(tmp_path: Path) -> None:
    """The ``status.json`` exit of an ended run is the exit of poll and collect."""
    folder = tmp_path / "runs" / "o-fixture"
    folder.mkdir(parents=True)
    (folder / "status.json").write_text(
        json.dumps({"exit_code": 0, "child_exit_code": 0, "timed_out": False}),
        encoding="utf-8",
    )
    (folder / "stream.jsonl").write_text("", encoding="utf-8")
    backend = _subscription(tmp_path)
    ref = ob.RunRef("o-fixture")
    state = backend.poll(ref)
    assert (state.alive, state.exit) == (False, 0)
    assert backend.collect(ref).exit == 0


def _pid_file(tmp_path: Path, run_id: str, created: str, boot: str) -> None:
    folder = tmp_path / "runs"
    folder.mkdir(parents=True, exist_ok=True)
    body = {
        "run_id": run_id,
        "pid": os.getpid(),
        "clone": str(tmp_path),
        "created": created,
        "boot": boot,
    }
    (folder / f"{run_id}.pid").write_text(json.dumps(body), encoding="utf-8")


def test_r4_a_pid_of_another_process_is_not_the_run(tmp_path: Path) -> None:
    """A pid file whose start time is not the start time of the live pid is not used."""
    _pid_file(tmp_path, "o-other", "1.000", "%.0f" % psutil.boot_time())
    backend = _subscription(tmp_path)
    assert backend.poll(ob.RunRef("o-other")).alive is False
    assert (
        backend._pid(ob.RunRef("o-other"), backend._live_of(ob.RunRef("o-other")))
        is None
    )


def test_r4_a_pid_with_its_start_time_is_the_run(tmp_path: Path) -> None:
    """A pid file with the start and boot time of the live pid gives a live run."""
    created = "%.3f" % psutil.Process(os.getpid()).create_time()
    _pid_file(tmp_path, "o-same", created, "%.0f" % psutil.boot_time())
    assert _subscription(tmp_path).poll(ob.RunRef("o-same")).alive is True


def _launched(db: Path, backend: ob.FakeBackend) -> None:
    _manifest(db, "j1")
    _cap(db, "j1")
    st.job_launch(_call(db, "launch"), job="j1", run_id=ot.run_id_of("j1"))
    backend.start({"run_id": ot.run_id_of("j1")})


def test_r4_a_starting_run_with_a_revoked_capability_is_stopped(tmp_path: Path) -> None:
    """A live run of a ``starting`` job with a revoked capability is stopped and ended."""
    db = _seed(tmp_path)
    backend = ob.FakeBackend()
    _launched(db, backend)
    st.cap_revoke(_call(db, "revoke"), cap_id="cap-j1")
    engine = _engine(db, tmp_path, backend=backend)
    engine.reconcile()
    engine.collect()
    assert backend.poll(ob.RunRef(ot.run_id_of("j1"))).alive is False
    assert _job_state(db, "j1") == "ended"


def test_r4_a_live_starting_run_becomes_running(tmp_path: Path) -> None:
    """A live run of a ``starting`` job (a fault before ``job-running``) becomes ``running``."""
    db = _seed(tmp_path)
    backend = ob.FakeBackend()
    _launched(db, backend)
    engine = _engine(db, tmp_path, backend=backend)
    engine.reconcile()
    engine.collect()
    assert _job_state(db, "j1") == "running"


# --- R5: the capability after a commit that did not move the ref --------------------------------


def _runner(
    calls: list[str], fail: dict[str, list[tuple[int, str]]]
) -> Callable[[str, Any], tuple[int, str]]:
    def run(stage: str, ctx: Any) -> tuple[int, str]:
        calls.append(stage)
        queued = fail.get(stage)
        if queued:
            return queued.pop(0)
        return 0, "ok"

    return run


def _landable(tmp_path: Path) -> Path:
    db = _seed(tmp_path)
    _manifest(db, "j1")
    _cap(db, "j1")
    return db


def test_r5_a_stale_parent_keeps_the_capability_and_a_retry_lands(
    tmp_path: Path,
) -> None:
    """``parent_moved`` gives the capability back; the retry lands; a third use is refused."""
    db = _landable(tmp_path)
    calls: list[str] = []
    lander = _lander(db, tmp_path, _runner(calls, {"commit": [(1, "parent_moved")]}))
    assert _land(lander, "land1") == "land_bad:stale_parent"
    assert _cap_state(db, "j1") == "issued"
    assert _land(lander, "land1") == "land_done"
    assert _cap_state(db, "j1") == "consumed"
    assert _land(lander, "land1.again") == "cap_refused:consumed"


def test_r5_another_commit_failure_keeps_the_capability_consumed(
    tmp_path: Path,
) -> None:
    """A commit failure that is not ``parent_moved`` does not give the capability back."""
    db = _landable(tmp_path)
    calls: list[str] = []
    lander = _lander(db, tmp_path, _runner(calls, {"commit": [(1, "hook_refused")]}))
    assert _land(lander, "land1") == "land_bad:commit"
    assert _cap_state(db, "j1") == "consumed"
    assert _land(lander, "land2") == "cap_refused:consumed"


def test_r5_a_capture_failure_resumes_without_a_second_commit(tmp_path: Path) -> None:
    """After the commit, a capture failure is resumed by the next land with no new commit."""
    db = _landable(tmp_path)
    calls: list[str] = []
    lander = _lander(db, tmp_path, _runner(calls, {"capture": [(1, "disk_full")]}))
    assert _land(lander, "land1") == "land_recover:capture"
    assert _land(lander, "land2") == "land_done"
    assert calls.count("commit") == 1
    assert _land(lander, "land3") == "cap_refused:consumed"


# --- R6: the result paths of the check stage ----------------------------------------------------


def test_r6_a_result_with_an_undeclared_path_is_refused(tmp_path: Path) -> None:
    """A check result with a path that the land did not declare is refused before consume."""
    db = _landable(tmp_path)
    calls: list[str] = []

    def runner(stage: str, ctx: Any) -> tuple[int, str]:
        calls.append(stage)
        return 0, json.dumps({"result_paths": [CLAIM, "AGENTS.md"]})

    assert _land(_lander(db, tmp_path, runner), "land1") == "land_bad:paths_mismatch"
    assert "commit" not in calls
    assert _cap_state(db, "j1") == "issued"


def test_r6_a_result_with_the_declared_paths_lands(tmp_path: Path) -> None:
    """A check result whose paths are the declared paths lands."""
    db = _landable(tmp_path)

    def runner(stage: str, ctx: Any) -> tuple[int, str]:
        return 0, json.dumps({"result_paths": [CLAIM]})

    assert _land(_lander(db, tmp_path, runner), "land1") == "land_done"


# --- R7: the job kind and the recovery boundary of the retry count ------------------------------


def test_r7_a_job_kind_outside_the_kinds_is_refused(tmp_path: Path) -> None:
    """``job-admit`` takes only ``plan``, ``exec`` and ``refresh``."""
    db = _seed(tmp_path)
    with pytest.raises(st.StoreBad, match="store_bad:kind"):
        _admit(db, "j1", kind="exec2")


def test_r7_the_recovery_move_starts_the_retry_count_again(tmp_path: Path) -> None:
    """After a park and the human recovery move, the next job is attempt 1."""
    db = _seed(tmp_path)
    for key in ("j1", "j2"):
        _admit(db, key)
        st.job_end(_call(db, key + ".end"), job=key, exit_code=1)
    st.session_move(
        _call(db, "park"),
        campaign="camp",
        session="S1",
        frm="executing",
        to="parked_human",
    )
    st.session_move(
        _call(db, "resume"),
        campaign="camp",
        session="S1",
        frm="parked_human",
        to="executing",
    )
    _admit(db, "j3")
    assert _value(db, "SELECT attempt FROM jobs WHERE op = 'j3'") == 1


# --- R9: the capability issue checks the scope and the operations -------------------------------


@pytest.mark.parametrize(
    "scope",
    [
        "tools/../AGENTS.md",
        "/abs/a.py",
        "C:/a.py",
        "tools\\a.py",
        "./a.py",
        "a//b.py",
        "",
    ],
)
def test_r9_cap_issue_refuses_a_bad_scope_entry(tmp_path: Path, scope: str) -> None:
    """A parent, absolute, drive, back-slash, dot or empty scope entry is refused."""
    db = _seed(tmp_path)
    _admit(db, "j1")
    with pytest.raises(st.StoreBad, match="store_bad:scope"):
        st.cap_issue(_call(db, "bad"), cap=_capability("bad", "j1", scope=(scope,)))
    assert _row(db, "SELECT 1 FROM job_capabilities WHERE id = 'bad'") is None


def test_r9_cap_issue_refuses_an_operation_outside_land_and_note(
    tmp_path: Path,
) -> None:
    """An operation that is not ``land`` or ``note`` is refused."""
    db = _seed(tmp_path)
    _admit(db, "j1")
    with pytest.raises(st.StoreBad, match="store_bad:ops"):
        st.cap_issue(_call(db, "bad"), cap=_capability("bad", "j1", ops=("push",)))


def test_r9_cap_issue_takes_a_file_and_a_folder_scope(tmp_path: Path) -> None:
    """The scope of the live probe and a folder claim are issued."""
    db = _seed(tmp_path)
    _admit(db, "j1")
    scope = ("live-probe.txt", "tools/")
    said = st.cap_issue(_call(db, "good"), cap=_capability("good", "j1", scope=scope))
    assert said == "cap_issued good"


# --- R10: an interrupted refresh ----------------------------------------------------------------


def test_r10_an_interrupted_refresh_does_not_start_the_old_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refresh cut after its move is completed; the old job is ended and not started."""
    db = _landable(tmp_path)
    _sql(db, "UPDATE campaign_sessions SET state = 'plan_approved'")
    monkeypatch.setattr(ot, "_git", lambda *a: "d" * 40)
    monkeypatch.setattr(ot, "_blob", lambda *a: "changed")
    monkeypatch.setattr(ot, "_git_bytes", lambda *a: TASK)
    end = st.job_end

    def interrupted(*a: Any, **kw: Any) -> str:
        raise st.cs.StoreBusy("fixture refresh interruption")

    monkeypatch.setattr(st, "job_end", interrupted)
    with pytest.raises(st.cs.StoreBusy):
        ot.refresh_check(db, tmp_path, "j1", now=at(0))
    assert _session_state(db) == "refresh"
    monkeypatch.setattr(st, "job_end", end)
    backend = ob.FakeBackend()
    _engine(db, tmp_path, backend=backend)._start_jobs()
    assert ot.run_id_of("j1") not in backend.runs
    assert _job_state(db, "j1") == "ended"
    refreshed = ot.read_manifest(db, "j1.refresh")
    assert refreshed is not None and refreshed.base == "d" * 40
    assert refreshed.kind == "refresh"


# --- R11: a campaign with an active job is not closed -------------------------------------------


def test_r11_campaign_close_refuses_a_campaign_with_an_active_job(
    tmp_path: Path,
) -> None:
    """``campaign-stop`` with a running job gives ``close_refused:active_jobs``."""
    db = _landable(tmp_path)
    st.job_launch(_call(db, "launch"), job="j1", run_id=ot.run_id_of("j1"))
    st.job_running(_call(db, "running"), job="j1", run_id=ot.run_id_of("j1"))
    with pytest.raises(st.StoreBad, match="close_refused:active_jobs"):
        st.campaign_close(_call(db, "close"), campaign="camp")
    assert _value(db, "SELECT state FROM campaigns WHERE id = 'camp'") == "open"


# --- R13: a session that started planning keeps its slot ----------------------------------------


def _one_slot(tmp_path: Path) -> Path:
    db = _seed(tmp_path, workers=1)
    _sql(db, "UPDATE campaign_sessions SET state = 'planning'")
    _sql(
        db,
        "INSERT INTO campaign_sessions (campaign, session, state, kind)"
        " VALUES ('camp', 'S2', 'queued', 'planned')",
    )
    st.job_admit(
        _call(db, "plan1"), campaign="camp", session="S1", kind="plan", claims=[]
    )
    st.job_end(_call(db, "plan1.end"), job="plan1", exit_code=0)
    return db


def test_r13_a_queued_session_does_not_take_the_slot_of_a_planning_session(
    tmp_path: Path,
) -> None:
    """With one slot and S1 in ``planning``, a job of the queued S2 is refused."""
    db = _one_slot(tmp_path)
    with pytest.raises(st.StoreBad, match="admit_refused:capacity"):
        st.job_admit(
            _call(db, "plan2"), campaign="camp", session="S2", kind="plan", claims=[]
        )


def test_r13_the_planning_session_still_admits_its_next_job(tmp_path: Path) -> None:
    """The session that holds the slot admits its next job."""
    db = _one_slot(tmp_path)
    st.job_admit(
        _call(db, "plan3"), campaign="camp", session="S1", kind="plan", claims=[]
    )
    assert _job_state(db, "plan3") == "starting"
