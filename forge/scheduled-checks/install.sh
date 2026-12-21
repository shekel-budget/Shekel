#!/bin/bash
# The scheduled checks' alert, installed on this host (step#4378; ruling#5416, ruling#5417).
# README.md says what it does and how to run it by hand. apply puts in place:
#   - in LIB, the program, tools/update/scheduled_alert.py, and each file it loads (PROGRAM);
#   - the service and its daily timer, the timer started.
# systemd makes the service's state folder, josh's, the first time it starts it (StateDirectory=).
#
# Two files are made by hand first, since they say which repository and whose token (README.md,
# "Before apply"): CONF/checks.env and CONF/gitea.
#
# Usage, as root:
#   install.sh apply     install or update all of it; run from the checkout. Run again, it changes
#                        nothing that is already so, and repairs what a failed run left
#   install.sh remove    take all of it away, what was read included; the two files made by hand
#                        stay, and the token in Gitea

set -euo pipefail
shopt -s inherit_errexit

readonly LIB=/usr/local/lib/shekel-scheduled-checks
# The program, from the checkout's root: tools/update/scheduled_alert.py and each file it loads.
# Installed, so neither an install of packages nor a run of either check can stop it (ruling#5159).
readonly PROGRAM=(tools/__init__.py tools/ci/__init__.py tools/ci/environment.py
    tools/ci/plan_door.py tools/update/__init__.py tools/update/alert.py
    tools/update/gitea_access.py tools/update/host_teller.py tools/update/scheduled_alert.py
    tools/update/teller.py)
readonly CONF=/etc/shekel-scheduled-checks
readonly BY_HAND=("${CONF}/checks.env" "${CONF}/gitea")
readonly SERVICE=shekel-scheduled-checks.service
readonly TIMER=shekel-scheduled-checks.timer
readonly STATE=/var/lib/shekel-scheduled-checks
readonly UNIT_DIR=/etc/systemd/system
# Where systemd keeps when a Persistent= timer last fired, past the unit's own removal.
readonly STAMPS=/var/lib/systemd/timers
# The address the program asks: the repository must be on it.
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
}

# check_needed UNIT: what the service UNIT runs is on this host, read from the unit itself: its
# interpreter, the quill its PATH finds for josh, and the unit its failure starts, which pushes.
check_needed() {
    local interpreter path failure
    interpreter=$(sed -n 's/^ExecStart=\([^ ]*\) .*/\1/p' "$1")
    [[ -x ${interpreter} ]] || die "no ${interpreter} on this host, which the service runs"
    path=$(sed -n 's/^Environment=PATH=//p' "$1")
    runuser -u josh -- env -i PATH="${path}" /bin/sh -c 'command -v quill' >/dev/null \
        || die "no quill for josh on the service's PATH, ${path}: the plan's client tells it"
    failure=$(sed -n 's/^OnFailure=\(.*@\)%n\(\.service\)$/\1\2/p' "$1")
    systemctl cat "${failure}" >/dev/null 2>&1 \
        || die "no ${failure} on this host, which pushes the service's failure to Josh"
}

cmd_apply() {
    [[ ${EUID} -eq 0 ]] || die "run as root"
    local here file unit
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    [[ -f ${here}/${SERVICE} ]] || die "run apply from the checkout: ${here} holds no ${SERVICE}"
    check_by_hand
    check_needed "${here}/${SERVICE}"

    # Each folder josh's to read whatever the umask; -C writes a file only where it differs, and -v
    # says so.
    for file in "${PROGRAM[@]}"; do
        install -d -m 0755 "${LIB}/${file%/*}"
        install -C -v -m 0644 "${here}/../../${file}" "${LIB}/${file}"
    done
    for unit in "${SERVICE}" "${TIMER}"; do
        install -C -v -m 0644 "${here}/${unit}" "${UNIT_DIR}/${unit}"
    done
    systemctl daemon-reload
    systemctl enable --now "${TIMER}"
    echo "applied: the daily timer is on. Next: README.md, \"Check it\""
}

cmd_remove() {
    [[ ${EUID} -eq 0 ]] || die "run as root"
    local unit
    for unit in "${TIMER}" "${SERVICE}"; do
        if [[ -f ${UNIT_DIR}/${unit} ]]; then
            systemctl disable --now --no-warn "${unit}"
            rm -f "${UNIT_DIR}/${unit}"
        fi
    done
    # Left, a later apply would take each day since for a missed one, and run at once.
    rm -f "${STAMPS}/stamp-${TIMER}"
    systemctl daemon-reload
    # A unit that failed stays listed as failed, its file gone, until this.
    systemctl reset-failed 'shekel-scheduled-checks*'
    rm -rf "${STATE}" "${LIB}"
    echo "removed: no unit, program or record of what was read is left." \
        "Made by hand, and left: ${BY_HAND[*]}, and the token in Gitea"
}

case "${1:-}" in
    apply) cmd_apply ;;
    remove) cmd_remove ;;
    *)
        sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
