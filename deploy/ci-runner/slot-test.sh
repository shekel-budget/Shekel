#!/bin/bash
# The slots' proof (deploy/ci-runner/README.md, "The slots"; task plan#4452).
#
# The real slot unit runs three machines in turn on the test's slot.  A drop-in
# of the test's own, in /run and deleted when it ends, leaves out the unit's
# register step, so each machine opens a shell on its serial console instead of
# running the runner, and gives that console the test's FIFO for its input.
# The console's output reaches the journal, as a slot's does.  In each machine
# the test:
#   - looks for a marker file in each place a job writes, for an image and for
#     a build cache: the machine before it left all three, and none may be
#     here;
#   - writes all three, and must then find them;
#   - powers the machine off (the last it stops with the unit), and the unit
#     deletes the jail and boots the next.
# While the second machine runs every vCPU flat out, the test samples which
# CPUs its vCPU threads run on: only the slice's.  It also checks the slice's
# limits as the kernel holds them, that each machine had a scratch disk and a
# Firecracker of its own, and that the jail and tap are gone once the unit
# stops.
#
# Its output names no address of this host.  Its record goes to shekel-audits
# with the network test's (ruling plan#4448).
#
# Usage: sudo deploy/ci-runner/slot-test.sh

set -euo pipefail
shopt -s inherit_errexit

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here
readonly NETWORK=/usr/local/sbin/shekel-ci-network
readonly SLOT_SCRIPT=/usr/local/sbin/shekel-ci-slot
# The last slot, apart from the ones the slot units count from 0.
readonly SLOT=63
readonly MACHINES=3
readonly BOOT_SECONDS=180 STEP_SECONDS=120 BUSY_SECONDS=10
readonly DOCKER_UP='shekel-init: Docker is up; exiting this shell powers the machine off'
# Each place a job writes: the runner's home, root's, the temporary
# directories and the scratch disk's own root.
readonly MARKERS=(/home/runner/slot-test-marker /root/slot-test-marker /tmp/slot-test-marker
    /var/tmp/slot-test-marker /scratch/slot-test-marker)

if [[ ${EUID} -ne 0 ]]; then
    echo "slot-test: run as root" >&2
    exit 1
fi
for installed in "${NETWORK}:network.sh" "${SLOT_SCRIPT}:slot.sh"; do
    if [[ ! -x ${installed%%:*} ]] || ! cmp -s "${installed%%:*}" "${here}/${installed#*:}"; then
        echo "slot-test: ${installed%%:*} is not this checkout's ${installed#*:};" \
            "run ${installed#*:} apply first" >&2
        exit 1
    fi
done
# The installed copies: what the slot unit runs.
# shellcheck source=slot.sh
source "${SLOT_SCRIPT}"

die() {
    printf 'slot-test: %s\n' "$*" >&2
    exit 1
}

unit="${SLOT_UNIT_PREFIX}${SLOT}.service"
jail="$(jail_dir "${SLOT}")"
tap="$(tap_name "${SLOT}")"
readonly unit jail tap

systemctl is-active --quiet "${NETWORK_UNIT}" || die "${NETWORK_UNIT} is not active: run network.sh apply"
[[ -f ${UNIT_DIR}/${SLOT_UNIT} ]] || die "no ${SLOT_UNIT}: run slot.sh apply"
state="$(systemctl show -p ActiveState --value "${unit}")"
[[ ${state} == inactive || ${state} == failed ]] || die "${unit} is ${state}: slot ${SLOT} is in use"
enabled="$(systemctl is-enabled "${unit}" 2>/dev/null || true)"
[[ ${enabled} != enabled ]] || die "${unit} is enabled: the test runs only on a slot nothing else runs"
if ip link show dev "${tap}" >/dev/null 2>&1; then
    die "${tap} exists: is a machine running on slot ${SLOT}?"
fi
[[ ! -e ${jail} ]] || die "${jail} is left from an earlier run: delete it"
vcpus="$(jq -r '.["machine-config"].vcpu_count' "${MACHINE_JSON}")"
readonly vcpus

# -- the drop-in -------------------------------------------------------------
work="$(mktemp -d /run/shekel-ci-slot-test.XXXXXX)"
dropin_dir="/run/systemd/system/${unit}.d"
console_fd=''
cleanup() {
    set +e
    systemctl stop "${unit}"
    rm -rf "${dropin_dir}"
    systemctl daemon-reload
    systemctl reset-failed "${unit}" 2>/dev/null
    if [[ -n ${console_fd} ]]; then
        exec {console_fd}>&-
    fi
    rm -rf "${work}"
}
trap cleanup EXIT

mkfifo -m 0600 "${work}/console"
exec {console_fd}<>"${work}/console"
install -d -m 0755 "${dropin_dir}"
cat >"${dropin_dir}/slot-test.conf" <<EOF
# Written by ${here}/slot-test.sh for its run, and deleted when it ends: the
# register step is left out, so each machine opens its console's shell, whose
# input is the test's FIFO.
[Service]
ExecStartPre=
ExecStartPre=${SLOT_INSTALLED} prepare %i
StandardInput=file:${work}/console
StandardOutput=journal
StandardError=journal
EOF
systemctl daemon-reload

# -- the console ---------------------------------------------------------------
cursor="$(journalctl -q -n 0 --show-cursor | sed -n 's/^-- cursor: //p')"
[[ -n ${cursor} ]] || die "could not read the journal's cursor"
readonly cursor

# console_text: the unit's journal since the test began, as text: without the
# console's carriage returns and terminal control sequences.
console_text() {
    journalctl -q -u "${unit}" --after-cursor "${cursor}" -o cat \
        | tr -d '\r' | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g'
}

# lines LINE: how many of the console's lines are LINE.
lines() {
    local text
    text="$(console_text)"
    grep -c -x -F -- "$1" <<<"${text}" || true
}

# wait_for COUNT LINE SECONDS: until the console has printed LINE COUNT times.
wait_for() {
    local want=$1 line=$2 deadline=$((SECONDS + $3)) have now
    while :; do
        have="$(lines "${line}")"
        if ((have >= want)); then
            return 0
        fi
        now="$(systemctl show -p ActiveState --value "${unit}")"
        if [[ ${now} == failed ]] || ((SECONDS >= deadline)); then
            echo "the console's last lines:" >&2
            console_text | tail -n 30 >&2
            die "the console printed '${line}' ${have} time(s), not ${want}; the unit is ${now}"
        fi
        sleep 0.5
    done
}

type_line() {
    printf '%s\n' "$1" >&"${console_fd}"
}

# The script each machine runs, typed as one line of base64: so the console's
# echo of what is typed holds none of the lines it prints.  Its arguments are
# the machine's number and the markers.  report prints one RESULT line per
# marker, then the counts of images and of build cache records.
read -r -d '' MACHINE_SCRIPT <<'EOF' || true
k=$1
shift
markers=("$@")
report() {
    for m in "${markers[@]}"; do
        if [ -e "${m}" ]; then s=present; else s=absent; fi
        echo "RESULT ${k} $1 marker:${m} ${s}"
    done
    echo "RESULT ${k} $1 images $(docker image ls -aq | wc -l)"
    echo "RESULT ${k} $1 build-cache $(docker system df --format '{{.Type}}={{.TotalCount}}' \
        | sed -n 's/^Build Cache=//p')"
}
report before
for m in "${markers[@]}"; do echo "machine ${k}" >"${m}"; done
mkdir /tmp/slot-test-context
printf 'FROM scratch\nCOPY marker /marker\n' >/tmp/slot-test-context/Dockerfile
echo "machine ${k}" >/tmp/slot-test-context/marker
docker build -q -t "slot-test:${k}" /tmp/slot-test-context >/dev/null
report after
echo "SLOT-TEST-DONE ${k}"
EOF
readonly MACHINE_SCRIPT

read -r -d '' BUSY_SCRIPT <<'EOF' || true
for _ in $(seq "$(nproc)"); do timeout "$1" bash -c 'while :; do :; done' & done
echo "SLOT-TEST-BUSY"
wait
echo "SLOT-TEST-BUSY-DONE"
EOF
readonly BUSY_SCRIPT

run_script() {
    local encoded
    encoded="$(base64 -w 0 <<<"$1")"
    type_line "echo ${encoded} | base64 -d | bash -s -- $2"
}

# -- the vCPU threads ----------------------------------------------------------
# expand_cpus LIST: each CPU of a cpuset list such as 6-11,18-23, a line each.
expand_cpus() {
    local part
    local -a parts
    IFS=, read -r -a parts <<<"$1"
    for part in "${parts[@]}"; do
        if [[ ${part} == *-* ]]; then
            seq "${part%-*}" "${part#*-}"
        else
            echo "${part}"
        fi
    done
}

# vcpu_threads PID: the vCPU threads of Firecracker PID, a thread id a line.
vcpu_threads() {
    local task
    for task in /proc/"$1"/task/*; do
        if [[ $(<"${task}/comm") == fc_vcpu* ]]; then
            echo "${task##*/}"
        fi
    done
}

# sample_cpus PID TIDS SECONDS: the CPU each thread last ran on, every 0.1 s,
# a line each.  Field 39 of a thread's stat, counted after its name, which may
# hold spaces.
sample_cpus() {
    local pid=$1 tids=$2 deadline=$((SECONDS + $3)) tid stat
    local -a fields
    while ((SECONDS < deadline)); do
        for tid in ${tids}; do
            stat="$(<"/proc/${pid}/task/${tid}/stat")"
            read -r -a fields <<<"${stat##*) }"
            echo "${fields[36]}"
        done
        sleep 0.1
    done
}

# -- the run -------------------------------------------------------------------
fails=0
verdict() {
    if [[ $1 == true ]]; then
        printf '  PASS  %s\n' "$2"
    else
        printf '  FAIL  %s\n' "$2"
        fails=$((fails + 1))
    fi
}
check() {
    local ok=false
    if [[ $2 == "$3" ]]; then
        ok=true
    fi
    verdict "${ok}" "$1: ${2:-nothing} (want $3)"
}

declare -A machine_pid=() scratch=()
echo "starting ${unit}: ${MACHINES} machines in turn ..."
systemctl start "${unit}"
for ((k = 1; k <= MACHINES; k++)); do
    wait_for "${k}" "${DOCKER_UP}" "${BOOT_SECONDS}"
    machine_pid[${k}]="$(systemctl show -p MainPID --value "${unit}")"
    scratch[${k}]="$(stat -c '%i %W' "${jail}/root/scratch.img")"
    echo "machine ${k}: Firecracker ${machine_pid[${k}]}, scratch disk inode and birth ${scratch[${k}]}"

    if ((k == 2)); then
        pid=${machine_pid[${k}]}
        run_script "${BUSY_SCRIPT}" "${BUSY_SECONDS}"
        wait_for 1 SLOT-TEST-BUSY 30
        tids="$(vcpu_threads "${pid}")"
        samples="$(sample_cpus "${pid}" "${tids}" "$((BUSY_SECONDS - 2))")"
        wait_for 1 SLOT-TEST-BUSY-DONE 30
        affinity=''
        for tid in ${tids}; do
            affinity+="$(awk '$1 == "Cpus_allowed_list:" { print $2 }' "/proc/${pid}/task/${tid}/status") "
        done
        pit="$(pgrep -x "kvm-pit/${pid}" || true)"
        pit_cgroup="$(if [[ -n ${pit} ]]; then cat "/proc/${pit}/cgroup"; fi)"
        cgroup="$(<"/proc/${pid}/cgroup")"
    fi

    run_script "${MACHINE_SCRIPT}" "${k} ${MARKERS[*]}"
    wait_for 1 "SLOT-TEST-DONE ${k}" "${STEP_SECONDS}"
    if ((k < MACHINES)); then
        type_line exit
    fi
done
# A start by hand sets the unit's restart count to 0, so it counts this run's
# restarts alone (measured 2026-12-15 on systemd 262).
restarts="$(systemctl show -p NRestarts --value "${unit}")"
echo "stopping ${unit} ..."
systemctl stop "${unit}"
stopped="$(systemctl show -p ActiveState --value "${unit}")"

# -- verdicts ------------------------------------------------------------------
declare -A result=()
results="$(console_text | awk '$1 == "RESULT" { print $2, $3, $4, $5 }')"
while read -r k phase name value; do
    result["${k} ${phase} ${name}"]=${value}
done <<<"${results}"

echo
echo "machine after machine, on slot ${SLOT}:"
check "the unit's automatic restarts" "${restarts}" "$((MACHINES - 1))"
distinct="$(printf '%s\n' "${machine_pid[@]}" | sort -u | wc -l)"
check "Firecracker processes, one per machine" "${distinct}" "${MACHINES}"
distinct="$(printf '%s\n' "${scratch[@]}" | sort -u | wc -l)"
check "scratch disks, a new file per machine" "${distinct}" "${MACHINES}"
check "the unit once stopped" "${stopped}" inactive
ok=false
[[ ! -e ${jail} ]] && ok=true
verdict "${ok}" "the jail, scratch disk and all, is deleted"
ok=false
ip link show dev "${tap}" >/dev/null 2>&1 || ok=true
verdict "${ok}" "the tap ${tap} is deleted"

echo "nothing one machine wrote is in the next:"
# got K PHASE NAME: what machine K reported for NAME before or after writing.
got() {
    local key="$1 $2 $3"
    printf '%s\n' "${result["${key}"]:-}"
}
for ((k = 1; k <= MACHINES; k++)); do
    for marker in "${MARKERS[@]}"; do
        value="$(got "${k}" before "marker:${marker}")"
        check "machine ${k} before writing, ${marker}" "${value}" absent
        value="$(got "${k}" after "marker:${marker}")"
        check "machine ${k} after writing, ${marker}" "${value}" present
    done
    for name in images build-cache; do
        value="$(got "${k}" before "${name}")"
        check "machine ${k} before writing, ${name}" "${value}" 0
        value="$(got "${k}" after "${name}")"
        ok=false
        [[ ${value:-0} -gt 0 ]] && ok=true
        verdict "${ok}" "machine ${k} after writing, ${name}: ${value:-nothing} (want more than 0)"
    done
done

echo "the vCPU threads run only on the slice's CPUs (${CI_CPUS}):"
check "machine 2's cgroup" "${cgroup}" "0::/${SLICE}/${unit}"
threads="$(wc -w <<<"${tids}")"
check "machine 2's vCPU threads" "${threads}" "${vcpus}"
for allowed in ${affinity}; do
    check "a vCPU thread's allowed CPUs" "${allowed}" "${CI_CPUS}"
done
declare -A ci_cpu=()
cpus="$(expand_cpus "${CI_CPUS}")"
for cpu in ${cpus}; do
    ci_cpu[${cpu}]=1
done
outside=0 count=0
for cpu in ${samples}; do
    count=$((count + 1))
    [[ -n ${ci_cpu[${cpu}]:-} ]] || outside=$((outside + 1))
done
seen="$(tr ' ' '\n' <<<"${samples}" | sort -n -u | paste -s -d ,)"
ok=false
((count > 0 && outside == 0)) && ok=true
verdict "${ok}" "${count} samples of the busy vCPU threads, ${outside} outside the slice; CPUs seen: ${seen}"
echo "  note  kvm-pit/${pid}, the kernel's timer thread for the machine: ${pit:-none}${pit_cgroup:+ in ${pit_cgroup}}"

echo "the slice's limits, as the kernel holds them:"
slice_dir="/sys/fs/cgroup/${SLICE}"
check "cpuset.cpus" "$(<"${slice_dir}/cpuset.cpus")" "${CI_CPUS}"
check "cpu.weight" "$(<"${slice_dir}/cpu.weight")" "${CPU_WEIGHT}"
memory_max="$(numfmt --from=iec "${MEMORY_MAX}")"
io_read_max="$(numfmt --from=iec "${IO_READ_MAX}")"
io_write_max="$(numfmt --from=iec "${IO_WRITE_MAX}")"
check "memory.max" "$(<"${slice_dir}/memory.max")" "${memory_max}"
check "memory.swap.max" "$(<"${slice_dir}/memory.swap.max")" 0
check "pids.max" "$(<"${slice_dir}/pids.max")" "${TASKS_MAX}"
io="$(<"${slice_dir}/io.max")"
want_io="rbps=${io_read_max} wbps=${io_write_max}"
io_disks="$(wc -l <<<"${io}")"
ok=false
[[ ${io_disks} -eq 1 && ${io} == *" ${want_io} "* ]] && ok=true
verdict "${ok}" "io.max: ${io:-nothing} (want one disk with ${want_io})"

echo
date --iso-8601=seconds
if ((fails > 0)); then
    echo "${fails} check(s) FAILED"
    exit 1
fi
echo "all checks passed"
