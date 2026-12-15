#!/bin/bash
# Lists or checks every repository in a copy of Gitea's data folder (plan#4445; runbook:
# forge/gitea/README.md).
#
#   repositories.sh refs DATA   prints each repository under DATA/git/repositories as
#                               OWNER/NAME.git on a line of its own, and each of its refs as
#                               "OWNER/NAME.git OBJECT REF", all sorted
#   repositories.sh fsck DATA   runs `git fsck --full` in each repository, and fails on the first
#                               that fails
#
# backup.sh writes the nightly copy's list with `refs`, and check-copy.sh requires a restored copy
# to print the same list, so one script makes the list both times. Both run it in Gitea's own
# image, as Gitea's uid, with no network: git there reads repositories its own user owns, and no
# git runs as root over Gitea's files.
#
# A copy holding no repository fails, since every check over it would pass having read nothing.
set -euo pipefail

if (($# != 2)) || [[ $1 != refs && $1 != fsck ]]; then
    echo "usage: repositories.sh refs|fsck DATA" >&2
    exit 2
fi
root=$2/git/repositories
if [[ ! -d $root ]]; then
    echo "repositories.sh: no $root" >&2
    exit 1
fi
# A command substitution, not `< <(...)`: set -e sees a find that fails here.
listing=$(cd "$root" && find . -mindepth 2 -maxdepth 2 -type d -name '*.git' | sed 's|^\./||' | LC_ALL=C sort)
if [[ -z $listing ]]; then
    echo "repositories.sh: no repository under $root" >&2
    exit 1
fi
mapfile -t repositories <<<"$listing"

case $1 in
    refs)
        {
            for repository in "${repositories[@]}"; do
                printf '%s\n' "$repository"
                git -C "$root/$repository" for-each-ref --format="$repository %(objectname) %(refname)"
            done
        } | LC_ALL=C sort
        ;;
    fsck)
        for repository in "${repositories[@]}"; do
            if ! git -C "$root/$repository" fsck --full --no-dangling --no-progress; then
                echo "repositories.sh: git fsck failed in $repository" >&2
                exit 1
            fi
        done
        ;;
esac
