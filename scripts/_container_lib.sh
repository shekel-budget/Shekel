#!/bin/bash
# Shekel Budget App -- the shell scripts' one home of what they ask a
# container: "is it running?", "does this custom-format dump decode in its
# pg_restore?", of an image, "does it hold this program?", and of a database's
# image and server, "which PostgreSQL major is each?".
# SOURCE this file; do not execute it.
#
# "Is it running?" is asked by deploy/shekel-deploy.sh of the database before
# the pre-deploy dump and of the migrate container after a failed deploy, by
# scripts/_backup_lib.sh (`require_db_container`) before every backup,
# restore and verification, and by scripts/restore.sh while it waits for the
# app container.  Each used to spell it itself, and the developer ruled it
# ONE home (plan step balance:X-dm, ruling R-BAL254).
# (scripts/build_test_db_image.py asks the converse in Python -- has it
# STOPPED, where a failed inspect is no answer -- and cannot load this.)
#
# The answer is captured and compared exactly, with no pipe.  The spelling
# it replaces, `docker inspect ... | grep -q true`, put a reader that exits
# at its first match on a pipe under the callers' pipefail -- the class that
# made shekel-deploy.sh's migration check read a listed revision as absent
# (finding BAL-618).  Here docker writes its one-line answer at once, so
# this site was never seen to fail; it left with the rest of the class.
#
# "Does the dump decode?" is asked by deploy/shekel-deploy.sh of the dump it
# has just taken, before the pin moves, and by scripts/restore.sh of a
# pre-deploy dump before it changes anything (ruling#3675): the same
# check of the same artifact, so one spelling of it.
#
# "Does the image hold this program?" is asked of the migrate service's
# entrypoint, which an image from before card step#2166 lacks, by
# deploy/shekel-deploy.sh before it moves the pin.
#
# "Which PostgreSQL major?" is asked of the image a stack's compose files pin
# and of the server it runs, by deploy/shekel-deploy.sh, which moves the data
# when they differ (deploy/_shekel_deploy_major.sh), and by its restore and
# scripts/restore.sh, which refuse then: each ends by starting the stack, and
# an image cannot open another major's files.

# The logins' provisioning script, where every compose file mounts it in the
# database's container: the image's first-boot hook, and what puts the logins
# and the owner of every object right after a dump is loaded
# (deploy/postgres/provision_roles.sh).  A path of the stack, not a setting.
# shellcheck disable=SC2034 # read by the scripts that source this file
PROVISION_ROLES="/docker-entrypoint-initdb.d/10-provision-roles.sh"

# 0 when docker reports the named container running; 1 when it reports it
# stopped, cannot find it, or cannot be asked.
container_running() {
    local container="$1" running
    running=$(docker inspect --format '{{.State.Running}}' "${container}" 2>/dev/null) || return 1
    [ "${running}" = true ]
}

# 0 when the file, a custom-format archive (pg_dump -Fc), decodes end to end
# in the named container's pg_restore; 1 when it does not, or docker cannot
# run it there.  The tool is the container's, so it is the server's major.
#
# `pg_restore -f /dev/null`, NOT `pg_restore -l`.  Measured 2026-08-08 on a
# real 1.1 MB archive: -l reads only the table of contents, which lives in
# the first ~8 KB, so archives truncated at 50% and even 99% PASS it.
# Restoring one of those after `--clean` empties the database and then
# stops.  -f decodes every data block, which is the -Fc analogue of the gzip
# integrity decode `_backup_lib.sh:validate_backup_artifact` does for the
# nightly backups.
dump_decodes() {
    local container="$1" file="$2"
    docker exec -i "${container}" pg_restore -f /dev/null <"${file}" >/dev/null 2>&1
}

# 0 when the image holds an executable file at the path; 1 when it does not.
# Any other status is docker's own (125 from the daemon, 126 or 127 for the
# shell) and answers nothing, so a caller never reads it as either.
#
# Run with the image's entrypoint replaced, so nothing boots.  An image the
# machine does not hold is docker's own refusal, never a pull, which would wait
# on a registry with no limit.
image_holds_program() {
    local ref="$1" path="$2"
    docker run --rm --pull never --entrypoint /bin/sh "${ref}" -c "test -x '${path}'"
}

# compare_pg_majors IMAGE CONTAINER USER: set PINNED_PG_MAJOR to the
# PostgreSQL major the image holds, its PG_MAJOR, and RUNNING_PG_MAJOR to that
# of the server running in the container; 1, having said why on stderr, when
# either cannot be read.  Both are measured, never taken from an image's tag.
PINNED_PG_MAJOR=""
RUNNING_PG_MAJOR=""
compare_pg_majors() {
    local image="$1" container="$2" user="$3" environment version
    local names_major=$'\nPG_MAJOR=([0-9]+)\n'
    PINNED_PG_MAJOR=""
    RUNNING_PG_MAJOR=""
    environment=$(docker image inspect \
        --format '{{range .Config.Env}}{{println .}}{{end}}' "${image}") || return 1
    if ! [[ $'\n'"${environment}"$'\n' =~ $names_major ]]; then
        echo "the image ${image} names no PostgreSQL major (PG_MAJOR) in its environment" >&2
        return 1
    fi
    PINNED_PG_MAJOR="${BASH_REMATCH[1]}"
    version=$(docker exec "${container}" psql -U "${user}" -d postgres --no-psqlrc -tAc \
        "SHOW server_version_num") || return 1
    # The number is the major followed by four digits: 180006 is 18.6.
    if ! [[ "${version}" =~ ^([0-9]+)[0-9]{4}$ ]]; then
        echo "${container}'s server gave '${version}' as its server_version_num" >&2
        return 1
    fi
    # shellcheck disable=SC2034 # an output of this function, as PINNED_PG_MAJOR is, read by the scripts that source this file
    RUNNING_PG_MAJOR="${BASH_REMATCH[1]}"
}
