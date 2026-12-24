# Update Checklist — Refreshing This Package From the Source Repo

Use this when the originating project's governance or subagent flows change and you
need `_transfer-out/agentic-framework/` to match again. The package is **not** critical
runtime data — use selective contract merges for divergent files; recopy only files whose behavior still matches, then re-sanitize.

Source commit: 02eb4e37e513fe10579c9984d62227ae83ba834e + tree dfdaf8e6d3cdc33d8aade62d2a3eea920edf9ea6 (uncommitted at port time)

Last refreshed: **2026-11-13** (HD1: the decide-before-you-ask rule in `core/AGENTS.md`, the Human Decision Protocol rewrite and Brief v2, the decision record in the stage log only, the reflection Decisions Log as a short list with links, and the closeout validator without the reflection-table reconciliation). Previous: **2026-11-04** (parallel lanes stage 2b follow-up: the `metrics-row` request in the H2-3 check, the conditional `.agent/lane-route.json` pin, the MEU tokens and the repeated `--meu` of the closeout validator). Previous: **2026-11-03** (parallel lanes stage 2b, the lane route: `.agent/lane-route.json.template`, `ownership-check`, `landed`, the land secrets scan, `create --lane-plan`, TASK-TEMPLATE v2.6). Previous: **2026-10-21** (parallel lanes stage 1: `tools/lanes.py`, `tools/os_lease.py`, `tools/ref_guard.py`, the `junction_files` worktree key, the ref-guard intent in `commit_batch.py`, the lane template and workflow text). Previous: **2026-10-19** (run parameters: the `run_parameters` block, the M-list, the exact-scope commit route, the commit hook and the activation policy template). Previous: **2026-10-08** (dispatch resume and fork: `-ResumeDispatchId` / `-ForkDispatchId`
on both Codex wrappers, the new `Invoke-ClaudeDispatch.ps1`, review classes refused, docs routed
through the Claude wrapper). Previous: **2026-10-07** (Cursor worker templates and the Gemini review rung
retired; `scout` and `peer_reviewer` classes and agent templates added, `effort:` pinned in
every agent template; the single-shot architecture class renamed `architect`; the verifier owns a
cheap contract). Previous: **2026-09-07** (package-root `.agent/` registry-home template, class-based
routing, Codex dispatch resolves from the live registry, sanitize `--verify` slug gate;
then the merge pass — bounded review ledger, v2 verdict schema, the two closeout gates,
`refcheck.py`'s reference + tool-command gates, dispatch `-Kind` and the execution-review
timeout floor, `tools/preflight.sh`, and `output-evidence-policy.md` incl. the
`.rtk/filters.toml` trust boundary).

---

## When to refresh

Refresh if **any** of these land in the source repo:

| Trigger | Why it matters |
|---|---|
| `fresh_worker` / harness-profile row changes | Adopters branch on capability flags |
| `.agent/skills/subagent-delegation/**` changes | Delegation gate is the portable contract |
| `.claude/agents/*` changes | Builder, verifier, scout and peer_reviewer guardrails. Shipped files are AUTOGEN templates |
| `TASK-TEMPLATE.md` / reflection template gain columns or `delegate_to` rules | Plan/task shape drift |
| `create-plan.md` / `execution-session.md` delegation steps change | Orchestrator behavior |
| New portable skill/workflow added under `.agent/` that is **not** product-specific | Package completeness |
| `GUARDRAILS.md` / `AGENTS.md` P0–P1 / SIGN changes | Safety surface |
| `tools/issue_triage/**` or `tools/meu_status/**` CLI/schema changes | Adopter loop executability |
| Issue taxonomy / category enums / triage workflow steps | Classification contract |
| `session-grouping.md` / `issue-triage.md` / `issue-lifecycle-guide.md` | MEU planning handoffs |
| Live registry `schema/`, `tools/ModelRegistry.psm1`, or the class contracts change | The package-root `.agent/` template must match the schema and module the live tools enforce. Copy destination is `.agent-registry/` (LAYOUT_HD01), not the instruction `.agent/` tree. |
| The bump procedure in the live registry's `README.md` changes | `.agent/INSTANTIATE.md` §6 is its portable twin |

Skip a full refresh for product-only work (UI, API, populated MEU registries, Electron E2E).
**Never** copy live `known-issues.yaml` / `meu-status.yaml` content — refresh **empty seeds** only.
**Never** recopy this package to bump a model. A bump is a live-registry edit plus
`resolve sync` for AUTOGEN-marked agent-definition files. See `.agent/INSTANTIATE.md`.

---

## Pre-flight

- [ ] Confirm source paths below still exist (names drift — fix the list, don't invent).
- [ ] Receipts go to `{{RECEIPTS_DIR}}/` (or your active `RECEIPTS_DIR`) with all-stream redirect.
- [ ] The source repo's `_fw_*` tools read the package from `--pkg-root <folder>`. Pass it
      when the package is not at the tools' default root (`--help` prints the default).
      A missing folder exits 2 with `pkg_root_missing` and reads nothing.
- [ ] You will **overwrite** `core/` content; package-root docs (`README.md`, `ADOPTION-*`,
      `UPDATE-CHECKLIST.md`, `scripts/`) are edited by hand — do not blindly wipe them.
- [ ] After recopying any `*.ps1`, run `python scripts/tests/test_ps1_encoding.py`.
      Every shipped `core/**/*.ps1` must be ASCII or begin with a UTF-8 BOM. A BOM-less
      em-dash file must be refused. Instantiated `Invoke-CodexDispatch.ps1` must parse
      under `powershell.exe` (5.1) and `pwsh` without `ParserError`; missing PromptText
      must reach usage.

---

## File sync map (source → package)

### Always re-copy (governance core)

| Source | Destination |
|---|---|
| `AGENTS.md` | `core/AGENTS.md` |
| `GUARDRAILS.md` | `core/GUARDRAILS.md` |
| `CLAUDE.md` | `core/CLAUDE.md` |
| `.agent/docs/harness-profiles.md` | `core/.agent/docs/` |
| `.agent/docs/model-routing.md` | `core/.agent/docs/` |
| `.agent/docs/model-delegation.md` | `core/.agent/docs/` |
| `.agent/docs/context-compression.md` | `core/.agent/docs/` |
| `.agent/docs/development-lifecycle.md` | `core/.agent/docs/` |
| `.agent/docs/agentic-methodology.md` | `core/.agent/docs/` |
| `.agent/docs/artifact-naming.md` | `core/.agent/docs/` |
| `.agent/docs/code-quality.md` | `core/.agent/docs/` |
| `.agent/docs/testing-strategy.md` | `core/.agent/docs/` |
| `.agent/docs/emerging-standards.md` | `core/.agent/docs/` |
| `.agent/docs/commands.md` | `core/.agent/docs/` |
| `.agent/docs/issue-lifecycle-guide.md` | `core/.agent/docs/` |
| `.agent/docs/prompt-templates.md` | `core/.agent/docs/` |
| `.agent/docs/natural-writing-guide.md` | `core/.agent/docs/` |
| `.agent/docs/claude-cli-fallback-lessons.md` | `core/.agent/docs/` |
| `.agent/docs/macos-setup.md` | `core/.agent/docs/` | package-authored; hardware smoke pending |
| `.agent/docs/context-tool-decision-gate.md` | `core/.agent/docs/` | if present in source |
| `.agent/docs/human-decision-protocol.md` | `core/.agent/docs/` | generalise the precedent-sweep table (ADR dir, standards ids, memory examples). The scrub ledger has the details. |
| `.agent/docs/triage-meu-loop.md` | `core/.agent/docs/` | issue→MEU learning loop diagram |
| `.agent/docs/change-policy.md` | `core/.agent/docs/` | the six questions for a change of the agent process |
| `.agent/docs/freeze-ladder.md` | `core/.agent/docs/` | **Do not re-copy over the package file.** Keep its blank context card, and its general text of the status line, Q2 (a), the audit bullet of Q2 and the state examples of Q5; port only a change of a question, a verdict, a reason code or the output form. The source's bulk-pass tool is not ported. |
| `.agent/docs/diagrams/development-lifecycle-overview.svg` | `core/.agent/docs/diagrams/` | (if present) |

### Workflows / roles / schemas (re-copy the portable set)

| Source tree | Destination | Notes |
|---|---|---|
| `.agent/workflows/{README,create-plan,execution-session,plan-critical-review,execution-critical-review,validation-review,plan-corrections,execution-corrections,tdd-implementation,meu-handoff,orchestrated-delivery,delegated-plan-creation,next-project,cli-dispatch,pre-build-research,inspiration-research,session-grouping,session-meta-review,skill-optimize,issue-triage}.md` | `core/.agent/workflows/` | **Do not** copy product workflows (`e2e-testing`, `gui-integration-testing`, `graphify`, `mcp-audit`, `security-audit`) |
| `.agent/roles/*.md` | `core/.agent/roles/` | all six roles |
| `.agent/schemas/reflection.v1.yaml` | `core/.agent/schemas/` | |
| `.agent/schemas/review-verdict.schema.json` | `core/.agent/schemas/` | if present in source |
| `.agent/schemas/registry.yaml` | `core/.agent/schemas/` | if present |

### Skills (portable only)

| Source | Destination |
|---|---|
| `.agent/skills/README.md` | `core/.agent/skills/README.md` |
| `.agent/skills/cli-dispatch/**` | `core/.agent/skills/cli-dispatch/` |
| `.agent/skills/completion-preflight/SKILL.md` | same under `core/` |
| `.agent/skills/pre-handoff-review/SKILL.md` | same |
| `.agent/skills/terminal-preflight/SKILL.md` | same |
| `.agent/skills/quality-gate/SKILL.md` | same |
| `.agent/skills/git-workflow/**` | same |
| `.agent/skills/timestamp/**` | same |
| `.agent/skills/skill-optimizer/**` | same |
| `.agent/skills/session-meta-review/SKILL.md` | same |
| `.agent/skills/subagent-delegation/SKILL.md` | **required for subagent flows** |
| `.agent/skills/issue-triage/SKILL.md` | **required for issue→MEU loop** |
| `.agent/skills/meu-status/SKILL.md` | **required for issue→MEU loop** |
| `.agent/skills/deep-research-prompting/{SKILL.md,templates/**,scripts/**}` | **required for `/inspiration-research`** (Pomera MCP — manual adopter edit if substituting). **Do not** copy `capabilities/` (machine-local dated snapshots; an adopter's first run writes its own). Source is the machine-global `P:/.agent/skills/deep-research-prompting/`; `tools/_fw_sync.py --file <dest>` per closure file, never `--scope all`. After a copy, make two package edits again: take the versioned model name out of the `d2-gemini.md` template (gate exit 6), and write the full path of `strip_embedded_images.py` in Step 7 of `SKILL.md` (gate exit 7). The workflow stub's `## Project Setting` table (`project_output_root`, optional domain overlay) is the adopter knob |
| `.agent/skills/session-wait/SKILL.md` | **Re-copy.** Byte-identical; it names no project, no drive path and no model |
| `.agent/skills/agent-notify/SKILL.md` | **hand-merge, never recopy** — the package copy drops the source's stop-gate wiring, plan paths and `uv run`, and writes receipts under `{{RECEIPTS_DIR}}` |
| `~/.claude/skills/context-1m/{SKILL.md,scripts/toggle_1m.py}` (machine-global user skill, not in the source repo) | `core/.agent/skills/context-1m/` — **hand-merge, never recopy.** The package copy replaces the source's model tier names with "models that offer a native 1M window" (sanitize Gate 2), uses `$HOME` and the OS temp directory instead of fixed user paths, reads a missing settings file as `on` and creates it on `off`, and adds the no-headless-toggle rule and `scripts/tests/`. Re-run those tests after a merge |

**After copy:** replace `subagent-delegation/verification-log.md` with the **portable stub**
(not the source repo's live probe receipts). Keep the stub's `{{RECEIPTS_DIR}}` tokens.

### Issue / MEU tools + seeds (required for learning-from-mistakes loop)

| Source | Destination |
|---|---|
| `tools/__init__.py` | `core/tools/__init__.py` |
| `tools/Invoke-CodexDispatch.ps1` | `core/tools/` | if present in source |
| `tools/Invoke-CodexDispatch.sh` | `core/tools/` | package-authored POSIX companion (no live-source twin) |
| `tools/Invoke-ClaudeDispatch.ps1` | `core/tools/` | scrub (see §Accepted divergences) |
| `tools/issue_triage.py` + `tools/issue_triage/**` | `core/tools/` |
| `tools/meu_status.py` + `tools/meu_status/**` | `core/tools/` |
| `tools/gate_platform.py` | `core/tools/gate_platform.py` | **Re-copy.** Byte-identical. Package-authored: `core/tools/gate_platform_classes.json.template` (empty `stages`, `suites`, `tests`) and `core/tools/tests/test_gate_platform.py` |
| `tools/fleet_stage_compare.py` | `core/tools/fleet_stage_compare.py` | **Re-copy.** Byte-identical. Package-authored: `core/tools/fleet_stage_compare.json.template` and `core/tools/tests/test_fleet_stage_compare.py` |
| `tools/agent_notify.py` | `core/tools/agent_notify.py` | **Re-copy.** Byte-identical (stop notifications, ADOPTION-GUIDE Step 4d) |
| `tests/unit/test_agent_notify.py` | `core/tools/tests/test_agent_notify.py` | **Re-copy.** Byte-identical; it never opens a socket |
| `tools/session_wait.py` | `core/tools/session_wait.py` | **Re-copy.** Byte-identical (the session wait skill); it imports `os_lease` from its own folder |
| `tests/tooling/test_session_wait.py` | `core/tools/tests/test_session_wait.py` | **Re-copy.** Byte-identical; it finds the repository root from its own location (`parents[2]`) |
| `tests/tooling/test_session_wait_inputs.py` | `core/tools/tests/test_session_wait_inputs.py` | **Re-copy.** Byte-identical; it finds the repository root from its own location (`parents[2]`) |
| _(package)_ | `core/.claude/settings.notify.example.json` | opt-in `Stop` / `Notification` / `StopFailure` hook block; never wired by default |
| _(package seeds, not live YAML)_ | `core/.agent/context/known-issues.yaml` (empty) |
| _(package seeds)_ | `core/.agent/context/meu-status.yaml` (starter phase only) |
| _(package)_ | `core/.agent/context/{known-issues.md,known-issues-archive.md,meu-registry.md,grouping/README.md,triage-output.EXAMPLE.yaml}` |
| _(package)_ | `core/.agent/docs/triage-meu-loop.md` |
| _(package)_ | `core/templates/BUILD_PLAN-STUB.md` |
| _(package)_ | `core/templates/PHASE-SPEC-TEMPLATE.md` |
| _(package)_ | `core/templates/BUILD-PRIORITY-MATRIX-TEMPLATE.md` |
| _(package)_ | `core/.agent/workflows/build-plan-authoring.md` |
| _(package)_ | `core/.agent/docs/build-plan-patterns.md` |
| _(package)_ | `core/tools/validate_build_plan.py` |

Re-validate seeds after copy: `load()` both SSOTs from `core/` must succeed.

> **Full tools set:** the packaged `core/tools/` tree ships **112 files** as of 2026-10-21 (both CLIs +
> packages, the dispatch wrappers, the gates, `agent_notify.py`, the credits tools, the lane tools, `tests/`, and `__init__.py`). After copy, confirm
> the count with `find core/tools -type f -not -path '*__pycache__*' | wc -l` and that no `__pycache__` ships.

### Scheduled credits runs (optional, Windows-only)

| Source | Destination | Notes |
|---|---|---|
| `.agent/skills/claude-credits/**` | `core/.agent/skills/claude-credits/` | **Hand-merge.** The package drops the source's plan names, task paths and examples, names the monitor task `\{{PROJECT_NAME_TITLE}}\Credits\Monitor`, and adds the `credits_start_policy` check to `Register-CreditsRun.ps1` and `Start-CreditsRunTask.ps1` |
| `.agent/credits/config.json` | `core/.agent/credits/config.json` | **Do not re-copy.** Four keys (§Accepted divergences); both switches off, `credits_start_policy: "human-only"` |
| `tools/credits_state.py` | `core/tools/credits_state.py` | Re-copy |
| `tools/credits_msg.py` | `core/tools/credits_msg.py` | **Hand-merge.** Keep the fourth key in `CONFIG_KEYS` and `START_POLICIES` |
| `.claude/hooks/credits_inbox.py` | `core/.claude/hooks/credits_inbox.py` | Re-copy |
| `tools/stop_gate.py` | `core/tools/stop_gate.py` | Re-copy; `RELEASE_REASONS` holds `done` |
| `tools/executor_worktree.py` | `core/tools/executor_worktree.py` | **Hand-merge.** A missing or invalid worktree config is refused with `worktree_bad:config`; the package has no project defaults. The config has five keys: `junction_files` (stage 1) is required, each item a repository-relative file path |
| `.agent/credits/worktree.json` | `core/.agent/credits/worktree.json` | **Do not re-copy.** Package values (no project paths); `junction_files` ships `[]` |
| `tools/Invoke-ClaudeDispatch.ps1` | `core/tools/Invoke-ClaudeDispatch.ps1` | **Hand-merge** (§Accepted divergences): the author-vendor variable is read with `GetEnvironmentVariable` |
| `tools/Get-ClaudeDispatch.ps1` | `core/tools/Get-ClaudeDispatch.ps1` | Re-copy, then scrub project names |
| _(package)_ | `core/.claude/settings.hooks.json` | Hook fragment: the stop gate, the inbox hook, the commit gate and the six `ask` rules. `scripts/instantiate.py` merges its hook entries and its `permissions` rules into the adopter's `.claude/settings.json`; `--verify` reports a missing one |
| the credits tests (`test_credits_*.py`, `*Credits*.Tests.ps1`) | `core/tools/tests/` | Sibling imports (`from test_credits_... import`), not `tests.unit.` imports. **Hand-merge** the `*Credits*.Tests.ps1` suites: keep the receipts guard, the line after each `$script:Root` line that moves a root still starting with the receipts placeholder under the system temp folder. A plain re-copy drops it, and a package-mode run then makes a folder named after the placeholder token |

### Run parameters (required: `create-plan.md` Step 0 reads them)

The tools that `.agent/run-parameters.policy.json` lists by digest. `tools/stop_gate.py` and
`tools/executor_worktree.py` are in the group above; a project without scheduled credits runs
still copies them.

| Source | Destination | Notes |
|---|---|---|
| `tools/run_parameters.py` | `core/tools/run_parameters.py` | **Hand-merge.** Keep `TEMPLATE_HOME = ".agent/templates"`, `TRANSCRIPT_ADAPTER`, the FW policy-validator pairs and the review-round cap the package passes. `REQUIRED_COMPONENTS` lists the three lane tools; the policy template and `phase_b7.py` list them too |
| `tools/commit_batch.py` | `core/tools/commit_batch.py` | Re-copy, then scrub project names. The `published` step records the ref-guard intent that `tools/ref_guard.py` reads (§Parallel lanes). A batch sub-op's candidate sits directly under the candidate root (the hooks reach `../.agent`), a candidate's hooks run on the repository `.venv`, and a phrase that only rules out a push ("with no push") never negates a commit direction |
| `tools/validate_closeout_artifacts.py` | `core/tools/validate_closeout_artifacts.py` | **Hand-merge.** Keep the package's stage mode and its handoff and reflection formats |
| `tools/validate_agent_files.py` | `core/tools/validate_agent_files.py` | **Hand-merge.** Keep `--policy run-parameters` reading its pairs from `.agent/run-parameters/governance/` |
| `tools/completion_preflight.py` | `core/tools/completion_preflight.py` | Re-copy |
| `.claude/hooks/commit_gate.py`, `.claude/hooks/_hook_common.py` | `core/.claude/hooks/` | Re-copy, then scrub: the source's uppercase project prefix → `{{PROJECT_NAME_UPPER}}_`, the ref guard switch as `"{{PROJECT_NAME_UPPER}}_REF_GUARD".lower()`, the docstring rule-table pointer → the test module. LF on disk (`.gitattributes`). `settings.hooks.json` wires `commit_gate.py` in `PreToolUse` and carries the six `ask` rules |
| the commit-gate cases of `tests/tooling/test_claude_hooks.py` | `core/tools/tests/test_commit_gate.py` | **Hand-merge.** Port each new case (stage 0: `TestCommitGateStage0`, the prompt-hotfix vectors); env names through `UPPER`, the ref guard through the literal `_UPPER` token; the pipe-guard tests stay out (the package ships no pipe guard) |
| `.agent/skills/git-workflow/scripts/agent-commit.ps1` | same under `core/` | **Hand-merge.** Exact-scope mode delegates to `tools/commit_batch.py` under the gate lease (Windows byte lock at `2**20`) |
| _(package)_ | `core/.agent/skills/git-workflow/scripts/agent-commit.sh` | Package-authored POSIX twin: the `flock` lease, the same reentrancy rule |
| `docs/execution/plans/<plan>/artifacts/schemas/*.schema.json` | `core/.agent/run-parameters/schemas/` | Re-copy |
| _(approved framework texts)_ | `core/.agent/run-parameters/governance/0{1,2}-*.diff` | The approved ledger diffs; never edit by hand (M-3) |
| _(package)_ | `core/.agent/run-parameters.policy.json.template` | Placeholder digests: a copy left unedited keeps `status` at `disabled` |
| the run-parameters tests and `run_parameters_fixtures/` | `core/tools/tests/` | Adapted to the package's formats; `scripts/tests/test_run_parameters_template.py` checks an instantiated adopter |

### Parallel lanes (stage 1: lane cards, the lease and the `main` ref guard)

The three tools are run-parameters components (`REQUIRED_COMPONENTS` in `tools/run_parameters.py`
and the policy template). `ADOPTION-GUIDE.md` §Parallel lanes states the platform boundary.

| Source | Destination | Notes |
|---|---|---|
| `tools/os_lease.py` | `core/tools/os_lease.py` | Re-copy, then fix the docstring: the package has no `validate_codebase.py`, so it names the `executor_worktree.py` gate lease (the same byte, `2**20`) |
| `tools/lanes.py` | `core/tools/lanes.py` | **Hand-merge** (§Accepted divergences): the junction list comes from `junction_files` in `.agent/credits/worktree.json` (`junction_files(top)`; a bad config refuses `worktree_bad:config`), not the source's `JUNCTION_FILES` tuple; `SESSION_ENV = "{{PROJECT_NAME_UPPER}}_SESSION"` |
| `tools/ref_guard.py` | `core/tools/ref_guard.py` | Re-copy, then scrub: `SWITCH = "{{PROJECT_NAME_UPPER}}_REF_GUARD"`. `install` prints `not installed: no governed publish route` and exits 4 off Windows |
| `tests/tooling/test_os_lease.py` | `core/tools/tests/test_os_lease.py` | **Hand-merge.** The source's `validate_codebase` lease test becomes the gate-lease byte test (`executor_worktree.LEASE_LOCK_OFFSET`) |
| `tests/tooling/test_lanes.py` | `core/tools/tests/test_lanes.py` | **Hand-merge.** The fixture repo writes a `worktree.json` with `junction_files`; the session env through `SESSION_ENV`; adds the AC-784.20 config tests (list from config, a config without the key refuses, `[]` admits the former junction owner) |
| `tests/tooling/test_ref_guard.py` | `core/tools/tests/test_ref_guard.py` | Re-copy, then: fixture imports from `tools.tests.run_parameters_fixtures`; the switch through the literal `{{PROJECT_NAME_UPPER}}_REF_GUARD` |

Changed files of this stage (rows above in their groups):

- `tools/executor_worktree.py`: `WORKTREE_CONFIG_LISTS` gains `junction_files`; each item must be a
  repository-relative file path (`_repo_file_ok`).
- `.agent/credits/worktree.json` (package copy): `"junction_files": []`. **Migration:** an adopter
  that updates must add the key to its own `worktree.json` (its project list, or `[]`), or every
  `executor_worktree.py` command and `lanes.py claim` refuse `worktree_bad:config` (the other
  `lanes.py` commands do not read it).
- `tools/commit_batch.py`: the `published` step records the ref-guard intent (`repo`, `ref`,
  `ref_old`, `ref_new`, `op`, `candidate`); the port test is
  `test_ac784_13_published_started_records_the_ref_guard_intent`.
- `tools/run_parameters.py`, `core/.agent/run-parameters.policy.json.template` and
  `run_parameters_fixtures/phase_b7.py`: the three lane tools join the component list.
- The worktree-config fixtures of `test_credits_port.py`, `test_credits_r1_fixes_tree.py`,
  `test_executor_worktree.py`, `test_executor_worktree_base.py` and `test_worktree_layout.py`
  carry `junction_files`; `test_credits_port.py` adds the item refusal cases.
- `templates/TASK-TEMPLATE.md` (`## Lane Ownership`), `templates/HANDOFF-TEMPLATE.md`
  (`## Integration requests`), `create-plan.md` (the `lanes.py list` read, the Lane Ownership
  plan bullet) and `execution-session.md` (§Lanes): the package names the `junction_files` key
  where the source names `JUNCTION_FILES` in `tools/lanes.py`, and the package example paths.

### Parallel lanes (stage 2: lane branches, the governed land and the gate adapter)

The stage-2 port (MEU-785, AC-785.33) applies the source's stage-2 delta onto the package
copies, so the stage-1 scrubs above stay. `ADOPTION-GUIDE.md` §Parallel lanes states what the
adopter supplies and the Windows-only land.

| Source | Destination | Notes |
|---|---|---|
| `tools/lanes.py` | `core/tools/lanes.py` | **Hand-merge** the stage-2 delta (commit helper, land prepare/publish/recover, `release --reset`, `gate run`, `deps`, the request integrator). Keep the stage-1 scrubs; `GATE_LEASE_NAME` through `executor_worktree.LEASE_NAME`; `GATE_SCRIPT = "tools/validate_codebase.py"` stays (adopter-supplied, §Accepted divergences) |
| `tools/executor_worktree.py` | `core/tools/executor_worktree.py` | **Hand-merge** the stage-2 delta (`lane/<slug>` branch, `--base`, remove deletes a landed branch); keep `WORKTREE_PARENT = Path("{{PROJECT_ROOT}}-wt")` and the config refusal |
| `tools/run_parameters.py` | `core/tools/run_parameters.py` | **Hand-merge** the stage-2 delta only (lane carrier, transcript lanes, the final-MEU handoff set); the package's own divergences stay |
| `tools/commit_batch.py`, `tests/tooling/test_commit_batch.py` | `core/tools/`, `core/tools/tests/` | Re-copy, then the token scrubs (`{{PROJECT_NAME_UPPER}}_`, `{{PROJECT_NAME}}-gate.lock`); the land's tree adapter needs the full source sync |
| `tools/issue_triage.py`, `tools/issue_triage/model.py` | `core/tools/issue_triage.py`, `core/tools/issue_triage/model.py` | Port `resolve` (the parser, `_cmd_resolve`, the model's `resolution`/`resolved` fields): the integrator's `ki-close` request runs it |
| `tests/fixtures/run_parameters/phase_b3.py` | `core/tools/tests/run_parameters_fixtures/phase_b3.py` | Port `DRIVER_TIMEOUT_S = 240` only |
| `tests/tooling/test_lanes_{commit,land,integrate,journal,recovery,recovery_abandon,census,gates,acceptance,docs}.py`, `test_executor_worktree_lane.py`, `test_run_parameters_{carrier,transcript_lanes,final_meu_handoffs}.py`, `test_commit_gate_lanes.py`, `test_stop_gate_lanes.py` | `core/tools/tests/` | **Hand-merge** (scrub script): imports through `tools.tests` and `tools.tests.run_parameters_fixtures`; `SESSION_ENV`, `GATE_LOCK`, hook-log and receipts names through the tokens; every rig seeds `lane_worktree_config.SEED`; `test_commit_gate_lanes.py` pins the package base `0dcdea0` and a `{{PROJECT_ROOT}}-wt` path; `test_lanes_docs.py` takes the adopter doc path first and the `core/` path second. Not ported: the `validate_codebase.py` registration section of `test_lanes_gates.py` and the `AGENTS.md` checks of `test_lanes_docs.py` (adopter-owned), and `test_tooling_conftest_timeout.py` |
| _(package)_ | `core/tools/tests/lane_worktree_config.py` | The fixture `worktree.json` (nine junction files) that every lane rig seeds |
| the source's junction-file canon | `core/tools/tests/lanes_fixtures/` | Fixture copies for `test_lanes_integrate.py`: `meu-status.yaml`, `meu-registry.md`, `known-issues.{yaml,md}`, `BUILD_PLAN.md`, `metrics.md`, `secrets.baseline`, `temp_citation_baseline.json`; `recovery-table.md` is the design's recovery table (design §5.6) for `test_lanes_recovery.py`. Regenerate from the source, never hand-edit |
| `.agent/context/handoffs/TEMPLATE.md` §Integration requests | `core/templates/HANDOFF-TEMPLATE.md` | One code-span row per request form; no free-text examples |
| `.agent/docs/commands.md` | `core/.agent/docs/commands.md` | The executor-worktree and lane lines (paths `{{PROJECT_ROOT}}-wt/<slug>`, `{{PROJECT_NAME_UPPER}}_SESSION`), the `issue_triage.py resolve` line and the D6 `gate run` note; no `uv run python tools/validate_codebase.py` line (`case_d6`) |
| `.agent/skills/git-workflow/SKILL.md` §Lane Commits (D-1) | same under `core/` | Re-copy the section; the session env through the token |
| `.agent/workflows/execution-session.md` §4 lane land paragraph | same under `core/` | Re-copy into `#### Lanes` |
| `docs/execution/plans/TASK-TEMPLATE.md` H2-3c lane sentence | `core/templates/TASK-TEMPLATE.md` | Re-copy the sentence |
| _(package)_ | `scripts/tests/test_adoption_contract.py` `--case lane-gate` | A disposable `acme` adoption: lane A's `gate run` blocks lane B's `deps begin --wait-s 0` (`deps_drain_timeout:1`); after A ends B is `exclusive` and A refuses `deps_pending`; killing only the adapter never yields `exclusive` while its child lives |
| _(package)_ | `ADOPTION-GUIDE.md` §Parallel lanes, stage 2 | What the adopter supplies (`tools/validate_codebase.py`, `junction_files`) and the Windows-only land |

`core/.agent/run-parameters/governance/01-agents.diff` carries the D-1 commit sentence of
`AGENTS.md`; regenerate it from the approved source text (M-3), never by hand.

### Parallel lanes (stage 2b: the lane route)

The lane route makes a lane worktree the default for a plan that runs in an executor worktree.
The package ships the policy as a template only: an adopter copies
`core/.agent/lane-route.json.template` to `.agent/lane-route.json` to opt in (`"required": true`
refuses `executor_worktree.py create` without `--lane-plan`, `land`, and `commit_batch.py` in a
lane worktree, except for a slug in `exempt`). The package default is `"required": false` with
`"exempt": []`, so an adopter who copies nothing keeps the old route. An adopter who copies the file must pin it with the file: list `.agent/lane-route.json` in `components` of `.agent/run-parameters.policy.json` in the same change, or activation refuses with `component_missing:.agent/lane-route.json`. A worktree made with its run
identity (`create <run-id> --run-id <run-id> --op <op> --plan <slug>`, a credits run) keeps the old
route even under `required: true`. The package numbers the TASK template change v2.6 (v2.5 is the
review limits change here); a source that calls it 2.5 is the same change.

| Source | Destination | Notes |
|---|---|---|
| `tools/lanes.py` | `core/tools/lanes.py` | **Hand-merge** `ownership-check --task/--grouping`, the `## Session Ownership` parser, `landed --worktree`, and the secrets scan of land step 3 (`secrets_ok`, `secrets_skip:*`, `secrets_lines_moved:<n>`, `land_fail:secrets:*`). `_refuse_junctions` takes the `junction_files(top)` list; the scan-entry variable is `{{PROJECT_NAME_UPPER}}_LANES_SCAN_ENTRY`. The default `SCAN_ENTRY` runs the adopter's `pre-commit` detect-secrets hook; with no `.secrets.baseline` or no pre-commit config the scan is skipped |
| `tools/executor_worktree.py` | `core/tools/executor_worktree.py` | **Hand-merge** `create --lane-plan/--session` (claims after the build), `worktree_bad:no_plan`, `worktree_bad:claim:<reason>`, `land_fail:lane_route:<slug>`, and `remove` after a lane-route land. `tools.commit_batch` loads lazily (`_commit_batch()`), never at import; `LANE_ROUTE_FILE` is a literal because `commit_batch` owns the shape |
| `tools/commit_batch.py` | `core/tools/commit_batch.py` | **Hand-merge** `LaneRoute`, `lane_route()` and `_refuse_lane_worktree` (the `lane_worktree` refusal on the command line); keep the token scrubs |
| `tools/validate_closeout_artifacts.py` | `core/tools/validate_closeout_artifacts.py` | **Hand-merge** `_validate_metrics_row(handoff=...)`, which checks the `metrics-row` request of a lane plan (G1); `_focus_meu_tokens`; the repeatable `--meu`. The package already has the guard for a run with no `--issue`. The lanes import stays lazy (`_module("lanes")`) |
| `tools/run_parameters.py` | `core/tools/run_parameters.py` | **Hand-merge** the `LANE_ROUTE` check (G2): the file on disk and not in `components` is `component_missing:.agent/lane-route.json`. It stays out of `REQUIRED_COMPONENTS` and the policy template, because the file is opt-in |
| `docs/execution/plans/TASK-TEMPLATE.md` | `core/templates/TASK-TEMPLATE.md` | `template_version` 2.6: Lane Ownership is the default, the `--lane-plan` start, the request forms in H1-3, H2-3, H2-3a and H2-3b, and `land prepare` before `executor_worktree.py land` in H2-3c. The H2-3 cell passes `handoff=Path('{handoff-file}')`, and the H2-4 task cell says how to call the validator with no `--issue` and with several `--meu` |
| `.agent/context/handoffs/TEMPLATE.md` | `core/templates/HANDOFF-TEMPLATE.md` | One sentence: the BUILD_PLAN mark comes from the `meu-status` request |
| `.agent/workflows/{create-plan,session-grouping,execution-session}.md` | same under `core/` | Hand-port the `ownership-check` steps, the `## Session Ownership` block, the lane default and the remove-then-release order into the condensed package text |
| `.agent/docs/commands.md` | `core/.agent/docs/commands.md` | The `--lane-plan` form, the two `ownership-check` lines and the release order; no `uv run` or `rtk` prefix changes |
| `.agent/skills/terminal-preflight/SKILL.md`, `.agent/skills/claude-credits/templates/resume-brief.md` | same under `core/` | The lane worktree release order; the old-route paragraph of the resume brief |
| `.agent/lane-route.json` | `core/.agent/lane-route.json.template` | Same schema (`lane-route/1`); `required` false, `exempt` empty. Never ship the source project's `exempt` list |
| _(package)_ | `scripts/refcheck.py` `ADOPTER_CREATED`, `scripts/tests/test_run_parameters_template.py` | `.agent/lane-route.json` is adopter-created (like the run-parameters policy); the template test pins `template_version` 2.6 |
| `tests/tooling/test_lane_route_tooling.py`, `test_lane_route_instructions.py` | `core/tools/tests/` | Imports through `tools.tests`; the junction config comes from `lane_worktree_config`. Dropped: the real-scanner test (needs the source's `.secrets.baseline` and `.pre-commit-config.yaml`) and the `ns1` plan case of the template check, which reads a plan of the source project |

Not ported because the package copy has no matching paragraph: `.agent/docs/testing-strategy.md`
(`--snapshot`) and `.agent/skills/cli-dispatch/SKILL.md` (executor worktree sentence).

### Subagent agent definitions (required for subagent flows)

| Source | Destination (temp name) | After sanitize |
|---|---|---|
| `.claude/agents/<source-slug>-builder.md` | `core/.claude/agents/<source-slug>-builder.md` | rename → `{{PROJECT_NAME}}-builder.md` |
| `.claude/agents/<source-slug>-verifier.md` | `core/.claude/agents/<source-slug>-verifier.md` | rename → `{{PROJECT_NAME}}-verifier.md` |
| `.claude/agents/<source-slug>-scout.md` | `core/.claude/agents/<source-slug>-scout.md` | rename → `{{PROJECT_NAME}}-scout.md` |
| `.claude/agents/<source-slug>-peer_reviewer.md` | `core/.claude/agents/<source-slug>-peer_reviewer.md` | rename → `{{PROJECT_NAME}}-peer_reviewer.md` |

Keep / refresh `core/.claude/agents/README.md`. Set `model: inherit` and the package's
stand-in comment in each shipped file; keep its `effort:` pin.

The shipped `.claude/agents` files are **AUTOGEN templates**
generated from a registry, not hand-maintained pins. Refresh when guardrail prose
changes. Do not recopy the package to move a `model:` value.

Each file carries the SHA of the live compiled registry in its stamp line. After each
change of the live registry the stamps are old and `--verify` exits 5. Write the new SHA
(`sha256sum <registry home>/model-registry.json`) in the four stamp lines and nothing
else. Do not run `sync` on `core/`: it also writes a live `model:` value.

### Templates

| Source | Destination |
|---|---|
| `.agent/context/handoffs/TEMPLATE.md` | `core/templates/HANDOFF-TEMPLATE.md` |
| `.agent/context/handoffs/REVIEW-TEMPLATE.md` | `core/templates/REVIEW-TEMPLATE.md` |
| `docs/execution/plans/PLAN-TEMPLATE.md` | `core/templates/PLAN-TEMPLATE.md` |
| `docs/execution/plans/TASK-TEMPLATE.md` | `core/templates/TASK-TEMPLATE.md` |
| `docs/execution/reflections/TEMPLATE.md` | `core/templates/REFLECTION-TEMPLATE.md` |

### Package-root `.agent/` — registry-home template

The only group whose source is the **live registry home** — wherever
`AGENT_MODEL_REGISTRY` / `AGENT_MODEL_REGISTRY_HOME` points on the maintainer's
machine — rather than the source repo. It is also the only group
that is not a blind re-copy: three of its eight files are deliberately divergent, and
copying them would ship this machine's pins to an adopter.

| Source | Destination | Rule |
|---|---|---|
| `<registry home>/schema/model-registry.v1.schema.json` | `.agent/schema/` | **Re-copy.** Byte-identical — the template must validate against the same schema the live tools enforce. |
| `<registry home>/tools/ModelRegistry.psm1` | `.agent/tools/` | **Re-copy.** Byte-identical; the module is slug-free by construction (it reads compiled JSON and embeds nothing). |
| `<registry home>/notify/notify.json` | `.agent/notify/` | **Re-copy.** Byte-identical shared defaults (`enabled: false`, no address). Never copy `notify.local.json`, `notify.off` or `state/`. |
| `<registry home>/schema/notify.v1.schema.json` | `.agent/schema/` | **Re-copy.** Byte-identical — the module validates both notify files against it. |
| `<registry home>/model-registry.yaml` | `.agent/model-registry.template.yaml` | **Never a copy — hand-merge.** Carry across *new or changed class contracts only*. `catalog`, `bindings`, and `pins` stay empty; `forbid` and `eval_gate` are omitted entirely (they hold catalog ids and machine-local paths). |
| `<registry home>/README.md` §Bumping a binding | `.agent/INSTANTIATE.md` §6 | **Hand-maintained twin.** Same sequence, no snapshot ids, no machine paths. |
| — | `.agent/docs/model-classes.md` | **Hand-maintained.** Class list plus the `resolve` dispatch contract. Names no snapshots. |
| — | `.agent/tools/resolve_model.py`, `.agent/tools/check_model_slugs.py` | **Do not copy the live tools.** These are thin locate-and-forward wrappers on purpose; the live implementations carry catalog examples and day-one binding tables inside docstrings. |

Verify after touching this group — the package must carry **zero** slugs, which is
what makes `agentic-framework` the one repo with an allow-listed count of 0:

```powershell
rtk proxy python <registry home>/tools/check_model_slugs.py --project . --enforce --format json *> {{RECEIPTS_DIR}}/framework-slug-check.txt
```

A nonzero allow-listed count here means a snapshot id leaked into the package. Find it
and remove it; do not add a `raw_slug_allowlist` pattern to hide it.

---

## Sanitize + rename (mandatory)

```powershell
# from _transfer-out/agentic-framework/
rtk proxy python scripts/sanitize.py --verify *> {{RECEIPTS_DIR}}/agentic-framework-sanitize.txt
# capture $LASTEXITCODE before reading the receipt; must be 0

# rename agent files (source-slug filenames → placeholder filenames)
# <source-slug>-{builder,verifier,scout,peer_reviewer}.md
#   →  {{PROJECT_NAME}}-{builder,verifier,scout,peer_reviewer}.md
# under core/.claude/agents/
```

`--verify` runs five gates and reports all of them before exiting, so one round of
fixes clears all five rather than discovering them one per run. The first three leave
out `.agent/context/` and `docs/execution/` at the package root. The last two read them
too, and leave out only the records of a closed plan: its folder, handoff, reviews and
reflection. A plan is closed when the front matter of its `task.md` says
`status: "complete"`, or `"superseded"` with a `superseded_by` plan that is complete:

| Gate | Exit | Fails on |
|---|---|---|
| Source slug | 2 | The source project's name survives anywhere outside `placeholders.py` |
| Model slug | 3/4/5 | Registry unreachable / a tier-1 harness slug / AUTOGEN stamp drift |
| Prose model name | 6 | A versioned model name (`Opus N`, `GPT-N`) in instruction text. Allowed only in a wholesale-historical file or on a line that marks itself historical — "currently" does **not** count |
| Reference integrity | 7 | A packaged `.md` names a repo-relative path that is neither shipped nor MANIFEST-EXCLUDED. In an always-loaded file (`AGENTS.md`, `CLAUDE.md`, `GUARDRAILS.md`, `templates/*`) MANIFEST-EXCLUDED is **not** enough — see `scripts/refcheck.py` |
| Tool commands | 8 | A `tools/<name>` path a packaged doc tells the reader to **run** is neither shipped nor classified in `refcheck.py`'s `TOOL_CLASSES` (`registry-home` / `source-repo-only` / `adopter-supplied` / `not-shipped`). A stale classification — nothing references it any more, or the package now ships it — also fails. Separate from gate 7 because the reference gate only sees a path where a reference can *start*: a tool buried inside `rtk proxy uv run python tools/<name>.py --check` was invisible to it, which is how five absent tools shipped while refcheck reported 0 unresolved |

Run the two self-tests first. A clean gate is only evidence if the gate was shown able
to fail — both of these inject known-bad input and require it to be caught, and both
include a negative arm so a gate that fails *everything* is caught too:

```powershell
python scripts/refcheck.py --selftest   # 16 arms (7 must-pass); exit 0
python scripts/sanitize.py --selftest   # 12 arms; exit 0
```

`refcheck.py --selftest` covers both of its gates: reference arms, then tool-command
arms that assert **exit 8** specifically (an unclassified name mid-command, the same name
bare in prose, a classification the package now ships, a classification nothing references
any more) plus one must-pass arm naming a tool that really is shipped.

> **If gate 7 reports `STALE-EXEMPT`, do not just re-point it.** `refcheck.py`'s
> `NOT_A_PROMISE` exemptions are keyed by `file:line`, so inserting lines above one makes
> the gate fail on purpose — the point is that a human re-reads the exemption instead of
> letting it drift onto a different line that happens to name the same path. Re-read the
> line, confirm it is still the same citation, then update the key.

- [ ] `refcheck.py --selftest` and `sanitize.py --selftest` both exit 0
- [ ] `sanitize.py --verify` exits 0 (all five gates)
- [ ] The two closeout gates pass **and** report their must-OK counts:
      `python core/tools/validate_closeout_artifacts.py --selftest` (174 arms, 45 must-OK)
      and `python core/tools/lint_task_contract.py --selftest` (49 arms, 14 must-OK)
- [ ] `python core/tools/review_ledger.py selftest` (55 arms, 25 must-OK). One of those
      arms asserts `evaluate` still prints `mode=`; the dispatch wrappers read the dispatch
      kind from it, so a tidier print statement there breaks *them*, not the ledger
- [ ] `pwsh -NoProfile -File core/.agent/skills/cli-dispatch/tests/Test-CliDispatch.ps1 -Test wrapper-contract`
      → 31 arms, 0 fail, 0 skip. Needs `AGENT_MODEL_REGISTRY_HOME` (or `AGENT_MODEL_REGISTRY`)
      set, or it throws `registry_not_found` before any arm runs. A `SKIP` on the
      dispatch-kind arms is not a pass — it means `python` or `review_ledger.py` was
      missing from the temp tree and the timeout floor went unchecked
- [ ] The `-OutputSchema` arm reports `shipped=<n>` with **n > 0**, not just
      `dispatched=0`. It strips the composition/conditional keywords the structured-output
      endpoint rejects, and it runs over the real `review-verdict.schema.v2.json` on
      purpose: the shallow root-only strip it replaced passed every fixture and then
      returned `400 invalid_json_schema` on the first live dispatch, because v2 nested an
      `allOf` under `properties.findings.items`. If a future schema drops conditionals,
      `shipped=0` will fail this arm — retire it deliberately rather than letting it pass
      with nothing to strip
- [ ] `python core/tools/adapt_output_schema.py selftest` → 24 arms, 0 failures
      (**2 must-OK + 4 must-survive**). This is the *one* implementation of the schema
      adaptation; both dispatch wrappers call it and neither carries a copy. Read the
      must-survive count, not just OK: a stripper that deleted every key would satisfy
      every "keyword is gone" arm. The `Schema adaptation has one implementation` arm in
      `Test-CliDispatch.ps1` is what stops a local copy from growing back — if you are
      tempted to inline "just this one case" into a wrapper, that arm is the answer
- [ ] `python core/tools/validate_json_schema.py --selftest` → 9 arms, 0 failures
      (1 must-OK). The wrapper's post-validation calls it; an **absent** validator used to
      leave an empty `if` with no `else`, so "not checked" and "checked and passed" were
      the same outcome. It now exits 3
- [ ] `bash core/.agent/skills/git-workflow/scripts/agent-commit.sh --selftest` → 9 arms,
      0 failures (2 must-pass). Every arm asserts the **commit count**, not just the exit
      code, because a script that refused everything satisfies each negative arm and a
      script that committed anyway can still exit 1
- [ ] `python scripts/sanitize.py --selftest` → 12 arms, 0 failures. Six of those arms are
      the prose-name gate's discrimination proof: three spellings that shipped past it
      (`Fable 5` — a family absent from the pattern; `Opus-4.8` — a hyphen where it only
      allowed a space; a **bare** tier name used as a role, as in "Opus Agent") and three
      that must **not** trip it (the lowercase homographs — every tier name is also an
      ordinary English noun — a bare portal name an author sends a human to, and a
      capability class). Bare tiers are matched case-sensitively for exactly that reason,
      and the homograph fixture is **derived from the tier tuple**, so adding a tier
      extends that arm automatically and no literal lowercase slug sits in the source
- [ ] `bash core/tools/preflight.sh --selftest` → 27 arms, 0 failures, **8 must-pass**. Each
      arm re-invokes the script in a subprocess with a mutated environment, so a `bash` found
      only through the default PATH would break the PATH-stripping arms; that is why the
      harness resolves the interpreter absolutely. Read the must-pass number, not just the
      word OK — eight checks all exit 1, so a script that refused everything would satisfy
      every negative arm
- [ ] `bash core/tools/preflight.sh` from the package root exits **1** on `receipts`, and
      that is correct: the packaged default is the literal `{{RECEIPTS_DIR}}` token, so an
      uninstantiated tree must refuse. Re-run with `RECEIPTS_DIR=<abs path outside the repo>`
      to see the exit-0 path. If it ever exits 0 with `RECEIPTS_DIR` unset, the placeholder
      guard has been broken and adopters will get a literal `{{...}}` directory
- [ ] `python scripts/instantiate.py --selftest` → 22 arms, 0 failures (12 must-pass +
      10 must-refuse). This gate exists because `--verify` structurally cannot catch its
      failure class: `--verify` asks whether any `{{TOKEN}}` *remains*, and a token
      replaced with a value that is illegal **where it lands** leaves none. A hyphenated
      slug used to yield `$env:MY-PROJECT_AUTHOR_VENDOR` and an unparseable dispatch
      wrapper, with a clean `--verify` beside it. If you add a placeholder that is
      substituted into an identifier rather than into prose, add an arm here
- [ ] Dogfood the wrapper at least once per refresh, because no gate above executes the
      *instantiated* PowerShell. Copy `core/tools` + `core/.agent` to a temp root, run
      `instantiate.py --root <tmp>` with a **hyphenated** project name, then
      `[System.Management.Automation.Language.Parser]::ParseFile()` the result. Zero parse
      errors, or the package ships a wrapper adopters cannot run
- [ ] **Install acceptance — run every installed tool's own selftest from the temp root**,
      not just from this repo. Same temp tree as the step above; for each shipped tool,
      invoke its selftest with the working directory *inside* the installed tree:

      ```bash
      cd <tmp> && for t in tools/adapt_output_schema.py tools/review_ledger.py \
          tools/validate_json_schema.py; do python "$t" selftest; done
      cd <tmp> && python tools/lint_task_contract.py --selftest \
          && python tools/validate_closeout_artifacts.py --selftest \
          && bash tools/preflight.sh --selftest
      ```

      Every gate above this line runs from the **source** repo, where `scripts/` exists,
      the tree is not instantiated, and paths resolve relative to a layout adopters do not
      have. That is the specific blind spot three shipped defects came through: a helper
      resolved against the working directory instead of its own file, a skip-list entry
      that was right for `scripts/` at the source root and wrong for an installed subtree,
      and a tool absent from the copy set entirely. Each one passed every source-repo gate
      and failed on first use after install. A tool whose selftest cannot even *start* from
      the installed tree is a shipped-broken tool, and only this step can see it.

      Do **not** add `Test-CliDispatch.ps1 -Test wrapper-contract` to this loop. It is a
      *package* gate, and several of its arms assert that `{{...}}` tokens are still
      present, which is correctly false once the tree is instantiated. Read those failures
      and the one skip as the arms being inapplicable, not as a defect. The placeholder
      receipts-dir arm is not among them: it assembles its token at run time, so it
      passes in an instantiated tree too. Run that suite from the source repo.
- [ ] `python core/tools/lint_task_contract.py --task core/templates/TASK-TEMPLATE.md --template-mode`
      → OK, and the exempt rows named in that line are still only the placeholder-command
      and `view_file` rows (a new exemption means a row stopped being checked)
- [ ] No agent filename still contains the source slug
- [ ] Spot-check: `harness-profiles.md` has `fresh_worker`; `model-delegation.md` links `subagent-delegation/SKILL.md`; `TASK-TEMPLATE.md` documents `builder_model` / `delegate_to`

---

## Package-root docs (edit by hand — do not overwrite blindly)

- [ ] `core/MANIFEST.md` — new/removed files, §5b AUTOGEN agent templates, package-root `.agent/`
- [ ] `README.md` — tree diagram matches on-disk layout (includes package-root `.agent/`)
- [ ] `ADOPTION-GUIDE.md` — copy paths for `.claude/agents`, `.claude/hooks` and `.claude/settings.hooks.json`; §Scheduled credits runs; `fresh_worker` steps; Step 4 points at `.agent/INSTANTIATE.md`
- [ ] `ADOPTION-QUESTIONS.md` — A6/A9 (or current lettering) cover assistant-addressable workers; registry instantiation points at `INSTANTIATE.md`
- [ ] `.agent/INSTANTIATE.md` — §6 bump sequence still matches the live registry's `README.md`; §2 copy table lists every template file; no snapshot ids
- [ ] `.agent/model-registry.template.yaml` — new/changed class contracts merged; `catalog`, `bindings`, `pins` still empty; no `forbid` / `eval_gate` values
- [ ] `.agent/docs/model-classes.md` — class list matches the template's classes
- [ ] `DOMAIN-MAPPING.md` — only if delegation vocabulary needs a domain note
- [ ] This file (`UPDATE-CHECKLIST.md`) — bump **Last refreshed** date + note what changed
- [ ] `examples/` — only if you intentionally refresh the worked review example

---

## Accepted divergences (scrub ledger)

After sanitize, some packaged files **intentionally differ** from source (product-specific paths
removed, adopter-facing prose added). Maintain the ledger so refreshers know what is scrub vs bug.

From the **source repo** (not the package):

```powershell
rtk proxy uv run python tools/_fw_hashdiff.py --ledger *> {{RECEIPTS_DIR}}/fw-ledger.txt
# capture $LASTEXITCODE before reading; paste or reconcile the table below
```

**Current ledger (2026-08-05 refresh, post R1 corrections; Cursor rows reconciled 2026-10-07):**

| File | Class | Why the package differs |
|---|---|---|
| `.agent/credits/config.json` | authored | Four keys; the source has three. The package adds `credits_start_policy` (`human-only` \| `agent-on-user-chat`, default `human-only`), and `credits_msg.py`, `Register-CreditsRun.ps1` and `Start-CreditsRunTask.ps1` check it. Both switches ship off (`ruling_enabled: false`, `gate_wait_max_min: 0`). |
| `tools/executor_worktree.py` | scrub | No project defaults: a missing or invalid worktree config refuses `create` and `check` with `worktree_bad:config`. |
| `tools/lanes.py` | scrub | The junction list is project data: `junction_files` in `.agent/credits/worktree.json`, read through `executor_worktree.load_worktree_config`, not the source's `JUNCTION_FILES` tuple. The session env is `{{PROJECT_NAME_UPPER}}_SESSION`. The land gate stays `GATE_SCRIPT = "tools/validate_codebase.py"`: the package does not ship that script, the adopter supplies it (`ADOPTION-GUIDE.md` §Parallel lanes). |
| `tools/os_lease.py` | scrub | The docstring names the `executor_worktree.py` gate lease instead of the source's `validate_codebase.py`, which does not ship. |
| `tools/Invoke-ClaudeDispatch.ps1` | scrub | The author-vendor variable is read with `[Environment]::GetEnvironmentVariable('{{PROJECT_NAME_UPPER}}_AUTHOR_VENDOR')`, not `$env:`, so the template parses before token substitution. |
| `.agent/docs/harness-profiles.md` | scrub | The source's `context_window` flag and column are not ported: its 1M-per-row protocol rests on the source's own measured window economics. The user-level toggle skill now ships as `core/.agent/skills/context-1m/` (2026-11-09), but a toggle alone does not supply those economics, so the flag stays out. The `advisor` flag is ported. The Cursor host row keeps `injects_auto_approval: yes` (conservative). The `mid_run_messages` flag, the `monitor` notify value and the credits scheduler row are ported. |
| `.agent/docs/model-routing.md` | scrub | Isolated-worker rungs rewritten to `claude -p` only; the 'not an independent-reviewer substitute' rule is kept. **Superseded 2026-09-07:** the same-vendor review rung is now removed outright, not relabelled — see §Independent-reviewer chain. Do not restore it from this row. **Superseded again 2026-10-07:** the rung returns as the conditional `fallback_reviewer` (rate-limit receipt, fresh process, tier floor, flagged verdict); port it from `model-routing.md` in that form only. |
| `.agent/docs/commands.md` | scrub | Drops the §Serena server lifecycle section and rewrites the CLI Dispatch row to point at the model-routing chain; the row itself is kept because the skill ships. |
| `.agent/docs/context-tool-decision-gate.md` | scrub | `eligible_tools` and the token-savings prose drop Serena (excluded MCP). |
| `.agent/docs/human-decision-protocol.md` | scrub | The precedent-sweep table names a generic ADR directory, not the source's `docs/adrs/` + `docs/decisions/`. It drops the product's standards ids and memory examples. §2 keeps `{{PROJECT_NAME_TITLE}}` in the lead-in. §6 uses the framework's `--decision-source` / `--decision-issue` flags and `.agent/templates/HANDOFF-TEMPLATE.md`. The 2026-11-13 rewrite (Brief v2, the record in the stage log only) drops the old ladder of web-research search tools with its research-MCP name. The obviousness test, the M-list and the log schema are verbatim. |
| `.agent/docs/testing-strategy.md` | authored | The source's `QA-PYRIGHT-SCOPE-GAP` warning is a live product known-issue investigation (names `tools/validate_codebase.py`, a source line number, this repo's `packages/` layout, and a domain type). Replaced by a portable TIP carrying the transferable lesson: make the gate and the pre-commit hook agree on which trees they type-check, and write the scope down. |
| `.agent/docs/development-lifecycle.md` | authored | Adopter rewrite since the portability commits: Phase 2 runs through `/build-plan-authoring` with phases derived from the adopter's architecture, Phase 3 adds `/session-grouping`, and the diagram names the adopter gate argv and the configurable round caps. The source keeps the product's own phase files (RX7 D-2 A). |
| `.agent/workflows/create-plan.md` | scrub | Context-tool inventory drops Serena (2 mentions). |
| `.agent/workflows/execution-session.md` | scrub | Context-tool inventory drops Serena (1 mention). |
| `.agent/workflows/execution-critical-review.md` | scrub | ┬ºElectron / GUI E2E evidence routing removed ΓÇö product-specific, and the e2e-testing skill is in MANIFEST ┬ºEXCLUDED. |
| `.agent/workflows/cli-dispatch.md` | scrub | The isolated-worker decision-tree branch points at 'your harness's headless builder CLI' and the review-stays-on-Codex rule is kept. |
| `.agent/skills/README.md` | authored | Package-authored 'Packaged Skills' table lists exactly what ships, replacing the repo's product-specific planned-skills table. |
| `.agent/skills/cli-dispatch/SKILL.md` | scrub | Codex wrapper docs (timeout/process-tree defaults) taken from live source; package adds ┬ºCross-Platform Dispatch (pwsh / macos-setup link) with no live-source twin. |
| `.agent/skills/cli-dispatch/tests/Test-CliDispatch.ps1` | scrub | Package adds `wrapper-contract` suite that exercises Invoke-CodexDispatch.ps1 without false-pass length checks on bare `codex exec`, plus the review-loop and dispatch-kind arms (which open real ledger loops in a temp `RECEIPTS_DIR`). |
| `tools/Invoke-CodexDispatch.ps1` / `.sh` | package-authored | `-Kind` / `--Kind` + the execution-review timeout floor are package additions with no live-source twin: the kind is read from the ledger's `mode=`, not from the flag, so the two wrappers and `review_ledger.py` move as one unit. Porting either wrapper alone will exit 3 (`ledger_mode_unavailable`) or silently drop the floor. **2026-10-08 resume/fork port:** the source's `-ResumeDispatchId` / `-ForkDispatchId` are ported with the package vocabulary — `status.json` writes `dispatch_kind` (not the source's `kind`), and the review-class refusal also refuses any `-Kind` or `-LoopId` and a source run whose `dispatch_kind` is not `non-review`, so a continuation is always `-NonReviewDispatch` with a non-review `-ModelClass`. The Codex wrapper has no `-ValidateOnly`; the contract arms drive the refusals directly. |
| `tools/Invoke-ClaudeDispatch.ps1` | scrub | Ported 2026-10-08. Model resolution uses the package's S2 registry-home discovery (`AGENT_MODEL_REGISTRY` → `AGENT_MODEL_REGISTRY_HOME` → `$USERPROFILE|$HOME/.agent`), not the source's fixed path; `status.json` writes `dispatch_kind: "non-review"` to match the Codex wrapper's vocabulary; comments and messages are ASCII so Windows PowerShell 5.1 parses it without a BOM. |
| `tools/preflight.sh` | package-authored | No live-source twin. The source repo carried these facts as always-loaded prose caveats; the package turns them into eight checks with a `--selftest`. Ship it with the ┬ºEnvironment Pre-Flight section of `terminal-preflight/SKILL.md` and step 9 of `macos-setup.md` ┬ºAdopter smoke checklist ΓÇö the file alone is a script nobody is told to run. |
| `.agent/skills/terminal-preflight/SKILL.md` | authored | Package-only macOS/Linux note + link to `.agent/docs/macos-setup.md` after the `native_shell: powershell` paragraph ΓÇö no live-source twin (macos-setup is package-authored). Package also adds ┬ºEnvironment Pre-Flight (`tools/preflight.sh`, once per session ΓÇö explicitly *not* per command, which is what the rest of the skill governs). |
| `.agent/skills/subagent-delegation/SKILL.md` | scrub | In-harness-Task-vs-Cursor-Agent bridge subsection removed. The `fresh_worker` first-match blockquote and the four never-delegate categories are preserved. |
| `.agent/skills/issue-triage/SKILL.md` | authored | Generic ID prefixes, a `VALID_COMPONENTS` edit pointer, and the full category taxonomy replace {{PROJECT_NAME_TITLE}}-specific prefixes. Net +470 chars of adopter content. |
| `.agent/skills/meu-status/SKILL.md` | authored | {{PROJECT_NAME_TITLE}}-internal 'Round-5 out of scope' note replaced with adopter guidance on the canonical generated view and AUTOGEN markers. |
| `templates/PLAN-TEMPLATE.md` | scrub | `eligible_tools` drops Serena. |
| `templates/TASK-TEMPLATE.md` | scrub | `eligible_tools` drops Serena. |

-- 24 accepted divergence(s), all live --


Re-run `--ledger` after every refresh and update this table when the count or rows change.

---

## Explicitly do **not** copy

- Product workflows/skills listed in `MANIFEST.md` §Deliberately EXCLUDED
- `.agent/context/` **runtime** state (`current-focus`, populated `known-issues.yaml` /
  `meu-status.yaml` / `triage-output.yaml`, handoffs, archives with product history)
- `scripts/verify_subagent_delegation.py` and its pytest suite (source-repo activation tooling)
- Live `verification-log.md` probe receipts (use the portable stub)
- `docs/execution/plans/2026-*-subagent-delegation-*/` plans/reflections (history, not package content)

---

## Post-refresh smoke (adopter-shaped)

- [ ] `uv run python tools/_fw_refcheck.py --all` (from **source repo**) → **0 unresolved** references
- [ ] `ruff check .` from the package root → **0 findings**. Fix each finding by hand: no
      file-wide ignore, and `# noqa: E402` only on an import that must follow a `sys.path` line.
- [ ] **Installed-copy Pester run.** In an instantiated copy, set `AGENT_MODEL_REGISTRY_HOME`
      to the registry home (`.agent/INSTANTIATE.md`, S2 order) before you run the Pester
      suites under `core/tools/tests/`. Without it, a suite that resolves a model fails on
      the registry lookup, not on the change under test.
- [ ] `python scripts/instantiate.py --config <vars> --dry-run` shows sensible substitutions
- [ ] Grep package for the source slug (case-insensitive) → only hits inside `scripts/placeholders.py`
- [ ] Open `core/.agent/skills/subagent-delegation/SKILL.md` — decision table still fail-closed when `fresh_worker` is unset
- [ ] Confirm never-delegate categories still name: correctness, review verdicts, commit/push, human gates
- [ ] `python tools/issue_triage.py stats` and `python tools/meu_status.py stats` succeed against **empty seeds** in `core/`
- [ ] No `__pycache__` under `core/tools/`
- [ ] **No baked registry drive-root.** `python scripts/refcheck.py --token 'P:/.agent' --token 'P:\.agent'`
      → every hit is a **comment or a documented example**, never a line in a resolver's
      candidate list. (Do not scan for `P:/` alone: it matches `http://`.) The S2 order is
      `AGENT_MODEL_REGISTRY` → `AGENT_MODEL_REGISTRY_HOME` → `%USERPROFILE%/.agent`
      (`.agent/INSTANTIATE.md`); a literal like `P:/.agent` in a wrapper or test is one
      machine's layout — dead on macOS/Linux, and on another Windows box with that drive
      letter it silently reads someone else's registry. The slug gate does not catch this:
      a drive letter is not the source project's name.
- [ ] **No real email address.** `grep -rnIE '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z.]{2,}' core .agent`
      → every hit is a documented placeholder (`example.com`, `example.invalid`, a git
      remote or a commit trailer). A personal inbox belongs only in the adopter's
      gitignored `notify.local.json`, never in the package.

---

## Suggested one-shot sync command pattern

Prefer a small local script (or the PowerShell copy loop used on 2026-07-22) that:

1. Copies the tables above with `Copy-Item -Force`
2. Writes the portable `verification-log.md` stub
3. Runs `sanitize.py --verify`
4. Renames `<source-slug>-*.md` agent files to `{{PROJECT_NAME}}-*.md`
5. Prints a file count + verify OK line into a receipt under the receipts dir

Do **not** commit from this checklist unless a human explicitly asks.

## 2026-09-26 governance migration: selective updates

Root instructions, evidence policy/templates, validation workflows, section registry and
task/closeout validators deliberately diverge from source commits through a32f050b.
Preserve framework PROFILE C egress/human review, D6 commands, D9=no, TEMPLATE_HOME,
registry capability classes and ledger kind/intent/vendor/budget/usage binding. Never
overwrite them by wholesale source recopy. See the maintainer rule-preservation ledger
in docs/execution/plans/2026-09-26-governance-migration/.

Run read-only sanitizer verification, refcheck/selftests, governance/evidence tests and
disposable adoption after updates. Budget targets are AGENTS 170 lines/20,000 UTF-8 bytes,
GUARDRAILS 90 lines/8,000 bytes after substitution. Registry headings must match. Preserve
existing user edits; a planted slug remains a release failure until its owner removes it.
M4 citation scanning, rule audits, hooks and snapshot/lease/reuse adapters are follow-on,
not installed mechanisms. No baseline/hook settings from the source are shipped here, except
the opt-in `core/.claude/settings.notify.example.json` (stop notifications, ADOPTION-GUIDE Step 4d).
