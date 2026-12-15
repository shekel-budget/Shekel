#!/bin/bash
# Build one target of deploy/ci-runner/Dockerfile on the rootless Docker daemon
# and write each file it exports to OUT_DIR, named by its sha256:
#
#   build.sh firecracker OUT_DIR   firecracker-<sha256>, jailer-<sha256>
#   build.sh gitea-runner OUT_DIR  gitea-runner-<sha256>
#   build.sh kernel OUT_DIR        vmlinux-<sha256>
#   build.sh rootfs OUT_DIR        rootfs-<sha256>.ext4
#
# It refuses any other daemon: the system daemon runs production.  Installing
# what it writes takes root, and is the runbook's (README.md).  suite-inputs.sh
# sources this file for use_rootless_daemon and name_by_sha256.

set -euo pipefail

# use_rootless_daemon: point DOCKER_HOST at the rootless daemon, or refuse.
use_rootless_daemon() {
    local security
    export DOCKER_HOST="unix://${XDG_RUNTIME_DIR:?}/docker.sock"
    security="$(docker info --format '{{range .SecurityOptions}}{{println .}}{{end}}')" || security=''
    if ! grep -qx 'name=rootless' <<<"${security}"; then
        echo "$0: ${DOCKER_HOST} is not a running rootless daemon;" \
            'start yours with: systemctl --user start docker.service' >&2
        exit 2
    fi
}

# name_by_sha256 FILE DIR: move FILE into DIR as <stem>-<sha256><rest>, where
# its stem ends at the first dot, and print the new path.  Its locals are named
# apart from its callers' read-only globals, which a local cannot shadow.
name_by_sha256() {
    local named_file=$1 named_dir=$2 name stem sum named
    name="$(basename "${named_file}")"
    stem="${name%%.*}"
    sum="$(sha256sum "${named_file}" | cut -d ' ' -f 1)"
    named="${named_dir}/${stem}-${sum}${name#"${stem}"}"
    mv "${named_file}" "${named}"
    echo "${named}"
}

build_usage() {
    echo "usage: $0 firecracker|gitea-runner|kernel|rootfs OUT_DIR" >&2
    exit 2
}

# The build's staging directory, global so the EXIT trap can read it.
staging=''

build_main() {
    local target out here file
    [[ $# -eq 2 ]] || build_usage
    target=$1
    out=$2
    case "${target}" in
        firecracker | gitea-runner | kernel | rootfs) ;;
        *) build_usage ;;
    esac

    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    use_rootless_daemon
    mkdir -p "${out}"
    staging="$(mktemp -d "${out}/.${target}.XXXXXX")"
    trap 'rm -rf "${staging}"' EXIT
    docker buildx build --target "${target}" --output "type=local,dest=${staging}" "${here}"

    for file in "${staging}"/*; do
        name_by_sha256 "${file}" "${out}"
    done
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    build_main "$@"
fi
