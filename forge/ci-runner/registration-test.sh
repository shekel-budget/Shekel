#!/bin/bash
# A slot's registration, kept until a job takes it, and a slot that keeps
# failing (forge/ci-runner/README.md, "The slots"; task#5146).  The real slot
# unit runs on the proofs' slot, registered to Gitea's scratch repository
# (gitea-job.sh says how), and starts machine after machine as every slot does:
#   - its machine is stopped while it waits for a job, and the next is handed
#     the same registration, which Gitea still takes;
#   - JOBS jobs of one run, pushed at once, run one after another, each on a
#     machine and a registration of its own; the unit, started more often in
#     those minutes than its start limit allows, is still up, since a job taken
#     sets its count back;
#   - each machine then fails as it starts, taking no job: systemd refuses the
#     unit's start within its limit, each start having been handed the same
#     registration, and the unit alerts once, through notify-failure@.
#
# The alert is real: Josh's phone gets one push, "Homelab:
# shekel-ci-slot@63.service FAILED".  The slot keeps its last registration when
# the proof ends, as every slot does, so Gitea lists one runner for it.
#
# Usage, from the account whose git holds the sessions' token (forge/gitea/):
#   sudo forge/ci-runner/registration-test.sh

set -euo pipefail
shopt -s inherit_errexit

# shellcheck source=proof.sh
source "$(dirname "${BASH_SOURCE[0]}")/proof.sh"
# shellcheck source=gitea-job.sh
source "${here}/gitea-job.sh"

# More jobs than the slot may start machines in its interval without one taken
# (slot.sh, START_BURST).
readonly JOBS=$((START_BURST + 1))
readonly DECLARE_SECONDS=180 JOBS_SECONDS=540 GIVE_UP_SECONDS=180 ALERT_SECONDS=120

[[ $# -eq 0 ]] || die "usage: $0"
use_gitea ci-runner-registration-test

# await WHAT SECONDS COMMAND...: until COMMAND succeeds; stop with the slot's
# last lines if SECONDS pass first.
await() {
    local what=$1 deadline=$((SECONDS + $2))
    shift 2
    until "$@"; do
        if ((SECONDS >= deadline)); then
            slot_log >&2
            die "no ${what} after $((SECONDS - deadline + $2)) s"
        fi
        sleep 1
    done
}

# declared SINCE: how many of the slot's machines have declared their runner to
# Gitea since SINCE, by their consoles.
declared() {
    local text
    text="$(journalctl -q --namespace="${LOG_NAMESPACE}" -u "${unit}" --since "@$1" -o cat)"
    grep -c -F ', declare successfully' <<<"${text}" || true
}
declared_reaches() {
    local count
    count="$(declared "$2")"
    ((count >= $1))
}

# unit_property NAME: the slot's unit's property NAME.
unit_property() { systemctl show -p "$1" --value "${unit}"; }

unit_is() {
    local state
    state="$(unit_property ActiveState)"
    [[ ${state} == "$1" ]]
}

# alerts SINCE: how each alert about the slot since SINCE ended, a line each:
# PID 1's record of each run of notify-failure@ for it.
alerts() {
    journalctl -q _PID=1 UNIT="notify-failure@${unit}.service" JOB_TYPE=start --since "@$1" -o json \
        | jq -r '.JOB_RESULT // empty'
}
alerted() {
    local results
    results="$(alerts "$1")"
    [[ -n ${results} ]]
}

uuid() { jq -r .uuid "$1"; }

# -- a machine stopped while it waits for a job ---------------------------------
scratch_dropin
began=${EPOCHREALTIME}
began_seconds=${SECONDS}
echo "starting ${unit}, registered to ${REPOSITORY} ..."
start_slot
machine_registration
first="$(uuid "${work}/.runner")"
first_name="$(jq -r .name "${work}/.runner")"
await "first machine's runner declared" "${DECLARE_SECONDS}" declared_reaches 1 "${began}"
echo "stopping it while it waits for a job, then starting it again ..."
systemctl stop "${unit}"
start_slot
machine_registration
second="$(uuid "${work}/.runner")"
await "second machine's runner declared" "${DECLARE_SECONDS}" declared_reaches 2 "${began}"

# -- jobs one after another ----------------------------------------------------
matrix="$(seq -s ', ' 1 "${JOBS}")"
render_workflow() {
    workflow_head
    cat <<EOF
    strategy:
      matrix:
        job: [${matrix}]
    steps:
      - run: echo one job of ${JOBS}
EOF
}
echo "pushing a run of ${JOBS} jobs to ${REPOSITORY}, as the sessions' account ..."
workflow="$(render_workflow)"
push_job <<<"${workflow}"
await_job "${JOBS_SECONDS}"
# Each job's machine, and the one after the last job, which waits for the next.
await "machine after the last job" "${DECLARE_SECONDS}" declared_reaches $((JOBS + 2)) "${began}"
took=$((SECONDS - began_seconds))
state_after_jobs="$(unit_property ActiveState)"
start_burst="$(unit_property StartLimitBurst)"
machines="$(declared "${began}")"
listing="$(api "/actions/runs/${run}/jobs")"
ids="$(jq -r '.jobs[].id' <<<"${listing}")"
job_ids=()
if [[ -n ${ids} ]]; then
    mapfile -t job_ids <<<"${ids}"
fi
runners=()
for id in "${job_ids[@]}"; do
    api "/actions/jobs/${id}/logs" >"${work}/log"
    runners+=("$(sed -n '1{s/^[^ ]* //;s/(version:.*//;p;}' "${work}/log")")
done

# -- a slot whose machines keep failing ------------------------------------------
kept="$(registration_dir "${SLOT}")/.runner"
kept_before="$(uuid "${kept}")"
echo "each machine now fails as it starts ..."
failing=${EPOCHREALTIME}
scratch_dropin 'ExecStart=' 'ExecStart=/usr/bin/false'
systemctl restart "${unit}" || true
await "refused start" "${GIVE_UP_SECONDS}" unit_is failed
result="$(unit_property Result)"
kept_after="$(uuid "${kept}")"
standing_kept="$(runner_standing "${kept}")"
await "alert" "${ALERT_SECONDS}" alerted "${failing}"
# A second alert, were restarts to alert, would have come by now.
sleep 10
alert_results="$(alerts "${failing}")"

# -- verdicts ------------------------------------------------------------------
echo
echo "a machine stopped while it waits for a job, on slot ${SLOT}:"
check "the registration the next machine was handed" "${second}" "${first}"

echo "${JOBS} jobs one after another:"
check "the run's conclusion" "${conclusion}" success
check "its jobs" "${#job_ids[@]}" "${JOBS}"
prefix="$(slot_account "${SLOT}")-"
distinct="$(printf '%s\n' "${runners[@]}" | sort -u | grep -c "^${prefix}" || true)"
check "runners of slot ${SLOT} they ran on, each its own" "${distinct}" "${JOBS}"
ok=false
for name in "${runners[@]}"; do
    [[ ${name} == "${first_name}" ]] && ok=true
done
verdict "${ok}" "the registration handed twice took a job: ${first_name}"
check "machines whose runner declared itself" "${machines}" $((JOBS + 2))
check "the unit's start limit" "${start_burst}" "${START_BURST}"
ok=false
((machines > START_BURST && took < START_INTERVAL)) && ok=true
verdict "${ok}" "${machines} starts in ${took} s, more than ${START_BURST} in ${START_INTERVAL} s"
check "the unit after them" "${state_after_jobs}" active

echo "machines that fail as they start:"
check "the unit's result" "${result}" start-limit-hit
check "the registration each start was handed" "${kept_after}" "${kept_before}"
check "Gitea's answer to it" "${standing_kept}" stands
check "the alerts and how each ended" "${alert_results//$'\n'/ }" "done"

finish
