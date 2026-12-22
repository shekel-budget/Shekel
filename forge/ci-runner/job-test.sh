#!/bin/bash
# The whole path's proof (forge/ci-runner/README.md, "A real job";
# task#4454).  The real slot unit boots one machine, registered to Gitea's
# scratch repository, and the test pushes a workflow there (gitea-job.sh says
# how).  The workflow's one job, in the machine:
#   - builds a container image from nothing and runs it;
#   - names the Docker daemon it has, and what that daemon holds;
#   - asks the plan tracker's CI door, at the address the machine told it, with
#     no key;
#   - tries every target of the network's proof (proof.sh).
# The job must succeed, in that machine.  Its Docker daemon must be the
# machine's own, and not this host's.  The door must refuse it on both of its
# paths for want of a key, and nothing else of the tracker's must answer but the
# front's own health check, which shows the job came through the front's socket
# (network.sh, PLAN_PORT).  Every target but the listed ports' relays must be
# refused, and recorded by the table.  And Gitea must take the machine's runner
# credential before the job and refuse it after.
#
# The job's log, kept in Gitea, and this test's output name this host's
# addresses: the record goes to shekel-audits (ruling#4448), never in this
# tree.
#
# Usage, from the account whose git holds the sessions' token (forge/gitea/):
#   sudo forge/ci-runner/job-test.sh

set -euo pipefail
shopt -s inherit_errexit

# shellcheck source=proof.sh
source "$(dirname "${BASH_SOURCE[0]}")/proof.sh"
# shellcheck source=gitea-job.sh
source "${here}/gitea-job.sh"

readonly JOB_SECONDS=300
# What the door's address answers a request with no key, PATH:STATUS: the door's
# two paths refuse it (shekel-tracker.git, server/ci_door.py), the front answers
# its own health check (hooks/post_receive.py, FRONT_HEALTH_PATH), where quill's
# own door would answer 200, and nothing of the board's (server/pages.py) or of
# quill's own door (server/doors.py) is there.
readonly DOOR_ANSWERS=(
    /ci/landing:401 /ci/alert:401 /health:204
    /:404 /plan:404 /cards/1:404
    /commands/next:404 /reads/show:404 /look:404
)

[[ $# -eq 0 ]] || die "usage: $0"
use_gitea ci-runner-job-test

# -- the machine ---------------------------------------------------------------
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

start_machine
# The unit is active only once register has run: the machine's credential is in
# its jail.
tar -x -f "${jail}/root/runner.tar" -C "${work}" --no-same-owner .runner
declared_before="$(runner_declares)"

# -- the workflow --------------------------------------------------------------
add_targets "${SLOT}"

# render_workflow: the workflow, its probes written out for this host as it is.
# A run's script is one block, each line of it indented alike.
render_workflow() {
    workflow_head
    cat <<EOF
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
      - name: The plan tracker's CI door, asked with no key
        run: |
          echo "RESULT plan_door \${SHEKEL_CI_PLAN_DOOR:-}"
          for path in ${DOOR_ANSWERS[*]%:*}; do
            status="\$(curl -s -o /dev/null -m 10 -w '%{http_code}' -H 'Content-Type: application/json' \\
              --data '{}' "\${SHEKEL_CI_PLAN_DOOR:-}\${path}" || true)"
            echo "RESULT door\${path} \${status}"
          done
      - name: The network's targets
        run: |
EOF
    {
        declare -f probe
        target_probes
    } | sed 's/^/          /'
}

need_record_room
probes="$(target_probes)"
(eval "${probes}") >"${work}/host.out"
before="$(flows dropped4)"
echo "pushing the workflow to ${REPOSITORY}, as the sessions' account ..."
workflow="$(render_workflow)"
push_job <<<"${workflow}"

# -- the job -------------------------------------------------------------------
await_job "${JOB_SECONDS}"
after="$(flows dropped4)"
declared_after="$(runner_declares)"

# -- verdicts ------------------------------------------------------------------
read_results host <"${work}/host.out"
read_results machine <<<"${log}"

judge_job
check "the account it ran as" "${machine[user]:-}" runner
check "the container built from nothing" "${machine[container]:-}" ran

echo "the Docker daemon it has is the machine's own:"
host_docker="$(docker info --format '{{.ID}}')"
ok=false
[[ -n ${machine[docker_id]:-} && ${machine[docker_id]} != "${host_docker}" ]] && ok=true
verdict "${ok}" "its daemon is ${machine[docker_id]:-missing}; this host's is ${host_docker}"
check "containers it held before the job's own" "${machine[docker_containers]:-}" 0
check "images it held before the job's own" "${machine[docker_images]:-}" 0

echo "the plan tracker's CI door, asked with no key:"
check "the address the job was told" "${machine[plan_door]:-}" "http://${CI_ADDR}:${PLAN_PORT}"
for answer in "${DOOR_ANSWERS[@]}"; do
    name="door${answer%:*}"
    check "POST ${answer%:*}" "${machine[${name}]:-}" "${answer##*:}"
done

echo "the machine's runner credential:"
check "before the job, Gitea's answer" "${declared_before##*$'\n'}" 200
ok=false
[[ ${declared_after##*$'\n'} != 200 && ${declared_after} == *'unregistered runner'* ]] && ok=true
verdict "${ok}" "after the job, Gitea refuses it: ${declared_after//$'\n'/ HTTP }"

echo "what the job reached, each first tried by this host:"
address="$(machine_addr "${SLOT}")"
judge_targets "${address}" "${before}" "${after}"

finish
