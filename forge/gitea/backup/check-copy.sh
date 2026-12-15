#!/bin/bash
# Checks that a copy of Gitea restores (plan#4445; ruling plan#4436; runbook:
# forge/gitea/README.md).
#
#   check-copy.sh COPY SECRETS
#
# COPY is one night's copy as backup.sh makes it (gitea.dump, data/, refs), restored where it may
# be changed: the throwaway Gitea writes into it. SECRETS holds secret_key, internal_token and
# jwt_secret. restore-check.sh runs this on the newest copy and the secrets it restores from the
# off-site repository. It requires, in order:
#   - `git fsck --full` passes in every repository, and the refs equal the copy's list
#     (repositories.sh, in Gitea's image, as Gitea's uid, with no network);
#   - a throwaway PostgreSQL from the running database's pinned image loads gitea.dump;
#   - a throwaway Gitea from the running Gitea's pinned image, with this clone's settings and
#     secret check, starts on the copy and answers its health check;
#   - it passes check-gitea.sh, as shekel-session with a token made in it, in every repository
#     (ruling plan#4605): its health check, four named `gitea doctor check` checks, and in each
#     repository a commit pushing, a tag on it refused by the tag rule and a made-up key refused by
#     the secret check. So every repository gives shekel-session Write and protects every tag name
#     from it, as the live one is checked after an upgrade; a repository that does not fails the
#     test. A push runs Gitea's own hook too, which calls Gitea with the restored INTERNAL_TOKEN.
# The throwaway containers and volumes are named gitea-restore-check*, have no network, and are
# removed when it ends, however it ends.
set -euo pipefail
# A function inside $(...) keeps set -e.
shopt -s inherit_errexit

if (($# != 2)); then
    echo "usage: check-copy.sh COPY SECRETS" >&2
    exit 2
fi
copy=$(readlink -f "$1")
secrets=$(readlink -f "$2")
self=$(readlink -f "$0")
here=${self%/*}
clone=$(readlink -f "$here/../../..")
name=gitea-restore-check

fail() {
    printf 'check-copy: %s\n' "$@" >&2
    exit 1
}

# The throwaway Gitea writes into the copy, so never into a backup itself.
[[ $copy != /opt/docker/backups/* ]] || fail "$copy is a backup; restore it somewhere else first."
for part in gitea.dump data refs; do
    [[ -e $copy/$part ]] || fail "$copy holds no $part, so it is not a whole copy."
done
for secret in secret_key internal_token jwt_secret; do
    [[ -f $secrets/$secret ]] || fail "$secrets holds no $secret."
done
gitea_image=$(docker inspect --format '{{.Config.Image}}' gitea)
db_image=$(docker inspect --format '{{.Config.Image}}' gitea-db)

cleanup() {
    docker rm --force --volumes "$name" "$name-db" >/dev/null 2>&1 || true
    docker volume rm --force "$name-pgdata" "$name-pgsocket" >/dev/null 2>&1 || true
}
cleanup
trap cleanup EXIT

hardened=(--pull never --network none --read-only --tmpfs /tmp
    --security-opt no-new-privileges:true --cap-drop ALL)

in_image() {
    docker run --rm "${hardened[@]}" --user 1100:1100 \
        --volume "$here:/srv/backup:ro" --volume "$copy/data:/copy:ro" \
        --entrypoint bash "$gitea_image" /srv/backup/repositories.sh "$1" /copy
}

# 1. The repositories, before anything opens them.
in_image fsck
refs=$(in_image refs)
listed=$(cat "$copy/refs")
if [[ $refs != "$listed" ]]; then
    diff <(printf '%s\n' "$refs") "$copy/refs" >&2 || true
    fail "the repositories' refs differ from the copy's list (above: < restored, > the list)."
fi
names=$(grep -v ' ' <<<"$refs")
mapfile -t repositories <<<"$names"
echo "check-copy: git fsck passed and the refs equal the list; repositories: ${#repositories[@]}"

# 2. The database. The image's first start runs initdb and a server of its own before the real
# one, so the dump waits for the line the image prints between them.
docker volume create "$name-pgdata" >/dev/null
docker volume create "$name-pgsocket" >/dev/null
docker run --detach --name "$name-db" "${hardened[@]}" --user postgres \
    --env POSTGRES_USER=gitea --env POSTGRES_DB=gitea --env POSTGRES_HOST_AUTH_METHOD=trust \
    --volume "$name-pgdata:/var/lib/postgresql" --volume "$name-pgsocket:/var/run/postgresql" \
    "$db_image" postgres -c listen_addresses= >/dev/null
ready=false
for _ in {1..60}; do
    logs=$(docker logs "$name-db" 2>&1)
    if grep -q 'PostgreSQL init process complete' <<<"$logs" \
        && docker exec "$name-db" pg_isready -q -U gitea -d gitea; then
        ready=true
        break
    fi
    sleep 1
done
$ready || fail "the throwaway PostgreSQL was not ready within a minute."
docker exec --interactive "$name-db" \
    pg_restore -U gitea -d gitea --exit-on-error --single-transaction <"$copy/gitea.dump"
echo "check-copy: the dump loaded"

# 3. Gitea, as docker-compose.yml runs it, on the copy and the restored secrets.
docker run --detach --name "$name" "${hardened[@]}" --user 1100:1100 --env USER=git \
    --volume "$clone/forge/gitea/config:/etc/gitea:ro" \
    --volume "$clone:/srv/shekel:ro" \
    --volume /opt/docker/gitea/gitleaks:/srv/gitleaks:ro \
    --volume "$copy/data:/var/lib/gitea" \
    --volume "$name-pgsocket:/var/run/postgresql" \
    --volume "$secrets/secret_key:/run/secrets/gitea_secret_key:ro" \
    --volume "$secrets/internal_token:/run/secrets/gitea_internal_token:ro" \
    --volume "$secrets/jwt_secret:/run/secrets/gitea_jwt_secret:ro" \
    "$gitea_image" >/dev/null
healthy=false
for _ in {1..60}; do
    if docker exec "$name" curl -fsS -o /dev/null -m 5 http://127.0.0.1:3000/api/healthz 2>/dev/null; then
        healthy=true
        break
    fi
    sleep 1
done
if ! $healthy; then
    docker logs --tail 20 "$name" >&2
    fail "the throwaway Gitea did not answer its health check within a minute."
fi
echo "check-copy: Gitea started and answers its health check"

# 4. check-gitea.sh, as the sessions' account, in every repository. Its token, with the scope its
# live one holds, exists only in the throwaway, which is removed with it.
token=$(docker exec "$name" gitea admin user generate-access-token --username shekel-session \
    --token-name restore-check --scopes write:repository --raw)
GITEA_TOKEN=$token "$here/check-gitea.sh" "$name" shekel-session "${repositories[@]}"
echo "check-copy: passed"
