#!/bin/bash
# bring-up.sh -- bring the forge, Gitea and its database, up from the approved set (step#5338;
# runbook: forge/gitea/README.md).
#
# homelab-forge.service runs it at each boot, and homelab-apply restarts that unit when it installs
# a change to the package, which is how a change to the forge's files reaches Gitea. It takes its
# turn (common.sh), so an apply during the nightly copy waits for the copy to end. Then:
#
#   1. It freezes the installed set (freeze-set.sh), which refuses a package pacman does not find
#      whole.
#   2. It refuses, leaving the containers as they are, when the forge is not here to bring up:
#      Gitea's data folder is empty, or a service of the set has no container. Then a copy is to be
#      put back first. Bringing it up would start Gitea on no repositories beside a full database,
#      or PostgreSQL on an empty volume. It refuses too when the set pins another image than a
#      container runs: a new version is an upgrade, which copies and rehearses first, and nothing
#      can bring the old version back up on data the new one has changed.
#   3. `docker compose up` from the frozen set, which makes again only a container whose settings
#      changed, and waits until each is healthy. Then every other set is removed.
#   4. If that fails, it brings the set Gitea last came up from up again, so the forge keeps
#      running, and exits 1 all the same, which alerts: what is installed is not what runs.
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
installed=$(homelab-apply-hold "$here/freeze-set.sh") \
    || fail "nothing was brought up, and Gitea is as it was."

compose=(docker compose --file "$installed/$compose_file")
held=$(find "$data" -mindepth 1 -maxdepth 1 -print -quit)
[[ -n $held ]] || fail "$data is empty, so the forge is not brought up: put a copy back first."

wanted=$("${compose[@]}" config --services)
wanted=$(sort <<<"$wanted")
made=$("${compose[@]}" ps --all --services)
made=$(sort <<<"$made")
missing=$(comm -23 <(echo "$wanted") <(echo "$made"))
[[ -z $missing ]] || fail \
    "no container is made for ${missing//$'\n'/, }, so the forge is not brought up: put a copy back first."

wanted=$("${compose[@]}" config --images)
wanted=$(sort -u <<<"$wanted")
containers=$("${compose[@]}" ps --all --quiet)
mapfile -t containers <<<"$containers"
running=$(docker inspect --format '{{.Config.Image}}' "${containers[@]}")
running=$(sort -u <<<"$running")
[[ $wanted == "$running" ]] || fail \
    "the installed set pins an image that is not the one running, so the forge is left as it is: upgrade it." \
    "installed: ${wanted//$'\n'/, }" "running: ${running//$'\n'/, }"

# A run that died while compose made a container again leaves the new one beside the old, never
# started, and compose's next `up` fails on it (measured 2026-12-23), so it is removed first.
docker ps --all --quiet --filter "label=com.docker.compose.project=$project" \
    --filter status=created | xargs -r docker rm >/dev/null

# A container gives its verdict within about two minutes of starting (the compose file's health
# checks); the limit is for one that never does.
up=(up --detach --wait --wait-timeout 180 --pull never)
before=$(readlink -e "$sets/current") || before=
if "${compose[@]}" "${up[@]}"; then
    keep "$installed"
    echo "bring-up: the forge is up from $installed"
    exit 0
fi
[[ -n $before && $before != "$installed" ]] || fail \
    "the forge did not come up from $installed, and there is no other set to bring it up from."
docker compose --file "$before/$compose_file" "${up[@]}" || fail \
    "the forge came up neither from $installed nor from the set before it, $before."
fail "the forge did not come up from $installed, the installed set, so it runs from the one before it, $before."
