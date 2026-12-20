---
project: "2026-12-19-framework-only-removals"
date: "2026-12-19"
source: "docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md (user request of 2026-12-19; no build-plan section)"
meus: []
status: "complete"
template_version: "2.4"
---

# Implementation Plan: Framework-Only Removals

> **Project**: `2026-12-19-framework-only-removals`
> **Build Plan Section(s)**: none. This package has no `docs/BUILD_PLAN.md`; the source is the human's request of 2026-12-19: "create plan to do the changes like the removal that only applies to this framework".
> **Status**: `complete`

---

## Goal

Remove from `core/` the text that belongs only to the product the package was extracted from, keep every
rule and check that an adopter can use, and change nothing in the originating repository.

| # | What an adopter gets today | After this plan |
|---|---|---|
| 1 | The orchestrator role and the execution workflow tell the agent to run three tools that the package does not ship, with `--repo P:/zorivest` | The same rules, followed by reading the plan files. Nothing names a missing tool |
| 2 | `emerging-standards.md`: 1,276 lines, mostly records of one product's screens, tool server and broker data | 321 lines: every rule that another project can use, without the product's history and examples, and a place for the adopter's own rules |
| 3 | The planning and task templates have a GUI check and an API spec check that name files which do not ship | The same two checks in neutral words. The spec check runs when any input of the spec changed, as the project registers it |
| 4 | A research table that points to trading repositories and to `p:\TradeLogger` | The agent looks at the repositories that the project's own research names |
| 5 | Review, correction and readiness workflows that scan `packages/` and `tests/` only | They scan the source and test roots of the project, and the readiness check runs the targeted check that the project registers |
| 6 | Small leftovers in more files | Removed or corrected |

Size: 22 files, 294 lines added, 1,386 removed. No shipped code or schema changes and no new test. The
package's `scripts/refcheck.py` loses three allowlist entries, and one existing test changes one line.

**Why the leak stayed.** A test for this exists: `test_added_lines_hold_no_project_leak` in
`core/tools/tests/test_credits_port.py`. It turned red on 2026-12-04, when commit `a9b03fc` added a test
fixture with the harmless path `P:/lane-…`. The real leaks came on 2026-12-15 (`853bff3`), behind a test
that was already red. WP-2 changes that one fixture line, so the test is green again in a clean checkout and can
catch the next leak. (`scripts/sanitize.py` searches for a placeholder name only, so it could not see this.)

## Change test

| Question | Answer |
|---|---|
| **Need:** what goes wrong today? | An agent that follows `execution-session.md:125` runs a tool that does not exist, with a path that does not exist. An adopter that plans work reads a long standards file, and most of it is another project's history |
| **Remove:** can this be a removal? | Yes. Net −1,093 lines |
| **One home:** where does each rule live? | Each kept rule names its home. A rule with no other home stays in full |
| **Reader:** who reads it, and when? | Planner, orchestrator, reviewer and corrections agent of an adopter project |
| **Check before prose:** can a check hold it? | Yes. The existing leak test holds it once it is green again |
| **By hand first:** was it tried? | Yes. Every edit was rehearsed in a throwaway clone (see Rehearsal evidence) |

## Context Tool Decision

```yaml
context_tool_decision:
  phase: planning_and_execution
  eligible_tools: []
  decision: not_applicable
  eligibility_basis: "graphify-out/graph.json is absent in this repository. Headroom is installed, but the payloads here are source code and exact evidence, which are bypass classes in core/.agent/docs/context-tool-decision-gate.md."
  human_message_reference: null
```

## Handoff Set

| Scope | Canonical handoff |
|---|---|
| project (`meus: []`) | `.agent/context/handoffs/2026-12-19-framework-only-removals-handoff.md` |

The rolling reviews are `.agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md`
and `.agent/context/handoffs/2026-12-19-framework-only-removals-implementation-critical-review.md`.

## Work Packages and Context Lifecycle

| ID | Work | depends_on | context_strategy | durable_outputs |
|---|---|---|---|---|
| WP-1 | Baseline, and the existing leak test, red | — | `shared` | Baseline receipts |
| WP-2 | The leaks, the lane text and the research table | WP-1 | `shared` | 6 files |
| WP-3 | The standards file and the docs that point into it | WP-2 | `shared` | 5 files |
| WP-4 | Planning, review and correction workflows, plan and task templates, small leftovers | WP-3 | `shared` | 11 files |
| WP-5 | Tests, gates and closeout | WP-4 | `shared` | Receipts; handoff; reviews; reflection; metrics row |

`isolated` is not used. **Lane ownership is omitted.** This is a plan for the main tree of the package's own
repository, which has no `.agent/credits/worktree.json`. The template's `CL`, `B` and `AP` rows need a scratch
clone, so they do not apply. The lane tool would refuse this plan (`ownership_bad:no_ownership`). That is
correct: nobody may run this plan as a lane. Rows run in order on `main`.

## User Review Required

> [!IMPORTANT]
> **Run parameters:** `manual`. Run parameters are disabled in this repository (`policy_missing`).
> Execution starts only on the human's typed "proceed" after the plan review returns `approved`. Every
> commit needs the human's typed direction. Nothing is pushed.
>
> **Review limits:** `repo` (`core/.agent/review-limits.json`). A grant of the human to one loop is in that loop's ledger.
>
> **One decision is for the human: D-1**, below. A "proceed" with no other word accepts option A.

### D-1: What should the package say about keeping lanes full?

The text came in on 2026-12-15 (commit `853bff3`), on purpose, as a port. Its tools did not come with it.

| Option | Result | Cost |
|---|---|---|
| **A. Keep the rules, drop the tool steps (recommended)** | The agent still checks open decisions before each lane start and after each plan commit. A missing or contradictory record stops the start. Nothing names a missing tool | The agent checks by reading, so it can miss an open question that a tool would find. To get the automation back later costs the port of option C |
| B. Remove the text completely | Shortest text | The check before a lane start is lost. That check is a control, so this option weakens the package |
| C. Ship the three tools too | The automated version | A port of three tools with their tests and one more Stop hook, in its own plan |

A is recommended because it keeps the control and removes only what cannot work. **If the human picks C**,
this plan still runs as written: the text of option A is the interim text, and the port plan replaces it.
**If the human picks B**, this plan stops and returns to review, because the patch changes.

---

## Proposed Changes

**The edits are already written.** `artifacts/removals.patch` holds them. `artifacts/expected.json` holds, for
each file, its package, its digest before and its digest after. These two files are the contract, and the
tables below explain them. `check_gates.py apply` refuses a file that is not at its reviewed start, and
`check_gates.py post` refuses a file that is not exactly the reviewed text.

**If the text must change** (the patch does not apply, or a review finds a defect), nobody edits by hand and
carries on. Change the files, run `check_gates.py freeze`, record the amendment in the Decision Log, and get a
new review approval for the new digest. Before execution that is a plan review. After row 4 it is the
execution review of row C2, which must name the digest of the patch.

### WP-1: Baseline

1. `check_gates.py save` stores the output of the three package gates and the digest of the raw bytes of every
   file that this plan does not own, in the whole tree: committed, changed and untracked. It leaves out only
   the records of this plan, the metrics table that row C3 extends, and what git ignores. The gates are **already red** before this plan (`refcheck.py` exit 1,
   `sanitize.py --verify` exit 2, `validate_agent_files.py` exit 1). So this plan is held to "no new finding
   against the baseline", not to "green". An incomplete gate report is refused, as baseline and as result.
2. `check_gates.py collect` stores the names of the tests that exist, and the results of the test files that are programs. A later run that
   misses one is refused. `test_ps1_encoding.py` is already red, so its output must stay the same.
3. The existing leak test must be **red** and name exactly three files: `core/.agent/roles/orchestrator.md`,
   `core/.agent/workflows/execution-session.md` and `core/tools/tests/test_orch_store.py`.
4. In the main tree it also names `core/AGENTS.md`, because of the `planted-pin` line there. That line is
   deliberate and uncommitted (`docs/execution/plans/2026-09-26-governance-migration/rule-preservation.md:30`).
   This plan leaves it alone. `check_gates.py leaks` allows that exact line and nothing else.

### WP-2: The leaks and the lane text

| File | Change |
|---|---|
| `core/.agent/roles/orchestrator.md:66-78` | `## Lane fill` becomes `## Lanes` with six rules: (1) a hook block, a status line or a wake-up is a notice and gives no authority; (2) the start check runs before each lane start and again after each plan commit, on the full record set read fresh: the plan's Decision Log, `task.md`, every handoff that is due, and the open decisions of the grouping file when the plan has one; (3) an open human decision or question stops the start, and so does a record that is due and missing, unreadable, out of date or contradictory, while a record that a later row creates is not due yet; (4) only a human ruling, or an agent record that the decision protocol permits, clears a decision, and only the human's answer clears a question; the lane clears neither; (5) the open briefs of one plan go to the human as one set; (6) a human gate holds only its own lane |
| `core/.agent/workflows/execution-session.md:125` | The same start check, by reference to those rules. The lane reports the stop and does not run `CL` |
| `core/MANIFEST.md:331-333`, `scripts/refcheck.py:337-356` | The rows and the allowlist entries for the three missing tools go |
| `core/tools/tests/test_orch_store.py:721` | The fixture lane `tree:P:/lane-{run}` becomes `tree:/lane-{run}`. No assertion changes |
| `core/.agent/workflows/pre-build-research.md:51-52, 60-73` | The "Known Feature → Repo" table goes. The search step points to the repositories that the project's own `docs/research/` names |

### WP-3: The standards file

`core/.agent/docs/emerging-standards.md` keeps its opening part (purpose, use and entry template), with three
lines of it corrected. Then come three sections: rules for every project, rules for a project that has the named surface, and an empty section for
the adopter's own rules. A kept rule keeps its ID, its severity and its check. Only the product's names,
history and examples go. A rule stays when it is a check on behavior that any project with the surface can run.
A rule that fixed one valid choice of the product (a pixel size, a color, a date format, a folder) keeps its purpose and
its check, and the project's own choice replaces the product's. An ID goes only when another entry or document holds its whole rule.

**What happens to each ID**

| IDs | Result | Reason |
|---|---|---|
| M5, M6, G19, G20 (corrections agent), G24, G25, G28, G29, G36 | **Process Standards** (9) | They are about the work, not about a product. Tests and workflows cite some of them |
| M1, M2, M3, M7, P1 | **Conditional Standards**: tool server and API (5) | Any project with a tool server or a paginated API can use them |
| G1, G2, G3, G5, G6, G7, G8, G9, G11, G12, G13, G14, G15, G16, G17, G18, G20b, G21, G22, G23, G26, G27, G30, G31, G33, G35, G37, G38, G39, DT1, E1, E2, UX2, UX3 | **Conditional Standards**: GUI, API with a GUI, terminal UI (34) | Any project with that surface can use them. The file says which surface. G20b is the old second meaning of G20: dialogs. G26 also holds for a feature with domain-specific logic that has no help yet |
| M4, G4, G10, G32, G34, UX1, DT2 | Retired as entries (7). Each rule lives on | M4: `testing-strategy.md` says to build the bundle before a test of the compiled output. G4 is in P1, G10 in G9, G32 in G30, G34 in G31, UX1 in G21, DT2 in DT1 |

The 55 entries of the base become 48. The file lists the retired IDs in one note, so an old record that names one still makes sense and nobody
uses the number again. The full old text stays in the git history, and the originating repository still uses it.

| File | Change |
|---|---|
| `core/.agent/docs/development-lifecycle.md` | The product's examples, the category count table and three links to files that do not ship go. Product paths and issue examples become neutral. The summary of the API spec check points to G8. The lint rule of the originating project is named as that project's |
| `core/.agent/docs/agentic-methodology.md` | Text that gives the state of the originating project as the adopter's own goes. Its history stays only where the text names it as history. Examples name kept rules. The scan uses the project's roots |
| `core/.agent/docs/testing-strategy.md` | The link to a skill that does not ship goes, and the line points to G39. The example test tree and the table of what to test name kinds of components, not the product's entities |
| `core/.agent/docs/commands.md` | Scaffold commands that do not exist here go. A sentence that says `output-evidence-policy.md` is not ported is corrected, because the file ships |

### WP-4: Workflows and small leftovers

| File | Change |
|---|---|
| `core/.agent/workflows/create-plan.md` | §4A becomes a check of the conditional standards. Closeout item 5 becomes the API spec check that PROFILE D6 registers. It runs when an input of the spec changed, also a shared schema. A skip needs evidence that no input changed or that no check is registered. Step and item numbers stay, because other text and one test refer to them. The title of §4A changes |
| `core/templates/PLAN-TEMPLATE.md` | The OpenAPI section becomes a neutral API spec section with the same trigger and the same skip. PROFILE D6 also permits a manual procedure. Then the agent does it and records what it saw, and a command checks that record |
| `core/templates/TASK-TEMPLATE.md:121,180` | Check F-04 of row C1 and row H1-4 use the same trigger and the same skip. The command of H1-4 runs the registered check, or checks the record of a manual one. Today it looks only for the folder `packages/api` and runs no check. Row IDs, check IDs and the column layout stay |
| `core/.agent/workflows/execution-corrections.md` | The allowed writes are the files that the approved plan names. Step 5b runs the static and targeted checks that PROFILE D6 registers, also for shared fixtures, configuration and generated inputs, and never the full gate. The sweep covers the project's roots |
| `core/.agent/workflows/execution-critical-review.md`, `plan-critical-review.md`, `plan-corrections.md` (same folder) | The list of files that the role must not change names each source root of the project, not `packages/` |
| `core/.agent/workflows/validation-review.md`, `next-project.md` (same folder), `core/.agent/skills/pre-handoff-review/SKILL.md` | The placeholder scans use the project's source and test roots. `next-project.md` runs the targeted check that the project registers, not `tests/unit/`. The searches of the skill for a test of each AC, for integration tests and for error tests use the project's test roots. The skill also loses its history table, the claim that rested on it, and one broker example. Its ten checks stay |
| `README.md:226-228` | A sentence that says the orchestrator store is not in the package goes. It ships |

### Acceptance criteria

| AC | Criterion | Source | Check and negative case |
|---|---|---|---|
| AC-1 | The existing leak test names no file, except the planted line that a human keeps uncommitted in `core/AGENTS.md` | Local Canon (the package is project-neutral) | `leaks`. Red at the base with three files. A second finding in `core/AGENTS.md`, or a changed planted line, is refused |
| AC-2 | The lane rules hold the start check on the full record set, its repeat after a plan commit, the stop on a bad record, who may clear it, and the "no authority" rule. No file of WP-2 names the three missing tools | D-1 A | `post WP-2`. Any other text is refused |
| AC-3 | The standards file holds each kept rule of the ID table with severity, scope, rule and home, and the note of retired IDs | Local Canon (the ID table) | `post WP-3`. A blanked rule is refused |
| AC-4 | The product text of WP-2 and WP-4 is gone, and each check that an adopter can use is still there. The API spec check has one trigger and one skip rule in all its homes | Local Canon | `post all`. Any other text is refused |
| AC-5 | The package gates report no new finding, and every file that this plan does not own has the same bytes | Local Canon | `compare`. A planted missing tool, one more finding in a file that already has some, a cut report, and a foreign file that is changed, added or deleted in any folder are refused |
| AC-6 | Every test that reads a touched file passes, and so does the full suite, with three exceptions: the failures in `KNOWN_FAILURES` of `check_gates.py`, which are red at the base, the tests in `KNOWN_SKIPS`, which do not run on Windows, and the planted line of AC-1. No test that existed before is missing. Two test files are programs that pytest does not collect. Their cases (`PROGRAMS`) run beside pytest, and their exit codes are receipts | Local Canon | `tests`. A failing program case, a test file that gives no test and is not a listed program, an unknown failure, an unknown skip, an expected-failure mark, an early stop, a deselected test and a missing test file are refused |

### Files Modified

The file tables of WP-2, WP-3 and WP-4 name all the files. `artifacts/expected.json` is the list that the
checks use. Closeout adds the handoff, two reviews, the reflection and one row in `docs/execution/metrics.md`.

## Rehearsal evidence

These results come from throwaway clones of `2122029`, not from this working tree. They show that the edits
and the checks work. They do not replace the rows of `task.md`.

| What was run | Result |
|---|---|
| `apply` and `post` for WP-2, WP-3 and WP-4, one after the other | Each passed. `post all` is refused before the edits |
| `leaks` before and after the edits | Both as expected: the planted product text is found |
| `compare` with a changed file of the core vocabulary, a replaced issue register, an added file, a deleted file, and changed line ends | Each refused. With all five restored it passed |
| `tests` with every test of one file skipped, with an unexpected pass, with one expected failure (`xfail`), with a file that gives no test, and with a template reference removed so that the program case `templates-installed` fails | Each refused. The normal run passed, and so did the run after each repair |
| `tests … readers` on the patched clone | 3,744 tests: 3,740 passed, 1 skipped, 3 failed. The 3 failures and the skip are on the lists of the checker. The 6 program cases passed. 37 minutes |
| `freeze` | Writes the same patch and the same digests again |
| `approved`, `handoff` and `commit`, on throwaway commits and made-up records: 11, 11 and 9 cases | Each right state passed, and each wrong one was refused: for example another round, an old receipt, a missing digest, an open AC, no word on D-1, the choice B, a missing path, an attribution trailer |
| Full suite on a clone **without** the edits, 131 minutes | 7,687 tests: 7,678 passed, 4 skipped, 5 failed. The 4 skips are `KNOWN_SKIPS`. The failures are the 3 of `KNOWN_FAILURES`, the leak test that WP-2 repairs, and `test_fleet_win_ci.py::test_kit_hygiene`. The last one fails only in a clone, because Git writes one file there with Windows line ends. It passes in this working tree, where C4 runs |
| Full suite on the patched tree | Not run. Row C4 runs it |

## Out of Scope

| Item | Kind | Deferred-to MEU | Basis |
|------|------|-----------------|-------|
| `core/AGENTS.md`, `core/GUARDRAILS.md`, the decision protocol, the hooks and the model registry | out-of-scope | — | Controls. A change of what they allow needs the human, and no removal here needs one |
| Row C2 of `core/templates/TASK-TEMPLATE.md` (it asks for a matching ledger verdict, and no command of the row checks that) | out-of-scope | — | The text is a control. It needs its own plan. This plan checks the match with `approved` |
| Product paths in examples and defaults of `git-workflow`, `cli-dispatch`, `claude-credits`, `terminal-preflight`, `commands.md:103`, `validation-review.md:146,155` and the terminal UI examples of `testing-strategy.md` | out-of-scope | — | Examples or script defaults, not rules. The scripts have tests of their own |
| `core/.agent/roles/coder.md:35` | out-of-scope | — | It points to a section name that `tdd-implementation.md` no longer has. The rule is there. An old error, not product text |
| The `FW` row and the `Framework carry-over:` line | out-of-scope | — | Two tests pin them (`test_dual_row_format.py`, `test_five_row_closeout.py`) |
| The trade-import example in `pre-build-research.md`, and the search examples in `pre-handoff-review/SKILL.md` and `issue-lifecycle-guide.md` | out-of-scope | — | Concrete examples inside rules that work. The first file says that its example is concrete on purpose |
| Any change in the originating repository | out-of-scope | — | The human's request covers "only … this framework" |

**Hand-off to the originating repository (not a row of this plan).** Its drift check compares both copies. Ten
of the files that this plan changes are not on its list of accepted differences: `agentic-methodology.md`,
`emerging-standards.md`, `orchestrator.md`, `pre-handoff-review/SKILL.md`, `execution-corrections.md`,
`next-project.md`, `plan-corrections.md`, `plan-critical-review.md`, `pre-build-research.md` and
`validation-review.md`. Until someone adds them there, a later sync can bring the old text back.

## BUILD_PLAN.md Audit

This project does not modify build-plan sections. The package has no `docs/BUILD_PLAN.md`.

## Verification Plan

The commands are in the Validation cells of `task.md`, and `check_gates.py` explains each mode at its top.

1. **Static:** `apply` and `post` for each package (rows 2 to 4), `leaks` (rows 1 and 2), `compare` (rows 6 and C4).
2. **Targeted:** the test files in `artifacts/readers.txt` (row 5).
3. **Full:** the whole suite, once, after the execution review approves (row C4).
4. **A failure that `KNOWN_FAILURES` does not list, or a skip that `KNOWN_SKIPS` does not list,** stops the row. Run that test alone three times with the
   edits and three times in a clone of the base.
   - All six runs pass: it is a timing failure. Run the row again and keep both receipts.
     (`test_fleet_agent.py::test_ac27_a_member_lost_while_watching_exits_5` did this once in a rehearsal.)
   - It fails at the base too: stop. A new name in `KNOWN_FAILURES` is an amendment that needs review.
   - It fails only with the edits: it is a defect of this plan.
5. A change after the approval of C2 returns to C2, and then C4 runs again. No result is reused between stages.

### Stop conditions

1. `check_gates.py apply` refuses. Someone changed a file of this plan after `2122029`. Read that change first, then follow "If the text must change".
2. The leak test is red with other files than the ones that WP-1 names.
3. A file that belongs to someone else would enter the commit. On 2026-12-19 these were changed and uncommitted: `.agent/context/known-issues.md`, `.agent/context/known-issues.yaml`, `core/AGENTS.md`, `.serena/`, and the watchdog fix (`.agent/fleet/feeder_watchdog.sh`, `.agent/fleet/register-watchdog.ps1`, `scripts/tests/test_feeder_watchdog.py` and its review file). Leave them as they are.
4. A check needs a changed assertion.

## Closeout contract

| Row | What proves it |
|---|---|
| C1 | The handoff passes the validator and `check_gates.py handoff open`: the AC table holds each AC of this plan and no other, each row cites a passing evidence record by its `check_id`, and the `decision_log` holds the human's word on D-1: A, or C with A as the interim text. B is refused. AC-6 alone may say `awaiting C4` |
| C2 | The validator accepts the review state and then the approval. `check_gates.py approved` then finds that the receipt belongs to the current review file, that its round is the last ledger round, that the reviewer's own verdict of that round (`dispatch/exec-review-r<round>/final.json`) approves, that this verdict and the last section of the review file both name the digest of the patch, and that the tree holds the approved text |
| C3 | The reflection passes its check against the decisions of this plan and of the handoff, and one complete metrics row exists |
| C4 | The full suite and the package gates pass on the state that C2 approved. `approved` runs again first. Then the handoff gets the result of AC-6 |
| C5 | Both plan files are closed, no row is open and the handoff shows every AC as passed **before** the commit, so the one commit holds the final state. After the commit, `check_gates.py commit land` checks the author, the subject, the message and the required paths, and that `HEAD` holds every record of this plan, whether row PC made a commit or not |

## Decision Log

D-1 is open and belongs to the human (see above). The handoff records the answer.

```yaml
decision_log:
  - id: D-2
    stage: planning
    question: "Which rules of the standards file stay?"
    resolution: autonomous
    class: two-way
    chosen: "A rule stays with its ID, severity and check when it is a check on behavior that any project with the surface can run. A value that only fixes one valid choice of the product becomes the choice of the project. An ID is retired only when another home holds its whole rule"
    source_tag: Local Canon
    precedents: ["core/.agent/roles/coder.md:35 — cites the rules by ID"]
    research: { engine: none, sources: [] }
    reasoning: "Three plan review rounds showed that a narrower choice removed checks that work in any project. The size of a file is not a reason to drop a check"
  - id: D-3
    stage: planning
    question: "What happens to the retired IDs?"
    resolution: autonomous
    class: two-way
    chosen: "One note lists them"
    source_tag: Local Canon
    precedents: ["core/.agent/docs/emerging-standards.md — IDs are citation keys"]
    research: { engine: none, sources: [] }
    reasoning: "Historical text still names some of them, and the note stops reuse of a number"
  - id: D-4
    stage: planning
    question: "What is the pass line for the three package gates?"
    resolution: autonomous
    class: two-way
    chosen: "No new finding against a saved baseline"
    source_tag: Local Canon
    precedents: ["docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md — WP-1"]
    research: { engine: none, sources: [] }
    reasoning: "The gates are red before this plan and their repair is other work"
  - id: D-5
    stage: planning
    question: "Does this plan add a new guard test?"
    resolution: autonomous
    class: two-way
    chosen: "No. The existing leak test becomes green again"
    source_tag: Local Canon
    precedents: ["core/tools/tests/test_credits_port.py — test_added_lines_hold_no_project_leak"]
    research: { engine: none, sources: [] }
    reasoning: "The existing test finds every leak of 2026-12-15, so a second one would guard the same defect twice"
  - id: D-6
    stage: planning
    question: "Can PLAN-TEMPLATE.md change although a grant policy can hold its digest?"
    resolution: autonomous
    class: two-way
    chosen: "Yes"
    source_tag: Local Canon
    precedents: ["core/.agent/docs/human-decision-protocol.md — a reversible edit of a template"]
    research: { engine: none, sources: [] }
    reasoning: "The shipped policy template holds only a placeholder digest. An adopter with an active policy pins the file again when it takes the new version"
  - id: D-7
    stage: planning
    question: "How many commits?"
    resolution: autonomous
    class: two-way
    chosen: "One for the work. The optional plan commit of row PC holds only the plan folder and the plan review"
    source_tag: Local Canon
    precedents: ["docs/execution/plans/2026-12-19-framework-only-removals/task.md — rows PC and C5"]
    research: { engine: none, sources: [] }
    reasoning: "The parts depend on each other through the allowlist, and one revert undoes everything"
  - id: D-8
    stage: planning
    question: "How is an edit checked?"
    resolution: autonomous
    class: two-way
    chosen: "By the exact digest of the reviewed text, not by phrases in it"
    source_tag: Local Canon
    precedents: ["docs/execution/plans/2026-12-19-framework-only-removals/check_gates.py — post"]
    research: { engine: none, sources: [] }
    reasoning: "The plan review showed that a check for phrases passes when a rule is blank"
  - id: D-9
    stage: execution
    question: "How is finding F-001 of the execution review corrected?"
    resolution: autonomous
    class: two-way
    chosen: "Amend the patch in one file, core/.agent/docs/emerging-standards.md. G26 says again that the app remembers the state of the help. G11, G14, G21, G27, G30 and G35 get back smaller parts of their rule, check or severity that a comparison of all 55 original standards found"
    source_tag: Local Canon
    precedents: ["docs/execution/plans/2026-12-19-framework-only-removals/implementation-plan.md — If the text must change", "core/.agent/docs/emerging-standards.md at commit 2122029 — the original entries"]
    research: { engine: none, sources: [] }
    reasoning: "The entry kept the explanations and lost the memory of the user's choice, which any project can use. The patch digest changes from e87e530f8699ca1a5821619e4121acb768d6613b588e5805fdc388beefb3bc35 to 2570c282481f1866778f46fb14cfb94a4095236e89540e35934a7c6947311caa. The new text needs the approval of the next execution review round"
```

## Research References

- The elimination map, the policy proposal and the principles list of 2026-12-18. They are working papers in the originating repository's `_inspiration` folder.
- Correction to the map: it estimated 165 removable lines in `commands.md`. Most of them document tools that ship, and tests pin them.
- The plan review of round 1: `.agent/context/handoffs/2026-12-19-framework-only-removals-plan-critical-review.md`.

## Validation stage contract

Static, targeted and full are items 1 to 3 of the Verification Plan. Receipts are exact files under
`$env:RECEIPTS_DIR`.
