#!/bin/bash
# CI's sealed network (forge/ci-runner/README.md, "The sealed network";
# ruling#4457, ruling#4479, ruling#4480, ruling#4481, ruling#4516,
# ruling#5357).
#
# A job machine reaches one address on this host, CI_ADDR, and on it only the
# ports in CI_PORTS.  Each listed port is a relay: a systemd socket on CI_ADDR
# that accepts only CI's range, whose service hands each connection to the same
# port on 127.0.0.1, where the service itself is published, or for PLAN_PORT to
# the plan tracker's front's socket, FRONT_SOCKET.  So a machine's packets are
# only ever delivered to this host, never forwarded, and each machine's tap is
# locked four ways:
#
#   - our table, `inet shekel_ci`, drops every IP packet from a tap, IPv6
#     included, but those to the listed ports on CI_ADDR.  It admits a listed
#     port's packet only from an address whose route leads back out the tap it
#     came in by, so a machine cannot send as another (ruling plan#4516).  It
#     runs at prerouting `raw - 50`, ahead of every other chain on the hook:
#     Docker's raw-table drops at `raw`, and its port publishing at `dstnat`,
#     which would otherwise carry a machine's packet to a container.  It records
#     each dropped TCP and UDP flow, by sender, destination and port, with a
#     counter of its own (`sudo nft list set inet shekel_ci dropped4`), for a
#     day, up to FLOW_RECORDS of them.  It also bounds what one machine takes of
#     the relays: the connections it holds, and how fast it opens them.
#   - the tap's IPv4 forwarding is off, so the kernel routes nothing a machine
#     sends anywhere but to this host.  For a port Docker publishes on every
#     host address, firewalld and Docker's own forwarding rules both pass a
#     packet Docker has rewritten, so this switch is the lock there beside our
#     table.  A write that turns the host's IPv4 forwarding off and on again
#     turns it back on for every tap; network-test.sh checks every tap.
#   - firewalld's `shekel-ci` zone, target DROP, admits only the listed ports.
#   - the tap takes no IPv6 router advertisement, so a machine cannot give this
#     host a route.
#
# ARP is not IP, so the table never sees it: the tap answers it for its own
# address alone, so a machine cannot ask which other addresses this host holds.
#
# NetworkManager leaves every shekel-ci device alone.  Slot N's tap is
# shekel-ci-N, holding 10.250.0.(4N+1)/30, and its machine is 10.250.0.(4N+2),
# routed through its tap's host end.  Nothing here names an address of this
# host or the LAN (ruling plan#4447).
#
# Firecracker bounds each machine's network rate, as machine-config tells it.
#
# Usage, as root but for show and machine-config:
#   network.sh apply              install or update all of it, and load it; run
#                                 again, it repairs what a failed run left
#   network.sh remove             take all of it away; refused while a tap exists
#   network.sh show               print the table apply loads; changes nothing
#   network.sh up | down          the boot unit's: load or unload the table and
#                                 the CI address
#   network.sh tap-up SLOT USER   make slot SLOT's tap, for USER's Firecracker
#   network.sh tap-down SLOT      delete slot SLOT's tap
#   network.sh machine-config SLOT
#                                 machine.json on stdin, printed with SLOT's
#                                 network device and address

set -euo pipefail
shopt -s inherit_errexit

# CI's own range (README, "CI's address range"), and the one host address in it
# that machines reach.
readonly CI_RANGE=10.250.0.0/16
readonly CI_ADDR=10.250.255.1
# Gitea's port (forge/gitea/): the slots register each machine's runner there
# (slot.sh).
readonly GITEA_PORT=3000
# The port of the server of CI's inputs (forge/ci-inputs/): every download a
# machine makes goes through it, as its proxy.  machine-config names it to the
# machine (init.sh).
readonly INPUTS_PORT=3128
# The port of the plan tracker's CI door: the tracker's own nginx in front of
# it, the front, which passes the door's paths alone (ruling#4981).
# machine-config names the door to the machine, which tells its jobs (init.sh;
# ruling#4982).  Its relay hands each connection to the front's socket,
# FRONT_SOCKET, never to 127.0.0.1: the front's network has no way out, and
# Docker publishes no port on such a network (ruling#5357).  The socket's path
# is the contract with the tracker, whose front listens there
# (shekel-tracker.git, hooks/services.py, FRONT_SOCKET).
readonly PLAN_PORT=3129
# The front's socket, and the folder it is in: a mount of its own, in memory, so
# a front broken into fills no disk.  The tracker's definition asks Docker never
# to make the folder, so a front with none does not start; this script mounts
# it, before the front's Docker starts.
readonly FRONT_FOLDER=/run/shekel-ci-front
readonly FRONT_SOCKET=${FRONT_FOLDER}/front.sock
# The folder's owner: the front's nginx, uid and gid FRONT_ID in its image.  The
# front runs on the rootless Docker of the tracker's account (ruling#5353), so on
# this host they are two of that account's subordinate ids (front_owner), which
# no other account uses.  It makes its socket there writable by all, the relay's
# DynamicUser among them.
readonly TRACKER=shekel-plan
readonly FRONT_ID=101
# What the folder holds at most: three files, and one page of data, the least
# that is a bound (size=0 is none, tmpfs(5)).  A socket holds no data.  The
# files are the folder itself, the socket, and a socket removed while its
# listener holds it, which keeps its file until it closes: a front that starts
# while network-test.sh's stand-in listens removes the stand-in's socket, then
# makes its own (measured 2026-12-21, kernel 7.3.10, in a user namespace;
# task#5317, the card's adversarial review).
readonly FRONT_FOLDER_FILES=3 FRONT_FOLDER_SIZE=4k
# Its mode, as stat prints it: any account may enter it, and the front alone
# makes a file in it.
readonly FRONT_FOLDER_MODE=755
# What the folder's mount refuses, none of which its socket needs: a program run
# from it, a device opened in it, and a symlink followed through it.  The front
# owns the folder, and the plan's relay connects to its socket on this host, so
# a front broken into that put a symlink in its place would lead CI's machines
# to any socket the relay's DynamicUser may write to, sshd's and D-Bus's among
# them; nosymfollow refuses that connect (measured 2026-12-21, kernel 7.3.10, in
# a user namespace; task#5317).
readonly FRONT_FOLDER_FLAGS=(nosuid nodev noexec nosymfollow)
# The ports a machine may reach on CI_ADDR, and nothing else (ruling#4481).
# Each is the port its service publishes on 127.0.0.1, but PLAN_PORT, which
# leads to FRONT_SOCKET.  A card that adds a service adds its port here, then
# runs apply and network-test.sh again.
readonly CI_PORTS=("${GITEA_PORT}" "${INPUTS_PORT}" "${PLAN_PORT}")
# The slots' /30s fill 10.250.0.0/24: 64 of them.
readonly SLOT_PREFIX=10.250.0
readonly SLOT_COUNT=64
# What one machine may take (README, "What one machine may take"; task
# plan#4721), so that none starves another or slows this host:
#   - its network rate each way, in bytes a second;
#   - the connections it holds at once on one listed port.  A relay passes on
#     every slot's, so no machine finds it full of another's;
#   - the connections it opens a second, on all ports, past a first OPENS_BURST.
#     This host tracks each for two minutes after it closes, in one table that
#     production's connections are in too.
# A connection over either count waits: its first packet is dropped, and TCP
# sends it again a second later.
readonly MACHINE_RATE=100000000
readonly MACHINE_CONNECTIONS=100
readonly MACHINE_OPENS=50
readonly OPENS_BURST=200
# The most dropped flows each record holds, so a machine cannot fill this
# host's memory.  A full record takes no new flow until one has been quiet for
# a day or apply loads the table again; a flow it lacks is dropped all the same.
readonly FLOW_RECORDS=16384

readonly TABLE=shekel_ci
readonly TAP_PREFIX=shekel-ci-
readonly ADDR_DEV=shekel-ci
readonly ZONE=shekel-ci
readonly RELAY=shekel-ci-relay
readonly NETWORK_UNIT=shekel-ci-network.service
readonly INSTALLED=/usr/local/sbin/shekel-ci-network
readonly UNIT_DIR=/etc/systemd/system
# The plan's relay's own part, in place of the template's 127.0.0.1.
readonly FRONT_RELAY=${UNIT_DIR}/${RELAY}@${PLAN_PORT}.service.d/front.conf
# A mount unit is named for its path.
FOLDER_UNIT="$(systemd-escape --path --suffix=mount "${FRONT_FOLDER}")"
readonly FOLDER_UNIT
readonly ZONE_FILE=/etc/firewalld/zones/${ZONE}.xml
readonly NM_FILE=/etc/NetworkManager/conf.d/shekel-ci.conf

die() {
    printf 'shekel-ci-network: %s\n' "$*" >&2
    exit 1
}

need_root() {
    [[ ${EUID} -eq 0 ]] || die "run as root"
}

# check_slot SLOT: refuse anything but a slot number.
check_slot() {
    if [[ ! $1 =~ ^(0|[1-9][0-9]*)$ ]] || (($1 >= SLOT_COUNT)); then
        die "slot must be 0-$((SLOT_COUNT - 1)): $1"
    fi
}

tap_name() { printf '%s%s\n' "${TAP_PREFIX}" "$1"; }
host_addr() { printf '%s.%s\n' "${SLOT_PREFIX}" "$(($1 * 4 + 1))"; }
machine_addr() { printf '%s.%s\n' "${SLOT_PREFIX}" "$(($1 * 4 + 2))"; }

# front_owner: who the front's nginx is on this host, UID:GID.  Rootless Docker
# maps a container's root to its own account, and the ids from 1 up to the
# account's subordinate ids in turn (read 2026-12-22 in a rootless Docker's
# uid_map and gid_map), so FRONT_ID is the first of them plus FRONT_ID - 1.
front_owner() {
    local uids gids uid gid
    uids="$(getsubids "${TRACKER}")" || die "the account ${TRACKER} has no subordinate uids: install the plan tracker first"
    gids="$(getsubids -g "${TRACKER}")" || die "the account ${TRACKER} has no subordinate gids: install the plan tracker first"
    # Each line is INDEX: ACCOUNT FIRST COUNT.
    read -r _ _ uid _ <<<"${uids}"
    read -r _ _ gid _ <<<"${gids}"
    printf '%s:%s\n' "$((uid + FRONT_ID - 1))" "$((gid + FRONT_ID - 1))"
}

# The slots' taps that exist now, one per line.
taps() {
    local names
    names="$(ip -o link show | awk -F ': ' '{ sub(/@.*/, "", $2); print $2 }')"
    grep -E "^${TAP_PREFIX}[0-9]+$" <<<"${names}" || true
}

render_table() {
    local ports
    printf -v ports '%s, ' "${CI_PORTS[@]}"
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
table inet ${TABLE}
delete table inet ${TABLE}
table inet ${TABLE} {
	comment "CI's job machines reach the listed ports on the CI address, and nothing else"

	set ci_ports {
		type inet_service
		elements = { ${ports%, } }
	}

	set dropped4 {
		type ipv4_addr . ipv4_addr . inet_proto . inet_service
		size ${FLOW_RECORDS}
		flags dynamic, timeout
		timeout 1d
		counter
	}

	set dropped6 {
		type ipv6_addr . ipv6_addr . inet_proto . inet_service
		size ${FLOW_RECORDS}
		flags dynamic, timeout
		timeout 1d
		counter
	}

	set held {
		type ifname . inet_service
		size $((SLOT_COUNT * ${#CI_PORTS[@]}))
		flags dynamic
	}

	set opening {
		type ifname
		size ${SLOT_COUNT}
		flags dynamic
	}

	counter admitted { comment "machine, from its own address -> a listed port on the CI address" }
	counter dropped { comment "machine -> anything else, or from another's address" }
	counter over_opens { comment "a new connection to a listed port, its machine opening them too fast" }
	counter over_held { comment "a new connection to a listed port, its machine holding its share of it" }

	chain prerouting {
		type filter hook prerouting priority raw - 50; policy accept;
		iifname "${TAP_PREFIX}*" jump from_machine
	}

	chain from_machine {
		ip daddr ${CI_ADDR} tcp dport @ci_ports fib saddr . iif oif exists counter name admitted accept
		meta l4proto { tcp, udp } update @dropped4 { ip saddr . ip daddr . meta l4proto . th dport }
		meta l4proto { tcp, udp } update @dropped6 { ip6 saddr . ip6 daddr . meta l4proto . th dport }
		counter name dropped drop
	}

	chain input {
		type filter hook input priority filter - 10; policy accept;
		iifname "${TAP_PREFIX}*" ct state new jump new_connection
	}

	chain new_connection {
		update @opening { iifname limit rate over ${MACHINE_OPENS}/second burst ${OPENS_BURST} packets } counter name over_opens drop
		add @held { iifname . tcp dport ct count over ${MACHINE_CONNECTIONS} } counter name over_held drop
	}
}
EOF
}

render_zone() {
    local port
    cat <<EOF
<?xml version="1.0" encoding="utf-8"?>
<!-- Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this. -->
<zone target="DROP">
  <short>Shekel CI</short>
  <description>CI's job machines' taps: the relays' ports on the CI address, and nothing else.</description>
  <interface name="${TAP_PREFIX}+"/>
EOF
    for port in "${CI_PORTS[@]}"; do
        printf '  <port port="%s" protocol="tcp"/>\n' "${port}"
    done
    printf '</zone>\n'
}

render_nm() {
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
# CI's taps and the CI address's device are the script's, never NetworkManager's.
[keyfile]
unmanaged-devices=interface-name:${ADDR_DEV}*
EOF
}

render_network_unit() {
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
[Unit]
Description=Shekel CI: the job machines' sealed network
Documentation=file://${INSTALLED}
After=firewalld.service docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=${INSTALLED} up
ExecReload=${INSTALLED} up
ExecStop=${INSTALLED} down

[Install]
WantedBy=multi-user.target
EOF
}

# A relay accepts only CI's range: a container or a LAN host reaches no service
# through it.
render_relay_socket() {
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
[Unit]
Description=Shekel CI: the relay on the CI address for port %i
Documentation=file://${INSTALLED}

[Socket]
ListenStream=${CI_ADDR}:%i
FreeBind=yes
IPAddressDeny=any
IPAddressAllow=${CI_RANGE}

[Install]
WantedBy=sockets.target
EOF
}

# relay_command TARGET: a relay's command, which hands each connection to
# TARGET, passing on a share for every slot there can be.
relay_command() {
    printf '/usr/lib/systemd/systemd-socket-proxyd --connections-max=%s %s\n' \
        "$((SLOT_COUNT * MACHINE_CONNECTIONS))" "$1"
}

render_relay_service() {
    local command
    command="$(relay_command '127.0.0.1:%i')"
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
[Unit]
Description=Shekel CI: relay port %i from the CI address to 127.0.0.1
Documentation=file://${INSTALLED}
Requires=${RELAY}@%i.socket
After=${RELAY}@%i.socket

[Service]
ExecStart=${command}
DynamicUser=yes
CapabilityBoundingSet=
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
SystemCallFilter=@system-service
MemoryDenyWriteExecute=yes
LockPersonality=yes
EOF
}

# The plan's relay hands its connections to the front's socket (PLAN_PORT).
render_front_relay() {
    local command
    command="$(relay_command "${FRONT_SOCKET}")"
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
[Unit]
Description=Shekel CI: relay port %i from the CI address to the plan tracker's front's socket

[Service]
ExecStart=
ExecStart=${command}
EOF
}

# render_folder_unit UID:GID: the front's socket's folder (FRONT_FOLDER), its
# owner's (front_owner).  It is mounted at every boot before the front's Docker
# starts: systemd orders a mount of this host's own before local-fs.target, and
# an account's own services, that Docker among them, after it.  That Docker reads
# /run as it starts, so it never sees a folder first made later.  The target only
# wants it, so a mount that fails stops the front alone, never the boot.  It
# holds a socket and nothing else (FRONT_FOLDER_FLAGS).
render_folder_unit() {
    local owner=$1 flags
    printf -v flags ',%s' "${FRONT_FOLDER_FLAGS[@]}"
    cat <<EOF
# Generated by ${INSTALLED} (forge/ci-runner/network.sh): edit the script, not this.
[Unit]
Description=Shekel CI: the folder of the plan tracker's front's socket, in memory
Documentation=file://${INSTALLED}

[Mount]
What=tmpfs
Where=${FRONT_FOLDER}
Type=tmpfs
Options=mode=0${FRONT_FOLDER_MODE},uid=${owner%:*},gid=${owner#*:},size=${FRONT_FOLDER_SIZE},nr_inodes=${FRONT_FOLDER_FILES}${flags}

[Install]
WantedBy=local-fs.target
EOF
}

# put FILE MODE COMMAND...: write COMMAND's output to FILE when it differs.
put() {
    local file=$1 mode=$2 tmp
    tmp="$(mktemp "${file}.XXXXXX")"
    "${@:3}" >"${tmp}"
    chmod "${mode}" "${tmp}"
    if [[ -f ${file} ]] && cmp -s "${tmp}" "${file}"; then
        rm -f "${tmp}"
    else
        mv "${tmp}" "${file}"
        echo "wrote ${file}"
    fi
}

# zone_is_live: whether the zone firewalld runs is the one its file says.
# Their first lines differ: the running zone's says whether it is active.
zone_is_live() {
    local live filed
    live="$(firewall-cmd --info-zone="${ZONE}" 2>/dev/null)" || return 1
    filed="$(firewall-offline-cmd --info-zone="${ZONE}")"
    [[ ${live#*$'\n'} == "${filed#*$'\n'}" ]]
}

# outdated UNIT FILE: whether UNIT is running since before FILE was written, to
# the microsecond: apply starts a unit within the second it writes its file in.
outdated() {
    local started written
    systemctl is-active --quiet "$1" || return 1
    started="$(systemctl show --timestamp=us+utc -p ActiveEnterTimestamp --value "$1")"
    started="$(date -d "${started}" +%s%6N)"
    written="$(stat -c %.6Y "$2")"
    ((started <= ${written/./}))
}

# The relay sockets systemd has loaded, one per line.
relay_sockets() {
    systemctl list-units --all --plain --no-legend "${RELAY}@*.socket" | awk '{ print $1 }'
}

# Each step asks the live state, never what this run wrote: so a run that failed
# part way is repaired by the next.
cmd_apply() {
    need_root
    local port listed socket sockets service owner folder

    # First, so an apply before the tracker's account is made changes nothing.
    owner="$(front_owner)"

    put "${INSTALLED}" 0755 cat "${BASH_SOURCE[0]}"

    put "${NM_FILE}" 0644 render_nm
    nmcli general reload conf

    # firewalld drops new connections while it reloads, so only when it must.
    # It rebuilds its own table only; Docker re-adds its bridges' zone when
    # firewalld tells it of the reload.
    put "${ZONE_FILE}" 0644 render_zone
    # shellcheck disable=SC2310 # a predicate: its status is the answer
    if ! zone_is_live; then
        firewall-cmd --check-config
        firewall-cmd --reload
    fi

    put "${UNIT_DIR}/${NETWORK_UNIT}" 0644 render_network_unit
    put "${UNIT_DIR}/${RELAY}@.socket" 0644 render_relay_socket
    put "${UNIT_DIR}/${RELAY}@.service" 0644 render_relay_service
    install -d -m 0755 "${FRONT_RELAY%/*}"
    put "${FRONT_RELAY}" 0644 render_front_relay
    put "${UNIT_DIR}/${FOLDER_UNIT}" 0644 render_folder_unit "${owner}"
    systemctl daemon-reload

    # The table is replaced whole, in one step, and its counters and records
    # start again.  A reload, not a restart, which would stop the slots.
    systemctl enable "${NETWORK_UNIT}"
    systemctl reload-or-restart "${NETWORK_UNIT}"

    # A reload, which mounts the folder again in place, not a restart: a new
    # mount would leave a running front's socket in the old one, where no relay
    # reaches it.  In place, it takes a new size, but says it succeeded and keeps
    # its old owner and mode (measured 2026-12-21 and 2026-12-22, kernels 7.3.10
    # and 7.4.0, in a user namespace), so a folder whose owner or mode is not the
    # unit's is mounted anew.  reenable, not enable, so no target an older unit
    # named still wants it.
    systemctl reenable "${FOLDER_UNIT}"
    systemctl reload-or-restart "${FOLDER_UNIT}"
    folder="$(stat -c '%u:%g %a' "${FRONT_FOLDER}")"
    if [[ ${folder} != "${owner} ${FRONT_FOLDER_MODE}" ]]; then
        systemctl restart "${FOLDER_UNIT}"
        echo "mounted ${FRONT_FOLDER} anew, as it was ${folder}: a front that runs is reached again once it restarts"
    fi

    # The plan's relay also starts again when the folder's unit is newer than
    # it: its mount namespace, a DynamicUser's, holds a copy of the folder's
    # mount made as it started, so the mount's new flags reach the relay only
    # then (inferred from how mount flags are kept, each mount its own, never
    # measured).
    for port in "${CI_PORTS[@]}"; do
        socket="${RELAY}@${port}.socket"
        service="${RELAY}@${port}.service"
        # shellcheck disable=SC2310 # a predicate: its status is the answer
        if outdated "${socket}" "${UNIT_DIR}/${RELAY}@.socket" \
            || outdated "${service}" "${UNIT_DIR}/${RELAY}@.service" \
            || { [[ ${port} == "${PLAN_PORT}" ]] \
                && { outdated "${service}" "${FRONT_RELAY}" \
                    || outdated "${service}" "${UNIT_DIR}/${FOLDER_UNIT}"; }; }; then
            systemctl stop "${socket}" "${service}"
        fi
        systemctl enable --now "${socket}"
    done
    sockets="$(relay_sockets)"
    while read -r socket; do
        [[ -n ${socket} ]] || continue
        listed=false
        for port in "${CI_PORTS[@]}"; do
            [[ ${socket} == "${RELAY}@${port}.socket" ]] && listed=true
        done
        if [[ ${listed} == false ]]; then
            systemctl disable --now "${socket}"
            systemctl stop "${socket%.socket}.service"
            echo "stopped ${socket}: its port is no longer listed"
        fi
    done <<<"${sockets}"

    echo "applied: the table, the CI address, firewalld's ${ZONE} zone, the front's folder" \
        "and the relays for port(s) ${CI_PORTS[*]}. Next: slot.sh apply, then the proofs (README.md)"
}

cmd_remove() {
    need_root
    local socket sockets existing
    existing="$(taps)"
    [[ -z ${existing} ]] || die "stop the machines first; their taps exist: ${existing//$'\n'/ }"

    sockets="$(relay_sockets)"
    while read -r socket; do
        [[ -n ${socket} ]] || continue
        systemctl disable --now "${socket}"
        systemctl stop "${socket%.socket}.service"
    done <<<"${sockets}"
    if [[ -f ${UNIT_DIR}/${NETWORK_UNIT} ]]; then
        systemctl disable --now "${NETWORK_UNIT}"
    fi
    # The tracker's front starts no more, and a running one is reached by nothing.
    if [[ -f ${UNIT_DIR}/${FOLDER_UNIT} ]]; then
        systemctl disable --now "${FOLDER_UNIT}"
    fi
    if [[ -d ${FRONT_FOLDER} ]]; then
        rmdir "${FRONT_FOLDER}"
    fi
    cmd_down
    rm -f "${UNIT_DIR}/${NETWORK_UNIT}" "${UNIT_DIR}/${RELAY}@.socket" "${UNIT_DIR}/${RELAY}@.service" \
        "${FRONT_RELAY}" "${UNIT_DIR}/${FOLDER_UNIT}"
    # Another drop-in there is not this script's.
    if [[ -d ${FRONT_RELAY%/*} ]]; then
        rmdir --ignore-fail-on-non-empty "${FRONT_RELAY%/*}"
    fi
    systemctl daemon-reload

    if [[ -f ${ZONE_FILE} ]]; then
        rm -f "${ZONE_FILE}"
        firewall-cmd --reload
    fi
    if [[ -f ${NM_FILE} ]]; then
        rm -f "${NM_FILE}"
        nmcli general reload conf
    fi
    rm -f "${INSTALLED}"
    echo "removed: no table, CI address, zone, relays, front's folder or units are left"
}

# The table first, so the CI address never exists without it.
cmd_up() {
    need_root
    render_table | nft -f -
    if ! ip link show dev "${ADDR_DEV}" >/dev/null 2>&1; then
        ip link add "${ADDR_DEV}" type dummy
    fi
    ip addr replace "${CI_ADDR}/32" dev "${ADDR_DEV}"
    ip link set "${ADDR_DEV}" up
}

# The address first, so nothing reaches a relay once the table is gone.  A
# slot's tap is its slot's to delete.
cmd_down() {
    need_root
    if ip link show dev "${ADDR_DEV}" >/dev/null 2>&1; then
        ip link del "${ADDR_DEV}"
    fi
    if nft list table inet "${TABLE}" >/dev/null 2>&1; then
        nft delete table inet "${TABLE}"
    fi
}

cmd_tap_up() {
    need_root
    local slot=$1 user=$2 tap host
    check_slot "${slot}"
    id -u "${user}" >/dev/null || die "no such user: ${user}"
    tap="$(tap_name "${slot}")"
    host="$(host_addr "${slot}")"
    if ip link show dev "${tap}" >/dev/null 2>&1; then
        die "${tap} exists: slot ${slot} is in use, or its last machine was not cleaned up"
    fi
    ip tuntap add dev "${tap}" mode tap user "${user}"
    # No reverse-path filter here: the table checks a machine's sender address.
    # systemd sets every device's to loose (50-default.conf), as udev adds the
    # device and again after an update (ruling plan#4516).
    sysctl -q -w "net.ipv4.conf.${tap}.forwarding=0" "net.ipv4.conf.${tap}.arp_ignore=1" \
        "net.ipv6.conf.${tap}.accept_ra=0"
    ip addr add "${host}/30" dev "${tap}"
    ip link set "${tap}" up
}

cmd_tap_down() {
    need_root
    local slot=$1 tap
    check_slot "${slot}"
    tap="$(tap_name "${slot}")"
    if ip link show dev "${tap}" >/dev/null 2>&1; then
        ip link del "${tap}"
    fi
}

# The machine's kernel configures eth0 from `ip=` (IP_PNP), with no name server.
# `shekel.inputs=` is the server of CI's inputs, which init.sh hands Docker and
# the runner as their proxy, and `shekel.plan_door=` the plan tracker's CI door,
# which it hands the jobs.  Firecracker takes a rate as a bucket of bytes and the
# milliseconds that refill it: here, a tenth of a second's worth.
cmd_machine_config() {
    local slot=$1 tap machine host
    check_slot "${slot}"
    tap="$(tap_name "${slot}")"
    machine="$(machine_addr "${slot}")"
    host="$(host_addr "${slot}")"
    jq --arg tap "${tap}" --arg ip "ip=${machine}::${host}:255.255.255.252::eth0:off" \
        --arg inputs "shekel.inputs=http://${CI_ADDR}:${INPUTS_PORT}" \
        --arg plan_door "shekel.plan_door=http://${CI_ADDR}:${PLAN_PORT}" \
        --argjson bucket "$((MACHINE_RATE / 10))" \
        '{"bandwidth": {"size": $bucket, "refill_time": 100}} as $rate
         | .["network-interfaces"] = [{"iface_id": "eth0", "host_dev_name": $tap,
                                       "rx_rate_limiter": $rate, "tx_rate_limiter": $rate}]
         | .["boot-source"].boot_args += " " + $ip + " " + $inputs + " " + $plan_door'
}

main() {
    case "${1:-}" in
        apply) cmd_apply ;;
        remove) cmd_remove ;;
        show) render_table ;;
        up) cmd_up ;;
        down) cmd_down ;;
        tap-up)
            [[ $# -eq 3 ]] || die "usage: $0 tap-up SLOT USER"
            cmd_tap_up "$2" "$3"
            ;;
        tap-down)
            [[ $# -eq 2 ]] || die "usage: $0 tap-down SLOT"
            cmd_tap_down "$2"
            ;;
        machine-config)
            [[ $# -eq 2 ]] || die "usage: $0 machine-config SLOT"
            cmd_machine_config "$2"
            ;;
        *)
            sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
            exit 2
            ;;
    esac
}

# slot.sh sources this file for the slots' taps and addressing.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
