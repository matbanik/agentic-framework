---
date: "{YYYY-MM-DD}"
project: "{project-slug}"
meu: "{MEU-ID}"
status: "draft"
action_required: "VALIDATE_AND_APPROVE"
template_version: "2.2"
verbosity: "standard"
plan_source: "docs/execution/plans/{YYYY-MM-DD}-{project-slug}/implementation-plan.md"
build_plan_section: "bp{NN}s{X.Y}"
agent: "{agent-name}"
reviewer: "{reviewer-name}"
predecessor: "{previous-handoff-filename or none}"
---

# Handoff: {YYYY-MM-DD}-{project-slug}-handoff

> **Status**: `draft` | `in_progress` | `complete` | `blocked`
> **Action Required**: `VALIDATE_AND_APPROVE` | `REVIEW_CORRECTIONS` | `EXECUTE`

---

## Scope

**MEU**: {MEU-ID} — {brief description}
**Build Plan Section**: {section reference}
**Predecessor**: {link to previous handoff or "none"}

---

## Acceptance Criteria

> **AC-table integrity (control C4).** Every AC-ID in the plan's AC table MUST appear here with a status — silently dropping an AC is a blocker, not a deferral. If an AC is not done, list it with a non-✅ status (and a row in Deferred Items naming the MEU it moved to). `Type` mirrors the plan: an `integration` AC's `Test(s)` cell must reference an integration/contract test, not a unit test (control C3).

| AC | Type | Description | Source | Test(s) | Status |
|----|------|-------------|--------|---------|--------|
| AC-1 | {unit\|integration} | {criterion} | {Spec\|Local Canon\|Research-backed\|Human-approved} | {test file:function} | ⬜ |
| AC-2 | {unit\|integration} | {criterion} | {source} | {test reference} | ⬜ |

<!-- CACHE BOUNDARY -->
<!-- Content above this line is stable across revision passes (KV cache prefix). -->
<!-- Content below this line changes between passes (evidence, results, corrections). -->

---

## Evidence

> **Test output rule**: Include only failing test names, assertion messages, and relevant stack frames. Summarize passing tests as `{N} passed`. See `.agent/docs/context-compression.md` for full rules.

### FAIL_TO_PASS

| Test | Red Output (hash/snippet) | Green Output | File:Line |
|------|--------------------------|--------------|-----------|
| {test_name} | {failure message} | {pass message} | {file:line} |

### Commands Executed

For each observation, include an `evidence.v1` JSON block from
`.agent/docs/output-evidence-policy.md` with command/procedure, cwd, scope, phase,
exit/result, tested_state and decisive pasted output. The table is a readable index,
not a substitute. Scratch paths appear only in commands. Pre-review evidence is the D6
static and targeted checks (MEU scope). The one full gate runs after approval (H1-2); its
evidence, bound to the independently obtained D6 state, goes under `post-approval (full)`.

| Command | Exit Code | Key Output |
|---------|-----------|------------|
| `{exact command}` | 0 | {relevant output} |

### Quality Gate Results

`pre-review (MEU scope)` (H1-1):

```
pyright: X errors, Y warnings
ruff: X violations
pytest: X passed, Y failed
anti-placeholder: 0 matches
```

`post-approval (full)` (H1-2, the one full gate after the review approves):

```
scope: full
<check>: pass | fail (counts)
input identity: <D6 input identity>
```

---

## Changed Files

> **Delta-only rule**: Show unified diff blocks (` ```diff `) for modifications. Do not inline full source code. See `.agent/docs/context-compression.md §Delta-Only Code Sections`.

| File | Action | Lines | Summary |
|------|--------|-------|---------|
| {path} | {new\|modified\|deleted} | {range} | {what changed} |

_For each modified file, include a fenced diff excerpt showing the key changes:_

```diff
 unchanged context line
-old_line_removed
+new_line_added
 unchanged context line
```

---

## Integration requests

_Optional. Keep this section only when the work ran as a lane (`## Lane Ownership` in `task.md`). Skip it otherwise._

A lane never edits a junction file (the `junction_files` list in `.agent/credits/worktree.json`). It lists what each junction file needs here, and the integrator applies the requests. Requests state facts and intent, never a file snapshot. Each request has an id `<lane>/<generation>/<n>`.

| Id | Request |
|----|---------|
| `<lane>/<generation>/<n>` | `meu-status <MEU-ID> -> closed reason=landed` |
| `<lane>/<generation>/<n>` | `grouping-cursor <grouping-file> -> <session-id>` |
| `<lane>/<generation>/<n>` | `ki-file <KI-ID> docs/execution/plans/<lane plan>/artifacts/ki/<KI-ID>.yaml` |
| `<lane>/<generation>/<n>` | `ki-close <KI-ID> -> fixed in the lane` |
| `<lane>/<generation>/<n>` | `metrics-row \| 2026-10-24 \| <MEU-ID> \| 1 \| 1 min \| 1 \| 0 \| 7/7 \| 100% \| 1 \| lane request example \|` |

The `docs/BUILD_PLAN.md` mark comes from the `meu-status` request: the integrator renders it, so the lane writes no separate request for it.

---

## Codex Validation Report

_Left blank for reviewer agent. Reviewer fills this section during `/validation-review`._

### Recheck Protocol

1. Read Scope + AC table
2. Verify each AC against Evidence section (file:line, not memory)
3. Independently probe the claimed behavior and compare decisive output
4. Run the targeted and MEU-scope commands independently. The full gate runs after approval.
   After H1-2, verify that the `post-approval (full)` gate matches the approved D6 state.
5. Record findings below

### Findings

| # | Severity | Finding | File:Line | Recommendation | Status |
|---|----------|---------|-----------|----------------|--------|
| 1 | {High\|Medium\|Low} | {description} | {file:line} | {fix} | {open\|fixed} |

### Verdict

`{approved | changes_required}` — {rationale}

---

## Corrections Applied ({YYYY-MM-DD})

_Repeatable section. Add one per correction round._

**Findings resolved**: {N}/{N}

| # | Finding | Fix Applied | Verification |
|---|---------|-------------|--------------|
| 1 | {finding} | {fix} | {evidence} |

---

## Deferred Items

Blocked rows require `B-<row-id>`, a labeled follow-up link, and a matching block
under this section per the output evidence policy. Paste the actual command/nonzero
exit/error for an external blocker, or link the pending human decision. For D9=no,
use a scheduled domain task in place of a MEU. Unfinished implementation is not blocked.

_Optional. Skip this section if no items are deferred._

> **No-orphan-deferral (control C2).** A deferred AC/feature is invalid unless *Deferred-to MEU* names a MEU-ID **already scheduled** in the grouping / `meu-status.yaml`. "future-MEU", "next session", "wiring session" are NOT valid targets — register the MEU first, or the item stays in scope (it is a SKIP otherwise).

| Item | Reason | Deferred-to MEU (scheduled) | Follow-up |
|------|--------|-----------------------------|-----------|
| {item} | {blocked\|out-of-scope} | {MEU-ID} | {link to tracking} |

---

## Decision Log

<!-- Each human ruling and each consequential new choice of this MEU (.agent/docs/human-decision-protocol.md §6), as ONE fenced decision_log: YAML block with the plan's entry shape, or exactly `None.` (delete the example below in that case). This comment may stay; any other prose here is refused. The closeout validator checks each entry and refuses an example left unfilled. -->

```yaml
decision_log:
  - id: D-{n}
    stage: execution
    question: "{one line}"
    resolution: autonomous | human
    class: two-way | one-way-door | product-preference | source-conflict | governance-value | externally-blocked
    chosen: "{option}"
    source_tag: Local Canon | Research-backed | Human-approved
    precedents: ["{path:line — what it decided}"]
    research: { engine: tavily | exa | native | codex-search | none, sources: ["{URL — takeaway}"] }
    reasoning: "{why this option; why the alternatives lost}"
```

---

## History

| Event | Date | Agent | Detail |
|-------|------|-------|--------|
| Created | {date} | {agent} | Initial handoff |
| Submitted for review | {date} | {agent} | Sent to {reviewer} |
| Review complete | {date} | {reviewer} | Verdict: {verdict} |
| Corrections applied | {date} | {agent} | {N} findings resolved |
