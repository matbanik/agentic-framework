#!/usr/bin/env python3
"""
aggregate_reflections.py — Instruction Coverage Analysis aggregator.

Reads N session reflection YAMLs and emits a pruning-candidate report.
Safety: rules tagged `priority: P0` in registry.yaml are never auto-pruned.

Based on the Claude Deep Research reference implementation (§3), adapted to the
framework layout (reflections, registry and reports under the project root).

Usage:
    python tools/aggregate_reflections.py --input docs/execution/reflections \
        --registry .agent/schemas/registry.yaml --output .agent/reports
    python tools/aggregate_reflections.py --cadence --input docs/execution/reflections \
        --registry .agent/schemas/registry.yaml --output .agent/reports \
        --action-log .agent/reports/action-log.md
    python tools/aggregate_reflections.py --help

``--cadence`` (CADENCE, MEU-983) writes the report only when at least CADENCE_MIN new
reflections exist since the newest report in ``--output``. It prints one token line:
``cadence_not_due new=<n>`` or ``cadence_report <md> new=<n> recommendations=<k>``, plus
``cadence_overdue`` when ``new`` is above CADENCE_CAP. It appends one ``deferred`` row to
``--action-log`` for each surfaced recommendation. Exit 0, or 1 on a write failure.

``--input``, ``--registry`` and ``--output`` are required and have no default. A run
without them exits 2.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import yaml  # pip install pyyaml

# --- Config ---------------------------------------------------------------
DECAY_WINDOW_DAYS = 30
RECENT_DAYS = 7
SILENT_GUARD_MIN_INFLUENCE = 1  # influence>=1 without citation
LOW_FREQ_THRESHOLD = 0.05  # cited in <5% of sessions
DECAY_RATIO_THRESHOLD = 0.25  # recent freq < 25% of baseline freq
P0_NEVER_PRUNE = True  # hard safety gate
# EI3 statistical-power floor: a section observed in fewer than this many
# sessions is too thin to support a prune/relocate verdict (it would read e.g.
# "2/54 → 4% → prune" inside the noise floor). Aligned to the metrics.md
# "≥20 dispatches per row before adjusting" discipline. Such sections are
# labeled INSUFFICIENT_DATA instead. Overridable via --min-section-sample.
MIN_SECTION_SAMPLE = 20
# CADENCE (MEU-983): the existing Step 6 thresholds of session-meta-review.md
# ("≥5 new reflections", "cap ~10"). Not new values.
CADENCE_MIN = 5
CADENCE_CAP = 10
# The KI id that the H2-3d row files for a written roll-up report.
ROLLUP_KI_PREFIX = "REFLECTION-ROLLUP-"
# The recommendations that Step 6 surfaces to the human. INSUFFICIENT_DATA rows are
# below the statistical-power floor and are not surfaced.
SURFACED_ACTIONS = ("PRUNING_CANDIDATE", "RAREBUT_DECISIVE", "INVESTIGATE_DECAY")


# --- IO -------------------------------------------------------------------
# A reflection .md may carry several ```yaml fences (examples, frontmatter,
# etc.). The coverage block is the one whose parsed mapping declares
# `schema: v1` (matched cheaply by _SCHEMA_V1_RE before YAML parsing).
_YAML_FENCE_RE = re.compile(r"```yaml\s*\n(.*?)```", re.DOTALL)
_SCHEMA_V1_RE = re.compile(r"^\s*schema:\s*v1\s*$", re.MULTILINE)


def _extract_coverage_block(md_text: str) -> tuple[dict | None, str | None]:
    """Find the embedded coverage block in reflection markdown.

    Returns ``(doc, error)``:
      * ``doc`` is the parsed coverage mapping, or ``None`` if no coverage
        block is present (or a candidate block is not a mapping / fails to parse)
      * ``error`` is a message ONLY when a block that *looked* like the coverage
        block (matched ``schema: v1``) failed to parse — used to distinguish a
        genuine ``parse_error`` skip from a benign ``no_coverage_block`` skip.
    """
    candidate_error: str | None = None
    for block in _YAML_FENCE_RE.findall(md_text):
        if not _SCHEMA_V1_RE.search(block):
            continue
        try:
            doc = yaml.safe_load(block)
        except yaml.YAMLError as e:
            candidate_error = str(e)
            continue
        if isinstance(doc, dict):
            return doc, None
        candidate_error = "coverage block is not a mapping"
    return None, candidate_error


def extract_embedded_yaml(md_text: str) -> dict | None:
    """Extract the embedded ``schema: v1`` coverage mapping from a reflection.

    AC-1.1 (single-source, Option A): the reflection template authors the
    coverage YAML inside the ``.md`` itself. Returns the mapping, or ``None``
    when no coverage block is present or it is malformed.
    """
    doc, _err = _extract_coverage_block(md_text)
    return doc


def load_reflections_with_report(directory: str) -> tuple[list[dict], list[dict]]:
    """Load reflections from a directory, returning ``(parsed, skips)``.

    AC-1.1/AC-1.2: handles two formats —
      * ``*-reflection.md`` — extract the embedded ``schema: v1`` coverage block
        (the real corpus in ``docs/execution/reflections/``)
      * ``*.yaml`` — parse the whole file (legacy/test fixtures)

    ``skips`` records ``{path, reason, reason_code}`` for every discovered file
    that yielded no usable coverage mapping — NO silent drops. The invariant
    ``len(parsed) + len(skips) == discovered`` always holds, so a caller can
    report ``parsed == discovered − skipped`` with reasoned skips.
    """
    # Canonical reflection naming is `{date}-{slug}-reflection.md` (see
    # .agent/docs/artifact-naming.md). Globbing `*-reflection.md` (not `*.md`)
    # excludes TEMPLATE.md / meta docs — which carry example `schema: v1`
    # blocks that would otherwise be miscounted as session reflections.
    md_paths = sorted(glob.glob(os.path.join(directory, "*-reflection.md")))
    yaml_paths = sorted(glob.glob(os.path.join(directory, "*.yaml")))
    parsed: list[dict] = []
    skips: list[dict] = []

    for p in md_paths:
        try:
            text = Path(p).read_text(encoding="utf-8")
        except OSError as e:
            skips.append(
                {"path": p, "reason": f"read error: {e}", "reason_code": "read_error"}
            )
            continue
        doc, err = _extract_coverage_block(text)
        if doc is None:
            if err is not None:
                skips.append(
                    {
                        "path": p,
                        "reason": f"coverage block failed to parse: {err}",
                        "reason_code": "parse_error",
                    }
                )
            else:
                skips.append(
                    {
                        "path": p,
                        "reason": "no embedded coverage block (schema: v1)",
                        "reason_code": "no_coverage_block",
                    }
                )
            continue
        doc["_path"] = p
        doc["_mtime"] = datetime.fromtimestamp(os.path.getmtime(p))
        parsed.append(doc)

    for p in yaml_paths:
        try:
            with open(p, encoding="utf-8") as f:
                doc = yaml.safe_load(f)
        except yaml.YAMLError as e:
            skips.append(
                {"path": p, "reason": f"yaml error: {e}", "reason_code": "parse_error"}
            )
            continue
        if doc is None:
            skips.append(
                {"path": p, "reason": "empty yaml file", "reason_code": "empty"}
            )
            continue
        if not isinstance(doc, dict):
            skips.append(
                {
                    "path": p,
                    "reason": "yaml is not a mapping",
                    "reason_code": "not_mapping",
                }
            )
            continue
        doc["_path"] = p
        doc["_mtime"] = datetime.fromtimestamp(os.path.getmtime(p))
        parsed.append(doc)

    return parsed, skips


def load_reflections(directory: str) -> list[dict]:
    """Load reflection docs from a directory (``.md`` coverage blocks + ``.yaml``).

    Back-compatible thin wrapper over :func:`load_reflections_with_report`;
    returns only the parsed docs. Returns an empty list for empty directories.
    """
    parsed, _skips = load_reflections_with_report(directory)
    return parsed


# AC-1.4: known shorthand → canonical section_id. Coverage authors sometimes
# use ad-hoc abbreviations; these are normalized so they bucket with the
# canonical id instead of fragmenting the heatmap. Unknown ids are flagged.
# Maps a shorthand / sub-rule id to its canonical parent H2 section_id.
# Sub-rules inherit their parent H2's priority (registry.yaml header note), so
# bucketing e.g. `test_immutability` under `testing_tdd_protocol` is correct.
SECTION_ID_ALIASES = {
    "p0": "priority_0_system_constraints_non_negotiable",
    "p0_terminal": "priority_0_system_constraints_non_negotiable",
    "p0_terminal_redirect": "priority_0_system_constraints_non_negotiable",
    "p0_system_constraints": "priority_0_system_constraints_non_negotiable",
    "priority_hierarchy": "priority_0_system_constraints_non_negotiable",
    "tdd": "testing_tdd_protocol",
    "testing_tdd": "testing_tdd_protocol",
    "tdd_protocol": "testing_tdd_protocol",
    "testing": "testing_tdd_protocol",
    "test_immutability": "testing_tdd_protocol",
    "fic_workflow": "testing_tdd_protocol",
    "meu_boundaries": "testing_tdd_protocol",
    "execution": "execution_contract",
    "anti_placeholder": "execution_contract",
    "anti_premature_stop": "execution_contract",
    "self_review_prohibition": "execution_contract",
    "planning": "planning_contract",
    "boundary_input_contract": "planning_contract",
    "pre_handoff": "pre_handoff_self_review_mandatory",
    "windows_shell": "priority_0_system_constraints_non_negotiable",  # retargeted 2026-09-25
    "handoff_protocol": "artifact_naming_convention",  # relocated 2026-06-14
    "artifact_naming": "artifact_naming_convention",
    "closeout_artifact_quality": "session_discipline",
    "closeout_artifacts": "session_discipline",
    "rtk": "priority_0_system_constraints_non_negotiable",  # retargeted 2026-09-25
    "windows_shell_powershell": "priority_0_system_constraints_non_negotiable",  # retired 2026-09-25
    "rtk_token_optimized_commands": "priority_0_system_constraints_non_negotiable",  # retired 2026-09-25
    "architecture": "architecture_context",  # retired 2026-09-25
    "project_context": "architecture_context",  # retired 2026-09-25
    "quick_commands": "architecture_context",  # retired 2026-09-25
    "context_docs": "architecture_context",  # retired 2026-09-25
    "mcp_servers": "architecture_context",  # retired 2026-09-25
    "skills": "architecture_context",  # retired 2026-09-25
    "roles_workflows": "operating_model",  # retired 2026-09-25
    "testing_requirements": "testing_tdd_protocol",  # retired 2026-09-25
    "validation_pipeline": "execution_contract",  # retired 2026-09-25
    "commits": "execution_contract",  # retired 2026-09-25
    "instruction_coverage_reflection": "artifact_naming_convention",  # retired 2026-09-25
    # AC-983.4 (2026-11-27): the drifted ids of the live audit that have exactly one
    # target by drift_targets. An id with no target or with two targets stays unknown.
    "agents_communication_policy": "communication_policy",
    "agents_execution_contract": "execution_contract",
    "agents_operating_model": "operating_model",
    "agents_planning_contract": "planning_contract",
    "agents_session_discipline": "session_discipline",
    "execution_contract_self_review_prohibition": "execution_contract",
    "pre_handoff_self_review": "pre_handoff_self_review_mandatory",
    "priority_0": "priority_0_system_constraints_non_negotiable",
    "priority_0_system_constraints": "priority_0_system_constraints_non_negotiable",
}


def _registry_section_ids(registry: dict) -> set[str]:
    """Return the set of valid canonical section_ids from a loaded registry."""
    sect = registry.get("sections", {})
    if isinstance(sect, dict):
        return set(sect.keys())
    return {s["section_id"] for s in sect}


def normalize_section_id(
    sid: str, registry: dict, aliases: dict[str, str] | None = None
) -> tuple[str, str]:
    """Normalize a coverage section_id against the registry vocabulary.

    AC-1.4: returns ``(canonical_id, status)`` where status is one of
    ``known`` (already canonical), ``aliased`` (a recognized shorthand mapped
    to its canonical id), or ``unknown`` (not in registry, no alias — flagged).
    """
    aliases = SECTION_ID_ALIASES if aliases is None else aliases
    valid = _registry_section_ids(registry)
    if sid in valid:
        return sid, "known"
    # Normalize separators/case (e.g. `testing-tdd-protocol` → `testing_tdd_protocol`)
    canon = sid.strip().lower().replace("-", "_").replace(" ", "_")
    if canon in valid:
        return canon, "aliased"
    if canon in aliases and aliases[canon] in valid:
        return aliases[canon], "aliased"
    return sid, "unknown"


def drift_targets(sid: str, registry: dict) -> list[str]:
    """The registry section_ids that a drifted SID can mean, sorted.

    AC-983.4: a target is a valid id that the separator-normalized SID is a prefix or
    a suffix of, or that is a prefix or a suffix of it. One target makes SID an alias
    candidate. Two or more targets make it ambiguous: it is never aliased.
    """
    canon = sid.strip().lower().replace("-", "_").replace(" ", "_")
    if not canon:
        return []
    return sorted(
        v
        for v in _registry_section_ids(registry)
        if v.startswith(canon)
        or v.endswith(canon)
        or canon.startswith(v)
        or canon.endswith(v)
    )


def audit_section_ids(refs: list[dict], registry: dict) -> dict:
    """Audit all coverage section_ids against the registry vocabulary.

    AC-1.4: returns counts by status, the set of unknown ids (with frequency),
    and the alias→canonical map actually applied. Used both to flag drift and
    to normalize ids before the frequency heatmap is computed. AC-983.4: the
    ``targets`` map holds the drift_targets of each unknown id.
    """
    counts: Counter = Counter()
    unknown: Counter = Counter()
    normalized: dict[str, str] = {}
    for r in refs:
        for s in r.get("sections") or []:
            sid = s.get("id")
            if sid is None:
                continue
            norm, status = normalize_section_id(sid, registry)
            counts[status] += 1
            if status == "aliased":
                normalized[sid] = norm
            elif status == "unknown":
                unknown[sid] += 1
    return {
        "counts": dict(counts),
        "unknown": dict(unknown),
        "normalized": normalized,
        "targets": {sid: drift_targets(sid, registry) for sid in sorted(unknown)},
    }


def load_registry(path: str) -> dict:
    """Load the instruction registry from a YAML file.

    AC-3.7: Loads registry.yaml for priority/safety tags.
    Missing registry → FileNotFoundError with instructions.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Registry not found: {path}. "
            f'Create it with: python -c "... extract AGENTS.md H2 ..." '
            f"or copy from .agent/schemas/registry.yaml"
        )
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    # Normalize: if sections is a list, convert to dict keyed by section_id
    sections = data.get("sections", {})
    if isinstance(sections, list):
        data["sections"] = {s["section_id"]: s for s in sections}

    return data


# --- Core analyses --------------------------------------------------------
def frequency_heatmap(refs: list[dict]) -> dict[str, dict]:
    """Per-section citation rate, influence histogram.

    AC-3.2: Outputs a frequency heatmap (section_id × citation_count).
    """
    n = max(len(refs), 1)
    sect: dict[str, dict] = defaultdict(
        lambda: {"cited": 0, "infl_sum": 0, "infl_dist": Counter(), "observed": 0}
    )
    for r in refs:
        # EI3 sample = # of *sessions* that listed the section. Dedupe section ids
        # within a single reflection (a reflection may list the same id twice, or
        # alias-normalization may merge two raw ids to one canonical id) so a
        # duplicate row cannot inflate the statistical-power floor.
        seen_ids: set[str] = set()
        for s in r.get("sections") or []:
            sid = s["id"]
            row = sect[sid]
            if sid not in seen_ids:
                row["observed"] += 1
                seen_ids.add(sid)
            row["cited"] += 1 if s.get("cited") else 0
            row["infl_sum"] += int(s.get("influence", 0))
            row["infl_dist"][int(s.get("influence", 0))] += 1
    return {
        sid: {
            "cite_rate": v["cited"] / n,
            "citation_count": v["cited"],
            "avg_influence": v["infl_sum"] / n,
            "influence_distribution": dict(v["infl_dist"]),
            "n_sessions": n,
            "observed": v["observed"],
        }
        for sid, v in sect.items()
    }


def decay_curves(refs: list[dict]) -> dict[str, dict]:
    """Compare recent (last 7d) vs baseline (last 30d) citation rates."""
    now = datetime.now()
    recent_cut = now - timedelta(days=RECENT_DAYS)
    baseline_cut = now - timedelta(days=DECAY_WINDOW_DAYS)
    recent: dict[str, list[int]] = defaultdict(list)
    baseline: dict[str, list[int]] = defaultdict(list)

    for r in refs:
        ts = r.get("_mtime", now)
        if ts < baseline_cut:
            continue
        bucket = recent if ts >= recent_cut else baseline
        for s in r.get("sections") or []:
            bucket[s["id"]].append(1 if s.get("cited") else 0)

    out: dict[str, dict] = {}
    for sid in set(list(recent) + list(baseline)):
        b = sum(baseline[sid]) / max(len(baseline[sid]), 1)
        r = sum(recent[sid]) / max(len(recent[sid]), 1)
        ratio = (r / b) if b > 0 else None
        out[sid] = {
            "baseline": b,
            "recent": r,
            "ratio": ratio,
            "decaying": (
                b > 0.10 and ratio is not None and ratio < DECAY_RATIO_THRESHOLD
            ),
        }
    return out


def silent_guards(refs: list[dict]) -> dict[str, dict]:
    """Sections with influence>=1 but cited=False — present but not quoted.

    AC-3.3: Identifies silent guards.
    """
    n_total: dict[str, int] = defaultdict(int)
    n_silent: dict[str, int] = defaultdict(int)

    for r in refs:
        for s in r.get("sections") or []:
            n_total[s["id"]] += 1
            if (not s.get("cited")) and int(
                s.get("influence", 0)
            ) >= SILENT_GUARD_MIN_INFLUENCE:
                n_silent[s["id"]] += 1

    return {
        sid: {
            "silent_rate": n_silent[sid] / n_total[sid],
            "silent_count": n_silent[sid],
            "n": n_total[sid],
        }
        for sid in n_total
    }


# AC-2.1: controlled finding-category vocabulary. Free-text categories from
# review handoffs are normalized into these buckets (unknown → `other`) so the
# aggregator can produce a stable category-frequency table across sessions.
FINDING_CATEGORIES = [
    "claim_to_state_drift",
    "count_reconciliation",
    "weak_test",
    "boundary_validation",
    "stale_reference",
    "fix_generalization_miss",
    "effort_mismatch",
    "source_label_missing",
    "self_review_violation",
    "placeholder_or_deferral",
    "scope_creep",
    "back_compat_break",
    "provenance_error",
    "overthinking",
    "contract_drift",
    "other",
]
FINDING_CATEGORY_SET = set(FINDING_CATEGORIES)

FINDING_CATEGORY_ALIASES = {
    "claim_drift": "claim_to_state_drift",
    "evidence_drift": "claim_to_state_drift",
    "evidence_quality": "claim_to_state_drift",
    "claim_to_state": "claim_to_state_drift",
    "count_mismatch": "count_reconciliation",
    "stale_count": "count_reconciliation",
    "stale_counts": "count_reconciliation",
    "stale_ref": "stale_reference",
    "stale_refs": "stale_reference",
    "fix_general_miss": "fix_generalization_miss",
    "fix_generalisation_miss": "fix_generalization_miss",
    "weak_assertion": "weak_test",
    "test_gap": "weak_test",
    "boundary": "boundary_validation",
    "input_validation": "boundary_validation",
    "effort": "effort_mismatch",
    "over_effort": "effort_mismatch",
    "missing_source_label": "source_label_missing",
    "self_review": "self_review_violation",
    "placeholder": "placeholder_or_deferral",
    "deferral": "placeholder_or_deferral",
    "todo": "placeholder_or_deferral",
    "scope": "scope_creep",
    "back_compat": "back_compat_break",
    "backcompat": "back_compat_break",
    "provenance": "provenance_error",
    "over_reasoning": "overthinking",
    "overthink": "overthinking",
    "contract": "contract_drift",
}


def normalize_finding_category(cat: str) -> str:
    """Map a free-text finding category to the controlled vocabulary (AC-2.1).

    Normalizes case/separators, resolves known aliases, and buckets anything
    unrecognized into ``other`` (never dropped).
    """
    c = str(cat).strip().lower().replace("-", "_").replace(" ", "_")
    if c in FINDING_CATEGORY_SET:
        return c
    if c in FINDING_CATEGORY_ALIASES:
        return FINDING_CATEGORY_ALIASES[c]
    return "other"


def finding_category_tally(refs: list[dict]) -> dict[str, int]:
    """Tally finding categories across all sessions (AC-2.1).

    Current home (2026-07-21+): ``review_churn.finding_categories`` — a
    category→count map. Legacy home (pre token/model-tracking retirement):
    ``dispatch_log.models_used[].finding_categories``. Both are read so the
    historical corpus keeps contributing. Keys are normalized into the
    controlled vocabulary and counts summed. Returns ``{category: count}``.
    """

    def _add(tally: Counter, fc: object) -> None:
        if not isinstance(fc, dict):
            return
        for cat, cnt in fc.items():
            n = cnt if isinstance(cnt, (int, float)) else 0
            tally[normalize_finding_category(cat)] += int(n)

    tally: Counter = Counter()
    for r in refs:
        _add(tally, (r.get("review_churn") or {}).get("finding_categories"))
        dl = r.get("dispatch_log") or {}  # legacy reflections only
        for m in dl.get("models_used") or []:
            _add(tally, m.get("finding_categories"))
    return dict(tally)


def churn_report(refs: list[dict]) -> dict:
    """Aggregate review-round churn across sessions (AC-2.2).

    Reads the optional ``review_churn`` block — ``rounds_to_approval`` (plan /
    execution), ``findings_per_round``, ``churned_findings`` — and produces a
    per-session table plus totals/averages. Sessions without the block are
    skipped (back-compat: the field is optional).
    """
    rows: list[dict] = []
    plan_rounds: list[int] = []
    exec_rounds: list[int] = []
    total_churned = 0
    for r in refs:
        rc = r.get("review_churn") or {}
        if not rc:
            continue
        rounds = rc.get("rounds_to_approval") or {}
        plan = rounds.get("plan")
        exe = rounds.get("execution")
        churned = rc.get("churned_findings", 0) or 0
        churned = int(churned) if isinstance(churned, (int, float)) else 0
        total_churned += churned
        if isinstance(plan, int):
            plan_rounds.append(plan)
        if isinstance(exe, int):
            exec_rounds.append(exe)
        rows.append(
            {
                "session": (r.get("session") or {}).get("id", r.get("_path", "?")),
                "plan_rounds": plan,
                "exec_rounds": exe,
                "churned_findings": churned,
            }
        )
    return {
        "sessions": rows,
        "n_with_churn_data": len(rows),
        "total_churned_findings": total_churned,
        "avg_plan_rounds": (sum(plan_rounds) / len(plan_rounds))
        if plan_rounds
        else None,
        "avg_exec_rounds": (sum(exec_rounds) / len(exec_rounds))
        if exec_rounds
        else None,
    }


def effort_report(refs: list[dict]) -> dict:
    """Aggregate effort-appropriateness, work-class, and delegation signal (AC-2.3).

    Reads per-model ``effort_appropriate`` (``{over,right,under}``) from
    ``dispatch_log``, per-MEU ``meu_work_classes`` (mechanical / correctness /
    mixed), and ``pre_catchable_findings``. Mechanical work classes are surfaced
    as delegation candidates (cheaper-model / Sonnet routing). Missing fields are
    tolerated (optional).
    """
    effort_appropriateness: Counter = Counter()
    work_class: Counter = Counter()
    pre_catchable = 0
    for r in refs:
        dl = r.get("dispatch_log") or {}  # legacy reflections only
        for m in dl.get("models_used") or []:
            ea = m.get("effort_appropriate")
            if isinstance(ea, dict):
                for k, v in ea.items():
                    if k in ("over", "right", "under") and isinstance(v, (int, float)):
                        effort_appropriateness[k] += int(v)
            elif isinstance(ea, str) and ea in ("over", "right", "under"):
                effort_appropriateness[ea] += 1
        pcf = dl.get("pre_catchable_findings", 0) or 0
        if isinstance(pcf, (int, float)):
            pre_catchable += int(pcf)
        for wc in r.get("meu_work_classes") or []:
            if wc in ("mechanical", "correctness", "mixed"):
                work_class[wc] += 1
    return {
        "effort_appropriateness": dict(effort_appropriateness),
        "work_class": dict(work_class),
        "pre_catchable_findings": pre_catchable,
        "delegation_candidates": work_class.get("mechanical", 0),
    }


# AC-983.3: the RULE-n blocks of the "## Next Session Design Rules" section. A v3
# block holds RULE_FIELDS after its RULE-n line; a v2 block has no DESTINATION line.
RULES_HEADING = "## Next Session Design Rules"
RULE_FIELDS = ("SOURCE", "EXAMPLE", "DESTINATION", "SUPERSEDES")
_RULE_FENCE_RE = re.compile(r"^```[^\n]*\n(?P<body>.*?)^```", re.MULTILINE | re.DOTALL)
_RULE_HEAD_RE = re.compile(r"^(RULE-\d+):")
_FRONTMATTER_RE = re.compile(r"\A---\n(?P<body>.*?)\n---\n", re.DOTALL)


def _frontmatter(text: str) -> dict[str, str]:
    """The ``key: value`` lines of the leading ``---`` block, with quotes removed."""
    m = _FRONTMATTER_RE.match(text.replace("\r\n", "\n"))
    out: dict[str, str] = {}
    if m is None:
        return out
    for line in m.group("body").splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and not key.startswith(" "):
            out[key.strip()] = value.strip().strip("\"'")
    return out


def reflection_rules(text: str, name: str) -> list[dict]:
    """The RULE-n blocks of one reflection text, each as ``{id, version, fields}``.

    ``id`` is ``<NAME>#RULE-<n>``. ``version`` is ``3.0`` when the frontmatter
    ``template_version`` is ``3.0``, else ``2.0``. ``fields`` holds the RULE_FIELDS
    lines of a v3 block; a v2 block has none.
    """
    text = text.replace("\r\n", "\n")
    version = "3.0" if _frontmatter(text).get("template_version") == "3.0" else "2.0"
    lines = text.split("\n")
    try:
        start = lines.index(RULES_HEADING) + 1
    except ValueError:
        return []
    section: list[str] = []
    in_fence = False
    for line in lines[start:]:
        if line.startswith("```"):
            in_fence = not in_fence
        elif not in_fence and line.startswith("## "):
            break
        section.append(line)
    rules: list[dict] = []
    for fence in _RULE_FENCE_RE.finditer("\n".join(section) + "\n"):
        body = fence.group("body").splitlines()
        head = _RULE_HEAD_RE.match(body[0]) if body else None
        if head is None:
            continue
        fields: dict[str, str] = {}
        if version == "3.0":
            for line in body[1:]:
                key, sep, value = line.partition(":")
                if sep and key.strip() in RULE_FIELDS:
                    fields[key.strip()] = value.strip()
        rules.append(
            {"id": f"{name}#{head.group(1)}", "version": version, "fields": fields}
        )
    return rules


def _supersedes_chains(edges: dict[str, str]) -> list[list[str]]:
    """Follow each NEW → OLD edge from the rules that no other rule supersedes.

    A chain stops at a rule with no edge or at a rule already in the chain (a cycle).
    Edges that no head reaches (a pure cycle) start their own chain, in sorted order.
    """
    olds = set(edges.values())
    starts = [n for n in sorted(edges) if n not in olds]
    visited: set[str] = set()
    chains: list[list[str]] = []
    for start in starts + sorted(edges):
        if start in visited:
            continue
        chain = [start]
        visited.add(start)
        cur = start
        while cur in edges and edges[cur] not in chain:
            cur = edges[cur]
            chain.append(cur)
            visited.add(cur)
        chains.append(chain)
    return chains


def rule_lessons(paths: list[str]) -> dict:
    """AC-983.3: count the RULE-n blocks of the reflections at PATHS by destination.

    Returns ``rules`` (the count), ``by_destination`` (v3 rules with a destination
    other than ``none``), ``none`` (v3 rules with ``DESTINATION: none``),
    ``no_destination`` (v2 rules and v3 rules with no DESTINATION line),
    ``no_destination_v3`` (only the v3 part of it), ``supersedes`` (the chains of
    ``SUPERSEDES`` links, newest rule first) and ``unread`` (paths that failed to read).
    """
    count = 0
    by_destination: Counter = Counter()
    none: list[str] = []
    no_destination: list[str] = []
    no_destination_v3: list[str] = []
    unread: list[str] = []
    edges: dict[str, str] = {}
    for p in sorted(paths):
        try:
            text = Path(p).read_text(encoding="utf-8")
        except OSError:
            unread.append(p)
            continue
        for rule in reflection_rules(text, os.path.basename(p)):
            count += 1
            destination = rule["fields"].get("DESTINATION", "")
            if not destination:
                no_destination.append(rule["id"])
                if rule["version"] == "3.0":
                    no_destination_v3.append(rule["id"])
            elif destination == "none":
                none.append(rule["id"])
            else:
                by_destination[destination] += 1
            supersedes = rule["fields"].get("SUPERSEDES", "none")
            if supersedes and supersedes != "none":
                edges[rule["id"]] = supersedes
    return {
        "rules": count,
        "by_destination": dict(sorted(by_destination.items())),
        "none": none,
        "no_destination": no_destination,
        "no_destination_v3": no_destination_v3,
        "supersedes": _supersedes_chains(edges),
        "unread": unread,
    }


def _render_lessons(lessons: dict) -> list[str]:
    """The markdown lines of the Lessons section (AC-983.3)."""
    lines = [
        "",
        "## Lessons (RULE-n blocks, AC-983.3)",
        f"- Rules read: {lessons['rules']}",
        "",
        "| Destination | Rules |",
        "|---|---:|",
    ]
    for destination, n in lessons["by_destination"].items():
        lines.append(f"| `{destination}` | {n} |")
    lines.append(f"- Destination `none`: {len(lessons['none'])}")
    lines += [f"  - `{rule}`" for rule in lessons["none"]]
    lines.append(
        f"- No destination: {len(lessons['no_destination'])} "
        f"(v2 blocks, and {len(lessons['no_destination_v3'])} v3 block(s) listed here)"
    )
    lines += [f"  - `{rule}`" for rule in lessons["no_destination_v3"]]
    lines.append(f"- SUPERSEDES chains: {len(lessons['supersedes'])}")
    for chain in lessons["supersedes"]:
        lines.append("  - " + " supersedes ".join(f"`{rule}`" for rule in chain))
    for p in lessons.get("unread") or []:
        lines.append(f"- **unread** `{os.path.basename(p)}`")
    return lines


def conflict_signal(refs: list[dict]) -> Counter:
    """Aggregate conflict reports across all sessions."""
    c: Counter = Counter()
    for r in refs:
        for pair in r.get("conflicts") or []:
            c[pair] += 1
    return c


def pruning_candidates(
    freq: dict[str, dict],
    decay: dict[str, dict],
    silent: dict[str, dict],
    registry: dict,
    min_section_sample: int = MIN_SECTION_SAMPLE,
) -> list[dict]:
    """Combine signals into actionable candidates with safety gates.

    AC-3.4: P0 sections → KEEP_ALWAYS (never auto-pruned).
    AC-3.5: Low-frequency non-P0 → PRUNING_CANDIDATE.
    AC-3.6: Low-frequency but high-influence → RAREBUT_DECISIVE.
    EI3: a section observed in fewer than ``min_section_sample`` sessions is too
    thin for a prune/relocate verdict → labeled INSUFFICIENT_DATA. KEEP_ALWAYS
    (P0 safety) and INVESTIGATE_DECAY are NOT sample-gated.
    """
    sect_meta = registry.get("sections", {})
    out: list[dict] = []

    for sid, f in freq.items():
        meta = sect_meta.get(sid, {})
        priority = meta.get("priority", "P2")
        is_safety = (priority == "P0") or meta.get("safety", False)

        low_freq = f["cite_rate"] < LOW_FREQ_THRESHOLD
        low_infl = f["avg_influence"] < 0.5
        decaying = decay.get(sid, {}).get("decaying", False)
        silent_rate = silent.get(sid, {}).get("silent_rate", 0.0)
        is_silent = silent_rate > 0.20
        # Per-section observation count (# sessions that listed the section).
        # Primary source is the heatmap's `observed`; fall back to the silent
        # guard's `n` (same quantity) for callers that pass only `silent`.
        sample = f.get("observed")
        if sample is None:
            sample = silent.get(sid, {}).get("n", 0)
        insufficient = sample < min_section_sample

        # SAFETY GATE: never auto-prune P0/safety rules (unaffected by floor)
        if is_safety and P0_NEVER_PRUNE:
            if low_freq and not is_silent:
                out.append(
                    {
                        "id": sid,
                        "priority": priority,
                        "action": "KEEP_ALWAYS",
                        "rationale": (
                            "P0/safety rule with low cite rate; "
                            "run counterfactual ablation before any change."
                        ),
                        "metrics": f,
                        "decay": decay.get(sid),
                        "silent": silent.get(sid),
                    }
                )
            continue

        if is_silent:
            out.append(
                {
                    "id": sid,
                    "priority": priority,
                    "action": "KEEP_AS_SILENT_GUARD",
                    "rationale": (
                        f"Silent guard rate {silent_rate:.0%}; "
                        "shapes output without citation. Keep."
                    ),
                    "metrics": f,
                }
            )
        elif decaying:
            # Decay is a signal to investigate, not a prune verdict → not gated.
            out.append(
                {
                    "id": sid,
                    "priority": priority,
                    "action": "INVESTIGATE_DECAY",
                    "rationale": "Citation rate dropped >75% in last 7d.",
                    "metrics": f,
                    "decay": decay.get(sid),
                }
            )
        elif low_freq and insufficient:
            # EI3: would be a prune/relocate verdict, but the sample is too thin.
            out.append(
                {
                    "id": sid,
                    "priority": priority,
                    "action": "INSUFFICIENT_DATA",
                    "rationale": (
                        f"Observed in {sample} session(s) (< floor "
                        f"{min_section_sample}); too thin to prune/relocate."
                    ),
                    "metrics": f,
                }
            )
        elif low_freq and low_infl:
            out.append(
                {
                    "id": sid,
                    "priority": priority,
                    "action": "PRUNING_CANDIDATE",
                    "rationale": "Low cite rate + low influence + not decaying.",
                    "metrics": f,
                }
            )
        elif low_freq and not low_infl:
            out.append(
                {
                    "id": sid,
                    "priority": priority,
                    "action": "RAREBUT_DECISIVE",
                    "rationale": (
                        "Rarely cited but high influence when used. "
                        "Move to on-demand workflow file."
                    ),
                    "metrics": f,
                }
            )

    return out


def render_report(
    refs: list[dict],
    freq: dict[str, dict],
    decay: dict[str, dict],
    silent: dict[str, dict],
    conflicts: Counter,
    candidates: list[dict],
    corpus: dict | None = None,
    id_audit: dict | None = None,
    finding_categories: dict | None = None,
    churn: dict | None = None,
    effort: dict | None = None,
    min_section_sample: int = MIN_SECTION_SAMPLE,
    lessons: dict | None = None,
) -> str:
    """Render a human-readable markdown coverage report.

    A ``files`` list in CORPUS adds the ``Files read`` list that CADENCE reads back
    (MEU-983). LESSONS adds the Lessons section (AC-983.3).
    """
    lines = [
        "# Instruction Coverage Report",
        f"_Generated {datetime.now().isoformat(timespec='seconds')} "
        f"from {len(refs)} sessions_\n",
    ]
    if corpus is not None:
        lines += [
            "## Corpus",
            f"- Discovered: {corpus.get('discovered', len(refs))}",
            f"- Parsed: {corpus.get('parsed', len(refs))}",
            f"- Skipped: {corpus.get('skipped', 0)}",
        ]
        for code, cnt in (corpus.get("skip_reasons") or {}).items():
            lines.append(f"  - skip `{code}`: {cnt}")
        if corpus.get("files") is not None:
            lines.append(f"- Files read: {len(corpus['files'])}")
            lines += [f"  - `{name}`" for name in corpus["files"]]
        lines.append("")
    lines += [
        "## Top sections by citation rate",
        "| Section | Cite rate | Avg influence | Silent rate |",
        "|---|---:|---:|---:|",
    ]
    for sid in sorted(freq, key=lambda s: -freq[s]["cite_rate"])[:20]:
        f = freq[sid]
        sr = silent.get(sid, {}).get("silent_rate", 0.0)
        lines.append(
            f"| `{sid}` | {f['cite_rate']:.1%} | {f['avg_influence']:.2f} | {sr:.1%} |"
        )
    if id_audit is not None and (id_audit.get("unknown") or id_audit.get("normalized")):
        lines += ["", "## Section-id vocabulary (AC-1.4)"]
        if id_audit.get("normalized"):
            for alias, canon in id_audit["normalized"].items():
                lines.append(f"- normalized `{alias}` → `{canon}`")
        if id_audit.get("unknown"):
            targets = id_audit.get("targets") or {}
            for sid, cnt in sorted(id_audit["unknown"].items(), key=lambda kv: -kv[1]):
                hint = ""
                found = targets.get(sid) or []
                if len(found) == 1:
                    hint = f"; alias candidate `{found[0]}`"
                elif len(found) > 1:
                    hint = "; ambiguous: " + ", ".join(f"`{t}`" for t in found)
                lines.append(f"- **unknown** `{sid}` × {cnt} (not in registry{hint})")
    n_insufficient = sum(1 for c in candidates if c["action"] == "INSUFFICIENT_DATA")
    lines += [
        "",
        "## Pruning candidates (with safety gates)",
        f"_Statistical-power floor (EI3): MIN_SECTION_SAMPLE = {min_section_sample} "
        f"sessions; {n_insufficient} section(s) suppressed as INSUFFICIENT_DATA._",
    ]
    for c in candidates:
        lines.append(
            f"- **{c['action']}** `{c['id']}` ({c['priority']}): {c['rationale']}"
        )
    if conflicts:
        lines += ["", "## Reported conflicts (top 10)"]
        for pair, n in conflicts.most_common(10):
            lines.append(f"- `{pair}` × {n}")

    if finding_categories:
        lines += [
            "",
            "## Finding categories (AC-2.1)",
            "| Category | Count |",
            "|---|---:|",
        ]
        for cat, n in sorted(finding_categories.items(), key=lambda kv: -kv[1]):
            lines.append(f"| `{cat}` | {n} |")

    if churn and churn.get("n_with_churn_data"):
        lines += [
            "",
            "## Review-round churn (AC-2.2)",
            f"- Sessions with churn data: {churn['n_with_churn_data']}",
            f"- Total churned findings: {churn.get('total_churned_findings', 0)}",
            f"- Avg plan rounds: {churn.get('avg_plan_rounds')}",
            f"- Avg exec rounds: {churn.get('avg_exec_rounds')}",
            "",
            "| Session | Plan rounds | Exec rounds | Churned |",
            "|---|---:|---:|---:|",
        ]
        for row in churn.get("sessions", []):
            lines.append(
                f"| `{row['session']}` | {row.get('plan_rounds')} | "
                f"{row.get('exec_rounds')} | {row.get('churned_findings')} |"
            )

    if effort and (effort.get("effort_appropriateness") or effort.get("work_class")):
        lines += [
            "",
            "## Effort appropriateness & delegation (AC-2.3)",
            f"- Effort appropriateness: {effort.get('effort_appropriateness')}",
            f"- Work class: {effort.get('work_class')}",
            f"- Pre-catchable findings: {effort.get('pre_catchable_findings', 0)}",
            f"- Delegation candidates (mechanical): "
            f"{effort.get('delegation_candidates', 0)}",
        ]

    if lessons is not None:
        lines += _render_lessons(lessons)

    return "\n".join(lines)


def run_analysis(
    reflections_dir: str,
    registry_path: str,
    output_dir: str | None = None,
    min_section_sample: int = MIN_SECTION_SAMPLE,
) -> dict | None:
    """Run the full analysis pipeline and return results.

    AC-3.8: Outputs JSON report to stdout or configurable output file.
    """
    refs, skips = load_reflections_with_report(reflections_dir)
    discovered = len(refs) + len(skips)
    md_paths = sorted(
        p
        for p in [r.get("_path") for r in refs] + [s.get("path") for s in skips]
        if isinstance(p, str) and p.endswith("-reflection.md")
    )
    corpus_files = sorted(os.path.basename(p) for p in md_paths)
    skip_reasons = Counter(s.get("reason_code", "unknown") for s in skips)
    print(
        f"[corpus] discovered={discovered} parsed={len(refs)} skipped={len(skips)}",
        file=sys.stderr,
    )
    for code, cnt in skip_reasons.most_common():
        print(f"[skip:{code}] {cnt}", file=sys.stderr)
    if not refs:
        print("no reflections found", file=sys.stderr)
        return None

    registry = load_registry(registry_path)

    # AC-1.4: audit section_id vocabulary, then normalize recognized aliases
    # in-place so they bucket with their canonical id in the heatmap.
    id_audit = audit_section_ids(refs, registry)
    for r in refs:
        for s in r.get("sections") or []:
            sid = s.get("id")
            if sid is None:
                continue
            norm, status = normalize_section_id(sid, registry)
            if status == "aliased":
                s["id"] = norm
    if id_audit["unknown"]:
        print(
            f"[section_ids] {len(id_audit['unknown'])} unknown id(s): "
            f"{sorted(id_audit['unknown'])}",
            file=sys.stderr,
        )

    freq = frequency_heatmap(refs)
    decay_data = decay_curves(refs)
    silent = silent_guards(refs)
    conflicts = conflict_signal(refs)
    cands = pruning_candidates(
        freq, decay_data, silent, registry, min_section_sample=min_section_sample
    )

    # WS2 structured signals
    finding_categories = finding_category_tally(refs)
    churn = churn_report(refs)
    effort = effort_report(refs)
    lessons = rule_lessons(md_paths)

    result = {
        "frequency": freq,
        "decay": decay_data,
        "silent_guards": silent,
        "conflicts": dict(conflicts),
        "candidates": cands,
        "n_sessions": len(refs),
        "n_discovered": discovered,
        "n_parsed": len(refs),
        "n_skipped": len(skips),
        "skip_reasons": dict(skip_reasons),
        "skips": skips,
        "section_id_audit": id_audit,
        "finding_categories": finding_categories,
        "churn": churn,
        "effort": effort,
        "lessons": lessons,
        "corpus_files": corpus_files,
        "min_section_sample": min_section_sample,
    }

    if output_dir:
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        (out_path / f"coverage_{stamp}.md").write_text(
            render_report(
                refs,
                freq,
                decay_data,
                silent,
                conflicts,
                cands,
                corpus={
                    "discovered": discovered,
                    "parsed": len(refs),
                    "skipped": len(skips),
                    "skip_reasons": dict(skip_reasons),
                    "files": corpus_files,
                },
                id_audit=id_audit,
                finding_categories=finding_categories,
                churn=churn,
                effort=effort,
                min_section_sample=min_section_sample,
                lessons=lessons,
            ),
            encoding="utf-8",
        )
        (out_path / f"coverage_{stamp}.json").write_text(
            json.dumps(result, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"[ok] wrote {out_path}/coverage_{stamp}.{{md,json}}")
        result["report_md"] = str(out_path / f"coverage_{stamp}.md")

    return result


# --- CADENCE (MEU-983) ----------------------------------------------------
_REPORT_STAMP_RE = re.compile(r"^coverage_(\d{8})_\d{6}\.md$")
_DATE_PREFIX_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_LISTED_FILE_RE = re.compile(r"^\s+- `([^`]+-reflection\.md)`$")


def newest_report(output_dir: str) -> Path | None:
    """The newest ``coverage_*.md`` in OUTPUT_DIR, or None (no folder, no report)."""
    out = Path(output_dir)
    if not out.is_dir():
        return None
    found = sorted(out.glob("coverage_*.md"))
    return found[-1] if found else None


def report_corpus(report: Path) -> list[str] | None:
    """The ``Files read`` list of the ``## Corpus`` section of REPORT.

    Returns None when the report has no such list (a report older than MEU-983).
    """
    lines = report.read_text(encoding="utf-8").splitlines()
    try:
        start = lines.index("## Corpus") + 1
    except ValueError:
        return None
    names: list[str] = []
    listed = False
    for line in lines[start:]:
        if line.startswith("## "):
            break
        if line.startswith("- Files read:"):
            listed = True
            continue
        m = _LISTED_FILE_RE.match(line)
        if listed and m:
            names.append(m.group(1))
    return names if listed else None


def _reflection_date(path: Path) -> str | None:
    """The ``YYYYMMDD`` date of a reflection: the frontmatter ``date``, else the name."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    for source in (_frontmatter(text).get("date", ""), path.name):
        m = _DATE_PREFIX_RE.match(source)
        if m:
            return "".join(m.groups())
    return None


def new_reflections(input_dir: str, output_dir: str) -> list[str]:
    """The ``*-reflection.md`` names in INPUT_DIR that the newest report did not read.

    With a ``Files read`` list, a file is new when the list does not name it. A report
    with no list falls back to the date: a file is new when its date is on or after
    the ``YYYYMMDD`` of the report name, or when it has no date. With no report, or a
    report name with no date, every file is new.
    """
    names = sorted(p.name for p in Path(input_dir).glob("*-reflection.md"))
    report = newest_report(output_dir)
    if report is None:
        return names
    listed = report_corpus(report)
    if listed is not None:
        seen = set(listed)
        return [n for n in names if n not in seen]
    stamp = _REPORT_STAMP_RE.match(report.name)
    if stamp is None:
        return names
    since = stamp.group(1)
    out: list[str] = []
    for n in names:
        day = _reflection_date(Path(input_dir) / n)
        if day is None or day >= since:
            out.append(n)
    return out


def surfaced_recommendations(result: dict) -> list[tuple[str, str]]:
    """The ``(recommendation, section)`` pairs that a CADENCE run logs as deferred.

    These are the candidates with an action in SURFACED_ACTIONS, and one
    ``DELEGATION_CANDIDATE`` pair when the effort report counts delegation candidates.
    INSUFFICIENT_DATA stays in the report only.
    """
    rows = [
        (c["action"], c["id"])
        for c in result.get("candidates") or []
        if c.get("action") in SURFACED_ACTIONS
    ]
    if (result.get("effort") or {}).get("delegation_candidates", 0) > 0:
        rows.append(("DELEGATION_CANDIDATE", "work_class:mechanical"))
    return rows


def _action_log_module():
    """Load the sibling ``append_action_log.py`` (one owner of the log row format)."""
    import importlib.util

    path = Path(__file__).with_name("append_action_log.py")
    spec = importlib.util.spec_from_file_location("append_action_log", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cadence(
    input_dir: str,
    registry_path: str,
    output_dir: str,
    action_log: str,
    min_section_sample: int = MIN_SECTION_SAMPLE,
) -> int:
    """AC-983.1 and AC-983.2: run the analysis when CADENCE_MIN new reflections exist.

    Below CADENCE_MIN, print ``cadence_not_due new=<n>``, write nothing and return 0.
    Otherwise write the report pair, append one ``deferred`` row per surfaced
    recommendation to ACTION_LOG (the notes name the ``REFLECTION-ROLLUP-<YYYYMMDD>``
    KI) and print ``cadence_report <md> new=<n> recommendations=<k>``. Above
    CADENCE_CAP, also print ``cadence_overdue``. A failure prints ``cadence_fail:<why>``
    and returns 1.
    """
    n = len(new_reflections(input_dir, output_dir))
    if n < CADENCE_MIN:
        print(f"cadence_not_due new={n}")
        return 0
    try:
        result = run_analysis(
            input_dir, registry_path, output_dir, min_section_sample=min_section_sample
        )
    except OSError as exc:
        print(f"cadence_fail:write {exc}")
        return 1
    if result is None or not result.get("report_md"):
        print("cadence_fail:no_parsed_reflections")
        return 1
    md = Path(result["report_md"])
    rows = surfaced_recommendations(result)
    rollup = ROLLUP_KI_PREFIX + datetime.now().strftime("%Y%m%d")
    try:
        module = _action_log_module()
        unknown = [a for a, _ in rows if a not in module.RECOMMENDATIONS]
        if unknown:
            raise ValueError(f"unknown recommendation(s) {sorted(set(unknown))}")
        for action, section in rows:
            module.append_row(
                date=datetime.now().strftime("%Y-%m-%d"),
                report=md.name,
                recommendation=action,
                section=section,
                disposition="deferred",
                link_notes=f"{rollup}: surfaced by the cadence run",
                path=action_log,
                registry=registry_path,
            )
    except (ImportError, OSError, ValueError) as exc:
        print(f"cadence_fail:action_log {exc}")
        return 1
    print(f"cadence_report {md.as_posix()} new={n} recommendations={len(rows)}")
    if n > CADENCE_CAP:
        print(f"cadence_overdue new={n} cap={CADENCE_CAP}")
    return 0


# --- CLI ------------------------------------------------------------------
def _positive_int(value: str) -> int:
    """argparse type: a strictly positive integer (≥ 1). No silent clamping."""
    try:
        ivalue = int(value)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(f"expected an integer, got {value!r}")
    if ivalue < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {ivalue}")
    return ivalue


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Instruction Coverage Analysis aggregator",
        epilog="Safety: P0/safety sections are never auto-pruned.",
    )
    parser.add_argument(
        "--input",
        required=True,
        help=(
            "Directory of reflections: *-reflection.md (embedded schema: v1 "
            "coverage block) and/or *.yaml files"
        ),
    )
    parser.add_argument(
        "--registry",
        required=True,
        help="Path to registry.yaml",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Output directory for reports",
    )
    parser.add_argument(
        "--json-stdout",
        action="store_true",
        help="Print JSON result to stdout instead of writing files",
    )
    parser.add_argument(
        "--min-section-sample",
        type=_positive_int,
        default=MIN_SECTION_SAMPLE,
        help=(
            "EI3 statistical-power floor: sections observed in fewer than this "
            "many sessions are labeled INSUFFICIENT_DATA instead of "
            f"prune/relocate verdicts (default {MIN_SECTION_SAMPLE}, must be >= 1)"
        ),
    )

    parser.add_argument(
        "--cadence",
        action="store_true",
        help=(
            f"Run only when {CADENCE_MIN} or more reflections are new since the "
            "newest report; log the surfaced recommendations (needs --action-log)"
        ),
    )
    parser.add_argument(
        "--action-log",
        default=None,
        help="The action log that --cadence appends its deferred rows to",
    )

    args = parser.parse_args(argv)
    if args.cadence and args.action_log is None:
        parser.error("--cadence needs --action-log")
    if args.action_log is not None and not args.cadence:
        parser.error("--action-log is used only with --cadence")
    if args.cadence and args.json_stdout:
        parser.error("--cadence writes report files; do not use --json-stdout")
    if args.cadence:
        return run_cadence(
            args.input,
            args.registry,
            args.output,
            args.action_log,
            min_section_sample=args.min_section_sample,
        )
    result = run_analysis(
        args.input,
        args.registry,
        args.output if not args.json_stdout else None,
        min_section_sample=args.min_section_sample,
    )

    if result is None:
        return 1

    if args.json_stdout:
        print(json.dumps(result, indent=2, default=str))

    return 0


if __name__ == "__main__":
    sys.exit(main())
