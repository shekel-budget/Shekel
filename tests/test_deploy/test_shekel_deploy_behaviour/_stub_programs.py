"""The stub programs a stack puts where its settings name them, moved whole from ``_helpers.py``
so neither module passes the 1,000-line rule (ruling#3544): ``docker`` and ``pacman``, each
scripted per run by the answers file beside it.  The database's containers and volumes are
``_stub_database``'s, which this ``docker`` asks first.
"""

from __future__ import annotations

import pathlib
import textwrap

from tests.test_deploy._stub_database import FAKE_DATABASE, write_fake_database


#: What a readable ``pg_dump -Fc`` archive starts with.  The stub writes it and
#: the stub's ``pg_restore -l`` requires it, so "the dump is validated before
#: it is renamed into place" becomes an observable fact rather than a claim.
#: An archive the stub writes is ``PGDMP-FAKE|<stamp>|payload|ENDOFARCHIVE``:
#: the revision ``alembic_version`` held when it was dumped, which its
#: ``pg_restore`` of that table's rows prints (:func:`_fake_dump`).
_DUMP_MAGIC = "PGDMP-FAKE"


#: The terminator only a COMPLETE archive carries.
_DUMP_END = "ENDOFARCHIVE"


#: The file beside the stub ``docker`` that holds its scripted answers, one ``export FAKE_*=``
#: line each, written by :meth:`_Stack.run` before each run.
_FAKE_ANSWERS = "fake_answers.sh"


def _write_fake_docker(bin_dir: pathlib.Path) -> None:
    """Install a scripted ``docker`` stub onto a PATH directory.

    Args:
        bin_dir: Directory placed first on ``PATH`` for the run.
    """
    write_fake_database(bin_dir)
    stub = bin_dir / "docker"
    stub.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        # Scripted stand-in for the docker CLI.  Every invocation is logged so
        # the test can assert ORDER; behaviour is driven by FAKE_* variables,
        # read from the file beside it, since the deploy hands the programs it
        # runs none of its caller's environment.  The environment it was handed
        # is logged first, two lines a call, its variables' names and then
        # PATH's and HOME's values, before that file adds to it.
        {{
            env -0 | tr '\\0' '\\n' | grep -o '^[^=]*=' | tr -d '=' | LC_ALL=C sort | tr '\\n' ' '
            printf '\\nPATH=%s HOME=%s\\n' "${{PATH-}}" "${{HOME-}}"
        }} >>"${{BASH_SOURCE[0]%/*}}/../docker-env.log"
        . "${{BASH_SOURCE[0]%/*}}/{_FAKE_ANSWERS}"
        # `compose config` reads the compose files and starts nothing, so it is
        # logged apart: a line that begins `compose` can start a container.
        # The deploy asks `compose config --services` and `--images app` in the
        # stack's folder, the second answered as compose does: the images of
        # the app and of every service it waits on, the pin's once for the app
        # and once for the migrate service.  Asked `--images db`, it answers the
        # database's alone, the first of those.  restore.sh asks `compose --project-name ... config --quiet` of the
        # project the app's labels name.
        if [ "$1" = compose ] && [[ " $* " == *" config "* ]]; then
            printf 'files-read: %s\\n' "$*" >>"$FAKE_LOG"
            [ "$FAKE_CONFIG_RC" != "0" ] && {{
                printf 'fake compose: %s\\n' "$FAKE_CONFIG_ERR" >&2
                exit "$FAKE_CONFIG_RC"
            }}
            printf 'files-read-in: %s\\n' "$PWD" >>"$FAKE_LOG"
            if [[ " $* " == *" --services "* ]]; then
                printf '%s' "$FAKE_SERVICES"
            fi
            if [[ " $* " == *" --images db "* ]]; then
                printf '%s\\n' "${{FAKE_STACK_IMAGES%%$'\\n'*}}"
            elif [[ " $* " == *" --images "* ]]; then
                pinned=$(sed -n 's/^SHEKEL_IMAGE=//p' "$FAKE_ENV_FILE")
                printf '%s%s\\n%s\\n' "$FAKE_STACK_IMAGES" "$pinned" "$pinned"
            fi
            exit 0
        fi
        printf '%s\\n' "$*" >>"$FAKE_LOG"

        # A `run` or an `up` of an image docker does not hold pulls it, waiting
        # on the registry as long as that takes, unless it is told not to.  The
        # deploy pulls in one place, under a limit (`pull_image`), so one that
        # could pull here is refused.
        case "$1 $*" in
        "run "* | "compose "*" up "* | "compose compose run "*)
            if [[ " $* " != *" --pull never "* ]]; then
                printf 'stub docker: this could wait on a registry: %s\\n' "$*" >&2
                exit 125
            fi
            ;;
        esac

        . "${{BASH_SOURCE[0]%/*}}/{FAKE_DATABASE}"

        # An image is named by its full reference, and the daemon tells the
        # images it HOLDS (FAKE_HELD_FILE, one reference a line) from those a
        # registry SERVES (FAKE_SERVED_FILE).  The pin's image is held and, at
        # an address that serves it no longer, not served.
        named() {{
            # The reference a call names: its one argument holding a digest.
            local arg
            for arg in "$@"; do
                case "$arg" in *@sha256:*) printf '%s\\n' "$arg"; return 0 ;; esac
            done
            return 1
        }}
        held() {{ grep -qxF -- "$1" "$FAKE_HELD_FILE"; }}
        served() {{ grep -qxF -- "$1" "$FAKE_SERVED_FILE"; }}
        # An image's ID, as _image_id derives it: unlike its reference.
        image_id() {{
            printf 'sha256:%s\\n' "$(printf '%s' "$1" | sha256sum | cut -d' ' -f1)"
        }}
        # The commit an image was built from, as _commit derives it: a whole
        # commit id, unlike its reference and its ID.
        commit_of() {{
            printf 'commit:%s' "$1" | sha256sum | cut -c1-40
        }}
        # The revision public.alembic_version holds: FAKE_STAMPED until an
        # `up` has run, FAKE_STAMPED_AFTER once one has, which is what a
        # migration at the deploy's step 3 does.
        stamp() {{
            if started; then
                printf '%s\\n' "$FAKE_STAMPED_AFTER"
            else
                printf '%s\\n' "$FAKE_STAMPED"
            fi
        }}
        # Whether anything has been started since the run began: until then
        # the containers are as the run found them.
        started() {{ grep -qE '^compose (.* )?up ' "$FAKE_LOG"; }}
        # Whether the deploy's own `up` is the last one of the app so far.
        first_up() {{ [ "$(grep -c '^compose up .* app$' "$FAKE_LOG")" -le 1 ]; }}
        # The image a container runs: what the last `up` after the deploy's
        # own started, once one has, written beside this stub; before then
        # what the deploy's own `up` left, FAKE_CONTAINER_IMAGE_ID for the app
        # and FAKE_MIGRATE_IMAGE_ID for the migrate container; and before that
        # one, FAKE_FOUND_IMAGE_ID, what the run finds both running.
        running() {{
            local role=app answer="$FAKE_CONTAINER_IMAGE_ID"
            if [ "$1" = "$FAKE_MIGRATE_CONTAINER" ]; then
                role=migrate
                answer="$FAKE_MIGRATE_IMAGE_ID"
            fi
            if ! started; then
                answer="$FAKE_FOUND_IMAGE_ID"
            fi
            if [ -f "${{BASH_SOURCE[0]%/*}}/../running-$role" ]; then
                cat "${{BASH_SOURCE[0]%/*}}/../running-$role"
            else
                printf '%s\\n' "$answer"
            fi
        }}

        case "$1" in
        info) exit 0 ;;
        pull)
            # `docker pull -q <ref>`: only a reference a registry serves
            # pulls, and pulling it puts it among the images held.  A tag
            # pulled is held by each of its RepoDigests too, as docker then
            # finds the image by any of them.
            # A registry that accepts the call and never answers
            # (FAKE_STALLED_REF) is waited on, past any test's own limit.
            ref="${{!#}}"
            [ "$ref" = "$FAKE_STALLED_REF" ] && exec sleep 300
            if ! served "$ref"; then
                printf 'Error response from daemon: %s: denied\\n' "$ref" >&2
                exit 1
            fi
            printf '%s\\n' "$ref" >>"$FAKE_HELD_FILE"
            case "$ref" in
            *@sha256:*) : ;;
            *) cat "$FAKE_REPO_DIGESTS_FILE" >>"$FAKE_HELD_FILE" ;;
            esac
            exit 0
            ;;
        image)
            # `docker image inspect --format {{{{.Id}}}} <ref>`: a held
            # image's ID, the target's FAKE_TARGET_IMAGE_ID (an empty one
            # models one that cannot be read), refused in docker's words for
            # one the daemon does not hold, or resolving :latest to its
            # digests.  Or its commit, the label the format names.
            label='{{{{index .Config.Labels "org.opencontainers.image.revision"}}}}'
            for arg in "$@"; do
                if [ "$arg" = "$label" ]; then
                    # The commit a held image was built from, its label:
                    # the target's FAKE_TARGET_COMMIT, which docker prints
                    # empty for an image without the label, any other's its
                    # own.  FAKE_LABEL_RC models an inspect that fails.
                    [ "$FAKE_LABEL_RC" != "0" ] && exit "$FAKE_LABEL_RC"
                    ref=$(named "$@") || exit 1
                    if ! held "$ref"; then
                        printf 'Error response from daemon: No such image: %s\\n' "$ref" >&2
                        exit 1
                    fi
                    if [ "$ref" = "$FAKE_NEW_REF" ]; then
                        printf '%s\\n' "$FAKE_TARGET_COMMIT"
                    else
                        commit_of "$ref"
                    fi
                    exit 0
                fi
                if [ "$arg" = '{{{{.Id}}}}' ]; then
                    ref=$(named "$@") || exit 1
                    if ! held "$ref"; then
                        printf 'Error response from daemon: No such image: %s\\n' "$ref" >&2
                        exit 1
                    fi
                    if [ "$ref" != "$FAKE_NEW_REF" ]; then
                        image_id "$ref"
                        exit 0
                    fi
                    [ -z "$FAKE_TARGET_IMAGE_ID" ] && exit 1
                    printf '%s\\n' "$FAKE_TARGET_IMAGE_ID"
                    exit 0
                fi
            done
            # :latest's RepoDigests, from a FILE like the listings: the
            # regression's list outgrows an environment string.
            # FAKE_IMAGE_INSPECT_RC models an inspect that fails.
            [ "$FAKE_IMAGE_INSPECT_RC" != "0" ] && exit "$FAKE_IMAGE_INSPECT_RC"
            cat "$FAKE_REPO_DIGESTS_FILE"
            exit 0
            ;;
        run)
            # The pre-flight's two questions of the image the WHOLE
            # reference names: whether it holds the migrate service's
            # entrypoint, and its migrations, one line per file, read from a
            # FILE, since the regression's listing is larger than one
            # environment string may be (128 KiB, MAX_ARG_STRLEN).  Told
            # `--pull never`, docker runs the copy it holds and nothing else.
            ref=$(named "$@") || exit 125
            if ! held "$ref"; then
                printf 'docker: Error response from daemon: No such image: %s\\n' "$ref" >&2
                exit 125
            fi
            # Whether the image holds the migrate service's entrypoint
            # (FAKE_OLD_LAYOUT_RC, FAKE_NEW_LAYOUT_RC: 0 it does, 1 it does
            # not, else docker failing).
            case "$*" in
            *owner_entrypoint*)
                case "$ref" in
                "$FAKE_OLD_REF") exit "$FAKE_OLD_LAYOUT_RC" ;;
                "$FAKE_NEW_REF") exit "$FAKE_NEW_LAYOUT_RC" ;;
                esac
                printf 'stub: no layout for %s\\n' "$ref" >&2
                exit 125
                ;;
            esac
            case "$ref" in
            "$FAKE_OLD_REF") cat "$FAKE_OLD_MIGRATIONS_FILE" ;;
            "$FAKE_NEW_REF") cat "$FAKE_NEW_MIGRATIONS_FILE" ;;
            *)
                printf 'stub: no listing for %s\\n' "$ref" >&2
                exit 1
                ;;
            esac
            exit 0
            ;;
        inspect)
            # The db running-check, the health poll, and the image ID a
            # container runs (`running`; an empty one models no container).
            for arg in "$@"; do
                case "$arg" in
                *State.Running*)
                    # The migrate container's running-check: whether a
                    # deploy is still running there.
                    if [ "${{@: -1}}" = "$FAKE_MIGRATE_CONTAINER" ]; then
                        printf '%s\\n' "$FAKE_MIGRATE_RUNNING"
                        exit 0
                    fi
                    # FAKE_DB_INSPECT_RC models a container docker cannot find.
                    [ "$FAKE_DB_INSPECT_RC" != "0" ] && exit "$FAKE_DB_INSPECT_RC"
                    printf '%s\\n' "$FAKE_DB_RUNNING"
                    exit 0
                    ;;
                *State.Health*)
                    # A stop that comes while the release's health is waited
                    # for, and never a re-pin's.
                    if [ -n "$FAKE_HEALTH_STALLS" ] && started && first_up; then stall; fi
                    if started; then
                        printf '%s\\n' "$FAKE_HEALTH"
                    else
                        printf '%s\\n' "$FAKE_FOUND_HEALTH"
                    fi
                    exit 0
                    ;;
                *com.docker.compose.project*)
                    # restore.sh's read of the compose project that made the
                    # app's container: its project, folder, files and
                    # service, one a line.
                    printf 'probe\\n%s\\n%s/docker-compose.yml\\napp\\n' \\
                        "$FAKE_STACK_DIR" "$FAKE_STACK_DIR"
                    exit 0
                    ;;
                *com.docker.compose.service*)
                    # And of the service that made the database's, alone.
                    is_database "$last" && printf 'db\\n'
                    exit 0
                    ;;
                '{{{{.Image}}}}')
                    image=$(running "${{@: -1}}")
                    [ -z "$image" ] && exit 1
                    printf '%s\\n' "$image"
                    exit 0
                    ;;
                esac
            done
            exit 0
            ;;
        stop)
            # Stopping the failed container before the stamp is re-read
            # (plan step balance:X-cv).  FAKE_STOP_RC models a daemon that
            # refuses, and FAKE_MIGRATE_STOP_RC one that refuses the migrate
            # container.
            [ "$last" = "$FAKE_MIGRATE_CONTAINER" ] && exit "$FAKE_MIGRATE_STOP_RC"
            [ "$FAKE_STOP_RC" = "0" ] && : >"$stopped/$last"
            exit "$FAKE_STOP_RC"
            ;;
        exec)
            for arg in "$@"; do
                case "$arg" in
                psql)
                    # restore.sh pipes its SQL in (`exec -i`): read it all,
                    # as psql does, so its writer never meets a closed pipe.
                    if [ "$2" = -i ]; then
                        cat >/dev/null
                    fi
                    # restore.sh's verification counts rows; every other
                    # read is of public.alembic_version.  The stamp ADVANCES
                    # once the deploy has run (`stamp`), and
                    # FAKE_STAMP_REREAD_RC models a re-read then that fails
                    # (finding BAL-535).
                    case "$*" in
                    *"COUNT(*)"*)
                        printf '3\\n'
                        exit 0
                        ;;
                    esac
                    if started; then
                        [ "$FAKE_STAMP_REREAD_RC" != "0" ] && exit "$FAKE_STAMP_REREAD_RC"
                    fi
                    stamp
                    exit 0
                    ;;
                pg_dump)
                    [ "$FAKE_PGDUMP_RC" != "0" ] && {{
                        printf 'fake pg_dump: %s\\n' "$FAKE_PGDUMP_ERR" >&2
                        exit "$FAKE_PGDUMP_RC"
                    }}
                    # What the backup directory holds while the archive is
                    # written: only a .part file, or a Ctrl-C here would
                    # leave a truncated dump wearing a valid name.
                    saw=$(ls -A "$FAKE_BACKUP_DIR")
                    printf 'pg_dump-saw %s\\n' "${{saw//$'\\n'/ }}" >>"$FAKE_LOG"
                    # The archive holds the stamp the database is at.  A
                    # truncated one keeps the header (so a TOC-only read
                    # still succeeds) and loses the terminator.
                    if [ "$FAKE_DUMP_TRUNCATED" = "1" ]; then
                        printf '{_DUMP_MAGIC}|%s|payl' "$(stamp)"
                    else
                        printf '{_DUMP_MAGIC}|%s|payload|{_DUMP_END}' "$(stamp)"
                    fi
                    exit 0
                    ;;
                pg_restore)
                    # -l reads only the table of contents; -f decodes every
                    # data block.  Modelled separately ON PURPOSE: measured on
                    # a real archive, -l accepts a 99%-truncated dump, so a
                    # script that validated with -l would rename a corrupt
                    # artifact into place and the test must be able to see it.
                    body=$(cat)
                    for a in "$@"; do
                        if [ "$a" = "-l" ]; then
                            case "$body" in
                            {_DUMP_MAGIC}*) exit 0 ;;
                            *) exit 1 ;;
                            esac
                        fi
                    done
                    case "$body" in
                    *{_DUMP_END}) : ;;
                    *) exit 1 ;;
                    esac
                    # A whole archive.  The restore's read of its stamp gets
                    # that table's rows as pg_restore writes them out as SQL,
                    # and restore.sh's restore of it is logged with the
                    # archive restored.
                    case "$*" in
                    *--table=alembic_version*)
                        IFS='|' read -r _ stamped _ <<<"$body"
                        printf 'COPY public.alembic_version (version_num) FROM stdin;\\n%s\\n\\\\.\\n' \\
                            "$stamped"
                        ;;
                    *--clean*)
                        printf 'restored %s\\n' "$body" >>"$FAKE_LOG"
                        ;;
                    esac
                    exit 0
                    ;;
                esac
            done
            exit 0
            ;;
        logs)
            # The failed containers' logs, which the script saves beside the
            # dump before a re-pin recreates them (plan step balance:X-cv).
            # FAKE_LOGS_RC and FAKE_MIGRATE_LOGS_RC model a container with
            # none.
            if [ "$2" = "$FAKE_MIGRATE_CONTAINER" ]; then
                [ "$FAKE_MIGRATE_LOGS_RC" != "0" ] && exit "$FAKE_MIGRATE_LOGS_RC"
                printf '%s\\n' "$FAKE_MIGRATE_LOG"
                exit 0
            fi
            [ "$FAKE_LOGS_RC" != "0" ] && exit "$FAKE_LOGS_RC"
            printf '%s\\n' "$FAKE_CONTAINER_LOG"
            exit 0
            ;;
        compose)
            # Record whether a dump already existed when the deploy ran.
            if compgen -G "$FAKE_BACKUP_DIR/*.dump" >/dev/null; then
                printf 'compose-saw-dump\\n' >>"$FAKE_LOG"
            else
                printf 'compose-saw-NO-dump\\n' >>"$FAKE_LOG"
            fi
            # The database's service alone, which the app's state is nothing to.
            if [ "$last" = db ]; then
                boot_database
                exit
            fi
            # A stop that comes while the deploy's own `up` makes the database's
            # container again (FAKE_UP_STALLS): there is no server until
            # something starts one.
            if [ "$FAKE_UP_STALLS" = database ] && first_up; then
                database_down
                stall
            fi
            # The database first, which every `up` starts before the rest.
            database_up || exit 1
            # Or one that comes while its migrate container runs.
            if [ "$FAKE_UP_STALLS" = migrating ] && first_up; then stall; fi
            # The deploy's own `up`, `compose up` in the stack's folder, exits
            # FAKE_COMPOSE_RC and leaves what `running` answers first.  A
            # later one, the re-pin's, and restore.sh's start, an `up` of the
            # project the app's labels name, exit FAKE_REPIN_COMPOSE_RC and,
            # when it succeeds, start the image .env pins, or
            # FAKE_REPIN_IMAGE_ID's when that is set, in both containers.
            if [ "$2" = up ] && first_up; then
                exit "$FAKE_COMPOSE_RC"
            fi
            [ "$FAKE_REPIN_COMPOSE_RC" != "0" ] && exit "$FAKE_REPIN_COMPOSE_RC"
            image="$FAKE_REPIN_IMAGE_ID"
            if [ -z "$image" ]; then
                image=$(image_id "$(sed -n 's/^SHEKEL_IMAGE=//p' "$FAKE_ENV_FILE")")
            fi
            for role in app migrate; do
                printf '%s\\n' "$image" >"${{BASH_SOURCE[0]%/*}}/../running-$role"
            done
            exit 0
            ;;
        esac
        exit 0
        """), encoding="utf-8")
    stub.chmod(0o755)


def _write_fake_pacman(bin_dir: pathlib.Path) -> None:
    """Install a scripted ``pacman`` stub where the stack's settings name it.

    It answers the two questions the deploy asks of production's package, as pacman 7.1 answers
    them (measured 2026-12-21 on a throwaway root): ``-Q homelab-shekel``, its name and version on
    one line, and ``-Qkk homelab-shekel``, a line on stderr for each change to a file of it and
    exit 1 when there is any.  A package it does not hold is refused in pacman's words, exit 1.
    Each call's arguments are logged, a line a call, in ``pacman.log`` beside its folder.

    Args:
        bin_dir: The folder the stack's programs are in.
    """
    stub = bin_dir / "pacman"
    stub.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        # Scripted stand-in for pacman, driven by FAKE_INSTALLED_VERSION (empty:
        # no package installed) and FAKE_FILES_CHANGED (empty: none changed).
        . "${{BASH_SOURCE[0]%/*}}/{_FAKE_ANSWERS}"
        printf '%s\\n' "$*" >>"${{BASH_SOURCE[0]%/*}}/../pacman.log"
        if [ "$#" -ne 2 ] || {{ [ "$1" != -Q ] && [ "$1" != -Qkk ]; }}; then
            printf 'stub pacman: unexpected arguments: %s\\n' "$*" >&2
            exit 2
        fi
        if [ "$2" != homelab-shekel ] || [ -z "$FAKE_INSTALLED_VERSION" ]; then
            printf "error: package '%s' was not found\\n" "$2" >&2
            exit 1
        fi
        if [ "$1" = -Q ]; then
            printf 'homelab-shekel %s\\n' "$FAKE_INSTALLED_VERSION"
            exit 0
        fi
        if [ -z "$FAKE_FILES_CHANGED" ]; then
            printf 'homelab-shekel: 12 total files, 0 altered files\\n'
            exit 0
        fi
        printf '%s\\n' "$FAKE_FILES_CHANGED" >&2
        printf 'homelab-shekel: 12 total files, 1 altered file\\n'
        exit 1
        """), encoding="utf-8")
    stub.chmod(0o755)
