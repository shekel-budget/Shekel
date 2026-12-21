#!/usr/bin/env bash
# _shekel_deploy_refusals.sh -- the refusals deploy/shekel-deploy.sh ends a
# failed deploy with, when it will not re-pin the previous image.
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, as it loads
# _shekel_deploy_lib.sh, and refuses to start without it.  Each function here
# is one way a failure is met without the automatic rollback: it names why,
# what the pin was left at, and the way back, alerts, and exits 1.  Moved whole
# from _shekel_deploy_lib.sh so no file of the deploy passes the 1,000-line
# rule (ruling#3544).  They read the settings and the run's state from the
# script's globals, and call the library's helpers, so they mean nothing
# sourced anywhere else.
# shellcheck shell=bash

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
