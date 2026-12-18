#!/bin/bash
# Build one target of forge/ci-runner/Dockerfile on the rootless Docker daemon
# and write each file it exports to OUT_DIR, named by its sha256:
#
#   build.sh firecracker OUT_DIR   firecracker-<sha256>, jailer-<sha256>
#   build.sh gitea-runner OUT_DIR  gitea-runner-<sha256>
#   build.sh kernel OUT_DIR        vmlinux-<sha256>
#   build.sh rootfs OUT_DIR        rootfs-<sha256>.ext4
#
# The root disk trusts the authority of the server of CI's inputs, which
# forge/ci-inputs/install.sh apply makes on this host, so that comes first.
# It refuses any other daemon: the system daemon runs production.  Installing
# what it writes takes root, and is the runbook's (README.md).  suite-inputs.sh
# sources this file for rootless_docker, check_rootless_daemon and
# name_by_sha256.

set -euo pipefail

# The authority the server of CI's inputs ends TLS with, as install.sh puts it
# in place (its CERTIFICATE), beside the server's own key, which no build reads.
readonly INPUTS_AUTHORITY=/etc/shekel-ci-inputs/certificate/ca.crt

# The rootless daemon, which every docker call here names.  Nothing exports
# DOCKER_HOST: an exported value would reach whatever else the caller runs, and
# scripts/test.sh reads it (tests/test_scripts/test_script_env_namespace.py).
rootless_host="unix://${XDG_RUNTIME_DIR:?}/docker.sock"
readonly rootless_host

# rootless_docker ARG...: docker on the rootless daemon, its plugins included.
rootless_docker() {
    docker --host "${rootless_host}" "$@"
}

# check_rootless_daemon: refuse unless the rootless daemon is running.
check_rootless_daemon() {
    local security
    security="$(docker --host "${rootless_host}" info \
        --format '{{range .SecurityOptions}}{{println .}}{{end}}')" || security=''
    if ! grep -qx 'name=rootless' <<<"${security}"; then
        echo "$0: ${rootless_host} is not a running rootless daemon;" \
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
    local target out here file contexts=()
    [[ $# -eq 2 ]] || build_usage
    target=$1
    out=$2
    case "${target}" in
        firecracker | gitea-runner | kernel | rootfs) ;;
        *) build_usage ;;
    esac

    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    check_rootless_daemon
    mkdir -p "${out}"
    staging="$(mktemp -d "${out}/.${target}.XXXXXX")"
    trap 'rm -rf "${staging}"' EXIT
    # The authority alone is the build's context inputs-certificate.
    if [[ ${target} == rootfs ]]; then
        if [[ ! -f ${INPUTS_AUTHORITY} ]]; then
            echo "$0: no ${INPUTS_AUTHORITY}: run forge/ci-inputs/install.sh apply first" >&2
            exit 2
        fi
        mkdir "${staging}/.authority"
        cp "${INPUTS_AUTHORITY}" "${staging}/.authority/ca.crt"
        contexts=(--build-context "inputs-certificate=${staging}/.authority")
    fi
    rootless_docker buildx build --target "${target}" "${contexts[@]}" \
        --output "type=local,dest=${staging}/out" "${here}"

    for file in "${staging}"/out/*; do
        name_by_sha256 "${file}" "${out}"
    done
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    build_main "$@"
fi
