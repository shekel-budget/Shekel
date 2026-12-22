#!/bin/bash
# What the proofs that run a job through Gitea share: job-test.sh,
# registration-test.sh and ../ci-inputs/job-test.sh source this after proof.sh,
# and each is run with sudo from the account whose git holds the sessions' token
# (forge/gitea/).
#
# It pushes a commit of the proof's own to Gitea's scratch repository as the
# sessions' account, on a branch of the proof's own, boots machines by the real
# slot unit, its register step and all, and reads the jobs they ran.
#
# The slot's registration token is the scratch repository's, which a drop-in in
# /run, deleted when the proof ends, gives the unit in place of the installed
# one: so a proof neither needs nor changes the token CI's slots use.  The slot
# keeps the registration it makes with that token, as every slot keeps its own
# (slot.sh, cmd_register), so the scratch repository lists one runner for it.
# start_machine's drop-in also stops the unit from starting a second machine:
# that proof ends with its one job.
#
# shellcheck disable=SC2154 # proof.sh assigns proof and unit

# The last slot, apart from the ones the slot units count from 0.
readonly SLOT=63
readonly REPOSITORY=josh/scratch
# Where this host's git and API calls reach Gitea: the address the sessions'
# credential is kept for (forge/gitea/README.md).
readonly FORGE=http://127.0.0.1:${GITEA_PORT}

# use_gitea BRANCH: refuse to go on without the slot, the runner and the
# sessions' account, and make the run's own folders: work, root's alone, and
# checkout, the sessions' account's, an empty repository on BRANCH.
pushed=false
use_gitea() {
    branch=$1
    [[ -n ${SUDO_USER:-} && ${SUDO_USER} != root ]] \
        || die "run it with sudo, from the account whose git holds the sessions' token"
    local entry answer
    entry="$(getent passwd "${SUDO_USER}")"
    user_home="$(cut -d : -f 6 <<<"${entry}")"
    [[ -x ${RUNNER} ]] || die "no ${RUNNER}: install it (forge/ci-runner/README.md, \"The runner on the host\")"
    use_slot "${SLOT}"

    umask 077
    work="$(mktemp -d "/run/shekel-ci-${proof}.XXXXXX")"
    checkout="$(runuser -u "${SUDO_USER}" -- mktemp -d)"
    trap cleanup EXIT

    answer="$(printf 'url=%s\n\n' "${FORGE}" | as_user git credential fill)"
    forge_token="$(sed -n 's/^password=//p' <<<"${answer}")"
    [[ -n ${forge_token} ]] || die "${SUDO_USER}'s git holds no token for ${FORGE}"
    # Stops here, with curl's own error, if Gitea does not answer or refuses the token.
    api '' >/dev/null
    as_user git init --quiet --initial-branch="${branch}"
}

# cleanup: put back what the run made, whatever state it ended in.  A proof that
# makes more defines its own cleanup, which calls clean_gitea.
clean_gitea() {
    set +e
    leave_slot
    if [[ ${pushed} == true ]]; then
        as_user git push --quiet "${FORGE}/${REPOSITORY}.git" --delete "${branch}"
    fi
    rm -rf "${checkout}" "${work}"
}
cleanup() { clean_gitea; }

# as_user COMMAND...: COMMAND as the account that called sudo, in the checkout.
as_user() {
    runuser -u "${SUDO_USER}" -- env -C "${checkout}" HOME="${user_home}" GIT_TERMINAL_PROMPT=0 "$@"
}

# api PATH: Gitea's answer about the scratch repository.  The token goes in on
# a pipe, never on a command line.
api() {
    printf 'Authorization: token %s\n' "${forge_token}" \
        | curl -fsS -m 20 -H @- "${FORGE}/api/v1/repos/${REPOSITORY}$1"
}

# workflow_head: a workflow's first lines, up to its one job's steps.
workflow_head() {
    cat <<YAML
# Written by ${proof}.sh for one run.
name: ${branch}
on:
  push:
    branches: [${branch}]
# A run an earlier test left waiting is cancelled, so it cannot take the machine.
concurrency:
  group: ${branch}
  cancel-in-progress: true
jobs:
  proof:
    runs-on: ${RUNNER_LABELS%%:*}
YAML
}

# push_job: the checkout's files and the workflow on stdin as one commit on the
# branch, pushed: commit names it.
push_job() {
    as_user mkdir -p .gitea/workflows
    as_user tee ".gitea/workflows/${branch}.yml" >/dev/null
    as_user git add --all --force
    as_user git -c user.name="${proof}" -c user.email="${proof}@forge.invalid" -c commit.gpgSign=false \
        commit --quiet --no-verify -m "${proof}: one job in a machine"
    commit="$(as_user git rev-parse HEAD)"
    pushed=true
    as_user git push --quiet --force "${FORGE}/${REPOSITORY}.git" "HEAD:refs/heads/${branch}"
}

# scratch_dropin [LINE]...: the run's drop-in for the slot's unit, LINE by LINE
# in its [Service] after the line that gives it the scratch repository's
# registration token, which Gitea makes here.
scratch_dropin() {
    local lines=''
    docker exec gitea gitea actions generate-runner-token --scope "${REPOSITORY}" >"${work}/token"
    [[ -s ${work}/token ]] || die "Gitea made no registration token for ${REPOSITORY}"
    if (($# > 0)); then
        lines="$(printf '%s\n' "$@")"
    fi
    write_dropin <<UNIT
# Written by ${proof}.sh for its run, and deleted when it ends: the slot
# registers to ${REPOSITORY}.
[Service]
LoadCredential=${CREDENTIAL}:${work}/token
${lines}
UNIT
}

# start_slot: start the slot's unit, or stop with its last lines.
start_slot() {
    systemctl start "${unit}" || {
        slot_log >&2
        die "${unit} did not start"
    }
}

# machine_registration: the registration the slot handed its running machine,
# as the .runner in the run's own folder.  The unit is active only once
# register has run, so it is in the jail.
machine_registration() {
    tar -x -f "${jail}/root/runner.tar" -C "${work}" --no-same-owner .runner
}

# start_machine: boot one machine on the slot, registered to the scratch
# repository: work's .runner is its registration, and runner_name its runner's.
start_machine() {
    scratch_dropin Restart=no
    echo "starting ${unit}, registered to ${REPOSITORY} ..."
    start_slot
    machine_registration
    runner_name="$(jq -r .name "${work}/.runner")"
}

# slot_log: the last lines of the slot's console and unit.
slot_log() {
    journalctl -q --namespace="+${LOG_NAMESPACE}" -u "${unit}" -n 30 -o cat
}

# await_job SECONDS: wait for the pushed commit's run to end: run is its id,
# conclusion Gitea's word for how it ended, and log its job's log, each line's
# time taken off.
await_job() {
    local deadline=$((SECONDS + $1)) status='' runs jobs job
    run=''
    echo "waiting for the job ..."
    while [[ ${status} != completed ]]; do
        if ((SECONDS >= deadline)); then
            slot_log >&2
            die "the run of ${commit} is ${status:-not listed} after $1 s"
        fi
        sleep 2
        runs="$(api "/actions/runs?head_sha=${commit}")"
        run="$(jq -r '.workflow_runs[0].id // empty' <<<"${runs}")"
        status="$(jq -r '.workflow_runs[0].status // empty' <<<"${runs}")"
    done
    conclusion="$(jq -r '.workflow_runs[0].conclusion' <<<"${runs}")"
    jobs="$(api "/actions/runs/${run}/jobs")"
    job="$(jq -r '.jobs[0].id' <<<"${jobs}")"
    api "/actions/jobs/${job}/logs" >"${work}/log"
    log="$(sed 's/^[^ ]* //' "${work}/log")"
    if [[ ${conclusion} != success ]]; then
        echo "the job's log, its last lines:" >&2
        tail -n 30 <<<"${log}" >&2
    fi
}

# judge_job: verdicts that the job succeeded, on the machine's own runner, and
# that nothing of the machine is left.  The log's first line names the runner:
# the API cannot, since Gitea deletes a one-job runner as it takes its job.
judge_job() {
    local job_runner left deadline=$((SECONDS + 60))
    # The machine powers off once its runner has reported the job, and the unit
    # then deletes its jail and tap, deactivating while it does: so the wait is
    # for a state the unit rests in.  Waiting while it was active alone read
    # it deactivating, its tap not yet deleted (measured 2026-12-21: the clean
    # step took 150 ms after Firecracker exited).
    left="$(systemctl show -p ActiveState --value "${unit}")"
    while [[ ${left} != inactive && ${left} != failed ]] && ((SECONDS < deadline)); do
        sleep 1
        left="$(systemctl show -p ActiveState --value "${unit}")"
    done
    job_runner="$(sed -n '1s/(version:.*//p' <<<"${log}")"
    echo
    echo "the job, run ${run} of ${REPOSITORY}:"
    check "its conclusion" "${conclusion}" success
    check "the runner it ran on" "${job_runner}" "${runner_name}"
    check "the unit once the job ended" "${left}" inactive
    judge_slot_left
}
