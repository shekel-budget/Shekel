#!/usr/bin/env bash
# _shekel_deploy_refusals.sh -- the refusals deploy/shekel-deploy.sh ends a
# failed deploy with, when it will not re-pin the previous image.
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, as it loads
# _shekel_deploy_lib.sh, and refuses to start without it.  Each function here
# is one way a failure is met without the automatic rollback: it names why,
# what the pin was left at, and the way back, alerts, and returns to
# `meet_failure` (_shekel_deploy_run.sh), the one caller of each.  Its output
# and its alert both give the way back as the command typed in production,
# but for `refuse_layout`'s, which no one command makes: it names what going
# back takes.  Moved whole from _shekel_deploy_lib.sh so no file of the deploy
# passes the 1,000-line rule (ruling#3544).  They read the settings and the
# run's state from the script's globals, and call the library's helpers, so
# they mean nothing sourced anywhere else.
# shellcheck shell=bash

# shellcheck disable=SC2154 ## OLD_RAN_HEALTHY and old_short are the run's,
# set by deploy/shekel-deploy.sh before any failure path can call this.
say_previous_was_down() {
    # Say, when production did not run the previous version healthy as this
    # run found it, that a way back to it may bring nothing up, and where the
    # one before it is: a release that failed and was not rolled back stays at
    # the pin, so the release after it, failing too, names that one as the
    # version to return to.  Its own run printed the way back past it, to the
    # version before and the dump taken then, which this run does not hold
    # (step#6035).  Sets PREVIOUS_WAS_DOWN to the same for the alert, or to
    # nothing.
    PREVIOUS_WAS_DOWN=""
    if $OLD_RAN_HEALTHY; then
        return 0
    fi
    log "  ${old_short} was NOT running healthy when this run started, so going back"
    log "  to it may bring nothing up.  If it is itself a release that failed, the"
    log "  way back is the one its own run printed, to the version before it:"
    log "    journalctl -u shekel-deploy"
    log ""
    PREVIOUS_WAS_DOWN=" ${old_short} was NOT running healthy when this run started: if it is itself a release that failed, use the way back its own run printed instead (journalctl -u shekel-deploy)."
}

open_refusal() {
    # open_refusal <why>: what every refusal here says first.
    log ""
    log "REFUSING to roll back."
    log "  ${1}"
    log ""
    if $MOVES_MAJOR; then
        say_files_stay
        log ""
    fi
    say_previous_was_down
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
    #     healthcheck turning unhealthy, or HEALTH_TIMEOUT_S running out), or
    #     whose run was stopped, reaches here too, stopped by
    #     `stop_failed_container` as it came up.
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
    # Each command named is the one that takes the previous version
    # (`return_commands`): the emergency command's rollback, or the unchecked
    # restore, when the record does not hold it.
    #
    # The failed containers' logs are saved first, as on the re-pin paths: the
    # restore below ends in a `compose up` that recreates both containers, and
    # `docker logs` then shows the previous image.
    #
    # The restore is one command, the deploy by a third name (ruling#5486,
    # deploy/_shekel_deploy_restore.sh).  It asks the previous image whether it can run on the
    # database the dump holds, then stops the app, puts the pin back on it and
    # restores the dump with scripts/restore.sh, in that order, whose reasons
    # its file gives.  restore.sh restores a pre-deploy dump in one
    # transaction that first drops the app's schemas (ruling#3675):
    # `pg_restore --clean` drops only what the dump holds, so a table the
    # failed release's migration added made it refuse (finding#3674).  The
    # stop is the restore's own, unconditional: `stop_failed_container` has
    # usually stopped the app already, but not on every path here -- a daemon
    # that could not be asked leaves both the container and the stamp unread,
    # and a stop that failed only warned (ruling#3539).
    local why="$1"
    save_failed_container_log
    local failed_log="${FAILED_LOG_PATH:-not saved; docker logs ${MIGRATE_CONTAINER} and ${CONTAINER_NAME}, or Loki}"
    open_refusal "$why"
    local way_back
    if [ -z "$STAMPED_REVISIONS" ]; then
        way_back="${ROLLBACK_COMMAND} --rollback ${old_ref}"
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
        log "    ${way_back}"
        log ""
        log "  Pre-deploy dump:"
        log "    ${DUMP_PATH}"
        ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
            "${why} The stamp could not be re-read, so whether the release's migrations committed is unknown. Pin left at ${new_short}. Once the database answers, run: ${way_back}.${PREVIOUS_WAS_DOWN} Dump: ${DUMP_PATH}. Failed containers' logs: ${failed_log}"
        return 0
    fi
    way_back="${RESTORE_COMMAND} ${old_ref} '${DUMP_PATH}'"
    local restart="cd ${SHEKEL_DIR} && sudo docker compose up -d ${COMPOSE_SERVICE}"
    local stamped_line restart_hint=""
    stamped_line=$(printf '%s' "$STAMPED_REVISIONS" | tr '\n' ' ')
    log "  Database is now stamped at: ${stamped_line}"
    log "  ${old_short} has no migration script for that revision, so its deploy"
    log "  would die at step 3, in the migrate service."
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if image_resolves_revisions "$NEW_MIGRATIONS" "$STAMPED_REVISIONS"; then
        log "  ${new_short}'s step 3 COMMITTED its migrations, and what came after it"
        log "  failed or was stopped (its step 4, the first user's seed, or the health"
        log "  check)."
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
        log "  If this run was only stopped, or the log shows a failure a restart can"
        log "  clear -- the release was slower than the health check allowed, or a"
        log "  transient error -- start ${new_short} again.  It resolves this stamp, so"
        log "  nothing is restored and nothing written since the dump is lost:"
        log "    ${restart}"
        log ""
        log "  Otherwise, going back to ${old_short} means restoring the dump."
        restart_hint=" If this run was only stopped, or the log shows a transient failure, start it again (nothing lost): ${restart}. Otherwise restore."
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
    log "  To restore it and return to ${old_short}, the restore, one command:"
    log "    ${way_back}"
    log ""
    log "  It stops the app first, so nothing is written during the restore, then"
    log "  puts the pin back on ${old_short}, so ${new_short} never starts on the"
    log "  restored database.  It drops the app's schemas and restores the dump"
    log "  into them in ONE transaction, so a table the failed migration made goes"
    log "  with them and a restore that fails part way changes nothing.  It then"
    log "  hands every object to the owner login, starts ${old_short}, its deploy"
    log "  first, and waits for it to run healthy."

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${why} ${old_short} cannot resolve the schema the database is now at (${stamped_line}), so re-pinning cannot work. Pin left at ${new_short}. Read the failed containers' logs (${failed_log}) first.${restart_hint} To restore and return to ${old_short}, run: ${way_back}.${PREVIOUS_WAS_DOWN}"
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
    open_refusal "$why"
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
        "${why} ${old_short} cannot run under the compose files in place (no ${MIGRATE_ENTRYPOINT}), so re-pinning cannot work. Pin left at ${new_short}. Going back takes ${old_short}'s compose files as well as its reference (${old_ref}).${PREVIOUS_WAS_DOWN} Failed containers' logs: ${failed_log}. Dump: ${DUMP_PATH}"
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
    local why="$1" way_back="${ROLLBACK_COMMAND} --rollback ${old_ref}"
    open_refusal "$why"
    log "  ${MIGRATE_CONTAINER} could not be stopped, and it may be running"
    log "  ${new_short}'s deploy, whose step 3 may still commit a migration:"
    log "  the stamp cannot be read as final.  The pin is left at ${new_short}."
    log ""
    log "  Stop it, then roll back through this script, whose pre-flight"
    log "  re-reads the stamp and refuses up front if ${old_short} cannot"
    log "  resolve it or cannot run under the compose files in place:"
    log "    docker stop ${MIGRATE_CONTAINER}"
    log "    ${way_back}"
    log ""
    log "  Pre-deploy dump:"
    log "    ${DUMP_PATH}"

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${why} The release's deploy (${MIGRATE_CONTAINER}) could not be stopped, so the stamp read would not be final. Pin left at ${new_short}. Stop ${MIGRATE_CONTAINER}, then run: ${way_back}.${PREVIOUS_WAS_DOWN} Dump: ${DUMP_PATH}"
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
    # Reached only once `repin_is_safe` has said the version resolves the
    # stamp: one that does not is `refuse_to_repin`'s, whose way back is the
    # restore, so the rollback named here is one that runs.
    # The failed containers' logs are saved first, as on the other refusals,
    # since that rollback recreates both containers.
    local why="$1" way_back="${ROLLBACK_COMMAND} --rollback ${old_ref}"
    save_failed_container_log
    local failed_log="${FAILED_LOG_PATH:-not saved; docker logs ${MIGRATE_CONTAINER} and ${CONTAINER_NAME}, or Loki}"
    open_refusal "$why"
    log "  ${old_short} is not in the record of versions that passed the signature"
    log "  check here and then ran healthy (${CHECKED_VERSIONS}), so this deploy"
    log "  does not return to it.  The pin is left at ${new_short}."
    log ""
    log "  Failed containers' logs: ${failed_log}"
    log ""
    log "  ${old_short} resolves the database's stamp, so nothing needs restoring."
    log "  To return to it unchecked, the emergency command:"
    log "    ${way_back}"
    log ""
    log "  Pre-deploy dump:"
    log "    ${DUMP_PATH}"

    ntfy_notify 5 "Shekel deploy FAILED, rollback REFUSED" \
        "${why} ${old_short} is not in the record of checked versions, so it is not re-pinned. Pin left at ${new_short}. To return to it unchecked, run: ${way_back}.${PREVIOUS_WAS_DOWN} Failed containers' logs: ${failed_log}. Dump: ${DUMP_PATH}"
}
