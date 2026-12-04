#!/usr/bin/env python3
"""
append_action_log.py — EI5 telemetry action log.

Closes the report→decision→outcome loop. The cadence step (session-meta-review.md)
surfaces aggregator recommendations to the human via /plan-corrections; this tool
records what was recommended and the disposition (acted / deferred / rejected), so
the telemetry report is no longer write-only (which is how the *previous* telemetry
attempt died).

External-input write tool → full boundary contract (see the EI5 Boundary Inventory):
validates date format, recommendation/disposition enums, and required fields;
escapes pipe/newline in free-text notes so the markdown table stays intact.

Usage:
    python tools/append_action_log.py --date 2026-06-15 --report coverage_X.md \
        --recommendation PRUNING_CANDIDATE --section quick_commands \
        --disposition deferred --link-notes "next slim pass" \
        --path .agent/reports/action-log.md --registry .agent/schemas/registry.yaml

``--path`` and ``--registry`` are required and have no default. A run without them
exits 2.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

# Sibling-tool import (registry loader) — single source of truth for section_ids.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aggregate_reflections as agg  # noqa: E402

# Dispositions a human can record for a surfaced recommendation.
DISPOSITIONS = {"acted", "deferred", "rejected"}
# Recommendation verdicts emitted by aggregate_reflections.py (kept in sync).
RECOMMENDATIONS = {
    "PRUNING_CANDIDATE",
    "RAREBUT_DECISIVE",
    "INVESTIGATE_DECAY",
    "DELEGATION_CANDIDATE",
    "INSUFFICIENT_DATA",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_HEADER = """# Telemetry Action Log

> EI5 loop-closure. Each cadence run of `aggregate_reflections.py` (see
> `.agent/workflows/session-meta-review.md` Step 6) surfaces recommendations to the
> human via `/plan-corrections`; this log records the disposition so the report is
> not write-only. Append-only — history is intentionally cumulative.
>
> **Disposition** ∈ {`acted`, `deferred`, `rejected`}.
> **Recommendation** ∈ {`PRUNING_CANDIDATE`, `RAREBUT_DECISIVE`, `INVESTIGATE_DECAY`,
> `DELEGATION_CANDIDATE`, `INSUFFICIENT_DATA`}.

| Date | Report | Recommendation | Section | Disposition | Link / Notes |
|------|--------|----------------|---------|-------------|--------------|
"""


def _escape_cell(text: str) -> str:
    """Make free text safe for a single markdown table cell."""
    return text.replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()


def _require_nonempty(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _registry_section_ids(registry: str | Path) -> set[str]:
    """Best-effort load of registry section_ids (for the section warning)."""
    try:
        return set(agg.load_registry(str(registry)).get("sections", {}).keys())
    except Exception:  # pragma: no cover - registry optional for the warning
        return set()


def _warn_report(report: str) -> None:
    """Warn (not fail) if `report` is not a bare `.agent/reports/*.md` basename."""
    if report != os.path.basename(report) or "/" in report or "\\" in report:
        print(
            f"[action-log] WARN: report {report!r} is not a bare basename "
            "(expected a .agent/reports/*.md filename, no path separators)",
            file=sys.stderr,
        )
    elif not report.endswith(".md"):
        print(
            f"[action-log] WARN: report {report!r} should be a .md coverage filename",
            file=sys.stderr,
        )


def _warn_section(section: str, registry: str | Path | None) -> None:
    """Warn (not fail) if `section` is not a known registry section_id.

    No registry (``None``) means no warning: the caller gave nothing to check against.
    """
    if registry is None:
        return
    known = _registry_section_ids(registry)
    if known and section not in known:
        print(
            f"[action-log] WARN: section {section!r} is not a known registry "
            "section_id (registry.yaml)",
            file=sys.stderr,
        )


def append_row(
    *,
    date: str,
    report: str,
    recommendation: str,
    section: str,
    disposition: str,
    link_notes: str = "",
    path: str | Path,
    registry: str | Path | None = None,
) -> str:
    """Validate and append one dated row to the action log; return the row text.

    ``path`` is the log file and has no default. ``registry`` is the registry.yaml
    that the soft section warning reads; ``None`` skips that warning.

    Raises ``ValueError`` on any boundary violation (malformed date, unknown
    recommendation/disposition, empty required field) — no silent coercion.
    Creates the log with its header if it does not yet exist.
    """
    if not _DATE_RE.match(date or ""):
        raise ValueError(f"date must be YYYY-MM-DD, got {date!r}")
    report = _require_nonempty(report, "report")
    section = _require_nonempty(section, "section")
    if recommendation not in RECOMMENDATIONS:
        raise ValueError(
            f"recommendation must be one of {sorted(RECOMMENDATIONS)}, "
            f"got {recommendation!r}"
        )
    if disposition not in DISPOSITIONS:
        raise ValueError(
            f"disposition must be one of {sorted(DISPOSITIONS)}, got {disposition!r}"
        )

    # Soft boundary checks (warn, not fail — per the EI5 Boundary Inventory):
    # report should be a bare .agent/reports/*.md basename; section should be a
    # known registry section_id.
    _warn_report(report)
    _warn_section(section, registry)

    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_HEADER, encoding="utf-8")

    row = (
        f"| {date} | {_escape_cell(report)} | {recommendation} | "
        f"{_escape_cell(section)} | {disposition} | {_escape_cell(link_notes)} |\n"
    )
    with path.open("a", encoding="utf-8") as f:
        f.write(row)
    return row


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Invalid enum values are rejected by argparse (exit 2)."""
    parser = argparse.ArgumentParser(
        description="Append a dated disposition row to the telemetry action log (EI5)."
    )
    parser.add_argument("--date", required=True, help="YYYY-MM-DD")
    parser.add_argument(
        "--report", required=True, help="Source coverage report filename"
    )
    parser.add_argument(
        "--recommendation", required=True, choices=sorted(RECOMMENDATIONS)
    )
    parser.add_argument("--section", required=True, help="registry section_id")
    parser.add_argument("--disposition", required=True, choices=sorted(DISPOSITIONS))
    parser.add_argument("--link-notes", default="", help="Optional link / note")
    parser.add_argument("--path", required=True, help="Log file path")
    parser.add_argument(
        "--registry", required=True, help="registry.yaml for the section warning"
    )
    args = parser.parse_args(argv)

    row = append_row(
        date=args.date,
        report=args.report,
        recommendation=args.recommendation,
        section=args.section,
        disposition=args.disposition,
        link_notes=args.link_notes,
        path=args.path,
        registry=args.registry,
    )
    print(f"[action-log] appended: {row.strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
