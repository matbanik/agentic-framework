"""Fill the script facts and the residue ledger of a v3 reflection.

Usage::

    python tools/reflection_facts.py fill --plan <plan dir> --reflection <file> --cutoff <row>
        [--repo <root>] [--gate-root <dir>] [--transcripts <dir>]... [--handoffs <dir>]
    python tools/reflection_facts.py check --reflection <file>
    python tools/reflection_facts.py residue --plan <plan dir> --reflection <file>
        --receipts <dir> [--move --archive-root <dir>] [--final] [--repo <root>]
        [--live-set <tsv>]

``fill`` (FACTS_FILL) writes the text between ``<!-- facts:begin v1 -->`` and
``<!-- facts:end sha256=<hex> -->`` (FACTS_BLOCK). The hex is the SHA-256 of the text
between the two markers. The block holds ``## Efficiency Metrics`` and the
``### Gate Record``, ``### Review Record`` and ``### Time Record`` tables. The sources are:

* Gate: each ``gate.json`` of a gate run that ``task.md`` or a plan handoff cites as
  ``gate-runs/<id>``. The gate root is ``--gate-root``, else the root of the gate tool.
* Review: the plan and implementation review files in the REVIEW-TEMPLATE form, read
  with the review parser of ``tools/validate_closeout_artifacts.py``: the frontmatter
  ``date`` and ``verdict``, one more round per ``## Recheck`` heading, and the
  ``Severity`` column of the ``## Findings`` table.
* Time, tool calls, compactions and reruns: the transcript files (``*.jsonl``) under each
  ``--transcripts`` folder whose tool-call input names the plan slug. The default folder
  is ``<config>/projects/<repo slug>``.
* Commits: ``git log --grep <slug>``.
* Outcome (OUTCOME_RULE): the ``task.md`` rows before the cutoff row.

A missing source gives ``unknown (<reason>)``, never a failure. Only counts, times and tool
names leave a transcript, never message text. The last line is
``facts_ok fields=<n> unknown=<k>``, or ``facts_fail:<reason>`` with exit 1 when the
reflection cannot be read or has no facts markers.

``check`` recomputes the hash of the facts block (and of a filled residue block). It prints
``check_ok facts=ok residue=<ok|pending>``, or ``check_fail:<token>`` with exit 1. The
tokens are ``facts_missing``, ``facts_hand_edited`` and ``residue_hand_edited``.

``residue`` (RESIDUE_FILL) writes the ``## Residue Ledger`` rows between
``<!-- residue:begin -->`` and ``<!-- residue:end sha256=<hex> -->`` (RESIDUE_BLOCK). An
own item is a path that a row of the plan wrote to one of these receipts: the clone of
``cl.txt``, the gate candidate of ``h12-cand.txt``, the ``COMMIT`` gate candidate of
``commit-run.txt``, each path of ``review-clones.txt`` and of ``pytmp-roots.txt``, and the
receipts folder. Each item gets the fate of the first rule that applies: a registered git
worktree is ``handed-over orchestrator``; a fixed path is ``left keep``; an item that is
live for another plan is ``left shared <owner>``; the clone and the ``COMMIT`` candidate
are ``remove-at COMMIT``; the receipts folder is ``left evidence``; a path not on disk is
``removed``. With ``--move``, each other item moves to ``<archive root>/residue/<slug>/``
by MOVE_RULE (``moved <path>`` or ``left failed <kind>``), else it is ``left no-move``. The
last line is ``residue_ok items=<n> moved=<m> left=<k>``.

``residue --final`` (RESIDUE_FINAL) changes each ``remove-at COMMIT`` fate to ``removed``
when its path is gone, or to ``left on-disk`` when it is still there. The ``COMMIT``
candidate path comes from the ``candidate <path>`` line of ``commit-run.txt``. It moves
nothing and prints ``residue_final_ok removed=<n> left=<k>``.

A bad argument prints ``<verb>_bad:args:<reason>`` and exits 2.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import NoReturn

FACTS_BEGIN = "<!-- facts:begin v1 -->\n"
FACTS_END_RE = re.compile(r"<!-- facts:end sha256=(?P<hex>[^ >]*) -->")
RESIDUE_BEGIN = "<!-- residue:begin -->\n"
RESIDUE_END_RE = re.compile(r"<!-- residue:end sha256=(?P<hex>[^ >]*) -->")
RESIDUE_PENDING_BODY = "pending H2-3d\n"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

# A task row id, the same grammar as TASK_ROW_ID_PATTERN of validate_closeout_artifacts.py.
ROW_ID_RE = re.compile(
    r"^(?:\d+[A-Za-z]?(?:-[\dA-Za-z]+)*|[A-Z][\dA-Z]*(?:-[\dA-Za-z]+)*)$"
)
STATUS_RE = re.compile(r"^`?\[(?P<mark>[ xB/])\]`?(?P<rest>.*)$")
GATE_ID_RE = re.compile(r"gate-runs[\\/]+(?P<id>\d{8}T\d{6}Z-\d+-[0-9a-f]{8})")
SLUG_DATE_RE = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})-")
RERUN_FLAG = "--rerun-after-fail"

# The time rule (report section 8): a gap between two transcript entries is active time up to
# IDLE_CAP_S; the rest of a longer gap is idle and in no bucket. A wait on a gate, a review or
# the human is counted in full.
IDLE_CAP_S = 600
GATE_CMD_RE = re.compile(
    r"validate_codebase\.py|commit-exec\.ps1|rows\.sh\s+(?:COMMIT|H1-2)\b"
)
REVIEW_CMD_RE = re.compile(r"Invoke-(?:Codex|Claude)Dispatch")
SHELL_TOOLS = ("Bash", "PowerShell")
NOTIFY_RE = re.compile(r"<tool-use-id>(?P<id>[A-Za-z0-9_-]+)</tool-use-id>")
TOP_TOOL_NAMES = 8
GIT_TIMEOUT_S = 120

# KEEP_PATHS: the fixed folder names of the receipts archive. An item with one of these
# names is never moved.
ARCHIVE_KEEP_NAMES = (
    "credits",
    "dispatch",
    "gate-runs",
    "hooks",
    "deps",
)
MANIFEST_COLUMNS = (
    "original",
    "archive",
    "fate",
    "owner",
    "newest_mtime",
    "files",
    "bytes",
    "list_sha256",
)
COMMIT_CAND_PLACEHOLDER = "(COMMIT gate candidate)"
# The sibling tools load as `tools.<name>` from the repository root, as the other tools do.
REPO_ROOT = Path(__file__).resolve().parent.parent

Json = dict[str, object]
Copier = Callable[[Path, Path], object]


class FactsError(Exception):
    """The reflection cannot be filled; the message is the reason token."""


class ArgsError(Exception):
    """A bad argument; the message is the reason token."""


class _Parser(argparse.ArgumentParser):
    """An argument parser that prints ``<verb>_bad:args:<reason>`` and exits 2."""

    def error(self, message: str) -> NoReturn:
        verb = self.prog.split()[-1] if " " in self.prog else "facts"
        print(f"{verb}_bad:args:{message}")
        raise SystemExit(2)


# ---- Marker blocks.
@dataclass(frozen=True)
class Block:
    """One marker block of a reflection: where its body starts and ends, and its hash text."""

    body_start: int
    body_end: int
    end_stop: int
    recorded: str

    def body(self, text: str) -> str:
        return text[self.body_start : self.body_end]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def find_block(text: str, begin: str, end_re: re.Pattern[str]) -> Block | None:
    """The one marker block of TEXT, or None when it has no begin marker.

    Raises FactsError ``bad_markers`` when a begin marker has no end marker, or when a
    marker occurs twice.
    """
    first = text.find(begin)
    if first < 0:
        return None
    if text.find(begin, first + len(begin)) >= 0:
        raise FactsError("bad_markers")
    body_start = first + len(begin)
    ends = list(end_re.finditer(text, body_start))
    if len(ends) != 1 or end_re.search(text[:first]):
        raise FactsError("bad_markers")
    end = ends[0]
    return Block(body_start, end.start(), end.end(), end.group("hex"))


def write_block(text: str, block: Block, body: str, end_template: str) -> str:
    """TEXT with the body of BLOCK replaced and the end marker hash rewritten."""
    end = end_template.format(hex=sha256_text(body))
    return text[: block.body_start] + body + end + text[block.end_stop :]


def block_state(text: str, begin: str, end_re: re.Pattern[str]) -> str:
    """``missing``, ``pending``, ``ok`` or ``hand_edited`` for one marker block of TEXT."""
    try:
        block = find_block(text, begin, end_re)
    except FactsError:
        return "hand_edited"
    if block is None:
        return "missing"
    body = block.body(text)
    if (
        begin == RESIDUE_BEGIN
        and body == RESIDUE_PENDING_BODY
        and block.recorded == "pending"
    ):
        return "pending"
    if HEX64_RE.match(block.recorded) and sha256_text(body) == block.recorded:
        return "ok"
    return "hand_edited"


def facts_state(text: str) -> str:
    """The state of FACTS_BLOCK: ``missing``, ``ok`` or ``hand_edited``."""
    state = block_state(text, FACTS_BEGIN, FACTS_END_RE)
    return "hand_edited" if state == "pending" else state


def residue_state(text: str) -> str:
    """The state of RESIDUE_BLOCK: ``missing``, ``pending``, ``ok`` or ``hand_edited``."""
    return block_state(text, RESIDUE_BEGIN, RESIDUE_END_RE)


def read_text(path: Path, error: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FactsError(error) from exc


def write_text(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


# ---- OUTCOME_RULE.
@dataclass(frozen=True)
class Row:
    """One task.md row: its id and the mark of its status cell (``x``, ``B``, `` `` or ``/``)."""

    row_id: str
    mark: str


def task_rows(task_text: str) -> list[Row]:
    """The rows of the task tables, in table order: an id cell first, a status cell last."""
    rows: list[Row] = []
    for line in task_text.splitlines():
        if not line.startswith("| ") or not line.rstrip().endswith("|"):
            continue
        cells = line.rstrip().rstrip("|").split("|")
        if len(cells) < 3:
            continue
        row_id = cells[1].strip()
        status = cells[-1].strip()
        match = STATUS_RE.match(status)
        if ROW_ID_RE.match(row_id) and match:
            rows.append(Row(row_id, match.group("mark")))
    return rows


def outcome_of(task_text: str, cutoff: str) -> tuple[str, str]:
    """OUTCOME_RULE: ``(outcome, detail)`` from the rows before the first CUTOFF row.

    ``success`` when each counted row is ``[x]`` (or ``[x] n/a``), else ``partial`` when a
    counted row is ``[B]``, else ``failed``. The outcome is ``unknown (cutoff row not found)``
    when no row has the cutoff id.
    """
    rows = task_rows(task_text)
    ids = [r.row_id for r in rows]
    if cutoff not in ids:
        return "unknown (cutoff row not found)", f"cutoff={cutoff}"
    counted = rows[: ids.index(cutoff)]
    done = sum(1 for r in counted if r.mark == "x")
    blocked = sum(1 for r in counted if r.mark == "B")
    other = len(counted) - done - blocked
    if other == 0 and blocked == 0:
        outcome = "success"
    elif blocked:
        outcome = "partial"
    else:
        outcome = "failed"
    detail = f"cutoff={cutoff} rows={len(counted)} done={done} blocked={blocked} open={other}"
    return outcome, detail


# ---- Gate facts.
@dataclass
class GateRun:
    """The facts of one cited gate run."""

    run_id: str
    started: str = "unknown (no started_utc)"
    result: str = "unknown (no summary)"
    failed: list[str] = field(default_factory=list)
    duration: float | None = None
    rerun: str = "none"
    missing: bool = False


def cited_gate_ids(texts: Iterable[str]) -> list[str]:
    ids: set[str] = set()
    for text in texts:
        ids.update(m.group("id") for m in GATE_ID_RE.finditer(text))
    return sorted(ids)


def _as_dict(value: object) -> Json | None:
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    return None


def rerun_reason(argv: object) -> str:
    """The ``--rerun-after-fail`` reason of a gate ``argv`` list, or ``none``."""
    if not isinstance(argv, list):
        return "unknown (no argv)"
    items = [str(a) for a in argv]
    for i, arg in enumerate(items):
        if arg == RERUN_FLAG:
            return items[i + 1] if i + 1 < len(items) else "unknown (no reason)"
        if arg.startswith(RERUN_FLAG + "="):
            return arg[len(RERUN_FLAG) + 1 :]
    return "none"


def load_gate_run(root: Path, run_id: str) -> GateRun:
    run = GateRun(run_id)
    try:
        raw = json.loads((root / run_id / "gate.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        run.missing = True
        return run
    data = _as_dict(raw)
    if data is None:
        run.missing = True
        return run
    started = data.get("started_utc")
    if isinstance(started, str):
        run.started = started
    summary = _as_dict(data.get("summary"))
    if summary is not None:
        passed = summary.get("passed")
        if isinstance(passed, bool):
            run.result = "passed" if passed else "failed"
        duration = summary.get("total_duration_s")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            run.duration = float(duration)
    checks = data.get("checks")
    if isinstance(checks, list):
        for item in checks:
            check = _as_dict(item)
            if check is None:
                continue
            if (
                check.get("blocking") is True
                and check.get("passed") is False
                and check.get("skipped") is not True
            ):
                run.failed.append(str(check.get("name", "unnamed")))
    run.rerun = rerun_reason(data.get("argv"))
    return run


# ---- Review facts.
@dataclass(frozen=True)
class ReviewRound:
    """One parsed review round."""

    file: str
    number: int
    date: str
    verdict: str
    #: The severities of this round's findings; ``None`` when the Findings table has
    #: no ``Round`` column, so no finding is known to belong to one round.
    severities: tuple[str, ...] | None


#: The date of a ``## Recheck (YYYY-MM-DD)`` heading of REVIEW-TEMPLATE.
RECHECK_DATE_RE = re.compile(r"^##\s+Recheck\b[^\n]*?\((?P<date>\d{4}-\d{2}-\d{2})\)")
#: A ``## Verdict`` (initial pass) or ``### Verdict`` (recheck) heading of REVIEW-TEMPLATE.
VERDICT_HEAD_RE = re.compile(r"^#{2,3}\s+Verdict\s*$", re.MULTILINE)
VERDICT_TOKEN_RE = re.compile(r"`(?P<verdict>[a-z_]+)`")
NEXT_HEAD_RE = re.compile(r"^#{1,3}\s", re.MULTILINE)
NO_ROUND_FINDINGS = "unknown (findings not per round)"
NO_ROUND_VERDICT = "unknown (no round verdict)"
REVIEW_PARSER_NAMES = ("Refuse", "frontmatter", "RECHECK_HEADING", "table_with_header", "column_index")


def review_parser() -> ModuleType:
    """The closeout validator next to this tool.

    Its ``frontmatter``, ``RECHECK_HEADING``, ``table_with_header`` and ``column_index``
    read the review files here, so this tool and the validator count the same rounds
    and read the same Findings table.
    """
    here = str(REPO_ROOT)
    if here not in sys.path:
        sys.path.insert(0, here)
    module = importlib.import_module("tools.validate_closeout_artifacts")
    missing = [name for name in REVIEW_PARSER_NAMES if not hasattr(module, name)]
    if missing:
        raise FactsError("no_review_parser:" + ",".join(missing))
    return module


def _segment_verdict(segment: str) -> str | None:
    """The first backticked token under the first Verdict heading of SEGMENT, else None."""
    head = VERDICT_HEAD_RE.search(segment)
    if head is None:
        return None
    rest = segment[head.end() :]
    stop = NEXT_HEAD_RE.search(rest)
    if stop is not None:
        rest = rest[: stop.start()]
    token = VERDICT_TOKEN_RE.search(rest)
    return token.group("verdict") if token else None


def review_rounds(path: Path, parser: ModuleType) -> tuple[list[ReviewRound], Counter[str]]:
    """The rounds of one review file in the REVIEW-TEMPLATE form, and its findings total.

    Round 1 is the initial pass. Each ``## Recheck`` heading adds one round (the round
    rule of the closeout validator). The round 1 date is the frontmatter ``date``; a
    later round takes the date of its ``## Recheck (YYYY-MM-DD)`` heading. The last
    round takes the frontmatter ``verdict``; an earlier round takes the backticked token
    under the Verdict heading of its own part, else ``unknown (no round verdict)``.

    The severities come from the ``Severity`` column of the ``## Findings`` table. With a
    ``Round`` column, each row counts for its round. Without one, the rows count only for
    the file total, and each round gives ``unknown (findings not per round)``
    (``severities`` is ``None``). An unfilled ``{...}`` cell counts for nothing.
    """
    text = path.read_text(encoding="utf-8")
    try:
        front = parser.frontmatter(text, f"review {path.name}")
    except parser.Refuse:
        front = {}
    starts = [0] + [m.start() for m in parser.RECHECK_HEADING.finditer(text)]
    ends = starts[1:] + [len(text)]
    segments = [text[a:b] for a, b in zip(starts, ends)]
    header, rows = parser.table_with_header(text, "## Findings")
    sev_col = parser.column_index(header, "severity")
    round_col = parser.column_index(header, "round")
    total: Counter[str] = Counter()
    per_round: dict[int, list[str]] = {}
    for cells in rows:
        if sev_col is None or sev_col >= len(cells):
            continue
        sev = cells[sev_col].strip().strip("*`").lower()
        if not sev or sev.startswith("{"):
            continue
        total[sev] += 1
        if round_col is not None and round_col < len(cells):
            number = re.search(r"\d+", cells[round_col])
            if number is not None:
                per_round.setdefault(int(number.group()), []).append(sev)
    rounds: list[ReviewRound] = []
    for number, segment in enumerate(segments, 1):
        if number == 1:
            date = str(front.get("date") or "unknown (no frontmatter date)")
        else:
            dated = RECHECK_DATE_RE.match(segment)
            date = dated.group("date") if dated else "unknown (no recheck date)"
        verdict = str(front.get("verdict") or "") if number == len(segments) else ""
        verdict = verdict or _segment_verdict(segment) or NO_ROUND_VERDICT
        severities = None if round_col is None else tuple(per_round.get(number, []))
        rounds.append(ReviewRound(path.name, number, date, verdict, severities))
    return rounds, total


# ---- Transcript facts.
@dataclass
class Entry:
    """The parts of one transcript entry that the time rule reads. No message text."""

    ts: float
    order: int
    human: bool = False
    opens: list[tuple[str, str, bool]] = field(default_factory=list)
    results: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


@dataclass
class TranscriptFacts:
    """Counts and times from the transcripts of one plan."""

    files: int = 0
    bad_lines: int = 0
    tool_calls: int = 0
    tool_names: Counter[str] = field(default_factory=Counter)
    auto: int = 0
    manual: int = 0
    reruns: int = 0
    first: float | None = None
    last: float | None = None
    buckets: dict[str, float] = field(
        default_factory=lambda: {
            "active": 0.0,
            "gate_wait": 0.0,
            "review_wait": 0.0,
            "human_wait": 0.0,
            "idle": 0.0,
        }
    )


def parse_ts(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def command_class(name: str, tool_input: Json | None) -> str:
    if name not in SHELL_TOOLS or tool_input is None:
        return "other"
    command = tool_input.get("command")
    if not isinstance(command, str):
        return "other"
    if GATE_CMD_RE.search(command):
        return "gate"
    if REVIEW_CMD_RE.search(command):
        return "review"
    return "other"


def is_human(record: Json) -> bool:
    origin = _as_dict(record.get("origin"))
    return (
        record.get("type") == "user"
        and origin is not None
        and origin.get("kind") == "human"
        and record.get("isMeta") is not True
        and "toolUseResult" not in record
    )


def content_blocks(record: Json) -> list[Json]:
    message = _as_dict(record.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return []
    return [b for b in (_as_dict(x) for x in content) if b is not None]


def transcript_files(folders: Sequence[Path], slug: str) -> list[Path]:
    """The ``*.jsonl`` files under FOLDERS changed on or after the plan date that name SLUG."""
    m = SLUG_DATE_RE.match(slug)
    since = dt.datetime.fromisoformat(m.group("date")).timestamp() if m else 0.0
    needle = slug.encode("utf-8")
    found: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.jsonl")):
            try:
                if path.stat().st_mtime < since:
                    continue
                if needle in path.read_bytes():
                    found.append(path)
            except OSError:
                continue
    return found


def names_slug(record: Json, slug: str) -> bool:
    for block in content_blocks(record):
        if block.get("type") == "tool_use" and slug in json.dumps(
            block.get("input"), ensure_ascii=False
        ):
            return True
    return False


def read_transcripts(paths: Sequence[Path], slug: str) -> TranscriptFacts:
    """Counts and times of the transcripts whose tool-call input names SLUG."""
    facts = TranscriptFacts()
    entries: list[Entry] = []
    seen: set[str] = set()
    tool_ids: set[str] = set()
    order = 0
    for path in paths:
        records: list[Json] = []
        named = False
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                record = _as_dict(json.loads(line))
            except ValueError:
                record = None
            if record is None:
                facts.bad_lines += 1
                continue
            records.append(record)
            named = named or names_slug(record, slug)
        if not named:
            continue
        facts.files += 1
        last_cmd: dict[str, str] = {}
        failed_cmd: dict[str, bool] = {}
        for record in records:
            uuid = record.get("uuid")
            if isinstance(uuid, str):
                if uuid in seen:
                    continue
                seen.add(uuid)
            ts = parse_ts(record.get("timestamp"))
            if (
                record.get("type") == "system"
                and record.get("subtype") == "compact_boundary"
            ):
                meta = _as_dict(record.get("compactMetadata"))
                trigger = meta.get("trigger") if meta is not None else None
                if trigger == "manual":
                    facts.manual += 1
                else:
                    facts.auto += 1
            if ts is None:
                continue
            entry = Entry(ts, order, human=is_human(record))
            order += 1
            for block in content_blocks(record):
                kind = block.get("type")
                if kind == "tool_use":
                    tid = str(block.get("id", ""))
                    if tid in tool_ids:
                        continue
                    tool_ids.add(tid)
                    name = str(block.get("name", "unknown"))
                    tool_input = _as_dict(block.get("input"))
                    facts.tool_calls += 1
                    facts.tool_names[name] += 1
                    background = (
                        tool_input is not None
                        and tool_input.get("run_in_background") is True
                    )
                    entry.opens.append(
                        (tid, command_class(name, tool_input), background)
                    )
                    command = (
                        tool_input.get("command") if tool_input is not None else None
                    )
                    if name in SHELL_TOOLS and isinstance(command, str):
                        digest = sha256_text(command)
                        if failed_cmd.get(digest):
                            facts.reruns += 1
                        last_cmd[tid] = digest
                elif kind == "tool_result":
                    tid = str(block.get("tool_use_id", ""))
                    entry.results.append(tid)
                    if tid in last_cmd:
                        failed_cmd[last_cmd[tid]] = block.get("is_error") is True
            attachment = _as_dict(record.get("attachment"))
            prompt = attachment.get("prompt") if attachment is not None else None
            if isinstance(prompt, str) and "<task-notification>" in prompt:
                entry.notices.extend(m.group("id") for m in NOTIFY_RE.finditer(prompt))
            entries.append(entry)
    time_buckets(entries, facts)
    return facts


def time_buckets(entries: list[Entry], facts: TranscriptFacts) -> None:
    """Fill the time buckets of FACTS from ENTRIES on one merged timeline."""
    entries.sort(key=lambda e: (e.ts, e.order))
    if not entries:
        return
    facts.first, facts.last = entries[0].ts, entries[-1].ts
    # A tool call is a wait from its call to its result. A background call is a wait from
    # its call to the task notification that names its tool-use id.
    waiting: dict[str, str] = {}
    background: set[str] = set()
    prev: Entry | None = None
    for entry in entries:
        if prev is not None:
            gap = entry.ts - prev.ts
            classes = set(waiting.values())
            if "gate" in classes:
                facts.buckets["gate_wait"] += gap
            elif "review" in classes:
                facts.buckets["review_wait"] += gap
            elif entry.human:
                facts.buckets["human_wait"] += gap
            else:
                facts.buckets["active"] += min(gap, IDLE_CAP_S)
                facts.buckets["idle"] += max(0.0, gap - IDLE_CAP_S)
        for tid, cls, is_bg in entry.opens:
            waiting[tid] = cls
            if is_bg:
                background.add(tid)
        for tid in entry.results:
            if tid not in background:
                waiting.pop(tid, None)
        for tid in entry.notices:
            waiting.pop(tid, None)
            background.discard(tid)
        prev = entry


# ---- Commits.
def plan_commits(repo: Path, slug: str) -> list[tuple[str, float]] | None:
    """``(sha, committer time)`` of each commit on HEAD whose message names SLUG, oldest first."""
    try:
        out = subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "log",
                "--fixed-strings",
                f"--grep={slug}",
                "--format=%H %ct",
                "HEAD",
            ],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    commits: list[tuple[str, float]] = []
    for line in out.stdout.splitlines():
        sha, _, when = line.partition(" ")
        if sha and when.strip().isdigit():
            commits.append((sha, float(when)))
    return list(reversed(commits))


# ---- FACTS_FILL.
@dataclass(frozen=True)
class FillArgs:
    """The inputs of one fill."""

    plan: Path
    reflection: Path
    cutoff: str
    repo: Path
    gate_root: Path | None
    transcripts: tuple[Path, ...]
    handoffs: Path


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.1f}"


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def plan_handoffs(handoffs: Path, slug: str) -> list[Path]:
    if not handoffs.is_dir():
        return []
    return sorted(
        p
        for p in handoffs.iterdir()
        if p.is_file() and p.name.startswith(slug) and p.suffix == ".md"
    )


def build_facts(args: FillArgs) -> tuple[str, int, int]:
    """The body of FACTS_BLOCK, its metric count and its unknown count."""
    slug = args.plan.name
    task_path = args.plan / "task.md"
    try:
        task_text = task_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        task_text = None
    handoff_paths = plan_handoffs(args.handoffs, slug)
    handoff_texts: list[str] = []
    for path in handoff_paths:
        try:
            handoff_texts.append(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue

    metrics: list[tuple[str, str]] = []
    if task_text is None:
        outcome, detail = "unknown (no task.md)", f"cutoff={args.cutoff}"
    else:
        outcome, detail = outcome_of(task_text, args.cutoff)
    metrics.append(("Outcome", f"{outcome} ({detail})"))

    # Gate.
    gate_ids = cited_gate_ids(([task_text] if task_text else []) + handoff_texts)
    gate_rows: list[str] = []
    if not gate_ids:
        reason = "unknown (no gate run cited)"
        metrics += [
            ("Gate runs", reason),
            ("Gate failed checks", reason),
            ("Gate duration (s)", reason),
            ("Gate rerun reasons", reason),
        ]
        gate_rows.append(f"| {reason} | - | - | - | - | - |")
    elif args.gate_root is None:
        reason = "unknown (no gate root)"
        metrics += [
            ("Gate runs", reason),
            ("Gate failed checks", reason),
            ("Gate duration (s)", reason),
            ("Gate rerun reasons", reason),
        ]
        gate_rows.append(f"| {reason} | - | - | - | - | - |")
    else:
        runs = [load_gate_run(args.gate_root, rid) for rid in gate_ids]
        found = [r for r in runs if not r.missing]
        passed = sum(1 for r in found if r.result == "passed")
        failed = sum(1 for r in found if r.result == "failed")
        missing = len(runs) - len(found)
        extra = f", missing {missing}" if missing else ""
        metrics.append(
            ("Gate runs", f"{len(runs)} (passed {passed}, failed {failed}{extra})")
        )
        names = sorted({n for r in found for n in r.failed})
        metrics.append(("Gate failed checks", ", ".join(names) if names else "none"))
        if found and all(r.duration is not None for r in found):
            metrics.append(
                ("Gate duration (s)", f"{sum(r.duration or 0.0 for r in found):.1f}")
            )
        else:
            metrics.append(
                (
                    "Gate duration (s)",
                    "unknown (no total_duration_s)"
                    if found
                    else "unknown (gate.json missing)",
                )
            )
        reasons = [r.rerun for r in found if r.rerun != "none"]
        if found:
            metrics.append(
                ("Gate rerun reasons", "; ".join(reasons) if reasons else "none")
            )
        else:
            metrics.append(("Gate rerun reasons", "unknown (gate.json missing)"))
        for r in runs:
            if r.missing:
                gate_rows.append(
                    f"| {r.run_id} | unknown (gate.json missing) | - | - | - | - |"
                )
                continue
            dur = (
                f"{r.duration:.1f}"
                if r.duration is not None
                else "unknown (no total_duration_s)"
            )
            fails = ", ".join(r.failed) if r.failed else "none"
            gate_rows.append(
                f"| {r.run_id} | {r.started} | {r.result} | {_cell(fails)} | {dur} | {_cell(r.rerun)} |"
            )

    # Review.
    review_rows: list[str] = []
    review_files = [
        args.handoffs / f"{slug}-plan-critical-review.md",
        args.handoffs / f"{slug}-implementation-critical-review.md",
    ]
    present = [p for p in review_files if p.is_file()]
    if not present:
        reason = "unknown (no review file)"
        metrics += [("Review rounds", reason), ("Review findings", reason)]
        review_rows.append(f"| {reason} | - | - | - | - |")
    else:
        parser = review_parser()
        parts: list[str] = []
        sev_total: Counter[str] = Counter()
        for path in review_files:
            kind = (
                "plan"
                if path.name.endswith("-plan-critical-review.md")
                else "implementation"
            )
            if not path.is_file():
                parts.append(f"{kind} unknown (no review file)")
                continue
            rounds, file_total = review_rounds(path, parser)
            sev_total.update(file_total)
            last = f", R{rounds[-1].number} {rounds[-1].verdict}" if rounds else ""
            parts.append(f"{kind} {len(rounds)}{last}")
            for rnd in rounds:
                if rnd.severities is None:
                    found_text = NO_ROUND_FINDINGS
                else:
                    sev = Counter(rnd.severities)
                    found_text = (
                        ", ".join(f"{k} {v}" for k, v in sorted(sev.items()))
                        if sev
                        else "0"
                    )
                review_rows.append(
                    f"| {rnd.file} | {rnd.number} | {rnd.date} | {rnd.verdict} | {_cell(found_text)} |"
                )
        metrics.append(("Review rounds", "; ".join(parts)))
        total = (
            ", ".join(f"{k} {v}" for k, v in sorted(sev_total.items()))
            if sev_total
            else "0"
        )
        metrics.append(("Review findings", _cell(total)))
        if not review_rows:
            review_rows.append("| none | - | - | - | - |")

    # Transcripts.
    paths = transcript_files(args.transcripts, slug)
    tfacts = read_transcripts(paths, slug)
    time_rows: list[str] = []
    if tfacts.files == 0 or tfacts.first is None or tfacts.last is None:
        reason = "unknown (no transcript)"
        metrics += [
            ("Time (min)", reason),
            ("Rework reruns", reason),
            ("Total tool calls", reason),
            ("Compactions (auto/manual)", reason),
        ]
        time_rows.append(f"| {reason} | - |")
        first: float | None = None
    else:
        first = tfacts.first
        b = tfacts.buckets
        span = tfacts.last - tfacts.first
        metrics.append(
            (
                "Time (min)",
                f"active {_minutes(b['active'])}, gate_wait {_minutes(b['gate_wait'])}, review_wait {_minutes(b['review_wait'])}, "
                f"human_wait {_minutes(b['human_wait'])}, span {_minutes(span)}",
            )
        )
        metrics.append(("Rework reruns", str(tfacts.reruns)))
        top = sorted(tfacts.tool_names.items(), key=lambda kv: (-kv[1], kv[0]))[
            :TOP_TOOL_NAMES
        ]
        named = ", ".join(f"{_cell(k)} {v}" for k, v in top)
        metrics.append(
            (
                "Total tool calls",
                f"{tfacts.tool_calls} ({named})" if named else str(tfacts.tool_calls),
            )
        )
        metrics.append(
            (
                "Compactions (auto/manual)",
                f"{tfacts.auto + tfacts.manual} ({tfacts.auto}/{tfacts.manual})",
            )
        )
        for name in ("active", "gate_wait", "review_wait", "human_wait", "idle"):
            time_rows.append(f"| {name} | {_minutes(b[name])} |")
        time_rows.append(f"| span | {_minutes(span)} |")
        time_rows.append(f"| transcript files | {tfacts.files} |")
        time_rows.append(f"| bad lines | {tfacts.bad_lines} |")

    # Commits.
    commits = plan_commits(args.repo, slug)
    if commits is None:
        metrics += [
            ("Commits", "unknown (git log failed)"),
            ("Prompt→commit time", "unknown (git log failed)"),
        ]
    else:
        shas = ", ".join(sha[:9] for sha, _ in commits)
        metrics.append(("Commits", f"{len(commits)} ({shas})" if commits else "0"))
        if not commits:
            metrics.append(("Prompt→commit time", "unknown (no commit)"))
        elif first is None:
            metrics.append(("Prompt→commit time", "unknown (no transcript)"))
        else:
            metrics.append(
                ("Prompt→commit time", f"{_minutes(commits[-1][1] - first)} min")
            )

    lines = ["", "## Efficiency Metrics", "", "| Metric | Value |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in metrics]
    lines += [
        "",
        "### Gate Record",
        "",
        "| Run | Started (UTC) | Result | Failed blocking checks | Duration (s) | Rerun reason |",
        "|---|---|---|---|---|---|",
    ]
    lines += gate_rows
    lines += [
        "",
        "### Review Record",
        "",
        "| File | Round | Date | Verdict | Findings |",
        "|---|---|---|---|---|",
    ]
    lines += review_rows
    lines += ["", "### Time Record", "", "| Bucket | Minutes |", "|---|---|"]
    lines += time_rows
    lines.append("")
    body = "\n".join(lines) + "\n"
    unknown = sum(1 for _, value in metrics if value.startswith("unknown ("))
    return body, len(metrics), unknown


def fill(args: FillArgs) -> tuple[int, str]:
    """FACTS_FILL: ``(exit code, last line)``."""
    try:
        text = read_text(args.reflection, "reflection_unreadable")
        block = find_block(text, FACTS_BEGIN, FACTS_END_RE)
        if block is None:
            raise FactsError("no_facts_markers")
        body, fields, unknown = build_facts(args)
        write_text(
            args.reflection,
            write_block(text, block, body, "<!-- facts:end sha256={hex} -->"),
        )
    except FactsError as exc:
        return 1, f"facts_fail:{exc}"
    except OSError:
        return 1, "facts_fail:reflection_unwritable"
    return 0, f"facts_ok fields={fields} unknown={unknown}"


def check(reflection: Path) -> tuple[int, str]:
    """The hash check of FACTS_BLOCK and RESIDUE_BLOCK."""
    try:
        text = read_text(reflection, "reflection_unreadable")
    except FactsError as exc:
        return 1, f"check_fail:{exc}"
    facts = facts_state(text)
    if facts != "ok":
        return 1, f"check_fail:facts_{facts}"
    residue = residue_state(text)
    if residue == "hand_edited":
        return 1, "check_fail:residue_hand_edited"
    return 0, f"check_ok facts=ok residue={'ok' if residue == 'ok' else residue}"


# ---- MOVE_RULE.
def norm(path: str | Path) -> str:
    return str(path).replace("\\", "/").rstrip("/").lower()


def is_link(path: Path) -> bool:
    """True for a symbolic link or a Windows junction. MOVE_RULE follows neither."""
    if path.is_symlink():
        return True
    check: Callable[[Path], bool] | None = getattr(os.path, "isjunction", None)
    return bool(check(path)) if check is not None else False


def file_list(root: Path) -> list[str]:
    """``<relative path>\\t<sha256>`` of each file under ROOT, in path order.

    A link has the row ``<relative path>\\tlink:<target>`` and the walk does not enter it.
    ``os.walk`` lists a link to a folder with the folder names while its target exists, and
    with the file names when the target is gone. The rows for both are the same, so a rename
    that makes an absolute link point to a missing path does not change the list (EA-24).
    """
    rows: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        keep: list[str] = []
        for name in sorted(dirnames):
            path = Path(dirpath) / name
            if is_link(path):
                rows.append(f"{path.relative_to(root).as_posix()}\tlink:{os.readlink(path)}")
            else:
                keep.append(name)
        dirnames[:] = keep
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if is_link(path):
                rows.append(f"{rel}\tlink:{os.readlink(path)}")
                continue
            digest = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            rows.append(f"{rel}\t{digest.hexdigest()}")
    return sorted(rows)


def walk_stats(root: Path) -> tuple[float | None, int, int]:
    """The newest file time, the file count and the bytes under ROOT (no link followed)."""
    newest: float | None = None
    files = size = 0
    for dirpath, _dirs, names in os.walk(root, followlinks=False):
        for name in names:
            try:
                st = (Path(dirpath) / name).lstat()
            except OSError:
                continue
            files += 1
            size += st.st_size
            newest = st.st_mtime if newest is None else max(newest, st.st_mtime)
    return newest, files, size


def _force_rm(func: Callable[[str], object], path: str, _exc: object) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: Path) -> None:
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_force_rm)
    else:
        shutil.rmtree(path, onerror=_force_rm)


def lock_probe(src: Path) -> bool:
    """True when SRC can be renamed (no file of it is held open without share-delete)."""
    probe = src.with_name(src.name + ".residue-lockprobe")
    try:
        os.rename(src, probe)
    except OSError:
        return False
    os.rename(probe, src)
    return True


def same_volume(a: Path, b: Path) -> bool:
    return (
        os.path.splitdrive(str(a.resolve()))[0].lower()
        == os.path.splitdrive(str(b.resolve()))[0].lower()
    )


def copy_tree(src: Path, dst: Path) -> object:
    return shutil.copytree(src, dst, symlinks=True)


def move_item(
    src: Path, dst: Path, force_copy: bool = False, copier: Copier = copy_tree
) -> tuple[str, str]:
    """Move SRC to DST by MOVE_RULE; ``(fate, list_sha256)``. The fate is ``moved`` or
    ``failed <kind>``; a failure keeps SRC and deletes a partial copy. When the list check
    after a rename fails, DST goes back to SRC; if that rename fails too, FactsError names
    both paths, because the manifest line ``-`` would then be false."""
    if not lock_probe(src):
        return "failed locked", "-"
    dst.parent.mkdir(parents=True, exist_ok=True)
    before = file_list(src)
    digest = sha256_text("\n".join(before))
    if not force_copy and same_volume(src, dst.parent):
        try:
            os.rename(src, dst)
        except OSError as exc:
            return f"failed rename {type(exc).__name__}", digest
        if file_list(dst) != before:
            try:
                os.rename(dst, src)
            except OSError as exc:
                raise FactsError(
                    f"move_fail:rename_back {dst} -> {src} {type(exc).__name__}"
                ) from exc
            return "failed path_list", digest
        return "moved", digest
    try:
        copier(src, dst)
    except (OSError, shutil.Error) as exc:
        if dst.exists():
            remove_tree(dst)
        return f"failed copy {type(exc).__name__}", digest
    after = file_list(dst)
    if after != before:
        before_paths = [r.split("\t")[0] for r in before]
        after_paths = [r.split("\t")[0] for r in after]
        if before_paths != after_paths:
            fate = "failed path_list"
        else:
            bad = next(b.split("\t")[0] for b, a in zip(before, after) if b != a)
            fate = f"failed content {bad}"
        remove_tree(dst)
        return fate, digest
    remove_tree(src)
    return "moved", digest


def target_for(archive_root: Path, slug: str, name: str) -> Path:
    base = archive_root / "residue" / slug
    target = base / name
    n = 2
    while target.exists():
        target = base / f"{name}-{n}"
        n += 1
    return target


def manifest_line(manifest: Path, values: Sequence[str]) -> None:
    manifest.parent.mkdir(parents=True, exist_ok=True)
    new = not manifest.exists()
    with open(manifest, "a", encoding="utf-8", newline="\n") as fh:
        if new:
            fh.write("\t".join(MANIFEST_COLUMNS) + "\n")
        fh.write("\t".join(values) + "\n")


# ---- RESIDUE_FILL.
@dataclass
class Item:
    """One own item of the plan."""

    path: str
    kind: str
    owner: str
    fate: str = ""


@dataclass(frozen=True)
class ResidueArgs:
    """The inputs of one residue run."""

    plan: Path
    reflection: Path
    receipts: Path
    repo: Path
    move: bool
    final: bool
    archive_root: Path | None
    live_set: Path | None


def _receipt_lines(path: Path) -> list[str]:
    try:
        return [
            ln.strip()
            for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
    except OSError:
        return []


def _paths_after(lines: Iterable[str], prefix: str) -> list[str]:
    out: list[str] = []
    for line in lines:
        if line.startswith(prefix):
            rest = line[len(prefix) :].split()
            if rest:
                out.append(rest[0])
    return out


def commit_candidate(receipts: Path) -> str | None:
    found = _paths_after(_receipt_lines(receipts / "commit-run.txt"), "candidate ")
    return found[-1] if found else None


def own_items(receipts: Path, slug: str) -> list[Item]:
    """The own items of the plan, from the receipts that its rows wrote."""
    items: list[Item] = []
    clone = _paths_after(_receipt_lines(receipts / "cl.txt"), "clone_ready ")
    if clone:
        items.append(Item(clone[-1], "clone", slug))
    for path in _paths_after(
        _receipt_lines(receipts / "h12-cand.txt"), "gate_candidate_ready "
    ):
        items.append(Item(path, "candidate", slug))
    items.append(
        Item(
            commit_candidate(receipts) or COMMIT_CAND_PLACEHOLDER,
            "commit-candidate",
            slug,
        )
    )
    for path in _receipt_lines(receipts / "review-clones.txt"):
        items.append(Item(path, "review-clone", slug))
    for path in _receipt_lines(receipts / "pytmp-roots.txt"):
        items.append(Item(path, "pytmp", slug))
    items.append(Item(str(receipts).replace("\\", "/"), "receipts", slug))
    unique: list[Item] = []
    seen: set[str] = set()
    for item in items:
        key = norm(item.path)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _git(repo: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def registered_worktrees(repo: Path) -> set[str]:
    out = _git(repo, "worktree", "list", "--porcelain") or ""
    return {
        norm(line[len("worktree ") :])
        for line in out.splitlines()
        if line.startswith("worktree ")
    }


def plan_open(repo: Path, slug: str) -> bool:
    """True when the plan's ``task.md`` at ``HEAD`` exists and is not ``status: "complete"``."""
    body = _git(repo, "show", f"HEAD:docs/execution/plans/{slug}/task.md")
    if body is None:
        return False
    return 'status: "complete"' not in body.splitlines()


def tools_text(repo: Path) -> str:
    out = _git(repo, "ls-files", "--", "tools") or ""
    parts: list[str] = []
    for rel in out.splitlines():
        path = repo / rel
        if (
            path.suffix
            in (".py", ".ps1", ".psm1", ".sh", ".json", ".yaml", ".toml", ".md")
            and path.is_file()
        ):
            parts.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts).replace("\\", "/").lower()


def is_keep(path: str, tools_blob: str) -> bool:
    name = Path(path).name
    if name in ARCHIVE_KEEP_NAMES or name.startswith("stop_gate_"):
        return True
    return norm(path) in tools_blob


def shared_owner(item: Item, args: ResidueArgs, slug: str) -> str | None:
    """The other open plan for which ITEM is live (LIVE_SET), or None."""
    want = norm(item.path)
    if args.live_set is not None:
        for line in _receipt_lines(args.live_set):
            path, _, owner = line.partition("\t")
            owner = owner.strip()
            if norm(path) == want and owner and owner != slug:
                return owner
    marker = Path(item.path) / ".git" / "scratch-clone.json"
    if marker.is_file():
        try:
            data = _as_dict(json.loads(marker.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            data = None
        val = data.get("slug") if data is not None else None
        if (
            isinstance(val, str)
            and Path(val).name != slug
            and plan_open(args.repo, Path(val).name)
        ):
            return Path(val).name
    lanes = args.repo / ".git" / "lanes"
    if lanes.is_dir():
        for card_path in sorted(lanes.glob("*.json")):
            try:
                card = _as_dict(json.loads(card_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
            if card is None or card.get("state") == "released":
                continue
            plan = Path(str(card.get("plan", "")).replace("\\", "/").rstrip("/")).name
            if norm(str(card.get("worktree", ""))) == want and plan and plan != slug:
                return plan
    root = args.receipts.parent
    if root.is_dir():
        for other in sorted(p for p in root.iterdir() if p.is_dir() and p.name != slug):
            for name in ("pytmp-roots.txt", "review-clones.txt"):
                if want in {
                    norm(x) for x in _receipt_lines(other / name)
                } and plan_open(args.repo, other.name):
                    return other.name
    return None


def decide(
    item: Item, args: ResidueArgs, slug: str, registered: set[str], tools_blob: str
) -> None:
    """The fate of ITEM by the first rule that applies (moves are done later)."""
    if item.kind == "commit-candidate" and item.path == COMMIT_CAND_PLACEHOLDER:
        item.fate = "remove-at COMMIT"
        return
    if norm(item.path) in registered:
        item.fate = "handed-over orchestrator"
    elif is_keep(item.path, tools_blob):
        item.fate = "left keep"
    elif (owner := shared_owner(item, args, slug)) is not None:
        item.owner = owner
        item.fate = f"left shared {owner}"
    elif item.kind in ("clone", "commit-candidate"):
        item.fate = "remove-at COMMIT"
    elif item.kind == "receipts":
        item.fate = "left evidence"
    elif not Path(item.path).exists():
        item.fate = "removed"
    else:
        item.fate = ""


def residue_body(items: Sequence[Item]) -> str:
    lines = ["", "| Path | Owner | Fate |", "|---|---|---|"]
    for item in items:
        shown = item.path if item.path == COMMIT_CAND_PLACEHOLDER else f"`{item.path}`"
        lines.append(f"| {shown} | {item.owner} | {item.fate} |")
    lines.append("")
    return "\n".join(lines) + "\n"


ROW_RE = re.compile(
    r"^\| (?P<path>`[^`]+`|\(COMMIT gate candidate\)) \| (?P<owner>[^|]+?) \| (?P<fate>[^|]+?) \|$"
)


def parse_residue(body: str) -> list[Item]:
    items: list[Item] = []
    for line in body.splitlines():
        m = ROW_RE.match(line)
        if m:
            items.append(
                Item(
                    m.group("path").strip("`"), "row", m.group("owner"), m.group("fate")
                )
            )
    return items


def residue(
    args: ResidueArgs,
    force_copy: bool = False,
    copier: Copier = copy_tree,
    today: str | None = None,
) -> tuple[int, str]:
    """RESIDUE_FILL or RESIDUE_FINAL: ``(exit code, last line)``."""
    slug = args.plan.name
    try:
        text = read_text(args.reflection, "reflection_unreadable")
        block = find_block(text, RESIDUE_BEGIN, RESIDUE_END_RE)
        if block is None:
            raise FactsError("no_residue_markers")
        if args.final:
            return _final(args, text, block)
        items = own_items(args.receipts, slug)
        registered = registered_worktrees(args.repo)
        blob = tools_text(args.repo)
        moved = 0
        day = today or dt.datetime.now(dt.timezone.utc).date().isoformat()
        for item in items:
            decide(item, args, slug, registered, blob)
            if item.fate:
                continue
            if not args.move or args.archive_root is None:
                item.fate = "left no-move"
                continue
            src = Path(item.path)
            dst = target_for(args.archive_root, slug, src.name)
            newest, files, size = walk_stats(src)
            fate, digest = move_item(src, dst, force_copy=force_copy, copier=copier)
            stamp = (
                dt.datetime.fromtimestamp(newest, dt.timezone.utc).isoformat()
                if newest is not None
                else "-"
            )
            archive = str(dst).replace("\\", "/")
            manifest_line(
                args.archive_root / f"_residue-manifest-{day}.tsv",
                (
                    item.path,
                    archive if fate == "moved" else "-",
                    fate,
                    item.owner,
                    stamp,
                    str(files),
                    str(size),
                    digest,
                ),
            )
            if fate == "moved":
                moved += 1
                item.fate = f"moved {archive}"
            else:
                item.fate = f"left {fate}"
        write_text(
            args.reflection,
            write_block(
                text, block, residue_body(items), "<!-- residue:end sha256={hex} -->"
            ),
        )
    except FactsError as exc:
        return 1, f"residue_fail:{exc}"
    except OSError:
        return 1, "residue_fail:reflection_unwritable"
    left = sum(1 for i in items if i.fate.startswith("left "))
    return 0, f"residue_ok items={len(items)} moved={moved} left={left}"


def _final(args: ResidueArgs, text: str, block: Block) -> tuple[int, str]:
    if residue_state(text) != "ok":
        raise FactsError("residue_pending")
    items = parse_residue(block.body(text))
    cand = commit_candidate(args.receipts)
    removed = left = 0
    for item in items:
        if item.fate != "remove-at COMMIT":
            continue
        if item.path == COMMIT_CAND_PLACEHOLDER:
            if cand is None:
                item.fate = "left no-candidate-path"
                left += 1
                continue
            item.path = cand
        if Path(item.path).exists():
            item.fate = "left on-disk"
            left += 1
        else:
            item.fate = "removed"
            removed += 1
    write_text(
        args.reflection,
        write_block(
            text, block, residue_body(items), "<!-- residue:end sha256={hex} -->"
        ),
    )
    return 0, f"residue_final_ok removed={removed} left={left}"


# ---- CLI.
def _existing_dir(raw: str) -> Path:
    path = Path(raw)
    if not path.is_dir():
        raise argparse.ArgumentTypeError(f"not_a_folder:{raw}")
    return path


def _existing_file(raw: str) -> Path:
    path = Path(raw)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"not_a_file:{raw}")
    return path


def _row_id(raw: str) -> str:
    if not ROW_ID_RE.match(raw):
        raise argparse.ArgumentTypeError(f"bad_row_id:{raw}")
    return raw


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = _Parser(
        prog="reflection_facts.py",
        description="Fill the facts and residue blocks of a v3 reflection.",
    )
    sub = parser.add_subparsers(dest="verb", required=True, parser_class=_Parser)
    f = sub.add_parser("fill", help="FACTS_FILL")
    f.add_argument("--plan", required=True, type=_existing_dir)
    f.add_argument("--reflection", required=True, type=_existing_file)
    f.add_argument("--cutoff", required=True, type=_row_id)
    f.add_argument("--repo", required=True, type=_existing_dir)
    f.add_argument("--gate-root", required=True, type=Path)
    f.add_argument("--transcripts", required=True, action="append", type=Path)
    f.add_argument("--handoffs", required=True, type=Path)
    c = sub.add_parser("check", help="the hash check")
    c.add_argument("--reflection", required=True, type=_existing_file)
    r = sub.add_parser("residue", help="RESIDUE_FILL and RESIDUE_FINAL")
    r.add_argument("--plan", required=True, type=_existing_dir)
    r.add_argument("--reflection", required=True, type=_existing_file)
    r.add_argument("--receipts", required=True, type=_existing_dir)
    r.add_argument("--repo", required=True, type=_existing_dir)
    r.add_argument("--move", action="store_true")
    r.add_argument("--final", action="store_true")
    r.add_argument("--archive-root", type=Path)
    r.add_argument("--live-set", type=_existing_file)
    args = parser.parse_args(argv)
    if args.verb == "residue":
        if args.move and args.final:
            r.error("move_and_final")
        if args.move and args.archive_root is None:
            r.error("archive_root_required")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.verb == "fill":
        repo = Path(args.repo)
        code, line = fill(
            FillArgs(
                plan=args.plan,
                reflection=args.reflection,
                cutoff=args.cutoff,
                repo=repo,
                gate_root=args.gate_root,
                transcripts=tuple(args.transcripts),
                handoffs=args.handoffs,
            )
        )
    elif args.verb == "check":
        code, line = check(args.reflection)
    else:
        code, line = residue(
            ResidueArgs(
                plan=args.plan,
                reflection=args.reflection,
                receipts=args.receipts,
                repo=Path(args.repo),
                move=args.move,
                final=args.final,
                archive_root=args.archive_root,
                live_set=args.live_set,
            )
        )
    print(line)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
