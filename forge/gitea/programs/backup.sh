#!/bin/bash
# backup.sh -- the forge's nightly copy (task#4445; ruling#4436; runbook: forge/gitea/README.md).
#
# Gitea's documentation says it "must be shutdown during backup": a copy of a running Gitea can
# hold a pull request's record without its commits. So this stops Gitea, dumps its PostgreSQL,
# makes a btrfs reflink copy of its data folder and starts Gitea again, a few seconds in all; a push
# in them fails and is retried. Then it lists every repository's refs in the copy (repositories.sh),
# the list the weekly restore test requires a restored copy to equal (check-copy.sh).
#
# Each night's copy is a folder of copies/ named STAMP, its time in UTC, holding what it takes to
# stand the forge up again:
#   gitea.dump  the database, in pg_dump's custom format, uncompressed so restic dedups it from
#               night to night
#   data/       Gitea's data folder
#   refs        the list
#   set/        the frozen set Gitea ran by (common.sh): its images' pins, its settings and its
#               secret check
# It is made as .partial-STAMP and named STAMP only once whole and on the disk. The newest three are
# kept, and the night's snapshots, from 02:00, save them.
#
#   backup.sh                  the nightly copy: Gitea is started again once its files are copied
#   backup.sh --leave-stopped  the copy before an upgrade: Gitea is left stopped once the copy is
#                              whole, so nothing is written between the copy and the upgrade, and
#                              the copy is what a rollback puts back
#
# It runs as root, by gitea-backup.service each night (gitea-backup.timer, 01:40), and holds the
# forge's lock throughout, so nothing else starts or stops Gitea meanwhile. It fails, which alerts,
# unless Gitea and its database are running when it begins (a Gitea someone stopped is left
# stopped), Gitea stops cleanly, and Gitea is healthy afterwards. Once it has stopped Gitea,
# whatever ends it but a kill outright starts Gitea again, with --leave-stopped too until the copy
# is whole: an upgrade never starts from a copy that failed.
set -euo pipefail
shopt -s inherit_errexit

if (($# == 1)) && [[ $1 == --leave-stopped ]]; then
    leave_stopped=true
elif (($# == 0)); then
    leave_stopped=false
else
    echo "usage: backup.sh [--leave-stopped]" >&2
    exit 2
fi
self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"
kept=3

take_turns
running=$(docker inspect --format '{{.State.Running}}' gitea)
[[ $running == true ]] || fail "Gitea is not running, so no copy is made and it is left stopped."
running=$(docker inspect --format '{{.State.Running}}' gitea-db)
[[ $running == true ]] || fail "Gitea's database is not running, so no copy is made."
# What Gitea runs by is what compose made its container from. sets/current can be the set before it:
# a bring-up killed at its last step leaves it so.
set=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' gitea)
[[ $set == "$sets"/* ]] || fail "Gitea runs by $set, which is no frozen set, so no copy is made."
compose_for live "$set"

# start_gitea: have Gitea up and healthy, by the set it ran by; it is also the EXIT trap while Gitea
# is stopped. Docker finishes a stop whose client was killed, and a start sent before it has is lost
# (measured 2026-12-23). Another stop waits for it, and stops nothing already stopped.
start_gitea() {
    docker stop gitea >/dev/null
    "${compose[@]}" "${up[@]}" gitea \
        || fail "Gitea did not come up again: docker logs gitea says why."
}

# A run that died part-way leaves its partial folder, which nothing reads.
find "$copies" -mindepth 1 -maxdepth 1 -name '.partial-*' -exec rm -rf -- {} +
stamp=$(date -u +%Y-%m-%dT%H%M%SZ)
partial=$copies/.partial-$stamp
mkdir "$partial"
cp -a "$set" "$partial/set"

trap start_gitea EXIT
stopped=$(date +%s%N)
docker stop gitea >/dev/null
# 0 is a clean shutdown; 137 is the kill after its grace (the compose file's), mid-write.
code=$(docker inspect --format '{{.State.ExitCode}}' gitea)
[[ $code == 0 ]] || fail "Gitea did not stop cleanly (exit code $code), so its copy may be torn."
docker exec gitea-db pg_dump -U gitea -Fc -Z0 gitea >"$partial/gitea.dump"
cp -a --reflink=always "$data" "$partial/data"
if ! $leave_stopped; then
    start_gitea
    trap - EXIT
    now=$(date +%s%N)
    echo "backup: Gitea was healthy again $(((now - stopped) / 1000000)) ms after it was stopped"
fi

repositories refs "$set" "$partial/data" >"$partial/refs"
count=$(grep -cv ' ' "$partial/refs") || fail "the copy's list of refs names no repository."
sync --file-system "$partial"
mv "$partial" "$copies/$stamp"
if $leave_stopped; then
    trap - EXIT
    echo "backup: Gitea is left stopped, as asked; \`docker start gitea\` starts it as it was"
fi
old=$(find "$copies" -mindepth 1 -maxdepth 1 -name '20*Z' | LC_ALL=C sort | head -n -"$kept")
if [[ -n $old ]]; then
    mapfile -t old <<<"$old"
    rm -rf -- "${old[@]}"
fi
echo "backup: $copies/$stamp made; repositories in it: $count"
