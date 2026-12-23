#!/bin/bash
# check-copy.sh -- check that a copy of Gitea restores (task#4445; ruling#4436; runbook:
# forge/gitea/README.md).
#
#   check-copy.sh COPY SECRETS SET
#
# COPY is a copy backup.sh made (gitea.dump, data/, refs), restored where it may be changed: the
# throwaway Gitea writes into it. SECRETS holds secret_key, internal_token and jwt_secret. SET is
# the set to run it by (common.sh): the copy's own, COPY/set, says whether the copy restores, and
# another whether the copy can go on under that one, as before an upgrade. It requires, in order:
#   - `git fsck --full` passes in every repository, and the refs equal the copy's list
#     (repositories.sh);
#   - a throwaway PostgreSQL loads gitea.dump;
#   - a throwaway Gitea starts on the copy and is healthy;
#   - it passes check-gitea.sh, as shekel-session with a token made in it, in every repository
#     (ruling#4605): its health check, four named `gitea doctor check` checks, and in each
#     repository a commit pushing, a tag on it refused by the tag rule and a made-up key refused by
#     the secret check. So every repository gives shekel-session Write and protects every tag name
#     from it, as the live one is checked after an upgrade; a repository that does not fails the
#     test. A push runs Gitea's own hook too, which calls Gitea with the restored INTERNAL_TOKEN.
#
# Both containers are the set's own, as its docker-compose.throwaway.yml has them: no network, and
# nothing of the live forge's. It asks nothing of the live one, so it runs on a machine that has
# none, and gets an image this machine lacks by the set's pins. The throwaway forge is removed when
# it ends, or when the next one begins, if it was killed. It holds the forge's lock: there is one
# throwaway forge at a time.
set -euo pipefail
shopt -s inherit_errexit

if (($# != 3)); then
    echo "usage: check-copy.sh COPY SECRETS SET" >&2
    exit 2
fi
copy=$(readlink -f "$1")
secrets_given=$(readlink -f "$2")
set=$(readlink -f "$3")
self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"

# The throwaway Gitea writes into the copy, so never into a backup itself.
[[ $copy != "$copies"/* ]] || fail "$copy is a backup; restore it somewhere else first."
for part in gitea.dump data refs; do
    [[ -e $copy/$part ]] || fail "$copy holds no $part, so it is not a whole copy."
done
for secret in secret_key internal_token jwt_secret; do
    [[ -f $secrets_given/$secret ]] || fail "$secrets_given holds no $secret."
done
[[ -f $set/docker-compose.throwaway.yml ]] || fail "$set is not a set: it holds no docker-compose.throwaway.yml."

take_turns
export THROWAWAY_DATA=$copy/data THROWAWAY_SECRETS=$secrets_given
compose_for throwaway "$set"
remove() {
    "${compose[@]}" down --volumes --remove-orphans --timeout 0
}
remove
trap remove EXIT
"${compose[@]}" pull --quiet --policy missing

# 1. The repositories, before anything opens them.
repositories fsck "$set" "$copy/data"
refs=$(repositories refs "$set" "$copy/data")
listed=$(cat "$copy/refs")
if [[ $refs != "$listed" ]]; then
    diff <(printf '%s\n' "$refs") "$copy/refs" >&2 || true
    fail "the repositories' refs differ from the copy's list (above: < restored, > the list)."
fi
names=$(grep -v ' ' <<<"$refs")
mapfile -t names <<<"$names"
echo "check-copy: git fsck passed and the refs equal the list; repositories: ${#names[@]}"

# 2. The database.
"${compose[@]}" "${up[@]}" db || fail "the throwaway PostgreSQL did not start."
"${compose[@]}" exec -T db \
    pg_restore -U gitea -d gitea --exit-on-error --single-transaction <"$copy/gitea.dump"
echo "check-copy: the dump loaded"

# 3. Gitea, on the copy and the secrets.
"${compose[@]}" "${up[@]}" gitea || {
    "${compose[@]}" logs --tail 20 gitea >&2
    fail "the throwaway Gitea did not come up healthy."
}
echo "check-copy: Gitea started and is healthy"

# 4. check-gitea.sh, as the sessions' account, in every repository. Its token, with the scope its
# live one holds, exists only in the throwaway, which is removed with it.
container=$("${compose[@]}" ps --format '{{.Name}}' gitea)
token=$("${compose[@]}" exec -T gitea gitea admin user generate-access-token \
    --username shekel-session --token-name restore-check --scopes write:repository --raw)
GITEA_TOKEN=$token "$here/check-gitea.sh" "$container" shekel-session "${names[@]}"
echo "check-copy: passed"
