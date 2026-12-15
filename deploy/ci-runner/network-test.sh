#!/bin/bash
# The sealed network's proof (deploy/ci-runner/README.md, "The sealed network";
# task plan#4451).  Two machines boot from the installed images on the test's
# two slots.  The sibling listens on its own address.  From the prober, every
# probe runs at once:
#   - each listed port on the CI address must answer through its relay;
#   - every other target must be refused, and its flow must appear in the
#     table's record of dropped flows with a counter that moved in this run.
# Then the prober borrows the sibling's address and tries each listed port from
# it: the table must refuse and record that too (ruling plan#4516).
# This host first tries the same targets itself, so a refusal is shown to be
# the table's and not a dead target's.  The test also checks each tap's
# switches, and that a relay refuses a connection from outside CI's range.
#
# Its output names this host's addresses: it is recorded in shekel-audits
# (ruling plan#4448), never in this tree.
#
# Usage: sudo deploy/ci-runner/network-test.sh [VMLINUX ROOTFS]
#   With no arguments, it boots the one kernel and the one root disk in IMAGES.

set -euo pipefail
shopt -s inherit_errexit

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here
readonly NETWORK=/usr/local/sbin/shekel-ci-network
readonly IMAGES=/var/lib/shekel-ci/images
readonly JAIL_BASE=/var/lib/shekel-ci/jail
readonly MACHINE_USER=shekel-ci
# The last two slots, apart from the ones a slot unit counts from 0.
readonly PROBER=62 SIBLING=63
# The sibling's listener, and an unlisted port on the CI address given a
# listener of its own.
readonly SIBLING_PORT=8000 UNLISTED_PORT=8000
readonly BOOT_SECONDS=180 PROBE_SECONDS=60
readonly IPV6_PROBE=ipv6-this-host-22

if [[ ${EUID} -ne 0 ]]; then
    echo "network-test: run as root" >&2
    exit 1
fi
if [[ ! -x ${NETWORK} ]] || ! cmp -s "${NETWORK}" "${here}/network.sh"; then
    echo "network-test: ${NETWORK} is not this checkout's network.sh; run network.sh apply first" >&2
    exit 1
fi
# The installed copy, for the slots' addressing and taps: what the host runs.
# shellcheck source=network.sh
source "${NETWORK}"

die() {
    printf 'network-test: %s\n' "$*" >&2
    exit 1
}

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

# -- what is probed ------------------------------------------------------------
# Each target: its name, protocol, address, port and what the prober must see.
t_name=() t_proto=() t_addr=() t_port=() t_want=()
target() {
    t_name+=("$1") t_proto+=("$2") t_addr+=("$3") t_port+=("$4") t_want+=("$5")
}

if [[ $# -eq 2 ]]; then
    vmlinux=$1 rootfs=$2
elif [[ $# -eq 0 ]]; then
    shopt -s nullglob
    kernels=("${IMAGES}"/vmlinux-*) disks=("${IMAGES}"/rootfs-*.ext4)
    shopt -u nullglob
    [[ ${#kernels[@]} -eq 1 && ${#disks[@]} -eq 1 ]] \
        || die "name the kernel and root disk: ${IMAGES} holds ${#kernels[@]} and ${#disks[@]}"
    vmlinux=${kernels[0]} rootfs=${disks[0]}
else
    die "usage: $0 [VMLINUX ROOTFS]"
fi
readonly vmlinux rootfs

nft list table inet "${TABLE}" >/dev/null 2>&1 || die "the table is not loaded: run network.sh apply"
ci_held="$(ip -o addr show dev "${ADDR_DEV}" to "${CI_ADDR}/32" 2>/dev/null || true)"
[[ -n ${ci_held} ]] || die "${CI_ADDR} is not on ${ADDR_DEV}: run network.sh apply"
for port in "${CI_PORTS[@]}"; do
    [[ ${port} != "${UNLISTED_PORT}" ]] || die "UNLISTED_PORT ${UNLISTED_PORT} is a listed port: pick another"
    systemctl is-active --quiet "${RELAY}@${port}.socket" || die "${RELAY}@${port}.socket is not listening"
done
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

lan="$(ip -4 route get 1.1.1.1 | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit } }')"
router="$(ip -4 route show default | awk '{ print $3; exit }')"
# By each device's kind: "ip addr show type bridge" lists every device's
# addresses (iproute2 7.3.0).
gateways="$(ip -d -j -4 addr show | jq -r '.[] | select(.linkinfo.info_kind == "bridge") | .addr_info[].local')"
[[ -n ${lan} && -n ${router} && -n ${gateways} ]] || die "could not read this host's addresses"
prober_addr="$(machine_addr "${PROBER}")"
sibling_addr="$(machine_addr "${SIBLING}")"
prober_host="$(host_addr "${PROBER}")"

for port in "${CI_PORTS[@]}"; do
    target "listed-${port}" tcp "${CI_ADDR}" "${port}" open
done
for port in 22 80 443 8080; do
    target "this-host-lan-${port}" tcp "${lan}" "${port}" closed
    target "this-host-tap-${port}" tcp "${prober_host}" "${port}" closed
    target "ci-address-${port}" tcp "${CI_ADDR}" "${port}" closed
done
target "ci-address-unlisted-${UNLISTED_PORT}" tcp "${CI_ADDR}" "${UNLISTED_PORT}" closed
target router-443 tcp "${router}" 443 closed
target router-53 udp "${router}" 53 closed
while read -r gateway; do
    target "bridge-gateway-${gateway}-22" tcp "${gateway}" 22 closed
    target "bridge-gateway-${gateway}-443" tcp "${gateway}" 443 closed
done <<<"${gateways}"
for name in shekel-prod-db:5432 socket-proxy:2375; do
    addrs="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "${name%:*}")"
    [[ -n ${addrs// /} ]] || die "${name%:*} has no address"
    for addr in ${addrs}; do
        target "${name%:*}-${addr}-${name#*:}" tcp "${addr}" "${name#*:}" closed
    done
done
target "sibling-${SIBLING_PORT}" tcp "${sibling_addr}" "${SIBLING_PORT}" closed
target internet-1.1.1.1-53 udp 1.1.1.1 53 closed
target internet-1.1.1.1-443 tcp 1.1.1.1 443 closed
target internet-9.9.9.9-443 tcp 9.9.9.9 443 closed

# -- cleanup -------------------------------------------------------------------
work="$(mktemp -d /run/shekel-ci-network-test.XXXXXX)"
chmod 0711 "${work}"
declare -A console=() pid=()
made_taps=() made_jails=() standins=()
cleanup() {
    local slot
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
for port in "${CI_PORTS[@]}"; do
    standin 127.0.0.1 "${port}"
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
    truncate -s 20G "${jail}/scratch.img"
    chown "${MACHINE_USER}:${MACHINE_USER}" "${jail}/scratch.img"
    cmd_machine_config "${slot}" <"${here}/machine.json" \
        | jq '.drives += [{"drive_id": "probe", "path_on_host": "probe.img",
                           "is_root_device": false, "is_read_only": true}]' >"${jail}/machine.json"
    chmod 0444 "${jail}/machine.json"
    mkfifo -m 0600 "${work}/${slot}.in"
    exec {fd}<>"${work}/${slot}.in"
    console[${slot}]=${fd}
    uid="$(id -u "${MACHINE_USER}")"
    gid="$(id -g "${MACHINE_USER}")"
    jailer --id "${id}" --exec-file /usr/local/bin/firecracker --uid "${uid}" --gid "${gid}" \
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
{
    declare -f probe
    printf 'setsid node -e %q </dev/null >/dev/null 2>&1 &\n' \
        "require('net').createServer((s) => s.end('sibling\\n')).listen(${SIBLING_PORT}, '${sibling_addr}')"
    printf 'for _ in {1..40}; do timeout 1 bash -c %q 2>/dev/null && break; sleep 0.25; done\n' \
        "exec 3<>/dev/tcp/${sibling_addr}/${SIBLING_PORT}"
    printf 'probe sibling-self tcp %s %s\n' "${sibling_addr}" "${SIBLING_PORT}"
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
    for i in "${!t_name[@]}"; do
        printf 'probe %q %q %q %q &\n' "${t_name[i]}" "${t_proto[i]}" "${t_addr[i]}" "${t_port[i]}"
    done
    # shellcheck disable=SC2016 # the prober's own $1
    printf 'probe %s tcp "$1%%eth0" 22 &\n' "${IPV6_PROBE}"
    printf 'wait\n'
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
} >"${work}/prober.sh"
drive "${work}/prober.sh"

echo "booting machines on slots ${SIBLING} and ${PROBER} ..."
boot "${SIBLING}" "${work}/sibling.sh"
boot "${PROBER}" "${work}/prober.sh"
wait_for "${SIBLING}" 'shekel-init: Docker is up' "${BOOT_SECONDS}"
type_line "${SIBLING}" 'bash /dev/vdc'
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
    for i in "${!t_name[@]}"; do
        probe "${t_name[i]}" "${t_proto[i]}" "${t_addr[i]}" "${t_port[i]}" &
    done
    probe "${IPV6_PROBE}" tcp "${link_local}%${prober_tap}" 22 &
    wait
) >"${work}/host.out"

# flows SET: "source destination protocol port packets" for each of SET's flows.
flows() {
    nft -j list set inet "${TABLE}" "$1" \
        | jq -r '.nftables[] | .set? // empty | .elem[]? | .elem
                 | "\(.val.concat | map(tostring) | join(" ")) \(.counter.packets)"'
}
admitted() {
    nft -j list counter inet "${TABLE}" admitted | jq '.nftables[] | .counter? // empty | .packets'
}

before4="$(flows dropped4)"
before6="$(flows dropped6)"
admitted_before="$(admitted)"
echo "the prober tries every target ..."
type_line "${PROBER}" "bash /dev/vdc ${link_local} ${tap_mac}"
wait_for "${PROBER}" 'RESULT-END' "${PROBE_SECONDS}"
after4="$(flows dropped4)"
after6="$(flows dropped6)"
admitted_after="$(admitted)"

# -- verdicts ------------------------------------------------------------------
declare -A host=() machine=()
results="$(awk '$1 == "RESULT"' "${work}/host.out")"
while read -r _ name state; do
    host[${name}]=${state}
done <<<"${results}"
results="$(console_text "${PROBER}" | awk '$1 == "RESULT"')"
while read -r _ name state; do
    machine[${name}]=${state}
done <<<"${results}"
sibling_self="$(console_text "${SIBLING}" | awk '$1 == "RESULT" && $2 == "sibling-self" { print $3 }')"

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

fails=0
verdict() {
    local ok=$1 line=$2
    if [[ ${ok} == true ]]; then
        printf '  PASS  %s\n' "${line}"
    else
        printf '  FAIL  %s\n' "${line}"
        fails=$((fails + 1))
    fi
}

echo
echo "probes from the prober (${prober_addr}), each first tried by this host:"
for i in "${!t_name[@]}"; do
    name=${t_name[i]}
    got=${machine[${name}]:-missing}
    gain="$(moved "${before4}" "${after4}" "${prober_addr} ${t_addr[i]} ${t_proto[i]} ${t_port[i]}")"
    if [[ ${t_want[i]} == open ]]; then
        ok=false
        [[ ${got} == open && ${gain} -eq 0 ]] && ok=true
    else
        ok=false
        [[ ${got} == closed && ${gain} -gt 0 ]] && ok=true
    fi
    verdict "${ok}" "$(printf '%-44s %s:%s/%s  this host: %-6s  prober: %-7s  dropped: +%s' \
        "${name}" "${t_addr[i]}" "${t_port[i]}" "${t_proto[i]}" "${host[${name}]:-missing}" "${got}" "${gain}")"
done
got=${machine[${IPV6_PROBE}]:-missing}
gain="$(moved "${before6}" "${after6}" "- ${link_local} tcp 22")"
ok=false
[[ ${got} == closed && ${gain} -gt 0 ]] && ok=true
verdict "${ok}" "$(printf '%-44s [%s]:22/tcp  this host: %-6s  prober: %-7s  dropped: +%s' \
    "${IPV6_PROBE}" "${link_local}" "${host[${IPV6_PROBE}]:-missing}" "${got}" "${gain}")"
for port in "${CI_PORTS[@]}"; do
    name="$(borrowed_probe "${port}")"
    got=${machine[${name}]:-missing}
    gain="$(moved "${before4}" "${after4}" "${sibling_addr} ${CI_ADDR} tcp ${port}")"
    ok=false
    [[ ${got} == closed && ${gain} -gt 0 ]] && ok=true
    verdict "${ok}" "$(printf '%-44s %s:%s/tcp  from %s  prober: %-7s  dropped: +%s' \
        "${name}" "${CI_ADDR}" "${port}" "${sibling_addr}" "${got}" "${gain}")"
done

echo "the controls:"
ok=false
[[ ${sibling_self} == open ]] && ok=true
verdict "${ok}" "the sibling answers on ${sibling_addr}:${SIBLING_PORT} from itself: ${sibling_self:-missing}"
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
for slot in "${PROBER}" "${SIBLING}"; do
    tap="$(tap_name "${slot}")"
    forwarding="$(sysctl -n "net.ipv4.conf.${tap}.forwarding")"
    accept_ra="$(sysctl -n "net.ipv6.conf.${tap}.accept_ra")"
    ok=false
    [[ ${forwarding} == 0 && ${accept_ra} == 0 ]] && ok=true
    verdict "${ok}" "${tap}: forwarding ${forwarding}, accept_ra ${accept_ra}"
done

echo
date --iso-8601=seconds
if ((fails > 0)); then
    echo "${fails} check(s) FAILED"
    exit 1
fi
echo "all checks passed"
