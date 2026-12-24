#!/bin/bash
# put-back.sh -- put a copy of the forge back as the live one (step#5338; runbook:
# forge/gitea/README.md). The package homelab-forge names it homelab-forge-put-back.
#
#   homelab-forge-put-back COPY [SET]
#
# COPY is a copy backup.sh made (gitea.dump, data/, refs, set/), in copies/ or wherever restic
# restored it. The forge is brought up by the set in it, the one it was made under, so an older copy
# comes back with the versions that wrote it; or by SET, when that is given, as the upgrade gives it
# the new one. The installed set, given so, is refused unless pacman finds it whole. It is what goes
# back after a failed upgrade, what a rebuilt machine is filled from, and how an upgrade moves
# (upgrade.sh).
#
# What was written to Gitea since the copy is lost from it. The data folder it replaces is kept, as
# data.replaced-STAMP: the git objects pushed since are in it. Its path, alone, is on standard
# output once the forge is up; what this says is on standard error. However it ends once it has its
# turn, but killed outright, it names there every other such folder that stands, its own too where it
# failed: nothing else removes one, and no snapshot holds one.
#
# Nothing is changed until the whole copy is known to go in: the dump is read to its end by the
# set's own pg_restore, and the data is copied beside the live folder, where its refs must equal the
# copy's list. Then Gitea's container is removed, and its database's; the database's volume is made
# again and loaded, all or nothing; the data folders are swapped; the set becomes the only one, so
# the bring-up has no other version's to fall back to; and Gitea's container is made last. So while
# Gitea has no container a copy is part-way back, however this ended: the bring-up refuses to start
# it (bring-up.sh), and this, run again, finishes.
#
# It runs as root and holds the forge's lock throughout. homelab-forge.service is not started: it
# would bring the installed set up at once, which may be what the copy is put back to escape. It
# does at its next start, or, where that set pins another image, fails and leaves the forge as it
# is.
set -euo pipefail
shopt -s inherit_errexit

if (($# < 1 || $# > 2)); then
    echo "usage: homelab-forge-put-back COPY [SET]" >&2
    exit 2
fi
copy=$(readlink -m "$1")
set=$(readlink -m "${2:-$1/set}")
self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"
exec 3>&1 >&2
partial=$data.partial

whole "$copy" "$set"
take_turns

down=false
named=
ended() {
    local aside
    rm -rf "$partial"
    if $down; then
        say "the copy is part-way back, and Gitea is down until one is put back: run this again."
    fi
    aside=$(find "$state" -mindepth 1 -maxdepth 1 -name "${data##*/}.replaced-*" ! -path "$named" \
        | LC_ALL=C sort)
    if [[ -n $aside ]]; then
        mapfile -t aside <<<"$aside"
        say "data folders set aside, each to be removed once nothing in it is wanted:" "${aside[@]}"
    fi
}
trap ended EXIT

frozen=$(frozen_set "$set")
compose_for live "$frozen"
"${compose[@]}" "${pull[@]}"

# 1. The copy is whole, and its data is ready to go in.
postgres=$(image db "$frozen")
docker "${sealed[@]}" --interactive --user postgres --entrypoint pg_restore "$postgres" \
    --exit-on-error --file=/dev/null <"$copy/gitea.dump" \
    || fail "the dump in $copy does not read to its end, so nothing was changed."
rm -rf "$partial"
cp -a --reflink=auto "$copy/data" "$partial"
same_refs "$frozen" "$partial" "$copy/refs" >/dev/null

say "putting $copy back, by $frozen" \
    "Gitea stops, and its database and data folder become the copy's: what was written since is lost from it."

# 2. The containers go, Gitea's first: while it stands, nothing else has been changed.
down=true
"${compose[@]}" rm --stop --force gitea
"${compose[@]}" rm --stop --force db

# 3. The database.
docker volume rm --force gitea-pgdata >/dev/null
docker volume create gitea-pgdata >/dev/null
load "$copy"

# 4. The data folder. An empty one, as the package makes it on a new machine, is not kept.
[[ ! -d $data ]] || rmdir --ignore-fail-on-non-empty "$data"
replaced=
if [[ -d $data ]]; then
    replaced=$data.replaced-$(date -u +%Y-%m-%dT%H%M%S.%3NZ)
    mv -T "$data" "$replaced"
fi
mv -T "$partial" "$data"
keep "$frozen"
# On the disk before Gitea has a container, which says that they are.
sync --file-system "$state"
down=false

# 5. Gitea.
"${compose[@]}" "${up[@]}" || fail \
    "the copy is in place, but the forge did not come up on it from $frozen: docker logs gitea says why."
say "the forge is up from $frozen, as $copy holds it"
if [[ -n $replaced ]]; then
    say "the data folder it replaced is kept, to be removed once nothing in it is wanted:"
    echo "$replaced" >&3
    named=$replaced
fi
