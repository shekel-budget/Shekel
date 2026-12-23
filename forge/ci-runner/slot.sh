#!/bin/bash
# CI's slots (forge/ci-runner/README.md, "The slots"; task plan#4452).
#
# A slot runs one job machine after another, each made fresh and deleted when
# it powers off (ruling plan#4430).  Slot N is the unit shekel-ci-slot@N, in
# CI's slice, whose steps are this script's:
#
#   prepare   deletes whatever a machine on slot N left when the host went down,
#             then makes the slot's tap and its jail: hard links to the
#             installed kernel and root disk, machine.json, and a new sparse
#             scratch disk owned by the slot's own account;
#   register  hands the machine the slot's registration, its .runner file, on a
#             read-only drive: the one the slot kept, while Gitea still takes
#             it, or else a new ephemeral runner's, registered with Gitea as
#             shekel-ci with the repository's registration token;
#   boot      starts the jailer, which runs Firecracker as the slot's own
#             account in the unit's own cgroup; the machine runs the runner's
#             one job and powers off, and Firecracker exits;
#   clean     deletes the jail, scratch disk and all, and the tap.
#
# systemd then starts the unit again, for the next job.  It ends a machine that
# has lived MACHINE_MAX, whatever the machine is doing.  A slot whose machines
# keep taking no job gives up and alerts (render_slot_unit).
#
# The machine that builds the app image is made, booted and deleted by the same
# steps on a slot of its own, with one in the place of register: `source` hands
# it the source to build and a blank drive for the image (README, "Building the
# app image"; step#4380).
#
# Usage, as root:
#   slot.sh apply        install or update this script, machine.json, the
#                        slots' accounts and journal, CI's slice and the slot
#                        unit; run from the checkout, after network.sh apply
#   slot.sh remove       take all of that away; refused while a slot is
#                        enabled or running
#   slot.sh prepare SLOT | register SLOT | boot SLOT | clean SLOT
#                        the slot unit's steps
#   slot.sh source SLOT SOURCE IMAGE BUILDER
#                        an image build's step in place of register: the
#                        machine builds SOURCE, a file `git archive` wrote, as
#                        IMAGE, its provenance naming the URI BUILDER; prints
#                        the path of the drive it will leave the image on

set -euo pipefail
shopt -s inherit_errexit

# The sealed network's script, installed: the slots' taps, addressing and
# Gitea's address, and the helpers apply shares with it.
# shellcheck source=network.sh
source /usr/local/sbin/shekel-ci-network

readonly SLOT_INSTALLED=/usr/local/sbin/shekel-ci-slot
readonly SHARE_DIR=/usr/local/share/shekel-ci
readonly MACHINE_JSON=${SHARE_DIR}/machine.json
readonly SLOT_UNIT=shekel-ci-slot@.service
readonly SLOT_UNIT_PREFIX=shekel-ci-slot@
readonly SYSUSERS_FILE=/etc/sysusers.d/shekel-ci-slots.conf
readonly IMAGES=/var/lib/shekel-ci/images
readonly JAIL_BASE=/var/lib/shekel-ci/jail
readonly JAILER=/usr/local/bin/jailer
readonly FIRECRACKER=/usr/local/bin/firecracker
readonly RUNNER=/usr/local/bin/gitea-runner
# Registers each machine's runner: an account of its own, so the token is never
# in reach of a slot's Firecracker (sysusers.conf).
readonly REGISTRAR=shekel-ci
# The repository's registration token: a systemd encrypted credential in
# /etc/credstore.encrypted, which only the slot unit imports.
readonly CREDENTIAL=shekel-ci.registration-token
# The registration each slot keeps until a job on it has ended (cmd_register), root's
# alone: slot N's .runner and what made it are in slot-N/.
readonly REGISTRATIONS=/var/lib/shekel-ci/registrations
readonly GITEA_URL=http://${CI_ADDR}:${GITEA_PORT}
# The label the workflows ask for (runs-on), GitHub's own, so both hosts read the
# same files; and jobs run on the machine itself, as GitHub's runners run them.
readonly RUNNER_LABELS=ubuntu-26.04:host
readonly SCRATCH_SIZE=20G
# The drive an image build's machine writes the image to, in its jail: sparse,
# so it takes the image's own size, 108 MB on 2026-12-23.  An image larger than
# the drive fails the build.
readonly ARCHIVE_FILE=image.tar
readonly ARCHIVE_SIZE=4G

# CI's slice.  It is top-level, beside system.slice, where production's
# containers run: a slice's CPU weight counts only against its siblings, and
# shekel-ci.slice would be a child of shekel.slice, where it has none.  The
# limits below are measured: six machines ran the suite, split six ways, in
# this slice while production was timed (README, "Sizing"; task plan#4453,
# ruling plan#4645), and the memory is that run's 16 GiB and one machine more,
# the app image's build (step#4380's Decision on task#6098).  Sizes are in bytes, as the kernel holds them: systemd
# reads a G as 1024^3 bytes in MemoryMax and as 1000^3 in a bandwidth limit
# (measured 2026-12-15: IOReadBandwidthMax's 1G became rbps=1000000000).
readonly SLICE=shekel_ci.slice
# One CCD: CPUs 6-11 and 18-23 share an L3 (measured 2026-12-14).
readonly CI_CPUS=6-11,18-23
readonly CPU_WEIGHT=10
# 18.5 GiB: seven machines of machine.json's 2560 MiB, and 1 GiB for
# Firecracker and what the kernel caches of their disks.
readonly MEMORY_MAX=19864223744
readonly TASKS_MAX=256
# On the disk the scratch disks live on, per second: 1 GiB read and 512 MiB
# written.  This is CI's one disk limit: no machine has one of its own (ruling
# plan#4646).  Each has its network limits (network.sh, MACHINE_RATE).
readonly IO_READ_MAX=1073741824
readonly IO_WRITE_MAX=536870912

# A machine's longest life.  Gitea and its runner end a job after 3 hours, but
# that runner is inside the machine, where a job can stop it: without this limit
# such a job holds its slot until a person steps in.  It ends an idle machine
# too, and a job that started in an idle machine's last minutes with it.
readonly MACHINE_MAX=1d

# The machines' consoles go to a journal of their own, not this host's: a job
# can write its console without end, and would push every other service's
# history out of a journal they shared.
readonly LOG_NAMESPACE=shekel-ci
readonly LOG_SERVICE=systemd-journald@${LOG_NAMESPACE}.service
readonly LOG_CONF=/etc/systemd/journald@${LOG_NAMESPACE}.conf
readonly LOG_MAX=256M

# A slot gives up when systemd refuses its start: the start after START_BURST
# starts in START_INTERVAL seconds.  register sets that count back to none
# whenever a job on the slot's registration has ended, so only machines that ended
# no job add up (render_slot_unit).  A machine that cannot boot powers off by itself:
# its kernel 1 s after a panic (machine.json's panic=1), and init.sh when a step
# of its own fails, the slowest its 60 s wait for Docker.  Six such machines,
# with RestartSec's 5 s between them, fit in the interval.
readonly START_BURST=5
readonly START_INTERVAL=600

die() {
    printf 'shekel-ci-slot: %s\n' "$*" >&2
    exit 1
}

slot_account() { printf 'shekel-ci-slot-%s\n' "$1"; }
jail_id() { printf 'slot-%s\n' "$1"; }
# The jailer's chroot is <base>/<exec file's name>/<id>/root.
jail_dir() {
    local id
    id="$(jail_id "$1")"
    printf '%s/firecracker/%s\n' "${JAIL_BASE}" "${id}"
}

# installed_images: print the one kernel and the one root disk in IMAGES, a
# line each.
installed_images() {
    local -a kernels disks
    shopt -s nullglob
    kernels=("${IMAGES}"/vmlinux-*)
    disks=("${IMAGES}"/rootfs-*.ext4)
    shopt -u nullglob
    if [[ ${#kernels[@]} -ne 1 || ${#disks[@]} -ne 1 ]]; then
        die "${IMAGES} must hold one kernel and one root disk; it holds ${#kernels[@]} and ${#disks[@]}"
    fi
    printf '%s\n%s\n' "${kernels[0]}" "${disks[0]}"
}

render_sysusers() {
    local slot account
    cat <<EOF
# Generated by ${SLOT_INSTALLED} (forge/ci-runner/slot.sh): edit the script, not this.
# Each slot's own account: its Firecracker runs as it, so a machine that broke
# out of its jail reaches no other slot's files (Firecracker's
# docs/prod-host-setup.md).  No home, no shell, no group but its own.
EOF
    for ((slot = 0; slot < SLOT_COUNT; slot++)); do
        account="$(slot_account "${slot}")"
        printf 'u %s - "Shekel CI slot %s" - -\n' "${account}" "${slot}"
    done
}

# The disk limits name their disk by a folder on it, which systemd looks up as it
# starts the slice.  At boot that came before the folder's mount, and the slice
# ran with no disk limit (measured 2026-12-16 on systemd 262), so the slice waits
# for the mount; apply makes the folder.
render_slice() {
    cat <<EOF
# Generated by ${SLOT_INSTALLED} (forge/ci-runner/slot.sh): edit the script, not this.
[Unit]
Description=Shekel CI: the job machines' limits
Documentation=file://${SLOT_INSTALLED}
RequiresMountsFor=${JAIL_BASE}

[Slice]
AllowedCPUs=${CI_CPUS}
CPUWeight=${CPU_WEIGHT}
MemoryMax=${MEMORY_MAX}
MemorySwapMax=0
TasksMax=${TASKS_MAX}
IOReadBandwidthMax=${JAIL_BASE} ${IO_READ_MAX}
IOWriteBandwidthMax=${JAIL_BASE} ${IO_WRITE_MAX}
EOF
}

render_log_conf() {
    cat <<EOF
# Generated by ${SLOT_INSTALLED} (forge/ci-runner/slot.sh): edit the script, not this.
# The job machines' consoles, kept apart from this host's journal.
[Journal]
Storage=persistent
SystemMaxUse=${LOG_MAX}
EOF
}

# A slot needs the sealed network's table before its tap exists, and stops when
# the network is taken away.  Its machine's console reaches CI's own journal, a
# line as it is: a machine's "<0>" is text, not an emergency.  Its runtime
# directory is root's, and others may pass through it but not list it: the
# registrar's own directory, which no one else may enter, is inside it.
#
# A slot whose machines keep taking no job tells Josh once, as this host's other
# services do (notify-failure@), and stays down: systemd refuses its start once
# it has started too often since a job on its registration last ended (START_BURST),
# and the refusal is the unit's failure.  A restart goes straight to the next
# machine, never by way of a failure (RestartMode=direct), so neither a step that
# fails nor a machine's longest life alerts (measured 2026-12-21 on systemd 262:
# without it, each failed restart started notify-failure@).
render_slot_unit() {
    cat <<EOF
# Generated by ${SLOT_INSTALLED} (forge/ci-runner/slot.sh): edit the script, not this.
[Unit]
Description=Shekel CI: slot %i, one job machine after another
Documentation=file://${SLOT_INSTALLED}
Requires=${NETWORK_UNIT}
After=${NETWORK_UNIT}
OnFailure=notify-failure@%n.service
StartLimitIntervalSec=${START_INTERVAL}
StartLimitBurst=${START_BURST}

[Service]
Type=exec
Slice=${SLICE}
ImportCredential=${CREDENTIAL}
RuntimeDirectory=shekel-ci-slot-%i
RuntimeDirectoryMode=0711
ExecStartPre=${SLOT_INSTALLED} prepare %i
ExecStartPre=${SLOT_INSTALLED} register %i
ExecStart=${SLOT_INSTALLED} boot %i
ExecStopPost=${SLOT_INSTALLED} clean %i
Restart=always
RestartSec=5s
RestartMode=direct
RuntimeMaxSec=${MACHINE_MAX}
LogNamespace=${LOG_NAMESPACE}
SyslogLevelPrefix=no

[Install]
WantedBy=multi-user.target
EOF
}

# The slot units enabled or not inactive, one per line.
slot_units() {
    local wants=/etc/systemd/system/multi-user.target.wants
    systemctl list-units --all --plain --no-legend --state=active,activating,deactivating,reloading \
        "${SLOT_UNIT_PREFIX}*.service" | awk '{ print $1 }'
    if [[ -d ${wants} ]]; then
        find "${wants}" -maxdepth 1 -name "${SLOT_UNIT_PREFIX}*.service" -printf '%f\n'
    fi
}

cmd_apply() {
    need_root
    local here
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    [[ -f ${here}/machine.json ]] || die "run apply from the checkout: ${here} holds no machine.json"

    install -d -m 0755 "${SHARE_DIR}"
    put "${SLOT_INSTALLED}" 0755 cat "${BASH_SOURCE[0]}"
    put "${MACHINE_JSON}" 0644 cat "${here}/machine.json"

    put "${SYSUSERS_FILE}" 0644 render_sysusers
    systemd-sysusers "${SYSUSERS_FILE}"

    put "${LOG_CONF}" 0644 render_log_conf
    # shellcheck disable=SC2310 # a predicate: its status is the answer
    if outdated "${LOG_SERVICE}" "${LOG_CONF}"; then
        systemctl restart "${LOG_SERVICE}"
    fi

    install -d -m 0755 "${JAIL_BASE}"
    put "${UNIT_DIR}/${SLICE}" 0644 render_slice
    put "${UNIT_DIR}/${SLOT_UNIT}" 0644 render_slot_unit
    systemctl daemon-reload
    echo "applied: the slots' accounts, journal, ${SLICE} and ${SLOT_UNIT}; a running slot takes a" \
        "new script at its next machine. Next: the proofs, network-test.sh first (README.md)"
}

cmd_remove() {
    need_root
    local units slot account machine_id
    units="$(slot_units)"
    [[ -z ${units} ]] || die "disable and stop the slots first: ${units//$'\n'/ }"

    systemctl stop "${SLICE}"
    rm -f "${UNIT_DIR}/${SLOT_UNIT}" "${UNIT_DIR}/${SLICE}"
    systemctl daemon-reload
    systemctl stop "systemd-journald@${LOG_NAMESPACE}.socket" \
        "systemd-journald-varlink@${LOG_NAMESPACE}.socket" "${LOG_SERVICE}"
    rm -f "${LOG_CONF}"
    machine_id="$(</etc/machine-id)"
    rm -rf "/var/log/journal/${machine_id}.${LOG_NAMESPACE}"
    rm -f "${SYSUSERS_FILE}"
    for ((slot = 0; slot < SLOT_COUNT; slot++)); do
        account="$(slot_account "${slot}")"
        if id -u "${account}" >/dev/null 2>&1; then
            userdel "${account}"
        fi
    done
    # Each kept registration can still take a job: they go with the slots.
    rm -rf "${REGISTRATIONS}"
    rm -f "${MACHINE_JSON}" "${SLOT_INSTALLED}"
    rmdir --ignore-fail-on-non-empty "${SHARE_DIR}"
    echo "removed: no slot unit, slice, account, journal, kept registration or script is left;" \
        "each slot's last runner stays in Gitea's list (README.md, \"Removing all of it\")"
}

cmd_prepare() {
    need_root
    local slot=$1 account images kernel rootfs jail
    check_slot "${slot}"
    account="$(slot_account "${slot}")"
    id -u "${account}" >/dev/null 2>&1 || die "no account ${account}: run slot.sh apply"
    images="$(installed_images)"
    kernel=${images%%$'\n'*}
    rootfs=${images#*$'\n'}
    jail="$(jail_dir "${slot}")"

    # A machine running when the host went down left its jail, scratch disk
    # and all; its tap went with the host.
    rm -rf "${jail}"
    cmd_tap_up "${slot}" "${account}"
    install -d -m 0755 "${jail}/root"
    ln "${kernel}" "${jail}/root/vmlinux"
    ln "${rootfs}" "${jail}/root/rootfs.ext4"
    cmd_machine_config "${slot}" <"${MACHINE_JSON}" >"${jail}/root/machine.json"
    chmod 0444 "${jail}/root/machine.json"
    # A new sparse file reads as zeros, as init.sh's mkfs.ext4 assumes.
    truncate -s "${SCRATCH_SIZE}" "${jail}/root/scratch.img"
    chown "${account}:${account}" "${jail}/root/scratch.img"
}

# save_config JAIL: write stdin, made from JAIL's machine.json, in its place.
save_config() {
    local config=$1/machine.json
    cat >"${config}.new"
    chmod 0444 "${config}.new"
    mv "${config}.new" "${config}"
}

# attach_drive JAIL FILE READ_ONLY ARGUMENT: add JAIL's FILE to its machine as a
# drive, after the ones it has, and name the disk it is there on the kernel
# command line, as ARGUMENT: a drive's place among the others is its letter.
attach_drive() {
    local jail=$1 file=$2 read_only=$3 argument=$4
    jq --arg file "${file}" --argjson read_only "${read_only}" --arg argument "${argument}" \
        '(.drives | length) as $n
        | .drives += [{"drive_id": ($file | split(".")[0]), "path_on_host": $file,
                       "is_root_device": false, "is_read_only": $read_only}]
        | .["boot-source"].boot_args += " " + $argument + "=/dev/vd"
            + ("abcdefghijklmnopqrstuvwxyz"[$n:$n + 1])' \
        "${jail}/machine.json" | save_config "${jail}"
}

registration_dir() {
    local id
    id="$(jail_id "$1")"
    printf '%s/%s\n' "${REGISTRATIONS}" "${id}"
}

# registration_digest TOKEN_FILE: what a registration is made from, as one
# sha256: the token, Gitea's address and the labels.  The token picks the
# repository whose jobs the runner takes.
registration_digest() {
    {
        sha256sum <"$1"
        printf '%s\n%s\n' "${GITEA_URL}" "${RUNNER_LABELS}"
    } | sha256sum | cut -d ' ' -f 1
}

# runner_standing FILE: whether Gitea still takes the registration in FILE, a
# .runner, asked what its runner asks as it starts (Declare): the uuid and token
# as headers, and the runner's version and the names of its labels.  It prints
# "stands" until a job on it has ended, while that job runs too, and "gone" once
# Gitea has deleted it, which Gitea does as the job ends: an HTTP 500 saying
# "unregistered runner", as it says of a token or uuid it never made (measured
# 2026-12-21 and 22 on 28.4.0).  Anything else, Gitea's answer or curl's error, is
# printed on one line.
runner_standing() {
    local file=$1 version body answer
    version="$("${RUNNER}" --version | awk '{ print $NF }')"
    body="$(jq -c --arg version "${version}" '{version: $version, labels: [.labels[] | split(":")[0]]}' "${file}")"
    answer="$(jq -r '"x-runner-uuid: \(.uuid)\nx-runner-token: \(.token)"' "${file}" \
        | curl -sS -m 10 -w '\n%{http_code}' -X POST -H @- -H 'Content-Type: application/json' \
            --data "${body}" "${GITEA_URL}/api/actions/runner.v1.RunnerService/Declare" 2>&1)" || true
    if [[ ${answer##*$'\n'} == 200 ]]; then
        echo stands
    elif [[ ${answer} == *'unregistered runner'* ]]; then
        echo gone
    else
        printf '%s\n' "${answer//$'\n'/ HTTP }"
    fi
}

# make_registration SLOT TOKEN_FILE DIR DIGEST: register one ephemeral runner
# for SLOT, and keep its .runner in DIR, with DIGEST as what made it.  The
# registrar reads the token from a copy of its own in the unit's runtime
# directory, so the token is never on a command line.  The copy is deleted once
# it has registered, and else with the directory when the unit stops.
make_registration() {
    local slot=$1 token=$2 dir=$3 digest=$4 work account
    work=${RUNTIME_DIRECTORY:?register runs in the slot unit}/register
    account="$(slot_account "${slot}")"
    install -d -o "${REGISTRAR}" -g "${REGISTRAR}" -m 0700 "${work}"
    install -o "${REGISTRAR}" -g "${REGISTRAR}" -m 0400 "${token}" "${work}/token"
    (
        cd "${work}"
        setpriv --reuid="${REGISTRAR}" --regid="${REGISTRAR}" --clear-groups --no-new-privs \
            --bounding-set=-all -- \
            env -i PATH=/usr/bin HOME="${work}" \
            "${RUNNER}" register --no-interactive --ephemeral --instance "${GITEA_URL}" \
            --token-file "${work}/token" --labels "${RUNNER_LABELS}" \
            --name "${account}-${INVOCATION_ID:0:12}" </dev/null
    )
    rm -f "${work}/token"
    [[ -f ${work}/.runner ]] || die "the runner registered, but wrote no .runner"
    install -d -m 0700 "${REGISTRATIONS}" "${dir}"
    printf '%s\n' "${digest}" >"${dir}/made-with"
    install -o root -g root -m 0600 "${work}/.runner" "${dir}/.runner"
    rm -rf "${work}"
}

# The slot keeps its registration and hands it to machine after machine until a
# job on it has ended (ruling#5135), so it has one runner in Gitea's list whatever
# stopped its machine (finding#4683).  Gitea gives a one-job runner one job, and
# deletes the runner as that job ends, so a machine whose job ended never hands
# its registration on.  Finding it gone, the slot sets its count of starts back to
# none: a job on the last ended, so the slot works.  A registration made from
# another token, address or labels is not used again: a new one replaces it, and
# the old runner stays listed.
#
# A machine that died in the middle of its job does hand it on, since Gitea still
# counts that job as running.  The next machine's runner is given no job, and
# exits once Gitea has ended the dead one: the slot is idle until then, and makes a
# new registration after (README.md, "The slots").
#
# The registration goes to the machine, and so to its slot's account, as a tar
# archive, which is whole 512-byte sectors.
cmd_register() {
    need_root
    local slot=$1 token account jail kept digest standing
    check_slot "${slot}"
    token=${CREDENTIALS_DIRECTORY:-}/${CREDENTIAL}
    [[ -n ${CREDENTIALS_DIRECTORY:-} && -f ${token} ]] \
        || die "no registration token: the slot unit imports ${CREDENTIAL} from /etc/credstore.encrypted"
    account="$(slot_account "${slot}")"
    jail="$(jail_dir "${slot}")/root"
    kept="$(registration_dir "${slot}")"
    digest="$(registration_digest "${token}")"

    if [[ -f ${kept}/.runner ]]; then
        if [[ ! -f ${kept}/made-with || "$(<"${kept}/made-with")" != "${digest}" ]]; then
            echo "slot ${slot}'s registration was made from another token, address or labels: a new one replaces it"
            rm -rf "${kept}"
        else
            standing="$(runner_standing "${kept}/.runner")"
            case ${standing} in
                stands) ;;
                gone)
                    systemctl reset-failed "${SLOT_UNIT_PREFIX}${slot}.service"
                    rm -rf "${kept}"
                    ;;
                *) die "Gitea did not say whether slot ${slot}'s registration stands: ${standing}" ;;
            esac
        fi
    fi
    if [[ ! -f ${kept}/.runner ]]; then
        make_registration "${slot}" "${token}" "${kept}" "${digest}"
    fi
    tar -c -f "${jail}/runner.tar" -C "${kept}" --owner=0 --group=0 --mode=0400 .runner
    chown "${account}:${account}" "${jail}/runner.tar"
    chmod 0400 "${jail}/runner.tar"
    attach_drive "${jail}" runner.tar true shekel.runner
}

# The machine that builds the app image is prepared as a slot's is, and this
# hands it the source in place of a registration, so it has no runner and
# nothing secret (step#4380).  The source, a tar archive, is whole 512-byte
# sectors too.  The machine leaves the image in the jail's ARCHIVE_FILE, whose
# path is printed: the caller, root's builder (forge/app-image/), reads it once
# the machine has ended and before `clean` deletes it.
cmd_source() {
    need_root
    local slot=$1 source=$2 image=$3 builder=$4 account jail
    check_slot "${slot}"
    [[ "${image}${builder}" != *[[:space:]]* && -n ${image} && -n ${builder} ]] \
        || die "an image build is told an image's name and its builder, neither holding a space: '${image}' '${builder}'"
    account="$(slot_account "${slot}")"
    jail="$(jail_dir "${slot}")/root"

    install -o "${account}" -g "${account}" -m 0400 "${source}" "${jail}/source.tar"
    truncate -s "${ARCHIVE_SIZE}" "${jail}/${ARCHIVE_FILE}"
    chown "${account}:${account}" "${jail}/${ARCHIVE_FILE}"
    attach_drive "${jail}" source.tar true shekel.source
    attach_drive "${jail}" "${ARCHIVE_FILE}" false shekel.archive
    jq --arg said " shekel.image=${image} shekel.builder=${builder}" \
        '.["boot-source"].boot_args += $said' "${jail}/machine.json" | save_config "${jail}"
    printf '%s\n' "${jail}/${ARCHIVE_FILE}"
}

# The jailer moves Firecracker into the cgroup --parent-cgroup names, when no
# --cgroup is given (Firecracker's docs/jailer.md): the unit's own, in CI's
# slice, where it already is.  Named, so a /sys/fs/cgroup/firecracker made by
# anything else cannot take it out of the slice.
cmd_boot() {
    need_root
    local slot=$1 account uid gid id cgroup
    check_slot "${slot}"
    account="$(slot_account "${slot}")"
    uid="$(id -u "${account}")"
    gid="$(id -g "${account}")"
    cgroup="$(sed -n 's|^0::/||p' /proc/self/cgroup)"
    [[ ${cgroup} == "${SLICE}/"* ]] || die "boot runs in the slot unit, in ${SLICE}; this is in /${cgroup}"
    id="$(jail_id "${slot}")"
    exec "${JAILER}" --id "${id}" --exec-file "${FIRECRACKER}" \
        --uid "${uid}" --gid "${gid}" --chroot-base-dir "${JAIL_BASE}" \
        --cgroup-version 2 --parent-cgroup "${cgroup}" \
        -- --no-api --config-file machine.json
}

cmd_clean() {
    need_root
    local slot=$1 jail
    check_slot "${slot}"
    jail="$(jail_dir "${slot}")"
    rm -rf "${jail}"
    cmd_tap_down "${slot}"
}

slot_main() {
    case "${1:-}" in
        apply) cmd_apply ;;
        remove) cmd_remove ;;
        prepare | register | boot | clean)
            [[ $# -eq 2 ]] || die "usage: $0 $1 SLOT"
            "cmd_$1" "$2"
            ;;
        source)
            [[ $# -eq 5 ]] || die "usage: $0 source SLOT SOURCE IMAGE BUILDER"
            cmd_source "$2" "$3" "$4" "$5"
            ;;
        *)
            sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
            exit 2
            ;;
    esac
}

# The tests source this file for the slots' names, images and limits.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    slot_main "$@"
fi
