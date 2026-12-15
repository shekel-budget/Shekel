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
#   - `gitea doctor check` runs its four read-only checks and each passes; Gitea 28.4 marks no
#     check default, so a bare `gitea doctor check` runs none and passes (measured 2026-12-14);
#   - in every repository, as an administrator made in the throwaway, a commit pushes, and a
#     commit holding a made-up key is refused by the secret check, so each repository's check is
#     in place and runs. A push runs Gitea's own hook too, which calls Gitea with the restored
#     INTERNAL_TOKEN.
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
echo "check-copy: git fsck passed and the refs equal the list, in ${#repositories[@]} repositories"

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

# 4. Gitea's own checks, each named.
doctor=$(docker exec "$name" gitea doctor check --run storages --run check-db-consistency \
    --run hooks --run check-commit-graphs 2>&1) || {
    printf '%s\n' "$doctor" >&2
    fail "gitea doctor check failed."
}
grep -q 'All done (checks: 4)' <<<"$doctor" || {
    printf '%s\n' "$doctor" >&2
    fail "gitea doctor check did not run its four checks."
}
echo "check-copy: gitea doctor check passed its four checks"

# 5. The secret check, in every repository. The administrator and its token exist only in the
# throwaway, which is removed with them.
docker exec "$name" gitea admin user create --admin --username restore-check \
    --email restore-check@forge.invalid --random-password --must-change-password=false >/dev/null
token=$(docker exec "$name" gitea admin user generate-access-token --username restore-check \
    --token-name probe --scopes write:repository --raw)
for repository in "${repositories[@]}"; do
    docker exec --interactive --env PROBE_TOKEN="$token" "$name" bash -s "$repository" <<'PROBE'
set -euo pipefail
url="http://restore-check:$PROBE_TOKEN@127.0.0.1:3000/$1"
export HOME=/tmp GIT_AUTHOR_NAME="restore check" GIT_AUTHOR_EMAIL=restore-check@forge.invalid
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
work=$(mktemp -d)
cd "$work"
git init -q
printf 'a clean probe\n' >probe.txt
git add probe.txt
git commit -q -m "restore check: a clean probe"
if ! out=$(git push "$url" HEAD:refs/heads/restore-check-clean 2>&1); then
    printf '%s\n' "$out" >&2
    echo "check-copy: $1: a clean commit was refused" >&2
    exit 1
fi
# Written in two pieces, so this file holds nothing gitleaks reads as a key.
printf 'aws_access_key_id = %s%s\n' AKIA QZ7XP2LM4RT6WN3K >probe.txt
git commit -q -a -m "restore check: a made-up key"
if out=$(git push "$url" HEAD:refs/heads/restore-check-key 2>&1); then
    echo "check-copy: $1: a commit holding a made-up key was NOT refused" >&2
    exit 1
fi
if ! grep -q 'secret check:' <<<"$out"; then
    printf '%s\n' "$out" >&2
    echo "check-copy: $1: the key's push was refused, but not by the secret check" >&2
    exit 1
fi
echo "check-copy: $1: a clean commit pushed, and a made-up key was refused"
PROBE
done
echo "check-copy: passed"
