---
date: "{YYYY-MM-DD}"
project: "{project-slug}"
meus: ["{MEU-ID-1}", "{MEU-ID-2}"]
plan_source: "docs/execution/plans/{YYYY-MM-DD}-{project-slug}/implementation-plan.md"
template_version: "3.0"
---

# {YYYY-MM-DD} Meta-Reflection

> **Date**: {YYYY-MM-DD}
> **MEU(s) Completed**: {list}
> **Plan Source**: {plan path}

---

## Session Facts

<!-- FACTS_FILL writes this block from the records: task.md, the gate runs, the review
     files, the transcripts and git. Do not edit the block by hand. The end marker holds the
     SHA-256 of the block body, and the validator refuses a changed block.
     Command: tools/reflection_facts.py fill --repo . --plan {plan dir} --reflection {this file} --cutoff H2-2 --gate-root {gate-run root} --transcripts {transcript folder} --handoffs .agent/context/handoffs -->

<!-- facts:begin v1 -->

## Efficiency Metrics

| Metric | Value |
|---|---|
| Outcome | _filled by FACTS_FILL_ |
| Gate runs | _filled by FACTS_FILL_ |
| Gate failed checks | _filled by FACTS_FILL_ |
| Gate duration (s) | _filled by FACTS_FILL_ |
| Gate rerun reasons | _filled by FACTS_FILL_ |
| Review rounds | _filled by FACTS_FILL_ |
| Review findings | _filled by FACTS_FILL_ |
| Time (min) | _filled by FACTS_FILL_ |
| Rework reruns | _filled by FACTS_FILL_ |
| Total tool calls | _filled by FACTS_FILL_ |
| Compactions (auto/manual) | _filled by FACTS_FILL_ |
| Commits | _filled by FACTS_FILL_ |
| Prompt→commit time | _filled by FACTS_FILL_ |
<!-- facts:end sha256=unfilled -->

---

## Execution Trace

### Friction Log

1. **What took longer than expected?**
   _Answer here_

2. **What instructions were ambiguous?**
   _Answer here_

3. **What instructions were unnecessary?**
   _Answer here_

4. **What was missing?**
   _Answer here_

5. **What did you do that wasn't in the prompt?**
   _Answer here_

### Quality Signal Log

6. **Which tests caught real bugs?**
   _Answer here_

7. **Which tests were trivially obvious?**
   _Answer here_

8. **Did pyright/ruff catch anything meaningful?**
   _Answer here_

### Workflow Signal Log

9. **Was the FIC useful as written?**
   _Answer here_

10. **Was the handoff template right-sized?**
    _Answer here_

11. **How many tool calls did this session take?**
    _Answer here_

12. **Which rows were delegated, to which subagent (harness + model), and did any delegated result need rework?**
    <!-- Delegation via `.agent/skills/subagent-delegation/SKILL.md` ({{PROJECT_NAME}}-builder / {{PROJECT_NAME}}-verifier). -->
    _Answer here_

### Session Questions

<!-- Answer each question. The facts and the residue blocks hold the numbers, so write
     only what the script cannot know. Write "None." when a question has no case. -->

1. **Residue ledger after cleanup:** each item outside the repo, with path, owner and fate (removed / left / handed over).
   <!-- The Residue Ledger holds the items and their fates. Write the reason for each "left" item. -->
   _Answer here_

2. **Time with units, by bucket:** active, waiting on gates, waiting on review, waiting on the human, rework.
   <!-- The Time Record holds the buckets. Write what caused the rework. -->
   _Answer here_

3. **Gate record filled from `gate.json`:** runs, passes and the reason for each rerun.
   <!-- The Gate Record holds the runs and the passes. Write the reason for each rerun. -->
   _Answer here_

4. **Parallel or targeted runs:** what ran serially or in full that could have run in parallel or targeted.
   _Answer here_

5. **Per review finding:** materiality, fix cost, and whether its fix produced the next finding.
   _Answer here_

6. **Changes after approval:** what changed after the plan was approved, and why.
   _Answer here_

7. **Other lanes:** which lanes blocked this session, and which lanes this session harmed.
   _Answer here_

8. **Secrets:** did any secret reach a transcript, a receipt or a commit?
   _Answer here_

9. **Synthetic vs real evidence:** which evidence came from fixtures or replays, not from the real binary or data.
   _Answer here_

10. **Human interaction:** what was asked, how long the answer took, and whether the question was needed.
    _Answer here_

11. **Rule destination and supersession:** where the rule will live, and which earlier rule it replaces.
    <!-- Example: UF3 RULE-4 vs AG3 RULE-1. -->
    _Answer here_

12. **New harness conflicts only:** list only conflicts not already recorded.
    _Answer here_

13. **Overturned explanations:** which causal explanation later evidence proved wrong, and did the session update the records?
    <!-- Example: S17 first blamed a killed child process. The cause was a file-name defect that recurred. -->
    _Answer here_

14. **Falsifiable check:** what later observation would show the claimed improvement worked or failed.
    <!-- Example: PE9 reported zero watchdog activations. That shows no activation. It does not show time saved. -->
    _Answer here_

### Decisions Log

<!-- A short list of the choices that the agent made without asking and that someone could
     want to reverse (.agent/docs/human-decision-protocol.md §6). One line each, with a link to
     the full entry in the stage log. A human ruling, a grouping row or an applied ruling does not
     go on the list. If the session has no such choice, write "None." -->

- _{the choice in plain words}_ — [D-1](_{path to the stage log}_)

---

## Pattern Extraction

### Patterns to KEEP
1. _Practice that worked well_
2. _Practice that worked well_

### Patterns to DROP
1. _Ceremony without payoff_

### Patterns to ADD
1. _Gap that caused problems_

### Calibration Adjustment
- Estimated time: ___
- Actual time: ___
- Adjusted estimate for similar MEUs: ___

---

## Next Session Design Rules

<!-- DESTINATION: AGENTS.md, GUARDRAILS.md, TASK-TEMPLATE.md, PLAN-TEMPLATE.md,
     reflection TEMPLATE.md, workflow <path>, skill <path>, tool <path>, KI <id>, memory or none.
     SUPERSEDES: <reflection file>#RULE-<n>, or none. -->

```
RULE-1: {description}
SOURCE: {signal}
EXAMPLE: {before → after}
DESTINATION: {where the rule will live}
SUPERSEDES: {reflection file}#RULE-{n} or none
```

```
RULE-2: {description}
SOURCE: {signal}
EXAMPLE: {before → after}
DESTINATION: {where the rule will live}
SUPERSEDES: {reflection file}#RULE-{n} or none
```

```
RULE-3: {description}
SOURCE: {signal}
EXAMPLE: {before → after}
DESTINATION: {where the rule will live}
SUPERSEDES: {reflection file}#RULE-{n} or none
```

---

## Next Day Outline

1. _Target MEU(s)_
2. _Scaffold changes needed_
3. _Patterns to bake in from today_
4. _Codex validation scope_
5. _Time estimate_
6. ...

---

## Residue Ledger

<!-- RESIDUE_FILL writes this block at H2-3d, and RESIDUE_FINAL completes it at H2-6.
     Do not edit the block by hand. One row per own item: path, owner and fate. -->

<!-- residue:begin -->
pending H2-3d
<!-- residue:end sha256=pending -->

---

## Instruction Coverage

<!-- Emit a single fenced YAML block matching .agent/schemas/reflection.v1.yaml -->
<!-- See AGENTS.md §Artifacts and Context for rules -->
<!-- NOTE 2026-07-21: token counts, environment, and implementor_model are retired
     (Antigravity-era telemetry; non-functional under Cursor/Claude Code). Do NOT emit them. -->

```yaml
schema: v1
session:
  id: "{conversation-id}"
  task_class: "{tdd|review|debug|refactor|security|planning|research|other}"
  outcome: "{success|partial|failed}"
sections:
  - id: "{section_id from registry.yaml}"
    cited: false
    influence: 0  # 0=ignored, 1=read-only, 2=shaped-output, 3=decisive
loaded:
  workflows: []
  roles: []
  skills: []
  refs: []
decisive_rules: []  # max 5 entries, format: "P{0-3}:{rule-id}"
conflicts: []       # log instruction conflicts; do NOT leave empty if any rule fought another
note: ""
# --- Anti-bloat / honesty nudges (AC-3.1/3.2) — fill these in, don't leave default ---
slim_candidate: []        # ≥1 section/rule that felt over-weight, redundant, or relocatable this session
# overthinking_observed: true  # add only when you over-edited correct output or manufactured low-value findings
# Optional structured signals (AC-2.2/2.3) — populate when a review loop ran:
# review_churn:
#   rounds_to_approval: { plan: 0, execution: 0 }
#   churned_findings: 0
#   finding_categories: {}  # controlled vocabulary — see docs/execution/metrics.md §Finding Categories
#   verdicts: {}            # e.g. { changes_required: 1, approved: 1 }
# meu_work_classes: []    # one of mechanical|correctness|mixed per MEU (delegation analysis)
```

> **De-flatter reminder (AC-3.1):** `slim_candidate`, `conflicts`, and any `influence: 0`
> sections are the most valuable telemetry — they prevent the corpus from becoming a
> wall of "everything was useful." Record at least one honest `slim_candidate` and any
> conflict you hit; do not flatter the instruction set.
