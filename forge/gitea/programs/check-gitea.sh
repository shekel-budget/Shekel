#!/bin/bash
# check-gitea.sh -- check a running Gitea (task#4445, task#4446; runbook: forge/gitea/README.md).
#
#   GITEA_TOKEN=TOKEN check-gitea.sh CONTAINER USER REPOSITORY...
#
# CONTAINER is a running Gitea with Shekel's settings and secret check: the live one after an
# upgrade or after a copy is put back (`gitea`, in the scratch repository), or the weekly restore
# test's throwaway (check-copy.sh, in every repository). It needs Docker and no other power of
# root's. USER is shekel-session in both
# (ruling#4605), pushing with GITEA_TOKEN; each REPOSITORY is OWNER/NAME.git. It requires, in order:
#   - Gitea answers its health check;
#   - `gitea doctor check` runs its four read-only checks and each passes; Gitea 28.4 marks no
#     check default, so a bare `gitea doctor check` runs none and passes (measured 2026-12-14);
#   - in each REPOSITORY, a commit pushes; a tag on it is refused by the repository's tag rule
#     (ruling#4468), through Gitea's tag API and through a push, each by the rule's own words;
#     and a commit holding a made-up key is refused by the secret check, so the check runs there.
#     git too old to read the check's setting (config/app.ini, [git.config]) skips it without a
#     word (measured 2026-12-23, git 2.53), so only the refused push shows that it ran. The doctor
#     above writes that setting from app.ini into Gitea's git configuration again (measured
#     2026-12-23), so a file that had lost it is the container's health check's to find, not this
#     push's. A push runs Gitea's own hook too, which calls Gitea with its INTERNAL_TOKEN and
#     refuses the protected tag. git skips that one without a word once it loses its executable
#     bit, which the doctor's hook check passed (measured 2026-12-14) and the tag's push finds.
# The repository's refs are left as they were, however the check ends: none of the probe's refs may
# stand before it pushes, so each one standing when it ends is its own, and is deleted. A
# repository with no branch fails before any push: Gitea makes the first branch pushed into one its
# default branch, which it then refuses to delete (measured 2026-12-15), so the probe could not
# leave it as it found it.
# GITEA_TOKEN reaches no command line, where any user on the host could read it: docker passes it by
# name, git asks a credential helper that reads it from the environment, and curl reads its header
# from a pipe (measured 2026-12-15).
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
self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"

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
    docker exec --interactive --env PROBE_USER="$user" --env GITEA_TOKEN "$name" \
        bash -s "$repository" <<'PROBE'
set -euo pipefail
repository=$1
url="http://127.0.0.1:3000/$repository"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export HOME=$work GIT_AUTHOR_NAME="check-gitea" GIT_AUTHOR_EMAIL=check-gitea@forge.invalid
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
# Each git asks this helper for the account and its token, which it reads from the environment as
# it runs: in the URL, they would be on git's command line.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper
export GIT_CONFIG_VALUE_0='!f() { test "$1" = get &&
    printf "username=%s\npassword=%s\n" "$PROBE_USER" "$GITEA_TOKEN"; }; f'
clean=refs/heads/check-gitea-clean
tag=refs/tags/check-gitea-tag
key=refs/heads/check-gitea-key
# The probe's refs among `git ls-remote`'s lines.
own() {
    awk -v clean="$clean" -v tag="$tag" -v key="$key" \
        '$2 == clean || $2 == tag || $2 == key { print $2 }'
}
listing=$(git ls-remote "$url") || {
    echo "check-gitea: $repository: its refs could not be read" >&2
    exit 1
}
if ! grep -q $'\trefs/heads/' <<<"$listing"; then
    echo "check-gitea: $repository: it holds no branch, so it is not checked: Gitea would make" \
        "the probe's branch its default branch, which it refuses to delete. Check it once its" \
        "first branch is pushed." >&2
    exit 1
fi
mapfile -t left < <(own <<<"$listing")
if ((${#left[@]})); then
    echo "check-gitea: $repository: it holds ${left[*]}, which a check stopped part-way left:" \
        "delete each, then check again" >&2
    exit 1
fi
# None of them stands, so each that stands from here on is the probe's own: delete them, however the
# check ends.
unmake() {
    local listing made out
    listing=$(git ls-remote "$url") || {
        echo "check-gitea: $repository: its refs could not be read to delete the probe's" >&2
        return 1
    }
    mapfile -t made < <(own <<<"$listing")
    ((${#made[@]})) || return 0
    if ! out=$(git push "$url" --delete "${made[@]}" 2>&1); then
        printf '%s\n' "$out" >&2
        echo "check-gitea: $repository: the probe's ${made[*]} could not be deleted" >&2
        return 1
    fi
}
leave() {
    local status=$?
    unmake || status=1
    rm -rf "$work"
    exit "$status"
}
trap leave EXIT
mkdir "$work/repository"
cd "$work/repository"
git init -q
printf 'a clean probe\n' >probe.txt
git add probe.txt
git commit -q -m "check-gitea: a clean probe"
if ! out=$(git push "$url" "HEAD:$clean" 2>&1); then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $repository: a clean commit was refused" >&2
    exit 1
fi
# The tag rule, while the clean commit's branch stands for the tag API to name.
answer=$(printf 'Authorization: token %s\n' "$GITEA_TOKEN" |
    curl -sS -m 10 -w '\n%{http_code}' -X POST -H @- -H 'Content-Type: application/json' \
        --data '{"tag_name":"check-gitea-tag","target":"check-gitea-clean"}' \
        "http://127.0.0.1:3000/api/v1/repos/${repository%.git}/tags")
code=${answer##*$'\n'}
if [[ $code != 422 ]] || ! grep -q 'user not allowed to create protected tag' <<<"$answer"; then
    printf '%s\n' "${answer%$'\n'*}" >&2
    echo "check-gitea: $repository: the tag API answered $code, not the tag rule's refusal" >&2
    exit 1
fi
if out=$(git push "$url" "HEAD:$tag" 2>&1); then
    echo "check-gitea: $repository: a tag's push was NOT refused" >&2
    exit 1
fi
if ! grep -q 'Tag check-gitea-tag is protected' <<<"$out"; then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $repository: the tag's push was refused, but not by the tag rule" >&2
    exit 1
fi
# Written in two pieces, so this file holds nothing gitleaks reads as a key.
printf 'aws_access_key_id = %s%s\n' AKIA QZ7XP2LM4RT6WN3K >probe.txt
git commit -q -a -m "check-gitea: a made-up key"
if out=$(git push "$url" "HEAD:$key" 2>&1); then
    echo "check-gitea: $repository: a commit holding a made-up key was NOT refused" >&2
    exit 1
fi
if ! grep -q 'secret check:' <<<"$out"; then
    printf '%s\n' "$out" >&2
    echo "check-gitea: $repository: the key's push was refused, but not by the secret check" >&2
    exit 1
fi
unmake
echo "check-gitea: $repository: a clean commit pushed, its tag was refused, and a made-up key was refused"
PROBE
done
echo "check-gitea: passed"
