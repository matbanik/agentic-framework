"""MEU-869 (PE2): a finalize packet built before its ``reserve`` is refused by name.

KI FINALIZE-RESERVE-AFTER-PACKET-STORE-SEQ: ``reserve`` raises the ``store_seq`` of the
plan's ``task.md``, so a packet built before the reserve holds the old value. Today the
closeout validator reports only "the blob of task.md differs from the tree file", and
``final --produce`` runs the validators and records ``validators_failed``.

* AC-1: the ``commit_manifest`` stage names ``packet_before_reserve``, both ``store_seq``
  values and the reservation; the adapter reads the act-keyed ``plan_report`` map.
* AC-2: ``final --produce`` refuses the packet as ``binding`` before any validator runs,
  and writes no receipt and no failure record.
* AC-3: the pure helper ``run_parameters.packet_before_reserve``.

The framework validator raises ``Refuse``. Do not skip, only, or early-return (G36).
"""

from __future__ import annotations

import base64
import importlib
import json
from argparse import Namespace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tools.tests.run_parameters_fixtures import build_fixture as bf
from tools.tests.test_validate_closeout_stages import (
    ROOT,
    _closeout_files,
    _complete,
    _frontmatter,
    _split,
)

SLUG = "2026-11-05-pe2-fixture"
TASK_REL = f"docs/execution/plans/{SLUG}/task.md"
OTHER_REL = "docs/other.md"
BODY = "\n# Task\n\n| # | Task | Status |\n|---|---|---|\n| H2-6 | finalize | [x] |\n"
TS = "2026-11-09T00:00:00Z"
# The decorator alias keeps the port's address check off the decorator lines.


def _rp() -> ModuleType:
    return importlib.import_module("tools.run_parameters")


def _vca() -> ModuleType:
    return importlib.import_module("tools.validate_closeout_artifacts")


def _task(seq: object, body: str = BODY) -> bytes:
    """A closed ``task.md`` whose frontmatter holds ``store_seq: seq`` (None: no key)."""
    meta: dict[str, Any] = {"status": "complete", "stop_gate": "released:done"}
    if seq is not None:
        meta["store_seq"] = seq
    return _frontmatter(meta, body)


def _reservation(op: str, seq: object) -> dict[str, Any]:
    return {"op_id": op, "state": "reserved", "ts": TS, "seq": seq}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# -- AC-3: the pure helper ------------------------------------------------------------------


def test_f2p_ac3_lists_every_later_reservation_in_seq_order() -> None:
    consumed = {
        "finalize": _reservation("op-final", 31),
        "exec_start": _reservation("op-start", 5),
        "exec_commit": _reservation("op-exec", 30),
    }
    result = _rp().packet_before_reserve(_task(29), _task(31), consumed)
    assert result == {
        "packet_seq": 29,
        "tree_seq": 31,
        "reservations": [
            {"act": "exec_commit", "op_id": "op-exec", "seq": 30},
            {"act": "finalize", "op_id": "op-final", "seq": 31},
        ],
    }


@pytest.mark.parametrize(
    ("blob", "tree", "consumed"),
    [
        pytest.param(
            b"# Task\n", _task(30), {"finalize": _reservation("f", 30)}, id="no-fm-blob"
        ),
        pytest.param(
            _task(29), b"# Task\n", {"finalize": _reservation("f", 30)}, id="no-fm-tree"
        ),
        pytest.param(
            _task(None),
            _task(30),
            {"finalize": _reservation("f", 30)},
            id="blob-no-seq",
        ),
        pytest.param(
            _task(29),
            _task(None),
            {"finalize": _reservation("f", 30)},
            id="tree-no-seq",
        ),
        pytest.param(
            _task("29"),
            _task(30),
            {"finalize": _reservation("f", 30)},
            id="blob-str-seq",
        ),
        pytest.param(
            _task(29),
            _task("30"),
            {"finalize": _reservation("f", 30)},
            id="tree-str-seq",
        ),
        pytest.param(
            _task(30), _task(30), {"finalize": _reservation("f", 30)}, id="equal"
        ),
        pytest.param(
            _task(31), _task(30), {"finalize": _reservation("f", 30)}, id="packet-newer"
        ),
        pytest.param(
            _task(29), _task(30), [_reservation("f", 30)], id="consumed-not-mapping"
        ),
        pytest.param(_task(29), _task(30), None, id="consumed-none"),
        pytest.param(
            _task(29),
            _task(30),
            {"exec_start": _reservation("s", 5), "exec_commit": _reservation("e", 29)},
            id="no-later-reservation",
        ),
        pytest.param(
            _task(29),
            _task(30),
            {"finalize": _reservation("f", "30")},
            id="str-res-seq",
        ),
        pytest.param(
            _task(29), _task(30), {"finalize": "reserved"}, id="entry-not-map"
        ),
        pytest.param(
            b"---\nstore_seq: [\n---\n",
            _task(30),
            {"finalize": _reservation("f", 30)},
            id="malformed-yaml",
        ),
        pytest.param(
            b"\xff\xfe\x00",
            _task(30),
            {"finalize": _reservation("f", 30)},
            id="not-utf8",
        ),
    ],
)
def test_f2p_ac3_returns_none_and_never_raises(
    blob: bytes, tree: bytes, consumed: object
) -> None:
    assert _rp().packet_before_reserve(blob, tree, consumed) is None


# -- AC-1: the closeout validator's commit_manifest stage -----------------------------------


def _stage_run(
    tmp_path: Path,
    packet_task: bytes,
    tree_task: bytes,
    *,
    other: tuple[bytes, bytes] | None = None,
) -> Any:
    """A readiness ``_StageRun`` over a temporary repository and one packet file."""
    vca = _vca()
    repo = tmp_path / "repo"
    task = repo / TASK_REL
    task.parent.mkdir(parents=True)
    task.write_bytes(tree_task)
    plan = task.parent / "implementation-plan.md"
    plan.write_text("---\nstatus: complete\n---\n# Plan\n", encoding="utf-8")
    entries: list[dict[str, str]] = [{"path": TASK_REL, "data": _b64(packet_task)}]
    if other is not None:
        (repo / OTHER_REL).write_bytes(other[1])
        entries.append({"path": OTHER_REL, "data": _b64(other[0])})
    manifest = tmp_path / "packet.json"
    manifest.write_text(
        json.dumps({"schema": "commit-packet/1", "plan": SLUG, "entries": entries}),
        encoding="utf-8",
    )
    args = Namespace(
        commit_manifest=manifest, task=task, plan=plan, repo=repo, plan_slug=SLUG
    )
    return vca._StageRun(
        args=args,
        stage="readiness",
        for_produce=False,
        handoffs=[],
        legacy=False,
        commit_exec=True,
        inspected={
            "grant": "verified",
            "consumed": {"finalize": _reservation("pe-final", 30)},
            "ops": [],
        },
    )


def test_f2p_ac1_stage_names_packet_before_reserve(tmp_path: Path) -> None:
    vca = _vca()
    run = _stage_run(tmp_path, _task(29), _task(30))
    with pytest.raises(vca.Refuse) as caught:
        vca._stage_commit_manifest(run)
    message = str(caught.value)
    for token in (
        "packet_before_reserve",
        TASK_REL,
        "store_seq 29",
        "the tree holds 30",
        "reserve finalize",
        "op pe-final",
        "seq 30",
        "TASK-TEMPLATE.md H2-6",
    ):
        assert token in message, (token, message)


@pytest.mark.parametrize(
    ("packet_task", "tree_task", "other", "want"),
    [
        pytest.param(
            _task(30),
            _task(30),
            (b"old\n", b"new\n"),
            f"the blob of {OTHER_REL} differs from the tree file",
            id="other-file-differs",
        ),
        pytest.param(
            _task(30, BODY + "| COMMIT | commit | [x] |\n"),
            _task(30),
            None,
            f"the blob of {TASK_REL} differs from the tree file",
            id="task-body-differs-same-seq",
        ),
        pytest.param(_task(30), _task(30), None, None, id="equal-blobs-pass"),
    ],
)
def test_p2p_ac1_other_differences_keep_the_generic_message(
    tmp_path: Path,
    packet_task: bytes,
    tree_task: bytes,
    other: tuple[bytes, bytes] | None,
    want: str | None,
) -> None:
    vca = _vca()
    run = _stage_run(tmp_path, packet_task, tree_task, other=other)
    if want is None:
        assert vca._stage_commit_manifest(run) is None
        return
    with pytest.raises(vca.Refuse) as caught:
        vca._stage_commit_manifest(run)
    assert want in str(caught.value)
    assert "packet_before_reserve" not in str(caught.value)


# -- AC-2: final --produce refuses before the audit -----------------------------------------


class _Reached(Exception):
    """Raised by the validator recorder: the run reached ``run_stage_validators``."""


def _reserved_fixture(tmp_path: Path) -> bf.Fixture:
    """A ``commit_exec`` run with ``exec_commit`` and then ``finalize`` reserved, closed."""
    fx = bf.build(tmp_path / "fx", ROOT)
    code, out = fx.run("init", "--plan", fx.plan)
    assert (code, out.get("result")) == (0, "initialized"), out
    for flag in ("--pending", "--plan"):
        code, out = fx.run("bind", flag, fx.plan, "--session", fx.session)
        assert code == 0, out
    for act, op in (("exec_commit", "op-exec"), ("finalize", "op-final")):
        code, out = fx.run("reserve", act, "--plan", fx.plan, "--op", op)
        assert code == 0, out
    _complete(fx)
    _closeout_files(fx)
    return fx


def _seqs(fx: bf.Fixture) -> tuple[dict[str, Any], int, int]:
    """The plan's act-keyed ``consumed`` map, the exec_commit seq and the tree seq."""
    with bf.patched_environ(fx.env()):
        consumed = _rp().plan_report(fx.repo, fx.plan)["consumed"]
    exec_seq = int(consumed["exec_commit"]["seq"])
    tree_seq = _split(fx.task_path())[0]["store_seq"]
    assert tree_seq == consumed["finalize"]["seq"] > exec_seq, (consumed, tree_seq)
    return consumed, exec_seq, tree_seq


def _old_blob(fx: bf.Fixture, seq: int) -> bytes:
    meta, body = _split(fx.task_path())
    meta["store_seq"] = seq
    return _frontmatter(meta, body)


def _patch_ops(
    fx: bf.Fixture, monkeypatch: pytest.MonkeyPatch, blob: bytes | None
) -> list[str]:
    """Stub the plan's ops (one reconciled finalize op holding ``blob``) and the validators."""
    rp = _rp()
    rel = fx.task_path().relative_to(fx.repo).as_posix()
    assert rel == f"docs/execution/plans/{fx.plan}/task.md", rel
    ops: list[dict[str, Any]] = []
    if blob is not None:
        ops.append(
            {
                "op": "op-final",
                "run_id": "run-1",
                "act": "finalize",
                "phase": "reconciled",
                "commit": "0" * 40,
                "parent": "1" * 40,
                "ts": TS,
                "packet": {
                    "schema": "commit-packet/1",
                    "plan": fx.plan,
                    "entries": [{"path": rel, "data": _b64(blob)}],
                },
            }
        )
    monkeypatch.setattr(rp, "_plan_ops", lambda _repo, _plan: ops)
    calls: list[str] = []

    def record(*_a: Any, **_k: Any) -> dict[str, Any]:
        calls.append("run_stage_validators")
        raise _Reached

    monkeypatch.setattr(rp, "run_stage_validators", record, raising=False)
    return calls


def _produce(fx: bf.Fixture) -> None:
    rp = _rp()
    with bf.patched_environ(fx.env()):
        rp._produce(rp._open_repo(fx.repo), fx.plan)


def _final_files(fx: bf.Fixture) -> list[Path]:
    folder = fx.store / "final" / fx.plan
    return (
        sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []
    )


def test_f2p_ac1_plan_report_map_is_act_keyed(tmp_path: Path) -> None:
    """Adapter contract (review R1-F1): ``plan_report`` gives the act map, no plan level."""
    fx = _reserved_fixture(tmp_path)
    consumed, exec_seq, tree_seq = _seqs(fx)
    assert "finalize" in consumed and fx.plan not in consumed, consumed
    result = _rp().packet_before_reserve(
        _old_blob(fx, exec_seq), fx.task_path().read_bytes(), consumed
    )
    assert result is not None, consumed
    assert (result["packet_seq"], result["tree_seq"]) == (exec_seq, tree_seq)
    assert [r["act"] for r in result["reservations"]] == ["finalize"]


def test_f2p_ac2_produce_refuses_before_any_validator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rp = _rp()
    fx = _reserved_fixture(tmp_path)
    _, exec_seq, tree_seq = _seqs(fx)
    calls = _patch_ops(fx, monkeypatch, _old_blob(fx, exec_seq))
    with pytest.raises(rp.Refusal) as caught:
        _produce(fx)
    assert caught.value.reason == "binding", caught.value
    rel = f"docs/execution/plans/{fx.plan}/task.md"
    assert caught.value.detail == (
        f"packet_before_reserve:{rel}:{exec_seq}<{tree_seq}:finalize"
    ), caught.value.detail
    assert calls == []
    assert _final_files(fx) == []


def test_p2p_ac2_current_packet_reaches_the_validators_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _reserved_fixture(tmp_path)
    _seqs(fx)
    calls = _patch_ops(fx, monkeypatch, fx.task_path().read_bytes())
    with pytest.raises(_Reached):
        _produce(fx)
    assert calls == ["run_stage_validators"]


def test_p2p_ac2_no_publishing_op_still_refuses_no_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rp = _rp()
    fx = _reserved_fixture(tmp_path)
    calls = _patch_ops(fx, monkeypatch, None)
    with pytest.raises(rp.Refusal) as caught:
        _produce(fx)
    assert (caught.value.reason, caught.value.detail) == ("binding", "no_publication")
    assert calls == []
