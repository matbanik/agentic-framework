# Bot PR Adoption

This file states how a project adopts a dependency bot pull request (for example a Dependabot
GitHub Actions bump) when the project's policy is that no bot PR merges on the hosting site.
The bot proposes; the project verifies the proposal locally, lands it through its own commit
tool, and a human pushes. Use it with `core/templates/dependabot.yml.template`.

## The rule

1. **No merge on the hosting site.** Auto-merge stays disabled by policy. Nobody presses the
   merge button of a bot PR, and an agent never opens, merges, comments on or closes one.
2. **One live pins file.** The project keeps one live file of action pins at the repository
   root (one entry per action: the tag, the 40-hex commit SHA and the release date). The pin
   checker reads that file. A pins record inside a closed plan folder is a frozen record, not
   the live file: a check that reads a frozen record breaks on the first bot bump.
3. **The SHA-pin form.** Every remote `uses:` reference in a workflow is a full 40-hex commit
   SHA followed by its tag as a comment: `uses: owner/action@<40-hex sha> # v1.2.3`. A tag or a
   branch name alone is not a pin. Check that the SHA is a commit of the action's own repository,
   not of a fork.
4. **Verify locally, read-only first.** Before any write, read the PR (its author must be the
   bot account, its state open), fetch its head without moving a local ref, and check the bump:
   each changed action moves from one pinned SHA to one pinned SHA, the new tag resolves to the
   new SHA, and the new release is at least as old as the cooldown. Any mismatch refuses the
   adoption with a named reason.
5. **Adopt as one local change.** Apply the same new pins to the local workflow files and to the
   live pins file, run the project's targeted gate over the changed paths, and put the old bytes
   back if any step fails. Never write over a file that another writer changed while the
   adoption ran: keep both versions and refuse.
6. **Land through the commit tool.** The adoption writes one commit packet; the project's commit
   tool (`tools/commit_batch.py`) lands it on the main branch under the human's commit authority.
   The adoption step itself never commits.
7. **The human pushes.** A push stays a human act.
8. **Watch the self-close.** After the push, the bot normally closes its PR because the main
   branch already holds the bump. A status check compares the pins that the PR changed with the
   live pins file on the main branch: a match means the PR was adopted; a mismatch means the bot
   PR and the main branch disagree and a human looks. Do not trust a self-close alone, because the
   bot can also close a PR for other reasons.

## Why

- A merge on the hosting site bypasses the project's local gates and its commit authority.
- One live pins file keeps the checker and the workflows in step; a frozen record cannot.
- The cooldown gives the community time to find a bad release before the project adopts it.

## Adopting the rule in a project

- Copy `core/templates/dependabot.yml.template` to `.github/dependabot.yml` and set the
  ecosystems and folders of {{PROJECT_NAME}}.
- Add the live pins file and point the pin checker at it.
- Write the local adoption step (steps 4-6 above) for the project's own tools; the framework does
  not ship one, because the checker and the workflow names are project-specific.
- Register the adoption commands in the project's command guide in its exact-receipt form, with
  receipts under `{{RECEIPTS_DIR}}`.
