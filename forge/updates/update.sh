#!/bin/bash
# The weekly update on this host (plan#4379; rulings plan#5013, plan#5023): the Monday lock
# refresh in its two halves, the publish of what it found, the daily queue with its notice of a
# release due, and Renovate's weekly run. A unit in this folder runs each command; README.md says
# how they are installed.
#
# WHO RUNS WHAT. tools/update/refresh.py runs package code: it builds each package the week's lock
# holds only as source, at releases nothing has judged yet. So it runs as an account of its own,
# which is handed no credential and can read no token (`run`). josh's account holds the update
# account's Gitea token and Renovate's: it hands the refresh what it needs first (`prepare`), reads
# what the refresh leaves as data after (`publish`), queues what is ready each day (`daily`) and
# runs Renovate (`renovate`).
#
# WHOSE CODE (ruling plan#5023). Each run reads dev's tip once and runs that commit's code alone.
# The Monday run's is the commit `prepare` copies: the refresh runs it, the publish runs it and
# builds each pull request on it, so what writes the week's results and what reads them are one
# commit. The daily run and Renovate's take the tip each fetches as it starts, so the queue judges
# a pull request by the rules CI's landing check holds it to, both dev's.
#
# THE CLONE is the working folder of every command but `run`: josh's, its origin REPOSITORY (from
# the environment, which /etc/shekel-update/update.env sets for each unit), made there from nothing
# by the first run. A command that uses it holds the lock on that folder for the whole run, so no
# two fetch, or move its checkout, at once. `publish` and `daily` move its checkout to their commit
# and sync its .venv to that commit's lock: the landing group alone, with that commit's uv and uv's
# own Python, as .github/actions/install-lock does. Its git reads josh's global settings never:
# they name the sessions' token for Gitea's address, which git would ask before the unit's. The
# clone's own settings name the update account's credential for that address, since the tools' git
# (tools/ci/gitcmd.py) drops every setting handed to it in the environment.
#
# SHARE is josh's folder, which the refresh's account reads and cannot write:
#   dev.git  a bare copy holding one branch, dev, at the commit `prepare` fetched. The refresh
#            clones it, and the publish runs it and names it as the dev commit the refresh read.
#            This branch is that commit's one record, and nothing the refresh writes names it.
#   uv/      the Dockerfile's uv at that commit (scripts/dockerfile_uv.sh, the one recipe, ruling
#            plan#4699). josh exports it, because Docker's socket gives whoever holds it root,
#            which the refresh's account must never hold.
# FOLDER is the refresh's account's own, which it alone writes and josh reads. Each run empties it
# first, whatever it holds, so nothing one week's package code left there reaches the next: a file
# beside work/ was read as settings by the next run's uv, which looks for them in each folder
# above its own (measured 2026-12-20, uv 0.13.17). Then it holds:
#   work/    the clone, uv's cache and Python, temporary files and the run's home
#   out/     the folder tools/update/folder.py lays out. The publish reads it as data
#            (folder.read), and refuses all of it where it holds anything else.
#
# Usage, each path absolute:
#   update.sh prepare SHARE         as josh, in the clone: fetches dev into SHARE/dev.git, and
#                                   exports that commit's uv into SHARE/uv
#   update.sh run SHARE FOLDER      as the refresh's account: clones SHARE/dev.git's dev into
#                                   FOLDER/work, installs the landing group with SHARE/uv, and runs
#                                   the refresh into FOLDER/out
#   update.sh publish SHARE FOLDER  as josh, in the clone: moved to the commit SHARE/dev.git holds
#                                   and synced with SHARE/uv, publishes FOLDER/out on Gitea from
#                                   that commit (tools/update/gitea_publish.py)
#   update.sh daily                 as josh, in the clone: moved to dev's tip and synced with that
#                                   commit's uv, queues each pull request ready to land
#                                   (tools/update/gitea_queue.py), then tells the plan of a release
#                                   due (tools/update/release_told.py), whatever the queue did
#   update.sh renovate              as josh, in the clone: runs Renovate once, as dev's tip's
#                                   forge/updates/docker-compose.yml says, with RENOVATE's token,
#                                   and fails unless its log says it did its work, as dev's tip's
#                                   renovate_run.py there reads it
#
# The credentials are systemd's, in CREDENTIALS_DIRECTORY, each in the two lines git's credential
# helpers answer with (username= and password=): `gitea` the update account's, which the clone's
# git reads, and `renovate` Renovate's account's. Run this file from an installed copy, never
# from a checkout: bash reads a script as it goes, and `publish` and `daily` move the clone's.
#
# Exit status: 0 done; 2 the command line or the environment was wrong; else the status of the
# command that failed: for `daily` the queue's where it failed, else the notice's; for `renovate`
# docker's where it failed, else the reading of the log's.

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
            echo "update.sh: ${path@Q} is not an absolute path" >&2
            exit 2
        fi
    done
}

# clone: the working folder locked for the rest of the run, made a repository whose origin is
# REPOSITORY if it is not one, its git handed the credential `gitea` for that address alone, and
# josh's global git settings left unread.
clone() {
    if [[ -z ${REPOSITORY:-} ]]; then
        echo "update.sh: REPOSITORY is not set: /etc/shekel-update/update.env sets it" >&2
        exit 2
    fi
    export GIT_CONFIG_GLOBAL=/dev/null
    # fd 9 is held by this shell and whatever it becomes (exec), so the lock lasts the run.
    # flock(1) takes the lock of a folder as this does, so the alert's unit takes this one.
    exec 9<.
    flock 9
    if [[ ! -d .git ]]; then
        git init --quiet
    fi
    if git remote get-url origin >/dev/null 2>&1; then
        git remote set-url origin "${REPOSITORY}"
    else
        git remote add origin "${REPOSITORY}"
    fi
    # shellcheck disable=SC2016 # git's shell expands it, as each git asks for the credential
    git config "credential.${REPOSITORY%/*/*}.helper" '!cat "$CREDENTIALS_DIRECTORY/gitea" #'
}

# fetched: dev fetched from origin, its commit printed.
fetched() {
    git fetch --quiet --no-tags origin "+refs/heads/dev:refs/remotes/origin/dev"
    git rev-parse --verify 'refs/remotes/origin/dev^{commit}'
}

# synced COMMIT UV: the checkout moved to COMMIT, whatever it held, and its .venv synced to that
# commit's lock by the uv in the folder UV.
synced() {
    git switch --quiet --detach --discard-changes "$1"
    UV_PYTHON_PREFERENCE=only-managed "$2/uv" sync --quiet --locked --only-group landing
}

# exported COMMIT DIR: COMMIT's own script, from its own tree, exports its own Dockerfile's uv
# into DIR, which is made anew.
exported() {
    local tree
    tree=$(mktemp -d)
    git archive "$1" | tar -x -C "${tree}"
    rm -rf -- "$2"
    "${tree}/scripts/dockerfile_uv.sh" "$2" || {
        rm -rf -- "${tree}"
        return 1
    }
    rm -rf -- "${tree}"
}

cmd_prepare() {
    local share=$1 copy=$1/dev.git commit
    # The refresh's account reads what this writes.
    umask 0022
    clone
    commit=$(fetched)
    if [[ ! -d ${copy} ]]; then
        git init --quiet --bare --initial-branch=dev "${copy}"
    fi
    git push --quiet --force "${copy}" "${commit}:refs/heads/dev"
    exported "${commit}" "${share}/uv"
    # BuildKit makes the folder it exports to readable by its owner alone, whatever the mask
    # (measured 2026-12-20, docker buildx on the rootless daemon).
    chmod -R a+rX -- "${share}/uv"
    echo "prepared: dev at ${commit}, with its uv"
}

cmd_run() {
    local share=$1 copy=$1/dev.git work=$2/work out=$2/out
    # The publish reads out/ as josh.
    umask 0022
    mkdir -p -- "$2"
    find "$2" -mindepth 1 -delete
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
    local share=$1 out=$2/out commit
    clone
    # The commit the refresh read, fetched from the copy that is its record, so the clone holds
    # it whatever has moved since.
    git fetch --quiet --no-tags "file://${share}/dev.git" "+refs/heads/dev:refs/shekel-update/read"
    commit=$(git rev-parse --verify 'refs/shekel-update/read^{commit}')
    synced "${commit}" "${share}/uv"
    exec .venv/bin/python -m tools.update.gitea_publish "${REPOSITORY}" "${out}" "${commit}"
}

cmd_daily() {
    local commit uv queue=0 notice=0
    clone
    commit=$(fetched)
    uv=$(mktemp -d)
    # shellcheck disable=SC2064 # uv is fixed now, and the trap removes what it names now
    trap "rm -rf -- '${uv}'" EXIT
    exported "${commit}" "${uv}/uv"
    synced "${commit}" "${uv}/uv"
    echo "daily: dev at ${commit}"
    .venv/bin/python -m tools.update.gitea_queue "${REPOSITORY}" || queue=$?
    .venv/bin/python -m tools.update.release_told || notice=$?
    if ((queue != 0)); then
        exit "${queue}"
    fi
    exit "${notice}"
}

cmd_renovate() {
    local token commit tree repository
    local -a ended=(0 0)
    token=$(sed -n 's/^password=//p' "${CREDENTIALS_DIRECTORY:-/nonexistent}/renovate" 2>/dev/null) \
        || true
    if [[ -z ${token} ]]; then
        echo "update.sh: no password in the credential renovate, which the unit hands in" \
            "CREDENTIALS_DIRECTORY" >&2
        exit 2
    fi
    clone
    commit=$(fetched)
    tree=$(mktemp -d)
    # shellcheck disable=SC2064 # tree is fixed now, and the trap removes what it names now
    trap "rm -rf -- '${tree}'" EXIT
    git archive "${commit}" forge/updates | tar -x -C "${tree}"
    # owner/name, as Renovate names a repository: REPOSITORY's path, its .git dropped.
    repository=${REPOSITORY#*://*/}
    repository=${repository%.git}
    echo "renovate: dev at ${commit}, ${repository}"
    # Renovate exits 0 for a run that did nothing, so what it logged is read too, by python3 -S as
    # it needs no package.
    RENOVATE_TOKEN=${token} RENOVATE_REPOSITORIES=${repository} \
        docker compose --file "${tree}/forge/updates/docker-compose.yml" run --rm --no-deps renovate \
        | python3 -S "${tree}/forge/updates/renovate_run.py" || ended=("${PIPESTATUS[@]}")
    if ((ended[0] != 0)); then
        exit "${ended[0]}"
    fi
    exit "${ended[1]}"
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
    daily:1) cmd_daily ;;
    renovate:1) cmd_renovate ;;
    *) usage ;;
esac
