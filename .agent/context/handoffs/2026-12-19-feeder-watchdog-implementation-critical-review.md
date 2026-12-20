---
date: "2026-12-19"
review_mode: "execution"
review_round: 1
target_plan: "C:/Temp/agentic-framework/receipts/2026-12-19-feeder-watchdog/acceptance.md"
verdict: "approved"
findings_count: 0
template_version: "2.2"
requested_verbosity: "standard"
agent: "Codex"
---

# Critical Review: feeder-watchdog

> **Review Mode**: `execution`
> **Verdict**: `approved`

## Intent Anchor

The scheduled task "\Fleet\CI feeder watchdog" never shows a window, and a feeder restart leaves exactly one copy of that feeder, with the smallest change that does it.

## Scope

**Target**: `.agent/fleet/feeder_watchdog.sh`, `.agent/fleet/register-watchdog.ps1`, and `scripts/tests/test_feeder_watchdog.py`.
**Review Type**: independent implementation review, round 1.
**Checklist Applied**: implementation IR checklist and evidence/claim verification.

Confirmed branch `main`, HEAD `2122029`. There is no plan folder; the supplied acceptance file is the contract. Other dirty files listed in the request were excluded. No delegation, task registration, task start/end, process termination, or production script execution occurred. All watchdog executions used the test's stub-command approach and scratch feeder folders. The sole repository write is this canonical review file; its path was checked before creation.

Independently calculated SHA-256 identities, also checked against the tested scratch copies after testing:

| Input | SHA-256 |
|---|---|
| `.agent/fleet/feeder_watchdog.sh` | `3fae7ec07315c8d77f649b1213aa0a38bf5840c87040dfb23467aacf432ba1fe` |
| `.agent/fleet/register-watchdog.ps1` | `4de5eb23798d7e9baf1c42e794e11de0ab885598b0c94197076dae512754de81` |
| `scripts/tests/test_feeder_watchdog.py` | `e497b7f327beb28c1183c60030ed4fcc474942afc693fca5967d703e94f27c27` |

## Findings

No evidence-backed blocking or non-blocking defect survived verification.

| # | Severity | Blocking | Kind | Finding | File:Line | Recommendation | Status |
|---|----------|----------|------|---------|-----------|----------------|--------|
| — | — | — | — | None | — | — | — |

## Behavioral Assessment

1. **Old readings and overlap.** The incident log independently contains six restarts at 16:24:07–09Z, with ages 1060/1061 seconds, including repeated `no_live_pid` and a `kill_fail`. These lines establish the burst, not its precise process timing. The new read at `.agent/fleet/feeder_watchdog.sh:74` recomputes the newer heartbeat/log mtime after the status query. A two-process barrier probe let both readers reach the query with stale readings, refreshed the heartbeat, then released both: both returned `skip:fresh_again`, with no `/End`, `/Run`, or taskkill. Thus a recovered feeder is protected even when several earlier readings were old. The check is not atomic serialization: releasing both with the heartbeat still old produced two `/Run` requests. This constructed direct launch bypasses Task Scheduler; it does not demonstrate concurrent starts under the new scheduler settings, and does not establish a need for a lock in the selected design.

2. **Normal paths.** `.agent/fleet/feeder_watchdog.sh:56` retains the original max(beat, log) calculation. Ready/stale gives exactly one `/Run`; Running/stale gives `/End` followed by exactly one `/Run`. Stop-file, logged-stop, disabled and missing tasks all skip. Dry run issues only `/Query`. Fresh beat or log skips initially; either becoming fresh during `/Query` skips at the new read. Relative conf paths containing spaces, comments, blank lines and CRLF limits still parse. Missing conf returns 2 without task calls. These probes deliberately contain no live feeder PID: they verify restart commands and routing, not an operating-system process-count postcondition or kill success.

3. **Time limit.** `.agent/fleet/register-watchdog.ps1:13` changes only three minutes to one hour; `IgnoreNew`, both triggers, and the `conhost.exe --headless` action at line 6 remain intact. Creating an unattached settings object independently returned `PT1H`; no task was changed. A truly hung watchdog can now suppress scheduled replacement starts for up to an hour rather than three minutes. The old timeout could leave its bash child working while later runs entered, so the old three-minute limit was not a reliable recovery mechanism. Keeping the host for slow runs is the requested tradeoff. Beyond an hour, or for pre-existing orphan/manual runs, the overlap and window risks remain. The second read also leaves a check-to-action interval through `kill_old` and `/End` at lines 76–81; under load this interval need not be only one second. No new timeout or lock machinery is justified by the permitted probes.

4. **Comments and claims.** The new heartbeat-helper comment and the explanation before the second read accurately describe the code. The register comment's host-loss explanation is consistent with the supplied historical orphan-process logs, but the causal step from host loss to visible windows remains inferred, as the author explicitly acknowledges. The exact historical maximum of 31 minutes is not independently established by the supplied probe bundle or the incident restart lines; it is historical context, not a tested bound. The test module correctly describes its fake commands and isolated feeder. Its host-lifetime test is a source-setting regression check, not a runtime host/window test. No comment establishes an unlimited no-window or exactly-one-process guarantee.

5. **Deployment boundary.** A read-only query of the real task returned `PT3M` and `IgnoreNew`. The implementation has not been registered on that task. Approval covers the supplied files, not a claim that the running installation already uses the fix. Registration was expressly prohibited during review.

## Checklist Results

### Implementation Review

| Check | Result | Evidence |
|---|---|---|
| IR-1 live runtime | n/a | New live task/feeder execution prohibited. Inspected historical probe scripts/logs; no independent GUI or scheduler-lifetime reproduction claimed. |
| IR-2 stubs | pass | Fake task commands precede real commands on PATH; scratch environment overrides feeder list and log. Exact calls are asserted. No live PID in fixtures. |
| IR-3 error mapping | n/a | No API routes or error mappings changed. |
| IR-4 generalization | pass | Both heartbeat sources tested before and during query; scheduler triggers/action/IgnoreNew preserved. |
| IR-5 test rigor | pass | Per-test grades below; independent red/green and 13 extra behavioral probes. |
| IR-6 boundary validation | n/a | No new input/write API; existing conf behavior independently exercised. |
| IR-7 AC coverage | pass | AC-1 source setting/object plus inspected historical runtime evidence; AC-2 behavioral recovery probes; AC-3 restart/stop probes; AC-4 scoped diff, no new guard. Limitations stated above. |

| Test | Grade | Reason |
|---|---|---|
| `test_old_heartbeat_restarts_the_feeder_once`, line 98 | Strong for command behavior | Exact `/Query`, `/Run` list and successful output; no extra action allowed. Does not count real processes. |
| `test_heartbeat_that_turns_fresh_during_the_run_stops_the_restart`, line 108 | Strong | Real bash control flow, intervening heartbeat update, exact absence of restart; fails on base for extra `/Run`. |
| `test_task_limit_keeps_the_host_of_a_slow_run_alive`, line 116 | Adequate | Exact settings regression check; fails on the old limit. It cannot itself prove host lifetime or GUI behavior. |

### Independently Executed Evidence

The following Python drivers were created only in the allowed scratch folder. `run_checks.py` copies the three scoped inputs, obtains the two old scripts with `git show 2122029:<path>`, and runs the unchanged new test on both states. Each pytest invocation uses `-B -p no:cacheprovider`, scratch `--basetemp`, and a scratch working directory. The driver asserts the expected child exits; pytest's actual exits are recorded separately below.

```json
{"schema_version":"evidence.v1","check_id":"red-green","command":"rtk proxy python -B C:/Temp/agentic-framework/receipts/2026-12-19-feeder-watchdog/review-r1/run_checks.py","cwd":"P:/agentic-framework","scope":"all three new tests on byte-identical current copies and base scripts","phase":"targeted","exit_code":0,"result":"pass","tested_state":"HEAD 2122029; scoped SHA-256 values above","output":"current pytest exit 0: 3 passed in 0.72s. base pytest exit 1: 2 failed, 1 passed in 0.70s. Failures: test_heartbeat_that_turns_fresh_during_the_run_stops_the_restart (extra /Run /TN \\Test\\feeder); test_task_limit_keeps_the_host_of_a_slow_run_alive (missing -Hours 1). Normal old-heartbeat restart passed on both."}
```

```json
{"schema_version":"evidence.v1","check_id":"extra-behavior","command":"rtk proxy python -B C:/Temp/agentic-framework/receipts/2026-12-19-feeder-watchdog/review-r1/extra_checks.py","cwd":"P:/agentic-framework","scope":"13 isolated bash probes with fake schtasks/taskkill and scratch configuration","phase":"targeted","exit_code":0,"result":"pass","tested_state":"scoped SHA-256 values above","output":"13 passed: old Ready, old Running, stop file, logged stop, disabled, missing task, dry Running, fresh beat, fresh log, recovered beat, recovered log, relative conf with spaces/comments/CRLF, missing conf. Running calls Query/End/Run; dry calls Query only; missing conf exits 2 with no calls; recoveries call Query only and report skip:fresh_again."}
```

```json
{"schema_version":"evidence.v1","check_id":"overlap-boundary","command":"rtk proxy python -B C:/Temp/agentic-framework/receipts/2026-12-19-feeder-watchdog/review-r1/overlap_checks.py","cwd":"P:/agentic-framework","scope":"two deliberately concurrent stubbed watchdogs, with/without heartbeat recovery during query barrier","phase":"targeted","exit_code":0,"result":"pass","tested_state":"scoped SHA-256 values above","output":"With recovery: both skip:fresh_again age=0s, each calls only Query. Without recovery: each reports restart:started and calls Query/Run. Confirms recovery protection and residual lack of serialization; direct launch bypasses Task Scheduler."}
```

```json
{"schema_version":"evidence.v1","check_id":"settings-object","command":"rtk proxy pwsh -NoProfile -Command 'New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew | Select-Object ExecutionTimeLimit,MultipleInstances | ConvertTo-Json -Compress'","cwd":"P:/agentic-framework","scope":"construct unattached settings only","phase":"targeted","exit_code":0,"result":"pass","tested_state":"installed ScheduledTasks module; source settings at register-watchdog.ps1:13","output":"{\"ExecutionTimeLimit\":\"PT1H\",\"MultipleInstances\":2}"}
```

```json
{"schema_version":"evidence.v1","check_id":"installed-task-observation","command":"rtk proxy pwsh -NoProfile -Command '$t=Get-ScheduledTask -TaskPath \"\\Fleet\\\" -TaskName \"CI feeder watchdog\" -ErrorAction Stop; $t.Settings | Select-Object ExecutionTimeLimit,MultipleInstances; $t.Actions | Select-Object Execute,Arguments'","cwd":"P:/agentic-framework","scope":"read installed task without changes","phase":"targeted","exit_code":0,"result":"pass","tested_state":"live task read during review","output":"ExecutionTimeLimit PT3M; MultipleInstances IgnoreNew. This is an observation of pending deployment, not a passing one-hour runtime test."}
```

### Commands and Source Inspection

Executed `rtk read` on the requested workflow, template, schema, acceptance criteria, evidence.md, all three scoped inputs, example conf, the local feeder source, and the output-evidence policy. Also inspected historical `probe/probe.log`, `probe/early.ps1`, `probe/reg.ps1`, and `probe/t2/{observe.txt,observe.ps1,run.log,register-watchdog.ps1}`. None of the inspected probe scripts was executed. Historical t2 observations report one host over a seven-minute run and rejected repeat starts; their provenance remains the author's historical capture, not a fresh reviewer measurement.

Other commands actually executed:

- `rtk proxy git rev-parse --short HEAD` → 0, `2122029`.
- `rtk proxy git branch --show-current` → 0, `main`.
- `rtk proxy git status --short` → 0, requested scoped changes plus the explicitly excluded work.
- `rtk proxy git diff --no-ext-diff -- .agent/fleet` → 0, helper extraction, second read and time-limit/comment change only.
- `rtk proxy git diff --no-ext-diff -- .agent/fleet/feeder_watchdog.sh .agent/fleet/register-watchdog.ps1` → 0, same final diff.
- `rtk proxy python -c "import sys,pytest; print(sys.executable); print(pytest.__version__)"` → 0, Python 3.14 with pytest 9.1.1.
- `rtk proxy python -c "import os; from pathlib import Path; p=Path(os.environ['USERPROFILE'])/'.agent/fleet/feeder-watchdog.log'; lines=p.read_text(encoding='utf-8').splitlines(); print('\\n'.join(l for l in lines if l.startswith('2026-12-19') and 'restart task=' in l))"` → 0, six incident restarts described above. Read only; log was not changed.
- Python SHA-256/byte-comparison reads → 0; all three final inputs matched tested copies; review path did not yet exist before creation.
- `rtk read AGENTS.md` → 1, no root file; used the instructions supplied in the request.
- Bounded `rtk ls` / `rtk rg --files` enumerations of fleet, tests, and receipt folders; no secrets or transcript files read.

Verification command output was captured under the allowed `review-r1/` scratch folder, preserving `$LASTEXITCODE` immediately before reading each receipt and propagating it. Decisive results are pasted above so the conclusion does not depend on retaining scratch files.

## Verdict

`approved` — the implementation follows the requested small design and the independent probes found no material regression. Approval is for the implementation within the selected one-hour scheduler limit. It does not certify unlimited host lifetime, atomic restart ownership, successful process termination, a fresh GUI reproduction, or deployment of the new settings. The residual overlap and inferred window mechanism are disclosed rather than treated as proven guarantees.

**Follow-up**: no blocking correction. Any later registration or live runtime verification requires its own authorized step; none was performed in this review.
