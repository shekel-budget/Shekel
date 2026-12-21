#!/usr/bin/env bash
# _shekel_deploy_lib.sh -- the functions deploy/shekel-deploy.sh runs.
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, through `readlink -f` of
# itself, as it loads scripts/_container_lib.sh (ruling R-BAL254), and refuses
# to start without it.  It holds the helpers the script's run calls, moved
# whole from the script so neither file passes the 1,000-line rule
# (ruling#3544); the script keeps its header, its settings, its arguments with
# `usage`, the run's order, and the functions it runs before this file is
# loaded or beside what each serves: `_cannot_load`, `_untrusted`, `trusted`
# and `trusted_tree`, which check this file before it is loaded; `docker`,
# beside the path it runs; and `sweep_part_file`, with the `trap ... EXIT` that
# runs it.  The functions read the settings and the run's state from the
# script's globals, so they mean nothing sourced anywhere else.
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
    # In-place rewrite preserving file perms (.env is mode 600 josh:josh).
    # Handed a reference that has passed REFERENCE_SHAPE, so it holds no `|`,
    # `&` or backslash: sed's replacement puts it in place verbatim.
    local new="$1"
    local tmp
    tmp=$(mktemp "${ENV_FILE}.XXXXXX")
    trap 'rm -f "$tmp"' RETURN
    sed "s|^SHEKEL_IMAGE=.*|SHEKEL_IMAGE=${new}|" "$ENV_FILE" >"$tmp"
    if ! grep -qxF "SHEKEL_IMAGE=${new}" "$tmp"; then
        rm -f "$tmp"
        die "failed to rewrite SHEKEL_IMAGE in $ENV_FILE (line missing?)"
    fi
    chmod --reference="$ENV_FILE" "$tmp"
    mv "$tmp" "$ENV_FILE"
    trap - RETURN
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

check_signature() {
    # check_signature <reference>: return when cosign finds, on the image the
    # reference names, a signature by COSIGN_IDENTITY, the image-build
    # workflow of REPOSITORY on main (deploy/shekel-deploy.sh's Settings
    # block); refuse otherwise, before anything is written.  A deploy's every
    # new target is checked, and no argument skips it (the script's header).
    local reference="$1" cosign_said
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
    log "cosign verify ${reference},"
    log "  signed by ${COSIGN_IDENTITY} ..."
    # Its stdout, the verified payload, is dropped and its stderr kept: on a
    # refusal it names the identity the signature does carry.  After a move
    # the release's dry run is that identity's first read (ruling#4384 point 6),
    # and a bare "FAILED" would leave the operator to run cosign again by hand.
    if ! cosign_said=$("$COSIGN" verify \
        --certificate-identity "$COSIGN_IDENTITY" \
        --certificate-oidc-issuer "$COSIGN_OIDC_ISSUER" \
        "$reference" 2>&1 >/dev/null); then
        die "cosign verify FAILED for ${reference}. Aborting.
   cosign said:
${cosign_said}"
    fi
    log "cosign verify OK."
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
    # Handed the pin's or the target's own reference.  docker runs the copy
    # the daemon holds when it holds one, so the CURRENT image is listed from
    # this machine even where its address serves it no longer, as after a move.
    local ref="$1"
    docker run --rm --entrypoint /bin/sh "$ref" -c \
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
        die "the TARGET image cannot resolve the revision this database is
   stamped at, so its deploy would die at step 3, in the migrate service,
   exactly as the previous image does in finding F-8.  This is what deploying
   an image OLDER than the database looks like.  A genuine downgrade means
   restoring a dump taken at or before that revision FIRST, then deploying
   this target."
    fi
}

# shellcheck disable=SC2034 ## OLD_RUNS_HERE is read by
# deploy/shekel-deploy.sh, where it is declared.
preflight_layout() {
    # Whether the compose files in place, the target and the previous image
    # belong together.  Refuses, with nothing changed, files that hold no
    # migrate service and a target those files cannot run, and establishes
    # OLD_RUNS_HERE.  The files are asked first: what is said of either image
    # below is said of their migrate service.
    local old="$1" new="$2" services

    # The image and the compose files reach this host separately (card
    # step#2166): the files of a release by its host steps, the image by this
    # script.  Files from before the migrate service have nothing that runs the
    # target's deploy, and hand its web container the superuser's password,
    # which its entrypoint refuses, so its `up` would replace the app serving
    # now with one that never starts.  `config` renders the files as `up`
    # would and starts nothing; its own error, on stderr, reaches the terminal.
    if ! services=$(cd "$SHEKEL_DIR" && docker compose config --services); then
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
    # takes any image this machine holds, one built before card step#2166 among
    # them: its migrate container could not start, so its `up` would fail once
    # the app serving now had been replaced.
    # shellcheck disable=SC2310 ## boolean predicate; see image_listing_or_die.
    if ! image_runs_this_layout "$new" "TARGET"; then
        die "the TARGET image cannot run under the compose files in place: their
   migrate service runs ${MIGRATE_ENTRYPOINT}, which it does
   not hold, so its deploy could not start and no app would come up.  An image
   built before card step#2166 is this case, and going back to one takes the
   compose files it ran under as well as its reference; this script changes the
   pin alone.  Nothing has been changed."
    fi

    # Whether a re-pin of the previous image could bring anything up under
    # the compose files in place: asked here, before anything is written, so
    # the dry-run reports it and a failure is never met by a doomed re-pin.
    # shellcheck disable=SC2310 ## boolean predicate; see image_listing_or_die.
    if image_runs_this_layout "$old" "CURRENT"; then
        OLD_RUNS_HERE=true
    else
        OLD_RUNS_HERE=false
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
        log "${CONTAINER_NAME} runs ${old_short}, the release before; left running."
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

    mkdir -p "$BACKUP_DIR" || die "cannot create backup directory $BACKUP_DIR."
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
    # image it ran: on the compose path `compose up` may have failed before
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

# shellcheck disable=SC2154 ## old_ref, old_short and new_short are the
# run's, set by deploy/shekel-deploy.sh before any failure path can call this.
refuse_to_repin() {
    # The F-8 failure path: re-pinning the previous image is not known to
    # recover, so the pin stays at the target and the ways out are named.
    # `repin_is_safe` leaves one of three states, and each gets only the
    # claims it can support (finding BAL-535):
    #
    #   * STAMPED_REVISIONS holds a stamp the previous image cannot resolve and
    #     the NEW image can: the new image's step 3 COMMITTED, and the deploy
    #     failed later (its step 4, the first user's seed, or the health
    #     check).  Starting it again restores nothing and loses nothing, which
    #     is the recovery when the failure was transient: a release that was
    #     only slower than the health check allowed (the container's own
    #     healthcheck turning unhealthy, or HEALTH_TIMEOUT_S running out)
    #     reaches here too, stopped by `stop_failed_container` as it came up.
    #     Going back to the previous image means restoring the dump.
    #   * STAMPED_REVISIONS holds a stamp NEITHER image can resolve: the new
    #     image's step 3 cannot have written it, so something other than this
    #     deploy moved it, and only the dump is named.
    #   * STAMPED_REVISIONS is EMPTY: the re-read failed, so whether step 3
    #     committed is unknown and nothing about it is claimed.  Once the
    #     database answers, the rollback goes through this script's
    #     --rollback, with the previous pin's full reference, whose pre-flight
    #     asks the stamp question again before writing anything.
    #
    # The failed containers' logs are saved first, as on the re-pin paths: the
    # restore below ends in a `compose up` that recreates both containers, and
    # `docker logs` then shows the previous image.
    #
    # The restore is scripts/restore.sh of this script's own checkout, which
    # restores a pre-deploy dump in one transaction that first drops the app's
    # schemas (ruling#3675): `pg_restore --clean` drops only what the
    # dump holds, so a table the failed release's migration added made it
    # refuse (finding#3674).  Its sequence opens with two instructions,
    # in an order that is not cosmetic.  STOP the app first: a live app
    # writes, and restore.sh stops the app only after its safety dump, so a
    # write between the two would be in neither that dump nor the restored
    # database.  Then put the PIN back: restore.sh ends by starting the app
    # with a `compose up`, which runs the image .env pins, and the failed
    # release's image must never start on the restored database; that `up`
    # runs the previous image's deploy against it before it starts the app.
    # The app restarting runs no deploy (only an `up` runs the migrate
    # service, which is `restart: "no"`).  `stop_failed_container` has
    # usually stopped the app already, but not on every path here -- a daemon
    # that could not be asked leaves both the container and the stamp unread,
    # and a stop that failed only warned (ruling#3539) -- so the
    # instruction stays first and unconditional.
    local why="$1"
    local restore_script="${_self%/*/*}/scripts/restore.sh"
    save_failed_container_log
    local failed_log="${FAILED_LOG_PATH:-not saved; docker logs ${MIGRATE_CONTAINER} and ${CONTAINER_NAME}, or Loki}"
    log ""
    log "REFUSING to roll back."
    log "  ${why}"
    log ""
    if [ -z "$STAMPED_REVISIONS" ]; then
        log "  The stamp could not be re-read after the failure, so whether"
        log "  ${new_short}'s step 3, in the migrate service, committed its"
        log "  migrations is UNKNOWN, and re-pinning ${old_short} blind could make a"
        log "  second dead container.  The pin is left at ${new_short}."
        log ""
        log "  Failed containers' logs: ${failed_log}"
        log ""
        log "  Once the database answers, roll back through this script, whose"
        log "  pre-flight reads the stamp and refuses up front, naming the"
        log "  restore, if ${old_short} cannot resolve it:"
        log "    docker exec ${DB_CONTAINER} psql -U ${DB_USER} -d ${DB_NAME} \\"
        log "        -tAc 'SELECT version_num FROM public.alembic_version'"
        log "    $0 --rollback ${old_ref}"
        log ""
        log "  Pre-deploy dump:"
        log "    ${DUMP_PATH}"
        ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
            "${new_short} did not come up and the stamp could not be re-read, so whether its migrations committed is unknown. Pin left at ${new_short}. Once the database answers, run: shekel-deploy --rollback ${old_ref}. Dump: ${DUMP_PATH}. Failed containers' logs: ${failed_log}"
        exit 1
    fi
    local stamped_line restart_hint=""
    stamped_line=$(printf '%s' "$STAMPED_REVISIONS" | tr '\n' ' ')
    log "  Database is now stamped at: ${stamped_line}"
    log "  ${old_short} has no migration script for that revision, so its deploy"
    log "  would die at step 3, in the migrate service."
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if image_resolves_revisions "$NEW_MIGRATIONS" "$STAMPED_REVISIONS"; then
        log "  ${new_short}'s step 3 COMMITTED its migrations, and the deploy then"
        log "  failed later (its step 4, the first user's seed, or the health check)."
        log "  The pin is left at ${new_short}."
        if [ -n "$ADDED_REVISIONS" ]; then
            log "  Migrations this release added:"
            printf '%s\n' "$ADDED_REVISIONS" | sed 's/^/    /'
        fi
        log ""
        log "  Read the failed containers' logs first -- the migrate container's"
        log "  says which deploy step failed:"
        log "    ${failed_log}"
        log ""
        log "  If the log shows a failure a restart can clear -- the release was"
        log "  only slower than the health check allowed, or a transient error --"
        log "  start ${new_short} again.  It resolves this stamp, so nothing is"
        log "  restored and nothing written since the dump is lost:"
        log "    cd ${SHEKEL_DIR} && docker compose up -d ${COMPOSE_SERVICE}"
        log ""
        log "  Otherwise, going back to ${old_short} means restoring the dump."
        restart_hint=" If the log shows a transient failure, start it again (nothing lost): cd ${SHEKEL_DIR} && docker compose up -d ${COMPOSE_SERVICE}. Otherwise restore."
    else
        log "  ${new_short} cannot resolve that revision either, so its step 3"
        log "  did not write it: something other than this deploy moved the"
        log "  stamp.  The pin is left at ${new_short}; restoring the dump is the"
        log "  way back.  The failed containers' logs: ${failed_log}"
    fi
    log ""
    log "  Pre-deploy dump:"
    log "    ${DUMP_PATH}"
    log ""
    log "  DATA LOSS WARNING: restoring that dump discards everything written"
    log "  since it was taken, a few minutes ago.  In a budgeting app that is"
    log "  real entries.  The restore keeps the CURRENT state first, as a safety"
    log "  dump beside the dump, and names it, so the window stays recoverable."
    log ""
    log "  To restore and return to ${old_short}, in this order:"
    log "    cd ${SHEKEL_DIR}"
    log "    docker compose stop ${COMPOSE_SERVICE}   # FIRST: a live app writes during the restore"
    log "    sed -i 's|^SHEKEL_IMAGE=.*|SHEKEL_IMAGE=${old_ref}|' ${ENV_FILE}"
    log "    BACKUP_LOCAL_DIR='${BACKUP_DIR}' DB_CONTAINER=${DB_CONTAINER} \\"
    log "        APP_CONTAINER=${CONTAINER_NAME} PGUSER=${DB_USER} PGDATABASE=${DB_NAME} \\"
    log "        ${restore_script} '${DUMP_PATH}'"
    log ""
    log "  The pin goes back BEFORE the restore: the restore ends by starting the"
    log "  app with docker compose, which runs the image .env pins, and"
    log "  ${new_short} must never start on the restored database.  The restore"
    log "  drops the app's schemas and restores the dump into them in ONE"
    log "  transaction, so a table the failed migration made goes with them and"
    log "  a restore that fails part way changes nothing.  It then hands every"
    log "  object to the owner login and starts ${old_short}, its deploy first."

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${new_short} did not come up and ${old_short} cannot resolve the schema the database is now at (${stamped_line}), so re-pinning cannot work. Pin left at ${new_short}. Read the failed containers' logs (${failed_log}) first.${restart_hint} Before any restore, run: docker compose stop ${COMPOSE_SERVICE} (a live app writes during the restore), then put the pin back, then run the restore the output names. Dump: ${DUMP_PATH}"
    exit 1
}

refuse_layout() {
    # The pre-flight found that the previous image cannot run under the
    # compose files in place (`image_runs_this_layout`): their migrate service
    # runs an entrypoint it does not hold, so a re-pin would fail its `up` and
    # leave nothing serving.  The first release of card step#2166 is this
    # case.  So the pin stays at the target, and the way back is named: the
    # compose files the previous image ran under as well as its reference, and
    # this script does not hold those files.  The stamp is re-read as on every
    # failure path, for the one more thing the way back turns on: whether the
    # previous image resolves it, or the dump must be restored first.
    local why="$1" resolved=false stamped_line
    # shellcheck disable=SC2310 ## the answer selects the text; both continue.
    if repin_is_safe; then
        resolved=true
    fi
    stamped_line=$(printf '%s' "$STAMPED_REVISIONS" | tr '\n' ' ')
    save_failed_container_log
    local failed_log="${FAILED_LOG_PATH:-not saved; docker logs ${MIGRATE_CONTAINER} and ${CONTAINER_NAME}, or Loki}"
    log ""
    log "REFUSING to roll back."
    log "  ${why}"
    log ""
    log "  ${old_short} cannot run under the compose files in place: their migrate"
    log "  service runs ${MIGRATE_ENTRYPOINT}, which ${old_short} does not hold,"
    log "  so re-pinning it would bring nothing up.  The pin is left at ${new_short}."
    log ""
    log "  Failed containers' logs: ${failed_log}"
    log ""
    log "  Going back to ${old_short} takes the compose files it ran under as well"
    log "  as its reference, and this script changes the pin alone:"
    log "    ${old_ref}"
    if $resolved; then
        log "  The database is stamped at ${stamped_line}, which ${old_short}"
        log "  resolves, so it needs no restore."
    elif [ -z "$STAMPED_REVISIONS" ]; then
        log "  The stamp could not be re-read, so whether ${old_short} resolves it is"
        log "  UNKNOWN: read it before going back, and restore the dump first if"
        log "  ${old_short} has no migration script for it."
    else
        log "  The database is stamped at ${stamped_line}, which ${old_short} has no"
        log "  migration script for, so the dump must be restored before it starts."
    fi
    log ""
    log "  Pre-deploy dump:"
    log "    ${DUMP_PATH}"

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${new_short} did not come up, and ${old_short} cannot run under the compose files in place (no ${MIGRATE_ENTRYPOINT}), so re-pinning cannot work. Pin left at ${new_short}. Going back takes ${old_short}'s compose files as well as its reference (${old_ref}). Failed containers' logs: ${failed_log}. Dump: ${DUMP_PATH}"
    exit 1
}

# shellcheck disable=SC2154 ## old_ref, old_short and new_short are the
# run's, set by deploy/shekel-deploy.sh before any failure path can call this.
refuse_unstoppable() {
    # Ruling R-BAL119's refusal: the migrate container, still running the
    # deploy, could not be stopped, so its step 3 may still commit a
    # migration and no stamp read is final yet.  Re-pinning on such a read can
    # produce the F-8 pair of dead containers, so the pin stays and the
    # operator re-runs the decision once the container is down -- through this
    # script's --rollback, with the previous pin's full reference, whose
    # pre-flight is the one place that question is asked before anything is
    # written, and refuses up front if the previous image cannot resolve the
    # stamp, naming the restore, or cannot run under the compose files in
    # place, naming those.  The app container never reaches here: it cannot
    # move the stamp, so a stop of it that fails is a warning
    # (ruling#3539, `stop_failed_container`).
    local why="$1"
    log ""
    log "REFUSING to roll back."
    log "  ${why}"
    log ""
    log "  ${MIGRATE_CONTAINER} could not be stopped, and it may be running"
    log "  ${new_short}'s deploy, whose step 3 may still commit a migration:"
    log "  the stamp cannot be read as final.  The pin is left at ${new_short}."
    log ""
    log "  Stop it, then roll back through this script, whose pre-flight"
    log "  re-reads the stamp and refuses up front if ${old_short} cannot"
    log "  resolve it or cannot run under the compose files in place:"
    log "    docker stop ${MIGRATE_CONTAINER}"
    log "    $0 --rollback ${old_ref}"
    log ""
    log "  Pre-deploy dump:"
    log "    ${DUMP_PATH}"

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${new_short} did not come up and its deploy (${MIGRATE_CONTAINER}) could not be stopped, so the stamp read would not be final. Pin left at ${new_short}. Stop ${MIGRATE_CONTAINER}, then run: shekel-deploy --rollback ${old_ref}. Dump: ${DUMP_PATH}"
    exit 1
}

# shellcheck disable=SC2154 ## old_ref, old_short and new_short are the
# run's, set by deploy/shekel-deploy.sh before any failure path can call this.
refuse_unrecorded() {
    # The previous pin is not in the record of checked versions
    # (`may_return_to`), so the deploy does not return to it by itself: the
    # automatic rollback's target is always a version the record holds
    # (step#5223).  The emergency command leaves such a pin, and so does a
    # deploy that failed and was not rolled back.  So the pin stays at the
    # target, whose failed app `stop_failed_container` has stopped, and the
    # way back is named: the emergency command's --rollback, whose pre-flight
    # reads the stamp and asks the layout again before it writes anything.
    # The failed containers' logs are saved first, as on the other refusals,
    # since that rollback recreates both containers.
    local why="$1"
    save_failed_container_log
    local failed_log="${FAILED_LOG_PATH:-not saved; docker logs ${MIGRATE_CONTAINER} and ${CONTAINER_NAME}, or Loki}"
    log ""
    log "REFUSING to roll back."
    log "  ${why}"
    log ""
    log "  ${old_short} is not in the record of versions that passed the signature"
    log "  check here and then ran healthy (${CHECKED_VERSIONS}), so this deploy"
    log "  does not return to it.  The pin is left at ${new_short}."
    log ""
    log "  Failed containers' logs: ${failed_log}"
    log ""
    log "  To return to it unchecked, the emergency command, whose pre-flight"
    log "  reads the stamp and refuses up front if ${old_short} cannot resolve it:"
    log "    ${_self%/*}/${EMERGENCY_ENTRY} --rollback ${old_ref}"
    log ""
    log "  Pre-deploy dump:"
    log "    ${DUMP_PATH}"

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${why} ${old_short} is not in the record of checked versions, so it is not re-pinned. Pin left at ${new_short}. To return to it unchecked, run: shekel-deploy-unchecked --rollback ${old_ref}. Failed containers' logs: ${failed_log}. Dump: ${DUMP_PATH}"
    exit 1
}

wait_healthy() {
    local elapsed=0 status
    while [ "$elapsed" -lt "$HEALTH_TIMEOUT_S" ]; do
        status=$(docker inspect "$CONTAINER_NAME" \
            --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
            2>/dev/null || echo missing)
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
    (cd "$SHEKEL_DIR" && docker compose up -d "$COMPOSE_SERVICE")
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
    # An ID that cannot be read compares with nothing, so it is a mismatch.
    local reference="$1" wanted running container
    if ! wanted=$(docker image inspect --format '{{.Id}}' "$reference") || [ -z "$wanted" ]; then
        log "could not read the image ID of ${reference}, so what the containers run"
        log "  cannot be compared with it."
        return 1
    fi
    for container in "$MIGRATE_CONTAINER" "$CONTAINER_NAME"; do
        running=$(docker inspect --format '{{.Image}}' "$container" 2>/dev/null || true)
        if [ "$running" != "$wanted" ]; then
            log "${container} runs the image ${running:-(none: no container)},"
            log "  not ${reference}, whose image is ${wanted}."
            return 1
        fi
    done
}
