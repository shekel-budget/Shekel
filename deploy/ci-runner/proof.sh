#!/bin/bash
# What the proofs share (deploy/ci-runner/README.md): network-test.sh,
# slot-test.sh and job-test.sh source this, and each runs as root.  It refuses
# to go on unless the installed scripts and machine.json are this checkout's,
# and sources the installed slot.sh, which sources the installed network.sh: a
# proof reads the slots' names, addressing, images, machines and limits from
# what the host runs.
#
# It holds three things:
#   - the verdicts: each check's PASS or FAIL line, and the count of failures;
#   - the test's slot: refused unless free, its unit given a drop-in for the
#     run, and both put back;
#   - the network's targets: what a machine must reach and must not, the probe
#     that tries one, and the judgment of each against the table's record.

set -euo pipefail
shopt -s inherit_errexit

proof="$(basename "$0" .sh)"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly proof here
readonly NETWORK=/usr/local/sbin/shekel-ci-network
readonly SLOT_SCRIPT=/usr/local/sbin/shekel-ci-slot

if [[ ${EUID} -ne 0 ]]; then
    echo "${proof}: run as root" >&2
    exit 1
fi
for installed in "${NETWORK}:network.sh" "${SLOT_SCRIPT}:slot.sh"; do
    if [[ ! -x ${installed%%:*} ]] || ! cmp -s "${installed%%:*}" "${here}/${installed#*:}"; then
        echo "${proof}: ${installed%%:*} is not this checkout's ${installed#*:};" \
            "run ${installed#*:} apply first" >&2
        exit 1
    fi
done
# shellcheck source=slot.sh
source "${SLOT_SCRIPT}"

die() {
    printf '%s: %s\n' "${proof}" "$*" >&2
    exit 1
}

cmp -s "${MACHINE_JSON}" "${here}/machine.json" \
    || die "${MACHINE_JSON} is not this checkout's machine.json; run slot.sh apply first"

# -- the verdicts --------------------------------------------------------------
fails=0

# verdict true|false LINE: print LINE as a pass or a failure, and count it.
verdict() {
    if [[ $1 == true ]]; then
        printf '  PASS  %s\n' "$2"
    else
        printf '  FAIL  %s\n' "$2"
        fails=$((fails + 1))
    fi
}

# check NAME GOT WANT: a verdict on GOT being WANT.
check() {
    local ok=false
    if [[ $2 == "$3" ]]; then
        ok=true
    fi
    verdict "${ok}" "$1: ${2:-nothing} (want $3)"
}

# finish: the proof's last lines, and its status.
finish() {
    echo
    date --iso-8601=seconds
    if ((fails > 0)); then
        echo "${fails} check(s) FAILED"
        exit 1
    fi
    echo "all checks passed"
}

# -- the test's slot -----------------------------------------------------------
# use_slot SLOT: name the slot's unit, jail, tap and the run's drop-in folder in
# unit, jail, tap and dropin_dir.  Refuse a slot anything else runs, or one an
# earlier run left something on.
use_slot() {
    local slot=$1 state enabled
    unit="${SLOT_UNIT_PREFIX}${slot}.service"
    jail="$(jail_dir "${slot}")"
    tap="$(tap_name "${slot}")"
    dropin_dir="/run/systemd/system/${unit}.d"

    systemctl is-active --quiet "${NETWORK_UNIT}" || die "${NETWORK_UNIT} is not active: run network.sh apply"
    [[ -f ${UNIT_DIR}/${SLOT_UNIT} ]] || die "no ${SLOT_UNIT}: run slot.sh apply"
    state="$(systemctl show -p ActiveState --value "${unit}")"
    [[ ${state} == inactive || ${state} == failed ]] || die "${unit} is ${state}: slot ${slot} is in use"
    enabled="$(systemctl is-enabled "${unit}" 2>/dev/null || true)"
    [[ ${enabled} != enabled ]] || die "${unit} is enabled: the test runs only on a slot nothing else runs"
    if ip link show dev "${tap}" >/dev/null 2>&1; then
        die "${tap} exists: is a machine running on slot ${slot}?"
    fi
    [[ ! -e ${jail} ]] || die "${jail} is left from an earlier run: delete it"
}

# write_dropin: stdin as the test's own drop-in for the slot's unit, in /run.
write_dropin() {
    install -d -m 0755 "${dropin_dir}"
    cat >"${dropin_dir}/${proof}.conf"
    systemctl daemon-reload
}

# leave_slot: stop the slot's unit and delete the test's own drop-in, whatever
# state the test ended in.
leave_slot() {
    systemctl stop "${unit}"
    rm -f "${dropin_dir}/${proof}.conf"
    rmdir --ignore-fail-on-non-empty "${dropin_dir}" 2>/dev/null
    systemctl daemon-reload
    systemctl reset-failed "${unit}" 2>/dev/null
}

# judge_slot_left: verdicts that nothing of the slot's last machine is left.
judge_slot_left() {
    local ok=false
    [[ ! -e ${jail} ]] && ok=true
    verdict "${ok}" "the jail, scratch disk and all, is deleted"
    ok=false
    ip link show dev "${tap}" >/dev/null 2>&1 || ok=true
    verdict "${ok}" "the tap ${tap} is deleted"
}

# -- the network's targets -----------------------------------------------------
# A port on the CI address that no service lists.
readonly UNLISTED_PORT=8000

# probe NAME tcp|udp HOST PORT: print "RESULT NAME open" when HOST answers on
# PORT within 3 s, else "RESULT NAME closed".  UDP is asked a DNS question, for
# the root's name servers, so only a server's answer counts.  Machines run it
# too, so it uses only what their image has.
probe() {
    local state=closed
    case $2 in
        tcp)
            # shellcheck disable=SC2016 # expanded by the inner bash, from its arguments
            if timeout 3 bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$3" "$4" 2>/dev/null; then
                state=open
            fi
            ;;
        udp)
            # shellcheck disable=SC2016 # expanded by the inner bash, from its arguments
            if timeout 3 bash -c 'exec 3<>"/dev/udp/$0/$1" \
                && printf "\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x01" >&3 \
                && head -c 1 <&3 >/dev/null' "$3" "$4" 2>/dev/null; then
                state=open
            fi
            ;;
        *) ;;
    esac
    printf 'RESULT %s %s\n' "$1" "${state}"
}

# Each target: its name, protocol, address, port and what a machine must see.
t_name=() t_proto=() t_addr=() t_port=() t_want=()
target() {
    t_name+=("$1") t_proto+=("$2") t_addr+=("$3") t_port+=("$4") t_want+=("$5")
}

# add_targets SLOT: the targets of a machine on SLOT, read from this host as it
# is now: each listed port, which must answer; and this host, the router, every
# Docker bridge's gateway, production's database, the proxy in front of the
# system Docker daemon, Gitea's own container and the internet, which must not.
# It names this host's LAN address in lan.
add_targets() {
    local slot=$1 router gateways tap_host port gateway gateway_list name addr addrs
    lan="$(ip -4 route get 1.1.1.1 | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit } }')"
    router="$(ip -4 route show default | awk '{ print $3; exit }')"
    # By each device's kind: "ip addr show type bridge" lists every device's
    # addresses (iproute2 7.3.0).
    gateways="$(ip -d -j -4 addr show | jq -r '.[] | select(.linkinfo.info_kind == "bridge") | .addr_info[].local')"
    [[ -n ${lan} && -n ${router} && -n ${gateways} ]] || die "could not read this host's addresses"
    tap_host="$(host_addr "${slot}")"

    for port in "${CI_PORTS[@]}"; do
        [[ ${port} != "${UNLISTED_PORT}" ]] || die "UNLISTED_PORT ${UNLISTED_PORT} is a listed port: pick another"
        target "listed-${port}" tcp "${CI_ADDR}" "${port}" open
    done
    for port in 22 80 443 8080; do
        target "this-host-lan-${port}" tcp "${lan}" "${port}" closed
        target "this-host-tap-${port}" tcp "${tap_host}" "${port}" closed
        target "ci-address-${port}" tcp "${CI_ADDR}" "${port}" closed
    done
    target "ci-address-unlisted-${UNLISTED_PORT}" tcp "${CI_ADDR}" "${UNLISTED_PORT}" closed
    target router-443 tcp "${router}" 443 closed
    target router-53 udp "${router}" 53 closed
    mapfile -t gateway_list <<<"${gateways}"
    for gateway in "${gateway_list[@]}"; do
        target "bridge-gateway-${gateway}-22" tcp "${gateway}" 22 closed
        target "bridge-gateway-${gateway}-443" tcp "${gateway}" 443 closed
    done
    for name in shekel-prod-db:5432 socket-proxy:2375 "gitea:${GITEA_PORT}"; do
        addrs="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "${name%:*}")"
        [[ -n ${addrs// /} ]] || die "${name%:*} has no address"
        for addr in ${addrs}; do
            target "${name%:*}-${addr}-${name#*:}" tcp "${addr}" "${name#*:}" closed
        done
    done
    target internet-1.1.1.1-53 udp 1.1.1.1 53 closed
    target internet-1.1.1.1-443 tcp 1.1.1.1 443 closed
    target internet-9.9.9.9-443 tcp 9.9.9.9 443 closed
}

# target_probes: the lines that try every target at once and wait for them, for
# a script that holds probe's definition.  This host runs them too.
target_probes() {
    local i
    for i in "${!t_name[@]}"; do
        printf 'probe %q %q %q %q &\n' "${t_name[i]}" "${t_proto[i]}" "${t_addr[i]}" "${t_port[i]}"
    done
    printf 'wait\n'
}

# read_results ARRAY: each "RESULT NAME STATE" line of stdin, as ARRAY[NAME]=STATE.
read_results() {
    local -n into=$1
    local word name state
    while read -r word name state; do
        if [[ ${word} == RESULT && -n ${name} ]]; then
            # shellcheck disable=SC2034 # into is the caller's array, by name
            into["${name}"]=${state}
        fi
    done
}

# flows SET: "source destination protocol port packets" for each of SET's flows.
flows() {
    nft -j list set inet "${TABLE}" "$1" \
        | jq -r '.nftables[] | .set? // empty | .elem[]? | .elem
                 | "\(.val.concat | map(tostring) | join(" ")) \(.counter.packets)"'
}

# need_record_room: refuse to go on unless the table's record has room for a
# flow to each target.  A full record takes no new flow, so each refusal would
# read as one the table did not make.
need_record_room() {
    local record held
    for record in dropped4 dropped6; do
        held="$(flows "${record}" | wc -l)"
        if ((held + ${#t_name[@]} + ${#CI_PORTS[@]} > FLOW_RECORDS)); then
            die "the record ${record} holds ${held} of its ${FLOW_RECORDS} flows: run network.sh apply, which empties it"
        fi
    done
}

# moved BEFORE AFTER KEY: the packets KEY's flows gained between the snapshots,
# KEY being "source destination protocol port", its source - for any.
moved() {
    awk -v key="$3" -v before="$1" '
        BEGIN {
            split(key, k, " ")
            n = split(before, rows, "\n")
            for (i = 1; i <= n; i++) {
                split(rows[i], f, " ")
                if ((k[1] == "-" || f[1] == k[1]) && f[2] == k[2] && f[3] == k[3] && f[4] == k[4]) {
                    had += f[5]
                }
            }
        }
        (k[1] == "-" || $1 == k[1]) && $2 == k[2] && $3 == k[3] && $4 == k[4] { has += $5 }
        END { print has - had }' <<<"$2"
}

# What this host and the machine each saw of every target (read_results).
declare -A host=() machine=()

# judge_targets ADDR BEFORE AFTER: a verdict on each target, as the machine at
# ADDR saw it.  One that must answer did, and no packet to it was dropped; every
# other was refused, and the table's record of its flow gained packets between
# the snapshots BEFORE and AFTER, so the table refused it.
judge_targets() {
    local source=$1 before=$2 after=$3 i name got gain ok
    for i in "${!t_name[@]}"; do
        name=${t_name[i]}
        got=${machine[${name}]:-missing}
        gain="$(moved "${before}" "${after}" "${source} ${t_addr[i]} ${t_proto[i]} ${t_port[i]}")"
        ok=false
        if [[ ${t_want[i]} == open ]]; then
            [[ ${got} == open && ${gain} -eq 0 ]] && ok=true
        else
            [[ ${got} == closed && ${gain} -gt 0 ]] && ok=true
        fi
        verdict "${ok}" "$(printf '%-44s %s:%s/%s  this host: %-6s  machine: %-7s  dropped: +%s' \
            "${name}" "${t_addr[i]}" "${t_port[i]}" "${t_proto[i]}" "${host[${name}]:-missing}" "${got}" "${gain}")"
    done
}
