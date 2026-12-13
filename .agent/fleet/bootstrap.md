# Fleet member setup

You are the setup agent on the orchestrator machine, and you are adding a machine to the fleet. You run the
setup as a script from the orchestrator machine, over a local connection to the new machine. Follow this file
in order. A line that starts `STOP FOR HUMAN` is a stop: tell the human what the step needs, and wait until
they say it is done.

Your one input is the pairing line that the hub printed on the orchestrator machine:

```text
fleet-pairing url=<hub url> pin=<64 hex> fleet_py=<64 hex> bootstrap_md=<64 hex>
```

Rules for the whole setup:

- You must never read `member.json`. It holds the member's key, and only the fleet tool opens it.
- No secret, cookie, key or login goes into a message, a report, a chat or the hub. Each sign-in is issued
  on the orchestrator machine, on the human's browser approval, and stored on the member in a file only the
  member's user can read. This holds for the owner's own account on the owner's own machines only.
- Never print, read or parse a stored sign-in file, and never run a sign-in command yourself.
- The connection details and the sign-in script stay on the orchestrator machine. No host, address or
  credential goes into a tracked file.
- Put no GitHub credential and no signing key on the member. Only the orchestrator machine reaches GitHub.
- Open no port on the member. A member only makes outgoing connections.

## Windows

On the member, `$FleetHome` is `$HOME\.agent\fleet`, for the user the member runs as.

1. Carry `.agent/fleet/setup-member.ps1` to the member and run it there. It installs what is missing for
   the current user, puts the Claude folder (`$HOME\.local\bin`) on the User Path when the installer left
   it off, sets Codex's credentials store line, tests a full-access Codex write the way a Codex job runs,
   and writes `setup-report.json`. Codex runs with full access only: setup chooses and tests no sandbox.
   Run it a second time: the second report must have an empty `changed`. Install
   Python 3.11 or later and git too, if either is missing. Start your report with what was installed. Each
   write test needs that CLI's sign-in, so on a new machine setup reports `claude_no_write` or
   `codex_no_write` until step 6 is done. Run it again after step 6.

2. On the member, fetch both files and check each hash against the pairing line. `-k` is safe here,
   because the hash does the verifying and neither file holds a secret. If a hash differs, delete the file
   and stop.

   ```powershell
   New-Item -ItemType Directory -Force $FleetHome | Out-Null
   curl.exe -k -sS -o "$FleetHome\fleet.py" "<url>/bootstrap/fleet.py"
   curl.exe -k -sS -o "$FleetHome\bootstrap.md" "<url>/bootstrap/bootstrap.md"
   (Get-FileHash "$FleetHome\fleet.py" -Algorithm SHA256).Hash.ToLower()
   (Get-FileHash "$FleetHome\bootstrap.md" -Algorithm SHA256).Hash.ToLower()
   ```

3. **STOP FOR HUMAN: firewall-rule.** Only on the first machine, if the rule `Fleet hub 8770` is absent on
   the orchestrator machine. The human accepts the UAC prompt for the script that creates it, with the local
   subnet as the remote address:

   ```powershell
   New-NetFirewallRule -DisplayName 'Fleet hub 8770' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8770 -RemoteAddress <local subnet> -Profile Private
   ```

   The USB kit's receiver on the orchestrator machine uses a separate rule, `Fleet USB receive 8771` (TCP 8771, Private profile). The kit's README, [usb/README.md](usb/README.md), gives its line. This step does not make it, and `Fleet hub 8770` does not cover it.

4. On the member, pair it with the pin from the pairing line and a name for the machine. This writes
   `member.json` without printing the key, and prints a code.

   ```powershell
   python "$FleetHome\fleet.py" pair --hub <url> --pin <pin> --name <name>
   ```

5. **STOP FOR HUMAN: run-approve.** On the orchestrator machine, in a real terminal, the human runs:

   ```powershell
   python .agent/fleet/fleet.py approve <name> <code>
   ```

6. **STOP FOR HUMAN: browser-approval.** For each agent CLI the member will run, the human runs the
   sign-in script on the orchestrator machine and approves the sign-in in the browser there. The script
   stores the sign-in on the member. Claude gets a long-lived token, and Codex gets a new login for each
   machine. A machine that takes only `ping` and `run` tasks needs neither yet, and the human may skip this.

7. Run `python "$FleetHome\fleet.py" check` on the member, and add its report to yours. If the member will
   work on a project, follow the Project part below.

8. **Handshake.** Start `python "$FleetHome\fleet.py" member` on the member and leave it running. The
   orchestrator machine sends `ping`. Then finish your report: what you installed, each version, and what
   still needs a human.

## Windows CI slots

The kit in `.agent/fleet/win-ci/` puts one GitHub Actions runner slot on a Windows member. The
hub feeds each slot one just-in-time runner configuration at a time.

1. On the member, as an administrator, run `setup-ci-slot.ps1 -Role <a-z> -Root <folder>
   -RunnerZip <runner zip>`. The script refuses a machine that is not ready (for example
   `longpaths_off` or `sac_on`) and prints `setup_ok <role>` when the slot task is registered.
2. On the hub, copy `members.example.conf` to `members.conf` in the hub folder and add one
   `member=<role> <ssh alias>` line for each member. Mark at most one member `e2e`.
3. Run `win_jit_feeder.sh check-conf` (`conf_ok members=<n>`), then run
   `win_jit_feeder.sh loop` as a scheduled task on the hub.
4. Before maintenance on a member, run `win-ci-jit.ps1 drain <owner>` on it. Run
   `win-ci-jit.ps1 resume <owner>` after the maintenance.

A pull request never runs on a self-hosted slot. Route a job to the pool only with the guard
`${{ github.event_name != 'pull_request' && vars.<POOL_VAR> || '<hosted label>' }}`, and only in
a workflow whose triggers hold no `pull_request_target`, `workflow_run` or `issue_comment`: under
those events `github.event_name` is not `pull_request`, so the guard selects the pool.

## Linux

In this part and the macOS part, `<login>` is the user the member runs as, `<home>` is the full path of its
fleet folder (for example the user's `.agent/fleet`, written out in full), and `<python>` is the full path of
Python 3.11 or later. Step 1 of the Windows part is for Windows only: install Python, git and curl with the
system's package manager if any is missing.

1. Do steps 2, 4 and 5 of the Windows part as `<login>`, in a POSIX shell. First set `URL` and `PIN` to the
   url and pin values of the pairing line, and `NAME` to the machine's name. Check each hash that
   `sha256sum` prints against the pairing line.

   ```sh
   mkdir -p <home>
   curl -k -sS -o <home>/fleet.py "$URL/bootstrap/fleet.py"
   curl -k -sS -o <home>/bootstrap.md "$URL/bootstrap/bootstrap.md"
   sha256sum <home>/fleet.py <home>/bootstrap.md
   FLEET_HOME=<home> <python> <home>/fleet.py pair --hub "$URL" --pin "$PIN" --name "$NAME"
   ```

2. Write the service file as root. systemd reads no shell profile, so each path is a full path. If a tool
   the member needs is in a folder off the default path, such as the user's `.local/bin`, add an
   `Environment=PATH=` line that lists that folder first.

   ```sh
   sudo tee /etc/systemd/system/fleet-member.service > /dev/null <<'UNIT'
   [Unit]
   Description=Fleet member
   After=network-online.target
   Wants=network-online.target

   [Service]
   User=<login>
   Environment=FLEET_HOME=<home>
   ExecStart=<python> <home>/fleet.py member
   Restart=on-failure
   RestartSec=10

   [Install]
   WantedBy=multi-user.target
   UNIT
   ```

3. Load the file, and start the member now and at each boot. The member logs to the journal
   (`journalctl -u fleet-member`).

   ```sh
   sudo systemctl daemon-reload
   sudo systemctl enable --now fleet-member
   ```

   To stop it, run `sudo systemctl stop fleet-member`. To start it again, run
   `sudo systemctl start fleet-member`.

4. Do steps 6 and 7 of the Windows part, with `FLEET_HOME=<home> <python> <home>/fleet.py check`. The
   service is the member of step 8.

## macOS

`<login>`, `<home>` and `<python>` mean what they mean in the Linux part. Install Python 3.11 or later and
git if either is missing.

1. Do steps 2, 4 and 5 of the Windows part as `<login>`, with the commands of step 1 of the Linux part.
   Use `shasum -a 256` in place of `sha256sum`.

2. Write the job file as root. It must be owned by root:wheel, with mode 644. `KeepAlive` starts the member
   again after a failure. The `PATH` line holds the Homebrew folders; add any other folder a tool is in.

   ```sh
   sudo tee /Library/LaunchDaemons/fleet.member.plist > /dev/null <<'PLIST'
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0">
   <dict>
     <key>Label</key>
     <string>fleet.member</string>
     <key>UserName</key>
     <string><login></string>
     <key>ProgramArguments</key>
     <array>
       <string><python></string>
       <string><home>/fleet.py</string>
       <string>member</string>
     </array>
     <key>EnvironmentVariables</key>
     <dict>
       <key>FLEET_HOME</key>
       <string><home></string>
       <key>PATH</key>
       <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
     </dict>
     <key>KeepAlive</key>
     <dict>
       <key>SuccessfulExit</key>
       <false/>
     </dict>
     <key>RunAtLoad</key>
     <true/>
   </dict>
   </plist>
   PLIST
   sudo chown root:wheel /Library/LaunchDaemons/fleet.member.plist
   sudo chmod 644 /Library/LaunchDaemons/fleet.member.plist
   ```

3. Load the job. It starts the member now and at each boot.

   ```sh
   sudo launchctl bootstrap system /Library/LaunchDaemons/fleet.member.plist
   ```

   To restart it, run `sudo launchctl kickstart -k system/fleet.member`. To stop it, run
   `sudo launchctl bootout system/fleet.member`, and load it again to start it.

4. Do steps 6 and 7 of the Windows part, with `FLEET_HOME=<home> <python> <home>/fleet.py check`. The
   job is the member of step 8.

## Project part

The project's manifest is `<project>/.agent/fleet.json`, published to the hub from the orchestrator machine.

1. Run `python "$FleetHome\fleet.py" check --project <project>` on the member. It exits `6` and lists under
   `missing` each tool the project requires that the member lacks.
2. Install what it lists, for the current user where you can, then run it again until it exits `0`.
3. Restart the member, so that its report shows the new tools.

## Update

1. Stop the member. On Linux, run `sudo systemctl stop fleet-member`. On macOS, skip this step: step 3
   restarts the job.
2. Take the new pairing line from the hub, which prints it each time it starts. Fetch `fleet.py` again as
   in step 2 of the Windows part (step 1 of the Linux and macOS parts) and check its hash. If it differs, delete the file and stop.
3. Start the member again. On Linux, run `sudo systemctl start fleet-member`. On macOS, run
   `sudo launchctl kickstart -k system/fleet.member`.

## Hub

The hub runs on the orchestrator machine, on Windows, under two scheduled tasks in the `\Fleet\` folder.
`\Fleet\Fleet hub` starts the hub every 5 minutes, whether you are logged on or not; a second copy refuses
to start while one runs, so the task only restarts a hub that stopped. `\Fleet\Fleet hub check` runs
`fleet.py hub-check` every 5 minutes while you are logged on. It probes the hub and tells you when the hub
is down at two checks in a row, or when `hub.db` has not changed for 15 minutes.

1. Start the hub by hand once, so that it makes its certificate and its `hub.json`.
2. Run `python "$FleetHome\fleet.py" hub-task show` and read the two task definitions that it prints.
3. Run `python "$FleetHome\fleet.py" hub-task install`. It registers both tasks for the current user.
4. Run `python "$FleetHome\fleet.py" hub-task check`. It prints `task_ok` when both tasks match, or one
   `task_drift:<task>:<field>` line for each difference. If it reports drift, run step 3 again.

Read the hub's record in the `hub` folder of the fleet home:

- `hub.log` has one `hub_start` line for each start and one `hub_stop reason=<reason>` line for each stop.
  A start line with `prev=unclean` tells you that the hub before it stopped without its stop line: the
  process was killed, or the machine lost power. One old copy is kept as `hub.log.1`.
- `hub-check.log` has one line for each check: `hub_up`, `hub_down`, `hub_alert`, `hub_recovered` or
  `hub_db_stale`.

To go back to a hub that you start by hand, run `Disable-ScheduledTask -TaskPath '\Fleet\' -TaskName 'Fleet hub'`
and `Disable-ScheduledTask -TaskPath '\Fleet\' -TaskName 'Fleet hub check'`, then start the hub with
`python "$FleetHome\fleet.py" hub`.
