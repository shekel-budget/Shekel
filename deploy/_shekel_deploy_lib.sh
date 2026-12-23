#!/usr/bin/env bash
# _shekel_deploy_lib.sh -- the functions deploy/shekel-deploy.sh runs.
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, through `readlink -f` of
# itself, as it loads scripts/_container_lib.sh (ruling R-BAL254), and refuses
# to start without it.  It holds the helpers the script's run calls, moved
# whole from the script so neither file passes the 1,000-line rule
# (ruling#3544); the script keeps its header, its settings, its arguments with
# `usage`, the run up to the dump-only run, and the functions it runs before
# this file is loaded or beside what each serves: `_cannot_load`, `_untrusted`,
# `trusted` and `trusted_tree`, which check this file before it is loaded;
# `docker`, beside the path it runs; and `sweep_part_file` and `end_run`, with
# the traps that run them.  The refusals a failed deploy ends with, when it will
# not re-pin the previous image, are _shekel_deploy_refusals.sh's, the deploy's
# run from its target to its end is _shekel_deploy_run.sh's, and the database's
# move to another PostgreSQL major is _shekel_deploy_major.sh's, each beside
# this file.  The functions read the settings and the run's state from the script's
# globals, so they mean nothing sourced anywhere else.
# shellcheck shell=bash

log() { printf '[shekel-deploy] %s\n' "$*"; }
die() {
    printf '[shekel-deploy] ERROR: %s\n' "$*" >&2
    exit 1
}

ntfy_notify() {
    # ntfy_notify <priority 1-5> <title> <body>
    local prio="$1" title="$2" body="$3"
    if [ ! -r "$NTFY_TOKEN_FILE" ]; then
        log "WARN: $NTFY_TOKEN_FILE unreadable; skipping ntfy."
        return 0
    fi
    local token
    token=$(tr -d '\r\n' <"$NTFY_TOKEN_FILE")
    "$CURL" -fsS --max-time 10 \
        -H "Authorization: Bearer ${token}" \
        -H "Title: ${title}" \
        -H "Priority: ${prio}" \
        -H "Tags: shekel,deploy" \
        -d "${body}" \
        "${NTFY_URL}/${NTFY_TOPIC}" >/dev/null \
        || log "WARN: ntfy publish failed (non-fatal)."
}

# The first 12 hex digits of a reference's digest: a label for the log and
# ntfy, never a reference, so nothing is pulled or run by it.
short() { printf '%s' "${1##*@sha256:}" | cut -c1-12; }

read_env_pin() {
    # The pin: the value of the first SHEKEL_IMAGE= line, the image's full
    # reference.  SHEKEL_IMAGE_DIGEST= is another line, which this never reads.
    awk '/^SHEKEL_IMAGE=/{sub(/^SHEKEL_IMAGE=/,""); print; exit}' "$ENV_FILE"
}

write_env_pin() {
    # In-place rewrite preserving file perms (.env is root's, mode 600).
    # Handed a reference that has passed REFERENCE_SHAPE, so it holds no `|`,
    # `&` or backslash: sed's replacement puts it in place verbatim.  1, saying
    # so and with the pin as it was, when it cannot.
    local new="$1" tmp
    if tmp=$(mktemp "${ENV_FILE}.XXXXXX") \
        && sed "s|^SHEKEL_IMAGE=.*|SHEKEL_IMAGE=${new}|" "$ENV_FILE" >"$tmp" \
        && grep -qxF "SHEKEL_IMAGE=${new}" "$tmp" \
        && chmod --reference="$ENV_FILE" "$tmp" && mv "$tmp" "$ENV_FILE"; then
        return 0
    fi
    rm -f "$tmp"
    log "ERROR: failed to rewrite SHEKEL_IMAGE in $ENV_FILE (line missing?)" >&2
    return 1
}

# shellcheck disable=SC2154 ## _self is the script's: the file running,
# resolved before this file loads.
load_settings() {
    # load_settings <file>: set each SHEKEL_ variable the settings file names
    # (deploy/shekel-deploy.sh's Settings block).  A line is blank, a comment
    # starting `#`, or KEY=value, the value taken as written: no quotes, no
    # expansion, nothing run.  Refused, before anything is touched: a line of
    # another shape; a key the script reads no default for, found as its line
    # spells it, `${KEY:-`, so a key misspelt or retired never goes unnoticed
    # while the default it was meant to replace stays in force; a key given
    # twice; and an empty value, which the script's `:-` would read as none.
    local file="$1" line key value number=0
    local -A given=()
    while IFS= read -r line || [ -n "$line" ]; do
        number=$((number + 1))
        case "$line" in
            "" | "#"*) continue ;;
        esac
        if ! [[ "$line" =~ ^(SHEKEL_[A-Z0-9_]+)=(.*)$ ]]; then
            die "${file}, line ${number}, is not KEY=value with a SHEKEL_ key."
        fi
        key="${BASH_REMATCH[1]}"
        value="${BASH_REMATCH[2]}"
        if ! grep -qF -- "\${${key}:-" "$_self"; then
            die "${file}, line ${number}, sets ${key}, which ${_self} reads no
   default for: a key misspelt or no longer read."
        fi
        if [ -n "${given[$key]+set}" ]; then
            die "${file}, line ${number}, sets ${key} a second time."
        fi
        if [ -z "$value" ]; then
            die "${file}, line ${number}, gives ${key} no value."
        fi
        given[$key]=1
        printf -v "$key" '%s' "$value"
    done <"$file"
}

signature_holds() {
    # signature_holds <reference>: 0 when cosign finds, on the image the
    # reference names, a signature by COSIGN_IDENTITY, the image-build
    # workflow of REPOSITORY on main (deploy/shekel-deploy.sh's Settings
    # block); 1 when it does not, or cannot say.  Sets COSIGN_SAID to its
    # stderr, which says so when it was stopped for taking too long
    # (`within_limit`): its stdout, the verified payload, is dropped.  On a
    # refusal it names the identity the signature does carry.  After a move the
    # release's dry run is that identity's first read (ruling#4384 point 6), and
    # a bare "FAILED" would leave the operator to run cosign again by hand.
    log "cosign verify ${1},"
    log "  signed by ${COSIGN_IDENTITY} ..."
    COSIGN_SAID=$(within_limit "$COSIGN" verify \
        --certificate-identity "$COSIGN_IDENTITY" \
        --certificate-oidc-issuer "$COSIGN_OIDC_ISSUER" \
        "$1" 2>&1 >/dev/null) || return 1
    log "cosign verify OK."
}

check_signature() {
    # check_signature <reference>: return when the image's signature holds
    # (`signature_holds`); refuse otherwise, before anything is written.  A
    # deploy's every new target is checked, and no argument skips it (the
    # script's header).
    local reference="$1"
    if ! [ -x "$COSIGN" ]; then
        cat >&2 <<EOF
[shekel-deploy] ERROR: cosign is not installed at ${COSIGN}.
  Your prod image is keyless-signed by .github/workflows/docker-publish.yml
  and your audit posture (F-155) requires verification before deploy.

  Install (one-shot, current stable):
    curl -sSL -o /tmp/cosign \\
      https://github.com/sigstore/cosign/releases/latest/download/cosign-linux-amd64
    sudo install -m 0755 /tmp/cosign ${COSIGN}
    ${COSIGN} version

  Then re-run this script.  The emergency command, shekel-deploy-unchecked,
  deploys without the check (NOT recommended -- it bypasses the supply-chain
  check).
EOF
        exit 1
    fi
    # shellcheck disable=SC2310 ## a predicate; failure is the branch.
    if ! signature_holds "$reference"; then
        die "cosign verify FAILED for ${reference}. Aborting.
   cosign said:
${COSIGN_SAID}"
    fi
}

recorded() {
    # recorded <reference>: 0 when the reference is a line of root's record of
    # checked versions, CHECKED_VERSIONS, whole: an image that passed the
    # signature check here and then ran healthy (`record_version`).  No
    # record yet is a record holding nothing.  One that cannot be read
    # answers nothing, so the run stops rather than guess either way.
    local status=0
    [ -e "$CHECKED_VERSIONS" ] || return 1
    grep -qxF -- "$1" "$CHECKED_VERSIONS" || status=$?
    case "$status" in
        0) return 0 ;;
        1) return 1 ;;
        *)
            die "could not read ${CHECKED_VERSIONS}, the record of checked versions
   (grep exited ${status}).  It decides what a rollback may run, so this
   script will not guess it.  Nothing has been changed."
            ;;
    esac
}

# shellcheck disable=SC2154 ## checked is the run's, set by
# deploy/shekel-deploy.sh from the name it was started by.
may_return_to() {
    # may_return_to <reference>: 0 when a rollback, by hand or automatic, may
    # run the image: one the record holds (ruling#5291).  The signature check
    # is not asked again there, since after a move it refuses every image
    # signed before it.  The emergency command consults no record, so any
    # image may be returned to by it.
    # shellcheck disable=SC2310 ## recorded stops the run on a record it
    # cannot read, so its status here is only its answer.
    ! $checked || recorded "$1"
}

# shellcheck disable=SC2034 ## the refusals print both, and this file one.
return_commands() {
    # return_commands <reference>: set ROLLBACK_COMMAND and RESTORE_COMMAND to
    # the two commands that return production to the version, as they are typed
    # (deploy/shekel-deploy.sh, EMERGENCY_COMMAND): the rollback, for a version
    # that can run on the database as it stands, and the restore, for one that
    # cannot.  Each is the one that asks the record when the record holds the
    # version, and else the one that asks none, since the first would refuse it.
    # A run that itself asks no record names those too, whatever the record
    # holds.
    ROLLBACK_COMMAND="$EMERGENCY_COMMAND"
    RESTORE_COMMAND="$UNCHECKED_RESTORE_COMMAND"
    # shellcheck disable=SC2310 ## as in may_return_to.
    if $checked && recorded "$1"; then
        ROLLBACK_COMMAND="sudo shekel-deploy"
        RESTORE_COMMAND="sudo shekel-restore"
    fi
}

record_version() {
    # record_version <reference>: add the reference to the record of checked
    # versions, once, after the run that checked its signature saw both its
    # containers run it healthy.  Written whole to a file beside the record
    # and renamed over it, so a run cut short leaves the record as it was,
    # never a part of a line another reference could match.  A failure warns
    # and the run goes on, since the deploy it follows has succeeded; the next
    # deploy's pre-flight then says its previous pin is not in the record.
    local reference="$1" written=""
    # shellcheck disable=SC2310 ## as in may_return_to.
    if recorded "$reference"; then
        return 0
    fi
    if written=$(mktemp "${CHECKED_VERSIONS}.XXXXXX") \
        && {
            if [ -e "$CHECKED_VERSIONS" ]; then
                cat -- "$CHECKED_VERSIONS"
            fi
            printf '%s\n' "$reference"
        } >"$written" \
        && chmod 0644 "$written" && mv -- "$written" "$CHECKED_VERSIONS"; then
        log "added to the record of checked versions: ${reference}"
        return 0
    fi
    if [ -n "$written" ]; then
        rm -f -- "$written"
    fi
    log "WARN: could not add ${reference} to ${CHECKED_VERSIONS}:"
    log "      until a deploy adds it, a rollback to it is refused."
}

# shellcheck disable=SC2154 ## dryrun, old_ref and old_short are the run's, set
# by deploy/shekel-deploy.sh before the pre-flight calls this.
admit_previous() {
    # Whether the previous version, which the record does not hold, belongs
    # there, adding it when it does: 0 when the app was seen running it
    # healthy (OLD_RAN_HEALTHY) and its signature passes the check, the two
    # things the record says of every version it holds.  A release that came
    # up only after its own deploy had given up on it, started again by hand,
    # is such a version, as is one the emergency command left: no run has
    # added it, and without this the next failure would be refused its
    # automatic rollback, with nothing wrong with the version it returns to.
    #
    # Asked of the version a run leaves, a --rollback's too, never of a
    # rollback's target, which the record must hold already.  A signature
    # that is refused, or that cosign cannot reach, stops nothing: the version
    # stays out and a failure is refused as it was, and the reason is said.  A
    # dry run checks it, says it would be added, and adds nothing.
    if ! $OLD_RAN_HEALTHY; then
        return 1
    fi
    log "${old_short}, running healthy here, is not in the record of checked versions;"
    log "  checking it ..."
    # shellcheck disable=SC2310 ## a predicate; failure is the branch.
    if ! signature_holds "$old_ref"; then
        log "cosign did not verify it, and said:"
        printf '%s\n' "$COSIGN_SAID" | sed 's/^/    /'
        return 1
    fi
    if $dryrun; then
        log "dry-run: would add ${old_ref} to the record of checked versions."
        return 0
    fi
    record_version "$old_ref"
    recorded "$old_ref"
}

within_limit() {
    # within_limit <program> <argument>...: run a program that asks another
    # machine, returning its status, and stop it once NETWORK_TIMEOUT_S have
    # passed, saying so on stderr: a server that accepts and never answers
    # would otherwise hold the run, and with it every other deploy, restore
    # and install, for good.  The program by its path, since `timeout` cannot
    # run a function.  Only ever before the pin is written, or a restore stops
    # the app, so stopping it leaves production as it was.
    local status=0
    timeout --kill-after=10 "$NETWORK_TIMEOUT_S" "$@" || status=$?
    case "$status" in
        124 | 137)
            printf '%s had not finished after %ss, so it was stopped: the server it\n   asked has stopped answering, or is too slow.\n' \
                "${1##*/}" "$NETWORK_TIMEOUT_S" >&2
            ;;
        *) : ;;
    esac
    return "$status"
}

pull_image() {
    # pull_image <reference>: pull the image, or refuse with nothing changed.
    # The one place a run fetches an image: every other docker command that
    # would fetch one it lacks is told `--pull never` (`compose_up`,
    # `image_migration_revisions`, `image_holds_program`), so none can wait on
    # a registry, least of all once the pin is written.
    # shellcheck disable=SC2310 ## one program, whose status is the branch.
    if ! within_limit "$DOCKER" pull -q "$1" >/dev/null; then
        die "docker pull ${1} failed (above).  Nothing has been changed."
    fi
}

stack_compose() {
    # stack_compose <argument>...: `docker compose` of the stack's files, read
    # as compose finds them in the stack's folder.
    (cd "$SHEKEL_DIR" && docker compose "$@")
}

hold_image() {
    # hold_image <reference>: return once this machine's docker holds the
    # image, pulling it when it does not (`pull_image`).
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    if ! docker image inspect --format '{{.Id}}' "$1" >/dev/null 2>&1; then
        log "this machine's docker holds no image ${1}; pulling it ..."
        pull_image "$1"
    fi
}

# shellcheck disable=SC2154 ## old_ref is the run's, set by
# deploy/shekel-deploy.sh before any run calls this.
hold_stack_images() {
    # Hold every image `compose_up`, or a restore's start, would start beside
    # the version's own: the database's and Valkey's, which the compose files
    # pin, so files just installed may name one this machine has never run.
    # Asked before anything is written, or the app is stopped, since neither
    # start may fetch one.  The pin's own is passed over: a deploy holds it
    # already (`preflight_migrations`), and a restore is leaving it.
    local listed image
    local -a images
    # shellcheck disable=SC2310,SC2311 ## docker() is one call of DOCKER, whose
    # status is the program's own: errexit being off inside it masks nothing.
    if ! listed=$(stack_compose config --images "$COMPOSE_SERVICE"); then
        die "docker compose could not list the images the compose files in
   ${SHEKEL_DIR} start (its error is above).  Nothing has been changed."
    fi
    mapfile -t images <<<"$listed"
    for image in "${images[@]}"; do
        if [ "$image" != "$old_ref" ]; then
            hold_image "$image"
        fi
    done
}

installed_files_differ() {
    # installed_files_differ <reference>: 0 when production's installed files
    # are not those of the commit the image was built from, having set
    # FILES_DIFFER to why and INSTALL_COMMIT to that commit, or to nothing
    # when the image names none; 1 when they are, having set
    # INSTALLED_VERSION to the package's version (step#5223, ruling#5433).
    #
    # The image's commit is its REVISION_LABEL, a whole commit id.  What is
    # installed is pacman's answer, the one record of it (ruling#5333):
    # PRODUCTION_PACKAGE's version, rCOUNT.COMMIT-REL, names the commit it was
    # built from whole (ruling#5434), compared with the label as one string,
    # and `pacman -Qkk` exits 1 when a file of it is changed or missing since
    # its install (measured 2026-12-21, pacman 7.1).  An answer docker or
    # pacman cannot give is a difference too: what cannot be read cannot be
    # said to match.  pacman's own error reaches the terminal, above what the
    # caller prints.
    local reference="$1" commit version changed
    FILES_DIFFER=""
    INSTALL_COMMIT=""
    INSTALLED_VERSION=""
    # shellcheck disable=SC2310,SC2311 ## docker() is one call of DOCKER, whose
    # status is the program's own: errexit being off inside it masks nothing.
    if ! commit=$(docker image inspect \
        --format "{{index .Config.Labels \"${REVISION_LABEL}\"}}" "$reference"); then
        FILES_DIFFER="the commit ${reference} was built from could not be read."
        return 0
    fi
    if ! [[ "$commit" =~ $COMMIT_SHAPE ]]; then
        FILES_DIFFER="${reference} names no commit in its ${REVISION_LABEL}
label (it holds '${commit}'), so the files it runs with cannot be told."
        return 0
    fi
    INSTALL_COMMIT="$commit"
    if ! version=$("$PACMAN" -Q "$PRODUCTION_PACKAGE"); then
        FILES_DIFFER="pacman names no installed ${PRODUCTION_PACKAGE}, and ${reference}
was built from ${commit}."
        return 0
    fi
    if ! [[ "$version" =~ ^"${PRODUCTION_PACKAGE} "(r[0-9]+\.([0-9a-f]+)-[0-9]+)$ ]]; then
        FILES_DIFFER="pacman's line for ${PRODUCTION_PACKAGE}, '${version}', names no commit as its
version, and ${reference} was built from ${commit}."
        return 0
    fi
    if [ "${BASH_REMATCH[2]}" != "$commit" ]; then
        FILES_DIFFER="they are commit ${BASH_REMATCH[2]}'s
(${version}), and ${reference} was built from ${commit}."
        return 0
    fi
    INSTALLED_VERSION="${BASH_REMATCH[1]}"
    if ! changed=$("$PACMAN" -Qkk "$PRODUCTION_PACKAGE" 2>&1); then
        FILES_DIFFER="they are commit ${commit}'s, ${reference}'s own, and pacman finds
files of them changed or missing since their install:
${changed}"
        return 0
    fi
    return 1
}

check_installed_files() {
    # check_installed_files <reference> <refuse|warn>: say whether production's
    # installed files are those of the commit the image was built from
    # (`installed_files_differ`), so a dry run reports it.  When they are not,
    # `warn` says how and goes on, and anything else refuses, with nothing
    # changed, naming the install of that commit's files when the image names
    # one.  A deploy refuses, since it runs the target under the files of the
    # target's own commit; a rollback, by hand or automatic, warns, since it
    # returns to an image that ran under its own commit's files (ruling#5295,
    # ruling#5433).  Whether to install those turns on the major they pin, so a
    # warning's install is named by `say_install`, once the majors are known.
    local reference="$1" said line
    # shellcheck disable=SC2310 ## a predicate: its answer is the branch.
    if ! installed_files_differ "$reference"; then
        log "installed files: ${PRODUCTION_PACKAGE} ${INSTALLED_VERSION}, of the commit"
        log "  ${reference} was built from, unchanged since their install."
        return 0
    fi
    said="$FILES_DIFFER"
    if [ "$2" != warn ]; then
        if [ -n "$INSTALL_COMMIT" ]; then
            said+=$'\n'"The install that puts that commit's files in place:"
            said+=$'\n'"  sudo shekel-install ${INSTALL_COMMIT}"
        fi
        die "production's installed files are not those of the commit
   ${reference} was built from: ${said//$'\n'/$'\n'   }
   A deploy runs its target under the files of the target's own commit
   (ruling#5295).  Nothing has been changed."
    fi
    log "WARN: production's installed files are not those of the commit"
    log "  ${reference} was built from:"
    while IFS= read -r line; do
        log "  ${line}"
    done <<<"$said"
}

image_migration_revisions() {
    # Echo the migration filenames an image carries, one per line, C-sorted.
    #
    # Runs the image with its entrypoint replaced, so nothing boots: no
    # database connection, no migration, no server.  The listing is NOT
    # error-suppressed: a missing directory -- a `migrations/` rename, a
    # changed WORKDIR -- must surface as a failure, because an empty list is
    # otherwise indistinguishable from "this image has no migrations" and
    # would silently disable every check built on it.
    #
    # Handed the pin's or the target's own reference, each held by now
    # (`hold_image`).  docker runs the copy the daemon holds and pulls nothing,
    # so the CURRENT image is listed from this machine even where its address
    # serves it no longer, as after a move.
    local ref="$1"
    docker run --rm --pull never --entrypoint /bin/sh "$ref" -c \
        "ls -1 ${IMAGE_MIGRATIONS_DIR}/*.py | xargs -r -n1 basename | LC_ALL=C sort"
}

image_listing_or_die() {
    # Echo one image's migration listing, refusing an empty or failed answer.
    local ref="$1" role="$2" listing
    # shellcheck disable=SC2310 ## deliberate, and the shape used throughout
    # this script: the helper is one `docker run` whose status IS the branch
    # condition, so errexit being disabled inside it masks nothing.
    if ! listing=$(image_migration_revisions "$ref"); then
        die "could not list ${IMAGE_MIGRATIONS_DIR} in the ${role} image
   (${ref}).  Refusing to deploy: every check below rests on that listing,
   and guessing would re-arm the failure this script exists to stop."
    fi
    if [ -z "$listing" ]; then
        die "the ${role} image (${ref}) reports ZERO migrations in
   ${IMAGE_MIGRATIONS_DIR}.  Every real image carries over a hundred, so this
   is a broken probe -- a renamed directory or a changed WORKDIR -- not an
   image without migrations.  Refusing to read it as 'nothing to worry about',
   which is how this check would silently stop working."
    fi
    printf '%s\n' "$listing"
}

image_runs_this_layout() {
    # 0 when the image holds the migrate service's entrypoint, so it can run
    # under the compose files in place; 1 when it does not.  The migrate
    # service runs MIGRATE_ENTRYPOINT from the app's image (card step#2166),
    # and an image built before that card has none: its migrate container
    # cannot start, so its `up` fails and its app is never started.
    #
    # A status that is docker's own answers nothing (image_holds_program,
    # scripts/_container_lib.sh), so it stops the run as a failed listing does.
    local ref="$1" role="$2" status=0
    # shellcheck disable=SC2310 ## one `docker run`, whose status is the answer.
    image_holds_program "$ref" "$MIGRATE_ENTRYPOINT" || status=$?
    case "$status" in
        0) return 0 ;;
        1) return 1 ;;
        *)
            die "could not ask the ${role} image (${ref}) whether it holds
   ${MIGRATE_ENTRYPOINT} (docker run exited ${status}).  Whether it can run
   under the compose files in place rests on that answer, so this script will
   not guess it."
            ;;
    esac
}

db_stamped_revisions() {
    # Echo the Alembic revision(s) the database is currently stamped at.
    # This row is the authority: `CommandError: Can't locate revision` names
    # this value, so "can image X boot against this database" is decidable
    # from it plus X's migration listing.
    #
    # FOR SHARE, so the read waits for a transaction that holds the row (plan
    # step balance:X-cv, ruling R-BAL115).  Alembic stamps with an UPDATE, so
    # a step 3 that migrated holds the row lock until it ends; a COMMIT its
    # container sent before being stopped still completes on the server, and
    # this read then returns what it committed rather than the old value.  A
    # step 3 cut off mid-statement aborts at its next read from the dead
    # client, so the wait is one statement at most -- a count, not a time:
    # nothing bounds that statement (statement_timeout is 0), so a step 3
    # stuck behind another session's lock holds this read as long.  The
    # re-read logs before it waits (`repin_is_safe`).  The pre-flight's read,
    # with nothing migrating, never waits.
    docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -tAc \
        "SELECT version_num FROM public.alembic_version FOR SHARE"
}

image_resolves_revisions() {
    # 0 when *listing* carries a migration script for every revision given.
    # Alembic resolves a revision by finding the script whose id it is, so
    # file presence answers the same question without booting anything.
    #
    # A `case` over the listing, with NO PIPE (plan step balance:X-dm, finding
    # BAL-618).  The spelling it replaced, `printf '%s\n' "$listing" | grep -q
    # "^${rev}_"`, could answer NO for a listed revision: printf writes a
    # multi-line listing in more than one write(2), `grep -q` exits at its
    # first match, and a match on an early line could leave printf writing into
    # a closed pipe.  SIGPIPE killed printf with status 141, and pipefail then
    # failed the pipeline.  Every caller asks a safety question (the pre-flight,
    # the re-pin decision, the refusal's diagnosis), so a false NO refused a
    # deploy, refused a rollback that would have worked, or named only the dump
    # restore.  The leading newline lets the first line match like every other
    # line, and the quoted revision matches literally, where grep read it as a
    # pattern (every revision id is lowercase letters and digits).
    local listing="$1" revisions="$2" rev
    for rev in $revisions; do
        case $'\n'"${listing}" in
            *$'\n'"${rev}"_*) : ;;
            *) return 1 ;;
        esac
    done
    return 0
}

# shellcheck disable=SC2034 ## ADDED_REVISIONS is read by
# deploy/shekel-deploy.sh, where it is declared, and _shekel_deploy_refusals.sh.
preflight_migrations() {
    # Establish OLD_MIGRATIONS, NEW_MIGRATIONS, STAMPED_REVISIONS and the
    # informational ADDED_REVISIONS, then refuse a target that could not boot
    # against the database as it stands.
    #
    # "Does this release ADD migrations" is NOT the safety question -- it is
    # directional, and it reads a rollback (an older target, which adds
    # nothing) as safe when it is precisely the image that cannot resolve
    # today's schema.  The question asked here is direction-free.
    local old="$1" new="$2"
    # The target is held already.  The current image may not be, as on a
    # machine whose pin has never run there.
    hold_image "$old"
    log "pre-flight: reading ${IMAGE_MIGRATIONS_DIR} from both images ..."
    OLD_MIGRATIONS=$(image_listing_or_die "$old" "CURRENT")
    NEW_MIGRATIONS=$(image_listing_or_die "$new" "TARGET")

    # LC_ALL=C on comm: the listings were sorted in the container's C locale,
    # and comm verifies its inputs' order in the CALLER's.  Today's filenames
    # collate identically either way, but not every revision id here is hex
    # (c3d4e5f6g7h8_... exists), so that agreement is not structural.
    ADDED_REVISIONS=$(LC_ALL=C comm -13 \
        <(printf '%s\n' "$OLD_MIGRATIONS") \
        <(printf '%s\n' "$NEW_MIGRATIONS"))

    # shellcheck disable=SC2310 ## boolean predicate; see image_listing_or_die.
    if ! STAMPED_REVISIONS=$(db_stamped_revisions); then
        die "could not read public.alembic_version from ${DB_CONTAINER}.  That
   row decides whether a rollback is possible, so this script will not proceed
   without it."
    fi
    if [ -z "$STAMPED_REVISIONS" ]; then
        die "public.alembic_version is EMPTY on ${DB_NAME}.  An uninitialised
   database is not a state this script should deploy over."
    fi
    local stamped_line
    stamped_line=$(printf '%s' "$STAMPED_REVISIONS" | tr '\n' ' ')
    log "database is stamped at: ${stamped_line}"

    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! image_resolves_revisions "$NEW_MIGRATIONS" "$STAMPED_REVISIONS"; then
        return_commands "$new"
        die "the TARGET image cannot resolve the revision this database is
   stamped at, so its deploy would die at step 3, in the migrate service,
   exactly as the previous image does in finding F-8.  This is what deploying
   an image OLDER than the database looks like.  A genuine downgrade means
   restoring a dump taken at or before that revision FIRST, then running this
   target on it.  The restore does both, given a dump taken while it ran:
     ${RESTORE_COMMAND} ${new} ${BACKUP_DIR}/<dump>"
    fi
}

preflight_layout() {
    # preflight_layout <target>: whether the compose files in place and the
    # target belong together.  Refuses, with nothing changed, files that hold
    # no migrate service and a target those files cannot run.  The files are
    # asked first: what is said of the target below is said of their migrate
    # service.  The deploy asks it of its target, and the restore of the
    # version it returns to; whether the previous image could be re-pinned is
    # the deploy's own question (`run_deploy`).
    local target="$1" services

    # The image and the compose files reach this host separately (card
    # step#2166): the files of a release by its host steps, the image by this
    # script.  Files from before the migrate service have nothing that runs the
    # target's deploy, and hand its web container the superuser's password,
    # which its entrypoint refuses, so its `up` would replace the app serving
    # now with one that never starts.  `config` renders the files as `up`
    # would and starts nothing; its own error, on stderr, reaches the terminal.
    # shellcheck disable=SC2310,SC2311 ## one program, whose status is the branch.
    if ! services=$(stack_compose config --services); then
        die "docker compose could not read the compose files in ${SHEKEL_DIR}
   (its error is above).  Nothing has been changed."
    fi
    case $'\n'"${services}"$'\n' in
        *$'\n'"${MIGRATE_SERVICE}"$'\n'*) : ;;
        *)
            die "the compose files in ${SHEKEL_DIR} hold no ${MIGRATE_SERVICE} service: they
   are from before card step#2166, which moved the deploy out of the web
   container.  Under them nothing would run the target's deploy, and its web
   server refuses to start.  Bring the files to the release's first, by its
   host steps: docs/runbook/2_deployment.md 2.5 and 2.6.  Nothing has been
   changed."
            ;;
    esac

    # Whether the target can run under the compose files in place.  --rollback
    # and the restore take any image the record holds, one built before card
    # step#2166 among them: its migrate container could not start, so its `up`
    # would fail once the app serving now had been replaced.
    # shellcheck disable=SC2310 ## boolean predicate; see image_listing_or_die.
    if ! image_runs_this_layout "$target" "TARGET"; then
        die "the TARGET image cannot run under the compose files in place: their
   migrate service runs ${MIGRATE_ENTRYPOINT}, which it does
   not hold, so its deploy could not start and no app would come up.  An image
   built before card step#2166 is this case, and going back to one takes the
   compose files it ran under as well as its reference; this script changes the
   pin alone.  Nothing has been changed."
    fi
}

# shellcheck disable=SC2154 ## old_ref, old_short and new_short are the
# run's, set by deploy/shekel-deploy.sh before any failure path can call this.
stop_failed_container() {
    # Stop what a failed deploy left running, before the stamp is re-read.
    #
    # The migrate container, so the read that follows is FINAL (plan step
    # balance:X-cv, rulings R-BAL115 and R-BAL119).  Since card step#2166 the
    # deploy, step 3 with it, runs there, and step 3's one transaction could
    # commit the new stamp after it is read: a `compose up` that failed with
    # the deploy still running leaves it running.  A one-shot that is running
    # is inside a deploy, whatever image it runs, so it is stopped: once
    # stopped it can start no NEW commit, and a COMMIT it had already sent is
    # what the read's FOR SHARE waits for (`db_stamped_revisions`).  It runs
    # `restart: "no"`, so the stop holds.  One that has exited can commit
    # nothing and is left as it is, its log intact.
    #
    # Returns 1 when the migrate container could not be stopped.  That is the
    # one case whose read is not final, and the caller refuses to re-pin on it
    # (`refuse_unstoppable`).  A container whose state cannot be read counts
    # as not running (`container_running`): if the daemon is down, the stamp
    # read after this fails too, which already refuses.  Stated, not closed: a
    # failure of that one inspect that the daemon recovers from before the
    # read skips the stop, and that read is then as final as every read was
    # before X-cv.
    #
    # Then the app container, unless it runs the PREVIOUS image, so a failed
    # release is never left serving (ruling#3539): an app that came up
    # unhealthy, or slower than the health window, is stopped, and a refused
    # rollback leaves it so.  So is one running an image that is neither, as
    # a compose file reading its image from anywhere but the pin starts
    # (`runs_release`, step#5223): that image passed no check here.  It runs
    # no migration and cannot move the stamp, so a stop that fails is a
    # warning, and the decision goes on.  It runs `restart: unless-stopped`,
    # so a manual stop holds.
    #
    # The previous image's app is told apart by IMAGE ID, not by the
    # reference spelling the compose file happens to use.  On the
    # compose-failure path compose can fail BEFORE replacing the running
    # previous container, which still serves a release that did not fail:
    # stopping it would buy only downtime.  An absent container needs no stop.
    # A previous image whose ID cannot be read is no reason to leave a failed
    # release serving, so the container is stopped then: downtime is the
    # cheaper error.
    local running previous
    # shellcheck disable=SC2310 ## boolean predicate; see image_listing_or_die.
    if container_running "$MIGRATE_CONTAINER"; then
        log "stopping ${MIGRATE_CONTAINER}, still running the deploy, so the stamp read is final ..."
        if ! docker stop "$MIGRATE_CONTAINER" >/dev/null; then
            log "could not stop ${MIGRATE_CONTAINER}."
            return 1
        fi
    fi
    running=$(docker inspect --format '{{.Image}}' "$CONTAINER_NAME" 2>/dev/null || true)
    if [ -z "$running" ]; then
        log "no ${CONTAINER_NAME} container to stop."
        return 0
    fi
    previous=$(docker image inspect --format '{{.Id}}' "$old_ref" 2>/dev/null || true)
    if [ -n "$previous" ] && [ "$running" = "$previous" ]; then
        log "${CONTAINER_NAME} runs ${old_short}, the release before; left as it is."
        return 0
    fi
    log "stopping ${CONTAINER_NAME} (running ${new_short} or another image than ${old_short}, or ${old_short}'s ID could not be read) so the failed release is not left serving ..."
    if ! docker stop "$CONTAINER_NAME" >/dev/null; then
        log "WARN: could not stop ${CONTAINER_NAME}; it may still be serving ${new_short}."
        log "      It runs no migration, so the stamp it cannot move is read as usual."
    fi
    return 0
}

repin_is_safe() {
    # 0 when the previously-pinned image can resolve whatever revision the
    # database is stamped at NOW.  Asked AFTER a failure rather than before:
    # the deploy may have migrated before falling over, and this is the only
    # question whose answer decides whether re-pinning recovers or kills.
    # Asked after `stop_failed_container` too, and read FOR SHARE, so the
    # answer cannot change behind it.
    # It also distinguishes the failure cases for free -- a deploy that never
    # started, or whose step 3 failed (one transaction since plan step
    # balance:X-cv), migrated nothing that stuck, so the stamp is unchanged
    # and the ordinary rollback still applies.
    #
    # STAMPED_REVISIONS becomes what the re-read found, or EMPTY when it found
    # nothing: the pre-flight's value describes the database before the
    # deploy, and `refuse_to_repin` must never report it as the database's
    # state after one (finding BAL-535).
    local stamped
    log "re-reading the stamp (waits for any step-3 transaction still ending) ..."
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! stamped=$(db_stamped_revisions) || [ -z "$stamped" ]; then
        STAMPED_REVISIONS=""
        log "could not re-read public.alembic_version after the failure;"
        log "treating the rollback as unsafe."
        return 1
    fi
    local stamped_line
    stamped_line=$(printf '%s' "$stamped" | tr '\n' ' ')
    log "database is now stamped at: ${stamped_line}"
    STAMPED_REVISIONS="$stamped"
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    image_resolves_revisions "$OLD_MIGRATIONS" "$stamped"
}

take_dump() {
    # take_dump <label>: pg_dump -Fc the whole database into
    # shekel_prod_<label>_<ts>.dump, then prove the artifact is readable.
    # Sets DUMP_PATH.  Any failure is fatal and happens BEFORE the pin moves.
    # A deploy's label is predeploy_<target>; --dump-only's is
    # dump_<current pin>.
    #
    # Written to a .part file and renamed only after the archive DECODES: a
    # truncated dump that wears a valid name is worse than no dump, because it
    # is the thing the failure path tells the operator to restore from (the
    # partial-file discipline audit finding OPS/SH-04 established for the
    # backup family).  DUMP_PART is global so the EXIT trap sweeps a straggler
    # left by a Ctrl-C, which is OPS/SH-04's third part.
    #
    # The readback is `dump_decodes` (scripts/_container_lib.sh, which says
    # why it decodes every data block rather than reading the table of
    # contents), the check scripts/restore.sh makes of this dump before it
    # restores it (ruling#3675).
    local label="$1" ts
    ts=$(date +%Y%m%d_%H%M%S)
    DUMP_PATH="${BACKUP_DIR}/shekel_prod_${label}_${ts}.dump"
    DUMP_PART="${DUMP_PATH}.part"

    # The folder is production's package's, readable by one group alone
    # (ruling#5487).  One this run made would be readable by every account,
    # so a missing folder is refused, never made.
    [ -d "$BACKUP_DIR" ] || die "${BACKUP_DIR}, the folder of dumps, does not exist.
   Production's package makes it, readable by the group shekel-dumps alone
   (ruling#5487): install the package (sudo shekel-install <a commit of main>)
   and run this again.  No dump, no deploy; the pin has NOT been touched."
    # shellcheck disable=SC2310 ## boolean predicate; see image_listing_or_die.
    if ! container_running "$DB_CONTAINER"; then
        die "database container '$DB_CONTAINER' is not running; no dump, no deploy."
    fi

    log "dumping ${DB_NAME} to ${DUMP_PATH} ..."
    # stderr is CAPTURED, not discarded: "pg_dump failed" without the reason
    # sends the operator hunting for a disk-full, an auth failure or a lock
    # timeout that the message already had in hand.
    local errfile status=0
    errfile=$(mktemp "${TMPDIR:-/tmp}/shekel-deploy-pgdump.XXXXXX")
    docker exec "$DB_CONTAINER" \
        pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc >"$DUMP_PART" 2>"$errfile" || status=$?
    if [ "$status" -ne 0 ]; then
        local reason
        # shellcheck disable=SC2312 ## display only: pg_dump's last lines, for
        # the refusal that follows whatever this read returns.
        reason=$(tr -d '\r' <"$errfile" | tail -3)
        rm -f "$errfile" "$DUMP_PART"
        DUMP_PART=""
        die "pg_dump exited ${status}; no dump, no deploy.  The pin has NOT
   been touched.  pg_dump said:
${reason}"
    fi
    rm -f "$errfile"

    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! dump_decodes "$DB_CONTAINER" "$DUMP_PART"; then
        rm -f "$DUMP_PART"
        DUMP_PART=""
        die "the dump was written but does not decode end to end -- treating
   it as truncated or corrupt.  No dump, no deploy."
    fi

    mv "$DUMP_PART" "$DUMP_PATH"
    DUMP_PART=""
    local bytes
    bytes=$(stat -c %s "$DUMP_PATH")
    log "dump OK: $DUMP_PATH (${bytes} bytes, decoded end to end)"
}

save_failed_container_log() {
    # Write the failed deploy's and app's logs beside the pre-deploy dump,
    # BEFORE a re-pin recreates their containers.  Sets FAILED_LOG_PATH.
    #
    # Re-pinning runs `docker compose up -d` with the previous pin, which
    # REPLACES both containers, and `docker logs` then shows the previous
    # image.  The failed run's own logs are the ones that say why it failed:
    # the migrate container's carries the deploy's -- an init_database refusal
    # names what to repair (plan step balance:X-cv made such a refusal an
    # automatic rollback) -- and the app's carries what came after it.  Both
    # go in one file the output and the ntfy alert can name, the migrate
    # container's first, as it ran first.  Loki holds them too, but the
    # operator holding this script's output should not need to know that.
    #
    # Best effort, and deliberately so: the rollback does not wait on it past
    # the timeout.  A log that cannot be read is logged, and the file keeps
    # the other; when neither can be read the file is removed and
    # FAILED_LOG_PATH left empty.
    FAILED_LOG_PATH="${DUMP_PATH%.dump}.failed-container.log"
    local saved=0 container
    : >"$FAILED_LOG_PATH" || {
        FAILED_LOG_PATH=""
        log "WARN: could not write the failed containers' logs beside the dump;"
        log "      they are in Loki (Grafana) only."
        return 0
    }
    for container in "$MIGRATE_CONTAINER" "$CONTAINER_NAME"; do
        # shellcheck disable=SC2310 ## best effort; its status is the branch.
        if append_container_log "$container"; then
            saved=$((saved + 1))
        else
            log "WARN: could not save ${container}'s log before the container"
            log "      is recreated; it is in Loki (Grafana) only."
        fi
    done
    if [ "$saved" -eq 0 ]; then
        rm -f "$FAILED_LOG_PATH"
        FAILED_LOG_PATH=""
        return 0
    fi
    log "failed containers' logs saved: ${FAILED_LOG_PATH}"
}

append_container_log() {
    # Append one container's log to FAILED_LOG_PATH under a header naming the
    # image it ran: the release's `compose up` may have failed before
    # recreating a container, and then its log is the PREVIOUS image's, which
    # the header makes visible.  Bounded, so a hung daemon cannot hold the
    # rollback.  A log that cannot be read leaves only its header and a line
    # saying so, and returns 1.
    local container="$1" image status=0
    image=$(docker inspect --format '{{.Config.Image}}' "$container" 2>/dev/null || true)
    {
        printf '# docker logs %s (image: %s)\n' "$container" "${image:-unknown}"
        timeout 30 "$DOCKER" logs "$container" 2>&1 || status=$?
        if [ "$status" -ne 0 ]; then
            printf '# docker logs %s exited %s: no log saved\n' "$container" "$status"
        fi
    } >>"$FAILED_LOG_PATH" || return 1
    [ "$status" -eq 0 ]
}

app_health() {
    # Echo what docker reports of the app's health: healthy, unhealthy, which
    # a stopped container is too, or starting; none for a container with no
    # health check or one created and never started, as a deploy that failed
    # in the migrate service leaves it (measured 2026-12-22, docker 29.10);
    # and missing for no container.
    docker inspect "$CONTAINER_NAME" \
        --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
        2>/dev/null || echo missing
}

wait_healthy() {
    local elapsed=0 status
    while [ "$elapsed" -lt "$HEALTH_TIMEOUT_S" ]; do
        # shellcheck disable=SC2311 ## it answers `missing` for a failure.
        status=$(app_health)
        case "$status" in
            healthy)
                log "container healthy after ${elapsed}s."
                return 0
                ;;
            unhealthy)
                log "container reported unhealthy after ${elapsed}s."
                return 1
                ;;
            starting) : ;;
            *) log "health status: $status" ;;
        esac
        sleep "$HEALTH_INTERVAL_S"
        elapsed=$((elapsed + HEALTH_INTERVAL_S))
    done
    log "timed out waiting for healthy after ${HEALTH_TIMEOUT_S}s."
    return 1
}

compose_up() {
    # Start what the pin names, fetching nothing: every image it starts is held
    # before the pin is written (`hold_stack_images`), and to stop an `up` that
    # waited on a registry would be to fail the release.
    stack_compose up -d --pull never "$COMPOSE_SERVICE"
}

runs_release() {
    # runs_release <reference>: 0 when the migrate container and the app's
    # both run the image the reference names, asked after each `up`
    # (step#5223): a release is what the containers run, not what the pin
    # says, and the signature check and the record were of the reference.  A
    # compose file whose app or migrate service reads its image from anywhere
    # but the pin would start another image under a pin that names this one.
    # Each is told apart by image ID, as `stop_failed_container` tells the
    # app apart; measured on production's daemon 2026-12-21, each container's
    # `.Image` is the `.Id` its pin's reference inspects to.  The migrate
    # container has exited by the time `up` returns, and keeps its image.
    runs_image "$1" "$MIGRATE_CONTAINER" "$CONTAINER_NAME"
}

runs_healthy() {
    # runs_healthy <reference>: 0 when production runs the version now: the
    # app's container runs the image the reference names, and docker reports
    # it healthy.  Asked of what is found running, before a run starts
    # anything, and logs what it found instead.  Of the app alone, since the
    # migrate container has exited by then and may have been removed since.
    local health
    # shellcheck disable=SC2310 ## a predicate; failure is the branch.
    runs_image "$1" "$CONTAINER_NAME" || return 1
    # shellcheck disable=SC2311 ## as in wait_healthy.
    health=$(app_health)
    if [ "$health" != healthy ]; then
        log "${CONTAINER_NAME} holds ${1},"
        log "  and its health is '${health}'."
        return 1
    fi
}

runs_image() {
    # runs_image <reference> <container>...: 0 when each container runs the
    # image the reference names.  An ID that cannot be read compares with
    # nothing, so it is a mismatch.
    local reference="$1" wanted running container
    shift
    if ! wanted=$(docker image inspect --format '{{.Id}}' "$reference") || [ -z "$wanted" ]; then
        log "could not read the image ID of ${reference}, so what the containers run"
        log "  cannot be compared with it."
        return 1
    fi
    for container in "$@"; do
        running=$(docker inspect --format '{{.Image}}' "$container" 2>/dev/null || true)
        if [ "$running" != "$wanted" ]; then
            log "${container} runs the image ${running:-(none: no container)},"
            log "  not ${reference}, whose image is ${wanted}."
            return 1
        fi
    done
}
