#!/usr/bin/env bash
# _shekel_deploy_run.sh -- the deploy's run, from its target to its end:
# deploy/shekel-deploy.sh's run once its arguments and the pin are read.
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, as it loads
# _shekel_deploy_lib.sh, and refuses to start without it.  `run_deploy` is the
# run of the deploy, of the emergency command and of --rollback, in its order:
# the target (`resolve_target`), the signature check, the installed files, the
# pre-flight, the images its start needs, the dump, the database's move when the
# compose files pin another PostgreSQL major, the rewrite of the pin, the start,
# the health wait and the automatic rollback of a failure (`meet_failure`, which
# the script's exit trap calls too, for a run stopped once its pin is written).
# Moved whole from the script so no file of the deploy passes the 1,000-line
# rule (ruling#3544).  The script's header says why the run is as it is ("F-8,
# and what this script does about it", "The pin"), and "the header" below is the
# script's.  It reads the settings, the arguments and the pin from the script's
# globals, and calls the library's helpers and the refusals, so it means nothing
# sourced anywhere else.
# shellcheck shell=bash

# shellcheck disable=SC2154 ## rollback, rollback_ref and explicit_digest
# are the run's arguments, which deploy/shekel-deploy.sh parses before it
# calls this.
resolve_target() {
    # Set new_ref, the target's full reference, or refuse with nothing
    # changed.  A rollback's target is its argument, held here, and one the
    # record holds; any other target's full reference is at IMAGE_REPO, the one
    # place a reference is built from it, pulled from there.
    local repo_digests listed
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
     ${EMERGENCY_COMMAND} --rollback ${new_ref}"
        fi
        # Held, or refused here, in words that say why: nothing after this pulls
        # it, so the pre-flight's `docker run` would be what refused it.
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
        pull_image "$new_ref"
    else
        log "pulling ${IMAGE_REPO}:${MOVING_TAG} ..."
        pull_image "${IMAGE_REPO}:${MOVING_TAG}"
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
}

# shellcheck disable=SC2154,SC2034 ## old_ref, old_short, new_ref and
# new_short are the run's, set before any failure path can call this, and
# RELEASE_UNDECIDED is read by the script's exit trap.
meet_failure() {
    # meet_failure <why>: a release that did not come up, whatever stopped it,
    # met in one place (step#5603's Decisions of 2026-12-23): its `up` failed,
    # its containers run another image, the app is not healthy, or the run
    # ended before it was seen to be, which the script's exit trap finds
    # (`end_run`).  <why> says which.  The previous version is re-pinned and
    # must run healthy, or the refusal that applies is made
    # (_shekel_deploy_refusals.sh).  Either is said and alerted, and this
    # returns: the caller ends the run, whose status is then its own.
    #
    # No signal ends it part way, so a run stopped while it meets a failure
    # still says what came of it.  systemd signals the unit's every process, so
    # the docker command under way may be cut off, and each one's failure is a
    # branch here, as it must be in an exit trap, where the shell still stops
    # on an error.
    local why="$1"
    trap '' TERM INT HUP
    RELEASE_UNDECIDED=false

    # The F-8 fork.  A stamp the previous image cannot resolve -- a release whose
    # deploy's step 3 COMMITTED its migrations before something later failed --
    # has no working rollback, so it gets the refusal instead of a second dead
    # container.  A step-3 failure left the stamp unmoved (plan step X-cv) and
    # re-pins below.  `docker compose up -d` failing usually means the deploy
    # failed in the migrate service, which the app waits on, but the release may
    # have migrated by then or be migrating still, so nothing is guessed from
    # how it failed: the database is asked.  A migrate container still running
    # the deploy is stopped before the stamp is read, and the read waits for any
    # commit it already sent, so a step 3 still in flight cannot commit behind
    # the read (ruling R-BAL115).
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! stop_failed_container; then
        refuse_unstoppable "$why"
        return 0
    fi
    # The `up` makes the database's container again on another image, after a
    # move and in any release that changes its image or settings, so one cut off
    # can leave no server to ask.  Nothing else would start it.
    # shellcheck disable=SC2310 ## each is a predicate or one program's status.
    if ! database_answers "$DB_CONTAINER"; then
        log "starting the database, which the release's start left down, to read its stamp ..."
        if ! stack_compose up -d --pull never "$DB_SERVICE" \
            || ! database_answers "$DB_CONTAINER"; then
            log "WARN: the database did not start (above)."
        fi
    fi
    if ! $OLD_RUNS_HERE; then
        refuse_layout "$why"
        return 0
    fi
    # The stamp is asked before the record: a version that cannot run on the
    # database goes back by the restore and one that can by a rollback, whether
    # or not the record holds it, and the record decides only which command of
    # that kind takes it (`return_commands`).
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if ! repin_is_safe; then
        refuse_to_repin "$why"
        return 0
    fi
    if ! $OLD_RECORDED; then
        refuse_unrecorded "$why"
        return 0
    fi

    log "${why}"
    log "rolling back to $old_ref ..."
    say_whose_files
    save_failed_container_log
    # Waited for whatever failed: an app its `up` never replaced answers at
    # once, and one it did is what the alert is read for.
    # shellcheck disable=SC2310 ## deliberate: boolean predicates, and their
    # own failure is the branch being taken -- not an error to propagate.
    if write_env_pin "$old_ref" && compose_up && runs_release "$old_ref" && wait_healthy; then
        log "rollback healthy. Failed target: $new_ref"
        log "pre-deploy dump kept at: ${DUMP_PATH}"
        log "failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
        ntfy_notify 5 "Shekel deploy FAILED, rolled back" \
            "${why} Reverted to ${old_short}. Failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
        return 0
    fi

    # Rollback also unhealthy -- manual intervention required.  Reached only when
    # the previous image CAN resolve the current stamp, so the migration level is
    # not the suspect; something both images meet is (schema drift the stamp does
    # not record, the data, or the environment).  The dump is the recovery only
    # when the failed release's step 3 committed what the previous image now
    # refuses; docs/runbook/2_deployment.md s.2.3.  Also reached when the re-pin's own
    # `compose up` failed and usually nothing started (finding BAL-540), when its
    # containers run another image than the previous pin (`runs_release`), and
    # when the pin could not be put back (`write_env_pin`).
    log "pre-deploy dump kept at: ${DUMP_PATH}"
    log "failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
    say_previous_was_down
    ntfy_notify 5 "Shekel deploy FAILED, rollback UNHEALTHY" \
        "${why} Rollback ${old_short} is not healthy either. Container needs manual attention.${PREVIOUS_WAS_DOWN} Dump: ${DUMP_PATH}. Failed containers' logs: ${FAILED_LOG_PATH:-in Loki only}"
    log "ERROR: rollback container also unhealthy; manual intervention required." >&2
}

# shellcheck disable=SC2154 ## checked, dryrun, rollback, old_ref and old_short
# are the run's, set by deploy/shekel-deploy.sh before it calls this.
run_deploy() {
    # The run, to its end: it exits 0 when the target runs healthy or there is
    # nothing to do, and exits 1 or dies on every other end.  Its variables
    # are the run's globals, which the library and the refusals read.
    # ── Resolve the target ─────────────────────────────────────────────
    # new_ref, the target's full reference: a rollback's argument, or pulled
    # from IMAGE_REPO (`resolve_target`).
    new_ref=""
    resolve_target

    # Captured once, as ``old_short`` is above.
    # shellcheck disable=SC2311 ## as old_short above.
    new_short=$(short "$new_ref")

    log "current pin: $old_ref"
    log "target pin:  $new_ref"

    # The whole references, address and digest: the same image at another
    # address is a pin to move, not nothing to do.
    if [ "$old_ref" = "$new_ref" ]; then
        # "Nothing to do" is a claim about what RUNS, not about the pin.  After
        # a refused rollback the pin deliberately equals the target while the
        # app is stopped, was created and never started, or still runs the
        # version before, and re-running this script is the operator's most
        # natural next move -- so exiting 0 here without looking at the
        # container reports success over a dead stack, or another version's.
        # shellcheck disable=SC2310 ## a predicate; failure is the branch.
        if runs_healthy "$new_ref"; then
            # Nor is it said while the files are not the target's: they are asked
            # of here as a deploy's are (the header's "The files a deploy runs
            # with"), before the record is written, so a refusal has changed
            # nothing.
            check_installed_files "$new_ref" "$FILES_ANSWER"
            # The version running and not yet in the record, as production's is
            # at the install: checked as any target is, and added, the app
            # having just been seen running it healthy.
            # shellcheck disable=SC2310 ## recorded and may_return_to stop the run on a
            # record they cannot read, so the status here is only their answer.
            if $checked && ! recorded "$new_ref"; then
                check_signature "$new_ref"
                if $dryrun; then
                    log "dry-run: would add ${new_ref} to the record of checked versions."
                else
                    record_version "$new_ref"
                fi
            fi
            # Nor while the files pin another PostgreSQL major than the server
            # runs: the next start by them would bring no database up, and the
            # data crosses in the run below, at this same version.
            hold_stack_images
            ask_majors
            if ! $MOVES_MAJOR; then
                say_nothing_moves
                say_install "$RUNNING_PG_MAJOR"
                # With no dump first: the app was just seen healthy on the major
                # that stays, and the pre-move dump holds what the other had.
                if ! $dryrun; then
                    finish_cut_off_move
                fi
                log "already at target; nothing to do."
                exit 0
            fi
            log "already at target, but on another PostgreSQL major than the compose files pin."
        else
            log "the pin is already at the target, and ${CONTAINER_NAME} does not run it"
            log "  healthy (above).  The pin is not the problem, so re-running a deploy will"
            log "  not fix it.  If an earlier run REFUSED a rollback, that run named the ways"
            log "  out: a restart where one can help, or the restore and its dump."
            log "    journalctl -u shekel-deploy"
            log "    docker logs ${CONTAINER_NAME}"
            ntfy_notify 4 "Shekel deploy did nothing, target NOT running" \
                "The pin is already at ${new_short}, but ${CONTAINER_NAME} does not run it healthy. Deploying again cannot help; check whether an earlier run refused a rollback: it named the ways out."
            exit 1
        fi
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

    # ── The installed files ────────────────────────────────────────────
    # After the signature check, so a deploy that checks reads the commit of an
    # image it knows to be the release's own, and before a container is started to
    # read its migrations: a deploy whose target's commit is not the installed
    # files' is refused, and a rollback warned of (the header's "The files a
    # deploy runs with").
    check_installed_files "$new_ref" "$FILES_ANSWER"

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
    preflight_layout "$new_ref"
    # The last of what a run fetches: from here it asks no registry.
    hold_stack_images
    # Whether the database moves to another PostgreSQL major, of the image
    # just held and the server running (_shekel_deploy_major.sh).
    ask_majors
    if $MOVES_MAJOR; then
        log "the compose files pin PostgreSQL ${PINNED_PG_MAJOR}, and the database runs ${RUNNING_PG_MAJOR}: this"
        log "  deploy MOVES the database.  The app is stopped, and the dump loaded into"
        log "  ${PINNED_PG_MAJOR} and compared with ${RUNNING_PG_MAJOR} before ${RUNNING_PG_MAJOR}'s files are deleted."
        refuse_without_room
    else
        say_nothing_moves
    fi
    # A rollback's, warned of above.  By the major the files in place pin, which
    # the database runs already or this run moves it to.
    say_install "$PINNED_PG_MAJOR"
    # Whether a re-pin of the previous image could bring anything up under the
    # compose files in place: asked here, before anything is written, so the
    # dry run reports it and a failure is never met by a doomed re-pin.
    # shellcheck disable=SC2310 ## a predicate that stops the run itself on an
    # answer that is neither yes nor no (`image_runs_this_layout`).
    if image_runs_this_layout "$old_ref" "CURRENT"; then
        OLD_RUNS_HERE=true
        log "${old_short} runs under the compose files in place, so the rollback"
        log "applies as usual."
    else
        log "${old_short} CANNOT run under the compose files in place: their migrate"
        log "  service runs ${MIGRATE_ENTRYPOINT}, which ${old_short} does not hold."
        log "  A failure is NOT rolled back by re-pinning it: this script refuses,"
        log "  leaves the pin at ${new_short} and names the way back, which takes the"
        log "  compose files ${old_short} ran under as well as its reference."
    fi
    # Whether production ran the previous version healthy as this run found it:
    # a version left at the pin by a run that failed did not, and a refusal
    # below says so of the version its way back returns to.
    # shellcheck disable=SC2310,SC2034 ## a predicate, whose answer is the
    # branch; the library and the refusals read what it sets.
    if runs_healthy "$old_ref"; then
        OLD_RAN_HEALTHY=true
    else
        log "${old_short} is NOT running healthy as this run starts (above)."
    fi
    # shellcheck disable=SC2310 ## as at the record's read above.
    if may_return_to "$old_ref" || admit_previous; then
        OLD_RECORDED=true
    else
        log "${old_short} is NOT in the record of checked versions, ${CHECKED_VERSIONS}:"
        log "  a failure is NOT rolled back by re-pinning it.  This script refuses,"
        log "  leaves the pin at ${new_short} and names the way back, an emergency command."
    fi
    # The commands a refusal of a failure below names, asked here, before
    # anything is written, as the record is.
    return_commands "$old_ref"

    # ── Dry-run exit ───────────────────────────────────────────────────
    if $dryrun; then
        if $MOVES_MAJOR; then
            log "dry-run: would stop ${CONTAINER_NAME} and move the database from PostgreSQL ${RUNNING_PG_MAJOR} to ${PINNED_PG_MAJOR}."
        fi
        log "dry-run: would dump the database, rewrite .env, and recreate $CONTAINER_NAME."
        log "         $old_ref"
        log "      -> $new_ref"
        exit 0
    fi

    # ── Pre-deploy dump ────────────────────────────────────────────────
    # Unconditional, and BEFORE the pin is rewritten: no dump, no deploy.  It is
    # taken for every release, not only migration-bearing ones, because "this
    # release could not have moved the schema" is a claim about the image, and
    # the dump costs about half a megabyte.  A move to another PostgreSQL
    # major takes it itself, once the app is stopped, and carries it across.
    if $MOVES_MAJOR; then
        move_database
    else
        take_dump "predeploy_${new_short}"
        finish_cut_off_move
    fi

    # ── Deploy ─────────────────────────────────────────────────────────
    # From before the pin's write until the app is seen healthy, a run that ends
    # is a release that failed: `meet_failure` below, or the script's exit trap
    # when something else ends it, which asks the pin which side of the write
    # that was.  A move's undoing is given up only once the pin is written, so
    # there is no moment between the two.
    log "rewriting SHEKEL_IMAGE in $ENV_FILE ..."
    # shellcheck disable=SC2034 ## read by the script's exit trap, as is
    # MOVE_STAGE.
    RELEASE_UNDECIDED=true
    write_env_pin "$new_ref"
    # shellcheck disable=SC2034 ## as above.
    MOVE_STAGE=""

    log "docker compose up -d $COMPOSE_SERVICE ..."
    # The release is what the containers run, so another image than the target
    # under its pin is a failure, met as an unhealthy release is (`runs_release`,
    # step#5223); the re-pin's `up` is asked the same.
    # shellcheck disable=SC2310 ## deliberate: boolean predicates, and their
    # own failure is the branch being taken -- not an error to propagate.
    if ! compose_up; then
        failure="docker compose up rejected ${new_short}."
    elif ! runs_release "$new_ref"; then
        failure="the containers do not run ${new_short}."
    else
        log "waiting for $CONTAINER_NAME to report healthy (timeout ${HEALTH_TIMEOUT_S}s) ..."
        # shellcheck disable=SC2310 ## as above.
        if wait_healthy; then
            # shellcheck disable=SC2034 ## as above.
            RELEASE_UNDECIDED=false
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
    meet_failure "$failure"
    exit 1
}
