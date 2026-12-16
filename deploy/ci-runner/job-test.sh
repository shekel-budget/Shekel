#!/bin/bash
# The whole path's proof (deploy/ci-runner/README.md, "A real job"; task
# plan#4454).  The real slot unit, its register step and all, boots one machine
# on the test's slot, registered to Gitea's scratch repository.  The test then
# pushes a workflow there, as the sessions' account, on a branch of its own.
# The workflow's one job, in the machine:
#   - builds a container image from nothing and runs it, since a machine can
#     download none (ruling plan#4457);
#   - names the Docker daemon it has, and what that daemon holds;
#   - tries every target of the network's proof (proof.sh).
# The job must succeed, in that machine.  Its Docker daemon must be the
# machine's own, and not this host's.  Every target but Gitea's relay must be
# refused, and recorded by the table.  And Gitea must take the machine's runner
# credential before the job and refuse it after.
#
# The slot's registration token is the scratch repository's, which a drop-in of
# the test's own, in /run and deleted when it ends, gives the unit in place of
# the installed one: so the test neither needs nor changes the token CI's slots
# use.  The drop-in also stops the unit from starting a second machine, whose
# runner would be left in Gitea's list, waiting for a job.
#
# The job's log, kept in Gitea, and this test's output name this host's
# addresses: the record goes to shekel-audits (ruling plan#4448), never in this
# tree.
#
# Usage, from the account whose git holds the sessions' token (forge/gitea/):
#   sudo deploy/ci-runner/job-test.sh

set -euo pipefail
shopt -s inherit_errexit

# shellcheck source=proof.sh
source "$(dirname "${BASH_SOURCE[0]}")/proof.sh"

# The last slot, apart from the ones the slot units count from 0.
readonly SLOT=63
readonly REPOSITORY=josh/scratch
readonly BRANCH=ci-runner-job-test
# Where this host's git and API calls reach Gitea: the address the sessions'
# credential is kept for (forge/gitea/README.md).
readonly FORGE=http://127.0.0.1:${GITEA_PORT}
readonly JOB_SECONDS=300

[[ $# -eq 0 ]] || die "usage: $0"
[[ -n ${SUDO_USER:-} && ${SUDO_USER} != root ]] \
    || die "run it with sudo, from the account whose git holds the sessions' token"
user_home="$(getent passwd "${SUDO_USER}" | cut -d : -f 6)"
readonly user_home
[[ -x ${RUNNER} ]] || die "no ${RUNNER}: install it (README, \"The runner on the host\")"
use_slot "${SLOT}"

# -- the sessions' account -----------------------------------------------------
# as_user COMMAND...: COMMAND as the account that called sudo, in its checkout.
checkout=${user_home}
as_user() {
    runuser -u "${SUDO_USER}" -- env -C "${checkout}" HOME="${user_home}" GIT_TERMINAL_PROMPT=0 "$@"
}

# api PATH: Gitea's answer about the scratch repository.  The token goes in on
# a pipe, never on a command line.
api() {
    printf 'Authorization: token %s\n' "${forge_token}" \
        | curl -fsS -m 20 -H @- "${FORGE}/api/v1/repos/${REPOSITORY}$1"
}

# -- the run's own things ------------------------------------------------------
umask 077
work="$(mktemp -d /run/shekel-ci-job-test.XXXXXX)"
pushed=false
cleanup() {
    set +e
    leave_slot
    if [[ ${pushed} == true ]]; then
        as_user git push --quiet "${FORGE}/${REPOSITORY}.git" --delete "${BRANCH}"
    fi
    if [[ ${checkout} != "${user_home}" ]]; then
        rm -rf "${checkout}"
    fi
    rm -rf "${work}"
}
trap cleanup EXIT

answer="$(printf 'url=%s\n\n' "${FORGE}" | as_user git credential fill)"
forge_token="$(sed -n 's/^password=//p' <<<"${answer}")"
[[ -n ${forge_token} ]] || die "${SUDO_USER}'s git holds no token for ${FORGE}"
readonly forge_token
# Stops here, with curl's own error, if Gitea does not answer or refuses the token.
api '' >/dev/null

# -- the machine ---------------------------------------------------------------
docker exec gitea gitea actions generate-runner-token --scope "${REPOSITORY}" >"${work}/token"
[[ -s ${work}/token ]] || die "Gitea made no registration token for ${REPOSITORY}"
write_dropin <<EOF
# Written by ${here}/job-test.sh for its run, and deleted when it ends: the
# slot registers to ${REPOSITORY}, and runs one machine.
[Service]
LoadCredential=${CREDENTIAL}:${work}/token
Restart=no
EOF

# runner_declares: Gitea's answer to the machine's runner, and its HTTP status
# on a line of its own, asked what the runner itself asks as it starts: to take
# its version and labels.
runner_declares() {
    local version
    version="$("${RUNNER}" --version | awk '{ print $NF }')"
    jq -r '"x-runner-uuid: \(.uuid)\nx-runner-token: \(.token)"' "${work}/.runner" \
        | curl -sS -m 10 -w '\n%{http_code}' -X POST -H @- -H 'Content-Type: application/json' \
            --data "{\"version\": \"${version}\", \"labels\": [\"${RUNNER_LABELS%%:*}\"]}" \
            "${GITEA_URL}/api/actions/runner.v1.RunnerService/Declare"
}

echo "starting ${unit}, registered to ${REPOSITORY} ..."
systemctl start "${unit}" || {
    journalctl -q --namespace="+${LOG_NAMESPACE}" -u "${unit}" -n 30 -o cat >&2
    die "${unit} did not start"
}
# The unit is active only once register has run: the machine's credential is in
# its jail.
tar -x -f "${jail}/root/runner.tar" -C "${work}" --no-same-owner .runner
invocation="$(systemctl show -p InvocationID --value "${unit}")"
runner_name="$(slot_account "${SLOT}")-${invocation:0:12}"
declared_before="$(runner_declares)"

# -- the workflow --------------------------------------------------------------
add_targets "${SLOT}"

# render_workflow: the workflow, its probes written out for this host as it is.
# A run's script is one block, each line of it indented alike.
render_workflow() {
    cat <<EOF
# Written by deploy/ci-runner/job-test.sh for one run.
name: ${BRANCH}
on:
  push:
    branches: [${BRANCH}]
# A run an earlier test left waiting is cancelled, so it cannot take the machine.
concurrency:
  group: ${BRANCH}
  cancel-in-progress: true
jobs:
  proof:
    runs-on: ${RUNNER_LABELS%%:*}
    steps:
      - name: The Docker daemon the job has
        run: |
          echo "RESULT user \$(id -un)"
          echo "RESULT docker_id \$(docker info --format '{{.ID}}')"
          echo "RESULT docker_containers \$(docker ps -aq | wc -l)"
          echo "RESULT docker_images \$(docker image ls -aq | wc -l)"
      - name: An image built from nothing runs
        run: |
          mkdir context
          echo 'int puts(const char *); int main(void) { puts("RESULT container ran"); return 0; }' >context/hello.c
          gcc -static -o context/hello context/hello.c
          printf 'FROM scratch\nCOPY hello /hello\nENTRYPOINT ["/hello"]\n' >context/Dockerfile
          docker build --quiet --tag job-test context
          docker run --rm --network none job-test
      - name: The network's targets
        run: |
EOF
    {
        declare -f probe
        target_probes
    } | sed 's/^/          /'
}

echo "pushing the workflow to ${REPOSITORY}, as the sessions' account ..."
checkout="$(as_user mktemp -d)"
as_user git init --quiet --initial-branch="${BRANCH}"
as_user mkdir -p .gitea/workflows
render_workflow | as_user tee ".gitea/workflows/${BRANCH}.yml" >/dev/null
as_user git add --all
as_user git -c user.name=job-test -c user.email=job-test@forge.invalid -c commit.gpgSign=false \
    commit --quiet --no-verify -m "job-test: one job in a machine"
commit="$(as_user git rev-parse HEAD)"

need_record_room
probes="$(target_probes)"
(eval "${probes}") >"${work}/host.out"
before="$(flows dropped4)"
pushed=true
as_user git push --quiet --force "${FORGE}/${REPOSITORY}.git" "HEAD:refs/heads/${BRANCH}"

# -- the job -------------------------------------------------------------------
echo "waiting for the job ..."
deadline=$((SECONDS + JOB_SECONDS))
run='' status=''
while [[ ${status} != completed ]]; do
    if ((SECONDS >= deadline)); then
        journalctl -q --namespace="+${LOG_NAMESPACE}" -u "${unit}" -n 30 -o cat >&2
        die "the run of ${commit} is ${status:-not listed} after ${JOB_SECONDS} s"
    fi
    sleep 2
    runs="$(api "/actions/runs?head_sha=${commit}")"
    run="$(jq -r '.workflow_runs[0].id // empty' <<<"${runs}")"
    status="$(jq -r '.workflow_runs[0].status // empty' <<<"${runs}")"
done
conclusion="$(jq -r '.workflow_runs[0].conclusion' <<<"${runs}")"
jobs="$(api "/actions/runs/${run}/jobs")"
job="$(jq -r '.jobs[0].id' <<<"${jobs}")"
# Each line of a job's log starts with its time, and the first names the runner:
# the API cannot, since Gitea deletes a one-job runner as it takes its job.
log="$(api "/actions/jobs/${job}/logs" | sed 's/^[^ ]* //')"
job_runner="$(sed -n '1s/(version:.*//p' <<<"${log}")"
if [[ ${conclusion} != success ]]; then
    echo "the job's log, its last lines:" >&2
    tail -n 30 <<<"${log}" >&2
fi
after="$(flows dropped4)"
declared_after="$(runner_declares)"

# The machine powers off once its runner has reported the job, and the unit
# then deletes its jail and tap.
deadline=$((SECONDS + 60))
while systemctl is-active --quiet "${unit}" && ((SECONDS < deadline)); do
    sleep 1
done
left="$(systemctl show -p ActiveState --value "${unit}")"

# -- verdicts ------------------------------------------------------------------
read_results host <"${work}/host.out"
read_results machine <<<"${log}"

echo
echo "the job, run ${run} of ${REPOSITORY}:"
check "its conclusion" "${conclusion}" success
check "the runner it ran on" "${job_runner}" "${runner_name}"
check "the account it ran as" "${machine[user]:-}" runner
check "the container built from nothing" "${machine[container]:-}" ran
check "the unit once the job ended" "${left}" inactive
judge_slot_left

echo "the Docker daemon it has is the machine's own:"
host_docker="$(docker info --format '{{.ID}}')"
ok=false
[[ -n ${machine[docker_id]:-} && ${machine[docker_id]} != "${host_docker}" ]] && ok=true
verdict "${ok}" "its daemon is ${machine[docker_id]:-missing}; this host's is ${host_docker}"
check "containers it held before the job's own" "${machine[docker_containers]:-}" 0
check "images it held before the job's own" "${machine[docker_images]:-}" 0

echo "the machine's runner credential:"
check "before the job, Gitea's answer" "${declared_before##*$'\n'}" 200
ok=false
[[ ${declared_after##*$'\n'} != 200 && ${declared_after} == *'unregistered runner'* ]] && ok=true
verdict "${ok}" "after the job, Gitea refuses it: ${declared_after//$'\n'/ HTTP }"

echo "what the job reached, each first tried by this host:"
address="$(machine_addr "${SLOT}")"
judge_targets "${address}" "${before}" "${after}"

finish
