#!/bin/bash
# The Monday lock refresh on this host, in two halves (plan#4379; ruling plan#5013).
#
# tools/update/refresh.py runs package code: it builds each package the week's lock holds only as
# source, at releases nothing has judged yet. So it runs as an account of its own, which is handed
# no credential and can read no token (`run`). josh's account holds the update account's Gitea
# token: it hands the refresh what it needs first (`prepare`), and reads what the refresh leaves
# as data after (`publish`).
#
# SHARE is josh's folder, which the refresh's account reads and cannot write:
#   dev.git  a bare copy holding one branch, dev, at the commit `prepare` fetched. The refresh
#            clones it, and the publish names it as the dev commit the refresh read. This branch
#            is that commit's one record, and nothing the refresh writes names it.
#   uv/      the Dockerfile's uv at that commit (scripts/dockerfile_uv.sh, the one recipe, ruling
#            plan#4699). josh exports it, because Docker's socket gives whoever holds it root,
#            which the refresh's account must never hold.
# FOLDER is the refresh's account's own, which it alone writes and josh reads:
#   work/    the clone, uv's cache and Python, temporary files and the run's home. It is made
#            anew each run, so nothing one week's package code left behind reaches the next.
#   out/     the folder tools/update/folder.py lays out, made anew each run. The publish reads it
#            as data (folder.read), and refuses all of it where it holds anything else.
#
# Usage, each path absolute:
#   refresh.sh prepare SHARE         as josh, at the root of the clone the publish pushes from:
#                                    fetches dev from its origin into SHARE/dev.git, and exports
#                                    that commit's uv into SHARE/uv
#   refresh.sh run SHARE FOLDER      as the refresh's account: clones SHARE/dev.git's dev into
#                                    FOLDER/work, installs the landing group with SHARE/uv and
#                                    uv's own Python, as .github/actions/install-lock does, and
#                                    runs the refresh into FOLDER/out
#   refresh.sh publish SHARE FOLDER  as josh, at the root of that clone, whose .venv holds the
#                                    landing group: publishes FOLDER/out on Gitea from the dev
#                                    commit SHARE/dev.git holds (tools/update/gitea_publish.py)
#
# `prepare` leaves the clone's checkout where it was. The units that run these in turn, the two
# accounts and the commit the clone's code is at are plan#5005's. Run this file from an installed
# copy, never from a checkout that something may move while it runs: bash reads a script as it
# goes.
#
# Exit status: 0 done; 2 the command line was wrong; else the status of the command that failed.

set -euo pipefail
shopt -s inherit_errexit

usage() {
    sed -n '/^# Usage/,/^#$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit 2
}

# absolute PATH...: exits 2 unless each PATH is absolute.
absolute() {
    local path
    for path in "$@"; do
        if [[ ${path} != /* ]]; then
            echo "refresh.sh: ${path@Q} is not an absolute path" >&2
            exit 2
        fi
    done
}

cmd_prepare() {
    local share=$1 copy=$1/dev.git commit tree
    # The refresh's account reads what this writes.
    umask 0022
    git fetch --quiet --no-tags origin "+refs/heads/dev:refs/remotes/origin/dev"
    commit=$(git rev-parse --verify 'refs/remotes/origin/dev^{commit}')
    if [[ ! -d ${copy} ]]; then
        git init --quiet --bare --initial-branch=dev "${copy}"
    fi
    git push --quiet --force "${copy}" "${commit}:refs/heads/dev"

    # The commit's own tree, so its own script exports its own Dockerfile's uv.
    tree=$(mktemp -d)
    # shellcheck disable=SC2064 # tree is fixed now, and the trap removes what it names now
    trap "rm -rf -- '${tree}'" EXIT
    git archive "${commit}" | tar -x -C "${tree}"
    rm -rf -- "${share}/uv"
    "${tree}/scripts/dockerfile_uv.sh" "${share}/uv"
    # BuildKit makes the folder it exports to readable by its owner alone, whatever the mask
    # (measured 2026-12-20, docker buildx on the rootless daemon).
    chmod -R a+rX -- "${share}/uv"
    echo "prepared: dev at ${commit}, with its uv"
}

cmd_run() {
    local share=$1 copy=$1/dev.git work=$2/work out=$2/out
    # The publish reads out/ as josh.
    umask 0022
    rm -rf -- "${work}" "${out}"
    mkdir -p -- "${work}/tmp"
    export HOME=${work} TMPDIR=${work}/tmp UV_CACHE_DIR=${work}/cache \
        UV_PYTHON_INSTALL_DIR=${work}/python UV_PYTHON_PREFERENCE=only-managed \
        PATH=${share}/uv:${PATH}
    # git refuses a repository another account owns unless told it is safe (measured
    # 2026-12-20, git 2.56.1). A file:// address copies the objects through git's own transport,
    # where a bare path would link josh's files into the clone.
    git -c "safe.directory=${copy}" clone --quiet --depth 1 --branch dev "file://${copy}" \
        "${work}/checkout"
    cd "${work}/checkout"
    uv sync --locked --only-group landing
    exec .venv/bin/python -m tools.update.refresh "${out}"
}

cmd_publish() {
    local share=$1 out=$2/out commit origin
    commit=$(git --git-dir="${share}/dev.git" rev-parse --verify 'refs/heads/dev^{commit}')
    origin=$(git remote get-url origin)
    exec .venv/bin/python -m tools.update.gitea_publish "${origin}" "${out}" "${commit}"
}

case "${1:-}:$#" in
    prepare:2)
        absolute "$2"
        cmd_prepare "$2"
        ;;
    run:3)
        absolute "$2" "$3"
        cmd_run "$2" "$3"
        ;;
    publish:3)
        absolute "$2" "$3"
        cmd_publish "$2" "$3"
        ;;
    *) usage ;;
esac
