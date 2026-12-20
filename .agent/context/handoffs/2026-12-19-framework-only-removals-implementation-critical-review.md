---
date: "2026-12-19"
review_mode: "execution"
target_plan: "docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md"
verdict: "approved"
findings_count: 2
template_version: "2.2"
requested_verbosity: "standard"
agent: "Codex"
---

# Critical Review: 2026-12-19-framework-only-removals

> **Review Mode**: `execution` — round 1
> **Verdict**: `changes_required`

---

## Scope

**Intent anchor:** "Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository."

**Intent achieved:** partial. The tree matches the approved patch, but F-001 identifies a portable behavioral obligation that the rewrite drops.

**Target:** the single project handoff, its plan/task/checker and three patch artifacts, all 22 files listed in `artifacts/expected.json`, and their `git diff 2122029 -- <file>` changes. The handoff and plan bind the same slug and `meus: []`; there is no sibling MEU handoff to add. The plan review was consulted for decisions, not treated as proof of the delivered behavior. **Checklist:** IR, DR and post-implementation verification.

**Reviewed patch SHA-256 (LF):** `e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35`. Independently hashed the patch, reconstructed the complete 22-file diff and compared all preimages/postimages against Git and the working files. HEAD was `2a9e1106a1320500d3987bfd57b2422bb948a76f`. Both clones were made under the authorized scratch directory; the reviewed clone received `git apply` of the patch, and the base clone was detached at `2122029`.

The user's supplied ruling accepts D-1 A; no new ruling was inferred. Review writes are confined to this file and scratch. Excluded concurrent work was left alone. No main-tree suite or prohibited checker mode, full suite, commit, push, branch/worktree creation, Git configuration change, model dispatch, registry edit or originating-repository write was performed. Source inspection of the originating drift map confirmed the reported ten mapped paths without accepted-divergence entries.

**Observation limits:** independently compared 623 permitted foreign files with the saved raw-byte baseline: no changes. Seventeen paths were excluded from that read: the nine expressly excluded concurrent-work paths and eight JSONL files. Their contents were not used to certify byte equality. The full gate is correctly pending C4, not a finding. No secret or JSONL transcript content was opened by the review.

---

## Findings

| # | Severity | Blocking | Kind | Finding | File:Line | Recommendation | Status |
|---|----------|----------|------|---------|-----------|----------------|--------|
| F-001 | High | yes | behavior | **G26 drops persistent help visibility (AC-3).** The retained rule no longer requires remembering expanded/collapsed/dismissed state across revisits. An implementation that resets dismissed help on each reload satisfies the replacement but violates the original mandatory rule. | `core/.agent/docs/emerging-standards.md:244` (check at `:245`); base `2122029`, same file `:890`, `:913–934`; preservation contract in `implementation-plan.md:156–157`, `:197` | Preserve the behavioral requirement to remember the user's help visibility choice using the adopter's storage mechanism. Keep initial expansion and the reopen action, and add a revisit/reload check. Amend the reviewed patch and its digests, then obtain another execution review. | fixed |
| F-002 | Low | no | clerical | **UX1 severity is only partly carried into G21.** The simultaneous-options/active-state requirement is still mandatory, but only duplicate controls explicitly retain the retired entry's Critical label. This is a classification note, not a demonstrated behavioral gate bypass. | `core/.agent/docs/emerging-standards.md:236`; base `2122029`, same file `:337–339` | Annotate the migrated UX1 requirement with its original severity as well. | open |
| F-003 | Medium | no | behavior | **G26 no longer explicitly hides decorative emoji from assistive technology.** The original accessibility list required this; accessible names alone need not suppress a separate decorative glyph. This narrow accessibility residual does not reopen the fixed persistence failure. | `core/.agent/docs/emerging-standards.md:244`; base `2122029`, same file `:926` | Preserve the instruction to hide purely decorative symbols from the accessibility tree when present. | open |

**Verification and materiality.** At the base, G26 explicitly requires persistence, defines expanded/collapsed/dismissed stored states, and repeats persistence in its new-feature checklist. The replacement retains explanations, disclosure semantics, reopening and initial expansion, but none of its rule/check requires restoring a previous visibility choice. Its declared home is the entry itself (`emerging-standards.md:88–90`). Reading that entry and the other shipped homes, followed by a bounded search of core Markdown, found no successor for this obligation.

Concrete counterexample: a help panel uses transient component state, opens initially, supplies What/Source/Calculation and the authoritative link, exposes the named disclosure attributes, and lets the user dismiss/reopen it. Reloading the page discards the user's dismissal and opens it again. Every replacement G26 requirement is satisfied; the old persistence requirement fails. This is a semantic comparison of instructions, not a claim to have run a GUI.

The finding does not require retaining `localStorage`, its key format, product content or a particular component. D-2 permits replacing product choices; it also promises to keep the purpose and check of each portable rule. Remembering a user's choice is portable behavior, and G26 is retained rather than retired or listed out of scope. High reflects a missing promised contract in the package's primary deliverable, not typography, a missing keyword, or a new preference about storage. No control-defeat mechanism is asserted. Confidence: High; subject: deliverable.

---

## Checklist Results

Manual observations below were performed by **Codex**, with null exit code. Payload commands were run through RTK; exact evidence used unfiltered receipts, immediate exit capture, receipt read and propagated child status. `$s` below denotes the authorized `exec-review-r1-work` directory. The JSON observations retain executable driver paths and decisive output.

### Information Retrieval (IR)

| Check | Result | Command / procedure | Exit | Evidence |
|---|---|---|---|---|
| IR-1 live integration evidence | n/a | Inspect the 22-file scope; observer Codex | null | No application runtime is delivered by this text-removal work. Actual store/negative-path tests were nevertheless run. |
| IR-2 stub compliance; IR-3 application error mapping; IR-6 new write schemas | n/a | Inspect the patch's code surfaces; observer Codex | null | No application stub, route or input schema changes. |
| IR-4 generalization | fail | Compare all original standards with replacements and their named homes; observer Codex | null | F-001 is a portable persistence obligation without a replacement. Other lane/spec/generalized-root edits were checked across their homes. |
| IR-5 test rigor | pass | Read all 31 test functions in `test_orch_store.py`, their asserted helpers and the one-line fixture diff; observer Codex | null | No assertion changes. Schema-version/table/help-inventory tests: Adequate. The remaining tests: Strong, asserting transaction/state/value/refusal behavior. No Weak test found. |
| IR-7 AC and deferral integrity | partial | Compare all six plan ACs, handoff rows, D-1 and task states; observer Codex | null | All six ACs are present, with source labels. AC-3 is contradicted by F-001. AC-6 properly awaits C4. C3–C5 remain later work. |
| Plan audit and lifecycle rows | pass | Read plan BUILD_PLAN audit and task PC/1–7/C1–C5; observer Codex | null | No BUILD_PLAN exists; closeout and single project handoff are explicit. No scope deferral was invented. |

### Design Review (DR)

| Check | Result | Command / procedure | Exit | Evidence |
|---|---|---|---|---|
| DR-1 claim-to-state | partial | `rtk proxy python -X utf8 $s/audit.py`; semantic comparison by Codex | 0 / null | All 22 preimages/postimages and the complete diff match; F-001 qualifies the preservation claim. |
| DR-2 residual product text | pass | Read changed files and residual-product search results; observer Codex | null | Remaining examples/history match the plan's stated retention/exclusions; no remaining live origin-only instruction found in scope. |
| DR-3 downstream references | pass | Read changed links/heading references and run removed-reference sweep; observer Codex | null | No live core reference to the three removed tools or swept removed headings. Retirement note accounts for seven IDs. |
| DR-4 verification robustness | pass | `rtk proxy python -B -X utf8 $s/negative_probes.py` | 0 | Removed lane-stop rule, incomplete reports and a real missing-tool diagnostic are refused. Restored all 22 postimages. Hash gates establish identity, not semantic preservation. |
| DR-5 auditability | pass | `rtk proxy python -X utf8 $s/evidence_audit.py` | 0 | Raw receipts/JSON support counts, outcomes and exception identities; nine cited receipt hashes match independently. |
| DR-6 homes and human gates | partial | Open external homes and compare lane/spec/standards text; observer Codex | null | Human gates and all inspected external rule homes hold. F-001 remains inside G26's own home. |
| DR-7 freshness | pass | `rtk proxy python -B -X utf8 $s/collect_readers.py` plus identity/evidence audit | 0 | Exactly 3,744 reader nodes match stored collection. Current 22 postimages match tested patch; test inputs changed by this work are identified. Independent focused probes were fresh. |
| DR-8 completion versus remaining work | pass | Read handoff AC-6 and C2–C5; observer Codex | null | No full-gate success is claimed. The independently verified targeted result is reported separately from baseline exceptions. |

### Post-Implementation Review (PR)

| Check | Result | Command / procedure | Exit | Evidence |
|---|---|---|---|---|
| Exact reviewed text (AC-1/2/4 identity) | pass | `rtk proxy python -X utf8 docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py post all` | 0 | Main tree: `OK: post`; independent diff reconstruction also equals the patch. |
| Rule homes | fail | Full standard-by-standard comparison, including the retirement mappings; observer Codex | null | F-001. Forty-eight retained severity values match; presence and severity alone do not prove full preservation. |
| Baseline failures / no new package finding | pass | `rtk proxy python -X utf8 $s/probe_gates.py` | 0 | Actual base and patched child exits are 1/2/1; every report complete, no added non-record diagnostic. |
| FAIL_TO_PASS and targeted probes | pass | Independent base and patched pytest commands below; inspect saved leak records | 1 / 1 | Base: four expected failures. Patched: 198 passed, only three known failures; leak test passes. Main receipt's remaining leak is exactly the planted line. |
| Independent program cases | pass | `rtk proxy python -B -X utf8 $s/probe_programs.py` | 0 | Four relevant adoption cases pass; encoding program exit 1/output identical on both states. |
| Permitted foreign-file bytes | pass | `rtk proxy python -X utf8 $s/evidence_audit.py` | 0 | 623 compared, no mismatches; baseline/current inventories both 640. |
| Excluded/prohibited byte reads | n/a | Honor the user's read/review exclusions; observer Codex | null | Seventeen paths outside independent byte observation, explicitly disclosed above. |
| Full suite | n/a | Reserve the one full gate for C4; observer Codex | null | Not run, as required. |

**Named homes checked.** M5/G19/G36: `core/AGENTS.md:37–39`, with Red reproduction also at `tdd-implementation.md:15–19`. G20: `execution-corrections.md:192` and `plan-corrections.md:239`. G24: `human-decision-protocol.md` §§2–6. G28: `core/GUARDRAILS.md:29–39`. Retired M4: `testing-strategy.md:219–226`. Other retirement successors are P1 (`:121`), G9 (`:149`), G30 (`:253`), G31 (`:290`), G21 (`:235`) and DT1 (`:306`) in the standards file. The review respects D-2's replacement of product-specific visual/format/component choices; F-001 concerns the missing persistence behavior.

**Human gates.** `orchestrator.md:68–73` and `execution-session.md:125` require fresh reads of the plan log, task, all due handoffs and applicable grouping decisions, before start and again after plan commit. Open questions, open human decisions and bad due records stop the start. Only authorized clearance counts; the lane cannot clear its own question or decision. HDP §4a and §6 retain their narrow delegation limits. The API-spec trigger/skip agrees across G8, create-plan, both templates and lifecycle summary, including shared schemas, check-before-regeneration and manual evidence.

**Baseline qualification.** Pristine `2122029` refcheck has 38 unresolved references and two unclassified tools. The saved main baseline's 41 includes three additional plan-review references. The reviewed clone has 42 because the plan also names an excluded untracked file absent from the clone. These plan-record diagnostics are explicitly excluded by the existing comparison contract; they do not conceal a new core failure. Sanitize is already red for slug/model findings as well as references. Agent-files passes 3/7: four failures concern missing installed-project instruction files. The three named known test failures reproduce on both states with the same causes. The clone-only line-ending hygiene issue was not included in the targeted selection.

**Evidence records.** Driver exit zero means the asserted observations completed; expected failing children retain their actual nonzero statuses. Historical reader results below are recounted stored evidence, not a fresh 3,744-test execution.
```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-identity",
  "command": "rtk proxy python -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r1-work/audit.py",
  "cwd": "P:/agentic-framework",
  "scope": "22-file identity and handoff receipt hashes",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "PATCH_EQUALS_ACTUAL_DIFF True; EXPECTED_COUNT 22; every base/tree/clone digest comparison True; all nine cited receipt hashes match."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-post",
  "command": "rtk proxy python -X utf8 docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py post all",
  "cwd": "P:/agentic-framework",
  "scope": "Main-tree postimages",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "OK: post"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-rule-preservation",
  "command": null,
  "cwd": "P:/agentic-framework",
  "scope": "G26 preserved behavior",
  "phase": "manual",
  "exit_code": null,
  "result": "fail",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "Base G26 requires persistent expanded/collapsed/dismissed state. Replacement G26 permits transient state that resets dismissal on reload; no successor found.",
  "procedure": "Read base G26 lines 890 and 913-934 against current G26 lines 241-245 and its declared home; trace the transient-state/reload counterexample and search all core Markdown for a persistence successor.",
  "observer": "Codex"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-gates",
  "command": "rtk proxy python -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r1-work/probe_gates.py",
  "cwd": "isolated reviewed clone",
  "scope": "Three actual package gates on pristine base and patched clone",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "Base refcheck/sanitize/agent-files exits 1/2/1; patched exits 1/2/1. Complete reports. COMPARISON refcheck []; COMPARISON sanitize []; COMPARISON agent-files []."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-focused-tests",
  "command": "rtk proxy python -B -m pytest -q -p no:cacheprovider -o addopts= core/tools/tests/test_orch_store.py core/tools/tests/test_gate_rule_docs.py core/tools/tests/test_plan_check_docs.py core/tools/tests/test_lane_route_instructions.py core/tools/tests/test_task_template_finalize_text.py core/tools/tests/test_credits_port.py scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect",
  "cwd": "isolated reviewed clone",
  "scope": "Six individual test files and three baseline-failure nodes",
  "phase": "targeted",
  "exit_code": 1,
  "result": "fail",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "198 passed; 3 failed; 4 unknown-marker warnings. Failure IDs: test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule; test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool; test_instantiate_credits_nonwin.py::test_retained_python_tests_collect. No new failure; leak test passes."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-base-tests",
  "command": "rtk proxy python -B -m pytest -q -p no:cacheprovider -o addopts= scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak",
  "cwd": "isolated pristine base clone",
  "scope": "Pristine 2122029, four specified nodes",
  "phase": "targeted",
  "exit_code": 1,
  "result": "fail",
  "tested_state": "2122029",
  "output": "4 failed. Three named known failures: stale billing-line pin, retained removed-tool references, and retained-test collection errors. Leak failure names orchestrator.md, execution-session.md and test_orch_store.py only."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-reader-collection",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r1-work/collect_readers.py",
  "cwd": "isolated reviewed clone",
  "scope": "Independent reader collection with prohibited-read audit hook",
  "phase": "targeted",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "COLLECTION_CODE 0 NODES 3744 BASELINE 3744 SETS_EQUAL True. No reader suite execution."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-programs",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r1-work/probe_programs.py",
  "cwd": "isolated reviewed clone",
  "scope": "Individual adoption cases and baseline encoding-program comparison",
  "phase": "targeted",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "templates-installed, d9-no, d6, profile-permissions: each exit 0. Encoding: base exit 1, patched exit 1, identical status and full output. lane-gate not rerun because its fixtures create commits/worktrees."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-evidence-ownership",
  "command": "rtk proxy python -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r1-work/evidence_audit.py",
  "cwd": "P:/agentic-framework",
  "scope": "Stored receipts/outcomes and permitted foreign-file raw bytes",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "640 baseline/current foreign paths; 623 hashed, 17 excluded, mismatches []. Stored readers: 3744 collected, 3739 passed, 4 failed, 1 allowed Windows skip; no deselections, collection errors/skips or missing outcomes. Six recorded program cases exit 0; key sets match. Stored post-patch leak contains only the planted line."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r1-negative",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r1-work/negative_probes.py",
  "cwd": "isolated reviewed clone",
  "scope": "Isolated checker falsification and restoration",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "2a9e110 plus LF patch e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35",
  "output": "Missing lane stop refused by postimage check; all three cut reports refused; actual missing tool produces NEW x1 UNCLASSIFIED-TOOL tools/review_missing_fixture.py and is refused. RESTORED_POSTIMAGES 22 PASS."
}
```

---

## Verdict

`changes_required` — **intent achieved: partial**. Exact application and passing identity gates do not satisfy the promise to preserve every portable rule: G26 loses remembered help visibility. F-001 is the sole blocker and violates AC-3. The reviewed LF patch is `e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35`.

The correction phase belongs to `/execution-corrections`: restore the portable behavior and its check, amend the patch/digests and affected evidence, then request the next execution review. The full gate remains after approval. This review makes no product changes and does not authorize a commit or push.

Residual limits are the disclosed unread paths, unrepeated historical reader run, and pending C4 full gate. The ten-path originating drift warning is valid and remains outside this plan.

---

Final artifact checks: the target-bound review-state validator exited 0 (execution, round 1, changes_required, one open finding); durable evidence validation and verdict-v2 JSON schema validation each exited 0. No product fix was applied.

🕐 Completed: 2026-12-19 18:11 (EST)

---

## Corrections Applied — 2026-12-19

> **Agent**: claude-opus-5-5 (the author of the work, not a reviewer)
> **Verdict**: `corrections_applied`. This is not an approval. Round 2 decides.

**Plan summary.** F-001 was checked against `2122029:core/.agent/docs/emerging-standards.md` and is correct. The correction follows
"If the text must change" of the plan: change the file, freeze the patch, record decision D-9, run rows 5 and 6 again.
The same kind of loss was then looked for in all 55 original standards.

| Finding | Result | Change in `core/.agent/docs/emerging-standards.md` |
|---|---|---|
| F-001, G26 | corrected | The app remembers for each view whether the user left its help open, closed or dismissed, and a later visit shows that state. Each control has an accessible name. The check closes and dismisses the help, reloads, and expects the same state and a visible control that opens it. No storage technology is named |
| Same kind, G11 | corrected | Each way to start a global action starts the same action |
| Same kind, G14 | corrected | The trigger is a selected record that determines other fields. The fill uses current data |
| Same kind, G21 | corrected | With two to five known states, the control shows all of them at the same time and marks the active one, also for assistive technology. Two controls for one field are Critical again |
| Same kind, G27 | corrected | The link shows that it opens outside the app |
| Same kind, G30 | corrected | A fixed color in place of a theme color is High again |
| Same kind, G35 | corrected | Plan review reports each action that changes state and has no named feedback |

**Patch.** The digest was `e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35` and is now
`2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa`. A comparison of the two patches file by file shows a difference only in
the section of `emerging-standards.md`. The patch now has +294 −1386 lines in 22 files.

**Test results.**

| Check | Exit | Result |
|---|---|---|
| `check_gates.py post WP-3`, `post all` | 0, 0 | `OK: post` |
| `check_gates.py leaks … after` | 0 | `OK: leaks` |
| Row 5, `check_gates.py tests … readers` | 0 | 3,739 passed, 4 failed, 1 skipped, and 6 program cases passed. The failures are the 3 known ones and the leak test, which is red only for the planted line in `core/AGENTS.md` |
| Row 6, `check_gates.py compare` | 0 | `OK: compare` |
| Row C1, both checks of the handoff | 0 | OK |

The full suite did not run. It belongs to row C4, after an approval.


---

## Recheck (2026-12-19)

**Round:** 2. **Mode:** execution. **Agent:** Codex. **Verdict:** `approved`, with two non-blocking notes. **Intent achieved:** yes, at the workflow's materiality threshold. The historical round-1 verdict and evidence above remain the record of that earlier state.

**Intent anchor:** "Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository."

**Reviewed patch SHA-256 (LF):** `2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa`.

### Earlier finding and current notes

| Finding | Earlier status | Round-2 result |
|---|---|---|
| F-001 | Open, High, blocking | **Fixed.** G26 now requires remembered per-view open/closed/dismissed state (`emerging-standards.md:244`), and checks closed and dismissed state after reload, with a visible reopen control (`:245`). |
| F-002 | New | Low, non-blocking severity annotation note; see the first Findings table. |
| F-003 | New | Medium, non-blocking decorative-accessibility residual; see the first Findings table. |

**F-001 falsification.** The old counterexample uses transient component state and opens dismissed help again on reload. It now violates both the rule and the expected result of the explicit reload check. An adopter must run the close/reload and dismiss/reload cases; the second is not replaceable with a test of the initial expansion. This is a semantic trace of the delivered instructions, not a claim to have run a GUI that this package does not supply. Independently removing the restored persistence sentence in the reviewed clone made its actual `post WP-3` command exit **1** with `REFUSE: core/.agent/docs/emerging-standards.md: not the reviewed text (after)`. Restoring the file restored all 22 postimages. The hash refusal proves frozen-text identity; the reload counterexample separately proves the behavioral check's strength.

**Materiality.** F-002 concerns a severity label: the options and active-state obligations remain mandatory under the opening rule (`emerging-standards.md:3`, `:90`). No implementation can use Medium as permission to omit them. F-003 concerns potential extra screen-reader narration of a decorative symbol, independently of correctly named controls and restored help state. It retains the original G26 rule's Medium scale and is recorded once as a narrow residual, not escalated into another High persistence finding. Neither note establishes the evidence-backed High/Critical failure required by the workflow's Verdict Rule. No control-defeat mechanism is asserted. Both notes concern the deliverable and have High confidence. There is no claim of perfect textual preservation or that all six ACs are complete.

### Scope and continuity proved before reuse

The plan/task bind one project handoff (`meus: []`); no sibling MEU handoff is due. HEAD independently resolves to `2a9e1106a1320500d3987bfd57b2422bb948a76f`, branch `main`. I compared both patch files by complete `diff --git` sections and both expected manifests, checked every preimage against `git show 2122029:<file>`, and obtained `git diff 2122029 -- <file>` for every one of the 22 paths.

**All other 21 current files equal the round-1 reviewed clone's files in raw bytes, including line endings.** Their old/new patch sections and expected digests also agree. Only `core/.agent/docs/emerging-standards.md` differs. The complete current diff equals the current patch. The independently computed old LF digest is `e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35`; the current LF digest is the one above. Checkout CRLF bytes differ from the manifests' LF digests as designed (`check_gates.py:122–126`); raw-byte continuity was compared separately, not inferred from LF hashing. `git diff --numstat` confirms **22 files, +294 / -1386**.

I therefore reuse round 1's content checks, lane/spec negative cases, affected-test rigor grades and external drift-map inspection for those unchanged 21 files, as the recheck request permits. The checker and reader list themselves equal their plan-commit text. The D-9 amendment is within the original preservation AC (`implementation-plan.md:151–169`, `:197`); it changes no test assertion or human-gate policy. The supplied human words resolve D-1 to the plan's A option. This review supplies no new execution, commit or push authorization.

Two fresh clones were made inside the permitted scratch root, and the reviewed clone received `git apply` of the current patch. The base clone was detached at `2122029`. Current patch/expected artifacts were copied into the reviewed clone for its identity probe. No main-tree test suite or prohibited checker mode was run. Repository writes by this review are confined to this canonical file; no branch/worktree, commit, push, Git-configuration change, registry edit, secret read, additional agent/model or originating-repository write was performed.

**Review read-boundary exception:** the selected old-rule census in `test_gate_rule_docs.py` internally reads shipped core files, including one tracked JSONL fixture under the credits probes. Its contents were not displayed, but this exceeded the intended JSONL read exclusion. That test was not repeated. The independent ownership comparison itself excluded all eight JSONL paths. This procedural exception limits the review-conduct claim; it is not evidence that the removal patch changed those files.

### All 55 original standards and their homes

I read all 1,276 original lines from `git show 2122029:core/.agent/docs/emerging-standards.md` against all 321 current lines. The comparison includes examples/checklists where they carry obligations, both meanings of G20, every retained severity and all seven retirement successors. The 55 entries account for 9 process + 39 conditional + 7 retired IDs. The following is the disposition map, not a substitute for the semantic read:

| Original IDs | Current rule or home checked |
|---|---|
| M1, M2, M3, M7, P1 | Same IDs: schema parity; complete API/tool capabilities; destructive registration plus confirmation/refusal; workflow/prerequisite/returns/errors/resource checks; real filtered count and reachable pages (`:92–125`). |
| M5, M6, G19, G20 (corrections), G36 | Same process IDs (`:32–54`, `:82–86`); intended Red, regression-sensitive assertions, reproduce-before-fix, independent approval and no silent guards. |
| G24, G25, G28, G29 | Same process IDs (`:56–80`): researched decisions, full-pipeline per-surface data/equivalence evidence, approval provenance and complete bottom-up wiring. |
| G1, G2, G3, G5, G6, G7, G8, G9, G12, G13 | Same IDs: recognizable controls; destructive applicability; scalable search; external refresh; exact fields; recognizable truncated values; registered spec inputs/check-before-regeneration/justified skip; all-column formatted-date search; stable dialog position; archived lookup distinct from active lists. |
| G11, G14, G15, G16, G17, G18 | Same IDs: cross-route ownership and one action; live dependent defaults preserving edits; visible/actionable mutation errors; real image rendering; multipart header behavior; complete shared mock updates and no new warnings. |
| G20 (dialogs), G21, G22, G23 | G20b, G21, G22, G23: unclipped app dialogs; direct selection, visible alternatives and active indication; valid default payload at the real endpoint; dirty cues, navigation, cancel/discard/save and focus/reduced-motion checks. UX1 severity is qualified by F-002. |
| G26, G27, G30, G31, G33, G35 | Same IDs: domain explanations, disclosure and restored persistence; bridge plus external indication; all-theme rendering and restored High token violation; project design system; safe motion; planned feedback plus review detection. Decorative symbols are qualified by F-003. |
| G37, G38, G39, E1, E2, UX2, UX3, DT1 | Same IDs: full input interactions; resolvable local concept definitions with authoritative citations; deterministic real-binary PTY evidence; seed outside the app network policy; wired GUI E2E; prerequisite explanation; selected picker label/clear; shared project date/time format and full data precision. |
| M4 | `testing-strategy.md:219–226` explicitly requires building bundles before testing compiled output. |
| G4, G10, G32, G34, UX1, DT2 | P1, G9, G30, G31, G21, DT1 respectively. The retirement note at `:321` retains the IDs and bars reuse. Product page size, date format, color values, component names and concrete style conventions are legitimate D-2 substitutions; F-002 records the narrower migrated severity label. |

Named external homes were opened again: `core/AGENTS.md:37–39` (M5/G19/G36), `tdd-implementation.md:15–29` (G19), `execution-corrections.md:189–200` and `plan-corrections.md:236–245` (G20), `human-decision-protocol.md:28–186`, `:246–284` (G24 and permitted decision clearance), `core/GUARDRAILS.md:29–39` (G28), and `testing-strategy.md:219–226` (M4). They hold the cited obligations. No new storage technology, component, shortcut transport or visual-token choice is demanded by D-9. Its reload tests enforce the original stored-state requirement; accessible control names and active-state semantics are supported by the original accessibility text/examples. Beyond the two notes, no additional material rule/check/severity loss or newly imposed product choice was established.

### Evidence, ownership and baseline results

Nine handoff receipt digests match independently. Current reader JSON contains exactly the baseline's **3,744** node IDs, one outcome per node, no deselection, collection error or collection skip: **3,739 passed, 4 failed, 1 skipped**. The six recorded program cases all exit 0 and have the expected case set. The raw log corroborates the counts and reports **2,299.50 seconds**, rather than round 1's **2,391.64 seconds**; the logs have different hashes. These are audited stored results, not a newly executed 3,744-test run. The fourth failure is precisely the planted-line leak; the other three are the named baseline failures, and the one skip is the declared Windows exclusion.

The foreign baseline/current inventories each contain **640** paths. Independent raw hashing of **623 permitted files** found zero mismatches and no additions/deletions. **17** paths were intentionally not opened for this audit: the nine excluded concurrent-work paths and eight JSONL files. Their contents cannot be independently certified byte-equal by this review. No excluded work was reviewed or altered.

Fresh base-versus-patched gate probes produce **refcheck 1 / sanitize 2 / agent-files 1** on each state, complete reports, and no added non-record finding. The pristine base refcheck has **38 unresolved references and 2 unclassified tools**; the saved plan-era main baseline's **41** includes plan-review records, as already explained in round 1. This is not evidence of 41 pristine-base findings. The comparison excludes only the plan's explicitly declared evolving record diagnostics (`check_gates.py:66–72`, `:184–217`), not new core failures. The agent-files result is 3/7 passed: four installed-project-file checks already fail at the base. The encoding program freshly exits 1 on both states with identical complete output (the same 17 BOM-less non-ASCII PowerShell paths).

Fresh targeted pytest on the base yields four failures: the three `KNOWN_FAILURES` and the leak naming the three planned files. The reviewed clone yields **14 passed, 3 failed**: the same three known failures; the leak is green. The three failure causes remain the stale billing-line pin, retained references to removed tools, and retained-test collection errors. No clone hygiene test or full suite was selected. These observations confirm the base exceptions independently rather than treating the handoff's summaries as fact.

### Checklist results and commands

In the commands below, `$w` is `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r2-work`, `$p` is `docs/execution/plans/2026-12-19-framework-only-removals`, and `$h` is `.agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md`. Payloads used the unfiltered RTK proxy route, redirected all streams, saved the child exit immediately, read the receipt and propagated that saved exit. `AGENT_MODEL_REGISTRY_HOME=P:/.agent` was set for clone gates/tests. Manual observations identify Codex as observer and have null exit.

| Check | Result | Command or manual procedure | Exit | Decisive observation |
|---|---|---|---|---|
| IR-1/2/3/6 application runtime, stubs, routes, new schemas | n/a | Codex inspected the patch surfaces | null | Documentation removal supplies no application runtime/stub/route/schema. |
| IR-4 generalization and full standards comparison | pass | Codex read all original/replacement entries, severity/scope/checks and named homes | null | F-001 fixed; six accompanying restorations hold; F-002/003 remain below the blocking threshold. |
| IR-5 test rigor | pass | Reuse round-1 grades after raw-byte identity for `test_orch_store.py` and its unchanged assertions | null | Adequate schema/help-inventory tests and Strong behavioral tests; no Weak assertion introduced. |
| IR-7 AC/deferral/lifecycle integrity | pass | `rtk proxy python -B core/tools/validate_closeout_artifacts.py --handoff $h --plan $p/implementation-plan.md` | 0 | All six ACs present; one decision logged; AC-6 awaits C4. |
| DR-1/5, exact state | pass | `rtk proxy python -X utf8 $w/identity.py` | 0 | 21 raw-byte matches; 22 base/tree/diff matches; both LF patch hashes independently reproduced. |
| DR-2/3/6 residual references and homes | pass | Codex reread cited homes; `rtk proxy rg -n --hidden -g '*.md' -g '!AGENTS.md' 'Lane fill|lane-fill|tools/(lane_fill|ready_list|ask_ledger)\.py|#(mcp-tool-standards|gui-standards|pagination-standards|date--time-formatting|gui-element-system-decisions|test-infrastructure-standards)' core/.agent core/templates` | 1 | No hits in the declared scope; retirement/home checks use actual text as described above. Unchanged reference/content sweeps reuse round 1. |
| DR-4 / PR negative cases | pass | `rtk proxy python -B -X utf8 $w/probes.py` | 0 | Actual G26-sentence deletion refused, child exit 1; all 22 clone postimages restored. Base and reviewed gates have no added material findings. |
| DR-5/7 evidence and AC-5 ownership | pass | `rtk proxy python -B -X utf8 $w/evidence_audit.py` | 0 | Nine hashes; complete 3,744-node outcomes; six programs; 623 foreign raw hashes unchanged, with 17 explicit exclusions. |
| DR-8 pending full gate and current handoff | pass | `rtk proxy python -B $p/check_gates.py handoff open` | 0 | `OK: handoff`; no full-suite success claimed. |
| PR / current 22-file text | pass | `rtk proxy python $p/check_gates.py post all` | 0 | Main tree: `OK: post`. |
| PR / known failures at base | pass | `rtk proxy python -B -m pytest -q -p no:cacheprovider -o addopts= --basetemp=$w/base-pytest scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak` (cwd `$w/base`) | 1 | Four expected failures at detached 2122029, with complete diagnostics retained. |
| PR / independent targeted result | pass | Same pytest command, `--basetemp=$w/reviewed-pytest`, adding `core/tools/tests/test_gate_rule_docs.py core/tools/tests/test_plan_check_docs.py` (cwd `$w/reviewed`) | 1 | 14 passed; three known failures only; leak passes. |
| PR / known red program | pass | `rtk proxy python -B -X utf8 $w/encoding.py` | 0 | Both encoding children exit 1 with byte-identical output. |
| Full suite / excluded byte contents | n/a | Codex honored C4 ordering and explicit read/review exclusions | null | Not run/not opened; no blanket certification of these surfaces. |

Supporting setup commands: `rtk proxy bash core/tools/preflight.sh --phase build` (0; five checks passed), `rtk proxy git clone --no-hardlinks P:/agentic-framework $w/reviewed` (0), the same clone at `$w/base` (0), `rtk proxy git checkout --detach 2122029` in the base clone (0), and `rtk proxy git apply P:/agentic-framework/docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch` in the reviewed clone (0). The uninstalled package's root `tools/preflight.sh` does not exist; rerouting to the shipped `core/tools/preflight.sh` produced the successful environment proof. Initial driver assertions were corrected to distinguish raw CRLF continuity from LF manifest identity; only the successful final audit above is evidence of continuity.

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r2-identity",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r2-work/identity.py",
  "cwd": ".",
  "scope": "22-file continuity and reviewed patch identity",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "HEAD 2a9e110 plus LF patch 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa",
  "output": "21_MAIN_RAW_BYTES_EQUAL_ROUND1 True; ALL_22_DIFFS_EQUAL_PATCH True; HEAD 2a9e1106a1320500d3987bfd57b2422bb948a76f."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r2-records",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r2-work/evidence_audit.py",
  "cwd": ".",
  "scope": "Current handoff receipts and permitted foreign-file bytes",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "HEAD 2a9e110 plus LF patch 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa",
  "output": "Nine receipt hashes match; 3744 complete reader outcomes (3739 passed, 4 failed, 1 skipped); six programs exit 0; inventories 640/640; 623 raw-byte comparisons, zero mismatches; 17 excluded paths."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r2-probes",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r2-work/probes.py",
  "cwd": ".",
  "scope": "Base and patched package gates plus corrected-rule negative probe",
  "phase": "targeted",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "HEAD 2a9e110 plus LF patch 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa",
  "output": "Base and patched child exits 1/2/1; no added non-record findings. Removed G26 persistence sentence: actual clone post WP-3 exit 1, not the reviewed text (after). Restored all 22 postimages."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "exec-r2-encoding",
  "command": "rtk proxy python -B -X utf8 C:/temp/agentic-framework/receipts/2026-12-19-framework-only-removals/exec-review-r2-work/encoding.py",
  "cwd": ".",
  "scope": "Base and patched encoding program",
  "phase": "targeted",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "HEAD 2a9e110 plus LF patch 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa",
  "output": "Both program children exit 1; complete outputs byte-identical, same 17 BOM-less non-ASCII script paths."
}
```

### Verdict and remaining stage

`approved` — **intent achieved: yes**, with F-002 and F-003 as non-blocking notes. F-001 is closed in both this section and the first Findings table. The reviewed LF patch is `2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa`.

This approval is of the current removal patch at the declared review threshold. It is not completion of C3–C5 or a full-suite result. The next required validation remains the one full C4 suite after approval; a content correction invalidates this digest's approval and requires the plan's review/evidence sequence again. The two narrow notes, manual lane-check limitation already accepted under D-1 A, excluded byte observations, and the originating drift warning remain disclosed residuals. No further reviewer action or product fix was performed.

🕐 Completed: 2026-12-19 19:03 (EST)
