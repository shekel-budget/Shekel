#!/usr/bin/env bash
# _shekel_deploy_major.sh -- a database cluster's move to another PostgreSQL
# major, which deploy/shekel-deploy.sh makes by itself when the compose files in
# place pin another major than the one running (ruling#5624), and which
# tools/release/move_dev_database.sh makes of dev's at a release (ruling#5621).
# SOURCE this file; do not execute it.
#
# deploy/shekel-deploy.sh loads it from beside itself, as it loads
# _shekel_deploy_lib.sh, and refuses to start without it.  The move itself,
# `move_cluster`, and its undoing, `undo_cluster_move`, know of no app and no
# dump: they, and what they call, read these globals of the script that sources
# this file, and call its `log`, `die` and `stack_compose`:
#   SHEKEL_DIR            the folder of the compose files
#   DB_SERVICE            the database's service in them
#   DB_CONTAINER, DB_USER, DB_NAME
#                         its container, superuser and first database
#   NEXT_DATABASE         the container and the volume the new major loads in
#   DB_START_TIMEOUT_S    how long a server started here may take to answer
#   DOCKER_AS_TYPED       `docker` as a person types it in a printed command
#   START_OLD, START_NEW  the command, as typed, that starts what ran before the
#                         move, and the one that starts it on the new major
#   MOVE_STAGE            how far the move has gone, for the script's exit trap
# The last part, from `load_dump` on, is the deploy's alone: its dump, the app it
# stops and starts, what it says of the installed files, and its alerts.
#
# Why the deploy.  A database's files are its major's own, and an image cannot
# open another's: the `up` that starts a release would make the database's
# container again on the new image, which refuses the files there, and
# re-pinning the app's image leaves the same files refused.  So the data has to
# cross before that `up`, and it crosses by the deploy's own dump (ruling#5623).
#
# The order (step#5603's Decision of 2026-12-22).  Nothing of the old major is
# deleted until the new one has been checked in the volume it will run from:
#   1. the caller sees that nothing writes, the deploy by stopping the app, and
#      takes its dump, or one of each database;
#   2. the new major starts on a volume of its own, holding no other database,
#      while the old one still runs; the caller's dumps are loaded into it, and
#      it must hold what the old one holds (`cluster_contents`);
#   3. the old major is stopped, the new one's folder is copied into the
#      database's volume under a name no image starts from (STAGED), and the
#      new major, started on that copy, must hold the same again;
#   4. the copy is renamed into the new major's own place, and only then are
#      the old major's files deleted: the volume is the same one (ruling#5620)
#      and the pre-move dump is what is kept of the old major (ruling#5626).
# Then the caller goes on to its usual `up`.  Until 4 the way back is the old
# container, started again on files nothing has written to
# (`undo_cluster_move`).
# While they are there, any other start on the new major is still refused by
# its image, since the copy is not where it looks.
#
# Every container here is the installed files' own database service, run by
# `docker compose run` with another volume, folder or command, so there is no
# second spelling of it: its user, secrets, TLS and first-boot hook are the
# service's.  Compose leaves the service's container alone, which is what
# keeps the old one to go back to (measured 2026-12-22, Compose 5.8.1).
# One runs at a time, and each is named NEXT_DATABASE, so what a run left is
# found and removed (`clear_next_database`): a `docker compose run` that is
# stopped leaves its container at work (measured 2026-12-23), and a copy or a
# rename still going would undo the way back.
#
# A run cut off, by a power cut say.  What is in the database's volume says
# what to start: the new major's folder is there only once it is whole and
# checked, so with it the new major, and without it the old one, whose files
# are then whole.  The run says so before it stops the old major.  What is left
# of the move is deleted by the next run: by its own move, or, when the majors
# are equal by then, by `finish_cut_off_move`.
#
# Either direction.  The major moved to is the one the files pin, newer or
# older, so a rollback under an older release's files carries the data back
# the same way, or is refused at 2 with nothing changed when the older major
# cannot read the dump.
# shellcheck shell=bash

# The image's folder of databases, where the compose files mount the volume,
# each major's in a folder named for it (docker-library/postgres#1259).
PG_FOLDER=/var/lib/postgresql
# The copy's folder in that volume until it has been checked.
STAGED="${PG_FOLDER}/incoming"
# The free space a move asks for, in sizes of the old major's files: one for
# each copy of the new major, and one for the dump, the temporary files of the
# comparison and what docker writes.
ROOM_FOR_MOVE=3

# shellcheck disable=SC2034 ## MOVES_MAJOR is read by _shekel_deploy_run.sh.
ask_majors() {
    # Set MOVES_MAJOR to whether the compose files in place pin another
    # PostgreSQL major than the one running, or refuse with nothing changed.
    # Asked once the image they pin is held (`hold_stack_images`).
    local image
    # shellcheck disable=SC2310,SC2311 ## each is one program's status, and
    # compare_pg_majors returns explicit codes.
    if ! image=$(stack_compose config --images "$DB_SERVICE") \
        || ! compare_pg_majors "$image" "$DB_CONTAINER" "$DB_USER"; then
        die "could not tell the PostgreSQL major the compose files in
   ${SHEKEL_DIR} pin from the one ${DB_CONTAINER} runs (the error is above).
   Nothing has been changed."
    fi
    MOVES_MAJOR=false
    if [ "$PINNED_PG_MAJOR" != "$RUNNING_PG_MAJOR" ]; then
        MOVES_MAJOR=true
    fi
}

refuse_without_room() {
    # Refuse, with nothing changed, a move that the disk of the database's
    # volume has no room for (ROOM_FOR_MOVE).  Asked before anything is stopped:
    # on a disk that filled up after, docker could start neither major until
    # space was freed (measured 2026-12-23, Docker 29.10).
    local read_kb said needed
    local -a kb
    read_kb="du -sk ${PG_FOLDER}/${RUNNING_PG_MAJOR} | cut -f1; df -Pk ${PG_FOLDER} | awk 'NR == 2 { print \$4 }'"
    # What it printed is judged, not its status: `du` fails on a file the server
    # deletes meanwhile, and prints its total all the same.
    # shellcheck disable=SC2310,SC2311 ## as above.
    said=$(docker exec "$DB_CONTAINER" /bin/sh -c "$read_kb") || true
    mapfile -t kb <<<"$said"
    [[ "${kb[*]}" =~ ^[0-9]+\ [0-9]+$ ]] \
        || die "could not read how much room ${DB_CONTAINER}'s files take and its disk has
   (got '${said}'; any error is above).  Nothing has been changed."
    needed=$((ROOM_FOR_MOVE * kb[0]))
    [ "${kb[1]}" -ge "$needed" ] \
        || die "the disk ${DB_CONTAINER}'s volume is on has $((kb[1] / 1024)) MB free, and moving it to
   PostgreSQL ${PINNED_PG_MAJOR} asks for $(((needed + 1023) / 1024)) MB, ${ROOM_FOR_MOVE} times its files.  Free some, then run
   this again.  Nothing has been changed."
}

cluster_sql() {
    # cluster_sql <container> <database>: run the SQL on stdin there as the
    # superuser, each row printed on a line, stopping at the first error.
    docker exec -i "$1" psql -U "$DB_USER" -d "$2" --no-psqlrc --quiet \
        --tuples-only --no-align --set ON_ERROR_STOP=1
}

cluster_contents() {
    # cluster_contents <container>: print what the cluster running there holds,
    # a line for each database, with its encoding and collation, each setting
    # made on a database, each role, and, in every database that takes
    # connections, each table with its row count and a hash of its rows, and
    # each sequence with its position.  Two clusters holding the same print the
    # same, whichever major each is.  All of those, not the app's tables alone,
    # since a dump is of one database and carries no role, and the deploy's is
    # loaded without the settings made on it: one the new cluster lacks would
    # go with the old major's files.
    #
    # A role is its name alone: what a login may do, and any setting of its
    # own, is provision_roles.sh's to state, the one place a login is made.
    # So are the database's owner and the grants on it, that script's and the
    # deploy's (scripts/init_db_role.sql), made again on the new cluster.
    #
    # A table's hash is of its rows' own hashes in order, so it does not depend
    # on the order they are read in; a row's is of its text, whose settings are
    # fixed here since each server's own come from its configuration.  The
    # system's schemas and roles (pg_...) are each major's own and left out.
    local container="$1" databases database lines
    local -a names
    # shellcheck disable=SC2310,SC2311 ## one program, whose status is the branch.
    databases=$(cluster_sql "$container" "$DB_NAME" \
        <<<'SELECT datname FROM pg_database WHERE datallowconn ORDER BY datname COLLATE "C"') || return 1
    # shellcheck disable=SC2310 ## as above.
    cluster_sql "$container" "$DB_NAME" <<'SQL' || return 1
SELECT format('database %s %s %s %s %s', datname, pg_encoding_to_char(encoding), datlocprovider,
              datcollate, datctype)
FROM pg_database ORDER BY datname COLLATE "C";
SELECT format('setting on %s: %s', coalesce(d.datname, 'every database'), made.setting)
FROM pg_db_role_setting s LEFT JOIN pg_database d ON d.oid = s.setdatabase,
     unnest(s.setconfig) AS made (setting)
WHERE s.setrole = 0 ORDER BY 1;
SELECT 'role ' || rolname FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname COLLATE "C";
SQL
    mapfile -t names <<<"$databases"
    for database in "${names[@]}"; do
        # shellcheck disable=SC2310,SC2311 ## as above.
        lines=$(
            cluster_sql "$container" "$database" <<'SQL'
SET search_path TO '';
SET TimeZone TO 'UTC';
SET DateStyle TO 'ISO, YMD';
SET IntervalStyle TO 'postgres';
SET extra_float_digits TO 1;
SET bytea_output TO 'hex';
SELECT format(
    $$SELECT %L || count(*) || ' rows ' || encode(sha256(convert_to(
          coalesce(string_agg(hash, '' ORDER BY hash COLLATE "C"), ''), 'UTF8')), 'hex')
      FROM (SELECT encode(sha256(convert_to((held.*)::text, 'UTF8')), 'hex') AS hash
            FROM ONLY %s AS held) AS hashed$$,
    'table ' || c.oid::regclass || ' ', c.oid::regclass)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
ORDER BY c.oid::regclass::text COLLATE "C"
\gexec
SELECT format($$SELECT %L || last_value || ' ' || is_called FROM %s$$,
    'sequence ' || c.oid::regclass || ' ', c.oid::regclass)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'S' AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
ORDER BY c.oid::regclass::text COLLATE "C"
\gexec
SQL
        ) || return 1
        if [ -n "$lines" ]; then
            printf '%s\n' "$lines" | sed "s/^/${database}: /"
        fi
    done
}

require_same_contents() {
    # require_same_contents <what>: refuse unless the new major's server, in
    # NEXT_DATABASE, holds what the old one held (OLD_CONTENTS), naming each
    # line that differs.  <what> says which of the two checks it is.
    local contents difference
    # shellcheck disable=SC2310,SC2311 ## it returns explicit codes.
    if ! contents=$(cluster_contents "$NEXT_DATABASE"); then
        die "could not read what PostgreSQL ${PINNED_PG_MAJOR} holds, ${1} (the error is above)."
    fi
    if [ "$contents" != "$OLD_CONTENTS" ]; then
        # shellcheck disable=SC2312 ## diff exits 1 on the difference asked for.
        difference=$(diff --unified=0 --label "PostgreSQL ${RUNNING_PG_MAJOR}" \
            --label "PostgreSQL ${PINNED_PG_MAJOR}" \
            <(printf '%s\n' "$OLD_CONTENTS") <(printf '%s\n' "$contents") || true)
        die "PostgreSQL ${PINNED_PG_MAJOR} does not hold what ${RUNNING_PG_MAJOR} does, ${1}:
${difference}
   A table or a sequence that differs was written to after the dump, or did not
   load whole.  A role, a database or a setting only ${RUNNING_PG_MAJOR} has is one the dump
   does not carry: a file of Shekel's is to make it (a login is made by
   deploy/postgres/provision_roles.sh), or it is to be dropped first."
    fi
    log "PostgreSQL ${PINNED_PG_MAJOR} holds what ${RUNNING_PG_MAJOR} does, ${1}."
}

database_answers() {
    # database_answers <container>: 0 once its server takes connections, 1 when
    # it stops or DB_START_TIMEOUT_S pass first.  Asked over TCP: the server
    # the image runs a first boot's hooks against listens on its socket alone,
    # and would answer there before the cluster is made.
    local elapsed=0
    while [ "$elapsed" -lt "$DB_START_TIMEOUT_S" ]; do
        # shellcheck disable=SC2310 ## one program, whose status is the answer.
        if docker exec "$1" pg_isready --quiet --host=127.0.0.1 \
            --username="$DB_USER" --dbname="$DB_NAME" >/dev/null 2>&1; then
            return 0
        fi
        # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
        if ! container_running "$1"; then
            log "${1} is not running."
            return 1
        fi
        sleep 1
        elapsed=$((elapsed + 1))
    done
    log "${1} took no connection within ${DB_START_TIMEOUT_S}s."
    return 1
}

start_next_database() {
    # start_next_database <option>...: start the new major, the database
    # service with these options of `docker compose run`, in NEXT_DATABASE, and
    # return once it takes connections, or refuse, showing the end of its log.
    # shellcheck disable=SC2310 ## each is one program's status or a predicate.
    if ! stack_compose run --detach --no-deps --pull never --name "$NEXT_DATABASE" \
        "$@" "$DB_SERVICE" >/dev/null || ! database_answers "$NEXT_DATABASE"; then
        docker logs --tail 20 "$NEXT_DATABASE" 2>&1 | sed 's/^/    /' || true
        die "PostgreSQL ${PINNED_PG_MAJOR} did not start (above)."
    fi
}

next_listens() {
    # next_listens <change>: `ALTER SYSTEM` where NEXT_DATABASE's server listens,
    # from its next start: no reload is asked for, so the one running goes on as
    # it was, and there is no moment between the two.
    # shellcheck disable=SC2310 ## one program, whose status is the branch.
    cluster_sql "$NEXT_DATABASE" "$DB_NAME" <<<"ALTER SYSTEM ${1}" \
        || die "could not set where PostgreSQL ${PINNED_PG_MAJOR} listens (above)."
}

stop_container() {
    # stop_container <container>: stop it, or refuse.  A minute, not docker's
    # ten seconds, so a server writes its last checkpoint and exits by itself.
    # shellcheck disable=SC2310 ## docker() is one call of DOCKER.
    docker stop -t 60 "$1" >/dev/null || die "could not stop ${1} (docker's error is above)."
}

start_again() {
    # start_again <container>: start one this run stopped, or was stopping.  A
    # run cut off during `docker stop` leaves the daemon still stopping it, and
    # a start of it then answers 0, does nothing, and it goes down after
    # (measured 2026-12-22, Docker 29.10, 3 of 3).  A restart waits for that
    # stop, and starts one already stopped.
    docker restart -t 60 "$1" >/dev/null
}

stop_next_database() {
    # Stop the new major's server and remove its container, keeping its files.
    stop_container "$NEXT_DATABASE"
    docker rm "$NEXT_DATABASE" >/dev/null
}

in_the_volume() {
    # in_the_volume <shell command> [<option>...]: run it as the database
    # service's own user, with the database's volume where that service mounts
    # it and no server started, returning its status.  The options are
    # `docker compose run`'s, another volume's mount.  Its container is
    # NEXT_DATABASE, gone once this returns (none of 150 runs in a row under one
    # name was refused: measured 2026-12-23, Compose 5.8.1).
    local command="$1"
    shift
    stack_compose run --rm --no-deps --pull never --no-tty --quiet \
        --name "$NEXT_DATABASE" "$@" \
        --entrypoint /bin/sh "$DB_SERVICE" -c "$command" </dev/null
}

clear_next_database() {
    # Remove NEXT_DATABASE's container, at work or not, and its volume, which
    # holds nothing but a copy: this run's, or one a run that was cut off left.
    # Docker answers 0 for one that is not there, and refuses one it is already
    # removing, as it is one that ends as this asks (measured 2026-12-23), so
    # the container is asked for again until it is gone.
    local said networks network until=$((SECONDS + 10))
    # shellcheck disable=SC2310,SC2311 ## docker() is one call of DOCKER.
    while ! said=$(docker rm --force --volumes "$NEXT_DATABASE" 2>&1); do
        if [ "$SECONDS" -ge "$until" ]; then
            printf '%s\n' "$said" >&2
            return 1
        fi
        sleep 0.5
    done
    # One that ended on a full disk leaves its name on the network, and docker
    # then refuses every other container of that name (measured 2026-12-23).
    # Mostly there is none to take off, which docker answers as an error.
    # shellcheck disable=SC2310,SC2311 ## as above.
    networks=$(docker inspect --format \
        '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' \
        "$DB_CONTAINER") || return 1
    for network in $networks; do
        # shellcheck disable=SC2310 ## as above.
        docker network disconnect --force "$network" "$NEXT_DATABASE" >/dev/null 2>&1 || true
    done
    docker volume rm --force "$NEXT_DATABASE" >/dev/null
}

cut_off_move_left() {
    # 0 while NEXT_DATABASE's volume is there with no move going on: a move
    # deletes it last, so the one that made it was cut off or could not.
    docker volume inspect "$NEXT_DATABASE" >/dev/null 2>&1
}

say_nothing_moves() {
    # Say, of a run that found the majors equal, that the database stays where
    # it is, and what a move that was cut off left there, which this run deletes
    # (`finish_cut_off_move`).
    log "the database runs PostgreSQL ${RUNNING_PG_MAJOR}, the major the compose files pin."
    # shellcheck disable=SC2310 ## a predicate; failure is the branch.
    if cut_off_move_left; then
        log "  A move that was cut off left a copy of it, ${NEXT_DATABASE}: this deploy"
        log "  deletes that, and any other major's files."
    fi
}

finish_cut_off_move() {
    # Delete what a move that was cut off left, for a caller that found the
    # majors equal: in the database's volume the files of every major but the
    # running one and a copy that was given no place, and then NEXT_DATABASE.
    # In that order, so what could not be deleted is met again by the next run.
    # Nothing reads any of it, so a failure stops nothing.
    # shellcheck disable=SC2310 ## a predicate; failure is the branch.
    cut_off_move_left || return 0
    log "deleting what a move that was cut off left: ${NEXT_DATABASE}, a copy of the database, and"
    log "  any files in its volume but PostgreSQL ${RUNNING_PG_MAJOR}'s."
    # shellcheck disable=SC2310 ## the WARN is the handling.
    if ! docker exec "$DB_CONTAINER" /bin/sh -c "for held in ${PG_FOLDER}/[0-9]* ${STAGED}; do
            [ \"\$held\" = ${PG_FOLDER}/${RUNNING_PG_MAJOR} ] || rm -rf \"\$held\" || exit 1
        done" || ! clear_next_database; then
        log "WARN: not all of it could be deleted (above).  The next run tries again."
    fi
}

move_cluster() {
    # move_cluster <load>: move the cluster to the major the compose files pin,
    # steps 2 to 4 of this file's header's order, once nothing can write to it
    # and its dumps are taken.  <load> is the caller's function that loads them
    # into the server NEXT_DATABASE runs, or dies.  Every failure exits by
    # `die`, and the script's exit trap then puts the cluster back
    # (`undo_cluster_move`), which MOVE_STAGE tells it how to do.
    local load="$1" old="$RUNNING_PG_MAJOR" new="$PINNED_PG_MAJOR" folder

    # ── 2. The new major, on a volume of its own ───────────────────────
    # shellcheck disable=SC2310 ## two programs, whose status is the branch.
    if ! clear_next_database || ! docker volume create "$NEXT_DATABASE" >/dev/null; then
        die "could not make an empty volume, ${NEXT_DATABASE}, to load the dump on (above)."
    fi
    log "loading the dump into PostgreSQL ${new} on a volume of its own; ${old} still runs ..."
    start_next_database --volume "${NEXT_DATABASE}:${PG_FOLDER}"
    "$load"
    # The old major is read last, just before it is stopped, so a row anything
    # wrote during the load is a difference, and stops the move here.
    # shellcheck disable=SC2310,SC2311 ## it returns explicit codes.
    OLD_CONTENTS=$(cluster_contents "$DB_CONTAINER") \
        || die "could not read what PostgreSQL ${old} holds (the error is above)."
    # Two reads that found nothing would agree: the stamp's table is there in
    # every database of Shekel's.
    case "$OLD_CONTENTS" in
        *"${DB_NAME}: table public.alembic_version "*) : ;;
        *) die "reading what PostgreSQL ${old} holds did not find public.alembic_version,
   so it cannot be compared." ;;
    esac
    require_same_contents "loaded from the dump"
    # Its next start is once the old major is stopped, whose address docker then
    # gives to whatever starts first.  A client still trying that address would
    # reach the copy, and what it wrote there would be lost if the move were
    # undone (measured 2026-12-23, Docker 29.10: 17 acknowledged rows, and none
    # with this).  So the copy listens inside its own container alone.
    next_listens "SET listen_addresses TO '127.0.0.1'"
    stop_next_database

    # ── 3. A copy of it in the database's volume ───────────────────────
    # Where the volume is on this machine, for a person to look in.
    # shellcheck disable=SC2310,SC2311 ## as above.
    folder=$(docker inspect --format \
        "{{range .Mounts}}{{if eq .Destination \"${PG_FOLDER}\"}}{{.Source}}{{end}}{{end}}" \
        "$DB_CONTAINER") || die "could not read where ${DB_CONTAINER}'s volume is (above)."
    log "stopping PostgreSQL ${old}.  Its files stay as they are until ${new} is checked beside them."
    log "  If this run is cut off, by a power cut say, look in the database's volume:"
    log "    sudo ls ${folder}"
    log "  With no ${new} there, start ${old} again, as it was:"
    log "    ${START_OLD}"
    log "  With ${new} there, it holds everything ${old} did.  Start it:"
    log "    ${START_NEW}"
    MOVE_STAGE="database-stopped"
    stop_container "$DB_CONTAINER"
    # shellcheck disable=SC2310 ## one program, whose status is the branch.
    in_the_volume "rm -rf ${STAGED:?} ${PG_FOLDER:?}/${new:?} && cp -a /next/${new} ${STAGED} && sync" \
        --volume "${NEXT_DATABASE}:/next:ro" \
        || die "PostgreSQL ${new}'s files could not be copied into the database's volume (above)."
    start_next_database --env "PGDATA=${STAGED}/docker"
    require_same_contents "in the volume it will run from"
    next_listens "RESET listen_addresses"
    stop_next_database

    # ── 4. Its place, and the old major's files deleted ────────────────
    # shellcheck disable=SC2310 ## as above.
    in_the_volume "mv ${STAGED} ${PG_FOLDER}/${new} && sync" \
        || die "PostgreSQL ${new}'s files could not be put in their place (above)."
    MOVE_STAGE=moved
    log "PostgreSQL ${new} is in place; deleting ${old}'s files.  The dump is what is kept of them."
    log "  From here the database stays on ${new}, whatever fails."
    # What cannot be removed now changes nothing that runs.
    # shellcheck disable=SC2310 ## the WARN is the handling.
    if ! in_the_volume "rm -rf ${PG_FOLDER:?}/${old:?}"; then
        log "WARN: ${old}'s files could not all be deleted (above).  Nothing reads them; to delete them,"
        log "      once this run is done: ${DOCKER_AS_TYPED} exec ${DB_CONTAINER} rm -rf ${PG_FOLDER}/${old}"
    fi
    # shellcheck disable=SC2310 ## the WARN is the handling.
    if ! clear_next_database; then
        log "WARN: ${NEXT_DATABASE}, a copy no longer needed, could not be removed (above).  The next"
        log "      run that has nothing to move deletes it."
    fi
}

undo_cluster_move() {
    # undo_cluster_move <stage>: put the cluster back as it was before a move
    # that stopped with MOVE_STAGE at <stage>, before the new major took its
    # place: 0 once the old major answers, or when it was never stopped.  It
    # runs in an exit trap, where the shell still stops on an error, so every
    # step's failure is a branch.
    # shellcheck disable=SC2310 ## one program, whose status is the branch.
    clear_next_database \
        || log "WARN: ${NEXT_DATABASE}'s container or volume, a copy, could not be removed."
    [ "$1" = database-stopped ] || return 0
    # Before the old major runs again: a copy left in the new one's place would
    # be started by the next `up`, with none of the rows written after this.
    # shellcheck disable=SC2310 ## as above.
    in_the_volume "rm -rf ${STAGED:?} ${PG_FOLDER:?}/${PINNED_PG_MAJOR:?}" \
        || log "WARN: the copy in the database's volume could not be deleted; the next move does."
    # shellcheck disable=SC2310 ## as above.
    start_again "$DB_CONTAINER" && database_answers "$DB_CONTAINER"
}

load_dump() {
    # Load the deploy's dump into the new major, `move_cluster`'s <load>.  One
    # transaction, so it loads whole or not at all.  The hand-over after it is
    # the restore's (scripts/restore.sh), and ANALYZE gives the planner the
    # statistics a dump does not carry.
    docker exec -i "$NEXT_DATABASE" pg_restore -U "$DB_USER" -d "$DB_NAME" \
        --single-transaction <"$DUMP_PATH" \
        || die "PostgreSQL ${PINNED_PG_MAJOR}'s pg_restore did not load the dump (above)."
    docker exec --env "POSTGRES_DB=${DB_NAME}" "$NEXT_DATABASE" "$PROVISION_ROLES" \
        || die "the logins could not be set in PostgreSQL ${PINNED_PG_MAJOR} (above)."
    cluster_sql "$NEXT_DATABASE" "$DB_NAME" <<<"ANALYZE" \
        || die "PostgreSQL ${PINNED_PG_MAJOR} could not ANALYZE the loaded database (above)."
}

# shellcheck disable=SC2154 ## new_short is the run's, set by
# _shekel_deploy_run.sh before it calls this.
move_database() {
    # Stop the app, take the pre-deploy dump and move the database's data to the
    # major the compose files pin.  Every failure exits by `die`, and the
    # script's exit trap then brings back what ran before (`undo_move`).
    log "moving the database from PostgreSQL ${RUNNING_PG_MAJOR} to ${PINNED_PG_MAJOR}: the app is stopped until it is done."
    START_OLD="${DOCKER_AS_TYPED} start ${DB_CONTAINER} ${CONTAINER_NAME}"
    START_NEW="cd ${SHEKEL_DIR} && ${DOCKER_AS_TYPED} compose up -d ${COMPOSE_SERVICE}"
    # The migrate container too, though none should be running a deploy: the
    # launcher's lock lets one run at a time.
    # shellcheck disable=SC2310 ## boolean predicates; a status is the branch.
    if container_running "$CONTAINER_NAME"; then
        APP_WAS_RUNNING=true
    fi
    MOVE_STAGE="app-stopped"
    local container
    for container in "$CONTAINER_NAME" "$MIGRATE_CONTAINER"; do
        # shellcheck disable=SC2310 ## as above.
        if container_running "$container"; then
            stop_container "$container"
        fi
    done
    take_dump "predeploy_${new_short}"
    move_cluster load_dump
}

# shellcheck disable=SC2154 ## old_short is the run's, set by
# deploy/shekel-deploy.sh before any run calls this.
say_files_stay() {
    # Say, of a run that has moved the database and goes back to the previous
    # version or refuses to, that the files in place are to stay: those the
    # stack ran under before pin the major the database has left, and made
    # again on its image the database would not start (step#5603's Decision of
    # 2026-12-23).
    log "  Leave the installed files in place: they pin PostgreSQL ${PINNED_PG_MAJOR}, which the database"
    log "  runs now.  The files ${old_short} ran under until this run pin ${RUNNING_PG_MAJOR}, which"
    log "  cannot open its data and would bring no database up.  The way back to ${RUNNING_PG_MAJOR}"
    log "  is docs/runbook/2_deployment.md 2.7."
}

say_install() {
    # say_install <major>: name the install a warning of the installed files
    # (`check_installed_files`, just before this) leaves to do, of the files of
    # the commit the version was built from, and what decides whether to run it.
    # <major> is the one this run leaves the database on.  Files that pin
    # another would bring no database up, and the run cannot tell which that
    # commit's pin: a release before this one may have moved the database, and
    # the version runs on under that release's files (step#5603's Decisions of
    # 2026-12-23).  Nothing, when the files are the version's own or its image
    # names no commit.
    if [ -z "$FILES_DIFFER" ] || [ -z "$INSTALL_COMMIT" ]; then
        return 0
    fi
    log "The files warned of above: after this run the database is on PostgreSQL ${1}, and files"
    log "  that pin another major bring no database up.  Before you install the version's own,"
    log "  read which one they pin: docs/runbook/2_deployment.md 2.3 has the command.  If it is"
    log "  another, leave the installed files in place: 2.7 there is the way back to it."
    log "  If it is ${1}, the install that puts them in place:"
    log "    sudo shekel-install ${INSTALL_COMMIT}"
}

# shellcheck disable=SC2154 ## old_ref is the run's, set by
# deploy/shekel-deploy.sh before any run calls this.
say_whose_files() {
    # Say, as a failed release goes back to the previous version, whose files
    # that version runs under: a warning (`check_installed_files`) and the
    # install of its own (`say_install`), unless this run moved the database.  A
    # run that was to move it reaches here only once it has.
    if $MOVES_MAJOR; then
        say_files_stay
    else
        check_installed_files "$old_ref" warn
        say_install "$RUNNING_PG_MAJOR"
    fi
}

# shellcheck disable=SC2154 ## old_ref is the run's, set by
# deploy/shekel-deploy.sh before any run calls this.
undo_move() {
    # Bring back what ran before a move that did not finish, from the script's
    # exit trap, and alert either way.  Before the new major is in place that
    # is the old major's own container, on files nothing has written to, and
    # the app's.  Once it is in place the database is moved and checked, so
    # only the app is started, on it.  Every step's failure is a branch: the
    # shell still stops on an error in an exit trap, and what is left is said.
    local stage="$MOVE_STAGE" back=true start="$START_OLD"
    local runs="PostgreSQL ${RUNNING_PG_MAJOR}"
    MOVE_STAGE=""
    if [ "$stage" = moved ]; then
        runs="PostgreSQL ${PINNED_PG_MAJOR}, which holds the same data,"
        start="$START_NEW"
        log "this run stopped with the database moved; starting the app on it ..."
        # shellcheck disable=SC2310 ## one program, whose status is the branch.
        compose_up || back=false
    else
        log "the move to PostgreSQL ${PINNED_PG_MAJOR} did not finish; bringing ${runs} back ..."
        # shellcheck disable=SC2310 ## it returns explicit codes.
        undo_cluster_move "$stage" || back=false
        # shellcheck disable=SC2310 ## as above.
        if $back && $APP_WAS_RUNNING; then
            start_again "$CONTAINER_NAME" || back=false
        fi
    fi
    # shellcheck disable=SC2310 ## boolean predicate, failure is the branch.
    if $back && { ! $APP_WAS_RUNNING || wait_healthy; }; then
        log "${runs} and ${old_short} are back, and nothing is lost."
        ntfy_notify 5 "Shekel deploy FAILED, nothing lost" \
            "The move to PostgreSQL ${PINNED_PG_MAJOR} stopped. ${runs} and ${old_short} are back. Why: journalctl -u shekel-deploy"
    else
        log "NOT everything came back (above).  Nothing is lost: the data is in the database's"
        log "  volume, and in the dump: ${DUMP_PATH:-none was taken}"
        log "  To start it:"
        log "    ${start}"
        ntfy_notify 5 "Shekel deploy FAILED, Shekel is DOWN" \
            "The move to PostgreSQL ${PINNED_PG_MAJOR} stopped, and not everything came back. Nothing is lost. To start it: ${start}. Why: journalctl -u shekel-deploy"
    fi
    if [ "$stage" = moved ]; then
        say_files_stay
    else
        # The files in place still pin the other major, so nothing but a
        # deploy may start this stack by compose until they are put back.
        log "The compose files in place pin PostgreSQL ${PINNED_PG_MAJOR}: until a deploy finishes the move,"
        log "  or files that pin ${RUNNING_PG_MAJOR} are back, start nothing here with docker compose."
        # shellcheck disable=SC2310 ## it prints, and refuses nothing on `warn`.
        check_installed_files "$old_ref" warn || true
        say_install "$RUNNING_PG_MAJOR"
    fi
}
