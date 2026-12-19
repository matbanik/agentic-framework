---
date: "2026-12-19"
review_mode: "plan"
review_round: 5
target_plan: "docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md"
verdict: "approved"
findings_count: 1
template_version: "2.2"
requested_verbosity: "detailed"
agent: "Codex"
---

# Critical Review: 2026-12-19-framework-only-removals

> **Intent Anchor**
> Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository.

**Intent achieved** — partial. **Verdict** — `changes_required`. The patch removes the observed leaks and applies cleanly. An adopter would lose mandatory checks, and several validations accept missing work.

## Scope

Independent plan review, round 1 of 3. The target is the draft above, `task.md`, `check_gates.py`, `artifacts/removals.patch` and `artifacts/readers.txt`. I compared them with `main` at `2122029f567dfb6613e0e8dcbc8facd0acb811d0`, the shipped instructions, workflow, templates, tests, registry and validators. The nine sweeps and PR/DR checks below assess the proposed result with D-1 A as a hypothesis. D-1 remains the human's decision. No implementation, full suite, dispatch, commit or upstream changes were part of this review.

In references below, P means `implementation-plan.md`, T means `task.md`, K means `check_gates.py`, Δ means `artifacts/removals.patch`. Unqualified source lines are at the base. “Patched” identifies lines in the disposable clone. All findings are open. Confidence is high except where marked.

## Findings

| # | Severity | Blocking | Kind | Finding | File:Line | Recommendation | Status |
|---|---|---|---|---|---|---|---|
| F1 | High | yes | behavior | AC-3. G25 and G29 name themselves as their full homes but lose approval requirements. A plan can now omit parity assertions, per-surface evidence and a wiring checklist. G29 also drops from High to Medium. | P:147–160, core/.agent/docs/emerging-standards.md:842–884,1007–1011, patched:62–78 | Retain explicit exit evidence, the parity plan gate and the layer checklist with reviewer verification. Preserve severity. | open |
| F2 | High | yes | behavior | AC-3. The nine-ID restriction retires reusable checks with product examples. M1/M3 cover a confirmation field silently stripped by validation and a destructive handler registered without its guard. M7 includes a mandatory tool-description exit check. P1 prevents a page size being reported as the total. | P:143–148,191,266, core/.agent/docs/emerging-standards.md:30–53,79–105,223–230, Δ:1434 | Map each portable obligation to a working home. Keep conditional checks under their IDs or an explicit successor, then update AC-3, KEPT and the retirement note together. | open |
| F3 | High | yes | behavior | AC-2. Option A drops the durable location for outstanding questions and the refresh after a plan commit. It gives no stop rule for unreadable or stale records. A clear-looking plan can start while a handed-off question is still open. | core/MANIFEST.md:331–333, core/.agent/roles/orchestrator.md:73–75, Δ:1471–1474,1626, P:103–108 | Carry the task/handoff fallback into the role and session. Reconcile the current decision and question records at both checkpoints. Hold uncertain starts and limit delegated clearance to a valid hand-over. | open |
| F4 | High | yes | behavior | AC-4. The corrections workflow still limits production writes to the origin layout, and its sweep omits an adopter's own source roots. The new “every validation command” includes a matching full-stage registration during corrections. | core/.agent/workflows/execution-corrections.md:19–41,194–203, Δ:1613, core/AGENTS.md:44–46 | Use the approved project's source/test roots while preserving forbidden writes. Limit Step 5b to applicable static and targeted checks, including shared inputs. Keep the fresh full gate after approval. | open |
| F5 | High | yes | control-defeat | AC-3, also affects AC-2. mechanism: task-row-completion-predicate. All nine rule values could be empty and row 3 still reported OK. Row 2 also passed with an instruction to run CL on an open question. | K:76–99,121–136, T:41–43 | Verify the complete reviewed postimage or require equivalent content comparisons on the hand-edit path. Check each rule and its home, including the stop behavior. | open |
| F6 | High | yes | control-defeat | AC-5. mechanism: task-row-completion-predicate. A new sanitizer violation in the role passed compare. The detail lacks a failure keyword and the count change is erased. | K:101,110–112,195–201, scripts/sanitize.py:360–364, T:45,50 | Compare diagnostics by category, path and payload with multiplicity. Normalize only known line positions. Refuse unparsed failures or incomplete runs. | open |
| F7 | High | yes | control-defeat | AC-6. mechanism: task-row-completion-predicate. Rows 5 and C4 accept an early-stop receipt that never ran the last selected test. The reader inventory also misses installer paths. | K:139–147, T:44,50, artifacts/readers.txt:1–32, P:194,215 | Pass through the child exit and verify stage, selection and completed results against the intended collection. Include indirect readers and distinguish existing failures from new ones. | open |
| F8 | High | yes | control-defeat | AC-6 requires C4's suite on the approved state per P:252,280–282. mechanism: verdict-to-state-transition. C2's two commands accepted a synthetic review header with no review or ledger. C4 can therefore run on an unapproved state. | T:48–50, core/templates/TASK-TEMPLATE.md:122, core/tools/validate_closeout_artifacts.py:522–530,630–665,2357–2379 | Require the matching independent approval from the named execution loop before C4. Bind the review, round, plan and tested inputs. Give both complete state commands. | open |
| F9 | Medium | no | control-defeat | mechanism: task-row-completion-predicate. C1, C3 and C5 validate only parts of their closeout deliverables. C1 accepted a single open AC row. C5 passed the untouched draft. No separate AC defines terminal bookkeeping. | T:47,49,51, core/tools/validate_closeout_artifacts.py:475–515,2397–2448 | Verify per-AC dispositions, actual task completion, the metrics row and both final headers. Reconcile D-7 with optional PC and post-commit finalization. | open |
| F10 | Medium | no | behavior | DR-2/3. The revised docs still direct readers to G37 as a canonical rule, to a TUI skill explicitly excluded from the package and to an alleged 200+ unit registry. They promise examples absent from all nine entries. | Patched core/.agent/docs/development-lifecycle.md:759,789,801, agentic-methodology.md:33,128,132–139,241,501, testing-strategy.md:39–42 | Separate dated history from live references. Use a working PTY procedure or local D6 link and describe the actual registry and entry format. | open |
| F11 | Low | no | clerical | D-1 C says the wrong path would stay and then says WP-2 fixes it. The new G19 origin says a fix went in, while the base describes an interrupted attempt. The correction range still ends at deleted item 5. | P:105–108, Δ:91,1580, core/.agent/docs/emerging-standards.md:655–660 | State C's interim path behavior once, use “started the fix” and change the range to 2–4. | open |
| F12 | Low | no | clerical | PR-9. Decision defaults, gate limits, failure exceptions and file totals recur in prose and task rows. | P:32,89–95,114,120–128,193–194,268, T:14–17,32,44–50 | Use the canonical definitions in sweep 9 below. | open |

### Why the omissions matter

- **F1–F2.** The file is mandatory (`emerging-standards.md:3–12`, `core/MANIFEST.md`:64, `create-plan.md:34–35`). The nine new headings and all four labels are present. M5/G19/G36 still have the testing contract in `core/AGENTS.md`:35–40 and `tdd-implementation.md:15–19`. M6 keeps the regression test requirement. G20 matches both corrections workflows (execution Step 6 and `plan-corrections.md:239–247`). G24 should defer to the current protocol's precedent and research rules including §2. G28's home, `core/GUARDRAILS.md`:29–39, still distinguishes verified, scope-limited rulings from execution authority. Neither a hook nor an independent verdict alone authorizes a human-only action.
- The base G25 explicitly rejects plans missing “Parity Gates” and requires evidence from each surface including a GUI fallback. The replacement preserves seed and equality checks but supplies no exit evidence requirement. G29 loses the reviewer's approval check. `PHASE-SPEC-TEMPLATE.md:80` is a different planning stage. A generic integration AC cannot show that two different clients displayed the same seeded records.
- A human deciding whether an agent may delete data is distinct from the **implemented tool** refusing an unconfirmed deletion. Keep the M1/M3 registration, schema and enforcement checks conditionally, stripping handler names. Likewise keep M7's prerequisite, shape, error and ordering check for tool authors. Other reusable examples include matching list/count filters (P1), surfacing failed destructive mutations (G15:444–472), validating default payloads (G22:561–575), auditing shared mocks (G18:631–654), preserving unsaved input (G23:676–680) and testing interaction behavior (E2:1165–1184). Product-specific colors, trade display formats, repository names and exact component paths can go. Explicitly map the portable parts before retiring the IDs. The process G20 survives, the dialog G20 does not.
- **F3 and D-1.** A preserves the explicit no-authority sentence, batching and lane isolation. B's lost check is disclosed. C has two incompatible descriptions (F11). A's cost should include the risk of missing an ask and the cost to restore the automation. The old manifest tells a tool-less adopter to keep questions in `task.md` or the handoff. For example, a new handoff-only ask after the plan lands would be missed by a check of just the plan log. The originating checker refuses malformed decisions, stale clearances and unreadable asks (`ready_list.py:713–757,798–804,1283–1307`). Its delegated clearance needs a labelled recommendation and verified hand-over (`ready_list.py:1379–1411`). A generic decision log entry is insufficient for a human-held question. Keep the origin-independent safeguards under `human-decision-protocol.md:111–126,278–284` and SIGN 3. State who checks and reports a clearance. P:95 and T:32 disclose the proposed typed default. No answer leaves the gate open. This review neither supplies a ruling nor treats the open item as a defect.
- **F4 and F10.** In an adopter with production under `src/` and a full test registered for that tree, Step 5c misses the code and Step 5b calls the full test inside the correction loop. Compare patched `testing-strategy.md:162–175`. The same doc explicitly labels stacks as examples at lines 3–4, so the advisory coverage figures alone are no blocker. Its link at 39 points to an excluded skill (`MANIFEST.md:297`). Keep the real PTY, deterministic capture and blocked-run guidance of G39:1266–1276 in a reachable home. `core/.agent/context/meu-registry.md`:7–8 is an unpopulated generated view. Patched `agentic-methodology.md:128` treats the product count as current. The historical G37 incident can stay clearly dated, but the claim that the full rule is available cannot.
- The conditional OpenAPI requirement remains in `TASK-TEMPLATE.md:121,180` and `development-lifecycle.md:351`. F-04 is pinned in `test_five_row_closeout.py:203`. The commit helpers regenerate first (`agent-commit.ps1:340–345`, `agent-commit.sh:590–605`), so they cannot replace the removed pre-regeneration evidence. Point the workflow to the D6 check and scoped skip. Keep the interactive test-plan requirement of `create-plan.md:373` independent of the five unavailable indexes. `testing-strategy.md:220–227` retains general written-and-wired and blocked-run requirements.
- **F5–F9.** The checker is a planned commit artifact. P:115–116 also permits hand edits. The negative cases below concern missing content or unrun work. A count of field labels, a pytest summary, a digest of review prose and the syntax of a task table each prove less than the corresponding row claims. C3 does not pass a metrics path or the decision sources. `validate_closeout_artifacts.py:3198–3224,3622–3624` has a separate metrics check. C5 commits before it changes final status. A single commit as in D-7 cannot also include those later edits. State how finalized files are retained under the actual commit authorization. PC's log command identifies the preceding commit, without checking the prospective author or path set.

## Checklist Results

Manual observations are by Codex with null exit. Command exits below belong to the observed child. A successful negative probe can demonstrate a failed control.

| Check | Result | Procedure or command | Exit | Evidence |
|---|---|---|---|---|
| PR-1 | partial | Compare P:72–84,196–202,271 with T:39–51 | null | WP-2/3/4 match six, five and six files. Commands doc applied in WP-3 as stated. PC and C5 need reconciliation with D-7. |
| PR-2 | pass | Inspect status, T:5–6,39–51 and handoff directory before probes | null | Draft, all 13 rows open, no matching handoff. Pre-existing changes excluded. |
| PR-3 | pass | `rtk proxy python core/tools/lint_task_contract.py --task docs/execution/plans/2026-12-19-framework-only-removals/task.md` | 0 | 13 rows with role, deliverable, validation, status and acyclic dependencies. |
| PR-4 | fail | Apply T:41–43 and test the predicates with missing deliverables | null | F5–F9. Runner syntax succeeds even for some missing deliverables. |
| PR-5 | partial | Trace P:185–194,261–270 to the base standards, protocol and tests | null | Source column populated. AC-2 conditional on D-1. The nine-rule table does not establish equivalence. |
| PR-6 | pass | Match P:63–70 against T:30,47–48 and the correction workflow | null | One project handoff, both rolling reviews. Round 1 has no prior correction census. |
| PR-7 | fail | Check every P:223–228 basis against the referenced files and M-list | null | The unlisted live restrictions in F4 remain. M-3 covers policy changes, not every edit to a template. |
| PR-8 | fail | Trace T:41–50 to K and both state checks, exercise negative cases | null | F3, F5–F8. No production transaction introduced. |
| PR-9 | partial | Fixed-string and numbered census of both drafts | null | F12. Definitions below. |
| DR-1 | partial | Compare base, patch and claimed successor homes | null | Patch size and leak history match. F1–F4 and F11 qualify the content claims. |
| DR-2 | fail | Search patched core including hidden docs and executable text | null | Live product layout, project scale and tool assumptions survive. |
| DR-3 | partial | Resolve changed headings, IDs, links and template consumers | null | Updated Step 4 anchor passes. G37, TUI and item 5 references remain. |
| DR-4 | fail | Exercise refusal and acceptance controls in clone | null | K missed new diagnostics, blank rules and early termination. |
| DR-5 | partial | Replay individual rows and read result producers | null | Patch and baseline reproducible. No complete provenance for C2/C4 from their validation cells. |
| DR-6 | fail | Compare execution corrections with AGENTS and testing strategy | null | D6 ordering conflict in F4. |
| DR-7 | partial | Reproduce diff, gates and selected test results | null | Confirmed the three named base failures and leak separately. Aggregate rehearsal totals unverified. |
| DR-8 | pass | Inspect P:204–217 and T:5–6,50 | null | Draft explicitly leaves the full run to C4. |

### Sweep notes

1. **Alignment.** The patch modifies the declared files. The two test changes affect a fixture and a heading delimiter. The locators of G19 and G24 remain usable by ID. The earlier section-name error in `coder.md:35` predates the patch.
2. **Readiness.** The supplied target takes precedence over folder timestamps. No implementation artifacts in the main tree. The plan folder contains five files. The graph files, runtime worktree config, active run-parameters policy and BUILD_PLAN hub were absent. `run_parameters.py:137,2014–2016` explains the disabled policy. The PLAN-TEMPLATE digest in the shipped policy template is zeroed at line 15.
3. **Owners.** All five required fields exist. The explicit main-tree route is an assumption for maintenance of this uninstantiated package. The shipped adopter precheck would fail: `rtk proxy python core/tools/lanes.py ownership-check --task docs/execution/plans/2026-12-19-framework-only-removals/task.md` exited 1 with `ownership_bad:no_ownership`. `create-plan.md:326–327` requires it for adopters. Document the applicable maintenance exception before reusing the plan as an adopter example.
4. **Specificity.** Negative results below. Exact command strings are available for task lint and the individual gate calls. T:48 gives only fragments for the first state producer. It also needs `--review` and `--max-review-rounds` (`validate_closeout_artifacts.py:2340–2365`).
5. **Order.** All three filtered applies succeeded separately and in order. T:44 and P:248–251 leave a reproducible unknown base failure unresolved: the checker still rejects it, and the plan forbids adding exceptions. Stop for an explicit amendment if that happens. C4 must return to C2 for a changed state.
6. **Traceability.** The source working papers in the originating repository's `_inspiration/engineering-methods-2026-12-18/` are proposals. `elimination-map.md:109–111,132,523–527` identifies the GUI and API blocks, corrections scope, registry and command list. `policy-proposal.md:115–128` separates framework-only work. Neither proves all deleted checks are redundant. The six upstream paths match the mapping and exceptions in `_fw_hashdiff.py:63–133,225–342`. No upstream write is required.
7. **Exclusions.** Protect the planted line and controls. The test pins on FW and carry-over exist (`test_five_row_closeout.py:336,881–894,1363–1369`, `test_dual_row_format.py:63`). Keeping an explicitly labelled example (`pre-build-research.md` patched:117–122) is defensible. Search examples are distinguishable from mandatory root restrictions. No MEU deferral was claimed. The origin repository stays outside the write set.
8. **Paths.** Before execution I verified the scripts, schema, templates and 32 listed paths with Python Path checks. The planned handoff/review/reflection are future outputs. A wider path sweep covered 71 distinct strings including known absences. `plan_runner_paths.py` reported `runner_paths_ok files=2`. No missing pre-existing executable in the validation cells. The workflow's underlying source and template references are separate from those executable paths.
9. **Repeated literals.** For F12 use P:89–95 for typed authorization and D-1, `core/.agent/review-limits.json`:4–6 for round caps, P:196–202 for file membership, K:34–65 for protected paths, allowed failures and IDs, P:193 for the gate-delta rule and P:248–252,278–282 for reruns. T should reference those definitions. Avoid separate prose counts.

### Commands and independent evidence

I used `rtk git status --short --branch`, `rtk git rev-parse HEAD`, `rtk ls .agent/context/handoffs`, `rtk proxy rg -n '^'` on both drafts and K, and `rtk proxy git apply --numstat docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch`. I read all base standards in ranges 1–222, 223–654 and 655–1276 and compared the patched document with each home. Git history identified the fixture at `a9b03fc` and lane port at `853bff3`. The planted line is documented in the governance migration's `rule-preservation.md:30`. The leak detector reads additions since `e387dec` and excludes itself (`test_credits_port.py:42–43,217–235,388–401`). It cannot classify generic product assumptions.

The following clone commands ran with the plan folder copied at the same relative path. I set RECEIPTS_DIR, TEMP and TMP under the assigned review directory, disabled bytecode and preserved each child exit before reading the receipt. The listed commands omit display redirection. The base includes the copied draft for K's relative root. The patch SHA-256 was `c2c3c747f01a41b72e34e6d501d6564c9ee04788da539c46366af8a38bb8f098`.

```powershell
rtk proxy git clone --local --no-hardlinks . C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/clone
rtk proxy git apply --include=core/.agent/roles/* --include=core/.agent/workflows/execution-session.md --include=core/.agent/workflows/pre-build-research.md --include=core/MANIFEST.md --include=scripts/refcheck.py --include=core/tools/tests/test_orch_store.py docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch
rtk proxy git apply --include=core/.agent/docs/* docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch
rtk proxy git apply --include=core/.agent/workflows/create-plan.md --include=core/.agent/workflows/execution-corrections.md --include=core/.agent/skills/* --include=core/templates/* --include=core/tools/tests/test_lane_route_instructions.py --include=README.md docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch
rtk proxy git diff --shortstat
rtk proxy git diff --check
rtk proxy git apply --reverse --check docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch
rtk proxy rg -n -F -e '17 files' -e 'six protected' -e 'three known' -e '2122029' -e 'plan review' -e '6 rounds' -e 'proceed' -e 'policy_missing' -e 'nine process' -e 'no new failure' docs/execution/plans/2026-12-19-framework-only-removals/task.md docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md
rtk proxy rg -n --hidden -g '!*.jsonl' -g '!*.env*' -g '!tokens.yaml' -g '!external-keys.md' -g '!auth*' 'Parity Gates|per-surface evidence|wiring checklist|DESTRUCTIVE_TOOLS|withConfirmation|real.database count|gui-element-reference|gui-standards-enforcement|export_openapi|openapi.committed|Lane fill|lane_fill\.py|ready_list\.py|ask_ledger\.py|G39\b|G37\b|G25\b|G29\b|\b4A\b|items [12]–5' core
```

These commands exited 0. Diff reported 17 files changed, 67 insertions, 1,404 deletions. Before each included apply, `rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py text` with the respective argument 2, 3 or 4 exited 1. After each, arguments 2, 3 and then no argument exited 0. The patched tree has 90 standards lines, nine process headings and the retirement ranges. The three missing lane tool names disappeared from core. The registry at `core/.agent/schemas/registry.yaml`:214 refers to the document as a whole. Unrelated diagram node IDs and priority codes are not references to retired rules.

The raw base gates showed 38 unresolved references and two unclassified tools (fleet and remote) under refcheck. Sanitization reported one raw placeholder slug in UPDATE-CHECKLIST, 22 model-slug hits, one prose model name and the same reference and tool failures. The agent-files check passed 3/7. It could not find the docs agent instructions (two checks), Windsurf rules or the project-specific Devin rules. K's 33/36/5 counts are normalized line sets. The old wording “searches for a placeholder name only” at P:39 describes just the project-name substitution logic (`scripts/placeholders.py`:30,70).

```json
{"schema_version":"evidence.v1","check_id":"baseline","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py save C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/base","cwd":".","scope":"Disposable framework clone, baseline","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029","output":"saved refcheck exit=1 failure_lines=33 / saved sanitize exit=2 failure_lines=36 / saved agent-files exit=1 failure_lines=5"}
```

```json
{"schema_version":"evidence.v1","check_id":"delta","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py compare C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/base","cwd":".","scope":"Disposable framework clone, delta","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch","output":"refcheck 1 -> 1, sanitize 2 -> 2, agent-files 1 -> 1. Each reported new failure lines: 0. Protected digests matched."}
```

```json
{"schema_version":"evidence.v1","check_id":"leak-before","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak","cwd":".","scope":"Disposable framework clone, leak-before","phase":"targeted","exit_code":1,"result":"fail","tested_state":"2122029","output":"AssertionError at test_credits_port.py:401. Drive and project name in orchestrator.md and execution-session.md, local drive path in test_orch_store.py. 1 failed."}
```

```json
{"schema_version":"evidence.v1","check_id":"leak-after","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak","cwd":".","scope":"Disposable framework clone, leak-after","phase":"targeted","exit_code":0,"result":"pass","tested_state":"2122029 + WP-2","output":"PASSED core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak / 1 passed in 0.58s"}
```

```json
{"schema_version":"evidence.v1","check_id":"known-before","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect","cwd":".","scope":"Disposable framework clone, known-before","phase":"targeted","exit_code":1,"result":"fail","tested_state":"2122029","output":"3 failed. Fleet line slice 339:343 contains stop-after-row instead of billing. Retained-file audit has 18 entries including imports of removed tests. Retained collection exited 2, 4798 collected and 18 errors."}
```

```json
{"schema_version":"evidence.v1","check_id":"known-after","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect","cwd":".","scope":"Disposable framework clone, known-after","phase":"targeted","exit_code":1,"result":"fail","tested_state":"2122029 + removals.patch","output":"3 failed in 7.80s. Same fleet slice, 18 retained-file entries and 18 collection errors."}
```

```json
{"schema_version":"evidence.v1","check_id":"anchor","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA core/tools/tests/test_lane_route_instructions.py -k ac828_4","cwd":".","scope":"Disposable framework clone, anchor","phase":"targeted","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch","output":"2 passed, 31 deselected. Ownership step and ordering assertions ran."}
```

```json
{"schema_version":"evidence.v1","check_id":"fixture","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA core/tools/tests/test_orch_store.py -k governor_reads_campaign_limits","cwd":".","scope":"Disposable framework clone, fixture","phase":"targeted","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch","output":"1 passed, 82 deselected, 4 warnings. The changed registration path was exercised."}
```

```json
{"schema_version":"evidence.v1","check_id":"formats","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA core/tools/tests/test_five_row_closeout.py -k \"create_plan or session_grouping_carry_line\"","cwd":".","scope":"Disposable framework clone, formats","phase":"targeted","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch","output":"3 passed, 86 deselected."}
```

```json
{"schema_version":"evidence.v1","check_id":"indirect-reader","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA scripts/tests/test_instantiate_review_limits.py::test_run_takes_the_answers","cwd":".","scope":"Disposable framework clone, indirect-reader","phase":"targeted","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch","output":"1 passed in 0.89s. The dry-run test snapshots the copied tree."}
```

```json
{"schema_version":"evidence.v1","check_id":"blank-rules","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py text 3","cwd":".","scope":"Disposable framework clone, blank-rules","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch with nine empty Rule values","output":"OK: the text is as planned"}
```

```json
{"schema_version":"evidence.v1","check_id":"start-bypass","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py text 2","cwd":".","scope":"Disposable framework clone, start-bypass","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch with the batching rule removed and does not run changed to immediately runs in the CL sentence","output":"OK: the text is as planned"}
```

```json
{"schema_version":"evidence.v1","check_id":"diagnostic","command":"rtk proxy python scripts/sanitize.py --verify","cwd":".","scope":"Disposable framework clone, diagnostic","phase":"static","exit_code":2,"result":"fail","tested_state":"2122029 + removals.patch with a live prose model pin appended to the role","output":"VERIFY FAILED: prose model name (tier-1): 2 hit(s). New core/.agent/roles/orchestrator.md:73 GPT-5.6-sol"}
```

```json
{"schema_version":"evidence.v1","check_id":"missed-diagnostic","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py compare C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/base","cwd":".","scope":"Disposable framework clone, missed-diagnostic","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch with the same role pin","output":"sanitize exit 2 -> exit 2, new failure lines: 0. OK: no new failure"}
```

```json
{"schema_version":"evidence.v1","check_id":"early-stop","command":"rtk proxy python -m pytest -p no:cacheprovider -q -rA -x scripts/tests/test_fleet_agent.py::test_ac38_the_template_is_relabelled scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak","cwd":".","scope":"Disposable framework clone, early-stop","phase":"targeted","exit_code":1,"result":"fail","tested_state":"2122029 + removals.patch","output":"PASSED template, FAILED billing line pin. stopping after 1 failures. 1 failed, 1 passed in 0.44s. Leak node never ran."}
```

```json
{"schema_version":"evidence.v1","check_id":"accepted-partial","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py pytest C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/early.txt","cwd":".","scope":"Disposable framework clone, accepted-partial","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch early-stop result","output":"OK: no unknown failure"}
```

```json
{"schema_version":"evidence.v1","check_id":"synthetic-state","command":"rtk proxy python core/tools/validate_closeout_artifacts.py --review .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md --review-state-only --expected-review-mode execution --expected-target-plan docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md --max-review-rounds 6 --output C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/c2-state.json","cwd":".","scope":"Disposable framework clone, synthetic-state","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch synthetic review header only","output":"OK: review_mode=execution, round 1 of 6, verdict=approved, open findings=0"}
```

```json
{"schema_version":"evidence.v1","check_id":"synthetic-approval","command":"rtk proxy python core/tools/validate_closeout_artifacts.py --review .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md --approved-state-only --review-state-receipt C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r1/c2-state.json --expected-review-mode execution --expected-target-plan docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md --max-review-rounds 6","cwd":".","scope":"Disposable framework clone, synthetic-approval","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch same synthetic fixture","output":"OK: approved at round 1 of 6, 0 open blocking findings"}
```

```json
{"schema_version":"evidence.v1","check_id":"ledger","command":"rtk proxy python core/tools/review_ledger.py state --loop-id exec-2026-12-19-framework-only-removals","cwd":".","scope":"Disposable framework clone, ledger","phase":"static","exit_code":3,"result":"fail","tested_state":"2122029 + removals.patch isolated review directory","output":"FAIL-CLOSED: no ledger. Open the loop first."}
```

```json
{"schema_version":"evidence.v1","check_id":"incomplete-handoff","command":"rtk proxy python core/tools/validate_closeout_artifacts.py --handoff .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md --plan docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md","cwd":".","scope":"Disposable framework clone, incomplete-handoff","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 + removals.patch synthetic handoff, one open row, remaining IDs outside table and failed manual evidence","output":"OK: required sections present, 1 AC row(s), 0 decision(s) logged, durable evidence present, all 6 plan AC(s) present in the handoff, no [B] rows"}
```

The `result` field reports command success. In the negative cases, a zero exit demonstrates the false pass. All mutations and synthetic artifacts were isolated from the main checkout. I restored the patch content and moved the synthetic handoffs outside the clone.

For the leak control, I copied the existing planted line into the patched clone and ran the same leak node. It failed on that line alone and K `leaks ... after` returned 0. With another drive-path line in that file, the test named both and the checker returned 1. For the package control, appending an unshipped tool command to the role and one newline to the guardrails made compare return 1 with two tool diagnostics and a protected-file change. The separate sanitizer counterexample used the sample wording from `scripts/sanitize.py`:381–386. Its detail line is absent from K's normalized set.

For F7, K also accepted the one-pass WP-2 leak receipt as pytest evidence and rejected a file with no result line. A legitimate run can stop early after a known failure if fail-fast is enabled. T:44,50 overwrite the saved child exit. Check for interruption, deselection, incomplete collection and missing node outcomes. The non-Windows tests at `scripts/tests/test_instantiate_credits_nonwin.py`:85–104,139–147,159–180 process the changed store test and collect the retained tests. `scripts/tests/test_instantiate_review_limits.py`:37–44,65–75,87–92,209–217 reads the copied bytes. Neither file appears on the 32-line list. Clarify the targeted exceptions in AC-6 given that two actual readers already fail at the base.

## Verdict

**changes_required** — F1–F8 block. The approved-state prerequisite for AC-6 is in P:252,278–282 and T:48–50. F9–F12 are correction notes. No decision was made on D-1. The aggregate counts at P:213–217, timing history and absence of any further suite failures remain unverified. I ran selected nodes only. No statement here certifies the full suite.

Route corrections through `/plan-corrections`. Preserve reusable checks, make the manual start procedure explicit, correct the workflow scope, then repeat the negative cases against the changed checker. F5–F7 share the registered task-row mechanism. Recording all three reaches the class stop under `core/tools/review_ledger.py`:112,657–675,800–808. Respect that stop before any new review. I did not record a ledger verdict or initiate corrections.

🕐 Completed: 2026-12-19 12:39 (EST)

## Corrections Applied (2026-12-19, after round 1)

**Plan summary.** The corrections agent verified each finding against the files. All 12 are confirmed, and
none is stale or refuted. The human directed the corrections and up to three more review rounds on
2026-12-19. D-1 is still open.

P, T, K and Δ are the files that the Scope section names. `E` is `artifacts/expected.json`. Line numbers in
the disposition column are at the base.

| Finding | Disposition | Correction |
|---|---|---|
| F1 | Confirmed. The base G25 and G29 ask for a "Parity Gates" section, evidence for each surface and a wiring checklist | G25 and G29 have their severity, scope and requirements back, as a **Check** line each |
| F2 | Confirmed. The base holds rules for tool servers, APIs, GUIs and terminal UIs that no other file has | New section "Conditional Standards" with 19 entries in neutral words. The ID table in P says what happens to each ID and why. M4 is retired because `testing-strategy.md` already holds its rule |
| F3 | Confirmed. The first draft of the lane text had no repeat after a plan commit and no stop on a bad record | `orchestrator.md` §Lanes has six rules. They name where questions are recorded, the repeat, the stop on a missing, unreadable, out-of-date or contradictory record, and who may clear what. `execution-session.md` refers to them. The cost of option A in D-1 says that reading can miss a question |
| F4 | Confirmed | `execution-corrections.md`: the approved plan names the writable files, the checks are static and targeted and never the full gate, and the sweep covers the project's roots. Siblings: the role limits in three more workflows and the scans in `validation-review.md`, `next-project.md`, `agentic-methodology.md` and the `pre-handoff-review` skill |
| F5 | Confirmed. The phrase check passed with empty rules | Mechanism replaced. `post` compares the digest of each file with the reviewed text in E. `apply` refuses a wrong start. P has no "edit by hand" route any more: a changed text needs `freeze` and a new approval |
| F6 | Confirmed. The comparison erased counts and looked for failure words | Mechanism replaced. `compare` counts each gate finding with its file, and refuses one more of the same. Both reports must be complete. Every changed file that the plan does not own is compared by digest |
| F7 | Confirmed. A cut test log passed | Mechanism replaced. `tests` runs pytest itself, records each test's outcome, and needs an outcome for each collected test and for each test that existed at the baseline. `readers.txt` has the three missing installer and reference tests |
| F8 | Confirmed. The two validator commands read only the review file's header | C2 runs the state command, the approval command and `check_gates.py approved`. That mode needs the approved last round in the `exec-…` ledger, the same round in the review, the patch digest in that round, and the approved text in the tree. C4 starts with the same check |
| F9 | Confirmed | C1 asks for a result for each AC. C3 checks the decisions of the plan and the handoff, and the metrics row. C5 runs `final`: both headers closed and no open row, before the commit. `commit` checks the author, the message and the paths of PC and C5. P has a fenced `decision_log` |
| F10 | Confirmed | G37 and G39 are live rules again. The link to the excluded skill, the 200+ claim and the promised examples are gone |
| F11 | Confirmed | Option C says that the text of option A is the interim text. Option B returns to review. The range and the G19 wording are corrected |
| F12 | Confirmed | Each value has one home: the file list in E, known failures in K, round caps in `review-limits.json`, the failure procedure in item 4 of the Verification Plan. T points to them. The round cap in the C2 command is a literal, because the validator needs a number |

**Step 2b, siblings.** Two weaknesses of the same kind were found and fixed: a baseline that was itself
incomplete, and a baseline taken with no model registry (`registry_not_found`). `save` refuses both.

**Found outside the scope.** Row C2 of `TASK-TEMPLATE.md` asks for a matching ledger verdict, and no command
of that row checks it. P lists this in Out of Scope.

### Verification

Throwaway clones of `2122029`; the main working tree did not get the patch.

- The edits apply in order, and the twelve wrong inputs that stand for F5 to F9 are each refused. The table
  in P, section "Rehearsal evidence", lists them.
- Reader tests on the patched clone: 3,646 tests, 3,642 passed, 1 skipped, 3 failed. The 3 are the known failures.
- Not run: the full suite on the patched tree (row C4).

**Blast-radius census:** 40 values swept in P and T, old and new. 36 sites found. No old value is left except
"nine process" in the reasoning of D-2, which describes the first draft (confirmed-consistent). Receipts:
`C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/census-r2/`.

**Verdict:** `corrections_applied`. The corrections agent does not approve its own work.

## Recheck (2026-12-19)

> **Intent Anchor**
> Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository.

**Workflow** — `/plan-critical-review` after `/plan-corrections`, round 2  
**Agent** — Codex

### Prior Pass Summary

| Finding | Prior Status | Recheck Result |
|---|---|---|
| F1, F2, F3, F4, F5, F6, F7, F8 | Open in round 1, corrections reported | Unassessed under PR-6 |
| F9, F10, F11, F12 | Open in round 1, corrections reported | Unassessed under PR-6 |

### Confirmed Fixes

None assessed. The procedural stop precedes all content checks, including the earlier negative tests. D-1 remains with the human.

### Remaining Findings

**PR-6 — incomplete correction log.** This is the sole reason for returning the plan. The correction table at lines 214–227 records decisions per finding. The census paragraph at lines 244–246 gives a total and explains only the historical “nine process” match. The other 35 hits have no disposition. For example, `31-new.txt:2–4` records the AC-6 exception list reference at P:196 and its uses at P:239 and P:243 (now P:247 and P:251). None is marked `updated` or `confirmed-consistent`. Likewise `39-new.txt:2–3` covers T:44 and T:50 with no disposition for either.

`core/.agent/workflows/plan-corrections.md:191–193` requires a disposition for each hit. `core/.agent/workflows/plan-critical-review.md:256,287–291` requires the review to stop here. The count of one in the header represents this procedural return. The v2 refusal format requires a blocking entry with a severity and the request requires an AC link. AC-6 identifies the affected evidence above. No substantive severity or failure of AC-6 was established.

### Checklist Results

**PR-6 failed.** I read all 40 receipts under `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/census-r2/` and replayed each literal against P and T on main at `2122029`. All exit codes and hit counts agreed. The 36 matches cover 27 distinct file and line pairs. Seven receipts have shifted line references (06, 30, 31, 34, 35, 37, 38). The decisive issue is the absent dispositions even for unchanged locations. The other PR and DR checks and nine content sweeps were withheld under the Verdict Rule. No patch or tests ran.

```json
{"schema_version":"evidence.v1","check_id":"census-replay","command":"rtk proxy python \"$s/replay.py\" \"$d/census-r2\" $p $h","cwd":".","scope":"All 40 census receipts against the current plan and task","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 plus draft files before this recheck","output":"36 records 27 locations. disposition labels: ['confirmed-consistent']. file:line references: []"}
```

The replay ran from the repository root with `$p` set to the plan folder, `$h` to this handoff, `$d` to the parent of `census-r2` and `$s` to `$d/review-r2`. For each receipt the script ran `rtk proxy rg -F -n -- <literal> "$p/implementation-plan.md" "$p/task.md"` and compared the full result with the stored lines, including multiplicities. Eighteen searches matched (exit 0) and 22 had no match (exit 1). I also ran `rtk proxy rg -n "confirmed-consistent|[Uu]pdated|census-r2|[Dd]ispositions" "$p/implementation-plan.md" "$p/task.md" $h` (exit 0) and inspected the entire Corrections Applied section at lines 205–248.

### Verdict

`changes_required` under PR-6 alone. Use `/plan-corrections` to refresh the census against the submitted draft and map every receipt hit to its file, line and disposition in the correction log. Preserve the reasons for intentional historical matches. Resubmit both the raw receipts and the log for independent review.

🕐 Completed: 2026-12-19 14:06 (EST)

## Corrections Applied (2026-12-19, after round 2)

**Plan summary.** Round 2 returned the draft under PR-6 alone and assessed no content. The finding is confirmed:
the log of round 1 gave a total and no disposition for each hit. P, T, K, E and the patch did not change after
round 2. The corrections of F1 to F12 in the section "after round 1" still wait for their recheck.

| Finding | Disposition | Correction |
|---|---|---|
| PR-6 | Confirmed | The census ran again on the submitted draft, with nine more values (the evidence table and other spellings). The table below gives each hit its file, line and disposition |

**Blast-radius census: 49 values swept (27 old values and spellings, 22 new), 39 sites found, 38 updated, 1 confirmed
consistent.** The raw receipts are in `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/census-r3/`, one
uncut file per value. They replace `census-r2/`. "updated" means that the line at that site is new or changed
against the draft of round 1 and states the current value.

| Receipt | Value | Site | Disposition |
|---|---|---|---|
| `06-old.txt` | `nine process` | implementation-plan.md:287 | confirmed-consistent: the D-2 reasoning tells what the first draft did |
| `23-new.txt` | `21 files` | implementation-plan.md:32 | updated |
| `23-new.txt` | `21 files` | implementation-plan.md:200 | updated |
| `24-new.txt` | `187 lines` | implementation-plan.md:32 | updated |
| `25-new.txt` | `1,381` | implementation-plan.md:32 | updated |
| `26-new.txt` | `1,194` | implementation-plan.md:46 | updated |
| `27-new.txt` | `215 lines` | implementation-plan.md:26 | updated |
| `28-new.txt` | `9 process and 19 conditional` | implementation-plan.md:193 | updated |
| `29-new.txt` | `six rules` | implementation-plan.md:143 | updated |
| `30-new.txt` | `Ten` | implementation-plan.md:230 | updated |
| `31-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:196 | updated |
| `31-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:247 | updated |
| `31-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:251 | updated |
| `32-new.txt` | `expected.json` | implementation-plan.md:116 | updated |
| `32-new.txt` | `expected.json` | implementation-plan.md:200 | updated |
| `33-new.txt` | `check_gates.py freeze` | implementation-plan.md:122 | updated |
| `34-new.txt` | `check_gates.py approved` | task.md:48 | updated |
| `34-new.txt` | `check_gates.py approved` | task.md:50 | updated |
| `34-new.txt` | `check_gates.py approved` | implementation-plan.md:267 | updated |
| `35-new.txt` | `check_gates.py apply` | task.md:41 | updated |
| `35-new.txt` | `check_gates.py apply` | task.md:42 | updated |
| `35-new.txt` | `check_gates.py apply` | task.md:43 | updated |
| `35-new.txt` | `check_gates.py apply` | implementation-plan.md:118 | updated |
| `35-new.txt` | `check_gates.py apply` | implementation-plan.md:257 | updated |
| `36-new.txt` | `check_gates.py post` | implementation-plan.md:119 | updated |
| `36-new.txt` | `check_gates.py post` | task.md:41 | updated |
| `36-new.txt` | `check_gates.py post` | task.md:42 | updated |
| `36-new.txt` | `check_gates.py post` | task.md:43 | updated |
| `37-new.txt` | `check_gates.py commit` | task.md:39 | updated |
| `37-new.txt` | `check_gates.py commit` | task.md:51 | updated |
| `37-new.txt` | `check_gates.py commit` | implementation-plan.md:270 | updated |
| `38-new.txt` | `If the text must change` | task.md:48 | updated |
| `38-new.txt` | `If the text must change` | implementation-plan.md:121 | updated |
| `38-new.txt` | `If the text must change` | implementation-plan.md:257 | updated |
| `39-new.txt` | `item 4 of the Verification Plan` | task.md:44 | updated |
| `39-new.txt` | `item 4 of the Verification Plan` | task.md:50 | updated |
| `44-new.txt` | `3,646` | implementation-plan.md:213 | updated |
| `45-new.txt` | `3,642` | implementation-plan.md:213 | updated |
| `46-new.txt` | `3 failed` | implementation-plan.md:213 | updated |

No hit (no site to judge): 00 `17 files`, 01 `67 lines`, 02 `1,404`, 03 `1,337`, 04 `90 lines`, 05 `nine rules`, 07 `nine short`, 08 `six protected`, 09 `protected files`, 10 `check_gates.py text`, 11 `check_gates.py pytest`, 12 `make the edit by hand`, 13 `four rules`, 14 `Four rules`, 15 `two existing tests`, 16 `test_lane_route_instructions`, 17 `items 1–4`, 18 `32 test files`, 19 `six entries`, 20 `three known`, 21 `wrong path would stay`, 22 `protected-file`, 40 `@@EVIDENCE@@`, 41 `seventeen`, 42 `1404`, 43 `1337`, 47 `ten files`, 48 `twelve`.

**Verdict:** `corrections_applied`. The corrections agent does not approve its own work.

## Recheck (2026-12-19)

> **Intent Anchor**
> Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository.

**Workflow** — `/plan-critical-review` after `/plan-corrections`, round 3  
**Agent** — Codex  
**Intent achieved** — partial. **Verdict** — `changes_required`. Six findings block. The exact patch applies, but it drops portable checks and leaves gaps in the lane, approval, test and file-preservation controls.

### Prior Pass Summary

| Finding | Prior Status | Recheck Result |
|---|---|---|
| PR-6 | Round 2 procedural return | Fixed. All 49 replayed receipts agree with the current draft. All 39 matches have dispositions. |
| F1 | Open | Fixed. Missing parity evidence and missing wiring tasks both preclude approval again. |
| F2 | Open | Partial. The 28 entries restore important rules. Several obligations within and outside those entries still disappear. |
| F3 | Open | Partial. The retry and stop rules are back. The required record set is wrong for a first start and for multiple handoffs. |
| F4 | Open | Original correction case fixed. Remaining scan scope mismatch is non-blocking. |
| F5 | Open | Fixed. Exact postimages reject empty rules and unsafe added lane instructions. |
| F6 | Open | Original sanitizer case fixed. A separate AC-5 failure remains in the file inventory. |
| F7 | Open | Early termination and deselection caught. A completed run with every test skipped passes. |
| F8 | Open | Missing ledger caught. C2 still accepts a review round absent from the ledger. |
| F9 | Open | Partial. C3 and final status now checked. The original C1 case still passes and commit contents remain underchecked. |
| F10 | Open | Live standards restored. Some origin-specific claims and links remain. |
| F11 | Open | Original wording fixed. Two other descriptions disagree with the actual patch. |
| F12 | Open | Most definitions consolidated. Two harmless repetitions remain. |

### Confirmed Fixes

References use P, T, K, Δ and E as above. S is `core/.agent/docs/emerging-standards.md`. Source lines are at `2122029` unless marked patched. All observations below are independent. The tested patch SHA-256 with LF line endings is `9f350c26d9c684f7ec1bb5622a776c261f199d733e79467cf4b78064a13fd585`.

- **PR-6 first.** Replayed each literal with `rtk proxy rg -F -n -- <literal> <plan> <task>`, comparing exits, full lines and multiplicities. Joined receipt, value and file:line to the last correction table. The only historical match is P:287. The log now has 38 updated and one confirmed-consistent match.
- **F1, F2, F10.** Patched S:62–80 rejects an empty success, missing per-surface proof and an incomplete wiring checklist. G29 is High. A server stripping a confirmation field or registering an unguarded destructive tool violates M1 or M3 again. A page-length total violates P1. G37 and G39 exist, the PTY cross-reference names G39, and the registry starts empty (S:92–122,191–209, patched `testing-strategy.md`:39–42 and `agentic-methodology.md`:128–139,501–502). The build-before-compiled-test rule survives at `testing-strategy.md`:223. The other external homes are present in `AGENTS.md`:35–40, `tdd-implementation.md`:15–19, both corrections workflows Step 6, the decision protocol §§2–5 and `GUARDRAILS.md`:29–39.
- **F3, F4, F11.** A stale record or new ask in the latest handoff after a plan commit now stops CL. A hook confers no approval. On a project with `src/` and a full-stage registration for that root, Δ:1785,1806,1815 allows in-plan code, includes shared inputs and excludes full during corrections. The three review/write limits use project roots. D-1 presents the missed-question risk, lost control and port cost fairly. C uses A temporarily and B returns to review. Silence grants no authority. The G19 incident and item range are corrected at Δ:133,1841. I assumed A for testing only. D-1 remains the human's decision.
- **F5–F9.** `post` refused all blanked Rule fields and the added instruction to proceed on an open question. `apply` refused the wrong start. `compare` reported the added role model reference and an additional occurrence of the existing template diagnostic separately. A cut sanitizer baseline failed. With `-x`, the missing leak result was detected after the known failure. With `-k template`, both deselections were reported. The installer readers are present at `readers.txt`:32–34. Both old review commands accepted the synthetic header, then K rejected the missing ledger. It also rejected a missing digest. The plan's fenced log parses as D-2 through D-8. `metrics` and `final` refused missing metrics and the draft respectively. Closing all 13 rows and both headers passed lint and `final` in the clone.

### Remaining Findings

All have high confidence. F13 is new. The blocking cases below concern actual missing behavior or accepted missing work.

| ID | Severity | Blocking | Contract | Finding and correction |
|---|---|---|---|---|
| F2 | High | yes | AC-3 | P:151–167,193,283 promises reusable rules and checks. Patched S:98–102 allows a note to replace API/tool parity. S:111–122 removes mandatory discovery checks. S:215 retires checks that work independently of this product. Restore the obligations below and update the ID table, count, retirement note and frozen text together. |
| F3 | High | yes | AC-2 | Δ:1643–1645,1841 requires the latest handoff and stops on missing records. `TASK-TEMPLATE.md`:95–98,113–121 puts CL before C1. A fresh project has no work handoff yet. Conversely, with handoffs A and B, an open question recorded only in A escapes when B is newer. `execution-session.md`:151–156 distinguishes the set from rolling reviews. Check all applicable records, permit future outputs only until due, and block on missing expected records. Include applicable grouping decisions per `human-decision-protocol.md`:242–254. |
| F6 | High | yes | AC-5 | K:94–98,139–145,213,217–224 omits entire directories and normalizes line endings. I separately changed the mechanism vocabulary used by `core/tools/review_ledger.py`:140,983 and replaced the clone's issue register with one heading. Both times T:45,50 `compare` returned 0. Inventory every non-owned path in the agreed tree, including pre-existing work and additions or deletions. Use raw bytes for AC-5 and exclude only named outputs and runtime files. |
| F7 | High | yes | AC-6 | K:246–255,279–287,316–330 counts a skip as an outcome and inspects only failures. In an isolated one-file readers run with the actual 33 baseline node IDs, a pytest marker skipped all 33. T:44's checker exited 0 with no assertions run. This is normal completion, distinct from the earlier interrupted run. Require passing call outcomes or explicit reviewed exceptions. Document the existing platform skip separately and reject unexpected skips and xfails. |
| F8 | High | yes | AC-6 | K:343–360 compares an extra `review_round` field to the ledger. `REVIEW-TEMPLATE.md`:1–10,106–111 and `validate_closeout_artifacts.py`:619–638 use heading count. A recheck naming the current digest, a stale header of 1 and a ledger approving only round 1 passed all three C2 commands. The first two explicitly reported round 2. A normal round-1 header without the extra field failed K. Bind C2 and C4 to the validated receipt's file digest, mode, plan and calculated round, and compare that round to the ledger. Verify the patch digest against the independent verdict for that round. |
| F13 | High | yes | AC-4 | Δ:1753–1759,1956–1970 narrows the old API-tree check to changed routes. A changed shared response schema can alter the committed spec with no route edit. Patched S:142–146 and `create-plan.md`:679 permit a skip even with a registered check. P:223 calls `TASK-TEMPLATE.md`:121,180 examples, but they are live C1 and legacy instructions. A project with changed routes in `src/` and a D6 spec check gets contradictory instructions and the legacy validation returns 0 without running it. Use the registered spec input scope, including shared schemas, in all homes. Preserve check-before-regeneration, evidence and justified skips. Keep F-04 and the row layout. |
| F4 | Medium | no | PR-1 | P:184 overstates the scans. Δ:1854 names source roots alone. Patched `pre-handoff-review/SKILL.md`:47,61,69–70 still searches `tests/` for AC, integration and error coverage. Use actual test roots or narrow the claim. The main scan at Δ:1930 covers both. |
| F9 | Medium | no | PR-4 | T:47 and `validate_closeout_artifacts.py`:475–516 still accept one open AC, five IDs outside the table, no D-1 record and failing evidence. K:380–393 accepts a plan commit containing only T and a land commit missing both finalized plan files, handoff, review and reflection. Require results in the AC table, the ruling, and the actual required paths for each commit given PC's disposition. Check the intended subject too. No separate AC governs this bookkeeping. |
| F10 | Medium | no | DR-2/3 | Patched `agentic-methodology.md`:241 says ESLint now blocks skipped tests. Patched `development-lifecycle.md`:800–803 links the adopter to absent origin audit, UI lint and reflection files. `testing-strategy.md`:118,128–136 still gives a trade-specific entity matrix outside P:224's TUI example. Mark historic enforcement explicitly, remove dead links and generalize the matrix or include its example rationale in scope. |
| F11 | Low | no | DR-1 | P:151 says lines 1–27 stay, but Δ:205–225 edits three of them. P:172 says origin history goes, but Δ:24 retains the historic count. Describe the retained structure and attribution accurately. |
| F12 | Low | no | PR-9 | P:32,200 repeat the file total. P:90–96 and T:16–17 repeat the execution and commit conditions. Keep the total with E's summary and point T to User Review Required. The repeated cap in the two required CLI calls agrees with the execution limit of 6. |

F6, F7 and F9 use `mechanism: task-row-completion-predicate`. F8 uses `mechanism: verdict-to-state-transition`. All four concern committable checks. F6 and F7 exercise different failures from the repaired diagnostic counter and fail-fast case. F8 tests a present but mismatched approval. The native ledger round in `core/tools/review_ledger.py`:1207–1219 stores no patch digest.

#### F2 — What an adopter loses

I read the entire removed body and matched the 55 original headings, including both G20s, to the 28 retained entries and retirement note. All retained severities match. Having an ID and a severity does not preserve its tests.

- **Tool and list contracts.** Base S:38–44 requires matching capabilities. S:79–103 requires server workflow instructions, input examples or resource links, possible statuses and references to consumed resources. A description can pass the new three-marker test with no server instructions or resource link. S:292–295 also requires the tool description to explain the real total and count-only discovery. S:125–131 bars a command palette from holding large datasets. A large unpaginated cache escapes patched S:124–128.
- **GUI and runtime evidence.** Compare base S:409–412,468–472,574,650–653,730–732,763–768,793–794,1271 with patched S:154–177,185–189,204–209. Examples include separating archived lookups from the active list, actionable conflict details, testing the default payload at the endpoint, checking warnings, a non-color dirty indicator, cancel versus discard tests and measuring terminal grid width independently of UTF-8 byte length. A form can ask before navigation and still discard on Cancel. No other shipped home was found for that test.
- **Retirements.** Keep product colors, exact component paths and trading formats out. Preserve conditional checks for global actions on other routes (S:189–217), preserving edited fields on auto-fill (424–442), actual image rendering (488–492), direct selection (536–539), multipart headers (576–597), disclosure accessibility (921–935) and rendering in both themes (1069–1075). For example, G17 addresses any shared JSON fetch wrapper carrying FormData. The retired note is its only remaining mention. The removal of the product's five GUI indexes does not require dropping these checks.

### Checklist Results

| Check | Result | Observation |
|---|---|---|
| PR-1 / sweeps 1,5 | partial | P:72–85 and T:39–51 agree on order and main-tree scope. F4 and F13 affect the promised output. C1 can report AC-6 as awaiting C4. Avoid calling it passed before then. |
| PR-2 / sweep 2 | pass | Main at `2122029`, two draft headers, 13 open rows, only the rolling plan review, all 21 preimages matched. |
| PR-3 / sweep 3 | pass | All 13 rows have owners, deliverables, validations, dependencies and status. The task linter accepted draft and simulated closed states. |
| PR-4 / sweeps 4,8 | fail | All invoked scripts, templates, reflection schema, artifacts and 35 reader files resolve. New reports and closeout artifacts are outputs. No missing executable was inferred from the absent build plan, policy or worktree config. F6–F9 cover the validation results. |
| PR-5 / sweep 6 | partial | P:191–196,278–347 supplies the basis. AC-2 is conditional on D-1 A. The cited local rules do not support all D-2 retirements. The policy template pins zero placeholders. |
| PR-6 | pass | Raw output and per-hit log agree. P:63–70 and T:30 give the single project handoff. |
| PR-7 / sweep 7 | fail | P:222–228 has no deferred MEU. Control exclusions agree with decision protocol §4a. The missing coder heading is older than the patch. The trade-import example is explicitly illustrative. FW order and carry-over are enforced at `test_five_row_closeout.py`:326–338,881–894. `test_dual_row_format.py`:63 uses a fixture. F-04 is pinned by ID at `test_five_row_closeout.py`:341–376,933–934. Changing the path literal in a disposable copy passed both test files. The exclusion of live API instructions lacks the claimed basis. Origin edits remain excluded. |
| PR-8 | fail | Traced the T commands through K to Git, pytest, report parsing, validators and ledger. Negative cases F6–F8 pass incorrectly. Git applies the scoped patch with pre/post checks. `freeze` writes two artifacts separately, and a mismatch is refused on the next check. |
| PR-9 / sweep 9 | partial | F12. K owns known failures, P:247–252 owns the retry procedure, E owns file membership. |
| DR-1 | partial | The patch, sizes and digest reproduce. F11 qualifies the prose. |
| DR-2 | partial | No missing lane tool references remain in the patched core. F10 and F13 remain. |
| DR-3 | partial | Searched retired IDs, old headings and anchors, tools, tests, template rows, MANIFEST and registry. No live reference to a retired standard found. Diagram node IDs, test fixtures and exclusion records are unrelated. F10 covers other dead destinations. |
| DR-4 | fail | Exact digest validation works. File preservation, test outcomes and approval binding still false-pass. |
| DR-5 | pass | Reproduced the scoped commands and counterexamples below. |
| DR-6 | fail | The lane handoff set and the API triggers disagree across canonical files. |
| DR-7 | partial | Collection, known failures, skip and patch counts checked. The aggregate pass count, elapsed rehearsal time and absence of additional full-suite failures are unverified. |
| DR-8 | pass | The plan stays draft and explicitly leaves the full suite to C4. |

### Commands and observations

The working directory for the drivers was the repository root. Let `$r` be `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r3` and `$p` be `docs/execution/plans/2026-12-19-framework-only-removals`. I used `rtk proxy git clone --quiet --no-hardlinks P:/agentic-framework "$r/clone"` (0) and a second clean clone at `$r/pristine`. The first clone also received the draft and rolling review. The drivers set `AGENT_MODEL_REGISTRY_HOME=P:/.agent` and used scratch-local temp and receipt directories. The commands below are relative to each clone when run inside a driver. The driver exits are separate from child results.

| Driver run with `rtk proxy python -X utf8 "$r/<name>.py"` | Exit | Decisive child results |
|---|---|---|
| `replay`, `sweep`, `more`, `verify` | 0 each | 49 receipts, 39 matches, 39 dispositions. Unfiltered `rtk proxy rg --hidden -n -i` searches of core, path extraction and repeated literals in P/T. Compared Git diffs from `e387dec` before and at `a9b03fc` and `853bff3` with the leak patterns. Hits progressed from none to the store fixture, then to all three files. Parsed the origin's `tools/_fw_hashdiff.py`:63–140,241–342,345–370 read-only. The ten unaccepted mapped paths match P:230–234. |
| `pristine`, `baseline`, `patch`, `finalchecks` | 0 each | `rtk proxy python scripts/refcheck.py` exit 1, 38 unresolved and 2 unclassified tools on the pristine base. `rtk proxy python scripts/sanitize.py --verify` exit 2, one raw slug in UPDATE-CHECKLIST, 22 model hits, one prose hit and the reference/tool failures. `rtk proxy python core/tools/validate_agent_files.py` exit 1, 3/7 passed. Missing docs instructions cause two failures, plus missing Windsurf and Devin rules. The copied round-2 review at line 273 adds two unresolved references. With draft records both before and after, totals are 40 and 2 and gate exits remain 1/2/1. |
| `baseline`, `patch`, `target` | 0 each | `rtk proxy python "$p/check_gates.py"` with `post all` before edits returned 1. `save "$r/base"`, `leaks "$r/base" before`, `apply` and `post` for WP-2, WP-3 and WP-4, `leaks "$r/base" after` following WP-2, `post all`, `compare "$r/base"` and `freeze` returned 0. `rtk proxy git diff --stat` returned 0, 21 files +187/−1,381. Freeze reproduced both artifacts. Base leak node exit 1, clean patched node 0, planted line alone accepted, changed and additional leaks refused. |
| `negative`, `scope`, `finalchecks` | 0 each | K `compare` returned 1 on extra sanitizer diagnostics and 0 on each foreign-file loss. `pytest_run` with the two fleet nodes and leak node returned pytest 1 with `-x` and 0 with `-k template`. K `incomplete` refused both. `scope` used a copy of the reader list narrowed to `test_lane_route_instructions.py`, its collected IDs and a scratch skip marker. K `tests` accepted 33 skipped. Restored all fixtures. |
| `close`, `rounds`, `contracts` | 0 each | Ran the T:47–48 validator invocations with scratch paths. The negative handoff passed. C2 results for validator state, validator approval and K approval were 0/0/1 without ledger, 0/0/0 matching, 0/0/0 with round mismatch and 0/0/1 without digest. Used synthetic ledger data only. `rtk proxy python core/tools/lanes.py ownership-check --task "$p/task.md"` returned 1, `ownership_bad:no_ownership`. `rtk proxy python core/tools/run_parameters.py status --json` returned 0, disabled for `policy_missing`. Used simulated Git output to test K `commit`, without making commits. |
| `verify`, `baseline`, `patch`, `target`, `contracts` | 0 each | K `_pytest` with the 35 reader paths and `--collect-only` collected 3,646 with exit 0. `rtk proxy python -m pytest -p no:cacheprovider -q -ra` on K:65–69's three nodes returned 1 before and after. The billing line pin mismatched, 18 retained files referenced removed tools and non-Windows collection had 18 errors. The POSIX-only refusal skipped on Windows (`test_ref_guard.py`:82–85,906). The individual files `test_orch_store`, `test_five_row_closeout`, `test_dual_row_format`, `test_lane_route_instructions`, `test_gate_rule_docs`, `test_lanes_docs` and `test_run_parameters_template` returned 0 with 83, 89, 21, 33, 8, 17 and 20 passes respectively. |

```json
{"schema_version":"evidence.v1","check_id":"r3-census","command":"rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r3/replay.py","cwd":".","scope":"Both draft files and every receipt/log pair","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 plus submitted round 3 draft","output":"49 39 39 True"}
```

```json
{"schema_version":"evidence.v1","check_id":"r3-foreign","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py compare C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r3/base","cwd":".","scope":"Clone, changed mechanism ID in the shipped review vocabulary","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 plus frozen patch and synthetic foreign change","output":"OK: compare"}
```

```json
{"schema_version":"evidence.v1","check_id":"r3-skips","command":"rtk proxy python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py tests C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r3/narrow readers","cwd":".","scope":"Single-file reader fixture, every node marked skipped","phase":"targeted","exit_code":0,"result":"pass","tested_state":"Patched clone with 33 known node IDs and scratch pytest marker","output":"readers: {'skipped': 33}, known failures: 0. OK: tests"}
```

In these negative cases a successful checker exit is the defect.

### Verdict

`changes_required` — F2, F3, F6, F7, F8 and F13 block. Route these to `/plan-corrections` under the existing loop limits. Preserve the successful negative tests and repeat the newly failing cases after correction. No full suite, commit, dispatch, ledger submission or upstream edit occurred. No ruling on D-1 was made.

🕐 Completed: 2026-12-19 14:23 (EST)

## Corrections Applied (2026-12-19, after round 3)

**Plan summary.** The corrections agent checked each finding of round 3 against the files. All 11 are confirmed.
The patch, its digests, the checker, the plan and the task changed. D-1 is still open. The new patch digest is
`c91ca2125fa517e0d4981117ebc12b2ccaa488c24cdacd03cd9278ecfd16d27f`. S is `core/.agent/docs/emerging-standards.md` in the patched text.

| Finding | Disposition | Correction |
|---|---|---|
| F2 | Confirmed | S has 41 entries (9 process, 32 conditional) and 14 retired IDs. Back as entries: G1, G11, G14, G16, G17, G21, G26, G27, G30, G35, UX2, UX3 and E1. More checks in entries that stayed: M2 (a note does not replace a tool), M7 (server instructions, input example or schema resource, statuses and error shapes, resources), P1 (the description explains the total and the cheap count), G3 (palette, picker and cache), G13 (the active list leaves archived entities out), G15 (the conflict reason), G18 (new warnings), G22 (the real endpoint), G23 (text cue, Cancel keeps, Discard leaves, Save), G39 (display columns). Each kept severity equals the base. The ID table in P gives the reason for each retired ID |
| F3 | Confirmed, both directions | `orchestrator.md` §Lanes items 2 and 3 name the full set: the decision log of the plan, `task.md`, every handoff that is due, and section 8 of the grouping file when `grouping_source` is set. A record that a later row creates is not due yet. A due record that is missing, unreadable or contradictory stops the lane. `execution-session.md` uses the same set |
| F6 | Confirmed | Mechanism replaced. `compare` takes the raw bytes of every file that Git lists, tracked or untracked and not ignored, in the whole repository. Only the files of the plan, the metrics file and the named records are left out. Rehearsed with the review vocabulary changed, the issue register replaced, a file added, a file deleted and line ends changed: each refused |
| F7 | Confirmed | Mechanism replaced. `tests` accepts only `passed`, except a failure in `KNOWN_FAILURES` and a skip in `KNOWN_SKIPS`. An xfail, an xpass and any other skip are refused. The list holds exact test IDs with the host as the reason. Rehearsed with all 33 tests of one file skipped, with an xpass marker and with one xfail: each refused |
| F8 | Confirmed | Mechanism replaced. `approved` takes the state receipt of the package validator. It needs the same review file digest, mode and plan, uses the round that the validator counted, and compares it with the last ledger round. Then it reads the reviewer's own verdict of that round. That verdict and the last section of the review file must name the patch digest. The extra header field is not used any more. Eleven cases rehearsed, with your stale-header case and the normal first round |
| F13 | Confirmed | One rule in all homes: G8 in S, `create-plan.md`, `PLAN-TEMPLATE.md`, and row C1 (F-04) and the older row of `TASK-TEMPLATE.md`. The scope is the input scope that D6 registers, with shared schemas. The check runs before a regeneration. A skip needs "no input changed" or "no check registered", with evidence. F-04 and the row layout stay. The wrong "examples" line is gone from P |
| F4 | Confirmed | The searches in `pre-handoff-review/SKILL.md` use the project's test roots |
| F9 | Confirmed | New mode `handoff open` (C1) and `handoff closed` (C5 through `final`): each AC of the plan and no other, a passing evidence record for each, and the human's word on D-1. `commit plan` and `commit land` check the subject and the required paths, and `land` checks that `HEAD` holds every record. Nine handoff cases and nine commit cases rehearsed |
| F10 | Confirmed | The lint statement and the dead links are gone or marked as the originating project's. `testing-strategy.md` has a neutral test tree and table |
| F11 | Confirmed | P describes the kept structure and the kept attribution as they are |
| F12 | Confirmed | The file total stands once. T points to "User Review Required" for the conditions |

**Blast-radius census: 61 values swept (25 old, 36 new), 60 sites found, 45 updated, 15 confirmed
consistent.** The raw receipts are in `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/census-r4/`, one uncut file per value. They were made after the last text
change. "updated" means that the line is new or changed against the draft of round 3 and states the current value.

| Receipt | Value | Site | Disposition |
|---|---|---|---|
| `13-old.txt` | `OpenAPI` | implementation-plan.md:183 | confirmed-consistent: it names the old section that the edit replaces |
| `18-old.txt` | `broker example` | implementation-plan.md:187 | confirmed-consistent: it names the text that the edit removes |
| `22-old.txt` | `six rules` | implementation-plan.md:144 | confirmed-consistent: the lane section still has six rules; items 2 and 3 of the line are new |
| `25-new.txt` | `22 files` | implementation-plan.md:32 | updated |
| `26-new.txt` | `253 lines` | implementation-plan.md:32 | updated |
| `27-new.txt` | `1,384` | implementation-plan.md:32 | updated |
| `28-new.txt` | `1,131` | implementation-plan.md:46 | updated |
| `29-new.txt` | `282 lines` | implementation-plan.md:26 | updated |
| `30-new.txt` | `32 conditional` | implementation-plan.md:196 | updated |
| `31-new.txt` | `The 55 entries` | implementation-plan.md:168 | updated |
| `32-new.txt` | `(9)` | implementation-plan.md:162 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `32-new.txt` | `(9)` | implementation-plan.md:166 | updated |
| `33-new.txt` | `(27)` | implementation-plan.md:164 | updated |
| `34-new.txt` | `11 files` | implementation-plan.md:79 | updated |
| `35-new.txt` | `5 files` | implementation-plan.md:78 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `36-new.txt` | `6 files` | implementation-plan.md:77 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `37-new.txt` | `Ten` | implementation-plan.md:235 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `38-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:199 | updated |
| `38-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:220 | updated |
| `38-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:252 | updated |
| `38-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:256 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `39-new.txt` | `KNOWN_SKIPS` | implementation-plan.md:199 | updated |
| `39-new.txt` | `KNOWN_SKIPS` | implementation-plan.md:220 | updated |
| `39-new.txt` | `KNOWN_SKIPS` | implementation-plan.md:252 | updated |
| `40-new.txt` | `handoff open` | task.md:46 | updated |
| `40-new.txt` | `handoff open` | implementation-plan.md:271 | updated |
| `41-new.txt` | `check_gates.py handoff` | task.md:46 | updated |
| `41-new.txt` | `check_gates.py handoff` | implementation-plan.md:271 | updated |
| `42-new.txt` | `check_gates.py approved` | task.md:47 | updated |
| `42-new.txt` | `check_gates.py approved` | task.md:49 | updated |
| `42-new.txt` | `check_gates.py approved` | implementation-plan.md:272 | updated |
| `43-new.txt` | `check_gates.py final` | task.md:50 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `44-new.txt` | `check_gates.py commit` | implementation-plan.md:275 | updated |
| `44-new.txt` | `check_gates.py commit` | task.md:38 | updated |
| `44-new.txt` | `check_gates.py commit` | task.md:50 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `45-new.txt` | `check_gates.py compare` | task.md:44 | updated |
| `45-new.txt` | `check_gates.py compare` | task.md:49 | updated |
| `46-new.txt` | `check_gates.py tests` | task.md:43 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `46-new.txt` | `check_gates.py tests` | task.md:49 | updated |
| `47-new.txt` | `c2-state.json` | task.md:47 | updated |
| `47-new.txt` | `c2-state.json` | task.md:49 | updated |
| `48-new.txt` | `final.json` | implementation-plan.md:272 | updated |
| `49-new.txt` | `exec-review-r` | implementation-plan.md:272 | updated |
| `49-new.txt` | `exec-review-r` | task.md:47 | updated |
| `50-new.txt` | `awaiting C4` | task.md:46 | updated |
| `50-new.txt` | `awaiting C4` | implementation-plan.md:271 | updated |
| `51-new.txt` | `docs(plans): add the framework-only removals plan` | task.md:38 | updated |
| `52-new.txt` | `docs(core): remove origin-product text from the package` | task.md:49 | updated |
| `53-new.txt` | `item 4 of the Verification Plan` | task.md:43 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `53-new.txt` | `item 4 of the Verification Plan` | task.md:49 | updated |
| `54-new.txt` | `If the text must change` | task.md:47 | updated |
| `54-new.txt` | `If the text must change` | implementation-plan.md:121 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `54-new.txt` | `If the text must change` | implementation-plan.md:262 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `55-new.txt` | `User Review Required` | task.md:16 | updated |
| `55-new.txt` | `User Review Required` | implementation-plan.md:87 | confirmed-consistent: the line is as in the round 3 draft and is still true |
| `56-new.txt` | `3,744` | implementation-plan.md:217 | updated |
| `57-new.txt` | `3,740` | implementation-plan.md:217 | updated |
| `58-new.txt` | `7,687` | implementation-plan.md:220 | updated |
| `59-new.txt` | `7,678` | implementation-plan.md:220 | updated |
| `60-new.txt` | `test_kit_hygiene` | implementation-plan.md:220 | updated |

No hit (no site to judge): 00 `21 files`, 01 `187 lines`, 02 `1,381`, 03 `1,194`, 04 `215 lines`, 05 `19 conditional`, 06 `10 files`, 07 `3,646`, 08 `3,642`, 09 `46 minutes`, 10 `lines 1 to 27`, 11 `(14)`, 12 `two exceptions`, 14 `product paths in two examples`, 15 `Two tests pin its closeout rows`, 16 `Wrong inputs:`, 17 `every changed file`, 19 `kept nine process`, 20 `files of other owners`, 21 `and the exact paths`, 23 `plan template, small leftovers`, 24 `Run parameters:** none. Execution`.

### Verification

| Check | Result |
|---|---|
| `lint_task_contract.py` on `task.md` | 13 rows, all fully checked |
| `apply`, `post`, `leaks`, `compare`, `freeze` in a fresh clone of `2122029` | As expected. `freeze` gives the same bytes |
| Wrong inputs for `compare`, `tests`, `approved`, `handoff` and `commit` | Each refused (see "Rehearsal evidence" in P) |
| The 40 files of `readers.txt` on the patched clone | 3,744 tests: 3,740 passed, 1 known skip, 3 known failures (`rehearse4b/base/tests-readers.json`) |
| Full suite on a clone without the edits | 7,687 tests: 7,678 passed, 4 skipped, 5 failed (`full-base/tests-full.json`). The fifth failure, `test_kit_hygiene`, comes from the line ends that Git writes in a clone. The test passes in the main tree |
| Full suite on the patched tree | Not run. Row C4 runs it |

The readers run used the checker before three more exact IDs entered `KNOWN_SKIPS`. None of the three is in a file of `readers.txt`.

**Verdict:** `corrections_applied`. The corrections agent does not approve its own work.

## Recheck (2026-12-19)

> **Intent Anchor**
> Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository.

**Workflow** — `/plan-critical-review` after `/plan-corrections`, round 4  
**Agent** — Codex  
**Intent achieved** — partial. **Verdict** — `changes_required`. F2 and F7 block. The proposed text loses reusable checks, and an adoption test listed for execution never runs.

### Prior Pass Summary

I reviewed P (`implementation-plan.md`), T (`task.md`), K (`check_gates.py`), the patch, E (`expected.json`) and `readers.txt` on `main` at `2122029f567dfb6613e0e8dcbc8facd0acb811d0`. S means `core/.agent/docs/emerging-standards.md`. “Base” refers to that commit. “Patched” refers to the disposable clone. The registered goal and D-1 A were the basis for the review. No ruling on D-1 was made.

| Finding | Prior Status | Recheck Result |
|---|---|---|
| PR-6 | Earlier procedural return, cleared in round 3 | Pass before content review. Replayed all 61 searches. All 60 hits have matching dispositions. |
| F1 | Fixed | Still fixed. A successful empty response, missing per-surface proof or an unwired route fails G25/G29. |
| F2 | Open | Partial. All 13 restored entries exist. G26's applicability and the scope of the retired dialog and reference rules remain deficient. |
| F3 | Open | Fixed. A first start can precede C1. An older due handoff and an applicable grouping decision both count. |
| F4 | Open | The pre-handoff searches are fixed. The next-project readiness scan still differs from the plan. |
| F5 | Fixed | Still fixed. Blanking the rules, adding unsafe lane instructions and reapplying WP-2 all failed. |
| F6 | Open | Fixed. New diagnostics, a cut baseline and five foreign file changes were detected. |
| F7 | Open | The interrupted, deselected, skipped and expected-failure cases are fixed. A separate runner is missing from execution. |
| F8 | Open | Fixed. A stale round header cannot override the receipt and ledger comparison. |
| F9 | Open | The original incomplete records and commits are refused. A contrary D-1 ruling still passes the new check. |
| F10 | Open | The old lint, link and entity matrix cases are fixed. Some examples and the skill's claim remain. |
| F11 | Open | The opening structure, G19 history, decision options and correction range are corrected. Two descriptions still need edits. |
| F12 | Open | The total and start conditions were consolidated. Minor repetition remains. |
| F13 | Open | The shared-schema case is fixed in the working instructions. The lifecycle summary and manual D6 case need clarification. |

### Confirmed Fixes

- **F1/F2.** I read base S:1–1276 against patched S:1–282. All 41 retained ID/severity pairs match, including High G29. S:62–80 requires pipeline seeding, equality, evidence and a reviewed wiring checklist. S:92–131 now catches stripped confirmation fields, missing equivalent tools, missing guards, absent server instructions, absent schema/resource information, page-length totals and caching an entire unpaginated list. S:154–204,211–276 covers archived lookups, actionable conflicts, default payloads at the endpoint, Cancel versus Discard, warning output, display width, cross-route actions, auto-fill, image rendering, multipart boundaries, direct selection, disclosure controls and both themes. I checked the external homes at `core/AGENTS.md`:35–40, `tdd-implementation.md`:15–19, both corrections workflows Step 6, `human-decision-protocol.md` §§2–5, `core/GUARDRAILS.md`:29–39 and patched `testing-strategy.md`:219–226. Those keep Red, independent approval, the precedent search, verified human authority and build-before-compiled-test requirements.
- **F3 and D-1.** Patched `orchestrator.md`:66–73 and `execution-session.md`:125 require a fresh check before starting and after a plan commit. With no work handoff due until C1, absence is harmless. With two due handoffs, an ask in the older one stops CL. So do a missing due record, stale or contradictory information and an unresolved applicable grouping decision. Reading a hook notice does not confer authority. Delegation is limited by `human-decision-protocol.md`:111–126,242–254,278–284. Compare the originating `ready_list.py`:1283–1307,1379–1411. P:87–110 describes manual error risk, the lost check under B and the separate port under C. The recommendation and the meaning of a typed proceed are visible. Silence grants nothing.
- **F4/F10/F13.** Patched `execution-corrections.md`:25–37,172–184 covers approved project paths and shared inputs while keeping the full gate out of corrections. The review prohibitions still cover production and tests. Patched `pre-handoff-review/SKILL.md`:47,61,69–70 takes project test roots. Patched `agentic-methodology.md`:128–139,241,501–502, `development-lifecycle.md`:787–800 and `testing-strategy.md`:39–42,115–136 correct the earlier examples, links and lint attribution. For a shared response schema change without a route change, S:143–147, `create-plan.md`:679,910, `PLAN-TEMPLATE.md`:182–188 and `TASK-TEMPLATE.md`:121,180 require the registered check before regeneration. A skip needs evidence. The old folder-only probe is gone.
- **F5–F9.** See the command results below. The original defects were retested with adverse inputs. F7 below concerns a program that has no pytest entry point at all. F9 concerns a recorded choice that expressly requires a different patch.

### Remaining Findings

All are open. Confidence is high except for F13 (medium). Only the first two block.

| ID | Severity | Blocking | Kind | Finding | File:Line | Recommendation | Status |
|---|---|---|---|---|---|---|---|
| F2 | High | yes | behavior | AC-3. G26 now applies only once there is help or collapsible content. A domain feature can ship without any help. The new homes for G20 dialogs and G38 reference checks also leave behavior uncovered. | P:152–169,196,288, base S:494–534,886–935,1245–1264, patched S:172–176,241–244,282 | Preserve the portable obligations below in the conditional entries. Update the retirement map and freeze the corrected text. | open |
| F7 | High | yes | control-defeat | AC-6. mechanism: task-row-completion-predicate. Both scopes use pytest exclusively. The adoption runner contributes zero nodes. A failing template check is invisible even with its file explicitly selected. | T:43,49, `readers.txt`:33, K:104–107,289–305,337–364, `scripts/tests/test_adoption_contract.py`:87–96,173–238,919–942 | Register the affected standalone cases separately, capture their exits and require their receipts alongside pytest. Refuse a requested reader with neither collected nodes nor an executed alternative. | open |
| F9 | Medium | no | control-defeat | mechanism: task-row-completion-predicate. The handoff accepts B as evidence for the unchanged A patch. The validator, open check, closed check and final all accepted that combination. P explicitly stops B before execution, so the recommended A path is unaffected. | P:108–110,195,271, T:46,50, K:441–446,463 | For this digest accept A or interim C only. Route B to the stated stop and re-review. Keep the human source check separate. | open |
| F4 | Medium | no | behavior | P promises both roots. With production in `src/` and tests in `spec/`, the readiness command still runs `tests/unit/` and its TODO scan misses `spec/`. The corrected review scans do cover this layout. | P:29,187, patched `next-project.md`:82–101,241 | Use the project's targeted smoke check and include test roots in the scan, or narrow the scan claim explicitly. | open |
| F13 | Medium | no | behavior | The lifecycle still says “if API modified”. The templates assume an executable even though D6 permits a documented manual procedure. An adopter with only a manual spec check has no such command and cannot claim no check is registered. | Patched `development-lifecycle.md`:346–351, `PLAN-TEMPLATE.md`:182–188, `TASK-TEMPLATE.md`:180, `PROJECT-PROFILE-TEMPLATE.md`:88, patched `commands.md`:298–305 | Point the summary to G8. For a manual registration, perform it and validate the recorded observation with a runnable evidence check. | open |
| F10 | Low | no | clerical | Product issue examples and the old review-pass improvement claim survive outside the stated example list. | P:173,187,229–232, patched `development-lifecycle.md`:663–667 and `pre-handoff-review/SKILL.md`:3 | Generalize the trade and tax examples or explain their retention. Remove or attribute the historical 4–11 to 3–5 claim after deleting its evidence table. | open |
| F11 | Low | no | clerical | P says headings stay although §4A changes title. The severity template omits Low, used by G35. | P:182, patched `create-plan.md`:360, S:18,258–259 | Say the step number stays and include Low in the template. | open |
| F12 | Low | no | clerical | The old standards length is repeated and the process count is restated in AC-3. | P:26,45,162,196 | Keep size in the opening comparison and use the named ID table for AC-3. | open |

#### Why F2 and F7 block

- **F2.** A calculation screen with no explanation of its inputs, source or calculation violates base G26:890,927–934. Patched G26:243 only tests a disclosure if one exists. A help term with a broken local target or an uncited definition loses the existence and original-source checks at base S:1251,1257–1259. Neither requires the original directory, hosting convention or financial examples. A delete confirmation outside a form can be clipped by an overflow container and fail to dismiss on Escape. Base S:528–534 addresses both. Patched G23 governs unsaved form edits only. Preserve the general dialog scope, safe dismissal, visibility and destructive-action distinction. The same separation applies to G33:1117, where a ban on animating layout geometry is distinct from the product's token names. A search for successor rules found no equivalent home. The missing behavior matters even with all counts and hashes correct.
- **F7.** The runner dispatches through `main()` and `--case`. The existing caller `docs/execution/plans/2026-09-19-portable-adopter-bootstrap/checks/assert_wp3.py`:12–19 invokes it directly. The 3,744 independently collected reader IDs represent 39 files. Neither the recorded full run nor the reader run contains a node for the fortieth. I paired the runner with `test_five_row_closeout.py`, removed the review template reference in a scratch amendment and froze it to isolate test selection. The real `templates-installed` case refused the amended workflow. K returned success on the other file's 89 tests. A faithful run already omits that case on the submitted patch. Run the affected `wp1`, `templates-installed`, `d9-no` and `d6` cases explicitly and account for template replay where applicable. The replay helper at `scripts/tests/run_wp7_replay.py`:12–25,100–108 has a fixed disposable path, so I did not run it.

### Checklist Results

| Check | Result | Observation |
|---|---|---|
| PR-1 / sweeps 1,5 | partial | P:72–85 and T:38–50 agree on order, main-tree execution and outputs. The open handoff can wait for C4. F4 and F7 qualify scope. |
| PR-2 / sweep 2 | pass | Both headers are draft. Thirteen rows open. No implementation handoff or execution review. All 22 preimages match. |
| PR-3 / sweep 3 | pass | All owners, deliverables, validations, dependencies and statuses present. Lint accepted both draft and simulated closure. |
| PR-4 / sweeps 4,8 | fail | K, invoked validators, templates, schema, artifacts, registry checker and all 40 reader paths exist. Receipts and closeout records are outputs. F7 shows an actual unrun reader. F9 qualifies the terminal check. |
| PR-5 / sweep 6 | partial | P:194–199,277–353 provides tags and precedents. The typed decision is still required. D-2's behavioral test does not support all its retirements. The template pin is zeroes at `core/.agent/run-parameters.policy.json.template`:15. |
| PR-6 | pass | All raw receipts and log dispositions match. One work handoff at P:63–70 and T:29. |
| PR-7 / sweep 7 | pass | P:227–233 has no deferred MEU. Control exclusions agree with protocol §4a. Template C2 checks state while K adds the ledger. Advisory examples/defaults and the old coder heading are distinguishable from live checks. FW and carry-over are pinned by `test_five_row_closeout.py`:326–338,881–894. `test_dual_row_format.py`:63 supplies a fixture. The research example is explicitly illustrative at patched `pre-build-research.md`:117. Origin edits are excluded by the goal. |
| PR-8 | fail | Traced T through K to git apply, report counters, pytest, validators and verdict files. F7 has no producer for the CLI cases. F9 accepts the stop choice. Git applies each scoped diff with pre/post checks. Freeze writes two files separately and the digest check catches an interrupted mismatched pair. |
| PR-9 / sweep 9 | partial | F12. K owns the exception lists, E owns membership, P:252–258 owns retries. Both cap arguments agree with the execution limit of six. |
| DR-1 | partial | Sizes, base, postimages and fixture-only change match. F4/F11 qualify the descriptions. |
| DR-2 | partial | No remaining lane tool names. F10 identifies residual attribution issues. |
| DR-3 | pass | Checked ID hits against headings, old slugs, template consumers, tests, MANIFEST and registry. The remaining G4 hits are diagram nodes or fixture IDs. The GUI enforcement file is an exclusion. No live dependency on a removed anchor found. |
| DR-4 | fail | Restored negative checks work. The missing CLI test remains invisible at both stages. |
| DR-5 | pass | Commands, states and decisive results are recorded below. |
| DR-6 | partial | Lane records agree across role and workflow. F2 and F13 qualify standards and API cross-references. |
| DR-7 | partial | Independently confirmed diff, reader collection, known failures and skips. Recounted prior aggregate receipts without running either large suite. |
| DR-8 | pass | Draft remains unstarted. P:221 expressly leaves the patched full run for C4. |

### Commands and observations

I used `rtk git rev-parse HEAD`, `rtk git branch --show-current`, `rtk git status --short` and `rtk proxy git clone --quiet --no-hardlinks P:/agentic-framework $c`. Here `$s` is `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r4`, `$c` is `$s/clone`, and `$p` is `docs/execution/plans/2026-12-19-framework-only-removals`. I read P, T, K and the base standards with `rtk proxy cat -n`, compared the actual hunks and inspected the patched homes. I used `rtk proxy python -X utf8 "$s/<driver>.py"` for the following scratch drivers. Each final driver exited 0. Their child results are separate.

| Driver | Command or procedure and result |
|---|---|
| `history`, `sweep` | Replayed `rtk proxy rg -F -n -- <literal> <P> <T>` with exits 0/1 and compared whole lines with multiplicity. Joined receipt, value and file:line to 45 updated and 15 confirmed-consistent hits. Used `rtk proxy rg --hidden -n -i` for paths, repeats, retired headings, standards, homes and product terms. Parsed `P:/zorivest/tools/_fw_hashdiff.py`:63–139,241–374 read-only. The ten mapped paths outside its exceptions match P:235–239. Applied the leak patterns to zero-context core diffs since `e387dec` excluding transcript files. Hits went from zero to the store fixture at `a9b03fc` on December 4, then all three files at `853bff3` on December 15. |
| `baseline` | Pristine `rtk proxy python -X utf8 scripts/refcheck.py` exited 1 with 38 unresolved references and 2 unclassified tools. `scripts/sanitize.py --verify` exited 2 with the raw slug in UPDATE-CHECKLIST, 22 model hits, one prose hit and the same reference/tool failures. `core/tools/validate_agent_files.py` exited 1 with 3/7 passed. Missing docs instructions cause two failures. The other two are missing Windsurf and Devin rules. With the draft and review copied, four record references raise 38 to 42 in this clone. |
| `baseline`, `negative` | Used `AGENT_MODEL_REGISTRY_HOME=P:/.agent`. K `post all` before edits exited 1. K `save` and `compare` were called in process with a size-only surrogate for tracked `.jsonl` files to avoid reading transcripts. Those paths were outside the byte check. Both returned no errors on the expected states. K `leaks` before and after WP-2, `apply` and `post` for WP-2 through WP-4 and `post all` exited 0. `rtk proxy git diff --stat` showed 22 files +253/−1384. `freeze` exited 0 and reproduced both artifacts byte for byte. |
| `negative`, `extra` | K `post` exited 1 on empty rules and unsafe lane text. K `apply` rejected the wrong start. K `leaks` accepted only the exact deliberate line and rejected changed and additional leaks. `compare` reported each of the vocabulary edit, issue register replacement, addition, deletion and line-ending change. It caught the missing tool, new role diagnostic, additional existing diagnostic and truncated baseline. Clean restoration gave zero errors. Pytest `-x` exited 1 with two outcomes missing. `-k template` exited 0 with two deselections. K rejected both. Isolated 33-node runs produced 33 refusals each for skip, xpass and xfail, and zero for 33 passes. |
| `close`, `ruling` | Used T:46–47 validator arguments with scratch records. C2 state/approval/K exits were 0/0/1 without ledger, 0/0/0 for matching round 1 and 0/0/1 for a round-2 recheck with a round-1 ledger. Matching round 2 passed. Stale receipt and missing verdict digest each exited 1. C1 validator/K gave 0/1 for one open AC and no ruling, 0/0 with AC-6 awaiting C4. Closed mode rejected the pending row. Missing metrics and draft final each exited 1. Simulated complete A and B both passed lint and final. Simulated Git output for a T-only plan commit and a land commit without final records yielded six and five missing-path errors respectively. No commits were made. |
| `target`, `extra` | `rtk proxy python -X utf8 scripts/tests/test_adoption_contract.py --case templates-installed`, `d9-no` and `d6` each exited 0 on the submitted patch. Standalone pytest selection exited 5. The amended fixture and checker results are below. Restored `post all` exited 0. K `_pytest` with the reader paths and `--collect-only` matched all saved reader IDs. `core/tools/lanes.py ownership-check --task` exited 1 with `ownership_bad:no_ownership`. `core/tools/run_parameters.py status --json` exited 0 with `policy_missing`. |
| `baseline`, `target` | `rtk proxy python -X utf8 -m pytest -q -p no:cacheprovider` on the separate files `test_orch_store`, `test_five_row_closeout`, `test_dual_row_format`, `test_gate_rule_docs`, `test_lanes_docs` and `test_plan_check_docs` exited 0 with 83, 89, 21, 8, 17 and 5 passes respectively. The K:75–86 node selections with `-ra` exited 1 before and after. The billing text is at the wrong line for the pin, 18 retained files reference removed tools, and retained collection has 18 errors. Four host skips reproduced. The leak node failed before and passed after. The additional clone hygiene failure reported `members.example.conf` line ends. I counted 13 CRLFs there and zero in the main copy. I did not execute the main-tree test. |

The saved full-base log and JSON give 7,678 passed, 4 skipped and 5 failed in 7,862 seconds. Its older JSON lacks `collect_skips`. The saved reader run gives 3,740 passed, 1 skipped and 3 failed in 2,258 seconds. These are historical totals, with every listed node accounted for. I did not run the full suite or claim a patched full result.

```json
{"schema_version":"evidence.v1","check_id":"r4-census","command":"rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r4/history.py","cwd":".","scope":"Both draft files and all round-four receipt/log pairs","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 plus round 4 draft","output":"61 receipts, 60 hits, 45 updated, 15 confirmed-consistent"}
```

```json
{"schema_version":"evidence.v1","check_id":"r4-adoption-negative","command":"rtk proxy python -X utf8 scripts/tests/test_adoption_contract.py --case templates-installed","cwd":".","scope":"Disposable clone missing the review template reference in create-plan","phase":"targeted","exit_code":1,"result":"fail","tested_state":"Scratch amendment 1f1cfd2168978e8fff5f74c006e42e8658971d1481bbf6ce5ff0ec4f41926d22","output":"REFUSE: core/.agent/workflows/create-plan.md missing .agent/templates/REVIEW-TEMPLATE.md"}
```

```json
{"schema_version":"evidence.v1","check_id":"r4-reader-selection","command":"rtk proxy python -X utf8 docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py tests C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r4/narrow readers","cwd":".","scope":"Same amendment, adoption runner plus five-row closeout","phase":"targeted","exit_code":0,"result":"pass","tested_state":"Scratch amendment 1f1cfd2168978e8fff5f74c006e42e8658971d1481bbf6ce5ff0ec4f41926d22","output":"readers: {'passed': 89}, known failures: 0. OK: tests"}
```

The last exit 0 demonstrates F7. The submitted patch digest after restoration was `c91ca2125fa517e0d4981117ebc12b2ccaa488c24cdacd03cd9278ecfd16d27f`.

### Verdict

`changes_required` — return F2 and F7 to `/plan-corrections` within the existing loop limits. Preserve the fixed negative cases and recheck the corrected digest. D-1 remains open. No work was applied to the main tree, no dispatch or ledger submission occurred and the originating repository was untouched.

🕐 Completed: 2026-12-19 15:33 (EST)

## Corrections Applied (2026-12-19, after round 4)

**Plan summary.** The corrections agent checked each open finding of round 4 against the files. All 8 are
confirmed. The patch, its digests, the checker, the plan and the task changed. D-1 is still open. The new patch
digest is `e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35`. S is `core/.agent/docs/emerging-standards.md` in the patched text.
Round 4 was the last round that the human allowed, so this text has had **no** review.

| Finding | Disposition | Correction |
|---|---|---|
| F2 | Confirmed, and wider than the three named rules | All retired entries were read again against the base. S now has 48 entries (9 process, 39 conditional) and 7 retired IDs, each with a named home that holds its rule. G26 also holds for a feature with domain-specific logic that has no help yet. G20b is the old dialogs meaning of G20, for each dialog and not only for forms. G38 asks again for an existing target and an authoritative source. G7, G12, G31, G33 and DT1 are back, with the project's own choice in place of the product's value. P1 holds the pager rule of G4, G9 the date format of G10, G31 the rule of G34, DT1 the rule of DT2. Every severity equals the base |
| F7 | Confirmed | Mechanism replaced. `PROGRAMS` in `check_gates.py` registers the two test files that are programs. `collect` and `tests` run their cases and store exit code and output. A case that fails is refused, and so is a test file that gives no test and is not registered. The cases are `wp1`, `templates-installed`, `d9-no`, `d6`, `profile-permissions` and `lane-gate`. `hd03` and `wp7` are left out: they read only old receipts of another plan and fail at the base too. `test_ps1_encoding.py` is red at the base, so its output must stay the same |
| F9 | Confirmed | `handoff` accepts A, or C with A as the interim text. B is refused with the reason |
| F4 | Confirmed | `next-project.md` runs the targeted check that the project registers, and its scan includes the test roots |
| F13 | Confirmed | The lifecycle summary points to G8. `PLAN-TEMPLATE.md` and row H1-4 have a route for a manual procedure: do it, record what was seen as `evidence.v1`, and let a command check the record. `create-plan.md` points to that section |
| F10 | Confirmed | The trade and tax issue examples are neutral. The claim of fewer review passes is gone from the skill and from `commands.md`. Where the history stays, the text names the originating project |
| F11 | Confirmed | P says that the numbers stay and the title of §4A changes. The template of S lists Low |
| F12 | Confirmed | The old size stands once, in the opening comparison. AC-3 points to the ID table without a count |

**Blast-radius census: 52 values swept (18 old, 34 new), 43 sites found, 32 updated, 11 confirmed
consistent.** The raw receipts are in `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/census-r5/`, one uncut file per value. They were made after the last text
change. "updated" means that the line is new or changed against the draft of round 4 and states the current value.

| Receipt | Value | Site | Disposition |
|---|---|---|---|
| `04-old.txt` | `1,276 lines` | implementation-plan.md:26 | updated: the opening comparison is the one home of the old size |
| `18-new.txt` | `22 files` | implementation-plan.md:32 | updated |
| `19-new.txt` | `293 lines` | implementation-plan.md:32 | updated |
| `20-new.txt` | `1,386` | implementation-plan.md:32 | updated |
| `21-new.txt` | `1,093` | implementation-plan.md:46 | updated |
| `22-new.txt` | `320 lines` | implementation-plan.md:26 | updated |
| `23-new.txt` | `1,276` | implementation-plan.md:26 | updated |
| `24-new.txt` | `become 48` | implementation-plan.md:169 | updated |
| `25-new.txt` | `(34)` | implementation-plan.md:166 | updated |
| `26-new.txt` | `(9)` | implementation-plan.md:164 | confirmed-consistent: the process rules did not change |
| `27-new.txt` | `(5)` | implementation-plan.md:145 | confirmed-consistent: it is the number of a lane rule, not a count |
| `27-new.txt` | `(5)` | implementation-plan.md:165 | confirmed-consistent: the tool server and API rules did not change |
| `28-new.txt` | `entries (7)` | implementation-plan.md:167 | updated |
| `29-new.txt` | `G20b` | implementation-plan.md:166 | updated |
| `30-new.txt` | `each kept rule of the ID table` | implementation-plan.md:197 | updated |
| `31-new.txt` | `Three plan review rounds` | implementation-plan.md:293 | updated |
| `32-new.txt` | `The title of §4A changes` | implementation-plan.md:183 | updated |
| `33-new.txt` | `readiness workflows` | implementation-plan.md:29 | updated |
| `34-new.txt` | `manual procedure` | implementation-plan.md:184 | updated |
| `35-new.txt` | `PROGRAMS` | implementation-plan.md:200 | updated |
| `36-new.txt` | `templates-installed` | implementation-plan.md:217 | updated |
| `37-new.txt` | `test_ps1_encoding.py` | implementation-plan.md:134 | updated |
| `38-new.txt` | `B is refused` | implementation-plan.md:272 | updated |
| `39-new.txt` | `If the human picks B` | implementation-plan.md:110 | confirmed-consistent: the stop is unchanged, and the checker now enforces it |
| `40-new.txt` | `C with A as the interim text` | implementation-plan.md:272 | updated |
| `41-new.txt` | `the choice B` | implementation-plan.md:220 | updated |
| `42-new.txt` | `11, 11 and 9 cases` | implementation-plan.md:220 | updated |
| `43-new.txt` | `also the ones that are programs` | task.md:43 | updated |
| `44-new.txt` | `check_gates.py tests` | task.md:43 | updated |
| `44-new.txt` | `check_gates.py tests` | task.md:49 | confirmed-consistent: the command is unchanged, and the mode itself now runs the programs |
| `45-new.txt` | `check_gates.py collect` | task.md:39 | confirmed-consistent: the command is unchanged, and the mode itself now runs the programs |
| `45-new.txt` | `check_gates.py collect` | implementation-plan.md:133 | updated |
| `46-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:200 | updated |
| `46-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:221 | confirmed-consistent: the list and the base result are unchanged |
| `46-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:253 | confirmed-consistent: the retry rule is unchanged |
| `46-new.txt` | `KNOWN_FAILURES` | implementation-plan.md:257 | confirmed-consistent: the amendment rule is unchanged |
| `47-new.txt` | `KNOWN_SKIPS` | implementation-plan.md:200 | updated |
| `47-new.txt` | `KNOWN_SKIPS` | implementation-plan.md:221 | confirmed-consistent: the list and the base result are unchanged |
| `47-new.txt` | `KNOWN_SKIPS` | implementation-plan.md:253 | confirmed-consistent: the retry rule is unchanged |
| `48-new.txt` | `3,744` | implementation-plan.md:218 | updated |
| `49-new.txt` | `3,740` | implementation-plan.md:218 | updated |
| `50-new.txt` | `points to G8` | implementation-plan.md:174 | updated |
| `51-new.txt` | `issue examples` | implementation-plan.md:174 | updated |

No hit (no site to judge): 00 `253 lines`, 01 `1,384`, 02 `1,131`, 03 `282 lines`, 05 `32 conditional`, 06 `(27)`, 07 `become 41`, 08 `Retired (9)`, 09 `Retired as entries (5)`, 10 `It goes when it only fixes`, 11 `A rule goes when it only fixes`, 12 `Two plan review rounds`, 13 `Item numbers and headings stay`, 14 `Review and correction workflows`, 15 `history table and one broker example`, 16 `11, 9 and 9 cases`, 17 `38 minutes`.

### Verification

| Check | Result |
|---|---|
| `lint_task_contract.py` on `task.md` | 13 rows, all fully checked |
| `apply`, `post`, `leaks`, `compare`, `freeze` in a fresh clone of `2122029` | As expected. `freeze` gives the same bytes |
| Wrong inputs for `compare`, `tests`, `approved`, `handoff` and `commit` | Each refused. New cases: the template reference removed from `create-plan.md` (the case of F7), a test file that gives no test, and the choice B |
| The known-red program at full scope on the patched clone | Accepted with the output of the base. Refused with another output and with no run |
| The 40 files of `readers.txt` on the patched clone | 3,744 tests: 3,740 passed, 1 known skip, 3 known failures. The 6 program cases passed (`rehearse5b/readers.txt`) |
| Full suite on a clone without the edits | Not repeated. The result of round 4 stands, because the base did not change |
| Full suite on the patched tree | Not run. Row C4 runs it |

**Verdict:** `corrections_applied`. The corrections agent does not approve its own work.

## Recheck (2026-12-19)

> **Intent Anchor**
> Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository.

**Workflow**: `/plan-critical-review`, round 5 after `/plan-corrections`  
**Agent**: Codex  
**Intent achieved**: yes, prospectively: executing the reviewed plan with its recommended D-1 option achieves the registered goal.  
**Verdict**: `approved`. No delivery finding remains. F14 is a non-blocking observation about inherited review tooling. This approves the plan; implementation has not started. D-1 remains the human's decision.

### Prior Pass Summary

Reviewed P (`implementation-plan.md`), T (`task.md`), K (`check_gates.py`), the complete patch, E (`artifacts/expected.json`) and `artifacts/readers.txt`. The branch and base are `main` and `2122029f567dfb6613e0e8dcbc8facd0acb811d0`. All 22 preimages matched independently. The reviewed patch digest is **`e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35`**. S below means `core/.agent/docs/emerging-standards.md`; references explicitly marked patched refer to the disposable clone, otherwise to the main-tree files. No evidence from another review was accepted as an independently executed result.

PR-6 was checked before reviewing the corrected content: all 52 raw receipt files were replayed against both current drafts. Their complete outputs and exit statuses matched; every one of the 43 hits has a matching per-site disposition (32 updated, 11 confirmed-consistent). The backticks surrounding `PROGRAMS` in one search do not change the identity of its disposition. No missing or truncated census remains.

| Finding | Prior Status | Recheck Result |
|---|---|---|
| F1 | Fixed | Still fixed. Patched S:62–80 rejects a successful empty response, missing per-surface evidence, a plan without Parity Gates, and a missing wiring checklist. G29 retains its original High severity. |
| F2 | Open, blocking | Fixed. Read all 1,276 base lines against all 320 replacement lines, including the retired entries' successors. A domain feature with no help now violates S:243–245; a clipped confirmation outside a form violates S:277–278; a broken help target or uncited definition violates S:303–304. G7/G12/G31/G33/DT1 are restored at S:280–309. All 48 retained severity values match the base, treating the dialog meaning of G20 as G20b. |
| F3 | Fixed | Still fixed. Patched `orchestrator.md`:68–71 and `execution-session.md`:125 require fresh reads of all due records before CL and after a plan commit. An older due handoff's unanswered question, an applicable grouping decision, or an unreadable due record stops the start. A handoff created later at C1 is not due yet. |
| F4 | Open, non-blocking | Fixed. The corrections write scope is the approved project's paths; its checks are static/targeted, including shared inputs, never the full gate. Patched `next-project.md`:87–98 now uses the registered targeted check and both source and test roots. The `src/` plus `spec/` counterexample no longer selects `tests/unit/` or excludes `spec/`. |
| F5 | Fixed | Still fixed. Blanked rule bodies and an added unsafe lane instruction are refused by exact postimage checks; reapplying WP-2 is refused at the preimage check. K:137–160, T:40–42. |
| F6 | Fixed | Still fixed. An actual new missing tool, a new prose-model diagnostic, an additional occurrence of an existing diagnostic, incomplete reports, and foreign additions/deletions/edits/line-end changes were detected. Restoring the files makes compare pass. K:178–270. |
| F7 | Open, blocking | Fixed. The original removed-template-reference counterexample now fails through the actual `tests` call even when all eight companion pytest tests pass. The program's nonzero exit is reported. Missing program results and an unregistered zero-test file are refused. Early termination, deselection, skip, xfail and xpass probes remain rejected by the applicable predicates. K:92–103,345–420. |
| F8 | Fixed | Still fixed. The two stock state commands can accept the synthetic header, but the added plan checker rejects it without the execution ledger. It also rejects round disagreement, a stale receipt and a verdict missing the reviewed digest. Matching round/receipt/verdict/digest fixtures pass. K:442–475, T:47,49. |
| F9 | Open, non-blocking | Fixed. An incomplete AC table, an open AC-6 at terminal closeout, missing metrics, draft final headers and incomplete simulated commits are refused. B is now refused for this patch; A passes. No synthetic ruling supplies actual human authorization. K:478–550, P:108–110,272–276. |
| F10 | Open, non-blocking | Fixed. The old registry-size assumption, unavailable TUI-skill reference, unqualified lint claim, product entity matrix, trade/tax issue examples and review-pass improvement claim are corrected. Patched `development-lifecycle.md`:663–667,785–800; `agentic-methodology.md`:128–139,241,269,501–502; `testing-strategy.md`:39,115–136; `pre-handoff-review/SKILL.md`:3–8; `commands.md`:202. Remaining retained examples have a declared, evidenced reason. |
| F11 | Open, non-blocking | Fixed. P:183 preserves step/item numbers while explicitly changing the title. Patched S:18 includes Low. The earlier contradictory C option, G19 history and deleted-item range remain corrected. |
| F12 | Open, non-blocking | Fixed. The old standards size has one home at P:26; AC-3 at P:197 references the ID table rather than restating its count. Exception membership remains in K; retry behavior remains in P:253–259. No conflicting live definition found. |
| F13 | Open, non-blocking | Fixed. Patched G8:143–147 covers shared schemas and retains check-before-regeneration. `development-lifecycle.md`:351 now points to that rule. `PLAN-TEMPLATE.md`:182–187 explicitly performs and records a manual D6 procedure before checking its evidence. `TASK-TEMPLATE.md`:121,180 and `create-plan.md`:679 agree on the trigger/skip; H1-4 admits the manual-evidence command. |

### Confirmed Fixes

**Preservation and removal.** The original standards file contains 55 entries, including two meanings of G20. The replacement contains 48: nine process entries and 39 conditional entries. The seven retired IDs are accounted for at patched S:320: M4 in runtime activation (`testing-strategy.md`:219–226), G4 in P1, G10 in G9, G32 in G30, G34 in G31, UX1 in G21 and DT2 in DT1. I compared their behavioral obligations, rather than treating counts or the retirement note as proof. In particular, the retained rules still cover stripped schema fields, destructive tool registration plus confirmation, tool discoverability, filtered totals and reachable pages, archived lookups, mutation errors, valid defaults, unsaved work, shared mocks, real interaction tests, GUI E2E and real-binary PTY evidence. Product component paths, particular colors/formats and incident histories can be removed without requiring an adopter to inherit those choices.

The homes outside S were also opened: `core/AGENTS.md` Testing/TDD and Validation Pipeline; `tdd-implementation.md`:15–29; both corrections workflows Step 6; `human-decision-protocol.md` §§2–6; `core/GUARDRAILS.md`:29–39; and patched `testing-strategy.md`:219–226. They retain intended Red failures, independent approval, researched decisions, verified authorization and building compiled outputs before testing them. No replacement grants a hook, status notice or lane authority to clear the human's gate.

**D-1.** P:98–110 fairly discloses A's manual-check risk, B's lost control, and C's separate port cost. C uses A as interim text; B stops and requires a changed patch and another review. The meaning of a typed proceed is visible at P:89–96. No answer or elapsed time clears the decision. This review does not choose an option, mark D-1 resolved or authorize implementation.

**References and residual product text.** Searches included hidden core docs and the relevant Python/YAML/JSON consumers, heading slugs, retired IDs, the three removed tool names, templates, MANIFEST, registry and validator consumers. No remaining live core reference to a removed standards heading, the old lane-fill heading or the removed tools was found. The remaining G4 occurrences outside the retirement note are Mermaid node IDs. The absent originating GUI indexes were already excluded by MANIFEST; the revised planning step preserves E2, G25 and G29 instead of depending on those files. The product-domain hits in the patched docs are an expressly retained research example and a generic capability example, not a live product layout or inventory claim. P:228–234 states the relevant exclusions; the FW/carry-over instructions remain pinned by the focused closeout tests.

The originating drift-check mapping was read without execution or modification. Its mapped files and accepted-divergence table support the ten-file warning at P:236–240. That is a handoff risk, not a task to change the originating repository.

**Actual false-pass recheck.** The focused reader probe selected the adoption program's `templates-installed` case plus `test_gate_rule_docs.py`. The intact state passed: eight pytest tests and one program case. In the clone I removed the workflow's review-template reference and froze the scratch amendment, so a postimage mismatch could not be the reason for refusal. Pytest still passed all eight tests; the `tests` command nevertheless refused the failed program. Restoring the files restored the submitted digest. This directly closes F7 rather than merely proving that its new function exists.

### Remaining Findings

| ID | Severity | Blocking | Kind | Finding | File:Line | Recommendation | Status |
|---|---|---|---|---|---|---|---|
| F14 | Medium | no | behavior | Subject: review-scaffolding. The unchanged closeout parser reads the first historical Findings table, so this append-only recheck produces a state receipt with eight original blockers despite the current dispositions. Its approved-state command then refuses the review. This is outside the removal plan and does not change the structured round-five approval. | `core/tools/validate_closeout_artifacts.py`:333–355,528–584 | In separate tooling maintenance, make rolling-review parsing honor current recheck dispositions while retaining history. Preserve the earlier sections here as explicitly required. | open |

The observed commands were the stock validator with `--review-state-only` and then `--approved-state-only`, the actual current canonical review path, expected mode `plan`, the expected target plan, `--max-review-rounds 5`, and a scratch `--output` / `--review-state-receipt`. They exited **0** and **1** respectively: the producer reported round 5, verdict approved, open findings 8; the consumer refused those historical rows. This result was reproduced before recording F14, not inferred from source alone. The parser is unchanged by this patch. User-directed preservation of every earlier section prevents updating the original table, so no history was rewritten to make this unrelated check green.

No new material delivery regression was demonstrated. Applying the Materiality Gate, I did not reopen corrected predicates through deeper variants of the same missing-deliverable class or elevate this inherited scaffolding limitation to a delivery blocker.

### Checklist Results

All manual observations below were performed by Codex, with null exit code. Driver exit 0 means that its asserted positive/negative observations completed; child refusals are reported separately. Commands below are the actual commands or driver entrypoints used. Each shell invocation used RTK; evidence commands used unfiltered redirection, immediate exit capture, receipt read and propagation. Bounded source reads used `rtk read`, `rtk rg` or line-numbered `rtk proxy python -X utf8 -c ...`.

Let `$s` denote `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r5`; the actual drivers were invoked by absolute path, e.g. `rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r5/census.py`. All test and checker runs took place in its clone(s), with `AGENT_MODEL_REGISTRY_HOME=P:/.agent`. The full suite was never run.

| Check | Result | Command or observed procedure | Exit | Decisive evidence |
|---|---|---|---|---|
| PR-1 / sweep 1 | pass | Compare P:72–85,141–200,268–276 with T:38–50 | null | Same WP membership, main-tree execution route, 13-row dependency order and closeout outputs; no impossible C1/C4 ordering. |
| PR-2 / sweep 2 | pass | `rtk proxy python -X utf8 $s/bootstrap_review.py`; inspect headers, task rows and matching handoff names | 0 | Base/branch match; all 22 preimages match; both drafts remain unstarted, with no implementation handoff or execution review. |
| PR-3 / sweep 3 | pass | `rtk proxy python -X utf8 $s/sweep.py` | 0 | Task lint: 13 fully checked rows, ten columns, dependencies resolve and are acyclic. |
| PR-4 / sweeps 4,8 | pass | `rtk proxy python -X utf8 $s/reader_probe.py`; `rtk proxy python -X utf8 $s/close.py` | 0 | Missing program work is refused; terminal evidence and approval cases have runnable positive and negative paths. Invoked scripts exist; later handoffs/receipts are declared outputs. The separately owned watchdog test is absent only in the clean clone and is not this plan's executable dependency. |
| PR-5 / sweep 6 | pass | Trace P:193–200,278–355 through the original rules, successors and cited protocol | null | Each AC has a source; D-1 A remains conditional on the human's ruling. No external factual premise is needed to implement these local changes. |
| PR-6 | pass | `rtk proxy python -X utf8 $s/census.py` | 0 | 52 receipts, 43 hits, 43 dispositions; no output, exit or site mismatch. One project handoff and two rolling reviews are named. |
| PR-7 / sweep 7 | pass | Read P:224–240 against the protocol, MANIFEST, template consumers and tests | null | No unscheduled MEU deferral. Controls, examples, pinned FW text and originating-repository writes have substantive bases. |
| PR-8 | pass | `rtk proxy python -X utf8 $s/final_probes.py`; `rtk proxy python -X utf8 $s/reader_probe.py`; `rtk proxy python -X utf8 $s/close.py` | 0 | Traced task calls to git apply, postimage checks, complete gate reports, pytest recorder, standalone programs and target-bound approval. Concrete negative oracles now refuse missing work and mismatched states. |
| PR-9 / sweep 9 | pass | Read both drafts and compare the 52 replayed literal/term searches with K/E definitions | null | Counts/exception lists use named homes; no competing live set, threshold or retry rule found. |
| DR-1 | pass | `rtk proxy python -X utf8 $s/probe.py apply` | 0 | All scoped applies/post checks pass. Actual diff: 22 files, 293 insertions, 1,386 deletions. Freeze reproduces the patch and E byte for byte. |
| DR-2 | pass | `rtk proxy python -X utf8 $s/sweep.py`; inspect every resulting product/retired-term hit | 0 | No undisclosed live product-only rule found; remaining example/historical uses have stated reasons. |
| DR-3 | pass | `rtk proxy rg --hidden -n -i -g '*.md' -g '*.yaml' -g '*.py' -g '*.json' -g '!external-keys.md' -g '!tokens.yaml' 'emerging-standards\.md#|orchestrator\.md#lane|lane.fill|ask_ledger|ready_list|gui-element-compliance-check|gui-element-system-decisions|mcp-tool-standards|test-infrastructure-standards|openapi-drift-check' core` in patched clone | 1 | No match. Supplemented with the ID census and manual inspection of MANIFEST, registry, template and validator consumers. Exit 1 here is the observed empty search, not a command failure. |
| DR-4 | pass | `rtk proxy python -X utf8 $s/final_probes.py`; `rtk proxy python -X utf8 $s/reader_probe.py`; read the earlier mutation receipts | 0 | New diagnostics/multiplicity, exact planted-line exceptions, foreign changes, unrun programs, zero-test files, interrupted/deselected runs and non-proving outcomes are refused. |
| DR-5 | pass | `rtk proxy python -X utf8 $s/close.py`; inspect source/call chain and evidence records below | 0 | Reproducible command, scope and child result are distinguished; synthetic fixtures are labelled and never used as actual authorization. |
| DR-6 | pass | Compare patched lane, standards, API-spec and correction instructions against their external homes | null | Human gates remain fail-closed; shared schemas and manual D6 checks have consistent routes; static/targeted versus post-approval full ordering is preserved. |
| DR-7 | pass | `rtk proxy python -X utf8 $s/known_base.py`; `rtk proxy python -X utf8 $s/collect_readers.py`; inspect baseline receipts | 0 | Reproduced all three listed failures and clone hygiene on both states; encoding program output identical. Independently collected 3,744 nodes in 39 files, plus six registered program cases for the fortieth reader. Historical totals are identified as historical below. |
| DR-8 | pass | Inspect P:207–222,246–259 and T:C4 | null | No claim of implementation or patched full-suite success. Full gate stays after independent implementation approval. |

### Commands and observed results

- **Baseline/application:** `rtk proxy git clone --quiet --no-hardlinks P:/agentic-framework <scratch clone>` exited 0. `probe.py baseline` ran K save in-process with a read-scope exclusion described below. Actual gate exits were refcheck **1**, sanitize **2**, agent-files **1**. The latter passed 3/7 checks: two missing-docs-instructions checks, missing Windsurf rules and missing Devin rules caused four failures. Refcheck had 38 pre-existing unresolved references plus four from the copied plan/review, and two unclassified tools. Sanitize also had the raw slug in UPDATE-CHECKLIST, 22 model-name hits and one prose-name hit. `probe.py apply` exited 0: WP-2, WP-3, WP-4, their post checks, leaks before/after, final compare and byte-identical freeze all passed.
- **Negative checks:** `probe.py negative` detected blank rules, unsafe lane text, reapplication and foreign edit/add/delete. Its first line-ending fixture made no change because that clone file already had CRLF; that driver stopped with exit 1. `probe.py negative2` corrected the fixture and detected the line-ending change, all three cut reports and the actual missing tool. It stopped with exit 1 at a scratch driver's whitespace-sensitive diagnostic lookup. `final_probes.py` corrected that lookup and exited 0: additional existing refcheck/sanitize diagnostics, the actual new prose-model finding, changed/additional planted lines, and clean restoration behaved as expected. These two driver failures were scaffolding errors, not checker refusals or findings against the plan; their output was retained, not counted as a successful run.
- **Reader correction:** `reader_probe.py` exited 0. The actual narrowed `tests` path returned no errors with eight passing pytest tests plus its program, then returned `program exit 1: ... --case templates-installed` when the reference was removed, despite eight passing pytest tests. It also observed refusal of an unregistered file with no tests, seven missing outcomes after `-x`, seven deselections after `-k`, and skip/xfail/xpass outcomes. The unchanged known-red program record is accepted; changed output or no run is refused. Scratch amendments were restored to the submitted digest.
- **Direct focused tests:** `target.py` exited 0. It ran individual files using `python -X utf8 -m pytest -q -p no:cacheprovider --basetemp <scratch> <file>`: `test_five_row_closeout.py` **89 passed**, `test_dual_row_format.py` **21 passed**, `test_gate_rule_docs.py` **8 passed**, `test_plan_check_docs.py` **5 passed**. No full test suite ran. Direct adoption cases `wp1`, `templates-installed`, `d9-no`, `d6` each exited 0. `profile-permissions` and `lane-gate` were inspected, not rerun; the latter creates fixture commits. No commit, branch, worktree, Git configuration change or agent/model dispatch was performed.
- **Base failures:** `known_base.py` exited 0 after observing pytest child exit **1** on both pristine and patched clones for the three `KNOWN_FAILURES` nodes and `test_fleet_win_ci.py::test_kit_hygiene`. The first three fail for the claimed billing-line pin, retained references to removed tools, and retained-test import/collection errors. Hygiene names `members.example.conf` and `line_ends`; it has 13 CRLFs in the clone and zero in the main copy. No main-tree test was run. `test_ps1_encoding.py` exited **1** before and after with identical output naming the same 17 BOM-less non-ASCII files.
- **Historical aggregates:** I recounted the stored JSON, rather than rerunning its suites: full base has **7,687 outcomes = 7,678 passed + 4 skipped + 5 failed**, with the stated five failure IDs; the saved reader run has **3,744 outcomes = 3,740 passed + 1 skipped + 3 failed**. The current independent reader collection matches 3,744 nodes; its 39 pytest-producing files and one registered adoption program account for all 40 reader paths. The four Windows skip conditions and the program registry were checked against their files. Historical pass/timing totals are not presented as fresh independent executions. The patched full result remains unobserved and belongs to C4.
- **History and origin:** `rtk proxy git show -s --format='%h %cs %s' a9b03fc 853bff3` exited 0 and confirms December 4 and December 15 respectively. The baseline leak failure names exactly the three expected files; after WP-2 it passes. The upstream mapping was inspected read-only. Nothing was written in the originating repository or shared agent home.

**Review limits and evidence scope.** No secrets or JSONL transcript contents were opened. To honor that restriction, the in-process save/compare probe replaced K's `others()` only for this review with the same raw-byte hash operation on permitted paths and an explicit unread sentinel for eight JSONL paths. Those eight paths were outside the byte-level observation; they were not certified unchanged by hashing. The shipped checker itself was not edited. Reader collection additionally used a scratch audit hook that refuses transcript/secret reads; it collected successfully. The complete standalone `collect` command and the complete reader/full test runs were not executed, since they include unnecessary fixture actions or large suites. This is a plan approval, not execution evidence for AC-5/AC-6.

```json
{"schema_version":"evidence.v1","check_id":"r5-census","command":"rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r5/census.py","cwd":".","scope":"Both current plan drafts and every round-five census receipt/log pair","phase":"static","exit_code":0,"result":"pass","tested_state":"2122029 plus submitted round-five plan artifacts","output":"52 receipts, 43 hits, 43 dispositions; errors: []"}
```

```json
{"schema_version":"evidence.v1","check_id":"r5-reader-negative","command":"rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r5/reader_probe.py","cwd":".","scope":"Disposable clone; adoption templates-installed case plus gate-rule-docs pytest file; missing template reference in a frozen scratch amendment","phase":"targeted","exit_code":0,"result":"pass","tested_state":"Scratch amendment ba5b2139dff2b571b57228f3ae027a975519b31071a86ba2a453daef9d6efc00, subsequently restored","output":"Intact: eight pytest tests and one program pass. Mutated: eight pytest tests pass, program exit 1 names the missing review-template reference, and K.tests refuses. Submitted digest restored."}
```

```json
{"schema_version":"evidence.v1","check_id":"r5-closeout-negative","command":"rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r5/close.py","cwd":".","scope":"Synthetic review, ledger, verdict, handoff and commit-output fixtures in disposable clone only","phase":"targeted","exit_code":0,"result":"pass","tested_state":"Submitted patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35","output":"Missing ledger, mismatched round, missing digest, stale receipt, incomplete AC evidence, pending terminal AC-6, choice B, missing metrics and draft final headers refused. Matching review state and closed A fixtures pass. Six and five missing paths found in simulated incomplete plan/land commits. No actual commits or human rulings."}
```

```json
{"schema_version":"evidence.v1","check_id":"r5-focused-tests","command":"rtk proxy python -X utf8 C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/review-r5/target.py","cwd":".","scope":"Individual five-row-closeout, dual-row-format, gate-rule-docs and plan-check-docs test files in patched clone","phase":"targeted","exit_code":0,"result":"pass","tested_state":"2122029 plus submitted patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35","output":"89 + 21 + 8 + 5 = 123 passed; each child exit 0. No full suite run."}
```

### Verdict

`approved` — the corrected patch preserves the portable obligations while removing the identified product-only instructions and unavailable-tool references. The earlier missing-deliverable false passes are closed by observed negative checks. All thirteen prior finding IDs are resolved; none was renumbered. F14 records the inherited rolling-review parser limitation as non-blocking review scaffolding. No new material blocker was found. D-1, execution authorization and any future commit direction remain with the human. The plan and patch remain unapplied in the main working tree.

