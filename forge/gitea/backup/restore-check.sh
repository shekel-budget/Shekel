#!/bin/bash
# The forge's weekly restore test (plan#4445; ruling plan#4436; runbook: forge/gitea/README.md).
#
# Restores the newest nightly copy of Gitea (backup.sh) and Gitea's secrets from the newest
# docker-stack snapshot in the OFF-SITE restic repository, the one /opt/docker/RESTORE.md's
# rebuild restores from, and runs check-copy.sh on them: a throwaway Gitea, with no network, that
# must start, pass its checks and refuse a planted secret in every repository. Before that it
# requires the copy to be under 48 hours old, so a nightly backup that stopped running fails here
# too, and the restored secrets to equal the live ones: SECRET_KEY alone decrypts each account's
# second factor, which no check of the throwaway reads.
#
# Run as root by gitea-restore-check.service (gitea-restore-check.timer, Sundays 05:30), for the
# off-site repository's settings (EnvironmentFile=/etc/restic/offsite.env) and Gitea's uid-1100
# files, into its CacheDirectory, on disk rather than in memory, emptied when it starts and when
# it ends. Any failure alerts through the unit's OnFailure=notify-failure@%n.service.
set -euo pipefail

backups=/opt/docker/backups/gitea
secrets=/opt/docker/gitea/secrets
self=$(readlink -f "$0")
here=${self%/*}
work="${CACHE_DIRECTORY:?run me as gitea-restore-check.service, which makes the folder to restore into}"

fail() {
    printf 'gitea-restore-check: %s\n' "$@" >&2
    exit 1
}

empty() {
    find "$work" -mindepth 1 -delete
}
empty
trap empty EXIT

# One snapshot for both restores, named once, so a snapshot finishing in between cannot split
# them. restic exits 1 when no snapshot matches.
host=$(uname -n)
snapshot=$(restic snapshots latest --json --tag docker-stack --host "$host" | jq -r '.[0].id // empty')
[[ -n $snapshot ]] || fail "the off-site repository named no docker-stack snapshot of this host."
restic restore "$snapshot:$backups" --target "$work/backups"
restic restore "$snapshot:$secrets" --target "$work/secrets"

stamp=$(find "$work/backups" -mindepth 1 -maxdepth 1 -name '20*Z' -printf '%f\n' | LC_ALL=C sort | tail -n 1)
[[ -n $stamp ]] || fail "snapshot $snapshot holds no copy in $backups."
# STAMP is 2026-12-15T064012Z: date reads it once the time has its colons back.
made=$(date -u -d "${stamp:0:13}:${stamp:13:2}:${stamp:15:2}Z" +%s)
now=$(date +%s)
age=$(((now - made) / 3600))
((age < 48)) || fail "the newest copy, $stamp, is $age hours old: is gitea-backup.timer running?"
echo "gitea-restore-check: snapshot $snapshot, copy $stamp ($age hours old)"

for secret in secret_key internal_token jwt_secret; do
    cmp -s "$work/secrets/$secret" "$secrets/$secret" \
        || fail "the restored $secret differs from the live one."
done
echo "gitea-restore-check: the restored secrets equal the live ones"

"$here/check-copy.sh" "$work/backups/$stamp" "$work/secrets"
