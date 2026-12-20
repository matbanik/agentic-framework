---
name: "Completion Timestamp"
description: "Generate the canonical completion timestamp for workflow exit lines, handoffs, and reflections."
---

# Completion Timestamp Skill

Generate the project's canonical completion timestamp using the system clock and local timezone.

## Usage

Run the stamp script with the Windows redirect-to-file pattern. Use its output as the last line of your chat response, or embed it in handoffs/reflections:

```powershell
# // turbo
rtk proxy uv run python .agent/skills/timestamp/scripts/stamp.py *> {{RECEIPTS_DIR}}/stamp.txt; $code=$LASTEXITCODE; Get-Content {{RECEIPTS_DIR}}/stamp.txt; exit $code
```

Read the file that the redirect wrote with the file viewer and copy its single output line verbatim.

## Output Format

```
🕐 Completed: YYYY-MM-DD HH:MM (TZ)
```

Example: `🕐 Completed: 2026-04-30 20:43 (EDT)`

## The last line of a response

`create-plan`, `plan-critical-review`, `plan-corrections`, `execution-session`, `execution-critical-review` and `execution-corrections` end each response with this line. It is a hard exit requirement for every response of those workflows, including checkpoints, short rechecks, short correction summaries and Codex-validation handoffs.

- Copy the output line verbatim as the very last line of the response. No text, bullet, caveat or sign-off may follow it.
- Re-read the workflow file before the stamp. After a context truncation the exit step is not in your context until you re-read it.

## Compressed variants

A checkpoint, a recheck or a correction summary may use a short form: one first line, then the real stamp output as the last line. The short form still needs the stamp script run and its real output copied verbatim.

Checkpoint (`execution-session`):

```text
Checkpoint saved for <project-slug>. Status: <blocked|ready-for-review|complete>. Key evidence: <one sentence>.
🕐 Completed: YYYY-MM-DD HH:MM (TZ)
```

Recheck (`plan-critical-review`, `execution-critical-review`):

```text
Recheck appended to <canonical-review-path>. Verdict: <approved|changes_required>. Key evidence: <one sentence>.
🕐 Completed: YYYY-MM-DD HH:MM (TZ)
```

Corrections (`plan-corrections`, `execution-corrections`):

```text
Corrections applied to <canonical-review-path>. Status: corrections_applied. Key evidence: <one sentence>.
🕐 Completed: YYYY-MM-DD HH:MM (TZ)
```

## When to Use

- As the **very last line** of your chat response when a workflow requires a completion timestamp
- In handoff files (`🕐 YYYY-MM-DD HH:MM (TZ)`)
- In reflection files

## Why This Exists

Tool response `Created At` timestamps are UTC. Agents were incorrectly using them as local time, producing timestamps ~4 hours ahead of actual EDT. This script reads the system clock directly, eliminating the error.
