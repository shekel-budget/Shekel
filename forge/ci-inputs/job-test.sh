#!/bin/bash
# The proof that a job finishes in a sealed machine, and that no client takes an altered input
# (task#4722).
#
# It pushes this checkout's commit to Gitea's scratch repository, which the filler must follow
# (README.md, "Installing it"), waits until the filler has read it and looked for its inputs, puts
# four altered copies in the store (alter.sh), and has one machine run one job
# (../ci-runner/gitea-job.sh).  The job:
#   - takes its checkout by an action, installs the lock, and builds the tests' database image and
#     the app's, by this repository's own actions and scripts, as CI's jobs do;
#   - asks for the tag of that action's release as CI's landing check does (tools/quill/_versions.py),
#     which must name the commit pinned;
#   - asks for each altered copy, which the server must serve and the client must refuse, and for
#     two things the server must refuse (sealed-job.sh).
# And the server must have refused nothing else but an action's archive, which the runner asks for
# before it fetches the action by git (finding#4710).  Its log does not say who asked, so a job of
# CI's own that is refused something meanwhile fails this proof too.
#
# The commit goes without tests/ and the secret check's own files: Gitea's secret check finds what
# looks like a key in them, and the job reads neither.  Changes not committed are not tried.
#
# What the job's machine can reach is job-test.sh's of ../ci-runner/, and that the server can open no
# connection is install-test.sh's.  The record goes to shekel-audits, as theirs do
# (ruling#4448).
#
# Usage, after install.sh apply, from the account whose git holds the sessions' token (forge/gitea/):
#   sudo forge/ci-inputs/job-test.sh

set -euo pipefail
shopt -s inherit_errexit

inputs_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly inputs_dir
# shellcheck source=../ci-runner/proof.sh
source "${inputs_dir}/../ci-runner/proof.sh"
# shellcheck source=../ci-runner/gitea-job.sh
source "${inputs_dir}/../ci-runner/gitea-job.sh"
# shellcheck source=install.sh
source /usr/local/sbin/shekel-ci-inputs
die() {
    printf '%s: %s\n' "${proof}" "$*" >&2
    exit 1
}

# How long the filler may take over the commit's inputs, and the job over its steps, in seconds.
readonly FILL_SECONDS=1200
readonly JOB_SECONDS=1200
# The action whose repository is altered, and the package.
readonly ACTION=https://github.com/actions/checkout
readonly PACKAGE=libpq5

[[ $# -eq 0 ]] || die "usage: $0"
for program in "${PROGRAMS[@]}"; do
    cmp -s "${LIB}/${program}" "${inputs_dir}/${program}" \
        || die "${LIB}/${program} is not this checkout's; run install.sh apply first"
done
run_id="$(date +%Y%m%d%H%M%S)"
readonly run_id

# alter ARGUMENTS: alter.sh, as the filler's account, which may not read this checkout.
alter() {
    setpriv --reuid="${FILLER}" --regid="${FILLER}" --clear-groups -- \
        env -i -C / PATH=/usr/bin bash -s -- "$@" <"${inputs_dir}/alter.sh"
}
cleanup() {
    clean_gitea
    alter remove "${STORE}" "${run_id}"
}
use_gitea ci-inputs-job-test

# -- the commit ----------------------------------------------------------------
root="$(as_user git -C "${inputs_dir}" rev-parse --show-toplevel)"
tried="$(as_user git -C "${root}" rev-parse HEAD)"
as_user git -C "${root}" archive HEAD -- . ':(exclude)tests' ':(exclude)forge/gitea/secret-check' \
    | as_user tar -x
pins="$(as_user python3 -EsB "${inputs_dir}/pins.py" "${root}" HEAD)"
# pin KIND PATTERN: the address and fingerprint of the one pin of KIND whose address matches.
pin() {
    awk -v kind="$1" -v pattern="$2" \
        '$1 == kind && $2 ~ pattern { print $2, $3; n++ } END { exit n != 1 }' <<<"${pins}" \
        || die "not one $1 pinned by ${tried} matches $2"
}
wheel="$(pin file '/flask-[0-9][^/]*[.]whl$')"
image="$(pin image /library/nginx/)"
action="$(pin git "^${ACTION}\$")"
release="$(pin tag "^${ACTION}#")"
release=${release% *}
base="$(sed -n 's/^FROM \(python:[^ ]*\).*/\1/p' "${checkout}/Dockerfile" | sort -u)"
asked="${run_id} ${wheel% *} ${image#* } ${action#* } ${base} ${PACKAGE}"

# The app refuses to start without LC_ALL, which CI's jobs take from scripts/test.sh.
render_workflow() {
    workflow_head
    cat <<EOF
    steps:
      - name: An action
        uses: ${ACTION#https://github.com/}@${action#* }
        with:
          persist-credentials: false
      - name: The action's release
        run: |
          echo "RESULT release \$(git ls-remote ${ACTION} refs/tags/${release#*#} | cut -f1)"
      - name: The lock
        uses: \$/.github/actions/install-lock
        with:
          install: all
      - name: The tests' database image
        env:
          LC_ALL: C.UTF-8
        run: python scripts/build_test_db_image.py
      - name: The app's image
        uses: \$/.github/actions/build-image
        with:
          push: false
          load: true
          tags: shekel:${run_id}
      - name: The altered copies, and what the server refuses
        run: forge/ci-inputs/sealed-job.sh ${asked}
EOF
}

echo "pushing ${tried} to ${REPOSITORY}, as the sessions' account ..."
workflow="$(render_workflow)"
pushing_at=${EPOCHSECONDS}
push_job <<<"${workflow}"
# A pass that began sooner may have looked before the commit was there.
pushed_at=${EPOCHSECONDS}

echo "waiting for the filler ..."
deadline=$((SECONDS + FILL_SECONDS))
passed=0
while ((passed <= pushed_at)); do
    ((SECONDS < deadline)) || die "the filler has finished no pass since the push: journalctl -u shekel-ci-filler"
    sleep 2
    passed="$(stat -c %Y "${STORE}/passed")"
done
# Else the job would run on what other repositories' branches named, and try nothing of the filler.
read_commit="$(git -c safe.directory='*' -C "${STATE}/repository.git" \
    for-each-ref --format='%(objectname)' "refs/heads/${REPOSITORY}/${branch}")"
[[ ${read_commit} == "${commit}" ]] \
    || die "the filler has not read ${commit}: REPOSITORIES in ${CONF}/filler.env must name ${REPOSITORY}"
filled="$(journalctl -q -u shekel-ci-filler.service --since "@${pushing_at}" -o cat)"
unfilled="$(grep -E "^(not stored|nothing is fetched for ${branch} |Debian's packages (not fetched|left out))" \
    <<<"${filled}" || true)"
[[ -z ${unfilled} ]] || die "the filler could not store all the commit names: ${unfilled}"
alter put "${STORE}" "${run_id}" "${wheel% *}" "${image% *}" "${ACTION}" "${action#* }" "${PACKAGE}"

# -- the job -------------------------------------------------------------------
began=${EPOCHREALTIME}
start_machine
await_job "${JOB_SECONDS}"

# -- verdicts ------------------------------------------------------------------
read_results machine <<<"${log}"
judge_job
check "the commit ${release#*#} names, asked as the landing check does" "${machine[release]:-}" "${action#* }"

echo "the altered copies, each served by the server and refused by its client:"
said="$(journalctl -q --namespace="${LOG_NAMESPACE}" -u shekel-ci-inputs.service --since "@${began}" -o cat)"
for copy in "uv files.pythonhosted.org" "docker registry-1.docker.io/v2" "git github.com" "apt deb.debian.org"; do
    client=${copy%% *}
    check "${client}" "${machine[altered_${client}]:-}" refused
    lines="$(grep -c -E "^served (GET|POST) https?://${copy#* }/altered/${run_id}[/.]" <<<"${said}" || true)"
    ok=false
    ((lines > 0)) && ok=true
    verdict "${ok}" "${client}: requests for its copy the server answered: ${lines}"
done

echo "what the server refused:"
check "a file it does not hold" "${machine[not_stored]:-}" 404
check "a site no input comes from" "${machine[not_a_publisher]:-}" 403
refusals="$(grep '^refused' <<<"${said}" || true)"
archive='^refused (not stored) GET https://codeload[.]github[.]com/'
archives="$(grep -c "${archive}" <<<"${refusals}" || true)"
others="$(grep -v -e "${archive}" -e "/altered/${run_id}/not-stored\$" -e ' CONNECT example[.]com:443$' \
    <<<"${refusals}" || true)"
echo "  archives of an action, which was then fetched by git: ${archives}"
check "anything else" "${others:-none}" none

finish
