#!/bin/bash
# upgrade.sh -- move the forge to the images its installed set pins (step#5338; runbook:
# forge/gitea/README.md). The package homelab-forge names it homelab-forge-upgrade.
#
#   homelab-forge-upgrade
#
# A pin moves by a pull request and homelab-apply, which installs the new set; bring-up.sh then
# refuses it, and the forge runs on as it was until this is run. With no pin to move it says so and
# does nothing. It runs as root, holds the forge's lock from its start to its last step, and:
#
#   1. gets the new images, while Gitea runs;
#   2. makes a copy, which leaves Gitea stopped (backup.sh --leave-stopped), so nothing is written
#      after it that the move would lose;
#   3. tries the new set on a second copy of that copy (check-copy.sh): the dump loads into the new
#      PostgreSQL, the new Gitea starts on it, and every repository passes the forge's checks;
#   4. puts the copy back under the new set (put-back.sh), which carries the database across a new
#      major of PostgreSQL too: another major cannot read its files, and can load its dump;
#   5. starts homelab-forge.service, which failed when the new set was installed.
#
# Gitea is down from step 2 to step 4. If a step up to the check fails, or this is told to stop
# before the move, Gitea is started as it was, on its old version. Once the move has begun it is not:
# the old version cannot run on what the new one has changed. It then says how to put the copy back,
# as it does at the end, and how long the copy stays: what a new version breaks may be found days
# later, and the copy is the only way back. Killed outright before the move, it leaves the forge
# stopped, and the next run of this, or of the unit, starts it.
set -euo pipefail
shopt -s inherit_errexit

if (($#)); then
    echo "usage: homelab-forge-upgrade" >&2
    exit 2
fi
self=$(readlink -f "$0")
here=${self%/*}
source "$here/common.sh"
rehearsal=$state/rehearsal

take_turns
installed=$(frozen_set "$here/set")
compose_for live "$installed"
forge_stands
images
if [[ $pinned == "$running" ]]; then
    say "the forge already runs the images the installed set pins, so there is nothing to upgrade: $running"
    exit 0
fi
say "upgrading the forge: Gitea stops for a minute or two while it is copied, tried and moved" \
    "from: $running" "to: $pinned"

# One that was killed may have left the forge stopped, and a stopped one is not copied.
ran_by=$(runs_by)
compose_for live "$ran_by"
"${compose[@]}" "${up[@]}" \
    || fail "the forge does not come up as it is, so it is not upgraded: docker logs gitea says why."
compose_for live "$installed"
"${compose[@]}" "${pull[@]}"

# as_it_was: the EXIT trap from the copy to the end of the move. put-back.sh removes Gitea's
# container before it changes anything else, so while the one there was stands, nothing has been
# changed, and it can be started.
as_it_was() {
    local now
    trap '' INT TERM HUP
    now=$(containers gitea --all)
    if [[ $now == "$before" ]]; then
        start_gitea "$ran_by"
    fi
    rm -rf "$rehearsal"
    # Last: a terminal that is gone takes no line, which ends this.
    if [[ $now == "$before" ]]; then
        say "the forge is not upgraded, and runs as it was: $running" >&2
    else
        say "the upgrade stopped after its move began. This puts the forge back as it was:" \
            "homelab-forge-put-back $copy" >&2
    fi
}
before=$(containers gitea --all)
# With a trap of its own, a signal waits until the program running now has ended, so Gitea is never
# started while a copy of it is still being made.
trap 'exit 1' INT TERM HUP
trap as_it_was EXIT
copy=$("$here/backup.sh" --leave-stopped)

rm -rf "$rehearsal"
cp -a --reflink=auto "$copy" "$rehearsal"
"$here/check-copy.sh" "$rehearsal" "$secrets" "$installed" \
    || fail "the new set failed its check on a copy of the forge (above)."
rm -rf "$rehearsal"

# What put-back.sh sets aside is what the copy holds: Gitea has been stopped since.
replaced=$("$here/put-back.sh" "$copy" "$installed")
trap - EXIT INT TERM HUP
rm -rf "$replaced"
say "removed $replaced: the copy holds the same"

# The unit takes the lock too.
end_turn
systemctl start homelab-forge.service || fail \
    "the forge is upgraded and up, but homelab-forge.service failed: journalctl -u homelab-forge says why."
say "the forge is upgraded: $pinned" \
    "to go back to $running, losing what is written from now on, run the last line here." \
    "The copy it names is removed once $kept newer ones are made, one a night. From then on only the nightly snapshots hold it, and the runbook says how to take it out: forge/gitea/README.md, \"Put a copy back\"." \
    "homelab-forge-put-back $copy"
