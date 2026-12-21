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
# --rollback takes the full reference of an image this machine's docker holds,
# the previous pin, as a refusal prints it whole or a deploy printed it as its
# `current pin:`, and does by hand what the automatic rollback does: it runs
# the copy held here, pulls nothing and checks no signature.  The image's
# address may serve it no longer, and after a move its signature names the
# repository's earlier home, which the signature check refuses.  So it returns
# only to a version in root's record of checked versions, one that passed the
# check here and then ran healthy (CHECKED_VERSIONS, ruling#5291), and so
# does the automatic rollback: a deploy whose previous pin is not in it, as
# after the emergency command, says so in its pre-flight, and a failure is
# then refused rather than re-pinned.  A reference the record does not name,
# or the daemon does not hold, is refused before anything is touched.  The
# rest is a deploy's: the stamp pre-flight, the dump, the rewrite, the health
# wait and the automatic rollback of a failure.  It takes --dry-run, and no
# digest.  The emergency command consults no record.
#
# --dump-only takes no other argument (-h aside).  It takes the same dump a
# deploy takes, through the same function, and prints the dump's path as its
# last line.  Beyond the daemon check, the database's running-check, the
# dump and its readback it makes no call: it pulls nothing, writes no pin,
# and starts, stops or recreates no container.  The same-day production dump a release rehearsal
# restores is taken here and nowhere else (card X-cx L9, the coordinator's
# ruling under R-BAL207).

# ── Where it runs, and what it reads ───────────────────────────────
# Production runs the copy root installed, in a tree only root writes: this
# file, deploy/_shekel_deploy_lib.sh beside it, which holds the run's helpers
# but three (where it is loaded says which; ruling#3544),
# scripts/_container_lib.sh at ../scripts/ (ruling R-BAL254), and its settings
# file, deploy/shekel-deploy.conf beside it (the Settings block below).  A tree
# without any of the three refuses to start, naming itself and the file it
# lacks, before it touches anything.  The tree is found through `readlink -f`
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
# ── The pin ────────────────────────────────────────────────────────
# Shekel's prod image is pinned in /opt/docker/shekel/.env by its full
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

# Which command this run is: the emergency command when it was started by its
# entry's name, else the deploy, which checks (the header's "The signature
# check is not an option").  Taken from the path it was started by, which the
# start again above keeps, and never from an argument.
EMERGENCY_ENTRY=shekel-deploy-unchecked.sh
if [ "${_invoked##*/}" = "$EMERGENCY_ENTRY" ]; then
    checked=false
else
    checked=true
fi

# The file running, resolved once, its tree found from it: `usage` reads its
# header, and the refusals name the restore beside it.
_self=$(readlink -f -- "$_invoked")
# The account running this, the one beside root that may own what it reads.
_runner_uid=$(id -u)
_runner_name=$(id -un)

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
    printf '[shekel-deploy] ERROR: %s %s.\n   This deploy reads %s, so an account other than root or %s\n   could decide what it does.  Refusing to run; nothing has been changed.\n' \
        "$on" "$2" "$3" "$_runner_name" >&2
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
    # read, and only root or this account could put something there, the
    # folder holding it having passed.  An entry `stat` cannot read is one
    # this run cannot read either.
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
    local folder="$1" entry
    local -a named
    trusted "$folder"
    [ -d "$folder" ] || return 0
    # shellcheck disable=SC2312 ## find's status is read on the next line, by
    # `wait` of the substitution it ran in.
    mapfile -d '' -t named < <(find "$folder" -mindepth 1 \
        \( -type l -o \( ! -uid 0 ! -uid "$_runner_uid" \) -o -perm /022 \) -print0)
    wait "$!" || _untrusted "$folder" "holds an entry this account cannot list" "$folder"
    for entry in "${named[@]}"; do
        trusted "$entry"
    done
}

# The path this file was started by, which `_self` resolves; then the three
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
# that stay here are those this load needs first, above, and three beside what
# each serves: `docker`, with the path it runs; `usage`, with the arguments;
# and `sweep_part_file`, with the `trap ... EXIT` that runs it.
_deploy_lib="${_self%/*}/_shekel_deploy_lib.sh"
trusted "$_deploy_lib"
# shellcheck source=_shekel_deploy_lib.sh
source "$_deploy_lib" \
    || _cannot_load "$_deploy_lib" "the helpers its run calls" \
        "_shekel_deploy_lib.sh beside it, in deploy/"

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
SHEKEL_DIR="${SHEKEL_DIR:-/opt/docker/shekel}"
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

# Pre-deploy dump target.  The directory and naming match the predeploy dumps
# the operator has been taking by hand before each migration-bearing release
# (~/shekel-backups/shekel_prod_predeploy_<label>_<ts>.dump); this automates
# that habit rather than inventing a second convention beside it.  A
# --dump-only dump keeps the directory and changes the label, as
# shekel_prod_dump_<current pin>_<ts>.dump, so it is never mistaken for the
# restore point a deploy took.
DB_CONTAINER="${SHEKEL_DB_CONTAINER:-shekel-prod-db}"
DB_USER="${SHEKEL_DB_USER:-shekel_user}"
DB_NAME="${SHEKEL_DB_NAME:-shekel}"
BACKUP_DIR="${SHEKEL_BACKUP_DIR:-${HOME}/shekel-backups}"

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
# A version running at the pin and not yet in it, as production's is at the
# install, is checked and added by a deploy whose target it is.
CHECKED_VERSIONS="${SHEKEL_CHECKED_VERSIONS:-/var/lib/shekel/checked-versions}"

# ntfy.  Overridable for the same reason as the block above -- a rehearsal
# that paged the operator with a fake "deploy FAILED" would be worse than no
# rehearsal.  Point SHEKEL_NTFY_TOKEN_FILE at a path that holds nothing to
# silence it.
NTFY_URL="${SHEKEL_NTFY_URL:-https://ntfy.saltyreformed.com}"
NTFY_TOPIC="${SHEKEL_NTFY_TOPIC:-alerts}"
NTFY_TOKEN_FILE="${SHEKEL_NTFY_TOKEN_FILE:-/opt/docker/monitoring/secrets/wud_ntfy_token}"

# Health poll
HEALTH_TIMEOUT_S="${SHEKEL_HEALTH_TIMEOUT_S:-240}"
HEALTH_INTERVAL_S="${SHEKEL_HEALTH_INTERVAL_S:-5}"

# The three programs this script runs whose answers decide what a deploy does,
# by full path (the header's "Where it runs").  Every other program it runs is
# found on the PATH fixed above.
DOCKER="${SHEKEL_DOCKER:-/usr/bin/docker}"
COSIGN="${SHEKEL_COSIGN:-/usr/bin/cosign}"
CURL="${SHEKEL_CURL:-/usr/bin/curl}"

# Each `docker` this script and the two files it loaded run, scripts/
# _container_lib.sh among them, which the backup scripts share and which runs
# `docker` by name: a function is found before any program, so every call
# reaches DOCKER.  A program that runs another by name finds it on PATH and
# never this function, so `timeout` is handed DOCKER itself
# (`append_container_log`).
docker() { "$DOCKER" "$@"; }

# What the settings name on this machine, checked as the tree's files were
# (`trusted`): the programs, the ntfy token, sent to NTFY_URL, the dumps'
# folder, which a deploy writes into, the record of checked versions and its
# folder, which decide what a rollback may run, and the stack's folder and
# every entry in it, which compose reads, .env among them.
for _read in "$DOCKER" "$COSIGN" "$CURL" "$NTFY_TOKEN_FILE" "$ENV_FILE" "$BACKUP_DIR" \
    "$CHECKED_VERSIONS" "${CHECKED_VERSIONS%/*}"; do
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

# The emergency command says what it is before it touches anything, and its
# alert below says it again.
if ! $checked; then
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

# shellcheck disable=SC2329 ## invoked indirectly, by the `trap ... EXIT`
# immediately below; shellcheck does not follow trap handlers.
sweep_part_file() {
    # OPS/SH-04's third part: a Ctrl-C mid-dump must not leave a straggler.
    # if-form, not `[ ] &&` -- errexit is ACTIVE inside an EXIT trap, so a
    # falsy last command would override the script's real exit status.
    if [ -n "$DUMP_PART" ]; then
        rm -f "$DUMP_PART"
    fi
    return 0
}
trap sweep_part_file EXIT

# Captured once rather than substituted inside each message: a command
# substitution inside a string masks the inner command's status (SC2312), and
# the value is the same for the whole run.
whoami_name=$(id -un)
[ -r "$ENV_FILE" ] || die "$ENV_FILE not readable."
# Only a run that writes the pin needs it writable; a dump-only run reads it.
$dumponly || [ -w "$ENV_FILE" ] || die "$ENV_FILE not writable by ${whoami_name}."
# Only a run that may add to the record needs its folder writable: a deploy
# that checks, other than a dry run or a rollback, whose target is in the
# record already.
if $checked && ! $rollback && ! $dryrun && ! $dumponly && ! [ -w "${CHECKED_VERSIONS%/*}" ]; then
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

# ── Resolve the target ─────────────────────────────────────────────
# A rollback's target is its argument, held here; any other target's full
# reference is at IMAGE_REPO, the one place a reference is built from it.
if $rollback; then
    new_ref="$rollback_ref"
    log "rollback target: $new_ref, the copy this machine holds"
    # In the record, or refused here, before the daemon is asked anything.
    # shellcheck disable=SC2310 ## a predicate whose one call it makes, grep,
    # stops the run itself on an answer that is neither.
    if ! may_return_to "$new_ref"; then
        die "${new_ref} is not in the record of versions that passed the
   signature check here and then ran healthy (${CHECKED_VERSIONS}), and
   --rollback returns only to one of those (ruling#5291).  The emergency
   command returns to it unchecked:
     ${_self%/*}/${EMERGENCY_ENTRY} --rollback ${new_ref}"
    fi
    # Held, or refused here: the pre-flight's `docker run` and compose would
    # each try to pull an image the daemon does not hold.
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    if ! docker image inspect --format '{{.Id}}' "$new_ref" >/dev/null; then
        die "this machine's docker holds no image ${new_ref}.  --rollback runs
   the copy held here and pulls nothing: give the previous pin's full
   reference, as a refusal printed it or a deploy printed its 'current pin:'."
    fi
elif [ -n "$explicit_digest" ]; then
    new_ref="${IMAGE_REPO}@${explicit_digest}"
    log "explicit target: $new_ref"
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    if ! docker pull -q "$new_ref" >/dev/null; then
        die "docker pull ${new_ref} failed."
    fi
else
    log "pulling ${IMAGE_REPO}:${MOVING_TAG} ..."
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    if ! docker pull -q "${IMAGE_REPO}:${MOVING_TAG}" >/dev/null; then
        die "docker pull ${IMAGE_REPO}:${MOVING_TAG} failed."
    fi
    # Resolve the just-pulled tag to its index/manifest digest: the
    # RepoDigests line listed for IMAGE_REPO.  Not the first line, since the
    # image may also be held at another address, the old one among them after
    # a move, and a reference at that address is not the target.  Captured,
    # then matched in bash, with no pipe (plan step balance:X-dm).
    # `| grep -oE ... | head -1` under pipefail could kill grep once head had
    # its line, and set -e then ended the run with no message of its own -- as
    # it did for a failed inspect, and for an answer holding no digest, whose
    # refusal below never ran.
    # shellcheck disable=SC2310,SC2311 ## docker() is one call of DOCKER, whose
    # status is the program's own: errexit being off inside it masks nothing.
    if ! repo_digests=$(docker image inspect "${IMAGE_REPO}:${MOVING_TAG}" \
        --format '{{range .RepoDigests}}{{println .}}{{end}}'); then
        die "docker image inspect ${IMAGE_REPO}:${MOVING_TAG} failed."
    fi
    new_ref=""
    while IFS= read -r listed; do
        if [[ "$listed" == "${IMAGE_REPO}@"* ]]; then
            new_ref="$listed"
            break
        fi
    done <<<"$repo_digests"
    [ -n "$new_ref" ] \
        || die "could not resolve digest for ${IMAGE_REPO}:${MOVING_TAG}."
fi
[[ "$new_ref" =~ $REFERENCE_SHAPE ]] \
    || die "the target is not <address>@sha256:<64 hex digits>, its address in
   lowercase (got '$new_ref')."

# Captured once, as ``old_short`` is above.
# shellcheck disable=SC2311 ## as old_short above.
new_short=$(short "$new_ref")

log "current pin: $old_ref"
log "target pin:  $new_ref"

# The whole references, address and digest: the same image at another
# address is a pin to move, not nothing to do.
if [ "$old_ref" = "$new_ref" ]; then
    # "Nothing to do" is a claim about the PIN.  After a refused rollback the
    # pin deliberately equals the target while the app is down, and re-running
    # this script is the operator's most natural next move -- so exiting 0
    # here without looking at the container reports success over a dead stack.
    # shellcheck disable=SC2310,SC2311 ## docker() is one call of DOCKER, whose
    # status is the program's own: errexit being off inside it masks nothing.
    health=$(docker inspect "$CONTAINER_NAME" \
        --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
        2>/dev/null || echo missing)
    if [ "$health" = "healthy" ] || [ "$health" = "none" ]; then
        # The version running and not yet in the record, as production's is
        # at the install: checked as any target is, and added once both its
        # containers are seen running it healthy.
        # shellcheck disable=SC2310 ## as at the rollback target above.
        if $checked && ! recorded "$new_ref"; then
            check_signature "$new_ref"
            # shellcheck disable=SC2310 ## a predicate; failure is the branch.
            if [ "$health" != "healthy" ] || ! runs_release "$new_ref"; then
                log "${new_ref} is not added to the record of checked versions:"
                log "  its containers are not seen running it healthy."
            elif $dryrun; then
                log "dry-run: would add ${new_ref} to the record of checked versions."
            else
                record_version "$new_ref"
            fi
        fi
        log "already at target; nothing to do."
        exit 0
    fi
    log "already at target, but $CONTAINER_NAME is '${health}'."
    log "  The pin is not the problem, so re-running a deploy will not fix it."
    log "  If a previous run REFUSED a rollback, the database still needs"
    log "  restoring -- that run named the dump and the exact sequence."
    log "    docker logs ${CONTAINER_NAME}"
    ntfy_notify 4 "Shekel deploy no-op, container ${health}" \
        "Pin already at ${new_short} but ${CONTAINER_NAME} is ${health}. Deploying cannot help; check whether a refused rollback is still outstanding."
    exit 1
fi

# ── cosign verify ──────────────────────────────────────────────────
# Not for the emergency command, which checks no signature, nor for a
# rollback, which runs the copy held here, a version the record holds (the
# header's --rollback).
if ! $checked; then
    log "UNCHECKED: no signature check of ${new_ref}."
elif $rollback; then
    log "no signature check: a rollback runs the copy held here, which the record"
    log "  of checked versions holds."
else
    check_signature "$new_ref"
fi

# ── Migration pre-flight ───────────────────────────────────────────
# Before anything is written.  Refuses a target that could not boot against
# this database, and says whether a failure would be recoverable by
# re-pinning -- the dry-run reports it, so that is answerable without
# deploying.
preflight_migrations "$old_ref" "$new_ref"

if [ -n "$ADDED_REVISIONS" ]; then
    log "MIGRATION-BEARING release: the target adds these revisions --"
    printf '%s\n' "$ADDED_REVISIONS" | sed 's/^/    /'
    log "  The deploy's step 3, in the migrate service, runs them, the seeds"
    log "  and the audit-trigger check in ONE transaction, so a failure there"
    log "  leaves the stamp where ${old_short} can resolve it."
    log "  If step 3 COMMITS and a later step or the health check then fails,"
    log "  re-pinning ${old_short} will NOT work.  This script re-reads the stamp"
    log "  after a failure and refuses rather than making a second dead container."
else
    log "the target adds no migrations, so a failure leaves the schema where"
    log "${old_short} can still resolve it."
fi

# ── Layout pre-flight ──────────────────────────────────────────────
# Still before anything is written, and after the report above, so a dry run
# that these questions refuse has already said what it found of the stamp and
# the migrations.
preflight_layout "$old_ref" "$new_ref"
if $OLD_RUNS_HERE; then
    log "${old_short} runs under the compose files in place, so the rollback"
    log "applies as usual."
else
    log "${old_short} CANNOT run under the compose files in place: their migrate"
    log "  service runs ${MIGRATE_ENTRYPOINT}, which ${old_short} does not hold."
    log "  A failure is NOT rolled back by re-pinning it: this script refuses,"
    log "  leaves the pin at ${new_short} and names the way back, which takes the"
    log "  compose files ${old_short} ran under as well as its reference."
fi
# shellcheck disable=SC2310 ## as at the rollback target above.
if may_return_to "$old_ref"; then
    OLD_RECORDED=true
else
    log "${old_short} is NOT in the record of checked versions, ${CHECKED_VERSIONS}:"
    log "  a failure is NOT rolled back by re-pinning it.  This script refuses,"
    log "  leaves the pin at ${new_short} and names the emergency command's rollback."
fi

# ── Dry-run exit ───────────────────────────────────────────────────
if $dryrun; then
    log "dry-run: would dump the database, rewrite .env, and recreate $CONTAINER_NAME."
    log "         $old_ref"
    log "      -> $new_ref"
    exit 0
fi

# ── Pre-deploy dump ────────────────────────────────────────────────
# Unconditional, and BEFORE the pin is rewritten: no dump, no deploy.  It is
# taken for every release, not only migration-bearing ones, because "this
# release could not have moved the schema" is a claim about the image, and
# the dump costs about half a megabyte.
take_dump "predeploy_${new_short}"

# ── Deploy ─────────────────────────────────────────────────────────
log "rewriting SHEKEL_IMAGE in $ENV_FILE ..."
write_env_pin "$new_ref"

log "docker compose up -d $COMPOSE_SERVICE ..."
# shellcheck disable=SC2310 ## deliberate: a boolean predicate, and its
# own failure is the branch being taken -- not an error to propagate.
if ! compose_up; then
    # `docker compose up -d` reporting failure USUALLY means the deploy
    # failed in the migrate service, which the app waits on, and then the
    # app's new container was created and never started.  A failure inside
    # the deploy's step 3 migrated nothing; one after it (step 4, the first
    # user's seed) leaves the new stamp; and the `up` can fail with the
    # deploy still running.  Rather than guess from the exit status, ask the
    # database: if the stamp is still something ${old_short} can resolve, the
    # ordinary revert is correct.  Asked once a container that could still
    # commit is stopped, so the answer is final.
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! stop_failed_container; then
        refuse_unstoppable "docker compose up rejected ${new_short}."
    fi
    if ! $OLD_RUNS_HERE; then
        refuse_layout "docker compose up rejected ${new_short}."
    fi
    if ! $OLD_RECORDED; then
        refuse_unrecorded "docker compose up rejected ${new_short}."
    fi
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! repin_is_safe; then
        refuse_to_repin "docker compose up rejected ${new_short}."
    fi
    log "compose up failed; reverting .env to $old_ref."
    save_failed_container_log
    write_env_pin "$old_ref"
    # shellcheck disable=SC2310 ## deliberate: the WARN is the handling.
    if ! compose_up || ! runs_release "$old_ref"; then
        log "WARN: the revert's compose up failed, or its containers do not run"
        log "  ${old_short}; container state unknown."
    fi
    ntfy_notify 5 "Shekel deploy FAILED (compose)" \
        "compose up rejected ${new_short}; reverted to ${old_short}. Failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
    exit 1
fi

# The release is what the containers run, so another image than the target
# under its pin is a failure, met as an unhealthy release is (`runs_release`,
# step#5223); every `up` below is asked the same.
# shellcheck disable=SC2310 ## deliberate: a boolean predicate, and its
# own failure is the branch being taken -- not an error to propagate.
if ! runs_release "$new_ref"; then
    failure="the containers do not run ${new_short}."
else
    log "waiting for $CONTAINER_NAME to report healthy (timeout ${HEALTH_TIMEOUT_S}s) ..."
    # shellcheck disable=SC2310 ## as above.
    if wait_healthy; then
        log "deploy OK: ${old_short} -> ${new_short}"
        log "pre-deploy dump kept at: ${DUMP_PATH}"
        # A rollback's target is in the record already, and the emergency
        # command's was not checked.
        if $checked && ! $rollback; then
            record_version "$new_ref"
        fi
        title="Shekel deployed"
        $checked || title="Shekel deployed UNCHECKED"
        ntfy_notify 3 "$title" "${old_short} -> ${new_short}"
        exit 0
    fi
    failure="${new_short} did not report healthy within ${HEALTH_TIMEOUT_S}s."
fi

# ── Rollback ───────────────────────────────────────────────────────
# The F-8 fork.  A stamp the previous image cannot resolve -- a release whose
# deploy's step 3 COMMITTED its migrations before something later failed --
# has no working rollback, so it gets the refusal instead of a second dead
# container.  A step-3 failure left the stamp unmoved (plan step X-cv) and
# re-pins below.  A migrate container still running the deploy is stopped
# before the stamp is read, and the read waits for any commit it already sent,
# so a step 3 still in flight cannot commit behind the read (ruling R-BAL115).
# shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
if ! stop_failed_container; then
    refuse_unstoppable "$failure"
fi
if ! $OLD_RUNS_HERE; then
    refuse_layout "$failure"
fi
if ! $OLD_RECORDED; then
    refuse_unrecorded "$failure"
fi
# shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
if ! repin_is_safe; then
    refuse_to_repin "$failure"
fi

log "rolling back to $old_ref ..."
save_failed_container_log
write_env_pin "$old_ref"
# shellcheck disable=SC2310 ## deliberate: a boolean predicate, and its
# own failure is the branch being taken -- not an error to propagate.
if compose_up && runs_release "$old_ref" && wait_healthy; then
    log "rollback healthy. Failed target: $new_ref"
    log "pre-deploy dump kept at: ${DUMP_PATH}"
    log "failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
    ntfy_notify 5 "Shekel deploy FAILED, rolled back" \
        "${failure} Reverted to ${old_short}. Failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
    exit 1
fi

# Rollback also unhealthy -- manual intervention required.  Reached only when
# the previous image CAN resolve the current stamp, so the migration level is
# not the suspect; something both images meet is (schema drift the stamp does
# not record, the data, or the environment).  The dump is the recovery only
# when the failed release's step 3 committed what the previous image now
# refuses; docs/runbook/2_deployment.md s.2.3.  Also reached when the re-pin's own
# `compose up` failed and usually nothing started (finding BAL-540), and when
# its containers run another image than the previous pin (`runs_release`).
log "pre-deploy dump kept at: ${DUMP_PATH}"
log "failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
ntfy_notify 5 "Shekel deploy FAILED, rollback UNHEALTHY" \
    "Neither ${new_short} nor rollback ${old_short} is healthy. Container needs manual attention. Dump: ${DUMP_PATH}. Failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
die "rollback container also unhealthy; manual intervention required."
