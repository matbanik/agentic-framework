#!/bin/bash
# win_jit_feeder.sh - the hub feeder of the Windows CI fleet: one just-in-time runner per member slot.
# Usage: win_jit_feeder.sh [loop [seconds] | once | check-conf]    (no argument: loop 20)
# It reads members.conf next to this script (see members.example.conf) at each cycle, asks each
# member "status" over ssh, deletes the runner registrations that a member reports gone and the
# stale offline ones of its role, and on "need" registers one runner and sends its configuration
# to "put <name>" on ssh stdin. The configuration passes from gh to ssh through a pipe only: it is
# never logged, never in argv and never in a file here. feeder.log gets the cycle line and the
# member state changes. A feeder.stop file next to this script stops the loop.
# Exit codes: 0 done, 2 bad usage or a bad members.conf (conf_bad:<reason>).
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
CONF=$HERE/members.conf
LOG=$HERE/feeder.log
STOP=$HERE/feeder.stop
SSH_TIMEOUT=${WINCI_SSH_TIMEOUT:-10}
CALL_TIMEOUT=90
JQ_LIST='.runners[] | [(.id|tostring), .name, .status, (.busy|tostring)] | @tsv'

declare -A LAST_STATE=()
CYCLE_LINE=

# utc <format>: set UTC_TEXT to the current UTC time (a bash builtin, no fork).
utc() { TZ=UTC0 printf -v UTC_TEXT "%($1)T" -1; }

log() {
    utc '%Y-%m-%dT%H:%M:%SZ'
    printf '%s %s\n' "$UTC_TEXT" "$*" >> "$LOG"
}

# last_line <text>: set LAST_LINE to the last line of the text that is not blank (CR removed).
last_line() {
    local l
    LAST_LINE=
    while IFS= read -r l; do
        l=${l%$'\r'}
        [ -n "${l//[[:space:]]/}" ] && LAST_LINE=$l
    done <<< "$1"
}

# state <key> <text>: log the text when it differs from the last text for the key.
state() {
    if [ "${LAST_STATE[$1]:-}" != "$2" ]; then
        LAST_STATE[$1]=$2
        log "$2"
    fi
}

# conf_load: read members.conf. On a fault it sets CONF_ERR and returns 1.
conf_load() {
    REPO=; POOL=; ROOT=; E2E_LOCK=; E2E_ROLE=; ROLES=(); ALIASES=(); CONF_ERR=
    local n=0 e2e_count=0 line key val role alias flag extra r
    if [ ! -f "$CONF" ]; then CONF_ERR=no_conf; return 1; fi
    while IFS= read -r line || [ -n "$line" ]; do
        n=$((n + 1))
        line=${line%$'\r'}
        case "$line" in '' | '#'*) continue ;; esac
        case "$line" in *=*) ;; *) CONF_ERR=line:$n; return 1 ;; esac
        key=${line%%=*}
        val=${line#*=}
        case "$key" in
            repo) REPO=$val ;;
            pool) POOL=$val ;;
            root) ROOT=$val ;;
            e2e_lock) E2E_LOCK=$val ;;
            member)
                role=; alias=; flag=; extra=
                read -r role alias flag extra <<< "$val"
                if [ -z "$alias" ] || [ -n "$extra" ]; then CONF_ERR=line:$n; return 1; fi
                case "$flag" in '' | e2e) ;; *) CONF_ERR=line:$n; return 1 ;; esac
                if ! [[ $alias =~ ^[A-Za-z0-9._-]+$ ]]; then CONF_ERR=line:$n; return 1; fi
                if ! [[ $role =~ ^[a-z]$ ]]; then CONF_ERR=role:$role; return 1; fi
                for r in "${ROLES[@]}"; do
                    if [ "$r" = "$role" ]; then CONF_ERR=dup_role:$role; return 1; fi
                done
                ROLES+=("$role")
                ALIASES+=("$alias")
                if [ "$flag" = e2e ]; then e2e_count=$((e2e_count + 1)); E2E_ROLE=$role; fi
                ;;
            *) CONF_ERR=line:$n; return 1 ;;
        esac
    done < "$CONF"
    local re_repo='^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'
    local re_pool='^[a-z0-9][a-z0-9-]{0,30}$'
    local re_root='^[A-Za-z]:\\[-A-Za-z0-9_.\]+$'
    if ! [[ $REPO =~ $re_repo ]]; then CONF_ERR=repo; return 1; fi
    if ! [[ $POOL =~ $re_pool ]]; then CONF_ERR=pool; return 1; fi
    if ! [[ $ROOT =~ $re_root ]]; then CONF_ERR=root; return 1; fi
    if [ "${#ROLES[@]}" -eq 0 ]; then CONF_ERR=no_member; return 1; fi
    if [ "$e2e_count" -gt 1 ]; then CONF_ERR=two_e2e; return 1; fi
    if [ -n "$E2E_ROLE" ] && [ -z "$E2E_LOCK" ]; then CONF_ERR=e2e_lock_missing; return 1; fi
    JIT="powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $ROOT"'\bin\win-ci-jit.ps1'
    return 0
}

# member_call <alias> <verb...>: run the member helper; stdin passes through. The member's
# OpenSSH default shell (Windows PowerShell -c) also reads stdin, so a helper started as a plain
# command can miss the end of a large configuration and hang; "put" therefore takes its stdin
# from the shell's $input pipe. The other verbs read no stdin.
member_call() {
    local alias=$1 cmd
    shift
    cmd="$JIT $*"
    if [ "$1" = put ]; then cmd="\$input | $cmd"; fi
    timeout "$CALL_TIMEOUT" ssh -o BatchMode=yes -o ConnectTimeout="$SSH_TIMEOUT" "$alias" "$cmd" 2> /dev/null
}

# runner_list: print "<id> TAB <name> TAB <status> TAB <busy>" lines of the repository's runners.
runner_list() {
    local out
    out=$(gh api --paginate "repos/$REPO/actions/runners?per_page=100" --jq "$JQ_LIST" 2> /dev/null) || return 1
    printf '%s\n' "$out" | tr -d '\r'
}

runner_delete() {
    gh api -X DELETE "repos/$REPO/actions/runners/$1" > /dev/null 2>&1
}

# delete_by_name <name>: delete the registration that has this name, if one exists.
delete_by_name() {
    local id name rest
    while IFS=$'\t' read -r id name rest; do
        if [ "$name" = "$1" ] && [ -n "$id" ]; then runner_delete "$id"; fi
    done <<< "$(runner_list)"
}

# feed <role> <alias>: register one runner and put its configuration on the member.
feed() {
    local role=$1 alias=$2 name body res tok
    utc '%Y%m%d%H%M%S'
    name="$POOL-$role-s1-$UTC_TEXT"
    body=$(printf '{"name":"%s","runner_group_id":1,"labels":["self-hosted","Windows","X64","%s","%s-%s"],"work_folder":"_work"}' \
        "$name" "$POOL" "$POOL" "$role")
    res=$(printf '%s' "$body" \
        | gh api -X POST "repos/$REPO/actions/runners/generate-jitconfig" --input - --jq .encoded_jit_config 2> /dev/null \
        | member_call "$alias" put "$name")
    last_line "$res"
    tok=$LAST_LINE
    if [ "$tok" = put_ok ]; then
        return 0
    fi
    log "feed_fail $role ${tok:-no_answer}"
    delete_by_name "$name"
    return 1
}

cycle() {
    if ! conf_load; then
        state conf "conf_bad:$CONF_ERR"
        CYCLE_LINE="conf_bad:$CONF_ERR"
        return 1
    fi
    state conf conf_ok
    local list list_ok=1 fed=0 i role alias out rc need pending current id name status busy g found l
    local -a gone ack keep
    if ! list=$(runner_list); then list_ok=0; fi
    if [ "$list_ok" = 1 ]; then state gh gh_ok; else state gh gh_list_fail; fi
    for i in "${!ROLES[@]}"; do
        role=${ROLES[$i]}
        alias=${ALIASES[$i]}
        if [ "$role" = "$E2E_ROLE" ] && [ -e "$E2E_LOCK" ]; then
            state "m_$role" "skip_e2e_lock $role"
            continue
        fi
        out=$(member_call "$alias" status < /dev/null)
        rc=$?
        if [ "$rc" -eq 255 ] || [ "$rc" -eq 124 ]; then
            state "m_$role" "unreachable:$role"
            continue
        fi
        last_line "$out"
        if [ "$LAST_LINE" != status_ok ]; then
            state "m_$role" "status_bad:$role"
            continue
        fi
        need=; pending=; current=; gone=()
        while IFS= read -r l; do
            l=${l%$'\r'}
            case "$l" in
                need=*) [ -n "$need" ] || need=${l#need=} ;;
                pending=*) [ -n "$pending" ] || pending=${l#pending=} ;;
                current=*) [ -n "$current" ] || current=${l#current=} ;;
                gone=*) gone+=("${l#gone=}") ;;
            esac
        done <<< "$out"
        state "m_$role" "member $role $need"
        if [ "$list_ok" = 1 ]; then
            # The gone names: delete each one that is not online or busy; ack it once it is deleted
            # or absent from the list.
            ack=()
            for g in "${gone[@]}"; do
                found=0
                keep=()
                while IFS=$'\t' read -r id name status busy; do
                    [ "$name" = "$g" ] || continue
                    found=1
                    if [ "$busy" != true ] && [ "$status" != online ]; then
                        runner_delete "$id" && ack+=("$g")
                    fi
                done <<< "$list"
                if [ "$found" = 0 ]; then ack+=("$g"); fi
            done
            if [ "${#ack[@]}" -gt 0 ]; then
                member_call "$alias" gone-ack "$(IFS=,; printf '%s' "${ack[*]}")" < /dev/null > /dev/null
            fi
            # The stale names: offline, not busy, of this pool and role, and not pending, current or gone.
            while IFS=$'\t' read -r id name status busy; do
                case "$name" in "$POOL-$role-"*) ;; *) continue ;; esac
                [ "$status" = offline ] && [ "$busy" != true ] || continue
                [ "$name" != "$pending" ] && [ "$name" != "$current" ] || continue
                for g in "${gone[@]}"; do [ "$name" = "$g" ] && continue 2; done
                runner_delete "$id"
            done <<< "$list"
        fi
        if [ "$need" = need ] && feed "$role" "$alias" < /dev/null; then
            fed=$((fed + 1))
        fi
    done
    CYCLE_LINE="cycle members=${#ROLES[@]} fed=$fed"
    log "$CYCLE_LINE"
    return 0
}

usage() {
    echo "feeder_usage: win_jit_feeder.sh [loop [seconds] | once | check-conf]"
    exit 2
}

mode=${1:-loop}
case "$mode" in
    check-conf)
        [ $# -le 1 ] || usage
        if conf_load; then echo "conf_ok members=${#ROLES[@]}"; exit 0; fi
        echo "conf_bad:$CONF_ERR"
        exit 2
        ;;
    once)
        [ $# -le 1 ] || usage
        if ! conf_load; then echo "conf_bad:$CONF_ERR"; exit 2; fi
        cycle
        echo "$CYCLE_LINE"
        exit 0
        ;;
    loop)
        [ $# -le 2 ] || usage
        sec=${2:-20}
        [[ $sec =~ ^[0-9]+(\.[0-9]+)?$ ]] || usage
        if ! conf_load; then echo "conf_bad:$CONF_ERR"; exit 2; fi
        if [ -e "$STOP" ]; then rm -f "$STOP"; log stale_stop_removed; fi
        log "feeder_start pid=$$"
        while :; do
            if [ -e "$STOP" ]; then
                rm -f "$STOP"
                log feeder_stop
                exit 0
            fi
            cycle
            sleep "$sec"
        done
        ;;
    *) usage ;;
esac
