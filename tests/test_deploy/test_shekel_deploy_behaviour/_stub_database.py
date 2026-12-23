"""The database's half of the stub ``docker`` (``_stub_programs``): its containers, its volumes
and what each cluster in them holds, so a move to another PostgreSQL major is graded by what is
left in the volume and running, not by the commands alone.

A volume is a folder under the stack's ``volumes/``, and a cluster is ``<major>/docker`` in it, as
the postgres image lays one out, holding ``PG_VERSION``, ``contents``, what a read of its database
``shekel`` prints, a ``contents.<name>`` for each other database, and ``auto.conf``, the settings
``ALTER SYSTEM`` has left it.  A command the deploy runs in the volume is run for real on that
folder, in a container that is gone once it ends and stays at work when the ``docker compose run``
waiting on it is stopped, as docker's does (measured 2026-12-23).  Its ``sync`` is the stub's own:
it writes nothing to a disk, and logs what the volume holds by then, which is what a power cut
after it leaves (``on the disk: 18 incoming``).

A container is a file under ``databases/``: its image's major, whether it runs, and the cluster it
runs on or the volume it holds.  A file under ``places/`` is a name still on the network with its
container gone, as one that ended on a full disk leaves it, and no container of that name starts.

The image's own rule at a start is kept (measured 2026-12-22 on the 18 and 19 pins): a cluster in
its own place is started; where there is none and another major's is in the volume it refuses,
exit 1; and only on a volume holding neither does it make an empty one.  So a deploy that did not
move the data fails its ``up`` here, as production's would.  Each start is a line of
:data:`STARTS`, which says whether a client on the network could reach that server.
"""

from __future__ import annotations

import pathlib
import textwrap


#: The file beside the stub ``docker`` it sources for the database's calls.
FAKE_DATABASE = "fake_database.sh"

#: The database's volume in the stub, and the container that runs on it.
VOLUME = "probe-pgdata"
DATABASE = "probe-db"

#: The file each start adds a line to: the container, its major, and ``open``, or ``closed`` when
#: its cluster is set to listen inside its own container alone.
STARTS = "starts.log"

#: What the stub's cluster holds beside its stamp, a line of ``cluster_contents`` each.
ROWS = "table budget.transactions 3 rows aaaa\nsequence budget.transactions_id_seq 3 true\n"

#: The kilobytes the old major's files take and the disk has free, a line each: production's size.
ROOM = "98000\n900000000"


def write_fake_database(bin_dir: pathlib.Path) -> None:
    """Write the database's half of the stub beside the stub ``docker``.

    Args:
        bin_dir: The folder the stack's programs are in.
    """
    root = bin_dir.parent
    sync = bin_dir / "sync"
    sync.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        # `sync`, as a command run in the database's volume finds it.
        cd "{root}/volumes/{VOLUME}" || exit 1
        held=$(echo *)
        printf 'on the disk: %s\\n' "$held" >>"$FAKE_LOG"
        """), encoding="utf-8")
    sync.chmod(0o755)
    (bin_dir / FAKE_DATABASE).write_text(textwrap.dedent(f"""\
        # Sourced by the stub docker once its answers are read and its call logged.
        volumes="{root}/volumes"
        databases="{root}/databases"
        stopped="{root}/stopped"
        places="{root}/places"
        last="${{!#}}"

        is_database() {{ [ -f "$databases/$1" ]; }}
        # A database container's file: its major, running or exited, its cluster.
        database() {{ read -r major state cluster <"$databases/$1"; }}
        # The databases of the cluster just read, and the file one's rows are in.
        held_databases() {{
            printf 'shekel\\n'
            find "$cluster" -name 'contents.*' | sed 's|.*/contents\\.||' | LC_ALL=C sort
        }}
        rows_of() {{
            local other=".$1"
            [ "$1" != shekel ] || other=""
            printf '%s\\n' "$cluster/contents$other"
        }}
        put_database() {{ printf '%s %s %s\\n' "$2" "$3" "$4" >"$databases/$1"; }}
        # A call still going when the test stops the run, which waits for the line.
        stall() {{
            printf 'stalled\\n' >>"$FAKE_LOG"
            exec sleep 60
        }}

        # boot <name> <major> <volume's folder> [<cluster>]: the image's start.
        boot() {{
            local own="$3/$2/docker" other
            local cluster="${{4:-$own}}"
            if [ ! -s "$cluster/PG_VERSION" ]; then
                if [ "$cluster" = "$own" ]; then
                    for other in "$3"/*/docker; do
                        if [ -s "$other/PG_VERSION" ]; then
                            printf 'there appears to be PostgreSQL data in: %s\\n' "$other" >&2
                            put_database "$1" "$2" exited "$cluster"
                            return 1
                        fi
                    done
                fi
                mkdir -p "$cluster"
                printf '%s\\n' "$2" >"$cluster/PG_VERSION"
                : >"$cluster/contents"
            fi
            put_database "$1" "$2" running "$cluster"
            local reached=open
            grep -qs '^listen_addresses ' "$cluster/auto.conf" && reached=closed
            printf '%s %s %s\\n' "$1" "$2" "$reached" >>"{root}/{STARTS}"
        }}

        # An `up`'s own work on the database: its container made again on the
        # image the files pin, on the volume as it stands.
        boot_database() {{ boot {DATABASE} "$FAKE_PINNED_MAJOR" "$volumes/{VOLUME}"; }}
        # And the app's `up`, which starts every other container too.
        database_up() {{
            boot_database || return 1
            find "${{stopped:?}}" -type f -delete
        }}
        # The container taken down to be made again, and not made yet.
        database_down() {{
            database {DATABASE}
            put_database {DATABASE} "$major" exited "$cluster"
        }}

        # Whether this call is one the test fails: FAKE_FAILS is a part of its
        # arguments, and FAKE_FAILS_ON which such call, the first being 1; or
        # FAKE_ALWAYS_FAILS is a part of them, whichever such call it is.
        if {{ [ -n "$FAKE_ALWAYS_FAILS" ] && [[ "$*" == *"$FAKE_ALWAYS_FAILS"* ]]; }} \\
            || {{ [ -n "$FAKE_FAILS" ] && [[ "$*" == *"$FAKE_FAILS"* ]] \\
                && [ "$(grep -cF -- "$FAKE_FAILS" "$FAKE_LOG")" -eq "$FAKE_FAILS_ON" ]; }}; then
            printf 'stub docker: this call fails: %s\\n' "$*" >&2
            exit 1
        fi
        # Whether it is one that takes a while, so a test can stop the run during
        # it, which it says it can by a line of the log: FAKE_PAUSES is a part of
        # its arguments, and FAKE_PAUSES_ON which such call.
        if [ -n "$FAKE_PAUSES" ] && [[ "$*" == *"$FAKE_PAUSES"* ]] \\
            && [ "$(grep -cF -- "$FAKE_PAUSES" "$FAKE_LOG")" -eq "$FAKE_PAUSES_ON" ]; then
            printf 'paused\\n' >>"$FAKE_LOG"
            sleep 1
        fi

        case "$1 $2" in
        "volume create")
            mkdir -p "$volumes/$last"
            exit 0
            ;;
        "network disconnect")
            [ ! -f "$places/$last" ] || {{ rm "${{places:?}}/${{last:?}}" && exit 0; }}
            printf 'endpoint %s not found\\n' "$last" >&2
            exit 1
            ;;
        "volume inspect")
            [ -d "$volumes/$last" ]
            exit
            ;;
        "volume rm")
            if grep -qsF " $volumes/$last/" "$databases"/*; then
                printf 'Error response from daemon: remove %s: volume is in use\\n' "$last" >&2
                exit 1
            fi
            rm -rf "${{volumes:?}}/${{last:?}}"
            exit 0
            ;;
        "compose run")
            volume="$volumes/{VOLUME}" cluster="" name="" next="" server=true
            words=("$@")
            for i in "${{!words[@]}}"; do
                case "${{words[i]}}" in
                --name) name="${{words[i + 1]}}" ;;
                --entrypoint) server=false ;;
                --volume)
                    case "${{words[i + 1]}}" in
                    *:/next:ro) next="$volumes/${{words[i + 1]%%:*}}" ;;
                    *:/var/lib/postgresql) volume="$volumes/${{words[i + 1]%%:*}}" ;;
                    esac
                    ;;
                --env) cluster="$volume${{words[i + 1]#PGDATA=/var/lib/postgresql}}" ;;
                esac
            done
            # Docker makes up a name for one that is given none.
            name="${{name:-made-up-$$}}"
            if is_database "$name"; then
                printf 'Conflict. The container name "/%s" is already in use\\n' "$name" >&2
                exit 1
            fi
            if [ -f "$places/$name" ]; then
                printf 'endpoint with name %s already exists in network\\n' "$name" >&2
                exit 1
            fi
            if $server; then
                # A server that stops as it starts leaves its container, and
                # `run --detach` has answered 0 by then.
                boot "$name" "$FAKE_PINNED_MAJOR" "$volume" $cluster || true
                if [ -n "$FAKE_NEXT_DIES" ]; then
                    database "$name"
                    put_database "$name" "$major" exited "$cluster"
                fi
                printf 'started %s\\n' "$name"
                exit 0
            fi
            # A command in the volume, which no running server may be using.
            if grep -qs " running $volume/" "$databases"/*; then
                printf 'stub docker: a server is running on this volume\\n' >&2
                exit 1
            fi
            put_database "$name" "$FAKE_PINNED_MAJOR" running "${{next:-$volume}}/"
            [ -z "$FAKE_VOLUME_STALLS" ] || [[ "$last" != *"$FAKE_VOLUME_STALLS"* ]] || stall
            command="${{last//\\/var\\/lib\\/postgresql/$volume}}"
            PATH="{bin_dir}:$PATH" /bin/sh -c "${{command//\\/next\\//$next/}}"
            ended=$?
            # A copy that came out other than what was copied.
            [ -z "$FAKE_COPIED" ] || [[ "$last" != *"cp -a"* ]] \\
                || printf '%s' "$FAKE_COPIED" >"$volume/incoming/docker/contents"
            # A command that has done its work in a container still there.
            [ -z "$FAKE_VOLUME_ENDS_LATE" ] || [[ "$last" != *"$FAKE_VOLUME_ENDS_LATE"* ]] || stall
            rm "${{databases:?}}/${{name:?}}"
            exit "$ended"
            ;;
        esac

        case "$1" in
        start | restart | stop | rm)
            if is_database "$last"; then
                database "$last"
                case "$1" in
                start | restart)
                    # A container the daemon is still stopping, its `docker
                    # stop` killed: a start of it does nothing, and it goes
                    # down after; a restart waits for that, then starts it.
                    if [ "$1 $state" = "start stopping" ]; then
                        put_database "$last" "$major" exited "$cluster"
                        exit 0
                    fi
                    boot "$last" "$major" "$volumes/{VOLUME}" "$cluster" || exit 1
                    ;;
                stop)
                    if [ "$last" = "$FAKE_STOP_STALLS" ]; then
                        put_database "$last" "$major" stopping "$cluster"
                        stall
                    fi
                    put_database "$last" "$major" exited "$cluster"
                    ;;
                rm)
                    rm "${{databases:?}}/${{last:?}}"
                    [ -z "$FAKE_DISK_FILLED" ] || [ "$2" != --force ] || touch "$places/$last"
                    # One that was ending by itself: refused, and gone after.
                    if [ -n "$FAKE_ENDS_BY_ITSELF" ] && [ "$2" = --force ]; then
                        printf 'removal of container %s is already in progress\\n' "$last" >&2
                        exit 1
                    fi
                    ;;
                esac
                exit 0
            fi
            case "$1" in
            start | restart)
                rm -f "${{stopped:?}}/${{last:?}}"
                exit 0
                ;;
            rm) exit 0 ;;
            esac
            ;;
        inspect)
            if [[ "$*" == *NetworkSettings.Networks* ]]; then
                printf 'probe_backend\\n'
                exit 0
            fi
            if [[ "$*" == *"range .Mounts"* ]]; then
                printf '%s\\n' "$volumes/{VOLUME}"
                exit 0
            fi
            if [[ "$*" == *State.Running* ]]; then
                if [ -f "$stopped/$last" ]; then
                    printf 'false\\n'
                    exit 0
                fi
                if is_database "$last"; then
                    database "$last"
                    if [ "$state" = exited ]; then
                        printf 'false\\n'
                        exit 0
                    fi
                fi
                if [ "$last" = "$FAKE_APP_CONTAINER" ]; then
                    printf '%s\\n' "$FAKE_APP_RUNNING"
                    exit 0
                fi
            fi
            ;;
        image)
            if [[ "$*" == *"range .Config.Env"* ]]; then
                printf 'PATH=/usr/bin\\n%s\\nPG_VERSION=%s.6\\n' \\
                    "$FAKE_PINNED_ENV" "$FAKE_PINNED_MAJOR"
                exit 0
            fi
            ;;
        exec)
            for name in "$@"; do is_database "$name" && break; done
            if is_database "$name"; then
                database "$name"
                if [ "$state" != running ]; then
                    printf 'container %s is not running\\n' "$name" >&2
                    exit 1
                fi
            fi
            case "$*" in
            *" /bin/sh -c du -sk "*)
                printf '%s\\n' "$FAKE_ROOM"
                exit 0
                ;;
            *" /bin/sh -c "*)
                /bin/sh -c "${{last//\\/var\\/lib\\/postgresql/$volumes/{VOLUME}}}"
                exit
                ;;
            *"SHOW server_version_num"*)
                printf '%s\\n' "${{FAKE_SERVER_VERSION:-${{major}}0006}}"
                exit 0
                ;;
            *" pg_isready "*) exit "$FAKE_READY_RC" ;;
            *" pg_restore "*--single-transaction*)
                # The load: the archive's stamp and the rows it was given.
                IFS='|' read -r _ stamped _
                printf 'table public.alembic_version 1 rows %s\\n%s' \\
                    "$stamped" "$FAKE_LOADED" >"$cluster/contents"
                if [ -n "$FAKE_WRITTEN_DURING_THE_LOAD" ]; then
                    printf '%s\\n' "$FAKE_WRITTEN_DURING_THE_LOAD" \\
                        >>"$volumes/{VOLUME}/$FAKE_SERVER_MAJOR/docker/contents"
                fi
                # A load still going when the run is stopped (test: a signal).
                [ -z "$FAKE_LOAD_STALLS" ] || stall
                exit 0
                ;;
            *" psql "*--tuples-only*)
                sql=$(cat)
                case "$sql" in
                *'\\gexec'*)
                    while [ "$1" != -d ]; do shift; done
                    [ -n "$FAKE_READS_NOTHING" ] || cat "$(rows_of "$2")"
                    ;;
                "SELECT datname "*) held_databases ;;
                "ALTER SYSTEM "*)
                    # The setting's line, taken out, and put back by a SET.
                    read -r _ _ verb setting _ value <<<"${{sql%%$'\\n'*}}"
                    setting="${{setting%;}}"
                    touch "$cluster/auto.conf"
                    sed -i "/^$setting /d" "$cluster/auto.conf"
                    [ "$verb" != SET ] \\
                        || printf '%s %s\\n' "$setting" "$value" >>"$cluster/auto.conf"
                    ;;
                "SHOW default_transaction_read_only"*)
                    grep -q '^default_transaction_read_only on' "$cluster/auto.conf" \\
                        && echo on || echo off
                    ;;
                *"FROM pg_roles"*)
                    held_databases | sed 's/^/database /'
                    if [ "$major" = "$FAKE_SERVER_MAJOR" ]; then
                        printf '%s' "$FAKE_ROLES"
                    else
                        printf 'role shekel_app\\n'
                    fi
                    ;;
                esac
                exit 0
                ;;
            esac
            ;;
        esac
        """), encoding="utf-8")


def make_clusters(root: pathlib.Path, *, major: str, stamped: str) -> None:
    """Put the stack's database on the machine as a run finds it, once: its volume, holding one
    cluster of *major* at the revision *stamped*, and its container running on it.  A second run
    of the same stack finds what the first left.

    Args:
        root: The stack's folder.
        major: The PostgreSQL major the server runs.
        stamped: The revision its ``alembic_version`` holds.
    """
    for folder in ("databases", "places", "stopped", "volumes"):
        (root / folder).mkdir(exist_ok=True)
    if (root / "volumes" / VOLUME).exists():
        return
    cluster = root / "volumes" / VOLUME / major / "docker"
    cluster.mkdir(parents=True)
    (cluster / "PG_VERSION").write_text(f"{major}\n", encoding="utf-8")
    (cluster / "contents").write_text(
        f"table public.alembic_version 1 rows {stamped}\n{ROWS}", encoding="utf-8")
    (root / "databases" / DATABASE).write_text(f"{major} running {cluster}\n", encoding="utf-8")
