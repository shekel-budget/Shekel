#!/bin/bash
# The job machine's first process (deploy/ci-runner/README.md).
#
# The kernel mounts the read-only root disk and /dev, then starts this with no
# PATH.  It mounts the rest, formats the blank scratch disk and puts every path
# a job writes on it, and starts Docker.  Then a slot's machine runs Gitea's
# runner for one job: the slot hands it the runner's registration on a
# read-only drive and names that drive on the kernel command line,
# shekel.runner=/dev/vdX (slot.sh).  A machine booted without one, by hand or
# by a test, gives the serial console a shell instead.  When the runner or the
# shell ends, or any step fails, it powers the machine off, and the host
# deletes the scratch disk, so nothing a job writes outlives its machine
# (ruling plan#4430).
#
# Bash as the first process reaps the orphans the kernel hands it, both while
# it waits on a child and while one runs in the foreground (measured
# 2026-12-14 in a PID namespace of its own), so no other init is needed.

set -Eeuo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export HOME=/root

# Firecracker attaches the root disk first, as vda, and the other disks in the
# order the machine's config lists them: the scratch disk comes next.
readonly scratch_disk=/dev/vdb

# reboot=k on the kernel command line makes a reboot end Firecracker.  The
# reset drops whatever the serial console has yet to send, so the console's
# last lines, a failure's among them, get a second to reach the host first.
power_off() {
    sleep 1
    echo b >/proc/sysrq-trigger
}

fail() {
    echo "shekel-init: $*; powering off" >&2
    power_off
    exit 1
}
trap 'fail "line ${LINENO} failed"' ERR

mount -t proc -o nosuid,nodev,noexec proc /proc
mount -t sysfs -o nosuid,nodev,noexec sysfs /sys
mount -t cgroup2 -o nosuid,nodev,noexec cgroup2 /sys/fs/cgroup
mount -t tmpfs -o nosuid,nodev,mode=0755 run /run
mkdir /dev/pts /dev/shm
mount -t devpts -o nosuid,noexec,gid=5,mode=0620,ptmxmode=0666 devpts /dev/pts
# The kernel's devtmpfs has no /dev/fd, which udev makes on a full system, and
# bash's process substitution opens /dev/fd/N: scripts/test.sh's start stops
# without it (measured 2026-12-15).
ln -s /proc/self/fd /dev/fd
ln -s fd/0 /dev/stdin
ln -s fd/1 /dev/stdout
ln -s fd/2 /dev/stderr
mount -t tmpfs -o nosuid,nodev,mode=1777 shm /dev/shm
ip link set lo up

# The scratch disk is a new sparse file, so it reads as zeros and mkfs.ext4
# need not write them.  A disk already holding a filesystem is the wrong disk.
# It has no journal: nothing on it is kept past power-off.
if blkid -p "${scratch_disk}" >/dev/null; then
    fail "${scratch_disk} is not blank"
fi
mkfs.ext4 -q -O ^has_journal -E assume_storage_prezeroed=1 -m 0 "${scratch_disk}"
mount -o noatime "${scratch_disk}" /scratch
mkdir -m 0710 /scratch/docker
mkdir -m 1777 /scratch/tmp /scratch/var-tmp
mkdir -m 0700 /scratch/root
install -d -o runner -g runner -m 0700 /scratch/runner
mount --bind /scratch/docker /var/lib/docker
mount --bind /scratch/tmp /tmp
mount --bind /scratch/var-tmp /var/tmp
mount --bind /scratch/root /root
mount --bind /scratch/runner /home/runner

# dockerd runs its own containerd, under /var/lib/docker, and logs warnings
# and errors to the console (daemon.json).
dockerd &
timeout 60 bash -c 'until docker info >/dev/null 2>&1; do sleep 0.2; done'

runner_drive=''
read -r -a boot_args </proc/cmdline
for arg in "${boot_args[@]}"; do
    case ${arg} in
        shekel.runner=*) runner_drive=${arg#*=} ;;
        *) ;;
    esac
done

# The runner account is in docker, as GitHub's is, and its home, which holds
# its registration and every job's workspace, is on the scratch disk.  The
# runner takes one job (its registration is ephemeral, and --once), reports it
# to Gitea and exits.  It runs in the environment shekel-as-runner gives every
# job (as-runner.sh).
if [[ -n ${runner_drive} ]]; then
    [[ -b ${runner_drive} ]] || fail "shekel.runner names ${runner_drive}, not a disk"
    tar -x -f "${runner_drive}" -C /home/runner --no-same-owner --no-same-permissions .runner
    chown runner:runner /home/runner/.runner
    chmod 0600 /home/runner/.runner
    echo 'shekel-init: Docker is up; the runner takes one job'
    cd /home/runner
    shekel-as-runner gitea-runner daemon --once --config /etc/gitea-runner/config.yaml \
        || fail "the runner exited with status $?"
    echo 'shekel-init: the runner has exited'
    power_off
    exit 0
fi

echo 'shekel-init: Docker is up; exiting this shell powers the machine off'
setsid --ctty --wait bash --login <>/dev/ttyS0 >&0 2>&0 || true
power_off
