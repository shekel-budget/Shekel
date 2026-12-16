#!/bin/bash
# The forge's nightly backup (plan#4445; ruling plan#4436; runbook: forge/gitea/README.md).
#
# Gitea's documentation says it "must be shutdown during backup": a copy of a running Gitea can
# hold a pull request's record without its commits. So this stops Gitea, dumps its PostgreSQL,
# makes a btrfs reflink copy of its data folder and starts Gitea again, a few seconds in all (a
# stop took 0.2 s and a start 3 s, measured 2026-12-14); a push in them fails and is retried.
# Then it lists every repository's refs in the copy (repositories.sh), the list the weekly restore
# test requires a restored copy to equal (check-copy.sh).
#
# Each night's copy is a folder /opt/docker/backups/gitea/STAMP, STAMP its time in UTC, holding
# gitea.dump (pg_dump's custom format, uncompressed so restic dedups it from night to night, as
# /opt/docker/scripts/dump-databases.sh does), data/ and refs. It is made as .partial-STAMP and
# renamed only once whole. The newest three are kept; restic takes them at 02:00 (local) and
# 02:45 (off-site). The live data folder carries .nobackup, which both restic jobs honour, so the
# copy's is removed: a copy holding one would be skipped too.
#
#   backup.sh                  the nightly copy: Gitea is started again once its files are copied
#   backup.sh --leave-stopped  the copy before an upgrade: Gitea is left stopped once the copy is
#                              whole, so nothing is written between the copy and the upgrade, and
#                              the copy is what a rollback puts back (runbook: "Upgrades")
#
# Run as root: by gitea-backup.service (gitea-backup.timer, 01:40), or by hand with sudo before an
# upgrade. The data folder is uid 1100's, 0700, and the host's cp makes the reflink. It fails, which
# alerts through the unit's OnFailure=notify-failure@%n.service, unless Gitea and its database are
# running when it begins (a Gitea someone stopped is left stopped), Gitea stops cleanly, and Gitea
# answers its health check afterwards. Once it has stopped Gitea, any failure starts it again, with
# --leave-stopped too until the copy is whole: an upgrade never starts from a copy that failed.
set -euo pipefail

if (($# == 1)) && [[ $1 == --leave-stopped ]]; then
    leave_stopped=true
elif (($# == 0)); then
    leave_stopped=false
else
    echo "usage: backup.sh [--leave-stopped]" >&2
    exit 2
fi

data=/opt/docker/gitea/data
into=/opt/docker/backups/gitea
keep=3
self=$(readlink -f "$0")
here=${self%/*}

fail() {
    printf 'gitea-backup: %s\n' "$@" >&2
    exit 1
}

# Gitea answers its health check within a minute of starting. Also the EXIT trap while Gitea is
# stopped, so a failure part-way still starts it. curl is silent: its first tries meet a Gitea
# still starting, and only the minute's end is a failure.
start_gitea() {
    docker start gitea >/dev/null
    for _ in {1..60}; do
        if curl -fs -o /dev/null -m 5 http://127.0.0.1:3000/api/healthz; then
            return 0
        fi
        sleep 1
    done
    fail "Gitea did not answer its health check within a minute of starting."
}

state=$(docker inspect --format '{{.State.Running}}' gitea)
[[ $state == true ]] || fail "Gitea is not running, so no copy is made and it is left stopped."
state=$(docker inspect --format '{{.State.Running}}' gitea-db)
[[ $state == true ]] || fail "Gitea's database is not running, so no copy is made."
image=$(docker inspect --format '{{.Config.Image}}' gitea)

umask 077
mkdir -p "$into"
chmod 0700 "$into"
# A run that died part-way leaves its partial folder, which no later run reads.
find "$into" -mindepth 1 -maxdepth 1 -name '.partial-*' -exec rm -rf -- {} +
stamp=$(date -u +%Y-%m-%dT%H%M%SZ)
partial=$into/.partial-$stamp
mkdir "$partial"

trap start_gitea EXIT
stopped=$(date +%s%N)
docker stop --time 60 gitea >/dev/null
# 0 is a clean shutdown; 137 is the kill after the minute's grace, mid-write.
code=$(docker inspect --format '{{.State.ExitCode}}' gitea)
[[ $code == 0 ]] || fail "Gitea did not stop cleanly (exit code $code), so its copy may be torn."
docker exec gitea-db pg_dump -U gitea -Fc -Z0 gitea >"$partial/gitea.dump"
cp -a --reflink=always "$data" "$partial/data"
if ! $leave_stopped; then
    trap - EXIT
    start_gitea
    now=$(date +%s%N)
    echo "gitea-backup: Gitea was stopped for $(((now - stopped) / 1000000)) ms"
fi

rm -f "$partial/data/.nobackup"
left=$(find "$partial" -name .nobackup)
[[ -z $left ]] || fail "the copy holds a .nobackup, which restic would skip: $left"

docker run --rm --pull never --network none --read-only --tmpfs /tmp \
    --security-opt no-new-privileges:true --cap-drop ALL --user 1100:1100 \
    --volume "$here:/srv/backup:ro" --volume "$partial/data:/copy:ro" \
    --entrypoint bash "$image" /srv/backup/repositories.sh refs /copy >"$partial/refs"

mv "$partial" "$into/$stamp"
if $leave_stopped; then
    trap - EXIT
    echo "gitea-backup: Gitea is left stopped, as asked; \`docker start gitea\` starts it as it was"
fi
old=$(find "$into" -mindepth 1 -maxdepth 1 -name '20*Z' | LC_ALL=C sort | head -n -"$keep")
if [[ -n $old ]]; then
    mapfile -t old <<<"$old"
    rm -rf -- "${old[@]}"
fi
count=$(grep -cv ' ' "$into/$stamp/refs")
echo "gitea-backup: $into/$stamp made; repositories in it: $count"
