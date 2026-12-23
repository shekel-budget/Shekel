#!/bin/bash
# restore-check.sh -- the forge's weekly restore test (task#4445; ruling#4436; runbook:
# forge/gitea/README.md).
#
# Restores the newest nightly copy of Gitea (backup.sh) and Gitea's secrets from the newest
# docker-stack snapshot in the OFF-SITE restic repository, the one a rebuild of this machine
# restores from, and runs check-copy.sh on them, by the set the copy holds: a throwaway Gitea, with
# no network, that must start, pass its checks and refuse a planted secret in every repository.
# Before that it requires the copy to be under 48 hours old, so a nightly backup that stopped
# running fails here too, and not to be named for a time still to come, which would hide that. It
# requires the restored secrets to equal the live ones as well: SECRET_KEY alone decrypts each
# account's second factor, which no check of the throwaway reads.
#
# Run as root by gitea-restore-check.service (gitea-restore-check.timer, Sundays 05:30), for the
# off-site repository's settings (EnvironmentFile=/etc/restic/offsite.env) and Gitea's uid-1100
# files, into its CacheDirectory, on disk rather than in memory, emptied when it starts and when
# it ends. Any failure alerts through the unit's OnFailure=notify-failure@%n.service.
set -euo pipefail
shopt -s inherit_errexit

self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"
work="${CACHE_DIRECTORY:?run me as gitea-restore-check.service, which makes the folder to restore into}"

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
restic restore "$snapshot:$copies" --target "$work/copies"
restic restore "$snapshot:$secrets" --target "$work/secrets"

stamp=$(find "$work/copies" -mindepth 1 -maxdepth 1 -name '20*Z' -printf '%f\n' | LC_ALL=C sort | tail -n 1)
[[ -n $stamp ]] || fail "snapshot $snapshot holds no copy in $copies."
# STAMP is 2026-12-15T064012Z: date reads it once the time has its colons back.
made=$(date -u -d "${stamp:0:13}:${stamp:13:2}:${stamp:15:2}Z" +%s)
now=$(date +%s)
# One made while the clock was ahead stays the newest, and under 48 hours old, until its time comes.
((made <= now)) || fail "the newest copy, $stamp, is named for a time still to come, so the clock was wrong when it was made, or is now." \
    "Once the clock is right, remove that copy from $copies: until then no newer one is checked."
age=$(((now - made) / 3600))
((age < 48)) || fail "the newest copy, $stamp, is $age hours old: is gitea-backup.timer running?"
echo "restore-check: snapshot $snapshot, copy $stamp ($age hours old)"

for secret in secret_key internal_token jwt_secret; do
    cmp -s "$work/secrets/$secret" "$secrets/$secret" \
        || fail "the restored $secret differs from the live one."
done
echo "restore-check: the restored secrets equal the live ones"

copy=$work/copies/$stamp
"$here/check-copy.sh" "$copy" "$work/secrets" "$copy/set"
