#!/usr/bin/env python3
"""The decision ledger of a campaign: records, digest, answers and queue (AO3 MEU-930).

Commands::

    orch_ledger.py add --db <store> --op <key> --record <json file>
    orch_ledger.py trailer --id <L-n>
    orch_ledger.py digest --db <store> --campaign <id> [--repo <main>]
    orch_ledger.py answer --db <store> --session <s> --message <uuid> [--repo <main>]
    orch_ledger.py push-queue --db <store> [--repo <main>]

``add`` checks each key of a record (``ledger_bad:<key>``, exit 2) and adds it through
``orch_store.py``. ``trailer`` prints the commit trailer ``Decision-Ref: L-n``. ``digest`` writes
``<repo>/.agent/context/orchestration/<campaign>-decisions.md``. ``answer`` reads a typed human
record and applies all of its rulings in one transaction, or none of them::

    uphold L-a[ to L-b]
    overturn L-a[ to L-b] to <option>

The clauses are split by ``,``. A refused answer is ``answer_bad:<clause>``,
``answer_bad:unknown_id:L-n`` or ``answer_bad:unknown_option:L-n:<option>``; a message that the
human did not type is ``charter_bad:not_typed``. ``push-queue`` lists the commits that
``origin/main`` does not have with the records that their trailers name. A medium-cost record
without an answer is ``push_blocked:L-n`` and a trailer that names no record is
``ledger_missing:L-n`` (exit 3). It only reads: it never sends a commit to a remote.

This file writes no table: each write is a function of ``orch_store.py``. ``--now-utc`` sets the
clock of a test store. The production store refuses it.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import credits_state as cs  # noqa: E402
from tools import orch_store as st  # noqa: E402
from tools import run_parameters as rp  # noqa: E402

TRAILER = "Decision-Ref"
DIGEST_DIR = Path(".agent/context/orchestration")
# The id form of the charter schema, so the digest file stays in its folder.
CAMPAIGN_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_ID = r"L-([1-9][0-9]{0,17})"
CLAUSE_RE = re.compile(
    rf"(?:uphold {_ID}(?: to {_ID})?|overturn {_ID}(?: to {_ID})? to (\S+))"
)
COST_ORDER = {"high": 0, "medium": 1, "low": 2}
# I: the log of the waiting commits is a local read; a longer one is a fault.
GIT_TIMEOUT_S = 120
WAITING_RANGE = "origin/main..main"
GIT_FORMAT = f"%H%x1f%(trailers:key={TRAILER},valueonly,unfold,separator=%x2c)%x1f%s"


@dataclass(frozen=True)
class Commit:
    """One waiting commit and the ids that its trailers name."""

    sha: str
    refs: tuple[str, ...]
    subject: str


def _repo(args: argparse.Namespace) -> Path:
    """The repository of ``--repo``, else the one that holds this file."""
    repo = ROOT if args.repo is None else Path(args.repo)
    try:
        if not repo.is_dir():
            raise st.StoreBad("ledger_bad:repo", "not a folder")
        return repo.resolve()
    except OSError as exc:
        raise st.StoreBad("ledger_bad:repo", str(exc)) from exc


def _number(row: sqlite3.Row) -> int:
    """The number of the id of a record; the oldest record has the least."""
    return int(str(row["id"])[2:])


def _today(args: argparse.Namespace) -> str:
    """The day of the store clock."""
    return st.clock_of(str(args.db), args.now_utc).date().isoformat()


def is_overdue(row: sqlite3.Row, today: str) -> bool:
    """True for a provisional ruling whose ``review_by`` day has passed."""
    return (
        row["status"] == "provisional"
        and row["review_by"] is not None
        and str(row["review_by"]) < today
    )


def is_open(row: sqlite3.Row) -> bool:
    """True for a record that has no answer and that no other record replaces."""
    return row["human_message_reference"] is None and row["status"] != "superseded"


# --- add and trailer ----------------------------------------------------------------


def verb_add(args: argparse.Namespace) -> int:
    """Check one record and add it to the ledger."""
    try:
        record = st.load_record(Path(args.record))
    except st.RecordBad as exc:
        raise st.StoreBad(f"ledger_bad:{exc.key}", str(exc)) from exc
    try:
        line = st.ledger_add(st.call_of(args), record=record)
    except st.StoreBad as exc:
        if exc.reason == "store_bad:campaign":
            raise st.StoreBad("ledger_bad:campaign", exc.detail) from exc
        raise
    st.emit(line)
    return cs.EXIT_OK


def verb_trailer(args: argparse.Namespace) -> int:
    """Print the commit trailer of one record."""
    if st.LEDGER_ID_RE.fullmatch(args.id) is None:
        raise st.StoreBad("ledger_bad:id", "not L-n")
    st.emit(f"{TRAILER}: {args.id}")
    return cs.EXIT_OK


# --- the digest ---------------------------------------------------------------------


def _section(row: sqlite3.Row) -> str | None:
    """The digest section of an open record, or None for one that needs no reader.

    ``Parked for you`` holds what waits for the human now: tier C and a high reversal cost.
    A medium cost blocks a push, whatever the tier. A low cost is listed while provisional.
    """
    if row["tier"] == "C" or row["reversal_cost"] == "high":
        return "Parked for you"
    if row["reversal_cost"] == "medium":
        return "Before the next push"
    return "Provisional low" if row["status"] == "provisional" else None


SECTIONS = ("Parked for you", "Before the next push", "Provisional low")


def _plain(text: object) -> str:
    """A text of a record as one printable line."""
    return st.one_line(" ".join(str(text).split()))


def _entry(row: sqlite3.Row, today: str) -> list[str]:
    """The lines of one record in the digest."""
    facts = [f"tier {row['tier']}", row["m_class"], f"{row['reversal_cost']} cost"]
    if row["review_by"] is not None:
        state = "overdue since" if is_overdue(row, today) else "review by"
        facts.append(f"{state} {row['review_by']}")
    return [
        f"- {row['id']} ({', '.join(facts)}): {_plain(row['question'])}",
        f"  - Chosen {_plain(row['chosen'])}: {_plain(row['tldr'])}",
    ]


def render_digest(campaign: str, rows: Iterable[sqlite3.Row], today: str) -> str:
    """The digest text of the records of one campaign.

    Inside a section: the overdue provisional rulings first, then the high reversal cost
    first, then the oldest first.
    """
    records = list(rows)
    ordered = sorted(
        (row for row in records if is_open(row)),
        key=lambda row: (
            not is_overdue(row, today),
            COST_ORDER[str(row["reversal_cost"])],
            _number(row),
        ),
    )
    lines = [f"# Decisions of {campaign}", ""]
    for section in SECTIONS:
        lines += [f"## {section}", ""]
        entries = [row for row in ordered if _section(row) == section]
        for row in entries:
            lines += _entry(row, today)
        lines += [""] if entries else ["None.", ""]
    count = sum(row["tier"] == "A" for row in records)
    lines += ["## Tier A", "", f"Count: {count}", ""]
    return "\n".join(lines)


def verb_digest(args: argparse.Namespace) -> int:
    """Write the digest file of one campaign."""
    campaign = str(args.campaign)
    if CAMPAIGN_RE.fullmatch(campaign) is None:
        raise st.StoreBad("ledger_bad:campaign", "not a campaign id")
    repo, today = _repo(args), _today(args)
    with st.open_read(str(args.db)) as con:
        # One read transaction, so the campaign and its records are of one time.
        con.execute("BEGIN")
        known = con.execute(
            "SELECT 1 FROM campaigns WHERE id = ?", (campaign,)
        ).fetchone()
        rows = con.execute(
            "SELECT * FROM ledger WHERE campaign = ?", (campaign,)
        ).fetchall()
        con.execute("COMMIT")
    if known is None:
        raise st.StoreBad("ledger_bad:campaign", "no campaign has this id")
    path = repo / DIGEST_DIR / f"{campaign}-decisions.md"
    data = render_digest(campaign, rows, today).encode("utf-8")
    try:
        _replace_file(path, data)
    except OSError as exc:
        raise st.StoreBad("ledger_bad:digest", str(exc)) from exc
    st.log("info", "digest_written", campaign=campaign, records=len(rows))
    st.emit(f"digest {path.as_posix()}")
    return cs.EXIT_OK


def _replace_file(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` in one step, so a reader sees the old or the new file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise


# --- the answer ---------------------------------------------------------------------


def parse_answer(text: str) -> list[st.Ruling]:
    """The rulings of an answer, one for each clause.

    Raises:
        StoreBad: ``answer_bad:<clause>`` for the first clause that does not parse.
    """
    rulings: list[st.Ruling] = []
    for clause in (part.strip() for part in text.strip().split(",")):
        match = CLAUSE_RE.fullmatch(clause)
        if match is None:
            raise st.StoreBad(f"answer_bad:{clause}", "not a clause of an answer")
        option = match.group(5)
        low, high = match.group(1, 2) if option is None else match.group(3, 4)
        first, last = int(low), int(low if high is None else high)
        if last < first:
            raise st.StoreBad(f"answer_bad:{clause}", "the range ends before it starts")
        rulings.append(st.Ruling(clause, first, last, option))
    return rulings


def verb_answer(args: argparse.Namespace) -> int:
    """Apply the rulings of one typed human record."""
    message = str(args.message)
    try:
        text = rp.typed_answer(_repo(args), str(args.session), message)
    except rp.Refusal as exc:
        known = exc.reason.startswith("charter_bad:")
        reason = exc.reason if known else f"charter_bad:{exc.reason}"
        raise st.StoreBad(reason, str(exc)) from exc
    except (OSError, rp.GitError) as exc:
        raise st.StoreBad("charter_bad:io", str(exc)) from exc
    call = st.Call(str(args.db), f"answer:{message}", args.now_utc)
    st.emit(st.record_answer(call, message=message, rulings=parse_answer(text)))
    return cs.EXIT_OK


# --- the queue of waiting commits ---------------------------------------------------


def waiting_commits(repo: Path) -> list[Commit]:
    """The commits of ``origin/main..main``, the oldest first.

    Raises:
        StoreBad: ``ledger_bad:git`` when git cannot list them.
    """
    argv = [
        "git",
        "-C",
        str(repo),
        "-c",
        "log.showSignature=false",
        "-c",
        "i18n.logOutputEncoding=UTF-8",
        "log",
        "-z",
        "--reverse",
        "--no-color",
        f"--format=tformat:{GIT_FORMAT}",
        WAITING_RANGE,
        "--",
    ]
    env = {
        key: value for key, value in os.environ.items() if key not in cs.GIT_ENV_DROPPED
    }
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv
            argv,
            capture_output=True,
            check=False,
            env=env,
            timeout=GIT_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise st.StoreBad("ledger_bad:git", str(exc)) from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise st.StoreBad("ledger_bad:git", detail)
    commits: list[Commit] = []
    for record in proc.stdout.decode("utf-8", errors="replace").split("\0"):
        if not record.strip():
            continue
        fields = record.split("\x1f", 2)
        if len(fields) != 3:
            raise st.StoreBad("ledger_bad:git", "git gave a record with no subject")
        refs = tuple(ref.strip() for ref in fields[1].split(",") if ref.strip())
        commits.append(Commit(fields[0].strip(), refs, fields[2].strip()))
    return commits


def _named_records(db: str, ids: set[str]) -> dict[str, sqlite3.Row]:
    """The records of the ledger that ``ids`` name; no id needs no store."""
    if not ids:
        return {}
    with st.open_read(db) as con:
        rows = con.execute("SELECT * FROM ledger").fetchall()
    return {str(row["id"]): row for row in rows if row["id"] in ids}


def verb_push_queue(args: argparse.Namespace) -> int:
    """List the waiting commits and refuse while a medium-cost record has no answer.

    Every fact is about the records that the waiting commits name.
    """
    today = _today(args)
    commits = waiting_commits(_repo(args))
    ids = {ref for commit in commits for ref in commit.refs}
    records = _named_records(str(args.db), ids)
    rows = sorted(records.values(), key=_number)
    for row in rows:
        if is_overdue(row, today):
            st.emit(f"overdue {row['id']} review_by {row['review_by']}")
    for commit in commits:
        st.emit(" ".join((commit.sha[:12], *commit.refs, "|", commit.subject)))
    overturns = Counter(
        str(row["m_class"]) for row in rows if row["status"] == "overturned"
    )
    for m_class, count in sorted(
        overturns.items(), key=lambda item: int(item[0].removeprefix("M-"))
    ):
        st.emit(f"overturns {m_class}: {count}")
    blocked = [
        f"push_blocked:{row['id']}"
        for row in rows
        if row["reversal_cost"] == "medium" and is_open(row)
    ]
    # A trailer that names no record cannot show that its decision has an answer.
    blocked += [f"ledger_missing:{ref}" for ref in sorted(ids - set(records))]
    for line in blocked:
        st.emit(line)
    if blocked:
        st.log("warning", "queue_blocked", reasons=blocked, exit=cs.EXIT_REFUSED)
        return cs.EXIT_REFUSED
    return cs.EXIT_OK


# --- the command line ---------------------------------------------------------------

# Each verb: its arguments (``?`` marks an optional one) and its function.
VERBS: dict[str, tuple[tuple[str, ...], Callable[[argparse.Namespace], int]]] = {
    "add": (("db", "op", "record", "now-utc?"), verb_add),
    "trailer": (("id",), verb_trailer),
    "digest": (("db", "campaign", "repo?", "now-utc?"), verb_digest),
    "answer": (("db", "session", "message", "repo?", "now-utc?"), verb_answer),
    "push-queue": (("db", "repo?", "now-utc?"), verb_push_queue),
}


def build_parser() -> st.Parser:
    """The command line."""
    parser = st.Parser(
        prog="orch_ledger.py",
        allow_abbrev=False,
        description="The decision ledger of a campaign.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb, (names, run) in VERBS.items():
        sub = verbs.add_parser(verb, allow_abbrev=False)
        st.add_arguments(sub, names)
        sub.set_defaults(run=run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one verb and return the exit code."""
    return st.run_cli("ledger_bad", build_parser(), argv)


if __name__ == "__main__":
    raise SystemExit(main())
