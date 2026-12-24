#!/usr/bin/env bash
# move_dev_database.sh -- move dev's databases to the PostgreSQL major
# docker-compose.dev.yml pins, when that is not the one they run on.
#
# Usage:
#   ~/projects/Shekel/tools/release/move_dev_database.sh
#
# Run by /release at every release, once the main checkout stands at it
# (.claude/skills/release/SKILL.md, step 8).  Dev's database container is
# brought up from that checkout alone, so when a release changes the pin's
# major, the container's next `up` would put the new image on the old one's
# files, which it refuses.  With equal majors this says so and changes nothing,
# but deletes what a run of it that was cut off left.
#
# It is the deploy's own move (deploy/_shekel_deploy_major.sh, whose header
# gives the order): the new major is loaded and compared on a volume of its
# own, and again in the volume it will run from, before the old major's files
# are deleted.  What is dev's is here (ruling#5621, step#5603's Decision of
# 2026-12-23):
#   - Every database is moved, the dev copy and each lane's, each dumped alone
#     and made again as it was: its owner, encoding, grants and settings.  The
#     logins are deploy/postgres/provision_roles.sh's, at the new cluster's
#     first boot.
#   - Other sessions write to these databases, and no one app can be stopped to
#     stop them.  So a statement or transaction over a second old as this
#     starts refuses it, and then the old server is made read-only and every
#     other connection ended, before the first dump.  An app connects again by
#     itself, and a write it tries meanwhile fails.
#
# The dumps stay in ~/shekel-backups, a folder a run, which this account alone
# reads: they are what is kept of the old major.  A run that fails, or is
# stopped, starts the old server again as it was and exits 1.
#
# It uses the docker the caller's environment names, and reads the container,
# the superuser and the first database from the compose file, so a copy of dev's
# stack on another daemon is moved by the same run.

set -euo pipefail

_self=$(readlink -f -- "${BASH_SOURCE[0]}")
SHEKEL_DIR="${_self%/*/*/*}"
COMPOSE_FILE=docker-compose.dev.yml
# shellcheck source=../../scripts/_container_lib.sh
source "${SHEKEL_DIR}/scripts/_container_lib.sh"
# shellcheck source=../../deploy/_shekel_deploy_major.sh
source "${SHEKEL_DIR}/deploy/_shekel_deploy_major.sh"

# The move's settings, as that file's header lists them; the rest are read from
# the compose file below.
DB_SERVICE=db
# shellcheck disable=SC2034 ## read by _shekel_deploy_major.sh.
DB_START_TIMEOUT_S="${DB_START_TIMEOUT_S:-120}"
# shellcheck disable=SC2034 ## as above.
DOCKER_AS_TYPED=docker
# Whether there is a move to make (`ask_majors`), and how far it has gone,
# which `end_run` undoes from; empty when there is nothing to undo.
MOVES_MAJOR=false
MOVE_STAGE=""
# The folder this run's dumps go in, and the databases it moves.
DUMPS=""
DATABASES=()

log() { printf '[move-dev-database] %s\n' "$*"; }
die() {
    printf '[move-dev-database] ERROR: %s\n' "$*" >&2
    exit 1
}

stack_compose() {
    # `docker compose` of dev's stack, from the checkout this file is in.
    (cd "$SHEKEL_DIR" && docker compose --file "$COMPOSE_FILE" "$@")
}

old_sql() {
    # old_sql: run the SQL on stdin in the old server, as `cluster_sql` does.
    cluster_sql "$DB_CONTAINER" "$DB_NAME"
}

refuse_while_in_use() {
    # Refuse, with nothing changed, while another connection's statement or
    # open transaction is over a second old: a peer's load or measurement,
    # which ending its connection would cut off.  A younger one is an app's
    # request, which any moment may hold one of, and which fails and is tried
    # again.  So does a load made of many short statements, which this cannot
    # tell from them.
    local busy
    # shellcheck disable=SC2310,SC2311 ## one program, whose status is the branch.
    busy=$(
        old_sql <<'SQL'
SELECT format('  %s: %s, by %s from %s, since %s', datname, state, usename,
              coalesce(nullif(application_name, ''), host(client_addr), 'this machine'),
              to_char(xact_start AT TIME ZONE 'UTC', 'HH24:MI:SS "UTC"'))
FROM pg_stat_activity
WHERE backend_type = 'client backend' AND pid <> pg_backend_pid() AND state <> 'idle'
      AND xact_start < clock_timestamp() - interval '1 second'
ORDER BY xact_start;
SQL
    ) || die "could not read what uses ${DB_CONTAINER} (the error is above).  Nothing has been changed."
    if [ -n "$busy" ]; then
        die "${DB_CONTAINER} is in use, and moving it would cut this off:
${busy}
   Run this again once it has ended.  Nothing has been changed."
    fi
}

stop_writes() {
    # Make the old server read-only, then end every other connection, so no
    # row is written from here until it stops.  A connection made before the
    # server read the setting would not have it, so the ending waits until a
    # new one does.
    local tries=0 read_only
    # shellcheck disable=SC2310 ## one program, whose status is the branch.
    old_sql >/dev/null <<'SQL' || die "could not make ${DB_CONTAINER} read-only (above)."
ALTER SYSTEM SET default_transaction_read_only TO on;
SELECT pg_reload_conf();
SQL
    while :; do
        # shellcheck disable=SC2311 ## one program, whose status set -e reads.
        read_only=$(old_sql <<<"SHOW default_transaction_read_only")
        [ "$read_only" != on ] || break
        tries=$((tries + 1))
        [ "$tries" -lt 50 ] || die "${DB_CONTAINER} did not become read-only."
        sleep 0.1
    done
    # shellcheck disable=SC2310 ## as above.
    old_sql >/dev/null <<'SQL' || die "could not end the other connections to ${DB_CONTAINER} (above)."
SELECT pg_terminate_backend(pid, 10000) FROM pg_stat_activity
WHERE backend_type = 'client backend' AND pid <> pg_backend_pid();
SQL
}

allow_writes() {
    # Take `stop_writes`'s setting off the old server.
    old_sql >/dev/null <<'SQL'
ALTER SYSTEM RESET default_transaction_read_only;
SELECT pg_reload_conf();
SQL
}

dump_databases() {
    # Dump each database into DUMPS, but the two every cluster is made with,
    # which hold nothing of anyone's: the comparison refuses the move if one
    # does.  A dump cut short is met by the load, before anything is deleted.
    local listed database
    # shellcheck disable=SC2311 ## one program, whose status set -e reads.
    listed=$(
        old_sql <<'SQL'
SELECT datname FROM pg_database
WHERE datallowconn AND datname NOT IN ('postgres', 'template1') ORDER BY datname COLLATE "C";
SQL
    )
    mapfile -t DATABASES <<<"$listed"
    DUMPS="${HOME}/shekel-backups/dev_postgres${RUNNING_PG_MAJOR}_$(date +%Y%m%d_%H%M%S)"
    (umask 077 && mkdir -p "$DUMPS") || die "could not make ${DUMPS}, the folder of the dumps."
    for database in "${DATABASES[@]}"; do
        log "dumping ${database} ..."
        docker exec "$DB_CONTAINER" pg_dump -U "$DB_USER" -d "$database" -Fc \
            >"${DUMPS}/${database}.dump" || die "pg_dump of ${database} failed (above)."
    done
}

# shellcheck disable=SC2329 ## invoked by `move_cluster`, which is handed its name.
load_databases() {
    # Load each dump into the new major, `move_cluster`'s <load>, making its
    # database again as the dump has it.  `--clean` is for the one the image
    # made at its first boot.  `--create` cannot load in one transaction, so
    # the first error stops the load and the whole move.
    local database
    for database in "${DATABASES[@]}"; do
        docker exec -i "$NEXT_DATABASE" pg_restore -U "$DB_USER" -d postgres \
            --create --clean --if-exists --exit-on-error <"${DUMPS}/${database}.dump" \
            || die "the dump of ${database} did not load (above)."
        # shellcheck disable=SC2310 ## one program, whose status is the branch.
        cluster_sql "$NEXT_DATABASE" "$database" <<<"ANALYZE" \
            || die "${database} could not be ANALYZEd once loaded (above)."
    done
}

# shellcheck disable=SC2329 ## invoked by the trap below.
end_run() {
    # Bring the old server back from a move that did not finish, whatever ended
    # it, on the run's own output, since a signal can land in a redirected
    # call.  A second signal is ignored, so nothing cuts this off.
    trap '' TERM INT HUP
    exec 1>&"$RUN_STDOUT" 2>&"$RUN_STDERR"
    local stage="$MOVE_STAGE"
    MOVE_STAGE=""
    case "$stage" in
        "") return 0 ;;
        moved)
            log "every database is on PostgreSQL ${PINNED_PG_MAJOR}, and its server is not up (above).  To start it:"
            log "  ${START_NEW}"
            return 0
            ;;
        *) : ;;
    esac
    log "the move to PostgreSQL ${PINNED_PG_MAJOR} did not finish; bringing ${RUNNING_PG_MAJOR} back ..."
    # shellcheck disable=SC2310 ## each returns explicit codes.
    if undo_cluster_move "$stage" && allow_writes; then
        log "PostgreSQL ${RUNNING_PG_MAJOR} is back, and nothing is lost.  Until this has moved it, do not bring"
        log "  ${DB_CONTAINER} up with docker compose: the compose file pins ${PINNED_PG_MAJOR}."
    else
        log "PostgreSQL ${RUNNING_PG_MAJOR} is NOT back as it was (above).  Its files are whole.  To start it:"
        log "  ${START_OLD}"
    fi
}

[ "$#" -eq 0 ] || die "this takes no argument (see the top of ${BASH_SOURCE[0]})."

# The container, superuser and first database, from their one home.
# shellcheck disable=SC2310,SC2311 ## two programs, whose status pipefail gives
# the branch.
named=$(stack_compose config --format json \
    | jq -er --arg service "$DB_SERVICE" '.services[$service]
        | .container_name, .environment.POSTGRES_USER, .environment.POSTGRES_DB | strings') \
    || die "could not read ${DB_SERVICE} from ${SHEKEL_DIR}/${COMPOSE_FILE} (above)."
{ read -r DB_CONTAINER && read -r DB_USER && read -r DB_NAME; } <<<"$named" \
    || die "${COMPOSE_FILE} names no container, user or database for ${DB_SERVICE}."
NEXT_DATABASE="${DB_CONTAINER}-next"
# What a person types to have the old server back as it was, or the new one up.
# `docker start` returns before the server takes connections, so the first waits
# for it, over TCP as `database_answers` does.
START_OLD="docker start ${DB_CONTAINER} && until docker exec ${DB_CONTAINER} pg_isready -q -h 127.0.0.1 -U ${DB_USER} -d ${DB_NAME}; do sleep 1; done && docker exec ${DB_CONTAINER} psql -U ${DB_USER} -d ${DB_NAME} -c 'ALTER SYSTEM RESET default_transaction_read_only' -c 'SELECT pg_reload_conf()'"
START_NEW="cd ${SHEKEL_DIR} && docker compose -f ${COMPOSE_FILE} up -d ${DB_SERVICE}"

# This run's last act makes the container again with this checkout's files
# mounted, so only the checkout it was made from may move it.
made_from=$(docker inspect --format \
    '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$DB_CONTAINER") \
    || die "there is no container ${DB_CONTAINER} to move (above)."
[ "$made_from" = "$SHEKEL_DIR" ] \
    || die "${DB_CONTAINER} was brought up from ${made_from}, not ${SHEKEL_DIR}: run that checkout's copy of this."
# shellcheck disable=SC2310 ## one program, whose status is the branch.
stack_compose pull --quiet --policy missing "$DB_SERVICE" \
    || die "could not fetch the image ${COMPOSE_FILE} pins (above).  Nothing has been changed."
ask_majors
if ! $MOVES_MAJOR; then
    log "${DB_CONTAINER} runs PostgreSQL ${RUNNING_PG_MAJOR}, the major ${COMPOSE_FILE} pins; nothing to move."
    finish_cut_off_move
    exit 0
fi

refuse_without_room
refuse_while_in_use
exec {RUN_STDOUT}>&1 {RUN_STDERR}>&2
trap end_run EXIT
# A signal ends the run as `exit` does, so the trap above runs
# (deploy/shekel-deploy.sh, where these are measured).
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP

log "moving every database of ${DB_CONTAINER} from PostgreSQL ${RUNNING_PG_MAJOR} to ${PINNED_PG_MAJOR}: read-only until it stops."
MOVE_STAGE="read-only"
stop_writes
dump_databases
move_cluster load_databases
# shellcheck disable=SC2310 ## one program, whose status is the branch.
stack_compose up --detach --no-deps --pull never --wait "$DB_SERVICE" \
    || die "PostgreSQL ${PINNED_PG_MAJOR} did not start in its place (above)."
MOVE_STAGE=""
log "${DB_CONTAINER} runs PostgreSQL ${PINNED_PG_MAJOR}, holding: ${DATABASES[*]}"
log "the dumps of ${RUNNING_PG_MAJOR} are kept in ${DUMPS}"
