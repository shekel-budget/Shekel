#!/bin/bash
# Shekel Budget App -- Database Restore
#
# Restores the Shekel database from one of two artifacts, told apart by name:
#
#   * a NIGHTLY BACKUP backup.sh made (.sql.gz, or .sql.gz.gpg): plain SQL
#     of the app's schemas, taken --no-owner --no-privileges;
#   * a PRE-DEPLOY DUMP deploy/shekel-deploy.sh took (.dump): pg_dump -Fc of
#     the whole database, its owners and grants included, the restore point
#     a failed release's rollback goes back to (runbook 2.3,
#     ruling#3675).
#
# Restore sequence:
#     1. VALIDATE the artifact end-to-end -- nothing destructive happens
#        until it proves restorable (polyglot audit 2026-06-12, OPS/SH-01:
#        the previous sequence dropped the production database before
#        reading a single byte, so a wrong passphrase or truncated file left
#        an empty DB with no recovery path).  A nightly backup must decrypt,
#        pass a gzip integrity decode and be non-empty; a pre-deploy dump
#        must decode end to end in the database container's pg_restore, the
#        check shekel-deploy made of it when it took it
#     2. Take a pre-restore SAFETY DUMP of the current database
#     3. Stop the application container (if running)
#     4. Terminate existing database connections
#     5. A nightly backup: drop and recreate the database with schemas.  A
#        pre-deploy dump: nothing here; step 6 drops inside its transaction
#     6. Restore.  A nightly backup: via psql --single-transaction.  A
#        pre-deploy dump: in ONE transaction that first drops the app's
#        schemas with everything in them and then restores the dump into
#        them, so nothing the dump lacks survives there (a table a failed
#        release's migration added: finding#3674), and a restore that
#        fails part way changes nothing
#     7. Hand every restored object to the owner login, shekel_owner, with
#        the database container's provisioning script: a nightly backup is
#        taken --no-owner --no-privileges (backup.sh), so the restore makes
#        each object the superuser's, which the owner's deploy cannot
#        change, and a pre-deploy dump taken before the owner login existed
#        names the superuser as each one's owner
#     8. Start the app the way docker compose made it, read from the app
#        container's own labels: the start runs the deploy in the migrate
#        service first (the migrations, the web login's grants), while the
#        app is still stopped (ruling#3534)
#     9. Verify the restore with basic sanity checks
#
# The app's compose project, the provisioning script and the safety dump's
# directory (BACKUP_LOCAL_DIR) are checked before the confirmation, so before
# anything is changed.  If anything fails once the restore has begun,
# the script prints the state it left and how to recover from it or finish:
# the safety dump while a nightly restore is incomplete, the restore again
# when a pre-deploy dump's transaction rolled back, the step to run once it
# is restored.
#
# Step 8 starts the image .env pins, so a rollback puts the pin back on the
# previous release's digest BEFORE this script runs, never after: the failed
# release's image must never start on the restored database (runbook 2.3).
#
# Usage:
#     ./scripts/restore.sh <backup_file>
#     ./scripts/restore.sh --skip-confirm <backup_file>
#
# Options:
#     --skip-confirm      Skip the interactive confirmation prompt
#     --skip-safety-dump  Proceed without the pre-restore safety dump (for the
#                         disaster case where the current database is already
#                         lost/unreadable and the dump step itself fails)
#     --help              Show this help message
#
# Exit codes:
#     0   Restore completed successfully
#     1   Fatal error (missing file, validation failure, restore failure)

set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/_backup_lib.sh"

# ── Configuration ────────────────────────────────────────────────

DB_CONTAINER="${DB_CONTAINER:-shekel-prod-db}"
APP_CONTAINER="${APP_CONTAINER:-shekel-prod-app}"
PGUSER="${PGUSER:-shekel_user}"
PGDATABASE="${PGDATABASE:-shekel}"
BACKUP_ENCRYPTION_PASSPHRASE="${BACKUP_ENCRYPTION_PASSPHRASE:-}"
BACKUP_LOCAL_DIR="${BACKUP_LOCAL_DIR:-/var/backups/shekel}"

# The hand-over of every object to the owner: the database container's
# provisioning script (PROVISION_ROLES, _container_lib.sh), run there.
# POSTGRES_DB names the database it hands over, the one this script restores.
HAND_OVER=(docker exec --env "POSTGRES_DB=${PGDATABASE}" "${DB_CONTAINER}" "${PROVISION_ROLES}")

# How far the restore has gone, which the exit trap's guidance reads:
# empty until the restore begins: dropped once a nightly restore's DROP
# DATABASE runs, transaction once a pre-deploy dump's transaction does;
# then restored, handed-over and started.
RESTORE_STAGE=""
SAFETY_DUMP_PATH=""

# The artifact, and which of the two kinds it is (the header): nightly or
# predeploy, set by main from the file's name.
BACKUP_FILE=""
BACKUP_KIND=""

# The docker compose command that made the app container, without its
# subcommand, and the start this script runs with it, both built from the
# container's own labels by read_app_stack.  Empty when there is no app
# container.
APP_COMPOSE=()
APP_START=()

# With no app container there is no compose start, and so no deploy:
# pending migrations are a host run, as the owner (ruling#3608).
HOST_MIGRATION_ADVICE="Run 'flask db upgrade' from the checkout, with .env's DATABASE_URL naming the owner login, shekel_owner (ruling#3608), to apply any pending migrations"

# ── Functions ────────────────────────────────────────────────────

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS] <backup_file>

Restore the Shekel database from a backup file.

This will:
    1. Validate the backup artifact (decrypt + integrity, or a pre-deploy
       dump's end-to-end decode) BEFORE any destructive step
    2. Take a pre-restore safety dump of the current database
    3. Stop the application container (if running)
    4. Restore.  A nightly backup: drop and recreate the database, then
       restore it.  A pre-deploy dump: in ONE transaction, drop the app's
       schemas and restore the dump into them
    5. Hand every restored object to the owner login, shekel_owner
    6. Start the app the way docker compose made it, which runs the
       deploy (the migrations, the web login's grants) first, with the
       image .env pins: in a rollback, put the pin back first
    7. Verify the restore

Arguments:
    backup_file     Path to a nightly backup (.sql.gz or .sql.gz.gpg), or
                    to a pre-deploy dump shekel-deploy took (.dump)

Options:
    --skip-confirm      Skip the interactive confirmation prompt
    --skip-safety-dump  Proceed without the pre-restore safety dump
    --help              Show this help message

Environment Variables:
    DB_CONTAINER                  Docker container name for PostgreSQL
    APP_CONTAINER                 Docker container name for the app; its
                                  compose labels name the stack it is
                                  started from
    PGUSER                        PostgreSQL user
    PGDATABASE                    PostgreSQL database name
    BACKUP_ENCRYPTION_PASSPHRASE  GPG passphrase (required for .gpg files)
    BACKUP_LOCAL_DIR              Where the safety dump is written (default:
                                  /var/backups/shekel); a directory this
                                  user cannot write is refused first
EOF
}

recovery_guidance() {
    # The exit trap.  Once the restore has begun, a failure leaves a state
    # the operator must be told, with the way back or forward
    # (OPS/SH-01: the script once died under set -e leaving an empty
    # database and no instructions).  An EXIT trap, because bash runs no ERR
    # trap inside a function without errtrace, and every step here runs
    # inside main: the ERR trap this replaced never ran.  With errtrace it
    # would run again for each pipeline subshell a failure passes through,
    # as in restore_backup's (both measured 2026-11-12).  The exit trap runs
    # once, in this shell, and the script still exits with its own status.
    local status=$?
    local headline
    if [[ ${status} -eq 0 ]]; then
        return 0
    fi
    case "${RESTORE_STAGE}" in
        dropped) headline="RESTORE FAILED INSIDE THE DESTRUCTIVE WINDOW" ;;
        transaction) headline="RESTORE FAILED, AND ITS TRANSACTION ROLLED BACK" ;;
        restored) headline="RESTORED, BUT NOT HANDED TO THE OWNER" ;;
        handed-over) headline="RESTORED, BUT THE APP DID NOT START" ;;
        *) return 0 ;;
    esac
    {
        echo ""
        echo "============================================================"
        echo "  ${headline}"
        echo "============================================================"
        case "${RESTORE_STAGE}" in
            dropped)
                echo "  The database '${PGDATABASE}' was dropped and may be empty"
                echo "  or partially restored."
                if [[ -n "${SAFETY_DUMP_PATH}" ]]; then
                    echo "  A pre-restore safety dump of the PREVIOUS state exists:"
                    echo "      ${SAFETY_DUMP_PATH}"
                    echo "  Recover it with:"
                    print_command "$0" --skip-safety-dump "${SAFETY_DUMP_PATH}"
                else
                    echo "  No safety dump was taken (--skip-safety-dump was set)."
                    echo "  Recover from the most recent nightly backup."
                fi
                echo "  The app container was left STOPPED on purpose."
                ;;
            transaction)
                echo "  The pre-deploy dump is restored in ONE transaction, which a"
                echo "  failure before its COMMIT rolls back whole: '${PGDATABASE}' is"
                echo "  as it was before the restore.  Only a connection lost during"
                echo "  the COMMIT itself, which the error above would name, leaves"
                echo "  that unknown.  The app container was left STOPPED on purpose."
                echo "  Put right what stopped the restore (its error is above), then"
                echo "  run the same command again, with the same settings and dump:"
                echo "      ${BACKUP_FILE}"
                ;;
            restored)
                if [[ "${BACKUP_KIND}" == predeploy ]]; then
                    echo "  The pre-deploy dump is restored into '${PGDATABASE}', with"
                    echo "  the owners and grants it holds, but not handed to the owner:"
                    echo "  an object a dump from before the owner login gives the"
                    echo "  superuser is still the superuser's, which the owner's deploy"
                    echo "  cannot change.  The app was not started.  Put right"
                else
                    echo "  The backup is restored into '${PGDATABASE}', but every object"
                    echo "  in it is still the superuser's and the web login holds no"
                    echo "  grant on any: the owner's deploy cannot change them, and the"
                    echo "  app cannot read them.  The app was not started.  Put right"
                fi
                echo "  what stopped the hand-over (its error is above), then finish"
                echo "  with the hand-over and the start:"
                print_command "${HAND_OVER[@]}"
                if [[ ${#APP_START[@]} -gt 0 ]]; then
                    print_command "${APP_START[@]}"
                else
                    echo "  ${HOST_MIGRATION_ADVICE}."
                fi
                ;;
            handed-over)
                echo "  The backup is restored into '${PGDATABASE}' and handed to the"
                echo "  owner, but the start failed: the deploy it runs first, in the"
                echo "  migrate service, or the app itself.  Read why, then start it"
                echo "  again:"
                print_command "${APP_COMPOSE[@]}" logs
                print_command "${APP_START[@]}"
                ;;
        esac
        echo "============================================================"
    } >&2
}
trap recovery_guidance EXIT

check_prerequisites() {
    # Everything the restore needs after its drop is checked here, before
    # the artifact's validation and the safety dump, so a restore never
    # drops a database it then cannot hand over or bring the app back to.
    # shellcheck disable=SC2310 # require_db_container is a boolean predicate (explicit if-not/return 1, no internal set -e reliance); the trailing || exit 1 is the intended abort on failure
    require_db_container "${DB_CONTAINER}" || exit 1

    # A stack from before step#2166 has no provisioning script to hand the
    # restored objects over with.  A file, as well as executable: a
    # directory passes -x.
    # shellcheck disable=SC2016 # the single quotes are deliberate: $1 is the container shell's parameter, expanded there
    if ! docker exec "${DB_CONTAINER}" sh -c 'test -f "$1" && test -x "$1"' sh "${PROVISION_ROLES}"; then
        log "ERROR" "Database container '${DB_CONTAINER}' holds no executable ${PROVISION_ROLES}."
        log "ERROR" "Its compose files predate the database owner login (step#2166), so a restore"
        log "ERROR" "could not hand the restored objects to it.  Restore with the scripts/restore.sh"
        log "ERROR" "of the release those files came from.  Nothing has been changed."
        exit 1
    fi

    read_app_stack
    refuse_another_major
}

app_container_exists() {
    # Check if the app container exists (may or may not be running).
    docker inspect "${APP_CONTAINER}" &>/dev/null
}

read_app_stack() {
    # Fill APP_COMPOSE and APP_START from the app container's own compose
    # labels (compose_project_of, _backup_lib.sh), so the start brings back
    # the stack this script stopped.  A label missing, or a project that no
    # longer parses, would fail the start after the restore: refused now,
    # before anything is changed.
    # shellcheck disable=SC2310 # app_container_exists is a boolean predicate (docker inspect &>/dev/null); the container-absent non-zero status IS its intended return, not an error to abort on
    if ! app_container_exists; then
        return 0
    fi
    # shellcheck disable=SC2310 # compose_project_of returns explicit codes (the backup library's errexit discipline); this if IS its refusal
    if ! compose_project_of "App container" "${APP_CONTAINER}"; then
        log "ERROR" "Nothing has been changed."
        exit 1
    fi
    APP_COMPOSE=("${COMPOSE_COMMAND[@]}")
    # --pull never: the restore brings back the image it stopped, never a
    # newer one a moving tag names (the base file's :latest is
    # pull_policy: always), and needs no registry to do it.
    APP_START=("${APP_COMPOSE[@]}" up --pull never -d "${COMPOSE_SERVICE}")
}

refuse_another_major() {
    # The start makes the database's container again when the app's compose
    # files pin another image than it runs, and an image cannot open another
    # PostgreSQL major's files: the restored database would never come up.
    # That is how a deploy whose move to a new major failed leaves the stack
    # (deploy/_shekel_deploy_major.sh), so it is asked before anything is
    # changed.  With no app container this script starts nothing, so there is
    # nothing to ask.
    if [[ "${#APP_COMPOSE[@]}" -eq 0 ]]; then
        return 0
    fi
    local service image
    # shellcheck disable=SC2310 # compare_pg_majors returns explicit codes; this if IS its refusal
    if ! service=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' "${DB_CONTAINER}") \
        || ! image=$("${APP_COMPOSE[@]}" config --images "${service:?no com.docker.compose.service label}") \
        || ! compare_pg_majors "${image}" "${DB_CONTAINER}" "${PGUSER}"; then
        log "ERROR" "Could not tell the PostgreSQL major the compose files pin from the one '${DB_CONTAINER}'"
        log "ERROR" "runs (the error is above).  Nothing has been changed."
        exit 1
    fi
    if [[ "${PINNED_PG_MAJOR}" != "${RUNNING_PG_MAJOR}" ]]; then
        log "ERROR" "'${DB_CONTAINER}' runs PostgreSQL ${RUNNING_PG_MAJOR}, and the app's compose files pin ${PINNED_PG_MAJOR}, which"
        log "ERROR" "cannot open ${RUNNING_PG_MAJOR}'s files: the start after this restore would bring no database"
        log "ERROR" "up.  Put the files that pin ${RUNNING_PG_MAJOR} back, then run this again.  Nothing has been"
        log "ERROR" "changed."
        exit 1
    fi
}

confirm_restore() {
    # Interactive confirmation with default No.
    echo ""
    echo "============================================================"
    echo "  WARNING: This will REPLACE ALL DATA in the Shekel database"
    echo "============================================================"
    echo ""
    echo "  Backup file:  ${BACKUP_FILE}"
    echo "  Database:     ${PGDATABASE}"
    echo "  DB container: ${DB_CONTAINER}"
    echo ""
    read -r -p "  Are you sure you want to continue? [y/N] " response
    case "${response}" in
        [yY][eE][sS] | [yY])
            log "INFO" "Restore confirmed by user"
            ;;
        *)
            log "INFO" "Restore cancelled by user"
            exit 0
            ;;
    esac
}

check_safety_dump_dir() {
    # The safety dump's directory, made when it is missing and refused when
    # this user cannot write it, before the operator is asked to confirm
    # anything (finding#4251).  The default is the one backup.sh writes,
    # root's on a host where root runs the backups, so a restore typed there
    # as another user without BACKUP_LOCAL_DIR meets this.
    if mkdir -p "${BACKUP_LOCAL_DIR}" && [[ -w "${BACKUP_LOCAL_DIR}" && -x "${BACKUP_LOCAL_DIR}" ]]; then
        return 0
    fi
    refuse_safety_dump_dir
}

refuse_safety_dump_dir() {
    # The fault is the directory, so the way on is another directory, never
    # --skip-safety-dump: that flag is for a database that is already lost.
    # Both callers run before stop_app, so nothing has been changed.
    log "ERROR" "The safety dump cannot be written in ${BACKUP_LOCAL_DIR}."
    log "ERROR" "Set BACKUP_LOCAL_DIR to a directory this user can write, with room for a dump"
    log "ERROR" "of the database, and run this again.  Nothing has been changed."
    exit 1
}

take_safety_dump() {
    # Dump the CURRENT database before destroying it, into the directory
    # check_safety_dump_dir passed. Temp-file + rename, same partial-file
    # discipline as backup.sh.
    local ts
    ts="$(date +%Y%m%d_%H%M%S)"
    local dump_path="${BACKUP_LOCAL_DIR}/pre_restore_safety_${ts}.sql.gz"
    local tmp_path="${dump_path}.tmp"

    log "INFO" "Taking pre-restore safety dump: ${dump_path}"
    # shellcheck disable=SC2046 # word splitting of the --schema flags is intended
    # shellcheck disable=SC2310,SC2311,SC2312 # shekel_pg_dump_schema_flags only printfs a static schema array, so it cannot meaningfully fail; its return value carries no error to mask in this if-condition
    if ! docker exec "${DB_CONTAINER}" pg_dump \
        -U "${PGUSER}" -d "${PGDATABASE}" \
        --clean --if-exists --no-owner --no-privileges \
        $(shekel_pg_dump_schema_flags) \
        | gzip >"${tmp_path}"; then
        # gzip's end failed: the file could not be written (a full disk), and
        # its error is above.  pg_dump's end may have failed with it, cut off.
        local write_status="${PIPESTATUS[1]}"
        rm -f "${tmp_path}"
        if [[ "${write_status}" -ne 0 ]]; then
            refuse_safety_dump_dir
        fi
        log "ERROR" "Pre-restore safety dump FAILED. If the current database is"
        log "ERROR" "already lost (the disaster-recovery case), re-run with"
        log "ERROR" "--skip-safety-dump. Refusing to drop the database otherwise."
        exit 1
    fi
    if [[ ! -s "${tmp_path}" ]]; then
        rm -f "${tmp_path}"
        log "ERROR" "Pre-restore safety dump is empty; refusing to proceed."
        exit 1
    fi
    mv "${tmp_path}" "${dump_path}"
    SAFETY_DUMP_PATH="${dump_path}"
    log "INFO" "Safety dump complete: ${dump_path}"
}

stop_app() {
    # Stop the app container if it exists and is running.
    # shellcheck disable=SC2310 # app_container_exists is a boolean predicate (docker inspect &>/dev/null); the container-absent non-zero status IS its intended return, not an error to abort on
    if app_container_exists; then
        log "INFO" "Stopping application container: ${APP_CONTAINER}"
        docker stop "${APP_CONTAINER}" 2>/dev/null || true
        log "INFO" "Application container stopped"
    else
        log "INFO" "Application container '${APP_CONTAINER}' not found (dev mode); skipping stop"
    fi
}

validate_predeploy_dump() {
    # The OPS/SH-01 gate for a pre-deploy dump: it decodes end to end in the
    # database container's pg_restore (dump_decodes, _container_lib.sh, the
    # check shekel-deploy made of it when it took it) BEFORE anything is
    # stopped or changed.  An empty file fails it too.
    local file="$1"
    # shellcheck disable=SC2310 # dump_decodes is a boolean predicate (one docker exec, its status the answer); this if IS the OPS/SH-01 refusal
    if ! dump_decodes "${DB_CONTAINER}" "${file}"; then
        log "ERROR" "Pre-deploy dump does not decode end to end in ${DB_CONTAINER}'s pg_restore,"
        log "ERROR" "so it is truncated, corrupt or not a pg_dump -Fc archive: ${file}"
        return 1
    fi
    log "INFO" "Pre-deploy dump validated: ${file} (decoded end to end)"
    return 0
}

terminate_connections() {
    # Terminate existing connections to the target database, so none holds
    # a lock the restore's drop waits on, or the database it drops.
    docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d postgres -c \
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${PGDATABASE}' AND pid <> pg_backend_pid();" \
        >/dev/null 2>&1 || true
}

drop_and_recreate_database() {
    log "INFO" "Dropping and recreating database: ${PGDATABASE}"
    RESTORE_STAGE=dropped

    # Drop and recreate the database: the superuser's, like every object the
    # restore then makes in it, until hand_over_to_owner gives it all to the
    # owner.
    docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d postgres --quiet -c \
        "DROP DATABASE IF EXISTS ${PGDATABASE};"
    docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d postgres --quiet -c \
        "CREATE DATABASE ${PGDATABASE} OWNER ${PGUSER};"

    # Recreate schemas (shared SHEKEL_APP_SCHEMAS list -- OPS/SH-06). The
    # pg_dump --clean output includes DROP/CREATE for tables within schemas,
    # but the schemas themselves must exist first for the restore to succeed.
    # shellcheck disable=SC2311,SC2312 # shekel_create_schema_sql only printfs static CREATE SCHEMA statements, so it cannot meaningfully fail; there is no inner return value worth surfacing here
    docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d "${PGDATABASE}" --quiet -c \
        "$(shekel_create_schema_sql)"

    log "INFO" "Database recreated with schemas"
}

restore_backup() {
    local backup_file="$1"

    log "INFO" "Restoring from: ${backup_file}"
    # backup_stream handles .gpg decryption (passphrase via fd, never argv)
    # and gzip decompression for both artifact shapes (OPS/SH-06: the
    # pipeline previously existed twice here and once in verify_backup.sh).
    backup_stream "${backup_file}" \
        | docker exec -i "${DB_CONTAINER}" psql -U "${PGUSER}" -d "${PGDATABASE}" \
            --quiet --single-transaction --set ON_ERROR_STOP=1 --output /dev/null

    log "INFO" "Database restore complete"
    RESTORE_STAGE=restored
}

predeploy_restore_sql() {
    # Print the SQL that restores the pre-deploy dump FILE in one
    # transaction: BEGIN; the app's schemas dropped with everything in them;
    # the dump as pg_restore --clean --if-exists writes it; then COMMIT, and
    # only once pg_restore has written the whole archive and exited 0.  A
    # stream cut short therefore ends with no COMMIT, and the server rolls
    # the transaction back when psql disconnects.  (psql's own
    # --single-transaction would not do: it sends COMMIT at the end of its
    # input however the input ended, so a truncated stream would commit
    # whatever came before.)
    #
    # The schemas are SHEKEL_APP_SCHEMAS (_backup_lib.sh), their one home.
    # public is not among them: every database holds it, the dump does not
    # make it, and --clean drops and makes again what the dump holds there
    # (alembic_version).  The dump's own --clean drops then find nothing in
    # the app's schemas and pass by IF EXISTS.  The drop's NOTICE names
    # every object it cascades to, about 120 lines in production, so the
    # transaction raises the floor to WARNING first, as the dump's own SQL
    # does near its top.
    local file="$1" schemas
    printf -v schemas '%s, ' "${SHEKEL_APP_SCHEMAS[@]}"
    printf 'BEGIN;\nSET LOCAL client_min_messages = warning;\nDROP SCHEMA IF EXISTS %s CASCADE;\n' \
        "${schemas%, }"
    if ! docker exec -i "${DB_CONTAINER}" pg_restore --clean --if-exists --file - <"${file}"; then
        return 1
    fi
    printf 'COMMIT;\n'
}

restore_predeploy_dump() {
    # A pre-deploy dump, restored in ONE transaction that first drops the
    # app's schemas (predeploy_restore_sql).  pg_restore --clean drops only
    # what the archive holds, so a table a failed release's committed
    # migration added stopped the dump's own DROP SCHEMA and the restore
    # refused (finding#3674); dropped first, nothing the dump lacks
    # survives in them (ruling#3675).  The dump holds its owners and
    # grants, which the superuser running it can give.
    local file="$1"
    log "INFO" "Restoring the pre-deploy dump in one transaction: ${file}"
    RESTORE_STAGE=transaction
    predeploy_restore_sql "${file}" \
        | docker exec -i "${DB_CONTAINER}" psql -U "${PGUSER}" -d "${PGDATABASE}" \
            --quiet --set ON_ERROR_STOP=1 --output /dev/null

    log "INFO" "Database restore complete"
    RESTORE_STAGE=restored
}

hand_over_to_owner() {
    # A nightly backup is taken --no-owner --no-privileges (backup.sh), so
    # every object the restore made is the superuser's and holds no grant,
    # schema public among them, which the backup drops and makes again.  A
    # pre-deploy dump gives each object the owner it names, the superuser
    # in one taken before the owner login existed.  The database container's
    # provisioning script, the caller its header names for this case, hands
    # each one to the owner, shekel_owner, and gives public back to
    # pg_database_owner, as a fresh database has it; the owner's deploy (the
    # start below) then grants the web login.
    log "INFO" "Handing the restored database to the owner login: ${PROVISION_ROLES}"
    "${HAND_OVER[@]}"
    RESTORE_STAGE=handed-over
    log "INFO" "Restored database handed to the owner login"
}

start_app() {
    # Bring the app back the way docker compose made it (read_app_stack).
    # The up runs the deploy in the migrate service first, the migrations
    # and then the web login's grants on the restored objects, and starts
    # the app only once that exits 0 (ruling#3534), so the app never
    # serves a database its code is ahead of.  A plain docker start runs no
    # deploy (task#3421).
    if [[ ${#APP_START[@]} -eq 0 ]]; then
        log "INFO" "Application container '${APP_CONTAINER}' not found (dev mode)"
        log "INFO" "${HOST_MIGRATION_ADVICE}"
        RESTORE_STAGE=started
        return 0
    fi

    log "INFO" "Starting the application through docker compose (the deploy runs first):"
    print_command "${APP_START[@]}"
    "${APP_START[@]}"
    RESTORE_STAGE=started

    # Wait for the container to be ready.
    local retries=30
    while [[ ${retries} -gt 0 ]]; do
        # Check for a health check first.
        local health
        health=$(docker inspect --format='{{.State.Health.Status}}' "${APP_CONTAINER}" 2>/dev/null || echo "none")
        if [[ "${health}" == "healthy" ]]; then
            log "INFO" "Application container is healthy"
            return 0
        fi

        # If no health check, just check if it's running: the shell scripts'
        # one running-check (plan step balance:X-dm, ruling R-BAL254), which
        # _backup_lib.sh loads.
        # shellcheck disable=SC2310 # container_running is a boolean predicate (one captured docker inspect); its 0/1 is exactly what this if tests.
        if [[ "${health}" == "none" ]] && container_running "${APP_CONTAINER}"; then
            # Give the entrypoint a moment to finish initialization.
            sleep 3
            log "INFO" "Application container is running"
            return 0
        fi

        # Container might still be starting.
        sleep 2
        retries=$((retries - 1))
    done

    log "WARNING" "Application container did not become ready within 60s"
    log "WARNING" "Check logs: docker logs ${APP_CONTAINER}"
}

verify_restore() {
    # Quick sanity checks against the restored database. Each query's failure
    # is surfaced, not masked (OPS/SH-17: 2>/dev/null previously turned a
    # psql failure into a blank interpolated into a 'Verification:' line).
    log "INFO" "Running post-restore verification..."

    local user_count
    if ! user_count=$(docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d "${PGDATABASE}" -t -c \
        "SELECT COUNT(*) FROM auth.users;" | tr -d ' '); then
        log "ERROR" "Verification query failed: auth.users count"
        return 1
    fi
    if [[ -z "${user_count}" || "${user_count}" -eq 0 ]]; then
        log "WARNING" "No users found in the restored database. Verify the backup file."
    else
        log "INFO" "Verification: ${user_count} user(s) found in restored database"
    fi

    local period_count
    if ! period_count=$(docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d "${PGDATABASE}" -t -c \
        "SELECT COUNT(*) FROM budget.pay_periods;" | tr -d ' '); then
        log "ERROR" "Verification query failed: budget.pay_periods count"
        return 1
    fi
    log "INFO" "Verification: ${period_count} pay period(s) in restored database"

    # The app's schemas, from their one home (SHEKEL_APP_SCHEMAS), quoted
    # for the IN list.
    local table_count schemas
    printf -v schemas "'%s'," "${SHEKEL_APP_SCHEMAS[@]}"
    if ! table_count=$(docker exec "${DB_CONTAINER}" psql -U "${PGUSER}" -d "${PGDATABASE}" -t -c \
        "SELECT COUNT(*) FROM information_schema.tables
         WHERE table_schema IN (${schemas%,});" | tr -d ' '); then
        log "ERROR" "Verification query failed: table count"
        return 1
    fi
    log "INFO" "Verification: ${table_count} table(s) across all schemas"
}

# ── Main ─────────────────────────────────────────────────────────

main() {
    local skip_confirm=false
    local skip_safety_dump=false
    local backup_file=""

    # Parse command-line arguments.
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --skip-confirm)
                skip_confirm=true
                shift
                ;;
            --skip-safety-dump)
                skip_safety_dump=true
                shift
                ;;
            --help)
                usage
                exit 0
                ;;
            -*)
                log "ERROR" "Unknown option: $1"
                usage
                exit 1
                ;;
            *)
                backup_file="$1"
                shift
                ;;
        esac
    done

    if [[ -z "${backup_file}" ]]; then
        log "ERROR" "No backup file specified"
        usage
        exit 1
    fi

    if [[ ! -f "${backup_file}" ]]; then
        log "ERROR" "Backup file not found: ${backup_file}"
        exit 1
    fi

    BACKUP_FILE="${backup_file}"
    # shekel-deploy names every dump it takes .dump; backup.sh names its
    # backups .sql.gz or .sql.gz.gpg.
    case "${backup_file}" in
        *.dump) BACKUP_KIND=predeploy ;;
        *) BACKUP_KIND=nightly ;;
    esac

    check_prerequisites
    if [[ "${skip_safety_dump}" == false ]]; then
        check_safety_dump_dir
    fi
    # The OPS/SH-01 gate: prove the artifact restorable BEFORE anything
    # destructive runs.
    if [[ "${BACKUP_KIND}" == predeploy ]]; then
        # shellcheck disable=SC2310 # validate_predeploy_dump returns explicit codes; the trailing || exit 1 IS the OPS/SH-01 abort-before-destructive gate
        validate_predeploy_dump "${backup_file}" || exit 1
    else
        # shellcheck disable=SC2310 # require_passphrase_for is a boolean predicate (explicit return 1, no internal set -e reliance); the trailing || exit 1 is the intended abort on failure
        require_passphrase_for "${backup_file}" "${BACKUP_ENCRYPTION_PASSPHRASE}" || exit 1
        # shellcheck disable=SC2310 # validate_backup_artifact returns explicit codes (subshell-local set -o pipefail so pipe failures reach the caller without errexit); the trailing || exit 1 IS the OPS/SH-01 abort-before-destructive gate
        validate_backup_artifact "${backup_file}" || exit 1
    fi

    # Confirmation prompt (default: No).
    if [[ "${skip_confirm}" == false ]]; then
        confirm_restore
    fi

    if [[ "${skip_safety_dump}" == false ]]; then
        take_safety_dump
    else
        log "WARNING" "Pre-restore safety dump SKIPPED (--skip-safety-dump)"
    fi

    stop_app
    terminate_connections
    if [[ "${BACKUP_KIND}" == predeploy ]]; then
        restore_predeploy_dump "${backup_file}"
    else
        drop_and_recreate_database
        restore_backup "${backup_file}"
    fi
    hand_over_to_owner
    start_app
    verify_restore

    log "INFO" "Restore complete."
    if [[ -n "${SAFETY_DUMP_PATH}" ]]; then
        log "INFO" "Pre-restore safety dump retained at: ${SAFETY_DUMP_PATH}"
        log "INFO" "(delete it once the restored state is confirmed good)"
    fi
    # shellcheck disable=SC2310 # app_container_exists is a boolean predicate (docker inspect &>/dev/null); the container-absent non-zero status IS its intended return, not an error to abort on
    if app_container_exists; then
        log "INFO" "Review the application at http://localhost:5000 to verify."
    else
        log "INFO" "Run 'flask run' and verify the application manually."
    fi
}

main "$@"
