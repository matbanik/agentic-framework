"""The tick engine of a campaign (MEU-931, plan 2026-11-05-ao4-engine-tick-workflow).

One tick runs the steps of ``TICK_ORDER``: reconcile, quota, collect, land, render and wait.
The engine writes each store change through a verb of ``tools/orch_store.py``
(``STORE_ONLY``); it holds no SQL write text. It never decides which session runs next: on a
store event it starts one short decision session (``DECISION_SESSION``), and that session
acts only through the ``tools/orch.py`` engine verbs (``ENGINE_VERBS``).

The engine has no code path that publishes a commit, writes a review verdict or rules a tier
C decision (AC-27.C4, ``REFUSED_VERBS``).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import agent_config_integrity as aci  # noqa: E402
from tools import credits_state as cs  # noqa: E402
from tools import orch_backends as ob  # noqa: E402
from tools import orch_store as st  # noqa: E402
from tools import os_lease  # noqa: E402

STAGES = st.STAGES
SIDE_STATES = st.SIDE_STATES
TICK_ORDER = ("reconcile", "quota", "collect", "land", "render", "wait")

#: ``TIME_VALUES`` (D-19). AO4 EA-21: the human ruled option A, an outer timeout of 86400 s
#: (24 h), on 2026-12-04.
OUTER_TIMEOUT_S = 86400.0
STALL_S = 1800.0
CAP_MARGIN_S = 3600.0
TICK_WAIT_S = 60.0
START_GRACE_S = 60.0
POLL_S = 1.0
DECIDE_TIMEOUT_S = 900
#: The longest dispatch id of a decision session, and the campaign ids that it takes as text.
DISPATCH_MAX = 80
_DISPATCH_PART_RE = re.compile(r"[A-Za-z0-9._-]+")

MANIFEST_SCHEMA = "orch-manifest/1"
#: The side states that give one notice for each move (``NOTICE_KEY``).
NOTICE_STATES = ("parked_decision", "parked_human", "failed")
NOTIFY_CLASS = {
    "parked_decision": "decision",
    "parked_human": "blocked",
    "failed": "error",
}
QUEUE_CLASS = "approval"
CAP_ISSUER = "orch_tick.job_start"
CAP_OPS = ("land", "note")
DECISION_TOOLS = "Read,Grep,Glob,Bash(uv run python tools/orch.py:*)"
#: The protected paths outside the agent-config set (``PROTECTED_SET``).
PROTECTED_EXTRA = ("AGENTS.md", "GUARDRAILS.md", "tools/ref_guard.py")
POLICY_FILE = ".agent/run-parameters.policy.json"
ACTIVE_JOB_STATES = ("starting", "running", "unknown")
TICK_ERRORS = (
    st.StoreBad,
    cs.Refusal,
    cs.StoreBusy,
    sqlite3.Error,
    ob.BackendError,
    OSError,
    ValueError,
)

Now = Callable[[], datetime]


# --- small helpers ----------------------------------------------------------------------------


def run_id_of(op: str) -> str:
    """The run id of a job: fixed by its key, a valid AG6 run name."""
    return "o-" + hashlib.sha256(op.encode("utf-8")).hexdigest()[:16]


def decision_argv(
    repo: Path, brief: Path, dispatch_id: str, timeout_s: int
) -> list[str]:
    """The command line of one decision session (``DECISION_RECIPE``)."""
    return [
        "pwsh",
        "-NoProfile",
        "-File",
        str(Path(repo) / "tools" / "Invoke-ClaudeDispatch.ps1"),
        "-ModelClass",
        "coordinator",
        "-Kind",
        "exec",
        "-PermissionMode",
        "dontAsk",
        "-AllowedTools",
        DECISION_TOOLS,
        "-WorkingDirectory",
        str(repo),
        "-PromptFile",
        str(brief),
        "-DispatchId",
        dispatch_id,
        "-TimeoutSec",
        str(int(timeout_s)),
    ]


def authority_ref(auth: Mapping[str, Any]) -> str:
    """The authority reference of a ``run_parameters.authorization`` block."""
    block = json.dumps(dict(auth), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(block.encode("utf-8")).hexdigest()
    return f"{auth['session']}/{auth['message_uuid']}/sha256:{digest}"


def _uop(prefix: str) -> str:
    """A new unique operation key."""
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def _hop(prefix: str, text: str) -> str:
    """A fixed operation key for ``text`` (one key for each text)."""
    return f"{prefix}-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]}"


def _log(level: str, event: str, **fields: object) -> None:
    """One JSON log line on stderr."""
    st.log(level, event, **fields)


def _one_line(text: str) -> str:
    """``text`` as one line (a store note takes one line)."""
    return " ".join(str(text).split()) or "-"


def _call(db: Path | str, op: str, now: str | None) -> st.Call:
    """The store call of one write; a production store takes no test clock."""
    if now is not None and cs.is_production_db(Path(db)):
        now = None
    return st.Call(str(db), op, now)


def _rows(db: Path | str, sql: str, *params: object) -> list[dict[str, Any]]:
    """The rows of one read."""
    with st.open_read(str(db)) as con:
        return [dict(row) for row in con.execute(sql, params).fetchall()]


def _first(db: Path | str, sql: str, *params: object) -> dict[str, Any] | None:
    """The first row of one read, or None."""
    found = _rows(db, sql, *params)
    return found[0] if found else None


def _max_id(db: Path | str, where: str = "1 = 1") -> int:
    """The newest transition id that ``where`` holds; 0 for none."""
    row = _first(db, f"SELECT MAX(id) AS id FROM transitions WHERE {where}")
    return int(row["id"]) if row and row["id"] is not None else 0


def _git(repo: Path, *args: str) -> str:
    """The stripped stdout of one git command in ``repo``.

    Raises:
        OSError: git failed; the message holds its stderr.
    """
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if done.returncode != 0:
        raise OSError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout.strip()


def _git_bytes(repo: Path, rev_path: str) -> bytes | None:
    """The bytes of ``<rev>:<path>``, or None when the path is absent."""
    done = subprocess.run(
        ["git", "-C", str(repo), "show", rev_path], capture_output=True, check=False
    )
    return done.stdout if done.returncode == 0 else None


def _blob(repo: Path, rev: str, path: str) -> str:
    """The blob hash of ``path`` at ``rev``; ``absent`` when the path is not there."""
    done = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{rev}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return (
        done.stdout.strip()
        if done.returncode == 0 and done.stdout.strip()
        else "absent"
    )


def _front(text: str) -> dict[str, Any]:
    """The YAML frontmatter of a Markdown text; an empty dict when it has none."""
    if not text.startswith("---"):
        return {}
    parts = text.split("\n---", 1)
    if len(parts) != 2:
        return {}
    head = parts[0].split("\n", 1)[1] if "\n" in parts[0] else ""
    try:
        value = yaml.safe_load(head)
    except yaml.YAMLError:
        return {}
    return value if isinstance(value, dict) else {}


def halt_path_of(repo: Path) -> Path:
    """The ``HALT`` file of ``repo``: ``<git common dir>/lanes/HALT`` (``HALT_RULE``)."""
    common = Path(_git(repo, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = Path(repo) / common
    return common / "lanes" / "HALT"


def _norm(path: str) -> str:
    """A repository path with forward slashes and no leading ``./``."""
    text = path.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


# --- the manifest -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Manifest:
    """The manifest of one job (``MANIFEST``, design section 6.5)."""

    schema: str
    job: str
    campaign: str
    session: str
    kind: str
    plan: str
    base: str
    claims: dict[str, str]
    inputs: dict[str, str]
    outer_timeout_s: float
    stall_s: float
    run_id: str

    def body(self) -> dict[str, Any]:
        """The JSON body of the manifest."""
        return asdict(self)

    @classmethod
    def read(cls, body: Mapping[str, Any]) -> Manifest:
        """The manifest of a stored body.

        Raises:
            st.StoreBad: ``manifest_bad`` for an unknown or a missing key, or a wrong schema.
        """
        names = set(cls.__dataclass_fields__)
        if set(body) != names:
            extra = sorted(set(body) - names)
            missing = sorted(names - set(body))
            raise st.StoreBad("manifest_bad", f"extra={extra} missing={missing}")
        if body["schema"] != MANIFEST_SCHEMA:
            raise st.StoreBad("manifest_bad", f"schema {body['schema']!r}")
        try:
            return cls(
                schema=str(body["schema"]),
                job=str(body["job"]),
                campaign=str(body["campaign"]),
                session=str(body["session"]),
                kind=str(body["kind"]),
                plan=str(body["plan"]),
                base=str(body["base"]),
                claims={str(k): str(v) for k, v in dict(body["claims"]).items()},
                inputs={str(k): str(v) for k, v in dict(body["inputs"]).items()},
                outer_timeout_s=float(body["outer_timeout_s"]),
                stall_s=float(body["stall_s"]),
                run_id=str(body["run_id"]),
            )
        except (TypeError, ValueError) as exc:
            raise st.StoreBad("manifest_bad", str(exc)) from exc


def read_manifest(db: Path | str, job: str) -> Manifest | None:
    """The manifest of ``job``, or None when it has none."""
    row = _first(
        db,
        "SELECT m.body_json FROM jobs j JOIN job_manifests m ON m.sha256 = j.manifest_sha256"
        " WHERE j.op = ?",
        job,
    )
    if row is None:
        return None
    return Manifest.read(json.loads(row["body_json"]))


# --- job-start: the checks, the admission, the manifest and the capability --------------------


def job_start(
    *,
    db: Path | str,
    repo: Path,
    campaign: str,
    session: str,
    kind: str,
    op: str,
    plan: str,
    base: str,
    claims: Sequence[str],
    inputs: Sequence[str],
    now: str | None = None,
    quota: Callable[[str], str | None],
    grant: Callable[[str], str | None],
    facts: Callable[[str, str], str | None] | None = None,
    halt_path: Path | None = None,
    stall_s: float = STALL_S,
    outer_timeout_s: float = OUTER_TIMEOUT_S,
    cap_margin_s: float = CAP_MARGIN_S,
) -> str:
    """Admit one job; never start a worker (``START_HANDOFF``).

    The order: ``HALT``, the quota owner, the grant owner, the facts owner (when given), then
    the admission. Returns ``start_admitted <op>``, ``halted`` or ``start_refused:<reason>``.
    """
    try:
        halt = Path(halt_path) if halt_path is not None else halt_path_of(Path(repo))
    except OSError as exc:
        _log("warning", "halt_path_unknown", error=str(exc))
        return "start_refused:halt_path"
    if halt.exists():
        return "halted"
    for owner, reason in (("quota", quota("claude")), ("grant", grant(plan))):
        if reason is not None:
            return f"start_refused:{owner}:{reason}"
    if facts is not None:
        reason = facts(campaign, session)
        if reason is not None:
            return f"start_refused:facts:{reason}"
    return _admit_job(
        db=db,
        repo=Path(repo),
        campaign=campaign,
        session=session,
        kind=kind,
        op=op,
        plan=plan,
        base=base,
        claims=list(claims),
        inputs=list(inputs),
        now=now,
        stall_s=stall_s,
        outer_timeout_s=outer_timeout_s,
        cap_margin_s=cap_margin_s,
    )


def _admit_job(
    *,
    db: Path | str,
    repo: Path,
    campaign: str,
    session: str,
    kind: str,
    op: str,
    plan: str,
    base: str,
    claims: list[str],
    inputs: list[str],
    now: str | None,
    stall_s: float,
    outer_timeout_s: float,
    cap_margin_s: float,
) -> str:
    """``job-admit``, ``manifest-put`` and ``cap-issue`` of one job at ``base``.

    A repeat of ``op`` completes an interrupted admission (AO4 R3): the store gives
    ``op_seen`` for the admission, and only the missing manifest or capability is written.
    A job that ended in the meantime is not completed (``start_refused:admission_ended``).
    """
    plan = _norm(plan).rstrip("/")
    task = _git_bytes(repo, f"{base}:{plan}/task.md")
    if task is None:
        return "start_refused:authority:no_task"
    params = _front(task.decode("utf-8", errors="replace")).get("run_parameters")
    auth = params.get("authorization") if isinstance(params, dict) else None
    if not isinstance(auth, dict) or not {"session", "message_uuid"} <= set(auth):
        return "start_refused:authority:absent"
    claim_hashes = {_norm(p): _blob(repo, base, _norm(p)) for p in claims}
    input_hashes = {_norm(p): _blob(repo, base, _norm(p)) for p in inputs}
    try:
        st.job_admit(
            _call(db, op, now),
            campaign=campaign,
            session=session,
            kind=kind,
            claims=list(claim_hashes),
        )
    except st.StoreBad as exc:
        return f"start_refused:{exc.reason}"
    row = _first(db, "SELECT state, manifest_sha256 FROM jobs WHERE op = ?", op)
    if row is None or row["state"] not in ACTIVE_JOB_STATES:
        return "start_refused:admission_ended"
    manifest = Manifest(
        schema=MANIFEST_SCHEMA,
        job=op,
        campaign=campaign,
        session=session,
        kind=kind,
        plan=plan,
        base=base,
        claims=claim_hashes,
        inputs=input_hashes,
        outer_timeout_s=float(outer_timeout_s),
        stall_s=float(stall_s),
        run_id=run_id_of(op),
    )
    if row["manifest_sha256"] is None:
        st.manifest_put(
            _call(db, f"{op}.manifest", now), job=op, manifest=manifest.body()
        )
    if _first(db, "SELECT 1 AS one FROM job_capabilities WHERE id = ?", f"cap-{op}"):
        return f"start_admitted {op}"
    policy = _git_bytes(repo, f"{base}:{POLICY_FILE}")
    expires = st.clock_of(str(db), now) + timedelta(
        seconds=float(outer_timeout_s) + float(cap_margin_s)
    )
    cap = st.Capability(
        cap_id=f"cap-{op}",
        job=op,
        issuer=CAP_ISSUER,
        base=base,
        plan_sha256=hashlib.sha256(task).hexdigest(),
        policy_digest=(
            "sha256:" + hashlib.sha256(policy).hexdigest()
            if policy is not None
            else "absent"
        ),
        authority_ref=authority_ref(auth),
        scope=tuple(claim_hashes),
        ops=CAP_OPS,
        expires_at=cs.format_utc(expires),
    )
    st.cap_issue(_call(db, f"{op}.cap", now), cap=cap)
    return f"start_admitted {op}"


# --- the refresh, the stall rule and the park rules --------------------------------------------


def _stage_of(db: Path | str, campaign: str, session: str) -> str | None:
    row = _first(
        db,
        "SELECT state FROM campaign_sessions WHERE campaign = ? AND session = ?",
        campaign,
        session,
    )
    return None if row is None else str(row["state"])


def refresh_check(db: Path | str, repo: Path, job: str, *, now: str | None) -> bool:
    """Before Red: a changed claim or input hash on ``HEAD`` moves the session to ``refresh``.

    Then the job ends with a null exit and a refresh job is admitted at ``HEAD``. Returns True
    after the move; False (and no write) when the hashes are the same or the session is not
    ``plan_approved``.
    """
    manifest = read_manifest(db, job)
    if manifest is None:
        return False
    head = _git(Path(repo), "rev-parse", "HEAD")
    same = all(
        _blob(Path(repo), head, path) == digest
        for path, digest in {**manifest.claims, **manifest.inputs}.items()
    )
    if same:
        return False
    if _stage_of(db, manifest.campaign, manifest.session) != "plan_approved":
        return False
    st.session_move(
        _call(db, f"{job}.refresh.move", now),
        campaign=manifest.campaign,
        session=manifest.session,
        frm="plan_approved",
        to="refresh",
    )
    _refresh_admit(db, Path(repo), job, manifest, head, now)
    return True


def _refresh_admit(
    db: Path | str,
    repo: Path,
    job: str,
    manifest: Manifest,
    head: str,
    now: str | None,
) -> str:
    """The two writes of a refresh after its move: the end of ``job``, the refresh admission.

    Each write has a fixed key, so the engine repeats this after an interruption (AO4 R10).
    """
    row = _first(db, "SELECT state FROM jobs WHERE op = ?", job)
    if row is not None and row["state"] in ACTIVE_JOB_STATES:
        st.job_end(_call(db, f"{job}.refresh.end", now), job=job, exit_code=None)
    out = _admit_job(
        db=db,
        repo=repo,
        campaign=manifest.campaign,
        session=manifest.session,
        kind="refresh",
        op=f"{job}.refresh",
        plan=manifest.plan,
        base=head,
        claims=list(manifest.claims),
        inputs=list(manifest.inputs),
        now=now,
        stall_s=manifest.stall_s,
        outer_timeout_s=manifest.outer_timeout_s,
        cap_margin_s=CAP_MARGIN_S,
    )
    _log("info", "refresh", job=job, result=out)
    return out


def stalled(db: Path | str, now: str) -> list[str]:
    """The running jobs whose last beat is older than the stall limit of their manifest."""
    moment = cs.parse_utc(now)
    found: list[str] = []
    for row in _rows(
        db,
        "SELECT op, beat_at, running_at FROM jobs WHERE state = 'running' ORDER BY op",
    ):
        manifest = read_manifest(db, row["op"])
        limit = manifest.stall_s if manifest is not None else STALL_S
        last = row["beat_at"] or row["running_at"]
        if (
            last is not None
            and cs.parse_utc(str(last)) + timedelta(seconds=limit) < moment
        ):
            found.append(str(row["op"]))
    return found


def _park(
    db: Path | str,
    *,
    campaign: str,
    session: str,
    to: str,
    reason: str,
    now: str | None,
) -> str:
    """Move one session to ``to`` and write one park note."""
    state = _stage_of(db, campaign, session)
    if state is None:
        raise st.StoreBad("park_bad:session", f"{campaign}/{session} is not there")
    st.session_move(
        _call(db, _uop("park"), now),
        campaign=campaign,
        session=session,
        frm=state,
        to=to,
    )
    st.note_add(
        _call(db, _uop("park-note"), now),
        campaign=campaign,
        session=session,
        kind="park",
        text=_one_line(reason),
    )
    return f"parked {session}"


def park_for_hit(
    db: Path | str,
    *,
    campaign: str,
    session: str,
    tier: str,
    reason: str,
    now: str | None,
) -> str:
    """``PARK_RULE``: a tier B, C or M hit parks the session as ``parked_decision``."""
    if tier not in ("A", "B", "C", "M"):
        raise st.StoreBad("park_bad:tier", f"not one of A, B, C, M: {tier!r}")
    if tier == "A":
        return "not_parked"
    return _park(
        db,
        campaign=campaign,
        session=session,
        to="parked_decision",
        reason=reason,
        now=now,
    )


def park_one(
    db: Path | str, *, campaign: str, session: str, reason: str, now: str | None
) -> str:
    """``HALT_RULE``: a round cap or a reviewer stop parks that one session (``parked_human``)."""
    return _park(
        db,
        campaign=campaign,
        session=session,
        to="parked_human",
        reason=reason,
        now=now,
    )


# --- the digest, the brief block, the result check and the revision ---------------------------


def _notes(db: Path | str) -> list[dict[str, Any]]:
    """The engine notes, oldest first."""
    found: list[dict[str, Any]] = []
    for row in _rows(
        db, "SELECT body_json FROM notices WHERE kind = 'orch_note' ORDER BY rowid"
    ):
        try:
            body = json.loads(row["body_json"])
        except (TypeError, ValueError):
            continue
        if isinstance(body, dict):
            found.append(body)
    return found


def write_digest(db: Path | str, repo: Path, campaign: str, *, now: str | None) -> str:
    """Write the campaign digest; its last section is "Parked for you" (PD-6). Returns its path."""
    del repo
    written = now if now is not None else cs.format_utc(st.clock_of(str(db), None))
    camp = _first(db, "SELECT * FROM campaigns WHERE id = ?", campaign)
    sessions = _rows(
        db,
        "SELECT session, state, kind FROM campaign_sessions WHERE campaign = ?"
        " ORDER BY session",
        campaign,
    )
    notes = _notes(db)
    lines = [
        f"# Campaign {campaign}",
        "",
        f"Written: {written}",
        f"Charter: {camp['charter_path'] if camp else 'unknown'}",
        f"State: {camp['state'] if camp else 'unknown'}"
        + (" (paused)" if camp and camp.get("paused") else ""),
        "",
        "## Sessions",
        "",
        "| Session | State | Kind |",
        "|---|---|---|",
    ]
    lines += [f"| {s['session']} | {s['state']} | {s['kind']} |" for s in sessions]
    lines += ["", "## Parked for you", ""]
    parked = [
        s
        for s in sessions
        if s["state"] in ("parked_decision", "parked_human", "failed", "blocked")
    ]
    for s in parked:
        text = "no note"
        for note in notes:
            if (
                note.get("campaign") == campaign
                and note.get("session") == s["session"]
                and note.get("kind") in ("park", "ki")
            ):
                text = str(note.get("text"))
        lines.append(f"- {s['session']} ({s['state']}): {text}")
    if not parked:
        lines.append("None.")
    path = Path(db).parent / "orch-digests" / f"{campaign}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return str(path)


def brief_block(db: Path | str, campaign: str, session: str) -> str:
    """``BRIEF_BLOCK``: the block that the engine adds to each worker brief."""
    camp = _first(db, "SELECT charter_path FROM campaigns WHERE id = ?", campaign)
    others = _rows(
        db,
        "SELECT session, claims_json FROM jobs WHERE campaign = ? AND session != ?"
        " AND state IN ('starting', 'running', 'unknown') ORDER BY session",
        campaign,
        session,
    )
    lines = [
        "## Campaign rules",
        "",
        f"Charter: {camp['charter_path'] if camp else 'unknown'}",
        "Ask each decision through the run gate: "
        'python tools/credits_msg.py decision D-<n> "<question>"',
        "Concurrent sessions and their claims:",
    ]
    for row in others:
        claims = json.loads(row["claims_json"] or "[]")
        lines.append(f"- {row['session']}: {', '.join(claims) or 'no claims'}")
    if not others:
        lines.append("- none")
    lines += [
        "Write fresh Step 0 frontmatter. Never edit a bound task.md.",
        "Leave your changes uncommitted. End at C3.",
        "Never end a turn while background work runs.",
    ]
    return "\n".join(lines) + "\n"


def _protected(repo: Path) -> tuple[set[str], tuple[str, ...]]:
    """The protected files and folders of ``PROTECTED_SET``."""
    files = set(aci.SET_FILES) | set(PROTECTED_EXTRA)
    policy = Path(repo) / POLICY_FILE
    if policy.is_file():
        try:
            data = json.loads(policy.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _log("warning", "policy_unreadable", error=str(exc))
            data = {}
        components = data.get("components") if isinstance(data, dict) else None
        if isinstance(components, dict):
            files |= {_norm(str(key)) for key in components}
    return files, tuple(aci.SET_FOLDERS)


def result_refusal(
    repo: Path, paths: Iterable[str], files_modified: Iterable[str]
) -> str | None:
    """The refusal of a result that touches a protected path or a bound ``task.md``."""
    allowed = {_norm(p) for p in files_modified}
    files, folders = _protected(Path(repo))
    for raw in paths:
        path = _norm(raw)
        if path in allowed:
            continue
        if path in files or any(path == f or path.startswith(f + "/") for f in folders):
            return f"protected_path:{path}"
        if path.rsplit("/", 1)[-1] == "task.md":
            target = Path(repo) / path
            if target.is_file():
                front = _front(target.read_text(encoding="utf-8", errors="replace"))
                if front.get("bound_sessions"):
                    return f"bound_task_edit:{path}"
    return None


def status_rev(db: Path | str, campaign: str) -> str:
    """The state revision of a campaign (AO4 EA-15).

    The sha256 of the campaign row, its session states and its last transition id: the last
    transition of the campaign, of one of its sessions or of one of its jobs.
    """
    last = _first(
        db,
        "SELECT MAX(id) AS id FROM transitions WHERE (entity = 'campaign' AND entity_id = ?)"
        " OR (entity = 'campaign_session' AND substr(entity_id, 1, length(?) + 1) = ? || '/')"
        " OR (entity = 'job' AND entity_id IN (SELECT op FROM jobs WHERE campaign = ?))",
        campaign,
        campaign,
        campaign,
        campaign,
    )
    data = {
        "campaign": _first(db, "SELECT * FROM campaigns WHERE id = ?", campaign),
        "sessions": _rows(
            db,
            "SELECT session, state FROM campaign_sessions WHERE campaign = ? ORDER BY session",
            campaign,
        ),
        "last_transition": int(last["id"]) if last and last["id"] is not None else 0,
    }
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the lander ---------------------------------------------------------------------------------

#: The stores whose land lock this process holds (one land at a time in a process too).
_HELD: set[str] = set()

Runner = Callable[[str, Mapping[str, Any]], tuple[int, str]]


class Lander:
    """``LANDER``: one land at a time; the ref moves only through the AG6 commit stage."""

    def __init__(
        self,
        repo: Path,
        db: Path | str,
        *,
        runner: Runner,
        reviews: Callable[[str], Mapping[str, Any]],
        scope: Callable[[str], Sequence[str]],
        lock_wait_s: float = 0.0,
    ) -> None:
        self.repo = Path(repo)
        self.db = Path(db)
        self.runner = runner
        self.reviews = reviews
        self.scope = scope
        self.lock_wait_s = lock_wait_s

    def land(
        self,
        *,
        campaign: str,
        session: str,
        job: str,
        cap: str,
        plan_sha256: str,
        paths: Sequence[str],
        run: str,
        op: str,
        now: str | None,
    ) -> str:
        """Land one result; returns ``land_done`` or the first refusal.

        The stages (AO4 R5, R6):

        - ``check``, ``prepare`` and ``gate`` run before the consume. The ``check`` output may
          be a JSON object with ``result_paths``, the paths that the result changes; a set that
          is not the declared ``paths`` is ``land_bad:paths_mismatch`` and a value that is not
          a list of path texts is ``land_bad:paths_bad``. Both come before the consume.
        - The consume, then ``commit``. A commit that refuses with ``parent_moved`` wrote no
          commit: the capability is given back (``cap-restore``), and the next land of the job
          tries again. Any other commit failure keeps the capability consumed.
        - After the commit, the store marks the land ``committed``. A ``capture`` or
          ``cleanup`` failure is ``land_recover:<stage>``: the next land of the job runs only
          those two stages, never a second commit, and then marks it ``landed``.

        The runner of the production lander must print ``result_paths`` in its check output
        (the AO5 land runner).
        """
        refusal = result_refusal(self.repo, paths, [])
        if refusal is not None:
            return refusal
        row = _first(self.db, "SELECT * FROM job_capabilities WHERE id = ?", cap)
        if self._recovering(row, job=job, plan_sha256=plan_sha256):
            return self._locked(
                job,
                lambda: self._finish_land(
                    self._ctx(campaign, session, job, run, list(paths), op, cap),
                    job=job,
                    cap=cap,
                    now=now,
                ),
            )
        fault = st.cap_fault(
            row,
            job=job,
            plan_sha256=plan_sha256,
            paths=list(paths),
            operation="land",
            now=st.clock_of(str(self.db), now),
        )
        if fault is not None:
            return f"cap_refused:{fault}"
        return self._locked(
            job,
            lambda: self._stages(
                campaign=campaign,
                session=session,
                job=job,
                cap=cap,
                plan_sha256=plan_sha256,
                paths=list(paths),
                run=run,
                op=op,
                now=now,
            ),
        )

    def _recovering(
        self, row: Mapping[str, Any] | None, *, job: str, plan_sha256: str
    ) -> bool:
        """Whether the land of ``job`` has its commit and not its capture and cleanup."""
        if row is None or row["state"] != "consumed" or row["job"] != job:
            return False
        if row["plan_sha256"] != plan_sha256:
            return False
        return st.land_mark_of(str(self.db), job) == "committed"

    def _locked(self, job: str, work: Callable[[], str]) -> str:
        """Run ``work`` under the land lock of the store; a held lock is ``land_busy``."""
        key = str(self.db.resolve())
        if key in _HELD:
            return "land_busy"
        try:
            lease = os_lease.acquire(
                self.db.parent / "orch-land.lease",
                wait_s=self.lock_wait_s,
                body=json.dumps({"pid": os.getpid(), "job": job}).encode("utf-8"),
                record=False,
            )
        except os_lease.Busy:
            return "land_busy"
        _HELD.add(key)
        try:
            return work()
        finally:
            _HELD.discard(key)
            os_lease.release(lease)

    def _ctx(
        self,
        campaign: str,
        session: str,
        job: str,
        run: str,
        paths: list[str],
        op: str,
        cap: str,
    ) -> dict[str, Any]:
        """The context that each stage of the runner reads."""
        return {
            "campaign": campaign,
            "session": session,
            "job": job,
            "run": run,
            "paths": paths,
            "op": op,
            "repo": str(self.repo),
            "cap": cap,
        }

    def _finish_land(
        self, ctx: Mapping[str, Any], *, job: str, cap: str, now: str | None
    ) -> str:
        """``capture`` and ``cleanup`` after the commit, then the ``landed`` mark."""
        for stage in ("capture", "cleanup"):
            code, text = self.runner(stage, ctx)
            if code != 0:
                _log("warning", "land_stage_bad", stage=stage, output=text)
                return f"land_recover:{stage}"
        st.land_mark(
            _call(self.db, f"{job}.landed", now), job=job, cap_id=cap, to="landed"
        )
        return "land_done"

    def _stages(
        self,
        *,
        campaign: str,
        session: str,
        job: str,
        cap: str,
        plan_sha256: str,
        paths: list[str],
        run: str,
        op: str,
        now: str | None,
    ) -> str:
        ctx = self._ctx(campaign, session, job, run, paths, op, cap)
        for stage in ("check", "prepare", "gate"):
            code, text = self.runner(stage, ctx)
            if code != 0:
                _log("warning", "land_stage_bad", stage=stage, output=text)
                return f"land_bad:{stage}"
            if stage == "check":
                fault = _result_paths_fault(text, paths)
                if fault is not None:
                    _log("warning", "land_paths_bad", fault=fault, output=text)
                    return f"land_bad:{fault}"
        found = self.reviews(session)
        if "worker" not in found:
            return "land_bad:worker_review"
        if list(self.scope(run)) and "integration" not in found:
            return "land_bad:integration_review"
        tries = st.cap_restores(str(self.db), cap)
        suffix = "" if tries == 0 else f".r{tries}"
        try:
            st.cap_consume(
                _call(self.db, f"{op}.cap{suffix}", now),
                cap_id=cap,
                job=job,
                plan_sha256=plan_sha256,
                paths=paths,
                operation="land",
            )
        except st.StoreBad as exc:
            return exc.reason
        code, text = self.runner("commit", ctx)
        if code != 0:
            _log("warning", "land_stage_bad", stage="commit", output=text)
            if "parent_moved" in text:
                st.cap_restore(
                    _call(self.db, f"{op}.restore.r{tries}", now), cap_id=cap, job=job
                )
                return "land_bad:stale_parent"
            return "land_bad:commit"
        st.land_mark(
            _call(self.db, f"{job}.committed", now), job=job, cap_id=cap, to="committed"
        )
        return self._finish_land(ctx, job=job, cap=cap, now=now)


def _result_paths_fault(text: str, paths: Sequence[str]) -> str | None:
    """The fault of the ``result_paths`` of a check output (AO4 R6), or None.

    An output that is not a JSON object with ``result_paths`` gives None: the check did not
    report its paths. A value that is not a list of path texts is ``paths_bad``; a set of paths
    that is not the declared set is ``paths_mismatch``.
    """
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or "result_paths" not in data:
        return None
    found = data["result_paths"]
    if not isinstance(found, list) or not all(isinstance(p, str) and p for p in found):
        return "paths_bad"
    if {_norm(p) for p in found} != {_norm(p) for p in paths}:
        return "paths_mismatch"
    return None


# --- the engine ---------------------------------------------------------------------------------


class Engine:
    """One supervisor of the open campaigns of a store; ``tick`` runs ``TICK_ORDER``."""

    def __init__(
        self,
        db: Path | str,
        repo: Path,
        *,
        backend: Any,
        clock: Now = cs.production_clock,
        notify: Callable[[str, str, str], bool],
        launch: Callable[[list[str]], int],
        quota: Callable[[str], str | None],
        push_queue: Callable[[], list[str]],
        halt_path: Path,
        runs_dir: Path,
        tick_wait_s: float = TICK_WAIT_S,
        poll_s: float = POLL_S,
        start_grace_s: float = START_GRACE_S,
        decide_timeout_s: int = DECIDE_TIMEOUT_S,
        lander: Callable[[], object] | None = None,
    ) -> None:
        self.db = Path(db)
        self.repo = Path(repo)
        self.backend = backend
        self.clock = clock
        self.notify = notify
        self.launch = launch
        self.quota_owner = quota
        self.push_queue = push_queue
        self.halt_path = Path(halt_path)
        self.runs_dir = Path(runs_dir)
        self.tick_wait_s = tick_wait_s
        self.poll_s = poll_s
        self.start_grace_s = start_grace_s
        self.decide_timeout_s = decide_timeout_s
        self.lander = lander
        self._first = True
        # The last decided store event and the stalled jobs, for each campaign (AO4 R2).
        self._decided: dict[str, int] = {}
        self._stalled: dict[str, set[str]] = {}
        self._baseline: int | None = None
        self._refs: dict[str, Any] = {}

    # the clock and the store call

    def _now(self) -> str:
        return cs.format_utc(self.clock())

    def _at(self) -> str | None:
        """The ``--now-utc`` of a write: none for the production store."""
        return None if cs.is_production_db(self.db) else self._now()

    def _ref(self, op: str, run_id: str | None) -> Any:
        return self._refs.get(op) or ob.RunRef(run_id or run_id_of(op))

    def _open_campaigns(self, *, paused: bool | None = None) -> list[str]:
        sql = "SELECT id FROM campaigns WHERE state = 'open'"
        if paused is False:
            sql += " AND paused = 0"
        return [str(r["id"]) for r in _rows(self.db, sql + " ORDER BY id")]

    # the tick

    def tick(self) -> list[str]:
        """Run each step once; a step fault is logged and the next step runs."""
        done: list[str] = []
        for name in TICK_ORDER:
            try:
                getattr(self, name)()
            except TICK_ERRORS as exc:
                _log("error", "tick_step_failed", step=name, error=repr(exc))
            done.append(name)
        return done

    def reconcile(self) -> None:
        """``JOB_MARKS`` and ``REAPER``: mark old starts ``unknown``; end each dead run."""
        now = self.clock()
        if self._first:
            self._first = False
            for row in _rows(
                self.db,
                "SELECT op, starting_at FROM jobs WHERE state = 'starting'"
                " AND run_id IS NULL ORDER BY op",
            ):
                began = cs.parse_utc(str(row["starting_at"]))
                if (now - began).total_seconds() >= self.start_grace_s:
                    st.job_unknown(
                        _call(self.db, f"{row['op']}.unknown", self._at()),
                        job=row["op"],
                    )
        for row in _rows(
            self.db,
            "SELECT * FROM jobs WHERE state = 'unknown'"
            " OR (state = 'starting' AND run_id IS NOT NULL) ORDER BY op",
        ):
            state = self.backend.poll(self._ref(row["op"], row["run_id"]))
            if not state.alive:
                self._finish(row, state.exit)
        self._park_sweep()

    def _park_sweep(self) -> None:
        """The retry park of a failed last job that a crash left without its park (AO4 R1).

        The last job of each session of an open campaign: a failed end at the retry cap with
        no ``ki`` note yet is parked once, with one ``ki`` note.
        """
        for row in _rows(
            self.db,
            "SELECT j.* FROM jobs j JOIN campaigns c ON c.id = j.campaign"
            " WHERE c.state = 'open' AND j.state = 'ended' AND j.attempt >= ?"
            " AND (j.exit IS NULL OR j.exit != 0)"
            " AND j.rowid = (SELECT MAX(k.rowid) FROM jobs k"
            " WHERE k.campaign = j.campaign AND k.session = j.session)"
            " ORDER BY j.op",
            st.RETRY_CAP,
        ):
            op = str(row["op"])
            if _stored(self.db, f"{op}.ki") is None:
                self._settle(op)

    def _finish(self, row: Mapping[str, Any], exit_code: int | None) -> None:
        """End a job; at the retry cap a failed job parks its session with a ``ki`` note."""
        op = str(row["op"])
        st.job_end(_call(self.db, f"{op}.end", self._at()), job=op, exit_code=exit_code)
        self._refs.pop(op, None)
        self._settle(op)

    def _settle(self, op: str) -> None:
        """The retry park of one ended job (``RETRY_PARK``, AO4 R1).

        A failed end at the retry cap moves its session to ``parked_human`` and writes one
        ``ki`` note. Each write has a fixed key, so a repeat after a crash writes each once.
        """
        row = _first(self.db, "SELECT * FROM jobs WHERE op = ?", op)
        if row is None or row["state"] != "ended" or row["exit"] == 0:
            return
        if _stored(self.db, f"{op}.refresh.end") is not None:
            return  # a refresh ended the job; it did not fail
        attempt = int(row["attempt"] or 0)
        if attempt < st.RETRY_CAP:
            return
        campaign, session = str(row["campaign"]), str(row["session"])
        if _stored(self.db, f"{op}.park") is None:
            state = _stage_of(self.db, campaign, session)
            if state not in st.ACTIVE_STAGES:
                return
            st.session_move(
                _call(self.db, f"{op}.park", self._at()),
                campaign=campaign,
                session=session,
                frm=state,
                to="parked_human",
            )
        st.note_add(
            _call(self.db, f"{op}.ki", self._at()),
            campaign=campaign,
            session=session,
            kind="ki",
            text=f"Job {op} of {session} failed {attempt} times; the session is parked.",
        )

    def quota(self) -> None:
        """``HALT_RULE``, the decision session on a store event, then the worker starts."""
        if self.halt_path.exists():
            for campaign in self._open_campaigns():
                for row in _rows(
                    self.db,
                    "SELECT session, state FROM campaign_sessions WHERE campaign = ?"
                    " ORDER BY session",
                    campaign,
                ):
                    if row["state"] in st.ACTIVE_STAGES:
                        park_one(
                            self.db,
                            campaign=campaign,
                            session=row["session"],
                            reason="HALT: the lanes HALT file is there.",
                            now=self._at(),
                        )
            return
        reason = self.quota_owner("claude")
        if reason is not None:
            _log("info", "quota_refused", reason=reason)
            return
        self._decide()
        self._start_jobs()

    def _decide(self) -> None:
        """``DECISION_SESSION``: one decision request and one session for each store event.

        A job that becomes stalled (``STALL_RULE``) is also an event: the decision session
        decides what to do with it. Each campaign keeps its own decided event (AO4 R2): a
        paused campaign is skipped and keeps its marker, so an event during the pause is
        decided after the resume. A launch that fails does not move the marker (AO4 R8).
        """
        event = _max_id(
            self.db,
            "entity = 'campaign_session' OR (entity = 'job' AND to_state = 'ended')",
        )
        stuck = set(stalled(self.db, self._now()))
        owner = {
            str(row["op"]): str(row["campaign"])
            for row in _rows(
                self.db, "SELECT op, campaign FROM jobs WHERE state = 'running'"
            )
        }
        paused = set(self._open_campaigns()) - set(self._open_campaigns(paused=False))
        for campaign in self._open_campaigns():
            if campaign in paused:
                continue
            mine = {op for op in stuck if owner.get(op) == campaign}
            fresh = sorted(mine - self._stalled.get(campaign, set()))
            marker = self._decided.get(campaign)
            if not fresh and marker is not None and event <= marker:
                self._stalled[campaign] = mine
                continue
            if self._launch_decision(campaign, event, fresh, sorted(stuck)):
                self._decided[campaign] = event
                self._stalled[campaign] = mine

    def _launch_decision(
        self, campaign: str, event: int, fresh: Sequence[str], stuck: Sequence[str]
    ) -> bool:
        """Write the request note and the brief, then start one decision session.

        The note key is fixed for the event, so one note stays one note. The dispatch id adds
        a new suffix for each launch, so a later engine does not reuse the folder of an earlier
        one (AO4 R8). Returns False when the launch failed.
        """
        tag = (
            f"{event}-stall-{_hop('s', ','.join(fresh))[2:14]}" if fresh else str(event)
        )
        stem = f"decide-{tag}-{campaign}"
        if not _DISPATCH_PART_RE.fullmatch(campaign) or len(stem) + 9 > DISPATCH_MAX:
            digest = hashlib.sha256(campaign.encode("utf-8")).hexdigest()[:12]
            stem = f"decide-{tag}-{digest}"
        dispatch = f"{stem}-{uuid.uuid4().hex[:8]}"
        try:
            st.note_add(
                _call(self.db, f"{stem}.note", self._at()),
                campaign=campaign,
                session="engine",
                kind="decision_request",
                text=f"Store event {event}: decide the next actions of {campaign}.",
            )
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            brief = self.runs_dir / f"{dispatch}.md"
            brief.write_text(
                self._decision_brief(campaign, event, stuck), encoding="utf-8"
            )
            code = self.launch(
                decision_argv(self.repo, brief, dispatch, self.decide_timeout_s)
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            _log(
                "warning", "decision_launch_failed", dispatch=dispatch, error=repr(exc)
            )
            return False
        if code != 0:
            _log("warning", "decision_launch_failed", dispatch=dispatch, code=code)
            return False
        _log("info", "decision_launched", dispatch=dispatch, store_event=event)
        return True

    def _decision_brief(
        self, campaign: str, event: int, stuck: Sequence[str] = ()
    ) -> str:
        """The brief of one decision session, with the stalled jobs of the campaign."""
        rev = status_rev(self.db, campaign)
        mine = [
            str(row["op"])
            for row in _rows(
                self.db, "SELECT op FROM jobs WHERE campaign = ?", campaign
            )
            if str(row["op"]) in stuck
        ]
        return "\n".join(
            [
                f"# Decision request: campaign {campaign}, store event {event}",
                "",
                f"State revision: {rev}",
                f"Store: {self.db}",
                "Stalled jobs (no beat for longer than the stall limit): "
                + (", ".join(mine) if mine else "none."),
                "",
                "Read the facts with `uv run python tools/orch.py status --db <store>"
                f" --campaign {campaign} --json` and `tools/orch.py facts`.",
                "Act only through the engine verbs job-start, note and job-stop, each with"
                " --key and the --rev above. Then end the session.",
                "",
            ]
        )

    def _refresh_sweep(self, campaigns: set[str]) -> None:
        """Complete a refresh that an interruption cut after its move (AO4 R10).

        The last job of a ``refresh`` session whose refresh move is stored: its end and its
        refresh admission are written again with their fixed keys.
        """
        for session in _rows(
            self.db,
            "SELECT campaign, session FROM campaign_sessions WHERE state = 'refresh'"
            " ORDER BY campaign, session",
        ):
            if session["campaign"] not in campaigns:
                continue
            for row in _rows(
                self.db,
                "SELECT op FROM jobs WHERE campaign = ? AND session = ? ORDER BY rowid DESC",
                session["campaign"],
                session["session"],
            ):
                op = str(row["op"])
                if _stored(self.db, f"{op}.refresh.move") is None:
                    continue
                self._complete_refresh(op)
                break

    def _complete_refresh(self, op: str) -> None:
        """The end of ``op`` and its refresh admission, when one of them is missing."""
        refresh = _first(
            self.db, "SELECT state FROM jobs WHERE op = ?", f"{op}.refresh"
        )
        old = _first(self.db, "SELECT state FROM jobs WHERE op = ?", op)
        open_old = old is not None and old["state"] in ACTIVE_JOB_STATES
        if refresh is not None and not open_old:
            if refresh["state"] not in ACTIVE_JOB_STATES or not _admission_open(
                self.db, f"{op}.refresh"
            ):
                return
        manifest = read_manifest(self.db, op)
        if manifest is None:
            return
        done = read_manifest(self.db, f"{op}.refresh")
        head = done.base if done is not None else _git(self.repo, "rev-parse", "HEAD")
        _refresh_admit(self.db, self.repo, op, manifest, head, self._at())

    def _start_jobs(self) -> None:
        """``START_HANDOFF``: start each admitted job of an open campaign that is not paused.

        A job starts only with its manifest and its capability (AO4 R3). A job that lacks
        either waits for the start grace (the repeat of its ``job-start`` key completes it),
        then ends. A job whose refresh move is stored never starts (AO4 R10).
        """
        campaigns = set(self._open_campaigns(paused=False))
        self._refresh_sweep(campaigns)
        now = self.clock()
        for row in _rows(
            self.db,
            "SELECT * FROM jobs WHERE state = 'starting' AND run_id IS NULL"
            " ORDER BY starting_at, op",
        ):
            if row["campaign"] not in campaigns:
                continue
            op = str(row["op"])
            if _stored(self.db, f"{op}.refresh.move") is not None:
                continue
            state = _stage_of(self.db, row["campaign"], row["session"])
            if state == "plan_approved" and refresh_check(
                self.db, self.repo, op, now=self._at()
            ):
                continue
            manifest = read_manifest(self.db, op)
            cap = _first(
                self.db,
                "SELECT 1 AS one FROM job_capabilities WHERE id = ?",
                f"cap-{op}",
            )
            if manifest is None or cap is None:
                began = cs.parse_utc(str(row["starting_at"]))
                if (now - began).total_seconds() < self.start_grace_s:
                    continue
                st.job_end(
                    _call(self.db, f"{op}.nomanifest", self._at()),
                    job=op,
                    exit_code=None,
                )
                self._settle(op)
                continue
            st.job_launch(
                _call(self.db, f"{op}.launch", self._at()),
                job=op,
                run_id=manifest.run_id,
            )
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            brief = self.runs_dir / f"{manifest.run_id}.brief.md"
            brief.write_text(
                f"# Worker brief: {manifest.session}\n\nPlan: {manifest.plan}\n"
                f"Base: {manifest.base}\n\n"
                + brief_block(self.db, manifest.campaign, manifest.session),
                encoding="utf-8",
            )
            try:
                ref = self.backend.start(
                    {
                        **manifest.body(),
                        "job": op,
                        "run_id": manifest.run_id,
                        "brief": str(brief),
                    }
                )
            except ob.BackendError as exc:
                _log("warning", "start_failed", job=op, error=str(exc))
                st.job_end(
                    _call(self.db, f"{op}.startfail", self._at()),
                    job=op,
                    exit_code=None,
                )
                self._settle(op)
                continue
            self._refs[op] = ref
            st.job_running(
                _call(self.db, f"{op}.running", self._at()),
                job=op,
                run_id=manifest.run_id,
            )

    def collect(self) -> None:
        """The beat, the outer timeout, the stop of a revoked job and the end of a dead run."""
        now = self.clock()
        for row in _rows(
            self.db,
            "SELECT * FROM jobs WHERE state = 'running'"
            " OR (state = 'starting' AND run_id IS NOT NULL) ORDER BY op",
        ):
            op = str(row["op"])
            ref = self._ref(op, row["run_id"])
            state = self.backend.poll(ref)
            if state.grew:
                st.job_beat(
                    _call(self.db, _hop("beat", f"{op}{self._now()}"), self._at()),
                    job=op,
                )
            if state.alive and self._must_stop(row, now):
                self.backend.stop(ref)
                state = self.backend.poll(ref)
            if state.alive:
                if row["state"] == "starting":
                    # AO4 R4: a fault between the backend start and job-running left a live
                    # run of a starting job; it runs.
                    st.job_running(
                        _call(self.db, f"{op}.running", self._at()),
                        job=op,
                        run_id=str(row["run_id"]),
                    )
                continue
            try:
                result = self.backend.collect(ref)
                exit_code = result.exit if result.exit is not None else state.exit
            except ob.BackendError as exc:
                _log("warning", "collect_failed", job=op, error=str(exc))
                exit_code = None
            self._finish(row, exit_code)

    def _must_stop(self, row: Mapping[str, Any], now: datetime) -> bool:
        """At the outer timeout of the manifest, or with a revoked capability."""
        op = str(row["op"])
        cap = _first(
            self.db, "SELECT state FROM job_capabilities WHERE id = ?", f"cap-{op}"
        )
        if cap is not None and cap["state"] == "revoked":
            return True
        manifest = read_manifest(self.db, op)
        limit = manifest.outer_timeout_s if manifest is not None else OUTER_TIMEOUT_S
        began = row["running_at"] or row["starting_at"]
        return (
            began is not None
            and cs.parse_utc(str(began)) + timedelta(seconds=limit) < now
        )

    def land(self) -> None:
        """The land hook (AO4 EA-22): the production tick passes none."""
        if self.lander is not None:
            self.lander()

    def render(self) -> None:
        """``NOTICE_KEY``: one notice for each move and each push-queue entry; the digests."""
        for row in _rows(
            self.db,
            "SELECT s.campaign, s.session, s.state FROM campaign_sessions s"
            " JOIN campaigns c ON c.id = s.campaign WHERE c.state = 'open'"
            " ORDER BY s.campaign, s.session",
        ):
            if row["state"] not in NOTICE_STATES:
                continue
            entity = f"{row['campaign']}/{row['session']}"
            last = _first(
                self.db,
                "SELECT MAX(id) AS id FROM transitions WHERE entity = 'campaign_session'"
                " AND entity_id = ? AND to_state = ?",
                entity,
                row["state"],
            )
            tid = int(last["id"]) if last and last["id"] is not None else 0
            key = f"orch:{row['campaign']}:{row['session']}:{row['state']}:{tid}"
            text = f"Session {row['session']} of {row['campaign']} is {row['state']}."
            self._send(NOTIFY_CLASS[row["state"]], key, text)
        try:
            queue = self.push_queue()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            _log("warning", "queue_unreadable", error=str(exc))
            queue = []
        for sha in queue:
            self._send(
                QUEUE_CLASS,
                f"orch:push:{sha}",
                f"Commit {sha} waits for your approval.",
            )
        for campaign in self._open_campaigns():
            write_digest(self.db, self.repo, campaign, now=self._now())
        self._baseline = _max_id(self.db)

    def _send(self, cls: str, key: str, text: str) -> None:
        """Claim the key, send, record the result; a failed send is logged."""
        if _first(self.db, "SELECT 1 AS n FROM notices WHERE notice_key = ?", key):
            return
        try:
            st.notice_claim(
                _call(self.db, _hop("nc", key), self._at()), key=key, subject=text
            )
        except st.StoreBad as exc:
            if exc.reason == "notice_taken":
                return
            raise
        error: str | None = None
        try:
            sent = bool(self.notify(cls, key, text))
        except Exception as exc:  # noqa: BLE001 - any send fault is logged; the tick goes on
            sent, error = False, repr(exc)
        if not sent:
            _log(
                "warning",
                "notice_failed",
                key=key,
                error=error or "send returned false",
            )
        st.notice_done(
            _call(self.db, _hop("nd", key), self._at()),
            key=key,
            state="sent" if sent else "failed",
            error=None if sent else _one_line(error or "send returned false"),
        )

    def wait(self) -> str:
        """Wait up to the tick wait; ``event`` at a new transition, else ``timeout``."""
        if self._baseline is None:
            self._baseline = _max_id(self.db)
        deadline = time.monotonic() + self.tick_wait_s
        while True:
            if _max_id(self.db) > self._baseline:
                return "event"
            left = deadline - time.monotonic()
            if left <= 0:
                return "timeout"
            time.sleep(min(self.poll_s, left))


# --- the production owners ------------------------------------------------------------------


def _tool(repo: Path, name: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run ``tools/<name>`` of ``repo`` with this Python."""
    return subprocess.run(
        [sys.executable, str(Path(repo) / "tools" / name), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        cwd=str(repo),
    )


def _first_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0] if lines else "no_output"


def _quota_verdict(stdout: str) -> str | None:
    """The ``verdict`` of the last JSON line of ``admit``, else ``None``."""
    for line in reversed(
        [line.strip() for line in stdout.splitlines() if line.strip()]
    ):
        try:
            answer = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(answer, dict) and isinstance(answer.get("verdict"), str):
            return answer["verdict"]
        return None
    return None


def quota_owner(repo: Path, db: Path) -> Callable[[str], str | None]:
    """The quota owner: ``orch_quota.py admit --kind <kind>``.

    ``admit`` exits 0 with each verdict, so the owner reads the JSON ``verdict``: ``allow``
    admits; each other verdict, and an answer with no verdict, refuses (AO4 EA-27). A non-zero
    exit refuses with the first line of the answer.
    """

    def ask(kind: str) -> str | None:
        done = _tool(repo, "orch_quota.py", "--db", str(db), "admit", "--kind", kind)
        if done.returncode != 0:
            return _first_line(done.stdout or done.stderr)
        verdict = _quota_verdict(done.stdout or "")
        if verdict is None:
            return f"quota_unreadable: {_first_line(done.stdout or done.stderr)}"
        return None if verdict == "allow" else verdict

    return ask


def grant_owner(repo: Path) -> Callable[[str], str | None]:
    """The grant owner: ``run_parameters.py verify exec_start --plan <slug>``.

    ``job_start`` gives the plan folder; ``verify`` takes the slug, the last part of the
    folder (AO4 EA-27).
    """

    def ask(plan: str) -> str | None:
        slug = _norm(plan).rstrip("/").rsplit("/", 1)[-1]
        done = _tool(
            repo,
            "run_parameters.py",
            "--repo",
            str(repo),
            "verify",
            "exec_start",
            "--plan",
            slug,
        )
        return None if done.returncode == 0 else _first_line(done.stdout or done.stderr)

    return ask


def notify_owner(repo: Path) -> Callable[[str, str, str], bool]:
    """The notice sender: ``agent_notify.py send``."""

    def send(cls: str, key: str, text: str) -> bool:
        done = _tool(
            repo, "agent_notify.py", "send", "--class", cls, "--text", f"{text} ({key})"
        )
        return done.returncode == 0

    return send


#: A commit line of ``orch_ledger.py push-queue``: ``<sha> [<record>...] | <subject>``.
_QUEUE_SHA_RE = re.compile(r"[0-9a-f]{7,40}")


def queue_owner(repo: Path, db: Path) -> Callable[[], list[str]]:
    """The push queue of the ledger: the sha of each commit line.

    ``push-queue`` exits 3 (``EXIT_REFUSED``) while a record blocks the push, and it still
    lists each waiting commit; each of them still waits for the human, so the owner reads the
    commit lines of exit 0 and exit 3 (AO4 EA-27).

    Raises:
        OSError: another exit; the message is the first line of the answer.
    """

    def read() -> list[str]:
        done = _tool(
            repo, "orch_ledger.py", "push-queue", "--db", str(db), "--repo", str(repo)
        )
        if done.returncode not in (cs.EXIT_OK, cs.EXIT_REFUSED):
            raise OSError(_first_line(done.stdout or done.stderr))
        found: list[str] = []
        for line in (done.stdout or "").splitlines():
            words = line.strip().split(" ")
            if len(words) >= 2 and "|" in words and _QUEUE_SHA_RE.fullmatch(words[0]):
                found.append(words[0])
        return found

    return read


def launch_detached(argv: list[str]) -> int:
    """Start one decision session and return at once (a new process group, no window)."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    subprocess.Popen(  # noqa: S603 - a fixed command line of decision_argv
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    return 0


def production_engine(
    db: Path, repo: Path, *, tick_wait_s: float = TICK_WAIT_S
) -> Engine:
    """The engine of ``ENGINE_TASK`` with the real owners and ``SubscriptionP``."""
    runs = db.parent / "orch-runs"
    return Engine(
        db,
        repo,
        backend=ob.SubscriptionP(repo, db, runs_dir=runs),
        notify=notify_owner(repo),
        launch=launch_detached,
        quota=quota_owner(repo, db),
        push_queue=queue_owner(repo, db),
        halt_path=halt_path_of(repo),
        runs_dir=runs,
        tick_wait_s=tick_wait_s,
    )


# --- the orch.py engine verbs -----------------------------------------------------------------


def _stored(db: Path, op: str) -> str | None:
    """The stored output of an operation key, or None."""
    row = _first(db, "SELECT output FROM orch_ops WHERE op = ?", op)
    return None if row is None else str(row["output"])


def _say(line: str) -> None:
    st.emit(line)


def run_verb(args: Any) -> int:
    """Run one ``orch.py`` engine verb: 0 for a result, 1 for a refusal."""
    verb = str(args.verb)
    try:
        return _VERBS[verb](args)
    except st.StoreBad as exc:
        _say(exc.reason)
        if exc.detail:
            _log("warning", "verb_refused", verb=verb, detail=exc.detail)
        return 1
    except cs.Refusal as exc:
        _say(exc.error)
        return 1
    except cs.StoreBusy as exc:
        _say("store_busy")
        _log("warning", "store_busy", verb=verb, error=str(exc))
        return 1
    except (sqlite3.Error, OSError) as exc:
        _say(f"{verb}_bad:io")
        _log("error", "verb_io", verb=verb, error=str(exc))
        return 1


def _guarded(
    args: Any, campaign: str, op: str, mapped: Callable[[str], str] = str
) -> str | None:
    """A repeated key gives its first output; a stale revision gives ``stale_rev``.

    Returns the line to print and stop with, or None to go on.
    """
    first = _stored(Path(args.db), op)
    if first is not None:
        return mapped(first)
    if status_rev(args.db, campaign) != args.rev:
        return "stale_rev"
    return None


def _admission_open(db: Path | str, op: str) -> bool:
    """Whether an active job lacks its manifest or its capability (AO4 R3)."""
    row = _first(db, "SELECT state, manifest_sha256 FROM jobs WHERE op = ?", op)
    if row is None or row["state"] not in ACTIVE_JOB_STATES:
        return False
    if row["manifest_sha256"] is None:
        return True
    return (
        _first(db, "SELECT 1 AS one FROM job_capabilities WHERE id = ?", f"cap-{op}")
        is None
    )


def _v_job_start(args: Any) -> int:
    op = str(args.key)

    def mapped(text: str) -> str:
        return text.replace("job_admitted", "start_admitted", 1)

    first = _stored(Path(args.db), op)
    resume = (
        first is not None
        and first.startswith("job_admitted")
        and _admission_open(args.db, op)
    )
    repo = Path(args.repo).resolve()
    db = Path(args.db)
    if resume:
        # AO4 R3: the admission of this key passed HALT, the quota and the grant before its
        # interruption; the repeat writes only its missing manifest or capability.
        out = _admit_job(
            db=db,
            repo=repo,
            campaign=args.campaign,
            session=args.session,
            kind=args.kind,
            op=op,
            plan=args.plan,
            base=args.base,
            claims=_json_list(args.claims, "claims"),
            inputs=_json_list(args.inputs, "inputs"),
            now=None,
            stall_s=STALL_S,
            outer_timeout_s=OUTER_TIMEOUT_S,
            cap_margin_s=CAP_MARGIN_S,
        )
        _say(out)
        return 0 if out.startswith("start_admitted") else 1
    early = _guarded(args, args.campaign, op, mapped)
    if early is not None:
        _say(early)
        return 1 if early == "stale_rev" else 0
    out = job_start(
        db=db,
        repo=repo,
        campaign=args.campaign,
        session=args.session,
        kind=args.kind,
        op=op,
        plan=args.plan,
        base=args.base,
        claims=_json_list(args.claims, "claims"),
        inputs=_json_list(args.inputs, "inputs"),
        quota=quota_owner(repo, db),
        grant=grant_owner(repo),
    )
    _say(out)
    return 0 if out.startswith("start_admitted") else 1


def _json_list(text: str, name: str) -> list[str]:
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise st.StoreBad(f"store_bad:{name}", "not JSON") from exc
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise st.StoreBad(f"store_bad:{name}", "not a JSON list of paths")
    return value


def _v_note(args: Any) -> int:
    op = f"note:{args.key}"
    early = _guarded(args, args.campaign, op)
    if early is not None:
        _say(early)
        return 1 if early == "stale_rev" else 0
    _say(
        st.note_add(
            st.Call(str(args.db), op, None),
            campaign=args.campaign,
            session=args.session,
            kind=args.kind,
            text=args.text,
        )
    )
    return 0


def _v_job_stop(args: Any) -> int:
    """Revoke the capability; the tick stops the run at its next collect (AO4 EA)."""
    op = f"job-stop:{args.key}"
    row = _first(args.db, "SELECT campaign FROM jobs WHERE op = ?", args.job)
    if row is None:
        _say("job_stop_bad:job")
        return 1
    early = _guarded(args, str(row["campaign"]), op)
    if early is not None:
        _say(early)
        return 1 if early == "stale_rev" else 0
    _say(st.cap_revoke(st.Call(str(args.db), op, None), cap_id=f"cap-{args.job}"))
    return 0


def _v_campaign_start(args: Any) -> int:
    op = f"campaign-start:{args.key}"
    first = _stored(Path(args.db), op)
    if first is not None:
        _say(first)
        return 0
    _say(
        st.campaign_open(
            st.Call(str(args.db), op, None),
            charter=args.charter,
            session=args.session,
            message=args.message,
            repo=Path(args.repo).resolve(),
        )
    )
    return 0


def _campaign_verb(write: Callable[..., str], name: str) -> Callable[[Any], int]:
    def run(args: Any) -> int:
        op = f"{name}:{args.key}"
        early = _guarded(args, args.campaign, op)
        if early is not None:
            _say(early)
            return 1 if early == "stale_rev" else 0
        _say(write(st.Call(str(args.db), op, None), campaign=args.campaign))
        return 0

    return run


def _v_status(args: Any) -> int:
    rev = status_rev(args.db, args.campaign)
    camp = _first(args.db, "SELECT * FROM campaigns WHERE id = ?", args.campaign)
    if camp is None:
        _say("status_bad:campaign")
        return 1
    sessions = _rows(
        args.db,
        "SELECT session, state, kind FROM campaign_sessions WHERE campaign = ?"
        " ORDER BY session",
        args.campaign,
    )
    jobs = _rows(
        args.db,
        "SELECT op, session, kind, state, run_id, attempt, claims_json FROM jobs"
        " WHERE campaign = ? ORDER BY op",
        args.campaign,
    )
    if args.json:
        print(
            json.dumps(
                {"rev": rev, "campaign": camp, "sessions": sessions, "jobs": jobs},
                default=str,
            )
        )
        return 0
    _say(f"rev {rev}")
    _say(
        f"campaign {args.campaign} {camp['state']}"
        + (" paused" if camp.get("paused") else "")
    )
    for s in sessions:
        _say(f"session {s['session']} {s['state']} {s['kind']}")
    for j in jobs:
        _say(
            f"job {j['op']} {j['session']} {j['kind']} {j['state']} {j['run_id'] or '-'}"
        )
    return 0


def _ledger(argv: list[str]) -> int:
    from tools import orch_ledger

    return int(orch_ledger.main(argv))


def _v_digest(args: Any) -> int:
    return _ledger(
        [
            "digest",
            "--db",
            str(args.db),
            "--campaign",
            args.campaign,
            "--repo",
            str(args.repo),
        ]
    )


def _v_review(args: Any) -> int:
    return _ledger(
        [
            "answer",
            "--db",
            str(args.db),
            "--session",
            args.session,
            "--message",
            args.message,
            "--repo",
            str(args.repo),
        ]
    )


def _v_tick(args: Any) -> int:
    """``ENGINE_TASK``: take ``LEASE``, then tick once or until no campaign is open."""
    db = Path(args.db) if args.db else Path(cs.PRODUCTION_DB)
    repo = Path(args.repo).resolve()
    try:
        lease = os_lease.acquire(
            db.parent / "orch-engine.lease",
            wait_s=0,
            body=json.dumps({"pid": os.getpid()}).encode("utf-8"),
            record=False,
        )
    except os_lease.Busy:
        _say("lease_busy")
        return 0
    try:
        pid = os.getpid()
        identity = st.process_identity(pid)
        if identity is None:
            _say("lease_bad:identity")
            return 1
        holder = f"engine-{pid}"
        st.lease_take(
            st.Call(str(db), _uop("lease"), None),
            holder=holder,
            pid=pid,
            created_at=identity[0],
            boot_id=identity[1],
        )
        _say(f"lease_ok {holder}")
        engine: Engine | None = None
        while True:
            if not _rows(db, "SELECT id FROM campaigns WHERE state = 'open'"):
                _say("tick_idle")
                return 0
            if engine is None:
                engine = production_engine(
                    db, repo, tick_wait_s=0.0 if args.once else TICK_WAIT_S
                )
            engine.tick()
            if args.once:
                _say("tick_done")
                return 0
    finally:
        os_lease.release(lease)


_VERBS: dict[str, Callable[[Any], int]] = {
    "job-start": _v_job_start,
    "note": _v_note,
    "job-stop": _v_job_stop,
    "campaign-start": _v_campaign_start,
    "status": _v_status,
    "digest": _v_digest,
    "review": _v_review,
    "pause": _campaign_verb(st.campaign_pause, "pause"),
    "resume": _campaign_verb(st.campaign_resume, "resume"),
    "campaign-stop": _campaign_verb(st.campaign_close, "campaign-stop"),
    "tick": _v_tick,
}
