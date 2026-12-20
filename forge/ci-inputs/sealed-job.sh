#!/bin/bash
# What job-test.sh's job does in its machine beside CI's own steps (task plan#4722): it asks the
# server of CI's inputs for each altered copy alter.sh made, by the client that fetches its kind, and
# for two things the server must refuse.  It prints what each client said, and a line for each that
# job-test.sh judges:
#
#   RESULT altered_CLIENT refused   the client failed, saying the bytes are not the ones pinned
#                         accepted  it took them
#                         failed    it failed in some other way, which shows nothing
#   RESULT ADDRESS STATUS           the server's answer
#
# Usage, in a checkout, once install-lock has run: sealed-job.sh RUN WHEEL IMAGE COMMIT BASE PACKAGE
#   RUN, WHEEL, COMMIT and PACKAGE as alter.sh was given them, IMAGE the altered image's true digest,
#   and BASE the image whose apt installs PACKAGE

set -euo pipefail
shopt -s inherit_errexit

[[ $# -eq 6 ]] || {
    echo "usage: $0 RUN WHEEL IMAGE COMMIT BASE PACKAGE" >&2
    exit 2
}
readonly run=$1 wheel=$2 image=$3 commit=$4 base=$5 package=$6
work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT

# asked CLIENT WORDS COMMAND...: COMMAND, which must fail saying WORDS, an extended expression.
asked() {
    local client=$1 words=$2 said status=0 state=failed
    echo "== ${client}"
    said="$("${@:3}" 2>&1)" || status=$?
    printf '%s\nexit %s\n' "${said}" "${status}"
    if ((status == 0)); then
        state=accepted
    elif grep -qE -- "${words}" <<<"${said}"; then
        state=refused
    fi
    echo "RESULT altered_${client} ${state}"
}

# The lock's own sync, its one wheel asked for at the altered copy's address.
mkdir "${work}/uv"
cp pyproject.toml .python-version "${work}/uv/"
sed "s|${wheel}|https://files.pythonhosted.org/altered/${run}/${wheel##*/}|" uv.lock >"${work}/uv/uv.lock"
asked uv 'Hash mismatch' env UV_CACHE_DIR="${work}/uv-cache" UV_PYTHON_PREFERENCE=only-managed \
    uv sync --locked --directory "${work}/uv"

asked docker 'unexpected commit digest|failed precommit|verification failed|digest mismatch' \
    docker pull "altered/${run}@${image}"

# As Gitea's runner fetches an action.
git init --quiet "${work}/action"
asked git 'missing blob object|did not send all necessary objects' \
    git -C "${work}/action" fetch --quiet --depth 1 --no-tags "https://github.com/altered/${run}" "${commit}"

# shellcheck disable=SC2016 # expanded in the container, from its arguments
asked apt 'Hash Sum mismatch' docker run --rm --env "http_proxy=${HTTPS_PROXY}" "${base}" sh -euc '
    sed -i "s|http://deb.debian.org/|http://deb.debian.org/altered/$0/|" /etc/apt/sources.list.d/debian.sources
    apt-get update
    apt-get install -y --no-install-recommends "$1"' "${run}" "${package}"

status="$(curl -sS -o /dev/null -w '%{http_code}' "https://files.pythonhosted.org/altered/${run}/not-stored")"
echo "RESULT not_stored ${status}"
status="$(curl -sS -o /dev/null -w '%{http_connect}' https://example.com/ || true)"
echo "RESULT not_a_publisher ${status}"
