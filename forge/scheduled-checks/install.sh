#!/bin/bash
# Shekel's scheduled checks on this host (step#4378): the alert of a failed calendar sweep or
# tax-law watch on Gitea (ruling#5416, ruling#5417), and the daily workflow audit (ruling#5134,
# ruling#5504). README.md says what each does and how to run it by hand. apply puts in place:
#   - in LIB, the programs, tools/update/scheduled_alert.py and the audit's alert
#     tools/update/host_alert.py, and each file either loads (PROGRAM); and the audit's runner;
#   - the services, the audit's alert and the two daily timers, the timers started.
# systemd makes each service's folders, josh's, the first time it starts it (StateDirectory=,
# CacheDirectory=: MADE).
#
# Three files are made by hand first, since they say which repository and whose tokens (README.md,
# "Before apply"): CONF/checks.env, CONF/gitea and CONF/github.
#
# Usage, as root:
#   install.sh apply     install or update all of it; run from the checkout. Run again, it changes
#                        nothing that is already so, and repairs what a failed run left
#   install.sh remove    take all of it away, what was read, cloned and cached included; the three
#                        files made by hand stay, and the tokens in Gitea and on GitHub

set -euo pipefail
shopt -s inherit_errexit

readonly LIB=/usr/local/lib/shekel-scheduled-checks
# The programs, from the checkout's root: tools/update/scheduled_alert.py, the audit's alert
# tools/update/host_alert.py, and each file either loads. Installed, so neither an install of
# packages nor a run of any check can stop them (ruling#5159).
readonly PROGRAM=(tools/__init__.py tools/ci/__init__.py tools/ci/environment.py
    tools/ci/plan_door.py tools/update/__init__.py tools/update/alert.py
    tools/update/gitea_access.py tools/update/host_alert.py tools/update/host_teller.py
    tools/update/scheduled_alert.py tools/update/teller.py)
# The workflow audit's runner, from this folder, which runs the audit from a clone of its own.
readonly RUNNER=workflow-audit.sh
readonly CONF=/etc/shekel-scheduled-checks
readonly BY_HAND=("${CONF}/checks.env" "${CONF}/gitea" "${CONF}/github")
readonly SERVICES=(shekel-scheduled-checks.service shekel-workflow-audit.service
    shekel-workflow-audit-alert@.service)
readonly TIMERS=(shekel-scheduled-checks.timer shekel-workflow-audit.timer)
# The folders systemd makes for the services: what the alert has read, and the audit's clone and
# zizmor's cache.
readonly MADE=(/var/lib/shekel-scheduled-checks /var/lib/shekel-workflow-audit
    /var/cache/shekel-workflow-audit)
# The workflow audit's service, whose runner runs git and docker beside quill (check_audit).
readonly AUDIT=shekel-workflow-audit.service
readonly UNIT_DIR=/etc/systemd/system
# Where systemd keeps when a Persistent= timer last fired, past the unit's own removal.
readonly STAMPS=/var/lib/systemd/timers
# The address the alert asks: the repository must be on it.
readonly GITEA=http://127.0.0.1:3000/

die() {
    printf 'shekel-scheduled-checks: %s\n' "$*" >&2
    exit 1
}

# check_by_hand: each file made by hand is there, root's alone, and says what it must.
check_by_hand() {
    local file owned
    for file in "${BY_HAND[@]}"; do
        [[ -f ${file} ]] || die "no ${file}: README.md, \"Before apply\", makes it"
        owned=$(stat -c '%U %a' "${file}")
        [[ ${owned} == "root 600" ]] || die "${file} must be root's, mode 0600: it is ${owned}"
    done
    grep -qE "^REPOSITORY=${GITEA//./\\.}[^/]+/[^/]+\.git$" "${CONF}/checks.env" \
        || die "${CONF}/checks.env must say REPOSITORY=${GITEA}OWNER/NAME.git"
    if ! grep -q '^username=.' "${CONF}/gitea" || ! grep -q '^password=.' "${CONF}/gitea"; then
        die "${CONF}/gitea must hold the two lines username=NAME and password=TOKEN"
    fi
    [[ $(<"${CONF}/github") =~ ^github_pat_[A-Za-z0-9_]+$ ]] \
        || die "${CONF}/github must hold one fine-grained GitHub token, github_pat_..., alone"
}

# check_needed UNIT: what the service UNIT, in this folder, runs is on this host, read from the
# unit itself: its program, unless it is the runner apply installs; the quill its PATH finds for
# josh; and the unit its failure starts, unless apply installs it.
check_needed() {
    local program path failure
    program=$(sed -n 's/^ExecStart=\([^ ]*\).*/\1/p' "$1")
    [[ ${program} == "${LIB}/${RUNNER}" || -x ${program} ]] \
        || die "no ${program} on this host, which ${1##*/} runs"
    path=$(sed -n 's/^Environment=PATH=//p' "$1")
    runuser -u josh -- env -i PATH="${path}" /bin/sh -c 'command -v quill' >/dev/null \
        || die "no quill for josh on ${1##*/}'s PATH, ${path}: the plan's client tells it"
    failure=$(sed -n 's/^OnFailure=\(.*@\)%n\(\.service\)$/\1\2/p' "$1")
    [[ -f ${1%/*}/${failure} ]] || systemctl cat "${failure}" >/dev/null 2>&1 \
        || die "no ${failure} on this host, which tells ${1##*/}'s failure"
}

# check_audit UNIT: git, and docker with buildx, for josh on the PATH of UNIT, the audit's
# service: its runner fetches with git, and exports uv with docker.
check_audit() {
    local path
    path=$(sed -n 's/^Environment=PATH=//p' "$1")
    runuser -u josh -- env -i PATH="${path}" /bin/sh -c 'command -v git' >/dev/null \
        || die "no git for josh on ${1##*/}'s PATH, ${path}"
    runuser -u josh -- env -i PATH="${path}" docker buildx version >/dev/null \
        || die "no docker buildx for josh on ${1##*/}'s PATH, ${path}"
}

cmd_apply() {
    [[ ${EUID} -eq 0 ]] || die "run as root"
    local here file unit
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    [[ -f ${here}/${RUNNER} ]] || die "run apply from the checkout: ${here} holds no ${RUNNER}"
    check_by_hand
    for unit in "${SERVICES[@]}"; do
        check_needed "${here}/${unit}"
    done
    check_audit "${here}/${AUDIT}"

    # Each folder josh's to read whatever the umask; -C writes a file only where it differs, and -v
    # says so.
    for file in "${PROGRAM[@]}"; do
        install -d -m 0755 "${LIB}/${file%/*}"
        install -C -v -m 0644 "${here}/../../${file}" "${LIB}/${file}"
    done
    install -C -v -m 0755 "${here}/${RUNNER}" "${LIB}/${RUNNER}"
    for unit in "${SERVICES[@]}" "${TIMERS[@]}"; do
        install -C -v -m 0644 "${here}/${unit}" "${UNIT_DIR}/${unit}"
    done
    systemctl daemon-reload
    systemctl enable --now "${TIMERS[@]}"
    echo "applied: both daily timers are on. Next: README.md, \"Check it\""
}

cmd_remove() {
    [[ ${EUID} -eq 0 ]] || die "run as root"
    local unit
    for unit in "${TIMERS[@]}" "${SERVICES[@]}"; do
        if [[ -f ${UNIT_DIR}/${unit} ]]; then
            if [[ ${unit} != *@.service ]]; then
                systemctl disable --now --no-warn "${unit}"
            fi
            rm -f "${UNIT_DIR}/${unit}"
        fi
    done
    # Left, a later apply would take each day since for a missed one, and run at once.
    for unit in "${TIMERS[@]}"; do
        rm -f "${STAMPS}/stamp-${unit}"
    done
    systemctl daemon-reload
    # A unit that failed stays listed as failed, its file gone, until this.
    systemctl reset-failed 'shekel-scheduled-checks*' 'shekel-workflow-audit*'
    rm -rf "${MADE[@]}" "${LIB}"
    echo "removed: no unit, program, or record of what was read, cloned or cached is left." \
        "Made by hand, and left: ${BY_HAND[*]}, the token in Gitea and the token on GitHub"
}

case "${1:-}" in
    apply) cmd_apply ;;
    remove) cmd_remove ;;
    *)
        sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
