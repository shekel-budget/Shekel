#!/bin/bash
# Run a command as the job machine's runner account, in the environment every
# job gets.  Installed in the root disk as /usr/local/sbin/shekel-as-runner
# (forge/ci-runner/README.md).  init.sh starts Gitea's runner through it, and a
# command run through it on a machine's console, by hand or by a test, sees what
# a job run by the runner sees.
#
# The environment is the one a job on GitHub's runner reads, as far as Shekel's
# jobs read it: the account's names and home, a PATH, and XDG_RUNTIME_DIR, the
# directory a login session has there, which this makes on its first use.
# scripts/test.sh's cluster puts its socket in it (scripts/private_cluster.py).
# Beside them, what the machine's boot adds (init.sh): the server of CI's
# inputs as the proxy, where an image build's settings are, and the address of
# the plan tracker's CI door.  Nothing else of the caller's environment is
# passed.  The working directory is the caller's.
#
# Usage, as root: shekel-as-runner COMMAND [ARG]...

set -euo pipefail

readonly RUNNER=runner
# What the machine's boot adds, one NAME=VALUE a line; absent when its slot
# named neither the server of CI's inputs nor the plan tracker's CI door.
readonly BOOT_ENV=/run/shekel-ci/job.env

if [[ $# -eq 0 ]]; then
    echo "usage: $0 COMMAND [ARG]..." >&2
    exit 2
fi

runtime_dir="/run/user/$(id -u "${RUNNER}")"
install -d -o "${RUNNER}" -g "${RUNNER}" -m 0700 "${runtime_dir}"
boot_env=()
if [[ -f ${BOOT_ENV} ]]; then
    mapfile -t boot_env <"${BOOT_ENV}"
fi
exec setpriv --reuid="${RUNNER}" --regid="${RUNNER}" --init-groups -- \
    env -i HOME="/home/${RUNNER}" USER="${RUNNER}" LOGNAME="${RUNNER}" SHELL=/bin/bash \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    XDG_RUNTIME_DIR="${runtime_dir}" "${boot_env[@]}" "$@"
