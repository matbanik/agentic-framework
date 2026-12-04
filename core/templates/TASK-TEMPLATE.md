---
project: "{YYYY-MM-DD}-{project-slug}"
source: "docs/execution/plans/{YYYY-MM-DD}-{project-slug}/implementation-plan.md"
meus: ["{MEU-ID-1}", "{MEU-ID-2}"]
status: "in_progress"
template_version: "2.7"
stop_gate: "armed"  # optional: "armed" | "released:<round-cap|reviewer-unavailable|human-gate|handback|done>" (tools/stop_gate.py)
run_parameters:  # optional (v2.4): the block create-plan.md Step 0 resolves; absent = the earlier rules
  schema: run-parameters/1
  decisions: "{hdp | human-all}"
  commit_plan: "{true | false}"
  exec_after_plan: "{true | false}"
  commit_exec: "{true | false}"
  push: never
  tightened_from: "{none | grouping | plan}"
  authorization: "{the authorization/1 block from Step 0 | {schema: manual}}"
bound_sessions: []  # written by tools/run_parameters.py bind --plan, never by hand
review_limits:  # optional (v2.5): equal to the plan's block; absent = .agent/review-limits.json
  schema: review-limits/1
  plan_rounds: "{integer >= 1}"
  execution_rounds: "{integer >= 1}"
  plan_tokens: "{integer >= 1 | off}"
  execution_tokens: "{integer >= 1 | off}"
  basis: "{repo | tightened | loosened}"
---

# Task — {Project Title}

> **Project:** `{YYYY-MM-DD}-{project-slug}`
> **Type:** {Infrastructure/Docs | Domain | API | GUI | MCP}
> **Estimate:** {N files changed}
>
> **v2.4 — run parameters.** The optional `run_parameters` block (`create-plan.md` Step 0) adds
> the `PC` row (commit the approved plan, `create-plan.md` §5d), the `COMMIT` row and the H2-6
> finalize row. The H2-5a seal row is gone: the final audit and the seal are terminal steps, not
> rows. `[x] n/a` is valid for `PC` under `commit_plan: false` and for `COMMIT` under
> `commit_exec: false`. A task without the block keeps the earlier rules.
>
> **v2.5 — review limits.** The optional `review_limits` block (`create-plan.md` Step 0) equals
> the plan's and sets the plan and execution review loops' round and token limits; a task
> without it takes `.agent/review-limits.json` (the ledger's constants when the file is
> absent), as before. `{configured-cap}` in H1-7a and H1-7b is the execution loop's round cap
> as the ledger holds it: copy it from `python tools/review_ledger.py state --loop-id
> exec-{YYYY-MM-DD}-{project-slug}` (its base budget plus every `continue` grant). The final
> audit reads the same value.
>
> **v2.6 — the lane route.** The Lane Ownership section is the default for a plan that runs in an
> executor worktree. The start procedure is `executor_worktree.py create <slug>` with `--lane-plan`.
> In a lane plan, H1-3, H2-3, H2-3a and H2-3b write integration requests in the handoff and do
> not edit the junction files. H2-3c names the lane route first. A task written on v2.5 keeps
> its rules.
>
> **v2.7 — the scratch clone route.** The Lane Ownership section is the default for every plan.
> The start procedure is `executor_worktree.py clone <slug>` (the `CL` row). The `AP` row applies
> the clone diff to the main tree after the targeted checks. H1-2 runs the full gate in the
> gate candidate, and the land of the packet batch runs `tools/commit_batch.py` with `--gated`.
> H2-3c names the clone route first, then the lane route of a lane in flight. A task written on
> v2.6 keeps its rules.

## Context Tool Decision

```yaml
context_tool_decision:
  phase: planning | execution | planning_and_execution
  eligible_tools: [graphify, graphify-research, headroom]
  decision: use | accepted_loss | not_applicable
  eligibility_basis: "{specific graph/payload/scope evidence}"
  human_message_reference: "{USER_EXPLICIT date/summary; null only for not_applicable}"
```

## Lane Ownership

This section is the default for every plan. It is no longer optional for a plan that runs on the main tree. `create-plan.md` Step 4 writes the section and checks it with `tools/lanes.py ownership-check --task <task.md>` before the plan review. Only a task with this section can be claimed as a lane: `tools/lanes.py claim` refuses `no_ownership` without it.

The start procedure, run from the main tree before the first MEU row, is `executor_worktree.py clone <slug>` (the `CL` row, `execution-session.md` §4, Scratch clone). The clone has no branch and claims no lane. The `owns` list bounds the paths that the `AP` row writes to the main tree. A lane in flight keeps the procedure that made it.

Each entry is a repository-relative exact path, or a directory prefix with a trailing `/`. Do not use globs, absolute paths, drive letters, backslashes, `.` or `..`. An `owns` entry and a `must_not_touch` entry must not overlap. A junction file (the `junction_files` list in `.agent/credits/worktree.json`) never goes in `owns`: the integrator edits it, and the lane files an integration request in its handoff.

```yaml
owns:
  - src/example/
  - tests/test_example.py
must_not_touch:
  - .agent/context/
```

## Task Table

> Classify every validation command through PROFILE D6 (D6_ADOPTER_ARGV) and
> [`.agent/docs/output-evidence-policy.md`](../docs/output-evidence-policy.md).
> D6 defines static/targeted/fresh full stages and complete input identity.
> Do not require `rtk` or `uv`. Redirect every process stream to `{{RECEIPTS_DIR}}`.
>
> **Handoff set:** product projects name one
> `.agent/context/handoffs/{date}-{project-slug}-{MEU-ID}-handoff.md` per MEU in the
> deliverable rows. Non-product `meus: []` projects name one project handoff at
> `.agent/context/handoffs/{date}-{project-slug}-handoff.md`. The rolling project
> review filename remains `{project-folder}-implementation-critical-review.md`.
>
> Column schema: **Depends on** = `depends_on`, **Context strategy** =
> `context_strategy`, **Durable outputs** = `durable_outputs`, and optional
> **`builder_model`** (10-column tables). Legacy 9-column tables remain valid.
> `builder_model` names a **capability class** — `builder` for mechanical rows,
> `coordinator` for rows needing the dependency graph, `verifier` for read-only
> validation. Never a model slug and never `auto`; resolve the class instead
> (`Resolve-AgentModel -Class builder -Harness <harness> -Project <project-root>`), because which snapshot
> serves a class is the live registry's business (see `.agent/INSTANTIATE.md`)
> and changes without touching this plan.
> `architect` is reserved for its own shape and is never a builder.

| # | Task | Owner | Deliverable | Validation | Depends on | Context strategy | Durable outputs | builder_model | Status |
|---|---|---|---|---|---|---|---|---|---|
| PC | Commit the approved plan (`create-plan.md` §5d): the plan folder, the plan-critical-review handoff and the grouping tracker row, from the `PC` manifest, as one `docs(plan): …` commit through `tools/commit_batch.py` under the verified `plan_commit` grant. Runs once, after the final plan-review `approved`; a failed `PC` blocks row 1. `[x] n/a` under `commit_plan: false`. | orchestrator | Plan commit (or the n/a basis in this row) | `{commit_batch.py command for the PC manifest}` | — | shared | Commit SHA in this row | `coordinator` | `[ ]` |
| CL | Make the scratch clone (`execution-session.md` §4, Scratch clone): run `executor_worktree.py clone <slug>` from the main tree and record its `clone_ready <path> parent=<sha>` line. Edit and run the targeted checks only in the clone. A lane in flight records `[x] n/a` with its worktree path. | orchestrator | The clone path and parent in this row | `python tools/executor_worktree.py clone {slug} *> {{RECEIPTS_DIR}}/clone.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/clone.txt; exit $code` | PC | shared | The `clone_ready` line in this row | `coordinator` | `[ ]` |
| B | Base state in the clone (the row helpers, `tools/RowHelpers.psm1`): run the plan's guard tests with `Invoke-GuardSplit`, then `Add-BaseFail`. A test that is red twice goes to `base-fail.txt` with its failure line. A test that is red one time goes to `intermittent.txt` with both receipts. A plan with no guard tests records `[x] n/a` with the reason. | tester | `base-fail.txt` and `intermittent.txt` in the receipts folder | `pwsh -NoProfile -Command 'Set-Location {clone}; Import-Module ./tools/RowHelpers.psm1 -Force; $s = Invoke-GuardSplit -Python {python} -Guards (Get-Content {guards file}) -Receipts {temp root outside the receipts folder} -WorkersEnv {{PROJECT_NAME_UPPER}}_PYTEST_WORKERS -Phase B; Add-BaseFail -Split $s -Python {python} -Out {{RECEIPTS_DIR}}/{slug}/base-fail.txt' *> {{RECEIPTS_DIR}}/{slug}-row-B.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/{slug}-row-B.txt -Tail 20; exit $code` | CL | shared | The `base_fail=<n> intermittent=<m>` line in this row | `verifier` | `[ ]` |
| 1 | {first implementation task} | coder | {deliverable} | `{exact command}` | B | shared | {durable repository artifact} | `builder` | `[ ]` |
| 2 | {second implementation task} | coder | {deliverable} | `{exact command}` | 1 | compact_continue | {durable path; compact then re-read task + this output} | `coordinator` | `[ ]` |
| ... | ... | ... | ... | ... | ... | ... | ... | ... | ... |
| AP | Apply the clone diff to the main tree after the targeted checks pass (`execution-session.md` §4, Scratch clone): run `git -C <clone> add -N` for each new file, write `git -C <clone> diff <parent>` to a patch in the receipts folder, check that each patch path is in `owns` and that no target in the main tree differs from `<parent>` (`patch_target_dirty`), then run `git apply --check` and `git apply` in the main tree and check that each file's main-tree bytes equal its clone bytes (`patch_bytes_differ`). A lane in flight records `[x] n/a`. | coder | The main tree holds the clone's changes | `{exact apply command from implementation-plan.md}` | {last implementation row} | shared | The patch path and its applied file list in the handoff | `coordinator` | `[ ]` |
| `FW` | Framework port, when it applies. When the plan changes no file that the framework repository also carries, record `[x] n/a` with that reason. Otherwise prepare the port: make a scratch clone of the framework repository at its `main` with a detached `HEAD`, and record its parent. Write the Red tests, then the port. Run the framework tests, the project-name and path census, and the sanitize and refcheck checks. Save `artifacts/fw/<slug>-framework-port.diff` and prove that it applies to the recorded parent. Do not commit to the framework repository: that commit waits for a typed direction from the user. A plan may split this row into sub-rows, and C1 then depends on the last one. | coder | The port diff and its apply proof, or the n/a reason | `{exact framework port check command from implementation-plan.md}` | AP | compact_continue | `artifacts/fw/<slug>-framework-port.diff` and the apply receipt; compact_continue fallback | `coordinator` | `[ ]` |
| C1 | **Handoff and result record** (the legacy rows H1-1, H1-3, H1-4, H1-5, H1-6 and H1-6a). It runs the checks F-02, F-03, F-04, F-05, F-06 and F-07, and the sweeps S-1, S-3 and S-8 (`execution-session.md` §4b). F-02: re-read this `task.md` and prove that no implementation row is open. F-03: for product MEUs, update, render and check the MEU status and the current focus; for `meus: []`, prove the product-state no-op. A lane plan does not edit the junction files: it writes one `meu-status` integration request per MEU in its handoff. F-04: when `packages/api/` changed, check the OpenAPI drift and regenerate only on detected drift; otherwise record the skip basis. F-05: read the handoff template and the deterministic latest peer handoff. F-06: write the complete evidence handoff set. F-07: prove that each plan AC is in the handoff AC table. The handoff also holds one worker line for the sweeps S-4, S-5 and S-7, which C2 runs. | orchestrator | The canonical handoff set, with the task-state pass and the complete AC table | `python tools/validate_closeout_artifacts.py --handoff {handoff-file} --plan {plan-file} *> {{RECEIPTS_DIR}}/handoff-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/handoff-check.txt; exit $code` | FW | compact_continue | Canonical handoff(s); compact_continue fallback | `coordinator` | `[ ]` |
| C2 | **Worker review** (the legacy rows H1-7, H1-7a and H1-7b). It runs the checks F-08, F-22 and F-23, and the sweeps S-4, S-5 and S-7. F-08: dispatch the independent reviewer under EGRESS_PRECEDENCE and loop the corrections within the ledger limits, to approval or to the round cap. The review reads the targeted receipts of each round and the C1 handoff; it needs no full gate before approval. A red of the C4 full gate that needs a fix of own code comes back to this row as a new round. F-22: parse the current review to its target-bound state. F-23: require the approved current review state and the matching ledger verdict. The implementer never authors the verdict. | reviewer dispatch / coder corrections | Rolling implementation review with target-bound approval | `{exact authorized dispatch command with preserved exit}`, then `python tools/validate_closeout_artifacts.py --review {review-file} --review-state-only --expected-review-mode execution --expected-target-plan {plan-file} --max-review-rounds {configured-cap} --output {{RECEIPTS_DIR}}/review-state.json *> {{RECEIPTS_DIR}}/review-state-check.txt; $code=$LASTEXITCODE; if ($code -ne 0) { Get-Content {{RECEIPTS_DIR}}/review-state-check.txt; exit $code }; python tools/validate_closeout_artifacts.py --review {review-file} --approved-state-only --review-state-receipt {{RECEIPTS_DIR}}/review-state.json --expected-review-mode execution --expected-target-plan {plan-file} --max-review-rounds {configured-cap} *> {{RECEIPTS_DIR}}/exec-review.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/exec-review.txt; exit $code` | C1 | isolated | Rolling review; durable findings; compact_continue fallback | — | `[ ]` |
| C3 | **Reflection** (the legacy rows H2-1, H2-2, H2-3, H2-3a, H2-3b and H2-4). It runs the checks F-09, F-10, F-11, F-12, F-13 and F-14, in this order. F-09: read the reflection template, the schema and the deterministic latest peer reflection. F-10: write the full reflection with the review churn and the Instruction Coverage YAML; its Decisions Log lists only the reversible choices that the agent made without asking (protocol §6). F-11: append and verify the metrics row; a lane plan writes it as a `metrics-row` integration request in its handoff. F-12: when `grouping_source` is set, mark this session's row terminal in that grouping file and name the next session (`session-grouping.md` §Output); otherwise record the no-op basis. F-13: when a session MEU resolves a tracked issue, close it through `tools/issue_triage.py` and regenerate the markdown; otherwise record the no-op basis. A lane plan writes the `grouping-cursor`, `ki-close` and `ki-file` integration requests in its handoff. F-14: run both closeout validators with `--stage structural` while this row is open (pending set `{C3, C4, C5}`). | orchestrator | `docs/execution/reflections/{date}-{project-slug}-reflection.md`, the metrics row, the tracker and known-issue updates (or their no-op bases) and the structural pass | `python tools/validate_closeout_artifacts.py --reflection {reflection-file} --reflection-template .agent/templates/REFLECTION-TEMPLATE.md --reflection-schema .agent/schemas/reflection.v1.yaml --decision-source {plan-file} --decision-source {handoff-file} --decision-source {grouping-file} --decision-source .agent/context/known-issues.yaml --decision-issue {issue-id} *> {{RECEIPTS_DIR}}/reflection-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/reflection-check.txt; exit $code` | C2 | compact_continue | Reflection and the structural pass in the handoff; compact_continue fallback | `coordinator` | `[ ]` |
| C4 | **Candidate** (the legacy rows H2-5, H1-2 and H1-6b). It runs the checks F-17, F-15 and F-16, in this order, and the sweep S-2. F-17: draft the commit manifest and the conventional messages (no AI attribution trailer). Run both closeout validators with `--stage readiness` while this row is open (pending set `{C4, C5}`). F-15: run the registered verification plan. The blocking full gate runs once, on the final candidate, in the `gate-candidate` checkout `{{PROJECT_ROOT}}-wt/.gate-candidates/{slug}`: from the main tree, run `executor_worktree.py gate-candidate {slug} --packet {batch}`, then run the full gate there. The gate writes `gate.json` in its run folder with the marker's `candidate {parent, tree, batch_sha256}`. `quiet_busy` is an ordering wait (`execution-session.md` §Wait records). F-16: verify the fresh full evidence against the independently obtained current D6 identity; rerun the D6 full gate when the inputs changed or the evidence is missing. A red of the full gate that needs a fix of own code goes back to C2 as a new round. | tester | The manifest draft, the full-gate summary and the fresh full evidence in the handoff | `{exact full gate command(s) from implementation-plan.md}`, then `python tools/durable_evidence.py {handoff-file} --require-full --expected-state {actual-state} *> {{RECEIPTS_DIR}}/full-evidence-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/full-evidence-check.txt; exit $code` | C3 | shared | Durable gate observations and the commit-message draft in the handoff | `coordinator` | `[ ]` |
| C5 | **Land** (the legacy rows COMMIT, H2-3c and H2-6, and the final audit and seal). It runs the checks F-19, F-18, F-20 and F-21, in this order. F-19: commit the batch through `tools/commit_batch.py` from the C4 manifest with `--gated {C4 run dir}`, in `COMMIT_RULE` order (`test:` red files, one `feat`/`fix` per MEU, `docs(build-plan):`, the closeout `docs(<slug>):`); it verifies the count and the order and rejects an AI attribution trailer. A `c5` plan has no `run_parameters` block, so it commits under the user's standing commit grant or a typed direction. Never push. F-18: after the packet is in `main`, run `executor_worktree.py remove <clone>` from the main tree, which refuses `worktree_bad:unlanded` while a changed path is not in `main`. A lane project lands on the H2-3c route of the path back. `land_fail:busy:<pid>`, `op_busy` and `parent_moved` are ordering waits. F-20: finalize. In both `task.md` and `implementation-plan.md`, write this row `[x]`, `status: "complete"` and `stop_gate: "released:done"`, and commit those two files as the finalize packet. F-21: run the Terminal steps below: the final audit and the seal, or, for a plan with no `run_parameters` block, the completion predicate that they name. Nothing after this row edits `task.md`. | orchestrator | Landed main tree, the clone removed and the finalized plan files | `{commit_batch.py command for the C4 manifest}`, then `{commit_batch.py finalize command}` | C4 | shared | Commit SHAs and the finalize SHA in the handoff, or the audit receipt | `coordinator` | `[ ]` |

`context_strategy` must be `shared|compact_continue|isolated`. Dependencies must name
existing rows and form an acyclic graph. Every non-`shared` row must name a durable
output and lifecycle action. `isolated` is valid only with an authorized fresh-worker
capability; otherwise change it to `compact_continue` before execution.

> **Row helpers (`tools/RowHelpers.psm1`).** A row that checks a pytest receipt, finds new reds, runs the split guard suite or re-pins the policy calls the module. It runs `Import-Module ./tools/RowHelpers.psm1 -Force`, then `Assert-Run`, `Assert-NoNewRed`, `Invoke-GuardSplit`, `Add-BaseFail` or `Invoke-PolicyRepin`.
> Do not copy these functions into a plan. A row runner lives in the plan's `artifacts/` folder or in `tools/`, never in the receipts folder of another plan. `tools/plan_runner_paths.py` refuses that path before Step 5 of `create-plan.md`.
> Before its first row, a plan that adopts the module runs the preflight checklist. It finds no runner of another plan and no completed baseline that the change would read in a new way. It finds no dependency cycle. After a failed later step, only that step runs again, after a proof that its inputs have the same bytes.
> A parked plan adopts the module at its preflight, through an Execution amendment.

> **Optional `delegate_to` annotation.** A row may name an in-harness subagent for delegation by
> adding `delegate_to: {{PROJECT_NAME}}-builder` (or `{{PROJECT_NAME}}-verifier`) **inside the row's Task cell** —
> it is prose metadata, NOT a new column and NOT a value of `context_strategy` (whose enum stays
> exactly `shared|compact_continue|isolated`). The delegation decision itself is governed by
> [`.agent/skills/subagent-delegation/SKILL.md`](../skills/subagent-delegation/SKILL.md);
> the annotation only records the intended worker when `fresh_worker` resolves.

> **Closeout is one continuous execution pass, split by the review barrier (v2.1).**
> Phase **H1** (pre-review) finishes the implementation, all artifact updates, and the
> **handoff** (the review's target). The **Execution Critical Review** is then dispatched
> and looped to `approved`. Phase **H2** (post-review) writes the reflection/metrics/session
> save — these RECORD the review outcome and therefore *cannot* be written before the review.
> "Continuous pass" means: complete H1 → dispatch → loop corrections → complete H2 **without
> stopping** (the only valid pauses are the four outcomes in `AGENTS.md` §Execution Contract:
> DONE, review cap, reviewer unavailable, human decision; compaction continues). Do
> NOT report completion or ask the user to approve between phases.
>
> **The phase-divider rows below are NOT stop points.** They mark *ordering* (H2 must record the
> review, so it follows H1), not *turn boundaries*. The boundary between any two phases is the most
> common place the agent offers a "politeness off-ramp" — these are VIOLATIONS, not courtesies:
> - ❌ "Want me to continue with the H1/H2 closeout, or handle it in a separate session?"
> - ❌ "Implementation/review complete — shall I proceed to the reflection?"
> - ❌ "This looks like a good stopping point. Let me know if you'd like me to continue."

> **Row conventions: two closeout formats.** The table above holds the five closeout rows
> `C1` to `C5`: this is the `c5` format. The fenced block under **Old closeout rows (the path
> back)** holds the legacy rows `H1-1` to `H2-6`: this is the legacy format. A new plan copies
> one format only. The readers also read table rows inside a fence, so a task that holds both
> formats is refused with `closeout_format_mixed`. A `c5` task has no `run_parameters` block:
> the readers refuse that pair with `c_format_with_run_parameters`. A `c5` plan commits
> under the user's standing commit grant or under a typed direction. A plan that needs the
> grant rows `PC`, `COMMIT` and `H2-6` of a `run_parameters` block copies the legacy format:
> it copies the rows out of the fence into the task table, in place of `C1` to `C5`. In the
> `c5` format, C1 and C2 are the H1 phase and the review below, and C3 to C5 are the H2 phase.
> In a copy of the `c5` format, write the `FW` id with no code marks, as the other row ids are.

**Old closeout rows (the path back).**

```markdown
| | **📋 Phase H1 — Pre-Review Closeout** — continuation of implementation; do not stop at this divider. | | | | | | | | |
| H1-1 | Re-read this `task.md` and prove no implementation row remains unchecked. | coder | Exact unchecked-row receipt | `python -c "import pathlib,sys; t=pathlib.Path('docs/execution/plans/{date}-{project-slug}/task.md').read_text(encoding='utf-8'); bad=[ln for ln in t.splitlines() if ln.startswith(chr(124)) and ln.strip()[1:].split(chr(124),1)[0].strip().strip(chr(96)).isdigit() and '[ ]' in ln]; sys.exit(1 if bad else 0)" *> {{RECEIPTS_DIR}}/task-unchecked.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/task-unchecked.txt; exit $code` | `{last-task-id}` | shared | `task.md`; exact receipt | `coordinator` | `[ ]` |
| H1-2 | Run the registered verification plan. The blocking full gate runs once per final candidate, in the `gate-candidate` checkout `{{PROJECT_ROOT}}-wt/.gate-candidates/{slug}`: from the main tree, run `executor_worktree.py gate-candidate {slug} --packet {batch}`, then run the full gate there. The gate writes `gate.json` in its run folder with the marker's `candidate {parent, tree, batch_sha256}`, and the land of the packet batch runs `tools/commit_batch.py` with `--gated {run dir}`. A lane in flight runs its gate on its tree of record. | tester | All blocking checks pass | `{exact command(s) from implementation-plan.md}` | H1-1 | shared | Durable gate observations in handoff | `coordinator` | `[ ]` |
| H1-3 | For product MEUs, update/render/check MEU status and current focus. For `meus: []`, prove the registered product-state no-op. A lane plan does not edit the junction files: it writes one `meu-status` integration request per MEU in its handoff, and that request also carries the `docs/BUILD_PLAN.md` mark. `current-focus.md` is the integrator's alone. | orchestrator | SSOT rendered or no-op receipt | `python tools/meu_status.py render --check *> {{RECEIPTS_DIR}}/drift-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/drift-check.txt; exit $code` | H1-2 | shared | SSOT/no-op receipt | `coordinator` | `[ ]` |
| H1-4 | If `packages/api/` changed, check OpenAPI drift and regenerate only on detected drift; otherwise record the skip basis. | tester | OpenAPI receipt or scoped skip | `python -c "import pathlib,sys; sys.exit(0 if not pathlib.Path('packages/api').exists() else 1)" *> {{RECEIPTS_DIR}}/openapi-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/openapi-check.txt; exit $code` | H1-3 | shared | OpenAPI receipt | `coordinator` | `[ ]` |
| H1-5 | Read the handoff template and deterministic latest peer exemplar. | orchestrator | Source-read receipt | `view_file: .agent/templates/HANDOFF-TEMPLATE.md` plus latest peer handoff | H1-4 | compact_continue | Template/exemplar receipt; compact_continue fallback | `coordinator` | `[ ]` |
| H1-6 | Create the complete evidence handoff. Product: `.agent/context/handoffs/{date}-{project-slug}-{MEU-ID}-handoff.md` per MEU. Non-product `meus: []`: `.agent/context/handoffs/{date}-{project-slug}-handoff.md`. | orchestrator | Canonical handoff set | `python tools/validate_closeout_artifacts.py --handoff {handoff-file} --plan {plan-file} *> {{RECEIPTS_DIR}}/handoff-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/handoff-check.txt; exit $code` | H1-5 | compact_continue | Canonical handoff(s); compact_continue fallback | `coordinator` | `[ ]` |
| H1-6a | Prove every plan AC appears in the handoff AC table. | tester | Complete target-bound AC set | `python tools/validate_closeout_artifacts.py --plan {plan-file} --handoff {handoff-file} --ac-coverage-only *> {{RECEIPTS_DIR}}/handoff-ac-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/handoff-ac-check.txt; exit $code` | H1-6 | shared | AC validation receipt | `coordinator` | `[ ]` |
| H1-6b | Verify fresh full evidence against independently obtained current D6 identity; rerun D6 full if inputs changed or evidence is missing. | tester | Fresh full evidence | `python tools/durable_evidence.py {handoff-file} --require-full --expected-state {actual-state} *> {{RECEIPTS_DIR}}/full-evidence-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/full-evidence-check.txt; exit $code` | H1-6a | shared | Handoff evidence.v1 full record | `coordinator` | `[ ]` |
| | **🔎 Execution Critical Review** — blocking independent-review region; the implementer never authors the verdict. | | | | | | | | |
| H1-7 | Dispatch independent reviewer under EGRESS_PRECEDENCE; loop corrections within ledger limits. | reviewer dispatch / coder corrections | Rolling review | `{exact authorized dispatch command with preserved exit}` | H1-6b | isolated | Rolling review; durable findings; compact_continue fallback | — | `[ ]` |
| H1-7a | Parse current review to target-bound state. | tester | Review state receipt | `python tools/validate_closeout_artifacts.py --review {review-file} --review-state-only --expected-review-mode execution --expected-target-plan {plan-file} --max-review-rounds {configured-cap} --output {{RECEIPTS_DIR}}/review-state.json *> {{RECEIPTS_DIR}}/review-state-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/review-state-check.txt; exit $code` | H1-7 | shared | Durable review + parsed state | `coordinator` | `[ ]` |
| H1-7b | Require approved current review state and matching ledger verdict. | tester | Verified approval | `python tools/validate_closeout_artifacts.py --review {review-file} --approved-state-only --review-state-receipt {{RECEIPTS_DIR}}/review-state.json --expected-review-mode execution --expected-target-plan {plan-file} --max-review-rounds {configured-cap} *> {{RECEIPTS_DIR}}/exec-review.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/exec-review.txt; exit $code` | H1-7a | shared | Durable approval observation | `coordinator` | `[ ]` |
| | **📋 Phase H2 — Post-Review Closeout** — continue immediately after approval; first re-read `task.md`. | | | | | | | | |
| H2-1 | Read the reflection template, schema, and deterministic latest peer exemplar. The peer is the newest v3 reflection (`template_version: "3.0"`) by frontmatter `date`, then by file name; when no v3 reflection exists, read `docs/execution/reflections/EXAMPLE-v3.md`. | orchestrator | Source-read receipt | `view_file: .agent/templates/REFLECTION-TEMPLATE.md`, `.agent/schemas/reflection.v1.yaml`, and latest peer reflection | H1-7b | shared | Reflection source receipt | `coordinator` | `[ ]` |
| H2-2 | Create the full reflection with review churn and Instruction Coverage YAML. Its Decisions Log lists only the reversible choices that the agent made without asking (protocol §6). For a v3 reflection, first run `FACTS_FILL` (`python tools/reflection_facts.py fill --repo . --plan {plan dir} --reflection {reflection-file} --cutoff H2-2 --gate-root {gate-run root} --transcripts {transcript folder} --handoffs .agent/context/handoffs`), which writes the Session Facts block; then run the validator. | orchestrator | `docs/execution/reflections/{date}-{project-slug}-reflection.md` | `python tools/validate_closeout_artifacts.py --reflection {reflection-file} --reflection-template .agent/templates/REFLECTION-TEMPLATE.md --reflection-schema .agent/schemas/reflection.v1.yaml --decision-source {plan-file} --decision-source {handoff-file} --decision-source {grouping-file} --decision-source .agent/context/known-issues.yaml --decision-issue {issue-id} *> {{RECEIPTS_DIR}}/reflection-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/reflection-check.txt; exit $code` | H2-1 | compact_continue | Reflection; compact_continue fallback | `coordinator` | `[ ]` |
| H2-3 | Append and verify the metrics row. A lane plan writes the row as a `metrics-row` integration request in its handoff and does not edit `docs/execution/metrics.md`; while the handoff carries that request, the Validation command checks the request row, else the metrics row. For a v3 reflection, write `retired (v3)` in the Handoff Score and Rule Adherence cells of the row. | orchestrator | Populated metrics row (or its `metrics-row` request) | `python -c "from pathlib import Path; import sys; sys.path.insert(0, 'tools'); from validate_closeout_artifacts import _validate_metrics_row; _validate_metrics_row(Path('docs/execution/metrics.md'), date_value='{YYYY-MM-DD}', meu='{MEU-ID}', handoff=Path('{handoff-file}'))" *> {{RECEIPTS_DIR}}/metrics-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/metrics-check.txt; exit $code` | H2-2 | shared | Metrics receipt | `coordinator` | `[ ]` |
| H2-3a | If `grouping_source` is set: in that grouping file, mark this session's row terminal (`done` or `blocked — {reason}`) and name the next session (`session-grouping.md` §Output). If `grouping_source: null`, record the no-op basis. A lane plan writes a `grouping-cursor` integration request in its handoff and does not edit the grouping file. | orchestrator | Updated grouping file (or the no-op basis in this `task.md` row) | `python -c "import pathlib,sys; t=pathlib.Path('{grouping-source}').read_text(encoding='utf-8'); sys.exit(0 if '{session-id}' in t else 1)" *> {{RECEIPTS_DIR}}/grouping-tracker-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/grouping-tracker-check.txt; exit $code` | H2-3 | shared | Grouping file, or this `task.md` row for the no-op | `coordinator` | `[ ]` |
| H2-3b | If any session MEU resolves a tracked issue (check `meu_links` in `known-issues.yaml`): set `status: resolved` + `resolution` + date via `tools/issue_triage.py`, then regenerate the markdown. Never hand-edit `known-issues.md`. If nothing resolved, record the no-op basis. A lane plan does not edit `known-issues.yaml`: it writes a `ki-close` integration request for each resolved issue, and a `ki-file` request for each new issue. | orchestrator | Updated `known-issues.yaml` + regenerated `known-issues.md` (or the no-op basis in this `task.md` row) | `python tools/issue_triage.py render *> {{RECEIPTS_DIR}}/known-issues-render.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/known-issues-render.txt; exit $code` | H2-3a | shared | `known-issues.yaml` + `known-issues.md` | `coordinator` | `[ ]` |
| H2-3c | Worktree landing and the product capture. A clone project (the default, made by `CL` with `executor_worktree.py clone <slug>`) has nothing to land: after its packet is in `main`, run `executor_worktree.py remove <clone>` from the main tree, which refuses `worktree_bad:unlanded` while a changed path is not in `main`; the Validation command picks this route when the tree holds `.git/scratch-clone.json`. A lane project (created with `executor_worktree.py create <slug>` and `--lane-plan`, on its own branch `lane/<slug>`) lands through `tools/lanes.py land prepare`, the reviewer verdict and `tools/lanes.py land publish`; after `land_closed`, remove the worktree with the `remove` call named below, then `tools/lanes.py release --worktree <path> --reset` (`execution-session.md` §4). The old route serves a worktree created without `--lane-plan`, which `.agent/lane-route.json` allows only for an `EXEMPT` slug: run `executor_worktree.py land`; then, in a scheduled credits run (`CREDITS_RUN_ID` set), `credits_msg.py landing --part product` with the changed-file list (one repo-relative path per line) and each closeout path (the plan folder, the handoff, the reflection, the metrics file, the implementation review file); then `executor_worktree.py remove <path>`, only after the product part is in the store. Run them with the shell's working directory on the main tree, never inside the worktree. A crash between `land` and the capture leaves the worktree: capture, then remove. An interactive run (no `CREDITS_RUN_ID`) runs `land` and then `remove`, with no capture. `land_fail:busy:<pid>` is an ordering wait (let the other gate finish, then `land` again); any other `land_fail:<reason>:<rel>` names a path the main tree changed since the baseline: `sync` that path, re-edit it in the worktree, then `land` again (the `tools/executor_worktree.py` docstring). If the project ran on the main tree, record the no-op basis; a scheduled main-tree run still runs the capture (main tree, no land). The Validation command picks the route from `tools/lanes.py landed --worktree <path>`: a `landed:` line runs the lane route's `remove` and the card release; `not_landed:no_card` (a worktree without a lane card) runs the old route; any other `not_landed:<reason>` stops the command, because the lane is not published yet. | orchestrator | Landed main tree with the worktree removed (or the no-op basis in this `task.md` row) | `if (Test-Path '{worktree}/.git/scratch-clone.json') { python tools/executor_worktree.py remove {worktree} *> {{RECEIPTS_DIR}}/worktree-remove.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/worktree-remove.txt; exit $code }; python tools/lanes.py landed --worktree {worktree} *> {{RECEIPTS_DIR}}/worktree-landed.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/worktree-landed.txt; if (Select-String -Path {{RECEIPTS_DIR}}/worktree-landed.txt -Pattern '^landed:' -Quiet) { python tools/executor_worktree.py remove {worktree} *> {{RECEIPTS_DIR}}/worktree-remove.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/worktree-remove.txt; if ($code -ne 0) { exit $code }; python tools/lanes.py release --worktree {worktree} --reset *> {{RECEIPTS_DIR}}/lane-release.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/lane-release.txt; exit $code }; if (-not (Select-String -Path {{RECEIPTS_DIR}}/worktree-landed.txt -Pattern '^not_landed:no_card$' -Quiet)) { exit 1 }; python tools/executor_worktree.py land {worktree} *> {{RECEIPTS_DIR}}/worktree-land.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/worktree-land.txt; if ($code -ne 0) { exit $code }; if ($env:CREDITS_RUN_ID) { python tools/credits_msg.py landing --part product --changed-files {changed-files-list} --closeout docs/execution/plans/{date}-{project-slug}/ --closeout {handoff-file} --closeout {reflection-file} --closeout docs/execution/metrics.md --closeout {review-file} *> {{RECEIPTS_DIR}}/landing-product.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/landing-product.txt; if ($code -ne 0) { exit $code } }; python tools/executor_worktree.py remove {worktree} *> {{RECEIPTS_DIR}}/worktree-remove.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/worktree-remove.txt; exit $code` | H2-3b | shared | The `landed:` or `not_landed:no_card` line, then `land_ok`, the capture line (scheduled run) and `worktree_removed` lines (lane route: `worktree_removed` and the release line) pasted in the handoff, or this `task.md` row for the no-op | `coordinator` | `[ ]` |
| H2-3d | **Residue and the roll-up**, for a v3 reflection (`template_version: "3.0"`). First run `RESIDUE_FILL` (`python tools/reflection_facts.py residue --repo . --plan {plan dir} --reflection {reflection-file} --receipts {{RECEIPTS_DIR}}/{plan} --move --archive-root {archive root}`). It writes the Residue Ledger block: one row for each own item, with its path, owner and fate. It moves each own item that can move to the archive. The clone and the `COMMIT` gate candidate get the fate `remove-at COMMIT`, and H2-6 records the real result. Then take one snapshot of `.agent/reports/action-log.md` and both known-issues files, and run `CADENCE` (`python tools/aggregate_reflections.py --cadence --input docs/execution/reflections --registry .agent/schemas/registry.yaml --output .agent/reports --action-log .agent/reports/action-log.md`). When it prints `cadence_report`, file the roll-up issue `REFLECTION-ROLLUP-<YYYYMMDD>` through `tools/issue_triage.py`. A lane plan does not edit `known-issues.yaml`: it writes a `ki-file` integration request in its handoff. `cadence_not_due` needs no issue. Then run the validator with `--task {task.md} --require-residue`. For a v2 reflection, record the no-op basis. | orchestrator | The filled Residue Ledger, the `cadence_*` line and, when a report was written, the roll-up issue (or the no-op basis in this `task.md` row) | `python tools/validate_closeout_artifacts.py --reflection {reflection-file} --reflection-template .agent/templates/REFLECTION-TEMPLATE.md --reflection-schema .agent/schemas/reflection.v1.yaml --task {task.md} --require-residue *> {{RECEIPTS_DIR}}/reflection-residue-check.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/reflection-residue-check.txt; exit $code` | H2-3c | shared | The `residue_ok` and `cadence_*` lines pasted in the handoff, or this `task.md` row for the no-op | `coordinator` | `[ ]` |
| H2-4 | Run complete closeout structural, handoff, approval, and reflection checks; under a `run_parameters` block, at the structural stage (`completion-preflight/SKILL.md` §Stages; pending set `{H2-4, H2-5, COMMIT, H2-6}`). A plan that resolves no known issue passes no `--issue`, a plan with several MEUs passes `--meu` once per MEU, and no plan-local `stage_check.py` is needed. | tester | Passing completion-preflight receipt | `python tools/lint_task_contract.py --task docs/execution/plans/{date}-{project-slug}/task.md *> {{RECEIPTS_DIR}}/closeout-preflight.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/closeout-preflight.txt; exit $code` | H2-3d | shared | Closeout receipt | `coordinator` | `[ ]` |
| H2-5 | Draft the commit manifest and conventional messages (no AI attribution trailer), then run both validators with `--stage readiness` while this row is still pending (pending set `{H2-5, COMMIT, H2-6}`); mark `[x]` only after the stage passes. Readiness is the `COMMIT` row's condition. | orchestrator | Fresh nonempty draft | `python -c "import pathlib; pathlib.Path('{{RECEIPTS_DIR}}/commit-draft.txt').write_text('feat: <slug>\\n', encoding='utf-8')" *> {{RECEIPTS_DIR}}/commit-draft-write.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/commit-draft.txt; exit $code` | H2-4 | shared | Commit-message draft | `coordinator` | `[ ]` |
| COMMIT | Commit the closeout under `commit_exec: true` with a verified `exec_commit` grant: `tools/commit_batch.py` from the H2-5 manifest, in `COMMIT_RULE` order (`test:` red files, one `feat`/`fix` per MEU, `docs(build-plan):`, the closeout `docs(<slug>):`); it verifies the count and the order and rejects an AI attribution trailer. Never push. `[x] n/a` under `commit_exec: false`, where H2-5's draft goes to the human. | orchestrator | Reconciled commit ops (or the n/a basis in this row) | `{commit_batch.py command for the H2-5 manifest}` | H2-5 | shared | Commit SHAs in the handoff | `coordinator` | `[ ]` |
| H2-6 | Finalize, the last row. In **both** `task.md` and `implementation-plan.md` write `COMMIT` `[x]`, this row `[x]`, `status: "complete"` and `stop_gate: "released:done"`; under `commit_exec: true`, commit those two files as one packet under the `finalize` grant. For a v3 reflection, first run `RESIDUE_FINAL` (`python tools/reflection_facts.py residue --repo . --plan {plan dir} --reflection {reflection-file} --receipts {{RECEIPTS_DIR}}/{plan} --final`), then write the marks, then run `FACTS_FILL` with `--cutoff H2-6`; the finalize packet then holds the two plan files and the reflection. This row's `[x]` is provisional until the finalize op is `reconciled` (under `commit_exec: false`, until the final audit's receipt exists). Nothing after this row edits `task.md`. | orchestrator | Finalized plan files | `{commit_batch.py finalize command, or the --stage final check}` | COMMIT | shared | Finalize commit SHA (or the audit receipt) | `coordinator` | `[ ]` |
```

**Terminal steps (not rows).** After C5, or after H2-6 in the legacy format, run the final audit,
`tools/run_parameters.py final --produce --plan {YYYY-MM-DD}-{project-slug}`, in the main tree;
in a scheduled credits run, then run `credits_msg.py landing --part closeout`, and the monitor
seals the run (`final --seal`). Both steps write to the authority store and never to this file;
DONE is the audit's predicate, not the status string. A plan with
`authorization: {schema: manual}`, or with no `run_parameters` block, has no final audit,
because `final --produce` refuses it as `legacy`. Its completion predicate is
`tools/run_parameters.py status --json --plan {YYYY-MM-DD}-{project-slug}`, which reports
`"kind": "legacy"` and `"done": true` (multi-agent-lanes D-P15).

### Status Legend

| Symbol | Meaning |
|--------|---------|
| `[ ]` | Not started |
| `[/]` | In progress |
| `[x]` | Complete |
| `[B]` | Blocked — evidence-gated (closed reason list + pasted error; must link follow-up) |

### Evidence-First & Sequencing Rules

Evidence records follow `.agent/docs/output-evidence-policy.md`; raw receipts are working
data. Each completed row points to durable pasted observations. Update domain-specific
H1-3/H1-4 commands from PROFILE D6/D9 before execution. Replace all placeholder commands,
including the review cap, and preserve exact command status after receipt reads. No stop
hook is installed by this template; a future adapter must declare/test arming and release.


- **Evidence-first completion:** a row is `[x]` only when its deliverable exists and the handoff/walkthrough carries the evidence bundle (AGENTS.md §Execution Contract).
- **The review barrier resolves the old reflection↔review cycle:** the handoff (H1-6) is created *before* the review (it is the review's input); the reflection/metrics (H2) are created *after* `approved` so they can record the verdict. Do not create H2 artifacts during H1, and do not dispatch the review (H1-7) before the handoff exists.
- **Self-review prohibition:** the implementing agent dispatches and collects the H1-7 review; it never authors the `approved` verdict itself (AGENTS.md §Execution Contract).
- **`[B]` is evidence-gated:** valid ONLY for (a) a reproduced *external* error, (b) a missing dependency/credential/permission, or (c) a human-decision gate — each with a linked follow-up and, for (a)/(b), a row-bound `### B-<row-id>` block with command, nonzero exit and pasted decisive error as `evidence.v1`; decisions need a durable decision link. The row cites `B-<row-id>` and `follow-up [label](target)`. Subjective reasons ("too complex", "no time", "out of scope", "later") are invalid; no error artifact ⇒ not blocked ⇒ keep working (AGENTS.md §Execution Contract).
- **Dispatching the H1-7 review is a blocking step, not a turn boundary:** continue to H2 in the same pass once the `approved` verdict file lands. The only sanctioned turn-enders are DONE, review cap, reviewer unavailable, or human decision; compaction continues (AGENTS.md §Execution Contract).
