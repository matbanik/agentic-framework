---
name: cli-dispatch
description: CLI dispatch skill for Codex (Invoke-CodexDispatch.ps1) and headless Claude (Invoke-ClaudeDispatch.ps1). Enforces both wrappers, session resume and fork through the wrappers, and the reviewer fallback chain.
---

# CLI Dispatch Skill

## Overview

Route specialized work to the right external CLI:

| Agent | Binary | Primary use | Dispatch form |
|-------|--------|-------------|---------------|
| **Codex** | `codex` via `tools/Invoke-CodexDispatch.ps1` | Validation / review / image gen | Wrapper only — never bare `codex exec` |
| **Claude** | `claude` via `tools/Invoke-ClaudeDispatch.ps1` | Creative writing / critical decisions / reviewer fallback rung | Wrapper only — never a bare headless launch |

Each wrapper manages parameter validation, the permission level (the Codex wrapper: the sandbox of the chosen mode, `FullAccess` by default), artifact structure, the session ID, and exit code propagation. The Codex wrapper also parses token usage.

---

## Authentication & Detection

### Auth Mechanism

- **Claude CLI** reads the `ANTHROPIC_API_KEY` environment variable.
- **Codex CLI** uses user login state. To verify active credentials, use `codex login status` or `codex doctor`.
- For automated / non-interactive Codex dispatches, the `CODEX_API_KEY` environment variable can be set as a child process override.

### Detection

Before dispatching, check Codex authentication status **and** CLI version:
```powershell
# Verify Codex auth status
codex login status

# Verify Codex CLI version (wrapper also enforces this fail-closed)
codex --version
# Required: ≥ 0.145.0 (Invoke-CodexDispatch.ps1 -MinCodexCliVersion default)
```

**Codex version gate (mandatory):** `tools/Invoke-CodexDispatch.ps1` probes
`codex --version` **before** the long `exec` and exits nonzero if the parsed
semver is below `-MinCodexCliVersion` (default `0.145.0`) or is unparseable.
Agents must not bypass with `-SkipCodexVersionCheck` except for fixture tests /
explicit human-approved emergency. Upgrade path: `npm install -g @openai/codex`.

Never manually parse, edit, or attempt to repair the `auth.json` file. All authentication status changes should be handled through `codex login` / `codex logout`.

---

## Sandbox & Permissions

`FullAccess` is the default mode of the PowerShell wrapper `tools/Invoke-CodexDispatch.ps1`. A dispatch that omits `-Mode` runs with the `danger-full-access` sandbox. When that call also omits `-FullAccessJustification`, the wrapper supplies this standard text, and it never writes the text to `status.json`, `receipt.txt` or any other output:

> Codex review runs shell commands and writes P0 receipts to the receipts directory; full access is the {{PROJECT_NAME_TITLE}} default for Codex dispatches.

Every command block in the dispatch docs still passes `-Mode FullAccess` and `-FullAccessJustification` with that same text, so the docs do not lean on the wrapper. A caller text of fewer than 20 non-whitespace characters is refused even when the call omitted `-Mode`, and an explicit `-Mode FullAccess` with no text is refused.

`status.json` records `mode_source` (`explicit` or `default`) and, for full access, `full_access_justification_source` (`caller` or `wrapper-default`); `receipt.txt` has a `Mode Source:` line.

`ReviewReadOnly` and `ReviewWorkspace` stay selectable with an explicit `-Mode`. `-BenchmarkIsolation` still needs an explicit `-Mode ReviewReadOnly`: a call that omits `-Mode` is refused. The POSIX wrapper `tools/Invoke-CodexDispatch.sh` keeps `ReviewReadOnly` as its default and has no standard text, so its command blocks pass `--Mode FullAccess` and `--FullAccessJustification` with the text above.

The `-Mode` parameter maps to the Codex sandbox levels:

| Mode | Codex Sandbox | Description |
|------|---------------|-------------|
| `ReviewReadOnly` | `workspace-write` + `writable_roots=["{{RECEIPTS_DIR}}"]` | Least-privilege review mode **when the Windows sandbox helper is healthy**. Intended to allow workspace + `{{RECEIPTS_DIR}}` writes; product/plan edits stay forbidden by the review prompt. |
| `ReviewWorkspace`| `workspace-write` + `writable_roots=["{{RECEIPTS_DIR}}"]` | Same sandbox boundary as `ReviewReadOnly`; use when the task may need broader in-workspace edits beyond a review handoff. |
| `FullAccess` | `danger-full-access` | The default mode of the PowerShell wrapper; the POSIX wrapper needs `--Mode FullAccess`. An explicit `-Mode FullAccess` requires `-FullAccessJustification` (min 20 characters); a call that omits `-Mode` gets the standard text from the PowerShell wrapper. Product/plan edits remain forbidden by the review workflow prompt. |

> [!CAUTION]
> **Verify the adopter's sandbox.** Probe the required repository/receipt reads and writes
> under PROFILE A. ReviewReadOnly and ReviewWorkspace both use workspace-write; neither
> enforces repository read-only access at OS level. Prompt write-scope restrictions still
> apply. A reproduced sandbox-helper error may justify an authorized FullAccess exception,
> with the wrapper's required justification. A receipt path alone never justifies it.

## Artifact Layout & Retention

### Codex (wrapper)

The wrapper writes all outputs to a unique run directory: `{{RECEIPTS_DIR}}/dispatch/{dispatchId}/`.

#### Artifacts Generated

- `status.json`: Atomic run metadata (durations, exit code, redacted arguments, sizes) and the session keys `cli`, `dispatch_kind`, `session_id`, `session_id_source`, `session_mode`, `source_dispatch_id` and `source_session_id` (see §Resume and Fork).
- `final.md` or `final.json`: The final response from the agent.
- `stderr.txt`: Captured standard error diagnostics.
- `receipt.txt`: Text summary of the dispatch.
- `events.jsonl.gz`: Compressed event logs (only under `CompressOnSuccess` retention).

#### Retention Modes

- `CompressOnSuccess` (default): Compresses event logs to `.gz` on success and deletes the raw `.jsonl`.
- `Keep`: Retains all raw logs and diagnostics.
- `DeleteOnSuccess`: Deletes log and stderr files on successful execution, retaining only the status and final response.

### Claude (wrapper)

`tools/Invoke-ClaudeDispatch.ps1` writes to the same layout, `{{RECEIPTS_DIR}}/dispatch/{dispatchId}/`: `status.json` (the same `dispatch-status.v1` manifest, with `cli` set to `claude`), `final.md` (the `result` field), `output.json` (the raw CLI output), `stderr.txt` and `prompt_temp.txt`. It resolves `-ModelClass` against the registry for the `claude-p` harness, passes `--model`, `--effort` and `--permission-mode` (default `plan`, read-only), and sets a new session ID with `--session-id` on every fresh run. `-MaxBudgetUsd` adds `--max-budget-usd`. `-WorkingDirectory` sets the process directory (default: this repository); the CLI has no `-C` flag, so this directory is where the session runs and where its transcript is stored.

```powershell
pwsh -NoProfile -File tools/Invoke-ClaudeDispatch.ps1 `
  -ModelClass creative_prose `
  -PermissionMode plan `
  -MaxBudgetUsd 2 `
  -PromptFile {{RECEIPTS_DIR}}/dispatch/writing-prompt.txt
```

---

## Resume and Fork

Both wrappers, `tools/Invoke-CodexDispatch.ps1` (and its POSIX port `tools/Invoke-CodexDispatch.sh`, with `--ResumeDispatchId` / `--ForkDispatchId`) and `tools/Invoke-ClaudeDispatch.ps1`, can continue the session of an earlier dispatch. The switches are opt-in; without them every dispatch starts a fresh session.

- `-ResumeDispatchId <id>` continues the same session (Codex `exec resume <session>`; Claude `--resume <session>`). New turns go into that session.
- `-ForkDispatchId <id>` starts a new session with a copy of the source history (Codex `exec fork <session>`; Claude `--resume <session> --fork-session` with a new `--session-id`). The source session does not change.

The wrapper reads the session ID from `<OutputDir>/<id>/status.json` (key `session_id`). The caller never passes a raw session ID. The new run's `status.json` records `session_mode` (`fresh`, `resume` or `fork`), `source_dispatch_id` and `source_session_id`.

**Review classes always start fresh.** `independent_reviewer`, `fallback_reviewer`, `peer_reviewer` and `checklist_validator` refuse both switches, as target and as source. A Codex dispatch with `-Kind` or `-LoopId` (a review-ledger dispatch) also refuses them, so a continuation is always a `-NonReviewDispatch` run with a non-review `-ModelClass`. A source whose `status.json` has a `dispatch_kind` other than `non-review` is refused too. A review round that continues an earlier round's session inherits that round's conclusions, so each round must get a fresh session.

**One live continuation per session.** Two processes that write the same session at the same time can corrupt its history. Do not start a second `-ResumeDispatchId` on a source while one is still running. To branch more than once, use `-ForkDispatchId`, which gives each branch its own session.

**The source run directory must survive.** Retention `Keep` or the default (`CompressOnSuccess`) keeps `status.json`; `DeleteOnSuccess` also keeps it. Do not delete the source directory before the continuation starts.

Every refusal happens before the run directory exists and before the CLI starts. The wrapper writes `<name>: <detail>` on stderr and exits 1:

| Error | Cause |
|---|---|
| `resume_fork_exclusive` | Both switches were given. |
| `resume_refused_review_class` | The target class is a review class, the Codex dispatch has `-Kind` or `-LoopId`, or the source run was a review (review class, or `dispatch_kind` other than `non-review`). |
| `resume_refused_benchmark` | A Codex `-BenchmarkIsolation` run was given a switch. A benchmark starts fresh. |
| `resume_source_not_found` | `<OutputDir>/<id>/status.json` does not exist. |
| `resume_source_invalid` | The source ID is not a valid dispatch ID, resolves outside `OutputDir`, or its `status.json` is not a JSON object. |
| `resume_source_missing_session_id` | The source `status.json` has no `session_id`. |
| `resume_source_invalid_session_id` | The source `session_id` is not a UUID. |
| `resume_source_is_target` | The source ID equals the new run's `-DispatchId`. |
| `resume_source_cli_mismatch` | The source run used the other CLI (`cli` is not this wrapper's CLI). |
| `resume_source_workdir_mismatch` | The source `working_directory` differs from this run's working directory. Both CLIs store sessions per directory. |
| `resume_source_class_mismatch` | The source `model_class` differs from this run's `-ModelClass`. |

Examples. The Claude wrapper's `-ValidateOnly` runs every check above and prints `dispatch_args_ok` without a launch; the Codex wrapper has no dry-run switch, but its refusals still happen before the launch:

```powershell
pwsh -NoProfile -File tools/Invoke-CodexDispatch.ps1 -ModelClass translator_prose -NonReviewDispatch `
  -ResumeDispatchId heron-1 -DispatchId heron-2 -PromptText "Continue."
pwsh -NoProfile -File tools/Invoke-ClaudeDispatch.ps1 -ModelClass isolated_worker `
  -ForkDispatchId osprey-1 -DispatchId osprey-2 -PromptText "Try the other branch." -ValidateOnly
```

```bash
bash tools/Invoke-CodexDispatch.sh --ModelClass translator_prose --NonReviewDispatch \n  --ResumeDispatchId heron-1 --DispatchId heron-2 --PromptText "Continue."
```

---

## Stdin & Prompt Delivery

### Codex wrapper

To prevent command-line length limits on Windows (8191 characters), prompts must be supplied to the wrapper using one of:
1. `-PromptText`: For short, manual prompts.
2. `-PromptFile`: For large, generated prompts.

The wrapper automatically feeds the prompt content to Codex's stdin via the `-` argument, avoiding command-line truncation.

### Invoking a CLI directly on macOS/Linux: close stdin

The wrappers already redirect stdin, so this does not apply to them. It applies when you
run a CLI agent yourself from a shell — a quick one-off, a script, a CI step:

```bash
# // turbo
codex exec --json -o "$OUT" - < "$PROMPT_FILE"      # prompt on stdin: fine, stdin ends at EOF

# // turbo
codex exec --json -o "$OUT" -p "short prompt" < /dev/null   # prompt in argv: close stdin
```

**Always give a non-interactive CLI either a real stdin that reaches EOF or `< /dev/null`.**
A CLI launched from an agent's shell inherits that shell's stdin, which never reaches EOF.
Anything the CLI decides to read — a confirmation, an auth code, a "press enter to
continue" — blocks forever on a descriptor no one will ever write to. There is no output
and no error; the dispatch simply never returns and the turn dies on timeout.

This is why the symptom looks like "the model is slow" rather than "the tool wants input",
and why the fix is a habit rather than a diagnosis: you cannot tell the two apart from the
outside, so close stdin every time and the failure mode stops existing. The Windows
equivalent is `< NUL`.

Corollary for background jobs: `&` does **not** close stdin. A backgrounded CLI without an
explicit redirect blocks the same way, and on some shells is stopped by `SIGTTIN` instead —
which looks identical from the caller's side.

---

## Web Search Integration

If a task requires web search (e.g. searching for API documentation, package versions, or online references), pass the `-UseSearch` switch to the wrapper.

- **`-UseSearch`**: Under the hood, this passes the `--search` switch to the Codex CLI. The older `--enable web_search` option is deprecated and has been retired.

---

## Codex Subagents

- Codex supports prompt-driven delegation and custom subagents using configuration settings.
- Use the interactive `/agent` command for subagent inspection.
- Subagents do NOT guarantee token savings (they often consume more tokens due to independent context loading). They are useful primarily for keeping noisy sub-tasks out of the coordinator's main context.
- The `--subagent` CLI flag is unsupported.
- **CSV Workflow**: The experimental `spawn_agents_on_csv` configuration allows spawning agent workers dynamically from a source CSV task sheet.
- **Subagent defaults when unset**:
  * `agents.max_threads` defaults to `6` concurrent open agent threads.
  * `agents.max_depth` defaults to `1`, allowing only the root thread to spawn direct children.
  * `agents.job_max_runtime_seconds` is optional; `spawn_agents_on_csv` falls back to `1800` seconds per worker when it is unset.

---

## Dispatch Templates

### Timeout / process-tree defaults

`Invoke-CodexDispatch.ps1` polls until `turn.completed`/`turn.failed` **and** a non-empty
`-o` final artifact, or until timeout:

| `ReasoningEffort` | Default `-TimeoutSec` |
|-------------------|----------------------:|
| `medium` | 900 (15m) |
| `high` | 1800 (30m) |
| `xhigh` | 2700 (45m) |
| `max` | 3600 (60m) |

Override with `-TimeoutSec <n>`. On timeout/hang the wrapper kills the **process tree**
(`taskkill /T`) so orphaned Codex/`node` children cannot keep writing after a failed
status. If a timeout happened before any terminal event, a short `-PostKillGraceSec`
(default 90) reparse can salvage a late `turn.completed` + final artifact.

#### Kind floor: the effort tier is not a size estimate

The table above answers "how hard should it think", which is a different question from
"how much does it have to read". A `medium` **execution** review inherits 900s, reads the
whole change plus its receipts, and dies mid-verdict — and the round is spent either way,
because the ledger counted a dispatch it permitted. So the kind carries a floor:

| Dispatch kind | Timeout floor | Effect |
|---|---:|---|
| `execution`, `multi-handoff` | 2700 (45m) | Raises a derived timeout below the floor |
| `plan`, `discovery`, `handoff` | — | Effort default stands |

- The kind is **read from the loop**, not from a flag: the wrapper takes the mode the
  ledger recorded at `begin`. `-Kind <kind>` is an optional *assertion*, and a `-Kind`
  that disagrees with the loop is exit 1 (`kind_mismatch`) — that disagreement usually
  means the dispatch is aimed at the wrong loop, whose budget is the one being spent.
- `-Kind` with `-NonReviewDispatch` is exit 1 (`kind_not_applicable`).
- An explicit `-TimeoutSec` below the floor is **honoured** — small execution reviews
  exist — but the wrapper says so on stdout, because a truncated verdict is
  indistinguishable from a reviewer that found nothing.
- The resolved kind and timeout are printed before the gate returns, so
  `-GateOnly` reports them without paying for a dispatch, and `status.json` records
  `dispatch_kind` + `timeout_floor_applied`.
- If the ledger's `evaluate` output does not name a mode, the wrapper exits **3**
  (`ledger_mode_unavailable`) rather than guessing a kind. The wrapper and
  `tools/review_ledger.py` ship as a pair; update them together.

### Durable review payload

Include the handoff's evidence.v1 records: command/procedure, exit/result, selected scope,
input identity and pasted decisive output. Promote the final verdict/findings into the
rolling repository review before raw-log retention removes working files. Inside the review
rounds, verify the targeted evidence against current D6 identity; the reviewer does not ask
for full evidence, because the one full gate (H1-2) runs after approval. Stale targeted
evidence requires a fresh targeted run. Independent targeted probes test the claims. See
execution-critical-review.

Dispatch containment is physical, not a temp/tmp name ban: output under RECEIPTS_DIR,
cwd/schema under PROJECT_ROOT, prompt under either root. Keep fixture temp cleanup separate.
Do not replace framework wrappers with product copies: framework Kind is
plan|execution|discovery|handoff|multi-handoff and binds intent/vendor/usage to the ledger.
Usage is recorded before retention. A successful process exit alone is not approval.

When the project runs in an executor worktree (`tools/executor_worktree.py`), the reviewer runs with `-WorkingDirectory` set to that worktree, the tree of record the gate ran on; the wrapper accepts the `-RepoRoot` (default `{{PROJECT_ROOT}}`) and any git worktree of it, and `-ValidateOnly` checks the arguments (`dispatch_args_ok`) without launching Codex. A scratch clone (`<RepoRoot>-wt/.clones/<slug>`) or a gate candidate (`<RepoRoot>-wt/.gate-candidates/<slug>`) made by `tools/executor_worktree.py` is also accepted as `-WorkingDirectory`, checked by its marker in `.git` (`scratch-clone.json` whose `main` is the `-RepoRoot`, or `gate-candidate.json` whose `clone` is such a clone); on the replay route the worker review runs in the clone and the integration review in the candidate, each with the `-AuthorVendor` of its delta (`tools/result_snapshot.py brief` prints one `dispatch <delta> -AuthorVendor <vendor>` line per vendor). Before the worker review dispatch, choose its `-DispatchId` and run `tools/result_snapshot.py seen --clone <clone> --out <file> --dispatch-dir <OutputDir>/<DispatchId>`; `brief --dispatch-dir <OutputDir>/<DispatchId>` writes the integration record `<out>.seen.json`. Take the record before the dispatch starts, once per `-DispatchId`: `seen` and `brief` refuse a folder that is there (`seen_late`) and a folder that another record claimed (`dispatch_claimed`). Name the folder in one canonical spelling: a name part that ends in a dot or a space, or a last part that is not a `-DispatchId`, is refused (`dispatch_bad`), because Windows reads it as another spelling of a folder. Record each approved review with `tools/result_snapshot.py review --verdict <OutputDir>/<DispatchId>/final.json --seen <file>` of the record that its dispatch read, so the review key is the input that the reviewer saw; an older verdict, or one from another dispatch folder, is refused.

### Routine Code Review (use the verified adopter sandbox)

```powershell
pwsh -NoProfile -File tools/Invoke-CodexDispatch.ps1 `
  -LoopId review-core-index-2026-09-07 `
  -Mode FullAccess `
  -FullAccessJustification "Codex review runs shell commands and writes P0 receipts to the receipts directory; full access is the {{PROJECT_NAME_TITLE}} default for Codex dispatches." `
  -ReasoningEffort medium `
  -PromptText "Review the changes in packages/core/src/index.ts for potential logic errors."
```

### Structured Review Verdict (JSON Output)

```powershell
pwsh -NoProfile -File tools/Invoke-CodexDispatch.ps1 `
  -LoopId review-core-index-2026-09-07 `
  -Kind execution `
  -Mode FullAccess `
  -FullAccessJustification "Codex review runs shell commands and writes P0 receipts to the receipts directory; full access is the {{PROJECT_NAME_TITLE}} default for Codex dispatches." `
  -ReasoningEffort high `
  -OutputSchema .agent/schemas/review-verdict.schema.v2.json `
  -PromptFile {{RECEIPTS_DIR}}/dispatch/review-prompt.txt
```

**Output rule of a review verdict** (the verdict schema states it too):

An `approved` verdict needs at least one checklist item, each with result `pass` or `n/a`, and no finding with `blocking: true`; a `fail` or `partial` checklist result needs `changes_required`, which needs at least one finding with `blocking: true`.

## The review-loop bound: `-LoopId` or `-NonReviewDispatch`

> [!IMPORTANT]
> **Both wrappers require exactly one of `-LoopId <id>` / `-NonReviewDispatch`.** There is
> no default, and omitting both is exit 1 (`loop_id_required`). This is deliberate: a review
> dispatch with no loop is an unbounded review loop, and if the flag had a default then "the
> caller forgot" and "this genuinely is not a review" would produce identical behaviour with
> no way to tell them apart afterwards.

With `-LoopId`, the wrapper runs `tools/review_ledger.py evaluate` **before** resolving a
model or launching the CLI — the cheapest moment to refuse a round is before it costs
anything. Open the loop once, then pass the same id every round:

```bash
export RECEIPTS_DIR=/absolute/path/outside/the/repo   # required; no default (F3/F3b)
# --producer: this agent may never author a verdict in this loop
python tools/review_ledger.py begin \
  --loop-id review-core-index-2026-09-07 \
  --review-mode execution \
  --producer builder-agent \
  --goal-anchor "<one sentence: what this work was for>" \
  --ac-file docs/execution/plans/<plan>/implementation-plan.md
```

`begin` takes the loop's round and token limits from `.agent/review-limits.json` (the
ledger's constants when it is absent), then from the plan's `review_limits` block in the
`--ac-file` frontmatter, and prints their source.

After each dispatch, record the verdict so the next round is counted:

```bash
python tools/review_ledger.py record \
  --loop-id review-core-index-2026-09-07 \
  --verdict-file "$RECEIPTS_DIR/dispatch/<id>/final.json"
```

`-GateOnly` consults the ledger and exits without dispatching — use it to find out whether a
round is permitted before spending one.

**Wrapper exit codes for this gate:**

| Code | Meaning | What to do |
|---|---|---|
| `0` | A round is permitted (or `-GateOnly` and the gate passed) | Proceed |
| `1` | Neither flag given, both given, a malformed `-LoopId`, or a `-Kind` that contradicts the loop / accompanies `-NonReviewDispatch` | Fix the invocation. On `kind_mismatch`, check *which loop* you are dispatching against before changing the flag |
| `9` | **The ledger refused this round.** A decision, not an error | Apply the specific relief its message names, or escalate to a human |
| `3` | The gate could not be evaluated — no `python3`/`python`, `review_ledger.py` absent, or its output did not name the loop's mode (`ledger_mode_unavailable`) | Fix the tooling; the wrapper and the ledger are one pair. **Never read 3 as a pass**: "could not check" is not "checked and permitted" (V5/V31) |

`9` is kept distinct from `1` and `3` because "the loop is over" and "the tool broke" call for
opposite responses, and merging them is how a repo comes to believe a refused round was
merely a flaky failure worth retrying.

**Do not answer a `9` by re-running with `-NonReviewDispatch`.** That flag is recorded in
`status.json` as `ledger_gate: bypassed-non-review`, so the bypass is auditable — a receipt
marked that way whose prompt is plainly a review is the signal that a stop was routed around.
The reliefs that actually apply are named in the refusal text: `grant` for a round budget,
`relieve` for one mechanism, and for a scaffolding stop, ending the loop.

See [`.agent/docs/verification-principles.md`](../../docs/verification-principles.md) V41
(the count belongs on disk) and V43 (a loop bounded only by volume converges on its own
instrumentation) for why the stops are shaped this way.

---

## Reviewer Effort Policy (D4, 2026-06-13; effort bands re-measured 2026-07-11
against the then-current `independent_reviewer` class)

For LLM-as-judge or critical-review tasks, more reasoning is NOT monotonically better—it can inflate confidence and false positives. We enforce the following limits:
- **Codex `independent_reviewer`:** `medium` for routine/contract-bound review; `high` for hard adversarial passes (risk paths, contract surfaces, concurrency/security, or round-2-after-High).
- **Claude fallback reviewer (`tools/Invoke-ClaudeDispatch.ps1 -ModelClass fallback_reviewer -PermissionMode bypassPermissions -ReasoningEffort high`):** `high` (NOT `max`). A fresh session every round; the wrapper refuses both continuation switches for this class.
- **Reserve `max`/`xhigh`** for explicitly-tagged **verifiable deep sub-reviews only** (security exploitability, concurrency/races, architecture/dependency-rule). Never the default verdict effort.
- **Pin Model and Effort explicitly** in every wrapper dispatch so reviewer behavior does not drift with global configuration.
- Cross-vendor minority-veto: Run Codex + Claude independently on the same rubric; any evidence-backed High finding from EITHER vendor vetoes (raises true-negative rate against over-acceptance bias).

### Dispatch Decision Table

To prevent routing policy duplication, the canonical first-match decision table (mapping tasks to models, efforts, and API costs) is maintained exclusively in [`.agent/docs/model-routing.md`](../../docs/model-routing.md) §Model-Routing-Table. Refer to that document for all routing logic and criteria.

---

## Rate-Limit Fallback Protocol

When Codex CLI is rate-limited or unavailable:

### 1. Detection
- **Claude CLI:** Output contains `session limit` or `resets` (Usually 15-60 min).
- **Codex CLI:** Exit code 1 + `rate limit` or `429` in log (Usually 1-5 min).

### 2. Provider Substitution Matrix
| Primary | Task Type | Substitute | Quality Trade-off |
|---------|-----------|------------|-------------------|
| Codex `independent_reviewer` | Validation review (deep/infra) | **A different-vendor CLI you have configured** | Cross-vendor is the requirement. Run at high effort. |
| Codex `independent_reviewer` | Validation review | Same model family via web (manual) | Same family; no file access, requires manual copy-paste of results. Still cross-*context*, so it beats self-review. |
| Any | Validation review | Headless Claude: `Invoke-ClaudeDispatch.ps1 -ModelClass fallback_reviewer` | Same-vendor when the author is too, and flagged so in the verdict. Only on a rate-limit receipt; see §Same-vendor fallback below. |

#### Same-vendor fallback

The `fallback_reviewer` rung is a fallback, never a choice. It runs only after rung 1 has
produced a rate-limit or unavailability receipt; in a fresh headless process, never the
authoring session or a subagent of it; at a reviewer tier at least the author's; and its
verdict says it is same-vendor review. Effort flags do not buy independence — the fresh
process and the tier floor are what separate it from self-review, which stays forbidden.
When it is limited too, the escalation is the **human handoff path in §0**. Conditions:
`model-routing.md` §Independent-reviewer chain.

### 3. Fallback Steps
0. **If PROFILE forbids egress (C1/C2/C3b or E5):** stop for B4's named human reviewer. Do not write `<provider>-web-prompt.md` and do not request manual external submission. Skip the rest of this section.
1. **Advance to the next reviewer rung** (`model-routing.md` §Independent-reviewer chain), the flagged same-vendor rung included (`tools/Invoke-ClaudeDispatch.ps1 -ModelClass fallback_reviewer -PermissionMode bypassPermissions -ReasoningEffort high`, a fresh session).
2. **If every machine rung is exhausted:** Save the prompt to a file at `{{RECEIPTS_DIR}}/dispatch/<provider>-web-prompt.md`.
3. **Present to user (HARD STOP):** Inform them all rungs are rate-limited, as a Decision Brief (`.agent/docs/human-decision-protocol.md` §5): recommendation first (manual web submission of the saved prompt, or a timed retry — whichever the evidence favours, with why), the other option compared against it, and the default if unanswered.
4. **Collect results:** User pastes the web response into `{{RECEIPTS_DIR}}/dispatch/<provider>-web-response.md`.

### 4. Capability and Round-Cap Constraints
- **EGRESS_PRECEDENCE.** External review dispatch is mandatory unless PROFILE C1/C2/C3b or E5 forbids sending work to an external provider; then stop for B4's named human reviewer. That stop is **not** SIGN 1. Self-review remains prohibited. `plan_to_exec_gate: human` is a separate post-`approved` pause. Missing CLI (`can_dispatch_external_reviewer == no`) is **not** the same as forbidden egress: when dispatch was permitted but the CLI is missing, follow the rate-limit fallback below (including a provider web-prompt when that fallback applies). When egress is forbidden, you must not prepare a provider web-prompt and must not request manual external submission.
- **Round-cap behavior**: The plan review correction loop is capped at the plan loop's round budget (`review_limits.plan_rounds`, else `rounds.plan` in `.agent/review-limits.json`; default 3; `review_ledger.py state` prints it). When the cap is reached, it is a HARD STOP. Do NOT bypass the gate; present the current state to the user and wait for explicit human instructions.

---

## Cross-Platform Dispatch

Two Codex wrappers ship with the same contract:

| Wrapper | Host | When to use |
|---------|------|-------------|
| `tools/Invoke-CodexDispatch.ps1` | Windows (native); macOS/Linux under `pwsh` | Default when PowerShell 7 is available |
| `tools/Invoke-CodexDispatch.sh` | macOS/Linux bash | When `pwsh` is unavailable or you prefer POSIX |

Do not call bare `codex exec` for reviews — use one of the wrappers.

| Host | Shell for wrapper | Redirect form | Sandbox probe | Notes |
|------|-------------------|---------------|---------------|-------|
| Windows | `pwsh` (or Windows PowerShell for `*>` only) | `*> {{RECEIPTS_DIR}}/…` | Windows sandbox helper (see §Sandbox) | Prefer `pwsh` when the child needs modern cmdlets (`Get-FileHash`) |
| macOS | `pwsh` **or** `bash tools/Invoke-CodexDispatch.sh` | `*>` inside `pwsh`; native zsh/bash uses `> file 2>&1` | `codex sandbox macos --log-denials <cmd>` | See [`.agent/docs/macos-setup.md`](../../docs/macos-setup.md) for Tahoe / Gatekeeper / `#23802` preflight |
| Linux | `pwsh` **or** `bash tools/Invoke-CodexDispatch.sh` | same as macOS | platform sandbox mode for the host | Receipts dir must be in `writable_roots` |

**macOS/Linux — PowerShell wrapper** (exact-evidence class → unfiltered receipt):

```bash
# From the adopter repo root, under pwsh:
pwsh -NoProfile -File tools/Invoke-CodexDispatch.ps1 \
  -LoopId "$LOOP_ID" \
  -Mode FullAccess \
  -FullAccessJustification "Codex review runs shell commands and writes P0 receipts to the receipts directory; full access is the {{PROJECT_NAME_TITLE}} default for Codex dispatches." \
  -ReasoningEffort medium \
  -OutputSchema .agent/schemas/review-verdict.schema.v2.json \
  -PromptFile "$RECEIPTS_DIR/dispatch/review-prompt.txt" \
  > "$RECEIPTS_DIR/dispatch/review-run.txt" 2>&1
code=$?
tail -n 40 "$RECEIPTS_DIR/dispatch/review-run.txt"
exit $code
```

**macOS/Linux — POSIX wrapper** (no `pwsh` required):

```bash
chmod +x tools/Invoke-CodexDispatch.sh
tools/Invoke-CodexDispatch.sh \
  --LoopId "$LOOP_ID" \
  --Mode FullAccess \
  --FullAccessJustification "Codex review runs shell commands and writes P0 receipts to the receipts directory; full access is the {{PROJECT_NAME_TITLE}} default for Codex dispatches." \
  --ReasoningEffort medium \
  --OutputSchema .agent/schemas/review-verdict.schema.v2.json \
  --PromptFile "$RECEIPTS_DIR/dispatch/review-prompt.txt" \
  > "$RECEIPTS_DIR/dispatch/review-run.txt" 2>&1
code=$?
tail -n 40 "$RECEIPTS_DIR/dispatch/review-run.txt"
exit $code
```

> [!NOTE]
> `$code` here can be `9` — the ledger refused the round. Treat that as a terminal decision,
> not a retryable failure; see the exit-code table above. A retry loop that treats every
> non-zero code the same will hammer a closed loop forever.

Before the first real review on macOS, prove the receipts directory is writable inside the Seatbelt profile:

```bash
codex sandbox macos --log-denials -- sh -c "echo ok > \"$RECEIPTS_DIR/sandbox-probe.txt\""
```

> Full install, auth, `CODEX_HOME`, Seatbelt mapping, shell-translation table, and known
> blockers live in [`.agent/docs/macos-setup.md`](../../docs/macos-setup.md). Do not invent
> a second macOS contract here.

## Codex on a fleet member

A fleet member runs one Codex job at a time, and every Codex run there goes through
`tools/Invoke-CodexDispatch.ps1`.

- **`FLEET_CODEX_LOCK`.** A fleet Codex job and the member's credits launcher both set it to
  `<fleet home>/codex.lock`. The wrapper holds the named
  file open, unshared, until it exits. A job inherits the variable, so a job that calls the wrapper finds the
  file held. A second wrapper exits `11` with `codex_job_busy`. `fleet.py` names that exit `CODEX_BUSY_EXIT`,
  and its `status` reports the run as the `codex_job_busy` refusal.
- **`-CodexExecutable`.** While `FLEET_CODEX_LOCK` is set, the program is always the `codex` on `PATH`. A
  named one is refused with `codex_executable_refused` before the lock is taken.
- **`CODEX_MODEL_CLASS`.** `isolated_worker` (`$CodexModelClass` in `.agent/fleet/fleet-tasks.ps1`). Each
  fleet Codex start and resume passes it as `-ModelClass` with `-NonReviewDispatch`, because the wrapper
  refuses a resume on a review class. It's bound only in the member's own registry copy.
- **`-Mode FullAccess`.** A fleet Codex job runs with full access and a fixed `-FullAccessJustification`:
  under the member's S4U task, the Windows sandbox can't start `pwsh` or apply a patch. The job's brief
  keeps its writes to the slot and the system temp folder, and no sandbox enforces that. A Claude job's
  call to Codex also uses `-Mode FullAccess`, for the same reason: its `allow_codex` rule names that mode
  only, and the call must pass its own `-FullAccessJustification`.
- **D-5's route: Claude calling Codex.** A Claude job on a member reaches Codex only through this wrapper,
  with `-NonReviewDispatch`, never bare `codex exec`. The answer reaches the job only as a file that Codex
  writes in the slot: the wrapper's stdout carries only its ledger lines. The lock doesn't see a bare
  `codex exec` run inside a job's sandbox.

---

## Routing Policy

For details on model assignments and fallback reviewer rungs, refer to the canonical routing policy in [`.agent/docs/model-routing.md`](../../docs/model-routing.md).
