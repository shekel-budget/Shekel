#!/usr/bin/env bash
# provision_roles.sh -- the database's logins, and who owns its objects.
#
# The ONE place a Shekel login is made or its password set (rulings
# plan#3412, plan#3413).  It runs inside the database container as the
# bootstrap superuser, over the container's own socket, which needs no
# password, so the superuser's password never leaves that container:
#
#   shekel_owner  owns the database, its schemas and the tables and routines
#                 in them, and runs the deploy (the migrations, the seeds, the
#                 grants).  Not a superuser.
#   shekel_app    the web server's login: data reads and writes only, granted
#                 by the deploy (scripts/init_db_role.sql).
#   postgres_exporter
#                 the monitoring exporter's login (ruling#5627), made only
#                 where its password file is mounted, as production mounts it:
#                 it reads the server's own statistics, as a member of
#                 pg_monitor, and is granted nothing of Shekel's.
#
# Two callers, and only two:
#   * The postgres image's first boot.  The compose files mount this file at
#     /docker-entrypoint-initdb.d/10-provision-roles.sh, which the image runs
#     once, when it creates the cluster, against the server it starts for
#     that (socket only).  It must stay executable: the image RUNS an
#     executable hook and SOURCES any other into its own shell.
#   * An operator, by hand, in the running container: after a password is
#     changed, once for a database made before this script existed, and
#     after a backup is restored without its owners.
#       docker exec shekel-prod-db /docker-entrypoint-initdb.d/10-provision-roles.sh
#
# Each password is read as the app's entrypoint reads a secret: the file
# /run/secrets/<name> when one is mounted, else the environment variable.
#   shekel_owner  /run/secrets/owner_role_password, else OWNER_ROLE_PASSWORD
#   shekel_app    /run/secrets/app_role_password,   else APP_ROLE_PASSWORD
# The exporter's is a file alone, /run/secrets/postgres_exporter_password: a
# stack with no exporter mounts none, and this script then neither makes that
# login nor changes it.
# All are what THIS CONTAINER holds.  A variable is fixed when the container
# is made, so after an edit of .env alone this script sets the old password
# again and reports success: make the db container again first
# (docs/runbook_secrets.md, "Rotating APP_ROLE_PASSWORD and
# OWNER_ROLE_PASSWORD").
# A password that is empty or shorter than 16 characters is refused before
# the database is touched.  The passwords reach psql through its own
# environment and its \getenv, never its argument list, which any process in
# the container could read in /proc/<pid>/cmdline; and a change of login that
# fails, is cancelled or is cut off prints none, here or in the server's log.
#
# Why each object is handed over one at a time: PostgreSQL refuses REASSIGN
# OWNED for objects of the bootstrap superuser ("required by the database
# system"), and the bootstrap superuser is the image's POSTGRES_USER,
# shekel_user, which also cannot be made a non-superuser (both measured
# 2026-11-10 on postgres:18-alpine, and again 2026-12-21 on 19.0, the pin).  ALTER
# TABLE ... OWNER carries a table's indexes, its column sequences and its row
# type with it.  A relation or a type outside the system catalogs that the
# owner does not own after that is refused by name, so a view, a free-standing
# sequence or a type of its own fails here, not at the next migration.  Those
# two catalogs are all that check reads: an object of another kind (an
# operator, a collation, an extension) is neither handed over nor named.
#
# Everything runs in ONE transaction: a refusal leaves every role, password
# and owner as it found them.  Run again with the same passwords, it changes
# no login, password or owner.
set -euo pipefail

# _password VAR SECRET: set and export VAR to the password in
# /run/secrets/SECRET when that file exists, else to VAR's own value; refuse
# an empty or short one, naming where it came from but never what it is.
_password() {
    local var="$1" file="/run/secrets/$2" value origin
    if [ -f "$file" ]; then
        if [ ! -r "$file" ]; then
            echo "ERROR: ${file} exists but this container's user cannot read it." >&2
            echo "       Make the host file readable by uid ${EUID} (see docs/runbook_secrets.md)." >&2
            exit 1
        fi
        # $(< file) drops a trailing newline an editor or echo left, as the
        # app's _load_secret does, so the password matches the one it sends.
        value="$(<"$file")"
        origin="$file"
    else
        value="${!var:-}"
        origin="$var"
    fi
    if [ -z "$value" ]; then
        echo "ERROR: no password for ${var}: ${origin} is empty or unset." >&2
        exit 1
    fi
    if [ "${#value}" -lt 16 ]; then
        echo "ERROR: the password in ${origin} is shorter than 16 characters (got ${#value})." >&2
        echo "       Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\"" >&2
        exit 1
    fi
    printf -v "$var" '%s' "$value"
    export "${var?}"
}

_password OWNER_ROLE_PASSWORD owner_role_password
_password APP_ROLE_PASSWORD app_role_password
# Empty where no exporter's file is mounted, whatever the environment holds,
# which the transaction below reads as a login to leave alone: _password
# refuses an empty one for a login it is asked for.
export POSTGRES_EXPORTER_PASSWORD=""
if [ -e /run/secrets/postgres_exporter_password ]; then
    _password POSTGRES_EXPORTER_PASSWORD postgres_exporter_password
fi

psql -v ON_ERROR_STOP=1 --no-psqlrc --single-transaction --quiet \
    --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB:-${POSTGRES_USER}}" <<'SQL'
\getenv owner_password OWNER_ROLE_PASSWORD
\getenv app_password APP_ROLE_PASSWORD
\getenv exporter_password POSTGRES_EXPORTER_PASSWORD
-- Until the logins are set, a statement's text can hold a password, and
-- PostgreSQL adds that text to an error: the ALTER ROLE's as the CONTEXT, sent
-- to this session and written to the server's log (measured 2026-12-16, of a
-- change the server refused, one cancelled and one whose session was
-- terminated), and the SETs' own as the log's STATEMENT, were the session
-- cut off in one.  The handler below sees neither a cancel nor a termination,
-- so the text is kept out where it is printed: psql shows no CONTEXT, and the
-- log takes neither.
\set SHOW_CONTEXT never
SET LOCAL log_error_verbosity TO terse;
SET LOCAL log_min_error_statement TO panic;

-- psql substitutes :'name' outside dollar quotes only, so each password
-- crosses into the DO block through a setting local to this transaction.
SET LOCAL shekel.owner_password TO :'owner_password';
SET LOCAL shekel.app_password TO :'app_password';
SET LOCAL shekel.exporter_password TO :'exporter_password';

-- The logins, put back whole on each run.  The attributes that reach past the
-- database's own rows are pinned off, and every membership of another role is
-- revoked: one granted by hand is that role's rights (a server program run,
-- every table read, another login's own) whatever the attributes say.  The
-- one membership a login is for is then granted again, the exporter's of
-- pg_monitor, whose functions its collectors call (without it the exporter's
-- wal collector fails, measured 2026-12-22).  What a login is granted on an
-- object is the deploy's (scripts/init_db_role.sql).
DO $$
DECLARE
    login record;
    membership record;
BEGIN
    FOR login IN
        SELECT * FROM (VALUES
            ('shekel_owner', 'shekel.owner_password', NULL),
            ('shekel_app', 'shekel.app_password', NULL),
            ('postgres_exporter', 'shekel.exporter_password', 'pg_monitor')
        ) AS l(role, setting, member_of)
    LOOP
        CONTINUE WHEN current_setting(login.setting) = '';
        -- A failure is raised again as one that names the login and the cause.
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = login.role) THEN
                EXECUTE format('CREATE ROLE %I', login.role);
            END IF;
            EXECUTE format(
                'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                'NOREPLICATION NOBYPASSRLS PASSWORD %L',
                login.role, current_setting(login.setting));
            -- By its grantor, since a REVOKE that names none takes back the
            -- superuser's own grant alone; CASCADE for what the login granted on.
            FOR membership IN
                SELECT roleid::regrole AS role, grantor::regrole AS grantor
                FROM pg_auth_members WHERE member = login.role::regrole
            LOOP
                EXECUTE format('REVOKE %s FROM %I GRANTED BY %s CASCADE',
                               membership.role, login.role, membership.grantor);
            END LOOP;
            IF login.member_of IS NOT NULL THEN
                EXECUTE format('GRANT %I TO %I WITH INHERIT TRUE',
                               login.member_of, login.role);
            END IF;
        EXCEPTION WHEN OTHERS THEN
            RAISE EXCEPTION 'the login % could not be set: %', login.role, SQLERRM
                USING ERRCODE = SQLSTATE,
                      HINT = 'Nothing was changed. Put the cause right, then run '
                             'deploy/postgres/provision_roles.sh again.';
        END;
    END LOOP;
END
$$;
\set SHOW_CONTEXT errors
SET LOCAL log_error_verbosity TO DEFAULT;
SET LOCAL log_min_error_statement TO DEFAULT;

-- The owner owns the database and, outside the system catalogs, its schemas,
-- tables and routines.  "public" is pg_database_owner's, which makes the
-- database's owner its owner without a change of its own.
DO $$
DECLARE
    owner_oid CONSTANT oid := 'shekel_owner'::regrole;
    item record;
    handed integer := 0;
BEGIN
    IF (SELECT datdba FROM pg_database WHERE datname = current_database()) <> owner_oid THEN
        EXECUTE format('ALTER DATABASE %I OWNER TO shekel_owner', current_database());
        handed := handed + 1;
    END IF;

    FOR item IN
        SELECT nspname FROM pg_namespace
        WHERE nspname !~ '^pg_' AND nspname NOT IN ('information_schema', 'public')
          AND nspowner <> owner_oid
    LOOP
        EXECUTE format('ALTER SCHEMA %I OWNER TO shekel_owner', item.nspname);
        handed := handed + 1;
    END LOOP;

    -- A fresh database's "public" is pg_database_owner's, with USAGE for
    -- PUBLIC.  A backup names it (backup.sh's --schema=public, with --clean),
    -- so its restore drops it and makes it again as the superuser who runs
    -- it, with no grant, and the owner cannot create in it (finding
    -- plan#3735).  Given back here, the fresh database's grant with it, so a
    -- restored database's "public" is a fresh one's, owner and grants alike.
    IF (SELECT nspowner FROM pg_namespace WHERE nspname = 'public')
            <> 'pg_database_owner'::regrole THEN
        ALTER SCHEMA public OWNER TO pg_database_owner;
        GRANT USAGE ON SCHEMA public TO PUBLIC;
        handed := handed + 1;
    END IF;

    FOR item IN
        SELECT c.oid::regclass AS relation FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND c.relkind IN ('r', 'p') AND c.relowner <> owner_oid
    LOOP
        EXECUTE format('ALTER TABLE %s OWNER TO shekel_owner', item.relation);
        handed := handed + 1;
    END LOOP;

    FOR item IN
        SELECT p.oid::regprocedure AS routine FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND p.proowner <> owner_oid
    LOOP
        EXECUTE format('ALTER ROUTINE %s OWNER TO shekel_owner', item.routine);
        handed := handed + 1;
    END LOOP;

    -- A relation or a type still someone else's is of a kind this script does
    -- not hand over (a view, a free-standing sequence, a type of its own):
    -- refused by name, so the gap is closed here and not met by a migration.
    FOR item IN
        SELECT format('%s %s', CASE c.relkind WHEN 'S' THEN 'sequence' WHEN 'v' THEN 'view'
                                              WHEN 'm' THEN 'materialized view'
                                              WHEN 'f' THEN 'foreign table'
                                              WHEN 'c' THEN 'composite type'
                                              ELSE 'relation (relkind ' || c.relkind::text || ')'
                                         END,
                      c.oid::regclass) AS what,
               pg_get_userbyid(c.relowner) AS owner
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND c.relowner <> owner_oid
        UNION ALL
        SELECT format('type %s', t.oid::regtype), pg_get_userbyid(t.typowner)
        FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
          AND t.typowner <> owner_oid
        LIMIT 1
    LOOP
        RAISE EXCEPTION 'the % is owned by %, not shekel_owner, and this script hands over '
                        'only schemas, tables and routines', item.what, item.owner
            USING HINT = 'Hand it over by hand (ALTER ... OWNER TO shekel_owner) or teach '
                         'deploy/postgres/provision_roles.sh its kind, then run it again.';
    END LOOP;

    RAISE NOTICE '% provisioned; % object(s) handed to shekel_owner.',
        CASE WHEN current_setting('shekel.exporter_password') = ''
             THEN 'shekel_owner and shekel_app'
             ELSE 'shekel_owner, shekel_app and postgres_exporter' END,
        handed;
END
$$;
SQL
