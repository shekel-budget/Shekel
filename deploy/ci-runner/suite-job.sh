#!/bin/bash
# The test job a job machine runs from the suite's inputs disk
# (deploy/ci-runner/README.md, "The suite's inputs disk"; tasks plan#4611,
# plan#4453).  suite-inputs.sh puts it on the disk, and sources it for the
# paths below.
#
# It stands in for CI's test job (.github/workflows/ci.yml, `test`) until that
# job runs in a machine through Gitea (plan#4378), and takes from the disk what
# the job would download:
#   images   docker load of each image the suite runs, each keeping the name
#            and digest the commit gives it;
#   copy     the checkout, uv, gitleaks, uv's Python and uv's cache, from the
#            disk to the runner's home on the scratch disk;
#   install  uv sync --locked, offline, as install-lock runs it;
#   test     scripts/test.sh as ci.yml's step 7 runs it; then, as steps 7b and
#            7c do, the audit-trigger benchmarks on shard 0 and the rehearsal
#            kit's cluster tests on shard 3.  With no shard given, the whole
#            suite runs, and both of those.
# Every step but images runs as the runner, through shekel-as-runner, with
# CI=true as Gitea sets it on every job, and uv kept offline.  Each step prints
# its seconds and status, and the job stops at the first that fails.  Its last
# line is its status:
#   SUITE-STEP NAME SECONDS STATUS
#   SUITE-EXIT STATUS
#
# Usage, as root on a machine's console, with the inputs disk mounted at DIR:
#   bash DIR/suite-job.sh DIR [INDEX/TOTAL]

set -euo pipefail
shopt -s inherit_errexit

# Where the job keeps what it copies: the runner's home, on the scratch disk
# (init.sh).  uv's cache and Python are where uv looks for them unasked, as on
# GitHub's runner, where every later uv call finds them there.
readonly RUNNER_HOME=/home/runner
readonly WORK_DIR=${RUNNER_HOME}/work/shekel
readonly BIN_DIR=${RUNNER_HOME}/.local/bin
readonly UV_CACHE=${RUNNER_HOME}/.cache/uv
readonly UV_PYTHON=${RUNNER_HOME}/.local/share/uv/python

# step NAME COMMAND...: run COMMAND, print its seconds and status, and end the
# job with that status if it failed.
step() {
    local name=$1 start=${EPOCHREALTIME} status=0 seconds
    shift
    "$@" || status=$?
    seconds="$(awk -v a="${start}" -v b="${EPOCHREALTIME}" 'BEGIN { printf "%.1f", b - a }')"
    printf 'SUITE-STEP %s %s %s\n' "${name}" "${seconds}" "${status}"
    if ((status != 0)); then
        printf 'SUITE-EXIT %s\n' "${status}"
        exit "${status}"
    fi
}

load_images() {
    local tar
    for tar in "$1"/images/*.tar; do
        docker load --quiet --input "${tar}"
    done
}

copy_inputs() {
    local inputs=$1
    mkdir -p "$(dirname "${WORK_DIR}")" "${BIN_DIR}" "$(dirname "${UV_CACHE}")" "$(dirname "${UV_PYTHON}")"
    cp -R --preserve=mode,timestamps "${inputs}/shekel" "${WORK_DIR}"
    cp --preserve=mode,timestamps "${inputs}"/bin/* "${BIN_DIR}/"
    cp -R --preserve=mode,timestamps "${inputs}/python" "${UV_PYTHON}"
    cp -R --preserve=mode,timestamps "${inputs}/uv-cache" "${UV_CACHE}"
}

# install-lock's sync (.github/actions/install-lock), from the copied cache.
install_lock() {
    UV_PYTHON_PREFERENCE=only-managed "${BIN_DIR}/uv" sync --locked
}

# ci.yml's step 7, on a shard or on the whole suite.
run_suite() {
    if [[ -n $1 ]]; then
        SHEKEL_TEST_SHARD=$1 ./scripts/test.sh -n logical -m "" --tb=short -q --durations=25
    else
        ./scripts/test.sh -n logical -m "" --tb=short -q --durations=25
    fi
}

# ci.yml's step 7b.
run_benchmarks() {
    ./scripts/test.sh tests/test_performance -q -n 0 -p no:randomly --override-ini=addopts=
}

# ci.yml's step 7c.
run_rehearsal() {
    pytest tools/rehearsal -c /dev/null -q -m cluster
}

# The runner's half: everything after the images.
as_runner() {
    local inputs=$1 shard=$2 index=''
    if [[ -n ${shard} ]]; then
        [[ ${shard} =~ ^([0-9]+)/[1-9][0-9]*$ ]] || {
            echo "suite-job: a shard is INDEX/TOTAL, not ${shard}" >&2
            exit 2
        }
        index=${BASH_REMATCH[1]}
    fi
    export CI=true UV_OFFLINE=1
    step copy copy_inputs "${inputs}"
    cd "${WORK_DIR}"
    step install install_lock
    export PATH="${WORK_DIR}/.venv/bin:${BIN_DIR}:${PATH}"
    step test run_suite "${shard}"
    if [[ -z ${index} || ${index} == 0 ]]; then
        step benchmarks run_benchmarks
    fi
    if [[ -z ${index} || ${index} == 3 ]]; then
        step rehearsal run_rehearsal
    fi
    printf 'SUITE-EXIT 0\n'
}

job_main() {
    if [[ ${1:-} == --as-runner ]]; then
        as_runner "$2" "${3:-}"
        return
    fi
    if [[ $# -lt 1 || $# -gt 2 ]]; then
        echo "usage: $0 DIR [INDEX/TOTAL]" >&2
        exit 2
    fi
    if [[ ${EUID} -ne 0 ]]; then
        echo "suite-job: run as root on the machine's console" >&2
        exit 2
    fi
    step images load_images "$1"
    exec shekel-as-runner bash "${BASH_SOURCE[0]}" --as-runner "$1" "${2:-}"
}

# suite-inputs.sh sources this file for the paths above.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    job_main "$@"
fi
