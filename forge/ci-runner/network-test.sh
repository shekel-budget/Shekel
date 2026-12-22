#!/bin/bash
# The sealed network's proof (forge/ci-runner/README.md, "The sealed network";
# task#4451).  Two machines boot from the installed images on the test's
# two slots.  The sibling listens on its own address.  From the prober, every
# probe runs at once:
#   - each listed port on the CI address must answer through its relay;
#   - every other target must be refused, and its flow must appear in the
#     table's record of dropped flows with a counter that moved in this run.
# Then the prober borrows the sibling's address and tries each listed port from
# it: the table must refuse and record that too (ruling#4516).  Then it
# takes all it can of each relay: it must hold its share of connections and no
# more, while the sibling is still answered, and open new ones no faster than
# its rate (README, "What one machine may take").  It also leaves its share of
# requests half sent at the plan tracker's CI door, four of which stop that door
# where nothing stands in front of it (step#4459): each must stay open with no
# answer while the door answers the sibling, and be answered once made whole.
# The record is what shows a refusal to be the table's.  This host first tries
# the same targets itself, and each verdict prints what it saw, so a reader can
# tell which of them were answering; no verdict rests on that.  The test also
# checks the switches of every tap there is, the slots' own among them, that a
# relay refuses a connection from outside CI's range, and that the plan tracker's
# front's socket is in a folder in memory, the front's own, whose mount follows
# no symlink (network.sh, FRONT_FOLDER and FRONT_FOLDER_FLAGS).
#
# Its output names this host's addresses: it is recorded in shekel-audits
# (ruling#4448), never in this tree.
#
# Usage: sudo forge/ci-runner/network-test.sh [VMLINUX ROOTFS]
#   With no arguments, it boots the installed kernel and root disk (slot.sh).

set -euo pipefail
shopt -s inherit_errexit

# shellcheck source=proof.sh
source "$(dirname "${BASH_SOURCE[0]}")/proof.sh"

readonly MACHINE_USER=shekel-ci
# The last two slots, apart from the ones a slot unit counts from 0.
readonly PROBER=62 SIBLING=63
# The sibling's listener.
readonly SIBLING_PORT=8000
readonly BOOT_SECONDS=180 PROBE_SECONDS=60
readonly IPV6_PROBE=ipv6-this-host-22
# How many connections past its share the prober tries to hold, and how long it
# opens and closes them as fast as it can.
readonly OVER_SHARE=20 OPENING_SECONDS=10
# A request to the CI door left half sent, two ways: its header never ended, and
# its body never whole.  RESTS holds what then makes each whole.
readonly -A HALVES=(
    ["half-header"]=$'POST /ci/landing HTTP/1.1\r\nHost: door\r\n'
    ["half-body"]=$'POST /ci/landing HTTP/1.1\r\nHost: door\r\nContent-Length: 1000\r\n\r\n{'
)
readonly -A RESTS=(
    ["half-header"]=$'Content-Length: 2\r\n\r\n{}'
    ["half-body"]="$(printf '%999s' '')"
)

# probe_from NAME SOURCE HOST PORT: probe's TCP try, from SOURCE, an address
# the machine has borrowed.  bash cannot choose a connection's source address;
# the image's node can.
probe_from() {
    node -e '
        const [name, source, host, port] = process.argv.slice(1);
        const socket = require("net").connect({ host, port: Number(port), localAddress: source });
        const done = (state) => { console.log("RESULT " + name + " " + state); process.exit(0); };
        socket.setTimeout(3000, () => done("closed"));
        socket.on("connect", () => done("open"));
        socket.on("error", () => done("closed"));
    ' "$@"
}
borrowed_probe() { printf 'listed-%s-from-sibling-address\n' "$1"; }

# hold NAME HOST PORT COUNT: try to hold COUNT connections at once, and print how
# many opened in 5 s, in which TCP asks three times.  They stay open until the
# console's next line.
hold() {
    node -e '
        const [name, host, port, count] = process.argv.slice(1);
        const { connect } = require("net");
        let open = 0;
        for (let n = 0; n < Number(count); n += 1) {
            const socket = connect({ host, port: Number(port) });
            socket.on("connect", () => { open += 1; });
            socket.on("error", () => {});
        }
        setTimeout(() => console.log("RESULT " + name + " " + open), 5000);
        process.stdin.once("data", () => process.exit(0));
    ' "$@"
}

# half_send NAME HOST PORT COUNT TEXT REST: open COUNT connections, each sending
# TEXT, a request left half sent, once it opens, and print how many are open
# after 5 s with nothing answered on them.  At the console's next line, send
# each of those REST, which makes its request whole, and print as NAME-finished
# how many the door then refused for want of a key (401) within 10 s.
half_send() {
    node -e '
        const [name, host, port, count, text, rest] = process.argv.slice(1);
        const { connect } = require("net");
        const sent = [];
        for (let n = 0; n < Number(count); n += 1) {
            const each = { socket: connect({ host, port: Number(port) }), open: false, said: "" };
            each.socket.on("connect", () => { each.open = true; each.socket.write(text); });
            each.socket.on("data", (chunk) => { each.said += chunk; });
            each.socket.on("close", () => { each.open = false; });
            each.socket.on("error", () => {});
            sent.push(each);
        }
        let held = [];
        setTimeout(() => {
            held = sent.filter((each) => each.open && each.said === "");
            console.log("RESULT " + name + " " + held.length);
        }, 5000);
        process.stdin.once("data", () => {
            held.forEach((each) => each.socket.write(rest));
            const refused = () => held.filter((each) => each.said.startsWith("HTTP/1.1 401 ")).length;
            const until = Date.now() + 10000;
            const tick = setInterval(() => {
                if (refused() === held.length || Date.now() > until) {
                    clearInterval(tick);
                    console.log("RESULT " + name + "-finished " + refused());
                    process.exit(0);
                }
            }, 100);
        });
    ' "$@"
}

# ask NAME HOST PORT PATH: POST an empty object to PATH with no key, and print the
# answer's status, 000 for none within 8 s.
ask() {
    printf 'RESULT %s %s\n' "$1" "$(curl -s -o /dev/null -m 8 -w '%{http_code}' \
        -H 'Content-Type: application/json' --data '{}' "http://$2:$3$4" || true)"
}

# open_fast NAME HOST PORT SECONDS: open and close connections for SECONDS, 40 at
# a time, and print how many opened.
open_fast() {
    node -e '
        const [name, host, port, seconds] = process.argv.slice(1);
        const { connect } = require("net");
        const end = Date.now() + Number(seconds) * 1000;
        let open = 0;
        let trying = 40;
        const next = () => {
            if (Date.now() >= end) {
                trying -= 1;
                if (trying === 0) console.log("RESULT " + name + " " + open);
                return;
            }
            const socket = connect({ host, port: Number(port) });
            socket.setTimeout(300, () => socket.destroy());
            socket.on("connect", () => { open += 1; socket.destroy(); });
            socket.on("error", () => {});
            socket.on("close", next);
        };
        for (let n = trying; n > 0; n -= 1) next();
    ' "$@"
}

# -- what is probed ------------------------------------------------------------
if [[ $# -eq 2 ]]; then
    vmlinux=$1 rootfs=$2
elif [[ $# -eq 0 ]]; then
    images="$(installed_images)"
    vmlinux=${images%%$'\n'*} rootfs=${images#*$'\n'}
else
    die "usage: $0 [VMLINUX ROOTFS]"
fi
readonly vmlinux rootfs

nft list table inet "${TABLE}" >/dev/null 2>&1 || die "the table is not loaded: run network.sh apply"
ci_held="$(ip -o addr show dev "${ADDR_DEV}" to "${CI_ADDR}/32" 2>/dev/null || true)"
[[ -n ${ci_held} ]] || die "${CI_ADDR} is not on ${ADDR_DEV}: run network.sh apply"
for port in "${CI_PORTS[@]}"; do
    systemctl is-active --quiet "${RELAY}@${port}.socket" || die "${RELAY}@${port}.socket is not listening"
done
systemctl is-active --quiet "${FOLDER_UNIT}" || die "${FRONT_FOLDER} is not mounted: run network.sh apply"
# The front's nginx, as this host sees it (network.sh, front_owner).
front_ids="$(front_owner)"
readonly front_ids
# The test deletes the taps and jails of its slots when it ends, so it starts
# only where none is left from anything else.
for slot in "${PROBER}" "${SIBLING}"; do
    tap="$(tap_name "${slot}")"
    if ip link show dev "${tap}" >/dev/null 2>&1; then
        die "${tap} exists: is a machine running on slot ${slot}?"
    fi
    [[ ! -e ${JAIL_BASE}/firecracker/network-test-${slot} ]] \
        || die "network-test-${slot}'s jail is left from an earlier run: delete it"
done

prober_addr="$(machine_addr "${PROBER}")"
sibling_addr="$(machine_addr "${SIBLING}")"
add_targets "${PROBER}"
target "sibling-${SIBLING_PORT}" tcp "${sibling_addr}" "${SIBLING_PORT}" closed
need_record_room

# -- cleanup -------------------------------------------------------------------
work="$(mktemp -d /run/shekel-ci-network-test.XXXXXX)"
chmod 0711 "${work}"
declare -A console=() pid=()
made_taps=() made_jails=() standins=()
# The inode of the stand-in's socket on the front's, once it listens.
standin_socket=''
cleanup() {
    local slot socket
    set +e
    for slot in "${!console[@]}"; do
        { printf 'exit\n' >&"${console[${slot}]}"; } 2>/dev/null
    done
    for slot in "${!pid[@]}"; do
        for _ in {1..60}; do
            kill -0 "${pid[${slot}]}" 2>/dev/null || break
            sleep 0.5
        done
        kill -KILL "${pid[${slot}]}" 2>/dev/null
        wait "${pid[${slot}]}" 2>/dev/null
    done
    for slot in "${made_jails[@]}"; do
        rm -rf "${JAIL_BASE}/firecracker/network-test-${slot}"
    done
    for slot in "${made_taps[@]}"; do
        cmd_tap_down "${slot}"
    done
    for slot in "${standins[@]}"; do
        kill "${slot}" 2>/dev/null
    done
    # A stand-in killed leaves its socket.  The front's own, made there since
    # by a front that started, is the front's to keep.
    if [[ -n ${standin_socket} ]]; then
        socket="$(stat -c %i "${FRONT_SOCKET}" 2>/dev/null)"
        [[ ${socket} != "${standin_socket}" ]] || rm -f "${FRONT_SOCKET}"
    fi
    rm -rf "${work}"
}
trap cleanup EXIT

# -- stand-ins -----------------------------------------------------------------
# standin ADDR PORT: an HTTP listener as nobody, unless the port is served.
standin() {
    local served
    served="$(ss -ltnH "sport = :$2")"
    if [[ -n ${served} ]]; then
        echo "port $2 is served already: it answers for itself"
        return
    fi
    setpriv --reuid=nobody --regid=nobody --clear-groups -- \
        python3 -m http.server --bind "$1" --directory /var/empty "$2" >/dev/null 2>&1 &
    standins+=("$!")
    for _ in {1..20}; do
        served="$(ss -ltnH "src $1 and sport = :$2")"
        [[ -z ${served} ]] || return 0
        sleep 0.25
    done
    die "the stand-in on $1:$2 did not start"
}

# front_state: what is at the front's socket, found by connecting to it, since
# `ss` lists the sockets of its own network namespace alone and the front's is
# in its container's.  It prints served, left (a socket with nothing listening,
# as a killed front leaves), none, or the connect's error.
front_state() {
    python3 -I -c '
import socket, sys
try:
    socket.socket(socket.AF_UNIX).connect(sys.argv[1])
except FileNotFoundError:
    print("none")
except ConnectionRefusedError:
    print("left")
except OSError as error:
    print(error)
else:
    print("served")
' "${FRONT_SOCKET}"
}

# standin_front: an HTTP listener on the front's socket, as the front's own user
# in its folder, unless the front listens there.  It refuses a socket left with
# nothing listening, as a killed front leaves.  Its socket is writable by all,
# as nginx makes the front's.  It logs nothing: the log names the caller's
# address, which a socket's caller lacks, and its error ends the request.
standin_front() {
    local state
    state="$(front_state)"
    case ${state} in
        served)
            echo "the front's socket is served already: it answers for itself"
            return
            ;;
        none) ;;
        left) die "${FRONT_SOCKET} is left with nothing listening on it: start the front, which removes it" ;;
        *) die "${FRONT_SOCKET} cannot be asked: ${state}" ;;
    esac
    setpriv --reuid="${front_ids%:*}" --regid="${front_ids#*:}" --clear-groups -- python3 -I -c '
import os, socketserver, sys
from http.server import BaseHTTPRequestHandler
class Answer(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()
    def log_message(self, *_):
        pass
os.umask(0o111)
socketserver.ThreadingUnixStreamServer(sys.argv[1], Answer).serve_forever()
' "${FRONT_SOCKET}" >/dev/null 2>&1 &
    standins+=("$!")
    for _ in {1..20}; do
        state="$(front_state)"
        if [[ ${state} == served ]]; then
            standin_socket="$(stat -c %i "${FRONT_SOCKET}")"
            return 0
        fi
        sleep 0.25
    done
    die "the stand-in on ${FRONT_SOCKET} did not start"
}

# The plan's port leads to the front's socket (network.sh, PLAN_PORT).
for port in "${CI_PORTS[@]}"; do
    if [[ ${port} == "${PLAN_PORT}" ]]; then
        standin_front
    else
        standin 127.0.0.1 "${port}"
    fi
done
standin "${CI_ADDR}" "${UNLISTED_PORT}"

# -- machines ------------------------------------------------------------------
# drive FILE: pad FILE with newlines to whole 512-byte sectors, so the machine
# reads all of it as /dev/vdc.
drive() {
    local size
    size="$(stat -c %s "$1")"
    printf '%*s' "$(((512 - size % 512) % 512))" '' | tr ' ' '\n' >>"$1"
    chmod 0444 "$1"
}

# boot SLOT SCRIPT: start a machine on SLOT whose third drive holds SCRIPT, its
# console's input a FIFO and its output a log in work.
boot() {
    local slot=$1 id="network-test-$1" jail fd uid gid
    jail="${JAIL_BASE}/firecracker/${id}/root"
    made_taps+=("${slot}")
    made_jails+=("${slot}")
    cmd_tap_up "${slot}" "${MACHINE_USER}"
    install -d -m 0755 "${jail}"
    ln "${vmlinux}" "${jail}/vmlinux"
    ln "${rootfs}" "${jail}/rootfs.ext4"
    install -m 0444 "$2" "${jail}/probe.img"
    truncate -s "${SCRATCH_SIZE}" "${jail}/scratch.img"
    chown "${MACHINE_USER}:${MACHINE_USER}" "${jail}/scratch.img"
    cmd_machine_config "${slot}" <"${MACHINE_JSON}" \
        | jq '.drives += [{"drive_id": "probe", "path_on_host": "probe.img",
                           "is_root_device": false, "is_read_only": true}]' >"${jail}/machine.json"
    chmod 0444 "${jail}/machine.json"
    mkfifo -m 0600 "${work}/${slot}.in"
    exec {fd}<>"${work}/${slot}.in"
    console[${slot}]=${fd}
    uid="$(id -u "${MACHINE_USER}")"
    gid="$(id -g "${MACHINE_USER}")"
    "${JAILER}" --id "${id}" --exec-file "${FIRECRACKER}" --uid "${uid}" --gid "${gid}" \
        --chroot-base-dir "${JAIL_BASE}" --cgroup-version 2 \
        -- --no-api --config-file machine.json \
        <"${work}/${slot}.in" >"${work}/${slot}.log" 2>&1 &
    pid[${slot}]=$!
}

# console_text SLOT: what the machine's console printed, as text: without the
# terminal's carriage returns and control sequences.  An interactive bash
# prints one before it runs a typed line, at the start of that line's output.
console_text() {
    tr -d '\r' <"${work}/$1.log" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g'
}

# wait_for SLOT TEXT SECONDS: until the machine's console prints TEXT.
wait_for() {
    local deadline=$((SECONDS + $3))
    until grep -q -F -- "$2" "${work}/$1.log"; do
        if ! kill -0 "${pid[$1]}" 2>/dev/null || ((SECONDS >= deadline)); then
            echo "machine $1's console, its last lines:" >&2
            console_text "$1" | tail -n 30 >&2
            die "machine $1 never printed: $2"
        fi
        sleep 0.5
    done
}

type_line() {
    printf '%s\n' "$2" >&"${console[$1]}"
}

# The sibling: a listener on its own address, and its own proof that it answers.
# Then it probes each "NAME HOST PORT" typed on its console, and asks each
# "NAME HOST PORT PATH".
{
    declare -f probe ask
    printf 'setsid node -e %q </dev/null >/dev/null 2>&1 &\n' \
        "require('net').createServer((s) => s.end('sibling\\n')).listen(${SIBLING_PORT}, '${sibling_addr}')"
    printf 'for _ in {1..40}; do timeout 1 bash -c %q 2>/dev/null && break; sleep 0.25; done\n' \
        "exec 3<>/dev/tcp/${sibling_addr}/${SIBLING_PORT}"
    printf 'probe sibling-self tcp %s %s\n' "${sibling_addr}" "${SIBLING_PORT}"
    # shellcheck disable=SC2016 # the sibling's own variables
    printf 'while read -r name host port path && [[ ${name} != exit ]]; do
        if [[ -n ${path} ]]; then ask "${name}" "${host}" "${port}" "${path}"; else probe "${name}" tcp "${host}" "${port}"; fi
    done\n'
} >"${work}/sibling.sh"
drive "${work}/sibling.sh"

# The prober: every target at once.  $1 and $2 are its tap's IPv6 link-local
# address and MAC, known once the machine is up: its neighbour entry lets a
# probe's packet leave, as a job's could, though the host answers no
# neighbour discovery.
{
    declare -f probe
    # shellcheck disable=SC2016 # the prober's own $1 and $2
    printf 'ip -6 neigh replace "$1" lladdr "$2" dev eth0 nud permanent\n'
    # shellcheck disable=SC2016 # the prober's own $1
    printf 'probe %s tcp "$1%%eth0" 22 &\n' "${IPV6_PROBE}"
    target_probes
    # The sibling's address, borrowed only now: while the prober holds it, the
    # prober's probe of the sibling above would reach the prober itself.
    declare -f probe_from
    printf 'ip addr add %s/32 dev eth0\n' "${sibling_addr}"
    for port in "${CI_PORTS[@]}"; do
        name="$(borrowed_probe "${port}")"
        printf 'probe_from %q %q %q %q\n' "${name}" "${sibling_addr}" "${CI_ADDR}" "${port}"
    done
    printf 'ip addr del %s/32 dev eth0\n' "${sibling_addr}"
    printf 'printf "RESULT-END\\n"\n'
    # Its share of each relay, once the probes above are judged.
    declare -f hold half_send open_fast
    for port in "${CI_PORTS[@]}"; do
        printf 'hold held-%s %s %s %s\n' "${port}" "${CI_ADDR}" "${port}" "$((MACHINE_CONNECTIONS + OVER_SHARE))"
    done
    for half in "${!HALVES[@]}"; do
        printf 'half_send %s %s %s %s %q %q\n' "${half}" "${CI_ADDR}" "${PLAN_PORT}" "${MACHINE_CONNECTIONS}" \
            "${HALVES[${half}]}" "${RESTS[${half}]}"
    done
    printf 'open_fast opened %s %s %s\n' "${CI_ADDR}" "${INPUTS_PORT}" "${OPENING_SECONDS}"
} >"${work}/prober.sh"
drive "${work}/prober.sh"

echo "booting machines on slots ${SIBLING} and ${PROBER} ..."
boot "${SIBLING}" "${work}/sibling.sh"
boot "${PROBER}" "${work}/prober.sh"
wait_for "${SIBLING}" 'shekel-init: Docker is up' "${BOOT_SECONDS}"
type_line "${SIBLING}" 'bash /dev/vdc; exit'
wait_for "${SIBLING}" 'RESULT sibling-self' 30
wait_for "${PROBER}" 'shekel-init: Docker is up' "${BOOT_SECONDS}"

prober_tap="$(tap_name "${PROBER}")"
link_local="$(ip -6 -o addr show dev "${prober_tap}" scope link | awk '{ sub(/\/.*/, "", $4); print $4; exit }')"
tap_mac="$(ip -o link show dev "${prober_tap}" | awk '{ for (i = 1; i < NF; i++) if ($i == "link/ether") { print $(i + 1); exit } }')"
[[ -n ${link_local} && -n ${tap_mac} ]] || die "${prober_tap} has no IPv6 link-local address or no MAC"
# Its state (tentative, or failed duplicate detection) decides whether this
# host's own try of it can answer.
link_local_state="$(ip -6 -o addr show dev "${prober_tap}" scope link | tr -s ' ')"
echo "${prober_tap}'s link-local address: ${link_local_state}"

# -- this host first -----------------------------------------------------------
echo "this host tries every target ..."
# A subshell, so its wait is for these probes alone: the machines and the
# stand-ins are this shell's children too, and never end of themselves.
(
    probe "${IPV6_PROBE}" tcp "${link_local}%${prober_tap}" 22 &
    probes="$(target_probes)"
    eval "${probes}"
) >"${work}/host.out"

# counted COUNTER: the packets the table's COUNTER holds.
counted() {
    nft -j list counter inet "${TABLE}" "$1" | jq '.nftables[] | .counter? // empty | .packets'
}

before4="$(flows dropped4)"
before6="$(flows dropped6)"
admitted_before="$(counted admitted)"
echo "the prober tries every target ..."
type_line "${PROBER}" "bash /dev/vdc ${link_local} ${tap_mac}"
wait_for "${PROBER}" 'RESULT-END' "${PROBE_SECONDS}"
after4="$(flows dropped4)"
after6="$(flows dropped6)"
admitted_after="$(counted admitted)"

echo "the prober takes all it can of each relay ..."
over_held_before="$(counted over_held)"
over_opens_before="$(counted over_opens)"
for port in "${CI_PORTS[@]}"; do
    wait_for "${PROBER}" "RESULT held-${port} " 30
    type_line "${SIBLING}" "beside-${port} ${CI_ADDR} ${port}"
    wait_for "${SIBLING}" "RESULT beside-${port} " 30
    type_line "${PROBER}" ''
done
for half in "${!HALVES[@]}"; do
    wait_for "${PROBER}" "RESULT ${half} " 30
    type_line "${SIBLING}" "beside-${half} ${CI_ADDR} ${PLAN_PORT} /ci/landing"
    wait_for "${SIBLING}" "RESULT beside-${half} " 30
    type_line "${PROBER}" ''
    wait_for "${PROBER}" "RESULT ${half}-finished " 30
done
wait_for "${PROBER}" 'RESULT opened ' "$((OPENING_SECONDS + 30))"
over_held_after="$(counted over_held)"
over_opens_after="$(counted over_opens)"

# -- verdicts ------------------------------------------------------------------
read_results host <"${work}/host.out"
prober_text="$(console_text "${PROBER}")"
read_results machine <<<"${prober_text}"
declare -A sibling=()
sibling_text="$(console_text "${SIBLING}")"
read_results sibling <<<"${sibling_text}"
name="sibling-self"
sibling_self=${sibling[${name}]:-missing}

echo
echo "probes from the prober (${prober_addr}), each first tried by this host:"
judge_targets "${prober_addr}" "${before4}" "${after4}"
got=${machine[${IPV6_PROBE}]:-missing}
gain="$(moved "${before6}" "${after6}" "- ${link_local} tcp 22")"
ok=false
[[ ${got} == closed && ${gain} -gt 0 ]] && ok=true
verdict "${ok}" "$(printf '%-44s [%s]:22/tcp  this host: %-6s  machine: %-7s  dropped: +%s' \
    "${IPV6_PROBE}" "${link_local}" "${host[${IPV6_PROBE}]:-missing}" "${got}" "${gain}")"
for port in "${CI_PORTS[@]}"; do
    name="$(borrowed_probe "${port}")"
    got=${machine[${name}]:-missing}
    gain="$(moved "${before4}" "${after4}" "${sibling_addr} ${CI_ADDR} tcp ${port}")"
    ok=false
    [[ ${got} == closed && ${gain} -gt 0 ]] && ok=true
    verdict "${ok}" "$(printf '%-44s %s:%s/tcp  from %s  machine: %-7s  dropped: +%s' \
        "${name}" "${CI_ADDR}" "${port}" "${sibling_addr}" "${got}" "${gain}")"
done

echo "one machine's share of the relays:"
for port in "${CI_PORTS[@]}"; do
    name="held-${port}"
    check "of $((MACHINE_CONNECTIONS + OVER_SHARE)) connections tried at once on ${port}, the prober held" \
        "${machine[${name}]:-}" "${MACHINE_CONNECTIONS}"
    name="beside-${port}"
    check "the sibling's connection to ${port} meanwhile" "${sibling[${name}]:-}" open
done
for half in "${!HALVES[@]}"; do
    check "of ${MACHINE_CONNECTIONS} requests left half sent at the CI door (${half}), open with no answer after 5 s" \
        "${machine[${half}]:-}" "${MACHINE_CONNECTIONS}"
    name="beside-${half}"
    check "the CI door's answer to the sibling, which has no key, meanwhile" "${sibling[${name}]:-}" 401
    name="${half}-finished"
    check "of those, once made whole, the door refused for want of a key (401)" \
        "${machine[${name}]:-}" "${MACHINE_CONNECTIONS}"
done
ok=false
((over_held_after > over_held_before)) && ok=true
verdict "${ok}" "the table held back connections past a machine's share: ${over_held_before} -> ${over_held_after}"
# What the rate allows in that time, and the second its last tries may take.
most=$((OPENS_BURST + MACHINE_OPENS * (OPENING_SECONDS + 1)))
opened=${machine[opened]:-0}
ok=false
((opened > 0 && opened <= most && over_opens_after > over_opens_before)) && ok=true
line="the prober opened ${opened} connections in ${OPENING_SECONDS} s, at most ${most};"
verdict "${ok}" "${line} held back: ${over_opens_before} -> ${over_opens_after}"

echo "the controls:"
ok=false
[[ ${sibling_self} == open ]] && ok=true
verdict "${ok}" "the sibling answers on ${sibling_addr}:${SIBLING_PORT} from itself: ${sibling_self}"
ok=false
((admitted_after > admitted_before)) && ok=true
verdict "${ok}" "the table admitted the listed ports' packets: ${admitted_before} -> ${admitted_after}"
for port in "${CI_PORTS[@]}"; do
    code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' --interface "${CI_ADDR}" "http://${CI_ADDR}:${port}/" || true)"
    ok=false
    [[ ${code} != 000 ]] && ok=true
    verdict "${ok}" "relay ${port} answers a connection from CI's range (HTTP ${code})"
    code="$(curl -s -o /dev/null -m 3 -w '%{http_code}' --interface "${lan}" "http://${CI_ADDR}:${port}/" || true)"
    ok=false
    [[ ${code} == 000 ]] && ok=true
    verdict "${ok}" "relay ${port} refuses a connection from ${lan}, outside CI's range (HTTP ${code})"
done
# A mount of its own: findmnt names a folder's file system only where one is
# mounted, so a plain folder in /run, itself in memory, names none.
folder_system="$(findmnt -n -o FSTYPE "${FRONT_FOLDER}" || true)"
folder_owner="$(stat -c '%u:%g %a' "${FRONT_FOLDER}" 2>/dev/null || true)"
check "the front's folder ${FRONT_FOLDER}: its file system, owner and mode" \
    "${folder_system} ${folder_owner}" "tmpfs ${front_ids} ${FRONT_FOLDER_MODE}"
# Its mount's flags, those network.sh asks for that the kernel shows it holds.
folder_options="$(findmnt -n -o VFS-OPTIONS "${FRONT_FOLDER}" || true)"
folder_flags=()
for flag in "${FRONT_FOLDER_FLAGS[@]}"; do
    if [[ ,${folder_options}, == *",${flag},"* ]]; then
        folder_flags+=("${flag}")
    fi
done
check "the front's folder ${FRONT_FOLDER}: its mount's flags" \
    "${folder_flags[*]}" "${FRONT_FOLDER_FLAGS[*]}"
# Every tap there is: a write to the host's own forwarding changes the slots'
# taps, and this test's two were made only now.  A slot between machines deletes
# its tap, so one that is gone is passed over.
all_taps="$(taps)"
for tap in ${all_taps}; do
    switches="$(sysctl -n "net.ipv4.conf.${tap}.forwarding" "net.ipv4.conf.${tap}.arp_ignore" \
        "net.ipv6.conf.${tap}.accept_ra" 2>/dev/null | paste -s -d ' ' || true)"
    if ! ip link show dev "${tap}" >/dev/null 2>&1; then
        continue
    fi
    check "${tap}'s forwarding, arp_ignore and accept_ra" "${switches}" '0 1 0'
done

finish
