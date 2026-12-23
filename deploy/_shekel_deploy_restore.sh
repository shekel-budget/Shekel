#!/usr/bin/env bash
# _shekel_deploy_restore.sh -- the restore's run: deploy/shekel-deploy.sh
# started by its third entry, deploy/shekel-restore.sh, production's restore
# after a failed release (ruling#5486), or by its fourth,
# deploy/shekel-restore-unchecked.sh, the same asking no record.
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, as it loads
# _shekel_deploy_lib.sh, and refuses to start without it.  It holds what the
# restore alone runs: `run_restore` and the helpers only it calls, kept out of
# the script so no file of the deploy passes the 1,000-line rule
# (ruling#3544).  The script's header says what the restore does.  The
# functions read the settings, the arguments and the pin from the script's
# globals, and call the library's helpers, so they mean nothing sourced
# anywhere else.
#
# Why one command (ruling#5486).  A release whose deploy committed its
# migrations and then failed leaves a database the previous version cannot
# run, and the deploy then refuses to re-pin it (`refuse_to_repin`).  The way
# back is three acts, in an order that is not cosmetic.  Stop the app first: a
# live app writes, and scripts/restore.sh stops it only after its safety dump,
# so a write between the two would be in neither that dump nor the restored
# database.  Then put the pin back on the previous version: restore.sh ends by
# starting the image the pin names, and the failed release must never start
# on the restored database.  Then restore the dump.  Production's files are
# root's, so each act needs root, and three typed commands let a typo start
# the wrong version on the restored database with nothing checked.  So the
# restore is the deploy by a third name: its version is one root's record
# holds, the pin is written by the deploy's own writer, and the version is
# asked what a rollback's target is asked before anything is changed, and
# checked running healthy after.  The fourth name differs in the record alone:
# the version production ran before the failed release need not be in it.
# shellcheck shell=bash

# shellcheck disable=SC2154 ## restore_dump is the run's argument, set by
# deploy/shekel-deploy.sh's restore_arguments before the run calls this.
check_restore_dump() {
    # Refuse, with nothing changed, a dump the restore does not take, and set
    # restore_dump to the file the one it takes names, its links followed: a
    # dump a deploy took, a .dump file (`take_dump`, which scripts/restore.sh
    # tells from a nightly backup by that name), in BACKUP_DIR itself, root's
    # folder of dumps, which production's package makes and only root writes
    # (ruling#5486, ruling#5487).  A path anywhere else could name a file
    # another account wrote, which root would restore over production's
    # database.  The path is a full one, since the run is in / and its
    # caller's folder never reaches it.  The file is then checked as every
    # file the deploy reads is (`trusted`).
    local given="$restore_dump" folder dump
    if [[ "$given" != /* ]]; then
        die "the restore takes the dump's full path, in ${BACKUP_DIR} (got
   '${given}').  Nothing has been changed."
    fi
    folder=$(readlink -f -- "$BACKUP_DIR")
    if ! dump=$(readlink -e -- "$given") || ! [ -f "$dump" ]; then
        die "${given} is no file.  Nothing has been changed."
    fi
    if [ "${dump%/*}" != "$folder" ]; then
        die "${given} is not in ${BACKUP_DIR}, root's folder of dumps, and the
   restore takes only a dump there (ruling#5486).  Nothing has been changed."
    fi
    if [[ "$dump" != *.dump ]]; then
        die "${given} is not a dump a deploy took, a .dump archive, and the restore
   restores only those.  Nothing has been changed."
    fi
    trusted "$dump"
    restore_dump="$dump"
}

dump_stamped_revisions() {
    # dump_stamped_revisions <dump>: echo the Alembic revision(s) the dump's
    # public.alembic_version holds, one a line: the stamp the database will be
    # at once it is restored, as `db_stamped_revisions` reads the database's
    # as it stands.  The database container's pg_restore (the server's major,
    # as `dump_decodes` reads the dump) writes that table's rows alone out as
    # SQL, whose COPY block holds one revision a line up to its `\.`.  Fails
    # when pg_restore does; echoes nothing for a dump without those rows.
    local sql
    # shellcheck disable=SC2311 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    sql=$(docker exec -i "$DB_CONTAINER" pg_restore --data-only --schema=public \
        --table=alembic_version --file=- <"$1") || return 1
    awk '/^COPY public\.alembic_version / { inside = 1; next }
        inside && $0 == "\\." { exit }
        inside { print }' <<<"$sql"
}

run_restore_script() {
    # run_restore_script <restore>: restore restore_dump with the tree's
    # scripts/restore.sh, returning its status.  It runs with an environment
    # of this run's own and nothing else, as this script runs itself:
    # restore.sh's settings, from this script's (the database's container,
    # login and name, the app's container, and the folder of dumps, where its
    # safety dump goes beside the dump), PATH and HOME.  restore.sh and its
    # libraries run docker by name, so DOCKER's folder is first on that PATH,
    # and `run_restore` has refused a DOCKER named otherwise.  `bash -p`, so
    # no function is taken from the environment.  --skip-confirm, with no
    # stdin: through the launcher a run has no terminal, so restore.sh's
    # prompt would read nothing and cancel, and its caller has typed the
    # command and their password for it (ruling#5486).
    /usr/bin/env -i PATH="${DOCKER%/*}:/usr/bin" HOME=/root \
        BACKUP_LOCAL_DIR="$BACKUP_DIR" DB_CONTAINER="$DB_CONTAINER" \
        APP_CONTAINER="$CONTAINER_NAME" PGUSER="$DB_USER" PGDATABASE="$DB_NAME" \
        /usr/bin/bash -p "$1" --skip-confirm "$restore_dump" </dev/null
}

# shellcheck disable=SC2154 ## restore_ref, old_ref and old_short are the
# run's, set by deploy/shekel-deploy.sh before it calls this.
run_restore() {
    # The restore's run, to its end (this file's header and the script's).
    # It refuses, with nothing changed, a version or a dump it does not take,
    # and a version that could not run on the database the dump holds.  Then
    # it stops the app, writes the version to the pin, restores the dump, and
    # waits for both containers to run the version healthy.  It exits 0 when
    # they do and 1 on every other end, alerting either way once the pin has
    # moved.
    local version="$restore_ref" version_short listing stamped stamped_line
    local restore_script="${_self%/*/*}/scripts/restore.sh"
    local library="${_self%/*/*}/scripts/_backup_lib.sh"
    # shellcheck disable=SC2311 ## one printf | cut on a reference already
    # checked, whose status pipefail gives the assignment.
    version_short=$(short "$version")
    log "current pin: ${old_ref}"
    log "restore to:  ${version}"
    log "the dump:    ${restore_dump}"

    # ── The version ────────────────────────────────────────────────────
    # One the record holds, as --rollback's target is (ruling#5291), unless
    # this is the unchecked restore, which asks no record (`may_return_to`);
    # and one this machine's docker holds: the restore runs the copy held here,
    # pulls nothing and checks no signature.
    # shellcheck disable=SC2310 ## as in may_return_to.
    if ! may_return_to "$version"; then
        die "${version} is not in the record of versions that passed the signature
   check here and then ran healthy (${CHECKED_VERSIONS}), and the restore
   returns only to one of those (ruling#5291).  Nothing has been changed.  The
   unchecked restore returns to it:
     ${UNCHECKED_RESTORE_COMMAND} ${version} '${restore_dump}'"
    fi
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    if ! docker image inspect --format '{{.Id}}' "$version" >/dev/null; then
        die "this machine's docker holds no image ${version}.  The restore runs
   the copy held here and pulls nothing.  Nothing has been changed."
    fi

    # ── The dump, and what restores it ─────────────────────────────────
    check_restore_dump
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! container_running "$DB_CONTAINER"; then
        die "database container '${DB_CONTAINER}' is not running, so the dump cannot
   be read.  Nothing has been changed."
    fi
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! dump_decodes "$DB_CONTAINER" "$restore_dump"; then
        die "${restore_dump} does not decode end to end in ${DB_CONTAINER}'s
   pg_restore, so it is truncated or corrupt.  Nothing has been changed."
    fi
    # The restore and the library it loads, checked as the files the deploy
    # loads are, before they run.  The library loads scripts/_container_lib.sh
    # beside it, which this script loaded and checked first of all.
    trusted "$restore_script"
    [ -r "$restore_script" ] \
        || _cannot_load "$restore_script" "the restore it runs" "scripts/restore.sh at ../scripts/"
    trusted "$library"
    [ -r "$library" ] \
        || _cannot_load "$library" "the library its restore loads" \
            "scripts/_backup_lib.sh at ../scripts/"
    if [ "${DOCKER##*/}" != docker ]; then
        die "SHEKEL_DOCKER, ${DOCKER}, is not named docker.  scripts/restore.sh runs
   docker by name, from the folder it is in, so it would run another program
   than this run does.  Nothing has been changed."
    fi

    # ── The version's pre-flight, of the database the dump holds ───────
    # What a rollback's pre-flight asks its target (`run_deploy`), asked of
    # the stamp the database will be at: the dump's, not the one it is at now,
    # which is the failed release's, the very one this version cannot
    # resolve.  The installed files are a rollback's warning, whose install is
    # named once the majors are known to agree, below.
    check_installed_files "$version" warn
    listing=$(image_listing_or_die "$version" "TARGET")
    # shellcheck disable=SC2310 ## one pg_restore and an awk; failure is the
    # branch.
    if ! stamped=$(dump_stamped_revisions "$restore_dump") || [ -z "$stamped" ]; then
        die "could not read public.alembic_version from ${restore_dump}.  That row
   decides whether ${version_short} can run on the restored database, so the
   restore will not proceed without it.  Nothing has been changed."
    fi
    stamped_line=$(printf '%s' "$stamped" | tr '\n' ' ')
    log "the dump is stamped at: ${stamped_line}"
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! image_resolves_revisions "$listing" "$stamped"; then
        die "${version_short} cannot resolve the revision the dump is stamped at, so its
   deploy would die at step 3, in the migrate service, on the restored
   database, and no app would come up.  Restore the dump with the version
   that ran on it.  Nothing has been changed."
    fi
    preflight_layout "$version"
    # Its start may fetch nothing (scripts/restore.sh), so an image it lacks is
    # fetched or refused here, while the database is still as it was.
    hold_stack_images
    # Nor may it start another PostgreSQL major on this one's files, which its
    # image refuses: scripts/restore.sh asks the same, but only once the app is
    # stopped and the pin written.
    ask_majors
    # shellcheck disable=SC2154 ## the two majors are compare_pg_majors's
    # (scripts/_container_lib.sh).
    if $MOVES_MAJOR; then
        die "the compose files in ${SHEKEL_DIR} pin PostgreSQL ${PINNED_PG_MAJOR}, and ${DB_CONTAINER}
   runs ${RUNNING_PG_MAJOR}, as a deploy whose move to ${PINNED_PG_MAJOR} did not finish leaves them.  A
   restore moves no database, and its start would bring none up.  Install the
   files ${DB_CONTAINER} was started from first (sudo shekel-install <commit>).
   Nothing has been changed."
    fi
    say_install "$RUNNING_PG_MAJOR"

    # ── Stop, pin, restore ─────────────────────────────────────────────
    log "stopping ${CONTAINER_NAME}, so nothing is written between the restore's"
    log "  safety dump and the restore ..."
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER, whose status
    # is the program's own: errexit being off inside it masks nothing.
    if ! docker stop "$CONTAINER_NAME" >/dev/null; then
        die "could not stop ${CONTAINER_NAME} (docker's error is above).  Nothing has
   been changed."
    fi
    log "rewriting SHEKEL_IMAGE in ${ENV_FILE} ..."
    write_env_pin "$version"
    log "restoring ${restore_dump} with ${restore_script} ..."
    # shellcheck disable=SC2310 ## restore.sh, a program of its own, whose
    # status is its own.
    if ! run_restore_script "$restore_script"; then
        ntfy_notify 5 "Shekel restore FAILED" \
            "The restore of ${restore_dump} stopped part way. The pin is at ${version_short}. What the restore printed says where it stopped; once that is put right, the same command again restores the same dump."
        die "the restore of ${restore_dump} did not run to its end: what it printed
   above says where it stopped.  The pin is at ${version_short}.  Once what
   stopped it is put right, this command again restores the same dump and
   returns to the same version."
    fi

    # ── The check ──────────────────────────────────────────────────────
    # As after a rollback: both containers run the version, and the app
    # reports healthy.
    log "waiting for ${CONTAINER_NAME} to report healthy (timeout ${HEALTH_TIMEOUT_S}s) ..."
    # shellcheck disable=SC2310 ## boolean predicates, failure is the branch.
    if runs_release "$version" && wait_healthy; then
        log "restore OK: ${restore_dump} restored, ${old_short} -> ${version_short}"
        local title="Shekel restored"
        $checked || title="Shekel restored UNCHECKED"
        ntfy_notify 4 "$title" \
            "${restore_dump##*/} restored, and ${version_short} runs healthy (was ${old_short})."
        exit 0
    fi
    ntfy_notify 5 "Shekel restore FAILED, app UNHEALTHY" \
        "${restore_dump##*/} was restored, but ${version_short} does not run healthy. The app needs manual attention."
    die "${restore_dump} was restored, but ${CONTAINER_NAME} does not run
   ${version_short} healthy; the app needs manual attention:
     docker logs ${MIGRATE_CONTAINER}
     docker logs ${CONTAINER_NAME}"
}
