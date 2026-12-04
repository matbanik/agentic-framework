"""MEU-931 the lander and the job capability (plan 2026-11-05-ao4-engine-tick-workflow).

AC-931.4 (``LANDER``, ``LAND_REVIEWS``) and the capability refusals of ``CAPABILITY`` on a scratch
repository. Row 931-R writes these tests before ``tools/orch_tick.py`` and schema step 13 exist,
so they fail first (RED); each test reaches the new symbols inside its body (G19, G36).

The lander takes an injected stage runner, an injected review reader and an injected scope
reader. The fake stage runner plays the AG6 stages on the scratch repository: its ``commit``
stage moves ``main`` with the expected old sha, and refuses ``commit:parent_moved`` when
``main`` moved after ``prepare``, as ``tools/commit_batch.py`` does. No test runs a real gate,
a real review or a real commit route.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tools.tests.run_parameters_fixtures import build_fixture as bf
from test_orch_store import (
    FX1,
    FX2,
    _build,
    _done,
    _new_db,
    _one,
    _open,
    _refused,
    _store,
)
from test_credits_state import ROOT, at
from tools import credits_state as cs

pytestmark = [pytest.mark.integration, pytest.mark.timeout(600)]

TICK_TOOL = ROOT / "tools" / "orch_tick.py"
PLAN_SHA = "a" * 64
OTHER_PLAN_SHA = "b" * 64
CLAIM = "tools/a.py"
STAGES_RUN = ("check", "prepare", "gate", "commit", "capture", "cleanup")


def _ot() -> ModuleType:
    """The engine module (schema step 13 first)."""
    assert 13 in cs.SCHEMA_STEPS, "credits_state.py has no schema step 13"
    assert TICK_TOOL.is_file(), "tools/orch_tick.py is absent"
    return importlib.import_module("tools.orch_tick")


def _main_sha(repo: Path) -> str:
    return bf.git(repo, "rev-parse", "refs/heads/main")


def _cap_state(db: Path, cap: str) -> str:
    return str(
        _one(db, "SELECT state FROM job_capabilities WHERE id = ?", cap)["state"]
    )


def _issue(
    db: Path,
    cap: str,
    job: str,
    *,
    base: str,
    scope: list[str],
    ops: tuple[str, ...] = ("land", "note"),
    expires: int = 7200,
) -> None:
    args = (
        "--id",
        cap,
        "--job",
        job,
        "--issuer",
        "orch_tick.job_start",
        "--base",
        base,
        "--plan-sha256",
        PLAN_SHA,
        "--policy-digest",
        "sha256:" + "c" * 64,
        "--authority-ref",
        "dddddddd-0000-4000-8000-000000000004/eeeeeeee-0000-4000-8000-000000000005/sha256:"
        + "e" * 64,
        "--scope",
        json.dumps(scope),
        "--ops",
        json.dumps(list(ops)),
        "--expires-at",
        at(expires),
    )
    said = _done(db, "cap-issue", *args, op=cap)
    assert f"cap_issued {cap}" in said.lines, said


class World:
    """A scratch repository, a store with two executing sessions, a job and a capability each."""

    def __init__(self, tmp_path: Path) -> None:
        _ot()
        self.fx = _build(tmp_path)
        self.repo = self.fx.repo
        self.db = _new_db(tmp_path)
        _open(self.fx, self.db, "camp-1")
        _done(self.db, "session-add", *FX1, "--kind", "planned", op="add-1")
        _done(self.db, "session-add", *FX2, "--kind", "planned", op="add-2")
        for session in ("FX1", "FX2"):
            _done(
                self.db,
                "session-move",
                "--campaign",
                "camp-1",
                "--session",
                session,
                "--from",
                "pending",
                "--to",
                "queued",
                op=f"q-{session}",
            )
        self.base = _main_sha(self.repo)
        claims = json.dumps([CLAIM])
        _done(
            self.db, "job-admit", *FX1, "--kind", "plan", "--claims", claims, op="j-1"
        )
        other = json.dumps(["docs/b.md"])
        _done(self.db, "job-admit", *FX2, "--kind", "plan", "--claims", other, op="j-2")
        _issue(self.db, "c-1", "j-1", base=self.base, scope=[CLAIM])
        _issue(self.db, "c-2", "j-2", base=self.base, scope=["docs/b.md"])
        self.calls: list[str] = []
        self.hooks: dict[str, Callable[[], None]] = {}
        self.review_map: dict[str, dict[str, Any]] = {
            "FX1": {"worker": {"key": "w-1"}},
            "FX2": {"worker": {"key": "w-2"}},
        }
        self.scope_map: dict[str, list[str]] = {}
        self.prepared: str | None = None
        self.landed: str | None = None

    def runner(self, stage: str, ctx: Mapping[str, Any]) -> tuple[int, str]:
        """The fake AG6 stages."""
        self.calls.append(f"{ctx['session']}:{stage}")
        hook = self.hooks.get(stage)
        if hook is not None:
            hook()
        if stage == "prepare":
            self.prepared = _main_sha(self.repo)
            return 0, "land_prepared"
        if stage == "commit":
            if _main_sha(self.repo) != self.prepared:
                return 1, "land_bad:commit:parent_moved"
            self.fx.write_text("landed.txt", f"{ctx['session']}\n")
            bf.git(self.repo, "add", "landed.txt")
            tree = bf.git(self.repo, "write-tree")
            new = bf.git(
                self.repo, "commit-tree", tree, "-p", str(self.prepared), "-m", "land"
            )
            bf.git(self.repo, "update-ref", "refs/heads/main", new, str(self.prepared))
            self.landed = new
            return 0, f"land_done {ctx['session']} commit={new}"
        return 0, f"{stage}_ok"

    def reviews(self, session: str) -> dict[str, Any]:
        return dict(self.review_map.get(session, {}))

    def scope(self, run: str) -> list[str]:
        return list(self.scope_map.get(run, []))

    def lander(self) -> Any:
        return _ot().Lander(
            self.repo,
            self.db,
            runner=self.runner,
            reviews=self.reviews,
            scope=self.scope,
            lock_wait_s=0.0,
        )

    def land(self, lander: Any, session: str = "FX1", **over: Any) -> str:
        n = "1" if session == "FX1" else "2"
        args: dict[str, Any] = {
            "campaign": "camp-1",
            "session": session,
            "job": f"j-{n}",
            "cap": f"c-{n}",
            "plan_sha256": PLAN_SHA,
            "paths": [CLAIM] if session == "FX1" else ["docs/b.md"],
            "run": f"run-{n}",
            "op": f"land-{n}",
            "now": at(60),
        }
        args.update(over)
        return str(lander.land(**args))


# --- AC-931.4: one land at a time, the ref moves only through the commit stage ---------------


def test_ac931_4_one_land_runs_all_stages_in_order(tmp_path: Path) -> None:
    """An empty scope with the worker review lands; the stages run in the ``LANDER`` order."""
    w = World(tmp_path)
    before = _main_sha(w.repo)
    assert w.land(w.lander()) == "land_done"
    assert w.calls == [f"FX1:{stage}" for stage in STAGES_RUN]
    assert _main_sha(w.repo) == w.landed
    assert _main_sha(w.repo) != before
    assert _cap_state(w.db, "c-1") == "consumed"


def test_ac931_4_a_second_land_while_one_runs_gives_land_busy(tmp_path: Path) -> None:
    """Two land requests give one land and one ``land_busy``; the busy one consumes nothing."""
    w = World(tmp_path)
    lander = w.lander()
    second: list[str] = []

    def nested() -> None:
        second.append(w.land(w.lander(), "FX2"))

    w.hooks["check"] = nested
    assert w.land(lander) == "land_done"
    assert second == ["land_busy"]
    assert not [call for call in w.calls if call.startswith("FX2:")]
    assert _cap_state(w.db, "c-2") == "issued"
    w.hooks.clear()
    assert w.land(lander, "FX2") == "land_done"


def test_ac931_4_a_moved_main_gives_stale_parent_and_no_ref_move(
    tmp_path: Path,
) -> None:
    """``main`` moves after ``prepare``: the AG6 commit stage refuses and the ref stays."""
    w = World(tmp_path)
    moved: list[str] = []

    def move_main() -> None:
        w.fx.write_text("other.txt", "other land\n")
        bf.git(w.repo, "add", "other.txt")
        bf.git(w.repo, "commit", "-q", "-m", "another land")
        moved.append(_main_sha(w.repo))

    w.hooks["gate"] = move_main
    assert w.land(w.lander()) == "land_bad:stale_parent"
    assert _main_sha(w.repo) == moved[0]
    assert w.landed is None
    assert "FX1:capture" not in w.calls


def test_ac931_4_a_scope_with_no_integration_review_is_refused(tmp_path: Path) -> None:
    """A scope that is not empty, with no recorded integration review: no commit stage."""
    w = World(tmp_path)
    before = _main_sha(w.repo)
    w.scope_map["run-1"] = ["integration_review:required tools/a.py"]
    assert w.land(w.lander()) == "land_bad:integration_review"
    assert "FX1:commit" not in w.calls
    assert _main_sha(w.repo) == before


def test_ac931_4_the_scope_lands_with_both_reviews(tmp_path: Path) -> None:
    """With the integration review recorded, the same scope lands."""
    w = World(tmp_path)
    w.scope_map["run-1"] = ["integration_review:required tools/a.py"]
    w.review_map["FX1"]["integration"] = {"key": "i-1"}
    assert w.land(w.lander()) == "land_done"


def test_ac931_4_no_worker_review_is_refused(tmp_path: Path) -> None:
    """With no recorded worker review the lander refuses ``worker_review`` and moves no ref."""
    w = World(tmp_path)
    before = _main_sha(w.repo)
    w.review_map["FX1"] = {}
    assert w.land(w.lander()) == "land_bad:worker_review"
    assert "FX1:commit" not in w.calls
    assert _main_sha(w.repo) == before


def test_ac931_4_a_protected_path_is_refused_before_the_capability(
    tmp_path: Path,
) -> None:
    """A result that touches ``AGENTS.md`` gives ``protected_path`` and keeps the capability."""
    w = World(tmp_path)
    _issue(w.db, "c-3", "j-1", base=w.base, scope=["AGENTS.md"])
    out = w.land(w.lander(), cap="c-3", paths=["AGENTS.md"], op="land-3")
    assert out == "protected_path:AGENTS.md"
    assert _cap_state(w.db, "c-3") == "issued"
    assert w.calls == []


# --- CAPABILITY: the refusals of the store and of the lander --------------------------------


def _consume(w: World, cap: str = "c-1", **over: str) -> list[str]:
    args = {
        "id": cap,
        "job": "j-1",
        "plan-sha256": PLAN_SHA,
        "paths": json.dumps([CLAIM]),
        "operation": "land",
    }
    args.update(over)
    flat: list[str] = []
    for key, value in args.items():
        flat += [f"--{key}", value]
    return flat


def test_capability_consumes_once(tmp_path: Path) -> None:
    """The first consume prints ``cap_consumed``; a second consume is refused."""
    w = World(tmp_path)
    said = _done(w.db, "cap-consume", *_consume(w), op="use-1", now=60)
    assert "cap_consumed c-1" in said.lines
    _refused(
        w.db, "cap-consume", *_consume(w), op="use-2", expected="cap_refused:consumed"
    )


@pytest.mark.parametrize(
    ("case", "over", "expected"),
    [
        ("job", {"job": "j-2"}, "cap_refused:job"),
        ("plan", {"plan-sha256": OTHER_PLAN_SHA}, "cap_refused:plan"),
        ("scope", {"paths": json.dumps([CLAIM, "tools/b.py"])}, "cap_refused:scope"),
        ("ops", {"operation": "stop"}, "cap_refused:ops"),
    ],
)
def test_capability_refusals(
    tmp_path: Path, case: str, over: dict[str, str], expected: str
) -> None:
    """Another job, another plan, a path outside the scope or another operation is refused."""
    w = World(tmp_path)
    _refused(
        w.db, "cap-consume", *_consume(w, **over), op=f"use-{case}", expected=expected
    )
    assert _cap_state(w.db, "c-1") == "issued"


def test_capability_revoked_is_refused(tmp_path: Path) -> None:
    """A revoked capability is refused."""
    w = World(tmp_path)
    said = _done(w.db, "cap-revoke", "--id", "c-1", op="revoke-1")
    assert "cap_revoked c-1" in said.lines
    _refused(
        w.db, "cap-consume", *_consume(w), op="use-r", expected="cap_refused:revoked"
    )


def test_capability_expired_is_refused(tmp_path: Path) -> None:
    """A consume after the expiry is refused."""
    w = World(tmp_path)
    _issue(w.db, "c-short", "j-1", base=w.base, scope=[CLAIM], expires=30)
    args = _consume(w, "c-short")
    said = _store(w.db, "cap-consume", *args, op="use-e", now=31)
    assert said.code == 2, said
    assert "cap_refused:expired" in said.lines
    assert _cap_state(w.db, "c-short") == "issued"


def test_lander_gives_the_capability_refusal(tmp_path: Path) -> None:
    """A land with a path outside the scope gives ``cap_refused:scope`` and runs no stage."""
    w = World(tmp_path)
    out = w.land(w.lander(), paths=[CLAIM, "tools/b.py"])
    assert out == "cap_refused:scope"
    assert w.calls == []
    assert _cap_state(w.db, "c-1") == "issued"
