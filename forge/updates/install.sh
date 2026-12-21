#!/bin/bash
# The weekly update, installed on this host (plan#4379; rulings plan#4999, plan#5013, plan#5023).
# README.md says what each part does and how to run it by hand. apply puts in place:
#   - in LIB, update.sh, which every unit but the alert runs, and the alert's own program (ALERT);
#   - the refresh's account (sysusers.conf), and the folders under STATE, each its owner's to write:
#     clone and keyed josh's alone, share josh's for the refresh's account to read, refresh that
#     account's for josh to read;
#   - the units, and the two weekly timers started: Renovate's and the Monday update's. The daily
#     queue's timer is turned on by hand once Gitea runs a merge queue (README.md).
#
# Three files are made by hand first, since they say which repository and whose tokens (README.md,
# "Before apply"): CONF/update.env, CONF/gitea and CONF/renovate.
#
# Usage, as root:
#   install.sh apply     install or update all of it; run from the checkout. Run again, it changes
#                        nothing that is already so, and repairs what a failed run left
#   install.sh remove    take all of it away, the clone and the refresh's folder included; the
#                        three files made by hand stay, and the accounts in Gitea

set -euo pipefail
shopt -s inherit_errexit

readonly LIB=/usr/local/lib/shekel-update
# The alert's program, from the checkout's root: tools/update/host_alert.py and each file it loads.
# Installed, so it is there whatever a run did or never did (ruling plan#5159): the clone holds no
# file until a publish has moved its checkout, and an alert run from it found no program (measured
# 2026-12-21, the refresh made to fail on a fresh install).
readonly ALERT=(tools/__init__.py tools/ci/__init__.py tools/ci/environment.py
    tools/ci/plan_door.py tools/update/__init__.py tools/update/alert.py
    tools/update/host_alert.py tools/update/host_teller.py tools/update/teller.py)
readonly CONF=/etc/shekel-update
readonly BY_HAND=("${CONF}/update.env" "${CONF}/gitea" "${CONF}/renovate")
readonly REFRESHER=shekel-update-refresh
readonly SYSUSERS=/etc/sysusers.d/shekel-update.conf
readonly STATE=/var/lib/shekel-update
readonly UNIT_DIR=/etc/systemd/system
# Where systemd keeps when each Persistent= timer last fired, past the unit's own removal.
readonly STAMPS=/var/lib/systemd/timers
# The timers apply starts, and every unit it installs.
readonly STARTED=(shekel-update-renovate.timer shekel-update-prepare.timer)
readonly UNITS=(shekel-update-prepare.service shekel-update-prepare.timer
    shekel-update-refresh.service shekel-update-publish.service shekel-update-daily.service
    shekel-update-daily.timer shekel-update-renovate.service shekel-update-renovate.timer
    shekel-update-alert@.service)
# What the units run beside update.sh: git and flock for every one, docker for the exports and
# Renovate, gcc and pg_config for the refresh's psycopg-c build.
readonly NEEDED=(git flock docker gcc pg_config python3)
# The address the units' git credential helper answers for: the repository must be on it.
readonly GITEA=http://127.0.0.1:3000/

die() {
    printf 'shekel-update: %s\n' "$*" >&2
    exit 1
}

need_root() {
    [[ ${EUID} -eq 0 ]] || die "run as root"
}

# put FILE MODE COMMAND...: write COMMAND's output to FILE when it differs.
put() {
    local file=$1 mode=$2 tmp
    tmp="$(mktemp "${file}.XXXXXX")"
    "${@:3}" >"${tmp}"
    chmod "${mode}" "${tmp}"
    if [[ -f ${file} ]] && cmp -s "${tmp}" "${file}"; then
        rm -f "${tmp}"
    else
        mv "${tmp}" "${file}"
        echo "wrote ${file}"
    fi
}

# check_by_hand: each file made by hand is there, root's alone, and says what it must.
check_by_hand() {
    local file owned
    for file in "${BY_HAND[@]}"; do
        [[ -f ${file} ]] || die "no ${file}: README.md, \"Before apply\", makes it"
        owned=$(stat -c '%U %a' "${file}")
        [[ ${owned} == "root 600" ]] || die "${file} must be root's, mode 0600: it is ${owned}"
    done
    grep -qE "^REPOSITORY=${GITEA//./\\.}[^/]+/[^/]+\.git$" "${CONF}/update.env" \
        || die "${CONF}/update.env must say REPOSITORY=${GITEA}OWNER/NAME.git"
    for file in "${CONF}/gitea" "${CONF}/renovate"; do
        if ! grep -q '^username=.' "${file}" || ! grep -q '^password=.' "${file}"; then
            die "${file} must hold the two lines username=NAME and password=TOKEN"
        fi
    done
}

cmd_apply() {
    need_root
    local here tool file unit
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    [[ -f ${here}/update.sh ]] || die "run apply from the checkout: ${here} holds no update.sh"
    check_by_hand
    for tool in "${NEEDED[@]}"; do
        command -v "${tool}" >/dev/null || die "no ${tool} on this host, which the units run"
    done

    install -d -m 0755 "${LIB}"
    put "${LIB}/update.sh" 0755 cat "${here}/update.sh"
    for file in "${ALERT[@]}"; do
        install -d -m 0755 "${LIB}/${file%/*}"
        put "${LIB}/${file}" 0644 cat "${here}/../../${file}"
    done

    # No package makes this folder, so a fresh host has none.
    install -d -m 0755 "${SYSUSERS%/*}"
    put "${SYSUSERS}" 0644 cat "${here}/sysusers.conf"
    systemd-sysusers "${SYSUSERS}"
    install -d -o root -g root -m 0755 "${STATE}"
    install -d -o josh -g josh -m 0700 "${STATE}/clone" "${STATE}/keyed"
    install -d -o josh -g josh -m 0755 "${STATE}/share"
    install -d -o "${REFRESHER}" -g "${REFRESHER}" -m 0755 "${STATE}/refresh"

    for unit in "${UNITS[@]}"; do
        put "${UNIT_DIR}/${unit}" 0644 cat "${here}/${unit}"
    done
    systemctl daemon-reload
    systemctl enable --now "${STARTED[@]}"
    echo "applied: Renovate's and the Monday update's timers are on, the daily queue's is not." \
        "Next: README.md, \"Check it\""
}

cmd_remove() {
    need_root
    local unit
    for unit in "${UNITS[@]}"; do
        if [[ -f ${UNIT_DIR}/${unit} ]]; then
            if [[ ${unit} != *@.service ]]; then
                systemctl disable --now --no-warn "${unit}"
            fi
            rm -f "${UNIT_DIR}/${unit}"
        fi
        # Left, a later apply would take each Monday since for a missed one, and run at once.
        rm -f "${STAMPS}/stamp-${unit}"
    done
    systemctl daemon-reload
    # A unit that failed stays listed as failed, its file gone, until this (measured 2026-12-21).
    systemctl reset-failed 'shekel-update-*'
    if id -u "${REFRESHER}" >/dev/null 2>&1; then
        userdel "${REFRESHER}"
    fi
    rm -f "${SYSUSERS}"
    rm -rf "${STATE}" "${LIB}"
    docker image ls --quiet renovate/renovate | sort -u | xargs --no-run-if-empty docker image rm
    echo "removed: no unit, account, folder, program or Renovate image is left." \
        "Made by hand, and left: ${BY_HAND[*]}, and the two accounts in Gitea"
}

case "${1:-}" in
    apply) cmd_apply ;;
    remove) cmd_remove ;;
    *)
        sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
