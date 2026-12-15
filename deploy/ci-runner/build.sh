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
# what it writes takes root, and is the runbook's (README.md).

set -euo pipefail

usage() {
    echo "usage: $0 firecracker|gitea-runner|kernel|rootfs OUT_DIR" >&2
    exit 2
}

[[ $# -eq 2 ]] || usage
target=$1
out=$2
case "${target}" in
    firecracker | gitea-runner | kernel | rootfs) ;;
    *) usage ;;
esac

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export DOCKER_HOST="unix://${XDG_RUNTIME_DIR:?}/docker.sock"
security="$(docker info --format '{{range .SecurityOptions}}{{println .}}{{end}}')" || security=''
if ! grep -qx 'name=rootless' <<<"${security}"; then
    echo "$0: ${DOCKER_HOST} is not a running rootless daemon;" \
        'start yours with: systemctl --user start docker.service' >&2
    exit 2
fi

mkdir -p "${out}"
staging="$(mktemp -d "${out}/.${target}.XXXXXX")"
trap 'rm -rf "${staging}"' EXIT
docker buildx build --target "${target}" --output "type=local,dest=${staging}" "${here}"

for file in "${staging}"/*; do
    name="$(basename "${file}")"
    stem="${name%%.*}"
    sum="$(sha256sum "${file}" | cut -d ' ' -f 1)"
    named="${out}/${stem}-${sum}${name#"${stem}"}"
    mv "${file}" "${named}"
    echo "${named}"
done
