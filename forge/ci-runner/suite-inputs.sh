#!/bin/bash
# The suite's inputs disk (forge/ci-runner/README.md, "The suite's inputs
# disk"; tasks plan#4611, plan#4453).
#
# Until the local copies (plan#4458), a job machine can fetch none of CI's
# inputs.  So the suite runs in one from a read-only disk this builds on this
# host, for one commit, holding what CI's test job would download:
#
#   shekel/        a depth-1 clone of the commit, as CI's checkout makes, its
#                  origin the repository this checkout's names
#   bin/           the uv the commit's Dockerfile pins, which install-lock runs,
#                  and the gitleaks the forge's secret check pins, whose tests
#                  run it
#   python/        uv's Python for the commit's .python-version
#   uv-cache/      uv's cache once `uv sync --locked` has run: every package the
#                  lock pins, psycopg-c (its source-only C driver) built
#   images/*.tar   each image the suite runs, by the reference the commit gives
#   suite-job.sh   the job a machine runs from the disk
#   inputs.txt     the commit, uv's and Python's versions, and each image
#
# The sync runs in a container of the commit's own root disk (its Dockerfile's
# guest-root), at the paths suite-job.sh copies to: psycopg-c is built with the
# root disk's own compiler and libpq, and nothing in uv's cache or Python names
# a path the machine does not have.  The images come through the rootless
# daemon's containerd, in a namespace of their own, and each keeps its index
# digest, so docker load in a machine names it as the commit does.  An image
# the suite runs that is not here cannot be pulled in a sealed machine: its
# tests fail or skip, which the run's report shows.
#
# It writes OUT_DIR/suite-inputs-<sha256>.ext4 and prints that path.  It uses
# only the rootless daemon (build.sh).
#
# Usage: suite-inputs.sh COMMIT OUT_DIR

set -euo pipefail
shopt -s inherit_errexit

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly here
# shellcheck source=build.sh
source "${here}/build.sh"

readonly NAMESPACE=shekel-ci-inputs
# The images that no code of the commit names in one place: the stub upstream
# test_shared_nginx_runtime.py runs, by tag.  The rest are read from the commit.
readonly LITERAL_IMAGES=(python:3.14-alpine)

die() {
    printf 'suite-inputs: %s\n' "$*" >&2
    exit 1
}

# full_ref REF: REF as containerd names it, Docker Hub's under docker.io.
full_ref() {
    local ref=$1 first=${1%%/*}
    if [[ ${ref} != */* ]]; then
        ref=docker.io/library/${ref}
    elif [[ ${first} != *.* && ${first} != *:* && ${first} != localhost ]]; then
        ref=docker.io/${ref}
    fi
    printf '%s\n' "${ref}"
}

# The work directory, the guest-root image's tag and whether images were pulled,
# global so the EXIT trap can read them.
work=''
guest_tag=''
pulled=false
cleanup() {
    local listed
    local -a refs=()
    set +e
    if [[ -n ${guest_tag} ]]; then
        rootless_docker image rm --force "${guest_tag}" >/dev/null
    fi
    if [[ ${pulled} == true ]]; then
        listed="$(ctr_images ls --quiet)"
        [[ -z ${listed} ]] || mapfile -t refs <<<"${listed}"
        if [[ ${#refs[@]} -gt 0 ]]; then
            ctr_images rm --sync "${refs[@]}" >/dev/null
        fi
    fi
    if [[ -n ${work} ]]; then
        rm -rf "${work}"
    fi
}

ctr_images() {
    ctr --address "${containerd}" --namespace "${NAMESPACE}" images "$@"
}

[[ $# -eq 2 ]] || {
    echo "usage: $0 COMMIT OUT_DIR" >&2
    exit 2
}
repo="$(git -C "${here}" rev-parse --show-toplevel)"
commit="$(git -C "${repo}" rev-parse --verify --end-of-options "$1^{commit}")" \
    || die "$1 names no commit of ${repo}"
out=$2
check_rootless_daemon
containerd=${XDG_RUNTIME_DIR:?}/docker/containerd/containerd.sock
[[ -S ${containerd} ]] || die "no containerd socket at ${containerd}: is the rootless daemon running?"
readonly repo commit out containerd

mkdir -p "${out}"
work="$(mktemp -d "${out}/.suite-inputs.XXXXXX")"
trap cleanup EXIT
disk=${work}/disk
mkdir -p "${disk}/bin" "${disk}/python" "${disk}/uv-cache" "${disk}/images"

echo "the commit: ${commit}"
git init --quiet "${disk}/shekel"
git -C "${disk}/shekel" fetch --quiet --depth 1 "file://${repo}" "${commit}"
git -C "${disk}/shekel" checkout --quiet --detach FETCH_HEAD
# CI's checkout names the repository it came from, which a test reads
# (tests/test_deploy/test_image_supply_chain/test_image_signing.py).
origin="$(git -C "${repo}" remote get-url origin)"
git -C "${disk}/shekel" remote add origin "${origin}"
# The commit's job, and the paths it copies to, which the sync below uses.
job=${disk}/shekel/forge/ci-runner/suite-job.sh
[[ -f ${job} ]] || die "${commit} has no forge/ci-runner/suite-job.sh"
# shellcheck source=suite-job.sh
source "${job}"

echo "the Dockerfile's uv ..."
rootless_docker buildx build --quiet --target uv --output "type=local,dest=${work}/uv-stage" "${disk}/shekel" >/dev/null
mv "${work}/uv-stage/uv" "${disk}/bin/uv"

echo "the forge's gitleaks ..."
"${disk}/shekel/forge/gitea/secret-check/install-gitleaks.sh" "${disk}/bin"

echo "the commit's root disk, as a container, syncs the lock ..."
guest_tag=shekel-ci-guest-root:${commit}
rootless_docker buildx build --quiet --target guest-root --load --tag "${guest_tag}" \
    "${disk}/shekel/forge/ci-runner" >/dev/null
# The sync's output goes to stderr; stdout carries the commit's own images: the
# test database's base, and the services of docker-compose.yml the tests run.
# shellcheck disable=SC2016 # expanded by the container's bash, from its arguments
images="$(rootless_docker run --rm --user 0 --workdir "${WORK_DIR}" \
    --mount "type=bind,src=${disk}/shekel,dst=${WORK_DIR}" \
    --mount "type=bind,src=${disk}/bin,dst=${BIN_DIR},readonly" \
    --mount "type=bind,src=${disk}/python,dst=${UV_PYTHON}" \
    --mount "type=bind,src=${disk}/uv-cache,dst=${UV_CACHE}" \
    --env "UV_CACHE_DIR=${UV_CACHE}" --env "UV_PYTHON_INSTALL_DIR=${UV_PYTHON}" \
    --env UV_PYTHON_PREFERENCE=only-managed --env PYTHONDONTWRITEBYTECODE=1 \
    "${guest_tag}" bash -c '
        set -euo pipefail
        "$1" sync --locked >&2
        .venv/bin/python - <<EOF
from scripts.build_test_db_image import _BASE_IMAGE
from tests.test_deploy._compose import service
print(_BASE_IMAGE)
for name in ("db", "valkey", "nginx"):
    print(service(name)["image"])
EOF
    ' bash "${BIN_DIR}/uv")"
rm -rf "${disk}/shekel/.venv"
left="$(git -C "${disk}/shekel" status --porcelain --ignored)"
[[ -z ${left} ]] || die "the sync left files in the clone: ${left}"

echo "the images ..."
uv_version="$("${disk}/bin/uv" --version)"
pythons="$(find "${disk}/python" -mindepth 1 -maxdepth 1 -name 'cpython-*' -printf '%f\n' | sort | paste -s -d ' ')"
printf 'commit %s\nuv %s\npython %s\n' "${commit}" "${uv_version}" "${pythons}" >"${disk}/inputs.txt"
pulled=true
n=0
while read -r image; do
    [[ -n ${image} ]] || continue
    ref="$(full_ref "${image}")"
    ctr_images pull --platform linux/amd64 "${ref}" >/dev/null
    ctr_images export --platform linux/amd64 "${disk}/images/${n}.tar" "${ref}"
    printf 'image %s images/%s.tar\n' "${ref}" "${n}" >>"${disk}/inputs.txt"
    n=$((n + 1))
done < <(printf '%s\n' "${images}" "${LITERAL_IMAGES[@]}")

cp "${job}" "${disk}/suite-job.sh"
cat "${disk}/inputs.txt"

# The disk is attached read-only, so it has no journal and no blocks reserved
# for root, as the root disk (the Dockerfile's rootfs-pack).
used_kib="$(du -sk "${disk}" | cut -f 1)"
entries="$(find "${disk}" | wc -l)"
mkfs.ext4 -q -d "${disk}" -L shekel-inputs -O ^has_journal -m 0 -N "$((entries + 4096))" \
    "${work}/suite-inputs.ext4" "$((used_kib * 5 / 4 + 65536))k"
name_by_sha256 "${work}/suite-inputs.ext4" "${out}"
