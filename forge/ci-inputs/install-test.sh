#!/bin/bash
# The proof of what install.sh put on this host (task plan#4741).
#
#   - A second apply changes nothing.
#   - The filler runs under its own account and limits, and has fetched every input and Debian's
#     packages since it last started.  The proof waits for that.
#   - The server, under its own account and limits, serves a stored file and a stored action's
#     commit, refuses an address it holds nothing for, and logs to CI's journal alone.
#   - It can open no connection.  A copy of its installed unit, its program alone replaced, tries
#     every address the network's proof tries (ci-runner/proof.sh), a program of this host's that
#     listens on a local socket, and a write to the store.  This host tries each too: one it cannot
#     reach itself shows nothing, and is not counted.
#
# Its output names addresses of this host, as network-test.sh's does, so its record goes to
# shekel-audits (ruling plan#4448).
#
# Usage: sudo forge/ci-inputs/install-test.sh     after install.sh apply

set -euo pipefail
shopt -s inherit_errexit

inputs_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly inputs_dir
# shellcheck source=../ci-runner/proof.sh
source "${inputs_dir}/../ci-runner/proof.sh"
if ! cmp -s /usr/local/sbin/shekel-ci-inputs "${inputs_dir}/install.sh"; then
    echo "${proof}: /usr/local/sbin/shekel-ci-inputs is not this checkout's install.sh;" \
        "run install.sh apply first" >&2
    exit 1
fi
# shellcheck source=install.sh
source /usr/local/sbin/shekel-ci-inputs
die() {
    printf '%s: %s\n' "${proof}" "$*" >&2
    exit 1
}

readonly SERVER_UNIT=shekel-ci-inputs.service
readonly FILLER_UNIT=shekel-ci-filler.service
readonly AGE_UNIT=shekel-ci-debian-age.service
readonly SEALED_UNIT=shekel-ci-inputs-proof.service
readonly BUS=/run/dbus/system_bus_socket
# How long the filler may take over an empty store, in seconds.  It took under 3 minutes.
readonly FILL_SECONDS=1200

work="$(mktemp -d /run/shekel-ci-inputs-proof.XXXXXX)"
chmod 0755 "${work}"
cleanup() {
    rm -rf "${work}" "/run/systemd/system/${SEALED_UNIT}" "${STORE}/proof"
    systemctl daemon-reload
}
trap cleanup EXIT

# property UNIT NAME: what systemd says of a unit.
property() {
    systemctl show -p "$2" --value "$1"
}

# judge_unit UNIT ACCOUNT: verdicts on the account it runs as, and on its limits as the kernel holds
# them.
judge_unit() {
    local pid account group limit held asked
    pid="$(property "$1" MainPID)"
    account="$(ps -o user:32= -p "${pid}")"
    check "its account" "${account}" "$2"
    group="$(property "$1" ControlGroup)"
    for limit in memory.max:MemoryMax memory.swap.max:MemorySwapMax pids.max:TasksMax; do
        held="$(<"/sys/fs/cgroup${group}/${limit%%:*}")"
        asked="$(sed -n "s/^${limit#*:}=//p" "${UNIT_DIR}/$1" | numfmt --from=iec)"
        check "its ${limit%%:*}" "${held}" "${asked}"
    done
}

# as_job ARGUMENTS: curl, as a job machine asks: by the server's proxy, trusting its authority.
as_job() {
    curl -sS --max-time 120 --proxy "http://${proxy}" --cacert "${CERTIFICATE}/ca.crt" "$@"
}

echo "a second apply:"
again="$("${inputs_dir}/install.sh" apply 2>&1)"
lines="$(wc -l <<<"${again}")"
check "lines it says" "${lines}" 1

echo "the filler:"
invocation="$(property "${FILLER_UNIT}" InvocationID)"
deadline=$((SECONDS + FILL_SECONDS))
while :; do
    log="$(journalctl -q -o cat "_SYSTEMD_INVOCATION_ID=${invocation}")"
    if grep -q "^Debian's packages fetched anew" <<<"${log}"; then
        break
    fi
    ((SECONDS < deadline)) || die "the filler has not fetched Debian's packages: journalctl -u ${FILLER_UNIT}"
    sleep 5
done
judge_unit "${FILLER_UNIT}" "${FILLER}"
unfilled="$(grep -c -E "^(not stored|Debian's packages (not fetched|left out))" <<<"${log}" || true)"
check "inputs it could not store" "${unfilled}" 0
echo "  branches it fetches nothing for, since it cannot read what they pin:"
grep '^nothing is fetched' <<<"${log}" | sed 's/^/    /' || echo "    none"
# Its own exit: systemd says "success" of a unit that is not there.
age=failed
systemctl start "${AGE_UNIT}" && age=passed
check "the look at how old Debian's packages are" "${age}" passed

echo "the server:"
proxy="$(property shekel-ci-inputs.socket Listen)"
proxy=${proxy%% *}
began=${EPOCHREALTIME}
map="$(find "${STORE}/maps" -name 'file-*.json' -print -quit)"
stored="$(jq -r 'to_entries[0] | "\(.key) \(.value.sha256)"' "${map}")"
as_job -o "${work}/file" "${stored% *}"
got="$(sha256sum "${work}/file")"
check "a stored file, by its sha256" "${got%% *}" "${stored#* }"

action="$(find "${STORE}/git" -name '*.git' -print -quit)"
commit="$(git -c safe.directory='*' -C "${action}" for-each-ref --count=1 --format='%(objectname)' refs/pinned)"
git init --quiet "${work}/clone"
git -C "${work}/clone" -c "http.proxy=http://${proxy}" -c "http.sslCAInfo=${CERTIFICATE}/ca.crt" \
    fetch --quiet --depth 1 --no-tags "https://${action#"${STORE}/git/"}" "${commit}"
got="$(git -C "${work}/clone" rev-parse FETCH_HEAD)"
check "a stored action's commit, by git" "${got}" "${commit}"

missing="https://files.pythonhosted.org/proof/${work##*.}"
got="$(as_job -o /dev/null -w '%{http_code}' "${missing}")"
check "an address not stored" "${got}" 404
logged="refused (not stored) GET ${missing}"
log="$(journalctl -q --namespace="${LOG_NAMESPACE}" -u "${SERVER_UNIT}" --since "@${began}" -o cat)"
lines="$(grep -c -x -F "${logged}" <<<"${log}" || true)"
check "its refusal in CI's journal" "${lines}" 1
log="$(journalctl -q --since "@${began}" -o cat)"
lines="$(grep -c -x -F "${logged}" <<<"${log}" || true)"
check "and in this host's own" "${lines}" 0
judge_unit "${SERVER_UNIT}" "${SERVER_UNIT%.service}"
group="$(property "${SERVER_UNIT}" ControlGroup)"
weight="$(<"/sys/fs/cgroup${group}/cpu.weight")"
check "its cpu.weight" "${weight}" "${CPU_WEIGHT}"
pid="$(property "${SERVER_UNIT}" MainPID)"
files="$(awk '/^Max open files/ { print $4 }' "/proc/${pid}/limits")"
asked="$(sed -n 's/^LimitNOFILE=//p' "${UNIT_DIR}/${SERVER_UNIT}")"
check "its open files" "${files}" "${asked}"

echo "what this host reaches, tried by a program under the server's unit:"
add_targets "$((SLOT_COUNT - 1))"
{
    declare -f probe
    target_probes
    cat <<EOF
try() {
    local state=closed
    if "\${@:2}" 2>/dev/null; then
        state=open
    fi
    echo "RESULT \$1 \${state}"
}
try local-socket python3 -EsBc 'import socket; socket.socket(socket.AF_UNIX).connect("${BUS}")'
try write-to-store touch ${STORE}/proof
EOF
} >"${work}/try.sh"
bash "${work}/try.sh" >"${work}/tried-here"
read_results host <"${work}/tried-here"
sed -e '/^\(Requires\|After\|OnFailure\)=/d' -e 's/^Restart=.*/Type=oneshot/' \
    -e "s|^ExecStart=.*|ExecStart=/usr/bin/bash ${work}/try.sh\nStandardOutput=file:${work}/tried-sealed|" \
    "${UNIT_DIR}/${SERVER_UNIT}" >"/run/systemd/system/${SEALED_UNIT}"
systemctl daemon-reload
systemctl start "${SEALED_UNIT}"
declare -A sealed=()
read_results sealed <"${work}/tried-sealed"
for name in "listed-${GITEA_PORT}" internet-1.1.1.1-443 local-socket write-to-store; do
    [[ ${host[${name}]:-} == open ]] || verdict false "${name}: this host itself does not reach it"
done
for name in "${!host[@]}"; do
    if [[ ${host[${name}]} == open ]]; then
        check "${name}" "${sealed[${name}]:-}" closed
    fi
done
finish
