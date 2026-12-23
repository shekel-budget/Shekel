#!/usr/bin/env bash
# The README's install and update commands, run as written on images and
# files no release has published.  tools/ci/deploy_runs.py sources this ahead
# of each command block it takes from README.md.
#
# Each image the deploys install was built on this daemon and is in no
# registry: the pull request's, and main's release, which CI builds from
# main's commit rather than pulling it (ruling#5132).  Their files come from
# this checkout's git: a pull request's are on no branch GitHub serves, and
# CI's own machines reach no GitHub.  So two commands are stood in for, and
# every other one runs as the README writes it:
#
#   docker  asks no registry for the image the block installs, which the
#           daemon holds.  Anything else a block runs reaches docker
#           unchanged.
#   curl    takes a file of the repository from git, at the commit the block
#           asks GitHub for it at.
#
# Reads:
#   BUILT     the image the block installs, on this daemon
#   REVISION  the commit it was built from, which its build does not label
#   CHECKOUT  a checkout whose git holds every commit a block names

# docker ARGS...: docker, with the image the block installs never asked of a
# registry.
docker() {
    case "${1-} ${2-}" in
        "pull ${BUILT}")
            command docker image inspect --format 'held: {{.Id}}' "${BUILT}"
            ;;
        "image inspect")
            if [ "${!#}" = "${BUILT}" ]; then
                echo "${REVISION}"
            else
                command docker "$@"
            fi
            ;;
        "compose pull") command docker compose pull --quiet --policy missing "${@:3}" ;;
        # Over the app service's own `pull_policy: always`.
        "compose up") command docker compose up --pull missing "${@:3}" ;;
        *) command docker "$@" ;;
    esac
}

# curl -f -O URL, curl -f -o FILE URL: the two forms the download block uses.
curl() {
    local url="${!#}" file at
    case "$*" in
        "-f -O ${url}") file="${url##*/}" ;;
        "-f -o ${3-} ${url}") file="$3" ;;
        *)
            echo "ERROR: no stand-in for: curl $*" >&2
            return 2
            ;;
    esac
    # https://raw.githubusercontent.com/OWNER/REPOSITORY/COMMIT/PATH
    at="${url#https://raw.githubusercontent.com/*/*/}"
    if [ "${at}" = "${url}" ]; then
        echo "ERROR: not a file of the repository: ${url}" >&2
        return 2
    fi
    git -C "${CHECKOUT}" show "${at%%/*}:${at#*/}" >"${file}"
}
