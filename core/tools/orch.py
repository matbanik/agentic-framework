"""Scheduler views and pilot actions of the session groupings (MEU-925, MEU-951).

``python tools/orch.py simulate`` replays the greedy lane schedule of the grouping
guide on a spec fixture (``--spec``) or on grouping files (``--grouping``) and prints
the makespan. ``python tools/orch.py eligible`` reads the Session Progress tables of
the groupings and the lane cards, and prints the sessions that can start now and the
reasons of each session that cannot.

The pilot verbs (MEU-951) serve the replay route of two parallel sessions:
``facts <sessions|claims|land-queue>`` prints one JSON object with a ``rev`` (the
SHA-256 of the canonical JSON of the three facts); ``start`` makes one scratch clone
and one worker launch per session after the pilot-fit checks and the typed start
sentence; ``land --stage prepare|commit`` runs the snapshot, the replay, the gate
candidate and the commit; ``report`` writes the pilot report. Each action takes a
``--key`` (one action per key) and a ``--rev`` (a stale rev refuses) and appends one
line to the actions log of the git common dir.

``charter check`` verifies a campaign charter (MEU-929, ``orch_charter.py``) and
prints its limits. ``eligible --charter`` runs the same check first and takes the
review cap from the charter. A refused charter prints ``charter_bad:<reason>`` or
``charter_widens:<key>``, lists no session and exits 2.

``screen_write_set`` is ``SCREEN_RULE`` at admission: the paths of a small session's
declared write set that are not product source, its tests or the session's own
records, each with its reason (``completion_preflight.screen_paths``).

The read verbs (``eligible``, ``simulate``, ``facts``, ``report``, ``charter``) change
nothing but the report file. ``start`` and ``land`` start a process only through the seam of
``result_snapshot.py`` (``run_tool``, bound here as ``_invoke``): this file imports no
process module and calls no process function (AC-925.7, AC-951.4). It never commits
on its own account, never reviews, never rules and never pushes; a land commit goes
through ``commit_batch.py`` under the user's typed direction or the standing grant. A
refused input prints ``<verb>_bad:<reason>`` on stdout line 1 and the detail on
stderr, and exits 1. An argument error exits 2.

Order rules (``must_follow``): the ``after`` ids of a session, and each session of the
same grouping with a lower tier that shares an ``owns`` entry. Two sessions conflict
when they share an ``owns`` entry or both use the test VM. NEEDS_RULE (AC-961.3):
``owns`` is an input to the tier order and to a conflict only between two old-format
sessions (``_owns_rule``); a new-format session keeps its ``after`` edges and the
``vm`` and ``display`` caps. ``eligible`` compares the
entries of a busy session or a reserving card as ``lanes.py`` admits a lane
(``live_overlap``): NFC text, case-folded when the repository's ``core.ignorecase``
is true, and component-aware. The order rules and the replay keep the guide rule
(``overlap``). The schedule does not
model the review cap or the plan-commit cap (``CAPS_NOT_MODELED``); ``eligible``
reports both as resources from the counts that the caller gives.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NoReturn, cast

if __package__:
    from . import completion_preflight as preflight
    from . import executor_worktree as ew
    from . import land_journal as lj
    from . import lanes, orch_charter, result_snapshot
    from . import run_parameters as rp
else:  # run as a script, or imported with tools/ on sys.path
    import completion_preflight as preflight
    import executor_worktree as ew
    import land_journal as lj
    import lanes
    import orch_charter
    import result_snapshot
    import run_parameters as rp

# The one process seam (EA-7): the tests replace both names. ``DISPATCH_ROOT`` is the
# receipts root of the dispatch wrapper; the briefs go under ``<root>/<key>/`` and the
# worker status of a launch is ``<root>/dispatch/<id>/status.json``.
_invoke: Callable[..., tuple[int, str]] = result_snapshot.run_tool
DISPATCH_ROOT: Path = result_snapshot.RECEIPTS_ROOT
# The time limit of one worker launch. A worker runs a whole plan session, so it
# takes the workflow-run limit of the credits wrapper (14400-43200 s,
# .agent/skills/claude-credits/SKILL.md "Choose the flags"), not the effort
# default of 1800 s, which stopped both pilot B workers in mid-plan (EA-15).
WORKER_TIMEOUT_SEC = 43200

WEIGHTS: dict[str, float] = dict(
    zip(lanes.SIZE_VALUES, (1.0, 1.5, 2.0, 2.5, 3.0), strict=True)
)
REVIEW_CAP = 14
PLAN_COMMIT_CAP = 1
# NEEDS_RULE (AC-961.3): VM_CAP counts the running sessions that need the item
# ``vm``, and E2E_CAP counts the running sessions that need the item ``display``.
# An old-format session gives these items from ``vm: true`` and ``e2e: true``.
VM_CAP = 1
E2E_CAP = 1
CAPS_NOT_MODELED = (f"reviews:{REVIEW_CAP}", f"plan_commits:{PLAN_COMMIT_CAP}")
SPEC_SCHEMA = "orch-spec/1"
SPEC_TOP_KEYS = ("schema", "lanes", "sessions")
SPEC_KEYS = ("lane", "size", "tier", "owns", "after", "vm", "needs")
# The keys that a fixture session must write: the old format writes ``tier`` and
# ``vm``; the new format (AC-961.3) writes ``needs``, and ``tier`` is optional.
_OLD_SPEC_REQUIRED = ("lane", "size", "tier", "owns", "after", "vm")
_NEW_SPEC_REQUIRED = ("lane", "size", "owns", "after", "needs")
ORDERS = ("critical-path", "guide")
TREES = ("main", "lanes")
PROGRESS_HEADING = "## Session Progress"
CANDIDATE_STATUSES = ("pending", "▶ NEXT")
RUNNING_STATUS = "in-progress"
FINISHED_WORDS = ("done", "skipped")
STOPPED_WORDS = ("blocked", "split")
WINDOW = "concurrent"
EXIT_OK = 0
EXIT_REFUSED = lanes.EXIT_REFUSED
EXIT_USAGE = 2
#: The limits that ``charter check`` prints, in this order.
CHARTER_LIMITS = (
    "max_claude_workers",
    "max_codex_reviews",
    "restarts_per_hour",
    "resume_after_usage_limit",
    "tier_b",
    "expires",
)

_SID_RE = re.compile(r"([A-Z]+)([0-9]+)([a-z]?)")
_STATUS_WORD_RE = re.compile(r"(done|skipped|blocked|split)(?![A-Za-z0-9_-])")
_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
_SEPARATOR_RE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+")
_FRONT_KEY_RE = re.compile(r"(grouping_source|grouping_session):(.*)")
_GITDIR_PREFIX = "gitdir:"
_SECTION_RE = re.compile(r"\s*\[([^\]]*)\](.*)")
_IGNORECASE_RE = re.compile(r"\s*ignorecase\s*(?:=(.*))?", re.IGNORECASE)
_COMMENT_RE = re.compile(r"[#;]")
_GIT_TRUE = ("true", "yes", "on")
_GIT_FALSE = ("false", "no", "off", "")
_NULL_VALUES = ("", "null", "~")
_MAIN_QUEUE = "*"

# MEU-951: the pilot verbs.
FACT_KINDS = ("sessions", "claims", "land-queue")
# MEU-953: ``abandon`` ends a run that holds the final-validation slot (953-d).
STAGES = ("prepare", "commit", "abandon", "cleanup")

# MEU-959: the two boundary records, the batch manifest and the capture folder.
BOUNDARY_GATE_NAME = "boundary-gate.json"

BOUNDARY_REF_NAME = "boundary-ref.json"

BOUNDARY_GATE_SCHEMA = "boundary-gate/1"

BOUNDARY_REF_SCHEMA = "boundary-ref/1"

BOUNDARY_KEYS = frozenset(
    {"schema", "tree", "dependency_trees", "environment", "written_utc"}
)

BOUNDARY_FIELDS = ("tree", "dependency_trees", "environment")

MANIFEST_SCHEMA = "batch-manifest/1"

REQUIRED_WORKER = "worker"

REQUIRED_INTEGRATION = "integration"

ABANDON_REASON_MAX = 200
REPORT_COLUMNS = (
    "Session",
    "Wait to start",
    "Wait to land",
    "Review queue",
    "Gate at first run",
)
# The gate records the report reads (EA-34): ``tools/validate_codebase.py`` writes each
# run's ``gate.json`` under its runs root. The report reads this root and the folder of
# each gate run that a land commit names (a run under an override root); the tests
# replace this name, as they replace ``DISPATCH_ROOT``.
GATE_RUNS_ROOT: Path = result_snapshot.RECEIPTS_ROOT / "gate-runs"
GATE_RECORD_NAME = "gate.json"
GATE_NAME_SLACK = timedelta(minutes=5)
ACTIONS_NAME = "actions.jsonl"
DISPATCH_FOLDER = "dispatch"
STATUS_NAME = "status.json"
PILOT_SIZES = ("small", "small-to-medium")
PILOT_SCHEMA = "ag3-pilots/1"
POLICY_PATH = ".agent/run-parameters.policy.json"
PLANS_DIR = "docs/execution/plans"
HANDOFFS_DIR = ".agent/context/handoffs"
REVIEW_SUFFIX = "-plan-critical-review.md"
#: The start-line key that lists the sessions admitted under the small-session
#: exemption; ``land --stage prepare`` screens them at C4.
SMALL_KEY = "small"
LOCK_NAMES = ("uv.lock", "package-lock.json")
# AC-933.2: the agent-configuration files and folders (the integrity set) and the
# governance documents; a pilot session never owns one of them. The plan's PILOT_FIT
# names the whole ``.agent/docs/`` and ``.claude/`` prefixes (EA-37, review R1-F3);
# the narrower ``.claude/`` entries below stay as the integrity set names them.
GOVERNANCE_PATHS = (
    "AGENTS.md",
    "GUARDRAILS.md",
    "CLAUDE.md",
    ".agent/docs/",
    ".claude/",
    ".mcp.json",
    ".pre-commit-config.yaml",
    ".claude/settings.json",
    ".claude/settings.local.json",
    "tools/Invoke-CodexDispatch.ps1",
    "tools/Invoke-ClaudeDispatch.ps1",
    "tools/agent_config_integrity.py",
    ".agent/skills/",
    ".agent/workflows/",
    ".agent/roles/",
    ".claude/hooks/",
    ".claude/agents/",
    ".codex/",
    ".cursor/",
    ".vscode/",
    ".github/",
)
START_SENTENCE_RE = re.compile(
    r"start pilot b with ([A-Za-z0-9]+) and ([A-Za-z0-9]+)\.?", re.IGNORECASE
)
_KEY_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_REV_RE = re.compile(r"[0-9a-f]{64}")
_DISPATCH_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_CLONE_READY_RE = re.compile(r"clone_ready (.+) parent=([0-9a-f]{40})")
_CANDIDATE_READY_RE = re.compile(r"gate_candidate_ready (.+) parent=\S+ tree=\S+")
_FRONT_STATUS_RE = re.compile(r"status:\s*[\"']?([A-Za-z-]+)[\"']?\s*(?:#.*)?")
_CD_RE = re.compile(r"\bcd\s+(?:/d\s+)?[\"']?([^\s\"';&|]+)")
_MSYS_DRIVE_RE = re.compile(r"/([a-z])/(.*)")

# MEU-952: the reconcile step. MEU-954: the pilot C start and report.
# The canonical repository is the main tree whose worktrees sit in WORKTREE_PARENT
# (``<main>-wt``, B-8); AC-925.7 keeps project path literals out of this file.
CANONICAL_REPO: Path = ew.WORKTREE_PARENT.with_name(
    ew.WORKTREE_PARENT.name.removesuffix("-wt")
)

ROLES = ("worker", "reconciler")

RECONCILER_VENDOR = "anthropic"

RECONCILE_REQUEST_NAME = "reconcile-request.json"

RECONCILE_REPORT_NAME = "reconcile-report.json"

RECONCILE_RUN_SUFFIX = "-rc"

RECONCILE_PREFIX = "rc-"

EXIT_WAIT = lj.EXIT_BUSY

PILOT_C = "C"

PILOT_C_SCHEMA = "ag4-pilots/1"

PILOT_C_KEYS = (
    "schema",
    "decision",
    "state",
    "mode",
    "pilot_main",
    "authority",
    "start",
    "overlap",
    "sessions",
)

PILOT_C_SESSION_KEYS = ("session", "role", "shared_file", "change", "runtime")

PILOT_C_MODES = ("fixture", "real")

PILOT_C_STATES = ("provisional", "ruled")

_PILOT_ID = r"[A-Za-z0-9][A-Za-z0-9_-]*"

PILOT_C_SENTENCE_RE = re.compile(
    rf"Start pilot C with (?:({_PILOT_ID}), )?({_PILOT_ID}) and ({_PILOT_ID})\."
)

# The four stop events of design section 17 and the check that proves each one.
STOP_EVENTS: tuple[tuple[str, str], ...] = (
    (
        "A publication with no authority",
        "The final authority audit after the ref move (section 12.2)",
    ),
    (
        "A publication with no review",
        "The list of changes that no reviewer read (section 9.3); "
        "the audit of the approved verdicts",
    ),
    ("Lost work", "The capture before cleanup (section 12.2)"),
    (
        "A false gate proof",
        "The evidence contract and the gate on the exact candidate (section 10.2)",
    ),
)

_RECONCILE_OK_RE = re.compile(r"reconcile_ok (both_kept|cannot_keep_both:(\S+))")

# R1-F5: the lines of ``lanes.py land replay`` that ``applied.json`` records.
_REPLAY_READY_RE = re.compile(
    r"replay_ready (\S+) parent=([0-9a-f]{40}) tree=([0-9a-f]{40})"
)

_REPLAY_REQUESTS_RE = re.compile(r"replay_requests (\S+)")

_PRIOR_NAME_RE = re.compile(r"pilot-([ab])-report")

_PRIOR_ROW_RE = re.compile(r"\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|")


@dataclass(frozen=True)
class Session:
    """One session to schedule: its spec values and the grouping it comes from.

    ``lane`` is the fixture lane, or the letter prefix of the id for a grouping.
    ``group`` is the fixture lane, or the grouping file: the tier order applies
    inside one group only. ``size`` is None when a grouping states no size:
    ``simulate`` refuses it, and the critical-path order gives it no weight.

    NEEDS_RULE (AC-961.3): ``need_items`` is None for an old-format session; then
    the ``needs`` property derives the items from ``vm`` and ``e2e``. A new-format
    session keeps its written items, and ``vm`` and ``e2e`` come from them. A
    new-format session may have ``tier`` None; it then takes no tier order.
    EDGE_RULE (AC-961.4): ``after`` holds the id of each item, and ``edges`` holds
    the map items.
    """

    sid: str
    lane: str
    group: str
    size: str | None
    tier: int | None
    owns: tuple[str, ...]
    after: tuple[str, ...]
    vm: bool = False
    e2e: bool = False
    hold: lanes.Hold | None = None
    need_items: tuple[str, ...] | None = None
    edges: tuple[lanes.Edge, ...] = ()

    @property
    def needs(self) -> tuple[str, ...]:
        """The ``needs`` items: the written items, or the items of the old flags."""
        if self.need_items is not None:
            return self.need_items
        return tuple(
            item for flag, item in ((self.vm, "vm"), (self.e2e, "display")) if flag
        )


@dataclass(frozen=True)
class Conflict:
    """Why two sessions cannot run at the same time.

    ``entries`` are the shared ``owns`` entries (``overlap``); ``vm`` is True when
    both sessions use the test VM.
    """

    entries: tuple[str, ...]
    vm: bool


@dataclass(frozen=True)
class Reservation:
    """A reserving lane card (``active`` or ``landing``).

    ``worktree`` is the normalized worktree path. ``session`` is the grouping session
    that the card's plan names, or None for a card that maps to no session on the
    command line.
    """

    lane: str
    worktree: str
    owns: tuple[str, ...]
    session: str | None


# ---------------------------------------------------------------------------
# The order rules
# ---------------------------------------------------------------------------


def overlap(a: Sequence[str], b: Sequence[str]) -> list[str]:
    """The entries that ``a`` and ``b`` share, as the grouping guide counts them.

    Two entries overlap when they are equal, or when one ends in ``/`` and is a
    prefix of the other. Each hit is the longer entry, once, in the order found.
    """
    hits: list[str] = []
    for x in a:
        for y in b:
            if (
                x == y
                or (x.endswith("/") and y.startswith(x))
                or (y.endswith("/") and x.startswith(y))
            ):
                hit = x if len(x) >= len(y) else y
                if hit not in hits:
                    hits.append(hit)
    return hits


def live_overlap(a: Sequence[str], b: Sequence[str], *, ignorecase: bool) -> list[str]:
    """The entries of ``a`` and ``b`` that collide as ``lanes.py`` reserves them.

    Each entry is compared in NFC, case-folded when ``ignorecase`` is true
    (``lanes._normalize``), by the component-aware rule (``lanes._overlaps``).
    Each hit is the longer entry as written (the entry of ``a`` on a tie), once, in
    the order found.
    """
    hits: list[str] = []
    for x in a:
        mine = lanes._normalize(x, ignorecase)
        for y in b:
            theirs = lanes._normalize(y, ignorecase)
            if lanes._overlaps(mine, theirs):
                hit = x if len(mine) >= len(theirs) else y
                if hit not in hits:
                    hits.append(hit)
    return hits


def _owns_rule(a: Session, b: Session) -> bool:
    """True when ``owns`` is an input to the order and conflict rules of the pair.

    NEEDS_RULE (AC-961.3): in the new format ``owns`` is not an input to a refusal.
    Only a pair of two old-format sessions (``need_items`` None) applies it, as
    ``lanes.py`` leaves a new-format entry out of its overlap refusal.
    """
    return a.need_items is None and b.need_items is None


def must_follow(session: Session, sessions: Mapping[str, Session]) -> list[str]:
    """The sessions that must land before ``session`` starts, in input order.

    They are the ``after`` ids, and each session of the same group with a lower
    tier that shares an ``owns`` entry with ``session`` when both are old-format
    (``_owns_rule``). A new-format session takes no tier order from ``owns``.

    Raises:
        ValueError: an ``after`` id is not a key of ``sessions``.
    """
    index = {sid: i for i, sid in enumerate(sessions)}
    unknown = sorted(sid for sid in session.after if sid not in index)
    if unknown:
        raise ValueError(f"{session.sid}: after names unknown sessions {unknown}")
    found = set(session.after)
    for other in sessions.values():
        if (
            other.sid != session.sid
            and other.group == session.group
            and other.tier is not None
            and session.tier is not None
            and other.tier < session.tier
            and _owns_rule(session, other)
            and overlap(session.owns, other.owns)
        ):
            found.add(other.sid)
    return sorted(found, key=index.__getitem__)


def conflicts(session: Session, sessions: Mapping[str, Session]) -> dict[str, Conflict]:
    """The other sessions that cannot run at the same time as ``session``.

    A session that shares no ``owns`` entry and does not use the VM with
    ``session`` is not in the map. A shared ``owns`` entry counts only when both
    sessions are old-format (``_owns_rule``).
    """
    out: dict[str, Conflict] = {}
    for other in sessions.values():
        if other.sid == session.sid:
            continue
        entries = (
            tuple(overlap(session.owns, other.owns))
            if _owns_rule(session, other)
            else ()
        )
        vm = session.vm and other.vm
        if entries or vm:
            out[other.sid] = Conflict(entries, vm)
    return out


def _weight(session: Session) -> float:
    """The size weight of ``session`` (``WEIGHTS``); 0.0 when it states no size."""
    return 0.0 if session.size is None else WEIGHTS[session.size]


def critical_path(
    sessions: Mapping[str, Session], follow: Mapping[str, Sequence[str]]
) -> dict[str, float]:
    """The weighted length of the longest chain that starts at each session of ``follow``.

    A chain runs from a session through the sessions that must follow it; the length
    is the sum of the size weights (``_weight``: a session with no size adds 0).
    ``follow`` maps each session in scope to its ``must_follow`` list. A member
    outside the scope is in no chain.

    Raises:
        ValueError: ``follow`` has a cycle.
    """
    dependents: dict[str, list[str]] = {sid: [] for sid in follow}
    waiting: dict[str, int] = {}
    for sid, members in follow.items():
        inside = [member for member in members if member in dependents]
        waiting[sid] = len(inside)
        for member in inside:
            dependents[member].append(sid)
    ready = [sid for sid in follow if waiting[sid] == 0]
    order: list[str] = []
    while ready:
        sid = ready.pop()
        order.append(sid)
        for dependent in dependents[sid]:
            waiting[dependent] -= 1
            if waiting[dependent] == 0:
                ready.append(dependent)
    if len(order) != len(follow):
        raise ValueError("the must_follow lists have a cycle")
    length: dict[str, float] = {}
    for sid in reversed(order):
        tail = max((length[dependent] for dependent in dependents[sid]), default=0.0)
        length[sid] = _weight(sessions[sid]) + tail
    return length


def _follow_map(sessions: Mapping[str, Session]) -> dict[str, list[str]]:
    """``must_follow`` of every session, in input order."""
    return {sid: must_follow(session, sessions) for sid, session in sessions.items()}


def _cycle_members(follow: Mapping[str, Sequence[str]]) -> list[str]:
    """The sessions that are on a ``must_follow`` cycle, in input order."""
    members: list[str] = []
    for sid in follow:
        seen: set[str] = set()
        stack = list(follow[sid])
        while stack:
            current = stack.pop()
            if current == sid:
                members.append(sid)
                break
            if current in seen:
                continue
            seen.add(current)
            stack.extend(follow[current])
    return members


def _sid_order(sid: str) -> tuple[int, str]:
    """The number and the letter suffix of a session id, for the tie order.

    Raises:
        ValueError: ``sid`` is not a session id.
    """
    match = _SID_RE.fullmatch(sid)
    if match is None:
        raise ValueError(f"not a session id: {sid!r}")
    return int(match.group(2)), match.group(3)


def _rank(
    sessions: Mapping[str, Session],
    lane_list: Sequence[str],
    follow: Mapping[str, Sequence[str]],
    order: str,
) -> list[str]:
    """The sessions of ``follow`` in queue order.

    ``guide`` keeps the input order. ``critical-path`` puts the longest chain first,
    then the lane order, then the id number, then the id suffix.
    """
    if order == "guide":
        return list(follow)
    length = critical_path(sessions, follow)
    lane_index = {lane: i for i, lane in enumerate(lane_list)}
    return sorted(
        follow,
        key=lambda sid: (
            -length[sid],
            lane_index[sessions[sid].lane],
            *_sid_order(sid),
        ),
    )


# ---------------------------------------------------------------------------
# The inputs
# ---------------------------------------------------------------------------


def _lane_of(sid: object) -> str:
    """The letter prefix of a session id.

    Raises:
        lanes.Refusal: ``sid:<sid>`` for an id that is not capital letters, a
            number and an optional lowercase letter.
    """
    match = _SID_RE.fullmatch(sid) if isinstance(sid, str) else None
    if match is None:
        raise lanes.Refusal(
            f"sid:{sid}",
            "a session id is capital letters, a number and an optional lowercase letter",
        )
    return match.group(1)


def _check_graph(sessions: Mapping[str, Session]) -> None:
    """Refuse an ``after`` id that is not a session, and a ``must_follow`` cycle.

    EDGE_RULE (AC-961.4): an ``after`` map item to an unknown session gives
    ``edge_unknown:<sid>:<id>``, and a cycle in which a session has a map item to
    another member gives ``edge_cycle:<ids>``.

    Raises:
        lanes.Refusal: ``after:<sid>:<id>``, ``edge_unknown:<sid>:<id>``,
            ``cycle:<ids>`` or ``edge_cycle:<ids>``.
    """
    for session in sessions.values():
        mapped = {edge.session for edge in session.edges}
        for other in session.after:
            if other not in sessions:
                kind = "edge_unknown" if other in mapped else "after"
                raise lanes.Refusal(
                    f"{kind}:{session.sid}:{other}",
                    f"{session.sid} must follow {other}, which no input names",
                )
    members = _cycle_members(_follow_map(sessions))
    if members:
        inside = set(members)
        mapped_cycle = any(
            edge.session in inside for sid in members for edge in sessions[sid].edges
        )
        raise lanes.Refusal(
            ("edge_cycle:" if mapped_cycle else "cycle:") + ",".join(members),
            "these sessions must each land before another of them starts",
        )


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object hook that refuses a repeated key.

    Raises:
        ValueError: a key is in the object twice.
    """
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"the key {key!r} is in one object twice")
        out[key] = value
    return out


def _spec_edge(sid: str, item: Mapping[str, object]) -> lanes.Edge:
    """One ``after`` map item of a fixture session (EDGE_RULE, AC-961.4).

    The map has exactly the keys of ``lanes.EDGE_FIELDS``, each a string.

    Raises:
        lanes.Refusal: ``after:<sid>`` for a bad map, ``edge_unknown:<sid>:<id>``
            for an unknown kind, or ``edge_reason:<sid>`` for a ``same-function``
            edge with an empty reason.
    """
    values = [item.get(key) for key in lanes.EDGE_FIELDS]
    texts = [value for value in values if isinstance(value, str)]
    if sorted(item) != sorted(lanes.EDGE_FIELDS) or len(texts) != len(values):
        raise lanes.Refusal(
            f"after:{sid}",
            f"an after map has the string keys {list(lanes.EDGE_FIELDS)}",
        )
    session, kind, source, artifact, reason = texts
    edge = lanes.Edge(
        session=session, kind=kind, source=source, artifact=artifact, reason=reason
    )
    bad = lanes.edge_refusal(sid, edge)
    if bad is not None:
        raise lanes.Refusal(*bad)
    return edge


def _spec_needs(sid: str, value: Mapping[str, object]) -> tuple[str, ...] | None:
    """The written ``needs`` items of a fixture session, or None for the old format.

    Raises:
        lanes.Refusal: ``spec_mixed:<sid>`` for ``needs`` together with ``vm``,
            ``<key>:<sid>`` for a missing key of the format, ``needs:<sid>`` for a
            bad ``needs`` list.
    """
    if "needs" in value and "vm" in value:
        raise lanes.Refusal(
            f"spec_mixed:{sid}", "write the vm item in needs, not the vm key"
        )
    new_format = "needs" in value
    for key in _NEW_SPEC_REQUIRED if new_format else _OLD_SPEC_REQUIRED:
        if key not in value:
            raise lanes.Refusal(f"{key}:{sid}", "missing")
    if not new_format:
        return None
    needs = value["needs"]
    if not isinstance(needs, list):
        raise lanes.Refusal(f"needs:{sid}", f"a list of {list(lanes.NEEDS_ITEMS)}")
    items = _json_list(needs)
    bad = lanes.needs_refusal(sid, items)
    if bad is not None:
        raise lanes.Refusal(*bad)
    return tuple(str(item) for item in items)


def _json_list(value: list[Any]) -> list[object]:
    """The items of a JSON list, typed as objects for the checks that follow."""
    return [item for item in value]


def _json_map(value: dict[Any, Any]) -> dict[str, object]:
    """A JSON object with its keys as strings, for the checks that follow."""
    return {str(key): item for key, item in value.items()}


def _spec_session(sid: str, value: object, lane_list: Sequence[str]) -> Session:
    """One fixture session, with each field checked.

    An old-format session writes ``tier`` and ``vm``. A new-format session writes
    ``needs`` (NEEDS_RULE, AC-961.3) and may leave out ``tier``. An ``after`` item
    is a session id or a map of ``lanes.EDGE_FIELDS`` (EDGE_RULE, AC-961.4).

    Raises:
        lanes.Refusal: ``key:<sid>:<key>`` for an unknown key, else a
            ``_spec_needs`` reason, else ``<field>:<sid>`` for the first missing or
            bad field, else a ``_spec_edge`` reason.
    """
    if not isinstance(value, dict):
        raise lanes.Refusal(f"session:{sid}", "a session is one JSON object")
    fields = _json_map(value)
    extra = [key for key in fields if key not in SPEC_KEYS]
    if extra:
        raise lanes.Refusal(f"key:{sid}:{extra[0]}", f"the keys are {list(SPEC_KEYS)}")
    need_items = _spec_needs(sid, fields)
    lane, size, tier = fields["lane"], fields["size"], fields.get("tier")
    owns, after = fields["owns"], fields["after"]
    if not isinstance(lane, str) or lane not in lane_list:
        raise lanes.Refusal(f"lane:{sid}", f"one of {list(lane_list)}")
    if not isinstance(size, str) or size not in WEIGHTS:
        raise lanes.Refusal(f"size:{sid}", f"one of {list(WEIGHTS)}")
    if (need_items is None or tier is not None) and (
        not isinstance(tier, int) or isinstance(tier, bool) or tier < 1
    ):
        raise lanes.Refusal(f"tier:{sid}", "a whole number of 1 or more")
    owns_items = _json_list(owns) if isinstance(owns, list) else None
    owned = [entry for entry in owns_items or () if isinstance(entry, str) and entry]
    if owns_items is None or len(owned) != len(owns_items):
        raise lanes.Refusal(f"owns:{sid}", "a list of non-empty strings")
    after_items = _json_list(after) if isinstance(after, list) else None
    if after_items is None:
        raise lanes.Refusal(f"after:{sid}", "a list of session ids or after maps")
    vm_flag = fields.get("vm", False)
    if need_items is None and not isinstance(vm_flag, bool):
        raise lanes.Refusal(f"vm:{sid}", "true or false")
    ids: list[str] = []
    edges: list[lanes.Edge] = []
    for item in after_items:
        if isinstance(item, dict):
            edge = _spec_edge(sid, _json_map(item))
            if edge.session in ids:
                raise lanes.Refusal(
                    f"after:{sid}", f"{sid} names {edge.session} in after twice"
                )
            edges.append(edge)
            ids.append(edge.session)
        elif not isinstance(item, str):
            raise lanes.Refusal(f"after:{sid}", "a list of session ids or after maps")
        elif item not in ids:
            ids.append(item)
    if need_items is None:
        vm, e2e = vm_flag is True, False
    else:
        vm, e2e = lanes.needs_flags(need_items)
    return Session(
        sid=sid,
        lane=lane,
        group=lane,
        size=size,
        tier=tier if isinstance(tier, int) else None,
        owns=tuple(owned),
        after=tuple(ids),
        vm=vm,
        e2e=e2e,
        need_items=need_items,
        edges=tuple(edges),
    )


def load_spec(path: Path) -> tuple[list[str], dict[str, Session]]:
    """The lanes and the sessions of an ``orch-spec/1`` fixture, in file order.

    Raises:
        lanes.Refusal: ``spec:<part>`` for a file that is not the schema,
            ``sid:<sid>``, a ``_spec_session`` reason, or a ``_check_graph`` reason.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise lanes.Refusal("spec:read", f"{path}: {exc}") from None
    try:
        data = json.loads(raw, object_pairs_hook=_unique_pairs)
    except ValueError as exc:
        raise lanes.Refusal("spec:json", f"{path}: {exc}") from None
    if not isinstance(data, dict) or data.get("schema") != SPEC_SCHEMA:
        raise lanes.Refusal("spec:schema", f"{path}: want schema {SPEC_SCHEMA!r}")
    if sorted(data) != sorted(SPEC_TOP_KEYS):
        raise lanes.Refusal("spec:keys", f"{path}: the keys are {list(SPEC_TOP_KEYS)}")
    lane_list = data["lanes"]
    if (
        not isinstance(lane_list, list)
        or not lane_list
        or not all(isinstance(lane, str) and lane for lane in lane_list)
        or len(set(lane_list)) != len(lane_list)
    ):
        raise lanes.Refusal("spec:lanes", f"{path}: a list of unique lane names")
    raw_sessions = data["sessions"]
    if not isinstance(raw_sessions, dict):
        raise lanes.Refusal("spec:sessions", f"{path}: a map of session id to session")
    sessions: dict[str, Session] = {}
    for sid, value in raw_sessions.items():
        _lane_of(sid)
        sessions[sid] = _spec_session(sid, value, lane_list)
    _check_graph(sessions)
    return [str(lane) for lane in lane_list], sessions


def _normalized(path: Path) -> str:
    """``path`` resolved and case-normalized, for a compare of two paths."""
    return os.path.normcase(str(Path(path).resolve()))


def _read_groupings(
    paths: Sequence[Path],
    *,
    check_graph: bool = True,
) -> tuple[list[str], dict[str, Session], list[tuple[Path, str, list[str]]]]:
    """The lanes and sessions of the grouping files, and each file's text and ids.

    Every key of a block is optional: a session with no ``size`` has ``size`` None,
    and ``simulate`` refuses it (``eligible`` does not). With ``check_graph`` False
    (the facts read) the ``after`` and cycle checks of ``_check_graph`` do not run.

    Raises:
        lanes.Refusal: ``grouping:read``, ``grouping:<lanes reason>`` for a
            Session Ownership block that ``lanes.parse_session_spec`` refuses,
            ``sid:<sid>``, ``duplicate:<sid>``, or (with ``check_graph``) a
            ``_check_graph`` reason.
    """
    lane_list: list[str] = []
    sessions: dict[str, Session] = {}
    files: list[tuple[Path, str, list[str]]] = []
    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise lanes.Refusal("grouping:read", f"{path}: {exc}") from None
        try:
            specs = lanes.parse_session_spec(
                lanes._ownership_block(
                    text, Path(path), lanes.SESSION_OWNERSHIP_HEADING
                )
            )
        except lanes.Refusal as exc:
            raise lanes.Refusal(
                f"grouping:{exc.reason}", f"{path}: {exc.detail}"
            ) from None
        group = _normalized(Path(path))
        sids: list[str] = []
        for spec in specs:
            lane = _lane_of(spec.session)
            if spec.session in sessions:
                raise lanes.Refusal(
                    f"duplicate:{spec.session}", f"{path} and an earlier file name it"
                )
            if lane not in lane_list:
                lane_list.append(lane)
            sessions[spec.session] = Session(
                sid=spec.session,
                lane=lane,
                group=group,
                size=spec.size,
                tier=spec.tier,
                owns=spec.owns,
                after=spec.after,
                vm=spec.vm,
                e2e=spec.e2e,
                hold=spec.hold,
                need_items=spec.needs if spec.new_format else None,
                edges=spec.edges,
            )
            sids.append(spec.session)
        files.append((Path(path), text, sids))
    if check_graph:
        _check_graph(sessions)
    return lane_list, sessions, files


def load_groupings(paths: Sequence[Path]) -> tuple[list[str], dict[str, Session]]:
    """The lanes (in order of first use) and the sessions of the grouping files.

    Raises:
        lanes.Refusal: a ``_read_groupings`` reason.
    """
    lane_list, sessions, _files = _read_groupings(paths)
    return lane_list, sessions


def read_progress(text: str, source: Path) -> dict[str, str]:
    """Session id to the Status cell of the first table of the Session Progress section.

    Raises:
        lanes.Refusal: ``progress:section``, ``progress:table`` or ``progress:<sid>``
            for an id in two rows.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == PROGRESS_HEADING]
    if len(starts) != 1:
        raise lanes.Refusal(
            "progress:section", f"{source} needs one '{PROGRESS_HEADING}' section"
        )
    rows: list[str] = []
    for line in lines[starts[0] + 1 :]:
        if line.startswith("## "):
            break
        if line.lstrip().startswith("|"):
            rows.append(line.strip())
        elif rows:
            break
    if len(rows) < 2 or not _SEPARATOR_RE.fullmatch(rows[1]):
        raise lanes.Refusal("progress:table", f"{source}: no Session Progress table")
    statuses: dict[str, str] = {}
    for row in rows[2:]:
        cells = [cell.strip() for cell in _CELL_SPLIT_RE.split(row)[1:-1]]
        if len(cells) < 2:
            raise lanes.Refusal("progress:table", f"{source}: a row has no Status cell")
        sid, status = cells[0], cells[1]
        if sid in statuses:
            raise lanes.Refusal(f"progress:{sid}", f"{source}: two rows name {sid}")
        statuses[sid] = status
    return statuses


def _progress(files: Sequence[tuple[Path, str, list[str]]]) -> dict[str, str]:
    """The Status cell of every session, each file's table checked against its block.

    Raises:
        lanes.Refusal: a ``read_progress`` reason, or ``progress:<sid>`` for a
            session in the block and not in the table, or the reverse.
    """
    statuses: dict[str, str] = {}
    for path, text, sids in files:
        table = read_progress(text, path)
        for sid in [*sids, *table]:
            if (sid in sids) != (sid in table):
                raise lanes.Refusal(
                    f"progress:{sid}",
                    f"{path}: the Session Progress table and the block differ",
                )
        statuses.update(table)
    return statuses


def _state(sid: str, status: str) -> str:
    """``candidate``, ``running``, ``finished``, ``blocked`` or ``split``.

    Raises:
        lanes.Refusal: ``status:<sid>:<status>`` for another status.
    """
    if status in CANDIDATE_STATUSES:
        return "candidate"
    if status == RUNNING_STATUS:
        return "running"
    match = _STATUS_WORD_RE.match(status)
    if match is None:
        raise lanes.Refusal(
            f"status:{sid}:{status}",
            "the statuses are pending, ▶ NEXT, in-progress, and a status that "
            "starts with done, skipped, blocked or split",
        )
    word = match.group(1)
    return "finished" if word in FINISHED_WORDS else word


# ---------------------------------------------------------------------------
# The lane cards
# ---------------------------------------------------------------------------


def _common_dir(repo: Path) -> Path:
    """The git common dir of ``repo``, found from the files only.

    Raises:
        lanes.Refusal: ``repo:no_git`` when ``repo`` has no ``.git``, or
            ``repo:git_file`` for a ``.git`` file that names no git dir.
    """
    dot_git = repo / ".git"
    if dot_git.is_dir():
        return dot_git
    if not dot_git.is_file():
        raise lanes.Refusal("repo:no_git", f"{repo} has no .git folder or file")
    try:
        first = dot_git.read_text(encoding="utf-8").strip()
        if not first.startswith(_GITDIR_PREFIX):
            raise lanes.Refusal(
                "repo:git_file", f"{dot_git} has no '{_GITDIR_PREFIX}' line"
            )
        gitdir = Path(first[len(_GITDIR_PREFIX) :].strip())
        if not gitdir.is_absolute():
            gitdir = repo / gitdir
        common = gitdir
        commondir = gitdir / "commondir"
        if commondir.is_file():
            relative = Path(commondir.read_text(encoding="utf-8").strip())
            common = relative if relative.is_absolute() else gitdir / relative
    except (OSError, UnicodeDecodeError) as exc:
        raise lanes.Refusal("repo:git_file", f"{dot_git}: {exc}") from None
    return common.resolve()


def _cards_dir(repo: Path) -> Path:
    """``lanes/`` of the git common dir of ``repo``, found from the files only.

    Raises:
        lanes.Refusal: each refusal of ``_common_dir``.
    """
    return lanes._lanes_dir(_common_dir(repo))


def _git_bool(value: str | None, config: Path) -> bool:
    """A git boolean as ``git config --bool`` reads it: None (no ``=``) is true.

    Raises:
        lanes.Refusal: ``repo:git_config`` for a value that is not a git boolean.
    """
    if value is None:
        return True
    text = value.strip().strip('"').strip().lower()
    if text in _GIT_TRUE:
        return True
    if text in _GIT_FALSE:
        return False
    try:
        return int(text) != 0
    except ValueError:
        raise lanes.Refusal(
            "repo:git_config", f"{config}: core.ignorecase is not a boolean: {value!r}"
        ) from None


def _ignorecase(repo: Path) -> bool:
    """``core.ignorecase`` of the config file of the git common dir of ``repo``.

    The last ``ignorecase`` key of a ``[core]`` section wins, as ``git config
    --get`` reads one file. False when ``repo`` has no ``.git`` or the common dir
    has no config file, as git reads an unset key. The tool starts no process
    (AC-925.7), so it does not run ``git config``; it does not follow ``include``
    sections and does not read the global or system files.

    Raises:
        lanes.Refusal: ``repo:git_file`` (``_common_dir``), or ``repo:git_config``
            for an unreadable file or a value that is not a git boolean.
    """
    if not (repo / ".git").exists():
        return False
    config = _common_dir(repo) / "config"
    if not config.is_file():
        return False
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise lanes.Refusal("repo:git_config", f"{config}: {exc}") from None
    in_core = False
    found = False
    value: str | None = None
    for line in text.splitlines():
        section = _SECTION_RE.match(line)
        if section is not None:
            in_core = section.group(1).strip().lower() == "core"
            line = section.group(2)
        if not in_core:
            continue
        key = _IGNORECASE_RE.fullmatch(_COMMENT_RE.split(line, maxsplit=1)[0])
        if key is not None:
            found = True
            value = key.group(1)
    return _git_bool(value, config) if found else False


def _front_value(raw: str) -> str | None:
    """The value of one frontmatter line: unquoted, with no comment; None for null.

    Raises:
        ValueError: a quoted value has no closing quote.
    """
    text = raw.strip()
    if text[:1] in ('"', "'"):
        end = text.find(text[0], 1)
        if end < 0:
            raise ValueError(f"no closing quote in {raw!r}")
        value = text[1:end]
    else:
        value = text.split(" #", 1)[0].strip()
    return None if value in _NULL_VALUES else value


def _grouping_keys(task_md: Path) -> tuple[str, str] | None:
    """``(grouping_source, grouping_session)`` of a task.md frontmatter.

    None when the file has no frontmatter or states neither key.

    Raises:
        ValueError: the frontmatter is not closed, or states one key only.
        OSError: the file cannot be read.
    """
    lines = task_md.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    values: dict[str, str | None] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = _FRONT_KEY_RE.fullmatch(line)
        if match is not None:
            values[match.group(1)] = _front_value(match.group(2))
    else:
        raise ValueError(f"{task_md}: the frontmatter is not closed")
    source = values.get("grouping_source")
    session = values.get("grouping_session")
    if source is None and session is None:
        return None
    if source is None or session is None:
        raise ValueError(f"{task_md}: states only one of the two grouping keys")
    return source, session


def read_cards(
    cards_dir: Path, repo: Path, groupings: Mapping[str, Sequence[str]]
) -> list[Reservation]:
    """The reserving cards of ``cards_dir``, each mapped to its session when it can be.

    The card's plan is ``<worktree>/<plan>/task.md``, else ``<repo>/<plan>/task.md``.
    Its ``grouping_source`` (relative to ``repo``) and ``grouping_session`` map the
    card to a session when the source is a key of ``groupings`` (normalized
    grouping path to its session ids).

    Raises:
        lanes.Refusal: ``card:<file name>`` for an unreadable card, a card with
            no task.md, a task.md with bad grouping keys, or a session that is not
            in its grouping.
    """
    out: list[Reservation] = []
    for path in lanes._card_files(cards_dir):
        try:
            card = lanes._load_card(path)
        except (lanes.Refusal, OSError) as exc:
            raise lanes.Refusal(f"card:{path.name}", f"{path}: {exc}") from None
        if card["state"] not in lanes.RESERVING_STATES:
            continue
        candidates = [
            Path(card["worktree"]) / card["plan"] / "task.md",
            repo / card["plan"] / "task.md",
        ]
        task_md = next((item for item in candidates if item.is_file()), None)
        if task_md is None:
            raise lanes.Refusal(
                f"card:{path.name}", f"{path}: no task.md for plan {card['plan']!r}"
            )
        try:
            keys = _grouping_keys(task_md)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise lanes.Refusal(f"card:{path.name}", f"{path}: {exc}") from None
        session: str | None = None
        if keys is not None:
            source, sid = keys
            target = _normalized(repo / source)
            if target in groupings:
                if sid not in groupings[target]:
                    raise lanes.Refusal(
                        f"card:{path.name}", f"{path}: {source} has no session {sid}"
                    )
                session = sid
        out.append(
            Reservation(
                lane=card["lane"],
                worktree=_normalized(Path(card["worktree"])),
                owns=tuple(card["owns"]),
                session=session,
            )
        )
    return out


# ---------------------------------------------------------------------------
# simulate
# ---------------------------------------------------------------------------


def _held(
    sessions: Mapping[str, Session], follow: Mapping[str, Sequence[str]]
) -> dict[str, list[str]]:
    """Each held session and each session that must follow one, with the reasons."""
    held = {sid for sid, session in sessions.items() if session.hold is not None}
    changed = True
    while changed:
        changed = False
        for sid in sessions:
            if sid not in held and any(member in held for member in follow[sid]):
                held.add(sid)
                changed = True
    out: dict[str, list[str]] = {}
    for sid, session in sessions.items():
        if sid not in held:
            continue
        reasons: list[str] = []
        if session.hold is not None:
            reasons.append(f"hold:{session.hold.kind}:{session.hold.reason}")
        reasons += [f"after:{member}" for member in follow[sid] if member in held]
        out[sid] = reasons
    return out


def _pick(
    queue: Sequence[str],
    sessions: Mapping[str, Session],
    follow: Mapping[str, Sequence[str]],
    clash: Mapping[str, set[str]],
    landed: set[str],
    busy: Sequence[str],
) -> str | None:
    """The first session of ``queue`` that can start next to ``busy``."""
    for sid in queue:
        if any(member not in landed for member in follow[sid]):
            continue
        if any(other in clash[sid] for other in busy):
            continue
        if sessions[sid].e2e and any(sessions[other].e2e for other in busy):
            continue
        return sid
    return None


def simulate(
    lane_list: Sequence[str],
    sessions: Mapping[str, Session],
    *,
    order: str = "critical-path",
    executors: int = 1,
    borrow: str | None = None,
    workers: int | None = None,
    trees: str = "lanes",
) -> dict[str, Any]:
    """The greedy schedule of the grouping guide, with the limits it does not model.

    Each lane has ``executors`` slots (``trees="lanes"``), or one queue in rank order
    has one slot (``trees="main"``). At each time a free slot takes the first
    session of its queue whose ``must_follow`` sessions have landed and that has no
    conflict with a running session. A free slot of the ``borrow`` lane that finds
    nothing takes from the other lanes, the lane with the most remaining weight
    first. One ``e2e`` session runs at a time, and ``workers`` sessions in all.

    Raises:
        lanes.Refusal: ``size:<sid>`` for the first session with no size (the
            schedule weights each session with it), ``borrow:<lane>`` for a lane
            that is not an input lane, or ``deadlock`` when no session can start
            and none runs.
    """
    for sid, session in sessions.items():
        if session.size is None:
            raise lanes.Refusal(
                f"size:{sid}", f"{session.group} states no size for {sid}"
            )
    if borrow is not None and borrow not in lane_list:
        raise lanes.Refusal(f"borrow:{borrow}", f"the lanes are {list(lane_list)}")
    follow_all = _follow_map(sessions)
    held = _held(sessions, follow_all)
    follow = {sid: members for sid, members in follow_all.items() if sid not in held}
    live = {sid: sessions[sid] for sid in follow}
    clash = {sid: set(conflicts(session, live)) for sid, session in live.items()}
    weight = {sid: _weight(session) for sid, session in live.items()}
    ranked = _rank(sessions, lane_list, follow, order)
    if trees == "main":
        queues = {_MAIN_QUEUE: ranked}
        slots = 1
    else:
        queues = {
            lane: [sid for sid in ranked if sessions[sid].lane == lane]
            for lane in lane_list
        }
        slots = executors
    running: dict[tuple[str, int], tuple[str, float, float]] = {}
    landed: set[str] = set()
    schedule: dict[str, list[dict[str, Any]]] = {lane: [] for lane in lane_list}
    now = 0.0
    while any(queues.values()) or running:
        for name in queues:
            for slot in range(slots):
                if (name, slot) in running:
                    continue
                if workers is not None and len(running) >= workers:
                    continue
                lending = trees == "lanes" and name == borrow
                if not queues[name] and not lending:
                    continue
                sources = [name]
                if lending:
                    remaining = {
                        lane: sum(weight[sid] for sid in queues[lane])
                        for lane in lane_list
                        if lane != name
                    }
                    sources += sorted(
                        remaining, key=remaining.__getitem__, reverse=True
                    )
                busy = [entry[0] for entry in running.values()]
                for source in sources:
                    sid = _pick(queues[source], sessions, follow, clash, landed, busy)
                    if sid is None:
                        continue
                    end = now + weight[sid]
                    running[(name, slot)] = (sid, now, end)
                    queues[source].remove(sid)
                    lane = sessions[sid].lane if trees == "main" else name
                    schedule[lane].append(
                        {"sid": sid, "start": now, "end": end, "slot": slot}
                    )
                    break
        if not running:
            raise lanes.Refusal(
                "deadlock", f"no session can start at t={now}: {dict(queues)}"
            )
        next_end = min(entry[2] for entry in running.values())
        for key in [key for key, entry in running.items() if entry[2] == next_end]:
            landed.add(running.pop(key)[0])
        now = next_end
    makespan = max(
        (entry["end"] for entries in schedule.values() for entry in entries),
        default=0.0,
    )
    return {
        "makespan": makespan,
        "order": order,
        "executors": executors,
        "trees": trees,
        "borrow": borrow,
        "workers": workers,
        "schedule": schedule,
        "held": held,
        "caps_not_modeled": list(CAPS_NOT_MODELED),
    }


# ---------------------------------------------------------------------------
# eligible
# ---------------------------------------------------------------------------


def _record(name: str, configured: int | None, observed: int) -> dict[str, Any]:
    """One resource record; ``free`` is None when the limit is not configured."""
    free = None if configured is None else max(0, configured - observed)
    return {
        "limit_name": name,
        "configured_value": configured,
        "observed_value": observed,
        "window": WINDOW,
        "free": free,
    }


def review_limit(charter: orch_charter.CharterLimits | None) -> int:
    """The review cap: ``max_codex_reviews`` of a verified charter, else ``REVIEW_CAP``."""
    return REVIEW_CAP if charter is None else charter.max_codex_reviews


def eligible(
    lane_list: Sequence[str],
    sessions: Mapping[str, Session],
    statuses: Mapping[str, str],
    reservations: Sequence[Reservation],
    *,
    repo: Path,
    trees: str = "main",
    workers: int | None = None,
    reviews_running: int = 0,
    plan_commits_running: int = 0,
    ignorecase: bool = False,
    charter: orch_charter.CharterLimits | None = None,
) -> dict[str, Any]:
    """The sessions that can start now, and the reasons of each one that cannot.

    The candidates go in critical-path order. A candidate with no reason is selected
    and then counts as running. ``tree_busy`` applies with ``trees="main"`` only: a
    session runs, or an unmapped reserving card has ``repo`` as its worktree. A
    ``conflict`` with a busy session or a reserving card is a ``live_overlap`` hit
    under ``ignorecase`` (the repository's ``core.ignorecase``); the ``after`` order
    keeps the guide rule (``must_follow``). A ``conflict`` applies only to an
    old-format candidate: with a busy session that is old-format too
    (``_owns_rule``), and with a reserving card that maps to no session
    (NEEDS_RULE, AC-961.3).

    Raises:
        lanes.Refusal: ``status:<sid>:<status>`` for a status outside the
            vocabulary (``_state``).
    """
    states = {sid: _state(sid, statuses[sid]) for sid in sessions}
    repo_key = _normalized(repo)
    card_owns: dict[str, list[str]] = {}
    loose: list[Reservation] = []
    for reservation in reservations:
        if reservation.session is None:
            loose.append(reservation)
        else:
            card_owns.setdefault(reservation.session, []).extend(reservation.owns)
    top_cards = [card for card in loose if card.worktree == repo_key]
    owns = {
        sid: tuple(dict.fromkeys((*session.owns, *card_owns.get(sid, ()))))
        for sid, session in sessions.items()
    }
    running = [sid for sid in sessions if states[sid] == "running" or sid in card_owns]
    finished = {
        sid for sid in sessions if states[sid] == "finished" and sid not in card_owns
    }
    follow_all = _follow_map(sessions)
    follow = {
        sid: members for sid, members in follow_all.items() if sid not in finished
    }
    busy = list(running)
    selected: list[str] = []
    excluded: dict[str, list[str]] = {}
    for sid in _rank(sessions, lane_list, follow, "critical-path"):
        state = states[sid]
        if sid in running or state == "finished":
            continue
        if state in STOPPED_WORDS:
            excluded[sid] = [f"status:{state}"]
            continue
        session = sessions[sid]
        reasons: list[str] = []
        if session.hold is not None:
            reasons.append(f"hold:{session.hold.kind}:{session.hold.reason}")
        reasons += [
            f"after:{member}" for member in follow[sid] if member not in finished
        ]
        if any(sessions[other].lane == session.lane for other in busy):
            reasons.append("lane_busy")
        if trees == "main" and (busy or top_cards):
            reasons.append("tree_busy")
        for other in busy:
            if not _owns_rule(session, sessions[other]):
                continue
            reasons += [
                f"conflict:{other}:{hit}"
                for hit in live_overlap(owns[sid], owns[other], ignorecase=ignorecase)
            ]
        if session.vm and any(sessions[other].vm for other in busy):
            reasons.append("vm_busy")
        for card in loose if session.need_items is None else ():
            reasons += [
                f"conflict:{card.lane}:{hit}"
                for hit in live_overlap(owns[sid], card.owns, ignorecase=ignorecase)
            ]
        if session.e2e and any(sessions[other].e2e for other in busy):
            reasons.append("e2e_busy")
        if workers is not None and len(busy) >= workers:
            reasons.append("cap:workers")
        if reasons:
            excluded[sid] = list(dict.fromkeys(reasons))
        else:
            selected.append(sid)
            busy.append(sid)
    if trees == "main":
        trees_record = _record("trees", 1, len(running) + len(top_cards))
    else:
        busy_lanes = {sessions[sid].lane for sid in running}
        trees_record = _record("trees", len(lane_list), len(busy_lanes))
    resources = {
        "reviews": _record("reviews", review_limit(charter), reviews_running),
        "plan_commits": _record("plan_commits", PLAN_COMMIT_CAP, plan_commits_running),
        "workers": _record("workers", workers, len(running)),
        "vm": _record("vm", VM_CAP, sum(1 for sid in running if sessions[sid].vm)),
        "e2e": _record("e2e", E2E_CAP, sum(1 for sid in running if sessions[sid].e2e)),
        "trees": trees_record,
    }
    return {
        "eligible": selected,
        "excluded": excluded,
        "running": running,
        "resources": resources,
        "can_dispatch_review": resources["reviews"]["free"] > 0,
        "can_plan_commit": resources["plan_commits"]["free"] > 0,
    }


# ---------------------------------------------------------------------------
# The pilot verbs (MEU-951)
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    """The current UTC time as ``YYYY-MM-DDTHH:MM:SSZ``."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical(value: object) -> str:
    """``value`` as canonical JSON: sorted keys, compact separators, ASCII only."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _tools_dir() -> Path:
    """The folder of this file, which holds the tools that the verbs run."""
    return Path(__file__).resolve().parent


def _actions_path(repo: Path) -> Path:
    """The actions log of ``repo``: ``<git common dir>/<orch folder>/actions.jsonl``.

    Raises:
        lanes.Refusal: each refusal of ``_common_dir``.
    """
    return _common_dir(repo) / result_snapshot.ORCH_FOLDER / ACTIONS_NAME


def read_actions(repo: Path) -> list[dict[str, Any]]:
    """The lines of the actions log of ``repo`` (none when the log does not exist).

    Raises:
        lanes.Refusal: ``actions:read`` for an unreadable log or a line that is not a
            JSON object.
    """
    path = _actions_path(repo)
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise lanes.Refusal("actions:read", f"{path}: {exc}") from None
    out: list[dict[str, Any]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise lanes.Refusal(
                "actions:read", f"{path} line {number}: {exc}"
            ) from None
        if not isinstance(item, dict):
            raise lanes.Refusal(
                "actions:read", f"{path} line {number}: not a JSON object"
            )
        out.append(item)
    return out


def _move_file(source: Path, target: Path) -> None:
    """Move one file; a clone and the common dir can be on different drives."""
    temp = target.with_name(f"{target.name}.tmp")
    shutil.copyfile(source, temp)
    os.replace(temp, target)
    source.unlink()


def _append_action(repo: Path, record: Mapping[str, Any]) -> None:
    """Append ``record`` as one JSON line to the actions log of ``repo``.

    Raises:
        lanes.Refusal: ``actions:write`` when the log cannot be written.
    """
    path = _actions_path(repo)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(_canonical(record) + "\n")
    except OSError as exc:
        raise lanes.Refusal("actions:write", f"{path}: {exc}") from None


# -- facts ------------------------------------------------------------------------------------


def _sessions_fact(
    repo: Path, grouping_args: Sequence[str]
) -> tuple[dict[str, Any], dict[str, Session]]:
    """The ``sessions`` fact of the grouping files, and the parsed sessions.

    A progress table that does not match its block, and an ``after`` id that no named
    file holds, is a ``facts_warn:<reason>:<file>`` entry of ``warnings``, not a
    refusal (plan O1: each named file is read alone).

    Raises:
        lanes.Refusal: a ``_read_groupings`` reason other than a ``_check_graph`` one.
    """
    paths = [repo / item for item in grouping_args]
    _lane_list, sessions, files = _read_groupings(paths, check_graph=False)
    warnings: list[str] = []
    statuses: dict[str, str] = {}
    for path, text, sids in files:
        if any(other not in sessions for sid in sids for other in sessions[sid].after):
            warnings.append(f"facts_warn:after:{path.name}")
        try:
            table = read_progress(text, path)
        except lanes.Refusal as exc:
            warnings.append(f"facts_warn:{exc.reason}:{path.name}")
            continue
        if sorted(table) != sorted(sids):
            warnings.append(f"facts_warn:progress:{path.name}")
        statuses.update(table)
    rows: list[dict[str, Any]] = []
    for (path, _text, sids), arg in zip(files, grouping_args, strict=True):
        for sid in sids:
            item = sessions[sid]
            rows.append(
                {
                    "grouping": arg,
                    "sid": sid,
                    "status": statuses.get(sid),
                    "size": item.size,
                    "tier": item.tier,
                    "owns": list(item.owns),
                    "after": list(item.after),
                    "vm": item.vm,
                    "e2e": item.e2e,
                    "held": item.hold is not None,
                }
            )
    fact = {"kind": "sessions", "sessions": rows, "warnings": sorted(warnings)}
    return fact, sessions


def _claims_fact(repo: Path) -> dict[str, Any]:
    """The ``claims`` fact: scratch clones, lane cards and sessions started by ``start``.

    Raises:
        lanes.Refusal: ``claims:clone`` or ``claims:card`` for an unreadable marker or
            card, or a refusal of ``read_actions`` or ``_common_dir``.
    """
    clones: list[dict[str, str]] = []
    root = ew.clone_root()
    if root.is_dir():
        for marker in sorted(root.glob(f"*/.git/{ew.CLONE_MARKER}")):
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise lanes.Refusal("claims:clone", f"{marker}: {exc}") from None
            if not isinstance(data, dict):
                raise lanes.Refusal("claims:clone", f"{marker}: not a JSON object")
            clones.append(
                {
                    "slug": str(data.get("slug", marker.parent.parent.name)),
                    "parent": str(data.get("parent", "")),
                }
            )
    cards: list[dict[str, Any]] = []
    for path in lanes._card_files(_cards_dir(repo)):
        try:
            card = lanes._load_card(path)
        except (lanes.Refusal, OSError) as exc:
            raise lanes.Refusal("claims:card", f"{path}: {exc}") from None
        cards.append(
            {
                "lane": str(card["lane"]),
                "state": str(card["state"]),
                "worktree": str(card["worktree"]),
                "plan": str(card["plan"]),
                "owns": [str(entry) for entry in card["owns"]],
            }
        )
    started = [
        {"key": item.get("key"), "sessions": list(item.get("sessions", []))}
        for item in read_actions(repo)
        if item.get("action") == "start"
    ]
    return {"kind": "claims", "clones": clones, "cards": cards, "started": started}


def _landed_runs(actions: Sequence[Mapping[str, Any]]) -> set[str]:
    """The runs that the actions log records as committed.

    A ``landed`` line is the land journal's record of a land (MEU-953, ``<run>:landed``).
    """
    return {
        str(item.get("run"))
        for item in actions
        if (item.get("action") == "land" and item.get("stage") == "commit")
        or item.get("action") == "landed"
    }


def _land_queue_fact(repo: Path) -> dict[str, Any]:
    """The ``land-queue`` fact: the ledger entries that are not landed yet.

    Raises:
        lanes.Refusal: a refusal of ``read_actions`` or ``_common_dir``.
        result_snapshot.SnapshotRefusal: ``ledger_bad`` or ``events_bad``.
    """
    common = _common_dir(repo)
    landed = _landed_runs(read_actions(repo))
    queue: list[dict[str, Any]] = []
    for entry in result_snapshot.ledger_entries(common):
        run = str(entry.get("run"))
        if run in landed:
            continue
        session = entry.get("session")
        reviews = result_snapshot.recorded_reviews(common, session) if session else {}
        queue.append(
            {
                "run": run,
                "session": session,
                "clone": entry.get("clone"),
                "base": entry.get("base"),
                "commit": entry.get("commit"),
                "tree": entry.get("tree"),
                "voids": result_snapshot.run_voids(common, run),
                "reviews": reviews,
            }
        )
    return {"kind": "land-queue", "queue": queue}


def compute_facts(
    repo: Path, grouping_args: Sequence[str]
) -> tuple[str, dict[str, dict[str, Any]], dict[str, Session]]:
    """The ``rev``, the three facts (without ``rev``) and the parsed sessions.

    ``rev`` is the SHA-256 of the canonical JSON of the three facts, so it is the same
    for each kind and it changes when any of them changes. A fact holds no timestamp.

    Raises:
        lanes.Refusal: a refusal of one fact.
        result_snapshot.SnapshotRefusal: a refusal of the land queue.
    """
    if grouping_args:
        sessions_fact, sessions = _sessions_fact(repo, grouping_args)
    else:
        sessions_fact, sessions = (
            {"kind": "sessions", "sessions": [], "warnings": []},
            {},
        )
    parts = {
        "sessions": sessions_fact,
        "claims": _claims_fact(repo),
        "land-queue": _land_queue_fact(repo),
    }
    rev = hashlib.sha256(_canonical(parts).encode("utf-8")).hexdigest()
    return rev, parts, sessions


def _run_facts(args: argparse.Namespace) -> int:
    """``facts <kind>``: print one JSON object; it changes nothing."""
    repo = Path(args.repo).resolve()
    rev, parts, _sessions = compute_facts(repo, args.grouping)
    print(json.dumps({**parts[args.kind], "rev": rev}, indent=1))
    return EXIT_OK


# -- the start checks -------------------------------------------------------------------------


def _pinned_paths(repo: Path) -> list[str]:
    """The pinned component paths: the keys of ``components`` in the policy file.

    Raises:
        lanes.Refusal: ``policy`` when the file is missing or has no ``components``.
    """
    path = repo / POLICY_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise lanes.Refusal("policy", f"{path}: {exc}") from None
    components = data.get("components") if isinstance(data, dict) else None
    if not isinstance(components, dict):
        raise lanes.Refusal("policy", f"{path}: no components object")
    return [str(key) for key in components]


def fit_reason(session: Session, pins: Sequence[str]) -> str | None:
    """Why ``session`` does not fit a pilot (PILOT_FIT), or None when it fits.

    The reasons are ``size``, ``vm``, ``e2e``, ``pinned:<entry>``,
    ``governance:<entry>`` and ``lock:<entry>``, checked in that order.
    """
    if session.size not in PILOT_SIZES:
        return "size"
    if session.vm:
        return "vm"
    if session.e2e:
        return "e2e"
    for entry in session.owns:
        if overlap([entry], pins):
            return f"pinned:{entry}"
        if overlap([entry], GOVERNANCE_PATHS):
            return f"governance:{entry}"
        if not entry.endswith("/") and entry.rsplit("/", 1)[-1] in LOCK_NAMES:
            return f"lock:{entry}"
    return None


def screen_write_set(
    paths: Sequence[str], pins: Sequence[str], plan_slug: str
) -> list[tuple[str, str]]:
    """``SCREEN_RULE`` at admission: the declared paths that fail it.

    ``paths`` are the repository-relative POSIX paths of a small session's declared
    write set (a folder ends in ``/``), ``pins`` the pinned paths (``_pinned_paths``) and
    ``plan_slug`` the plan folder name. Each failing path comes back with its reason
    (``completion_preflight.screen_paths``). At admission the session's own execution
    review is not yet a write of the worker, so only the C4 screen passes it.

    Raises:
        ValueError: ``plan_slug`` is not one plan folder name (``plan_slug_bad``).
    """
    failing: list[tuple[str, str]] = preflight.screen_paths(
        paths, pins, plan_slug, review=False
    )
    return failing


def _front_status(task_md: Path) -> str | None:
    """The top-level ``status`` of the task.md frontmatter, or None when it has none."""
    return _front_status_text(task_md.read_text(encoding="utf-8"))


def _front_status_text(text: str) -> str | None:
    """The top-level ``status`` of task.md text's frontmatter, or None when it has none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            return None
        match = _FRONT_STATUS_RE.fullmatch(line)
        if match is not None:
            return match.group(1)
    return None


def plan_of(repo: Path, grouping: str, sid: str, *, committed: bool = False) -> Path:
    """The approved ``task.md`` whose grouping keys are (``grouping``, ``sid``).

    A task.md that cannot be read, or that states no grouping keys, names no session
    and is skipped. With ``committed``, the status is read from the task.md at
    ``HEAD``: the sync of a land writes the worker's task.md (status ``complete``)
    into the main tree, and a refused land must stay retryable (AG3 EA-30).

    Raises:
        lanes.Refusal: ``no_plan:<sid>``, ``plan_ambiguous:<sid>`` or
            ``plan_not_approved:<sid>``.
    """
    target = _normalized(repo / grouping)
    plans = repo / PLANS_DIR
    hits: list[Path] = []
    if plans.is_dir():
        for task_md in sorted(plans.glob("*/task.md")):
            try:
                keys = _grouping_keys(task_md)
            except (OSError, UnicodeDecodeError, ValueError):
                continue
            if (
                keys is not None
                and keys[1] == sid
                and _normalized(repo / keys[0]) == target
            ):
                hits.append(task_md)
    if not hits:
        raise lanes.Refusal(f"no_plan:{sid}", f"no task.md names {grouping} and {sid}")
    if len(hits) > 1:
        names = ", ".join(item.parent.name for item in hits)
        raise lanes.Refusal(f"plan_ambiguous:{sid}", names)
    try:
        if committed:
            rel = hits[0].resolve().relative_to(repo.resolve()).as_posix()
            status = _front_status_text(_git_lines(repo, "show", f"HEAD:{rel}"))
        else:
            status = _front_status(hits[0])
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise lanes.Refusal(f"no_plan:{sid}", f"{hits[0]}: {exc}") from None
    except lanes.Refusal as exc:
        raise lanes.Refusal(
            f"plan_not_approved:{sid}", f"{hits[0]} is not at HEAD: {exc}"
        ) from None
    if status != "approved":
        raise lanes.Refusal(
            f"plan_not_approved:{sid}", f"{hits[0]} has status {status!r}"
        )
    return hits[0]


def _cd_target(raw: str) -> str:
    """A ``cd`` target in one comparable form: lower case, ``/``, ``/d/x`` as ``d:/x``."""
    text = raw.replace("\\", "/").rstrip("/").lower()
    match = _MSYS_DRIVE_RE.fullmatch(text)
    if match is not None:
        text = match.group(1) + ":/" + match.group(2)
    return text


def runs_in_main_tree(repo: Path, task_md: Path) -> bool:
    """True when a task-table row of ``task_md`` runs ``cd`` into the main tree ``repo``.

    Only the table rows (the lines that start with ``|``) count, because the worker
    runs the rows (``PILOT_PREP``: a ``cd`` row command). A ``cd`` outside the table,
    such as a terminal step that the decision session runs after the land, does not.

    Raises:
        OSError: the file cannot be read.
    """
    main = repo.resolve().as_posix().lower()
    text = task_md.read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        for match in _CD_RE.finditer(line):
            target = _cd_target(match.group(1))
            if target == main or target.startswith(main + "/"):
                return True
    return False


def _git_lines(repo: Path, *args: str) -> str:
    """The stdout of ``git <args>`` in ``repo``, through the process seam.

    Raises:
        lanes.Refusal: ``git:<first argument>`` when git exits non-zero.
    """
    code, out = _invoke(["git", *args], cwd=repo, wait=True)
    if code != 0:
        raise lanes.Refusal(f"git:{args[0]}", f"git {' '.join(args)} exited {code}")
    return out


def plan_committed(repo: Path, task_md: Path, *, review: bool = True) -> bool:
    """True when the plan folder and its plan-critical-review file are tracked and clean.

    With ``review`` false only the plan folder is checked: the start of a session
    that asks for the small-session exemption has no review file.

    Raises:
        lanes.Refusal: a git call fails.
    """
    folder = task_md.parent
    rels = [folder.relative_to(repo).as_posix()]
    if review:
        rels.append(_review_rel(folder.name))
    for rel in rels:
        status = _git_lines(
            repo, "status", "--porcelain", "--untracked-files=all", "--", rel
        )
        if status.strip():
            return False
        if not _git_lines(repo, "ls-files", "--", rel).strip():
            return False
    return True


def _review_rel(plan: str) -> str:
    """The repository-relative path of the plan-critical-review file of ``plan``."""
    return f"{HANDOFFS_DIR}/{plan}{REVIEW_SUFFIX}"


def _review_absent(repo: Path, plan: str) -> bool:
    """True when the plan-review file of ``plan`` is neither on disk nor tracked.

    A tracked file that is gone from the disk is a dirty file, not an absent one.

    Raises:
        lanes.Refusal: a git call fails.
    """
    rel = _review_rel(plan)
    if (repo / rel).exists():
        return False
    return not _git_lines(repo, "ls-files", "--", rel).strip()


def message_form_ok(text: str, sessions: Sequence[str]) -> bool:
    """True when ``text`` is exactly the start sentence for ``sessions`` (either order)."""
    match = START_SENTENCE_RE.fullmatch(text.strip())
    if match is None:
        return False
    return {match.group(1), match.group(2)} == set(sessions)


def _names(text: str, sid: str) -> bool:
    """True when ``text`` holds ``sid`` as a whole word."""
    return (
        re.search(r"(?<![A-Za-z0-9_])" + re.escape(sid) + r"(?![A-Za-z0-9_])", text)
        is not None
    )


def _brief_text(
    sid: str,
    grouping: str,
    plan_dir: str,
    clone: str,
    parent: str,
    slug: str,
    pilot: str = "B",
) -> str:
    """The worker brief of one pilot session."""
    return "\n".join(
        [
            f"# Pilot {pilot} worker brief: {sid}",
            "",
            f"You run session {sid} of {grouping} in the scratch clone {clone}.",
            f"The clone is at main commit {parent}. Work in the clone only.",
            "",
            f"Plan: {plan_dir} (read its implementation-plan.md and task.md first).",
            "Run the rows of task.md in order, test first, with the receipts form "
            "of AGENTS.md. Edit only the paths that the plan owns.",
            "",
            "Leave your changes uncommitted: do not commit, stash, reset, clean, "
            "push or merge. The coordinator snapshots the clone and lands the "
            "result on the replay route.",
            "",
            "This is a headless run: ending a turn ends the run. Run subagents "
            "and long commands in the foreground. Never end a turn to wait for "
            "a background task or subagent.",
            "",
            "If the plan asks you for an integration request, the id has the form "
            f"`{slug}/<B[:16]>/<n>`: B is the clone parent commit {parent}, B[:16] is "
            "its first 16 hex digits, and n counts up from 1.",
            "",
        ]
    )


def _clone_one(repo: Path, slug: str, sid: str) -> tuple[str, str]:
    """Make the scratch clone ``slug``; its path and its parent commit.

    Raises:
        lanes.Refusal: ``clone:<sid>`` when the clone call fails or prints no
            ``clone_ready`` line.
    """
    argv = [
        sys.executable,
        str(_tools_dir() / "executor_worktree.py"),
        "--root",
        str(repo),
        "clone",
        slug,
    ]
    code, out = _invoke(argv, cwd=repo, wait=True)
    last = [line.strip() for line in out.splitlines() if line.strip()]
    match = _CLONE_READY_RE.fullmatch(last[-1]) if last else None
    if code != 0 or match is None:
        raise lanes.Refusal(f"clone:{sid}", f"clone {slug} exited {code}")
    return match.group(1), match.group(2)


def _launch_one(clone: str, brief: Path, dispatch_id: str, sid: str) -> None:
    """Start the detached worker of one session.

    Raises:
        lanes.Refusal: ``launch:<sid>`` when the launch call fails.
    """
    argv = [
        shutil.which("pwsh") or "pwsh",
        "-NoProfile",
        "-File",
        str(_tools_dir() / "Invoke-ClaudeDispatch.ps1"),
        "-ModelClass",
        "coordinator",
        "-Kind",
        "exec",
        "-PermissionMode",
        "acceptEdits",
        "-WorkingDirectory",
        clone,
        "-PromptFile",
        str(brief),
        "-DispatchId",
        dispatch_id,
        "-TimeoutSec",
        str(WORKER_TIMEOUT_SEC),
    ]
    code, _out = _invoke(argv, cwd=Path(clone), wait=False)
    if code != 0:
        raise lanes.Refusal(f"launch:{sid}", f"launch {dispatch_id} exited {code}")


class _UsageRefusal(lanes.Refusal):
    """A refused argument: ``<verb>_bad:<reason>`` and exit 2 (``EXIT_USAGE``)."""


class _CharterRefusal(lanes.Refusal):
    """A refused charter: the reason alone on stdout, and exit 2 (``EXIT_USAGE``)."""


class _SlotSettled(lanes.Refusal):
    """A land refusal after which the run keeps the slot, or has freed it itself.

    ``_land_prepare`` does not abandon the run for it: a refused reconcile verdict
    keeps the slot for a new report, and a re-plan has already freed it (MEU-952).
    """


def _run_start(args: argparse.Namespace) -> int:
    """``start``: the O2 checks, then one clone and one launch per session.

    A key whose latest start line is complete prints ``start_repeat`` and changes
    nothing. A key whose latest start line is incomplete resumes: it runs the checks
    again for the sessions that the line does not show as started, then clones and
    launches only those sessions (EA-37, review R1-F4). A session that the line shows
    as started may have landed since, so its plan, fit and active checks do not run
    again (EA-39, review R2-F1).

    ``--role reconciler`` starts the reconciler of one reconcile request (MEU-952),
    and ``--pilot C`` starts the sessions of a pilot C file (MEU-954). Without them
    the AG3 start is unchanged.

    Raises:
        _UsageRefusal: ``pilot_flags``, ``grouping`` or ``message_flags`` when a flag
            that the start needs is missing, or a flag of another form is given;
            ``usage:store_campaign`` when only one of ``--store`` and ``--campaign``
            is given, or either is given to a reconciler or pilot C start.
    """
    store_given = args.store is not None
    if store_given != (args.campaign is not None) or (
        store_given and (args.role == "reconciler" or args.pilot == PILOT_C)
    ):
        raise _UsageRefusal(
            "usage:store_campaign",
            "--store and --campaign come together, and only for a worker start",
        )
    if args.role == "reconciler":
        return _run_reconciler_start(args)
    if args.pilot == PILOT_C:
        return _run_pilot_c_start(args)
    if args.pilots is not None or args.request is not None:
        raise _UsageRefusal(
            "pilot_flags", "--pilots needs --pilot C; --request needs --role reconciler"
        )
    if args.grouping is None:
        raise _UsageRefusal("grouping", "--grouping is required")
    if args.session is None or args.message_uuid is None:
        raise _UsageRefusal(
            "message_flags", "--session and --message-uuid are required"
        )
    repo = Path(args.repo).resolve()
    actions = read_actions(repo)
    prior = _key_start(actions, args.key)
    if prior is not None and _start_complete(prior):
        print(f"start_repeat {args.key}")
        return EXIT_OK
    ids = [item.strip() for item in args.sessions.split(",")]
    if len(ids) != 2 or not all(ids) or ids[0] == ids[1]:
        raise lanes.Refusal(
            "sessions", f"need two different session ids: {args.sessions}"
        )
    if prior is not None:
        _check_resume(prior, args, ids)
    done = _started_sessions(prior) if prior is not None else []
    pending = [sid for sid in ids if sid not in done]
    rev, _parts, sessions = compute_facts(repo, [args.grouping])
    if rev != args.rev:
        raise lanes.Refusal("stale_rev", f"the facts rev is {rev}")
    for sid in pending:
        if sid not in sessions:
            raise lanes.Refusal(
                f"session:{sid}", f"{args.grouping} has no session {sid}"
            )
    if all(sid in sessions for sid in ids):
        first, second = (sessions[sid] for sid in ids)
        shared = overlap(first.owns, second.owns)
        if shared:
            raise lanes.Refusal(
                f"overlap:{ids[0]}:{ids[1]}:{shared[0]}", "owns overlap"
            )
    plans, exempt = _check_plans(
        repo,
        args.grouping,
        sessions,
        pending,
        store=args.store,
        campaign=args.campaign,
    )
    try:
        _raw, text = rp._human_record(
            rp._open_repo(repo), args.session, args.message_uuid
        )
    except rp.Refusal as exc:
        raise lanes.Refusal(f"record:{exc.reason}", exc.detail) from None
    for sid in ids:
        if not _names(text, sid):
            raise lanes.Refusal(f"not_named:{sid}", "the message does not name it")
    if not message_form_ok(text, ids):
        raise lanes.Refusal("message_form", "not the start sentence")
    slugs = _start_slugs(ids, args.key)
    _check_one_operation(actions, args, pending)
    if args.dry_run:
        print("start_dry_ok " + ",".join(ids))
        return EXIT_OK
    small = _small_list(prior, ids, done, exempt)
    return _start_clones(
        args,
        repo,
        ids,
        slugs,
        prior,
        plans,
        rev,
        text,
        extra={SMALL_KEY: small} if small else None,
    )


def _small_list(
    prior: Mapping[str, Any] | None,
    ids: Sequence[str],
    done: Sequence[str],
    exempt: Sequence[str],
) -> list[str]:
    """The ``small`` list of a start line, in the order of ``ids``.

    It holds the started sessions that the prior line of a resumed key lists, and the
    pending sessions that this start admitted under the small-session exemption.
    """
    before = prior.get(SMALL_KEY, []) if prior is not None else []
    kept = {sid for sid in before if isinstance(sid, str) and sid in done}
    return [sid for sid in ids if sid in kept or sid in exempt]


def _check_plans(
    repo: Path,
    grouping: str,
    sessions: Mapping[str, Session],
    pending: Sequence[str],
    *,
    store: str | None = None,
    campaign: str | None = None,
) -> tuple[dict[str, Path], list[str]]:
    """The fit, plan, main-tree and committed checks of the sessions to start.

    A session with a tracked and clean plan-review file passes as before. With no
    such file on disk or in the index, and a ``store``,
    only the plan folder must be tracked and clean; then the session must pass the
    small-session exemption (``completion_preflight.py --plan-review``) and the
    admission screen of its declared write set. The second item is the sessions
    admitted under the exemption, in the order of ``pending``.

    Raises:
        lanes.Refusal: ``fit:<sid>:<reason>``, ``no_plan:<sid>``,
            ``main_tree_plan:<sid>``, ``plan_not_committed:<sid>``,
            ``plan_review:<sid>:<token>`` or ``screen:<sid>:<path>:<reason>``.
    """
    pins = _pinned_paths(repo)
    for sid in pending:
        reason = fit_reason(sessions[sid], pins)
        if reason is not None:
            raise lanes.Refusal(f"fit:{sid}:{reason}", "not a pilot session")
    plans: dict[str, Path] = {}
    for sid in pending:
        plans[sid] = plan_of(repo, grouping, sid)
        try:
            main_tree = runs_in_main_tree(repo, plans[sid])
        except (OSError, UnicodeDecodeError) as exc:
            raise lanes.Refusal(f"no_plan:{sid}", f"{plans[sid]}: {exc}") from None
        if main_tree:
            raise lanes.Refusal(f"main_tree_plan:{sid}", f"{plans[sid]} runs in main")
    exempt: list[str] = []
    for sid in pending:
        folder = plans[sid].parent
        small = store is not None and _review_absent(repo, folder.name)
        if not plan_committed(repo, plans[sid], review=not small):
            raise lanes.Refusal(f"plan_not_committed:{sid}", str(folder))
        if small and store is not None and campaign is not None:
            _admit_small(repo, sid, folder, sessions[sid], pins, store, campaign)
            exempt.append(sid)
    return plans, exempt


def _admit_small(
    repo: Path,
    sid: str,
    folder: Path,
    session: Session,
    pins: Sequence[str],
    store: str,
    campaign: str,
) -> None:
    """The exemption check and the admission screen of one small session.

    Raises:
        lanes.Refusal: ``plan_review:<sid>:<token>`` when the exemption check does not
            pass, ``screen:<sid>:<path>:<reason>`` for the first path of the declared
            write set that fails ``SCREEN_RULE``.
    """
    code, out = _invoke(
        [
            sys.executable,
            str(_tools_dir() / "completion_preflight.py"),
            "--plan-review",
            "--tree",
            str(repo),
            "--plan",
            folder.relative_to(repo).as_posix(),
            "--store",
            store,
            "--campaign",
            campaign,
            "--session",
            sid,
            "--repo",
            str(repo),
        ],
        cwd=repo,
        wait=True,
    )
    answer = _json_result(out)
    if code != 0 or answer.get("ok") is not True:
        token = answer.get("token")
        word = token if isinstance(token, str) and token.strip() else f"exit{code}"
        raise lanes.Refusal(f"plan_review:{sid}:{word.split()[0]}", out.strip()[-400:])
    try:
        failing = screen_write_set(session.owns, pins, folder.name)
    except ValueError as exc:
        raise lanes.Refusal(f"screen:{sid}:-:plan_slug_bad", str(exc)) from None
    if failing:
        path, reason = failing[0]
        raise lanes.Refusal(f"screen:{sid}:{path}:{reason}", "the write set fails")


def _start_slugs(ids: Sequence[str], key: str) -> list[str]:
    """The clone and dispatch name ``<sid lower>-<key>`` of each session.

    Raises:
        lanes.Refusal: ``slug:<sid>`` when a name is not a clone name.
    """
    slugs = [f"{sid.lower()}-{key}" for sid in ids]
    for sid, slug in zip(ids, slugs, strict=True):
        if ew.WORKTREE_SLUG_RE.fullmatch(slug) is None or not _DISPATCH_ID_RE.fullmatch(
            slug
        ):
            raise lanes.Refusal(f"slug:{sid}", f"{slug} is not a clone name")
    return slugs


def _start_clones(
    args: argparse.Namespace,
    repo: Path,
    ids: Sequence[str],
    slugs: Sequence[str],
    prior: Mapping[str, Any] | None,
    plans: Mapping[str, Path],
    rev: str,
    text: str | None,
    *,
    launch: bool = True,
    extra: Mapping[str, Any] | None = None,
    pilot: str = "B",
) -> int:
    """Clone (or reuse the clone of an incomplete start), brief and launch each session.

    With ``launch`` false (a pilot C fixture start) the sessions get a clone and no
    brief or worker. The start line is written after the last session, and also when
    a step fails after one clone exists, so a repeat of the key resumes.
    """
    done = _started_sessions(prior) if prior is not None else []
    clones: list[str] = (
        [str(clone) for clone in prior.get("clones", [])] if prior is not None else []
    )
    started: list[str] = [sid for sid in ids if sid in done]
    launched: list[tuple[str, str, str]] = []
    try:
        for at, (sid, slug) in enumerate(zip(ids, slugs, strict=True)):
            if sid in started:
                continue
            if at < len(clones):
                clone = clones[at]
                parent = _clone_parent(clone, slug, sid)
            else:
                clone, parent = _clone_one(repo, slug, sid)
                clones.append(clone)
            if launch:
                brief = DISPATCH_ROOT / args.key / f"{slug}-brief.md"
                try:
                    brief.parent.mkdir(parents=True, exist_ok=True)
                    body = _brief_text(
                        sid,
                        args.grouping,
                        plans[sid].parent.relative_to(repo).as_posix() + "/",
                        clone,
                        parent,
                        plans[sid].parent.name,
                        pilot,
                    )
                    brief.write_bytes(body.encode("utf-8"))
                except OSError as exc:
                    raise lanes.Refusal(f"brief:{sid}", f"{brief}: {exc}") from None
                _launch_one(clone, brief, slug, sid)
            started.append(sid)
            launched.append((sid, clone, slug))
    except (lanes.Refusal, result_snapshot.SnapshotRefusal):
        if clones:
            _append_action(
                repo,
                _start_record(args, ids, rev, text, clones, slugs, started, extra),
            )
        raise
    _append_action(
        repo, _start_record(args, ids, rev, text, clones, slugs, started, extra)
    )
    for sid, clone, slug in launched:
        print(f"start_ok {sid} clone={clone} dispatch={slug}")
    return EXIT_OK


def _read_request(request: Path) -> tuple[bytes, list[str]]:
    """The bytes and the two side runs of a reconcile request.

    Raises:
        _UsageRefusal: ``request`` when the file cannot be read or is not a request
            with exactly ``base``, ``sides`` (two run names) and ``paths``.
    """
    try:
        raw = request.read_bytes()
        data: object = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _UsageRefusal("request", f"{request}: {exc}") from None
    body = data if isinstance(data, dict) else {}
    sides = body.get("sides")
    if (
        set(body) != {"base", "sides", "paths"}
        or not isinstance(sides, list)
        or len(sides) != 2
        or not all(
            isinstance(run, str) and result_snapshot.RUN_RE.fullmatch(run)
            for run in sides
        )
    ):
        raise _UsageRefusal("request", f"{request} is not a reconcile request")
    return raw, [str(run) for run in sides]


def _ledger_session(common: Path, run: str) -> str | None:
    """The ``session`` of the result ledger of ``run``, or None when it has none."""
    data = _read_object(common / result_snapshot.LEDGER_FOLDER / f"{run}.json")
    session = data.get("session") if data is not None else None
    return session if isinstance(session, str) else None


def _run_reconciler_start(args: argparse.Namespace) -> int:
    """``start --role reconciler --request <file> --sessions <id>``.

    The ``--rev`` is the sha256 of the request bytes. The id must not be the ledger
    session of either side (``reconciler_is_author``, before any process). ``--dry-run``
    ends after the checks: no clone, no request file, no actions line and no launch.

    Raises:
        _UsageRefusal: ``request`` when ``--request`` is missing or bad.
        lanes.Refusal: ``sessions``, ``stale_rev``, ``reconciler_is_author`` and the
            refusals of ``_start_reconciler``.
    """
    if args.request is None:
        raise _UsageRefusal("request", "--role reconciler needs --request <file>")
    repo = Path(args.repo).resolve()
    actions = read_actions(repo)
    prior = _key_start(actions, args.key)
    if prior is not None and _start_complete(prior):
        print(f"start_repeat {args.key}")
        return EXIT_OK
    ids = [item.strip() for item in args.sessions.split(",")]
    if len(ids) != 1 or _DISPATCH_ID_RE.fullmatch(ids[0]) is None:
        raise lanes.Refusal("sessions", f"need one reconciler id: {args.sessions}")
    request = Path(args.request)
    raw, _sides = _read_request(request)
    rev = hashlib.sha256(raw).hexdigest()
    if rev != args.rev:
        raise lanes.Refusal("stale_rev", f"the request rev is {rev}")
    if args.dry_run:
        _reconciler_checks(repo, request, ids[0], args.key)
        print(f"start_dry_ok {ids[0]}")
        return EXIT_OK
    clone, slug = _start_reconciler(repo, request, ids[0], args.key, rev, prior)
    print(f"start_ok {ids[0]} clone={clone} dispatch={slug}")
    return EXIT_OK


def _reconciler_checks(
    repo: Path, request: Path, sid: str, key: str
) -> tuple[tuple[str, ...], str]:
    """``(sides, dispatch slug)`` of a reconciler start that may begin.

    Raises:
        lanes.Refusal: ``reconciler_is_author`` or ``slug:<sid>``.
    """
    _raw, sides = _read_request(request)
    common = _common_dir(repo)
    authors = [_ledger_session(common, run) for run in sides]
    if sid in authors:
        raise lanes.Refusal(
            "reconciler_is_author", f"{sid} is the ledger session of a side"
        )
    (slug,) = _start_slugs([sid], key)
    return tuple(sides), slug


def _start_reconciler(
    repo: Path,
    request: Path,
    sid: str,
    key: str,
    rev: str,
    prior: Mapping[str, Any] | None,
) -> tuple[str, str]:
    """One clone, R ``prepare`` and ``brief``, the brief file and one coordinator launch.

    The start line (role ``reconciler``) is written after the launch, and also when a
    step fails after the clone exists, so a repeat of the key reuses the clone.

    Raises:
        lanes.Refusal: ``reconciler_is_author`` (no process starts), ``slug:<sid>``,
            ``clone:<sid>``, ``reconcile_prepare:<reason>``, ``reconcile_brief:<reason>``,
            ``brief:<sid>`` or ``launch:<sid>``.
    """
    sides, slug = _reconciler_checks(repo, request, sid, key)
    clones: list[str] = (
        [str(item) for item in prior.get("clones", [])][:1] if prior is not None else []
    )

    def record(started: bool) -> dict[str, Any]:
        return {
            "key": key,
            "rev": rev,
            "action": "start",
            "role": "reconciler",
            "sessions": [sid],
            "request": request.as_posix(),
            "sides": list(sides),
            "clones": list(clones),
            "dispatch_ids": [slug] if clones else [],
            "started": [sid] if started else [],
            "complete": started,
            "at": _utc_now(),
        }

    try:
        if clones:
            _clone_parent(clones[0], slug, sid)
            clone = clones[0]
        else:
            clone, _parent = _clone_one(repo, slug, sid)
            clones.append(clone)
        tools = _tools_dir()
        tool = [sys.executable, str(tools / "replay_reconcile.py")]
        _step(
            [*tool, "prepare", "--request", str(request), "--clone", clone],
            "reconcile_prepare",
            repo,
        )
        brief_out = _step(
            [*tool, "brief", "--request", str(request)], "reconcile_brief", repo
        )
        brief_json = ""
        for line in brief_out.splitlines():
            if line.strip().startswith("reconcile_brief "):
                brief_json = line.strip().split(" ", 1)[1]
        brief = DISPATCH_ROOT / key / f"{slug}-brief.md"
        try:
            brief.parent.mkdir(parents=True, exist_ok=True)
            body = _reconciler_brief(sid, request, brief_json, clone)
            brief.write_bytes(body.encode("utf-8"))
        except OSError as exc:
            raise lanes.Refusal(f"brief:{sid}", f"{brief}: {exc}") from None
        _launch_one(clone, brief, slug, sid)
    except (lanes.Refusal, result_snapshot.SnapshotRefusal):
        if clones:
            _append_action(repo, record(False))
        raise
    _append_action(repo, record(True))
    return clone, slug


def _reconciler_brief(sid: str, request: Path, brief_json: str, clone: str) -> str:
    """The worker brief of one reconciler."""
    return "\n".join(
        [
            f"# Reconciler brief: {sid}",
            "",
            f"You reconcile the request {request.as_posix()} in the scratch clone "
            f"{clone}. Work in the clone only.",
            "",
            f"Read the brief {brief_json or '(the reconcile-brief.json beside the request)'} "
            "first: it names both sides, their handoffs, their intents (the "
            "implementation-plan.md of each changed plan) and their test ids.",
            "",
            "The clone holds the second side on the first, with conflict markers on each "
            "path that does not merge. Keep both changes on each path and remove every "
            "marker. Do not edit a denied path (conftest.py, the pytest configuration, a "
            "shared fixture). Keep every test id of both sides.",
            "",
            f"Then write {RECONCILE_REPORT_NAME} at the top of the clone with exactly the "
            'keys "verdict" ("both_kept" or "cannot_keep_both"), "session" (null for '
            'both_kept, else the side session to re-plan) and "notes".',
            "",
            "Leave your changes uncommitted: do not commit, stash, reset, clean, push or "
            "merge. The coordinator checks the clone and lands the result on the replay "
            "route.",
            "",
            "This is a headless run: ending a turn ends the run. Run subagents and long "
            "commands in the foreground. Never end a turn to wait for a background task "
            "or subagent.",
            "",
        ]
    )


def _pilot_bad(key: str, detail: str) -> NoReturn:
    """Refuse a pilots file: ``pilot_bad:<key>`` (exit 2) and one WARN record.

    Raises:
        _UsageRefusal: always.
    """
    lj.warn(
        "land_journal_refused",
        limit_name="pilots_schema",
        configured_value=PILOT_C_SCHEMA,
        observed_value=key,
        window="per call",
    )
    raise _UsageRefusal(f"pilot_bad:{key}", detail)


def _read_pilot_c(path: Path) -> tuple[dict[str, Any], str]:
    """The pilots file, checked against ``ag4-pilots/1``, and the sha256 of its bytes.

    Raises:
        _UsageRefusal: ``pilot_bad:<key>`` for the first key that is missing, extra
            or of a wrong form (``read`` for a file that cannot be read).
    """
    try:
        raw = path.read_bytes()
        data: object = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        _pilot_bad("read", f"{path}: {exc}")
    if not isinstance(data, dict):
        _pilot_bad("object", f"{path} is not a JSON object")
    body = cast(dict[str, Any], data)
    if body.get("schema") != PILOT_C_SCHEMA:
        _pilot_bad("schema", f"{path} is not an {PILOT_C_SCHEMA} file")
    wrong = sorted(set(body) ^ set(PILOT_C_KEYS))
    if wrong:
        _pilot_bad(wrong[0], f"{path}: the keys are {', '.join(PILOT_C_KEYS)}")
    if body["mode"] not in PILOT_C_MODES:
        _pilot_bad("mode", f"mode is one of {', '.join(PILOT_C_MODES)}")
    if body["state"] not in PILOT_C_STATES:
        _pilot_bad("state", f"state is one of {', '.join(PILOT_C_STATES)}")
    for key in ("decision", "pilot_main", "authority", "start"):
        if not isinstance(body[key], str) or not body[key]:
            _pilot_bad(key, f"{key} is a text")
    listed = body["sessions"]
    if not isinstance(listed, list) or not listed:
        _pilot_bad("sessions", "sessions is a list of session entries")
    names: list[str] = []
    for entry in cast(list[object], listed):
        if (
            not isinstance(entry, dict)
            or set(cast(dict[str, Any], entry)) != set(PILOT_C_SESSION_KEYS)
            or not all(
                isinstance(value, str) and value
                for value in cast(dict[str, Any], entry).values()
            )
        ):
            _pilot_bad("sessions", f"an entry has the keys {PILOT_C_SESSION_KEYS}")
        names.append(str(cast(dict[str, Any], entry)["session"]))
    if len(set(names)) != len(names):
        _pilot_bad("sessions", "a session is listed twice")
    pairs = body["overlap"]
    if not isinstance(pairs, list):
        _pilot_bad("overlap", "overlap is a list")
    for item in cast(list[object], pairs):
        entry = cast(dict[str, Any], item) if isinstance(item, dict) else {}
        sides = entry.get("sides")
        if (
            set(entry) != {"sides", "path"}
            or not isinstance(entry.get("path"), str)
            or not entry.get("path")
            or not isinstance(sides, list)
            or len(cast(list[object], sides)) != 2
            or len(set(map(str, cast(list[object], sides)))) != 2
            or not all(side in names for side in cast(list[object], sides))
        ):
            _pilot_bad("overlap", "an entry is {sides: [two listed sessions], path}")
    return body, hashlib.sha256(raw).hexdigest()


def _pilot_c_pairs(body: Mapping[str, Any]) -> set[tuple[frozenset[str], str]]:
    """The listed overlaps: the pair of sessions and the exact path."""
    return {
        (frozenset(str(side) for side in item["sides"]), str(item["path"]))
        for item in body["overlap"]
    }


def _run_pilot_c_start(args: argparse.Namespace) -> int:
    """``start --pilot C --pilots <file>``: two or three sessions of the pilots file.

    ``mode: fixture`` needs a repository that is not ``CANONICAL_REPO``, reads no
    typed record and launches no worker; ``mode: real`` needs the typed sentence
    ``Start pilot C with <a> and <b>.`` (or ``<a>, <b> and <c>``). An overlap is
    allowed only for a pair and the exact path that ``overlap`` lists.

    Raises:
        _UsageRefusal: ``pilots``, ``grouping`` or ``pilot_bad:<key>``.
        lanes.Refusal: ``pilot_not_ruled``, ``fixture_on_canonical``,
            ``message_flags``, ``sessions``, ``pilot_session:<s>``,
            ``pilot_needs_typed``, ``overlap:<a>:<b>:<path>`` and the AG3 refusals.
    """
    if args.pilots is None:
        raise _UsageRefusal("pilots", "--pilot C needs --pilots <file>")
    if args.grouping is None:
        raise _UsageRefusal("grouping", "--grouping is required")
    repo = Path(args.repo).resolve()
    actions = read_actions(repo)
    prior = _key_start(actions, args.key)
    if prior is not None and _start_complete(prior):
        print(f"start_repeat {args.key}")
        return EXIT_OK
    body, digest = _read_pilot_c(Path(args.pilots))
    if body["state"] != "ruled":
        raise lanes.Refusal("pilot_not_ruled", f"the pilots file is {body['state']}")
    fixture = body["mode"] == "fixture"
    if fixture:
        if _same_folder(str(repo)) == _same_folder(str(Path(CANONICAL_REPO).resolve())):
            raise lanes.Refusal(
                "fixture_on_canonical", f"{repo} is the canonical repository"
            )
        if args.session is not None or args.message_uuid is not None:
            raise lanes.Refusal(
                "message_flags", "a fixture start reads no typed record"
            )
    ids = [item.strip() for item in args.sessions.split(",")]
    if not 2 <= len(ids) <= 3 or not all(ids) or len(set(ids)) != len(ids):
        raise lanes.Refusal(
            "sessions", f"need two or three different session ids: {args.sessions}"
        )
    names = [str(entry["session"]) for entry in body["sessions"]]
    for sid in ids:
        if sid not in names:
            raise lanes.Refusal(
                f"pilot_session:{sid}", "the pilots file does not list it"
            )
    if not fixture and (args.session is None or args.message_uuid is None):
        raise lanes.Refusal(
            "pilot_needs_typed", "real sessions need the typed start sentence"
        )
    if prior is not None:
        _check_resume(prior, args, ids)
    done = _started_sessions(prior) if prior is not None else []
    pending = [sid for sid in ids if sid not in done]
    rev, _parts, sessions = compute_facts(repo, [args.grouping])
    if rev != args.rev:
        raise lanes.Refusal("stale_rev", f"the facts rev is {rev}")
    for sid in pending:
        if sid not in sessions:
            raise lanes.Refusal(
                f"session:{sid}", f"{args.grouping} has no session {sid}"
            )
    allowed = _pilot_c_pairs(body)
    for at, first in enumerate(ids):
        for second in ids[at + 1 :]:
            if first not in sessions or second not in sessions:
                continue
            for path in overlap(sessions[first].owns, sessions[second].owns):
                if (frozenset((first, second)), path) not in allowed:
                    raise lanes.Refusal(
                        f"overlap:{first}:{second}:{path}", "owns overlap not listed"
                    )
    plans, _exempt = _check_plans(repo, args.grouping, sessions, pending)
    text: str | None = None
    if not fixture:
        try:
            _raw, text = rp._human_record(
                rp._open_repo(repo), args.session, args.message_uuid
            )
        except rp.Refusal as exc:
            raise lanes.Refusal("pilot_needs_typed", exc.reason) from None
        match = PILOT_C_SENTENCE_RE.fullmatch(text.strip())
        named = [item for item in match.groups() if item] if match is not None else []
        if sorted(named) != sorted(ids):
            raise lanes.Refusal(
                "pilot_needs_typed", "not the sentence Start pilot C with <a> and <b>."
            )
    slugs = _start_slugs(ids, args.key)
    _check_one_operation(actions, args, pending)
    if args.dry_run:
        print("start_dry_ok " + ",".join(ids))
        return EXIT_OK
    extra = {
        "pilot": PILOT_C,
        "launch": "fixture" if fixture else "worker",
        "pilots_sha256": digest,
    }
    return _start_clones(
        args,
        repo,
        ids,
        slugs,
        prior,
        plans,
        rev,
        text,
        launch=not fixture,
        extra=extra,
        pilot=PILOT_C,
    )


def _key_start(
    actions: Sequence[Mapping[str, Any]], key: str
) -> Mapping[str, Any] | None:
    """The latest start line of ``key``, or None when the log has none."""
    for item in reversed(actions):
        if item.get("action") == "start" and item.get("key") == key:
            return item
    return None


def _start_complete(item: Mapping[str, Any]) -> bool:
    """True when a start line shows every one of its sessions as started.

    A line that holds ``complete`` uses it. An older line without it is complete
    when its ``started`` list holds every session or, without ``started`` too, when
    it has a clone and a dispatch id for every session.
    """
    if "complete" in item:
        return item.get("complete") is True
    sessions = [str(sid) for sid in item.get("sessions", [])]
    started = item.get("started")
    if isinstance(started, list):
        return all(sid in started for sid in sessions)
    return len(item.get("clones", [])) >= len(sessions) and len(
        item.get("dispatch_ids", [])
    ) >= len(sessions)


def _check_resume(
    prior: Mapping[str, Any], args: argparse.Namespace, ids: Sequence[str]
) -> None:
    """An incomplete start resumes only with the same sessions and the same record.

    Raises:
        lanes.Refusal: ``repeat_mismatch`` when ``--sessions``, ``--session`` or
            ``--message-uuid`` differs from the start line of the key.
    """
    message = prior.get("message")
    recorded = message if isinstance(message, Mapping) else {}
    if (
        [str(sid) for sid in prior.get("sessions", [])] != list(ids)
        or recorded.get("session") != args.session
        or recorded.get("uid") != args.message_uuid
    ):
        raise lanes.Refusal(
            "repeat_mismatch",
            f"key {args.key} has an incomplete start with other sessions or another record",
        )


def _started_sessions(item: Mapping[str, Any]) -> list[str]:
    """The sessions that a start line launched.

    A line with a ``started`` list names them. An older line without it launched
    every session it names (EA-39, review R2-F1).
    """
    started = item.get("started")
    if isinstance(started, list):
        return [str(sid) for sid in started]
    return [str(sid) for sid in item.get("sessions", [])]


def _active_start(
    actions: Sequence[Mapping[str, Any]], sid: str, own_key: str
) -> str | None:
    """The key of a start that launched ``sid`` under another key, not ended by a land.

    Only a session that the start launched is active; a session whose clone or
    launch failed is not (EA-39, review R2-F1). A resume line repeats the sessions
    that earlier lines of its key launched, so a line counts only the sessions it
    newly launched; a session that landed before the resume stays inactive
    (EA-40, review R3-F2).
    """
    active: str | None = None
    seen: dict[str, set[str]] = {}
    for item in actions:
        if item.get("action") == "start":
            key = str(item.get("key"))
            started = _started_sessions(item)
            launched = sid in started and sid not in seen.get(key, set())
            seen.setdefault(key, set()).update(started)
            if key != own_key and launched:
                active = key
        elif (
            item.get("action") == "land"
            and item.get("stage") == "commit"
            and item.get("session") == sid
        ):
            active = None
    return active


def _check_one_operation(
    actions: Sequence[Mapping[str, Any]], args: argparse.Namespace, ids: Sequence[str]
) -> None:
    """One typed record starts one operation; a session runs in one start at a time.

    The start lines of ``--key`` itself are left out, so an incomplete start can
    resume on its own key (EA-37, review R1-F2).

    Raises:
        lanes.Refusal: ``record_used:<key>`` when a start line of another key holds
            the record; ``active:<sid>:<key>`` when a start of another key names
            ``sid`` and no later land commit of ``sid`` follows it.
    """
    for item in actions:
        if item.get("action") != "start" or item.get("key") == args.key:
            continue
        message = item.get("message")
        if isinstance(message, Mapping) and message.get("uid") == args.message_uuid:
            raise lanes.Refusal(
                f"record_used:{item.get('key')}",
                "a recorded start used this typed record; type a new start sentence",
            )
    for sid in ids:
        key = _active_start(actions, sid, args.key)
        if key is not None:
            raise lanes.Refusal(
                f"active:{sid}:{key}",
                f"start {key} runs {sid} and has no land commit of it",
            )


def _clone_parent(clone: str, slug: str, sid: str) -> str:
    """The parent commit of the existing clone of ``sid``, from its clone marker.

    Raises:
        lanes.Refusal: ``resume_clone:<sid>`` when ``clone`` is not the scratch
            clone ``slug``.
    """
    marker = ew._clone_marker(Path(clone))
    if marker is None or marker.get("slug") != slug:
        raise lanes.Refusal(f"resume_clone:{sid}", f"{clone} is not the clone {slug}")
    return marker["parent"]


def _start_record(
    args: argparse.Namespace,
    ids: Sequence[str],
    rev: str,
    text: str | None,
    clones: Sequence[str],
    slugs: Sequence[str],
    started: Sequence[str],
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The actions-log line of a start: the sessions that were started so far.

    ``complete`` is true only when every session is started; a repeat of the key
    resumes an incomplete line (EA-37). The line holds no grant: the user's own
    typed record is the only authority, and only its location and digest are kept
    here (AC-951.8). A pilot C fixture start reads no record: its ``message`` is
    null, and ``extra`` adds ``pilot``, ``launch`` and ``pilots_sha256`` (MEU-954).
    """
    in_order = [sid for sid in ids if sid in started]
    record: dict[str, Any] = {
        "key": args.key,
        "rev": rev,
        "action": "start",
        "sessions": list(ids),
        "message": (
            None
            if text is None
            else {
                "session": args.session,
                "uid": args.message_uuid,
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
        ),
        "clones": list(clones),
        "dispatch_ids": list(slugs[: len(clones)]),
        "started": in_order,
        "complete": len(in_order) == len(ids),
        "at": _utc_now(),
    }
    if extra is not None:
        record.update(extra)
    return record


# -- land -------------------------------------------------------------------------------------


def _json_result(out: str) -> dict[str, Any]:
    """The JSON object that a tool printed: the whole text, else its last ``{`` line."""
    text = out.strip()
    candidates = [
        text,
        *reversed([line for line in text.splitlines() if line.startswith("{")]),
    ]
    for item in candidates:
        try:
            data = json.loads(item)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _bad_reason(out: str) -> str | None:
    """The reason of the first ``<verb>_bad:<reason>`` line of ``out``."""
    for line in out.splitlines():
        if "_bad:" in line:
            return (
                line.split("_bad:", 1)[1].strip().split()[0]
                if line.split("_bad:", 1)[1].strip()
                else None
            )
    return None


def _step(argv: Sequence[str], step: str, repo: Path) -> str:
    """Run one land step through the seam; its stdout.

    Raises:
        lanes.Refusal: ``<step>:<reason>`` when the step exits non-zero.
    """
    code, out = _invoke(argv, cwd=repo, wait=True)
    if code != 0:
        reason = _bad_reason(out) or f"exit{code}"
        raise lanes.Refusal(f"{step}:{reason}", out.strip()[-400:])
    return out


def _started_clone(actions: Sequence[Mapping[str, Any]], sid: str) -> tuple[str, str]:
    """The clone path and the dispatch id of ``sid`` from its start line.

    Raises:
        lanes.Refusal: ``not_started:<sid>`` when the log has no start line for it.
    """
    for item in reversed(actions):
        if item.get("action") != "start":
            continue
        listed = item.get("sessions", [])
        if sid in listed:
            at = list(listed).index(sid)
            clones = item.get("clones", [])
            ids = item.get("dispatch_ids", [])
            if at < len(clones) and at < len(ids):
                return str(clones[at]), str(ids[at])
    raise lanes.Refusal(
        f"not_started:{sid}", "the actions log has no start line for it"
    )


def _small_started(actions: Sequence[Mapping[str, Any]], sid: str) -> bool:
    """True when the latest start line of ``sid`` lists it in ``small``."""
    for item in reversed(actions):
        if item.get("action") != "start" or sid not in item.get("sessions", []):
            continue
        small = item.get(SMALL_KEY, [])
        return isinstance(small, list) and sid in small
    return False


def _screen_small(args: argparse.Namespace, repo: Path, run: str) -> None:
    """The C4 screen of a small session's result before its gate candidate.

    A session that its start line does not list in ``small`` gets no screen. The base
    and the commit come from the result ledger of ``run``.

    Raises:
        lanes.Refusal: ``screen:<path>:<reason>`` from the validator, or
            ``screen:ledger`` when the ledger has no base or commit.
    """
    if not _small_started(read_actions(repo), args.session):
        return
    ledger = _read_object(
        _common_dir(repo) / result_snapshot.LEDGER_FOLDER / f"{run}.json"
    )
    base = ledger.get("base") if ledger is not None else None
    commit = ledger.get("commit") if ledger is not None else None
    if not isinstance(base, str) or not isinstance(commit, str):
        raise lanes.Refusal(
            "screen:ledger", f"the ledger of {run} has no base or commit"
        )
    _step(
        [
            sys.executable,
            str(_tools_dir() / "validate_closeout_artifacts.py"),
            "--screen-c4",
            "--repo",
            str(repo),
            "--plan-slug",
            plan_of(repo, args.grouping[0], args.session, committed=True).parent.name,
            "--grouping",
            args.grouping[0],
            "--session",
            args.session,
            "--base",
            base,
            "--commit",
            commit,
        ],
        "screen",
        repo,
    )


def _scope_items(out: str) -> tuple[int, list[str]]:
    """The count of scope items in ``scope`` output, and its ``void`` lines."""
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    voids = [line for line in lines if line.startswith("void ")]
    items = [
        line
        for line in lines
        if line != result_snapshot.NO_SCOPE and not line.startswith("void ")
    ]
    return len(items), voids


def _land_prepare(
    args: argparse.Namespace,
    repo: Path,
    run: str,
    clone: str,
    dispatch_id: str,
    task_of: Callable[[], Path],
) -> int:
    """``land --stage prepare``: the slot, snapshot, fetch, replay check, candidate, scope.

    The run claims the final-validation slot first (MEU-953 ``FINAL_SLOT``), before the
    candidate of the authoritative gate exists: another run's slot refuses
    ``final_validation_busy:<run>`` (exit 4) with no process started. A prepare that
    fails after the claim writes ``abandoned`` and frees the slot, except a reconcile
    refusal that keeps the slot or has freed it itself (``_SlotSettled``, MEU-952).
    """
    lj.claim(repo, run, session=args.session, candidate=clone)
    try:
        return _land_prepare_claimed(args, repo, run, clone, dispatch_id, task_of)
    except _SlotSettled:
        raise
    except (lanes.Refusal, result_snapshot.SnapshotRefusal, OSError) as exc:
        reason = str(getattr(exc, "reason", "io"))
        try:
            lj.abandon(
                repo, run, session=args.session, reason=f"prepare_failed:{reason}"
            )
        except lj.JournalRefusal as journal:
            print(f"land_journal_refused:{journal.reason}", file=sys.stderr)
        raise


def _land_prepare_claimed(
    args: argparse.Namespace,
    repo: Path,
    run: str,
    clone: str,
    dispatch_id: str,
    task_of: Callable[[], Path],
) -> int:
    """The prepare steps of a run that holds the final-validation slot.

    ``task_of`` reads the plan's committed task.md; it runs only when the replay check
    needs it, so a refusal before that starts no further process.

    A replay check that refuses ``land_conflict:`` and left a reconcile request starts
    the reconciler of the run, prints ``land_reconciling`` and exits 4 with the slot
    held (MEU-952). A run with a started reconcile goes to ``_land_reconcile``; a run
    with a recorded ``both_kept`` reconcile prepares the reconcile run again.
    """
    latest = _latest_reconcile(read_actions(repo), run)
    if latest is not None and latest.get("stage") == "started":
        return _land_reconcile(args, repo, run, latest, task_of)
    if (
        latest is not None
        and latest.get("stage") == "done"
        and latest.get("verdict") == "both_kept"
    ):
        return _prepare_reconciled(args, repo, run, latest, task_of)
    _take_fetch(repo, run, clone, args.session, dispatch_id)
    task_md = task_of()
    code, replay_out = _replay_check(repo, run, task_md)
    if code != 0:
        request = (
            _common_dir(repo)
            / result_snapshot.LEDGER_FOLDER
            / run
            / RECONCILE_REQUEST_NAME
        )
        if "land_conflict:" in replay_out and request.is_file():
            return _reconcile_start(args, repo, run, request)
        reason = _bad_reason(replay_out) or f"exit{code}"
        raise lanes.Refusal(f"replay:{reason}", replay_out.strip()[-400:])
    return _prepare_candidate(args, repo, run, clone, run, replay_out, {})


def _take_fetch(
    repo: Path,
    run: str,
    clone: str,
    session: str,
    dispatch_id: str,
    author_vendor: str | None = None,
) -> None:
    """``result_snapshot.py take`` and ``fetch`` of one run.

    Raises:
        lanes.Refusal: ``take:<reason>`` or ``fetch:<reason>``.
    """
    python = sys.executable
    snap = str(_tools_dir() / "result_snapshot.py")
    _step([python, snap, "take", "--clone", clone, "--run", run], "take", repo)
    fetch = [
        python,
        snap,
        "fetch",
        "--clone",
        clone,
        "--run",
        run,
        "--session",
        session,
    ]
    if author_vendor is not None:
        fetch += ["--author-vendor", author_vendor]
    status = DISPATCH_ROOT / DISPATCH_FOLDER / dispatch_id / STATUS_NAME
    if status.is_file():
        fetch += ["--status", str(status)]
    _step(fetch, "fetch", repo)


def _replay_check(repo: Path, run: str, task_md: Path) -> tuple[int, str]:
    """``lanes.py land replay --check-only`` of the snapshot of ``run``: code and output."""
    return _invoke(
        [
            sys.executable,
            str(_tools_dir() / "lanes.py"),
            "land",
            "replay",
            "--snapshot",
            f"{lanes.RESULT_REF_PREFIX}{run}",
            "--task",
            str(task_md),
            "--check-only",
        ],
        cwd=repo,
        wait=True,
    )


def _prepare_candidate(
    args: argparse.Namespace,
    repo: Path,
    run: str,
    clone: str,
    scope_run: str,
    replay_out: str,
    extra: Mapping[str, Any],
) -> int:
    """The gate candidate and the scope of a checked replay; the land prepare line.

    ``scope_run`` is the run whose snapshot was replayed: ``run`` itself, or the
    reconcile run of a reconciled result (MEU-952). The prepare line keeps ``clone``,
    the clone the candidate was built from (the reconciler clone after a reconcile),
    for the boundary check of the commit stage, and ``boundary``, which marks a land
    that wrote ``boundary-gate.json`` (no such key: a land prepared before AG6).

    Raises:
        lanes.Refusal: ``screen:<path>:<reason>`` (a small session's change fails the
            C4 screen), ``candidate:<reason>``, ``candidate:none`` or
            ``scope:<reason>``.
    """
    tools = _tools_dir()
    python = sys.executable
    common = _common_dir(repo)
    _screen_small(args, repo, run)
    found = re.search(r"batch=(\S+)", replay_out)
    batch = (
        found.group(1)
        if found
        else str(
            common / result_snapshot.LEDGER_FOLDER / scope_run / "replay-batch.json"
        )
    )
    cand_out = _step(
        [
            python,
            str(tools / "executor_worktree.py"),
            "--root",
            str(repo),
            "gate-candidate",
            Path(clone).name,
            "--packet",
            batch,
        ],
        "candidate",
        repo,
    )
    candidate = ""
    for line in cand_out.splitlines():
        match = _CANDIDATE_READY_RE.fullmatch(line.strip())
        if match is not None:
            candidate = match.group(1)
    if not candidate:
        raise lanes.Refusal(
            "candidate:none", "gate-candidate printed no candidate path"
        )
    snap = str(tools / "result_snapshot.py")
    scope_out = _step([python, snap, "scope", "--run", scope_run], "scope", repo)
    count, _voids = _scope_items(scope_out)
    scope = str(count) if count else "none"
    _boundary_after_prepare(repo, run, candidate, clone)
    try:
        _write_applied(repo, run, replay_out)
    except OSError as exc:
        raise lanes.Refusal("applied_bad:io", str(exc)) from None
    _append_action(
        repo,
        {
            "key": args.key,
            "rev": args.rev,
            "action": "land",
            "stage": "prepare",
            "session": args.session,
            "run": run,
            "candidate": candidate,
            "clone": clone,
            "boundary": BOUNDARY_GATE_SCHEMA,
            "batch": batch,
            "scope": scope,
            **extra,
            "at": _utc_now(),
        },
    )
    print(
        f"land_prepared {args.session} run={run} candidate={candidate} batch={batch} scope={scope}"
    )
    return EXIT_OK


def _latest_reconcile(
    actions: Sequence[Mapping[str, Any]], run: str
) -> Mapping[str, Any] | None:
    """The latest reconcile line of ``run``, or None when the log has none."""
    for item in reversed(actions):
        if item.get("action") == "reconcile" and item.get("run") == run:
            return item
    return None


def _reconcile_start(
    args: argparse.Namespace, repo: Path, run: str, request: Path
) -> int:
    """Start the reconciler of ``run`` (or reuse a complete start); exit 4 (wait).

    The reconciler id is ``rc-<session>`` and its start key ``<key>-rc``; neither is
    a side author. The slot stays held for the run.

    Raises:
        lanes.Refusal: ``reconcile_key`` and the refusals of ``_start_reconciler``.
    """
    rsid = f"{RECONCILE_PREFIX}{args.session.lower()}"
    rkey = f"{args.key}{RECONCILE_RUN_SUFFIX}"
    if _KEY_RE.fullmatch(rkey) is None:
        raise lanes.Refusal("reconcile_key", f"{rkey} is not an action key")
    rev = hashlib.sha256(request.read_bytes()).hexdigest()
    prior = _key_start(read_actions(repo), rkey)
    if prior is not None and _start_complete(prior):
        clone = str(prior["clones"][0])
        slug = str(prior["dispatch_ids"][0])
    else:
        clone, slug = _start_reconciler(repo, request, rsid, rkey, rev, prior)
    _append_action(
        repo,
        {
            "key": args.key,
            "rev": args.rev,
            "action": "reconcile",
            "stage": "started",
            "session": args.session,
            "run": run,
            "reconciler": rsid,
            "reconcile_key": rkey,
            "clone": clone,
            "dispatch": slug,
            "request": request.as_posix(),
            "at": _utc_now(),
        },
    )
    print(f"land_reconciling {args.session} run={run} reconciler={rsid} clone={clone}")
    return EXIT_WAIT


def _land_reconcile(
    args: argparse.Namespace,
    repo: Path,
    run: str,
    pending: Mapping[str, Any],
    task_of: Callable[[], Path],
) -> int:
    """Check the reconciler's report, then re-plan one side or prepare the result.

    No report yet: ``land_reconciling`` and exit 4, with no process. A refused check
    or a verdict that re-plans the landed side keeps the slot
    (``reconcile:<reason>``, ``replan_landed:<s>``). ``cannot_keep_both:<s>`` of this
    session writes a ``replan`` line, frees the slot and moves no ref. ``both_kept``
    records the reconcile, snapshots the reconciler clone as ``<run>-rc``, writes the
    ``done`` reconcile line and prepares the candidate of the reconcile run.

    Raises:
        _SlotSettled: ``reconcile_run``, ``reconcile:<reason>``,
            ``replan_landed:<s>`` or ``cannot_keep_both:<s>``.
        lanes.Refusal: the refusals of the record, snapshot and prepare steps.
    """
    common = _common_dir(repo)
    rsid = str(pending.get("reconciler"))
    rclone = str(pending.get("clone"))
    request = Path(str(pending.get("request")))
    rrun = f"{run}{RECONCILE_RUN_SUFFIX}"
    if result_snapshot.RUN_RE.fullmatch(rrun) is None:
        raise _SlotSettled("reconcile_run", f"{rrun} is not a run name")
    report = Path(rclone) / RECONCILE_REPORT_NAME
    kept = common / result_snapshot.LEDGER_FOLDER / rrun / RECONCILE_REPORT_NAME
    if not report.is_file():
        if not kept.is_file():
            print(
                f"land_reconciling {args.session} run={run} reconciler={rsid} "
                f"clone={rclone}"
            )
            return EXIT_WAIT
        _move_file(kept, report)
    tool = [sys.executable, str(_tools_dir() / "replay_reconcile.py")]
    common_argv = ["--request", str(request), "--clone", rclone]
    code, out = _invoke([*tool, "check", *common_argv], cwd=repo, wait=True)
    if code != 0:
        reason = _bad_reason(out) or f"exit{code}"
        raise _SlotSettled(f"reconcile:{reason}", out.strip()[-400:])
    verdict: re.Match[str] | None = None
    delta: list[str] = []
    for line in out.splitlines():
        text = line.strip()
        if text.startswith("reconcile_delta "):
            delta.append(text.split(" ", 1)[1])
        found = _RECONCILE_OK_RE.fullmatch(text)
        if found is not None:
            verdict = found
    if verdict is None:
        raise _SlotSettled("reconcile:no_verdict", out.strip()[-400:])
    done: dict[str, Any] = {
        "key": args.key,
        "rev": args.rev,
        "action": "reconcile",
        "stage": "done",
        "session": args.session,
        "run": run,
        "reconciler": rsid,
        "reconcile_run": rrun,
        "clone": rclone,
        "verdict": verdict.group(1),
        "delta": delta,
    }
    replan = verdict.group(2)
    if replan is not None:
        if replan != args.session:
            raise _SlotSettled(
                f"replan_landed:{replan}",
                "the verdict re-plans a side that has landed; the reconciler writes a "
                "new report",
            )
        _append_action(repo, {**done, "at": _utc_now()})
        _append_action(
            repo,
            {
                "key": args.key,
                "rev": args.rev,
                "action": "replan",
                "session": args.session,
                "run": run,
                "at": _utc_now(),
            },
        )
        lj.abandon(repo, run, session=args.session, reason=f"replan:{args.session}")
        raise _SlotSettled(
            f"cannot_keep_both:{replan}",
            f"{args.session} goes back to planning; no ref moved",
        )
    _step(
        [
            *tool,
            "record",
            *common_argv,
            "--run",
            rrun,
            "--author",
            rsid,
            "--author-vendor",
            RECONCILER_VENDOR,
        ],
        "reconcile_record",
        repo,
    )
    kept.parent.mkdir(parents=True, exist_ok=True)
    _move_file(report, kept)
    reconcile_at = _utc_now()
    _take_fetch(
        repo,
        rrun,
        rclone,
        rsid,
        str(pending.get("dispatch")),
        author_vendor=RECONCILER_VENDOR,
    )
    line = {**done, "reconcile_at": reconcile_at, "at": reconcile_at}
    _append_action(repo, line)
    return _prepare_reconciled(args, repo, run, line, task_of)


def _prepare_reconciled(
    args: argparse.Namespace,
    repo: Path,
    run: str,
    done: Mapping[str, Any],
    task_of: Callable[[], Path],
) -> int:
    """The replay check and the candidate of the reconcile run of a ``both_kept`` line.

    The prepare line holds ``scope_run``, ``reconcile_run`` and ``reconcile_at`` for
    the gate-time check of the commit stage.

    Raises:
        lanes.Refusal: ``replay:<reason>`` and the refusals of ``_prepare_candidate``.
    """
    rrun = str(done.get("reconcile_run"))
    task_md = task_of()
    code, replay_out = _replay_check(repo, rrun, task_md)
    if code != 0:
        reason = _bad_reason(replay_out) or f"exit{code}"
        raise lanes.Refusal(f"replay:{reason}", replay_out.strip()[-400:])
    extra = {
        "scope_run": rrun,
        "reconcile_run": rrun,
        "reconcile_at": str(done.get("reconcile_at")),
        "reconciler": str(done.get("reconciler")),
    }
    clone = str(done.get("clone"))
    return _prepare_candidate(args, repo, run, clone, rrun, replay_out, extra)


def _land_commit(
    args: argparse.Namespace, repo: Path, run: str, task_of: Callable[[], Path]
) -> int:
    """``land --stage commit``: slot, gate, review, sync, then the journaled commit route.

    The run must hold the final-validation slot (``final_validation_not_owned``) and the
    gate run must have started after the claim (``gate_before_claim``, also for a gate
    record with no start time) and, for a reconciled result, after the reconcile
    (``gate_stale:reconcile``, MEU-952). A reconciled result replays, scopes and syncs
    the reconcile run, and the reconciler's recorded reviews count for it. The commit route runs inside ``land_journal.commit_land``,
    which journals the intent, the authority, the ref move and the sync, then writes the
    records, runs the carrier's audit, closes the land and frees the slot.

    With no ``--gate-run``, the plan's status at ``HEAD`` is read before the
    ``gate:missing`` refusal, so a completed plan refuses ``plan_not_approved`` (AG3
    EA-30). With a gate run, the slot and gate-time checks run first and start no
    process; the plan is read after them.

    The boundary check before the ref move (``_boundary_before_ref``) uses the clone
    that the prepare line names (the candidate's own clone, the reconciler clone after
    a reconcile); a prepare line without one falls back to the session's start clone.
    """
    if not args.gate_run:
        task_of()
        raise lanes.Refusal(
            "gate:missing", "--gate-run is required for the commit stage"
        )
    slot = lj.read_slot(repo)
    if slot is None or slot.get("run") != run:
        held = "free" if slot is None else str(slot.get("run"))
        lj._slot_warn(held)
        raise lj.JournalRefusal(
            "final_validation_not_owned", f"slot: {held}", lj.EXIT_REFUSED
        )
    started = _gate_started(Path(args.gate_run))
    claimed = _parse_time(slot.get("claimed_at"))
    if started is None or claimed is None or started < claimed:
        lj._slot_warn(f"gate started {started}")
        raise lanes.Refusal(
            "gate_before_claim",
            f"gate started {started}; the slot was claimed {claimed}",
        )
    tools = _tools_dir()
    python = sys.executable
    snap = str(tools / "result_snapshot.py")
    common = _common_dir(repo)
    prepared: Mapping[str, Any] = {}
    for item in reversed(read_actions(repo)):
        if (
            item.get("action") == "land"
            and item.get("stage") == "prepare"
            and item.get("run") == run
        ):
            prepared = item
            break
    reconcile_run = prepared.get("reconcile_run")
    scope_run = str(prepared.get("scope_run") or reconcile_run or run)
    if reconcile_run:
        reconciled = _parse_time(prepared.get("reconcile_at"))
        if reconciled is None or started < reconciled:
            raise lanes.Refusal(
                "gate_stale:reconcile",
                f"gate started {started}; the reconcile ended {reconciled}",
            )
    batch = str(
        prepared.get(
            "batch",
            common / result_snapshot.LEDGER_FOLDER / scope_run / "replay-batch.json",
        )
    )
    candidate = str(prepared.get("candidate", slot.get("candidate") or ""))
    commit_batch = str(tools / "commit_batch.py")
    code, out = _invoke(
        [
            python,
            commit_batch,
            "--repo",
            str(repo),
            "--check-gated",
            args.gate_run,
            "--packet",
            batch,
        ],
        cwd=repo,
        wait=True,
    )
    checked = _json_result(out)
    if code != 0 or checked.get("result") != "gated_ok":
        raise lanes.Refusal(
            f"gate:{checked.get('reason') or f'exit{code}'}", out.strip()[-400:]
        )
    scope_out = _step(
        [python, snap, "scope", "--run", scope_run, "--gate-run", args.gate_run],
        "scope",
        repo,
    )
    count, voids = _scope_items(scope_out)
    if voids:
        raise lanes.Refusal("void", "; ".join(voids))
    reviews = result_snapshot.recorded_reviews(common, args.session)
    reconciler = prepared.get("reconciler")
    if reconciler:
        for kind, key in result_snapshot.recorded_reviews(
            common, str(reconciler)
        ).items():
            reviews.setdefault(kind, key)
    if "worker" not in reviews:
        raise lanes.Refusal("worker_review", "no recorded worker review")
    if count and "integration" not in reviews:
        raise lanes.Refusal("integration_review", "no recorded integration review")
    task_md = task_of()
    _step(
        [
            python,
            str(tools / "lanes.py"),
            "land",
            "replay",
            "--snapshot",
            f"{lanes.RESULT_REF_PREFIX}{scope_run}",
            "--task",
            str(task_md),
            "--sync",
            batch,
        ],
        "sync",
        repo,
    )
    argv = [python, commit_batch, "--repo", str(repo)]
    direction: dict[str, str] | None = None
    if args.session_id:
        argv += ["--human-directed", "--gated", args.gate_run, "--packet", batch]
        argv += ["--session", args.session_id, "--message-uuid", args.message_uuid]
        carrier, op = "human_directed", f"human-{args.message_uuid}"
        direction = {"uid": str(args.message_uuid), "session": str(args.session_id)}
    else:
        argv += [
            "--phase",
            "exec",
            "--op",
            run,
            "--gated",
            args.gate_run,
            "--packet",
            batch,
        ]
        carrier, op = "grant", run
    intent = lj.batch_intent(
        repo,
        batch,
        op=op,
        carrier=carrier,
        plan=task_md.parent.name,
        candidate=candidate,
        direction=direction,
        required_reviews=required_reviews(scope_out.splitlines()),
        review_sessions=[str(args.session)] + ([str(reconciler)] if reconciler else []),
    )
    prepared_clone = prepared.get("clone")
    if isinstance(prepared_clone, str) and prepared_clone:
        cand_clone: str | None = prepared_clone
    else:
        try:
            cand_clone = _started_clone(read_actions(repo), args.session)[0]
        except lanes.Refusal:
            cand_clone = None
    legacy = bool(prepared) and "boundary" not in prepared
    _boundary_before_ref(
        repo, run, candidate, cand_clone, Path(args.gate_run), legacy=legacy
    )
    try:
        _write_validators(repo, run, intent, checked, args.gate_run)
    except OSError as exc:
        raise lanes.Refusal("validators_bad:io", str(exc)) from None

    def publish() -> dict[str, Any]:
        code, out = _invoke(argv, cwd=repo, wait=True)
        done = _json_result(out)
        if code != 0 or done.get("result") != "reconciled":
            raise lanes.Refusal(
                f"commit:{done.get('reason') or f'exit{code}'}", out.strip()[-400:]
            )
        return done

    landed = lj.commit_land(
        repo, run, session=args.session, intent=intent, publish=publish
    )
    sha = str(landed.get("commit", "none"))
    _append_action(
        repo,
        {
            "key": args.key,
            "rev": args.rev,
            "action": "land",
            "stage": "commit",
            "session": args.session,
            "run": run,
            "commit": sha,
            "gate_run": args.gate_run,
            "journal": str(landed.get("state")),
            "at": _utc_now(),
        },
    )
    if landed.get("state") != "closed":
        print(f"land_parked {args.session} commit={sha}")
        print(f"land_bad:parked:{run}")
        return EXIT_REFUSED
    print(f"land_done {args.session} commit={sha}")
    return EXIT_OK


def _gate_started(gate_run: Path) -> datetime | None:
    """The ``started_utc`` of ``<gate run>/gate.json``; None when it is missing or bad."""
    try:
        data = json.loads((gate_run / GATE_RECORD_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return _parse_time(data.get("started_utc")) if isinstance(data, dict) else None


def _land_abandon(args: argparse.Namespace, repo: Path) -> int:
    """``land --stage abandon --run <run>``: write ``abandoned`` and free the slot.

    A run that has consumed its authority cannot be abandoned
    (``abandon_after_consumption``); ``land_journal.py recover`` finishes it.
    """
    if not args.run:
        raise lanes.Refusal("abandon:run", "--run is required for the abandon stage")
    reason = str(args.reason or "abandoned")
    if len(reason) > ABANDON_REASON_MAX or "\n" in reason or "\r" in reason:
        raise lanes.Refusal("abandon:reason", "one line of at most 200 characters")
    state = lj.abandon(repo, str(args.run), session=args.session, reason=reason)
    _append_action(
        repo,
        {
            "key": args.key,
            "rev": args.rev,
            "action": "land",
            "stage": "abandon",
            "session": args.session,
            "run": str(args.run),
            "reason": reason,
            "journal": state,
            "at": _utc_now(),
        },
    )
    print(f"land_abandoned {args.run}")
    return EXIT_OK


def _run_land(args: argparse.Namespace) -> int:
    """``land``: one stage; a land journal refusal prints ``land_bad:<reason>``.

    The exit code of a journal refusal is its own for STOP (3) and a busy slot (4),
    else 1.
    """
    try:
        return _run_land_stage(args)
    except lj.JournalRefusal as exc:
        print(f"land_bad:{exc.reason}")
        if exc.detail:
            print(exc.detail, file=sys.stderr)
        if exc.code in (lj.EXIT_STOP, lj.EXIT_BUSY):
            return exc.code
        return EXIT_REFUSED


def _run_land_stage(args: argparse.Namespace) -> int:
    """The repeat check, the rev check, then the prepare, commit or abandon stage."""
    repo = Path(args.repo).resolve()
    actions = read_actions(repo)
    if any(
        item.get("action") == "land"
        and item.get("key") == args.key
        and item.get("stage") == args.stage
        for item in actions
    ):
        print(f"land_repeat {args.key}")
        return EXIT_OK
    rev, _parts, _sessions = compute_facts(repo, args.grouping or [])
    if rev != args.rev:
        raise lanes.Refusal("stale_rev", f"the facts rev is {rev}")
    if not args.grouping:
        raise lanes.Refusal("grouping", "--grouping is required")
    if (args.session_id is None) != (args.message_uuid is None):
        raise lanes.Refusal(
            "message_flags", "give both --session-id and --message-uuid, or neither"
        )
    if args.stage == "abandon":
        return _land_abandon(args, repo)
    if args.stage == "cleanup":
        return _land_cleanup(args, repo, actions)
    clone, dispatch_id = _started_clone(actions, args.session)
    run = f"{args.session.lower()}-{args.key}"
    if result_snapshot.RUN_RE.fullmatch(run) is None:
        raise lanes.Refusal("run_name", f"{run} is not a run name")
    grouping = args.grouping[0]

    def task_of() -> Path:
        return plan_of(repo, grouping, args.session, committed=True)

    if args.stage == "prepare":
        if _manual_waits(args, repo, run, grouping):
            print("land_wait:typed_direction")
            return lj.EXIT_STOP
        return _land_prepare(args, repo, run, clone, dispatch_id, task_of)
    return _land_commit(args, repo, run, task_of)

_MANUAL_AUTH_RE = re.compile(
    r"^\s*authorization:\s*\{\s*schema:\s*manual\s*\}\s*$", re.MULTILINE
)


def _manual_waits(
    args: argparse.Namespace, repo: Path, run: str, grouping: str
) -> bool:
    """True when a ``manual`` plan has no typed direction and the slot is free (959-i).

    The check reads the plan file and the slot in process and starts no process, so a
    wait is before the claim. A held slot (another run's) is not a wait: the claim
    refuses it as ``final_validation_busy``. A plan that cannot be read is not a wait;
    the stage refuses it in its own way.
    """
    if args.session_id:
        return False
    slot = lj.read_slot(repo)
    if slot is not None and slot.get("run") != run:
        return False
    try:
        task_md = plan_of(repo, grouping, args.session)
        text = task_md.read_text(encoding="utf-8")
    except (lanes.Refusal, OSError, UnicodeDecodeError):
        return False
    return _MANUAL_AUTH_RE.search(text) is not None


def required_reviews(scope_lines: Sequence[str]) -> list[str]:
    """The reviews a land needs, from the ``scope`` output lines (959-g).

    The worker review is always required. The integration review is required unless the
    scope prints only ``integration_review:none`` (or nothing).
    """
    lines = [line.strip() for line in scope_lines if line.strip()]
    if all(line == result_snapshot.NO_SCOPE for line in lines):
        return [REQUIRED_WORKER]
    return [REQUIRED_WORKER, REQUIRED_INTEGRATION]


def _capture_manifest_path(repo: Path, run: str) -> Path:
    """The capture manifest path: ``<common>/<LEDGER_FOLDER>/<run>/capture/manifest.json``."""
    return (
        _common_dir(repo)
        / result_snapshot.LEDGER_FOLDER
        / run
        / lj.CAPTURE_FOLDER
        / lj.CAPTURE_MANIFEST
    )


def _capture_manifest_ok(path: Path) -> bool:
    """True when the capture manifest is a ``capture-manifest/1`` that its files match."""
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(body, dict) or body.get("schema") != lj.CAPTURE_SCHEMA:
        return False
    files = body.get("files")
    if not isinstance(files, dict):
        return False
    for rel, digest in files.items():
        if not isinstance(rel, str) or not isinstance(digest, str):
            return False
        try:
            data = (path.parent / rel).read_bytes()
        except OSError:
            return False
        if hashlib.sha256(data).hexdigest() != digest:
            return False
    return True


def _land_cleanup(
    args: argparse.Namespace, repo: Path, actions: Sequence[Mapping[str, Any]]
) -> int:
    """``land --stage cleanup --run R --clone DIR``: capture the clone, then remove it (959-h).

    ``--clone`` is bound first (``_cleanup_clone_bound``): it must be the clone of the
    run ledger that the capture reads, for this session, or the stage refuses
    ``cleanup:clone`` before it captures or removes anything. The capture runs first
    and its manifest is checked; a failed capture prints ``capture_failed:<reason>``,
    exits 1 and keeps the clone. A clone that is gone with a checked capture manifest
    is ``cleanup_done`` and starts no process.

    Raises:
        lanes.Refusal: ``cleanup:run``, ``cleanup:clone``, ``run_name``,
            ``cleanup:clone_missing`` or ``cleanup:remove``.
    """
    if not args.run or not args.clone:
        raise lanes.Refusal("cleanup:args", "--run and --clone are required")
    run = str(args.run)
    if result_snapshot.RUN_RE.fullmatch(run) is None:
        raise lanes.Refusal("run_name", f"{run} is not a run name")
    clone = Path(args.clone)
    _cleanup_clone_bound(repo, run, str(args.session or ""), clone, actions)
    manifest = _capture_manifest_path(repo, run)
    record: dict[str, Any] = {
        "key": args.key,
        "rev": args.rev,
        "action": "land",
        "stage": "cleanup",
        "session": args.session,
        "run": run,
        "clone": clone.as_posix(),
    }
    if not clone.exists():
        if not _capture_manifest_ok(manifest):
            raise lanes.Refusal("cleanup:clone_missing", f"{clone} is gone, no capture")
        _append_action(repo, {**record, "result": "done", "at": _utc_now()})
        print("cleanup_done")
        return EXIT_OK
    tools = _tools_dir()
    python = sys.executable
    capture = [python, str(tools / "land_journal.py"), "--repo", str(repo)]
    capture += ["capture", "--run", run]
    try:
        _clone, dispatch_id = _started_clone(actions, args.session)
        receipts = DISPATCH_ROOT / DISPATCH_FOLDER / dispatch_id
    except lanes.Refusal:
        receipts = None
    if receipts is not None and receipts.is_dir():
        capture += ["--receipts", str(receipts)]
    code, out = _invoke(capture, cwd=repo, wait=True)
    if code != 0:
        found = re.search(r"capture_failed:(\S+)", out)
        print(f"capture_failed:{found.group(1) if found else f'exit{code}'}")
        return EXIT_REFUSED
    if not _capture_manifest_ok(manifest):
        print("capture_failed:manifest")
        return EXIT_REFUSED
    remove = [python, str(tools / "executor_worktree.py"), "--root", str(repo)]
    remove += ["remove", str(clone)]
    _step(remove, "cleanup:remove", repo)
    _append_action(repo, {**record, "result": "removed", "at": _utc_now()})
    print(f"cleanup_ok {run}")
    return EXIT_OK


def _cleanup_clone_bound(
    repo: Path,
    run: str,
    session: str,
    clone: Path,
    actions: Sequence[Mapping[str, Any]],
) -> None:
    """Bind the cleanup's ``--clone`` to the run before anything is captured (959-h).

    With a run ledger (``<run>.json`` in ``result_snapshot.LEDGER_FOLDER`` of the
    common dir, the file that ``land_journal.py capture`` reads), the ledger must name
    ``run``, its ``clone`` must be ``clone`` and its ``session`` must be ``session``
    or the reconciler ``rc-<session>`` of a reconcile run. With no ledger, ``clone``
    must be the clone of the session's start line. It reads files only and starts no
    process.

    Raises:
        lanes.Refusal: ``cleanup:clone`` when the clone is not the run's clone.
    """
    ledger_path = _common_dir(repo) / result_snapshot.LEDGER_FOLDER / f"{run}.json"
    if not ledger_path.is_file():
        try:
            started, _dispatch = _started_clone(actions, session)
        except lanes.Refusal:
            raise lanes.Refusal(
                "cleanup:clone", f"no ledger and no start line binds {clone}"
            ) from None
        if not _same_place(Path(started), clone):
            raise lanes.Refusal(
                "cleanup:clone", f"{clone} is not the start clone {started}"
            )
        return
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise lanes.Refusal("cleanup:clone", f"{ledger_path} cannot be read") from None
    if not isinstance(ledger, dict) or ledger.get("run") != run:
        raise lanes.Refusal(
            "cleanup:clone", f"{ledger_path} is not the ledger of {run}"
        )
    named = ledger.get("clone")
    if not isinstance(named, str) or not _same_place(Path(named), clone):
        raise lanes.Refusal("cleanup:clone", f"{clone} is not the ledger clone {named}")
    sessions = {session, f"{RECONCILE_PREFIX}{session.lower()}"}
    if not session or ledger.get("session") not in sessions:
        raise lanes.Refusal(
            "cleanup:clone",
            f"the ledger session {ledger.get('session')} is not {session}",
        )


class _BoundaryRefusal(Exception):
    """A boundary or manifest refusal; ``text`` is the whole printed line."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


def _validate_codebase() -> Any:
    """The ``validate_codebase`` module, imported on first use (it is large)."""
    name = f"{__package__}.validate_codebase" if __package__ else "validate_codebase"
    return importlib.import_module(name)


def _same_place(left: Path, right: Path) -> bool:
    """True when both paths resolve to one place."""
    try:
        return os.path.normcase(os.path.realpath(left)) == os.path.normcase(
            os.path.realpath(right)
        )
    except (OSError, ValueError):
        return False


def _candidate_content_tree(candidate: Path, *, require_marker: bool) -> str:
    """The content tree C of a gate candidate: its index, with tracked files equal to it.

    A gate candidate has ``HEAD`` detached at the parent P and its index and working
    files at C (``executor_worktree.py gate-candidate``), so C is ``git write-tree``,
    never ``HEAD^{tree}``. A tracked working file that differs from the index
    (``diff --name-only``, no CRLF conversion) is ``boundary_mismatch:tree``; untracked
    files are no part of C. When ``.git/gate-candidate.json`` exists, its ``tree`` must
    equal C (``boundary_mismatch:tree``); a marker that cannot be read is
    ``boundary_bad:gate-candidate.json``, and so is no marker when ``require_marker``.

    Raises:
        _BoundaryRefusal: the refusals above.
        lanes.Refusal: ``git:<command>`` when git fails.
    """
    vc = _validate_codebase()
    tree = _git_lines(candidate, "write-tree").strip()
    changed = _git_lines(
        candidate,
        "-c",
        "core.autocrlf=false",
        "diff",
        "--name-only",
        "--no-renames",
        "-z",
    )
    if any(changed.split("\0")):
        raise _BoundaryRefusal("boundary_mismatch:tree")
    git_dir = Path(_git_lines(candidate, "rev-parse", "--absolute-git-dir").strip())
    try:
        marker = vc._read_candidate_marker(git_dir / vc.GATE_CANDIDATE_MARKER)
    except vc.GateConfigError:
        raise _BoundaryRefusal("boundary_bad:gate-candidate.json") from None
    if marker is None:
        if require_marker:
            raise _BoundaryRefusal("boundary_bad:gate-candidate.json")
    elif marker["tree"] != tree:
        raise _BoundaryRefusal("boundary_mismatch:tree")
    return tree


def _boundary_state(
    candidate: Path, clone: Path | None, *, require_marker: bool = False
) -> dict[str, Any]:
    """The content tree, the dependency-tree digests and the environment digest of a candidate.

    The tree is the candidate's content tree C (``_candidate_content_tree``). The
    digests are ``gate_input_fingerprint(candidate).dependency_trees`` of
    ``tools/validate_codebase.py``. A dependency tree whose root is a link in the
    candidate is keyed by ``_stat_manifest`` of the same tree in ``clone`` when the link
    leads there; a link to another place is ``boundary_bad:dependency_trees``. An
    ``unresolved`` entry of the fingerprint is no refusal here: each candidate links
    its ``node_modules`` trees.

    Raises:
        _BoundaryRefusal: ``boundary_bad:candidate``, ``boundary_bad:dependency_trees``,
            ``boundary_bad:gate-candidate.json`` or ``boundary_mismatch:tree``.
    """
    vc = _validate_codebase()
    try:
        tree = _candidate_content_tree(candidate, require_marker=require_marker)
        fingerprint = vc.gate_input_fingerprint(candidate)
    except (lanes.Refusal, vc.GateIdentityError, OSError) as exc:
        raise _BoundaryRefusal(f"boundary_bad:candidate {exc}") from None
    trees: dict[str, str] = dict(fingerprint.dependency_trees)
    now = time.time_ns()
    for name in sorted(trees):
        if clone is None or not vc._is_link(candidate / name):
            continue
        if not _same_place(candidate / name, clone / name):
            raise _BoundaryRefusal("boundary_bad:dependency_trees")
        trees[name] = vc._stat_manifest(clone, name, now, [], [])
    return {
        "tree": tree,
        "dependency_trees": trees,
        "environment": vc.env_digest(dict(os.environ)),
    }


def _write_boundary(
    path: Path, schema: str, state: Mapping[str, Any]
) -> dict[str, Any]:
    """Write one boundary record (LF, sorted keys) and return it."""
    record: dict[str, Any] = {"schema": schema, **state, "written_utc": _utc_now()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return record


def _write_applied(repo: Path, run: str, replay_out: str) -> dict[str, Any] | None:
    """R1-F5: write ``applied.json`` of ``run`` from the output of the checked replay.

    The record names the replayed run, the P and T of the replay batch, the applied
    request ids (``replay_requests``) and the route: ``requests`` when the replay applied
    requests, ``none`` when it applied none. Proof 1 of the final audit reads it on the
    old route (a commit with no session result record). An output with no
    ``replay_ready`` line names no batch: the file is removed and None returned, so a
    stale record of an earlier prepare cannot prove this land.

    Raises:
        OSError: the file cannot be written or removed.
    """
    path = _common_dir(repo) / result_snapshot.LEDGER_FOLDER / run / lj.APPLIED_NAME
    ready = None
    ids: list[str] = []
    for line in replay_out.splitlines():
        text = line.strip()
        found = _REPLAY_READY_RE.match(text)
        if found is not None:
            ready = found
        listed = _REPLAY_REQUESTS_RE.fullmatch(text)
        if listed is not None:
            ids = [item for item in listed.group(1).split(",") if item]
    if ready is None:
        path.unlink(missing_ok=True)
        return None
    return _write_boundary(
        path,
        lj.APPLIED_SCHEMA,
        {
            "run": run,
            "replayed": ready.group(1),
            "route": "requests" if ids else "none",
            "parent": ready.group(2),
            "tree": ready.group(3),
            "ids": ids,
        },
    )


def _write_validators(
    repo: Path,
    run: str,
    intent: Mapping[str, Any],
    checked: Mapping[str, Any],
    gate_run: str,
) -> dict[str, Any]:
    """R1-F5: write ``validators.json`` of ``run`` from the ``--check-gated`` result.

    The record binds the gate result to the run and to the P and T of the land intent;
    ``gate.result`` is ``pass`` only for a ``gated_ok`` check, and ``gate.check`` keeps
    the check result as printed. Proof 3 of the final audit reads it.

    Raises:
        OSError: the file cannot be written.
    """
    path = _common_dir(repo) / result_snapshot.LEDGER_FOLDER / run / lj.VALIDATORS_NAME
    return _write_boundary(
        path,
        lj.VALIDATORS_SCHEMA,
        {
            "run": run,
            "parent": intent.get("parent"),
            "tree": intent.get("tree"),
            "gate": {
                "result": "pass" if checked.get("result") == "gated_ok" else "fail",
                "check": dict(checked),
                "gate_run": gate_run,
                "summary": _gate_word(gate_run),
            },
        },
    )


def _read_boundary(path: Path) -> dict[str, Any]:
    """Read a boundary record.

    Raises:
        _BoundaryRefusal: ``boundary_bad:record`` when the file is not a record with
            exactly the five keys and a known schema.
    """
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise _BoundaryRefusal("boundary_bad:record") from None
    if (
        not isinstance(body, dict)
        or set(body) != BOUNDARY_KEYS
        or body.get("schema") not in (BOUNDARY_GATE_SCHEMA, BOUNDARY_REF_SCHEMA)
        or not isinstance(body.get("dependency_trees"), dict)
    ):
        raise _BoundaryRefusal("boundary_bad:record")
    return body


def _boundary_diff(record: Mapping[str, Any], state: Mapping[str, Any]) -> None:
    """Refuse the first of tree, dependency trees and environment that differs.

    Raises:
        _BoundaryRefusal: ``boundary_mismatch:<field>``.
    """
    for field_name in BOUNDARY_FIELDS:
        if record.get(field_name) != state.get(field_name):
            raise _BoundaryRefusal(f"boundary_mismatch:{field_name}")


def _boundary_gate_check(record: Mapping[str, Any], gate_run: Path) -> None:
    """The gate record started after the boundary record, on the same tree and environment.

    The gate's tree is the nested ``candidate.tree`` that ``tools/validate_codebase.py``
    writes for a candidate gate (a record with no ``candidate`` object gives its
    top-level ``tree``); its environment is the top-level ``env_digest``. A record
    without both is ``boundary_bad:gate_record``.

    Raises:
        _BoundaryRefusal: ``boundary_bad:gate_record``, ``boundary_bad:gate_before_boundary``
            or ``boundary_mismatch:<tree|environment>``.
    """
    try:
        gate = json.loads((gate_run / GATE_RECORD_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise _BoundaryRefusal("boundary_bad:gate_record") from None
    if not isinstance(gate, dict):
        raise _BoundaryRefusal("boundary_bad:gate_record")
    started = _parse_time(gate.get("started_utc"))
    written = _parse_time(record.get("written_utc"))
    if started is None or written is None:
        raise _BoundaryRefusal("boundary_bad:gate_record")
    if started < written:
        raise _BoundaryRefusal("boundary_bad:gate_before_boundary")
    nested = gate.get("candidate")
    tree = nested.get("tree") if isinstance(nested, dict) else gate.get("tree")
    env = gate.get("env_digest")
    if not isinstance(tree, str) or not isinstance(env, str):
        raise _BoundaryRefusal("boundary_bad:gate_record")
    if tree != record.get("tree"):
        raise _BoundaryRefusal("boundary_mismatch:tree")
    if env != record.get("environment"):
        raise _BoundaryRefusal("boundary_mismatch:environment")


def _run_boundary(args: argparse.Namespace) -> int:
    """``boundary --candidate DIR [--clone DIR] (--write FILE | --compare FILE [--gate-run DIR])``.

    ``--write`` writes ``boundary-gate.json`` (``boundary_written <file>``). ``--compare``
    compares the candidate now with that record: ``boundary_ok`` (exit 0), or
    ``boundary_mismatch:<field>`` or ``boundary_bad:<reason>`` (exit 1).
    """
    candidate = Path(args.candidate)
    clone = Path(args.clone) if args.clone else None
    try:
        state = _boundary_state(candidate, clone)
        if args.write:
            _write_boundary(Path(args.write), BOUNDARY_GATE_SCHEMA, state)
            print(f"boundary_written {args.write}")
            return EXIT_OK
        record = _read_boundary(Path(args.compare))
        _boundary_diff(record, state)
        if args.gate_run:
            _boundary_gate_check(record, Path(args.gate_run))
    except _BoundaryRefusal as exc:
        print(exc.text)
        return EXIT_REFUSED
    except OSError as exc:
        print(f"boundary_bad:io {exc}")
        return EXIT_REFUSED
    print("boundary_ok")
    return EXIT_OK


def _batch_manifest(path: Path) -> dict[str, str | None]:
    """The ``paths`` of a ``batch-manifest/1`` file.

    Raises:
        _BoundaryRefusal: ``manifest_bad:batch`` for a file of another shape.
    """
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise _BoundaryRefusal("manifest_bad:batch") from None
    paths = body.get("paths") if isinstance(body, dict) else None
    if (
        not isinstance(body, dict)
        or set(body) != {"schema", "paths"}
        or body.get("schema") != MANIFEST_SCHEMA
        or not isinstance(paths, dict)
    ):
        raise _BoundaryRefusal("manifest_bad:batch")
    out: dict[str, str | None] = {}
    for rel, blob in paths.items():
        if not isinstance(rel, str) or not (blob is None or isinstance(blob, str)):
            raise _BoundaryRefusal("manifest_bad:batch")
        out[rel] = blob
    return out


def _changed_blobs(repo: Path, parent: str, commit: str) -> dict[str, str | None]:
    """The paths that ``parent..commit`` changes, each with its new blob (None: deleted).

    Raises:
        lanes.Refusal: ``git:diff-tree`` when git fails.
    """
    out = _git_lines(
        repo,
        "diff-tree",
        "-r",
        "--no-renames",
        "--no-abbrev",
        "--raw",
        "-z",
        parent,
        commit,
    )
    tokens = out.split("\0")
    changed: dict[str, str | None] = {}
    at = 0
    while at < len(tokens):
        token = tokens[at]
        if not token.startswith(":") or at + 1 >= len(tokens):
            at += 1
            continue
        fields = token[1:].split()
        if len(fields) >= 5:
            deleted = fields[4].startswith("D")
            changed[tokens[at + 1]] = None if deleted else fields[3]
        at += 2
    return changed


def _run_manifest_check(args: argparse.Namespace) -> int:
    """``manifest-check --repo DIR --parent P --commit C --batch FILE`` (959-f).

    The path set and the blobs of the batch equal ``P..C``: ``manifest_ok`` (exit 0), or
    ``manifest_bad:<path>`` for the first path (sorted) that differs (exit 1).
    """
    try:
        batch = _batch_manifest(Path(args.batch))
        expected = _changed_blobs(Path(args.repo), args.parent, args.commit)
    except _BoundaryRefusal as exc:
        print(exc.text)
        return EXIT_REFUSED
    except lanes.Refusal as exc:
        print(f"manifest_bad:{exc.reason}")
        return EXIT_REFUSED
    for rel in sorted(set(batch) | set(expected)):
        if rel not in batch or rel not in expected or batch[rel] != expected[rel]:
            print(f"manifest_bad:{rel}")
            return EXIT_REFUSED
    print("manifest_ok")
    return EXIT_OK


def _boundary_before_ref(
    repo: Path,
    run: str,
    candidate: str,
    clone: str | None,
    gate_run: Path,
    *,
    legacy: bool = False,
) -> None:
    """Compare the candidate with ``boundary-gate.json`` and write ``boundary-ref.json``.

    It runs directly before the ref moves (959-e). Missing evidence never skips it: no
    ``boundary-gate.json`` is ``boundary_bad:boundary-gate.json``, a candidate that is
    no work tree is ``boundary_bad:candidate``, a candidate without its gate-candidate
    marker is ``boundary_bad:gate-candidate.json`` and a ``boundary-ref.json`` that
    cannot be written is ``boundary_bad:boundary-ref.json``. Only ``legacy`` skips the
    check: the caller sets it for a land whose prepare line was written before AG6
    (a prepare line with no ``boundary`` key).

    Raises:
        lanes.Refusal: ``boundary_mismatch:<field>`` or ``boundary_bad:<reason>``.
    """
    if legacy:
        return
    store = _common_dir(repo) / result_snapshot.LEDGER_FOLDER / run
    gate_file = store / BOUNDARY_GATE_NAME
    try:
        if not gate_file.is_file():
            raise _BoundaryRefusal(f"boundary_bad:{BOUNDARY_GATE_NAME}")
        if not candidate or not (Path(candidate) / ".git").exists():
            raise _BoundaryRefusal("boundary_bad:candidate")
        record = _read_boundary(gate_file)
        _boundary_gate_check(record, gate_run)
        state = _boundary_state(
            Path(candidate), Path(clone) if clone else None, require_marker=True
        )
        _boundary_diff(record, state)
        try:
            _write_boundary(store / BOUNDARY_REF_NAME, BOUNDARY_REF_SCHEMA, state)
        except OSError:
            raise _BoundaryRefusal(f"boundary_bad:{BOUNDARY_REF_NAME}") from None
    except _BoundaryRefusal as exc:
        raise lanes.Refusal(exc.text, "the candidate changed after the gate") from None


def _boundary_after_prepare(
    repo: Path, run: str, candidate: str, clone: str | None
) -> None:
    """Write ``boundary-gate.json`` for a prepared candidate (959-e); the last act of prepare.

    A candidate that is no work tree writes nothing; the commit stage then refuses
    the missing record (``_boundary_before_ref``). A work tree must carry its
    gate-candidate marker, whose tree is the content tree the record holds.

    Raises:
        lanes.Refusal: ``boundary_bad:<reason>`` or ``boundary_mismatch:tree``.
    """
    if not (Path(candidate) / ".git").exists():
        return
    try:
        state = _boundary_state(
            Path(candidate), Path(clone) if clone else None, require_marker=True
        )
        store = _common_dir(repo) / result_snapshot.LEDGER_FOLDER / run
        _write_boundary(store / BOUNDARY_GATE_NAME, BOUNDARY_GATE_SCHEMA, state)
    except (_BoundaryRefusal, OSError) as exc:
        text = exc.text if isinstance(exc, _BoundaryRefusal) else "boundary_bad:io"
        raise lanes.Refusal(text, "the boundary record was not written") from None


# -- report -----------------------------------------------------------------------------------


def _parse_time(value: object) -> datetime | None:
    """An ISO 8601 UTC time (``Z`` or an offset), or None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _wait(start: datetime | None, end: datetime | None) -> str:
    """The seconds between two times, or ``n/a`` when one is unknown."""
    if start is None or end is None:
        return "n/a"
    return f"{max(0, int((end - start).total_seconds()))}s"


def _read_pilots(path: Path) -> dict[str, Any]:
    """The pilots file, checked against ``ag3-pilots/1``.

    Raises:
        lanes.Refusal: ``pilots`` for an unreadable file or a wrong shape.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise lanes.Refusal("pilots", f"{path}: {exc}") from None
    message = data.get("message") if isinstance(data, dict) else None
    listed = data.get("pilots") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or data.get("schema") != PILOT_SCHEMA
        or not isinstance(message, dict)
        or not isinstance(message.get("session"), str)
        or not isinstance(message.get("uid"), str)
        or not isinstance(listed, list)
        or not listed
        or not all(
            isinstance(p, dict) and isinstance(p.get("session"), str) for p in listed
        )
    ):
        raise lanes.Refusal("pilots", f"{path}: not an {PILOT_SCHEMA} file")
    return data


def _read_object(path: Path) -> dict[str, Any] | None:
    """The JSON object in ``path``, or None when the file is absent or not an object."""
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _same_folder(path: str) -> str:
    """A folder path in one comparable form (case, separators and dots)."""
    return os.path.normcase(os.path.normpath(path))


def _review_queue(actions: Sequence[Mapping[str, Any]], sid: str) -> str:
    """Each review round of the session, as ``worker <times>; integration <times>``.

    A review dispatch writes ``status.json`` with its ``kind``, ``working_directory``,
    ``start_utc`` and ``end_utc`` under ``DISPATCH_ROOT``. A review whose folder is the
    session's clone (from the start action) is a worker review; one whose folder is a
    candidate that a land prepare of the session names is an integration review. Every
    round counts, the rejected ones too, because the dispatch records each one and the
    ledger records only the accepted verdict. A dispatch whose kind does not end in
    ``review`` (the worker itself) is not a review. Each time is dispatch to verdict
    (``start_utc`` to ``end_utc``), in start order (AC-951.7, EA-34). ``n/a`` when the
    session has no review round.
    """
    folders: dict[str, str] = {}
    for item in actions:
        if item.get("action") == "start" and sid in item.get("sessions", []):
            clones = item.get("clones", [])
            at = list(item["sessions"]).index(sid)
            if isinstance(clones, list) and at < len(clones) and clones[at]:
                folders[_same_folder(str(clones[at]))] = "worker"
        elif (
            item.get("action") == "land"
            and item.get("session") == sid
            and item.get("stage") == "prepare"
            and item.get("candidate")
        ):
            folders[_same_folder(str(item["candidate"]))] = "integration"
    if not folders:
        return "n/a"
    root = DISPATCH_ROOT / DISPATCH_FOLDER
    try:
        listed = list(root.iterdir()) if root.is_dir() else []
    except OSError:
        listed = []
    rounds: dict[str, list[tuple[datetime, str]]] = {"worker": [], "integration": []}
    for folder in listed:
        status = _read_object(folder / STATUS_NAME)
        if status is None or not str(status.get("kind", "")).endswith("review"):
            continue
        cwd = status.get("working_directory")
        kind = folders.get(_same_folder(cwd)) if isinstance(cwd, str) and cwd else None
        start = _parse_time(status.get("start_utc"))
        if kind is None or start is None:
            continue
        rounds[kind].append((start, _wait(start, _parse_time(status.get("end_utc")))))
    cells = [
        f"{kind} " + ", ".join(wait for _start, wait in sorted(found))
        for kind, found in rounds.items()
        if found
    ]
    return "; ".join(cells) or "n/a"


def _first_gate(actions: Sequence[Mapping[str, Any]], sid: str) -> str:
    """The result of the first gate run on a candidate that the session prepared.

    A ``land --stage prepare`` action names its replay batch; the gate run of that
    candidate records the batch's sha256 as ``candidate.batch_sha256``. The first run
    is the earliest such record by ``started_utc`` (AC-951.7, ``PILOT_RED``), read
    under ``GATE_RUNS_ROOT`` and the folder of each gate run a land commit of the
    session names. Gate folders named for a time more than ``GATE_NAME_SLACK`` before
    the first prepare are not read. ``n/a`` when no such record exists.
    """
    digests: set[str] = set()
    roots: dict[str, Path] = {str(GATE_RUNS_ROOT): GATE_RUNS_ROOT}
    earliest: datetime | None = None
    for item in actions:
        if item.get("action") != "land" or item.get("session") != sid:
            continue
        if item.get("stage") == "commit" and item.get("gate_run"):
            parent = Path(str(item["gate_run"])).parent
            roots.setdefault(str(parent), parent)
        if item.get("stage") != "prepare":
            continue
        at = _parse_time(item.get("at"))
        if at is not None and (earliest is None or at < earliest):
            earliest = at
        try:
            batch = Path(str(item.get("batch"))).read_bytes()
        except OSError:
            continue
        digests.add(hashlib.sha256(batch).hexdigest())
    if not digests:
        return "n/a"
    folders: dict[str, Path] = {}
    for root in roots.values():
        try:
            listed = list(root.iterdir()) if root.is_dir() else []
        except OSError:
            listed = []
        for folder in listed:
            folders.setdefault(str(folder.resolve()), folder)
    first: tuple[datetime, str, dict[str, Any]] | None = None
    for folder in folders.values():
        try:
            named = datetime.strptime(folder.name[:16], "%Y%m%dT%H%M%SZ").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            named = None
        if (
            named is not None
            and earliest is not None
            and named < earliest - GATE_NAME_SLACK
        ):
            continue
        record = _read_object(folder / GATE_RECORD_NAME)
        candidate = record.get("candidate") if record is not None else None
        if (
            record is None
            or not isinstance(candidate, dict)
            or candidate.get("batch_sha256") not in digests
        ):
            continue
        started = _parse_time(record.get("started_utc"))
        if started is None:
            continue
        if first is None or (started, folder.name) < (first[0], first[1]):
            first = (started, folder.name, record)
    if first is None:
        return "n/a"
    summary = first[2].get("summary")
    summary = summary if isinstance(summary, dict) else {}
    passed, failed = summary.get("passed"), summary.get("blocking_failed")
    if passed is True:
        result = "pass"
    elif passed is False:
        count = failed if isinstance(failed, int) else "?"
        result = f"fail ({count} blocking failed)"
    else:
        result = "unknown"
    return f"{result}: {first[1]}"


def _ready_to_land(slug: str, landed: datetime) -> datetime | None:
    """The end of the latest successful worker attempt of ``slug`` before the land.

    The attempts are the dispatch folder ``slug`` and its continuations
    ``slug-rN``. Only a worker (``exec``) attempt with exit code 0 that ended no
    later than ``landed`` counts; a failed attempt is never readiness. None when
    no attempt counts (EA-40, review R3-F1).
    """
    folder_re = re.compile(rf"{re.escape(slug)}(?:-r[0-9]+)?")
    root = DISPATCH_ROOT / DISPATCH_FOLDER
    try:
        folders = [
            entry
            for entry in root.iterdir()
            if entry.is_dir() and folder_re.fullmatch(entry.name)
        ]
    except OSError:
        return None
    ready: datetime | None = None
    for folder in folders:
        try:
            loaded = json.loads((folder / STATUS_NAME).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(loaded, dict):
            continue
        exit_code = loaded.get("exit_code")
        if (
            loaded.get("kind") != "exec"
            or isinstance(exit_code, bool)
            or exit_code != 0
        ):
            continue
        end = _parse_time(loaded.get("end_utc"))
        if (
            end is None
            or (end.tzinfo is None) != (landed.tzinfo is None)
            or end > landed
        ):
            continue
        if ready is None or end > ready:
            ready = end
    return ready


def _report_row(
    repo: Path,
    sid: str,
    record_time: datetime | None,
    actions: Sequence[Mapping[str, Any]],
) -> list[str]:
    """The five cells of one pilot session.

    The wait to start runs from the typed record to the first worker attempt's
    start. The wait to land runs from the end of the latest successful worker
    attempt before the land, never from a failed one (EA-40, review R3-F1).
    """
    start_line: Mapping[str, Any] | None = None
    for item in reversed(actions):
        if item.get("action") == "start" and sid in item.get("sessions", []):
            start_line = item
            break
    status: Mapping[str, Any] = {}
    slug = ""
    if start_line is not None:
        listed = list(start_line["sessions"])
        ids = start_line.get("dispatch_ids", [])
        at = listed.index(sid)
        if at < len(ids):
            slug = str(ids[at])
            path = DISPATCH_ROOT / DISPATCH_FOLDER / slug / STATUS_NAME
            try:
                loaded = (
                    json.loads(path.read_text(encoding="utf-8"))
                    if path.is_file()
                    else {}
                )
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                loaded = {}
            status = loaded if isinstance(loaded, dict) else {}
    began = _parse_time(status.get("start_utc")) or (
        _parse_time(start_line.get("at")) if start_line is not None else None
    )
    land_line = next(
        (
            item
            for item in reversed(actions)
            if item.get("action") == "land"
            and item.get("stage") == "commit"
            and item.get("session") == sid
        ),
        None,
    )
    landed = _parse_time(land_line.get("at")) if land_line is not None else None
    if landed is None:
        land_wait = "n/a"
    else:
        ready = _ready_to_land(slug, landed) if slug else None
        land_wait = (
            _wait(ready, landed)
            if ready is not None
            else "unavailable (no successful worker run before the land)"
        )
    queue = _review_queue(actions, sid)
    gate = _first_gate(actions, sid)
    return [
        sid,
        _wait(record_time, began),
        land_wait,
        queue.replace("|", "/"),
        gate.replace("|", "/"),
    ]


def _pilot_c_start(actions: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The latest pilot C start line.

    Raises:
        lanes.Refusal: ``pilot_c_start`` when the actions log has none.
    """
    for item in reversed(actions):
        if item.get("action") == "start" and item.get("pilot") == PILOT_C:
            return item
    raise lanes.Refusal("pilot_c_start", "the actions log has no pilot C start")


def _gate_word(gate_run: object) -> str:
    """``passed``, ``failed`` or ``none`` from ``summary.passed`` of a gate record."""
    if not isinstance(gate_run, str) or not gate_run:
        return "none"
    record = _read_object(Path(gate_run) / GATE_RECORD_NAME)
    summary = record.get("summary") if record is not None else None
    if not isinstance(summary, dict):
        return "none"
    passed = cast(dict[str, Any], summary).get("passed")
    return "passed" if passed is True else "failed"


def _review_words(common: Path, *sessions: str) -> str:
    """The recorded (approved) review kinds of ``sessions``, or ``none recorded``."""
    kinds: set[str] = set()
    for sid in sessions:
        try:
            kinds.update(result_snapshot.recorded_reviews(common, sid))
        except result_snapshot.SnapshotRefusal:
            continue
    return ", ".join(f"{kind} approved" for kind in sorted(kinds)) or "none recorded"


def _land_commits(
    actions: Sequence[Mapping[str, Any]], sessions: Sequence[str]
) -> list[Mapping[str, Any]]:
    """The ``land --stage commit`` lines of ``sessions``."""
    return [
        item
        for item in actions
        if item.get("action") == "land"
        and item.get("stage") == "commit"
        and item.get("session") in sessions
    ]


def _landed_sessions(
    actions: Sequence[Mapping[str, Any]], sessions: Sequence[str]
) -> list[str]:
    """The sessions with a ``landed`` line or a closed land commit line."""
    landed: set[str] = set()
    for item in actions:
        sid = item.get("session")
        if sid not in sessions:
            continue
        if item.get("action") == "landed" or (
            item.get("action") == "land"
            and item.get("stage") == "commit"
            and item.get("journal") == "closed"
        ):
            landed.add(str(sid))
    return [sid for sid in sessions if sid in landed]


def _reconcile_rows(
    common: Path,
    actions: Sequence[Mapping[str, Any]],
    sessions: Sequence[str],
) -> list[list[str]]:
    """One row per reconciled run: run, session, reconciler, verdict, gate, reviews."""
    order: list[str] = []
    rows: dict[str, dict[str, str]] = {}
    for item in actions:
        if item.get("action") != "reconcile" or item.get("session") not in sessions:
            continue
        run = str(item.get("run"))
        if run not in rows:
            order.append(run)
            rows[run] = {
                "session": str(item.get("session")),
                "reconciler": "",
                "verdict": "pending",
            }
        if item.get("reconciler"):
            rows[run]["reconciler"] = str(item.get("reconciler"))
        if item.get("stage") == "done":
            rows[run]["verdict"] = str(item.get("verdict") or "pending")
    gates = {
        str(item.get("run")): _gate_word(item.get("gate_run"))
        for item in _land_commits(actions, sessions)
    }
    table: list[list[str]] = []
    for run in order:
        row = rows[run]
        reconciler = row["reconciler"] or "none"
        table.append(
            [
                run,
                row["session"],
                reconciler,
                row["verdict"],
                gates.get(run, "none"),
                _review_words(common, reconciler, row["session"]),
            ]
        )
    return table


def _recovery_seen(lines: Sequence[Mapping[str, Any]]) -> str:
    """The crash states that a land journal shows a recovery from, or ``none``.

    A second ``intent`` is a land that ran again with no publication (state 1); an
    ``authority_consumed`` from the reflog is a publication that recovery recorded
    (state 3). Recovery from another state adds no mark that a normal land does not.
    """
    seen: list[str] = []
    if sum(1 for line in lines if line["step"] == "intent") > 1:
        seen.append("crash_state:1 land_again")
    if any(
        line["step"] == "authority_consumed" and line["facts"].get("from") == "reflog"
        for line in lines
    ):
        seen.append("crash_state:3 reflog")
    return ", ".join(seen) or "none"


def _journal_rows(repo: Path) -> list[list[str]]:
    """One row per land journal: run, last step, state now, recovery seen."""
    try:
        folder = lj._folder(lj._repo(repo))
    except lj.JournalRefusal:
        return []
    rows: list[list[str]] = []
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        run = path.stem
        if path.name == lj.CLEARED_NAME or lj.RUN_RE.fullmatch(run) is None:
            continue
        try:
            lines = lj.read(repo, run)
            last = str(lines[-1]["step"]) if lines else "none"
            state = lj.classify(repo, run) if lines else "none"
            seen = _recovery_seen(lines)
        except lj.JournalRefusal as exc:
            last, state, seen = "unreadable", exc.reason, "none"
        rows.append([run, last, state, seen])
    return rows


def _prior_reports(paths: Sequence[str]) -> tuple[Path | None, Path | None]:
    """The pilot A and the pilot B report of ``--prior``.

    A file named ``pilot-a-report`` or ``pilot-b-report`` goes to its own pilot; any
    other file fills the free places in order.
    """
    found: dict[str, Path] = {}
    rest: list[Path] = []
    for item in paths[:2]:
        path = Path(item)
        match = _PRIOR_NAME_RE.search(path.name.lower())
        if match is not None and match.group(1) not in found:
            found[match.group(1)] = path
        else:
            rest.append(path)
    for name in ("a", "b"):
        if name not in found and rest:
            found[name] = rest.pop(0)
    return found.get("a"), found.get("b")


def _prior_cells(path: Path | None, name: str) -> dict[str, str]:
    """The ``| <stop event> | <value> |`` cells of an earlier pilot report.

    A missing or unreadable report gives ``no data: no pilot <name> report`` for each
    event; a report without the row of an event gives ``no data: no row in the pilot
    <name> report``.
    """
    missing = f"no data: no pilot {name} report"
    if path is None:
        return {event: missing for event, _check in STOP_EVENTS}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {event: missing for event, _check in STOP_EVENTS}
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = _PRIOR_ROW_RE.match(line.strip())
        if match is not None and match.group(1) in dict(STOP_EVENTS):
            found.setdefault(match.group(1), match.group(2) or "no value")
    return {
        event: found.get(event, f"no data: no row in the pilot {name} report")
        for event, _check in STOP_EVENTS
    }


def _pilot_c_cells(
    repo: Path,
    common: Path,
    actions: Sequence[Mapping[str, Any]],
    sessions: Sequence[str],
    journals: Sequence[Sequence[str]],
) -> dict[str, str]:
    """The pilot C count of each stop event, with what was counted."""
    commits = _land_commits(actions, sessions)
    stop = 1 if lj.read_stop(repo) is not None else 0
    parked = sum(1 for item in commits if item.get("journal") != "closed")
    unreviewed = 0
    for sid in _landed_sessions(actions, sessions):
        try:
            reviews = result_snapshot.recorded_reviews(common, sid)
        except result_snapshot.SnapshotRefusal:
            reviews = {}
        if "worker" not in reviews:
            unreviewed += 1
    crashed = sum(1 for row in journals if row[2] not in ("closed", "none"))
    no_gate = sum(1 for item in commits if _gate_word(item.get("gate_run")) != "passed")
    return {
        "A publication with no authority": (
            f"{stop + parked} (journal STOP records and lands that did not close)"
        ),
        "A publication with no review": (
            f"{unreviewed} (landed sessions with no recorded worker review)"
        ),
        "Lost work": f"{crashed} (land journals left in a crash state)",
        "A false gate proof": f"{no_gate} (lands with no passing gate record)",
    }


def _run_pilot_c_report(args: argparse.Namespace) -> int:
    """``report --pilot C``: the reconciles, the crash states and the stop-event table.

    ``--prior`` gives the pilot A and the pilot B report (``_prior_reports``); a missing
    one gives ``no data:`` cells. Only the report file changes.

    Raises:
        lanes.Refusal: ``pilot_c_start`` or ``write``.
    """
    repo = Path(args.repo).resolve()
    common = _common_dir(repo)
    actions = read_actions(repo)
    start = _pilot_c_start(actions)
    sessions = [str(sid) for sid in start.get("sessions", [])]
    landed = _landed_sessions(actions, sessions)
    reconciles = _reconcile_rows(common, actions, sessions)
    journals = _journal_rows(repo)
    path_a, path_b = _prior_reports(args.prior)
    prior_a = _prior_cells(path_a, "A")
    prior_b = _prior_cells(path_b, "B")
    own = _pilot_c_cells(repo, common, actions, sessions, journals)
    fixture = start.get("launch") == "fixture"
    lines = [
        "# Pilot C report",
        "",
        f"Sessions: {', '.join(sessions)} (start key {start.get('key')}, "
        f"launch {start.get('launch') or 'worker'}).",
        "",
        "## Reconciles",
        "",
        f"Reconcile count: {len(reconciles)}",
        "",
        "| Run | Session | Reconciler | Verdict | Gate after | Review findings |",
        "| --- | --- | --- | --- | --- | --- |",
        *("| " + " | ".join(row) + " |" for row in reconciles),
        "",
        "## Crash recovery",
        "",
    ]
    if journals:
        lines += [
            "| Run | Last step | State | Recovery seen |",
            "| --- | --- | --- | --- |",
            *("| " + " | ".join(row) + " |" for row in journals),
        ]
    else:
        lines.append("No land journal.")
    stop = lj.read_stop(repo)
    lines.append("")
    lines.append(
        f"Journal STOP: {stop['run']}." if stop is not None else "Journal STOP: none."
    )
    lines.append("")
    lines += [f"no data: {sid} not landed" for sid in sessions if sid not in landed]
    lines += [
        "",
        "## Pilots A to C against the stop events",
        "",
        "| Stop event | Pilot A | Pilot B | Pilot C | Check |",
        "| --- | --- | --- | --- | --- |",
        *(
            f"| {event} | {prior_a[event]} | {prior_b[event]} | {own[event]} | {check} |"
            for event, check in STOP_EVENTS
        ),
        "",
        "## Limits",
        "",
        (
            "The pilot C sessions are fixture sessions in a disposable pilot "
            "repository; the worker verdicts, the plan reviews and the land directions "
            "are fixture records, not a worker run or a typed human message."
            if fixture
            else "The pilot C sessions are real sessions started by a typed sentence."
        ),
        "The pilot C counts come from the actions log, the land journals and the "
        "ledger of this repository only; the pilot A and B cells come from their "
        "reports.",
        "The crash trial kills the process tree of a land. It does not test a power "
        "loss: it proves nothing about a write that the disk did not flush.",
        "The recovery column shows states 1 and 3 only: recovery from state 2, 5 or 6 "
        "adds no mark to a journal that a normal land does not.",
        "",
    ]
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes("\n".join(lines).encode("utf-8"))
    except OSError as exc:
        raise lanes.Refusal("write", f"{out}: {exc}") from None
    print(f"report_ok {out.as_posix()}")
    return EXIT_OK


def _run_report(args: argparse.Namespace) -> int:
    """``report``: write the pilot report table; only the report file changes.

    ``--pilot C`` writes the pilot C report (MEU-954); any other value is the pilots
    file of pilot B.
    """
    if args.pilot == PILOT_C:
        return _run_pilot_c_report(args)
    repo = Path(args.repo).resolve()
    pilots = _read_pilots(Path(args.pilot))
    message = pilots["message"]
    try:
        raw, _text = rp._human_record(
            rp._open_repo(repo), message["session"], message["uid"]
        )
        stamp = json.loads(raw).get("timestamp")
    except (rp.Refusal, json.JSONDecodeError, AttributeError):
        stamp = None
    record_time = _parse_time(stamp)
    actions = read_actions(repo)
    rows = [
        _report_row(repo, str(p["session"]), record_time, actions)
        for p in pilots["pilots"]
    ]
    tokens = pilots.get("decision_tokens")
    lines = [
        "# Pilot B report",
        "",
        "| " + " | ".join(REPORT_COLUMNS) + " |",
        "|" + "|".join(" --- " for _ in REPORT_COLUMNS) + "|",
        *("| " + " | ".join(cell or "n/a" for cell in row) + " |" for row in rows),
        "",
        f"Decision-session tokens: {tokens if tokens is not None else 'n/a (not recorded)'}",
        "",
    ]
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes("\n".join(lines).encode("utf-8"))
    except OSError as exc:
        raise lanes.Refusal("write", f"{out}: {exc}") from None
    print(f"report_ok {out.as_posix()}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


def _whole(text: str, least: int) -> int:
    """``text`` as a whole number of ``least`` or more, for argparse.

    Raises:
        argparse.ArgumentTypeError: ``text`` is not such a number.
    """
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None
    if value < least:
        raise argparse.ArgumentTypeError(f"must be {least} or more: {value}")
    return value


def _count(text: str) -> int:
    """An argparse type: a whole number of 0 or more."""
    return _whole(text, 0)


def _positive(text: str) -> int:
    """An argparse type: a whole number of 1 or more."""
    return _whole(text, 1)


def _key_arg(text: str) -> str:
    """An argparse type: an action key (``[a-z0-9][a-z0-9-]{0,39}``).

    Raises:
        argparse.ArgumentTypeError: ``text`` is not a key.
    """
    if _KEY_RE.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(f"not an action key: {text!r}")
    return text


def _rev_arg(text: str) -> str:
    """An argparse type: a facts rev (64 lower-case hex digits).

    Raises:
        argparse.ArgumentTypeError: ``text`` is not a rev.
    """
    if _REV_RE.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(f"not a rev: {text!r}")
    return text


def _uuid_arg(text: str) -> str:
    """An argparse type: a message uuid.

    Raises:
        argparse.ArgumentTypeError: ``text`` is not a UUID.
    """
    try:
        uuid.UUID(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a uuid: {text!r}") from None
    return text


def _add_pilot_verbs(sub: Any) -> None:
    """Add the MEU-951 verbs ``facts``, ``start``, ``land`` and ``report``."""
    facts = sub.add_parser(
        "facts", help="print the sessions, claims or land queue and their rev"
    )
    facts.add_argument("kind", choices=FACT_KINDS)
    facts.add_argument(
        "--grouping",
        action="append",
        required=True,
        metavar="FILE",
        help="a grouping file, relative to --repo; give one or more",
    )
    facts.add_argument("--repo", default=".", help="the top of the main worktree")
    start = sub.add_parser(
        "start", help="make a clone and a worker launch for each of two sessions"
    )
    start.add_argument("--sessions", required=True, metavar="A,B")
    start.add_argument("--grouping", metavar="FILE", help="required for a worker start")
    start.add_argument("--session", help="the transcript session of the typed record")
    start.add_argument("--message-uuid", type=_uuid_arg)
    start.add_argument(
        "--role", choices=ROLES, default="worker", help="worker or reconciler"
    )
    start.add_argument("--request", metavar="FILE", help="the reconcile request")
    start.add_argument("--pilot", choices=[PILOT_C], help="the pilot C start contract")
    start.add_argument("--pilots", metavar="FILE", help="the ag4-pilots/1 file")
    start.add_argument("--key", required=True, type=_key_arg)
    start.add_argument("--rev", required=True, type=_rev_arg)
    start.add_argument("--repo", default=".", help="the top of the main worktree")
    start.add_argument("--dry-run", action="store_true", help="check, change nothing")
    start.add_argument(
        "--store", metavar="DB", help="the run store of the small-session exemption"
    )
    start.add_argument(
        "--campaign", help="the campaign of the small-session exemption (with --store)"
    )
    land = sub.add_parser("land", help="prepare or commit the result of one session")
    land.add_argument("--session", required=True, help="the grouping session id")
    land.add_argument("--stage", required=True, choices=STAGES)
    land.add_argument("--key", required=True, type=_key_arg)
    land.add_argument("--rev", required=True, type=_rev_arg)
    land.add_argument("--repo", default=".", help="the top of the main worktree")
    land.add_argument("--grouping", action="append", metavar="FILE")
    land.add_argument("--gate-run", help="the gate run folder (commit stage)")
    land.add_argument("--session-id", help="the transcript session of the direction")
    land.add_argument("--message-uuid", type=_uuid_arg)
    land.add_argument("--run", help="the run to abandon (abandon stage)")
    land.add_argument("--reason", help="why the run is abandoned (abandon stage)")
    land.add_argument("--clone", help="the clone to capture and remove (cleanup stage)")
    boundary = sub.add_parser(
        "boundary",
        allow_abbrev=False,
        help="write or compare the boundary record of a gate candidate",
    )
    boundary.add_argument("--candidate", required=True, metavar="DIR")
    boundary.add_argument(
        "--clone", metavar="DIR", help="the session clone of the links"
    )
    mode = boundary.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", metavar="FILE", help="write boundary-gate.json")
    mode.add_argument(
        "--compare", metavar="FILE", help="compare with a boundary record"
    )
    boundary.add_argument(
        "--gate-run", metavar="DIR", help="with --compare: the gate run"
    )
    manifest = sub.add_parser(
        "manifest-check",
        allow_abbrev=False,
        help="check that a batch manifest equals the changes of P..C",
    )
    manifest.add_argument("--repo", required=True, metavar="DIR")
    manifest.add_argument("--parent", required=True, metavar="SHA")
    manifest.add_argument("--commit", required=True, metavar="SHA")
    manifest.add_argument("--batch", required=True, metavar="FILE")
    report = sub.add_parser("report", help="write the pilot report table")
    report.add_argument(
        "--pilot", required=True, metavar="FILE|C", help="the pilots file, or C"
    )
    report.add_argument(
        "--prior",
        action="append",
        default=[],
        metavar="FILE",
        help="pilot C: the pilot A report, then the pilot B report",
    )
    report.add_argument("--out", required=True, metavar="FILE")
    report.add_argument("--repo", default=".", help="the top of the main worktree")


def _add_charter_verb(sub: Any) -> None:
    """Add the MEU-929 verb ``charter check``."""
    charter = sub.add_parser("charter", help="verify a campaign charter")
    actions = charter.add_subparsers(dest="action", required=True)
    check = actions.add_parser(
        "check", help="verify the charter and its typed line, and print the limits"
    )
    check.add_argument("charter", metavar="FILE", help="relative to --repo")
    check.add_argument("--session", required=True, help="the transcript session")
    check.add_argument("--message", required=True, help="the uuid of the typed line")
    check.add_argument("--repo", default=".", help="the top of the main worktree")


#: ``ENGINE_VERBS`` (MEU-931): ``tools/orch_tick.py`` runs each one.
ENGINE_VERBS = (
    "job-start",
    "note",
    "job-stop",
    "campaign-start",
    "status",
    "digest",
    "review",
    "pause",
    "resume",
    "campaign-stop",
    "tick",
)
#: ``REFUSED_VERBS`` (AC-27.C4): the engine has no verb that publishes, reviews or rules.
ENGINE_REFUSED = ("push", "merge", "tag", "release", "deploy", "verdict", "rule-tier-c")


def _engine_common(parser: Any, *, campaign: bool = True, keyed: bool = True) -> None:
    """The store, the repository, the campaign and the action key of an engine verb."""
    parser.add_argument("--db", required=True, help="the credits store")
    parser.add_argument("--repo", default=".", help="the top of the main worktree")
    if campaign:
        parser.add_argument("--campaign", required=True)
    if keyed:
        parser.add_argument(
            "--key", type=_key_arg, required=True, help="the action key"
        )


def _add_engine_verbs(sub: Any) -> None:
    """Add the MEU-931 engine verbs (``ENGINE_VERBS``)."""
    start = sub.add_parser("job-start", help="admit one job and issue its capability")
    _engine_common(start)
    start.add_argument("--rev", type=_rev_arg, required=True, help="the status rev")
    start.add_argument("--session", required=True)
    start.add_argument(
        "--kind", required=True, help="the job kind, such as plan or exec"
    )
    start.add_argument(
        "--plan", required=True, help="the plan folder, relative to --repo"
    )
    start.add_argument("--base", required=True, help="the base commit")
    start.add_argument("--claims", required=True, help="a JSON list of paths")
    start.add_argument("--inputs", default="[]", help="a JSON list of paths")
    note = sub.add_parser("note", help="add one note to the campaign")
    _engine_common(note)
    note.add_argument("--rev", type=_rev_arg, required=True, help="the status rev")
    note.add_argument("--session", required=True)
    note.add_argument(
        "--kind", required=True, choices=("ki", "park", "decision_request")
    )
    note.add_argument("--text", required=True, help="one line")
    stop = sub.add_parser("job-stop", help="revoke the capability of one job")
    _engine_common(stop, campaign=False)
    stop.add_argument("--rev", type=_rev_arg, required=True, help="the status rev")
    stop.add_argument("--job", required=True)
    camp = sub.add_parser("campaign-start", help="open a campaign from its charter")
    _engine_common(camp, campaign=False)
    camp.add_argument("--charter", required=True, metavar="FILE")
    camp.add_argument("--session", required=True, help="the transcript session")
    camp.add_argument("--message", required=True, help="the uuid of the typed line")
    status = sub.add_parser("status", help="the campaign state and its rev")
    _engine_common(status, keyed=False)
    status.add_argument("--json", action="store_true", help="print one JSON object")
    digest = sub.add_parser("digest", help="the ledger digest of a campaign")
    _engine_common(digest, keyed=False)
    review = sub.add_parser("review", help="record the typed answer of a session")
    _engine_common(review, campaign=False, keyed=False)
    review.add_argument("--session", required=True)
    review.add_argument("--message", required=True, help="the uuid of the typed line")
    for name, text in (
        ("pause", "pause the starts of a campaign"),
        ("resume", "resume the starts of a campaign"),
        ("campaign-stop", "close a campaign"),
    ):
        verb = sub.add_parser(name, help=text)
        _engine_common(verb)
        verb.add_argument("--rev", type=_rev_arg, required=True, help="the status rev")
    tick = sub.add_parser("tick", help="run the engine: one tick or a loop")
    mode = tick.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--loop", action="store_true")
    tick.add_argument(
        "--db", default=None, help="the credits store (default: production)"
    )
    tick.add_argument("--repo", default=".", help="the top of the main worktree")


def _run_engine(args: argparse.Namespace) -> int:
    """Run one engine verb through ``tools/orch_tick.py`` (imported on first use)."""
    name = f"{__package__}.orch_tick" if __package__ else "orch_tick"
    return int(importlib.import_module(name).run_verb(args))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orch.py",
        description=(
            "Scheduler views and pilot actions of the session groupings (MEU-925, "
            "MEU-951). The read verbs change nothing; start and land act only "
            "through the process seam of result_snapshot.py."
        ),
    )
    sub = parser.add_subparsers(dest="verb", required=True)
    elig = sub.add_parser(
        "eligible", help="the sessions that can start now, and why the others wait"
    )
    elig.add_argument(
        "--grouping",
        action="append",
        required=True,
        metavar="FILE",
        help="a grouping file; give one or more",
    )
    elig.add_argument(
        "--repo", default=".", help="the top of the main worktree (default: here)"
    )
    elig.add_argument(
        "--cards-dir",
        help="the lane cards folder (default: the lanes folder of the git common dir)",
    )
    elig.add_argument("--trees", choices=TREES, default="main")
    elig.add_argument("--workers", type=_positive, help="the running sessions in all")
    elig.add_argument("--reviews-running", type=_count, default=0)
    elig.add_argument("--plan-commits-running", type=_count, default=0)
    elig.add_argument("--json", action="store_true", help="print one JSON object")
    elig.add_argument(
        "--charter", metavar="FILE", help="a campaign charter, relative to --repo"
    )
    elig.add_argument("--session", help="the transcript session of the typed line")
    elig.add_argument("--message", help="the uuid of the typed line of the charter")
    sim = sub.add_parser(
        "simulate", help="replay the greedy lane schedule and print the makespan"
    )
    source = sim.add_mutually_exclusive_group(required=True)
    source.add_argument("--spec", metavar="FILE", help="an orch-spec/1 fixture")
    source.add_argument(
        "--grouping",
        action="append",
        metavar="FILE",
        help="a grouping file; give one or more",
    )
    sim.add_argument("--order", choices=ORDERS, default="critical-path")
    sim.add_argument("--executors", type=_positive, default=1)
    sim.add_argument("--borrow", metavar="LANE", help="the lane that takes spare work")
    sim.add_argument("--workers", type=_positive, help="the running sessions in all")
    sim.add_argument("--trees", choices=TREES, default="lanes")
    sim.add_argument("--json", action="store_true", help="print one JSON object")
    _add_pilot_verbs(sub)
    _add_charter_verb(sub)
    _add_engine_verbs(sub)
    return parser


def _run_simulate(args: argparse.Namespace) -> dict[str, Any]:
    """The ``simulate`` result of the parsed arguments."""
    if args.spec is not None:
        lane_list, sessions = load_spec(Path(args.spec))
    else:
        lane_list, sessions = load_groupings([Path(item) for item in args.grouping])
    return simulate(
        lane_list,
        sessions,
        order=args.order,
        executors=args.executors,
        borrow=args.borrow,
        workers=args.workers,
        trees=args.trees,
    )


def _checked_charter(args: argparse.Namespace) -> orch_charter.CharterLimits:
    """The verified limits of ``args.charter`` (``orch_charter.check``).

    Raises:
        _CharterRefusal: ``charter_bad:<reason>`` or ``charter_widens:<key>``.
    """
    repo = Path(args.repo).resolve()
    try:
        return orch_charter.check(repo, repo / args.charter, args.session, args.message)
    except rp.Refusal as exc:
        known = exc.reason.startswith(("charter_bad:", "charter_widens:"))
        reason = exc.reason if known else f"charter_bad:{exc.reason}"
        raise _CharterRefusal(reason, exc.detail) from exc
    except (OSError, rp.GitError) as exc:
        raise _CharterRefusal("charter_bad:io", str(exc)) from exc


def _run_charter(args: argparse.Namespace) -> int:
    """``charter check``: print ``charter_ok <id> sha256:<hex>`` and the limits."""
    limits = _checked_charter(args)
    print(f"charter_ok {limits.id} {limits.sha256}")
    for name in CHARTER_LIMITS:
        print(f"{name}: {json.dumps(getattr(limits, name))}")
    return EXIT_OK


def _run_eligible(args: argparse.Namespace) -> dict[str, Any]:
    """The ``eligible`` result of the parsed arguments.

    Raises:
        _UsageRefusal: ``charter_flags`` unless ``--charter``, ``--session`` and
            ``--message`` come together.
        _CharterRefusal: a refused charter; no grouping is read then.
    """
    flags = [args.charter, args.session, args.message]
    if any(flag is not None for flag in flags) and None in flags:
        raise _UsageRefusal(
            "charter_flags", "give --charter, --session and --message together"
        )
    charter = _checked_charter(args) if args.charter is not None else None
    lane_list, sessions, files = _read_groupings([Path(item) for item in args.grouping])
    statuses = _progress(files)
    repo = Path(args.repo).resolve()
    cards_dir = Path(args.cards_dir) if args.cards_dir else _cards_dir(repo)
    groupings = {_normalized(path): sids for path, _text, sids in files}
    reservations = read_cards(cards_dir, repo, groupings)
    return eligible(
        lane_list,
        sessions,
        statuses,
        reservations,
        repo=repo,
        trees=args.trees,
        workers=args.workers,
        reviews_running=args.reviews_running,
        plan_commits_running=args.plan_commits_running,
        ignorecase=_ignorecase(repo),
        charter=charter,
    )


def _text(value: object) -> str:
    """``value`` for the text output; ``none`` for None."""
    return "none" if value is None else str(value)


def _print_simulate(result: Mapping[str, Any]) -> None:
    print(
        f"makespan {result['makespan']} order={result['order']} "
        f"trees={result['trees']} executors={result['executors']} "
        f"borrow={_text(result['borrow'])} workers={_text(result['workers'])}"
    )
    for lane, entries in result["schedule"].items():
        cells = " ".join(
            f"{entry['sid']}@{entry['start']}-{entry['end']}" for entry in entries
        )
        print(f"{lane}: {cells or '-'}")
    for sid, reasons in result["held"].items():
        print(f"held {sid}: {'; '.join(reasons)}")
    print("caps_not_modeled: " + " ".join(result["caps_not_modeled"]))


def _print_eligible(result: Mapping[str, Any]) -> None:
    print("eligible: " + (" ".join(result["eligible"]) or "none"))
    print("running: " + (" ".join(result["running"]) or "none"))
    for sid, reasons in result["excluded"].items():
        print(f"waits {sid}: {'; '.join(reasons)}")
    for name, record in result["resources"].items():
        print(
            f"resource {name}: configured={_text(record['configured_value'])} "
            f"observed={record['observed_value']} free={_text(record['free'])}"
        )
    print(
        f"can_dispatch_review={str(result['can_dispatch_review']).lower()} "
        f"can_plan_commit={str(result['can_plan_commit']).lower()}"
    )


_PILOT_RUNNERS: dict[str, Callable[[argparse.Namespace], int]] = {
    "facts": _run_facts,
    "start": _run_start,
    "land": _run_land,
    "boundary": _run_boundary,
    "manifest-check": _run_manifest_check,
    "report": _run_report,
    "charter": _run_charter,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Run one verb: 0 for a result, 1 for a refused input, 2 for an argument error.

    A refused charter is an argument error.
    """
    words = list(argv) if argv is not None else sys.argv[1:]
    if words and words[0] in ENGINE_REFUSED:
        print(f"refused:{words[0]}")
        return EXIT_REFUSED
    try:
        args = _parser().parse_args(words)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_USAGE
    if args.verb in ENGINE_VERBS:
        return _run_engine(args)
    pilot = _PILOT_RUNNERS.get(args.verb)
    try:
        if pilot is not None:
            return pilot(args)
        result = _run_eligible(args) if args.verb == "eligible" else _run_simulate(args)
    except _CharterRefusal as exc:
        print(exc.reason)
        if exc.detail:
            print(exc.detail, file=sys.stderr)
        return EXIT_USAGE
    except _UsageRefusal as exc:
        print(f"{args.verb}_bad:{exc.reason}")
        if exc.detail:
            print(exc.detail, file=sys.stderr)
        return EXIT_USAGE
    except (lanes.Refusal, result_snapshot.SnapshotRefusal) as exc:
        print(f"{args.verb}_bad:{exc.reason}")
        if exc.detail:
            print(exc.detail, file=sys.stderr)
        return EXIT_REFUSED
    except OSError as exc:
        print(f"{args.verb}_bad:io")
        print(str(exc), file=sys.stderr)
        return EXIT_REFUSED
    if args.json:
        print(json.dumps(result, indent=1))
    elif args.verb == "eligible":
        _print_eligible(result)
    else:
        _print_simulate(result)
    return EXIT_OK


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
