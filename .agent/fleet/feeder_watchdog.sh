#!/usr/bin/env bash
# Fleet hub: restarts a CI feeder whose loop has died or hung. The task "\Fleet\CI feeder
# watchdog" runs this script every 5 minutes (register-watchdog.ps1 next to this script).
# A feeder is alive while its heartbeat is younger than its limit. The heartbeat is the newer
# mtime of feeder.beat and feeder.log in the feeder folder; the feeder writes one of them on
# every cycle. The watchdog leaves a deliberate stop alone: a feeder.stop file, a last log line
# "feeder_stop", or a disabled task. Otherwise, for a stale heartbeat, it kills the old feeder
# process tree (the pid of the last "feeder_start pid=N" log line, only when that process still
# runs the feeder script), ends the task if Task Scheduler still shows it running, and runs it.
# The feeders come from feeder-watchdog.conf next to this script (see
# feeder-watchdog.example.conf), one per line: task name|feeder folder|feeder script name|stale
# limit in seconds. A relative folder is taken from this script's folder.
# Usage: feeder_watchdog.sh      Environment: WATCHDOG_DRY_RUN=1 prints the actions and runs none;
# WATCHDOG_FEEDERS replaces the conf text and WATCHDOG_LOG the log path.
# Output: one line per feeder: ok | skip:<reason> | restart:<result>. Actions also go to the log.
set -u
export MSYS_NO_PATHCONV=1
HERE=$(cd "$(dirname "$0")" && pwd)
LOG=${WATCHDOG_LOG:-$HERE/feeder-watchdog.log}
DRY=${WATCHDOG_DRY_RUN:-0}
if [ -n "${WATCHDOG_FEEDERS:-}" ]; then
    FEEDERS=$WATCHDOG_FEEDERS
elif [ -r "$HERE/feeder-watchdog.conf" ]; then
    FEEDERS=$(grep -Ev '^[[:space:]]*(#|$)' "$HERE/feeder-watchdog.conf")
else
    echo "conf_missing $HERE/feeder-watchdog.conf"; exit 2
fi

log() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
mtime() { stat -c %Y "$1" 2>/dev/null || echo 0; }

# task_status <task>: print Ready, Running, Disabled, ... or "missing".
task_status() {
    local row
    row=$(schtasks /Query /TN "$1" /FO CSV /NH 2>/dev/null) || { echo missing; return; }
    row=${row##*,}; row=${row//\"/}; echo "${row//$'\r'/}"
}

# kill_old <folder> <script>: kill the process tree of the last logged feeder pid, if it is still
# a process that runs <script>. Prints what it did.
kill_old() {
    local pid winpid
    pid=$(grep -o 'feeder_start pid=[0-9]*' "$1/feeder.log" 2>/dev/null | tail -n 1)
    pid=${pid##*=}
    [ -n "$pid" ] && [ -r "/proc/$pid/cmdline" ] || { echo "no_live_pid"; return; }
    tr '\0' ' ' < "/proc/$pid/cmdline" | grep -qF "$2" || { echo "pid_${pid}_not_feeder"; return; }
    winpid=$(cat "/proc/$pid/winpid" 2>/dev/null)
    [ -n "$winpid" ] || { echo "pid_${pid}_no_winpid"; return; }
    if [ "$DRY" = 1 ]; then echo "would_kill_$winpid"; return; fi
    taskkill /F /T /PID "$winpid" > /dev/null 2>&1 && echo "killed_$winpid" || echo "kill_fail_$winpid"
}

# beat_age <folder>: print the age of the heartbeat in seconds.
beat_age() {
    local beat logged
    beat=$(mtime "$1/feeder.beat"); logged=$(mtime "$1/feeder.log")
    [ "$logged" -gt "$beat" ] && beat=$logged
    echo $(($(date +%s) - beat))
}

check() {
    local task=$1 dir=$2 script=$3 limit=$4 age status last killed result
    age=$(beat_age "$dir")
    if [ "$age" -le "$limit" ]; then echo "ok $task age=${age}s"; return; fi
    if [ -e "$dir/feeder.stop" ]; then echo "skip:stop_file $task"; return; fi
    last=$(tail -n 1 "$dir/feeder.log" 2>/dev/null)
    case "$last" in *" feeder_stop") echo "skip:logged_stop $task"; return ;; esac
    status=$(task_status "$task")
    case "$status" in
        missing) echo "skip:task_missing $task"; log "skip task_missing task=$task"; return ;;
        Disabled) echo "skip:task_disabled $task"; return ;;
    esac
    # The steps above can take minutes under load, and the feeder can be back by now.
    age=$(beat_age "$dir")
    if [ "$age" -le "$limit" ]; then echo "skip:fresh_again $task age=${age}s"; return; fi
    killed=$(kill_old "$dir" "$script")
    if [ "$DRY" = 1 ]; then
        result="dry_run status=$status"
    else
        [ "$status" = Running ] && schtasks /End /TN "$task" > /dev/null 2>&1
        if schtasks /Run /TN "$task" > /dev/null 2>&1; then result=started; else result=run_fail; fi
    fi
    log "restart task=$task age=${age}s status=$status $killed $result"
    echo "restart:$result $task age=${age}s status=$status $killed"
}

while IFS='|' read -r task dir script limit; do
    [ -n "$task" ] || continue
    case "$dir" in /* | ?:/*) ;; *) dir=$HERE/$dir ;; esac
    limit=${limit//$'\r'/}
    check "$task" "$dir" "$script" "$limit"
done <<< "$FEEDERS"
