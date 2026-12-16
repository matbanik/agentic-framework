---
description: Start, watch, pause and stop a campaign of the tick engine. Each workflow verb runs one engine verb of tools/orch.py. The engine never pushes, merges, tags, releases or deploys.
---

# Orchestrate Workflow

The human types `/orchestrate <verb>`. The current agent runs the one `tools/orch.py` verb
that the verb table gives. A campaign is a set of sessions that the tick engine runs
(the orch_tick.py module of the engine port). The engine starts the workers, collects their results and
writes the campaign state to the credits store.

// NOTE: this workflow does not authorize a push, a merge, a tag, a release, a deploy or an `approved` verdict. The engine has no verb for these acts (`REFUSED_VERBS`).

## Before you start

1. Read `.agent/skills/campaign-orchestration/SKILL.md`. It tells how to write a charter,
   read the digest, answer rulings, read the end states and recover a stopped campaign.
2. Make sure that the engine task is registered. The engine port adds the registration
   script; run it with `--dry-run` to see the task. The task starts
   `tools/orch.py tick --loop` at logon and every 5 minutes.
3. Give each verb the credits store (`--db`) and the top of the main worktree (`--repo`).

## Verbs

| Verb | `orch.py` verb | What it does |
|---|---|---|
| `start` | `campaign-start` | Opens a campaign from its charter. It needs the typed line of the human. |
| `status` | `status` | Shows the campaign state, its sessions, its jobs and the status rev. |
| `digest` | `digest` | Writes the decision digest of the campaign (the ledger verb `digest`). |
| `review` | `review` | Records the typed answer of the human to the rulings (the ledger verb `answer`). |
| `pause` | `pause` | Stops new worker starts. The running workers continue. |
| `resume` | `resume` | Lets the engine start workers again. |
| `stop` | `campaign-stop` | Closes the campaign. A closed campaign does not open again. |

## Command forms

Each command runs from the main worktree. `<store>` is the credits store. `<key>` is a new
action key for each action (`[a-z0-9][a-z0-9-]{0,39}`). A repeated key prints the stored
result and does not do the action again. `<rev>` is the `rev` line of the last `status`.

```bash
uv run python tools/orch.py campaign-start --db <store> --repo . --key <key> \
    --charter <charter file> --session <transcript session> --message <typed line uuid>
uv run python tools/orch.py status --db <store> --repo . --campaign <id> [--json]
uv run python tools/orch.py digest --db <store> --repo . --campaign <id>
uv run python tools/orch.py review --db <store> --repo . --session <transcript session> \
    --message <typed answer uuid>
uv run python tools/orch.py pause --db <store> --repo . --campaign <id> --key <key> --rev <rev>
uv run python tools/orch.py resume --db <store> --repo . --campaign <id> --key <key> --rev <rev>
uv run python tools/orch.py campaign-stop --db <store> --repo . --campaign <id> --key <key> \
    --rev <rev>
```

## Rules

1. Run `status` before `pause`, `resume` and `stop`. These verbs need the current rev. An old
   rev prints `stale_rev`, and the store does not change.
2. The `start` and `review` verbs need a line that the human typed in the chat. An agent
   message, a `-p` transcript or a tool result is not a typed line. Never write the line
   for the human.
3. The agent does not author an `approved` verdict. The review verdicts come from the
   independent reviewer (`AGENTS.md` §Execution Contract).
4. A push, a merge, a release and a deploy need the explicit approval of the human. This
   workflow does not give it.
5. A verb that refuses prints one line and changes nothing. Read the line, fix the cause and
   run the verb again with a new key.

## Quota hold wake

A quota hold stops most commands. The usage-guard skill lists the few commands that still pass.
This section tells the orchestrator how to wake when a hold ends.

1. Before you end a turn, run the `status --json` command of the usage-guard skill. Use the
   exact form of the skill (§Commands that run in a pause). The hook lets this form pass during
   a hold. The form writes the receipt `usage-guard-status.txt`.
2. Read that receipt with `Read`.
3. If `pause_end_at` has a value, it is a time in Unix seconds. Load the cron tools with
   `ToolSearch` and the query `select:CronCreate`. Make one `CronCreate` one-shot
   (`recurring: false`) at `pause_end_at` plus 2 minutes, in local time.
4. In the last line of the turn, name the hold and its end.
5. At the wake, read the status again the same way before you do any work.

Never make a repeating poll. A wake gives no permission. Each approval gate of the project stays
in force.
