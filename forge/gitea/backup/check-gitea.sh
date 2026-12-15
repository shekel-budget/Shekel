#!/bin/bash
# Checks a running Gitea (plan#4445, plan#4446; runbook: forge/gitea/README.md).
#
#   GITEA_TOKEN=TOKEN check-gitea.sh CONTAINER USER REPOSITORY...
#
# CONTAINER is a running Gitea with Shekel's settings and secret check: the live one after an
# upgrade or after a copy is put back (`gitea`, in the scratch repository), or the weekly restore
# test's throwaway (check-copy.sh, in every repository). USER is shekel-session in both (ruling
# plan#4605), pushing with GITEA_TOKEN; each REPOSITORY is OWNER/NAME.git. It requires, in order:
#   - Gitea answers its health check;
#   - `gitea doctor check` runs its four read-only checks and each passes; Gitea 28.4 marks no
#     check default, so a bare `gitea doctor check` runs none and passes (measured 2026-12-14);
#   - in each REPOSITORY, a commit pushes; a tag on it is refused by the repository's tag rule
#     (ruling plan#4468), through Gitea's tag API and through a push, each by the rule's own words;
#     and a commit holding a made-up key is refused by the secret check, so the repository's check
#     is in place and runs. git skips a hook that lost its executable bit without a word, and the
#     doctor's hook check passed one (measured 2026-12-14): only the refused push finds it. A push
#     runs Gitea's own hook too, which calls Gitea with its INTERNAL_TOKEN, and which refuses the
#     protected tag. The clean commit's branch is deleted again, so the repository's refs are left
#     as they were.
# Everything runs in CONTAINER, over Gitea's own 127.0.0.1:3000, so a Gitea with no network is
# checked the same way as the live one.
set -euo pipefail

if (($# < 3)); then
    echo "usage: GITEA_TOKEN=TOKEN check-gitea.sh CONTAINER USER REPOSITORY..." >&2
    exit 2
fi
name=$1
user=$2
shift 2
: "${GITEA_TOKEN:?set GITEA_TOKEN to the token USER pushes with}"

fail() {
    printf 'check-gitea: %s\n' "$@" >&2
    exit 1
}

# 1. Its health check.
docker exec "$name" curl -fsS -o /dev/null -m 5 http://127.0.0.1:3000/api/healthz \
    || fail "$name does not answer its health check."
echo "check-gitea: $name answers its health check"

# 2. Gitea's own checks, each named.
doctor=$(docker exec "$name" gitea doctor check --run storages --run check-db-consistency \
    --run hooks --run check-commit-graphs 2>&1) || {
    printf '%s\n' "$doctor" >&2
    fail "gitea doctor check failed."
}
grep -q 'All done (checks: 4)' <<<"$doctor" || {
    printf '%s\n' "$doctor" >&2
    fail "gitea doctor check did not run its four checks."
}
echo "check-gitea: gitea doctor check passed its four checks"

# 3. The secret check, in each repository.
for repository in "$@"; do
    docker exec --interactive --env PROBE_USER="$user" --env PROBE_TOKEN="$GITEA_TOKEN" "$name" \
        bash -s "$repository" <<'PROBE'
set -euo pipefail
url="http://$PROBE_USER:$PROBE_TOKEN@127.0.0.1:3000/$1"
export HOME=/tmp GIT_AUTHOR_NAME="check-gitea" GIT_AUTHOR_EMAIL=check-gitea@forge.invalid
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
git init -q
printf 'a clean probe\n' >probe.txt
git add probe.txt
git commit -q -m "check-gitea: a clean probe"
if ! out=$(git push "$url" HEAD:refs/heads/check-gitea-clean 2>&1); then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $1: a clean commit was refused" >&2
    exit 1
fi
# The tag rule, while the clean commit's branch stands for the tag API to name.
answer=$(curl -sS -m 10 -w '\n%{http_code}' -X POST -H "Authorization: token $PROBE_TOKEN" \
    -H 'Content-Type: application/json' \
    --data '{"tag_name":"check-gitea-tag","target":"check-gitea-clean"}' \
    "http://127.0.0.1:3000/api/v1/repos/${1%.git}/tags")
code=${answer##*$'\n'}
if [[ $code != 422 ]] || ! grep -q 'user not allowed to create protected tag' <<<"$answer"; then
    printf '%s\n' "${answer%$'\n'*}" >&2
    echo "check-gitea: $1: the tag API answered $code, not the tag rule's refusal" >&2
    exit 1
fi
if out=$(git push "$url" HEAD:refs/tags/check-gitea-tag 2>&1); then
    echo "check-gitea: $1: a tag's push was NOT refused" >&2
    exit 1
fi
if ! grep -q 'Tag check-gitea-tag is protected' <<<"$out"; then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $1: the tag's push was refused, but not by the tag rule" >&2
    exit 1
fi
if ! out=$(git push "$url" --delete refs/heads/check-gitea-clean 2>&1); then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $1: the clean commit's branch could not be deleted" >&2
    exit 1
fi
# Written in two pieces, so this file holds nothing gitleaks reads as a key.
printf 'aws_access_key_id = %s%s\n' AKIA QZ7XP2LM4RT6WN3K >probe.txt
git commit -q -a -m "check-gitea: a made-up key"
if out=$(git push "$url" HEAD:refs/heads/check-gitea-key 2>&1); then
    echo "check-gitea: $1: a commit holding a made-up key was NOT refused" >&2
    exit 1
fi
if ! grep -q 'secret check:' <<<"$out"; then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $1: the key's push was refused, but not by the secret check" >&2
    exit 1
fi
echo "check-gitea: $1: a clean commit pushed, its tag was refused, and a made-up key was refused"
PROBE
done
echo "check-gitea: passed"
