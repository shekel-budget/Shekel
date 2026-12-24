#!/bin/bash
# bring-up.sh -- bring the forge, Gitea and its database, up from the approved set (step#5338;
# runbook: forge/gitea/README.md).
#
# homelab-forge.service runs it at each boot, and homelab-apply restarts that unit when it installs
# a change to the package, which is how a change to the forge's files reaches Gitea. It takes its
# turn (common.sh), so it waits for whatever else is starting, stopping or copying the forge. Then:
#
#   1. It freezes the installed set (freeze-set.sh), which refuses a package pacman does not find
#      whole.
#   2. It refuses, making no container again, when the forge is not here to bring up: Gitea's data
#      folder is empty, or Gitea or its database has no container. Then a copy is to be put back
#      first, or, after a rollback of /, the forge's own folder moved across. Bringing it up would
#      start Gitea on no repositories beside a full database, or PostgreSQL on an empty volume. It
#      refuses too when the set pins an image that no container runs: a new version, and a service
#      of a new image, is an upgrade (upgrade.sh), which copies and rehearses first, and nothing can
#      bring the old version back up on data the new one has changed. Then it starts the two
#      containers as they stand, since an upgrade that was killed can leave them stopped, which
#      Docker does not start at a boot.
#   3. `docker compose up` from the frozen set, which makes again only a container whose settings
#      changed, removes one whose service the set no longer has, and waits until each is healthy.
#      Then every other set is removed.
#   4. If that fails, it brings the set before it up again (sets/current), so the forge keeps
#      running, and exits 1 all the same, which alerts: what is installed is not what runs. There is
#      none at a first start, nor when the installed set is that one already, as after an upgrade
#      that failed in its move.
#
# It pulls no image: the containers it refuses to run without were made from the same ones. Run
# twice, or on a set already up, it changes nothing. A Gitea someone stopped is started.
set -euo pipefail
shopt -s inherit_errexit

if (($#)); then
    echo "usage: bring-up.sh" >&2
    exit 2
fi
self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"

take_turns
installed=$(frozen_set "$here/set")

compose_for live "$installed"
held=$(find "$data" -mindepth 1 -maxdepth 1 -print -quit)
[[ -n $held ]] || fail \
    "$data is empty, so the forge is not brought up: put a copy back first, unless / was rolled back. $rolled_back"

forge_stands
images
if [[ $pinned != "$running" ]]; then
    docker start gitea-db gitea >/dev/null || say "the forge could not be started as it was." >&2
    fail "the installed set pins an image that is not the one running, so the forge is left as it is: upgrade it." \
        "installed: $pinned" "running: $running"
fi

# A run that died while compose made a container again leaves the new one beside the old, never
# started, and compose's next `up` fails on it (measured 2026-12-23), so it is removed first.
docker ps --all --quiet --filter label=com.docker.compose.project=gitea \
    --filter status=created | xargs -r docker rm >/dev/null

before=$(readlink -e "$sets/current") || before=
if "${compose[@]}" "${up[@]}"; then
    keep "$installed"
    echo "bring-up: the forge is up from $installed"
    exit 0
fi
[[ -n $before && $before != "$installed" ]] || fail \
    "the forge did not come up from $installed, and there is no other set to bring it up from."
compose_for live "$before"
"${compose[@]}" "${up[@]}" || fail \
    "the forge came up neither from $installed nor from the set before it, $before."
fail "the forge did not come up from $installed, the installed set, so it runs from the one before it, $before."
