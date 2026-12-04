---
name: campaign-orchestration
description: How the human runs a campaign of the tick engine. Covers how to write a charter, read the digest, answer rulings, read the end states and recover a stopped campaign.
---

# Campaign Orchestration Skill

A campaign is a set of sessions that the tick engine runs (the orch_tick.py module of the
engine port).
The `/orchestrate` workflow (`.agent/workflows/orchestrate.md`) gives the verbs. This skill
tells the human how to use them. The engine never pushes, merges, tags, releases or deploys,
and it never authors an `approved` verdict.

## Write a charter

A charter is a YAML file that sets the limits of one campaign. The schema is
`.agent/schemas/campaign-charter.v1.json`. Put the file in the orchestration folder under
`.agent/context/`, with a name that ends in .charter.yaml. Use a peer charter in that folder
as a model.

1. Set `charter: "campaign-charter/1"` and a new `id` (lower-case letters, digits and `-`).
2. List the sessions in `sessions`. Each session must have one section in a grouping file.
3. List each grouping file in `groupings`, with its `sha256`. The hash does not include the
   `## Session Progress` section.
4. Set `expires` to a UTC time. An expired charter gives `charter_bad:expired`.
5. Set the limits: `concurrency` (`max_claude_workers`, `max_codex_reviews`), `quota`
   (`restarts_per_hour`, `resume_after_usage_limit`) and `decisions` (the tier B rules).
6. Set `commits: "standing-grant"` and `push: "never"`. A charter only makes the limits
   smaller. A charter that makes a limit larger gives `charter_widens:<key>`.
7. Check the charter: `uv run python tools/orch.py charter check <file> --session <s>
   --message <uuid>`. The check changes nothing.
8. Type one line in the chat: `orchestrate start <charter file> sha256:<64 hex digits>`.
   The hash is the sha256 of the charter bytes. Then run the `start` verb with the uuid of
   that line.

## Read the digest

The campaign has two digests.

1. The session digest: the engine writes it at each tick to the orch-digests folder next to
   the store, one file for each campaign. It has one row for each session, with its
   state and kind. The "Parked for you" list shows each session that needs you, with its
   note.
2. The decision digest: the `digest` verb writes it to the orchestration folder under
   `.agent/context/`, in a file that has the campaign name and ends in -decisions.md. It
   lists the decision records of
   the ledger. Each record has an id `L-<n>`.

Read the "Parked for you" list first. Then read the decision records that it names.

## Answer rulings

The decision session rules only tier A decisions. A tier B, tier C or M hit parks the
session as `parked_decision`, and the engine sends you one notice.

1. Read the decision digest. Find the ids of the records that you rule on.
2. Type one answer line in the chat. The line has one or more clauses, with a comma between
   them:
   - `uphold L-<n>` or `uphold L-<n> to L-<m>` keeps the decision of the record or the range.
   - `overturn L-<n> to <option>` or `overturn L-<n> to L-<m> to <option>` changes the
     decision to the option.
3. Run the `review` verb with the uuid of that line. A clause that does not parse gives
   `answer_bad:<clause>`, and the store does not change.

Only a line that you typed counts. An agent message or a tool result is not an answer.

## Read the end states

Run the `status` verb. Each session has one state.

| State | What it means | What you do |
|---|---|---|
| `queued` to `closeout` | The session moves through its stages. | Nothing. |
| `landed` | The result is on local `main`. | Nothing. The engine never pushes. |
| `done` | The session is complete. | Nothing. |
| `parked_decision` | A decision needs your ruling. | Answer the rulings. |
| `parked_human` | A `HALT` file, a round cap, a reviewer stop or two failed jobs of one kind parked the session. After two failed jobs, the engine also writes a `ki` note. | Read the note. Fix the cause. |
| `parked_quota` | The quota governor parked the session. | Nothing. The governor resumes it. |
| `failed` | An operator moved the session to `failed`. The engine does not move a session to this state. | Read the note. Recover the session. |
| `blocked` | The session cannot continue. | Read the note. Recover the session or move it to `failed`. |

The campaign has one of the states `open` and `closed`. An open campaign can also be
paused. The engine sends one notice for each move to `parked_decision`, `parked_human` or
`failed`. It sends no notice for `parked_quota`.

## Recover a stopped campaign

1. The engine stopped. The engine task starts it again within 5 minutes. Only the holder of
   the engine lease runs ticks. A second engine prints `lease_busy` and stops. To start one
   tick now, run `uv run python tools/orch.py tick --once`.
2. A `HALT` file stopped the campaign. The file is HALT in the lanes folder of the git common
   directory. It parks
   each active session as `parked_human`. Fix the cause, remove the file, then move each
   session back.
3. The campaign is paused. Run `status`, then the `resume` verb with the new rev.
4. A session is parked. Move it back to the stage that it left with the `session-move` verb
   of the store module (orch_store.py of the engine port):
   `session-move --db <store> --op <key> --campaign <id> --session <s> --from <state>
   --to <stage>`.
5. A session is `failed` or `blocked`. Move it to `queued` with `--via resume`. A session
   that two failed jobs parked needs a fix first. A recovery move out of `parked_human`,
   `failed` or `blocked` starts the count of failed jobs again at zero.
6. The campaign is closed. A closed campaign does not open again. Write a new charter with
   a new `id` for the sessions that are not done. Then start it.
