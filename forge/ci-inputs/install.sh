#!/bin/bash
# The local copies of CI's inputs, installed on this host (task plan#4741).
#
# The server (server.py) answers CI's job machines in the publishers' place, and the filler
# (filler.py) fetches beforehand what each pushed commit pins.  apply puts in place:
#   - their programs, in LIB, and this script;
#   - the filler's account (sysusers.conf), and the store and the filler's own folder, its to
#     write; the server's account is systemd's, made as it starts;
#   - the server's certificate, in CERTIFICATE (certificate.sh): its key is root's, and ca.crt is
#     for a job machine's root disk to trust;
#   - the units, started: the server's socket, the filler, and the daily look at how old Debian's
#     packages are.
#
# Two files are made by hand first, since they say whose token reads which repositories
# (forge/gitea/README.md, "The filler's account"): CONF/filler.env and CONF/gitea.
#
# Usage, as root:
#   install.sh apply     install or update all of it; run from the checkout, after slot.sh apply.
#                        Run again, it changes nothing that is already so, and repairs what a failed
#                        run left
#   install.sh remove    take all of it away, every stored input included; the two files made by
#                        hand stay

set -euo pipefail
shopt -s inherit_errexit

# The slots' script, installed, and the network's that it reads: the helpers apply shares with
# them, and the journal the server's log goes to.  The proof has read it already (proof.sh).
if [[ -z ${SLOT_INSTALLED:-} ]]; then
    # shellcheck source=../ci-runner/slot.sh
    source /usr/local/sbin/shekel-ci-slot
fi

readonly INPUTS_INSTALLED=/usr/local/sbin/shekel-ci-inputs
readonly LIB=/usr/local/lib/shekel-ci-inputs
# Every module server.py, filler.py and debian.py are made of.
readonly PROGRAMS=(debian.py filler.py inputs.py pins.py publishers.py sandbox.py server.py stock.py
    store.py web.py)
readonly CONF=/etc/shekel-ci-inputs
readonly CERTIFICATE=${CONF}/certificate
readonly BY_HAND=("${CONF}/filler.env" "${CONF}/gitea")
readonly FILLER=shekel-ci-filler
readonly FILLER_SYSUSERS=/etc/sysusers.d/shekel-ci-inputs.conf
readonly STORE=/var/lib/shekel-ci/inputs
readonly STATE=/var/lib/shekel-ci/filler
# The units apply starts, and the two that these start.
readonly STARTED=(shekel-ci-inputs.socket shekel-ci-filler.service shekel-ci-debian-age.timer)
readonly UNITS=("${STARTED[@]}" shekel-ci-inputs.service shekel-ci-debian-age.service)

die() {
    printf 'shekel-ci-inputs: %s\n' "$*" >&2
    exit 1
}

# certificate_is_current: whether the certificate in place is whole, has not expired and names
# every site publishers.py lists, and no other.
certificate_is_current() {
    local named listed
    openssl verify -CAfile "${CERTIFICATE}/ca.crt" "${CERTIFICATE}/server.pem" >/dev/null 2>&1 \
        || return 1
    named="$(openssl x509 -in "${CERTIFICATE}/server.pem" -noout -ext subjectAltName \
        | grep -o 'DNS:[^,]*' | sort)"
    listed="$(python3 -EsB "${LIB}/publishers.py" | sed 's/^/DNS:/' | sort)"
    [[ ${named} == "${listed}" ]]
}

# make_certificate HERE: a new authority and the certificate it signs, put in place whole.
make_certificate() {
    rm -rf "${CERTIFICATE}.new"
    "$1/certificate.sh" "${CERTIFICATE}.new"
    chmod 0644 "${CERTIFICATE}.new/ca.crt"
    chmod 0755 "${CERTIFICATE}.new"
    rm -rf "${CERTIFICATE}"
    mv "${CERTIFICATE}.new" "${CERTIFICATE}"
    echo "made a new authority, ${CERTIFICATE}/ca.crt: a job machine's root disk must hold it"
}

# stale UNIT FILE...: whether UNIT has run since before any FILE was written.
stale() {
    local file
    for file in "${@:2}"; do
        # shellcheck disable=SC2310 # a predicate: its status is the answer
        if outdated "$1" "${file}"; then
            return 0
        fi
    done
    return 1
}

# Each step asks the live state, never what this run wrote, as network.sh's apply does.
cmd_inputs_apply() {
    need_root
    local here file unit installed
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    [[ -f ${here}/certificate.sh ]] || die "run apply from the checkout: ${here} holds no certificate.sh"
    for file in "${BY_HAND[@]}"; do
        [[ -f ${file} ]] || die "no ${file}: forge/gitea/README.md, \"The filler's account\", makes it"
    done
    grep -q '^REPOSITORIES=.' "${CONF}/filler.env" \
        || die "${CONF}/filler.env sets no REPOSITORIES: forge/gitea/README.md, \"The filler's account\", makes it"

    # The filler's sandbox (sandbox.py).  Kept as a package of its own right, or a cleanup of the
    # ones nothing needs could take it.
    if ! pacman -Qqe bubblewrap >/dev/null 2>&1; then
        pacman -D --asexplicit bubblewrap
    fi

    put "${INPUTS_INSTALLED}" 0755 cat "${BASH_SOURCE[0]}"
    install -d -m 0755 "${LIB}"
    for file in "${PROGRAMS[@]}"; do
        put "${LIB}/${file}" 0644 cat "${here}/${file}"
    done
    for installed in "${LIB}"/*; do
        if [[ " ${PROGRAMS[*]} " != *" ${installed##*/} "* ]]; then
            rm -rf "${installed}"
            echo "deleted ${installed}: no program of this version"
        fi
    done

    put "${FILLER_SYSUSERS}" 0644 cat "${here}/sysusers.conf"
    systemd-sysusers "${FILLER_SYSUSERS}"
    install -d -o "${FILLER}" -g "${FILLER}" -m 0755 "${STORE}"
    install -d -o "${FILLER}" -g "${FILLER}" -m 0700 "${STATE}"

    # shellcheck disable=SC2310 # a predicate: its status is the answer
    if ! certificate_is_current; then
        make_certificate "${here}"
    fi

    for unit in "${UNITS[@]}"; do
        put "${UNIT_DIR}/${unit}" 0644 cat "${here}/${unit}"
    done
    systemctl daemon-reload
    for unit in "${UNITS[@]}"; do
        # shellcheck disable=SC2310 # a predicate: its status is the answer
        if stale "${unit}" "${UNIT_DIR}/${unit}" "${LIB}"/*.py "${CERTIFICATE}/server.pem" "${BY_HAND[@]}"; then
            systemctl stop "${unit}"
            echo "stopped ${unit}, to start on what is in place now"
        elif systemctl is-failed --quiet "${unit}"; then
            systemctl reset-failed "${unit}"
        fi
    done
    systemctl enable --now "${STARTED[@]}"
    echo "applied: the server's socket, the filler and the daily look are running." \
        "Next: the proof, install-test.sh"
}

cmd_inputs_remove() {
    need_root
    local unit
    for unit in "${UNITS[@]}"; do
        if [[ -f ${UNIT_DIR}/${unit} ]]; then
            systemctl disable --now --no-warn "${unit}"
            rm -f "${UNIT_DIR}/${unit}"
        fi
    done
    systemctl daemon-reload
    if id -u "${FILLER}" >/dev/null 2>&1; then
        userdel "${FILLER}"
    fi
    rm -f "${FILLER_SYSUSERS}"
    rm -rf "${STORE}" "${STATE}" "${CERTIFICATE}" "${LIB}"
    rm -f "${INPUTS_INSTALLED}"
    echo "removed: no unit, account, program, certificate or stored input is left." \
        "Made by hand, and left: ${BY_HAND[*]}, and the filler's account in Gitea"
}

# The proof sources this file for the names above.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    case "${1:-}" in
        apply) cmd_inputs_apply ;;
        remove) cmd_inputs_remove ;;
        *)
            sed -n '/^# Usage/,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
            exit 2
            ;;
    esac
fi
