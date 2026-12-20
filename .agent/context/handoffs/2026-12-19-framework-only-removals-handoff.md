---
date: "2026-12-19"
project: "2026-12-19-framework-only-removals"
meus: []
status: "complete"
action_required: "EXECUTE"
template_version: "2.2"
verbosity: "standard"
plan_source: "docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md"
build_plan_section: "none"
agent: "claude-opus-5-5"
reviewer: "codex (cli-dispatch, execution mode, ledger loop exec-2026-12-19-framework-only-removals)"
predecessor: "2026-12-19-framework-only-removals-plan-critical-review.md"
---

# Handoff: 2026-12-19-framework-only-removals-handoff

> **Status**: `complete`
> **Action Required**: `EXECUTE`

---

## Scope

**MEU**: none (`meus: []`).
**Build Plan Section**: none. This package has no `docs/BUILD_PLAN.md`.
**Predecessor**: the plan review, `.agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md`, `approved` in round 5.

**Goal.** Remove from core/ the text that belongs only to the product the package was extracted from, keep every rule and check that an adopter can use, and change nothing in the originating repository.

**What was done.** The reviewed patch went into the main tree, one package at a time, through
`check_gates.py apply`. It changes 22 files (+294 −1386). After round 1 of the execution
review, `emerging-standards.md` was corrected for finding F-001, and the patch was written again with
`check_gates.py freeze` (decision D-9 of the plan). The other 21 files are as they were. The digest of the patch is
now `2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa`. It was
`e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35` in round 1.

---

## Acceptance Criteria

The `Test(s)` cell names the `check_id` of the evidence records below.

| AC | Type | Description | Source | Test(s) | Status |
|----|------|-------------|--------|---------|--------|
| AC-1 | unit | The existing leak test names no file, except the planted line that a human keeps uncommitted in `core/AGENTS.md` | Local Canon | `leaks-after` | ✅ |
| AC-2 | unit | The lane rules hold the start check on the full record set, its repeat after a plan commit, the stop on a bad record, who may clear it, and the "no authority" rule. No file of WP-2 names the three missing tools | Human-approved (D-1 A) | `post-wp-2` | ✅ |
| AC-3 | unit | The standards file holds each kept rule of the ID table with severity, scope, rule and home, and the note of retired IDs | Local Canon | `post-wp-3`, `homes-read` | ✅ |
| AC-4 | unit | The product text of WP-2 and WP-4 is gone, and each check that an adopter can use is still there. The API spec check has one trigger and one skip rule in all its homes | Local Canon | `post-all` | ✅ |
| AC-5 | unit | The package gates report no new finding, and every file that this plan does not own has the same bytes | Local Canon | `compare` | ✅ |
| AC-6 | unit | Every test that reads a touched file passes, and so does the full suite, with the exceptions that the plan lists. No test that existed before is missing | Local Canon | `tests-full`, `tests-readers` | ✅ |

<!-- CACHE BOUNDARY -->

---

## Evidence

### FAIL_TO_PASS

| Test | Red Output | Green Output | File:Line |
|------|------------|--------------|-----------|
| `test_added_lines_hold_no_project_leak` | Names `orchestrator.md`, `execution-session.md` and `test_orch_store.py` (`leak-test-red`) | Names none of them. In the main tree one finding stays: the planted line of `core/AGENTS.md`, which a human keeps uncommitted. In a clean checkout the test passes | `core/tools/tests/test_credits_port.py:401` |

### Commands Executed

`$env:RECEIPTS_DIR` is `C:/Temp/agentic-framework/receipts/2026-12-19-framework-only-removals` and `$env:AGENT_MODEL_REGISTRY_HOME` is `P:/.agent` in every command. Each
row ran exactly as its Validation cell in `task.md` states it, in PowerShell 7. `receipt_sha256` is the digest of the receipt.

```json
{
  "schema_version": "evidence.v1",
  "check_id": "row1-baseline",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py save $env:RECEIPTS_DIR/base *> $env:RECEIPTS_DIR/r1-1.txt",
  "cwd": "P:/agentic-framework",
  "scope": "package gates and digests of the files of other owners, saved",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 without the patch, with the known uncommitted files of other owners",
  "output": "saved refcheck: exit 1\nsaved sanitize: exit 2\nsaved agent-files: exit 1\nsaved 640 files of other owners\nOK: save",
  "receipt_sha256": "1882b617a3b926c35244a99452780fb068e86b0ff7e13adf74bac23e1e54f03b"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "row1-collect",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py collect $env:RECEIPTS_DIR/base *> $env:RECEIPTS_DIR/r1-2.txt",
  "cwd": "P:/agentic-framework",
  "scope": "names of all tests, and the program cases, before the edits",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 without the patch, with the known uncommitted files of other owners",
  "output": "readers: 3744 tests\nreaders: 6 program runs\nfull: 7690 tests\nfull: 7 program runs\nOK: collect",
  "receipt_sha256": "396dd3c45025f988d68bdb65596ea8823e3c321be7925ef342ace3acf1ce1d3d"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "leak-test-red",
  "command": "python -m pytest core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak -q  (run by check_gates.py leaks … before)",
  "cwd": "P:/agentic-framework",
  "scope": "the existing leak test, before the edits",
  "phase": "red",
  "exit_code": 1,
  "result": "fail",
  "tested_state": "commit 2a9e110 without the patch, with the known uncommitted files of other owners",
  "output": "core/.agent/roles/orchestrator.md: local drive path: 4. Before each lane start, and after each plan-commit lan\ncore/.agent/roles/orchestrator.md: source project name: 4. Before each lane start, and after each plan-commit \ncore/.agent/workflows/execution-session.md: local drive path: Before the `CL` row, check the start. Write the \ncore/.agent/workflows/execution-session.md: source project name: Before the `CL` row, check the start. Write t\ncore/AGENTS.md: model slug: planted-pin: claude-fable-5-2\ncore/tools/tests/test_orch_store.py: local drive path: path = write_manifest(st, run, lane=f\"tree:P:/lane-{run"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "leaks-before",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py leaks $env:RECEIPTS_DIR/base before *> $env:RECEIPTS_DIR/r1-3.txt",
  "cwd": "P:/agentic-framework",
  "scope": "the red leak test names the three planned files and the planted line, and nothing else",
  "phase": "red",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 without the patch, with the known uncommitted files of other owners",
  "output": "OK: leaks",
  "receipt_sha256": "74787c4eb5e1ec9b3f0561e73b680299a96caf7ab0909c203311c7a7e119793c"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "post-wp-2",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py post WP-2 *> $env:RECEIPTS_DIR/r2-2.txt",
  "cwd": "P:/agentic-framework",
  "scope": "each file of WP-2 holds exactly the reviewed text",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "OK: post",
  "receipt_sha256": "cb9ff851463d12db7967f7ddd98a9bc8587263012bed30408a8637b7f559465a"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "leaks-after",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py leaks $env:RECEIPTS_DIR/base after *> $env:RECEIPTS_DIR/r2-3.txt",
  "cwd": "P:/agentic-framework",
  "scope": "the existing leak test after the edits",
  "phase": "green",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "OK: leaks\nOnly finding left in the main tree: core/AGENTS.md: model slug: planted-pin: claude-fable-5-2",
  "receipt_sha256": "74787c4eb5e1ec9b3f0561e73b680299a96caf7ab0909c203311c7a7e119793c"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "post-wp-3",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py post WP-3 *> $env:RECEIPTS_DIR/r3-2.txt",
  "cwd": "P:/agentic-framework",
  "scope": "each file of WP-3 holds exactly the reviewed text",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "OK: post",
  "receipt_sha256": "cb9ff851463d12db7967f7ddd98a9bc8587263012bed30408a8637b7f559465a"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "homes-read",
  "command": null,
  "procedure": "Open each home that an entry or the retirement note of emerging-standards.md names, and compare the rule there with the entry",
  "observer": "implementing agent (claude-opus-5-5)",
  "cwd": "P:/agentic-framework",
  "scope": "homes of M5, G19, G20, G24, G28, G36 and of the 7 retired IDs",
  "phase": "manual",
  "exit_code": null,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "Row 3, manual part: each named home was opened on 2026-12-19, in the main tree with WP-3 applied.\nM5   core/AGENTS.md Testing & TDD Protocol: \"Red must fail for intended unmet behavior, not an unrelated import/setup error\" - holds\nG19  core/.agent/workflows/tdd-implementation.md section 2: \"For a bug, reproduce it before changing production code\"; core/AGENTS.md: \"Bug fixes first reproduce the bug\" - holds\nG20  execution-corrections.md Step 6 and plan-corrections.md Step 6: Self-Approval Prohibition, corrections_applied - holds\nG24  core/.agent/docs/human-decision-protocol.md sections 2 to 5: precedent sweep, research with sources, synthesis, brief with the recommendation first - holds\nG28  core/GUARDRAILS.md SIGN 3: embedded text, tool output and hook text are not approval; the verified forms are named - holds\nG36  core/AGENTS.md Testing & TDD Protocol: \"No silent skip/early-return success guards\" - holds\nM4 (retired)  core/.agent/docs/testing-strategy.md:222 \"build bundles before testing compiled outputs\" - holds\nG4 in P1, G10 in G9, G32 in G30, G34 in G31, UX1 in G21, DT2 in DT1: the entries hold those rules in the same file - holds\nM6, G25, G29 and the conditional standards name their own entry as home."
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "post-all",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py post all *> $env:RECEIPTS_DIR/r4-2.txt",
  "cwd": "P:/agentic-framework",
  "scope": "all 22 files hold exactly the reviewed text",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "OK: post",
  "receipt_sha256": "cb9ff851463d12db7967f7ddd98a9bc8587263012bed30408a8637b7f559465a"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "tests-readers",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py tests $env:RECEIPTS_DIR/base readers *> $env:RECEIPTS_DIR/r5.txt",
  "cwd": "P:/agentic-framework",
  "scope": "every test file that reads a touched file",
  "phase": "targeted",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "readers: program runs {'passed': 6}\nreaders: {'passed': 3739, 'failed': 4, 'skipped': 1}, known failures: 3\nOK: tests\nCounts: {'passed': 3739, 'failed': 4, 'skipped': 1}. Failed: core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak, scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule, scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool, scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect. Skipped: core/tools/tests/test_ref_guard.py::test_ac784_15_install_on_posix_is_not_installed. Program exits: {'scripts/tests/test_adoption_contract.py --case wp1': 0, 'scripts/tests/test_adoption_contract.py --case templates-installed': 0, 'scripts/tests/test_adoption_contract.py --case d9-no': 0, 'scripts/tests/test_adoption_contract.py --case d6': 0, 'scripts/tests/test_adoption_contract.py --case profile-permissions': 0, 'scripts/tests/test_adoption_contract.py --case lane-gate': 0}",
  "receipt_sha256": "ac6dc43744542a356b83ad4fa10b74e846c102560b7627308aeaef529226b1a5"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "compare",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py compare $env:RECEIPTS_DIR/base *> $env:RECEIPTS_DIR/r6.txt",
  "cwd": "P:/agentic-framework",
  "scope": "package gates and the bytes of every file of other owners, against the baseline",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/lane_fill.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/ready_list.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:90  ->  core/AGENTS.md:37ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:90  ->  core/GUARDRAILS.md:29ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\n  note: UNCLASSIFIED-TOOL  tools/ask_ledger.py  (2 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:335)\n  note: UNCLASSIFIED-TOOL  tools/lane_fill.py  (5 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330)\n  note: UNCLASSIFIED-TOOL  tools/ready_list.py  (4 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330)\n  note: UNCLASSIFIED-TOOL  tools/review_missing_fixture.py  (1 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:245)\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/lane_fill.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/ready_list.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:90  ->  core/AGENTS.md:37ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:90  ->  core/GUARDRAILS.md:29ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\n  note: UNCLASSIFIED-TOOL  tools/ask_ledger.py  (2 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:335)\n  note: UNCLASSIFIED-TOOL  tools/lane_fill.py  (5 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330)\n  note: UNCLASSIFIED-TOOL  tools/ready_list.py  (4 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330)\n  note: UNCLASSIFIED-TOOL  tools/review_missing_fixture.py  (1 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:245)\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\nOK: compare",
  "receipt_sha256": "90f559b75d5fe62299a4b9b76d71909fae1b0f61f59d05dfa848b04de57a4751"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "row7-no-hub",
  "command": "python -c \"import pathlib,sys; sys.exit(1 if pathlib.Path('docs/BUILD_PLAN.md').exists() else 0)\" *> $env:RECEIPTS_DIR/r7.txt",
  "cwd": "P:/agentic-framework",
  "scope": "BUILD_PLAN hub: n/a",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "exit 0, no output: docs/BUILD_PLAN.md does not exist"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "tests-full",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py tests $env:RECEIPTS_DIR/base full *> $env:RECEIPTS_DIR/c4-2.txt",
  "cwd": "P:/agentic-framework",
  "scope": "the full suite, in the main tree, after the approval",
  "phase": "full",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "full: program runs {'passed': 6, 'failed': 1}\nfull: {'passed': 7682, 'failed': 4, 'skipped': 4}, known failures: 3\nOK: tests\nCounts: {'passed': 7682, 'failed': 4, 'skipped': 4}. Failed: core/tools/tests/test_credits_port.py::test_added_lines_hold_no_project_leak, scripts/tests/test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule, scripts/tests/test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool, scripts/tests/test_instantiate_credits_nonwin.py::test_retained_python_tests_collect. Skipped: core/tools/tests/test_ref_guard.py::test_ac784_15_install_on_posix_is_not_installed, scripts/tests/test_fleet_proof.py::test_ac1026_10_a_file_link_out_of_the_slot_gives_result_outside_slot, scripts/tests/test_fleet_run.py::test_ac29_posix_a_real_group_that_ignores_sigterm_is_killed, scripts/tests/test_fleet_unix_member.py::test_ac1026_12_posix_a_real_group_gets_the_shard_env_and_is_killed. Program exits: {'scripts/tests/test_adoption_contract.py --case wp1': 0, 'scripts/tests/test_adoption_contract.py --case templates-installed': 0, 'scripts/tests/test_adoption_contract.py --case d9-no': 0, 'scripts/tests/test_adoption_contract.py --case d6': 0, 'scripts/tests/test_adoption_contract.py --case profile-permissions': 0, 'scripts/tests/test_adoption_contract.py --case lane-gate': 0, 'scripts/tests/test_ps1_encoding.py': 1}",
  "receipt_sha256": "de734e4e86a9148386ed4c9de3a94349bb264ff3b143d2aa16e05ce17d647822",
  "fresh": true,
  "snapshot": false
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "compare-c4",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py compare $env:RECEIPTS_DIR/base *> $env:RECEIPTS_DIR/c4-3.txt",
  "cwd": "P:/agentic-framework",
  "scope": "package gates and files of other owners, on the approved state",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/lane_fill.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/ready_list.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:92  ->  core/AGENTS.md:37ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:92  ->  core/GUARDRAILS.md:29ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:356  ->  core/AGENTS.md:37ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:356  ->  core/GUARDRAILS.md:29ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\n  note: UNCLASSIFIED-TOOL  tools/ask_ledger.py  (4 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNCLASSIFIED-TOOL  tools/lane_fill.py  (9 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNCLASSIFIED-TOOL  tools/ready_list.py  (8 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNCLASSIFIED-TOOL  tools/review_missing_fixture.py  (3 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/lane_fill.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:330  ->  tools/ready_list.py\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:92  ->  core/AGENTS.md:37ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:92  ->  core/GUARDRAILS.md:29ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:356  ->  core/AGENTS.md:37ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md:356  ->  core/GUARDRAILS.md:29ΓÇô39\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\n  note: UNCLASSIFIED-TOOL  tools/ask_ledger.py  (4 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNCLASSIFIED-TOOL  tools/lane_fill.py  (9 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNCLASSIFIED-TOOL  tools/ready_list.py  (8 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNCLASSIFIED-TOOL  tools/review_missing_fixture.py  (3 site(s), e.g. .agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md:241)\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-corrections.md:191ΓÇô193\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:273  ->  core/.agent/workflows/plan-critical-review.md:256,287ΓÇô291\n  note: UNRESOLVED  .agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md:444  ->  tools/_fw_hashdiff.py\nOK: compare",
  "receipt_sha256": "7608b6f61018f7c54c78fa1c25fd97ee2ebe1f8c32fb2bfc5ddc8fcf8df3d65e"
}
```

```json
{
  "schema_version": "evidence.v1",
  "check_id": "approved-c4",
  "command": "python docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py approved $env:RECEIPTS_DIR/c2-state.json *> $env:RECEIPTS_DIR/c4-1.txt",
  "cwd": "P:/agentic-framework",
  "scope": "receipt of C2, ledger, verdict and review file approve this patch",
  "phase": "static",
  "exit_code": 0,
  "result": "pass",
  "tested_state": "commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners",
  "output": "OK: approved",
  "receipt_sha256": "b7ee44537b4860568dfaee5bc57890e185215a7fb038b7dd359a6dc25a477c72"
}
```

### Quality Gate Results

`pre-review (targeted)`:

```
readers: program runs {'passed': 6}
readers: {'passed': 3739, 'failed': 4, 'skipped': 1}, known failures: 3
OK: tests
compare: OK: compare
```

`post-approval (full)`:

```
scope: full
full: program runs {'passed': 6, 'failed': 1}
full: {'passed': 7682, 'failed': 4, 'skipped': 4}, known failures: 3
OK: tests
compare: OK: compare
input identity: commit 2a9e110 plus the reviewed patch (digest 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa), with the known uncommitted files of other owners
```

### Gate failures that existed before this work

Nobody has to fix them for this plan. They are listed so that nobody takes them for new ones.

| Gate or test | State at the base | Cause |
|---|---|---|
| `scripts/refcheck.py` | exit 1: 41 unresolved references, 2 unclassified tools | Old plans, proposals and reviews, and the template names of one skill |
| `scripts/sanitize.py --verify` | exit 2 | It repeats the findings of `refcheck.py` |
| `core/tools/validate_agent_files.py` | exit 1: 4 of 7 checks | It looks for files that only an installed project has |
| `test_fleet_agent.py::test_ac38_the_skills_hold_the_member_route_and_the_billing_rule` | fails | `KNOWN_FAILURES` |
| `test_instantiate_credits_nonwin.py::test_no_retained_python_file_needs_a_removed_tool` | fails | `KNOWN_FAILURES` |
| `test_instantiate_credits_nonwin.py::test_retained_python_tests_collect` | fails | `KNOWN_FAILURES` |
| `scripts/tests/test_ps1_encoding.py` (a program) | exit 1 | Red at the base. Its output must stay the same |

---

## Changed Files

| File | Action | Lines | Summary |
|------|--------|-------|---------|
| `README.md` | modified | +1 −2 | The sentence that says the orchestrator store is not in the package goes |
| `core/.agent/docs/agentic-methodology.md` | modified | +9 −9 | The state of the originating project is no longer given as the adopter's |
| `core/.agent/docs/commands.md` | modified | +4 −14 | Scaffold commands that do not exist go; one wrong sentence is corrected |
| `core/.agent/docs/development-lifecycle.md` | modified | +14 −38 | Product examples, a count table and links to files that do not ship go |
| `core/.agent/docs/emerging-standards.md` | modified | +209 −1164 | Rewritten: 48 rules without the product's history, a place for the project's rules, a note of 7 retired IDs |
| `core/.agent/docs/testing-strategy.md` | modified | +10 −11 | A link to a skill that does not ship goes; examples name kinds of components |
| `core/.agent/roles/orchestrator.md` | modified | +8 −13 | `## Lane fill` becomes `## Lanes` with six rules and no tool step |
| `core/.agent/skills/pre-handoff-review/SKILL.md` | modified | +8 −27 | Searches use the project's test roots; the history table goes. The ten checks stay |
| `core/.agent/workflows/create-plan.md` | modified | +10 −29 | §4A checks the conditional standards; closeout item 5 is the API spec check of PROFILE D6 |
| `core/.agent/workflows/execution-corrections.md` | modified | +3 −19 | The allowed writes and checks come from the plan and PROFILE D6 |
| `core/.agent/workflows/execution-critical-review.md` | modified | +1 −1 | Names each source root of the project, not `packages/` |
| `core/.agent/workflows/execution-session.md` | modified | +2 −2 | The start check before row `CL` refers to those rules |
| `core/.agent/workflows/next-project.md` | modified | +3 −3 | The scans use the project's roots; the targeted check is the registered one |
| `core/.agent/workflows/plan-corrections.md` | modified | +2 −2 | Names each source root of the project, not `packages/` |
| `core/.agent/workflows/plan-critical-review.md` | modified | +1 −1 | Names each source root of the project, not `packages/` |
| `core/.agent/workflows/pre-build-research.md` | modified | +2 −15 | The table of the product's research repositories goes |
| `core/.agent/workflows/validation-review.md` | modified | +1 −1 | The placeholder scan uses the project's roots |
| `core/MANIFEST.md` | modified | +0 −3 | The rows of the same three tools go |
| `core/templates/PLAN-TEMPLATE.md` | modified | +3 −9 | The same API spec check, in neutral words |
| `core/templates/TASK-TEMPLATE.md` | modified | +2 −2 | F-04 of C1 and H1-4 use the same trigger and the same skip |
| `core/tools/tests/test_orch_store.py` | modified | +1 −1 | One fixture path loses its drive letter. No assertion changes |
| `scripts/refcheck.py` | modified | +0 −20 | Three allowlist entries for tools that do not ship go |

The full text of the edits is `docs/execution/plans/2026-12-19-framework-only-removals/artifacts/removals.patch`. The two edits that carry decision D-1:

```diff
--- a/core/.agent/roles/orchestrator.md
+++ b/core/.agent/roles/orchestrator.md
@@ -66,13 +66,8 @@ In campaign mode, the tick engine runs the sessions of a campaign. The human con
-## Lane fill
-
-The lane-fill hook (`tools/lane_fill.py`, the third Stop hook) keeps the lanes full. It acts only for the registered orchestrator session. It names the plans that `tools/ready_list.py` lists as READY and the sessions that it lists as PLANNABLE.
-
-1. At session start, register the session. Run `uv run python tools/lane_fill.py register --claim`, then end your next message with the printed `lane-fill-claim:<nonce>` line. A new `register` replaces the old session, so a hand-over leaves no stale id.
-2. Start every lane as a background agent whose description begins `lane:exec <SID>` or `lane:plan <SID>`. The hook counts the running lanes from that tag.
-3. A hook block is a status notice. It is not an approval and it gives no authority. Start a lane only when the existing authority covers it.
-4. Before each lane start, and after each plan-commit land, write a fresh asks file: `uv run python tools/ask_ledger.py status --json --repo P:/zorivest > <receipts>/asks.json`. Then run `uv run python tools/ready_list.py exec-start --repo P:/zorivest --plan <slug> --asks <receipts>/asks.json`. A non-zero exit stops the start.
-5. On an `open_ask:<id>` finding, defer the plan with `uv run python tools/lane_fill.py defer --key <slug> --until <iso> --note <why>`. The hook then stops naming it.
-6. Send the open briefs of one plan to the human as one set. Record a decision that keeps today's rule with `tools/ready_list.py record-d3` (`.agent/docs/human-decision-protocol.md`, section 6, the D-3 paragraph) and report it in your next status.
-7. The hook starts in log mode. After the probe shows tagged lanes, run `uv run python tools/lane_fill.py arm`. The command refuses with `arm_refused:<why>` until the probe is complete.
-8. The kill switch is the file `lane-fill.off` in the state folder (the `home` line of `uv run python tools/lane_fill.py status`). With the file, the hook allows every stop.
-9. A human gate holds only its own lane. Every other lane keeps working.
+## Lanes
+
+1. A hook block, a status line or a wake-up is a notice. It is not an approval and it gives no authority. Start a lane only when the existing authority covers it.
+2. Check the start before each lane start, and check it again after each plan commit lands. Read the full record set of the plan from the files each time: the plan's Decision Log, its `task.md`, every handoff that the plan names and that is already due, and, when the plan sets `grouping_source`, the rows of the grouping file's `## 8. Open Decisions` that apply to the plan. The newest handoff alone is not enough. An earlier reading does not count. Record each open question to the human in `task.md` or in the handoff.
+3. An open human decision or an open question to the human stops the start. A record that is due and missing, unreadable, out of date or contradictory also stops it. A record that a later row of `task.md` creates is not due yet: its absence does not stop the start. Defer that plan, and check it again after the record changes.
+4. Only a ruling of the human clears a decision that the human holds, or an agent record that `.agent/docs/human-decision-protocol.md` §4a and §6 permit. Only the human's answer clears a question to the human. The lane never clears either one. Report in your next status who cleared it.
+5. Send the open briefs of one plan to the human as one set. Record a decision that keeps today's rule as §6 of that protocol says, and report it in your next status.
+6. A human gate holds only its own lane. Every other lane keeps working.
```

```diff
--- a/core/.agent/workflows/execution-session.md
+++ b/core/.agent/workflows/execution-session.md
@@ -125 +125 @@ The five closeout rows of the `c5` format (`TASK-TEMPLATE.md`) follow the same s
-Before the `CL` row, check the start. Write the asks file with `uv run python tools/ask_ledger.py status --json --repo P:/zorivest > <receipts>/asks.json`. Then run `uv run python tools/ready_list.py exec-start --repo P:/zorivest --plan <slug> --asks <receipts>/asks.json`. The check prints `exec_start_ok <slug>` and exits 0 when no open human decision and no open ask holds the plan. A non-zero exit stops the start: the lane reports each finding line to the orchestrator and does not run `CL`. A human ruling or the orchestrator's `record-d3` record clears a finding. The lane never clears it.
+Before the `CL` row, the orchestrator checks the start (`.agent/roles/orchestrator.md` §Lanes, items 2 to 4). A session with no orchestrator does the same check itself. The check reads the full record set of item 2, not only the newest handoff. An open human decision, an open question to the human, or a due record that is missing, unreadable, out of date or contradictory stops the start: the lane reports it to the orchestrator, or to the human when there is none, and does not run `CL`. The lane never clears a decision or a question.
@@ -163 +163 @@ Key rules during execution:
-> **Why this step exists**: Analysis of 7 critical review handoffs (37+ review passes) revealed 10 recurring patterns that caused 4-11 passes per project. This protocol catches those patterns before submission, targeting 2-3 passes.
+> **Why this step exists**: In the originating project, an analysis of 7 critical review handoffs (37+ review passes) revealed 10 recurring patterns that caused 4-11 passes per project. This protocol catches those patterns before submission, targeting 2-3 passes.
```

---

## Codex Validation Report

The execution review is in `.agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md`.

### Points raised for the reviewer

1. The plan review approved the first text in round 5. Round 1 of the execution review found F-001 in it. The current text has a correction in one file, `core/.agent/docs/emerging-standards.md`. Round 2 of the execution review approved it.
2. Row 5 shows 4 failed tests and 3 known failures. The fourth is the leak test. It fails in the main tree only because of the planted line in `core/AGENTS.md`, and the check accepts that one finding and no other (`leak_errors` in `check_gates.py`).
3. After the plan commit, the headers of both plan files changed from `draft` to `in_progress`, the status cells of `task.md` changed, and row PC of `task.md` now names the commit. Nothing else in the plan folder changed.
4. Row PC was run once right after the plan commit, and it passed. A second run after the header change refused, as it must: `task.md` then held changes that `HEAD` does not. The receipt `pc.txt` was written again from the committed state of the two files, and then the edited files were put back.
5. The working tree also holds work of other owners: `.agent/context/known-issues.md`, `.agent/context/known-issues.yaml`, the planted line in `core/AGENTS.md`, `.serena/`, and the watchdog fix (`.agent/fleet/feeder_watchdog.sh`, `.agent/fleet/register-watchdog.ps1`, `scripts/tests/test_feeder_watchdog.py` and its review file). They are not part of this work and will not be in its commit.
6. The correction goes further than F-001. All 55 original standards were compared with the new text again, and G11, G14, G21, G27, G30 and G35 got back smaller parts of their rule, check or severity.
7. The receipts of `post`, `leaks … after`, row 5 and row 6 are from the corrected text. The receipts of `apply` (rows 2 to 4) and the baseline are from before the correction. The receipts of round 1 are kept in the folder `round1` of the receipts.

---

## Hand-off to the originating repository

Nothing in that repository was changed. Its drift check compares both copies. Ten of the changed files are not on its
list of accepted differences: `agentic-methodology.md`, `emerging-standards.md`, `orchestrator.md`,
`pre-handoff-review/SKILL.md`, `execution-corrections.md`, `next-project.md`, `plan-corrections.md`,
`plan-critical-review.md`, `pre-build-research.md` and `validation-review.md`. Someone must add them there. Until
then, the drift check reports them as drift. The list does not affect the sync tool. In a dry run on 2026-12-19 the sync
would have overwritten none of the ten: eight stopped as conflicts and two needed no change. (Corrected after closeout:
this section first said that a later sync could bring the old text back.)

## Follow-ups outside this plan

- **F14 of the plan review (not blocking).** `core/tools/validate_closeout_artifacts.py` reads only the first
  `## Findings` table of a review file. After a correction round, the rows there stay `open` unless the reviewer also
  updates the Status cells of that first table. The repair of the parser needs its own plan.
- **F-002 of the execution review (Low, not blocking).** The Critical severity of the retired UX1 is only partly
  carried into G21 of `emerging-standards.md`.
- **F-003 of the execution review (Medium, not blocking).** G26 no longer says to hide decorative emoji and symbols
  from assistive technology. An edit of that file voids the approval of this patch, so both notes need a later change.
- **Reflection check.** `core/tools/validate_closeout_artifacts.py` resolves the `plan_source` of a v3 reflection below
  `core/`. In this repository the value must start with `../docs/`.
- **Reflection facts.** The time buckets and the commit count of `core/tools/reflection_facts.py` are not right for this
  session. The reflection says so.
- The items of "Out of Scope" in the plan stay as they are.

---

## Decision Log

```yaml
decision_log:
  - id: D-1
    stage: planning
    question: "What should the package say about keeping lanes full?"
    resolution: human
    class: product-preference
    chosen: "A. Keep the rules, drop the tool steps"
    source_tag: Human-approved
    precedents: ["docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md — User Review Required: a proceed with no other word accepts option A"]
    research: { engine: none, sources: [] }
    reasoning: "Option A keeps the control and removes only the steps that cannot work. B would lose the check before a lane start, and C is a port with its own plan"
    human_message_reference: "USER_EXPLICIT 2026-12-19 'commit and push the plan, then proceed'"
```

---

## History

| Event | Date | Agent | Detail |
|-------|------|-------|--------|
| Plan committed and pushed | 2026-12-19 | claude-opus-5-5 | `2a9e110`, on the human's word |
| Created | 2026-12-19 | claude-opus-5-5 | Rows 1 to 7 done |
| Execution review, round 1 | 2026-12-19 | codex | `changes_required`: F-001, G26 lost the rule that the app remembers the state of the help |
| Corrections applied | 2026-12-19 | claude-opus-5-5 | F-001 and six smaller losses of the same kind corrected, patch frozen again, rows 5 and 6 run again |
| Execution review, round 2 | 2026-12-19 | codex | `approved`: F-001 closed. F-002 (Low) and F-003 (Medium) are not blocking and are listed as follow-ups |
| Reflection and metrics | 2026-12-19 | claude-opus-5-5 | Row C3 done |
| Full suite, closed | 2026-12-19 | claude-opus-5-5 | Row C4 done on the approved state. The commit waits for the human's word |
