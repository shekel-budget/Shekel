#!/bin/bash
# The job machine's first process (forge/ci-runner/README.md).
#
# The kernel mounts the read-only root disk and /dev, then starts this with no
# PATH.  It mounts the rest, formats the blank scratch disk and puts every path
# a job writes on it, and starts Docker.  Then it does the one thing its host
# handed it, named on the kernel command line (slot.sh):
#   - a slot's machine runs Gitea's runner for one job.  The runner's
#     registration is on a read-only drive, shekel.runner=/dev/vdX.
#   - an image build's machine has no runner.  It builds the app image from the
#     source on a read-only drive and writes it to a blank one
#     (app-image.sh): shekel.source=/dev/vdX, shekel.archive=/dev/vdY,
#     shekel.image=NAME:TAG and shekel.builder=URI.
#   - a machine handed neither, by hand or by a test, gives the serial console
#     a shell.
# The command line also names the server of CI's inputs,
# shekel.inputs=http://ADDRESS:PORT, through which every download goes, and the
# plan tracker's CI door, shekel.plan_door=http://ADDRESS:PORT, which the jobs
# are told (network.sh machine-config).  When the runner, the build or the shell
# ends, or any step fails, it powers the machine off, and the host deletes the
# scratch disk, so nothing a job writes outlives its machine (ruling plan#4430)
# but the image a build was asked for.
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
# What this machine's boot adds to a job's environment, one NAME=VALUE a line,
# which shekel-as-runner reads (as-runner.sh).
readonly job_env=/run/shekel-ci/job.env
# The settings an image build's steps take as BuildKit secrets, each file the
# secret of its name (the Dockerfile's RUN mounts; scripts/build_app_image.sh).
readonly build_secrets=/run/shekel-ci/build-secrets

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

runner_drive=''
source_drive=''
archive_drive=''
image=''
builder=''
inputs=''
plan_door=''
read -r -a boot_args </proc/cmdline
for arg in "${boot_args[@]}"; do
    case ${arg} in
        shekel.runner=*) runner_drive=${arg#*=} ;;
        shekel.source=*) source_drive=${arg#*=} ;;
        shekel.archive=*) archive_drive=${arg#*=} ;;
        shekel.image=*) image=${arg#*=} ;;
        shekel.builder=*) builder=${arg#*=} ;;
        shekel.inputs=*) inputs=${arg#*=} ;;
        shekel.plan_door=*) plan_door=${arg#*=} ;;
        *) ;;
    esac
done

# The server of CI's inputs answers in the place of every site a job's inputs
# come from, which a machine cannot reach (ruling plan#4457), and its TLS ends
# with an authority the root disk trusts (the Dockerfile).  Docker pulls
# through it.  A job's tools are given it as Gitea's runner gives a job its
# own proxy, in both spellings (its internal/app/run/proxy.go, read at v6.2.0):
# every other address a machine reaches is on the server's own, the CI
# address, and is reached directly, Gitea's for a checkout among them.  An
# image build's steps get it as a secret, whose whole content a step's
# variable takes, so its file has no line end.  uv's settings and the trust
# bundle are the machine's own, so a build's uv trusts what a job's does.
job_vars=()
docker_proxy=()
if [[ -n ${inputs} ]]; then
    ci_address=${inputs#http://}
    ci_address=${ci_address%:*}
    direct="localhost,127.0.0.1,::1,${ci_address}"
    install -d -m 0755 "${build_secrets}"
    job_vars+=("HTTPS_PROXY=${inputs}" "https_proxy=${inputs}"
        "NO_PROXY=${direct}" "no_proxy=${direct}"
        "SHEKEL_CI_BUILD_SECRETS=${build_secrets}")
    printf '%s' "${inputs}" >"${build_secrets}/inputs-proxy"
    ln -s /etc/uv/uv.toml "${build_secrets}/uv-settings"
    ln -s /etc/ssl/certs/ca-certificates.crt "${build_secrets}/certificates"
    docker_proxy=(--https-proxy "${inputs}")
fi

# Where a job asks the plan tracker's CI door, told by the machine, so the
# door's client never guesses which forge runs it (tools/ci/plan_door.py; ruling
# plan#4982).  It stands whether or not the machine is told of CI's inputs.
if [[ -n ${plan_door} ]]; then
    job_vars+=("SHEKEL_CI_PLAN_DOOR=${plan_door}")
fi
if ((${#job_vars[@]} > 0)); then
    install -d -m 0755 "${job_env%/*}"
    printf '%s\n' "${job_vars[@]}" >"${job_env}"
fi

# dockerd runs its own containerd, under /var/lib/docker, and logs warnings
# and errors to the console (daemon.json).
dockerd "${docker_proxy[@]}" &
timeout 60 bash -c 'until docker info >/dev/null 2>&1; do sleep 0.2; done'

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

if [[ -n ${source_drive} ]]; then
    for drive in "${source_drive}" "${archive_drive}"; do
        [[ -b ${drive} ]] || fail "an image build's drive is '${drive}', not a disk"
    done
    echo 'shekel-init: Docker is up; the app image is built'
    shekel-app-image "${source_drive}" "${archive_drive}" "${image}" "${builder}" \
        || fail "the image build exited with status $?"
    echo 'shekel-init: the image is on its drive'
    power_off
    exit 0
fi

echo 'shekel-init: Docker is up; exiting this shell powers the machine off'
setsid --ctty --wait bash --login <>/dev/ttyS0 >&0 2>&0 || true
power_off
