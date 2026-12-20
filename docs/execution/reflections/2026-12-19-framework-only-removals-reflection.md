---
date: "2026-12-19"
project: "2026-12-19-framework-only-removals"
meus: []
plan_source: "../docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md"
template_version: "3.0"
---

# 2026-12-19 Meta-Reflection

> **Date**: 2026-12-19
> **MEU(s) Completed**: none (`meus: []`)
> **Plan Source**: docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md

---

## Session Facts

<!-- facts:begin v1 -->

## Efficiency Metrics

| Metric | Value |
|---|---|
| Outcome | success (cutoff=C3 rows=10 done=10 blocked=0 open=0) |
| Gate runs | unknown (no gate run cited) |
| Gate failed checks | unknown (no gate run cited) |
| Gate duration (s) | unknown (no gate run cited) |
| Gate rerun reasons | unknown (no gate run cited) |
| Review rounds | plan 5, R5 approved; implementation 2, R2 approved |
| Review findings | high 9, low 3, medium 3 |
| Time (min) | active 4.9, gate_wait 0.0, review_wait 1837.2, human_wait 0.0, span 1842.1 |
| Rework reruns | 0 |
| Total tool calls | 777 (Bash 596, Read 75, Grep 41, Write 17, Agent 16, Edit 16, WebSearch 12, ToolSearch 2) |
| Compactions (auto/manual) | 26 (26/0) |
| Commits | 0 |
| Prompt→commit time | unknown (no commit) |

### Gate Record

| Run | Started (UTC) | Result | Failed blocking checks | Duration (s) | Rerun reason |
|---|---|---|---|---|---|
| unknown (no gate run cited) | - | - | - | - | - |

### Review Record

| File | Round | Date | Verdict | Findings |
|---|---|---|---|---|
| 2026-12-19-framework-only-removals-plan-critical-review.md | 1 | 2026-12-19 | unknown (no round verdict) | unknown (findings not per round) |
| 2026-12-19-framework-only-removals-plan-critical-review.md | 2 | 2026-12-19 | changes_required | unknown (findings not per round) |
| 2026-12-19-framework-only-removals-plan-critical-review.md | 3 | 2026-12-19 | changes_required | unknown (findings not per round) |
| 2026-12-19-framework-only-removals-plan-critical-review.md | 4 | 2026-12-19 | changes_required | unknown (findings not per round) |
| 2026-12-19-framework-only-removals-plan-critical-review.md | 5 | 2026-12-19 | approved | unknown (findings not per round) |
| 2026-12-19-framework-only-removals-implementation-critical-review.md | 1 | 2026-12-19 | changes_required | unknown (findings not per round) |
| 2026-12-19-framework-only-removals-implementation-critical-review.md | 2 | 2026-12-19 | approved | unknown (findings not per round) |

### Time Record

| Bucket | Minutes |
|---|---|
| active | 4.9 |
| gate_wait | 0.0 |
| review_wait | 1837.2 |
| human_wait | 0.0 |
| idle | 0.0 |
| span | 1842.1 |
| transcript files | 1 |
| bad lines | 0 |

<!-- facts:end sha256=d0866d94c5d0d6086ccea982349c58cb77a1ef5bed2582d626726ed2eacf0a4b -->

Three values of the block need care. It counts the whole session, which also holds research, a policy proposal and a separate watchdog fix. The time buckets are not usable: the tool counts nearly the whole span as review wait. It also reports 0 commits, although the plan commit `2a9e110` exists.

---

## Execution Trace

### Friction Log

1. **What took longer than expected?**
   The plan review. It took 5 rounds and 86.6 million tokens for a change that only removes text. The first plan described the edits in words and checked them by phrases. Each round then found a phrase check that passes although the rule is gone. Round 5, which approved, read an exact patch with digests.

2. **What instructions were ambiguous?**
   "Keep every rule that an adopter can use" had no test. Two people can read the same original entry and disagree on which half of it is a product choice. F-001 came from that gap.

3. **What instructions were unnecessary?**
   None of them stopped the work. The gate tables of the Session Facts block stay empty in this repository, because it has no gate run store.

4. **What was missing?**
   - A map from each clause of an original rule to its new place. The plan had a map from each entry to its new entry, and that was too coarse.
   - A facts tool that fits this repository. See the note below the Session Facts block.
   - A reflection check that works in this repository. The validator looks for the plan below `core/`, but the plans of this repository are one level higher. `plan_source` therefore starts with `../`.

5. **What did you do that wasn't in the prompt?**
   - After F-001, all 55 original standards were compared with the new file again, not only G26. Six more entries got a smaller part back.
   - Small helper scripts in the scratch folder of the session: one runs a task row exactly as its cell says, one writes the handoff from the receipts.

### Quality Signal Log

6. **Which tests caught real bugs?**
   - The leak test `test_added_lines_hold_no_project_leak` found the three places that this plan cleans. It had been red since 2026-12-04 for a harmless reason, and that hid the real leaks of 2026-12-15.
   - No test could find F-001. The independent reader did, by comparing the text of the rule.

7. **Which tests were trivially obvious?**
   None were added.

8. **Did pyright/ruff catch anything meaningful?**
   They are not gates of this package.

### Workflow Signal Log

9. **Was the FIC useful as written?**
   Partly. AC-3 (every portable rule is kept) was the right criterion, and the blocking finding cites it. Its check was a digest, which proves that the text is the reviewed text. It does not prove that the reviewed text is complete.

10. **Was the handoff template right-sized?**
    Yes, because a script filled it from the receipts. After the correction, the handoff needed one rebuild and no hand edit of its evidence.

11. **How many tool calls did this session take?**
    See the Session Facts block.

12. **Which rows were delegated, to which subagent (harness + model), and did any delegated result need rework?**
    No build row. The reviews ran through Codex: `gpt-6.3-astra` for plan rounds 1 to 4, `gpt-6.1-sol` for plan round 5 and both execution rounds. Plan rounds 1 to 4 and execution round 1 led to rework.

### Session Questions

1. **Residue ledger after cleanup:**
   The receipts folder of this plan stays, because the evidence records name its files and row C4 still writes to it. It holds clones of several review rounds. The scratch folder of the session also holds rehearsal copies. A safety check refused their removal, so they are left for the human.

2. **Time with units, by bucket:**
   The buckets of the Session Facts block are not usable, so there is no measured split. Known from the receipts: each run of row 5 took about 40 minutes, and execution round 1 took about 16 minutes. The rework came from the plan rounds and from F-001, which cost a second run of row 5 (about 40 minutes) and a second review round.

3. **Gate record filled from `gate.json`:**
   None. This repository has no gate run store. The gates are the receipts of `check_gates.py`.

4. **Parallel or targeted runs:**
   Row 5 ran 3,744 tests one after another, twice. The second run followed a change in one Markdown file. A smaller selection could have been enough, but the task asks for the whole row. A parallel run was not tried.

5. **Per review finding:**
   F-001 was material: an adopter would have lost a rule. The text fix was small, and the new evidence cost one run of row 5 and one review round. Its fix produced no new finding in the changed sentences. F-002 and F-003 are small remains of the same rewrite, not effects of the fix. They stay open as follow-ups, because an edit now would cancel the approval.

6. **Changes after approval:**
   One: the patch changed after the plan approval, in the standards file only, because of F-001 (decision D-9). The execution review approved the new digest.

7. **Other lanes:**
   None blocked this work. Uncommitted work of other owners is in the same tree. Row 6 proves that this work changed none of it.

8. **Secrets:**
   None known. The reviewer reported that a test which it ran read one shipped JSONL fixture, against the read limit of its prompt. The fixture is a public file of this repository.

9. **Synthetic vs real evidence:**
   The gates and tests ran on the real tree. The statement that G26 now works for a user interface is reasoning about the text, because this package ships no user interface.

10. **Human interaction:**
    The human chose option A for D-1 with a plain "proceed", approved the price of review rounds, and gave the tokens for execution round 2. The question about tokens was needed only because the review loop opened with the default budget.

11. **Rule destination and supersession:**
    RULE-1 and RULE-2 belong in the plan template and RULE-3 in the dispatch skill. RULE-3 repeats RULE-2 of the reflection of 2026-11-15, which nobody had put into effect. These are proposals. Nothing was changed in those files.

12. **New harness conflicts only:**
    The harness asks for an attribution trailer in each commit. The task template of this package forbids it. The template was followed.

13. **Overturned explanations:**
    The first plan assumed that a check for phrases protects a rule. The plan review disproved that, and D-8 records the change. The earlier elimination map said that 165 lines of `commands.md` can go. Most of them document tools that ship, and the plan corrects that.

14. **Falsifiable check:**
    If the rewrite works, the next origin-product text in `core/` turns the leak test red in a clean checkout, and no adopter asks for a rule that the old standards file had. A third lost rule, found later, would show that the comparison by entry was not enough.

### Decisions Log

- Retired rule IDs are listed in one note and are not used again — [D-3](../plans/2026-12-19-framework-only-removals/implementation-plan.md)
- The three red package gates pass when they show no new finding — [D-4](../plans/2026-12-19-framework-only-removals/implementation-plan.md)
- No new guard test, because the existing leak test covers the defect — [D-5](../plans/2026-12-19-framework-only-removals/implementation-plan.md)
- The fix of F-001 also restores smaller parts of six other entries — [D-9](../plans/2026-12-19-framework-only-removals/implementation-plan.md)

---

## Pattern Extraction

### Patterns to KEEP
1. For a removal of text, ship the exact patch and its digests with the plan, and let the review approve that patch.
2. Save a baseline of red gates first, and then accept only "no new finding".
3. After a finding, search for the same kind of loss in the whole file before the next review round.

### Patterns to DROP
1. Checks that look for a phrase as proof that a rule is still there.
2. A review loop that opens with the default token budget.

### Patterns to ADD
1. A map from each clause of a rewritten rule to its new place, or to the reason why it goes.

### Calibration Adjustment
- Estimated time: no estimate was written
- Actual time: 5 plan review rounds and 2 execution review rounds, with two targeted runs of about 40 minutes each
- Adjusted estimate for similar MEUs: plan for two review rounds of each kind, and one repeat of the targeted run

---

## Next Session Design Rules

```
RULE-1: A plan that shortens rules maps each clause of the old rule to its new place or to a reason for its removal.
SOURCE: execution review round 1, F-001, and the six smaller losses that the second comparison found
EXAMPLE: "G26 → G26, rewritten" → "G26: explain (kept), remember the state (kept), storage key (product choice, goes)"
DESTINATION: PLAN-TEMPLATE.md
SUPERSEDES: none
```

```
RULE-2: A plan that only edits text holds the exact patch, and its check compares digests, not phrases.
SOURCE: the plan review showed that a phrase check passes when a rule is blank (decision D-8)
EXAMPLE: "grep finds 'stop the lane'" → "the file has the digest of the reviewed text"
DESTINATION: PLAN-TEMPLATE.md
SUPERSEDES: none
```

```
RULE-3: Open a review loop with a token budget that covers all of its allowed rounds at the size of the last similar round.
SOURCE: the ledger refused execution round 2 at 12.8M of 21M, and the human had to lift it, as on 2026-11-15
EXAMPLE: review_ledger.py begin ... → review_ledger.py begin ... --token-budget 80000000
DESTINATION: skill core/.agent/skills/cli-dispatch/SKILL.md
SUPERSEDES: docs/execution/reflections/2026-11-15-usb-kit-usability-reflection.md#RULE-2
```

---

## Next Day Outline

1. The human decides on the commit of this work, and separately on the commit of the watchdog fix.
2. In the originating repository: add the ten changed files to the list of accepted differences, so that the drift check does not report them as drift. (Corrected after closeout: the list does not affect the sync tool. In a dry run on 2026-12-19 the sync would have overwritten none of the ten.)
3. Small follow-up in `core/.agent/docs/emerging-standards.md`: F-002 (the severity of the part of G21 that came from UX1) and F-003 (hide decorative symbols from assistive technology).
4. Follow-up in `core/tools/validate_closeout_artifacts.py`: read the findings of every round, and find the plan of a reflection in this repository. In `core/tools/reflection_facts.py`: repair the time buckets and the commit count.
5. The rules above, for the human to accept or to refuse.

---

## Residue Ledger

<!-- residue:begin -->
pending H2-3d
<!-- residue:end sha256=pending -->

This plan has no row that runs the residue tool. The answer to session question 1 names the items and their fate.

---

## Instruction Coverage

```yaml
schema: v1
session:
  id: "861eef78-9bb8-4547-bfdd-ce90cabec4a4"
  task_class: "refactor"
  outcome: "success"
sections:
  - id: authority_and_approval
    cited: true
    influence: 3
  - id: planning_contract
    cited: true
    influence: 3
  - id: execution_contract
    cited: true
    influence: 2
  - id: independent_review
    cited: true
    influence: 3
  - id: output_and_evidence
    cited: true
    influence: 2
  - id: validation_pipeline
    cited: true
    influence: 2
  - id: artifacts_and_context
    cited: true
    influence: 2
  - id: testing_tdd_protocol
    cited: false
    influence: 1
  - id: code_quality
    cited: false
    influence: 0
loaded:
  workflows: [create_plan, plan_critical_review, plan_corrections, execution_session, execution_critical_review, execution_corrections]
  roles: [orchestrator]
  skills: [cli-dispatch]
  refs: [human-decision-protocol.md, REVIEW-TEMPLATE.md, HANDOFF-TEMPLATE.md, REFLECTION-TEMPLATE.md]
decisive_rules:
  - "P0:never-auto-commit"
  - "P0:implementer-never-authors-approved"
  - "P1:human-continuation-follows-ledger"
conflicts:
  - "the attribution trailer that the harness asks for vs the no-trailer rule of TASK-TEMPLATE.md; the template was followed"
  - "the default token budget of the review ledger vs its own cap of 6 execution rounds; one round used 61 percent of the budget"
note: "The one blocking finding was a lost clause, which no digest check can see."
slim_candidate: [review-ledger-default-token-budget, emerging-standards-entry-level-map]
review_churn:
  rounds_to_approval: { plan: 5, execution: 2 }
  churned_findings: 0
  finding_categories: { contract_drift: 2, other: 1 }
  verdicts: { changes_required: 5, approved: 2 }
meu_work_classes: []
```
