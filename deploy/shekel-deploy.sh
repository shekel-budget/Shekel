#!/usr/bin/bash -p
# shekel-deploy.sh -- pull, verify, and roll shekel-prod-app to a new image.
#
# Usage:
#   shekel-deploy.sh                   # pull :latest and deploy if new
#   shekel-deploy.sh sha256:abc...     # deploy that digest, from the image's address
#   shekel-deploy.sh --rollback <address>@sha256:abc...
#                                      # return to an image this machine holds
#   shekel-deploy.sh --dry-run         # show the plan, change nothing
#   shekel-deploy.sh --dump-only       # dump the database, print the dump's path
#   shekel-deploy.sh -h | --help
#   shekel-deploy-unchecked.sh ...     # the same, checking no signature:
#                                      # the emergency command
#   shekel-restore.sh <address>@sha256:abc... <dump>
#                                      # restore a dump a deploy took and
#                                      # return to that version: the restore
#                                      # after a failed release
#   shekel-restore-unchecked.sh ...    # the same, to a version the record
#                                      # does not hold
#
# Every run dumps the database before it touches the pin, and refuses to
# re-pin when the previous image cannot resolve the schema revision the
# database has been left at.  The notes below say why.
#
# The signature check is not an option (step#5223).  A deploy started as
# shekel-deploy.sh checks every new target's signature, and no argument turns
# that off.  The emergency command, deploy/shekel-deploy-unchecked.sh, a link
# to this file, is the same deploy checking no signature, and says so in its
# output and its alert.  Which of the two runs is the name it was started by,
# so a caller of production's `shekel-deploy`, which starts shekel-deploy.sh
# by a path of its own (deploy/shekel-deploy-launcher.sh), cannot reach the
# other: `shekel-deploy-unchecked`, the launcher started by that name, is
# outside the `sudo` rule that lets an account run `shekel-deploy`.
#
# The files a deploy runs with are the target's own (ruling#5295,
# ruling#5433).  Production's files, this tree and the compose files among
# them, are one package, PRODUCTION_PACKAGE, installed from a commit of main
# by `shekel-install <commit>`; its version names that commit.  A deploy and
# its dry run refuse while pacman says the package installed was built from
# another commit than the one the target's label names, or that a file of it
# is changed or missing since, and name the install of that commit's files.
# A rollback, by hand or automatic, warns instead and goes on.
#
# --rollback takes the full reference of an image this machine's docker holds,
# the previous pin, as a refusal prints it whole or a deploy printed it as its
# `current pin:`, and does by hand what the automatic rollback does: it runs
# the copy held here, pulls no version and checks no signature.  The image's
# address may serve it no longer, and after a move its signature names the
# repository's earlier home, which the signature check refuses.  So it returns
# only to a version in root's record of checked versions, one that passed the
# check here and ran healthy here (CHECKED_VERSIONS, ruling#5291), and so
# does the automatic rollback.  A previous pin that is not in it, as after the
# emergency command, is checked in the pre-flight and added when the app runs
# it healthy and its signature passes (`admit_previous`).  Otherwise the
# pre-flight says why, and a failure is then refused rather than re-pinned.
# A --rollback to a reference the record does not name, or the daemon does
# not hold, is refused before anything is touched.  The rest is a deploy's:
# the stamp pre-flight, the dump, the rewrite, the health wait and the
# automatic rollback of a failure.  It takes --dry-run, and no digest.  The
# emergency command consults no record.
#
# --dump-only takes no other argument (-h aside).  It takes the same dump a
# deploy takes, through the same function, and prints the dump's path as its
# last line.  Beyond the daemon check, the database's running-check, the
# dump and its readback it makes no call: it pulls nothing, writes no pin,
# and starts, stops or recreates no container.  The same-day production dump a release rehearsal
# restores is taken here and nowhere else (card X-cx L9, the coordinator's
# ruling under R-BAL207).
#
# shekel-restore.sh, a third entry and a link to this file, is production's
# restore after a failed release whose migrations committed (ruling#5486), and
# the `sudo` rule does not name it, so it asks for its caller's password.  It
# takes the full reference of a version root's record holds and the full path
# of a dump a deploy took, a .dump in the folder of dumps, and asks the version
# what a rollback's pre-flight asks its target, of the database the dump holds:
# whether it resolves the dump's stamp and can run under the compose files in
# place.  A no refuses with nothing changed.  Then it stops the app, writes
# the version to the pin, restores the dump with the tree's scripts/restore.sh,
# which starts the app again, and checks that both containers run the version
# healthy, alerting either way.  It takes no other argument (-h aside).
#
# shekel-restore-unchecked.sh, the fourth entry, is that restore asking no
# record, as the emergency command is the deploy asking none: the way back to a
# version the emergency command left running, or a failed deploy did, once a
# later release has migrated the database and failed.  It says UNCHECKED in its
# output and its alert, adds nothing to the record, and is outside the `sudo`
# rule as the restore is.  A refusal names whichever of the two takes the
# version it returns to (`return_commands`).

# ── Where it runs, and what it reads ───────────────────────────────
# Production runs the copy root installed, in a tree only root writes: this
# file, deploy/_shekel_deploy_lib.sh beside it, which holds the run's helpers
# but four (where it is loaded says which; ruling#3544),
# deploy/_shekel_deploy_refusals.sh, which holds the refusals a failed deploy
# ends with, deploy/_shekel_deploy_run.sh, which holds the deploy's run from
# its target to its end, deploy/_shekel_deploy_major.sh, which holds the
# database's move to another PostgreSQL major, and
# deploy/_shekel_deploy_restore.sh, which holds the restore's;
# scripts/_container_lib.sh at ../scripts/ (ruling R-BAL254); and its settings
# file, deploy/shekel-deploy.conf beside it (the Settings block below).  A tree
# without any of the seven refuses to start, naming itself and the file it
# lacks, before it touches anything.  The restore runs the tree's
# scripts/restore.sh and the library it loads, scripts/_backup_lib.sh, and
# checks both before it runs them.  The tree is found through `readlink -f`
# of this file, so a link to it runs it in place.  Production starts it as a
# unit of root's service manager, through deploy/shekel-deploy-launcher.sh
# beside it, which its `shekel-deploy` links to; that file's header says why.
#
# Nothing of the environment it was started in reaches a run (step#5223).  The
# first line's -p stops bash reading BASH_ENV and importing exported functions,
# a `docker` among them; the first lines start the script again with PATH and
# HOME alone, fixed, and fix the umask and the working folder; and docker,
# cosign and curl are named by full path.  So no caller's SHEKEL_IMAGE, which
# compose would put above .env's, DOCKER_CONFIG, DOCKER_HOST, PATH or home
# folder decides what a deploy does: its settings are its tree's alone.
#
# Before it loads or reads a file, it checks it (`trusted`): the file, every
# folder above it and every link met on the way to it must be owned by root or
# by the account running this, and writable by no other.  A folder above a
# path may be writable by others only when it is sticky, as /tmp is, since
# none of them can then rename or remove an entry they do not own.  The check
# covers this file and the path it was started by, its libraries and settings,
# docker, cosign and curl, the ntfy token, the dumps' folder, and the stack's
# folder and every entry in it, which compose reads.  An account other than
# root that can write any of them could decide what root's deploy does, so the
# run stops there, having changed nothing.

# ── F-8, and what this script does about it ────────────────────────
# Plan step R-F8, ruling R-R14.  Migrations run at step 3 of the deploy
# (scripts/deploy.sh), BEFORE the health check, so a failed deploy can leave
# the database stamped at a revision the other image's Alembic tree does not
# contain.  That image's deploy then dies at step 3 too, and re-pinning it
# turns one dead container into two -- reproduced on revision d4a71f6e30bb as
# `CommandError: Can't locate revision`.
#
# Since card step#2166 the deploy runs in the MIGRATE service, a one-shot from
# the app's image that `docker compose up -d app` runs, and waits on, before it
# starts the app: a deploy that fails fails the `up`, leaving the app's new
# container created and not started.  The app's own entrypoint runs no
# migration.  So "step 3" below is the migrate container's, and its log is the
# one that says why a deploy failed.
#
# THE QUESTION IS NOT "does this release add migrations".  That is directional,
# and it gets the rollback case backwards: deploying an OLDER image adds
# nothing while being exactly the image that cannot resolve today's schema.
# The question is "can image X resolve the revision the database is stamped
# at", asked of the real `alembic_version` row.  So:
#
#   * before anything is written, the TARGET must be able to resolve the
#     revision the database is stamped at now -- otherwise it would die at
#     step 3 and the deploy is refused up front;
#   * every deploy takes a pg_dump -Fc first; no dump, no deploy;
#   * after a failure the stamp is RE-READ, and the pin is reverted only if
#     the previous image can resolve what the database now says.  Otherwise
#     the script names the dump and stops.  A release that migrated nothing
#     leaves the stamp untouched, so it still rolls back automatically -- 6 of
#     the last 10 releases were pure digest reverts.
#
# Since plan step balance:X-cv, the deploy's step 3 is ONE transaction: the
# migrations, the reference seed and the audit-trigger check in
# `scripts/init_database.py` commit together or not at all (the ledger hooks
# did too, until task#3077).  So a failure INSIDE step 3 -- a failed
# migration or seed, a missing audit trigger -- leaves the stamp unmoved, and
# this script re-pins the previous image even for a migration-bearing release.
# Only a failure AFTER step 3 has committed (the deploy's step 4, the first
# user's seed, or the health check) leaves the new stamp, and that is the case
# the refusal still meets.  A re-pin is not a recovery when the fault is in
# something both images meet: a missing audit trigger is counted by every
# image since C-13, so the previous image refuses the same database and this
# script ends
# "rollback container also unhealthy" (docs/runbook/2_deployment.md s.2.3 names the repair).
# The re-read stamp is still the only question; since X-cv it is read only
# once nothing that could still commit is running -- since card step#2166 the
# migrate container, where step 3 runs, is STOPPED if it is -- and FOR SHARE,
# so a step 3 still in flight cannot commit behind the read
# (`stop_failed_container`, `db_stamped_revisions`).  The failed new app is
# stopped too, so a failed release is never left serving, but it cannot move
# the stamp, so a stop of it that fails only warns (ruling#3539).  Before
# re-pinning, the failed deploy's and app's logs are saved beside the dump,
# because re-pinning recreates both containers and `docker logs` then shows
# the previous image instead (`save_failed_container_log`).
#
# A re-pin is a recovery only when the previous image can run under the
# compose files in place.  The first release of card step#2166 is the case it
# cannot: an image built before it has no scripts/owner_entrypoint.sh, which
# the migrate service runs.  The pre-flight asks, and a failure then refuses
# rather than re-pins (`image_runs_this_layout`, `refuse_layout`).  It asks
# the TARGET the same question, since --rollback can name such an image: its
# `up` would fail with production already down, so it is refused up front.
# First it asks the compose files themselves for the migrate service: files
# from before that card have none, so no deploy would run and the target's web
# server would refuse to start, and the run is refused up front
# (`preflight_layout`).
#
# ── Another PostgreSQL major ───────────────────────────────────────
# The compose files pin the database's image, and a new major cannot open the
# old one's files, so files that pin another major than the one running would
# take the database down at the `up`.  The deploy moves the data across first,
# by itself: it stops the app, loads its own dump into the new major, checks
# that it holds what the old one holds, and only then deletes the old major's
# files (ruling#5624, deploy/_shekel_deploy_major.sh, whose header gives the
# order).  Whatever stops it before that, a signal among them, the old
# database and the app are started again as they were.  The dry run says when
# a deploy would move it.
#
# The data follows the files in place, whichever major they pin and whichever
# version the run is of, the one at the pin among them.  So once a release has
# moved the database, a rollback of it leaves the installed files alone and
# says so (`say_files_stay`): the previous version's own pin the old major.  A
# later run cannot tell that they do, so where it names their install it says
# which major they must pin for it to be run (`say_install`).
#
# ── A run that is stopped ──────────────────────────────────────────
# Stopped before it writes the pin, a run has changed nothing, or brings back
# what a move had stopped.  From the pin's write until the app is seen healthy,
# whatever ends the run, a stop of its unit or an error no step expects, is one
# more way the release failed: the exit trap (`end_run`) calls what a failed
# `up` and an unhealthy app are met by (`meet_failure`), so the previous version
# is re-pinned or the refusal names the way back, and either is alerted.  The
# run still ends with its own status, 143 for a stop.
#
# ── What it asks the network ───────────────────────────────────────
# A run holds the lock every other deploy, restore and install takes, and only
# root can stop it, so it never waits on another machine without a limit
# (task#6095).  It fetches every image it will start before it writes anything:
# the target, the current version's, and the database's and Valkey's, which the
# compose files pin (`hold_stack_images`).  One pull is the only fetch
# (`pull_image`), stopped after NETWORK_TIMEOUT_S, as the signature check is, and
# a pull stopped ends the run with nothing changed.  Every other docker command
# is told `--pull never`, `compose up` among them, so none waits on a registry
# once the pin is written, where to stop it is to fail the release.  What is
# left is the alert, which curl gives 10 seconds (`ntfy_notify`).
#
# ── The pin ────────────────────────────────────────────────────────
# Shekel's prod image is pinned in /etc/shekel/.env by its full
# reference, SHEKEL_IMAGE=<address>@sha256:<digest> (ruling D11, step#4352),
# which the compose override's app image line consumes
# (`deploy/docker-compose.prod.yml`).  The pin carries its own address, so every
# reference this script makes to the image production runs -- the pre-flight's
# listing, the rewrite, the rollback, the printed restore -- is the pin's own,
# never rebuilt from IMAGE_REPO: once the image's address moves, the running
# image is at the old address, which may serve it no longer, and is held only
# on this machine.  A .env in the layout before, the digest alone in
# SHEKEL_IMAGE_DIGEST, is refused, naming the line to add in its place.
# bump-digest.sh can't touch this because it rejects env-var-templated
# images on purpose -- this script is the canonical path for shekel.

set -euo pipefail

# ── Nothing of the caller's ────────────────────────────────────────
# The path this file was started by, made absolute against the folder it was
# started in: `trusted` follows it from /, links and all.  Then, unless the
# environment this process was started with is PATH and HOME alone, as below,
# the script starts itself again with that environment and nothing else, so
# no variable of the caller's reaches it or a program it runs.  Unsetting
# variables in place cannot do that: bash hands its programs every entry of
# its environment it could not take as a variable, an exported function's
# among them (measured 2026-12-21, bash 5.3).  The environment is read from
# /proc, with builtins alone, since the caller's PATH still stands until the
# new start.  systemd starts production's run with an environment of its own,
# which is not this one, so production's run starts itself again once too.
# The umask and the working folder are this script's after it.
_invoked="${BASH_SOURCE[0]}"
if [[ "$_invoked" != /* ]]; then
    _invoked="$(pwd -P)/${_invoked}"
fi
mapfile -d '' -t _environ </proc/$$/environ
if [ "${#_environ[@]}" -ne 2 ] || [ "${_environ[0]}" != PATH=/usr/bin ] \
    || [ "${_environ[1]}" != HOME=/root ]; then
    exec /usr/bin/env -i PATH=/usr/bin HOME=/root /usr/bin/bash -p "$_invoked" "$@"
fi
unset -v _environ
umask 0022
cd /

# Which command this run is: the emergency command, the restore or the
# unchecked restore when it was started by its entry's name, else the deploy,
# which checks (the header's "The signature check is not an option").  Taken
# from the path it was started by, which the start again above keeps, and never
# from an argument.  The restore checks as the deploy does: it returns only to
# a version the record holds.
EMERGENCY_ENTRY=shekel-deploy-unchecked.sh
RESTORE_ENTRY=shekel-restore.sh
UNCHECKED_RESTORE_ENTRY=shekel-restore-unchecked.sh
checked=true
restoring=false
case "${_invoked##*/}" in
    "$EMERGENCY_ENTRY") checked=false ;;
    "$RESTORE_ENTRY") restoring=true ;;
    "$UNCHECKED_RESTORE_ENTRY") checked=false restoring=true ;;
esac
# The two that ask no record, as they are typed in production, each through its
# launcher (deploy/shekel-deploy-launcher.sh), which is how a refusal and its
# alert name a way back: the entries' own paths run for no account but root.
# The two that ask it are named in `return_commands`, which says which pair
# returns to a version.
EMERGENCY_COMMAND="sudo shekel-deploy-unchecked"
UNCHECKED_RESTORE_COMMAND="sudo shekel-restore-unchecked"

# The file running, resolved once, its tree found from it: `usage` reads its
# header, and the restore runs the tree's scripts/restore.sh.
_self=$(readlink -f -- "$_invoked")
# The account running this, the one beside root that may own what it reads, and
# the two as a refusal names them: root alone when root runs it, as production's.
_runner_uid=$(id -u)
_owners=root
if [ "$_runner_uid" != 0 ]; then
    _owners="root or $(id -un)"
fi

# The refusals of the lines below, which run before _shekel_deploy_lib.sh's
# `die` is loaded.  `_cannot_load` names the file running, since nothing else
# has said which it is.
_cannot_load() {
    # _cannot_load <file> <what the script reads from it> <where a tree holds it>
    printf '[shekel-deploy] ERROR: %s cannot load %s,\n   %s.  Run an installed tree\n   (see its header): a tree holds %s.\n' \
        "$_self" "$1" "$2" "$3" >&2
    exit 1
}
_untrusted() {
    # _untrusted <entry> <what is wrong with it> <the path it lies on>
    local on="$1, on the way to $3,"
    if [ "$1" = "$3" ]; then
        on="$3"
    fi
    printf '[shekel-deploy] ERROR: %s %s.\n   This deploy reads %s, so an account other than %s\n   could decide what it does.  Refusing to run; nothing has been changed.\n' \
        "$on" "$2" "$3" "$_owners" >&2
    exit 1
}

trusted() {
    # trusted <path>: return when the path, every folder above it and every
    # link met on the way, followed as the kernel follows them, is owned by
    # root or the account running this and writable by no other; refuse
    # otherwise (`_untrusted`).  A folder above the path's end may be writable
    # by others when it is sticky: none of them can rename or remove an entry
    # they do not own, and each entry below it is checked for its own owner.
    # The path's end may not be, a folder included, since a deploy writes
    # into the folders it names.
    #
    # Where the walk meets nothing it stops, content: nothing is there to
    # read.  Only root or this account can put something there later, the
    # folder holding it having passed, unless that folder is a sticky one
    # open to others, where any account can: no path of production's lies in
    # one.  An entry `stat` cannot read is one this run cannot read either.
    local path="$1" reached="" rest part entry info uid mode type links=0
    [[ "$path" == /* ]] || _untrusted "$path" "is not an absolute path" "$path"
    entry=/
    rest="${path#/}"
    while :; do
        info=$(stat -c '%u %a %F' -- "$entry" 2>/dev/null) || return 0
        read -r uid mode type <<<"$info"
        if [ "$uid" != 0 ] && [ "$uid" != "$_runner_uid" ]; then
            _untrusted "$entry" "is owned by the account numbered ${uid}" "$path"
        fi
        case "$type" in
            "symbolic link")
                links=$((links + 1))
                if [ "$links" -gt 40 ]; then
                    _untrusted "$entry" "is reached through more than 40 links" "$path"
                fi
                local target
                target=$(readlink -- "$entry")
                if [[ "$target" == /* ]]; then
                    reached=""
                    target="${target#/}"
                fi
                rest="${target}${rest:+/${rest}}"
                ;;
            *)
                if ((8#$mode & 8#022)); then
                    if [ "$type" != directory ] || [ -z "$rest" ] || ! ((8#$mode & 8#1000)); then
                        _untrusted "$entry" "is writable by another account (mode ${mode})" "$path"
                    fi
                fi
                reached="${entry%/}"
                ;;
        esac
        # The next entry: the first part of what is left, `.` and empty parts
        # skipped and `..` taken back from what has been reached, as the
        # kernel does once each link before it is followed.
        while :; do
            [ -n "$rest" ] || return 0
            part="${rest%%/*}"
            if [[ "$rest" == */* ]]; then
                rest="${rest#*/}"
            else
                rest=""
            fi
            case "$part" in
                "" | .) ;;
                ..) reached="${reached%/*}" ;;
                *) break ;;
            esac
        done
        entry="${reached}/${part}"
    done
}

trusted_tree() {
    # trusted_tree <folder>: `trusted` of the folder and of every entry in it,
    # at any depth.  `find` names the entries that are not plainly the
    # owner's, and the links, so each is followed and judged in full; one it
    # cannot read through refuses, since what it could not list it could not
    # check.
    #
    # The list says itself that it is whole: `listed` ends it once `find` has
    # finished, and a list without it refuses.  No entry reads so, each name
    # starting with the folder's own `/`.  `wait` is not asked how `find`
    # ended: bash can lose that of a program it reads from, when the program
    # ends before bash has noted it, and a good folder was then refused
    # (step#6712, bash 5.3).
    local folder="$1" entry
    local -a named
    trusted "$folder"
    [ -d "$folder" ] || return 0
    # shellcheck disable=SC2312 ## find's status decides `listed`, which the
    # next line asks for.
    mapfile -d '' -t named < <(find "$folder" -mindepth 1 \
        \( -type l -o \( ! -uid 0 ! -uid "$_runner_uid" \) -o -perm /022 \) -print0 \
        && printf 'listed\0')
    [ "${named[*]: -1}" = listed ] \
        || _untrusted "$folder" "holds an entry this account cannot list" "$folder"
    unset -v 'named[-1]'
    for entry in "${named[@]}"; do
        trusted "$entry"
    done
}

# The path this file was started by, which `_self` resolves; then the seven
# files it loads, each before it is loaded, so a tree without one refuses
# before it touches anything (ruling R-BAL254's words).
trusted "$_invoked"

# "Is this container running?" has one home in the shell scripts, shared
# with the backup scripts (plan step balance:X-dm, ruling R-BAL254), and so
# has the dump's readback, shared with scripts/restore.sh (ruling#3675),
# where scripts/_container_lib.sh sits beside deploy/.
_container_lib="${_self%/*/*}/scripts/_container_lib.sh"
trusted "$_container_lib"
# shellcheck source=../scripts/_container_lib.sh
source "$_container_lib" \
    || _cannot_load "$_container_lib" "the running-check and the dump's readback it reads from its tree" \
        "scripts/_container_lib.sh at ../scripts/"

# The helpers the run below calls, beside this file in deploy/: moved out
# whole so neither file passes the 1,000-line rule (ruling#3544).  The ones
# that stay here are those this load needs first, above, and four beside what
# each serves: `docker`, with the path it runs; `usage`, with the arguments;
# and `sweep_part_file` and `end_run`, with the traps that run them.
_deploy_lib="${_self%/*}/_shekel_deploy_lib.sh"
trusted "$_deploy_lib"
# shellcheck source=_shekel_deploy_lib.sh
source "$_deploy_lib" \
    || _cannot_load "$_deploy_lib" "the helpers its run calls" \
        "_shekel_deploy_lib.sh beside it, in deploy/"
# And the refusals a failed deploy ends with, beside it, moved out of it whole
# for the same rule.
_deploy_refusals="${_self%/*}/_shekel_deploy_refusals.sh"
trusted "$_deploy_refusals"
# shellcheck source=_shekel_deploy_refusals.sh
source "$_deploy_refusals" \
    || _cannot_load "$_deploy_refusals" "the refusals a failed deploy ends with" \
        "_shekel_deploy_refusals.sh beside it, in deploy/"
# And the deploy's run, from its target to its end, beside it, moved out of
# this file whole for the same rule.
_deploy_run="${_self%/*}/_shekel_deploy_run.sh"
trusted "$_deploy_run"
# shellcheck source=_shekel_deploy_run.sh
source "$_deploy_run" \
    || _cannot_load "$_deploy_run" "the deploy's run, from its target to its end" \
        "_shekel_deploy_run.sh beside it, in deploy/"
# And the database's move to another PostgreSQL major, beside it, kept out of
# this file for the same rule.
_deploy_major="${_self%/*}/_shekel_deploy_major.sh"
trusted "$_deploy_major"
# shellcheck source=_shekel_deploy_major.sh
source "$_deploy_major" \
    || _cannot_load "$_deploy_major" "the database's move to another PostgreSQL major" \
        "_shekel_deploy_major.sh beside it, in deploy/"
# And the restore's run, beside it, kept out of this file for the same rule.
_deploy_restore="${_self%/*}/_shekel_deploy_restore.sh"
trusted "$_deploy_restore"
# shellcheck source=_shekel_deploy_restore.sh
source "$_deploy_restore" \
    || _cannot_load "$_deploy_restore" "the restore's run" \
        "_shekel_deploy_restore.sh beside it, in deploy/"

# The settings, read here and applied in the Settings block below.
_settings="${_self%/*}/shekel-deploy.conf"
trusted "$_settings"
[ -r "$_settings" ] \
    || _cannot_load "$_settings" "its settings" "shekel-deploy.conf beside it, in deploy/"
load_settings "$_settings"

# ── The repository, named once ─────────────────────────────────────
# Shekel's home, and the one place this script names it (ruling D12, ruling#4384
# point 2): the address a new target is pulled from and the identity its
# signature must carry are both built from it below, so a move of the code is
# this one line.  tests/test_deploy/test_image_supply_chain/test_image_signing.py
# fails CI while it is not the repository the checkout's `origin` names.  Read
# from no variable, since the identity built from it is overridable by nothing.
# Spelled as GitHub's API spells the repository's full name, its case included:
# the earlier home's signatures name `saltyreformed-labs/Shekel` as its API
# does, and cosign compares the case, refusing them for
# `SaltyReformed-labs/Shekel` (measured 2026-12-14, task#4393).
REPOSITORY="shekel-budget/Shekel"

# ── Settings ───────────────────────────────────────────────────────
# Every value below defaults to production's, and the tree's settings file,
# deploy/shekel-deploy.conf beside this one, may override it by the SHEKEL_
# name its line reads (`load_settings`, which refuses any other).  That is not
# configurability for its own sake: R-F8's negative control has to drive this
# script end to end against a THROWAWAY stack and a restored clone -- planting
# a failing health check on a migration-bearing deploy and watching it refuse
# -- and a script whose targets are literals can only be tested by reading it.
# Production's file sets nothing, so each of production's values has one home,
# its line here.  The file is the only way in: the caller's environment was
# emptied above.
SHEKEL_DIR="${SHEKEL_DIR:-/etc/shekel}"
ENV_FILE="${SHEKEL_ENV_FILE:-${SHEKEL_DIR}/.env}"
COMPOSE_SERVICE="${SHEKEL_COMPOSE_SERVICE:-app}"
CONTAINER_NAME="${SHEKEL_CONTAINER_NAME:-shekel-prod-app}"
# The migrate service, which the pre-flight asks the compose files in place
# for; its container (its container_name in docker-compose.yml), where the
# deploy runs; and the entrypoint that service runs, read from the image by
# the pre-flight.
MIGRATE_SERVICE="${SHEKEL_MIGRATE_SERVICE:-migrate}"
MIGRATE_CONTAINER="${SHEKEL_MIGRATE_CONTAINER:-shekel-prod-migrate}"
MIGRATE_ENTRYPOINT="${SHEKEL_MIGRATE_ENTRYPOINT:-/home/shekel/app/scripts/owner_entrypoint.sh}"
# Where a NEW target is pulled from: a bare `sha256:` argument's image, or
# MOVING_TAG's.  Nothing else is named from it, since the image production
# runs is the pin's own reference (the header's "The pin").  GHCR names a
# package in lowercase only.
IMAGE_REPO="${SHEKEL_IMAGE_REPO:-ghcr.io/${REPOSITORY,,}}"
MOVING_TAG="${SHEKEL_MOVING_TAG:-latest}"

# What a pin and a target must look like, checked where each is read or
# built: an address of lowercase letters, digits and `._:/-` (docker refuses
# a repository name with a capital), then `@sha256:` and the 64 hex digits of
# a whole digest.  Every character a reference may hold is one sed's
# replacement reads literally, so the rewrite (`write_env_pin`) can put it in
# place verbatim, and a dump-only run names its file for a digest no later
# call would have refused.
REFERENCE_SHAPE='^[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}$'

# Production's files and an image's commit (the header's "The files a deploy
# runs with"): the package production's files are installed as, whose version
# names the commit it was built from whole (ruling#5434), and the label the
# release build records an image's commit in, a whole commit id.  Read from no
# variable: what is checked is production's package, and nothing points the
# check at another.
PRODUCTION_PACKAGE="homelab-shekel"
REVISION_LABEL="org.opencontainers.image.revision"
COMMIT_SHAPE='^[0-9a-f]{40}$'

# Pre-deploy dump target: shekel_prod_predeploy_<target>_<ts>.dump in root's
# folder of dumps, which production's package makes, readable by the group
# shekel-dumps alone (ruling#5487), and never a home folder, where a link an
# account planted would take root's write elsewhere.  A deploy never makes the
# folder (`take_dump`).  A --dump-only dump keeps the folder and changes the
# label, as shekel_prod_dump_<current pin>_<ts>.dump, so it is never mistaken
# for the restore point a deploy took.
DB_CONTAINER="${SHEKEL_DB_CONTAINER:-shekel-prod-db}"
DB_SERVICE="${SHEKEL_DB_SERVICE:-db}"
DB_USER="${SHEKEL_DB_USER:-shekel_user}"
DB_NAME="${SHEKEL_DB_NAME:-shekel}"
BACKUP_DIR="${SHEKEL_BACKUP_DIR:-/var/lib/shekel/dumps}"

# The container and the volume, of one name, a move to another PostgreSQL major
# loads the new one in, and how long a server it starts may take to answer.
# shellcheck disable=SC2034 ## both are read by _shekel_deploy_major.sh.
NEXT_DATABASE="${DB_CONTAINER}-next"
# shellcheck disable=SC2034 ## as above.
DB_START_TIMEOUT_S="${SHEKEL_DB_START_TIMEOUT_S:-120}"
# And docker as the developer types it, in a command that move prints.
# shellcheck disable=SC2034 ## as above.
DOCKER_AS_TYPED="sudo docker"

# Path to the migrations directory INSIDE the image, used by the pre-flight.
IMAGE_MIGRATIONS_DIR="${SHEKEL_IMAGE_MIGRATIONS_DIR:-migrations/versions}"

# cosign keyless verification -- must match the workflow that signed the image.
# ONE identity: the image-build workflow of REPOSITORY, on main, which cosign
# compares with the whole of the certificate's SAN (`--certificate-identity`,
# an exact string, ruling D12).  The regexp it replaced had to be escaped by
# hand and anchored at both ends, since cosign searches a regexp anywhere in
# the SAN: an unanchored one once accepted a build of ANY ref.  So a build of
# another ref, another workflow or another repository is refused, the
# repository's earlier homes among them, as is an explicit
# `shekel-deploy sha256:<digest signed before the move>`.  Built from
# REPOSITORY and read from no variable, so nothing overrides it: the
# emergency command skips the check, never widens it.  The automatic rollback
# and --rollback re-pin without verifying, so this check never refuses either.
COSIGN_IDENTITY="https://github.com/${REPOSITORY}/.github/workflows/docker-publish.yml@refs/heads/main"
COSIGN_OIDC_ISSUER="https://token.actions.githubusercontent.com"

# Root's record of checked versions (step#5223, ruling#5291): one full
# reference a line, each an image that passed the signature check here and
# then ran healthy, added by the run that saw both (`record_version`).  It is
# what --rollback and the automatic rollback may return to (`may_return_to`).
# A version running healthy at the pin and not yet in it, as production's is
# at the install, is checked and added by the next run that finds it there,
# whether it is that run's target or the version it leaves.
CHECKED_VERSIONS="${SHEKEL_CHECKED_VERSIONS:-/var/lib/shekel/checked-versions}"

# ntfy.  Overridable for the same reason as the block above -- a rehearsal
# that paged the operator with a fake "deploy FAILED" would be worse than no
# rehearsal.  Point SHEKEL_NTFY_TOKEN_FILE at a path that holds nothing to
# silence it.  The token is production's own, which no other sender reads, in
# the stack's secrets folder (ruling#5544): root's, as everything there is, so
# no other account can empty it and silence a failure's alert.
NTFY_URL="${SHEKEL_NTFY_URL:-https://ntfy.saltyreformed.com}"
NTFY_TOPIC="${SHEKEL_NTFY_TOPIC:-alerts}"
NTFY_TOKEN_FILE="${SHEKEL_NTFY_TOKEN_FILE:-${SHEKEL_DIR}/secrets/ntfy_token}"

# Health poll
HEALTH_TIMEOUT_S="${SHEKEL_HEALTH_TIMEOUT_S:-240}"
HEALTH_INTERVAL_S="${SHEKEL_HEALTH_INTERVAL_S:-5}"

# How long one image's pull, or one signature check, may take before it is
# stopped and the run with it (`within_limit`; the header's "What it asks the
# network").  Well over a slow one: the app's image is 110 MB to download, so
# 600 s is 1.5 Mbit/s, and a check takes about 2 s (both measured 2026-12-22).
NETWORK_TIMEOUT_S="${SHEKEL_NETWORK_TIMEOUT_S:-600}"

# The four programs this script runs whose answers decide what a deploy does,
# by full path (the header's "Where it runs").  Every other program it runs is
# found on the PATH fixed above.
DOCKER="${SHEKEL_DOCKER:-/usr/bin/docker}"
COSIGN="${SHEKEL_COSIGN:-/usr/bin/cosign}"
CURL="${SHEKEL_CURL:-/usr/bin/curl}"
PACMAN="${SHEKEL_PACMAN:-/usr/bin/pacman}"

# Each `docker` this script and the six files it loaded run, scripts/
# _container_lib.sh among them, which the backup scripts share and which runs
# `docker` by name: a function is found before any program, so every call
# reaches DOCKER.  A program that runs another by name finds it on PATH and
# never this function, so `timeout` is handed DOCKER itself
# (`within_limit`, `append_container_log`).
docker() { "$DOCKER" "$@"; }

# What the settings name on this machine, checked as the tree's files were
# (`trusted`): the programs, the ntfy token, sent to NTFY_URL, the dumps'
# folder, which a deploy writes into, the record of checked versions and its
# folder, which decide what a rollback may run, and the stack's folder and
# every entry in it, which compose reads, .env among them.
for _read in "$DOCKER" "$COSIGN" "$CURL" "$PACMAN" "$NTFY_TOKEN_FILE" "$ENV_FILE" \
    "$BACKUP_DIR" "$CHECKED_VERSIONS" "${CHECKED_VERSIONS%/*}"; do
    trusted "$_read"
done
unset -v _read
trusted_tree "$SHEKEL_DIR"

# ── Arg parsing ────────────────────────────────────────────────────
usage() {
    sed -n '2,/^$/p' "$_self" | sed 's/^# \{0,1\}//'
    exit "${1:-0}"
}

dryrun=false
dumponly=false
explicit_digest=""
# --rollback and its reference, the argument after it.  A flag of its own, so
# an empty reference is refused below rather than read as no --rollback, which
# would deploy :latest.
rollback=false
rollback_ref=""
rollback_ref_next=false
# The restore's two arguments (`restore_arguments`).
restore_ref=""
restore_dump=""

deploy_arguments() {
    # deploy_arguments <argument>...: the deploy's and the emergency command's
    # grammar (the header's Usage), setting the run's flags and its target, or
    # refusing with status 2 before anything is touched.
    local a
    for a in "$@"; do
        if $rollback_ref_next; then
            rollback_ref="$a"
            rollback_ref_next=false
            continue
        fi
        case "$a" in
            -h | --help) usage 0 ;;
            --dry-run) dryrun=true ;;
            --dump-only) dumponly=true ;;
            --rollback)
                if $rollback; then
                    echo "ERROR: --rollback given more than once." >&2
                    exit 2
                fi
                rollback=true
                rollback_ref_next=true
                ;;
            sha256:*)
                if [ -n "$explicit_digest" ]; then
                    echo "ERROR: more than one digest argument given." >&2
                    exit 2
                fi
                explicit_digest="$a"
                ;;
            *)
                echo "ERROR: unknown argument: $a" >&2
                usage 2
                ;;
        esac
    done
    # A dump taken beside a digest or --dry-run would read as a deploy or a plan
    # that never happened.
    if $dumponly && [ "$#" -ne 1 ]; then
        echo "ERROR: --dump-only takes no other argument." >&2
        exit 2
    fi
    if $rollback; then
        if $rollback_ref_next; then
            echo "ERROR: --rollback takes the full reference of the image to return to." >&2
            exit 2
        fi
        # One target a run: a digest is pulled from IMAGE_REPO, and a rollback
        # pulls nothing.
        if [ -n "$explicit_digest" ]; then
            echo "ERROR: --rollback names its target whole; a digest argument beside it is a second." >&2
            exit 2
        fi
        if ! [[ "$rollback_ref" =~ $REFERENCE_SHAPE ]]; then
            echo "ERROR: --rollback takes <address>@sha256:<64 hex digits>, its address in
   lowercase, as a refusal prints it (got '${rollback_ref}')." >&2
            exit 2
        fi
    fi
}

restore_arguments() {
    # restore_arguments <argument>...: the restore's grammar, <version>
    # <dump> and no flag but -h (ruling#5486), setting restore_ref and
    # restore_dump, or refusing with status 2 before anything is touched.
    local a
    for a in "$@"; do
        case "$a" in
            -h | --help) usage 0 ;;
        esac
    done
    if [ "$#" -ne 2 ]; then
        echo "ERROR: the restore takes two arguments, the full reference of the version
   to return to and the dump to restore (got $#)." >&2
        usage 2
    fi
    restore_ref="$1"
    restore_dump="$2"
    if ! [[ "$restore_ref" =~ $REFERENCE_SHAPE ]]; then
        echo "ERROR: the restore takes the version as <address>@sha256:<64 hex digits>,
   its address in lowercase, as a refusal prints it (got '${restore_ref}')." >&2
        exit 2
    fi
}

if $restoring; then
    restore_arguments "$@"
else
    deploy_arguments "$@"
fi

# A command that asks no record says what it is before it touches anything, and
# its alert says it again.
if ! $checked && $restoring; then
    log "UNCHECKED: ${UNCHECKED_RESTORE_ENTRY}, the emergency restore, does not ask"
    log "  whether the version it returns to passed the signature check here."
elif ! $checked; then
    log "UNCHECKED: ${EMERGENCY_ENTRY}, the emergency command, checks no signature."
fi

# ── Pre-flight ─────────────────────────────────────────────────────
# Globals the helpers in _shekel_deploy_lib.sh set and read.  Declared here so
# `set -u` cannot be tripped by a path that reaches a failure branch before the
# pre-flight ran.
OLD_MIGRATIONS=""
NEW_MIGRATIONS=""
ADDED_REVISIONS=""
STAMPED_REVISIONS=""
DUMP_PATH=""
DUMP_PART=""
FAILED_LOG_PATH=""
# The pre-flight's answer; false until it asks, so a path that reached a
# failure without it would refuse rather than re-pin.
OLD_RUNS_HERE=false
# Whether the automatic rollback may re-pin the previous image
# (`may_return_to`); false until asked, for the same reason.
OLD_RECORDED=false
# Whether production ran the previous image healthy as this run found it
# (`runs_healthy`); false until asked, as the two above.
OLD_RAN_HEALTHY=false
# What the alert of a failure adds when it did not (`say_previous_was_down`).
PREVIOUS_WAS_DOWN=""
# What cosign said of the last signature it was asked of (`signature_holds`).
COSIGN_SAID=""
# The two commands that return to a version, as they are typed
# (`return_commands`, which the pre-flight asks of the previous image).
ROLLBACK_COMMAND=""
RESTORE_COMMAND=""
# What `installed_files_differ` found of the installed files, and what this
# run does when they are not those of its target's commit
# (`check_installed_files`): a rollback warns, and a deploy refuses.
FILES_DIFFER=""
INSTALL_COMMIT=""
INSTALLED_VERSION=""
FILES_ANSWER=refuse
if $rollback; then
    FILES_ANSWER=warn
fi
# The database's move to another PostgreSQL major (_shekel_deploy_major.sh):
# whether this run makes one (`ask_majors`), how far it has gone, which the
# exit trap undoes from, empty when there is nothing to undo, whether it
# stopped a running app, and what the old major held (`cluster_contents`).
# shellcheck disable=SC2034 ## read by the files this script loads.
MOVES_MAJOR=false
MOVE_STAGE=""
# shellcheck disable=SC2034 ## as above.
APP_WAS_RUNNING=false
# shellcheck disable=SC2034 ## as above.
OLD_CONTENTS=""
# Whether the release is undecided: true from just before its pin is written
# until the app is seen healthy or a failure is being met (`meet_failure`).
RELEASE_UNDECIDED=false

# shellcheck disable=SC2329 ## invoked by `end_run`, which a trap invokes.
sweep_part_file() {
    # OPS/SH-04's third part: a Ctrl-C mid-dump must not leave a straggler.
    # if-form, not `[ ] &&` -- errexit is ACTIVE inside an EXIT trap, so a
    # falsy last command would override the script's real exit status.
    if [ -n "$DUMP_PART" ]; then
        rm -f "$DUMP_PART"
    fi
    return 0
}

# The run's own output, for `end_run`: a signal that lands in a call of
# `docker`, a function here, runs the exit trap with that call's redirection
# still made, so what the trap said would go to its /dev/null.
exec {RUN_STDOUT}>&1 {RUN_STDERR}>&2

# shellcheck disable=SC2329 ## invoked indirectly, by the `trap ... EXIT`
# immediately below; shellcheck does not follow trap handlers.
end_run() {
    # What every end of a run does, whatever ended it: sweep a dump cut short,
    # and meet a release that was started and left undecided as any that failed
    # (`meet_failure`), or bring the database and the app back from a move that
    # did not finish.  Which of the two, the pin says: with the target there the
    # release was started, and with the previous version there nothing of it
    # was.  A second signal is ignored, so nothing cuts that off, and the run
    # ends with the status it had.
    local status=$?
    trap '' TERM INT HUP
    exec 1>&"$RUN_STDOUT" 2>&"$RUN_STDERR"
    sweep_part_file
    # shellcheck disable=SC2154 ## new_ref and new_short are the run's
    # (_shekel_deploy_run.sh), set before RELEASE_UNDECIDED is.
    # shellcheck disable=SC2310,SC2311,SC2312 ## one awk; no answer is not the target's.
    if $RELEASE_UNDECIDED && [ "$(read_env_pin)" = "$new_ref" ]; then
        meet_failure "this run stopped (exit ${status}) before ${new_short} was seen healthy."
    elif [ -n "$MOVE_STAGE" ]; then
        undo_move
    fi
    return 0
}
trap end_run EXIT
# A signal ends the run as `exit` does, so the trap above runs.  Without these
# it does not when the program the run was waiting on dies of the signal first,
# as one stopped with the unit can: measured 2026-12-22, bash 5.3, 2 runs in 60
# against 60 in 60.
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP

# Captured once rather than substituted inside each message: a command
# substitution inside a string masks the inner command's status (SC2312), and
# the value is the same for the whole run.
whoami_name=$(id -un)
[ -r "$ENV_FILE" ] || die "$ENV_FILE not readable."
# Only a run that writes the pin needs it writable; a dump-only run reads it.
$dumponly || [ -w "$ENV_FILE" ] || die "$ENV_FILE not writable by ${whoami_name}."
# Only a run that may add to the record needs its folder writable: a deploy
# that checks, other than a dry run, a rollback or a restore, whose target is
# in the record already.
if $checked && ! $rollback && ! $dryrun && ! $dumponly && ! $restoring \
    && ! [ -w "${CHECKED_VERSIONS%/*}" ]; then
    die "${CHECKED_VERSIONS%/*}, the folder of the record of checked versions,
   is not writable by ${whoami_name}."
fi
# shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
# is the program's own: errexit being off inside it masks nothing.
docker info >/dev/null 2>&1 || die "docker daemon unreachable for ${whoami_name}."

# The layout before the pin was a full reference: the digest alone, in
# SHEKEL_IMAGE_DIGEST.  Read once; both refusals below turn on it.
if grep -q '^SHEKEL_IMAGE_DIGEST=' "$ENV_FILE"; then
    holds_digest_pin=true
else
    holds_digest_pin=false
fi

# shellcheck disable=SC2311 ## one awk, whose status the assignment carries
# to set -e; an empty answer is refused on the next lines.
old_ref=$(read_env_pin)
if [ -z "$old_ref" ]; then
    if $holds_digest_pin; then
        die "$ENV_FILE pins the image by SHEKEL_IMAGE_DIGEST, the layout before
   step#4352, and holds no SHEKEL_IMAGE.  The pin is the image's full reference
   now: add SHEKEL_IMAGE=<address>@sha256:<digest> for the image production
   runs, as docker inspect ${CONTAINER_NAME} --format '{{.Config.Image}}'
   prints it."
    fi
    die "no SHEKEL_IMAGE in $ENV_FILE."
fi
[[ "$old_ref" =~ $REFERENCE_SHAPE ]] \
    || die "current SHEKEL_IMAGE is not <address>@sha256:<64 hex digits>, its address
   in lowercase (got '$old_ref')."
# A deploy beside the old line is refused, since the compose override before
# step#4352 starts the image that line names: compose would leave the running
# image up, healthy, and this run would report a target it never started.  A
# dry run and a dump read the pin alone, and the release's dry run runs while
# both lines are there (ruling#4384 point 6).
if $holds_digest_pin && ! $dryrun && ! $dumponly; then
    die "$ENV_FILE still holds SHEKEL_IMAGE_DIGEST beside SHEKEL_IMAGE.  The
   compose override before step#4352 starts the image that line names, so this
   deploy would report a target it never started.  Finish the move to the full
   reference first: copy both compose files in, then remove SHEKEL_IMAGE_DIGEST."
fi
# Captured once rather than substituted inside each message, for the same
# reason as ``whoami_name`` above.
# shellcheck disable=SC2311 ## one printf | cut on a reference already
# checked, whose status pipefail gives the assignment.
old_short=$(short "$old_ref")

# ── Dump only ──────────────────────────────────────────────────────
# Before the pull: a dump-only run reads the pin and the database, nothing
# else.  No pre-flight either, since listing an image's migrations starts a
# container.
if $dumponly; then
    take_dump "dump_${old_short}"
    printf '%s\n' "$DUMP_PATH"
    exit 0
fi

# ── The restore ────────────────────────────────────────────────────
# Its run, which ends there (`run_restore`, deploy/_shekel_deploy_restore.sh).
if $restoring; then
    run_restore
fi

# ── The deploy ─────────────────────────────────────────────────────
# The deploy's run, from its target to its end, which the emergency command and
# --rollback run too (`run_deploy`, deploy/_shekel_deploy_run.sh).
run_deploy
